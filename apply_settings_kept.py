#!/usr/bin/env python3
# apply_settings_kept.py — fence SETTINGS_KEPT_20270102
# (TD-455; DEF-470, DEF-466, DEF-475, DEF-476, DEF-477). Goes on top of TD-451 (ONE_READ_20270101).
# A settings file that is there but cannot be read for an instant gives the app's built-in settings, without a word: PAPER, 10 lots, every switch on, no daily limit.
# - DEF-470, daily loss limit and daily profit target: "cannot be read" counted as "no limit", and a new trade could be opened although the limit was reached.
#   Now it blocks new trades until the file can be read again. It sells nothing, ends no day, and is not said at every check.
# - DEF-476, the running loss: the booked result came from the paper book then, and a real trade could be sold for a limit that was not reached. Now one reading decides
#   the limits and the book, and nothing is sold by a reading that failed. A day that is closed after such a sale stays closed.
# - DEF-466, KILL: never saves the built-in settings over the user's own. Everything is closed, and the file stays unreadable: the settings stay as they are, the strategy opens
#   no new LIVE trade, also after a restart of the app, and goes to PAPER by itself as soon as they can be read. That is said, in the app and on Telegram (Anbu, 2 Jan 2027).
# - DEF-475, KILL pressed while the file cannot be read: it closes when the strategy was LIVE at the last good reading, or when the app still has a real position or order of it.
#   Was: refused as "not LIVE". The watch after an unfinished KILL no longer ends after one failed reading.
# - DEF-466, DEF-477, the licence: saves nothing while the file cannot be read, and tries the same change again at its next pass. Was: the built-in settings saved, or the change lost.
#   LIVE is not made up for later: a KILL or the user may have set the strategy to PAPER since.
# On settings that can be read nothing changes: limits, KILL, stops, targets and exits are as before.
# Run: python3 apply_settings_kept.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'SETTINGS_KEPT_20270102'
PARENTS = {'backend/app/api/kill_routes.py': 'SNX_LIVE_SAFE_20261228', 'backend/app/api_server.py': 'EMBER_F_20270101', 'backend/app/config/strategy_loader.py': 'EMBER_F_20270101', 'backend/app/engine/ic/ic_group_manager.py': 'SAME_STRIKE_20270101', 'backend/app/engine/ic/test_ic_later_orders.py': 'ENTRY_ON_TIME_20270101', 'backend/app/engine/signal_router.py': 'ONE_READ_20270101', 'backend/app/engine/snx_v1/test_sphinx_orders_chain.py': 'EMBER_F_20270101', 'backend/app/engine/test_entry_on_time.py': 'STUCK_STOP_20270101', 'backend/app/engine/tsg/tsg_manager.py': 'SAME_STRIKE_20270101', 'backend/app/event_bus/alert_words.py': 'ONE_READ_20270101', 'backend/app/event_bus/test_alert_words.py': 'EMBER_F_20270101', 'backend/app/execution/kill_switch.py': 'EMBER_F_20270101', 'backend/app/execution/order_notes.py': 'EMBER_F_20270101', 'backend/app/execution/test_kill_switch.py': 'ACCOUNT_GUARD_20261224', 'backend/app/execution/test_kill_switch_adapters.py': 'EMBER_F_20270101', 'backend/app/license/config_override_applier.py': 'EMBER_F_20270101', 'backend/app/marketdata/zerodha_tick_engine.py': 'OFF_REST_20261228', 'backend/app/risk/account_guard.py': 'SNX_V1_20261228', 'backend/app/risk/risk_mtm_guard.py': 'SNX_V1_20261228', 'backend/app/risk/strategy_max_loss_guard.py': 'ONE_READ_20270101', 'backend/app/risk/test_unread_settings.py': 'ONE_READ_20270101', 'backend/app/risk/unread_settings.py': 'ONE_READ_20270101', 'backend/app/trading/trade_state_manager.py': 'ONE_READ_20270101', 'frontend/scripts/test_panel_close.mjs': 'EMBER_F_20270101', 'frontend/src/components/KillSwitch.jsx': 'SNX_LIVE_SAFE_20261228', 'frontend/src/components/panel/CloseTrade.jsx': 'UI_ONE_LOOK_20261225'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_settings_kept.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/execution/test_kill_unread.py',
 'backend/app/risk/test_limits_unread.py',
 'backend/app/license/test_override_unread.py',
 'backend/app/risk/test_unread_settings.py',
 'backend/app/execution/test_kill_switch.py',
 'backend/app/execution/test_kill_switch_adapters.py',
 'backend/app/execution/test_kill_check.py',
 'backend/app/risk/test_account_guard.py',
 'backend/app/engine/ic/test_ic_later_orders.py',
 'backend/app/engine/test_entry_on_time.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/execution/test_execution_router_contract.py',
 'backend/app/trading/test_fleet_modes.py',
 'backend/app/event_bus/test_alert_words.py',
 'frontend/scripts/test_panel_close.mjs']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/api/kill_routes.py': [
        ('_SAID = ("GTT ", "watching:", "positions flat", "The strategy is not running")\n',
         '_SAID = ("GTT ", "watching:", "positions flat", "The strategy is not running", kill_switch.PAPER_LATER)   # ── SETTINGS_KEPT_20270102 ── the last one\n'),
    ],
    'backend/app/api_server.py': [
        ('        write_audit_log(f"[SYSTEM] State dir = {STATE_DIR}")\n'
         '\n',
         '        write_audit_log(f"[SYSTEM] State dir = {STATE_DIR}")\n'
         '\n'
         '    # ── SETTINGS_KEPT_20270102 ── (DEF-466) before any strategy runs: one that KILL has closed, and that could not be set to PAPER since\n'
         '    # because its settings could not be read, opens no new real trade until it is\n'
         '    with _boot_guard("kill_holds"):\n'
         '        from app.execution import kill_switch\n'
         '        kill_switch.take_up()\n'
         '\n'),
    ],
    'backend/app/config/strategy_loader.py': [
        ('def load_strategy_config_ex(strategy_id: str):\n',
         "# ── SETTINGS_KEPT_20270102 ── (DEF-466) the mode each strategy's settings said at the last reading that came through, whoever\n"
         '# read them: KILL goes by it while the file cannot be read. In memory: nothing is known after a start of the app before they have\n'
         '# been read once.\n'
         '_LAST_MODE: dict = {}\n'
         '\n'
         '\n'
         'def last_mode(strategy_id: str) -> str:\n'
         '    """OFF, PAPER, LIVE …; "" = not known."""\n'
         '    return _LAST_MODE.get(strategy_id, "")\n'
         '\n'
         '\n'
         'def load_strategy_config_ex(strategy_id: str):\n'),
        ('        return _load_strategy_config_ex_uncached(strategy_id)\n',
         '        cfg, degraded = _load_strategy_config_ex_uncached(strategy_id)\n'
         '        if not degraded:                                  # ── SETTINGS_KEPT_20270102 ──\n'
         '            _LAST_MODE[strategy_id] = str(cfg.get("trade_execution_mode") or "OFF").upper()\n'
         '        return cfg, degraded\n'),
        ('    # ── PARITY_CAPTURE_20261029 ── every saved config is also logged (with its\n',
         '    _LAST_MODE[strategy_id] = str((cfg or {}).get("trade_execution_mode") or "OFF").upper()      # ── SETTINGS_KEPT_20270102 ── saved: known without a reading\n'
         '    # ── PARITY_CAPTURE_20261029 ── every saved config is also logged (with its\n'),
    ],
    'backend/app/engine/ic/ic_group_manager.py': [
        ('            if check_strategy_max_loss(self.strategy_id):\n'
         '                write_audit_log(f"[IC][{self.strategy_id}][ENTRY] RISK_LIMIT_HIT → drop")\n',
         '            over = check_strategy_max_loss(self.strategy_id)\n'
         '            if over:\n'
         '                if over == "SETTINGS_UNREADABLE" and not _paper_retry:      # ── SETTINGS_KEPT_20270102 ── (DEF-470) no limit was reached, nobody can read it: as above\n'
         '                    self.og_refused = ("UNKNOWN: the daily limits cannot be read at this moment", None)\n'
         '                write_audit_log(f"[IC][{self.strategy_id}][ENTRY] RISK_LIMIT_HIT ({over}) → drop")\n'),
        ('            if check_strategy_max_loss(self.strategy_id):\n'
         '                return _skip("strategy max-loss reached")\n',
         '            over = check_strategy_max_loss(self.strategy_id)\n'
         '            if over == "SETTINGS_UNREADABLE":        # ── SETTINGS_KEPT_20270102 ── (DEF-470) asked again until its time has passed\n'
         '                self._second = sec\n'
         '                return False\n'
         '            if over:\n'
         '                return _skip("strategy max-loss reached")\n'),
    ],
    'backend/app/engine/ic/test_ic_later_orders.py': [
        ('# ── ENTRY_ON_TIME_20270101 ── (TD-298, DEF-444, DEF-459) TC-ONTIME-0110…0116\n',
         '# ── ENTRY_ON_TIME_20270101 ── (TD-298, DEF-444, DEF-459) TC-ONTIME-0110…0116   ── SETTINGS_KEPT_20270102 ── (TD-455, DEF-470) TC-KEPT-0070\n'),
        ('def test_tc_ontime_0114_a_user_who_kept_the_built_in_settings(settings, clock):\n',
         '@pytest.mark.parametrize("then", [False, "MAX_LOSS_HIT", "never"])\n'
         'def test_tc_kept_0070_second_condor_and_the_daily_limits_cannot_be_read(settings, clock, monkeypatch, then):\n'
         '    """── SETTINGS_KEPT_20270102 ── (DEF-470) asked again until its time has passed: then it is opened, or the limit is reached, or it is skipped. Said once."""\n'
         '    m, ex, g = _mgr(settings.mine, clock)\n'
         '    _both_stopped(m, ex, g, clock)\n'
         '    due, says = m._second["due"], ["SETTINGS_UNREADABLE"]\n'
         '    monkeypatch.setattr(GM, "check_strategy_max_loss", lambda sid: says[0])\n'
         '    for late in (0, 2, 4, 60, 240):\n'
         '        clock[0] = due + late\n'
         '        m.process_due(due + late)\n'
         '        assert "L1N" not in g.legs and m.second_pending() and "IC_SECOND_SKIPPED" not in ALERTS\n'
         '    if then == "never":\n'
         '        clock[0] = due + m.H_LATE_S + 1\n'
         '    else:\n'
         '        says[0] = then\n'
         '        clock[0] = due + 242\n'
         '    for _ in range(3):\n'
         '        m.process_due(int(clock[0]))\n'
         '    if then is False:\n'
         '        assert [g.legs[i].qty for i in ("L1N", "L2N", "L3N", "L4N")] == [3 * _lot(g)] * 4 and ALERTS.count("IC_SECOND_OPENED") == 1\n'
         '    else:\n'
         '        assert "L1N" not in g.legs and not m.second_pending() and ALERTS.count("IC_SECOND_SKIPPED") == 1\n'
         '\n'
         '\n'
         'def test_tc_ontime_0114_a_user_who_kept_the_built_in_settings(settings, clock):\n'),
    ],
    'backend/app/engine/signal_router.py': [
        ('from app.risk.unread_settings import mode_to_trade, settings_to_trade   # ── ONE_READ_20270101 ──\n',
         'from app.risk.unread_settings import mode_to_trade, settings_now, settings_to_trade   # ── ONE_READ_20270101 ──\n'),
        ('    def _common_gates(self, symbol: str, token: int, candle_ts: int, key: tuple) -> bool:\n'
         '        cfg = load_strategy_config(self.strategy_id)\n'
         '\n'
         '        if not load_global_config().get("trade_on", False):\n',
         '    def _selected(self, symbol: str) -> bool:\n'
         '        """Is it a strike the user trades? (the selection filter of _common_gates; files that cannot be read: it may be one)"""\n'
         '        ce, pe = self._load_selected_symbols()\n'
         '        return not self._sel_read_ok or not (ce or pe) or symbol in ce or symbol in pe\n'
         '\n'
         '    def _common_gates(self, symbol: str, token: int, candle_ts: int, key: tuple) -> bool:\n'
         '        if not load_global_config().get("trade_on", False):\n'),
        ('        if check_strategy_max_loss(self.strategy_id):\n',
         '        # ── SETTINGS_KEPT_20270102 ── (DEF-470) the daily limits and the session window go by one reading, and by none that failed. Only\n'
         '        # a strike that is traded waits for a better one (this thread brings the prices), and its lost trade is said.\n'
         '        cfg = settings_now(self.strategy_id)\n'
         '        if cfg is None and self._selected(symbol):\n'
         '            cfg = settings_to_trade(self.strategy_id, symbol)\n'
         '        if cfg is None:\n'
         '            write_audit_log(f"[ROUTER][{self.strategy_id}] SETTINGS_UNREADABLE → EXIT {symbol} ts={candle_ts}")\n'
         '            return False\n'
         '\n'
         '        if check_strategy_max_loss(self.strategy_id, cfg):\n'),
    ],
    'backend/app/engine/snx_v1/test_sphinx_orders_chain.py': [
        ("IG.start_poll = lambda *a, **k: None                                             # the app's watch over late orders has its own thread: not on this clock\n"
         '\n',
         "IG.start_poll = lambda *a, **k: None                                             # the app's watch over late orders has its own thread: not on this clock\n"
         'REAL_MODE, REAL_FLIP = KS._mode, KS._flip_to_paper                               # ── SETTINGS_KEPT_20270102 ── (kill() puts others in their place)\n'
         '\n'),
        ('    print("units that a given-up sale has sold")\n',
         "    # ── SETTINGS_KEPT_20270102 BEGIN ── (TD-455, DEF-466) KILL's own reading and its switch, on the settings this engine goes by; `blind`: they cannot be read\n"
         '    print("KILL, and the settings cannot be read")\n'
         '    from app.engine.snx_v1.sphinx_manager import SphinxManager\n'
         '    blind, later, note = [False], [], T.OR.SphinxOrders._note_file("kill")\n'
         '    chain()\n'
         '    kill()                                                                       # (its stand-ins for the clock, the book and the alerts)\n'
         '    KS._mode, KS._flip_to_paper, KS._spawn = REAL_MODE, REAL_FLIP, later.append\n'
         '    KS.load_strategy_config_ex = lambda sid: (dict(core.FLAT_DEFAULTS), True) if blind[0] else (dict(CUR["e"].flat if sid == "SNX_V1" else {}), False)\n'
         '    KS.last_mode, KS.save_strategy_config = lambda sid: "LIVE" if sid == "SNX_V1" else "", lambda sid, cfg: CUR["e"].flat.update(cfg)\n'
         '\n'
         '    def app(**k):\n'
         '        """chain(), and the manager reads its settings the same way."""\n'
         '        K, m, e, buy = chain(**k)\n'
         '        m.read = lambda: (dict(core.FLAT_DEFAULTS), True) if blind[0] else SphinxManager.read(m)\n'
         '        m.read()\n'
         '        RT._MANAGER, RT._ENGINE = m, e\n'
         '        KS.register_adapter("SNX_V1", m.kill_adapter)\n'
         '        KC._ex = lambda sid: m.executor._router(m.executor.broker)\n'
         '        KS._HOLD.clear()\n'
         '        return K, m, e, buy\n'
         '    K, m, e, buy = app()\n'
         '    buy()\n'
         '    goes_on(e, 2, 100.0)\n'
         '    mine, blind[0] = dict(e.flat), True\n'
         '    r = KS.kill("SNX_V1")\n'
         '    one = (r["ok"], r["closed"], r["mode_flipped"], r.get("mode_waits"), K.account(), m.killed is not None, note.exists(), e.flat == mine, len(later))\n'
         '    b2 = buy()\n'
         '    goes_on(e, 120, 100.0)\n'
         "    blind[0] = False                                                             # readable again, LIVE with the user's lots, and a signal comes before the app has looked\n"
         '    b3 = buy()\n'
         '    ON.kill_begins("SNX_V1", True), ON.kill_ends("SNX_V1")\n'
         '    gate = ON.open_refused("SNX_V1", None, lambda: True)\n'
         '    check("TC-KEPT-0030", "a real Sphinx trade is closed while the settings cannot be read: sold once, nothing is saved, Sphinx keeps the KILL in mind; no buy at the next signals, not even in the seconds in which they can be read again "\n'
         '          "and still say LIVE", one == (True, 1, False, True, 0, True, True, True, 1) and b2 is None and b3 is None and "not on PAPER yet" in str(gate) and sent() == [("BUY", 200), ("SELL", 200)], (r, one, b2, b3, gate, state()))\n'
         '    blind[0] = True\n'
         '    K, m, e, _ = app(keep=True, t0="12:10", t1="12:10")                          # the app is closed and started again\n'
         '    KS.take_up()\n'
         '    goes_on(e, 60, 100.0)\n'
         '    _, blind[0] = m.read(), False\n'
         '    b4 = m.open_trade(symbol=SYM2, token=TOK[SYM2], side="CE", leg="break", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=.25, lot=20)\n'
         '    was = (b4, m.killed is not None, e.flat["trade_execution_mode"], K.account())\n'
         '    later.pop()()\n'
         '    got = (e.flat["trade_execution_mode"], {k for k in e.flat if e.flat[k] != mine.get(k)}, m.killed, note.exists(), KS._HOLD, KS._hold_note("SNX_V1").exists())\n'
         '    check("TC-KEPT-0031", "the app is started again meanwhile: no buy either; then Sphinx goes to PAPER with the user\'s own settings, and both notes of the KILL are gone", was == (None, True, "LIVE", 0)\n'
         '          and got == ("PAPER", {"trade_execution_mode"}, None, False, {}, False) and sent() == [("BUY", 200), ("SELL", 200)], (was, got, state()))\n'
         '    ON._reset_for_tests()\n'
         '    e.flat.update(trade_execution_mode="LIVE")                                   # the user, later\n'
         '    b5 = m.open_trade(symbol=SYM2, token=TOK[SYM2], side="CE", leg="break", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=.25, lot=20)\n'
         '    check("TC-KEPT-0032", "the user sets it to LIVE again after that: it buys as before", b5 is not None and sent()[2:] == [("BUY", 200)], (b5, state()))\n'
         '    # ── SETTINGS_KEPT_20270102 END ──\n'
         '\n'
         '    print("units that a given-up sale has sold")\n'),
    ],
    'backend/app/engine/test_entry_on_time.py': [
        ('w = World(start="09:15:43", mode="PAPER_LIVE")\n',
         '# ── SETTINGS_KEPT_20270102 BEGIN ── (TD-455, DEF-470) the file cannot be read when the daily limits are looked up, the last look before the orders\n'
         'for secs, what in ((5.0, "for five seconds"), (999.0, "at all")):\n'
         '    for name, limit, hit in (("Tigris 2", TS, None), ("Icarus and Icefield", F.ICM, None), ("Tigris 2", TS, "MAX_LOSS_HIT"), ("Icarus and Icefield", F.ICM, "MAX_LOSS_HIT")):\n'
         '        tig = limit is TS\n'
         '        w = World(start="09:15:43") if tig else icarus_live()\n'
         '        t0 = at("09:16:0") if tig else at("09:18:0")\n'
         '        limit.check_strategy_max_loss = lambda sid: "SETTINGS_UNREADABLE" if w.t < t0 + secs else hit or False\n'
         '        w.run("09:30:00")\n'
         '        codes, lots_ = [a[0] for a in w.alerts], {o[3] for o in w.orders}\n'
         '        opened_ = entered_right(w) if tig else len(condor_of(w)) == 4 and lots_ == {195}\n'
         '        first_ = min((o[0] for o in w.orders), default=0.0) - (0 if tig else 120)\n'
         '        if secs < 99 and not hit:\n'
         '            check("TC-KEPT-0067", f"{name}: the daily limits cannot be read {what} at the entry: asked again every two seconds, then the day is opened in the right size, and nothing is said", opened_ and secs <= first_ <= secs + 3 and "SKIP" not in str(codes), (first_, w.orders, w.alerts))\n'
         '        elif secs < 99:\n'
         '            check("TC-KEPT-0068", f"{name}: …and the limit is reached: no order", not w.orders and not (w.legs() if tig else condor_of(w)), (w.orders, w.alerts))\n'
         '        elif not hit:\n'
         '            check("TC-KEPT-0069", f"{name}: they cannot be read {what} while the entry window lasts: no order, and the day is said as skipped, once", not w.orders and len([c for c in codes if "SKIP" in c]) == 1, (w.orders, w.alerts))\n'
         '        if not tig:\n'
         '            icarus_done()\n'
         '# ── SETTINGS_KEPT_20270102 END ──\n'
         'w = World(start="09:15:43", mode="PAPER_LIVE")\n'),
    ],
    'backend/app/engine/tsg/tsg_manager.py': [
        ('            if check_strategy_max_loss(_sid(self)):\n',
         '            over = check_strategy_max_loss(_sid(self))\n'
         '            if over == "SETTINGS_UNREADABLE":      # ── SETTINGS_KEPT_20270102 ── (DEF-470) no limit was reached, nobody can read it: the day stays open\n'
         '                write_audit_log(f"[{_tg(self)}][ENTRY] the daily limits cannot be read at this moment — asked again while the entry window lasts")\n'
         '                return False\n'
         '            if over:\n'),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('_k("no_new", "warning", "{N}: trade skipped", "New trades are stopped for today.")\n',
         '_k("killed_hold", "warning", "{N}: no new live trade after KILL", "Its settings could not be read, so it is not on Paper yet. The app sets it to Paper as soon as they can be read.")      # ── SETTINGS_KEPT_20270102 ──\n'
         '_k("no_new", "warning", "{N}: trade skipped", "New trades are stopped for today.")\n'),
        ('_k("kill_mode", "error", "{N}: set the mode to Paper", "The app has no open position of it any more, but the mode could not be changed. Set it to Paper in Settings.", SET)\n',
         '_k("kill_later", "warning", "{N}: closed, Paper follows", "Its settings cannot be read now, so nothing was changed in them. It opens no new live trade, and the app sets it to Paper as soon as they can be read.")      # ── SETTINGS_KEPT_20270102 ──\n'
         '_k("kill_mode", "error", "{N}: set the mode to Paper", "The app has no open position of it any more, but the mode could not be changed. Set it to Paper in Settings.", SET)\n'),
        ('    (r"KILL: (BUY|SELL) .*refused|it was killed on that side", "killed_wait"),\n',
         '    (r"it is not on PAPER yet", "killed_hold"), (r"KILL.* Its settings cannot be read", "kill_later"),      # ── SETTINGS_KEPT_20270102 ──\n'
         '    (r"KILL: (BUY|SELL) .*refused|it was killed on that side", "killed_wait"),\n'),
    ],
    'backend/app/event_bus/test_alert_words.py': [
        ('from app.license import license_state as LIC                 # noqa: E402\n',
         'from app.execution.kill_switch import NOT_KEPT, PAPER_LATER    # noqa: E402   (── SETTINGS_KEPT_20270102 ──)\n'
         'from app.license import license_state as LIC                 # noqa: E402\n'),
        ('    ("NO_EXECUTOR", "SENSEX26D3185000CE cannot be sold: the app has no order connection. Sell it in Kite.", "sell_yourself"),\n',
         '    # ── SETTINGS_KEPT_20270102 ── (TD-455, DEF-466) KILL has closed it, and its settings cannot be read\n'
         '    ("KILL_SWITCH", f"VET_V1 KILL: now flat. {PAPER_LATER}", "kill_later"),\n'
         '    ("CRITICAL", f"SNX_V1 KILL: flat. {PAPER_LATER}{NOT_KEPT}", "kill_later"),\n'
         '    ("KILL_SWITCH", "VET_V1 KILL: it was closed before, but its settings could not be read then. They can be read again: mode → PAPER.", "kill_ok"),\n'
         '    ("CRITICAL", "VET_V1 KILL: its settings can be read again, but MODE FLIP FAILED. Set it to PAPER in Settings; it opens no new LIVE trade before that.", "kill_mode"),\n'
         '    ("ENTRY_FAILED", f"VET_V1: KILL: SELL {SYM} refused — KILL has closed this strategy, and it is not on PAPER yet", "killed_hold"),\n'
         '    ("NO_EXECUTOR", "SENSEX26D3185000CE cannot be sold: the app has no order connection. Sell it in Kite.", "sell_yourself"),\n'),
    ],
    'backend/app/execution/kill_switch.py': [
        ('#     ok False, and nothing is ever sent for it.\n'
         '# ============================================================================\n',
         '#     ok False, and nothing is ever sent for it.\n'
         '#\n'
         '# ── SETTINGS_KEPT_20270102 ── (DEF-466; decided by Anbu on 2 Jan 2027) the settings file is there and cannot be read: too many open files, a\n'
         "# disk fault, a damaged file. The loader gives the app's built-in settings then (10 lots for most, every switch on).\n"
         "#   * Nothing is saved from them. WAS: they went over the user's own, with the mode on PAPER, and the next switch to LIVE began with 10 lots.\n"
         '#   * KILL closes all the same when the settings said LIVE at the last reading that came through, or when the app has a real position or\n'
         '#     order of the strategy. WAS: refused, "not in LIVE mode". A watch goes on too. WAS: it stopped after one reading that failed.\n'
         '#   * Everything closed, and they still cannot be read: the switch to PAPER waits ("mode_waits" in the report, _hold). Until it is done the\n'
         '#     strategy opens no new real trade, also after a restart of the app. As soon as they can be read it goes to PAPER, and that is said.\n'
         '# ============================================================================\n'),
        ('import threading\n',
         'import errno\n'
         'import shutil\n'
         'import threading\n'),
        ('from app.config.strategy_loader import load_strategy_config, save_strategy_config\n',
         'from app.config.strategy_loader import last_mode, load_strategy_config_ex, save_strategy_config   # ── SETTINGS_KEPT_20270102 ──\n'),
        ('def _mode(sid: str) -> str:\n'
         '    try:\n'
         '        cfg = load_strategy_config(sid) or {}\n'
         '        return str(cfg.get("trade_execution_mode") or "OFF").upper()\n'
         '    except Exception as e:\n'
         '        write_audit_log(f"[KILL][{sid}][CFG_READ_ERR] {e!r}")\n'
         '        return "OFF"\n',
         'UNREAD = "UNREAD"                   # ── SETTINGS_KEPT_20270102 ── no mode: the settings cannot be read at this moment\n'
         'FLIP_TRIES, FLIP_PAUSE = 5, 0.5     # they are asked for so often before the switch to PAPER has to wait\n'),
        ('def _flip_to_paper(sid: str) -> bool:\n',
         'def _mode(sid: str) -> str:\n'
         '    """OFF, PAPER, LIVE … as the settings say it now, or UNREAD."""\n'
         '    try:\n'
         '        cfg, unread = load_strategy_config_ex(sid)\n'
         '        return UNREAD if unread else str((cfg or {}).get("trade_execution_mode") or "OFF").upper()\n'
         '    except Exception as e:                          # what stands in the file is no settings\n'
         '        write_audit_log(f"[KILL][{sid}][CFG_READ_ERR] {e!r}")\n'
         '        return UNREAD                               # WAS: "OFF"\n'
         '\n'
         '\n'
         'def _mode_said(sid: str) -> str:\n'
         '    """For a page: the mode now, or the one they said last while they cannot be read."""\n'
         '    mode = _mode(sid)\n'
         '    return mode if mode != UNREAD else last_mode(sid) or "UNKNOWN"\n'
         '\n'
         '\n'
         'def _flip_to_paper(sid: str, tries: int = FLIP_TRIES) -> Optional[bool]:\n'),
        ('    Called ONLY after the adapter verified flat."""\n'
         '    try:\n'
         '        cfg = load_strategy_config(sid) or {}\n'
         '        prev = cfg.get("trade_execution_mode")\n'
         '        cfg["trade_execution_mode"] = "PAPER"\n'
         '        save_strategy_config(sid, cfg)\n'
         '        write_audit_log(f"[KILL][{sid}] mode {prev} → PAPER")\n'
         '        return True\n'
         '    except Exception as e:\n'
         '        write_audit_log(f"[KILL][{sid}][MODE_FLIP_FAIL] {e!r}")\n'
         '        return False\n',
         '    Called ONLY after the adapter verified flat.\n'
         '    ── SETTINGS_KEPT_20270102 ── True = on PAPER, False = it could not be saved, None = the settings cannot be read: nothing was saved."""\n'
         '    for n in range(tries):\n'
         '        if n:\n'
         '            _sleep(FLIP_PAUSE)\n'
         '        try:\n'
         '            cfg, unread = load_strategy_config_ex(sid)\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[KILL][{sid}][CFG_READ_ERR] {e!r}")\n'
         '            unread = True\n'
         '        if unread:\n'
         '            if n == 0 and tries > 1:\n'
         '                _keep_note(sid, say=False)          # the app may be closed while this waits; a try that works takes it away again\n'
         '            continue\n'
         '        try:\n'
         '            cfg = cfg or {}\n'
         '            prev = cfg.get("trade_execution_mode")\n'
         '            cfg["trade_execution_mode"] = "PAPER"\n'
         '            save_strategy_config(sid, cfg)\n'
         '        except Exception as e:\n'
         '            if getattr(e, "errno", None) in (errno.EMFILE, errno.ENFILE):\n'
         '                continue                            # too many open files, a moment after the reading: the same fault\n'
         '            write_audit_log(f"[KILL][{sid}][MODE_FLIP_FAIL] {e!r}")\n'
         '            with _HOLD_LOCK:\n'
         '                if sid not in _HOLD:\n'
         '                    _drop_note(sid)\n'
         '            return False\n'
         '        write_audit_log(f"[KILL][{sid}] mode {prev} → PAPER")\n'
         '        _hold_over(sid)\n'
         '        return True\n'
         '    write_audit_log(f"[KILL][{sid}] its settings cannot be read: nothing is saved over them, the switch to PAPER waits")\n'
         '    return None\n'),
        ('def _notify_critical(msg: str):\n'
         '    try:\n',
         'def _notify_critical(msg: str):\n'
         '    _phone(msg, "error")\n'
         '\n'
         '\n'
         'def _phone(msg: str, severity: str, sid: Optional[str] = None) -> None:      # ── SETTINGS_KEPT_20270102 ── (what is no emergency gets no siren)\n'
         '    """sid: what stands in the bell already is not put there once more. It is on PAPER by then, and goes to the phone all the same."""\n'
         '    try:\n'),
        ('        notify_critical({"message": msg, "severity": "error"})\n',
         '        notify_critical({"message": msg, "severity": severity, **({"strategy_id": sid, "mode": "LIVE"} if sid else {})})\n'),
        ('        pass\n'
         '\n',
         '        pass\n'
         '\n'
         '\n'
         '# ── SETTINGS_KEPT_20270102 BEGIN ── (DEF-466) closed by KILL, and its settings cannot be read: the switch to PAPER waits\n'
         'PAPER_LATER = ("Its settings cannot be read now, so nothing was changed in them. It opens no new LIVE trade, and the app sets it to PAPER "\n'
         '               "as soon as they can be read.")\n'
         'NOT_KEPT = " If the app is restarted before that, set it to PAPER in Settings."\n'
         'HOLD_LATER = 30.0                       # they are looked at so often once the switch has waited for WATCH_SECS\n'
         '_HOLD: Dict[str, Optional[object]] = {}      # the strategies whose switch waits -> the mark of the thread that will do it, None = there is none\n'
         '_HOLD_LOCK = threading.Lock()\n'
         '\n'
         '\n'
         'def _hold_note(sid: str):\n'
         '    """For a restart of the app. A folder, not a file: with too many open files no file can be written, and an empty folder can be made."""\n'
         '    from app.utils.app_paths import STATE_DIR\n'
         '    return STATE_DIR / f"kill_waits_{sid}"\n'
         '\n'
         '\n'
         'def _keep_note(sid: str, say: bool = True) -> bool:\n'
         '    try:\n'
         '        _hold_note(sid).mkdir(parents=True, exist_ok=True)\n'
         '        return True\n'
         '    except Exception as e:\n'
         '        if say:\n'
         '            write_audit_log(f"[KILL][{sid}][HOLD] no note on disk, a restart would forget it: {e!r}")\n'
         '        return False\n'
         '\n'
         '\n'
         'def _drop_note(sid: str) -> None:\n'
         '    """Without a file slot, like the note itself: one that stayed would take the strategy off LIVE at some later start of the app."""\n'
         '    try:\n'
         '        note = _hold_note(sid)\n'
         '        try:\n'
         '            note.rmdir()\n'
         '        except FileNotFoundError:\n'
         '            pass\n'
         '        except OSError:                             # Finder leaves a file of its own in a folder that was looked at\n'
         '            gone = note.with_name(f"kill_waited_{sid}_{time.time_ns()}")\n'
         '            note.rename(gone)\n'
         '            shutil.rmtree(gone, ignore_errors=True)\n'
         '    except Exception as e:\n'
         '        write_audit_log(f"[KILL][{sid}][HOLD] its note is still on disk: {e!r}")\n'
         '\n'
         '\n'
         'def _hold(sid: str) -> bool:\n'
         '    """No new real trade of this strategy before it is on PAPER. → is it on disk too?"""\n'
         '    from app.execution import order_notes as ON\n'
         '    with _HOLD_LOCK:\n'
         '        ON.kill_holds(sid, True)\n'
         '        kept = _keep_note(sid)\n'
         '        running, me = _HOLD.get(sid), object()\n'
         '        _HOLD[sid] = running or me\n'
         '    if not running:\n'
         '        try:\n'
         '            _spawn(lambda: _switch_later(sid, me))\n'
         '        except Exception as e:                      # no thread to be had: the next KILL tries again, or the next start of the app\n'
         '            _HOLD[sid] = None\n'
         '            write_audit_log(f"[KILL][{sid}][HOLD] nobody can switch it later: {e!r}")\n'
         '    return kept\n'
         '\n'
         '\n'
         'def _hold_over(sid: str) -> None:\n'
         '    """It is on PAPER, or the user has set another mode himself."""\n'
         '    with _HOLD_LOCK:\n'
         '        if sid in _HOLD:\n'
         '            from app.execution import order_notes as ON\n'
         '            del _HOLD[sid]\n'
         '            ON.kill_holds(sid, False)\n'
         '        _drop_note(sid)\n'
         '\n'
         '\n'
         'def _switch_later(sid: str, me: object) -> None:\n'
         '    """Background: to PAPER as soon as the settings can be read, however long that takes."""\n'
         '    t0, told = _clock(), False\n'
         '    try:\n'
         '        while True:\n'
         '            _sleep(WATCH_POLL if _clock() - t0 < WATCH_SECS else HOLD_LATER)\n'
         '            if _HOLD.get(sid) is not me:            # done meanwhile: by the next KILL, or by Sphinx itself after a restart (and a later KILL may wait again)\n'
         '                return\n'
         '            mode = _mode(sid)\n'
         '            if mode == UNREAD:\n'
         '                with _HOLD_LOCK:\n'
         '                    if _HOLD.get(sid) is me:\n'
         '                        _keep_note(sid, say=False)\n'
         '                continue\n'
         '            if mode not in LIVE_MODES:\n'
         '                write_audit_log(f"[KILL][{sid}][HOLD] mode is {mode} already — nothing to switch")\n'
         '                _hold_over(sid)\n'
         '                return\n'
         '            flipped = _flip_to_paper(sid, tries=1)\n'
         '            if flipped:\n'
         '                if sid in _SNX_LIKE:\n'
         '                    _snx(sid, lambda m: m.kill_pressed(False))\n'
         '                _say_paper(sid)\n'
         '                return\n'
         '            if flipped is False and not told:       # they can be read, and not be saved (a full disk): it goes on trying, and opens nothing\n'
         '                told = True\n'
         '                text = f"{sid} KILL: its settings can be read again, but MODE FLIP FAILED. Set it to PAPER in Settings; it opens no new LIVE trade before that."\n'
         '                record_alert("KILL_SWITCH", text, severity="error", strategy_id=sid)\n'
         '                _phone(text, "error", sid)\n'
         '    except Exception as e:\n'
         '        write_audit_log(f"[KILL][{sid}][HOLD] {e!r}")\n'
         '    finally:\n'
         '        with _HOLD_LOCK:\n'
         '            if _HOLD.get(sid) is me:\n'
         '                _HOLD[sid] = None\n'
         '\n'
         '\n'
         'def _say_paper(sid: str) -> None:\n'
         '    """The whole story once more: with too many open files the first message may never have reached the phone."""\n'
         '    text = f"{sid} KILL: it was closed before, but its settings could not be read then. They can be read again: mode → PAPER."\n'
         '    record_alert("KILL_SWITCH", text, severity="info", strategy_id=sid)\n'
         '    _phone(text, "info", sid)\n'
         '\n'
         '\n'
         'def _paper_later(sid: str) -> str:\n'
         '    """KILL got it flat, and its settings cannot be read. → what is to be said about it."""\n'
         '    return PAPER_LATER if _hold(sid) else PAPER_LATER + NOT_KEPT\n'
         '\n'
         '\n'
         'def take_up() -> None:\n'
         '    """At the start of the app, before any strategy runs: a switch that still had to wait when the app was closed goes on waiting."""\n'
         '    for sid in list(KILL_STRATEGIES):\n'
         '        if _hold_note(sid).exists():\n'
         '            write_audit_log(f"[KILL][{sid}][HOLD] from before the restart: no new LIVE trade before it is on PAPER")\n'
         '            _hold(sid)\n'
         '# ── SETTINGS_KEPT_20270102 END ──\n'
         '\n'),
        ('    that was not through when the app was closed.)"""\n'
         '    flipped = _flip_to_paper(sid)\n',
         '    that was not through when the app was closed.)"""\n'
         '    waited = sid in _HOLD                           # ── SETTINGS_KEPT_20270102 ──\n'
         '    flipped = _flip_to_paper(sid)\n'),
        ('                    f"mode_flipped={flipped}")\n'
         '    record_alert("KILL_SWITCH",\n'
         '                 f"{sid}: now flat — "\n'
         '                 + ("mode → PAPER" if flipped else\n'
         '                    "MODE FLIP FAILED, set PAPER in Settings"),\n'
         '                 severity="info" if flipped else "error",\n'
         '                 strategy_id=sid)\n'
         '    if not flipped:\n',
         '                    f"mode_flipped={bool(flipped)}")\n'
         '    if flipped is None:                             # ── SETTINGS_KEPT_20270102 ──\n'
         '        text = f"{sid} KILL: now flat. {_paper_later(sid)}"\n'
         '        if sid in _SNX_LIKE:                        # after a restart it has just let go of the KILL itself\n'
         '            _snx(sid, lambda m: m.kill_pressed())\n'
         '        if not waited:                              # else that has been said\n'
         '            record_alert("KILL_SWITCH", text, severity="warning", strategy_id=sid)\n'
         '            _phone(text, "warning", sid)\n'
         '    elif flipped and waited:\n'
         '        _say_paper(sid)\n'
         '    else:\n'
         '        record_alert("KILL_SWITCH",\n'
         '                     f"{sid}: now flat — "\n'
         '                     + ("mode → PAPER" if flipped else\n'
         '                        "MODE FLIP FAILED, set PAPER in Settings"),\n'
         '                     severity="info" if flipped else "error",\n'
         '                     strategy_id=sid)\n'
         '    if flipped is False:\n'),
        ('        if mode not in LIVE_MODES:\n'
         '            write_audit_log(f"[KILL][{sid}][WATCH] mode is now {mode} — "\n',
         '        if mode not in LIVE_MODES and mode != UNREAD:      # ── SETTINGS_KEPT_20270102 ── WAS: one reading that failed counted as PAPER\n'
         '            write_audit_log(f"[KILL][{sid}][WATCH] mode is now {mode} — "\n'),
        ('def eligibility() -> Dict[str, dict]:\n',
         'def eligibility(only: Optional[str] = None) -> Dict[str, dict]:\n'),
        ('    for sid in KILL_STRATEGIES:\n',
         '    for sid in ([only] if only else KILL_STRATEGIES):\n'),
        ('        eligible = (mode in ("LIVE", "PAPER_LIVE"))   # ── FLEET_MODES_20260923 ──\n',
         '        unread = mode == UNREAD                       # ── SETTINGS_KEPT_20270102 ── (DEF-466) then the mode they said last counts\n'
         '        if unread:\n'
         '            mode = last_mode(sid) or "UNKNOWN"\n'
         '        eligible = (mode in ("LIVE", "PAPER_LIVE"))   # ── FLEET_MODES_20260923 ──\n'),
        ('        out[sid] = {"eligible": eligible, "mode": mode, "reason": reason,\n',
         '        if unread and not eligible:                   # ── SETTINGS_KEPT_20270102 ──\n'
         '            left = _book_left(sid)                    # -1 = the book cannot be read either: KILL may look, but not at one that said PAPER or OFF before\n'
         '            if left > 0 or _entry_on_way(sid) or (left < 0 and mode == "UNKNOWN"):\n'
         '                eligible, reason = True, "LIVE trade or order open, its settings cannot be read"\n'
         '        out[sid] = {"eligible": eligible, "mode": mode, "reason": reason,\n'),
        ('    elig = eligibility().get(sid) or {}\n',
         '    elig = eligibility(sid).get(sid) or {}           # ── SETTINGS_KEPT_20270102 ── WAS: all strategies were asked first\n'),
        ('            if not flipped:\n',
         '            if flipped is None:                     # ── SETTINGS_KEPT_20270102 ──\n'
         '                later = _paper_later(sid)\n'
         '                detail.append(later)\n'
         '            elif not flipped:\n'),
        ('                         + (", mode → PAPER" if flipped else\n',
         '                         + (", mode → PAPER" if flipped else f". {later}" if flipped is None else\n'),
        ('                         severity="info" if flipped else "error",\n',
         '                         severity="info" if flipped else "warning" if flipped is None else "error",\n'),
        ('            after = _at_the_broker(sid)             # ── ACCOUNT_GUARD_20261224 ──\n',
         '            if flipped is None:                     # ── SETTINGS_KEPT_20270102 ──\n'
         '                _phone(f"{sid} KILL: flat. {later}", "warning", sid)\n'
         '            after = _at_the_broker(sid)             # ── ACCOUNT_GUARD_20261224 ──\n'),
        ('                    "remaining": 0, "mode_flipped": flipped, "detail": detail, **after}\n',
         '                    "remaining": 0, "mode_flipped": bool(flipped), **({"mode_waits": True} if flipped is None else {}), "detail": detail, **after}\n'),
        ('                    "detail": detail, "watching": watching, "mode": _mode(sid)}\n',
         '                    "detail": detail, "watching": watching, "mode": _mode_said(sid)}\n'),
    ],
    'backend/app/execution/order_notes.py': [
        ('#     that did not get flat keeps this up until its watch has seen the strategy flat (kill_watched).\n',
         '#     that did not get flat keeps this up until its watch has seen the strategy flat (kill_watched). One that got it flat\n'
         '#     and could not read its settings keeps this up until the strategy is on PAPER (kill_holds, ── SETTINGS_KEPT_20270102 ──).\n'),
        ('_BOOKED: Dict[str, List[dict]] = {}         # ── BB_WATCHER_20261225 ── {"id": closing order, "symbol", "qty", "t"}: see leg_booked\n',
         '_HOLD: set = set()                          # ── SETTINGS_KEPT_20270102 ── closed by KILL, and not on PAPER yet: see kill_holds\n'
         '_BOOKED: Dict[str, List[dict]] = {}         # ── BB_WATCHER_20261225 ── {"id": closing order, "symbol", "qty", "t"}: see leg_booked\n'),
        ('def _window(sid: str) -> Optional[dict]:\n',
         'def kill_holds(sid: str, on: bool) -> None:\n'
         '    """── SETTINGS_KEPT_20270102 ── (DEF-466) KILL has closed it, and its settings cannot be read, so it cannot be set to PAPER yet (on). Off once it\n'
         '    is, however long that takes. Also right after a start of the app, without a KILL in this run."""\n'
         '    with _LOCK:\n'
         '        (_HOLD.add if on else _HOLD.discard)(sid)\n'
         '\n'
         '\n'
         'def _window(sid: str) -> Optional[dict]:\n'),
        ('        if (_KILL.get(sid) or {}).get("watched"):\n',
         '        if sid in _HOLD:                    # ── SETTINGS_KEPT_20270102 ──\n'
         '            return "KILL has closed this strategy, and it is not on PAPER yet"\n'
         '        if (_KILL.get(sid) or {}).get("watched"):\n'),
        ('        for d in (_NOTES, _GTTS, _CALLS, _LAST, _KILL, _BOOKED):\n',
         '        for d in (_NOTES, _GTTS, _CALLS, _LAST, _KILL, _BOOKED, _HOLD):\n'),
    ],
    'backend/app/execution/test_kill_switch.py': [
        ('_scl.load_strategy_config = lambda sid: dict(CFG.get(sid) or {})\n',
         '_scl.load_strategy_config_ex = lambda sid: (dict(CFG.get(sid) or {}), False)      # ── SETTINGS_KEPT_20270102 ── (settings, could they not be read?)\n'
         '_scl.last_mode = lambda sid: ""\n'),
    ],
    'backend/app/execution/test_kill_switch_adapters.py': [
        ('import time\n',
         'import tempfile\n'
         'import time\n'),
        ('_mk("app.event_bus.audit_logger").write_audit_log = AUDIT.append\n',
         '_mk("app.utils"), _mk("app.utils.app_paths")      # ── SETTINGS_KEPT_20270102 ── where KILL\'s note for a restart is: a folder that is not there\n'
         'sys.modules["app.utils.app_paths"].STATE_DIR = Path(tempfile.gettempdir()) / "kill_adapters_no_state"\n'
         '_mk("app.event_bus.audit_logger").write_audit_log = AUDIT.append\n'),
        ('_scl.load_strategy_config = _load\n',
         '_scl.load_strategy_config_ex = lambda sid: (_load(sid), False)      # ── SETTINGS_KEPT_20270102 ── (settings, could they not be read?); the faults are in test_kill_unread.py\n'
         '_scl.last_mode = lambda sid: ""\n'),
        ('    assert KS._mode("SCALP_V1") == "OFF"\n'
         '    assert "[KILL][SCALP_V1][CFG_READ_ERR] OSError(\'cfg unreadable\')" in AUDIT\n',
         '    assert KS._mode("SCALP_V1") == KS.UNREAD                        # ── SETTINGS_KEPT_20270102 ── (DEF-466) WAS: "OFF", and KILL refused to close it\n'
         '    assert "[KILL][SCALP_V1][CFG_READ_ERR] OSError(\'cfg unreadable\')" in AUDIT\n'),
    ],
    'backend/app/license/config_override_applier.py': [
        ('      non-overridden keys are never re-stomped by the 6h heartbeat.\n'
         '\n',
         '      non-overridden keys are never re-stomped by the 6h heartbeat.\n'
         '  D6  ── SETTINGS_KEPT_20270102 ── (DEF-466) A strategy whose settings cannot\n'
         '      be read or saved at this moment: nothing is saved for it, and it is noted\n'
         '      as "pending"; the next pass does those, and only those. WAS: the change\n'
         "      was made in the built-in settings and saved over the user's own, or it\n"
         '      was lost for good, because the set counted as applied.\n'
         '      LIVE is not made up for later: a KILL or the user may have set the\n'
         '      strategy to PAPER since.\n'
         '\n'),
        ('def _read_state() -> dict:\n',
         'def _read_state():\n'
         '    """What was applied last. None = the file is there and cannot be read (── SETTINGS_KEPT_20270102 ── WAS: {}, and the whole set was\n'
         '    applied again over what the user had changed since)."""\n'),
        ('            return json.load(f)\n',
         '            state = json.load(f)\n'
         '        return state if isinstance(state, dict) else {}\n'
         '    except FileNotFoundError:\n'
         '        return {}\n'
         '    except OSError:\n'
         '        return None\n'),
        ('    if state.get("hash") == new_hash:\n'
         '        return  # D5 — unchanged set, nothing to do\n',
         '    if state is None:\n'
         '        write_audit_log("[CFG_OVERRIDE] what was applied last cannot be read — nothing is done, the next pass tries again")\n'
         '        return\n'
         '    late = state.get("hash") == new_hash\n'
         '    if late:\n'
         '        overrides = {s: p for s, p in overrides.items() if s in (state.get("pending") or [])}      # ── SETTINGS_KEPT_20270102 ── (D6)\n'
         '        if not overrides:\n'
         '            return  # D5 — unchanged set, nothing to do\n'),
        ('        load_strategy_config,\n',
         '        load_strategy_config_ex,\n'),
        ('    applied = []\n',
         '    applied, pending = [], []\n'),
        ("            # ── EMBER_F_20270101 ── (TD-438) LIVE in an entry from before Ember's new rules does not start the new ones: name their edition in it\n",
         '            # ── SETTINGS_KEPT_20270102 ── (D6) LIVE is never made up for later: a KILL or the user may have set it to PAPER since\n'
         '            if late and patch.get(_MODE_KEY) in ("LIVE", "PAPER_LIVE"):\n'
         '                write_audit_log(f"[CFG_OVERRIDE] {strategy_id}: {patch.pop(_MODE_KEY)} left out, its settings could not be read when it came — set it in the app")\n'
         '\n'
         "            # ── EMBER_F_20270101 ── (TD-438) LIVE in an entry from before Ember's new rules does not start the new ones: name their edition in it\n"),
        ('            cfg = load_strategy_config(strategy_id)\n',
         '            try:\n'
         '                cfg, unread = load_strategy_config_ex(strategy_id)\n'
         '            except Exception as e:                        # (what stands in the file is no settings)\n'
         '                cfg, unread = None, e\n'
         '            if unread:                                    # ── SETTINGS_KEPT_20270102 ── (D6)\n'
         '                pending.append(strategy_id)\n'
         '                write_audit_log(f"[CFG_OVERRIDE] {strategy_id}: its settings cannot be read — nothing saved, the next pass tries again")\n'
         '                continue\n'),
        ('            # Fail soft per strategy — one bad patch must not block others.\n'
         '            write_audit_log(\n',
         '            # Fail soft per strategy — one bad patch must not block others.\n'
         '            if isinstance(e, OSError) and strategy_id not in applied:      # ── SETTINGS_KEPT_20270102 ── (D6) not saved\n'
         '                pending.append(strategy_id)\n'
         '            write_audit_log(\n'),
        ('    })\n',
         '        **({"pending": pending} if pending else {}),      # ── SETTINGS_KEPT_20270102 ── (D6)\n'
         '    })\n'),
    ],
    'backend/app/marketdata/zerodha_tick_engine.py': [
        ('                    _mode = str(_strategy_mode("SCALP_V1") or "").upper()\n',
         '                    _mode = str(_strategy_mode("SCALP_V1") or "LIVE").upper()      # ── SETTINGS_KEPT_20270102 ── "" = cannot be read\n'),
        ('            already_blocked = is_day_blocked("SCALP_V1")\n',
         '            from app.config.strategy_loader import last_mode      # ── SETTINGS_KEPT_20270102 ──\n'
         '            already_blocked = is_day_blocked("SCALP_V1")\n'),
        ('            # is what stops the every-3s square-off log spam.\n'
         '            try:\n',
         '            # is what stops the every-3s square-off log spam.\n'
         '            # ── SETTINGS_KEPT_20270102 ── which trades: those of the mode in the settings; they cannot be read: of the mode at the last good\n'
         '            # reading. A limit of the paper book never closes a real trade that is still open from before the switch to PAPER.\n'
         '            mode = _strategy_mode("SCALP_V1") or last_mode("SCALP_V1")\n'
         '            if not mode:\n'
         '                return\n'
         '            try:\n'),
        ('            )\n'
         '\n'
         '            mode = _strategy_mode("SCALP_V1")\n'
         '\n'
         '            if mode == "PAPER":\n',
         '            )\n'
         '\n'
         '            if mode == "PAPER":\n'),
    ],
    'backend/app/risk/account_guard.py': [
        ('                _row(job, sid, state="closed" if had else "nothing_open", unchecked=r.get("checked") is False,\n',
         '                _row(job, sid, state="closed" if had else "nothing_open", unchecked=r.get("checked") is False, waits=bool(r.get("mode_waits")),      # ── SETTINGS_KEPT_20270102 ──\n'),
        ('                         "" if r.get("error") or r.get("mode_flipped") else "Flat, but still in LIVE mode. Switch it to PAPER in Settings.",\n',
         '                         "" if r.get("error") or r.get("mode_flipped") else f"Flat. {KS.PAPER_LATER}" if r.get("mode_waits") else      # ── SETTINGS_KEPT_20270102 ──\n'
         '                         "Flat, but still in LIVE mode. Switch it to PAPER in Settings.",\n'),
        ('    if KS._mode(sid) in KS.LIVE_MODES or _held(sid) != 0:\n',
         '    if KS._mode(sid) in (*KS.LIVE_MODES, KS.UNREAD) or _held(sid) != 0:      # ── SETTINGS_KEPT_20270102 ── UNREAD: nobody knows it at this moment\n'),
        ('        if r["state"] in ("still_open", "unknown") or r.get("unchecked"):\n',
         '        if r.get("waits"):                          # ── SETTINGS_KEPT_20270102 ── its switch to PAPER waited: done by now?\n'
         '            from app.execution import kill_switch as KS\n'
         '            if r["id"] not in KS._HOLD:\n'
         '                r.update(waits=False, detail=r["detail"].replace(KS.PAPER_LATER, "It is not LIVE any more."))\n'
         '                _row(real, r["id"], waits=False, detail=r["detail"])\n'
         '        if r["state"] in ("still_open", "unknown") or r.get("unchecked"):\n'),
    ],
    'backend/app/risk/risk_mtm_guard.py': [
        ('#   STALE / PHANTOM price is worse than waiting one more cycle.\n'
         '# ============================================================================\n',
         '#   STALE / PHANTOM price is worse than waiting one more cycle.\n'
         '#   ── SETTINGS_KEPT_20270102 ── (DEF-470) Settings that cannot be read are such an uncertainty: nothing is sold by them, and a block\n'
         "#   that stands stays. WAS: the built-in settings (PAPER, no limit) counted as the user's: one failed reading deleted a day block, and\n"
         '#   a position was weighed against the P&L of the other book. One check goes by ONE reading (cfg); it does not wait for a better one,\n'
         '#   because these checks run in the thread that brings the prices, every three seconds.\n'
         '# ============================================================================\n'),
        ('from app.event_bus.audit_logger import write_audit_log\n'
         'from app.config.strategy_loader import load_strategy_config\n'
         'from app.marketdata.ltp_store import LTPStore\n',
         'from app.event_bus.audit_logger import write_audit_log\n'
         'from app.marketdata.ltp_store import LTPStore\n'),
        ('    _strategy_mode,\n',
         '    _limits,                  # ── SETTINGS_KEPT_20270102 ── WAS: a copy of it here\n'
         '    _strategy_mode,\n'),
        ('    REASON_MAX_PROFIT,\n'
         ')\n'
         '\n'
         '\n',
         '    REASON_MAX_PROFIT,\n'
         ')\n'
         'from app.config.strategy_loader import last_mode\n'
         'from app.risk.unread_settings import settings_now\n'
         '\n'
         '\n'),
        ('def is_day_blocked(strategy_id: str) -> bool:\n',
         'def is_day_blocked(strategy_id: str, cfg: Optional[dict] = None) -> bool:\n'),
        ('    breach today — RE-VALIDATED against the current limits and realised P&L.\n'
         '\n',
         '    breach today — RE-VALIDATED against the current limits and realised P&L.\n'
         "    cfg = the caller's one reading of the settings.\n"
         '\n'),
        ('    max_loss, max_profit = _limits(strategy_id)\n'
         '\n',
         '    cfg = settings_now(strategy_id) if cfg is None else cfg      # ── SETTINGS_KEPT_20270102 ── limits and book from one reading\n'
         '    if cfg is None:\n'
         '        return True\n'
         '    max_loss, max_profit = _limits(strategy_id, cfg)\n'
         '\n'),
        ('\n'
         '    realised = today_realised_pnl(strategy_id)\n'
         '    if realised is None:\n'
         "        # Can't determine P&L → keep the block (conservative).\n",
         '\n'
         '    realised = today_realised_pnl(strategy_id, cfg)\n'
         '    if realised is None:\n'
         "        # Can't determine P&L → keep the block (conservative).\n"),
        ('    )\n'
         '    clear_day_block(strategy_id)\n'
         '    return False\n'
         '\n'
         '\n'
         '# ---------------------------------------------------------------------------\n'
         '# Limits (positive rupee magnitudes; 0 = disabled). Mirrors the entry guard.\n'
         '# ---------------------------------------------------------------------------\n'
         '\n'
         'def _limits(strategy_id: str) -> Tuple[Optional[float], Optional[float]]:\n'
         '    try:\n'
         '        cfg = load_strategy_config(strategy_id)\n'
         '        ml = float(cfg.get("max_loss", 0) or 0)\n'
         '        mp = float(cfg.get("max_profit", 0) or 0)\n'
         '        return abs(ml), abs(mp)\n'
         '    except Exception as e:\n'
         '        write_audit_log(f"[MTM][ERROR] limit fetch failed STRATEGY={strategy_id} ERR={e}")\n'
         '        return None, None\n'
         '\n'
         '\n'
         '# ---------------------------------------------------------------------------\n'
         '# LTP resolution: LTPStore first, REST fallback. Returns None if unresolvable.\n',
         '    )\n'
         '    clear_day_block(strategy_id)\n'
         '    return False\n'
         '\n'
         '\n'
         '# ---------------------------------------------------------------------------\n'
         '# LTP resolution: LTPStore first, REST fallback. Returns None if unresolvable.\n'),
        ('def _evaluate(strategy_id: str, positions, executor=None) -> str:\n',
         'def _evaluate(strategy_id: str, positions, executor=None, cfg: Optional[dict] = None) -> str:\n'),
        ('    max_loss, max_profit = _limits(strategy_id)\n'
         '    if max_loss is None:                      # config read error\n',
         '    cfg = settings_now(strategy_id) if cfg is None else cfg      # ── SETTINGS_KEPT_20270102 ── one reading for the whole check\n'
         '    if cfg is None:\n'
         '        return REASON_MTM_OK\n'
         '    max_loss, max_profit = _limits(strategy_id, cfg)\n'
         '    if max_loss is None:                      # config read error\n'),
        ('    if is_day_blocked(strategy_id):\n',
         '    if is_day_blocked(strategy_id, cfg):\n'),
        ('\n'
         '    realised = today_realised_pnl(strategy_id)\n'
         '    if realised is None:\n'
         '        # Realised P&L unavailable → indeterminate → fail open (do not close).\n',
         '\n'
         '    realised = today_realised_pnl(strategy_id, cfg)\n'
         '    if realised is None:\n'
         '        # Realised P&L unavailable → indeterminate → fail open (do not close).\n'),
        ('    if _strategy_mode(sid) == "PAPER":\n'
         '        return _has_open(_open_positions_paper(sid))\n',
         '    if (_strategy_mode(sid) or last_mode(sid)) == "PAPER":      # ── SETTINGS_KEPT_20270102 ── they cannot be read: the mode at the last good reading\n'
         '        return _has_open(_open_positions_paper(sid))\n'),
        ('    if _strategy_mode(sid) == "PAPER":\n'
         '        positions = _open_positions_paper(sid)\n',
         '    cfg = settings_now(sid)      # ── SETTINGS_KEPT_20270102 ── which positions, which P&L and which limit: one reading\n'
         '    if cfg is None:\n'
         '        return REASON_MTM_OK\n'
         '    if cfg.get("trade_execution_mode", "PAPER") == "PAPER":\n'
         '        positions = _open_positions_paper(sid)\n'),
        ('    return _evaluate(sid, positions, executor=executor)\n',
         '    return _evaluate(sid, positions, executor=executor, cfg=cfg)\n'),
    ],
    'backend/app/risk/strategy_max_loss_guard.py': [
        ('# Fail-safe: if P&L cannot be determined, block (fail closed).\n'
         '#\n',
         '# Fail-safe: if P&L cannot be determined, block (fail closed).\n'
         '#\n'
         '# ── SETTINGS_KEPT_20270102 ── (DEF-470) SETTINGS THAT CANNOT BE READ (too many open files, a disk fault):\n'
         '#   load_strategy_config() gives the built-in settings then, and raises nothing. Those have no limit and say PAPER: a new trade was let\n'
         "#   through although the limit was reached, and today's P&L came from the paper book. Now such a reading says nothing at all:\n"
         '#     - _limits() -> (None, None), _strategy_mode() -> "" and today_realised_pnl() -> None. A new trade is not opened\n'
         '#       (REASON_UNREAD), and the square-off of risk_mtm_guard sells nothing by it.\n'
         '#     - limits, mode and P&L of one check come from ONE reading (cfg). A caller that has read the settings hands them over.\n'
         '#     - what is said about it: unread_settings.left_out(), not at every check.\n'
         '#\n'),
        ('    is_alert_active,\n'
         ')\n'
         '\n'
         '\n',
         '    is_alert_active,\n'
         ')\n'
         'from app.risk.unread_settings import settings_now, settings_to_trade      # ── SETTINGS_KEPT_20270102 ──\n'
         '\n'
         '\n'),
        ('REASON_ERROR      = "RISK_CHECK_ERROR"\n'
         '\n',
         'REASON_ERROR      = "RISK_CHECK_ERROR"\n'
         'REASON_UNREAD     = "SETTINGS_UNREADABLE"   # ── SETTINGS_KEPT_20270102 ── no limit was reached: the settings cannot be read at this moment\n'
         '\n'),
        ('    "PAPER" (and, for HA elsewhere, "OFF"). On a config-read error this now\n'
         '    returns "PAPER" — NEVER "LIVE". Reading the wrong P&L book in paper is\n'
         '    harmless; defaulting to LIVE on uncertainty was the original sin.\n',
         '    "PAPER" (and, for HA elsewhere, "OFF").\n'
         '\n'
         '    ── SETTINGS_KEPT_20270102 ── (DEF-470) "" = the settings cannot be read: neither PAPER nor LIVE. WAS: "PAPER", and the paper book\n'
         '    was taken for the real one.\n'),
        ('    try:\n'
         '        return load_strategy_config(strategy_id).get("trade_execution_mode", "PAPER")\n'
         '    except Exception as e:\n'
         '        write_audit_log(\n'
         '            f"[RISK][MODE_READ_DEGRADED] {strategy_id}: could not read execution "\n'
         '            f"mode ({e!r}) — treating as PAPER"\n'
         '        )\n'
         '        return "PAPER"\n',
         '    cfg = settings_now(strategy_id)\n'
         '    return "" if cfg is None else cfg.get("trade_execution_mode", "PAPER")\n'),
        ('def today_realised_pnl(strategy_id: str) -> Optional[float]:\n'
         '    """Mode-aware today\'s realised P&L. None on error (caller fails closed).\n',
         'def today_realised_pnl(strategy_id: str, cfg: Optional[dict] = None) -> Optional[float]:\n'
         '    """Mode-aware today\'s realised P&L. None on error (caller fails closed), also when the settings cannot be read: nobody knows then\n'
         "    which book it is. cfg = the caller's one reading.\n"),
        ('    Uses the raw _strategy_mode: OFF and PAPER both mean "no live money", so\n',
         '    Uses the raw mode: OFF and PAPER both mean "no live money", so\n'),
        ('    mode = str(_strategy_mode(strategy_id) or "").strip().upper()\n',
         '    cfg = settings_now(strategy_id) if cfg is None else cfg      # ── SETTINGS_KEPT_20270102 ──\n'
         '    if cfg is None:\n'
         '        return None\n'
         '    mode = str(cfg.get("trade_execution_mode", "PAPER") or "").strip().upper()\n'),
        ('def _limits(strategy_id: str):\n'
         '    """Returns (max_loss, max_profit) as positive rupee magnitudes; 0 = disabled."""\n',
         'def _limits(strategy_id: str, cfg: Optional[dict] = None) -> Tuple[Optional[float], Optional[float]]:\n'
         '    """Returns (max_loss, max_profit) as positive rupee magnitudes; 0 = disabled; (None, None) = nobody knows: the settings cannot be\n'
         '    read, or there is no number in them. cfg = the caller\'s one reading."""\n'),
        ('        cfg = load_strategy_config(strategy_id)\n'
         '        ml = float(cfg.get("max_loss", 0) or 0)\n',
         '        cfg = settings_now(strategy_id) if cfg is None else cfg      # ── SETTINGS_KEPT_20270102 ──\n'
         '        if cfg is None:\n'
         '            return None, None\n'
         '        ml = float(cfg.get("max_loss", 0) or 0)\n'),
        ('def _mtm_day_blocked(strategy_id: str) -> bool:\n',
         'def _mtm_day_blocked(strategy_id: str, cfg: Optional[dict] = None) -> bool:\n'),
        ('        return is_day_blocked(strategy_id)\n',
         '        return is_day_blocked(strategy_id, cfg)\n'),
        ('def evaluate_strategy_risk(strategy_id: str) -> str:\n',
         'def evaluate_strategy_risk(strategy_id: str, cfg: Optional[dict] = None) -> str:\n'),
        ('      None (REASON_OK)                                    -> allowed\n'
         '    Fail-safe: on any inability to determine P&L or limits, blocks (fail closed).\n'
         '\n',
         '      REASON_UNREAD                                       -> block: the settings cannot be read, so nobody knows the limit\n'
         '      None (REASON_OK)                                    -> allowed\n'
         '    Fail-safe: on any inability to determine P&L or limits, blocks (fail closed).\n'
         '    cfg = the settings the caller has read for this trade; without them they are read here, with three tries in 0.6 seconds.\n'
         '\n'),
        ('    max_loss, max_profit = _limits(strategy_id)\n',
         "    # ── SETTINGS_KEPT_20270102 ── (DEF-470) one reading for the limits, the day block and the book of today's P&L\n"
         '    cfg = settings_to_trade(strategy_id, "") if cfg is None else cfg\n'
         '    if cfg is None:\n'
         '        return REASON_UNREAD\n'
         '\n'
         '    max_loss, max_profit = _limits(strategy_id, cfg)\n'),
        ('    if _mtm_day_blocked(strategy_id):\n',
         '    if _mtm_day_blocked(strategy_id, cfg):\n'),
        ('    pnl = today_realised_pnl(strategy_id)\n',
         '    pnl = today_realised_pnl(strategy_id, cfg)\n'),
        ('def check_strategy_max_loss(strategy_id: str) -> bool:\n',
         'def check_strategy_max_loss(strategy_id: str, cfg: Optional[dict] = None):\n'),
        ('    Backward-compatible boolean: True = block (limit hit or error).\n',
         '    False = go on, anything else = block (limit hit or error).\n'),
        ('    re-entry day-block. Existing callers (SCALP_V1 on_buy_signal/on_sell_signal)\n'
         '    keep working.\n',
         '    re-entry day-block.\n'
         '    ── SETTINGS_KEPT_20270102 ── WAS: True for every block. Now the word why (true in an `if`, as before): with "SETTINGS_UNREADABLE"\n'
         '    no limit was reached, and a strategy with one entry a day asks again instead of giving the day up.\n'),
        ('    return evaluate_strategy_risk(strategy_id) is not REASON_OK',
         '    return evaluate_strategy_risk(strategy_id, cfg) or False\n'),
    ],
    'backend/app/risk/test_unread_settings.py': [
        ('TSM.check_strategy_max_loss = R.check_strategy_max_loss = lambda sid: False      # (its own reading of the file is DEF-470)\n',
         'TSM.check_strategy_max_loss = R.check_strategy_max_loss = lambda sid, cfg=None: False      # ── SETTINGS_KEPT_20270102 ── (the limits with a file that cannot be read: test_limits_unread.py)\n'),
    ],
    'backend/app/risk/unread_settings.py': [
        ('        return None\n'
         '\n',
         '        return None\n'
         '\n'
         '\n'
         'def settings_now(strategy_id: str) -> Optional[dict]:\n'
         '    """── SETTINGS_KEPT_20270102 ── (DEF-470) One reading, no waiting, nothing said: for whoever asks again by itself, or must not wait (the\n'
         '    thread that brings the prices). None = they cannot be read."""\n'
         '    return _read(strategy_id)\n'
         '\n'),
    ],
    'backend/app/trading/trade_state_manager.py': [
        ('        tp_price: float,\n'
         '    ):\n'
         '        cfg = settings_to_trade(self.strategy_id, symbol)      # ── ONE_READ_20270101 ── (DEF-464) the size of a real order, and is it still to be one: from one reading that came through\n'
         '        if cfg is None or mode_to_trade(cfg) != "LIVE":\n'
         '            return self._skip("SETTINGS_UNREADABLE" if cfg is None else "NOT_LIVE_NOW", symbol, entry_price)\n'
         '\n'
         '        if not load_global_config().get("trade_on", False):\n'
         '            return self._skip("GLOBAL_TRADE_OFF", symbol, entry_price)\n'
         '        if _AG.refuse(self.strategy_id, "this trade"):    # ── ACCOUNT_GUARD_20261224 ── (TD-338)\n'
         '            return self._skip("NO_NEW_TRADES_TODAY", symbol, entry_price)\n'
         '\n'
         '        if check_strategy_max_loss(self.strategy_id):\n'
         '            return self._skip("MAX_LOSS_HIT", symbol, entry_price)\n'
         '\n'
         '        if self.in_trade or self.selection_locked:\n'
         '            return self._skip("SLOT_LOCKED", symbol, entry_price)\n'
         '\n'
         '        session_cfg = cfg.get("session", {}).get("primary", {})\n'
         '\n'
         '        if not is_within_session(\n'
         '            datetime.now(),\n'
         '            session_cfg.get("start"),\n'
         '            session_cfg.get("end"),\n',
         '        tp_price: float,\n'
         '    ):\n'
         '        cfg = settings_to_trade(self.strategy_id, symbol)      # ── ONE_READ_20270101 ── (DEF-464) the size of a real order, and is it still to be one: from one reading that came through\n'
         '        if cfg is None or mode_to_trade(cfg) != "LIVE":\n'
         '            return self._skip("SETTINGS_UNREADABLE" if cfg is None else "NOT_LIVE_NOW", symbol, entry_price)\n'
         '\n'
         '        if not load_global_config().get("trade_on", False):\n'
         '            return self._skip("GLOBAL_TRADE_OFF", symbol, entry_price)\n'
         '        if _AG.refuse(self.strategy_id, "this trade"):    # ── ACCOUNT_GUARD_20261224 ── (TD-338)\n'
         '            return self._skip("NO_NEW_TRADES_TODAY", symbol, entry_price)\n'
         '\n'
         '        if check_strategy_max_loss(self.strategy_id, cfg):      # ── SETTINGS_KEPT_20270102 ── the same reading\n'
         '            return self._skip("MAX_LOSS_HIT", symbol, entry_price)\n'
         '\n'
         '        if self.in_trade or self.selection_locked:\n'
         '            return self._skip("SLOT_LOCKED", symbol, entry_price)\n'
         '\n'
         '        session_cfg = cfg.get("session", {}).get("primary", {})\n'
         '\n'
         '        if not is_within_session(\n'
         '            datetime.now(),\n'
         '            session_cfg.get("start"),\n'
         '            session_cfg.get("end"),\n'),
        ('        tp_price: float,   # BELOW entry — prev red low\n'
         '    ):\n'
         '        cfg = settings_to_trade(self.strategy_id, symbol)      # ── ONE_READ_20270101 ── (DEF-464) the size of a real order, and is it still to be one: from one reading that came through\n'
         '        if cfg is None or mode_to_trade(cfg) != "LIVE":\n'
         '            return self._skip("SETTINGS_UNREADABLE" if cfg is None else "NOT_LIVE_NOW", symbol, entry_price)\n'
         '\n'
         '        if not load_global_config().get("trade_on", False):\n'
         '            return self._skip("GLOBAL_TRADE_OFF", symbol, entry_price)\n'
         '        if _AG.refuse(self.strategy_id, "this trade"):    # ── ACCOUNT_GUARD_20261224 ── (TD-338)\n'
         '            return self._skip("NO_NEW_TRADES_TODAY", symbol, entry_price)\n'
         '\n'
         '        if check_strategy_max_loss(self.strategy_id):\n'
         '            return self._skip("MAX_LOSS_HIT", symbol, entry_price)\n'
         '\n'
         '        if self.in_trade or self.selection_locked:\n'
         '            return self._skip("SLOT_LOCKED", symbol, entry_price)\n'
         '\n'
         '        session_cfg = cfg.get("session", {}).get("primary", {})\n'
         '\n'
         '        if not is_within_session(\n'
         '            datetime.now(),\n'
         '            session_cfg.get("start"),\n'
         '            session_cfg.get("end"),\n',
         '        tp_price: float,   # BELOW entry — prev red low\n'
         '    ):\n'
         '        cfg = settings_to_trade(self.strategy_id, symbol)      # ── ONE_READ_20270101 ── (DEF-464) the size of a real order, and is it still to be one: from one reading that came through\n'
         '        if cfg is None or mode_to_trade(cfg) != "LIVE":\n'
         '            return self._skip("SETTINGS_UNREADABLE" if cfg is None else "NOT_LIVE_NOW", symbol, entry_price)\n'
         '\n'
         '        if not load_global_config().get("trade_on", False):\n'
         '            return self._skip("GLOBAL_TRADE_OFF", symbol, entry_price)\n'
         '        if _AG.refuse(self.strategy_id, "this trade"):    # ── ACCOUNT_GUARD_20261224 ── (TD-338)\n'
         '            return self._skip("NO_NEW_TRADES_TODAY", symbol, entry_price)\n'
         '\n'
         '        if check_strategy_max_loss(self.strategy_id, cfg):      # ── SETTINGS_KEPT_20270102 ── the same reading\n'
         '            return self._skip("MAX_LOSS_HIT", symbol, entry_price)\n'
         '\n'
         '        if self.in_trade or self.selection_locked:\n'
         '            return self._skip("SLOT_LOCKED", symbol, entry_price)\n'
         '\n'
         '        session_cfg = cfg.get("session", {}).get("primary", {})\n'
         '\n'
         '        if not is_within_session(\n'
         '            datetime.now(),\n'
         '            session_cfg.get("start"),\n'
         '            session_cfg.get("end"),\n'),
    ],
    'frontend/scripts/test_panel_close.mjs': [
        ('const K = (o) => ({ ok: true, strategy_id: "VET_V1", closed: 1, held: 2, remaining: 0, mode_flipped: true, detail: [], left: [], checked: true, ...o });\n',
         'const PAPER_LATER = "Its settings cannot be read now, so nothing was changed in them. It opens no new LIVE trade, and the app sets it to PAPER as soon as they can be read.";   // ── SETTINGS_KEPT_20270102 ── kill_switch.PAPER_LATER, word for word\n'
         'const K = (o) => ({ ok: true, strategy_id: "VET_V1", closed: 1, held: 2, remaining: 0, mode_flipped: true, detail: [], left: [], checked: true, ...o });\n'),
        ('  ["still open", STUCK({}), "bad", "Not everything is closed, and Velvet is still LIVE.", ["2 positions are still open. Look in Kite (or Angel One), then try again.", "goes to paper by itself"]],\n',
         '  // ── SETTINGS_KEPT_20270102 ── (DEF-466) closed, and its settings cannot be read: the app sets it to PAPER later\n'
         '  ["paper later", K({ mode_flipped: false, mode_waits: true, detail: [PAPER_LATER] }), "warn", "Closed. Velvet goes to PAPER a little later.", ["Its settings cannot be read at the moment, so nothing was changed in them.", "It opens no new LIVE trade.", "the app sets it to PAPER by itself and tells you"]],\n'
         '  ["paper later, nothing was open", K({ closed: 0, held: 0, mode_flipped: false, mode_waits: true, detail: [PAPER_LATER] }), "warn", "Velvet goes to PAPER a little later.", ["Nothing was open. Its settings cannot be read at the moment"]],\n'
         '  ["paper later, and a restart would forget it", K({ mode_flipped: false, mode_waits: true, checked: false, detail: [`${PAPER_LATER} If the app is restarted before that, set it to PAPER in Settings.`] }), "warn", "Closed. Velvet goes to PAPER a little later.", ["If the app is restarted before that, set it to PAPER in Settings.", "could not check at the broker whether anything is left"]],\n'
         '  ["paper later, left at the broker", K({ ok: false, mode_flipped: false, mode_waits: true, detail: [PAPER_LATER], left: ["Still open at the broker: SELL 195 NIFTY26N2424700PE. Close it in Kite, unless these are your own lots."] }), "bad", "The trades of Velvet are closed, but look in Kite now.", ["Still open at the broker: SELL 195 NIFTY26N2424700PE.", "goes to PAPER as soon as they can be read"]],\n'
         '  ["not live, nobody can read its settings", { ok: false, error: "NOT_LIVE", mode: "UNKNOWN" }, "warn", "Nothing was sent: the settings of Velvet cannot be read right now.", ["The app has no open LIVE trade of it. If you see one in Kite (or Angel One), close it there."]],\n'
         '  ["still open", STUCK({}), "bad", "Not everything is closed, and Velvet is still LIVE.", ["2 positions are still open. Look in Kite (or Angel One), then try again.", "goes to paper by itself"]],\n'),
        ('done();\n',
         '// ── SETTINGS_KEPT_20270102 BEGIN ── (DEF-466)\n'
         'await tc("TC-KEPT-0090", "closed, and the settings of the strategy cannot be read: the panel and the old KILL bar say that PAPER follows by itself, not that the switch failed; the words go when the app says PAPER", async () => {\n'
         '  const rep = K({ mode_flipped: false, mode_waits: true, detail: [PAPER_LATER] }), eli = { mode: "LIVE", eligible: true, reason: "LIVE mode", in_flight: false }, r = { "GET /api/kill/eligibility": () => answer({ VET_V1: { ...eli } }), "POST /api/kill/VET_V1": () => answer(rep) };\n'
         '  await page("panel", props("VET_V1"), r, async (h) => {\n'
         '    await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question"); inDialog("Close it and go to paper").click();\n'
         '    await until(() => result()?.textContent.includes("Closed. Velvet goes to PAPER a little later."), "the words"); ok(result().dataset.tone === "warn" && !/did not work|trades again|still LIVE/.test(text()), text());\n'
         '    await sleep(40); ok(result(), "it stays while the app still says LIVE");\n'
         '    Object.assign(eli, { mode: "PAPER", eligible: false, reason: "" }); await until(() => !result(), "it goes when the app says PAPER"); same(posts(), ["POST /api/kill/VET_V1"]);\n'
         '  }, true);\n'
         '  const tap = (t) => [...document.querySelectorAll("#it button")].find((b) => b.textContent.startsWith(t)), box = () => document.querySelector("[data-testid=kill-later]"), press = async () => { await until(() => tap("KILL"), "the bar"); tap("KILL").click(); await until(() => tap("CONFIRM KILL"), "armed"); tap("CONFIRM KILL").click(); };\n'
         '  Object.assign(eli, { mode: "LIVE", eligible: true, reason: "LIVE mode" });\n'
         '  await page("bar", { id: "VET_V1" }, r, async () => {\n'
         '    await press(); await until(box, "the bar\'s words");\n'
         '    ok(box().textContent.includes(PAPER_LATER) && tap("KILL") && !/flip failed|still in LIVE|INCOMPLETE/.test(text()), text());\n'
         '    Object.assign(eli, { mode: "PAPER", eligible: false, reason: "" }); await until(() => !box() && /on PAPER now|mode → PAPER/.test(text()), "then it is on PAPER"); same(posts(), ["POST /api/kill/VET_V1"]);\n'
         '    Object.assign(eli, { mode: "LIVE", eligible: true, reason: "LIVE mode" }); await until(() => tap("KILL"), "the user sets it to LIVE again"); await sleep(60); ok(!box() && !text().includes("opens no new LIVE trade"), text());\n'
         '  }, true);\n'
         '  for (const what of ["bar", "panel"]) {\n'
         '    Object.assign(eli, { mode: "LIVE", eligible: true, reason: "LIVE mode" });\n'
         '    await page(what, what === "bar" ? { id: "VET_V1" } : props("VET_V1"), r, async () => {\n'
         '      if (what === "bar") { await press(); await until(box, "the bar\'s words"); }\n'
         '      else { await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question"); inDialog("Close it and go to paper").click(); await until(result, "the words"); }\n'
         '      Object.assign(eli, { mode: "OFF", eligible: false, reason: "" }); await until(() => !box() && !result(), `${what}: the user switches it off, the words go`);\n'
         '    }, true);\n'
         '  }\n'
         '  Object.assign(eli, { mode: "LIVE", eligible: true, reason: "LIVE mode" });\n'
         '  await page("bar", { id: "VET_V1" }, { ...r, "POST /api/kill/VET_V1": () => answer({ ...rep, ok: false, left: ["Still open at the broker: SELL 195 NIFTY26N2424700PE."] }) }, async () => {\n'
         '    await press(); await until(() => document.querySelector("[data-testid=kill-left]"), "what is left"); const t = document.querySelector("[data-testid=kill-left]").textContent;\n'
         '    ok(t.includes("its trades are closed, but look in Kite now") && !t.includes("and it is on PAPER") && t.includes("SELL 195") && t.includes(PAPER_LATER), t);\n'
         '  });\n'
         '  Object.assign(eli, { mode: "UNKNOWN", eligible: true, reason: "x" });\n'
         '  await page("bar", { id: "VET_V1" }, { ...r, "POST /api/kill/VET_V1": () => answer({ ok: false, error: "NOT_LIVE", mode: "UNKNOWN" }) }, async () => {\n'
         '    await press(); await until(() => text().includes("its settings cannot be read now, and the app has no open LIVE trade of it"), "the refusal"); ok(!text().includes("mode is UNKNOWN"), text());\n'
         '  });\n'
         '});\n'
         '// ── SETTINGS_KEPT_20270102 END ──\n'
         '\n'
         'done();\n'),
    ],
    'frontend/src/components/KillSwitch.jsx': [
        (' *     the last KILL said, with a number) also brings the result of a KILL whose connection broke off.\n'
         ' */\n',
         ' *     the last KILL said, with a number) also brings the result of a KILL whose connection broke off.\n'
         " *   - ── SETTINGS_KEPT_20270102 ── (DEF-466) `mode_waits`: everything is closed, but the strategy's settings could\n"
         ' *     not be read, so the switch to PAPER waits. The app does it by itself and opens no new LIVE trade before it.\n'
         ' */\n'),
        ('    if (d.startsWith("The strategy is not running")) return d;\n',
         '    if (d.startsWith("The strategy is not running") || LATER.test(d)) return d;   // ── SETTINGS_KEPT_20270102 ──\n'),
        ('  const onTap = async () => {\n',
         '  const since = elig?.mode;      // ── SETTINGS_KEPT_20270102 ── the switch has been made since: said once, also when it is LIVE again later\n'
         '  useEffect(() => {\n'
         '    if (!report?.mode_waits) return;\n'
         '    if (since === "PAPER") setReport({ ...report, mode_waits: false, mode_flipped: true });\n'
         '    else if (since === "OFF" && !report.left?.length) setReport(null);\n'
         '  }, [since, report, setReport]);\n'
         '\n'
         '  const onTap = async () => {\n'),
        ('  const left = report?.mode_flipped && report.left?.length ? report.left : null;\n',
         '  // ── SETTINGS_KEPT_20270102 ── later: … and it goes to PAPER as soon as its settings can be read. Once the poll says PAPER, it is there\n'
         '  const paper = report?.mode_flipped;\n'
         '  const later = report?.mode_waits && !paper ? (report.detail || []).map(String).find((d) => LATER.test(d)) || "It goes to PAPER as soon as its settings can be read." : null;\n'
         '  const left = (paper || later) && report.left?.length ? report.left : null;\n'),
        ('        <strong>{name}: its trades are closed and it is on PAPER, but look in Kite now.</strong>\n'
         '        {left.map((d, i) => <div key={i} style={{ color: C.amber }}>• {d}</div>)}\n',
         '        <strong>{name}: its trades are closed{later ? "" : " and it is on PAPER"}, but look in Kite now.</strong>\n'
         '        {[...left, ...(later ? [later] : [])].map((d, i) => <div key={i} style={{ color: C.amber }}>• {d}</div>)}\n'
         '      </div>\n'
         '      {dismiss}\n'
         '    </div>\n'
         '  );\n'
         '  const laterBox = later && !left && (   /* ── SETTINGS_KEPT_20270102 ── */\n'
         '    <div data-testid="kill-later" role="status" style={{\n'
         '      marginBottom: 8, fontSize: 11, padding: "8px 10px", borderRadius: 6, lineHeight: 1.6,\n'
         '      color: C.amber, background: alpha(C.amber, 8), border: `1px solid ${alpha(C.amber, 33)}`,\n'
         '      display: "flex", alignItems: "flex-start", gap: 8,\n'
         '    }}>\n'
         '      <div>\n'
         '        <strong>{name}: everything is closed.</strong> {later}\n'
         '        {report.checked === false && " The app could not check at the broker whether anything is left. Look there yourself."}\n'),
        ('    if (report?.ok) {\n',
         '    if (laterBox) return laterBox;\n'
         '    if (report?.ok) {\n'),
        ('            mode → {report.mode_flipped ? "PAPER" : "UNCHANGED (flip failed — set PAPER in Settings)"}</>\n'
         '              : report.mode_flipped ? "Everything is closed, and it is on PAPER now." : "Everything is closed, but it is still in LIVE mode. Switch it to PAPER in Settings."}\n',
         '            mode → {paper ? "PAPER" : "UNCHANGED (flip failed — set PAPER in Settings)"}</>\n'
         '              : paper ? "Everything is closed, and it is on PAPER now." : "Everything is closed, but it is still in LIVE mode. Switch it to PAPER in Settings."}\n'),
        ('      {report && !report.ok && !left && (\n',
         '      {laterBox}\n'
         '      {report && !report.ok && !left && (\n'),
        ('              : report.error === "NOT_LIVE" ? `Not killable — mode is ${report.mode}.`\n',
         '              : report.error === "NOT_LIVE" && report.mode === "UNKNOWN" ? "Nothing was sent — its settings cannot be read now, and the app has no open LIVE trade of it."   /* ── SETTINGS_KEPT_20270102 ── */\n'
         '              : report.error === "NOT_LIVE" ? `Not killable — mode is ${report.mode}.`\n'),
        ('/* what a line of "detail" means; "" = nothing worth saying (it went well, or the title says it); null = not known here */\n',
         'const LATER = /^Its settings cannot be read now/;   // ── SETTINGS_KEPT_20270102 ── kill_switch.PAPER_LATER\n'
         '/* what a line of "detail" means; "" = nothing worth saying (it went well, or the title says it); null = not known here */\n'),
        ('  [/^The entry order /, (m) => plain(m.input)],\n',
         '  [LATER, (m) => (/ If the app is restarted .*$/.exec(m.input)?.[0] || "").trim()],   // ── SETTINGS_KEPT_20270102 ── (the rest of it says the title)\n'
         '  [/^The entry order /, (m) => plain(m.input)],\n'),
        ('  if (rep.error === "NOT_LIVE") return say("warn", `Nothing was sent: ${name} is ${rep.mode === "OFF" ? "off" : "on PAPER"} already.`);\n',
         '  if (rep.error === "NOT_LIVE" && rep.mode === "UNKNOWN") return say("warn", `Nothing was sent: the settings of ${name} cannot be read right now.`, `The app has no open LIVE trade of it. If you see one in ${KITE}, close it there.`);   // ── SETTINGS_KEPT_20270102 ──\n'
         '  if (rep.error === "NOT_LIVE") return say("warn", `Nothing was sent: ${name} is ${rep.mode === "OFF" ? "off" : "on PAPER"} already.`);\n'),
        ('    if (!rep.mode_flipped) return say("bad", `Closed, but ${name} is still LIVE.`, ["Switching it to paper did not work: set it to PAPER in Settings, or it trades again.", unsure].filter(Boolean).join(" "));\n',
         '    if (rep.mode_waits) {   // ── SETTINGS_KEPT_20270102 ── (DEF-466) the app does it by itself, and trades nothing LIVE before it\n'
         '      const none = !rep.closed && !rep.held ? "Nothing was open. " : "", why = `${none}Its settings cannot be read at the moment, so nothing was changed in them. It opens no new LIVE trade`;\n'
         '      if (rep.left?.length) return say("bad", `The trades of ${name} are closed, but look in Kite now.`, `${why}, and goes to PAPER as soon as they can be read.`);\n'
         '      return say("warn", `${none ? "" : "Closed. "}${name} goes to PAPER a little later.`, [`${why}. As soon as they can be read, the app sets it to PAPER by itself and tells you.`, unsure].filter(Boolean).join(" "));\n'
         '    }\n'
         '    if (!rep.mode_flipped) return say("bad", `Closed, but ${name} is still LIVE.`, ["Switching it to paper did not work: set it to PAPER in Settings, or it trades again.", unsure].filter(Boolean).join(" "));\n'),
    ],
    'frontend/src/components/panel/CloseTrade.jsx': [
        ('    if (!p?.mode_flipped || p.left?.length || !elig || !(elig.asked > result.at)) return;\n',
         '    if (p?.mode_waits && !p.left?.length && elig?.asked > result.at && ["PAPER", "OFF"].includes(elig.mode)) { dismiss(id); return; }   // ── SETTINGS_KEPT_20270102 ── it is there now\n'
         '    if (!p?.mode_flipped || p.left?.length || !elig || !(elig.asked > result.at)) return;\n'),
        ('    if (!whats.length) { ask(cannot(name, !!e && !e.eligible, e?.mode || md)); return; }\n',
         '    if (!whats.length) { ask(cannot(name, !!e && !e.eligible && e.mode !== "UNKNOWN", e?.mode || md)); return; }   // ── SETTINGS_KEPT_20270102 ── UNKNOWN: its settings cannot be read\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/execution/test_kill_unread.py': ('24c4674c3937b158', False,
    ('c-qxn>vG#hmj2JD=s|uM$UrbjUy{(_Oer>PYb{GEiE%ciQDHz5lrRDT1^_LqRI19aeSocbhIz0&$(~Dhqj94s&(>CLY9;}3>C5SJ`OfKcTHpNX=_b#f&Z6XLn0yxN+u|xsp7p*FvtWK5CX1)Rdi^x~63#b8lqOG$FfaV;D31M2l7+#-Ti=R5e*dTV<Db97'
     '|HRp3Iz2dgcjkYXoJ{>;fB0R0&>yO&_Vmr(^A|5(i8qtCd(U6Kbot`D7mk>|-osD!`u+akkKg~*?+<@)MZf<HMgn8`aBz4iZmyy@6vb62@~|kP<T4jaypt|PAo3y$itzGQL^-~ag(656Vjd((T8LRFaI7N%Kd#_Id?^n;hYOK@4l`<UlZV-pT%<RNZrv3j'
     'JiXOl%;PkNPl7n+K?JMNg%(8;-eB`Fj1va22%)>nD9PbJ%QTY%Hb$2w;$;71a_Z6u@hMPPEYc7M9uy+KiHiA^n8C|M9>y>^7;Fk(1vE3BGfYg)3fhVDR0PWcrV_xdya=+w6H{(kPAX1eWSM}ruV9=wTxuvs>H%S)!}%3VFQF!xwm}rT)FZu(OW@*=_~%Uk'
     'gT(0rL(oLh4BNkiX}UBDct=trO|Lz1oXkV&y=-wAY~ljfgr}6pDKs93%ff>ZPOq}`W-qu2ZpHiKj}uAg;wH_m>3Wu>*I@>ixJIf&8iPk1BNQj^&d0rIwNA4_gjtrP>c>CwG*Q=SuCDScXeHLaHnVk>&cnQXeycBwaJ9zy>EF?+yuMwBd2gAeE3poWt2mko'
     '`Q!wC_ImFprxP)zAGYsfE57e|u)=BlIkcVL>-PtTZ{P*!&I_{3&*y^+5iNm+iLGuq;xA%A3uL_H5sM(BUD?(g#A>l;IU<bnP*_%P`td|{n&uuTg(yptbBiPz*TTARuov!}KB9NkM7`DZ0<Z0L7A~VNW6PkjZ#hoSY?RxB?#!D%pG{6rPLJOn9P%@e9vcSb'
     '^gy13|5-$du&uM#`-dm~{>cfC$raX{pZt^k>3h87hi~?$`~I7QQ_C6kfFX=Nymh*^{m-sAN|Vs(A!%>{JP_M3E9|~YeIohceikN0em=Z_p{s=hUh?K?vWzZ0CEC7}Fp$!-L$UKe-vBfJ7L3H?d4I^9fNf_{el0Wu0jCD@dAdmo|8f&#3+!Y1=+=d>QF=?E'
     'M8yHKW$_K9M6nJEF0&BiTFWcG?v%sRVx-2%-}*(ife&DGKTTah%Ravf=ht}W!)tj*syDoK=CZ{4Qj6r`_{i0|(&t`MCh4S$R49nR*z2{AE10VholW<r6I}eST8LhdBO?$OoE>^+(^F{e-LKf5V+xPrOot^5-&Xy$zvqftbE<Qj6`59!$_S0fL=FbeoL=oq'
     'l(Q(aC4Y{m*#<Ok_$2~vNw4WAe4<9P%gb-~4-R2Tewv`7KY4$A1X}m-_?;`J?@uTDZ_Ypx&oA8C|9fYX*Z83C^)JN#%0F!FpOC$sUypz@Z-NNKAh-q|0nLvJRG@|Lo&EX|y0(rE-cElVemCg97(NI1@OonPdc8%s6vTXXF$XI_wmQ9LgEh94Mp$Q2QrJsN'
     'h`T50wGdBGvB3ptwI@iBC->s6n8UxYiF-@@S<veUdG2sku|4N}G#K{#7w{N9$2-Ihh&)tV(4#As@g~2L#KzwFWq5}Nga6PPAUA`>f{}y9=^^c5nq(`yGhpvHJc6<0>tG(*$ryCiELe==U^QC=A{mLd00%<+a2^8}i?^VXZT#3KE$ujR>PVn;jg|s1hAX}e'
     ';Q!xVJLOQYUoR1V9*cp#2P3B2(4)=IjSujjEQnyX$7ho)OEY`;9CYzCO~oomZmBm09Tw|X?AdYj_gPqMGJs#3b(q<XM}t$tk}J9n0H@ix>=an<9Jmffn8R}r5C1YOe62rF9{}MbW%3B{9}%N2fltNKx`W5}9vXX#1nnk^iqH=>i>Ls_ehJNdIBU5H;vp9c'
     '<iPV6vudX!G4)=b>ib}^p_MG0gVys&_m;z(rwiavSk^qago_-tK~&t1t(zcAKoMAmVvH8R!SMTbHA`c<T*234D~>*g)`$dHv5>7A(rp95r{46P2b>ozZ~ZwujOL(l^hkhAB>cLGg$HD{E!7fo^5Wc*%~@y`B_k6e;H80i`Xs;5?(tE1{o!?at!Tu{s6Wf&'
     'FkH)5)iteq`Nlc`L_1b`Nv**CoBfmN<P=ocr^)HT+XK2hI-Y_WJKO(+Kxz@q3maQdui{kHJ^c~f#NStGydcX&Ivd@ElC{|O_x8anfq8%y#THO)`I55^CTEIg0e#!RU22gI4?azl`mro)+U|Rdz)c7Nv=;!*L+M1!Hc?#c0r-JO=)c@Ti&-eW6y-MHizzxl'
     '0-<vTpkd)k0}t4F!R9?p;#*Lm<V9S;!~}A75hflCh?N6O3x&Z$P?Otqx!A1MISLOLr2U@{r@j`V*T+Y158j=f!z?ePJR?#AZA(~f;ept!a@$Z9z%Wq`V5<ngEwBNH0l<iBs$_9~jo=R%>vOO9k>twXHbGJ-u7ssD8UZHNPcP0bbT0@_4peJ=i-uVFs`jST'
     'OLyOX3#7CNKlvH~`M9bebSsiyYjsO312?Qyl!VqjFadctRXy~83fdK_eD`e7TOd@dwr;E(_Kn<!UIW1IBK%T-3D~`LX5l5c99P)PSR(6B1FOQ%fb9}sUx_QoQO?JMlFRqWNtR9$!^(heErQ!U1edQWZgNc+&}GJHy5yX~uX(7PYn%FYUXf#p{i3f9q5+*C'
     'qXTZZ3Y6#W(P;MmQVk(UuNr-DY@L3s5Gspcu~5zAVio1oHZY5F!W|_oQ;!McXbq+Gi#LzM0F0Siy}Ma2V4k+tLi#(cgQ_2vx8;|muF}%>h1{Y}@Mg%x7uC4#_WkkUn`)1zlau4qsWA++u7~?)Q~%@fn@OVqLs!DjHeKl|YdtnpvMUAv*u1`;#2P12g4WA8'
     'o!RU^A_n}{GG@UpxR<R8a8>MellG*J3^Q|QF&ltvGJ}G+X5lJ`$h?k3|6WQv%8jI}mL4|!BtC{Rtf+QJs=oOWkpa*PC9qBgYRv?H#J}aNy2&iH5VS6Zk_Xy`{kS>CXRZcpFet`~@cq#QIH=Sb@Fhy_zXjSGN(0>0D7KYCmcuVQl<e@MDCGMXr@179WmnB('
     'am9j3K|mB|a;(CI$TkUdd*hO=<oK61f7+CB)KE%6Noa)~Fc8ppY)2Dy3D$T~({<%|en~em*wTc+Eb0Red!<WMH8WHzN%2<-y_NAWWuR3I@RCD)FxAT|5A~5{!P_v<TjU5e?w_XK;pEM`$!UcPitN^4mWfC40H1L@GNQGP!7cD-n_JMyHaJKw$nKr>8<@b6'
     'c=_VKfwpCD;g@;1F0j*MXzP@zfVwdpHSjqg_fUfyKoVpE?VBJ+@9L(c)j=-)4mbYZ9bc{KURJ$E*pwoKF53$gx}9wbdWM~XhZiK5;o`4~XmW_qs~C^bV$-O)Y_>&lSnFPTYd4H2$ohk3a<B;wo!R<f2{&-b?(UtoZ-6$aQPE+xqMUs^8T1vmVPW;I!gx`!'
     '*#@tT1b-VPCNny_i=PlS(I-kag%S&NzqI%S+%U#Vmt;55g39$|6lqu7V-i9IFH;q~Ms*zqa0?oN{$TbPb_7HW3};DRkHFPqj${3Ecds=)%n7Fm@0SdQ_c7|6lPMdx;&}}c!fHY*8jUzr*OT<2QZO#JG^T%##8CVQP!hDw5IlIg=X4O#X7irqg$jiOn_eRj'
     '2nkk41P2iH)VgOM5sg*X*sAxW0kE@kE4>D|iHru<$eaE$j=-l`$h&+GEg+y({04c0gYH%FLy$zBJ30WNVmInHK?D5@8IeDz5?U_VIq4K47g|y~GrC~LZ<Q=ZA`od0DGFnm8$1}IHMcU1JsM&H(65a13zyLzGDf<|DE33#0X&@EjQES-5^T7u=}~G2+_PZ?'
     'p<r8!7P2TNgtH~%_y~3-l4rq9g(Y24gWR**A~cttS%D0&anmLBU*#aTq5w+Z6RgmkXzvE~4-Bc+8=GPkE)ma%M$`ozX_Q=r6MN<Qm-e{yj?mPOyZNry#qk~7UIMTS9D2V)3ScD(+VEp$JwqrQe1Q;*{Cp7>z_j4??G311AS<aYz*Yba=`F2gf$$C9r)VzH'
     'nFOUY1T_7I@aQ{;Y<W#6w2JG2kG5gK^L7!UQA_(&lT9g?N+4nQuG))qX@FI}=@P;r3SopHZuFLTdnTC0p+v_ESK2LbwScvxmS>4A<%+iAs!#~GRsjUPGPf<Eo63e|mzXwWk>$^Dt{T##1jYbsbU#4yoX<#jXSmGh8IjYEc95L@+4<n&!sYM{>npR5n#_DR'
     '?Dyq!4EmXvtRW~dIJ8I`{4W|Tg~ZRll%5(iLZd-8q|to2=vb&{q%Ch!aRnN%x>9)%Nq0D9{Wc5ZSSrHu=K6}5f=4C5on<`w0@eu_5r8!g>MFpU=7c(-7Wk!SeTg8V!qpIrx?P1qLfG0ZI|Lh<NCT+=kL4Q7d(M4<#_&mr18IrT&#e&S#W+zF?qm&7lUw->'
     'tQ+oh;tP!y2dc$~8-iA-tzK2`cVL?H;fQ;&tteTh<&NX00l};h65&P%9wel73A-ZT(!qy0xf7=Og9S@y@BY>l8Mbj8WfFh<*MBo@J<DkfzDf^b>l#5&>~YXcm>2y%LL<o>aP@N7*ZPbY82pH!wkuR&a48igHsi>UBsj%8+l9Ab_6#X5wV2cJ%Nr8cl$z%_'
     'Pa`b^_z_1!Q)46!$`N%N{dc4@I^eT5`%<?Uo#@M$0Zc(EXcZLw8b#Lb2a=DA1Xl|#(FrnZF8(ww8PcMm9v{(uimxpLZ+*MvMg{IlUDUQ!zJK|=-|rys3u!+v^g~g!I3=ho)LtE?fh+>h^J!{;GaM{vkzB6~G}CZ+N{h<#L_(@ZuDs_c>i`Y%_8vxO$aAnQ'
     'Fr{FzmJ0T*qQxS{rG0YO=?ls@Cb@D?aOtdYwJvaYw0CC%Gohux-{%*62aO{J)v;mz{)q{s&E?k7Bx8Bapc4LT3mn`c7wxO_62`Q&OpCn;RskYmn|Csuk&(p2DjQR8<N`){haA*!mWFZ-*=S7Gh(Dt~!Yj7~Fxy^tlyj<0PR&34rA!QCFIA5A>xB+u_kscl'
     '7~(U7-U^ddWBtm_0CfUa3+ul3(1IILMC{CIDmewr4OeOhz4x8+t<cp$Lz7E&cNML0zjY)~_!Lv1h!yDunpu?Q9e0&DLk_(^Yzt+aj5=TftEuR4J&9tt@a2&4c2Y&lHK=UTMj>Wk3Tb6DpSM_;$D%<rpY8I*>J(LB-4k-_<TqCbNR=(Nw7A1keUD2;QJFQ&'
     'iQ;WEOpaI*f&exy<rHX_--MYYp+s+-h!<wB7=hK1Hh!C+UZj3lJVF+6nOrDy5M?tIAX1D#3ZY2Bsi>eh8s!7Jf!svpH4&}ad^-JlTZDrtyo;UPf$tE+aF~FWn%Y)TiZ1S=>4SwGUi5UvM3VZLr^vz9`SKFf=+_3!X<2cHm$qbO;t$1}t^$%aw4w=PYEzNJ'
     'g3R=et?6Imc)@U2y+wIb?3rmC%}fo-dGsb9G3Tx$XQMPXxOG!fKnY&kt`F_s62*G;7+IUc)*k+PX!(0O7^5bu*U=R(A2Ym1nB5)Z`v-}TDmXsTaGw&8-Aekavce$qSrqEXRw3Ogk`J`dH{j-3h_7}DhkOle1;DS7tLFXXh67WQ@q1f2>FD_E<TcFy2ox1&'
     'DzP--MsD~ynujgMxqFSU;|KYtLH|LYT>$)=CP|yR7468s&Gm3t!eZL{V7G0AR#X~M+?_1rh9&^QMjjizwQ!S9ygfWPp}emN2Lfv0tKA(u_MtBrRc%*oI~&f*ZfF)FDAFO3AEa;4y>R6Q2l33Pra4e)$=3cd=H@9`uF7cC2WKR0jk+`$K*yPB^%3?UD`<sU'
     'df`n+TSr!0QxthmlSDDi&@+~%SXBV%{C~NF6%^aTAI-I^y5<%t-(0m%-fOdc-4MqzcDI+NZ8R`WjZ0#;l5wT4mE$OuKrGv*dC{Z*t$Db&d1Id<u~s2#1q*2Wq~M)fnhtO3T25DFV2h-i1ERVM-sZ(HC_|#LFucXx^~F%J%RF7JH-!d6a;&VuaH3H`0Uqi3'
     'R?0yXoGLNbGQtoWppG3ps)nlO33bFHOsq;^%kZbv{c>NMNMCcD_SJnA-VN4k>)+NHlmI(!Abfg8`Lg1vu)H^C{#gNRTy=}Aw?HmRUdt)RSAK?-N$ig46n@0cx*}nuYXsQy!kodfD#Ob*iG7Yq{_OT+@U+bEM^}z(AS5wRg+eD|_&;c%U|npo&`&o7@Ptfo'
     '!l9~5U~zah9t`_D)XTJ}CeN+CyjZ|1SSb*#ZO6;kaa6?MFM(o34NrP-?eX3<=7E+wA@y%rKhj;$80UMSf=3;3<H0jFe@5b!TjIzZ^jKVpB{u^3#1clJMo`K<r)gDLMx+c<R8)$z)GJZ8Ew_xj!v3zQZnXp<qrf|tBszu`HF5xf)-vmlK7*g<7Ar@&fnrs~'
     'ie5maCp9enra@QUr`r_vZr-L~I^P~VPTAsw3@;a2V}{AIIqp?dicLU~gNy|0$OkVToNjM@TZxH;$S1H=V{20^_rC8`X~YA6{QfVsP_&cHDok0CNNVMrk_3#XTwnZ%WAjiTzsM{sb|5|UO#BV-BWR+^OWz2U)+i2+4yLuoPbiVYpQWiRWU(zwhW<>IBfv7C'
     '*q%78z_3g(tED<pPP_FKK;_c}jQi6hg+8C+v&Y+&Ciy6cjB6KumY9KtKwH#WbxQOg9Wui*un(JKno`NuGHu$(Q7l`!q1^yz9rS&7SoGoT%|GJ}P`^}!S;LP8Rsc=9kTqZjr7YusLzQ7=APtvba8&3N5EBf0mQ#hDY;}-YKBhahB$TvJk`kkI%@LZqGJ6DZ'
     '7{SlGd$*eV*L2RCwG1lRjxA|)nZT@k!d$tvwSr-1znJ#W(i^T#!{~?d=MdJ8z@A{XmyCXgMhX;1-~`2*ffP&N9E!17RZL-+MXGLP-Ckt396ca7+KP5%1RR#yoM_X!D<E%Dw&or;^3Q4#MjK`LHi1$k2Fz9(bbX5qSeXS#d+WnSVvL1zP~S9DQy$@Qv}4o9'
     'I;+(I=3$snF;txr3N5P&26e5`at;H+uT^bDBMKVjKGtcW6Rv7qs(p7UFXOrHUxQ<lveory(zY?CZD{R_^>Ch3YaR)pVgSxHUTWb#5^!^F)l_9HEivyrD)>ebayC42Z?H@x%F|WIyH}-JR7x=bNVU_ZjuGPrfpaQ?rcLPfd>g5_h~sdh3$6onj^Q_DAa;h)'
     '@u3X4!&M!XbY`94&LQn&HFHjYTPWuQ`*yd*@0C}%Yo{I7cle!*pXrKz4M3~ud87e3Z_rlDwSuJsqb&E|r4l5kj9n^+ms#RVj-7WG>ciBjI&%qF+Nf0rutu7K+tP6b(!Z!-Q2~$WY=RnIwhZE0H(>~%EDq4&q*DOMBmjF<2ZY<1a*wi^ul8?vYlOvFSK(!8'
     'O$itKIvcHI2$_~`?il=IBiBP%)pS1Vm4P$KzNaK%T%tq{GU6wd`asl`5-9g7bRxIX0CK=I*e<=(nusZrgW=iFN9Y~*YAu!%ZVxa8vKpyd=34f;c6JY>$NujwCyU0olHcA8<#m1CQRr6L0Yz2z^+CjDAdg0j`l3Pb8Rc-b1<gt&^ALTzlnVvtD|~2fj+IA^'
     'C@!Z|mr>~hXi1%;rNE(k@{|&c&|qv{2BQcI%BEdW-I+ys##ec(i_!^r%a1RqXV*wsk(;ulu5|o=h7ig=mytu46D3_v=-^QPOapSc(O84yl|9IE>Mhy1%2Q&sN)Slv3u?fw;%-cv9Rut}F0|l>nJHyJ2R@D9Cb)&M#!+H?gHJ3uCzy@A3vV`W(wF*nEenGH'
     'Ar%tqoC&T8Gdc003L;y6Bf%Tz=o)23gGNP>W2TpZEyw9pE$h_7s$Cu*mTQ3dJwAG8QDv0ZcLgrc)O&q+{Q3iUZ5|~+7r|<cReXEmWxtYf8%sqVCV<m@Ft9{YqcYhX3p{JUugaGOoF0iBxlFm$YBosmY8&lU&=j2W@LZ9n<WF1pU$W`mVrD&%8!fF<7)O`U'
     'EQ+Jz)^=!RdJm@FZ>2>YAlGe(G#4Rlg;A0yFZ3fa#Q9qc@33%SrAK9eDl0lXw|IVWC__^r?<L6q6d8U#(TMg7h%xIqI4#lTEvdtDY+a#`7up9^yCkG}2q!C~b1U-~)!s=Q<i$vqDi=kXaBeXxFgEqF?v83lDn(JPsHRRnt}&JR4MoW~OQAV~mvRQTT;j~<'
     'Ys^A<#1X7liTSGVta>n$s+a-cTBmtLr=C#V%*dP*^wnHLUaL~!@m;%?_Wmaf_5wlLmd`EMX$O)3hd)e_KYssLT0Jlcfi7+=vsP`H#^XjoT4C35AeGA#Y3j8gVT4KoW7D&AaZ9z5z&&}&lt+vovwhfQ&^wnPadaBvI5LA-SjTVQ*5gDSvMtM^xg5Ms3PbFx'
     'BZgk*1`qIVphMmm#_?GEt31Mw@oG!y4nE#N+K1ok%r@)=W-DY$3W~IHv`V>nXvJ`w$H;0xAITZ1FlM>4-lhmVag>U6uvV_Qaqt?Qi1t`T(Zz%0T(VA(hp6#ZZcWfL77;yow{nDBm`L9bAfpC^crb%v9Eu$`c#~iwt86M$L=`?#xJ@qp$XNNZpbpRez(;06'
     'qDo->`RK#Z@h?Z#eS`CNW9m8)H6L%uGbJ)Etvh_}zMW?jy)a_h!UMYyNvAfDEi47Xs1@R8EOiekD<e7G+QEz%qR}Z6b^AcUBHUo(NgH;8Id~U!#kke_G?`WsPt{2a26LM^_eQoomXiN8m4|cq$AGC$58g~Xu;=!jS#EmwP<iaVZm+e9sl|uv>X%Pj+uE3%'
     'Z`W$D+eZEto{J`rY>-8)C05ay!Xw5h7^zWVl|)D3*#stJy>URWuIx(Ia$61fReenj)+p9$dF$Y{|7j>+vT7$OG<Uli0mV%MR^;0Ln*FOEc>ju3aX_I%<jp`v2?+SG`~~VXMj7#HlhfVhQ1fc098Yp)TXuoyzCOE>1ckzRi-<J<m^<?nPU&hn+Ud-T4a}Jm'
     'W!N6<u*XsQcP2DzJt(4I^XLXdPapX#MiD{9abIa$pUlzG_`pbd`cZI(5ABKcTiuy9Z&@Gw@IdUi!=d4_)iP-^qZ1a9jD!BmzFXOxk#*S5uoSxsJ5ZV(o{bWR)x$$;iOgE;NPj9_IWhu+%ne$r>VS;iag>e+pU5H?sZ7JG7KviP6SrnPA}b2ZoYbyrv$$(S'
     'CkrfN7yupsSFOfUTcFs4nUq?mFBcXLU+Q{7+$*3`o)vFZ0c=yXXC1j6!)gU}y@XTav<jt_1u}FaXZT|%O;zYfLU-0~TJCP?xaEd3&F*|}NF-g>>*N$YJ#kmv#J;!8uPd9?jUu?+5+jY`!fKvfB}?3>bL&{d@CR2IA&TbWsLEPKmzQCY>ylcvFuMLi15i$s'
     'VMX|?FHdjC%Mc_d4B$DxC3>#62AsvU9E=zdfZ*JSU(J?{q`|$il(Ma=19d1q(<eak5s)%pP#rONwgxf#Ql6250!pf!(oLjey$X`xlGBR#eUOwen5UenKUvKXWdqf&!*HD|TL9x+VLY%r3>kNLqD-4^+*!YjlJIGseDOaI_*mbZ+V=^$=l=W(%N5qQPI<Z+'
     '7!KbDonH7pA3|tEEa4}qUP?>CAB*4?U`jwD$~AL$R`><|b1)V6to^CBPSy)xJWpTC_!$-6u!h&C8Rhlomh}}?1m>|jYHrkp3ia~wjwzqb)jrWOsTWVbOxPabRHgBbqw7!-wPwP*R?;#PNV83n%fMvDIiddQ5)`F$#cTIVs(_qtXg8=Rva#iV+&|iX2Woai'
     '4U!|wZ#bq$&u4wgGQhK=|CHdF2g+r8KmFu?qQod3HQ$_kd@Wy<6L4w=J*;ZSJe)~-l;#yib&iw4UJnmGOeoZbwtw}&;SXKm%M`N=R%(%CxfZQU{qP1Ofmf0g6swPdzr*1%TluSYthk2Se6TNWesH2DmU-&_f7?VMCJd1Z8rMs6-0gF!!<JTT)6}}p*b}AV'
     '#t{uuX&lxlsDmmxMdxx?wt6ck!~+N|ZX!womn9gSoW*WjE$os#SQ175A==2}f+Jb2Z_?vP9Wk-}Y?sFrdNVG;jaPGF%4Mk9yR8T9Y+-WLB6XQi85=6<jKt6nxqGdsy4iQjsy~;ZM7;rD<<BTL@&$^NlCevZsq8Klf|Pr7%F<TzQEN4j+gGP`L38QTM2V(L'
     'uX*f<JR|~8;FsFM$|EBGZ%-JwDC;rRq#UP1Z_{=Pn~c(Dt67ZKI9}tiv=saAkUPBncO69t`|mt|jd_z}eW^W_l|H?ARB93&T{QQ}7^C)B(;;c~<ABj!Xy40*UP$5jL|`A2ZY<u_kRzUYz)TSgQzd?9=?x0a9e5tm!ny!6MGKixjG0<1Hkk2k{Ue>>d8GKh'
     'b<sR@(3q;;pUUt+GwOkrjDgbV7_tr|N}D);YtZ~}mOM?{I3FRP^8Fk98xWPk7?X4OR2;PnR6(I(9Lqmn!4AYSjbjSdCuV^o?R?{g3W%aC)uwn@rjA!bB4K2k0+rgqv!qg{C6sVqe<E{X9d<9?Zt*2lxJDOY(E#z^9Ti2mb&kRF$1Z8b_1D>l8Roj%!!AGi'
     '*)v0xsaoEOX+pWivH=WJ<7#0R0jjD(o^;Aa2NtAE5JsZRsy`)(4hm&_<*^uiny|;Df+lz==o6Th{$0-~Ko<2WcGMEx+5Trfg#A+d$0ioT{_v&KS$6Vur5xc3J5!Y$I~9)nKd$u{zSO1UYKv7HIYvLc$$}?2xm|heD$TBWrqe4<%9crQY$qg7b|0$tK$!+*'
     '-ZFccIo9P1%+0z?ycSiUSLnPJqmqM8W4PE}^1%<J2B;KzJStmjOZp=fcBnr<0K8~pmcMZ-CLUg=PC_mZV3em^auuOG@Kiw$x=E*|YZn$2+%Nmn*YEw4V~ke-+u-r8-ava*)ia4P-2=4*%73-iX|&xpfribJnwGOiT60<HGp4%BKXjFiS(~RWt5N^DK}0z)'
     'Qu+Dsd*C0z*<|zZD+9ZO_QQW=Ls*jQpX~p9HX*9^2j=;_J8gn+CBcn4r>}9cN%K@do(^u4WO1~L3R~YgJv{h$F!hg)xd_1?48M2F4=x}008@|*WKTr_mE844O20fY7lf|4vy7js{3lSUbnq<vcM*QZ@*5Zb#LlsQ`sVoP@K>W#dAh93y00B8tNBH%1QB}t'
     'H<)&fh@;k&Cu5V^7`OOh@=t$sX54cebX*=fQW6N%zDGIrcHevMRF5mA6aq^0txhQSh}Z1pq9zqmX|XSag1MDJ<av(mIo#?18n)|n-aH$P64w@eOrpmLtWtP4O`^HvI$mYtm?*<7Va-$fO6*~4KZ<AlQ9Eh+FXUk=<!X>_9UBr)<#XdQAmA8~!8}-dQxL+4'
     'Fi?jsz3<Z;eIG^E_odoWe}!sfc!;QR>85dFCcy=ekbW5|T9e5Gn8`TQHP5q?y3sA`mt2(|>8d|`X2itIzZ2&gfXIj-t*Q35QhE!v`egs?jEep_3yl8ui>!dR_&@;AS$T>@2R3e>(hH7rFF9XNi}sX^uVI@11B^acRs')),
    'backend/app/license/test_override_unread.py': ('00a4766e13666808', False,
    ('c-plZ+j8PY_MNZjXdWy%8V2mSGUW$mj3?eOw#$&&O|dSOK#frl5>X3d%1c!~BHyqdmM__JPIpT!0mh!)r82S9-8y~lx9%4|yjqC#)i8`-@%WC-SJ@<qk83a3&>u~C9K7=9^H)(g;<4bbGA=SNx#MXX2Hac3Dfff=e8v9y<4^Y2pMSuAtk>!H&o938yq`N)'
     'eebAo^sdot9O+rRfBN$En>QcXY3J<a>$h)R`S9+Y!}_0J;wLW~jrWbe{`fci`QWlf<3qFd0<h^%I3p}ZoQ)=ae9Hy%naEN<<F~5=!358;FuoPc9w#X*$`W?fzUo}Nuq@_FcIQV6?y%(~j9?O=<sXc3WaP(jlCdFYNE1s^Cj2`dv>1#|U>OUA907Q7KmcNX'
     'pRu_w1Pc<tCd^zG#yA7$E(A{jsbm@F`_zdB;HDan5<lQ+4h^=AB(!8q1De_-mUD=va2Zg?I7ncX6OVw?Wckux`YZO+<=2i2NCS4+GD)ZOtU&=%@MWDC%CxATBj{Q<n<r_;eiKQopA(^<QZAAO@Ls=*$s!A*{B4yl%=m1M<mB(GITy8Yn#_O$*(3^wOwC-u'
     'YpvG*dc{uY+18)dXVU<m?Rm<_;r)qKLDsVzr<RC1=yaGS@xVgHST_L19Q>u%xxTu-JUj2oIbf*`n>jV)vUi8_w5{IfcK6C_UtM_w!)4a#C-17={|O)E<Y~L#_D;{QEvHoj&Ki5v=gHjm?p$_}#N4R?6Y5A}Jp?YNncZ+{Pa@6pkTB14>d46Gj@u5bO?jM&'
     '!O;znquB+5s*jR*9NyNo4tQFd1nYI#lYcKjJAU_Dtn<2YWI|VJpmr$~0p_AmZqt4ybds(CTT58IdLjct5ODW<aIb;ka8xp2X0KcC^{?Cg&X-?NCJr#kPcyL$fyY|F4%r>PwP7)=^-u@4FLhZJq{~WQ6&Tqunr30oAal_o7uReaJGHa+dAH}X?&TMkU3c22'
     'pmBp6m;R9n)O)~`h+p_KF6RD-+e1G%iTv3x09O}+GdlAl0b0~MKLs$o_BSwf!UI(on8^dg6t-*s((QXW#-A@Q&d$H|fDo8PC+6j9BL!Thr#4<h5kOQM^OK|ZEq2-Kq-m1c+(qSv@40++oacz@-Ep&4s|9=vKAexHb~Xb41k?gh@>Cf=v9t}%(=g8LvBlWK'
     'K{93RfQ4gN#yGHm9Uv<Y*6bl0!T%7%+G0O4T8_c!0i}oVoI$JEY&33Q8a~Gnl05o)4GVSzw;C<P<fNZMjG*1+Vpt=Q!5>Ml4k`@J5-<mQtc@ac*k@q2HVRPMvEwKTkj?~F+k!`9mmT`>?{MlA5MdKkgF1+r)&O7m%$Ubt>W6?Mio`y8?c`G_&lV{Jm&Kf?'
     ';3sGsy#XKwg7$8CRtOrMP9amNOo(<xv)L;)wjN-5T}K~pIkj#*6y8Gk!w96*tuI0^0v(U=S(~mOMafd+d%-rg+^5Bep>FYRfq}(=p9WSjDzTBQZ`YS;m;uN|5N6=iZUGpWi{g4M^_LYQ_7YI1XfRwsM6;d8HB-7E4ZlTEu8xjX*km0NR0d%mWQ@X-qx?P;'
     '83HG5dRRZI_p>nOHlXLSSrUM@chA3JNI5(ljc=9YEz818VM_|p!ejuyVCbP(6LN^G4$JAY5n%psc=(6|7{I>ZYAlcw_;P;FM-ZQr*h5UL79q4IP#FD4VIcms>mH!M0}w_gNR0&IU)Ew+gfpmeHkdR%JD4${31Q$Xt2AP2@RlBf#cVF@k>iwBYPh0+>$0X?'
     'GpaA<0SL@S&e6zzU69H}65O(@vMGRqh*g~=QLUt?5-K|i?>IRPl%S51qLAZd%(v!rBt94rMKTMl4hvy+>z#}KdB5BF3V(YjS*sF@1xPG^2B9J<9!eGz1*Y&-3bT#I6KN`n?`=)Y7}5>!S`umPkDeGS3R^b=R4FzQSZOJXI11ybJqv{ZEWKoEI9#;yQN;a}'
     '@KUL}45vu_4xP1Vp|y6|1{R7s$e=RxP<AD(m<0u>msw5ZwF8y`muF`x>GnqxEysrl+$~07XRW^qK_ZfpC8T|~6xwrR0<2KL_(fp~%F0G$X11buH>H4xwXOsQCA!ks(g$^z@_7a*Xm0}&0oN%t*j%fnZ8%lwiOaiSGK@&3sH*l+qk;wgv_%{qK9C5AuyuJi'
     'AGJl}!A?#HOH6>#ik&(-4-4HqYOqromzig7l*H|ww2<1=o{L_bU~qZV`kxCDT%*r^0IH>rP!4!-<Dh2Yem{`UCXpQ;N(eZWvjMrT_&_!3VwSTaw|-#bO3=!C64gCEf;l+|y}2nW(odbo$XG->LuCv4H-(rA_z>5p4kl$w_3RMzDWL=du*hNmqDNRm@v!&~'
     'w=TY1=fYGnli8nTmi$;ug_%*uS1NKJ%ETqqLMw8pm{wDM1`ZZuyEaU!<stA$uWA(QazMo-U>+120*ccJZ9PanRtoxT0^0!sa%-5I<$f9$qDksBl9~e)`R%NT+7K*}<duME1<5VwiRIQzRm-FpT={3vI=*pChXu8J*<o4zWn#D*6avz&lu&sd(;blMTi-f;'
     '?^_eCNxt_k{z31xoz^eVF!efGHcTjWe9*vJd)+aJ63X&fxR`mcEsVcztlb=FOFCB>oeC?$Z6sdgCwAFkPSRjI5;wW74YoOrn_d293)cW;m7W>YoV<DCJh?*E8d1`oahM9Jx&EyWavZK0%m$Lz9@r3&k6tpTbSI;>y1Z=*huZVzFj301nY+{D<;wDZ;q;~p'
     'AciA@kTtmlYWpvY8eIWelx(QwM$54e2NThXxD2!d-!b=OON5n+V&WH&6zd^AQyPE<Yhl9>m}BR<JkU%-*R7dyBRdE~S}MJ}@qu2X+CEU~fNLE(n^r2NEw%2`C-2*_lD3N9Br<b+M^aWQid+U6F?eyW2;AU!>lro)Z7L+4vP#hgCxpFWfac!&g7rS+Fdck+'
     '%T0ASk`bY#1iEyGcWTB;pBsc?iu!@HIW5`TrKUnaMwXSGdoExVlNF6hpgWDh;6xFzr6Z#ci;#^77GYb;z6gJYlUG_;b@W?0-Lh*fk{K_W(M9x9x^bJJ$~+V$9O^wL#u;cmDgmSpu`~;6hFfmgr&nC|oAnxzx3E?TKpA3OFNZW3%_M@<`TE)P?v9ZpR?}2d'
     '>vLag`q<+}u~;rs(2L<mf|mkWt7d9){N&lu>uqDbb>DKDS@>PzxU+xa@r1MN{*{0SC{yfI+nA^UfWh>pNXrl)HLhqFQZQgNJguMWiI0&7<TXdhB8H?a6y+m{u}XtxkdU>^0~WwSWORTcmn2buKKLWcwaCRhmb`RTi)0C0I&qN(9Is%j6!n!<98;09B7?Kr'
     'qQ1HFHB=Z^8WS6eY|gJ~zsG&{))1}q%<yji<Fo>DWVC$h1m!t|4sb4di_xScFxjEoh%7nwQV*z^d6D!;SGM#spVZUb(X*^H4fHNFxQ~04Z;P&iUnNAxsXYKUHU72EJ=904@kae(P-U_Oh((w?kWQA16B%=gqd=v>b!LC!V4RSG(21Q?>!pT4l5?qy+elG@'
     'JVl|@#G#;tVP-42Gy`U0TNT^cRu#&C1W$vP$E}-kL`oMCHik;^=<kS{tYv&W<wOFktyTeU2IvHmcz8R>Ha)!ZuMS3w-xq$Ih1rTC54INJ;oW+@YwG=aUEANVD7EFN3FNZ9PCxI!67uUOWY+&Zc>gJWAEgUi-P~FxE>GW?#IY_afhX;(lbpxFub<uVLJH)$'
     's=`ldg-35sXm8~$t#a>%FCS|Y;-;|EY~|s>HVnK$zCh66L5S;+o-=EW!4nb3Btj(|x~cE1zoT(hZ4m*M>t{5rj6g$ay|y3roZkyjwx7?tU5dMfhY4rsz@LfjGdpA|71>ceVt%41qSn^d3<YNpFfG<1kySvcd1i`s?L4XHC3QkKskS5O>}_0qXjUSJY$nS?'
     'n$5c=<+vf+Q&K)9@emBzf*w)?Vb~hWOPChAVd;{SSYLCIhtAkp7*{%8GoZ{Z^{bXX!ZQ-9YC~#QoP2}S`r}L;awD9)-eMFzT9S6k@aUMs&pCtUkGEuWPY!)M^Ha`>##tWchP!L#Et%KOvq;ypu&pN*cG-US<sv@a64|Dz`w%J4POGSF9FqD0Cb7=u$;m$K'
     'hB`gU4<!{=#@3rhvD<*=wNU?S+xvEOLRs<URR`kDJs4SYy-P#hl7<*(DU>=1T@{;_qDE1PAkhKs_z0qBL_FkQqhvN;Q0XevIZ&1?V84J?LE(`~1xpr?|K!?^B}6F+BaI3LrSwJrK$h%Ehcs^XZXYyI?Ey=&<B6Xr9o|v?2mZ|8EdSd~jZ-h%E#D6t`->>s'
     'eas{aemve(^*;DAa0g?}_*obP5t_U1N?Ck1&#-)_I}lLVgKWTw!uz1<vZEV0ikw>}peQaoP<nCjSb4vt)l3A+*ikv5RqNylZL!uos-2q$?}OIc#tnuRNv0AkMQI!<wlfQz4P3Og%L&tj%Kb0>;nNym)#@<+`g?vx_ZWL!0%EptIzq+66UnKbLK!_wP@28%'
     '-|``q?Cz8!Y&p70E%f)F`MlGiQ=i&s&9{}_LM4Iv=`yL8F4LOmPy~c8B0kPkSrUqk(;jdk)I8&Hx&149hnxJ|83;`cxA*9<v)x%M(c~4)G0=_`0Ud;60!jf%xz#<Lp^`dp^7TFPHBKa3!TUleLSFgm<bm$ENlJa`QDpr(T!c~fGAyo}<ku7wKV9Us%twe*'
     'klGm(+~6KWgig=~lGYnEp2x1G<ocL@u&1G#CvC>|#!;n&vXQ%)LVU{os6Dqy%GZ3bmy-d)=(h`&<}nPtceEnqgSFT|k<vl^-DoPQ7_)g2P?`|Q7^FCX0FKk@>MhcrM&T^X?0o3Dd;ayj?_JO}SNZLPM?n!fAd<F>i)HFFu?G^!p?TDh7#RMq1dJ%7EErwS'
     'W?GJTXupvNd5aDH2K+8wL=jyzy!5V5FE6^k8e8!D5i&(xNi0Lf^msQe+89+*Q}L685m}x!!h9AlMqAZgJM;%C1T=;UN%G^A&+%fU)VVN5!Iw*5y6}Odm%j#LM^PfUJ#oHE8ihhQPPsj%^=4~(Y?Bw89_54f)K5}qX1`^BTSV-rar9Q5$I#rA^SMx$*YVK4'
     'dg{LSh&`_kc6vsW((gE?0RfhiH3*%ahu2FzkGcY$H-k9gc~(oi5z|HBrSveh)unCKr=d)|eAlU@m+~4=DpNLnTglC@0l1~JBG>5CxurDHsoFuB**kPl-pjA2vn=H(|0|b;w=sBik1q8J15<rl>YwogUAgU?w%7stksUxPSpO{vV_V%j#%mySLDrF1Bk5V)'
     ')y4QjC$z!AT05_mz!D|1o0Y{4r}iHu$`_j')),
    'backend/app/risk/test_limits_unread.py': ('30b1661cd38e8ca9', False,
    ('c-qB1+j84Rmhb$E9^}D*10ker$uS*fOO_~G6<N}Vbh23u3k8xOg%Joa0BB01QdK@;zF|HrU$W=Y4KzTIqI}tPB{tFM>*;epryJk>?T1C0{4flnAN=T(nBQgBarC0`ofvwf8$TNV;LYbhBtd%fL*}QM8wRr=OWj43_}<u=--*Be{I~e)-+#h?qSx*BPtM-;'
     '++VsEeRsFH`>NS$?y9$D|7hps-rgH=)IHvL`KoElAN!W*AMRk2on~{d`PZNSX*T!wZP9GLYBj!tiS)01G4_J+PK0rq3YvlNqOr*G7xN^ZKw;)3Q$G{S>mc;$ZR%%P5KU7t!IB`w!o;V>BQJ{LObmU2D`|@;7LmUcS>la-8=kUjXoyYHI2_y5L@)G$vG6kC'
     'fAW(%F}n6gH;$Yt!0TBm;$;NWg}xFIN5aEFLY_rD!3mD8p;esv5e?6Cgr(R5pi7NuB4QZFH^QXGID@%2hYsmgiXCO~*t@gr92#+g1J1qdIu#zR_D*<--xj@K8hPPmyvX1^)W*4DFTKpm{10B_O>v?V(HnW;T>RRysk>wmMKHA;hI<^(({i1+aTvmT?ozz>'
     'l3|>1OFznzfall`rhq<F<7DI|i_`%yCGm2{TY7im{rQKk&A`u=adJbyhe>?nLr)QcR{@XKhCnv^G{7{7)(ikMfUWV;8{tj8AZp9XjKDavJ2#HpESUL#zz%I%>W^YX3ivBd@&>_(+XN#w1UMxw%^}5B7NMq4^s*(jG=kYYPBI)P^KY{-7^;#WR=@t4#*z9R'
     'r|MUFy~u(vf4a+GWd3Z9c$Gh2ON7b`V4eBzySbk>CP_R4!pVGmCFCph%x@8eV0P-|1w1wy{SOzSL%&Tmsx!M8<8O1G_><taW0Y3x8kW_FQwJDJki^lIfxB%CpcB3DW3PL8ae01xa?0=0EHPmyt1*ca;eHZ9But}scyM~*9$Z|w)Q2sMqqpwGLH|Ae<d;VW'
     '{R8*t<kGO(4cHlN3}+tCP4|;6&f>_o8t=Q8U9}L`#bvmz<s?2(`X}GCoH>w8l%-d#K?4BoAS|xhO`O^l&JCN(IzW1=MEoEOMjOK#G!(!A9UN~SIGG>%)5M#(@PL%re<z;!=Q|*bKfJc+zHIL5y#p#uf~f=3fDN49xsvI?7`@Xk@10lVq{KelMDmYRTz-|g'
     '19?Z8I|P;xMDXm=GjXny?w9vI^O74s1HAT}fB8u~zV?9TM>j67iFV=S@R!f+9f_R&a%b7hoi4m&j9q^CI=f1}=X*NyZe8TT#W3%_ymv{Wxrl^bKYo?Dqj-WI9THY92`e`N{+dX<yzCx+h2FW}6y+DdhXojJY45|6=T00C`yS^EPn&xRlb^@f_r)cU`yXMD'
     '5%To@Zi`BV{^cXxJ2Q|~UKYerszyQ?E8%kXIe^!Dmy?q{O9p8R(1~1N6VaFSE*Zga=*DxJKmO!BP|%mdzI{uYg;FX$v-fG1xwAM5vN-SfUBCZ9mVDOSf&NwR6;>bzcz<xt@B8qs%dbAS_d3YDKX^K1!eHb_X+A~y$aw$R#M<!E)JHV}WLNLh>GdxU`rUWG'
     'qwutV>v&0)E&~vbN)lV7T;Y?%srp*BsP<+nB((Brn5@*1dP!;>XmM>a1zN2aR^zN^i_`OSR5VCgaeA=w&_DBLemeI?pqj%FDC69mJF*0H{oBUz!O1DKf7?AhwZ+Bz^D|H_d*`P|@NjU^h1vXeaMJI>V;^dCFMBA_2lkr(8>i<z=!`UzzAZkUU3L$SpoQ__'
     ';J;mb=e|GbqxON%TuYVYh7dP8cng|MqjzwE&F`^kTU_Pc7y~tkD&;3EM}4JD^WmQG_k*^lOH_0bltVuZK}U?2sSOYv0fPdC?yk}M{R7VU?Buxr`|hh&b8mOQ*=%0GY#NQRKVieg%toMU1Aw6^>ED^(F_aQDPl6~jCx#IB&%hKB&qOeRYQhfzDW4(0pFN2C'
     'Yy^K{7Y~N`UQl(k3-1v%us`dn-D)+P19%P1u|yeEd0#N1Ehgb2z3%jr1!!qFI#-4|JQ@5$dki|&9JFnixdkhc8*|n(qYjvrLvP#(z1eW=3DEtIJ?I^4jY7bBaSYm?iI`=Q`e#{kod}H>`ZQBNoY>;I2me36v5IkV5GNAfcSI{MgXvK*jA-(EtpWZ?ya1MV'
     '-s>hwoS3^W0XO<_EPyZE(P(55rUq+~II?Bs?Gry+B#}rLAc;UJrOByj!E%U<!14>hib`SiW_8K7Uc?{;(s5B3<fMbDEwq*O(g5sW0#JpFLARY4_wf3`LF>e@8YMoYn3U^<Az)zMeWhodL*u0Dur2_Vkp<;dMlssmK;<bgM*s*eFUamX#?njB2xTDgw1Y7q'
     'C_LZIhH*$gXV4mrk59hQCi+(xVwU;^@b=$1fKtH(_y+VJfGvxr0P+giq|pQY1Q<ip0hRx&{P~VZbQH#;8#3C_PzTYnypF+o3&XVW(Q$#fEh8Xv$K`s(hE5`;&bH!OYH5?mDmEER{O;jZb6`<tq3_Q%=(mN*oKH1Pp&`_FTvY!+Wth3H*|cRBK*1>js`r5z'
     '?KF&sp!_qNg<db~i`6{t4HkZYC%oqm)K!qWC@q2rhD=kClhjjPshst5kDJ#+)I`?Dl7x)d481Z@yySVi2k)36fK|Fk{Z8H`kx$MPu<Bxtmaoeejy5`0L-tFRR(vH6=zJ+?BEFRLD6d^m9}AcRG0P4v9o_rlxIp}_t{W30s5GPrLQA)I^3FZDeCz&pa&~n7'
     'n~Nd~5EEG5p>u(K(9ABScCAQ@d>mv+gRVK6`Pp?mHuZ&(I8?}Rb7e3k83Wk%%QFX5Qnyf4O{G2pvjo2Lo$}`)8f#7}<&BcBNxa|-AFwSL+a&CfJJZTLP01(?!}twl*b?;LCG0-vc3|ja+?9={KPd^)<ApK<igYiS13gerNHV~r$g2a2W1NAiIC5e7)`OvB'
     '3HDVm=suudgnAI~gUP!Ayk%k}_csp}hC_=;!#L|0huv1eeL%#59RTZ$IxSnUcL{{%$nWemVW({I2QV>^eIS<>ckDnS{uN^vp{xpTvw7(^Gqeu}XCDtv4NIRh@Q2i2J7xbi$n^1nm<fVE2$}=EE+%oST0k9O>>Z=01_Njjm<w<rnySs57;_#@t`Yh!=6Ipz'
     's3EzjBRtJ_zIML6z50Ypvt!LgpG^Q*bxVMjSap%_?1m`>+WsPc<sFuaJ3*hQWZh0fZLET>D1Fm$A|t@l5Vk1opzcH%iGKn8h#j%t)c4&f?L0mu3H{qxFHQglQ=9?(3vBCOeg_uLXhuJH1>*pC0n%^BI6Xgm2eX_e@nVh(N2a8zky3<spx~N%pL~Yuj0ETN'
     '=cCC~g7s0gz*&Mwg@yaKnTaLNcrlx&=Kb^M&=OSqgO8_uH}B!_{OtJTUGEAy00mb{4gc03EpXnn2OvSTX*^hJmgu=iO;Ee!%vkxdb8QT{Bq@TjJ}?t~Q59aqDx*}W^aTTNIiRQjw9gq0dL?hkDY><sp=pJ;KpVaX3LTY@HUuJ=l_B@Wzf0vCkm9Htpr=D`'
     'KxTYL6f8NPQpSE#=89;9=q?OHn*p|S7|cFs>POwvZoeyzFV8=K9{*qz<2a*uHVZO2MwORK=<&;XtZA?stF{XE;*Uk(XPT~n$~{6cw+0B9pJUd(deLf7P^ReoYD9nm<HnsKaB!f(=XtoW_aW+K{<xyl!VZEC!`tTp!F@uQqJNF5w~0Co>+#+T!TQzz16weU'
     'Y<;USh{|9T$!bf+qwxW>0(}lcU$XE2lGw&U1Ay!}7-gpNcB0fo5rEGe;On$NMl=h2M046WJ^8f@e8NDaM7$>wbZbkofUp)z&X13a=LhO@nZ(hQoB}ynF+Ov^4sZxZbx>hWO^u|mqDB)$iRMmgm!{uDB_00dXMAYwmtM49$?}~SR8IfUv+N<SKtJ@JsF#Y('
     'Ige0{C7~avP-CYfA;Gpb&9c;J=|xDF=#L=L4}JX9fq`%bxD7ic)XSg24BpG%k(#S_hX4VR2g8M7A$e=7Y?MYgFA!wA)nXWW*A_3ZnC)A9s4SC=c3|r=`15Pa(7C(Z37co}{5fNowbH{h#$~^A{7+uEAUi;*1W3bL=c`Qt5+*dabKw($fzFH{1pVK@fRipG'
     'sE8s7LzHZ+6U-3e03QU=4gdx<-*hok9f+TWv)`gZU}`4yhYqAG7;%8b#3<XfS^{BlZvWQ61O_cloX5OsgB0e`q!)s{LxvumN5bI%e5+{_GRl~HYmXmcyE!H<2?vZjRS?{wkx+?cgZNv78Ca-jPIytegffsjpzM<i6s3WTXHp|7R3UOAMsbi=ps+7S(NhHW'
     '3|S2YfMJqL(64ZAh6XXC>FmqEZ^}_%iqC`51bc+R>1t8{3n{Quk}<BtW4>jO%Z#CJ^FLSZmji1ZN8zm?f-CU}a?uoAfKAj2lOa5cgjsU_R0yL=6wDwM3N$y8gdzvpd3PoLw3Z$Mvh_lw2S$Bbo|>>id_r;@;!)yIe2BWC5(dXA!k3Yq*I4S1aD6R86M)De'
     '6Jm7gj|Euu=!IAV0HBY%lru}nBSW)7eJmC+pjnLRB};VqVHLuY<@H?+g79?K?G$RG5@J-(dkTwUeTxu83d*OnUWL#uPRz?qC8Fqfktys)8X3mpJ2ZO4O%yMg3X2pRqN#GS4X~NGL|Si{Pvq5sy-Z_F?uZN&0RRyTMTNu}8OB#{c;a(Ar?pipC0`}mDYj0I'
     '=tlwu0VWHRqXBv`Q1=9%a6+?S491*M3~KnZd4`)x9&6J;K%~e8j4PC711=>8A0PmfKa<MGGo6~(?R~B_)RE|1H?Zao#c%1ib=BT)4v=DaAt}w4DF;i6E||j2Z4kl+w2>JsE5!w60GqGACFczq?En~m?1H|a*RXW=d6^pk;Mh2our?If%XD9+dEUTHME*h%'
     'xyk|?doynes=O)p8ccZHQ(N#}+CuG~)y|0>BeWbc_lBWQqJdyT2}=kCB_3F!75*?KiWc)HGlI3qFn1Oa*oHUe#wEjKXvLTe6^6tTp&&^y@aH8N&jyM-m@hAMxCp{*2QXh{1%O3MV!A^0hP@R_$q^Ajvk7ZRK~?USO%=C>S8hZYnI9P&!6etjjElU;B3jIb'
     'uxhg5C^KT{1Fw)O0HzUwxDehPfXEt&$AG3D%Diq{NFe|&PkO(&hwr<GzqsAY%k#@E+w$U=u<svo#uj=h=t;=a030vC<aiqQQPOjj3sG7Yxn{j+>YJ@n&-mxb>NG_MkY`96dqYJ`wiyCoN7rtOd5G?(mRZz6NokUk!L(Q*S00$6jtp|JAH4{+q0}sF5LxLb'
     'hN9+wl_3~RD6>rKOJYJMs<E7{*G7pKf;O898P6qjT0~h8=18S5ignszN+{n=*4uf>WEzwLi4~0i|4@uf_bf>qx}pUmcs%hv^!>ds@3%tW8mxH8?TIzy_mapjMX!n{t{2fbfnVq<O*bnL?YdN4im~AkDcS_Y)EIV52mnCfU<pz0GFAaWA`oDXw)lrp9^)Sd'
     '5jz!^LH`fq4NNz^rUcE%XO@9dYv_->1xQ?AAnfSCs7B~dpxPpH%C^UEC4~onFcT_rl-Y8j)nP>6u$jbx#+z+nqP1Y7@r=m<K(3Tl007tX3M{7kQf=eI`BB$B>b|=?IO-mik`>+_9R7ky2fJ%}dtfR1O<h$ag!DjZ5mEX!J}Vlm;;-uGlkg^#?<mqg7GC1-'
     'pjsG5dTKPKq#K17HVwvlzA7`<w{Nu{q))#;AfhQVWb&VG;KXIWSV6Uwkh+W5QsacQrGPm)_}zVbdJcOHB^UrILhV5`iC4p3k1!47x%Vp^9NX3MguLC2KSzmGYJe0c*>~;|X79viZbm$?b`ExFfTBg=u~raY2i~e^V6Rp2e)KiR-leghmRJBRC*e$!v|uD#'
     'Pk+4S^lkB^HLf!IJ;PSvqP9lo>~7h}?!nN@r2|PxJJ&~-UVwUPabN@aCF2g$ZjilM52SW(Y35=VwPPHk5W6%3d@`y*Ighw8r8v-tgwgn8NY*MdU2^O2iIdvWaivsxe(WNP2drG|86a(AFk{RKZjY(LFEm%NEh_uJTaWIwoJ3<J`Z%A#OCEPN>=ph+giY0y'
     'LdPI0+$eXY+pi7#z^J4Y_!!eda9eFrWQoA;Mra!=XW=qlfDS)Ixw=XH#QxaJgA<ZTVC=S*8DHOA9_pgzo5{k9%ag;dN_%R2p!^m*4&jEGo=JoOd5j#!Nr!V2sU4`wGSDg`?YD?kTJi(@S`A1S`E@eY?W||&p?1udD1z$MAp6>Qcm501l`JE?n;LoA+-Vmx'
     'gJhJd(d!@dyPPQ$L>#;7Nb=)go-Bh_<q|jar@I|KPC^zNCg$98&^Sk)wgMYkvF&xn3v(5zBy4Ij9GbZ*!QOS6zVen7-Ry4F&2HWe`&_6q)eS2so4UF7WM~0k=VIbr=iWHPkQ>12!GeAsRIHxSw?@aR(V;GBd)A~}!ON3g|MGWL^Qr*#fI@+onA64yRX5Li'
     '&^0uhIXvhkymhMqy^7nuCdS7pCxsV(x2e>%AAdx|XXoI~zAAmaN2R$st-XECf4^F3CSTOFM9yA%OQo;XV6Enlc^jEbOx?cLx>a?IYG6%KG%SC9`(-JQl-X7!aJ7MJV$5(6f$0nM9WSQW8H!%u5Ov{0J=C!pHCz>GddbgJQX3$t)wfrJhTDaqSEDD0TPAnA'
     'S_Pw1ltYl`4Yz6|i{)qvJt3|YS}}J-5f!XQ<%Es+65vK{<D{%!LtjP5*b*zN*7#fM-c}xA#2>7HZxd^*rH@Lm5p|cV_P|<QcCBWw!GxBlW?HvqOrqAIZ?!8JnfU6YC)nk9pmU2g8K^Z>5k#$Rqr$tdE4&+nrk+M5L^O^#2L*??6sf1fyRya;#kxtFsZ#*d'
     '3nfO3u@$*@(;Ffu^ZQ*ITjuc)>_9oBA|g}i#gK=IaWqz^vXb9|gah=Ma%v3)YUSXhUDc}2#X0PavC?`wcz;_nSmRsB6e|&rdmS-08>Xu}`AXl(2}l+(3!+7aZYpVqD9gnzyK?4u&}J-Vz88^&(_TGTUh!n{`DapRvBb|bzYogkhgutX#fUBpXIo||Xf{I`'
     '(8}#DC71-bWV`Ett*2ia_+U^HsLTc3VpqJJQ}XzmX0{`zwqIw;w7$Y5$$e0oja{DHCNlrAKn`>cQ42P3Im3bIk>UoJwt%Fj(g{>p;SFt9iGU4V;w#?fS(<gJ1<GpCpa_q$8b-(WD@xd3fBr|^9KfghiE>jv44<ryO_5`e!jvDU!DMM&shY8(UDC~@B3{6E'
     '=C}Zo5hj8L+Ubzx^<5hgIr0@_h7vq|?ZcD+G&6K0YaOe=;mUEE85Q8cU+1)c(Zdvec?7^DqXUtY8*Og`m3srmZpw&(e$-jzwK}S?JAnzu$sOWB_n7K;kFm8|)PVoj9Hya^s{+(yP2e7y#BzWXDw!i1x8oWWrHIz>KYUEOIR5CkGw*Kb(-CJDI3RCKw9{(M'
     'dRw^YY^Um+L6N1H&0G=odAjOVR{YNIEpYs3G4ru|U~m}Gb}&0zKX7Q!a(6zpc7XDC*m@YO>L;1=&p3$8y+<4+xq#Wg^41$0jN~jlB)=(*GQ$f23btcCB|zlqCmkr`C=$Mxgn`d_iMj8L<#ZsiPD2JRh>F|@rG-hu#-rR7q})!)*Uub<l<3@Wy3yn%X03fM'
     'bQ~knth$CDhq*-Qpe+KN!_9hTzTFmVyA6dewhAm-F1Z0alng*jr?&o!N+tt<@oyC{qT+QUeikiGUZZX+bx7Byu-zpQzZZsdB1k{FP|Cj`HC{^%bVl)lvTW6{)ZX7e9$a=Yy_KtON}d3K)2wWoKcxVc74%hk_nPEgaS06WX|3AR=HydyzsYFMee_V=cN0%Y'
     '%_NnPvi7(aK+#i)^0|_Pj!4vumbmO1J>CI+SRxi^NoP>VhD5<T59#nQ%i%n1$bq$n?$TAVRO+ZGL>2v@ETwd14Cxhl=4KAMCvBrumj$jEI<+$KC=?qTWRc<>Fv>lJsa6r6lr8qxFpTp^ok1WUxNcaG<CHZHR?2~yVpcQ2A`8N>VtC}|9k!=#rLQ4f)6BP1'
     'BI^hh*Id@ofW&b9?Mgnts=pfKcJ9l?6BXs`q_5$(ei}Q%L${{~y}pZ)*Gd}+GF%*Os5%N=iQdrZiH#gfYBz|PvUG!r^IEAmlLbb;HSxe`C)snW`O;Bh(Xy+e<8hIoxM*FcRlfho@&G>68yXVCE^(RU8lmvFwH=G&W>yicWtgLvNsGK_oynQY7z)CzFhhwL'
     'xf#<U{aw3`-7*?iXJ6U<*2dKsDkxrXI4?vj!Hh)erLxWy2L7s5V&Igd0BW?zV&)v2i&^3v1%D{68q<s$RwxS*VB;QLd%5|Gfws+}K(c>mhKXuiV}@)$ywe7&u=a{TD5Y0aq(fi3Z2~(W4(^3yLcyNLFg>u#lqp{1%kj2&LuKOAnKYZ|hKw-AK22L%5g%m|'
     '%X76V>~x)?RCtv)c|X>ZI{KoYqQPoNn;+>U<2V;_%0o!6{CHeA$unu+@!?4&9MwuzLIgIpE{ux20hB6aZ|N~kjz~NeG#hi(YVLbkYw+Y5#V1Fdd@l9Y4wRR!f9Yhiipi)*6Cn%hT?On)GGCroQpqLRltQu{glIUqa~LnX0aEYK$@wg~TRAu{6LU+ef%VQ|'
     'o$~j}nQ8q*t(@6NUL4Vp0j#-t){mwt=)qhb#T3dtfO$-UC`hl#chJ$U5jZQU@Q>#&<`)e)a$|uVnA38e9G+TTyMHT8cb`tqlzp&vU5o^6I%HhHgQR=buK12O`X4zj8R)lsQ6pc?NX)6Yvl0C~sXEmX`Fys)i|&XCmb7B>I8pinu3X~ap!B@U&%_bcNfypm'
     '$i0tO?H7ZBag_MqHvX7AcsGq@roJLWg%JOb^la51*e>W*&9NT0U_#HI-#>r;$xBi|G(Z)NjPR5qck^J;jURdVc5|mw%i5S>wvFS1vEAH=)qnl@pOW>5$c%TgvhY{>g39YDayaRBQba<{6>6{%1^7WJ(Jx3!<Pt2$nQxhLp{S<K1`}CId^recNW~?q-zpJ<'
     'uPN#QSk&bUV2Jg-8>wK)TlC1A0OYH57I{t~_!p@+<PjpbKq@eqG`HoHLzB}i*4z-1f=*y*rYKs@F76ZGE23^lQuiXrI}!Bz7s%{6Kh3Y3!8cV?#fV#lL#A0BZn#k6Y(2=%Hls9hZ>b3)v15?08_mDaA7wt@jUfAf#Oqz=Uv+gW#xY$Q!uyJu+IX2N-k*T#'
     'SM9AO>a0>Byb`)HN54#FB~c!&WVsfO=w*C|SOFKu<=fL_Er|-L?$1z8b>ImGR&?p05d|d_Yfm}D{$6zhoC&W>C1JrHh7KAPX02D3r)nk+-6x8Bt*+mpDDNE|hJaFeT3OX26y%DQS$ii(aq&j$)$1RTztI&UTINt|pD-c6fTQ)Qd<94AWmCzUtci(2rHzrh'
     '&B==EmnU`<5QzCzx`4OP^-rLl6}v)p=+-9FX*OGyj;NF*R0`V^a(xqrk{CfeL7uD!0T^ZI<+wNS5)lIvGK8V-5rN13y@&OB^b&96!GWasm9#^Lx@o&G-EgZjZZC>cO*nAHXhzD^oJ2Pz4+T;@d8_yL#B-X>K#z#7xGC12y5%`&-RLLouLjkun8)26dQH0E'
     '4aaFwI{jYLs!yMI^sH{-C%M5>@d4n?4UCKZuR>4%Qv=CLIt4+Joe=m)QwG59HH-7<oCiWqfpy2z^DGg0PF<#AkRC_}*3l(BP?s;^01RUu1mN6Wd(%x_ZV3elaP2sI(z|JT^h-O&zM5pRs=Kfo1Od(-j}~62BfX}q%YX{4lx|Pl11ujTo!Kjn>|Dc<#{-B~'
     '*qB+y6~6{~JKCVzAQ+0<uIPMTBn3QF1<a&GDa_JAuZ1>9aYP+e#cFzn%<3rjEU!|R{Tq1IW8t=VvEsJSsZP_|*WqjR$XJ1wjEA{=)vu!5<Eto(GtTDbP1TQcRqU-Vo)^dw&D&8k5AAY?x`Sn_=%vn0OTmWU005mnxbcg09m+}1Gj+5}2G$;X8YeN3108qb'
     'kVqvDUYK+%8%ZTGOb9#4e}=*>Wk*$UloL<5zFD0b9znvnpo)$sr6^v2xA~L78fo#9O6Ww{f9n6Hp65O+z222_Lp#B}DV(7A^6Cz5!k$O^Rh>#vu&(dbt))|=D%GRv3}v-jGigA`>I6xLyZDr;=GA;ts#Ll5PQ`p_caWZQoJljV^yxUR4t)kV&kjW;Aon1r'
     'aK5Js0Waf3SYTOCQhC3n`BnE#iEnxWj4o}cX2#Ub!uWjOT%m!ewANhJP~nxlK<2C#H-W4atTb6U-BWWVNKLkDvo_PUtT3QcHy-{IxTNE{c)^ovmM{3ORChGTg^iD-r@NB{0*&Wz{IPF5mijRFm{ycmK^>2!bP?o^3o!5eXDM^GwoX<cEAgQ`uP~lcw!6IX'
     '89(a)Pm9n`ugc4TRq_kh9h7>w0p*;!kasY6i*b+v*ib30Da8<|QeG+$LNgjow?n!+a5C{ZZ%OlzR$y8?CeEjNcgvM_J6q)v6!}P~GoakN>D5ka;H2{~0DM<BELwWuK=3mj0yfmm%~Io|3&C0CTUGZg8OOw%WKm2=vx)DRy3f&8hO#+`E%>_a(sej_L{8-Q'
     'Lr4<X{I=Y&aTW`}IdR&*Fth<m$E<kxhcyhJ&M6lx;a5)Q_;t6fp(ve-P*ykFoO*1@%MTt=tm{pkGS}8y@?{e8m@+c>Ff>0Qbt4$BZmwGG!GNt2TYQok-|8R(3jowoDAOBRLQ@{zt>s|<PpqjnuCpC$s$omz+x7K~!U{`rN0TYLG{*Q%mNDhy=kwshUK@_='
     'V?;1NL<YMBf1wLg-Rdlj0sS;LrAC)h9Qou7{74e|hYm8qzrZiTJD0P=T|CB?1Y^Ir3tENK^lP7You>Y{zo%WMhUUi{kaS)eoY)V=<I0yU>&`R}>7L9#y0yD#&Af};E`0f^^sT+l{U(YRZN-KPrEOc*vQ8<Zqk}A{i%VOy<mokBrxdWL=RM^rFSe{v9cF*8'
     'W}pfWD*E}qIBUQ1-K;htFkc?+ee;v|Xu!B0=IT_BhE?ZfSLbDv(rf8UTa(cDGe&CAypKQk#1g69GR~9om)r32o}I;9cq3BnbEe5(Oi;?7nl@r#zxPgN8<_^L0838}Nh#D5qDdb)cKUSJ8TN#ZPuW^td*+-RerOaN6W~TGEp9riW{aRJqxig-llXid(oM55'
     'Sbb&?JG~4I!;^Ef?n=c8&FGlMD61jszq<kS`FBTt=z}hiJio|4{ISYI5zN<K5`knB^95c}BblmxsR{m}U>Nia0szc0i|$-8@M7AMQ~Yb_xEPJBzwnJUzVh+lO*iDN9wsh(5gmC)?NwR1L>zGX=`>eDD<4OIe&u%z(kVsamu=aXV%Ye)l4b3%%1S6y{piAK'
     'p<VtEgN*oZF^-J1Ov+d~jm^ndMoqf!b>d{HRG_W3R5Njck*ZWTS2_e2-$+jm01EUbhrjKoIiAsBrhSH?O=CNum!Y2Ll4lK7t#y+qH4H|MOD*$u4V~hcrproI5gec|DFV(AOsnY&yG?6QzW;~<6W9hXXP}kBN}wfvUxoHk&sV_XK{DKfvqZ-RDo6O$gt4MC'
     'N@F%Yp8axm{@a;hTh>)`aMgY_upYmZgQi@3yQK~l8BgoLQPw)k7jE3I1IB~4%10(R!mqiQ)R8UZKUcTK1>cfdVS~$Oac&1+x}?q5aXcMptLl(Ed`REq(ae;zdbNghMUrqO`-8}!e4mD`eQotlg%zhDY9p}#^>XFz#vqlcy_|SgO$?BhQZbqyEu&jIR`Rs9'
     '{D8VUILv!fYErcS^0!i^0H+o1N>?PNk@62PZh!8Gm)iXt<*u-gqM-cyis)U-_Fu;dlt+%Q`p|px@=HDPb6PVmh?GKvJFULU=|u6;%!9m{Lzh|Mxo39XXAY+X;d1s~QC4JLrCF}=lYS&Xi#+bWY<}5=W^}2G{1%8oe9jQFMat)MN7qQ9<y$r7WrldL2l?BC'
     'NN*yKeapMV<pndgx-G!wqiS{@9F^Cu$`4<$MrkQ$1v+}bn)-z1G6H3S<|5F9OH4z5TVyp)_!}cIDb0Z=L9afC^^fSDK7Q3bYKv#$d-2Q`&-l1e3Mwfc!2@ciPgPkgBIvjLY8J+VI6LOqLw;*338q%1DrPJ|Nj_&pE!Ra9aa}{=2+(c8=8!is2Jv!&2uZG}'
     'z@L$Il3AAcK7O^$7Qr;a@7VbGiK<ll_7(yM6Y0!kWHtU5i5}J&')),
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
print('ok SETTINGS_KEPT_20270102 applied: settings that cannot be read block new trades, and nothing saves over them. The installed app does it after the next build, a VPS after its update.')
