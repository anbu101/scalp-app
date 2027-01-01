#!/usr/bin/env python3
# apply_one_read.py — fence ONE_READ_20270101
# (TD-451; DEF-463, DEF-461, DEF-464). Goes on top of TD-298 (ENTRY_ON_TIME_20270101).
# A settings file that is there but cannot be read for an instant gives the app's built-in settings, without a word: PAPER, 10 lots, every switch on.
# - DEF-463, Sphinx, Beacon, Ember: a buy read the file twice. Only the second reading failed: a real order of 10 lots where 1 was set (Ember: 1 lot, whatever was set).
#   Only the first one failed: a LIVE signal became a paper trade. Now ONE reading decides LIVE or Paper, the lots, and for Sphinx whether this kind of trade is switched on.
#   It cannot be read: asked again for three seconds, then nothing is bought on this signal, LIVE or Paper.
# - DEF-464 and DEF-461, Scalp V1: the size of a real order is never the built-in one, and a LIVE signal never becomes a paper trade. Breaker the same.
# - While the file cannot be read, a strategy that is OFF stays OFF, Sphinx's four switches and Ember's lots stay as they were, and a KILL that waits for an order is not forgotten.
# - Beacon and Ember set their day up only on settings that could be read. Started again with a trade of today open: after ten seconds for that trade's own exits, and nothing new is bought that day.
# - What is said: one message when the file can be read again, by the mode that stands in it (LIVE on the phone, PAPER in the bell, OFF none), or one after a minute and one at the end.
#   Scalp V1 and Breaker at most once a day, but after "cannot be read" there always comes "can be read again". (With too many open files the app cannot reach Telegram either, so a message at once would be lost.)
# Selling, stops, targets and everything else about open trades are as before. On settings that can be read nothing changes.
# Run: python3 apply_one_read.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'ONE_READ_20270101'
PARENTS = {'backend/app/engine/snx_v1/sphinx_manager.py': 'SAME_STRIKE_20270101', 'backend/app/engine/snx_v1/sphinx_orders.py': 'SAME_STRIKE_20270101', 'backend/app/engine/snx_v1/sphinx_engine.py': 'ORDER_FAULTS_20270101', 'backend/app/engine/bb_v3/beacon_engine.py': 'SAME_STRIKE_20270101', 'backend/app/engine/emc/ember_engine.py': 'ORDER_FAULTS_20270101', 'backend/app/engine/emc/ember_manager.py': 'ORDER_FAULTS_20270101', 'backend/app/engine/brk/brk_manager.py': 'SAME_STRIKE_20270101', 'backend/app/engine/signal_router.py': 'FLEET_MODES_20260923', 'backend/app/trading/trade_state_manager.py': 'ANGEL_STRICT_20261229', 'backend/app/risk/strategy_max_loss_guard.py': 'FLEET_MODES_20260923', 'backend/app/event_bus/alert_words.py': 'SAME_STRIKE_20270101'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_one_read.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/snx_v1/test_sphinx_one_read.py',
 'backend/app/engine/bb_v3/test_beacon_one_read.py',
 'backend/app/engine/emc/test_ember_one_read.py',
 'backend/app/risk/test_unread_settings.py',
 'backend/app/engine/brk/test_brk_manager.py',
 'backend/app/engine/test_same_strike_exits.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/execution/test_kill_switch_adapters.py',
 'backend/app/execution/test_execution_router_contract.py',
 'backend/app/trading/test_fleet_modes.py',
 'backend/app/risk/test_off_quiet.py',
 'backend/app/event_bus/test_alert_words.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/engine/bb_v3/beacon_engine.py': [
        ('        flat = self.gm.cfg() or {}\n',
         '        flat, unread = self.gm.read()\n'
         '        if unread and self.gm.day_waits(now_i):            # ── ONE_READ_20270101 ── (the rules of the whole day come from here)\n'
         '            self.boot_last_try = now_i - BOOT_RETRY_S + 5\n'
         '            return\n'),
        ('                        f"{\', 1 open\' if self.gm.pos else \'\'}")\n',
         '                        f"{\', 1 open\' if self.gm.pos else \'\'}")\n'
         '        if unread:                                         # ── ONE_READ_20270101 ──\n'
         '            self._refuse("CFG_REFUSED", "its settings could not be read when the app started. The open trade is sold by its rules, nothing new is bought. Start the app again to change that", "critical")\n'),
        ('                    self._sell_now(REASON.get(a["why"], "XOVER"))\n'
         '            elif self.gm.pos is not None:                  # ── BB3_LIVE_20261229 ── its sale is not through at Zerodha\n',
         '                    self._sell_now(REASON.get(a["why"], "XOVER"))\n'
         '            elif self.refused:                             # ── ONE_READ_20270101 ──\n'
         '                continue\n'
         '            elif self.gm.pos is not None:                  # ── BB3_LIVE_20261229 ── its sale is not through at Zerodha\n'),
    ],
    'backend/app/engine/brk/brk_manager.py': [
        ('    def mode(self) -> str:\n'
         '        """LIVE only when positively confirmed (degraded reads drop to\n'
         '        PAPER with an alert) — resolve_execution_mode doctrine."""\n'
         '        if self._mode_fn:\n'
         '            return self._mode_fn()\n'
         '        from app.risk.strategy_max_loss_guard import resolve_execution_mode\n'
         '        m, _degraded = resolve_execution_mode(STRATEGY_ID)\n'
         '        return m\n',
         '    def _to_trade(self, symbol: str) -> tuple:\n'
         '        """── ONE_READ_20270101 ── (DEF-461) -> (the settings this trade goes by, LIVE / PAPER / OFF), from one reading. (None, "") = they cannot\n'
         '        be read, also not in the next three seconds: no trade, and settings_to_trade() says it. WAS: read three times, and a LIVE day became\n'
         '        a paper day without a word when one of them failed."""\n'
         '        if self._mode_fn:                                      # (tests)\n'
         '            return self.cfg(), self._mode_fn()\n'
         '        from app.risk.unread_settings import mode_to_trade, settings_to_trade\n'
         '        cfg = settings_to_trade(STRATEGY_ID, symbol, tries=4, pause_s=1.0)\n'
         '        return cfg, "" if cfg is None else mode_to_trade(cfg)\n'),
        ('    def _qty(self):\n'
         '        q = (self.cfg().get("quantity") or {})\n',
         '    def _qty(self, cfg: dict):\n'
         '        q = (cfg.get("quantity") or {})\n'),
        ('        lots, lot_size, qty = self._qty()\n'
         '        # ── FLEET_MODES_20260923 ── OFF = no NEW entries. resolve_execution_mode folds OFF into\n'
         '        # PAPER (it answers "place live orders?"), so the gate reads the config\n'
         '        # itself. Harness mode_fn bypasses it (hermetic tests).\n'
         '        if self._mode_fn is None and not _xm.entries_allowed(_xm.strategy_mode(STRATEGY_ID)):\n',
         '        cfg, mode = self._to_trade(symbol)                     # ── ONE_READ_20270101 ──\n'
         '        if cfg is None:\n'
         '            return False\n'
         '        if mode == "OFF":                                      # ── FLEET_MODES_20260923 ── OFF = no NEW entries\n'),
        ('        mode = self.mode()\n',
         '        lots, lot_size, qty = self._qty(cfg)\n'),
        ('                                   lots=lots, lot_size=lot_size, qty=qty)\n',
         '                                   lots=lots, lot_size=lot_size, qty=qty, cfg=cfg)\n'),
        ('    def _open_live(self, *, symbol, token, side, tag, ltp, sl_px, tp_px,\n'
         '                   lots, lot_size, qty) -> bool:\n'
         '        if self.executor is None:\n'
         '            self._alert("NO_EXECUTOR", "LIVE entry impossible — executor "\n'
         '                        "missing; day forfeited (no re-entry by design)",\n'
         '                        "error")\n'
         '            return False\n'
         '        # fail-closed preflight (TSG_EXEC_CONTRACT doctrine).\n'
         "        # 2026-09-03 scar: read the executor's BODY, not an imagined\n"
         '        # signature — get_open_positions_or_none / get_gtt_status are the\n'
         '        # real reconcile primitives (get_positions never existed).\n'
         '        required = ("place_buy", "place_market_sell", "get_order_fill",\n'
         '                    "place_gtt_oco", "cancel_gtt_verified",\n'
         '                    "get_gtt_status", "get_open_positions_or_none")\n'
         '        missing = [m for m in required\n'
         '                   if not callable(getattr(self.executor, m, None))]\n'
         '        if missing:\n'
         '            self._alert("EXEC_CONTRACT", f"LIVE entry blocked — executor "\n'
         '                        f"missing {missing}; ZERO orders placed", "error")\n'
         '            return False\n'
         '        try:\n'
         '            order_id, avg, filled = self.executor.place_buy(symbol, token, qty)\n'
         '        except Exception as e:\n'
         '            self._alert("BUY_FAIL", f"{symbol}: {e!r}", "error")\n'
         '            return False\n'
         '        # bounded synchronous fill poll — a 09:30 scalp cannot wait minutes\n'
         '        fill_px, ok = float(avg or 0.0), filled == qty and avg\n'
         '        t0 = time.time()\n'
         '        while not ok and time.time() - t0 < FILL_TIMEOUT_S:\n'
         '            time.sleep(FILL_POLL_S)\n'
         '            try:\n'
         '                st = self.executor.get_order_fill(order_id)\n'
         '            except Exception:\n'
         '                continue\n'
         '            status = (st or {}).get("status")\n'
         '            if status == "COMPLETE":\n'
         '                fill_px, ok = float(st.get("avg_price") or 0.0), True\n'
         '            elif status in ("REJECTED", "CANCELLED") and (st or {}).get("found"):\n'
         '                self._alert("BUY_DEAD", f"{symbol} order {status}", "error")\n'
         '                return False\n'
         '            # found=False → PENDING, never rejected (executor contract)\n'
         '        if not ok or fill_px <= 0:\n'
         '            self._alert("FILL_TIMEOUT", f"{symbol} unfilled after "\n'
         '                        f"{FILL_TIMEOUT_S}s — abandoning entry", "error")\n'
         '            return False\n'
         '        # recompute exits off the REAL fill (ledger #1): same distances\n'
         '        cfg = self.cfg()\n',
         '    def _open_live(self, *, symbol, token, side, tag, ltp, sl_px, tp_px,\n'
         '                   lots, lot_size, qty, cfg) -> bool:\n'
         '        if self.executor is None:\n'
         '            self._alert("NO_EXECUTOR", "LIVE entry impossible — executor "\n'
         '                        "missing; day forfeited (no re-entry by design)",\n'
         '                        "error")\n'
         '            return False\n'
         '        # fail-closed preflight (TSG_EXEC_CONTRACT doctrine).\n'
         "        # 2026-09-03 scar: read the executor's BODY, not an imagined\n"
         '        # signature — get_open_positions_or_none / get_gtt_status are the\n'
         '        # real reconcile primitives (get_positions never existed).\n'
         '        required = ("place_buy", "place_market_sell", "get_order_fill",\n'
         '                    "place_gtt_oco", "cancel_gtt_verified",\n'
         '                    "get_gtt_status", "get_open_positions_or_none")\n'
         '        missing = [m for m in required\n'
         '                   if not callable(getattr(self.executor, m, None))]\n'
         '        if missing:\n'
         '            self._alert("EXEC_CONTRACT", f"LIVE entry blocked — executor "\n'
         '                        f"missing {missing}; ZERO orders placed", "error")\n'
         '            return False\n'
         '        try:\n'
         '            order_id, avg, filled = self.executor.place_buy(symbol, token, qty)\n'
         '        except Exception as e:\n'
         '            self._alert("BUY_FAIL", f"{symbol}: {e!r}", "error")\n'
         '            return False\n'
         '        # bounded synchronous fill poll — a 09:30 scalp cannot wait minutes\n'
         '        fill_px, ok = float(avg or 0.0), filled == qty and avg\n'
         '        t0 = time.time()\n'
         '        while not ok and time.time() - t0 < FILL_TIMEOUT_S:\n'
         '            time.sleep(FILL_POLL_S)\n'
         '            try:\n'
         '                st = self.executor.get_order_fill(order_id)\n'
         '            except Exception:\n'
         '                continue\n'
         '            status = (st or {}).get("status")\n'
         '            if status == "COMPLETE":\n'
         '                fill_px, ok = float(st.get("avg_price") or 0.0), True\n'
         '            elif status in ("REJECTED", "CANCELLED") and (st or {}).get("found"):\n'
         '                self._alert("BUY_DEAD", f"{symbol} order {status}", "error")\n'
         '                return False\n'
         '            # found=False → PENDING, never rejected (executor contract)\n'
         '        if not ok or fill_px <= 0:\n'
         '            self._alert("FILL_TIMEOUT", f"{symbol} unfilled after "\n'
         '                        f"{FILL_TIMEOUT_S}s — abandoning entry", "error")\n'
         '            return False\n'
         '        # recompute exits off the REAL fill (ledger #1): same distances\n'),
    ],
    'backend/app/engine/emc/ember_engine.py': [
        ('    def _settings(self) -> dict:\n'
         '        flat = self.gm.cfg() or {}\n'
         '        return {k: flat[k] for k in core.LIVE_KEYS if k in flat}\n',
         '    def _settings(self) -> Tuple[dict, bool]:\n'
         '        """-> (what Settings can change, could they NOT be read? Then these are the built-in ones)."""\n'
         '        flat, unread = self.gm.read()\n'
         '        return {k: flat[k] for k in core.LIVE_KEYS if k in flat}, unread\n'),
        ('        self.saved = self._settings()\n',
         '        self.saved, unread = self._settings()\n'
         "        if unread and self.gm.day_waits(now_i):            # ── ONE_READ_20270101 ── (the day is set up once, with the user's settings: a second time after 09:15 would mix its option prices up)\n"
         '            self.boot_at = now_i - BOOT_RETRY_S + 5\n'
         '            return\n'),
        ('        self._choose(now_i, listed)\n',
         '        self._choose(now_i, listed)\n'
         '        if unread and self.ready and not str(self.refused or "").startswith("DAY_REFUSED"):      # ── ONE_READ_20270101 ── (a day that is given up stays that, also after the next start)\n'
         '            self._refuse("CFG_REFUSED", "its settings could not be read when the app started. The open trade is sold by its rules, nothing new is bought. Start the app again to change that", "critical")\n'),
        ('        (lots, tag), was = self.gm.lots_now(), str(self.refused or "").split(":")[0]\n',
         '        cfg, unread = self.gm.read()\n'
         '        if unread and self.size["tag"] is not None:        # ── ONE_READ_20270101 ── (as they were: the built-in ones know no DTE × lots)\n'
         '            return self.size["lots"] > 0\n'
         '        (lots, tag), was = self.gm.lots_now(cfg), str(self.refused or "").split(":")[0]\n'),
        ('        new = self._settings()\n'
         '        if new and new != self.saved:\n',
         '        new, unread = self._settings()\n'
         '        if new and new != self.saved and not unread:       # ── ONE_READ_20270101 ──\n'),
        ('        if self.ix not in new or self.refused or m > self.last_m:\n',
         '        if self.ix not in new or not self._can_give_up() or m > self.last_m:\n'),
        ('            self._give_up(f"no option prices of Sensex since {hm(new[\'S\'])}")\n'
         '        else:\n',
         '            self._give_up(f"no option prices of Sensex since {hm(new[\'S\'])}")\n'
         '        elif not self.refused:\n'),
        ('            self.gm._alert("SPOT_MISSING", f"No option prices of NIFTY since {hm(new[\'N\'])}: Pause and Trend wait for them. They come back by themselves when the prices do.", "error")\n',
         '            self.gm._alert("SPOT_MISSING", f"No option prices of NIFTY since {hm(new[\'N\'])}: Pause and Trend wait for them. They come back by themselves when the prices do.", "error")\n'
         '\n'
         '    def _can_give_up(self) -> bool:\n'
         '        """── ONE_READ_20270101 ── No refusal stands yet, or only the one for settings that could not be read: that one ends with the next start, a day that is given up does not."""\n'
         '        return str(self.refused or "CFG_REFUSED").startswith("CFG_REFUSED")\n'),
        ('        if self.ix == "S" and waited >= 60 * QUIET_M and not self.refused:\n',
         '        if self.ix == "S" and waited >= 60 * QUIET_M and self._can_give_up():\n'),
    ],
    'backend/app/engine/emc/ember_manager.py': [
        ('    def lots_now(self) -> Tuple[int, str]:\n',
         '    def lots_now(self, cfg: Optional[dict] = None) -> Tuple[int, str]:\n'),
        ('        c = self.cfg() or {}\n',
         '        c = self.cfg() if cfg is None else cfg\n'),
        ('    def qty(self, lot: Optional[int] = None) -> Tuple[int, int, int]:\n'
         '        lots, size = self.lots_now()[0] or 1, int(lot or 0) or self.INDEX_LOT        # (the engine asks for no option on a day of 0 lots)\n',
         '    def qty(self, lot: Optional[int] = None, cfg: Optional[dict] = None) -> Tuple[int, int, int]:\n'
         '        lots, size = self.lots_now(cfg)[0], int(lot or 0) or self.INDEX_LOT      # ── ONE_READ_20270101 ── 0 lots: open_trade buys nothing. WAS: 1 lot\n'),
    ],
    'backend/app/engine/signal_router.py': [
        ('from app.risk.strategy_max_loss_guard import (\n'
         '    check_strategy_max_loss,\n'
         '    resolve_execution_mode,\n'
         ')\n'
         'from app.event_bus.inapp_events import record_alert\n',
         'from app.risk.strategy_max_loss_guard import check_strategy_max_loss\n'),
        ('from app.risk.execution_modes import resolve_execution_plan   # ── FLEET_MODES_20260923 ──\n',
         'from app.risk.unread_settings import mode_to_trade, settings_to_trade   # ── ONE_READ_20270101 ──\n'),
        ('        Resolve PAPER vs LIVE for THIS entry via the hardened resolver. Returns\n'
         '        "LIVE" only on a clean, explicit LIVE config; everything else → "PAPER".\n',
         '        PAPER, LIVE or OFF for THIS entry. "LIVE" only on a clean, explicit LIVE (PAPER_LIVE resolves LIVE here; the paper twin is\n'
         '        booked by the persistence layer). OFF is a real state: no new entries (FLEET_MODES_20260923).\n'),
        ('        If the strategy is CONFIGURED for live but the read was degraded (so we\n'
         '        defensively dropped to paper), fire a LOUD in-app + Telegram alert. A\n'
         '        live strategy silently going to paper means missed live trades — the\n'
         '        user must know instantly. (The opposite, the old behaviour, silently\n'
         '        went LIVE and punched real orders; that is the failure we are removing.)\n',
         '        ── ONE_READ_20270101 ── (DEF-461) Settings that cannot be read: no entry on this signal either ("OFF"), and that is said once\n'
         '        a day. WAS: meant to be PAPER with a loud alert, but the alert could never come (the loader gives the built-in settings\n'
         '        instead of an error), so a LIVE signal became a paper trade without a word.\n'),
        ('        mode, degraded = resolve_execution_mode(self.strategy_id)\n'
         '        # ── FLEET_MODES_20260923 ── OFF is a real state: no new entries (the resolver folds\n'
         '        # OFF into PAPER, which used to paper-trade an OFF strategy). PAPER_LIVE\n'
         '        # resolves LIVE here; the paper twin is booked by the persistence layer.\n'
         '        if not degraded and resolve_execution_plan(self.strategy_id)[0] == "OFF":\n',
         '        cfg = settings_to_trade(self.strategy_id, symbol)\n'
         '        if cfg is None:\n'
         '            write_audit_log(f"[ROUTER][{self.strategy_id}] SETTINGS_UNREADABLE {symbol} ts={candle_ts}")\n'),
        ('\n'
         '        if degraded:\n'
         '            write_audit_log(\n'
         '                f"[ROUTER][{self.strategy_id}] MODE_DEGRADED_TO_PAPER {symbol} "\n'
         '                f"ts={candle_ts} — config indicated LIVE but could not be read "\n'
         '                f"cleanly; routing PAPER this cycle (NO live order). Fix the "\n'
         '                f"machine\'s config/disk issue."\n'
         '            )\n'
         '            try:\n'
         '                record_alert(\n'
         '                    code="MODE_DEGRADED",\n'
         '                    message=(\n'
         '                        f"{self.strategy_id}: execution mode could not be read "\n'
         '                        f"cleanly — running in PAPER to avoid an unintended live "\n'
         '                        f"order. Live trading is PAUSED until the config reads "\n'
         '                        f"cleanly again. Check this machine\'s disk/config."\n'
         '                    ),\n'
         '                    severity="error",\n'
         '                    strategy_id=self.strategy_id,\n'
         '                    symbol=symbol,\n'
         '                    mode="paper",\n'
         '                )\n'
         '            except Exception:\n'
         '                pass\n'
         '            try:\n'
         '                from app.api.telegram_api import notify_critical\n'
         '                notify_critical({\n'
         '                    "message": (\n'
         '                        f"{self.strategy_id} execution mode UNREADABLE — running "\n'
         '                        f"PAPER (live paused). No live orders will be placed until "\n'
         '                        f"the config reads cleanly. Check the machine."\n'
         '                    ),\n'
         '                    "severity": "warning",\n'
         '                })\n'
         '            except Exception:\n'
         '                pass\n'
         '\n'
         '        return mode\n',
         '        return mode_to_trade(cfg)\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_engine.py': [
        ('        flat = self.gm.cfg() or {}\n'
         '        self.live.switches(flat)\n',
         '        flat, unread = self.gm.read()\n'
         '        if not unread:                                               # ── ONE_READ_20270101 ── (DEF-463) else as they were: the built-in settings have all four on\n'
         '            self.live.switches(flat)\n'),
        ('                                lot=v["lot"], note=note)\n',
         '                                lot=v["lot"], note=note, switch=f"{a[\'leg\']}_on")\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_manager.py': [
        ('\n'
         'from app.engine.snx_v1.sphinx_orders import SphinxOrders\n',
         '\n'
         'from app.engine.snx_v1.sphinx_feed import minute_of_day\n'
         'from app.engine.snx_v1.sphinx_orders import SphinxOrders\n'
         'from app.risk.unread_settings import left_out              # ── ONE_READ_20270101 ──\n'),
        ('SAVE_S = 30.0                      # ── SAME_STRIKE_20270101 ── a real trade that the trade book did not take is tried again this often\n',
         'SAVE_S = 30.0                      # ── SAME_STRIKE_20270101 ── a real trade that the trade book did not take is tried again this often\n'
         'READS, READ_PAUSE_S = 4, 1.0       # ── ONE_READ_20270101 ── a buy asks so often for settings that cannot be read, a second apart; then nothing is bought on this signal\n'),
        ('    from app.config.strategy_loader import load_strategy_config\n',
         '    from app.config.strategy_loader import load_strategy_config_ex\n'),
        ('    load_strategy_config = None  # type: ignore\n',
         '    load_strategy_config_ex = None  # type: ignore\n'),
        ('        self.cfg_fn = cfg_fn\n',
         '        self.cfg_fn = cfg_fn\n'
         '        self._mode_was: Optional[str] = None               # ── ONE_READ_20270101 ── the mode of the last reading that came through…\n'
         '        self._unread_since: Optional[int] = None           # …and since when the day could not be set up without one\n'),
        ('    # ── config / mode ──\n',
         '    # ── config / mode ──\n'
         '    def read(self) -> Tuple[dict, bool]:\n'
         '        """── ONE_READ_20270101 ── (DEF-463) One reading of the settings file -> (the settings, could it NOT be read?). Then they are the built-in ones, PAPER with 10 lots\n'
         '        and every trade switched on: fit to be shown, never to buy by."""\n'
         '        if self.cfg_fn:\n'
         '            cfg, unread = self.cfg_fn(), False\n'
         '        else:\n'
         '            try:\n'
         '                cfg, unread = load_strategy_config_ex(self.SID)\n'
         '            except Exception as e:                         # (what stands in the file is no settings; or there is no loader, _DEGRADED)\n'
         '                cfg, unread = None, True\n'
         '                write_audit_log(f"[{self.TAG}][SETTINGS] {e!r}")\n'
         '        cfg = cfg or {}\n'
         '        if not unread:\n'
         '            self._mode_was, self._unread_since = self.mode_of(cfg), None\n'
         '        return cfg, bool(unread)\n'
         '\n'),
        ('        if self.cfg_fn:\n'
         '            return self.cfg_fn() or {}\n'
         '        if load_strategy_config is None:\n'
         '            return {}\n'
         '        try:\n'
         '            return load_strategy_config(self.SID) or {}\n'
         '        except Exception:\n'
         '            return {}\n',
         '        return self.read()[0]\n'
         '\n'
         '    @staticmethod\n'
         '    def mode_of(cfg: dict) -> str:\n'
         '        m = _xm.normalize(cfg.get("trade_execution_mode", "PAPER"))\n'
         '        return "LIVE" if m == "PAPER_LIVE" else m          # the paper twin is booked by paper_trades_repo\n'),
        ('        m = _xm.normalize(self.cfg().get("trade_execution_mode", "PAPER"))\n'
         '        return "LIVE" if m == "PAPER_LIVE" else m          # the paper twin is booked by paper_trades_repo\n',
         '        """── ONE_READ_20270101 ── While the settings cannot be read: as they said it last. WAS: PAPER, so an OFF strategy came on, and a KILL that waited for an order was forgotten.\n'
         '        (A buy does not go by this: _settings_to_buy.)"""\n'
         '        cfg, unread = self.read()\n'
         '        return self._mode_was if unread and self._mode_was else self.mode_of(cfg)\n'),
        ('    def qty(self, lot: Optional[int] = None) -> Tuple[int, int, int]:\n'
         '        cfg = self.cfg()\n',
         '    def qty(self, lot: Optional[int] = None, cfg: Optional[dict] = None) -> Tuple[int, int, int]:\n'
         '        cfg = self.cfg() if cfg is None else cfg\n'),
        ('    # ── entry ──\n',
         '    # ── entry ──\n'
         '    def _settings_to_buy(self, symbol: str) -> Optional[dict]:\n'
         '        """── ONE_READ_20270101 ── (DEF-463) The one reading a buy goes by: LIVE or not, how many lots, and is this kind of trade switched on. WAS two readings: when only the second one failed,\n'
         '        a real order of the built-in 10 lots went out; when only the first one failed, a LIVE signal became a paper trade without a word. None = the file cannot be read, also not in the next\n'
         '        three seconds: nothing is bought on this signal, and that is said (left_out)."""\n'
         '        for n in range(READS):\n'
         '            if n:\n'
         '                self.sleep(READ_PAUSE_S)\n'
         '            cfg, unread = self.read()\n'
         '            if not unread:\n'
         '                return cfg\n'
         '        left_out(self.SID, symbol, was=self._mode_was)\n'
         '        return None\n'
         '\n'
         '    def day_waits(self, now_i: int) -> bool:\n'
         '        """── ONE_READ_20270101 ── The engine is to set its day up, and the settings cannot be read. True = it waits, and asks again in some seconds. WHY: a day on the built-in settings has\n'
         "        kinds of trade in it that the user has switched off. False = a trade of today is open (the app was started again) and it has lasted ten seconds: the day's rules have to sell it, and they are\n"
         '        the same whatever the settings say; the engine then buys nothing that day. (Stop, target and timed sales work in any case, and an option of an earlier day needs no more.)"""\n'
         '        if minute_of_day(now_i) < 9 * 60 + 15:\n'
         '            return True                                    # (the ten seconds count from 09:15 on)\n'
         '        self._unread_since = self._unread_since or now_i\n'
         '        if self.late is None and (self.pos is None or self.pos.carried):\n'
         '            left_out(self.SID, was=self._mode_was)         # (said when it lasts a minute)\n'
         '            return True\n'
         '        return now_i - self._unread_since < 10\n'
         '\n'),
        ('                   note: str = "") -> Optional[float]:\n'
         '        """Buy one option. Returns the fill price, or None when nothing was bought (each refusal alerts)."""\n',
         '                   note: str = "", switch: Optional[str] = None) -> Optional[float]:\n'
         '        """Buy one option. Returns the fill price, or None when nothing was bought (each refusal alerts). switch = the setting that has to be on for this kind of trade."""\n'),
        ('            mode = self.mode()\n'
         '            if mode == "OFF":\n'
         '                write_audit_log(f"[{self.TAG}][MODE_OFF] {leg} {symbol} entry ignored — strategy OFF")\n',
         '            cfg = self._settings_to_buy(symbol)            # ── ONE_READ_20270101 ── (under the lock: a KILL that is over by now has set them to PAPER)\n'
         '            if cfg is None:\n'
         '                return None\n'
         '            mode = self.mode_of(cfg)\n'
         '            if mode == "OFF" or not cfg.get(switch, True):\n'
         '                write_audit_log(f"[{self.TAG}][MODE_OFF] {leg} {symbol} entry ignored — {\'strategy\' if mode == \'OFF\' else \'this kind of trade is\'} OFF")\n'),
        ('            _, lot_size, qty = self.qty(lot)\n',
         '            _, lot_size, qty = self.qty(lot, cfg)\n'
         '            if qty <= 0:                                   # (Ember: DTE × lots is 0 for this day)\n'
         '                write_audit_log(f"[{self.TAG}][NO_LOTS] {leg} {symbol} entry ignored — 0 lots today")\n'
         '                return None\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_orders.py': [
        ('        does that; after a restart, or when that watch is over, this does. -> is it time now?"""\n',
         '        does that; after a restart, or when that watch is over, this does. -> is it time now?"""\n'
         '        if self.killed is not None and self.read()[1]:     # ── ONE_READ_20270101 ── (the settings cannot be read now: asked again in a second. WAS: taken for PAPER, and the KILL was forgotten)\n'
         '            return False\n'),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('_k("cfg", "error", "{N}: settings could not be read", "It sends no real orders until they can be read.", SET)\n',
         '_k("cfg", "error", "{N}: settings could not be read", "It sends no real orders until they can be read.", SET)\n'
         '_k("cfg_back", "warning", "{N}: settings can be read again", "They could not be read for a time, so it may have left out a trade. It goes on at the next signal.")      # ── ONE_READ_20270101 ──\n'),
        ('    "cfg": "MODE_DEGRADED TSG_MODE_DEGRADED", "cfg_day": "CFG_MISSING CFG_REFUSED",\n',
         '    "cfg": "MODE_DEGRADED TSG_MODE_DEGRADED", "cfg_day": "CFG_MISSING CFG_REFUSED", "cfg_back": "SETTINGS_BACK",\n'),
        ('    (r"config unreadable at entry time", "cfg_day"), (r"config (could not be read|unreadable)|execution mode (could not|UNREADABLE)", "cfg"),\n',
         '    (r"config unreadable at entry time", "cfg_day"), (r"config (could not be read|unreadable)|its settings cannot be read", "cfg"), (r"its settings could not be read.* can be read again", "cfg_back"),      # ── ONE_READ_20270101 ──\n'),
    ],
    'backend/app/risk/strategy_max_loss_guard.py': [
        ('                       returns degraded == False (normal, silent).\n',
         '                       returns degraded == False (normal, silent).\n'
         '                       ── ONE_READ_20270101 ── (DEF-461) In practice it never is:\n'
         '                       load_strategy_config gives the built-in settings (PAPER) for\n'
         '                       a file that cannot be read, and raises nothing. A new trade\n'
         '                       asks unread_settings.settings_to_trade() instead.\n'),
    ],
    'backend/app/trading/trade_state_manager.py': [
        ('from app.config.strategy_loader import load_strategy_config\n',
         'from app.risk.unread_settings import mode_to_trade, settings_to_trade   # ── ONE_READ_20270101 ──\n'),
        ('        tp_price: float,\n'
         '    ):\n'
         '        cfg = load_strategy_config(self.strategy_id)\n'
         '\n',
         '        tp_price: float,\n'
         '    ):\n'
         '        cfg = settings_to_trade(self.strategy_id, symbol)      # ── ONE_READ_20270101 ── (DEF-464) the size of a real order, and is it still to be one: from one reading that came through\n'
         '        if cfg is None or mode_to_trade(cfg) != "LIVE":\n'
         '            return self._skip("SETTINGS_UNREADABLE" if cfg is None else "NOT_LIVE_NOW", symbol, entry_price)\n'
         '\n'),
        ('        tp_price: float,   # BELOW entry — prev red low\n'
         '    ):\n'
         '        cfg = load_strategy_config(self.strategy_id)\n'
         '\n',
         '        tp_price: float,   # BELOW entry — prev red low\n'
         '    ):\n'
         '        cfg = settings_to_trade(self.strategy_id, symbol)      # ── ONE_READ_20270101 ── (DEF-464) the size of a real order, and is it still to be one: from one reading that came through\n'
         '        if cfg is None or mode_to_trade(cfg) != "LIVE":\n'
         '            return self._skip("SETTINGS_UNREADABLE" if cfg is None else "NOT_LIVE_NOW", symbol, entry_price)\n'
         '\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/bb_v3/test_beacon_one_read.py': ('5c40c93e682ef185', False,
    ('c-o~{|8Cnx68>LLv1L${Y-pO4tmMK*Jvg!43+juD*h#Js1cDM*63-N=lB?J{!$2OQ&u|ZxC%JECmlUPMPVP?d4{?9Y&dkpD%?uxXcet*~!%3PS%KU>^ZPcR3d!0vO5>KyWo*c%j6=vpXE)OS@=tJ*N$x1~N8BdEmDsmZ>GEThJMtu7Cr}*^e'
     'NBoHM*Td+|@c1O^`rW5~;0N`DeR*<l)DK*7GCVyvdeU>m<;w%Cro{)o-|c_;_;37s<_h0`67b({=Ml7d!RP%@39X8V^F+j=l1iodyb`lClR_<GC8lwn7fMW|AiYA7<`|b)iS3DAlE`VA$O`)>>y0Zg!Yfo<DpAb%A&F@M8?F~5ITosn6DiV4'
     '6f2o~;u354%#_67q)fmSE)=Cx#bm=$;5ukrT<0Pyu)P#Ejn3kArm9d>`Azg8(C(~OixiJ7ce-@+bRiaT#j=)h9?xY7c`MRW6@^1;l*RQyd>wDZ-_HL&bVXi>T&nA$yyEYZvbd5ZzRC|cy;ih@Djs`P)c5^g-*zWmt_tW;ZK}?!ESB(?k}6%o'
     'BYJ|K^~@?(i!7bg6TjiH)4@KECcHGSWT|Z5#RZf$P1;dJu8ktcD`iz=AEfPIZ7FkAje29p>1er7)zhka+LhjyTv;D`Haxv_1%BSXreJf$@J3GEZ3OAhBY5qPI26Mpzbk~DDq5f~K<)Y(*I!o3sr}GWhW+NX{Z_|pC5GawpFI_tz+cAYl~f#*'
     'DXGK(IVp-O=QDTQtASDW_-y#*^1>A_&(2@|N&s-hbRnmR8M?Kon7Lw^=4&Ng0h_DO_3Cs^j(>+Y-=B*C@38^&BUkiX(S7Q;`$K)_Tg;BdYOM%RlVUwzD8i-xEbKq~Ng$ws>nsD-N@=DUw?Quqo@p+?!%^r5os;3qS0}?0=oKrQwX|4@1y!8R'
     '+4(P+8I3zbZ}{4~E>oBruai_oSuw{9<~=wPNa%DriJTD;*poOJye4>yD$S>IKmw0^2wdkX%?9;}k3|nryetx|ID7SOhy}@jHIO%E|BpXTXLBd)kinK^U22XH<vIsV<RbBa!^F;Ap&W8-Au06W5ej5PDX1gO{wi`YEpRkgkM8{*cJpv5WTfm-'
     '<~9j0&Epi(uT!<q1T|$z>_Lw4Ca8!ACvsMl(qnB8ey$nFH5BaDT2-23V`bEUVZ0@skqS7SY}Yo^=hC}QSAcXgFl-OtL~%m`Z4KBuRB<uRR>qAt&177fJvD}H>&1)cUC$yv-&$FrDk~I7A{Lt!NdSJWQlNqE2vhXW+{vAmq`ARkHyPnq2od;k'
     '=$*z_@>e|Aj2b<;WM{Y{;uVv1nkDw_oy(i_idC6TX@3?kCkYbPW*PFV#}hW54Ge9^`F3h}+6(mgo;Iq$tt>s*5zTTO2DihFL~vV|@OgkHUB-RVIX!WXAOfZgqEq7{E^}E`AfY6kDrfI#Z3-z+Wm2wiz8R=(4(Wzs1$sAxV=2p6?J2;f(h^DY'
     '5fJ2$JN!)Wi>oV{*iq~1^N~Lmj|a{6p9jJKu(c%MB{eXgZ&yDTTeJqvhEl3^nN!?n1a^i40}*F6iaI+XLdynPJsz$PVA@FxQ|KMKgxG4ptg$r+0pzK4dS%z=G&7Bd21Zw-XB~B9r=h8Jj+|gGji1cAkzKjs4~H>@ZxJ2{S*@F^kW)!STrOqO'
     'L}@58ncJhAEf|S50cUIU;ze&fdU1Y!ITpOfqS>3V^I)WE6_<>uutr6$5S#y7QD^OfFXtSzF?i)fW?Oq@CF0GT1}XtJYYGfdm#L6LoKg=ck5fe}2l29=ul?&bJXx21TwoNq=?BV8&J+4}!~hWvv)}$s*~oXsERa&H?I6@fhNz}lTvgVXR$I`^'
     ';#E04g3Rn%7z}sKUK5(vWs%QydaJ4QiWDp3d@k*PJoQ*~TUeqMVD%02E#|wd)pmZL;>gPe)G2Zln2fNMBBrk(SxcJXS!R_Kr!oGvQ)a(!IXj|P@d{Nb^etJFl67T+NK9F~gV}m4zJoV7t&Vquq}$+Uz9LgbK<$p79pXcM9KP7JuGvJ+wORM)'
     'bkmrp=%?)C(3ye5n{^)Abxq@QQ!>~#Dkze)y>VBc>WX$Y8--lO-W#n?C|c17aRb1Wd!7HeJ82RvmjhtecC1nmt}E^ns`Ov*e^GZG6tbuTHYlP{!)j+i6v`?c*9-gs2^4gmDhO*;oF<me0&J$M|FQb4JyLMC*{`&G>+{_BS>O;4^6t8b(xMJT'
     '{{g=|CBHPb>~aEFR_1l<M$j}SpkiLHLQ@9OdOadGQq^#ddG0~;iKFS1jixAKKAX|(^T6%RDC~|~bcxHpqv_ji{<SRUP6N5v7T|UxSVstnsiVY1NHLqifjXWZawCWWJ<otqM`YsE<lxr&e#Nl}I7L3Bo`<4@9RsPl=!P0wqBO45afiLE<G|n!'
     'zk$PJ#(?~r^{-U1idIuK=zG4gVN{|(P3!=n0Ya#<h-(Yb!67{(eU+Pfhzk6DA{qaGM&}w-$Vt$Q(AWR|LAY%riZ?Lus47$k(1;2zcrNh2cgSbCc3GRIV6Nx)$?PKkMi6bwnQqg3oS&Xr58U=&w#kt6!Ro!lwuh{3m%(pH7_TCpDFO<Ort>_`'
     'LW+n5aa5B$4R&^jmImsuY-O^YH1-vnf8MiM^G8ELK|e&gH=-!JXxaC>gF3^RRX3HYrjajtqR=Ln=&W0BigtieL7PleMaFM|s8gr+Kjj+I?AwyE{15U5{U!ufsC~wq>U74W()<pw(MmG4i<n>bst0(`x)`3F?bH%nMzjt9QYa%@7iZ`1>E8cw'
     '{%-h&zFeGH`bw7Gs;KHVZTD8_Rg13Xb{a_2c_Udi7@+Q)Jfa(NdPl|^Ie}NL!g6GndsU8$#%W4z=3;5<mkxFVY<iz$AyvAJ^|n#>?4l+0CR0PS#<pH|zEp6ScON7O_nu@jLIXKwn!kL1KE9^~n-^5{-`+JP7jiRq#Pmw5?{bJf!>3hN?FYCi'
     'k;r%3w+aYooJs*rp0?<v$^Zk~3QGAp^R`zJ^>)6gawG15gvYFIQ>E2X_Ek6v{a&L2zt7k<5!(adiV=xJq?(&=Wgpih(HZDccUZ0GQ5XbVv&GzT#iQ<6Ur|h+)cMd9we;2v^64yuI)1|7ev*F@Ft~T4S5tb<QObeqJ_z`}skTsP#T9QZ2<e(D'
     'bl?;03GntUt9R!#e45J}#l+uGA}QWyENc^ZDOH?}MI3Qm9yen_$Q!6c*B~8Hj=<#owDzQH(i@r3^=lir9;BgpQ6ynq3{eO31#`?>>?&SLO<;ACLjxLhKj}Bl*XGTU?tAKY=XGgCg%oiH9kau3IE>A%w0Z12m*3dDJpCnlGdz8JF+8!jmfsz)'
     're%trInFG{1d4`S12%mFERY=78`m|9_Fv;V(}<oPzd9S9gu((KNWAyY0?q2sqwxzS2lHK1h;@8+CVo4<AZ46(#~pmO)JOM=u_(&nv?$`9E{doZjv`A_0=)_+ma=t+>~#JEZ{U{K')),
    'backend/app/engine/emc/test_ember_one_read.py': ('2196e081424e216b', False,
    ('c-p;M|8C>P5&mCKvE`vCd8T=kZ29h#D1~#DlS3TeHP#g^41u7emBm^j6_PqxH4Nk-3iJ*7B7KuQNxzxh<q!R^oh#ZyB1`0QcXsBRnQvzK;&-o>S^8=i#jj-iSuEE1G>MNIFT^k$-O70UDqJjZ=O&8fD>)y%%4L=Zaz2!4ki;@bWjOX0Yw_zZ'
     '{}8|a;}`rVK3w*KpL(ZfLCbHw_M3jw+_3v+hsW)vE6#f7hsP&Jj_AKT#Aq6P==(?hufO~Yf8M&n_fLHOJm$|ff4*+KfLJ|R`VW~<B8e~_i%?`T&!hMz6O(8rMLrF4F$&{2$;D6#60swq7}q66juJe=L&kCxjb(=Chs(7q!ZcapmjAZXY>U-Y'
     'st3m5T0}JQog8CKPOIf%nwtsd(RhqClZhGal1vbEH6>X>k*DEU(iF);#-8Y76iXS=!jNqyphuUb6vH*o0+nNj$to7J1P`aermK^1Im@$-$l|-;b5j{2TTCPTtXRUOg-25{4KpQQ7>75ku?0z;CyC=hy8bjxR)^sVyZipbk3Cn!iHK#sO43{Y'
     'K1`Eanc}PbjP;G6DTMLZ48kDgx8bA_%@+y8$kth7k|uKql}~5UQ0VI)@l)N%*9(|NU%tZMnY;|=GFyZr*=XQ-j~?}+IFo5^11(ve+Vr>`1f<^}aJ*Dz$?UVV9gIz7oM+cZ1IK9?At14*B=#V&SCQC&D-%8OoPRH%vY*3_=pFklA#8)ud6?eH'
     '{3{XVgivLVysmg)A<c3}?fFT8wBV-~y`TD5u6TFx;oT3eIRELrD=t2K=ZgOKpYZXiM?iIf>SzYcj;3-1qfV#uIbfEoGJG!MZNYb_MM2H0LakIy|2L^+Yll1LHb61^yy%_xUGeFX0)#7icXH&Gu3n$L@$H9C-+kW~UF_Uug;-6$)ATJ@96RDm'
     '{=HD<0&d14i*91V|3qL?9|0<f;S&@Z;4u&>%c3OC5Nsw%D)~8j3d18<9RUY1V3ap5Puh^L?_GT8Ut5>fpwVcI<%FiOVWupKM~DN<IFDwqT{!Mua$uMzW7)MX-v7CWy~sOrb(zbq?YQFQ%hBY<=`=`W%d+|^e2|4Rl9FT`do-OLyCQcWz&Mcv'
     'MZ_P{HFSx{63zZ7Vn~YB5$o9hb_YujB47?68qaeelnB5#VT9RNQ9f1iYs52ga8^pB5I9VdThfWrlE)I$HZUCxisG@ngJi2|k|CZha#rb$%qbi#(r84BAAVy3nyWK_Yj%;Th#clxY$$`5h$bX5q$R~EJ<-3Ow~7`B4Sa!s=8a}DO!WojVYN$e'
     'u-b0}MBD29_%8T!(;{2kTeBq3td2mIvv}J9HZ@w(W&*M#ZqXlYw+A(qLb%6j)U)44teC!c9^T3y@S}3w(^{iHe37+-3$t)O93wxi=N&bWZ`k;)V}<QF*Z$y{PW$?(scgimc13^{IHV9-X?lVq?JY^W&~TEnhgQ_Vt2;{Wxo5^Ip@3iy3J4}K'
     'X4O~7K+kkdPKcb7DArTP${9q{Fpc4jh`r-zl&hs_g=?Y{a5(x+J{M-Ua%=}qiHDdJbI?_K@^bM_SE!Iu8PVhsI?{Yyj{VwPI}puccq;Q{8WZYgHr$V$f!z=bx#m%)1^^n?RkHDAII+#DM@)mxUvh}>vc)XQZR@~tt~*Uk^>Q9A>?qE42&vw0'
     'c98GP;~ZJ^f?7CZTH2b9M#~s6%bsh^=yBIJlE%-Dfa3~$3-E)ytzy&+>D5euq&v1ZCrGcgKa6H!mRSRpkmxd=OxHmk&80Pfuyo}v$|(_KNn9I9m-RR$OG;8uO0ymE^ZFPPCrsyZTzE!D%w%j|-|@3|^emj39<;6j+QId=A3pR4f}gSI?%lw7'
     ')H{-Rwl3WcDZL}^C)WMq0htVrz7X9mUFGE#G-1yhQRw@4is16_l<z5J&N(J@jGxD_?3YnsOIdyuA~3@tZ0p-ke}$7CiI)P2$r;pqoqUG!lFFo@#O=1FQ!07(IF|teT`&hD?cQ50Z1zaUGG-gLwZZK1%tXlzrh-)FiYB-%d={3<AVU(Xj5H=4'
     '?#;Ut#fQoAW}2&9bFYPeP^cC5ef+SI4t6Fn$8rmtD;w!#6_eYe=CI9OXhM6;Dov0np*W=|GU+X&FN|-b-6WMAh*l+_&<NzJH4UQsE$G^>+}{kXrMhXaHFax%MM&TX>=bz-#GG3!s1^Xv5ORjBc^=~PQS+F8i*Ny6kL{#;97#DVr>ueaT~{au'
     'GN?@wmEnRTFzxgj4omuUC?Tj-@WrOv#aL3c&7yw|ozQ*qOG?5HE!A}RVU>gH3M(w(f#d)owhd-WGnEE))vB&$k7}0d4m1C~03|J3C_lM&;*!U3BQER;Qo&RSHCPpe1hQqu9+^ddhx!v!u#qQ%Bdt;CAq*%TQ3W}hagm5@1<nJWNbBVZIcgS0'
     'V@sto-lnVmu=rmF!!LnYL{4$L6GwgpM+r8`7}^_9!E~<%I+Q-1&#fyHzg7|ydNif|pls(bQK6)<yvsG8M2szEsX~$Pte}i<*u1wuF$@C5F#f4`{^_cBX3;%TGnI`rCY2KyaqM_ZYBRE|ZJqUd!PO7%KU$6fX?3p(TD0^Xkq79kd|;rEOpmde'
     '>M-7da0%Xuyy}M*%q^-up6@X*x5%)NMEv`oN_z;KK8sz(Sa53AqFa!3suUDh^@@z{WJw*5A-v&McNS{i!S0~YPSh|zgj$MBGz~vXTBst5vlraF9cI9lbiE5%m8J|<63c~pY8z#b64_dE^N$ZWMbY=>$)-2t;`idjS7979vI!?U_F)`OQONXN'
     '9d&7c-PR*^Iie+Wji|azMU<$gYTk5cLQb5ljFI9_wI{{!t*D?3M_abgYS$Hpq6|cHY|ej8zCd8(HdpZr1f3Fr+9uKf*5tibuxy4><hxeI4|_sO<<q2WR@i!Rch}TzF^R#ssT=m$j7xhCU#(4p6&(N?c8t4i-=U<L(?{(lg}~;vEg!KVO=s;j'
     '8$~HzwA1z}qVpOZLe1ZnS-!ie*wMwbQhgHF@`*N|C;B9y>Fp8pVQUCTO@@hUz@W1dQjG3>R18(O?oQ+HGk0OiS^}pFD$K&RJ56eaJKDRs01<T)wBK0Fiyk+2+ju7r-|)__b!D^PXl-LO>WrxPPD<j5c`w?IY{bI2rKh&vbdLOvmOtMxV#Nz>'
     'SaOvtXJbMH6|?&t(lLQIWaIB+0u=+&Iw~K8<MpNy)i&<$t~;$kC1ipDJ<#p@N>y%I&cn8I7Bef}MDsk?6WjYeu`teV5Bqr;Nh(Hq-fEi6WI)sQydN>!rKQ`Nx?(!NIPC{#z4Oyg7Z8Z5RVE;l370Z=s4iv+U`4x_MW3a|Ghg3PJ*n;#7o1W('
     'iZk^*RF_PMT9!i#>Yt!R4wGRHoWpE;a&ah%X|d6!JbXKN0)(KLj33=UQ?N<6@wde#HBuB%DC@3^v`f9a2(Dhlh3AEX$DH_iQJ{z-8!2Ebp3uZBi(RKSTR}oU>C)&5OMeF1nqM3WU<KA2pUT9YO+}gFG-M-e)QUyn%tdo0$TgnHwvTs-UG$Gm'
     '{6~a8*-Sn)!k})XnX0P6ALda^jlyt}OLbS3(?tG21Qm?b*6ExlVm8mkAobN^Vy>~Or5;C4&Bp4IiTHF1rUD!telg?|M90vy%1x~wE~w7xFJ;CDXfX3p8(NYekeN2i@oPLY3gH}Ow-~ho3inA!ET8rPjv>;e=?8|oFRG8`R7ZKYnfS<r&~;?c'
     'b^LbQOy5xEDu<p}+<vDfkWJ<C!g`F9zh?4R08MYPNG7}J1Qp2hs+QC_BCBw?=CcJlBcvS{O2R6t{id<Xa%q7Xg6}WSdVdM}AI&~rTh4$Dx)<awRcF16ixTs;TB4TWpP^QKIrgpHI@|pyInI8I^wTBxpu1%s@;4adO_daE9%g8L`o0OvVNrDg'
     '$Ys$~IHEcyEl!*3217`i)yzgFQ%Avkh7{h)OdY_k>Q$NY9ijpx5akJmIQeJoSlOvDh5t1Gcr+Em+S$vfzm*0at*+mle;1f?+}TJd*LKK#^6<LFpGXY4Dk=)^fflqn4fZrjqdXdgGx|>H+S-ZOO5)j3WIqMUq8r*ivHnX0A{QCtv3<$m73jix'
     'E4L1=5;qKlOc%lK21Tsw%^ZQ%HeAH%u;3P%oS~$Tat-2DQg&2pk(7Egumu<Sin1~#siqs+mnXihW!E>Z&H?=Ms9B5Zy59>)Zy>2^c#$f4AYOAa9P_Opio4#4tH@W7Ec32+ywP|?>72RjPgJ(k>j4xj2+8g8YYUeZ8-1cJTiCrQI$PB^wjlY9'
     'rOm(GSCvljEI(o@ohMgn`3FTV;>N)iWxxUldY^j$xKpm=7E9G4gc_zd$e1L6zQ6p=EZ;N{V#~el9r)tg(0pyxo%nxiF};S7xOrW_d!o(^>QPzwMXcC_j+Bq}Q0_@T54w>;ug+8n_jXb>EGi4<JV^$Wn^Oe3WC&GOw8o<RD`7RZJDLXwnME`w'
     'G*h>-zT0ZN*QXQVnkYqbTZvb@qEyMQu4J6aJ9@W=&&T0$3GI$^jJ#V!C>glh$0sl1Ci*P1B6=(rt|oH&g{Eb!-wX(Im75kz;_yUOT7JRd=#iU5(K1?wmZT;Mi1}BAT9hv%MT}~GP3JhxPW!kdp6Y-$2{PVDd6pKsV%Xt#fNbke<mLbaY2n@q'
     '0(zeUV90{N>X`8Xik`a;{^u_2m8IYc@1qxDLZ^OMYpxHS2gi2yGz&TDmYvA$M5azzJJ!=D>d$CJvOHy5%hWmimPer;yH2Ir#<gz}KG7qI?TvH1t@+DNN_$sOF{&ws9#MC!7GKIW4~j(*b97FAVs(`_TZ+}~n08m3IN_d~f-t?+Mlg;mFs8#L'
     ';{ZUI@(ITiSKFb309(>HeR8_*z?8$mk#C}hChHqXnz}sZ*|M-=$JQ>rE6`MYr^eh^tA!;wK3iv}e=X?EK)e)3ida=6IK+vuthOvC8tdx9P!!+VL)qX`SkM*5hR<d7TUc$ittW=I+GgmRr(nlJw_*2RI79U{igKAZmg8>X-Pr~1XL;0b#dOh<'
     'REKEvmH@wg+9~Rg?OgW+UMtn)rZ+IsYG((^iA)YCPS#W=;5?uz{&51NK8eu{3SNcm#?Qh36TLc1PLq|G(Xpx7|0*Q!D|;r;r)kZn+DYe9d9rTCV(zDokhJ{1@dXXU@|<=S(koMoB-1bIC~A6dW$XDcnIV^1f3Y51&C$(N*rmF#@d~Ux3ez-_'
     'W8F^GOwE7B1DgGAEl^*#dV=gJ$>$!+KKFuUOn3{_F1po?T^ib6rNFEt9$ZpUXvds?67XzW*&{3avebrq<NHMmcJ4vp0h`WN+?QT$V#fK1pS^zMyryI7tn%gN%6r_V|F7Ohl+2Wd3F@lb7%1Gpl0F)cvB?&?4B`VI*Q}#c50*%{eya>G-?=0Y'
     'bQMQLvSZwaRFA20Z_5?QhfcU>=^Go;Cu&~Yb*iroou9tH=$!#(&>d;T`&$ylcF&{hSFC3JT@%#Piwp7b^s21R^}Afnt)YIS(ZIDJh=H~sU=9`p^yU(AG)1S@nMdzt+3I~Jr|}<y05;S')),
    'backend/app/engine/snx_v1/test_sphinx_one_read.py': ('6eb7dd283fc5fe08', False,
    ('c-qZe>vG#hmj17&=pa7=*c1$slASQ2r(}!rXd=lji%BNSuuu@$BoTrD1AvmaDplnnrfT0HFEVeECz*5U#*H8;C)wInSr!2_x=)|}&b3eT^Uq$alK91qAHI;`tyr$pSroPpJ{LFMXfDI?3vaoECsRL^FOu-yy=}foWs<tda^}Nj6iPRi-q>EQ'
     '#qYoVOZ@(?U*Vs4f7Nq8_D)XSmeYFWG@Yh?VD?WBkB*xSaoRgOJbKx-ME~s}w8qAVj^i|c|MfS=X&p6$<GchifRJk%sUhA-Zxn^X3&*0jxRJ5AS*^v*8pjeyf*(#rG!f}c`mso4n!=657X6vbu7np$;bH4QO#DDL=tb-V-V!j=FA@>mg(8T&'
     'v5Xru)@T+bGSnj^IE0^yiRTBxOYpt57)L<n-3(e`H=}5=T%|zY44+4lSa{)@hJ%-vGPFg{8_h%ly#=yJxkod?o}pnl0_sxg^De?qv6R5!--I9H45GV^o=6mr^<XgiDv>eFBJuwl-j8Cu2Xpol5yDd0K<AksCn+`MK7l%KD&s_r#@vP;c+G(j'
     'YP$f29Ilq|H=fIs_*_5%w*?H?;)j`+;&6%QkC}nUn2w13WX{N0g*az7TcPFpYr#a)i!zK>(-{z&Vo#n(V;Gt*?qH6AoWSraYC41N<yb_wFn{x+ch<LXxq&x_-krA=e}8}3YrwokD1nFZoIc;g(HxgHl=xPWg*Ks0Xc72y0XXm%%P3C8&q);O'
     '&&fJDn8eXSEWLCV_%}k`{{WW<2k_L!2eu!=vZbce5J?)F_|SA+gpBK2b}W-9xRs^_ZDSdx$)G*7tOGp+&}XX!VEXLMr9r6n#lD}<fkD4`9nm{-T0)qx9<WG>#!8W`0B1mv#Z!9{0gBj@i{8inbwj+pc>nfW&;p<dF5dSW;wno03E(AdfDrfr'
     'KxZ_QBUmyRHrb@EICoGA6Mt$0<GfT(*Deb$&iML5Jo#r^@8yZ9IVqXJF)rVIa_?29-Q2jhZTp7QTh_HAftB8+y7@<Xmx~eng1)SFO-gi6&pUd*m!nncgL+Wiv0%Aryh>-tm^ZMh0PEBPP3BHlUOdLT=kIp)e&8i22P6d77xs1k<4M2w?nn3Z'
     '{G$a6?8Rwv=YwqE^S<4`{9suPQE6E1-egHf5R<HHz0)BR)NHmvk`6`zj4Zw*&D1%-7Y)PsVdjILE-HR6w<IW>q^ti1iehYr7Ahn!nS(w8O(jvogK7Xh1NLAAGAoF4O;r0M5XY(Khak`}$^i{GmJ{K+e(0yJYbG+7SWE`~;H9nJ$XoLbeAYk;'
     'x`DU28G8a$?U@%Ovig45;J?sRbcI9jz{J11Ldy$xc<wL&>QT5J48>pcgQig_@1nv^K^IFh6CGh{;RUgeLijvN8*FwW(Eam}Y_f+6=klG67QjUd&=qRV37Q%lq-z)r9H@ImydT5zth>aHj=*`@fLu`NrkTA#&8-{)XRxehx?W0F!j`4@h#W`b'
     'tr-5ygWqTK0+X4Mb|{{AMKinWPxJ!>iEdMP4S!<KPo#K%-HYQWHqrMn`r2*4G1+%8*ftP0tnB?*rmHv<$!aNMz!Q<EiGxXjY`9Yix>zemv^FKib$H5EA$lPu#sfTlw9%Rw*cY-u!=D-W?Ad5CwF>g$rI`;x4oTwON*DnJ5R59iITF?a^#I#?'
     'RQ2#7Bssud_R?YB#eOQ?RNkj1-m%B4#WFD;o;`y%L7-2*yXd=F4{zUJot?kC9zX{}Mebu^v3sDyGV1?J#?g4@DQcBh1)K+G45r2Y7<^d9{z#h1dT|p4yX3dQsHEmvHsP&~XgZGVRHc*J(kFUBeFncXRUe6*L|x2efI^%P&;W65h=)h~Ezq+J'
     'Jfu}qgWVF{4e?95E|3uU*c~!j(en5ZD5$G}E%975AB_spKweRzD*apK)=2b#pAV6Eea{Abn)*El2QuMplpO3*bi2ZM^WBdIBj*r1F89j>4qy)0?Snzru0J+9I4_VTbRZG4Gz8q$W8s4^0aXJ=%tevMXEY1rmz5W$e!7M`Fd*DO9LTY|aUbv<'
     'gZ*@A74ZFR2{lBZ5g4v?mB3Tu?fc6Q7rlPZXdLX)n8p&IxEiJS%GJlq3j>Murf_-w&Q85K;NP3NAWx}jJ!U<<>DyrhvcU`hl?fUl%5cR9D{^#0i9q8VJcJz=0uqfM#kCZyeAwXWmo=bPML3#*9*t8*1+1~{(8uan99lqJ5CoMm%V@0|=el=s'
     'Q5h)j9u**?q-t4JSA(%XO3la;69||hjIavGvTwa$B@@#c*7S%zx~3M`SClD@@d7@p<37|v15q{25ETt7AR89oNJxYh87}c5$|K-iJ$0}-cpxYb{dgraJh}^+B+xAmZWOe}2pzV7r<c!6^Oh`YVVX<OqZPiu`0g@Fe3YvM`f)Mx+{XEbP4R5h'
     ';=dqzVU6ICR(+%eOwj4lYe*UfEXD#B5Oqojs|Zn^wuj>IHO4uKj)K`Ks2DK`N_Z7wD^CQG@=W*!_=GdEV{43c!CK>_8|e9Qo*?1yHL(tU`1^ZOPuExfbiZ!`#U{8i9Bg0eu?dDSLeg!5oV1Sl7r=dW-TP<jRnvL(<+0;9ZwVxeC=P*dhL!0O'
     '<INlQ`!;r6iW;i@wjKU8-ke;0dv$)+|FQMzA17DGt*q;j7X-zAdzWt&&Bd6Z*l!yyK=r_9cd-i6?t_8NTaPf@OPE6YD;!Ua)pU+qFSD_h9x&Rl9y52njXcI|gbx4}ElxlHkH_9xdm(DE*a<-wv1?qMe~;Z2J(9kC=Yt=|YL2|WQ6Rlo-Kcsp'
     ';6cC=k*6?d4wc!EZWiXaI1bDS|75PjLBaFW4m#diz*1+uIYSd24IIeA6a)mizKpvR@tSaF6hxzWR|UjLAmuXi7to-9u!7sC9vi8lVrM%AOPMGmyCA1nXwP$Dhw{z^hADECuq_n(P^m9~lCD!!;cf%}5x!lLcDRsJHIapVeSSJDbw<9XOI%X6'
     'u1hbGf#^2b*mMnAW$362zwjYlc1cw6@ze$6pb=9Ovc#cy>A-&&tEAD=oj@SawVN#>t4pLQzm}}V4E4%Fk*^iXa$so1HY9Zb`fG{mU}0<4ljDNQU_!Q#Zm-=DIF>#j-x!ur28x46&}{F58)#zU!e}}j$ARe`Gn+~IAezhqFG)}2{Irl1;HcI~'
     'xke1Vg)GCyzB;+=WzP{)1>on_dtoCcO{*G;6ak4p(+Fv&#Rt?aR0JQz%FWclN!FecFs4z-&%$)UQAA?F+eE4BsJtcUy9b)=qgIwmbz%+>H6}&OAjp(*MSq$Y<|Cqsw5~7}GzJC7L2=Lmk!)Jj*B~A!;UtmdRgRIbm@5K1ja>~`BMhnUoClwC'
     'WL}?iWl|Frd3h7e;reOz?p+*(2w^ZBxVA}3Q8Kz$DT=X^H6+wgmKAC8!l^U?Ew3t3AGV@_ijBUkG}^iF`X_aug+k}X!x9+s90Ak!O&3h%H|pX!k+a$T@;-yj#xsV_(pyrtoU$L?O=u0`>KdW+RhRKIkVU;{TGkF>avOtUXaN0oYJF&29@`s_'
     'O`^uCZ4=GOISUDNwO}J8;KaM^S<p2o3Z80qg;r%_1PoNR(1xHX<p(yXf-ylv(8<aMQ5+-a-w!%12K+rT6US$`vl)XaDB9IpbVZvk323jo;;4?9I0y_5opN>-Kb4hh^@l_u3;hT_4H~0SMnvEzDJSL|S>~75#oDcAS~Y6s4%2az%hTdpklNJ}'
     '6G{m@4!7-)Y$zz0CT)s{t1LrE35i2=9%=tXZxZmT6IwSyH{_mD4fJQwX%F|zu3f7{Nk7s)2e{yv8zV(Yf-5lV>4$2^CXwLWjT12fIN`ny6ZSRe)L>06YKR%#i3g6D7)O*jLa9JBJb-ouH3Js4{YZRcJqEx4tCefE!t(q<vy*EY3_7YtXrNsX'
     '4!Ocy2Oe9)-Ml-h;oZc)mFQ1|UXUP6h>yzP055Tc6gxY(T$G4HuN^m<lz}3%;BU)N<|b-@qB#`L#BnB{6?Io9x13WgifKdXI*a-O=1<XCAW_+C$a96<5MS+q+Hrwh9n89IV5>vC3gvyOSeUa0-mU7u>ST8+P)s7xl&~32a(Q3lcvL3+x%hDM'
     'q4$wGcz<@5-RH#hV7SN39`7)-_#7gYBV^lNI}0mBgczGPWCQwtow40wXUR4U%!<iupbf<^e`wV^L8h8Qd0DjOA{Usbc`cek^XVIL#JRSoU|4ZzxH%74t>?6h0D}Pa`-DZ?8y<R4wkb>nBc+iw-KQyDmNW%X+9~UDRW7ixXC7+v>!&+)0x1@6'
     'OnWJ4n63Xyu!5}ozkq6K<&i_C0uj!wvih|y2gB{*eo*yv9+9pGn&{(BoM=~rG|L{8yegpt`mQw*JADsE3GY&o{pK4;=PrzF(KjyJg@Y|@uARh}rAa_Qf;jz<xvCdnA2*$$3i6G{la>2M%cAyHl{Az(`+1e%X08{fQWb-Q856PLV!xa5B(LHr'
     'Jo>6+2|2p+n7D$s5Um1Dq_UC?j0nT%CK|74jgxF+vXl8<jV;>3OKANG8VU;qjk--A)@fQwy8`3QqAo00O%xPLU83eN2187(J^W-~D(xpskHRJV3s;!fD{GUT;bpD*_@qrbB&z&6IstRJEG8rN_edo})M2@^x}|P9rKQdmcNPU>@|W{+Fi^FN'
     'D3-!}KsrB*AFW#P-(?3j6C9L_^S}+4wfj6ZA>I>Q$dWJBq+86yuG+^Y=c;Teu|dhR!s-d&*cefAt(lNJ%$Nze^Ds1;aOD_Hsf003f8Kc^BQ19@@=t>yR%Mt5>pzpX;`L3Hr_DZ;^-Bw!VSp_BZ?@D9Af@P30-BY66D)tWFaO6;Ov(_G6_j$V'
     'w5NN8eR3>O*q1OyS;M6F?%Xk^#BpddvC8ypQFI}#ce!be<*k*2W=RfcGagma1JOY-C2$<cuE78{Rgq>14LV%7%cY14Txy}NwAH{FR&qU<{$Xs>k}^iBMuo8LVTh1vy=s#k))ZC<<{rrDqYD~DRmD8+HWJNNMRTBC_kjawF3DrW%0?|j(PSe0'
     'P*)a_SD-mKg|J)PtUGM}bugu3HtwKXpw9Y4ji3enlV<b#ufOG_1G36w6=bKLLLCO?V{@83!U|KDROaqfdApD*FRqrB?%FLRN3B@x{4kGVa4j$v2ICeHp&E;Wc;8K!r~RJz_x~`;9nkLit_5z-$$+*)60P(#H$Htq%#FBKv8l8-ptAo@&-!bf'
     '%XVEU%}mv@)4x*_@&;L1StzHOc+$<ZBT5$plV<A}1@<YrsqBPpU8Zu%hP6*;cb=wD{RJM{I#Iq2Rgt0j&~CpXozQ8rZKCO_+!oHSz})swym*mcwuYNMF;_}P^V{=_i-K9iZC-MrHPYaQ3@NijYLV;;Z3rXHDuIa60*IYf6A4V|DH*o89|Z0)'
     'mPsPV`!j7J#z#kaGjdeGja=9+b>t^5-ZD8^;O3F&(VifwS<WI6Lwt5^Cw}NBGg<Y5%B#ufj}}?#l8s2IpD3P2X^N#K6+Uhl7M>Q&i!?gs&yG}TYEESly30&_Vg6JYgOr&DHUfuI-up?aovWwGJfH=~Ze%0vv`3nnE*8A}sq#rvhg4WXsiG;)'
     '-C3WqY@q)q0hZLO&<9{e!B2JJ@?2?gk$C2rRFZ+iAX90gO^j8SMB8}2lT$wP$72~HPCb?{#O19QC$u71j}ipl4XoT$ZG}^HCPodO3XArj_hq}p2JPPSsRpioo`biSWJf4SCxgW=RB>QvKUsxTD+Wg8C&L|k@%$%)_c6y<Mu}?R-cR*Og<M^b'
     'fy^pSzQCv=n)6``4m3wFo~6P==0-#PtudCWenjv47aUvgpp_-jjfR6GX3d+vebGC8*ZT-@)D&=EvbwB5I^u!K6I;j1;->Ms^J!6dEe0_QXXqn5YOABd5*3&s>vaLmE@hG%4(Pz2lTXHnbil_=0bRsMERzcfm=uX&i2?~YDUI@NWug5LkXD#;'
     '&NMu+QehiG697Yq%v!=!^R|X^ZlA{dM~e!R_?XmR{;zthhh=-=hpSWy=c`Wh6(SuyHBYF*B5?!Uo}+>LU!v*YwD<P>w0BzY5|I+jWwot8Txl*<4o=Mt3y0*$hqzt2t5_9-<?^hKs2aaZ<F+VE4){@zw$>FHhS66FIbMZ$R0|lVvI3+YE9?Wt'
     '5{GR*C;&<n+!flG;{c<WQT$uwya1t`gD{#E&n2<3ZY?WW<0Wn6Cl!3f1AbH2RzI;GN-GbFpmb2%{F4Pyb07B~frK*<%WvUA7fKQJ4RA)feC~&EfUV(yvaDUIp32E87E@!(yxvyT4S+ug4s2E$1%$a1G%#e_|Kw2yGdoAZ=LbpEz^$1Vhv24x'
     'fMHP_4^2i5;w7h0IZC_VrdzE00a`I(u4AUxU7-bo{E$JD_HvwR=_FW@0FlfN3?d6U$|@(U(o*nt1dUxEpOGB!E3961i*JNULV*c-P1bX9R4ibJ1+-HiG`}9YFtsL4ji&gzFompwP1i!`qA~>sd_l=8gIfodlz1v+rTg}!4GRzGF!(Upv%bw%'
     '!Hp&~vsR&066?zc9Zc3Z7M(i-OKA+1`;d)|!kLxM)!H=PGpMLkwr-qNX<`)7*{u%p{35^efb@KE{l!q1Czuc6V@0NGm4Q{CxhGZ;f)G;ex(Jn%E1|*)RWIbbR_MIUOS@GetbD7m@YUTatSWG-(P%-yk*i90eb9m+y%@0gfU&vSWJ06rv(@B7'
     'Ob3-xmFhfE{BU%v!@}9nF4L!$8{s?Vwiw@3o1$$8o8?*9&oC=z<vUoLTXf|jnYrGi+L9;GIa}_Hib!@K5RIe(4*ll76m9Hex}UeHIwhdh?Rc7*v&G>y9`v+`yBIJ80efUSH$v-cU_KdCI|1V(u#uB2RBjY@D>&itaQ~4wzKz$YvjYEC+Nx^A'
     '8rGo;L6q%XR$oy&ki+eZ^c9`ksM7&8S;Xt?SR!sva3KaCHRotlrxa@UA$k4s;w7D#oq4x(tU3y<ovXBy>1YHB4qDqWEbS?kZ<F|MTbw!$wH(bMbf)-xCu6iy4OMjiZ{!4bY-q@u&6=;(p?T<3ojk6djAzCtiXl(fdcn(V^#eIg2AM?}4vZ)?'
     'iper6CMq|kW!FvX^l+)Y5_?!~AD2XJQ>bJ|LsU-<6w0u3F9R#VT;zj3u2?##!(F3I?otGoJt&2I1+&ci6<JTY0jP#d)!vC{db)#bXqVBu8F`|3)PRx@p+~C0Trq>mHD}OKy*9{)3ipmw>bDlsO%3U4I;F6SLSMk(FQoqB3EVN@WOS$eg$EmY'
     'A}MSr@G%qJ4i91{jam)AkwMet)@U^cLk4*i*1Hh8G_Cr4ThzRJp%F<>unW!~vJ0rf=d6}XZZw`M(D7WkN~UZrs^uejq0wIBkXNzL=6#`>Wv`iNwek#!DjT6fJvPK}MH$gz)siv@>X^fJqoBWhgTJH%mI;E+on}Ct)b{y%N(g;XKwE~abf01?'
     'UKhfImQytp&Et;KG8A@HEvN~w{l(Hpw_Ld3;~FJ)53zP;I}d3mNQ*^g0Jf!~IfhG8T?GTvU}rtw<D)zh&HiScWdP$9pTpL*pgIc4A_?5sR!0%@=t5;emr<hApcQjb*d)aaB7U6+7Cj7k&*z$szx6-R|L2!IWB+DTEsKtn%gB`~36%uLS=DUL'
     '3HpwlqL$g|`JqExw{P336fL~gMGLicU09jS&iG^9<W#MTK9+-71y&3Y`G=`#ybopN8-NPm(?BU@(6F7F@4V4z)a;}WU6yw=ivv|cKJ~f|QHw3lPR=iSryXH{7$D>ApCcf<Z{z)IibvFE)(^(X#fA8Aa(&%9HA-i;nj1|W;De8c%`r{wx>O(G'
     'y2usRH99I2oZ$XOYBH~^gZ}_PQ~?Y')),
    'backend/app/risk/test_unread_settings.py': ('9f20481610c51ee5', False,
    ('c-pl*X>Qxry8pF`bJ-suQ-+~DCTdl{j+NA?V;hpvv~UfAk|>MU6seF@WIrQ77jc2NgS(Npldj}_!#U(3HQ8wzBsPaLeCL}d=DUBroM-9FK^VUb;?H7spHGr_xAC1A_`};E9=-HuvzKX@-M-9&EcfPd8u%kG3-UaSZ!%|gFaG-TKjN?d{0V=>'
     '#d*i;c8*TG9e3x@ZMseM!t9^C*xPUZAWk}OU+f(;ZF#Y)F7_<ZfAa$7<MbD<yXXG(=YL&y|Ftb#_u!!M9YAy>)V5+AMuEsDelEfceg|nF{CFgWejF#c7z6^LY>9;&k@?|B_=98)ceya>ILjxoY+8gS`63H%Vm}heSoDT|G!wrz=`GwJ!^GPl'
     '6{94e&EppS#4RI$vPbi}uvd`UqM!PspqKl3@ZOL88<>TQ9H+PP)~2a|<7b&j7O{vD7!OZ<T8_^NTP`Nya3Y42Bnx6X8)Lx_BL~nzLz5IHiiuAkiFp>Juw)kg56n*`iU1RF5(hRwiBQCeI6M8dqfR;qhRGC8<cpa<gQao=-4Xpsnk-)U3;$mH'
     'eDS_x<Fq))7fE_c*Ml^<MTq0zGoDTZ#v!T+#Z!;ws75%QC221Hoh7llPBL|s23ayshk?4!5?D1a?(U0$c`%(J{)+pFL|pM8oR%-|XF=8&r^ysfpHHH2Amp1%xNS80?=MB0u1&SBGrb+*wK+?Jad_7@0JR>Sh0bMIRwKzA5UMau;wuA@XI#S~'
     '`oj;sPWQ5V@%HqL-(`7f!d6ye3`Fxji!c_Z(R*`rcIh2mUV5~KEsT?6@A9bsGhXt`lcWBTcXHY_tX2asuI=H>l9}m!w#7MsXEgvn4j#}6W8je7bZy#`4(54yEYGtX#BuaFFfACH263KU?Oelg6taMTjz0^XJcxpu)Sr5ABY^Sx@5B@Td<Pu#'
     '$#03yp1Y&3K1||qc;f(QAUQYp9*YI;(L4M5s|WE-7zfTEy~TgtR7qwgj>R`you$f4NfF@M-EV>!kg_=U2J;Lk2=^Y{XSn`p=kKqMV(HW*64(ClO<+fj0xLSCUp&$;ATUGLT(HY!_gk#a>t?8Pb<*~G@1MMS!_QDkNJM&PPOslR>UZA#j*?~p'
     'bNXqXEkckSCAMHeYQvV7H(60Ci&5CL7Foh(bJuFTJvu$>+2Xi!c4mvqpTR1^x)*0BaC3Co>DuDs(P_T}w|yAV>GnWzTwU91{xwdHeuwFuH#iDao`XM33tzg9do9G%g_h0H2uwnV_Lc1>o@f|>Hb#SmH=uA}WCDsfin2zdF$%_D!h+$gnGeBU'
     '_|w1^2^o<*Xd6m(&C)Q=&9NcG!?Wa8h-V@k!!Qv<Ss<PvYMy-&5BU&&;1XX9@x7qo=!ZNYC2&3Ks`c7+ui-7s#s|{k<;7C4p)JPIJe#!p=^RueZq9>Y48wwdh!~*mW?;GiaL|Gc^icqtWHX!|uwWFN11Q<d9|mUJ2Aw+aNA1X;4o1EJ@8GQu'
     '8{))a1PmqKf|fOLGOJz7k|#&}B(RN{1<}|R&wcp!{MIT#!F`=reBTz$;u%0pk6}lX-)j@_PwIzo+KXN%O_S8z*#n!=PZ9x=aZkIEkC7Q{2XJT0D(0s_K2Kwj%|Twl7!Ys@EJ@IXALf~v$xWFt6}B>733%@c_zb{CE&u`XZi3t^bUT_Oz@|i3'
     '7J}bK7^+LsOEESc;Pn>=9RtH^oOT@69-beeloo3YlM%2M5F`WPhl8QOh53EkSomoSvc`wy-NO;E9^Btg2T4SiQ<&X0qVRKIv`7ZkaZFxUn_8~T(~3<2hy8aBuu?d__l7Va1RoL|2oz?y9<tGy*SkFWcn)tqI3DoNB5tS)n;u0$FrzDyEWASL'
     'h4H35>o{gnYAI!)pdH7kj)*+A8r_n#fETNo7Z-1<v7k6`Yy&i>g9g~UiIM@BG&arvLwEIKHUGh2RSd)e=s?E4&{ARMq0$UvurOH`CNZtF>Zv^9bDyWL)<q`z>#R}{Go+9}h!+eu>6?<*rv4rH5+H-P<@$FOUPR$7HUn&upDtZVrRvB}hkYrS'
     'Idpk%@95oHEdeegxajTTgd|giroh?r*$6F|bk0j;;4t*%XwXu4;ebKS@+1wUc}0)b8x6EGfrRq{t8l5s3GDxiK>`XBpIVKsqsKOm2O7lFO*v_k+D3FBnCbOS-+4#fWAEeX`N_pc4{a7$pT=d^xx^*tAYJJTD6t05CcP)G*arcc1`tM!OdSto'
     '4i&@SUKuRK2KlO_oiZQ1*bD`g#q;^|;rK@Cs;vsfS%BaIB7?i!#3#;ZKAmOe!}I4b6DWQ3;jHf!E4;Zle|!3_cLfW8X_c%W+y%pV4&3bF{vZY#7+(q~$3U}*4(1B;QH34DgFA{29_=J(X5r2mMu86+ot}^y1uulPsCOIOXYviG9kku(ROu5|'
     'BehXlD7!F8NM$;XJZYXpNWm=6+CY5?l3^JAy1O9Kc}!y5D&-5JdllLX|Hg;Y`(yO2Gil8-;F@@pIpW1n!W_UVEwTh;`5Dp~#G#-mC&_|lSg^Bhp_nC$b1?iR9ptDV1s#CKfg=QfNeq_=R;n0dFV`}y^=q<xXtwss9Ka@kv#Z@}i|9N+IwP6k'
     'X#@tCXpOA%j%a>-^yU{>(s+My((z6@@481PofC=-JN^FY`MaKnBMfD(L9T$jx~pY;)UqUoRqz)(XmnPzBXLgrW*YboC;<Uv4i8}`ps;ym;x4c&*-dmVn`nM`^uDWT1Ecr14u{1j5aPqw-2<0L^HJq!cv7FeQ#ersJ;{^NJO9o5wTY;}G>1{T'
     'H6NTP80Q|SF?~?4bKdLxwsY8Y4`1!OuKNZ<?S-GU>(f8Y!yvcCO_Gxx4zrx35a6O~rVpCfg4xTt?Ee~-T-Ux!UMh_Q?mBR#gIXPgFpdcn%nq?~2IvGHMZi()ilAs|FzF|^1bNDhs?NuxMd>LmCZNH=f-XrKIO;L2k7C7nFuo^=S`EIovJ_Nb'
     'Ov4y#hb?7&?Ph}nTta;Zz-0o2uK`bl5N#j=hdLHPMs#U2$Kt&oMdm8vB0CSR_O59VUg!~>(VKxUa@P`Q@KuOr)C7|EBYK0(UKyn0uW@r`8DP|sS2&)N&h-+9lFl}i+Fiw-zbS6ihx+JXAe*72tXcZv?c2vKTn-#8FT0X)cM8y3h?9ark~q3|'
     '1gzJ>aB9LXx6hPPvP_<XF3j=)P|{_@4hqt`I1GHG!8-J568bgR`)bV9(6tR!h#+JVPF)X^Ii_wngH0kKaY#bEK|BhN7v=vpMt^h=0A~h>?uB3-0amdTp9xrR*eU;k2Ee)Ky`)W{`%4-vYv-p@<S`7r0bRQ|B2EU$=$=l<IASY~kN{#x;j{?x'
     'nBPIk<dfGGha*nOzWMAK3GxBzxZz>~jY~dr#%KYoY}lG0R2jH#j7t99p{J!|_6V*m9XjI(UmX`e-WZx?TZzd#UV?mY@DG%~w;s8B%!_FdupKFl2tt538T<1nZwXz6>nsb%o5C6~B81B#%>J9X$JmwI8A^eo*4%>uW?a#ZtNG=`*mk79{`@Z~'
     'd<I_{oxD;5LIF}VT@9{yE_RTF3^LnU0QaN>y2(Hjz*`A>s{(im>a{@M7E2Ml=@B1z#0Qq;<XCz!yMS_tY&m~pfI4`F2}!V2A`TX^s$p!z+)*Ki1r!L@h8f3?!8IlPlIe^R+*o+Rppn2~e!{bad0_&?0PAL2vM`3gN;)!%NF^T@DrpO6t)N5a'
     '{hQ5ZK@O-Hfqi$&$d$<0S9+bYp&6wQ!Cw&bnYa&fRcBjv*IKYKI^$$33uVtvl=72Gg<Kj%)<#>Ek>(k*qF&*AP~~Wgw${d=2_5-ibg$)0HLFKaVP!&1y%AfdetZ*{yX#cimhEa=BIzC-FX05vXkjMu)xn<YKKZySIp6?CC-D%xTx5clV9h!O'
     'd(4VR8W&^`KMh31<7QVHA4=oIh8%f;%FD=3^NjB2vmZ*aDRS>sy;if|OFmXzB{MQXqv5=rWljNf@)7h15Q~N!nek8b1+K1e2lT?rsI(|SV7}2b<zSvgQ&tXLj^mEIzpReqI0C!6E++uIEJ6S%171yrD;rtrj8$w{Zn%yK3r4JkcM>X<lDb0P'
     'tTN?Q+=4@Hj0X=6DAX%is#KYhpD61Hv_~#L2*d-w_@d(MR^7J~`63(wzXf;0V3spOvVHu+sD_Jw7^<NnTKM;w;HCf?RrN#vFpPRYRu8>O@x#a2d}>bpnF&vsoham|(5M`UNikK26SFkP0gu5*IV2U6gXJ^Oozn6YwG2|R(!VAD5g~`M!-?q2'
     'g0%=jJmYq+4BvU|CK96+bsBnRjx=WFJ_Lt<nU*t*k}NQ-Dl_w1iakaUGO{8tu1jyB;v=lC0i0c2{NnX&v0P)Q*!ibV$Gmt^m9QzJ?#Kn`dYZt5Bo2o*rpk6?Mve7<f>@vUDJHm7lZJB><Y^R6!`v($b<a-UpZ2|T>U!W~Pl9M<E7ixvOt7J5'
     '(XrtK@q8L!p5Bz2DNpZPTA4~Noo(3-*lh=u5JIVyxhjikX+046R->LJM_3gBlZ<O(@Ou<|j^|NiW9!9**FCv7Kl@$VLdu;i!&O(E`B_%eX&)SwbMW$n)9YJPRe2f)SsQ8MgT?T&w&OOnGZv&Yot^UWXr7{$XmjdH<54L9VT>}?s%Y2=>M}$_'
     '^%!t)=J|>BRg@_iNV7g<a@O;Lc%dTS@}SPYlQ1@$uJ!k2q41Jd8vaA&`aMb`wF*Cw&A5uIZqUr5%S%3>a)dDkWwlS5iyO^kwvAJdFo>!+I7U$sMW;}_Ix)*Yt+0OdNa<f*z}A&i;RrMu-^n(<Z~nJzt^0>IkQMhHMDjseRvY|ViBQ>k0(b#B'
     'MVYdiY-p%?4$!>NB44zO4welHOCWotJgz;-+I?oVmWt?_@re8(OaP#`#H9-Ustk=m&n+6sPx-yJ5LS1T=D|1h9gGB(L(>J#4C=YQ-C(ZvdGsbP9<vMA*^rJV_zP_#<E%;C*2+5<aj>GF64@=8awiOx6rW|{2ILw@la$nPRFP&)y|deSciQWB'
     'f3K9NR*tQOJRSVSoMD0^f*pQX0nDN#f2bNeFV0L$Rs~ff9bv>4w^T{i>!R8&u<9rr=B8>cI6r;c{~fjV{tmdn?j>n$Btjc-0ba@|3cNgPHxFOG!uPH#z863s;t_9_f&<rX9uVHMNZlXOeLhq7dstWFtfVrhTTH2$I)r}Y5LIptv9aTxGTHFd'
     ';EcW+M~uq@Et6V7NbkBBNLTPCiNV(N5lWoh+}aZG7MA`|?6|G6NR6$qa9mY>mryG&nWdUMz6nI7ST5nT1P>2WEa9&<jV{_uji<fO&04igaj$d{NlCPs&Y$Ms)MBH_g8@vG87)+>c<JFNxINhaQku2}I`#;;tgA`EX;K{wv2KeO%~fTsdWek`'
     'SlpmIQ6Y|%Sjpz_2Ms++xh2cA@y1|e&n@as0xKh6Mj~9w7Z0%h7m4~-rSTW>e6TO(F&0nEhxkj`vaI(@$UH5ADQy}WFqrt9R%J^Ti=WzJujt<5AX(kXRHw3Hv8;V-e%B&R$i1lriMM4gqKRnv9?)L(W^fc$m613wW(O;m*0MXeo+vWC7q(!x'
     'AKM}X9=?T*aM5LoZJ=Cn6hF)ZbgnUu;^O}DAP`)nt@syZjqsKZ0f^m~bvX^e7Pf}VoOr6%|4BFpP3jrv#2c=(I;Xp0aha)Ffv18PMK=|=UyKW#Be{Y~M3gtOw93#~n<MAFYLT?cq13cUWfRrBgZ=Zspt9jewKHTP{{-^bGRHE-?44{m$OQ)G'
     '>lq$9<|Tt?IR?<!I#13Y4OOvxnUr?KdC?I%n1@mR0=8+oC}vsNR<HHs8`Lt%*tGfARcrTpZE~;5k1;n>RauZywWUn#>2WP_WZVv)SY_DTQG2)6R;IyQ=9JkOLIO#s%+_#)Ie_xuKgeWPrI;+g+2H(X;W=+CSL<mD1cxMMg@&n>H+Ik@KPm58'
     '>BosH9lhIfu~qso5jG%uSF6NMd`g)}CyMchZCo}Mwb;@c5-QTTEBun{0v#3Hl=@bliKKSxNj7ob6Hcb3!B+87uDJqbu!VXc3d`Cma)e!E$Es|x!on2CUsZ<CE7nz<tRyw20Rd1nC`-*<RTOPD`dF5xrmA&@e~XgbBP9u|JUrWoQtG_MzGBez'
     '+<pD*O9iovqgn}BM^st1SdH0LNV6WV$6~ar*iZB%hAJvH<1o$g!grKPg(_<s(Nagja+Uq*oKz`jZDpiK`GGnfiewTw^{S8jEC0wYSjsyqORDuSsOEoE;3eZz*8`Qel~UmDipO}jI>FoR>R}L}OO+?K<14&zciA2PIvLu3U3$e8#bXmR)R6Fi'
     'V0@8IGn;c2=afN8mIpJ+7m*Ibx;n8}=~_r$T4SOlC2LrzTOQSwsgK#BwY@DIwKh~Ru=ok4hq`(R#xvmU_3o0vd@f!8>*^V+2U!pD@dbSh_Y`3FU*SZ*V9Y|;$u*N7WtKHKY6Zq-upk=C{^;^NRl`~#*JdlbbiRKw*QP#O{by5c$MiX9`9X{4'
     'g+OM{<4;R8w-RohEQqmELzj6n%Zd+~zA|}LEV?mGHlPI7t0pE+U_gDZn>_cDVN%=g6Mo~7;l?v=ij@hMb4rzt!Za9SpEunvL4;>3;vQ|K<xg!64;dT=W$LH5_^Awfv2B50%@DugcbfPB?9woZ2w?mQWgJp?h{Ny^cFoT-H4paoW=R$zkQprF'
     '#az_Vy7leyI|TZ`pwZ}FeB_VI8pra3QN7{6_E7>3E`z%(*#XZzk+y&baBynPKgOyMel8MgAB)hA$7??5sls*al;2M~9%t>BPf{ELDLY`^H#fA`qkhKf3B)5FU2BxA7ov-0R#_R2+iG@(Q+Al#li51B+?9zsLY$txoWg1JLz*m9Dq%Nu6pWa7'
     'l9zf9`4k|e!j!BWt;s*WspKCq>}?zT%)e>lVbS*Hvv%`Uk#oG$6OMQ7ohD@)D>z=xm`TMW6J}H#M&GBoi+vkcCj16*JS1`4X~Hl1G|^PnA6{EBww<b`Yei1IR=d(79Vj;fmX?G;VMKdOu9%+!D~erL%n|@K<Bqo#-}Vp~Y_LkFk5-Zu1T+~5'
     'xX7aryW)pnHHzFe=?MtK&^vBaYvo`_=)<O}Dd&*WoI3pVNRmoDsXsuCViV_Bs^YG)V9MG*cD^JFXA`num}wQ*(t)dH%nq$;Nl<0ViUF@`DWEl^+n6P*X15SB#~+PME&Wv;0nrNVv7CBJFiHPpbT0Yo6wFi>$DnA<cIX7ub}U>Q(yH`P3SzBD'
     'Z*GYT8cUfp>|^2_pZccts!Xa8D?H-Nlw+fV>-je8dc8~?mU*2uDK!?6`3(I){6La2+~5GJuX(ipoI=WDDU3Fz9+v{FSZj7t`Lf#oQ}JQO84v8el3g&=ZY9&2WBy+-NSc=tK#Wd`C5Zpq;sJFMX(ary>$sr7%_7yta$;@NN}44(c$|hp@JOpm'
     '#e>~FgL`q(?}-2VUw&gASX_y$x}0@RLw|GkHLBOzn{^QD{eLULe5K`=Du`FWYBV)ik_d`2-XlF;$iNb35({pGZYfFf7-%0K$v-|zBsDjG7`i0Xk4O};nuZDAE={zIv?5EiB^&hmAI%1B#??A4xukZNkyd;>IrYO>IUMrqwlV-DXN0Svns=f*'
     'C-`}P=Y&6wLayQN5&Gz#Djakrzi2u-JA+8A*XyWObm?z3YXh+=9%AT&ZQY(nWmL~YKt0c3Nb&z+3GTw&Wbm!V{{!dW=Sl')),
    'backend/app/risk/unread_settings.py': ('d69c264db5c88ca2', False,
    ('c-pmC?QYx175%TLm}P#L+GQ9yNz*M;6>!%|8mt=!vCzfBFo=;jln16b1W83v4FP?KK4G7v=icG)Lz1`I9~BHs9M0Uib3e{Kcb<ubTt28gc_EA9MX9TY7n{6PGKniy*E(NSVX+%M8$A>M`S-u@C$2xv;?J{-%lPHw<sT>KlXLgNpI<(I{fG0n'
     ';&S%x`Rh05LG$C4`|)}#E<{zAvR13zStZ;CBGs7^^}VcxuJEl&C1jq6rOb0vi-i)TPb6w%#9HRiMwmk7ysQd@6bZBzsoZ2WKgqRRsf1sLta)bWIL*fK(&VXL`D5BC7c2cm@umXjhf<4;&g$nn@3h<M`rd46NZy(fYJ9r*H2WNg^9khEP~Mbc'
     'ZK~RxOp{LPiz;`b!qVlvFger^b2{HvXPHP0FOs5=xynKqC0AR4)rk@-18o*NvNE3<8U#H1>cc-~0^grxp-MInjcO=R>3^z#N3bq8d1J~{;`~X3o!v>|+QhtzKMuu5nmEP$W@D3MnI>tgTxQm8zcenXq)vofkP&n({7j{FjE8X~$Um54@+DMQ'
     ';C)(}HBMIFlk&o(tfATFP!Mtqc9GWF>~nb7xmU=Q)R;zwNozVH6j<wgQ>#$?^0!|jY?AG|rIp;lHTR0bg#=`9LaugV3;Am$bLhz?V}sU)7Z&%J5?BYiv4zUAKwQ6j$FXO!gwAvibB)=iP=fs5#$GS-T+p~Ug%WV~TxDui%C%6MR13w8fjz2w'
     'Q`R;_X&<uvT2&R|)Ot=Lmhu&klNwtSStmk7&w&RSVVAmjyJKsHBX&m|r<;0HsyG&UU63LyM%LQo)o9d=S(jm(c0jL{6;SUAjJw5`dWk%{(iQ$+7bHYxBRdh+2nj+$^;Io5^eSGP1g2`1l1JFsfy*NPitTuA%C*c8&7;wLc6AlsV3+IbpZWV@'
     'j%hat*f*1K5{Q@d?-hOu{yb|!lmn+SY|OV^tiYt1F%Q55m<q2A=H+6O*E(YmXneq{bv+uzRi;!Ch<KTq<pVY)Q-sYR|3<8t+T?m^clT>m)zx?uyZO$R;S~mayr>aoc#hb5w}1+3LHc!fhZT=|(fd4WVNyK*3!j6Nw6f0L5<pTC3M65GB%m|4'
     'IoCpH-2x7Bh0irgR4U@CklWl(aq3*IRYY5jX&XX>Xhhq0>d*O?U(0f(>Zw~ZrGEi{R>2O_dAU*Ju)>@gCv7(2Wi90Dq}#@Y%xwZo+}RD=;IY^owhIZl$tgB`PT_d0zFM8jos~tOWeU`^Wem1`Vp(6kal5osNR`~eqfVU=l~szQ@-+2zsft?6'
     '_zP!=#FHPO2YCU;$rEHjK8Q(RugmOH+c&191nQ6*Iz)mj$F{@??4do+W3=;SR@v&()rl)qxUoY$yg~X=&7oq}LRdm5Nzk$_b*%`rRhF`jRLMARL+rtOm2wNCVrx<+L|phD>lP1_-WzkdqFpIEN?oArYzk=QTWdE*WxZi(5(@+Q77IFD7+d2r'
     'LZ=-@_?SNy(<#5;8N8%1+HuJ{jKzRG)BJ>Xs*13Ejgx_|6mnCk7$YfShsGx1t0#jOcA3MBElA5=Irr@*R0I)s7$e6uH9lb1vWuvM+a#c{bIIpwv;+4c^pm4)`E7DmVc)N{JIfP=y;n0_VW;BFv}xD6m;xv#Z<I1$DW64-yYwPIbWilLi0L<W'
     '8}}0t2RK55abFb8(Kh-z2s+3ImwJwR^o3bZ5*+DlXVGYMI+aeXJ`4t^>v;juh^X^6p)_86WctASL}Fn~hOu{WggU@an6c04h?3Chh&rGKE!2|C#2$O1vfH?U^nT#Hg<KmA<SS<~ND!Ms?3AqpU?AF}3Gy4f#gbObowmexLEth;#VTaItUL}x'
     '4l|Ajnh@COE>a$HkhsvE9g8r?oVSY|OaE*Q_1e=kj*yAxczw1d;<hxPKRj>9SiCL-T}c1{<#oK+RH57?x<*M@t-6xHconyA?8%2?e(K#m_B_77yS<ss=N~@4zqvcGyC;4SnBL1C<iI2OV((F?vR4>vJa25HjM*XA{Vs6H^;6N?l05}cjs~<d'
     'Gcw||9S`A61S-+QVT9k_4N`{nphV^$jc}4ROdc8uVMBCx98gvUWv|+HGY6H^CNndHOs*G+jI4482`8&24^UWAuW#KjGh2fAeQZmo*C~EjH>nj+(TSQ#*0*E^Bpt4~=kBiqIGJ?qqT@jp_iPjmPIJmZ?Ma>83sVeFNXa}N%K05pm79f0EFrht'
     'D-w_DyK?Wf{D}DI2^a$K#(m)7`g8Z~rDxD%4LX9iUB}1KQZ@ZdrGPI<)#hD2p?GBC+tg{xFIh7(IEz7jaC5|STJz^d_0d5^aKs%!H<Z9xWa<6?uUs6LfTLh`_<w}=1E4=7$kZoNp%DM`Lky6B54cNs%lJBI*?RDElE{)l4x=Rywm~{&m}8?f'
     '+QtaQ6KTu^ED#yG5x>m`Vs(87ki&sNF6js2pVYC-p;W`FS?^p=CFLO=9_6J2LY$Z9LN7XAKkg1sc|@Rb3}OiZOK6T1u$VSI4}>&9LXwW6gs#tQkXV6H*Vqk0$nMZ_j3WZiMYv5;1`w*c6~l+^Z>#nyD0E)^_UMX!>#D%9hDHMSkH%PD#4SK8'
     'exaa4Ln|SUXrq{A4W9w8Dd|c@t1qrwWt!u<*`^Vy(0MmhR5yTLg}gs(vTeFo#IoBo5+2{(cxZ6)q`kL+BR%>CUt?+nYth;k%e3vDnl2$aY_ghJEE%hL>UYzwQL+}Ey1kFHv*jqV&|%$N{KR;0>;%@=DOygH4!xAw@xsG?H_=s*QN^(9Z|0wY'
     'pYMN-FF)LTy1MxFSU|^)kYYs<^K*OOQUct|B$k;f5$OG=n3!8fSkTYI0{-ECCvm_he%v1%-=5!fjE3s*6r>=a5(Doh4gKMZv&ZyI_Lvpr%kAWDf5!Q&z&S9$UER4Y5b4=tJG^fK<;-$1PXC6BbzFuB!jw4NBb{k)Td$5~n~lBTbHV>e>h41^'
     'KbaJ5gmTA5b+ztjNOMujx)27iE=LUGDMbdE>9qJ@tyH-y$nJ`2pd2RBy(%RWsC1?uY_^bt`4+}?^<j^DEjbT_=Qv9I*NdNi9_lW<zh7U@;>+3l&li`o%g(3|#Ab<g_!U8cu6I*!E6W@j9!gMUY06=EOpm~L>J@Z3;q~*=CY=?M=`X6Mda6q<'
     '3bywkj~oRu{OwE|4M<t^h@Rf(D?9oJw(^5G|I?3?$ymI2A%1-GdNRQrG7i2Twzp@b&)MA`N1(xg11b>TfB&!@yL#?_$P+EkDuTX20qzte-&(cZ)38V#gODTUZsFnF?!f+$VtoM&Rl~&xAml%K&DAsd94p0he#Hok&^_MKyUv_mBnHmpl7&IO'
     'd-C?<(bFvdw~*^w`?}xV+x4^EmJ!Fo`wnO-i!)vmgj`of{{{G}rd|')),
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
print('ok ONE_READ_20270101 applied: a buy goes by one reading of its settings, and by none that failed. The installed app does it after the next build, a VPS after its update.')
