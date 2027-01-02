#!/usr/bin/env python3
# apply_one_read_more.py — fence ONE_READ_MORE_20270102
# (TD-454; DEF-465, DEF-471, DEF-473, DEF-502, DEF-503). Goes on top of TD-451 (ONE_READ_20270101).
# A settings file that is there but cannot be read for an instant gives the app's built-in settings, without a word: PAPER, 10 lots (Outrider and Harbor 1).
# - DEF-465: Scalp V3, Scalp V5, Bollinger V1 and V2, Outrider and Harbor read the mode and the lots of a new trade separately. When only the reading for the lots failed, a real
#   order of the built-in size went out. Now ONE reading that came through decides mode, lots, stop, target, session and side of a new trade. None after three tries
#   (Outrider four): no trade on this signal, no paper trade either, and it is said, at most once a day.
# - DEF-471: the paper book books nothing with lots it could not read. Breaker sets up its day when its settings can be read, not on the built-in rules. DEF-502: Outrider too.
#   With a trade of the strategy open they wait ten seconds at most: the day is then set up to sell that trade only, and anew when it is sold and the file can be read.
# - DEF-503: Scalp V5 takes the points of stop and target from that one reading too.
# - DEF-473: Ember's note of the day is there but cannot be read: Ember waits, and with a trade open it sells that trade and buys nothing new. Was: taken for "no note", so a
#   day that had been given up traded again. The note is now written in one go, never half.
# Where TD-455 (SETTINGS_KEPT_20270102) is there as well, its check of the daily limits at the entry of Bollinger and Harbor gets the same one reading, and its test is fitted to that.
#   So apply TD-455 first. The other way round TD-455's own test stops its script; it then needs the same small fit.
# Selling, stops, targets and everything else about open trades stay as they are. With settings that can be read, trades are as before.
# Run: python3 apply_one_read_more.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'ONE_READ_MORE_20270102'
PARENTS = {'backend/app/engine/bb_options/bb_trade_manager.py': 'NO_ANSWER_20261228', 'backend/app/engine/brk/brk_engine.py': 'SAME_STRIKE_20270101', 'backend/app/engine/brk/brk_manager.py': 'ONE_READ_20270101', 'backend/app/engine/emc/ember_engine.py': 'ONE_READ_20270101', 'backend/app/engine/ha_options/ha_tick_engine.py': 'HA_RESTART_20261225', 'backend/app/engine/ha_options/ha_trade_manager.py': 'NO_ANSWER_20261228', 'backend/app/engine/orb/orb_engine.py': 'STILL_WORKING_20261224', 'backend/app/engine/orb/orb_manager.py': 'SAME_STRIKE_20270101', 'backend/app/engine/scalp_v3/scalp_v3_manager.py': 'SCALP_EXIT_FILL_20261225', 'backend/app/engine/scalpv5/scalpv5_manager.py': 'SCALP_EXIT_FILL_20261225', 'backend/app/trading/paper_trade_recorder.py': 'BB_EOD_HARDEN_20260825'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_one_read_more.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/risk/test_one_read_more.py',
 'backend/app/engine/emc/test_ember_day_note.py',
 'backend/app/risk/test_unread_settings.py',
 'backend/app/engine/emc/test_ember_one_read.py',
 'backend/app/engine/emc/test_ember_engine.py',
 'backend/app/engine/emc/test_ember_orders.py',
 'backend/app/engine/bb_options/test_bb_watcher.py',
 'backend/app/engine/ha_options/test_ha_live_orders.py',
 'backend/app/engine/ha_options/test_ha_restart.py',
 'backend/app/engine/orb/test_orb_manager.py',
 'backend/app/engine/orb/test_orb_live_core.py',
 'backend/app/engine/brk/test_brk_manager.py',
 'backend/app/engine/brk/test_brk_live_core.py',
 'backend/app/engine/scalp_common/test_live_exit.py',
 'backend/app/engine/test_same_strike_exits.py',
 'backend/app/engine/test_still_working_loops.py',
 'backend/app/execution/test_no_answer.py',
 'backend/app/strategy/test_off_gate.py',
 'backend/app/event_bus/test_alert_words.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/engine/bb_options/bb_trade_manager.py': [
        ('from app.risk import execution_modes as _xm   # ── FLEET_MODES_20260923 ──\nfrom app.db.paper_trades_repo import (\n',
         'from app.risk import execution_modes as _xm   # ── FLEET_MODES_20260923 ──\nfrom app.risk.unread_settings import mode_to_trade, settings_to_trade   # ── ONE_READ_MORE_20270102 ──\nfrom app.db.paper_trades_repo import (\n'),
        ('    def _live_trade_mode(self) -> str:\n',
         '    def _live_trade_mode(self, cfg: dict | None = None) -> str:\n'),
        ('            cfg  = load_strategy_config(self.strategy_id)\n            _m4  = _xm.normalize(cfg.get("trade_execution_mode", self._startup_trade_mode),\n                                 default=self._startup_trade_mode)   # ── FLEET_MODES_20260923 ──\n',
         '            if cfg is not None:                            # ── ONE_READ_MORE_20270102 ── a new trade: the reading it goes by\n                _m4 = mode_to_trade(cfg)\n            else:\n                cfg  = load_strategy_config(self.strategy_id)\n                _m4  = _xm.normalize(cfg.get("trade_execution_mode", self._startup_trade_mode),\n                                     default=self._startup_trade_mode)   # ── FLEET_MODES_20260923 ──\n'),
        ('    def _live_sl_pct(self) -> float:\n        try:\n            return float(\n                load_strategy_config(self.strategy_id).get(\n',
         '    # ── ONE_READ_MORE_20270102 ── (DEF-465) cfg = the ONE reading of the settings the new trade goes by. WAS: each of these read the file again.\n    def _live_sl_pct(self, cfg: dict) -> float:\n        try:\n            return float(\n                cfg.get(\n'),
        ('    def _live_tp_pct(self) -> float:\n',
         '    def _live_tp_pct(self, cfg: dict) -> float:\n'),
        ('            return float(\n                load_strategy_config(self.strategy_id).get(\n                    "tp_pct", self._tp_percent_fallback\n',
         '            return float(\n                cfg.get(\n                    "tp_pct", self._tp_percent_fallback\n'),
        ('    def _live_tp1_pct(self) -> float:\n        try:\n            return float(\n                load_strategy_config(self.strategy_id).get(\n                    "tp1_pct", self._live_tp_pct()\n',
         '    def _live_tp1_pct(self, cfg: dict) -> float:\n        try:\n            return float(\n                cfg.get(\n                    "tp1_pct", self._live_tp_pct(cfg)\n'),
        ('            return self._live_tp_pct()\n\n    def _live_tp2_pct(self) -> float:\n        try:\n            return float(\n                load_strategy_config(self.strategy_id).get(\n                    "tp2_pct", self._live_tp_pct()\n',
         '            return self._live_tp_pct(cfg)\n\n    def _live_tp2_pct(self, cfg: dict) -> float:\n        try:\n            return float(\n                cfg.get(\n                    "tp2_pct", self._live_tp_pct(cfg)\n'),
        ('            return self._live_tp_pct()\n\n    def _live_max_premium(self) -> float:\n        try:\n            return float(\n                load_strategy_config(self.strategy_id).get(\n',
         '            return self._live_tp_pct(cfg)\n\n    def _live_max_premium(self, cfg: dict) -> float:\n        try:\n            return float(\n                cfg.get(\n'),
        ('    def _live_lots(self, side: str | None = None) -> int:\n',
         '    def _live_lots(self, cfg: dict, side: str | None = None) -> int:\n'),
        ('        try:\n            cfg = load_strategy_config(self.strategy_id)\n            if self.strategy_id == "BB_V2":\n',
         '        try:\n            if self.strategy_id == "BB_V2":\n'),
        ('    def _live_multiple_targets(self) -> bool:\n        try:\n            return bool(\n                load_strategy_config(self.strategy_id).get("multiple_targets", False)\n',
         '    def _live_multiple_targets(self, cfg: dict) -> bool:\n        try:\n            return bool(\n                cfg.get("multiple_targets", False)\n'),
        ('    def _live_trailing_sl(self) -> bool:\n        try:\n            return bool(\n                load_strategy_config(self.strategy_id).get("trailing_sl", False)\n',
         '    def _live_trailing_sl(self, cfg: dict) -> bool:\n        try:\n            return bool(\n                cfg.get("trailing_sl", False)\n'),
        ('    def _live_leg_lots(self, leg: int) -> int:\n',
         '    def _live_leg_lots(self, cfg: dict, leg: int) -> int:\n'),
        ('            cfg   = load_strategy_config(self.strategy_id)\n            total = self._live_lots()   # BB_V1-only path (multiple targets)\n',
         '            total = self._live_lots(cfg)   # BB_V1-only path (multiple targets)\n'),
        ('        effective_mode = self._live_trade_mode()\n\n        now           = datetime.now().strftime("%H:%M")\n        live_cfg      = load_strategy_config(self.strategy_id)\n',
         '        # ── ONE_READ_MORE_20270102 ── (DEF-465) a new trade goes by ONE reading, from its mode to its lots. None = the file cannot be read: no\n        # trade, it uses up none of the day\'s trades, and settings_to_trade() says it. An exit goes on as before, whatever the file does.\n        cfg = None\n        if str(signal.action).startswith("ENTER"):\n            cfg = settings_to_trade(self.strategy_id, f"BANKNIFTY {signal.action[-2:]}")\n            if cfg is None:\n                return\n        effective_mode = self._live_trade_mode(cfg)\n\n        now           = datetime.now().strftime("%H:%M")\n        live_cfg      = cfg or load_strategy_config(self.strategy_id)\n'),
        ('            if not self._enter("CE", effective_mode=effective_mode):\n',
         '            if not self._enter("CE", effective_mode=effective_mode, cfg=cfg):\n'),
        ('            if not self._enter("PE", effective_mode=effective_mode):\n',
         '            if not self._enter("PE", effective_mode=effective_mode, cfg=cfg):\n'),
        ('    def _enter(self, side: str, effective_mode: str) -> bool:\n',
         '    def _enter(self, side: str, effective_mode: str, cfg: dict | None = None) -> bool:\n'),
        ('        """\n        write_audit_log(\n',
         '        """\n        cfg = cfg or settings_to_trade(self.strategy_id, f"BANKNIFTY {side}")      # ── ONE_READ_MORE_20270102 ──\n        if cfg is None:\n            return False\n        write_audit_log(\n'),
        ('        live_max_premium   = self._live_max_premium()\n        multiple_targets   = self._live_multiple_targets()\n        total_lots         = self._live_lots(side)   # BB_LOTS_FIX: side-aware\n        live_sl_pct        = self._live_sl_pct()\n',
         '        live_max_premium   = self._live_max_premium(cfg)\n        multiple_targets   = self._live_multiple_targets(cfg)\n        total_lots         = self._live_lots(cfg, side)   # BB_LOTS_FIX: side-aware\n        live_sl_pct        = self._live_sl_pct(cfg)\n'),
        ('            tp1_pct    = self._live_tp1_pct()\n            tp2_pct    = self._live_tp2_pct()\n            leg1_lots  = self._live_leg_lots(1)\n            leg2_lots  = self._live_leg_lots(2)\n',
         '            tp1_pct    = self._live_tp1_pct(cfg)\n            tp2_pct    = self._live_tp2_pct(cfg)\n            leg1_lots  = self._live_leg_lots(cfg, 1)\n            leg2_lots  = self._live_leg_lots(cfg, 2)\n'),
        ('            tp1_pct   = self._live_tp_pct()\n',
         '            tp1_pct   = self._live_tp_pct(cfg)\n'),
        ('                candle_ts=int(datetime.now().timestamp()),\n            )\n',
         '                candle_ts=int(datetime.now().timestamp()),\n                cfg=cfg,\n            )\n'),
    ],
    'backend/app/engine/brk/brk_engine.py': [
        ('from app.config.strategy_loader import load_strategy_config\n',
         'from app.config.strategy_loader import load_strategy_config_ex\nfrom app.risk.unread_settings import left_out   # ── ONE_READ_MORE_20270102 ──\n'),
        ('class BrkEngine:\n    def __init__(self, manager: BrkManager, broker_manager):\n',
         'class BrkEngine:\n    # ── ONE_READ_MORE_20270102 ── (DEF-471) the settings cannot be read when the day is to be set up\n    _unset = False                         # the day waits for them\n    _sell_only = False                     # a trade was open: the day is set up on the built-in ones, for its sale only\n    _unread_since = 0\n\n    def __init__(self, manager: BrkManager, broker_manager):\n'),
        ('        if day == self._day:\n            return\n        self._day = day\n        cfg = load_strategy_config(STRATEGY_ID) or {}\n',
         '        if day == self._day and not (self._sell_only and self.gm.pos is None):\n            return\n        cfg, unread = self._read()\n        self._unset = unread and self._day_waits(now)\n        if self._unset:\n            return\n        self._sell_only, self._unread_since = unread, 0\n        self._day = day\n'),
        ('                        f"(dte_lot_mult)", "info")\n        # RESTART FAIL-CLOSED: windows already elapsed take no late entries.\n',
         '                        f"(dte_lot_mult)", "info")\n        if unread:                                             # ── ONE_READ_MORE_20270102 ──\n            for sess in filter(None, (self.core.s1, self.core.s2)):\n                sess.done = True\n                self._selected[sess.spec.tag] = True\n        # RESTART FAIL-CLOSED: windows already elapsed take no late entries.\n'),
        ('                        f"resumed_pos={bool(self.gm.pos)}")\n\n',
         '                        f"resumed_pos={bool(self.gm.pos)}")\n\n    def _read(self) -> tuple:\n        """-> (the settings, could they NOT be read? Then they are the built-in ones)."""\n        try:\n            cfg, unread = load_strategy_config_ex(STRATEGY_ID)\n            return cfg or {}, bool(unread)\n        except Exception:                                      # what stands in the file is no settings\n            return {}, True\n\n    def _day_waits(self, now: datetime) -> bool:\n        """── ONE_READ_MORE_20270102 ── (DEF-471) The settings cannot be read. True = the day is not set up yet, and they are asked for again in some seconds.\n        WHY: a day on the built-in settings has other times and another premium than the user\'s. False = a trade of today is open, and it has lasted ten\n        seconds: the day is set up to sell it (its stop and target stand in its row). Nothing is bought then; when the trade is sold, the day is set up\n        anew with the user\'s settings."""\n        if self.gm.pos is None:                                # (the app was started again: is there a trade?)\n            self.gm.day_results = {}\n            self.gm.resume_from_db()\n        pos, t = self.gm.pos, int(now.timestamp())\n        left_out(STRATEGY_ID, was=pos.mode if pos else None)\n        self._unread_since = self._unread_since or t\n        return pos is None or t - self._unread_since < 10\n\n'),
        ('                self._roll_day(now)\n                m = minute_of_day(int(now.timestamp()))\n',
         '                self._roll_day(now)\n                if self._unset:                                # ── ONE_READ_MORE_20270102 ──\n                    self._tick_exits(now)\n                    beat(STRATEGY_ID, None)\n                    time.sleep(IDLE_POLL_S)\n                    continue\n                m = minute_of_day(int(now.timestamp()))\n'),
    ],
    'backend/app/engine/brk/brk_manager.py': [
        ('\n    def _close_row(self, pos: BrkPosition, px: float, reason: str) -> None:\n',
         '\n    _sold: Dict[str, float] = {}                               # ── ONE_READ_MORE_20270102 ── row -> result of what this run has sold\n\n    def _close_row(self, pos: BrkPosition, px: float, reason: str) -> None:\n'),
        ('        self.day_results[pos.tag] = self.day_results.get(pos.tag, 0.0) + net\n        write_audit_log(f"[BRK][EXIT][{pos.mode}] {pos.tag} {pos.symbol} "\n',
         '        self.day_results[pos.tag] = self.day_results.get(pos.tag, 0.0) + net\n        self._sold = {**self._sold, pos.row_id: net}           # ── ONE_READ_MORE_20270102 ──\n        write_audit_log(f"[BRK][EXIT][{pos.mode}] {pos.tag} {pos.symbol} "\n'),
        ('            if d["state"] == "OPEN":\n                if self.pos is not None:\n',
         '            if d["state"] == "OPEN":\n                if self.pos is not None and self.pos.row_id == d["paper_trade_id"]:\n                    continue                                   # ── ONE_READ_MORE_20270102 ── (asked a second time)\n                if d["paper_trade_id"] in self._sold:          # sold, only its row could not be closed: not an open trade, and its result counts\n                    self.day_results[tag] = self.day_results.get(tag, 0.0) + self._sold[d["paper_trade_id"]]\n                    continue\n                if self.pos is not None:\n'),
    ],
    'backend/app/engine/emc/ember_engine.py': [
        ('import json\nimport threading\n',
         'import json\nimport os\nimport threading\n'),
        ("        self.size: Optional[dict] = None                   # the lots of the next buy, units a lot, and what made them (dte_lots)\n        self.fixed = False                                 # written down: today's index does not change any more\n",
         "        self.size: Optional[dict] = None                   # the lots of the next buy, units a lot, and what made them (dte_lots)\n        self._note_since, self._note_lost = None, False    # ── ONE_READ_MORE_20270102 ── since when today's note cannot be read; the day was set up without it\n        self.fixed = False                                 # written down: today's index does not change any more\n"),
        ('            return\n        if not self.saved:\n',
         '            return\n        note = self._day_note()\n        if note is None:                                   # ── ONE_READ_MORE_20270102 ── (DEF-473)\n            self._note_since = self._note_since or now_i\n            nothing = self.gm.late is None and (self.gm.pos is None or self.gm.pos.carried)      # (to be sold today: as day_waits())\n            if nothing or now_i - self._note_since < 10:\n                self.boot_at = now_i - BOOT_RETRY_S + 5\n                return nothing and self._blind(minute_of_day(now_i), "MODE_DEGRADED", "the app cannot read what it wrote down about today", "CFG_REFUSED")\n        self._note_lost = note is None                     # (a trade of today is open: the day\'s rules have to sell it)\n        if not self.saved:\n'),
        ('        self._choose(now_i, listed)\n        if unread and self.ready and not str(self.refused or "").startswith("DAY_REFUSED"):      # ── ONE_READ_20270101 ── (a day that is given up stays that, also after the next start)\n            self._refuse("CFG_REFUSED", "its settings could not be read when the app started. The open trade is sold by its rules, nothing new is bought. Start the app again to change that", "critical")\n',
         '        self._choose(now_i, listed, note or {})\n        if (unread or self._note_lost) and self.ready and not str(self.refused or "").startswith("DAY_REFUSED"):      # ── ONE_READ_20270101 ── (a day that is given up stays that, also after the next start)\n            self._refuse("CFG_REFUSED", f"its {\'settings\' if unread else \'notes of today\'} could not be read when the app started. The open trade is sold by its rules, nothing new is bought. Start the app again to change that", "critical")\n'),
        ('    def _choose(self, now_i: int, listed: dict) -> None:\n        """Which index is it today? Whatever is missing is waited for until 09:14; what was fixed today before a restart stays."""\n        at, note, p = minute_of_day(now_i), self._day_note(), self.gm.pos\n',
         '    def _choose(self, now_i: int, listed: dict, note: dict) -> None:\n        """Which index is it today? Whatever is missing is waited for until 09:14; what was fixed today before a restart stays."""\n        at, p = minute_of_day(now_i), self.gm.pos\n'),
        ('    def _day_note(self) -> dict:\n        try:\n            d = json.loads(self.gm._note_file("day").read_text())\n            return d if d["day"] == self.day.isoformat() and d["index"] in INDEXES else {}\n        except Exception:\n            return {}\n',
         '    def _day_note(self) -> Optional[dict]:\n        """{} = there is none of today. ── ONE_READ_MORE_20270102 ── (DEF-473) None = there is one, and it cannot be read. WAS: that counted as none, so a day\n        that had been given up traded again after a restart, and the index was chosen anew."""\n        f = self.gm._note_file("day")\n        try:\n            d = json.loads(f.read_text())\n            return d if d["day"] == self.day.isoformat() and d["index"] in INDEXES else {}\n        except FileNotFoundError:\n            return {}\n        except Exception as e:\n            write_audit_log(f"[EMC][NOTE] today\'s index could not be read: {e!r}")\n            try:\n                return {} if f.stat().st_mtime < self.ds else None      # (one of an earlier day says nothing about today)\n            except OSError:\n                return None\n'),
        ('            f.write_text(json.dumps({"day": self.day.isoformat(), "index": self.ix, "why": self.why, "stopped": stopped}))\n',
         '            if self._note_lost and not stopped:            # ── ONE_READ_MORE_20270102 ── (what stands there may say that the day is given up)\n                return\n            tmp = f.with_suffix(".tmp")                    # (never half a note)\n            tmp.write_text(json.dumps({"day": self.day.isoformat(), "index": self.ix, "why": self.why, "stopped": stopped}))\n            os.replace(tmp, f)\n'),
    ],
    'backend/app/engine/ha_options/ha_tick_engine.py': [
        ('from app.config.strategy_loader import load_strategy_config\nfrom app.config.global_loader import load_global_config\n',
         'from app.config.strategy_loader import load_strategy_config\nfrom app.risk.unread_settings import settings_to_trade   # ── ONE_READ_MORE_20270102 ──\nfrom app.config.global_loader import load_global_config\n'),
        ('            return\n\n        # Re-check session: if the window crossed session end / EOD fired, the\n        # eod hook normally clears us, but guard here too — cancel, no entry.\n        try:\n            cfg = load_strategy_config(self.STRATEGY_ID)\n            s_start = cfg.get("session", {}).get("primary", {}).get("start", "09:15")\n            s_end = cfg.get("session", {}).get("primary", {}).get("end", "15:20")\n            now_str = datetime.now().strftime("%H:%M")\n            if now_str < s_start or now_str >= s_end:\n                write_audit_log(\n                    f"[HA][ARB_CANCEL_EOD] bucket={bucket_ts} — window resolved "\n                    f"outside session ({now_str}); no entry"\n                )\n                self._trade_manager.clear_pending()\n                return\n        except Exception:\n            pass\n\n        # Elect: highest entry premium, symbol-string tie-break (== backtest).\n        winner = max(candidates, key=lambda c: (c["entry_ltp"], c["symbol"]))\n',
         '            return\n\n        # Elect: highest entry premium, symbol-string tie-break (== backtest).\n        winner = max(candidates, key=lambda c: (c["entry_ltp"], c["symbol"]))\n'),
        ('        symbol = winner["symbol"]\n\n',
         '        symbol = winner["symbol"]\n\n        # ── ONE_READ_MORE_20270102 ── (DEF-465) the trade goes by ONE reading: session, side, mode, size, target. None = the file cannot be read: no\n        # trade, it uses up none of the day\'s trades, and settings_to_trade() says it. (The session again: the window may have crossed its end.)\n        cfg = settings_to_trade(self.STRATEGY_ID, symbol)\n        if cfg is None:\n            self._trade_manager.clear_pending()\n            return\n        primary = (cfg.get("session") or {}).get("primary") or {}\n        now_str = datetime.now().strftime("%H:%M")\n        if not primary.get("start", "09:15") <= now_str < primary.get("end", "15:20"):\n            write_audit_log(\n                f"[HA][ARB_CANCEL_EOD] bucket={bucket_ts} — window resolved "\n                f"outside session ({now_str}); no entry"\n            )\n            self._trade_manager.clear_pending()\n            return\n        if cfg.get("trade_side_mode", "BOTH") not in ("BOTH", side):\n            write_audit_log(f"[HA][ARB_CANCEL] {symbol} side={side} — side switched off; no entry")\n            self._trade_manager.clear_pending()\n            return\n\n'),
        ('            sl_price=winner["sl"],\n        )\n',
         '            sl_price=winner["sl"],\n            cfg=cfg,\n        )\n'),
    ],
    'backend/app/engine/ha_options/ha_trade_manager.py': [
        ('from app.marketdata.ltp_store import LTPStore\nfrom app.config.strategy_loader import (\n    load_strategy_config,\n',
         'from app.risk.unread_settings import mode_to_trade, settings_to_trade   # ── ONE_READ_MORE_20270102 ──\nfrom app.marketdata.ltp_store import LTPStore\nfrom app.config.strategy_loader import (\n'),
        ('        self._last_effective_mode: Optional[str] = None\n\n        # ── DEGRADED_HOLD BEGIN ───────────────────────────────────\n        # True when the most recent _mode() call hit a degraded config read\n        # (file present but unreadable this instant — e.g. fd exhaustion).\n        # enter() refuses new entries while this is set: a degraded read also\n        # means _rr()/_qty() would silently use DEFAULTS instead of the user\'s\n        # tuned values, so entering under a degraded read risks a wrong-size\n        # live order. Exits are unaffected (they use the SL/TP stored on the\n        # trade at entry time).\n        self._cfg_read_degraded: bool = False\n        # ── DEGRADED_HOLD END ─────────────────────────────────────\n\n        # ── GLOBAL_ARB_GATE BEGIN ─────────────────────────────────\n        # Single global "HA is occupied" authority for the one-trade-at-a-time\n',
         '        self._last_effective_mode: Optional[str] = None\n\n        # ── GLOBAL_ARB_GATE BEGIN ─────────────────────────────────\n        # Single global "HA is occupied" authority for the one-trade-at-a-time\n'),
        ('    def _mode(self) -> str:\n',
         '    def _mode(self, cfg: Optional[dict] = None) -> str:\n'),
        ('        startup mode if none was ever observed), fire NO transition notice, and\n        set self._cfg_read_degraded so enter() refuses new entries this cycle.\n',
         '        startup mode if none was ever observed) and fire NO transition notice.\n        A new trade does not come here with such a reading: enter() hands over\n        the one it goes by (cfg, ONE_READ_MORE_20270102).\n'),
        ('        cfg, degraded = load_strategy_config_ex(self.strategy_id)\n        self._cfg_read_degraded = degraded\n',
         '        given = cfg is not None\n        cfg, degraded = (cfg, False) if given else load_strategy_config_ex(self.strategy_id)\n'),
        ('                f"holding effective mode {held}; new entries refused this cycle."\n',
         '                f"holding effective mode {held}."\n'),
        ('        m = _xm.normalize(cfg.get("trade_execution_mode", self._startup_mode),\n                          default=self._startup_mode)          # ── FLEET_MODES_20260923 ──\n',
         '        m = mode_to_trade(cfg) if given else _xm.normalize(cfg.get("trade_execution_mode", self._startup_mode),\n                                                           default=self._startup_mode)          # ── FLEET_MODES_20260923 ──\n'),
        ('    def _rr(self) -> float:\n        try:\n            return float(\n                load_strategy_config(self.strategy_id).get(\n',
         '    def _rr(self, cfg: dict) -> float:\n        try:\n            return float(\n                cfg.get(\n'),
        ('    def _qty(self) -> int:\n        try:\n            cfg = load_strategy_config(self.strategy_id)\n',
         '    def _qty(self, cfg: dict) -> int:\n        try:\n'),
        ('    def _apply_target_override(self, entry_price: float, rr_tp: float) -> float:\n',
         '    def _apply_target_override(self, entry_price: float, rr_tp: float, cfg: dict) -> float:\n'),
        ('            override = load_strategy_config(self.strategy_id).get(\n                "target_override", {}\n            )\n',
         '            override = cfg.get("target_override", {})\n'),
        ('    def enter(self, symbol: str, side: str, entry_ltp: float, sl_price: float) -> bool:\n',
         '    def enter(self, symbol: str, side: str, entry_ltp: float, sl_price: float, cfg: Optional[dict] = None) -> bool:\n'),
        ('        mode = self._mode()\n\n        # ── DEGRADED_HOLD BEGIN ── entry refusal on a degraded config read ──\n        # If the config could not be read cleanly this instant, _rr()/_qty()/\n        # _apply_target_override below would silently use the DEFAULT config\n        # (e.g. lots=1) instead of the user\'s tuned values — a live order at\n        # the wrong size. Refuse the entry outright; the signal is consumed\n        # (matching every other entry-refusal path) and the fault is loud.\n        if self._cfg_read_degraded:\n            write_audit_log(\n                f"[HA][ENTRY_REFUSED_DEGRADED] {symbol} side={side} — config "\n                f"read degraded this cycle; entry refused (params would fall "\n                f"back to defaults). Fix the machine\'s I/O/fd issue."\n            )\n            record_alert(\n                code="RECONCILE_NEEDED",\n                message=(\n                    f"{symbol} ({side}): HA_V1 entry refused — strategy config "\n                    f"could not be read cleanly (I/O fault). No order placed."\n                ),\n                severity="warning",\n                strategy_id=self.strategy_id,\n                symbol=symbol,\n                mode=mode.lower(),\n            )\n            return False\n        # ── DEGRADED_HOLD END ─────────────────────────────────────\n',
         '        # ── ONE_READ_MORE_20270102 ── (DEF-465) mode, size and target from ONE reading (the engine hands over the one it has decided by). None = the\n        # file cannot be read: no trade, settings_to_trade() says it. WAS: the mode asked whether its own reading had failed, the lots did not.\n        cfg = cfg or settings_to_trade(self.strategy_id, symbol)\n        if cfg is None:\n            return False\n        mode = self._mode(cfg)\n'),
        ('        rr   = self._rr()\n        qty  = self._qty()\n',
         '        rr   = self._rr(cfg)\n        qty  = self._qty(cfg)\n'),
        ('        tp_price = self._apply_target_override(entry_ltp, rr_tp)\n',
         '        tp_price = self._apply_target_override(entry_ltp, rr_tp, cfg)\n'),
        ('            return self._enter_paper(symbol, side, entry_ltp, sl_price, tp_price)\n',
         '            return self._enter_paper(symbol, side, entry_ltp, sl_price, tp_price, cfg)\n'),
        ('        entry_ltp: float, sl_price: float, tp_price: float,\n',
         '        entry_ltp: float, sl_price: float, tp_price: float, cfg: dict,\n'),
        ('            candle_ts=int(datetime.now().timestamp()),\n        )\n',
         '            candle_ts=int(datetime.now().timestamp()),\n            cfg=cfg,\n        )\n'),
    ],
    'backend/app/engine/orb/orb_engine.py': [
        ('from app.services.still_working import beat   # ── STILL_WORKING_20261224 ──\nfrom app.engine.orb.orb_manager import OrbManager, STRATEGY_ID\n',
         'from app.services.still_working import beat   # ── STILL_WORKING_20261224 ──\nfrom app.risk.unread_settings import left_out   # ── ONE_READ_MORE_20270102 ──\nfrom app.engine.orb.orb_manager import OrbManager, STRATEGY_ID\n'),
        ('OPEN_POLL_S = 1.0\nSPOT_KEY = "NSE:NIFTY 50"\n',
         'OPEN_POLL_S = 1.0\nUNREAD_POLL_S = 5.0       # ── ONE_READ_MORE_20270102 ──\nSPOT_KEY = "NSE:NIFTY 50"\n'),
        ('class OrbEngine:\n    def __init__(self, manager: OrbManager, broker_manager):\n',
         'class OrbEngine:\n    # ── ONE_READ_MORE_20270102 ── (DEF-502) the settings cannot be read when the day is to be set up\n    _unset = False                         # the day waits for them\n    _sell_only = False                     # a trade was open: the day is set up on the built-in ones, for its sale only\n    _unread_since = 0\n\n    def __init__(self, manager: OrbManager, broker_manager):\n'),
        ('        if key == self._day_key:\n            return\n        self._day_key = key\n        self._spot_bar = None\n        cfg = dict(self.gm.cfg())\n',
         '        if key == self._day_key and not (self._sell_only and self.gm.pos is None):\n            return\n        cfg, unread = self.gm.read()\n        waited = self._unset\n        self._unset = unread and self._day_waits(now)\n        if self._unset:\n            return\n        self._sell_only, self._unread_since = unread, 0\n        self._day_key = key\n        self._spot_bar = None\n        cfg = dict(cfg)\n'),
        ('        if self.gm.pos is not None or _hm > SESSION_OPEN_MIN:\n',
         '        if self.gm.pos is not None or _hm > SESSION_OPEN_MIN or waited:\n'),
        ('            self._replay_if_pending(now)\n\n',
         '            self._replay_if_pending(now)\n\n    def _day_waits(self, now: datetime) -> bool:\n        """── ONE_READ_MORE_20270102 ── (DEF-502) The settings cannot be read. True = the day is not set up yet, and they are asked for again in some seconds.\n        WHY: a day on the built-in settings has another opening range and other limits than the user\'s. False = a trade is open, and it has lasted ten\n        seconds: the day is set up to sell it (its stop and target stand in its row). Nothing is bought then; when the trade is sold, the day is set up\n        anew with the user\'s settings."""\n        pos, t = self.gm.pos, int(now.timestamp())\n        left_out(STRATEGY_ID, was=pos.mode if pos else None)\n        self._unread_since = self._unread_since or t\n        return pos is None or t - self._unread_since < 10\n\n'),
        ('        self.gm.day_stats["signals"] += 1\n        cfg = self.gm.cfg()\n        prints = self._chain_snapshot()\n',
         '        if self._sell_only:                # ── ONE_READ_MORE_20270102 ──\n            self.gm.day.on_entry_abandoned()\n            return\n        self.gm.day_stats["signals"] += 1\n        prints = self._chain_snapshot()\n        trade = cfg, _ = self.gm.to_trade(f"NIFTY {side}")      # ── ONE_READ_MORE_20270102 ── the option and the order by one reading\n        if cfg is None:\n            self.gm.day.on_entry_abandoned()\n            return\n'),
        ('                           sig_ts=sig_ts)\n',
         '                           sig_ts=sig_ts, trade=trade)\n'),
        ('                self._roll_day(now)\n                if self._replay_if_pending(now):     # ── ORB_REPLAY_RETRY_20260911 ──\n',
         '                self._roll_day(now)\n                if self._unset:                      # ── ONE_READ_MORE_20270102 ──\n                    beat(STRATEGY_ID, prices_ok=None)\n                    time.sleep(UNREAD_POLL_S)\n                    continue\n                if self._replay_if_pending(now):     # ── ORB_REPLAY_RETRY_20260911 ──\n'),
    ],
    'backend/app/engine/orb/orb_manager.py': [
        ('    from app.config.strategy_loader import load_strategy_config\n',
         '    from app.config.strategy_loader import load_strategy_config, load_strategy_config_ex\n'),
        ('\n    def mode(self) -> str:\n',
         '\n    def read(self) -> tuple:\n        """── ONE_READ_MORE_20270102 ── -> (the settings, could they NOT be read? Then they are the built-in ones: fit to be shown, never to trade by)."""\n        if self.cfg_fn or load_strategy_config is None:\n            return self.cfg(), False\n        try:\n            cfg, unread = load_strategy_config_ex(STRATEGY_ID)\n            return cfg or {}, bool(unread)\n        except Exception:                                      # what stands in the file is no settings\n            from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS\n            return dict(DEFAULT_STRATEGY_CONFIGS[STRATEGY_ID]), True\n\n    def to_trade(self, what: str) -> tuple:\n        """── ONE_READ_MORE_20270102 ── (DEF-465) -> (the settings a new trade goes by, LIVE / PAPER / OFF), from one reading. (None, "") = they cannot be read,\n        also not in the next three seconds: no trade, and settings_to_trade() says it. WAS: three readings; when the one for the lots failed, a\n        real order had the built-in size."""\n        if self.cfg_fn:                                        # (tests)\n            return self.cfg(), self.mode()\n        from app.risk.unread_settings import mode_to_trade, settings_to_trade\n        cfg = settings_to_trade(STRATEGY_ID, what, tries=4, pause_s=1.0)\n        return cfg, "" if cfg is None else mode_to_trade(cfg)\n\n    def mode(self) -> str:\n'),
        ('    def _qty(self):\n        cfg = self.cfg()\n',
         '    def _qty(self, cfg: dict):\n'),
        ('                   ltp: float, entry_spot: float, sig_ts: int) -> bool:\n',
         '                   ltp: float, entry_spot: float, sig_ts: int,\n                   trade: Optional[tuple] = None) -> bool:\n        """trade = what to_trade() gave the engine, so that the option was chosen by the same reading; None = it is read here."""\n'),
        ('        mode = self.mode()\n',
         '        cfg, mode = trade or self.to_trade(symbol)             # ── ONE_READ_MORE_20270102 ──\n        if cfg is None:\n            self.day.on_entry_abandoned()\n            return False\n'),
        ('        lots, lot_size, qty = self._qty()\n',
         '        lots, lot_size, qty = self._qty(cfg)\n'),
        ('                     f"+{float(self.cfg().get(\'target_value\') or 50):g}%")})\n',
         '                     f"+{float(cfg.get(\'target_value\') or 50):g}%")})\n'),
    ],
    'backend/app/engine/scalp_v3/scalp_v3_manager.py': [
        ('from app.risk import execution_modes as _xm   # ── FLEET_MODES_20260923 ──\n',
         'from app.risk.unread_settings import mode_to_trade, settings_to_trade   # ── ONE_READ_MORE_20270102 ──\n'),
        ('        return load_strategy_config(STRATEGY_ID)\n\n    def _mode(self) -> str:\n        return _xm.normalize(self._cfg().get("trade_execution_mode", "PAPER"))   # ── FLEET_MODES_20260923 ──\n\n    def _max_sl_points(self) -> float:\n        return float(self._cfg().get("max_sl_points", 20) or 20)\n',
         '        return load_strategy_config(STRATEGY_ID)\n\n    def _max_sl_points(self) -> float:\n        return float(self._cfg().get("max_sl_points", 20) or 20)\n'),
        ('    def _hedge_sl_points(self) -> float:\n',
         '    def _hedge_sl_points(self, cfg: Optional[dict] = None) -> float:\n'),
        ('        """\n        cfg = self._cfg()\n        return float(\n',
         '        """\n        cfg = cfg or self._cfg()\n        return float(\n'),
        ('    def _within_session(self) -> bool:\n        cfg = self._cfg()\n',
         '    def _within_session(self, cfg: dict) -> bool:\n'),
        ('            self._skip("GLOBAL_TRADE_OFF", signal_symbol, hedge_symbol)\n            return\n        if not self._within_session():\n            self._skip("OUTSIDE_SESSION", signal_symbol, hedge_symbol)\n            return\n\n        with self._entry_lock:\n',
         '            self._skip("GLOBAL_TRADE_OFF", signal_symbol, hedge_symbol)\n            return\n\n        with self._entry_lock:\n'),
        ('            cfg       = self._cfg()\n',
         '            # ── ONE_READ_MORE_20270102 ── (DEF-465) session, side, mode, size and stop of this trade from ONE reading. None = the file cannot be\n            # read: no trade, settings_to_trade() says it. WAS: four readings; when the one for the lots failed, a real order had the built-in 10 lots.\n            cfg = settings_to_trade(STRATEGY_ID, hedge_symbol)\n            if cfg is None:\n                self._skip("SETTINGS_UNREADABLE", signal_symbol, hedge_symbol)\n                return\n            if not self._within_session(cfg):\n                self._skip("OUTSIDE_SESSION", signal_symbol, hedge_symbol)\n                return\n            if str(cfg.get("trade_side_mode") or "BOTH").upper() not in ("BOTH", signal_side):\n                self._skip("SIDE_BLOCKED", signal_symbol, hedge_symbol)\n                return\n'),
        ('            max_sl    = self._hedge_sl_points()   # SCALP_V3_HEDGE_SL: hedge GTT distance (decoupled from signal max_sl)\n            _m        = self._mode()   # ── FLEET_MODES_20260923 ── OFF: no new entries; PAPER_LIVE: live branch\n',
         '            max_sl    = self._hedge_sl_points(cfg)   # SCALP_V3_HEDGE_SL: hedge GTT distance (decoupled from signal max_sl)\n            _m        = mode_to_trade(cfg)   # ── FLEET_MODES_20260923 ── OFF: no new entries; PAPER_LIVE: live branch\n'),
        ('            paper     = not _xm.wants_live(_m)\n',
         '            paper     = _m != "LIVE"\n'),
    ],
    'backend/app/engine/scalpv5/scalpv5_manager.py': [
        ('from app.risk import execution_modes as _xm   # ── FLEET_MODES_20260923 ──\n',
         'from app.risk.unread_settings import mode_to_trade, settings_to_trade   # ── ONE_READ_MORE_20270102 ──\n'),
        ('        return load_strategy_config(STRATEGY_ID)\n\n    def _mode(self) -> str:\n        return _xm.normalize(self._cfg().get("trade_execution_mode", "PAPER"))   # ── FLEET_MODES_20260923 ──\n\n    def _limits(self):\n        """(max_loss, max_profit) as positive magnitudes; 0 = disabled."""\n',
         '        return load_strategy_config(STRATEGY_ID)\n\n    def _limits(self):\n        """(max_loss, max_profit) as positive magnitudes; 0 = disabled."""\n'),
        ('    def _within_session(self) -> bool:\n        cfg = self._cfg()\n',
         '    def _within_session(self, cfg: dict) -> bool:\n'),
        ('            self._skip("GLOBAL_TRADE_OFF", symbol)\n            return\n        if not self._within_session():\n            self._skip("OUTSIDE_SESSION", symbol)\n            return\n        if is_v5_day_blocked():\n            self._skip("MTM_DAY_BLOCKED", symbol)\n',
         '            self._skip("GLOBAL_TRADE_OFF", symbol)\n            return\n        if is_v5_day_blocked():\n            self._skip("MTM_DAY_BLOCKED", symbol)\n'),
        ('            cfg          = self._cfg()\n',
         '            # ── ONE_READ_MORE_20270102 ── (DEF-465, DEF-503) session, side, mode, size, stop and target of this trade from ONE reading. None = the\n            # file cannot be read: no trade, settings_to_trade() says it. WAS: four readings; when the one for the lots failed, a real order had the\n            # built-in 10 lots, and when the candle\'s failed, the built-in stop.\n            cfg = settings_to_trade(STRATEGY_ID, symbol)\n            if cfg is None:\n                self._skip("SETTINGS_UNREADABLE", symbol)\n                return\n            if not self._within_session(cfg):\n                self._skip("OUTSIDE_SESSION", symbol)\n                return\n            if str(cfg.get("trade_side_mode") or "BOTH").upper() not in ("BOTH", side):\n                self._skip("SIDE_BLOCKED", symbol)\n                return\n            sl_points, tp_points = (float(cfg.get(k) or 0) for k in ("sl_points", "tp_points"))\n            sl_price     = entry_price - sl_points if sl_points > 0 else None      # (as scalpv5_engine.on_candle reckons them)\n            tp_price     = entry_price + tp_points if tp_points > 0 else None\n'),
        ('            _m           = self._mode()   # ── FLEET_MODES_20260923 ── OFF: no new entries; PAPER_LIVE: live branch\n',
         '            _m           = mode_to_trade(cfg)   # ── FLEET_MODES_20260923 ── OFF: no new entries; PAPER_LIVE: live branch\n'),
        ('            paper        = not _xm.wants_live(_m)\n',
         '            paper        = _m != "LIVE"\n'),
    ],
    'backend/app/trading/paper_trade_recorder.py': [
        ('from app.config.strategy_loader import load_strategy_config\n',
         'from app.risk.unread_settings import settings_to_trade   # ── ONE_READ_MORE_20270102 ──\n'),
        ('        trade_direction: str = "LONG",   # "LONG" | "SHORT"\n    ):\n',
         '        trade_direction: str = "LONG",   # "LONG" | "SHORT"\n        cfg: dict | None = None,         # ── ONE_READ_MORE_20270102 ── the settings this trade goes by; None = they are read here\n    ):\n'),
        ('        cfg = load_strategy_config(strategy_id)\n',
         '        cfg = cfg or settings_to_trade(strategy_id, symbol)\n        if cfg is None:                  # ── ONE_READ_MORE_20270102 ── (DEF-471) never the built-in lots; settings_to_trade() says it\n            return None\n'),
    ],
}

# Only where TD-455 is there as well: its check of the daily limits gets the one reading too, and its test of Bollinger and Harbor goes by that
WITH = ('backend/app/risk/strategy_max_loss_guard.py', 'SETTINGS_KEPT_20270102')
EXTRA = {
    'backend/app/engine/bb_options/bb_trade_manager.py': [
        ('        risk = evaluate_strategy_risk(self.strategy_id)\n',
         '        risk = evaluate_strategy_risk(self.strategy_id, cfg)   # ── ONE_READ_MORE_20270102 ── (the limits from the same reading)\n'),
    ],
    'backend/app/engine/ha_options/ha_trade_manager.py': [
        ('        risk_block = evaluate_strategy_risk(self.strategy_id)\n',
         '        risk_block = evaluate_strategy_risk(self.strategy_id, cfg)   # ── ONE_READ_MORE_20270102 ── (the limits from the same reading)\n'),
    ],
    'backend/app/risk/test_limits_unread.py': [
        ('            got[sid, real, bad is always, bad is never] = log[-1].split("reason=")[-1].split("] ")[-1] + ("" if not PHONE and said() in ([], SAID[LOSS]) else " + said")\n',
         '            # ── ONE_READ_MORE_20270102 ── the entry takes ONE reading, for the limits too: without it there is no attempt at all, and nothing in the log\n            got[sid, real, bad is always, bad is never] = (log[-1].split("reason=")[-1].split("] ")[-1] if log else UNREAD) + ("" if not PHONE and said() in ([], SAID[LOSS]) else " + said")\n'),
        ('        m.strategy_id, m._cfg_read_degraded = "HA_V1", False                     # (its own reading went well, the one of the limit is the next)\n        m._mode, m._rr, m._qty, m._apply_target_override = (lambda: "LIVE"), (lambda: 2.0), (lambda: 65), (lambda e, tp: tp)\n',
         '        m.strategy_id = "HA_V1"                                                  # ── ONE_READ_MORE_20270102 ── (one reading for mode, size and limits)\n        m._mode, m._rr, m._qty, m._apply_target_override = (lambda cfg: "LIVE"), (lambda cfg: 2.0), (lambda cfg: 65), (lambda e, tp, cfg: tp)\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/emc/test_ember_day_note.py': ('d2b34065278e6a05', False,
    ('c-oy<|8Cnj68_&$F~|H7si!D%VmCeC8i$~9b{Cg4dr6AJAqWK8qHS#?QYTV%jG{mvVxQq2tWR<?q$JC3lIG568k#?b!|$8<ILzLk4l7+APE&a(<R>WBW~t<HZx5z?_8??($cq9;7O516BA*=^p-n9EsVL)wuVbl<2#Ym*`}zlb`{OJAgR2jd_<C}B7GGXnPvWEK=p^b#'
     'N6n~rdv-7w4gxrvoF5EMj(xa&e}GG9#X%Ik8+`lvAN=*Mw}(DVXdhUWDeel1T1i+f)7cVInTSV74VaQAIAj$15&)M8m?bwfvg8^T=_et90}et}gmAkQfX9JUgEqW0A_2bOsoX52<Iu2Kic$nHt*osXmpA}Z0j1!{h`MkNbs3Hrp`&wE0<(+Uh!iYz-tTM3dHEm=s5x}N'
     'bC4o*f5pv8wL0J{^zxUh%SnLiK?<`{<%4ZcOZ6a1Y>H2a1}7&nP-P;@(4qtlYyTT(y)-XWY2bIQWYbo<Y3a4@%}bR-!Ob#Dr%?C*hF^O<91Uq8Or;j3@uC0`Ej=3a;&`5BB98sA6k27Ugy-YjQb?okj_-ZH*KC1ahBXZ6W!Ui&@rwy+KoYOu$Dcif>EC<=lK}=Ac*u_y'
     '#<I8zF3i(X8{Zx66%N#{o?c9@Z*Ky4e{uEx?*Sl3=hwdmaQn+gj5-s*Y$;|)mW@K(Pa_;EO9H55ihg|O<1+}jy>l-4f{4~Ixx9qeeYULkFqtl3Ov^(XgqO}_XsNgK^v+K|UfklGyNu`4go7EuInT7XhyU}lM`_|RabLSc>Ld-Kgj8T|<SNHV_*<{nn`K;U_<$2Vvo3@S'
     '9^dyzJu;Vwxm_3=@n}3PvUvb+IR3nOsAte8or68dU3BkRZbH);rBBIIE#T^AQkJUpj!<~mtx}kiat*3Lc_1`2bMZ^tV1Tx3g{evjx++BJQ8+j5G>+gYUcea9wP(x)W@qBnK+iIajunc{m`$rS8#x4su@Ez-lCwDW+Bv>YN2C^v$G{L<1_D`vXXp1mT-{Dy=H9b*{GL>?'
     '7MQ<}IK6fb&ov!^rGx#WN`*mSJU@WXERJVN8Wc+%$LMrDKMo*$L_vJC?%gn}q}+HeF?{%G3^gtAQ`<lFzxbZN6SpVFeMFO3pYtj+Yi};cJE2)K+YpXk&t<&^<y<D(t7p^}9FaANq;g@VIL;!3I%JX}StB`~t}#)RsWcvIB;1BG2{<YW-6q>N0&_cQo+cY8F|S89sIY;%'
     '%_}VuKh#B*qTLbm=>)GyXadG{+*q>E8+2|a=nhi_C<!Dn;;~4}HTgEGZ%w-Vbn9?){S}qHh@!uYjv_*Btz8yW(xjQSL{<anN26gB!aq|C-O5-q8be3UMBQFUx`gJ??~jH9y7Z>1S}e`?_~!@-df=#MxN$#Xt}&!WUKufNBhjP&<7UEO$b7=7YjhJ6w`C>jEdoM2fOvN+'
     'y91-M46z{|$9X6o#jG-_bSoD~;@A>LH2F@pDd6#_9tk-{M*w%6$f7%*W9d;}2KRQ;FnzR!>;>Slomz%=cWi9RkuD=QTUE#k!L}6Gss@Qjv&^#NDjOQHaY#DrYJs*Q;d6su4Vu>i^EBBIPqhvfA60?Uj4iZi3mvzGXKSS`&V4F5P^skt_gHO+?N(RXg}TCMU_nQ1Et+HS'
     '*!%OJu>?H-cr!Ue2<|+Vt5TxLn%5&s%gseYPQ-jfvyU^kR^HPj=G%=Kom|@#R8|EMFG?=Q1v>5F=0QzOE#c2|f;A=?wYuu0gX|GxO#w*RO?4+hsu1dt8%4cvrDM&`gTxrA5#0dph^~s}R;k75juFm<NZ36J0a?*RxyQ~<|J5FvVz8d?KOOg7DP@>`1B&hA$bTspnrUt0'
     'iCnk}%Sw87@s4>v_<qBqVZGssQv{8{$sAAC0dy4a2bQg!?cU)Ddx^hc&EHM|Z@?OKIn)I3CU;tDw}sp0^l{WAjjinMc>+6(QDHXgiCm|c4Zox3w9sy0(`G9_YN#+n?0pvC)h~sM?^c5BMcNGrJKT{Ynt-X|)qZxccBLnkP`xK)cqcAw{kkQ`n3XT!{+4ESGo;B5L?2Iq'
     'xsNJ@8Kto9q3?BC)ek8;L&J)#U(i4%=0t=}QHWB*HgSK)?E8-0TP!}XW;NK0n;4FDHJ_(=TZASrn2&*+YNM@gW5ZqW?#U4@GBx!WR@ZNsU&oa*Lyt;V0PKIZ1<?o?Jys9)e*oBUSnF2*=;=gy62B8##5aWmsTeifgI39Gjdw&gZy%o{oH|v>x|Wz#{j8-pp<Aj&vlVEY'
     '1L#!rtWsMH+ca%awQm$J_uCE^MfU5{Hy`nG$1bnVCh^(i=j+om66;Q!TfttHbX5Cj=Tlolw8HJopyj(hYP{D`j>eZAB_{_Y&oPjQu)sw&S@Jw)QFFlJ5x2N}d$1qCZV`zaG73-&(2g8n56?1U>hl-YU0Q4ICTXZL>AW;3EU{+ZJRP=j@5OM626g^LL$;aT4dMJDNlUMO'
     'LXWBJp|Hb1kJZC?Qw2R0+VtOMROzrXX)bJn1a$j%+`#OI19<m#5JiCxZ{X;=!`NT1Inj?2<k=*7hx6y`Gg1Ae{p-t$Z^UMePjpe*D%U2%TDOVN39@a?UMMUa(1v~SQEstdCksejo5*we+U7#@@P9>+)=!4>(_b$pXBdF+XCNHH-xWS9CL#6T*ymi`c0$NbFD~G>(;IvD'
     'cONYM@1{ohPQku7CVb-9s$(3}tA(Cq?g_HiB!<RwZyCS$UqB}B4F')),
    'backend/app/risk/test_one_read_more.py': ('52834cb9abaf1d50', False,
    ('c-q}v>2ljfw*Jqj=s|u6aA25=Xv=gs_evHWyGE8&679KDDisPOK@kxMFaT&;QK>2qG0!j$mM6Jq>25Sgkd_@!-6iG31kmW^^jW^MH1fk=o-On2*(ge$g~=zexGQF9(rNr4M#1<tOeW8Q#o}2O<+sm@FfaTx3H>Y#CjLClLT_;={`mc$;*Wp+4u8bi>A=4j93K1c&n^aj'
     'yV-uxY&F~JsXaV?y5HS@C5{Jgp6);Iy8Posi+^;RZS|w$h~ev}&>MF4wAp-q@W=1}YBmpGRxq#2aS$)W$BwIhK~G0%97oAbn2C=q5hN4w5js0t7FjfbdwAn*kd4x;Ct&^}k8YA67GW@+xni27b5YFTZjl8=cyqUxi*%KU8@R|tk<zm?!+z3?E*8N8E=Fm3>xxxW%tRo7'
     'BC*KBqJT-{Fvn>W!%I`KnnmN87|+r?Ot8@epNnY_#hy46Nw^X)=p+=gAg8XEd6>cY^K=rrFwNiazeT!mMG<5-VF6cRo=0gyOUff`#gocH5#=Jm)#0OJ78H0R52A@DhBFu)yPpJiI4eaMm?$=eJ4Z0L+c3la3$a|_ykP<O3aw-uBuQF`QAlg(;e#mSMaOBn0D{4c#5hjJ'
     'x7Zs$1|s6nS-N@}tYF}`XYU6tOc9n{tkUe3evh)0#!bRcxKZ3EQQM=<7K$Ms$&QU^zDP4zJN*?$BXuMHHI9m~qc87r^|P4CjnOym7Gd5XzL)?L6wy4C{poAi5cuyTjEjI9E`nkPqp5c1aM@_UARa#Oq6GG}u$#D>nT-!^-$%;&zT;(Kp2nX-+kv)Om=yU{``U3DYBsQ5'
     '57+C_dY1{UR<W7@z8Q)~{__J6{MVo-2KykC!q&UHLiVh3=PMBv$P3JsMRgP5tt>AbUij|m$u%4uzWy5s>EPtV6+eSqyW;#U{e=SViXl80TwJ;!DB<`PMKa7mGK(~xY|gyVIKL46a)W_>aT-kQp?7}ah;RDm2POvbUMbunxCx@9$Fh_!fqTSa2^0xL9Ob}a3D77Pi#QmE'
     'j=5Q3auX$?HyZirq5xUV@h6G7KM#@sl@#pS(b3~KtFHI#7XS76k~+K?e9ej<)w?<0i}&BF_gSDR13!ysY%b&NaPVDwU#I)q;rl<+dzy{#Ut_{&-;wUBcVoV1-;eG&noIvvNB=O#`Plg$y?^Sezbk!rzjE%4(@PL>(!<^*3>Al`!92_tAZm@D&xWq}a5(_Iaroi*-4GgH'
     'UAyw%Z<GENO85#UN`@z#piM;$5Kdkxvk69-SSe?9utI|i#(DzAlH0`TP2=?J>=dS>jD(E{$Q6KZ_Tj(qZ`1kese$DHOKoBUi2%UxgECUjM$0HJo`On3000)4(N3e$7{@`Li^IZJlX7|u?D;?G!8`=pI-whra0)xHvd3`_n)kQ<DfA@U;y+nfEVD%53U#l8&*7L`Se7*e'
     '{E(Mei3|uKk^+rP43x5o%;OX`QUuc?%nW2DTjGs*P~bC!G>!)yH+Xomk$!$RAEhzSI1c8cNdUx%r(jfjA{XBvgfBX+O7C&8sOh@ZY<kT<(K}fP5QpqGEWk3xIDNo!KCK*4fWEN^6MvEB5os@Y?h~F{o6(a1{(W-W6SzYSy>~pyXnAMLi4&#JhyrSI#jnMkv6~=69*8c$'
     'DciPA-hCWc+`?JkZ!2xVqgERzKrLYJF9(;G?}*Rutwk2Wy6&tV{LTTQ7Vyhzb$Xp9yk$Z6biI$)4-XB=%X&S)ZU~6rHCI5}p0LXcNA&x`F8kt6ob99rK$9l%ohd1Z;uT&721D}Vm;hWrzTcw(x6zA0|Ka??Mav^e^xi{6;orpRD2V-WnoOe`J#AboTa`3{<qflC_^{EV'
     '?kLKAbP=M&*K+&b16GfwchWWi;>+$3&?JoKC2=NlgO83p4MO`kNAvQqz~|woAYQ^vUwJS-0y1j-e)~f?PKBK$7(!fw#FLOvLV5;^KuC7mnhuVgg=64jKZpU}$`RLYfdN~;1yE)E*7|HnwU<142>5Uad;pJc9U6F*0U+~(<s>S6(7i|u<CVt8j;BQm3>|w}eb^b}c30n4'
     'J4+OYHn3~(6x6;yLZ1edSJ~!G5a%KG&!FDyT`d9^P!X~7!}Gy~C8DXgy|M^lTGt|keuM?c8rB83XW`@~^g+g~YvVePEp!HOPI9>J_ZhAnD35)R<8df2i-o#`anCORMCDR5VMmf_M|XZzmT3}98hA&})p+B}(=}(6rAv6SHn+B8JSb<04`8OqX5TWbq>{vm;CBP5K=r7n'
     '+o?wSm578xpJk)>40t@B#d}k4E0x_qeXTH<Emg%FxwGR@NaJHi_vI(y%J=P!C#<RGUI;dLS)|}W&plQpK5{Hwf>{f*PvL|vNQ-52vNt}u-(X|=WWsHrtM-At6L=f%&|bQwT*}GwsKgJ<phP&EBP!B7_pQ^{Xi?-%vOxWozDCCBTV@NMH|=M?)g@b_+Q$9XbMr>A=(jrN'
     'jd74nz>h9+7@@JnBui0JlRL+u<?Ly0ZFR|0gXc_M06D0g5SbX{tZrbpvVmQ>P2G(RTz~SvU<2jWRrbu-EWJyW?P)UcrCjz8_VH3lBcVq1g0VAB#n0vkV4#(KnFSMyI)q^KG?K-**B7>dVd!Oa!#kiTq%3L`$iaGg<Toe{fOnk7!#HWQ!_QGs-?uWL-vknYCOB`})0)0*'
     'gc$&XEa$6xXKo#-04XjT?C2OVX5Si|4hI)L?6SecU|f%mhR7R|RrwW#6BWl<Z$6+!?!fl9;NN!FqhG`xohD!^_;dfD*c=uUj)Bdg|I<sGullBHwyh&#HtNBVT6rFP2F42K(Q@vmpTZ2ImaL!K?KbOX+xq*(+3C+T6MT~ggf*ND&o2uM3N9Cjm~1)UZo5hCs2SkRBIGGW'
     'QXcvwH)`78iv;7DPwkXPo7;5h3i%iCpY5m@eC10>Twh({@!;?n=Ag$%k+1R-LBMc21@c6n*dVQ$t-*i28(MB{OFfGjiyo^;8&)UxoBwiA@N(RK3xEC+(p_KPB*%|Cq9C0&j>90czcI8{39>0%2_9e$l<XM}AbQ`Wujojwosk=>G^_%^Zx7Enz%z`-w*!toC_TI7Ij;wr'
     'L5FfTS<B)rCLkk#`n#+nb653%@H?X`ZNVrU)UVOQn|JcCz`s~m68EUt;TA(n9E1F;(Q=GVW08ZS0Xo@2%^4v#<Bh9(1wz2dV(o1qSKuXINpn&xte%ogKvZz?l7EB3oRG7LuUHS)4_XJnT&j^XhW2j{O}$_cef^OZd*yUQY{baHTP}P~aKH`F;Dul1Vi?PMd+2{e&r>NK'
     '!*ux>IL$#EV?KbpNQ=!Im^;yTp~tp&K#`c|UD*wBwIcYs3!r2Z6|x`0#0&|QezlZ8q%fL8w1MOy_b_r4+gm(r)f5mb2ANQ+tG!o>1NJ^bs=>C{EhPx4%-EP<qY681*2`M2z|zx|KM8MeSI~daW6eEG1Ci286A3wj5pWi)e9~8Rs5oGjer^Hd>bFo>D@q(yJAk%DTJ+o9'
     'CUYENgK*w&9hB-hr0EZE`YfOJocCBu!gv;dMxKX7fP#>t(+%jp$d+>$+Q-OX$>xMvki{Pa`r$eG;nr#EMU$VOw%Yj1d8l@tC&410rA5WFmv2F5FIYz8%RLT)Jk)0nG-yFG0iSi7m^cJW<BC<fj3=T9ZdE#sQYUgEKuM{ic_}Tlqpi|DN#ry47HO_xWCSx{nZ};rf@!}n'
     'JoEbS<Q#*L(YUZ>%%Lx1Hm;EBERwzs0X(Pi_rrf+y!BpuuYZ211}r%l^orxGfk1IkIatg;27;U|ie1i^c_Ak0D|idFQ;uQ8Ik4+0hzbrh(gOXD9Sh?{(us0;x%3F+Y#Ag)RNVFNEl>rhDgoeIN-MzS^X`L2`~YOrC_#{l{^gYxR`4?5+Lo?g3t`T|0qn~)HBv6Cao=$('
     '^XnS(>we4pjG0L(;wzfh&UvzSCpW2Xx|PRj)<;LEaAC?y6iUD-pE+_7IA!#h#%L`0Cr%aMT&vCVgrA*#(8MKp>jPZVxob88eHq)UEav(8gr7_D;(Yhl=iA;f-?pBwG0%nk+4&!tGTStmGNYPr;Ry`gfuUFh*~BLkflJ}i0F95KhcF37fTCn{68d4*A+7eX&OMqTS}%6;'
     '3qMwiIlE8{qfFBpd#I`RvCu<d_<59|2Wi|0KKEN+=4h?LYo=E|gSkC4P7mJ?NST?6!csLOXbubkRrkAiUx|Qa7L%w4?X?GOe4uvJ;&cn%(sZ#@k%jf30tT$<$(dsOGYXWw6-iGy>`$IxDTB20XwN>AJzGzE8PWXD3ZnBXm^@z_1$(`J@&xt#6+F4VYF(>=q=!~MYF^8Z'
     'WC{S2-8j0#*?KRjEGM^%u`yQ~*7iX=OmBb(06DpwQFm|=IEWV&;XJpE=_di!Q^Y9{Hb-MjJ4kZ@pU!Kx&=-U&ipojyvg_wPZ|P2M(!v!9ylqmMIjT%*P<a7N*hU7MTK70INENmM!;35nK*Ov-;qo5Smg$llF0+wUIZ;xZp`!u`aG~k~>A);Eh&}p5CF(7~D=uF`L$9kM'
     'Y+js^ompimf!3>QeG937ixbHLAfydQ;)OwD)dJxB9kCN44RD5=Yi%?s{aRA$a8lHR!G7wCNc;ppex!b#jh@hGWAsX<vGV2I9(sR2d^a2%!v@@z%cW_-Rkyj(2W&pl=`Vd@UtQxBbw>M-gd-Sj>$)ct5W2-fi@$2V!ZN8eo`4^VUD;PQ*Q8k33F(!VQ|;Zxj4}Y$UTsv7'
     'c0eP1^gCb)F4K-AhGybw63{&?fN`7}er#><V~<P6s47Zv4~EEqLFX9PrrHz%a4Jp4z>!?@6`HIYnH6PJ1I7s)FlBeSz+#>r7GP0hD#hZ;7ea_~%Oty2(%&-a%|k}I$P6pM2nl0;6CYV?WV5JpZU)_2F0nUJ(B;3bdYx<M3$n~gzigGFTPH<`r(VjCZbZ7zukXraX0($v'
     '`_iuL3%%Bpl>xP?!65T`$sAnFa1()E+<{AYH^#6*RMO7X4JAPp$*>*?)&~p16@n<xmNQ3Vs#G&H=X)GtUZp#T3|xLiF&%>kQ7d4ls1!<iRD;KgKvhww*Ar)N-dHqXRUK%Ob}A%=*7tiQ`_@oy52X^i0~ukt+}nE~#+8gJwWXph@?xo4Ysgfg3kzh)Ezl28dNQeH7@w^P'
     '7)ZDJ^yqB(mhNvd(7v(S9u-%DUwE#$^#oNv3z2DdUcuE0ei2PT$ACi==2B>|3@s`!Hq38TrFNr=688dDRk1U)Kq)jp3B77b32DdKi`F2@1Wp?I7#y+FYHYZj=bL8Ps+9b`z!8CRB^Utu0a%M+%^4^$kUn?~YgeaSe<S@#ETqK}6RKHU-psf%m6HovkpftXBdq6T5v!=e'
     '4d$tsVtC{{Zpq5^-clsde7RO6(dsp^Na7o)V%7mw5y)4ss<QQrhc*5+_S%4$o49~ojw;x6DwQWDT4k}T<R&P>O*x6(wAinqg~16RXjE)-gR+xqTM2em7DLx4o2oiN+l@70hF*c`6A^V7UWTBgaWZHtaZU}IBP6eJkc#ke(i%;J!p2NxC3P*!FkFxE7MXff$XW)t&M!RD'
     'J`}6Hpc0HQQ?(cr)U%C{ZQmSxOP+97a<J8ER<eT!bZKU6rDm8!Stv77mv7H5hL*D>O|}MnE0DIy@v}8lTgPxaC|mMzg!q<G-Q&qk^<K!tByEDX(=C0dh5>7(X~t+Vyy7TedM#781V>9?tU&3S_bW+!AY(mbrk$-|*Te?(-Pd8>D%LfCF0FI}+13gx84c-ew@@4<n5v$q'
     'AR)|UJ!O$gLx-peq<1R}epQNd72IwhuFaznr(`iJG2B*@2CspsD62on<1F9(Pu&5Hwc{E8uAyZj{WT`P%7RYXgmfVb=`iKhqf-HK7%uV>v+=19sb#5PQ`aQ=ew0Lo@2iqTuI?*-Gx&@4m(I1|-@k3Eo_(U<jgo2Fhc57UwU<D36OxL!e{k1IBx&YqE*o<YKlaN*9kvWV'
     '_j9M(EH9u7$LO<=U7F?*{ZF(qz)V*wzQo^hmK4w6A^+MJtLv(;$wuBHUD()(V^@?$`J!Cvq~>)Xfahn+B;nK+mt|2iSvP1@81!V99zFsp&litQ_12U~tm-@ewj6?4#GvR6tCBmo1eFZ#(i0Hiq}bR_AdKj%rDY*i$J(=Wnf2*C0`c=GSr(zZfe|s@^nTM>XDrG=)$}#f'
     'oy_&yFcmRPXxD9gj=bjL9pC_->qBGLZs|N-wE>DEGM<#xf52Xa8K{ejyh`<PryiorVI2Y;5F_cO{K`#Oki(BgnVkF-+Ezt(k)>k*k&@P<ATtPDO%3Y7$mRuWy;>V3#bCiM-~D`gc%so0^zOk9vPs`eNv^ZhSJc^T)?&-*YUncyrxeTRmnq+yWsprcGdj)E-vHpqVi1{x'
     '%|=*w1$I?xqbE<s)0_H8?PFrJDw=7a=(^xJkMd1vUsor48I^0UQ6&d}#<r$nT{Z}6vDoO{rGzkJWJ<or$Kmi7h`%3E2p9W>KX^x_I<c7cHpHn|sMw!2TkywHPcda&DZlTjL@1-!Aj?ZO2!Lg%`~gjcg%R5y4b9C0nfD{CQNlVmglj4pZOx*a8Q);w1SoEW*ZVJ3O+=jL'
     'VfhNDl%q1R8YP8okHk|EI9`z!Sfj|M0@UWSXP6Fx*|ePNEer^2y^V@W&GDr@1FEGUHqaR?DNs3q0uPwtV!_q{-y;!hymTt@dDt!_x8zX-Ntpbx(_6`XDvU3O%flilip=Jdch)GFl&F^+MsSmE*UJukVj1pl6b40JLU7!8yj7`Ta#;)HetO$S&g=18N@wVYl5JhZh^2(t'
     'FENeIu^KuNC3m&cREwAEWC^tuTcUlScVFy6qt7W-BNx|0*AV>iR(I!tS5mGr2QN>_+MrN5zYh&jE9sbEc^(HAjC!4z2iBssCBQ1unRv!>Ll?Ue0;dZ?sv&x;so+DiW!x33yf6fU2-Xa@TF@3IBwf}h$HIvKTwj}%fuRK)j?{iZgVTytg#o=0hlwryS*Hx*<6YWjNBk8*'
     'G#yb63w00L-J@OsSf(aIJ!0(Ft#s)!w@^@ceP6p2yyG3ll0U~SS%ICO9ozl_xBZXb{{`fO4OY9$X&PjJ7rjnXq)BDF)q&`>XfHIBEXjK%FO1V+^C(C2g3+pJNWm&2Opn}v6qan4;*b4(9B(yCDLF(W@<8)nSqA@e@ngqKlTiMI8e==uZ&V-2+H>t`i~y~#w4IJka06u!'
     ')m^Gd0<d$Zs-)D$)y&FWn}S;%)U6KTe7oEm68`)#TWv~oDb8|J%k&Ajh#@HYFB5({bv7eC)RXiT{vA5bkOk;v|NF{9x3`b7pb%t~l;um3+2zS-zChNMY|bnUOr3JYCo&y8C8m3&L)tQiod+xCRe`6s982@q7Ea<QzT|FKak8@}4;xJVrEWJFw87?^zz+(A%D1(es3hcP'
     'ANY(3>iF%O+-h=>^tN5*;x3Kr&Lu*<NLO}-fNIjWD&aS-cGy{||G8hD*y~f6NC8V3eU}j=U8}eMvZhu~bq8-E=ou5z1E>ku=Xp~<O<{tS%DrEgDc4HhRf;CDgbxo>9&|zRfFldtd6IR&neB8q0M)`W^0JB#-+NF<3O#51AOYpvnNe{wI>0$x%*_P}SbTsOZlVtcOPuoF'
     'qx(CK2l0D4(p65;6}Nb9%(k#vTNX-NO1yRz6skF?K3f!<yMOqyd^6hsmTd2m;sX=Nkh!Yx>js<dOttmYvD`4x<#(HwP{q}w!Y!?0SrLJsi{KrK_)PT((=Y`!wYX#&-uCINW@((XUuG0JuF14rZRttob=P|EBo9kPp*WkXPeBcs6HqGp(e;?y_W(3$pfV4nD}h@n*fLt)'
     '<th{@LyDM0P+F>FS{)uX8DOW4ds(V*+#dW|MpZ_ny4tT~|52N7gSV9Nuo#W8Fc|nwSD~J&Y73y)GRd(3Mz(gjk*l9LYnF`6(k7$tHy^pqiWT4F%>cisvyqsW^`|nqqrSP51KI`E@l_VT%DVC<Ep)fpsq($DE~w^;@N>cGwySGgX0nW9_<PU#Z0#B0gKx4d|L?5J<19>#'
     '3DIxcL+|p$yBuB|4hKK~!#{p^A)cwKGVd4C>hfeUZj6opF|v?`V78qvWG4?OJ1G%p9?WIp@gBQ;pwvCZ<?z!o;G9kJ5@8Yiuh)~68t~oPv*xi<nbHN|P1&Ll8;#dzCs;>mna6&kiR2XK55ak7eRS4L2I?%JPX8gla9ZakOP34mj9=x5CZEM31Ix{Io=|_8%f~tjt8oOp'
     '44S%<+Qh?u2v&cMd-xx9>Mgrni`W6v=YKwMcXaW$YT)j1<-1gbDGT%Q034ko>SHayepAaAL2SO+)i?2&4BhKu!@TXw65qZo)RFy-Lcp>tlOs$S`N1gt6v_%)TC~hlBDF9+&L73{@Dkp)t=>GGr`cW4Dw}zzC#C@&-n%nixsahfYQl$DLwjny2L2xo#PIOwWFQRI$%TE7'
     '9Hryudt%R}KhA?=mDL9sMcQDK${ko6;oa%w;9@A=oes~c1AII@`7pSIarWFj@0T=6?7jck6HmyP(a`w<rVc6wM+8?%o)iRT!t!ZJ5e3}vQa?AoxPT{5Z0nRtll3=MT%hi~l~5$n_^yhor!qgO(nH|uJe1*F?Efgc-5SoVd>&!U$ENZd-0@Fgh8$<Df(%1U*7`>ibYrIy'
     '?8T2Sz<|4hy+<{{-Xk6CJ^E6x_j^uz@tLZ*zjQE%T>y-f>CmJC<|ZD81{HjdX&l#ZMmTwHgZXta!o2;=QN~|OQwQ*1hbxV1jwCHUgEzAH{8&e+(_%*{r^08sT1LXP6Gt}+V*&g7vQTdEnS7R9pQ){}iRMZ09p6f*8*uF_2$kb()zGv{WY;R0QrSBq%18AP<@!+aS`67$'
     'EKq8Gq)D4l(nkEGD{rkpdE;o6Dvdg;en2H#G8^ABK_(jK@hk-pOjQelKS3rV%ll11ni)$rM7CUnp#-Dk9H5^>+2VqUlVjN3QY*n?qnCt`xwwets(xHGudmwICWC-h!uMQytgPABl8Dna2tvkb7OtgiT%|!?!!sKU8bPY#!JESmCqrLDtJi0zZ{GcUd8KUS^@C#^nlr-S'
     'kBoJ7RjjKcBW8~db@8UH#R3iYM~41zqdMJfp?*pd<1+*qsaabhKkmsp-R`>8_&+MlSMp(}D+BjczR@9l;sy;D!F5JY26%ySVX%yWD;j31zm7j-g_>rQ`dB?7L_DvEvZQ&20MMUdoJZ{9j(uuX{5*4q5Gw;NL3_b9jSB^L74@rCz#MaU#g*wC)Cg3dl4M898-5k)6IDm@'
     'R+l|#Ctb>b>Go1-RR_EjRe8;yw3J5)fST(^3$TpbB(W?z=8BAz6SU|A)t0`zWG7Enz9_?NmTO4bQ}KmuWi8{(D|J$-QFPg|VC5KpvEjKo4oJ0gD6ZI;;!5X(Q%jvwmw72A&T<=LQh21gb?E@zv^huyzG1Og|CSuTRU2mGw+!FPglD#+VW9Ql{1|a&1pr<ShWd*Rd#_K<'
     'E(gZ|Fb$6axWBdUHLXqexDs!Y)=OKnysgjEmcW}6>Tsh1<y%cq0SciTXr7|R=6weAcw06{_sfr_KF}ubm&Xxy$R7Hk()-Uag8k%4-gflqc8qi?vrbo!gdIqr&G>AWvw0g(#Ax*sXaX6;CFoLvHohG2+@&7chV9)9b#kn$+5ET1Jd;#^R4$z=wOx+E<Erl&2IwVIoM)BR'
     'd-ZE4yVruAp!n?E!!j7-XgjMUFK;Oe?ZL(qRCKiZx(euppiJDt^8oMyZQ;e>^27Uqe|+`<+%(MIZA1Ymif0;uYP1e*aZ7&r<?D=bXKT=sW5~RX-Reo2YI+J9w6^7GF#_n~uH1q<qAE%ATpeYSMx@*>-gCX93c~R;lr@*O8b#c4wbDb&+r_HZ6U(`-NkDCEc4@HrgE`V-'
     'Q^*BB{{RL)=QIN=VX!YhiKepZD#)5w*@!iRTkS>K8MS}L2R^yN900!gZO<SAsa1~s8E91c`a}>9vMkMPYe^~(g@8Vxh$SkcAeW&kM_RFX;=2^@=d8<7UAjd()OCp%Ik!Kf^)|k|HU+|9pcrRYYj3E*l~vjZ>)LVtFKEig%HTF?!%lr!MimxS2sI~=Q7TZGXOodj?i%;7'
     'Crs%^a_|X3OtnWvd76n1>d*&TfNugWmNCzDarT&EgOs&M0fpzRPB%nXW-Vx|4WLWc=qB~pPa=txpYqCM`udXPY*bUMCp!ML<nlChr3=qe>)CA*tPh9G!NMtT8Q2t{qGkTy1E~0VbVnsfvPxbqN*&TJk2Orqy}o~bAby0q&Hc%Pe8W74VvaZ5EQ#6m{|J!1RSU@2+cyIM'
     '<_K>N-<=GOd%}V#Ap>#@Z|LFuOR{hBxBMvM;mL_OKfDB#XH^Q~S{qH9K*k8m(J_AP`y`vbk3{u-i>ZpA>PKd<nbc0>zX8k;o1F')),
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
def both(): return os.path.exists(os.path.join(repo, WITH[0])) and WITH[1].encode() in rd(os.path.join(repo, WITH[0]))
if "--rollback" in args:
    for rel in EXTRA:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur = back = rd(p)
            for old, nw in reversed(EXTRA[rel]): back = back.replace(nw.encode(), old.encode())
            if back != cur: wr(p, back); print("  taken back (the part for TD-455):", name(p))
            if rel not in EDITS and os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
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
plan, there, main = [], 0, {}                                                  # main: files that have the change already
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{name(p)} missing")
        cur = rd(p)
        if applied(cur, rel): there += 1; main[p] = cur; continue
        if FENCE.encode() in cur: die(f"{name(p)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old.encode()) != 1: die(f"{name(p)}: expected 1 match, found {new.count(old.encode())}: {old[:80]!r}")
            new = new.replace(old.encode(), nw.encode())
        plan.append((p, cur, new))
for rel in (EXTRA if both() else ()):
    for p in copies(rel):
        if not os.path.exists(p): die(f"{name(p)} missing")
        k = next((i for i, x in enumerate(plan) if x[0] == p), None)
        cur = new = rd(p) if k is None else plan[k][2]
        for old, nw in EXTRA[rel]:
            if nw.encode() in new: continue
            if new.count(old.encode()) != 1: die(f"{name(p)}: expected 1 match (the part for TD-455), found {new.count(old.encode())}: {old[:80]!r}")
            new = new.replace(old.encode(), nw.encode())
        if new == cur: continue
        if k is None: plan.append((p, cur, new)); there -= p in main
        else: plan[k] = (p, plan[k][1], new)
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
        r = subprocess.run([sys.executable, rs] + TESTS + ([t for t in EXTRA if '/test_' in t] if both() else []), cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:]); undo(); die("suites failed - restored")
print('ok ONE_READ_MORE_20270102 applied: each new trade of these strategies goes by one reading of the settings, or there is none. The installed app does it after the next build, a VPS after its update.')
