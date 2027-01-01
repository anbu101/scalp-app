#!/usr/bin/env python3
# apply_ember_f.py — fence EMBER_F_20270101
# apply_ember_f.py - fence EMBER_F_20270101 (TD-438). Goes on top of apply_snx_lot25.py (TD-437).
# 1 Jan 2027, Anbu: "Lets take 'New Ember, Sensex on its expiry day' as the New Edition Ember. Update the current ember - dont build a new strategy. Build
# Backtest, Paper and Live. Make a switch which can turn on/off Sensex on Expiry trade (Keep ON as default). Also keep a DTE * Lots option on both backtest
# and paper/live ... do not put any restrictions to go Live mode."
# EMC_V1 gets new rules in its place (Edition F). It buys one weekly option at a time: NIFTY every day, Sensex on the day Sensex's own weekly contract ends.
# - Rules in one place: engine/emc/ember_core.py (used by Backtest, Paper, Live, Parity and the charts), engine/emc/ember_lines.py (the day's option numbers).
# - Backtest: backtest/emc/ember_data.py, ember_sim.py, ember_runner.py. Runs stored under the older rules (Edition E) keep them and still open.
# - Paper and Live: engine/emc/ember_engine.py, ember_live.py, ember_manager.py on Sphinx's order code, for both exchanges. The live files of Edition E go.
# - Option days for machines that lack them: engine/emc/ember_share.py and license_server/sphinx_days.py.
# - Pages: Backtest form and results, Settings card, Dashboard panel, Trades and Analytics, Portfolio, Compare Runs, Trade Replay, readiness lines.
# - Evening checks: parity, slippage report, stop audit, recorder, bell words.
# Settings: a file from before this edition keeps its lots, DTE x lots and OFF; LIVE is read as PAPER until its card is saved once. After that LIVE has no lock.
# Ember trades on account 1 (Zerodha) only, like Sphinx: the app knows no Sensex contracts at Angel One.
# After the release: deploy the licence server (doors for Ember's days, defaults) and the Fleet Monitor (settings cards).
# - Order code shared with Sphinx and Beacon (engine/snx_v1/sphinx_orders.py, sphinx_manager.py, sphinx_stop.py, execution/broker_truth.py): units of another strategy in the same option are never
#   sold, a strategy's own units are sold at once also when another one's order to buy was just refused, an unfinished sale is taken up again. Alone in an option, nothing changes.
# Run: python3 apply_ember_f.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'EMBER_F_20270101'
PARENTS = {'backend/app/parity/parity_core.py': 'SNX_LOT25_20270101', 'backend/app/trust/trust_core.py': 'SNX_LOT25_20270101', 'backend/app/backtest/snx/backtest_snx_runner.py': 'SNX_LOT25_20270101', 'frontend/src/pages/backtest/SphinxBacktest.jsx': 'SNX_LOT25_20270101', 'backend/app/engine/emc/emc_engine.py': 'EMC_E_SEAL_20261212'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_ember_f.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/emc',
 'backend/app/backtest/emc',
 'backend/app/config/test_emc_edition_f.py',
 'backend/app/parity/test_emc_parity.py',
 'backend/app/parity/test_vps_parity.py',
 'backend/app/trust/test_emc_trust.py',
 'backend/app/trust/test_trust_plain.py',
 'backend/app/trust/test_trust_widen.py',
 'backend/app/backtest/replay/test_emc_replay.py',
 'backend/app/backtest/replay/test_readings_ember.py',
 'backend/app/backtest/replay/test_replay_own_index.py',
 'backend/app/utils/test_emc_places.py',
 'backend/app/utils/test_snx_places.py',
 'backend/app/engine/snx_v1/test_sphinx_orders_chain.py',
 'backend/app/engine/snx_v1/test_sphinx_lot25.py',
 'backend/app/engine/test_still_working_loops.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/execution/test_kill_switch_adapters.py',
 'backend/app/event_bus/test_alert_words.py',
 'backend/app/db/test_paper_trade_squareoff.py',
 'backend/app/recon/test_stop_audit.py',
 'license_server/test_ember_days.py',
 'monitor_server/test_monitor_server.py',
 'scripts/test_settings_fields.py',
 'frontend/scripts/test_ember_config.mjs',
 'frontend/scripts/test_ember_panel.mjs',
 'frontend/scripts/test_snx_config.mjs',
 'frontend/scripts/test_live_confirm.mjs',
 'frontend/scripts/test_unsaved_rules.mjs',
 'frontend/scripts/test_panel_models.mjs',
 'frontend/scripts/test_group_trades.mjs',
 'frontend/scripts/test_portfolio_lots.mjs',
 'backend/app/engine/snx_v1/test_sphinx_stop.py',
 'backend/app/engine/bb_v3/test_beacon_orders.py',
 'backend/app/api/test_standard_view_routes.py',
 'backend/app/api/test_history_exit_day.py',
 'backend/app/execution/test_no_answer.py',
 'backend/app/parity/test_parity.py',
 'backend/app/engine/bb_v3/test_beacon_orders_chain.py',
 'backend/app/api/test_trades_whole.py',
 'backend/app/execution/test_broker_truth.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {'backend/app/engine/emc/emc_engine.py': '54eceadd9d4f40b8',
 'backend/app/engine/emc/emc_live_core.py': 'f9cf2e6e1f8bd051',
 'backend/app/engine/emc/emc_manager.py': '86c18be5ce8b8f10',
 'backend/app/engine/emc/test_emc_live.py': 'f1c2d35bc9e3a060',
 'frontend/scripts/test_emc_form_defaults.mjs': '11510b93fa736939',
 'frontend/src/strategies/emc/EMCPanel.jsx': '03e668c6eb6186e8',
 'frontend/src/strategies/emc/emcFormDefaults.js': '27dcb42fe6ad3939'}

EDITS = {
    '.github/workflows/build-release.yml': [
        ('            app.engine.snx_v1.sphinx_lines\n'
         '            app.engine.snx_v1.sphinx_share\n'
         '            app.engine.snx_v1.sphinx_feed\n'
         '            app.engine.snx_v1.sphinx_live\n'
         '            app.engine.snx_v1.sphinx_engine\n'
         '            app.engine.snx_v1.sphinx_manager\n'
         '            app.engine.snx_v1.sphinx_orders\n'
         '            app.engine.snx_v1.sphinx_stop\n'
         '            app.engine.snx_v1.sphinx_runtime\n'
         '            app.api.snx_state_routes\n'
         '            app.jobs.snx_live_eod\n'
         '            app.backtest.snx.backtest_snx_runner\n'
         '            app.utils.fo_exchange\n'
         '          "\n'
         '          MISSING=0\n'
         '          for m in $REQUIRED; do\n'
         '            if grep -q "$m" "$TOC"; then echo "OK   $m"; else echo "MISS $m"; MISSING=1; fi\n'
         '          done\n'
         '          if [ "$MISSING" = "1" ]; then\n'
         '            echo "ERROR: backtest modules missing from macOS bundle — would crash on Run. Failing."\n'
         '            exit 1\n'
         '          fi\n'
         '          echo "All required backtest modules are bundled (macOS)."\n'
         '\n',
         '            app.engine.snx_v1.sphinx_lines\n'
         '            app.engine.snx_v1.sphinx_share\n'
         '            app.engine.snx_v1.sphinx_feed\n'
         '            app.engine.snx_v1.sphinx_live\n'
         '            app.engine.snx_v1.sphinx_engine\n'
         '            app.engine.snx_v1.sphinx_manager\n'
         '            app.engine.snx_v1.sphinx_orders\n'
         '            app.engine.snx_v1.sphinx_stop\n'
         '            app.engine.snx_v1.sphinx_runtime\n'
         '            app.api.snx_state_routes\n'
         '            app.jobs.snx_live_eod\n'
         '            app.backtest.snx.backtest_snx_runner\n'
         '            app.engine.emc.ember_core\n'
         '            app.engine.emc.ember_lines\n'
         '            app.engine.emc.ember_share\n'
         '            app.engine.emc.ember_live\n'
         '            app.engine.emc.ember_engine\n'
         '            app.engine.emc.ember_manager\n'
         '            app.engine.emc.emc_runtime\n'
         '            app.api.emc_state_routes\n'
         '            app.jobs.emc_live_eod\n'
         '            app.backtest.emc.backtest_emc_runner\n'
         '            app.backtest.emc.ember_runner\n'
         '            app.backtest.emc.ember_sim\n'
         '            app.backtest.emc.ember_data\n'
         '            app.utils.fo_exchange\n'
         '          "\n'
         '          MISSING=0\n'
         '          for m in $REQUIRED; do\n'
         '            if grep -q "$m" "$TOC"; then echo "OK   $m"; else echo "MISS $m"; MISSING=1; fi\n'
         '          done\n'
         '          if [ "$MISSING" = "1" ]; then\n'
         '            echo "ERROR: backtest modules missing from macOS bundle — would crash on Run. Failing."\n'
         '            exit 1\n'
         '          fi\n'
         '          echo "All required backtest modules are bundled (macOS)."\n'
         '\n'),
        ('            app.engine.snx_v1.sphinx_lines\n'
         '            app.engine.snx_v1.sphinx_share\n'
         '            app.engine.snx_v1.sphinx_feed\n'
         '            app.engine.snx_v1.sphinx_live\n'
         '            app.engine.snx_v1.sphinx_engine\n'
         '            app.engine.snx_v1.sphinx_manager\n'
         '            app.engine.snx_v1.sphinx_orders\n'
         '            app.engine.snx_v1.sphinx_stop\n'
         '            app.engine.snx_v1.sphinx_runtime\n'
         '            app.api.snx_state_routes\n'
         '            app.jobs.snx_live_eod\n'
         '            app.backtest.snx.backtest_snx_runner\n'
         '            app.utils.fo_exchange\n'
         '          "\n'
         '          MISSING=0\n'
         '          for m in $REQUIRED; do\n'
         '            if grep -q "$m" "$TOC"; then echo "OK   $m"; else echo "MISS $m"; MISSING=1; fi\n'
         '          done\n'
         '          if [ "$MISSING" = "1" ]; then\n'
         '            echo "ERROR: backtest modules missing from macOS bundle — would crash on Run. Failing."\n'
         '            exit 1\n'
         '          fi\n'
         '          echo "All required backtest modules are bundled (macOS)."\n'
         '          \n',
         '            app.engine.snx_v1.sphinx_lines\n'
         '            app.engine.snx_v1.sphinx_share\n'
         '            app.engine.snx_v1.sphinx_feed\n'
         '            app.engine.snx_v1.sphinx_live\n'
         '            app.engine.snx_v1.sphinx_engine\n'
         '            app.engine.snx_v1.sphinx_manager\n'
         '            app.engine.snx_v1.sphinx_orders\n'
         '            app.engine.snx_v1.sphinx_stop\n'
         '            app.engine.snx_v1.sphinx_runtime\n'
         '            app.api.snx_state_routes\n'
         '            app.jobs.snx_live_eod\n'
         '            app.backtest.snx.backtest_snx_runner\n'
         '            app.engine.emc.ember_core\n'
         '            app.engine.emc.ember_lines\n'
         '            app.engine.emc.ember_share\n'
         '            app.engine.emc.ember_live\n'
         '            app.engine.emc.ember_engine\n'
         '            app.engine.emc.ember_manager\n'
         '            app.engine.emc.emc_runtime\n'
         '            app.api.emc_state_routes\n'
         '            app.jobs.emc_live_eod\n'
         '            app.backtest.emc.backtest_emc_runner\n'
         '            app.backtest.emc.ember_runner\n'
         '            app.backtest.emc.ember_sim\n'
         '            app.backtest.emc.ember_data\n'
         '            app.utils.fo_exchange\n'
         '          "\n'
         '          MISSING=0\n'
         '          for m in $REQUIRED; do\n'
         '            if grep -q "$m" "$TOC"; then echo "OK   $m"; else echo "MISS $m"; MISSING=1; fi\n'
         '          done\n'
         '          if [ "$MISSING" = "1" ]; then\n'
         '            echo "ERROR: backtest modules missing from macOS bundle — would crash on Run. Failing."\n'
         '            exit 1\n'
         '          fi\n'
         '          echo "All required backtest modules are bundled (macOS)."\n'
         '          \n'),
        ('            app.engine.snx_v1.sphinx_stop\n'
         '            app.engine.snx_v1.sphinx_runtime\n'
         '            app.api.snx_state_routes\n'
         '            app.jobs.snx_live_eod\n'
         '            app.backtest.snx.backtest_snx_runner\n'
         '            app.utils.fo_exchange\n'
         '          "\n'
         '          MISSING=0\n'
         '          for m in $REQUIRED; do\n'
         '            if grep -q "$m" "$TOC"; then\n',
         '            app.engine.snx_v1.sphinx_stop\n'
         '            app.engine.snx_v1.sphinx_runtime\n'
         '            app.api.snx_state_routes\n'
         '            app.jobs.snx_live_eod\n'
         '            app.backtest.snx.backtest_snx_runner\n'
         '            app.engine.emc.ember_core\n'
         '            app.engine.emc.ember_lines\n'
         '            app.engine.emc.ember_share\n'
         '            app.engine.emc.ember_live\n'
         '            app.engine.emc.ember_engine\n'
         '            app.engine.emc.ember_manager\n'
         '            app.engine.emc.emc_runtime\n'
         '            app.api.emc_state_routes\n'
         '            app.jobs.emc_live_eod\n'
         '            app.backtest.emc.backtest_emc_runner\n'
         '            app.backtest.emc.ember_runner\n'
         '            app.backtest.emc.ember_sim\n'
         '            app.backtest.emc.ember_data\n'
         '            app.utils.fo_exchange\n'
         '          "\n'
         '          MISSING=0\n'
         '          for m in $REQUIRED; do\n'
         '            if grep -q "$m" "$TOC"; then\n'),
    ],
    'backend/app/api/backtest_routes.py': [
        ('                    # ── EMC_V1_20261011 BEGIN ── "Ember": NIFTY spot EMA(9/21)\n'
         '                    # cross on candle close arms the weekly CE/PE picked by\n'
         "                    # premium band; the option's own EMA(9/21) alignment buys\n"
         '                    # it. Premium-point SL/TP (+ optional trail), opposite-cross\n'
         '                    # exit, cutoff/EOD, daily trade + losing-trade caps. Keep this\n',
         '                    # ── EMC_V1_20261011 BEGIN ── "Ember", weekly options, bought.\n'
         '                    # ── EMBER_F_20270101 ── Edition F, and a saved run of the older\n'
         '                    # rules as it was: run_emc_backtest knows which. Keep this\n'),
    ],
    'backend/app/api/emc_state_routes.py': [
        ('# ── EMC_V1 STATE ROUTES ── Fence: EMC_V1_LIVE_20261011\n'
         '# Read-only dashboard payload composed from manager + engine + day core\n'
         '# (isolated try/except; a sane payload when the runtime never launched).\n'
         '# Prices tick on the frontend via LTPStore (the engine publishes every quote).\n'
         '\n',
         '# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: state routes. A read-only panel payload built from the manager, the engine and its EmberDay\n'
         '# (Sphinx\'s keys and shapes, plus "edition", "index", "size", "readings" and "ways"); a sane payload when the runtime never started. An unknown number is\n'
         '# null. Prices tick on the frontend through LTPStore (the engine publishes every quote of the held option). A standard licence gets no rule and no reading.\n'),
        ('_EMPTY = {"ok": True, "running": False, "strategy": "EMC_V1", "mode": "OFF", "phase": "OFFLINE",\n'
         '          "position": None, "setup": None, "spot": None, "ema": None, "last_cross": None, "day": {},\n'
         '          "cfg": {}, "heartbeat_ts": None, "trades": [], "frozen": False, "refused": None}\n',
         '_EMPTY = {"ok": True, "running": False, "strategy": "EMC_V1", "edition": "F", "mode": "OFF", "phase": "OFFLINE", "ready": False,\n'
         '          "position": None, "spot": None, "usual": None, "day": {}, "cfg": {}, "heartbeat_ts": None, "trades": [], "refused": None,\n'
         '          "signals": [], "seen": [], "picks": [], "expiry": None, "index": None, "size": None, "switches": {}, "ways": [],\n'
         '          "readings": {"at": None, "quiet": None, "loud": None, "puts": None, "need": {}, "history": {"N": 0, "S": 0}, "minutes": 0, "missed": 0, "note": None},\n'
         '          "unsettled": None}               # a real order nobody has confirmed yet\n'),
        ('def _hm(m):\n'
         '    return None if m is None else f"{int(m) // 60:02d}:{int(m) % 60:02d}"\n',
         'def _num(v, digits):\n'
         '    try:\n'
         '        v = float(v)\n'
         '        return round(v, digits) if v == v and abs(v) != float("inf") else None\n'
         '    except (TypeError, ValueError):\n'
         '        return None\n'),
        ('        from app.engine.emc.emc_runtime import get_emc_manager, get_emc_engine\n',
         '        from app.engine.emc.emc_runtime import get_emc_manager, get_emc_engine\n'
         '        from app.engine.emc import ember_core as core\n'
         '        from app.engine.emc.ember_engine import LATE_OUT_M\n'
         '        from app.engine.emc.ember_live import ways\n'
         '        from app.engine.snx_v1.sphinx_feed import SAY\n'
         '        from app.utils.fo_exchange import fo_exchange\n'),
        ('        out = dict(_EMPTY)\n'
         '        cfg = mgr.cfg() or {}\n'
         '        out.update({"running": True, "mode": mgr.mode(), "heartbeat_ts": getattr(eng, "last_poll_ts", None),\n'
         '                    "cfg": {k: cfg.get(k) for k in ("ema_fast", "ema_slow", "spot_tf", "opt_tf", "sel_prem_min",\n'
         '                                                    "sel_prem_max", "sl_pts", "tp_pts", "entry_cutoff",\n'
         '                                                    "eod_square_off", "max_losses_per_day", "arm_skip_from",\n'
         '                                                    "arm_skip_to", "lots",\n'
         '                                                    # ── EMC_E_SEAL_20261212 ── Edition E\n'
         '                                                    "arm_hyst_pct", "rearm_after_tp", "blackout_no_entry",\n'
         '                                                    "expiry_sl_pts", "expiry_entry_cutoff")},\n'
         '                    "day": dict(mgr.day_stats or {})})\n'
         '        out["ready"] = False               # ── UI_ONE_LOOK_20261225 ── (TD-360) for everybody: while it boots it has not looked yet whether it holds a trade\n'
         '        if eng is not None:\n',
         "        over = eng is not None and eng.over()              # the app stayed open: nothing of the day before is today's. Only an option that is still open stays on the panel\n"
         '        out, own, live = dict(_EMPTY), mgr.cfg() or {}, None if over else getattr(eng, "live", None)\n'
         '        cfg = dict(core.FLAT_DEFAULTS, **{k: own[k] for k in core.LIVE_KEYS if k in own})\n'
         "        today = cfg if live is None else live.cfg          # the ways in and Sensex's switch are the day's: a change counts from the next one\n"
         '        out.update({"running": True, "mode": mgr.mode(), "heartbeat_ts": getattr(eng, "last_poll_ts", None), "cfg": cfg, "unsettled": mgr.unsettled(),\n'
         '                    "day": dict({"entries": 0, "exits": {}, "refused": None} if over else mgr.day_stats or {}, max_losing=int(cfg["max_losing"])),\n'
         '                    "switches": {**{p: bool(today[f"{p}_on"]) for p in core.PARTS}, "sensex": bool(today["sensex_expiry_on"])},\n'
         '                    "ways": ways(today, None if over else getattr(eng, "ix", None), None if live is None else live.book)})\n'
         '        need = {k: float(cfg[k]) for k in ("quiet_in", "quiet_out", "loud_in")}\n'
         '        out["readings"] = dict(_EMPTY["readings"], need=need)\n'
         '        lv = {}\n'
         '        if over:\n'),
        ('            out["ready"] = bool(getattr(eng, "ready", True))\n'
         '            out["expiry_rules"] = bool(getattr(eng, "expiry_rules", False))   # ── EMC_E_SEAL_20261212 ──\n'
         '            out["refused"] = eng.refused\n'
         '            sp = eng.spot\n'
         '            if sp is not None:\n'
         '                out["frozen"] = bool(sp.guard.frozen)\n'
         '                if sp.today:\n'
         '                    b = sp.today[-1]\n'
         '                    out["spot"] = {"close": b.close, "ts": b.ts}\n'
         '                f, s = sp.last_vals\n'
         '                out["ema"] = {"fast": f, "slow": s}\n'
         '                out["gap_cross"] = _hm(sp.gap_cross_min)\n'
         '            if eng.last_cross:\n'
         '                k, x = eng.last_cross\n'
         '                out["last_cross"] = {"at": _hm(k), "dir": "UP" if x > 0 else "DOWN"}\n'
         '            c = eng.core\n'
         '            if c is not None:\n'
         '                out["day"].update({"entries": c.day_entries, "losses": c.day_losses, "halted": c.halted,\n'
         '                                   "diag": dict(eng.diag)})\n'
         '                if c.setup is not None:\n'
         '                    st = c.setup\n'
         '                    out["setup"] = {"side": st["side"], "symbol": st["c"]["sym"], "sel_px": st["c"]["price"],\n'
         '                                    "armed_at": _hm(st["k"]), "warming": bool(st.get("unready"))}\n'
         '            out["dte"] = getattr(eng, "dte", None)\n'
         '            out["dte_tag"] = getattr(eng, "dte_tag", None)\n',
         '        elif eng is not None:\n'
         '            out.update({"phase": eng.phase(), "ready": bool(eng.ready), "refused": eng.refused, "spot": eng.spot, "picks": list(eng.picks),\n'
         '                        "expiry": eng.expiry.isoformat() if eng.expiry else None, "size": dict(eng.size) if eng.size else None})\n'
         '            out["day"]["diag"] = dict(eng.diag)\n'
         '            if eng.ix is not None:\n'
         '                out["index"] = {"key": eng.ix, "name": SAY[eng.ix], "why": eng.why, "expiry": out["expiry"], "left": eng.left}\n'
         '            out["readings"].update(history={ix: eng._stored(ix) for ix in core.INDEXES}, minutes=int(eng.answers), missed=int(eng.missed), note=eng.waits_for())\n'
         '            if live is not None:\n'
         '                m = eng.read_m\n'
         '                with eng.lock:                             # (its own thread adds a minute meanwhile)\n'
         '                    lv = live.levels()\n'
         '                if m is not None:\n'
         '                    out["readings"].update(at=core.hm(m), quiet=_num(live.quiet[m], 2), loud=_num(live.loud[m], 2), puts=_num(live.share[m], 2))\n'
         '                out["usual"] = _num(live.u, 2)\n'
         '                out["day"]["losing"] = sum(live.book.losing.values())\n'
         '                out["seen"] = [{"at": core.hm(x), "text": t} for x, t in live.seen[-8:]]\n'
         '                out["signals"] = [{"leg": s["leg"], "side": core.SIDES[s["side"]], "at": core.hm(s["m"]), "exit": None,\n'
         '                                   "watched": False, "taken": bool(s["done"])} for s in live.signals[-10:]]\n'),
        ('            out["position"] = {"symbol": p.symbol, "side": p.side, "mode": p.mode, "entry": p.entry_px,\n'
         '                               "qty": p.qty, "lots": p.lots, "sl": p.sl, "tp": p.tp, "entry_ts": p.entry_ts,\n'
         '                               "mark": p.mark, "row_id": p.row_id}\n',
         '            old = bool(p.carried or over)                  # bought on an earlier day: sold at 09:16\n'
         '            out["position"] = {"symbol": p.symbol, "side": p.side, "mode": p.mode, "entry": p.entry_px, "qty": p.qty,\n'
         '                               "lots": p.lots, "sl": _num(p.sl, 2), "tp": _num(p.tp, 2), "entry_ts": p.entry_ts, "mark": p.mark,\n'
         '                               "row_id": p.row_id, "leg": p.leg, "carried": old, "index": "S" if fo_exchange(p.symbol) == "BFO" else "N",\n'
         '                               "signal": None if live is None or old else core.hm(eng._m(p.sig_ts)),\n'
         '                               "out_by": core.hm(LATE_OUT_M) if old else None if live is None else core.hm(eng._out_by(p)),\n'
         '                               **{k: _num(lv.get(k), 2) for k in ("index_in", "index_now", "index_stop", "index_target")}}\n'
         '            if p.mode == "LIVE":\n'
         '                out["position"]["guarded"] = mgr.stop_at_zerodha()       # its stop is an order at Zerodha too, or not yet\n'),
        ('                "SELECT paper_trade_id, symbol, side, trade_mode, entry_price, exit_price, exit_reason, qty,"\n'
         '                " state, entry_time, exit_time, sl_price, tp_price, pnl_value, net_pnl FROM paper_trades"\n'
         '                " WHERE strategy_name=\'EMC_V1\' AND candle_ts >= ? AND paper_trade_id NOT LIKE \'SHD:%\'"\n'
         '                " ORDER BY candle_ts DESC LIMIT 20"), (day0,)).fetchall()\n',
         '                "SELECT paper_trade_id, symbol, side, trade_mode, entry_price, exit_price, exit_reason, qty, state,"\n'
         '                " entry_time, exit_time, sl_price, tp_price, pnl_value, net_pnl, trade_class FROM paper_trades"\n'
         '                " WHERE strategy_name=\'EMC_V1\' AND (candle_ts >= ? OR exit_price IS NULL OR exit_time >= ?)"\n'
         '                " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts DESC LIMIT 20"), (day0, day0)).fetchall()\n'),
        ('        return {"ok": True, "closed": mgr.kill_all()}\n',
         '        n = mgr.close_by_hand()                            # with the rest of a real buy that is still on its way; waits: that one has no end yet\n'
         '        return {"ok": True, "closed": n, "waits": mgr.late is not None, "sale": bool(getattr(mgr.pos, "sale", None))}\n'),
    ],
    'backend/app/api/test_history_exit_day.py': [
        ('# ── STATEMENT_20261224 ── (DEF-247) TC-STMT-0001…0009\n',
         '# ── STATEMENT_20261224 ── (DEF-247) TC-STMT-0001…0009; TC-EMF-0589\n'),
        ('\n'
         'print(f"\\n{\'FAIL\' if FAILS else \'OK\'}: {len(FAILS)} failed")\n',
         '\n'
         '# ── TC-EMF-0589: ── EMBER_F_20270101 ── the charges of a real option trade are the ones the app stored for it; without them, those of its exchange ──\n'
         'from app.db import live_rows as LR   # noqa: E402\n'
         'db2 = TMP / "charges.db"\n'
         'with sqlite3.connect(db2) as c:\n'
         '    c.executescript(SCHEMA)\n'
         '    for col, kind in (*LR._NEW, ("token", "INTEGER"), ("sl_price", "REAL"), ("tp_price", "REAL"), ("created_at", "INTEGER")):\n'
         '        c.execute(f"ALTER TABLE trades ADD COLUMN {col} {kind}")\n'
         '    for rid, sym, ch in (("s1", "SENSEX2710785000CE", None), ("s2", "SENSEX2710785000CE", 77.77), ("n1", "NIFTY2710526200CE", None)):\n'
         '        c.execute("INSERT INTO trades (trade_id, strategy_id, symbol, trade_direction, qty, lots, entry_price, exit_price, exit_reason, entry_time, exit_time, state, total_charges)"\n'
         '                  " VALUES (?,\'SNX_V1\',?,\'LONG\',250,10,300,360,\'TP\',?,?,\'CLOSED\',?)", (rid, sym, ist("2027-01-07 10:00"), ist("2027-01-07 11:00"), ch))\n'
         'use(db2)\n'
         'got = {r["trade_id"]: (r["total_charges"], r["charges_est"], round(r["pnl_value"] - r["net_pnl"], 2)) for r in H.get_trade_history(from_ts=None, to_ts=None, strategy_id=None, day_by="exit")}\n'
         'bse, nse = (round(CR._model_charges(False, 300, 360, 250, x)[0], 2) for x in ("SENSEX2710785000CE", "NIFTY2710526200CE"))\n'
         'check("TC-EMF-0589 a real Sensex trade shows the charges stored with it, not an estimate; one without stored charges shows those of BSE, a NIFTY one those of NSE",\n'
         '      bse != nse and got == {"s1": (bse, True, bse), "s2": (77.77, False, 77.77), "n1": (nse, True, nse)}, (got, bse, nse))\n'
         '\n'
         'print(f"\\n{\'FAIL\' if FAILS else \'OK\'}: {len(FAILS)} failed")\n'),
    ],
    'backend/app/api/test_standard_view_routes.py': [
        ('# Ember\n'
         '_emc = NS(mode=lambda: "PAPER", day_stats={"entries": 1, "exits": {"SL": 1}, "refused": None},\n'
         '          cfg=lambda: {"ema_fast": 7, "ema_slow": 20, "spot_tf": 5, "opt_tf": 5, "sel_prem_min": 150, "sel_prem_max": 200,\n'
         '                       "sl_pts": 31, "tp_pts": 100, "entry_cutoff": "14:00", "eod_square_off": "15:15", "max_losses_per_day": 2,\n'
         '                       "arm_skip_from": "12:00", "arm_skip_to": "13:00", "lots": 10, "arm_hyst_pct": 0.02, "rearm_after_tp": True,\n'
         '                       "blackout_no_entry": True, "expiry_sl_pts": 20, "expiry_entry_cutoff": "13:00"},\n'
         '          pos=NS(symbol=PE, side="PE", mode="PAPER", entry_px=175.0, qty=650, lots=10, sl=144.0, tp=275.0, entry_ts=NOW - 900,\n'
         '                 mark=181.5, row_id="r2"), kill_all=lambda: 1)\n'
         '_emc_eng = NS(last_poll_ts=NOW - 2, phase=lambda: "SETUP_PENDING", expiry_rules=True, refused=None,\n'
         '              spot=NS(guard=NS(frozen=False), today=[NS(ts=NOW - 60, close=23415.0)], last_vals=(23401.2, 23399.8), gap_cross_min=556),\n'
         '              last_cross=(612, 1), diag={"no_contract": 1}, dte=2, dte_tag="base",\n'
         '              core=NS(day_entries=1, day_losses=1, halted=False, setup={"side": "CE", "c": {"sym": CE, "price": 187.0}, "k": 612}))\n',
         '# Ember, ── EMBER_F_20270101 ── (TD-438) Edition F: a trend put held for real, a trade closed at its stop, the readings of the last minute\n'
         'import threading                                                                       # noqa: E402\n'
         'import numpy as _np                                                                    # noqa: E402\n'
         'from datetime import date as _date                                                     # noqa: E402\n'
         'from app.engine.emc.ember_core import FLAT_DEFAULTS as _EMC_CFG, NB as _NB, Book as _Book      # noqa: E402\n'
         '_emc = NS(mode=lambda: "PAPER", day_stats={"entries": 2, "exits": {"SL": 1}, "refused": None},\n'
         '          cfg=lambda: {"edition": "F", "trade_execution_mode": "PAPER", "lots": 10, "lot_size_n": 0, "lot_size_s": 0, "dte_lot_mult": {"1": 0}, "sensex_expiry_on": True,\n'
         '                       "pause_on": True, "trend_on": True, "turn_on": True, "trap_on": True, "morning_on": True},\n'
         '          pos=NS(symbol=PE, side="PE", mode="LIVE", entry_px=175.0, qty=650, lots=10, sl=122.5, tp=None, entry_ts=NOW - 900, sig_ts=NOW - 960,\n'
         '                 mark=181.5, row_id="r2", leg="trend", carried=False), stop_at_zerodha=lambda: True, close_by_hand=lambda: 1, late=None,\n'
         '          unsettled=lambda: {"action": "SELL", "symbol": PE, "qty": 650, "entry_ts": NOW - 40, "order": "445566"})\n'
         '_emc_book = _Book(_EMC_CFG)\n'
         '_emc_book.bought("pause", 0); _emc_book.sold("pause", -900.0, 70); _emc_book.bought("trend", 1)\n'
         '_emc_live = NS(cfg=dict(_EMC_CFG), book=_emc_book, u=212.5, quiet=_np.full(_NB, 1.24), loud=_np.full(_NB, 0.35), share=_np.full(_NB, 0.55),\n'
         '               seen=[(98, "Trend, a call: signal while a trade is open, one trade at a time")], signals=[{"leg": "trend", "side": 1, "m": 85, "last": 85, "done": True, "fails": 0}],\n'
         '               levels=lambda: {"index_in": 23450.0, "index_now": 23415.0, "index_stop": 23481.88, "index_target": None})\n'
         '_emc_eng = NS(last_poll_ts=NOW - 2, phase=lambda: "IN_POSITION", over=lambda: False, ready=True, refused=None, spot={"close": 23415.0, "ts": NOW - 60}, lock=threading.RLock(),\n'
         '              ix="N", why=None, left=2, expiry=_date(2026, 11, 19), size={"lots": 10, "lot": 65, "tag": "base"}, live=_emc_live, read_m=97, answers=97, missed=1,\n'
         '              picks=[{"at": "10:41", "leg": "trend", "strike": 23500, "asked": 2}], diag={"no_contract": 1}, _stored=lambda ix: 30, waits_for=lambda: None,\n'
         '              _out_by=lambda p: 346, _m=lambda ts: 85)\n'),
        ('    ("TC-UIRUL-0003", "Ember", "emc_state_routes.py", "/state", EMC.emc_state,\n'
         '     "ema_fast ema_slow spot_tf opt_tf sel_prem_min sel_prem_max sl_pts tp_pts entry_cutoff arm_skip_from arm_hyst_pct expiry_sl_pts "\n'
         '     "expiry_rules ema last_cross gap_cross setup dte dte_tag losses halted diag sl tp spot sl_price tp_price",\n'
         '     {"running": True, "mode": "PAPER", "position.symbol": PE, "position.entry": 175.0, "position.mark": 181.5, "position.qty": 650,\n'
         '      "trades.0.symbol": ANY, "trades.0.net_pnl": ANY}),\n',
         '    ("TC-UIRUL-0003", "Ember", "emc_state_routes.py", "/state", EMC.emc_state,   # ── EMBER_F_20270101 ──\n'
         '     "quiet_in quiet_out loud_in index_stop index_target index_in index_now stop_pct target_pct cap_pct risk_per_lot itm_steps max_losing last_signal out put_left "\n'
         '     "pause_on trend_on turn_on trap_on morning_on sensex_expiry_on dte_lot_mult edition index size readings ways switches usual spot expiry picks signals seen "\n'
         '     "refused losing entries exits diag sl tp leg row_id signal out_by sl_price tp_price order",\n'
         '     {"running": True, "mode": "PAPER", "phase": "IN_POSITION", "position.symbol": PE, "position.side": "PE", "position.entry": 175.0, "position.mark": 181.5, "position.qty": 650,\n'
         '      "position.lots": 10, "position.guarded": True, "position.entry_ts": ANY, "cfg.lots": 10, "trades.0.symbol": ANY, "trades.0.net_pnl": ANY}),\n'),
        ('    _emc_eng.phase, _emc_eng.refused = (lambda: "SETUP_PENDING"), None\n',
         '    _emc_eng.phase, _emc_eng.refused = (lambda: "IN_POSITION"), None\n'),
        ('    _orb.kill_all = _emc.kill_all = _brk.close_trade = _ic.force_square_off_all = _ts.square_off_all = _boom\n'
         '    _bb3.close_by_hand = _snx.close_by_hand = _boom   # ── BB3_PAPER_20261226 ──, ── SNX_V1_20261228 ──, ── SNX_LIVE_SAFE_20261228 ── its own way now\n',
         '    _orb.kill_all = _brk.close_trade = _ic.force_square_off_all = _ts.square_off_all = _boom\n'
         "    _bb3.close_by_hand = _snx.close_by_hand = _emc.close_by_hand = _boom   # ── BB3_PAPER_20261226 ──, ── SNX_V1_20261228 ──, ── SNX_LIVE_SAFE_20261228 ── its own way now, ── EMBER_F_20270101 ── Ember's too\n"),
    ],
    'backend/app/api/trade_history_routes.py': [
        ('            "pnl_value": round((float(exit_px) - entry) * qty, 2) if closed else None,\n',
         '            "pnl_value": round((float(exit_px) - entry) * qty, 2) if closed else None,\n'
         '            "total_charges": d.get("total_charges") if closed else None,   # ── EMBER_F_20270101 ── (DEF-423) what the app stored at the sale\n'),
        ('        ch, ok = _model_charges(short, ent, ext, qty)\n',
         '        ch, ok = _model_charges(short, ent, ext, qty, d.get("symbol"))   # ── EMBER_F_20270101 ── (DEF-423) BSE\'s rate for a Sensex option\n'),
    ],
    'backend/app/api_server.py': [
        ('        # 15:15 square-off (intraday; the generic 15:25 paper sweep is a second\n'
         '        # backstop for PAPER rows). Lazy import: an EMC import error never\n'
         '        # blocks the scheduler. Unique id.\n',
         '        # sale at 15:01 (── EMBER_F_20270101 ──; the generic 15:25 sweep leaves Ember\n'
         '        # alone, as it does Sphinx and Beacon). Lazy import: an EMC import error\n'
         '        # never blocks the scheduler. Unique id.\n'),
        ('    # ── EMC_V1_LIVE_20261011 BEGIN ── "Ember": NIFTY 5m EMA7/20 cross arms a\n'
         "    # weekly option (₹150–200, highest); the option's own EMA alignment buys\n"
         "    # it. Decisions by the backtest's own EmcDayCore (parity by construction,\n"
         '    # 213/213 trades matched in the harness); REST only — NO new KiteTicker.\n'
         '    # Ships mode=PAPER, lots=1. Engine exits (SL/TP/opposite cross/EOD), no\n'
         '    # GTT. Own _boot_guard + lazy import: an EMC failure never aborts others.\n',
         '    # ── EMC_V1_LIVE_20261011 BEGIN ── "Ember", ── EMBER_F_20270101 ── (TD-438) Edition F:\n'
         "    # buys NIFTY's weekly options, Sensex's on the day its contract ends, on what the\n"
         "    # options themselves say. Decisions by engine/emc/ember_core.py, the backtest's rules;\n"
         "    # REST only — NO new KiteTicker. PAPER by default; LIVE = Sphinx's order code, with the\n"
         '    # stop at Zerodha. Own _boot_guard + lazy import: an EMC failure never aborts others.\n'),
    ],
    'backend/app/backtest/emc/backtest_emc_runner.py': [
        ('\n'
         'def run_emc_backtest(\n',
         '\n'
         'def older_rules(config: Optional[dict]) -> bool:\n'
         '    """── EMBER_F_20270101 ── (TD-438) Is this the configuration of a run of the older rules (Edition E and before: the crosses of the averages)?\n'
         '    They carry no edition and name settings the new rules do not have. This file repeats such a run as it was; everything else is\n'
         '    Edition F (ember_runner.py)."""\n'
         '    return bool(config) and "edition" not in config and any(k in DEFAULTS and k not in ("lots", "lot_size") for k in config)\n'
         '\n'
         '\n'
         'def run_emc_backtest(\n'),
        (') -> Dict:\n'
         '    try:\n',
         ') -> Dict:\n'
         '    if not older_rules(config_override):                  # ── EMBER_F_20270101 ──\n'
         '        from app.backtest.emc.ember_runner import run_ember_backtest\n'
         '        return run_ember_backtest(db_path=db_path, strategy_id=strategy_id, underlying=underlying, date_from=date_from, date_to=date_to,\n'
         '                                  config_override=config_override, progress_cb=progress_cb, cancel_cb=cancel_cb)\n'
         '    try:\n'),
        ("    EXPECTED WEEKLY count — the live engine's rule (emc_engine._track_of:\n",
         "    EXPECTED WEEKLY count — the rule of Edition E's live engine (its _track_of:\n"),
    ],
    'backend/app/backtest/emc/emc_v1_engine.py': [
        ('    identical to the pre-refactor engine by test_emc_live.py."""\n',
         '    identical to the pre-refactor engine by a test of the live files,\n'
         '    which went with Edition F (EMBER_F_20270101)."""\n'),
    ],
    'backend/app/backtest/emc/test_emc_runner_sim.py': [
        ('    from app.engine.emc.emc_live_core import live_params\n'
         '    check("carry is refused by the paper/live engine (backtest-only)",\n'
         '          live_params(dict(DEFAULTS, carry_overnight=True))[2] is not None and live_params(dict(DEFAULTS))[2] is None)\n',
         '    from app.engine.emc.ember_core import LIVE_KEYS                    # ── EMBER_F_20270101 ── paper and live trade Edition F, which has no such setting\n'
         '    check("carry is unknown to the paper/live engine (backtest-only)", "carry_overnight" in DEFAULTS and "carry_overnight" not in LIVE_KEYS)\n'),
        ('    from app.engine.emc.emc_live_core import live_params as _lp\n'
         '    check("SELL / hedge refused by the paper/live engine (backtest-only)",\n'
         '          _lp(dict(DEFAULTS, leg_action="SELL"))[2] is not None and _lp(dict(DEFAULTS, hedge_enabled=True))[2] is not None)\n',
         '    check("SELL / hedge are unknown to the paper/live engine (backtest-only)", {"leg_action", "hedge_enabled"} <= set(DEFAULTS) and not {"leg_action", "hedge_enabled"} & set(LIVE_KEYS))\n'),
    ],
    'backend/app/backtest/queue_worker.py': [
        ('def recorded_wanted(strategy_id, underlying, dt, config) -> bool:\n',
         'def recorded_wanted(strategy_id, underlying, dt, config) -> bool:\n'
         '    if strategy_id == "EMC_V1":                          # ── EMBER_F_20270101 ── the new rules read the recorder themselves, like Sphinx\n'
         '        from app.backtest.emc.backtest_emc_runner import older_rules\n'
         '        if not older_rules(config):\n'
         '            return False\n'),
        ('        # ── EMC_V1_20261011 ── spot EMA(9/21) cross → option EMA(9/21) trigger,\n'
         '        # premium SL/TP. Keep this chain in sync with backtest_routes — two\n'
         '        # hand-maintained copies.\n',
         '        # ── EMC_V1_20261011 ── "Ember", weekly options, bought. ── EMBER_F_20270101 ── Edition F, and a\n'
         '        # saved run of the older rules as it was: run_emc_backtest knows which. Keep this chain in sync\n'
         '        # with backtest_routes — two hand-maintained copies.\n'),
    ],
    'backend/app/backtest/replay/engine_readings.py': [
        ('"""What the Dashboard\'s bars say about the two strategies whose engines decide minute by minute in this app.\n',
         '# ── EMBER_F_20270101 ── (TD-438) and of Ember (EMC_V1), Edition F.\n'
         '"""What the Dashboard\'s bars say about the strategies whose engines decide minute by minute in this app.\n'),
        ('The other explainers (waiting.py) work their strategy out again from stored candles. These two read what the running engine\n'
         'already has: its candles, indicators, gauge, open trade and stop. Both send real orders, so the rules here are strict:\n',
         'The other explainers (waiting.py) work their strategy out again from stored candles. These read what the running engine\n'
         'already has: its candles, indicators, gauge, open trade and stop. All of them send real orders, so the rules here are strict:\n'),
        ('  * the rules stay in beacon_core and sphinx_core. What they answer (guarded, put_day_ok, morning_signals, gauge_agrees,\n'
         '    evening_side ...) is asked there. The distances shown beside them are worked out here; test_readings_beacon.py and ..._sphinx.py hold\n'
         "    them against the core's own signals;\n",
         '  * the rules stay in beacon_core, sphinx_core and ember_core. What they answer (guarded, put_day_ok, morning_signals, gauge_agrees,\n'
         '    evening_side ...) is asked there. The distances shown beside them are worked out here; test_readings_beacon.py, ..._sphinx.py and\n'
         "    ..._ember.py hold them against the core's own signals;\n"),
        ('\n'
         'def _engine(sid: str):\n',
         '\n'
         'def _name(sid: str, eng) -> str:\n'
         '    """── EMBER_F_20270101 ── the index the strategy trades; Ember\'s changes with the day."""\n'
         '    return NAME.get(sid) or {"N": "NIFTY", "S": "Sensex"}[eng.live.ix]\n'
         '\n'
         '\n'
         'def _engine(sid: str):\n'),
        ('        return R.get_bb3_engine(), R.get_bb3_manager()\n',
         '        return R.get_bb3_engine(), R.get_bb3_manager()\n'
         '    if sid == "EMC_V1":   # ── EMBER_F_20270101 ──\n'
         '        from app.engine.emc import emc_runtime as R\n'
         '        return R.get_emc_engine(), R.get_emc_manager()\n'),
        ('    return {"text": text, "ok": bool(ok), "value": value, "far": 0.0 if ok else max(0.0, min(1.0, far))}\n',
         '    return {"text": text, "ok": bool(ok), "value": value, "far": 0.0 if ok else max(0.0, min(1.0, float(far)))}\n'),
        ('        return _blocked(sid, f"no buys today: {str(eng.refused).split(\': \', 1)[-1]}")\n',
         '        code, _, why = str(eng.refused).partition(": ")\n'
         '        return _blocked(sid, f"no buys {\'now\' if code == \'EMC_NO_HISTORY\' else \'today\'}: {why or code}")   # ── EMBER_F_20270101 ── (that one ends by itself when the days are there)\n'),
        ('        return _unknown(sid, f"no new {NAME[sid]} candle since {_hm(m)}")\n',
         '        return _unknown(sid, f"no new {_name(sid, eng)} candle since {_hm(m)}")\n'),
        ('\n'
         '# ───────────────────────────── the open trade ─────────────────────────────\n',
         '\n'
         '# ───────────────────────────── Ember ─────────────────────────────\n'
         '# ── EMBER_F_20270101 ── (TD-438) QUIET + = calls are the cheap side, LOUD + = the crowd leans to puts (ember_core). A value is shown from the view of the\n'
         '# way in it stands beside: "+1.20" of a put says that puts are the cheap side by 1.20.\n'
         'NEAR_READ = 0.2                    # a pause whose reading is so near to its end counts as near\n'
         '\n'
         '\n'
         'def calm_before(core, d) -> bool:\n'
         '    """The morning put\'s first condition, known before the day begins: yesterday was calm and did not close with a rise."""\n'
         '    return bool(d.ready and (d.ph - d.pl) / d.u <= core.MORNING_RANGE + core.EPS and d.hour / d.u <= core.MORNING_HOUR + core.EPS)\n'
         '\n'
         '\n'
         'def ember_conds(core, name: str, d, quiet, loud, share, m: int, cfg: dict, part: str, side: int) -> Dict[str, List[dict]]:\n'
         '    """The conditions of one way in on one side as they stand at the close of minute m, for each kind of it (one kind is enough). All in place =\n'
         '    ember_core.signals gives it for that minute, when it is a minute it looks at and the first time of a way in that has only a first time."""\n'
         '    g, u, px, e, known = 1 - 2 * side, d.u, float(d.c[m]), core.EPS, _ok(quiet[m])\n'
         '    q, q0 = float(quiet[m]) * g, (float(quiet[m]) if known else 0.0) * g                # (Turn, Trap and Morning put count a missing reading as 0)\n'
         '    say0 = lambda v: f"{v:+.2f}" if known else "no reading, counts as 0"\n'
         '    mine, other = ("calls", "puts")[::g]\n'
         '    over, under = ("over", "under")[::g]\n'
         '    pts = lambda v: abs(v) / (px * FAR_PCT / 100)\n'
         '    share_of = lambda v: f"{100 * v:.0f}%"\n'
         '    if part == "pause":\n'
         '        need, lim = float(cfg["quiet_in"]), core.PLACE\n'
         '        a = max(0, m - core.PLACE_BACK)\n'
         '        lo, hi = float(d.l[a:m].min()), float(d.h[a:m].max())\n'
         '        at = (px - lo) / max(hi - lo, 1e-9)\n'
         '        ok = at < lim - e if g > 0 else at > 1 - lim + e\n'
         '        return {"": [_cond(f"{mine} the cheap side by more than {need:g}", q > need + e, f"{q:+.2f}", (need - q) / need),\n'
         '                     _cond(f"{name} {under} {share_of(lim if g > 0 else 1 - lim)} of its last {core.PLACE_BACK} minutes", ok, share_of(at), (at - lim if g > 0 else 1 - lim - at) / (1 - lim))]}\n'
         '    if part == "trend":\n'
         '        k = (m + 1) // 5 - 1                               # the last finished 5-minute candle\n'
         '        gap, x, ld, need = float(d.up[k]) * g, (px - d.pc) * g / u, float(loud[m]) * g, float(cfg["loud_in"])\n'
         '        age = next((5 * (k - j) for j in range(k, 0, -1) if not d.up[j - 1] * g > 0), 999) if gap > 0 else 0      # (a cross that comes next is a new one)\n'
         '        lim, side_of = core.CROSS_ROOM if age <= core.CROSS_AGE else 0.0, ("above", "below")[side]\n'
         '        return {"": [_cond(f"5-minute average 7 {over} the 20", gap > 0, _pts(gap * g), pts(gap)),\n'
         '                     _cond(f"{name} at most {lim:g} usual day ranges {side_of} yesterday\'s close" if lim else f"{name} not {side_of} yesterday\'s close, the cross is over {core.CROSS_AGE} minutes old",\n'
         '                           x <= lim + e, f"{x:+.2f}", x - lim),\n'
         '                     _cond(f"the crowd leans to {other} by {need:g}", ld >= need - e, f"{ld:+.2f}", need - ld),\n'
         '                     _cond(f"{mine} not the dear side", q >= -e, f"{q:+.2f}", -q / float(cfg["quiet_in"]))]}\n'
         '    if part == "turn":\n'
         '        h, l, c, o, pc = (d.h, d.l, d.c, d.o[0], d.pc) if g > 0 else (-d.l, -d.h, -d.c, -d.o[0], -d.pc)\n'
         '        calm = _cond(f"{mine} not the dear side by more than {-core.TURN_QUIET:g}", q0 >= core.TURN_QUIET - e, say0(q0), (core.TURN_QUIET - q0) / float(cfg["quiet_in"]))\n'
         '        edge, out, back = ("high", "low")[side], {}, core.TURN_BACK[1]\n'
         '\n'
         '        def past(k):\n'
         '            v = float(c[m] - h[m - k:m].max())\n'
         '            return _cond(f"{name} closes {over} its {edge} of {k} minutes", v > e, _pts(v * g), pts(v))\n'
         "        if m >= back:                                      # the day went far one way and comes back (the votes of three windows that lie in one another are the middle one's)\n"
         '            low, moved = float(l[:m + 1].min()), float(h[m - back:m].max() - l[m - back:m].min()) / u\n'
         '            far = float(max((o - low) / core.FALL_OPEN, (max(o, pc) - low) / core.FALL_CLOSE)) / u\n'
         '            out["back"] = [_cond(f"{name} {(\'fell\', \'rose\')[side]} far enough before", far >= 1 - e / core.FALL_OPEN / u, f"{share_of(far)} of the way", 1 - far), past(back),\n'
         '                           _cond(f"still {under} its open", c[m] < o - e, _pts(float(c[m] - o) * g), pts(c[m] - o)),\n'
         '                           _cond(f"moved {core.TURN_SPAN:g} usual day ranges in {back} minutes", moved >= core.TURN_SPAN - e / u, f"{moved:.2f}", (core.TURN_SPAN - moved) / core.TURN_SPAN), calm]\n'
         '        s = share[max(0, m - core.SHARE_MIN + 1):m + 1]\n'
         '        s = s[[_ok(v) for v in s]]\n'
         '        if len(s):\n'
         '            most = float(max(s if g > 0 else 1 - s))\n'
         '            out["money"] = [_cond(f"{other} took {share_of(core.MONEY_SHARE)} of the money of half an hour", most >= core.MONEY_SHARE - e, share_of(most), (core.MONEY_SHARE - most) / (core.MONEY_SHARE - .5)),\n'
         '                            past(core.MONEY_HIGH), calm]\n'
         '        return out\n'
         '    if part == "trap":\n'
         "        q0 = -q0                                           # calls' side of it\n"
         '        calm = _cond(f"calls not the cheap side by more than {core.TRAP_QUIET:g}", q0 <= core.TRAP_QUIET + e, say0(q0), (q0 - core.TRAP_QUIET) / float(cfg["quiet_in"]))\n'
         '        o, pc, r1, out = float(d.o[0]), d.pc, d.r1, {}\n'
         '        if (o - pc) / u <= -0.1 + e:\n'
         '            v = px - (pc + .125 * u)\n'
         '            out["gap"] = [_cond(f"the lower opening is bought back: {name} closes over {pc + .125 * u:,.0f}", v / u >= -e, _pts(v), pts(v)), calm]\n'
         '        if (o - pc) / u >= 0.2 - e:\n'
         '            top = float(d.h[:m + 1].max())\n'
         '            kinds = [[_cond(f"{name} was well over {w} {v:,.0f}", top >= v + .15 * u - e, _pts(top - v - .15 * u), pts(top - v - .15 * u)),\n'
         '                      _cond("a 3-minute candle closes back under it", px < v - e, _pts(px - v), pts(px - v)), calm] for w, v in (("yesterday\'s high", d.ph), ("the high of three days", d.high3), ("R1", r1))]\n'
         '            out["level"] = max(kinds, key=lambda x: _score({"conds": x}))\n'
         '        top = float(d.h[m - m % 5:m + 1].max())            # of the 5-minute candle that is running\n'
         '        out["r1"] = [_cond(f"a 5-minute candle reaches R1 {r1:,.0f}", top >= r1 - .03 * u - e, _pts(top - r1 + .03 * u), pts(top - r1 + .03 * u)),\n'
         '                     _cond("a 5-minute candle closes back under R1", px <= r1 - .05 * u + e, _pts(px - r1 + .05 * u), pts(px - r1 + .05 * u)), calm]\n'
         '        return out\n'
         '    q0 = -q0\n'
         '    return {"": [_cond(f"calls not the cheap side by more than {core.MORNING_QUIET:g}", q0 <= core.MORNING_QUIET + e, say0(q0), (q0 - core.MORNING_QUIET) / float(cfg["quiet_in"]))]}\n'
         '\n'
         '\n'
         'def _ember_way(core, live, m: int, part: str, side: int, E: dict, dark: str) -> dict:\n'
         '    """One way in on one side, for the next minute. E = today\'s signals so far, dark = why there is no reading."""\n'
         '    from app.engine.emc.ember_engine import BUY_TRIES\n'
         '    from app.engine.emc.ember_live import SAY_WAY\n'
         '    d, q, l, book, cfg, hm, nxt, last = live.d, live.quiet, live.loud, live.book, live.cfg, core.hm, m + 1, core.mm(live.cfg["last_signal"])\n'
         '    name = SAY_WAY[part] + ("" if part in ("trap", "morning") else (" call", " put")[side])\n'
         '    gave = next((z for z in sorted(E) if (part, side) in E[z]), None)\n'
         '    candle = lambda first, n, q: q + (first - q) % n       # (the next minute a candle of n minutes closes with)\n'
         '    tried = live.standing(part, side)\n'
         '    if tried is not None and tried["fails"] >= BUY_TRIES and tried["last"] >= m:\n'
         '        no = f"its buy did not go through {BUY_TRIES} times, this signal is left alone"\n'
         '    elif part == "pause":\n'
         '        no = "had its trade of the day" if book.full(part, side) else f"from {hm(core.PLACE_BACK)} on" if nxt < core.PLACE_BACK else None\n'
         '    elif part == "trend":\n'
         '        n, lost = book.count.get((part, 0), 0) + book.count.get((part, 1), 0), book.losing.get(part, 0)\n'
         '        no = f"no more today, {f\'{lost} lost\' if lost >= core.TREND_LOSERS else f\'{n} trades\'} already" if book.full(part, side) else \\\n'
         '            f"from {hm(core.TREND_FROM + 4)} on" if nxt < core.TREND_FROM + 4 else f"none after {cfg[\'last_signal\']}" if candle(4, 5, nxt) > last else None\n'
         '    elif part == "turn":\n'
         '        no = f"its signal of the day was at {hm(gave)}" if gave is not None else f"from {hm(core.TURN_FROM)} on" if nxt < core.TURN_FROM else f"none after {hm(core.TURN_UNTIL)}" if nxt > core.TURN_UNTIL else None\n'
         '    elif part == "trap":\n'
         '        no = f"no more today, {core.TRAP_MAX} trades already" if book.full(part, side) else None\n'
         '    else:\n'
         '        ask = next((z for z in core.MORNING_AT if z >= nxt), None)\n'
         '        no = "only on the day the contract ends" if d.left else "none today, yesterday was not a calm day" if not calm_before(core, d) else f"its signal was at {hm(gave)}" if gave is not None else \\\n'
         '            f"decided by {hm(core.MORNING_AT[-1])}" if ask is None else None\n'
         '    if no:\n'
         '        return _path(name, no=no)\n'
         '    if (part in ("pause", "trend") and not _ok(q[m])) or (part == "trend" and not _ok(l[m])):\n'
         '        return _path(name, unknown=dark)\n'
         '    see = lambda z: ember_conds(core, {"N": "NIFTY", "S": "Sensex"}[live.ix], d, q, l, live.share, z, cfg, part, side)\n'
         '    alts = see(m)\n'
         '    if part == "trap":                                     # each of its three kinds has a first time only, and its own hours\n'
         '        had = {k for z in core._traps(d, m) for k, x in see(z).items() if all(c["ok"] for c in x[:-1])}\n'
         '        shut = {"gap": nxt > 135 or bool(((d.c[:m + 1] - d.pc) / d.u >= .125 - core.EPS).any()), "level": candle(8, 3, max(nxt, 8)) > last, "r1": candle(4, 5, max(nxt, 14)) > min(195, last)}\n'
         '        alts = {k: x for k, x in alts.items() if k not in had and not shut[k]}\n'
         '        if not alts:\n'
         '            return _path(name, no="none of its three kinds can come any more today")\n'
         '    if part == "turn" and not alts:\n'
         '        return _path(name, unknown=dark)\n'
         '    ways = [_path(name, conds=x + ([_cond(f"decided at {hm(ask)}", False, f"in {ask - m} min", (ask - m) / FAR_MIN)] if part == "morning" else [])) for x in alts.values()]\n'
         '    return max(ways, key=_score)\n'
         '\n'
         '\n'
         'def ember_wait(eng, mgr, now: int) -> dict:\n'
         '    from app.engine.emc import ember_core as core\n'
         '    shut = _closed_door("EMC_V1", eng, mgr, now)\n'
         '    if shut:\n'
         '        return shut\n'
         '    live, m = eng.live, eng.next_m - 1\n'
         '    d, cfg, lost = live.d, live.cfg, sum(live.book.losing.values())\n'
         '    if m + 1 > core.mm(cfg["last_signal"]):\n'
         '        return _blocked("EMC_V1", f"no new trades after {cfg[\'last_signal\']}")\n'
         '    if live.book.done:\n'
         '        return _blocked("EMC_V1", f"nothing more is bought today, {lost} trades lost already")\n'
         '    if not d.ready or not _ok(d.c[m]):\n'
         '        return _unknown("EMC_V1", "the first minutes of the day are being read")\n'
         '    E, dark = core.signals(d, live.quiet, live.loud, live.share, cfg, live.parts, upto=m), eng.waits_for() or "the reading of the option prices is missing"\n'
         '    puts = d.left <= int(cfg["put_left"])\n'
         '    paths = [_ember_way(core, live, m, p, s, E, dark) for p in live.parts for s in ((1,) if p in ("trap", "morning") else (0, 1)) if s == 0 or puts]\n'
         '    if not puts and live.parts:\n'
         '        paths.append(_path("Puts", no=f"only with at most {cfg[\'put_left\']} sessions left to the expiry, today {d.left}"))\n'
         '    return _entry("EMC_V1", paths, **_told(eng, live, m))\n'
         '\n'
         '\n'
         'def _ember_lines(eng, live, pos) -> Tuple[List[dict], Optional[str], Optional[float], bool, List[str]]:\n'
         '    """Ember\'s sales that the index, the reading and the averages decide: (what has to hold, what is missing, the index now, is one of them near, the same in short)."""\n'
         '    from app.engine.emc import ember_core as core\n'
         '    h, m, name = live.hold, eng.next_m - 1, {"N": "NIFTY", "S": "Sensex"}[live.ix]\n'
         '    if h is None:\n'
         '        return [], "the day\'s rules have not taken the trade up yet", None, False, []\n'
         '    part, g, lv = h["leg"], 1 - 2 * h["side"], live.levels()\n'
         '    spot, stop, goal, items, near, say = lv["index_now"], lv["index_stop"], lv["index_target"], [], False, []\n'
         '    if part in ("pause", "trend", "trap"):\n'
         '        if stop is None or not _ok(stop, spot):\n'
         '            return items, f"the {name} price at its signal is missing", spot, near, say\n'
         '        gap = spot - stop\n'
         '        items.append(WT._item(f"{name} must stay {(\'above\', \'below\')[h[\'side\']]} {stop:,.0f}", bool(gap * g > core.EPS * live.u), WT._pts(gap)))\n'
         '        near = bool(abs(gap) <= spot * WT.NEAR_PCT / 100)\n'
         '        say.append(f"{name} {abs(gap):,.1f} pts from its mark" if gap * g > 0 else f"{name} is at its mark")\n'
         '    if goal is not None:\n'
         '        items.append(WT._item(f"{name} closes at {goal:,.0f} or {(\'higher\', \'lower\')[h[\'side\']]}: sold, far enough", None, f"{abs(goal - spot):,.1f} pts to go"))\n'
         '    if part == "pause":\n'
         '        v, need = float(live.quiet[m]) * g, float(live.cfg["quiet_out"])\n'
         '        if not _ok(v):\n'
         '            return items, eng.waits_for() or "the reading of the option prices is missing", spot, near, say\n'
         '        items.append(WT._item(f"{(\'calls\', \'puts\')[h[\'side\']]} must stay the cheap side by {need:g}", v >= need - core.EPS, f"now {v:+.2f}"))      # ("now": a reading is no distance)\n'
         '        near = near or v - need <= NEAR_READ\n'
         '        say.append(f"cheap side {v:+.2f}, sold under {need:g}")\n'
         '    k = (m + 1) // 5 - 1\n'
         '    if part == "trend" and k >= 0:\n'
         '        gap = float(live.d.up[k])\n'
         '        if not _ok(gap):\n'
         '            return items, "the 5-minute averages are missing", spot, near, say\n'
         '        items.append(WT._item(f"5-minute average 7 must stay {(\'over\', \'under\')[h[\'side\']]} average 20", not gap * g < 0, WT._pts(gap)))\n'
         '        near = near or abs(gap) <= spot * WT.NEAR_PCT / 100\n'
         '        say.append(f"averages {abs(gap):,.1f} pts apart" if not gap * g < 0 else "averages crossed back")\n'
         '    return items, None, spot, near, say\n'
         '\n'
         '\n'
         '# ───────────────────────────── the open trade ─────────────────────────────\n'),
        ('                                  f"slow exit from a close at ₹{h[\'arm\']:,.2f} on", None))\n',
         '                                  f"slow exit from a close at ₹{h[\'arm\']:,.2f} on", None))\n'
         '    lines, close_by, say = [line] if line else [], False, []\n'
         '    if sid == "EMC_V1" and not pos.carried:   # ── EMBER_F_20270101 ── Ember: the index, the reading of the option prices, the averages\n'
         '        lines, gone, spot, close_by, say = _ember_lines(eng, live, pos) if live is not None else ([], "the days before today are still being read", None, False, [])\n'
         '        missing = missing or gone\n'
         '        items[:0] = lines\n'),
        ('    # the clock\n'
         '    if sid == "BB_V3":\n',
         '    # the clock\n'
         '    if sid == "EMC_V1":\n'
         '        out_m = eng._out_by(pos)\n'
         '    elif sid == "BB_V3":\n'),
        ('    flip = line is not None and line["ok"] is False\n',
         '    flip = any(i["ok"] is False for i in lines)\n'),
        ('    near = used >= WT.NEAR_USED or (left is not None and left <= SOON_MIN) or \\\n',
         '    near = used >= WT.NEAR_USED or close_by or (left is not None and left <= SOON_MIN) or \\\n'),
        ('    bits = [f"SuperTrend {abs(gap):,.1f} pts away" if not flip else "SuperTrend passed"] if gap is not None else []\n',
         '    bits = [f"SuperTrend {abs(gap):,.1f} pts away" if not flip else "SuperTrend passed"] if gap is not None else say\n'),
        ('WAIT = {"BB_V3": beacon_wait, "SNX_V1": sphinx_wait}\n',
         'WAIT = {"BB_V3": beacon_wait, "SNX_V1": sphinx_wait, "EMC_V1": ember_wait}\n'),
    ],
    'backend/app/backtest/replay/live_replay.py': [
        ('OWN_BACK_DAYS = 7               # calendar days of the index before the trade (nothing of theirs is drawn that needs a longer run-up)\n',
         'OWN_BACK_DAYS = 7               # calendar days of the index before the trade (nothing of theirs is drawn that needs a longer run-up)\n'
         "EMBER_BACK_DAYS = 30            # ── EMBER_F_20270101 ── Ember's index level on the Sensex chart needs the 14 sessions before\n"),
        ('            SL.deep_update(cfg, saved)\n',
         '            SL.deep_update(cfg, saved)\n'
         '            if sid == "EMC_V1":   # ── EMBER_F_20270101 ── a file of the edition before is the new one\'s, as the loader reads it\n'
         '                cfg = SL.ember_settings(saved)\n'),
        ('            sdays = _sessions(d0 - timedelta(days=OWN_BACK_DAYS if own else WARM_CAL_DAYS + 3 * max(0, prev_sessions)), d1)\n',
         '            back = (EMBER_BACK_DAYS if prev_sessions else OWN_BACK_DAYS) if own else WARM_CAL_DAYS + 3 * max(0, prev_sessions)   # ── EMBER_F_20270101 ──\n'
         '            sdays = _sessions(d0 - timedelta(days=back), d1)\n'),
        ('def _own_index(sid: str) -> Optional[str]:\n',
         '# ── EMBER_F_20270101 ── (TD-438) Ember trades NIFTY and Sensex: symbol = its contract, or the name of its index\n'
         'def _own_index(sid: str, symbol: str = "") -> Optional[str]:\n'),
        ('    return (OV.UNDERLYING_SOURCE.get(sid) or {}).get("corpus")\n',
         '    return OV.source_of(sid, symbol).get("corpus")\n'
         '\n'
         '\n'
         'def _index_of(sid: str, cfg: dict, d: date) -> str:\n'
         '    """── EMBER_F_20270101 ── The index Ember trades on day d: what its running engine says, else the calendar and its Settings. "" = not Ember."""\n'
         '    if sid != "EMC_V1":\n'
         '        return ""\n'
         '    try:\n'
         '        from app.backtest.replay.engine_readings import _engine\n'
         '        eng = _engine(sid)[0]\n'
         '        if eng is not None and eng.live is not None and eng.day == d:\n'
         '            return {"S": "SENSEX"}.get(eng.live.ix, "NIFTY")\n'
         '        from app.parity.parity_core import ember_index\n'
         '        return {"S": "SENSEX"}.get(ember_index(d, cfg), "NIFTY")\n'
         '    except Exception:\n'
         '        return "NIFTY"\n'),
        ('    return str((OV.UNDERLYING_SOURCE.get(sid) or {}).get("underlying") or underlying)\n',
         '    return str(OV.source_of(sid, underlying).get("underlying") or underlying)\n'),
        ('def _index_file(sid: str) -> str:\n',
         'def _index_file(sid: str, symbol: str = "") -> str:\n'),
        ('    own = Path(main).parent / "corpus" / f"{_own_index(sid)}.db"\n',
         '    own = Path(main).parent / "corpus" / f"{_own_index(sid, symbol)}.db"\n'),
        ('    cfg, cfg_note = live_cfg(sid)\n'
         '    underlying = str(_own_index(sid) or cfg.get("underlying") or "NIFTY").upper()   # ── REPLAY_OWN_INDEX_20261228 ──\n'
         '    if underlying not in RC.INDEX_UNDERLYINGS:\n'
         '        underlying = "NIFTY"\n'
         '    cfg["underlying"] = underlying\n'
         '    now, today = _now_ts(), _today()\n',
         '    cfg, cfg_note = live_cfg(sid)\n'
         '    now, today = _now_ts(), _today()\n'),
        ('        D = prev[-1] if prev else today\n'
         '    path, own = _index_file(sid), own_file(underlying)   # ── REPLAY_OWN_INDEX_20261228 ──\n',
         '        D = prev[-1] if prev else today\n'
         '    at = _index_of(sid, cfg, D)   # ── EMBER_F_20270101 ──\n'
         '    underlying = str(_own_index(sid, at) or cfg.get("underlying") or "NIFTY").upper()   # ── REPLAY_OWN_INDEX_20261228 ──\n'
         '    if underlying not in RC.INDEX_UNDERLYINGS:\n'
         '        underlying = "NIFTY"\n'
         '    cfg["underlying"] = underlying\n'
         '    path, own = _index_file(sid, at), own_file(underlying)   # ── REPLAY_OWN_INDEX_20261228 ──\n'),
        ("    # ── TRADE_REPLAY_LVB_20261030 ── today's entries (a filled setup is consumed),\n"
         '    # handed to the explainer on the context (STRAT_PRUNE_20261216: LVB levels gone)\n'
         '    entries = _entries_on(sid, D_eff)\n'
         '\n'
         '    def _explain(ctx):\n'
         '        ctx.rp_entries = entries\n'
         '        return WT.explain(sid, ctx, now, (now - now % 60) if live_now else None)\n'
         '    run["explain"] = _explain\n',
         '    run["explain"] = lambda ctx: WT.explain(sid, ctx, now, (now - now % 60) if live_now else None)\n'),
        ('    return out\n'
         '\n'
         '\n'
         'def _entries_on(sid: str, d: date) -> List[int]:\n'
         '    """── TRADE_REPLAY_LVB_20261030 ── entry times of this strategy\'s trades on day d\n'
         '    (both pages\' rows)."""\n'
         '    out: List[int] = []\n'
         '    try:\n'
         '        for scope in SCOPES:\n'
         '            for r in load_rows(scope):\n'
         '                et = _num(r.get("entry_time"))\n'
         '                if et is not None and _sid_of(r, scope) == sid and RC.ist_date(int(et)) == d:\n'
         '                    out.append(int(et))\n'
         '    except Exception:\n'
         '        pass\n'
         '    return sorted(set(out))\n'
         '\n'
         '\n'
         '# ─────────────────────────────────────────────────────────────────────\n'
         '# entry point\n',
         '    return out\n'
         '\n'
         '\n'
         '# ─────────────────────────────────────────────────────────────────────\n'
         '# entry point\n'),
        ('    underlying = str(_own_index(sid) or cfg.get("underlying") or legs[0].get("underlying") or "NIFTY").upper()   # ── REPLAY_OWN_INDEX_20261228 ──\n',
         '    at = legs[0]["tradingsymbol"]   # ── EMBER_F_20270101 ──\n'
         '    underlying = str(_own_index(sid, at) or cfg.get("underlying") or legs[0].get("underlying") or "NIFTY").upper()   # ── REPLAY_OWN_INDEX_20261228 ──\n'),
        ('    cfg["underlying"] = underlying\n'
         '\n'
         '    path, own = _index_file(sid), own_file(underlying)   # ── REPLAY_OWN_INDEX_20261228 ──\n'
         '    notes: List[str] = []\n',
         '    cfg["underlying"] = underlying\n'
         '\n'
         '    path, own = _index_file(sid, at), own_file(underlying)   # ── REPLAY_OWN_INDEX_20261228 ──\n'
         '    notes: List[str] = []\n'),
        ('        if underlying == "NIFTY" or _own_index(sid):\n',
         '        if underlying == "NIFTY" or _own_index(sid, at):\n'),
        ('        legs: Dict[str, List[dict]] = {}\n',
         '        legs: Dict[Tuple[str, str], List[dict]] = {}\n'),
        ('                if not _own_index(sid):\n',
         '                ix = _own_index(sid, r.get("tradingsymbol") or r.get("symbol") or "")   # ── EMBER_F_20270101 ── Ember\'s Sensex options too\n'
         '                if not ix:\n'),
        ('                    legs.setdefault(sid, []).append(t)\n'
         '        for sid, ts in legs.items():\n'
         '            said += ensure_candles(ts, _own_index(sid), main=_index_file(sid))\n',
         '                    legs.setdefault((sid, ix), []).append(t)\n'
         '        for (sid, ix), ts in legs.items():\n'
         '            said += ensure_candles(ts, ix, main=_index_file(sid, ix))\n'),
    ],
    'backend/app/backtest/replay/overlays.py': [
        ('    "SNX_V1": {"underlying": "SENSEX", "corpus": "SENSEX"},        # ── SNX_V1_20261228 ── index spot, from corpus/SENSEX.db\n'
         '}\n'
         '\n',
         '    "SNX_V1": {"underlying": "SENSEX", "corpus": "SENSEX"},        # ── SNX_V1_20261228 ── index spot, from corpus/SENSEX.db\n'
         '}\n'
         '\n'
         '\n'
         'def source_of(sid: str, symbol: str = "") -> dict:\n'
         '    """── EMBER_F_20270101 ── (TD-438) Where the index of this trade comes from: by the strategy, and for Ember, which trades NIFTY and\n'
         '    Sensex, by the contract (or the index\'s name). {} = NIFTY out of backtest.db."""\n'
         '    if sid == "EMC_V1" and str(symbol or "").upper().startswith("SENSEX"):\n'
         '        sid = "SNX_V1"\n'
         '    return UNDERLYING_SOURCE.get(sid) or {}\n'
         '\n'),
        ('    from app.backtest.emc.backtest_emc_runner import _merge_cfg, option_warm_bars\n',
         '    from app.backtest.emc.backtest_emc_runner import _merge_cfg, older_rules, option_warm_bars\n'
         '    if not older_rules(ctx.cfg):                          # ── EMBER_F_20270101 ──\n'
         '        return _ember(ctx)\n'),
        ('\n'
         '\n'
         '# ════════════════════════════════════════════════════════\n',
         '\n'
         '\n'
         "# ── EMBER_F_20270101 ── (TD-438) Ember's Edition F: the index traded that day, NIFTY or Sensex, with its 5-minute averages 7 and 20, and the\n"
         '# index level at which the option is sold. The stop and the target are on the option.\n'
         'def _ember(ctx) -> dict:\n'
         '    from app.backtest.emc.ember_runner import PART_WORDS\n'
         '    from app.engine.emc import ember_core as core\n'
         '    from app.engine.emc.ember_live import EmberDay\n'
         '    cfg, t, says = {**core.FLAT_DEFAULTS, **ctx.cfg}, ctx.primary(), str(ctx.primary().get("condition") or "")\n'
         '    avg, lines, seen = core.Averages(), ([], []), {}\n'
         '    for d in ctx.corpus.spot_days_before(ctx.days[0], DEEP_WARM) + ctx.days:\n'
         '        t0, last = day_start(d) + SESSION_OPEN_MIN * 60, d == ctx.days[-1]\n'
         '        rows = {(int(r["ts"]) - t0) // 60: (r["open"], r["high"], r["low"], r["close"]) for r in ctx.corpus.spot_1m(d)}\n'
         '        have = [m for m in rows if 0 <= m < core.NB]\n'
         '        if len(have) < (1 if last else core.MIN_CANDLES):  # the rules do not count such a session\n'
         '            continue\n'
         '        upto = max(have) if last else core.NB - 1          # the last one may still be running\n'
         '        seen[d] = x = core.index_day(rows, upto)\n'
         '        for k in range((upto + 1) // 5):\n'
         '            avg.close(x[5 * k:5 * k + 5, 3])\n'
         '            if d in ctx.days:\n'
         '                lines[0].append([t0 + 300 * k, float(avg.fast)])\n'
         '                lines[1].append([t0 + 300 * k, float(avg.slow)])\n'
         '    ovs = [{"type": "line", "id": i, "label": f"EMA {n}", "color": c, "tf": 5, "points": p}\n'
         '           for i, n, c, p in (("ema_fast", 7, "a", lines[0]), ("ema_slow", 20, "b", lines[1]))]\n'
         '    part = next((p for p, w in PART_WORDS.items() if says.split(" · ")[0] in (p, w)), None)\n'
         '    d0 = ist_date(int(t["entry_ts"]))\n'
         '    if part and d0 in seen:\n'
         '        t0, m = day_start(d0) + SESSION_OPEN_MIN * 60, _entry_minute(t) - SESSION_OPEN_MIN\n'
         '        ix, sig = "S" if ctx.underlying == "SENSEX" else "N", says.split("signal ")[1][:5] if "signal " in says else core.hm(m - 1)\n'
         '        live = EmberDay(ix, cfg, [x for d, x in seen.items() if d < d0], 0)\n'
         '        for i, row in enumerate(seen[d0]):\n'
         '            live.add(ix, i, row)\n'
         '        live.bought(part, 0 if t.get("instrument_type") == "CE" else 1, core.mm(sig), float(t["entry_price"]), m)\n'
         '        for k, w, c in (("index_stop", "index stop", "loss"), ("index_target", "index target", "profit")):\n'
         '            v = live.levels()[k]\n'
         '            if v is not None and v == v:                   # (not without the 14 sessions the usual day range is made of)\n'
         '                ovs.append({"type": "level", "label": f"{w} {v:,.2f}", "value": round(v, 2), "color": c, "dash": True, "from_ts": int(t["entry_ts"]),\n'
         '                            "to_ts": int(t.get("exit_ts") or t0 + live.out_by() * 60)})\n'
         '    how = {"pause": "sold when its reading is gone", "trend": "sold when the averages cross back", "trap": f"sold after {core.TRAP_HOLD} minutes"}.get(\n'
         '        part, f"target {cfg[\'target_pct\']:g}%")\n'
         '    return {"spot_tf": 5, "spot_overlays": ovs,\n'
         '            "parity": {"tier": "converged", "detail": "the averages of the rules, warmed on the sessions before; the two readings of the option crowd are not drawn"},\n'
         '            "config_brief": f"Ember · {PART_WORDS[part]} · {how}, stop {cfg[\'stop_pct\']:g}%, out {cfg[\'out\']}" if part else\n'
         '                            "Ember · 5-minute averages 7 and 20 · one trade at a time"}\n'
         '\n'
         '\n'
         '# ════════════════════════════════════════════════════════\n'),
    ],
    'backend/app/backtest/replay/replay_core.py': [
        ('    under_src = OV.UNDERLYING_SOURCE.get(sid)       # e.g. BB → BANKNIFTYFUT bars\n',
         '    under_src = OV.source_of(sid, legs[0].get("tradingsymbol"))       # e.g. BB → BANKNIFTYFUT bars · ── EMBER_F_20270101 ── by the contract too\n'),
    ],
    'backend/app/backtest/replay/test_live_replay.py': [
        ('# ── TRADE_REPLAY_LVB_20261030 ── + LVB levels (lvb_conditions), EMC setups\n'
         '# consumed by a fill and the daily cap, money/timed formatting.\n',
         '# ── TRADE_REPLAY_LVB_20261030 ── + money/timed formatting.\n'),
        ('      or "since 0" in wt["headline"], wt["headline"])\n',
         '      or "since 0" in wt["headline"], wt["headline"])\n'
         "# ── EMBER_F_20270101 ── Ember, Edition F: its reading comes from the running engine (test_readings_ember.py), like Beacon's and Sphinx's. The day is one on which\n"
         "# Sensex's weekly contract ends (a Tuesday in 2025), so the switch is off here: the candles of this suite are NIFTY's\n"
         '(SL.STRATEGY_DIR / "EMC_V1.json").write_text(json.dumps({"edition": "F", "sensex_expiry_on": False}))\n'),
        ('gap = last_line(w, "EMA 7") - last_line(w, "EMA 20")\n'
         'check("EMC: EMA7−EMA20 gap = the chart\'s lines", wt["items"][0]["value"] == f"{gap:+,.1f}", (wt["items"][0], gap))\n'
         'check("EMC: names the next arming cross", ("DOWN" if gap > 0 else "UP") in wt["headline"] or "armed" in wt["headline"], wt["headline"])\n',
         'check("Ember without a running engine: not known, and why; the chart has its 5-minute averages 7 and 20", wt["status"] == "unknown" and "not running in this app" in wt["headline"]\n'
         '      and wt["meter"]["score"] is None and last_line(w, "EMA 7") is not None and last_line(w, "EMA 20") is not None, (wt, [o.get("label") for o in w["spot"]["overlays"]]))\n'),
        ('for _sid in ("TMA_V2", "VET_V1", "EMC_V1", "TMA_V1"):\n',
         'for _sid in ("TMA_V2", "VET_V1", "TMA_V1"):\n'),
        ('# EMC open BUY CE (paper_trades) with SL −31 / TP +100\n',
         "# ── EMBER_F_20270101 ── an open trade of Ember's that its engine has not taken up (none runs here): not known, never calm\n"),
        ('paper_row("EMC-OPEN", "EMC_V1", CE, "CE", "LONG", ts_of(D25, 10, 40), _emc_ep, sl=_emc_ep - 31, tp=_emc_ep + 100)\n',
         'paper_row("EMC-OPEN", "EMC_V1", CE, "CE", "LONG", ts_of(D25, 10, 40), _emc_ep, sl=round(_emc_ep * .7, 2), tp=0)\n'),
        ('r = hold("EMC-OPEN", 11, 2, _emc_ep - 10)\n'
         'h = r["waiting"]\n'
         'egap = last_line(r, "EMA 7") - last_line(r, "EMA 20")\n'
         'xo = [x for x in h["items"] if x["text"].startswith("XOVER")]\n'
         'check("EMC open: SL / TP / EOD items", any(x["text"].startswith("SL ") for x in h["items"]) and\n'
         '      any(x["text"].startswith("TP ") for x in h["items"]) and any("EOD square-off 15:15" in x["text"] for x in h["items"]), h["items"])\n'
         'sl = [x for x in h["items"] if x["text"].startswith("SL ")][0]\n'
         'check("EMC: long SL 31 below entry, LTP 10 below → 21 away, 32% of the way", sl["value"].startswith("21.00 away")\n'
         '      and "32% of the way" in sl["value"], sl)\n'
         '# ── LEG_BAR_20261120\n'
         '_tp = [x for x in h["items"] if x["text"].startswith("TP ")][0]\n'
         '_b = sl.get("bar") or {}\n'
         'check("TC-LEGBAR-0002 EMC: SL and TP items of one leg carry the same bar (SL −31, TP +100, LTP −10, entry)",\n'
         '      _b and _b == _tp.get("bar") and _b["sl"] == round(_emc_ep - 31, 2) and _b["tp"] == round(_emc_ep + 100, 2)\n'
         '      and _b["tp_label"] == "TP" and _b["ltp"] == round(_emc_ep - 10, 2) and _b["entry"] == round(_emc_ep, 2), (_b, _tp))\n'
         'check("EMC: XOVER item (if xover_exit on) = the chart\'s spot EMA gap", (not xo) or xo[0]["value"] == f"{egap:+,.1f}", (xo, egap))\n',
         'h = hold("EMC-OPEN", 11, 2, _emc_ep - 10)["waiting"]\n'
         'check("Ember open, no engine: exit pressure not known, and why", h.get("mode") == "hold" and h["status"] == "unknown" and "has not taken this trade up" in h["headline"] and h["meter"]["score"] is None, h)\n'),
        ('paper_row("ORB-OPEN", "ORB_V1", SYMS["atm_pe"], "PE", "LONG", ts_of(D25, 10, 0), px(SYMS["atm_pe"], ts_of(D25, 10, 0)), sl=40.0, tp=160.0)\n',
         '_orb_ep = px(CE, ts_of(D25, 10, 0))\n'
         'paper_row("ORB-OPEN", "ORB_V1", CE, "CE", "LONG", ts_of(D25, 10, 0), _orb_ep, sl=_orb_ep - 31, tp=_orb_ep + 100)\n'),
        ('r = hold("ORB-OPEN", 11, 2, 80.0)\n',
         'r = hold("ORB-OPEN", 11, 2, _orb_ep - 10)\n'),
        ('      "not tracked" in r["waiting"]["headline"] and any(x["text"].startswith("SL 40.00") for x in r["waiting"]["items"]), r["waiting"])\n',
         '      "not tracked" in r["waiting"]["headline"] and any(x["text"].startswith(f"SL {_orb_ep - 31:,.2f}") for x in r["waiting"]["items"]), r["waiting"])\n'
         'sl = [x for x in r["waiting"]["items"] if x["text"].startswith("SL ")][0]\n'
         'check("ORB: long SL 31 below entry, LTP 10 below → 21 away, 32% of the way", sl["value"].startswith("21.00 away")\n'
         '      and "32% of the way" in sl["value"], sl)\n'
         '# ── LEG_BAR_20261120\n'
         '_tp = [x for x in r["waiting"]["items"] if x["text"].startswith("TP ")][0]\n'
         '_b = sl.get("bar") or {}\n'
         'check("TC-LEGBAR-0002 ORB: SL and TP items of one leg carry the same bar (SL −31, TP +100, LTP −10, entry)",\n'
         '      _b and _b == _tp.get("bar") and _b["sl"] == round(_orb_ep - 31, 2) and _b["tp"] == round(_orb_ep + 100, 2)\n'
         '      and _b["tp_label"] == "TP" and _b["ltp"] == round(_orb_ep - 10, 2) and _b["entry"] == round(_orb_ep, 2), (_b, _tp))\n'),
        ('for _key, _ltp in (("tma2_trades:1", round(_ep * 1.2, 2)), (_vk, 80.0), (_tk, 80.0), ("EMC-OPEN", _emc_ep - 10)):\n'
         '    _r = hold(_key, 11, 2, _ltp)\n'
         '    _m.append((_key, _r["waiting"]))\n'
         'for _key, _w in _m:\n'
         '    mt = _w.get("meter") or {}\n'
         '    conds = [i for i in _w["items"] if i.get("role") == "cond"]\n'
         '    check(f"meter {_key}: exit/hold side, 0–100 score, word from the 5 levels",\n'
         '          mt.get("side") in ("exit", "hold") and 0 <= mt.get("score", -1) <= 100\n'
         '          and mt.get("word") in ("calm", "watch", "close", "imminent", "due"), mt)\n'
         '    check(f"meter {_key}: flipped count = ✗ hold conditions in the checklist",\n'
         '          mt.get("flipped") == sum(1 for c in conds if c["ok"] is False) and mt.get("of") == len(conds), (mt, conds))\n'
         '    check(f"meter {_key}: status drives it — EXIT DUE → 100/due, EXIT NEAR → ≥ 70",\n'
         '          (_w["status"] != "exit" or (mt["score"] == 100 and mt["word"] == "due"))\n'
         '          and (_w["status"] != "near" or mt["score"] >= 70), (_w["status"], mt))\n'
         '_tp = [_w for k, _w in _m if k == "tma2_trades:1"][0]\n'
         '_tpi = [i for i in _tp["items"] if i["text"].startswith("TP ")][0]\n'
         'check("meter: TP progress = the TP item\'s % of the way", _tp["meter"].get("tp_pct") == int(_tpi["value"].split("% of the way")[0].split()[-1]) or\n'
         '      (_tp["meter"].get("tp_pct") is None and "0% of the way" in _tpi["value"]), (_tp["meter"], _tpi))\n'
         '# ── TRADE_REPLAY_METER_FIX1_20261030 ──\n'
         '_vw = [_w for k, _w in _m if k == _vk][0]\n'
         '_vg = []\n'
         'for _i in _vw["items"]:\n'
         '    if _i["text"].startswith("EMA") and _i.get("value"):\n'
         '        _vg.append(abs(float(_i["value"].replace(",", "").replace("−", "-"))))\n'
         '    if _i["text"].startswith("flip to") and "(" in str(_i.get("value")):\n'
         '        _vg.append(abs(float(_i["value"].split("(")[1].rstrip(")").replace(",", "").replace("−", "-"))))\n'
         '_edge = float(_vw["meter"]["reason"].split("edge ")[1].split(" pts")[0].replace(",", "")) if "edge " in _vw["meter"]["reason"] else None\n'
         'check("VET meter: the edge is the nearest EMA / channel distance — never the condition state \'now +1\'",\n'
         '      _edge is not None and abs(_edge - min(_vg)) < 0.051, (_vw["meter"], _vg))\n'
         '_ts = hold("TSG-O1", 11, 2, 80.0, live=False)["waiting"]["meter"]\n'
         'check("TSG meter: basket MTM and room to the MTM SL in the reason (not the headline)",\n'
         '      "MTM" in _ts["reason"] and ("SL room" in _ts["reason"] or "exit" in _ts["reason"]) and "In trade since" not in _ts["reason"], _ts)\n'
         '_ww = watch("TMA_V2", 11, 2)["waiting"]\n'
         'mt = _ww["meter"]\n'
         'conds = [i for i in _ww["items"] if i.get("role") == "cond"]\n'
         '_side = lambda tag: [c for c in conds if c["text"].startswith(tag + " ·")]                      # noqa: E731\n'
         '_shared = [c for c in conds if not (c["text"].startswith("E1 ·") or c["text"].startswith("E2 ·"))]\n'
         '_best = max((_side("E1"), _side("E2")), key=lambda g: sum(1 for c in g if c["ok"]) / max(1, len(g))) if (_side("E1") or _side("E2")) else []\n'
         'check("entry meter: side entry, counts the CLOSEST direction only (+ shared items), gates excluded",\n'
         '      mt.get("side") == "entry" and mt.get("of") == len(_best) + len(_shared)\n'
         '      and mt.get("in_place") == sum(1 for c in _best + _shared if c["ok"] is True)\n'
         '      and not any(i.get("role") == "cond" and ("window" in i["text"] or "extension" in i["text"]) for i in _ww["items"]), (mt, conds))\n'
         '_we = watch("EMC_V1", 11, 2)["waiting"]\n'
         'check("entry meter: EMC (no ✓/✗ conditions) uses the gap to the next cross", _we["meter"]["side"] == "entry"\n'
         '      and ("gap to the cross" in _we["meter"]["reason"] or "armed" in _we["meter"]["reason"]), _we["meter"])\n'
         '_wv = watch("VET_V1", 11, 2)["waiting"]\n'
         'check("entry meter: VET groups +1 / −1 needs separately", _wv["meter"]["side"] == "entry" and _wv["meter"]["of"] in (2, 3), _wv["meter"])\n'
         '_g = _wv["meter"]["reason"].split("nearest ")[-1].split(" pts")[0].replace(",", "") if "nearest" in _wv["meter"]["reason"] else "0"\n'
         'check("entry meter: VET nearest gap is the channel distance, not the close price", float(_g) < 1000, _wv["meter"])\n'
         'check("entry meter: reason names in-place count and nearest gap", f"{mt[\'in_place\']}/{mt[\'of\']} in place" in mt["reason"], mt)\n'
         '_wb = watch("TMA_V2", *_TMA_SHUT)["waiting"]          # TMA2_TEST_WINDOW_20261212 (DEF-154)\n'
         'check(f"entry meter: entry window closed (after {_tma_end}) → blocked, ≤ 10", _wb["meter"]["word"] == "blocked" and _wb["meter"]["score"] <= 10, _wb["meter"])\n'
         'check("entry meter: time-based strategy → side timed", watch("TSG_V1", 11, 2)["waiting"]["meter"]["side"] == "timed")\n'
         'check("entry meter: untracked strategy → side none", watch("ORB_V1", 11, 2)["waiting"]["meter"]["side"] == "none")\n'
         '# ── TRADE_REPLAY_LVB_20261030 ── EMC: a FILLED setup is consumed; daily trade cap\n'
         '_we2 = watch("EMC_V1", 11, 2)["waiting"]\n'
         '_arm = [e for e in _we2["events"] if "armed a" in e]\n'
         '_last_arm = _arm[-1].split()[0] if _arm else None\n'
         'if _last_arm and _last_arm <= "10:40":\n'
         '    check("EMC: the arming cross before the 10:40 entry is reported as USED, not armed",\n'
         '          "was used by the 10:40 entry" in _we2["headline"] and _we2["status"] == "waiting", _we2["headline"])\n'
         'else:\n'
         '    check("EMC: no stale \'armed\' setup once an entry followed it", "armed a" not in _we2["headline"] or _we2["status"] == "ready", _we2["headline"])\n'
         'check("EMC: today\'s entry listed as consuming its setup", any("10:40 entry — setup consumed" in e for e in _we2["events"]), _we2["events"])\n'
         '(SL.STRATEGY_DIR / "EMC_V1.json").write_text(json.dumps({"max_trades_per_day": 1}))\n'
         '_wc = watch("EMC_V1", 11, 2)["waiting"]\n'
         'check("EMC: daily trade cap reached → blocked (1/1)", _wc["status"] == "blocked" and "cap reached (1/1)" in _wc["headline"]\n'
         '      and _wc["meter"]["word"] == "blocked", (_wc["headline"], _wc["meter"]))\n',
         'for _key, _ltp in (("tma2_trades:1", round(_ep * 1.2, 2)), (_vk, 80.0), (_tk, 80.0), ("ORB-OPEN", _orb_ep - 10)):\n'
         '    _r = hold(_key, 11, 2, _ltp)\n'
         '    _m.append((_key, _r["waiting"]))\n'
         'for _key, _w in _m:\n'
         '    mt = _w.get("meter") or {}\n'
         '    conds = [i for i in _w["items"] if i.get("role") == "cond"]\n'
         '    check(f"meter {_key}: exit/hold side, 0–100 score, word from the 5 levels",\n'
         '          mt.get("side") in ("exit", "hold") and 0 <= mt.get("score", -1) <= 100\n'
         '          and mt.get("word") in ("calm", "watch", "close", "imminent", "due"), mt)\n'
         '    check(f"meter {_key}: flipped count = ✗ hold conditions in the checklist",\n'
         '          mt.get("flipped") == sum(1 for c in conds if c["ok"] is False) and mt.get("of") == len(conds), (mt, conds))\n'
         '    check(f"meter {_key}: status drives it — EXIT DUE → 100/due, EXIT NEAR → ≥ 70",\n'
         '          (_w["status"] != "exit" or (mt["score"] == 100 and mt["word"] == "due"))\n'
         '          and (_w["status"] != "near" or mt["score"] >= 70), (_w["status"], mt))\n'
         '_tp = [_w for k, _w in _m if k == "tma2_trades:1"][0]\n'
         '_tpi = [i for i in _tp["items"] if i["text"].startswith("TP ")][0]\n'
         'check("meter: TP progress = the TP item\'s % of the way", _tp["meter"].get("tp_pct") == int(_tpi["value"].split("% of the way")[0].split()[-1]) or\n'
         '      (_tp["meter"].get("tp_pct") is None and "0% of the way" in _tpi["value"]), (_tp["meter"], _tpi))\n'
         '# ── TRADE_REPLAY_METER_FIX1_20261030 ──\n'
         '_vw = [_w for k, _w in _m if k == _vk][0]\n'
         '_vg = []\n'
         'for _i in _vw["items"]:\n'
         '    if _i["text"].startswith("EMA") and _i.get("value"):\n'
         '        _vg.append(abs(float(_i["value"].replace(",", "").replace("−", "-"))))\n'
         '    if _i["text"].startswith("flip to") and "(" in str(_i.get("value")):\n'
         '        _vg.append(abs(float(_i["value"].split("(")[1].rstrip(")").replace(",", "").replace("−", "-"))))\n'
         '_edge = float(_vw["meter"]["reason"].split("edge ")[1].split(" pts")[0].replace(",", "")) if "edge " in _vw["meter"]["reason"] else None\n'
         'check("VET meter: the edge is the nearest EMA / channel distance — never the condition state \'now +1\'",\n'
         '      _edge is not None and abs(_edge - min(_vg)) < 0.051, (_vw["meter"], _vg))\n'
         '_ts = hold("TSG-O1", 11, 2, 80.0, live=False)["waiting"]["meter"]\n'
         'check("TSG meter: basket MTM and room to the MTM SL in the reason (not the headline)",\n'
         '      "MTM" in _ts["reason"] and ("SL room" in _ts["reason"] or "exit" in _ts["reason"]) and "In trade since" not in _ts["reason"], _ts)\n'
         '_ww = watch("TMA_V2", 11, 2)["waiting"]\n'
         'mt = _ww["meter"]\n'
         'conds = [i for i in _ww["items"] if i.get("role") == "cond"]\n'
         '_side = lambda tag: [c for c in conds if c["text"].startswith(tag + " ·")]                      # noqa: E731\n'
         '_shared = [c for c in conds if not (c["text"].startswith("E1 ·") or c["text"].startswith("E2 ·"))]\n'
         '_best = max((_side("E1"), _side("E2")), key=lambda g: sum(1 for c in g if c["ok"]) / max(1, len(g))) if (_side("E1") or _side("E2")) else []\n'
         'check("entry meter: side entry, counts the CLOSEST direction only (+ shared items), gates excluded",\n'
         '      mt.get("side") == "entry" and mt.get("of") == len(_best) + len(_shared)\n'
         '      and mt.get("in_place") == sum(1 for c in _best + _shared if c["ok"] is True)\n'
         '      and not any(i.get("role") == "cond" and ("window" in i["text"] or "extension" in i["text"]) for i in _ww["items"]), (mt, conds))\n'
         '_wv = watch("VET_V1", 11, 2)["waiting"]\n'
         'check("entry meter: VET groups +1 / −1 needs separately", _wv["meter"]["side"] == "entry" and _wv["meter"]["of"] in (2, 3), _wv["meter"])\n'
         '_g = _wv["meter"]["reason"].split("nearest ")[-1].split(" pts")[0].replace(",", "") if "nearest" in _wv["meter"]["reason"] else "0"\n'
         'check("entry meter: VET nearest gap is the channel distance, not the close price", float(_g) < 1000, _wv["meter"])\n'
         'check("entry meter: reason names in-place count and nearest gap", f"{mt[\'in_place\']}/{mt[\'of\']} in place" in mt["reason"], mt)\n'
         '_wb = watch("TMA_V2", *_TMA_SHUT)["waiting"]          # TMA2_TEST_WINDOW_20261212 (DEF-154)\n'
         'check(f"entry meter: entry window closed (after {_tma_end}) → blocked, ≤ 10", _wb["meter"]["word"] == "blocked" and _wb["meter"]["score"] <= 10, _wb["meter"])\n'
         'check("entry meter: time-based strategy → side timed", watch("TSG_V1", 11, 2)["waiting"]["meter"]["side"] == "timed")\n'
         'check("entry meter: untracked strategy → side none", watch("ORB_V1", 11, 2)["waiting"]["meter"]["side"] == "none")\n'),
    ],
    'backend/app/backtest/replay/test_replay_one_trade.py': [
        ('WORD = {"emc_manager.py": "\'EMC\'", "orb_manager.py": "\'ORB\'", "brk_manager.py": "tag", "sphinx_manager.py": "self.GROUP"}\n'
         'THROUGH = {"beacon_manager.py"}                             # ── LIVE_DAY1_20261229 ── Beacon\'s manager is Sphinx\'s, with a word of its own\n',
         'WORD = {"orb_manager.py": "\'ORB\'", "brk_manager.py": "tag", "sphinx_manager.py": "self.GROUP"}\n'
         'THROUGH = {"beacon_manager.py", "ember_manager.py"}         # ── LIVE_DAY1_20261229 ── Beacon\'s manager is Sphinx\'s, with a word of its own; ── EMBER_F_20270101 ── so is Ember\'s\n'),
    ],
    'backend/app/backtest/replay/test_replay_own_index.py': [
        ('# downloads that end on Thu 24 Dec 2026, trades on Mon 28 Dec.\n',
         '# downloads that end on Thu 24 Dec 2026, trades on Mon 28 Dec.\n'
         '# ── EMBER_F_20270101 ── (TD-438) TC-EMF-0604 … 0608: Ember, which trades both NIFTY and Sensex.\n'),
        ('import hashlib\n',
         'import hashlib\n'
         'import json\n'),
        ('\n'
         'print("── 10. NIFTY\'s recorder file is damaged")\n',
         '\n'
         'print("── 9b. Ember: NIFTY, and Sensex on the day its own contract ends")   # ── EMBER_F_20270101 ── (TD-438) TC-EMF-0604 … 0608\n'
         'from app.config import strategy_loader as SL               # noqa: E402\n'
         'from app.config.fixture_emc_e import EDITION_E             # noqa: E402\n'
         'SL.STRATEGY_DIR = TMP / "strategies"\n'
         'SL.STRATEGY_DIR.mkdir()\n'
         'SAVED = SL.STRATEGY_DIR / "EMC_V1.json"\n'
         'for p in list((HOMEDIR / "replay").glob("*")):\n'
         '    p.unlink()\n'
         'NOW[0] = at(31, 18, 0)\n'
         'fresh()\n'
         'ROWS[:] = [dict(row("e1", "EMC_V1", SX, at(31, 10, 5), at(31, 14, 11)), trade_class="pause"), dict(row("e2", "EMC_V1", NF, at(28, 10, 5), at(28, 14, 11)), trade_class="trend")]\n'
         'o, q = LR.build_live_replay("trades", "e1"), LR.build_live_replay("trades", "e2")\n'
         'mins = lambda dd: [at(d, 9, 15) + 60 * i for d in dd for i in range(375)]      # noqa: E731\n'
         'ovs = lambda w: {x.get("id") or x["label"].rsplit(" ", 1)[0]: x for x in w["spot"]["overlays"]}      # noqa: E731\n'
         'check("TC-EMF-0604", "a Sensex trade of Ember opens on the Sensex chart, the session before it too, with the 5-minute averages, the index level it is sold at, and the option\'s minutes",\n'
         '      o.get("ok") and o["underlying"] == "SENSEX" and [b[0] for b in o["spot"]["bars"]] == mins([30, 31]) and o["spot"]["bars"][3][4] == 82103.0\n'
         '      and [b[0] for b in o["legs_bars"][SX]] == mins([31]) and len(ovs(o)["ema_slow"]["points"]) == 150 and 80000 < ovs(o).get("index stop", {}).get("value", 0) < 82100\n'
         '      and "Ember · Pause" in o["config_brief"], (o.get("error"), o.get("notes"), o.get("config_brief")))\n'
         'check("TC-EMF-0604", "… all of it kept in the replay\'s own file for Sensex, nothing beside the downloads",\n'
         '      sqlite3.connect(LR.own_file("SENSEX")).execute("SELECT COUNT(DISTINCT tradingsymbol) FROM backtest_candles_1m").fetchone()[0] == 2 and not (CORPUS / "SENSEX.db").exists())\n'
         'check("TC-EMF-0605", "a NIFTY trade of Ember opens on NIFTY\'s, as before", q.get("ok") and q["underlying"] == "NIFTY" and [b[0] for b in q["spot"]["bars"]] == mins([24, 28])\n'
         '      and [b[0] for b in q["legs_bars"][NF]] == mins([28]) and "Ember · Trend" in q["config_brief"], (q.get("error"), q.get("notes"), q.get("config_brief")))\n'
         'SAVED.write_text(json.dumps(dict(EDITION_E, lots=3)))\n'
         'was = SAVED.read_bytes()\n'
         'c1, note = LR.live_cfg("EMC_V1")\n'
         'check("TC-EMF-0606", "a settings file of the edition before is read as the app runs it, the new rules with its lots, and is not written",\n'
         '      c1.get("edition") == "F" and c1["lots"] == 3 and "sel_prem_min" not in c1 and note is None and SAVED.read_bytes() == was, (c1, note))\n'
         'SAVED.unlink()\n'
         'w = {}\n'
         'for d in (28, 31):\n'
         '    NOW[0] = at(d, 18, 0)\n'
         '    fresh()\n'
         '    w[d] = LR.build_watch("EMC_V1")\n'
         'SAVED.write_text(json.dumps({"edition": "F", "sensex_expiry_on": False}))\n'
         'w["off"] = LR.build_watch("EMC_V1")\n'
         'SAVED.unlink()\n'
         'ER._engine = lambda i: (NS(day=date(2026, 12, 31), live=NS(ix="N")), None)\n'
         'w["engine"] = LR.build_watch("EMC_V1")\n'
         'ER._engine = lambda i: (None, None)\n'
         'check("TC-EMF-0607", "its chart without a trade: Sensex on the day Sensex\'s own weekly contract ends, else NIFTY; NIFTY too with that switch off, and what the running strategy itself trades comes first",\n'
         '      {k: v.get("underlying") for k, v in w.items()} == {28: "NIFTY", 31: "SENSEX", "off": "NIFTY", "engine": "NIFTY"} and all(v["ok"] and {"ema_fast", "ema_slow"} <= set(ovs(v)) for v in w.values())\n'
         '      and w[31]["spot"]["bars"][-1][4] > 80000 > w[28]["spot"]["bars"][-1][4], {k: (v.get("underlying"), v.get("error"), v.get("notes")) for k, v in w.items()})\n'
         'NOW[0] = at(31, 11, 0, 30)\n'
         'LR.live_session = lambda now=None: True\n'
         'fresh()\n'
         'ROWS[:] = []\n'
         'v = LR.build_watch("EMC_V1", live=True)\n'
         'ROWS[:] = [dict(row("e3", "EMC_V1", SX, at(31, 9, 50), None), trade_class="pause")]\n'
         'o = LR.build_live_replay("trades", "e3", live=True)\n'
         'LR.live_session = lambda now=None: False\n'
         'check("TC-EMF-0608", "during trading hours both follow the live price of that index, and the averages go on into the running candle",\n'
         '      v.get("ok") and v["live"]["spot_ltp"] == 82222.0 and o.get("ok") and o["live"]["spot_ltp"] == 82222.0 and o["spot"]["bars"][-1][0] == at(31, 11, 0)\n'
         '      and any(x.get("provisional") for x in o["spot"]["overlays"]), (v.get("error"), v.get("live"), o.get("error"), o.get("live"), o.get("notes")))\n'
         'for p in (HOMEDIR / "replay").glob("*"):\n'
         '    p.unlink()\n'
         'NOW[0] = at(31, 15, 52)\n'
         'fresh()\n'
         'ROWS[:] = [row("e4", "EMC_V1", SX, at(31, 9, 50), at(31, 10, 40)), row("e5", "EMC_V1", NF, at(29, 9, 50), at(29, 10, 40))]\n'
         'said = LR.keep_job()\n'
         'n = sqlite3.connect(LR.own_file("SENSEX")).execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE tradingsymbol=?", (SX,)).fetchone()[0]\n'
         'check("TC-EMF-0608", "after the close its Sensex option\'s minutes are kept like Sphinx\'s; its NIFTY option is left to the recorder", n >= 375 and {x[0] for x in K.asked} == {265, 12}, (said, n, K.asked))\n'
         '\n'
         'print("── 10. NIFTY\'s recorder file is damaged")\n'),
    ],
    'backend/app/backtest/replay/waiting.py': [
        ('                              if ps.condition != s.condition else f"forming bar (closes {end}): condition stays {s.condition:+d}")\n'
         '    return out\n'
         '\n'
         '\n'
         '# ═════════════════════════════════════════════════════════════════════\n'
         "# EMC_V1 — a spot EMA fast/slow CROSS arms; the option's own EMAs trigger\n"
         '# ═════════════════════════════════════════════════════════════════════\n'
         '_X = {1: "UP", -1: "DOWN"}\n'
         '\n'
         '\n'
         'def _emc(ctx, now: int, forming_ts: Optional[int]) -> dict:\n'
         '    from app.backtest.emc.backtest_emc_runner import _merge_cfg\n'
         '    from app.backtest.emc.emc_v1_engine import EmaPair, EmcBar, crossed, resample_session\n'
         '    from app.backtest.replay.overlays import DEEP_WARM\n'
         '    cfg = _merge_cfg(ctx.cfg)\n'
         '    stf, fast, slow = int(cfg["spot_tf"]), int(cfg["ema_fast"]), int(cfg["ema_slow"])\n'
         '    D = ctx.days[-1]\n'
         '    before = ctx.corpus.spot_days_before(D, min(DEEP_WARM, int(cfg["warmup_sessions"]) + DEEP_WARM))\n'
         '\n'
         '    def tf_bars(dd):\n'
         '        b1 = [EmcBar(int(r["ts"]), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]))\n'
         '              for r in ctx.corpus.spot_1m(dd)]\n'
         '        return resample_session(b1, day_start_epoch=day_start(dd), tf_minutes=stf)\n'
         '\n'
         '    pair = EmaPair(fast, slow)\n'
         '    for wd in before:\n'
         '        for b in tf_bars(wd):\n'
         '            pair.update(b.close)\n'
         '    out = {"strategy_id": "EMC_V1", "items": [], "events": [], "provisional": None}\n'
         '    today = [b for b in tf_bars(D) if forming_ts is None or b.ts <= forming_ts]   # ── TRADE_REPLAY_WAIT_FIX1_20261029 ──\n'
         '    closed = [b for b in today if forming_ts is None or b.ts + stf * 60 <= forming_ts]\n'
         '    blk = None\n'
         '    if cfg.get("arm_skip_from") and cfg.get("arm_skip_to"):\n'
         '        blk = (_min(cfg["arm_skip_from"], 0), _min(cfg["arm_skip_to"], 0))\n'
         '    cutoff = _min(cfg.get("entry_cutoff"), 840)\n'
         '    last = None\n'
         '    f = s = None\n'
         '    for b in closed:\n'
         '        pf, ps = pair.values\n'
         '        f, s = pair.update(b.close)\n'
         '        x = crossed(pf, ps, f, s)\n'
         '        if x:\n'
         '            end_m = mod_of(b.ts) + stf\n'
         '            why = None\n'
         '            if blk and blk[0] <= end_m < blk[1]:\n'
         '                why = "in the arming blackout"\n'
         '            elif end_m >= cutoff:\n'
         '                why = "after the entry cutoff"\n'
         '            last = (x, b.ts + stf * 60, why)\n'
         '            out["events"].append(f"{_hm(b.ts + stf * 60)} {_X[x]} cross — " + (f"not armed ({why})" if why else\n'
         '                                 f"armed a {\'CE\' if x > 0 else \'PE\'} setup"))\n'
         '    if f is None or s is None:\n'
         '        return dict(out, status="warming", headline=f"EMA{fast}/{slow} still warming up")\n'
         '    out["as_of_ts"] = (closed[-1].ts + stf * 60) if closed else None\n'
         '    gap = f - s\n'
         '    nxt = "DOWN" if gap > 0 else "UP"\n'
         '    now_mod = mod_of(now) if ist_date(now) == D else None\n'
         '    out["items"] = [\n'
         '        _item(f"EMA{fast} − EMA{slow} on {stf}m spot", None, _pts(gap)),\n'
         '        _item(f"next arming cross: {nxt} → {\'PE\' if nxt == \'DOWN\' else \'CE\'} setup (the gap must pass through 0)", None, _pts(gap)),\n'
         '    ]\n'
         '    if blk:\n'
         '        out["items"].append(_item(f"arming blackout {blk[0] // 60:02d}:{blk[0] % 60:02d}–{blk[1] // 60:02d}:{blk[1] % 60:02d}",\n'
         '                                  None if now_mod is None else not (blk[0] <= now_mod < blk[1])))\n'
         '    out["items"].append(_item(f"entry cutoff {cutoff // 60:02d}:{cutoff % 60:02d}", None if now_mod is None else now_mod < cutoff))\n'
         '    out["items"].append(_item("after a cross: the chosen option\'s own EMA must align (premium side — not tracked here)", None))\n'
         '    # ── TRADE_REPLAY_LVB_20261030 ── a FILLED setup is consumed (engine: setup = None on\n'
         '    # fill), so an earlier arming cross followed by an entry is not "armed" any more;\n'
         '    # and the daily trade cap expires setups (max_trades_per_day)\n'
         '    entries = sorted(e for e in (getattr(ctx, "rp_entries", None) or []) if ist_date(int(e)) == D)\n'
         '    cap = int(cfg.get("max_trades_per_day") or 0)\n'
         '    if cap:\n'
         '        out["items"].insert(len(out["items"]) - 1, _item(f"trades today {len(entries)}/{cap}", len(entries) < cap))\n'
         '    used_by = [e for e in entries if last and e >= last[1] - 60]\n'
         '    for e in entries:\n'
         '        out["events"].append(f"{_hm(e)} entry — setup consumed")\n'
         '    if now_mod is not None and now_mod >= cutoff:\n'
         '        out["status"], out["headline"] = "blocked", f"Past the {cutoff // 60:02d}:{cutoff % 60:02d} entry cutoff — no new setups today"\n'
         '    elif cap and len(entries) >= cap:\n'
         '        out["status"], out["headline"] = "blocked", f"Daily trade cap reached ({len(entries)}/{cap}) — no new setups today"\n'
         '    elif last and not last[2] and used_by:\n'
         '        out["status"] = "waiting"\n'
         '        out["headline"] = (f"The {_X[last[0]]} cross at {_hm(last[1])} was used by the {_hm(used_by[0])} entry — waiting for the "\n'
         '                           f"next {stf}m spot EMA{fast}/{slow} cross: {nxt} → {\'PE\' if nxt == \'DOWN\' else \'CE\'} "\n'
         '                           f"(EMA{fast} is {abs(gap):.1f} pts {\'above\' if gap > 0 else \'below\'})")\n'
         '    elif last and not last[2]:\n'
         '        side = "CE" if last[0] > 0 else "PE"\n'
         '        out["status"] = "ready"\n'
         '        out["headline"] = (f"{_X[last[0]]} cross at {_hm(last[1])} armed a {side} setup — the engine buys when that "\n'
         '                           f"{side}\'s own EMA{fast}/{slow} align; the setup dies on the next {nxt} cross or at the cutoff")\n'
         '    else:\n'
         '        out["status"] = "waiting"\n'
         '        out["headline"] = f"Waiting for a {stf}m spot EMA{fast}/{slow} {nxt} cross (EMA{fast} is {abs(gap):.1f} pts {\'above\' if gap > 0 else \'below\'})"\n'
         '    if forming_ts is not None and len(today) > len(closed):\n'
         '        pf, ps = pair.values\n'
         '        nf, ns = pair.update(today[-1].close)\n'
         '        x = crossed(pf, ps, nf, ns)\n'
         '        end = _hm(today[-1].ts + stf * 60)\n'
         '        out["provisional"] = (f"forming bar (closes {end}): would close a {_X[x]} cross — arms a "\n'
         '                              f"{\'CE\' if x > 0 else \'PE\'} setup if it holds" if x\n'
         '                              else f"forming bar (closes {end}): no cross (gap {_pts(nf - ns)})")\n'
         '    return out\n'
         '\n'
         '\n'
         '# ═════════════════════════════════════════════════════════════════════\n'
         '# time-based strategies: enter at a clock time\n'
         '# ═════════════════════════════════════════════════════════════════════\n'
         'def _timed(sid: str, what: str):\n'
         '    def fn(ctx, now: int, forming_ts: Optional[int]) -> dict:\n'
         '        cfg = ctx.cfg\n'
         '        et = _min(cfg.get("entry_time"), 556)\n'
         '        xt = _min(cfg.get("exit_time"), 915)\n'
         '        today = ist_date(now) == ctx.days[-1]\n'
         '        nm = mod_of(now)\n'
         '        nxt = (f"today {et // 60:02d}:{et % 60:02d}" if (today and nm < et) else f"next session {et // 60:02d}:{et % 60:02d}")\n'
         '        return {"strategy_id": sid, "status": "timed", "events": [], "provisional": None, "as_of_ts": None,\n'
         '                "action": what, "next": nxt,   # ── TRADE_REPLAY_LVB_20261030 ── for the meter chip\n'
         '                "headline": f"Time-based — no chart condition: it {what} at {et // 60:02d}:{et % 60:02d} each session (next: {nxt})",\n'
         '                "items": [_item(f"entry {et // 60:02d}:{et % 60:02d}", None), _item(f"exit {xt // 60:02d}:{xt % 60:02d}", None)]}\n'
         '    return fn\n'
         '\n'
         '\n'
         'EXPLAINERS = {   # ── STRAT_PRUNE_20261216 ── LVB_V1 removed\n'
         '    "TMA_V2": _tma_v2,\n'
         '    "TMA_V1": _tma_v1,\n'
         '    "VET_V1": _vet,\n'
         '    "EMC_V1": _emc,\n'
         '    "TSG_V1": _timed("TSG_V1", "sells the strangle"),\n'
         '    "TSG_V2": _timed("TSG_V2", "sells the strangle"),   # ── TSG_V2_20261216 ──\n'
         '    "IC_V1": _timed("IC_V1", "sells the iron condor"),\n'
         '    "IC_V2": _timed("IC_V2", "sells the iron condor"),\n'
         '    "IC_V4": _timed("IC_V4", "sells the iron condor"),\n'
         '}\n'
         '\n'
         '\n'
         'def explain(sid: str, ctx, now: int, forming_ts: Optional[int], config_brief: str = "") -> dict:\n'
         '    fn = EXPLAINERS.get(sid)\n'
         '    if fn is None:\n'
         '        return {"strategy_id": sid, "status": "unknown", "items": [], "events": [], "provisional": None,\n'
         '                "as_of_ts": None, "action": None,\n'
         '                "headline": f"Condition tracking is not wired for {sid} yet"\n'
         '                            + (f" — entry rule: {config_brief}" if config_brief else "")}\n'
         '    out = fn(ctx, now, forming_ts)\n'
         '    out.setdefault("action", None)\n'
         '    out.setdefault("as_of_ts", None)\n'
         '    out["fence"] = FENCE\n'
         '    return out\n'
         '\n'
         '\n'
         '# ═════════════════════════════════════════════════════════════════════\n'
         '# ── TRADE_REPLAY_HOLD_20261030 ── IN TRADE: what would close this position?\n'
         "# Same panel, same shape; status holding | near | exit. Each strategy's\n"
         '# OWN exit rules, from its runner/engine docstrings:\n'
         '#   TMA_V2  XOVER (EMA13 vs xover_exit_ref on a CLOSED 5m bar, inclusive),\n'
         '#           SL/TP on the sold premium, EOD exit_time (INTRADAY) or carry\n'
         '#           (POSITIONAL)\n'
         '#   VET_V1  the condition leaving the held side (→0 or flip), SL/TP %,\n'
         '#           EOD square-off when eod_square is on\n'
         '#   EMC_V1  SL (fixed / trailing) → TP → opposite spot cross (xover_exit)\n'
         '#           → eod_square_off\n',
         '                              if ps.condition != s.condition else f"forming bar (closes {end}): condition stays {s.condition:+d}")\n'
         '    return out\n'
         '\n'
         '\n'
         '# ═════════════════════════════════════════════════════════════════════\n'
         '# time-based strategies: enter at a clock time\n'
         '# ═════════════════════════════════════════════════════════════════════\n'
         'def _timed(sid: str, what: str):\n'
         '    def fn(ctx, now: int, forming_ts: Optional[int]) -> dict:\n'
         '        cfg = ctx.cfg\n'
         '        et = _min(cfg.get("entry_time"), 556)\n'
         '        xt = _min(cfg.get("exit_time"), 915)\n'
         '        today = ist_date(now) == ctx.days[-1]\n'
         '        nm = mod_of(now)\n'
         '        nxt = (f"today {et // 60:02d}:{et % 60:02d}" if (today and nm < et) else f"next session {et // 60:02d}:{et % 60:02d}")\n'
         '        return {"strategy_id": sid, "status": "timed", "events": [], "provisional": None, "as_of_ts": None,\n'
         '                "action": what, "next": nxt,   # ── TRADE_REPLAY_LVB_20261030 ── for the meter chip\n'
         '                "headline": f"Time-based — no chart condition: it {what} at {et // 60:02d}:{et % 60:02d} each session (next: {nxt})",\n'
         '                "items": [_item(f"entry {et // 60:02d}:{et % 60:02d}", None), _item(f"exit {xt // 60:02d}:{xt % 60:02d}", None)]}\n'
         '    return fn\n'
         '\n'
         '\n'
         'EXPLAINERS = {   # ── STRAT_PRUNE_20261216 ── LVB_V1 removed\n'
         '    "TMA_V2": _tma_v2,\n'
         '    "TMA_V1": _tma_v1,\n'
         '    "VET_V1": _vet,\n'
         '    "TSG_V1": _timed("TSG_V1", "sells the strangle"),\n'
         '    "TSG_V2": _timed("TSG_V2", "sells the strangle"),   # ── TSG_V2_20261216 ──\n'
         '    "IC_V1": _timed("IC_V1", "sells the iron condor"),\n'
         '    "IC_V2": _timed("IC_V2", "sells the iron condor"),\n'
         '    "IC_V4": _timed("IC_V4", "sells the iron condor"),\n'
         '}\n'
         '\n'
         '\n'
         'def explain(sid: str, ctx, now: int, forming_ts: Optional[int], config_brief: str = "") -> dict:\n'
         '    fn = EXPLAINERS.get(sid)\n'
         '    if fn is None:\n'
         '        return {"strategy_id": sid, "status": "unknown", "items": [], "events": [], "provisional": None,\n'
         '                "as_of_ts": None, "action": None,\n'
         '                "headline": f"Condition tracking is not wired for {sid} yet"\n'
         '                            + (f" — entry rule: {config_brief}" if config_brief else "")}\n'
         '    out = fn(ctx, now, forming_ts)\n'
         '    out.setdefault("action", None)\n'
         '    out.setdefault("as_of_ts", None)\n'
         '    out["fence"] = FENCE\n'
         '    return out\n'
         '\n'
         '\n'
         '# ═════════════════════════════════════════════════════════════════════\n'
         '# ── TRADE_REPLAY_HOLD_20261030 ── IN TRADE: what would close this position?\n'
         "# Same panel, same shape; status holding | near | exit. Each strategy's\n"
         '# OWN exit rules, from its runner/engine docstrings:\n'
         '#   TMA_V2  XOVER (EMA13 vs xover_exit_ref on a CLOSED 5m bar, inclusive),\n'
         '#           SL/TP on the sold premium, EOD exit_time (INTRADAY) or carry\n'
         '#           (POSITIONAL)\n'
         '#   VET_V1  the condition leaving the held side (→0 or flip), SL/TP %,\n'
         '#           EOD square-off when eod_square is on\n'),
        ('                              if ps.condition != want else f"forming bar (closes {end}): condition stays {want:+d}")\n'
         '    out["action"] = ", ".join(_leg_name(t) for t in legs if t.get("exit_ts") is None)\n'
         '    return out\n'
         '\n'
         '\n'
         'def _emc_hold(ctx, legs, now, forming_ts, ltp) -> dict:\n'
         '    from app.backtest.emc.backtest_emc_runner import _merge_cfg\n'
         '    cfg = _merge_cfg(ctx.cfg)\n'
         '    main = _main_leg(legs)\n'
         '    side = _trend_side(main)\n'
         '    out = {"strategy_id": "EMC_V1", "mode": "hold", "items": [], "events": [], "provisional": None}\n'
         '    sl_items, worst, breached = _sltp(ctx, legs, ltp)\n'
         '    w = _emc(ctx, now, forming_ts)                      # spot EMAs on the same bars\n'
         '    gap = None\n'
         '    for it in w.get("items", []):\n'
         '        if it["text"].startswith("EMA") and "on" in it["text"] and it.get("value"):\n'
         '            try:\n'
         '                gap = float(it["value"].replace(",", ""))\n'
         '            except ValueError:\n'
         '                pass\n'
         '            break\n'
         '    xo_on = bool(cfg.get("xover_exit"))\n'
         '    eod = _min(cfg.get("eod_square_off"), 915)\n'
         '    hit = gap is not None and ((gap < 0) if side == "CE" else (gap > 0))\n'
         '    since = _since(min(t["entry_ts"] for t in legs), ctx.days[-1])\n'
         '    out["headline"] = (f"In trade since {since} — {\'BUY\' if main[\'direction\'] == \'LONG\' else \'SELL\'} {main.get(\'instrument_type\') or \'\'}; "\n'
         '                       f"exits on SL → TP on the premium{\', then the opposite spot cross\' if xo_on else \'\'}, "\n'
         '                       f"or EOD {eod // 60:02d}:{eod % 60:02d}")\n'
         '    items = list(sl_items)\n'
         '    if cfg.get("trail_on"):\n'
         '        items.append(_item(f"trailing stop: arms at +{cfg.get(\'trail_trigger_pts\'):g} pts, trails {cfg.get(\'trail_gap_pts\'):g} pts "\n'
         '                           "below the peak (peak not tracked here)", None))\n'
         '    if xo_on and gap is not None:\n'
         '        items.insert(0, _item(f"XOVER: spot EMA{cfg[\'ema_fast\']} must stay {\'above\' if side == \'CE\' else \'below\'} "\n'
         '                              f"EMA{cfg[\'ema_slow\']}", not hit, _pts(gap)))\n'
         '    items.append(_item(f"EOD square-off {eod // 60:02d}:{eod % 60:02d}", None))\n'
         '    out["items"] = items\n'
         '    out["as_of_ts"] = w.get("as_of_ts")\n'
         '    try:\n'
         '        spot = float(ctx.corpus.spot_1m(ctx.days[-1])[-1]["close"])\n'
         '    except Exception:\n'
         '        spot = 0.0\n'
         '    near = worst >= NEAR_USED or (xo_on and gap is not None and spot > 0 and abs(gap) <= spot * NEAR_PCT / 100)\n'
         '    out["status"] = _status("holding", near, (xo_on and hit) or breached)\n'
         '    if w.get("provisional") and xo_on:\n'
         '        out["provisional"] = w["provisional"].replace("arms a", "would EXIT this position and arm a")\n'
         '    out["action"] = ", ".join(_leg_name(t) for t in legs if t.get("exit_ts") is None)\n'
         '    return out\n'
         '\n'
         '\n'
         'def _timed_hold(sid: str, what: str):\n'
         '    def fn(ctx, legs, now, forming_ts, ltp) -> dict:\n'
         '        cfg = ctx.cfg\n'
         '        xt = _min(cfg.get("exit_time"), 915)\n'
         '        sl_items, worst, breached = _sltp(ctx, legs, ltp)\n'
         '        items = list(sl_items)\n'
         '        mtm, have = 0.0, True\n'
         '        for t in legs:\n'
         '            if t.get("exit_ts") is not None:\n'
         '                mtm += float(t.get("pnl") or 0)\n'
         '                continue\n'
         '            px = _last_px(ctx, t, ltp)\n'
         '            if px is None:\n'
         '                have = False\n'
         '                continue\n'
         '            mtm += (px - t["entry_price"]) * (t.get("qty") or 0) * (-1 if t["direction"] == "SHORT" else 1)\n'
         '        near = worst >= NEAR_USED\n'
         '        msl = float(cfg.get("mtm_sl") or 0)\n'
         '        if have:\n'
         '            items.insert(0, _item("basket MTM (gross)", None, f"{\'+\' if mtm >= 0 else \'−\'}₹{abs(mtm):,.0f}"))   # ── TRADE_REPLAY_LVB_20261030 ── −₹3,998, not ₹-3,998\n'
         '            if msl > 0:\n'
         '                left = mtm + msl\n'
         '                items.insert(1, _item(f"MTM SL −₹{msl:,.0f}", left > 0, f"₹{left:,.0f} of room"))\n'
         '                near = near or (left <= msl * (1 - NEAR_USED))\n'
         '                breached = breached or left <= 0\n'
         '        items.append(_item(f"time exit {xt // 60:02d}:{xt % 60:02d}", None))\n'
         '        since = _since(min(t["entry_ts"] for t in legs), ctx.days[-1])\n'
         '        return {"strategy_id": sid, "mode": "hold", "events": [], "provisional": None, "as_of_ts": None,\n'
         '                "status": _status("holding", near, breached), "items": items,\n'
         '                "action": ", ".join(_leg_name(t) for t in legs if t.get("exit_ts") is None),\n'
         '                "headline": f"In trade since {since} — {what}; exits at {xt // 60:02d}:{xt % 60:02d}"\n'
         '                            + (f" or on the −₹{msl:,.0f} basket MTM SL" if msl > 0 else "")}\n'
         '    return fn\n'
         '\n'
         '\n'
         '# ── TRADE_REPLAY_HOLD_FIX1_20261030 ── TMA_V1: XOVER (always on in the V1\n'
         '# runner) = the first CLOSED 5m bar where the trend condition breaks —\n'
         '# CE trend: NOT (EMA5 > EMA89 AND EMA13 > EMA89); PE trend: mirror\n'
         '# (tma_v1_engine.xover_exit_ts, the same for C1 and C2); SL/TP on the SELL\n'
         '# leg only; EOD at exit_time (INTRADAY) or carried (POSITIONAL).\n'
         'def _tma_v1_hold(ctx, legs, now, forming_ts, ltp) -> dict:\n'
         '    from app.backtest.tma.backtest_tma_runner import WARMUP_DAYS\n'
         '    from app.backtest.tma.tma_v1_engine import compute_state\n'
         '    cfg, tf = ctx.cfg, 5\n'
         '    ema = cfg.get("ema") or {}\n'
         '    fast, mid, slow = int(ema.get("fast", 5) or 5), int(ema.get("mid", 13) or 13), int(ema.get("slow", 89) or 89)\n'
         '    nwarm = max(1, min(10, int(cfg.get("warmup_days") or WARMUP_DAYS)))\n'
         '    main = _main_leg(legs)\n'
         '    side = _trend_side(main)\n'
         '    warm, closed, prov = _tma_bars(ctx, nwarm, tf, forming_ts)\n'
         '    bars = warm + closed\n'
         '    out = {"strategy_id": "TMA_V1", "mode": "hold", "items": [], "events": [], "provisional": None}\n'
         '    sl_items, worst, breached = _sltp(ctx, legs, ltp)\n'
         '    trade_mode = str(cfg.get("trade_mode", "INTRADAY") or "INTRADAY").upper()\n'
         '    xt = _min(cfg.get("exit_time"), 925)\n'
         '    since = _since(min(t["entry_ts"] for t in legs), ctx.days[-1])\n'
         '    act = f"{\'SELL\' if main[\'direction\'] == \'SHORT\' else \'BUY\'} {main.get(\'instrument_type\') or \'\'}".strip()\n'
         '    rel = ">" if side == "CE" else "<"\n'
         '    out["headline"] = (f"In trade since {since} — {\'bullish\' if side == \'CE\' else \'bearish\'} {act}"\n'
         '                       f"{\' + hedge\' if len(legs) > 1 else \'\'}; XOVER exits at the first 5m close where EMA{fast} {rel} EMA{slow} "\n'
         '                       f"AND EMA{mid} {rel} EMA{slow} no longer both hold; SL/TP on the sold premium; "\n'
         '                       + ("positional — carried overnight" if trade_mode == "POSITIONAL" else f"EOD {xt // 60:02d}:{xt % 60:02d}"))\n'
         '    hit = near = False\n'
         '    if len(bars) > 1:\n'
         '        st = compute_state(bars, fast=fast, mid=mid, slow=slow)\n'
         '        i = len(bars) - 1\n'
         '        e5, e13, e89 = st["e5"][i], st["e13"][i], st["e89"][i]\n'
         '        if None not in (e5, e13, e89):\n'
         '            g5, g13 = e5 - e89, e13 - e89\n'
         '            ok5, ok13 = ((g5 > 0, g13 > 0) if side == "CE" else (g5 < 0, g13 < 0))\n'
         '            hit = not (ok5 and ok13)\n'
         '            near = min(abs(g5), abs(g13)) <= float(bars[i]["close"]) * NEAR_PCT / 100\n'
         '            out["as_of_ts"] = bars[i]["ts"] + tf * 60\n'
         '            out["items"] = [_item(f"XOVER: EMA{fast} {rel} EMA{slow}", ok5, _pts(g5)),\n'
         '                            _item(f"XOVER: EMA{mid} {rel} EMA{slow}", ok13, _pts(g13))]\n'
         '            if forming_ts is not None and len(prov) > len(closed):\n'
         '                pb = warm + prov\n'
         '                ps = compute_state(pb, fast=fast, mid=mid, slow=slow)\n'
         '                j = len(pb) - 1\n'
         '                p5, p13 = ps["e5"][j] - ps["e89"][j], ps["e13"][j] - ps["e89"][j]\n'
         '                phit = not ((p5 > 0 and p13 > 0) if side == "CE" else (p5 < 0 and p13 < 0))\n'
         '                end = _hm(pb[j]["ts"] + tf * 60)\n'
         '                out["provisional"] = (f"forming bar (closes {end}): would TRIGGER the XOVER exit if it closes here"\n'
         '                                      if phit else f"forming bar (closes {end}): XOVER holds ({_pts(p5)} / {_pts(p13)})")\n'
         '    out["items"] += sl_items + [_item("positional — carried overnight" if trade_mode == "POSITIONAL"\n'
         '                                      else f"EOD square-off {xt // 60:02d}:{xt % 60:02d}", None)]\n'
         '    out["status"] = _status("holding", near or worst >= NEAR_USED, hit or breached)\n'
         '    if hit:\n'
         '        out["headline"] = "EXIT condition met on the last closed bar — XOVER — the engine closes at this bar\'s close · " + out["headline"]\n'
         '    out["action"] = ", ".join(_leg_name(t) for t in legs if t.get("exit_ts") is None)\n'
         '    return out\n'
         '\n'
         '\n'
         'HOLD_EXPLAINERS = {\n'
         '    "TMA_V1": _tma_v1_hold,\n'
         '    "TMA_V2": _tma_v2_hold,\n'
         '    "VET_V1": _vet_hold,\n'
         '    "EMC_V1": _emc_hold,\n',
         '                              if ps.condition != want else f"forming bar (closes {end}): condition stays {want:+d}")\n'
         '    out["action"] = ", ".join(_leg_name(t) for t in legs if t.get("exit_ts") is None)\n'
         '    return out\n'
         '\n'
         '\n'
         'def _timed_hold(sid: str, what: str):\n'
         '    def fn(ctx, legs, now, forming_ts, ltp) -> dict:\n'
         '        cfg = ctx.cfg\n'
         '        xt = _min(cfg.get("exit_time"), 915)\n'
         '        sl_items, worst, breached = _sltp(ctx, legs, ltp)\n'
         '        items = list(sl_items)\n'
         '        mtm, have = 0.0, True\n'
         '        for t in legs:\n'
         '            if t.get("exit_ts") is not None:\n'
         '                mtm += float(t.get("pnl") or 0)\n'
         '                continue\n'
         '            px = _last_px(ctx, t, ltp)\n'
         '            if px is None:\n'
         '                have = False\n'
         '                continue\n'
         '            mtm += (px - t["entry_price"]) * (t.get("qty") or 0) * (-1 if t["direction"] == "SHORT" else 1)\n'
         '        near = worst >= NEAR_USED\n'
         '        msl = float(cfg.get("mtm_sl") or 0)\n'
         '        if have:\n'
         '            items.insert(0, _item("basket MTM (gross)", None, f"{\'+\' if mtm >= 0 else \'−\'}₹{abs(mtm):,.0f}"))   # ── TRADE_REPLAY_LVB_20261030 ── −₹3,998, not ₹-3,998\n'
         '            if msl > 0:\n'
         '                left = mtm + msl\n'
         '                items.insert(1, _item(f"MTM SL −₹{msl:,.0f}", left > 0, f"₹{left:,.0f} of room"))\n'
         '                near = near or (left <= msl * (1 - NEAR_USED))\n'
         '                breached = breached or left <= 0\n'
         '        items.append(_item(f"time exit {xt // 60:02d}:{xt % 60:02d}", None))\n'
         '        since = _since(min(t["entry_ts"] for t in legs), ctx.days[-1])\n'
         '        return {"strategy_id": sid, "mode": "hold", "events": [], "provisional": None, "as_of_ts": None,\n'
         '                "status": _status("holding", near, breached), "items": items,\n'
         '                "action": ", ".join(_leg_name(t) for t in legs if t.get("exit_ts") is None),\n'
         '                "headline": f"In trade since {since} — {what}; exits at {xt // 60:02d}:{xt % 60:02d}"\n'
         '                            + (f" or on the −₹{msl:,.0f} basket MTM SL" if msl > 0 else "")}\n'
         '    return fn\n'
         '\n'
         '\n'
         '# ── TRADE_REPLAY_HOLD_FIX1_20261030 ── TMA_V1: XOVER (always on in the V1\n'
         '# runner) = the first CLOSED 5m bar where the trend condition breaks —\n'
         '# CE trend: NOT (EMA5 > EMA89 AND EMA13 > EMA89); PE trend: mirror\n'
         '# (tma_v1_engine.xover_exit_ts, the same for C1 and C2); SL/TP on the SELL\n'
         '# leg only; EOD at exit_time (INTRADAY) or carried (POSITIONAL).\n'
         'def _tma_v1_hold(ctx, legs, now, forming_ts, ltp) -> dict:\n'
         '    from app.backtest.tma.backtest_tma_runner import WARMUP_DAYS\n'
         '    from app.backtest.tma.tma_v1_engine import compute_state\n'
         '    cfg, tf = ctx.cfg, 5\n'
         '    ema = cfg.get("ema") or {}\n'
         '    fast, mid, slow = int(ema.get("fast", 5) or 5), int(ema.get("mid", 13) or 13), int(ema.get("slow", 89) or 89)\n'
         '    nwarm = max(1, min(10, int(cfg.get("warmup_days") or WARMUP_DAYS)))\n'
         '    main = _main_leg(legs)\n'
         '    side = _trend_side(main)\n'
         '    warm, closed, prov = _tma_bars(ctx, nwarm, tf, forming_ts)\n'
         '    bars = warm + closed\n'
         '    out = {"strategy_id": "TMA_V1", "mode": "hold", "items": [], "events": [], "provisional": None}\n'
         '    sl_items, worst, breached = _sltp(ctx, legs, ltp)\n'
         '    trade_mode = str(cfg.get("trade_mode", "INTRADAY") or "INTRADAY").upper()\n'
         '    xt = _min(cfg.get("exit_time"), 925)\n'
         '    since = _since(min(t["entry_ts"] for t in legs), ctx.days[-1])\n'
         '    act = f"{\'SELL\' if main[\'direction\'] == \'SHORT\' else \'BUY\'} {main.get(\'instrument_type\') or \'\'}".strip()\n'
         '    rel = ">" if side == "CE" else "<"\n'
         '    out["headline"] = (f"In trade since {since} — {\'bullish\' if side == \'CE\' else \'bearish\'} {act}"\n'
         '                       f"{\' + hedge\' if len(legs) > 1 else \'\'}; XOVER exits at the first 5m close where EMA{fast} {rel} EMA{slow} "\n'
         '                       f"AND EMA{mid} {rel} EMA{slow} no longer both hold; SL/TP on the sold premium; "\n'
         '                       + ("positional — carried overnight" if trade_mode == "POSITIONAL" else f"EOD {xt // 60:02d}:{xt % 60:02d}"))\n'
         '    hit = near = False\n'
         '    if len(bars) > 1:\n'
         '        st = compute_state(bars, fast=fast, mid=mid, slow=slow)\n'
         '        i = len(bars) - 1\n'
         '        e5, e13, e89 = st["e5"][i], st["e13"][i], st["e89"][i]\n'
         '        if None not in (e5, e13, e89):\n'
         '            g5, g13 = e5 - e89, e13 - e89\n'
         '            ok5, ok13 = ((g5 > 0, g13 > 0) if side == "CE" else (g5 < 0, g13 < 0))\n'
         '            hit = not (ok5 and ok13)\n'
         '            near = min(abs(g5), abs(g13)) <= float(bars[i]["close"]) * NEAR_PCT / 100\n'
         '            out["as_of_ts"] = bars[i]["ts"] + tf * 60\n'
         '            out["items"] = [_item(f"XOVER: EMA{fast} {rel} EMA{slow}", ok5, _pts(g5)),\n'
         '                            _item(f"XOVER: EMA{mid} {rel} EMA{slow}", ok13, _pts(g13))]\n'
         '            if forming_ts is not None and len(prov) > len(closed):\n'
         '                pb = warm + prov\n'
         '                ps = compute_state(pb, fast=fast, mid=mid, slow=slow)\n'
         '                j = len(pb) - 1\n'
         '                p5, p13 = ps["e5"][j] - ps["e89"][j], ps["e13"][j] - ps["e89"][j]\n'
         '                phit = not ((p5 > 0 and p13 > 0) if side == "CE" else (p5 < 0 and p13 < 0))\n'
         '                end = _hm(pb[j]["ts"] + tf * 60)\n'
         '                out["provisional"] = (f"forming bar (closes {end}): would TRIGGER the XOVER exit if it closes here"\n'
         '                                      if phit else f"forming bar (closes {end}): XOVER holds ({_pts(p5)} / {_pts(p13)})")\n'
         '    out["items"] += sl_items + [_item("positional — carried overnight" if trade_mode == "POSITIONAL"\n'
         '                                      else f"EOD square-off {xt // 60:02d}:{xt % 60:02d}", None)]\n'
         '    out["status"] = _status("holding", near or worst >= NEAR_USED, hit or breached)\n'
         '    if hit:\n'
         '        out["headline"] = "EXIT condition met on the last closed bar — XOVER — the engine closes at this bar\'s close · " + out["headline"]\n'
         '    out["action"] = ", ".join(_leg_name(t) for t in legs if t.get("exit_ts") is None)\n'
         '    return out\n'
         '\n'
         '\n'
         'HOLD_EXPLAINERS = {\n'
         '    "TMA_V1": _tma_v1_hold,\n'
         '    "TMA_V2": _tma_v2_hold,\n'
         '    "VET_V1": _vet_hold,\n'),
        ('    has_gap = any(it["role"] == "info" and "EMA" in it.get("text", "") and it.get("value") for it in items)\n'
         '    if status in ("warming", "unknown") or (not conds and not hold and status != "timed" and not has_gap):\n'
         '        # ── TRADE_REPLAY_LVB_FIX1_20261030 ── the chip read "STATUS —": say what the status is\n'
         '        return {"side": "none", "score": None, "level": None,\n'
         '                "word": {"blocked": "blocked", "warming": "warming up"}.get(status, "—"), "reason": w.get("headline", "")[:80]}\n'
         '    if status == "timed" and not hold:\n'
         '        return {"side": "timed", "score": None, "level": None, "word": "",   # ── TRADE_REPLAY_LVB_FIX1_20261030 ── was "TIMED timed"\n'
         '                "reason": f"next entry {w[\'next\']}" if w.get("next") else "time-based"}   # ── TRADE_REPLAY_LVB_20261030 ──\n'
         '\n'
         '    def closeness(gaps, pct):\n'
         '        gaps = [abs(g) for g in gaps if g is not None]\n'
         '        if not gaps or not spot:\n'
         '            return 0.0, None\n'
         '        g = min(gaps)\n'
         '        return max(0.0, 1.0 - (g / spot * 100.0) / pct), g\n'
         '\n'
         '    if not hold:\n'
         '        # side-aware: conditions tagged "E1 ·", "E2 ·", "+1 needs:", "C1 bullish:" … form one\n'
         '        # group per entry direction — readiness is the CLOSEST direction, never a blend of both\n'
         '        groups: Dict[str, list] = {}\n'
         '        for c_ in conds:\n'
         '            t = c_["text"]\n'
         '            tag = t.split(" · ")[0] if " · " in t[:12] else (t.split(" needs")[0] if " needs" in t[:12]\n'
         '                  else (t.split(":")[0] if t[:3] in ("C1 ", "C2:") else "_"))\n'
         '            groups.setdefault(tag, []).append(c_)\n'
         '        shared = groups.pop("_", [])\n'
         '\n'
         '        def rank(gr):\n'
         '            okn = sum(1 for x in gr if x["ok"] is True)\n'
         '            gp = [abs(v) for v in (_num_of(x.get("value")) for x in gr if x["ok"] is False) if v is not None]\n'
         '            return (okn / len(gr), -(min(gp) if gp else 1e9))\n'
         '        best = (max(groups.values(), key=rank) if groups else []) + shared\n'
         '        if not best:                                   # no ✓/✗ conditions (EMC): the gap to the cross is the distance\n'
         '            gaps = [_num_of(it.get("value")) for it in items if it["role"] == "info" and "EMA" in it.get("text", "")\n'
         '                    and it.get("value")]\n'
         '            c, g = closeness(gaps[:1], CLOSE_PCT_ENTRY)\n'
         '            score = 40.0 * c\n'
         '            if status == "ready":\n'
         '                score = max(score, 90.0)\n'
         '            blocked = status == "blocked" or any(it["role"] == "gate" and it.get("ok") is False for it in items)\n'
         '            if blocked:\n'
         '                score = min(score, 10.0)\n'
         '            lvl, word = _word(score, ENTRY_WORDS)\n'
         '            return {"side": "entry", "score": round(score), "level": lvl, "word": "blocked" if blocked else word,\n'
         '                    "reason": ("setup armed — waiting for the option\'s own trigger" if status == "ready" else\n'
         '                               (f"gap to the cross {g:,.1f} pts" if g is not None else "")),\n'
         '                    "in_place": 0, "of": 0}\n',
         '    if status in ("warming", "unknown") or (not conds and not hold and status != "timed"):\n'
         '        # ── TRADE_REPLAY_LVB_FIX1_20261030 ── the chip read "STATUS —": say what the status is\n'
         '        return {"side": "none", "score": None, "level": None,\n'
         '                "word": {"blocked": "blocked", "warming": "warming up"}.get(status, "—"), "reason": w.get("headline", "")[:80]}\n'
         '    if status == "timed" and not hold:\n'
         '        return {"side": "timed", "score": None, "level": None, "word": "",   # ── TRADE_REPLAY_LVB_FIX1_20261030 ── was "TIMED timed"\n'
         '                "reason": f"next entry {w[\'next\']}" if w.get("next") else "time-based"}   # ── TRADE_REPLAY_LVB_20261030 ──\n'
         '\n'
         '    def closeness(gaps, pct):\n'
         '        gaps = [abs(g) for g in gaps if g is not None]\n'
         '        if not gaps or not spot:\n'
         '            return 0.0, None\n'
         '        g = min(gaps)\n'
         '        return max(0.0, 1.0 - (g / spot * 100.0) / pct), g\n'
         '\n'
         '    if not hold:\n'
         '        # side-aware: conditions tagged "E1 ·", "E2 ·", "+1 needs:", "C1 bullish:" … form one\n'
         '        # group per entry direction — readiness is the CLOSEST direction, never a blend of both\n'
         '        groups: Dict[str, list] = {}\n'
         '        for c_ in conds:\n'
         '            t = c_["text"]\n'
         '            tag = t.split(" · ")[0] if " · " in t[:12] else (t.split(" needs")[0] if " needs" in t[:12]\n'
         '                  else (t.split(":")[0] if t[:3] in ("C1 ", "C2:") else "_"))\n'
         '            groups.setdefault(tag, []).append(c_)\n'
         '        shared = groups.pop("_", [])\n'
         '\n'
         '        def rank(gr):\n'
         '            okn = sum(1 for x in gr if x["ok"] is True)\n'
         '            gp = [abs(v) for v in (_num_of(x.get("value")) for x in gr if x["ok"] is False) if v is not None]\n'
         '            return (okn / len(gr), -(min(gp) if gp else 1e9))\n'
         '        best = (max(groups.values(), key=rank) if groups else []) + shared\n'),
        ('# ── READINESS_BB3_SNX_20261229 ── (TD-417, DEF-403) Beacon and Sphinx: read from their running engine; they bring their own meter\n',
         '# ── READINESS_BB3_SNX_20261229 ── (TD-417, DEF-403) Beacon and Sphinx: read from their running engine; they bring their own meter\n'
         '# ── EMBER_F_20270101 ── (TD-438) and Ember, Edition F: the crossing of the older editions, worked out from candles, is gone\n'),
        ('for _sid in ("BB_V3", "SNX_V1"):\n',
         'for _sid in ("BB_V3", "SNX_V1", "EMC_V1"):\n'),
    ],
    'backend/app/backtest/repo/backtest_repo.py': [
        ('            int(t["ambiguous_fill"]), f"{t[\'max_adverse\']:.2f}",\n'
         '            f"{t[\'max_favorable\']:.2f}", t["qty"],\n',
         '            int(t["ambiguous_fill"]), *(f"{t[k]:.2f}" if t[k] is not None else "" for k in ("max_adverse", "max_favorable")),   # ── EMBER_F_20270101 ── (DEF-422)\n'
         '            t["qty"],\n'),
    ],
    'backend/app/backtest/report/report_engine.py': [
        ('    "IC_V2": "IC2", "IC_V3": "IC3", "IC_V4": "IC4", "TMA_V1": "TMA", "STFC_V1": "STFC", "EMC_V1": "EMC",   # ── UI_ONE_LOOK_20261225 ── the names of the page\n',
         '    "IC_V2": "IC2", "IC_V3": "IC3", "IC_V4": "IC4", "TMA_V1": "TMA", "STFC_V1": "STFC", "EMC_V1": "EMC",   # ── UI_ONE_LOOK_20261225 ── the names of the page\n'
         '    "EMC_V1 F": "EMC F",   # ── EMBER_F_20270101 ── see _group\n'),
        ('\n'
         'def varied_by_strategy(runs: List[dict], varied: Dict[str, List[Any]]) -> Dict[str, List[str]]:\n',
         '\n'
         'def _group(run: dict) -> str:\n'
         '    """The strategy whose runs a run is held against. ── EMBER_F_20270101 ── (TD-438) Ember\'s runs of before Edition F have settings of their own: they\n'
         '    are a group apart, as in Compare Runs (runGroup in emberConfig.js)."""\n'
         '    sid, edition = run.get("strategy_id") or "?", (run.get("config") or {}).get("edition")\n'
         '    return f"{sid} {edition}" if sid == "EMC_V1" and edition else sid\n'
         '\n'
         '\n'
         'def varied_by_strategy(runs: List[dict], varied: Dict[str, List[Any]]) -> Dict[str, List[str]]:\n'),
        ('        where.setdefault(r.get("strategy_id") or "?", []).append(i)\n',
         '        where.setdefault(_group(r), []).append(i)\n'),
        ('    sids = [r.get("strategy_id") for r in runs]\n',
         '    sids = [_group(r) for r in runs]\n'),
        ('    return f"{STRAT_SHORT.get(run.get(\'strategy_id\'), run.get(\'strategy_id\') or \'?\')} {(run.get(\'run_id\') or \'\')[:8]}"\n',
         '    return f"{STRAT_SHORT.get(_group(run), _group(run))} {(run.get(\'run_id\') or \'\')[:8]}"\n'),
        ('            "label": _run_label(r, varied, i, differs[r.get("strategy_id") or "?"]),\n',
         '            "label": _run_label(r, varied, i, differs[_group(r)]),\n'),
        ('        idx = [i for i, r in enumerate(runs) if (r.get("strategy_id") or "?") == sid]\n',
         '        idx = [i for i, r in enumerate(runs) if _group(r) == sid]\n'),
        ('        have = {sid: {k for i, r in enumerate(runs) if (r.get("strategy_id") or "?") == sid for k in varied if varied[k][i] is not None} for sid in differs}\n',
         '        have = {sid: {k for i, r in enumerate(runs) if _group(r) == sid for k in varied if varied[k][i] is not None} for sid in differs}\n'),
        ('                                [[_axis_label(k)] + [_value(k, varied[k][i]) if k in have[r.get("strategy_id") or "?"] else "—" for i, r in enumerate(runs)] for k in order]))\n',
         '                                [[_axis_label(k)] + [_value(k, varied[k][i]) if k in have[_group(r)] else "—" for i, r in enumerate(runs)] for k in order]))\n'),
        ('                vals = {_kind(k, v): v for v, r in zip(varied[k], runs) if k in have[r.get("strategy_id") or "?"]}\n',
         '                vals = {_kind(k, v): v for v, r in zip(varied[k], runs) if k in have[_group(r)]}\n'),
        ('        own = [r for r in runs if (r.get("strategy_id") or "?") == sid]\n',
         '        own = [r for r in runs if _group(r) == sid]\n'),
    ],
    'backend/app/backtest/report/test_report_engine.py': [
        ('\n'
         'js = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), *[".."] * 4, "frontend", "src", "pages", "backtest", "runDiff.js"), encoding="utf-8").read()\n',
         '\n'
         "# ── EMBER_F_20270101 ── (TD-438) Ember's runs of before Edition F have settings of their own\n"
         'EMC_E, EMC_F = {"lots": 10, "ema_fast": 7, "ema_slow": 20, "sel_prem_min": 40}, {"edition": "F", "lots": 10, "quiet_in": 3.0, "stop_pct": 30.0, "pause_on": True}\n'
         'rep = E.generate_report([run("a", "EMC_V1", EMC_E, [100]), run("b", "EMC_V1", EMC_F, [300]), run("c", "EMC_V1", dict(EMC_F, stop_pct=40.0), [500]), run("d", "VET_V1", VET, [1])], "t", 0)\n'
         'md = rep["markdown"]\n'
         'check("TC-EMF-0581", rep["summary"]["varied_axes"] == ["Stop %"] and cells(section(md, "1.")) == [["Setting", "EMC aaaaaaaa", "EMC F bbbbbbbb", "EMC F cccccccc", "VET dddddddd"], ["Stop %", "—", "30", "40", "—"]],\n'
         '      "a run of Ember\'s older rules and one of its new ones are not held against each other; two of the new ones are, as for every strategy", section(md, "1."))\n'
         'check("TC-EMF-0582", [r[:4] for r in cells(section(md, "3."))[1:]] == [["Stop %", "30", "1", "₹300"], ["", "40", "1", "₹500"]] and "### EMC F" in section(md, "3.")\n'
         '      and "**EMC, 1 run:** EMA fast 7" in md and "**EMC F, 2 runs:** Edition F" in md and rep["summary"]["strategies"] == ["EMC_V1", "VET_V1"],\n'
         '      "the effect of a setting is counted over the new runs alone, and the settings each of the two have in common stand apart at the end", (section(md, "3."), md[-1800:]))\n'
         'md = E.generate_report([run("a", "EMC_V1", EMC_E, [100]), run("b", "EMC_V1", EMC_F, [300])], "t", 0)["markdown"]\n'
         'check("TC-EMF-0581", "No setting differs" in section(md, "1.") and "Nothing was varied" in section(md, "3."), "one run of each: nothing is said to differ", section(md, "1."))\n'
         '\n'
         'js = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), *[".."] * 4, "frontend", "src", "pages", "backtest", "runDiff.js"), encoding="utf-8").read()\n'),
    ],
    'backend/app/backtest/tools/test_index_history.py': [
        ('from app.backtest.vet.backtest_vet_runner import run_vet_backtest         # noqa: E402\n',
         'from app.backtest.vet.backtest_vet_runner import run_vet_backtest         # noqa: E402\n'
         'from app.config.fixture_emc_e import EDITION_E                           # noqa: E402\n'),
        ('    cfg = to_runner_config(sid, dict(load_strategy_config(sid)), D0)[0]\n',
         '    cfg = to_runner_config(sid, dict(EDITION_E if sid == "EMC_V1" else load_strategy_config(sid)), D0)[0]      # ── EMBER_F_20270101 ── Ember\'s older rules\n'),
    ],
    'backend/app/config/account_bindings.py': [
        ('# backend/app/config/account_bindings.py\n'
         '# ============================================================\n'
         '# ACC2 BEGIN — Per-strategy execution-account binding (D2c)\n'
         '#\n'
         '# SINGLE SOURCE: ~/.scalp-app/angelone/bindings.json\n'
         '#   { "SCALP_V3": "ANGELONE", ... }   (absent strategy -> registry default)\n'
         '#\n'
         '# lots_whitelist.py discipline applies: this module deliberately imports\n'
         '# NOTHING heavy — executor_factory and acc2_routes both consume it, and\n'
         '# it must never drag FastAPI or broker SDKs into the execution path.\n'
         '#\n'
         '# D8 layer 1: STRATEGY_SIDE labels buy-side vs sell-side families;\n'
         '# conflict_check() flags any account carrying both sides so the UI can\n'
         '# show the two-tap netting warning before save.\n'
         '# ============================================================\n'
         '\n'
         'import json\n'
         'import os\n'
         'import tempfile\n'
         'from pathlib import Path\n'
         'from typing import Dict, List\n'
         '\n'
         'BINDINGS_PATH = (Path.home() / ".scalp-app" / "angelone" / "bindings.json")\n'
         '\n'
         'VALID_BROKERS = ("ZERODHA", "ANGELONE")\n'
         'DEFAULT_BROKER = "ZERODHA"\n'
         '\n'
         '# ── ACC2_W3 ── Strategies whose FULL execution path (entry, exit, EOD,\n'
         '# MTM-kill) resolves through the binding. Only these may bind to the\n'
         '# secondary account. Everything else stays on the registry default until\n'
         "# its family is wired end-to-end (W3.1) — a binding the exit paths don't\n"
         '# honor is a cross-account misfire waiting to happen, so resolve_broker\n'
         '# ignores bindings for non-bindable ids (fail closed onto ZERODHA).\n'
         'BINDABLE_STRATEGIES = (\n'
         '    "SCALP_V1", "SCALP_V3", "SCALP_V5",\n'
         '    # ── ACC2_W31 2026-08-17 ── wired through get_executor_for_strategy()\n'
         '    "TSG_V1", "IC_V1", "IC_V2", "IC_V4", "TMA_V1", "HA_V1", "BB_V1", "BB_V2",\n'
         '    "TSG_V2",   # ── TSG_V2_20261216 ── same executor path as TSG_V1\n'
         '    # ── TMA_V2 2026-08-19 ── same executor path as TMA_V1 (get_executor_for_strategy)\n'
         '    "TMA_V2",\n'
         '    # ── VET_V1 2026-08-29 ── same executor path (get_executor_for_strategy)\n'
         '    "VET_V1",\n'
         '    "ORB_V1",   # ── ORB_V1 2026-09-03 ── same executor path\n'
         '    "EMC_V1",   # ── EMC_V1_LIVE_20261011 ── same executor path (get_executor_for_strategy)\n'
         '    # ── BRK_V1 BRK_V1_LIVE_20260902 ── same executor path (get_executor_for_strategy)\n',
         '# backend/app/config/account_bindings.py\n'
         '# ============================================================\n'
         '# ACC2 BEGIN — Per-strategy execution-account binding (D2c)\n'
         '#\n'
         '# SINGLE SOURCE: ~/.scalp-app/angelone/bindings.json\n'
         '#   { "SCALP_V3": "ANGELONE", ... }   (absent strategy -> registry default)\n'
         '#\n'
         '# lots_whitelist.py discipline applies: this module deliberately imports\n'
         '# NOTHING heavy — executor_factory and acc2_routes both consume it, and\n'
         '# it must never drag FastAPI or broker SDKs into the execution path.\n'
         '#\n'
         '# D8 layer 1: STRATEGY_SIDE labels buy-side vs sell-side families;\n'
         '# conflict_check() flags any account carrying both sides so the UI can\n'
         '# show the two-tap netting warning before save.\n'
         '# ============================================================\n'
         '\n'
         'import json\n'
         'import os\n'
         'import tempfile\n'
         'from pathlib import Path\n'
         'from typing import Dict, List\n'
         '\n'
         'BINDINGS_PATH = (Path.home() / ".scalp-app" / "angelone" / "bindings.json")\n'
         '\n'
         'VALID_BROKERS = ("ZERODHA", "ANGELONE")\n'
         'DEFAULT_BROKER = "ZERODHA"\n'
         '\n'
         '# ── ACC2_W3 ── Strategies whose FULL execution path (entry, exit, EOD,\n'
         '# MTM-kill) resolves through the binding. Only these may bind to the\n'
         '# secondary account. Everything else stays on the registry default until\n'
         "# its family is wired end-to-end (W3.1) — a binding the exit paths don't\n"
         '# honor is a cross-account misfire waiting to happen, so resolve_broker\n'
         '# ignores bindings for non-bindable ids (fail closed onto ZERODHA).\n'
         'BINDABLE_STRATEGIES = (\n'
         '    "SCALP_V1", "SCALP_V3", "SCALP_V5",\n'
         '    # ── ACC2_W31 2026-08-17 ── wired through get_executor_for_strategy()\n'
         '    "TSG_V1", "IC_V1", "IC_V2", "IC_V4", "TMA_V1", "HA_V1", "BB_V1", "BB_V2",\n'
         '    "TSG_V2",   # ── TSG_V2_20261216 ── same executor path as TSG_V1\n'
         '    # ── TMA_V2 2026-08-19 ── same executor path as TMA_V1 (get_executor_for_strategy)\n'
         '    "TMA_V2",\n'
         '    # ── VET_V1 2026-08-29 ── same executor path (get_executor_for_strategy)\n'
         '    "VET_V1",\n'
         '    "ORB_V1",   # ── ORB_V1 2026-09-03 ── same executor path\n'
         '    # ── BRK_V1 BRK_V1_LIVE_20260902 ── same executor path (get_executor_for_strategy)\n'),
        ('# other strategy trades Sensex contracts, so nothing can net against them.\n',
         '# strategy sells Sensex contracts (Ember buys them too), so nothing can net against them.\n'),
        ('ZERODHA_ONLY_STRATEGIES = ("SNX_V1", "BB_V3")\n',
         '# ── EMBER_F_20270101 ── (TD-438) Ember buys Sensex options on their expiry day, with the same order code: Account 1 only, whatever\n'
         '# bindings.json still says from before. It stays in STRATEGY_SIDE below: on the other days it buys NIFTY options, which others sell.\n'
         'ZERODHA_ONLY_STRATEGIES = ("SNX_V1", "BB_V3", "EMC_V1")\n'),
        ('    "EMC_V1": "BUY",   # ── EMC_V1_LIVE_20261011 ── single long option, CE or PE\n',
         '    "EMC_V1": "BUY",   # ── EMC_V1_LIVE_20261011 ── one long option at a time, CE or PE\n'),
        ('        return {k: v for k, v in raw.items() if v in VALID_BROKERS}\n',
         '        return {k: v for k, v in raw.items() if v in VALID_BROKERS and k in BINDABLE_STRATEGIES}   # ── EMBER_F_20270101 ── one that cannot be bound any more trades on Account 1, and the pages say so\n'),
    ],
    'backend/app/config/live_change.py': [
        ('            return f"Lots must be {MAX_LOTS} or fewer."\n',
         '            return f"Lots must be {MAX_LOTS} or fewer."\n'
         '    return ember_problem(before, after) if strategy_id == "EMC_V1" else ""\n'
         '\n'
         '\n'
         "# ── EMBER_F_20270101 ── (TD-438) what else Ember's Settings can change: its mode, five ways in, Sensex's expiry day, the units in a lot, days × lots\n"
         'EMBER_SWITCHES = {"sensex_expiry_on": "Sensex on its expiry day", "pause_on": "Pause", "trend_on": "Trend", "turn_on": "Turn", "trap_on": "Trap", "morning_on": "Morning put"}\n'
         'EMBER_UNITS = {"lot_size_n": "NIFTY", "lot_size_s": "Sensex"}\n'
         '\n'
         '\n'
         'def ember_problem(before: dict, after: dict) -> str:\n'
         '    """Why one of those is refused, "" when they are fine; as in lots_problem only what the save changes is judged."""\n'
         '    from app.backtest.engine.dte_lots import parse_dte_lot_mult\n'
         '    new = {k: v for k, v in after.items() if k not in before or type(v) is not type(before[k]) or v != before[k]}\n'
         '    if new.get(MODE_KEY, "OFF") not in ("OFF", "PAPER", "LIVE", "PAPER_LIVE"):\n'
         '        return "The mode is OFF, PAPER or LIVE."\n'
         '    for k, name in EMBER_SWITCHES.items():\n'
         '        if not isinstance(new.get(k, True), bool):\n'
         '            return f"{name} must be on or off."\n'
         '    for k, name in EMBER_UNITS.items():\n'
         '        v = new.get(k, 0)\n'
         '        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v % 1:\n'
         '            return f"Units in a {name} lot must be a whole number, 0 = the contract\'s own lot."\n'
         '    days = new.get(DTE_KEY, {})\n'
         '    if not isinstance(days, dict) or len(parse_dte_lot_mult(days)) != len(days) or any(float(v) < 0 for v in days.values()):\n'
         '        return "DTE × lots must be like 0:2, 3:0 (trading days to expiry : times the lots, 0 = no trades that day)."\n'),
    ],
    'backend/app/config/strategy_loader.py': [
        ('    # ── EMC_V1_LIVE_20261011 BEGIN ── the SEALED configuration (2026-10-11,\n'
         '    # backtest d0df644b: ₹62.15L / DD ₹4.40L at 10 lots, 2020–26, 7/7 years).\n'
         "    # Keys are the backtest runner's own vocabulary — the live engine parses\n"
         "    # them with the runner's _merge_cfg / validate. User-facing: mode, lots,\n"
         '    # DTE × lots. Everything else is sealed.\n'
         '    # Live/backtest divergence ledger: (1) paper fills SL/TP at the first\n'
         '    # polled LTP through the level (backtest: AT the level); (2) entries at\n'
         '    # the market right after the decision minute (backtest: next 1m open);\n'
         '    # (3) no broker-side stop while the app is down; (4) a pending setup is\n'
         '    # not resurrected after a restart; (5) ── EMC_E_SEAL_20261212 ── nor is a\n'
         '    # pending re-arm after a TP (E11); (6) live warms the E10 arming state on\n'
         '    # the last warm-up sessions only (the backtest from its run start) — the\n'
         '    # same convergence the EMA pair already relies on.\n',
         '    # ── EMBER_F_20270101 ── BEGIN — EMC_V1 "Ember", Edition F (TD-438): what Settings can change. The rules are fixed and are NOT here: they come\n'
         '    # from engine/emc/ember_core.FLAT_DEFAULTS, for the backtest and the live engine alike. A file from before this edition is\n'
         '    # taken over by ember_settings() below.\n'),
        ('    "EMC_V1": {\n'
         '        "trade_execution_mode": "PAPER",\n'
         '        "underlying": "NIFTY",\n'
         '        "lots": 1,\n',
         '    "EMC_V1": {\n'
         '        "edition": "F",\n'
         '        "trade_execution_mode": "PAPER",\n'
         '        "lots": 1,\n'),
        ('        "lot_size": 0,                    # 0 = index constant (65)\n'
         '        "dte_lot_mult": {},\n'
         '        "skip_expiry_day": False,\n'
         '        "spot_tf": 5, "opt_tf": 5,\n'
         '        "ema_fast": 7, "ema_slow": 20,\n'
         '        "warmup_sessions": 5, "opt_warmup_sessions": 3, "opt_min_bars": 0,\n'
         '        "opt_check": "intrabar",\n'
         '        "direction": "BOTH",\n'
         '        "first_candle_cross": True,\n'
         '        "sel_prem_min": 150, "sel_prem_max": 200, "sel_pick": "highest",\n'
         '        "fill_mode": "next_open",\n'
         '        "sl_pts": 31, "tp_pts": 100,\n'
         '        "trail_on": False, "trail_trigger_pts": 20, "trail_gap_pts": 15,\n'
         '        "xover_exit": True,\n'
         '        "arm_skip_from": "09:30",\n'
         '        "arm_skip_to": "11:00",           # ── EMC_E_SEAL_20261212 ── was 10:00\n'
         '        "entry_cutoff": "14:00", "eod_square_off": "15:15",\n'
         '        "max_trades_per_day": 0, "max_losses_per_day": 4,\n'
         '        # ── EMC_E_SEAL_20261212 ── Edition E (TD-194, 12 Dec 2026): backtest\n'
         '        # 2020-08..2026-08, 10 lots, ₹0 slippage: ₹58.89L / DD ₹2.19L / 10 of 73\n'
         '        # months losing (the 2026-10-11 seal: ₹50.92L / ₹4.56L / 28 on the same\n'
         '        # realigned data). Runner vocabulary (E10–E13 in emc_v1_engine).\n'
         '        "arm_hyst_pct": 0.0075,           # a cross arms once EMA7 is 0.0075 % past EMA20\n'
         '        "rearm_after_tp": True,           # after a target, arm the same side again\n'
         '        "blackout_no_entry": True,        # no entries inside the 09:30–11:00 blackout\n'
         '        "expiry_sl_pts": 18,              # expiry day: SL 18 (31 on other days)\n'
         '        "expiry_entry_cutoff": "13:15",   # expiry day: no new entries from 13:15\n',
         '        "lot_size_n": 0, "lot_size_s": 0,  # units in a NIFTY and a Sensex lot, 0 = the contract\'s own (65; 20, and 25 from the 7 Jan 2027 expiry)\n'
         '        "dte_lot_mult": {},                # {"0": 2, "3": 0}: sessions left to the expiry of the contract traded that day → times the lots, 0 = no trades\n'
         '        "sensex_expiry_on": True,          # on the day Sensex\'s own weekly contract ends, Sensex\'s options instead of NIFTY\'s\n'
         '        "pause_on": True, "trend_on": True, "turn_on": True, "trap_on": True, "morning_on": True,      # the five ways in\n'),
        ('    # ── EMC_V1_LIVE_20261011 END ──\n',
         '    # ── EMBER_F_20270101 ── END\n'),
        ('\n'
         'def _get_strategy_path(strategy_id: str) -> Path:\n',
         '\n'
         "# ── EMBER_F_20270101 ── (TD-438) Ember's Edition F has other rules, so other settings, than the editions before it. A file without its\n"
         '# "edition" is from before: it keeps its mode, its lots and its days × lots, the rest comes from the defaults. Nobody chose real money\n'
         '# for the new rules there: LIVE and PAPER_LIVE are PAPER until Settings are saved once; OFF stays OFF. From that save on the mode is\n'
         '# the one that was chosen. Used on every read (the file is not touched) and on every save: an app page from before the update, a\n'
         "# licence's change or Fleet Support can still send the old rules' keys, and what Ember does not know is left out.\n"
         'def ember_settings(saved) -> dict:\n'
         '    out, saved = deepcopy(DEFAULT_STRATEGY_CONFIGS["EMC_V1"]), saved if isinstance(saved, dict) else {}\n'
         '    before = saved.get("edition") != out["edition"]\n'
         '    keep = ("trade_execution_mode", "lots", "dte_lot_mult") if before else tuple(out)\n'
         '    out.update({k: deepcopy(saved[k]) for k in (*keep, "paper_lots") if k in saved})      # paper_lots: every strategy\'s own key (lots_whitelist)\n'
         '    if before and str(out["trade_execution_mode"]).upper() != "OFF":\n'
         '        out["trade_execution_mode"] = "PAPER"\n'
         '    return out\n'
         '\n'
         '\n'
         'def _get_strategy_path(strategy_id: str) -> Path:\n'),
        ('    # ── EMC_E_SEAL_20261212 ── Edition E became the EMC_V1 default in\n'
         '    # the release after v12.0.62. A file saved before it (no arm_hyst_pct key) that still holds\n'
         '    # the untouched 2026-10-11 seal moves to E in full (its blackout 09:30–10:00\n'
         '    # becomes 09:30–11:00; the new keys come from the default above) — the\n'
         '    # seal is not user-editable, so nobody chose those values. A file whose\n'
         '    # sealed keys were edited by hand keeps them, with the E rules OFF, so it\n'
         '    # never runs half of Edition E.\n'
         '    if strategy_id == "EMC_V1" and isinstance(cfg, dict) and "arm_hyst_pct" not in cfg:\n'
         '        _seal = {"ema_fast": 7, "ema_slow": 20, "sl_pts": 31, "tp_pts": 100, "sel_prem_min": 150,\n'
         '                 "sel_prem_max": 200, "entry_cutoff": "14:00", "eod_square_off": "15:15",\n'
         '                 "max_losses_per_day": 4, "arm_skip_from": "09:30", "arm_skip_to": "10:00"}\n'
         '        if all(k not in cfg or cfg[k] == v for k, v in _seal.items()):\n'
         '            merged["arm_skip_to"] = "11:00"\n'
         '        else:\n'
         '            merged.update({"arm_hyst_pct": 0.0, "rearm_after_tp": False, "blackout_no_entry": False,\n'
         '                           "expiry_sl_pts": 0, "expiry_entry_cutoff": ""})\n',
         '    if strategy_id == "EMC_V1":   # ── EMBER_F_20270101 ──\n'
         '        merged = ember_settings(cfg)\n'
         '        if not isinstance(merged["dte_lot_mult"], dict):   # typed into the file as "0:2, 3:0": the engine reads that, the page shows a table\n'
         '            from app.backtest.engine.dte_lots import parse_dte_lot_mult\n'
         '            merged["dte_lot_mult"] = {str(k): int(v) if v == int(v) else v for k, v in parse_dte_lot_mult(merged["dte_lot_mult"]).items()}\n'),
        ('def save_strategy_config(strategy_id: str, cfg: dict):\n',
         'def save_strategy_config(strategy_id: str, cfg: dict):\n'
         '    if strategy_id == "EMC_V1":   # ── EMBER_F_20270101 ── whoever saves\n'
         '        cfg = ember_settings(cfg)\n'),
    ],
    'backend/app/db/paper_trade_squareoff.py': [
        ("from app.db.live_rows import book   # ── LIVE_TRADES_TABLE_20261229 ── Breaker's, Outrider's and Ember's LIVE rows are swept as before, in `trades`\n",
         "from app.db.live_rows import book   # ── LIVE_TRADES_TABLE_20261229 ── Breaker's and Outrider's LIVE rows are swept as before, in `trades`\n"),
        ('OVERNIGHT_EXEMPT_STRATEGIES = ("IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "TMA_V2", "VET_V1", "TMA_V1", "BB_V3", "SNX_V1")   # ── SNX_V1_20261228 ── SNX_V1 weekend and evening trade   # ── BB3_PAPER_20261226 ── BB_V3 weekend call   # ── TSG_V2_20261216 ── ── FLEET_MODES_20260923 ── TMA_V1 twins may carry\n',
         '# ── EMBER_F_20270101 ── (TD-438) EMC_V1: Ember holds nothing overnight on purpose, but it owns its rows as Sphinx and Beacon\n'
         '# do. Its engine sells at 15:01 and goes on until the option is gone, its own job looks at 15:17, and a real option that could not\n'
         '# be sold that day is taken up at the next start and sold at 09:16. The sweep here also closes LIVE rows (in the app only, no order\n'
         '# goes out): it would write a real option off as sold, and nobody would watch it any more. A paper row left behind ends as STALE at\n'
         '# its next start.\n'
         'OVERNIGHT_EXEMPT_STRATEGIES = ("IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "TMA_V2", "VET_V1", "TMA_V1", "BB_V3", "SNX_V1", "EMC_V1")   # ── SNX_V1_20261228 ── SNX_V1 weekend and evening trade   # ── BB3_PAPER_20261226 ── BB_V3 weekend call   # ── TSG_V2_20261216 ── ── FLEET_MODES_20260923 ── TMA_V1 twins may carry\n'),
    ],
    'backend/app/db/test_paper_trade_squareoff.py': [
        ('    assert SQ.OVERNIGHT_EXEMPT_STRATEGIES == ("IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "TMA_V2", "VET_V1", "TMA_V1", "BB_V3", "SNX_V1")   # ── BB3_PAPER_20261226 ── Beacon holds its weekend call overnight; its own 15:23 job is the backstop   # ── SNX_V1_20261228 ── so does Sphinx with its evening trade\n',
         '    # ── EMBER_F_20270101 ── (TD-438) Ember sells its real option until it is gone, also on the next morning: the sweep must not write it off.\n'
         '    assert SQ.OVERNIGHT_EXEMPT_STRATEGIES == ("IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "TMA_V2", "VET_V1", "TMA_V1", "BB_V3", "SNX_V1", "EMC_V1")   # ── BB3_PAPER_20261226 ── Beacon holds its weekend call overnight; its own 15:23 job is the backstop   # ── SNX_V1_20261228 ── so does Sphinx with its evening trade\n'),
    ],
    'backend/app/engine/bb_v3/beacon_engine.py': [
        ("# Shape: EmcEngine's (Ember): its own daemon thread, REST only (no new KiteTicker), one tick() a second:\n",
         "# Shape: that of Ember's first engine: its own daemon thread, REST only (no new KiteTicker), one tick() a second:\n"),
    ],
    'backend/app/engine/emc/emc_runtime.py': [
        ('# ── EMC_V1 RUNTIME ── async entrypoint (ORB/BRK pattern). Fence: EMC_V1_LIVE_20261011\n'
         '# Never raises out; kill adapter registered at boot; executor re-attach loop.\n'
         "# Restart restore (open row, day counters) happens inside the engine's boot,\n"
         "# after the day's config is read.\n"
         '\n',
         '# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember": the async entrypoint of the new edition, Sphinx\'s and Beacon\'s pattern (the names are those of the editions\n'
         '# before). Never raises out; the KILL adapter is registered at boot; the order connection for LIVE is built at boot and tried again every minute until it is\n'
         "# there (PAPER does not need it). An open trade, today's trades and today's index are taken up by the engine.\n"),
        ('from app.engine.emc.emc_manager import EmcManager, STRATEGY_ID\n'
         'from app.engine.emc.emc_engine import EmcEngine\n',
         'from app.engine.emc.ember_manager import EmberManager, STRATEGY_ID\n'
         'from app.engine.emc.ember_engine import EmberEngine\n'),
        ('_MANAGER: Optional[EmcManager] = None\n'
         '_ENGINE: Optional[EmcEngine] = None\n',
         '_MANAGER: Optional[EmberManager] = None\n'
         '_ENGINE: Optional[EmberEngine] = None\n'),
        ('def get_emc_manager() -> Optional[EmcManager]:\n',
         'def get_emc_manager() -> Optional[EmberManager]:\n'),
        ('def get_emc_engine() -> Optional[EmcEngine]:\n',
         'def get_emc_engine() -> Optional[EmberEngine]:\n'),
        ('    return _ENGINE\n',
         '    return _ENGINE\n'
         '\n'
         '\n'
         'def _executor():\n'
         '    from app.execution.executor_factory import get_executor_for_strategy\n'
         '    return get_executor_for_strategy(STRATEGY_ID)\n'),
        ('            from app.execution.executor_factory import get_executor_for_strategy\n'
         '            executor = get_executor_for_strategy(STRATEGY_ID)\n',
         '            executor = _executor()\n'),
        ('            write_audit_log(f"[EMC][RUNTIME] executor build failed ({e!r}) — PAPER unaffected; LIVE will alert "\n'
         '                            f"at entry")\n'
         '        _MANAGER = EmcManager(executor=executor)\n'
         '        _ENGINE = EmcEngine(_MANAGER, broker_manager)\n',
         '            write_audit_log(f"[EMC][RUNTIME] executor build failed ({e!r}) — PAPER unaffected; LIVE will say so at the entry")\n'
         '        _MANAGER = EmberManager(executor=executor)\n'
         '        _ENGINE = EmberEngine(_MANAGER, broker_manager)\n'),
        ('        write_audit_log("[EMC][RUNTIME] EMC_V1 runtime up (engine=on)")\n',
         '        write_audit_log(f"[EMC][RUNTIME] EMC_V1 runtime up (Edition F, engine on, mode {_MANAGER.mode()})")\n'),
        ('                    from app.execution.executor_factory import get_executor_for_strategy\n'
         '                    _MANAGER.attach_executor(get_executor_for_strategy(STRATEGY_ID))\n'
         '                    write_audit_log("[EMC][RUNTIME] executor re-attached")\n',
         '                    _MANAGER.attach_executor(_executor())\n'
         '                    write_audit_log("[EMC][RUNTIME] executor attached")\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_engine.py': [
        ('                k = core.pick_strike(a["spot"], side, cap, lambda K: c.quote(K, side, m), self.cfg)\n',
         '                k = core.pick_strike(a["spot"], side, cap, lambda K: c.quote(K, side, m) if (K, side) in c.listed and self.gm.alone(c.listed[(K, side)]["sym"]) else None, self.cfg)      # ── EMBER_F_20270101 ──\n'),
        ('            if v is None:\n',
         '            if v is None or not self.gm.alone(v["sym"]):             # ── EMBER_F_20270101 ── (another LIVE strategy holds it: the next strike)\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_manager.py': [
        ('        self.stored = True                                 # the row in the trade book has all its units\n',
         '        self.stored = True                                 # the row in the trade book has all its units\n'
         '        self.missing: Optional[dict] = None                # ── EMBER_F_20270101 ── another strategy holds the option too, and so many units of this trade are not there\n'),
        ('    ALONE = False                                          # ── LIVE_DAY1_20261229 ── a contract that another strategy holds is not bought (Beacon)\n',
         '    ALONE = True                                           # ── LIVE_DAY1_20261229 ── a contract that another strategy holds is not bought (Beacon; ── EMBER_F_20270101 ── Sphinx too: Ember buys Sensex options now)\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_orders.py': [
        ('LAG_S = 30.0                       # the list of positions may be so far behind the list of orders\n',
         'LAG_S = 30.0                       # the list of positions may be so far behind the list of orders\n'
         'THEIRS_S = 12.0                    # ── EMBER_F_20270101 ── what the others hold is asked every ten seconds while a trade is open: a sale uses that answer\n'),
        ('\n'
         '    def _by_orders(self, pos) -> Optional[int]:\n',
         '\n'
         '    _asked = ("", 0.0, 0)                                  # (the last answer of _theirs: option, when, units)\n'
         '\n'
         '    def _theirs(self, symbol: str, old: float = 0.0) -> int:\n'
         '        """── EMBER_F_20270101 ── (TD-438) Units of the option that other LIVE strategies have bought on the same account, by their own books: one may buy it after this one (see\n'
         '        alone()). What they have only asked for does not count. old = "none" of so many seconds ago will do. 0 = none, or nobody can say."""\n'
         '        sym, at, n = self._asked\n'
         '        if old and sym == symbol and not n and 0 <= self.clock() - at <= old:\n'
         '            return 0\n'
         '        try:\n'
         '            from app.execution import broker_truth as BT\n'
         '            n = sum(max(0, int(n)) for n in (BT.LEDGER.holders(symbol, self.SID, booked=True) or {}).values())\n'
         '        except Exception:\n'
         '            n = 0\n'
         '        self._asked = (symbol, self.clock(), n)\n'
         '        return n\n'
         '\n'
         '    def _by_orders(self, pos) -> Optional[int]:\n'),
        ('            return True\n'
         '        if not self._buys_known:                           # the first real buy of this run: is one from before a restart left?\n',
         '            return True\n'
         "        try:                                               # ── EMBER_F_20270101 ── (TD-438) the Stop button, the day's loss limit: said once a day, not at every signal\n"
         '            from app.risk import account_guard as AG\n'
         '            if AG.refuse(self.SID):\n'
         '                return True\n'
         '        except Exception as e:                             # (place_buy asks it too)\n'
         '            write_audit_log(f"[{self.TAG}][GUARD] {e!r}")\n'
         '        if not self._buys_known:                           # the first real buy of this run: is one from before a restart left?\n'),
        ('        return False\n'
         '\n',
         '        return False\n'
         '\n'
         '    def alone(self, symbol: str) -> bool:\n'
         '        """── EMBER_F_20270101 ── (TD-438) May this contract be the one to buy? Not when another LIVE strategy holds it on the same account: a sale asks Zerodha how\n'
         '        many units the account has, and could sell theirs. Asked while the strike is chosen, so the next one that fits is taken. On PAPER always yes; what cannot be\n'
         '        read is refused by _buy_live."""\n'
         '        if not self.ALONE or self.mode() != "LIVE":\n'
         '            return True\n'
         '        try:\n'
         '            from app.execution import broker_truth as BT\n'
         '            return not BT.LEDGER.holders(symbol, self.SID)\n'
         '        except Exception:\n'
         '            return True\n'
         '\n'),
        ('        if held is None or held < rest and not self._orders_behind(pos):      # (── SNX_BROKER_STOP_20261229 ── its stop order may have sold them, and for a minute only the holdings show it) not readable, behind, or empty by mistake: the orders of today tell what is left of a trade of today\n',
         "        theirs = self._theirs(pos.symbol, THEIRS_S if held == rest else 0.0) if held is not None else 0      # ── EMBER_F_20270101 ── (just these units are there: what the stop order's check was told within ten seconds will do)\n"
         '        if held is None or held < rest + theirs and not self._orders_behind(pos):      # (── SNX_BROKER_STOP_20261229 ── its stop order may have sold them, and for a minute only the holdings show it) not readable, behind, or empty by mistake: the orders of today tell what is left of a trade of today\n'),
        ('        if held < rest and self.clock() - pos.booked_at < LAG_S:\n',
         '        if held < rest + theirs and self.clock() - pos.booked_at < LAG_S:\n'),
        ('            return None\n'
         '        if held <= 0:\n',
         '            return None\n'
         '        if pos.missing and held > pos.missing.get("left", held) and self.clock() - self._sold_at < LAG_S:      # ── EMBER_F_20270101 ── (the positions do not show the sale of the first part yet: what they show too much is not this trade\'s)\n'
         '            self._wait(2.0)\n'
         '            return None\n'
         '        if theirs and held < rest + theirs:                # ── EMBER_F_20270101 ──\n'
         '            rest = self._beside(pos, max(0, held - theirs), rest, px)\n'
         '            if pos.missing:\n'
         '                pos.missing["left"] = theirs\n'
         '            if not rest:\n'
         '                return (self._average(pos), reason if reason in ("KILL", "MANUAL") else "BROKER_FLAT") if pos.sold_units >= pos.qty else None\n'
         '            held = rest\n'
         '        if held <= 0:\n'),
        ('            return False\n'
         '        n, px = min(int(s["units"]), max(0, pos.qty - pos.sold_units - held)), float(s.get("avg") or s.get("px") or pos.mark or pos.entry_px)\n',
         '            return False\n'
         '        held -= self._theirs(pos.symbol)                   # ── EMBER_F_20270101 ──\n'
         '        n, px = min(int(s["units"]), max(0, pos.qty - pos.sold_units - held)), float(s.get("avg") or s.get("px") or pos.mark or pos.entry_px)\n'),
        ('                        f"so it has sold {n}")\n'
         '        return True\n'
         '\n',
         '                        f"so it has sold {n}")\n'
         '        return True\n'
         '\n'
         '    def _beside(self, pos, own: int, rest: int, px: float) -> int:\n'
         '        """── EMBER_F_20270101 ── (TD-438) Another LIVE strategy has bought this option too, and the account has fewer units than both together: own = what is left when\n'
         '        theirs are taken off. Theirs are not sold. Ours that are missing were sold in Kite when an order there shows it, else when it stays so for two minutes (for some\n'
         '        seconds the other strategy\'s book may still list what it has just sold). -> the units that may be sold now, 0 = none now."""\n'
         '        from app.execution import broker_truth as BT\n'
         '        t, miss = self.clock(), rest - own\n'
         '        n, avg, ids = BT.closed_outside(self.executor, pos.symbol, self.SID, False, want=rest, entry_ts=pos.entry_ts)\n'
         '        if n:\n'
         '            say = f"{n} units of it were sold in Kite at ₹{avg:,.2f}. The app books them at that price and sends no order for them."\n'
         '        else:\n'
         '            m = pos.missing = pos.missing if pos.missing and pos.missing["n"] == miss else {"n": miss, "at": t, "k": 0}\n'
         '            m["k"] += 1\n'
         '            if m["k"] < NONE_READS or t - m["at"] < NONE_S:\n'
         '                write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: another strategy holds it too, {own} of {rest} units are left for this one")\n'
         '                if not own:\n'
         '                    s = self._wait(None if t - m["at"] >= LAG_S else 2.0)\n'
         '                    if t - m["at"] >= LAG_S:\n'
         '                        self.alert_once(f"flat{pos.symbol}{pos.sig_ts}", "SNX_NOT_THERE", f"{pos.symbol}: Zerodha shows only the units of another strategy, and no sale explains "\n'
         '                                        f"that. No order is sent. The app looks again in {s:.0f} s, and books it as closed when that stays so for 2 minutes.", "error")\n'
         '                return own\n'
         '            n, avg = miss, self._gone(pos.symbol, miss, px) / miss\n'
         '            say = (f"{n} units of it are not in the account any more, only those of another strategy. At what price they were sold is not known: ₹{avg:,.2f} is booked, take the "\n'
         '                   "result from Kite.")\n'
         '        pos.missing = None\n'
         '        pos.sold_units, pos.sold_value = pos.sold_units + n, pos.sold_value + n * avg\n'
         '        self._keep_sale(pos)\n'
         '        self._alert("BROKER_FLAT", f"{pos.symbol}: {say}", "warning")\n'
         '        return min(own, pos.qty - pos.sold_units)\n'
         '\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_stop.py': [
        ('        if s is None:\n',
         '        if s is None:\n'
         '            if units <= 0 and p.stop_tried:                # ── EMBER_F_20270101 ──\n'
         '                self._bare(p)\n'),
        ('        if st != "gone":\n'
         '            p.stop_lost = p.stop_lost + 1\n'
         '            self._stop_said = True\n'
         '            self._alert("GTT_FAIL", f"{p.symbol}: its stop order is gone at Zerodha ({st}). The app watches the stop itself every 2 seconds, so keep it running" + (\n'
         '                ", and places the order again." if p.stop_lost < LOST_N else f". It was gone {p.stop_lost} times, so it is not placed again."), "critical" if p.stop_lost >= LOST_N else "error")\n'
         '        elif units <= 0:\n'
         '            self.alert_once(f"bare{p.symbol}{p.sig_ts}", "SNX_NOT_THERE", f"{p.symbol}: Zerodha shows no holding of it any more, so its stop order was taken off: it would have "\n'
         '                            "opened a new position. The app books the trade as closed when its exit comes.", "error")\n',
         '        if units <= 0:                                     # ── EMBER_F_20270101 ── (TD-438) first: WAS after the next question, so a stop order that the user took off with the option was promised again\n'
         '            self._bare(p)\n'
         '        elif st != "gone":\n'
         '            p.stop_lost = p.stop_lost + 1\n'
         '            self._stop_said = True\n'
         '            self._alert("GTT_FAIL", f"{p.symbol}: its stop order is gone at Zerodha ({st}). The app watches the stop itself every 2 seconds, so keep it running" + (\n'
         '                ", and places the order again." if p.stop_lost < LOST_N else f". It was gone {p.stop_lost} times, so it is not placed again."), "critical" if p.stop_lost >= LOST_N else "error")\n'),
        ('        self._place(p, units, px, t)\n',
         '        self._place(p, units, px, t)\n'
         '\n'
         '    def _bare(self, p) -> None:\n'
         '        self.alert_once(f"bare{p.symbol}{p.sig_ts}", "SNX_NOT_THERE", f"{p.symbol}: Zerodha shows no units of this trade any more, so it has no stop order there: that would "\n'
         '                        "open a new position. The app books the trade as closed when its exit comes.", "error")\n'),
        ('        held = self._held(p.symbol)\n'
         '        if held is None or held >= n:\n',
         "        held, theirs = self._held(p.symbol), self._theirs(p.symbol)      # ── EMBER_F_20270101 ── (TD-438) another strategy's units of the same option are not this trade's\n"
         '        if held is None or held >= n + theirs:\n'),
        ('        return n if told is None or told >= n else max(held, told, 0)\n',
         '        return n if told is None or told >= n + theirs else max(held - theirs, told - theirs, 0)\n'),
    ],
    'backend/app/engine/snx_v1/test_sphinx_orders_chain.py': [
        ('    check("TC-SPH-0276", "a strategy that does not follow its buy orders is waited for as before: only Sphinx (and Beacon, with the same order code) closes with an entry order that has not ended", KC.FOLLOWS == ("SNX_V1", "BB_V3"))\n',
         '    # ── EMBER_F_20270101 ── (TD-438) Ember has the same order code now\n'
         '    check("TC-SPH-0276", "a strategy that does not follow its buy orders is waited for as before: only Sphinx (and Beacon and Ember, with the same order code) closes with an entry order that has not ended",\n'
         '          KC.FOLLOWS == ("SNX_V1", "BB_V3", "EMC_V1"))\n'),
    ],
    'backend/app/engine/test_still_working_loops.py': [
        ('from app.engine.emc import emc_engine as EMC                         # noqa: E402\n'
         'from app.engine.emc import emc_manager as EMM                        # noqa: E402\n',
         'from app.engine.emc import ember_engine as EME                       # noqa: E402  ── EMBER_F_20270101 ──\n'
         'from app.engine.emc import ember_manager as EMM                      # noqa: E402\n'
         'from app.engine.emc import emc_runtime as EMR                        # noqa: E402\n'),
        ('        eng = w.eng = EMC.EmcEngine.__new__(EMC.EmcEngine)\n',
         '        eng = w.eng = EME.EmberEngine.__new__(EME.EmberEngine)\n'),
        ('def ember(mode="LIVE", held=True):\n'
         '    """Ember\'s real engine, manager and price reader on a day that is set up. Only its once-a-minute entry decisions\n'
         '    are left out: they ask for the price of an option it may buy, as the real ones do, and buy nothing."""\n',
         'def ember(mode="LIVE", held=True, gtt=False):\n'
         '    """── EMBER_F_20270101 ── Ember\'s real engine, manager and price reader on a day that is set up. Only its once-a-minute decisions are left out: they ask\n'
         '    for the prices of the options it may buy, as the real ones do, and buy nothing. gtt = the stop of its trade is an order at Zerodha too."""\n'
         '    from app.engine.snx_v1.sphinx_manager import SphinxPosition\n'),
        ('    broker = NS(get_open_positions_or_none=lambda: [{"tradingsymbol": "EMBER", "quantity": 65}],\n'
         '                place_market_sell=lambda s, q: w.sold.append(w.now().strftime("%H:%M")) or "1",\n'
         '                get_order_fill=lambda oid: {"status": "COMPLETE", "avg_price": 60.0})\n'
         '    gm = w.gm = EMM.EmcManager(broker, cfg_fn=lambda: {"trade_execution_mode": mode}, notifier=NS(), clock=w.time,\n'
         '                               sleep=w.sleep)\n'
         '    eng = w.eng = EMC.EmcEngine(gm, w, clock=w.time, sleep=w.sleep, trading_day_fn=lambda d: True)\n'
         '    eng.day, eng.ds, eng.ready = w.now().date(), EMC.day_start_epoch_of(int(w.t)), True\n'
         '    eng.params = NS(eod_min=15 * 60 + 15)\n'
         '    eng._process_minute = lambda k, now_i: (eng._ltp("CANDIDATE") if gm.pos is None else None, True)[1]\n',
         '    gm = w.gm = EMM.EmberManager(NS(), cfg_fn=lambda: {"trade_execution_mode": mode}, notifier=NS(), clock=w.time, sleep=w.sleep)\n'
         '    gm.stop_at_zerodha = lambda: gtt\n'
         '    gm.close_trade = lambda **k: (w.sold.append(w.now().strftime("%H:%M")), setattr(gm, "pos", None), 60.0)[2]\n'
         '    eng = w.eng = EME.EmberEngine(gm, w, clock=w.time, sleep=w.sleep, trading_day_fn=lambda d: True, history_fn=lambda *a: {})\n'
         '    eng._reset_day(w.now().date())\n'
         '    eng.ds, eng.first_m, eng.ready, eng.fixed, eng._adopted, eng._hist_day = EME.day_start(int(w.t)), 0, True, True, True, eng.day\n'
         '    eng._fill = eng._decide = eng._keep_lines = lambda now_i: None\n'
         '    eng._ask = lambda now_i: eng.feed.quotes(["NFO:CANDIDATE"]) if gm.pos is None else None\n'),
        ('        gm.pos = EMM.EmcPosition(row_id=None, symbol="EMBER", token=1, side="CE", entry_px=60.0, qty=65, lots=1, mode=mode,\n'
         '                                 sl=40.0, tp=120.0, entry_ts=int(w.t), decision_ts=int(w.t), entry_spot=25000.0, mark=60.0)\n',
         '        gm.pos = SphinxPosition(row_id=None, symbol="EMBER", token=1, side="CE", leg="trend", entry_px=60.0, qty=65, lots=1, mode=mode, sl=40.0, tp=None,\n'
         '                                entry_ts=int(w.t), sig_ts=int(w.t), mark=60.0, carried=False)\n'
         '    EMR._MANAGER = gm\n'),
        ('                  "Ember can see prices again (10:52). They were missing since 10:42."] and all(o[2] for o in OUT), OUT)\n',
         '                  "Ember can see prices again (10:52). They were missing since 10:42."] and all(o[2] for o in OUT), OUT)\n'
         'w = ember(gtt=True).no_prices("10:42:00", "10:52:00")\n'
         'w.run(w.eng._loop, "11:30")\n'
         'check("TC-EMF-0300 … and with its stop as an order at Zerodha the alert says that this one still stands",\n'
         '      texts() == ["Ember cannot see prices since 10:42. Its stop-loss orders at the broker still stand; its other exits wait for prices.",\n'
         '                  "Ember can see prices again (10:52). They were missing since 10:42."], OUT)\n'),
        ('silent("TC-BEAT-0168 Ember with a LIVE trade all day, prices away for two minutes: silent, the trade is sold at 15:15", w,\n',
         'silent("TC-BEAT-0168 Ember with a LIVE trade all day, prices away for two minutes: silent, the trade is sold at 15:01", w,\n'),
        ('check("     (one sale, at 15:15)", w.sold == ["15:15"] and w.gm.pos is None, w.sold)\n',
         'check("     (one sale, at 15:01)", w.sold == ["15:01"] and w.gm.pos is None, w.sold)\n'
         'EMR._MANAGER = None\n'),
        ('check("TC-BEAT-0099 Tigris, Tigris 2, Velvet, Outrider, Ember: their stops live in the app, never said",\n'
         '      not any(REAL_STOPS(s) for s in ("TSG_V1", "TSG_V2", "VET_V1", "ORB_V1", "EMC_V1")), "")\n',
         'check("TC-BEAT-0099 Tigris, Tigris 2, Velvet, Outrider: their stops live in the app, never said",\n'
         '      not any(REAL_STOPS(s) for s in ("TSG_V1", "TSG_V2", "VET_V1", "ORB_V1")), "")\n'),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('_k("one_short", "warning", "{N}: range break with less data", "{raw}", std=("{N}: some history is missing", "One part of the strategy has less data than usual. The rest goes on."))   # ── THIN_HISTORY_20261229 ──\n',
         '_k("one_short", "warning", "{N}: range break with less data", "{raw}", std=("{N}: some history is missing", "One part of the strategy has less data than usual. The rest goes on."))   # ── THIN_HISTORY_20261229 ──\n'
         '# ── EMBER_F_20270101 ── Ember: which index it trades today, what it waits for, a day it gives up in the middle\n'
         '_k("other_index", "warning", "{N}: trades NIFTY today", "Sensex\'s weekly contract ends today, but the app cannot read Sensex, so it takes NIFTY instead.",\n'
         '   std=(None, "The app cannot read Sensex today."))\n'
         '_k("no_history", "error", "{N}: no new trades yet", "Option prices of its last days are missing on this computer. It starts by itself when they are there.")\n'
         '_k("lot_size", "warning", "{N}: units per lot do not fit", "{raw}", SET, std=("{N}: lot size corrected", "The app uses the contract\'s own lot size today."))\n'
         '_k("list_wait", "error", "{N}: no new trades yet", "Its options are missing in today\'s contract list. It starts by itself when they are there.")\n'
         '_k("some_wait", "error", "{N}: some of its trades wait", "The option prices of NIFTY have stopped. Pause and Trend wait for them, the others go on.",\n'
         '   std=("{N}: some prices are missing", "One part of the strategy waits for prices. The rest goes on."))\n'
         '_k("day_over", "error", "{N}: no more new trades today", "The prices it needs have stopped. An open trade is still sold by its rules.",\n'
         '   std=(None, "Its prices have stopped. An open trade is still closed by the app."))\n'),
        ('    "no_prices": "NO_QUOTE NO_CHAIN NO_ENTRY_QUOTE",      # Breaker gives up one session: the second one can still trade\n'
         '    "no_prices_day": "TSG_NO_CHAIN DAY_REFUSED NO_WARMUP",\n',
         '    "no_prices": "NO_QUOTE NO_ENTRY_QUOTE",      # Breaker gives up one session: the second one can still trade\n'
         '    "no_prices_day": "TSG_NO_CHAIN NO_WARMUP", "other_index": "EMC_NIFTY_DAY", "no_history": "EMC_NO_HISTORY", "lot_size": "EMC_LOT_SIZE",      # ── EMBER_F_20270101 ──\n'),
        ('    "feed_down": "SPOT_MISSING WARMUP REPLAY_WAIT", "opt_silent": "SNX_NO_PRICES", "one_feed": "TMA_CANDLE_GAP", "paper_gap": "TMA_GAP_UNCHECKED",\n',
         '    "feed_down": "WARMUP REPLAY_WAIT", "opt_silent": "SNX_NO_PRICES", "one_feed": "TMA_CANDLE_GAP", "paper_gap": "TMA_GAP_UNCHECKED",\n'),
        ('    "STILL_WORKING": "working", "STILL_WORKING_OK": "working_ok",\n',
         '    "STILL_WORKING": "working", "STILL_WORKING_OK": "working_ok",\n'
         '    "SPOT_MISSING": "feed_down", "DAY_REFUSED": "no_prices_day", "NO_CHAIN": "no_prices",      # ── EMBER_F_20270101 ──\n'),
        ('    (r"could NOT sell it yet, the engine tries", "stuck"), (r"^Range break is off today", "one_off"),\n',
         '    (r"could NOT sell it yet, the engine tries", "stuck"), (r"^Range break is off today", "one_off"),\n'
         '    (r"^No option prices of NIFTY since .* wait for them", "some_wait"), (r"Ember buys nothing more today", "day_over"),      # ── EMBER_F_20270101 ──\n'
         '    (r"(list of contracts|options listed): \\w+ buys nothing until|waits for the list$", "list_wait"),\n'),
    ],
    'backend/app/event_bus/test_alert_words.py': [
        ('    ("SNX_NOTE_BAD", "the app\'s own note about its last real buy cannot be read (KeyError(\'lot_size\')). Compare Sphinx\'s trade in the app with Orders and Positions in Kite.", "unsure"),\n',
         '    ("SNX_NOTE_BAD", "the app\'s own note about its last real buy cannot be read (KeyError(\'lot_size\')). Compare Sphinx\'s trade in the app with Orders and Positions in Kite.", "unsure"),\n'
         '    # ── EMBER_F_20270101 ── Ember: which index it trades today, what it waits for, a day it gives up in the middle\n'
         '    ("EMC_NIFTY_DAY", "Sensex\'s weekly contract ends today, but the app cannot read Sensex: its options are not in the broker\'s list of contracts. Ember trades NIFTY today instead.", "other_index"),\n'
         '    ("EMC_NO_HISTORY", "No new trades: NIFTY: the option prices of only 12 of its last 30 sessions are stored on this computer, Ember needs 20. It starts by itself when they are there.", "no_history"),\n'
         '    ("EMC_LOT_SIZE", "Settings say 70 units a lot for NIFTY, but a contract has 65: lots of 65 are traded today", "lot_size"),\n'
         '    ("SPOT_MISSING", "No option prices of NIFTY since 11:05: Pause and Trend wait for them. They come back by themselves when the prices do.", "some_wait"),\n'
         '    ("SPOT_MISSING", "no Sensex candle for 10:31 after 45 s — decisions wait for it (the stop and the last sale of an open trade still work)", "feed_down"),\n'
         '    ("DAY_REFUSED", "day refused — no option prices of Sensex since 11:05: Ember buys nothing more today, its open trade is still sold by its rules and at its own price", "day_over"),\n'
         '    ("DAY_REFUSED", "day refused — no BankNifty warm-up by 15:00 — not trading today", "no_prices_day"),\n'
         '    ("DAY_REFUSED", "day refused — NIFTY: its options are not in the broker\'s list of contracts by 15:00 — not trading today", "no_prices_day"),\n'
         '    ("NO_CHAIN", "NIFTY: its options are not in the broker\'s list of contracts: Ember buys nothing until it is there", "list_wait"),\n'
         '    ("NO_CHAIN", "no Sensex weekly options listed: Sphinx buys nothing until it is there", "list_wait"),\n'
         '    ("NO_CHAIN", "no BankNifty monthly options listed — Beacon waits for the list", "list_wait"),\n'
         '    ("NO_CHAIN", "S1 chain snapshot failed — session skipped", "no_prices"),\n'),
        ('    ("TSG_EVENT", f"TSG_V1 ENTERED (LIVE) lots=1: L1 SELL {SYM}", "TSG_V1", ("Tigris TSG V1: trade opened", f"ENTERED (LIVE) lots=1: L1 SELL {SHOWN}"), None),\n',
         '    ("TSG_EVENT", f"TSG_V1 ENTERED (LIVE) lots=1: L1 SELL {SYM}", "TSG_V1", ("Tigris TSG V1: trade opened", f"ENTERED (LIVE) lots=1: L1 SELL {SHOWN}"), None),\n'
         '    ("EMC_NIFTY_DAY", "Sensex\'s weekly contract ends today, but the app cannot read Sensex: its options are not in the broker\'s list of contracts. Ember trades NIFTY today instead.", "EMC_V1",\n'
         '     ("Ember EMC V1: trades NIFTY today", "Sensex\'s weekly contract ends today, but the app cannot read Sensex, so it takes NIFTY instead."), ("Ember: trades NIFTY today", "The app cannot read Sensex today.")),   # ── EMBER_F_20270101 ──\n'
         '    ("EMC_NO_HISTORY", "No new trades: NIFTY: the option prices of only 12 of its last 30 sessions are stored on this computer, Ember needs 20. It starts by itself when they are there.", "EMC_V1",\n'
         '     ("Ember EMC V1: no new trades yet", "Option prices of its last days are missing on this computer. It starts by itself when they are there."), "Ember: no new trades yet"),\n'
         '    ("EMC_LOT_SIZE", "Settings say 70 units a lot for NIFTY, but a contract has 65: lots of 65 are traded today", "EMC_V1",\n'
         '     ("Ember EMC V1: units per lot do not fit", "Settings say 70 units a lot for NIFTY, but a contract has 65: lots of 65 are traded today"),\n'
         '     ("Ember: lot size corrected", "The app uses the contract\'s own lot size today.")),\n'
         '    ("DAY_REFUSED", "day refused — no Sensex prices since 11:05: Ember buys nothing more today", "EMC_V1",\n'
         '     ("Ember EMC V1: no more new trades today", "The prices it needs have stopped. An open trade is still sold by its rules."), ("Ember: no more new trades today", "Its prices have stopped. An open trade is still closed by the app.")),\n'),
        ('      and "no trade today" in str(one(alert("TSG_NO_CHAIN", "x", sid="TSG_V1"), True)).lower())\n',
         '      and "no trade today" in str(one(alert("TSG_NO_CHAIN", "x", sid="TSG_V1"), True)).lower())\n'
         'waits = [one(alert("NO_CHAIN", t, sid=sid), admin) for sid, t in (("EMC_V1", "NIFTY: its options are not in the broker\'s list of contracts: Ember buys nothing until it is there"),\n'
         '                                                                  ("BB_V3", "no BankNifty monthly options listed — Beacon waits for the list")) for admin in (True, False)]\n'
         'check("TC-EMF-0555 the contract list is missing and the strategy waits for it: the alert says that it waits, not that a trade was skipped",\n'
         '      all("no new trades yet" in str(w) and "starts by itself" in str(w) and "skipped" not in str(w) for w in waits), waits)\n'),
    ],
    'backend/app/execution/broker_truth.py': [
        ('    def _view(self, sid: str) -> Optional[Dict[str, int]]:\n'
         '        """Holdings of one strategy; None when its provider failed (unknown)."""\n',
         '    def _view(self, sid: str, booked: bool = False) -> Optional[Dict[str, int]]:\n'
         '        """Holdings of one strategy; None when its provider failed (unknown). booked = without what it has only chosen or asked for."""\n'),
        ('            self._providers[sid] = alive\n',
         '            self._providers[sid] = alive\n'
         '        if booked:                                    # ── EMBER_F_20270101 ── (an order to buy may be refused: its claim stays for CLAIM_TTL_S)\n'
         '            return out\n'),
        ('    def holders(self, symbol: str, me: Optional[str] = None) -> Optional[Dict[str, int]]:\n',
         '    def holders(self, symbol: str, me: Optional[str] = None, booked: bool = False) -> Optional[Dict[str, int]]:\n'),
        ('        None = some provider could not answer (treat the symbol as shared)."""\n',
         '        None = some provider could not answer (treat the symbol as shared).\n'
         '        booked = only what stands in their books (── EMBER_F_20270101 ──)."""\n'),
        ('                    continue                      # a different broker account\n'
         '                v = self._view(sid)\n',
         '                    continue                      # a different broker account\n'
         '                v = self._view(sid, booked)\n'),
        ('            from app.config.account_bindings import BINDABLE_STRATEGIES as _ALL\n'
         '            bad = sorted(set(bad) | set(_ALL))\n',
         '            # ── EMBER_F_20270101 ── (TD-438) those of account 1 only (Sphinx, Beacon, now Ember) can hold LIVE legs too\n'
         '            from app.config.account_bindings import BINDABLE_STRATEGIES as _ALL, ZERODHA_ONLY_STRATEGIES as _ONE\n'
         '            bad = sorted(set(bad) | set(_ALL) | set(_ONE))\n'),
    ],
    'backend/app/execution/kill_switch.py': [
        ('# ── SNX_LIVE_SAFE_20261228 ── Sphinx, and ── BB3_LIVE_20261229 ── (TD-409) Beacon: one manager class, the same questions\n'
         '_SNX_LIKE = {"SNX_V1": "app.engine.snx_v1.sphinx_runtime", "BB_V3": "app.engine.bb_v3.beacon_runtime"}\n',
         '# ── SNX_LIVE_SAFE_20261228 ── Sphinx, and ── BB3_LIVE_20261229 ── (TD-409) Beacon, and ── EMBER_F_20270101 ── (TD-438) Ember: one manager class, the same questions\n'
         '_SNX_LIKE = {"SNX_V1": "app.engine.snx_v1.sphinx_runtime", "BB_V3": "app.engine.bb_v3.beacon_runtime", "EMC_V1": "app.engine.emc.emc_runtime"}\n'),
        ('    "EMC_V1":   _v_pos("app.engine.emc.emc_runtime", "EMC_V1"),\n',
         '    "EMC_V1":   _v_snx("EMC_V1"),   # ── EMBER_F_20270101 ──\n'),
    ],
    'backend/app/execution/no_answer.py': [
        ('# THE RULE NOW, for every strategy but Sphinx (it follows its orders itself: instance_guard.order_tag(follow=True)):\n',
         '# THE RULE NOW, for every strategy but Sphinx, Beacon and Ember (they follow their orders themselves: instance_guard.order_tag(follow=True)):\n'),
        ('#   * three strategies never try an exit twice (ONE_SHOT), nor is an unwind after a failed entry tried again (last_try()).\n',
         '#   * two strategies never try an exit twice (ONE_SHOT), nor is an unwind after a failed entry tried again (last_try()).\n'),
        ('ONE_SHOT = ("SCALP_V1", "EMC_V1", "ORB_V1")     # they write the trade off after one failed exit\n',
         'ONE_SHOT = ("SCALP_V1", "ORB_V1")               # they write the trade off after one failed exit (── EMBER_F_20270101 ── Ember sells until it is sold)\n'),
    ],
    'backend/app/execution/order_notes.py': [
        ('FOLLOWS = ("SNX_V1", "BB_V3")   # ── BB3_LIVE_20261229 ── (TD-409) Beacon: the same order code\n',
         'FOLLOWS = ("SNX_V1", "BB_V3", "EMC_V1")   # ── BB3_LIVE_20261229 ── (TD-409) Beacon, ── EMBER_F_20270101 ── (TD-438) Ember: the same order code\n'),
    ],
    'backend/app/execution/test_kill_switch_adapters.py': [
        ('    ("engine/emc/emc_manager.py", None, [], ["pos"]),\n'
         ']\n'
         '\n',
         '    ("engine/snx_v1/sphinx_manager.py", "SphinxManager", ["kill_all", "kill_adapter", "open_left", "live_left"], ["pos"]),   # ── EMBER_F_20270101 ── Ember\'s manager is this one (and Beacon\'s)\n'
         '    ("engine/snx_v1/sphinx_orders.py", "SphinxOrders", ["kill_pressed", "kill_waits"], []),\n'
         '    ("engine/emc/ember_manager.py", "EmberManager", [], []),\n'
         ']\n'
         '\n'
         '\n'
         "def _holding(pos):   # ── EMBER_F_20270101 ── a manager as KILL sees it: Ember's says itself what a KILL has to wait for (open_left)\n"
         '    return types.SimpleNamespace(pos=pos, open_left=lambda: int(pos is not None))\n'
         '\n'),
        ('    assert KS._verify(sid) == 0\n'
         '    _set_runtime(sid, types.SimpleNamespace(pos=None))\n',
         '    assert KS._verify(sid) == 0\n'
         '    _set_runtime(sid, _holding(None))\n'),
        ('    _set_runtime(sid, types.SimpleNamespace(pos={"leg": 1}))\n',
         '    _set_runtime(sid, _holding({"leg": 1}))\n'),
        ('    """TC-ACCG-0303: after a restart that lost the trade, a KILL must not call it flat and switch to PAPER."""\n'
         '    _set_runtime(sid, types.SimpleNamespace(pos=None))\n',
         '    """TC-ACCG-0303: after a restart that lost the trade, a KILL must not call it flat and switch to PAPER."""\n'
         '    _set_runtime(sid, _holding(None))\n'),
    ],
    'backend/app/execution/test_no_answer.py': [
        ('    for i, sid in enumerate(("SCALP_V1", "EMC_V1", "ORB_V1")):\n',
         '    for n, sid in ((21, "SCALP_V1"), (23, "ORB_V1")):                 # (22 was Ember\'s: ── EMBER_F_20270101 ── it sells until it is sold, with Sphinx\'s order code)\n'),
        ('        check(f"TC-NOANS-{21 + i:04d} {sid} writes a trade off after one failed exit. So its call waits: it gets the order that shows up late, or a new one after a minute; with no list to read it fails "\n',
         '        check(f"TC-NOANS-{n:04d} {sid} writes a trade off after one failed exit. So its call waits: it gets the order that shows up late, or a new one after a minute; with no list to read it fails "\n'),
        ('    by_hand = lambda qty=65: K.add(dict(tradingsymbol=S, transaction_type="SELL", quantity=qty, tag=None))\n'
         '    x = fresh("EMC_V1")\n',
         '    by_hand = lambda qty=65: K.add(dict(tradingsymbol=S, transaction_type="SELL", quantity=qty, tag=None))\n'
         '    x = fresh("ORB_V1")\n'),
        ('    a = (a[0], len(SENT), K.net(), len(said("not open there as it was", "sends no new one")))\n'
         '    x = fresh("EMC_V1")\n',
         '    a = (a[0], len(SENT), K.net(), len(said("not open there as it was", "sends no new one")))\n'
         '    x = fresh("ORB_V1")\n'),
        ('    print("── KILL, a restart")\n'
         '    x = fresh("EMC_V1", no_answer(after=None))\n',
         '    print("── KILL, a restart")\n'
         '    x = fresh("ORB_V1", no_answer(after=None))\n'),
        ('    a = [n.symbol for n in ON.unresolved("EMC_V1")]\n',
         '    a = [n.symbol for n in ON.unresolved("ORB_V1")]\n'),
        ('    check("TC-NOANS-0030 KILL knows of an entry without an answer until it is settled (before, it counted as never sent)", a == [S] and not ON.unresolved("EMC_V1") and ON.today("EMC_V1"), (a, [(n.symbol, n.status, n.oid) for n in ON.today("EMC_V1")]))\n'
         '\n'
         '    x = fresh("EMC_V1", no_answer(after=None))\n'
         '    tried(lambda: ENTRIES["buy"](x))\n',
         '    check("TC-NOANS-0030 KILL knows of an entry without an answer until it is settled (before, it counted as never sent)", a == [S] and not ON.unresolved("ORB_V1") and ON.today("ORB_V1"), (a, [(n.symbol, n.status, n.oid) for n in ON.today("ORB_V1")]))\n'
         '\n'
         '    x = fresh("ORB_V1", no_answer(after=None))\n'
         '    tried(lambda: ENTRIES["buy"](x))\n'),
        ('        out = KC.before("EMC_V1")\n',
         '        out = KC.before("ORB_V1")\n'),
        ('        KC.ended("EMC_V1")\n'
         '        x = fresh("EMC_V1", no_answer(after=None))\n',
         '        KC.ended("ORB_V1")\n'
         '        x = fresh("ORB_V1", no_answer(after=None))\n'),
        ('        out2 = KC.before("EMC_V1")\n'
         '        KC.ended("EMC_V1")\n',
         '        out2 = KC.before("ORB_V1")\n'
         '        KC.ended("ORB_V1")\n'),
    ],
    'backend/app/execution/test_wing_fast_fill.py': [
        ('    others = ["engine/orb/orb_engine.py", "engine/brk/brk_engine.py", "engine/emc/emc_engine.py",\n',
         '    others = ["engine/orb/orb_engine.py", "engine/brk/brk_engine.py", "engine/emc/ember_engine.py", "engine/emc/ember_manager.py",\n'),
    ],
    'backend/app/jobs/bb3_live_eod.py': [
        ('        done = mgr.close_trade(reason="EOD")               # at what it sells for now, else the last price seen\n',
         '        done = mgr.close_trade(reason="EOD")               # at what it sells for now, else the last price seen\n'
         "        if done is None and mgr.pos is not pos:            # ── EMBER_F_20270101 ── the engine's own sale was running, and it is through\n"
         '            return\n'),
    ],
    'backend/app/jobs/emc_live_eod.py': [
        ("# ── EMC_V1 EOD BACKSTOP ── 15:17 sweep UNDER the engine's own 15:15 square-off.\n"
         '# Fence: EMC_V1_LIVE_20261011. The generic 15:25 paper sweep is a second\n'
         '# backstop below this one for PAPER rows (no exemption — EMC is intraday).\n'
         '\n',
         '# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember": the 15:17 backstop UNDER the engine\'s own sale at 15:01 (a trap after 90 minutes at the latest): it sells\n'
         '# whatever is still open. The generic 15:25 sweep leaves Ember alone, as it leaves Sphinx and Beacon: it would write a real option that Zerodha has not sold yet off as sold;\n'
         '# the engine tries on until 15:44 and at 09:16 the next morning.\n'),
        ('        if mgr is None or mgr.pos is None:\n',
         '        pos = getattr(mgr, "pos", None)\n'
         '        if pos is None:\n'),
        ('        n = mgr.eod_squareoff()\n'
         '        mgr._alert("EOD_BACKSTOP", f"backstop closed {n} position(s) — the engine\'s 15:15 exit did not fire; "\n'
         '                   "investigate", "critical")\n',
         '        sym = pos.symbol\n'
         '        own = "" if getattr(pos, "leaving", None) else " — the engine\'s own sale did not run; investigate"      # (it is at it, and has not got through)\n'
         '        done = mgr.close_trade(reason="EOD")               # at what it sells for now, else the last price seen\n'
         "        if done is None and mgr.pos is not pos:            # ── EMBER_F_20270101 ── the engine's own sale was running, and it is through\n"
         '            return\n'
         '        mgr._alert("EOD_BACKSTOP", f"{sym}: the 15:17 check " + ("sold it" if done is not None else "could NOT sell it yet, the engine tries "\n'
         '                   "again; look at Positions in Kite") + own, "critical")\n'),
    ],
    'backend/app/jobs/snx_live_eod.py': [
        ('        done = mgr.close_trade(reason="EOD")               # at what it sells for now, else the last price seen\n',
         '        done = mgr.close_trade(reason="EOD")               # at what it sells for now, else the last price seen\n'
         "        if done is None and mgr.pos is not pos:            # ── EMBER_F_20270101 ── the engine's own sale was running, and it is through\n"
         '            return\n'),
    ],
    'backend/app/license/config_override_applier.py': [
        ('\n'
         '            # load (postmortem-safe: seeds default on genuine first run,\n',
         '\n'
         "            # ── EMBER_F_20270101 ── (TD-438) LIVE in an entry from before Ember's new rules does not start the new ones: name their edition in it\n"
         '            if strategy_id == "EMC_V1" and "edition" not in patch and patch.get(_MODE_KEY) in ("LIVE", "PAPER_LIVE"):\n'
         '                write_audit_log(f"[CFG_OVERRIDE] EMC_V1: {patch.pop(_MODE_KEY)} left out, the entry is from before its new rules (it needs \\"edition\\": \\"F\\")")\n'
         '\n'
         '            # load (postmortem-safe: seeds default on genuine first run,\n'),
    ],
    'backend/app/monitor/support.py': [
        ('            strategies[sid] = _redact(_read_json(f, {"unreadable": True}))\n',
         '            strategies[sid] = _redact(_read_json(f, {"unreadable": True}))\n'
         '            if sid == "EMC_V1" and "unreadable" not in strategies[sid]:   # ── EMBER_F_20270101 ── a file from before the new edition: what the app runs\n'
         '                from app.config.strategy_loader import ember_settings\n'
         '                strategies[sid] = ember_settings(strategies[sid])\n'),
    ],
    'backend/app/monitor/tap.py': [
        ('SAYS_ITS_MODE = ("SNX_V1", "BB_V3")        # ── BB3_LIVE_20261229 ── BB_V3 ── SNX_LIVE_SAFE_20261228 ── (DEF-343) its alerts say themselves whether real money is in them: a real order that is still out is\n',
         'SAYS_ITS_MODE = ("SNX_V1", "BB_V3", "EMC_V1")   # ── EMBER_F_20270101 ── EMC_V1 ── BB3_LIVE_20261229 ── BB_V3 ── SNX_LIVE_SAFE_20261228 ── (DEF-343) its alerts say themselves whether real money is in them: a real order that is still out is\n'),
    ],
    'backend/app/monitor/test_monitor_bell.py': [
        ('IE.record_alert("EMC_STUCK", "a paper strategy that does not say its mode", severity="error", strategy_id="EMC_V1", mode="live")\n',
         'IE.record_alert("BRK_STUCK", "a paper strategy that does not say its mode", severity="error", strategy_id="BRK_V1", mode="live")\n'),
        ('check("it is told; its paper alerts and those of a strategy on PAPER stay home", [x["data"].get("title") for x in rows()] == ["SNX_ORDER_OPEN"], rows())\n',
         'check("it is told; its paper alerts and those of a strategy on PAPER stay home", [x["data"].get("title") for x in rows()] == ["SNX_ORDER_OPEN"], rows())\n'
         '\n'
         'print("── TC-EMF-0626 the same for Ember, whose orders are Sphinx\'s code")       # ── EMBER_F_20270101 ──\n'
         'fresh("b10")\n'
         'IE.record_alert("SNX_ORDER_OPEN", "the buy order is still not settled", severity="critical", strategy_id="EMC_V1", mode="live")\n'
         'IE.record_alert("NO_QUOTE", "no price for the option right now", severity="error", strategy_id="EMC_V1", mode="paper")\n'
         'check("a real order that is still out is told although Ember stands on PAPER meanwhile; its paper alerts stay home",\n'
         '      [(x["data"].get("title"), x["data"].get("strategy_id")) for x in rows()] == [("SNX_ORDER_OPEN", "EMC_V1")], rows())\n'),
    ],
    'backend/app/parity/parity_core.py': [
        ('\n'
         'def _main_db(main_path=None) -> Path:\n',
         '\n'
         "# ── EMBER_F_20270101 ── (TD-438) Ember's new rules read those stores too, one index a day: NIFTY's, or Sensex's on the day Sensex's own weekly\n"
         '# contract ends. A day whose settings are from before them goes through the NIFTY day pack as it always did.\n'
         'def stores_of(sid: str, d: date, cfg_provider=None) -> tuple:\n'
         '    """The indexes whose candles of day d the strategy\'s own runner needs; () = it is replayed from the day pack."""\n'
         '    if sid != "EMC_V1":\n'
         '        return OWN_STORES.get(sid, ())\n'
         '    from app.backtest.emc.backtest_emc_runner import older_rules\n'
         '    try:\n'
         '        cfg = (cfg_provider or config_for)(d, sid)[0]\n'
         '    except Exception:\n'
         '        cfg = None\n'
         '    return () if not cfg or older_rules(cfg) else (ember_index(d, cfg),)\n'
         '\n'
         '\n'
         "# said once on a day with a trade that only one side has. Measured on the stored days, read once with the minute's last prices and once with the\n"
         "# next minute's first.\n"
         'EMBER_DIFFERS = ("about one Ember trade in ten differs, one in six on Sensex days: the app reads the prices two seconds after the minute, "\n'
         '                 "the backtest the minute\'s last ones")\n'
         '\n'
         '\n'
         'EMBER_ON_NIFTY = "the app traded NIFTY, as it does when it cannot read Sensex before 09:15"\n'
         '\n'
         '\n'
         'def ember_index(d: date, cfg: dict) -> str:\n'
         '    """"N" or "S": the index the new Ember trades on day d, by the calendar and its settings."""\n'
         '    from app.backtest.engine.expiry_calendar import expected_expiry_for_day\n'
         '    from app.backtest.util.sensex_expiry import weekly_expiry_for_day\n'
         '    from app.engine.emc import ember_core as EC\n'
         '    from app.utils.market_hours import is_trading_day\n'
         '    left = {}\n'
         '    for ix, e in (("N", expected_expiry_for_day(d)), ("S", weekly_expiry_for_day(d))):\n'
         '        while e and e > d and not is_trading_day(e):       # an expiry on a holiday is the session before\n'
         '            e -= timedelta(days=1)\n'
         '        left[ix] = None if e is None else (e - d).days\n'
         '    return EC.index_of(left["N"], left["S"], cfg)\n'
         '\n'
         '\n'
         'def ember_as_traded(provider, legs):\n'
         '    """The provider of a day\'s settings, put right by what Ember\'s own trades of that day tell and the stored settings do not: that it traded by the\n'
         "    new rules on a day whose settings were stored before the update came, and that it traded NIFTY on Sensex's expiry day (which it does when Sensex\n"
         '    cannot be read before 09:15). `legs`: the store\'s own rows, with the way in."""\n'
         '    from app.backtest.emc.backtest_emc_runner import older_rules\n'
         '    from app.config.strategy_loader import ember_settings\n'
         '    from app.engine.emc.ember_core import PARTS\n'
         '    from app.utils.fo_exchange import fo_exchange\n'
         '    bought: dict = {}\n'
         '    for l in legs or []:\n'
         '        if l.get("entry_ts") and l.get("leg") in PARTS:\n'
         '            bought.setdefault(datetime.fromtimestamp(int(l["entry_ts"]), IST).date(), set()).add("S" if fo_exchange(l.get("symbol")) == "BFO" else "N")\n'
         '\n'
         '    def read(d: date, sid: str, until: Optional[date] = None):\n'
         '        cfg, notes = provider(d, sid, until=until)\n'
         '        if cfg and d in bought:\n'
         '            if older_rules(cfg):\n'
         '                cfg, notes = ember_settings(cfg), notes + [f"the settings stored for {d:%d %b} are from before Ember\'s new rules, but it traded by the new "\n'
         '                                                           "ones that day: it is compared by the new ones"]\n'
         '            if bought[d] == {"N"} and ember_index(d, cfg) == "S":\n'
         '                cfg, notes = {**cfg, "sensex_expiry_on": False}, notes + [f"on {d:%d %b}, Sensex\'s expiry day, {EMBER_ON_NIFTY}: it is compared with "\n'
         '                                                                         "the backtest on NIFTY"]\n'
         '        return cfg, notes\n'
         '    return read\n'
         '\n'
         '\n'
         'def _main_db(main_path=None) -> Path:\n'),
        ('def _holes(d: date, has) -> List[str]:\n'
         '    """Both strategies read a day against the 20 sessions before it: which of those are not here, in words. has(index, "YYYY-MM-DD")."""\n',
         'def _back(sid: str) -> int:\n'
         '    """How many sessions before a day the strategy reads it against."""\n'
         '    from app.engine.emc import ember_core as EC            # ── EMBER_F_20270101 ──\n'),
        ('    back = [x for x in session_calendar(d, d) if x < d.isoformat()][-int(SC.GAUGE_DAYS):]\n'
         '    gone = {ix: [x for x in back if not has(ix, x)] for ix in "SNB"}\n',
         '    return int(EC.BACK if sid == "EMC_V1" else SC.GAUGE_DAYS)\n'
         '\n'
         '\n'
         'def _holes(sid: str, d: date, has, ixs) -> List[str]:\n'
         '    """Which of the sessions the strategy reads a day against are not here, in words. has(index, "YYYY-MM-DD")."""\n'
         '    back = [x for x in session_calendar(d, d) if x < d.isoformat()][-_back(sid):]\n'
         '    gone = {ix: [x for x in back if not has(ix, x)] for ix in ixs}\n'),
        ('def _replay_own(sid: str, d: date, cfg: dict, d_from: date, summary_out: Optional[dict], main_path=None) -> List[dict]:\n'
         '    from app.engine.snx_v1.sphinx_lines import FILE_NAME, LinesStore\n',
         'def _replay_own(sid: str, d: date, cfg: dict, d_from: date, summary_out: Optional[dict], main_path=None, ixs=()) -> List[dict]:\n'),
        ('    kw = dict(db_path=str(main), strategy_id=sid, underlying="", date_from=d_from, date_to=d, config_override=cfg,\n'
         '              held_into=next_session(d))\n',
         '    kw = dict(db_path=str(main), strategy_id=sid, underlying="", date_from=d_from, date_to=d, config_override=cfg)\n'
         '    if sid != "EMC_V1":                                    # ── EMBER_F_20270101 ── (Ember holds nothing overnight)\n'
         '        kw["held_into"] = next_session(d)\n'),
        ('            s["_holes"] = _holes(d, lambda ix, x: ix != "B" or x in here)\n',
         '            s["_holes"] = _holes(sid, d, lambda ix, x: x in here, ixs)\n'),
        ('        from app.backtest.snx.backtest_snx_runner import run_snx_backtest\n',
         '        if sid == "EMC_V1":                                # ── EMBER_F_20270101 ── the same way, with its own runner and its own memory\n'
         '            from app.backtest.emc.ember_runner import run_ember_backtest as run\n'
         '            from app.engine.emc import ember_lines as L\n'
         '        else:\n'
         '            from app.backtest.snx.backtest_snx_runner import run_snx_backtest as run\n'
         '            from app.engine.snx_v1 import sphinx_lines as L\n'),
        ('            lp = Path(tmp) / FILE_NAME\n'
         '            _lines_copy(main.parent / FILE_NAME, lp)\n'
         '            res = run_snx_backtest(**kw, lines_path=str(lp))\n',
         '            lp = Path(tmp) / L.FILE_NAME\n'
         '            _lines_copy(main.parent / L.FILE_NAME, lp)\n'
         '            res = run(**kw, lines_path=str(lp))\n'),
        ('                with LinesStore(str(lp)) as st:\n'
         '                    s["_holes"] = _holes(d, lambda ix, x: st.signature(ix, x) is not None\n'
         '                                         or not candles_missing((ix,), date.fromisoformat(x), main_path))\n',
         '                with L.LinesStore(str(lp)) as st:\n'
         '                    s["_holes"] = _holes(sid, d, lambda ix, x: st.signature(ix, x) is not None\n'
         '                                         or not candles_missing((ix,), date.fromisoformat(x), main_path), ixs)\n'),
        ('    fp = leg_fp(legs)                                      # ── PARITY_RECHECK_20261202 ── what was compared\n',
         '    fp = leg_fp(legs)                                      # ── PARITY_RECHECK_20261202 ── what was compared\n'
         '    if sid == "EMC_V1":                                    # ── EMBER_F_20270101 ──\n'
         '        if legs_raw is None:\n'
         '            from app.api import fleet_today_routes as F\n'
         '        cfg_provider = ember_as_traded(cfg_provider or config_for, [l for l in (F._legs_for(sid, []) if legs_raw is None else legs_raw)\n'
         '                                                                    if (l.get("book") or "PAPER") == book])\n'),
        ('    if sid in OWN_STORES:                                  # ── VPS_PARITY_20261229 ──\n'
         '        gone = candles_missing(OWN_STORES[sid], d, main_path)\n',
         '    stores = stores_of(sid, d, cfg_provider)               # ── EMBER_F_20270101 ──\n'
         '    if stores:                                             # ── VPS_PARITY_20261229 ──\n'
         '        gone = candles_missing(stores, d, main_path)\n'),
        ('        if d_from == d:                                    # an option the backtest bought last evening is sold today\n',
         '        if d_from == d and sid in OWN_STORES:              # an option the backtest bought last evening is sold today\n'),
        ('                gone = candles_missing(OWN_STORES[sid], date.fromisoformat(x), main_path)\n',
         '                gone = candles_missing(stores_of(sid, date.fromisoformat(x), cfg_provider), date.fromisoformat(x), main_path)\n'),
        ("    own = sid in OWN_STORES                                # ── VPS_PARITY_20261229 ── no day pack: the runner's own stores\n",
         "    own = bool(stores)                                     # ── VPS_PARITY_20261229 ── no day pack: the runner's own stores\n"),
        ('            return (_replay_own(sid, d, c, d_from, s, main_path) if own\n',
         '            return (_replay_own(sid, d, c, d_from, s, main_path, stores) if own\n'),
        ('    total = summarise(rows)\n',
         '    total = summarise(rows)\n'
         '    if sid == "EMC_V1" and stores and (total["missed"] or total["extra"] or total["diff_strike"]) and not any(l["carried_in"] or l["open"] for l in legs):\n'
         '        notes.append(EMBER_DIFFERS)                        # ── EMBER_F_20270101 ── (one held overnight differs for another reason)\n'),
        ('            return _not_yet(sid, d, book, "; ".join(summ["_holes"]) + f", and {SUPPORTED[sid]} reads each day against the 20 before it",\n',
         '            return _not_yet(sid, d, book, "; ".join(summ["_holes"]) + f", and {SUPPORTED[sid]} reads each day against the {_back(sid)} before it",\n'),
        ('                if waits and candles_missing(OWN_STORES.get(sid, ()), date.fromisoformat(day)):\n',
         '                if waits and candles_missing(stores_of(sid, date.fromisoformat(day)), date.fromisoformat(day)):\n'),
    ],
    'backend/app/parity/test_parity.py': [
        ('from app.backtest import queue_worker as QW                 # noqa: E402\n',
         'from app.backtest import queue_worker as QW                 # noqa: E402\n'
         'from app.config.fixture_emc_e import EDITION_E              # noqa: E402\n'),
        ('EMC_SEAL = dict(load_strategy_config("EMC_V1"), arm_skip_to="10:00", arm_hyst_pct=0.0, rearm_after_tp=False,\n',
         '# ── EMBER_F_20270101 ── …written out (EDITION_E) since the new rules: a day of the old ones is replayed as it always was\n'
         'EMC_SEAL = dict(EDITION_E, arm_skip_to="10:00", arm_hyst_pct=0.0, rearm_after_tp=False,\n'),
    ],
    'backend/app/parity/vps_parity.py': [
        ('        if sid not in PC.OWN_STORES and _nifty_missing(d, main_path):\n',
         '        if not PC.stores_of(sid, d, cp.settings) and _nifty_missing(d, main_path):      # ── EMBER_F_20270101 ── stores_of\n'),
        ('            lines.append(f"{_names([r])}: " + "; ".join(said[:most]) + (f"; and {left} more" if left > 0 else "") + ".")\n',
         '            lines.append(f"{_names([r])}: " + "; ".join(said[:most]) + (f"; and {left} more" if left > 0 else "") + ".")\n'
         '            for n in r.get("notes") or ():                 # ── EMBER_F_20270101 ──\n'
         '                if n == PC.EMBER_DIFFERS or PC.EMBER_ON_NIFTY in n:\n'
         '                    lines[-1] += " " + n[0].upper() + n[1:] + "."\n'),
    ],
    'backend/app/recon/stop_audit.py': [
        ('# ── SNX_BROKER_STOP_20261229 ── (TD-418) Sphinx and Beacon (BOUGHT_AT_BROKER) buy an option and put its stop there: an order that sells. Asked for from\n',
         '# ── SNX_BROKER_STOP_20261229 ── (TD-418) Sphinx, Beacon and Ember (BOUGHT_AT_BROKER) buy an option and put its stop there: an order that sells. Asked for from\n'),
        ('BOUGHT_AT_BROKER = ("SNX_V1", "BB_V3")      # ── SNX_BROKER_STOP_20261229 ──\n',
         'BOUGHT_AT_BROKER = ("SNX_V1", "BB_V3", "EMC_V1")      # ── SNX_BROKER_STOP_20261229 ── ── EMBER_F_20270101 ── Ember, on both exchanges\n'),
    ],
    'backend/app/recon/test_stop_audit.py': [
        ('check("TC-SAUD-0048 who buys and keeps a stop at the broker is known here", SA.BOUGHT_AT_BROKER == ("SNX_V1", "BB_V3"))\n',
         'check("TC-SAUD-0048 who buys and keeps a stop at the broker is known here", SA.BOUGHT_AT_BROKER == ("SNX_V1", "BB_V3", "EMC_V1"))\n'
         'N = "NIFTY26N1726000PE"                                                       # ── EMBER_F_20270101 ── Ember buys in NIFTY (NFO) or in Sensex (BFO)\n'
         'for sym, exch, n in ((N, "NFO", 65), (S, "BFO", 20)):\n'
         '    fresh(EMC_V1="LIVE"); snx(sym, n, sid="EMC_V1"); B.pos = [pos(sym, n, exch)]; B.gtts = [low(sym, n, exch)]; r = at(10, 0), at(10, 4)\n'
         '    ok = r[1]["ok"] and not r[1]["found"] and (r[1]["contracts"], r[1]["covered"]) == (1, 1) and not BELL\n'
         '    B.gtts = []; at(10, 8); at(10, 12)\n'
         '    check(f"TC-EMF-0627 Ember\'s bought option on {exch}: with its selling stop nobody is told, without it once, with the contract and the units",\n'
         '          ok and len(crit()) == 1 and sym in crit()[0] and f"{n} bought" in crit()[0], (r, BELL))\n'),
    ],
    'backend/app/recorder/rec_index.py': [
        ('"""Why: a Sphinx or Beacon backtest over the last days reads Sensex and BankNifty from the Dhan downloads, which are made by\n',
         '"""Why: a Sphinx, Beacon or (since EMBER_F_20270101) Ember backtest over the last days reads Sensex and BankNifty from the Dhan downloads, which are made by\n'),
        ('                "The app has stopped trying. A Sphinx or Beacon backtest reads " + ("this day" if len({d for _, d in told}) == 1 else "these days")\n',
         '                "The app has stopped trying. A Sphinx, Ember or Beacon backtest reads " + ("this day" if len({d for _, d in told}) == 1 else "these days")\n'),
    ],
    'backend/app/recorder/test_rec_index.py': [
        ('      "Sensex: Wed 16 Dec (recorded only in part).\\nThe app has stopped trying. A Sphinx or Beacon backtest reads this day only after a download: Backtest, Backfill.")\n',
         '      "Sensex: Wed 16 Dec (recorded only in part).\\nThe app has stopped trying. A Sphinx, Ember or Beacon backtest reads this day only after a download: Backtest, Backfill.")\n'),
    ],
    'backend/app/recorder/test_seam.py': [
        ('from app.backtest import queue_worker as QW                 # noqa: E402\n',
         'from app.backtest import queue_worker as QW                 # noqa: E402\n'
         "from app.config.fixture_emc_e import EDITION_E              # noqa: E402  ── EMBER_F_20270101 ── the runs here are of Ember's older rules\n"),
        ('cfg = {**load_strategy_config("EMC_V1"), "data_source": "recorded"}\n',
         'cfg = {**EDITION_E, "data_source": "recorded"}\n'),
        ('                         config_override={**load_strategy_config("EMC_V1"), "data_source": "recorded"}))\n',
         '                         config_override={**EDITION_E, "data_source": "recorded"}))\n'),
    ],
    'backend/app/risk/test_account_guard_close.py': [
        ('        mod._MANAGER = NS(pos=None)\n',
         "        mod._MANAGER = NS(pos=None, open_left=lambda: 0)              # ── EMBER_F_20270101 ── (Ember's says itself what a KILL has to wait for)\n"),
    ],
    'backend/app/risk/test_off_quiet.py': [
        ('print("── 1. EMC: OFF + flat → audit only")\n'
         'import app.engine.emc.emc_manager as MG\n',
         "# ── EMBER_F_20270101 ── Ember, Edition F, books its trades with Sphinx's manager: the same rule stands there\n"
         'print("── 1. Ember: OFF + flat → audit only")\n'
         'import app.engine.snx_v1.sphinx_manager as MG\n'
         'from app.engine.emc.ember_manager import EmberManager\n'),
        ('MG.record_alert = lambda code, msg, **k: ALERTS.append((code, k.get("mode"), k.get("severity")))\n',
         'MG.record_alert = lambda code, msg, **k: ALERTS.append((code, k.get("mode"), k.get("severity"), k.get("strategy_id")))\n'),
        ('    m = MG.EmcManager.__new__(MG.EmcManager)\n'
         '    m.pos = pos\n'
         '    m.cfg = lambda: {"trade_execution_mode": mode}\n',
         '    m = EmberManager(cfg_fn=lambda: {"trade_execution_mode": mode})\n'
         '    m.pos = pos\n'),
        ('\n'
         'ALERTS.clear(); mgr("OFF")._alert("SPOT_MISSING", "no spot candle", "error")\n',
         '\n'
         'HELD = types.SimpleNamespace(mode="PAPER")\n'
         'ALERTS.clear(); mgr("OFF")._alert("SPOT_MISSING", "no spot candle", "error")\n'),
        ('ALERTS.clear(); mgr("OFF")._alert("CHAIN_FAIL", "x", "error")\n'
         'check("OFF + flat: chain failure not raised", ALERTS == [])\n'
         'ALERTS.clear(); mgr("OFF", pos=object())._alert("SPOT_MISSING", "x", "error")\n'
         'check("OFF with an open position: still alerts", ALERTS and ALERTS[0][0] == "SPOT_MISSING", ALERTS)\n',
         'ALERTS.clear(); mgr("OFF")._alert("EMC_NO_HISTORY", "x", "error")\n'
         'check("OFF + flat: too little history not raised", ALERTS == [])\n'
         'ALERTS.clear(); mgr("OFF", pos=HELD)._alert("SPOT_MISSING", "x", "error")\n'
         'check("OFF with an open position: still alerts", ALERTS and ALERTS[0][0] == "SPOT_MISSING" and ALERTS[0][3] == "EMC_V1", ALERTS)\n'),
        ('ALERTS.clear(); mgr("OFF")._alert("SELL_FAIL", "x", "critical")\n',
         'ALERTS.clear(); mgr("OFF")._alert("SNX_EXIT_STUCK", "x", "critical")\n'),
        ('print("── 2. EMC: correct mode tag (was always LIVE)")\n',
         'print("── 2. Ember: correct mode tag (was always LIVE)")\n'),
        ('check("PAPER+LIVE tagged live", ALERTS and ALERTS[0][1] == "live", ALERTS)\n'
         'ALERTS.clear(); mgr("OFF", pos=object())._alert("SPOT_MISSING", "x", "error")\n',
         'check("PAPER+LIVE tagged live", ALERTS and ALERTS[0][1] == "live", ALERTS)\n'
         'ALERTS.clear(); mgr("OFF", pos=HELD)._alert("SPOT_MISSING", "x", "error")\n'),
        ('check("OFF with position tagged off", ALERTS and ALERTS[0][1] == "off", ALERTS)\n',
         'check("OFF with position tagged off", ALERTS and ALERTS[0][1] == "off", ALERTS)\n'
         'ALERTS.clear(); mgr("PAPER", pos=types.SimpleNamespace(mode="LIVE"))._alert("SPOT_MISSING", "x", "error")\n'
         'check("PAPER with a real trade still open tagged live", ALERTS and ALERTS[0][1] == "live", ALERTS)\n'),
        ('print("── 3. EMC: one transient spot-fetch failure no longer pages")\n'
         'src = (APP / "engine/emc/emc_engine.py").read_text()\n'
         'check("SPOT_FETCH is audit-only", \'"SPOT_FETCH"\' not in src and "[EMC][SPOT_FETCH]" in src)\n',
         'print("── 3. Ember: one failed read of the index no longer pages")\n'
         'src = (APP / "engine/emc/ember_engine.py").read_text()\n'
         'check("a failed read is audit-only", "[EMC][INDEX]" in src and \'"INDEX"\' not in src)\n'),
    ],
    'backend/app/routes/config_routes.py': [
        ('        # ── UI_MASK END ──\n',
         '        # ── UI_MASK END ──\n'
         '        if req.strategy_id == "EMC_V1":   # ── EMBER_F_20270101 ── what is really written: a page from before the new edition cannot send LIVE\n'
         '            from app.config.strategy_loader import ember_settings\n'
         '            req.config = ember_settings(req.config)\n'),
    ],
    'backend/app/services/still_working.py': [
        ('        if sid in ("SNX_V1", "BB_V3"):                     # ── SNX_BROKER_STOP_20261229 ──\n',
         '        if sid in ("SNX_V1", "BB_V3", "EMC_V1"):           # ── SNX_BROKER_STOP_20261229 ── ── EMBER_F_20270101 ── Ember\n'),
        ('                from app.engine.snx_v1.sphinx_runtime import get_snx_manager as get\n',
         '                from app.engine.snx_v1.sphinx_runtime import get_snx_manager as get\n'
         '            elif sid == "EMC_V1":\n'
         '                from app.engine.emc.emc_runtime import get_emc_manager as get\n'),
    ],
    'backend/app/strategy/strategy_registry.py': [
        ('    # ── EMC_V1_LIVE_20261011 BEGIN ── "Ember" EMA cross, long weekly options.\n'
         '    # Sealed 2026-10-11 (EMC_V1_Strategy_Bible_20261011.pdf). Standalone\n'
         '    # runtime (slots []), engine exits only, REST data (no KiteTicker).\n'
         '    # REMOVAL: delete this entry + the EMC_V1 blocks in strategy_loader,\n'
         '    # api_server, kill_switch, telegram_api, fleet_today_routes,\n'
         '    # account_bindings, lots_whitelist; drop app/engine/emc,\n'
         '    # api/emc_state_routes, jobs/emc_live_eod.\n',
         '    # ── EMBER_F_20270101 ── BEGIN — EMC_V1 "Ember", Edition F (TD-438): weekly options bought on five signals (pause, trend, turn, trap, morning\n'
         "    # put), NIFTY's, and Sensex's on the day Sensex's own weekly contract ends; one position at a time, nothing held overnight. Own runtime\n"
         '    # (engine/emc), REST only (no new KiteTicker). OFF / PAPER / LIVE, ships PAPER. Zerodha only (account_bindings.ZERODHA_ONLY_STRATEGIES).\n'),
        ('        "timeframe": "1m",          # decisions at 1m closes (spot crosses on 5m)\n',
         '        "timeframe": "1m",          # decisions at 1m closes of the index and its option chain (the two averages: 5m closes)\n'),
        ('    # ── EMC_V1_LIVE_20261011 END ──\n',
         '    # ── EMBER_F_20270101 ── END\n'),
    ],
    'backend/app/trust/test_trust_widen.py': [
        ('c.execute("CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, entry_time INT)")\n',
         'c.execute("CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, entry_time INT)")\n'
         "# ── EMBER_F_20270101 ── Outrider is the example now: Ember's orders are measured\n"),
        ('    ("a", "EMC_V1", ts("2026-12-16", "10:00:00")), ("b", "EMC_V1", ts("2026-12-17", "10:00:00")),\n'
         '    ("c", "HA_V1", ts("2026-12-17", "11:00:00")), ("d", "EMC_V1", ts("2026-12-10", "10:00:00")),\n',
         '    ("a", "ORB_V1", ts("2026-12-16", "10:00:00")), ("b", "ORB_V1", ts("2026-12-17", "10:00:00")),\n'
         '    ("c", "HA_V1", ts("2026-12-17", "11:00:00")), ("d", "ORB_V1", ts("2026-12-10", "10:00:00")),\n'),
        ('      u == {"EMC_V1": 2, "HA_V1": 1}, u)\n'
         'check("TC-TRUST-0102", "no start day counts them all", TL.uncovered(kit / "db" / "app.db")["EMC_V1"] == 3)\n',
         '      u == {"ORB_V1": 2, "HA_V1": 1}, u)\n'
         'check("TC-TRUST-0102", "no start day counts them all", TL.uncovered(kit / "db" / "app.db")["ORB_V1"] == 3)\n'),
        ('line = TJ.line_for(dict(base, uncovered={"EMC_V1": 2, "HA_V1": 1}))\n',
         'line = TJ.line_for(dict(base, uncovered={"ORB_V1": 2, "HA_V1": 1}))\n'),
        ('      "Real trades not compared yet: Ember, Harbor" in line, line)\n',
         '      "Real trades not compared yet: Harbor, Outrider" in line, line)\n'),
        ('      r["state"] == "ok" and got["kit-t"]["summary"].get("uncovered") == {"EMC_V1": 2, "HA_V1": 1}, (r, got.get("kit-t")))\n',
         '      r["state"] == "ok" and got["kit-t"]["summary"].get("uncovered") == {"ORB_V1": 2, "HA_V1": 1}, (r, got.get("kit-t")))\n'),
    ],
    'backend/app/trust/trust_core.py': [
        ('#           never the price before it; their candles: trust_prices.py\n',
         '#           never the price before it; their candles: trust_prices.py\n'
         "#   EMC_V1  (── EMBER_F_20270101 ──) as those two; its fixed sales are the trap's after 90 minutes and the last one at 15:01\n"),
        ('PLAN = {"BB3": 2.0, "SNX": 2.0}             # ₹ a unit an order may cost: what the backtest itself charges (Beacon ₹2, Sphinx 0.0025% of Sensex); others BANDS[1]\n',
         'PLAN = {"BB3": 2.0, "SNX": 2.0}             # ₹ a unit an order may cost: what the backtest itself charges (Beacon ₹2, Sphinx 0.0025% of Sensex); others BANDS[1]\n'
         '# ── EMBER_F_20270101 ── (TD-438) Ember: these are its amounts on NIFTY, lot_in and plan_in below have those on Sensex\n'
         'RULE_EXITS["EMC"] = {"READING", "XOVER", "INDEX_SL", "INDEX_TP", "TIME", "EOD"}\n'
         'LOTS["EMC"], PLAN["EMC"] = LOT, 0.25\n'),
        ('    return {"BB_V3": "BB3", "SNX_V1": "SNX"}.get(s)        # ── SLIP_REPORT_20261229 ──\n',
         '    return {"BB_V3": "BB3", "SNX_V1": "SNX", "EMC_V1": "EMC"}.get(s)        # ── SLIP_REPORT_20261229 ── ── EMBER_F_20270101 ──\n'),
        ('    return PLAN.get(family(sid), BANDS[1])\n',
         '    return PLAN.get(family(sid), BANDS[1])\n'
         '\n'
         '\n'
         '# ── EMBER_F_20270101 ── by the contract too: Ember trades NIFTY and Sensex. Sensex contracts of 2027 (the first ends on 7 January) have 25 units a lot\n'
         'def lot_in(sid: str, sym: str) -> int:\n'
         '    return lot_units(sid) if family(sid) != "EMC" or not sym.startswith("SENSEX") else 20 if sym[6:8] < "27" else 25\n'
         '\n'
         '\n'
         'def plan_in(sid: str, sym: str) -> float:\n'
         '    return 2.0 if family(sid) == "EMC" and sym.startswith("SENSEX") else plan_of(sid)\n'),
        ('                n, k = len(rows), len({r["day"] for r in rows})\n',
         '                n, k = len(rows), len({r["day"] for r in rows})\n'
         "                # ── EMBER_F_20270101 ── the allowance of a unit and the units of a lot over these orders (Ember's differ by the index)\n"
         '                units = sum(r["qty"] for r in rows)\n'
         '                plan = sum(r["qty"] * plan_in(sid, r["symbol"]) for r in rows) / units if units else plan_of(sid)\n'
         '                lot = units / sum(r["qty"] / lot_in(sid, r["symbol"]) for r in rows) if units else lot_units(sid)\n'),
        ('                             "read": band_text(point, lo, hi, n, k, GATE[metric], (plan_of(sid) / 2, plan_of(sid)))}\n',
         '                             "plan": _r(plan, 4), "lot": _r(lot, 4),\n'
         '                             "read": band_text(point, lo, hi, n, k, GATE[metric], (plan / 2, plan))}\n'),
        ('            out[k] = max(out.get(k, 0), max(1, lg["qty"] // lot_units(lg["strategy"], lg["entry_dt"].date())))\n',
         '            out[k] = max(out.get(k, 0), max(1, lg["qty"] // lot_units(lg["strategy"], lg["entry_dt"].date())))\n'
         '            if family(lg["strategy"]) == "EMC":            # ── EMBER_F_20270101 ──\n'
         '                out[k] = max(out[k], lg["qty"] // lot_in(lg["strategy"], lg["symbol"]))\n'),
    ],
    'backend/app/trust/trust_job.py': [
        ('            _audit(f"Sphinx\'s days were not handed out: {type(e).__name__}")\n',
         '            _audit(f"Sphinx\'s days were not handed out: {type(e).__name__}")\n'
         "        try:                                               # ── EMBER_F_20270101 ── (TD-438) and Ember's\n"
         '            from app.engine.emc import ember_share\n'
         '            ember_share.evening(now)\n'
         '        except Exception as e:\n'
         '            _audit(f"Ember\'s days were not handed out: {type(e).__name__}")\n'),
    ],
    'backend/app/trust/trust_live.py': [
        ('PRICE_ONLY = ("BB_V3", "SNX_V1")\n',
         'PRICE_ONLY = ("BB_V3", "SNX_V1", "EMC_V1")                 # ── EMBER_F_20270101 ── Ember trades Sensex options too\n'),
        ('    minute, and Sphinx sells at a fixed minute. A late order is measured against these, so that being late counts as a cost."""\n',
         '    minute, and Sphinx and Ember have sales at a fixed minute. A late order is measured against these, so that being late counts as a cost."""\n'),
        ('    x = lg["exit_dt"]\n',
         '    x = lg["exit_dt"]\n'
         '    if (lg["strategy"] == "EMC_V1" and lg["reason"] in ("TIME", "EOD") and x is not None and lg["entry_dt"] is not None      # ── EMBER_F_20270101 ──\n'
         '            and x.date() == lg["entry_dt"].date()):        # (one kept overnight was sold at a minute no rule names)\n'
         '        from app.engine.emc import ember_core as C\n'
         '        t = x.replace(hour=0, minute=0) + timedelta(minutes=C.OPEN_MIN)\n'
         '        t += timedelta(minutes=C.out_by(lg["leg"], int((lg["entry_dt"] - t).total_seconds() // 60), C.FLAT_DEFAULTS))\n'
         '        if t <= x:\n'
         '            lg["exit_rule_dt"] = t\n'),
        ('    other: Dict[str, int] = {}\n',
         '    other: Dict[str, int] = {}\n'
         '    older = 0\n'),
        ('            for r in c.execute(on_book(c, "SELECT * FROM paper_trades WHERE upper(trade_mode)=\'LIVE\' AND strategy_name IN (?,?) "   # ── LIVE_TRADES_TABLE_20261229 ──\n',
         '            for r in c.execute(on_book(c, "SELECT * FROM paper_trades WHERE upper(trade_mode)=\'LIVE\' "   # ── LIVE_TRADES_TABLE_20261229 ──\n'
         '                                          f"AND strategy_name IN ({\',\'.join(\'?\' * len(PRICE_ONLY))}) "\n'),
        ('                if sid not in sids:\n'
         '                    continue\n',
         '                if sid not in sids:\n'
         '                    continue\n'
         '                if sid == "EMC_V1" and not r["trade_class"]:   # ── EMBER_F_20270101 ── every trade of its rules has its way in\n'
         '                    older += 1\n'
         '                    continue\n'),
        ('        legs = [lg for lg in legs if lg not in bad]\n',
         '        legs = [lg for lg in legs if lg not in bad]\n'
         '    if older:                                              # ── EMBER_F_20270101 ──\n'
         '        notes.append(f"{older} LIVE trade(s) of Ember\'s older rules left out: their backtest priced other minutes")\n'),
    ],
    'backend/app/trust/trust_prices.py': [
        ("# ── SLIP_REPORT_20261229 ── (TD-407) the market prices Beacon's and Sphinx's real orders are compared with.\n",
         "# ── SLIP_REPORT_20261229 ── (TD-407) the market prices Beacon's and Sphinx's real orders are compared with (── EMBER_F_20270101 ── and Ember's in Sensex).\n"),
        ('    main, own = LR._index_file(sid), LR.own_file(ix)\n',
         '    main, own = LR._index_file(sid, ix), LR.own_file(ix)\n'),
    ],
    'backend/app/trust/trust_words.py': [
        ('def slippage(sid: str, per_unit: float) -> str:\n'
         '    """── SLIP_WORDS_20261229 ── (TD-420) An order\'s slippage and what was planned for it. Beacon\'s and Sphinx\'s backtests take it off\n'
         '    every price themselves; the backtests of the NIFTY strategies take off nothing, so for them it is our own limit."""\n'
         '    lot = TC.lot_units(sid)\n'
         '    cost, plan = round(per_unit * lot), round(TC.plan_of(sid) * lot)\n',
         'def slippage(sid: str, per_unit: float, S: Optional[dict] = None) -> str:\n'
         '    """── SLIP_WORDS_20261229 ── (TD-420) An order\'s slippage and what was planned for it. Beacon\'s, Sphinx\'s and Ember\'s backtests take it off\n'
         '    every price themselves; the backtests of the NIFTY strategies take off nothing, so for them it is our own limit. S: the measured\n'
         '    orders, with their own allowance and lot (── EMBER_F_20270101 ── Ember trades two indexes)."""\n'
         '    lot = (S or {}).get("lot") or TC.lot_units(sid)\n'
         '    cost, plan = round(per_unit * lot), round(_plan(sid, S) * lot)\n'),
        ('    return f"{_amount(cost)}. {said}, so {_amount(plan - cost)} {\'under\' if cost < plan else \'over\'} it"\n',
         '    return f"{_amount(cost)}. {said}, so {_amount(plan - cost)} {\'under\' if cost < plan else \'over\'} it"\n'
         '\n'
         '\n'
         'def _plan(sid: str, S: Optional[dict]) -> float:\n'
         '    return (S or {}).get("plan") or TC.plan_of(sid)\n'),
        ('            out += [verdict(S, TC.plan_of(sid)), f"Slippage per order: {slippage(sid, S[\'value\'])}"]\n',
         '            out += [verdict(S, _plan(sid, S)), f"Slippage per order: {slippage(sid, S[\'value\'], S)}"]\n'),
        ('            "Slippage per order: how much worse our real price was than the market price at the planned time. The backtests of Beacon and "\n'
         '            "Sphinx already take off an amount for it. The other backtests take off nothing, so there we set a limit.",\n',
         '            "Slippage per order: how much worse our real price was than the market price at the planned time. The backtests of Beacon, "\n'
         '            "Sphinx and Ember already take off an amount for it. The other backtests take off nothing, so there we set a limit.",\n'),
        ('            out.append(f"Slippage per order so far: {slippage(sid, S[\'value\'])}")\n',
         '            out.append(f"Slippage per order so far: {slippage(sid, S[\'value\'], S)}")\n'),
    ],
    'backend/app/utils/test_snx_places.py': [
        ('    AB.load_bindings = lambda: {S: "ANGELONE", "EMC_V1": "ANGELONE"}\n',
         '    AB.load_bindings = lambda: {S: "ANGELONE", "ORB_V1": "ANGELONE"}\n'),
        ('          S not in AB.BINDABLE_STRATEGIES and AB.resolve_broker(S) == EF.get_broker_for_strategy(S) == "ZERODHA" and AB.resolve_broker("EMC_V1") == "ANGELONE", AB.resolve_broker(S))\n',
         '          S not in AB.BINDABLE_STRATEGIES and AB.resolve_broker(S) == EF.get_broker_for_strategy(S) == "ZERODHA" and AB.resolve_broker("ORB_V1") == "ANGELONE", AB.resolve_broker(S))\n'),
    ],
    'desktop/build-scalp.sh': [
        ('    app.backtest.snx.backtest_snx_runner\n',
         '    app.backtest.snx.backtest_snx_runner\n'
         '    app.engine.emc.ember_core\n'
         '    app.engine.emc.ember_lines\n'
         '    app.engine.emc.ember_share\n'
         '    app.engine.emc.ember_live\n'
         '    app.engine.emc.ember_engine\n'
         '    app.engine.emc.ember_manager\n'
         '    app.engine.emc.emc_runtime\n'
         '    app.api.emc_state_routes\n'
         '    app.jobs.emc_live_eod\n'
         '    app.backtest.emc.backtest_emc_runner\n'
         '    app.backtest.emc.ember_runner\n'
         '    app.backtest.emc.ember_sim\n'
         '    app.backtest.emc.ember_data\n'),
        ('    "app.backtest.snx.backtest_snx_runner",\n',
         '    "app.backtest.snx.backtest_snx_runner",\n'
         '    "app.engine.emc.ember_core",\n'
         '    "app.engine.emc.ember_lines",\n'
         '    "app.engine.emc.ember_share",\n'
         '    "app.engine.emc.ember_live",\n'
         '    "app.engine.emc.ember_engine",\n'
         '    "app.engine.emc.ember_manager",\n'
         '    "app.engine.emc.emc_runtime",\n'
         '    "app.api.emc_state_routes",\n'
         '    "app.jobs.emc_live_eod",\n'
         '    "app.backtest.emc.backtest_emc_runner",\n'
         '    "app.backtest.emc.ember_runner",\n'
         '    "app.backtest.emc.ember_sim",\n'
         '    "app.backtest.emc.ember_data",\n'),
    ],
    'docs/VPS_MODE.md': [
        ('- **Telegram**: `/update vps`, `/rollback vps`, `/restart vps` (add `force` to override the guards).\n',
         '- **Telegram**: `/update vps`, `/rollback vps`, `/restart vps` (add `force` to override the guards).\n'
         "- **Going back to a version before Ember's Edition F** (EMBER_F_20270101): set Ember to OFF first, with no Ember trade open. The older\n"
         '  version reads the same settings file and would trade its old rules in the mode that stands there, LIVE included.\n'),
        ('\n'
         '## 11. Migration checklist (per user)\n',
         '\n'
         "### 10g. Ember's option days for machines that lack them (EMBER_F_20270101, TD-438)\n"
         "- The same way as Sphinx's days (10f), through doors of their own: `POST /ember/days` from the sending Mac (17:10 and the retries,\n"
         '  and once more in the morning), `GET /ember/days` and `GET /ember/lines` from every machine that runs Ember. Its licence must\n'
         '  allow EMC_V1. NIFTY and Sensex come in two parts of 30 days each, because 60 days are over the 1 MB Caddy takes.\n'
         '- Kept on the droplet in `DATA_DIR/ember_days/` (`license_server/sphinx_days.py`), per number of the reading rules\n'
         "  (`ember_lines.RULES`), apart from Sphinx's.\n"
         '- Needs the licence server of January 2027. An older one answers 404: a machine then goes on with the days it has, and the\n'
         "  Mac's log says that the server does not know Ember's days yet.\n"
         '- Log line on the Mac: `[EMC][HANDOUT]`.\n'
         '\n'
         '## 11. Migration checklist (per user)\n'),
    ],
    'frontend/scripts/panel_answers.mjs': [
        ('export const EMC = { ok: true, running: true, mode: "LIVE", phase: "IN_POSITION", heartbeat_ts: ts(17, 13, 4, 58), frozen: false, refused: null, spot: { close: 25492.7, ts: ts(17, 13, 0) }, ema: { fast: 25488.4, slow: 25492.6 }, dte: 7, dte_tag: "far", last_cross: { at: "11:20", dir: "DOWN" }, gap_cross: null, expiry_rules: false,\n',
         "// ── EMBER_F_20270101 ── (TD-438) Ember, Edition F: the shape /api/emc_v1/state sends. ember(): waiting for a trade on Friday 13 November at 10:41, two sessions before NIFTY's contract ends\n"
         'export const EMBER_CFG = { edition: "F", sensex_expiry_on: true, pause_on: true, trend_on: true, turn_on: true, trap_on: true, morning_on: true, lots: 10, lot_size_n: 0, lot_size_s: 0, dte_lot_mult: {}, quiet_in: 2, quiet_out: 0.6, loud_in: 0.3,\n'
         '  stop_pct: 30, target_pct: 100, index_stop: 0.3, cap_pct: 0.9, risk_per_lot: 3000, itm_steps: 10, otm_steps: 10, min_units_n: 650, min_units_s: 200, put_left: 2, last_signal: "13:00", out: "15:01", max_losing: 2 };\n'
         'export const EMBER_WAYS = [["pause", "Pause"], ["trend", "Trend"], ["turn", "Turn"], ["trap", "Trap"], ["morning", "Morning put"]].map(([key, name]) => ({ key, name, on: true, today: true, taken: { CE: 0, PE: 0 }, full: false }));\n'
         'export const emberDay = { entries: 0, losing: 0, max_losing: 2, exits: {}, diag: {}, refused: null };\n'
         'export const ember = (o = {}) => ({ ok: true, running: true, strategy: "EMC_V1", edition: "F", mode: "PAPER", phase: "WAITING", ready: true, heartbeat_ts: ts(13, 10, 41, 58), refused: null, unsettled: null, expiry: "2026-11-17",\n'
         '  index: { key: "N", name: "NIFTY", why: null, expiry: "2026-11-17", left: 2 }, size: { lots: 10, lot: 65, tag: "base" }, spot: { close: 25492.7, ts: ts(13, 10, 41) }, usual: 210.4,\n'
         '  readings: { at: "10:41", quiet: 1.24, loud: 0.35, puts: 0.55, need: { quiet_in: 2, quiet_out: 0.6, loud_in: 0.3 }, history: { N: 30, S: 28 }, minutes: 87, missed: 0, note: null },\n'
         '  switches: { pause: true, trend: true, turn: true, trap: true, morning: true, sensex: true }, ways: clone(EMBER_WAYS), signals: [], seen: [], picks: [], position: null, cfg: clone(EMBER_CFG), day: clone(emberDay), trades: [], ...o });\n'
         "/** the same on Thursday 19 November: Sensex's weekly contract ends, and Ember trades Sensex with three of its ways in */\n"
         'export const emberSensex = (o = {}) => ember({ heartbeat_ts: ts(19, 9, 20, 58), expiry: "2026-11-19", index: { key: "S", name: "Sensex", why: "Sensex\'s weekly contract ends today", expiry: "2026-11-19", left: 0 }, size: { lots: 10, lot: 20, tag: "base" }, spot: { close: 83010.4, ts: ts(19, 9, 20) }, usual: 702.5,\n'
         '  ways: EMBER_WAYS.map((w) => ({ ...clone(w), today: w.key !== "turn" && w.key !== "trap" })), readings: { ...ember().readings, at: "09:20", quiet: -0.42, loud: -0.11, puts: 0.48, minutes: 6 }, ...o });\n'
         "/** ... and in a trade, LIVE, on NIFTY's expiry day (the day of all the answers here): a Trend put bought at 11:20, a Trap stopped out before */\n"
         'export const EMC = ember({ mode: "LIVE", phase: "IN_POSITION", heartbeat_ts: ts(17, 13, 4, 58), index: { key: "N", name: "NIFTY", why: null, expiry: "2026-11-17", left: 0 }, size: { lots: 2, lot: 65, tag: "base" }, spot: { close: 25492.7, ts: ts(17, 13, 5) },\n'
         '  readings: { ...ember().readings, at: "13:04", quiet: -0.71, loud: -0.52, puts: 0.41, minutes: 230, missed: 2 }, cfg: { ...EMBER_CFG, lots: 2 },\n'
         '  ways: EMBER_WAYS.map((w) => ({ ...clone(w), taken: { CE: 0, PE: w.key === "trend" || w.key === "trap" ? 1 : 0 } })),\n'
         '  signals: [{ leg: "trap", side: "PE", at: "09:59", exit: "10:29", watched: false, taken: true }, { leg: "trend", side: "PE", at: "11:19", exit: null, watched: false, taken: true }, { leg: "turn", side: "CE", at: "12:02", exit: null, watched: false, taken: false }],\n'
         '  seen: [{ at: "11:19", text: "Trend, a put: signal" }, { at: "12:02", text: "Turn, a call: left out, a trade is open" }], picks: [{ at: "11:19", leg: "trend", strike: 25500, asked: 1 }],\n'
         '  position: { symbol: "NIFTY26N1725500PE", side: "PE", qty: 130, lots: 2, mode: "LIVE", entry: 118, entry_ts: ts(17, 11, 20, 3), mark: 133, sl: 82.6, tp: null, row_id: "r-emc-2", leg: "trend", carried: false, index: "N", signal: "11:19", index_in: 25531.6, index_now: 25492.7, index_stop: 25594.7, index_target: null, out_by: "15:01", guarded: true },\n'
         '  day: { ...emberDay, entries: 2, losing: 1, exits: { SL: 1 } }, trades: [row("r-emc-1", "NIFTY26N1725600PE", 130, 100, 90, "SL", ts(17, 10, 0), ts(17, 10, 30), { trade_class: "trap", net_pnl: -1396, pnl_value: -1300 })] });\n'
         '/** an app of before Edition F, on another computer: the averages and the premium band of the old rules */\n'
         'export const EMC_OLD = { ok: true, running: true, mode: "LIVE", phase: "IN_POSITION", heartbeat_ts: ts(17, 13, 4, 58), frozen: false, refused: null, spot: { close: 25492.7, ts: ts(17, 13, 0) }, ema: { fast: 25488.4, slow: 25492.6 }, dte: 7, dte_tag: "far", last_cross: { at: "11:20", dir: "DOWN" }, gap_cross: null, expiry_rules: false,\n'),
        ('export const LTP = { NIFTY50: 25492.7, NIFTY26N2425450CE: 78.35, NIFTY26N2424800PE: 91.2, NIFTY26N2426300CE: 6.05, NIFTY26N2423900PE: 17.25, NIFTY26N2425050CE: 142.1, NIFTY26N2426100CE: 11.3, NIFTY26N2424700PE: 52.4, NIFTY26N2425400CE: 168.4, NIFTY26N2425500PE: 133, NIFTY26N2425350CE: 201 };\n',
         'export const LTP = { NIFTY50: 25492.7, NIFTY26N2425450CE: 78.35, NIFTY26N2424800PE: 91.2, NIFTY26N2426300CE: 6.05, NIFTY26N2423900PE: 17.25, NIFTY26N2425050CE: 142.1, NIFTY26N2426100CE: 11.3, NIFTY26N2424700PE: 52.4, NIFTY26N2425400CE: 168.4, NIFTY26N2425500PE: 133, NIFTY26N1725500PE: 133, NIFTY26N2425350CE: 201 };\n'),
    ],
    'frontend/scripts/test_group_trades.mjs': [
        ('// frontend/scripts/test_group_trades.mjs — ── UI_SAY_IT_20261225 ── (TD-356) TC-UITRD-0001…0014: legs → whole trades.\n',
         '// frontend/scripts/test_group_trades.mjs — ── UI_SAY_IT_20261225 ── (TD-356) TC-UITRD-0001…0014, TC-EMF-0497…0499: legs → whole trades.\n'),
        ('  eq("TC-SPHUI-0043", "charges the Trades page works out: a Sensex option pays BSE\'s 0.0325% on its premium, NIFTY and BankNifty as before", [f(row("SENSEX26DEC85000CE"), 1), f(row("NIFTY26DEC25000CE"), 1), f(row("BANKNIFTY26DEC57000CE"), 1)], [by(0.000325), by(0.0003553), by(0.0003553)]); }\n',
         '  eq("TC-SPHUI-0043", "charges the Trades page works out: a Sensex option pays BSE\'s 0.0325% on its premium, NIFTY and BankNifty as before", [f(row("SENSEX26DEC85000CE"), 1), f(row("NIFTY26DEC25000CE"), 1), f(row("BANKNIFTY26DEC57000CE"), 1)], [by(0.000325), by(0.0003553), by(0.0003553)]); }\n'
         "// ── EMBER_F_20270101 ── Ember (TD-438): NIFTY options, and Sensex options on the day Sensex's own contract ends\n"
         '{ const E = (id, sym, qty, o = {}) => ({ trade_id: id, strategy_id: "EMC_V1", symbol: sym, trade_direction: "LONG", qty, entry_price: 100, exit_price: 90, sl_price: 70, tp_price: 0, pnl_value: -10 * qty, total_charges: 60, entry_time: T(22, 10, 15), exit_time: T(22, 11, 0), state: "CLOSED", exit_reason: "SL", group_id: "EMC", trade_class: "trend", ...o });\n'
         '  const t = G.groupTrades([E("a", "NIFTY26D2926000CE", 650), E("b", "NIFTY26D2925900PE", 650, { exit_reason: "TIME", trade_class: "trap", entry_time: T(22, 11, 5), exit_time: T(22, 12, 36) }), E("c", "SENSEX26D2485000CE", 200, { exit_reason: "XOVER", entry_time: T(24, 10, 0), exit_time: T(24, 10, 40) }), E("d", "SENSEX2710785000PE", 250, { exit_reason: "READING", trade_class: "pause", entry_time: T(24, 11, 0), exit_time: T(24, 12, 0) })], { book: "LIVE" });\n'
         '  eq("TC-EMF-0497", "Ember: every row is a trade of its own although they share one group; NIFTY lots of 65, Sensex lots of 20, and of 25 from the contract of 7 Jan 2027",\n'
         '    t.map((x) => [x.kind, x.lots, x.qty, x.net, G.endedWords(x.reason, true)]).sort((a, b) => a[2] - b[2] || (a[0] < b[0] ? -1 : 1)),\n'
         '    [["Bought call", 10, 200, -2060, "Signal changed"], ["Bought put", 10, 250, -2560, "Signal gone"], ["Bought call", 10, 650, -6560, "Stop hit"], ["Bought put", 10, 650, -6560, "Time limit"]]); }\n'
         'eq("TC-EMF-0498", "how Ember\'s trades end, for an admin; everybody else reads Closed", ["SL", "TP", "READING", "XOVER", "INDEX_SL", "INDEX_TP", "TIME", "EOD"].map((r) => [G.endedWords(r, true), G.endedWords(r, false)]),\n'
         '  [["Stop hit", "Closed"], ["Target reached", "Closed"], ["Signal gone", "Closed"], ["Signal changed", "Closed"], ["Index went against it", "Closed"], ["Index went far enough", "Closed"], ["Time limit", "Closed"], ["End of day", "Closed"]]);\n'
         '{ const page = readFileSync(join(SRC, "pages/PaperTrades.jsx"), "utf8"), f = new Function(`${/const ZCHARGES = \\{[\\s\\S]*?\\n\\};/.exec(page)[0]}\\n${/function calcCharges[\\s\\S]*?\\n\\}/.exec(page)[0]}\\n${/^const chargesOf = .*$/m.exec(page)[0]}\\nreturn chargesOf;`)();\n'
         '  const row = (strategy_name, symbol) => f({ strategy_name, symbol, qty: 650, entry_price: 100, exit_price: 110 }, 1);\n'
         '  eq("TC-EMF-0499", "charges follow the contract, not the strategy: Ember\'s Sensex trade pays what Sphinx\'s pays, its NIFTY trade what Velvet\'s pays", [row("EMC_V1", "SENSEX2710785000PE") === row("SNX_V1", "SENSEX2710785000PE"), row("EMC_V1", "NIFTY26D2926000CE") === row("VET_V1", "NIFTY26D2926000CE"), row("EMC_V1", "SENSEX2710785000PE") < row("EMC_V1", "NIFTY26D2926000CE")], [true, true, true]); }\n'),
    ],
    'frontend/scripts/test_live_confirm.mjs': [
        ('// frontend/scripts/test_live_confirm.mjs — ── LIVE_CONFIRM_20261224 ── (TD-340) TC-LCONF-0001…0016, 0043\n',
         '// frontend/scripts/test_live_confirm.mjs — ── LIVE_CONFIRM_20261224 ── (TD-340) TC-LCONF-0001…0016, 0043, TC-EMF-0427, 0490…0495\n'),
        ('\n'
         'console.log(`\\n${pass} passed, ${fail} failed`);\n',
         '\n'
         "// ── EMBER_F_20270101 ── (TD-438) Ember buys NIFTY options, and Sensex options on the day Sensex's own contract ends: two lot sizes, 0 = the contract's own\n"
         'const emc = (mode, lots, extra = {}) => ({ edition: "F", trade_execution_mode: mode, lots, lot_size_n: 0, lot_size_s: 0, dte_lot_mult: {}, sensex_expiry_on: true, ...extra });\n'
         'const E = (a, b) => C("EMC_V1", a, b);\n'
         'tc("TC-EMF-0490", "Ember, LIVE on: the question shows both sizes it can trade, NIFTY\'s lots of 65 and Sensex\'s of 25", () => {\n'
         '  const c = E(emc("PAPER", 10), emc("LIVE", 10));\n'
         '  eq([text(c), c.turnsLive, c.type], [["Lots: 10 lots (650 quantity)", "Sensex on its expiry day: 10 lots (250 quantity)"], true, null], "10 lots");\n'
         '  eq(text(E(emc("PAPER", 10), emc("LIVE", 10, { sensex_expiry_on: false }))), ["Lots: 10 lots (650 quantity)"], "Sensex switched off");\n'
         '  eq(text(E(null, emc("LIVE", 2))), ["Lots: 2 lots (130 quantity)", "Sensex on its expiry day: 2 lots (50 quantity)"], "settings that could not be read");\n'
         '});\n'
         'tc("TC-EMF-0491", "Ember, LIVE: more lots ask with both sizes, fewer lots and the switches never do, not even Sensex\'s", () => {\n'
         '  eq(text(E(emc("LIVE", 1), emc("LIVE", 2))), ["Lots: 1 → 2 lots (65 → 130 quantity)", "Sensex on its expiry day: 1 → 2 lots (25 → 50 quantity)"], "1 → 2");\n'
         '  eq(E(emc("LIVE", 10), emc("LIVE", 5)), null, "fewer lots");\n'
         '  eq(E(emc("LIVE", 10, { sensex_expiry_on: false }), emc("LIVE", 10)), null, "Sensex switched on: the same lots, another index");\n'
         '  eq(E(emc("LIVE", 10, { trap_on: false }), emc("LIVE", 10, { trap_on: true })), null, "a way in switched on");\n'
         '  eq(E(emc("LIVE", 1), emc("LIVE", 10)).type, 10, "a ten-fold jump is typed");\n'
         '});\n'
         'tc("TC-EMF-0492", "Ember, LIVE: a bigger lot size of either index asks like more lots; a smaller one, and 0 for the size it has anyway, do not", () => {\n'
         '  eq(text(E(emc("LIVE", 2), emc("LIVE", 2, { lot_size_n: 75 }))), ["Lots: 2 lots (130 → 150 quantity)"], "NIFTY");\n'
         '  const s = E(emc("LIVE", 2), emc("LIVE", 2, { lot_size_s: 250 }));\n'
         '  eq([text(s), s.type], [["Sensex on its expiry day: 2 lots (50 → 500 quantity)"], 2], "250 typed for 25");\n'
         '  for (const [a, b] of [[{}, { lot_size_n: 65, lot_size_s: 25 }], [{ lot_size_n: 65, lot_size_s: 25 }, {}], [{}, { lot_size_s: 20 }], [{ lot_size_n: 75 }, {}], [{}, { lot_size_s: 250, sensex_expiry_on: false }]])\n'
         '    eq(E(emc("LIVE", 2, a), emc("LIVE", 2, b)), null, J([a, b]));\n'
         '});\n'
         'tc("TC-EMF-0493", "Ember: the lots of an expiry day count for Sensex\'s own day too, whichever way the days table is changed", () => {\n'
         '  eq(text(E(emc("LIVE", 5), emc("LIVE", 5, { dte_lot_mult: { 0: 2 } }))), ["Expiry day: 5 → 10 lots (325 → 650 quantity)", "Sensex on its expiry day: 5 → 10 lots (125 → 250 quantity)"], "twice the lots");\n'
         '  eq(text(E(emc("LIVE", 5, { dte_lot_mult: { 0: 0 } }), emc("LIVE", 5))), ["Expiry day: 0 → 5 lots (0 → 325 quantity)", "Sensex on its expiry day: 0 → 5 lots (0 → 125 quantity)"], "a day left out is traded again");\n'
         '  eq(text(E(emc("PAPER", 5, { dte_lot_mult: { 0: 0 } }), emc("LIVE", 5, { dte_lot_mult: { 0: 0 } }))), ["Lots: 5 lots (325 quantity)"], "LIVE on with expiry days left out");\n'
         '  eq(E(emc("LIVE", 5), emc("LIVE", 5, { dte_lot_mult: { 0: 0, 3: 0 } })), null, "days left out from now on");\n'
         '});\n'
         'tc("TC-EMF-0427", "Ember, LIVE: Sensex\'s expiry day switched on where expiry days trade more lots: that day traded NIFTY\'s normal lots until now, so the question comes", () => {\n'
         '  const more = { dte_lot_mult: { 0: 3 } }, c = E(emc("LIVE", 4, { ...more, sensex_expiry_on: false }), emc("LIVE", 4, more));\n'
         '  eq([text(c), c.turnsLive, c.type], [["Sensex on its expiry day: 4 → 12 lots (100 → 300 quantity)"], false, 12], "4 lots, times 3");\n'
         '  eq(E(emc("LIVE", 4, { dte_lot_mult: { 0: 0 }, sensex_expiry_on: false }), emc("LIVE", 4, { dte_lot_mult: { 0: 0 } })), null, "a day of no lots");\n'
         '  eq(E(emc("LIVE", 4, more), emc("LIVE", 4, { ...more, sensex_expiry_on: false })), null, "switched off");\n'
         '});\n'
         'tc("TC-EMF-0494", "Ember: an answer without the new settings (an older app, a standard user\'s page) asks as before, and says nothing of Sensex", () => {\n'
         '  const old = (mode, lots) => ({ trade_execution_mode: mode, lots, dte_lot_mult: {} });\n'
         '  eq([text(E(old("PAPER", 10), old("LIVE", 10))), text(E(old("LIVE", 1), old("LIVE", 2)))], [["Lots: 10 lots (650 quantity)"], ["Lots: 1 → 2 lots (65 → 130 quantity)"]]);\n'
         '});\n'
         'tc("TC-EMF-0495", "no other strategy\'s question has a line of Sensex or a size of its own", () => {\n'
         '  for (const id of ["VET_V1", "SNX_V1", "ORB_V1", "BB_V3", "TMA_V2", "IC_V2"]) { const c = C(id, R.withLots(id, "PAPER", 1), R.withLots(id, "LIVE", 2)); ok(c.lines.length === 1 && !text(c).join().includes("Sensex"), `${id}: ${J(text(c))}`); }\n'
         '});\n'
         '\n'
         'console.log(`\\n${pass} passed, ${fail} failed`);\n'),
    ],
    'frontend/scripts/test_panel_close.mjs': [
        ('import ORB from "./strategies/orb/ORBPanel.jsx"; import EMC from "./strategies/emc/EMCPanel.jsx"; import BRK from "./strategies/brk/BRKPanel.jsx";\n',
         'import ORB from "./strategies/orb/ORBPanel.jsx"; import BRK from "./strategies/brk/BRKPanel.jsx";\n'),
        ('const OLD = { IC_V1: IC, IC_V2: IC, IC_V4: IC, TSG_V1: T1, TSG_V2: T2, ORB_V1: ORB, EMC_V1: EMC, BRK_V1: BRK };\n',
         'const OLD = { IC_V1: IC, IC_V2: IC, IC_V4: IC, TSG_V1: T1, TSG_V2: T2, ORB_V1: ORB, BRK_V1: BRK };\n'),
        ('  let emberSent = null;\n'
         '  const NEW = { BB_V3: "bb_v3", SNX_V1: "snx" };   // ── SNX_V1_20261228 ── the two without an old panel, and their address\n',
         '  let orbSent = null;\n'
         '  const NEW = { BB_V3: "bb_v3", SNX_V1: "snx", EMC_V1: "emc_v1" };   // ── SNX_V1_20261228 ── ── EMBER_F_20270101 ── the three without an old panel, and their address\n'),
        ('    if (id in NEW) old = emberSent.map((c) => JSON.parse(JSON.stringify(c).replaceAll("emc_v1", NEW[id])));   // ── ── BB3_PAPER_20261226 ── ── it has no old panel: Ember\'s call, at its own address\n',
         '    if (id in NEW) old = orbSent.map((c) => JSON.parse(JSON.stringify(c).replaceAll("orb_v1", NEW[id])));   // ── BB3_PAPER_20261226 ── it has no old panel: Outrider\'s call, at its own address\n'),
        ('      await until(() => app.sent.length, `${id}: the old call`); await sleep(20); old = app.sent.slice(); if (id === "EMC_V1") emberSent = old;\n',
         '      await until(() => app.sent.length, `${id}: the old call`); await sleep(20); old = app.sent.slice(); if (id === "ORB_V1") orbSent = old;\n'),
        ('  const p = props("EMC_V1"), boot = { ...clone(ALL.EMC_V1), position: null, phase: "BOOTING", trades: [] }, off = { ...boot, phase: "WAITING_CROSS" }, m = (d, o = {}) => M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [], ...o });\n',
         '  const p = props("EMC_V1"), boot = { ...clone(ALL.EMC_V1), position: null, phase: "BOOTING", trades: [] }, off = { ...boot, phase: "WAITING" }, m = (d, o = {}) => M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [], ...o });\n'),
        ('  const none = { ...clone(ALL.EMC_V1), position: null, phase: "WAITING_CROSS", trades: [] }, m = (d, o = {}) => ({ id: "EMC_V1", name: "Ember", admin: true, m: M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [], ...o }) });\n',
         '  const none = { ...clone(ALL.EMC_V1), position: null, phase: "WAITING", trades: [] }, m = (d, o = {}) => ({ id: "EMC_V1", name: "Ember", admin: true, m: M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [], ...o }) });\n'),
        ('  const none = { ...clone(ALL.EMC_V1), position: null, phase: "WAITING_CROSS", trades: [] }, m = (d) => ({ id: "EMC_V1", name: "Ember", admin: true, m: M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [] }) });\n',
         '  const none = { ...clone(ALL.EMC_V1), position: null, phase: "WAITING", trades: [] }, m = (d) => ({ id: "EMC_V1", name: "Ember", admin: true, m: M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [] }) });\n'),
        ('  const p = props("EMC_V1"), flat = M.modelOf("EMC_V1", { ...clone(ALL.EMC_V1), position: null, phase: "WAITING_CROSS", trades: [] }, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [] });\n',
         '  const p = props("EMC_V1"), flat = M.modelOf("EMC_V1", { ...clone(ALL.EMC_V1), position: null, phase: "WAITING", trades: [] }, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [] });\n'),
    ],
    'frontend/scripts/test_panel_models.mjs': [
        ('import { clone, ts, NOW, icLeg, icState, CONDOR, REPAIR, tsgLeg, STRANGLE, tsgState, tsg2, TMA2, VET, row, ORB, EMC, BB3, SNX, SNX_OLD, BRK, S1, S5, HA, LTP, ROWS, ALL, setting, std } from "./panel_answers.mjs";\n',
         'import { clone, ts, NOW, icLeg, icState, CONDOR, REPAIR, tsgLeg, STRANGLE, tsgState, tsg2, TMA2, VET, row, ORB, EMC, EMC_OLD, BB3, SNX, SNX_OLD, BRK, S1, S5, HA, LTP, ROWS, ALL, setting, std } from "./panel_answers.mjs";\n'),
        ('  const m = admin("EMC_V1"), u = user("EMC_V1");\n'
         '  eq("TC-UIPAN-0051", "Ember: target bar, the way to its stop in the row, today\'s figure after charges", [cut(m.pnl), m.lots, m.bars.map((b) => [b.end, b.note]), m.legs[0].stopText, m.legs[0].way, m.facts, say(m)], [1950, 2, [["Target 218.00", "15% of the way to the target"]], "87.00", 0, [["In a trade since", "11:21"], ["If the stop is hit", "−₹4,030", "bad"], ["Closed today, after charges", "−₹1,396", "bad"]], ["quiet: No order at the broker guards this trade. Only the app closes it, so keep the app running."]]);\n'
         '  const w = (o, a = true) => (a ? admin : user)("EMC_V1", { ...clone(EMC), position: null, phase: "WAITING_CROSS", ...o }).waiting, setup = { side: "CE", symbol: "NIFTY26N2425400CE", sel_px: 171, armed_at: "11:20", warming: false };\n'
         '  eq("TC-UIPAN-0052", "Ember waiting", [w({}), w({ phase: "SETUP_PENDING", setup }), w({ phase: "HALTED", day: { ...EMC.day, losses: 2 } }), w({ phase: "SETUP_PENDING", setup }, false), w({ phase: "PRE_OPEN" }, false), user("EMC_V1").bars.map((b) => b.end), u.details], ["Waiting for the averages of NIFTY to cross", "Watching 25,400 CE at 168.40: buys it when its averages are the right way round, until 14:00", "Done for today: 2 losing trades", "Waiting for the next entry", "Waiting for the next entry", ["+12.7%"], []]);\n',
         '  // ── EMBER_F_20270101 ── (TD-438) the answer of an app of before Edition F; the new edition: test_ember_panel.mjs\n'
         '  const m = admin("EMC_V1", EMC_OLD), u = user("EMC_V1", EMC_OLD);\n'
         '  eq("TC-UIPAN-0051", "Ember, older rules: target bar, the way to its stop in the row, today\'s figure after charges", [cut(m.pnl), m.lots, m.bars.map((b) => [b.end, b.note]), m.legs[0].stopText, m.legs[0].way, m.facts, say(m)], [1950, 2, [["Target 218.00", "15% of the way to the target"]], "87.00", 0, [["In a trade since", "11:21"], ["If the stop is hit", "−₹4,030", "bad"], ["Closed today, after charges", "−₹1,396", "bad"]], ["quiet: No order at the broker guards this trade. Only the app closes it, so keep the app running.", "quiet: This is an older version of the app: it trades Ember\'s rules of before Edition F."]]);\n'
         '  const w = (o, a = true) => (a ? admin : user)("EMC_V1", { ...clone(EMC_OLD), position: null, phase: "WAITING_CROSS", ...o }).waiting, setup = { side: "CE", symbol: "NIFTY26N2425400CE", sel_px: 171, armed_at: "11:20", warming: false };\n'
         '  eq("TC-UIPAN-0052", "Ember, older rules, waiting: nothing of what it waits for", [w({}), w({ phase: "SETUP_PENDING", setup }), w({ phase: "HALTED", day: { ...EMC_OLD.day, losses: 2 } }), w({ phase: "SETUP_PENDING", setup }, false), w({ phase: "PRE_OPEN" }, false), u.bars.map((b) => b.end), u.details], ["Waiting for the next entry", "Waiting for the next entry", "Done for today", "Waiting for the next entry", "Waiting for the next entry", ["+12.7%"], []]);\n'),
        ('  const ALONE = "No order at the broker guards this trade.", live = { VET_V1: clone(VET), ORB_V1: clone(ORB), EMC_V1: clone(EMC), HA_V1: clone(HA) }; live.VET_V1.position.mode = "LIVE"; live.ORB_V1.position.mode = "LIVE";\n',
         '  const ALONE = "No order at the broker guards this trade.", live = { VET_V1: clone(VET), ORB_V1: clone(ORB), EMC_V1: clone(EMC), HA_V1: clone(HA) }; live.VET_V1.position.mode = "LIVE"; live.ORB_V1.position.mode = "LIVE"; live.EMC_V1.position.guarded = false;   // ── EMBER_F_20270101 ──\n'),
        ('    [["quiet", "quiet", "quiet", "amber"], ["quiet", "quiet", "quiet", "amber"], "", "", ["amber: Not ready yet. No new trades until its prices are loaded."], ["amber: Not ready yet: 12 of 20 days of prices are loaded. It decides nothing until they are."], []]);\n',
         '    [["quiet", "quiet", "amber", "amber"], ["quiet", "quiet", "amber", "amber"], "", "", ["amber: Not ready yet. No new trades until its prices are loaded."], ["amber: Not ready yet: 12 of 20 days of prices are loaded. It decides nothing until they are."], []]);\n'),
        ('    VET_V1: ["99.7", "14.25", "channel", "14:30", "15:15", "signal", "stop", "arget"], ORB_V1: ["213", "25439", "25,439", "25461", "25388", "12:00", "range", "stop", "arget"], EMC_V1: ["87", "218", "14:00", "average", "cross", "stop", "arget"], BRK_V1: ["150", "243", "180", "S1", "stop", "arget"], SCALP_V1: ["130", "stop", "arget"], SCALP_V3: ["64", "100.00", "70.00", "stop", "arget"], SCALP_V5: ["65.00", "100.00", "stop", "arget"], HA_V1: ["70.00", "100.00", "stop", "arget", "average"] };\n',
         '    VET_V1: ["99.7", "14.25", "channel", "14:30", "15:15", "signal", "stop", "arget"], ORB_V1: ["213", "25439", "25,439", "25461", "25388", "12:00", "range", "stop", "arget"], EMC_V1: ["82.6", "25,594", "25594", "11:19", "15:01", "rend", "rap", "average", "cross", "crowd", "cheap", "ensex", "stop", "arget"], BRK_V1: ["150", "243", "180", "S1", "stop", "arget"], SCALP_V1: ["130", "stop", "arget"], SCALP_V3: ["64", "100.00", "70.00", "stop", "arget"], SCALP_V5: ["65.00", "100.00", "stop", "arget"], HA_V1: ["70.00", "100.00", "stop", "arget", "average"] };\n'),
    ],
    'frontend/scripts/test_panel_view.mjs': [
        ('import { ALL, CONDOR, LTP, NOW, REPAIR, ROWS, TMA2, VET, clone, icState, std, ts, tsg2, STRANGLE, tsgLeg } from "./panel_answers.mjs";\n',
         'import { ALL, CONDOR, LTP, NOW, REPAIR, ROWS, TMA2, VET, clone, ember, emberDay, emberSensex, icState, std, ts, tsg2, STRANGLE, tsgLeg } from "./panel_answers.mjs";\n'),
        ('import VET from "./strategies/vet/VETPanel.jsx"; import ORB from "./strategies/orb/ORBPanel.jsx"; import EMC from "./strategies/emc/EMCPanel.jsx"; import BRK from "./strategies/brk/BRKPanel.jsx"; import KillSwitch from "./components/KillSwitch.jsx";\n',
         'import VET from "./strategies/vet/VETPanel.jsx"; import ORB from "./strategies/orb/ORBPanel.jsx"; import BRK from "./strategies/brk/BRKPanel.jsx"; import KillSwitch from "./components/KillSwitch.jsx";\n'),
        ('const OLD = { IC_V1: IC, IC_V2: IC, IC_V4: IC, TSG_V1: T1, TSG_V2: T2, TMA_V1: TMA, TMA_V2: TMA2, VET_V1: VET, ORB_V1: ORB, EMC_V1: EMC, BRK_V1: BRK, SCALP_V1: S1, SCALP_V3: S3, SCALP_V5: S5, HA_V1: HA };\n',
         'const OLD = { IC_V1: IC, IC_V2: IC, IC_V4: IC, TSG_V1: T1, TSG_V2: T2, TMA_V1: TMA, TMA_V2: TMA2, VET_V1: VET, ORB_V1: ORB, BRK_V1: BRK, SCALP_V1: S1, SCALP_V3: S3, SCALP_V5: S5, HA_V1: HA };\n'),
        ('  IC_V2: [136.3, 124.95], TSG_V1: [35000, 3500, "volatility"], TSG_V2: [35000, 3500, 150, "volatility", "noon"], TMA_V2: [287.1, 38.3, "41230019"], VET_V1: [99.7, 14.25, "15:15", "14:30"], ORB_V1: [213, 25439, 25461.2, 25388.6], EMC_V1: [87, 218, 100, 31], BRK_V1: [150, 243, 180, 176.2],\n',
         '  IC_V2: [136.3, 124.95], TSG_V1: [35000, 3500, "volatility"], TSG_V2: [35000, 3500, 150, "volatility", "noon"], TMA_V2: [287.1, 38.3, "41230019"], VET_V1: [99.7, 14.25, "15:15", "14:30"], ORB_V1: [213, 25439, 25461.2, 25388.6], EMC_V1: [82.6, 25594.7, 25531.6, "11:19", "15:01", "rend", "rap", "crowd", "verages", "NIFTY 2"], BRK_V1: [150, 243, 180, 176.2],\n'),
        ('          ok(all("[data-bar=target], [data-bar=stop], [data-bar=day], [data-testid=panel-trail]").length === 0 && !tid("panel-details"), `${id}, ${what}: a bar to a level, or the details`);\n',
         '          ok(all("[data-bar=target], [data-bar=stop], [data-bar=day], [data-bar=index], [data-testid=panel-trail]").length === 0 && !tid("panel-details"), `${id}, ${what}: a bar to a level, or the details`);\n'),
        ('  for (const [id, d] of [...Object.entries(ALL), ...Object.entries(more)]) for (const admin of [true, false]) for (const phone of [false, true]) await see(draw(id, admin ? clone(d) : std(id, clone(d)), { admin, phone }), async () => { const t = text(); ok(!JARGON.test(t), `${id} ${admin ? "admin" : "user"}: "${t.match(JARGON)?.[0]}" in ${t}`); });\n',
         '  const idle = [ember(), emberSensex(), ember({ day: { ...emberDay, entries: 1, losing: 1 } }), ember({ size: { lots: 0, lot: 65, tag: "skip" }, phase: "REFUSED", refused: "DTE_SKIP: 2 sessions left, x 0" }),   // ── EMBER_F_20270101 ── Ember while it waits: the whole idea of the day in words\n'
         '    ember({ readings: { ...ember().readings, quiet: null, loud: null, note: "no option prices of NIFTY since 10:12" } }), ember({ phase: "REFUSED", refused: "EMC_NO_HISTORY: NIFTY: the option prices of only 3 of its last 14 sessions are stored on this computer, Ember needs 9" })].map((d) => ["EMC_V1", d]);\n'
         '  for (const [id, d] of [...Object.entries(ALL), ...Object.entries(more), ...idle]) for (const admin of [true, false]) for (const phone of [false, true]) await see(draw(id, admin ? clone(d) : std(id, clone(d)), { admin, phone }), async () => { const t = text(); ok(!JARGON.test(t), `${id} ${admin ? "admin" : "user"}: "${t.match(JARGON)?.[0]}" in ${t}`); });\n'),
        ('await tc("TC-UIPAN-0089", "it asks the app for nothing the old panel and its KILL bar did not ask for, and not more often", async () => {\n',
         'await tc("TC-UIPAN-0089", "it asks the app for nothing the old panel and its KILL bar did not ask for, and not more often", async () => {\n'
         "  let orb = null;   // ── EMBER_F_20270101 ── Ember has no old panel any more: Outrider's calls at its own address, and Outrider's pace\n"),
        ('    await page(M, () => M.old(id, LTP), { ...R(id, d), ...cfgOf(id, d) }, async () => { await sleep(60); was = new Set(app.asked); slow = Math.min(...pace()); });\n',
         '    if (id === "EMC_V1") [was, slow] = [new Set([...orb].map((x) => x.replace("orb_v1", "emc_v1"))), PACE.ORB_V1];\n'
         '    else await page(M, () => M.old(id, LTP), { ...R(id, d), ...cfgOf(id, d) }, async () => { await sleep(60); was = new Set(app.asked); slow = Math.min(...pace()); });\n'
         '    if (id === "ORB_V1") orb = was;\n'),
    ],
    'frontend/scripts/test_portfolio_lots.mjs': [
        ('// frontend/scripts/test_portfolio_lots.mjs — ── PF_LOTS_DIAL_20261219 ── (TD-303) TC-PFLOTS-0001…0014\n',
         '// frontend/scripts/test_portfolio_lots.mjs — ── PF_LOTS_DIAL_20261219 ── (TD-303) TC-PFLOTS-0001…0019\n'),
        ('\n'
         'await tc("TC-PFLOTS-0007", "Net by day, week, month, quarter, year, financial year and DTE: every table adds up to the portfolio\'s net; the month "\n',
         '\n'
         'await tc("TC-PFLOTS-0019", "DTE × lots that is no whole number (0:1.5) is rounded to whole lots, at least one, in a real run: the page names the lots of such a day where its figure "\n'
         '  + "is only near, and says nothing where it is exact", async () => {\n'
         '  const parts = (lots, mult, to) => L.partLotsOf(runOf("A", lots, { dte_lot_mult: mult }), to);\n'
         '  ok(JSON.stringify(parts(10, { 0: 1.5 }, 1)) === JSON.stringify([{ dte: "0", mult: 1.5, here: 1.5, real: 2 }]), JSON.stringify(parts(10, { 0: 1.5 }, 1)));\n'
         '  ok(JSON.stringify(parts(10, "0:1.5, 2:0.5, 3:0, 4:2", 1)) === JSON.stringify([{ dte: "0", mult: 1.5, here: 1.5, real: 2 }, { dte: "2", mult: 0.5, here: 0.5, real: 1 }]), "typed as text");\n'
         '  ok(JSON.stringify(parts(1, { 0: 1.5 }, 10)) === JSON.stringify([{ dte: "0", mult: 1.5, here: 20, real: 15 }]), JSON.stringify(parts(1, { 0: 1.5 }, 10)));\n'
         '  for (const [from, mult, to] of [[10, { 0: 1.5 }, 10], [10, { 0: 1.5 }, 20], [2, { 0: 1.5 }, 4], [10, { 0: 2, 3: 0 }, 1], [10, {}, 3], [10, undefined, 3], [10, "", 3], [10, { 0: 1.5 }, 0]])\n'
         '    ok(parts(from, mult, to).length === 0, `${from} → ${to} with ${JSON.stringify(mult)}: ${JSON.stringify(parts(from, mult, to))}`);\n'
         '});\n'
         '\n'
         'await tc("TC-PFLOTS-0007", "Net by day, week, month, quarter, year, financial year and DTE: every table adds up to the portfolio\'s net; the month "\n'),
        ('\n'
         'await tc("TC-PFLOTS-0012", "The lots are remembered for that set of strategies; with every strategy at 0 the page says so and keeps showing the figures as "\n',
         '\n'
         'await tc("TC-PFLOTS-0020", "… and the sentence under the lots says so: which strategy, its DTE × lots, the lots of a real run and the lots counted here", async () => {\n'
         '  localStorage.clear();\n'
         '  RUNS.A.run.config.dte_lot_mult = { 0: 1.5, 3: 0 };\n'
         '  try {\n'
         '    const p = fresh();\n'
         '    await composed(p);\n'
         '    click(q(p, \'[data-testid="pf-sizing-lots"]\'));\n'
         '    await until(() => q(p, \'[data-testid="pf-lots-panel"]\'), "the dial");\n'
         '    ok(!q(p, \'[data-testid="pf-lots-parts"]\'), "nothing to say at the lots of the run");\n'
         '    click(q(p, \'[data-testid="pf-lots-plus-TMA_V2"]\'));\n'
         '    const said = await until(() => q(p, \'[data-testid="pf-lots-parts"]\'), "the sentence");\n'
         '    ok(said.textContent.trim() === "Only near for TMA2: DTE × lots 0:1.5 makes 4 lots in a real run, here 4.5 are counted.", said.textContent);\n'
         '    click(q(p, \'[data-testid="pf-lots-plus-TMA_V2"]\'));\n'
         '    await until(() => !q(p, \'[data-testid="pf-lots-parts"]\'), "4 lots are exact again");\n'
         '    p.unmount();\n'
         '  } finally { delete RUNS.A.run.config.dte_lot_mult; }\n'
         '});\n'
         '\n'
         'await tc("TC-PFLOTS-0012", "The lots are remembered for that set of strategies; with every strategy at 0 the page says so and keeps showing the figures as "\n'),
    ],
    'frontend/scripts/test_standard_view.mjs': [
        ('    ok(["NIFTY weekly", "NIFTY options", "BANKNIFTY options", "SENSEX options"].includes(sub), `${id}: "${sub}"`);   // ── SNX_V1_20261228 ──\n',
         '    ok(["NIFTY weekly", "NIFTY options", "BANKNIFTY options", "SENSEX options", "NIFTY and SENSEX options"].includes(sub), `${id}: "${sub}"`);   // ── SNX_V1_20261228 ── ── EMBER_F_20270101 ──\n'),
        ('  const admin = { VET_V1: "NIFTY 5m trend", ORB_V1: "15m ORB breakout", EMC_V1: "EMA 7/20 spot→option", BRK_V1: "09:25 ₹180 breakout",\n',
         '  const admin = { VET_V1: "NIFTY 5m trend", ORB_V1: "15m ORB breakout", EMC_V1: "NIFTY + Sensex expiry, against the crowd", BRK_V1: "09:25 ₹180 breakout",\n'),
    ],
    'frontend/scripts/test_unsaved_rules.mjs': [
        ('// frontend/scripts/test_unsaved_rules.mjs — ── UI_SAY_IT_20261225 ── (TD-356, finding 5) TC-UISET-0001…0012, TC-SPHUI-0094\n',
         '// frontend/scripts/test_unsaved_rules.mjs — ── UI_SAY_IT_20261225 ── (TD-356, finding 5) TC-UISET-0001…0012, TC-SPHUI-0094, TC-EMF-0484…0488\n'),
        ('\n'
         'console.log(`\\n${pass} passed, ${fail} failed`);\n',
         '\n'
         '// ── EMBER_F_20270101 ── (TD-438) Ember, Edition F\n'
         'const F = { ...FORMS.EMC_V1, edition: "F", lots: 10, lot_size_n: 0, lot_size_s: 0, sensex_expiry_on: true, pause_on: true, trend_on: true, turn_on: true, trap_on: true, morning_on: true };   // as the app of today answers\n'
         'const card = page.slice(page.indexOf(\'case "EMC_V1": return\'), page.indexOf(\'case "BB_V3": return\')), SWITCHES = [["sensex_expiry_on", "Sensex on its expiry day"], ["pause_on", "Pause"], ["trend_on", "Trend"], ["turn_on", "Turn"], ["trap_on", "Trap"], ["morning_on", "Morning put"]];\n'
         'const has = (list, what) => { for (const w of list) if (!card.includes(w)) throw new Error(`${what} lacks "${w}"`); }, lacks = (re) => { const m = re.exec(card); if (m) throw new Error(`still has "${m[0]}"`); };\n'
         'tc("TC-EMF-0484", "Ember\'s card: mode, lots, both lot sizes, DTE × lots, Sensex\'s expiry day and the five ways in, each with a line of its own", () => {\n'
         '  eq([...card.matchAll(/<Field label="([^"]+)" helper="[^"]{20,}"/g)].map((m) => m[1]), ["Mode", "Lots", "NIFTY units per lot", "Sensex units per lot", "DTE × lots (0 = skip)"], "the fields");\n'
         '  eq([...card.matchAll(/\\["(\\w+_on)", "([^"]+)", "[^"]{20,}"\\]/g)].map((m) => [m[1], m[2]]), SWITCHES, "the switches");\n'
         '  has(["On the day Sensex\'s weekly contract ends, Ember trades Sensex instead of NIFTY.", "0 = the contract\'s own lot, 65 units.", "0 = the contract\'s own lot, 25 units.", \'updateEMC("lot_size_n"\', \'updateEMC("lot_size_s"\', \'updateEMC("dte_lot_mult"\', \'["OFF", "PAPER", "LIVE"]\'], "the card");\n'
         '});\n'
         'tc("TC-EMF-0509", "the card says when a change counts, as the engine reads it: mode, lots and DTE × lots at every buy, the rest as it stands at 09:15, for the whole day", () => {\n'
         '  has(["Mode, lots and DTE × lots count from the next trade, the rest from the next trading day.", "The units of a lot and the switches count as they stand at 09:15, for the whole day."], "the card");\n'
         '  const helper = (label) => card.split(`<Field label="${label}" helper="`)[1].split(\'"\')[0], py = readFileSync(join(SRC, "../../backend/app/engine/emc/ember_manager.py"), "utf8");\n'
         '  eq(["Mode", "Lots", "DTE × lots (0 = skip)"].map((l) => helper(l).endsWith(" Counts from the next trade.")), [true, true, true]);\n'
         '  if (!/def lots_now\\(self\\)/.test(py) || /day_lots/.test(py)) throw new Error("the engine does not read the lots at every buy: the card has to say so");\n'
         '});\n'
         'tc("TC-EMF-0485", "nothing of the older rules is left on the card, and no figure of a study", () => {\n'
         '  lacks(/EMA 7|₹150|₹200|31 points|100 points|09:30 to 10:59|14:00|4 losing|15:15|Edition E|0\\.0075|18 points|13:15|3,562|\\.pdf|lakh|drawdown/i);\n'
         '});\n'
         'tc("TC-EMF-0486", "what an older app does not know is not shown and not sent: the new fields stand behind the answer\'s edition, the form\'s own defaults name none of them", () => {\n'
         '  eq(Object.keys(FORMS.EMC_V1), [MODE, "lots", "dte_lot_mult"], "the defaults");\n'
         '  const gated = card.slice(card.indexOf(\'{emcConfig.edition === "F" && (<>\'));\n'
         '  for (const k of ["lot_size_n", "lot_size_s"]) if (card.indexOf(`"${k}"`) < card.indexOf(\'{emcConfig.edition === "F" && (<>\')) throw new Error(`${k} is shown without the edition`);\n'
         '  for (const [k] of SWITCHES) if (!gated.includes(`"${k}"`)) throw new Error(`${k} is shown without the edition`);\n'
         '  if (!/setEmcConfig\\(markSaved\\("EMC_V1", \\{ \\.\\.\\.DEFAULT_EMC_CONFIG, \\.\\.\\.d \\}\\)\\)/.test(page) || !/saveStrategyConfig\\("EMC_V1", emcConfig\\)/.test(page)) throw new Error("the save no longer sends back what the app answered, its edition with it");\n'
         '});\n'
         'tc("TC-EMF-0487", "each of the new settings counts as one change and stands in the open block, not under More settings", () => {\n'
         '  for (const [k, v] of [...SWITCHES.map(([k]) => [k, false]), ["lot_size_n", 75], ["lot_size_s", 20], ["dte_lot_mult", { 3: 0 }]]) eq([words("EMC_V1", { [k]: v }, F), changedBelow("EMC_V1", F, put(F, { [k]: v }))], ["1 setting", []], k);\n'
         '  eq(words("EMC_V1", { [MODE]: "LIVE", lots: 1, trap_on: false, lot_size_s: 20 }, F), "mode PAPER → LIVE, lots 10 → 1, 2 more settings");\n'
         '  eq(words("EMC_V1", { lot_size_n: "0" }, F), "", "0 written as text");\n'
         '});\n'
         'tc("TC-EMF-0488", "a standard user\'s page for Ember: lots and mode OFF, PAPER or LIVE as before, no word of a rule", () => {\n'
         '  const std = readFileSync(join(SRC, "pages/LotsOnlySettings.jsx"), "utf8"), row = /^ {2}EMC_V1: .*$/m.exec(std)[0];\n'
         '  eq([/paths: \\["lots"\\]/.test(row), /paths: \\[[^\\]]*,/.test(row), /helper: "([^"]+)"/.exec(row)[1]], [true, false, "For every trade it takes. 1 lot = 65 NIFTY units, or 25 Sensex units."], "the lots field");\n'
         '  if (!/const NO_TWIN = \\[[^\\]]*"EMC_V1"/.test(std) || !std.includes(\'modes={NO_TWIN.includes(id) ? ["OFF", "PAPER", "LIVE"] : undefined}\') || !std.includes(\'NO_TWIN.includes(id) ? "" : "PAPER + LIVE: both. "\')) throw new Error("the three modes and their words");\n'
         '});\n'
         '\n'
         'console.log(`\\n${pass} passed, ${fail} failed`);\n'),
    ],
    'frontend/src/api.js': [
        ('//frontend/src/api.js\n'
         '// =====================================================\n'
         '// API BASE RESOLUTION (SAFE & LAZY)\n'
         '// SINGLE SOURCE OF TRUTH\n'
         '// =====================================================\n'
         '\n'
         'function resolveApiBase() {\n'
         '  console.log("[API] === resolveApiBase called ===");\n'
         '  console.log("[API] window.__SCALP_API_BASE__:", window.__SCALP_API_BASE__);\n'
         '  console.log("[API] window.__TAURI__:", !!window.__TAURI__);\n'
         '\n'
         '  // Desktop (Tauri injects this AFTER page load)\n'
         '  if (\n'
         '    typeof window !== "undefined" &&\n'
         '    typeof window.__SCALP_API_BASE__ === "string"\n'
         '  ) {\n'
         '    console.log("[API] ✅ Using injected base:", window.__SCALP_API_BASE__);\n'
         '    return window.__SCALP_API_BASE__;\n'
         '  }\n'
         '\n'
         '  // Tauri fallback\n'
         '  if (typeof window !== "undefined" && window.__TAURI__) {\n'
         '    console.log("[API] ✅ Tauri detected, using 47321");\n'
         '    return "http://127.0.0.1:47321";\n'
         '  }\n'
         '\n'
         '  // Browser dev fallback - USE CURRENT HOSTNAME!\n'
         '    if (typeof window !== "undefined") {\n'
         '      const hostname = window.location.hostname;\n'
         '      const base = `http://${hostname}:47321`;\n'
         '      console.log("[API] ⚠️ Browser fallback:", base);\n'
         '      return base;\n'
         '    }\n'
         '\n'
         '  console.error("[API] ❌ No valid API base resolved");\n'
         '  return null;\n'
         '}\n'
         '\n'
         '// =====================================================\n'
         '// CORE API HELPER\n'
         '// =====================================================\n'
         '\n'
         'async function api(path, options = {}) {\n'
         '  const API_BASE = resolveApiBase();\n'
         '  const url = `${API_BASE}${path}`;\n'
         '\n'
         '  console.log("[API] →", options.method || "GET", url);\n'
         '\n'
         '  if (!API_BASE) {\n'
         '    throw new Error("API_BASE unresolved");\n'
         '  }\n'
         '\n'
         '  const res = await fetch(url, {\n'
         '    ...options,\n'
         '    headers: {\n'
         '      "Content-Type": "application/json",\n'
         '      ...(options.headers || {}),\n'
         '    },\n'
         '  });\n'
         '\n'
         '  console.log("[API] ←", res.status, path);\n'
         '\n'
         '  if (!res.ok) {\n'
         '    const txt = await res.text();\n'
         '    console.error("[API] ❌ Error:", txt);\n'
         '    throw new Error(txt || `API error ${res.status}`);\n'
         '  }\n'
         '\n'
         '  const json = await res.json();\n'
         '  console.log("[API] ✓ Response:", json);\n'
         '  return json;\n'
         '}\n'
         '\n'
         '// ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397) a read that is asked again every few seconds is given up after GIVE_UP_MS: a window\n'
         '// has six connections to the app, and reads that hang took all six, so the Dashboard stayed on "loading".\n'
         'export const GIVE_UP_MS = 8000;\n'
         'export const poll = async (path) => {\n'
         '  const stop = new AbortController(), t = setTimeout(() => stop.abort(), GIVE_UP_MS);\n'
         '  try { return await api(path, { signal: stop.signal }); } finally { clearTimeout(t); }\n'
         '};\n'
         '\n'
         '// =====================================================\n'
         '// SYSTEM STATUS\n'
         '// =====================================================\n'
         '\n'
         'export const getStatus = async () => {\n'
         '  const s = await poll("/status");   // ── ANGEL_SLOW_20261229 ──\n'
         '  return {\n'
         '    backend: s.backend,\n'
         '    engine:  s.engine,\n'
         '    market:  s.market,\n'
         '    mode:    s.mode,\n'
         '    version: s.version,\n'
         '    trading_day: s.trading_day,   // ── UI_SAY_IT_20261225 ── false on an NSE holiday and at the weekend\n'
         '  };\n'
         '};\n'
         '\n'
         '// =====================================================\n'
         '// ZERODHA — SINGLE SOURCE OF TRUTH\n'
         '// =====================================================\n'
         '\n'
         '// 🔒 Authoritative backend status\n'
         'export const getZerodhaStatus = () =>\n'
         '  poll("/zerodha/status");   // ── ANGEL_SLOW_20261229 ──\n'
         '\n'
         '// 🔐 Login URL\n'
         'export const getZerodhaLoginUrl = () =>\n'
         '  api("/zerodha/login-url");\n'
         '\n'
         '// 🔑 Save credentials\n'
         'export const saveZerodhaCredentials = (api_key, api_secret) =>\n'
         '  api("/zerodha/configure", {\n'
         '    method: "POST",\n'
         '    body: JSON.stringify({ api_key, api_secret }),\n'
         '  });\n'
         '\n'
         '// ▶ Enable / Disable trading\n'
         'export const enableZerodhaTrading = () =>\n'
         '  api("/zerodha/enable-trading", { method: "POST" });\n'
         '\n'
         'export const disableZerodhaTrading = () =>\n'
         '  api("/zerodha/disable-trading", { method: "POST" });\n'
         '\n'
         '// 💰 Account balance (Zerodha funds). Degrades gracefully if no session.\n'
         'export const getAccountBalance = async () => {\n'
         '  try {\n'
         '    return await poll("/zerodha/funds");   // ── ANGEL_SLOW_20261229 ──\n'
         '  } catch {\n'
         '    return { net: null, connected: false };\n'
         '  }\n'
         '};\n'
         '// =====================================================\n'
         '// STRATEGY CONFIG\n'
         '//\n'
         '// Both functions now accept strategyId as first argument.\n'
         '// Callers: getStrategyConfig("SCALP_V1"), getStrategyConfig("BB_V1"), etc.\n'
         '//\n'
         '// MIGRATION NOTE for existing callers:\n'
         '//   Old: getStrategyConfig()          → update to getStrategyConfig("SCALP_V1")\n'
         '//   Old: saveStrategyConfig(config)   → update to saveStrategyConfig("SCALP_V1", config)\n'
         '// =====================================================\n'
         '\n'
         'export const getStrategyConfig = async (strategyId) => {\n'
         '  const res = await api(`/api/config?strategy_id=${strategyId}`);\n'
         '  return res?.config;\n'
         '};\n'
         '\n'
         '// ── AUDIT_FIXES_20261224 ── (DEF-256) for a page that can SAVE these settings: throws unless they are the\n'
         '// stored ones (or the defaults of a strategy never saved). `unreadable` = the stored file is there but damaged.\n'
         'export const loadStrategySettings = async (strategyId) => {\n'
         '  const res = await api(`/api/config?strategy_id=${strategyId}`);\n'
         '  if (res?.unreadable || !res?.config || typeof res.config !== "object") {\n'
         '    throw Object.assign(new Error("Settings could not be loaded"), { unreadable: !!res?.unreadable });\n'
         '  }\n'
         '  return res.config;\n'
         '};\n'
         '\n'
         '// ── ORB_V1 BEGIN ── panel state + square-off. Same api() helper as every\n'
         '// other route; catch gives the offline fallback the dashboard needs while\n'
         '// the backend boots (40–45 s).\n'
         'export const getORBV1State = async () => {\n'
         '  try {\n'
         '    return await api("/api/orb_v1/state");\n'
         '  } catch {\n'
         '    return { ok: false, running: false, strategy: "ORB_V1", mode: "OFF",\n'
         '             position: null, levels: null, day: {}, frozen: false };\n'
         '  }\n'
         '};\n'
         'export const orbV1SquareOff = () =>\n'
         '  api("/api/orb_v1/square_off", { method: "POST" });\n'
         '// ── ORB_V1 END ──\n'
         '// ── EMC_V1_LIVE_20261011 BEGIN ── panel state + square-off.\n'
         'export const getEMCV1State = async () => {\n'
         '  try {\n'
         '    return await api("/api/emc_v1/state");\n'
         '  } catch {\n'
         '    return { ok: false, running: false, strategy: "EMC_V1", mode: "OFF", position: null, setup: null, day: {}, frozen: false };\n'
         '  }\n'
         '};\n'
         'export const emcV1SquareOff = () =>\n'
         '  api("/api/emc_v1/square_off", { method: "POST" });\n'
         '// ── EMC_V1_LIVE_20261011 END ──\n'
         '\n',
         '//frontend/src/api.js\n'
         '// =====================================================\n'
         '// API BASE RESOLUTION (SAFE & LAZY)\n'
         '// SINGLE SOURCE OF TRUTH\n'
         '// =====================================================\n'
         '\n'
         'function resolveApiBase() {\n'
         '  console.log("[API] === resolveApiBase called ===");\n'
         '  console.log("[API] window.__SCALP_API_BASE__:", window.__SCALP_API_BASE__);\n'
         '  console.log("[API] window.__TAURI__:", !!window.__TAURI__);\n'
         '\n'
         '  // Desktop (Tauri injects this AFTER page load)\n'
         '  if (\n'
         '    typeof window !== "undefined" &&\n'
         '    typeof window.__SCALP_API_BASE__ === "string"\n'
         '  ) {\n'
         '    console.log("[API] ✅ Using injected base:", window.__SCALP_API_BASE__);\n'
         '    return window.__SCALP_API_BASE__;\n'
         '  }\n'
         '\n'
         '  // Tauri fallback\n'
         '  if (typeof window !== "undefined" && window.__TAURI__) {\n'
         '    console.log("[API] ✅ Tauri detected, using 47321");\n'
         '    return "http://127.0.0.1:47321";\n'
         '  }\n'
         '\n'
         '  // Browser dev fallback - USE CURRENT HOSTNAME!\n'
         '    if (typeof window !== "undefined") {\n'
         '      const hostname = window.location.hostname;\n'
         '      const base = `http://${hostname}:47321`;\n'
         '      console.log("[API] ⚠️ Browser fallback:", base);\n'
         '      return base;\n'
         '    }\n'
         '\n'
         '  console.error("[API] ❌ No valid API base resolved");\n'
         '  return null;\n'
         '}\n'
         '\n'
         '// =====================================================\n'
         '// CORE API HELPER\n'
         '// =====================================================\n'
         '\n'
         'async function api(path, options = {}) {\n'
         '  const API_BASE = resolveApiBase();\n'
         '  const url = `${API_BASE}${path}`;\n'
         '\n'
         '  console.log("[API] →", options.method || "GET", url);\n'
         '\n'
         '  if (!API_BASE) {\n'
         '    throw new Error("API_BASE unresolved");\n'
         '  }\n'
         '\n'
         '  const res = await fetch(url, {\n'
         '    ...options,\n'
         '    headers: {\n'
         '      "Content-Type": "application/json",\n'
         '      ...(options.headers || {}),\n'
         '    },\n'
         '  });\n'
         '\n'
         '  console.log("[API] ←", res.status, path);\n'
         '\n'
         '  if (!res.ok) {\n'
         '    const txt = await res.text();\n'
         '    console.error("[API] ❌ Error:", txt);\n'
         '    throw new Error(txt || `API error ${res.status}`);\n'
         '  }\n'
         '\n'
         '  const json = await res.json();\n'
         '  console.log("[API] ✓ Response:", json);\n'
         '  return json;\n'
         '}\n'
         '\n'
         '// ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397) a read that is asked again every few seconds is given up after GIVE_UP_MS: a window\n'
         '// has six connections to the app, and reads that hang took all six, so the Dashboard stayed on "loading".\n'
         'export const GIVE_UP_MS = 8000;\n'
         'export const poll = async (path) => {\n'
         '  const stop = new AbortController(), t = setTimeout(() => stop.abort(), GIVE_UP_MS);\n'
         '  try { return await api(path, { signal: stop.signal }); } finally { clearTimeout(t); }\n'
         '};\n'
         '\n'
         '// =====================================================\n'
         '// SYSTEM STATUS\n'
         '// =====================================================\n'
         '\n'
         'export const getStatus = async () => {\n'
         '  const s = await poll("/status");   // ── ANGEL_SLOW_20261229 ──\n'
         '  return {\n'
         '    backend: s.backend,\n'
         '    engine:  s.engine,\n'
         '    market:  s.market,\n'
         '    mode:    s.mode,\n'
         '    version: s.version,\n'
         '    trading_day: s.trading_day,   // ── UI_SAY_IT_20261225 ── false on an NSE holiday and at the weekend\n'
         '  };\n'
         '};\n'
         '\n'
         '// =====================================================\n'
         '// ZERODHA — SINGLE SOURCE OF TRUTH\n'
         '// =====================================================\n'
         '\n'
         '// 🔒 Authoritative backend status\n'
         'export const getZerodhaStatus = () =>\n'
         '  poll("/zerodha/status");   // ── ANGEL_SLOW_20261229 ──\n'
         '\n'
         '// 🔐 Login URL\n'
         'export const getZerodhaLoginUrl = () =>\n'
         '  api("/zerodha/login-url");\n'
         '\n'
         '// 🔑 Save credentials\n'
         'export const saveZerodhaCredentials = (api_key, api_secret) =>\n'
         '  api("/zerodha/configure", {\n'
         '    method: "POST",\n'
         '    body: JSON.stringify({ api_key, api_secret }),\n'
         '  });\n'
         '\n'
         '// ▶ Enable / Disable trading\n'
         'export const enableZerodhaTrading = () =>\n'
         '  api("/zerodha/enable-trading", { method: "POST" });\n'
         '\n'
         'export const disableZerodhaTrading = () =>\n'
         '  api("/zerodha/disable-trading", { method: "POST" });\n'
         '\n'
         '// 💰 Account balance (Zerodha funds). Degrades gracefully if no session.\n'
         'export const getAccountBalance = async () => {\n'
         '  try {\n'
         '    return await poll("/zerodha/funds");   // ── ANGEL_SLOW_20261229 ──\n'
         '  } catch {\n'
         '    return { net: null, connected: false };\n'
         '  }\n'
         '};\n'
         '// =====================================================\n'
         '// STRATEGY CONFIG\n'
         '//\n'
         '// Both functions now accept strategyId as first argument.\n'
         '// Callers: getStrategyConfig("SCALP_V1"), getStrategyConfig("BB_V1"), etc.\n'
         '//\n'
         '// MIGRATION NOTE for existing callers:\n'
         '//   Old: getStrategyConfig()          → update to getStrategyConfig("SCALP_V1")\n'
         '//   Old: saveStrategyConfig(config)   → update to saveStrategyConfig("SCALP_V1", config)\n'
         '// =====================================================\n'
         '\n'
         'export const getStrategyConfig = async (strategyId) => {\n'
         '  const res = await api(`/api/config?strategy_id=${strategyId}`);\n'
         '  return res?.config;\n'
         '};\n'
         '\n'
         '// ── AUDIT_FIXES_20261224 ── (DEF-256) for a page that can SAVE these settings: throws unless they are the\n'
         '// stored ones (or the defaults of a strategy never saved). `unreadable` = the stored file is there but damaged.\n'
         'export const loadStrategySettings = async (strategyId) => {\n'
         '  const res = await api(`/api/config?strategy_id=${strategyId}`);\n'
         '  if (res?.unreadable || !res?.config || typeof res.config !== "object") {\n'
         '    throw Object.assign(new Error("Settings could not be loaded"), { unreadable: !!res?.unreadable });\n'
         '  }\n'
         '  return res.config;\n'
         '};\n'
         '\n'
         '// ── ORB_V1 BEGIN ── panel state + square-off. Same api() helper as every\n'
         '// other route; catch gives the offline fallback the dashboard needs while\n'
         '// the backend boots (40–45 s).\n'
         'export const getORBV1State = async () => {\n'
         '  try {\n'
         '    return await api("/api/orb_v1/state");\n'
         '  } catch {\n'
         '    return { ok: false, running: false, strategy: "ORB_V1", mode: "OFF",\n'
         '             position: null, levels: null, day: {}, frozen: false };\n'
         '  }\n'
         '};\n'
         'export const orbV1SquareOff = () =>\n'
         '  api("/api/orb_v1/square_off", { method: "POST" });\n'
         '// ── ORB_V1 END ──\n'
         '\n'),
    ],
    'frontend/src/components/LiveConfirm.jsx': [
        ('              {change.lines.map((l) => row(l.label, lineText(l, change)))}\n',
         '              {change.lines.map((l) => row(l.label, lineText(l)))}\n'),
    ],
    'frontend/src/components/StrategyHost.jsx': [
        ('/**\n'
         ' * STRATEGY HOST  (redesigned)\n'
         ' *\n'
         ' * Intended path: src/components/StrategyHost.jsx\n'
         ' *\n'
         ' * PHASE 3 CHANGE: the strategy list is now filtered by license\n'
         ' * entitlements (useEntitlements). A user licensed for ["SCALP_V1","BB_V2"]\n'
         ' * sees exactly those two panels — no idle/empty panels for strategies\n'
         ' * their backend never launches. ADMIN (["*"]) sees everything, identical\n'
         ' * to pre-license behavior. Until the first license fetch resolves, the\n'
         ' * host renders nothing (avoids a flash of panels that then disappear).\n'
         ' * Everything else is verbatim from the previous version.\n'
         ' *\n'
         ' * PERSIST_FOCUS: the focused strategy is now remembered across page\n'
         ' * navigation and app restarts via localStorage. Previously focusId lived\n'
         ' * only in component state, so leaving Dashboard (which unmounts this host)\n'
         ' * and returning reset the focus to the first strategy (SCALP_V1). Now the\n'
         ' * last user-picked strategy is restored on mount.\n'
         ' *\n'
         ' * Layout model (replaces the old expand/collapse row):\n'
         ' *   - ONE expanded panel (the focus) on the left.\n'
         ' *   - ALL strategies remain visible in the right RAIL of slim cards\n'
         ' *     (including the currently-focused one, which is shown highlighted).\n'
         ' *   - Clicking a rail card SWAPS it into the focus slot (smooth transition).\n'
         ' *   - LIVE strategies are surfaced first; the default focus is a live strategy\n'
         ' *     if any are live, else the first active strategy.\n'
         ' *   - Mobile: master/detail — a horizontal chip rail (matching the Settings\n'
         ' *     page) picks ONE strategy, and only that panel is rendered. This avoids\n'
         ' *     the long stacked scroll AND the scroll-jump caused by off-screen panels\n'
         ' *     changing height on their live-data polls.\n'
         ' *\n'
         " * Mode source: the host fetches each strategy's config (slow 15s poll) to learn\n"
         ' * trade_execution_mode for ordering + rail badges. Panels still fetch their own\n'
         ' * detail; this is only for ordering/labels.\n'
         ' *\n'
         ' * ── KILL_SWITCH ── mounted ONCE here, above the focused panel (both the\n'
         ' * mobile and desktop render sites). Deliberately NOT added to any strategy\n'
         ' * panel file: only one panel renders at a time in this master/detail\n'
         ' * layout, so a single host-level mount covers every strategy — including\n'
         ' * BB, whose files stay untouched. The bar self-hides unless the focused\n'
         " * strategy is actually killable (LIVE mode, or IC's live group riding\n"
         ' * under a flipped config).\n'
         ' *\n'
         ' * ── UI_ONE_LOOK_20261225 ── (TD-360, findings 10 and 29) one panel for every strategy\n'
         ' * (components/panel/PanelHost) with its own buttons to close a trade, so neither the KILL\n'
         " * bar nor the strategy's old panel is drawn. The old way stays for one more version:\n"
         ' * Settings, "Strategy panel: Old", per device (components/panel/choice.js).\n'
         ' */\n'
         '\n'
         'import { useEffect, useRef, useState, useMemo, useCallback } from "react";\n'
         'import { getStrategyById } from "../strategies/registry";\n'
         'import { stratColor, stratName, stratIdTag, tradeName } from "../strategies/displayNames";   // ── UI_MASK ──\n'
         'import { getStrategyConfig } from "../api";\n'
         'import { useIsMobile } from "../hooks/useIsMobile";\n'
         'import { useEntitlements } from "../hooks/useEntitlements";\n'
         'import { useStrategyVisibility } from "../hooks/useStrategyVisibility";   // ── OFF_HIDDEN_20261117 ── (TD-009)\n'
         'import { colors, spacing, alpha } from "../tokens";   // ── UI_SAY_IT_20261225 ── (TD-356, DEF-283) alpha(): two hex digits after a theme variable are no colour, the browser drops them\n'
         'import ScalpV3Panel from "../strategies/scalp_v3/ScalpV3Panel.jsx";\n'
         'import ScalpV5Panel from "../strategies/scalpv5/ScalpV5Panel.jsx";\n'
         'import ICPanel      from "../strategies/ic/ICPanel.jsx";      // ── IC_SPLIT ── one panel, both instances\n'
         'import TSGV1Panel   from "../strategies/tsg_v1/TSGV1Panel.jsx";   // ── TSG_V1 ──\n'
         'import TSGV2Panel   from "../strategies/tsg_v1/TSGV2Panel.jsx";   // ── TSG_V2_20261216 ──\n'
         '\n'
         'import ScalpPanel   from "../strategies/scalp/ScalpPanel";\n'
         'import BBPanel      from "../strategies/bb_v1/BBPanel";\n'
         'import BBV2Panel    from "../strategies/bb_v2/BBV2Panel";\n'
         'import HAPanel      from "../strategies/ha_v1/HAPanel";\n'
         '\n'
         '// ── PST_REMOVAL_20260909 ── PSTPanel import removed (PST_SELL / PST_HEDGE retired).\n'
         'import TMAPanel     from "../strategies/tma/TMAPanel.jsx";   // ── TMA_V1 ──\n'
         'import TMA2Panel    from "../strategies/tma2/TMA2Panel.jsx";   // ── TMA_V2 ──\n'
         'import VETPanel     from "../strategies/vet/VETPanel.jsx";     // ── VET_V1 ──\n'
         'import ORBPanel     from "../strategies/orb/ORBPanel.jsx";     // ── ORB_V1 ──\n'
         'import EMCPanel     from "../strategies/emc/EMCPanel.jsx";     // ── EMC_V1_LIVE_20261011 ──\n'
         'import BRKPanel     from "../strategies/brk/BRKPanel.jsx";     // ── BRK_V1 ──\n'
         'import KillSwitch   from "./KillSwitch.jsx";   // ── KILL_SWITCH ──\n'
         'import PanelHost from "./panel/PanelHost";             // ── UI_ONE_LOOK_20261225 ──\n'
         'import { panelChoice } from "./panel/choice";          // ── UI_ONE_LOOK_20261225 ──\n'
         'import { hasModel } from "./panel/models";             // ── UI_ONE_LOOK_20261225 ──\n'
         'import { modeOf } from "./panel/parts";                // ── UI_ONE_LOOK_20261225 ──\n'
         'import { ModeTag } from "./kit/ui";                    // ── UI_ONE_LOOK_20261225 ──\n'
         'import { LiveChartCard, MeterCard } from "./replay/ReplayHost";   // ── PHONE_METER_20261117 ── MeterCard   // ── TRADE_REPLAY_STREAM_20261017 ── ── TRADE_REPLAY_WATCH_20261021 ── inline live chart\n'
         'import ClosedRecentFor, { SELF_RENDERING } from "./ClosedRecentFor.jsx";   // ── CLOSED_RECENT_FLEET_20260921 ── ── DASH_MODERN_20260925 ── SELF_RENDERING\n'
         '// Fixed display order — MUST match the Settings page rail order so the two\n'
         '// pages list strategies identically. (Was previously live-first sorted.)\n'
         'const ACTIVE_STRATEGY_IDS = ["SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "BB_V1", "BB_V2", "HA_V1", "TMA_V1", "TMA_V2", "VET_V1", "BRK_V1", "ORB_V1", "EMC_V1", "BB_V3", "SNX_V1"];   // ── SNX_V1_20261228 ── SNX_V1 appended   // ── BB3_PAPER_20261226 ── BB_V3 appended   // ── EMC_V1_LIVE_20261011 ── EMC_V1 appended\n'
         "const MAX_PANELS = ACTIVE_STRATEGY_IDS.length;   // ── BRK_V1 hotfix 2026-09-02 ── DERIVED, never hardcoded again: a literal cap silently DROPPED the newest strategy twice (PST_HEDGE at cap 9, BRK_V1 at cap 14). The slice's input is built from this same list, so deriving makes a drop structurally impossible.\n"
         '\n'
         '// PERSIST_FOCUS BEGIN — localStorage key for the last user-picked strategy.\n'
         'const FOCUS_STORAGE_KEY = "scalp.strategyHost.focusId";\n'
         '// PERSIST_FOCUS END\n'
         '\n'
         '\n'
         '// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 30) the admin names; the colours are those of displayNames.js, one per strategy on every page\n'
         'export const META = Object.fromEntries(Object.entries({\n'
         '  SCALP_V1: "Scalp V1", SCALP_V3: "Scalp V3", SCALP_V5: "Scalp V5", IC_V1: "Iron Condor V1",\n'
         '  IC_V2: "Iron Condor V2", IC_V4: "Iron Condor V4", TSG_V1: "Time Strangle", TSG_V2: "Time Strangle V2",\n'
         '  BB_V1: "BB V1", BB_V2: "BB V2", HA_V1: "Heikin Ashi", TMA_V1: "TMA V1",\n'
         '  TMA_V2: "TMA V2", VET_V1: "VET V1", ORB_V1: "ORB V1", BRK_V1: "BRK V1",\n'
         '  EMC_V1: "EMC V1", BB_V3: "BB V3",   // ── BB3_PAPER_20261226 ──\n'
         '  SNX_V1: "SNX V1",   // ── SNX_V1_20261228 ──\n'
         '}).map(([id, name]) => [id, { name, accent: stratColor(id) }]));\n'
         '\n'
         'const C = {\n'
         '  bg:        colors.bg?.primary    ?? "#0a0f1e",\n'
         '  bgCard:    colors.bg?.secondary  ?? "#111827",\n'
         '  bgSurf:    colors.bg?.tertiary   ?? "#1f2937",\n'
         '  border:    colors.border?.light  ?? "#374151",\n'
         '  borderDim: colors.border?.dark   ?? "#1f2937",\n'
         '  text:      colors.text?.primary  ?? "#f9fafb",\n'
         '  textSec:   colors.text?.secondary ?? "#d1d5db",\n'
         '  textMuted: colors.text?.muted    ?? "#6b7280",\n'
         '  green:     colors.success        ?? "#10b981",\n'
         '  red:       colors.danger         ?? "#ef4444",\n'
         '};\n'
         '\n'
         '// ── HOST_PANEL_FIT_20260921 BEGIN ── desktop focus column sizing.\n'
         "// The focus column is stretched to the RAIL's height (alignItems: stretch).\n"
         '// Six panels root themselves at height:"100%" (Scalp V1/V3/V5, HA, BB V1/V2),\n'
         '// so each claimed the WHOLE column and anything mounted under it — the\n'
         '// closed-positions card — overflowed the host and drew over "Today\'s\n'
         '// Performance". The column is now a flex column and the panel sits in a box:\n'
         "//   * default — box is content-height. Inside an auto-height box a panel's\n"
         '//     height:"100%" computes to auto, so Scalp/HA shrink to their slot cards\n'
         '//     (the dead space under them is what gets trimmed) and the card follows.\n'
         "//   * FILL_PANELS — BB's chart sizes itself from its container (ResizeObserver\n"
         '//     on a flex:1 area), so it needs a DEFINITE height: it takes what is left\n'
         '//     of the column after the card, never less than the floor. The inner box\n'
         "//     is absolutely positioned because an absolute box's height is definite in\n"
         '//     every engine (Tauri = WKWebView on macOS, WebView2 on Windows) — no\n'
         '//     reliance on percentage-height resolution through nested flex items.\n'
         '// No panel file is touched (BBPanel included). Mobile render site unchanged:\n'
         '// its column is not stretched, so nothing overflowed there.\n'
         'const FILL_PANELS = { BB_V1: 600, BB_V2: 600 };   // id -> minimum panel height (px)\n'
         '\n'
         'function PanelBox({ id, children }) {\n'
         '  const floor = FILL_PANELS[id];\n'
         '  if (!floor) return <div style={{ flex: "0 0 auto", minWidth: 0 }}>{children}</div>;\n'
         '  return (\n'
         '    <div style={{ position: "relative", flex: "1 1 0", minHeight: floor, minWidth: 0 }}>\n'
         '      <div style={{ position: "absolute", top: 0, right: 0, bottom: 0, left: 0 }}>{children}</div>\n'
         '    </div>\n'
         '  );\n'
         '}\n'
         '// ── HOST_PANEL_FIT_20260921 END ──\n'
         '\n'
         '// ── DASH_MODERN_20260925 BEGIN ── the closed-recent card either as today\n'
         '// (recent="open") or folded under a drawer (recent="collapsed", the Modern\n'
         '// dashboard) so the screen shows TODAY by default. Panels that render their\n'
         '// own closed table (IC/TMA/VET — ClosedRecentFor.SELF_RENDERING) get no drawer.\n'
         'const RECENT_OPEN_KEY = "scalp.strategyHost.recentOpen";\n'
         'function RecentSlot({ mode, strategyId }) {\n'
         '  const [open, setOpen] = useState(() => { try { return localStorage.getItem(RECENT_OPEN_KEY) === "1"; } catch { return false; } });\n'
         '  if (mode !== "collapsed") return <ClosedRecentFor strategyId={strategyId} />;\n'
         '  if (!strategyId || SELF_RENDERING.has(strategyId)) return null;\n'
         '  const toggle = () => setOpen((o) => { try { localStorage.setItem(RECENT_OPEN_KEY, o ? "0" : "1"); } catch {} return !o; });\n'
         '  return (\n'
         '    <div style={{ marginTop: spacing.md }}>\n'
         '      <button type="button" onClick={toggle} aria-expanded={open}\n'
         '        style={{ display: "inline-flex", alignItems: "center", gap: 8, font: "inherit", fontSize: 12, fontWeight: 600,\n'
         '          color: C.textSec, background: "transparent", border: `1px solid ${C.borderDim}`, borderRadius: 6, padding: "5px 10px", cursor: "pointer" }}>\n'
         '        <span style={{ display: "inline-block", transform: open ? "rotate(90deg)" : "none", transition: "transform .15s ease" }}>▸</span>\n'
         '        Closed positions, today and recent\n'
         '      </button>\n'
         '      {open && <ClosedRecentFor strategyId={strategyId} />}\n'
         '    </div>\n'
         '  );\n'
         '}\n'
         '// ── DASH_MODERN_20260925 END ──\n'
         '\n'
         'function renderPanel(strategyId, ltpMap) {\n'
         '  const common = { key: strategyId, ltpMap, isPrimary: true, onBecomePrimary: () => {} };\n'
         '  switch (strategyId) {\n'
         '    case "SCALP_V1": return <ScalpPanel   {...common} />;\n'
         '    case "SCALP_V3": return <ScalpV3Panel {...common} />;\n'
         '    case "SCALP_V5": return <ScalpV5Panel {...common} />;\n'
         '    case "IC_V1":    return <ICPanel      {...common} strategyId="IC_V1" />;\n'
         '    case "IC_V2":    return <ICPanel      {...common} strategyId="IC_V2" />;\n'
         '    case "IC_V4":    return <ICPanel      {...common} strategyId="IC_V4" />;   // ── IC4_ICEFIELD_20261211 ──\n'
         '    case "TSG_V1":   return <TSGV1Panel   {...common} />;   // ── TSG_V1 ──\n'
         '    case "TSG_V2":   return <TSGV2Panel   {...common} />;   // ── TSG_V2_20261216 ──\n'
         '    case "BB_V1":    return <BBPanel      {...common} strategyId="BB_V1" />;\n'
         '    case "BB_V2":    return <BBV2Panel    {...common} />;\n'
         '    case "HA_V1":    return <HAPanel      {...common} />;\n'
         '    case "TMA_V1":    return <TMAPanel     {...common} />;   // ── TMA_V1 ──\n'
         '    case "TMA_V2":    return <TMA2Panel    {...common} />;   // ── TMA_V2 ──\n'
         '    case "VET_V1":    return <VETPanel     {...common} />;   // ── VET_V1 ──\n'
         '    case "ORB_V1":    return <ORBPanel     {...common} />;   // ── ORB_V1 ──\n'
         '    case "EMC_V1":    return <EMCPanel     {...common} />;   // ── EMC_V1_LIVE_20261011 ──\n',
         '/**\n'
         ' * STRATEGY HOST  (redesigned)\n'
         ' *\n'
         ' * Intended path: src/components/StrategyHost.jsx\n'
         ' *\n'
         ' * PHASE 3 CHANGE: the strategy list is now filtered by license\n'
         ' * entitlements (useEntitlements). A user licensed for ["SCALP_V1","BB_V2"]\n'
         ' * sees exactly those two panels — no idle/empty panels for strategies\n'
         ' * their backend never launches. ADMIN (["*"]) sees everything, identical\n'
         ' * to pre-license behavior. Until the first license fetch resolves, the\n'
         ' * host renders nothing (avoids a flash of panels that then disappear).\n'
         ' * Everything else is verbatim from the previous version.\n'
         ' *\n'
         ' * PERSIST_FOCUS: the focused strategy is now remembered across page\n'
         ' * navigation and app restarts via localStorage. Previously focusId lived\n'
         ' * only in component state, so leaving Dashboard (which unmounts this host)\n'
         ' * and returning reset the focus to the first strategy (SCALP_V1). Now the\n'
         ' * last user-picked strategy is restored on mount.\n'
         ' *\n'
         ' * Layout model (replaces the old expand/collapse row):\n'
         ' *   - ONE expanded panel (the focus) on the left.\n'
         ' *   - ALL strategies remain visible in the right RAIL of slim cards\n'
         ' *     (including the currently-focused one, which is shown highlighted).\n'
         ' *   - Clicking a rail card SWAPS it into the focus slot (smooth transition).\n'
         ' *   - LIVE strategies are surfaced first; the default focus is a live strategy\n'
         ' *     if any are live, else the first active strategy.\n'
         ' *   - Mobile: master/detail — a horizontal chip rail (matching the Settings\n'
         ' *     page) picks ONE strategy, and only that panel is rendered. This avoids\n'
         ' *     the long stacked scroll AND the scroll-jump caused by off-screen panels\n'
         ' *     changing height on their live-data polls.\n'
         ' *\n'
         " * Mode source: the host fetches each strategy's config (slow 15s poll) to learn\n"
         ' * trade_execution_mode for ordering + rail badges. Panels still fetch their own\n'
         ' * detail; this is only for ordering/labels.\n'
         ' *\n'
         ' * ── KILL_SWITCH ── mounted ONCE here, above the focused panel (both the\n'
         ' * mobile and desktop render sites). Deliberately NOT added to any strategy\n'
         ' * panel file: only one panel renders at a time in this master/detail\n'
         ' * layout, so a single host-level mount covers every strategy — including\n'
         ' * BB, whose files stay untouched. The bar self-hides unless the focused\n'
         " * strategy is actually killable (LIVE mode, or IC's live group riding\n"
         ' * under a flipped config).\n'
         ' *\n'
         ' * ── UI_ONE_LOOK_20261225 ── (TD-360, findings 10 and 29) one panel for every strategy\n'
         ' * (components/panel/PanelHost) with its own buttons to close a trade, so neither the KILL\n'
         " * bar nor the strategy's old panel is drawn. The old way stays for one more version:\n"
         ' * Settings, "Strategy panel: Old", per device (components/panel/choice.js).\n'
         ' */\n'
         '\n'
         'import { useEffect, useRef, useState, useMemo, useCallback } from "react";\n'
         'import { getStrategyById } from "../strategies/registry";\n'
         'import { stratColor, stratName, stratIdTag, tradeName } from "../strategies/displayNames";   // ── UI_MASK ──\n'
         'import { getStrategyConfig } from "../api";\n'
         'import { useIsMobile } from "../hooks/useIsMobile";\n'
         'import { useEntitlements } from "../hooks/useEntitlements";\n'
         'import { useStrategyVisibility } from "../hooks/useStrategyVisibility";   // ── OFF_HIDDEN_20261117 ── (TD-009)\n'
         'import { colors, spacing, alpha } from "../tokens";   // ── UI_SAY_IT_20261225 ── (TD-356, DEF-283) alpha(): two hex digits after a theme variable are no colour, the browser drops them\n'
         'import ScalpV3Panel from "../strategies/scalp_v3/ScalpV3Panel.jsx";\n'
         'import ScalpV5Panel from "../strategies/scalpv5/ScalpV5Panel.jsx";\n'
         'import ICPanel      from "../strategies/ic/ICPanel.jsx";      // ── IC_SPLIT ── one panel, both instances\n'
         'import TSGV1Panel   from "../strategies/tsg_v1/TSGV1Panel.jsx";   // ── TSG_V1 ──\n'
         'import TSGV2Panel   from "../strategies/tsg_v1/TSGV2Panel.jsx";   // ── TSG_V2_20261216 ──\n'
         '\n'
         'import ScalpPanel   from "../strategies/scalp/ScalpPanel";\n'
         'import BBPanel      from "../strategies/bb_v1/BBPanel";\n'
         'import BBV2Panel    from "../strategies/bb_v2/BBV2Panel";\n'
         'import HAPanel      from "../strategies/ha_v1/HAPanel";\n'
         '\n'
         '// ── PST_REMOVAL_20260909 ── PSTPanel import removed (PST_SELL / PST_HEDGE retired).\n'
         'import TMAPanel     from "../strategies/tma/TMAPanel.jsx";   // ── TMA_V1 ──\n'
         'import TMA2Panel    from "../strategies/tma2/TMA2Panel.jsx";   // ── TMA_V2 ──\n'
         'import VETPanel     from "../strategies/vet/VETPanel.jsx";     // ── VET_V1 ──\n'
         'import ORBPanel     from "../strategies/orb/ORBPanel.jsx";     // ── ORB_V1 ──\n'
         'import BRKPanel     from "../strategies/brk/BRKPanel.jsx";     // ── BRK_V1 ──\n'
         'import KillSwitch   from "./KillSwitch.jsx";   // ── KILL_SWITCH ──\n'
         'import PanelHost from "./panel/PanelHost";             // ── UI_ONE_LOOK_20261225 ──\n'
         'import { panelChoice } from "./panel/choice";          // ── UI_ONE_LOOK_20261225 ──\n'
         'import { hasModel } from "./panel/models";             // ── UI_ONE_LOOK_20261225 ──\n'
         'import { modeOf } from "./panel/parts";                // ── UI_ONE_LOOK_20261225 ──\n'
         'import { ModeTag } from "./kit/ui";                    // ── UI_ONE_LOOK_20261225 ──\n'
         'import { LiveChartCard, MeterCard } from "./replay/ReplayHost";   // ── PHONE_METER_20261117 ── MeterCard   // ── TRADE_REPLAY_STREAM_20261017 ── ── TRADE_REPLAY_WATCH_20261021 ── inline live chart\n'
         'import ClosedRecentFor, { SELF_RENDERING } from "./ClosedRecentFor.jsx";   // ── CLOSED_RECENT_FLEET_20260921 ── ── DASH_MODERN_20260925 ── SELF_RENDERING\n'
         '// Fixed display order — MUST match the Settings page rail order so the two\n'
         '// pages list strategies identically. (Was previously live-first sorted.)\n'
         'const ACTIVE_STRATEGY_IDS = ["SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "BB_V1", "BB_V2", "HA_V1", "TMA_V1", "TMA_V2", "VET_V1", "BRK_V1", "ORB_V1", "EMC_V1", "BB_V3", "SNX_V1"];   // ── SNX_V1_20261228 ── SNX_V1 appended   // ── BB3_PAPER_20261226 ── BB_V3 appended   // ── EMC_V1_LIVE_20261011 ── EMC_V1 appended\n'
         "const MAX_PANELS = ACTIVE_STRATEGY_IDS.length;   // ── BRK_V1 hotfix 2026-09-02 ── DERIVED, never hardcoded again: a literal cap silently DROPPED the newest strategy twice (PST_HEDGE at cap 9, BRK_V1 at cap 14). The slice's input is built from this same list, so deriving makes a drop structurally impossible.\n"
         '\n'
         '// PERSIST_FOCUS BEGIN — localStorage key for the last user-picked strategy.\n'
         'const FOCUS_STORAGE_KEY = "scalp.strategyHost.focusId";\n'
         '// PERSIST_FOCUS END\n'
         '\n'
         '\n'
         '// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 30) the admin names; the colours are those of displayNames.js, one per strategy on every page\n'
         'export const META = Object.fromEntries(Object.entries({\n'
         '  SCALP_V1: "Scalp V1", SCALP_V3: "Scalp V3", SCALP_V5: "Scalp V5", IC_V1: "Iron Condor V1",\n'
         '  IC_V2: "Iron Condor V2", IC_V4: "Iron Condor V4", TSG_V1: "Time Strangle", TSG_V2: "Time Strangle V2",\n'
         '  BB_V1: "BB V1", BB_V2: "BB V2", HA_V1: "Heikin Ashi", TMA_V1: "TMA V1",\n'
         '  TMA_V2: "TMA V2", VET_V1: "VET V1", ORB_V1: "ORB V1", BRK_V1: "BRK V1",\n'
         '  EMC_V1: "EMC V1", BB_V3: "BB V3",   // ── BB3_PAPER_20261226 ──\n'
         '  SNX_V1: "SNX V1",   // ── SNX_V1_20261228 ──\n'
         '}).map(([id, name]) => [id, { name, accent: stratColor(id) }]));\n'
         '\n'
         'const C = {\n'
         '  bg:        colors.bg?.primary    ?? "#0a0f1e",\n'
         '  bgCard:    colors.bg?.secondary  ?? "#111827",\n'
         '  bgSurf:    colors.bg?.tertiary   ?? "#1f2937",\n'
         '  border:    colors.border?.light  ?? "#374151",\n'
         '  borderDim: colors.border?.dark   ?? "#1f2937",\n'
         '  text:      colors.text?.primary  ?? "#f9fafb",\n'
         '  textSec:   colors.text?.secondary ?? "#d1d5db",\n'
         '  textMuted: colors.text?.muted    ?? "#6b7280",\n'
         '  green:     colors.success        ?? "#10b981",\n'
         '  red:       colors.danger         ?? "#ef4444",\n'
         '};\n'
         '\n'
         '// ── HOST_PANEL_FIT_20260921 BEGIN ── desktop focus column sizing.\n'
         "// The focus column is stretched to the RAIL's height (alignItems: stretch).\n"
         '// Six panels root themselves at height:"100%" (Scalp V1/V3/V5, HA, BB V1/V2),\n'
         '// so each claimed the WHOLE column and anything mounted under it — the\n'
         '// closed-positions card — overflowed the host and drew over "Today\'s\n'
         '// Performance". The column is now a flex column and the panel sits in a box:\n'
         "//   * default — box is content-height. Inside an auto-height box a panel's\n"
         '//     height:"100%" computes to auto, so Scalp/HA shrink to their slot cards\n'
         '//     (the dead space under them is what gets trimmed) and the card follows.\n'
         "//   * FILL_PANELS — BB's chart sizes itself from its container (ResizeObserver\n"
         '//     on a flex:1 area), so it needs a DEFINITE height: it takes what is left\n'
         '//     of the column after the card, never less than the floor. The inner box\n'
         "//     is absolutely positioned because an absolute box's height is definite in\n"
         '//     every engine (Tauri = WKWebView on macOS, WebView2 on Windows) — no\n'
         '//     reliance on percentage-height resolution through nested flex items.\n'
         '// No panel file is touched (BBPanel included). Mobile render site unchanged:\n'
         '// its column is not stretched, so nothing overflowed there.\n'
         'const FILL_PANELS = { BB_V1: 600, BB_V2: 600 };   // id -> minimum panel height (px)\n'
         '\n'
         'function PanelBox({ id, children }) {\n'
         '  const floor = FILL_PANELS[id];\n'
         '  if (!floor) return <div style={{ flex: "0 0 auto", minWidth: 0 }}>{children}</div>;\n'
         '  return (\n'
         '    <div style={{ position: "relative", flex: "1 1 0", minHeight: floor, minWidth: 0 }}>\n'
         '      <div style={{ position: "absolute", top: 0, right: 0, bottom: 0, left: 0 }}>{children}</div>\n'
         '    </div>\n'
         '  );\n'
         '}\n'
         '// ── HOST_PANEL_FIT_20260921 END ──\n'
         '\n'
         '// ── DASH_MODERN_20260925 BEGIN ── the closed-recent card either as today\n'
         '// (recent="open") or folded under a drawer (recent="collapsed", the Modern\n'
         '// dashboard) so the screen shows TODAY by default. Panels that render their\n'
         '// own closed table (IC/TMA/VET — ClosedRecentFor.SELF_RENDERING) get no drawer.\n'
         'const RECENT_OPEN_KEY = "scalp.strategyHost.recentOpen";\n'
         'function RecentSlot({ mode, strategyId }) {\n'
         '  const [open, setOpen] = useState(() => { try { return localStorage.getItem(RECENT_OPEN_KEY) === "1"; } catch { return false; } });\n'
         '  if (mode !== "collapsed") return <ClosedRecentFor strategyId={strategyId} />;\n'
         '  if (!strategyId || SELF_RENDERING.has(strategyId)) return null;\n'
         '  const toggle = () => setOpen((o) => { try { localStorage.setItem(RECENT_OPEN_KEY, o ? "0" : "1"); } catch {} return !o; });\n'
         '  return (\n'
         '    <div style={{ marginTop: spacing.md }}>\n'
         '      <button type="button" onClick={toggle} aria-expanded={open}\n'
         '        style={{ display: "inline-flex", alignItems: "center", gap: 8, font: "inherit", fontSize: 12, fontWeight: 600,\n'
         '          color: C.textSec, background: "transparent", border: `1px solid ${C.borderDim}`, borderRadius: 6, padding: "5px 10px", cursor: "pointer" }}>\n'
         '        <span style={{ display: "inline-block", transform: open ? "rotate(90deg)" : "none", transition: "transform .15s ease" }}>▸</span>\n'
         '        Closed positions, today and recent\n'
         '      </button>\n'
         '      {open && <ClosedRecentFor strategyId={strategyId} />}\n'
         '    </div>\n'
         '  );\n'
         '}\n'
         '// ── DASH_MODERN_20260925 END ──\n'
         '\n'
         'function renderPanel(strategyId, ltpMap) {\n'
         '  const common = { key: strategyId, ltpMap, isPrimary: true, onBecomePrimary: () => {} };\n'
         '  switch (strategyId) {\n'
         '    case "SCALP_V1": return <ScalpPanel   {...common} />;\n'
         '    case "SCALP_V3": return <ScalpV3Panel {...common} />;\n'
         '    case "SCALP_V5": return <ScalpV5Panel {...common} />;\n'
         '    case "IC_V1":    return <ICPanel      {...common} strategyId="IC_V1" />;\n'
         '    case "IC_V2":    return <ICPanel      {...common} strategyId="IC_V2" />;\n'
         '    case "IC_V4":    return <ICPanel      {...common} strategyId="IC_V4" />;   // ── IC4_ICEFIELD_20261211 ──\n'
         '    case "TSG_V1":   return <TSGV1Panel   {...common} />;   // ── TSG_V1 ──\n'
         '    case "TSG_V2":   return <TSGV2Panel   {...common} />;   // ── TSG_V2_20261216 ──\n'
         '    case "BB_V1":    return <BBPanel      {...common} strategyId="BB_V1" />;\n'
         '    case "BB_V2":    return <BBV2Panel    {...common} />;\n'
         '    case "HA_V1":    return <HAPanel      {...common} />;\n'
         '    case "TMA_V1":    return <TMAPanel     {...common} />;   // ── TMA_V1 ──\n'
         '    case "TMA_V2":    return <TMA2Panel    {...common} />;   // ── TMA_V2 ──\n'
         '    case "VET_V1":    return <VETPanel     {...common} />;   // ── VET_V1 ──\n'
         '    case "ORB_V1":    return <ORBPanel     {...common} />;   // ── ORB_V1 ──\n'),
        ('  const oneHere = one || effectiveFocus === "BB_V3" || effectiveFocus === "SNX_V1";   // ── BB3_PAPER_20261226 ── ── SNX_V1_20261228 ── Beacon and Sphinx have no old panel: the one panel on every device\n',
         '  const oneHere = one || effectiveFocus === "BB_V3" || effectiveFocus === "SNX_V1" || effectiveFocus === "EMC_V1";   // ── BB3_PAPER_20261226 ── ── SNX_V1_20261228 ── ── EMBER_F_20270101 ── Beacon, Sphinx and Ember have no old panel: the one panel on every device\n'),
    ],
    'frontend/src/components/analytics/TrustPanel.jsx': [
        ('const MEASURED = ["VET_V1", "IC_V2", "IC_V4", "TMA_V2", "TSG_V2", "BB_V3", "SNX_V1"];   // ── TRUST_TSG2_20261218 ──, SLIP_REPORT_20261229\n',
         'const MEASURED = ["VET_V1", "IC_V2", "IC_V4", "TMA_V2", "TSG_V2", "BB_V3", "SNX_V1", "EMC_V1"];   // ── TRUST_TSG2_20261218 ──, SLIP_REPORT_20261229, EMBER_F_20270101\n'),
    ],
    'frontend/src/components/liveConfirmRules.js': [
        (' * multiplied by. A jump of 5 times or more, or more than 10 lots, needs the number of lots typed. Fewer lots, PAPER, OFF\n',
         " * multiplied by (Ember has two: NIFTY's, and Sensex's on its expiry day). A jump of 5 times or more, or more than 10 lots, needs the number of lots typed. Fewer lots, PAPER, OFF\n"),
        ("const MAX_LOTS = 999;    // the server's ceiling (config/live_change.py)\n",
         "const MAX_LOTS = 999;    // the server's ceiling (config/live_change.py)\n"
         "const SENSEX_LOT = 25;   // ── EMBER_F_20270101 ── a Sensex contract's own lot, from the one of 7 Jan 2027 on\n"),
        ('/** One row per lots number the strategy can trade: {label, from, to, base}. from null = not known. */\n'
         'function rowsOf(id, saved, next) {\n',
         '/** One row per lots number the strategy can trade: {label, from, to, base, sizeWas, size}. from null = not known. */\n'
         'function rowsOf(id, saved, next, sizeWas, size) {\n'),
        ('  return rows;\n',
         '  const out = rows.map((r) => ({ ...r, sizeWas, size }));\n'
         "  // ── EMBER_F_20270101 ── (TD-438) Ember trades Sensex on the day Sensex's own contract ends: the lots of an expiry day, in Sensex's units. The switch itself is no raise: that day traded the normal lots, of NIFTY\n"
         '  if (first && after(saved, next, "lot_size_s") !== undefined && after(saved, next, "sensex_expiry_on") !== false) {\n'
         '    const units = (cfg) => num(after(saved, cfg, "lot_size_s")) || SENSEX_LOT, off = read(saved, "sensex_expiry_on") === false;\n'
         '    out.push({ label: "Sensex on its expiry day", base: false, from: first.from == null ? null : off ? first.from : dayLots(first.from, was[0]), to: dayLots(first.to, now[0]), sizeWas: units(saved || next), size: units(next) });\n'
         '  }\n'
         '  return out;\n'),
        ('    const k = `${r.from}|${r.to}|${r.base}`;\n',
         '    const k = `${r.from}|${r.to}|${r.base}|${r.sizeWas}|${r.size}`;\n'),
        ('    from: g[0].from, to: g[0].to,\n',
         '    from: g[0].from, to: g[0].to, sizeWas: g[0].sizeWas, size: g[0].size,\n'),
        (' * null = nothing to ask. Otherwise {was, now, turnsLive, sizeWas, size, lines: [{label, from, to}], type, highest}:\n',
         ' * null = nothing to ask. Otherwise {was, now, turnsLive, lines: [{label, from, to, sizeWas, size}], type, highest}:\n'),
        ('  const sizeOf = (cfg) => lotSizeOf({ lot_size: after(saved, cfg, "lot_size") || after(saved, cfg, "quantity.lot_size") }, id);\n',
         '  const sizeOf = (cfg) => lotSizeOf({ lot_size: after(saved, cfg, "lot_size") || after(saved, cfg, "quantity.lot_size") || after(saved, cfg, "lot_size_n") }, id);   // ── EMBER_F_20270101 ── lot_size_n\n'),
        ('  const rows = rowsOf(id, saved, next).map((r) => ({ ...r, raised: r.to * size > (r.from || 0) * sizeWas }));\n',
         '  const rows = rowsOf(id, saved, next, sizeWas, size).map((r) => ({ ...r, raised: r.to * r.size > (r.from || 0) * r.sizeWas }));\n'),
        ('  const same = (r) => !r.base && r.to === base.to && (on || r.from === base.from);\n',
         '  const same = (r) => !r.base && r.to === base.to && (on || r.from === base.from) && r.size === size && r.sizeWas === sizeWas;\n'),
        ('  const jump = saved != null && raised.some((r) => r.to * size >= TYPE_JUMP * (r.from || before) * sizeWas);\n',
         '  const jump = saved != null && raised.some((r) => r.to * r.size >= TYPE_JUMP * (r.from || before) * r.sizeWas);\n'),
        ('  return { was, now, turnsLive: on, sizeWas, size,\n',
         '  return { was, now, turnsLive: on,\n'),
        ('export function lineText({ from, to }, { sizeWas, size }) {\n',
         'export function lineText({ from, to, sizeWas, size }) {\n'),
    ],
    'frontend/src/components/panel/modelsBought.js': [
        ('import { NOT_RUNNING, OFF, bookNotes, changeBar, closedFact, count, counted, dayStart, entryOf, highFact, inOrder, kindOf, leg, modeOf, note, ownExits, premiumBar, rowOf, silent, sinceFact, sizeOf,\n'
         '  stopFact, targetBar, tick, totalOf, unguarded, unwatched } from "./parts";\n',
         'import { NOT_RUNNING, NO_PRICE, OFF, bookNotes, changeBar, closedFact, count, counted, dayStart, entryOf, highFact, inOrder, kindOf, leg, modeOf, note, ownExits, premiumBar, rowOf, silent, sinceFact, sizeOf,\n'
         '  stopFact, targetBar, tick, totalOf, unguarded, unwatched, wayTo } from "./parts";\n'),
        ('/** what Outrider, Ember and Breaker have in common: one bought contract, a route that says whether the strategy is there */\n'
         'function oneContract(id, d, c, { p, l, bars, mode, done, after, notes, waiting, details, since }) {\n'
         '  // while it still reads its prices it has not looked yet whether it holds a trade; an open LIVE row of today without a trade in its memory: the same\n'
         '  const open = !!p, stray = !open && (d.trades || []).some((t) => t.trade_mode === "LIVE" && t.state === "OPEN" && t.exit_price == null);\n'
         '  const known = open || (!stray && (d.running ? d.ready !== false && d.phase !== "BOOTING" : mode === "OFF")), total = totalOf(open ? [l] : []), book = open ? modeOf(p.mode) : null, row = rowOf(c, id, book);\n'
         '  return {\n'
         '    mode, book, running: !!d.running, known, legs: open ? [l] : [], open, kind: open ? kindOf([l]) : "", lots: open ? num(p.lots) ?? l.lots : null, qty: open ? l.qty : null, done: false, bars,\n'
         '    notes: [open && !d.running && unwatched(c.name, book), ...bookNotes(mode, book, open), d.running && silent(c, d.heartbeat_ts, c.name, open), ...notes(book)],\n'
         '    pnl: open ? total.pnl : done.n ? done.v : null, pnlWord: open ? total.word : done.n ? `closed today, ${after ? "after" : "before"} charges` : "",\n'
         '    facts: open ? [sinceFact(c, since), highFact(row, total.pnl), stopFact(c, [l]), closedFact(done.v, done.n, after)] : [],\n'
         '    waiting: open ? null : mode === "OFF" ? OFF : !d.running ? NOT_RUNNING : waiting, details,\n'
         '  };\n'
         '}\n'
         '\n'
         '/* ── Outrider ── GET /api/orb_v1/state. Its stop is a level of the index, not of the option. */\n'
         'export function outrider(id, d, c) {\n'
         '  const p = d.position, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, lv = d.levels, mode = modeOf(d.running ? d.mode : c.mode), spot = tick(c, "NIFTY50") ?? num(d.spot?.ltp), done = closedRows(d.trades, gross);\n'
         '  const room = a && p && spot !== null && num(p.sl_spot) ? (p.side === "CE" ? spot - p.sl_spot : p.sl_spot - spot) : null, used = (s) => (day.side_trades?.[s] ?? 0) >= (cfg.max_trades_per_side ?? 1);\n'
         '  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stopText: num(p.sl_spot) ? `NIFTY ${fmtPrice(p.sl_spot)}` : "", way: null,\n'
         '    wayNote: room === null ? "" : room > 0 ? `${pointsWords(room)} away` : "passed, waits for the minute\'s close", wayBad: room !== null && room < 3 });\n'
         '  const ph = d.phase, skip = planned(d.refused), bad = (d.frozen || d.refused || ph === "PAUSED") && (a || !skip), from = cfg.entry_block_time || "12:00", late = cfg.eod_square_off || "13:00";\n'
         '  const edges = lv ? [!used("CE") && `${fmtPrice(lv.high)} (buys a call)`, !used("PE") && `${fmtPrice(lv.low)} (buys a put)`].filter(Boolean) : [];\n'
         '  const wait = bad ? (skip ? "No trade today: its rules leave this day out" : "No trades today") : !a ? "Waiting for the next entry" : day.pending_side ? `Going in: a ${sideWord(day.pending_side)}, waiting for the fill` : {\n'
         '    PRE_OPEN: "Waiting for 09:30: until then NIFTY draws the day\'s opening range", WINDOW: "Watching the opening range until 09:30", NO_NEW_ENTRIES: `No new trades after ${from}`, DONE: "Done for today",\n'
         '  }[ph] || (edges.length ? `Waiting for NIFTY to touch ${edges.join(" or ")}` : lv ? "Done for today: both sides were traded" : "No opening range today, so no trade");\n'
         '  return oneContract(id, d, c, { p, l, mode, done, after: false, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, p.tp)] : [],\n'
         '    notes: (book) => [bad && !skip && note("amber", `${ph === "PAUSED" ? "Paused by a safety check" : "Paused: the day\'s price data did not pass the check"}: no new trades today.`, p ? "The open trade still closes by itself." : ""), p && book === "LIVE" && ownExits()],\n'
         '    details: [\n'
         '      ["Rule", `buys a weekly option when NIFTY touches either end of its first 15 minutes; target +${cfg.target_value ?? 50}%, stop ${cfg.sl_pct ?? 0.04}% of NIFTY at a minute\'s close; out by ${late}`],\n'
         '      ["Limits", `no new trades from ${from}; price ${rupees(cfg.premium_min ?? 150)} to ${rupees(cfg.premium_max ?? 200)}; at most ${cfg.max_trades_per_day ?? 2} a day, ${cfg.max_trades_per_side ?? 1} on each side`],\n'
         '      ["Opening range", lv ? `${fmtPrice(lv.low)} to ${fmtPrice(lv.high)} (${pointsWords(lv.range)})${spot === null ? "" : `; NIFTY ${fmtPrice(spot)}, ${spot > lv.high ? `${pointsWords(spot - lv.high)} above it` : spot < lv.low ? `${pointsWords(lv.low - spot)} below it` : `${pointsWords(lv.high - spot)} under the top, ${pointsWords(spot - lv.low)} over the bottom`}`}` : ph === "WINDOW" ? "being drawn" : "none yet"],\n'
         '      ["Trades today", `${day.day_trades ?? 0} of ${cfg.max_trades_per_day ?? 2} (calls ${day.side_trades?.CE ?? 0}, puts ${day.side_trades?.PE ?? 0})`],\n'
         '      ["Signals", `${day.signals ?? day.consumed_signals ?? 0}; left out: ${day.dropped_open ?? 0} while in a trade, ${day.dropped_budget ?? 0} over the day\'s limit, ${day.dropped_block ?? 0} too late`], ["Ended today", words(day.exits, endWord)],\n'
         '      d.last_bar && ["Price bars", `${d.last_bar.bars} today, last ${fmtTime(d.last_bar.ts)}`], d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", d.refused || (typeof day.frozen === "string" && day.frozen) || "the price history changed afterwards"],\n'
         '      ["Edition", `sealed 3 Sep 2026, config ${Number(cfg.target_value) === 60 ? "B (+60%)" : "A (+50%)"}, docs/ORB_V1_BIBLE.pdf`],\n'
         '    ] });\n'
         '}\n'
         '\n'
         '/* ── Ember ── GET /api/emc_v1/state */\n'
         'export function ember(id, d, c) {\n'
         '  const p = d.position, s = d.setup, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, mode = modeOf(d.running ? d.mode : c.mode), net = (t) => (t.net_pnl != null ? t.net_pnl : gross(t)), done = closedRows(d.trades, net), ph = d.phase;\n'
         '  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stop: p.sl }), skip = planned(d.refused), bad = (d.frozen || (d.refused && ph === "REFUSED") || ph === "PAUSED") && (a || !skip), cap = num(cfg.max_losses_per_day) || 0;\n'
         '  const pair = `${cfg.ema_fast ?? 7} and ${cfg.ema_slow ?? 20}`, until = cfg.entry_cutoff || "14:00", now = s && tick(c, s.symbol), e = d.ema || {}, at = (t) => (typeof t === "string" ? t : fmtTime(t));\n'
         '  const watching = s ? `Watching ${strikeWords(s.symbol)}${now ? ` at ${fmtPrice(now)}` : ""}: buys it when its averages are the right way round, until ${until}` : "";\n'
         '  const wait = bad ? (skip ? "No trade today: its rules leave this day out" : "No trades today") : d.ready === false && !a ? "Not ready yet: no new trades until its prices are loaded" : !a ? "Waiting for the next entry" : { PRE_OPEN: "Waiting for the market to open", BOOTING: "Reading the price history", NO_NEW_ENTRIES: `No new trades after ${until}`, DONE: "Done for today",\n'
         '    HALTED: `Done for today: ${day.losses ?? cap} losing trades` }[ph] || watching || "Waiting for the averages of NIFTY to cross";\n'
         '  return oneContract(id, d, c, { p, l, mode, done, after: true, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, p.tp)] : [],\n'
         '    notes: (book) => [bad && !skip && note("amber", "Paused by a safety check: no new trades today.", p ? "The open trade still closes by itself." : ""), p && book === "LIVE" && ownExits(), a && p && s && note("quiet", watching)],\n'
         '    details: [\n'
         '      ["Rule", `when the averages ${pair} of ${cfg.spot_tf ?? 5}-minute NIFTY cross, picks the dearest weekly option of ${rupees(cfg.sel_prem_min ?? 150)} to ${rupees(cfg.sel_prem_max ?? 200)} and buys it once its own ${cfg.opt_tf ?? 5}-minute averages agree; stop ${cfg.sl_pts ?? 31} points, target ${cfg.tp_pts ?? 100} points, looked at every 2 seconds; out by ${cfg.eod_square_off ?? "15:15"}`],\n'
         '      ["Limits", `no new trades from ${until}; ${cap ? `stops after ${count(cap, "losing trade")}` : "no limit on losing trades"}; no search from ${cfg.arm_skip_from || "—"} to ${cfg.arm_skip_to || "—"}${num(cfg.arm_hyst_pct) > 0 ? `; waits until the averages are ${cfg.arm_hyst_pct}% apart` : ""}${cfg.rearm_after_tp ? "; searches again after a target" : ""}`],\n'
         '      (num(cfg.expiry_sl_pts) > 0 || cfg.expiry_entry_cutoff) && ["Expiry day", `stop ${num(cfg.expiry_sl_pts) || cfg.sl_pts} points${cfg.expiry_entry_cutoff ? `, no new trades from ${cfg.expiry_entry_cutoff}` : ""}${d.expiry_rules ? "; these rules count today" : ""}`],\n'
         '      s && ["Watched", `${strikeWords(s.symbol)} since ${at(s.armed_at)}, then at ${fmtPrice(s.sel_px)}${s.warming ? "; its own averages are not ready yet" : ""}; ends at ${until} or when NIFTY crosses back`],\n'
         '      ["NIFTY", `${d.spot ? `${fmtPrice(d.spot.close)} at ${fmtTime(d.spot.ts)}` : "no price bar yet"}; averages ${e.fast != null ? `${fmtPrice(e.fast)} and ${fmtPrice(e.slow)}, ${e.fast > e.slow ? "rising" : e.fast < e.slow ? "falling" : "equal"}` : "not ready"}`],\n'
         '      ["Last cross", d.last_cross ? `${String(d.last_cross.dir).toLowerCase()} at ${at(d.last_cross.at)}` : "none today"], d.gap_cross && ["Cross at the open", at(d.gap_cross)],\n'
         '      ["Trades today", `${day.entries ?? 0}, ${day.losses ?? 0} at a loss${cap ? ` (stops after ${cap})` : ""}`], ["Ended today", words(day.exits, endWord)], d.dte_tag && d.dte_tag !== "base" && ["Days to expiry", `${d.dte ?? "?"} (${d.dte_tag})`],\n'
         '      d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", d.refused || "a cross of NIFTY changed afterwards"],\n'
         '      ["Edition", num(cfg.arm_hyst_pct) > 0 || cfg.rearm_after_tp ? "E (12 Dec 2026), EMC_V1_Ember_Bible_EdE_20261212.pdf" : "sealed 11 Oct 2026, EMC_V1_Strategy_Bible_20261011.pdf"],\n',
         '/** what Outrider, Beacon, Sphinx, Ember and Breaker have in common: one bought contract, a route that says whether the strategy is there */\n'
         'function oneContract(id, d, c, { p, l, bars, mode, done, after, notes, waiting, details, since }) {\n'
         '  // while it still reads its prices it has not looked yet whether it holds a trade; an open LIVE row of today without a trade in its memory: the same\n'
         '  const open = !!p, stray = !open && (d.trades || []).some((t) => t.trade_mode === "LIVE" && t.state === "OPEN" && t.exit_price == null);\n'
         '  const known = open || (!stray && (d.running ? d.ready !== false && d.phase !== "BOOTING" : mode === "OFF")), total = totalOf(open ? [l] : []), book = open ? modeOf(p.mode) : null, row = rowOf(c, id, book);\n'
         '  return {\n'
         '    mode, book, running: !!d.running, known, legs: open ? [l] : [], open, kind: open ? kindOf([l]) : "", lots: open ? num(p.lots) ?? l.lots : null, qty: open ? l.qty : null, done: false, bars,\n'
         '    notes: [open && !d.running && unwatched(c.name, book), ...bookNotes(mode, book, open), d.running && silent(c, d.heartbeat_ts, c.name, open), ...notes(book)],\n'
         '    pnl: open ? total.pnl : done.n ? done.v : null, pnlWord: open ? total.word : done.n ? `closed today, ${after ? "after" : "before"} charges` : "",\n'
         '    facts: open ? [sinceFact(c, since), highFact(row, total.pnl), stopFact(c, [l]), closedFact(done.v, done.n, after)] : [],\n'
         '    waiting: open ? null : mode === "OFF" ? OFF : !d.running ? NOT_RUNNING : waiting, details,\n'
         '  };\n'
         '}\n'
         '\n'
         '/* ── Outrider ── GET /api/orb_v1/state. Its stop is a level of the index, not of the option. */\n'
         'export function outrider(id, d, c) {\n'
         '  const p = d.position, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, lv = d.levels, mode = modeOf(d.running ? d.mode : c.mode), spot = tick(c, "NIFTY50") ?? num(d.spot?.ltp), done = closedRows(d.trades, gross);\n'
         '  const room = a && p && spot !== null && num(p.sl_spot) ? (p.side === "CE" ? spot - p.sl_spot : p.sl_spot - spot) : null, used = (s) => (day.side_trades?.[s] ?? 0) >= (cfg.max_trades_per_side ?? 1);\n'
         '  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stopText: num(p.sl_spot) ? `NIFTY ${fmtPrice(p.sl_spot)}` : "", way: null,\n'
         '    wayNote: room === null ? "" : room > 0 ? `${pointsWords(room)} away` : "passed, waits for the minute\'s close", wayBad: room !== null && room < 3 });\n'
         '  const ph = d.phase, skip = planned(d.refused), bad = (d.frozen || d.refused || ph === "PAUSED") && (a || !skip), from = cfg.entry_block_time || "12:00", late = cfg.eod_square_off || "13:00";\n'
         '  const edges = lv ? [!used("CE") && `${fmtPrice(lv.high)} (buys a call)`, !used("PE") && `${fmtPrice(lv.low)} (buys a put)`].filter(Boolean) : [];\n'
         '  const wait = bad ? (skip ? "No trade today: its rules leave this day out" : "No trades today") : !a ? "Waiting for the next entry" : day.pending_side ? `Going in: a ${sideWord(day.pending_side)}, waiting for the fill` : {\n'
         '    PRE_OPEN: "Waiting for 09:30: until then NIFTY draws the day\'s opening range", WINDOW: "Watching the opening range until 09:30", NO_NEW_ENTRIES: `No new trades after ${from}`, DONE: "Done for today",\n'
         '  }[ph] || (edges.length ? `Waiting for NIFTY to touch ${edges.join(" or ")}` : lv ? "Done for today: both sides were traded" : "No opening range today, so no trade");\n'
         '  return oneContract(id, d, c, { p, l, mode, done, after: false, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, p.tp)] : [],\n'
         '    notes: (book) => [bad && !skip && note("amber", `${ph === "PAUSED" ? "Paused by a safety check" : "Paused: the day\'s price data did not pass the check"}: no new trades today.`, p ? "The open trade still closes by itself." : ""), p && book === "LIVE" && ownExits()],\n'
         '    details: [\n'
         '      ["Rule", `buys a weekly option when NIFTY touches either end of its first 15 minutes; target +${cfg.target_value ?? 50}%, stop ${cfg.sl_pct ?? 0.04}% of NIFTY at a minute\'s close; out by ${late}`],\n'
         '      ["Limits", `no new trades from ${from}; price ${rupees(cfg.premium_min ?? 150)} to ${rupees(cfg.premium_max ?? 200)}; at most ${cfg.max_trades_per_day ?? 2} a day, ${cfg.max_trades_per_side ?? 1} on each side`],\n'
         '      ["Opening range", lv ? `${fmtPrice(lv.low)} to ${fmtPrice(lv.high)} (${pointsWords(lv.range)})${spot === null ? "" : `; NIFTY ${fmtPrice(spot)}, ${spot > lv.high ? `${pointsWords(spot - lv.high)} above it` : spot < lv.low ? `${pointsWords(lv.low - spot)} below it` : `${pointsWords(lv.high - spot)} under the top, ${pointsWords(spot - lv.low)} over the bottom`}`}` : ph === "WINDOW" ? "being drawn" : "none yet"],\n'
         '      ["Trades today", `${day.day_trades ?? 0} of ${cfg.max_trades_per_day ?? 2} (calls ${day.side_trades?.CE ?? 0}, puts ${day.side_trades?.PE ?? 0})`],\n'
         '      ["Signals", `${day.signals ?? day.consumed_signals ?? 0}; left out: ${day.dropped_open ?? 0} while in a trade, ${day.dropped_budget ?? 0} over the day\'s limit, ${day.dropped_block ?? 0} too late`], ["Ended today", words(day.exits, endWord)],\n'
         '      d.last_bar && ["Price bars", `${d.last_bar.bars} today, last ${fmtTime(d.last_bar.ts)}`], d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", d.refused || (typeof day.frozen === "string" && day.frozen) || "the price history changed afterwards"],\n'
         '      ["Edition", `sealed 3 Sep 2026, config ${Number(cfg.target_value) === 60 ? "B (+60%)" : "A (+50%)"}, docs/ORB_V1_BIBLE.pdf`],\n'),
        ('const signalWords = (list) => { const by = new Map(); for (const s of list) { const k = `${lower(SPHINX_LEG[s.leg] || String(s.leg))}${SPHINX_SIDE[s.side] ? `, a ${SPHINX_SIDE[s.side]},` : ""}`; by.set(k, [...(by.get(k) || []), s.at]); } return [...by].map(([k, at]) => `${k} at ${at.join(", ")}`).join("; "); };\n',
         'const signalWords = (list, names = SPHINX_LEG) => { const by = new Map(); for (const s of list) { const k = `${lower(names[s.leg] || String(s.leg))}${SPHINX_SIDE[s.side] && names[s.leg] !== "Morning put" ? `, a ${SPHINX_SIDE[s.side]},` : ""}`; by.set(k, [...(by.get(k) || []), s.at]); } return [...by].map(([k, at]) => `${k} at ${at.join(", ")}`).join("; "); };\n'),
        ('      has && ["Edition", "1 (29 Dec 2026): four kinds of trade and the yesterday rule, from the Sensex study; on PAPER first. More: SNX_V1_Sphinx_Bible_Ed1.2_20270101.pdf"],\n',
         '      has && ["Edition", "1 (29 Dec 2026): four kinds of trade and the yesterday rule, from the Sensex study; on PAPER first. More: SNX_V1_Sphinx_Bible_Ed1.2_20270101.pdf"],\n'
         '    ] });\n'
         '}\n'
         '\n'
         '/* ── Ember ── GET /api/emc_v1/state: one weekly option at a time, five ways in; NIFTY, and Sensex on the day its own weekly contract ends\n'
         '   ── EMBER_F_20270101 ── (TD-438) Edition F. An answer without edition "F" comes from an older app: its trade is shown, its rules are not told */\n'
         'const EMBER_WAY = { pause: "Pause", trend: "Trend", turn: "Turn", trap: "Trap", morning: "Morning put" };\n'
         'const EMBER_ENDS = { SL: "stop", TP: "target", READING: "signal gone", XOVER: "averages crossed back", INDEX_SL: "index went against it", INDEX_TP: "index went far enough", TIME: "90 minutes over", EOD: "end of day", KILL: "by you", MANUAL: "by you", STALE: "app closed", BROKER_FLAT: "closed at the broker" };\n'
         'const orWords = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} or ${a[a.length - 1]}`);\n'
         'const big = (t) => (t ? t[0].toUpperCase() + t.slice(1) : "");\n'
         'const share = (v) => `${Math.round(v)}% of the way`;\n'
         '/** The index of an open trade: how far it has come to the mark at which the option is sold. A Trap has a second mark, at which the index has gone far enough with it. */\n'
         'function indexBar(p, name, now) {\n'
         '  const from = num(p.index_in), stop = num(p.index_stop), goal = num(p.index_target);\n'
         '  if (from === null || stop === null || stop === from) return null;\n'
         '  const call = stop < from, back = wayTo(from, now, stop, !call), on = wayTo(from, now, goal, call), here = now === null ? "" : `${name} ${fmtPrice(now)}`, gap = now === null ? 0 : call ? now - stop : stop - now;\n'
         '  if (goal === null) return { key: "index", tone: "risk", pct: back, left: !here ? `${name} on its way to its mark` : gap > 0 ? `${here}, ${pointsWords(gap)} to its mark` : `${here}, at its mark`, end: `Sold at ${fmtPrice(stop)}`, note: here ? `${share(back)} against the trade` : NO_PRICE };\n'
         '  const zero = (Math.abs(from - stop) / Math.abs(goal - stop)) * 100, against = back > 0, pct = !here ? null : against ? (zero * back) / 100 : ((100 - zero) * on) / 100;\n'
         '  return { key: "index", tone: against ? "risk" : "good", zero, from: against ? zero - pct : zero, pct, start: `Against it at ${fmtPrice(stop)}`, left: "", end: `Far enough at ${fmtPrice(goal)}`, note: here ? `${here}, ${share(against ? back : on)} ${against ? "against" : "with"} the trade` : NO_PRICE };\n'
         '}\n'
         'export function ember(id, d, c) {\n'
         '  const p = d.position, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, mode = modeOf(d.running ? d.mode : c.mode), net = (t) => (t.net_pnl != null ? t.net_pnl : gross(t)), done = closedRows(d.trades, net), ph = d.phase, old = a && !!d.running && d.edition !== "F";\n'
         '  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stop: p.sl }), u = d.unsettled, buying = u?.action === "BUY", lost = d.running && ph === "NO_BOOK";\n'
         '  const ix = d.index || {}, name = ix.name || (p?.index === "S" ? "Sensex" : "NIFTY"), held = (p?.index || ix.key) === "S", sensex = ix.key === "S", left = num(ix.left), size = d.size || {}, skip = size.tag === "skip" || planned(d.refused), bad = !skip && (!!d.refused || !!d.frozen || ph === "PAUSED");\n'
         "  // why the day is stopped, without the log's code in front; what happens to an open trade the panel says itself. few = not stopped, it only waits for its history\n"
         '  const told = a ? String(d.refused || "").replace(/^[A-Z_]+: *|, its open trade .*$|\\.$/g, "") : "", few = a && /^EMC_NO_HISTORY/.test(d.refused || "");\n'
         '  const most = num(cfg.max_losing) ?? 2, losing = num(day.losing) ?? 0, last = cfg.last_signal || "13:00", out = p?.out_by || cfg.out || "15:01", clock = fmtTime(c.now), puts = left === null || left <= (num(cfg.put_left) ?? 2);\n'
         "  // what can still happen today, in the order of the clock: on in Settings, there on today's index, not used up, not over\n"
         '  const way = (k) => (d.ways || []).find((w) => w.key === k) || {}, on = (k) => way(k).on !== false, there = (k) => way(k).today !== false, had = (k, s) => (num(way(k).taken?.[s]) ?? 0) > 0, can = (k) => on(k) && there(k) && !way(k).full;\n'
         '  const cheap = [!had("pause", "CE") && "calls", puts && !had("pause", "PE") && "puts"].filter(Boolean);\n'
         '  const looks = [can("morning") && left === 0 && !had("morning", "PE") && clock < "09:36" && "the morning put", can("pause") && cheap.length > 0 && `unusually cheap ${orWords(cheap)}`, can("trend") && `a ${puts ? "trend" : "rise"} the crowd bets against`,\n'
         '    can("turn") && clock < "12:47" && "a morning that turns", can("trap") && puts && "a rise that does not hold"].filter(Boolean);\n'
         '  // the two readings: + = calls are the cheap side, + = the crowd leans to puts\n'
         '  const r = d.readings || {}, need = { ...cfg, ...r.need }, Q = num(r.quiet), C = num(r.loud), M = num(r.puts), why = r.note ? String(r.note).replace(/\\.$/, "") : "", dp2 = (v) => fmtPrice(Math.abs(v)), enter = need.quiet_in ?? 2, leave = need.quiet_out ?? 0.6, loud = need.loud_in ?? 0.3;\n'
         '  const side = Q === null ? "" : Math.abs(Q) < 0.005 ? "calls and puts cost as usual" : `${Q > 0 ? "calls" : "puts"} are the cheap side, ${dp2(Q)}`, crowd = C === null ? "" : Math.abs(C) < 0.005 ? "the crowd leans to neither side" : `the crowd leans to ${C > 0 ? "puts" : "calls"}, ${dp2(C)}`;\n'
         '  const reads = [side && `${side}${can("pause") ? ` (Pause needs more than ${enter})` : ""}`, crowd && `${crowd}${can("trend") ? ` (Trend needs ${loud})` : ""}`].filter(Boolean), waits = why ? [can("pause") && Q === null && "Pause", can("trend") && (Q === null || C === null) && "Trend"].filter(Boolean) : [];\n'
         '  const ends = !ix.key ? "" : left === 0 ? "its contract ends today" : left === null ? "" : `${count(left, "session")} to its expiry on ${fmtDay(ix.expiry, { now: c.now })}`, units = `${count(size.lots, "lot")} of ${size.lot} units`, plain = num(cfg.lots);\n'
         '  const sized = skip ? "the lots of such a day are 0 in Settings" : num(size.lots) === null || num(size.lot) === null ? "" : `${units}${size.tag === "scaled" && plain !== null ? ` (${plain} on other days)` : ""}`;\n'
         '  const today = !ix.key ? "" : sensex ? [`Today Sensex instead of NIFTY: ${ix.why || "its weekly contract ends today"}.`, sized && `${big(sized)}.`].filter(Boolean).join(" ") : `Today NIFTY${ends || sized ? `: ${[ends, sized].filter(Boolean).join(", ")}` : ""}.${ix.why ? ` ${ix.why}.` : ""}`;\n'
         '  const theirs = (d.ways || []).filter((w) => w.today !== false), none = theirs.length > 0 && theirs.every((w) => w.on === false);\n'
         '  const wait = lost ? "The app cannot read its own trades yet" : buying ? `Waiting for Zerodha\'s answer to the order for ${strikeWords(u.symbol)}: nothing else is bought before that` : few ? "Not ready yet: too few earlier sessions are stored" : bad ? (done.n ? "No new trades today" : "No trades today") : d.ready === false && !a ? "Not ready yet: no new trades until its prices are loaded" : !a ? "Waiting for the next entry"\n'
         '    : skip ? "No trade today: Settings leave this day out" : { PRE_OPEN: "Waiting for the market to open", BOOTING: "Reading the price history of NIFTY and Sensex", DONE: "Done for today", HALTED: "Done for today" }[ph]\n'
         '    || (old ? "Waiting for the next entry" : losing >= most && most > 0 ? `Done for today: ${count(losing, "losing trade")}` : ph === "NO_NEW_ENTRIES" ? `No new trades after ${last}` : none ? (sensex ? "All ways in that trade Sensex are off in Settings" : "All five ways in are off in Settings")\n'
         '      : looks.length ? `Waiting${ix.key ? ` on ${name}` : ""} for ${orWords(looks)}` : "Done for today");\n'
         '  // an open trade: which way in, and everything that ends it\n'
         '  const g = p?.side === "PE" ? -1 : 1, mark = p ? num(p.index_stop) : null, goal = p ? num(p.index_target) : null, down = g > 0 ? "lower" : "higher", up = g > 0 ? "higher" : "lower", stopped = mark !== null && `when ${name} closes at ${fmtPrice(mark)} or ${down}`;\n'
         '  const sold = { pause: [`when ${g > 0 ? "calls" : "puts"} are no longer the cheap side by ${leave}${Q === null ? "" : ` (now ${fmtPrice(Q * g)})`}`, stopped], trend: ["when the averages cross back", stopped], turn: ["at its target"], morning: ["at its target"],\n'
         '    trap: [goal !== null && `when ${name} closes at ${fmtPrice(goal)} or ${up} (far enough)${mark === null ? "" : ` or at ${fmtPrice(mark)} or ${down} (against it)`}`] }[p?.leg];\n'
         '  // the stop of a real trade is an order at Zerodha too (snx_v1/sphinx_stop.py); an answer that does not say whether it stands there claims nothing\n'
         '  const order = p && (guardOf(p) === false ? unguarded() : old ? ownExits() : a && guardOf(p) ? note("quiet", "Its stop is an order at Zerodha.", "The other ways out need the app, so keep it running.") : null);\n'
         '  const spot = p && (tick(c, held ? "SENSEX" : "NIFTY50") ?? tick(c, held ? "BSE SENSEX" : "NIFTY") ?? num(p.index_now) ?? num(d.spot?.close));\n'
         '  const took = signalWords((d.signals || []).filter((x) => x.taken !== false), EMBER_WAY), missed = signalWords((d.signals || []).filter((x) => x.taken === false), EMBER_WAY), sigs = [took, missed && `not bought: ${missed}`].filter(Boolean).join("; "), seen = (d.seen || []).slice(-3).map((s) => `${s.at ? `${s.at} ` : ""}${s.text}`).join("; ");\n'
         '  const per = Object.keys(EMBER_WAY).map((k) => [EMBER_WAY[k], (num(way(k).taken?.CE) ?? 0) + (num(way(k).taken?.PE) ?? 0)]).filter(([, n]) => n > 0).map(([k, n]) => `${k} ${n}`).join(", "), idx = num(cfg.index_stop) ?? 0.3, end = cfg.out || "15:01", pct = (v, or) => num(v) ?? or;\n'
         '  const rule = (k, t) => [EMBER_WAY[k], `${on(k) ? "" : "Off in Settings. "}${there(k) ? "" : `Not on ${name}. `}${t}`];\n'
         '  return oneContract(id, d, c, { p, l, mode, done, after: true, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, num(p.tp)), a && !p.carried && indexBar(p, name, spot)].filter(Boolean) : [],\n'
         '    notes: (book) => [bad && note(few && /being read/.test(told) ? "quiet" : "amber", few ? "No new trades yet." : "Paused by a safety check: no new trades today.", [told && `${big(told)}.`, few && "It starts by itself when they are there.", p && "The open trade still closes by itself."].filter(Boolean).join(" ")),\n'
         '      ...orderNotes(u, p, lost, mode, "Ember"), book === "LIVE" && order, old && note("quiet", "This is an older version of the app: it trades Ember\'s rules of before Edition F."),\n'
         '      ...(!a || old || !d.running ? [] : p?.carried ? [note("amber", "It could not be sold on the day it was bought.", `The app sells it at ${out}.`)] : p ? [sold && note("quiet", `${EMBER_WAY[p.leg]}${p.signal ? `, signal at ${p.signal}` : ""}. Sold ${[...sold.filter(Boolean), "at its stop"].join(", ")}, or at ${out}.`), losing > 0 && losing < most && note("quiet", `${count(losing, "losing trade")} today: if this one loses too, nothing more is bought today.`)]\n'
         '        : mode === "OFF" || bad || lost || (losing >= most && most > 0) || ph === "DONE" || ph === "NO_NEW_ENTRIES" ? [] : [today && note("quiet", today), !skip && reads.length > 0 && note("quiet", `${r.at ? `At ${r.at} ` : ""}${reads.join(", and ")}.`),\n'
         '          !skip && waits.length > 0 && note("quiet", `${waits.join(" and ")} ${waits.length > 1 ? "have" : "has"} to wait: ${why}.`), !skip && losing > 0 && note("quiet", `${count(losing, "losing trade")} today: one more ends the day.`)])],\n'
         '    details: old ? [["Trades today", String(day.entries ?? 0)], ["Ended today", words(day.exits, (k) => EMBER_ENDS[k] || endWord(k))], d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", told || "a safety check"], ["Edition", "an older one, of before F"]].filter(Boolean) : [\n'
         '      ["Index today", !ix.key ? "not known yet" : `${sensex ? `Sensex instead of NIFTY: ${ix.why || "its weekly contract ends today"}` : `NIFTY${left === null ? "" : left === 0 ? ": its weekly contract ends today" : `: its weekly contract ends on ${fmtDay(ix.expiry, { now: c.now })}, ${count(left, "session")} left`}${ix.why ? `; ${ix.why}` : ""}`}${d.switches?.sensex === false ? "; Sensex on its expiry day is off in Settings" : ""}`],\n'
         '      ["Size today", skip ? "no trades: DTE × lots is 0 for this day" : num(size.lots) === null || num(size.lot) === null ? "not known yet" : size.tag === "scaled" ? `${units} by DTE × lots${plain === null ? "" : `, ${plain} on other days`}` : units],\n'
         '      ["Cheap side", Q === null ? `no reading yet${why ? `: ${why}` : ""}` : `${side.replace(" are the cheap side", "")}${r.at ? ` at ${r.at}` : ""} (Pause needs more than ${enter} and sells under ${leave})`],\n'
         '      ["Crowd", C === null ? "no reading yet" : `${crowd.replace("the crowd ", "")} (Trend needs ${loud})`],\n'
         '      there("turn") && M !== null && ["Last half hour", `${Math.round(Math.max(M, 1 - M) * 100)}% of the money went into ${M >= 0.5 ? "puts" : "calls"} (Turn needs 68% on one side)`],\n'
         '      rule("pause", `09:55 to ${last}: calls are the cheap side by more than ${enter} and the index stands under 60% of its last 40 minutes: a call; the other way round a put. Once a day each. Sold when the reading falls under ${leave}, when the index closes ${idx} usual day ranges against it, or at ${end}`),\n'
         '      rule("trend", `09:49 to ${last}, each time a 5-minute candle closes: its average (EMA) 7 is over the 20, the cross is at most 15 minutes old and the index at most 0.3 usual day ranges over yesterday\'s close, or the index is not over it, the crowd leans to puts by ${loud} and calls are not dear: a call; the other way round a put. At most 3 a day. Sold when the averages cross back, when the index closes ${idx} usual day ranges against it, or at ${end}`),\n'
         '      rule("turn", `10:00 to 12:45, the first time on each side: a deep fall of the morning turns up, or 68% of the money of half an hour went into puts and the index makes a new 20-minute high: a call; the other way round a put. Target ${pct(cfg.target_pct, 100)}%, sold by ${end}`),\n'
         '      rule("trap", `Puts only: a gap down is bought back (09:20 to 11:30), a level does not hold (to ${last}) or a high at R1 is sold (to 12:30). At most 2 a day. Sold when the index closes 0.4 usual day ranges with it or 0.2 against it, or after 90 minutes`),\n'
         '      rule("morning", `Expiry day only, at 09:19, 09:24, 09:29 or 09:34, after a calm day and while calls are not much the cheap side: a put. Target ${pct(cfg.target_pct, 100)}%, sold by ${end}`),\n'
         '      ["Option", `the weekly contract, from ${cfg.itm_steps ?? 10} strikes in the money outward: the first that costs at most ${pct(cfg.cap_pct, 0.9)}% of the index, loses at most ${rupees(pct(cfg.risk_per_lot, 3000))} a lot at its stop and traded ${cfg.min_units_n ?? 650} units (Sensex ${cfg.min_units_s ?? 200}) in the signal minute. Stop ${pct(cfg.stop_pct, 30)}% under the price paid`],\n'
         '      ["Limits", `One trade at a time; puts only with at most ${count(pct(cfg.put_left, 2), "session")} left to the expiry; the last signal at ${last}${most ? `; ${count(most, "losing trade")} end the day` : ""}`],\n'
         '      [name, `${d.spot ? `${fmtPrice(d.spot.close)} at ${fmtTime(d.spot.ts)}` : "no candle yet"}${num(d.usual) === null ? "" : `, usual day range ${fmtPrice(d.usual)}`}`],\n'
         '      u && unsettledRow(u),\n'
         '      ["Signals today", sigs || "none"], seen && ["Last seen", seen],\n'
         '      ["Trades today", `${day.entries ?? 0}${per ? `: ${per}` : ""}; ${losing} at a loss${most ? `, ${most} end the day` : ""}`], ["Ended today", words(day.exits, (k) => EMBER_ENDS[k] || endWord(k))],\n'
         '      r.history && ["History", `compared with the last ${count(r.history.N ?? 0, "session")} of NIFTY and ${r.history.S ?? 0} of Sensex${num(r.missed) ? `; ${count(r.missed, "minute")} without prices today` : ""}`],\n'
         '      d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", told || "a safety check"],\n'
         '      ["Edition", "F (1 Jan 2027): buys against what the crowd is paying for, five ways in; NIFTY, and Sensex on the day its weekly contract ends"],\n'),
    ],
    'frontend/src/components/panel/words.js': [
        ('  [/^(UNWIND|ENTRY_\\w+)$/, "entry not completed"],\n',
         '  [/^(UNWIND|ENTRY_\\w+)$/, "entry not completed"],\n'
         '  [/^READING$/, "signal gone"], [/^INDEX_SL$/, "index went against it"], [/^INDEX_TP$/, "index went far enough"],   // ── EMBER_F_20270101 ── before "stop hit": these are marks of the index, not the option\'s stop and target\n'),
    ],
    'frontend/src/components/settings/unsavedRules.js': [
        ('  "weekend_on", "evening_on", "morning_on", "break_on"]);   // ── SNX_V1_20261228 ── ── SNX_WEEKEND_20261229 ── Sphinx\'s four switches stand in the open block\n',
         '  "weekend_on", "evening_on", "morning_on", "break_on",   // ── SNX_V1_20261228 ── ── SNX_WEEKEND_20261229 ── Sphinx\'s four switches stand in the open block\n'
         '  "lot_size_n", "lot_size_s", "sensex_expiry_on", "pause_on", "trend_on", "turn_on", "trap_on"]);   // ── EMBER_F_20270101 ── and so does all of Ember\'s form\n'),
    ],
    'frontend/src/components/trades/groupTrades.js': [
        ('  [/^(UNWIND|ENTRY_\\w+)$/, "Entry not completed"],\n',
         '  [/^(UNWIND|ENTRY_\\w+)$/, "Entry not completed"],\n'
         '  [/^READING$/, "Signal gone"], [/^INDEX_SL$/, "Index went against it"], [/^INDEX_TP$/, "Index went far enough"],   // ── EMBER_F_20270101 ── before "Stop hit": these are marks of the index, not the option\'s stop and target\n'),
    ],
    'frontend/src/pages/Backtest.jsx': [
        ('import { emcFormFromSaved } from "../strategies/emc/emcFormDefaults";   // ── EMC_FORM_EDE_20261215 ──\n',
         'import { EmberForm, EmberLegs, OldEmberNote, loadEmberForm, saveEmberForm } from "./backtest/EmberBacktest";   // ── EMBER_F_20270101 ──\n'
         'import { emberConfigOf, emberDescribe, emberLeftOf, emberWayOf, emberWaysOn, isEmberConfig, isOldEmberConfig } from "./backtest/emberConfig";   // ── EMBER_F_20270101 ──\n'
         'import { dteMultChip, parseDteLotMult } from "./backtest/dteLots";   // ── DTE_LOT_MULT_20260911 ──   // ── EMBER_F_20270101 ── moved to a file of its own\n'),
        ('import { lotCompChip, lotCompOf, lotSizeOf, fmtL, fyTaxOf, underlyingOf /* ── SNX_V1_20261228 ── */ } from "./backtest/lotCompounding";   // ── LOT_COMP_TAX_20260924 ──   // ── LOT_COMP_20260924 ── ── LOT_COMP_MAX_20260924 ── ── LOT_COMP_EQ_20260924 ──   // ── IC_IV_SL ──\n'
         '\n'
         'const LS_KEY = "scalp_backtest_params_v1";\n'
         'const DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];\n'
         '// ── DTE_LOT_MULT_20260911 ── "0:1.5, 1:0, 4:2" → {0:1.5, 1:0, 4:2}; junk ignored\n'
         'function parseDteLotMult(s) {\n'
         '  const out = {};\n'
         '  String(s || "").replace(/;/g, ",").split(",").forEach((part) => {\n'
         '    const m = part.match(/^\\s*(\\d+)\\s*(?:DTE)?\\s*:\\s*([0-9]*\\.?[0-9]+)\\s*$/i);\n'
         '    if (m) out[Number(m[1])] = Math.max(0, Number(m[2]));\n'
         '  });\n'
         '  return out;\n'
         '}\n'
         'const dteMultChip = (cfg) => {\n'
         '  const m = cfg && cfg.dte_lot_mult && typeof cfg.dte_lot_mult === "object" ? cfg.dte_lot_mult : null;\n'
         '  if (!m) return null;\n'
         '  const parts = Object.keys(m).sort((a, b) => Number(a) - Number(b)).map((k) => `${k}DTE×${Number(m[k])}`);\n'
         '  return parts.length ? parts.join(" ") : null;\n'
         '};\n',
         'import { lotCompChip, lotCompOf, lotSizeOf, lotSizeOfTrade /* ── EMBER_F_20270101 ── */, fmtL, fyTaxOf, underlyingOf /* ── SNX_V1_20261228 ── */ } from "./backtest/lotCompounding";   // ── LOT_COMP_TAX_20260924 ──   // ── LOT_COMP_20260924 ── ── LOT_COMP_MAX_20260924 ── ── LOT_COMP_EQ_20260924 ──   // ── IC_IV_SL ──\n'
         '\n'
         'const LS_KEY = "scalp_backtest_params_v1";\n'
         'const DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];\n'),
        ('    const k = t.condition.split(" | ")[0];   // ── FIB_V1_20261224 ── the part after " | " is per trade (Nifty points)\n',
         '    // ── FIB_V1_20261224 ── the part after " | " is per trade (Nifty points)   ── EMBER_F_20270101 ── Ember\'s words before it are too: its way in counts\n'
         '    const k = emberWayOf(t) || t.condition.split(" | ")[0];\n'),
        ('      const d = Number(t.dte);\n'
         '      return t.dte != null && Number.isFinite(d) && d >= 0 ? `${d}DTE` : "Unknown";\n',
         "      const left = emberLeftOf(t), d = Number(left);   // ── EMBER_F_20270101 ── as Ember's runner counted them; every other trade: t.dte\n"
         '      return left != null && Number.isFinite(d) && d >= 0 ? `${d}DTE` : "Unknown";\n'),
        ('    snxDescribe(cfg).forEach(([k, v]) => add(k, v));\n',
         '    snxDescribe(cfg).forEach(([k, v]) => add(k, v));\n'
         '    return out;\n'
         '  }\n'
         '  if (isEmberConfig(cfg)) {   // ── EMBER_F_20270101 ── a run of the older rules has its chips above\n'
         '    emberDescribe(cfg).forEach(([k, v]) => add(k, v));\n'),
        ('  || s?.diag_emc || s?.diag_vet || s?.diag_tma2 || s?.diag_ic3 || s?.diag_fib || s?.diag_bb3 || s?.diag_snx /* ── SNX_V1_20261228 ── */;   // ── BB3_BACKTEST_20261226 ──   // ── FIB_V1_20261224 ──   // ── IC3_BACKTEST_20261205 ──\n',
         '  || s?.diag_emc || s?.diag_vet || s?.diag_tma2 || s?.diag_ic3 || s?.diag_fib || s?.diag_bb3 || s?.diag_snx /* ── SNX_V1_20261228 ── */ || s?.diag_ember /* ── EMBER_F_20270101 ── */;   // ── BB3_BACKTEST_20261226 ──   // ── FIB_V1_20261224 ──   // ── IC3_BACKTEST_20261205 ──\n'),
        ('  const fibRows = fibPointsByYear(trades);\n',
         '  const fibRows = strategyId === "EMC_V1" ? [] : fibPointsByYear(trades);   // ── EMBER_F_20270101 ── Ember: points of NIFTY and of Sensex do not add up\n'),
        ('// ── STFC_OPT_20260913 END ──\n'
         '// ── EMC_V1_20261011 BEGIN ── EMA 9/21 spot → option cross (EMC_V1). Own LS key.\n'
         'const EMC_LS_KEY = "scalp_backtest_emc_v1";\n'
         'function loadEmcParams() {\n'
         '  // ── EMC_FORM_EDE_20261215 ── Edition E defaults; a form saved before 15 Dec 2026 moves to Edition E once (lots kept)\n'
         '  try { return emcFormFromSaved(JSON.parse(localStorage.getItem(EMC_LS_KEY))); } catch { return emcFormFromSaved(null); }\n'
         '}\n'
         '// ── EMC_V1_20261011 END ──\n'
         '// ── IC3_BACKTEST_20261205 BEGIN ── IC_V3 ("Ionic"), backtest only. Own LS key.\n'
         'const IC3_LS_KEY = "scalp_backtest_ic3";\n'
         '// ── IC3_HEDGED_20261213 ── Edition 1 (IC_V3_Ionic_Bible_Ed1, 13 Dec 2026) is the default for a\n'
         '// fresh form; a saved form keeps its values and gets the four new rules OFF (0) so it means what it did.\n'
         'const IC3_EDITION1 = { entryTime: "09:18", checkTime: "14:30", expiryExitTime: "15:15", entryDays: 1,\n'
         '  ceCap: 85, ceLots: 10, ceSl: 100, peCap: 85, peLots: 10, peSl: 100, slMode: "pct",\n'
         '  wingMax: 4, lossBuf: 20, reentryDays: 2, trailPct: 80 };\n'
         'const IC3_DEFAULTS = { ...IC3_EDITION1 };\n'
         'const IC3_NEW_OFF = { wingMax: 0, lossBuf: 0, reentryDays: 0, trailPct: 0 };\n'
         'function loadIc3Params() {\n'
         '  try {\n'
         '    const saved = JSON.parse(localStorage.getItem(IC3_LS_KEY));\n'
         '    return saved ? { ...IC3_DEFAULTS, ...IC3_NEW_OFF, ...saved } : { ...IC3_DEFAULTS };\n'
         '  } catch { return { ...IC3_DEFAULTS }; }\n'
         '}\n'
         '// ── IC3_BACKTEST_20261205 END ──\n'
         '// ── ORB_V1_UI_20260903 BEGIN ── static ORB breakout (ORB_V1). Own LS key.\n'
         'const ORB_LS_KEY = "scalp_backtest_orb_v1";\n'
         'function loadOrbParams() {\n'
         '  try { return JSON.parse(localStorage.getItem(ORB_LS_KEY)) || {}; } catch { return {}; }\n'
         '}\n'
         '// ── ORB_V1_UI_20260903 END ──\n'
         '\n'
         '// ── TSG_V1 BEGIN ── time strangle + hedges: 4 legs at a fixed entry time,\n'
         '// combined-MTM ₹ target OR EOD exit. No per-leg SL/TP by design. Own LS key\n'
         '// (zero coupling with the shared saveParams effect), IC convention.\n'
         'const TSG_LS_KEY = "scalp_backtest_tsg_v1";\n'
         'const DEFAULT_TSG_LEGS = [\n'
         '  { id: "L1", action: "SELL", opt_type: "CE", lots: 1, premium_max: 85 },\n'
         '  { id: "L2", action: "SELL", opt_type: "PE", lots: 1, premium_max: 85 },\n'
         '  { id: "L3", action: "BUY", opt_type: "CE", lots: 1, premium_max: 5 },\n'
         '  { id: "L4", action: "BUY", opt_type: "PE", lots: 1, premium_max: 5 },\n'
         '];\n'
         'function loadTsgParams(key = TSG_LS_KEY) {\n'
         '  try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; }\n'
         '}\n'
         '// ── TSG_V1 END ──\n'
         '// ── TSG_V2_20261216 BEGIN ── TSG_V2 "Tigris 2" shares the TSG form; each id keeps\n'
         '// its own saved values (own LS key) and the form swaps them when the strategy\n'
         '// changes. TSG_V2 starts on its Edition 1 set (= backtest_tsg_runner\n'
         "// TSG_V2_BT_DEFAULTS); TSG_V1's fallbacks are the form's long-standing ones.\n"
         '// ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247): bank 35,000, CE buy cap 110, buy after the basket SL from 14:00.\n'
         '// ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the bank is entered PER LOT (bankPerLot: ₹3,500 = that 35,000 at\n'
         "// the Edition's 10 lots), as live's Settings field is; the runner multiplies by each day's SELL lots.\n"
         'const TSG2_LS_KEY = "scalp_backtest_tsg_v2";\n'
         'const TSG_FORM_DEFAULTS = {\n'
         '  TSG_V1: { entryTime: "09:16", exitTime: "15:25", mtmTarget: 5000, mtmSlPerLot: 3500, mtmSlBasis: "DAILY",\n'
         '    mtmCheck: "intrabar", hardMult: 1.05, ivSlPct: 0, ivSlDelta: 0, ivKeepHedge: false, minEntryIv: 0,\n'
         '    trailArm: 0, trailGb: 8000, legs: DEFAULT_TSG_LEGS, skewMult: 1.0, shortSkewMult: 1.0, bankPerLot: 0,\n'
         '    bankMode: "SAME", bankMax: 0, bankCutoff: "14:30", dteMult: "",\n'
         '    adjCe: 0, adjPe: 0, adjAfterIv: true, adjAfterSl: false, adjTrailArm: 0, adjTrailGb: 25, adjSlFrom: "",\n'
         '    ed2: { wingAway: 0, slExp: false, noon: false, noonTime: "12:00", noonMove: 0.25, noonCap: 120, noonStop: 40, noonBe: 50, noonCheck: "13:30", noonMin: 2000 } },   // ── TSG_V2_ED2_20261217 ──\n'
         '  TSG_V2: { entryTime: "09:16", exitTime: "15:29", mtmTarget: 0, mtmSlPerLot: 3500, mtmSlBasis: "DAILY",\n'
         '    mtmCheck: "intrabar", hardMult: 1.05, ivSlPct: 0, ivSlDelta: 4.5, ivKeepHedge: false, minEntryIv: 0.10,\n'
         '    trailArm: 0, trailGb: 0, skewMult: 1.0, shortSkewMult: 1.0, bankPerLot: 3500,\n'
         '    bankMode: "RESTRIKE", bankMax: 0, bankCutoff: "14:30", dteMult: "",\n'
         '    legs: [\n'
         '      { id: "L1", action: "SELL", opt_type: "CE", lots: 10, premium_max: 120 },\n'
         '      { id: "L2", action: "SELL", opt_type: "PE", lots: 10, premium_max: 120 },\n'
         '      { id: "L3", action: "BUY", opt_type: "CE", lots: 10, premium_max: 5 },\n'
         '      { id: "L4", action: "BUY", opt_type: "PE", lots: 10, premium_max: 5 },\n'
         '    ],\n'
         '    adjCe: 110, adjPe: 0, adjAfterIv: true, adjAfterSl: true, adjTrailArm: 75, adjTrailGb: 25, adjSlFrom: "14:00",\n'
         '    ed2: { wingAway: 3.5, slExp: true, noon: true, noonTime: "12:00", noonMove: 0.25, noonCap: 120, noonStop: 40, noonBe: 50, noonCheck: "13:30", noonMin: 2000 } },   // ── TSG_V2_ED2_20261217 ── Edition 2\n'
         '};\n'
         'const tsgLsKey = (sid) => (sid === "TSG_V2" ? TSG2_LS_KEY : TSG_LS_KEY);\n'
         '// ── TSG_V2_20261216 END ──\n'
         '\n'
         'export default function Backtest() {\n'
         '  const saved = loadParams() || {};\n'
         '  const icSaved = loadIcParams();\n'
         '  const tmaSaved = loadTmaParams();   // ── TMA_V1 ──\n'
         '  const tma2Saved = loadTma2Params();   // ── TMA_V2 ──\n'
         '  const vapSaved = loadVapParams();     // ── VAP_V1 ──\n'
         '  const vetSaved = loadVetParams();     // ── VET_V1 ──\n'
         '  const brkSaved = loadBrkParams();     // ── BRK_V1_UI_20260830 ──\n'
         '  const orbSaved = loadOrbParams();     // ── ORB_V1_UI_20260903 ──\n'
         '  const stfcSaved = loadStfcParams();   // ── STFC_OPT_20260913 ──\n'
         '  const emcSaved = loadEmcParams();     // ── EMC_V1_20261011 ──\n',
         '// ── STFC_OPT_20260913 END ──\n'
         '// ── IC3_BACKTEST_20261205 BEGIN ── IC_V3 ("Ionic"), backtest only. Own LS key.\n'
         'const IC3_LS_KEY = "scalp_backtest_ic3";\n'
         '// ── IC3_HEDGED_20261213 ── Edition 1 (IC_V3_Ionic_Bible_Ed1, 13 Dec 2026) is the default for a\n'
         '// fresh form; a saved form keeps its values and gets the four new rules OFF (0) so it means what it did.\n'
         'const IC3_EDITION1 = { entryTime: "09:18", checkTime: "14:30", expiryExitTime: "15:15", entryDays: 1,\n'
         '  ceCap: 85, ceLots: 10, ceSl: 100, peCap: 85, peLots: 10, peSl: 100, slMode: "pct",\n'
         '  wingMax: 4, lossBuf: 20, reentryDays: 2, trailPct: 80 };\n'
         'const IC3_DEFAULTS = { ...IC3_EDITION1 };\n'
         'const IC3_NEW_OFF = { wingMax: 0, lossBuf: 0, reentryDays: 0, trailPct: 0 };\n'
         'function loadIc3Params() {\n'
         '  try {\n'
         '    const saved = JSON.parse(localStorage.getItem(IC3_LS_KEY));\n'
         '    return saved ? { ...IC3_DEFAULTS, ...IC3_NEW_OFF, ...saved } : { ...IC3_DEFAULTS };\n'
         '  } catch { return { ...IC3_DEFAULTS }; }\n'
         '}\n'
         '// ── IC3_BACKTEST_20261205 END ──\n'
         '// ── ORB_V1_UI_20260903 BEGIN ── static ORB breakout (ORB_V1). Own LS key.\n'
         'const ORB_LS_KEY = "scalp_backtest_orb_v1";\n'
         'function loadOrbParams() {\n'
         '  try { return JSON.parse(localStorage.getItem(ORB_LS_KEY)) || {}; } catch { return {}; }\n'
         '}\n'
         '// ── ORB_V1_UI_20260903 END ──\n'
         '\n'
         '// ── TSG_V1 BEGIN ── time strangle + hedges: 4 legs at a fixed entry time,\n'
         '// combined-MTM ₹ target OR EOD exit. No per-leg SL/TP by design. Own LS key\n'
         '// (zero coupling with the shared saveParams effect), IC convention.\n'
         'const TSG_LS_KEY = "scalp_backtest_tsg_v1";\n'
         'const DEFAULT_TSG_LEGS = [\n'
         '  { id: "L1", action: "SELL", opt_type: "CE", lots: 1, premium_max: 85 },\n'
         '  { id: "L2", action: "SELL", opt_type: "PE", lots: 1, premium_max: 85 },\n'
         '  { id: "L3", action: "BUY", opt_type: "CE", lots: 1, premium_max: 5 },\n'
         '  { id: "L4", action: "BUY", opt_type: "PE", lots: 1, premium_max: 5 },\n'
         '];\n'
         'function loadTsgParams(key = TSG_LS_KEY) {\n'
         '  try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; }\n'
         '}\n'
         '// ── TSG_V1 END ──\n'
         '// ── TSG_V2_20261216 BEGIN ── TSG_V2 "Tigris 2" shares the TSG form; each id keeps\n'
         '// its own saved values (own LS key) and the form swaps them when the strategy\n'
         '// changes. TSG_V2 starts on its Edition 1 set (= backtest_tsg_runner\n'
         "// TSG_V2_BT_DEFAULTS); TSG_V1's fallbacks are the form's long-standing ones.\n"
         '// ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247): bank 35,000, CE buy cap 110, buy after the basket SL from 14:00.\n'
         '// ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the bank is entered PER LOT (bankPerLot: ₹3,500 = that 35,000 at\n'
         "// the Edition's 10 lots), as live's Settings field is; the runner multiplies by each day's SELL lots.\n"
         'const TSG2_LS_KEY = "scalp_backtest_tsg_v2";\n'
         'const TSG_FORM_DEFAULTS = {\n'
         '  TSG_V1: { entryTime: "09:16", exitTime: "15:25", mtmTarget: 5000, mtmSlPerLot: 3500, mtmSlBasis: "DAILY",\n'
         '    mtmCheck: "intrabar", hardMult: 1.05, ivSlPct: 0, ivSlDelta: 0, ivKeepHedge: false, minEntryIv: 0,\n'
         '    trailArm: 0, trailGb: 8000, legs: DEFAULT_TSG_LEGS, skewMult: 1.0, shortSkewMult: 1.0, bankPerLot: 0,\n'
         '    bankMode: "SAME", bankMax: 0, bankCutoff: "14:30", dteMult: "",\n'
         '    adjCe: 0, adjPe: 0, adjAfterIv: true, adjAfterSl: false, adjTrailArm: 0, adjTrailGb: 25, adjSlFrom: "",\n'
         '    ed2: { wingAway: 0, slExp: false, noon: false, noonTime: "12:00", noonMove: 0.25, noonCap: 120, noonStop: 40, noonBe: 50, noonCheck: "13:30", noonMin: 2000 } },   // ── TSG_V2_ED2_20261217 ──\n'
         '  TSG_V2: { entryTime: "09:16", exitTime: "15:29", mtmTarget: 0, mtmSlPerLot: 3500, mtmSlBasis: "DAILY",\n'
         '    mtmCheck: "intrabar", hardMult: 1.05, ivSlPct: 0, ivSlDelta: 4.5, ivKeepHedge: false, minEntryIv: 0.10,\n'
         '    trailArm: 0, trailGb: 0, skewMult: 1.0, shortSkewMult: 1.0, bankPerLot: 3500,\n'
         '    bankMode: "RESTRIKE", bankMax: 0, bankCutoff: "14:30", dteMult: "",\n'
         '    legs: [\n'
         '      { id: "L1", action: "SELL", opt_type: "CE", lots: 10, premium_max: 120 },\n'
         '      { id: "L2", action: "SELL", opt_type: "PE", lots: 10, premium_max: 120 },\n'
         '      { id: "L3", action: "BUY", opt_type: "CE", lots: 10, premium_max: 5 },\n'
         '      { id: "L4", action: "BUY", opt_type: "PE", lots: 10, premium_max: 5 },\n'
         '    ],\n'
         '    adjCe: 110, adjPe: 0, adjAfterIv: true, adjAfterSl: true, adjTrailArm: 75, adjTrailGb: 25, adjSlFrom: "14:00",\n'
         '    ed2: { wingAway: 3.5, slExp: true, noon: true, noonTime: "12:00", noonMove: 0.25, noonCap: 120, noonStop: 40, noonBe: 50, noonCheck: "13:30", noonMin: 2000 } },   // ── TSG_V2_ED2_20261217 ── Edition 2\n'
         '};\n'
         'const tsgLsKey = (sid) => (sid === "TSG_V2" ? TSG2_LS_KEY : TSG_LS_KEY);\n'
         '// ── TSG_V2_20261216 END ──\n'
         '\n'
         'export default function Backtest() {\n'
         '  const saved = loadParams() || {};\n'
         '  const icSaved = loadIcParams();\n'
         '  const tmaSaved = loadTmaParams();   // ── TMA_V1 ──\n'
         '  const tma2Saved = loadTma2Params();   // ── TMA_V2 ──\n'
         '  const vapSaved = loadVapParams();     // ── VAP_V1 ──\n'
         '  const vetSaved = loadVetParams();     // ── VET_V1 ──\n'
         '  const brkSaved = loadBrkParams();     // ── BRK_V1_UI_20260830 ──\n'
         '  const orbSaved = loadOrbParams();     // ── ORB_V1_UI_20260903 ──\n'
         '  const stfcSaved = loadStfcParams();   // ── STFC_OPT_20260913 ──\n'),
        ('  // ── EMC_V1_20261011 BEGIN ── EMA 9/21 spot cross → option EMA trigger ("Ember").\n'
         '  // Spot 5m EMA cross (candle close) arms a CE/PE picked by premium band; the\n'
         "  // option's own EMA pair buys it. Every field the runner reads lives here.\n",
         '  // ── EMBER_F_20270101 ── BEGIN: EMC_V1 "Ember", Edition F, one state object, the config itself (buildConfig dep: ember)\n'),
        ('  const [emcSpotTf, setEmcSpotTf] = useState(emcSaved.spotTf ?? 5);\n'
         '  const [emcOptTf, setEmcOptTf] = useState(emcSaved.optTf ?? 5);\n'
         '  const [emcFast, setEmcFast] = useState(emcSaved.fast ?? 7);   // ── EMC_FORM_EDE_20261215 ── Bible Ed E\n'
         '  const [emcSlow, setEmcSlow] = useState(emcSaved.slow ?? 20);\n'
         '  const [emcOptCheck, setEmcOptCheck] = useState(emcSaved.optCheck ?? "intrabar");\n'
         '  const [emcDir, setEmcDir] = useState(emcSaved.dir ?? "BOTH");\n'
         '  const [emcSelMin, setEmcSelMin] = useState(emcSaved.selMin ?? 150);\n'
         '  const [emcSelMax, setEmcSelMax] = useState(emcSaved.selMax ?? 200);\n'
         '  const [emcSelPick, setEmcSelPick] = useState(emcSaved.selPick ?? "highest");\n'
         '  const [emcFill, setEmcFill] = useState(emcSaved.fill ?? "next_open");\n'
         '  const [emcOptMinBars, setEmcOptMinBars] = useState(emcSaved.optMinBars ?? 0);\n'
         '  const [emcOptWarm, setEmcOptWarm] = useState(emcSaved.optWarm ?? 3);\n'
         '  const [emcSl, setEmcSl] = useState(emcSaved.sl ?? 31);\n'
         '  const [emcTp, setEmcTp] = useState(emcSaved.tp ?? 100);\n'
         '  const [emcTrailOn, setEmcTrailOn] = useState(emcSaved.trailOn ?? false);\n'
         '  const [emcTrailTrig, setEmcTrailTrig] = useState(emcSaved.trailTrig ?? 20);\n'
         '  const [emcTrailGap, setEmcTrailGap] = useState(emcSaved.trailGap ?? 15);\n'
         '  const [emcXover, setEmcXover] = useState(emcSaved.xover ?? true);\n'
         '  const [emcCutoff, setEmcCutoff] = useState(emcSaved.cutoff ?? "14:00");\n'
         '  const [emcEod, setEmcEod] = useState(emcSaved.eod ?? "15:15");\n'
         '  const [emcMaxDay, setEmcMaxDay] = useState(emcSaved.maxDay ?? 0);\n'
         '  const [emcMaxLoss, setEmcMaxLoss] = useState(emcSaved.maxLoss ?? 4);\n'
         '  const [emcLots, setEmcLots] = useState(emcSaved.lots ?? 1);\n'
         '  const [emcLotSize, setEmcLotSize] = useState(emcSaved.lotSize ?? 0);\n'
         '  const [emcSkipExpiry, setEmcSkipExpiry] = useState(emcSaved.skipExpiry ?? false);\n'
         '  const [emcDteMult, setEmcDteMult] = useState(emcSaved.dteMult ?? "");\n'
         '  const [emcGapCross, setEmcGapCross] = useState(emcSaved.gapCross ?? true);\n'
         '  const [emcSkipFrom, setEmcSkipFrom] = useState(emcSaved.skipFrom ?? "09:30");   // ── EMC_V1_BLACKOUT_20261011 ── arming blackout [from, to)\n'
         '  const [emcSkipTo, setEmcSkipTo] = useState(emcSaved.skipTo ?? "11:00");\n'
         '  const [emcCarry, setEmcCarry] = useState(emcSaved.carry ?? false);\n'
         '  // ── EMC_E_SEAL_20261212 ── Edition E rules (blank / off = the 2026-10-11 seal)\n'
         '  const [emcArmHyst, setEmcArmHyst] = useState(emcSaved.armHyst ?? 0.0075);\n'
         '  const [emcRearmTp, setEmcRearmTp] = useState(emcSaved.rearmTp ?? true);\n'
         '  const [emcBlkNoEntry, setEmcBlkNoEntry] = useState(emcSaved.blkNoEntry ?? true);\n'
         '  const [emcExpSl, setEmcExpSl] = useState(emcSaved.expSl ?? 18);\n'
         '  const [emcExpCutoff, setEmcExpCutoff] = useState(emcSaved.expCutoff ?? "13:15");\n'
         '  // ── EMC_SELL_20261012 ── leg action + optional protective wing (backtest only)\n'
         '  const [emcLeg, setEmcLeg] = useState(emcSaved.leg ?? "BUY");\n'
         '  const [emcHedgeOn, setEmcHedgeOn] = useState(emcSaved.hedgeOn ?? false);\n'
         '  const [emcHedgeMax, setEmcHedgeMax] = useState(emcSaved.hedgeMax ?? 5);\n'
         '  const [emcHedgeSynth, setEmcHedgeSynth] = useState(emcSaved.hedgeSynth ?? true);   // ── EMC_CARRY_20261012 ── backtest-only carry overnight   // ── EMC_V1_FIX1_20261011 ── count first-candle (overnight-gap) crosses\n'
         '  useEffect(() => {\n'
         '    try { localStorage.setItem(EMC_LS_KEY, JSON.stringify({ ed: "E", spotTf: emcSpotTf, optTf: emcOptTf, fast: emcFast, slow: emcSlow, optCheck: emcOptCheck, dir: emcDir, selMin: emcSelMin, selMax: emcSelMax, selPick: emcSelPick, fill: emcFill, optMinBars: emcOptMinBars, optWarm: emcOptWarm, sl: emcSl, tp: emcTp, trailOn: emcTrailOn, trailTrig: emcTrailTrig, trailGap: emcTrailGap, xover: emcXover, cutoff: emcCutoff, eod: emcEod, maxDay: emcMaxDay, maxLoss: emcMaxLoss, lots: emcLots, lotSize: emcLotSize, skipExpiry: emcSkipExpiry, dteMult: emcDteMult, gapCross: emcGapCross, skipFrom: emcSkipFrom, skipTo: emcSkipTo, carry: emcCarry, leg: emcLeg, hedgeOn: emcHedgeOn, hedgeMax: emcHedgeMax, hedgeSynth: emcHedgeSynth, armHyst: emcArmHyst, rearmTp: emcRearmTp, blkNoEntry: emcBlkNoEntry, expSl: emcExpSl, expCutoff: emcExpCutoff })); } catch { /* ignore */ }\n'
         '  }, [emcSpotTf, emcOptTf, emcFast, emcSlow, emcOptCheck, emcDir, emcSelMin, emcSelMax, emcSelPick, emcFill, emcOptMinBars, emcOptWarm, emcSl, emcTp, emcTrailOn, emcTrailTrig, emcTrailGap, emcXover, emcCutoff, emcEod, emcMaxDay, emcMaxLoss, emcLots, emcLotSize, emcSkipExpiry, emcDteMult, emcGapCross, emcSkipFrom, emcSkipTo, emcCarry, emcLeg, emcHedgeOn, emcHedgeMax, emcHedgeSynth, emcArmHyst, emcRearmTp, emcBlkNoEntry, emcExpSl, emcExpCutoff]);   // ── EMC_E_SEAL_20261212 ──   /* ── EMC_SELL_20261012 ── */   // ── EMC_V1_BLACKOUT_20261011 ── ── EMC_CARRY_20261012 ──   // ── EMC_V1_FIX1_20261011 ──\n'
         '  // ── EMC_V1_20261011 END ──\n',
         '  const [ember, setEmber] = useState(loadEmberForm);\n'
         '  useEffect(() => { saveEmberForm(ember); }, [ember]);\n'
         '  // ── EMBER_F_20270101 ── END\n'),
        ('    if (sid === "EMC_V1") {\n'
         '      // ── EMC_V1_20261011 ── sel_prem_min + ema_slow is the describeConfig /\n'
         '      // paramFormat detection key (no other Backtest config carries both).\n'
         '      return {\n'
         '        spot_tf: Number(emcSpotTf) || 5, opt_tf: Number(emcOptTf) || 5,\n'
         '        ema_fast: Number(emcFast) || 7, ema_slow: Number(emcSlow) || 20,   // ── EMC_FORM_EDE_20261215 ──\n'
         '        warmup_sessions: 5, opt_warmup_sessions: Number(emcOptWarm) || 0,\n'
         '        opt_min_bars: Number(emcOptMinBars) || 0, opt_check: emcOptCheck,\n'
         '        direction: emcDir,\n'
         '        first_candle_cross: !!emcGapCross,   // ── EMC_V1_FIX1_20261011 ──\n'
         '        arm_skip_from: (emcSkipFrom || "").trim(), arm_skip_to: (emcSkipTo || "").trim(),   // ── EMC_V1_BLACKOUT_20261011 ──\n'
         '        ...(emcCarry ? { carry_overnight: true } : {}),\n'
         '        // ── EMC_E_SEAL_20261212 ── Edition E keys only when set: saved seal configs stay byte-identical\n'
         '        ...(Number(emcArmHyst) > 0 ? { arm_hyst_pct: Number(emcArmHyst) } : {}),\n'
         '        ...(emcRearmTp ? { rearm_after_tp: true } : {}),\n'
         '        ...(emcBlkNoEntry ? { blackout_no_entry: true } : {}),\n'
         '        ...(Number(emcExpSl) > 0 ? { expiry_sl_pts: Number(emcExpSl) } : {}),\n'
         '        ...((emcExpCutoff || "").trim() ? { expiry_entry_cutoff: emcExpCutoff.trim() } : {}),\n'
         '        // ── EMC_SELL_20261012 ── keys only when SELL: saved BUY configs stay byte-identical\n'
         '        ...(emcLeg === "SELL" ? { leg_action: "SELL", ...(emcHedgeOn ? { hedge_enabled: true, hedge_max_premium: Number(emcHedgeMax) || 0,\n'
         '                                                                        hedge_synth_enabled: !!emcHedgeSynth } : {}) } : {}),   // ── EMC_CARRY_20261012 ── key only when ON: saved intraday configs stay byte-identical\n'
         '        sel_prem_min: Number(emcSelMin) || 0, sel_prem_max: Number(emcSelMax) || 0, sel_pick: emcSelPick,\n'
         '        fill_mode: emcFill,\n'
         '        sl_pts: Number(emcSl) || 0, tp_pts: Number(emcTp) || 0,\n'
         '        trail_on: !!emcTrailOn, trail_trigger_pts: Number(emcTrailTrig) || 0, trail_gap_pts: Number(emcTrailGap) || 0,\n'
         '        xover_exit: !!emcXover,\n'
         '        entry_cutoff: emcCutoff, eod_square_off: emcEod,\n'
         '        max_trades_per_day: Number(emcMaxDay) || 0, max_losses_per_day: Number(emcMaxLoss) || 0,\n'
         '        lots: Number(emcLots) || 1, lot_size: Number(emcLotSize) || 0,\n'
         '        skip_expiry_day: !!emcSkipExpiry,\n'
         '        dte_lot_mult: emcDteMult || "",\n'
         '      };\n'
         '    }\n',
         '    if (sid === "EMC_V1") return emberConfigOf(ember);   // ── EMBER_F_20270101 ──\n'),
        ('      snx,   // ── SNX_V1_20261228 ──\n'
         '      icNextOpenTime, icExpiryExitTime, icAdjustOn, icAdjustDelay, icAdjust, icAdjustOnly,   // ── IC_V2 ──\n'
         '      icWorkers, icMinEntryIv, icShortTpSkipExp, icAdjFill, icExpiryContract, icHedgeFlat, icOpenDrop, icSecond, icRsi,   // ── IC4_ICEFIELD_20261211 ──  ── IC2_HEDGE_FLAT_20261117 ── ── IC2_EXPIRY_NEXT_20261103 ── ── IC_PARALLEL / IC_MIN_ENTRY_IV / IC2_SHORT_TP_SKIP_EXP_20261015 / IC_ADJ_FILL_OPEN_20261101 ── stale-closure rule: buildConfig reads them, so they land here\n'
         '      tsgAdjCe, tsgAdjPe, tsgAdjAfterIv, tsgAdjAfterSl, tsgAdjTrailArm, tsgAdjTrailGb, tsgAdjSlFrom, tsgEd2,   // ── TSG_V2_20261216 ── stale-closure rule ── TSG_V2_ED11_20261216 ── ── TSG_V2_ED2_20261217 ──\n'
         '      tsgBankLot, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult,   // ── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ── stale-closure rule\n'
         '      tsgEntryTime, tsgExitTime, tsgMtmTarget, tsgMtmSlLot, tsgMtmSlBasis, tsgMtmCheck, tsgHardMult, tsgIvSlPct, tsgIvSlDelta, tsgIvKeepHedge, tsgMinEntryIv, tsgTrailArm, tsgTrailGb, tsgWorkers, tsgLegs, tsgSkewMult, tsgShortSkewMult,   // ── TSG_V1 / TSG_MTM_SL / TSG_MTM_BASIS_20260821 / TSG_IV_SL(+DELTA) / TSG_IV12 / TSG_IV13 / TSG_TRAIL / TSG_PARALLEL ──\n'
         '      tmaTradeMode, tmaMtmCut, tmaSessStart, tmaWarmupDays, tmaSessEnd, tmaExitTime, tmaSell, tmaBuy, tmaMaxDay, tmaWingMode, tmaSlUnit, tmaTpUnit,   // ── TMA_V1 / TMA1_WARMUP_CFG ──\n'
         '      tma2Mode, tma2Xover, tma2XoverRef, tma2RefCustom, tma2MaxExt, tma2MinExt, tma2SlopeGate, tma2StreakK, tma2CdDays, tma2MaxLoss, tma2SlipPts, tma2SlipPct, tma2EntryFill, tma2DteMult, tma2TradeMode, tma2MtmCut, tma2Rules, tma2Kick, tma2Gap, tma2SessStart, tma2SessEnd, tma2ExitTime, tma2Main, tma2Hedge, tma2MaxDay, tma2WingMode, tma2SlUnit, tma2TpUnit,   // ── TMA_V2 ── ── TMA2_EXPIRY_GAP_20261227 ──\n'
         '      vapMode, vapSigPrem, vapMinPrem, vapSelTime, vapBothSides, vapArmFirst, vapBuffer, vapSlMode, vapSlPct, vapAtrPeriod, vapAtrMult, vapMaxSl, vapTpMode, vapRr, vapTpPct, vapSessStart, vapSessEnd, vapExitTime, vapMain, vapHedge, vapMaxDay, vapWingMode, vapGrace, vapGraceDis,\n'
         '      vapEmaPeriod, vapEmaBasis, vapVolMult, vapVolLookback,\n'
         '      vetTf, vetEma1, vetEma2, vetTrendLen, vetRangeLen, vetDir, vetWarmup, vetStartState, vetUnderlying, vetLotSize, vetLots, vetLegAction, vetHedgeMax, vetStrikeSel, vetAtmOffset, vetAtmOffsetPct, vetPremPctMin, vetPremPctMax, vetMaxDte, vetPremMin, vetPremMax, vetMinVol, vetRollover, vetRollTime, vetMinDte, vetSlPct, vetTpPct, vetEodSquare, vetExitTime, vetEntryCutoff, vetMaxTrades, vetDayCap, vetReenterForced, vetReenterSltp, vetDteMult, vetAtmOffsetDte,   // ── VET_DTE_LOTS_20261005 ── stale-closure rule · ── VET_STRIKE_DTE_20261210 ──\n'
         '      vetFlipGuard, vetFlipStart, vetFlipEnd,   // ── VET_FLIP_GUARD_20261207 ──\n'
         '    // ── STOCK_SCREENER_UI_20260828 ── buildConfig reads these, so they land\n'
         '    // in the dep array in the SAME commit (stale-closure rule).\n'
         '    vetScrOn, vetScrEmaFast, vetScrEmaSlow, vetScrSmaTrend, vetScrVolSma, vetScrMinVolume, vetScrWindow,   // ── VET_V1 ── stale-closure rule: buildConfig reads them, so they land here in the SAME commit\n'
         '    // ── BRK_V1_UI_20260830 ── STALE-CLOSURE RULE: buildConfig reads every one of these.\n'
         '    brkSelTime, brkSelBelow, brkSelMin, brkBreak, brkSustain, brkFirst, brkLast, brkBoth, brkSl, brkTp, brkFb, brkFbMin, brkS2, brkS2Sel, brkS2First, brkS2Last, brkS2Flat, brkS2Loss, brkEod, brkLots, brkLotSize, brkSkipExpiry, brkDteMult,   // ── DTE_LOT_MULT_20260911 ──\n'
         '    orbOrbMin, orbTrigger, orbPremMax, orbPremMin, orbTargetMode, orbTargetVal, orbSlMode, orbSlPts, orbSlFill, orbSlTrig, orbSlDistMode, orbPremSlMode, orbPremSlVal, orbBlockTime, orbMaxDay, orbMaxSide, orbEod, orbLots, orbLotSize, orbSkipExpiry, orbDteMult,   // ── DTE_LOT_MULT_20260911 / ORB_V1_UI_20260903 ── STALE-CLOSURE RULE: buildConfig reads every one of these.\n'
         '    stfcTf, stfcLen, stfcMult, stfcDir, stfcOffset, stfcPremMin, stfcPremMax, stfcBasis, stfcSlTrig, stfcSlFill, stfcTpFill, stfcSlMode, stfcSlVal, stfcTpMode, stfcTpVal, stfcExitMode, stfcHold, stfcBlockTime, stfcEod, stfcMaxDay, stfcLots, stfcLotSize, stfcSkipExpiry, stfcDteMult,   // ── STFC_OPT_20260913 / STFC_SPOT_20260913 ── STALE-CLOSURE RULE: buildConfig reads every one of these.\n'
         '    emcSpotTf, emcOptTf, emcFast, emcSlow, emcOptCheck, emcDir, emcSelMin, emcSelMax, emcSelPick, emcFill, emcOptMinBars, emcOptWarm, emcSl, emcTp, emcTrailOn, emcTrailTrig, emcTrailGap, emcXover, emcCutoff, emcEod, emcMaxDay, emcMaxLoss, emcLots, emcLotSize, emcSkipExpiry, emcDteMult, emcGapCross, emcSkipFrom, emcSkipTo, emcCarry, emcLeg, emcHedgeOn, emcHedgeMax, emcHedgeSynth, emcArmHyst, emcRearmTp, emcBlkNoEntry, emcExpSl, emcExpCutoff,   /* ── EMC_SELL_20261012 ── ── EMC_E_SEAL_20261212 ── */   // ── EMC_V1_20261011 / EMC_V1_FIX1_20261011 / EMC_V1_BLACKOUT_20261011 / EMC_CARRY_20261012 ── STALE-CLOSURE RULE: buildConfig reads every one of these.\n',
         '      snx,   // ── SNX_V1_20261228 ──\n'
         '      ember,   // ── EMBER_F_20270101 ──\n'
         '      icNextOpenTime, icExpiryExitTime, icAdjustOn, icAdjustDelay, icAdjust, icAdjustOnly,   // ── IC_V2 ──\n'
         '      icWorkers, icMinEntryIv, icShortTpSkipExp, icAdjFill, icExpiryContract, icHedgeFlat, icOpenDrop, icSecond, icRsi,   // ── IC4_ICEFIELD_20261211 ──  ── IC2_HEDGE_FLAT_20261117 ── ── IC2_EXPIRY_NEXT_20261103 ── ── IC_PARALLEL / IC_MIN_ENTRY_IV / IC2_SHORT_TP_SKIP_EXP_20261015 / IC_ADJ_FILL_OPEN_20261101 ── stale-closure rule: buildConfig reads them, so they land here\n'
         '      tsgAdjCe, tsgAdjPe, tsgAdjAfterIv, tsgAdjAfterSl, tsgAdjTrailArm, tsgAdjTrailGb, tsgAdjSlFrom, tsgEd2,   // ── TSG_V2_20261216 ── stale-closure rule ── TSG_V2_ED11_20261216 ── ── TSG_V2_ED2_20261217 ──\n'
         '      tsgBankLot, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult,   // ── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ── stale-closure rule\n'
         '      tsgEntryTime, tsgExitTime, tsgMtmTarget, tsgMtmSlLot, tsgMtmSlBasis, tsgMtmCheck, tsgHardMult, tsgIvSlPct, tsgIvSlDelta, tsgIvKeepHedge, tsgMinEntryIv, tsgTrailArm, tsgTrailGb, tsgWorkers, tsgLegs, tsgSkewMult, tsgShortSkewMult,   // ── TSG_V1 / TSG_MTM_SL / TSG_MTM_BASIS_20260821 / TSG_IV_SL(+DELTA) / TSG_IV12 / TSG_IV13 / TSG_TRAIL / TSG_PARALLEL ──\n'
         '      tmaTradeMode, tmaMtmCut, tmaSessStart, tmaWarmupDays, tmaSessEnd, tmaExitTime, tmaSell, tmaBuy, tmaMaxDay, tmaWingMode, tmaSlUnit, tmaTpUnit,   // ── TMA_V1 / TMA1_WARMUP_CFG ──\n'
         '      tma2Mode, tma2Xover, tma2XoverRef, tma2RefCustom, tma2MaxExt, tma2MinExt, tma2SlopeGate, tma2StreakK, tma2CdDays, tma2MaxLoss, tma2SlipPts, tma2SlipPct, tma2EntryFill, tma2DteMult, tma2TradeMode, tma2MtmCut, tma2Rules, tma2Kick, tma2Gap, tma2SessStart, tma2SessEnd, tma2ExitTime, tma2Main, tma2Hedge, tma2MaxDay, tma2WingMode, tma2SlUnit, tma2TpUnit,   // ── TMA_V2 ── ── TMA2_EXPIRY_GAP_20261227 ──\n'
         '      vapMode, vapSigPrem, vapMinPrem, vapSelTime, vapBothSides, vapArmFirst, vapBuffer, vapSlMode, vapSlPct, vapAtrPeriod, vapAtrMult, vapMaxSl, vapTpMode, vapRr, vapTpPct, vapSessStart, vapSessEnd, vapExitTime, vapMain, vapHedge, vapMaxDay, vapWingMode, vapGrace, vapGraceDis,\n'
         '      vapEmaPeriod, vapEmaBasis, vapVolMult, vapVolLookback,\n'
         '      vetTf, vetEma1, vetEma2, vetTrendLen, vetRangeLen, vetDir, vetWarmup, vetStartState, vetUnderlying, vetLotSize, vetLots, vetLegAction, vetHedgeMax, vetStrikeSel, vetAtmOffset, vetAtmOffsetPct, vetPremPctMin, vetPremPctMax, vetMaxDte, vetPremMin, vetPremMax, vetMinVol, vetRollover, vetRollTime, vetMinDte, vetSlPct, vetTpPct, vetEodSquare, vetExitTime, vetEntryCutoff, vetMaxTrades, vetDayCap, vetReenterForced, vetReenterSltp, vetDteMult, vetAtmOffsetDte,   // ── VET_DTE_LOTS_20261005 ── stale-closure rule · ── VET_STRIKE_DTE_20261210 ──\n'
         '      vetFlipGuard, vetFlipStart, vetFlipEnd,   // ── VET_FLIP_GUARD_20261207 ──\n'
         '    // ── STOCK_SCREENER_UI_20260828 ── buildConfig reads these, so they land\n'
         '    // in the dep array in the SAME commit (stale-closure rule).\n'
         '    vetScrOn, vetScrEmaFast, vetScrEmaSlow, vetScrSmaTrend, vetScrVolSma, vetScrMinVolume, vetScrWindow,   // ── VET_V1 ── stale-closure rule: buildConfig reads them, so they land here in the SAME commit\n'
         '    // ── BRK_V1_UI_20260830 ── STALE-CLOSURE RULE: buildConfig reads every one of these.\n'
         '    brkSelTime, brkSelBelow, brkSelMin, brkBreak, brkSustain, brkFirst, brkLast, brkBoth, brkSl, brkTp, brkFb, brkFbMin, brkS2, brkS2Sel, brkS2First, brkS2Last, brkS2Flat, brkS2Loss, brkEod, brkLots, brkLotSize, brkSkipExpiry, brkDteMult,   // ── DTE_LOT_MULT_20260911 ──\n'
         '    orbOrbMin, orbTrigger, orbPremMax, orbPremMin, orbTargetMode, orbTargetVal, orbSlMode, orbSlPts, orbSlFill, orbSlTrig, orbSlDistMode, orbPremSlMode, orbPremSlVal, orbBlockTime, orbMaxDay, orbMaxSide, orbEod, orbLots, orbLotSize, orbSkipExpiry, orbDteMult,   // ── DTE_LOT_MULT_20260911 / ORB_V1_UI_20260903 ── STALE-CLOSURE RULE: buildConfig reads every one of these.\n'
         '    stfcTf, stfcLen, stfcMult, stfcDir, stfcOffset, stfcPremMin, stfcPremMax, stfcBasis, stfcSlTrig, stfcSlFill, stfcTpFill, stfcSlMode, stfcSlVal, stfcTpMode, stfcTpVal, stfcExitMode, stfcHold, stfcBlockTime, stfcEod, stfcMaxDay, stfcLots, stfcLotSize, stfcSkipExpiry, stfcDteMult,   // ── STFC_OPT_20260913 / STFC_SPOT_20260913 ── STALE-CLOSURE RULE: buildConfig reads every one of these.\n'),
        ('    if (sid === "BB_V3" || sid === "SNX_V1") return base;   // ── BB3_BACKTEST_20261226 ── ── SNX_V1_20261228 ── fixed lots: Beacon and Sphinx take no lot compounding\n',
         '    if (sid === "BB_V3" || sid === "SNX_V1") return base;   // ── BB3_BACKTEST_20261226 ── ── SNX_V1_20261228 ── fixed lots: Beacon and Sphinx take no lot compounding\n'
         '    if (sid === "EMC_V1") return base;   // ── EMBER_F_20270101 ── the same for Ember\n'),
        ('            : isEMC   /* ── EMC_V1_20261011 ── */\n'
         '            ? `EMC_V1${emcLeg === "SELL" ? ` · SELL ${emcHedgeOn ? `+ wing ≤₹${emcHedgeMax}` : "(naked)"} — up sells PE, down sells CE` : ""} · NIFTY spot ${emcSpotTf}m EMA${emcFast}/${emcSlow} cross (candle close) → weekly ${emcDir === "BOTH" ? "CE/PE" : emcDir} ₹${emcSelMin}–₹${emcSelMax} (${emcSelPick}) → bought on its own ${emcOptTf}m EMA${emcFast}/${emcSlow} alignment (${emcOptCheck === "intrabar" ? "intrabar" : "candle close"}) · SL ${Number(emcSl) > 0 ? emcSl : "off"} / TP ${Number(emcTp) > 0 ? emcTp : "off"} pts${emcTrailOn ? ` · trail ${emcTrailGap}` : ""}${emcXover ? " · opposite-cross exit" : ""}${emcGapCross ? "" : " · gap crosses ignored"}${emcSkipFrom && emcSkipTo ? ` · no arming ${emcSkipFrom}–${emcSkipTo}` : ""} · entries < ${emcCutoff} · ${emcCarry ? "carry overnight (EOD only on expiry day)" : `EOD ${emcEod}`}`\n',
         '            : isEMC   /* ── EMBER_F_20270101 ── */\n'
         '            ? `EMC_V1 · EDITION F · NIFTY${ember.sensex_expiry_on ? ", AND SENSEX ON ITS EXPIRY DAY" : ""} · WEEKLY OPTIONS BOUGHT · ${emberWaysOn(ember) ? `One trade at a time: ${emberWaysOn(ember)}` : "All five ways in are off"}. Last signal ${ember.last_signal}, sold by ${ember.out}.`\n'),
        ('          { id: "EMC_V1", label: "EMC V1", sub: "EMA 7/20 spot→option" },   // ── EMC_FORM_EDE_20261215 ──   // ── EMC_V1_20261011 ──\n',
         '          { id: "EMC_V1", label: "EMC V1", sub: "NIFTY + Sensex expiry, against the crowd" },   // ── EMBER_F_20270101 ──\n'),
        ('            /* ── STFC_OPT_20260913 END ── */\n'
         '          )}\n'
         '          {isEMC && (\n'
         '            /* ── EMC_V1_20261011 BEGIN ── EMA 9/21 spot cross → option EMA trigger.\n'
         '               Shared premium/RR/session/lots fields are HIDDEN for EMC —\n'
         '               everything the runner reads is defined here. */\n'
         '            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>\n'
         '              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>SIGNAL — NIFTY SPOT CROSS, THEN THE OPTION\'S OWN CROSS</div>\n'
         '              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>\n'
         '                <Field label="Spot tf (min)"><input type="number" min="1" max="60" style={inputStyle} value={emcSpotTf} onChange={(e) => setEmcSpotTf(Number(e.target.value))} title="NIFTY SPOT 1m resampled on the 09:15 grid (TradingView NSE buckets). The EMA cross is read on the CLOSE of these candles. The spot EMAs run continuously across days, like a chart." /></Field>\n'
         '                <Field label="Option tf (min)"><input type="number" min="1" max="60" style={inputStyle} value={emcOptTf} onChange={(e) => setEmcOptTf(Number(e.target.value))} title="Candle size of the selected option\'s own chart, on which its EMA pair is computed." /></Field>\n'
         '                <Field label="EMA fast"><input type="number" min="1" max="199" style={inputStyle} value={emcFast} onChange={(e) => setEmcFast(Number(e.target.value))} title="Pine ta.ema (SMA seed) — same on spot and option." /></Field>\n'
         '                <Field label="EMA slow"><input type="number" min="2" max="200" style={inputStyle} value={emcSlow} onChange={(e) => setEmcSlow(Number(e.target.value))} /></Field>\n'
         '                <Field label="Option trigger">\n'
         '                  <select style={inputStyle} value={emcOptCheck} onChange={(e) => setEmcOptCheck(e.target.value)} title="intrabar = checked at every 1m close with the forming option candle at its latest price (what a live chart shows mid-candle) — your spec. candle close = only on closed option candles (comparison mode).">\n'
         '                    <option value="intrabar">intrabar (every 1m)</option><option value="bar_close">option candle close</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="Direction">\n'
         '                  <select style={inputStyle} value={emcDir} onChange={(e) => setEmcDir(e.target.value)} title="CE = only bullish spot crosses; PE = only bearish.">\n'
         '                    <option value="BOTH">both</option><option value="CE">bullish only (up cross)</option><option value="PE">bearish only (down cross)</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                {/* ── EMC_V1_FIX1_20261011 ── overnight-gap crosses */}\n'
         '                <Field label="First-candle (gap) cross">\n'
         '                  <select style={inputStyle} value={emcGapCross ? "1" : "0"} onChange={(e) => setEmcGapCross(e.target.value === "1")} title="The spot EMAs run continuously across days, so the 09:15 candle\'s cross is measured against YESTERDAY\'s last candle — it is made by the overnight gap. count = TradingView-faithful (a gap cross arms a setup). ignore = a gap cross arms nothing; the next intraday cross does. gap_crosses / gap_crosses_ignored in the diag count them.">\n'
         '                    <option value="1">count</option><option value="0">ignore</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '              </div>\n'
         "              {/* ── EMC_SELL_20261012 ── leg action (VET V1's field) + optional protective wing — backtest only */}\n"
         '              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>LEG ACTION (BACKTEST ONLY)</div>\n'
         '              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>\n'
         '                <Field label="Leg action">\n'
         '                  <select style={inputStyle} value={emcLeg} onChange={(e) => setEmcLeg(e.target.value)} title="BUY = an up cross buys the CE, a down cross buys the PE (the sealed strategy). SELL = the same signal expressed by SELLING the opposite option: an up cross sells the PE, a down cross sells the CE. Band / pick apply to the sold contract; it triggers when the sold option\'s own EMA fast is BELOW slow (its premium falling); SL is above and TP below the entry premium; the opposite spot cross still buys it back. Paper/live refuse SELL for now.">\n'
         '                    <option value="BUY">BUY (up → CE, down → PE)</option><option value="SELL">SELL (up → sell PE, down → sell CE)</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="Hedge wing (SELL only)">\n'
         '                  <select style={inputStyle} value={emcHedgeOn ? "1" : "0"} disabled={emcLeg !== "SELL"} onChange={(e) => setEmcHedgeOn(e.target.value === "1")} title="VET V1\'s rule: with every short, BUY a protective option of the same type and expiry — the DEAREST one at or under the cap below. No wing available → no trade. One row per position carrying the pair\'s P&L; wing economics in the diag (hedge_cost_total).">\n'
         '                    <option value="0">off (naked)</option><option value="1">on</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="Wing max ₹"><input type="number" min="0.05" step="0.5" style={inputStyle} value={emcHedgeMax} disabled={emcLeg !== "SELL" || !emcHedgeOn} onChange={(e) => setEmcHedgeMax(Number(e.target.value))} title="Premium cap for the protective wing; the dearest contract at or under it is bought (closest strike that fits the budget). Must stay below the sold band." /></Field>\n'
         '                <Field label="Model-priced wing fallback">\n'
         '                  <select style={inputStyle} value={emcHedgeSynth ? "1" : "0"} disabled={emcLeg !== "SELL" || !emcHedgeOn} onChange={(e) => setEmcHedgeSynth(e.target.value === "1")} title="A cheap wing is exactly the contract that stops printing. on = when no real print fits the cap, price one with the IC/VET synthetic primitives (rows flagged synthetic; diag hedge_synth_pnl_gross shows the model-attributed share). off = no real wing → no trade.">\n'
         '                    <option value="1">on (IC / VET convention)</option><option value="0">off (real prints only)</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '              </div>\n'
         '              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>CONTRACT SELECTION &amp; FILL</div>\n'
         '              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>\n'
         '                <Field label="Premium min ₹"><input type="number" min="0" style={inputStyle} value={emcSelMin} onChange={(e) => setEmcSelMin(Number(e.target.value))} title="At the spot-cross candle close every CE (up) / PE (down) of the current weekly expiry is priced at its 1m close. Band is inclusive." /></Field>\n'
         '                <Field label="Premium max ₹"><input type="number" min="1" style={inputStyle} value={emcSelMax} onChange={(e) => setEmcSelMax(Number(e.target.value))} /></Field>\n'
         '                <Field label="When several qualify">\n'
         '                  <select style={inputStyle} value={emcSelPick} onChange={(e) => setEmcSelPick(e.target.value)} title="highest = your spec. Ties go to the strike nearer spot. The picked contract is FIXED until it fills, is replaced by the opposite cross, or expires.">\n'
         '                    <option value="highest">highest premium</option><option value="lowest">lowest premium</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="Fill">\n'
         '                  <select style={inputStyle} value={emcFill} onChange={(e) => setEmcFill(e.target.value)} title="next 1m open = the trigger is seen at a 1m close and the order fills at the next minute\'s open (latency-honest default). 1m close = fill at the triggering minute\'s close. Applies to entries AND spot-cross exits.">\n'
         '                    <option value="next_open">next 1m open</option><option value="close">trigger 1m close</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="Option min bars (0 = slow)"><input type="number" min="0" max="400" style={inputStyle} value={emcOptMinBars} onChange={(e) => setEmcOptMinBars(Number(e.target.value))} title="The option EMA is \'not ready\' (keep waiting, no entry) until the contract has this many option candles of history. 0 = the slow EMA period. On the first day of a weekly cycle the corpus usually has no earlier data for the new contract — see setups_expired_unready in the diag." /></Field>\n'
         '                <Field label="Option warm-up sessions"><input type="number" min="0" max="10" style={inputStyle} value={emcOptWarm} onChange={(e) => setEmcOptWarm(Number(e.target.value))} title="Earlier sessions of the selected contract loaded to warm its EMAs (whatever the corpus holds for that symbol)." /></Field>\n'
         '              </div>\n'
         '              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>EXITS (OPTION PREMIUM POINTS)</div>\n'
         '              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>\n'
         '                <Field label="SL pts (0 = off)"><input type="number" min="0" step="0.5" style={inputStyle} value={emcSl} onChange={(e) => setEmcSl(Number(e.target.value))} title="Entry premium − this. Checked every minute BEFORE the target; a touch books AT the level, a candle opening through it books the open." /></Field>\n'
         '                <Field label="TP pts (0 = off)"><input type="number" min="0" step="0.5" style={inputStyle} value={emcTp} onChange={(e) => setEmcTp(Number(e.target.value))} title="Entry premium + this. Books AT the level (open if gapped through)." /></Field>\n'
         '                <Field label="Trailing SL">\n'
         '                  <select style={inputStyle} value={emcTrailOn ? "1" : "0"} onChange={(e) => setEmcTrailOn(e.target.value === "1")} title="Once the premium has gained \'trigger\' points, the stop trails \'gap\' points below the highest premium since entry (never below the fixed SL). The peak used is through the PREVIOUS minute — no same-candle high-then-low assumption.">\n'
         '                    <option value="0">off</option><option value="1">on</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="Trail trigger pts"><input type="number" min="0" step="0.5" style={inputStyle} value={emcTrailTrig} disabled={!emcTrailOn} onChange={(e) => setEmcTrailTrig(Number(e.target.value))} title="Gain that arms the trail. 0 = trails from entry." /></Field>\n'
         '                <Field label="Trail gap pts"><input type="number" min="0.5" step="0.5" style={inputStyle} value={emcTrailGap} disabled={!emcTrailOn} onChange={(e) => setEmcTrailGap(Number(e.target.value))} /></Field>\n'
         '                <Field label="Exit on opposite spot cross">\n'
         '                  <select style={inputStyle} value={emcXover ? "1" : "0"} onChange={(e) => setEmcXover(e.target.value === "1")} title="Your spec: a CE exits when spot EMA fast crosses BELOW slow (candle close), a PE when it crosses above — and the opposite side is armed in the same minute. \'no\' = SL/TP/EOD only (comparison mode).">\n'
         '                    <option value="1">yes</option><option value="0">no (SL/TP/EOD only)</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                {/* ── EMC_CARRY_20261012 ── backtest only */}\n'
         '                <Field label="Carry to next day (backtest only)">\n'
         '                  <select style={inputStyle} value={emcCarry ? "1" : "0"} onChange={(e) => setEmcCarry(e.target.value === "1")} title="yes = a position still open at the square-off is NOT sold — it is carried to the next session (managed until 15:29, then from the next open: SL / TP — a gap through a level books the open — and the opposite spot cross). On its contract\'s EXPIRY day it exits at the square-off as usual. A carried position keeps its entry-day lots and counts toward the losing-trade cap of the day it closes. Paper/live refuse this setting for now.">\n'
         '                    <option value="0">no (flat every day)</option><option value="1">yes — exit at EOD only on expiry day</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '              </div>\n'
         '              {/* ── EMC_E_SEAL_20261212 BEGIN ── Edition E rules */}\n'
         '              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>EDITION E (12 DEC 2026)</div>\n'
         '              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap", alignItems: "flex-end" }}>\n'
         '                <Field label="Arm delay % (0 = off)"><input type="number" min="0" max="1" step="0.0025" style={inputStyle} value={emcArmHyst} onChange={(e) => setEmcArmHyst(Number(e.target.value))} title="A spot cross ARMS a setup only once EMA fast is this % of EMA slow past EMA slow (Edition E: 0.0075 — about 2 NIFTY points). The plain cross still exits an opposite position. 0 = the plain cross arms (the 2026-10-11 seal)." /></Field>\n'
         '                <Field label="After a target">\n'
         '                  <select style={inputStyle} value={emcRearmTp ? "1" : "0"} onChange={(e) => setEmcRearmTp(e.target.value === "1")} title="re-arm = after a TP exit, arm the SAME side again at the next allowed minute (outside the blackout, entries open), with a fresh band pick; an arming cross first cancels it (Edition E). wait = wait for the next spot cross (the seal).">\n'
         '                    <option value="0">wait for the next cross (seal)</option><option value="1">re-arm the same side (Edition E)</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="Expiry-day SL pts (0 = same)"><input type="number" min="0" step="0.5" style={inputStyle} value={emcExpSl} onChange={(e) => setEmcExpSl(Number(e.target.value))} title="Stop on the contract\'s expiry day (Edition E: 18). 0 = the normal SL." /></Field>\n'
         '                <Field label="Expiry-day no entries from"><input type="text" style={inputStyle} value={emcExpCutoff} placeholder="13:15" onChange={(e) => setEmcExpCutoff(e.target.value)} title="HH:MM entry cutoff on expiry day (Edition E: 13:15). Blank = the normal cutoff." /></Field>\n'
         '                <button type="button" style={{ ...inputStyle, cursor: "pointer", width: "auto" }} title="Fill the whole form with Edition E: EMA 7/20, ₹150–200 highest, SL 31 / TP 100, cutoff 14:00, square-off 15:15, 4 losing trades, no arming 09:30–11:00 and no entries inside it, arm delay 0.0075 %, re-arm after TP, expiry day SL 18 and no entries from 13:15. Lots are kept."\n'
         '                        onClick={() => { setEmcSpotTf(5); setEmcOptTf(5); setEmcFast(7); setEmcSlow(20); setEmcOptCheck("intrabar"); setEmcDir("BOTH"); setEmcSelMin(150); setEmcSelMax(200); setEmcSelPick("highest"); setEmcFill("next_open"); setEmcOptMinBars(0); setEmcOptWarm(3); setEmcSl(31); setEmcTp(100); setEmcTrailOn(false); setEmcXover(true); setEmcCutoff("14:00"); setEmcEod("15:15"); setEmcMaxDay(0); setEmcMaxLoss(4); setEmcSkipExpiry(false); setEmcGapCross(true); setEmcSkipFrom("09:30"); setEmcSkipTo("11:00"); setEmcCarry(false); setEmcLeg("BUY"); setEmcHedgeOn(false); setEmcBlkNoEntry(true); setEmcArmHyst(0.0075); setEmcRearmTp(true); setEmcExpSl(18); setEmcExpCutoff("13:15"); }}>Edition E</button>\n'
         '              </div>\n'
         '              {/* ── EMC_E_SEAL_20261212 END ── */}\n'
         '              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>SESSION &amp; DAILY LIMITS</div>\n'
         '              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>\n'
         '                <Field label="No new entries from"><input type="text" style={inputStyle} value={emcCutoff} onChange={(e) => setEmcCutoff(e.target.value)} title="HH:MM. The last possible entry is on the minute before (14:29 close for 14:30). A pending setup expires here." /></Field>\n'
         '                <Field label="Square-off at"><input type="text" style={inputStyle} value={emcEod} onChange={(e) => setEmcEod(e.target.value)} title="HH:MM, ≤ 15:29. Open positions are sold at this minute\'s option open." /></Field>\n'
         '                {/* ── EMC_V1_BLACKOUT_20261011 ── arming blackout */}\n'
         '                <Field label="No arming from (blank = off)"><input type="text" style={inputStyle} value={emcSkipFrom} placeholder="09:30" onChange={(e) => setEmcSkipFrom(e.target.value)} title="Arming blackout [from, to), HH:MM. A spot cross whose candle closes on a minute inside the window arms NO setup (it still exits an opposite position and cancels a pending setup). Matches the \'arm\' time in the trade condition: 09:30–10:00 skips arms 09:30…09:59. Leave both blank for off." /></Field>\n'
         '                <Field label="…to (exclusive)"><input type="text" style={inputStyle} value={emcSkipTo} placeholder="10:00" onChange={(e) => setEmcSkipTo(e.target.value)} /></Field>\n'
         '                {/* ── EMC_E_SEAL_20261212 ── Edition E */}\n'
         '                <Field label="Entries in the blackout">\n'
         '                  <select style={inputStyle} value={emcBlkNoEntry ? "1" : "0"} onChange={(e) => setEmcBlkNoEntry(e.target.value === "1")} title="none = a setup armed BEFORE the blackout whose option aligns inside it is dropped (Edition E). allowed = it may still enter inside the window (the 2026-10-11 seal).">\n'
         '                    <option value="0">allowed (seal)</option><option value="1">none (Edition E)</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="Max trades/day (0 = ∞)"><input type="number" min="0" style={inputStyle} value={emcMaxDay} onChange={(e) => setEmcMaxDay(Number(e.target.value))} /></Field>\n'
         '                <Field label="Max losing trades/day (0 = ∞)"><input type="number" min="0" style={inputStyle} value={emcMaxLoss} onChange={(e) => setEmcMaxLoss(Number(e.target.value))} title="A losing trade = net of charges < 0. Reaching the cap stops new entries for the day; an open position is still managed to its exit." /></Field>\n'
         '                <Field label="Lots"><input type="number" min="1" style={inputStyle} value={emcLots} onChange={(e) => setEmcLots(Number(e.target.value))} /></Field>\n'
         '                <Field label="Lot size (0 = index)"><input type="number" min="0" style={inputStyle} value={emcLotSize} onChange={(e) => setEmcLotSize(Number(e.target.value))} /></Field>\n'
         '                <Field label="Skip expiry day">\n'
         '                  <select style={inputStyle} value={emcSkipExpiry ? "1" : "0"} onChange={(e) => setEmcSkipExpiry(e.target.value === "1")}>\n'
         '                    <option value="0">no</option><option value="1">yes</option>\n'
         '                  </select>\n'
         '                </Field>\n'
         '                <Field label="DTE × lots (0 = skip)"><input type="text" style={inputStyle} value={emcDteMult} onChange={(e) => setEmcDteMult(e.target.value)} placeholder="e.g. 0:0, 4:2" title="Per-DTE lot multiplier — DTE = trading SESSIONS to expiry. Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = SKIP that day. Blank = off." /></Field>\n'
         '              </div>\n'
         '              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>\n'
         '                {emcLeg === "SELL" && <><b>SELL MODE:</b> the cross is expressed by SELLING the opposite option (up → sell PE, down → sell CE); the sold option\'s own EMA{emcFast} must be BELOW EMA{emcSlow} (its premium falling); SL is +{emcSl} and TP −{emcTp} on the premium{emcHedgeOn ? `; a protective wing of the same type/expiry (dearest ≤ ₹${emcHedgeMax}${emcHedgeSynth ? ", model-priced if nothing real fits" : ", real prints only — none → no trade"}) is bought with every short` : " (naked — no protective wing)"}. The sentence below describes the BUY wording of the same signal.<br /></>}\n'
         '                On each {emcSpotTf}m NIFTY spot candle close where EMA{emcFast} crosses {emcDir === "PE" ? "below" : emcDir === "CE" ? "above" : "above (below)"} EMA{emcSlow}, the {emcDir === "PE" ? "PE" : emcDir === "CE" ? "CE" : "CE (PE)"} of the weekly expiry with the {emcSelPick} premium in ₹{emcSelMin}–₹{emcSelMax} is selected. It is bought when its own {emcOptTf}m EMA{emcFast} is {emcDir === "PE" ? "below" : "above"} EMA{emcSlow}{emcDir === "BOTH" ? " (below for PE)" : ""} — immediately if already so, else {emcOptCheck === "intrabar" ? "at the first 1m close where it gets there (intrabar)" : "on the first option candle close where it gets there"}; fill at the {emcFill === "next_open" ? "next 1m open" : "trigger 1m close"}. Exits: SL {Number(emcSl) > 0 ? `−${emcSl}` : "off"} / TP {Number(emcTp) > 0 ? `+${emcTp}` : "off"} premium pts{emcTrailOn ? `, trailing ${emcTrailGap} pts below the peak once +${emcTrailTrig}` : ""}{emcXover ? ", the opposite spot cross" : ""}, square-off {emcEod}. One position at a time{emcSkipFrom && emcSkipTo ? `; no setup armed ${emcSkipFrom}–${emcSkipTo}` : ""}; no new entries from {emcCutoff}{Number(emcMaxDay) > 0 ? `, ≤ ${emcMaxDay} trades/day` : ""}{Number(emcMaxLoss) > 0 ? `, stop after ${emcMaxLoss} losing trade${Number(emcMaxLoss) > 1 ? "s" : ""}` : ""}. After an SL/TP exit the strategy waits for the next spot cross. {emcCarry ? "Positions open at the square-off are CARRIED to the next day (exit at the square-off only on the contract\'s expiry day). " : ""}{emcGapCross ? "A cross on the day\'s first candle (made by the overnight gap) counts." : "A cross on the day\'s first candle (made by the overnight gap) is ignored."}\n'
         '                <br /><b>Before reading the P&amp;L:</b> in the CSV diag compare setup_no_band with setups (a band that rejects most crosses tests a sparser strategy), entries_aligned_at_setup with entries_after_wait (if nearly all are "already aligned" the option gate is decorative), and sl/tp/tsl/xover_pnl_share_pct (which exit carries the net). setups_expired_unready counts weekly-cycle day-one setups whose option had no history.\n'
         '              </div>\n'
         '            </div>\n'
         '            /* ── EMC_V1_20261011 END ── */\n'
         '          )}\n'
         '          {isFIB && <FibForm form={fib} setForm={setFib} Field={Field} inputStyle={inputStyle} sectionLabel={tmaSecLabel} />}   {/* ── FIB_V1_20261224 ── */}\n',
         '            /* ── STFC_OPT_20260913 END ── */\n'
         '          )}\n'
         '          {isFIB && <FibForm form={fib} setForm={setFib} Field={Field} inputStyle={inputStyle} sectionLabel={tmaSecLabel} />}   {/* ── FIB_V1_20261224 ── */}\n'),
        ('          {isSNX && <SphinxForm form={snx} setForm={setSnx} Field={Field} inputStyle={inputStyle} sectionLabel={tmaSecLabel} />}   {/* ── SNX_V1_20261228 ── */}\n',
         '          {isSNX && <SphinxForm form={snx} setForm={setSnx} Field={Field} inputStyle={inputStyle} sectionLabel={tmaSecLabel} />}   {/* ── SNX_V1_20261228 ── */}\n'
         '          {isEMC && <EmberForm form={ember} setForm={setEmber} Field={Field} inputStyle={inputStyle} sectionLabel={tmaSecLabel} />}   {/* ── EMBER_F_20270101 ── */}\n'),
        ('          <div style={{ gridColumn: "1 / -1", marginTop: 8, paddingTop: 10, borderTop: `1px solid ${colors.border.dark}`, display: isBB3 || isSNX ? "none" : undefined /* ── BB3_BACKTEST_20261226 ── ── SNX_V1_20261228 ── */ }}>\n',
         '          <div style={{ gridColumn: "1 / -1", marginTop: 8, paddingTop: 10, borderTop: `1px solid ${colors.border.dark}`, display: isBB3 || isSNX || isEMC ? "none" : undefined /* ── BB3_BACKTEST_20261226 ── ── SNX_V1_20261228 ── ── EMBER_F_20270101 ── */ }}>\n'),
        ('        {coverage?.full_chain_to && dateTo && dateTo > coverage.full_chain_to && (() => {\n',
         '        {coverage?.full_chain_to && dateTo && dateTo > coverage.full_chain_to && !["EMC_V1", "SNX_V1", "BB_V3"].includes(strategyId) && (() => {   /* ── EMBER_F_20270101 ── these three choose their days themselves, and a run says which were missing */\n'),
        ('        <>\n'
         '          {/* ── RUN_PARAMS_DISPLAY BEGIN ── exactly which knobs produced these\n',
         '        <>\n'
         '          {isOldEmberConfig(resultConfig) && <OldEmberNote />}   {/* ── EMBER_F_20270101 ── */}\n'
         '          {/* ── RUN_PARAMS_DISPLAY BEGIN ── exactly which knobs produced these\n'),
        ('              {resultStrategy === "SNX_V1" && <SphinxLegs trades={trades} Card={Card} diag={runDiagOf(s)} />}   {/* ── SNX_V1_20261228 ── */}\n',
         '              {resultStrategy === "SNX_V1" && <SphinxLegs trades={trades} Card={Card} diag={runDiagOf(s)} />}   {/* ── SNX_V1_20261228 ── */}\n'
         '              {isEmberConfig(resultConfig) && <EmberLegs trades={trades} Card={Card} diag={runDiagOf(s)} />}   {/* ── EMBER_F_20270101 ── a run of the older rules has no such tables */}\n'),
        ('                              const ls = lotSizeOf(resultConfig, resultStrategy, resultConfig?.underlying, t.expiry);\n',
         '                              const ls = lotSizeOfTrade(t, resultConfig, lotSizeOf(resultConfig, resultStrategy, resultConfig?.underlying, t.expiry));   // ── EMBER_F_20270101 ── the lot of this trade\n'),
    ],
    'frontend/src/pages/LotsOnlySettings.jsx': [
        ('];\n'
         '\n',
         '];\n'
         'const NO_TWIN = ["BB_V3", "SNX_V1", "EMC_V1"];   // ── SNX_V1_20261228 ── ── BB3_LIVE_20261229 ── ── EMBER_F_20270101 ── Beacon, Sphinx and Ember have no PAPER + LIVE\n'
         '\n'),
        ('  EMC_V1:    [{ label: "Number of Lots", helper: "For every trade it takes.", paths: ["lots"] }],   // ── EMC_V1_LIVE_20261011 ──\n',
         '  EMC_V1:    [{ label: "Number of Lots", helper: "For every trade it takes. 1 lot = 65 NIFTY units, or 25 Sensex units.", paths: ["lots"] }],   // ── EMC_V1_LIVE_20261011 ── ── EMBER_F_20270101 ──\n'),
        ('        <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">\n'
         '          <ModeToggle value={mode} onChange={setMode} modes={id === "BB_V3" || id === "SNX_V1" ? ["OFF", "PAPER", "LIVE"] : undefined} />   {/* ── SNX_V1_20261228 ── ── BB3_LIVE_20261229 ── Sphinx and Beacon have no PAPER + LIVE */}\n',
         '        <Field label="Mode" helper={`OFF: no new trades. PAPER: practice. LIVE: real orders. ${NO_TWIN.includes(id) ? "" : "PAPER + LIVE: both. "}Counts from the next trade.`}>\n'
         '          <ModeToggle value={mode} onChange={setMode} modes={NO_TWIN.includes(id) ? ["OFF", "PAPER", "LIVE"] : undefined} />\n'),
    ],
    'frontend/src/pages/Settings.jsx': [
        ('// ── EMC_V1_LIVE_20261011 BEGIN ── SEALED strategy: only mode, lots and\n'
         '// DTE × lots are user-facing; every other key is frozen backend-side by the\n'
         '// 2026-10-11 seal and survives saves untouched (the form starts from the\n'
         '// loaded config, merged over these defaults).\n',
         '// ── EMBER_F_20270101 ── BEGIN ── EMC_V1 "Ember", Edition F (TD-438): fixed rules; mode (OFF, PAPER or LIVE), lots, the units of a lot, days × lots, Sensex\'s expiry\n'
         "// day and the five ways in change here. Only the three settings every edition has stand in these defaults: the others come with the app's answer and\n"
         '// go back with it, so an app of before Edition F is not sent what it does not know.\n'),
        ('};\n'
         '// ── EMC_V1_LIVE_20261011 END ──\n',
         '};\n'
         '// ── EMBER_F_20270101 ── END\n'),
        ('function fmtDteMult(obj) {\n',
         'function fmtDteMult(obj) {\n'
         '  if (typeof obj === "string") return obj;   // ── EMBER_F_20270101 ── a text that could not be read, as it was typed\n'),
        ('function DteMultInput({ value, onCommit, style }) {\n',
         'function DteMultInput({ value, onCommit, style, keep }) {   // ── EMBER_F_20270101 ── keep: a text with a slip stays in the field, and Save says what is wrong with it\n'),
        ('      onBlur={() => { typing.current = false; onCommit(parseDteMult(text)); setText(fmtDteMult(parseDteMult(text))); }} />\n',
         '      onBlur={() => { typing.current = false; if (keep && !DTE_TEXT.test(text)) return onCommit(text); onCommit(parseDteMult(text)); setText(fmtDteMult(parseDteMult(text))); }} />\n'),
        ('  // ── EMC_V1_LIVE_20261011 BEGIN ── load / update / save (sealed: mode, lots, DTE × lots).\n',
         '  // ── EMC_V1_LIVE_20261011 BEGIN ── load / update / save (fixed rules).\n'),
        ('              {/* ── EMC_V1_LIVE_20261011 BEGIN ── fixed rules: only the fields below are meant to change. */}\n',
         "              {/* ── EMBER_F_20270101 ── BEGIN ── (TD-438) Ember, Edition F: fixed rules (engine/emc/ember_core.py); mode, size, Sensex's expiry day and which of its five ways in it takes.\n"
         '                  What an app of before this edition does not know is not shown: its answer has no edition. */}\n'),
        ('                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">\n'
         '                  <ModeToggle value={emcConfig.trade_execution_mode} onChange={(v) => updateEMC("trade_execution_mode", v)} />\n',
         '                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. Counts from the next trade.">\n'
         '                  <ModeToggle value={emcConfig.trade_execution_mode} modes={emcConfig.edition ? ["OFF", "PAPER", "LIVE"] : undefined} onChange={(v) => updateEMC("trade_execution_mode", v)} />\n'),
        ('                {between}\n'
         '                <Field label="Lots" helper="1 lot = 65 units. Counts from the next trade.">\n'
         '                  <Input type="number" min="1" value={emcConfig.lots}\n',
         '                {between}\n'
         '                <Field label="Lots" helper="For every trade it takes. Counts from the next trade.">\n'
         '                  <Input type="number" min="1" value={emcConfig.lots}\n'),
        ('                <Field label="DTE × lots" helper="Trading days to expiry : times the lots, like 0:0, 4:1.5. 0 = no new trade that day. Days not listed trade the lots above. Counts from the next trading day.">\n'
         '                  <DteMultInput value={emcConfig.dte_lot_mult} onCommit={(o) => updateEMC("dte_lot_mult", o)} style={{ maxWidth: 220 }} />\n',
         '                {emcConfig.edition === "F" && (<>\n'
         '                  <Field label="NIFTY units per lot" helper="0 = the contract\'s own lot, 65 units. Only multiples of it can be traded.">\n'
         '                    <Input type="number" min="0" value={emcConfig.lot_size_n}\n'
         '                      onChange={(e) => updateEMC("lot_size_n", Math.max(0, Math.floor(Number(e.target.value)) || 0))}\n'
         '                      style={{ maxWidth: 120 }} />\n'
         '                  </Field>\n'
         '                  <Field label="Sensex units per lot" helper="0 = the contract\'s own lot, 25 units. Only multiples of it can be traded.">\n'
         '                    <Input type="number" min="0" value={emcConfig.lot_size_s}\n'
         '                      onChange={(e) => updateEMC("lot_size_s", Math.max(0, Math.floor(Number(e.target.value)) || 0))}\n'
         '                      style={{ maxWidth: 120 }} />\n'
         '                  </Field>\n'
         '                </>)}\n'
         '                <Field label="DTE × lots (0 = skip)" helper="Trading days to expiry : times the lots, like 0:2, 3:0. 0 = no new trade that day. Days not listed trade the lots above. Counts from the next trade.">\n'
         '                  <DteMultInput keep value={emcConfig.dte_lot_mult} onCommit={(o) => updateEMC("dte_lot_mult", o)} style={{ maxWidth: 220 }} />\n'),
        ("                <Note>Fixed rules, see the strategy's PDF. The app watches the exits: keep it running.</Note>\n"
         '              </Group>\n'
         '              <More key={id} {...more} title="Fixed rules">\n',
         '                {emcConfig.edition === "F" && (<>\n'
         '                  {[["sensex_expiry_on", "Sensex on its expiry day", "On the day Sensex\'s weekly contract ends, Ember trades Sensex instead of NIFTY. For DTE × lots that day counts as 0."],\n'
         '                    ["pause_on", "Pause", "Calls are unusually cheap against puts and the index has not run yet: it buys a call. The other way round a put. 09:55 to 13:00, once a day each side."],\n'
         '                    ["trend_on", "Trend", "The 5-minute averages point up, the crowd leans to puts and calls are not dear: it buys a call. The other way round a put. 09:49 to 13:00, at most 3 a day."],\n'
         '                    ["turn_on", "Turn", "A washed-out morning turns up, or everybody has paid for puts and the index makes a new high: it buys a call. The other way round a put. NIFTY only, 10:00 to 12:45, target 100%."],\n'
         '                    ["trap_on", "Trap", "Puts only: a gap down is bought back, a level does not hold, or a high at R1 is sold. NIFTY only, 09:20 to 13:00, at most 2 a day, out after 90 minutes."],\n'
         '                    ["morning_on", "Morning put", "Only on expiry day, between 09:19 and 09:34, after a calm day: it buys a put. Target 100%."]].map(([k, label, helper]) => (\n'
         '                    <Field key={k} label={label} helper={helper}>\n'
         '                      <Select value={emcConfig[k] === false ? "OFF" : "ON"} onChange={(e) => updateEMC(k, e.target.value === "ON")} style={{ maxWidth: 160 }}>\n'
         '                        <option value="OFF">Off</option>\n'
         '                        <option value="ON">On</option>\n'
         '                      </Select>\n'
         '                    </Field>\n'
         '                  ))}\n'
         '                  <Note>It buys weekly options, one at a time, a call or a put. Mode, lots and DTE × lots count from the next trade, the rest from the next trading day. The app watches the exits: keep it running.</Note>\n'
         '                </>)}\n'
         '              </Group>\n'
         '              {emcConfig.edition === "F" && (\n'
         '              <More key={id} {...more} title="Fixed rules">\n'),
        ('                {/* ── EMC_E_SEAL_20261212 ── ── EMC_FORM_EDE_20261215 ── ── EMC_BIBLE_EDE_20261212 ── */}\n'
         "                <Note>When NIFTY's 5-minute EMA 7 crosses its EMA 20 at a candle close, it picks a weekly option: a call going up, a put going down. It takes the dearest one between ₹150 and ₹200.</Note>\n"
         "                <Note>It buys once the option's own 5-minute EMA 7 is on the trend's side of its EMA 20. Stop 31 points, target 100 points. It also sells when NIFTY crosses back.</Note>\n"
         '                <Note>No signal is taken from 09:30 to 10:59, no new trade starts from 14:00. After 4 losing trades it stops for the day. Everything is closed by 15:15.</Note>\n'
         '                <Note>Edition E, since 12 December 2026: a cross counts only once EMA 7 is 0.0075% past EMA 20. After a target the same side may trade again.\n'
         '                  A signal from before 09:30 does not trade between 09:30 and 11:00. On expiry day the stop is 18 points and no new trade starts from 13:15.</Note>\n'
         '                <Note>Mode and lots count from the next trade; an open one keeps the mode and size it has. DTE × lots is read once, when the day starts.\n'
         '                  OFF: an open trade is still managed to its exit. While the app is closed, no stop stands at the broker.</Note>\n'
         "                <Note>Before LIVE: one month on PAPER, with the real prices and the average result held against the backtest's ₹3,562 a trade (Edition E, data to 11 December 2026).</Note>\n"
         '                <Note>More: EMC_V1_Ember_Bible_EdE_20261212.pdf. The first edition: EMC_V1_Strategy_Bible_20261011.pdf.</Note>\n'
         '              </More>\n'
         '              {/* ── EMC_V1_LIVE_20261011 END ── */}\n',
         '                <Note>The idea: it buys against what the option crowd is paying for. Two readings of the option chain say what that is, each measured against the sessions before. The first: how much cheaper than usual calls are against puts. The second: how far the crowd leans to puts.</Note>\n'
         '                <Note>Pause: the first reading is over 2, and the index stands under 60% of the range of its last 40 minutes: a call. The other way round a put. Sold when the reading is back under 0.6, or when the index closes 0.3 of its usual day range against the trade.</Note>\n'
         "                <Note>Trend: it looks each time a 5-minute candle closes. The average (EMA) 7 is over the 20, the crowd leans to puts by 0.3 or more, and calls are not dear: a call. The cross must be at most 15 minutes old, with the index at most 0.3 of its usual day range over yesterday's close, or the index is not over that close at all. The other way round a put. Sold when the averages cross back, or when the index closes 0.3 of its usual day range against the trade.</Note>\n"
         '                <Note>Turn: only the first time on each side. A morning that fell far closes over the high of its last 75 minutes, or 68% of the money of half an hour went into puts and the index closes over its 20-minute high: a call. The other way round a put.</Note>\n'
         "                <Note>Trap: a gap down that is bought back over yesterday's close, a level that does not hold after a higher open, or a high at R1 that is sold: a put, unless calls are much cheaper than usual. Sold after 90 minutes, or when the index has gone 0.4 of its usual day range with the trade or 0.2 against it.</Note>\n"
         '                <Note>Morning put: it looks at 09:19, 09:24, 09:29 and 09:34. Yesterday was a calm day, and calls are not much cheaper than usual.</Note>\n'
         '                <Note>Every option has a stop 30% under the price paid. What is still open is sold at 15:01. Puts are bought only with at most two sessions left to the expiry. The last signal is the one of 13:00. Two losing trades, after charges, end the day.</Note>\n'
         '                <Note>The option: the weekly contract, from 10 strikes in the money outward, the first that costs no more than 0.9% of the index and loses no more than ₹3,000 a lot at its stop. So more units in a lot mean a cheaper option. In the signal minute it must have traded 650 units on NIFTY, 200 on Sensex.</Note>\n'
         "                <Note>On Sensex's expiry day it takes Pause, Trend and Morning put only. When NIFTY's own contract ends on the same day, it stays on NIFTY.</Note>\n"
         '                <Note>Mode, lots and DTE × lots count from the next trade; an open one keeps the mode and size it has. The units of a lot and the switches count as they stand at 09:15, for the whole day. The stop of a real trade is an order at Zerodha too: it works while the app is closed. The other ways out need the app.</Note>\n'
         '              </More>)}\n'
         '              {/* ── EMBER_F_20270101 ── END */}\n'),
    ],
    'frontend/src/pages/backtest/BacktestQueue.jsx': [
        ('import { snxParamSummary, isSnxConfig } from "./sphinxConfig";   // ── SNX_V1_20261228 ──\n',
         'import { snxParamSummary, isSnxConfig } from "./sphinxConfig";   // ── SNX_V1_20261228 ──\n'
         'import { emberParamSummary, isEmberConfig } from "./emberConfig";   // ── EMBER_F_20270101 ──\n'),
        ('  if (isSnxConfig(cfg)) return snxParamSummary(cfg);   // ── SNX_V1_20261228 ──\n',
         '  if (isSnxConfig(cfg)) return snxParamSummary(cfg);   // ── SNX_V1_20261228 ──\n'
         '  if (isEmberConfig(cfg)) return emberParamSummary(cfg);   // ── EMBER_F_20270101 ── a job of the older rules has its line below\n'),
    ],
    'frontend/src/pages/backtest/BeaconBacktest.jsx': [
        ("export function Table({ head, rows, first }) {   // ── SNX_V1_20261228 ── exported: Sphinx's results use the same table\n",
         "export function Table({ head, rows, first, even }) {   // ── SNX_V1_20261228 ── exported: Sphinx's results use the same table   // ── EMBER_F_20270101 ── even: the same shares of the width in every table, so the columns of tables under each other line up\n"),
        ('            <th key={h} style={{ padding: "9px 10px", textAlign: i ? "right" : "left", ...typography.label, color: colors.text.muted }}>{h}</th>))}\n',
         '            <th key={h} style={{ padding: "9px 10px", width: even ? (i ? "16%" : "20%") : undefined, textAlign: i ? "right" : "left", ...typography.label, color: colors.text.muted }}>{h}</th>))}\n'),
    ],
    'frontend/src/pages/backtest/Portfolio.jsx': [
        ('import { lotCompOf, baseLotsOf, lotSizeOf, taxActiveOf, underlyingOf /* ── SNX_V1_20261228 ── */ } from "./lotCompounding";   // ── PF_PDF_REDACT_20261015 ──\n',
         'import { lotCompOf, baseLotsOf, lotSizeOf, lotSizeOfTrade /* ── EMBER_F_20270101 ── */, taxActiveOf, underlyingOf /* ── SNX_V1_20261228 ── */ } from "./lotCompounding";   // ── PF_PDF_REDACT_20261015 ──\n'
         'import { emberLeftOf, isEmberConfig } from "./emberConfig";   // ── EMBER_F_20270101 ──\n'),
        ('                     dte: t.dte, ets: t.entry_ts }))   // ── PF_DTE_PERIODS_20261219 ── the DTE table groups by these\n',
         '                     dte: emberLeftOf(t) /* ── EMBER_F_20270101 ── every other trade: t.dte */, ets: t.entry_ts }))   // ── PF_DTE_PERIODS_20261219 ── the DTE table groups by these\n'),
        ('  const lots = (q) => { const ls = lotSizeOf(cfg, run?.strategy_id, run?.underlying, (closed || []).find((t) => Number(t.qty) === q)?.expiry); return q != null && ls ? Math.round(q / ls) : null; };\n',
         '  const lots = (q) => { const ls = lotSizeOf(cfg, run?.strategy_id, run?.underlying, (closed || []).find((t) => Number(t.qty) === q)?.expiry); return q != null && ls ? Math.round(q / ls) : null; };\n'
         '  // ── EMBER_F_20270101 ── its trades have two sizes of lot (65 units on NIFTY, 25 on Sensex): the lots are counted trade by trade\n'
         '  const own = isEmberConfig(cfg) ? (closed || []).filter((t) => Number(t.qty) > 0).map((t) => Math.round(Number(t.qty) / lotSizeOfTrade(t, cfg))) : [];\n'),
        ('    lots_min: lots(qMin), lots_max: lots(qMax),\n',
         '    lots_min: own.length ? Math.min(...own) : lots(qMin), lots_max: own.length ? Math.max(...own) : lots(qMax),\n'),
    ],
    'frontend/src/pages/backtest/PortfolioLotsPanel.jsx': [
        ('import { lotsSettingsOf, lotsModelOf, comboPlanOf, scanLotCombos, rankCombos, withCapital, rupeeKnobsOf,\n',
         'import { lotsSettingsOf, lotsModelOf, comboPlanOf, scanLotCombos, rankCombos, withCapital, rupeeKnobsOf, partLotsOf,\n'),
        ('        match a real run at those lots.\n',
         '        match a real run at those lots.\n'
         '        {selRuns.map((r) => [r, partLotsOf(r, st.lots[r.strategy_id])]).filter(([, l]) => l.length).map(([r, l]) => (   // ── EMBER_F_20270101 ──\n'
         '          <span key={r.run_id} data-testid="pf-lots-parts"> Only near for {label(r.strategy_id)}: DTE × lots{" "}\n'
         '            {l.map((x) => `${x.dte}:${x.mult} makes ${x.real} ${x.real === 1 ? "lot" : "lots"} in a real run, here ${Number(x.here.toFixed(2))} are counted`).join("; ")}.</span>\n'
         '        ))}\n'),
    ],
    'frontend/src/pages/backtest/RunComparison.jsx': [
        ('import { snxParamSummary, snxForCompare, isSnxConfig } from "./sphinxConfig";   // ── SNX_V1_20261228 ──\n',
         'import { snxParamSummary, snxForCompare, isSnxConfig } from "./sphinxConfig";   // ── SNX_V1_20261228 ──\n'
         'import { emberParamSummary, isEmberConfig, runGroup } from "./emberConfig";   // ── EMBER_F_20270101 ──\n'),
        ('  if (isSnxConfig(cfg)) return snxParamSummary(cfg);   // ── SNX_V1_20261228 ──\n',
         '  if (isSnxConfig(cfg)) return snxParamSummary(cfg);   // ── SNX_V1_20261228 ──\n'
         '  if (isEmberConfig(cfg)) return emberParamSummary(cfg);   // ── EMBER_F_20270101 ── a run of the older rules has its line below\n'),
        ('const forDiff = (runs) => runs.map((r) => ({ id: r.run_id, group: r.strategy_id, config: isSnxConfig(r.config) ? snxForCompare(r.config) : isBb3Config(r.config) ? bb3Stored(r.config) /* ── LIVE_FILL_20261229 ── */ : r.config }));   // ── SNX_WEEKEND_20261229 ── a Sphinx run from before the weekend trade ran without it: "off", not "not set"\n',
         'const forDiff = (runs) => runs.map((r) => ({ id: r.run_id, group: runGroup(r) /* ── EMBER_F_20270101 ── its two sets of rules are never held against each other */, config: isSnxConfig(r.config) ? snxForCompare(r.config) : isBb3Config(r.config) ? bb3Stored(r.config) /* ── LIVE_FILL_20261229 ── */ : r.config }));   // ── SNX_WEEKEND_20261229 ── a Sphinx run from before the weekend trade ran without it: "off", not "not set"\n'),
        ('  if (d?.state === "same") return `Same settings as the other ${name} runs here`;\n',
         '  if (d?.state === "same") return `Same settings as the other ${name}${isEmberConfig(run.config) ? " Edition F" : ""} runs here`;   // ── EMBER_F_20270101 ──\n'),
        ('  const rowOf = (k) => ({ key: k, label: keyWords(k), vals: cols.map(({ run: r }) => (k in flat.get(r.run_id) || keys.get(r.strategy_id).includes(k) ? valueWords(k, flat.get(r.run_id)[k]) : null)) });\n',
         '  const rowOf = (k) => ({ key: k, label: keyWords(k), vals: cols.map(({ run: r }) => (k in flat.get(r.run_id) || keys.get(runGroup(r)).includes(k) ? valueWords(k, flat.get(r.run_id)[k]) : null)) });\n'),
    ],
    'frontend/src/pages/backtest/SweepBuilder.jsx': [
        ('import { SNX_AXES } from "./sphinxConfig";   // ── SNX_V1_20261228 ──\n',
         'import { SNX_AXES } from "./sphinxConfig";   // ── SNX_V1_20261228 ──\n'
         'import { EMBER_AXES } from "./emberConfig";   // ── EMBER_F_20270101 ──\n'),
        ('const HA = "HA_V1", IC = "IC_V1", TMA = "TMA_V1", TMA2 = "TMA_V2", TSG = "TSG_V1", TSG2 = "TSG_V2" /* ── TSG_V2_20261216 ── */, VAP = "VAP_V1", VET = "VET_V1", BRK = "BRK_V1", ORB = "ORB_V1", STFC = "STFC_V1", EMC = "EMC_V1";   // ── STRAT_PRUNE_20261216 ── GC, FVG gone   // ── EMC_V1_20261011 ──   // ── FVG_V1_20260916 ── ── STFC_OPT_20260913 ──   // ── BRK_V1_UI_20260830 ── ── ORB_PCT_20260903 ──\n',
         'const HA = "HA_V1", IC = "IC_V1", TMA = "TMA_V1", TMA2 = "TMA_V2", TSG = "TSG_V1", TSG2 = "TSG_V2" /* ── TSG_V2_20261216 ── */, VAP = "VAP_V1", VET = "VET_V1", BRK = "BRK_V1", ORB = "ORB_V1", STFC = "STFC_V1";   // ── STRAT_PRUNE_20261216 ── GC, FVG gone   // ── EMC_V1_20261011 ──   // ── FVG_V1_20260916 ── ── STFC_OPT_20260913 ──   // ── BRK_V1_UI_20260830 ── ── ORB_PCT_20260903 ──\n'),
        ('const LOT_COMP_STRATS = [V1, V3, V5, HA, IC, TMA, TMA2, TSG, TSG2, VAP, VET, BRK, ORB, STFC, EMC, "FIB_V1" /* ── FIB_V1_20261224 ── */];   // ── EMC_V1_20261011 ──\n',
         'const LOT_COMP_STRATS = [V1, V3, V5, HA, IC, TMA, TMA2, TSG, TSG2, VAP, VET, BRK, ORB, STFC, "FIB_V1" /* ── FIB_V1_20261224 ── */];   // ── EMBER_F_20270101 ── Ember trades fixed lots now, as Beacon and Sphinx\n'),
        ('  { key: "tma2_dte_lots", label: "DTE × lots (0 = skip)", strategies: [TMA2],\n',
         '  { key: "tma2_dte_lots", label: "DTE × lots (0 = skip)", strategies: [TMA2, "EMC_V1" /* ── EMBER_F_20270101 ── */],\n'),
        ('    apply: (c, v) => { c.entry_block_time = v; }, fmt: (v) => `blk ${v}` },\n'
         '  // ── EMC_V1_20261011 ── EMC_V1 grid axes (premium-point exits; band as lo-hi).\n'
         '  { key: "emc_sl", label: "EMC SL (premium pts, 0 = off)", strategies: [EMC],\n'
         '    hint: "15, 20, 30", parse: _num,\n'
         '    apply: (c, v) => { c.sl_pts = Math.abs(v); }, fmt: (v) => (Math.abs(v) === 0 ? "SLoff" : `SL${Math.abs(v)}`) },\n'
         '  { key: "emc_tp", label: "EMC TP (premium pts, 0 = off)", strategies: [EMC],\n'
         '    hint: "30, 40, 60, 0", parse: _num,\n'
         '    apply: (c, v) => { c.tp_pts = Math.abs(v); }, fmt: (v) => (Math.abs(v) === 0 ? "TPoff" : `TP${Math.abs(v)}`) },\n'
         '  { key: "emc_trail_gap", label: "EMC trailing gap (pts, 0 = trail off)", strategies: [EMC],\n'
         '    hint: "0, 10, 15, 20", parse: _num,\n'
         '    apply: (c, v) => { if (Math.abs(v) === 0) { c.trail_on = false; } else { c.trail_on = true; c.trail_gap_pts = Math.abs(v); } },\n'
         '    fmt: (v) => (Math.abs(v) === 0 ? "noTrail" : `gap${Math.abs(v)}`) },\n'
         '  { key: "emc_trail_trig", label: "EMC trail trigger (pts gain)", strategies: [EMC],\n'
         '    hint: "0, 15, 25", parse: _num,\n'
         '    apply: (c, v) => { c.trail_trigger_pts = Math.abs(v); }, fmt: (v) => `arm${Math.abs(v)}` },\n'
         '  { key: "emc_band", label: "EMC premium band (lo-hi)", strategies: [EMC],\n'
         '    hint: "100-150, 150-200, 200-250", parse: _band,\n'
         '    apply: (c, v) => { c.sel_prem_min = v[0]; c.sel_prem_max = v[1]; }, fmt: (v) => `\\u20b9${v[0]}-${v[1]}` },\n'
         '  { key: "emc_fast", label: "EMC EMA fast", strategies: [EMC],\n'
         '    hint: "5, 9, 13", parse: _num,\n'
         '    apply: (c, v) => { c.ema_fast = Math.max(1, Math.round(v)); }, fmt: (v) => `f${Math.round(v)}` },\n'
         '  { key: "emc_slow", label: "EMC EMA slow", strategies: [EMC],\n'
         '    hint: "21, 34, 50", parse: _num,\n'
         '    apply: (c, v) => { c.ema_slow = Math.max(2, Math.round(v)); }, fmt: (v) => `s${Math.round(v)}` },\n'
         '  { key: "emc_tf", label: "EMC timeframe (spot + option, min)", strategies: [EMC],\n'
         '    hint: "3, 5, 15", parse: _num,\n'
         '    apply: (c, v) => { c.spot_tf = Math.max(1, Math.round(v)); c.opt_tf = Math.max(1, Math.round(v)); }, fmt: (v) => `${Math.round(v)}m` },\n'
         '  { key: "emc_cutoff", label: "EMC no new entries from (HH:MM)", strategies: [EMC],\n'
         '    hint: "12:00, 13:30, 14:30", parse: _hm,\n'
         '    apply: (c, v) => { c.entry_cutoff = v; }, fmt: (v) => `cut ${v}` },\n'
         '  { key: "emc_eod", label: "EMC square-off (HH:MM)", strategies: [EMC],\n'
         '    hint: "14:45, 15:15", parse: _hm,\n'
         '    apply: (c, v) => { c.eod_square_off = v; }, fmt: (v) => `eod ${v}` },\n'
         '  { key: "emc_maxday", label: "EMC max trades/day (0 = ∞)", strategies: [EMC],\n'
         '    hint: "0, 2, 4", parse: _num,\n'
         '    apply: (c, v) => { c.max_trades_per_day = Math.max(0, Math.round(v)); }, fmt: (v) => `${Math.round(v) || "\\u221e"}/d` },\n'
         '  { key: "emc_maxloss", label: "EMC max losing trades/day (0 = ∞)", strategies: [EMC],\n'
         '    hint: "0, 1, 2, 3", parse: _num,\n'
         '    apply: (c, v) => { c.max_losses_per_day = Math.max(0, Math.round(v)); }, fmt: (v) => `L${Math.round(v) || "\\u221e"}` },\n'
         '  { key: "emc_check", label: "EMC option trigger", strategies: [EMC],\n'
         '    hint: "intrabar, bar_close", parse: (tok) => { const v = tok.trim().toLowerCase(); return ["intrabar", "bar_close"].includes(v) ? { v } : { err: `"${tok}" must be intrabar or bar_close` }; },\n'
         '    apply: (c, v) => { c.opt_check = v; }, fmt: (v) => (v === "bar_close" ? "optBar" : "intrabar") },\n'
         '  { key: "emc_fill", label: "EMC fill", strategies: [EMC],\n'
         '    hint: "next_open, close", parse: (tok) => { const v = tok.trim().toLowerCase(); return ["next_open", "close"].includes(v) ? { v } : { err: `"${tok}" must be next_open or close` }; },\n'
         '    apply: (c, v) => { c.fill_mode = v; }, fmt: (v) => (v === "close" ? "fillC" : "fillNO") },\n'
         '  { key: "emc_xover", label: "EMC exit on opposite spot cross", strategies: [EMC],\n'
         '    hint: "ON, OFF", parse: (tok) => { const v = tok.trim().toUpperCase(); return ["ON", "OFF"].includes(v) ? { v: v === "ON" } : { err: `"${tok}" must be ON or OFF` }; },\n'
         '    apply: (c, v) => { c.xover_exit = v; }, fmt: (v) => (v ? "xover" : "noXover") },\n'
         '  // ── EMC_V1_BLACKOUT_20261011 ── arming blackout window; OFF clears it\n'
         '  // ── EMC_CARRY_20261012 ── carry overnight (backtest only)\n'
         '  // ── EMC_SELL_20261012 ── leg action + wing cap (OFF = naked)\n'
         '  { key: "emc_leg", label: "EMC leg action", strategies: [EMC],\n'
         '    hint: "BUY, SELL", parse: (tok) => { const v = tok.trim().toUpperCase(); return ["BUY", "SELL"].includes(v) ? { v } : { err: `"${tok}" must be BUY or SELL` }; },\n'
         '    apply: (c, v) => { if (v === "SELL") c.leg_action = "SELL"; else { delete c.leg_action; delete c.hedge_enabled; delete c.hedge_max_premium; delete c.hedge_synth_enabled; } },\n'
         '    fmt: (v) => v },\n'
         '  { key: "emc_wing", label: "EMC SELL wing max ₹ (OFF = naked)", strategies: [EMC],\n'
         '    hint: "OFF, 3, 5, 10, 20",\n'
         '    parse: (tok) => { const v = tok.trim().toUpperCase(); if (v === "OFF") return { v: 0 }; const n = Number(v); return isFinite(n) && n > 0 ? { v: n } : { err: `"${tok}" must be OFF or a ₹ cap` }; },\n'
         '    apply: (c, v) => { if (v > 0) { c.hedge_enabled = true; c.hedge_max_premium = v; } else { delete c.hedge_enabled; delete c.hedge_max_premium; } },\n'
         '    fmt: (v) => (v > 0 ? `wing≤${v}` : "naked") },\n'
         '  { key: "emc_carry", label: "EMC carry to next day", strategies: [EMC],\n'
         '    hint: "OFF, ON", parse: (tok) => { const v = tok.trim().toUpperCase(); return ["ON", "OFF"].includes(v) ? { v: v === "ON" } : { err: `"${tok}" must be ON or OFF` }; },\n'
         '    apply: (c, v) => { if (v) c.carry_overnight = true; else delete c.carry_overnight; }, fmt: (v) => (v ? "carry" : "intraday") },\n'
         '  { key: "emc_skip", label: "EMC no-arming window (HH:MM-HH:MM or OFF)", strategies: [EMC],\n'
         '    hint: "OFF, 09:30-10:00, 09:25-10:05, 09:30-10:15",\n'
         '    parse: (tok) => {\n'
         '      const v = tok.trim().toUpperCase();\n'
         '      if (v === "OFF") return { v: null };\n'
         '      const m = /^(\\d{1,2}):(\\d{2})\\s*-\\s*(\\d{1,2}):(\\d{2})$/.exec(v);\n'
         '      if (!m) return { err: `"${tok}" must be HH:MM-HH:MM or OFF` };\n'
         '      const a = Number(m[1]) * 60 + Number(m[2]), b = Number(m[3]) * 60 + Number(m[4]);\n'
         '      if (!(a >= 555 && a < b && b <= 930)) return { err: `"${tok}" needs 09:15 ≤ from < to ≤ 15:30` };\n'
         '      const p2 = (n) => String(n).padStart(2, "0");\n'
         '      return { v: [`${p2(m[1])}:${m[2]}`, `${p2(m[3])}:${m[4]}`] };\n'
         '    },\n'
         '    apply: (c, v) => { if (v) { c.arm_skip_from = v[0]; c.arm_skip_to = v[1]; } else { c.arm_skip_from = ""; c.arm_skip_to = ""; } },\n'
         '    fmt: (v) => (v ? `noArm ${v[0]}-${v[1]}` : "arm all") },\n'
         '  // ── EMC_V1_FIX1_20261011 ── overnight-gap (first-candle) crosses\n'
         '  { key: "emc_gap", label: "EMC first-candle (gap) cross", strategies: [EMC],\n'
         '    hint: "COUNT, IGNORE", parse: (tok) => { const v = tok.trim().toUpperCase(); return ["COUNT", "IGNORE"].includes(v) ? { v: v === "COUNT" } : { err: `"${tok}" must be COUNT or IGNORE` }; },\n'
         '    apply: (c, v) => { c.first_candle_cross = v; }, fmt: (v) => (v ? "gapX" : "noGapX") },\n'
         '  { key: "emc_dir", label: "EMC direction", strategies: [EMC],\n'
         '    hint: "BOTH, CE, PE", parse: (tok) => { const v = tok.trim().toUpperCase(); return ["BOTH", "CE", "PE"].includes(v) ? { v } : { err: `"${tok}" must be BOTH, CE or PE` }; },\n'
         '    apply: (c, v) => { c.direction = v; }, fmt: (v) => v },\n'
         '  ...FIB_AXES,   // ── FIB_V1_20261224 ── every setting of the form\n',
         '    apply: (c, v) => { c.entry_block_time = v; }, fmt: (v) => `blk ${v}` },\n'
         '  ...FIB_AXES,   // ── FIB_V1_20261224 ── every setting of the form\n'),
        ('  ...SNX_AXES,   // ── SNX_V1_20261228 ── every setting of the Sphinx form\n',
         '  ...SNX_AXES,   // ── SNX_V1_20261228 ── every setting of the Sphinx form\n'
         "  ...EMBER_AXES,   // ── EMBER_F_20270101 ── every setting of Ember's form but the units of a lot; DTE × lots is Timberwolf's axis above\n"),
    ],
    'frontend/src/pages/backtest/beaconConfig.js': [
        ('const yearOf = (t) => String(new Date((Number(t.entry_ts) + 19800) * 1000).getUTCFullYear());\n'
         'function rows(trades, keyOf, order) {\n',
         'export const yearOf = (t) => String(new Date((Number(t.entry_ts) + 19800) * 1000).getUTCFullYear());\n'
         "export function rows(trades, keyOf, order) {   // ── EMBER_F_20270101 ── both exported: Ember's results use the same sums\n"),
    ],
    'frontend/src/pages/backtest/lotCompounding.js': [
        ('  return null;   // stock underlying without a configured lot — unknown\n',
         '  return null;   // stock underlying without a configured lot — unknown\n'
         '}\n'
         "/** ── EMBER_F_20270101 ── (TD-438) the units a lot of ONE trade; lotSize = the run's lot, which is the answer for every other strategy. A run of\n"
         " *  Ember's Edition F holds trades on NIFTY and on Sensex, each with a lot of its own; 0 = the contract's own: NIFTY 65, Sensex 20, and 25 from the\n"
         ' *  expiry of 7 Jan 2027 on (as ember_runner.lot_of). */\n'
         'export function lotSizeOfTrade(t, cfg, lotSize) {\n'
         '  if (cfg?.lot_size_n === undefined) return lotSize;\n'
         '  if (!/SENSEX/i.test(t?.tradingsymbol || "")) return Number(cfg.lot_size_n) || 65;\n'
         '  return Number(cfg.lot_size_s) || (String(t.expiry || "").slice(0, 10) >= "2027-01-07" ? 25 : 20);\n'),
        ('  const baseQtyOf = (t) => { const n = typeof lotSize === "function" ? lotSize(t) : lotSize; return base > 0 && n > 0 ? base * n : 0; };   // ── SNX_LOT25_20270101 ── a number, or trade → its lot\n',
         '  const baseQtyOf = (t) => { const n = lotSizeOfTrade(t, cfg, typeof lotSize === "function" ? lotSize(t) : lotSize) /* ── EMBER_F_20270101 ── */; return base > 0 && n > 0 ? base * n : 0; };   // ── SNX_LOT25_20270101 ── a number, or trade → its lot\n'),
    ],
    'frontend/src/pages/backtest/portfolioLots.js': [
        ('// A run that compounds on its own has no single lots figure and is refused.\n',
         '// A run that compounds on its own has no single lots figure and is refused.\n'
         'import { parseDteLotMult } from "./dteLots";\n'),
        ('    if (v > 0) out.push({ key, label, value: v, runLots: L0, perLot: L0 > 0 ? v / L0 : null });\n'
         '  }\n'
         '  return out;\n'
         '}\n'
         '\n',
         '    if (v > 0) out.push({ key, label, value: v, runLots: L0, perLot: L0 > 0 ? v / L0 : null });\n'
         '  }\n'
         '  return out;\n'
         '}\n'
         '\n'
         '// ── EMBER_F_20270101 ── DTE × lots that is no whole number ("0:1.5"). A real run trades whole lots on such a day, at least one (backtest/engine/dte_lots.py,\n'
         "// Python's rounding: half to the even number); the dial moves the run's own lots in proportion. The days where the two differ at `to` lots.\n"
         'const wholeLots = (base, mult) => { if (!(mult > 0)) return 0; const x = base * mult, f = Math.floor(x), up = x - f > 0.5 || (x - f === 0.5 && f % 2 === 1); return Math.max(1, up ? f + 1 : f); };\n'
         'export function partLotsOf(run, to) {\n'
         '  const cfg = (run && run.config) || {}, L0 = Math.floor(Number(baseLotsOf(cfg))) || 0, map = typeof cfg.dte_lot_mult === "string" ? parseDteLotMult(cfg.dte_lot_mult) : cfg.dte_lot_mult || {};\n'
         '  if (!(L0 > 0) || !(to > 0)) return [];\n'
         '  return Object.entries(map).map(([dte, m]) => ({ dte, mult: Number(m), here: (wholeLots(L0, Number(m)) * to) / L0, real: wholeLots(to, Number(m)) })).filter((x) => x.here !== x.real);\n'
         '}\n'
         '\n'),
    ],
    'frontend/src/strategies/StandardPanel.jsx': [
        ("// Outrider, Ember, Breaker and Velvet for a licence that is not the admin's: is it running, the open position with its price\n",
         "// Outrider, Breaker and Velvet for a licence that is not the admin's: is it running, the open position with its price\n"),
        ('// Each of the four panels shows this until the licence is read and says admin.\n',
         '// Each of the three panels shows this until the licence is read and says admin.\n'),
        ("  // What it closed: today's trades (Outrider, Ember, Breaker) or whole positions, today's and earlier ones (Velvet).\n",
         "  // What it closed: today's trades (Outrider, Breaker) or whole positions, today's and earlier ones (Velvet).\n"),
    ],
    'frontend/src/strategies/displayNames.js': [
        ('  EMC_V1:    { real: "EMC V1",        code: "Ember",      sub: "NIFTY options", adminSub: "EMA 7/20 spot→option" },   // ── EMC_V1_20261011 ──\n',
         '  EMC_V1:    { real: "EMC V1",        code: "Ember",      sub: "NIFTY and SENSEX options", adminSub: "NIFTY + Sensex expiry, against the crowd" },   // ── EMBER_F_20270101 ── Sensex on the day its weekly contract ends\n'),
    ],
    'frontend/src/strategies/registry.js': [
        ('  // ── EMC_V1_LIVE_20261011 BEGIN ──\n',
         '  // ── EMBER_F_20270101 ── BEGIN — EMC_V1 "Ember", Edition F (TD-438): NIFTY weekly options, and Sensex\'s on the day Sensex\'s own weekly contract ends\n'),
        ('    timeframe: "1m",                    // spot crosses on 5m closes; option trigger at 1m closes\n',
         '    timeframe: "1m",                    // 1-minute index and option chain; 3 and 5-minute candles are made from them\n'),
        ('      hasSelection: true,   // premium band ₹150–200, highest, weekly expiry\n'
         '      hasSlots:     false,  // EmcManager owns all state (paper_trades)\n'
         '      hasCEPE:      true,   // side = spot cross direction\n',
         '      hasSelection: true,   // weekly contract, from 10 strikes in the money outward, under a price ceiling\n'
         '      hasSlots:     false,  // the manager of engine/emc owns all state (paper_trades, trades)\n'
         '      hasCEPE:      true,   // pause, trend and turn buy calls or puts; trap and morning put buy puts\n'),
        ('  // ── EMC_V1_LIVE_20261011 END ──\n',
         '  // ── EMBER_F_20270101 ── END\n'),
    ],
    'frontend/uitest/README.md': [
        ('\n'
         '## Stop button and account loss limit (ACCOUNT_GUARD_20261224)\n',
         '\n'
         '## EMC_V1 Ember, Edition F (EMBER_F_20270101)\n'
         '\n'
         '    PYTHONPATH=../backend python3 uitest/test_ui_ember.py       # the Backtest page; its own port, so it may run while Scalp is open\n'
         '    PYTHONPATH=../backend python3 uitest/test_ui_ember_panel.py [--shots FOLDER] [--only card,live,older,standard,panel,trades]   # Settings, the Dashboard panel and the lists of trades; its own port too\n'
         '\n'
         '## Stop button and account loss limit (ACCOUNT_GUARD_20261224)\n'),
    ],
    'frontend/uitest/calm_fixture.py': [
        ('    "EMC_V1": _w("waiting", "Needs an EMA 7/20 cross on a 5-minute close", "entry", 40, "building",\n'
         '                 [{"ok": False, "text": "EMA7 above EMA20", "value": "-4.2"}], "EMA 7 is 4.2 pts under EMA 20"),\n',
         '    "EMC_V1": _w("waiting", "Nearest to a buy: trend call, 2 of 4 conditions in place", "entry", 40, "building",   # ── EMBER_F_20270101 ── words of the new rules\n'
         '                 [{"ok": False, "text": "Trend call · 5-minute average 7 over the 20", "value": "-4.2 pts"}], "Trend call: 2/4 in place, missing: 5-minute average 7 over the 20 (-4.2 pts)"),\n'),
    ],
    'frontend/uitest/test_ui_panel.py': [
        ('    p.state["EMC_V1"], p.fleet = dict(was, position=None, trades=[], phase="WAITING_CROSS"), feed([day(s) for s in IDS if s != "EMC_V1"] + [day("EMC_V1", state="CLOSED", open_legs=0, closed_trades=1)])\n',
         '    p.state["EMC_V1"], p.fleet = dict(was, position=None, trades=[], phase="WAITING"), feed([day(s) for s in IDS if s != "EMC_V1"] + [day("EMC_V1", state="CLOSED", open_legs=0, closed_trades=1)])\n'),
    ],
    'frontend/uitest/test_ui_standard_view.py': [
        ('    for sid, gid, a, b in (("ORB_V1", "ORB", "TARGET", "SL"), ("EMC_V1", "EMC", "EMA_EXIT", "TP"), ("BRK_V1", "09:25", "OCO_SL", "EOD_SQUARE_OFF")):\n',
         '    for sid, gid, a, b in (("ORB_V1", "ORB", "TARGET", "SL"), ("EMC_V1", "EMC", "INDEX_SL", "READING"), ("BRK_V1", "09:25", "OCO_SL", "EOD_SQUARE_OFF")):\n'),
        ('    "watching: flips to PAPER when flat", "engine id=140234 ERROR square_off: list index out of range", "EMC_V1 closed 1"]}\n',
         '    "watching: flips to PAPER when flat", "engine id=140234 ERROR square_off: list index out of range", "BRK_V1 closed 1"]}\n'),
        ('    """KILL and its report. The strategies\' answers are canned: what they can say is in backend/app/execution/kill_switch.py."""\n',
         '    """KILL and its report, on a strategy that has a panel of its own. The strategies\' answers are canned: what they can say is in backend/app/execution/kill_switch.py."""\n'),
        ('        pg = open_page(b, WIDE, focus="EMC_V1", level=level, panel="old", over={\n'
         '            "**/api/kill/eligibility": {"EMC_V1": {"eligible": True, "mode": "PAPER", "reason": "LIVE group open (mode PAPER)"}}, "**/api/kill/EMC_V1": report})\n',
         '        pg = open_page(b, WIDE, focus="BRK_V1", level=level, panel="old", over={   # ── EMBER_F_20270101 ── (was Ember: it has the one panel everywhere now, without this bar)\n'
         '            "**/api/kill/eligibility": {"BRK_V1": {"eligible": True, "mode": "PAPER", "reason": "LIVE group open (mode PAPER)"}}, "**/api/kill/BRK_V1": report})\n'),
        ('    missing = [w for w in ("Ember", f"{PE} still open", f"An order for {CE} (GTT 445566) is still active", "switched to PAPER by itself") if w not in t]\n',
         '    missing = [w for w in ("Breaker", f"{PE} still open", f"An order for {CE} (GTT 445566) is still active", "switched to PAPER by itself") if w not in t]\n'),
        ('    t = scene({"ok": False, "error": "ADAPTER_ERROR: KeyError(\'EMC_V1\')", "closed": 0, "remaining": None, "mode_flipped": False, "detail": ["Traceback (most recent call last)"]})\n'
         '    check("TC-UIRUL-0028", "Look in Kite now" in t and not re.search(r"ADAPTER|KeyError|Traceback|EMC_V1", t), "KILL that broke off: look in Kite now, and no program text", re.findall(r".*(?:ADAPTER|KeyError|Traceback|EMC_V1|Kite now).*", t))\n',
         '    t = scene({"ok": False, "error": "ADAPTER_ERROR: KeyError(\'BRK_V1\')", "closed": 0, "remaining": None, "mode_flipped": False, "detail": ["Traceback (most recent call last)"]})\n'
         '    check("TC-UIRUL-0028", "Look in Kite now" in t and not re.search(r"ADAPTER|KeyError|Traceback|BRK_V1", t), "KILL that broke off: look in Kite now, and no program text", re.findall(r".*(?:ADAPTER|KeyError|Traceback|BRK_V1|Kite now).*", t))\n'),
    ],
    'frontend/uitest/test_ui_trades.py': [
        ('          and "12:30 Target reached ≈₹70 +₹1,945" in got[2] and "Mon 16 Nov, 09:18 09:16" in got[3], "Analytics: the live trades, open first, also those Outrider and Ember keep in the paper table, with their charges", got)\n',
         '          and "12:30 Target reached ₹60 +₹1,955" in got[2] and "Mon 16 Nov, 09:18 09:16" in got[3], "Analytics: the live trades, open first, also those Outrider and Ember keep in the paper table, with their charges", got)\n'),
        ('    check("TC-UITRD-0068", any(r.startswith("Breaker") and "−₹1,496" in r for r in rows(pg)), "Breaker\'s live trade of Monday stands under Yesterday", rows(pg))\n',
         '    check("TC-UITRD-0068", any(r.startswith("Breaker") and "−₹1,490" in r for r in rows(pg)), "Breaker\'s live trade of Monday stands under Yesterday", rows(pg))\n'),
    ],
    'license_server/deploy-license-server.command': [
        ("# ── SNX_HANDOUT_20261230 ── sphinx_days.py (TD-427: Sphinx's option history for machines that lack it)\n",
         "# ── SNX_HANDOUT_20261230 ── sphinx_days.py (TD-427: Sphinx's option history for machines that lack it; ── EMBER_F_20270101 ── and Ember's, TD-438)\n"),
    ],
    'license_server/gen_strategy_defaults.py': [
        ('        c.pop("trade_execution_mode", None)\n',
         '        c.pop("trade_execution_mode", None)\n'
         '        c.pop("edition", None)                     # ── EMBER_F_20270101 ── under which rules a machine\'s file was saved: only its own app writes that\n'),
    ],
    'license_server/server.py': [
        ('    return not path.startswith(("/admin", "/backup", "/logs", "/mirror", "/sphinx")) or scheme == "https"   # ── VPS_LOG_UPLOAD_20261215 ── day logs too\n',
         '    return not path.startswith(("/admin", "/backup", "/logs", "/mirror", "/sphinx", "/ember")) or scheme == "https"   # ── VPS_LOG_UPLOAD_20261215 ── day logs too\n'),
        ('def _sphinx_caller(key: str, machine: str) -> dict | None:\n',
         "# ── EMBER_F_20270101 ── (TD-438) the same three doors under /ember for Ember's days: the first word of the address says whose.\n"
         'def _days_kind(request: Request):\n'
         '    return sphinx_days.KINDS[request.url.path.split("/")[1]]\n'
         '\n'
         '\n'
         'def _sphinx_caller(key: str, machine: str, kind) -> dict | None:\n'),
        ('    if _validate_common(lic) or not lic["machine_id"] or lic["machine_id"] != machine.strip() or not sphinx_days.may_run(lic["entitlements"]):\n',
         '    if _validate_common(lic) or not lic["machine_id"] or lic["machine_id"] != machine.strip() or not sphinx_days.may_run(lic["entitlements"], kind):\n'),
        ('def sphinx_days_list(rules: int = 0, x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):\n'
         '    if _sphinx_caller(x_scalp_key, x_scalp_machine) is None:\n'
         '        return _sphinx_no(403, "a licence with Sphinx on its own machine is required")\n'
         '    m = sphinx_days.meta_of(rules)\n',
         '@app.get("/ember/days")\n'
         'def sphinx_days_list(request: Request, rules: int = 0, x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):\n'
         '    kind = _days_kind(request)\n'
         '    if _sphinx_caller(x_scalp_key, x_scalp_machine, kind) is None:\n'
         '        return _sphinx_no(403, f"a licence with {kind.name} on its own machine is required")\n'
         '    m = sphinx_days.meta_of(rules, kind)\n'),
        ('def sphinx_days_lines(rules: int = 0, ix: str = "", x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):\n'
         '    lic = _sphinx_caller(x_scalp_key, x_scalp_machine)\n',
         '@app.get("/ember/lines")\n'
         'def sphinx_days_lines(request: Request, rules: int = 0, ix: str = "", x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):\n'
         '    kind = _days_kind(request)\n'
         '    lic = _sphinx_caller(x_scalp_key, x_scalp_machine, kind)\n'),
        ('    if lic is None:\n'
         '        return _sphinx_no(403, "a licence with Sphinx on its own machine is required")\n',
         '    if lic is None:\n'
         '        return _sphinx_no(403, f"a licence with {kind.name} on its own machine is required")\n'),
        ('        blob, m = sphinx_days.part(rules, ix)\n'
         '        sphinx_days.count("get", vps_backups.slot_of(lic["key"]))\n',
         '        blob, m = sphinx_days.part(rules, ix, kind)\n'
         '        sphinx_days.count(f"{kind.name} get", vps_backups.slot_of(lic["key"]))\n'),
        ('    return Response(blob, media_type="application/gzip", headers={"X-Sphinx-Sha256": m["sha256"]})\n',
         '    return Response(blob, media_type="application/gzip", headers={f"X-{kind.name}-Sha256": m["sha256"]})\n'),
        ('@app.post("/sphinx/days")\n',
         '@app.post("/sphinx/days")\n'
         '@app.post("/ember/days")\n'),
        ('        return _sphinx_no(403, "an admin licence on its own machine is required")\n',
         '        return _sphinx_no(403, "an admin licence on its own machine is required")\n'
         '    kind = _days_kind(request)\n'),
        ('        sphinx_days.count("put", vps_backups.slot_of(lic["key"]))\n',
         '        sphinx_days.count(f"{kind.name} put", vps_backups.slot_of(lic["key"]))\n'),
        ('        return {"ok": True, **await asyncio.to_thread(sphinx_days.store, bytes(buf))}\n',
         '        return {"ok": True, **await asyncio.to_thread(sphinx_days.store, bytes(buf), None, kind)}\n'),
    ],
    'license_server/sphinx_days.py': [
        ('# Layout: DATA_DIR/sphinx_days/rules_<n>_<ix>.json.gz + rules_<n>.meta.json\n',
         '# Layout: DATA_DIR/sphinx_days/rules_<n>_<ix>.json.gz + rules_<n>.meta.json\n'
         '#\n'
         "# ── EMBER_F_20270101 ── (TD-438) Ember's option history travels the same way, as a second kind: the same three requests under\n"
         '# /ember, for a licence that may run EMC_V1. It has seven lines a day, of NIFTY and Sensex. 60 days of one index are over the\n'
         '# 1 MB, so each index comes in two parts: N1, S1 = the older 30 days, N2, S2 = the newest 30. Each kind has its own folder\n'
         '# (ember_days/) and so its own rules numbers and its own newest three, and its own count of parts a day.\n'),
        ('import json\n',
         'import json\n'
         'import math\n'),
        ('import re\n',
         'import re\n'
         'import struct\n'),
        ('from pathlib import Path\n',
         'from pathlib import Path\n'
         'from typing import NamedTuple\n'),
        ('PER_DAY = 40                           # parts up, and parts down, per licence and IST day\n',
         'PER_DAY = 40                           # parts up, and parts down, per licence and IST day (of each kind)\n'),
        ('_used: dict = {}\n',
         '_used: dict = {}\n'
         '\n'
         '\n'
         'class Kind(NamedTuple):                # ── EMBER_F_20270101 ──\n'
         '    name: str                          # as people know the strategy\n'
         '    strategy: str                      # the licence that may fetch the days names it\n'
         '    store: Path\n'
         '    parts: tuple                       # what "ix" may say\n'
         '    day_bytes: int                     # one day of one index\n'
         '\n'
         '\n'
         'SPHINX = Kind("Sphinx", "SNX_V1", STORE, INDEXES, LINE_BYTES)\n'
         'EMBER = Kind("Ember", "EMC_V1", DATA_DIR / "ember_days", ("N1", "N2", "S1", "S2"), 7 * 375 * 8)\n'
         'KINDS = {"sphinx": SPHINX, "ember": EMBER}         # by the first word of the address\n'),
        ('def may_run(entitlements: dict | None) -> bool:\n',
         'def may_run(entitlements: dict | None, kind: Kind = SPHINX) -> bool:\n'),
        ('    return "*" in s or "SNX_V1" in s\n',
         '    return "*" in s or kind.strategy in s\n'),
        ('def check(blob: bytes, today: date | None = None) -> dict:\n',
         'def check(blob: bytes, today: date | None = None, kind: Kind = SPHINX) -> dict:\n'),
        ('        if type(rules) is not int or not 1 <= rules <= 9999 or ix not in INDEXES or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:\n',
         '        if type(rules) is not int or not 1 <= rules <= 9999 or ix not in kind.parts or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:\n'),
        ('            if day in days or len(base64.b64decode(lines, validate=True)) != LINE_BYTES:\n',
         '            b = base64.b64decode(lines, validate=True)\n'
         '            if day in days or len(b) != kind.day_bytes:\n'),
        ('                raise ValueError(f"the lines of {day}")\n',
         '                raise ValueError(f"the lines of {day}")\n'
         '            if kind is not SPHINX and any(map(math.isinf, struct.unpack(f"<{len(b) // 8}d", b))):      # ── EMBER_F_20270101 ── (NaN = not known)\n'
         '                raise ValueError(f"the numbers of {day}")\n'),
        ('    except (ValueError, KeyError, TypeError, OSError, EOFError, zlib.error) as e:\n',
         '    except (ValueError, KeyError, TypeError, OSError, EOFError, RecursionError, zlib.error) as e:      # ── EMBER_F_20270101 ── (RecursionError)\n'),
        ('def _meta_file(rules: int) -> Path:\n'
         '    return STORE / f"rules_{int(rules)}.meta.json"\n',
         'def _meta_file(rules: int, kind: Kind) -> Path:\n'
         '    return kind.store / f"rules_{int(rules)}.meta.json"\n'),
        ('def _part_file(rules: int, ix: str) -> Path:\n'
         '    return STORE / f"rules_{int(rules)}_{ix}.json.gz"\n',
         'def _part_file(rules: int, ix: str, kind: Kind) -> Path:\n'
         '    return kind.store / f"rules_{int(rules)}_{ix}.json.gz"\n'),
        ('def store(blob: bytes, now: float | None = None) -> dict:\n',
         'def store(blob: bytes, now: float | None = None, kind: Kind = SPHINX) -> dict:\n'),
        ('    got = check(blob, datetime.fromtimestamp(now, IST).date())\n',
         '    got = check(blob, datetime.fromtimestamp(now, IST).date(), kind)\n'),
        ('        STORE.mkdir(parents=True, exist_ok=True)\n'
         '        os.chmod(STORE, 0o700)\n'
         '        m = meta_of(rules) or {"rules": rules, "parts": {}}\n',
         '        kind.store.mkdir(parents=True, exist_ok=True)\n'
         '        os.chmod(kind.store, 0o700)\n'
         '        m = meta_of(rules, kind) or {"rules": rules, "parts": {}}\n'),
        ('        _write(_part_file(rules, ix), blob)\n'
         '        _write(_meta_file(rules), json.dumps(m).encode())\n'
         '        have = sorted((int(p.name[6:-10]) for p in STORE.glob("rules_*.meta.json")), reverse=True)\n',
         '        _write(_part_file(rules, ix, kind), blob)\n'
         '        _write(_meta_file(rules, kind), json.dumps(m).encode())\n'
         '        have = sorted((int(p.name[6:-10]) for p in kind.store.glob("rules_*.meta.json")), reverse=True)\n'),
        ('            _meta_file(n).unlink(missing_ok=True)\n'
         '            for x in INDEXES:\n'
         '                _part_file(n, x).unlink(missing_ok=True)\n',
         '            _meta_file(n, kind).unlink(missing_ok=True)\n'
         '            for x in kind.parts:\n'
         '                _part_file(n, x, kind).unlink(missing_ok=True)\n'),
        ('def meta_of(rules: int) -> dict | None:\n',
         'def meta_of(rules: int, kind: Kind = SPHINX) -> dict | None:\n'),
        ('        return json.loads(_meta_file(rules).read_text())\n',
         '        return json.loads(_meta_file(rules, kind).read_text())\n'),
        ('def part(rules: int, ix: str) -> tuple[bytes, dict]:\n',
         'def part(rules: int, ix: str, kind: Kind = SPHINX) -> tuple[bytes, dict]:\n'),
        ('    if ix in INDEXES:\n',
         '    if ix in kind.parts:\n'),
        ('            one = ((meta_of(rules) or {}).get("parts") or {}).get(ix)\n',
         '            one = ((meta_of(rules, kind) or {}).get("parts") or {}).get(ix)\n'),
        ('                blob = _part_file(rules, ix).read_bytes() if one else b""\n',
         '                blob = _part_file(rules, ix, kind).read_bytes() if one else b""\n'),
    ],
    'license_server/strategy_defaults.json': [
        ('{\n'
         '  "BB_V1": {\n'
         '    "auto_square_off_time": "15:15",\n'
         '    "lots_leg1": 1,\n'
         '    "lots_leg2": 9,\n'
         '    "max_premium": 305,\n'
         '    "max_trades_per_side": 10,\n'
         '    "multiple_targets": false,\n'
         '    "session_end": "15:14",\n'
         '    "session_start": "09:15",\n'
         '    "sl_pct": 25,\n'
         '    "st_exit_gap": 0,\n'
         '    "tp1_pct": 15,\n'
         '    "tp2_pct": 80,\n'
         '    "tp_pct": 100,\n'
         '    "trailing_sl": false\n'
         '  },\n'
         '  "BB_V2": {\n'
         '    "auto_square_off_time": "15:15",\n'
         '    "max_premium": 305,\n'
         '    "max_trades_per_side": 10,\n'
         '    "session_end": "15:14",\n'
         '    "session_start": "09:15",\n'
         '    "sl_pct": 25,\n'
         '    "tp_pct": 75\n'
         '  },\n'
         '  "BB_V3": {\n'
         '    "bb_len": 20,\n'
         '    "call_bb_k": 1.5,\n'
         '    "call_cap": 800.0,\n'
         '    "call_from": "09:15",\n'
         '    "call_max_losing": 2,\n'
         '    "call_on": true,\n'
         '    "call_rsi": 70.0,\n'
         '    "call_st_len": 7,\n'
         '    "call_st_mult": 2.0,\n'
         '    "call_stop_pct": 15.0,\n'
         '    "call_until": "15:10",\n'
         '    "candle_min": 2,\n'
         '    "eod_square_off": "15:20",\n'
         '    "guard_from": "10:00",\n'
         '    "guard_on": true,\n'
         '    "guard_until": "11:15",\n'
         '    "itm_steps": 10,\n'
         '    "lot_size": 0,\n'
         '    "max_signals": 10,\n'
         '    "min_volume": 300,\n'
         '    "put_bb_k": 2.0,\n'
         '    "put_cap": 800.0,\n'
         '    "put_from": "09:15",\n'
         '    "put_gap_filter": true,\n'
         '    "put_gap_max": 0.0,\n'
         '    "put_max_losing": 0,\n'
         '    "put_on": true,\n'
         '    "put_rsi": 25.0,\n'
         '    "put_slow_arm_pct": 20.0,\n'
         '    "put_slow_min": 10,\n'
         '    "put_slow_st_len": 10,\n'
         '    "put_slow_st_mult": 3.0,\n'
         '    "put_st_len": 10,\n'
         '    "put_st_mult": 2.0,\n'
         '    "put_stop_pct": 10.0,\n'
         '    "put_until": "12:30",\n'
         '    "rsi_len": 14,\n'
         '    "weekend_buy": "15:21",\n'
         '    "weekend_cap": 500.0,\n'
         '    "weekend_gap_days": 2,\n'
         '    "weekend_on": true,\n'
         '    "weekend_quiet": 0.2,\n'
         '    "weekend_sell": "09:20",\n'
         '    "weekend_up": 0.4\n'
         '  },\n'
         '  "BRK_V1": {\n'
         '    "both_policy": "first",\n'
         '    "break_above": 180,\n'
         '    "dte_lot_mult": {},\n'
         '    "entry_first": "09:30",\n'
         '    "entry_last": "09:30",\n'
         '    "eod_square_off": "15:15",\n'
         '    "fallback_enabled": false,\n'
         '    "fallback_min_pts": 0,\n'
         '    "quantity": {\n'
         '      "lot_size": 65\n'
         '    },\n'
         '    "s2_enabled": true,\n'
         '    "s2_entry_first": "10:30",\n'
         '    "s2_entry_last": "10:30",\n'
         '    "s2_only_if_flat": true,\n'
         '    "s2_only_if_loss": true,\n'
         '    "s2_select_time": "10:25",\n'
         '    "select_below": 180,\n'
         '    "select_min": 0,\n'
         '    "select_time": "09:25",\n'
         '    "skip_expiry_day": false,\n'
         '    "sl_pts": 16,\n'
         '    "sustain_candles": 1,\n'
         '    "time_stop_min": 0,\n'
         '    "time_stop_need_pts": 0,\n'
         '    "tp_pts": 46,\n'
         '    "trail_gap": 0,\n'
         '    "trail_lock_pts": 0,\n'
         '    "trail_mode": "lock",\n'
         '    "trail_trigger_pts": 0,\n'
         '    "underlying": "NIFTY"\n'
         '  },\n'
         '  "EMC_V1": {\n'
         '    "arm_hyst_pct": 0.0075,\n'
         '    "arm_skip_from": "09:30",\n'
         '    "arm_skip_to": "11:00",\n'
         '    "blackout_no_entry": true,\n'
         '    "direction": "BOTH",\n'
         '    "dte_lot_mult": {},\n',
         '{\n'
         '  "BB_V1": {\n'
         '    "auto_square_off_time": "15:15",\n'
         '    "lots_leg1": 1,\n'
         '    "lots_leg2": 9,\n'
         '    "max_premium": 305,\n'
         '    "max_trades_per_side": 10,\n'
         '    "multiple_targets": false,\n'
         '    "session_end": "15:14",\n'
         '    "session_start": "09:15",\n'
         '    "sl_pct": 25,\n'
         '    "st_exit_gap": 0,\n'
         '    "tp1_pct": 15,\n'
         '    "tp2_pct": 80,\n'
         '    "tp_pct": 100,\n'
         '    "trailing_sl": false\n'
         '  },\n'
         '  "BB_V2": {\n'
         '    "auto_square_off_time": "15:15",\n'
         '    "max_premium": 305,\n'
         '    "max_trades_per_side": 10,\n'
         '    "session_end": "15:14",\n'
         '    "session_start": "09:15",\n'
         '    "sl_pct": 25,\n'
         '    "tp_pct": 75\n'
         '  },\n'
         '  "BB_V3": {\n'
         '    "bb_len": 20,\n'
         '    "call_bb_k": 1.5,\n'
         '    "call_cap": 800.0,\n'
         '    "call_from": "09:15",\n'
         '    "call_max_losing": 2,\n'
         '    "call_on": true,\n'
         '    "call_rsi": 70.0,\n'
         '    "call_st_len": 7,\n'
         '    "call_st_mult": 2.0,\n'
         '    "call_stop_pct": 15.0,\n'
         '    "call_until": "15:10",\n'
         '    "candle_min": 2,\n'
         '    "eod_square_off": "15:20",\n'
         '    "guard_from": "10:00",\n'
         '    "guard_on": true,\n'
         '    "guard_until": "11:15",\n'
         '    "itm_steps": 10,\n'
         '    "lot_size": 0,\n'
         '    "max_signals": 10,\n'
         '    "min_volume": 300,\n'
         '    "put_bb_k": 2.0,\n'
         '    "put_cap": 800.0,\n'
         '    "put_from": "09:15",\n'
         '    "put_gap_filter": true,\n'
         '    "put_gap_max": 0.0,\n'
         '    "put_max_losing": 0,\n'
         '    "put_on": true,\n'
         '    "put_rsi": 25.0,\n'
         '    "put_slow_arm_pct": 20.0,\n'
         '    "put_slow_min": 10,\n'
         '    "put_slow_st_len": 10,\n'
         '    "put_slow_st_mult": 3.0,\n'
         '    "put_st_len": 10,\n'
         '    "put_st_mult": 2.0,\n'
         '    "put_stop_pct": 10.0,\n'
         '    "put_until": "12:30",\n'
         '    "rsi_len": 14,\n'
         '    "weekend_buy": "15:21",\n'
         '    "weekend_cap": 500.0,\n'
         '    "weekend_gap_days": 2,\n'
         '    "weekend_on": true,\n'
         '    "weekend_quiet": 0.2,\n'
         '    "weekend_sell": "09:20",\n'
         '    "weekend_up": 0.4\n'
         '  },\n'
         '  "BRK_V1": {\n'
         '    "both_policy": "first",\n'
         '    "break_above": 180,\n'
         '    "dte_lot_mult": {},\n'
         '    "entry_first": "09:30",\n'
         '    "entry_last": "09:30",\n'
         '    "eod_square_off": "15:15",\n'
         '    "fallback_enabled": false,\n'
         '    "fallback_min_pts": 0,\n'
         '    "quantity": {\n'
         '      "lot_size": 65\n'
         '    },\n'
         '    "s2_enabled": true,\n'
         '    "s2_entry_first": "10:30",\n'
         '    "s2_entry_last": "10:30",\n'
         '    "s2_only_if_flat": true,\n'
         '    "s2_only_if_loss": true,\n'
         '    "s2_select_time": "10:25",\n'
         '    "select_below": 180,\n'
         '    "select_min": 0,\n'
         '    "select_time": "09:25",\n'
         '    "skip_expiry_day": false,\n'
         '    "sl_pts": 16,\n'
         '    "sustain_candles": 1,\n'
         '    "time_stop_min": 0,\n'
         '    "time_stop_need_pts": 0,\n'
         '    "tp_pts": 46,\n'
         '    "trail_gap": 0,\n'
         '    "trail_lock_pts": 0,\n'
         '    "trail_mode": "lock",\n'
         '    "trail_trigger_pts": 0,\n'
         '    "underlying": "NIFTY"\n'
         '  },\n'
         '  "EMC_V1": {\n'
         '    "dte_lot_mult": {},\n'),
        ('    "ema_fast": 7,\n'
         '    "ema_slow": 20,\n'
         '    "entry_cutoff": "14:00",\n'
         '    "eod_square_off": "15:15",\n'
         '    "expiry_entry_cutoff": "13:15",\n'
         '    "expiry_sl_pts": 18,\n'
         '    "fill_mode": "next_open",\n'
         '    "first_candle_cross": true,\n'
         '    "lot_size": 0,\n'
         '    "max_losses_per_day": 4,\n'
         '    "max_trades_per_day": 0,\n'
         '    "opt_check": "intrabar",\n'
         '    "opt_min_bars": 0,\n'
         '    "opt_tf": 5,\n'
         '    "opt_warmup_sessions": 3,\n'
         '    "rearm_after_tp": true,\n'
         '    "sel_pick": "highest",\n'
         '    "sel_prem_max": 200,\n'
         '    "sel_prem_min": 150,\n'
         '    "skip_expiry_day": false,\n'
         '    "sl_pts": 31,\n'
         '    "spot_tf": 5,\n'
         '    "tp_pts": 100,\n'
         '    "trail_gap_pts": 15,\n'
         '    "trail_on": false,\n'
         '    "trail_trigger_pts": 20,\n'
         '    "underlying": "NIFTY",\n'
         '    "warmup_sessions": 5,\n'
         '    "xover_exit": true\n',
         '    "lot_size_n": 0,\n'
         '    "lot_size_s": 0,\n'
         '    "morning_on": true,\n'
         '    "pause_on": true,\n'
         '    "sensex_expiry_on": true,\n'
         '    "trap_on": true,\n'
         '    "trend_on": true,\n'
         '    "turn_on": true\n'),
    ],
    'monitor_server/support_labels.py': [
        ('        "lots": "Lots",\n'
         '        "dte_lot_mult": "DTE × lots",\n'
         '    },\n',
         '        "lots": "Lots",\n'
         '        "lot_size_n": "NIFTY units per lot",\n'
         '        "lot_size_s": "Sensex units per lot",\n'
         '        "dte_lot_mult": "DTE × lots (0 = skip)",\n'
         '        "sensex_expiry_on": "Sensex on its expiry day",\n'
         '        "pause_on": "Pause",\n'
         '        "trend_on": "Trend",\n'
         '        "turn_on": "Turn",\n'
         '        "trap_on": "Trap",\n'
         '        "morning_on": "Morning put",\n'
         '    },\n'),
    ],
    'monitor_server/support_schema.py': [
        ("                        'text': 'The tests, what did not work and the rules for PAPER: BRK_V1_Strategy_Bible_20260902.pdf.'}]}],\n",
         "                        'text': 'The tests, what did not work and the rules for PAPER: BRK_V1_Strategy_Bible_20260902.pdf.'}]}],\n"
         " 'EMC_V1': [{'title': 'Mode and size',\n"
         "             'items': [{'kind': 'field',\n"
         "                        'label': 'Mode',\n"
         "                        'helper': 'OFF: no new trades. PAPER: practice. LIVE: real orders. Counts from the next trade.',\n"
         "                        'ctls': [{'ctl': 'mode', 'options': ['OFF', 'PAPER', 'LIVE'], 'path': 'trade_execution_mode'}]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'Lots',\n"
         "                        'helper': 'For every trade it takes. Counts from the next trade.',\n"
         "                        'ctls': [{'ctl': 'number', 'min': 1, 'path': 'lots'}]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'NIFTY units per lot',\n"
         '                        \'helper\': "0 = the contract\'s own lot, 65 units. Only multiples of it can be traded.",\n'
         "                        'ctls': [{'ctl': 'number', 'min': 0, 'path': 'lot_size_n'}],\n"
         "                        'when': [['edition', 'eq', 'F']]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'Sensex units per lot',\n"
         '                        \'helper\': "0 = the contract\'s own lot, 25 units. Only multiples of it can be traded.",\n'
         "                        'ctls': [{'ctl': 'number', 'min': 0, 'path': 'lot_size_s'}],\n"
         "                        'when': [['edition', 'eq', 'F']]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'DTE × lots (0 = skip)',\n"
         "                        'helper': 'Trading days to expiry : times the lots, like 0:2, 3:0. 0 = no new trade that day. Days not '\n"
         "                                  'listed trade the lots above. Counts from the next trade.',\n"
         "                        'ctls': [{'ctl': 'json', 'hint': 'DAYS:LOTS pairs', 'path': 'dte_lot_mult'}]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'Sensex on its expiry day',\n"
         '                        \'helper\': "On the day Sensex\'s weekly contract ends, Ember trades Sensex instead of NIFTY. For DTE × "\n'
         "                                  'lots that day counts as 0.',\n"
         "                        'ctls': [{'ctl': 'select',\n"
         "                                  'options': [['false', 'Off'], ['true', 'On']],\n"
         "                                  'vtype': 'bool',\n"
         "                                  'default': True,\n"
         "                                  'path': 'sensex_expiry_on'}],\n"
         "                        'when': [['edition', 'eq', 'F']]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'Pause',\n"
         "                        'helper': 'Calls are unusually cheap against puts and the index has not run yet: it buys a call. The '\n"
         "                                  'other way round a put. 09:55 to 13:00, once a day each side.',\n"
         "                        'ctls': [{'ctl': 'select',\n"
         "                                  'options': [['false', 'Off'], ['true', 'On']],\n"
         "                                  'vtype': 'bool',\n"
         "                                  'default': True,\n"
         "                                  'path': 'pause_on'}],\n"
         "                        'when': [['edition', 'eq', 'F']]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'Trend',\n"
         "                        'helper': 'The 5-minute averages point up, the crowd leans to puts and calls are not dear: it buys a '\n"
         "                                  'call. The other way round a put. 09:49 to 13:00, at most 3 a day.',\n"
         "                        'ctls': [{'ctl': 'select',\n"
         "                                  'options': [['false', 'Off'], ['true', 'On']],\n"
         "                                  'vtype': 'bool',\n"
         "                                  'default': True,\n"
         "                                  'path': 'trend_on'}],\n"
         "                        'when': [['edition', 'eq', 'F']]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'Turn',\n"
         "                        'helper': 'A washed-out morning turns up, or everybody has paid for puts and the index makes a new high: '\n"
         "                                  'it buys a call. The other way round a put. NIFTY only, 10:00 to 12:45, target 100%.',\n"
         "                        'ctls': [{'ctl': 'select',\n"
         "                                  'options': [['false', 'Off'], ['true', 'On']],\n"
         "                                  'vtype': 'bool',\n"
         "                                  'default': True,\n"
         "                                  'path': 'turn_on'}],\n"
         "                        'when': [['edition', 'eq', 'F']]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'Trap',\n"
         "                        'helper': 'Puts only: a gap down is bought back, a level does not hold, or a high at R1 is sold. NIFTY '\n"
         "                                  'only, 09:20 to 13:00, at most 2 a day, out after 90 minutes.',\n"
         "                        'ctls': [{'ctl': 'select',\n"
         "                                  'options': [['false', 'Off'], ['true', 'On']],\n"
         "                                  'vtype': 'bool',\n"
         "                                  'default': True,\n"
         "                                  'path': 'trap_on'}],\n"
         "                        'when': [['edition', 'eq', 'F']]},\n"
         "                       {'kind': 'field',\n"
         "                        'label': 'Morning put',\n"
         "                        'helper': 'Only on expiry day, between 09:19 and 09:34, after a calm day: it buys a put. Target 100%.',\n"
         "                        'ctls': [{'ctl': 'select',\n"
         "                                  'options': [['false', 'Off'], ['true', 'On']],\n"
         "                                  'vtype': 'bool',\n"
         "                                  'default': True,\n"
         "                                  'path': 'morning_on'}],\n"
         "                        'when': [['edition', 'eq', 'F']]},\n"
         "                       {'kind': 'note',\n"
         "                        'text': 'It buys weekly options, one at a time, a call or a put. Mode, lots and DTE × lots count from '\n"
         "                                'the next trade, the rest from the next trading day. The app watches the exits: keep it '\n"
         "                                'running.'}]}],\n"),
        (" 'EMC_V1': ['EMC V1', 'EMA 7/20 spot→option'],\n",
         " 'EMC_V1': ['EMC V1', 'NIFTY + Sensex expiry, against the crowd'],\n"),
    ],
    'scripts/gen_support_schema.py': [
        ('# Two forms show only mode, lots, DTE × lots and the target; the portal has never shown a form for them.\n'
         'MODE_ONLY = {"ORB_V1", "EMC_V1"}\n',
         "# One form shows only mode, lots, DTE × lots and the target; the portal has never shown a form for it. (── EMBER_F_20270101 ── Ember's card of Edition F is shown, as Sphinx's is)\n"
         'MODE_ONLY = {"ORB_V1"}\n'),
    ],
    'scripts/mutation/prove_kills_kill_switch.json': [
        (' "meta": {"fence": "KILL_ADAPTER_TESTS_20261126", "module": "app/execution/kill_switch.py", "suite": "app/execution/test_kill_switch_adapters.py", "deps": ["app/api/telegram_api.py", "app/core/engine_registry.py", "app/core/ha_engine_registry.py", "app/db/scalp_v3_repo.py", "app/db/scalpv5_repo.py", "app/db/trades_repo.py", "app/engine/bb_options/bb_tick_engine.py", "app/engine/bb_v2/bb_tick_engine_v2.py", "app/engine/brk/brk_manager.py", "app/engine/brk/brk_runtime.py", "app/engine/emc/emc_manager.py", "app/engine/emc/emc_runtime.py", "app/engine/ha_options/ha_tick_engine.py", "app/engine/ic/ic_group_manager.py", "app/engine/ic/ic_live_core.py", "app/engine/ic/ic_runtime.py", "app/engine/orb/orb_manager.py", "app/engine/orb/orb_runtime.py", "app/engine/scalp_v3/scalp_v3_manager.py", "app/engine/scalp_v3/scalp_v3_selection_loop.py", "app/engine/scalpv5/scalpv5_manager.py", "app/engine/scalpv5/scalpv5_selection_loop.py", "app/engine/tma/tma_selection_loop.py", "app/engine/tma/tma_trade_manager.py", "app/engine/tma2/tma2_selection_loop.py", "app/engine/tma2/tma2_trade_manager.py", "app/engine/tsg/tsg_live_core.py", "app/engine/tsg/tsg_manager.py", "app/engine/tsg/tsg_runtime.py", "app/engine/vet/vet_manager.py", "app/engine/vet/vet_selection_loop.py", "app/jobs/scalp_live_eod.py"], "source": "mutmut 3.8.1, 26 Nov 2026: mutants of kill_switch.py that main\'s suites did not kill (survived or no tests) and test_kill_switch_adapters.py kills (TD-074)"},\n',
         ' "meta": {"fence": "KILL_ADAPTER_TESTS_20261126", "module": "app/execution/kill_switch.py", "suite": "app/execution/test_kill_switch_adapters.py", "deps": ["app/api/telegram_api.py", "app/core/engine_registry.py", "app/core/ha_engine_registry.py", "app/db/scalp_v3_repo.py", "app/db/scalpv5_repo.py", "app/db/trades_repo.py", "app/engine/bb_options/bb_tick_engine.py", "app/engine/bb_v2/bb_tick_engine_v2.py", "app/engine/brk/brk_manager.py", "app/engine/brk/brk_runtime.py", "app/engine/emc/ember_manager.py", "app/engine/emc/emc_runtime.py", "app/engine/ha_options/ha_tick_engine.py", "app/engine/ic/ic_group_manager.py", "app/engine/ic/ic_live_core.py", "app/engine/ic/ic_runtime.py", "app/engine/orb/orb_manager.py", "app/engine/orb/orb_runtime.py", "app/engine/scalp_v3/scalp_v3_manager.py", "app/engine/scalp_v3/scalp_v3_selection_loop.py", "app/engine/scalpv5/scalpv5_manager.py", "app/engine/scalpv5/scalpv5_selection_loop.py", "app/engine/snx_v1/sphinx_manager.py", "app/engine/snx_v1/sphinx_orders.py", "app/engine/tma/tma_selection_loop.py", "app/engine/tma/tma_trade_manager.py", "app/engine/tma2/tma2_selection_loop.py", "app/engine/tma2/tma2_trade_manager.py", "app/engine/tsg/tsg_live_core.py", "app/engine/tsg/tsg_manager.py", "app/engine/tsg/tsg_runtime.py", "app/engine/vet/vet_manager.py", "app/engine/vet/vet_selection_loop.py", "app/jobs/scalp_live_eod.py"], "source": "mutmut 3.8.1, 26 Nov 2026: mutants of kill_switch.py that main\'s suites did not kill (survived or no tests) and test_kill_switch_adapters.py kills (TD-074)"},\n'),
    ],
    'scripts/test_settings_fields.py': [
        ('    "EMC_V1": """\n'
         '        dte_lot_mult json\n'
         '        lots number 1//\n'
         '        trade_execution_mode mode""",\n',
         '    "EMC_V1": """\n'
         '        dte_lot_mult json\n'
         '        lot_size_n number 0//\n'
         '        lot_size_s number 0//\n'
         '        lots number 1//\n'
         '        morning_on select false|true\n'
         '        pause_on select false|true\n'
         '        sensex_expiry_on select false|true\n'
         '        trade_execution_mode mode\n'
         '        trap_on select false|true\n'
         '        trend_on select false|true\n'
         '        turn_on select false|true""",   # ── EMBER_F_20270101 ── two lot sizes, Sensex\'s expiry day and the five ways in\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/backtest/emc/ember_data.py': ('c5e8ee535aef032f', False,
    ('c-oa(|8Cnx68@i0v5?UVnKFzVCvBnBDO_8@1((=`<-4>H1ePLK5+RCYxs+wq5O5E1Pk2vq-^?z5Nph1jTAN%hcjw3V&CU#SBBnvOlxg%b$n%$UT}oBHl&cW`Pi5gpK^b`Y);h6H#DD+uZ~P~QpMD<R`tSW${a4@jPy46UxP5o^;`P}N4klds'
     '|2h@DA+6AJ#W0G?I7`L*fhc4UDN!z@P-RxgNQ6NeB~poOCayoczxz$#UW{a_<b$wj_KPe{wvK1@dcDt!pyYQeIe9V-EMi)2ORLarSY(@s_lncG61Gg|aVlF{CAd{k%Mn2##VUv-UL9z;f|V4r7&5scPU|6S6Kq`(C^5<xar*EKtJc<1>BCFK'
     '!<D%PVzY?D1+OCl5d~WjW-F*UE3%bK_hf`v(P+LdWdUKstcYNcxKuKkxfsZUxFEw=(;|b5DpNV0U_-EVMJgo>I+fduO%ap>ONi&jmRU}A*Sm@{aj~8YIIS<>3tQ^}Hv~ng#3n8m#_Z3a_-Qrw%z4Y}$pG5KX#}q<U<3#$vP~)y*qw~7q*Aog'
     'K&!^9z3OA5LagBC%Gr8>Rh&X)r57#>c2Z^PN@A=ju?Q68cU-LytUeENqYq6tR-;*AvWEFQ>kh+Odn2xa28mr}u#|woMG?;zCEQa$ej97#YvrpT1y28zg$FyV3+XrG(lrj{P1k9PEyEy5lw&l8m)Nq{fviRfXAwNFb%ptgWa|OK7K`rtvvo;3'
     '_#$5ASwTQfvoc`aEz6AknZ#2)AE=UL3|yKgbnglpiDXg+dQ!Q~*^qk5C8P_c38r1eVd;vGFoP>@*t|jFio11A5C56szTPoiuktN{Jk2e=D58Q_;oJkxtL0m8XHr}ppYFBinO8?2u7)F5eE$2*$Du1^p24i*M5Ngt!9cu!-9J6D)Vhq5>V0;r'
     '&sHZSMo}|g^V|c^tI3+~Az?5ewiVK{t}i|fN8(&O_O5#a(POY6O7%u`HyU1#hQIc9*5{kstEXo%Q!wlOhuhJee|7O&J(GN66Bb<YgDcJ)^UCPTtLN?n|D1@8l*?pWgFa}O!YTp&U_@$-hQn*D|EAyXdwubjKPO_H5;^DbJt79s$l<Vwu{suQ'
     '7MYUt8__9T1mGUABhAuk{{bfIw`c(hkupe$_RLoqS(f$b;`Sf@#U13bzk{x?UiY1+g*xpIPTz2}K0U(~g-2R-M4KsZ6%<R6WZ4qfw<0+czNU>&50s5yC?E2;KvY#_0o)_Z#A)e>7w<R#QN$Ah<hrW^NLyvn%Fqys(j7%*A~Za84<bXuxDXsi'
     '24ZZ735?@vJGxj8cEoNFSC!6$7G&bHGPpr7QA})-A)bkuM<G23ja2kAhmB_5yvWwM^5(L%wKfh#$H!egt&j)_sTeEZRz@~0l%}41kRe33XF%r1;pLsUyt()|99<6WM?lIi*143*eilA+cCL7F3b@r1?z3dQlKZ1s%p>Cc?ae1KE&cFx1uhP6'
     'hhkpjejJ_uBrdM6VC3_k0C#&nRueM0<9IV!0xU^lJC3#QVrZ_&ymKKFKx;e^Gib*{%=d})Wfc!JG@khXwK8GDHz@FH71xLzh{TAKMosOCmd<<;rvMsuNlPD5Rgxtv@x>qLgY_%0lF?kTXSV~ZSXP(>N*N~DaH+m>I-o8$nK{Q|Nr%0PDPaMU'
     'qp6<<<-!Adg2-k>(UngYz%8F|ZwcTj^M1OeKMYr1p1J17K)UbSI_)r-Pj#@mbj+V$V=t!xv;yb~+wtmGkG<4jgckNFUJv*z8Z(LMJQ`E1oJ=Tm#t(xEH1Px3heEaY;reR$>u|Jdhms}}d8TuaD)+#yNkmB@Yu())X;Eu$zS3tXnB55Qxch<t'
     'C*slUHsBN}Pl8bD)CCC{#iCtfSayjvYSbT?GdnufR~)<=8#K0sZ*Gyda@^JlOgnlfiB30kR>0{-bn4Ms6v?)gE%wu=IzY9($MQvelBx04as3A!^w<6z#}8yX!{&%z2L35t>Pdb|Q@ps8D+M?rNTlN3xnBCyhim^5WCMSl!{vk0EdGeIDAr;@'
     'Qd(IeOOXYgvK>L3gGg%RdVJo@!wHRO)*cx3COfCahB8=6ze>i9`v@BhoI^hX^uY#~Koq-_n9^8_q9Sbtn6f%C9kQh!W6sd%o^dN~bp?qZXm{F|ckEhB>st@$bN!rBBag2+S+d)bcoa39y+gWNkm!s6W5_9|$e8K4qy%8EQ0elldRRM8V}jfU'
     'smUIZ7pn||tDq!Aq*~fN+UWSDjla&ztg?059Q<8F1K$@QpbV5Q5EHs+LId-msbJPQ5r+<NT{e)4ztcXycZot8F-z!~c+n)>HW~CBqS$sSz7;rko{LlO%^L?dulkM_x`isvvHWayfTvb4;7okXX}OM4_%+eLJ9^sH@v_J^s9e)+9UwReQJ9D8'
     '=qTX&bpwAWN_Ms;lZzX-LMf_|J4(Yv;6I_XA~6GXa0GB-)=M+-$cZvJd{@<4oz)`oqo_0AL%i2ZP34TT^vBLzBI#~#Z1BxgeDm9`cfc~Ayv}b?k`<W}!@>T1@x;EZUIf`rrYNUj$43rQi<RA7dK@9pG+PtRc!G9{rm54Gj1AreYioNlAaWoi'
     ')nRF*XckXF^=f?rk6s)((;C2|7zCj8yQZ#uR`HN6LGK~==n7yKM@UIK!GG2SZ>rqQrhCG3LfevKKl0M(toNAizI`lqJrnr9#e19_lG5EYy`7Hmu7AOkCgX1<NLA*6lt3r<qzZY~^cwg&LhvIx<3j2{ya?`P2mN(|+A?A>F{C&@M;X}TxY2oD'
     'g>~{WKaJ>+Ln?PWyaYF>S4LT>NsJp+sk(VW(@w?1YU6J=+zGXy0+(wigf|Y)T;0J2rlvzaq;yj&FXE6gG+i8W>C&!ixNn9W(^$(B7t93?C>xvuh9AKk%QnXhHF+{lGH@cJ%vOA61gRd&sA&=;Dx+F2rIUl7s&32*D4iwZcib?CHP6NPi89bM'
     '4T#|@lTtHk?LDSc2YnmJdisi{n*w%X9fX8O>b!Vi5uUxW3z-)-<Z(QihFK(uNc|rkb}h(qN&GdAbj38m2{aJXEKAs{J>8H|y#qwI8e!~J4e9BcYL^OvSZwa;HR-sgHr_!=Z(OcD*fBCU=FShfZZ#P})evl`!<eeQSG67CU#J%^DN9Yo*_-b;'
     'OLeuYx#ofrn<9hgdLE&YS`bmj%;8Y7?+0TVdwl3tl6FGIc15e+;(2v<$jlxOTyZurmVdH}L;ZPf7(VJ54!6(1PCUgF4yaCDy%|wEHQQcq$21~z0+Q)I1l3}o8so<_a$C&`_B>a5%-6KS1i6Fo0A^8ZT(cA*h>voXU_`}0kmy=&pcgWW@?@gA'
     '?v$@M1iBm}bTgD)p}t%q4mc2h5%4O{P<o}gmqtNRkk~B>xMX+3hCw&&G8LtE>4RI<9JGGxyfru4xB40@(&=RS_g#RPd6?4OY!wrK_`o0C4S(U}^*IS$P>P4Yfnwop(gym22}nX;cHeNCG+G*z!>0j<SJQ_xt!(286yy4;D~t(xre4+gAjHt6'
     's;OOB0(gxc>hg8Bw+Il@S;4%a*TB)F5o=y;98CfnFIPl0Z?4W&f-}VCRzS;JhOA_yDQXO@_lw%D;}s0^qcQGhl#@4~VcN!U#=#S02Ru0ZWz>kH@qSz$B1TgU)Eaf-=*=Ey27=wFgnjn?8y6|EScpV~;=cOYBBQrNqlBZWX?51+z4l8dgf6N3'
     '$pRV89W7WV16+0@345j!hNeJfN*|rb7p`b6f0&aU$;H_T*@nonU2$TjMe%9S?ve$fRfcR)>ad$<#Nj{Gu-dK;rtmR}P<+p|9kv=AjjhwIr(_9d2I~ZwDCo3;jqb;T*W~gscebniT_0qeCf$!;PbOWt5S<%0+hdzIcPcqp3~Xjv4HLH(9>+O1'
     '{A;M~sEJcs1$QKsao_Hd`*LHl)C8HUwcq13A?8ro2akdCx9UJ;CUu~3q{~5I7%z#14+qVQ*7JrDf2^~zN;PT*fSe5zs_#ByP5DXl&8Hg)^wUYVwyfy;PIS894xJVzYOQoS*L<sM(IhShIuC8Wx_EgUE`76Zpq6UC*t9h$S5B8DCJ62kWpE_?'
     'b)(-`Q-&rjag2v9(ckA*1Vt=PIG?0Wa|*4T3TwxK57okh!oa>4?*xApZ2<2y1%(F9k`^C4*>CPLid4`j3&E?W=%i=dJ4Z37bspD_Ad617$MJYDmlC1|p60ys89ZNz+a1)_7}c;m$cA~r>g&G2UFUF(Rdwd-45!9q4O_bf%1u@*W#n^J<Q(>V'
     '49kp;R%7`lUEa6DzPYB`G3MA5+m~{Co&>9D6o}<O*mO)T>4dBfjHTmD#(gd_u><>y0AoIdQJv;1{dK@}`@0s?-wP&n?rHv!L`;QNxQKzgMNoe;Fe?a~>=@*^$dSHMB47PehWd+ZG<Du;;I_-R^k`RE>Ck*kRIB+owBH6XmSSDmykuQXS1-?U'
     'yZ1BFY)&_T8fskbjka5tKL_dZI-Zr=igJ_;^Y>G$6A`AJ-t4SR&@ST;<r%}Z0#p}N5z53A@fANO^dYrssZzz9t#yae{1cbDuwvNiGDB4l_d2XIZDyZ#x2d^XRV8fd%H*&PA9vK*b~-m-sk%{*-(i<f&)D3|Dsylfdq1|Sj?s?!*xZ}1U8+v='
     'z2?&q@8?+m1G0uU)&')),
    'backend/app/backtest/emc/ember_runner.py': ('72d546e81a503342', False,
    ('c-p;O{c_t#a{r%CF^8=y0$!M=?Dg&)ZEi)j<Xb1Ud}Zm*x20mCAOe(d0s$HT^>JKQ<*z(ID({m2^C<Tu>0kHEV89RAn_P00tiZucPfvGGf5YFXi+FmS7Ri%%v3P>#Cas$%>3mB6f00&EwJeIX8Z7R6-}JswfB%nvrT<gM?_V8%jNU{~hfjYP'
     '9t;o6xPNx^_`7Gn3uwaY=+6hrI|d9dRL4oyWM!e=jFbRW<xDkKsVdT28p+dopibVtIr~}Nrs;KlugV4H*P*&7mzP(~3q^}DKZ)<vX<F3jUB4!L%G<)Mn3hFT#nVR7VQ8J1q_U!J(l}9moi<HYT&kMiMCsiktL~$+2nOnmATt&!u2Nc|K#a7w'
     '%!<?@#k8zaB1FiD)D8Vg2!&}}Bv?tSWLgq8aXT%WFY}nsZYR(fy?;UPvs%rvJXO=Hbb4LO0>P3nDH1w-sfX!kNh*)GM1u4tt?o4`35TQv0Y5H_+R(Mk6C$#l$v4zL4%B6-no=1)M|8NB!=bvpDr-=p;1_0=%G!<T5VNu(#G0!CON3G%50pBh'
     'GZU}UI!lO07ttbauJ{BMk^XU6<o6@H=^(jKJ~KO1v#Ok{17g-fkt}@=F5hOfv`UHCbb=>5k5&XBF}PYR>nEqjC#T1M0T6=E2;hHqfqgwtheXV}#=*xbX31gLPlrQAN0<};XutIFJS&z>YWb)Mm=#HSH&CBC;>hA5oEOxesl(+ZP#;=M<Y)n('
     '{=mF`rhE~|fas9Uuyu14H?5S4Gy+N4L@on<ige0vMoN*`5DNET%VOE6Dx(WRa#Yn#i-Zs>s^fxK|F^Uv`o*;t8-Yb!7P%27K2_=!F;$<GBr?uKnq-ZkBya;yiE`7F&v>0KnpU=Rx-vDGqh-Nf6%xa(3nh~m_e2z$XOZWlFn%TNt?tvfA_0uA'
     'aXr<H6ozn&E;-#Ss1kxgM^Q!D2(kE1&57R^B#ddEHff?y`An%dS)SJ*MxNcI#Es>>+_gI9``^g*S)_%L1T7!&4139)zAWNA#JLu{w27<Bv|$xhE~i%`qE_0u>w5R^lse6`#Uj3>jcffB73xX*qo#8&Qa<UDSf}Dk@S$mS0CvIc!y$7Lj@MV%'
     'ydEhMdy=DyD8e^XU$9p^iUAQdjmdMR^0Fc9{wDj|AGI3NZD~r9JX%M?Aukpo04GN3`{(WkPlpb4rpD9fayNjo7Hgv959*)e0$1S&oWOVaP4bjuD;76VT*C9)6jzj{R<%~riz*|r%d<I=h9(n4Ew8gO&&yk_Lg^s<7C@C>W%YHmfVh>7rEX&+'
     'a}j8ge6Li}q?i<u%5Kz3i#$;woi!tM$0)8xsxuC4+C3<KSzE-H9O@ISOXMe!He@PijeGB3&<-?esZx}!(w9|20;WfcMBR`a(1y#RflzDRpwILJG&9M!=yjvvaEIxx7)8cE<2gOiEl#rdQh6|85lu;JvfZpSZ?9r~nt2)*B2f)n&0^5&F~6f|'
     'wrrMF8bvCbFUpGWDF_A|zq;4cV^wON>d$%Bq|eOH<uXeI5O$yDab3fz%1b*$;+Um*J27ptdFsqc$?Vby-TEe$NzMHNR$otf9p`y`k<+xJY)ZoYj_4Jt4=hA+u1`YNe_*W@sVlR%weKJ`{(jATQURDwe|F7gojA~vXV1GJ@lPXH9(Sx=66?(Z'
     'whWP&4}y{;?R>q(7G7{?Fd2WpJezg3s7-q4_1=9ri%v+0NgMpS|9wN+XT-{_mK(~TPD6Ea{3+UejNW|w@Sb*gIwVc=JX9VO$m8L`<KYip@73Y!e~FF`e?FxN2V~SA+;mFny-4CpOe{<C73mrl;%CG5KIt0_8)x0HIoTc_jY$oXmd3TE+ub{S'
     'b4G5k!Qi`x5fJB2@3LGN#X&;dXf4p|9UZ?p{L{O$(-GZ6(jH^Adi03B&NuH4&m!}d$j}-OZ={9;CQWNYXzb}=xb8)-K74ow+?wSgPyK7Ywb!A#!A&>N26PGMwI8T#Mw$x7CMMJF-@x@Q^C0L&Z%@wt=RmTe5nl)zXE*#e?>-#<FLs#aW!wPH'
     '+1vNW0ONZgY9wZw6qr{o8!zbn@$lnW^y$OLBg|QOi+EY5L@Do&{6N#1iX;RhXZ(PXWmWJ1{_>1?Art5?{U#r>ASuDndwGOM=B<0Z-alED)#Lvv4u#I3(MLT<gy(r=lxosH@W3BW%Q-pC8L1{RPED0vz~`u!)hs51=a(0MO`)#xj3n`Nag`N!'
     '3@R897zPJh0fD`rUz9l+sixxL&EFtgwVbC#6Om#}or$#PHT`C4@`wm!J0r=+$%dY6hX@RXPz`w>#AauN&9n=vCKQa4J?G)c?i(WJykCoR<u9sqo-OBr9C7h$foR9ff+0VXI4O6!<(EQyqK}+4-Q!?j>ohz{8lrY-@wvHg*O3DtF<1LOPcQig'
     '37_ZfQxYtc>KDbLh`&G=KjQ`c(Ks`>B`N$Wzo(xTDtly}3r;-!Uz7wz!o?<KG-<(budaH)#gVg=nn-}cBk}wqyIhtOa=<Sg@!h7EZ{nQJ<MIZy({9`?S(Dqcx+c$qZfNMRPF=-N7}{gOi-LDq6uIUDHXg{<Q{w?|z9>@S-L4h$_%4bQ(&cr!'
     'Em322LIH)HH;Zq|3Le9QGcT*Mb}(Qc#ZS^%OqP30+Xe=qFV3-qv^4BaWQqp*ZWlzECYyfc)aaVL1m_qeHj}MII8xwT<$6&z+Z5y*u=~}bB)QnZ4OrWVVyRYcdOg}yMG{~6b)X*q*dj-hCRS1QfBI?k{(T=4bnGV~#_;!}gXa`+6VBwJQplFE'
     'w+&Mh+mIFhpsOeE1uWwfsyU%TgrMyQP=O1d{w~Nd^}Uf7*oikZiw*I7?$5jxA?IHOqv6wJJzCAz9$O{yFZ_9+#^kNAh8e1tW1JO(FV*)$mEtZuKCnQml&|*<7W3pAn#a4GypqXQzS6rX!fgMHboOyol~t(z9Op}U4n~_Gd7UONoXB~+@T>Ti'
     'Da=OJQkDk%J&{f*PXCm>c!bjMiCRJu(gYGFn(0s0kSyYgR-I3_5yH4$cUgk_+YT-xC|96{N*FUi8SAder=d{!NhbCX?mHhT2!v)>b-rL9Vgc;HTtFFA=^`g%>U%F>x<k)0Iu!mbi~vjmb3ni%d;|5HvBrv^5`St6Pp4PD_xP70E`G_1nHRSE'
     'P#l_8en7@Xt33p}a^Q+-2*0;TFUi{9P~^3QUjWB?7;IAQlEd%*(b=))iJC8KW(E5J-f;9ZRL@3356MkeV~<$qB^t)MP^IzoigPwEm;o!o^f%Qy==V0aBQA;H%u~{;(R6m{BMVbyiK_uY{mCA2BHK61E<+^-GC&^g2C^zncUPQnTPcW7MWhR)'
     '8E|tmB0Pn2qLQq{5ia5qw~p|mN2}`*-5b|qwD^Kqt99Udj@PbBxn48ai<p!m;y|Mi&nJfewBxy#iY50ZkOID*$476^-hMb~rJO(vD0m{9P1?a^TUYMfH3AEE0g<HPw5-mmLU(Z{m;fN0u9eRm!rpzocYgwAX??_J#W}>iA9a-!t-7Arp)F^b'
     'j_BM@vuZ`2?Gn!L8T}y{IA|a5)4Kgp7UsFP<u!OSm>YV}W``yZo#&!-ew4GB`L!O9f9Bs<)vNCgaWZhvupK-2uy_((Y@DaVi`Dho-Wg&^iMqqgA@H?JSeGJ3MqFab0(yzP{TqiH={;SsDIz(@pU)AKAV-+$_{Ih*ExMMI0MI>!7Czd}Rj?aJ'
     '-FaM+q;$S$?l%tAIl!*dZ5c<G9E`dz>$l+&vNyOKHz06)Q4?)o24#^4^%&rdFBGcT0f2?%MX-=J!H$!$W{NXX>8+{Te<Z;6Z@RdBt=0UZ=)`K(za<AIRek1+a}KsS{r+0(@h^zhS8<``{Yy3c3M^ZdYOKnZrr^-H1qG+a_+6V!rQPQ^9Axe*'
     'Z&u9a#&yXkWH@*}dir}YR0m|Eh7XYjMC|U>@)b(-YVOaiQI3myAIA0?9$Q>BH4>B*^OGNeAUYypvj^X_1;I|8?HR>v%app@Kp_Z{#sFJVz{SCqv8kLl)oD>qxzAM{Ll21QZH=}*Cwv^ZRQI60amv`hxL%OgIv+H3C$=;m7<;(67`j|&vuPFU'
     'vTD-A$24OQgSGKckTPV6HYs7$L$1o(!gUX5JLugwIUi1dA3cfmQz$&6uoZ_10^@d?F-c{yt3ZfZN8!|zImId9d^zX5#8E+x8wwQhVIp=CsV#^)Bj$Rc?Cq0GOwUOw7wd>kwRQhkevtY(-S$d3uLHY4DC8+FHH@*&0M6i@-6C0-6?U)bxyLNU'
     ')jZgS_s;dv4osENU7a=asBY2)K>R4keR_Lx^x+dG)BAGY`>oAp-eE)F>qa{oGHtCBIb4tC>J=U7o*CMmRxY`Ml99j9mC$ZcphMgt!jf|j8JTD?ZRGI7;SO@@l1i%>F6jQL;ct0=&RAgKZ(V{+V+#}+388{pve9pL@8;Bl>djr<T@cCVWsO|j'
     'Ue@8QDY;0wct0nt@;vY48p$R8R+#qcPd`VW-k$yR_C)<ScBdm3xg$WD@o_jAEU@h6b6qSp4rL2@ZG&N3Qck&yNg>_zyiYszC!}WGJ8ZpssEl%kE9+cPQye*mC(OR$guR$H5cj#x5b9hIFLE;Z%K!Mh4G;^0pv1njrfLh0M1XL|cx{xQMmCS<'
     '7fGx#yWdFp?89;GLBhg2I2zuGCz_~cH^WvBFaz39V|zY2Ak9VW*eEaXQvPkU7lJ5|2epC`SBiup93`O2G@0xonAD#hARCwd9NO8att~D??xZ?^JChaDe3`Idwnauv@tu|w10@35f!p_hs6w)Sw1hQnnsND1Hxk4~<By1e?B8Ss>p&hA5rhV?'
     '1(1Y`>MU$ovw_n<y@3Ou`#3_zpU)+E7c1UkVwe;HU`oP$nUeXnH5x8wlG-oJ7iK#K%QYAZlYlsEb5^qwBg`{yl`x`bt63<K)q{ClU8hZSRW2)AVaw`Br_50`lMGc%YJ&`D!q$UC%a{*Rna6)QKILJllG0}9+1*3}NKzbAETr4$XGt=6efaM9'
     '<mm7tOIL_2q7Tr}4YoGPqBTAUSc-XLmcp&&vO$^_S`0bd7U=@2>z=TeWLERsCtgAhS-udcY^fSP0dI-RlHfwf30UAdWbqRibhE?E&+a(cOoBYp!tN9act=94-S8U4m?Ye~gB@q{TB5r`PT6q+G2(cE9XSVFfk{pYsT2KjD~F<CxO!z~d=!q8'
     'qIx+e0lD`Xf9S%IJDEb`vWfFZ3<Iid6o}nYD5@XHs?_dygboZY%3*->!bn2vk<RfnWSzgZYjoP${)X*Js`xe`f6NYc^X<HNZH`6uuVUTGlqYm9@1rcS2^k#oX#1Gx`pQuL(!nM}Ns~7Cm*w<Z9;6&5G&!GaoJ`Y{UTqSYmPvw$-Z6@vgQGWc'
     'F*XO1el(~%Q~LHFg{I3)3#7A5k8Bi3L_0^&3`TZ&pegmw-kxfRU>ogAg6S&2-sOv`ysStzqv?gSv^5+IBxD$qF9Mq){gLkjHIb5P3r1@7noOH%e@^swWr5VEyW;jL)lP+Ue04g*;4h-}>jeWMc)R<*G?%tDb9#ds<i)Zc#AM(a^3E<VVVHF1'
     '2#?Llxk-2#_n<g~{<a4d(bC-4`)x?RWxZv3xXIVh<y6>G+9je5ZvG#(>T+hg`9o_B^EaB8WLFIN%pe&oA}r~0zNvd4k(DJIx!EviyFZE=Jw5H~^w;q5wxU=wvTu4OZZ*mXR@3I0H^^iIVO?q6V)z&ITyHx8>M*C92(>Q=Av_Q8oYf`5`nYM='
     'Ip%8zWbk?iT=M1iLv6|~Ota#pqp!aD<Qznxa*Va`{@lO-xe|Wi?cOXNym|Za^bGwh=j2gOe#N%CTDKqQl~t&Vlhwas$F@}5WbC%ZlI!7_BIKs{nR^#J++%d`LYEUbg;<B|*5+k-?G_3X48}Rso49~=H5FdP1GIof(z<H5G<3r>og#x1h4{lb'
     'G1YW{_ERUF+s?<F?X((}Ov#N%{ov~<&KWCRO%m$Ed(%Chw22-xt-{<rPZ-SODG{BF7@Uc`L;;5TR$pml5b_gTicmxFkH|X@q$gMNM1ljS`rSzzU!<2A-)nMvyUK7=z}n-21i;3Z#g8}rWZUT#SgpG4Ot;-w!B+7A`5}S*lGw}t(O|yh>H{_7'
     '?r)@wIh+}{GjOK!#|IP5@pf>dnESO%o_Us!PC(~gsTH4T(5jSRjr+9HhwHrXdcUSi?_1^1JgHpfCNX9Lzgn#@)`1>)Trb5`2qHhc)Uv>*_dJIyTXhB_QsO?m!+%dP<hK?P7fm;e(=V7ddo7(rvd;K_IMw-n-DEn@DgRxnf&$5^gowuIB2G9C'
     '?-VLw#2Q3kXjb71vutz&Y*tI3x@jQ#;(5H$Je|{xL~}uFCCI0MOW<FJ$eIxA#j_5!YC^6z*?Yj%^j98q=m_aw9cDlpX#jqEA|XoRa?o|><zek$m~+v-O&YnH3P~Qcxf3CL68lgNA1W=-WOc?Y2O%ue*cwU!Hs%&{v@VWUbX7)@)OOk%$*J{D'
     'x5jI4vfk$<Yv*U|q>u1zN~k`M_Bckq)3r8^L#OL&jAhOJ_;YCU6l3q?^w`^xeDYq=crfS$b^CDC38t}0G#Pafw7%gO55_yp(`0P@#FqHnqK$e2KM3_J7(1rDrn;uME(v860_68y>(uCLy~jS`^_GQlt(I*-WMs}Ge758_QifrxNI0Dv@tRC@'
     'H(|`xd|O^0b!zJz7sfgO-O_R_!}oQ>wC0GE;In{F>?`iLci)+z%~+M+71^x8ec_%HthgW@j3gPUbhcFnu6#YVZ|12x^O}S;O;GDGXt+bW(I_MBKDj$MqX7Tt(Q4LaO;_2SDVwhmZ*xA@7h;Dbqg;BW*?x9sWx=Iou*U>$+%He!KD0e1gyyX|'
     '5<CoVGPqb~C~tYVI(3wbf}x<_Z)gh5p72%S@jYS@Z0yIEkX(|Cuw<>Y1&u=<x*2;Ru5A@``*@=-_o+jxi?`TtBn;zQ&Qt5Q)^V%!;qd@L>oe#N(h_cP0O<{-6N_iPhzqZq4BJS6;gX!sL^KS*XvMA+H!{O1X_=3xzHkaRt`o|T-0wPgGM+4r'
     '7IfXn{<P?E9fD?>df^7NnVAu-u+-h(@<Uj$(eaS-XM}z;$W!Eh<mv(EX3!>WM72sstEg9f^WYbu=(%d})x>(UCqknp8%HbJOc293^J3#&sD?<)9_#{wOk4}0LJ8P+;IywpWaT)&JJ8v?P(2Mc$t8D#@OJu#yWDetKRmgEHHdn9b+37+3%#zs'
     'X<4|*L!L2G9>F3AEdzDB4yHvONz+)Jf|YW(jqsk(K8LG*c6@p^IbXS{youV=79}q1dN43f>w2VCdi(Rfn|tj~*2<u;+nHsSIIA@;`jb&O7|zzAIy!RRx_MPI#S8W%MUleB7fJ*C=Q|=~=q5S!({^ri!=?I~Y-dM->&CS9+W}OTBncnboE?IG'
     'w+h#orUY%0<wH4B@<~SgB@Mz>`KrdVI!>A$*vm;&vaC$qiKw8{e8|JW`;7&*P3uWhrxraDTJo9HlP7c?xKm<79qhX5tkX^o-ygG1TX)!icFn<G%dGIxGQqiAG-U>z4$U9cf#?bPr5hB0R2z9|>UKRPDSooQWFA=_ZF!?`%PF==(31X>AvL0a'
     'n!mof0Da7-cFc-yX}xW0K!!D&UU4-^H``Khkz|S38%taQxU)g=ikn|`)ygr(p<1zwkRItoulo$W084Z9-116Y0ZWWVAs|t~w#I3tEKoRNIPc${M6VA|j@}Wh2lwFg%UJCR^0^?)6>d@?>XAAaJbw-)_q$-Xd2V}e_<Ldd=`?>ygAf_QD!%3t'
     '6aqa^Un3VdtFOqAntGBCyqMP{Q@?yo{SU+fJy-&9D3et{?hWy8GC(p66*TmIKY!2>X^kVFW4xIvp?y02oDy}MdiJX-35_=XRRcGFr^^^kRxH~L1U~sRn^|YVzP*&BzL5kjdJ+|pGX&oSRUqIeCiMkDWTK#~$j)ZK!z7b~%Xm?1cWmb|@OOU('
     'O)mj)&EDJ5FWr*1JMGL#cA09i{zO@)#73r`UAG_M@A=mxAWB>bA#W5d;Dsb*26S0Soc?fp7M=Zc{C>UB>bFI3d~d!%Ql>JUY?EA=>QJkwxoV*EFS|i7X~dR>+Y=tk?mSPYWxCwpExJVI`$gpT_?Sd3iuGh(utq;*T=$Iz*2Cba*1~;ItiNWa'
     '3f*>w%u-^q4A@D0lZnLVLYf8o-}LBu0UZHYLA=+UPoC#l%`HBl3?GTzYSzT|T%`MO?6q_+SP7B#3^bo5*=$CSoP7gH9}ohx$T7!8|1dNKUa$_`#J*L3(zzxnsev?`8)aBaU!DCoFgCw>-J2YodA8jnB>V1c*g6+B4fZPugbI`nn*^k2QEeYu'
     'WvlhdR#I1E#{W<XK<STX*nF^RGKPks2TVxQROi?jn3$33e5@hpKpOdg<~tZ919ke9tu84QbY}%$;_pa8$rZ3%8=|lJ%<sOmQWE;VX)h0jn*Fue>L0`E2RLk{;Qx-*&=dIQHoi=$U1E==$ZTsrt7G6>Hvo-6<OHYrj6WYl;|Cn9oLiNuxEOSu'
     'd)nRjgp#jv8sRp-)fN3)&Ss%}U!%?D>DwdnR~v-NN$O3=@uFvZ-5^hx>WN8RG_{Q&k;KT7yNEjh;Reai47mUjN&kRzawwidRlYv<%!gxv4Jt)#(p!CWZt`RWi_aUzXr$ydL{_xp(_mm4LrLsd<ji>MIQRQd>siq^a9$cPeQ6f$ubs_wbuPiV'
     'ytWBU$^c9w7YmHIlHa$}I@>eF^w)y7oE_AeBv1X<f4ZNJO8Hs;`!CW3Dc@u3jL`Oq_Cr%oJ~}a}B>t{KGMEw4r41NkIGirZ=@q8pXu{RGa4LLYg7kQb<PfA*ntZ1M;(V?>h6wQ!K<paZ_-uPD0x29F%Xb!-&%YTt;Rt}plbdd|A99bqSAY81'
     '3+-pzW1)bX4HuCGn062dJw?k^-o8fLuO4sDxM<(Ym)J6c<G*&u%{;g9T4+AT9y3EaN%<BjJGQyElQjVmZm*a-NaZ8Upb>gxLgnctCLn`_8EsTLc0y8I(L282Nt1HYp6eI20VX}+&i3~E?=e(c`!5d=q&~LlPbO;!sP6S$nXeq^^&HK_{Yk*@'
     'SA5gu5tnVv@k#5l)BNm?f$h}qv^Qq3cIi(>gQv5#`uo5AyE3EPA}qsn*+@x^zU3eEw4%#F8oWJHx8rQQI};l^Uk$fxGU`pl#(q28oxqo-%S8E<c)Y*|jOO#<u`d_&F<;jJS%&ZRmy`9t;t025(8X9!Srj?H<jy>+lL-eN5DfHGUBhuFnO;42'
     'n$9vYROFwW>4gz_*YMQF>}+P%b|rg|YjX@!+n&f}pN-zSp2<YRC)Xv!-gag={frNA(-_XzJV~5yv^%+5oy{?stLyaMl+-?tl>d34?<d`=fl(lvpK;Mn-;Ud)Xy=_lAineQNOJMH>qrS|cu!BE%zxaOg*Hs>K-xXXpbR$?PEOTouv{RW<GYE)'
     'aS<}8G5&*#jgHQ77wXF$P<IsfOarJE?SmmvmTWpB`UJICTmah?s%Obg*kx;n&UI)%({oFV9Uw+zzY>r>T?d3Y@lFuRO`7Uu%$=R!H=0y6NxP$4`{-*$7L`O_`aW%LynBuQ8#NQZfB')),
    'backend/app/backtest/emc/ember_sim.py': ('896b78e83544c4a2', False,
    ('c-pO6>u%e~75=ZM7%)GUOlU^lOIj$a0J%83K~txQy=@kPKv3dHVnuRflCq@+0s0Vq!ahmAbI$N4$xhJLNF;JDXU=@*KBGr!7R}c>kDo@H%~N`=bXh&s*&P38x(Lf83pV?~qroHf?|=Oh|J22wUtN3*--h20zyHJVe0W~ByVq~de*EE&9tOM)'
     '|9Y;R3nJk7>LO06#N_JjNL4GXN?n$CJ)7;%?4!aW+ce@q=2jOntTKg;)jZ1MRF}cPahwbE?J;<nN2#wgzZE(vF|9J7o1#^w7Rg#G%;eXZF>5t9nO2L!WJ>4DB-foS&an{o_*|`Yfm!%(@^sHr7fG6yHKD;>l&+Oopj)e|h+^&Y0C0J?(m78^'
     'lUr?9kRj!0pwwd(S+-SF@wj<vN=>w~B;QtAWoowFmvyh%fE+r7g`%w5VNcY#3Icw3X2&vayjZM~{JF}BzcIdQCW&{2zg+Jsbr<b1O5G*Zs^uyn?xSXz1e}y>9W(0?#6}>9ilwfA<TkGaN}fZ^2I{T6YuZPWFKbFBA7K^y(hTQ~nnG>!xRv&X'
     'CCFV#RSE`fZYpLy$&ZP9K1<?mMNp>Z4oa|{uXKs&EvcILb9&0b%PLu}gp+zW4Y7OcO|xxoBrG(7vBD-kOD3la&kEUUBfjGMBz@Cg<X%zV)S|w*SJcX7DV+Z_f)x_dI)zc>%&kx<y+B<8Boe}=NajGx6cDU3+eU;CceY6rG%mK)w&?LH_LN3o'
     'i=bZT<}Mc?T_-cKCgpcz^JSWBHqlZOU&VH#0c->TCzY?FWt8Nl1(lcwF<2!OknM{_qu_tOE7g2OpqIY7yt=?EbmSF36j7yv!H1m4$9f0SakLltZ%irv1&BtfN;1;;I|Gd<Nms-QA;m=nU7MS-Dm_@JxCRgj;8+F>MHmVIVMvIW0_1Y&AN!?p'
     'AY)?iK}*yl=v{iM{f3sa?XROWjb<rWd6Ucm!TY4d=LZ&Glnw@VSia3Rd)S)FH+BKQ5Y%osfRCyPimSqM5e=vBQ{&n31aYOq)WC-9TzU={hNc6vO;nURv|~az-m0Z!2^_6UE|S)z@2`(e(MldfUA#XvIOx!{^DbZcD$53g_b;z6;JUKRbx5m+'
     'j;HSXdsOQ$j8N2-)JKes?7WOp_)9puyC@+D@+HI%5YQztWpH)z{(bnjch|qZyYyA(CA3^T^VRwJ;QGUFuYbkcxjuU~7z|>)P!tDT7-KnNK?EXJC@t_EF-E}~Li%Q#=xPMn26-G61%qGc?4TtoFa{yZhck|0sYwn^kq|agi_}E)nk;R{e1WGJ'
     'I_0Ue7mY$qsAW20%ZEObomgivGu!2gtXDjtxck<^(cr7?hT<nVT>@<cW4jY?fh}1-;=}9h#g_mJ02(JTB1~oNS&XY)fsKlo*<myx6$m@7>`S)l@dyr82u!Yf!{WJN2NFSCE@+VxWG3tjgZt{Y-y6AIzEWrE+@o=xN)~Dt!1<<=n<<AZ0G*VJ'
     '1YStHyTG8?L)4&M$l{p5(T;uOpjNFy!wuxz$Zd!^V3I|_RP<D4bI=-d_haRrgAo}68BHAO3^()2nR@D}Iv);YjtwfESx>sNq`N<lxFjthV0i!6FF*craec)*ym#&kHAFmsH8k6xRX;mfnB)#Zg|8gQSzf>kUWsF8#Jj?qP{X@Cpk-z5@Ji&q'
     'Fuen5X%dFlqSzHi+e&}NS1TVT*#i}#@tfCG|CLC1JrW>(gDpyuXVlMQ5ylh6=GtGbBht^0AJa~<5b+Otxv?O~8`yH7<#=+g-aB6o*GvCT%UFCLSjp-L^pY%$ZH~6NQZL4J-`W4dK~0}99FGAa>q!>v+*;PgYdO6BONT?WL29gpsg7=S>5^uO'
     'J^K=q+3We@S<rUFKFjN>1&H(+FAO~S_}B-Fl*fu+n90tN9)*45Mb@mB>sBvsS|37>wAQ_DV?FJ;hYrvCt~kCG_I(fbR@e8_7GHcew&kD*(vB?m!e)St4foY#(HIZqFmp1HzB{296XjuLLL?b3#U1v3{f(VwyN2q#!Kt?omcHbXA%_WfQ3tGA'
     '5!mJD8nskeg&dUK{(u|r9t4`KQnq`VLE-8oxbq1%z5tG>g8rck<Mu<q-18=9=hF`U&c%l}&VdBJAkfc|^_J?_gzC_J6Irj@0=E24Nuq;j%E>Heru2^7+Gg}z#KH`s`Kp_Fn|!VV^|Gd9OBh?~as^77W-DM9>RcHkE?3`K(wTo)Z&JF9>^zH#'
     'H8NbQt&|q(_<5b|mNrr&fYT}{iebJ~zfv`Lx3V=!vCVVJWs$Z~R-n^`gu93rr;MIUAjtwoQuf50Yuloz;!2uWAQd3?g;Dh9T%HE%TGjzkFjX2(7<d&*u)>h!6^1UY4V5Y8Hq*KyNJ?Lz86m$6-jfKpxf6P5T7X%;eG)0~^K6@>6bPkPI)?p;'
     'VW~BWDN5WY)pkQke3NIf?q7-6rc(;2Uk)ZqhS#0kW_zb5%%DUuF{CT^{%p5NdTZsgI)hK7xu}}p?p9Ps7_PZWt33UsmeHo{vj(FSo=z?G*=3Dpx9+i-a*kN5>71)0HPbBqgI%$>zj0Gos#@71nKb)I2Un=3NhYm=AV^u=NOm@Pj#))?KP~Qw'
     'tJRM+SaTEFSuZZF*<^rZM-6)J5<UVmp>?E1F_ly9k%F;e9nfxt&D!^5ER@E|;RdHSaL2gSR0G=T336bUXjq0_O9*~!tv8k99Y?4}0}$jCGjKG7;^4z!t|#9hieq=(XG^DFC(_!9u(F#t>`0yI<k|ETQ$(ug#@h)$PQ4(?_pbK<uWVtbm~F)@'
     'jC8f7vxs*D%t2z^#AJAClk&;Tq*Kha%Wy(78BR&`$!<Csoqdm>Ej7){*MFLhYI}esFQS6Ju(_Fu_sBlYy5z&!d+;Rs!NzP{aNs?Fc|GPZ&#{rVhe>O2H1i>gYkl14G({G-RpbucZMluohX^w`ztO0c@If4g3tG@wLTr!q>bT1eQR>c;q~Wup'
     '+EX<8`!-(E1bZ^ol&h?8jr|q#AgU%LsCas~tClZ!BBo{Sbmy_;ca7wU4251ML`n7#TSflTh}|0{Q&BObx*X=-zWaD}9lm+_JIz7mBgYO%w~J`0%TV^~9*0GXAOpv4o?!H4rI&VgdrI)x0yyeBTsw}G5AAypq~fEF_<Vf(r2!1tjE@9>Ldd~7'
     'uGbWaY!O`;T2anwvpbl^eZeB4Q?pr6rtEkl+YoU>GY&jJKvYsUO;KQzPAtknjD59e-(=*gA8a{kg$W84W1!%ETe{IXit*KB8p8)Ug1FA(`jHOV%wp7>2u>z))`Q6F(~%B7>FCtPW$xo#cIr2~v4^5ZH0<G!{SsPsu1fXd<hsICXZ2>4O<|VU'
     'EtYA*XFHeAp7=uu$YSI{I18c&pE80uC+{aoVEoLOv>DG@O7QiPYkORaQ~(oO6X&x&hM3Hkj&EI>N;)qmTc)6^1WLvEiojE%wD1Qjq!2nsk~`B>dz6jtuJ}wgx?O@Ho9DZ2T8IkaGuhJ#t0O}bD^GUKq0GC>Hy58St|SklQ&nFQ?(vBOS2?fg'
     'wm4Lgl%_zk?tYH%p?%tz$aM%ZKf`^{2jKbQ)#k~EK7uOh8<K)UGx0pMkD**B*p}HoWQ)P;XXmn>a>Wm@aVIyS^{I7VxlVv^OgpqR<PeYskXxt+)USj)o&|oV+(dK)MT~rD;{r`_k#Tn7I+=MxYC1tDX;QzHy)f64L$2)`7nJ(~oJKLM=`w-J'
     '=CXfU)u=D)PV;t{TkwiauR}~+7u$X&Fhiti1GS`$tW6|1&ema@)*sQ*jZh`tNPYpR?QMrmxt#}fj{eB%>!mnR0qvxu5J&vFV1&r~5+ryL>nDU4U)d4JQM|7%#z3$xO(~^4A9VAeqj{sRlmNXFnu=4tL_={b_q^R$wda1a`jwb1**z8R1*_3v'
     'p4<g@H$6@ii3lrBKg)&{m0=Dv38D#1fz!4j-ATD^lRZ3Um7z8CZj-=|ppRvX88H%914yz6wUAeD_wwD_>)*dC<;V=SVwwnR^UQ++?!Uqm3S_SV>Y|M^B)K}{Qw2Iv2-Fo~x+Y&IY+0ttqZ@5XsFLasU)QQ}Zjq!a^9W={Y*+jK*6en50w7@;'
     'nmFWBc>%vsQ3l($k5}|~c&Nx-><-HlbqDKe$8}8ujta4RkSotkUL|?Qnt5X56Q{JoiK%qM=Bp~AP}03^Lj`S}J+-ovm(Wmi+uH)qAB(?qPVnD#v<D`4lJ}({XCP%NMXe^_*_@U^w8d)I^jr3PyE92**hzFegk&x<uDQ77jF33>`WV^}#C$JJ'
     'b?imzFvKG$Q*be?hfkBC^tN5My15)#raBkr&by+w-um7>nO`5KQJoPmUZZ}F+Q&^SUNGz6CE%O{h7upT5boaERfdg@ijT%0Nqq3taUt?aPOy%0TZx}hb4LFLJ)e9vIUd_9Qy!{NKEAyC<$`LFE2>kb^*(`0bA`sdH=dCEV{+^gsGa;89anQ5'
     'c2p=%WN%y&)-XtY*x8)DT}aKA4$Zhb;5L`J09w*U18kE`0=9h2#(T2)iQB!epb5TgB`6^?ZKW)~4nlfW))qjXr!8)7X_rhrxQ)^+RWPHT*Om*CkcQo!GHRPEO(!(4O=;?8)&!x^$!YAV2(Nn|kaP&oIrrMPX*D)m?XBu?i+iBMhl1my6VHP1'
     '3Y5s1;eBE~gL+I~A~rsD9Ct4yGo(4(9OitfLCzlT?b5ONP1{d)*&v#+PD(D!8$1ap<?=L;_7`N(>dY57CfW2LW7{P2buD^&4&^R_H~VRlQ8`%OOYoRjE-u`rkIh+j&ivX7j+?Ei=$4u$X5K+as(lu%eKI8Ru?(fTP8+5dgds&;`LRx#WOPzb'
     'KUR_7{OFvn^PS`Kog?30U-&k^Rp{T&v2^)Rr*<;kdpu&A<3M(LQ`OgY)cLj2!#@=G)~!T79~Hnb?4>oLgmtidZ#ikMf~Ig>(lHE%KOIK*vT9XS95Vwz<k>h5?#GseDM_i_8K_2d!-g?^jDzhaw)Mm~rl2q;f`sO{g>)>qir$SIc+FxVFXz+R'
     '2FKlSG8SK(g#c@uiOG#6!hnx4{`)77Jyp5SW+okXe|ga?%0ImbWCWd5RK;Gd@x~D`kyQ2#fbjOm{MiJuF@fl-TvyV;aRM!;8A;+DGcS-^gMzkEdy+TJkRSgp0qhOyZV0pA&(f6vrx#=0wsZKIT!DCY+e(kr*q5?6$2zU6`km}w<X1GEyY3TX'
     'N|VNR1m&8VnQa;O?kNzh&lVmA{{aBvL2>')),
    'backend/app/backtest/emc/fixture_ember.py': ('9653d3e416f1b910', False,
    ('c-pO8>vG%3vHs7em~iXFfDKZ-i1wN#I;FMcUDaChMcS-WEEWTjpahWwKme3PIZEXr@`QPk(_i=CN>J-_Dyr2Am`hJj-@9kvAJoL2E*x)mU<bhgo?|D951iHXVD8?>o6s3MtBDgfgRT0{zy7WM^Y4Grf9mAyr;{(^_v22h^QzTuwUc&Cj+E~$'
     'w|x~~J1X2P9eSVBgtz0rwpINE!0MJdnYpp+d+NQVY!x|E-<zq}T{*RSz5aXX#<An6dFZbg%AFt17)lD#Qg?2Atz0a2=c&-KXRddZ42fbtbY^O5dowI=1WViX)WzoyW>cNUD!R5qYWDp28j~0jrV$06MQZBLoPG`OacIw+bY1BUH=gH&>e{}g'
     'eqT)-RUYX^DhU0n&|WpwCH3hS!j(X;XcTWNbOOhY2}$SH3AX|uLw_^d){Jgjy>q6DNc_?iP%ArJII*G?Vt$)BjZHw*=9w1(?dG0P6do7}`y%h2m}fSLur+rT_#qKsy>w%zTVqUSga#<DbSK^|=Ecle#<mO!?D%@=PLeU7=(UzW^EN9I4x0!X'
     ')MPY~s+ovVlh#kB<xs--_g`zZ^PenretfP5s{5*Esrk~kW25fbUfryHI{tEbK|Mx2us4xIQd5sZ5><ZKgq}3m0sgN1&?9Ejtc%N&PnP=a{2k5wRzI)zRj)+@F6g1%YCT%Iv3`E~{_<~i-BZ6fIlnmhT7Rs4{QZ3V;p3&HE<T(RocAXuDV&!*'
     'J-U;DX*D}(Yct>6YPGt(URU?Yd#CqU`*M8#^NFQ?IlZ|2_~mZ|yM1V>ZmU+S&78TK`{A7(&J5e^*A)E_(@t1GuIxa?_QDa?FYPE+3lE}yYcDsc<jm|X^BGh9O-#`3=F|_ihRIC?U6CM?zS!QCW3-9%Kk0?=gEa=~pI*>(qq*ymh!_N9*lac}'
     'wHle}xLo6q=8R}k)}$J$EzLYWbigU}>m9Bf+cN??jH7IeXVjK#L3Twl&FW;UrAu3-CuhB}m&y)9dmE*DJf@`y-6$qu(?Gf1llF8Q$7VCytc;eK$B72qT|1#;c<PNJ5utaIJB&NFRLfKcXj$3!?uwc`OSMfFRg*R{B?d(5jMcHoC^0E{^<-ld'
     'scU~Zv)EA4=B7?lId-_*Lbix$eMQ83>?@W@V$jUF2QR^Fo76QXLq?=nx!xvrWMY$7UAhYgOok~Vt0V|v^~g!qB~wRJAp}H4OHD{BAO^tD4`70$obW{I@1Aq__dZ*2YV-*X003<!I<E>gj>n+vcx*(@lEBVscTQ*tZWiM;I433&Rh_$mVdkVv'
     'h7#5=B8I$WvITG?vS8r1ML)4rXz`qBY|QI(cj@%MX&?t`{`i*_8SFvmlPYgQcW@bQoD5w42isl{s!#yKAT=f3Os&*xQYZErq^#6B^}}Ej9f(axyS|_+Bv%#E(g(~c?lT{Y*yk7<J53lwH}Yxm6<M~K$!N@g1CJ}sWgZOFaFz{w|Fs!8Q3OsI'
     'rgG=h`lkU}FMj#><#JS<e~NY8`+lYsLvCl0GTeJh<uOQ?97&^lkJkG6Mg1`&+Yid1A(oatOZn<rE!DKdve3S><cZt?x%f!GEt~*m=o>5}|JL&C$QJAuSa#)OlAu1lCg+`?PTOahCl`3meoya&q)a(Wl2-HrnW1|>8oDD{#nJ>P)SQr*Vx${4'
     'M}>8htzb4GKxpiC>;35=Lq>zpTBkTM9s-HfhA}4$p06vhPcZ?qI~&QZmD|j^xEaDSw+)P$rpzV1X|jhP*(s8E+MF&)y~#7AIvx6VQKHYJWrQ}Nz97*dW;*wQ8*aga3{2coEQs;zc8?@GZP)fSL0|}Aqo#B3Oi6%@0v2;}ydO^9UXry6X~VRn'
     'M^CgfFCNF+z!^OIbn=XpFOC}D;?|>i@RAI*A2?)=uidL_vNS%)9q+_axBil5QopO-fBAT(66GH2Kych%so#G&`EsH*qz<HfWU2>$QO6W2$oA-^UP2F@ar8zHi=!iXD50rN&z13wN%d%wnJ_5)0MjzM#V!1*7vyo(bM>-in$5WrlWZ@Sc@~JC'
     '3J*l&GjdPZsJLEigu@PL><dM*r3M4ipSpsF$aI=bi`iG<u-ktnaucSV%x0EK`mH~^`1JAe8BALp%VqjW!kU6FicSSMHjY*B`a7n0vL$;K(`N0>GB(ofSQ^<(jE*6OVHArmpKpj#2ExTd?T6VU8Ix^p#<0&bpqP{GP@adaqH^Q{ARbT(f&|V='
     'gP^}e2cAOYXT_vW#5feRjmi>#oH0_YRy8BZks2cJq*!T^l4!t`MB*UW#5)$3q?Yp?lKuvfjUtyQHciQd2tQ;@8fxOvS(+@E8JL?iYQhgxO|(}eR2x_;Gf3KJ<n&quuxP=>n=<FW)Xjp>2)WQ_?#d52V%q$Q?BZ=vlIDpVy(Ptm_LCSn)sjSu'
     '*^|gv5IYd`vqgRmSqULk;t$1i@=Dzi#S6(m(^N+kd$(vp($uev8j9j-XuOF~w`N{dC<3FQMG#slK>M_P>BDjn9U;4Gl1-+@S_BLtZQt)Ur?bE2bpe|+2v&oDn)$7fWgzkFK(H<KGKpIA)X#52)@V|gwc2qKUx&QNVs{Oh4=uSZYr)bd1d0r?'
     'Mc<Z=XMBaoe$6=@_{dC8h*iH*e^Fb0M-&W!o|1^nC>eEUiFQCJ<p~9c&>_#eaPA1Va1%HPf5|RFV^pFs&<&`VbdjFXSb&~ykeWV2^6sqM&8na+gjf_i0T!hl7bU9?$+FT7Te<y`VM#&Quwwv{6VZF3D4KGk?(D7b7?S<#kbpycM#KO+Hudmy'
     'wDx;q7Y4*FPQkjPB$pY-{+Pl9Lw6kJjO&b21uR5jYsh@cfy}1uCAlIycvK~3rCf>^HPxRfhR!Cce=x*sDl$~|#Dg@am5EmRp5|W~z1~Rju=G^~Hy2m<cc=y!M9PNxm6RkQ2;m*U4MQce;a9#7+zm{7GXRo*mX{+1LHsobIg&jJI+$ni28Pr&'
     'UAh5gSwKzZ!Tg*2zM`P)#di#C^U#taN`n5a4uP%rGrjJzM@oELeMS7==KDLve&5~K`B=-?O_~O^F(P;70J&Rd3H>js`whs&eI)`HM%gq9(u*~hz8@MlCL8`6*!>%^`i*w2Y^jOtEw~~Zfy)iC+BU%!q0_GIO^oO9d7&#n_&X4i+oYAeoz+P5'
     'D+fF4tFp<2JNZ3qVd-BP0S8n1WeujK9VV$OK_vCdi3?W@0V1UM0U<cqlR@3R@+jl3S2(+yodm>aHG3o$%@+RGGb{Fwii(KFXn4b!hQSOZQMyN1(jbt}RW!ujS3sG2Te|l}p_kc+=2HAal9Evex&`mkwwSx2PeHPA4_9=6!daqfX3>*?$Q%M-'
     'C#7v@w+O?qXMZBwqamPRk4DjMvBiK5<bJS%El$>wuj=G~9`gFkHkF+H9qds$x1@{(v`D2goU$@e&Imq;scf0~ve5&|MkTnBgIq<N3%ickpdt79s$4~2x)YHCjQWQT{}+<2FF0R>656rndk;?N8#{&?`|Wf2juCF>s}*eG*=G`Bei%D&#6Wl9'
     'YzIqwHJRCJ(N~7Jq6K6Q!bSKmOmo=pj&=lnoo!(yu}q^aH9>?Sjdq2c-$Jw*`U~-A!v)*VHI_>o+T4)tTCgVh5)YM4fltrcc-E*YZoI7y_JmIo{iFEj%v{?uZebp@(%lc&qv|-30+~gjL|PYUbpVsca-@`1MX&7573Jt>2!gV@sPXx?)00a}'
     'efap>JBd;duRN0j43n#(TpZT*A*)cSF_mLauhTF_B6H{?(eI4wG8qlzU6(Y*1!VFS(`=YVdt8C{xy9wzvwZPF+~Jv&TzJ%EX?u%YG^@`6r1Q#&*~YU3&hy2rxgli~uC`z^S;a*lrc!uL_M+<N2b#9F`|9LXx1B|yKGD&zA=rh$^J23~aw#df'
     'YuZLt1$U0fWJ^=uo06ILVCoSWKsO^pipXLzrkfQ^M$z8EYqiZ0{#O>2DHOTgXQjYnzBHYWHxc{O7$}6c?H87MD_CV%&_F?>*pwa;++=#(%~1qqm3U)l&aC@to%2yeYsPwNw0k(*pwP2dQvL0I%W4TX9>9%a5uV%2gBND5G+#DIC;>4duV@fl'
     ')M14Q;<8%dSj01{?E}smwnNyp7V_r?!#DeGwMp<7+NJHDLvTRad`TXSAy8zRAGRI3qv{$qiN3#(D7_j(<~Y(49~M=F5n(A{N@GKNEIx=ihAdGl#HD=VA$~2M6$TLrokqI@YyR3&ug$$kyv-pY!Qgu1I&q%uZzbNpD6ac9f6|iZXXHLO&`(gy'
     'Qd7r^Luc^bCcV$mK?3SD6!vnVaBUB-d%L_2Y%Vzs*O@J`t60wAO^#`6ojr}pF%SUmGHd0|5+_4^80L7gHnWv6cf=M?_AI8Z)ofJ;F0S@l!f_k#4J@QN8?D3Gz)mVxC0VRkndej23Msd+9=tz98LrBmu@OXiZLzPaG8jqF*Fq$*x3{e|z;o<y'
     '2TBsE>rkzY7&UnzurgC8^7$jeA*Q5mnY=kDbN|N<#Zr7w@jzrH_jaa}|GrNCO^xdJrUjHWA=n;{Dhy_)wZ~vW_;Jt*6Q~KiNKB<vF%~8BN2@gLAaJ}~s$GZ=0fm!dq)ijf<B7GJw%phTeT)e|ndNkxqmX@OJOiG`xZ8q*%HfO#S+~@9@W&JL'
     's?E4CLpraa1WDSs^fyp5k#_k%o02&@m$ZP%9Laet5^rII2^r1LOKKM+m1YW~YSyk{6fg~jqh-^AqvjLKeQ-vF0E|tj#k;a(&pHs}D<cTQo})L825@%tF!l!eA;LrCc#(6@XQZT`I4>XYB@4Ol5$Pja65cT8=PVSxOmDeZ5`g3M3P-RM2u(IP'
     'N$Kn8Qx~0)bh)0CvlX&O;u`|;i1fi;rnT*)>Mby`W_#(RFQI)$%Ir=h?3(!TH6Nr$h<G_6#3^%Zrh(Y0#b?<`9C`|km4<Q@`g3wzT8LxIXQ4dw<m@=Be(yWGL}>(CS}6I7TPkTgmt9jca@g-9P#QHu`_@^OeLJAuN)4rO#>mx<Tdqxzh3*iI'
     'e=N+KB=aW4d6Q(`B$?MKmTL&(#B$g?EbS#K=q!Pw&d}cCiip_^9g@btfzN%_li~I??mFNs8>gF%HWIw_RuM!c8sya{jlEuz2TlF{(wWCb`TPV%r{ZkAe3r3$AW6~1OdXLeKN=7aEX_P*c_8dc{m3Qnn|F@0paF(S9ldN0?@m^@%(z>9+RX6#'
     'g@ZK$#utH55Hncc^a<XPXkYoT*7sskhD@enKat!Vg#h_1fB3!Q()g)Lx*4x~f?2<)1B@67NvHiGHI7i+Yo!h6)bJ-XFj#ucO66nNAEa;i^IREhS+LJ<k7g5YoaS>%*e)EPNNfIR9H<MlKOn}^kJCF^Z1eP`D>i$N43@y@i(Q<(CNtMD87#hR'
     '!sYm}#+m+*aUTXusz9P4vX#Ztt)#2!c3OHHEn5obK4gF_P7(Ft!Kite_HX5gA?xIeRN1*gI&hN@8`qo`ju1Q>2-f($L+`F<<bt^jBugDduetmpAiM%XESPe3lLKhUYXT3ijnctqo91-D=HQw%C|KfuQ@HOgN|MWT;AcyHu+oshxJs@wTmikG'
     '`A8|_3VEtcAO}IR*<6nNnb6QyXo!;f^Ss2TAmE?Lsf8{dUufAPt?uv@ltNkDrUZ6oluO~-<=x>v4q<r5SE01;;`>;UO3tKEqk?172U5k8BhJT)=3fi^3OV3mYd14Uj|i81(o92EDFd$aO<>W^>|kk6nZ#2mSjo8^#_FR&4&y5lw+m!y!%Uhf'
     '`T&}r0p<<yn2*aC_z|bBtog&yAHr$p;2fz&9uP%-&BIDS34OX^a#rep$oP`t9qy6~N%l$|9H?GpVozTGN^X3$B(a2#X|&Bf`7<rN2~drEPSXg#{aH2+OBQ>3@2*{nU~m*6J0PGptkHiASb#T@w7IfQ34d#;Ij2V1B79JL1E=2O(`||=5;1^M'
     'V&wz1*$b8SZUE%bKu&55UWOqj&CRZ9a>ECJ<*jflw|&mHJ-xq+B)%|GqZyfISp*Jw8!J}acB}ti;;)fh9ww)cP!>jFKejvGCjaxxn9LgezNO!f^!sTH&C_<CJPReG7Ly(>RXnI%ifGV)290absD=z{1k>tj3SV)$vxyS}T5Q-~AstIC0vAE{'
     'ZIyNCRgbyzb}SnBaV)Yze_;;pvQpFrOoyeAt(f`#AJP9r%}L{j5Q-OF<koycbYi=;NX=F*-NB76T>XBH3e=l{wlsRit6nyxf!*gC*~Kw(ogT2O#0`#HsyQVVph}u6@kj!x%RE@5^V-yumhu42+*A37Nb&ZeGC>l`0Tf=6Qs0kN1nFdkT<g`k'
     'l~bYynaBMkXTcq&!i=DNRr?-=OQgRjZcz|!C<7Z*NEGd`eq2uu55%kT#R{Ab!nQy|3E4Ia5qeUqBfD=4hj#a(_i$XV#y-U<GX(8!ZwI%ZDsW>d{4w<&T`;gy!dir<8Z%rk?CK-YVw6=8RdxGS1zTin-qyIzRF>zzL00wxROuDzbwurHZfGDZ'
     'V<afq-D}P?{eG&G0ZECqlA6K}nch~AsePDH_I0o1Z247(96Ngmp+T)?t6SPc*7G#a-+m9yx<Atlc0xby0xdWc{v@Qm>reQE)i@+uWASGf?bl|K(Qs0mWH@R3zDq9(a}n1vy>jxN1jf`!k1yq!am~g&y#Y;?WaVmo$n7#2xVurE?GBBAT^#2y'
     '^n`s}a6KANl=QF{&?XV-7D`&9$_qmKZWC4A8JfHI9CLrwN8IW=etuAs&|f%Sav8FZ?>@-$@NE(30LLHvX%XM$VqrtrT`N^bQTvBq&?v&KrkA4Rz-tcqt?aH9{4K9KKxvd>U%5J@hjvCB03Q-xab8z3qRjzw6XHK95hejKq(w$nzO6kPVomV9'
     ')qD-$dW?wKM0$&<OX%3k^eSI}&pns4B>Q!kUb>|13j3MMMCM%IAz#BXiz{*Ij|FOXso1CXiNmKRAU?iz!Um>%`=s0AyCVjIM9Hj8t5_e)UkT-EV6l4gYxT{~!rq_UO!oO!EB$_}^(Z$bF|R-u=qGKc+S<+>PSEvLUDEZ^eLgmT$vqh)#V~~M'
     'FHz-1s?t4HKu>O^@_v}6`7a%?{1KBHryTnu1I-MExN|OmdSDLl{+m~29>E;&+U;T-v>Lnoy_Itx8^(I)9*EpV#h+JZiE-;h7IrN)VE&&moNTtp1_l{R$0$KV&r?o3d1r-(?_9pwmALi(>|#yY!`SCVYYimC^uK~KZ?>R{(|Ea`hkB2TWD{#k'
     'wpRcNdHzt}hl*I2ba>~#gh2}7>D6^{Ecs9~Es04!SwyWplE_~WYy3YEOXer>I<tX;eHi^tf^>m`xIuaOX?GJ>d=heZy_Hgm+(yFXrzDH6Fk<P(Q6c0gq<RkmwSId3?&Ry37RMy4C-JB*i0E!2aM~?Fc1QPLo}Qi5Wv>m{DouZ#RAf&+zSEtk'
     'qV#%M{dWf?XPI%URLT@)<reRL$BwFGLazbB$P&6>u$EkhD@sp-{&I5s?)3cUCm{>Y5^HgBEvdYaRg$yJ0}5=@BFxdgB86V^>&L&Ie5qG)7y}Z!%t0Y);llB3_3mNsN$}v%9^lpU9#SJ4W}o1Q;aY1WOWqe3sqkvFI~o5EHUD3kX4wXZ)iyYX'
     '&_n(l;rq4np=7Wg#9-0(s;T0KF-KfyrLW$y1AEaz+!bUk+=s6~I(o7OCEv@UPAQigZ&Jt>3TUM}Q2M%fO1T^D1V;PIA$m7lP@qf*Rul2y*CBYstD8fV_r(r%<&KA7m0a=Y)xOL43G12EysB8O7pnfeC|;rM;_Ia-azcFedlH6zXw*I2AXJgR'
     'BxTQTvH2U1kC}0Ye=Zk9lP@@PH@i!hRy&=SCAaADJ%^;gzMG8^j~F`2c$8RRz4U8EsRiwFu(BSP&vEokRu55p?jq|$Um1MXt-ot}kozYOxM))0&9C|F5?D!2ZV;Eo$>%ampX7^~)ZGM?6#!$$>d9=Jgh_@*Tjk18*@hXw0osdhrVZu<{B1gD'
     'Q<|3;A3dwHCq&s>&qTyn4D+kD^F-YEB=l5XS7RUFwz0h8ls|E@@y-;T(@Cg;e~m$o4WUweJ)n_mgu3kFJI5D51N<8f`covi=>qGqj*|eW+`I$D<6CRSBsplu)P^z+@iiw_KpQ1#KT6S~#Z{e2I*$M42QHG>d*ENDN&QT|feMmzME*4lZI%k;'
     'lO7_CnLL9eCKJ<=V@+ws#R$`^&?1t-VW7)~Wr<`Fdr@)z04W^uKlo6RM|?g(WI9q6m+`d$Va#j$uT5*ic3JyhKq`@Y')),
    'backend/app/backtest/emc/test_ember_runner.py': ('cb37e90d64de0da2', False,
    ('c-qyy+j84T(kFh;r@&zLTLEs0CaHsMy4fAFMbCK0r?J#Mo?vScAPGubkpM-2meguS%+)@?#`g^S3VZ*5lzEbW{xYiyg##tIXZB({+BR4yWL0Hl<*Bl={`iNd>vZ*WG>e}`@mFVgn_VRFUgM9>C>&o#@#JZ^Tt3Bf7NyzKXfb|@hag&vqE)b3'
     '$8of3EpMHF{^LKLfBxq`=znMM{?*`f@FwWCyU*I4c1M?=zTO?Yf3w?eKX3o@AOE}E={{@xk=hx&e;xeXaohnQx=m*=nPsyicHT6d>sfZ;BuoCeT+PN&+H~kKyH1=%IEi-GOZs<p8D*)HOr8C<lSXMul~c!?&Tg{xDhks0hPvmsoYRZQNyA0t'
     'WGnhKb;4ETTqpGLg!+)IGbg04$4NYKvKiGH-8vcs50!vWe=cU@3+Fmao$J*s%c9tsu9Ah5T`;H#_X0mw>p8l*ib5*Obi>mbmCBfw^KceBCx3nCgw$YqL7hpd8*$={lSw3X@EzfvdmcN{*JyPsNZ@Z)>tz(7J$b={a>8?fHGPuWSvZ<UP3cCI'
     'WwZD^m0y?9GSk={U(lCS9#StRA;G%{Gae|th|i;m6Hc>eML1f_;&n#gsFI8Ys2fv{c*FpEwT{+QfzX*Hs|Y=fo7`o=Ol+`}%qIkran+(`PcK%<^=^1gtxx&YOW-4pGRzV`k5<Vg%>+}8qbc><=(I6gERz)tJJnCCNI#_)>ufeRzpm!9EZQ?a'
     'Z_O83v{+&;_3!I&6$7gcM*JkqBBmhq7QdUOw8_*piRM`-)t6y*F`tce?N9VmUSzjRq83$rLjTUA4@5=jG8{*Z#_9V{PM>Rgx;w4K<pj^(aupHj_T6YP#lQpC_ZvytqSZZHCGpVx^T+oC_l!Qb3x7HpeE#(L<D0kd<XxJrJT&suaW9fZ<ob=`'
     'Pqa2$d46M>teoJhLv-i4C$Ep*eF}~~eG0gZrsE#J3O*g3{uz(*^7!cVC^&xm+4Xx3nnbG)t!1+Gg0D^ILlQ@R<MZItM?J(KzyO25Z_zqQ=3gVvZ!Kxf#92DrKWot3w1CGJk#Mxiymphj&k(4?ia>w{Jyorg5lT>rsy%mh9uuk381<CK>jm*N'
     'BL8^l{J#INn6JW~GuUr;8#1F<%$h)3w60d?MEL68U_tACuBTfU5^jTe5}yaMyen|4V2SQE5M4$~V5}AZM)dLB@dLfR7pkl$BIgjm2FH)a!6TsNo&5aMhkqMXnreVNdHep~)7OGn0OU7=-wTz5QyD6X0Q1Z5@2dqhU0%%M8#7%e$KMP!iqB_p'
     'RK@C;77Rf0zyCI<b1F@lu-<*c>UwkZ_T35bis4zK(U?S2T0hbF(#yt8Cl0}LlS_I^vZ(KBwu4{vh3h)ADZO^0c^Wa(zzcuad)98BaYd4$app~3$GO{~dd`mh!46v9**JIEnEpar8`t^H;p$L`?f`AWZE%D9kqbry&{9gkq)YgZN75n;5x=7T'
     '6GLhoAN`%jHgUjdCt$R1zO=NW<M{wHasJRp>B*lzem*^GoE*144_<%#d<-@0^T+oNzoa7m)fgPN-n{*Ma!S1T@AT@<{owW-G&5|UflueZHjN|sR<tZF0YYNuX%tQRoqhlD{O}|q?tHUDT0;~O{$i+0G?vv2sswTUw{K4WzQbjw7wc7u(gwyf'
     '_;51#68vp2_>1&+ukos`QzPA}J^ve+^eBOb`B0PlimsB_d*9^#Q`P>yq9sB%cRm;#eSY_MVD+Tw)PZ?Fbfa)Jzje<H5CwP@UW5C2lM$&(eUe|J{%)t~j7NP4Lx{6vsUDv^NmRS5h&V<JhTejh2b<SCfB*%Mh<%XsWaP6zBo*ZRHkeKNuBhCE'
     'uyss&*8G-4V&CO4xT2~ASgHLGv^7gfs%Bw4j=WG_`a;J{BjK6)AWQnAQuR@_`sl3LcxX~c2cOQ)gM{>2qK&AZG-(kg=Op>lfDke!uw%fV;};O)Ya|i^-}jFS7__iO6QI#d6EPWK7HC8xsl;`{6#4_N%2n%}Xv+;p#GE419h$m?l=?J@UEiL9'
     'mFhv5d0DF3`<2?$T3-w3!~<c56tpa5`gnVCT7dFv3-vu}>em*j)hp+TbJ!+!@@q?!ZfDmyI5?oD{xSeH&BMiL5;|GW@v_!DIw#e#mCq-Bk$$wg4bU1r-^?=g2xS6F(CuQB%*{I)7k*x4xA=!N?_e3v{W8maw%2K#y!}(52ap1-#loY%QzG&4'
     'g|~83(yGF_<NY%EWzxf6z6-E0vDm=#Tj#4}z4SW1|E)R|x-glA=XoDiJ!ds^)AfRw0<ABaUwSPfn$+3HLsj!g%4O!!Dn3<{>ALRUU=htyCJtlL5i=IMiVa65({SN<Cq5fI>MgNz$2;{~1VmKcb=HI(6|u-_I(HuE#>|$_Y?v_YWj+u_Q|tGf'
     'jM;w%n5P>C!{VUn%x-9X(E28jP3JH4cQA|bH@7lc(^RG*?7!;^dgQ64i3OOGT<m1j6Lg4GaBsq(mcG`+buC)mi~*GP3d@+<(n8B~lX!kxgB4el@`=ygUHE>ZwCKq)T}P%cozIqF^MlsOySJZ)vzs%!AD9HsCU>XLb$|MBjH+U8!W_s}>jfb;'
     'fHj3Wp8J~Zl1~HIAEvq@RhwP%`@e8WX+An<cm>2-Z)H8@FWH5_&<M#WqJJv9jz1rz2D(`2yO<~X8)NpJ@10h=)3K|fDP40B-guZ$RlP}-5B$PMh4qY%(9E}17~;}%pSZrNMC)dDzE0LDY^%Ah2eAyRo@?IIeZ?H87xW~}cm3@|;T5L7iMcCr'
     'p$f{I6+GuGjgetESMgWQ$20?@<{nxX7=&M7#+c6UoS{X|G!~+qCyQ{2(KMY)LOa&rB^DD_542BF7hUD?s^JaV5kk;*z>V3k8)*lQd`FlkP2<RKyg!m9@V=sc9T`=^Z;ZketOSD1Z=90Q1z$wr&=p@7BpvvnheE$`qM)YPdUET%r*=eNb}a`T'
     'H8FM3&%1dPdnZT!M*Gc_^QJs3vI4AO5r@E_z$hG%1B7l8=F9_VsWnCM61kSDU)sZ`XK)?QAh2j|UOFL>=ydiqa<1Wb!a|e=$!gac1v+}_gOF91ogey6x6K#_zfes52wa^D@0hpRd=($3glHCLpN>ACo|u{zt0{eOXEY~QG(LBuKPoez%9n;2'
     'Z5sIsyDP3>`=cN5(aAe}^yTBvgU@*QJUBXj`{7S`Jbf!(m%+zlcSB?^C~0bhGz&Nw_V&(*=2u-sJ1OhuL3Fd6(GpAI{+p2WHu^Zp(*7R*OSbf{Q4sf^9S{|Di&O;d8vyD)lP^|#swD#{?RO6ffDZw9uMC(gP*no4519!VPoCUO-Mgy|b(HLt'
     'E1+}9sJa5G@(J9?B3%|s$wp#Gg=T=8wC^pO{+4el%LFR4Ym@=wwFL(qlUXsHY8N&rl`+B-Ob-qQoDv_rh;E$)>AIG~c0OCoAo}^!?t!cWCsYO$z7~HfzmG!pNZ<0BnA3tY>%pS=E-k8V&JFzXnxJV~?bW`IZ#}7lb!pcCf>4Hbe<jIsvQIzu'
     'efbphR&0<6x6`#~d}xHOA#b|}XE11M>YR$iCT`$ay{TQz)_YlO%Z<#c)#-e4rSlqf-WI$Kd)>3<Hl)eRA&<R`DQ<DKkM%~J{Z-T1Bj*09j=95(ePuIuGGa!0iN1mvvStAFtCd#ItHSDeRm0r7pxSF}DlprHB}yU=8rUiv6Qz;F=3N#|*JeKe'
     '577U_Qtwp>Ui2fP`}|{t2b)Qsyi)W~CPNz5s8c4xAz3@53Fi}QS7F_&TBB>%01%OW9iQw1k{^K}&*iV%icg-r%K2ltBZ^g)r2FG`Udl3k45iGuoA&e$11zFA8pFv1FL&=wC}Ahup}&`#AK@A9uM$}6t6BeawT@({#9Wv|k;-iZknsVMc?-Qq'
     'OC)+lw7y)YPo==T|2%k&mn)LyD-v)|84|zsH_8|qg)5IZjxlVxZEm<|Z!#=)N0k+G)j#nA6u+``Mi}UXisAH(#9uTf#Q@!ZH+X&OB&0<)or~G|1%$zM(;3eb$e6Fme9e0*wl3+g%gcDb)!tOlSvY_D^WgKq_Idp19DO);WDThw!g17(lKfVs'
     'BqV-x@AYGN6-%6(Xc|+aS+!0W!+vWT(MlpV?iK8=RZ+FJ+z!{P1W1POGv|_0TkL~T&~$DBC)ZPYP76|3lSa?!w%VJa-D6^7deU>1+%8i(xmdH8&^CkN{+aWG)82031Z39M**G2N`+kkVwW};(ygjs_rm#6$&zvU$u>gun4tPzMtP9=G|JrB6'
     'W2uc;Ru;v1!fc55uz*=CiABO&MXnNQg%2IVv~-8ccAajyH^#qPHnZ|+RNbMOv0$PTH$Y{@NaNow5U+TPY+b`laoNw1`&GCJEVaC`G?`Dt#AghGAh@^O!;-ZK_0qN@Ng(`S(Sa;to`<bpa}^k>z|Z}Soqkf)xl#!`+st2#rpEjgGP%*D$iR4='
     '@Fd&h_+7zt^lAFoY8TAipnj{}Ztoo&>^;cNxFV^hfPuEYb2`!Pq59P*k40_lQSUu(AHKcl248kso#*s}V08|-GuD_@-{dv5CGV}ls0s=ThqXq!SH@!jgh2qmP<>>0ojq#^#<S6B(+4>_IV^IMGBZ)c#M-ZXECrJpNgWP808U^1^mk2m7c{>C'
     '(W+XVnhJMqZsa_D>KwMWZKE(#G|q=QkEiV!ExHs^t^m5d*S#QY)vr;n_P{-C-5`kx<qPbS8T~+oMkv|TBSma|enEPWxE3Mqh%aUdaXw`ttN084R@>8AvUK*^&VPtRb7tVpm^#7*d=@MYK$5_!;%3eg-VdytWq6LBi3$kQ99u9agB{^CulPw('
     'g3Fs{g4Cw`16`LC8mJ7AJzlM^*|+uf#weTw95iBN6+1}pD!xzK;FT%8!Z)@96mwqvj>u&qEQGWJxHN||{$|#c&!U*5Ep|b?E5(iU0{PxiyoXAm3vRLZugI7ryQBkF%{n965jTUf>(UIe>ks0BpjLLBj?cBPsDouTqLvK9^d>E}BjmAE+Gl`o'
     'z9`LsG$HKF@T*B{mL}Av1!2H1SNkB<{!prBsabj+^zxY0knlc87&2*@q!Nr3B0fq2SWrHrk=#%T0cvWyl!=b2!dOkNW2II}6{4RD4BMh&@gEV&P|geGB>{}1YenFSi1mt5TOc|N3BEg{gTWjW{o)5F3@`(jvM|6Z)utZPDs>+J3_HCuKR0p>'
     'Wisa^i#J^_yn6Cd9Lk~_iz<0`y7@LOcDz_^67YT_HGVm>QPGG%+{-A07Bzv8ZnxUGCYSQ=lXu#5E~DGN+UvOL5k2J_I#+o&)ie{#@A`Q+WglCbfc(T`lPZap!i}PMGHFV!U4B;~iUZ^9kj^{dWRg1TWl!07a9ALOjHWb=#BbNsEJPy1CQ-B`'
     'mE4)ao2NEMgoh+kp3#>yU}uu>i*d4!X|7ZF5yijJ)MST{IUVRXkEWR+gp_QyBn#((@eC+$pz`=ZEK(hX7xzqt%5w9-u0ZGrCadszLUhcvCKJ0B)xb~%JcuQyh#yK6VF8t%X`afuFn_9b0_!u?nB^}4iKF`DoOdCo$~Fz|E;lqSZOapV?$-_4'
     '{uF(!{mx*c!^P*U5ZgWy&y8o(>=uNeOlYF-;nbaEQE)fgxWaDP*MX=(@6bOp`#fxhpAX$gv{XT!`^Ggd*fM7%<@3f%h*zGjARRa(b;uMMYrX)<w(+0mtz*>?4bF%yMuizH?T1*i0gpNv|LHP;P`TSQl=U5}9YEUvmj~Olwn}niT(f@5q{dQC'
     '#N$|N1M_<*2H$GlmW|k*lTRN{cWlddXNUUaaj1+fDKOwx8fBAc8m{M=CpD-eg#1IOfZo(rhxOJNbIXE^qCr{v6@-e!*ITa$<z?QhwiR?(FIL_>32Cim3|I4i2GTeu85FQmkefXv^}yS<8P46|xm0Fd*-}@!OQDu+(Q@f7zZ`CF1wK!)OpUF`'
     'pzr@$HEurkD^BN5=TP%u;fCo2ge?m^rEkt8<`{C?QYay2HIfCFGl}rkx+fSLEUQ_p6h6T+m(vP)1VU}b$9peLfx+&xviD5KBIo|GIj^tJKYf6$5F}F%kEF4kN5Ob{?y<!VOR|9h-&66<&36>YAbAG!B;RtN61RKcZUj_C$}x6BcF`+5YRBjf'
     't2Hop!~@#I=91_>O}Ocm8e}vUrT-AlpE>_6j2(o-)1<rvL0n&`nZX(%(RZuZKLW|g{NXrhBh|29BAT5G7(@fR?E`QWE<aJ_hr6Bb?p~)-F7=<GoVuUG+2`_oQ+`q?KY-r@_7{vhOe9=Jz$A8ItgWgFRlpLh_vwolKIfH(2kjzP>{7udch|1='
     '{GmN>%&XBn@eB}XtT#O&eNb;fOsaq9wqb<QSUU7?d!sz&g*tA#*KT&`PnZ7e(Vu<#bI@zM2oR2$$(JmeiUA2rm>6JJ?1)Lm!2@k^33PnF#Ehf{OovUC;+}Dw^y$FitsOE3vuk!96D_dKoY<;#n(NZCvlK^K7h+XN6fN0r5}lTbm{h1}Me3EX'
     'Se%-G!+*gMoLO{}Yfz6FxHUSOiqZr#0<|J-Fw?0jMfU5e&V=c;HhAFWw><eVvjQdOFUgpVNX5>glHOp^Dfd$X%Q!g5q6Yb>Og3gq2{UldaPK-;8>)W3l~LGN<iM}~U7O)|6j2sH`DzcMT!=Ct)K~lW^xm&?IXoAQ%u<QLcC<W@t@4B@lLTv)'
     '6qs6m&_l!k>4e&bn};cH`4r47GiCKQ()VQfd@pft9P^fI0on)dm+T|bB>;+}19v-saPuGpcJo>G^7qaGL%m^b%z*kXKWpKERQfZ&te|$9&I`Y=T>X;LEd%~u8+P`Zt_d&VxT4axCHj_c;c`a(+{@gUL}QNgg@Xe8oM?sUrQ7i(jM6Ua)|Bnl'
     'l<kxLz|^3mB|So1O2jX<r=or7X;VX0FRD}}1jKf~Gm35#70jaCSxL-h%zU0)D+ws4hu}&g>n@&zD`J@k&M}P?y@Z4f9g=ql0rvAlLQHuIre<zz4yNo&vjijcN%=gYu|zLxN!Vq{R;;l1P=z9d?n4k><P}a-h3;8N8jBR&Yhs^~sEuaj!2f@$'
     '|D<lsCjrd)>%gYZebNVLNCy_#siMPb(erB23m?1Xzn9wgYs#Jzwd)gUCNOkDV(dvWo%RY5^pljs=3Ag+wev%D&T0Ze&q+*RL!i2T1TDOP@VM~>&3HBwLCVy#-Oh91`Th{p4(W*Nxg+Q?YeHDHUOJN`lJL{ZIJq`fTD4;e2cC40abMrd&V#-D'
     'qY2B;RS+Ens}?A5s`TLzAzo?07bH<;**%@KuvhLc69+naQr}UK?LCk|s0uP3^@#Co09h;O{(0%{<=n~|a2(B`V)cp>gn3D|SrzJCY2fVJx_hF#+bu6w|Do<~VXjpx@<8ky&0aGV-AwY99kN&u+Rsa~&qIgzRLmQO4>dvd53m;jpNZnp99kki'
     'UR!oR4H2i_1fE_czDbNsu{FXVxfcqzOhTIE4a=A1Nb9ky*(v__oBYCWtfJ{Ujo{I|lele!3le5M1dA<Iu$W6r-K~r8+8~6EgFo5fJ&z!VcxzVdW;*~;(;zGqX+b}=0p=a_#>JYxA4RfZu;3Gh^y(s<PYWM(S_d03QS(niWe3J<K4s?7@KDcZ'
     '2=Jo{gju!-(kxmsm=2&EWz-VE=(JTRL#jQk3mVC-={9zc1O}dh<v0U~Hh2D1MEWxC%?J@{?f+m2ExS!r^*^{X<50n&2L;9evEtd%GBEyF-2d`DoUZ1#LSnu-kSeXC4yS4&NE|4<(!2$-i-76w?Dq~1T-_&8E@X>A1LMs(BEHz#a8q<CflM?L'
     'UWY8ij!XdbN@)uF?`Yzn)$VW;5I*@N@<Cu;GVK?=&H<Ds0@Hm#IJu-TknP!)x!qw1JH8o>OuU*QwO_~X4EKiH$;+(fY--uL*^$mhi)D6OAUM}G^hQfw-lJw5orf9Gc&Sx<vfC*%3WYA_y%Qo){gv+eM9)LP%%W!7JzA{o-X1rfTfAlfK#CA}'
     '7Io`Eh!}bRfa%8Gwtnn(9@B^Y+Rw#QbmK5~H;({vu&ocXc>1VuoUf8=GkpPB?Mpr^%-FbE&%_;XUePL?VV_}%)09cZ8}j%MEpdhg;^rp9f|G@p%wXByh3|<!PuL#8Y;#nfB8F19AzG&<E<$2G8?zmdzc)jn$7IDJfkKt)Ba71Yh5)yd|8NHk'
     'IPWVlVLbrO8DRT4vkOSO<x=tsNJ|50W79~(8B2uAo>O!bCcfS)yd(oWX*vP>GL;Z%&9Z2bdj6&nj;ym|NBZm-2RM^fue#iK-?&vH>P1_ODCO&90hccwB!~cd#2TN>$R6i-Uh&^B3sy-J&@WCg0nOm6Y=O>5?H~(Xyz?*B4jcbSon@G&1;ZUk'
     '7+#*W(hO0~e8l70H)AIa<hpL`V$0U~VddD1tK9yhp*bmcW=hmaIjOisAezcGt{xOyC%URTdu`*jqN)9=2gA7tFkC$d9U=179=sYTp@fD)+Gc~<U@e(2^i57H5+}yIl;)O}V3Y;yG|xq8fmgbMXUUNuhd5o=uXqAG-RGi{DK1`7$=HgXlXk;h'
     '6(2nouz3I5eEv1__+{&BIA2FRfpAih@^iV#d3`<%{=KQ0<hy)aB67@(>+<`=PE!EWatM^`q2!%sDa4LXn$M-BmVuQOrT2^80XrfpT)4}Ex5bKVTdNG~7)m(6b=bpSU635JFX(YtO=lN;B0&XTC0_}mt0i-boNU25?Wtj=+GonCXr4-xKRVge'
     '-c@L~(^)i!LvWN#Zna&YJ#*_^o%P1SQ1C$v1<x8C>ZgqhRaEp{ihF_VX?5ztZ7Y0<lxo9%P%5UZWrHDY_l{+YN8%E+ixg0c(^h=110qo8c<|=vr+23(c65I^B3n*ulwmv&#(i4dG}6BBJhRSpjkF25S9}sJ_0jTc91o(o;0fiGZ|yaOnchAK'
     '`D96jPP(!f@iDJN1pyz5ZGzU7YAU{Z^owfao!SIaG4lzSLuGh?^dJiABb|Qe%W>-Nfr@YEV59;(-hn&tO+p0D;^RqTou(s4JlD(oc<U+CE>0q-b0r91vx9cjrr`o|7=xNLwVzYrM0O`|mSrM#u?`ZN&$0{(G>iaklMps<%dSITZC-FjBCJdz'
     'b8~1`lJm62$?`T^MUj0LP6p+x$S=takiF;}coX03R4)*i>6hZy3*qv0A@cQ+@%aup9JZAxeo1Te)S2cH-01>n>O14guKw$fKYcj$p7^q>FR+3It$G3>`}x>(@9&IAz3VJ?TsuJA4wzL*p2o?X=0HU%(D?W(4(7U;kMZyMY8j9=^!9_}sUD~j'
     'i7LnfK9ilQw(CO&e2MaxK}k%%TN96fm;x6&&uAC1`=X~_Go}&0&q`)}6V}<&DQ}m~#urT`c|8n|tbdx(^^)+s-{yV9sr%vMDXEZnyMYKY754nn$y5ZH83*A_&zZWfk4^@haS3jj8)B6-{twO$v7YFhG*0IfKdI8G_n9W_7<HbINcEkg6T;=`'
     ';7^0kzB717Knm~Sns5dmj@_zbvH7aq-76k}HpDS?fBJNML}tMqPwU1x8Js#uECSTE{zo#4sR}jGzoU_OH@*tIxe;&1JO$Z9l*;jlzWnoKj|A4NpUj?i)$C^J4=P0DjuDKAAa9;Dt)tmvBI^ZN?_Qw@ljjvq%Nn9DEGc3>$h?w9QA`Tv47vc0'
     'udpw?-MEN2D7_NcSs(H1{6Lm-yM0#c_R>kpw5MY>AsV!{z=TzeqU<_~co(ms4$m_a6sjUFiyjTTXQh+)wJ&&ksna1U1MM+0-b3Ym62-e*ra#-=3UIdy5j*YlxuRFX*mr%WBVl^5K{Oi|<~Mc6ce4PqX4rW{`N%ALWiqk^Ex%{^Z>4WYdn#@R'
     '+gyD5-~YB;3^^^2ZP)u%k0XOsYKnVzl?%b>-{s-zRy=WC7&h}E9*%WV+-${KvEzIu#E??;h(BvlJaUz-#Pj{ftXaqAQW7Iv=#q&Bvcl*IN6?hHO+24&Ip;=o<QQaCFA|A}Wd#C(@E1V7Eh<+FOHgWBQF%_VNzJ=CSNWM)J`kz;)>J)X1S57C'
     '9l0VJHDS^U1bwWV$9KMteO906d{^ml^23m<K#`M^1vpI`N{x2LLH4{HprJ^#y@;Mtrb4x5QllW2HoP$c4ttWV%^7SrnkR`d1%g!|6aVn*4)|BoC|YVJ@>vDEc8$V<zpZRn%qZpfpgzN287;?SORAzmJ0|_3cH?VfMa~>x5Zt>_gb4p!-%7<>'
     '5R(<dDyyi|F`piGbf2+!(kxXm<_MmYR<ZUb0a3V$$RYJA57jgw8ayI@%Qx-&Yz6-EF}6Xz<!^B7x6bFu$g}bLL@R7Jt#wQ#mtLOAuy!&`YQslmq{*E*At(6kStqkpOxG-BBqN@^5hti*X8M7StQL}Eu|g0B<_NFsOUxsyBRV&!b{(NZDwIu;'
     'jp`aH<k5WkQZ{VVw$&t>M;Sz^_#QZZgtUx014hR3@J!Vf^Z3ihbStD+S#Wh}NAu+-#?Hlhm8n?OC!|s5HqMa)^C1s4&8?j@SwxCGutNn|NP9>k3#IzxukT2gVvm9U7<)t>(E-cgXgXKgHFY(=--5`$FIo|~f(TIGuA~*<mKC*h8Cp64xO2Zv'
     '7^s?3i)PWj>UK#j^S7i^B6fvC5C59k!JqBC9_%!CJ`Hw!-)&4+GlB~C<=uCDsP^!l4!v$LS7usqQ?^xV%)hC7Ox-0-T=#Qq;;eJ+IZMA+YBYumeGJI-sFM&~tF)+$HIg`x{@a@GDz#jo+fFypXJ-waxlmgI5-UlR$=S(}=`lbR3~6{)CptO8'
     ')g<Gy_Vx9$;sZQN&Zrf}d&z78%XuE<{+MG!RB|~Imsyh(y$HWXd=kw{_$%?PX;KO#t3Om}Fd}HOBnpkOCba*Vc(qj6f$lHlp!S;*L|52VCL&RqVs3{8z;*-u6HZJu$rf3fJ0TS)EdQ6Ng^URtW~Dj%7w5Rs?QEN4;(e0D+N3qoCj)1x_Qez@'
     'o3x^&iE}w7X4y<>I1+N<oftCg%mi1t{bR|yR#pfpoIR2h9x=P#7AR`o{RUECC<Y_hM<VMq)}4+-e2CRp2O}gD@CU?xa^z7pyfH!?qm`!9=Ti<&Z73vlkBIZ4LYxR0VB#z}wjN2AnikP8(;=U>C?we%dQW6_nldE6HsMPB6o1dB0qTORD)gJD'
     'D5;M>vcgo1Qmf9G<sl_Rm?mUu6mht-6_;;Ew(>Z=)dkyR@`F=lnMmbH9>n}4Xi5y3RZqw78aT>+DOMTY<Zhb0MMBk$_QhNE&-jR~-^ec3zgyIm4(60+qd;tyG>mIV=wD%NGz1oeaY+!?bGi8OlI)qd=yO)3C0JE@@m?9T11my4C4zL4c#E*&'
     'ZwfLxegqSv!P<-})+{DY0_E5iX4T0PCB@}LN%p}%#m*il*ueDikygYRABrBlYrTV-eS$Tk)z-My{%EA(whzKBA7riNTE&|ZCXi!KW>Xd5L<eev)vCj1rNhgpM4zq3eYE@b=K*?Qv{@uhSC6ZCiJZjlFEFc$7<y;|e~|gBa;SP*oj;ydp9@FJ'
     'MJNkhge;`tHJ^W7lT?-%C$Y;wwj9hxlS(!uVgI(LS)9%XKrBwh_@`=@TaJc=hDFvA_e;YnRa4lGq1IwWI7U%JBN*m4ZBFHDpt6GI-?D;S1f+z}NZ3X*$OF<;zb`^@)7Y{dYsz%oHzFNjcW`-~ynWyLv!D}`r))-c??5N=09UfAPW;}t=KMFp'
     'h%w!R?&M6PYqNaW^rU$O>amnX<7%2=ffi<&8l8A8z?RYVLdUch&Xb>#*;Fqd>jWo#(mD^9=}=X~%?_^al#X;`?1t<FLg-KNYpD3Ga5C`}gn~tRL)a_f6ZWjeWrHSGC11WUE|2LfCjDQPS3l;lR>M^lt1qaqW#r}vEpz;E&iZTa6ETZV6A-&U'
     'pgz5{#e-Q}qEQr5>lNtw;#=st%9bvE=RWWsY^aY)kipgez$rL#8Kbz_MV+itCy%U`asXRsu45+_EuGNbmAw%baTkSSO~0o(zmT>b`4FO|NnWo{0<@dXbL7_3=UP<p9v64~P17mlzE_JjOs!1KJz1d2IW&sS;V`T0D={w`v&B2oMAt|!$UY#s'
     '7Q?ZO{Z|=EId1II-y$`v=%ND}MY}X+f`~y^mF2xsq=M>nn!q8PC)|*gp(KfD#w-pb&IrfcW~(&QAq{NEV}+^R`z*mo3mm!0Xy9lxG;mAW>q}uKd)7@%xiZe_TGi4NUt5A66mkPH4pkxzeT?eHj@z2Lce9&KPwdx&ycuipTamjmB*itfCsxH{'
     'fuG&zjSuSx|B1<LAe|8_K+meA?Dh(C?dv1SN;yJ!O~XUc(>#E{_?6YgHIm6satV-0ktHgXK*@BgWb~^BB-BSKZ1GX#Rjo{bN@Q3*&4QkX{>f;vgjAavmt}dZ_+i0sSb-0(KM%0AeR}lj-2gKa(Bx+8)WH!w=XCJpwCP-}Ljo_qeEaJKY%%vO'
     '!To%SefN(xfS-@v{WLgnydRs+&UhY$F$bazy+R_KX6gJPj)3Rx)7)*kvabtJqbp2Bbs6r<GF*h?iy4Qc(z3c>g<KzsF-Z;h0x!l@s^2MvMy<XY*NqA)(%E(7bI9xMPM6gqeDhjO6JE8dvL@RDm%qNnmJUz$M0-#C!r@!Z`BycZzpj<$qnfbu'
     'r;aj{71i3{#x7Z)E#^savWK069?R!y!lZuxvB{PuMa#J&d#PL7vr~};Q@?L8GW!PZ2$xH2-xt998fvtHM}EJh&dBq(EeSgc`o6wMp3{1ZY4ms>=7FX1#Y*MlJ<wvN+B_kxrRJH-WK=8}bAJ_$2T75iU+WoZG*kNC<bLOMLGK$qLhoaw+HuVW'
     '6&3Ge>4mKriN1wHr2Yf8KIht(nXEvpI69RYg*eU+gTDpuKAr|Aa!U|LQTD&t=c!Ym`;970)`@DpnJErz`_&WM9nzJo1=v7NuUfb=P9n@v|Jz!C!@ZbhqUq@BjnRY6RX?uR(GJVWv#<>(n<zTH_dHRj@vXp8GEY=;d}F=vNevb6G+D1Cq(LPN'
     'aXd+SR@BO^Y$z(s0s};fnT}9Zm&1fP$p`1<XmXgAZ-L_vu(H`5tkoR)<#L(13~-wUQPOG{PK9r5-BK;67Wvn?X4P0Fwz#f^{=lVJ6^G4>qBz&CMSZ?isnLM17!W7w;AjlyG6*2i-j<ro@DFOkRdJp?B+j>I@vrQ(yQgC1$l!`<iW(cU6e0A4'
     '`G?`yXW(o_#o->*Z_QO+rv<3N>t?Gp3ZCi-S!s3q9V&cM2|q+ns!+)Gz55=@QGJi><p%3KpIiJv@WYYLn!6~pJ=DuXhd?bHPoBUXJ;IN8Vr$H{JXaU`$vt^$xBRBR^Fi`?;Z`z?1|unIz1w8^q~t_BIS%an@s;%S3gbuCO=dW()<>R`IJ)km'
     '<z`L9R;S(0#rZWSBas8H9Fn35P*`E^!x4F`6Ox!)X3cU^E~``@9F8UmggWHV%k$8y9qaO)MAf?zj)~o^CY3Dow$z_I*4y)kV%nP3WLrQ~r)lmSsI-slS<U+ZV3(+^Ro?91w<%O}n~=$pEq9QdelphyZHd`EY_|(5_Fvha<Oi+%mBLBvVgtwM'
     'i3*w>b=v>Y=Y`U?0!_^`sR;-B?KT$`zT$l>PCaKYnyjO-Z=;{;73su63<#uc=T?`SwoV53F23mAm514E7ekF}7b3?7gt6Wv(}FG3@sr}|;h0Ee!G<cPZ5Q=a9Ioi&+EZpOj8Gm^A_;ZW-z+gglJd%OwsWSMPC4tMDz(FQ^GSIq1$xIy1}GMG'
     'P&hzXY)kFK$-0UHza}^24|<!<Vh@96abojiE}7J2p$yL_KeY2pB`RO49o|xen;=%rh03U41-OmpVVXK`5NW8x+CIj{^~I5Z%pP?j#Z_{h_L%G5$=REpb0?1f9v^wdjS5X?tZrNKHye&{laTXh>IA`z$^*UoFuE=8E{vcMj&AcWq?G{es*m*L'
     '2gM7ZCic}2vYjyW7ER~LSCf}?p(Ey`AxU34Pl(V32;uf_<LhIdXV|6watB<h*BfgfGUn~w;^6N}k8t$U`#M~lapoL;*gwnjrk46=oi|;e{41`|kRT4VDM@2n_emBaw2q$5|LbpzxNl5JVodo4CYo{Y4l#J`7D2r`Y{NGic^y6#bJ)?pIyALZ'
     'P^qpeblV`=!><0-g|nQh9Tcl|4u~l}BhUnlT`kxjK5l&!E7coHw~)02eib>R#<_5Au%EtcP1p0ew<mc7i50cbM|E<MbRB(%&D9|oD!{j{)};2q>^<yMSy@LNm{pP9#&|0D*+fqeOF>L2<d?VeNttjq^POa`d0G6HnT9G#^CO(pSx@0p?TNHI'
     'E!gR*2z^j>4)Qv9WK8NRLm_M)v~Xq(739_$6X~f%!2<Y@QGyxs#TMvDRn<66U<-Kn?A|pC{eUFHVfjAhg^x;l^bks3G@2q#{|_1XOn2kiVORRQW#d!M`!Ue$I+}lt%xOP_)8>gWmEh6mn{gJV!MB`aKj)bt&4rNMUb}4#Jn!CS(;$)wu(>zq'
     '3{5s2GMO_>U#>K+5F@%-puMrL@&3%hJLx@=3wSJn=6rlfnJ<lW#pj!;VH|S{B(z>{^vLTL=*cseE9=~Je&dp`mGTh`uEs*aE3KN6n^M2fYlf(Tv-w-!pKSa7WZU;=(oOAY9a7CR1(Q|-|HQQDZ#U{41WhV$%LdPEs<+UzajBi%(Zsq(O18KK'
     '4LTS7zcv)VI269jlxq9=a7>ZZ)K*Z1udwZJ?b#c5yx|a2(q=E@kUmjz6dO`ER4%JwlCbi?+{W?P7L<&}l0_$!>lD=2{!8PyoFq+^kyrAe!(hst5eA)tMZ=4*Acj3!wP!7CoaINM_yv{s=tX?%nG}VARZmkSuEmpOVNp9ATl}6-rw+3Yk*@-~'
     'Sy|s*hU*mCDP$>fVk~fIy}#dP52UG;t!R=fwGQvA)zP({muty2Jw;FudioCdQIcFD@4koQB&mG}Kp&Q2J!y)ImgR(f`m%7P7Xo4-DKNV_R6<TV8~c+F(D2b6_P#75PE!O;3W;;uN~dZ$yFZZ7xfWLd60xeYN9HgAX9VMmFXzE^IKNbn)GhV2'
     'oQ;vae?ChyHJ&ENPDo|WV5P>Oe&K^as7emzSygg%<VlFjuSv(b`*r9t3f(irc+xM9bEa9RN8p(FnS>ku$_fuiV3Py3TB`wW3o;Y+fu84e6Syqt&lUYy267c+Sz%;sjHl<w{jiY46jX#`n7FMekW5Uf1VymWxRw%)Tp+bjazOPM@5~h1e$(W{'
     'dM4H7E*1K%Qg&Ql+;Uo)kH>tVnUnJ1mEggIy0B(^pIFE%Z50lt3Lnz@mH<3+0AzYzO}(KrXq#Fpxgq9*eTM<C9Wa*p5i2d{!L%%`Uy^#eZ)M@eSH9dX)0emmb<vo*W6azJp)az)4!qpJe$~_O0wS`2CAY`{>ttv@gwn2$g7!yzopt}JY4VKr'
     '-47=N*KZYWT96EvrmHIV9wDFa<S0yseP%|Xzfz`6l@&52dD#%@nNoAlqdvH4nR&=^nem+y?pg7|kWxK4D`ZDU*=yyYRSuWLz3hY7BK*uWuhWoc-7v^ut9`&1X*C`E522dBQ-xe!-PTY}Jz<zir6v_X-Rh!a6jOSYN@nYX*<~tcvk|<dxTewF'
     '^=%kY$k}EirNP_L+B^(aqlbIlrnAS_Zi=kJ-)H$9q!=mRJ!Wpy(U+R?n+_*lwy;vQ#yPo^93fX$1{u8SsbZCr`dKi_wGA$MWxe6;Z(ce@3nsr~o&?2YCVl2UJYbqPC2XzF%RHx`FQVeJ=_R%olBZHh9LB{o3)<e!P1$1JgfC=-5U{UB4*((*'
     'PiBkdJo<n=tz|flyrlnS*du;VGjk!2$h<k1N6gn)9${63Li^O6SvtjlB2T@s*CyJLq*#3!WR3=<v<nh)Suu&K*1U8#|1^%m73ZwrHC}~K>k`QOf>U#x_p%PZ+UNp3C45O1)fr<K0umvlWi%|?!^%i26?bZj_g~c479ffn1y-VKq=F8=p7R}>'
     '#5s;g(FxCyA*%5@(1mZ_9i0XyosXzd;3pnvt5)s$(q{}HWM>v-eUX$o6>4<$jRvq>MT<T^Db-K#d#$7pw?@mzGt}%WR(DLy=nK9lY;pn#8ccckFJPSFz&bi(?p5UT{9IJ3j=uQ!=o+tsLa^(#Y~EiFMf)Ji<ws}~pkkH>RHD?5Gf7KYC{|Tb'
     'P9@MM1jq$@@d@G6xv=KkTNL(T<&XN*VKIp<w^79`hAj0r4<D~-cjY{J<<2>i=M+(Mh9~6~yKGA1CMM>K3E}Bx>kV};mA1_MOujWNoag!O$rB#1$8Ls0teV4p8sQ7^V>F%TFW8OZZ+H(xuA|r|*06s_b8S2)49f;|=<7|G!^8R-&yd(a-2qy~'
     '&Ysz;Cw;JKU$Mvh8JOy^zdPZO{Y-~fF12r*<4{!0=xEJ5FM^~ps|TpmT;B)QLfUz#Phdvzc6|B30O9I6LS8%YB*9Tbm=Y`@uf6!7<dy8#$epJKBX#hw`44!9+u_M|j|QF<M_dOLo<qSpPwC+cK(gWD&$st8A9o92xvMHe9g#=Pr0(lU6}7%;'
     'ZrP~JXtS^+RNRGfRn5+cCB4ii968-cRf>44gqO`rb+WSN;zfz6wXbO3Iz0BXb{T8?`0IJQb}G0AcHtg{vo7CNfjE!O3;wu%ez}?j^nnSs`n%Vb3EtM-$Ift0GhHa9FRCC7(UdXp_|6^{kV`<shhb6C?}DN)bU>gME}~VJ-1?0vROIc>R_rxl'
     'EM%C9AghwF3W!r%v7F{ZE6q?~M5k8l#juhxZ)cZ<s-zBnDE+p;%O#8SOU2ZY`WTnnL|-4^NwmhXIG@X;J%2|3KDUso^#tG|pG;;9Ja~NQejXehzy0v1`>6ynvBP^7y6^=q6=)wmqP0WS8osbvlLXTDQV>hx{likLdk2R$ZPHJ>0p%|c;5FjN'
     'zn^b$;Fy-5B2+NfYNC49ZS%y7?9?O14@sK&3|oVoD6w<}m<pl*Jt3YDG?k}PWbs{`?i&2pAUjw4L`_v{AFem9oAnNR39N}gdSfIyb?XKEqgp;tULR3L_sq^qsp+jPm&u@p28x69ajU3Y_OY)CfdA4Iki#}dyIFabXgMhxl1U9HQ1H>`Dm|!!'
     'P%M4ap1bxmtE0}>;Vd(^iD}I(u@j-?oBt}aWwK1oZ3UbM09Fk<KS#GJx^Nz)TS&p4i7)+gbFVsMy4xwB;_Zjy!Iz*`1T1t4Uu}iv4U`l4b~?|Is%(M3I^FK(-VW?->wsF4H7RB?c#VLSrCe$Tt>HS6%>R7-4dQ~0^*;?)b?Kq4Gf65<T<+g1'
     '9qSQinehX%!%Y1$*{g@8$m=*^F;We`mXJA>dl?o;xnsH;P2I-BpQy2PUYN0zNB3wLxZmW3*g(aS!!nHO)ralp!VHBy>9dnOUwk1ZCWrW5oSDM%Ngze`$o6Zj6}b>V_5^y8f17cxGj2m^XIJP}aO%Jndu+@iaX%y~E>y>g@_NfR#$27JT1Qj5'
     '_LT!@Ft5>3HTImN^*MHT+xfe$dMEdzJm2l^<?r^koH!(!edO5?j*p@0{?O$<afa`HU(-$@%8=Xi8?j_d1JQz<hk8ebvt#2_n)WNj7`e%CsLbqG&JcGG=qnrsty^1w)HmSl;~$l(pwRKCj}EC_#u_23VtvP9JZ2WHQU-%9=0}fb91QhRN!;Xo'
     'MI@trp5|D#60fY-;euV~dv-)(AijFumhTUBwoS#bXP}&!+;mvP9M`X|u{A~F|3-gQiZ(mnn*F7|GEcLF%3+t`m2SYK3B>o(o}3J*uc6QXaF?69QCz#-;C$QgRwE#FiH-V|``^7!VBo)<V(;%a+`&SR;qtflx%K2b|KI=7_jdd;`DN0>UnujG'
     'mdp2>{PxS_JG~eCqvOru-#8xxA>UMCKwf^ZN<LBN2!G_=0^j-NH^<}E`<v|j`p)o|N$c!8=b!)cf9Xe>sqc2r)Q@GBdH`(2r+K+L_8Y5Xq4J1`^5y$K{+F6_WSzFQRI#mN-{YrFYewce?A+I)K&m3;#Hw7uBhufTqgQ$Zu{!RZ@>Ia9LyLeV'
     'Unyh*7Xi&C#e3H=n=K-k@r7qy#_Lz_d!)K@4em0T#T+PFx)RsEU)M*@=FawO_FfNM@#`U3Dqoh}>C`sq>EoQNI@=wDhOjj`SmF9-bMR;DWy7&tep`o#Gj;hb?y(wA&so|>i!hjy)WKdOU(gZ;>74fy`6LFRKY+p<EcEtep)kBbA*@fGNxy4f'
     'H?WjTh+5r)jYL;)lbqYpY-Q>zVeX(hO*xysb@9d<*8;uCpH1fegSvG5ZC$%?TTNT;Hj31ZUxWet>hc%qTy?g~srwQ7gz_g(teSSOHq|Q=Ivu4Bo6P-+0ZTq&b5Dq*yd81aNq+M%2Z<tFiNn3H5?<PQ&zZnx)^#baec!~#cgHPmCE!-Puf>=^'
     'M!mU0M6MWBlb}=e>siphr`EH=w5dwZvco0FQ_l)zTx)|<FmN8DV>GHDT8sm&8G4gZune<{z9m9e#EZ^vgW06-4&J{Geg-P7%froqXo!gboS<(sR4&RADd?a?lKKY;VQ+=K0X2m+?5(TWn>|HhafEStZG~6NR(#U6FkN}E#22sl4h|?O0q=#I'
     'YYhk&R`9P(HH!4@1EOo1r6)(u+bYIbQC$I+{*VM4{VuD!9GOvU(;xOa9N;Uwf4OYw*?>(>!jtUQXdMMCC03xpzdkksbiduLLT#<0WuifweC%9Eus=TzY9mV!mhsot@vGqD&x6mO-yRQe2YepBU;-VkR$MWd%+e*;9`vpN-Uja*XlrT_m5McB'
     '(?qb{2ZPeORzPZ;@GsHR^zTwikz&{BL+U&Y%5Pke%DafNPy*UqtCJkop}Xnk{Y1G*3t*N3qD-=t4%_hct1Pi!z|7k;R&2U`ZY_yUXP6AqOs`gcgN+ruAS&X*74+r|2*oQ)pRFt(vpK=U<DAdFs$+zF%0<3YR=y4j2U|q;Gi4;@*E?9z`h4N<'
     'EWRg&-_>I+2ENF6Wln=DVXU;pj2DtxUseJ$^?|NcD`}NfCnW+m21`suu#D$rIJ-`2y<_#D)70G}G{XZ5<bz&iM8P=yDsxbYaCl}mgQC?}zI+PIhx77_Ze}4FVZ#<;bI*b7`=)Y#Rqm;gBM)Tpi6l^cr0%uS<$RWLSdY5GM`7|ibs*ssrdQ!)'
     '3J;!drNQ6BUbl_w?G2MKQOt@z&~K!rrVa<6kDYG_J}<DII;d$BE(Gq$w?Wlsk*Py1C9ax)(t?5Bs4X>Hr9I~py)aCwX^QXM<WkAYP0qT))QUYD^X9K%R6XJ#Chq_)-zIvb_f4lD5UqP>;SL$sWQ*sPmbBuafqB%VcZUdkekdt6s#pt6RS8Pb'
     '&x2ERs{T7+JtV=B^=ix)!s(6^$P!!JhQHe5${n*?7ITOWL^SU=6awOLJyMD|Z!(HmjjGYTK&(`(FEnG8I|IiGFC!b;gty`CR7)Clggd1L6{1q@NNiP?v}_ZpP5i^$fh7pY4?R}$<2M~LqNve;l$T_sGqZ?S&~G4L#L?S#Cjv%Fr!I;H$3$RQ'
     'nf#u#ynp`VKb^asrn4g{4^**oCa1S4+dE!I!*-9}y>m_nC#NUQr=ydT!7<hR{{eV16$t')),
    'backend/app/backtest/replay/test_emc_replay.py': ('90c22c07063f627d', False,
    ('c-o~|+iu%P5`EWK^e_)0Gc--bak9}y0i0OI1c)!NG}#1Nf}q5f%rQkWBqhru2*}fZz+%2(eqrDDQ}QKys=9fR?a5|#jl?GVQe9nLb?Q{}(GUB}BHy1x$-YchBD*cG(&V7?NKAt1wM@eOAj|gYxs*k@pUW%`ZujZgmy4;d-kt1LeEss9`1;!y'
     '{1b!IH-k(6#DD5Oec^W9Zq;s%j`yA&{KXQZw|j%rlRfvj>wf+6JN{rjtT?)oVw4A=6qhVkq%#qSqD*rcib@4)EHN;VH)61u$lMlb!YvET+*@Y&n_o*FclPdN^hpFsD26gA<XV`sXk9LI=@-cwN?Vwhr_1>j&(CELLyLTwBr@*_xsv&<C|Mu9'
     '!t^T0YXzbtgv6*+LqZ#mg*e<>M9H$0BEalmE(@E-#t;@4H25YcM3Kg!2ug=HoYAPqBE3mOp5Ey3ybyG`iEtXr5>`-p&{n7);*uzti(k@7Pw-)=gYY57XT`8Pk`Ix4!3|9L)A{MZ7D)=bl{aaA?Xbl~b>5<w=22D_``Eo-EF;LIL;Z6;(1{jV'
     'N(L&br{Zc^MsfXiTX&Rlk<Fr5c4m3H5MfZtGFrf<s<(QFG4MN-aT%z`U(-ZS$%67KjwaQN3%qtZqtgq~=V!B8z*$^}^lWCi#NqdiMq{6MU|3csEgblMl&8tqAVV1*#IzfK9u6)qF3(Tiy;prjnVYoOzA&!Rg*2?r?klYt<)+oamK{>niQs>E'
     'X}UJgWfgs&6!d+|$t7H3B~1%sbD5OI_`ri&m9b!br?NiAW@-IKJ4ppx>dmG2*3ToH{O6!22G885%6>aCVUx;`l0wSI0R$v=aBS-q6&2KW`SaQLNmW*^1g8iHycQ(l{DUp@8B7t}EcNYo>Wav%M7DyNM4WttakHx^S=agxkH0N-nkKVo?o@)v'
     'H)<yw9KRdAJ3sRWf7-4xnMaAdZ`EqA{P%mMcHRv~@VLtR%{n4XAVXgC4{f0!r|2KJaGH~&ckhR`IK!N=XN$4xbvm6;&VVU$dTo|dpg=&Og}no`LRkh;+&2uX*P*q~FhTs-7hQfU^IO$SKj}4OPSP|sX{u?72ttE64koeWCQAV1Bn!59mRwI|'
     '221jv2q22h%eKI3eF#1YFxM6{V^iK{(v+6t`=qGvZ+l`Rx8mRb5*syoYp{qckCM`y8A5CxUmOjGk4YgY$x1vXJ3QW^ubghhh9qqb@uM&eqdkmfk2e&OO0+fZy>wk~>k%x_A{d*b@ZRf2ZMLw3g9b9fo)+1cpm&B{#KB?`0<DW)4Pp-Y1w9mH'
     '030d-@i<b;p?(-~_rzZubUQkO><Gg&u?G)#%9q_kQ!R%!%d*7&zIg6F=sqOuluY~4Q8}>!sYwaM8Xh~GAN|46<@-<m@zE!^4H_>8Z_h7}DS=;}pK{CD`N%&#KO6n@{u88~jtv>)@vQ;xf@BQWBeBn4Db1FqiS{=~$JHbowj}Z7lA)NTxd@Rx'
     'X>uWp0)9~_X9~p+tnBco^UIOfd2{Lb;lwBSw1E!}AgHJsAj(wc=_$O2R^h||YT8W)9c$gLqd>6<^U0IxY_472FpMM0`sAIZ&d3;t3``l@)>9m@_gaii&ciC#bCR|^OlL7UbOJV#n!bwn3bRbDbYCmOIRK|WzxAWAZwyY~`X9Q6EtW{!Ff0;#'
     '-{7M`8+nOO9@HlbA~<zZnW~1puE(Ja81o5Y^C*=4jUmH`0?z0O;{;N8yIbYa`Pf*%*Ex@EjFu)exYosJl%e)Y9i!F<ty&`|DpDNkA}CF(8d0WIKNM^a*eV^O5Ub;WGnp3=<*{XA<~riSf;2PN@UsK}<d+4R46kH+=u_M-CTWZ_?NKB2_SmP^'
     '<Wq2yI1NH2FA6O+NkW2NSOVx1I!AV?$uf#VO$TVaO{=5Rsa6K<aCVlp;7Yt)Nz3Jp{0e4cK);zPkkt;R7Y(CnX(n=w_<-J73iK-4x~F5K$kNjA#zvJa(T%uRJ97jT?bH(ezLE@NZ=9OxB`peO7w#@vueS=~rTo6-uqi+=IY?g^EZbn_i4K50'
     '-aJQz2hmfL*MvT2$WEk?f@MQ<{+hp2fVHT5zKmfttHVK5Fs0(a1ZB#ncpV%&DFD{z=AsT`>g5wQ>u{*N%<3>Kk?$~`TMg1QkhT3r(pA+$NF1eIPOt{z3g8gvOe<JeuPz!;9)L9zA_G&;qxluP26ZySC1wwuw&H*JdBk$6VxmGQHXbWTuZx~w'
     '>Y-N5Q6gzrg<iHmg4T9lbjTplTKOjF2qT{zoeqW$`2GSQtUM=xx<pZ&BfYGt0<$(JodKC?9Id@3Ew1Sh(Zl5j7}%{zOCbb%wm9(WVI<|6V<$-F(tL4fH6nO*XBwx4gv%a^C*r!tzmd2PJ!@wi%sMs|ld039g>eV2OEWBjH#2Z%L4i;YoFYzd'
     'l=mp{R_6xHe$Fh3?SfG$sihoJ=|mt^<=Pq&lo}H`Be%fxbrVvY<S2r~D-n9+l*(`bd`jmU8Bl@*KIvs3YIYh)Nkhp`XGA9!!P*=Llfqmf`}2-VrvYYwQ(<}I$WyK!*&-t?WU^dHLUq%ml`FggmaV8et4^CV<w$AR1aln{K@RQ-OdG${cAo@='
     '<cy(G0VqlLnd_pS={`SnT>}2$;A}YfNIhtvo<r34uC*Pvb@tk<$^-_b*8mzq7d*Fe4uem7B99>@h@ie|qt_(Jfm~$m@iXe;LET#D4IC0?#lTQO90ZTm@$F`=u>I=oIweHKGBIZi!1Pq`Q}@tS%iy$L3CDfPZ)0--2<5DW2jJlpV5&}Gp^=yQ'
     '7^$t)xs!3!GfyNwgNAifR(<rSy1Z8Cus2tv)V!0l;MyvMfFGnext)G*8N6xK1|#R>E!%p-Hf^&Wh4Ui-w+O<iurOMeItKH2nx&%2+N%2t5Lp>auLL1`@qL#n3Y1|vb%SH`l?V^5Ku$*@F*Uv#A=@<<C2MM@H$$7spyqqmG~xvhdg|^%>{Y;G'
     '7KXCHX2&5lYWNLmY}qN46Oe!Nq1furxc3y1l%gE!EBdi%r_(Hs;B;_p<}?rG>MWOwXt^LiR<}ubx^v9l7N=v0`)KApd`8CCFTYo(kaB_cShHH@w@7@MU0V_fe=h5DDsNJ8Lz$8@T~NYOE4n6=e^vKgKs6Cez$-Y{D3j7PRFoLDK8T8?BSD!f'
     '<x|7=is7Kjk9lF;KDwyd%d84(&3PwzBxk#XWM=TaAQy~8$S;mANB-YX(+pv-Sk67JC5_rpD{U*7ph_{c#)b#C2Kjmrp%<w{ud6NTwK0fm8Qc2cgXETiD_EhVr1F@@CM?Uh>0h-VHzoRrRY-Zn?aWmjXgeFFAZ!L!0$V%ql%G-Q@$KA(O=vIy'
     'g(=_#MD{+Oe;8Z>!T&oYiIKm+Hj=2g0=cW>X$lL(vWiI#(*PW(nu~&et_sqfI<~?$ixRl0M73I}#63g;>{`g|2b^=1`cZ=Xg=Cjt7#J&W;qAasrTt#FUUnX2WQ;kcn-65+@n;XxAIQY$P&WQd)-$g$ikH7`r3bQfg}YdXveRqf;y=A~Ifu5;'
     '9qn2Q`-&d(O1KZ<XqR!6?tUc)VbHohp2%siEaWadoaSj!=(}=ZG62(K4Zl{ej!r#Tg+B!IWw$y#4R$<JyzayFq$-6eH`y%Sx=ZvM^wyW%ba|gJ)N617vq?ZK8m_OHBEd}Gb=*U%a}|~MotEZ&!)4!{9S=VGK#nFC0&?RO1bv^E*iHFls11-t'
     'M#DC#9NA15n<vCDNV&<K3QBR1Z9NA&shk3;pf(^>pbAMHJ2~QXTzfb?;<?K{xU$5nK8QrOwz(erx$1r`_Ncq|N=2jZ@Q0RI8~-27(ofmDGWH?{dGfN}-E*XOq*Da5{%S#+3G?74X;On4&b+#SW8S7{kLn_bJxjyG9bC{p3S%`cs=bfecAbw}'
     'Y%;9Xp<1%PQ|l{a!x<r*#s*!%(7k}wDP0WY8n{K%(cRSTRmHn|x6sZfn(<nSMqH4=7|++7g!DxVt(7y(Y@R$RUGgQmQ0cN$?f4&Er(6su{Wi1FG@{waOGPwKP*Qf?-m@3<4vTX&3g5Xkww+XMynS)uV`C;(#kL?+@2e-qqz_SouGMK5GH7kz'
     'to%O(HxMADcpmT8ea0Dfx3(IC*99Ybyrw{+Yg3yxTos(hnEZgK5a-TI*<{Z<rKzP`77Np0qZzwp-e*_s-9b~D-O>d^z_(AEEyE1gMCQW~a32~J3j*!!)g`gam<5>>mNtcMi<R@bSnIP}Exyw;roB^XOSS5XQiV$y5EAQgq%5-mG;&SLn~fzf'
     'zcA^rGlQ+drevXPQDxR2sYkD&&2;kqXyhLcPL6(lKN|i4DsajPvR?bsWiSuOk14Jx448!zwZ6HMI-nI}E@T{|L(xFKfvQkqk>>o(l5R<uEhcd3du%X{iqfP_J4}M<fVn~<?6g~GUq6G0sk<kyMvCS-%p$a6*u77KRB|ASM+t!m9FMx;(`@^}'
     '{nNMkT&(Z8>{4b?zz5eP5M_)|(W=NDq7^Om2Pd?{j6N}bAHYd4;<!7F!5WP(U%qtQ?H@w|mO?Uc)fK7L(f6wD%fxTr1#a(q#{t>mTC&T-f>|`B?`FzT6!|Eseb=M}9y6hD?4`Pn(%w+l8+1KZjjg?5)3CEPAtQsSRlv28CuvJuaNoNJ-YuA#'
     'J&nm8cd%a9;09Fk+sjt(ytLP<43rY$>p%WkF&n+)ZcV~t&p$Xty3D7Nu(!Ehe?SfP^9}IY#J2vJ{ok#=JJn~fzb701c(=#-lRr`+t7ZW)LR6dW#u>^I84^(P_jxB@Ao)xBI%Er^pOij@(oI3pALUD_zG4%nFqu)Y6vdugtMeZl)3Zz')),
    'backend/app/backtest/replay/test_readings_ember.py': ('1aa632bfb175dcfa', False,
    ('c-pNz?Q+}5k^lJ=6Ktgfcwv~NEbW>Ob0ynU;zX8R61|r#E{g$)Aqf*76ab1+bgIfj<QeY4@+8+EGr)iZW$)%(E(sqqJw5&1Jq>;LyBC{0doc}@7c#jO>-%DvCdaMs#MGayWD>ma*XtK}UC6w6k;!%B-@m}?NhbXuOcwb>##5Pj>wEF<fBsAS'
     '`(OWr|6=gr&ERTsKIyi*KeRjTj(%<r-#veM{G%g=Z=Vl7oIh`$wqO1Gpa0uF?Vhy0gH;Dfk=+XhE%RLXNg(81Scr87x0_6gbPmAZPJZeLYk&(|t{4Pi5vGYacLn?`mQuX)^W`-4v!ExoOTQ2@Spd8eWkfdj?{fr(!{_0x6kB`{CbT3x_Y*)T'
     'T}uF%`GIuBQbvLB7k-%J01%g+%+gFA0hDbb@^F#(5hI-Yk<2wJF-(5GS;OyaB@0>+smA~!SQwCTX&PcD=2;rkJh+P#-T(@4xqN><{P~Di0NB?u$>kl~%e!?5Gz<KDPh9Z^#cb&(3&0^sizVE9Vz|uG?Q<XYDE|EM!@z|%B9X;5%~o_h&C(Sx'
     '5tb2J27ZGCw8D6uW`&rg)%BMguvgb<uCMaKFT%VCXVsJY^0HVe$mN4DmgV*RTIMZ%muzC-r4Kt@w^{(gTl>Y*0~X1wu-hOH>WM$i@wct-zocPO-UMNm__4GnlX)1)$;5Gm<$0F*({Y>@u?C3YF;_ep&xA&*VyR*opfnU;`S%@A{>JZ#!OM16'
     '2;0Yv*SW+3go4A@bAKhpU&BH^iA^P(hz9-shJPkDUx$v8i_ix@3Gx2{-7}C@3theerHlUq=vrt!7TR(Hbz?xgxcZNwd!;tamU6bziv=O*A#g9uCxMU31{Y}1ToK8|B%Qmg_B)HH$+!%&Kky6Ri;DFmFBDrZuEnqTSA*WVe*exDZ!bQ+{i`cJ'
     'fbl6rAFL@^Rgm|gr(O-c5BS3`TEovEjKe>FcE$PCdl>w|BmV#Pf0a3_%$M6_(?IUGsmQ_jgN4t<RL*h#dU7J~z^Wv&_4fQvuDCe69s+VfI4f)vB=7v<Y&dy0I6wP*F}wz?riXFd@N#5DKBzETack_fF3&y;0M>(bY4wCf>!B&Q#ydvSdTd=>'
     'duW<q99bpr8u%8;ORyziZD!KOm;K0(rvZ?D9;JR^6KTD|aSo7WorN<n+&*j)crF7my(i7j!*~<XgISc$R;}~1_aFg%F&ej8tw7ENNu6EHz?{SSVEM?f7qV|zPOpW)0d!K>b4!SaqjV+2kqGB7Ovosg;s^mAJ&K2720swQqb0r<G#vf<LtbPy'
     '!gEHw&PlsHhSxA1pO8m_ixL*B=)!h4`LaLEHejo8bsh|37#aLWd+<QW!OH;Vj@pS2nsRT4cdiIfOXfwtt#)8p)<>|dqyqs;hj!q~xq@1d>)fFK%_Ue8&@*@lYlj6|LWnN>8Crk<=7X>QJA(gvDPA5dKnwY|3!p8D$=R*Ue9&Q=w*lfO?r`b{'
     '59pa@jHgp=3Z{C%qFmZ{qn;~{$2^Zk*%ccN_Z{r<gBRY76oj$61CsadB0w#=*Nmr)>IdPG8mQlX&NqGp@75s6`W3C6$zqcwjKapd*@UvN3kR>GbQ92J;pIz^ImLk(2KZ5tt8J<IqZRFbh07%Y$4W5B19ubyd63F}6xp+pm9DHYjh*2j8trH~'
     'RT0z#7&ReA*%fmKK<j%Ehsma(K(E_Iq$y0BLL>vg0(mF%9;t_q5!(@QmE*r0m&XOc9M2@!5MXt54*?*=aE5nTfaS_b9$4G|OEW!j#WqV5<ov_BCq@uHw0RqA-UiV4)7jPV`q4$T)6x*$m2cl)z8m~)a9s%lz7JSha3iD6NpD=eE#=|{c<qWD'
     '7B*zxsf`<Gxlw_pZB7JZe*UNW_<Wshl7)-G>ly(+0MfZsc5y;a83Y<lr#{!uS1^O^mWW-k_A`*fJPc%yL}PGOdTZb;fpi5L%u#p;VqC{8Cge;YrR~#B=}o(PTtfiKh9i-37{zs*I??nPhRO0m@@U)E+TY|7Om&74FmLzM#o61z<jooSH1ZMO'
     '14Iyd+bS|J1@*zhtHI^F$@$gC4>0UyHNh1p5Crbyp>c_EeT7Q%D8mXSYcI^_VFIdS-;Cn1BLKqgiwIvF28I97qQR2#@Oni~1VSHW8!SL%2i^jh8KW=*F{Wu6*}!=_uJh_3=wyV$#v@o_EWYoH&QqI4b^BePFnM}Mq=DKekRqVtL2I~-?btDK'
     'a}jC-g7YxTF`~iXz_#OxJ0_PuUtJQDmF=Ya&zHmZ7bF~H%a|4x+CEED1LPdSjr}!oe+?_<5XH&B9uPpg28uX<96kgx8S!|cFocaHA2{>?wP6L`InWtqG?V!-c}?V8mKy@ML*N}^mg>~3pr)_*O;*D~OJ$)2&~B!AUlJF=aBTs@dji7_m>kJl'
     '8NqEV{@52kQk(+Zc`kl*#P7wi==TK}7c1+)kj_i-2ar$v(Rp=3Lt_|pf`eW@j#lH=0m-J7arlZDgiI&XOV1Ab!%^>f=PB)GAh51LtYDoL@|CuSw&JA1_V|ROE))$jl7xH`MngaZ;XO#tG~Fzg1ts+u@cURAkeOJfn~a64Nd}F5RtOoQNSoyS'
     'z;@I|0Z-em7`JO`oZo5yG{}{*1v`?7`ho+-qYi0EBomwb+@WD@8m1)}#NxmV+&o~<1n_SCXoEqE0}~#Q29LO5nzp~OuWTkqePa{B>$-}}J6n@}27ye2eIeWR;p5fi`^!H~&W5JhiqkBCbd*@2Z4AB#HJtfTJmE}AsUawzQ%O<l*IPDowI?kb'
     'kYA7e7Q==LMw>rm)SjSlg%epbf>V!(b;PGaQ>xodo(fRU5|OT{)~M78wkj!T#hMMMRh~jRr~?v8PBJMei0z3Wm7JeU{S3>G!U{IhIvA(sGKw%x)fpfKzpkzgQkf5!fw#U&QT8HP_?2dXivC7mWFH=lu+`<z6m<0xv;NNm3W=^Q%Jk_PpF_fL'
     's_eJKt5h54i@{GGRcPO-5oFMJbDXx*I^bF^-|SclDwg^|KyzaRWn@n%Z>`<fupYKk9CC*S9X7_&&RNyq@_O*M361F;jzc>x$-0JHTDVfqlm<N&utM-ob5C(h7k|8JAFzkC+hrOd`}UNwHV7iOl}DB8zBq@};K`vVwYC{U0ZM>IyY02<nw)tf'
     'fOVQ5EObP2(XW8^txp504iN3QB=B|sq?-9z7RsPcSUOLK(kuiDBd{cIp70x4x+U+w>WNz&cifV0CYu;^1A^(gu=HYtI(8lpf+TVwT#ioY7FmIh$X-4@lag#T4U=p%p=%FR984};_@#)GA1951$BCaf?$ZOKa^OJ(B&Dzi7zGIR@rO$$eG>O$'
     'rZ1WlyaSWrgSngl70b$%b!Q!3ZM(eJsc9s^66H1N(&mDstYl`~kg)DpeNr=2RnF(i8q;3p^mH^ag?+7_U{xZ4n+s4c^t@?-RPi&HtaBe-WqD46<raw+m5B$+;Cxfkh2$Y?LA8O&^#xjttHIej@Ys0yw~s#!uCQL_CtxL21O+~kRD=yR&L;$('
     '$i+N}P{4)xn@DRnmoJ=Oot~jnL4x3KBndv}(&di5rP|hSjpa-kfnW|Kqss7rWUk4YCvs49Z~I%f)nwqJ^Q4f$O5Z9zI}rnWRuwm7GRMW^1xOCb$O=zr7&2@)Tvyc;2m|)5RIP-@asJw0gV@o@<0K5M$DJzv562x7s|O3s5@azWTF%ZKf}bJq'
     'Az3jS>x&k|H(7z>qA)M)p?7vMxT3<i1yQ36^b17aqbK-k2C4^9Q0?Ust|kyhMi{bMxs-{14g06F0S_NKZjHK@s$IcYJR$S~Dc5*mOyU6ulq@KWEZ@-suSlo&1;%9Pcx9er+=ClWXve^w3Dsd1nFrP)oQE<4Op;>!sCcynmn!YR6`Q08Ba8}X'
     '%l;)9fM?HU^Tkf3nG3FXt}I0nV(J9XFyZmU^FQ+0GDcwP&@TuBKFY10l_lk&w++`)RgvqW0^%|BrkgMd5HUuBhN;5>jI#=SWwl@R+AqOu9ILQty9^^)4*P=|Mq6|0Rmd+$meH5$dgu+kzkGZ{QPCGnnZW2sm9~Dt+z9-Q0=!eQ)HA(I#_6rJ'
     'ztnZ?%cwiHt4GK`q+EIO(W=Gvvt@55)tN2X&=QUICh5JF7EP%@vktmDlm;Ov!0qLgLT<smiT@E6p9qh(BWnqs5Dkbm2D>RnV3To*g*TSKGZD05AtkgHC4-jZRE8P=kTSz;r$K2|eH}6kyLKvLp~RS#Y$Zh8N}#(A%EJxikBy3TL)Jn=_*lp?'
     '+ATnQ=2lbj9Bb;orGTz0u$ZXm+I?cy?&<W5w!|lA!rq3(5^#r~>85ai1%?dFtp~D^_AN*ySV)jXr)Dk_Z7v_hqeX{YiVC{o0!Y}mj`*W!(>yh)OxzXGM!lC~r#W3Zm<TqKw9{siCPuqR?@-F78LM+P3N?PQmUwiPiYag$LjGUAAuF_TAa|tz'
     '0e=O_Ue~BiWj`)=aT+7mn?fuBJt_&Q12(Ft?-LrAE6KdK7JD-aesod3EVy&>1d4;8km|bFi7_AFmt_KcWMlS9b!x@CF7VFOpPlBJO+tHN8?3Ztkrq@UL|=t<znB~c`bF$Uk@|)r34MbJn7-zU3EW{eZ3StX(KY7~czle<vF$OVg=!u_VrJN~'
     '!Z67=7V$PL8)aAG_u{l|T1X0l5ja4uTS_*3RnpC45QsTH*HuaT6y1g^PJVEngahX97K7g$7e3{hX(3*`0KBMb+NQE;IehEqbmWd*4)(2|QIrgP{l4}L_V189F!cROQ_)7m!&rI{_sl`m!H3Dra3fpHy@1Cy^)8r1Er$SqN66H18F4lM6whHT'
     'M?Axnx4knL#jh4AWABm|Y~popZ=G*#Y_LH&7gXv=Nfy_j=5z>+W!RecV`7j7_!NJC6B+B=Bg9#L%YD~<?3P^>i*?g%eq&G#l+3Atz;FuFf1_5{0Ecv?21d<;#BfoEDI*e1kff6z8Xzf68;_LWp;T|{ydw1*o3Ve*b$j_b3Srkh%K@c;lt68Y'
     'LxxR~bL&KTMyrA*u7^>#i`6;q9k($vv#Ie#-y0O9h?H_XGp57^%OOb`=J)P?ytf;MqN%9Jg9w&%gh8sBpn%D;KD_6NI^>BSMp((d869Edf23T&g!1r-3XpMy@gw^xYE}GtcOkiJ@qpAnN{(Q1*+2#Grn1;Vz)wL03cUiXJbX{LN4lir@Qd4A'
     '+`22$03n8^L<Q)kB7Bajxzc(AUYts>pkLSuhs$%Q6iXGHTQ0e$8x*j_*nMK`-YLD<&4|;d@c}y3vY3&*;w<)Nw1Vs!L;}T&nq#U5&Ve=APvYGTsuhAjwa1xbc4>`V?V`g}t(<1Mp~}Cpp8$>UC?^U?M}u%am*8j%;m^V7LC&Hm>#8zJRX|4X'
     'p5|Pk7IPo6i9mUJ)3B7)7t>yVVwhuK=VP}vVASi3m7uEdYDHS-D)*rjZ(<6zrc^z7p+uGjX;#&Z20DkD;UJTjja2SBDUiAB!gfy=wn(sjgLd$6eYIap!DcBy0Q7F~lXrdg^W?wJeja6`BhKDu;Fv)P$J|b3QC&2nGbsHM3qDWPlP!UnHon2w'
     '3=A4f$I1yuMp$bd@AQ5wHx!G6O=$_0dv@zg$lo&2@qnYCeW<%O?F|wiu%qKvLnDJ~Yee@*kpip}OOQF>zQz&D84}yN>EM!ZgWt7*Gh!NMoK4m6dKGDxcCIMNL6-*0E1$EcQpaQ{mF1w=jV(vnVTgGss>j3XQA{`Y)xizq__TB62_LQ!I@Ir('
     '=ixNk50zJV{M;==*N$QrHIxIJY~>!c(coL;n&DQ*&HFgf`|uSS_5<2}$_gqA?UdMKl3#15C!<d0vq;xvc7mOTNE4rSQ$mDTAJRH)H&rLA=DjLl?#qyMeIcyI6xkHpr$Jz{gXe1p;Aqkj)d*F{7Pfm&4XIU_laWGs#Mc#T<{ZseUFu#egV0ax'
     'GR8b0SEnkw)&{olSKtO85MIyg%pXOZLo9;ij?yiX_#yW12<lOcuDa*7X^?|(5Q#sC?g?Mk^PQQWQ^JkERetkr6(&5}Q^Uc~a(dzyD#kJDOUBbqyY~`v+-_T`lR7|1slu%bbgmJfb3u)N)=D^3JxtQc%_b$R^gR|7u|=uvRuvxc3jXmlDn{aa'
     '6vbM3vV35aBvr#{qK+WAy6=Ywp!~GJ8{C3X!ZKpRqmhxsEz^bBbVB+<TTW*yj&Sj+Znb!63{LI3Wky^)JYcaq$`t`L6RROz*&zAg!TPW^9-+uMO^i<3V#%suoBL#_C+c|n37Gm&2MMB$YExoWHYzt@kkt^#xOS%2rY%-G*WX$k(3c;m7GTsz'
     '5)AVA42smZ3U}~Bn_9pF50Lb1Ir3G`(cqjr=`dD$t>aG^qGKk?!pI1$l5|TAPbeAW0F^JJRv3DML6@#2SR8{S(o8dU?AJGnC%SDK03j5v&Z?xd6RJ`J-V>X@;=#9DRiXwLLsy1CN^mTTE*-(G?>${kr=DPak7=VZUTN#1>+z9py%vuz9a_oE'
     '09E$4A1EnsbW-h>cjl2aV_rX)=AGG$yOH<kT5c(hG=M08%r8wzNvJvav89c>F-c+|L5aUxdlaQP#lo_7=AgPH9;)WvDVo^6;sq^qK!|^&F9RAfCU96}JA2@slMNQ}T=5A@VI(a>tc3~cB>^jdN}Q`NevC>S5IqHrc#To}P?zfP8iGYUDhnY@'
     '2~rYhaA|o_C2xQf?qEM4>z4u9j`&(eHCR`HN$eR;CH7?qK&{VIQMYl7Q?<w27H?FCu6&2_E8OtT^(($puRc_J?+INXv~cH^u4I|(@mma>8{Y12Ptm0j27lqv0EDS%h+LAU$*#m1VrWPqpRkLn$4pfUi%P5znCWScd+m<tY4>Cey|cw>9f}H0'
     'XbX;c&EBG%LsOkJCURT#0AfT3I2eL~1y>~)Q#7fN1Zw+7Q&l$4%hHlWM22D%T`;D}(1GF`gJe^9AAB3ls-r$`nV4@t%<xOF-L3~Uv}&$s9Ek?KBsQUOfUbBfVwLWqo*+xz^rb$|*;QdIdi-LQKIIpyimCxljvQvU))v2K{iQox<K8Mi4YTnF'
     'OCw%2<VVT?yY${Pf`0ZZh>Ks9VA#fYfxhPsd{Dc*vUz^iOs#I4-8S~Nm7iv*awnU=9@;1bru=J~%w%;mN`4Ts8+Z(WSlMu}!{!=n2i)}FZKSGBAj)wH#;sc|M`+j91V|}b-D8V9Y-d;fD-%>#b6VLPLWXJQy-T}s%;G+tc7HR~4bMY|5PTxi'
     '!)_RLC<51yM%d{GzZN>t4uMzaEs##*3e|@W9e8kTER)GOj12ZYsCuD447~g}`Sbhh;m50=d&<4^8WaPxg?M&?R~W%jX5D#NaSc^PeZEECM~8R>83Sq2HBz@AD2IeJ{FPN9na=0C2rj%h4P<$Y3$Ehh`8oTuVw*z31jYbFZ<$h?$+i?}<eKBE'
     '8=!G{t@c~q!<q+VzeBRWO@-p7GLBNoHb~%W{x*qCFf2l((52S79>r!lPhW%B0<f?sz=UI%m}Yz^06SuOfdb*0T@3>_!ScCH_uMi)d&;sms|Ct@ua2yNtDy}@+0yT7H%{svW8H*QuzC2?qCs<rVS8IbH$*iUu&&L+wCCB~8&(g1f%rlHoM&#E'
     '9hTiBHOdD=t`qG9f@YTbQlBGD{h*RF?k+&7?P2%0Uld@YRpf2W=Gc||@OZ$<cU8fce6Kn(S1z8~Bh^PnRTkq`4u_7M@yl30mMDi*i`6A^?bY}MzwWYBiI>6!tUDTxi3s4-B7z!LOj#WCL~f*k0hJgOT+~jcFd0G^7;ptT8TwBD;RrT1`gmPE'
     'W%h&%RfSOT)^l;v`dY(kejiWMsBdxaZ};@wap%XAcDqe&szthzNxwstxPEC%xwDl9Q1m=m-}R4G-)z+HcIc{Dt4s~BniP2-(E@Asy|7PCPOx_*T;Sm&_Wv@FoiV4iF|DtiHr^EX{can8p*8GVpUyrFu6FxuaU1?EuvKA(-^yylvvfNNgMP>G'
     'Ygh=I*z3EU-E+p)ugNvTtFqIZ{xJf5_H1QX>WgddV)*GAZN9fz<2TJV9tko7z^mR>O1nPDu4m8aqi#9`#nwwkjtZr?nnGW10o=*1zo_|2>Vc-oZOUyu>QhD=3EbtPdq=gb9@iS9E6T1tb>%cIVZ^VEoxEjkU^f2N0O<s|=Im8^%oYYVNwfzN'
     'su~$64j>52G7AZH$5nUTm#5}k`<17xR*o}9|7Zv|(boKfaybRsX)Z!{xtOlAk9itJ*pH3(#~ATaW!WZi=Rm;)*@oxJy=>{r=w*g%!SW0QF!}7!d5za-#q!Fo3HqRGzoDjc!f8`J<AxOY-DcOJp7e1=b>Ag-*lD+$(?bz&a{Buu;Do1;dK<pX'
     'S2mEt*J>Pvv|#ww-0(iV7j5s9Y8KyvLbMwo=yEnAzW@HTZIXv`aDzjfRnQTfW{qxfNl4#wh`agI0Yes0LA{fcQV7b2+}>+}5L(XeThwmD*Qp|3%xRU%AZ8=bk1^O??-=YBJ=~~T;5OOCp~;XawV`%<>l*y>WCA`Di~Ey_Ei1c@p=?ZlMWg!3'
     'kM)&v$fdsAEi`UGpfX~Vsw%RC;m2|iogloP2sYBFA)24va8{BKk<A#m=9D?j!>_F@?qqIIG8RS7`e4$*5eK{}vf8OVN$K#zW=RMLk5V2KaqysVmo57AvHX4mF4;#`)>_ZTsBeEdCKzf2TB*GO{CO!j$Wt;*%qBlO0I4#yRoR)pSZwYCQZnj_'
     '5qS#!<0{HmV90>SU^SoL0bB1JIL7IoP?d!V#Wsj)bSM>N2(RQN;fVQFTgPRu=`2p}^!d?Kqzi@DREmF10>r{Ye{hOEQ43*<DkjE+Ut5ayt6t|6fq;^jJpkA^h$4pvO^Mj7cdFZFd&Qo8o61N9)NFllyE<0S1jWXUZ|9}`df?uDJgezCkIkSI'
     '1;h`=%2?9Wq!HbAZ6Z+aYX^$MPql+Ur0c;mMXOwOC+){sJLZ^(Y#;+7=sXRi98szt$|xliRG_8pxP&1|w97*5)DQE1Nw_)S?BYUvI=jBse_DnALJCJDbBj)P>5215ZwBvr;^D{@M|{MhURm{T96JchfYWZZTJU5tLAjnxDD0U`up@agv3g3w'
     'jn5)7j1RbBnU6-p1l*r7K>z)&<)#Rumf3?4MqU;J1*DBF<HHZ1Af;F&VAUov%hD`2R2%<v7ahrFGpF@`!uaUy')),
    'backend/app/config/fixture_emc_e.py': ('dd345738418856c1', False,
    ('c-m!D+iu%141Ld65b47@AWQ9}S-JpwSWy@2fVD-DmpuuJMJGaKOOxa^UQu8lu`k@0jPxaK(I9}sb13rgP|gu-WPXp8I+4zu<hCmG_N37JSbG#$<^rd#86Ay|;NRar^o8vEd3Gl*#VnaElQc;O{CIuw;dFlX9<p+S{#}58G3sg?Kn93AY#>By'
     '6>PAu9zn+d6+VEk4F)*Ql#bd~kWDxj6c(~J5o`hJ3@$JSYWESMg%rNYilgQG35lXw?SY6PavK@JqeFU7mNkm%)6)|u)c_rY724nw*6mSSnPxi5F0R&BH`gMA&+s?``i!HOik#SEUb8|`T7}~kjBmf(W_RNWjO$9FHw{%}`1<N{{exj+V;~^y'
     'eu|)f^Ra|N6;Uu$(u4#(J`on~wWB6Z`$j0)5PT_3z)7beI7*KNp$p2j?nQv56om|2XxWFs*ar${-0MO5vUVb12qZqdsPLAV_e`lPv5`KsaytPG=R3^rc|={2CzQZbD(x|6Uzj+*S$}1)&^}PUtdv2KdmFga+SkZ~q7lwx$z9l<Me+)i`&Rh@'
     ')LqM+-tK5k<6aIe&Kwp|;XVrMu;SK%&a}SI+4$)CC~Yf}Y;8oVwR3lXqSxCk`aXH~oV%5W3hdk7{-P}0>o^S5=^-mcyTQWSk~JltR`Z1Q9GGYsPt#S>;z%Agg07S;ik3JX2&+W+Sxb8R25PZN7fg{kqP>klIFiv_lVL+l8glv-dD<)3HM9?x'
     'v+87;Buk!!-Uwo35h**m=LKyH{U6vmipq*s<ulda&x6P5S>L=T-V8No<xivkrD$b%')),
    'backend/app/config/test_emc_edition_f.py': ('b05d95b08fef5ea6', False,
    ('c-pmF>vG%175>ks*djj!DilIdlAXxIAGA#+YG}zL(oR!VgMomhgop$XEGUZAa3&9tnZ7|^q;HZZ>ACFU#*1mERXa5S?CspYbI#VXtVSkP=E|w>${@_bIC95MvJij#_PhAw_ut^ZqW|u7|H?gcJMGTP_F?<bythYh4~~z%ZHm#GgZ{g-gZ9aB'
     '`;XuL-99-vZVC9`7yR&TqtTz<%5+bOq0F){x>I5n1u_+3rbHy?BArd75_X^W7iY~=k=;uX$gww@WU3|R_g*G$r5{gWTs#(@7>5%nl=mnDct4I)i8H1x;Y9)bg3<H)SU$oYI7T&WTrb}}@$MuJ74amX2cfcXG7)hiqZVyFi8FN&N0WsftEbNr'
     'q5M?hs2|S<gO)g(NSTS@EJ@-t(^ErVM!sx{c^U$1%~|7d1HU4<n$M0HoPX?#dk>fp!?bCbA#KQ%cpkkHw7s4^PUC5b&=S`|B~s}H0#<q7d*8nT)&eaBtzK&Q6vL^U##KDaV7*!7;~Dt7?@cB!AP7_GXRzr!%<f_5>^_a>2j1LUh#xNB^_@mT'
     'z+bY+?&IhP84)I#`X-%4u9_jKs5ZBr{~)8_8!t(|@#AP5-hH!HzZw>3UN}Xz!O<6yAI9eK7Zpe5cdX1Wbw2~T@~1`qA(PVtdDI{tWs3xv!k>ol??hgBpf!o-%SL1L?!D;dGo0x|fWPe|mE-WKYgG>ETFpkR92q@^X&hZ!$O7vIrk7uS81}E;'
     'UtOM^5BM8wP@3c@nQ0}qt>K&A;JrKQ4@d61%eQ^2C9Ff(f{#7+ROTh2IrtBw(fj_BFB7tdEq`Bu>ip`RivDrC)5!UmBn~WwyU!9gMS&~SkD=IksnSX;MMq_+m&v<@JBdBCU083h%SuFEX&qp6HcKTdgrT?p_Iz}HdExeVJQLZNl6p-y218H7'
     'K)Ud467u0LKkl>=bH^-H@aoN#_$=yVbQea_0jdm55`CWQqs78{^zTk9Y1+&(`q2gb$Y`a(aMv>#E>)M%>kjzk5Z=wyCWRWFzXheX`tRPj9}lg@``+jWcpf<Joy^=^BN8vWw_#|r;VC82I<wTqu}#n#FU=JC6B|sU*%J5~blwXm;MOl-vFn?b'
     'xNhGx8V#@%;onRD!Or{^Ff0mMVyf<15C<|C-?gmfDS4m^7%#r=ibM8CX&7a;Z3$R=2)waGIHuV`PJoT@{;YQns%kaG*J5lvXZ}(=!@5fgo^7i(d<^5SpOFCGwRwH|UAuj=ys?^1+73oXaYi%vH26pKfXzYt2;lThP0b9rVNW0oO@I>b$;GJB'
     'ZMQ(CkFq;TXAoHS_otv4ny|sp8JxfAUkv;1aMT-p7$URFa&kWQ2Ip_h*#5=nd^G64gMV@4v!x{xN@bmjYir*E-dbj3cx8UVTRegb!vhEs@C6^??JRWZxcG*T&F5Qcf|6Ng`{O%(TyWt%9o!-g*r9qr73Ii^c9<lv&^Uvj=AgsJS*QU{0%0f0'
     '&;f_3%@0a*L_UQOFX9J!Y!*`}oVuBOq9dRjLKQ}!U=Y^uO$*ho$x_4+;smp4qWDV)a3jjP9WBEY9Ag^svKTyhRU<WU{z!<esnmmMN%VcnuFo?Q@oR0?fTk3t!hVL0rO`OMx_k$MtA#1s2OkEft-rpHRo1l*J1?C!{O8ch_r>sD6^pIdto=A3'
     'prhszSOef<1qJ~q!|AznvUE|XwI-s|2AzF#<={X=0Xz=j@eMs)$zNv><n5fyFz5n_WW?~fi)RC@1k^JBC55(HlmoqyD_cv4DRG$+>9AD-;a?Fg%Fv=|)6rW)r4}xVuTc+S#G&}B7tOqMArQ&}K#McRjg89zI=VazHGb;-%qEq1V8m`5fkm)-'
     'S{W#7P<;a@tqt*#$_uce2##62TQ)BGKhXyI#PHravv@89GWjI^8R3vA5RM-S+~ELi%ZL2aRpCFSi__cX7fQbXe1jJ6P62|ztLG)WQ|M2gV2dP77v*E_?<3h@>*TjAFPMfAA{6$pmPY+mWR7_IQy3N27>B9KfL=C{2D^Eyls5ondQ4XkYr2IU'
     ';={ms+du1l7>vL(UiC)(?|*jRTwa`=e?PniO}pW9OeQwQS?6rf8@YP?@cQ8f7kCtKF!9iWA7O-BIN(mE3RVYC@__GXDnfGi$393OgM$%Ht4SL?h`)5T0GchWs+I?C)xU?}Pp}yPM4p{c>_gwkz?@KZ98q%7!o$L_N0{X;6mE|j3`sO#lPnw&'
     '0Q8O_6`=eFdCHg{RaVIfBsRPWFCDV3D{vUVO`F)+D!7R5BK77V1oYz1`}?5tC3R{q*NEj17GjYh3t<lMtulvBUH6AL7IrE)6k$>l&tUn$BtvVgmGT&6OtzFLY4U)VxbZ6*2i7ElSSkv}6dLlQZl&`W4PfFX^w2p$gG=<&3p5yTykHbyd+~UT'
     'W_Q>*JwoNQw7KMS*IAd<)*p_MJI)DOTjC`E1NH9D<`|vjI(B!qvitbY?zo$<SVG8p%&ixYpQ7eVnW$U@E&3Ip;{NAf^hW31QqbmFPWX%&HYx3%c=RSS$qDBjm_b=ycQHDL=Vb$Jbc)tsTWE>McrqT>JRwlY-{OzUvonJWH%t9!vtykuIVQmo'
     'uBVv7*?g+&^%HK)sjqqMo7N_du95E%92oau+Q==@V~ND#B~e-%!_Rh3J<vrcsV+UPfMBwK6$UQ0RHU&|HfU9i>=f+kHVzg5$YVv8IT2G3+Jd}jwF0q_8Pm0f;$uTGib)?Hf0m9;B1At1+Qgq|san+G<R13rD1lJKpiYzv(la+i)0r`HeWog~'
     'SU?}teLRoyXeB=H@2kRFSCE!~oJj{vI2|}TER`_Vb1Hl=wmTU#a@+=oAan;*(4lrX{E7@ttQG-5<UT+-4waF*wx}$`QmMq+%`WKE%*!>AG>;2UVU%l3&XG{-rjaXT43XBsC>AliNh!zD@mJV6OR6EwyYs@R1T5Atj)st5%%R+w2U)^;C}cjF'
     '7}u%etQRMBphaP1t!Ku`N9dt9`{hH71amJU2WZ&6mB;_5!+j2OHj=WceJ|E%U!h=3cuD_SxewDAp^O7cPAi0*61)^Lgv+j2WPr^TKg}ZaWQeL5Z4qcK#jBb|=|Gfw3_MmDC>$Z$mQxSHe>_LlVaSc*h*(6Fud%zAm1u63GzLH=@dCm;MDd(L'
     'Bc;oLB1_@1dZ<#u@b|U${_S?q*7<YFS`Rf?jgN8(W%nQ>%(kk8AvE<Kz{n@zgCq=GN)}El5y({Eb3{=STaFo!E69@dMqlyyoiA~l-+ivztaG}vT$!^8RN!<I)C>Mr!$;AgSjn_zNr06--;0prz?fQu2Eh~&{FH4+`{pA48-8=O06qiTRlLRZ'
     'uE`6@Z(}5mX?aW@8~(&oN?gfb8KiM>10;pz0EeHrv4Euv*A2mPUDt;6X5118L7GKT0AD)pElkD_Jd2tKG#4v0G_Sc*M$i)*C8YVK*dT@Jx?$m@v&bImGP|jL*g&bBm*TJ#0<)<YVr}r^sGU?ONvAG>K3yU}9usz|H=n4}V5bfM3Y!;gmL;Rp'
     'cdU#BUK&`X+T+QWW1>|fE9WJjnw`^8ZLBdRWeZ`V)-G2ivTm;@Z38vev8!7o6f0)>>En}aY$0LG>N_x}3Yi$Z8f;spLjdx|I+-w%rTX%ob`J(nWpUi%zz0@{Rhjj%)WGa5x}xjU6!SOe4Pxcb)`b<xVU;15>@F@6ouh8E=0z7Ko(tOASF%5}'
     'Dr!^e*q9AWN8|zKxC|rEE&jN3p9S1%n1OIiZ<4#g)N%Xpey7G=?v<*Qw=d3LP+PjVyA#B&fgB~T#4c$G%r3PIZm5#RrdsK1gZsqKX!x*j1DAD?wKL>DKyPn)8+c;h!wTZVskneB(<t^{*_O~nc8>?vG2Nol0K!*<9@sConrqI%-B%;a5&-yd'
     '=(yuan7CQ&5^&)HJFS3y`r5>;I$vuks_rwag%GHy8nvrcU@{Oy@n0&g%a7PPnwaiDvA11zoUHFPQdVrK!-h?GWStaGS93b#d6mzrgGeyMO8Tau==NH54iz{2RmeKskZabtoIA_f%?mu6E=KDm_mobjxjZN~rxnJ9)aq3aa-m*TZ+H-HqT)cF'
     '<0IGw9H2JTEodCfVpz|6XW>+CDwO|ee1i2EmB|FO8rR2CnoXRh$|fFxcg9!+u?HfT7je36tQ5=7G}a3OiRSTaee9300gPtw>kMQcW($)RP^L+l=Mro{L$5EhupP7B@0NL6l1q2n?8lV$kR@MG-TP8!v1?a{rM8O?z@&-FdJ#4RYkE_03Y%za'
     '{BNbAjeM80bN?ffGN7wYhB>>Pdd0=PD7(0IntfWXkWxiqyN0if-^%NfLT;dI)dMoL<8nmqo$^w^=F43XUt!}$5_Wy6sT_8ZRLm_9ETNSgs`h<~>a}(HUx^xp`OQ1Z+pE~nfRRd#KK15qi)tFKb}{W!0MbXNZSoh@asqmp>uZRbhtA2(jroq<'
     '3jCr+FY|fqm2&@taDsko--6rUdWu~e2O@BirJPTDP8_pZ>cE3*w_#kv*m|b7;(70E54(Z9y5iy#-6z=V?=4APjd!T5dSmK4Zmm>P+q>XVj+^)QdBwuJy)@a9&d;%US+|tc-Rmr;P*|G5-V8^+Ts0^xRAKKFwsp8k14tQ<UvBVV5X~gD>9Ng$'
     '$q3%`0DV)Lsqj*O^#K=Vd7FT86K?4(K)Lewd|yiUkMk>vy7!lPw-Z@R$B3INW$iwh0o|TY`?|Mb6!5)AC3>&7qVC>n=k@u;+w+U>hwf)yN?Dm&x|~wFd%`Z%>Ro)_A6#CL%ecIH&5^Y7c6jl(`diTVg4WX2Kp?bJx~JCb>~v2}X9T?t=GQrs'
     ')&WSY9^&Y0%ZxG_w&v)pXTXhAs(A7!-P<&N(D0iQw!inUF5mvpvo?$~Yx3ZNBc;x9&AGGJ0y8reRPb6omc8hp(V{cNmL+IY7Uw#o_(m~ZQz><v$t@R7UMmp;!8E{9)*Y-7YnH4BcOEyRQaJ{Hi4blzhvO{e)(hyy2boj5TvnxuE4>D%SgE&i'
     'N0+PF?c!VM)<=27L8o0Efos6aVuW|=ua2<rZ80WGDHp44L?x*l(OWuCW=vRW9vspQ6aE;*^mR=i!Gcdq<6+QhXy6)mS&VvGH-z1u^#m})j5|17Kak#cig6&FncBSOL1$T_R%4#cVCbsf8^9q<kc2GQ_;(Hk`}>c}X5|J7XoI<dvf4E{InplK'
     'N5eSQ)#uWEw@lx5qoS>Y?L@j`X*m|};<p5O<%&zM28FySVT_GC`}NLA(N|g9@29pU-62O3Wbg_LPiY+85yYT|4cY}Y0q0;-JQMK<)@e)`+Bo;E?8951Wez@*AUBH;j7MLLXp`6hp>3Q%12C^EcRaS;t-|qmg@><+1ficf=&dnlwDA^Iixbx7'
     'a*L3U$**M9xJ$ma)20pbB$L9R??u!(&buk6RgnN|BEm{-EyOO(g*XXX>t}oPe=A_2BCK5C%_HQamT*9{m@JmB+dJtLQgDfPcUvO7i(<UEou+ZBbRcAZIJW)~J=3k+14wiuo36t)mvC$aq6hF+eu@8r#PNO=vhI1WCH9<O;xHdUH*)E>zQKz('
     '9o0fP5QH=Pu=cgxZ2T9=bo9y')),
    'backend/app/engine/emc/ember_core.py': ('18d67491458d06c8', False,
    ('c-pOf`*zz#ljr|@iXP_7d_WA+q%KKJTiKOuI`OeAc`P}X;o)IG5|j{<01c43IA6ZA53x_UPqOu^>TYy{l<dsJC$UMOuhn(0>f%>w98cy+HhmngR*#eHGR>05$#O#fkCS3F$%~}Dx@&yZ_)7i1|NDRFKh=Nxy#IdmYP8qc`?k~Vbj|bN;$`b#'
     '|GSVHycqq|Rn0y|Xhy0(P1k9jsaHL<zDiWFStMno;!>>^ahj>wCY#`Wse){?T-`lYS+2%KK2M4WAE)s;9>--8(GuwEWRXwiVOw3$P+0mpDc35_rabl{y-t*DLXGqFm6|4#begD}ls;1f8by`4idC6jX7NHTlbGg3&oW*n^dZeI6|D(<+l^+k'
     'dGB6SP_8%AJH?y+CQ|!d^)i_#0?Id`YN_$&u2ea#;wDMvi#wICxLZt1RqJ#~%gB=Jq)=tDSd?m(7UjC#XkbsY+_;DSD!wG}(B^Kgs2kR(2bmQ4%~YiXzxWR8o#jPay~56KVwyG0BA$7bm$KFz6UB>#%4Zm6*=s23x+xPye<m>&5EqHsWSeqB'
     '-|p1pDv4Ki`qgGlNAsT_UiU9#sJ+m_JI$uat-7MK%<?szY^Ls#b&vLlVV|mHS`>spQ#_$z+6`6xIm;#qJ)XvQDv2jobRyHFt<Lksls24Xf+|To<r68@C2c9H-pIt4c~YuQdtdR&d8{JNF6p6Je7cTQ_psOLV(xW8c#gR-!eMKfW}9_F=z6Ta'
     '#T2|beB0|p+=KvKmUuHOlJZLBg)?<3TaL%ni#A=ZlY*xIM+y7{mg)XCQ+Lk`LAPAP^yKWrOMzu|3K*0yps0f)rp3kBnJfyJAL*q40D8afW;aE~lg5M=<yA6m<(suy=0ygG;w=#&Z3$?2H_i!_S8+N8GRf-vBVNXHK$WoeMqQ<sS6_C<-A=F5'
     '!G61Yy@Nvm3gbG{0AcCkjtDs}E|WF2?WlkE4vTOQe|R-$iWx5H;WWPiOo%Ax5XSlD@@lQ&5fg;3lZCvT0yzNAD*`0mVcnp>_g&k&q*vaG8R+qhPE$SUD8Y~tV5(srP#!2rz&{Y~lCIIL)82D%4?`P>tK@c-7I%!K*iD3`be{COPa^!YcOd^f'
     ';ZdIS_7C(j7|u&{GZ5Ylu|Cexum~)VnA|#FseNihv^`A(dx^1NHLD_>5V^fGu$4W;KoFeHO-`JtESW1WlGz$(h~BaXVZMu)S_&U+5Gbi{cb|?s;@(6AjAlhVCHN&8muM5x7eLVOPG7&e`1L6*!n9E5NmeGeL`s@>PV$V}PS!FzbqRo*-0vS{'
     '!yI#n6VPMI2$5`xSzV-wA3e>9F#0tbKj+1??CG;sOLe3=Kn)xXq3r&*2lz%n-h0w!CPlB082451q8}3c=_?(J3f}ceEFEVWL$DKog_wR((C1+PTN>^l1Q*U%NftGLj}bxYCK9Ic)Z!bkcAf#viJdZAIE_!+>NHa4G#T$a(wl6n<{NH_v(sB>'
     'Qlpd(c0#*dB#aC^!IXx`S;jS-*34yrE{hoWCXah+vRSVIC1KI|Y{oOFOOi8=#3X)pL!AOh;gP2@5X7rzBpI@#pr>KGaZFNriL=r)xJ($ma8@LF`|r-_z&9B<5YgwFwjgIkJL;(>bs;8NuA6+4O^vWkwI=?=%)SXOuHQ1&H;EAdply=ojaiW|'
     ')o3)^5dTX?Bb6>!c>(o-8pN!GG^7nF9SQR&-2&eu=33Kav5uwD`fkP2Nt(PMl!(U*YW6an&`MqtH0AqA3eJ4Sq!}-8avwJdiN8o)Y*ve;(a<BX`h#s}E4>WT$=agMw9D*vblq*2D}vH31KCV``kV%T*FPP-eGLqG{jz^f|6KIn5nd7Q(Men_'
     'wX7J?Sw?EPg!(~fMFgy%RDC3k<JAGFa-`K<(etTQm=xhlQj}q%(SP~+;`P}np;q%%v+?@$W&f8xurX+!l3vt2Z-$L`$L}xX5z`zVGu8125;*c8Ug2L&gw0Sh-mgeQDTT=pJrYV03k9)(#|la|&ikk5{a;28%~BuL{`pGeAqzDKmMMukP}!=0'
     '{DxLUnwZAyB542%k5o5lJ!zaCW6!fi9<PID7H70ig7fIb@#)JG2EZP%;oX0}0uL58Dgd1&H@q|O2O&;kW-rs5c#%R5W9bl7tkPcPn<A`)7}G@K{qgA!{n5+gUwL^4O5HoNXhf_HQB&x-BL7-oIN(79>}8zYReXM&%z#wuoN%N;x;Cqw)dq;{'
     '0H1L}_$O+D=GUbbRG`liyCC|`AT(#hJP$2T3#jRc--L~m*QXkH%6W3rImFT7Q@3M3@iQPP{$=$DAD|2HzeTd7gZP=y@a$)RqN5)A^OaSdHP9KFmEa@3W5Ka5(z&eOQTA9krG)~cHQ4y3|MTeh0=ww6iL-ax9sG3|Zq0ow>=LqxCU3ANJ$l<e'
     'J|!}hFVBx(yfL5OoSyv*j0;%$(3l5@BxHhbX>d$%KwmoTZyImUPW!)_QJ_fbLHOhGtBd}7i~&uy8ly`(hCHEfhYfU~M*9!Lj%kP1&x(OXme}g%i#(r;KH50{@%VioT<9~S%77q967ox;a8hlG%_^zD&br0ERlpjrK3sgDp-;}vu;Rndj7)rS'
     'krERVHcyAWOrXPqpBkxWG#xtjSzO5S8?R1|FGer>uZ};QT%7laN082Or2b(2u$hSE*X$|H38P)JvpL6xCc%mYsGfO!MFQAtkCaRz7(F79hL|9a>2O572aWKgCCm7cs9htT{i4_;(bkr~NN*xx%L>vI;#6A8G|Wid;f166Pw2R6P2!dJKr>(G'
     'nT)>3iD-L_zW6*U(@)6=ZM+AiJa9J#MT_kyy%E|P2#~tSz|(ayLjUDvv8LXC{JHB${_qsp9#JFKLrpPymK&8Z*Cqv+9}oU<lP2p?igoURwDkirqOj2RH@x=ER9cV;rZ)?nd$gLM(SC>ftyx>w&q!zIha!#9*y}xsP3KOV?1E;Imh;hy6ewCV'
     'k0{-@cRAJKT=*P!C$-;YVi5~JgZKLp4P}Tf21uZ?ua)*RU}3VNbiJfyCM$b_dHn%V)M%5DzR73$&7uDc%}7G({Sp5j;TZ4`03<RWi3veZnruISy$g_=Y}v3_k8ej}QE<n`pCmzk>W|*^f7Mc?P9~9q(=IkUc<f-XkGqk^SRY$`RE-)Q{C!Le'
     '{i9(ydTy8jNgy@3f>?ekrnhKV>=m=z&+%dr&3bGJl6e&uYs)IxohG<z{0D~fG~S&Yzvyehz@G_P2OSn5N`02=GX#6Ee2c^phOCp9S|(}@L$BqaGMPo2Xk5JSpS~QudVlsdQZL@0ou7}6f9RW!@6Yg9n!G*!#e6(DJMX_gXBh(PHe&i9j8%IL'
     'k^-lCH2(PE^y2jiHbt%WKC1-y?uf>#<CBvS6z53s#}}Ab4=ga_k3XGVK%wT(=kHh>Wb*H{zayFY4XqJ|-4n>vJv`kz)WVs?VWi~CkFS6DQ4b=nG#=$U5y-7h`+z`o{LX-ZK5;Ak`G;d@_WY67c&<PGcy{vAJUu?gh<kcfG#sx4%Oc1fVny#y'
     'U!VR!3JVq_pY;spE9;ik*B{S5unIvVJ%Qdq|33-!_}z9FpSq3bAATME{QBZY7WtpYsoHrMToL_|`Hr|{3Ab*p(#e(U^@J6>*6g}*as2*=zP194Wnp#yMx!xJW@-ebHz3O<TeY((8{xzQZ`1PVlvIvTwZ3=W^n^b(oA6GswoE8}qb*c6#h=0k'
     '*Tj(J+EZM%Re(X_jQiZgMW#&%VYg+vAVZIvu8qsEjAz;*4Q;uI;jUs6ydA<s#X2q_npW+!oTbD>lOPs#Afv~Z?Q*jWunl=uBy8AFYhGHAsqZ01?ROXyIIB)rbtFxL-V;+zm-Hy3^9;EMZNmbuTwzUh@GaA+``{rUGMk8tDT$`*G!{p64W#06'
     't(<~b94)sX<$THx3<m0NH0f{c&w!=^L;0~-2Xgiv5Xkb8Esoath%D`ZhOM@(zW$o2Cj<b#Qmy~tAK52tSFL?Ob<rls6@nfm*-f6gBv4<FiI5b*n@F5S1PzGV&;nMRd}5;*y)uDC2idQEbTIQ0I2=ev7gMi7T-K&|0phdI5)0Tj0@%3ZnXv@6'
     'c?G=ryax6+q52O-{dimkZwR5VP62U|W^4N>4AnEXqh%bsF&gg8AfFE-HHh&q8<a5!U)~S7c{*c?AsV6ydsgP^!?uH2;=s&|JwfmW_#Ge=L!Z(t2*YYck5tzVua1uN_)M_a(PDv(P1D&7Pl=p9H}wzf%RMqP(fACFuX!{UkU=J>#;_saY_Ey{'
     'zrI@~0X5Jd-(bjr0HOw+YCU5)m)V9EO_Yqe<92x!uaZHxH>{}IwjadnA@zyv6Pl+TuU4cW1!IqvXjk-3^8;(V12J@n<2qkZlQdH4t>9@72M`G{_pHBbz<7j7AL6?(aQDAG40~Dwf(Jp|1n`$ugw$q4HC8&dtk*+;qy^F6c?z+Ru{6erMmg!4'
     'fRFXOfG&;%d2-_{O|=~$Z9{BMTOrzQgSkra=F(dXVd+qhpI6Zd&ym~KZ0^WdZ2u7Sk*Ch^5^SJ}t@nqRX|Xl|gF_RsfTN_{Rw`g`zS$>y(T+ERoerh?aQd?U-q}Y>d7apwO)LS%@Yzq)GF=O5YNv%v2!9O6vGU6RK5U$KB6i12;xvyXloc8-'
     'UQHNu#UM$UQQ44R7*z(p77Ce}j)#h5U}cOIZNX~wQ$P-1b7qmk9bS(Fe-Zu-YOaBnEDl@c58V8it?8R9If;DXvrNTy4J;%MdWjCNk*9K8%POBLA4=db#^&OPEAQB{;1ida!IYQ)fMw4^pOlFR1D^^*>g$M)fy2sg4J&6h!rrWU=b;ufJh&W#'
     '&+pUQaGN6|RAn)|P52gUbIKE;FQ^X6aN5XWjI=dwaVrywyygLgueiHrrHLLS1rbb)Rb|)lBAp&JNo}O#Xgbp~L$25`Gu~UnY;CJ)%JgXD*q|3NlNu6Y#OncnG#uLYVInw^uFsB?_CY@4$i@A-E*KKH(Npy*UI>YMR+Y;vc&f?5g$O3KtFs)~'
     '1x}eH^+TI1<kco~heE@srV9}sgrX&Khw%bF-XmU7uwj)ll=J<ZN{=4k)*uo?qYe%6=$e9$WXXh4GF<|&$Yk8?1&7&+;?C|P-hm^5zY$<L3D-f#o*P+L-5t^u3QZ8J@5u~fRVF4qCG)14EYei~-I;(zV|F!|-8JNMGGzzSW|<BN3HV!=zg4<r'
     '<)*Xzl*fW#WiA|mRcYzDNUlGtVmoR!Gft5j?5>vp_&8bL0Jt2;6}H&p$x{xNo42exURqZIwYIzne?9?5G++&)-unte9mM-Y$n=Q-e`pX&gob8si##u=$<~=LiBp?T9Hg+1*qq{(<kfNE3#oB@XzHKz{RWDhyrWlm9Bxm|N4m)CXUY<STD%zG'
     '9nOLe(7yZV?o%crsf44i#>8rzah+kpI!m-eX+sel?REtKLawgJ7J;xN8v@##e)<tlZ^F;;Lz0)fcp=#S?~!7mnGltb(MgSU0K;j=GHCESR5ej40@@N(g(*#5hDK)yI(Yg>KV__FxRDlD;xV(dT+TMrVuT6bpa0BK{chfe111d*97&W<4Uo_q'
     'WoAQmtXzedP^($OXEByh_$}J%w#<m6_w9fYHeQpd^eHKF;W{A^!_c1)cngE08#zV@@zXBBXl5-Bzt8v%3clTDU?j?o2ou`h8MZxlI0;U2&H@~+v2f^(H;EXFgPkNf76#t2C<Jf7I8vR^AAQW}Z+Br0DfWjuc&|MtV5oh$5)Z_x8uxM4b0RM%'
     ')wzY+MhgCLSV-p7i?w5Hw2y-%<kuuHL~daxwKX3Q;7$gIyH?Jl(<$1yqkEckci2!TgKwBbv@WT$3B)jpv~(j10llzhdE4;xAu*^v-+8B*bf!7=RgolC;We>*?Enykf=!UC_&VVXB34gzu!|$SJ>x}qB)WeKYIdY`YKSNn;{hbYjqqZLfWomt'
     '(5ie7kUvHXH_?R|9M~pBO}p}9ZDSw^!8VE(I-EwL*TN~A1_rCeM)-=&f2>lkrfd<W*(7=D>QL)4S<GyzR*?v`J5CN(LbsJqp7%)444UhJ&s1N#LTIFHvfsk;B7)sQH*e{Wy6IIsm6?b%Qrh?^FWT{BvRQ7BWfRo2G$u_54R%jzsWf%*7UTVg'
     '$E<F{fmQ~0X|KLkWZDXvr`b#^^ZN!Gmt|h8gQ;Es(bk+GdekJTGG34<8T9st4ObSs3!%@*z8S@fJi8oW01TAwi#LtAailJD=-IbM=8HYjp5!aiDI@hSe`D6=0TcoT$!WPkV3M|u;L-xxcr@vhTN?cwrT|w74tjv4edGh?-H<?`4y0M2hXzy~'
     ')`O2j{l*S=9Vx9=Gwke15l<yN(UVws8_3d!F*{;Ap&P!nmaonQu9P3-HG!wI#G_^X>oTw2{%$m?N<g7Qwda|Z=GTKD!$+tl>hWW^Mt%qSUJv-Oc>->=M~`o%Ep3}VR9nU&{_}{}<g&Ec-{UgX8mLZh*69V}7v(r1yL3PK{^&U?&G#|Ox7v?i'
     'L6}ZvQ_C`#S6QAj8%htDw}`g|{0ojDNf^DN!%m9uY0assT|dHsgt*Er`<_td(uy=go1ZjMR=TqoArT|&4bfqKGXlm??|B%xPcD6O!uy>u0d{|TKL7D9pT9fTUjg&^X1N=p5GSdm!4o(an<+97kEbyHHY*iNR`tx}AluBtSg(ZjTev}Wh@OT@'
     'ZsW;%aYqv0z;tC8EwH}~uC?>C*XjblgE>$>3hQuLq(p@zbEe6N{+`UscDYD_ZzBza>omCmO;7S{LJT_t(;m=VMBGERC<!Q<reR(JX7n!sazY?L0xCNzEr@<LBFv^nIWA2E1E366S!iu_kxMo?+(b*-y@8esDV!>h2Fcw#9<5bG9Zx$Nm55`H'
     'MjR#kgb>*+$H^q5zQ?In$o50T%$TF25wLJH3V_FvEY~wfE2ewm2MoBW7c>yB#A4Rgb|OiW$vhYgDr$zY0j#a`S|>S5VgkQc{C__jhWENxBti@iOXb{&3t0L8@}w=)!m!5Pp(HxGxz?k7GUa~J*26=`4lpX~pyHTcYM~i{$1reGyZjcr`NCw2'
     'FRUyl*wUzttKael2GT#_|9C_LKRa>^0>X2x+w)sU4i${~Q{9x|W4?8dS%C3K4PZM&tTPWo_22$OCwy2t-g}{8)6lk{QoZq4?`m2P0%Qyj@EZpJ<)Bw(z7e|_TIBJ`fQb!muP@!Q_U4!W;Eazd;p3r9Id8@#nWOSy5AI>6IXNof|LzkQ^Y)cx'
     'WFL@5>c@3=<%>ovukT=i{Jxo9>Zj%=M4Q%c;~ttdV*Tu;*O!taPKsmO0cLtYTLQF_4EH-i$+uynT|!}ob!sbz9rMhAD*m^FonaY0n|?j85h}eV!qAG~-oaf>7I}b9;h=?#klwI%q8b(&%EoaHFZVmRfPi(L$ANFxfX3fd=z|_r8t9<attR;|'
     'Kf1>Q8@G*obNJ=1IDz3SX(ZED-k$=Jq)ev4yFn}K5&QF5O*&KF%C{NOe+}5vg%Ao5o&>OM@|Mu<?Vh`KxJC?AfOv<YZ+U;V)n|6|?k_L@ZFc|{?c2S9UOs4r{@(LXc=S=9?P$TAJ#x7_*7C8ET8tsyM90)e;PkQQ`)bI>wiJ21<-5>R8)oeZ'
     'u;b9!58oeoDZ^jWT3T=%ahgWts(U7z<CtFox=E|M=Q42um_Qz*RyoAm5{mb0^NqLR>TZl+-1>+pbSK=^ZqPdzavD_U^Q@3lwK-FS{UxLsA*7d*=E*lm;&Ovq3+$CZbdK}16Ndp?$flo?YJGcleFQnI{A>KZ-ANF@9)|%hr<&~awqcskI|4j0'
     'aCe+vj_SqvrJ7MOmtx-XkpJHVp&#iBNun-Fjt6dV%9Tntqse9=?|qBgCSzg&RqCL2d}+fbW6ueJw`aUf^W>(i5+9j)>syIa$>foYb$0O_99BkvwA7d4tjos)%N;SsIquxOdtl{^7m=XRGHXPM#&39@|IMDny8X##9*EiS0ha6!*QDknGStR='
     'PFmun@8tap@yANHc;vbtBO8Xm$^`4!gH8)-J&Dwl&`H)3C$CRC8OEFMe0@(USov_emq9-yGyk`-&)#<RuejEc&vSI}6GE)sc4S{8vvUDC;<!S^u6D;4q8;h~6|2ygm}bl(<bn+I0~ZJ7jszniq4G{7)WHkQ75pQw&VWT4u4dIG*k8q>pFHcy'
     'L7!VeAM5sGJfi(LapKkiUpWNc3(jM^7V8(o&@rFt`nBGQO{LQdkncZXk{&dBjfF;;<QMxx2`sdnX9xUjD31ES&0!>ACDB!n^%dzVTaK?);3(x*w>fBg^;?p8*oAz@x7Tq+UoKd~SM8ntZk^IOD~9Pz6kX8{annk&o~quY7HcY#$-gw#D|=~~'
     'ooIIguCzLebSzm#>f1wh!PgR=YS~JnXm7Hb3&BHmjRS%%1R%*9DG>mxw#3gK-juI{(G15{gVz`Dd;Tr=%N%FHYXvX!7Bz}0SVtbHx7O*L8lJjqbaO?>u#0rU-L8=%ho0dpJ>0F95_7-y)l$bjB9j{b$l##YI~;B+t=H<`j@0$G6d9BHHuo)G'
     'TI)5s#DE|h7aX^QaT@FqC-{!z$cWv?wXmb<Ire*wP0ziq?K<|m5{L$KP9Ma(I+o-JAOV)vdVJ|dt{jJ#_J3)f%?!~7dFu9Mij3*Iw)zEbEPaPM@^i7P6uYO0Q0Ik6B%Kx`Q|h!+JE(7OK9yVUN6rN|os+Kpmzx!28d!;VGWl}5e>I84hY2>_'
     'XMz6WJ63tMjzwC%8%FxR5+{Wiy69OZS7$uGXnfWC_(kH-_*Qeq<+|aO>7f6epjZ3C%ft}-7i%N~xVn2<H-k4e+73Mf9Di^tu`rv2%is5gIziUvq1}+-X>5<15SbOu4Ohm>)8kV+8Juf3Fp$yZM&4WF5u)~Bhr!4zT$$aj%yw53yXZT2tzqOo'
     'H7j<W5(|J!nPgmT4qVtZ41`8+`8~doE?XCa+|nV8K|IXVu|jyj0#yd~K$dzxNHUfU*-sNF0Q)qTeo<RqdU>^P_l&*zXH=cZptaxA=W?@s2y)_ZkQ$_H8=2OgXoma0R|TnS#rn>Y0lSApVnQB_^L)|UDP=ZLTDLMY%m)8H#bM^u%i-vUTs<j+'
     'X%B2G5_8O_R;bAS6L#tOk0!HAxjGujJ*}QC1TZMq1(+vaVE1p3ZC2}?Ngevaa|zQCm{3SyzzhH-1O{9!0HZK*4~Ij`T>mh!lR<z<CHp8G{%Ms0&A_xm@Ehj)Eiwsua^aqpAlQL1S$fm9;+VxvY)h=@WY5(CK+AI8oy5AqhJ)uhSxlU;41+S{'
     'I!nwxapP@Fu+ED)lnj!xJ7O7<7r;DM9z(mQ39R7n_dW{^+|~V42Zail3=5--tr;q12+J=Emdk(+Y2e*HgkB1U3Ba%;t;!D5>i)FNIJ||meaR<`6l!^JX3K_79^7Tx&N;<o3SK(}qn)-V_-li|Ruk^{v9lFwV9b-bIrSMMF<XBoHyn8J_9o@f'
     'QF7wxG+1hpfgN*_haiJQ@OrKh!}S%A%%*hBA7Ah2w+V1GYP?wxzkuT_v>p%#$t;j`IR+q=Aik3^%jurNd3g2qa_!Jpp_Wy&$GyAA2kD3WP1v7D8Z3u(O-hP0l}McXUKYSfRoki+Bsig9;=Mo~;1wq<50-=p)mnN>EfMJbu2*2C-bh3)6OQ0d'
     'Xpx-Q2ri9wS1Esuoa-^p`afDeC?h=67dTtHcflubZoM|QJZ?PTGjG7}*>@|0KKimjD}vA!H+GzL?G&r~pESuqb&_!I_G<1ub~?q5b*7W*S##d<&n#IJ-||mN+9elp(+(08KH!k;4)2Vm?ac~`?bp<iz`ot?UPNIqafyvAxm^drAw)ES&cBEC'
     '@a3G-Lunn}tiMadNY6}*ee&eVwzu@w!63+aG=Ho%yY>?VSP!uZd)<}~{kD39YqvVZP_fXbH~a<dAmcC(FX%`Kqty4@hk||F&d{A{*xHFfE*6<0EzC74M8fUOd+_MX&+-b)7u*+oH_)7z0nK0)EhcEu(-ysKO=>iX=-QD8^I9L!2tVIKG#AOM'
     'Tgl)J)y-tV_izX6GKV#i+H5E*5LBBW;{<SJIl}*v#8~oSjZmb`wnj@~#mi8R?_<X~6X&+^J#51}AGt?c9nVf9^os+RwK{K+uSPhGBwjtpM@DGDDP;`HEt6SxOekF4n*JO=(=~`3c4qDl+l4SNwb+G-^aN)xg#zA!5MO|sZ!o=gjapv^kwI9a'
     'ueIXa)jO7Hw_RP>-ibI%493i~t}25|xVYd<`XF#z02y#ZZif7Be*_lHUXOlTlB?W1K-ZERH&5=47V&aCjTPx30qehQHvWSI_X;AF47x)<NvCfvBD(})G^`wyAyiRiCRH|tj#TRcGa3<#^zsrFMJ0X=4|C6^d(D!?0;#bPr+BSX`X&|gIF^KB'
     'ZBnIC?*7?Z%Un>&bspoSt;Q;+RFxB;Ep91~d>5!88V4KPgWeL{LMs`r{u$)Db`ue{tz3WvXw8&?IHXlDXu?`ku53`XwHLQoqC8W1ojq)=?m9<;+!05#ml$>~073unwI(#T3XsNro6urGpzoKdBM&O>vCBk;cX8<jo@r}}mR8N?RwJ{$xJZND'
     'tihv-aWV=qQ@<a7UgL^iLLz@^FsEm%B{}JMF%whWBx!KU?>FC7RaYdc5!phTp3k{LqP>pMcYsb7drBja2G}p|7twaAG!vF6f+{Zfu!kUE06H}&^r_1YF5wN_&^x}WOhxS+ZAk#lh_!vZ;9Lp=JhsSShWUjQOo4~BP6B5avzx-sW2$mhAlK6b'
     'Xx61CJ*u=!uGnZGBqo=!w<5(ZlA6usnp^n0=sI_+VHa8wWAYLg3Nz|fr`^@8@*zog+++TbO!*Ri5xMn9<&3v#!!}$Ou4s+Rx<=7)Y#v^nqx)fjxChnl?j7orm3WUA&5yTkx*TF#G5+fAANJ~g-8OiCyc--m+n#0;4+{S0793oKfZzcKf)pT@'
     't7%AD+~29;Tb5fTKj$kivD?j{zq;3O{LZy9_O}%VPyvn1xDQYGBY^VI;iQ(cJyX~Ek(F{R`We08P6N{IGAj%`mto^!$>}T`fk*JM?vq1DZS?FU1LYUJ9cEGi+94>u@4B*z@o)>U1O*}b11oNr-U%KBG~Q0Tv%eD{)q4Th4qf7&y;u7--aaH!'
     'PXlWHH+uDMz$7+nNgC&Zg~2XA2p!=4UcNHD)QyCe^%vt;vHm^gdp3m(zC9=1_YQ?$b;S=|XIR-P-iZx|gZynaFZ@fUk=*E{R<=rOU;}r$gs-hO5ON)7(76-_xUfZYbip*P1I%Jb3J04yQE=S##P0|192YLgHxt5dliLUX9g5hpN6;<70xW<#'
     '+TO8W5|P8nLj<CE6+RFwhsIhZMr^o?7+gnM6Zdp$8Rz?>s_@Y++ePD0lgp5fF5We_hX4<^6_a)$sz1j0$yU^}dGY#fzbSfL%P@AcG8A7D6S3Jpd#PKQmt2lXJm;pGf!Q^9NWE~Wh~y6O8^=ZFREQ%GiiwVZKQ`C%Yvg5B$%Om1<pN#%>9(x+'
     'XWJe+6k;2O_o#=>_x<CSWLGq;Ru?RFp73J@(bU~>-t0EQ)N>Xq+C-|{FV9?C%S`kON>Vgk?%@O7cy#S@yAJe4d!bjO@tw;JJnHtTnjY=YW00e-@3L9i)>x5d*0nBAezR1MC{JRPJ#(vtQ~m>Bf6uKm4q!l#TT;`zg<Q}xJ=$6Oi)F<&WeF5~'
     '==@#vjaZ#yAV`52xq}##tDIoUh=hR2Zus(R55lH?p%f*7uHI9+7~+m9hA3~c;qqWky+S1t&n=l~bEP@u2+P?8SqJM){YB2DL4EbFHBDe!HVDW~z0!=_-W|x6fpkXVfGiCY8jX6DPUa)I`WU3QMo75;bR^aUxS}81@{0D!$4!p#kEuaD&_#Eu'
     's?$1LqMOUx;V{~Ehwm0|UT+S!RF!*V2U0<#WZhby7~cU1jd1Ge)Dx#tiz(v5cLi{JHOWl>bnSSNG_mn<Px2D(nYETW^!7Ib&2P4HrT$?LrYNIwo4U_PFSD@Ig<LottStc4Tj8yn5-HruZlbc!xU>XBAu4ST(%WIQEfl#3N#;<7TV}<Y$D;qW'
     'Y-pz{xoM(OLcY%9nnw{Okz(+MOPYO-6}V*@ButWX)vksY5vZF8AIWwC_uzl+gJ;MtT{$kTk7Tqn+qIy)Uqru&l&AJNELkFgBdIAM$$Ayy^Fi#Q0}aj*AJ0~msU7U)x%rV8`3(svYwap$w2t+acauP?)P#}a#OQ94%UG))<T`(}0GR7){N}za'
     'v3eTHOMm6PJvH}~ZKbFyF8|G*1v{u$q$%@?ylU>pSY2H)gcP>LjSM>Lf)WNdJx7}`t?N+IkF4XHy$<a|%K$yF%P(DYBv<wDZxSg$Lf%dFD>*ui2%%;FDxDLS7I{ENq%We_U%PQ5{5_pURBFMcgZ;G2JMHfqCwjmK(|0QFSWCaDD%2_`NbA(C'
     't!ImHsVE)Ou0^ut?<$&Y`^ZqblWo4EA)6RSj{mN@u|kj<;WsW?-TP8CaJT-xObtlu2Y=n;zT`m%J|?aSU!t=u>po^PwARTvkj&oY(VCpEvDGJLIJe2_F+po76=9NQwqAF2f~uL1lZ$FIx)JrAF!~V{z+gMU9_7kmQqR)VnzkOT|D`U>&k~ql'
     'B|&KfR4kX6XwJWql-=FPrDRD_3B#vSBe<%<4qj04cKFX03(2LHU-du|#!`OjKo_QzU!gM2$uY7w<_QFN%7x}EHP%y~Yr6bSrZ0Jz8G}^(vZlr_IEQ=ampV6t&%`#A3c&Zw>RF5rPbvj<zYH&QF*;dBw?crWP1rRafEkLrI7xf;M3l-QT7R=u'
     'y~*$)*U*>pgSZlGSP}_`n|iViD&fkN;kG)~KNQ5021O#xVAjQ8>gtwGRi(Jn({u`s{uzh*iB~Me93Ge7VE5ItBbTr2JQwG}lzD=?n56{B@d<05Nzqp)wVo-D8#=kh0+7!Uq@Ql=vP6`n-@%Cev?-It_W+JOa!~}E-(FIdtX+kj)3ZLaz^KNg'
     'nSn<vi=7vu6Y2t$o<>Jg`UZ4ObPTXOyS-f`$ou;H3`CRRtA*~TMC=|!SV#G+GJ1Tg!y%h?yX}V*v_P+JEg?;uLwXV*&^{~7TetPr7&cf{moOy~3BaMqCoz{(Z85vQG{cG!t&ia}YyPqNQ;Ng`ldL6Y(uO%D3n3Euy&x$_ABj%ra16X1>S{lw'
     'YqjYY5GcbfPsF*On>_uJq+|@Jf{y+{sOl%kbe+}eI!@$N;g(EhxtD7bsgqkNTMwIx_zc{oZCfhRWLaanvVN6U?gH!LJeskYX)0F-a%j-K4J$D%b2_CZ>7BCVL9dJYb2zCIdUQ-s3=DKx2jFv)ClXJU+&^BRNg0;aa?7c$84NX~E9oY{328%('
     'r$k95_*+sHs01NSEAPDhIVk+Ljjh`w<w7{C#-VY(x5ZI6IrZSyA>CWN+&!APP-MzRu~(2t2Z%Px9Q#K!M}AyxJ@)B~0A`V@dEWd>zrE)C^qMVC>-;Wbd6TX|_wczq)&9}bW?M{5{=E$|q6Fe*+5j>?iNv@ehPwGVjyf4*#STgC`tb**O-W~B'
     'cu1C`{hr~LMaQnL@&5sv<Mqh')),
    'backend/app/engine/emc/ember_engine.py': ('3bf21a652d5e4f26', False,
    ('c-pOf`*Pc6mgoO^3N%u)0y;1wC2`L*ZKhYT=|p8&@>q1cdsHkgB!UuKB*74%C5={9Q}YZ{wQsQRFn{lx^pouQo%3CBA?c)3-HAwm-}T(DUj>)x)or#If0Hhk-(-vH=_30kn_toYFSFH1zUV9;_P*NtD){?<{RjOo=)e21|6%lI^zFg7|9o(G'
     'aHzkJ2Ctue|J}dD^unvrpAUnuk1@g|=#Qu6G+zX7x<Pr91+(erEEuN`!7R_0LG=FUeg8v{F2=#h@t^x~ho?HfNtanSIA7jO7x()`5EYC2(dWZ&3jV^b>jjUvOjl(=f2C!Rt}_0rNaq=Um@aOz)wImUaW|OKTlw9BCeP-yp7LgurQ;;{&_5pp'
     '`C|5v(7);D)2rJk4$`2=uJXm078C@*!M}754(Pu;c)sNQ+)RryUp)l*MD~>yW$@i|`dLxX;{xAb=H(47VVvD(MK_qN@;SXaErP3jzFe2tYF`#~McbccMH1X$5A=LKr7;%Q`WHB~t88(V@mkD3MYj5!t&$)uZnJTaUZ>MVkkK~}!QlZ7v7i}>'
     'V7(}(v*6&5-NWyLNIo2Xht1sGOlP#)Jg33SlK!OiPI-2k5XYDY<tiO#@e4VDKXwnE%dBNdYopcjLAUHSxXdOwk3v^1uhMDKfLA5WSCmC3_;fS9Qt!)aG&kLOwkYTez8`@TT-#li-Oe8T?VIrkehEYXLZ`=X27jeP9p|)yMP9~9kj;urzV8G_'
     '!PQN=xCT_vJhBZMhEByjr{@e+&iq9%ncm}sX@)xjrjj0x>E8V1M0kImk2BfrET=*7i`RpGa4#Qus(`LoZs~IU0C*3MWv+ZR&Q>@_4TW8v;IP9_<vsy0^z@f?UebZ4vsn^+s{oZ|n-EAjF9*^0N$`i@@Bi_C>9T3fbi0#uIxAi%!~)<HSk7S*'
     'e3t~z@g|{(dyR>FQV>t4H(l_q^wu48C>8A9WV10H^@3h2?r1%81_L_x;E<4m(1aE?#q9*wc|PvC>s64SjRoYs?HGi>pca9bD?$f#h<5uCq2rPcKV4mCxOp7DLChl65Kh2^OI-xf;q&eRZ9N5?FV*S&(O^#82~M+Y%qs<<AYhSYeb><l8xV*)'
     '>&L5?`S?L0WJDx{7E@v_d1*YBMJULMh2R)C)+7f%NELa~Yo=|>?B93P#$TPidw<d&^k1vl6a0)}2*X|x`D6n8nl>8=IS1t>qA5o{Sud_i#$0>?8=wu8!I}^{rqg;T<m`zG6xnPhu&=%#xCJiJe+(F;w^`u=!{vieW?Yn@!Fs{lkj)p<>qR;<'
     '3&-;%rZm6NFV6FMwkT!i&pYal=-$3NP-JnDS<<7yli=+(TbAZ_#yoTms+-xfpkLBq08VB_uIE$K2phdinS=-tWH#`IkmuReEGGaBR%_gUl%+(%2(*X+5$0s`W%=L`$VKkZ$CbHgIR;QXLT8>au{)V$cZ|e@FMsq{3(;>g*s~unHeCSIJz846'
     '1i`{efh`4*vRP2%vvK?aP^C`WAmSem2odS2;9*Ipx4yn9UufFP+b0m`M;QaZCg)5aF+EdMd6V{GetLI9r=zbO_(*F5#;??p7ulU!rv51)NumGUw7kjJrT+O%>f)Y2$s(JAJMlB%4u0Znth_Tf`TcW)m1^xo{uEyYVSS$xsPmYERR-Wr={e|r'
     'XOFq=Xf#=u>s2-y1=IO5Cp6{*Nf~GM_SAQOEAoZ@TM(9pH(yNWnG80jBfuv;6h0^Xe4Ne7R9-3{mf-p7mDkg&G6_zIRVKk1BUMVoez0E7GBf*PJzs*_1dHXKj6q^thseXC99^!9PP!)1Yc$KRuj$CtZ@|E^k$GZ&25AE4-eKq&-Q}xWXE~Qy'
     'S~^pR07jCcelA#bg>z29=vLYGw*}_u_5MlI%N=J-^}FNK*Zsfr&y(QvM>>`F{nOFA<I^NKKYoob&j<bYNpLeyg86*IfGmKj0sE(CAAkCp#(Fb4IXWLChGr&0O=OJ;SO%oCe3oq(c%Cj&=cN08IUbBYoqc#sOXG!)PR?kClcPa@boOyDdRH4t'
     'q}+}t<?7L*qw}|;kEes<lM#*g<Js9@^r1ia@K=0#)yKCdN3Y%{GVA-Z6MpT@G5z=G&42`U{i*-wzWj(keK`AcP9OGyFZqXmIrwmlGynPcd~ikszWH$WE(zZD`|oij9|w5GJEi}=JNwYL^S(cR^>*~8KX~<XUw?Xk^zpp^#mo5DkH>vFMF{Y`'
     'qIbvV=l$0N2Jh)?J{{39(D<L|<j+1OO5*ABk;YpNenM<tAN$+>U+Kq3^sm9$+y1E@=ncJ+fP9UZ#e??(W5xt3LUl&@WW<v1A|-Ge5gKoq)P>4d06qKunh>(+O!857ujN;H&-p45nQ(NQJ?!o2OL=|t*YltUrKI-HSDxg~Y)p6`@Se60I;`cE'
     'e6;{2AbCa+IH+zUIYMX%zB`Eb_<|WWX|_KGzXyZ)8Vt*wPjm|muNbqV2U%fFPqtk1>zD|VcPXk6*bi~VMVHx@h*=m+bRRAMrgR_c1@Y%X(3xqw2y4@F@4P=4oDj6pQonD3tgn2DTMkBKJ}inEq7l|)RxMG}7eCTzk_g0a(Kyppu?O5WXowFA'
     '8)yyRk_5kZPT2Iee{SE=UpVg_Ktk8+V?Nyd_Mq!XEh0FvcvY^Z5Xc}2U4bLh*{n$S81H>NJszAhvW`GL0UY(sr=;(!ic$;k3Jl~sFgYXd%IuzG2Zc$La0mkOWnq4>_vZL7qoaYM-A4l-ToUKQ^F2a3e)Xs0KNE1hue^=pAV~zD_C6gCeg;8h'
     'lGL;%26x~ofs05ZEG@87+$A|FAj(Yw>uO48#u5cY3prFJG3<TlAH6mc93Heo4O<>Ww}wrDg?AP}l@x-*(ds>*1)nc7d~z^vH6?kBVEj(BN|yKK{COMk-pSe7TLz0i90aXEth5n@LjZr;>MSSuN9p5&d_gfIX?gF*kAK~Cf*LfGFiF^ewJc;@'
     'K0gB#`aoGe6|2IWzyi8wBC55}f>|~pAfpA5M6)-}Cc%iP-AI{Lpv|p_tgV-2-erL)h736-v8c;@A`HV%tdM|^%!z;zP4(?5!8Os;#8c)AOg$sIRn%-N%A68JIV({7=v{gxf-2-q`eL5gfwXp!Lm(w>k=DcOs*r7LX_=Ncg(liZ@86GpK6}^a'
     'msfPy{S)E{1w_rt*7cjgH$kWsw9x&~8DEBSLWv>gJ(u{$JW08F=o;3#RVpiPQW4_Lf94+%hk-J6%<uG9t9)e#TV*676RDHEbk<AUQ*{1whlyg-RmQTU3GI8;Aw4|`Cs}!QlZ``pu(}ADn1@4p<1)`@(S*??np}i;HxKkR9Xm}>+|X+Lfz<$d'
     'Nqc)&q&F!R0Dc`=)*TxV(k8}4?vwNfW3I#H8jhP|8Ctv5Jb=#<2wptQFY{T4kbgR+b>o+ccxpYi*?Oama5rM`k=tTBreSRaudDS!EvLcMg8xn#qeMSa77HHT+71{xd3Y?b%V<OkeSDHHfqcBGA|h>nl92xVKvP2dxFBXSte~EA&X2cU7zidE'
     'jC*lA<Tc-7MHu2Km`?0tp?9-c#Lw;5-cMq&*cIz#wu<78S`|OBYn_!#wNN_wF8E!-SH*wQzQT}Kto5dg$t+LHVQukx5+3ehE@J?|9Ki|?VrOa?l199$+6stXcWE1C<62mAyQr)vsV=d7jqbcyDowU=y)N{N*c*8=aM$c;G@23zAC1(0lopc&'
     'mn-5MMyu(a66hwu?+H-|#=3Ul2ETx@@{+>)(PW{2_50hq*ltbl$;@o##MnKSziC$%b7$%Na-4Q6O9K5MA-haRx1`fXaqP`(|HN1>Yf<a5cRE^;jDn#a)EUrU&JID;1O>30hHcoN!>VVW1H!K+*NKMp&l#u#@F;>-+j&D8(&%;n&C$n`!8xs-'
     '(9!!Xbb{(hlWwXH+JAYO7G;;s1{VyCu(IRL$LW1HxDdpg-UH2)7X74|y4dxM3**4520%}L7O*~d7A6sVK)cQ5`3zhifj<q#G5ZDuQd{06uPfUfo9mj!B=+$IgW^~oj6;MDhynRdWQkPkG9)Xe_;2NuAlW!`5lz@Mm!pfZNCeLdc+bLEf3@Y%'
     'pQV`oy9*wGs}0k9W!(~rDJ`=55<*&{MEDd>6Km?7i=8f;2ho^ROZ>C~+~ODM1#eQ&>}~&i<#|uKz6sR$Y_yMtMM~I_ycxlFNAq3J_A3k4%Eo9+yBNqHdc>#T0=GWV$EUWTYq}4VX%^SDsIah05RsrV=>jB0aR=rd`d^qhdUluur0E>Qb;VTK'
     'T0P~|o?$*GXeA}%Dl@*HX<@|*earF$=V2udthKVp>%8>Vs1JtM_xKdIYR|6J;+W@a>tKWPJge9uNRgPNl>@t;Gj?ebxF<6zA9OK?*h69w5#~aDX{mg<()1k@DyBVI5Iaa6=0uXx*+QJk`eNA`2emj|&q^h2v2o)18h##lTj;6mI975PR0$Zs'
     '3&%w*rh;i{bcLF9?lAtzBBFJfCrS+O^M7!hbZ43WL%FNV^?XTEHI`b0vG>9)uI!HOBm6GO5Tj}E%{Qb)`Y&p!Z8XA7k47S?k9bfLXMWcUZo4&Oo%}-1h+e2YuUMX=NqEtJ_iA|Yh!s5zFZv%o41>q)cdMt$vekju`~IKHRZcftK3IW}V0JX;'
     '+hs;gQ0m?2pot7XhlPr0wc3bX<FR)?YWBH|4t{<S@^tc>aOesWq`Z$VHIyy$qIEH99hVPK0SMp)Pcm1<fd7Uem0<}lDDxZm@<Y=at!WuINYi(&($#88Fv>DD%N%NjcsR?nXhKJaFEZjX4<n-TiIH963Wh1KWCgX@Dj}zDcWQu$^p^#DUFw%w'
     'p)=}D0-wQZU7`FVHFeKAS~>&%D-xG)PhLY<3CynZtQV4UJNkU6Ea_pQB0qW<JZ>DlBRg@g6ysI5Rt04R$^Fxxj!*kTiELRf9WWL>Z^LoasDNErk=|7WKJNt%Sdsgh<%nI0Ywy8(6NM6(6DD?C|IHmp%qBcmyKl#15n5(hwu}xt4#nB!G$ApB'
     'RbT|qFUo9L1xIrtN+)C8szHDk`qu-3M)Y?DB=l2}=z#Idd^RKWpzrvZd3~I~Lfx~r{)nH)9X5x=6`z25=;8@jwp_}z7(s$1_z-;}-iS34w9+%Ku;6QFwR3}k5KMZccra@st`{j$YO*dw(;^*JAise5Qy}H^Y@|#{q0-5%ncrQz492<@mJH?~'
     '6S=OT;AIa-^itbwX`$bdP(xF@KUZda@J~MbAJpO3pO)@}%XRS}wgt?<XA(DYM)3bo?<sLcfSRcMIOE#AhzIH7V5s-d(_bA9H(ri=`Z$!PB{`a71Fnn#YR1V_g&Ri-U-5PK3^A{~slLuhobMSa3Lm4YJWtAYM;WmkWwb_|^wvN!AN(s}m7tB3'
     '@eROtX^x*>2lCX!4>KN5vHN&nV3#@6n6}fBA2F-^@uP)<3E?(ODh)rY?>2Hyl&&^Bd-Em)Fzd4=W~yT=Kyl)Y>pwbwYgR#m@wS!!+&_73p*Ne2+t$482rJ;~v21T=8&?n4t8<%(NZY*r*Zo(=ulwdF<LqjRn7PeAf@9hI<d!&ycFb3PHkp!0'
     'HhXA5wF+qajKmEytEmkF8J3@nrflVF;3p)K9YIK&L95p8m#chDgCZzsMv9)yq(g3kd6q6jHkcMx24ovX0)YBk4wb2*F?b9k9h1ZegWML?n;l83{LW~r5{5&#aw`tI^p<8`FU8LkZz61$4i$kr&GNx10pl`}5MTR_IzTN|3VtNk#8urG4THUl'
     'N4%(<al?A%2?S!AaGu^r2h44w(;tIph->sIB20vLL~JifgwL+Sp$Z-8u)2wF3xY+G=shN|)QiBPur^|)A+7U<m~;g<IKr;TvWS*62_I=yPbzAWV>@Y_oFjJCuUYXHNC@NY(s4<56)o+HTV?|?Du*X2>C4V9<-?OQScJrXqY&55N(NiEuCkDK'
     'OKL&-8H;0{PaC}pUHiAJLMb@SI54Q_GIfB{z`k(9A@>W3s`Fso07*yADZ=`$^+K<qjI&zv{^-NtTrIgoKv(GB?XrWbjU9c5zPJ`$XQ>pQ<-PmZQHGQj)mv(P$~_Ozj9rKW!+ZrZ+VMbfkUH$sGmRLUy$DO<L%MOI`ZUPu$yDUx@3fd8pX08k'
     '5b8N8h&U=`g5(gS=q(ZXL>V#`nRsy#hI#nUM4>L@HpL}ZC*vUC7CeS&0(RG`DAO!Lvx=?Z)jhpA$$<wfUAjszjtNg3HCe1r4}4w-2@c;1I}6_(oqjwzA;>q!!%^96HeiCTf+HD!*dipZXJyIl0;dpP@P|zshO1xi)avCP@nIu$VXt`(p_tzF'
     'fkKWf92~#vhg$Uqc7ReLxH&X3TJ=1z1R|95|3*UqW@G#sd^mzL`sB63vHscXuu0&kj_(PmRhac2{!rhRYxLtF+Y!hVDV(5bkC;jvuTQu!zEwoOg-i{dr$Q7TZ{`ur5I;#Q_?3;*V0Z0u$<$aO!QcPmzvOB`{%G*Kl*5w3>fQM3b)b>11DCRe'
     'DYNBps=^Bp5RVVnxlRQ!h93#-Ve77u7~GW{Kr0cQNna%Es;m$>5rKT_CQvN0XB2A;@MWbPOg4I+s!j|Ql<@Q3060$FozbIq_w|FEr>k2*aNa%SHV|mfFytdholuI^eaxd2vl{&Ib2>SB-1Xyl%6!QNw?Y_Kp;Cm>O29lWrEVf&eDuK~JU{U<'
     'CY$lj%>v71ZGrUkhn{-a-EEe^`*5e@sVl3DzW41W<weeSIO6N5$SYWcMA`L%>#R)6auqRi3;A0@A=ZOHl6^2Sa|`U+acJM)9qdRB7CEoU#d-OgIsDTj9RibxA3vPE?SB}3JVi9u(T^wn7E-|kB6_p|ylnrbQJ6W!PjL|L5~>>7xWiOXxEs8k'
     'mKhtJanp;eL-0JUByX9FmJZgOA>t;iDR+z^T1i9ZTxibLJI0qdMOO{5L6Si#x{8(-IfclkUnq{&#@yEnX77B-RsFpIzQ8rQtsvtWH;odC#1lDnAU=>aZieON6<HBYJuy~!Jl~+hZHNg<U7?mfWa(-)rPG6r2kwN+%*KStuP{s@4&4&|)?%5Z'
     'w?+wbe7qdEru@8~2)rNxRN*;^@alH4A#qsJ7qDLnY2_@Z6<l)SvKiCfLPom-W7KCioIE~fX~B&iaajVShacaZg^J~$`rMBI=m*CXX2_VBnG94KK5xw;_z%k?#PbgtZnBEra(!*s4J0`~{R?6B`59YAsu=ya&}vUza?=qAVsgcG5a$#1s0PvD'
     'aT#Ry%jpWKPC18&cp+k<;&X%{>-Zu}a4<7)s>5e}Rip7&9Uhb|w8mbD6R$5|pahkIGaeVYWWF%|swL^;o=Lc(j$>p`zuqK=rAvgVlQBr#HY-_eD>}gmTLsGCJ*{7o#E3e9bag@kqws1)-(ID&&_y!FR_$JWP~O$08^@tzo@N}WQu$g@fz5GS'
     '*Lmq^Pb{mkxjc)Ak`?))$JAn0E_<LDOjIk*9=ZYy;#@*aYEUehg@Xo$OazxV&_Wl5S2B90B+*aDVZ6Hsg&58-`1^nU_v7;ZNh`^hkTNc(V=n^mCLKG;X-ubJSukGcu-SrH)f~IKXl|e`o_opB;*{f&j?{$&OKj&G$n3x~cVSuA!V!(XT;;;T'
     'n5I%^C4f?Xkj`_0W@|i9$VM+nw4?;0+d$2#(F@Sw5!xAt3lp`;Xi+_TVvdS#6l@i5LJSp%&PlDjOwK#!bh5(ehIsWl@46bbiVsNdh)z`P^hyP(!1=gh_AxiaMmW--78%Lg^SH)FL3iaeS88uNcpiBUB6NtajkFyWQm~nm$;}7`#Yp)oU|gI3'
     'V?BzD5B7$YAnuWI1`I7hb&cQAjruU_PS^n2<<K~WNseAC5!W*GK~qI0kx(=(ZV*nURDg9^w`L_sr38|)Cff}n$uCCu%{WVp#h0V0gy0gxSY2l-gI?!8moCi2o#2CGtL3DES`Zl1dI?+rq#Mk5VQm#tqtPOudvJ8pXI+!mqKuFp3S2&@_$NLT'
     'Cy3BGgFtIIDTL3`yUWXm4lzMGb;N)~(dr@;CJaNXiuRU3r4d3?2wX0PF#_a?okgp-Vivg=`cpCwq8UD?vo+mkT%+6R;vrJAWcLI~N>4G^Y8PHKIAn0TbQ9SQa{X6GHAjXms8?4kqCVWS?S(z9tK#BdD2w8|8F5&yh-6`fN)ra-SL?Y!GWuqe'
     'PjHaRLdjdgX<oQ{9CE-IULyf99LD@yAARg@oT&nq<(!kSPO~J|C>T^K%cE=2mlY`+?3Y+z`6P^mJqd(frT2!<xNAactgMK3VqwPLOamjLHC9|Za0Ygroa{SWbt17D*>qx=B<okbKl+z8w#bizpUhHECYfAEv54SJq4Id!i<0M~gQPrq+yCo1'
     '&Xm8#droZr=yFCYRy0iME?E6IQ*ze4xK@9OSAS%lwWv7xJQEj$4qTMX0VNwq1(1gfC&v{ylsOYwR~#{=f3;q6{fOt?g9DF_v{7{UYKOriE%%9SY-LUReRNY>pMs)E>5$Yg-|vij9<kbxHF?_I$JOv6SMiW{qARZBL7D_sswyc+K9hFcNa%%A'
     'Fr`UZH!HSDY|T*sxU<N)Ix{yS#Q1pmxU|T}7Y82YPU;0ZvJ-q4w}f?Wn`n^8o|xps*@%p1?rFlf=-yVm-CXDl`gJcjY<SpUN^JCZHXNgRWGs&Sc?2RIwL8a~2XxRj*oh;!fXwAPgss0Y@G{k&J_R`}pemC=Jr-H#3TQ)!qCw3;L;P}M45<fR'
     ';j1@4agy}$=}&+gA`T?BUfY5ds(uCIC5MWqFbpAijaQG{i^ZQpU;nG-I<)6EAnU>|H};sjmn%?X?DABZn^#je0j<itw@bDwj;6C_Zsr6d9e^KAwGYtC<oE~3vWoH%>AINS51+d2nGl>P36FkL3|;GHIVX_>HToT&z3dCVvXwB+aiaKUde@;P'
     '&Iy`?g)i`i_Vc_uJ{`R}I(>c8KYyy3)9F=AW8eO8box`DGY#7`Nxm=aSR$E<iUqv*EhqSB7W4!``LVL3r{?2r4@x}fd>?PebeKW9Di2zP-6Pqquo>YxGnDH^z+lrJNCo+t5uGz<J}YEM=r7L~BR0Fp0H%9^exA*j#EaX>{j1)50kn{EwMJPU'
     '9-tLkbu?}|HhG{mP4^}z-9((ZiCT^qdW%F|#l&zvCa)<|DU80g2q`_Dl=JE4LDGXwl7vzk#caYAlelWb3(*jI;OF#KQ*1TK?=Z%20-DXUU}1<|22M2vlkkD6Wkski$#t*^TC`aC*ciMNvm5j}^+P*7Y#lgxn#u^Um08r)O7Sz8)m-z8q|Umh'
     'y6GGjN+<EXQvlSZ*$;BhfRq={R3Vk_uqK-G&%m}oJ*4i6tdHQ!v23a0KWzG$J+Sds8OZraAJqg7a&s693>9NBcY1XtL~;}1_EBbi3U{wFf-o5loqBK*^}(*=(E2HC5UOZDe!PqV@~SA-0LV2d-K~%}Wy3O4us;Q#v~$?06^Mki6qOG7Zk)1z'
     'FT?}^>w@HK3766J2#n@K|9<d;Z&D7UMEKAW(N&ER7%GY{eHh`*N|0AoT)``1N3B^_+54zN2f9^#J4I;Pm`lgC6jKw1N@r4V{V~}bmjOfBDVnz;0^YMrw(kFE_kQ@gI(9;oGvwO|yG*q?L!Feo&~p<Rj%Ab2lq9ID9<m`JbZGa2BY&AE2$V2#'
     '9SkkKcM)6(iHrgxsOQuBxFH488W1Iaiig)&X(H{MR1u9~BmBTHpCrhvh*V%<Nn`AKY?v8e8up~wmR*Vwx5Sr?Qxz+K9BV9P(~LNiPa>@4f^GwT1pf0p96ISLi8BUn!-<yTst?$9SMw%jFP8H-;pjpmr@~+X3Uri~n99x?&lVDWFSwZ2Ua{n&'
     'Hmy4OVJo&^P>ye3JVg9!V+3oAbJum$JPpgLqb~!g!eU~>%nx1$kyGcSfxcl80#sNMABb0cCEhO0d9s9cki+E`z6in&B3_9j2-2{WclQ*^X(quPgFc^tBLUsTTiwsq69xJ+{x_VT3Z{~ZcKf>aXr<h!h?4by6IvRBB+o)%s?SQ3IPtmK?_6+$'
     'ht<ZLMa=(9xsiJL7|ET~B~QydS6&Y;b6Dnt0yo*J#eL6yGNyqD997>uCBfyoG~rN6Tw(``90qj1)37xrL)lIwdj!jZ7|ssa9nNyw+z|KqbobBqhff{F*p*#gRU;H~O7bZ(xmv@vtdvBvY*3rU<^~=ZemeT_?&JF{k{q4Q+33~JN5`k)gmx7b'
     'UO7JS5uS~{bik_QoUZ1+*qksaWs1lY*-}9SGA&VG#T82M`^^%GD{*r+JHMd@tK`u))kcsk{>0|Pt3S1~+pIV7SzKGTFaBd=Y59zZ&Q_F6&$L?PF!n{2SK?tkwirctRBZ)o0N}z6{4-f++z^v&3f#CtaMdUxY0tuVxUw5)|L^sthjAmTm|7-p'
     'nF~ThdhE=Pi2SW0=im;9mM6p);VdtuRE{Y;h_@^+WIwuf>`tyPCiu+=B?U$#7<6X&9co)V$taSlg_6fEv7<r$Dd0^09gSqszh$d@e3L38b)i$`b>ZV_8E=aQF{=b3fzZ&_M(4->)>m{!S+ZcYexz5Q+|mYo&;~7q;G~uo!7=to+aZM2RTB84'
     'q(?YqC7LOVJy-XfOrZuA7BOzvRaH{>lDblJAuQ8t_28+Nd%u89SQZ&+CApSH#-7@01|vZV=Y>f|M4}TU{Mc&5|Hko#41UBsixUwl*b5!H@A0H%y=VZJY7pNKkg7Q+jmtfc;PYurT9cHkUM=cV)1f-JXgjub$*2Unk{Gjk$i=195H)*6S=8(l'
     '1Wm?<(WC{nr?PtM^X(`^f<Z_TF4cRqSyu#?j>5nkEmDucED0s)1&5M8J?_5<_I2VXhkH)!-^@n#_n+by>PG;@i+${pxTuA5MwQ5Yg#eP?h+lBE#jvuE$NePO7g5a;Lyj_FLb0!m-utvxThASMsHi`7^|+re_RV5Jg7yo3cO)+nzV8p!2J*>d'
     '|LKJo{Fo%ij{aZfYHwN}xp;O6^sX*?U98g?Prc%Jtw+1`bvNl8PH2WUF*JD8VOlsQEaR%9Q1QtcVPYewUKxI_!tIo}8q4^V4g&s4>5Zgm1+JP$s)?409mavt=_fB#tw4pql3_RI0C<NiU;uskicq`^PJc8ujJ>KIBnb{hQT0Mg^1}Q=&;FtR'
     '=Hq$)wOX;lIcGMFqD|HkhH>L+CE=o05G%C(02*a-8|=h_LoYaxiL{`LuMPA(?ic(14}M2VlR=wp^>{+BPC)6b9Hr~(6(|~u?;tWm^R1iovnshml%>PH1ODItF~2)t71_q4i?NG^=d|F;j^1Ekf<@lJa#UZ86_?fdlWXINFgU8_Uvq9;;pX<y'
     'lhHzD?zLr&FK0x$!)_S6vK!LE?YKD8$dVS}f?8>pufYC>adVQf^Ty`bwKlsoi3sOIdn|Vumqi5)fY}<WQIybxiJ5pwFgikbn*1qlbQ~zou3cO7Q5bt6oV_rt9Ya*rQPU#==g#RzTB>oA?|%!En}n}XgZb_8`>wDRC6^Bk7tvg$>j4{`^MNhX'
     'D{7TF!NdW=20ge*YAbH1OYBXr#%f3#7F3xfh`bd#Ej((gjWO4BG0B}f<8%w}#9;w23;Hdm?1ir@GQ~6f5FEIMcOl(%%X_sz%-JNk$?v3ys@Gk{Da|JK;M)as0#m?EyA6=L^QQ(U#;$h!xVCDxD{k-^a0xhX6Q{Y~@kK?<vq0E&398o{#u)mQ'
     'MPKa~0k4(nYuEx}Uj1~@GSQw;K}ZpcD+WvRI%g-9tS3W6<>w?k#3EwWY}7omF#}r2V&5j|+n^uQBBwK*r)6}H7%hklp$vH6@Kbd!)&%R#mzfF}IwssHf+UyYNTyzNP>VxB8T$N+e_px2z*hN2s+kFRvFNCL3)uojY;}Qi%V9Wx_kk<^N|YSz'
     'QGRd`C(>9}<9MWq5^Q2N8%mVyniEFzw)m=l9lCF^bE@?X^>LZA=E5|t5o>b>cvW_CQqpTX`cf9*A7zzMzygc>srCpO-##39F<P9IRMyJ4#5-kng$lGAxFYz+snbuSXjyhAI95fo3xrY;d7&3HA;}&bu&sqs*_u~gokAi;<7vV5;I!w=DP0I('
     'p9%x2MiLqySxY2gEjR#|hXx}ZIMHq7H4lPP8+1S%&mct+kzEuuCRo!zbYJ5OetYQVnRG0*lDc*Dl6YQ*u04t=&trRRL8B4Xtt~7iJ9K^3Hgln_Cg~~rwNsfmAYD5O|4pc**`n;sZ^zSBBp(V+2tnyw0Aqez$qx}G!j=I&k3qS~PK4<-0lw0J'
     'bm62L!64<F$pzmTU-5W7Ul!3L@1omyKP=IRuhAG+mBZ1R^o_N*t9S7fe^Cv=HW~W#Y|tN8Fu{w%_e*=$!|>^Hci~WeTQ-$#`=CnAtDO4hFN~zV@EXM_2Y0ntiV!5#a$tkO-vFsSG0>MSQF!!*RD8TMr4<?i@;17`8dVdo<x<z(BrSvkZ@Er-'
     '+(i1*@k8PPZ&Ho0<ch6{vP2#<%I}-FpHCp$VyB$|%yz~2jp{4GxjS@O;>>3cdd5ixrdt+Q#L-Esi>#7@sW@xG0lB)EO=Qw}(Op4lc<8Hu7fp)27l*?w^0;r-GF`$h-8K^@;y8KMumu@RksTG)=?URWzw$?|#!OY#RAs+lrq|U<#26nNNE=sJ'
     'zloqwWOS=Zo+}<no!F)wDiZ_epRCr44OCf&<?9XN_BcIgL|TksRRhn*xV_3=>zN{Y*M@V|Gwv%Usm4kZ@~pFh&6cb9sG0blB~NICe7$aCd{AT5<>slI2QmfN($y`tP0VXWl-q<48n};~TsL?skQ5O&#DlVC%SQ>1zRm8C9l@w<k~=!<CD$ys'
     '3A&rtNSM8zXSheKQP;s?iH_!LT1xSyy9QBH1+N+kag;YJmYX#mw<I>&v)_=`2!VlVJeQ)7NRCD~RVsl3OpTa$Xq^-KW}}4Vi7dO8>a7U7Ko$t0ANuDX-}Ogtj*d@Q%+>HvNqhr&QH-`Fl|r{y+z^7k*id4i8nFLEaOf1jGZh4#TyLk?5X|Zl'
     'H{^sg=%{#U!qe5XTtFNOBRHS93U*Qta46r_k4!obcN>EV07q`>Ucn_-i~tXN3bX^x-%o93D(+xIT6A~Ef)HL@m{R^UXe~u0Ss63HUCND7#1cGcx!sNzkDnmAySK`gt0-$$1(@$UVwvw<6aj5}VB%3r83fHYq%^rT>d1yv%$hFj&JI^es2{gh'
     ';_2+fK%HQ|Iw$?o@V;uvH!m_Vkgz&G%oa8@H88$?{LI;Rp~ND5wl7va^-nIwKwd}6_`i#fJZj9Q**S1kB_?wf8}Y9Tetp&@t4gOWrn-b~p#AeDDhMRD=h|~Z%6M-BDSxao(Jq~cFj^=jl8V?hr<4R<He^?dxq%cpX^vg5Fq_NG@I-v2o3Ji)'
     'JvBQ4TUg&CxJs{Tb#oJ=n-Szg=C%Hn_|)9XVs6YOuJuDtOp$)RHmRzlo8?K7y#=@aRZgn5I(qdg^F%wP6oZ3Q4N2We;ANRJ>(tMF4ad_#VpT5ZFtSQU|1&urQ3#bO2by3T>+*JXF-#hIrEJZyx31yFBzR0gC-dykRGIRkXLWo9m#nG7l%rSy'
     'zKOT8VzuBXr$zL*HF4U{!G3ChT0W#+y#N4b`(W|J%@>9%qjCY7D61?Pt~4+3%k>Os9v)!tOC?^XY^C$Qr#?$XQm=CEZUzZ~pP{bAf;<7aoJ1Fbcywz==C>XB`U$ZM;>g}_bY$=E`-TfQL}kYsu!cK&ao!UBjl3C8s1*vW+Lp75TWagPGB`>$'
     '5s~gydYvgNz3R)Iw3o2c9Rwggcue$5s!+Oo(Bpx&OsKv*r^ugIc~XD>ve#5xb7RV=VDhCw=EtX&0-ZX(sZwkbkxiQ^pqC2B*F*!CNOaULqk4_u-(W>kDQubzKG{a{ZW0w!K?55#!$nxB0Lv{9gfWOYr%kibf`JbAZp^xo#+_b+PXR;CbPOCK'
     'KG`lsL|3W7E6bweHRkvvP*ov%&kp_6&$;9zLO9bG{dI6yg$uL`r16*(&SNR@`9pBoVqTR9?g$n4n8xthR~O%_B2`VL09O~^a)Eb#C?etDee<sy>h!Hp01K7+@UStfOJ5eSh8T$6!^@sJI44u9>ae<b=xz<Ut`@)a>)CPZaiSQy>XlpC?t;c2'
     'KE+Hq5Fs>2fZ1=Ti)k%UUM0-70R3urk(Qj;u60?OCMX;VpQY%WsWhXatT!exa#}-U5`OBHSGB$>e#V+_W3IXLxT&1Lrgk1YDYyMRK@IcsO62Aj<QnsU>{L_fNTD?9g}D=LY~6xUD%8y8K!O93$h&hCjqzkw6Fof}I`7V{j_kHq(B1W%ey$B}'
     'Ak#`Bsds<qA&uFW=gNw&-wzY5u_NoP+@ZLs^=zs;wx!N#bAQV(t6Ex#5G|k^=_ho~`C@uix!OyNCH)M8`))(1AL2eAKXVLt0gz5%>iC=lkqW?H#mcJ$S?;q51Jp^w(Y-DJ=w!%z7W*G6PKG<A$OpYjbBxI%;>ZeOsMy>%o0TbNUiT0=>{mN!'
     '1<qAdR+cLY%5&w`*kDEU0m3a!My$haHeVa!I_ETmMcL4P)=1iT{sl$b3|`nKe!6Kn@$*YvlW1Q*-jCy_7b=<6KE-Ew@~FPKTu*1^K6<}BIjx}+^BlR2>M=(Fy)c=e+ig(<Yj$e&Gnt))bz)Q~WN1Qj5WuR#ah#vQrs%JjZgyYdf02JX%gStj'
     'hg@47vf9#)88gzgUF_4p_J=Wx?+AD1?=a&~)%4S!j1aGD{WS)(Zdl1piYkz-pFeUhuSLnB$=>wxt(o8b=q-SO%?Xgj1dmk$0kk^kb`B<fy_?_6397WeYCisQ;@{rfsj>4$110r{y0}-BFS4QK7bq<KABw(o^3nkzeuFNj#6Y`A=2L5zQ>eaq'
     'd84bmvVv7_LQq@r4lHO(Z4)mj4P)qxrP9q>QsHTmo=W8Qe+Q3}<ITkdBeVghA^44Y*qUV6$NXp<yfjljHTaEn^q&YP_{3D-Es4S_ZJp<0*dWiD*4Iwk>spa55~OZTk-mz4UGo@ATD<xV<l3~j#esB5B+S=JO;Jh<lwiRcRc2jPIDVl@@ugC`'
     'QLG();f_10d?gw?gwQRK)bviyxxe>@Be$gi==iCt&RZ{NnuloUe}&*nQk;l>oDV)6zwMuoj@}IVA5=kizwo;{myrs?QtvB{*euGLAM_fkbE~F%m7Jj;f&<ge`(i`BkAni(+|UQRU!=Jzm_KH*#xvH(RqyYMw|y3iHV?%DuNW~%6sVIS|HsYJ'
     '1y`%TSY3Q4bB$ER95<2Bs<yNulhwgVa#F1}ihf~)Rf~?ja?H|2PSqu3r}nUMA()-ligcrBiI_;})%?fuo<mf-t?Z0LO>32v8_BXjC2vJgC%Ui6^+-A=IOR3f;MwFHde(6R2bIz-+Yq}}cJuI=au{kmi4#N2*r<!I)sRst1#jwM=F}2)tUrUZ'
     'xBXM6sKGzh{=;0rsbSRYzIFRXZh&gGo+uEd&1hh3;lK>I>3GbziJ!%-#xM`YtL6xP(bfTQfT3k#2gam`gR(6}kMnL|a7}N7tvtF+M7(Ko9SkzPuTMNzhA1|5H!rJL3WS7g*$BHl_QiZi3xcz$&|!5<d*|^}lQRwgtmbfno{HNY>+Tt2gGv$h'
     'Vr4Z;6yV$3|Ef-&(b8p0!MaL@CwSxE)`d>>tge$gjHnDTtx8K5XJRt*jmwh;RDy0ktCFKlY?Eo2(TsHlpAR@(bzX}=Ww#40{fFS_{H^q)Y-Db-L>i%~SS*mn7Sh<<r$v=wP(9|I6a+UhSOg62^6i|UzaV~E)N6A{5YMJ=IddZqs5e>=P8=4E'
     ')jxjg_-%BJixdpC{g6`yWTT?iAw=SFvTyURO_cV2<6YSNJ9yKb8z%jTiDeq7O>V4q4pdZPkPC0!28+07@8oK5h4#CcGKmP%m`rqAKN`D@w2a_2LsK@cu){<G+f!nEypwcD9QSEkLI7jHOU3{#4mv$Ryd#je8il|{!<YJ5RUX{Ljx?(Arms3C'
     'DK^@D!+XsFn~bd5dVM@S9-MPe*%2aowSv<u@ZDylZ;s3uU_u-0N)D%ji}rIqbIV!tSlsab!13v#&omfkgOJKo4oPOeupO6lWJp}wo)S1edy5_Zy4X>t!&9}t6R+1l1O7@^c5e8o<Kx+A-K<Gizj*SMlID4~U)|Ooa4EjB3eN9JnYIaB4H!{!'
     'pco@tefMm-NrGCBgbI(_!nn4D@?1W!?~lk)k!cOo@!5$IOF~qRvW#7u!U{{I>Ne!?`}J~rvq`sI>MvEP8W`?SG;3Q&+_e@k4G<^6FEwzl7rDT|pqcbnt;(&QOJ|66H%m53i$G?ishww$jBngan6}62x<R?L9?om)S=EJ%c2?iUAnq)cysHTG'
     'PxYP-dT5f#o?CHDefdx5ug!VyN}z;}?#nvA4t3yg5cGXgbPwzq=+W(b3)^LaN=Ib|F70%dQH7BG(h7H2oa^#9JsbRt!o;n|;5Q)!pjEWXxvEjb*CB=T2=tsVMz5NH*XN0dCZ`-Ip#^0@*~Ub2jNijljNxKOLS-2VWF&cTp+mj6VTp>YD@0Oc'
     '_Y+Loc$pK@m|&~fx@aHaRyG0z-m$4xnP~+^;g<IS)3Z@Zof|?<qTOBT2qlJy2Ik`%C5X?h=f)sm`R3;aY`sf$sE9P5(uPa>jV20-tZ2_qy);f%$b9JkMBni*c*cb@J0GZwr~#lcAhIdRnM2$gs1Ybp#X_mho9~IkEvlwT4v_t2Jyqm~0f{?g'
     'FwD_84{K!}v>jQ;S@<y)3QpJxJwYIj(uZ|?5R4gySkYwS(sk;2D1S{;ky@e5(4sUJUE9K9*Xh!exUQjHk!<|0ACLQk(YvQgT5&;Kc2REY<0JNPp7$3s=`YTt_V}t*i@mC6GFz1`$hRFS{Tb0*)zqsmqGT4EEuDXyE=F7em`8t7sW43Qh)U6S'
     'PFby|uuh5XK5!D66g%mGh*J@XIj!qdElIwcsuPaD&PVGdw>_-yN0r;L+n{A}$vkiM^)!uYK*{<0vw>4Ao|A2BlS$dV%3P<Is~fye*M&%<12hBSQjgleK36&7T&WP9G~pG;_p}PgDmpz^Pc_av&5aK9StuY?O)%Or3snt5HK@cwt5i=2o`DI{'
     'Lt>YDyKAy1aKBT(bSsgSS&>U6f`yz$CpcPEx>`vVytJF+4CJ;p*QQXvn?ky|3&q@)HCHuyq<ZuY^9L%UQuiJdv-GA!D(%K>h`X&NQ2JEXgt_IeOi(zwG-8V?lo$QWzodf&|3F0~wwTrqv<J*u%1DF~lU8I0f$Cd#tmr4GpL%jK`f&E?d|S^8'
     'TYIgk8$B0Z+ex?9t|jJXq>OytS*Mm(c3iJYOeWD>)q5k#PcVj^0L}Zah4m`7@9FQp4R}5^TD~|u7R$~&8&6Zr@isOSGqfCZ4z{keRu-r3ps8tOL=oVXf!NSf!8GW+#RkLQ^=yK4dRauUD&qTRSo#HCA@%#4;C#@3FQ1ZtUpXA=DtKR25}ld-'
     '3TiE~6tU69`^b+fXrSOQslbhd5G56pigk3$KDzF&@U^YGjBTUEnstZcrAn5y^Q%Pi4#sSM<wI3M@p@V2o8p(novQRA0|@)B7e*)K!s4J37v+;k$X5L4R;XPM>(@&-ZT}Zm@xN@Ix0JH+9JWH3pqN!U^+DwpGeDwJBAACKfn=)H)$}Ad(9yBT'
     '2-xHovYILs2d?QtP*w<R@v&$pVuR7?mvzQhtnJ+dV29nx&)CtcEZeLeA5=52C59CyNgl7+WTnX-xYqADht^Utbf-Y)YCoiLwO$}tbA#)!f@hw9;1vwjRu1Tz8&~J9q|l^OSu49uJ_%`^tBkI6nftmM^4>;IrgZRdM+e<*kNIiM=EXls{prc^'
     '6CYeg2hBslD${T-jqf(b+HDC&CzXw((Zh;Al5lO>P`Tm@qlVm+cZ*7lLl<-gTpflVAtamYzVkDyupJ;I;c$~D+8In;J{Jn#?3<Qj*S+TCHsW{}0Qk0Z@GI|pTl_#f+HKy;29#<tJS!3_o0j|sSAc-zpaqg~L2T?B7<-;caf^4yr^4HtLDl%+'
     '<Tml)YuAOj3vMY7LYw2G5&}~19J}{xj=gq9NW&&c1`MQOL~sHPJYG=k!YS2h+;qeYu2KAy7otvoN82(^Wau(QNtHxBQc{L^bugQuKC3c%VQCyODQNYiItR%oc*vqh;Nb68Pw~D<Ez{1h-2(?3WAS_$x#wmA8#x`NLOCWb33LeO*syJMvgJ(D'
     'T45tDF#1KJx{0OpIaEt*_QqC1+bVKvUt|0auJp_NxmG>3C3wrNyNW2T{$Oy@AJto(*`tuz-5=^elsb}J65id`4@9kt?ayvLn;F>JOt(emyi=wpHhoHjKvyT!GiRDP2^y?jN_HAD3-yBseB!7b20iY!ROl935V{OjZYmxp(F7=40*zv0M1hyu'
     'rs#);2FHMvjoEt7l~7!DmyI_%YfY>-b!USJx`*GPL!-9$>AC@~%qtCgXAi0$wbFx^=^~po_c?@lA~Jf6xqPX>pcajUPU{0!&ZK%3Re8HDGIx<HiaoDII@Rh1IKEyXBFsLZ_BoXyI7gei$ez7<!$l#gN9#Apl(9^e7BL3Aq_dYU?ATwgJ<OwV'
     'eVe#SbEH!ZE+k`Xfqc^Z7QQJ4pb>u+UGa^u?$_g=A0TcByE)K7Oio5uA_1lRtBQUcIT?EuEd+tA-ZGKqH&5)M8cL;0vG+Yc56%wZC7;#c9mkC?P2!f9)9fYPG^M4vKh>)5GS{jvS0`(zGd04`v^`|^+6G)5lgnUytMvoFwv*eQ6{fGat&(DQ'
     'YdIG#k(#bbY3OZ?7<{64>4LZjU;+2lQovXcqNfm|4G+b^olhp!41k&S8FQLnYp=yJ&qsJMva4k{#dmQ_un|rB;J?3>zqn^)*@__}8yQQ@)?oZ4h7nARpTnuE2rdAdv6WD)L3vuf5c{pNeRB&<*RjH0vy_X3n=)$np)DTSF-v--+R2-A6mh+9'
     '2Bm7zZoD&zYRZ(|iN#u3GgbNz`<m4nx{g6a_ohRb(X#Yfz!z`@+VT#ItVH6Eh1^1n<ps><8tU2e?{P?3anF$VMdpRo@fSL-u5RVz$C3+sa(4E1q^dvam$c-vS7jpHJ~7f%vBpYNYdXuXeZv`h2l<Vc0lOYP9UTvLiB$3{0!>1Mbw19a7acz5'
     'W;-=U#v-r8plQhC=rnP5tLu7nmZC$?8Uc`71d9JqUmlC@8?&E6E-fVy&5p%h<Q`mn+|p9o_YtXb)_iy*bCNpvd+pNmrRzq5*Wgo9Xr$aEjzcW=3nLhEBNz`NqCD}SBntmE9l(oiWWc3=cn>tG2%Gxt6d8w2kXCn>x?~G_Rx!OMtp}V3M~O7H'
     'R29EcKAVQ>E*|LMecfb%$3nX~cMe<!Q{dPASI6haXR6Or+fvxQsNl);VDRH3Ao42Y*X_O4TD{zA$1!Ub)_&-G!sVK@H{YtOm!*8&Df3JSxm=J*(aII4R&%dW2=zFcCP%Z&F`VncpfrGc92em{9NHal$F~tpYrW~)`nQ^rSf()bY6=$|o55-w'
     'T+RFV7_r}nsj}*CU&htyptcKCEmhd#+m3UW1+D7a>TA#2Tdh6VT%gWrkm~6I%g(ewDuh-8`Hb0@e&NhG6xqA^?ODDa`!8>wnrATl!*$>{5h1z&e%d&0vyZw$el3M@_6CLhDQr}Ycw<sddqXi-zoxkD&uB7+Tl7JjnWdeESDj*!E<1==X$e6='
     'e6tF(tL``4>ZZKvu;(L+y?bh&s2U4WI1NxM4Qj*sgsKfn?MgJ`bLMx?Ue_hMxVL#p#+&H=MrR(m=<qD~{&~F@Fi}nE>uWgW_s`9i*fCFwR0pVf29uyK{^xqt5?j+iqNP+Rh)V0kuwv_yvPV^0)^d7vy8}b>3D*F`R?@#DB*-UY8T|GmZexn!'
     'RceQ>T&$?F3hBbQk-UIpe~v@9g~H~9j1L^B1&r+kN6HUbEx4C1#EpUyVm5%Cl+ZDgpk>Oz^R?~?q@b#_m?jiSl)u*^;ka{kF?VkFDqSWf5RLac7I$fcVZDYg+@Q|u+v*H1{pjdKB&2NgsFvV#rE`p(XvA(xD!lCm(OboO1W--Y!Lh^k>GVto'
     'rwj9gp$?F%X8zJHbP46r)!Mpp54Py37S}{f3r*BtC}F&Jxl}$bcFXvZGDyDBMSTK|y3ouZnwtPn?=jp1!?>0$fpP0v->tqx2WYKDO5G?+0QTM!=N_&k<XfLER7;+W?kjrhR7Q88U~l81Jo=7B5&aQKW6n_#j_c<uHw8tP)Y7_`HAr6Ng_0vm'
     '9dcySm6cte)UjZa-8uHcbfphw;XyYYGU2OT!#pcfL`u+6eC9>)NyH|?LZHu$*Wi{kY-C`?^0J8D(v4vjj#D{=XfLzCg=2l#(5ZegF^=4~R8`9&MUVgG88b$<<kEN5`Xx<1N*=x`mcKQzfp>`go9MY=yo1$xN4I60Kj!`MtGCU?2`a9vLwE_j'
     'QZ5QoE2jY$Fz<pBdTVI&xmqPufp)j0*ipSu)k-PE+ah)MYFWxcEmv)6#kIsqAqz{eXTny3qgQ>{QcsRvv7F=7-L8ZKzZAr7-xP{-9(+MvQmAHN3yD58!A&S3!a8gQK5_3_-X3QaNZ=~&d-SG1c=dC?)h2eO`e5&FT9nR2*V9F&atLPA`LyJm'
     'HckWrFNVOkU&K4#^A@bDfG6+k{n5wsev_xwoIowXZ)1?by@$XM>Xjp?F~nfr><)JJC&Hd*B987kdG`L|`vz?Pf{=tQ`2G1}pO9l;XHSP)J=cfTpa7<jjYrsYfxnIqGBP)@Hb<nOfp4oWCzfRO`WoQVmXMaltks$>w$ATmmYI}<y<K^zhA!9W'
     'pkAv<#oD%WYjQ3i8CUE&_%X!6$ocejaPb(XXnxD)5p>MU&?8S463P+N=Ubcs!P%`VEQCB4J(bjiVSMrI58YvPgSXE5VdCCVq^~(X&lZ_u&e4`>7Sp-ELeGTa@)B);ux_2ukg8!URfwQd;G)_)^tM=2&^PPB|6*5(*<d#Ug-yK3*O1D7??!P!'
     '4&en}gxm@vWLo><$G<j3?lgMeZhbXEbSmG+u#+zF#Y%*`hudabi)(9K<Rc}V#~Yek0Z}*ARIoNly3eOB^M+tN6{LhwpsmiPkw~kyzj&A8_mgnF;I(ZvS)QJa{`KS8KssdeA|1=*Z&@#cy|q_1)naaik<DiqN-eI1>b-&mJ-Xcf$#gn2wbmSa'
     '2Y7zX)*(TsfB(<_ek921CWx6)1-Wzz|0AQ0?ifB@?0!XC7#1$%$xDt`YeH_=iss{>8nZH_(n$&6-@2~GlP4tvY3#&$%vYaDZ7Y{8YJXizu2f+BH7bQO9m^y1*$Tb?c%6X3n4#VX58X!T0j}0^xpRa~gM6X#gnvasuyXDOU+|9-R|}#8S2rfA'
     'M9T+A{$)o<zPOI}ev7}j5s*AGDbZBjFIhQv$@2QR+A<7k3wLSZxKp=xUQxyGCZS^4rl4)b<opO$B19n3CN$F1Igl=T+&><?<M2D+$xGcodjHJ%_6PIr5q<mg2wk1NkM(oYcRdmHp+b1}JYCLfnZ!sRN$P!1qXfeDNks2?vN~N?@BH|6|NH`f'
     '(l;bT_2eoEhI{mXEmrj8KM8v%N0U{0)vH+BxNqEOc~yp-8*zAWkZdiNC>6__hf~ko0l8Fx>WRQ?eQ@;Qr~csFmF)<MdUgJeTSd<yKW=Dgw2v=B867{OVj0D7nz5gh{X{Uvo3y9U@WosgZLbiFOSfNkT1gfs8Vzu~tcBTJUa-W=PIx{O^`+dC'
     '>e0x5`)FH{%f41)*YwRToRw|puzojePdIPzXav3|4t_vx1$P1y#G=2rH9A{T!)-F7Er3ZcUV2L7-WS{(H}sHeQwNHcd^2YMrgh0fCZYhJy(0zi&rppsF=^WD_qb$+K*$D#a`Ujw9d*3h-K$a9mevQgAR4b`qH2F3kzSgtvoE8}C2O+kx8T$}'
     '2~PWhI9$|_H4aQSjMcb6J!cgnH(okyOrp{`2jF0Ps0JoW0+Xy`jOc!&=8Iu-0q2e5bF@ynL{9)1ZaUfgsv};P;)c_Q=F5ClDyve8^!inK<B|hOpMf8ej|4Z$odH+ba+Y4X@j!lg+G?rK_AIyV7gZ}<Bsxx!Gx?2=F!&#yqxXu~*;O2O(APVT'
     'lWpbOv>m7t%BYhIc8zCrQwtYB^tb)~duWp%2mSMwlKh^vNSQhK7NYwGV_0hpKlkXu4MmTWedR-ZJpJ*>I1l-p_8W{-``lR^TV~G-&kt}Q9$gE#YwBUgL7+w1S+1p5xJ}EuPo%NXLyv%t|M1(k7OSfsioK(q&lhAXNP%Y-C~ox@Otr%q_xQ9>'
     'sme1epT$0;n1wkMcY`f`NKcMW`{zUD8PWAqoM!UPRH$1m>cRO9wGs;ma;_3A_#QVj1wAgTTYEM$buUoJ<&yoO^z%OjZ?OIObi9~KN;VQO4xT6cG)RNHEW6DX;`-wNLAvj$v|`c)a@dfmx|3;5612W4=EbD_)VMiZY(he9jP@c$Ockk4kx>Oy'
     '3PFd988|&WX-G|o4pdY;hqj8RpKJI?P}pj{a7zs?Z_>hPLgke=anqDGG{bD~-J?Sej!#GL&(4nr2zP25-HU_an{5e{c>kf#RlCA3ipC9fE_|cv!I;qeJG5KjnliQ`96HiU<h&WcX>q7}!JUohmv2LJD>@TZb?)-x4eC)b4f!AQxg#7C0K>J@'
     'yyn+ur~Mk}VM(X`Pow@R%Tu8jw<O(-#_k;`R_@0l$>tEvh%?#y|E54KYy')),
    'backend/app/engine/emc/ember_lines.py': ('c05ce0b9bdc00d53', False,
    ('c-o~|ZFAek5&n)}ae+S=NMKm9lZgj0<B@GD)<mXUlXjZnaF8Q$6fpt;1OQE{syh7<{e}G{eRl8gMp8{WrEQrw-0k~5yL);h=5leP(&(wo^QS7kj#Kqitrz$=S4EiMvGns>>yh<H{QF=3#9uLd|9bc_JP)6pJp2CS^yIW&cP4M2eEa-`iw$qW'
     '&!@s35((QA!zixeEEVU0*sf$Hs+AI1&P$7xjMGwNOI|EhSz@&mbG6J0C8{ivx1yAB<Xg6_>4`$gsMN0>mo=Tdh!?69@|wtL4vEB<=O+zOU;L64H*tC`vb13(vQ5=+ufQ`B3z<d<XjSrtD2jEqR%zu~WhRtdtVCRjEeK&JpG_A^;DoqQc@-Ef'
     'zNl2N<%sn2@4pl4INenGQQLI^Rz5V)2KEHh6{Cyu$*;n(N4Cop$0{w=4hv)3^{v-gwGt9WNtKF-c`CrCxUDtugiIhJ+ZOs&WN3(*X0S#f=>#u<r*Byk>{`Z&q8(jFM{}6Ij3dQ#C^8^*r7cqm=O0h~av_ua3B^kN_GzDh>x+v@tl_u05|K(&'
     '1=e6J(_2x+Yo%kriYu|o5;zj(rkx#=vJ-vL%2<^uSz^;let{H8e51rTU&ZMT{&!0LX4qfS&oN2sflXFI4>@NNVgoz5fhEK$CUtIw=<-|^+4@)zIPk%yP@y^G3HV7ihH*hIiN7eppC-18O`1}i!Ac0;tx@0y9ISa$SnK%0JCP@H0fAHUr*<HI'
     '6k>}_MYc&J>#TQhA&VmB&@AKYR928rIGQg+ek{@rImBa1i!6or7nKKVZ{d~nwvF#vTd|THnQ^7h#A$@E11HxLh$w04T^v4JY=u)2G8?60E@LuR8B-b{m?$}o1Cg*6n>7rV8xk@MMZC_lf?@$-DJgMF%Q9;e8};|UCGlLJjbx?hO?{G{^_yH)'
     'D{QM@e88iAQQhWbe6#*WCJBXrCoW+^Ph2rx$izc>{k~BUyO98P%Wnk~Omj<<f&+aGi9R5)CfQ~%ZKnSZc9)3AFQ@f^Ziv#6uuL8};rF(h<L@rUldF%vLW7IXLr+ZJU5tcygv|b32IBnNlT*t&zqlNRqqFxzF%Wh?A8qU7r_13OFHXfDd>%1!'
     'tVyx$O6hQHFpB)mK?V;qh;~4;Bpgq#RT=a#sUHzmIDU8bfkbo?l{yT8mlvbq7;(lAqt~t#zW#N>(!LO13w>aEGHbt|&MeD{)RO%l0ydp!9@6*02*SJK$&VZgl;}br1b;y$X*4r<7t{!6&Iw2E0iEmBy23wHVz#MHQ4VRMTPVbHN`CbB#c=&?'
     'jFnWbmD6~|h0F`oqf)d0<<RN&(QPEYf)B=jxr{3<GICHZl?EuPEQL%Un=XP>CGsLe<%7WqUn04d*IXPp8*@TaR+e^_l`II1Q?+GHm?4=m4C6Ge!q6d@@<eM*EfampO|A;Z^_#71I+&@^-*sDp;A?2by8wIvMu;O%*Tew%<);xqjF!IkgxckC'
     'aclOK#iITeU-LH#X`3B8&$6Ty2`c=oRNkxR&i5YGTht)X5w<~18>JCoT9<V4tbtsc(Ax%y<d#BSM@pe|;p~F0PyDIGzp7(^J`%D)8CkM2j;ZAl5J(N|m&+Hn+iZ=2uRE^BajK*JV)S<SSA;r@NWz*|PA}VCt~Y+UlDQIJ4NMZWHsD~CG3wlB'
     'nQYXsDBy{uP4>TwcV89vY|z0Se&`1xG`KSq@7<1oH)KmPHHk_B4F)yx2$g`t(iXqG8-5)2;LOL)mp?wfGdu4ex5lA75EKP|m}HBazR-I8cgMaMjfWp6;$k$p>f@vn?@ZL__+U*qDoh+vVti3iC@WWdKD+z`Q#!A_&L3CU)-jl~uSVj{)#&{4'
     ';?1OC<BGRe;?sw>XOp2A4=0A{K<yUE2F;V-5u#nJCF-n@cn`2;soSl4N_1$L6<d76Uh$5SW5EeS!nn*FQ?0AQ(So|u;PhnHwVCv*Y<>%rbFeW^D~HOePd|{luG<eOjc=51PUETZ@Nx))8Kid*I{;?<?d1KnI+pjGyLH{2M)9JW^|JU*TgDEW'
     '^o0qv8W<jIs9@hyx#=XjCkUUoN>OiT`drFSznh<g9sBYdvv>R{&Octg?+2d_^msRTCC)}~Nr}NL$Z}|Nx0m50L_sM_^{p`G;k@Ol792A&DPrxdwH5)o5c1DA%O&vFknBT@kNQj5>}YUs0Y~)KStc1$qcvq9`1t9}*wj2fo831RwS@bq7zLu+'
     'NH@N$C#j(6ou<@}fnXX?NWt2SY_HGW{LD_LmTTI0p5Ki%joGZJcawTnOB)6#z)3{)co`Sew8^qNHhn5LsDWFVR*dEAA9OI#2*p7G+@Y3U<I`Tr?g`=SrpD0l65O||1BvM|=rxpg49;vFpTeAB!{t{Iy-H#-o{`_3K1qX_ORdTy@#O#f@R&j!'
     'S2G>&&#Wc8uNelyZ0YoBs_FR6Q@jfix!o$vzQVhpYpJDu$BpCt-|sXrd@+RZjXHFHQ7oQ6b2<f3llH`81m<J61spdxd9k~<O`Od)aT3wSW5LFN)kTkhd;Y$Nrb}vOc#RD_w|M>Gys7INCDt)cQ1e>w;MI;l8r34*Hw;X)fwA;iuF_||kijO9'
     'Ay^_U=nIibi7EQA?drDMKvY1KYhRr4)CM89t9Y>zRhA)IstVnxaUx%W&=E6yI?Z&umc>o!YHBP&w<W1V8<U*}CIgb)XIc~ibzNhV`fMAvdA)AcT}eqdCKAc)Fd-P3yN)yBO5q=L5l$yS6KZYs>|{>RohbS<ub#>436yR#uE}!__-)B-GS#DR'
     'J+}7Cl4c$iS>D&86SXwuKBN>Uw2i(_54c7OZNs`8q%b2+@EWuvqaLP}N6C>Q3&^tMqWxaQy+>f2H70)0Xago6>?@&Tj8}g~_9n2IC%$BuS+lt7<^#5T<bu@YUhZrfpq|dmbTys~KTPA@td@%E*h(Q2Q9U43%gGRM#Y^5Z99@0-=^cdxJ?Y^;'
     'G#6SApL%~W`qV3Ve>QmjSC7*;Y_)r-^=-`3zh!d{jM+-<wGCg}=QXW3wRrgFcJa{wfWfr>HPJC(GxMP*HhGnGYw2F$MAP@3M^oK3U<a?8@>$<xOs6=(E!<4EL9-do)0d--;)1e(e0G!+NKlv8kYJpp7Ofqi0jCV6TXUmWW9ZTh$y~e3OkXaw'
     'HEL;YOF7pzIbe^6&^V<om(Kr2hWO2Euio~q8(Dz<tnP~uUrO-E1KZp+D6CT^X!-9nXKMBAdJ*sMcr_47mfi5Z<UI|6(4h0KRm#+t&OHZRLEdXS+r|)`lhcNMuL+qE6DkJXtrbHd4@nPI1YHjJG%5=Y>ncN6#c<VqQvl*!Sx1l=DtVds4;mW<'
     ';-odx$-Y$}(FuDr=0*n;dxpX5rW5Mz=-Pm^njLOw6o25oR*f~%dCV2KX^ShgF-=@Iw`O&$9Nx=O(Qfurh=CY&5Zp(jZ3q9gtQ>m7Gm^VkFHCwi1%sa3Ymoi!Aj?%6>ey&*fO?RJ0|#}~IA_YLQ|3`o(zpLGj=A=)%O=Mkr5&;f!DJtsAwaAv'
     'qL0o$3dux98yfeT-n5mk$|ADPwA;)!u4!A_>8|a7i8=taq(Y)w=9dFD(QNvp$0eA}_9r7^_g{>#v^)3jwf5AT!8mm$Y8<&EhJNcyl-obD3ae%YIA{t@RJvKK0)gR>Ty9@5NZjBi!&dX;?Cm`CB?QlN6&+pz%nK!NdaKl}4EFosrUxcT56#u2'
     '?Tmf!%|M(UZsNq%8xZ|nQ|+tC4HG7tJtTcVOYA<vlJevMtJL_wviQhcl}1iaAot*)kqXTb)%M`%?FSQQWcjm{LA5EW2PEq^PK@$<>hb)}Vd0wYZ~>!;A^%5lNCRo`$Jgnyxh>~ko-FwH9`xI;m5j_CBQ}(j;u%GLPQN9aXVI<oK!)7$WUuHR'
     'mTs8C@E*XbO!zNj)b^x<mObd~1Jdz!tHuxRk~*=nuYdnkF3Zx|%e(&oLjHjW')),
    'backend/app/engine/emc/ember_live.py': ('f26d5070b561e674', False,
    ('c-pmE{c_vJ5&xf0afPQ9kidv!J55VRnJTfIX5u)WP-&dua99X9k{IDDI6xFf!%iQfPuM5ve%t|fB&4KG>S-eoIPC82{`T|mL|n(ojV#lT;=2Awmg}sPAITzt|6j{ynP;~$s&|tolPBWe|N1BVPh5WU`Q>-Z*UM+8&ptUlJ3TY^{i|0`Up)U)'
     '01LiY{_RY7mq@`2#buhcSyhVHQ&E*tAW5O5QgAO6sZ6p|rlQEou9f0?r>~-k=XowA@$~3@;n!Uwr=qOHbyMBQCdA7muaX<Of;|P%WRh&+tc1OkQVAipo46HmDXN;pqKBediMC4Polx;k2~~+z+z4OQo2<NJEqsCNLK5NY3`C7fwUv#CwZK6r'
     'fK0nV*=}Vim>ZB~MJ81vBcRVxgcITX+itRCLocH>TB%x5#5eptk!<1hR3vek=2A_zn<|$FFS8U1-rI?5DH<84QxFdSX60JsRdu6?x_I%iSsda<w^<8s1AX8GT4}eH=32lq&@#N7wIWlX&r(jv6t92>{X^NZGL?5d`(BSADm`vGka$XR_(gzp'
     'k~q&{GusVlNt?Y8n;0HcMV-qQp5e=62;Q5@)@7V4lw%F1I96X=whF29@?Lya#dX!KH*F|#8N<80Y)7(Hwd`Sl0<@J_SCP29mCcR>M{#4Z>dJ)HIM#f5AVgWU8&a0)K^+4Yk_z^+1xYp%5HOisWd*K^*MKH4vtx4~HhA5^w&T{4Z#8J?Lva>N'
     '=@EOXv$}4wL>j~tRUyk3g_m0`1uR^(fLKFq0)C=o8nU)!o-1~Z-fDDnlmu~LGA+KMohAaGovfOw5X<GNYr!>_OOX|I)u6+Hf?`yon(&%-SChW@`Kv4e8@<UC{P$ZjNt}mbCV%Q=naEIFb%2e@M6WKpq6UlsC~Hj(Ts>l?L=e6V)xlhX0M^K{'
     ')seMKzxeiZVE)ys%h}O-1p(pqEV4p_d50pzWHNhq@ir7+Uc8%$b8xm$JQIiio{$Ffs$7$+%b3jEdn=n{Q*8ml<qjWZtvd8@?VOX#x8HvM<zGQ*ua|EwW>>)T&!ISb;j#liH>8Mj3~XVI4x^w(Dal>4h67h9WUi!*Y4#%F4<RL15K&fDBmQ_Q'
     'es7#En9MGIT>fzJBgk>@)p4h!Hx=GHx(J2WHjr!Z&J|tYovtbA2L7cLam@?hFZ_nkR02D^^$lN&x@)~XF+vjoC*Q-Mf~)aSFquqJxk9h=>$qvB5I-R^DDcTCgsV0XPd~$3Q}STIEDHl#C(18fMhtH7%s9uL?+E1hVk1#>q4zsSP79H(1YU^q'
     '^Feaf<;uI)OQW@HNwARC27BauZ?-c>ITw3RZ^Fu5elit03w3o{(OyEa${Gb*G(Iz5<y8!VoQt;*uW74g9hGU^H1V$A@mNwCVs}?#C`1fqWs-MfZSC%VN6vqb#6@WmAO%i?sXhitilI8TLSp3KOyngd(Fx}d2p(ycBG3dFKE-sR(@ic{t*AQK'
     'p=RJFLEw8k0JNp(%DRB9<8s)@iPCpCM^U^B39>Qkb;9|xLi5l<<706{w8c$XZOh)`s?8uEo(l*VcX85+KL|gGZmS%veHze`><*rT!nY_8JS74?6bDI^-6bK}A}-C^IcgK5`gFms!803Mu7P}5KxPEGUkBm9hU7A|krnNfn1XbVEvz!ETkh~u'
     'wX)V|I;a2kZiLmw81^0lm;d~ekHg@xx`ebs@d8o|CUgQDV4<imC-x<XRjX)F+I0z_kg^e^*%p0{>o1a`$Wj1_p@NtusOc&O_E3T*=$V0&$(x$nwOmosXjtSP0t7UIfVM1v0925vRaQb(=#!b*ywwdO5!NG6(3D#MVzphWuJHYT(4!y%x7pRw'
     'C$|M-VD<>ar{|PF3?UaMub~!_HcYCUA>u)lSgohvRG3b)J1a0i#9M?A$EzFbCW-Yq+;buZrr|k~SoB7{+Mths%WWwfmc}dVxRkk2kgVu;5$PCWww~c__z#vqSZ9~~{6w)+zJ%(Ed<vX?6Q`8uC=e*ic)j*ZScn^lk_s${!4`k9Sz8jHW9|K('
     '71v=fm@nuDx_ylz(3am_e0MdQ_9Yy~T!o3`41kL<92feWi>w?JFnRwJGHlSltaorE3Sm0WeUca#`QTtGAW2At#C4zp;zm$tKq~U@y&JiMlm{<(Wn5qm?eh#6(W@|J0^J;~P5A`UOTAxKm_o0bP6h#{Qq(jogrM|0$VW3zI69bJzMWmZUy>>g'
     'OKSe-wa|qit9z=2=4t`G7O~^4gb?<I?XX%Pn|ZidBOqP}`@q3#*8*S@$QVkPhN1@=MbM$KATXp1nn=KI_0v_3b*F4wu!|DDmC#<lxwu-sx_o`{{hO;<5MfRN3C{^yDS}t~Hj#veE>E!tqmV~3*tAH7C9DHFl#tGcnu&gMND}g{&YHebgHjp9'
     'PFlh((M0E5E-^$bmp;V275gUDC6>REsMEgcoe#lv5fVR+yB2PNRD|)HE?7JG6Uq6<+6cu5A0T272lx9RaOn_tO$wRmORQ1QH*yFHKCPi%xAk!iCK+Tyi<Z^Ow}m;N4+*=8*W_pP&V~N%Tdo9x-H~hb0!<xcI)pgS`FHbaD4s74xOJ+-4uY;Z'
     '-)Oeq;{$)bK=it=G!Vq5)QQZ=GIT{nR*T)o0%PQT2HvnIL9^bIzIyxW^8Mv(Ka}@&j2qhR3IkTVak-{OFz^CQ@f0b1Y(QQFeZdeuY9gbM0~P$#WzsCkt1i`-Y7<iq>zN@h&4)I&#EmsEbSM7vLy%CE(*k4O@E<TX6b-4BXDFHI6yq+`&HdC$'
     'Iz!MNR!LdvCDaMBSumxItzN1)OKnTSYBJuQ-SIDV1HE<A?t16!XdjgPC=(B;)47k}M3n?71~pVyKvwn1$qI06*Qk4ln=G-L8dzeWoQ@J<<bHN8xXojNPsGz-`47a0-lmr)PSeAvROt4i+T;nzh?W~<gdBN_RZ1Z~g<hFb9j>(V--zR)gUz$M'
     '1zOK90yGJE7FR$1EyM4Y3I(7xpS}RE?xln>0$PBbmb8ws?de0MThYuoNG}#6qJzDDFmsMRnA<r)AbLz1pvpT!W`SerA;!3Ig;u(&O!UFBuXZYgz9!+=im%R}>PCKQw*DJf+YBk)F<Y-#8qTp+joE42mj61L$f+Q$CqwPXKH9t9!qNUWqeH(b'
     'rB2<cQBjVn%F0NOQqS#HSa$;%0u;j$PegqTu54|t?P;{D6^@$>qFxS=lmMVdi`JA4+6t)Wtkwam*Q&XJDg+Bkn%wDrw#^DjL)6$AhizkQJZZ{_wvDk#p^DWF7Viym`YOX8yhLYq&~_2nUiTiwId(4{GY$ixlUv^Zw@C!pv9?E9{y$O-me($q'
     '*6cvLv`-QR|C1!#1XnkqxO1hUlEWWdnu+<XNxOU#snWfcsakT|{knz}lQUvGCf!gl*%cQz+UG?;^>z`0ZLL_yBX8GdR{*ip3W<kK_zT_hYTPYCv2C)pm8D2=Cc+MclM{lxGiwKb+xEvHRg>bx80zF^#~q^W0|l1g*Hl*P;v#}uxLw+fF#tYr'
     'ibNitVFQJHc<0BMSn@vnVYTB<8spaEfI<aOEKEmoL=!3z63@Fg^F{sYeyY_bJZRPZ@rG)<$skb0X4s`@#?Plpd<)N}D6V+a-bQo=KwYP&XYboeK-o)EFKU#-ehOCfDNMhdnvQr}7;PbKVVXdzIF})h<EZsRIt3>B>qtRGw=B#slfqzl)VANB'
     'sFQvOicWPx6W^0ioM1D3qC4o5lf4yTy<<-T{ac-rHls=W$0J?i1mo%c!Wf1RE7}-OGN^5>iecn~#wZQ+-CS?*Nw0#YZL{0aQXTdGYVP4+)LY<;un<qh*#S(4=c0Hd4BDmgFeJz&&c#_652f*@8s%OAmjF|y&X<S=xTNtBHtBJeEBJl7x8h2_'
     '!-sWEI(7^DqxeC?V6Akr^DqG-tq?7ck$_{5UX8@`fT+;Cj%DXD5oT9&rl&W7(-%AmbLPowY|R^7I98&U@~-uLHB2uWOzBE;A!Jld!yvQ~D4I-2xYmXxh0|RELdf$oOP3HS+z8zQQ&Q*8l%@7iE!KL#4k!{7oMS*OR3xc66LJssFyB!HTR{?V'
     'wvOzv<c2@<>DeOc07s1<K(wM;XVZlP=Dw4n41`MpoFk2)*tBQ{niwJJg<zyHo8uD({BKp@Vzs4u#WOk{4HsZveMLtWQ||ggtwa4NfwDHk$`t!EGk6_0onA^~KuUpxbRpv=&%iXg&%hd&0;`^#=5eCqE(K2>gL9=w!0eAVc=|O%t8)EmJ`6x8'
     'Xg~Am;8yA>77Y~jnPRS!aDuC|QXe7HyP7Y31b{AA$}MZe0nWw*K<w&|`+Pd<dn6WtfF7yThbtUR$`XnJPb=Lget4Ueub1|pRT$m&6Hopb>}{}ajv}wW(QX@xjqz1|2{!|DTc<8S(Z*_On~MR&G5D!+p<I1V^Vi1+4KHY*j%AZymvah;OP^v~'
     'TGJnsWR7xAfjWV|6kgFK2P4rghFAt>)(%z5<KsrhaYj636FO+=ufvgn5NU?^84I$3sc;yE_w!TW$^Zh1f^iVw51?WYwBVbvJw7rxjZQ-wcUBxnpQ;)Y%em-!u*?pRRny;~S{oHkmDD2z%T<4VN#izbJGH}ek;sQQK4(+|VET9?!%{po837vL'
     'W{nl1Rp#joiZZ~<FNryu0S!YZoQUJVOvZ<@8`E^8h1XN~p>*tzfU$zKYCDK&xuWyD;gc)=aS$7irz?8Yc>OcuMz<Xxe1`pIOJgqw`PYwmp7tw4;h}*R(;=KPl^%;YT?aS?Mv8$nm-FFJOk1vCbAmVHJKwBgT=I4B+YN=#K!~8q8U*TZr0lB2'
     'E%$KZdQh`G@-0<JQy24r5>4x!@0oo55NJamGFe|4RAuneKr*9>eWxPv733$Jq=7fq{CydsdjKd7Y50J#OE!G^Mqjm=ucc1ZFGy-8j1YG)q!T^hHx4}Eo=#PZ(J71*)9lfJR_|zL8XFgwY!%upLoDV8H|T8#c3fWXhM_Xp?kK1XpIHu{9NL!4'
     'I52Q9!Gf5-2IDV&6n+ZxunOr=NtXc!VS32yr~6UGXxSab4Er6~Y!1Td84GO|+mNH(@-UH?nvi7g79&SrZchzNxtt1lh_U5E?AB<e|8OtkHb56n!q;dmE1?j5#MGS_^J(<G$J4$Hk5$>%^&Q}Mcngt!c#lD^?^@b~ULhO|axg<2#W@{!Irs$;'
     '=aw{B5D+1ZMtBh{=Fb<u*i{UA%}nK(pLHH=ZebC=4n=2J8zRU#6lc(TJQE)r`As(&*#f8-cM!LZ#C=VH2mH1BU0U#<I>-`C4MbRj2psMWG~IOpJnxX(<BL8Mr(AqE0Ym1tnD`+Xe-ih&XrX;eW5kh{{Oszxi+9U6-_B+zV2BStJb3u!#aD0f'
     ';bg={{{id~F>3')),
    'backend/app/engine/emc/ember_manager.py': ('51adb9b7f5eadc17', False,
    ('c-oCu|8Cnx68@i0F`)m5bYN*Yy*90kJDgH8hFV!NEG11Z2#7Vgl2}tqmb;3q1_ACN?g{%O{brVwWy2_H*b+HAJNxbY_-1@Uw<^2SCO=hmeX7l>F#1$)GW^}@Cfz8bR=SDneQ*+-&>#Q*AATvhdY#;)Z_<~8m#+qAgR@TFTU>ng&#%AhL*a+?'
     '-5G@m8wn#y^1>CBp*KTX7G-H8YN{PRRjC_iNtvA7TGLPC$%Ja<))8Hgu9F*Cn2g^gv7EkuO0KiQ!W1?&n#BHv+P|>W^MK3ZlLp#I?D5r{whqhH&d_peGKOLMhZFsUU)XcJ6_&D6SxdK7b!T~b6Vuoc<nwx6nEMwNAX<-5&zk%6)7hz&r6Wi6'
     'X;-+lht?i!)JEgBJGHk|7&*MG9N!;Lwvww9@I#|jNmY~U#y++0rD7hNfP>LnSJhN4N%@_wQMo3?{`6KzIr^_|s(h`U+T*QkZAg{TRMirmg73avtz8SO%t@_OVIom#&0~>VvC&ZrWVeRMtt+cJw%U?a`y)^u$QrgRtu-#XgM^k<BM-5Jm(~Dn'
     'DmW#(lcV{$*c6WKuw&pvqyQ29LlS35tESr4X^|tvu6{s*3AWUS?_c5@IGcUltJT(ORzQy9Yugynt|Qu1jVa8kA5n%gOP#uIuPs&v&^LwIIwVKC9ti>>Tc&kWWV%y^Ct<RFBy_4-X-B;Q-VL1BKX2jlZA^uvBn4Ny<B$(wN;#=M1S-AV?&Du='
     '1-PxiqFNqH?odllbU3Um>CW4&i)>B$K3glZ(ud4I@W|suAQ&*#ff(`EWo1_6DozG~L#Uc+BPu>g;10Xr+*T#&PrBLfIHp6Ij^8YP;Vsj7!o@g!GlO5}+E{(xy6v@Jd5x7g5Tj|j+#(=4O{v(_Rl{iq-zcfk!0WhujTm+7Gl8JWh!)$r)U6Jf'
     'EAC1?_7xrHPN!UB-A;Z^k#%XVKn}HPtWH~<bh9npgQeDhFPHdnd3V-4A6$815X=`hqeXK0OFF(lyhG1^VQ_gfdwbmq!eBhTNZzND*#eT!;WQl5x8Fn*&hhZ_n=j&`6WSV15XEr0=*m3;s6ikal!D{u+Bvv`Q>YDFWsuC7<D$b|k#XMVZ1W*<'
     '2Q8G-EBX;hz|0N%{a}(@ra#YaF6M$tiUokeYk2@XsT-Co<bfq9ArbJmXsFsN;2ZC4S+VHKKT^GQ;g=wJKVBT2HJ`8wCoJz;T=SbR8-Bk@Mi=AhrKtF7T%nA3<^Akka>H_k{8OB>SyNf7bD?|I@SgVe3zO@6+G*oFm09pP4hZPcPrJo~INGvQ'
     '4O#?KqF@|fC9LrMprr;7(<kX~VKTem6}X6fj2vSjw=<T?H{P#C)3+m$WMw6Q_h3Hu>QgxL#b}av_n_#R^LYR3o7qp?cPFF8k&z>gS0z{M9=?W3lFr^P(kuA-jGp^Bp~3gVvu}sO37-F%wGC<2lm(K_YRjD#8H6LUYFjcdJ1~Ur3`i^!1cB#V'
     '>2_^B^d415e<+s=!*GTk!U0eQv{U1Nx~Vdp5ldtDWe2LocmO=wq`u#rlHAk3owtk&nuJrf{D})&sw+Q4!0{=s+H*OS`7yO<$DlxOSR^V}wFAz63{-(=&c_$vl+k5G)6rD|pB<HS)HRuQoRJMu+Yueg2Q$tgy(2oV^}nh40hI7jOphkBDMMH^'
     'Tm5X@*ax0)tu9L*7P!53t=q>^1`Tl*W)CE@z5|zZJkU-aK2C&2V_T~3HVckYFWvA!xgQGSJ_6O0M*)wcO%N-Z+%o(`B_;5Pb|iMlm<sVZKbpH>!3k>#$*~*?99|5CJ}&>^XcpN<W5CEolIta<nQEFs=c#hNQm?piHhuc)-?+0I9%`x4OjYzy'
     '3V&%5cG7CuYlf5;nG<WU`d|&IGU7t)E~ouS%N-MK1rvtvv}<%s_K+VxhH^P(5|sKO8VBN1)(;Czt&)pRpttNB98gLZGu5t#z%K=(^g)hI#Be`8!rSvhrVMBst|cC6alf`T#>YLe??*P|f>*^M@k6`e0ab<pSdzBSicyFEw=EhkGlh4BAL+Ou'
     '#pLH7p8zOp<Hu~A_vpGAwD?AGwp{i4Jd%9=^3)f{V0#;N-#d#q+`TMD$LNK;9Lm<Se*d`!-zgr;LROW7IfMHTe*Vqv#l;aH`+N;N^?vtp6aw#lTl}uO`yJxf|1kI{VErW^=eL1eKr|m1<WTm#qry=Z|Do^@4d-^`jejhpeh|okoZWxUhaQkz'
     '%wj&|m*7vlCwct')),
    'backend/app/engine/emc/ember_share.py': ('cdf63c63174308a9', False,
    ('c-pmE>u%dd7XGiNm}P#LY#GLO(`=zs0i3nc1nW3K<g^V0LKul7i4jF=Ig}->A)pVj&#({HC)w|u8B(Mq$3fdQ5?kcVoH=tY-?@w)iJ=_LR2n^zi^UU_PU2KOQS%Z04^=+UQ<<w^v1vVOJrckF=QsQl-M25h9|o@m=cng?KRr7=E8n{}mye%*'
     '_k$<8wDd%aY*EBnDyFe6vV0@PSuUiQ%h42jh+--WF_l`RS*m<7+=!Ljh-{1jC6aig(vcEc<+myiT8`r|QIRVdX;Ea6+*BKAAty3UbzzoDeE9AZOSR@fki35L>gJP>X(W0o)oLAx8_XQ$*$gBn@vYKggwaIt>`|5$xf~VR@TiM8Nm}_b^@Yy%'
     '4-mx>4p4xvQI<z|mua=z8boPumE|+yZ7#B9!Fz86cDPjub4=&%EkJXPBjI59m9<=*t_QbgPc#oydT5Ine1XGMjaayJD0-DI6HuDQqp5f+M_?g^oUleLwTi@4<;wH1Tb?Z^Q_#<HZDk$jB3q@xH41<7`)~jC+O3ulyrb(0!8}4oOxH++iPP&`'
     'Ewa4O?VaSGoth(nII(4{D1p3m5Dk6MNj5xrA@fqeqp3_MDhfmwk`-|psWtZB{Y*0GB~C@L%FHrYiyBEBtlEtZn!!?-^qF}35_-zjzm^Id%^}_?gdK>Babc&ZTb0J?1o8&KxY+nC$BayFp5>~sJ?%W@_q4=VaavN~Ar^R|7DXxG00hRW7)@Dz'
     'm<sD}m<_B+8#ke|fTS{e$b6;>m^G}_$dpeP7m)2}rb{kagfKLmh$hfDIZ_N?qP-g2Lqk|g(!DS&!5Vmt7Bk{FiDyQ;v>PBmXt^TIsbnl%CxLG`9vi;lkIz7!2a_SM1~uzBzKBWXjm?Q0F;T2&HTR7xi9%vaG7jb}XkDuq!|-hx!*c@h3m)Mp'
     'M}PqKlZzFGEyv`5WE|vVvou>($irgWsKPIWXp9K{!mBIE5{Z^H(uaQmW?JJsn~T9<yeyWv8Vp1{CleR!$&%rw)w1t~QmbcA%cse|<3;%y>X;_+uzZZO^3!LXrDlsr7OIHns@#B{{pu|k$L~lbg*4NP&4SF$PQHvsINKF~wPGe+&KDa&c)Dnr'
     'CD3MI06hSpmrIRDj>zOBAqlMg!P)G;G`)LuFxlW#Ilm59v|yn1Ju3n`b*x}Rc6IOK(*v^&CwBVVH`gC;y1fUM7+%UH7rzcZUcbNi$3MH5zUa|VH_tOz7K2)=b$Rir=Zn`DSFc0|@ZwV_Ir{U+SP-x)!U15fzIE1=jgx??_5R|+O%HTj=lb07'
     'h128T*Ju3s%<*c($Rty>QYLtn5DK7SJQVJ^$IegFFuuc#xp2?mpcbSMgABrL7!s|+x87Y{c6&Eq<m~%<PE+wQk_iMMb7rAU09!>f1{aFJKxs-E2o=UMZ(Ut{_{oq@7lF)kxpDhvr>DVbD83O-#kZn=rp~^jhjV_wfY)#P;u>-a%Y8|)lmzf!'
     'cW0!*)tl>X&uhcS*^hNhaDdd~6t+7j-&Zn!&Zx}*2qci4CBR!+EhH_E|K!gR7!vO5o16DNM&jq9Af0I?=h|yUYAgoX%*_!)Id+Ui9%$gkQsXp{5`XJ}_tSQTl8kvZJ9Nj+k^N+<SBkLqu0d_<crAnRz^YW_I4?0UEsDi})Q9Nv_ytmwQDHU&'
     'yxoyqw#A)8<79^Lj`Q!I;S&P?cFTvgn^H)jU{@f2BkuyNTDfwvp`VMpE$N)oH_VG40%L|(<`>HV48Z`#mblJO-5cV>CLoqE@Ck`_?i}9BX#;wK4<E0(y=~*nVBtW<osM{V`c$X{lBL7DMk4`Xuj>VfN3O$p1RM~2-+^LHa5Unka<1A4S2;^?'
     'xPgw_^=*mby(eId`qB|FHD2SHcG-GfKnbTxiv}0V!W|~rux&QqQ{<ii-@oe}k)Wm8Au`@^Yc!Jjf;Ap9#xE<G5>)u4iZqA#<$@ww(@q=e_-lN$L|h6vEHINQ5lXR4SJNy}u51%R5xN1RjApYeseI$2ggQ#tktNKOT9g^zE@Q|TcT9F>u$kmQ'
     'IL%Om+|1^Cak?x3Wi-zu6O?V{Y924=gjAeyfH7rY)n-ny_Ds%FmNp=(v7c}$*GKk}nDk8wJyR>9gVW5IMdVC5t)_zmERhckITlccZR(IAXL^+zaw-IYs5~d5P;Q*w$|R0DPCQA0r;b;%45K=dmrJBvg8HF$r6*np8vwjOrW@D9DGbMY9H%kJ'
     '%KqcC&<pf(j=>k5GHf52*XD^#rSwVGoIx|rH`$A>$isT{h{(5QNA+Q9Mb_p7id9R=QNLI&5*1b&?z<r53$<RvIsWQ=<a5B$UU<BOsp9W)L7L}cD;*_EMnT#T$d^PE0LC$dSc#U>*N*6i{6NZ~b)vuK&udmHaUbxx;<ZPvxfVZmm}c02Oj$@f'
     '+=+h;YGwtYSG-29;Z=jY*2X@Hsm!La_;uegXcX3TX&DTF=?L|%8$ksb7@Nz&h5cZS5s(w|1Egd>m82Tp3`$m23wYZOIen35D`XHgJ?w)iq(ybO#u6iOD#c9*qE|d~7c@YPWZI9QK&v~GfCs~8PXSN>G`31@QV<D1{Bit);{`>=lweaqq<ESa'
     '8l~(gNzw^z5!TN}DLv464!70XCBO<Iq}kg2GN$7*k-`)G*?NKH4#Iuri#cWXozv35mnqAw2KK&ah964y`=&hDv*$ZVt&MES+Osj`?Q@)l!H|958V1_~J>+UkEde?**MTVk_R*P%8W(IRr3#9Cv$G;b4;Ii*`1LA=wT<yB8-DJ@S@4n$^5z{M'
     '%kv19Crty4pi35LlF3NBlYnvyx1OGRUL!FzFgZ7AuS`u^0`BJu?;r&!k}RDN;;A*CWdtA0#$)b%7*s^QYENJHov3e>8B%su>XR}9j6kRSnl;iatT|TxER$s!D<z~ybu7ys%gvLaz4KNB4R_n>1zTbrmIgaqq5~3tWKCgn{~@UC?B5zTFY*P$'
     'I1Hw9lP{ImSO&L1+-H~!sBYT1K6vo_V*`e-CK<>Lb%Hzetjq>4KLOI493GVt?b4XFHgyASIb4p%DtCwA0_CpiSpS9dP31zlv`z2z#ry67E0UnIfqUK|D-e8NhE$EIJ;3w!!yI86_b=8X>XCH$4|m(NP!A^W3}qt&YI8Y3+V0-bd0gcMg8^C6'
     'V6gQZ@2@LQs58dpD*=k0B73<fSRRX!fSIs?#~ksLZO&2SiPNjHGrQkjb%&;*2U&3+??hKMB&xO*(J0%swtN7xWZBG=kN|)ZU8*X6S;UDBOfPJ}Sxs5J$9hoYOoK84Ud8+%EJV97>(VL3<6Q@Zj81oE9#5Gu(i5ldIZ9HlF<%03JPyLm9o)zZ'
     '`|WB<BR2G76U}1|=RD`l^=0>0KnLg$kZOc#V$UP%q=#nA_d**1OsDXx6xOKaZgyQPz+Ks2w4K8H5|)6-+&Po1KzO=iRkxYS7Ex<8-QX><Uu5q%8YL6kT1wOA{RzFw^}9tpw@P;gH6g<azUJo<Be<qyHAw^?2o(yBLG-9ITe)2$3<=Yq&I#0N'
     'g>Pe=D3IH64rT~0=(B0hKwAsjKgm^ih#Qn`&4md8{nOAl6Z`ZS9!#c2vpA~lgQ+W-vMg(sJC_Uh5P-3L-_+|N+vsugHa#A;wW!P_S^wsO0@R7O?cwo^u@X0jXQv;kBT>t!gF%YzrPQmc**ms@ZHES?*<g}_V5-(pJVEa4auC58Z7(7`&d2fM'
     '^Z;y~Lk?`Nx0ff8NNUNK$-2A%mB<_hbesoD7ib;pj#G-gq?`=5%E8SbmGV4jH!cHxr&fk^$nD?!+`VVpGJLVyg+Lw(W4jmC{->V!R-CmCmXV9n65?#{cAydO?vHs7xUOrmGrmKJBFdHpU-nIb_;_z)2YI%4KX(X32$2Sb={irs>0MRt(t4(;'
     'vmZ>4mm}r^>yN=|c{_F3^k4_)OA|s}i>6woe-2Jd0>|*Q0e4@5y5rGkFKabb)P7a%Gs=-vn)+eyLUhdmd`v%Y)=8Bf6Uyf`Vzi1}i)h>uan8=2T4XlYEXG`6s%hDPGfg?hIDXX+w@pSUI#79Gl9H9wCRT8K(_*M7ybYIeQkc77;f~dcxu-gZ'
     '4oejP*XlWCN}eqz=qk$SneU=XLp3GPzO&ezm#6|}cbNk-TtjgZ1_Q;54zobAYXC95438(Ml{1W;yWYhoa`i3jqS|+BZymU%Intb?o|QIPm$?;mT3?0dDa2JZEcWB3Z%P^xtI?Z7HyC6E{q|$JDhZKA+mZ8fga_K8cLdUG;HdfqhW^pWVVZgn'
     'Ud?nEryGW20|&>EhhoifgvI&Ge#ow0T9*U!%sswU`@u|x8+dGMQ<;oSZ-{bXoWS(@#1Oggj9N@%f4}FRW^Ax9>SCo-S|<31sYbm|d{7b*pT{kXv8D_nm0^8Nz4QM>Ye{$W1N&8xKY-f5aG^nU2;Tu3z~-x}^5ULv_o*jc-CdjS4Nz6mCU8lx'
     'f%#@g^-Tx5-P60~FV*f$nC`=~th&3m&08~@k=-^|up6V+v;-`3XT_zDxz?TT?zTya;Dtbl#K|eUz1Oo}jiJmqk@O{oEUmT1Y)iqh*L{c{wUWZZ`nJ3Q;Cs%x8`O+~)VhnB^?-1oFZ=xmH_hM=<0O;Cp-$eV_I&0nkg9L=eDpgQ?W#_!zS2Qo'
     'oH3WHi~+m5)<9gF%SiK;fujwostVgXZ~gYj;l?)v=D-u3T2H3BQ3jL6V7SzQL=9C8l59dfCR>lLz_%JyBZte2e5nibd+?b6#H@SMyV*r_I<)P`P)g6aKYaje^99M*r}<t$6Kc_(`)>^gak<Z?_tJQ}E5bCDYWhCI&cS?oyO70n026k-fatM@'
     'x(=Bq-D(EWkiPuE9Qswo-=XGo6K^O-*mq#N&MR%Jt`}Vy9FSF8Olh*MStyB|4<jjtFb=xl3O;9X>efP|xVzmtHu3SrExF5ZQ>O47BOJP)YzDzSt$|*@`}QAU|MkW7<-3nJp|QX6*2i@5Y;~>MWKV^-1ADISpU}feNG;bpJmDB8e54cV87Hbx'
     'Cm7)lMR~Kt=^L-kIdq-S=t&vPw$4E-s%D~N2`GsiD?o$8jId5bXY|E4-{|dE^{wtBU1gsK?W)%Q0GYl`eE')),
    'backend/app/engine/emc/test_ember_core.py': ('7ec0c5b57a2041ff', False,
    ('c-q~4TXWk;vgSK~1%?xI47e$p;6)PYW}i^o@{FV1ZLg)C^(>dcfJjI}izH|O)TO=Nn8)+Dabor_?EC(O{VDxRHowfOLg7M5_MUmz?wGL%psrbY&#bCH{^8j+O`e@a>u2Hm+S%M?m+`vS_@i?c%&)@r;#siS(3gv79X<<J^JiI@X0vd07ACWK'
     'oP_Poo%7q@|Ka@hkH6FZoZ}zAKYl-ZHS2b|2OYoT>-VQG_Ktsiwb$u%{NMimzdD`$ZsU*C$LVG0B->?}I`KKxeKGs1?=+9mc(dgkFQP1p*Ul@)E%fI(@j7(Q?(nDO1nY&9Q8VY!GNd0t=3Is0CgpeWh8vh)2GN?kz{^E&mtuP1IW?!7UefeZ'
     'wB6=0WjC>tgux<OU!<l7E`wipPCzwR!6HPP_<a*6SK-2mx0w?-X*iEjC0d2fWr(j)cIj-EGzjW<8ONKn<*cIhHse{yua=W$Nf2FJX3lvMued{Mbzz3hU}`%*#m-q0Uxi7_S;x*g%+NJKfyyND&0cU5+&Sm*auFtNhOnbo^zrN2h*q08$!LPv'
     'rT!hK`d50n&7!4wx-%cLaJ9iAG<f`rAPX4+>MNdG43kB;%mOL2p&pjenJ)7V9X3vXeCLe$x2v0MudWvO?QW9rJh~k>!__&DcGmQ~Mx3?@bE70)Pnv&u`{QwQO7-oRKc5`GfA{|FtJiPj8$sGdFVCFjWxNWTUZePk?xMu?8iXOv?AnRej@vwW'
     'arEZh?C9OQ8TZk0nlHbfy*oPn3x3MSmq({ZvzM>mH@#7V0B?<<y@@yO?7BtEw+_9=`{Q?S^&Dq2%y2gI+DVwk%j?kf+8e^Db(T*0(*^;!4KTF{gTo|qJB%nUw?G3{iwZF4by#m#M3X`4tT)c1{`(_g(#K%r9QQljhAa%>NLz5EO*o?0C&v;r'
     '|Kgrj9&AKtiCTGc&rn_+y?%2-aGFdT>tIbk&X;kJxlMYYHET2$;W^QEIKOhUIgvxKA`FYKKp0s#Zt7LQ6V+`to#>oCJK-`78HV`aO-6%GXUYXPNwm(~^QPl`dP3!#Cw7G=7|fH;&Zlfn|DdnWP3Ieji-Z4tLTjJ75AKjFHL)&eTHaD)G9>)R'
     'lWP-<X!&UTn9qw>f2M&hqIu@NXuo=MbUJ%^{OaiEH>W3FBO#75rX_7B#E#-so8}&Dm)R^?U$_TeV;u$weP0Hvvqj(pE$6J|gkwM48;+ddEOi5C&pGp)Z^uqp5AcJYuOOPz++4c_1xLJ+Ap~iVB*7gD@rrmY`|X*2%e9g)+a_x#Xs4IKhSp*1'
     'oT;B+t1i`x((`B?Wz?sK&-R-$&ua(ErR#BFS$+CW>%R(a@e5O<KQ~~rrMAEm_b`c$NB{B6)dbI%)C|$$)2B2@nOn2jJc3{#yr7<l>pLVzs0efJl$e6z(y6l{7N5mVOe{HZu7l+^Oh?Yj?~dKL<y^L$Wy_h9fJ&%$B1A%U2TX(}L4UVNn>ykS'
     'j|7tETbiBQI~cT_zNg^kUMr+QMZ)F;{3poTG_6(YdN~FiO@Oag6Mr=Iz}6BQ;74k*;2rMME5g3CJXc7J?Zu_zY6(OHFb_Rv6H~jXC6LZY%7oz>Vrcc8h0&a#v=r&5CD}zx&@rNG8KjvrU&cfP1g$7b<-yE<F7v03!eqlMNqBt`0u%&?$<?GY'
     'mHA`xJo+iW_A9RiR<R<E*<?;tX$>Z$J%2j2Awr+$@p8Lb&uEc}XG~&7Tf(GhwOwKP=7PvHA^XjIs(Fp53@*=P+$FxzX%jmp3LJOk=X&h-b11K!kJ~6D85yQ2sUd_Xfy1)|+^CiUG$|1AR;d`=G@<Np<PQKie=zC}fs5v&fuNezgt1xGTlt;N'
     'SU(8#zu}&qIbHo?uk?awgT)*mDr>OzrZnOIa{T^n%X$0Lu|W3MFo{#OJoHFnOr9ElIePQTLT1M0PJ5tX7On#KmS~Op(kK{Eg%|Ck>o5r}sGS_$=NN?)&G9^F^BZ?w<S42G!esXY<8GXce`1wz8J=fjT8{08UsUiuCc$&{oIcYqSR;(i&xwJo'
     '=e#mN)<6x-5bwc2;e6^4vspvmBE5;0mI_B1)VNFfY!+w16MQK{Q)uHs3h*$UC}l-Jgap5mLAMxOJZ2*|Xp~eO(gW{vs4Ut%ev9#LH+7tMp#|kO1H)cfOTc7TVC3>?(r&k@B;gLR7L*Itb&w|@x(kAQkkG&x)iwO%?Lz$|R-c6G_x$`~Od<~J'
     'lEvfRfki44!-LXj5fV3}bpU{%%|>ej){w!PMi=W~nWAqXDS#w|Rsbu%%1dBO#R7QKau|K-I}fy2fM4;jTaL@K^knP>_|nj6)Ivlnpl?cAPPlMGc|~iI;%zutO+i+FbbkAv|KtDb|20HUYAVYvw~SaCC}#I0Ef`<Q479X1dg-QFxET+i(Qe`_'
     'XQ(%X0%M=}QyPYgvEOnof=xQ^wEcli$uPh6hy=K)k@G`KGtVt403^L)Qmh=7FGQ#<`n3pe6>Bm0bg@&VLf47}Z&e{MX%{0Ux_~U%u2K>b7wvVNtb(Phrr|twdf{Hb<$yU7zH}8$Wo&nZ8~TpM06}W`8NZVvKWK_%CQJgKNP?Kg9>asGp=1k+'
     '0CXRZ24TGiskW@P&bR1~I(X{1K7H)dkmyere|P{XwOy3DG?soxv7I?-G1nyi;)q&tjh?a$*X|FPlgth(_qrlIdY1MQwM0^fqzVy3CB5tiOMgKLrVYT(w?5#%>>2<QfbNHTJsEa*yK(oF-iJBvIae6Cs|phO_$1HNqzPjH9<R{ud^w>}rBi!R'
     'EiE8#l^fY}y4(b`NNSM=g=W=YFbI43{qmyg|E^=ZPf=Dc6xIpszs1lYI0@NVDY^)g)TIW89cdI$7!+HLqc3Q+Pqfu3A+G6X5517;pvKRAwL7KW&d;f%a{HjnLNS(?yrwx0l~z_n42Ir9t2F|KX<64M(!JG|$uhnX%h9bAQP^)71iUzDcuhP&'
     'm{Zl?QgpKzo)B+|Tb$bJ`GJk@E$5SH=~v#!iFRW7XKo8xaEt$qnVYRiTMURRQtO{SxA_00LAcU1*SMiipl=@>D{}=uf!4Gr(Ji!M#WEC?kp;qy8IoIBlz1?(K!4j3CPb~QrmZS3qPGQhg#T6~3-4fnGhe2ErUl|9<0L|Nr&ZfTDK8+AE21J&'
     'Eu8NN#T2`$BE&piXS6P11(|j-2(HzFkp^%ovL>x%+S2qU4~k6iP^k~I+%g*HHC^asoVZsI^T5`5Z6PdgJ6J3TF>1e;`nndI_L{)bsqfV+z=UZ08|s#Tcm2>5Vre$s-7I6HHJiAyW`y$vsN|rP#>E1kW$}y<-nD>@HSUyGtp=uqv^;<n58#T}'
     'lJwC*BZMvT<QJAK&Dgz>X6*~27!r?Q$w~r!Q~Kbm4~<+|4$sB9byH~C*Huh~f^E;bTF5pf6}1|e#<_Hd*R)M6B2Lgog`^m-Ayx5lk7|0VNTG!CwdB)Uf`J$oWWT4`i)NrdV>ahX#jUO1sF@Lu8q$@2EaMA!W0VLy2ZYW0GrT|d%7_;j+_1bi'
     'G71}7K#pHpWFHmyC2=?sQ$CoCPo`rD@WhcPzc6YL*klz6H*RTU3+5-#k>qs;ufNf+1+oo`S-@a&A^fg+Ai%+o1Qho0GF@m!#x@1KQR4l#+1R&ZV$#CKyb7+H&NQ1hVB64O=3)Xem7v)<|6&+%`G!5?o?>70v!DMQC^&F=GOL+En0nb|62eAO'
     'CWuI!tMG2D{DM~_$JKMWrHNm8-elCXm^#(HEv(hYT%3@Z1Ie@px}^I1RDZ9`l%cduG<kpYEN6`jjixVO@QTV!%Vc<6rMYwC_=TPpE}~!!7a6THP=Ey2$0}n#OTyr)0M31lK<7MnT8&#<<)9*@WW-lKIO0{8{yj}d8u9v)DbUh120atY4Ge_k'
     'qKp=Th1*p+)S+))^`wx0(ChW+jRIChcY#bX29b24j34RS*gtHj(ks%udV)8d_JL;{iZ9xW;O+qhNpu{V=f8}_(|go<j9x{PfG4=9W&r6AFl%VOoen8P55yUuZJ|?k!`xgVVi#pjvW0Jq81N-KUeC#7)9Ts^7WvgWzR5WVR!5J$G~uVNadOlu'
     'qL>fVb2TFrK0;xhoKH%-1QVK8uoA(YtfWfXcCO<JVy9Q(P1)#l*eQ?NY<!aLx7~zNe@;SHSPMODwy;+@hPfqV49RxhB;hLB(lj`@h@d8i4<&f$#MfbB1qd&q>#&K)hhH;;E@lw$$f;d+SVIpqZrgQ;#<nS<F~kD_dvSD)bg&d~V)Z}cU?zG?'
     '%}R2=1i8j;r1lz*z|8@f8|NIt5HIczP<8i&pww?r(hqpr^GP3)NA=rB2xk*43K5X&k+^)<bDGr}VrF7g`mSZfUL#b{a&~+prDj*S3?UO%sRy01RgdY!3yfzH&=59vZaqeNQ)V%Nl0m;l8<(mP=NQs|EDl2uSUA+YBfuQak~mn*NnVi-=ISuW'
     '50jCE7pF$wCf?+kw=ErmVWsQ3iYYz86y@4qA<CCs2E@4urPC~lu5AClxKot3l*m(~6D|1~ep5xwEk<5OF(ULdxJw;33Fm~i2w+Pfo5^57Z4i%VFZh~6@1%!PmtM1_D8EARgf4JCE&wt1`3uav{G~r-09tRlQ-P*Ix|VZ9Qu{JkLdr~(J(tTo'
     '@p!P<j+{R^2hJbH4#~?3?D~M61`;PBfN<9$EZBF?UNF30(&AGmNqobKLmpdEl~xfk7C<iG1yBq#NS$!C$?mw`ZkYTq!Bi0cSn6M-pQ~SF38`OZ@)ZVJ45k&FL<$xy2aOoK%CXCG2UXBK2RK3d`(5k+9-Jaer~rB(NGkFJ;SBnBslj`Rpm!_|'
     'Ktfr<;KfKdbDkwq;;;z#-5Jiz47tF<u?X8WOQ0guzlY*P*n>Y+)%W|!{?ra#@;3qxedvwMC$F)Fv$+Tjc)76BF4pI1{s>{))gC73;Jtgmv=1;5C>Sn`Z}h-4J90pccPtPfT-D@clu87j2hoy{EFU$7Sv#G3xOyQVBxVbiU(dYpL(h&tOuGHy'
     'fV~XH4NO1qX6iLQ^vVGyt#&o$y+R<h<eO|<@BF+!;QBlKH$BB}S=DKg3Mx8Z2WsA+<ICu}@@JozY&4}c$yL{R&zQ3<_24W06Dl-R&@1Iqgc!p+sO0D7UE^JuMtW$7pv(V<xCv-oKd^%75wg)6hDl@Ihv4lgp+k?8E_d#Cw4<$pEC*W2iB_9s'
     'MB1eg39tiiSJ8rFz3Wg?kyzakRwr7^DkLd^PdD*%u=yox2<P;#iJHgjmT>l5b`Xt*#C7NKcAe!M4JwoSZsLQVcRLE()VqQ8jvi^!WT17_<IsBI3Ki(}cS8^TX$TUifFJKBha>+Gq2J$S#HNtoRtnA_vZ4Sd_QxVfuEwrbK^_w{QRxjT&<-y&'
     'f!FxTy`2#hD%sJolWJfAs@}wE1rGo2eQjxveAPgdmdG$y<$aD?D^G8^=dSduf+)TOQEEK@Di`4hva!Y!-?LraM=<b5eft&rM$jwZZKrwsQsW~(vVG#9K=)VJ^P^J6gW|3#X@-kUz-~HX#KZSSHav%Vrxl+L6`kfjoI3ZiNsZuPaLCo&u+uw>'
     'iTu=Xh)=9*vk3CXA^`M)7h^@tq<N)!h-eJT5hEhn8Jr&mB0L6y9stvFCi#brdMWN0E4;2ITNYgs$wl{=+_d7PW-p1$rZD}#U*kBu*EL`9plslbH+{aFP4+&HrsdT^p*qYKM+&sHYcc|eC${$qT|dH_A``x%s$^(pw+A}KP`(+1le<IZ0iwTL'
     'jhbYajB?04b5vGVnl0RGV^w?J&c@fOaleGMN(F^`4B_)<cAn1K_U~F@p?JHfK|KWtd;k>=@`>iX71vsv#%MPQZrmdaG%*KNC(|0Fgep*rlu220sW@OCg&E2ptdifr>A)54p=3i!F0s==%@UN5>1fiQPF6LV?9pV9e+a1cv)!SEWWp-Wo^g7*'
     '0gnn1+B5#;l^we}0W$H*3j=5q(<MI1YW6;|C-llFl*>oKRCCL-zGc^9d49JRrKk=ppQ1uw_#cZd>(iNHD!>K7D`F&g*z95+{Humv2=>(D!q3GRp2Y(PB_1f8#_vND0?L(e1-b3QKz^xbAjJWf7aP?`Ltm5TSY#~oq7RnfWs8(sFNZuvFcnz-'
     '0*$OM<~_!x9G0Cz%Rj@l|B*ej^Om^F(~n8!vYx!VN8)I8z3y?8Y;IT&hLQJe;C(O6{ffnKF)DAwY_G4_9{qJsXH0iseQM+rvQP-Y^^>nAZ-Z4=s#2F#t0-p+C{Vxhp9}tNF)kQR^6#$-usJ6XMWwr=IkI3JU9)Fu))w2-<@)!Pn|f6TJIDd}'
     'X{ne#=OskS$D&*&kfmMUD^Zl?nCX!=$gNGf12L=e2D<~TveG;h`(xTImg{!N{yRD51oIc|6Y=MM8D0NO?BR6ArrOWxmUKaCj=d_nHDMW5lj{&B*MIu?_3^2(vXl|kJy3bW>BzBM%i{AD-G{NLKQP8saDnYDS?(-SzBsjUgi~=@H{ptY-z22A'
     'oG_SQI+x*cfuzX)^S_5hAIHzLwy1QcGp|)v@g{q{&S<KoEmPb90s1_=DJ^inu)r1~%Hp(~!<IuDg%2aOch8cOUNzMo*uvB}vzk3M?8-n^2_~DuJA$8mXH5gCEW$p!#;Fvy1}CQi3pW+6IX4<(kacqRJI<ewqm9nua}^O#Za!*B`Qii*z8s+l'
     'Zp3=)!A;*PaIT=#5VLvn_UD&nj1nwD{vw>O;^@i}TA#&3@rv4zghCn`GQ4bCOqW3YYbc-w{WF>on&xPhV_3g}VXV02Gd6nM4*ZI*?AV+ML-ktRIfvvrS}JBtnR+1*?%~D|^3icH6G}3;o~g)C5&2g-0>+aojNPh`&!wh(*47E7TQsVl?g>Bn'
     '9jxhDoLyEoqakSYL}jho@tlI!SVC+%j+185a>>y)j@l6O8x(n;MYKIdv|gDC2MAe^29t+cK8`q5$rfuLy*6}I&%1xW5dtWcIZMbbj-6$cWi<NB2%g+KU^U^hc2_ER@LnI9{7n+CFW{mYDQaDZ;UaYgK*|FP5t%;NGo{}dd}OuE@bQ5~iwLCv'
     '9=r#oSZYERe4(WAK~<X5xba|Xc|kO$Mpr34sq|a?ERmq6utrNQ%Ep_#S7_N>nikCfs`fL3o*QxZMXaWm1t%`F7h-lRvb4HGV@oTGMXYgH6G*EZ8dK$&ZPrMkex=Yi4>#oPa8RU|lmA}8PThy+{EJh4KcJR&xk~-6c9q)XXEtauYmHO@$QDt='
     '42`f}FSIBSOji3)JHt`Guf<5t9nwpij~KtZE-)E&hj}#N1&PoX$X%GQC$r!gOV$g^VRg8}$JPaPgFJK`R+^kn`lHcc+E8XFN^rzY{b;<LsU$%OXL2l)zxktSVe=U5LAOgwe#qHH$biC5tuy@^I-h!fCM^2pOq+<Zg{=`>mp6}`M+s|{!8KgI'
     '?h7A<)Si(SH8F9&r&rNz^KcIsz9hT!E)QBhqhWbqn#5fs{HY`VB+t~(=hzCtffJ5>f!8i#34%H+Qry(WDP~{5we&Jv=s2sytkz*sF7lLGH2KNsU@)zS5<Szd$7K!%qyMKe5J)e&tbQq3mRHbn?Dy&j$6_%}k}|U-m2PRd!#D8W$ObDF8dwcF'
     'WBpsx7-zLc`gzY8SdUft2`%>kwo5YEWAE?o=KK7oKOA=Q)+`~)im1_9u@RUo29ldG>00O%v%8E)ht)bD_vzo?r?2`n6NE0)^Lt|z_M+eYu@wU={poV?gT4)<zHW;D^svVOi4j0NJr19v_KDYEUyIAbz;*?U1An<1v4>ujmO1h+TBz);8ym%!'
     'C;!{O{kubYrDn&L^`kiNbLWn9-!P%^kd})&*uZq7wv#+}-uut1pfrsXYcsRIq;)CAvli`b%XmsBJ|jrQpe4N6S2ofg#zcw|a_~i=g>+-Fy=ZS}eDv><|DB68uB=<n4xKI93Cu0(mB70vr94ZoShO*>9$KP?1|7R5CPO1T^i)acU3WTIT(^dV'
     'VZG7RvkF=pwssbmjfPKQ4a&YlY|A3a^Xkt$!B3xmuk2?NY)MHn90!;>mOZ<!rbkXBw8)Y4ntlyKP)s32ehG(Kc`I|OH;<APk&*CH89RNWkTfpiEZ60+D|(fVES2tB6gtAwRqny7*R*Q1drjy}P`oX(Un7qPI`fFk3f^6*(&ISyf@ynshmHQh'
     '#&JcxXKzT?GuDuVl+}z?$_@2Ng<!QC4NY&pHHujd2Sc%HS7Vb`h6YCPal36_vKN4i6Bkxyhm=HiiPskISjBgj^V>ta9BDGkXp=9-hf#IU@}MI^<^y7kP{9f>y5$#s`9*K4*6DsDjPplUQIa5shE$pjHpO5X(0fS}qV?dd@c|SZxSnp}oUdY?'
     'p&bFr;q4|$?ux)=E)Z>i6rREg$c+MM_G&=x+aRxLr1wB0_t&lrp;Q?@#7&VnJ2k}FALyhIi&FO?^n#3Vu_SxDRoQDP7hW!%_jRsG@lTB-$Ul(WAC*lj)Q_RtMDUyzCYWcmj7%TOAQ6h;q(8iVE(@=0={zBjh~`g~6{Q}k037UuK7jEh<$1NZ'
     'Qq3X{itAK?2zy&ucPA@rARFs@BO(e$WLNTgvkdS8SD1;s@-Tl={MUF7H4z?&6vzB*H)w*aw+a*lpUn6~sP#Ouk&weWhT*bWxlJBM(<{tyS5?y33UztpO<R87--6n1jVz_Ssr}BQYGTLsr>9SO({|GWO>^Wl{m!V@X@0g_Js3PZs!9ONEL&Zc'
     'N<xNTE*;O4P&*vRG~J_NPDY1Q9`9tde=waok4Zo`M&CS%(-e!ztjs#rg6((NDhvXmnG&w39qLY>B-nP%`Kv62G(|&C=Oa9Xypfi779m$gpxJ2;s)#wX1fPA#gQS=b_H<IMO2|I`@yI!lUhxx=7Os-SHw$870r6hKOJ>n7d%Cby6_T1rmxiW1'
     'V?^jYey3AGUp24oX3U_*y73Y;)t-KukT)51r^1u_ec6NM_J<{T_=u)7RG2teiIwJRFzB&Ob%%AF<DS}kx+W5ZFt;zOUX$UNH&SIoUH0bk>e)7fT5uMr#$79@86n{sDDV1~FG4HdIYY)WTP6^2`Z@54mR?pm%GgJ|CWZVWtgJeQ^uVIag0DC~'
     'G55P;#jy4Rc;1H<=`4h>?|YAFd}=K`GB&;hCB+CTut(B&h)|tp&m1@~{YtaB6qeC33pp4}cemdg)-0)C)sr4jjGn8*>fo|c>_&u2&Trrf9M-5zmf=Jr-eY(u<;Aazdyi?=A}!ymU7p(JdiBj!7OJ{P_rg&Rr^l3D&+!o}&KZ8lfrhHe#R^dW'
     '@PHruLE&j%S;B){1LG&H_xin#K6wYb4jfm^0<yA4$dy7hqNz)cDRRyW?+yUGlwq~qG{E)^Bx#U5T^c%#c?BhJ9o}Z{s%$3tvKg!+TQsTKWCe}f`A$6$(jE*(E2!;q$U_arb<4I=07k$%3X3fU8B)Fq3_&56**KItGs4_yL7EU@E4>8-4+cE@'
     'p)rtn-xLB!nx&*1J+$$e&-()>Gsv6NaMTA@^H7$rJJ`Lny~5Jclb6GPGV-Tzpr}r5n*Zl^%+%rQiMvD&E8zG|z$(i>qwmILlv#L)o-8=9%Gua%W=c!ZMkT2&qaFCknf1QU=!uxY3h9Ga495=!RX;GEUfF1BCBg~n;M@w2lMlO9WAi=@O?6cv'
     '1U6su*WIZ)9OXOSd}R;tTPFt4*MN+gJVQo9zDiLX4T!Xv6FBKc+=qelaT_EV?~cpei|ky0#6B=0SuEqScJ<r8{d=d~S0MqAt04+rwz0#5v<aiIfLaURqelEX#bjq`%i4ITi>fkStV;+-gKhC|MEh33{rvcFU?FqAfXwpA-yiTd+dSqcuW=D<'
     '7Ph+`P0D#@#^BYYV41(=02Y!&s!QA#rpe>SiF}xbiO}#4gnVZkm>MZ^B*;7M!y*^uGF9De5mWOT!rVtrhBXVvC3sWsqD-zRt&vt0Ga%m4LF@i@39y?WTG(gAl+XPk8tQit3oU>6b}XC3I4_=$bW5T%tX=<u!b4ZZ1Z)?GU+1gn4s;|=&Qp}*'
     'zD6d&fkf}Z**~;Acq+!awj>v%vys-aVMVN_hh$!Nhx3nMiHTZtBBz)EkV+Fi@T(S2Z5;!3UWM-<nE}gv1<^YExWAp!8X?2dx0YzPj`qdPc2%>vk*=p*(|Q#p28D;N+A+ls{hgR2&NF{dz#Lo5K4Rd5!wNjy1J*c=>(fRD|G-M5i<OQeyOOH-'
     'TH_aWT=7<GRK>ZY>+lB7H1D~v3~?a9>(m|f2ldWSUY^P{ar{OJ?aE%zhy0P99mH7aOB=(7yK$)6SJy8-^}n{ahx+LZ3;lGzvL6|6$J^y^LWsfmxV_vGA+B0reElKsVd2F8{9&MjZ`P<d;2F$z8U>8Dq;OFWN`=`|p=78}gBqrJAkqv&VgrVd'
     '7)PBIL>1ctQR<u_i!tNqFc6T+bq7wp4}y;!?Fydy@a>iHlsXi%F4!o+<_5F-5VAi!w1ISZKafgo-;aOy!N1$Lo2I8q(+@Q2_lr-D9q|Lr_8!@c*I0z>yONw$+LY))VhePI2!;i2In;(OvSdk>NqLVPjt1oedV4jiuQ?%sk3$eja5BzlW3O?x'
     '8-pd8i2jjudm8&ha<VM_opIS$xyxKctLqZutYSGk?J)ylv=|{A3^(B#YMHMl5lF^{eXzd@>bI2X-YdFLYo}Jha}2MH=w}w96Da=VNVt3_*Xn)2a(xlvmoTAw_(e_AXUwF2ro^Y-<NTXEu?3kee!Js5`oBL4GHFagIJ?_#4GmV|O9ze?)e(v{'
     'vUoc$+sKNu`}Vx{`QflI$wSz|^WC@!f#eT4TM@{~U9lnAuS3!IkhlAyNJ>dTQuW2J!&BwMFFEUl0Vhb6CVZpXIK;2yrA;sSW(7p##W$z0lef!i>=dp%RN6xgSLT71(RDt%Ur{K6w|g&mAIas)jUMoWLPf}58#VF#rFicvMZm_1Zs)P1rq6Q='
     '^Gi^xu}ymHuIF5L#a|@zhduT1e%U@R!+>;@Mf-nYL%KR?S+q)=<$<Z}bP?Yxcv~i(bXe;a*irT#d0nirBR;pQX3=5%A0WJYxz?&8YVN+yBeU1IUlp8sjJ2wrc9KG4H(DKO?ki#)`he~RpQxKZ^BM9;!z#q=wNF9??Yo0g!W`L0I7jJA+u50T'
     'M*z}^cl^7?!O`P5M7*|AE;wQhTy3e4f<F{i($^e?7$yAxh2|byLFARhFe;ebq6X*T&d3Ch86d^FD0u6o>DQ%il&aaWjAHdVbh@`!onO=8Jw`)~#QtN3QEZ1OXlF#PC(d|2u#A0txc265R8X$OYp8+fm-Td$dTN~T+l>Wszm!N=9xo8qLv~?T'
     'B}zKaknz8Jf?S~r-`y2}$~6`A-s_uaxsY=oDwj(HlKh<7TdCyi8FBNd+cnJ27LstQAe&!)(dpb9OJAu!2BN!fPR;uhDQuj=Hf-@(*T_2G+vn4f`Lq^dHxpH`FDUmxt0hlyG#7QSjMnKUkfSD<6){)ZsQpAL=L%ceYtDz(r}yMVyJYM=T=XX3'
     'gnZ?|Pg^*~QBF3y=KF%GCsEMEuB>|+_>Al;TEy#M87&Yap)%MUlIrtHdCTpUSGPgO+Qa#w#bY75VyWw?N9GJ&b)>@_&WuhQLr@=KxieSi6fQnxk){x>7dSp9z6ja#CwscABazL~i@7ehulIG)I6e|)&Tuxs*g`>di%-sZHD<VKRrwrkUnLpv'
     'Mgo1`g33jmN{*a@J0C4&-#B2dbl4;<jZ$RQ1vu<Lk4Ums%{F7+3&Ab5<+d2Nw4<9uDEqHVCtosvCL2B=7eDzJ*Nr+LNLFPT$LZIM&t&xQ{-Ig4ZX)p6LyAwlUFhfTXYDO>InzKp$s}2Zbe0>KTansPZ5Hysjh#=~cC!rKO>uf&4h|l;0Y~ZV'
     'YMe6BKWI6JhuDz7>GB{5ziYwm1NNhT&}SUwZzt6|E0~eQSsj?>wQ$1rhmW!?4?h7j{X3PP`5hK3&pMV8TM4-*f&fwIwLT)-!T{@Z*(+ETtIzPxC&1!QnI!GAZ(9RXonDdhwnRQb`*T$Yar{axhSo&wZNR)kkW&nl+ni6|lg#6mq*%2$?%rbm'
     'SF4~ZVb?3{YSto_VZhsrp$6+aQ!<BVke|~h$8F#hEUKPJ7E&meQHojcp}KNBZ6;^azG%NYdVhM-<{Vxxhk`WHQh%%S?yED-WK~W0PR_8DxsMz*d~=2+%>p}qH8Qh$j}t9(s3{~-Nq%zXrOWp>p_qa5e7;TcNyic;#X>Q)$}~gV<HeKn6vy)#'
     'Dd&V0bK+H0&ZOOyQs7DJRX)u+Gesp&i%d0sKi(F}iw=0onVl*pl*)hF<itn=F{D_e*w2j0()H(>RQ~d?&!UUssJ-8L@;+c5+xEmoygNFoAN)=sv0uy?Jb4XvOFgmy-o#-ixS)aMb*?AKwLG{^rv-sY+Vw{`!_BQo_;$g!uZWL$Jn%=fz(nJO'
     'E3REz-LPb3_vH5y<=fe}8xb-out1vRUU?5kMXS(z_S9g{RZ2qDfiqBNYjMhqyMoQf_ai-OGjWgOHO%Qo#C4VnNtrPRFQ`1o_C7ZE@u87C;hW+~b=abJfq7Q)?DWYCINLPB^-;`4m_(Ri`h!s?SK*h}u1SN%MIW*3RX1Sde3jZVxgkH09LMJS'
     '<D-|afBJLtQI+-|*GG-%ud3Obkg;&CTDH}w+!#=p_t*1Pe)k4EP&9Y2Az`2+r>m(QinT2>zyN^PKfOHuFgtnEwDSh78opISGCg+#p;}g8T?6U|rVm)E$*Xk40jDE+4RFzLVUm}bl6u&{A!*G0!L-J#my;PGp>6anBr#vYIN)?qYMmL#gNelY'
     'G9;k0!r+#m>T^XJn<c~?$yTs|e209^+;xthp1T3xKy(Vy$|W&s&^KT&)$tJzX3nH4Fw{T1{p<1jW~EMXskoL&Ikf7PkizP57aHvvU2z$?&hguqO*y(1erKaiGf-z~7H?R8?tE@6*AKGeN3&dEu3*>Th^rQF8lF93FV8+J2zrB5ym30BA2|6d'
     'xJ8{TNJ#56U*&P6HmI>joRjfM#Kr6UROg&aBA=#}M^WVxW_>y|?1e>y{aJG>+hS70C{p!i;|=NCAI2XDyGV_k@iKf6nqu8#CYSMQl2fZCA3yLnS>S>X<0AGXWxcSNFo4C^PhHh=8jJ1Laox46ou<CU%?nsnqpxvXOYYI5Ml4-BKLQ`gM+C?y'
     'QL7`r)dKMuJ_We~?YaWV@rL0@2sKWbR5xt<eXwbC$es~76oO^AdR-*l0?@RE_(5H3=W5kdL5+11%YDWKjtf{Di)6?4saoa6FJwFVgF4N3*i`=CGIOkm?S4^gvk4n<emsJsxfE|%`L60B0^U2hy<-OH`<l7J$Vjt-WY19nGp!)Q>AT$mq+In;'
     ';uA#+;<IbSXNCLSkED+nmnGL8$YO|fqUcz>^y=72?-898Xjb($z(sDuPR(2jrG1qn**tyy<FU>C4R^JHT=a2zN{)1SpZyT}=3tQTJyz_#jD7u%PF>4y7Q4BO=8RaxLK!0q*fJ8b<-6L!A%}iFs%Z+}iES_1mn$+X$?}+;-Q}DMbc8|6sD(u+'
     '80ex32D+pOW?vO5G^$GWI^{-vzxjJK=Va;Bm6dsXsJ!UrK9EHi@R3=3?+~YGLFNzhOht8s7JCI^XN3qi+vaQ`KnzQ)w})`JIewmAW{&&Q>sP0LqlM|U4+#%X!gWgAY=9$!IA>AaZ`oHb23|2n@S?58rejO{3YmE|I|vXAA<yiCvQ>q{t^}hx'
     'x&khcxUZmTxxb^J@0W%!9M+bzhHCVwd9ayn=9zXz${tUB6LTD2&Ej*p4JuW4e%hD)Dvz~w?~xRpTp<!HHv|v|`}Emk$LbXy2=6J+9Gp*FIzOllx3l9W<WK74c|N5b=QxZUzWW(TTiv>I9rlo@G4!f_yMEW~O0{p;P(C`jd5@^^CcqUhR)kJa'
     ')ZX1CH?XcEwe?7aTV#%M(3|lL3B$2C$tId#&7^O)`BPJ!;vv3zg@F6wBM^YUIQDYh;qq}22(tA&#YFCFuh(yP9@|`jg@5@VTUaP=Y~<|sho6hRsN1^x-dDB{6otU(?{~O|A+-HM7xIM^twTcDcZ@g{moOqq$`gv#66n)uI7S=<hs?e>CS1*T'
     'R+y6Bv<{in<t=d8lJHs5K$Yu{5iB^vDMUyXWOR}}J8Q+lWa45eW|2AepN}^rEPP%-Pj;BXMp4@ko%3x1AL(<pM+iqVIJ03t0P*fcwEmD?{JUU$CD;Fyq4w@rd(kz-aVNa2tDJN2Pwh(%dmVIk<L3$Wci8C+B&0YHhH7_qFzg80^gCs|QJ-+J'
     'TF2Ynxc|kCSN%BkSl^L`{Z5%siJS(~@Su$A@&T2+uWflyY5A)MY;k<P<N=ogl^U&)>#{*)t+^}sC>*=yHl!?e&O)QpQ9Cz8j<RRGbZJIzOr(lvS|UYwpMp(y(w9Cphy_kdU&p2VlAVD?LDVG?^-OL$ES?r2NA9vZr%o2Ux454dAJmq%(ondx'
     'cwE1rc~b#%_&w^2V0O&n<nT?-0yApk8Ao`&Cj@sn7JSwgf4H%gaW+63*ks=94TXpfaB&#l33S$8k)7g08Jk!Yi{`b@=P}n7<wU5wXS<H+Jb$TaxL1?nxZjiPBDFg=$oW6s+0nv4Qs9Cmsk~})s!H!rXDY-iQE@my>L%V2J+1kAD<=)-v9=Hy'
     'oOx^w;2=gbDNVdQS;@_1P%uv{mCvJS#RuLN!r4JqWAvRvBwyE@S49Chz_<_NXOc?V+2~ChX~(QO7#Y>D*DtTvNd3H^Zwkta>S8P!_G=ciKd_I7$#)3I*#kKXq%SzN7k<XXD5ZsSrPE*;KF{~f!7pG+tc4HehZ=SOVgP{+BHzk7l8NlA8CO5}'
     ')`tSXN`)-g`uURDuPTe8E`L(4v2~bvrE6&m-eAADWWGr0!YXnheNT>AJHDG&z2a5caAz%bav-fyJ}zVZtb*GanTS9)QZPTO!P+NvN-y)Aw;0f<4~oI)!!G>1!>kSv)wVOMZE>EcWDnD{cBz<|l(B6;zpoAcIMA|ql#L?UQV9h-&Q$iGGw<MY'
     'j|l`gUl}jaTkboSg&z)EMXV^0Wes7Q(=*Q63mpoY*EJ<Xol{)}qcjF)#o7u^RW_}v7hm2ZDlCF86E~J}kjn{7<S{aaIsDLT;MSemie{0|iVM6aC#2LJQQemi6)le-s|ZEy(VElhA^&fYr$@7+g_RtgN<p9QoSP6QF$PMevakr%>2(&bT5~si'
     'H61OXxxs>d^PGesm~|~OZ;Ny6I&w()@5FN>4}7xuZhsIv^Oc7tGS;?A#N{)iX#O{0c!dM(;x&Dr>xt0-+0pYPHCvIb$a6|6D8>Skd9KnXWsfXc<%*VSD4{1(rhCkUjO+45I{;0APO-pGl>$Ac=X(lBcH;dlNPdA;rl7~0l2Yvc0n3aGTTB_&'
     'Gs$tD#Yk0qMe0WQS@%@4NNR_MS|-hk%;}3Q>!>NSh1gPRkVFmCEM?drn+TUj@-N%a#X<WRIh!bYW-1RzTQa81iB+Z&)+(gk*3~p%;ffV-xHau~4QTFpT=I70+_r(C@QU*lN!-&d&d^vu2zEQ&eb7Fqc<w&O{e+KzF4q7fEWhj4yzA8@wGY_C'
     'Uf3Bi((coQsf>?aFs^epqjUnhB*M#WwAkQCy2^SHB#wI-FC)$fTg3V9fA6`|aVqKa)}rcB%rFYKI(ix?p7;Fj9&ZRbnYCadUdhQpI(O>cM*Kn}-Et%TqZ;Yn-$>DI@$h)c?_fz68XP>Tsly6<upcL%T9sx8#?g+;B#C2Q;JQ*W#?=MGD$(Xw'
     'MZCf-RXV+v7qGfD>(s~lMPyq9SDZEhce~0d&(&1U*n9K(ug9|=j{kPTM<B?%S8t9^XD^Rm9sT^~^hAj9(^c-BD-~cjavOXeo&>iE%Je?xtyw(?{0g-vRW3IL$AM?CzI?cdptLvH5!QUw{JkdJox?`a=11`uXZw^ucsw_oHX_mpoVCN%9Bvxy'
     'whM8!&WsQ=K+ePQ%Q|+}?{sS#N!Pc!k@M&lzMdIgQ7f-Ld`%<ihOqS34CUnIjz$`sC-<iP2KREDfc3ejKfZIGkw|OeUzri#+R<K|(fp5E&iADokq}R{E<W-ai;h!a??i?PEK3?Di9Hct3zEImo*?4b&@hq@oHUt_-!Lju#coZ-@9(Ynm)9q!'
     'Z{Pn-(h!@sH1MSNmA#+w&F`H?e)Y85{9e~*Rot{T!R^bXH!Ww><0H0})sx)indWLZPlJ3IrOr``Bu%)<oWCNC_85ml<PBhKe8Zt6p;LQ^H>vJx7@s=dOJ6cTWPgRG1LV?>3X*azFK!%=JFwXc$4RJiH-U&oeTjkaI@WZS!JJ9wMh77YFUf?z'
     '(Jsg0AuI_=#RYCGxXXDd#*&2Rq-ZSi^SwkYC0(P4C%yc70h;op$vD@XGCC*^F~27m3coU_AQcsWP6R-OoIPG=El;T+<TyYn`uqafbS{oMPY9cnUW>Ewi~S)@Wzj0s#kocyUz)c-R1dDFMYzlYq&TPJsB(Zm4j8hLlq&PJ@^y%MSi+SJQ!;Kh'
     'a*=bV>vO=Xf(ho93RY|kyMqr6XZ*v3tgeYLH%Z~I_FW6yTeud{zIw`BnO8Fol_e!RaafORIo5;NySv)kNadPp9^fU{ad-{Qyogh^S67QDDZHy=XziOM%EH;%9dS_ij35%F$`%CgJPSx;=3PDTjO}8T^(|Ln-q-GmRd4~HKI9Gc#lB7B^(3ty'
     'u{fOa@;nzy>hSTikjrr{hvND|l~@anHz)Tnw_Xuvb`gbM08698ie{HHS`oMT?Dm=N-u&P>W0Bq=2dhw|44HC!UYp&t&@M_v%_)1lzr$YLi)DP~HlKpRI2)*d28~xA+OJ-}KRLDJP``z1>bm>h14j&W{o1SAuv4S)Beh3OuL9zWnHfz+Ykl&v'
     '&1UoL_~`wczs+7A{q2O5*_ZA2$1mQ#e|h|V_Uipx)c%pwsUTV2fmu*X^qIdjP@#0oD1Fugkxe~pHPPFXzr1~aI&B=klsTd^gn)_8Mh@EH%X4To&C}<5P&cc`-AkV<kfsP#MBS3b<V-W564V1XzK1j5^)Scq;aqkfU9%mf@i{gZX0BIir9wOA'
     'EH8ayS9~r$JhtWKW~8#bGUi;$TZ@I9<Xi+x0v7JaaWDNz^K2WD+D-$-0|X@h?%E%^`hyP1vm=4C3kAJV6|7aHkhM6KdFLxt`t;c}baQzpN_vSV@og2Q?8mkGndtSOOh4C3Gu2xccks}RF&_x31g>I2E1Zim6TrD@(fDh783zm3pqL(W`P#hb'
     'mW;Str73}_aKT=#8A-+c@(bT6Ng*}~jlrneWRXQ{xFn=i(TIM)fgdgBI&L{}WEWJWi1A6mH*GB0V#X)fWz70oj@^=VN1tMY>Z_$%$jyPQ+!i|K=9Di99q5|8$&>HtJUxClp|?|g%~2Jtl?PjCRvIg{2Z=k?w`wT0D-VFFyZDlDE_?1sP%Nb$'
     'axt)0Pg0!Yq%Y)SC@Bu9&4iCjl777}IfA8NJVX~AQ9F5C3d|O3#Thk#QmPm1DPD*3ti*e0^qXzUKTnQ-IywFz94PAuv(1M7z|Gr3()+wk6hGe*UvIuVesg?!>@asd%Vu+b<^1Qr9KSy%9rGqyIIn+l+!HGD;#9q;7R=J`#{cRZ{q&N4efzJ@'
     'o7X?SKE=N4Caxhz+=#cnBlzrjZEA#FIt_wkyjn%rN{qX0zK&HA(ENwM_lT*MW*|SllOGq!W>$oQdZU}UAZ2`$s+N#jkZf1sI-6y8n~<wLd2#%t_2k|06R!p&>i0eZG+o{#W&tM0w#)w4f~Z0;2NuDIw-jcJ_-z(ypA?%Cq|I}bP#ZIBop2f^'
     'j##nXu*jzs`V+-ZOBlJl>yD2?&$A%;^g_u~xa=8`kUP<sCP+~8;&Q3J#iS>+zFZh@Vf|RICUrt!T2avqaulqWQZGNLCYiyLv2xj`wYhaP>+es$o-i4za#cOJJ)3;IZQ>et$%JG1^Nrkt7f0hbQorZp`8O=a3k93r=-vwzc-yQtIn_Gx5L%KZ'
     'A<>()IA#?d@cHy?*eG|Midkw}I&c2`?&T2?lcJ-O<5TAoCh~bVN&SaYlICr<UdzdU=gdZp*^m<peN0?mS@<;sWf0aT&q_*0KaZ;#60<=ssi0!e7m{R=Hd?&(w?K<_@<x=2n>2M+ATqtefp)p!)LX$cLN#CFz;Y=Ozph~ohkDC4Yc4H}Wvz`!'
     '8fq$MxQ(DD@;y#zhJhh7aqWcgtLSsxID;BNn6vQCa!1s{o0eIV%{peG%mh=giY%Jdx*TjB8mc5?)A&^Q$SAkK=Ln#g6Z(dBgo|gW^aS2T-V}TLK3uSDAP(-DVTd92I5e7Ld)0CoF2)kv8L`G!m=OTCA&3=?G39Cfuj|5rNsBG4-z*K6=T-<b'
     '<|C5a_s8$vYA_<k#16^LMr;*!*DJGSZkaE{ufq1`t|`~U%`$8ysX>#Wwj`1*5DtfDf$P(7vBk(T{Q2Q5iLb&$=c6K-AXw~e*J*H$9oiy5Nbw?U&qV|~hVI-OEDX<x`J^yOECswkZNA`#27=#`kwowlevF@2QO2*7qNcinD%VWHk6S{m)cPE!'
     'wWo~j%PC`pAcb;pZ<fJYCF3Tc-m{cCyjLHjhueN%{TWHZw6Mj*)kQ?2LZ9w2=IhAhi43nXA3>~6`WW-MA3zGE+K+pjA|M;h_=PWNVfofZsi0Ex>0#J%k|@2JZD5?nXn|`eI7iuvYK0qOY}86zcv_Lsz#M6|9&_eq{vsW7(0;ScW^y%G%f6Rs'
     'tnT<|!HgWMjV^F->x3CDA7|1H{g@$8M7`Kg>A2(R<X#noAy_sSS%_)OR$Hwy;Pe7)76PXoSGEpS*VE4#Gw+jxKBFU2avTymlLgngal8{<j);?!8qCpf#ZYuhBRTWJLe$DS&>=shL5;iirkcmSLTGx&=@1+o`(y&kpFPDzaN+Vci<a$Vl_ep&'
     'F$jS!)<pU<9(O7!?v3c&d3E&q&B;g|+k?vIO}sjOIdVS1r^MgM%Kq)||8PD%X*o~Yzr>MwtuDbz?^045NC5kK2+gB6Z=BQPlhYID-O<U(G4^l$U#!&3h5')),
    'backend/app/engine/emc/test_ember_engine.py': ('7974bf2487eaf86c', False,
    ('c-pmn>vG#h*5H3VMSn=840vFM7tyxpF#9>NJn=@BT$VDI<+3=S2uT=`07HP5G%8iiLwwJ$4>nJ-=hlsG0Hml~T!~GBjlP^deeUP<SO4|RI$wP=P10}T^ov^F6<1l>+xtpQqx0)HoqZE6m+;GFlE&Y}i}P=aI4>sgVj8a|{Is>aQ~&w*|ET}`'
     '&%fb6b@=i7!_SlVlWx2Fs@-XK^mG60-HZL+>p-3T@Z#{}`xotQr~RLQ|G&MjV5q~7KTQ78QQjeT>xJrYmJ~^rs`sISzn9T6UJX=n6{}So%@wseq_IQ(@-a%I%Xp=tbf$P}bNDe=#VVS`^x^_OyjU;c-_><osO&;n>zF5BXcfiPDqCM(;R`US'
     'i|9I5KP5$stxuO%NqYM%SG;DGui=MKMTLq~o-Ee$sEB9ke4d?OD?ft<MFOATxA;6uXQ5iIl5?2QBKwl0mnuo~1SS?o=T~Zxr0XIMS}@`njDPbYx{2=8k0&1wLz(|H%dTl@S4m!Et2=d(%;PsI%~To}H`(f%K2KNKb-aR)@fU;ygDP9i;#G@a'
     'tn}7CWn=e}#WGtJD!<G3E>_t>!D@>5wwNbVB|piN1#bbjngKM5WD)B&_?>@QM#Yu&@+bJZrw2*b3)qAxSLt$Z@AKiO6E&m;{$zqHo=k$)D$cX{m)H+l%V-s+MLyae@4@6+*l!EK8m|h!9jd%o`P9QV%9G`KL9oYjfOWTIg?V~A`O?v|AqeEO'
     '(*gpV&6(Qr=PLmHFVR39?zg*2`3Zn3E^<P-!re{SwN+jO8>Y}|7+Yrb!_mnPKZWY;(c$N_(@-6q{5e#|S&>{I`h@`7J6JFbmBZibv_7ry{eHWnVO$?r#sth-;%ZN~E_cJqYl{MW($i;*I?q-FO#1hC@4eit!{gt-ccvxS`O)tJnU)0-8R*0D'
     'yTiX7!tNe_AF9(2@9^X4+2N;9T`fYjSUkOVq-nZ$M8V%_SEYA3?Ro%*2>+JeD@3`{Kay@h`ZT|ZSAgx=1ss8!s|-lP3|Hv%zW4s^hoe)VAfxf#-rg*}Q0G_i`L$o1hboO0K)bVR_>>j#(DQ=99!?L4bXxcqo>KSEfaI!YD!G7WDxT-DdWIc7'
     'dr<eqIsAoPJb3C)ikc()yGNRX{RN{zr`K+e;b(XqpAhke52h~|F;o}xb$&HGTdm`OM(4)Rh9`r6XbmlZ5zsG~IS?=)<jhZh_x~8kz~O{NPGg`8GooZAC;WrP-unm}b=Jbat*!Qhy|bTz3!eS>bEw{b{s6yzY!O=Qj?Kp(-k<#)+4k)+0nQ0{'
     '0tYJwK5<)l2#gd+cb<dTk;B?A@NnvvQ{ZnPhyV-AR%&t!>>H$+)=!6jpPYb%a@IOK`3e6y{rg9FAh<NSZJp2KXa$R)w-S0y&N(-s=QDi#u?2I;M=uTr<8t%q=WG5Ma4Wfvb04}1$`+<oPE!Il(5d{2fAmaSz?tA2MC*CsLyvb0>@9>D!2fU*'
     'COP0FKl<2W$mj-ytXWj}lk0#Q!p7jDTk9oqcK;qa8>m-p`~ycKp-Cmch3^(Pu^1S8yuyY#9OigtU>5`r*b~FeboOPSuBiu@)E9i8#{%?Q<UYP}c-*>K!PiN&203vu&n^KoPR|-10<V<Qvv+!UcJ|@;&qxvOy_n@oZ=k&QAZ~gjXHDYU_<W7e'
     'CyQ(r<By--emeY&4dz*q!-GznKTq=HU-1OrcOK;OU<T8`haeUf@aX;lp5=se69(*r#>S%`I@|U9`Td1=zkDcvCqOI_3dk;6pWcED@bIvAdiM70uskh9cv};sH6$t-`Dkx)j3ltFY2Zz=gdZ740ATb@zWnc#?@tZNYRtO8k!i5j<vg4E9uR2|'
     '8Ya&@3(+oG>lAq8wI9eRX?%n7#47gJX_3qU5w4Tva2_qDvq&LIr33Xo0zxRAc%F9#WX2Y6VWtHM;)=O13heNudP4s}1N@^!BltkCV(9%Uy8$AW-dU|d1PlNW#Z^QHStUT`68JH_Y{B4sV2=Sz>Q6(}p|5#?;5}*`;qa%l7{J4ipFpC#@Q6d*'
     '(;E-1+0<iz;V2008G+6^*ht!E>RUyV9gkknR(}8Xho1&x18F!eGxxC2q+N2*Kt%K(;T{YJ0Kz;@xd-(^B@I*|FIvlWK}}~N(N$O{e}yy7XgV~6fS<RLJcDU0fD%BPe04qq0R8yk^z7vG-{E_5IrIvF#VRh=s}x2Nl)w`P(Dr9C75RPEx{2d!'
     'fRP^neEP&FXX?L(q%ruQLcRo=)(us+uW@U-PUbV8NcJ@x_u+AdS|DMYeCA`Et>mj<m3#vgp;!TgL3NNP8IT7!Z$p`32#4_e;!>uGL%^2OKLG!;)_Y)u$O-is0lg1?pC#vouPKb~fkldFonsGz{P_U&gQx&eLBx81SjZxNs{q=W^J|OCRpoU1'
     'dRd`@&L<bCoTmZJfh3vaB8hR;@B#OSl+mFKlh5OLIi%SHg5P+4hVn09k9^1pjSw^}s+4CLV9u|CyoQrIZdr=B4>JZX5y!Kk{^31*@%1FHNnN&}&)~Ek1bP?g@6FQ>H7=phhj5S$3{l~Vqgg&A(h}}%lnMkR@Lf%EU^2emqEM}YW_y}=AOZJ|'
     ';qP7_cI%WrAVHr;d0~D-*>4@l@BHQAAu!--37+6Tg8rbK59uc)*z?Ihv*{lFf;f)L@SjJ)Kt1WtSEzpiU~f_Z#X#YAf?BR-8SN~H%PiEPfg)GyWnchx4KNOAP6Te5AAJrj1V-F2@8Cjks^)?HI(BG4VAfflhUb77!gxf+^~;lh1S}eL#sPfp'
     '(zNs>1_nTZLu?2IsU2e5A1W)~AS1EVxSNPj`a(slkf2QYhY8DwBI^{k)(6UM1VRDAS?lQJY?Rz;j?a>#rt=FV)3cap$dK63`=hsKlXr*j-~N1r)&*p{*}53|fpiOp?<7<|hUy5&RH*&}Us(`8zlxGn7z0z3WyUy;lH$i!ayyb=$0HcFHx5b!'
     '|78u5if?nb1l~mDYn81L4X%M}{RG@K0CtOdFfJ$vEUcro`aISTqeL%jF*dU5U!11_lDM||7DfR^gShomK-|V@roMwV_>|>i0opY;2<ZF({}mW9eKe;*=0reU!r7WwkVnuM$YX;Uh*_ZO`uv00GuoGc{vKU;izJ=UK2PqG+txe-trz594_XoY'
     'xUm-O00DvA%8W0u*XAvDMJ^J2^9D>#34>>0DTn3JoaL~8K<^-Nz4%Uzd^TQ&WMN2By+nZBG@A!wEn0yNHw8w!M)WZHy8kg$GF@E9Xn!oQ`9908eTKuRl#fW05dGn>A{K$HE8xXO)7Aod2b4P;!N$9i&oyzpO(!C#N>ta#4{?X<@)MdpVezr^'
     '12S!Z&Is`fmK%(*6a7W-4t@_RsH6WtD?<ojUgfgF3PQrk5S$F$IZs<tv|ty0`EG4dE4?V>daIEa--5n`)>?18dAWk!FvH4tIq(x1%@J3ERvH(R?83(p(gN5mnZOZy^_cd9Uy3{V#K_~}LG~-NdqKudkRgFAe4}2r;X%LOuRs8J!}VTe%6vwm'
     'e8TvSbaR!vbaUk6Xy<VF0X;$4+cX-@k@dxM5CL+WH5u$$q<vr~2z8pjy&6K)72@YA*R+||cC*SrE*ANS_jmR9;r(mGM&@iujuPAjI9hQE9A8~Uz~M7M#E=Fhzexf}fowBJK?!&lJ|y_FW(7|c8H!>53(qxiH$VlNTFAIEMCx}1VwXPDB!d64'
     'PU5Ynde9w<9Bhv0aAycITS;IFC^Yzfv0+bmnPdZT_mFXou#ZtFC{<f(zlze!*snAKfumDLK6s^#vPj<|DR@Y6X2nKi!F_EJpnVG)KvpfW_U7si`tVMV$X>W4{<B0~^jm^dKGz3DY=>u`tcD26rD<SZ{cc$KrA~053mjR~0(^CW?-AC)p_xqY'
     '<XlgAFI}P_vp)Oq@sOtjP1SHnwv?qOQ$0L+=WQFXP+udghNMlP{&aLWIhCorP#v7kv}stH<2;VOz*)AbWQmiZ;7!OqRmeL}#qBvm-q04HyHuyZr(K#CjbAq56D5$3rnz6CZSe9Y3~)yYNZ9#Swc4G|UIXDJkXhDf|7zhcfW$Ba(F_hNUpeBi'
     '?~yCeqvwC5FiZqyo#ua-!2917A0yJvd9pwW`1$kek|>_QOjhy>opA&j%nXnrV<Km}g2^(Iqp=9VbSE+l?Ibc{bs87I;V*Lq1O+8O5O{%DU>AA(Miz}C5h^42b)m?kQOZ)rw8V-PEFw3?f(F_is{7l4x)k%kIVr)n%s0sFbB+6d+e-2^hzKYN'
     '?y($F?Z_BXp|>ymx)@TgwGowi(&8-5>!Bo!x8`AaKyr6hD1zJyeFnN&w!2H>`HXu?(r7-nerlMgZEf7X7KC8n$b5QDG*P`S_e9qw{Y6X5fEUE9fJ>20Zs>LTgI>o&s*#?@L$7@>Xz#;U99QfK3Q+CFm7YOXW5n0ua*JL-RfhOyUPLIbs^}6_'
     'B@SSyc=WZtj+Wb8fldI8vYePQTR064iG2_IFIQ<9a9!mWrXYqgnKu)Lb?Q?SP>*J^R?y7afqp{3ctojY_|5P9=SX=gQj~4JCaX2IX*6ORi!>=yetdg=<wBPO8lL5FpmU1YKq|0`&Y?f8ff-<tx$2frr~#SGNgE9uYm*<0#0UYW<Q7RWzYHY%'
     'zlPM67Sd+P#RVL<2$+dGKh}M6l%{U3lJhHZAr+Rf`U?nTY`^ASK&V(RW271D6h*XYGM}T3X#i_mpv8WsrWl42Co6>>g}|%@zo87a1m)&7S*#a+rv+pmzNb+-DY8ilkKh~fplQV}l3iT*5h&8w2Z~bsNuPzQtHr`E+--ziL}lEFHD@h6g(%Gz'
     '0ZTZ&m+khT-JLxQ9%~8w9a$7L_OvT@4*NFq>oRy<GNkEMrMR%hfUSlWQzdoB<>p2Zs!8PM8LGlVgD;~9B`ItaVIz*e7(dA#C;sSHz0ThIpO22v_w=BC)t|3)NJ$)*7AEw8!x0`3@d3G=%zv!ngw&or>&8Z)g>*wH+2QTgyJg%)WYikIj>Gaw'
     'MnTpm1kJyarO%$(P<h9v$F_5*Mwbljwahut0@Z@-CP%|Hv@Sj10JhO=j6ycHD&Lu-i36=8<T*C>6Yu!_3CW`{Gn7V;wJ7>MJTDmyg#vh1BpT3qK>FF>>qvb)Q(sRXfF!DWluF<J9eaL2z_2~_9<}&Y@Su$+CDkrv0<@y23<I(7S!og^_Y){x'
     'e#KxyCJB;RfotlJuz|YQ2PJs$ss?Sesq!M>ZxTNp^)|p?T&vKEEnYl*{MqkXkUAAebx`r<&ckY-VXa5Y{xAhGXsAY;lv-PqS&hqmj0h`6w-p`ih4OD*ef&>AMVkAlZ6|VakEJ?MkbxVsWdvWPm<Ei-lJGo3u?6j;ivnX?V6SCEwkXUY!IboG'
     '>6zI8_e<J%{;Rd|+NKkX0a{4F#_GA=OWOYV+_$wTP+4yAuh%8W5Y}a5WEHm+<BY4X+}ip|WrJ*m#o81^9++gvV+EVHs7oiV)5e2L@V|!-4{X<FL%L@7^dmlpGkLknKyp9)_yf~7OJt7}MX>eSUqc@=Id}|H*%u%$c&I@pyW|MaP8%9CeP3j&'
     '6azDt>w<(Em>hzr0(}IC7^>hC#RQm-6agS#X_k{@CSRGOQB1)&G~pN{3%X+hCZ0$D$aAJ`7;8WuJXkK`vkpc`ZUduk-a7Vy7pnCNUaxK{Z&UkaWi?hGmZ9JUQiXaSq%l;OGm#B}oDh$8pa*ktVr7{-*akEz_&9(JL#hd4U6fyg1cZ{V`c8E_'
     '<pH0rSEM?D?BnMs`{;Kk^>@h%5d|gVzArYke%OMZJwi_uE6LUlI^cYcc)|n%`<rIPm8LG_3(1vFtN|AY+yURn>2xnLnEXA?J>_tn+M1y`29%)>)TSOxhf2Z}vWYK^6H;_JCK+%BWcX0^(Lb?L-^UTWto$AzNq(KbQC?-+*(yNe&=hedxK19_'
     '<H!M81DaoYul5O1?!{DNEN9r_0qM&<y64;IqJN;4vR6a0p_#ryZM$#o2!5yc0^1w8#4W#12JBNLA9T=yv+HB51aEL+#X~$)I1#=n!aMdgO2%+dQ5eTlXaXLvE0PnXjfe}{*tunt8qT1?=<%MRI@xABY6G6+Q8Gi0L`&36fy@!WC_ody!18&X'
     'X|6<OQDzG_5&P%q9L@&fm|0NhD_I}t0fK6#n0MwL#RkCE+#z9ZeTn94Sa-#5z|`RW8pz4&++(SiLeFrD=A8%J)_V+!`S6!R-faZ(HA>hRCL%8aOv`t5*cQDCjmwadYD7sL)FJNVmP6V{fTtM%D_&6ugrev+P4MU0C39y1FM>Q{ix>;@#7f5|'
     'I&*Ye60M_?KO<6jqr=ai#~wbp<%WohOW^5%i$wq4og5!}rVIRamPD6?rXI~E$5>BaM{hqi#%RzRhxQ<W(bG6op(eTu=CHXyq;n>Q9Q&$$u4IJpbCjBwMP^Cp)VS(^msT~G>%B+)=;$@&UBm_K%Zwr+E;AGEc5`)y0dzlPX&Rp+?jNpJ*~)w1'
     '<73$^CZZiojLG8t=MQDn4vki~UQipa{c6x}dx8DrV6fl!WZFnRMx+*M*;7~mt(dt>4X0ib;U|!yU@uW(eA0BZNRkVLiN_SG{d&-5zcEc$?1=@CYOxW7IxB;S15C2BPq_l<W64(6LIaYV%mDDhs>EAcGJyv3EW?3eP&)3|)d7%i)D;R>M<~$u'
     'LKyDR{P3*62T*m!Mhz$khhOtxqZb`!>DXzTar%C(Io8?$j*s%$k3T<<8^exg0r`_i9EZ#sMUmsJ^JSLI$w}jT5hi;~iMhd2#K1a@kr8<&*5r18_6=ZpK={$L!OoiF?`hH?yn&1qzeL3X516Ld4$-Xkb+Mk$VQ$wT+G^WL5Co0(w2ioF9f>+Z'
     'irG+`)XJx?JnJmEU@GHb&iT}ZtejAM+JM34Q=E<aJF~6xR;j<?j$s4*e*8UoP>7o~y<8eo<9J32IW5ImAd(@BeV#0sBneB#90jt8It?din&cJvX6bBJ-L`a`oB0*Rns_tQ$H_SnYENL!ujpJy#0PFjTjv>2JQRoX>#lK`0}%FTxxzR2{I25V'
     'JUYjNuX*hpq+?X*^LPafS_%z=8A)e^fX{O2zzg-_h7vL+^b-Td2$&B|;yEyF@94wv;VH8RdgyWdx|yo{WV01K5Hwsf!?AiC8~$>Bm7&h(vKKaNY5_!ZQQ<Q4=wEjw@}e|if;=UVQ#=fQC7P3t2M~~;X5i9hShAj9kus+K8qZ*($a(^uo?U^Q'
     'NVXUg#*dMBI@T9oJX>?~BFku=mlT&|#gbqM#SK#;$}PBWiq7UuK}b>(!o4SPhVT<EoPHrBzkjevh)pvrHv<t><SnH&UZ!R^ueQ11zw`K_;7{b(!-zus!t>Kcml}@0MjCIxV)W-2b%`QFkWANXY{+kt0yh>_?TY~?I<(aHD5{oL_87TBMzEF!'
     '$D(=6vN)HAc7%`)x5n8c9oF6r-KE2yXjfocd^ioHz;HOOhk2tf+MO5eJ_%0rYuo<y<%>@DMfafmwcGeEb2&2VvZyu!!OEw|C>F*7D<Ex#0fkSEx70|>jtVmLq?s1GH6N10N=InV4nwNN64MW@ReZ6|;}PXN93GE=K8(@&iFSeK>Sa|N<4Bi_'
     '_@+FE5?}9fh1Z~!r>L!g;89tD%##ig{AxB4lU{l5F`27S8e+|&!q=~FLeXf5wHGzljQ~b^V^s(V;=N}%WZ+n7R}k51g9noBjWEC28w7~3w`Gs)84=<VRl3A9qU!$8oKP!=$sk7H6x=t+Ca4309~)PcK1uz}*lh+|QGvM3zyQ7kG|h)T647C|'
     'L>Z7xv<vp0K;?9g)2wc&w?)voM*O+I9;h$u8z%M5XHa173Qa+x*1kBoIoCHv!`p1~XW5CS>ykfPf})>m5|nvL78!VINhi^2j{JuxBRb)MP$F{p=6G)%Mt5jE?X(A-t}U&g9Bw%#?A|v^8V4k4G$xrL`DIySATHvYC@DmdAm=M92P7<{w%!^s'
     'wdHQ;w2>bHJ*;z7IY5n=<!?;J8d6=cT^q}H-GjgY1PF?Udo&J=j$8Uq@X5%(rI^FpQFm<F;G?mSa7^H*u_y1|{vA=~CStRokYP<9(4{u&@H0>RC%iD`Pe>48Cq1iegIFYdv4xBciH7fKzJ?xo(IzM?gLlCT%p$7p#m&}O%h4c<ELJfY$N(q-'
     '@)CkysBFGX+&ZENJ`lD>gMA%wMroiD@Q-;5_<fV-UW*L|DZ8Y+A$FRW1eP8-VZxyZ8)O6SLW8Ipn}GTxb<cXIP$U2(>SP4S=^ZTLW?)bfUcciAM1z-z(Kk^p0s)dB_HdMe4ok#ogg@J)Vz!bn=_MBJAl}|%o4#?Q0ivyCmOH9~^}NL!&2e0S'
     'V`k$^_ZS^`)-!8jL<QLq6H*Gtt|5Y^8?L-z(Ox7dWT*jF=y1Se;(*%%J4p1jvzau1;66v#;aHpbcGXln=%&{M5Gh}c;z{0}P+hT6@sf!I+w0;vkf>u#bi;&XX!l7;jcfQ!E<TGYnwStx0!ulzNrD*YaMqGO+H@6-ItOs>-Wd5n?5-fPrJ72;'
     'VRJmIfg<Nn92lRbcGsMiOB5pHB#@-cq?vqBgZ9A&8m(as!1lgBIl<&IPc-jfC#rmWGWp@hw;ztl8%p*!A;(;31u*F@H*jF~!(54UN3Tk->uf>0r_1AFlS$k_Bs(meQ_KY(7G4&U$<pKBLQ7jb(}zSyD;nvj$d+a&7s(7nY%S=NsWyAN#Y7>M'
     '+<S`n!6aBPk-Ro(Hc4(<(QM{}guSUVdCh&&GabPySiEqL62pY(k`v+5B!4uH*{h7%#a+;Zz(_OAr>d*Dgn(USS1t}hSlw+SA|u>O!DdjNoY3GCa3#y@PIf-rDZhgMok4$}44a@c2BE~X!>JN`XAVd?2ev{+W<4@WH|*LqzW3=J%jPgq=L`Xm'
     '`2c-5o_snv{c!f-<XBKr&d{xn^0Cj32b6vC`SAVEr-$!^FL*o^do+sms2vj%vmxg}dq^3*m=T{I$pJz8b+cnZkKVurSx20;h=&U^v?m<Yd6u&tIE0LRVL4gH=@8n(gu16-H+iM2<rP4@jxDcjz_}i)7>+n1j?btV2nN_#MWUj($f#mQ%0%A_'
     'Z4xD#?<TNTfr&q&e1O6kOs2?3p8T@2T;Rgk+Be6vvkQp-02+p#5toJ~w-eG4hpM~(q$E>^nX+wA8$HluMB*O|*E`rU!+n=X!IQq3U6xMJGQ5GiNgUpea5DDnCx}4ZMmR|>2OR&AMWT()03*Hx@tMOi`=Nq=gDT{ZAs&>jovRo~3DUU>^1~OI'
     '#`4V~Qny_dkxG8D!XUj#YU!&xK(K-d$KP)ryH^`~f3tYDuNjGpA4s1?iHOe=ws)WkEII;Fe9cPUki?`p5%P`;G{NYwTOBDCTMk|_N+E@i7)a{CQBbrbrX{yKGPhu%gg4rEzNGM@l-ZEjaL`MaV@QysPA_7I%P__gwLkrIayI$+;q;WHH7$3c'
     't<t6sRf&vuZd(uIQipAde7$ueUz_w-!*se1)6oP_5_1~)O*ES<$W;iK?c-`0*GSQI=vdjjLEZTsX;~@Ka3G)79i5DOojp*s?(2wtjNlsfwv64WQK^zPaJ-Bb-!yf{D6ld#%=Y8&HZ#`iNrW~N-7>+td|9eYkI8y{_7><Q7xKHzMDyvifg^!N'
     'U`MCC(II!aj=3{7E^#NgeRQjR=rT%Ps5h--(;AvXW&8o&U*CQpou|PlRYB4w%T7bA-ZrC7=KxT<M+yo}E;OYZ_4clIX3oEc>9qT{-d#ndM&u#%?S#rMH#EHWx>%y(A=sj4_c!a=s}3hy+L{?oL@&2R0^?+QH-WvL`OR3}FrjvJLMG0{na4{r'
     'k1ohW);wGtN&CZu>;$_^<3Y}QcbAEDjnjJ7+kTApUujN9fvkv)@6HYZ$>^&b0PQWN6Tm4z6#2^*v|rY7PFzM5evGaHHh7m~!71q$9_!NuazY3C?`bnbpS31X=Cv8GO{R$68?hp1sy(Qi9XdwsD%*9r9p#2|Bg;0yf?d~Pd=ZCYl!wp?ilx(M'
     'AGwa4xgMQ1;XqUNh)aR39+%UCPcO0BN)cUR6j6R2%|Q--DCO|3ErX*1R}<~eK^=1yq_e}x=}#X%8Dp?vn{H-FBem#ha-nS+J>uxvHroxxo7FVUSm6aUd2}c%mGB$>=>=s4hgx2SotMaBBR>(lYJriW^SPUmAr-ggi76mJxd`abaV+WV)h4+P'
     '8383FQs(R=Nr$bMl14khS|F``tZYMNWIPlq%}0U;Ih{WrzI`X+3ib%6XI$})>9f@tbnD}h&}<EOuw}qLdeJ=!_?U=9)1mWP8`1E@_RGgd3|Ug8I;g`|yT54$sHxOv0Auu;X2388jrg^m0f(PYmgmK=({3Rb@X(XXqsS+EgAAN!pY+$4o4fDh'
     ';33D|ZRrb>v88!ub7y3d(4Ao_H+ROLaP@>PvU-^wXacV`_K3<}SFir;^V?68qm$E90C6|iWe5f^K774xh<@K0;>VMtcf(Hqkr60)UEbe}K-m0c!}h)A-7C#I8*DucB<y8>+X{LHNQi<o!v2mU7#Lwx#Mt%o0?9V1((s{@B71&uxj7>ly|t9-'
     'iFBkAFuXaf%aEYWFIObfO`g;)$71R%ESAH@fSC6{5+(27EgS(F`7_L@dL{*bR_wCIrVmawmEpZsx>iy=l8fV7_VAqs|Nr((EG<i#A|JwxYDrU8!&_-sm0dXps21d6JYAM03%i$ujeDF40;)R(@d5zhTPDEL3RR6Uri^6?Twv>)IQ1y)MGM9y'
     'vN^<bf0ukf+gfdqN5pg6C11xKvKW|*l1a#U1r$bwh28TwPB-U@by<G9$w1J;NMBPDsWdCt!c)#D!A408)#q>x7(#@Ti=s5}ETc4@lO)G)HJZk&cvbPBwEIoW<~3UsYOa=Q!wv>QH3b&V=UA~%*XX&e)#$mc*64B6sj{lgx2kPt`WV@VAdg7X'
     '60nk#$MYSi?n9$(_V{FSeE8SN;qlq$4~M5-!@RvS>;c^-%Qf1DB|VSL#nnA5eGv;3tI2Fk)_Ou1IwqJ;H1ZabxRASe!y8Uh14$846I8drJuyvdt=M^Sw9$+GfnC7tDK_-3>+|1uGHRIpdZS^z3aP4JU$P`BChu;;?#{Gt{rB4RM)C!?nZ!cC'
     'y45fi-yM1~L3TEoRCdAXGH^s@)DKxX<PbKF>Lj(b`+&(!6a>nFqHTPLk%pwx>L2Bew!G142Rmgz8|AyA!{c9DDPC=>Ip)YxJnylO2R49e@3^|xp`{O%Sj{4nbn%&{@g{hbGmUf{C?;v<4>W{VH+bRp7%jN`5w*B6n|7wK8<d_+%~*Hjge%eU'
     'n$nUURV+n0!zQwi&m|{ZWCjk`kqMQSoQ*qU2d_8USF|~!x)D7(wbnkg%iInEV44}?WJMbw;&B>O!i7vV@3>B3<I!#nO_uX0O=F5W5HV#-R+%<cV{(|MoywMg@LRo&Rb@INM?+*B4Nl1f=4$30fDkTM+n|vbZ3_0U2KZA^ILkEE>`Ze403X|A'
     'Ie=wV?_sCcc5OwqT_$~sQ<WoZiDf^iQns<ClHEt*M5<>>;`3Y=L_}mLS?ah3FRbBxCCj*W3<xd)ZJ<%KjPA=eBEL{^F*RUrcE!|yk3y_*R+d(2N-TSV?Ni4|aQ^Jjwe!_nNhH1Ox1Ve_wJe5@*y%`Vr%Mbll9wWq-2h!(Fp3>a1CjkX;a5VK'
     '(X&Aeo;=T5{NSMYH>HJ-pNCdd-LBFer8L^{GUgO=cuceBxoUhur+B(-CHX~?Vtlz_kYw-}kuZaCN2o0F3y(I&9h1ga3%@EOkt=lJaSpo)RIJKLyo9hOVO0+7ufQ=(%zGTgI%KK)!!WGZZSr}RL0+gWuxM2#lH;)(*p((E&P*(>Sj2uo!BUo2'
     '^p8NZ3Ia(j9o$u`0*Af3O!k{9<REuPK7e(Un9fT`&Cy$60PhZe_;89bI1*G-F4il%u!3nQ1B%qEBFhL|)NYHaR}s*4;;q{zcr0(?xRy6jCX3KUGWz62r4(&iR+T&e65OxYTW+azGF|q;|A^^=nB5DNy1JUw=qHERZJD#q-y5p*%MXoZ`q8Q2'
     'X7<sknWO{*x@uzQ;13~#rfQ0$s8Zk{-JlkfS16Rh$#kMHU13MIOtO?N3IFtvRL%0Zu$;YPyN5V*EJsl7xcBsN-!adlA;Dw7m$=<D$%G~X)dZPRUZJix6!YIUC2)?v9XwhF9gN07gX{Fs$o`Xw-11P5Bz-*Zq!#zj!KY~)&vJFJA=H0^4`r9A'
     '(+=y-H7;6@;Vzd|iA!}yaHPwpNtM+Aefo79!8s@i&L+I0&>GU`4yq`Yh`yG4;jf6zZA_S}g2G|dzwv~3>nHrzxRQ4bkorBS0LANS4W#OZE)A$V0-$}+tX_8X5;?7&#2k{NOD2Tw9oU!a_%44+-r`rKjzVN8`VyPMRT6`N*+g8=(9kx}SfrGa'
     'Rr$cKrmL@Q_^vL58K*5xl>}IqCq7}zt;|QtX{RnrNl>dA44W+h5C`5yA+M%4kQGhb@U|{b@Z;wV$pj_Uwv;F~7)v3pRY>)EsGZr99QtiDL3K98q?1n9RGUg%-lEJ$kNCPt9BU$bY^&g=Rq9(a8C0=-!-(SMwv_a`Ue0PL-hhBTG?X-HOj4>v'
     '{|k6M=l(pb80gAmoSCX`k*i2#XeX>>Yr8fmy8@wJlqf1xPZ6~OY6E>^=Gcx$9|K@H+I2qDF1UO?G$~4RzEH`0PcA29-TE>#lI%SG63?GNZT9!Ix3(cH8?SizqJ}z0$`Y9MFkDk5qdM9C5+1`)OEa;hWL04|BhKlXBov-ley8Ys35%QP65}-^'
     'I@wMdV&`Vj>Y7WSZqii;qO4+E>Nsej?y!Z-@9$U1d~er033eY74~}#^&oWMRQYU8#t(RpcoQ~nJG(BC?OQ$Uuj~c_<sbgXl8Pr9rrBb1;J&U<_*&2So0*VggCYCz^00vjt%^R+SjRo*DrP6sBH|XDSLVBh->~1~>bp&Iby?kC)kYmplp}^2`'
     'KXJR{68BaPg%cbtE#_amv5OkD#~MRuBRNnZRQFbtUcgREC!Hgxr(MVwnM}|q+2A^83QiV;8;Ji4#i8@1G<>a01Z`fDdQm=`(lar9V*H%cM0L?Kw8#X|>+%OtzjYuhO7y<JC~rL}>)s%V+hVHOX3d#r>lwCysU93iWIj2ZsYntQldldaVUV;H'
     '9SSX=3H$=RAo~IJo<4TyY6QfZ>R5n5^%d)RsP9xKesR!Tg{jA$e@;mw)2UljL2I1If_3?IeR-MIP9>_1Bc?1fUPXb8oaDhsGbL7Zc}u7a&pp71E9X1}Qc{fw5(1o?eXF!#O-nrjU%@wQj`#UWHzEH#8XSzZzkO$~Ad{+Q(7kfJeubjOCI*+M'
     'iotHKSGxhQOH?YfIZ>xba-mxaXiT#k@-LyzRMr5YO172I3ePSiOKY*TlFBcHG4P3!ut%N2_)%+TJ?Cee`w*)VHcuwpI+b0$3bIw=I-+>0zHAkyW>_v&$#rpFBi(h^5!zj??{*(gv+8a32A61oiw}jP07)#^Gzp)?qmjGy^h`2^-hF0;E-%9C'
     '7K9BoYNhhT0rn#vWgP>Byr2OYDxw6vV+T$V6S2c5G*|J{X4Sv$TrQIv%8(Zmw)L{r-o^dvS_(D?ytIuhqNPibTPJiW+k~Z8Qh+AYXyvckHs?i&cQojat&&50n-6lC8k5o1e#*oaj<dDr?idL@UYgRjOVI{9E+42N&F4=FV@%6$7#p}t%)<`8'
     '@gDoeEkoT65Cm<hw8XE1Xgp3Jc)&9-k4;GlEW62wp+!6vuJB(Zfw{7jmi1Df61+u;Yj#qVYe{a>p1t3a#bZONF~G+$c9G@%@NXZ^#Okh>S+%%_RAgOS%yp~X^@~SIm+`A}uoBX+ew}nZ=E-wPS(IDDT#4pEG4j~CYLL;j7|rR*rY3h;tHP46'
     'W&399_&4s_-%kF*H%arFn@p0{E>(yc(Rgp$ZtcdEB=7Pm2FxdJjZ|fzn*ub@FVr2#RPl;RvekFZ97OX3emgybbtyVOIodp^0w$6cHj&E#%Pc13(T!cTtocw`4^2I6(q3o`&opo=X4iIyT2DTo{I#|_qgq|;a{Ez$5z`CPuJI#Ws>YI5HM7Zr'
     'r{&m8PTs!{6%_~%jWR@9-kricou_#3`F`E%ZRkTB!ut)Wv}85}V7EiHyb?jkDuC@;j70BuEW)GaTiVeuBc;)Iw+e4j^;ZC4*e>CWQsqi&S39@dk+Y5ZYq-m4v_IB$v4Un5XP*n;15_RBAzN4B%uu9)NZ+n$@eM_r0EMGfmt`3&`TbdLG$x}W'
     'Y0B2<FjBr19R0><1;`U?%3*vlCKX7E3=ieX)K%NE72*~T%M8BCiIH0izSFS`7y(qh?LqF7K_SDv>yM{U3p%Z8_YS@}8vd^hHh2Qsm)Nxn_TtHUiZ^0sGu1wqR$y#_QJT16V@$GDhlB2&({(r+EKsGUmq&Mxg&h#*E?FVv0%3TPdFhYblrqUN'
     '6+35BF5~i63)6CEUp?2~<O~{tym8|?^>RiyuYS9%|Dv7N#0##-6y>r8+=7Nkx3U55$Yim_%BjcvwP90aGZw}y+@#EBq#(tCgBDimM64^bk_RK)SPf~D3p*{Nof<eh5txr}kAHr9<XP7*R+&9ejpZ%cFMAatq$|U)2UIe`4aEwTr3zIHjAWJA'
     'HFm23&&p+O__58Z=nC&)nmzqY5P!XYFd@#`B<cI+aL5NrBEXM*{j6`EQMFq6ppzXt+NROz$g>{WXz^K3jJ3XHndoyhvBBnw*)X*>DVdS3JPxzsh~QdY?vw+oO=rui5k@K01cn+4v$0+W&00wr=7J^)%@rRVK|y``d^kDzba*V47zHgtW!aq_'
     'Y6^Sq#IcJqf>5DUU%Vzjo*`6NU}Y|OFUuZ)93!KayD_j)Qg*|BW+Aog%Rp6X9m(DdYN7UKiw1Iy!2?c7i<!~Q^-Z*zRRqn*l&F_Pn0dU!Jz@=)%u6VND)!}Smz`t`!GHOUd9#SnuStwW1j|~X=8Gu7@Ib7X$q3xRN~dW|h$ba*QQ^QIHdi;@'
     'UXPS53nss_ZerNIC`DPq#<-+6l=G#9ZH%#s0IKnlAaE7UsTj#swqCs{tAet<4)1TFpk2A@3Q13bWf$2&yJZQDrOCQIkIo`bj))YU#OCs4P35bNr+0hhnZUV;w;ay(%r?)u=gzt_=sTtLE3<N~dCm0U^}bU!n{buGwFS`$$IX2UeYP$j00$%;'
     'Nu1|7hurhc**a_qtxeIji0>G2ye^_kt4NxzchgW9P!~qiLVvaR4Gn=py5`2IvBtBCY3#JsvfC0oAe>JZeZ?O-<A!Leej{JQXaIbrO9tCVN|8xJ)BV$n<b>FVRj`}u?bCH8Gkv8&i9Vj^y)E}oJ9j7&qby54Xei)c7Kj#7B~0NTG{QfG8zgqE'
     '$NAh`(n(}%jb~C{z*5FWp^B@oW6_JCyHkAny>=^0?PeCTG-<)pMR+R!=Uaxwpq82XyWZboM_2F_kdmKKAJ?3H1Pq0|`pIoDXsnz~kf4xPjE%D*Ug>K?z$-uBA>P%2K*N&hMuu{RSmC#X0%E<jaD7KA_98pI@tOfCs%f&yO1+>$z&0|kN{HR8'
     '8a`Os<~X9coD{t0o)W&}m-58>UhpV?oRzV8<$XLfKr?5V*&?Jh*1kQK8?0NYiMO@i?!MP}PjQtGiQ=!LIqhM}YI_wYkL&cWF^E1}HERS#{0SAh5-Q94%F<-%P1sIu26l-uSO~I+hRcNbB6>T%j5CorWVo+5z*a|sHWUAmBlmao2f&Q6zE{D-'
     '4F_WF5{B_;iPw5~Z4k=X8zB5roAl{2vn*9EJEl8;Ol9Bd<xCinLXhL+Rrgh^o^_JzY{ok9YGCS&v3mC|pgOIB>eMMPDxK|*Hzs$N1`#cl?ZSYi-~M=0Kr=U}X^%}YyPHVLW^%&Xn{~}kyR2)w#k9PYpfuPox;67x&$>{khDNWf8~8x!Y3mCU'
     'YtflyVhy|V=m?fqdJ&7%>*k6M@QE(S`j+*nwzoAuva%aNX^?b7$)8#wZ<|ih*;2<2Mci&xUD=%5@Y)F$z$Ka3OEUWL4Q91t%7qMFiMYH*q!f#_6II~Lu?S)kx^py1>jnff)P|eUjM=Cj53((Kq%lmsp~y<5h;^;jyY`wIRpY5!`x728ik@NW'
     'OWTB(z;;SAV@CIMXhS4krU)Oc=0AmWeY00&*D=X>h$5rLR(Mx7mP#SB169G9$5d=f*A1E%OAN4Rx3N-^$6=oEz($}RS$sSSe7IOe=kRl@M`gRHNRB*`yLqg#URW+4hr0Dxs?x&i(Cxijx+=*K%E3AQ^XCAE-%wDpUV3(af8#+osOyGl#<w}x'
     ')ljAsJI0kpMJmt%mYKeJ60PZe%`{SrW)226)(g)o<8I3PtaVXrIzM^QR0H|gbKQ+}*_m}KLPPM3bvs4vdIsH}8|)|H!FFV)dZ9Qn@*~V-WKb^v74T)KdSkgIxKlYu*k66ZVRc^B3l(aDcWPI2c!gQeWH0K`VS0LK4yA&d;sQELJZ%;~e_hgc'
     'rIrFV-flvH=_#-E&n!uyS!Z1ReUm7A(5_~#+ga;Uq()^cyg(bT|DXsi0O1?^K5o=~U-ku0D@pArma&X&m4wISIEn~>7s+T!c`Y<b{s!~ZNi@R?iOro2OtvxP%+sPHUX9A~7-qL4A%Qm$bofy+)s9ZiCZ`|%&!Kw-O*QAud)20B3hB2ed1){E'
     '4NtW!XvXeHX1xqfpGP9#?o9Ow!M58TpK!ZmX?H}xhWhH{GA9P>xmmUoG`aeG;q;SIhr}n1no7<zk9PA$0-e~BRj`rFfIKCpMd>;`q?4PW?~#I5+F|b62IvyuJT743c$=<|FVt_Py&mxW&DYk|#W=9O%L;#ds3!^$BsN34-`-p(HL`D>!V5B|'
     'SvL2#L}!<6$2zVMD_`dmnDFDpy4`$MXA$NG&7HiE9ZUJIQHM@hBf<FSaJQ-E0q!?n<7210k{Msz!+u#)L6^M1(j-JMB85~(DluK5FF*^Etf>bBV?4zhooQIQPO}=<9olumS=P5rqhW)zPuE81l4T7gz!%w<N)Ci*$^E{`ufp!gNvQMI>uJBt'
     '{y`%>CkeSPsjXd|q}3bmQsFz&s^WOZD^~h->9iq*^%0giLodrRq)O<H*{Up}+4r2=sMv57T2&JJx`ns|O^fnCnHF8oI#5sb+{~Wpx0y9i&zU*ne6L&sz0-aeG_VsQq9+fJfdmZ#G87n0dS|lq$~=NJF0g3)8)GqM<3w~5UB?auEP#I$osi>l'
     '3FJIE+Kx^+S^7?s=bBUel=sVO#-=gKN2w6fN<EfJ?F^sh(N=$=i3H7_7@q46{vXk}s%Y3ucY1A;N?)4T08El^`3QtVMZ1)9MP;;%nO85fY&Nj;RwN_SY<6dE(S|KGPMH=QAIB*ZI@+xhwNR#Uu_3DA@}|)x-M>xK5UE0rzj3>a)pM-kEJ6mA'
     'WYl+Xi_}p**lrQBg^#AA9l^duoek#bwrABxsT-)<gMLqEG8}ljn5=)(sU-o1@vI`kFn&iRsz;r`^`}rnmNG)>X{fs!a*sniXxQhFt89YAIz*)g!~_Zk0iZ}ZvQw{ed=TfF#TfCxz}fkBX!&6Z4)H**x%S$quQ816Th$*_2u)&pb={2LyhL77'
     'B}LAbTT~r0sPw|TGb~F+n5(Ew<%pX1g;#f<4&-{zRKzlPuEjE3qrNSXG{dx&FXstphy#jO<%nd@3xhz?!(g5dO&%EN)OC_;lEf+QPaxpi`~c1L$gV@Q8*Sp7Om+i3Z=kpiDY;B!oYDcXVMhj5B{0_xsm*Ulb2@#49jHnnXPM%i&DK=jAVt&B'
     '>y*2rlen}=0n1;Z6{7hzW=);w(&fiY{YWOZz3?mT+pfFUv0aDcrE@IUM5h`o*rD6zF^f^P5{1-WAlt(~v#E*Z#4lylpo^5lQ`pQ!37Y7^Kx0X~IG=p!OvKPFQB6cZ^h<$#i!`};gaV-Pb5QqpAiKk$0%U(A_?G3$EM}#%x>hmEsu2Z|l<FV*'
     'S1Wak9&^!3DWc!*mlcyZXSaKWx9#?ou2;VVSdOXGMcVduul9D|zCxIK(3kg>^^m6PT<&zW>mx~cAmY`Q5&KO+K^v{?Jw6>xdmrj+Sh~$dcDeRYml8tVYZ@aRvN42v=$Cp`dDrl-GORaUXtqhtlMD-w3B%(S^<X!X`W{D3#51ze(FV)}Q9aK)'
     '!|Q1<L|-wn7E1-IQ4$Uh>{!=2y#y3~mh0-735PmgW+s}0gB$P~5-BmpE$e0q83&UBbZu{)u?=s#_6|3pyIu%|3<h|wB=)qxlZFOV>NdbsJCg(gQ_*w4ezC+k33et&AvZoYn8Z~^xidHPm}@=i>Kh>^l!Q9q&zcl=s>7l={O|v!9%u-@_x9*W'
     'eR_L(>Y1t=Z$BKJGKstJ?lHiho&*o{%i+6$x_=g`XKb;QpGu<@i3J_(%j%~MONA$s36jdmglOtyf(xHaJf38Jm$xw3*Jp49d;cHMQV}}')),
    'backend/app/engine/emc/test_ember_live.py': ('2999b9f257a6de8d', False,
    ('c-p;O{c_tllK)>%f#p<P$Qhau^<hWKd8(Y)spQ5^Tw_mew{$8MEkPF76saL8Sw5ey<{|bO?!o3su0H@0q^NvMW;d0@6bLjLjqYE60P=T#dA`ol=Qm;eT*e!*ddL?^+--d)Zi4BZjAze-)e7F+hOvAum(%CD%<_p`-pF(kg&XOu9>njz{X_iz'
     'kKf?0IJ<at_VeV;q|@#kwf(lQ+wJSqgI@QABd%W`oL#&*X!|ePzyJ1sZGSLmeFu}BUA&%r^o4bXge_N`&B8oPV)4cmNh}4<Br=(0*mfTRi|bqjVj3mWI}yY)qwOY5?qoU?_ltnKEP^l=$(+apadt0LXkCW!ItPluLneY-=#k|jUr1mi%ac^j'
     '#1x1|GQ)w;4jq?L%z_6O$cEE}8lQ=2vW|0?I3UhXg9l;L%u9H>k>Vy<-!5_-_5i&^vZ7UmnaGl8<`i?YJf|?V2Ryu$sl+}(lqEF%GMLGO^$LEbcak_2yd%$m&^km;@)Y{OB8TE?wFu)ays>GkGWy7SbwT4Dk`_=&B`u0pN$kU*yD*+15ATy4'
     '#@!+t_i32tGIm9rh*;+LNqR@mENPGSPiV#Ya<yrN%T<!*BFXeq_E0?La=Ds^k!;P=WC={>G7n)3)LZ<_Z&pFRh{7BF;u1c#TH#zwCNXT;WFn4_g*BNhLClkhHEaQ+;`-uJ98*_YPvb4`X83HcQaKN|$5zSdggCbxhsGwE2UZfMNj$RNez-WZ'
     '#z4w!{N?KG=gXfzym@!d@3K6#al+@qS|m$pF_~%;&K{;VznUkhm}~?nt!-VsJ~_XfoLpW`Xf9V+r>`cLC)aQBkzbykT%Sx%-~DVkytpcp-YQwylZ^}88B3@2^V#JGz4XZh7e1LdUMfKuH_~>zRglU!&qlp*3--c8;d-E-GR^I_OG_aNz_{9F'
     '6pP-nc)bKH2r?0`#JBzV4z%mnU?|Rd?M{pL8MMh`ZSp{y^mdnKgY(kQuO<Ik>I6MN{p{l(V7`I6XE3cMdjHB5SJ!8ku2?L;g?a{dzVSt2LRIU>MO>eMD|OGLsAhUi82gpm`sU=_`4uSRXxw`DS9~D!d-wkI?5}56tyXI$=K$VvdS~ZTfE%!8'
     'a0LWBxjeSCy06kO&h5D+#N)H%PKaj$j2|9klu7Xn=Xmxc9`h;uha{dX@q?i5=(8SCqmiC78v1^_J%-mX99sy|;h~@fGrD3Pt+U1Pb-I>ptK1p-l(t99@<4209l$x52cRQ6!9V?PlW+JZO$Cdv+3C4rovnjNq(OWOekZs|KoO9UC;&$W9yycF'
     'P`rQl=K62oPULnKrVs2ouOvXpw$_Lv-=rZt3-B!3$7kR>=V&3CPAs=My71QZxp(#U<nqj0uh0wFk0kl_P>c|w4m`gD`($_E+4I}@cu0?j_y~K9U3%2+_vynS_4fz#p-XQ%T^!P(=We^C)II9qbKe=eG^wv9_1b;zO7m0K7bOLsc<E6W|ETQV'
     '>GWyJeld-npXNEh;cB9eo~XlAI!KVZ_DXu@3Vdq!c^+CppI3Hhtc+IErAeMpO{cJd8OH$}C)gls6)~`WTb9-B7hB{CzYBh4BOum06nP?i@gET4VC3fskMQAGT(70*48*CN3R~~xG>IWvnF7GZvkX|dUaUpe=RT#5@H<cqMb|dfgV@=lB0SUs'
     'W?R$^fn+iX<1n90>`X>;@MKcXhTvjz;PA+BocPwGhzK}8_wJ><!%sG88ZHyo?BlwDGu?IspW&~H4+<)3{UdWI>|1AG3{`Dizk%GiN)9=8`7zw8hskuIpQ0E;4eImwr2iEZ$TE+`ES%Dwo}Ya@J1^PAfCGZN8HOAZoVZMpl|mGTcy#Y@i+usL'
     'tFH=X!|ljME@uu!K*S-0m2yk1v0F;W<7SA20ZNI3Qg{Tr2LqSbABEeovoo811GCJdB*^Xh^rHh1W*0^lnh=32%aj^$r*aXXGDaW{i=R;MA_>?@4Fbe4(lkv1mZ9b*&!86s8&s9mPp)|FijS`N@J@?}BKVma-P#c<kT9iMWzjb1xjUOM8ln(5'
     '#;6K1mH9f2cPA+2r7cd0%oLY77&T=yEFOz}H7G@Lo@*+ukh_FvNqW8sb;pjbwgAP*%t4h{-pm5A9g3~CQri*#F8buRx8g5kzi&UBzdJqoo3Z;VP?$ZNub3DS7gs!)t+Wv(jQzKcLk6%dHrC*3bU;I2oxJ{OI5yS|Axe^dX41-zZDE7=&N5b^'
     '(fuNU=pEO6p~$*oI==<)yvmc~_pihOfJgz`|A{H75qM@Q>qE6BN~p*pK>VCyoCTS5qtbig;74JfqT~K`9ZE=SqhyW1w1CV3euTF%B(09Nh+uQ8RrO>8xB>x#k>$|(E<Bb`T{1A#qhP|`vikBkWK&T*#kHGi?$(ImXRSpS9tR!j6}*E9m?SJ>'
     't!e6gzc4nPdehrqFz|tQq($l#k@ywl03_BP3B}G~z}iE}z+=nUXNq{RGsHcfk{N3~3(jurfV)b)AU(^oNiwIoq1oZxc9cqRbt5wrLX|0?^D!oX5Wt2hBn3A?COL{N6y!t&@pH+wluEfoR~%-j6f&4DlyU$*7c)R|QI;iujGSd6%nNJ;eEQ&u'
     'x2`y^0N;g2^%)cNqA<&WiDU6-Gp66cGQkUpM=N_+T0<BEKW(+bJA4PpaGpRq3NJ(Pz34!U4;)!hl0yqRybsq1dr$1VU{KZ7{lrF{QO?~)=gY2hidrGy&Fg~4ni{!^Tjo5-QSgwgOxH`~U$c)~?VI@tX*NK0yz+obwqDvGssq0?nk7<DQXiUb'
     '2i?uo`)Su(ugK0|g6U|u1kw0o560ULF<UkTTivuAJG+j3>IG@ChMb01wb~j156r#<@a+=#mMXT(%AExDo*+9@Pe*}(2u-u0Yuh9dKwl2J9jqgeB#ySxqqogyD+ozjo?2f$6Kn`ZdO<#d?xXe?<c<&ixY8??0U9^#$UF-2IEnvTriuM=gri-d'
     '<R^Xvrm9XG_(Hnqtd-DSt1(CsB9rkL1rF&e?6i8b98;Ewoj<(W=}l2mBx4(!91f6dHte=8@stwGgF9(2U1CHNRoiQJt88oKy>`nw8D|$@`WuBm1&Uk)0?Z-O&KA`;NdovklySduEoAz2<bb8ks9`CBc}~UJ+hFwva3sjT*all)tTmt47#OJJ'
     'M8qDKLt%d?b{AMTp3jZv*T(Zl<GD}+*p?CiDEYQg_^5rP7v&(-#V73=m?sLyCJHueWQqk-#hxYk*}bzoX=+nQ`5`E<P3M!$=XT(V8*p4nbnMH6K~*hu#T>SUOX!%+;bw>NEwn;Rf&iv#?ZtirXAf+AK^CMbxctCz&5t+C6cy;f(BMs&#X)Ru'
     '9r16X`1Am_^FQ=9xXJ7-1V;}LE*>MV6<r@KmiE$+K+Wj?mv~Dhc;=NPBzphK@q#F_0g-fMhP7s`GZ(;<nNjm(r!epo62H?fsV-(aEZO<3PSeQWzd1j-o}8Y&Ir-)M`br6(Dq@y#ih`x!hC0w9$cmaiSNgHCPu7S5`qxxw_LpTW*MPi{-4JeB'
     '?=2NUHNCvzmn`rZhl41MF_!JA<U!S$E+RgbFI>^XFz?TtNhJqdN3<%3M)lL7S}d$e`8R>#emFZ;$+XQponm^=9Guc}xV2lh`i=oH7<KGMa%_sAZ6$QW#B91)#e}udNd#Eo*+&LLl^IS^Nhup3$(UhnIp-R|a(7^--QGJNs2vQmifQ2k1~0=-'
     '+aK3wDqav$K~Ik?2yhcO8eXt3LoyinOh#2=(1zxh+4hlI4759r3X>+IJ(KMp_^Cya*WqOme4sxAH=#I!@xw8ge2n=fY&JUGX2bN+Fq;k?DZKW3IAeH+{xRm5Ityn~+=5QBKg_^s#^MtN2p!&wn+Kswv#5V$n-q$%Iln|?)n|EkadICk&zcvo'
     '3_kb{2*c=#MI$2PN<m28CWzLUy@7}x?}lQ-{?Zk6QiUBrNK1H+8@$n;qN>Wu8niM~VbniF%Qn)IH;@LYFh*ewDJCVUsFHqvpoo{@NI}?q&ys7>YUrY-JT|?cHrDZ|O@43>;C3|N2CJ302b9fnNXtNafE>O*^!r0R8&#f-4~Q{6itv2;cA@0~'
     'FP8EprP~|}RnME3NgCsD^ovMJMNn$Dm?&*AVHBZOLxl=n?(8QERVgr?Ti1j;8p588$*DQTDacMI=rbG}R7%q&F_R4<ohBQ^J>NB6E&eYU>X3UFn@h71zSY_=YeGH!*YY$PzR)^@9@Eg;CKDJf>tPm{gTtAWDjd?u#ZlYAl)(3uR<kSrdg8ri'
     ';_%Ps3A%$l`rajdhZX4vuDEIuD`g&n8b=SPfDaIMY^0(8o;ZQ_Fr8670Y}2zy?&9v?wX2#|H6p0nM_n!#1g@)94L}#Rt-M(%9Fy%`vlS&jw*QJW769Fg5qElWW6))2g><v?tX-|`gR|+&Hf@5+%KI|sS@NqdqDIHHkq4|@xw#y^qOE3CNVT%'
     'y9=7t4m&E+Llw!w?S2(;8O7*G*@QcCME5~D1680iL;`I@Js?04K@+Y~Ooo?)v=J2i0eJN^cp2JJMW`*Cb8nA1_dbsVpB$>u>0dY_VNWHHMX6ErUXKw})Vd6_48sLT{V95N|4;;Lgsohdg&ooNpmdS)YpSx2NzPk@xbF{51y@o-7u+u$;q8XY'
     'BgC{lCGwI27g}$VT$Oj$pf-3H1D+vi<UDh?u~um^3=qQeYJsVNG0f?w)k+brHJI_q&$3<*T-J`gvXF8_7=jjs^_|@SXX&^VkG*uNG=3#6BKTjCqOvtL;wLOz!-s0AY>qSU7V1EFOa|T>Vga?<$xR+9x7MNKQiYB{K!=W{Tv0oB#@lF5zw)L-'
     '=AayWq#8Qdpr^2r>Mi8kC<%Jq8>`Poa-Ts1bi~R4KB|5Mq2+iyN~%(L+Jl09u!*^K1F^PI*NAoK#ua{ow(=YXGHndU>jyEeipT4=I~0#L2H#i$+&Gm8oJ3v-(s`;lM})%-qLPiUg#R9&c=(2^$yrv$_Z(J22xZJ-Oi}jxQFL7ztIyYV5P)E!'
     '0s$qQsKj!`N7Ks0_3M^WExsO998wb`y>P{#iaP~Rj4&G;i|+;Tjuaih$k+j&jUPq_@zAg)++%f52hUwRN{!e8WQ?)8Qye)JGZ4+@?LR~(NV#2+v%SzeO9$|n^64^)&dBPwL~-~)gmit>QqY8z5Lh%PMtIS~6?AsPAxz0`@sV>p80Ys~G6lD6'
     'b{gs(H74jfEw-0eKgA4&TBSG;t!S^>8m^4wX{>j4ok2#LryyYbL4k~IQM08AIu^aPT;Z!v!HPa`0hg~&Ja}k+86w??2AdU18!z$nA%y97)Qt%oz$-E4!uJ@cwLN_7s`PRXeZ_Ni8c_9q&zJ(Q@7f1G5j<47EWd&v1!aB%&xJ(reZli#$Ei>4'
     'adyDgp>Uih#-MbBvQ#^f%WaOC@F?fYrN9sJK(wTc$IbeDr0W-avzY2)cn9|-X*4a2(^t9#QK@1W6^GcYGSH2QEQpW>BotASVIQJT7k-3_T3%K$Ggrz;=_`pzr@ap@u}}p&vKXZ*2nKvCb;Hese{4CjY~lUk<~fINg*DwI$(=XTWu7vgRMI3-'
     'vV_5J<Q`Q6GBjk{y5!vtAaISMp<d4YB8*UKELT`p0vJREr(-4rLF~9dVXH1XizckiO)+Pu#vu(~K-eAT#r^QPmhpZvJ`HA04!A;RU8fjf2V%9(i*=|XQhg)c65OzQlP5ERGIcnBH7d7Iy?r&77pQwdW&c60SiYu%+GJUtC!qX5Nx7?Q)<h(%'
     'G*xH@5C))%)f!eH3ya9v$cp5x1quL9sJH5Isea<7TVvyJnAql%dNVpAgsy`PL39P;5P1w3HwPdZlrL%!U{GRs#H3yKS0S6ec+uKD5v3zw&`FmIj2zYDVMhVNs@P<}a3d&xGT8qDSKkmYgMaFQbAEwV>WUW-x$V0-j4G_u0V`)J2UI%9zyr2H'
     'hl#Y?K~Yv9?U~~75cH3N9E)pMV-53qfLn!byA+z!bRcekcG;5xc!k+?FzhsrBMA44Uft?x_6X@w#ETYOU=Y<u%sT8oJa0CtL2uWnc12l21(h~|Pe{!1WDM;{S0z`N+NU~VFuZ`vu(kqJ2&a-iF|K3P3cW|h?&CgzlphThrl_Dd>n<oSt0;u>'
     '=*+BZ_^<<{#J7uvy%*#V|1o1NbX*g>D3|gF=(QSjRGH0?j;kpDWYZbaxz(r{LYrsIDpTSe5fsaAf`5;G7tdgfc)8K)UDA2C1Wf_~1Aq>^F5*)iek!dRe7sIW<AK*}Xl;8CtgA>*Ar9TSE_xP?*t0X}|1&^lCo6|kNOTU{Xr=gV02B>uE1J)m'
     '%V$4|ew$CEpi6VEP7{Nz+Z#y0_;0Ox(SQvYtm+`tKnDD7*l~H1)UX5`xU&qi2Edm<sy9GN(v;N808kIo*E;G!mtAnX0m64?rljGpqDP#TQy8{{M62K4<IV?E9|SCcG-FDEBWf?*Nf7rk&Oyvw^{oQjbp6c&b@CeMU^CTtg6h&S-sfamZLh}('
     'lx|=|8?=o}YB3+v^oMPqfrzi=C6c4d2yj+kcO&*H*rc+t$I^1N*?^5(^v#vY)%lJa{d6BP6=hPN>Y@#->~not@1x8OyIjAc?~4umMzAU@PuU`lIQwvFu??D*sm!w4;fXR+=Z|OoHT8bct|jyp3sa`*qRq0;?DPi%-J+~`X(a1p6i0(ytB5wA'
     '35&icIW@(z6F=1}6R7kx+uj2Xhb1^18sHFZif{l+KS+s=STXRW4}?>EhiilPB`Rehw)_qBv7Mqi#33U%j>*k~T?H);Ow5c^l~^B@Y(NnnExt_@qI-rNI3%7`W1QS`>(Rhy&GG~tA#+JX04~7h73%Ue57ig)r(1~^H*s~qYqxjEzEpYFKWF+M'
     'zH0hb&C#=4|I;|>e43M**m`E~Cp?d>M<m~WkE-$w{ITJDLL#hW{3TUo3xydtPfyJOXmM3(6~r=nmI>BO9qh0_;Ikjl=yfEsXILH`exrK;%-?YhF<K7gzO~r)rH)|LSF{_P2-PMy!zJ6hd0>YEtBa`0iY5cN5N){j?3DFU&%EJ<2w6(~xNTsR'
     'QS?OPXE|$dDsYJvv4%JmWbr=%E4ub+Ld3{agYoB}p|-)D0bPv<VzrY<1oyVhwVPO7Pbm~Y<VjM9`%cPLMiDSp8nq-xC4#$R*Ie)rV^a-_^_|gFQX$6r1}DX?gpMBVYJPvvZ|lNeEnpt-3mx+ofw19;fN5}{jI9W)+mUrAA<PGZg-5)!8)N+e'
     'p7H2O*B|H(H=gP6*U?Cm7{}?LNacvm9?SE!<w3`1SObADhjTyt9(Q>x%lQtzR=+=iGHXmTV0OGwNbIR!$zT+H+_K7zX*k7L?P0%N37@KoY%P+)sKu{3-J(JHUHJS|t;#7Dj!pMe?}KVPSz@0-zqrm)yv5R6t!j2ZQnaY@1t9wR%pz8-OMJka'
     'wOo49y@|m}=eF+bKN)qMV$#V30bl}o`@Qp(s;1vy#znaOqONIvvjVE-K|NrB=+9$>K*iKwG-y!FL~A7%^uAF;v(Hb^M76+8(vnFMA8YAaSJpn|XH?Q!Om&aF**4b>vjlHusq1s4iy)wyC8R-e8)o@SG6Y?oPUdr*;7aB>o&9l><yNc6tTk1g'
     'wXwv<g}$QPR|Y)hOSRmV8I7nqNkg|XRB4*PD2eR6W+Te>vRPq}W;5C=4DDg1Xl~>J!y5Y@zuL1Gzpr-iySScU;CKC01ubgOE?wfmivi>b(;!VlIWxZ4zpWgo^xaB<*BRFjV~&`bzo+unRen+Z_7^PW<7r76h2X37Z?yq+Sx79m8Mif6f$c_e'
     'j-n3ds1}Mat8Pru*{B+%%kA5yQ;ZUL_XFu(`1Fex`-D<2ggez6dIky<5Li2o{I8gPKZA90el9LguCDa2W8mMaz~R>1dc@ORY5_gPpJ%5-@%YRY&%D1UVe!hUevQRPS_YkV>$ATo27d<%7<z8=m42u7|1hO2GX')),
    'backend/app/engine/emc/test_ember_orders.py': ('2e8c6ad6c5cb7b71', False,
    ('c-qZ<>2ljvy5N631sbWY0B#s2CCg6euxn(Qj&*HIE=lQhH=BckL{LJD1ZV=ZMC+>RKE!>7d9eE=^KECrLWy$HJ>!aFVmmlE=iArs{_t#BES{aE*|Q}3;>=g&WuEP9ednCT=T}KKeiqN?aOEP+l4r^6{8^b4Wt7a$l0}p+#>t`x=PT!b{_DS;'
     '|M~C#g8!Vs$Jc}7=xwy!*?!sScDm}kclze(^PL}j=XC$+;N#n;o$cMu|NPhg+4>G%HNfG%FPudZPaPiBDK8iK^5PQyO&pj4T+OdD=R6-LfdkWW${hdc@v{S(pY!z3eE2cW;)`VAcqjAAG`qoPaZu+n&c@R;yYTVOlX4N4$;E1LlbkQhd;#Zh'
     'Ds+_Q*>S!s6FlksJz3=A%lHU~ux^IgPUDs1rDfr~J3am6q=geZMG5bCnr8G0bLdRq85zjAPRmRA%mD7l=lWohPNy&meBL}SQk+H+!lX`N4QBD;Dk<?LB^`~Er%QMczB->c)}~C;F9~i5z2xxV?djjX=MhhmtVnPzlAC$DSUKZ(1#hI~JwMNv'
     'SqZ=65=YakM#C0#B%2+bU&d($;|DOU>&x`~l5XNjRTtTTg-NCp=R7VF=WIp)hR(ZWk@WaYYS$UK0w;@S3C!pk=H<YO;hbL|oxX$l!b`J@q;M{B{;agbRrwVMnJtUbxy+|yd;}+fumOv7jTiBFZ-4*jm%~%KrwCyw7y0$m7+&JMJNh_)x8_ck'
     'l-K#<ihiFh@~dPK5?DG48y<rTTj^|`FG?paR@r%)tHXa5d8U3BmjGc?ee`*nmdTDjTovjkpg<CjVJY>A)jTP-CX0Lqh>(@ZO*u`^9JwfGW(@m$*BBtYOlOI@M;*hy!~e(0w2b-2d0bvvV|{|dt*zt1rz59N2VN8bY$j3Uhl`}hr(Y7!59jeB'
     '$;x8*e6$6#4snby1t43LUIzht;n4`s99P!Q_5CfqKJ$6VOBogbUSGQ5I%tEXboQO~f4+l#`y2x$c;4A|7#|fxBMcFmzLGCX#(-msqU;fDWUyY&6e-7i2~R12RH&9Y^J#pZ_$^b0-4CtZ=d(D`fwRdUd&;~44~{K!*!wUzK0OJX{SQa`?*r%U'
     '-oXbrdV72jI3JFF4xEpHb8_%z0OwBOzjwdD|9$}|kITS0zf8^n$j_&Fk&FW(r3L=80C2dxoXr9U|K{0r6*zz-aBZ>703XwNQk!x6dcfZZo*;OGl{h|iHvaR#=mH=D8v^0@j+2i+|CZ4etq%*~1yQ2tI}ZMv_EL?lHjW8PR4$f4z+m*(us>Ho'
     '?jzb3JoA2E&J;l8&grK2u#bcaQI-Qp;Hjg-4Zw#XM=g}hpu!p-{Xs~wig1!giX5w9ty6*Xc?t83u9DSeqi_8kVDsJ4uYoi8%ixgU`j=xMIr|}A*bnK_eyA^oa2cKf8uWQdY^TpOF+73EOp`<8Aag)j57=kfpT@JZaqKJ?(}3u2|1d{B^W@1@'
     'kEw#EFVR^)aDXHxWzydd>3YP60kWWEPVBgEy*)IieVi3R{<;|z(<GUzDHT1ZNXobb5-Eu6maZUmSUP`l3ZF@IUxp2tYR__jgFH*m^?7}UW^la#RuaX_aau;x`~oIpUWgyR1qcJv2b>>A@e~NPxq~IES#co?#Dpe<tp~#GdDi8t@FFQaw@AJu'
     '@Vb@j>r*qh$vV_nl_KT$x89$G5#C}=D+LJ-_H^jZ+);?vJl{ztc;4yv9e40?Kl)48b&@H_5bmeFPlIE3>*z3yuH)$x;RF|K>-A~)=5_RT@56`Jd;9O<^yy-mIKSo3caBE_L=Id6WKotcNInJrffxbj(}k16+BhE${xTqX*>m9Lgs+3#2V9UJ'
     '?}L~NUw?RXIyiyJ-Cp-9s2CD%6MOZpeG(L}k@tA+*>VLy;TEt{_%G51ItGam{{;cg_3yS`AH6w1dVjKa@CJq-jsp1m8^0d67DOME;*d|Wq<an2rvQcz483;!EP>s)$jhz4U-#ePC%T7j&v6gm9^pJs@b_!@eYdr>HBKgV+%stD_qOo;008bY'
     'V!e@zD*<=%1^mOGtKl-uN>9)R01xgA7sVU|D$jie@9z4;F098mJuf|c6+$5nvPjD1B69@I>tq0?c|MJc!r5an!UJ-|qPtAcbzKz6i+HAm=N<_AN@hn;!T$q&%85LX(5*-$N%xEN9LYI=OQ~i1?*W41Or&Vh1XzZp+fg#dA!qpvHUaqpUdA)i'
     'bOsVJOlpf}hf9o)dnkUxeIVD$63=hwhi_K1Sk99Lh;np4-WfRF43-?WARoGbzgZEV<0nK&)!Y$b<?CPmCMY?JZ+v=9I4$R%CjK5ji=u0>nw{lScjWuSdoPcME-ZN&(WknwXK;`FMxjxCmsX4Dt=5Ntwg!NwKF8eV>pKv!<_J!3>(B+6-yNC9'
     '@y~qds$IelwHcc?Z_ZdhE5HQ9nt9@K@bX_-laxDefxO<@pDQ$Qas@<?R>>P)jePi9U6eb8Kulc#{{iAb-U8q)((F9xyPY3<o#z1eSIBGL#;`@GQ-Z|aN0Jx_JriiS%&#@-olh>RunqWy;vWGrAi5T*LmC@aCna5!W&%QWd;x-b&(<bcwZugO'
     '`jF>W1owmzpvH?dL*Nh6D1!D`0viMhB25>@SIY8vyjY}g2A3D-hof3LbEs%EP#x5O767iWx{CGmV1eMJcXvI<5OgNlatn@)^gYD&fKjyK$V3ki;F|UHBvJH&Pz~pTBo~B$5-Ab$OJ5N%_(EDKv-v1TTi^&g9xmsoka=JGiqQB0QP@5b@rx4w'
     'H4lI+6rN9$c!77ZL}ZSID$4Pex?f&^Uk1>Bd&gIhfx;puWdutek^YWj2*)>Lo`xR=Z+;#eSB8bN5pdhrM@R3~@MY2OCfy%ERk+OivK`jzkRua(e|1NEB2=49|I#@SUO-}r#}Nx&u$7b4$S;U5bfExT8Q!`;u;ItVy)4Ul@7c54#T_yl0HqR6'
     'FOWwj=YVX;cnZ9d7KlSYW><Kfh!_p`wCmmxVOTK7RVM>=ecSa%cQnDTD7L^X+pIxeyT}J`CHRj}Zdmozr!Xomk_mkKr9R7;2y&A=a|M!|zWAQ6z-q^}3&PO8CLt(_#d48ELZ{#`KAWPVhu84wX%6aj`Zb|5gTEe}MyCh+@1wWJgOhjBiM7@|'
     '6%o<!bpVw_^+3Ka0i^&gj!uWC;rqegqNBG%zBU?mMgX-42sESQ21Yy?gmp8Ur-Zt|Ia{XFu@Z^TdMM~ut#97f#K)B)gM<EN_wR$_qc`vNU<6oUl)?0+4)C}%i_j9$KMhYmenR5|oC%S+yS!AO<04hOg6R!HngUZ&rTX=g8>EONGu*no8Csho'
     '`4zzmNr-!=NGFdBUmL-U&;nNzac4@lMaZK^w`w$C*2j7EX=eS&mEqM)^wM*jFRB6OSBA@=F)U)?!7D93vmaiPd{n?$eG-ZG3^}7dgF7_2QXI#y=XuCm>W_R9<Xf(gls-oefP@Yw$^ro?8ESmE<)+GF--j|=HBjK(RC%14FMg_;KYut<XY<7@'
     '$SpGuWh&u@#0CRrr{kM*#38G4AD|Piws6ynJOMDuJYl8qkS!(Q8;E+5R3f6L8Xd{pX^0yb<r7;Dm3Q(B=+iv-VBFOzn`QZs*(8a3^BYzmG9=kRl4xoB6`QY^r-<eHnim-f0-4!7pYsb14B>{|*gMv<d69V*@fpP*Zw`2{OH+pLAi>{|h@l58'
     'F=K5df^~-jq@Xkq-s+A<o0?5t?sT^*D1)OfhJtw{h~vt`86ZCL3&f5xk>AM;D7!#m5yMBmq2{QPu{Nm(Bjg<!BpkI&MN3$K6S7yZjGBkd2nuX&ri42F?w-8{z(xSy+#cf{NkAU`)X>jI@L}pFkh*b1GK)F`y!Q+GEMTxHel?DUKWI4q$?7%<'
     'M4*0GFwVtgfM;-pk*T|+_7fY8hrR6)tyhfe#q57HeEOn?69@5w?(!~pxtFvHZ~&}%Ov1H0!gWnAK!=UK#M5O`sP(_V@!p3x#0X{9@5Bl8yZ=XcfsTdZU-brp29Rr}NrVm)1rmVLAg;M|fjlYfn6MmJ!fkLlfCr~HBw%=Cj0No&cETg;ENI90'
     'n+&*k-qy`xw1R*#Ur}MmfI`9wn?nMDWxqygnZ%(^#L5EP*WK;yAm44{X?^^kUl{`5uk>ufNTvD&P7^)RfQ<J5+%HxUnx+64tka03`fMF*YuF8fO3{MK7H_!7%YY<%GR<AWSMn_&e{`HDBA}!<FdSMW@Rxq{Y!v}q;<^GX%T}T6G6adQSWZiX'
     'YBssnkJGU`s)IL@7Yjj%v<OZlW7oVDl^%FyPS5B3JZVL&Xj?Bp>I|28nq~m95__)YJcW&%xVPipA7kf_W9N@&AdJM$?I0W+h9`S}!*9Mr$OO@Onq(fVn19FcshEuzALcRW%<81a42isOFbx2rGy_QteF3yrfpd$?e#dH+|B5X^<c5s3B`l!h'
     'v*n6N6#hmNmXpM2)GoDV=WbOw!o>Axs{H9N+p`rZj7HnT`7Tf-#BpuUC4gw*On?-^q9EA9e&SZp&+dqBhXtU2Z|mGZLmAw0hfm##a7VYl59J-iiAjL#&;{J5Vmb3BLm{FQ-c>T(__a^N2Zmm&MTIOKpO-O642S@J9YW|sh8`JR80L{)xF>@T'
     'AJp*(Kwj;!o*PcQB%)8J$lJpLC@Pm8E={1=oNwkU-gmg`Ofh%Z&oi74>zD|!*97Nmp<}LN02O!ZG0($RyZ3;3m%v=0j9>u2hL0`4Kp!|N?kJOyAKAG@!T>l?vBDu5RxNRd#~(kuGDbEurX?tN6=edS0mJSBf~06ii5a3xpuk1xbpPn&Ul<~d'
     'd5)wsGS9g|4FYg~cx`D9=<qt@y}<)oHhoF&<n39-D1|FZYbo3GCthv_Tl!%A)Etm(d0sXjx^w>1xy@T|;JwoTcxDKsAO^0Md)ETo@pS6NXN5Nhg)8jrI!}QPEP-#xG3X0Ffok~lMdJ&!Rc?5u4SpkEkJ)v8>O1BNjHY>vIt2rV6ln4%dUMMi'
     '^v-~ge9QUw{P~*BJ;4C`YXSDp?lr5Thy{C(D9(?djK)DC@UzR8@rQ-74V>9Vp}+!ZiHxvqaoX~xi19`I1z=plE<pK)A!tvtHft?T*OCYLnRVaAaxVf0+yZY|#21O)8h{ftb=uHj(Y`tvwMjJ{0AIRd!Aj_3W#?@|$pVL*$MvOk+#cPtj5}lo'
     'N-r*faZE54h!_|W0nL>tyr;04T3l!wKAS^XM5MJx#q^Irvd0y=0pw-;O3bNce3ih{lL>2g@Ni=99U5HG6%}V}#{?$bAT*$vHTDYts3z+ehSR*(+(u?fg(eZglPV%1OJls;er2ad_t1-?sX`#{e%eIhCr<d%M{0mbE_+XJKvbhy3F>H)$`V?I'
     'rXu6BZY9+uCZ?gR(-a-T%iYuAQ{@7qisnn&qcaRkD{;@eonE&Sn82!8zR1uehBw0H&X2wA&eq$5<C9bE6B9w7o+K<?P*{w3$wVcf2l1*5h+aNcO9A-mDoD&i9r_B5#*u>Rjv_zo$Q-19AJ>T{5~gJ`(?j4N+&7qBRc_w8M~x`ib8t%-2MXeT'
     'I0c62k<Dd4jLRs`&Xdud<sV@ijW(SaFZXuG+;uihGgNn2L56pR6v>9B`9NvBmhmER$e%hSC+R2z>?SMrCU1Swxz8wenM`pSbJo`9pnhM#BC?8394;)T0H5JYSTBsZAQ-(-kjeMJO(jYuPREB^z3s}aWQd8;_1-r-%+|AxZ^j|b30{_7L?uQ8'
     'SnE+;2L^Q|?A@~hv1oza-t&%Y--puL4Z+P#)o^lCQ}b}jIQ0>7p!J0FIjbfWRYZJ4<W0fYO_rwMLlAfZD}3-gN9pY{o&pUN?Zd&%XTgu8>(DtU)f$jps=P)*Dv~dGrD-`0vd)q?yS_}P35j}{qPCZsFiTirq4gg8T~|<C*o+Ktjb{}YHsDzd'
     'pv-e$Qxm|Mi=+(X*wAl&_hLDPPc4v$EAa2L#V?S(Wmf_IpT}h2MB5zff}*+RCXVI`FJ~UWPKmJB_0^Sbn@%EH0U3gjq`PkqK75Ey4?Yf#emN!I{o!AuqvJP&<LG2?dir7TMz}o(k$DRrIR-y0PXE6i{e`U(<n})SaS`{wrb{h|(P&qy(W-{+'
     'Vnn;v+$xpW1ItH=Xh5u~jTsRxwNVq+H5l>my&=thD68M~Y5XpbTH3vUwkObQLulmNO4b8pl|8lMwzX+2`W<mXM5~`YbGGq+npjs29^KuJZxP@3;dz`z@b^5yfEgNm0~-0<qLGA){iY4mwpy}Rz>rn4c;kZ<e*pseW7z?ly*&dmG8n9<GG&s7'
     '#@-!RcQll4_A2XL<#k>of&2<4fgMBk)|0&5R+2|6mrsP)nc!|s2TDytSO;aXjvnK?acW|Mv8bT+JTlvm0>qUqBxOs8F_NHoLzfC#RTd>lTV~pe;1BO<NRqVT{PhO#ltl-L5Xe45ixSZdfM>AECqO6y!hRpN{}%7*Io&(IMh4WL8vI9Q26Le^'
     '{Ic5{WniJ5fs3Mx%4_Z#NXlR^q#Yv!Z9(}>kQ!%4rmO(p8dRQ%B80vudIWaY5qh#jD&c+v7LjHH6-fxo_Iw*w@p-3$#_J*ZM+=ZMgkw*cLPd~b*(p%8zBQoWL74&M)fX<}LwZAU%b|+NgDX1~X`+D|FIrJUu}fYD=7)$R9`H{<zp|X7DJ4r*'
     'e$QcBm16A}Ts2R!%8BbZrO@tt@rof^IJF1~pkk;P6@wNO{EeWj#RM0}9QJky0z5R68D8wS@{Qq+VKEWLVhek8DZtM)ZWUxp-4WSq7C=4^_dX678HPk)YJ^7yW#xcJWJ5abEU~zXo!$8}0+^TO-^zTNVna1<id=~p)eBQpe*dN_AzntfPsm1E'
     'bN{k$`orm`lM-Jju5TI~S;XeSnX$3CO>+Q&_#%I0WXSI&B#s~>UtA?*(a?dLNN*R(Cb;#3t)IYpu?3Swp7j9#vK8RbDlnDEKb6!3GXW|OgtpKIOmPU0^F+zF9F4>uBsNC2xw7bw0x;|^5iNq07L!>WY}T62%ws6j1oEVIWTP3su77GF*vP<)'
     'W1^T+^s2wfrm|6&(uL$ZEdwtn69FxtRDfr8t_a>0&R72)?YD|4e{yy$Oqo;AmJ*f3O-%Of;ZsXrV&TX{K!~N3^-5qo+Z#zRwuH9O4lvl{^?>=qTD?r5ZW5EsA(?k-XAQB2Er9E=Vx%tBb_kxoRo=F{z<@aUW`Hvl33`s%6@>7Ce6&zQ1IjYs'
     '(GpezG5bv?o}s}E{!JeVQ%#ZM=&G$U)nycIqEwzqW1rL;LpJQN^P(oh=#ZGIYv=*@3w&gNfok7Eo~u9yZ&wf}GpPZZCa;e)jnu*C<$ATAi5f$X$fR(zz_{@ITEj`t+H4DMI2Q11S?cIeO}ud-XQ)3HIYJ$SpRj!qdI7@FXj%yMq!BUOOn`&o'
     'Sp&GDBFZOO&3{al53%mMc?=ZY=jJnU6mWn7elm_WcKx~gM;||Z7@Q7T+<@->-r+v{q{(!uS87i^28o)E#wzRsXsreN0F^iVif;vSG+nf4#6O>&Rt4yTY`!cXlAlr5#h561{IQroUT3FYx3pP0HlQ==*wIDa(6Jc_t5HASfQ_|xpiSpD;`8p0'
     '8w=(JTLZy1z(!I>h1Ii+LZlt8z$_6K&JxR?!C^*ZgX^&)MM*rU%#wi5%bXS#b~0F1<N%QEl1URsWsj5)qzzk2K!<&20bPt*C#OfBB1{*;6L^s^$QI%shZQYE-?DcZ39M@Lg0X1kzY~&d#1;S-hGGmuv&TlLghr+vc;C=i_<sYN*|F_B71L5B'
     '<gM)uRb6Z|$Zr>q(D*^`&XN+NH|riJ6Q-n3Fxe-n_mk6Ei&-x^YdIxLKc&Gc$||GfH<~H4Q#OPXFQZ6<wCoWREHT<_yiAlOh?QH4IMsG-65w9dtv_(}Y{dx<@N*V(Aeki1y8-P*pLkgdk6<P!irsx|@LnFlIK?IxuZl)=*Yh>j9D1p?BcYZ_'
     '+ebEt+dFcXgKE$Atme}d>>^DDm46KA^FSv{7J@uFGS|o{)3hM1OZo2$Cz;L5l`$ZQ11EH7AdJyAsc|5+pcKTh*a_Rsa66KCF-@^NMJ&cRrS2p}fl>;m!q9%Ob5eztP~dMZ<oByP5;K-%%0c@$&ZidQi}$i!5ouZpQtb~f0J{U{$qfr1CH~Zb'
     'y!v*7G^ZgYesJty;<>+kdb4*r;25$<V#rPgr^o`v(<Gt{UGrPN&sZ;T#ms@+U~y=%%VVzNC|qXKG`sR<X@R>M<yVx}r1q4;$i-ONaFP<@5x;3LxLntbkaecS$}MeB+lWAJu{KF&Su2qF2CY8Yy2G|0+pJ8y=$FHjqYrP~(LDjuZR~)Z#b}zt'
     'fRBo(RFF$L;z}PtuGRS`PcXgTQ*LLT^%_=DWfNJxwZ=Xu)7V7|p^PX#)ceRf!?*}lV#9dw4bOMg8?r!!$6C(^vH{-1BkgXhkvO!YIgh$^R8tJUbu-wn-}$lE-BtN_?00K$XT<&$+G#5@=e4pNyKBF}L=fn2Fbr<1l^;<;69qG17@JCy6CVK3'
     'N))+z!bpJVFfYONejeEVQd)7$C7UfleiKQI_V-$D!c>Y^#xE<ITql-5S8<_U1o}B~XuL8(d@4v4;b+Bu5tkioY&_tR|Lp8+)oikGPA-yU%DW5ji~pmgN6aH8LkAKaN_zpHXW7x*7rPw}b0s^j3M-{cTCtpQex!V#I3$UH)Ssz(Onb~mjklB*'
     '#Pw@mvyP1p8=iUNy&raaqZR{l!{b3-6h#Wq@qwHb-5%t`R6Ga`<`WY1X}toG)%Djj1lM*dg&{57I+aq?NQb%j-$r;0G7C+pkb!SSWD3E#50PVX8j^}pqwu44G^DsZjur|O+#sx@-9sZKn#<Vb!N@?oNtN6v5_F89B**3t8>=`MLJgB*wWKUz'
     'sS{`eo=}xvtY`%Nn)hj$kRck_At-KB026eXl*-Diaia#I?m@`~rHGT>2l#ACHt_=P$tkRs+vWv{1%By{==kVYf#KMC`h1a=>3KZm0o)HDme8wXcD01dIi-Rd_JiL`*;I@TbNE=5k@xG~!Rf)_&#sP(jvsWS{F|9^O<rZO=U#N{{;&b~dP#`J'
     '@|G>a9H1)o3EF~@Tf@80T0=A7_nrSQUAspv5>t+Ki=^yLM2LDohVC{eF%8V8P|}#=36(9<2%EORuY(CGb;FJsDw%2GO)4%?ZN@7VC<-@C;uNj0)2Tz*j}+sCRHB$C@l~PTD$=g9xGJ*2!2nnSPNsojz|5&m5Ifw#(Ho0f1!%yyr8*yXb=K9!'
     'QNMw0B7icr!1u?B|J3!l;xb+U1lOhhs;HyFX6^L<6&Hq6^RY{Md|N!_^<{2VWxy160ECZw+nn;;X1_5`*A@r6M;gKg&sO}km;wQqxj^42hex9WRQ8^Vs!>ruDs2EGvj*+P#T7fzRXGP@3K$uVijc(ar2=QHXyL<dmPeE#j1jCHFi`p`bO1vt'
     'Uiki<-}Dpn^r##PhC}|r3WsdEjd3U8jmhRdV)RkrS6j3FUZsMl$armXgzw`ZUkMyQXqir{PJawKucYIt)s9H+qB<cvesk)V@t7qAo5i)nMQ`Yt*Ht`jK~A^@a09t*r*mgQwBdbse$(%+b9`0oit@kHJ~SU_4+XKasVjGz$P)~F9o{NKrz$7l'
     '7Aa@We?nJ;tBnG1s&hB0Smx9pPSFQMO|KFUQE*HsB^B<%G#e*36oif=V`P|Yc^_7wIYU@+T{Wl@x&9Futs4IdCbI4YQk{c*8*tWq0{RIDA&{?*H}-vugL=_{Q@gvn0p+#Sx#43Ht7>b_iG-NE&>7X&tig8LJa&QD9&u6O31Ix0bBpxi4w>9p'
     'K2{X*R=)(UaDYrm@OCFRph1#u>e5XVmCILHaLseMzAe`WX!a*NkBWW;gd`5Y)8V{9<!4aTm@%?p@FzYqoqEcWa-&qa8<7yT(Z1^3_tjnO89)-v$ItmG9IuL}CZpiCfx~yi-gY>j;6B5>a0G?Au#GnI-mOW>l^ow{yn2f>p^`HkaNq@dnqQxW'
     '7%dfv3Conxs-8FXDxSnr0M1VTjR~o7SWm9|-x^M2s>&>qi?qNhAH*`1$*k)<b2<+Nq}8cVd#RfC@5HZIZ@O;}<OGgEJ7MFF1dtPqqD>tQzczlnV#`P^E!>V;li+j?{Z^(B<2<8kb7ZZzMm5oJItplxAP4}}Vzd{6Oi>4QpO&0JaaR36m{Q?y'
     'rc8^V5vD5w;hWR1Kqp+c%VQX?48Tyg!>XVVt&H-k?IKd{|EoBjHI6hk=(d(^DD<y#uH6n(fP*RGr%UXEqLW-vrb^{Qfs13i*2yNGK6LBXPrmT)*YVm@T(aca&TwhQAz=&>CcTt%fg-+uU%Bl+_@$UwU(c0S-#)@&XH-j)Qfq7nw<-!%@ooP;'
     '!BRW-_`zSa2dEO_##Y8WMV<D<rM;Y+lo9;yz)JVf*&n<>O6;aZdR5P8w;U3H6jvGYcL`KAF;fzyT2S3T_7cV%yQ(6x8tjqw7~mEQx}ZeE>xM@dkdM2Fzqd!$2J;DXaR>Jje>}&+PMj34Fi~+t6XIs+d5?1yGD*UWqLwJG7MfP|8mf8;LfEQC'
     'Q~r4EX{S^&SeUlF_f2B9DbH<t!?^5SyIKV&GgJbyo3{Q93BgVa9oYURI?%v`_Q+MC)D*iRsSIc+)GDD>OB<F0UY?EZdhk-kp^PtHZJ2jeNwd<}#AqhAOXbnlM%3>M3Mj<*L6x3hQmER3x2wggT9W<h33yDm{02<7X=qZCMTZsMpES5ZAmf_s'
     'zfCe5*v_xA8^p+eL2DyuP)RP-EF5F%3$HL<@%INGK1dA(y4Dj*5|t;%`do#{vkTaB!}b=gW3S!T3FUcOwT`#gZi3*Y&i+Kr9ZUpP<pBT;uN!u_55!Y-!ME#<p|k<J@rS-+7l^Iu=KJBV?~aH{Ion$eRT&gMDmv!zQ2x3{jX_*Zu#aU?Jxvly'
     'wV+tP*Q=KQBJP6gYRYWR=OMO^K!{%?SYTT%8`rI)vU;^jREhpIqvSQNV<!&mYug>YcvN{T<_)^q7F{^{G&poeo7VM`YLmK=!P@HBSf3D-?5xzK{L~T$&hdx*{Hm|V2<cc1yZd1T<cUhdVO2}@8!Jt#-+Dma5d9n#<d%EYZ-Q%m2fAtSUx0Wl'
     'o><h1`Xx7EwBS00@RRGi`$mzuz0(5$S+O2|0#6scdj7nTw^c19D~les5wk+DFtRF%jXW<MQ=v`rx8iTI7>a=kKWj2g=TVtQT;iuT`w(MYbqUY=v`?yXr-U*b7l})R&fkDnZyuvYfInd>>0}it=S=OLC^68d=w)&ynKBUVho9aZ9S%h0RPXxN'
     '7b{mQDku)`e6Wf--gkT&Mj!VM_dw|k=wNX8^TFW&u^&qd>gltN8^z;zj*w!uc@|Q!f4N}b`D6gx*H&Xy(ZUmYK#!ov%GoNymMb+)3yDe~1!-_G&LxiOY())P_!0(fyks%p|2MVkp7=$CWTvGLrmgK@nFU)z5W~p*+3t-pf$Jrv_LK^u=<5^+'
     '^5)c%CF*6aRM>25e7f0IJVQ7dRFdE6l~$z+ih)3tfr$%9NgHQJ;Fq|qV)$lJ;NpI@s-H4V`Gx@7cJE_Uv7vHms9spDrr?VBDz9^42|iWN=kJiB4N^&W`}fYkZh`oDmkjQ_n}J?pMOKnpkqAPhjS{1~o%?j<AMb&8(GOHP5~U<imo5xk#kkc{'
     'f=^XqrixT0GZ$yWae!hi#W`40*+B=*X53RjO7E-Eh`36yOtN1}g=HmaT~=o^4}7!<ifm96&Z^j12}bzM_<?4*?(dOI#6rQaz3MSayQ&9=dSC-CNN^Nqfsk}yW63nVNYBzK@ME+d2|pVJ4`wm3okAJk9%BHqOAAoogDN6Wk8xN(J)k~xVM^k5'
     'Bb$2T81>jL#%T{ALfYociT7eXcY4_#hfXP_xfrx7SgWf{F{dK5rXv4{m%xs&sAXVRzryo6DbSd*1fMyAo!JlLJbGU7GtrwJXZDIp$|xmX-<xDbF$aRsc6t0-<Uu_vmR&`z6{u|LdD2qT6=T?9_^<}>jAI`Co9hGcXrO8U9%3w^z~keJ>}bzT'
     'oJ0>}uqi)23u!WumLMMvIeoEV$mvUR90;UQyoCZZtK6u8G-J=C>;?rUD#bx8P~@$DWvopm$v?JSEG|~1sG$p$8P`Rl$+B}(%c1uztW%aqU18V2AXn}p5-i+=RbsicTNRepQ1KVL9lu!;r(4esg4+;q)`nW@-dyoKRo%F-2^-zUswqX#9v?jb'
     'S{-)-$!2GJH^8(S6~whpta(_Z*??&jUF7VjG#?*@`kRnotK-khc!5>dCu_jAnF=&Z$qajcofn0&SQ4onvMGx5AMQSG3)^f6(*EHJh?}A>S`soeG*iY-=|_@UF(?Jur>!zsMq;wNYbv42S*glWDx-(rfi>dl;uDs|?GD{##sQ>A_}Z<A1h8<Y'
     'YM_H`kBkxI=HA|Iz2O43Vyp(G-djX*ar>}P3rMJ{>4nR{49Bp)E?Ha5HL4WQV@P7rop+27M};X96k7NQaP-R_$zM;TV9YGkpNU&rw0+{eavFjI6~6hY8E%geqFuHhn8ifQl#_Z{s7P_qKv}E%AUD+GoSx`1UoHq&KfbG?_CNEpf&d;tHA?ca'
     'jp*uJ1b5M6=mUr-?(gHfP}+}RrVIud_M7Ll6=vKs2A)Tn0RAmWikqk4+%Iu;U)mDahQe#LFOHFwYa8Iz>hL_A`!hItLn)}3i)x8+ZFPAxHS1$&(Qj;Rr*fa97z3dpkSnRWQ%l;|=z~|}xP9yw57{2*_ePt%gDav|>G#I304T&?Fi-n!4cfl5'
     'HgVH3l`&l=qKg!My3!ebJ+0pYPoD~z!QOZ)@e11x6Ygr2NrsJjkkequcBC|3>N2PlXgMii`B|>Zo8qTgp|(7M!=qE406Y$JaM_mJjJ2aj((DT``t$;&B;{76n<aRcd`~<EyiA>6X9tq)l6n_dnrMY(<i)pLb-=a}D@Dqz_7SEx*F4TZ>Hvyc'
     'n5<bMKiD5d8aKQj{EgZzy5tpffhc6WaJnxgl?9ew7F2C@Onnw9Gk{w_#bdfjQ+0fJo}(SjT^7rDs@gCjXPeO2mw>nBSrV5R7f1zOF^`EyBb=i#NN_D!L{4bfIr`5mFTTqm@6@~s0|)rAuQV_256h!sw`?_63^AmsY0h-F^=|Ot4XuJmmMRd_'
     '`d$))@dq+`>@t$`)C;=1oSU-Bd>&aAy)wT>9SWaFE;yzWTeXdAbLQwhITfXu`JLt0=0J6|<Rgxxz+;eNK|z5pIUelsmyjLP{k%;1hH1W}S7Hli{5MN@3Lu%4Ie(ZWh4RlrHUWFk>6VmfMt!xs_W{?s!Zo7gr!u~<y8*ebyO-%^1hF<`N$cpI'
     'a{<JQTH#Raw1;uUG4^iB$q}wRqB{6oVnfL5_m=H;0^+JCBpVjA^AtJD`!GwcJt}`#i7f5Y)a$iJ`ur`b&PX3ViiYfW(DlsCRuc}fM|R5wwr=u*za3}q>#l9sB(ma^$YuTLvq+1qhkO;%oBciY5o5uyEexMlQ!Lgxu1=!0snmohxbHB|kKo|+'
     '<6iWaZI>e`ztwvYNLY8hZ%D1{3YUfEP<k=FZFAuW)&=oLfN`Kw0Q=!?ENvkitwPcRf|8mcD*>6bH*W;XVsJ6uq4&AhS_;382NgSG<B4Qy4@;F<T1RaO1naG>#9wKr0_2riFpu4qmlsL<DC<>0oNM(nHY==Xx8rFOaz<P0BF$?xV}g1ffIKf1'
     '5h&RMn09pfZg4zcC1T|Psp3RbCKpQMBu;DzLzHb3NcgxNfx~f?c#G?}pi!ipnKOLa?TuPfkJmc@eq1jh0drflR9q5Dh=|WyS=78;m<61|d%mbP9tl-FW#b`3vneK~HDX<o>@vS5jaV-bS|YO*W<{C;G8he4Eh0mUG)A&K2URO2p0L$O7+~cS'
     'eLBi(AO;eODk7bef@#WzqGu%~ndt8)Pp+;l$OoFvP798jw~eq;r@Fx}NVx}kXTw8<R%%9Ze;hi^WUB@1t8uO>f_|sN+`v6K?R2+yp6|YR`NNNUulL^!-n#dOb}J&SHBA_~Z@&Y3wXSA8ChJ3W`)1|iD=xB1XTKI#f?)}0twM${bPq-AVis^~'
     'm<Z-WaFZ>rOInsJ{3*zFS)J^3-KHk2935u&wfVM|wMczp@lBZe#KST7CDtyt!dF?10_?(X9GSe1Vxx`mu@$1I&P+>ZEK{SbHKx}NyrS<RJDORzDwS@xI%{^K2heL>>(acrJE+MaDs?Cv))w7I#t*kw6T&<foH}(*q=jtymQ?akTLVK?aIhYf'
     '*j|(n_rB3gh3gZdVa=Ags&v1NdHL-o{2!lF(rT-)CURPZ5Qzv}k=f9qg_kdrv1+(fV-@NtEVdvs?$t_usj*eJ6(j9%1&Y9gh@v^eGmsZpfun?9zJq%&%n@fFPjR7b;leewDNQY=3)Y5dJ-IQ?jjj<)#Ib7Hw=I-*34c3tDCB-8p7f%rx_>sO'
     'Axbu%#uo^1+(?cKK6A-9@;3LKZJ6Yb^mpqKSagp=RT1B~TBf}U=~Jsx-ou~PS{$PCott^Ans|Hm@FZ(4-3B)7s-{W><<{C!$pWWMfM$mP*R@rZq^xNF<s7|ZKXxR{pDVog3~VkEsjxCt)WB5P<8bH1<PDJ^^oqH{*-A@HJcY9yW0BaZw}4mR'
     '<dhv8$3|hPBLA=_wiUE3V>~&i>JD1=p`NW7z=~aXcsy;~Cs!}$f1j;$nf@lgTE|82mwfIqvYKlCnrJFVdErQZSDVrRIZLS3lno0U!@D0!w|AveSOuz0xG4!xDx8zWsD4Mu3vDI(;<96+syB3@HF;mW31(FrfU2-!`_xmK&QDCIYzwa{oQo!2'
     'l9L*>8ZEOx?en_|{Ts;qLLqZ)i_p9F&t<`8ShH0c+o|~oyV($*rIrCswz7G~xrZIurz=eqyxr}NUw6)F%tk*ea?B#f%5Q}-iD18z!l6cF#Cym(Osx=LnOEwauk6f1A{%GPWtxpEk%3qc9kab#aQz-c#YtO-xU3t{0mb?>=2mUKtqp27#@7v0'
     'jY=x%w=#|zc(>K@ta7>bOw<Mdz9ieNcI{GDFsXsH{7)tl3VZ|@v9=X}fzWdJXGP~!YoT~5MqztnA0)AjP1<5Yc5PSAFm_AW635hw5UG{Qb5Xue=y(IGXD1dFVn6u#GzN_4r@FhE^&wyvIrk?K)De4mC@YB3{DHN+I=;VtO1AMK#m-jcD1?tp'
     '!VVH8TdBi`c-iqOVh4yF8#G%6Sl-zPmNzu=oeV;9v`6R<^4xcOlAX)d0<durI;V-m2hyIGDtpv9lbuBfqJwe;!nTQMvY~x!w>tYKJ89Dj*C=(5RP36{BJE&vOojGjQ}MWkabImWnZ^3e{4k{k7fI>)_Z9ni-f1yoZoFXTRsRVf`Z$%l+Jd!R'
     'BdyphAHz`Vw#*?{lOd2At!MXGcdn}2iW<ySfb88;cqS!o){eJ5YFCy`-*DiL(|UjLd*zE=nGffj#Tn5DJ)xfC5rIU#PQ`WI!kIf^V;1}>!dew(t4y%M0tH4Nd`_TKKY7>2L3TPX*J|gegWFWMrkG#HnzmwxJ!)5s4ODuSy2RY)i9<k<+2~@3'
     'hSi7|G69IR$hg!zz{)#uMypzH6k)0HYGkWXD(+WBIss+-3qlQU*6>PK=KwnYMXA!_*{NvK4bl%9GSTo3`Dw6m=XR$?=xH$nN|0e+57GNBwYFry*xBCoHzfYsk0t&AtMN4+fa1(W<yMji`(ihxDc^lNqoC)RQEc7o2$CWYyh0D#g7MFnG%?wS'
     '&RHKP-UH3>(Ge@PjKcfu&FX9M-J5!Pc6J~5cEMGIi%rLTUh^J3lDlnSc(ExoS$}A6S_!l*wlXdC+lk5#N-wf3bTJ#vEeoHPhm=ouofg&Z&b31}xB~hmwv-`5h1Cv5VlJ5Au&HFb%~Vo*ImV3?VspWXioK3Vh<8QR4-~QWA3;dOAIyZLOpFlF'
     'MFQdXzBL%D`32uAHIqDBxYG0G;v8dAu%P%1eOqb~Bvec73tEP@em}BAz$(P1N|A02!TFtVd@Y{etLRmcd^2R+$X~LC`T-}{$Pspr#RlygmBk92n?6zUGiANFy`hkX&YizuY6}Lp!Gq@J-^0yeIkBtcq@8qdJL@WixK5O)&>H_?0lbFrrbAPS'
     '3u$I7Fr<AJDcVlDNEf=>8YQlEDwrSyJCb|a)G1Xjg@&;u#tpQy7Z)D=y4~#-v-~$IcmzVEEOTitOlG4{^eR?Kxh?_sODbYoH1f&sV|tlRJZg;7QsB#@DXC3XH4=hqnJ*B-M;jUkCBuV^0=UoWj;DMMd!RW#IXk@#08z?WW`HbNSBkUKAb!v&'
     ')V?8S<=NG8gR-tp_~GH{WT!IypR6XB*y{2T^C#;O4EJXY6R=+Ll)lWK3!IT>#>up~d$m2)wh#JubGy?{=f|~nC(NRutz*_%CYgm(oVrs<+IiL9&qR6#k<Eyb7%1>Vbu+|JV`&A1AsMPFgkZgB0Q43q=E5c{)`d_M$B3AJPbj^9Y>^gM`ejT9'
     'Ba*N29eY3jZgKa&jbX2eW!JR;RaAs!4>5r%x@?PwDF2PJj4jc?B1%{}brr$>l?bp5NG1qcs>u)#Ve0^u4_wLD*Jc~8J=|usk>C#|T&gx<<y&zD)JJZu3F==HdtMo*eS?{(>xku6i?0@~?MQMCa=LF>&=AUz%MvHWRy%vOdJXeFHO#Y4qQ%1v'
     'D*66v4Z^s}{^-8UwYm$B?v+S<74OZ54RbOt)ZWiwmPbGUq+?7#qBQm#m?Ee)FDn-4N+_2!hoE}%pvoqtRL9=wDA(r+(jpE5@LguDFl>Zx;O&=#){-KsSV+KCOK@_v(jt{R=qW)%9G41b+JM!H**m??u4}Og9ULNc6~#^$G+GScbVj^nZ0Uj@'
     'sM_s}^b~5#XMHShfL?|Ml>Vro)LKBY7|nqI6`0|mWh;(hx67Dgt502+(kfJ^8VztFKc>h|F*o2E?kl+BI2DU>lEosYig?U|bm(|I>^(O<ne|`KJv@pI2fs$A$9r!ECmapGP(l8xN{ZM6UF(CSPr!3YY&e#{e3kQnSD4Lg{Vyy#o!pe5b;TFS'
     'f<m3)YdN>FR?CS%-JvVGnv>yWvKpMsdVWPUp3YG*or3g&f-Dsa^i}kp#oWecVexrNF_eY#=Jm<9q<-q#>1|j*fgh1WeoS*RfD?ERCbUKH{Tbz4qGp1&xuE(?xJ)COIX%4gDayDPB<2=U0NCx7ptAg0YCt*V*Pf$B2=No}2fTJRx2kJ>wIeQh'
     'MR7iTHy+Qhny3-i+9z&Rh%z5ywYtJAhe>>nsRW3?v=ckwaei$ogf7uQ@K4}T;WUrOg-1Wf%h|l}>e;I>KNv5IrICT}H>#FfNd+JzEh+Hnnv!|gT7q6SyL)x(G%G2ODpY^TZkckiGHbF*6Y@C<J(#2!CN!DrkA?%u+>x{Z%G0SO1hgda2pv>i'
     'g%x^{FPs26pO`68`!*~hRW-w|Pv&b@ORJjNczM)|yw?0cOhmTFtSm70x9qnKP_aSZ+ia%uT-qvhcHB*CL8IZ%{d7Etq$XRRm!)FSj>{-;=9iMWfNdM-MXKQm@p2_(x(A2Rr=t_Na&#zHfJxC6A+&?T)8hl6w0v=wC+ogBIvg}I9@bS6fC>3c'
     '`{n$yIsLV3wbOZEi2`Q~J2B16Xttb|{abgNip<wm?s)L_7nFILZ@y0FiFL@L^MtF>pDokrnCFsaMY&j_`=sa(LUDR{)D5F)xQXkVO-=>-tZC;ZH3*eGXx7IW^l1+L$yMz$0Q+exo1bw;eFtvmARtod3rcIlO2n8L_rJ-#d4mb{m{%o-Lz72_'
     'E-OkNd#Wy(ly3~1$7@nFVSX8yutqVVO3e~^DLNVf3gO<$%kjk8*Q=M@JAu3Pxtv_d8)n7Q1kJ?pZodzl?>QD0%{zC#-A>FZPraO1Qt{EG&ErgnVjB8|GbX>6v&^`BuMlk{;>+pOZnwm8&wrd89l9*{;1-dmZ89-yMP(M>zWo4{#x++}{vw44'
     'SBps5wI)gr?k1U?R@ypQU0k?<R$h<K8GEBjVIsOfS%=m0HOkZea1}Zm_W%hw!}t~pAaLeE?Kul2ZUSc|y$>p+Y82EEx>EAC0ypcSg(AX;0jcIX+z(`qeN&`HiPUfostvoeGlRQ#a`4qFQF_bbm4tTj(kpQpdsV6exAa!U6;}@CFY-gGCN7O`'
     '*TfCXWJnzhsLrQ!Vpc9{6AQ|z1@-in8?z-;rr|1CVS5fLWrCi1I>5DHlhMj_@{rV2xV{Z5_q5Y}+S%na&<VQGx9_B*f&v{Hp0Y}N<afp2E(W2Zt`T40KxYX0`Z)urL(KMMl;A=ox|mN|ApOPiBUQRFyaITbfFM?idxyh)+S5h-w)#P}2~a+%'
     'd<2bxIjr!NSb$be0NsZ(;R_j_ZwPl<zelB|%7}+>Cpwwk6Z+Bmh)Q3jM|NMd-$H4vbVsMHX!cz1Hpl}*%Gl*!qGj=cB-`>qIhP-mlw5fpcawigty1b4aA;Ch*m}hVM*%>AAO3$=BB{6-^U$ORqmg)Cttnr<2h)b7<p*bD!}pVk#%)b&SJg?B'
     'ddIO1!?LY_6WyR{2f@jfK8nLaU{d$nxf$w&ZuJ0v`N-gbTqYMRRd+PSQraPq8s2h=qEu~tw|0?BddjBPuFc|`$iB|CQHIy%^^`^-^QVA8sxJ#SAR(yK!l7@vb@vA-Mg`Qt2g^ufRi*Wrf-gBhMfET45HUn*^yYK`(gGg!OdJaF#w<e*3ExR>'
     'HmA5s=YbU;D@61HBL!jj)lg^Ek3w!ZfyC5v;T_S*`-4wXf_v3UirOg=zEUXBO5@CsX&bL(%Z9Di&@5~t`Gebb3uT{M%y6|{@HHJYcP;7vYeU}q3}?Q!a=W4&+X{+HE;YakYq)6=qkucSvWe#UIt7(-28{v*b}<4~pujF#(5RuHsxXk)2(zVP'
     'I#>P(JI-4(f-6HRv_PPGr7+slB@0mIr%BMG|ER~?RliQE7T9GDe)qBk>VxcUk&m-ey{r!{^@l1VWY5_qSu}S^{-Q6C-##x6Mu^`d@Q^*a)^M;=vsSegH4+ftDkY~@7(b;#!VqPp*C4HcRU{DoN+w;m%=1_5zMaQQbY`%WMRl9xeHiXR3z3tj'
     'L?ORD9T;<rVy1E~a0!mD8eMDqZi_c3ws^xIWaJxHFUEC}T)`wOU0J2SX<Yz%@wB`Bbf;?xK*GhpJ|qBPEI^9@<bAey^=HkiKU;;ieAAOr_sm=0>Hu>HKQliEWop}bf@5*j4@nwinc`Lxf6W`d)_4Oi!HDbZy0nKCmaisrr`gQ|15Q9i(ri;b'
     'JyPpeufz<Sd=JO@kvWc{ZjLgo0`1~J8aBtOWDc~nv!#}MPU~!O>`WFYZWAb>pUqqN9VC{E21j(0n;4C&RnhF;r=P9E)|=Z)sF8=*CIyWayjt<20WAg6R*(YhH6CA~H^#Jgpk}GE;4NL6Sh=;kbjrO!CF+P81sBQ#jIi-oQy%3xp-Tj-GDa;{'
     'B&)^2gE7^n1q1u+dCYs7J2ZMn{EJM9Ydg?B!rr%GxiSD#WaJf-&y6L?5JGbFfi0T)&Yw{tY7srHyj9P9S|B^eU$VX3>tLnzQQh`=-IM#?9v{Gdq3L*>Ov~7Vw-kNsC?<N^HJ95FOXb@|iu|ba16%u$Q1Wl~KE|-lOp7tyxhpTftDC;AYnHDY'
     'i?C|-G+<py#K^#C74(xu6#gw_Up*`f$44k0@lTeJ)UZn8Gb^h<w{9}qYL;xNTF{Ki1<BA&%_fA@h$shN6VmwyQ&RfT);Fv@as&FbEr7JhdZw&ZL#)#^tnQN}P0hr{63A!PMQb}rzIlsLm)ow1p3IjTT9$R13p$DprPt#+QasB(BRZAI>E=C-'
     'D(cmGW91HM$GSV76v4%^Z<HUBVd`H`H9G?Q*6rSzN=qGPiWe0!%)E@;ezSB;17M&W8lQKm&vfi4B%<%Y7@(A%OUqj128Y#1k3ds_uGznu^7a+8Bo$7xP~QH)saNq~#>U;8q{C!EnjH}_iaQ|hLcoF>#{t1L@pqe|pZXk9F`e2>21XCA1^Dy6'
     'y6BtJ<A!sgQ*$nCNT%b8%Shw7v38PUQYfb(e}=@NPqjwes#MH^Vs*iP$i31Ua8zl8zELU8yL*dq%ByyJ&v)$^Rlc~%E2ytleHAvg@b0i9E7ocbwT9+6l8RA+;@iG(XFdyca%|_RLQ*Rgh{owyB*7956S{)6#!u>nC84KPj4|O6c8B+drIym('
     'MdVjTZe)X+9oUvN-&dBPb>g79-e$C4Lv5`dX+vG+uf=3oF(#5>&{!LNE0j+f$g6pC43fmN=`{bF`w&)x>x14vTVaS(s>ur+NIFq@NjOQ8u^*~y!_ihnJf)aO5AO+Z<2DP9`;Lo{Xzh`6#VK#sq|7peaA7%=MPEs&XJ91=5Hp=r^*aft_|+<m'
     '$q*jDO@QUau)f+fVr#A$3fuTq<{mr1fXz?U9YbbE(c68!fmZXv&Gxbpsjz-_{G&oL8q%@lS|l*Psj6od$k(nY@VD#7<4WH{h+c3FQmf~!0tTQr<7tIXh(X5gA4G}LCS*{Yk_bgpijAL`YH1`F00Ay6VL`{@0y8(o#Z72$gGRA0FDcg3r#VWQ'
     '(odLkZCHq}>7c?*m`EZ0YQL@uYsrezU~}xhs5Dnvx@b9X(OOjvSOJt7MQoC62iiqEFQh3p|J{<r^0+9R0R>)GHPa|cv$TvNuSlkoz<Cnalv5ntG{~-!4F-99@ScYh5V&>(Q=VlB74NhIT<8<jW8F%pL)7EwvR@6ZCv=X}B5{tf=G!b8V00bT'
     '5;X6iqQH$fTGx~gG`G4u$GBK!=Ny9*&vkc53f719)%2w?MZAhC=8Lu&(x7P`?o&5`X)>m{+VN;W=*Zr{`^1D#H9Djt8G^ge?Y-IibUHXbVc|#jOB3?B;XvyNt$Nlh&bnYW>MPiXZ})8$t^4TddCv2>)fvw8kEtb`Z&yH~M*P$wqQC{y#jvw4'
     '-Dts^FNN%=N1-iqB_zGA*??N%HNX?bD&7wa3&WR4Y^3O~+|8h0=~HNb>Z3M6g2^!cwXtTVF^{@yr@djr51pEBwJ3{5wqYIGO@k_`v7v%qrFORrB1Jf)A{3=cV+07=8jan$I;P?OT=_-C08m**(;gSwoW!d8GrdjIZLa>kRi!AbE6wCP)ixV8'
     'BW!J^n}g~SeGN3%hDRYP*!O`ID!^bBh&x2*t^PYwA1mB~C;=yob!Y%AlG&ie0YA~qUuccBlb*Dfd66{Y39%6eEuCs&sG?orvnJ_9J$d5{1YdF^V*bYK2fOZU+_Qvpx)4VHGB`eXdr$$=8hYGbD=QFno;W-@9h}&qQxn)J6dF~jhxYn44N&ju'
     'Bs`_tV9dYmfI;6&kIdhytDq@3Bkg+jfYeN#qfA=uSb@`lM70z+?kr`a0Kq+oJTxfRuz2N2uVCG`u-lYm=;4lT4^@F_n|kcM4*xzlK6>+RFFHE>@VDsX^my-d@bkfdqnq@t;tYh_UmqO4*?awAu=ZBC?dULkd-UPM(XV{TBjUVv?^t)~1`cIE'
     'JaF%tz1da;MA7vN%YTL%sA*fo`T?!sH5OHvCK4NeG6$5u`5sMWx08@+Xy}e53^&T^#9o<+E2RJS`Yyy!WY>6K=zjLi+`7tjiFSfJtc^jy+0rQm)fbN*9lBUPU=+?_u2~sgO!G64VzL{2-4kw)LW5ue3ep{~b;7k#0PGjzbiw@>ser-W!5e`8'
     '5+w;KQMqNTx^^*>VXW#|#(0Pik}I_+7ii$r_kB3}nY-umVoK#?xaz)6;&aIe;1k1>!@rLBnE45H)`fMYgn`Pd?%Fq+OC)EO#(#_S6rX@C!gK<b$0;QP&E&X5MI$YiSqMz;lErTXmt}_3T5%(CW3nZm26z69_0w$Y7hCP<1JGY5Kzc_GA$f>Q'
     'W5{7Cm!;7Dp&95UiqcY$Co&<F>nTeQ^PB)au^e$giAt2EQ<RYyUjr&;hFmg`f_#B$R2$gE;sa$OvE5OD7V!h7_?Fm%)9`$o{{I7Z?@ypj>;W12w0CmiQmGmEeynD5!X;)VE^Pswfjz)~2XA_g6$~nubbB+Fgu6JFHBJW>Cq>Nwmp+P!i$)PH'
     'RTN42p^99#IHzvlxRUMh^~ELTE{2O)xkwW4G(7$IDR9z@3>2@3(qRfK)vZ_+$QDX(aqe&ZUmO*_qy')),
    'backend/app/engine/emc/test_ember_replay.py': ('86b8161d5d523fef', False,
    ('c-o~~?Q+}3lKrozn2S`_fCE9KEZGSidRMmTjmn>8DY?mVStyVIMXU&b0ziq3O1JV5_ZjxV@+5n@dj=mQB|Cdni3tn_Gd<ls-KV<;-~8=hS>y-fI6a8cYqeOHvn+kG_l+6{lglU#4}!%4PcGs#I*5|VK^YaLA0^``_w#5m57ypdt^WMupX$$l'
     '{(=A0;Qh<NXa9|V*g1UG>2|uN-9CT4fAr*gN1eagAH09F-+6M_`SXwe#n02dZ!q29{VV^MuCfL+w576C<xwzKVX!V#HdW;;Qj4G{dweyIuOlTysWK13s8B_`Qbn2NQK*WjDB>(FTwG1EG*siYxtiu#qB=kHI!CI^RQI^|r0ZhDJX>DORG`Lr'
     'b{XYp2uc+fpen)GW_msPBuK+~RCwy|+^Zxy!$P4IG+d;?yuhn!k|m3Py5Gd*ObNdxcwc4LJVB&xX4yQV^(hRKrIX0zG2*f?OX61{j-ny~vUo&fWj86yhlC-|Fb0P5@a(iyX%vB?ZJK*pI%nq}KMzzIB$y;n(`+7sCZ5d<>V;z$YseSN;^1uX'
     ';cW0LTA02ZjLgyhK-m>VH7zohtFjyePqM|@A(H-%p|d43i{9a$1qrs)EW8OIz{_~Ch(h54L|qV%&(U2IuL9y;I$txx=~15D><2es;7=dl5BN1^oEm4@<#Uy0;6r(n<#H{e^;p+blMnra;D9JS$fgI?I`lU9E1O_1P8L}XaTMmNm@UhAUfr#W'
     'JyyRkD5Ek?BBdYDy<4?H9r14%&C5W#FM@J5kH@C>C*1DseI9)JsQP?k`~EbZN51cPc~oTc>&SLI(!I1ShDW14%<It@UYr(DUfLaOi!!%)gac*i6<Ut7Cu*Tb%?c0pAkMSYyNF8LYH-YQNWRuVn%&HzJhGfUv&M9pz#2f9=|cT$f8Ri6R{<3E'
     'sB>5i4=H#e1rJj28dA`<05cE%^6*O8wCN`EY;x%~R7f<ct!0kL<cox8f=}KJKA)et>eaiCuim=q&B^II+?}1i9^mI3s$OE3%_5qYj00)G8uG!EFkbmG-NB1${%Wg&0yCe`096W@6|Y_0f}v7uakPE@`GaXJ;)GhxPTzmkG-Z~NX_JY>H26i3'
     '#%26FhW={;-ND5666R<vcn$CVy1MKVQNsf3iB3Pf9{fsj`0x@UIUjs-)huyUlKj6%XRoA3XE*j5TJtZ`UZgAky6Y8-S&XYG40|=hudjY`)!V^uSi#Br0oHKx+ZQ*|rra=1vCJdCZjWF9=0P$J1NAs?)#JyPJ#~Bc0P!~2?`%1TtIOjO3`pTw'
     'w|&oZYFo1rU%(aQ@x=@qdQP@{?d-ii`Rxo7+ZJHM(SGOIe&^6~mA?Cazx!0*9q)IJ_79)bcgOpO&-C3>e)fHJ*FD^S(uJ+kbYdq*>_|VHzB&KRt?$pkgJ{)L5j^u+(N2$3SKooW0#F3K0(h)>w1=I1Hh2wEZ=1yRKzX;*JM7Tpba7-kZK8Jd'
     'xT`2*KgzIS4sQ<;!@a|IMG**LzZ_`0lr5rE*@32+%!T;NKvpGiVp`H(R~RZzFXTm-=)K7tPF0<;RNg{Ty*--VvaFA3B`kiwQ1n;}brwLWiy0w~xb)O%%H&St99|OMRRgO+Sd_%+5^oCc7I{30Xi@Y6FU-Ig-EACAF)1rX+HAkbu=jZ*z%Db9'
     'ylkiy+39(9<MPEUCd{TG6OZqypHsS_Mt%jl2nPj9gQ8YHS*oW_)YTHtfD{2+h+%@rvIRFyW&xzY7^iYBmxVeM+*mDJn2lacr!2ssMF;a6LO4NM+(Z=)l+nVSe1Kcd3?M2P<3M@^Z69<{vk0;XE<jUJ?$}*Q?>UGVfFizts36!qCMt}k%J*Y%'
     '#`o<anoluPK7p@sL<8uLnmumit5E-9$&tARUkZIW4svsuP4z{wPOvLvU{?)CF04lL|7t4YHLyCEt1WO%1^q$OWE_tr;Ac}iUJ<daUhxz>CSC*p&i0H{0-(le4@G~FQVA|ctp{+$uUz$ut3IAK=aPwBB4OAWwI}3Yqz_!<#l@6(8QHHK^>4~X'
     'OB$qpnfU-e_Aiclp*rnXujIWXSjEXQ@q)=@nJnjkd-N_ND4RxisZ)>#=|yCJcnR~d-^D+8spua%#!Rq$wc0EfB6TQRMvx<g0>_gXqiovqVT+1IJh`k*I~+na`IUOnR~??d3@#%-m}lvQPZMt}E^yq&LhLISD|OW&{_l7lXT#k*LuB=`bNHl1'
     'gjShhyc&_U7e>1z4<Zj7<q5!_0^@IR=NFl#Vu^m|<0-DLSfxE)c3X-7U5Lmchh*Ir3+th)E{SmwmKWtDlD9i_h<X;(jj(ffM~8Z8*dxQKbxRJJ7I}9|u-+qE78e=DNrF<Z+Ub3}{&xIrcy|jUWnVgXw+su1#purRmWYIM+hHcrazJO{v^Q&+'
     'kvMPRx4!StpZZRT9fQkQwbxVtE<~YSQRp~#8ylbZ?(KCC+@K)<N3UrJGm!^%PYN5aRR)FjUXBS6WbnWZuH;d<%u{vlEkf@#py-<%fu=pYwJ6|(BQ(r`BaBwqcu;t>5}eVk_1J#7UeH6s8h&LF=WDd>;A}&^h{NcOf#ORVq4}sg8pb1c?@PGM'
     'B6T7gyiUg19Am6DXhT4mnxSzsWa8&p31s~{&3S8mz`sD;-n)<IK5(~n*0?{rV+~=3W8_-S73WD-hV?K<Oz?le<dyLxi4dQLl{6L{u|eluxJSeiG|ZMjGP0V5`cWNrRD?Z&uBPQkx6Dk#@l$D-)DmZRZv4j@NExvUqJ8YddM5ZBn@tpVcGZ&I'
     'vG#ThR$6WuC~J|yV(AY2roa^nFh9Vm^(b@~=u>6{PS%llw#pG`u8|$Db|A<bRXu#RFEln7vjp8)%m#x;b(LSe$;wf^mT>k64`FR>3K4ADr=_FzIY<*-3mr!t9H^%qv>qQHL*sO(Z_!o_wZbSon<v=9eoOk-+|k5!O!k5p%IKw|e#FcW#D|xB'
     'zw*ck4wF%D!z;05^K6-h_H>?^J;3^~@-n;tYv9fF?_B>*_!l!e+I|z&;LVUYi4X{@>5hn~M6>|L{X6cn@~-hJUXZ!6`2IHxE1GMh1$9ZZSMB$HRGppcA`RGkV67z7)<_R5=RTqxw<S+3)INsx%X-^%LfDT**4=trTrIQGYzxk)HMRro5X3rt'
     '9*c7THgWuR!~8PJ@(=+48rn8qnn$TEV>!--Lh_y?w@^N$h|q3UL6@K^7+((v9W&eium#CzSIPp~qKHX*(`Z%NcH221@-)VYrnpvp^uy{%Xxm_IMVL6vO4-$0w)e#BLUQAA8b&K0i({Lp*SGZwI6F*79Ep)0_-t}uUz-YYGNj#`P>fF-x9h4W'
     'T1x?Wu(hxpn>HRco7s5@132MOy_X(iq+mrOb)4qbx%)c6xiHHUBbp+fpU0(b^(+Dua7f0QZZVFdLa~Hjoe0qe6Q)v(W>4Zd3gRRflgP}ZwIy3#MIkpjS<ANjtGV9oc0H(@b)C(Z?B(eui}eL}WvYD2ZffsMms)+jbrj@A)?NZ0&Z;}CfP`12'
     'MFF6edC~u2gZU(}-dEGRU~E{EyI>&*#f#zL=wYI}KRlzoMZ$xns43G?VSh1%o_z-hbb5B~JcKl?Fj|x|#tP#lp&G!XwjvXuSiRRd7TacBEdyv+Nu3WncSI=oMDS!dy1U!*`OC64RfrT2G{%!)&M87|v^Eiq%b~X~S!p1DxnP%lO*lM@`vR$Z'
     'Ehj974lDlE|M-Se#$@z12d7;#texyMrzsfaqO-kXo3_nk2k@!{)tbF9qUgxX74*c|e4FZq@uY5H1+2)(P+^JV5V20Y--n`c8%`D-*wC_b`2Oiphn@2@C+lGzyr5<9951xmeq|`iv+uBnu8BDBv5KL#v|q6Wf?Wtn!~Wq;A&o{`gRB}bDHsi('
     'jtrJ*GzzY6;+pN{P<TgsF7*Lq5xxz9QW&BzK4EY|E?Mx-R=k#w2&)izd#NR@vKAIR`7wSH@!MOy!F#-5M2E}o$br64+Eee2^Tr_T^1h*1Ey#;-%xX+GjjrL_J%i?Kph#yMR)&Kcx&Wt=g-zL)bMO4W97@WD@uakWj~BLW5u&D~BBjGD4nS_`'
     'hZACyg-n8lctcm65Cyaa8)mwx{|$(Dx06ov&Enp@_ADQg0VQj@HEcVR&`_FZBZIL<j<a)QSQZ10a%ZQ3)2Yo*R3A1;&GYRXS-=*RlO<K+^o9~{<OZwKUlLqKCT2+<%%X)rYE-A#%%ho%nG`YlRllul8=ehbdn7=gNiA$C!RfM`F2q{S){7qG'
     '8QNjXE0RI$Q*in6<kefB66yqPTkfgqa`NVU@LBq73{F16B>%22%tE3m8TYf(_ufzJL)LbkFccO5)xwT(m*6_egNvx}1yMA*#w%w#{debbNKA83vae;Joo2!T=5I6AAjv|Wxq7daHZ-W711!31`GBBg55P)l0i4bd?OQu2tme~<;0bwWxATzK'
     'l7(!5M|z<_2%s}1CiD~<NMjLof~5t!sa&P)KGs8H4XqE>$W?NAMwi^@&AXFx|MlR_$<Oc3&$jjm&BSj|d|NRz0K3yFqBnio!8~sweW(FD;^AWqSPHS^0`^?e?e(6TNkihP{TJ$1@|Qg`@?A5YHwomp;rcd`(zWD_zpmaUGBn#>!%^;bo5Ss9'
     't(PqHCOBZw-yv%DWz^3nAO3S78>bhKv?S{N!taEQ)G?kd%}Qu%2{6)x)UC^68O%5H+**1(uV$6ac5CTfE#ruSYr39i%aAWiub2gd;I~ymw=IIaEX>x}p*W50#ucARH@39`ggh!_?=$p+cCabkSvl&#)S9|VE4(0nS5>1h4mm=U=p~kVlYN#Y'
     'l_9UIUWJSvXxmQ81*Ht;HDut>CP;KZ(++zYg{N9a<roj<bej68%MlM5m%YDKl-QNp*r-ReCTm%b&B{bk#&bed|M)@~qNz&Yo|M<^w{Beo;F0(q!+;!z>ACMQC*2>8*M~g{wxzO8+oGXcQL-r44ZCxR7-(C=L@SEAu0guNXi5}Ghp$qnqXR@z'
     '^pN7;RKH_NtCuOozS_h~Jp9NM=j7#C#Dj}!@Odni(3O4oy*gRsifXy8*1$TV>mK(Ge{ia@XcC8{jdj9P70b!2R`E%e=oJ~Atgs2?fTRvd6~&t%4~yq@by0GoM4(;+ml(}Et&Hd|53A6Fs!Ym-;CEARZfA*|I5h%?8cgRwnP%zlQJ&fNXrC9P'
     'Yg<YtR4MyMvv$TJ=MEjGSyqrztDvDxXRq}_qS&>fLr+q5rn7d-(wy59Q8zLhg%N6%geDa+d~C=H28r0va!2Iu2k*Rhv|+e(ZUckA{{)COwdClRe=E$pYeTg!lsRj6vl);MdmCPkeTESqW%9OOah%a`pEoyQzuu^~D?ZuwK`ZCsq@0ONYB1Y)'
     'b$1c0^dJf8;ZiujZxKw9vP~aNx_~p{l3gFX{pplY?{6;QfxcB*TV|_h<S=6RuSH}$Q`0e3Cuiu;UEw7`ei@ZM=Zegc8N94(I%KV?H%Vhsf_0DEoE5CK*$C9Nm1bc{$}r&cij((14&0*QV0&(RMJF<7L83&qi4k0V1f<Vt)O(I-xO@Qixj8M;'
     'ua06ij*w8i$7fQ@fU19Tb^xsoW3Vdh(PtZq;D&p{2fNrVMGOzzKzsUxsy-1{J594y7JO>3D63_N3=OEn(}j2mTOM4-l%|<dI96o_>Vqlv!qW#7<nVwwOGP<>uvP`S(|VA&l;y}So9aM=Ba+3)G{I)aO$nOr+}@f{29R3Yz`KbTkzPcZuQwwR'
     '4$EnAeOV!ktZxo;X|v`ub8ZFq^coFPBLg<?lf7hZZxjJ8a+hQ#b*q6lUdHo~xc>MtC}^x|ncCbfV3}Ba<k^Bp<^npmiJnk)5h|;dMj|0T7Hv5#U?UycHsWiE*+Gz=oXano#MZ2E6997!{_YUTym92FKG{$fJzc6Rs#@Jfb>u6K;yruP<<a>_'
     'UtbMv7%oW#bE<*t0$OOB(4`a`SdevzS#BxWMm?p5JfbJGW}%u!6#(Fu7_-$5Rmj(pc;0xhic8&2i6s)KX_eDz)@E(H8cj0Gqxywr!&M2REKWY>G#lKg?Z}20g9j9(LyG#GtFZufIQFSR(x)@UyR#RJf`c-;So?9<x8$I|MaAJT%I9lX#J<I+'
     '*DN^&?UN<%hx(?>`o^f#6NxjTTdgmQ;7Lv;LhcKSg*FZmaCpRr0qBS)x=|)MCLn2QF%n`ai^?&>-f@HJrKg2awAxq>1qWUY?(=QU?doZD2R;jzOFrhO^$Ow_R&&4v<_Ik2WJ3?uQ{u5$rw-cblf`xr>GEsXaGtg~;<@S3_6Wj36F8p<YO;Ao'
     'LGC&WXAE4t>Kn`6m-rVG^?7&Ge(BRcE{mjJa+RNrYyURsscQj|I`hHpts){;a}%T`OrJ?lREY@~ig|?i6~jaA<Ye`BZN;3M>kqT()E}>HnENpk$d<!T)OS?0VW5pCTsa`a<Pp&lS2qJ}%vwLCNV^enx1Q<HTgTu4WLuO)*HKEkPJ$UGHJBcF'
     'VLY8iIb-5sJZgZZl_SMUf@tUoKf;kyEV|L`>#!Bqt?h&sw_4`7lVDB~ZIkb<>g=5ed?8T+8EWnDS}9lZz%3Rp7uc#*R$hbkd5~X3d?b;U7^S-Gc#|2lV-SUj_JA}ba^o*OINXy=Ea#8{bsfx?Q3cUigj`eziXhJeriHCB;!h%I<Tf9UHy(;@'
     '1DiHZ_5~ELG#kb(2I%6l9EGEwU|iS%e9PDw(r9#008FJz4skRBl+$a&hhwP?GXB=zpaTY3c+VLRdm{x6zMSYl#{`y{5F+{0s4xtVa~($)23N94qQiu6ng9L;V8>_A;GpeL^s<pm)v;AG6SDAj9Ou-j(ycJ*OUiet*H5_}yS6lKwKM+bk@=RY'
     'SDou7pUrc#E6_$?g9!P)iLCf@Fm1^v)Coe<*?>50AzzHFU&?axjI>oE_83MarBl#4^sE$CuY#gDqTQiG6LiB%kdxftYB1~_jp)&sFSvR5RJS}G)hC34;Sm*w$Ml2SZu7~pJUP}+nih`=M-A4QP~;}d!@?GZX?|*Y=}aSKuJ06ny7F^4>Uo{%'
     'UByF65?l|Tj2t@d%hyM^rsA619n&4&dpf!kYs4-<W;05iP_{x(jU7aKbPuQ?r&^Rnvq}dKo01=w@5p+h%#GCE&hH7m9iPPU0r$p7ak5>^hO!_0M$WB2kaM;p*^XIRwJOBFZ%*G0d^!}lYf<tInMWU}?R<x8f}D>KSHR4<?@J9<(#G+2N_Vnd'
     'rLW{*0?5bfPcoiYiCX?>k2uM7v4YaE+E_apBC{dq1l4`Hk_K%IzpU<)UZ-PGjaG0r*XKDiM!EHR`61VHw+?!S?Xz>7HQr?p+o}O24vRZgDF}Zz(D=BJhSA2b)E~AzSifI!9MTHk>o*t<X;``<0Di$99dM80=F#3x(r(XAejBcakK)y%(TKK|'
     '$zX95eTye_@o03{Q@4+vt4H4dWY{pWZ|NcS^doqmy9VX_d6{iBzPhFAFlhpNgl7KB_~Q1gfp#dh<+C*KAw$jph~OC+C(vNUE4@x?<<MojuhWjw1@loFV;dq~HDL;!A0$1KL$g;5-Y^pnqGzR%tY#&7YyA{@Smw)%wXx#Ra`;&D)vPXgaXzt;'
     '29X~3f5B^Ms7t)yC2@tBF5t&+?=~Uf&}J;4Ut)w#cl3h3Y2XBXi2L@jX4zxvcE@aKzD_eW1{giS2>!yVRReF^h9ZbV`RInwq3N`yFL!tFz;fAj<&;qPQFWvJAH<!)T@X8lqdKyLm<&v31!>>kPcVP>)%ZSoTQk4l=D)(f6Rc=>_Lf_3`*aY)'
     '7=%<E`;PRl_Ts$p|3=H+6neE=^;;xx@w@DbA6WhoFJH*i!G!)8KHY`$z#KyUZuRXG6(3BkZu<)&i{+rlwOD3c=GKDSEZH~vK0xy^(QE>dS-|=<j##y1LW$`tts||bmWdbVAYb3LZTouL3cI@FFf2Ac<JlsRJ}jJCyV9rXwjP9`&-RCSyYj28'
     '*Sch>E431}tz#Z;tUmN=NTw3WjwCzl+<KSJeeL#Jx3(L1TW<?O>*;#8p1SQ(+~x>Q0~fR)yas6homzA@%Q|`YPJKE#JF|=n=g*@hR)RkySj;Vejr0q-!|A!k>FGx%VW<ICm&R(0(*dxI>EI3_JKv|pS-wv&)Az03b{dz@<OmAgorlzTEKkZj'
     '()h+zurAn2ew61~Ui8oNr9J>npWajQ$Id6t-v0p$0Y2*')),
    'backend/app/engine/emc/test_ember_share.py': ('48491fccf4a2d552', False,
    ('c-p00>vG#hvi`59n1fWU0R@6dN|tSU`NN5oWACwLm!)iN4i5_p5<?Ld2`~UCN>-^V53$d%50)o6Uw6;oLQ<BJRV5NIm!6*Kd-uTKsc|&9)M@-QS}vdJ^dd?1Q@xlxEp<_bdNI~{Sj?ha2g@7v`)~hJzyIqu{HIPn{BZI){3+~pde1xEPS>`('
     '=Wh;<4qtfc{Ktcn4?i7r4xe{^|LxzM!xu029LG5!fKLjQEz2ZJRUF+EY8Iujj@2~J7Ai}%`VdW2nW=K7)gqeAfKY*#s8n-cO3jNvouhM}OmsTYs?hnB09~hQk;SXIRxWoII+V_*d&Lrfu0vW7JMmOeV%0*8HJW2yYZA@pg|CWCjk9v5G<9R&'
     'YNqEg;X|lRvwRViuXy}Ax=|TmtGDOppHxz)Bvl)$HqOv29PFKDD%IsW%P)O^$+PuAM3CNo{BRQNDf~=gOA_^$zo_L+Im^;R^)PjCx_ilDndK$s7y9_fR~KKCrLVpeS?a5d_BLCU$sB)g@KWl<a+=Kb9v^%hmAXt8S{V@Z?pLiCjo-1JmytYv'
     '#c9aIWmL}Q$=J^Ogx9^j^ADfYfS+BvOt83&>DgW8dYW7h9KDzd?xEv(dsz|a^eV}-G*~TZS(i>^P?Wg~V4knuzx(m*^WVcaug_nHZ{B^jJ?g1)iu{T|eE#_H+^!miv}PE3L9UBzex+S6SYoZTEQUv;y@H5=al?LRgegM;_Taq35zwHKyb#uH'
     'Q`_-IdzJv{Y5{SH3Y9L^<9@zVY4&T>S0_iEo*XPF9tgz)P~4uc(0r1CF#(?c{%I(47A=4|dH)~a!Zai(XKx=5rGPA6buAzxoHeAg-B5md{qFr4(QCB#?u=+{S<$W7)176jycj(5)gnn(5R<`S2fVSj7wf5-%=F~aT|<{Z9w2`gSvhbVug`L~'
     '%#*Zqr;bv$Pd>dqJA0y%DMl$hFSL3>OFy|oAI-jV)c4ADoaP9cIJ_nH090?-Kkjr!cO&9U0*--cR${QMML)cm0A~V8XPk!pZg*r+W!kuf)-g$8emUqEG$H06Q__sFK3FZG{E7mav`@N3Ll<7^HDo&jQ0SvlgNw1(e6`e|bT$<wr=a@Oa#fNN'
     'fFhf&%2lqRKOvcmWVI0WHcj%PRR5&4|7p)st<uXBS~ehEL&)TyLAnfb0L&Hv@QzmVGR)Hp#$2|3jWKzUlIEPd9ba{Vp0C{JJ~MA{`hz*4>)}!Vcx2#ZE1XGJzfk-18jTBAx~s7m`E;PVosM}2$X=(@?;Upxh%`zclsMMnNsJ@nb0Zy|O-r0y'
     'wkqkcsGnXz)Z|hZW~sif`gAJwLUI%ur<kg1(C_@?o7caf*J@8}e(i!`y?_;)xA)`g_r%39*%K9$;c#WnL9J(9vKWKJ<1q=1!6{#8x7(#N^wmMv^N6kDV6F8f2D_g6t9mxt100eOtT8+|KJJeULlq^C+fAbdt95{ONt@-9!O8pJEs*>8`4_x{'
     'Y6AdIu8RSa=iTX>lYg9?8Qv=Z7sKBZZ=Nwc(ZEyZmH^)c@z@axG19*5O+y>%oOVv@dbI@5pf9vodlVLL4B~YIa4XsY&~Hcvgs|HIizImXg5BurWs=_vT<X|3$7h}wBt<6n+wL6ydrjIE_NcHI7lv+Z&@kN*F$hWVDY*h9L*uO$;?_KmZbJR*'
     '3hW*Y9Y)s~0b1jkdqc3!;5=VxkEdd+Y`_6$4QRN1HE1oOBy|l+Wqwm1QCo|$Pen@f4G+-Q6TK|eJ05eA=ULu=j5Q+Ohi-y=!2f_a(0i_zS&@M5H}IPZ2#!k13JFo48#eK&J)jvhk>kCxN7)rmM?9_=8U+MNzUqQ?yRU{F`h|VdDBAi(#u~E0'
     '7Cg79J-zxkrVJ85+FWEB)xp55Z-4SAfdc<{#;4;tX{MlnO5j@~K!+N-jrD;M_F9yUO}S@pf`u-lFq^uNlFvWCKRNS3hJbx#Pl4NS@4Vnb<Cx%6l!as3>Sd@oWFg&H3X>EW9qy`D1Z<koSWV=+S`*uC0AB(2xB-|3<HX574CYxB7cM!BP~($q'
     '0b5WM80`(6<Qgp4L<WGG$S~zBDdsw*Sxpp0^Nf9U30Hei;bue&axg2)CGa?V8_*LouwT8=1{-fH;kZYRWhD&C`Es&8pMjjncj^E?%-0lf%s3p#40yyHP&83N00eypO^&Zfxq9+vc+eeHMi6VV_u^JFWq&0xzQw|oHt|B7Mu4=91-CE)#~q21'
     'V2?DSA*jk&v%*9S!Mie6Je$XeMGnnqw%)$Xm_|7aH}!Vahaa$sob=1BQ^2cr`gl0S?_+3v=Zqij@U))Y;F;9gT|-nzO${fkw<m;xcoUGf35ZOnkhWm{fHO>s44GF>yI547diLq8YCG#e;YAXJ<$CB~^l0eNF3|pc)!J*c66Cn4&uc>}lsWG7'
     'N23kI7tyuLtV(wBd8ZS0I@q(D`&Hz}ot}}Gxik;^4-*-$Y@l$EmNgDX)=(Wi?{;h3M3c4+QEh?+U`Ao>K#_iN84DvUy>B3~#Z_HWys!ut;3`B4Gx8qde$@!YObno+3z(Hx9Npq{Ng!is>!WRc!@NaoCL#C?YzB&#+g!B4HGJf<4`KsWm75fy'
     '{p?`GU66zp-TtTnuI8zc(2<q{UOhum&ud9~WU~pCO(SmFP3;ukU?ur@F<y;ff~hViGZ)Rx^G6&oP=MjG_kd1T^z5^M%ETh|yBPfTm?6U0iSRbLSnvLRB2E;`deax%#p~<|lIkUxv@POAECXQB9~__j6yf)7PU+!nXvg+^h+nXirt0C82&*27'
     '7~v%6%rSImK1I6-1Q{=R^lhL(g9=q<8I(VHA#?cA0@L~zMFhXQEcARTVF&Oaf86RZSRxaOIDUhB4DTV*dV~TKR=jNRQHPINxQLr?C#20c6dTy>aC9dt^_;tJ3_R@Haa}WxXdz5U?avH<Ue=t+T$X`@GPY7o;4_KkTu~e^U%vD_c7v?1%qb?3'
     'dmPh-BfZTiZSQAgSNXXh&lEhi1n;^9`QOH_d94XR%o=rf6)-tL*WlMx0-nX2M{o0N74wUkOkOh<!rWoMH{#t5dq$|X`0h~s{@cIlw2BNo0(v6`C96g{2r8<uG1w%})-mVejGd%$S#2WY<bpL4N#C_0?v44&TmIqokN;!c^Q4$2X@W50dWdK{'
     'h*Aoiw)=XvZ$oEoIQRs_$70=kocgWdJs#fMF`S49O56|`;f6^7LJYuL;$G^)iH^Q)qjst%Rt$NzbRi?wNcBc-yRviQ7S)a#npA8;#NxbQoe>q61tZJUfq=0U5&KdlaiK!k*nqxFK#E`$uWnPlY;kC2ZD@?J-)kM(mcjld$C*5gdrXhjAf!0D'
     'yFj<JdHd{Yt=?|;MB1Bnh~<goXO=X5N;FjyVcRNafV95}#-G7U;j|-9n8~ipQvCyBJ0A9&of!(-*$c5tVnLF|by}mzlodpz@pOwHDpp{W&4j9vW;PjQ&Y5Chk=7fdHpjCr&|%lBf{=xd()BEv>&+;KGGrW&Krw@0{YT|YUE(rHDZ;?$C2<cN'
     '8{#c7DvH;l7h$P{QvT%r2)D&;l}BicCudJeHukXlMii@Inb@Zh&9#CS#$-?*Mf=d@JnQq_n8iSMOXf2pR*lLD3n#_knkp3t;30mLQe4k8Io3EBV}Z?ip(o2PbxbXs1<S>7<5f<QV6$ajQ(%*&)R5#<3=#XC5m>R?I6{`5UF?^6m6@b&aaqnP'
     'm*v|^m&w$I*vPFIg6&Yov>MNSU^&M69sz;m2(Wwl+islk>Z{dx(x!g~b+LU8{;u&xtaX&bF|UM;U!4un<;FT1@wTF7iZ7zYIF8tXB7wWz-){t4(1jdr^`TUIo$kwnP8a`?O6_$HkImbNROSyfxjplmHMN9}SsXVsUK~4*v0fOrO9l+$98K?*'
     'fn$kUc;Hx1sXoH4g}4vVCGkdD86!x>JcBm4K#MP|X2K(wrYJSRHWw{boN38rk$d9!LWP=Q>=%Nb&F0g(*%D&Y4n1hwxNH!|HN>jbgstv2B4kSP-BA#w%FvNw%W9ot?~>IfzoR13wNqOh%UCvfW^-pIM6C#R-6U5%xF=bVb<!SvvwL)BH%*_j'
     '_b|^2*)vg%${%XAWKSb18JkzFT&3h6o6#<3`C`9nBE9C@!~>~41h#B}(o98hO!+TIV#*;CWkf)#L@!C_^+Srp?0YAL9g}Z#YBD#72(n5v%OH&0FTb6v+s+0$oNsAn1HCFef1%?_1t>V!#o&~MV1NH|-RH`2P(kKJ<JDqWxKI*H8AQL`TZg7%'
     'JM`y{j5s~C(&8L_-rjk4UZB%S7HiiaF+M)3F@PG9s&#;7Gmg}L!HS=pVdt;Y7mgQ{+4!b}Q{j2McLK-IK9g-63OXWXv(*LmlcZCkc_=pySnaV>(yiPRdcsoE6~c#RUCKA*9j}5mgsy%$Vwl4td8{E1xq8*rM?8<0?F7OR>sdA@{vVE=FNlnV'
     'CJ)kT*grU;M7R*k%~x|>4D1A|eRx$L)zjfLwHr>mjfUZH|1-m+%#`yQKh9`$Pd6w)Xa7~_S>d`zjY^$Ib6PHw1+c)7fzxr+K1un9*Z&BAKK+ES>*S3m)EGyxRBmm+I-X}^3TXInYCo`5*)Y0)l`auAxHLl!%6modY<NoT2sb;U+5<CH56nHI'
     'WEo2u6-9I#HX-#rVMUw^d$)+N7l*K-LN43}X5OK^2<me^Ek%_XtnNEOVi=F=7-;V{+QAvNxz}hmylASu#~sfOI&4y<;x_L6JUkk4t;D6mVn9Xq+Br3y-gZ&3yIBm|=dp;>0qXPc88ZeS^KO0oLYb3NEQ-E3eTo^BG^)Ic?ZmOqBJwM%h|l&@'
     'x)pjuPghXO!UeC)C{pBXeizHED3URR$0nAzi^djyrSGk16Nx!BMee?M>}=tQVi?!TAdz|^>T^o_o?J3bl!PN43eJ*F8k2m<%u=^?$-Z)!YK`Vsr=7U5tnSwG|2AOeF;f3F;Qh0IBMF|iSLu2Et?FC>?FZx&3Z_NDNQ9GCuKXBhL;GaE9Gcjq'
     'QwaIJhIBQf3!{z64)z)CI;OGGRvGcH#)$vXFy*DNjd)<>mI;noq3fgpAyCwv)^95n;+V9x;Y|}>fPae2rVWO>EN>OVOvv0@slOXRcl9b`{B?)N^|fiBb7M+5U6M7!dNkF<qwH+uP0_fj>*!hEXe?^p%FY~_&TJlsbQ!Gnp{2nNq%43jsN(O!'
     '-AMcD3X#Yx>ODJlBzc7MyCUW=m8c*o^#WE@eDu64`HK9oSz(w~nIOMzBwV*!4NgtBPDJrfAhXFZFFGJNRmaxMBU29OZ5%&dC3926P=v6OieSV#f_TFe#(<nxyYR$NQrVz**b0U)RiTMQ?C5ugQk#(a6bpUcvu&OvoK8(IPdK!l8;+o4CXE|e'
     'rSjbR*iA{`HkIR{UZcvU@-R$C>c0kt#CW+=e<in4N^7S!J#D%juBib%naZzzdpRq!J8MbQ&i5bd7?GmrW|+p1LyAwc{HDniyGhukRBuw6TSW+)3%=wi;RxCVfRW_1Q3o}ps7OSNX)n2qxsI-M(abqmbC4P?ARRDtOrnRXholKcHgUk@>mJtu'
     'KMUbTHt*=3EZ@<{+e{4Smh|^U3nJtj0Yjxmc9Ei0y-E@8kl!zAbBrMLk`m-o(7aqz@{MmR*_!ZnU6L;tS(o?u^SUI-9S_$eD`00^z+U`eVD>r!UEPCAmk!8LX<SU8aPa%)H4VxRnv8z0|E<d#6RJILCF11fL)%Vq-Nhhbl;Bo*mA7N|pTrw='
     '{8dU<n4y-lyo3XIyN@C5@-;jwX=@a(@9sn6o~%gkTS#rmS?`ZBij^Y-y{!Etqi4eB+P0?px?~?h^upRCPvCAA(845X-TTVHb)dT;G3NXps^vd>3BUAP_2O^V{r=2#g?lb3Y@lygp-o+z?%5#+tbR!m@V>qK3)SmcGMQBgT(((s-g}L!UUZX|'
     'u5uT_0?~plL%#J&0nUfFJnq9=EFP9Q7t+YBtbMzf1O5Ky#X)gqR#eZuh!Em)O{R8f&{1D*X!$f4eNPX8sJbd=2jd&Q&Npnvp(<wBtm|=hv8q1Tp8_;}+DMAV<~l4qfE!)FLP=3ENhkAFtYgP`ECf}y%F8q9g~h6FK7+a!xNZ!f&9z35lBHoA'
     'Y*J0Iw+VnXmqxZ{f=70t=kLPGyVp|Jh5q|etZm!f*vM`=9Pw=<swrf7N<P;{{jc(>2oo~V5VF-$lH_d1tDGvuV8)FyTd%CMwV@4jy=_KmkzEAXEEizdqvgJF1!zMKxweFGBQZ(RhU`&u8ID&)5Ut{*4CmR!h2{jq>-U>u%X|gH&%eVjhyyX`'
     '{BLrdHcH52&az9&OTK;|taCWRVFl9OhNQbhBD-auC)rTU?3`=)<t(HP*J3^nsnH0#`BH+6cszD08*F)ioUa&$c(p7uzY-$42~3&3hGiCHt9t?b%|tx*0=akCp5AbgZ~(g<kr$mm>^n5<`mICcuS~%X0Bjky+D&Bwkab$Da&2V+r)Qq*{fx#f'
     'Zn>fz+~_Dbn+O(JTF&eXRE@8?&+$Kwt^As#(`>+(zG*V}Zm~3e1KDDhL&IErf8w!z_tqTiAZ&GP$?-EQ$7ZN8^eLGLiLbK!vZ!uiaJq&(@Jf!QCg_`Ndz9Xo#81mq8DXc?Iqj3}bxGx5cmilKfeLxc+$uM5Vp582H(I8e8(|v)E?meO#C0f+'
     'pwFR*u`BL6?s#=L&oSH1)i`MDwWB;(Xp%9B4@`IfC$2MUDUadFhaX47x35p%eEj)*WO4+~>ARoKf06v5%=u4!2Amj|a>!S(ih{B8?&V-3|N9XOZy$SjY6>g)<Jqn;>Cyak%x($?XU6Mn^P9h2jcHsXv^+A65aUsYbszs%=h>U&Dj}U>D<+si'
     'CnDD@%vqfOEy&XFY6;tqM|eL`yhu`h2@%tmbfbvh@)ddQZp&WMSvN(l`F?v>zmZNbDz$<0WR=q=V$NNKNto+NmdE5m?{dW|*zJ$b8td#^M8q$%pHIPOPs$r>Ua;9vT6k3bYN^%8=v8>vq&+(eD$<zy8;xz6k##1ME?D>tR%r2sKrn`(;x?Rw'
     '=_k|I;<y?J!QIVK&s*w>=;l^-v<cWV3d(+6Dz_F%Re`n{U3N(AJytqBn8`E#R^o|#e0o4?&Lqz$M`1Z|lQk<ci&o$hg9^f~j2A&oJDdpdKj?~7q32iTL!zi)VUE&b&1o{W^h6<ZSq_%1P@ikdOXfNZ>3Uiix{}|e>X)y^S$tz^cN5qnAUGIT'
     'AGK8m7!yc;m8&9@Y1|Ty&4ZcAcLXia3SJ8bss-};8!OmvXasEKVbI>)g)V1V?DMyxTP_73MCDPmhhkv;DS;f7RjOd#kgLH1UgHmb6;OS5U>vcVx;8~v11I;9r(0nK2%p^@r&oI|b&7cEl(%ANZoIojz5?&nNeHMa+g?^TUDz-7cV&#KzSgCY'
     'stm!-uzS=w^3@St7dz@4`s!Jy(<X)sXt#IuB@L#JjUd{)?Gcn)^DztG_}IR#;d-xj&8iP`Ox3)LtZaM%!lhAD=i9krcIk+Eyu*kFW!<s!_3J%ls~0a2xR`4J?YM>RwzhQ#9g-(iY{lO+%0+{A+(TC#{e~N4M42wu!$PYu-$65lt5=PytK``i'
     'w91ojU~r?$C#`}NW|;CKDIKAr@TF63eGIR@4Y^NhF4dZSIttcezON?<lWV^BTxY3i;Vz|M*xj1$T1|GY>3Z~?<9qCQH5snSYg?)DqITu}`{bMq|5N_3_^HX^GJi!2W-y0qjCitT@H@868x!R!*aI^$JfUk!oIDpOpFW=LT;K321~YrzdEzND'
     '&khuEaFb9Z)V^%XeoXSfy^TlJ0!6?Ndi{|V=`99-DS0`#8drK=NY=#M%{OThbF<o(YOA!0aq_uNo62XY{OORnNNN5x0D7Xc$fHRKZsK~+nm=$#N~xuZpTfqG>U8pfc}AZuQkKdfQ@pAiK`O7exm<Fou}KerLfAgv>7c(%!ckRG;X61y@`&5$'
     'b~SUHW4vLx2z+H(o4-w~E}59yBiHm@KLdFVzNJf)`|3r_{jt4LvYBM4I>>#e%kGTv_61RwQ&SIpkV+0jwRgVr-IBp-v5|Ez?APl5m)`QX=_hac>Is&4;;SdYmn=zL{=S?)43W>~<vVt=m`k`8I(}jekNqZdV`yh@Z!aOAgJSzI<j5%u=_AxI'
     'bas4&nosCXD}SRZ7AHxuSYv?v>k~n~D09tU4uhjEQkcU~lUrX5YJZpheFlA<lrDXt`~UH~rR)')),
    'backend/app/engine/emc/test_ember_shared.py': ('442eb42f5c47d422', False,
    ('c-oa$|8CpJ5&mCKF=hTRnbI`nAJ?8z6>x0%62y*!SQlKY3Is*2ES@M*w@XD51Oa)7dxm?kJW0RVT}qVW99qGU#ogJN*_m&?8NT?-$wJAKQC6IY;xo<H)ub%WS}$l6CsR?RC-HoaoyV*YCt{YIR6<pen2m&t)FhT74d!e5`sH`}`ui9BQSa_`'
     '?_+cmorb4>3)^A4UU&P~$LD8%_o#n$+`GFu4o}1I>z6<9@4WQ_=6bA>lDMErnWyw13ME!l&a12}6jfzODk~B}y)@$`y74J4Qi@56I42e7f?_pQ^lu@{bP_|$l4fzSrbUreP%sg6d3AOF^ZULwpgNQlIBo7gNm*1fPAbYO{9fcKJW?Xh^|=yX'
     'k`x3g@wh%xMrA+`B|Xe1S+SydtdvkxeuiAklG#+ya#AX>*Blo{&+Xe!y`3`Si@r$}PlfTb5UYyHLf|2;Xw0_Y&Kn^GWy+d_7n3+2Q#ppqKBV=@S)7XF#T@_TR8&SSmd8*{BUw&iULSy~%YsZ+NiDKUkgJMS^to;FtF(>C2q3}UE0dqvD%{8l'
     '_|yPHDN`X8WCQ9?WVt+!m+_k3+~4(lgl7)Rqq3Z8mnNC2O1Z|(a`B3a5*MzPrJUloFcH)_)fxj04ytka|Ddv!&E}=7NUc?CEXx_(s3v(fBD?+pkFD0n-iLeY>IXN9*rh1)0x49Pe-^G6%%QEQ)Zl#Bf}((R1R1a?D>w8xkFM5mLXLIK@w}F?'
     '2Ok3)LKEED^0zStcBxN)@_B(c{T6qqcOIS+xqzt>7S`2axDi&VD(^ck1lBA{BYs4ztw#n_cXsiA@S)YZxqN&3fXEGot!tlN_kBPe2<=ioxNiIS=B0kXi>+2G6=O;!BAL2X;!_dN1VB5*ud)(d$MHHXwlJ4jQMqG>XmbRx&=F;T_>@GBN;+bT'
     'M_bxd3BFjx)}g<W7H0z5a57k*H|Vt6VK~G#j`NC!9e(U|!J<#&e4!@YzFY`TTQ|axG0yNuUot=xkyv={*_)*C+MSgt?l2K~+I^2=^}z~NmUo?Y*f|XypI*Mq#iOzpa~$U$S)P@$$cjfULKE>oD?rdVku_B)ONNFUY-uapm*NEER8#>S|5H~n'
     '#8aVs!&15c4QDKwD->`GyV`y~SY~s;SwFn)2e-ZJpL!pIBp0!CcemHRptd;*e5ZXJ_D7_6MEMHoI=#EA=u_MA?J?vx&hvPb3zru>6X-mijZ$D{1HuL4)3^kaGWD{|)>xi0|1fTDz*Fz=U_Ao=*Q>piNL-dPJCV=i<x`{uMvE*@U4W1Uy8MN0'
     '99V#5x?<&<Fhynwy(8k(bxr<2IGmBFEV?%_9QF}A!DZZ7v6-}il#9aE#`{5Bu~jGhu@hb}pz0Nk1n<v+Ek(7E1#2sp%Jtaafb(VX#T_6rZN!yuV3~pa7S$e1{RUk29YHS81x+8}IBVEsj|Fq-m|%${nv&3XQcbvl;&jfrKZ&5m%sZd%eR|{5'
     'txs1zeZu2g9q+p!nZ#M)IuA(xwYks?T$rVtMpq6TwDA-~S}A8p$2fs{3EgYYqmvW*A;i+f#RZ4!;q7(r0d$&*6(3^_&d?}Sb2!vRjh2Wh+ssyj+Tw5kb7v6Lk{qz#7N~M}>g^Gm;V_elM8Tx4JB87AgK!8J2;5+k(?|v5ok7f|)Ou!30aNB;'
     '9%I&~0i{Nt2ASFLX*Q&PbSX4=ca6hW&23FJyn1lRx-f;G%#p!7OQv<s`SP`--UI+6&aOfzu5Nzv28fnHb&_NDaE3z;`W)eYN#?MQ2*;Sk4>9-Tf{2Q}qeb70lWRk1INNCqZ8+uFu_rBsAq(Ae(YG7J&YH<ibS#yP7Hjp)Ob1;DohP`wy?@_h'
     '3Sw4%cGKKN!yAnRanWDkKpyyzBe&@+vy)><7e6=72$RJWrR{V`7xxzXBQfU2r3WQ$ohEc#GMbbb>WZtosrZx?Yh_xkHSt8ThDt-r5f6F_+zfRMq@uvN^nn9zD-O?x&LQdWhX=MUNhAw(vYw5~9LWY=W!=zrk|W3+5Qt7N&NncBYHXf9F*<<M'
     '@LSu-_cZ!6YA8K3O3$8A3c=^}?goOfV~4&CB({dIecj^hFrDx)UC;(u-gXZ9;|A&xZM7T54FPUO+gCiz8=(<qZ!NP)wgGV~*6or+oJ^?7cpBL;CO29`n~vW)oPeYrBuo+x%8$BThN0dbtPYdJidPz%9Cmr;Y3acTr9IRKa#6S&6C|u{J>EVu'
     'suZj0oDTPW)8!D`?Adr*g|74Z=YJvIE3aX4r`8)jxy#P7akoj?4Uc`YP8+u{*zHvs^G|%STyt)o&uc7vxct!jxJTH&U`&(so+q0#E;9^3`ZP1mgr_GIQ}HM;Q0&uXK!PFK6f?Rw#vuJN(SQn+$#avz^TQP3W?WyqWxeLPw!SN*JMEgURh*^1'
     '!K#r#gD){2MpBFyN~CquZ>~Yo%t7=r<|>$Ww3>RZj6LostkSjnHi#D{h!;-^s-CIZ=w;#eV)?BLY~cAYpL3WwV*A%!WnRO93g-8b;L~Ymmx7E-YVkP1R*v><-o;UESm&E@q%TYmcR@XPhRp7VhWMFI0-DnMU(8Tx!OXOUJnTZ@>m#0R{pNka'
     '`A?x=1f0v;TR`REp`QEA_-+Vt>}(kAdd1u7o!&L((j%Xaf?vyQx8-;T?Xu0f8hS!BNvuQ>zkoy$d+kIKx6CMV45{;bqF7~>YZ|H7`Y+MLRpI')),
    'backend/app/parity/test_emc_parity.py': ('3a7f370941ad47e8', False,
    ('c-pO7>u%dfvi{Gf=;dG$(!<D-oU1b0g%c}CkoW>ilbwObASkgV5vE8EN!ivh1k6M1Gn`jA|Iee$lbo-ryGhED6KD1Wi6r)=y1Ke9Ullt){B3_(<on|&*_X++$X4Y%O%ALd#5kB-$t2tlvTQ#K@~B+xm$E2*xtRFsxs|P~A29OIfB%8MVsQL+'
     'aPGhNyY24FcBkDj?at`v>9d1Zt{A<0Iyip+wEg^L`_DiAyZ!uC+Y|UaP!BJ9qMS>S$Qv<OjAbsOgd60wOrm7=q!5#IK?@gYB5tB`&b`DXvE>Q024WF}^64_ecYY;Hkxs?Q$M>UO!DNtxVknbB-U??L-ImK-`bBb!J-8s0r_0$~L}ejz8N?!A'
     'CW*{@YO)A}RpIH$U_;(!QNGfx#6uy=5*!x%0C9;tP#k(ZNZicRLV|?}c!*^of*jjSOX9ekM`~ZoQsy2r8PFs#&C`V#%V~<SMlAUfvs)lE0>3v;gBy(daC$s=L)7NrK!8{wlad-Rqr6G;D;h7%v5I1nM_F0yV}pLNj37A(;E_iiEwVH(#XKnH'
     'aWpoMX<>d9^JN*u)zj}W$RAXXt7=>+7uht5rNw&;gHo2!LJHkW&tBCE0pl~2aT%!LSy0mIX7m{zEo*dqCi?u_F~nPotB`&>SuSzheY@U^&wI07*Gh{PbUw<{<iaLF+Ls{HZ2WmRI6pf-egE;Z>MP3Jp~d!vJx>?XcCF1vS~bcY*TT68|C&_T'
     'v4`&tKcD%BXJ<aI;R*Zbt$%hn`anNb=h5Nl&_DWkUbhT?J{z2W`8XUL*>2Cm2{!m@WohR4*Pb{@6X{wIZHvUxilCr*>A<RpPZo#olQ4YWZRN5^<7?@-7@I>!ii_?gM4+UKgKsI}7{O{$O-TQOLY%!5-}>_dl<xPSCkD^j-G``NXN5ilBKqY_'
     '{6(t9>RUKfLtB#5@Rj8f_4A)k{wh`Y1w*yrDv0R&U;a9;4XQ;3bG`MU<pEJ09(^~}Nt#TfSqldZOPQ_wIEClSH)T=zrEgKS-XDJaJoLob;cz$@LeDQQJ#o>#v@9!>Q!$y#$(2)1Jdp%sl2|*0iOMpF;=XP4)3$Bu=)r+q2k{c)U;}}eE|W<a'
     'rO6w(J91?~DaP=zR|PpMbb|)uOP*T!!l1xI60cgI$8^hlr50c#xB_?MG>siv%W*{n_JTML#<AokSI8I?_$SYjw-cF_V!&S!1qpcYCPA|k5PlzEt|zAUUAfAnBi)wo)0TaI-4l0mE&lg^#GM+wR?I1hK~&;Lc#bP>%kn5GovAIv-4p76LQH~j'
     'X6y-x`pFu7<zy}Hi2B+VKf+De&0#eA;*QK%E$3eJUbowq>q~N5v<Sv>2)U}a!iU&`a=?}2v|N39MKG1lH1Wh<fPZ^e`nWd4noB5oBBqIB20cc0de)si&eJPt_Z}7;`89;B0%J(E>|(h<gkItCZoSrg=E04FFpk5$>f4_`ej!h}x0lx1byx*^'
     'Fb{1fZcN0zNtbbm&~%MxT*7CCh~<?AReTn!#W;<zDvXhT5-W2U44U-W+rO799)NE=!BOT27zH<(2OL+I`fj7L>QcYC$7<S{qR^NQ?U+bCyPj%VVHtoob-Q{-2Z;sE^o6GsXI%3PDUlFQKOaGd?`#&1FK^{!Nr&by(vS|v$kdKgX1YU6ECPQT'
     '6vW6&{aD254IaB~l8ubPnOyjbh?eU--)szSc_25Ujj0}V))p;9ob2sw`XT4emSIFZ5j*dRm&fwDcJYt}8K~)|JJZ*N21U?`zKDaxI1EHt^eX(&B8N#oiZTEgD1q3{-nBjsN3MA6pUP9dJm^@n2xzokYBHVmgrgte6N?BR%LFi}Pq7(&VKgZn'
     '3{#$JI#cFNo$#;-zz;2CDKBDc41F_?Ci5CVGDJ+I3=2RIR`{Z33M?>RZ1}3JN4r+z{B-KrgX4GpmktDsvAiW_(RIJR`EtGl9wX0w0|V=`kR71?7oO<AAPzdNcfYOsdb{nQ?e3Ctg|E|_q=B(L1;U@;<kYsuz_n5))+{ZRy3d!;0<}4ZStR8l'
     'eF3YD9^%{dfd9G&4~;oQpa6J>xYOzM9%ZOB4P+}IZhgh4pH|kmcGs4Qmv$rFAyw8%jY(r9B4w&F9NN{!?y<kCctt@B_Ax;?Pr^c_Jk>C*3Y_*JLxQZ30)Rfzawv_^84|*6y&G4xYJu9uQ$aTXH_uMbM}wo*OqP{?xT4?JjN6=>u*_?r1KZkO'
     'EosL-QIATz)#J8IRoB`hf^H3JD1RsnhEXY;KTnr=L9YJzgZK-7HgFE-c70H4MTJkU2VMyvY-Me=G^|Nmawz`Rhdh@o2O{JEU@X#WwghK~DsAbV`?zH&tW(~=QUgJEW5qF!nG=zF#COuBN!!{;c5eq_p2iUkV<ikq)*RXo4gdi*)tPNkP~2CE'
     '=o@W;lz+27VrGn%7Nn*M)KzISR?;GZjEuIZ!&lo<+v!)j;_z^f+aa(m-n)u-;-V@6R516!oSC60jZc>)mW5A=DACX2U<KZwTWS&va#<=QD(gKU6`EYV;WlMr8goao&<F&)$Xr(D)N~k#$!tUpe>QtKcViiBy5`}@FUmDz6i-6;>Az0=;pp@n'
     'NYnIR?wI;zFxs5zxSAyzYa<hk5nva<A-2&n5GYffH2Es0Xha9)>xdc<u2*S!wKH#fN0d@-hOTCDg`AsO3~}r22r8=6=W%IU$ArLtX(_vR-i}=B=q*|6g&mIVOKW)4;xq9Fhv%PvMaujuG8QzR58j=gA5rD${PdVxPEJSu@#)Fv!{=Ysd>Q2N'
     '%Ek^r9>euWsLOwmJ1rdt?Qai{%p@qMMdT?F3I(O|A;}7Zv^^9m@nDyL*5L=Z&P$69L-qSeNni{?UfVZd^%&qcgpsD8xClzns7TXlNFl_9L%%MbcIct1d^l7^>L0jnbFxX!kO4bHoP&N}ome>TAHCJUS%Y6>!!0WMC`4v}v=fefDjoF0u_vlr'
     'G79^(4lEPomGKG&hEz|*a-R&XALxfN?T<MpgzosT-aL;&*(W>!4yVhQJT5WGJ0mqRTXZiJ{41c$yInVFY@w6cI7(#EB0d9hF;yy{V`vu45J*#5SYz^hcWW-eu#OWCN*3c4PN;;`f@NGf0F6!!>fIK@6qjLHl|{K$;&TmeQx&iV&VRhR2rsdv'
     'RxKkAn5?GI*y8)A4hJX0!7ns-9@NT{^-R^Rh4$|A7pl0EQB@}h{qYKtaG)M@c^gJEI#>76h*tYchzzTMI;b+U88Q2I)XHaZI(F<mh~9Qhu7-U%VN>HEuf77cJ9LkMD6E6@j}hGl{xn#B5kyI?jIo>*K2pN|1?Po|Clwf3b|gef{NTuGT?MPr'
     ';9fFY$WYR2=waS(z+25cRFqM9zR9JNE9_%(Q<s9q-P%>HdXh~<6xzNEdrA%sJJ!nbqfke`0}3A4Twj2DaMWOT-Ka9Nqvp=SbT+EZ6q<Aiy9&W30S+TTJ__T_qBt7_4mG`@f^Zm3r-)O@qz+XLHpD;r;yJJ1Se_cYswy4FPJUq{300A&79#5{'
     'T+(E&Fd{}75nf&(XNv%Jsd(CF!hCpIVxHh4Kg8LJO1U5vt{Bs4iz<P*z2<tDnm<Hf?OMYQ;UngsybSV$L~^pSa)uqHsj%?vlX<3~g(@x7l4fi~1*uKR!XCNWKBtg|-;1ayfF;H&b0YTrt(YCmIPjCul=su;qJ(z`=^++EaJp7;$vfq3(!>i@'
     'Mq%|QL6<?fER=NZ<Bvls7q1zin+iv5H<0|WbIF*StHwbT)*dE@?JpOOO|nvnijo7pgOQ0%-?vQamIbbC0vH0$n-2sMeJE*6V_N6SSqn*c0Wa;?$H8O{Z!QST(UDvrt(vj(fF5xdr}a1_Dw#fdZX<qC384Z~HdUgyg{!XI!kkkvYP~}hULD*+'
     'nMNyWT_8Cj*_W&b1-}VO6RP0wkYLO}a;GfyaVt~5nXfz(!Om1&oC6v4ZNB~zS^{r`t@WzGAj8^*eJhJiHsC5;NJ^-0OD{<gYNhP(TtbJy$qx7BZmol4YFynVW96ZAzO6~RB*gcC_B05qWU^P=5vvx_Xd=~zv`~XquElFdMN?hzQ(wG((FQ`L'
     'eQYSF$HYCFg8+c2LiJ;|1d6_Rwvdrhh%ReOA+$oeMgOXdpPlw>y^-qI0OryP;!QvEh*E)eM&DZbE479O13Nt0bFQ#Khg7OV$h+8)HklAI54d<wZxth*6W)+^bK(x)20`g!45{pn*P$Lo8ST{gZ7e5?Q_&V&s(Z*GZb@v1sFkRwgyE`}YAWEc'
     'DL0msky3eBrtMZb!j+GoO!&dkH`5}+1)tw{5;taIU>hqZ0#?&vn67c#yB6M7m=LHM67v^8sa)x7<Fmb9SHVk#j|Z899c=E(tHj_nrLZf(eqnTmE7Cf@V}98nao!8LNb{9RlT-C#U@`}KQ*X9ex8QLF!%`7UOS0p+Y`ng&b>UH<lXk0NDlvl8'
     'kW$9Yw7{n1h+lRRgokfr&RKzP;8)oVZ5LHFUV>P4<xLB;lt^3HyUnW?3YEQRKk8a#qMS)mfemshkF85N%9JR8n3E)-nlzcCLR!cQ`4KCd*Bg2qVt_)jCGR7rus)BbR2K!@#zY?gAupj`u6VlH#K}*xmHoIDWZ~1k6z)zKiT5!QU!E|-`;DoD'
     'c6m{LE23Y7@PO)_NY#(5b=oF)_Haf(rm&q79KCI%1kB=2n6K+>TLGQ1od$FhepN)KJ0{N<gd}Q`dhN)nqbIk>Cle~i*Q454qlCMC4~2;FP)`#Hcmf4d?}3nx2$jCs&;iXUzYdLKEThonmIs}-8;IPYrv~!YbC3_+>yWot2)>9bL<pLl$2&8k'
     'wC%|lIX1<_a}%DHm}x2=U+w@I4^7<y95unbrq|%(TR3sr-a?oLx$HV@t~5kCiMp9f(h{n>6W^>i>X<aVAu%iKDJtvH#zVH_-Us5agwFqqB@{a?fy#5P1?b}|%tQOXr59>)Mo<`8LWSm;2-xZV$L#3kzQWL!WmXtvnUM#Ad>7K#3E~XdiPwlB'
     ';OR+GyJD)lYX96bzFQ-94P&(9tV+QgqAK&%=~~s>K-Udw2FwTMo&vt$LUd`lDj#o~XJ<#kJnd{{%rx#RDKnpsTU(kAg(e<X%x_s;=bqIyOr^5DM-%Jr%=tEU)^({MTA?Rw)vM;oJWq3*Ajc<C`vgwN3AYL-rl?v~L5V&;&_^puLU~ICmmdZC'
     '*pxtz^!EOkPaQSLib<)yX^)?f4)iE~Qw^4e>NYf~IrXy+ggVS^#MDn+TGV+h_QZ=eE&swbKM&lB^jEm(l2<tRx*2}ze$xzNzC!mM;gLaKkQgwh-Wrzta)b)HNi>^Nw44OXLe^I<p!kzGrK$(N^l7A@$^>=(sje{ebk32KDnYF><c-`IgklM('
     'fX;1eI@o1R2Th&Rc`wv@66ASAoF!X|e9*88wkgVSi4IHz0Rq47<3#h?UFG%<T;8-zc~N@|N8OboMCysKzQr<{SEw4kB&g;q>IuEerA&-vgQM@ENkMypD29^+yV=I$jVmu@TD@B#KDbTY&qTz_R%I?FU^FGiKqWJflYQN-o=B^}R8lxioV{mm'
     'A5BO{)df$wiIzwl1(w|B?W!RJLhW(sPdW>}*)(aXTON`C#^=Gi5l{fVhtYKWMNp6w{`FySK46~vPt@!ufc8^~<Ap>VeZ9*zaLd;c@v(~HtXgJjA7P!*K&^6Dt~Kql_(%Vr;_&1Mzkd2B`Kb*f4qZ>&Yk=jxdhx8?Hk-$m7mKKLsz<T{{bWks'
     '08T8Bic`)}pdu%yKD}5nS^{14Ren!4I7#ztS?ntWMl&evx>nY16c)m9pJ?pJ-CouxcOx&ag4q4r1A=k}GP>Vvjcdk@;JA|IZ=hH~TyqzRjb;uM_)t+<8*FCKDHh-?o@Y`ky<0*2R$Zffsd_4au9-`xY`Zi;MGs~A3V@ng5JaP2gp!8(Fmne;'
     'Cu^@8cNc^c!~MD9&p-an)0#WP1~cHclWzs3pQ>9d&ph$U6VIUxSw|nsi8_|;Gxd`PPW7a-EBSs!qpQkER2oR5GDQPLX$v<&q{>G3j}#Ot`R{@s*#`W;=Am9E6hZ4G)|#iW+!0exx|BtBpI=&8*KE9NY7$!lNRaZ;`~M9C@aWco+_m-By5w31'
     'kxCAHeO}Nz+(=z;Dbz(jBE>~`5{N3qD_7am#X|z=umb>omDJ6sMxiqPgSM$CMB9-j)0oAmsk^DB_3eQBn%Y%amr`v;cJ>`{+53Aa{yttmFv$KsZnucw5WD1ACUH;{;)9ICjbKCmo<og}$BqAOP>5;3cctrl*)44xXr(K<bwnX_fp~$y!MCn7'
     '9_fj#_j5YES$h<JES}5PP|YR4LdH{X$7MNp>tZP@tiDZiaaog^f{x5pj8@e4g6-Mh+p>@nDoymYxawCP`lf4-Pu9Aw$`Y8OW#F+ext{dREXcKJY^%yls%0M9uDKhi?orSisq4;v%EA_~Yn$xq%h?b<g1t(kdchZFs(M|c*0=3vYNgL5{8`A*'
     '0}5A)Y#GOI>SFIkcEp6X3%~6hj_JC+l^0!ic7%#Xag(NiwQHcZ>rQ>~WNQDG+*KE|*CGq35aOx#s(eY>UGu$jBw182W7v}~7!yHd4IuJ4=oEcgRQ)Fl0{u>h;sH}pPz1r_{{ZI=nB)')),
    'backend/app/trust/test_emc_trust.py': ('95ad75ac3fca6bf6', False,
    ('c-pmF-Eta9mcHjHa;sxPRceI!5w=AyF(FI1tsYrc0Cx8VL(~+INYy|UU0GP72_ic787B5}FXt6D_I4k|PqN=RnORjJ<nD-_?Uo@cEA!;Z^M6hz-~7vql}cWW!svyJK8xi#y^o_t=^HT$#xogBUIfeKi!@oO^hGLF>dVF0=f}!&Ex!Erck$)#'
     'zu`}G-oNQ|{kML-T7OloRcp52?O&dpHeP$8e{s@z|MsNXeEq5{@cEiP&#GU3`v<<xO5b3~{=F2Dd=Q<*NG3;0Twi_ah&Y+ZM2RpGDPF62xLgKzQY3O2CuvKBsS-*2zyn5cdN0yoG?%K(qZeVcN+maGJG23jCc#9~a5E%GW-=AaBpjnRo)SQy'
     'a&z^z|8F9QCZ<dDWTfPyh?i*?M*#nDACB*Z3b2+45-G;<Vu|lbS;UbP^Ejo6GQgNHn#f0*5TpR8_k(5En4(gR!~;6jcf1@u%Fi+iqdTDSb36ha<^k|lsa%#B6^(<K1ZyRxal%uubA~#;4<o56ASH-$5<Fm;cOTw&$|8zE+7t`TxShygF2+Eq'
     '!ju=5@j{K0aG9zX$tv>IDg?=h(SJY~O5uVyB7RnJWZSW_Ep@+2!+G}f%N&p!+2cAJm&(O*8qQ^Dn#2oiF_me!kixvR&!8GUCvu(!y7?=JuBR-6^nM<W?2KDHmP*|ZANr!r53XIIvY1V%?Jg5J4IkT1wi%!I=6GHyRuw2kn8eY*Au>8cKq+>9'
     '>~*@g-4AcCuJt>WCN3}bLOA#FLONb)@0pej6W1#d=lstkwyx8=IKRI2&u?#iUZpIY%Qyb*dH)?X^~=li{<(j7)y;c)A8$L|PglLprQ@|qU||8X$}(QM{^zo|0b#rn2wWk;R6+=GlDgG0W6JdKeWHf%dzD10c>Y<sUWFt%O4Xn~1Q9e{!TE~S'
     'p$bT42`ouheMn0L`3scje!LOl8;IC1K}&Q_tMz<36W7kulpe=W9n9)qluZvLo;!Z99rN(B9&&AajIL7Ot?gqC;;tX}mM>lPi1$`X+)Q%Z`*@Y8cC&2Egladc*zVi&tLq*JhdF~`Sq!SfQmHhNQ)r7E&)jqj{Rv0}$8iL0pU5-_=WWOG;06=K'
     'w{215r!-mXZf4I6Fh_AbcWJ8Yi4Z`8`J4<EcX>k2m1Mvk&ytU0xlBcezewk?L0JT7*9YLY0p^y))Y+u#rF5lN@qI$n_qQ#vkz4UU|0Onh^wwbzpktJ}Q%8u+(d~J!cSHyQNk-y`=y0^fyL7x28-lcT#J3Pur#Ose4>lxB8nicPomH#D?U2-m'
     '7QxtvjNvRtn<-p@M8Kkeo}Qs^s$7_~vbbL;L(4>_t0WSHrPcfjNmHm|XwM=b<TscD{4i<jkO(j5!5B>bHH@Zl8?5&#G)<)eG@XRGbXgXcb<oQpPjynQ!6T7QWlygh@$7%!h`@LT#?;ztJQ)7~V;w(4;z7#UoD6&fZ!?CHL=#oIfsEfkV0-xP'
     '-4X^2s{X20ZPs7btJMqE{9<RVTD|4YUgxIQ`H6a8y>3?R&|>fDYaUy=_;B3=Y}Z)^ODHCLJ3pMzaBvA!yj!zaP=|iGh$sA{){9X*=l&SRp1VT*3dSH=`$Wk6iM5a(#~=d?NUG@JmvqfT9>dg(&)BXzvuXSUHw1T~kppfyQm~P7Od?NRcS*cj'
     'noa1}W4J^G<J#|bI@ql>v1uZuQ*yZ%j}V$5v$)2lwfo5m7O{K&Bj(wGHmY#wAqgHFdVg@97FGCGH-rscFUn#r@6ZbI0qv7Zc=}(;0-ujdcKQ$#B5>QGU<Mmt+O}UA2`9;Ei%ZfH0IPrqNva+~m}M;ojxh<B^`b)1+D_;Fh5xDMXz&IX2F~rl'
     'NxcQ@Wpzq=1~=OQggwU8c077Tl%0#~59C<Ty8dwUy`$H2c(+7^%%)E=PfK>%=SU1j>bkpchR5U`wcD>iFCuVvmrvBt5W&}RMLx<gj50L*qT4y|cSQgE&2>i<q*@7gb5s^bm7n7<awp+9W#cfDYvsDfqz7ej3`8nEwLQ<<dVs70CD`^E$4)bH'
     'z}X<;!;I~f?S0$*@ZRrt&o4VYR`=|!n<>YR{3i*0BK%Y4+gIVQaQnmOw`4bCRh50SR#bWzt=2xrjQqq}lRqk~K+Gfw$nYqOBq>t}s`!&JD2oEEm<HaK7Q#A2mE|f0P3FO3Gzmn~5=CUMU}U;|adp%G@I3jM#9L2%I=}u1Qqe2(=IGBy;uvyc'
     '#t;{Ppl1!L5s_Don$aziBNFgqgm%ZrGovVu<DBcDl^2JU%0vhDkQwoiP@sz7xW!$Z0*Jq9H2+q?T&+FWB8iFnYq)f^d>BQxYZ;%FR8~uJI2lXY2?tdBHr3l<l^wKeW<AY`cFlt3F$K%3`=2BD0a7QwN9V*4IbAIgSR|Ft!F(l^>#_S|@;U)t'
     'lRqMh8L?fhRa;g1v+a7TL2YDm6-0|Ko77$7A*a+`<8J4t51%?+Cu8O)UftcNut>}sBs+mk!R8=|S$pJYKj@GxGs`v4?9zG-a>=i&`O3{!wb824h%@eWIv+0WvSw}04v~%tq**k+28CGcEIf9!^937MN}81$g-tiGcmwT5l^3Zub@ypgZ@N*_'
     'YeRW2uV55C1DEL6qYYu-l(!MI>RGF1_k?!c(5+s8jP6sjc<od}?p<qLbV)89X_=JcTQ4vPZG-PwGpAI&McixTl)AdP?EK^tWRK}Y>8VP=AsxHK^NB!~Xtr`^m*f>1h1D7dS8MFAwj&Tl_RzA(h;3@0tSE6F$*C3<sU)lJTHFN)_mQAd<{Cyh'
     'F_!;aVpy+ydwxs!lE*;?zX(&8oAX#94=R;(i0n|-&BX|<j$jgUwL<)`@4!lMlZx_evPu|sjleXR_|)rSCZcwqTvhwhD+OeDH;)4cFOfoiE6_BN*l^IQnI01-4O`-o-PR+yAOg27-7j*>4fj36kil$-P$HR90OmS>de{2Xdxx`)$I6{d-I)n0'
     'C^tM{hIO9fWc8Xerf|l%%m(Ya2W?DnIIvTF0SDPw8gm^i;^>YTywFi|2p_6w&>a03MW%8>fkTj4R5BoDRGL*+vT%~@9PQr|?Y3w#Od_J43`*{jiH2=#%(Uh4;L0i*$DiRyCd3s6wbAcr%^+Gsw_|BBz(9xKMGQLPCNUTm-YxK(WND9ruU`=b'
     'gQEW`r~)()6wnG`wz~kkSEQk%H7hCPaXh0rsi}~GbE;*iIG0o8SF4l}AIGaG#l(<oFX59>%x;OOl#D4-ql!ga6rGxC-8q6bhq0MR?hw-BRn%(XIt9E9UFell6NjlpYt<}`o(frwgZr#zr|fQR%|Uy1lGtFHN?r6q5E}(^Em7L!+j5w$n2|Ry'
     'V06$MYoQuRSZVeQnqDdwE7qeHa!@x&2iiN{Xqz_7G9TKqKS>?l5<AP9!#LPk@M|~ZpoUqRvpb{tWXAqFyOY3V($%u&Knbi`lF`Vey;VpDm}@Ogl$IQkYSV$9{*|sR>0JPFD=VnEl>U~9KTUG(_~%(PzA~;3pV;)aC1{e5yc<FNghHle`FXf7'
     '!d34%_J8^9A2y{XFwl*&s+EUwCfb40MPF7J?qtK_Q02fZe~{{kXzCOdVFWDuj0!9NpF{+4>c2<CmvBsIyxgN9;Z}YgZ0#@&U%zH66WRJOi~0ko#akuw6@?U?u>zCZ$7>2xUXpxS11l)`)KfL#Sz~Rl+}A1N!882<2Q>1BRRvzUt_6RWLpG_>'
     'bLlhpy;vzscFXkezoQ^gx!+^$K0aPPw!~myGuo-MnGI^K#&Fw0qtU`Qf(5YTGydRKoAh;}zrGa>ZRlq71WcBX6{HjkM9sqkF4Cp)!3(UQ@j2OC*0&WZd^=u+a}ht4kEu&NmC0(cRPM&H#UKSq*z_)1g0|pZf}d%v+NibbXJ-_m;Ni5{Zcu#f'
     'ZMR@^pk`nT6(dc8q|(*M=R()o4IerC<8uL|?m?8Ae2Hh-8e2Y$M|j0r!lri%d@k$wNHsb(UIndM!mVkvOyF8OGha<cZwr)ckOTZoVHN?;ZRIYYB$EiG&6ctJWuY-|7k0s+360TV$!7c1Jk+%V-8qDTdEf;}cCjkQAS9L?sF{-xQ;(wxci9vy'
     '^)Msy5O5vT5FR}2J2o!5$Y&0F_Tn5`BavfH!f98dc(NuH(u^`5XpyOeLd2yBqXP_G{?lQG;Vp>gnqr<)tn3V2N-Hkw-Vjn~!V;pdu1vf0P-URY8de^IJT2OrP41LybQc$Fo~znFGhaVt1^n*C-h56m3Z*%I<`_8xNP)7;{pP@d-U8rqrJkwU'
     'JvW+~ntoh9s-*F1e2@6Odr?VNk@6=apN>B=gVEyS4+iFyl#~&9f^F%#TY-Qf@bYynrC?z|T__pUXc2@_TYKZ<V+7kY+m;K$$96V^KERDO1*(_~jsQBMt{kKuK@%XNyMRd8+V0K(WN(nH{R*1XT1aG_>y|@dfjMh{_HlY)jl@CG+RGz2JIFH+'
     'lCj<`9e)hH(pOF)2<d?{O5&O1^DnHJxYBz@f#Ki3qIsl4?0Dc_w4#^cUZ}REy$y&kkAq46x}ahp9c4BSk&IS?3{cHoS5mc*yeJ5W_JP?fA~$Baob~GI-k?4#fY4|@0bzD--4{VD^Jnh9^f|FP#4a8bgJa#!ML|PgQ&=SqRZ20kSQOnYAX<g8'
     'QtQ_ix|)b6S2I-fJ3sZQ)=Nbth!ebm0EBCVOb7`~a~?mK7N@_aEgzR*vSt8OC?uhQ5w~vAbvY;3F)&q&;2tO+%6jYE+bs6hOwFTKH@&xo-dAUpX5QJ<V9$0&HuH==2U<5Ho4cL1WYqMGUo6nDSY|s!LR(_{bGh(8)zw_ZW%Emr0fB?_)u^Jp'
     'bI$Z!ogwD(YyYBRG{fYRWaT&8{F_ggAqo0PTmH6j0HrC}F!%XFLYX>P8l9oHQ%At+0|y#7SI+Q&?`_zyk}odMr3IxGGMrA4J4f)qX{@s|lB>PE4LYs^$rch)PPs-aIy%$sEKe)v(dEOvjEs|I5hlBE#|AexS3LMeg?yT|4W@(HaNvwh(mK-;'
     'YO<>=XeVa5I!UwVP`ZmNOTE2uh0bhX0U-BzY%d2~60LK5RQv$tixdX8Bbj@Fhx>JlIZr2A;dJdjmysA=wsaLNOGxx_jXqj?#Ivr;{(;P`N(TUD19WEnG|E*$NP*|(p+$MO``|HEAN1*mErMn>zuoGZY4>lbZF45diFK8eI{DRKuCDp%{rSzu'
     'b8hwe=hr;?P4~lJ=t|M`dEfC4$mJ<hg)iW+v~WH+kz;ZgL8>p(==(ca6}o7DzvEg{yd<|8h%`vx3QYZlqA2QQaU8A1eGpA_AF<9ve6xtox{REH7g#8FNK849?)aFf=X5_}OaBb&G0!lB64CC}_uuQ87`NNOR7KajkDzOTym?n?uRv?ajsYKU'
     'Zo5|(`s}aBg5oO^z0T)kZ<2T}O)2U9`PGec*s#!938<1gMsrO{S8onqj-m>CTsW9gtSNM)6-I8Z8tTwtQmTWx<6|<V15(0VgZL1DPO4j?-mK=?zAi0qe?J}J8w2*97i8vTQ>-Gsnl;s_!*_X<g49XxvEIz{hwNqmhP@I$1koyhlO+{}h?VXA'
     '0h+bI$on~2%<K-FHLXwWAJB1?R#P6$evo%-t_r-oY}B4!Ab5G%x!~U2%LYH3-`HMb;i#%kXBYLV`PUp86s$aSKi)8d;wd*55^Cj-r*|-GauV`^J_!BR*^<ri5Slu4I8DHdxT8<oZpOWEHG|FX;k{tg%adCDq)~J1Ii4_aUg~PGQT}M{PY@Av'
     '9W6f>V^ytbq2{D&Z}<ShG~63Ms8w}NR*=Zv%}-h)dlx*$ykgPF-eL=fut7L5y`yOGcd7PN9AEBuXsbP1sdnx@0uMQde-36`V4b#%*IjUho+_b6%t)3&x0E8tCt^nAp;FbZ7T#RwojrX6YA`um>}ZhPweTY<b?$bNov=jB;C$-zvlR?g-<;oE'
     '_68Kw{4tnbiSER(IZ~^|0=kBn2(pI{gC$z$u$j777c#i$@=Tay(xoxC$?|CnPpCiY0K`=CDN`JlSOWAxFa`Ik1=&q9K!xhMUXzZCkujQw64h(CEVw`I_%NvpF`xGYG?EN$rGUKIAzQfWQ;FgOi(;(B1R#SKMu_B+)l$;=k2c_Z%T>!B*9qAW'
     'K16IB^<j^GhJA>!p|N}-QNc*Ly@5mf!QM_pwrx-RtEkD7hPE$y6u|Nzy_XkERXeVr_EYD}zyJ3}6YXexL?lB4)H@m;q6|T4l`GZhw!-(2Go8^V1cHF&+&JD@UC-lVkN%Gpb9>j_6*uU{4;6nLPb8gnksa%mML{mgg-s)ur*t3(1vj=2&3OQ4'
     ';s+`wI^<T+xa6x_)TmRKz!jc|hvZ^T_f?45T!q|j_pq|Q`LB_qFBO=(aCGsnpb2S3Es>w{IPXw3|Fu2L(YLhucu(mAFA4+JCei1@Ef)dQYX0P`&)%;K*lraraI^KI%LQz*$c{m@C|Ou%f(6WYH6X|c>ukNN*Wri|E4Ox*6Kk1LiZRzmZo0G>'
     's^a{jT(GZy1JNgc-CN#=(IXGyWi398t41(Gm#7$~6%7|@k5{@6=A67)CJ{?7t~&_RsMX_7_C07-D`y}rxr0**T$Du85J$vKis_*nJO+Wjb02axP}9l6gdE5tv4xe)<_V-r0M*=5EjN-uvL|;%DJzH;;Y3(Jk)OkoV9s@ZUQO=!mX1Bv%nX7}'
     '8tq;G6woKxsq<f>FaP-;u%zJCoKOU#^bsRHFk_&cr`2cm_O!`Ie`qzu2u_Vp55W*~+>*g6^XJaVgT0DR7xA4!QB_8FFoaL<L96>f*F!tK=jy3us)`={&ow(+u>j@Md(TdXtcGb;h5fu#zUjfNPq)v_qRaQnPSR&7K3{*PY46|dO*7+YBEruw'
     'jgyKRCsIb(Ar*{xR&RgSgmZM0H1gHyVF}U^M?SD*K?#)~OcqqsB&o6Sg?_RXb-KH1-2z`}=HqqK!BybG^JZIo;vyNr3RVc37;Lh_V(;J4%BCRZ>noRpra2zTAn1bb##}{(zQi-9uz;9w-Pd4I`gCj61p5EZwsZ6~G$M*UhH*5fU@~)<u+Mvg'
     'n7~vi>h<ykI=ur6Je{k>=<5r(4vVTo3GD+}Z+y}HcrIu;wO4#)rb@ydCW`&g4|Z+3obS@CQcz}?gBBHiIb^0subiJ!ab+~((dMda5mEit+<i-ekjjlv*Ki>_NfIZn6UESM^#DBS(ps;$eLc5y2(8gq(E7iT(=5vMs>39CV*1X=fSHudu9n^T'
     'DEx$nRGumfa6x>FgReJek8(sm3KG+Ry<=prZY|*_Wytqf^Pm1i=H^2}w$GST;AXDdD83>|IWd*d2^RlgBJ-C4r!-bT$+76IQ@T|Y7xpV8pE~y$?N2j&{hetOu7EwWU=G91DF$^~CfmAj*lzD@tBw<+wX1gSQd_b!y&vf2D0%*z=uRPL<|+j?'
     '01-FhWGWY#W0)ek*zoT>PB>WS-!phyu?&==uw_&1oCe{Xi~af+P?cmsm(=-3L1hu%fo;;4B=h!+i+-y^RXMjtaXN!BVY*lPU&lP{0{')),
    'backend/app/utils/test_emc_places.py': ('0a76a53d2131357d', False,
    ('c-o~~{c_tllK<aNf#uXz$V8!KJ5FY_tGkkII`Kx9yrS|kqo`Pv1X)~Dq=uyYu|8MrL)<gmgYA>tuNweK$#y1JH#JE_5NI?S{oT!<{<OQ!v)xIQ?8@X?tnP|MnjGx>BqrhXN+z@2aJAZ97g3z=7BVjaxts>8IGoDdUES^cgo*$D?|<Qc;hi6O'
     'gWxpSZ|=Wq?lt$!xIH|1{pR3jM+}c&d*`RGn{W4j7XSX&|A^+>gI`?XEhjQ-2yYe@QJRR;hM27Ha?v|G9sVlP6%FPM5hgR?%Osb#W=vpmv5;aG-sv|lFm{swp&Kc$;yW=-lOhYJg}^ED7Ehi>Szd@7!-c%O6X_hIQ7&*q{0Iwy7c<GACuy+|'
     '@^-oilS>>`oE5pq(i@<%3Rf~?gfbb%4RM)bZI-St7rcd{4X{YpMIOzhhziC_%+q*=g*OoZr-`i40~RuzE?i+Vf%D|HBCrVatDNEH;nDyX;RL`Lh^9#iYjVf?C7A3wKw=2YZeE8sAkv5axz`X$DiT@Tq}dh!o@D8j%v`=lVJ=_f(=1vQ`EIsO'
     'f_xnn3Y8yXh-kS=vqGqU;%H(9{*kAN`JLwGS0>G`d_f?~r{81jdQd*zl`9IlT+O4nTvtR(xiinwB^aTQ^rZLZ=SDfI=B&bE0i?{73p}b9#oY>Y)x$pijb#rs%vU%U?m+bXot@$Ng=q5{+hE}?uV(byUS)C~-L|cY7=h(DJ8AAhsG=-QMi$ZE'
     '8UsRo@RRQiE(ZP6v#xpv*0ixteWjbrVkYO|IxcL>Kkjrdf}!URgY*80XElViXE{6bG!wzKh!SC@bS^Fe-VrlSj)IHM@B{r+FHbtdPH=KIu$<NouDynlyGmDfaNQ6+aF??KDCWpPKnD&2$IWD(#@Etz+*O##q{v5m<DG$b(Z^IQsE^{}T%x%f'
     'flaf*ZZ`OY)hy6x=d^Ry^&8@(-}3-rG;WAdbG);&gF}nyLQb#jV%lJqZV;o-aH+BgqquDu{AnrHh*xc~#{;V@N(y^!33318qT~B7L^S8MLdLliFKEjb4|rQlAH+R@ez3$V5YO72NDyBChqx!C)uzs<^-HrkexTc>oiIH~3tpmdq5t?qF60E_'
     '0^}Wim?Deh%$_F=@iN4pmsc8n%d&=$@G!}5NEPBPN#JFc;TL$XkhevPrJbcUQCdJO*HC4&_ky$xt$@msS?&THgDtYV3Z+aI>kLXLvCZE63K~wX3gPiTq<^uWe7wrKCjqgg;|2jyD+nH1;vPi9$$VUz<((e~pZBaC|0`JMltz57=X+oG-|aQu'
     '{d~CBY+f)cvRbFX!~M6-X7kvy)J8v5I-ImO>BQk;o#mw6--*A4i6FBg?EOQrPDsOrBF52`>@Gl)G;tcrXpkAe>b2y>hqQR-=+mza;d|X~Lv;H?!uU<I>4F>I9P&SV%^m;jH)6kg|7%O^AJQpW;_czX&Q3{2#Z;CyYkS&sk<iI&ncayv%2}Cf'
     '^AgG2QbcAf!42Su$mp1PEM*ZCDR2y6JPOk4xi}p{KtS_VZOk7uN{ba-M|m`fpd9O~{Lc+ANh~k3a2e1Z7#qId+?td(scT3t*yqlm5l7cD&_h_&#a=fdEOBy4k6(t*1F5vUP)~tOE~A9C<-prq2kDqcmu7l6ou=!g2;g$eun`}jbJU;<&4Zf-'
     '6hBjv(D_n3`Yg%~n*K>`JWfNht2Er*+;&zfdbZgCTlXOUeGS!<&gZ=3@0&~Ht(>k|5cEnlkY>Rg<~7ZDdk;>^RTReoYbP4{c&tZqnD^;|hkP=yff8yqAsrHJpc+7E)y4IDo4d!+l%$}#9DWS)0w-m9_?z>WDP#dk!q~!a#aG|C*qjDc3x=s^'
     'K~KRn%^2pz@#f@APOH=BMY;;YHGDHBR%df6RQh!^t?XuA5DCb)(EQ_n*;=6Qto#AiyTn~*C3607&>4E~&%CXZ78z+fb542)h;{k6>eg?d`y>glWnfw@;gfV$FqIowK92nH$dXAoiRH|K*|A8q<+SX?)w6zune;EZonPHcS=hcK+HF_~XgdLI'
     'hZU>>ET|p}VoPF^m%Db|6YsS1sXGixSjYX|>Dha~QR-Lz&mzXhvhEj`loQ)(zqa2<O&|nM!hA7F!)(SUIVBxp_B$QAr(Mq*24^SWJPSr)2DNxYy0L$HT4MFtRquV$GUe#N?GH}8!8T$;tyF|!Ygry{_}&dV-EMU<1@z-tw`-<+^j&%kwyCe*'
     '1)sga+3A@#FzcYUbIF!BPSdLr%CQUE9(29;+qf~a3C(QfLB6<yPhF2-LdX`xh6@>kTJu6Gt2&L-T+;L}Zjdk1bvz3uGML99Qya0sFk8dVuxK7F|3^AevyZ!d|E%{u_*?%-T@L$t*L#6X0RoDVWW`bp;y0XabYUVAf;UZ<B!KXS0ruk9^*>!)'
     '^an%lq;}z&tAGVut~e*B9<~Q2KTYD2tA}0pVsLis1^r$Z#?2!CAk{Wp#W7}Pcfd64UkuOsJ<LSd0=+Bq@;1K=UGFQH{H#aUv4yx&?zkOt|JVz|GLis`mXcfV&eqFSZr@+E#I+z#6rlzCqSs-T+XK&Wq0*PR?U1ts`;|bSB~xj`%bZ2i!m0S;'
     '`hk2qc6Hm3VCR8xQ9htm3m;3#qYK-#zu`u7N1g)sV<r~lM<LvSZcVT{jANS>hI<{x@DywZB0Rd<z+Sztp-#Tm^;ns7j>bsYnCLE9Gd=`>he*+bQ2m~J+V6JzUx+2)#e}gWMHwQ(#WWeuu}uVnF#*qGgwDgk9hO3kyME_aKRAO<AZH&C2sH7T'
     'AQH|nw-CR{ES)Vvy33Ax)c^GU!!YO!gQG$J<F-Is9c6jNp5dg<k^7rB=%0M(FdNl`mC((v<cye)#1quLLb$ntOx<E3NwDAh8g$P-8oVev7O<=);3bUy?)D+)y)#0}`|6!v3~O6FbGyG-3=rCYPRNiEXDf>4DtuOGfG4Nv48oeHL^@59iR7qT'
     'O<~qLLUc_gP2~%SOL7(MBXVbOQK1qHbipBP>Lp%7OPG|v9WfOyj){i9rqZg@m3Zl%RVwJAtisVz@cF=c5PxlxH)mfv%oog6#5fhxY1XHW@vhflLG?fMhmW|C*KIN5AMHA(P@)DDamZsocHd<h>&%BH5>vb&!<aXoOjeYsk?nlQcU)dpy)&46'
     'cr``MeLWu3+}C`)T!tCEy|4(`y8A!i)8*vCrtHlOx2L<y2!J_d<Ywz6k)^vt*^TPubK9s?1i?Nz+VT~z=^T@F?y`pjNA&Wtg09AvIOJ?|87xZaF_G=a!?`S!U%Bnxh1nHie^A1Wixu2Ja@q9C?(o8==kGXg{80LNgRhULl1SBN2dgzqD$Tvv'
     '_P)qsln(qqmCAwp8)lav{xpoIwCuMnSCW%NWx$gLhG#g^QRuMVYYR%P><WvXKzbFv(n;DT6GS0IBBzB-QyNf{Y0TFa#JGjHP1%ZuQY8UNN>D7w%C%2JMDdOR=R!r5etZRbklrW{l5|1s+H9v52ygI;4PXlDm6WT1a05L1Vn{}u9~-3ms)v)K'
     '+QZN<9~6+<I)JGy#8Yi0(aEnr#o=-?3tMzFhI2e{gV`jYgbUunA*?-_xs=Hu8kRf53kqlH4W<wgc{JfiQWBIobLlVJ(aMAJ7?bs#9YO8hEgNE~G;lO)Lm5Ga+g6c5aa%RoVH1`932Gv1*F!R_j%pDdIT>w$Y$&Z1&>n5Q(cN;A#%<oZpkzq<'
     '-Me?Zzofy@>-`q|WXL5{2>VQJ4*jQ4PcgV6Z`0Xci?@`BiuH{BpD72h>GnMO5AvsGV`Y}n-{h3H$zkW8K_2~6wke4)0v^EO_u`J<ikG4`stz=ZAZ^4+ZL8bwy@&F?ggRUi9oVxn^QLi_=WS56MttzF9o0D#S4F(70##{SzSs4Rhk}Dfkm45X'
     '%$V!nkPG;1jZ%RdDJFUrVO%{XV6;^di_<~>T;s#i`sIT+@Wkfz0f+wt*5C@qaiPwp3-FTdZ0C^>a>UZk*nnj!!^TXf1r+WZT&lbUMdFf9SwqHUpqyHRm;LB&s}r_WhUXFG$CU6o{pu<Z!PSkOJIW-p!LwD;N_(3)w#EWilFV$IfP!VPmjj5K'
     'fH6*J<CnWdz5Qo5ASTy4n6=w?0bOX@*igLUq}Ahnp9RkTCoZCtO^5wsc&C!~wQZhmU34zI0fnu0?{wpl-*(SFd(}(z<kVP><bQ5u_tAs3p#@m{muW_U4kuFaj^Y{rtGa88m_R!S>|uZk*{C@NsYiQb#+}n?PqDM%G@}A)Y?)in1PTXDONBeJ'
     'ac|g1G)@ltH{{UNW*Bz{Tv<9pYJ_J4o<f}S4EyBb62Y<q{OX-P)V)INGor(N|5#gM#D}UoHiF}FarEofObgB(rv@^0#yv_85NcXeu;vgSVc)82Bki$5RI5xF1s}CL<ubs$G!z2dd2eaEuPBZqf;`sm>o6&zf})3QA+uKS3)WK#Uaa2Wyi1rF'
     ')~2ze)4pPh4W{T}^np{rN%}i1l=tpnZv!o@JnpT8vmK*!4mJgQ;$QGR?K=wzozeI~9Ucmxfw(Gdh;>4408XV+?}M+Dln;~-G4gdRSLn=9IY$-6^faQOt&{za7>xaHPAjNP;AKeBt%=D5M_cf56GY}Rsqxt(H@Yl2k|oP2&)w9CZp>7v@rHPd'
     'K|FGn+tCq=;Z6?t>qZPjU^Z3x?50U*Hy?OZ)k6{AQr01VN}Vu#5U~Vu?=zqW1&N*r+Cv#RDOy8oY?HsCw$e1@lsBkNg*lg8MRG47m&=t6+pOkXrlf;M`a&-F(o6)xh6*5HpcLAPE_-pkp{y}*K-B4dR1ePh>HFI^_ove{FLF`(#pK$l(yQ_w'
     '_$qEFBvh#fN-U|W@<w4=N2t1*!DlzcY{XIgQkN;n?9)MUQV<w)y@v|n{J%|HjdxE5YzMBwBFa_5Rq+;?N~5rtI-rbl#G(GfERKM2F7q51Y7P8TS((;}duRl5*9&3q9k!Z#4J8nYsd1IqOJ^u9sW#Xsmm{FzoE@hluypU83a1H`MBZ{_&e`cJ'
     '$>7(k79wgD)GLw|_48=tIB!?hxF#T778M0mdQ|2f5dbGAxHf*ncQx0Qv#J22ATMaD$p=!ZZpT<LD<ui8*+AvWTK&Nh1=UVzQ#WLz(wZg;bJr{4XFFF_Cd29Rj0>9l<oPZo{-gO_FvUqCI5-^oRVsI>H-{>trKWzkbiNZ+sSq((r0a}h>GKaN'
     'lnL{Ix#0YR8|8u4<AIXAM`Ms#jlxUlUrK;Fe;5!UN>PQB0QV6P3)a2+yypAia#k$P<hg3M!7+w0BD!Xz0qr+1X|L2Qx)z!;E`fl06f5&S6vf?y@G)oUWdP=@?M3HKqRU0mV0uS6Fpp+D63A6LT?9t`eD8Hhj~0hQuf)OIX44U-QfZfrt$m%A'
     'Fi=EHOjl)_sg=d49|AT7;Tt7FsH%gIL=la0XZjdV+|C~yrM&F&^b9DL^B*Mp)4K7%=thY2{-KgFrOq&LaL6KG%DED8-I7zM4bTX$rBazxnI&DNU7IlGsGSu7!BLjXE(KbvH>MUGp*7UejDR>Bc22Vw`9l2*uV;<nk-Q;BvM6KkonU}~D{5@b'
     'GNy~fjhtoz)!?ZO9&?^lz;9euK1%l+kDXhIq{x^HN~fn%AR83lh>aCDd?z$6UF}DaPA#BoTLZ6ia)w}X!-Uo^|GAsLfkQ`gZ9_3rDlb7cbS(5-yh7nl<GDx(UfYuqOG9XN`V9ZQA^r=EaaC>;Yy^2_uu80(j(iV1h3NeN4Ekqt2dhjjqcyZ?'
     '_{i{<^A8UX#Gkiwm*B|gYSW9-2AWAk)51w^lW`gOUn%$ls3vXhh`)+G`TFhVoZe|Q2OFA6;52}3Fwh2vgU*wDvcJhEndGYvbQ-nJFeQhmdwcT+dm5`D^Tq!&s%CIM8dh)K{&Qg}BE_7rx*b`FWe@<~^2}TIVA$)U>=n%lFphJ<T^~Oe<sA~E'
     'P(vXTpS=|>dxrXYRqZUIYC%SM7jO@eAo~k*OI1?M7gWLEHbIzE#W8rwOCeX<k9z4MZj|A2g1p>dn30l{4W;{LT;>Bdu2+R{Y5`vqag~y#`XJbd29+Ko?~v%?s2G&JmX-<v^>2<zC}?kG`_<0_>v43-dl0bET+bqW$0JLh*V@9{-fxJ54XpnU'
     '$q%E3v0I59wj%m5#4>R}))%uHig!)qMHfWdR^hbblOb%QYGT3VabihVPq(U*nHvODZ483V5~ET+`Fa@uJgF)Y>{t8?bbp%R-fl$=3OlOFntC~v8%gWL<X02MDr5l3@OKyJwp6rdk`5dT8iuRe6!Ni4Yf|U4SSB`Y%Y3k>SU<V5H_NN@I1P1u'
     'm6Xyov=N<@6cI%Fu&PQCB=`m;jp}7ldsNY`mdwBkum^*Cl*RtR>^CT0=Fgupw1=*)*iB_Z`Ag$$=mw&y(3*1-ZfaFIc}mB3eYbmdOkrW*4?Dw8P$C%edc(6}*E`3*zMB8Uyd^tU<j2?u|1$y=eDXU-U5^XJ<5FGAge!OU$a+cAGO|8<LsgFR'
     'Hy^Fxc_;V`maj(-o7iwYxz;?^BIsDTj#QO{QYf6j0_khg3|vj90Dz`vD2!tWL|}62w(mT9*vDuP1$lPo$ffqGs#U8hBv1mt>h#`w-F}Z-`*h4yAAR_P<|>_NDYA9JJyS=+XBJcqL#7|AY#7onJUzZu<cjjE?Y6VaHTTctqVrz2K$f{5@05A7'
     '>iNPSvomh=nIzCV<)~;jRUs#L5^1T=)=ADaX3_}!c9!BLIiBXnUmo$YsA~0g2f`nVK2~2PWTKLEyYJg+a87{wAatL*%52txf4rjLpL-8BGzs%MRI6%yQGavYY`j^W1}_|)^-f3#wwrqJN;d@u>PmGZi>9Z(<~lV^r;F}Bu$}=^2I4%q<f|=9'
     'R#SSECfjBSr2yrv&g*UL3-z|7(CMiYkQ1b(CTB^^L&`rR$}(-r_|tihh4VEej&Dy%&E{Awsml55NEfnN)T9I@b7KM`70^*Hd7e|^1()A!A@Wp7Q>wDGaUE6JME4*6(eW#V0~)Bhdj=zHNI-4pJ>TZ0;s60_yUYb}pKyy0Z!}Ek{9#UHqwQGl'
     'S^}pG$zEf-nz1pRsBE^gXm87@9e~@FkA`j^?*~le*;dc;HVmqG8V~yiTAsI;Ki~W8JagG#kY^eNN>xN%K-4HXQ_Zhms`4JhQx$K**)mFMWF;-tp{6z9W{>X4Z*CDOE$$uMYpQ-`OYKD%vnK9(gCVJ>Qh)L?>KiGO`WC;BxL-`w(Jd<H&>Qxj'
     'Ig4L~2i2@9L@;B|)ljWf5?AYTQd6peVBLhq>9eMK(=Iei;C($~yrD(&kgEr{2cZ0*@_yvMTMuJHCHh|Aam)Jc=tU6~v3xOp5dS6k5e6MkmLm5=#&MNq&Pff>mqyBW4Vk%X+VClt_Gx>-?P=ehlI?Gn(8672Kp_*9HjxqK$g6TdM2Tq4-AR?a'
     '%*as$G+kg&5e%P$vZFFrUS*jo=QcLtvW7ZSqUcq5nuaY96{`le4a-1^p9D~Q?ukvj$EtW=`IK>NKXpv@y=xJjT4q*ETuv5IOX<SaZG5Vs7MHK6JfT%|tWj%!{N0sLEZJ{uD3lUWRUi=jF@m`8)Mo{Z>STM<ja^keLGbqq;@DGP6g;_Zj~7xR'
     'sb((d&C_|Lx5~X$t^)hDtCdQmahiN`*U&W>ZdK!YWRaSQTKiCY6<l5VPG=WR$SMk`DO+al>dvAsb>O=Z(<8ozc!7i3*1DL#{@JYN4nK&%l25Ya;8ePEczbm6%wiR0W4mweH~*Dm^q2kZ=9NQjl&eUETyi;OiYzI?2uK((G1#)q<HoAMk6`m2'
     '3g*GRPaZ6_ZwfjkDySxebbA|usIY+YR`OYXQRb>&)D^OhCD)!EDh8=d2E)>udv=AzN|}ouE-<G*K}H3RrODVas;?N=+RF-KU2_V~JH5_(E*n_vIAZQHOrWr``jFa+^{8qYE;rjg>R?!%gc^6)(*PKLnNfumg9J!(J%?iEz4`Y?PLG@8V{?~?'
     '?#1IacI6&e`U5aCK((sT*copUXT><I6fJfEa#x*im!T4x8-r!JK%IMK97{f^0!^i)HnCt1w{^Mz2hw7W?<xI{*IbpNKD+ieYnr9WH*7=IkM`anSRqP)Y<urr<6HhJnqkTlJ=)(a&AGfIs8U5W;^nG^pv|@1f22`j+e9i%ez}7Fgzk|`-8M33'
     'tp=ik&h#xC&8Ab>FISFx8K)E5k}p{Vow2DJY!$Z?$&yFgV{)BAK%G|`5~=2xZ*QtuBzP_hTA(D2>nG1&ufBTfKXmJ4H80Aqdq^hCL!kLT0aJ{1W;vmv)#xcHst)qROWu##5ubT)B&Q^q3jVKEI8&zBrTS8sI(_G510-EagFgmkqjzt?7+vAA'
     'cPHy8p1sbeVZ3tl1^kG8Z0=sdf~+UI^!31;;$%H7ld%kQ>E12LT{(C#4Y!pSrhK;crj}&=IQn+uj$ctg!Jk6ziurf-Z)Kuty5@dPt|gqDd)~+82+&?S54Tpu4$L{Y`^_ohPi=L4W`Y_hU9YVH;0pwRW$7L~<H-DC@?2z?=(u@V$6=Ogn94Dk'
     'DK7l70PCWxvTIRcOd7_PrBP!)g^6xHHdcM@H|kqHX>wmmY2|c^Wt8(58RnZm!YIlY<ROuiZso?<lCZCGz#9@`#*HBgI^sXtV(*|V0nshs?s!>)iVU%hB~GJS(BL_^IP8mi*Flc@ZrRP2MJ6SEy4w)ZWdgno`1{Sgt;(r8%Je%spgVsZ+S>R|'
     'm4>_%aZj7^Yv+L|aIZgXrK{v&6Lipbwd8)=d(Mu5(dl-p1>*RFcl^;8^zo~Af>r+umi8MF')),
    'frontend/scripts/test_ember_config.mjs': ('47f914fa84703578', False,
    ('c-qZ<TXWk;mgc*EMH=BAgJlW=Ny!(gRJFE5PgjjBc`S9iDr5}}lAweV2*3a+i6tqbV;?rQUuPzwU-n@icK0uA?CZ`ysb8|^J0}wt5>!>i>_%)ymjxv9a`NQ4=gH*eSIW=AAj&uV=t@QL#BWnU*X_FMtIbE7n`-dx&EUiE?U0IIxE;5n?34YC'
     't=`L)`sFYGN?-Sef9@!2FdO-))mDQ^kOy(3-nJF}n_u|qjW@o`{VZ3BckcJODD(3?h|V*Wd!x`-_B2jsZ8g3Kk_^rK4T8r{+bX;E{UmF(xl!t8^DxiUXaT6My@d**HvKp8Z>Xl9Wi)K2LVuboFPf-@@1@dk9tG4ao+?j;ao*;y`GrT-R639F'
     '0kz_A;-^#)`kAuLECwwa)|+I?%Tz!OLK-$xlVIYglf8|>ySE$emh1lVm;d2zb+-Z52?OedJXtjjsJFHn&7(=^Pt<jgUl49b^B|n;@SxXmI?<rzsW<V}IG$0nG@i+n=Mmw7M$Y_js_bNuU&K+bjoKG!e7)fT3x7O%H)uH+T=DXud6fInWHTG5'
     'L6T>i!2Zz30u9G;G!4$3*-x3$|2y=30-<Pw9)`1cB6y&wj0s~uWs`W;HlVi{gBlo_R5YI@3+GWVOX4(Fw<=4#>*#n9jn%!(#zMb+TH$aqOwxEv%Vq79^=Frp+@B?A(PoUlCCur!*=j%2TH`S_$o&ugmwAx-^@=i)YUO;EOoFstE3S1%pCfNZ'
     'T<}vIMD>b^mtRz?VtxPg;ou~GPao=4=V?ea9}&KZ@{d34sa@{R*1g-crndCx%>3MQsAY>t-f|pbCo4<G7QKBKygxEsP;bR&`nM$*qpx<-QoG;O@Mo7T5_CGxr!TG6j)p7MINPn`&|VoPAs!}zc7Dp@$Z8esZ`Jq5`$zBE>d!%%&%JPuO5+e~'
     'uxt9ZEhe6FOps7s{jRCXYB~Iup}u{jRF+SIs83@M<HzBZzaON1#XyBIu?oFV*Ea-R7SGeM4}?;YALZ%7kq=|0={)PJ&yPUr{td6&SK#J>UMy!5oSJQpw3OOpKG|b7p#@xS_I6z}mVZXnH8k8`*N_PRAkMRfCI{=9kQCdCiDF2skQ8lb`C(m4'
     '5-9t@bXsq6tGpx$7jJ_be*#bnLSAW(>eDz3;#G)m)$!pE!~MbA*MB-VIbPpImRtnUO%r}^)tfiH-_XN|WKtY8_mFt0H#;EZvA(%kqko+HbDs%isgE&GoB8j}T)|%WbR7Il*gl%B@49HRuG@L;zw`4n7?V<%_z=${Una8BsR2{E`mFBT)SW02'
     '(xK^`<kNK;<n%K2!i?UM(95Ami3dic8#30$DDZMB8vm48kmEP>?9KC-N`tWlD5iuhaG9mWvO{Kob9l5r7!D5qZ1vSse3;C~(1+Gjf`i!a{J_8RLvUM~#xxFrW_Xf1B9N_uIW1?L@hge<e8B|?(JU2AyxfD7L{WCNQZ!3?%SG4TRka8>xi93('
     'N0KR#e=QQpw!VHmiO2aO@zq5>3%~h#6i*i4e7(tksIyx|Jy2g4d7kt)H<Q%A3jAw_myteS)#O>9JFd$(yQS`1&NZ1I@%7Fl!n3jkj!UTXQ;SBQ&q(+H@W{Ig&b=I%Qq~_&-W?1=-+VhHWr4q8Jodt4sza-9owd}_=qG=iJF-6S(>U?dd|{u5'
     '@yH8LE&?K;OU&ZR3+Dvi$J5I*mUl!-^Atu^l}O5W1$>pAX!r?pA9qxxn5biX@y?$F9zNAyZPqb1>1>qxSwVo_WHPv-Sser!NnJmsinsS*o>_e5uYOVG(vg;?j&C)uP>=Y!^9V?PJCB(1Y)h+hLY1zDN3BGxwx|^+p6A45P=48|dq&H7lecVY'
     '*~S=-ZrC=ur=rIOZCI@PZFNApw!I_}+cnwNuF0u(DRbJtDmvP~E(Lb0kdgrr`Y@ccj6S%;&t4GX$pD^@u_6J@PfV6+#H&MQPP%}764|XCZvO1q4#)$P>k$9ipOyOMzx<1OavMzU>0h+I|4eo7)fmgFY`=x}G+blLztvmz>A@%KCCi9<bwBq8'
     '#_tKl?~jiTos8xjod?qeS(0A>w@1sS;SI>Vtyi+WmU_Iq+|(YmT4MY%PYxh|?9WebSK8jIU;g@E)yjuaOTaV0#g_o&is+*P$m6TkF=p!S4yIksd}LMo$Y`m2w!dQTM6)jB`GBmEz|U-5<m=bC<)D#mpL)c$r=v6BDNlW^M(SI&(NTTXX_a=?'
     'czVv=gG=tY?!c+oDMwRcN5^pnj`(UNZBk)eVYIj34G#8?sTWi8c(8Z!-O=H(GbQcu&P!}N<L)zO8u;M^u9ufHiDfdkeX<fAqWH`Q)~WQq@4C<2?S9Yw+)|sW<GMtg<cqBJt;jq<5&K6O$veUvc~<i%C(7=1)V@Df<Y_(^H_eL_xpCnFPN8<6'
     'uKbid4_Z!mk$PT72m35QvLw!j`LwUL$&E~kM}OuGr(Q;S@P)i&VSL@EVMsiB>1>`1jr&-%Tq*BK`7DTrBbt66+=v1af#XY3B;-Jo-1Q*h$;9_rXi@Q-qmw^E4+kl^U}F#JdpJ(xEHm<%#u;XpK{5onPy_cBq0*|9=P{LbI)rA{vnan<P-n@Q'
     '=Hoi9`(m3N04n#UIk|YG&~)FUkc<ctiNh!!vR!OGka!8w1)*V>K-_j-7DZfbI3^2WI>orXerFpdwog?_l4Jf<f7`7Vc{jkNDGC@J7s2@j3}H+?4B=41IFCpk4@s3p=u!{f>yVe8Xh5hJnj>K{2#3I*RxMIMymNj|6XdE`JSjf+Olv~K4e6S6'
     '=-&i+G1sLTZ80X5A5Vtam${evL;Yb}rb^QpvM-(uN#_nH-h$T}#UZU*wRj7*P%gwl55p|@+2_i<a2lgrQ_q8J{UIvO<{^wStCS%`!Gq(I-$ul*YDC<r(;<=Ia7=(gC)Npet4^7FgVl9)SJt&$YFSqrb9GtGcxFl6az%?(!kD}u#rpo<<<vNA'
     'VkP})?4^WoG>M4(3JM7Q^Py*^eLOfgAW$#-$+=I|4%292DoP<%8VCsHGe*3WW{W7lC>!VzSBa}9Z2G&%tJ_Rot|6~ZmAsyBH_(^BUnj3y<#N|O>Phr5$ITG<s>GJqi6E&wA~|8APylD*tI=XL2-U}5cnuz6aS~sHl?6$kk!+5n2l{e-5s)3B'
     'C43R^BT=7wmoy+O<|WmjS>Xa9u-$4%Na7I^xv>$&kXRN}$gmQPNEXzrh&<Vrj!+TOPpu6&JD*MD24M`s;v##*P8T^8ejd=M`ZL}i(N_oY9w&&%m&$EgjTLKx;X-Jp4aOT^`q6~oxo=6gWJEf~HzajEHr)&K8m;iwo2wTuLwYgQbr+1ap<r#b'
     '@%X|^$%iz5nN35})D+SJ5V1t(LXD50<wI{ans_R>VWT#0b1;>}$dnA%i}-r?Fovu6!5NO?_|l#P<J>0d+XcF8(b*lMx9%%iqTpuNbh9gcWx>SXg)kxPUHZG-=VU23F6^z~Mv<Lo9a_pKrcy7r_zRD_%VP_r?^+mRqto5!bu58xR{$hU8JzEK'
     'X@1%5(8HH}vHN_xsr&9W>lj7LKO4p2u66j`+mj!=&-Vv=3=_%4hE^mu4vz;va5V;y#iy`;LZ-Y=qcYHtRi>oNCFhV)yB$1g+{;Vk=et}XnA{A5NDA>xoVeS?%M8U^9Xz0nMR6V{yDzv|j=pkU6j>hn4{S$>8XWBt9XiAo632d&c)_Gx;4fI8'
     '{u)ZKYm=fW^tS7>dfstf3WC4j1N9P}`?T6ECy#S49O`Z#5skK)P_w+vhV(A;or6e0W`n(`-qmU6to4X`j&hs7PUf>Dvu`aUVk{6`Y0z36F{i@Q+@{6h(Bzzz4`F1Zi>(6NI!1Y(f*ZNqm13@*&r?_*gw$TOH1!ht+b!yH7qgfYNpvoqbSl-&'
     'n50rSKy4Ot7%2v;)~5i_<K`9_*yJ{x3GLPYXE8ftQWd_oZ(1xQZ&VPG>A!?b>ImNNl;D^!ie^3`eMpXijjx1Nh@{YqF41lE^X*q(QH{1DZ4T18M_nH1k_WQLGxl>LJPAtB0`O3mev&th<2Fx7(*U)&C1el;AVB*I;vL5WOD6V($9oQ{?)31_'
     '^X@i}bzE!kW~l-ASK&WXJtGgaXu;jpFvlaBe$MXiTdmIkc}bF=k^$D%R#;mxo|dgOx6jJdC9AD<hLLZH|Hm;xuzej^heWu7<|V(Y5>9LL9!;M$TU)*V@#K$3hx<o|Cm%n2cQSbM<H=y}Xnz13!BP?ykv$Jv>LUO?o~K!GRRnctcH?S9C*aK?'
     'nvR#xGxnO@7Ka=wZoAp98OQT*qTtBFLF2IX(@ZP*{-@~4Eq6p@n6jr_OoJqV-GSSywe9;KjbAVBpfn>n<q%S5HhH*7NKLFyk=1gNII*FqA5}rJPAXf0*dWMBX;-$@IMxGq&s0(uq%Hj$vgNc#$WE&Gg&qmFksr#onh_r4E&1>vi%m(MGaO5r'
     'Kl_j@+yk<)*t4(OBW*4`=79B6{q}}~&rcD2l0X=CD*P|Dc-GDgF7%W?Or1;Z<&#X%{{N-F$n0e=y+yuuNRFFrUvk4sUO>wim@U&uYo|7nX(NL@o;o1{6!bT5Eki-}&zWg`3es*drI+OXP;?6+yl5VVXVU9fM<0T0P{tpq6oY8m)Momx{rP_Y'
     '(or~Bg{p8N=f%Ij0jT#sI!p=0v??vBlKKt*BV!u`rR_qplEaWgA28O)B9e`8l3m!!<~Vkp{5z~es19QIr1z;wCZt{(<;1x0byV;W_Rhma!=5+u0X#MYTO#-nEFjtPA+0BG$37XlH#=3EUrhA^2-yS=R)}8$U^cH~tF7Z<5|Sc3md=84Vuq2p'
     'F~vI^z-^Lb73^!>MmRvMtsI0tK^K+7{Hm-*udC?o0==GM6^ZTZ5sd4MP#NWzC+}83(_V><?wYiL0yhF6FtWq4h%*YPhl^k`Avfp}nG5VJ(b7c|FP%uN9+kN(vTX5bAyOPAhEmBB$@C}kti;FC(tupt2x4gDE3vyK@Y1d&nL%&+DAv{0CDK7e'
     'Z1Xa*#B!7fl4Y^uov?$>FJvI`3%pJ*!wQ{89`;H)T?tJY3xSHd4t!b-9KA!+az@4whAKOrC7V0txTInoJt{xSn0TxViB~fgp7k(zEXP3n6vCjbYK&e0OAylATi9@QiE~?>hXq%Kma_~xVRxr8I5)_`AYrF7lO`E+jB&(kP0OkP5MEJLv@q4d'
     'Ej1&6aEc8wSY2hoSrhqow~TZE!IBvQj)&qZcolJZ&AJ@P)fq1-g03V841sGOU-D2!KAbd`QCP+-M_K{Pkn5EE1J;Vmysrb%#~KXHjuN-9>cnC#6BKhNRtEr~ifp#L$4c}$jR7he@tn3g@DOR|mX5`!Bp3AYrf#~)J9le<S&q6HpvYEPxAY9w'
     '{>ec7+uwLDYDV11EUEDZe$8So_Ouyd1OWImBVR1C8dnYsV=?`*Ge;~^WEe&4Uk8z@F0AlB=SCGG2<cI>FeHo~Wc6icq~19Ezl0})(407H9L~wju&s<0*7XGmGnV?S$uya{&T~hdz`-F5w$$JKom$fp(0a6h*wa=Vt>bQ}F|oX9`*?FgcuXPB'
     'XpZL|NRP(+q=&dWhkSL_Jezx=UTG+R+(2F5M5Eb|$u#qA`;>U>>P#C|yD+N0EAejMsAANX1u(9p4psqv-1n>fwnP;bJAPC|i&<Ki|NDQc;P^mE4^3JJ!KfNt5nBK3hgW`1s+`HFFE#-ivu$}Mi+7fUzJ4p%Vp;^>8Ytk3JEf)G{Q50ZCwI7O'
     '*{A<xojq$=-+UcJ$()RkMdI&T+=)8<r%%z@SKqRl+WmA(?e}y49Wl+Pd;KX1y|I76hEdtoCiw>b7^z|t+iFN&0544mlEQF}CN`W~g7?PJ>r!P=s}R#<)KXI?xqu9n8L?xlAG>FzL??|8x3JG@y+;`CyF1G5cUV7x$HgSLA)g&Do&HA0()Oc('
     '(j+QwAjzvmuqQdJ%44Z6vLX1r11%$gR<Tbd_$qG&lxs{C4fyh4ZM841)jnqkVIl0YwkE}WG{L7m5)dn$-!e>X4GXis<q~rK?QdPx<G-%;oBENq(6fzXy;ZeUiINjGR@v||;><fweX>?a&p?_Vlhr4Yd@*TZCr#sds+E-(p&5M|UsP;UmVe}c'
     'UFhsj@&~VcHok~3>6OJ|MTzZ{;b{?DJZy#(PBxjqh~y4OdA6$6mi9+y)xFU?$U`5rV4*|IUBeegJQFbpAYSn8BgT_>$_KcWc-V_G8nhsc<>8RKAegB8av=}O$yW%az<k%1enPXO^{T+KQeG81wu?~tWstNU0HV_j1Ur=0vhDLgKi#H&h`BGp'
     '+~FCzJGG1s2Bd5NSYUbyqUmB*2D(@bMlMA_PuFFGQmT516zUkBE`KL)ibS8KrAH-oXUeHNm5uaORJ2vo=VFGWY)BtXolzWzP$}e&JE0$)6N!JLw%nznuT}Rsap&hJw}cE%qM(n6x)frZ*sx)@9^^q*hOgD%W<B{ikHupUBGhUEsgS8R&I>Dr'
     'W4+pFAwtz^mBwR@yeUMa{mYV`m#cjmxt~UrLf(UF6cO9vZ)r~p_E9F@>h(ns`miu&UY`5dsAN)jT5)!{K-)p&<4mgGm_X!P#i){00s6<+IpE@Y=w?JQB#6|kB!;#sCd^gjtwFD{VOOSl+%6ehF-g<Z=K<EmY0v{gHSz?bVwt^mpf=d%Ss4du'
     'Kny~|NXxOOdQ|CgRvKuRElFQtcEv#U?R_muBxMbDan)zRf)<7}*uT=!ux-6%7|$nYSg*S@N_$P?=3&`gl3tBj&DO59JeR_)t@K%kqm&d6RH}E=Uf0MfUELK()_aYDBNG$h9f%+rvLKh&(yJ`o!g@sYV|lEB)tqeW%GT{_g!Q>m+u~hlQBlMz'
     'OjxO}3eWpmbeUln<g;ZuvO`MS(?JQ%-sD?C1!+^(Gm#PTmL{>!u2Nf7^%5d4i1?E4K%Odsv&))!*(TR9C(<C=47b?bXW3uTyi8=U&zZRR0j$FXUV^`~s%l`}{(w%8waPix3xcv={^S30o$faKgXEM_I~`x64_(J~QKIF_Syhd9T%(G#%qJdi'
     'm}NCy!9k5BHo+n=BOohiyIl+NxDBBkj;~iEa&CKV6m4y&V=0DLWGqyJd6VC>I{&UknNFqB8pEin2Su|<^@ex@sw1|=-%mt${DHqnOn1%$vY#hwSw<(Uwn4An8v9LDQYQ&LFgPRBMayRUSz}ztePJfbwlLYmoaWAkGmZ=({_|mue72{B*ZQ=`'
     '#aQ9|w(O6vu{;T;Q&P|9lh`}Wml@N9@z>C*jxd%~Be`~~6lbv@EW$`t@~qQZrQUjxDn4G}u(!;Tls>z?GV7ML?9{Vt+Aatap<8<X@?C`4;Zd*7N<*PUMBrgIP=Tgjlyu#d>V~>O$fY^Wv6}ao!ts1I^U{UQju?pPFaO#cXL$K*;X&38T!HYJ'
     'RqZFO1&F8GHD9an)5L_6U=%Z<vA>{q+j{?v2o2e_3D2zzTg?LKiEC|x0*~}(?D56~X5C<LHHE8K=r0-X*OGTH7{B)YOY9Ny_?d+3N|QD+Gi3O&GP-_YB{L=YT0CoNMLJ2btx{~AxOkJUox*n^N`^dwxL}$nf@XyqBQ;#7rwvixxH5fXs&-uW'
     '503F=`igY?L~(+rdgUsz3+6fCV{)##HLLB}Anv(;5E9@L^hMgav)z|%rjv#>(;HMQ(?rcfk#)9v&P%th+_sSUQdMs}vsZsGq{MWE8R+d00tX3$#yX)MdTp0F(8n`JKCP-RL-GVXoDd+$y7g0@_*9X*s?!slW_8g$&>^X4%Gczl)x;4tYxuAw'
     '+e+AO;nhm~B41h1tI=Je!4mhbVo6^U7k;*$++N>X9Ke2Zo7Mcccn$U5u2-nb7Ur@ZHyMFCW012C=#`d!2(0kSL%U(kZ1ZML@}P-##2z!a>tKA|Kdf^CuagTi4kM9Wr*Utn8qDo1IpBS+#<O#@W?Z2zk27cr3g{RLC<vfaTWc(JR;;zGR{YRv'
     '#d@`PF9H04(>9Yk$k)3=@9^$BGQVh|#_!G4Gg{JTYVD@SI&GyhxAZFV1_QYjJgV@_o#dD4abf~AZWQdVR+Az|^So)xckD&jCd{t=WXZ_Zdp_Pxpm&8%0?g(*4yOuRnlR)!2n^xOM@wU~-O1rR-YjaD!8jeCM)~F1NZRWk2HHjS__K#(2%2WI'
     'n_TgOOd?XnE2>3{&&u_M+gtOdKTE2m#8*DI%u?52Vq}(3Wkg81e;)XmiP9iI-9faY`tj5~lgPE4f4Ag2yE=~S)qf;?Y0I&Av(Mo<7eSP_D)Pa*fscQwGZ-pRNtC>TDjuzv&!whY*j?U@U4*_`IvIy;VI1C|ZxzeG{4N%%u2Hzw<!7>ek>YfE'
     'tF8)TiqD%B&O`A|b(M~B6K)%!nR$zmPp^KOG9K1J6~)}DQf(Eq8>z4yZ4|7TQ!EB?z_&?6YFn*p!2gudN(j&$-*C5Qtuk<ON(PYZ9{FW-q#o}fCSHP)PmbB+HqauGgVX9R_EPQXEVofnK9qPvIb&UaS&6nv73_8MGV%U{1%p)Yco;ji7M!-K'
     'Q{V$QyQ;cvQygSH#=Q$~a2nfBWe<mi6>3$s`49;$aBp_<2&a75b3D|t42@da8m%N(J=K>xkkmjvT87{pWKn4kn+SorjN<EJ%U2JO&%EwX%YlqHmPdRbwJPU66;bX_FzHL??W<3xC+}W&+XeepVQmboe2~j0%46&}t6^WmNY*z{NGdWX&q}^5'
     'XZV`Kl2A|ZEjZ`6uT5<hAmaY1Z&gzwa(`XoagmS9`aXhz5QR9WYG4?`Oz?8a=56T~ri`B16Dksf`v^kQZ0_NO7<<YkHpja*1!v^#F7W>3mgCIdq79zzjaJqlz9Df*)5#co>z*<58P64W{a)SS2;o{Z$kfH0yeFb2NPhWG|ExHUva6nPL6T>m'
     'D~H=oKD^!^;BedNiLJK~%qEFs@FIVFoAbxr6P}#4R3?Y4_zW9itf`kywMD0)mrl{k#+K>jL?;64rCbJvnsghw(fKO`n9FO0jwE-vfTk-=o^QAv`hN|YqD*)Fssx5JotyjUHuTXgW~6(l?x8eHN?N@<abNYj^`2gy7>8q<pgAj!Pa>KCZbJH!'
     'Twp;DBC1mn)v1W;)G>!kQk-1ozfAG;8mAdQOeSZ`MpMT%-mtkeru24=Yr1rQOe*{A<xMP-AhU9AX4%?#|D(e-b!MVrFA@?m5p6hr^cH+(v#7wa4E^zdAgF(3gTAj`z2a(t-Z6V$Cce88rz$hvJ5o^Ox_5O2ljYvy_xegwv#l~7CfV)VwT^pj'
     '_55r(FtIWhV%(49La^7xMtMb~Z1+1`R%I`l_2b%kOLh*=z1xJL`<70w;%v||7hqM8w%5o}U8>5HCCYr%*#R}dT|IissU!?<t%{^HofiCMl|Hcv{x%u*ol3grJe7NqNLVAePtz=->7r>yi#oY-39dWZDGy%-AkwTY3W1r!_`Jp$CglrvpRA0~'
     '1bQTonon^^{IJ+81P5H;W|!uCBkBWk*Locy{P~<IrSk%(2_XgBiXPAO>M*w(+Ih1e>aj&|x9U{gWx9P{_Cf#Dh_NF_K6-BPZ_m^y$iBmZuf`(G0n)bmq0S1@bi2~js}R`I6qpd|lQ4_FCG*%`okc+vGSBYvEFKsS)L$RYRd%UbTf(U5x4Vj)'
     'PKmj#Rj9fJK(Bt=+<zphtHS~nCJ=OZ)G7(^5X5OEgj;KdIjs@M=~>D9dQ27{=<pQ(GzY^wI>*=Ctc64mla2y*!KU-INB(d;KfhRsXE)9CbiEQT^!E0u5;m&v1=ODLP(`(+<VdzOUf6I43pJ;F_Kbvxv8@deK>`973@p^1k(e1Dk?@3j5#^~w'
     'aOD6)T>Ze9*->vu*IiB!2ZeMfZm$rOHL1s%CY<2<3G!89CA)S~KfNl_)1?~{Bb-ILqv0>jar7razoz&vdcu~NP?;9W#;hh6B-a|k70E023qcz3S80V~N;S2D>qyF|(UO8%v3c)IV1BI~YSdIuyy9};PJLj>ROYHhw27SO(ksKN!WPQ2+P?n`'
     '{$}m!5Y#9#08VFowZx*NgC+Bc7MPE`8Vd?EH$%!-vGhv~<T{bE`dOJU01$0i7H0X1%&rUQnlP@3-zJfJb|$inJUGi3C>?o``dxYHo|PtufWj-TLHS(^TN$=j9qCUITuuSIwl&MtU#`ybbuTv295DsoSvHS`0iyhA>3J@sM7x~kx}Lt$8)unp'
     '?nt&>TdVTE!hKw4Ehq8QV|0VuADpw!^%DCMpuk$HZ@)DudLl#tZn;wOCdlGRyG9js<>Vs@d)k<4PA}lw!4M<Aj%DMh^oPmgK0=l!LLWKKv8vt5RJEgLq$b0BKz-t79RFx~!Us=rDxh60Mqdyv+V066(Q>U7LEjTWkFY0+nKC-9<H#)5y4&Rr'
     '#f}2^uI>l-4WoDUc@G?oF)l!vQ1wE6??tc~U+n1ccuk}&3L{J69UKGX10g63QkKD)WDYKiyNIuVSc(=j8ngmVUlpgKyRSGVmo@gVCW^4sMXw`Wbh!_bVp+Y?3sz_^tU?x?;ut*|oK*!g(}JzZI%mTG$9=l|pU$WGwU!Tu(<PI=?AfjKysnQI'
     '+v0f8e=oL69^u-2_6%R-^|pGQ2V(^0`{55l%*N$iUp>Nk(>KFEGhM!UefSTW?8^pU=3bNsIk>&jc$+V3koL!WuMgg1KxS4m%N`$oZ8mp`EZhipMiI%4yv&!)XMI#aO#Bg1tFW)J?dg-&)$A{Td@sCkD($dO%8r0Z8N3e0qUCk$ZJCBeL{<rq'
     'kBe((BxnqYl{Kn?ta_BIjB5pzcvhgEsSd9!Cb%mH!yEWT4jQ{|d6c`6C-m`R5Yz*;#G+^Kq}Qsb?}Pw2fUJH)s6XJfCaBs*#6LG7;Y8vV3DN$|{yrYEu^0N26Yam@G6(K}j}M6<&&D)76ZdRshjD4dbr|Tp+SZ1>Im_NqsrRbz8M>f6=8OXF'
     'Sm2Ip-~z-KjNN9s+%|MsTpx)8$G+S~Ay&CLhRktW(cRdk!UL|QK~8H&i)4B0x;mG$MvRc~r6<H2S?h11T5EC&9oeFuYudY_(+m|?zP4qDJzU6%aN{5p{S^8gv@SR9Ftza;F55wd0dYU>(=gXTm0pCUKk$7}HGy5BhBd6Wp5>Tv7<CB15mnUf'
     '&YyXQpn8R!u2h<yKQpOv9KNl7hVsrZxANJ$!82}1s2Gv>1lA}M_|~)S!`#|p|Ea^wE&o|lT-;Y?(EMK-i-VTcvAXNVV%3QOiFsPh3(ve*EIhr5;Ac-4MwtA+(mNYtb%&7M+tORZa%3gN>%0}kejPZ5xo4j6^LAgGNGQ{nHK0-H6><zTzaaBg'
     'YY$v%&9aOblduC8_Hc7h&B%JgAF7!kjmiO6!?3*9L$BK<F?$2QcYB2UF4aY+qAt3%TU+{S^@bBFlPgYG5!w8rHgv_7`l<$bMP)VDq<4egDx->w`S<z>zh71uzrrX=qZr@+Slk+PC?N@b2}*bAD|~6uc&CWGvctrN-PxH#@^nB1WV2P3airQT'
     'zL_`f0)-f@U$ChirvkWpzFlK#K7(@v8-1Z^97i&jDe^s^+>BKe4^Z9by>TD_*@U7M5x~0UQTSE~SS9>Kp0Xz&U)t|*2Ne9w8-oK{(h?!3m!QpKro}_+>=bkU8u#*b`CtbIxz|ZMPi~7Y?u%oNPi`OT%Oow_o9)j6n#z*kSRnEds$fYWDP-)%'
     'Y4r=Q&D_@mxxn!tsb5@1U^VZ4&ZDeBi>_ppcb<zQmU&oZEr^P{^mSTznQ&g-sE;rH<X3XNMVg-C)RjrJ-JbDvc|;wrUu=?1ASX<1xgAdNy>u;;I2_8=cSWj^`^#Vc1*zFEb@X+GO5gj|)=5x0|5q-mlO!>o3Jq&UEbe{esyL3!nZY=7)|n~3'
     '>rlqWp#%*5pZ~en;gC@!w-_Iub#y36s?)4CWHyjYoVRvZW)vUBxCm12CXy>7X)?S|hbW)YtRY>!PG@T3hmyc07e;bw9?d}E4nbXubKOqf%dNT_9_NV8e7?3zY7A=0*2f2mrh=Oz%kk7NfBo-rW27|DP;kC{CEKpe2V}YO7DLP_fs$;u#i@a*'
     '1|9cUwawjmwG8Q=RYrkU$z*VR@&Kj0+U#~7pp<=cNg^NA8>}H8SCbE4kSMnz{yyqqDCkWWRsm5q;bu$W+QwF$uJoOWAT7Ccu|`{x0Ix};q^u$@{sb2+3PM3?WC0W4<SBZW1PGbY&${k<>U*ox_W#~X1bMQugkaq8C*SsP0i#KM<vSP=a-&t`'
     'ZtB)KpZ?N|>Ys~SeQ-d|+%@8Nzx?&T5puWr7brrm+WH+t1uvO;=x%ZvU;`y-92G|}sua!{vX?=Um|6Y)H2e;y;nz;<m$L4{o2*aF*LO(E&HkvyKg_X`YhSx7hs{kcK_mg~hgt3?!x^=_C~qg_58h-ltX(R}rIJf3H?WfOU6(U2BJV#C{nDxy'
     'GPEmMBF6_L*XZxb`;HVuF-ablO&ctkq>MK#-h`JNi%n<yB9QRLci5i1$0Je6@j>UMe%zbqELHG&K+DQ;+%Xky>0WyWmbrz@(wwD%+#48BnO_NDnly@t>)v=No^T9fPbQ%A`cK}QhvS2;yD0-l@eiEO&5y(bKQIuWcWz6h`wWCj;Bj>#JwCq@'
     'L^MpcrRRQ=lz^IFa8S=W2WnIGW-&;%;~p?j2s-xo@&9M6HxvI$IpJIqwZ29N7YAeyxa8U*isf#L$`1+gg<X7~N$n)c$j?d8Mr_wq8?1Nf;iHQ+Z9EQRf8)!8=C_G3vE>Zk4wv>>%!Km6CZ&IE=}=FlsB5h`6VrV3r5a5-Pvd!l0WmH!<p6Hw'
     '-=kPE@}x#nGOGU4kuUnKdshGSxcr3ZzdSm8tEs+Upd7Fs>*!bFp~gR{{{Tp<44GE^9&BWNaP-fRuvcE&s=|#W)OYI0x@eI4sscvZDo0G6VsUuy&s)eU%P!W;Aq9vxz8H@*#0Q5jCO9GE%q~B2S*yrT@D{SPyerE(3KvM|*fM|RMdi<$68UsJ'
     'AE=3qf<x3*7S<)to4Dm4vG@?^e5|a3kt`jrOT#4I5jF~NGiI5GNlhwgm>NYD1W7Jty%w&X<0)6_>57ln)pRNg-m+T7$+9dj^QHm`)$w2aga$ImN!c|XOX_g;dc$p16>*?%FJgg#U!S_rw;169QNA9>V^M$>`tXjvDPB6_)*Kl`aF2|W^6Fu}'
     'chsCY*V};Tm78G0uO7?(=v04_!x@K203iG?l~ecM<^IgJ5D`s=wL5#Sz#U5$P2MVhqA$uSuB0!oqZcK-g(A5bUEj*V@}Xx{PF23;dsI1Y`j#eObB4sy#e%5%)`2rt)?4#K0eWCKnwl;-=e%}tVSVOnt}SdvgK!V^qLb<og5Ft0vOy+QWP!AT'
     'yAnUE7t+^nA*%^n#@iaKJ&cgmj(!8!{4){qQ&~H|d9BtFTtg;^D~C_z2FqpE33QT%KIJAqx<@{mmVxxd2eA3c93g4Y#`-S223^{aI9|W+N45$GtKhC<5+r!$+;RTNnAc%wZ+;rtH27dP{&fB9j)>$K5d%B`L7%R_x`Qe^I3E7P;Kw^b-k487'
     'W~gI-+kZ>Eb9YR9L;u{JBzLgn@5pnzBVVHRY1G<0*GE5X`C*S4!dASK)|^~Zq~B%ve6o0&@g5rF$|Uu!B{hbO84?nl;u4g&eX2Jv<hTC%`j-lm7zj+}qmX}PsYGGr<W(Xkuh#$kn8Ux>WIgmlV~lV)=k%Cx`f2ja{^ZcVt#3bNU)cwDp?7(4'
     'cYuHJl-=#6t>V58Ucdx;Gtnri-51MO!FpMC&%Ymon;4(m;`d<g`B!252@astE{EmcrukOkw@Y05_J05!$-{2')),
    'frontend/scripts/test_ember_panel.mjs': ('6382030acd065799', False,
    ('c-q}v>vH2pcK+|D=%Bo7a?OEw5p|);amgc2tn7@WlH{FrG+GHFK?xQK&;&S=R->w|{gvOTt;!qZ9r8PG;wQ=Z&gpJ6K!}pYn^Y=W>k){)o$fyObGoszqDHeM&cb-Ok`89kG)q^qFwM@w$wfFjn+9<>_9s83>X*O#P5tt>ztI0x|J`@}!?QPM'
     '?Phzu*=n}T``Yo&tJTg%T^+xE)qnTqRdaQ%`O9Daqq(}#X(;-4lm6|tI{fdd3gRIi)={I|+U%*Ds~}U^Rj86UR6MXsgS%9Xl9`Ib8`TFys@8w^`s@#_hUyQaEJ|YartW{SvZ9oVlVSM0$)Nr*4HU%bO*l){Rq!$7k<+VS8mg6G8m)wr!P&>w'
     'N}2^3y{8^iRpSoMbSre!P?KO7zM4-}Hlv5M?sLD?C>{p0p&CbnFdl?orD~8&?^Kj>eRXliqXp9`l_WQ@ZE*H63UB=Bo&QBNnI^ML-K$v`4BtfK@aQfcH2Bvrn#m8qh9~uaX-|}g73hspZ!2#;pcYwp82&tuW?`}7BpJ@fp<9`Hj)O_qP(LM6'
     'T&z3|vMaahh(P+`@a=JOKn2CB^Vzrn!I<{5p)y*mz5VwM_4fFHHt*eQ{^xA}?M_1@)cfrpj~a@%O8?mj?)1}97^mSa%|E%pyoYu~e`R4)Xz)Q2r<wY`f7n;wm|4{dAlC#we-dVaPY~DZ4fW=5fA5$YVD>dMZczWeM<qvxug!a|L<Q+=fRcml'
     'z5ZKMM%AcfkWklg7!&d_Y+l^}bgwSv(Rir$?3?1|)C%2CgTZxh8Tvn^N$l0@H7`uLZQdDvX4Hx8vUZP^iQ*m>ov9#8d+I#A<&F5AT`=1Ba7?SDY)O!+_qO;ZnGLD*9LSa?<B#D^H0#Mc8)}>o{?bp6mRUVCXz+MA4ts?DbK2vZS(MR_Q7}&F'
     '7t!q`$f$0ZPN=f83Jk&is6nG*8G@T2%9LzK?R*$yK`#q$vz4EMkAaZ!)<uwpYpabf@4uUmM&Zl{ur*!*KbdFKc?J?mPnxH`nR(sMlA~-E#g{ctT6^_}a{}UvahMT%NmClRNl*sS7*7VeaYWqb8&ylL8!8$$ln}(t)m>eE^N$33G(uUOp3ukF'
     'UvFWpX`MoUoLtt<6|L0Kky2mYN5cpD7tJv&O_UZr1m)0x70upk@4hWHQ|jc)dm8!SR62MtFor(^!W_EGBqI=mIMXmnt$-^1^U?mEpYk$9qq`baB%HliEa1jlJoy^6`-afUo&GsBB&dQ18HOG&WKssA0GL>#`d7pf84AM2IJqIrNX_epYBlSG'
     'ZLMar33O1^|0CWE=16Q~aIKON|Ckaf=#d85EpLw*Bp6PB@`8YXmJp65g-6($O?$#`3@DI3E!y?fwt<9s3em~QX@l{SnjdT*^be`I@B4{^w>%QY4jM{^*LYm>L?%%aW_GoJ7Mb8AAn9SAlGIw>ipaL258a8Kq9!X1l?97rB)XSXpZIY?63?Fm'
     '(^@U&SLcLHL<@2F&{O;vW#jOHpNPoRx9VJ(9}nk>rti_#f-VNUr?hR?vepwH?^1sh#lu={#4krga*Qri=hG)z#QI5#7IH{jmC35mT;4vT12eV3oI&^~9em_^@q9ccp!rWvy(3oc&l2K7RLmP%S1bI7&^+LEzu?v<7yflf(&U1dqJge!7yfj>'
     '^x*$FoF&{lbrceK;gE*7@W<gOqd_i+P=Z;8ilhhN4;I-%x&MBT#_@=Whs5pn5=9J@wp=SS7qjG=eqGK<yr=YrbO6>Be6=5stsa0)Ps3D2G)kJN>oA<!qS-u-iA;S$jiclJ181z=EG67Yrcf+`I3M?4Xgb5IK$MY$`k4{gk|ss0k~ArrobEaw'
     'i}<e{#>|VFffH&vCfQBou0HpF(75JdIwWLmt<xfX)N;Pn={37we6jL7qeKR>Jm%-`R=&9ZLTQdRfv^BE)L4H2fJ6q0_+ia+bWU0*56dwPW9f{<*Kgk%UN%mkim;wJg#!7NtRZ+j)rTOW7s;6R85*ipN&$JAMTB+1cuX9_YkYxuolN{`JSNuR'
     'Uq`@=i7)+6{GYQs`~kJ&??nQMLdD^wCeN`T=GfP8`6Q2{*&Ut$&@mAto@wV!H9dlwyxrKYQ5unQ=@klvUmB#iin2oSYhW2|e=>w-6^t^%jKNhfy9`s*BUVCu<W$eBwb>=^=zW*WFRw^q&NEuqHg*he-|qgQ@8y3_PE5Uax6vj3e!!)&)p*)y'
     '`@AvD(^I@}_1e5mzx?aJ{qooUTy3m1+xgE{qqDiD*O%Y`(l;#5AJ3Qu)95k|#z1!JtF`H?Bib_ALPqY7;f!Pk>D{x0B>e?xQ+k8<cHbQTXvi%PcsE!5^(K)It=Huhu#(<KnZb*MX{y!jHCv!T14xT7i8kO;?**@E59$HaIBXahBTEv<A9_o5'
     'CkfFM6<^3=aU<V5J!Lc&BqyDaIVW?B5bTC92Sm?HZNwf)0g)3#33Vg61jnWX77!bHAXTFZzIj!ws7HWiQEzDOVI_&+0`clGAxW(!s>O=KWj;BaZpDY0MU@uGabpu}W|5KvdLUDjWvk{~J-ifo3yTK?xn(z3Rxrj2hqTRi7s>EWR|EA@L$H=D'
     '2N~ElP{SldGm)5Jw4iS?Ag5&W&GIdxz6awVnuJ3`;tX9)7!N?NLD{Hl{$p0I206c^*lEs!d`bK2a;F0;rIuBKglrgPX31#P^$ZhW>LZecdUQgP&Yy+TaWDvLLI%ugS=*{VtAhQ{#dyNbf=XA3+g2-k26~q?xQ1fV<m!%H8I$%KrXXahA@)1e'
     'KqiJ!G)r0cNE$-3BnKZXUC1hPe>5}!&LeTX2eW{r*DQ)AsCQl%46Y!LfvW7_(1It;Ndoex$G8i;Cai1}xSISTc>|Lej~Q5aCePylw5T$|V1vLs8-kZ)PY<RgZN6t%D7|R4d)*Cs!5yA~Onbx@nJeatQPG^2`ZXARdN;X9&=qsn_S#-+z1>}H'
     'Hl@&v)7<QJy9?v2wm1Dw#W>k~78jsw_FC;yYr$P;`R&dc`p`0?)YB}Omf%?J*q)$T6BOO1zq$b0X4_xgFmGj%@xHUR=C`Rf=~HJHcRiM8t*%!w3Bm~|Ri)8en@`Q7*bOVY50)m41UkS@6ht95(iMdyw28kGTE+=Uqxh1zAlp_~VKC(lge$7)'
     'uc;d8c=WK|s{ftDq~3@}L1kQUK^>4<^#WK)Q+NVg#w!Mw)U}sEdrYWTSXZE)23GfCDDDNF5*C(LV723}K*byc(d--)iG~?5E+`LmJsM`pXqs;f*_xL@1kM`4yr}{a___$<JHb|<O$kz~VLgBPxh>`LdNRsV%~uCGQx%44cqubha8YKf1HybC'
     '%~)%u2dWWAqwLNx4e!O&=Z0+W^ICSBJ@t{bn?+9CHd+aK?iI~}=`0$Aq8?a23q=7l1>epRem@Cj*UGFkb78RWEn&jZ$58rFmry${!V#o{@osCk#yEh(iF7f;r~ypv{y~gaJn5;{h#jwW{8qOv_Vq&P8d<!hBC{r#zf+?54%>9XSBh1w;6L%m'
     'G9WU<LR}^aX+y+ch~#pUfDviKhYtlL+3IxY8P&f=#ow^#zeu!eT^3^+L_-e>fX85<$}CE+VHh;D^e`B`-h`{BP4Yg9fpH11KNcOW3^H22gqO|Vn3csgEo=?x+19977{6NpKvuh<IxiZ(`y>EWGjBBuL(^9Bl4{agIv_QDa>Pex{J*l|Y#RPQ'
     'M5F>w8xst<25bDUcm<ZWKynQp+&mjEqZ<0@G=b8I_gkd-K?BmPaaiDrIkgrUBRgabRM2|ZeN#|^N;=Pi(${QOs5{-JbX;Vi9o`p~Yw9YXg}q65VlaN0%MnODm5U<0X08{GGWaBnBs1@4B)l>*+oJ3Wj;cWKv}V!@L4tIPWizv8M_AbaUNqB^'
     'NnuP<oePXLV+m|n=4z2;mI~JmtA(R57f-0QAfenI&7M%(Z#ha)e_0na?z6jKLnE&WCnh8Zu+dbJANNHGP|&ZJsi9UD<V2<km?*T<p`Y9N?gqy9qiOd|zQJ0V>6)UPJT<Q?F;1YslU#GnUt9k>K(OAef?x?F)l=8w>t9t&P8-%`9)}wE?>*r&'
     '@E752jq9bE7W?_UiB^uXL@4ONWPOS{&y!s9u^F9sLX@8&0FH&42_5x|R;RE}S{2j%7uhlij2SaPZKe}n4rXNX4^6blnr~2W*Tj4yYh#vOgh6(O;3*<TWdCh86j^)SjXIR27*P}J7SC&R^Vn9IS9V()!Yj3_5I*HWGN&bkJL)22d*7@!@&VXi'
     'vETx;zAfXLF8HgrtOtt&jU+JVncY5Wc|~>LY`bHJ#un|6O;g|yRT`3>${uC6XE@Q}-_6|~SXNmDc#{_1<q}CpUO4cgoy+WXDt5rW>GJzZH+RmBco7i(s9r_muBRE?1jg4Y!4Sk#(h!!WkP+{^FLb8~Si7hgu7%lE1Lh!ITEsZ(7&+?i9rgbR'
     '&&cLRhmeH*<4k-g^u!%So4$(Zq^Jk0aI~k?xV^FN3T|rOvQnCnaHGB1EQ#`sPP<J8GO4hSIDNz!!#J<Oa1t$Qbzggz7U^MAM^H6EEb0ZTg6q<g3BUjm5g7sTwwq)d;svnSaFrA|s@sUB*2v`mn^RH<WRz`58!i!QupBC^>rf0KWbHXEj9#T='
     'uds%!np<14-Q|8A`K;0Unef0TXpp#FCDT@kD}uSoDr|HbEiE5g?bZ|OD^->a$II2u(`xziJu{#0MA8$<T^bh3=XsGpSPxEY@J0)ms@UL-@hUhD1;%K0DGchqZoG)Eykw^91k^3kkC`yX|45)=M$zDk6KiG&jRSYn=+B{cz>@B(UA3u2Thc}u'
     'vvZUcfa(?)7kx}w?&f=+!z2(vu+HOoIuFL<JG}woH=_b<Q-fJks2vxBS#mQZ#)$0`6hOIlNs1JL63DFsQomCznrxs1A|sE(Sw|LvRss>x1hLaJjc5xDW=a$jKuh!wbYMw;tt+JO2GX|K!M56RT!2OVq8{J{t1+r_06P_@JV6_)c0G61$c)Ef'
     'AmGT7H2qFj)i`db8`GP5De9Km&~kwd0y~+O>HqCkMR;p%4Ks0sj<o!WupkVtu}cPFkV4o~CXwyt>dpk9bQVB%H48(D(?=|Q*`|Vy&+@m3GHKl;S%B@3OoEGwqlsQ#vN)f6P3H)7RJo`ncmmPHiCe~1odwsS&aqJs5+Erq3mB1fY=EdjV$BYK'
     '#q2+Gy^TxJS`c&@Vn2qZdPr>z0s}SPF5M;_mvs@>$gC3L(h5<D<&b5(ZThS2&%j%rJX*I}m56Kow!db2n256l*3s*^WHFK)nk0AC8g~W+B`J1@`FJ+*ibwYtyNxv|?10MJ&Gy=>R_j$8`T=|Zq~SoHwpmtX%35c>3|^Wq8u+YbIGmmnArq2l'
     'Mk5SSQxAelwgd~8h=+n`ig`IJh2T?!hFic&&98thC9D($Ih9xpP&A9iSfdUk#>oww@ipN7O}-|GMvA}qL1<*1X{6J9X1%p~eNiSXwyM(0bPrvvm(|Pty4uGJL`x$V4ON6Eq`4?lTzjxE$jd1Ie^Q|RUy-k>Qm_I=E2#DnY3kA}ixBIL%yX;7'
     'D7#&VvfoPhx|W>W!c;p&9v+DOfwKihBkF7a;-_$su`{YKVe?vbztRO1;lyMtlEkQzn`{wB&SG#9u(%Gi#mb8X8+0^kur$01hIyPkH7YKz3bjK`nEX1so)bvf%!P_db%hOcr@2{(R?J6|xe+2Kpi?YjkN>S9)0bNIij(4$0X7###OI7~R1ZRW'
     'k9VPE>Aia0@2OTp9nc>(D!8c-E!<0O_@snufX}?RyM`cY8NddkWN9wS>~;xkTKKvXRj<+~3Q&QSW3S8*Iwxvj#ftCEniW+Fqwg$dS<A`s#muQp{Li8JC#ib}zHnxJM(l2n$0Srf=Gq=~2T&TDz!~65O+8aZpl7#(mikqVTs}Zn7pJhqL>;;O'
     'HX>z81VtDWtAA82^(~3+{j<IP`?LPu@!@X&$U`FV`|aK1-MxSEp2(kx8#)sXy)6^yk_mQ`6cXoBWtLW)UYwJNpOS(TWs)P4CJm=74QYx)?V=je`W9VOn0c)Qk=H&oE-HT4t~R|)ne}It7HMH|47!3)>A!Zf0$-P=2?8Zps}asFv-cOV1qN1O'
     'wLI}od3y<;iPB3bD}!9xW&s7#>j*I*GacBg*hk2Z9s*_b&?6}V4Iices`If9Gw;Lxn;(w)J08x0jELh9JMngo`)5bL-#sYUeiGBURZUqNbku(Nz~X@o#-m4@b{CtHfDVUVb(mlL(t%d)h=2%q^<V!k0+iJ4k0B>T8%rz{(_J#AQO9vM5rmbv'
     '!vz*`c;ZgIf+Z$}Y%Bda%&j$cepd9Kzc1*7SRYpAO1<;@Qs)*K30(^KXBdVof~2fskyr};3R9n*by_<~=YuOHYY$e{bQu-9Twe&47biAN&)r9=)YPh_)Gx;(02F)e*~cmrR8G!$=|sB=N|>sVW`@WoV-Izg)|sFyYLbTHOn_CoLc;<LUnX&A'
     'oXXlq<QrF0LuvTM)*2`Cp?Ss;g&wb&<h4jVCbc%AcJ)hE9j7f4{<O?MmwZS<ci!|jY=3#8jOlO?#M=K3s0z+T%tfcZcom-F^_Ea4VedQ(oxrc2o_0<$af%g;%w3a_e`hsDoz0KsOKG`iEsNs7uoAOsJy}!Ic<O$NBbv3=0_R_>`?$}}tu3oq'
     '>Uz;1Q#k?>^sV#2ds#cECEjypaUCZ&aUM!>y}-^wOF%v0C1!j2X(VEje$35z@&accp<DBDr-|!;F|ejNsGp0U!jNL?#Z`CVb0_XCG=$5Hv~8D)-}K)jhhKA;MJTCb_5^nD#K98ehP766R)nQWGXhn|xR9rwOh`k84_(ei%W6T*8ini+*Qv{%'
     'SEc$@N%wP{LL+VG``x4C{lgz|VvHbv`0^e-J)AcjjB@w{!9swsin!NPq!1mk5n`AI^`MDiy<RD&yDg3xWl6$-hrw(daYS-q>OD72Ut4hEmtl^e(TTQGZ5N}bSILc<1o2&?a6lj$hk3(`5dAWeh+-LwCyr&vRXCn5#!RK}O#79n3EO2h>qMx5'
     'ru2x*UrOrbSDva>09E(6YJn$62M~8xcgl)Kt5j5t>=d}_0iQb=-U-@2V<W&}&vhKOsEbk$zD64#AzD5=$1;!5IwalBoXc>x>l{(n^ZW>1b$`|C^0HB=A4l`ZeW5n0%#3G<o@lp&QJAqYIJjnR;J{UNcIV~_S*evmR~u~(-{@(oW%p&_fRKTS'
     'Ps~6fFQeF<?H|wddyp&63!g8E+qO4tCIjL0&<K3@z=fmhyM5EFOng>mrRPFcN9&2XG$gaZ9?0XI1wKs2F?-oHHJgt^aoXyTAW|VDjif54V%^p4CA1GwfJK{zLvys^u3;4m7BtB)Prpq_#c(on#o}ZDjj_q>O_D9ZD<DK|QiMz6u2Td6<n9ct'
     'd8fHVeOTJ6DABFgg*HsWrS{kg$^V)+dlgOwuh`74%r|Hwmb@x`BTe$?EhJTH+%Da<dZU0UoTkP@oDE1GrA{6}9A;<Jc-&L3+U-?zMnBFz2IG0iuO#4I2o)_`2w<XfaHee8<fT=t&T=)kmj%n`S5rEl?ETeLZ4IAt|G8WGv!VN3>eT0ibLte*'
     ')M0zeQhlxHeC{w_`P|n$_fi+*_0DO;dld}iw3qkY4?jM3)TpZw{O9ZrzJaDrr?I@xocad}n$Au7`=VLG8XX@k)Ha!10uxDAEAB`runjDnRg9Q#X?>`n)d4+Vnp-%rK9gt&7}|r@Q_)X@eOjzOnPb`FiLdE^VQiNdtPG3$Rcg*D%&d-9cOBYB'
     'gd809&-M@cdwKei*o)$4k>^~=(<hI_Gi<u}Zhv3<1zBgXj@(kUD(4Zre>i+fc6yWsm$NX`4kOU;XSFTxi}_~`zsOWDkvZXcmW|O;(9wmoq7a~HMVAn5t!*9W4s?}$di(sifF53HMM*KIwg0`hu+%&Id;R>aMj3l!gsHXv=FQt(Q_-AZOs-8j'
     'WVu;NtC5A5h~3(|DfIbD>d9N|*FBplh$MdF((%fMz5zz}gLJATrggFAV%x<`0~=)wX4fIkSeqn9?@-fdevCj<YHrtoz-*#fh4A=H?tHv}c)oFlm+-OVyV3`uze>$1W}WdW$b%a8z<sZn0Gb;}mRALtGXvc->r8SgIvTQ>#0mHFJ3Rzh*x@iw'
     'o(yt1#dYA-GU<FslQ6(EaA#Jg56`VOd(DopGh(9ol*Y9B+Ftg|01g|pI$&-IRL4{Haz5F!x?rwi!Zcv)vVnj1W)9K<qnHDTa!6f}UdJ8L`~GND-c>O<?~*ykll0k!V(>;potwSJ9tXJs<=MAe5LH%(U+rxw6;AJtIoqbI^ok-vcs*l!?niVF'
     'C9@OUDCF){8QQ-aO-%Bpy%-}wrU>|hz2t?1!Y9|KEZ(o{hDhB^rJ}RC=>4)jE!;5yR|tm%h&^Hy??7vz9(#cJK~6Jx$8yZYb54iw9y0vg8AET+0C)?jOJ=|{3{8&(2G9pV<UhX`4q}@z7vOqwKb`jF7I$dX?vP$_zH^I^W>#Dwl5F(GSr)wT'
     'd11Juv@%@E)8f+NyiW5LJT>`Un4P?GC&)eODdsA5o}sWjy~yO>t+$vFkdF9x7M~<ka%wgXj?R!#T1O{~SyA2gVpbG;+Ba?5>x6j39YGg^<CwP83e+l%);4})&M9GKxdVG(%z)d4BV`_pd7oxT4_ED0(_d}oTu{yp1(M66(`PrgBx3Bo=W9x~'
     'BvqZ+a*ufjssOl#KEEyZpm1e#)d}~})0ul)Qb`|CmbN{c!O*a&>3QnD*EWvQRzp&uTGR=K3lLhQ6>YmASRS5@=zNawGX`)x<_XzAqfRsT3>5@udn31vwy1k?@aOukHXSsIITitA5p@0oNpCo@R|a?z+r(_}&sviY1rmzLALe+RGz^SAmc)k>'
     'ulq_yMk#v><kFc|*Ffa7?ntPr*b(P3oZ#vKefp%`TV-$vd!#=-0w*&&2Uc(})9s2^@|e>fPP_w7X^h7_7-tabJ@4?tA%{iUIXr}L@`vZX*|gA~mKdF0G0xe<Lx<ZDicCybkASCyKgwJo1EcFuXB}u-5&$;2)h~bj&rYK$D?-v=7J~nDs9Wky'
     'cr1F`k9Eqq;G0}Zfyo)fDei44)_q!KoptRU8W2yMd6-I8P&Co*Ba?Nl<)+S5s1bJ6{n0qc-id5#sIiErvAyO-vY7s%HY3S}JSfk@Nr=ICPT){s-OY76|MLEt?^L^eIETr4QaF6Xc~g&P%oGn>;9Vg-i_@t1Ml$VjQQwN6j-<DnxYJX&>^~;T'
     'BEggPieW<Yx?%E#@{F6s4Bog1FGBB6^_nvLZnqV(ZcW^DRXJU(bJ1_@QOGlAf{$Ut<b7;GyWk?$&v<aw;cSj;p1}zbs*NokKr0IM+$w9W<vw(&!kU9yV|Aehbc&@lN^&?aj?2l}R*3EwGk1KW$J#vU>NoaMg@$@k4m;uMQmV$5S#o{m%*lb3'
     'y?HdL2=Neb=%crsZgzaYe-8WGJG*=T)WiK?f875=|B&DA?(Ovdc&2O04_*Iw_noAx_4jx9@9%ftO0{>}dp~T;<I(Z<TdDQk;r{P&<M7+<W4^9u5y{qbmksH(X_BAOB71_x8;dT;7o%$xT#V)_Ave_t*|zMv4sV&8Vd@X|f}fHms1;l-ItfSY'
     '6&Y=Fwnk!Qt<v3OFe3SOvX*w>u+oyBnl2UO$EHz`%K{~b)LJ}O626iu3j36-l;V@UZg7ZS@>IO7&?}$2xx&eAxnxV??^X5-Zjem#3&ct{jN%mY;SX<dA@2#_2B#IS?&hjI=?7MQa@pjH2dnHm>c43FM*Dwf&oX!eV?A(a*|W#0m>bCs@X0H&'
     'fLPIF*~8`Lw5q;Gj~^X@Rm@ZIPMw6SK^TXk!$AEa5om3>(}oUFpJ+zfQ1=g~ITJlucJSnsbL{fQkEW(Qk*n9vbM@L<4hRs}(bVbu@0=)h>*XWyiF9YEQb76T87`fLFr}Bztcq9Yv$*9;x@|DmYAi%aAC@E%eel>VAc76xXgVESC47HOo)f^&'
     'a$Ss^NN_Lbsxa<LdW#@c-I&zKNh8^LdRn+`0^S3Tg77`F_WB5}KFJ+yxq&_o<IC)ducmzD#4gCSq!}@d<6b~lDLOsfk~9<>iOC%pCKR2&!F`!V3R)_W9c`A6;pQ~6JfW*;ua$G?>G@4GX}w?!A(!VjFj)WG7N9LW;ttM&TFDVx>m`!w)3rQ`'
     'hU0J{oQoRuMaQh6Tb<&2_WE%D=!hwr>N_{g9wW^}-_baRRZg4}G-m8<k|j_;j9-l7KVO+hF4fVlM|)R4ZkH|7<EFW<_0a)fq%%NrJGV^;&S_Pj)Ulo`X58$d(o)!sm+-RRXdvMx45Hy9=i!M~IgJtH8iECu6Re0MjfZmkD;}0y>}sxaJ=JYW'
     'w^_+{V*3n<RQSW4V#j+=TP+1<L%-jCdrW-TswsI_k2bLpq31M8iLG!B|I+LK+N=5Xf5B`L4$t^Jp<Mgw%8jG`@ec=QG&t19Dgdxtnqw9Di-Y=x$5gK1uZnXl-Z@!_Yvl0qt=l%MZvXur6Otz2N3X}-SjVjvr;pu{(S5-M8TM+CR(I(I8BeCh'
     '3fL7+_NT)u%Q`m4Gfx)$scpG^q2yN8E+{T4`c>JDhzl#Fnf9`}EQIy!ocX+w6@Gf^#RI|Fd~j{psbCg~=s$<{u6cvPZw~kWg^6b|L#3Ltkv2`%GU6IMr$W+7@uq3b=$tHc0JVfkxaATUl_c^<n=KUcEv?o037;AJ@*c}~`1_<>U58Wi?EzN5'
     'oOA--y5SQy#_Etr;c6JQ5V6daaooXIy2;)~ImBU8u=n{k`;x@lT(dWnXO5`DzH5}Vu`5o|vVORk@U0K-5Fb440xQLM;74(9HN<*jt;*-yy*;=q@)CY`<hnc71Sfv&S!1cKoe3)|Y94bcGACLh%OG+uYnF=_V9@hNbD}ggYP5&S=+AmWJou5k'
     'y?|(t>T(<C-OiPh(3wF0VvVwms{L%)-87_`+{(^LIecv=x2KA5p->vn`5t5S+uy2x*yCqEO5a3rl;I2|8Zi)Pc#BHK)(PwM=v!;|oGb<X*}5b(cy-k)`Vw`X-lG>JFU4;;jm7qmrXo%#6n`LkE?w*^HQDi9D1F9tVdj8ev7LMG+;gtb6-EjU'
     'U6bjbh#JK<573Teh?Y36ZB6qmnN8-COxA1~3YqewZU?t5-~Hj~4-Hwf{KQL*zhJ3hPJQ09a5IPQ__B7eBVe#L(VW>3YvM_W5MdPrT_}8&CPUol4mo$!g~o;&SUX{jBs2Gzq1VxUQs<At3<CH=Ya#j|O!uer^s07lz955q&>&+kb?6h9NP|oH'
     '91VyxisvDBAy^h+)J*d<p^udh7koeXCrfOf2*p3`#v`EpUH!v_zWMzYz~Iw3)JuIi98}}Me$R$4Yt9#kKlq}zk!;WuUqNxpKl0KE-Z|IH7Oq@0pHC5ZG*8w#p9i15ewAE%b!Qod@c4hDK5p?AVu7y#WEsMX<d$K`@9u%G#PKAtgUFB{o;CZ!'
     '-Hyckme2Ntx;N*q>-u9u7*PTNrc*E%LQht@1p*0}|D4@<r@3W*U3ceKwLn82PbMyxPMW#X#!=COj}XVXUWbQ;tNr!qI$?}9@xr?C!QYv^Tb_(BO_g>J%$smZ-><_pb(XE>`W|j@8tU+h>y<>VN&qe+IV$#2G@X{GzaS@uVbNb%oP|Dxq#dE?'
     '&!i69(EMYW|N8P4N&lA)Sg+CkaCB^(;Q90M0iM}S&KmsgJ2nQSiWK(ucW5WwbM^0ip5%K#Q@fS(CB%!$ujSJLr*(V2$MHS$#e?|`gJnl^WpVCq&Wm-I;-?wr@8Q&v<PfJW?C>l1jlQ3Ah6tY9I`>=4yNa}ljkdUHCDn-ZCrLL=bnH^%&*qSw'
     '4RN%af*I|ueBw;9z_p4({j95h4&r%0d>7v{ly8|-<(95>o1z<Y*?Ozl<+9gq*<)GPg~FXq>(N5$cHJrLE-R##8b?mxCKciKo-aMyAK_Y{pE)YoYD)5}``<?KzKF4iEbhSh!XUlL!=-V-+c-6!yu&BLa&M#gB4KS>C*5c#nh|SDW_LAcM;M0Q'
     'lL%Y+;MaaiZ@>LC`6;b`sU=9v8r1ZZm7guvCYWOoU{ed2`4D0)|J)vu=Dm3~+VEWCEgG_xC-V1%bc2jmiUj5McwAfYY9DUCu6rw&b-jN2+gWm<8{akeO~r8L(|o?af`|=1GD+-ig(xx2<li&2^{0HQSHr}HC_zG|6@NW~0HbF=ybT96)P{jj'
     'aUP0O61IuV?y_i*BBfyt7p0tbKuGIC8{k70C=&Uyxocu!@>f=L<}uE|Ou`_Y&%h{!Zh}c7xsVgN`zfuh$m+f8Zy)_|*oPnR!%6MrPajTCzpj5cT@k3UFg5ohhk*feg`qs)uWZu(dVGT}P>}D1sIC0zXm{rbof5|Wsg6GDD-*eVgo_UjcVG9<'
     '_V?cYxKOE}4$Hj;3ve9i>3>h<GX5e5v8i!zq{=dgoG{sJVyd%i@GJg;p%OivR}fs(If2F>EaZs6q@fc>B`(w;6U{&){rA-Vcu1yNN<u3wedH7yD4=8s+xko?gxq9<C6lnG@qe02c2Dm#X}S1L>59j9ci2|OWiRbkNK58D`9xLU(2RD%Q7|9V'
     'f(hXj5PfP9*W@~w!NnY;{&nC$eXTfcK;sNe=X?2H7$)}N(}z#~?~FT54}^W=1_2>wRT+4l_Q}CoD`?0N{e>?keu%%k#}^nM_&bci>M!r{X~hTrz+yPWryi%XWI#Hvj{t6sKlJ#mY7v8JQrUk4n1BKk')),
    'frontend/src/pages/backtest/EmberBacktest.jsx': ('e11426e750b72896', False,
    ('c-o~{>u%e~75?w1I3Zdr8OWrRWV5L(Ifxw_$<~R1*sT!+fp;X1q*+lU!5PX{wF3GOeZoFTzcWKhq;Dx&z_2*CbNSA7CW>fMWT}y99O+^l<zgyzG!o;vk=jHji;*mjs!{m6zTJx={L#Pv^-uiK$)}@}FW0BnFS;*&>Grz4dfvZ$zyIpxn}Ezr'
     '(j+SulufYt`1<cX@+?iSLnpB^Dog3KL-@}-YevLUkVs=YYs4s#nkfh>%Ct|T72SvxskFnNDvjkWf3aLzY7Ls25;-xJ0(PvVC_=gfDJ_jr=~Oe_g_g+@bQ86dAVQMGI?mFGnnKZo9cxmWj-(i8=}$V`+f$1?D-3<XjA85+<Q4qw9n?!}8fQsX'
     '=nm;zjKPmK)y6Q4@Mp5QOm%br=gg?Fyt8ebVL6ql(a~I)s8r1pmsYavfyfD11K8a8UKj!T&~&$ZJJ;OkjQRfL^xfaiE-yOO_~PXF^5gkuj4eP%tB(%vYIFviw}UIO+J1ip=$$60=aXu9A=%xU>PC%ikZ2E@zzNPSuK#-Sm4@W$u}Jdk+9|K)'
     'VthUE4u}XA7nF*HWbaT0PI3ePxS0vqo<>D>qh&#JnHyebgJwyLnWBV4{p1|ee}MS17qHRO%n(c)!;e<9$O^e9Z!K1nG96pjO)?Q%cRmFvKcMv<!Sjq`Ii&UG028KI0o`iq*NgMdVJ-?S{UihD3zHRa_HZiAM<W-$Q#uIfk3aZ0Fd7Rpo`FF0'
     'obo~~g^_dvpU-X(HieZjD+@C6*3k2aHegstQx++mkA9b96EempsVS7yel;blVcX(CxDdJTf17tG{vOcqkoa>>!y!x{U9fuemSXB#ZNAOF)7!VaH#pea+`~qTrQBgNao{*CTAJ&Y<{gKShJfi*O;$J<Jc)u+db4+r|Bm<CTDrs0e`-HYl}zFe'
     'f<7<Jg;^z%*X*e?F_H;woUqOfaSC?x0magSQc>~!+zvrK48yzwu)g<ciL=4M_N>yUs?dDCLVhk+_hFYyS*(12Zs}cE&3%@*0@(8cYlCW~eHwdO3|S=>cVdaL7WL8+)0XNaoPX~)hrvu}6v7AIhA&JV*b{033gIZrlA!h`-!2dhkT#(SX~u21'
     'w%Rv=yiu{4_34*a9hxNa_F@L1=Y8tZW<yJnlsL156L~!kZsd6z<o@HCNT-<hWeqTx1Mg?gWN1Wz&<O3xU~^arLA0KPS>>+^rc9i}4zk?Z9xxBrD&BI$=ixfp3?jFF7;I{7BB#z_;1sWv9XK4#D#u}q6eQ+fD|A}g3by$X241h*{WA*PD7(E-'
     '|A6f<HOdNPpnXhvjEGT&DFFK>I&AY=!Zm37l?ZFf6ET)Eo5lLDSUzLRc^^LXKYao{2)Bk%GUqk^<<(w?7AoZ#{4i~pVypk-;9HhB-Zp_t2Al=%%=hWDMa92kvS35eA!EDQIq9@eF=t1Lm4-qqz`|2NihnNU0+U7_XGyt8b)U;?E`{+$X|nx^'
     'N)oHkLfrbj*Kcx^qTZwk0zNIEcvW)41-wEeYMOF#VJhfwyrvX-A(F(3F+u+W1Ia%1Uci-9DnCdyof(Y7pMUPSYTmDkx{Z=>Q5p#b5aP<&`Y+vXllXY1a!WfGaqKMrI=`h}H@~$G!A|f+#Hxg3ufd@#G_&yXOrbb(chnY&M^}|lue)70aVi!n'
     'Vf2=w@b~w}`#iZ{DqvyF>)7<^w;ovQECK3&TGuJ*ZLJT|=|UhaZxwXM!i2ePeuK0qjng74)3{HMoj#g2&QFok0Yi-WPL+TxfInt!vE3eafVT3_AXZC?(Y@^3mSNwP@NF2f`#87Z;G>B4dmbC9n5y(LgLAw=%+)!>lG+~KxguvR&n2&`f<4N+'
     '!B6d8Z|->2SXz5E=z{X7G=^JRP9L5dcr`2bj5_YU6VCiJ;c{eQCX?AVMH|5g#M_3|<48@^c#c4ARUw;u+9iR*dnXJs$PRb!@?qjo<mgHEo1JozQ>dXXLN47Q*>>E=Vut~{l5(D`$mL|sVNt^6Y^S~=QLr3nx?<NQzNB~MlyK4LlK=VR>E+kJ'
     'w)b|eSFgP!AKj&vw?T-^4zaezj$rM2ux@v@u8inL!Q2&1YZ{G6)}i~vPXdGcRe^nmJUc@ZV(TY=*}@%E)ud5T{DwiS=h+ekMA#8p=DO>duy3<DX=R2U!?>l=QnD_SR_brv@3xx51u8YH&Q1rvZlv{%;wB6KXSSK<OxU6Z(GuGrS>aJ8Hctf5'
     ')7iL+n^ttzoAsg<PCGy55(}X>_m&=a!IyUv`m2W%dL!v<4hN$htq1njX^XL+gvkcJHaa9*#M@rCix~^sVG!I|=(lXm>5EC;v(UgctPRvHxuIo#xPxU7*?osW<q2(^;3l{%NVvd#|Kd{kgej_{6<J7~mPyj2?iRLQzw0mV=4)Nw{r)@l$@Is@'
     'TDLBhe(T0rMPoBEwx9OW!fytg6N@r^>{;RQH-!Vlj44DcAzYdA?bAJD#7xD2n66XW!<UmYIn_wumITt@F)}W$UP?^c7Z3==8EALM_T32!H+SmKct@DXbZTbXetodJ_cO`in*Z0$Sk;FK*P}S#k20k7MHBmn>hG~F3zff$d{<2$WA}(7j8^*$'
     'c9YV;y=mY!l+p~>?xA;O&EXMW<cDk4a)bPZQa1G7p?7mIcwo}Xd=Id)#{2;@`>s**YQA;UaQ~0It=Bxw`l97wRS|~EsA6?TAbxK7KjmT1eLx0&uc_Si4o_ZrkS9~R%W@F0hcx2r`Ez<V%9fJri&&zXbEw^ajp?_Z3e8Mu_Xt=$!)zC;xLR=3'
     'aiI!v|F5IVdG&eXo@Ce=`6ldY90VFvuWSuCoB-%%(2J>bl6iGwcD|D=^z2<|h~5dpu=J&d8ujbtiGA8+YVL{AN-3<y*pAWeoip@yY47ovvq1y!{sUb`{m=')),
    'frontend/src/pages/backtest/dteLots.js': ('515a0e3b9c96e37a', False,
    ('c-m!CTW;Gh5d8NkwnC7SsUyj5`iKqJKx+3ZZh+SPN?eDQsD~|)0!bw?90UF80g3`SP;QcwbV)y2G=Ly3m&@6i(JBZaQBoK#;y|k?s94H%Fk{ieaBYIv@N;RjKi7>Qzz4j+cnFUVP+->Uz-`71<QmMf;xP~}?6mwhO=xw(CY*HI9t9&eMJD5*'
     'Y9Y7+#aXPIz(fqTku6~mWqIYp7^^fZxvR-V3W-#}Z@5~5Hi{XZE)fagGG-Y$)FkIc?8DRVANas<bT<4l{WNWd?RQ}-Z0+)7JUBji{hmT8Z;)!n6$hpvH*m|4jI0gF1kSd?QSe<8wA?gf`{pk-$XkIe3l0$zP-|`>jFf)E^4T^+lcwhv<LT(z'
     '`Pedf8=kiIOrDtpPd|Ub>c8x|3-ekmAWwx<JZ|v2N-6_MEh3Xk0Tol458US&)rBFN!m0rfNuiBX(}UHzi<z%Rp^-$x{XKXd^%buQ7I6}EgR}`=6H~e>azk8*eh*oc5rX)JLhpk^-QkvqY7hL987vCEU+E)q6~Cf(?RQW%?PJ)n+sp9ybaHg%'
     '_g&yh4uYI^9bBFODXHao`MEA<T#@p!HK7y4A2E|5{vAOd_Gj%0bvM`Ut+=U`u(!L7_0E|MLmXIZ$48td#3E6W?nV5SfLS;^w2P1RQ=H{#iI;574l>Tcv!h<G2cDeGd1O53KR@q)sEfjqv(jFmwk^qBdehySr;)*hL-H4VsnG{tqX0r!6K0O>'
     'RyLz>yo+a)qA3+23s-S{uv)Cq?#G9N)!wAVgs!juHOO`I3ocTVA?eL_E^|RVz+ZF68OP)goj^!$')),
    'frontend/src/pages/backtest/emberConfig.js': ('55349d6d3b98e406', False,
    ('c-pO7>vG#hmj3UjXtSINm@p72TgiqhkIENm;$7SFM&9+L6b%KDO%V|YZ~#!UMrPI2KEqVaqipTpoj1vo?Dw71jSEF7NzJC5642<&x!?M5Ys*aYEG=z1*(&n!)*?E$#nxFgz9?-`ZrS;n&0l2cG(Hc1DjsZY;h*{WZ-2!<v;XG#{`aGU(RP3P'
     'oBp6b@Z-VzmtQ@3{4ZThcrp6Vf$8jXlTOd<PvSDpQgbjgSJqx6*CtzVpy-*iY<WH_O_o{{l_oM}Jh!{%?W=?LKYWhQQ93b4HZAPO&kIa4<;<E%bZz1iuUDztj<Ah^OCF6&V?Qq9+!moZ#GYkzmROTbO<~J2PR|Q7wRTd-KGQ6p_v9&Grr3Tw'
     'ix-6sBr(>;srmP%U0MO+MK)hVxi#M}(?SL~t-$dMoTLPKxqtBNKVH8-GMGn*IHMW^2&65k9W543I**msBLI=wJX~CxtGJxW>SZc;PC=I>E6p@c5<4MW0oRUn-B_74{|UH7aZ;G8nH54^n@Ju|%Wg<uo)JlI#eK76Vsi{6wlINb&i+uojq|K1'
     'Y~iOymo}$lbj<~EtqGsylVWHlwixH}nN>+4XwMyHkeZJ@1N7cSc{D#-&gW5n%?S&>AAt4|=Y$U)#Pda#m*xg6T&88uOy}hr$iuZfz02dVH7m;M+;qZl3;)L81tz3rv2_ubTT|Jqvs-VJXIEh4wT<$_X}xyq%tj!Vg4&!uDeaqOQoaEHdjzkr'
     'FH8G6D>>L$K9Ru!D<43{xD>k;<vRDDnwtm4Sf%RFbPk{Zg^2J-MDu#Y;WA%Z9=0rO<GsuwAkFt>p0++mi^l6b%Tvg7J%V!~Ct%B<-{aG$i2q_o`1<uu;~n3(@eXuG9Ge46fC(t8{~#|f-|w4${9U#)5!r5HXwCJ)PIgVhHh{jljV7Fc!~eXD'
     'Z8?f@;C9cwWJ_$`55MO5%ZYsJhmS##GFyxmV|;uJSj#9s$7FdQ^f3^p6VQv3-28FmruV~ddnS*Ii_rqY5BRtPmf-lfoMQ>3R0)u^U*~Z;5`|KNv_?o09=lkUqr^^2K_H0=QtUj963}Pxc-ZfQNP<vjururr@HUS=0)_%y;1a-4B=Lf#bR>w9'
     '&ecdEQ&tckl^f{XQxk+?cmeHt`g;@Hm|~V)4NWkW_lqJdvbha{3wfO$Uz~K!s=G^dzA+a=qnZ!JgsK3<Bs#MR&Kq(YNM{<&#mLnbt!=k@W;WDEa~UN|OWQXzGn+sQ6cDi_U_I2Uv^l>2#pW4@VXFIPZX?*jAj#76o*oJC9Bv0h?E+xo3(mpL'
     'J@b*OvGS;{eFPak3Ua#sFg=`3TYHqU@Sq;(WGT2YopxmX4LnH(A`CD#G{?ssa;I~cc20WcxFgS)dUDb@<7ofw(f%KCNR|ejbq(!wd*<-NTYNq4h*@;*<#REA+>d`wb~l-Vqx~1}Umd=sDL95m+`y@oiG|c0LH)2a%}Tye#l+;PJA%<I=o1YE'
     '(3F`BDm>m8S3a&J2dI#FG_ezXg<FKkag;XNEyQ5Y44V6!GYgrpAv^*dDF)QPa$)UhVd0xQ6dA?90Sj}`4^8KR+KMmX=08UB1rh8Ip*GMHg$v+a(Rhpa(T-%zP1TEn6f-D~y1d728iXL#G`0!-%(0wy5OlZ^ssGyj_3z+2bZtNl?Yt+p6#jHc'
     'OC>rW5rrJdH${{O+|UX@Y#<lC#u?6XayMP6t{5hVsMN#mh5z@#?yq-rB1AF+j-Vta(3%+wKYA@L$ukrFI5Y%xf<a4rATd$JTNfEkvm}8#Q!jKoC{P^I?1*|S;;%YN+1-Sa5X*7=7EW$_4XN$EM~dXz-l;)p%cBdt$mVa%zeeej4xcgN{{xys'
     '^YefG&rZM3AhCuAV^7@J4hZ2S@(yx{jd42PpiI*Z662=h3y6Mk5ih!)9!jOAq7EfwEh;I8bAp<PR%Wo2S>lHQWnv?-`_Mk_oMv88K#yWMo&i@#%`W~p$@N5nnus}{RGQ^=Dmu$9vEB0|N-t>2rqkOJQQD8CJS<@FJ2pJW@k4mKo#A%JkpgzH'
     '*EUru3R${lO>XI=Sn3V-lX^&4y?OCAs+Kdasx(8D<#GAJdNkiKb`6UKlZ)VkLL%DOQ!^q#m5ZfBWL=y@?~c{Ub!c8qeTs4WBo8R~m-U?8s7?<%o5}To1}#qSqK=RAi1Ir=^I_p1UPKAPc4imLbXhF%1_I1%v@p?mL?j7$opnfTWM+|y1;hGl'
     '3;x1DpDk%t5i2E$>Kv>qr05FBh*07ic4B4(vn;Y^5E9Q!5l^hctOD7GqRL1-^P%()+<fONn9gNc=Llwz#c64li=NLUt|pXus0wtU!eLyYOZaIPehcvHU}}UcFyT>vbbp^=Z85WxuMo0TGQf|8fCx7rM)@q8TnjZ9QLNr!1GVSTg(Y;Uy)v`-'
     'eD=>ktU<g}kcE;}|Gry_mrUTuBXbV^Pw0qiBgw3>M}r8!6MVEP0x&WY!6y>fXlcG5a9M#5;5N{YrU>B7w|%25E7pOkQwhTHrdAlfx{n%ACD&~~juhUO(Aw1Wza0*~6}sW+@splAR0uTJ@T4YMO_*D{^gZ*^I!roX1PjMOfRw;$9Fcdwi|D*~'
     'ViI3M4wEaYp=hdxJSDzGIc)|}-VjdsjHOb{q2x1i)}_=gI)8p8Uk4%L3xqe@;SOKF%dX6vCR-F$O?7HSdsX-=A@@4WQIV`*Dy&*Ck(l{y#5?8)IuTVD%UsiZ-LANj!i5VPn3Ys<lG=JEIm|W&;^G+1R`#abbahom*1(n`V(70F*F*gX=O8)T'
     'pcPIz%4nUyxp60DRjNQmLVj*VR&`@ckAEYiE?2B<&(IkY??d@PMk-(*3&fr?(<r~w1U1QzF<}(wUIiX=)*hU>?>SV7TMA)j{NfG6BDeE+Irn^-E@4`nW2Xvhj2BaF)x2)TzcRBe{Ok0W7`+k`#5WUs6sw&_>A97lBtCjAGzhmVDm<y!tFS5o'
     'Yc92Y$T>@I<d6`pDXhw2CJHKt)xqKp>)KFDG6zp;;dDVxx`upz$46zy9eyRa^7rJnRCu3ri$Zn9K!ilz%x9vs0u0QIe0b+1<QvHj@G#ivduMS+aL|VO7a(o;pN0)>f$B>g68VscpH+HM!Kqx_27D|Tuq5(Cz}%O#fgUCP?b$+H-j(6FYKo`}'
     'M3nn2q|g?8=D8^nA|f_c=OhL}sxO0ZTL-?C*?_p;m&6nC__jpiEp9gtZWeAdjVlUjwOVTmIQH-<iJZ<AN*i)dN<E;Blwvy1Qcs3?#F(*A7BXEGqpHM#&db(GR!DdUK;<izQTCZc31vYzTV-eERpv;N#B*+;$!`-kh*L{veYr{b9OY2_GLIQI'
     '#A$6=M4{im;UBojZ(2DkSj%XPYdxS*dcAQQt|Q^*K)UAy`I4E$vb>_lbM=F1oY%6#=-BPiM6HSifJD|rVjsKuvl&A<(o|?1-irpbb`uio8#NJWLeePLRq6K7=KxhM704736nT2<)LrU(gU2c+uM}r3<+%uG^HGiL_?OQ*a%V~9aOb|Gdal+~'
     'AL$E?KI$8;m46&TBu!YB$VuH<1BpSz!oL-N*3f-Peqe;|EhUAf&NiyM7gwEtfp3zfQU4TGmB6EVO`IDZ42F+|)<dzbPqa$f`R=>nn>VU0%#YXXkBdQ$=#$PwmfQ%|%Wf>M%AdiY-c7WWv9dTWe-klIGDgMC*!GT7>tbzXiZw)~Wypp1nDW|{'
     'lUT}Xrl=y%I=_}`-Ogp@(8DA#SDFff>~Kj4S2x(;TOscY@VXK5zL?RUxj>3WK1058rXfYNShxb+SZ0Ca6PpYT<O}0@1OhY)Ue!I@bNO7?zWkSsQE^?wt}9)B%y<LM+bDkKhqo>U*`bHn@o^(^CSEyBy`!t^&lYro5m2$y{e^@~Zm3)LxsbY^'
     '-Y8k!3*Ax8(I>wJFkiX28!{riUR4t2p7<j3!K?k(FIfq0mxjY>5|wYFMG$E1zX+8H2t+?T`+@UyA%+u3T;Q$*rXj1`=6Aot(}j8X^r_iUxb{c0hF`FTKJA&YEPpr+IcPq8GWryZtJ#xyI)xIn<{!akr{}@=7^j_>y}h-oE*b6$7;fgK?-e*q'
     'uXXoJcVB?lzTO8+L&jM|?BQF<?t;s%*)uwPER#>n&>wS2SUR09_U2{Cdv}>@ULE<e<TO6tt;2BMTdB$8H8Af`p_ftuU#qjt<3jZLoT)VnEXyQ;R#F_K?A@y*MQ>}75>1zkDtJHUE=A>jMuY0Qct>KVmD#HDQn_~t{T;$|nU2L#w=US2ugtr0'
     'si=e;^B$$XU~JPobmL~Viv`s8KvzvE*D6%Hncwab+wq9K@IE&0>I$9m)C=OCdHC=We3^!<G2(UY_LN+duQ0~=df8xMH^jp{0Q)J$9efQ$U@0Gp@t%<13^z+1EM6rjkmo)DT;c!RG9)+S-3P0+d)m0zujxujR3RVlRWu_go5=~Le(^=s$FMJA'
     'pcg4amT~<CF>~Nuj%cOAUxxdux^a}}v6gQOi80luxy}GnTDoR@oWsmBfW&^jQ($E0W8Whn_xB^YzYon9TkB{ZCX<brK72T)hK(EeDv4zfwr|9ob_7=ioo;-w^Jr8cI`*SVj1RLIQC=?n5YVg{%vY5@N>x!wfX$k{6D%IU+fo>*BZvy&vCa{e'
     '2*jTk5_m&PrQV?(3S26rTE`S;{~^zo3u2h79cl46$oE1eJca4>(M=xu^G5MxWggvZX7=h7(uK8+$zo}MG*!QH@YHVt$BW3$t*WyW^>!)Rl65n0q%~MaLUf(w<HNM(6n(&&=~vb3hI2X%?+uc$%w98Xc@Y&h=yt=OvKUDz!0Cp$T_n-i23tK7'
     '9RI0z@<sO%9y<ctqXFH-X1fEgSK1T{$4#SS=Zo_CF1Pg1=|7~!JBz1YwxFAhAvM~@#8VT<mSJMk^K#bpdV6{R$88uaJ-X2eZG@XBuENvZ3PAcy3US*T_B3pJ>W#%XtV=5*6vo|;uN6cd-85&e)+-=ICFyZVVd1@yRwSB7)inw^%1z+b^_SIW'
     'vYuB#GS;av;{DFyRE#~yaa?U%Ur&nV`+Da@F8yzRFL><nrg8exW34tIT-i07{(~1|CFJ(ycP$gta=oLUrotcv`S{{QxQ0Q;EmD~`>Uyd7luZMApYJ<-6g+5$UYPc~H5q)tqrFNxgn~CwIYTIwWe~-2*eouXEyE#Sd%-Kx^{(#U<=^eT`O*yR'
     'S6_GWjik7d<Obd<N~p*a1bEx*7En^S6k76T$_NdBB+9f?3{h)%OAA;J&wjGwGK4PC-~*E8JtNt6vvRt84D!uS1TUDV3z{XzGVy_@|M)vb=Br9fB-QAwPMexgQ>%!sT?dkBbQhgU)xE0z`4TtGkrd1*lD-nYGJzCFtBP(ckr0c6TD9tTdlDxX'
     '%^8hqZ@n3Ex)rn-3b;De@V)MDT7#%nsBPV(AnoCft|GjmBr(Tr!O(0}(*`yHXzlE(mr4|^(M{En+UWWfiQK5%RWR*`Pj1@;Nx(r5tV3$hFcF=#UM&TH0n2V3v1s;n1eSN6lQx<bt@lg*x`xQxx0=B(-img^4n^$FvztW%r6|Nzs$x!gwHpIw'
     'S!_3KL(pOVs8y3yeW5R#Ke{2Nr@d-w(U^)!ilf?A*m*sWss$f&`uzI75(kgR%vG<JBoSe0iG(fjyCHECKihCHRjNbW;B5pIsFaKX41nW4$W8lc*QKSWTBmhJf>IJ`&5@$(ZP3cseMtw1zYt&QaAb$SNOAH`-SL1{7ToXDHNS^#CM7mhgnczt'
     'OHeF|7A=0b=_GS{4=-BNTHH_})TBttO>*@`pj}yc)h;3rwSA~ng^kWw2Lvg-C2w2rHERqrywX09o{PE_FHfM;>f%&&&{fY&EuX&L#)^PS4&-!GdCc$FsCKFSsf%Iom-WVVO-aPRt_E@c%91zdX~r|4p3^*u((zV(<#pM0F3T-u)f4RjQ~i|q'
     'GG;$W5ivw&Tv6Rr`Rb~>oOcx~FA+UgdY!{H>9whP6jkaIAK5)edIxJ<IdJ-zRh4Z^tF-o>06uM>hP1%76~k7H+`2{YY3HD?G*mZkRXXgOv<1f0$u75G*b@5Izz=UnFTQ*APFnMP``3CGPrHKEC>hlqd+n(ArE6qvN4;7Pxoig=mv_brJ?H!z'
     '4aHJnS+nuS9hXP~wkjEuKE=9?<e$s{%>Vv3SSEYk)5&u?UZzw6F3KcZD^Ds*c~{);>roFqTM#ynlO+Ty0JL3xs?z$gygK&lKnok-$JWj$p2$Z<_r#f4AmX?Pz?sW2sH)j427*PuhE>~$o|w7z;$nl5I~CfwE<;}j6F1kbi4u_Ad+au4*O-$<'
     'jGah)t&pF1z0uziY*pDXWa%q*<>olA`hi51ENWY%qZP6kT0zyG47$2mhMS%CUXGb)Jsel*Rp;lw{;iQ>EPh2s_p8|_p0S|StExk_KW$1Ci#Kg9_spP+i1u#%AsQI%ngvXGF_Y(pUM*Z2NoJgSVp0IAj9%)ri<6dm(3@|XY=T=Bse9_#sGi=9'
     '!;P1leyK5z*k{Y;>P5NR>ZO<10Cw?XEcQ{F^qwzc7IgTF2`wtTkIBxfESVaqE|ysqZfZ1s_Q(CBdpPKN09#B7C=?eKLDH%Ie1zP(Abq5LoD|{k&}f)*+VdqEWHG!3*Pr(A0vrNbvbHy)luO-jXo51+X7y%)k*OQTUA<2WiR7nBNhO+Fe+shn'
     '6Xc`&Xe$m`@(LtxzA=|We9Y43@Cv-UF*XOFr=3SP<*H-mOPqBk_azyxai^ymUi-u7FB^ybIJp`0wpT;^-CjM~T0gM7?+Ce$s<wAqmRgVRP)XG7hjDQbLojUM!T@HTZvSdz(>bna?At)yNpfctEf#DK3&uU8Zt12j%3kj39C)gs_gb5j^70;i'
     'yi`@}Jy`kby8CgLbMK5#wH-ljq?}(rTMx*kKC1oBjn<mFd3BEL?UE8DadPe(TN^(zDz4{e0JmLlXM-qf><*~Sl{BfD1X?KwAXU-|^GW)MKC$iN6Wi`SHG15-GzVLu{b<KQDJ4T^6p*HOI#OhTF+U!h@JS1xw-1&ko%YdsEmTSEUPv5iO%ye^'
     '`(D)#OMZy!Vz9+(<Gnu#Xy$(GbadCbJ(ueE8wv?j<u?L$zAND|BX3ezDJk6m@PhtQk<%MR%C?7j4LA;`M6iyL=0JIi6b$x;b#(D5_;K=Ox58jgQ0NAGPtA{?%%?})yUE=!>vIst*Fqfm`xI8J63@HmxZ!_w!ZZHOUe`RhaWJy9+D2g4pOMz3'
     '%Id;F$NFSV-vl*M-A;Xhkz$M0CP8?9{UK5iMA`)o{va*zm&CQ4x-f68!r9%tt9F6?(!Nd%8N8?{)$P_NcWg|W+_$fz>K&_p;7=OvS*^dq!{Yw~x#6Hs')),
    'frontend/uitest/test_ui_ember.py': ('5c8b96ee37827ea1', False,
    ('c-p;v-FDkZlIFdhA{#x`0$dbCQa`roX79?9+@)z*@>p_p*Rt3gkOW1PK!7GdQEHX;^qH%f+u1p1USRhb_RQ_ho79tRd=Z)WAt6fk_E~qANM<H7BO~KKBNLWoZKQsZ_U1v)pY;8iJH1oC{Po||@%y*OAA9e5&3f}?y-{x{`|@aOcjuMUqN>B*'
     '_YGwoqrFvA$HO2E;z+%#Df*j^ef8EGT%%Vt^{)Jy@}i;g)NCH9c*ON_IP_;!5c-L-&Ev<8>ibDB^i`0$8y|fyRQ*}JNc>q%z5R4@dZ|XUI7<C!SmRDU9v_^lZEqTE_swv#cut=@-sibL_g!@!`8@DdOy%jA8eEO@r>Q0)Ks3}7Z|HB$r}R0y'
     '_EW%mF&zid?It}*y(b$s2BPt4&}la4b`srgkAmBDKJ$C@oe)@4e?JfJ7>tAY)tmq$Ebcn4x*U6{>3#@^qBvFQjK)>|jX%3n3-3+^QB5VW;EDbKPf?-<@x%uLCWOf(rLMPvs707kiJzt+PtM=K_aM4T)FMd7ir2Fzb95*E?8@&AMpq2h%qMWE'
     'S2JaXA)%ppSb2n|9WNr4jJ>JP4=v)^kk+fzZLc54*EQ8k<`bG%@E6~4H%^0VUm2nji~!IH%?(Sj7zd%RE(TsWRRN7L^=Tp)7Q})QTJalyh*j~_G@kKF1Svx!w1mc*G|)aJa-u)<9M!dUU+y#;Xfk7{Hw3YQ$#G0;5ycBsx*Hpc{tbp1S*hRr'
     'Mjf8CM_!otDw<9h+WtHUhureR50~GapM5yE{I2b~+nN;A^e!F8(T<u2Objc$)Y;lf#xX(v?)>!V_#?5%OkI3;etFTBf-d#kIsES9`TOJc_S8$q+iAQ#AVQt^UDW~IAGJrqFPeD(k#JUb!y@(#CXA$?k~lKo<HUTM5eni-_RBZll9<3xvtM`F'
     '18FeH8qH^681&tlPt25Ljpy@VxWSY-^im(~m9D|>8uu{t!_<>Tm=pD4+I*m&Qjy+GL2^=jL7$<2=1u%$>J9vj4Fbu<qizt<GN*Q(FsDm~!7QSNw)yS#6MWje-iRox*K-^vgOvyn)HG9GqCTlF{`YI5md_rEyxn?JpeELLN#?kQ{d-#G7!2bV'
     'kCq9g=k;ltyMwVuoSK-=-Xtbun(j^ED4zAgIJ)YI@OY|Ee=;yVWN=fNW@11~wAlOj>Fn(I<8$FG^jVY$=<MwHkIS7sv(M-%h<taL`ZT*VLn^-Wl!qS4)~Pp3{GM*po6N)X>5gaqG+w~~7ZSJx>c#UHKkJhuo9VJ3{?XyPKYbxVRrQ&$?x88C'
     '9{RjE`occvX%Hqvs?#2rBg5svhY!8)NZ5P{;cs{ec#!nY%r?(EE@`1znn2UopWMs$ADmj&`9{`EZ7a*n&T`zzH8HPEE9ggQ(!QL{NnZH30WC&+%|D%u_o__@bVW-(($B`Ps}%N_(4_T*^1T^pV4|0#mX*!?0ckKIQHGo~iK$wU3b-P(CAvNf'
     'M(G`C+lV-8kZxQYxo0QuE`R79AACIhp?7rf!$pnO!u@!Bc>eJS77|HrE;&2D?7crfyZr9-2b#hAj>RBY-5O>?&2>v!pTGDd(o)-|^0x;^=Ajx%txxX9Ll^44H|+DWQBR>a=?`foipVcvqxi!e_APY7dV?N@w1u4Xqnm)H=w8vd7FSvhG?8xU'
     'Z1g_Q141DUM~gx02?`QfCLalUMPU#P!uik_u{X2Lz^1zNOsCbQ9y>EdysKugE-D(SU_^B=gs5J?=&En^w~Y<9WJFuJ@?ksRhhEZRt=vo8eh>|9+iEmlx^?<rgG|yoA(M6X`NvBFff~`w@i;3Er_<<euo9-aW$bXdV8@0MB7u9;F<)r<L;u#c'
     'v{I*L->OCzQ^<-i4bxotFeNNn64CG#!%2mV7x}kD76V4t0R7n3_Q7--1_KWka<cvVIKCp=>5$C>pmO_=O_wy;e(w#=FUk$9nghs;nq)pp?14j!dKO2-Y9o(C1pUAw5uJAG-3{WbU;gc{^#2M5YpF}J1He-XmJjm<8Ho$uCkya$JfBJ31;`sl'
     'vvjl}{PRcQoa3{L<3I5a8q~I?-aH{Vm6ei281fggOQpb@S_ElTn@K#2$jl|QemMBZi`cO~m{ymj)ury~5<Su9dwEJt=c(1*I6gbVgZH}o77au$!O_Xt@6q<+6n{_7jtE%#?qs8*-Jj0CKmM4vIzB&=1{e?ZmmexB0R$?gPid0%4=7JS1%=5~'
     '_VlnpV&<3-d2sQE<0G?f-LElh7Vt%|$e=nlbrY<f*C(!Ixd_ekhFfHAh1k+;#1jj8$u*hjV9<??jiEnM-q`nsHo0dY38Do@SX2!Dp{q-Ye}C0BO{4|>4b`{p+;+4<O6`Vlv3M(LsD}Yn_U2QYoSB*$l3_S(=#ggd4GDfKBHW1W>we@9yU}oJ'
     'jILq52$lM6o1V|Xh#>!K@Fj?dsgrC@cs%>D<75v6Xk}ekU^RlMW67gE|8^S8?s{=#by?LAL~YZph=nsN>qHu>tO50fex+k>&2VMyLw^KeO<tF66XKTfcI`L?Z2wm6u}HawNFk(L`F4XCOOLswhK|dOOQOul=QV|P2Zc@f;VH|bBLA+!m~%Sy'
     'MH1PNvdAHUxvlEb*d{aG;A~{wPakqr+1!*Crm1*jtsHFOqM`tBx;aWn_>%MCT|tQz3`Uz51trkMtHz_$7fY-zEj2(WEb^#CzrZK}6&&Fko2%?uM?+T#kK5JVm(85G3|?z$LL`PzN1GoQjN@S7+uR+EZTbkJ)ZV3~YS!yi+9-8H5TUu?B}254'
     'o4^|*@po!zc>L2Nqx&^|IHl*XW{>t%1h@`XDK%V-@5=Lp?CoIWZn<IKOUNEfQhy5N(A=-r>qJP!&bMCG)GJ55P<u4YUfn4W;h82v`_=B=<IgqffRFH58rTDT@tn*EJTxa>i)RyimmX?V4^nK_*rhIaUhmNoHJ9d-b$bsX-lB0{DEB3#{RjQ4'
     '`M_oXp{T~ciygZ!0f75*&spu7=#4NH2GbgJG59ohx?B))JOW`mc5qwM(!~vu82x%=K~aYytEdM=5_*wUG0VJ~c?TA#bXA7sb9$$FjwV1KrOK;WoB%w#Pm;!?|C-bY{bDsf7et!yMgYNG?d95J=a4|1&WMEC9{UZc{?)IctM+F|ZvU1ZCmGka'
     'NK{qM>MfN!ZW^av*waImpdbYT+lugN7m&)4E_)aZQhS9BNGh~RD+IS~pc|Ck7B&ZewDE_r7hL=8Q5e$#fYNCV;?byGBGVnH7PDY&tgJ|)HvW**=q15bdqP-j;71U(C-@|Q+mj%&CrebnTT@JyJG=XkXtY3Wk&*^ktNeU7>BnK4<ngAMcRBtx'
     '&o%{ro1z3ZAMORr);D+G^uHNC++$J?_x9%D@n%hJemLHAI+%L*!E)z>&Y6vwty{w+ji+tHBPkXp<)6*6v@<4RrUkV2A)9t}MofQg{#!GI)dro_$nZ&}g77IN!SEJHEv*sCfMER8_%#f=wNIS?x(-Tap|#CoX&f)w7DsJDe`ty3i)`w`0UGxT'
     'z(O*%=|86+Yo9iQs3&a*aU7TcwqKA{BMu|enV0%kcRfsqWRFi?C}F9_(YYSN1Nv(k*Wl-lf~#IkcHIo5Dqu}#@zu;vlHQ=NO9oyv@I&)kTU%^{8ct!xSn3X1=>9=ZE*P-@$)I3tpoHAucPAe&E}dMx=$Rr$Z|jM*t0vffWU}qbdAC<F(0&vX'
     'OTWuVDSR*DCi|AnI1j729K-GLp2sqtR%g!Gq$heb3Tza_TwVOxwH<ft-#P~1b`{<=#@Rle`Cbx7W&M!t1*|-1;FhOWz$%JEaujB%*x;pAkVmB_y{*t*GTB#_L0S(3Hs0<nUv`8@MOyE`=p3){;e3@Th^oLJJr?Cu+o-?HiZC*s0PhJHS#vg}'
     'sp{3fDG{riikc)>U%Vi74d<svcBh}955z>+@p2x39sVkOOyvDgWX^kwyd%PchPAkE7+<zYFnAG_+2)Ccw8p4Fds!c9&WN+5ntqygRsr=gr1|wgG6MWlE7BlfL)<ruO}E$8)-nN82n#&6k5@xb24y4<AjoGvqHDyHX%MQNhC1>G*ah1+QGs)g'
     'Pu*L|l#G>hM8NOSbmD2@hd=RpBQHtm=S%%F3F8HpiNvh6@Me?wl-4du5F9D=uv)XDYe-Ad^kyik>!QKfA6$df0)+gi5)?NKX8yp?;M?=d?@%}jW(l<?l!U}RP#jdtF-*fJ77g4>u7fGlC!VdpZtc|Za8{GXC~q`c^{jk+NBvF*m}uRt*I!~D'
     '#70!(jZzXC>C_CQtbRzVLn?rXv&YIbuhJf8685GkKx@3p3q|h^<|&yRJpN9rvB$hc0&6<+CqNCJAq|$zCa?3DIbb_WVIU|Q2UlZ+AQ?Gf$a@tiM@XTEjXfU0z_Zf;2~Q1l+#8`h2z!j@ci4B!ipW~Jx}v#D<7VFW%FB8Ho^Bz#daxr3h*+NN'
     'E+ademmd#%$>+H@^LwVno<;}FRAfieBZ~$8qb3zpgtX+P3No<7vlI%0-JK8{>qmIGHU6c&nPSP?q~Wax@I&wP<P0G~>-hb_%k5_UzwS-c|M}nQmw);XT9se^`acN&_<eCo>_nfJ9~x2+#Rszq6WSJ&m6RO=32(z|{323163W6aCaud4_)5@S'
     'oHkzRuZQ!L=>k7bfBBdHxr;A^M#dk$@0?oN^eE^i5qMgMrFFKeAoCk9_jmX98~a#idzXNB>C4tmL%uZk_lgBhDK?df3tC~Gm^!(*ENhg`(vBgEP6VmMg0<LuZSEZ%AJ&`AeH#7nnAUfFZ4i+Foll5-df1$7Tk?z;?%WIzYvbGkcw3F;R=sIK'
     'U~7TVw%&gF!7_#}S==dn(SS_ESNps5`l^9i{#Ue*8!vghBy2Z!UgKLjZ8u+P7|3p3>72grFuDt7HFZM8H)NYOUhnA|QPFL9p-^Wx>USn6Be6!f2i$rZh3%W%Y<|UK)AIJXg3RVuPfp02^n<H;JWsGW8@4qEfSbG_ac*L4PLzzio0vp!Xv#?Y'
     'i6zixmiW(qZ`Rd(3PRkQ@M1=!aMEC4dgX%Nbr223Oy$5;P@@Tw-{42IvQUpU=u-!dR<*W#snoTZGG?2L7}i-)z?S63SS3||pP|SSr!(ss@?#OOhHA3>fPB$EsJw@+q1PDi7W*ndJv9A%BJ-%3PW2)|6g8#2UZ`SgTC$y{5og1hw;09?$ljfo'
     '4SA-#Tt-jA9D!+o$&dm_=Tp?Yet3A$;((Q?oes#Qy(S7FrmP`qM=WG%!En~8cj4Md6pLt+{L_)8)cxj%gNqCHGvjORV7@yzIo*7qx^(cM?$O(Wg@_{BBRA<DrWLw(IxV7iaxn2Y3J_VgEDppWXlQ!05Lq9E^JJ_y8MT=!ZE`c0H$;p_lMWmc'
     '*PaHp_#P8K9mm7A_50&XTH}5^yem3HpGhv2b0*x6@=2hN({$R}-p+QZTKCwTdbmf&4_4N-e6VHgwUN`|4(F3;Vq+}F^`il)ServqC_(xQCIKLdjwRyM#9ZxrOK%WuU6McpfqMCV(l)xc9t0b_&$a|S{e%*?KTA>vyx?Y?ci(0!t^tEee)BM~'
     'XVif=B!kzuspB}cr&oq9Mstz_ybLX~4!q}<cNr({#JeUhV3yciwX#W^1&prTWH9r|eCILXCz|c9pJH;1_0uCusK}inTp%Fy5ZG$t8{ov24pgsY*<|35Z~8mcab0&94_F_#gpk?Yg&&fTk7oyAh*m_B2z1bg{-IuMI$f6-2Roxa`tT9mdy5bt'
     'siwm)psqer7v#i|c{4_MHbBzEAA=!b|69^~zxj>&mG2Hn5`bzpJ0OECnqo}M*xkg$(E^~2<`FBL7s|eM)IG~OJM>e9;OVU^d+f)d5Affp=^HMemdhP=7x>{2wGXyWuqW}vx2HV&O^@s+%uhz&?3%6L#HKkN#*^use6ox5E~F<M7iQRqtn)uf'
     'FoPCwYEY1RS5VW8Az+J2$UfAB=_VmU!X#yO>yCqbri=Fnr>9@D7FFmc`;O$*2c9%ghmHup;~*TK5ho>j$`M*eZbU_36xD9G)ehQ6C0NN4m=Il~f;ST0aiC}g9lqm^=!pxY!>Qk@Mq>pd>*g=H4FuwpcjIn+@wqmM>)7B*;Fcjxkc02kHkhe_'
     'Hydsoes}WWLL-i`b`K3oULI;;GOb18<}kP^;BSZyw*UN*oIRQ<Eguyoq<Xgl7rvoAtU`?APU9(u`G!~67r?;lIpEDkCP4rmKd=hgSMU`>fE}$T@xD)ZC;HD(KZ@rwmBJ25;OL6S%dW75n3V4g#*$GeiHkBOk4WuhlXMV=^GP9Jao`gNtHqcY'
     'TLFwb|8o=|u9<Si=VasX{PffNv(hqlHW%I<IFXYN@CDIeeBO~IPmGBfUO&wy|0vRgv$eMRcUymVfBn#<QUB4AE>d*y9<oz5Ez<Q!c7$9HKV6o9T~B07Akf6Hfn6@-X|5Jy(yOIFL6^xR^wRe<i(v*u#qiMK>5!T;M{0^1;E91Na!y1seh+xY'
     'nP?V5(rpWb#7ICmILp-`t<-{M3S-i<@yxc0Afsj1a-PV#db!isNMtkQ8GR-`AQ|}7ugm(R2l#AfrAsy$9_<pf6+NtnG7KWW+~v%7lX>5sSwAM<!Vp&4QX&(;anv&=E?gKyBvCcPdDMTOguD(r0f!qS)?9^=YtpF2)fg<B*~q$O)4<){CSNh?'
     'MA!ujNjh(7*OBMyv^Vd$hlkDX_J~L!CKLRs)q2q({W5B`1R&C~@-tz&>UJ8kn&qV<Yicll9&i>{5RS%P(k?7V0qB0m&0upkX}rSI0>)zmRfS$?mhy^aFcH7^`gc9z1E0uYo~AJ(I53^sw5kJAasg^s7DA_(#1PAI)K~v20Y_rDj5Z9;WV!}6'
     'u`B&sZ;*<8=yIqI986w`^EUxZhdsy~X2a3$*VLlj*u~!OxZSA3>xTR$kB2aGZDHH)#t++;H$-5qrbD7dZ()!kbENM^{-TF`LlEIj;4hG-Nrw9Zf`=^j1+ft6coMkuWBeed_+O|S?0;AXN#Je&Ar7xe8dzc%PZ30?&becT)s(xmUOk$IM^;2n'
     'TlDs;y4ek<2L5ao&p5o&HAQiR6s#+st1vHF8(9=-Z#*X6AU2y>RO<~9JPy(xiPm5WCkSL4UJxp%LqKzq`V*ThOfQ_ej6P_!d;a#Y>AbNDTSq`&>;HksbiNZgOy=mowLeYeNJZZ#7VwK+#VY6og#D`${8t+O`+}P$aFVa<JP=P*PWO@KHC3!w'
     'ZPVyF)aRRQktKc7wqCs0PVN%wcpC;y#7S^^jmSKik)II4mFFI1x9F35dUA+8Tn_N3^Q3Kke{gzoL=WDOSRCrS+<DLw8s@)+Wz7f1;TvQjW^!Q7(DxQEtJM-d;YhN6s>Nw|61=$26I&&o`#_jkSDV9i6{oRn{Osw>2Q#s;DrZ8rf4yDEAl7un'
     'bK~>?VboTU2%aep|9t%ZP<`KkSQd$6oaM$|y_ji|iP?omghjvdhV`tWHioBHTH;{0D`D?>Sl2Pf`s=MaLQKO37wprot)03FwCI@EkoU@A-wu&Hgp99Y!*NRU%ajPKwhqTUF&^xQC>`4Y1SzfG(0K9)jz#f;!Fd5ys{6}<lu|B?>X77qWFvfH'
     'l@4lcBgfftIu?I+^A&s^!r_!;ONkvv_rzI}`5O{Ug@FJhyZB>swr;cjWpaZJd>ls8=Nk~)ke#l0%IDSwV~>0>#lsge3yZ`4mO<e>v1j1}1WD*KVXQ}<*cR@UY_IzVM-qxfP8SxM0ZBsNpW1FSLv^JgsV#D=f<&A3qMk6-nHJewqF)hOI1}>p'
     'bV>YmOaQi<1&#6!N*fHs<jBgTK1UUuZr@Ae2hHK+wj#HS9unkGt)S~lrzvT0P1Ki)J0|i=zD6Oag`PSl1l*OJuml?h*z@OF89}#jc;7&0rj(!66J!UIc?LlanH;$i_e@9ZF18A10NH(ffB}q1pSFV~9-v)SIp=`DpJe{gs=zbhNs_*UPVbPD'
     'L!LT$=y{6y%uS|YK!E>9Qn8z7>K8}^@Rhs*c?6b!VlM^KXSA3k`a6wQp)ZWjB{~;o#st2P;BhoB_)Q6!q8w34a9}5dX>R@UPyYcYf=Dtesx24%^3VT@qOD@tx66&bkpgGcu=_PqcKBE&?^?@|ssKkW=VX-)6;2CsUIVc(XCcY)HGN`n17|j~'
     'DWtS$ywo~{p=;2KT?-=ldiPn@CcD6;UM)$h=Sa6D8CZPOK+|is^JR5Sb}_cNtQB{SNFynCT+dR0k+LlV$bO(MQ$L%L3iHx=kT7e!*<eiW9zA3KIQ-U8X5an42qFIXGhx2`Fo`NMBBpj@Wi{Z=m%xKf$r9{p!orj~GFxjF&WSW$lL70v>7<88'
     'okuNqGUyUypnw)@*`Cg|pCze#5d_QqL#9MI+e{j^iaK2KsBL=GPO<%R5Qar@Yc>MVA#6TvZ`;>6U{S+%O5Lq5CBA+px~S3L2LEm1)XZnzFF~Fkin04aGdDXrUF_I7y6v~BSW^&^_cp_Z1-&kw)<UT=S##G;OWnw{^hOyl<OXC=5_6YwTap-A'
     'I5u@Ixm)rR^K|5hH<=39)`1YchEx|lCTY<eQ6g?PwJ>K<Efv_wexVkmO}AB~d+R5~_RTIfuV|VM62lt?Vmqqgv6|Ebk)T~e54-0IiLwl1c6uO)Y-20&0oBmETX00nP41#WkCaMw1`ogUdVc1Upwh<fjjSTh54ux-mSBql3Trug%c{#ie+z%N'
     'cJT*p*H*po4=MwSf(+$H_Z0KAHk1p8a}JZvh(c+$E#1hfB;~|Z>~O_^<QXkr&x0l1c)9;lpeSy0o}V5W>sn4>m9Zh`u%<cX_j!YX&n^e^i5q(Jhy;Uw>ksCvq9l(`4m{PAH@iyO9cybVinkJ4@P2%2l{b?|REZPYTZG0qydnF9GmYBs4?d_>'
     '^Ik3Qtku+V!@P;qy-@%C?ELcG`KPm^nmYc|;pwNN<GhX4E$%bn=vMCh7ixGX)4J4QDJ!o@5E4M7msrIMhOqo=xerj(r`aQ8wk=6hkD0#5lJ9zP^52g691u%=b$+H!E-wh)4<{dgP)7$$0(|J=<P2XwemXtAz?Z}G3!G%jk4ShaAIHmO_Q?A4'
     '{rKVUECG})>G$eqF{m|}J2@l_UEZ7Q`C6BUTgUI;ZPj;ok<WzS(#rhUzXFC<14qp2R-?|@$t|_NS6B0hPi2neI7v-4sSI~9u>N!9e4W_F)(-AhK%NNcFmCOLrUKTbW7A+q+0wyM3ok8*GB0(OvKi2%!;wa|)UGiva+P}IC(nJ28&L<=De{17'
     'nk)4rNGM=pym)f3XQlk;@>u=nzf1PK4UY*~Lk>)_HjcG5I7w`ubCa6<*XmZl2+=D+$7(pS01c}M?j>6}8mbhr5u_+l|6g{Hj%4f-I97I*1NbE|musvnJu<-bp`Cp>P1D>H^weYvB^_fB$aaqT1~<MwZ$t3&Io_J?n5{NKX%Ms1%hyy8oHiJc'
     'mbAc;W+U1H8*U+bx5d%Af{&i9wRMrkQ}vCGK+DAo2#>QzjJ3!g;w^WHP#1Z<k{1f>qic&EYb9SvItid@?rC_Kh~WvaPbnkQ664+#B|Axv@)~!vQ!jR8K;{Nt%E2q^?<qNe0dz02J4NL35DcIRLfrc|h3~3A<5Px}(6hsjRn3uISlOs>P<l1O'
     '&b+{W7Kh4RHtdUW;gY?W^$Bi_3JX(UFwG?-B)QL?gaT{^t8JZ+Mg{7K8hp^BA-&ZyY*+SM&6dv_r^(|qA03B%L!9uA{8IS}!6Bh7YUm&YPV6w@@RTuv$Y7olM<|-yvVq(pY58`3mx%P{W1iui4waY#q%@_h58b)(ZuC*VLd7FWkNl~uH6~Ue'
     '6fIo-Bi<b0(c?e}(z)aYArflr2TZx`B$sId8u~;&l)jQj)&kenjNrOo`}tJ^WTf`7H_kRvKy;>8uiTOkY~jldHirG|_5pLm>dg|D;Fmb_*kF_GD3E`I3_PMJv)YpD(`k`W*>%1~y6|G##gLPAaCW5D;9dRk`1lW}KdAE$mnY|E7wYZ#r{8~f'
     '$yhVA1<X-T;92EedAtK6pxdRxE-Cg73o`dHZCHFlOW=Bo=DyRaTWjXFgD7drk$N(8(^=5x$Tdd<#+<xviD;uHuBx|isIb-4g7WQM=E;g9s|Bk*^`z>66fh7OW)5W*u}O43{2dv(zPl=Bt?ZaQUssVi+uX9!N?Z}NMP%Xbi|>6hl2hu@zx9wC'
     'Tay#ryzzna+A}6;LtJbEiE_g&Qdvv%$^sHP)PS7hn9OvT`B|)%VT1958>*%{S->*8ah#aBW`TBjZ}>Ko$b39Fmg^u;E-~F8>D>fLfOr`wi|-vXnZTpq)*ou?k=7wB1A<P7K$flb1I2;BJcmt(|I!(si^Q?bEYe+&(>{j?_}EittFgushM|Vm'
     'o$M$Jn{(DXAuXvYA2~+-y;axApF2prd?++FspUQ0l{T4{Dif(}7Aq@`qmvlJ-bogaPB;~;Ez$bI!IY!pcL$$NFE6UBVyuuC-Pxtcg3X`+|CT<mVU8Fe@RnJhGM*V7Vbb5JU6DQa1o7we&gvFJFb|BJeH^Z9?9}<>Zymcr#eD$2{VU1R12&V)'
     'azG|3<h!rora^HQkTC??F)??ZvCT-J)eKm*N5FAPdpfWyIFckg6|(PA8CFLi;*L+QK&8m-7L~a#oQqChYB-fbpOsBHAI6gNp?nmmD6A@<;9MDc0-y8%J}hS`bafRY`;>EO+gZ@89IF;SLFlaX<O&z;TQ%L?h@ArNMfLA=N-y`0eD2I(&BL!r'
     'o_3v#Nr1uuT(B@qIMibah-)MZ2Iq5IIqcP29ZdLgkI1*=a3MBkHUNY~*LNZ~m0mg=V_{dV-UI;L8(Q#gf~8GixrC^Y%Obj;+W|fJfv{^ImldW~mH#4vrAiM*63yC@r2ZGO0y=}G;QjIzKyf!H9d^<n4gEj2H*u^R$tEtGO9z=(gJng^O|38P'
     '%2~5+FA+qLDL^1L>Nq#g1+u?_0*5iYRDl9VL?)MZxT(lpj8EdjD%Li+mVIGVL$F}Q@O@9BaZI#WeqJk4H=-Fu=jx?m4lRZ*K(E@jErc;}DFJGlg=mJEYmN^cFnZcXe?`v%n@dr76Wb_=t4^zlP%Ph9v9j++VsDF&Id%(v5o=-H-eiQxRWp_t'
     '@Yxm#u%qvQDc>B)hU^<iTNWjYu^(x=PCY!hAoI)TdP%TQG7e2D8?$W8a#*Z%HIlwJl%rp;Uf9SqaTf9>u@nWn3U%7n#&;90fw>dPRZh5!gz&S#Np<5|0GXz&yM8q^lt7eNcp9pf;wy$=IJ57;Ul32{0*}wL6x@%c2v(f{{Lg=HsvZ8UXSJF<'
     'GxykR31+FPk~$0|jDo8<2@I$=hEbw@o!0BJ%fP2vO)8JUqnvgWnw|utU<gR8LE}|+M60FvKF$2zC++i@JJhiE?UNGF4xuNvsp5EOL?1<yly9NoBaaxDB-m&~UpYu01~<N|j>uNVb}XlmV2$5qM^*6+j)7}E!wD*Q9PHJ$*f!>H(+zwA6XbD='
     'QJ%yHqm^w#T$z>m-=Z_0;IYbB5c3ZR|8@#5f2gM^5%yuYbb-vX^CU8K9bSBIRc1&qmXaGC+_s0I%Mn99K_S;Q3}WD=ZOzls)+^pm1zhVn!Mea@wdS5%&GDLg#1&#(72Kfb&{_Gx&7*_M1EJX;qc7-X6TQ%saRy4aC_V)o8s5ol7V*fn_69ED'
     '%*MFulsb|lNJS5cmj4<lc*%{~{5?LqB=7m~{OsriF0=aZn^OWB*U)9V?-3W&yQRH#Y??oc>OH7R9l6eS@oTcjoNc``FvaaUwsf=$`r-WKjLe?5Kd2v$4?bq$6v2+3D|?oRH0n5n&VDx+6>F1POgoN|uvKU7hMUF#)FoMXMmhj@3{-7(d>PwW'
     'WAHE=Rhm5_y#^r}QTCUIbBj@gzkME3xmWR+C74PeO>jSS-`6x(|3>BK3>x+NH&wYfuS#iUl`Q!DJfj_sa%nvxOE}@ERTRr@WMJNzKO!-ihu4eV6RpWuZsU7Y?pE!V6>_SIo;XS$*=l>-OUF~S@?|2~&(j0?Rp><L!jxSb-9gE@F??j)yQdtx'
     'r`@?Hy||~GHfN0uvImEQ(elV$ANR!|0_@eoiS-_zI^BEVNtYb+HcVOe%;oCK)LHe+^POmI);{Px|Ap8?2sU)p3$>f=RjpdBZ1G|lO8q<fwsJ2l8=_TvPD^e-xt^s9--|hXh0t6ri^OIDC3t}4V?b;=;RcQ@Fd%6p1;7d<_H=R@?9SuU<ICeE'
     '%6D}hxEuhiU>uw?gPQute4Kj?USEXVBlYV=nstHvC%NyFqcd4D@1rU8#hzDk0e6ei>A4Qg9(!Nes{~*aKW6%h@+vj`d=e>GYo#XHl?tWjAX-NR&Cn{^_;78Y*I+-JdxQb=o6M@Ncy+;8UwH!c7*O}&0tW2Z8(PN1Mh0-VN}mm6p(<6`6RUL|'
     'k#WtTS}~BnexY{0exZ&qQ&Q{N!9v&-aZE(Tn@bDz4}7z5P_aNHE<z+|AYG)i8hV8%q?fSmu~N0{moAF~#!iB3DCF>-r0tnk1@MLhDczicVnQk6N_<hgu3cJeh=9VH7X8$9>q{lG>NrhG>ys?`3#pvx&a<%@`TdwwNIB#f<X3s_ECukmUz5IF'
     'K?O_B38WJ)(h7z?v<+X_W;suqFUOzf0q)73&u;Jz54cSsvIh&+N;U17W6QQaFZiqMups6x?$ISgV0PMg^E4LU3@a%@db7AC^hJbQOjyha({8HfkM7>j_@kQ6kA2O*&N_+lNPvV7<@WFR=D(H^9_*gy<km0qFIj&n`ONHIOll><i_9xgP?eKl'
     '^NUCjOZ$kNsU`-}&~RFlDnj@g>Z{y-sSv1ZWZ;Z<KUY0m;~P58dYLJA5j{&xR%XUCl-;L|@vj!MI{(zR_9hB<VkvzIkm8G`$oya@Rk2~<Kmupi0?`+~nMq&9WCUtW$6+kF=L(cZU7KEumtFA<JJb<h9>lvP$gmAq=2>!W&^JuL?+-*C^PSY{'
     'mw*0O+%T0lSHJwr|H|%_;^Y*w>yB3R8}++9275jd>Dg775^J%FTVB?<Ij?mDbWsX=E=&^WV-e4#^<2$s*V!)TIbGt#J#d1EXxR(O-dMy~;Wxb~lK^PqZV5w^@w{u9&MWrPo<5GT5}CDjPFa`!je`4MmHG3<(s5Z$OM;lro6v6?$~Nr^COO;#'
     '9ZZMUl0_pVCnJ?bS-p==M-_Qhu6=)+<jVn3+F6td2JzoTaSkG3pHDtd31oh#B#Ep1Vt#RzRrV&9oC$8S?MKp-11T4{kLLeV=5YDWNJ$iiFUjYavr!eU>@g<zLxr#M4@(nWGBM1fMp8d5c%K=yIT#LMx8O#QpYffnSVrW}43Me%(s)j;-R%`l'
     'aVk~M6BEkmhM}v};G`8x$rx*OWqu`G77H$RluZW`f;>&W%M@IHMa=b6++WJ+SV72Y7ku~8+?PYQ6+JwGfG_XxIX=%`aR|A=b~$MHD93T8L&k6U16Ah?ck8)of8snKLxIBPvMsf8aF4T1!(oqKy#SA8AzwM7#p29^^pdwj;2@95KQVI6!#-|R'
     'OMQIJw0CsA%9?mnLx&kNc=#E~3B12<<!~aZjn1zNDIhpofabUc)ZihTO`)T#j1LL&J7Ic(&VgxGv{+4rsmM<y(y4OinQya%RUtLJ$cqn$n}iX*iB_CMs2(=%<!yVQ#PDuKlf5bCq!cXrfF07JMiM$$OTCS~C7JhB!02KD#b-U|B!fA``$eMq'
     'DPem7`GK=_fFnO4y<!iW3qqb71YxVIrK)!C%Ch!xxn0Ntw5^6qhDEc+F$%LOz-2qn56m2kLRQUZgCMHoLS$@{iRlZ4B;j?M7LuPk_D>zHiOc6#e|r4zYN4ulYPIwP822X@AZvspA4cw2#9rV&h#y&Y_OX8w0VA;S8C)FCG+XPBC1C@C!q$JU'
     'CRQy^d)<!w-d?^rHYf>>%rfS#C2vPox|@Zk2Nj8X%g^Z$6;cr|PAj8Vs3MQ1qHZ}|@{28J%}|B&z&u<r{LPwMw(d9trg&%f&9c<n%%9->Puz%zsDwY{pf~3FlwHf9RN5!Ql^yYnWyW5@<llZY=T~Ru_eG?lZA+g7!2xM~WWc07kRgPt5M}q4'
     '{Yp-!MwSUGOD}RsedAA+^(|K{@#-3pasKXI4LQTh94o>@*EYW`rzrmo#mHlp$E&56udFvdG$)~WclG@)kC-5wO_?!eSY}FQd<or4PB`;AA(v1h1y8VTVS#c(K=X3pUX;PgTYGXI1%SfZo6AYHoAmAe!CKGk><+Km8|D7jCS>D1wk(^AiP`A('
     'G61J8;&8NyR^&Z_Qt+N5j|f}g+Df8fqI#TQw+pza$*5nX{^3w^$^@|rHhD(gY~|_-29<L!pJgVjTmX~lfdSMnwSKYw8kk31QSZhJLhQEX_joURr}eG+tF8LZs&~2%@3gtg_mJaiPo7t?nw}HqHSxVkFTO6^#jUeHa0-_54EP<9Lo+PyYkDZ-'
     'eCA7T&T`_9K02Od1qVZ&rzW?<Q0LztU-CUMUzyK?)0zq2ZBcegAGvO(d@)OQQ;c}`1*EMAr}Z0pX2y883l6GVC0gPnZ1@|<Jz2KtR=EAOWm1i?i>wiqFO9~RzUk+YfO~34oTEXZ2ic#cLPx%i44HR-ZYEhm5>y?Is6`T~16SgWEWuz*Dux{a'
     'ehJ=PqE(O|jzkjWS!$knp*1pM{5<LCjb?e`E9@rAhGL#IRHaUz!OVYLbAwf`)t62oFEes>6Pa!CwOhT?3xRJM97ggbdc^#czks3m@&$eC{Vo@qyZuR6z1KI|*IPT*!<szbz2?^*7A~apa1LkXQP=uP+sCYoil?ndC@s+EfV_}|LgAI=**VwD'
     'nbW6w%*NsBDVo(uh}E!btrs<a`%9@R7v?!Q-W4<zTnu0gEpW%WRe4j|W+lmCH_zz^d5NN}>+@p^edvxTz#JPTcV8m9L1JF=&c1lYkc=|x%NPq+?IrpGzx?=JMu2>=+Q47hgI(wcBriy=0<=QDsE;q)k{4WvMV$Z68|=I;)yq#^y`mzPnRtO0'
     'PnkOh%fk7oWRNe|Ui*75;+M93#r9h0RRm4H^6sfuD|+o&S_<X}G2euYJQ%CDqLxJ|uU^Ue$oY`f;w-1@u~e={j)?H^w|Y+|V-#FGPCz<(JJ%HRCD=<{>8oRx4&6v<eDPVn2YUV4oIMy(z)vAxT_Y;{y`0a!A`nN`{o+AQZ*feDZ)|L3p{`o_'
     'y|LMu!_`Zb?+jyuvTJfYE9JYUbq-{MMldls)@?OOH|VtXx_WixE5j>as}!t66Y##{0S<%f8>&lqldG4V@=6?jx?C!;s_!?hyxe%xS$~PL^~5@vTuwl4Zq(VAm!zVImqOP`h8=HW{Z5fIktmLMI6Gb3n!|H0#4$p`k1X{(tqwHEH7qO3%x`00'
     '%S*1gPV&=C`PJFgH)dNa5Q+uor}^F4ytx-Jr{eAwj<4da#BxJ30)2>}BH4;xz->uvR-Q$As<?I&xJ|fSJCW<P@kPLu$OcFO7-53wv|e?Wh$RbfjQIM=EyBW<#=xpHT~;wAMZqFR6ohC2n)|aQyuL?vo|N)rA5W{<KJt=rKPJ7kt#4|tPO#xy'
     '?0>Z#>f{<+<GH@QmA?gIhc5%nu191mNGxQw=Z*H9@sjy|^rY<GTbA9Ag@r4bWLJ(2eT8MTyse%cyk4onwDRPk;vFbI=ZB1bUa?t!)|aMmI?+1rYViehWrIWErS%Yr=9r5Xk_k>#>1+eZzlWunMFF$y!~Od5MPmh;HiLn#pHI*IQi*wu%a74L'
     'zu#qxWfi|g#i2=gNrGLf`(hzJkt@Kjb7`r2T=*;R>d+A$!kljGIPzi_{*}GRMMh5U61>npwHr$<>bU2Nih4aPe6Pp0YOjaP)?QCv?<!Y-ZTw%K{%IT')),
    'frontend/uitest/test_ui_ember_panel.py': ('399a4a3c21bbb659', False,
    ('c-qx{>vG#jmgavxMOOCi2yl@wNlCuY!=6ytRF`^WNg=7Kx|il~KmwG|0s$BRO>-ngbj&kM#5~LH-+hyQl0DzaOk8-8?W&&LSVy&pOCs}}lPAwTv!#@c+|TmyA{hJgiJy)WH}XR#S&6^>^*_Ym{SSl7@$tCZ?!Ihy+8tqCziS=rzp{HG@|R+O'
     'FN8IC|91Ryrzr+rkOy%jj%`7I^IKnB`FS2hH<?J>8^0+6_4J*a-A-aR_4YE6<*A$dH!H#83ODj}t40`Pc_!kSpcbB=HHDiA*PGK@G;;ANT~IG#k@+dT&PC_opxqRmPP@%*_FuO}^4SsA33c>?JG}#@3`$SbkS25;yK(8ep_ruclDqrir<2ob'
     'F-zkp_am>#fL{)dPQ`OK37${mXcpY?D14u}pZu|YNVvPyoH}Z`OLrxHJbyoU!{0NGgtQxFOFyOG)E9F?PAn2(Wz#fB^6WV`8tW#`{4bg9G_L&glkcgXlQ_*mmH^aQM#3U2fD<8MH$@iH3+i+w(nTbew?Rm=Fm=O31k^n7Bc~zg-^HJ=e>^|C'
     'IJ*9^?>NsVL>od<B&+;3j`qbO0C}G8V2oj_mEFcP`tkYcyTRoM58^0Xi78D+GYmfY%{cUkhGv4A{Ap9o<A_Edg1GPcGj7IHOvITif>6!Qs3D0hgE?b5jgytR{!11|<~q*IRqC6oY%xjFc<N_agC=fHo#nS-FcJFo1>H8(8%;Cw=J<3lxNeH`'
     'p9hysaY2+BG{x1A=hs(F@yp3Oy18Kf{i!LYxBm353F4YT-6V0;%sYme$6@ROGh))KQ}Km=zY|gX(d~)BLAzV+GmRHC0lMq4x<ij|FNOG~J{vzdOmER=3RrRG_|d0;INQ1Lb4&6|NozJ0x~1J1e_RB9PG4XZT0c1jK&ghy7GLx4cRaHx7FK3N'
     'fyU$}788FK(+WTnHQdzAr?)LP46}wBGKi+(!t)jOsrB|!17SC|fHdrl2;gBVs8^9fjBIHnf*HMw;vDZ4mLu`KzG~0_VEDP4-O+L*?A`gqBRc-%oSwWLoLvoul3s`YCqI-U@m*g?mPisGhQZX2GJi~5pZm_>?E2*Tbnu>jubf5V(KBoAekRVy'
     'v;OPXubTo3WsEgJROw%*3*T-WU!I>`)37u{U|r`gaS&PN#tYKOo%_YTJIU~CjmI-u<m0hTt6w^fv>SiCqCP51=$_>G+a~^uX~j0h>GcIMau`R%(!93y&pUUeudaZ}XObqlCmsc_80kFUDWT+>2C*q*D-BG;I7ytbDrkyH7(}4ty>J|d`?hR{'
     '7y?+6OlPu_GFgNnQ6ye?=9*@Rq_m7;5?ZWOl9cGn`rz#3`1;QxBi`^ur`_vxrFb*|91ng0?qI2n?^s6d8_^lM859QbWtLGpC5*G27}8VPi{#}ro+sd)rq*<k?|YeeU7(xC@f{6k<+kYmUKs31<`Y%i#IlzB++y69q(WShvOOZj+d)r|qPkE&'
     '^fDhVojZRuB4R&c9y3xS)NknD;M(({-ArG#hcsWGgMxrdtRJ6fICI0yF9ytsxu{<Q^%YNt5YM0U(o^%ustmWp7t=c<lOZEXUqrzyU-iULV@P~P2EmI~r_<`}U(*yEbmfR(Vx}?86bscGzrJq2?sYq8%*ue;GG~@8US4<hd+kGNLBmp;gqkq<'
     'm|bCMP>1svpUR7)i@~MTU1ij81PZL^3iCpgQs3V*ojXigrffvSq1JR|Ni?A@<i!AgJKbLAP}+<O2uDM^L|pxxM)E)7_L@FwLK83OPIX8uNMCvGs#oE3wVt9p4FDcN&=h82=w`_VGBmq%r@>NvR{%g~t8q@fC62i!>9xQAq7CcH^FNOR>brY*'
     '*exCqPbd87Mb~M+GEZ|iy}`=s9v<u;I<F3zg2dx^vch2dy@Qt$^x8QyVN5nsR&d0<NN(K>Xq=so&j!DYN$Opm46fwHgpieC7C@)@^u$n8%*k7x8RDD61F4!-Ug~KhA@G`~?a2w~Lc);PxZz8zn+%PwP8pUzLHTQN7@%!DPN-*hK~h0H3;xYV'
     'FOciJn(3k^UL0caVJ6XB^2}=rT@H?ax*EJAxKn>dmMhUizPlcbum1Vuf&eS!QRvTTd4Cpd`4l)LrbuS3woJvAf&LXLfTrljldJ3V%Rl#&DD8>=c29Ei@n6wW31&@17T(QrjC*m`6Z>Qu5vIUN32DgOCrQTLR3I!zQQBeGr-JQ6B_x#Q+QN=T'
     '_Q#>`gz=5_$E))*7-BR)Fk3-h<}_cd@-kA;V1)C@U;JtAK&=fFb6EP3<`wJ8RswuTrrywlpdF1^{^G$s%UxFdJwY$we)OO!EvY;qskN)+**3`q{IN;;LL<WngB9z*Ld>kvV0Fl%w1%YbJRdCGY6TIAmsY+?{62|@MW`O*?;o#-G}EQmXLErr'
     '-6UV6{+JdpeZr=M5>@(=O;%-L5MexOW;d=*{>Olf+xO>e+#a0`PMhNG(IvpMl*MbojcSUQ-L|bwV$2fD+OhxHpDrNA#&ZqtkPIBR1&1N<`o;`yv7s=+dpFI4Y3QqF=6zq0Ya|=T=a=t^t&V;k0H(_Uba=f>Z9TTgwwsT7pMorygqtJdZ418G'
     '?k026@Ga9_*{pH(%gOcIAE6qhQe=c>5|D(ABT1`CsWVsxFdoz^h#T~uxWodw-36{CQ;KAiet2!<70pv*p3$Xh=O#rnrHlx~h@jI?->W-l8~NBcJ{g?8g9abc3q|{*=`>zMIWA903gK6oNQ(%tCZya+DB-b2V&gf<AMwBclVzB&+SECumQ8P-'
     'DXKW1+;Bn5!X7n#M?NKa+HT$ZCd=p({l&tj_2ok9lb(T&)N37=b2q)iZywBj<xfv<V=~T+vB8R|arx6Jra$!^SYKq>TB-anv8;b;1wAJ215@(>^m_os9x4Q~AExAXdk@6&^n(BT>4S#hf%qaNgC=_@r|%(O##$>p=%35Z!y;Rd$Kt_>cB32r'
     'f#~z_s{6rt(SGP2HV<DPJai6w?al*4P}}}6dC-In$h@Ml9@Ys=$eh@QbYxd9$@jVu%OJmH#6!}K5Fo+yE`u6wqRkY)A@L~!1&avoWTzt%GRl_$Zt`1KMN^hUw|MzR2M5T1CzFmWSCV9LNL?>YTUX2oJwI)no}d4-auBRxMt-^aNXfT*p=`tn'
     'IE*xa7f%;+l8Vm9g`cjj{E(z%oF0XtMPHH~pM>tzxAx33+G~ovJ=-2RG?ZugY!y54Y)0$tg6!)kCmE7b*AsZ2KM>bqUfzZQy}6{GVJ#B=7<=@F6bJcgRsn&z7=%9GlQ$BF;V*$lRQx@WKJrt(vC)N-EV5f`kA3_-vXH*2m+z_R@40!UH^2dh'
     '(o%$BZk=qBWA7Q^U6Ai1q2TYvG3VD1(Qi4tlslw$=HxnLa3U=dy9aIi4Ws|vM`y{vJv@l-)@aGI97GHM4aaoQ-1_LG!Od+>c%=I3d(n0d@%cvwCWZJ%dczkjys*VT`~$)BUB55({`S}ZwO6HH$&o##N^X|}fjMZ2-Ugv}79*_VWHC9X5vDwH'
     'pvJCAb%{RpyN@BFE$H&tiJNBrF{#7cB6_`59+!8OuW03y!kW<+S7c+^1b3%XgKqAI;U-`{X>NEynYEXbawZ>{<d7G9+T+puHMSuXcxDU(bkJxU95Km`8LcM9Xzw=gJU`lF+ErniZX=ailRS6<+GLUEaE~))AsFRwCdi($hOF{gXHVkKBU{1!'
     '(Yf_`Hvdr^>|@r-F#!~Ye2<_&3VyRpYa1-B0J3th05P3=bLP%{vPZ-tL74hbN$8F4VW2b`o<9>=MAi>ECkQw&ko_~l!R|3m)a)8^=ax(^9oVJy0UT*Ab!bvWYef=FVVXGNh|J+IR1HYDv15t|jH{k28P+R&&b^F;)o1d=C&V3M881Rl(7a_C'
     'b?pF5O<TlqI8LV^!#{;lwE=-&zD^v(E-fHtZ~G>O>wf2ZK}uGjiU5+Qkmci8n^4>eRzI!b#7S<PPl3Ngm}QKI4K)Tmre!*=y|O$ahJ`D#sCjz&`(08WcKOZH4e~Jwn=w=*&56}HY*${BXYP`?f#{`$K@hU|B2Sf3LNKUbiyUeAXYwBCJ~~Ns'
     'Bdf!0f`~s~gr`B8>~H_^SNgAv@2h*oJBXoJ&z{AaU1mh6t5au8t7=>XNI7z4%w;v=j39?tbLMwMeM{YB+J@aS2Qz1x2Dv|mT(Q`u_7?Lbvto^+X6+fld-dbV#l--|Ezbc#^KNi_^wa6}`0D!d=z8#nKaby@pB<n4;c94L8nGvr^*e358qQ=5'
     '&QX&jfeDn7o@YI7b<o~cX^1v|Yt|CSlq^jR4OPVl_yTP>Sf-G)ZPTSDyESPtEB2Mi&T+}U4oM=ikovrC)jIAMT`EWtjtAfPrW3LQpPP=Q>5Tt2O~RsoFP}Yoo~_8rnLpR@PBKwVl$0#z+|3smtk$28PEX)_N-`Y-kDjP`EW@Wgq5GB^aq_$9'
     ';ZQyU?Ijr&%AUSFM=!(*L9SFbTHQ+%OQjo*rpjtKRS)<0*lg6o(SV+_HN}X}*>DNMAYauGiSJ5~m9PhFBSb`WAMSM8eLe|TyJxj;D-ZAS0q$M+7{Km?rl1RquHPTw3SB;XW?`-%MeiT&$88HR)24={d?dXd`y@Zw+a$zHu6bHY0+jBKksqY}'
     'rgzp;Oa8zNpgA|uJg6;9Xo=9BkVLBS_Zl?!aPS_521+qmfA5|@eB2umIHs*+O=uLOfz$9kS@0g9n`c&1A8=S%QJy`NDs3W1Y`ZPU0)Vzj5SY$62e2St-^;LcExDe-ljP@UB+0?CCUw2X%Zn5g-u1Lep9@lkUPgkQlri1GqNh9KDpA*nj(QnK'
     'S&bK<1Vf?D@Qn&QBE1y)8GKRV4(1`%1h}y3AzavlFZG&{x?0qgx(&;GU0zh)vTf4W3azgk{jyU6W{6kA_K0&UY}1b2oa{HUV0=qfCsf)Dpsy+YrTNFKlkSI8X~w&WbE8##xSU9uz*}jGp^6Y_Po)G<+bJ_y1PJamypOcV@KM>AX5F9(dD*MU'
     '2Gdj75$uo_GRm?-t~Im}t9T?cGF!~ayIm1R)djVCQFV=8XAahrov?{)p-;O;lJ9>jO?ZSFW$J@)79&B7J@c&^!7x0GyE`x}j48;(I_1E(RVK0M8?p%RR6lIUTJrjBYw-TK)jn*uX>?5cC(MJ6W`J!zfo;HWMX&+!CeFL)#irI62h6Dp74%SA'
     'x+x|x>EIB?9sxr4m54@DDDQl)8n!9Y9WzoJ9Hi!WMW7QuaY`<>RI70Z9*FXRAZpplUDXF@bBpLi=}dv3#=(zb?c?J~&CA!mJaAW%R%NJe$#4{Y6ffupWHVkph?>P^OhGXf68_NTv6+sg8)1oA(!FsJttbr|oi5|}34lr56~Lx3psf^WFWUdz'
     '1Zy}j!ol}LLGqAOt28}$^5Rv|YEBq%h-?CYbAdtw9nSBN(ndDuK>fUCn$gw%0UGSnNNP-W36R4hhyqWI*kkI;zy16F+;6r)ZWGA5E}}U)D<s*z!1NMs92Jv0=CiB$atS6-)B}C_7F4qtK+HJ#GnwzE(_1T*p?i1x;HB=8+?VLV6)Sr2FnE6?'
     'y6p!7kL=}#4^HCEq?YO6=@0UleH(u8L5kcDX>tkAIgdrW2h~9n30}ec-Yn80NS5UbZ)JKL_FlK!wDcQ0H9%eZYt&24twN5rqqOZ<@qi`IkB{YM+pW<<C}^UZ>>4rY<<KY9?{-8Ni{`qAcCXtM`@Kp(&Lmu<PZ}p(W1NtmSW3`(z;_X`+0ddU'
     'Bjaiiry50Lq&Z8(Qp8FVyuu37PTz)#FkM%)M6FL4YxY;zST7A4WF)XqSb|D5W2ag85!=~!pI1#W*AlE`fhxqqQkKlisN*K|BP-)563O8XKf)~u@uBopAs1Os^iCd2emf+vhIh)Ky5sJPb|#S^LmhuMLG5aAoC&uUSXZC0?>VmDaW}*RF!IOq'
     'MVQNqoge_$kN|6ziPH|r-eZ;aR(8AkOHYvsy_aptX+OD7zilLIWqwP(Gf@(fEK{)u5RCPTT8~YRYE;a(yoh^XUX--ue1NCR9k?_t3{?=MH1Y^OOh%K*-z=xu{_Sf<?7#VSONL{Beg24T?lJ3K>+iwFxmjOdT#kx8cPy_g43g^FT4(xhoBdRv'
     'u>}w2T|*$A7<mQ*0i*Y-27;I`5b^d!7~J`y5JPMXnAKtyA3CLZtNNAF75OS*6;JTut7_j$`RKyOS>R*((cu-Ciugn4W)&;B%o#okTXN`SIBf`dy;<`agctkD98=s2_EPEM4JtGlhf;dj-zIjqScY3gk1`Oo!(8aDNcd?QvkY=gWu^GI03-0?'
     'hgG5+EqL!$N9*+D=K%)_iE2nN!3^SLQO`tQ=!r_xnEuv{KoFe+kxKHh5$2P8Fq1(>U*UUwweGB~i}l2!=a00D!^H0ciK@%Jv4XyKffe3=eMAtg#V%_)AIYay=Al`cA9pRwZG9Chl3yA+S68H|le1Wx)D%`lV-2AlMqeag6@*rNH<I5Zb2iu#'
     'cBF=n0BjekLg_-zzY1nEvJ7G6f-gR*cRGM4tQUuE;x8A$r<Gl8u`3-cich<{K1E(cnhL~^1}s{p3{6k7e3i46aA50oPlXT)j|QCnreJRf2uwn?vQmZaAR(9-P4Urwf?)M2V-X6dWK9STm7eF<o%Y(Rb=v{H5t+qWbY+U<E~FZ*Kwi}uO0D1s'
     '#i*=B#UH_)ifF+#cce+RRZ)nrZ?R&(RG$iPl#Jl=K$E&I%>shQ%){S7Gj0(5P`i;|xh{B7z(BF=HM$#<YXmM}L#W<hZ9<#sw@lUx1jA50NEDxyoK*TD6}erXiBdf%S<Y2ERbgIa3Am6{^JcMGKpRaFht#VrDybeNpSKmC^bI;3t?#l1ENsU9'
     'y*yxZ4`r?Hc;;q#|E0Rl!g$$-Wk^gjPEvn9CNH*6{#x~k`xy~ddO{DV_x;Xp#lZGpAzRD96JT6-HMZytqa}n&3=Z8ia9adKMz%p8^_!S@&PwZ4K%<P8St=q@T@YLcVy{~QUt?gde>1Fnv|M{zI>_r~BF(1|u3LbHop-E{7c{kuCW02m)|VVX'
     'Kj^{!8_M%DV)|#|1sVHVwpaXXmb{ppiebqq{53A@=}L@T30MzS8*I0xFs2CdFc4e}1ToPkKV2!Yi>)vS8bx(uLpu^I<RDDg3*g`w;2HMz;k&OdAvU_$dcMbsHI<=bvuJhBqr2`M>0E<hbGm=|*w_~T<*d-X$zrI0_dgZ6Cz>9eC90=&ir2`='
     '6jg2}%H9LWmE1@*mcBhb6yM25o#;?T?tg7?87n0F_GPF#8JFuWvv!37Sm?D#gemi=8hhTdFqP@u`7JSn7dutTOW8C;{X&`84k0j7t4P@;-wR~`5Zx6OO(bDU^rWVlYStiw!pT?mMpSAQazc{eSKEMyc0HwpO-|*GJgtmX(JeMQnGl7EB61Qx'
     'Qx(+ovu1v7*G;Bst*V}m>a}b=9l7-UB1o*l$h44^)L2W|guZ*Hg;bHSLE80eQ#L9mtvnB|W``c{>sZE`I#baL`|0#fkqHJmmF&g;jg^LfxA{C&C4AXpVx@b8=_({mJ^U9rdM5Xf&RSCtyjZk;!`D^?!`lFa&EhmCljDBw+@$d$vDyks4w<54'
     'kSoptY!brvCW)%E80Z3l1`=FSp;c;WezC#o8!b4!PjI|A6qVviu6*epifU-oDUADSCu=zqVwqab<QAT)=I82XT1ylkPh9Wm3|TFa_jFbW-0}BImvL{~a%Sry@T{=wYr=4U?UOGE#i#RYg}q(REY?D(Pba=W=x<GY(Kk;dzFwJx5zT!eL{0Xn'
     'E`s(ly-T&QM_3#c$sL{-7%>QVaM>*QhCCHhcT1OS!Kh)_5_$uPIty6vTS{bcTIdOAK{Ss1(#5Zc{H{fBx5RAsi;(SoB`$lboe$%K)h#mu{gZxXGV$7TsaS3<%I_5hwR)xX-N$Ovu`XWv<^1xU*&AiboFl#Em@Au6+Y?7qCD<izisG7%Ux@u+'
     '@R<~osyT?*iO05Blp%{Lwl#vK$binc3>sz3stlTQZWA9Es<a%JOY5>`js&8{AyaX*G{|&#u!sWQ>df19j1Yw0)KS?=lE>9B1%cUlNgC=?vxrs@FOgu=;tO^i1MBJ#f<i!TIqNvx17UF?w%!gmSCIxHRo8Bo+sGIvnk+TELb~nj9}0`>xAn*L'
     '#CFs!5n=KJ>onEE6+~5<xvYmTaIP0%7rO*|Wu#>3`*)ZONFsNd3l-1D$4-?D-L@fv0gAm&hUo{D#6$^ryDik-BSyyTUgF}fPOtOY5mzwcm$$x(HJZwEUBn0jrm5a4hG7B3{H5y4otJG)Hj=%1YkR=4<TzoCgJF;a<+<wAGM);h9z>YRWJkVG'
     'o#%1fEPNB5G<vP`vWgB>loQ5S?R2Xkhka;O<hFpX_LBijReWyE+*D_*Z4Eq-<lSf`lEN|>=|ES}ZD5RTX^io4(P3@K0(`YQjS+YU{F!qUS-NZKVaOZaqJ_q1ah--m+=69}q9>Rwu5#WtthPdq5uas?DdPQHia=A*X8TZ&S5Ac9d8MJtSq!bj'
     '3LE!mI>n3}Pv1?$fatenA1m(!iP=3>=;BMK*dNjp|Fzp>9dVMI8p+8Dz4_s+SQ9HFUSLlfe0e_@W2+<#q=^z2w>$&TaJ=31YqkYDJiF{%C}sw%0knknIA~D<CzD!d2ZWTQrj;o@(UlaNAp`3FQM(l+>@410R(ch+%9V)^=~<ou(bKih7>W6N'
     'sl;93S@51SSS;vts7pFW&Eh_n%G^$381&vynvJFUd1`81aeRW~`F?^6i_bY2Rx2(?WW3ONBL}#2>nCIv^r=tY+(m=l`K$g+zwX_8!#%v%W0R3XaFwRK`ModCF9v7G?<9US4*eVQ^_ogZcw<G~ejEGN(lqcr<LTg(fB@kxdbNm(yUuIG<j53A'
     'Z`5Zu5TW{U<mdVdl0p}|CS=_7yD!%27MU9QoQD$szH&;DnMIx9*leop6FrC0+;KIqi`Sp%5xHR;gV|^z?-ci{hgfHXMaH|h6l4;HJsK36L@Sa<GLJ}NV>UTOH5{!~uEHqw$cGxPwY!(=AsL>Do+#$zam3<OGpc8dpEX}mbCzab@YFkE6W%XL'
     'EW#Ixv1Xy~=bAa0>vbZCH_rXPC=RZMoql6kZ<r@zI5sG!uY5+7pf|EQC4cYmnU3{k#Y!(%l!^Ft+K&}f{rPnKsq>tdTV<?l$aEW(4b`f9{;UQNyU<Kfu7iLc8`Dx!q4G^E@5n)W?uWt6Hj)<j-b>Yl3!OJHsiht?lWxVgSTl$c$RHZeLTr|x'
     '2P`NaA0Ky=uh%Np`51$~n-5!uy-``f?lu(%_xZ1Fwuw-?UZ<^2^eDF&%U->Vll$ad6N<~(-9%W#%^!R1!|&UN<gM4LMN#u-9q>llgB^w1_t<v(XyX1{<^C`I5Aq6?#H>R;$kA7nYZobE>XG;JKJM6STNaPMs??5G0DZZm;F}d!5jSHA?U~@0'
     'a$})pDlstizak386QjIGvqM1#s7f+(v<$)q?bsiyyWCGi(+Z-qzJmJuf~ez-G5q9F-18&+nrO&Iza;cb@P)%OOk}&cJr<*PR5Qbl?2W$4U<?zrrNL-vFls@WdX$<Rvw3S4PZ!xpZuX0ijiH{U9hau@REzp6X>U?(9jY7u381zPtfseL9Er1i'
     'jCqi81aevCj(D22ia|$96F$pFTf0!4XU^2Qr^)UK3;hyj+mGmh2Vwnq|7dURV|@*(6(ee-R#W5oxf_JpsFs)`)1E9-GEVrMmF>%O>yS?ug4YNIQ?vi8xT`*w8iC);TWpom0<RMuU@Dpe-kmhZi|q{Y?Xlt~fZh>7u8sE_qsePrzaClUJLL)('
     'Hm)p0bJ~pZNmQQ1D%?&Tj*#Ut#%eMypdxM&7ctS0h-8sE7KZvW3ungyFCx!;)R2if=bOmw2#bDOc(fKKH6uP5BJH$wh}0+-xjp{YD~}7%8){a~`nf48Qpi~wlT5<W<C1RWhhyKrIftYOtOh9`QjnqEE+GG0S4L<@jq6p44Llq_3J?fT(C$E~'
     'Q;GU+26{DK43P2#KRhwRAEe-C3L&o1SLeDAjN}nREuq{m4)Y*UK@*+e`I-|MgdT3onG8~?`5hQ`D;pt-xHcpOYaZ0k!br_bkBE582>e|eCOA9Jk?r*@4O)`1SK0fO`zkp2T^K9&MsRrT(8=n)R+KMVsKqIL{Ns3$nwIp<ibRs17Q0JS5Q)PQ'
     '%}UkQX3<#T^>g(Lq$^K|KE2J{D?ckQPNfqWCO)^!dp^%5$YNwb-JG<VF=X#EvQFE^I(5*NrevNN5ou0bC@eK%6DwQIo8n`x&QHSrTd>v`9F&jwhzeeG#8o!9&yN;!ABLu7St_{HeR0-#$^I?JNnafDOuusQv%ilYi8FjUJuc$q>uztKy`qz|'
     'cY{BTuP+LTNmf?9SF)wwmc4d6=<d~l^HO)z?r~X_zV33d$kl0aC=2!15WoGOC9iNI;GY0f_Z5MpFy(@w{Z1D!?Z50ehkULWAAF`T?OqofSO(|sD(Af@JZqiqYec)sgE-_)U$+(cy1=gU!gSi{@g5d=IXHTEa`uO!_Fmd{MIWT<gqziT62r~r'
     'X_g<^r{mc!-OWlhzQl=E5c|{wN(p6=td3AXrOyQNf|MMPKzVMb=L!H79pM-qJ!VdlIC!gk1iq4}uhI|H0S3tOKND@tXqS&2N{R;UqFXRBJs@5OW7?+c>SLUBw7v(}_{{R{>A5-|OMO@Poy^%Xi9%K9Q~+f`5Vr*HnRuqCrGSfbHyrB-6-cKi'
     'h&<{s^|JeWx}mnZ7dAx72!SjJI}P0o-7Zm#BoRkc^EPaCd!xrPmAS}q+9mO~WkOo&dmM`-ukWKrSp>c~P*H3LXX_o?;CM>S#|e(k8CSZvSnHy;r`!ytO7e7}ZOx4&__QOb1ZLq$>MdzQ%S6R=V&{bQ`x2~BW)RdG(G8KM;<cT}2`sVNOWn&L'
     ';%pG?s;!@@)W!|cg}Q=)O_Wfb?6~g2f=V#yDjQAKyw|Vsa=+4(oy6WsMcK68*=X_qd(>^a7)Hkx?yGOE=lxhZaHV2fd{^gTP)<Xrx_GXw=xP{@$y@tuSXoXR;e_?05?tb&71<t{tal<6?5$$|;nsr`Tor!U!*_f24)*x_y+=_7Cw2xU5DVVz'
     '8&Nkw?6p9$N}*-1sC_oaMct7pq>NDY1?rq`11^a+m2hA7qMsgmhhx002R;G1wvS>SNBQj+yZLev$WE9sRp_6FvAV@DyN)x~W?TY`lkkHXmS;s`x$zqu|GeS}%MaQ2Sgb;>$C#vL)z0eTT+h~Xx~#n_f_wHGBaE$7Id@rZ?d3R|V$a6$K&d{0'
     'MIVl({poAcTW`dpZP{{*Q(cefByNzJ9kXSK$5M|sgG7qs@pjnjjO?}WkNBQs&#MF8;!Cy_ihQlged+FQ2H4!dTMIK;6@^k$8f#jht}`l5dvWNfG1p21tBx9rd*vwZ2xFNT6?6a~h3lo4r^*{rm*4fp!FGq56jb3)tGE|B+3Lva(~f4!l*n2L'
     '+LWiZ2^`nf+OxMs^l;wQM*Im!r2d*{0eALm!Ug#7iFkq8Ji#g(#R{fA^~eb4UXjLC>EVhSX8vyle3vuv%Ed3w)qk^I{G*Td@DccHZXAHfS##r>YsJJ7;~k*Cs2?A|m0Sszh&<&S7kl{|4V)Ls2kx`#&}XGK3#ghZUT;oEwj2Kkny=-_')),
    'license_server/test_ember_days.py': ('a9d9bfafeb5677ef', False,
    ('c-qZe{c_tzlK)>%F@;>60SAIf>ca^gCMDZU*%eDxnMy8OJRTP$h9p)bfB>LGMWw2Jh<%28uziyIb@u=S_#r9#QFY#|L}F%odiuM28v07j!?BJsJ<N1^qtjQp&hnvNjC48-{JYFc?hd|EfB)NG@t^9RzwLe*{y1zkTCW?;MzeTsU%fv(KKjN{'
     'SMLtH=RY1cj!qhX|LgxYj!s`=ahHI-$W)x<VH~MhnB{SLr~FLiGp#Z`j-x<bhxids_|eRdg2Q;3t1wboG7F<sfl6DJ_zSIqI8HOQi~^miSB$T#!W_HYMv7*a-+)27oa;<QOPaMFP~&(R<(}&C7C=yz&BFyIxM~v8BA|l*XSZ0WvfMAw#_v>n'
     '0R2Iy3!R5!V5S#|djFPJ1b*(TAOuRjO0_>%%bRc<r;)<>o2}Pg1OIEf>PpY`H1!vNyc~^m@P?1)C&`Nf!9Xipn32tB$K=i}NK!m-fJG>@9M3}?<pmk%ewO1DH;kuJ$z48+qob$!t@xikN#g~>Np%vdG>&uUAY3GInyZnY>C<CZO@9v)SN$c6'
     'BUdf_eCDbcgiAqzcmX_T%RHRpcRaq<Iez~(4|9El4|%#A(*q(mk&Q@=Pcx7z2%{-Jh6{bb2!N8BzA3YH@m=NwdY=0-F~R=xa8%5@#Mgs^58W?a)!{Gpa7fz>hmM!(ES}$J+wl^RFv<_E&M%8u1v=j1I-t*XlIlsg>R2FKmfnC;lcD7}2XW@<'
     '=q60#$Xh0al>OoJdAEb3*?{J_>eI(}y)VBEd);?mx>vp7`;T9WLG?;mkor{TnYEty{%v*KFe&qbQFYGQ)!8N_5;a0-3o@M`OzrIv`s@dbFdE7eFJI-Dew%_j!(6X&+ajSj<T-~j$8v<q<Mb}cW5{eWyYpuL@8G(Zq@*#Bv&{3ey9LxC4ac4i'
     'S|=yXZwr2O<?Ce{-hfy?X_B(9R22W_w^jGJ(RvQ}0v04U^ylI4KHHPM|7zfO5g`#|hS&PeOZ1|o!RQX>x3@6%raICovD)#9r84z^wyR;~bt5P*WZApyp1T`k2IP-%O6R-$>0R%e%_$c#01z?o#dg5nj8qc>+HW@okkvj(07<tqD2F^44jlz{'
     'F=V8hPCD|Tf>A(n^7$uM{do5AQ;(oD2CnK44h{|iJyGMC9$(u~<*}=Rj%7J*K39kl`9%Ld|Aa;A>yB!^Q6NH;+Y?Kv%d=ijsr%>wazeB8Jk#qnyj_7^<Wv{Z5HD1!e@}=9PQQK9Xbc_(0Ci9poG8x2$=#DomT4aBbPAicO2YJRc<bjlSc=om'
     '{lzHo)g)@Gi#XEdY+$t>CHXhwX74#fFVa~ikoIj|pJh<k+`A6=Cdr1xm}QcYSNY}bZpgp9-2+V#=5>(4=vm6J)+2a;XU|@HVnVm~{?Xa9JWp27#-wnMPs~2J4fC1tC!YMW9YSW9iL?zfZ-hX?wyo03TCQq1kh#mxU#>tp%$P#|u{J^!VLSci'
     ';9v;Djv<4D*JHBS#n*RnGzq7+5R0VPRkJwDJGCw76dl?E@k2Zv&h?F+cPyQzaY{;8x;F2MKiOa?(CE<4Ub=+N1-@RyQRgaMYDf4D%RPxxHKZsAE_JHyW}~szNnXkmHH2UUsMkD1Zqdu;S|>J;J8=$@xeo{(;fVK+Lj;>V_;8udI}?kZw_m*~'
     'Pt(4qbC4$A>d`;24&=cJ5ifP_tzQpe<Zk^m(81wl8t1XqR=hB?9vtQ_nD@>Pf;;%{EF%+-@FhC9`uzUvPuRQg_Ffd<+P(MQ$KI9WvA1;&F3-MPkrA`43*vxv(W0L{{@iO>PANc5Orkg@o>Q!N)ZjRef+RlzZ3De>Rm)6?^esFe<{ZfWuhmO+'
     '^!fxpzuBi&8CV^`NI>}sCe1d1=0We`*P*~UUc)iQmL2?9+Y5gTwL&;E_eXk8Q4IyMu!K0|G}Kv#)Z1|VnkX{z;K0cBm=M9PEu^D$jvB54v%-9?7x<kGV@Pfq1{xe$Lk26>Umi%L)?e9xvt@Dm7TlvXU<5?{B#iSAwnuuL?~GW8tre$%Xkews'
     'OR&xQ`4T})w+KREM!HwZ&|nyn9sWW67e{T_mA-+SYZ_fU;$Gmvm#`KjU%jzEPY&Uoahz*#zIbvjYw*;pelUbj<6979Vn-c{M8n^82P~p!KZQ;sCePAw$1*tzHis9XiK%~E<%DHfMV3(!n?Ey<KZ|_%(^$fJBMmHYG}OkgY~j!65OkagDh}Wt'
     'AXbmo@7tmShwC`kX6A;D<Aqr~;o!kWY`AwK9s&E!={TQzP?KSa=DpGBv8JF!+rWp!fq!M>dsz}hCM0%8Xn|0{`Ys^r>LC$)sX_-oY$B+7^-6t%Z3E5FoPi=c7Ow3WlgW@=eXSy=h(HoDdlYQ5E_2pKEP46z`qmKMkcScv2;c(2d6wCffOx@j'
     'k!1G0#jC(}{tbZ$SNIY_$1UPK4HyAns1J^34h_;Qh=QGlW3b7h6(iFtacS+s#USk#JF-j})i?72@a+Bh#|v`ZM(?d-3-qES$~vPso2(Ykf!+PN*ZoqRdQwjP8D5C(+tt~{`?D|a@wsnx&)*GyVY7F2em4B2WeprMJyi&&B?L)!A$s$>EkJ}c'
     '0Acyt&sQI+>tC1a-^TfD-$Fb#xC{y!F5r7?L$9yYA^z3VZAzm_OYqZ31uO@GdZ`R>ctY81jJZN{U<J42CGfzu^-5xrR|E;W!y@IdcO7D!vvxyFRxunS4N=q-`4SL#V0*cqH*;7}XC$aLQNUHi33<BYr?nk_FhW7+E}pX=C<gu$($jl%6x<$c'
     'AZD+~tLMvXNMh-#m1mAc9}TLEIhi^Jd)S-#t&>y48I0+QFco;vs|w+Xrd%~K=?YSVj=E3UBEd;v1CN@d{0Rah)#)g!X^G-P4`DJJvPVLDumgT5+0w7@h3g4hY{8FyGT3Cy20)?5!tj|7S^;N>*Q`Vt%p+bjjp;-SkL&?*G+s+*Lo!Te_Fiz6'
     'G{>rxs-)^dS_r8$?g9}N!Zj(YOyXtAM9P$%-^OL!02!lV57%1YFcd|UaGd}ko|5WJCfp!3sWEoVs+8&6Zz1V{k{wrUGXY=J7GWah@jw<+<Y(i|4m~CWY$l*1HLLmDp6kfI>07-2fM)?4+V_U`#Y*qSpD&TWI<f{&`V>qJiZ%U12*G#ed8_iA'
     '@<w}67u1DExl_MQ2QhwnY6Ps{<fLF_RS}w`2=~duCQEk;8U?&NL}LqHuPPxG1F*&XCcLpRbHX&PR#MR}5az=K-ATofbA4B4VI)jdwp_dcBcN4ODJ<a-;#$^8L<Lh@Wh+>-+Q-&X-RYsx7&EY;{ETR+`!t<|fkzV~??wl*Vh&T(6|tLoh~gH+'
     '`wfXB5^o_varI!o3{Oi*8VER~2pPxbyLERj-ymhiQv1Q<W||E$Z?iVq@I$V;fBBN+XJ;&EeJhUa!6oX5sX;`Y>3o>#oA??EMQi)Dz!K-?w9GjDn>~23&~A~ZMDzKZ{piEq%5KRrf3{_14Xu)C3l|}h5J&tQXvNC$Y+`NcPYV>8EHlbM>xxA6'
     'd(kD^#2o&dqDa;iiYbGb?PpBhUzH(#6jS6cb#tZ>MageiFr#=BBT*ayaA~j$Gc5$ENb){Og<OffJ#HM4y**{n)>`!~GYdA34H}O#*Vl_${E(Tmeu(JEuB>xukxP?|hDCJxKP)=CG^n*lgIY#|9@DSK2H!rq)bn1gtbJl|RB}?%o#GC{ls$^r'
     '*k?D25kFrGf?kCj_(2E)eYi}B<8Ac<l0avE0h!Po2Uft7@C!Ye{>McB6M5v+VxC*tiEc;yYaN*&AtuX`NQH$fCbtk<JX&XlP0D3jJouMoL}~ZE1#~FufL@HO710R~2nZh3vyqY2A5hKS%HvpNvzVvwcAOb}(`Yzl9FBN{9@Zw9)PW|^35gGC'
     'fncr<WnEC9iE_aOartc-=bZlVRN)>%IH#WS5$;8vRGG+#abzR9T8vs3e4e*{bbS#{^1Jdm1cnBDFf>eqf*fYeks$(b2W5-r5@Q}V3j)RSpgz<*;juy%GQ?iv_1P&or=hJAX`mexVKhg&eu*dL@UkOjF`0aIr~R}#e#+x?r^%+oj6f6`O_S0w'
     'p+zXSc)l|OZ5G+5DNULDvp=XLotwwt3V}%EKeY)%sO_Vy@sh3vCj=Kd&~G0eQ5c6UDX>wL%j%#U<Z$$BiFxckKjTOLqgp2?2qwQ)=2^2n*f_%|rQ3#_30-{Nr6uHD0CU(t=!2cCLFK_FU6v759H7S#nK{)?cK~eAda4qhpZz-g`Qq~I-A~>3'
     'fPBKIry7`Qs`Iz3!OiO2w|~0o_As&Om<$0Vqv+-Sx~-may{pYIbIXihn}CZfNfC4H$wZF1LbULwI&jxVrC2TwM7_wC8HX#y7MHUQcWq!venLs0CrdDuN=#%%Vp!oRSDeJ&6&L9)k=!L7RQbk93|m~M%yHOq5-hq0uX|fVF(KJ;^N2FYYjI!O'
     'oU1Xzk?iugA(_c_L8%Ac_Q^P(g}&}aw?bEmiwLuuf+3s$G13J`2;&=eM}#%dap@e+gSZHB-R9b5)vi^+Cf0ZNRDh$Z*8>&AUfTVJcS0`7E}pAH2p1%*zbaCrLdKqq?ZiI&w;kYMuN>z|d1GO-={nvEqlv2y*B|*)<VX9w_(`o`iO-8n&*|co'
     'sx<SM!!bW^GdTb-j6l4?;TKY}A*B?$DeyC*eg;}+U--!R!%R9OI5?Px*9hmLI}tcOyAh|pFoJ%N^)Vwt!G9zuHkn{GLde2^Qakz0VPN5!g+^(dZSrY%)oJxi&Q$RdS4lOZmQ#MC1gTZ8BRU1g7@M!3AvVv(MrvjBOFT$(_g<ofJL*{5YDlSt'
     'Q?CtdLD*Bvd35QXfVcP9`aObvikLFwc#;ZY935t4W~ba{z?Vfd`l3iI3Na9g<Y<$$*+ia4W?babpX56Ie^_EH@%q<P7#Z9i^1iN=Qi?(^7kOP%7m<!C<&P*!EJI-!1r9}M4~a>L5wICZCM2@MNzE}jMXX15r@x}6gbmb+s+u@B7?ET8akT!y'
     '^^6@0g^lzuVvax;X@Rr8&w7^47Ilht7ouyK;ABURN4*qJC5VDvldT0~DD22;1+v}Jv{zvm!dy?N?qEuciAN#Ex*S*QJfaWl?lH?Df0}aN(Iy!QLl?o=PBQK<<O|Mw$e6V@=(v5_Iw7~tyUl09Q3$D9|3)rtDa|($bX{wmWMzw@xml$C0bOrn'
     'q<RY#rlDt052>^y%WOu5tSG%u8{s@405;t>5>PH<JEoq3v<>bT%L^4;7qlhYzC|#Z#>*(EMSGlf6LBQ@HVRh!kaA^Kt5rWfm!huzYORJWeu&3b(%+DgF|j4%86uaJMO56TiCp<Sb(KxVh1@3o!!I5ZAwiTsq)@~g&yn<*q#qnzM|9)_z(#0m'
     'yT<Q(8hEJL)MKtzzqn|<APm`iVE-2^880N3ebIYSm5LpOxJpk)5sUe*qGk)$Sq5emH9DYw+5N(e1eBt<GDie`-z1SRR|T6OrT9ls9=TmPe$qf7F@J98DrWGQZjYKz2d@>%Y#eD|Hf}xl22jp&^5~vY(v4%fZmR6}y>x7xsK@_(Rk;}w&7p2v'
     'zK4h6!O`tj^l#yO%yp8aYXNCGEyr_Emah-U6qs_VTPia*EK>~5K{j_x7Md$TIp>7{0YR??GWClpWQ2*1>UR>=JE$7v`^T+sMdL=#m@{6_;Xdf96(FH`5&$!Jy@q%L-S+#3tv3Ai$owYJb}`p{#iGY_J&MDulD|R8$$0z|6`a1+YP3!d8%_L2'
     '&+Ff)6%fC7v{g`Fv`4?Btipl)x=n(p(mYWAz`w8mT_|l?D^6r<1+3loYNri#JEKBYTu8dPGi_HJu#zPLIN=WW)=&J@bo7&`Qhk84#NU?W!WNh?gIK!?z=N2)23LWx+NOKy@6>BkOcI|$&rk9EdsQv-K$yxU?s`@ctw2g1iEiktxS`|WMT_s5'
     'z3K1LxN|#;=OknkkJ4Jx7|dmbiN_Ug`o{iYWLkYDwRU4(-*3~6D;2|juz0ONExWOJ-3(6ui968aJ++Zd)3*bKz1wcFxLGUb-}+fmyQ(*EPy!HU*F`H4z1%@lmc%_dN{52;C+j`WIFqp)0@vK2k)z@k$me*wEr>|Ux7PkaqzVv^c}gm+J?5u&'
     'hm5DKY77_VY8o5IBb69#{Pcr>3>@{SR&Ps=%E-$!whrZ$0K|#$ErR|HM7e3xlDP5t3;6wp#DwZIx)0{oKGH6o%;UR5(*}5GK*Aa?d}>n{9pZNpWHq@hF2hv9#BAne$vn)NAEIith|#ua>V&5X{Dga+vT>sRqu2W|{Cs)UQ-{A*Mx8yu`RS3|'
     'DKOTiT)-995NhIcZIzV(Y7-!dl^!XMPzi4iQCnqOhPClhlj1AKYW&NKssPNLIN%QH3d1hit13^*#>A`bSBU&6B!SZiD50Fz6*>8Eb#+<x9v02^@PhoFQ<R92pg02%Ve_XTwWk;3Vyf6iX@13m?x*K1;8&M;L2u^*gm1%}rm8odk7HSr(TC?R'
     'E0ODcdj6sk!QKXfdAbB0&1C*ET!hr+O_Q(A3r|3o2U6p|I`@X;c3u87PIZt~UI%!ri@KO||MDdu@(um|X6iE6ma3jrkuVbZYKFefzvTrjFJ0uwE;qCKm8-&O1X2&Vi#_YCdmwfOSyWnz63;{w5KezN&xdI=wM{z0P9GW^FrI-_6881DZnlgz'
     '$*SYO!=}TE9(cD}Ut_XOj{juPKRiVwD6M1un68X(u~+w#_lelw%W;n4fEYJ#RqY(cN*)%Y#lSLw*4s5bTZ7v@UV~SjoQ}C>1Rs_;XI=EHb}a_<>1NuCsDF2E6A?UQxAtq7u7Byh2ETvYJ{=h1Q>tz^HMOndt3S$Y8J3Bd_Nt>mO8U}hBPVMg'
     'nU#?r)pn&*B}?gRg=g})5jsroI(C5YWP@GDJ9>;eAnu2cy{pe({^aa9Co8e{@#1~=*KV(V;A~@Wy11zmpecu6Ul@V%KXtp84}ToX-UgP?wBmifN|{O0-EPlgyI`|W5KQWiBRSeVFeo7!J$X|FziwOP^iSYVbUvQh5SdN*y9P|Pk7{!rb}Yp5'
     'H1+R>h?qeul01rAn2t{0VoON34n*Lc1H5hsSrBEH5Mcv~P}t(~>L#FatS-=Xv4^TQ+5^^N)(t%34g(1{x%o-5Hok%FHwT;dcBT1w^fLAIn7yOoEC15h$qU5i{+Q!XDV3eB6B16l%{w7J8<C<NbSCfpE{M=>ap%S5y`{W+EOlv0!pGd(KdBT4'
     'pl=!9osl1Q%b+b!k<QHPH>oB`zPIR_2nPNhq-g_1Y8l}V5ONEtl_f8JQEyf`bz{h+;4EDXavDDuqM5l9APZcj12w92k#d0Ps$*&oT_!GX?wV`n$Z;N3h)sR#6<U?m)#_0oy^CMhO2yq|3`o=`+pAc+Jwa>?dwuIIK|7KDbOc=da@g%Gq%v+4'
     '-)0-V?$mVenjk$Y`bf)&j3NlR(|E&`+TG1`^zxdtJ{48p7rO+gB0s%?+a=rI?qYjQSk|)gM^+QHJG-RElFE~ur#LNN0ck3F9a#@Gd5PlUJs+H#Z^^m4dHn{S#{;SSGS_bVM*Ho-M&4kclKnyY1A_W_p4#+=2)#v1;gaRlD$kPHP~o{O{8iph'
     '@cE@Ruu-xDoM`>J!ZTzY83RQskNB2HL==lRWz=2E`|f~b$C_slP(JTgfYah7C{ln*vQd47LnOP+U4CLwjU<aHG~&ZSqg&W$=*>Ky!hG=cp<e@8b`O%G)o&W_bpB>T^QJL0uBIlGTN&|D-}ASBjfjZT1daQRL0^=RUFE%~i1j$$oCy|-Np}Vt'
     '&Dk_2FJ|mB(&e-kK+qI3`w>OPY!Ly-*q5I_Q7=@-R3e{_UeczB?;}#0?v%G@=tkPwuNrlP5B~tdM^7Vs^gPS|n#!6a^K8rI%B<G$S{L$VgmeoUK;cL67J;}^nOue>Z;B4atn8!Z3FgY1Yo#O29V--*)C8OO@q~1wt(s(R#RD?ws3tz!F@v2V'
     '4o{Jcq(=_bBl7gFZ4xkg=j%YP#yWx9;$QTK8ek~R9|bUk<l`@?hiFVh$Yb_<^mhtO6Fl`$C#kIge-cIrtIQ5tiR<oMwfHjw{~g`)pDlQhmy9W=Acf~YOW-`f=!A0}SdbU`OA2}w<~F|qC4VJ>qtb?R@P8Ck&{z')),
}

sha = lambda b: hashlib.sha256(b).hexdigest()[:16]
def body_of(rel):
    h, _, t = NEW[rel]; b = zlib.decompress(base64.b85decode(t))
    if sha(b) != h: die(f"the packed text of {rel} is damaged")
    return b
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p):
    with open(p, "rb") as f: return f.read()
def wr(p, b):
    with open(p, "wb") as f: f.write(b)
name = lambda p: os.path.relpath(p, repo)
def generate():
    for cmd in GENERATORS:
        g = os.path.join(repo, cmd[0])
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + cmd[1:], cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {' '.join(cmd)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw.encode() in cur for _, nw in EDITS[rel])
def tidy(d):
    while os.path.isdir(d) and d != repo:
        if [x for x in os.listdir(d) if x != "__pycache__"]: return
        shutil.rmtree(d, ignore_errors=True); d = os.path.dirname(d)
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", name(bak))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw.encode(), old.encode())
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel in NEW:
        body = body_of(rel)
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", name(p)); continue
            os.remove(p); n += 1; tidy(os.path.dirname(p))
    for rel in GONE:
        for p in copies(rel):
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak) and not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copy2(bak, p); os.remove(bak); n += 1
            elif not os.path.exists(p): print("  no backup, take it from git:", name(p))
    generate(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if _pf in GONE and not os.path.exists(os.path.join(repo, _pf)): continue      # this change takes it out: it was applied before
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence.encode() not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan, there = [], 0
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{name(p)} missing")
        cur = rd(p)
        if applied(cur, rel): there += 1; continue
        if FENCE.encode() in cur: die(f"{name(p)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old.encode()) != 1: die(f"{name(p)}: expected 1 match, found {new.count(old.encode())}: {old[:80]!r}")
            new = new.replace(old.encode(), nw.encode())
        plan.append((p, cur, new))
for rel in NEW:
    body = body_of(rel)
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: there += 1; continue
        if os.path.exists(p): die(f"{name(p)} exists with other content")
        plan.append((p, None, body))
for rel, h in GONE.items():
    for p in copies(rel):
        if not os.path.exists(p): there += 1; continue
        if sha(rd(p)) != h: die(f"{name(p)} is to go, but it was changed since: look at it first")
        plan.append((p, rd(p), None))
if not plan: print(f"ok already applied ({there} files)"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [name(p) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done = []
def undo():
    for p, cur in reversed(done):
        bak = p + ".bak-" + FENCE
        if cur is None:
            if os.path.exists(p): os.remove(p)
            tidy(os.path.dirname(p))
        elif os.path.exists(bak): os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copy2(bak, p); os.remove(bak)
        else: wr(p, cur)
    generate()
try:
    for p, cur, new in plan:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if cur is not None: shutil.copy2(p, p + ".bak-" + FENCE)
        done.append((p, cur))
        if new is None: os.remove(p); print("  removed", name(p)); continue
        wr(p, new); rel = name(p)
        if cur is None and NEW.get(rel, NEW.get(rel.replace("desktop/src-tauri/", "", 1), (0, False)))[1]: os.chmod(p, 0o755)
        print("  " + ("wrote" if cur is None else "patched"), rel)
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
for p, _, new in plan:
    if new is None: tidy(os.path.dirname(p)) if not [x for x in os.listdir(os.path.dirname(p)) if x != "__pycache__"] else None
generate()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_"); env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:]); undo(); die("suites failed - restored")
print('ok EMBER_F_20270101 applied: Ember trades by its new rules (Edition F). Next: commit, push, release, then deploy the licence server and the Fleet Monitor.')
