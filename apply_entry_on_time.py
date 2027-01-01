#!/usr/bin/env python3
# apply_entry_on_time.py — fence ENTRY_ON_TIME_20270101 (TD-298; DEF-444, DEF-445, DEF-459, DEF-460). Goes on top of TD-443 (SAME_STRIKE_20270101).
# Anbu, 1 Jan 2027, after the study of 225 entry legs: build all of it, and no live order may get into an issue.
# - Tigris, Tigris 2 (09:16), Icarus and Icefield (09:18) look at the option prices when their entry minute starts. They looked up to 5 seconds later, and a price that
#   stood at the premium cap had crossed it by then: another strike than the backtest's in 12% of the legs. Strike rule, caps, lots, stops, exits and the backtest stay.
# - LIVE, Tigris and Tigris 2: Icarus and Icefield close last night's legs in that same minute, on the same account. The strikes are chosen first; the orders go out when the
#   condor has bought back its shorts, holds none of these strikes any more and has no stop order left in them, 10 seconds later at the latest.
# - LIVE, two entries in the same second on one account: one basket after the other. No basket at all on prices read more than 60 seconds ago (a computer that slept).
# - The IV stop of Tigris and Tigris 2 starts from the prices the strikes came from, as in the backtest, and not from the fills that come seconds later.
# - DEF-444: one failed read of the option prices ended Tigris's day. They are asked for again while the entry window of two minutes lasts; Icarus and Icefield also ask
#   again after an answer without a single price, at the entry, for the adjustment buy and for the second condor.
# - DEF-459: the size of an order never comes from the built-in settings (10 lots) when the settings file cannot be read in that instant: not at the entry, not for the
#   adjustment buy, not for the second condor. And a LIVE day never quietly becomes a paper day.
# - DEF-460: an entry that Tigris or Tigris 2 missed is said, as Icarus and Icefield do.
# - DEF-445: the parity report says when the backtest's strike was not free on the account, and no longer calls Velvet's short (chosen without a cap) a tie at the cap.
# - Analytics, Trust: how many of the trades on another strike were only ties at the cap, and their rupees.
# Run: python3 apply_entry_on_time.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'ENTRY_ON_TIME_20270101'
PARENTS = {'backend/app/engine/tsg/tsg_manager.py': 'SAME_STRIKE_20270101',
 'backend/app/engine/ic/ic_engine.py': 'IC_LATE_ALERT_20261230',
 'backend/app/engine/ic/ic_group_manager.py': 'SAME_STRIKE_20270101',
 'backend/app/engine/ic/ic_selection.py': 'OPEN_GUARD_20261217',
 'backend/app/event_bus/alert_words.py': 'SAME_STRIKE_20270101',
 'backend/app/engine/tsg/tsg_engine.py': 'STILL_WORKING_20261224',
 'backend/app/engine/pick_record.py': 'PICK_RECORD_20261218',
 'backend/app/parity/parity_core.py': 'EMBER_F_20270101',
 'backend/app/parity/vps_parity.py': 'EMBER_F_20270101',
 'backend/app/trust/trust_job.py': 'SLIP_SENDER_20261229',
 'frontend/src/components/analytics/TrustPanel.jsx': 'EMBER_F_20270101',
 'frontend/src/pages/backtest/ParityPanel.jsx': 'VPS_PARITY_20261229'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_entry_on_time.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/test_entry_on_time.py',
 'backend/app/engine/tsg/test_tsg_pick_record.py',
 'backend/app/engine/tsg/test_tsg_open_guard.py',
 'backend/app/engine/ic/test_ic_pick_record.py',
 'backend/app/engine/ic/test_ic_engine_monitor_eod.py',
 'backend/app/engine/ic/test_ic_open_guard.py',
 'backend/app/engine/ic/test_ic_open_drop_close.py',
 'backend/app/engine/ic/test_ic_same_strike.py',
 'backend/app/engine/ic/test_ic_later_orders.py',
 'backend/app/engine/ic/test_ic4_icefield.py',
 'backend/app/engine/ic/test_ic_adj_chain_retry.py',
 'backend/app/engine/test_tigris_entry_crash.py',
 'backend/app/engine/test_still_working_loops.py',
 'backend/app/engine/test_margin_check.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/event_bus/test_alert_words.py',
 'backend/app/fetcher/test_contract_list.py',
 'backend/app/parity/test_parity_cap_tie.py',
 'backend/app/parity/test_vps_parity.py',
 'backend/app/trust/test_trust_strikes.py',
 'backend/app/trust/test_trust_bridge.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/engine/ic/ic_engine.py': [
        ('from app.engine.ic.ic_selection import (\n    snapshot_weekly_chain, select_ic_strikes, build_chain_candidates,\n',
         'from app.engine.entry_turn import entry_turn, too_old   # ── ENTRY_ON_TIME_20270101 ──\nfrom app.engine.ic.ic_selection import (\n    snapshot_weekly_chain, select_ic_strikes, build_chain_candidates, warm_list,\n'),
        ('class ICEngine:\n',
         'def nap(poll_s: float, wake_at: Optional[datetime], now: datetime) -> float:\n    """── ENTRY_ON_TIME_20270101 ── (TD-298) the pause before the next pass: poll_s, or less when the entry minute starts before that.\n    The strikes are chosen from the prices at its start, as the backtest does from the close of the minute before (it was up to\n    IDLE_POLL_S later)."""\n    return poll_s if wake_at is None else max(0.0, min(poll_s, (wake_at - now).total_seconds()))\n\n\nclass ICEngine:\n\n    _wake_at: Optional[datetime] = None        # ── ENTRY_ON_TIME_20270101 ── today\'s entry, while it is still to come\n'),
        ('            time.sleep(slept)\n',
         '            time.sleep(nap(slept, self._wake_at, now_ist()))    # ── ENTRY_ON_TIME_20270101 ──\n'),
        ('        if expiry is None:\n            return None, [], [], {}\n',
         '        if expiry is None or (rows and not any((v or 0) > 0 for v in (ltps or {}).values())):      # ── ENTRY_ON_TIME_20270101 ── (DEF-444)\n            return None, [], [], {}                # contracts, and not one price: no answer, not "no strike under the cap"\n'),
        ('        """One scheduler iteration. Returns seconds to sleep."""\n        # ── TRADING_DAY_GATE_20260816 BEGIN ── (2026-08-15 incident #2:\n',
         '        """One scheduler iteration. Returns seconds to sleep."""\n        self._wake_at = None                                    # ── ENTRY_ON_TIME_20270101 ──\n        # ── TRADING_DAY_GATE_20260816 BEGIN ── (2026-08-15 incident #2:\n'),
        ('            state = entry_window_state(now, entry_hm, grace)\n            if state == "IN_WINDOW":\n',
         '            state = entry_window_state(now, entry_hm, grace)\n            if state == "BEFORE":                               # ── ENTRY_ON_TIME_20270101 ──\n                self._wake_at = hm_to_dt(entry_hm, now)\n                if str(cfg.get("trade_execution_mode") or "PAPER").strip().upper() != "OFF":\n                    warm_list()\n            if state == "IN_WINDOW":\n'),
        ('\n        # ── TRADING_DAY_GATE_20260816 ── market-day sanity, now FAIL\n',
         '\n        # ── ENTRY_ON_TIME_20270101 ── (DEF-459) LIVE a moment ago, and not now: a file that cannot be read for an instant counts as Paper,\n        # and a LIVE day would quietly become a paper one\n        if mode != "LIVE" and raw_mode in ("LIVE", "PAPER_LIVE"):\n            write_audit_log(f"[IC][{self.sid}][ENGINE] the settings said {raw_mode}, and a moment later they did not (changed, or not readable) — "\n                            "RETRYING inside grace window")\n            return "RETRY"\n\n        # ── TRADING_DAY_GATE_20260816 ── market-day sanity, now FAIL\n'),
        ('            return "RETRY"\n\n        expiry, rows, ltps = snapshot_weekly_chain(\n            kite_data, api_key, access_token,\n',
         '            return "RETRY"\n\n        began = now_ist()                                  # ── ENTRY_ON_TIME_20270101 ──\n        expiry, rows, ltps = snapshot_weekly_chain(\n            kite_data, api_key, access_token,\n'),
        ('            strike_range=self._wing_reach())   # ── WING_REACH_20261111 ──\n        if expiry is None:\n            # Session-refresh races and instruments-regeneration windows land\n',
         '            strike_range=self._wing_reach())   # ── WING_REACH_20261111 ──\n        # ── ENTRY_ON_TIME_20270101 ── (DEF-444) contracts, and not one price: an answer like that used to cost the whole day\n        if expiry is None or (rows and not any((v or 0) > 0 for v in (ltps or {}).values())):\n            # Session-refresh races and instruments-regeneration windows land\n'),
        ('            opened = self.gm.enter_day(selection, mode=mode)\n',
         '            with entry_turn(self.sid, mode):                # ── ENTRY_ON_TIME_20270101 ──\n                if too_old(began, now_ist()):\n                    write_audit_log(f"[IC][{self.sid}][ENGINE] the prices are too old (the computer slept, or a request hung) — RETRYING inside grace window")\n                    return "RETRY"\n                opened = self.gm.enter_day(selection, mode=mode)\n'),
    ],
    'backend/app/engine/ic/ic_group_manager.py': [
        ('    return ag.refuse(sid, what, then)\n\n',
         '    return ag.refuse(sid, what, then)\n\n\ndef _orders_through() -> None:\n    """── ENTRY_ON_TIME_20270101 ── the next basket on this account need not wait for our messages (engine/entry_turn.py)"""\n    try:\n        from app.engine.entry_turn import orders_through\n    except ImportError:\n        return\n    orders_through()\n\n'),
        ('            return {}\n\n',
         '            return {}\n\n    def _cfg_order(self) -> Optional[dict]:\n        """── ENTRY_ON_TIME_20270101 ── (DEF-459) the settings that give a later order of the day its size (adjustment buy, second condor).\n        None = they cannot be read at this moment: _cfg() then gives the built-in ones, 10 lots, without a word."""\n        cfg = self._cfg()\n        try:\n            from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS, load_strategy_config_ex\n        except ImportError:\n            return cfg\n        if cfg and cfg != DEFAULT_STRATEGY_CONFIGS.get(self.strategy_id):\n            return cfg\n        cfg, unread = load_strategy_config_ex(self.strategy_id)        # the built-in ones: the user\'s own, or a file that cannot be read?\n        return None if unread else cfg\n\n'),
        ('                    paper = bool(self._enter_day_impl(selection, mode=mode, _paper_retry=True))\n                self._send_unwind_report(rep, paper)\n',
         '                    paper = bool(self._enter_day_impl(selection, mode=mode, _paper_retry=True))\n                _orders_through()\n                self._send_unwind_report(rep, paper)\n'),
        ('        cfg = self._cfg()\n\n',
         '        cfg = self._cfg()\n        # ── ENTRY_ON_TIME_20270101 ── (DEF-459) the lots of real orders come from this read. A file that cannot be read gives the built-in\n        # settings (10 lots, OFF) without a word; or the user has just switched the strategy. No order: the engine asks again in two seconds.\n        # Not for the paper retry after a real entry that was undone: that one must never lead to a second real entry.\n        says = str(cfg.get("trade_execution_mode", mode) or "").strip().upper()\n        if mode == "LIVE" and not _paper_retry and says not in ("LIVE", "PAPER_LIVE"):\n            self.og_refused = (f"UNKNOWN: the settings say {says or \'nothing\'} at this moment, not LIVE (changed, or not readable)", None)\n            return False\n\n'),
        ('        self._insert_all_rows(entry_ts)\n        self._notify_entry("live")\n',
         '        self._insert_all_rows(entry_ts)\n        _orders_through()                              # ── ENTRY_ON_TIME_20270101 ──\n        self._notify_entry("live")\n'),
        ('        sec, self._second = self._second, None\n        core = self._core\n        cfg = self._cfg()\n',
         '        cfg = self._cfg_order()\n        if cfg is None:                              # ── ENTRY_ON_TIME_20270101 ── (DEF-459) asked again until its time has passed\n            return False\n        sec, self._second = self._second, None\n        core = self._core\n'),
        ('            return _skip("its time passed while the app was busy/away")\n',
         '            return _skip("its time passed while the app was busy/away, or could not read the prices or the settings")\n'),
        ('        if expiry is None:\n            return _skip("chain snapshot failed", "error")\n',
         '        if expiry is None:                           # ── ENTRY_ON_TIME_20270101 ── (DEF-444) one refusal of Kite cost the second condor:\n            self._second = sec                       # asked again at the next pass, until its time has passed\n            write_audit_log(f"{tag} chain snapshot failed — asked again")\n            return False\n'),
        ('        cfg  = self._cfg()\n',
         '        cfg  = self._cfg_order()\n        if cfg is None:                              # ── ENTRY_ON_TIME_20270101 ── (DEF-459) asked again, as after a chain that cannot be read\n            self._pending_adjust[src_leg_id] = int(time.time()) + ADJ_CHAIN_RETRY_S\n            write_audit_log(f"[IC][{self.strategy_id}][ADJ] the settings cannot be read — {src_leg_id} again in {ADJ_CHAIN_RETRY_S}s")\n            self._persist_session()\n            return\n'),
    ],
    'backend/app/engine/ic/ic_selection.py': [
        ('\nfrom dataclasses import dataclass, field\n',
         '\nimport threading\nimport time\nfrom dataclasses import dataclass, field\n'),
        ('\n\n# ============================================================================\n# I/O ADAPTER — the only impure function\n',
         '\n\n# ── ENTRY_ON_TIME_20270101 BEGIN ── (TD-298) the contract list, read before it is needed ──\n# Reading it takes half a second, and over two when two strategies do it in the same moment, as Tigris and Tigris 2 now do at\n# 09:16:00 (Icarus and Icefield at 09:18:00). NIFTY\'s options out of it are kept while the file and the day stay the same; a new\n# list (contract_list_job) is noticed at the next look.\n_LIST: dict = {}\n_LIST_LOCK = threading.Lock()\n\n\ndef _list_key():\n    """What the kept list belongs to, None = there is no file to look at."""\n    try:\n        from app.fetcher.zerodha_instruments import INSTRUMENTS_PATH\n        st = INSTRUMENTS_PATH.stat()\n        return str(INSTRUMENTS_PATH), st.st_mtime_ns, st.st_size, date.today()\n    except Exception:\n        return None\n\n\ndef _nifty_list(load, api_key=None, access_token=None):\n    """NIFTY\'s options, or what `load` gives when there is nothing to keep. The caller must not change it."""\n    key = _list_key()\n    if key is None:\n        return load(api_key, access_token)\n    with _LIST_LOCK:                                       # two at once: one reads, the other waits for it\n        if _LIST.get("key") != key:\n            df = load(api_key, access_token)\n            own = None if df is None or df.empty else df[\n                (df["exchange"] == "NFO") & (df["name"] == "NIFTY") & (df["instrument_type"].isin(["CE", "PE"]))]\n            if own is None or own.empty:\n                return df\n            _LIST.update(key=key, df=own)\n        return _LIST["df"]\n\n\ndef warm_list() -> None:\n    """The engines call this while their entry is still to come. One try for each list; never downloads, never raises."""\n    try:\n        from app.fetcher.zerodha_instruments import list_is_usable, load_instruments_df\n        key = _list_key()\n        if key is None or key in (_LIST.get("key"), _LIST.get("tried")) or not list_is_usable():\n            return\n        _LIST["tried"] = key\n        _nifty_list(load_instruments_df)\n    except Exception as e:\n        write_audit_log(f"[IC][SELECT] the contract list could not be read ahead: {e!r}")\n\n\ndef _ask(call, what):\n    """Kite limits the quote calls of a second, and two strategies now ask in the same instant. Whoever is turned away asks once more\n    when that second is over, as the tick engine and the order layer do. (31 such pairs in the logs of Nov and Dec 2026: all answered.)"""\n    try:\n        return call(what)\n    except Exception as e:\n        if "too many requests" not in repr(e).lower():\n            raise\n        time.sleep(1.1)\n        return call(what)\n# ── ENTRY_ON_TIME_20270101 END ──\n\n\n# ============================================================================\n# I/O ADAPTER — the only impure function\n'),
        ('        df = load_instruments_df(api_key, access_token)\n',
         '        df = _nifty_list(load_instruments_df, api_key, access_token)      # ── ENTRY_ON_TIME_20270101 ──\n'),
        ('            _q = kite.ltp(["NSE:NIFTY 50"]) or {}\n',
         '            _q = _ask(kite.ltp, ["NSE:NIFTY 50"]) or {}\n'),
        ('                    q = kite.quote(batch)\n',
         '                    q = _ask(kite.quote, batch)\n'),
    ],
    'backend/app/engine/ic/test_ic_engine_monitor_eod.py': [
        ('from datetime import datetime, timedelta, timezone\nimport pytest\n',
         'from datetime import datetime, timedelta, timezone\nfrom pathlib import Path\nimport pytest\n'),
        ('    _mk(n)\n\n',
         '    _mk(n)\n# ── ENTRY_ON_TIME_20270101 ── ic_engine needs the real one: whose basket goes first, and how old prices may be\n_et = Path(__file__).resolve().parents[1] / "entry_turn.py"\nexec(compile(_et.read_text(encoding="utf-8"), str(_et), "exec"), _mk("app.engine.entry_turn").__dict__)\n\n'),
        ('import os\nfrom pathlib import Path\n# jobs file lives in app/jobs — make the flat import work from this dir\n',
         'import os\n# jobs file lives in app/jobs — make the flat import work from this dir\n'),
    ],
    'backend/app/engine/ic/test_ic_group_manager.py': [
        ('    _mk(n)\n\n',
         '    _mk(n)\n# ── ENTRY_ON_TIME_20270101 ── ic_engine needs the real one: whose basket goes first, and how old prices may be\n_et = Path(__file__).resolve().parents[1] / "entry_turn.py"\nexec(compile(_et.read_text(encoding="utf-8"), str(_et), "exec"), _mk("app.engine.entry_turn").__dict__)\n\n'),
    ],
    'backend/app/engine/pick_record.py': [
        ('# one quote of the chain a few seconds into the entry minute. A strike sitting right at the cap can\n# fall on either side, and the parity report then shows "different strikes" with nothing to say why.\n',
         '# one quote of the chain at its start (some seconds into it before ENTRY_ON_TIME_20270101). A strike\n# sitting right at the cap can fall on either side, and the parity report then shows "different\n# strikes" with nothing to say why.\n'),
        ('_LOCK = threading.Lock()   # several strategy threads write the same day file\n\n',
         '_LOCK = threading.Lock()   # several strategy threads write the same day file\n_READ: Dict[str, float] = {}      # ── ENTRY_ON_TIME_20270101 ── strategy → when the chain of its next basket was read\nREAD_FRESH_S = 300                # older than this it belongs to a morning that ended before its pick\n\n'),
        ('\ndef note_tsg(sid, book, kind, legs_cfg, ladder, planned, now=None) -> None:\n',
         '\ndef chain_read(sid, now=None) -> None:\n    """── ENTRY_ON_TIME_20270101 ── (TD-298) Tigris says when it read its prices: on LIVE it may then wait for a condor, and the\n    record of the pick names the second of the prices."""\n    _READ[str(sid)] = float(now if now is not None else time.time())\n\n\ndef note_tsg(sid, book, kind, legs_cfg, ladder, planned, now=None) -> None:\n'),
        ('    try:\n        by = {getattr(l, "leg_id", None): l for l in (planned or [])}\n',
         '    try:\n        read = _READ.pop(str(sid), None)                   # ── ENTRY_ON_TIME_20270101 ──\n        if now is None and read is not None and 0 <= time.time() - read < READ_FRESH_S:\n            now = read\n        by = {getattr(l, "leg_id", None): l for l in (planned or [])}\n'),
    ],
    'backend/app/engine/test_still_working_loops.py': [
        ('    def chain():\n        w.sleep(entry_takes)\n        return F.EXP, rows, dict(f.kite.px)\n    eng._chain = chain\n',
         '    eng._chain = lambda: (F.EXP, rows, dict(f.kite.px))\n    enter = m.enter_day\n\n    def enter_day(chain, *, mode):             # ── ENTRY_ON_TIME_20270101 ── the time goes into the orders (a read this slow is too late now)\n        w.sleep(entry_takes)\n        return enter(chain, mode=mode)\n    m.enter_day = enter_day\n'),
    ],
    'backend/app/engine/tsg/tsg_engine.py': [
        ('#      (fail closed), gm.enter_day(). LATE skips the day with an alert.\n#   2. OPEN BOOK: at each minute boundary (second >= 2, minute changed)\n',
         "#      (fail closed), gm.enter_day(). LATE skips the day with an alert.\n#      ── ENTRY_ON_TIME_20270101 ── (TD-298) the chain is read when the entry\n#      minute starts, not up to IDLE_POLL_S later: the backtest chooses its\n#      strikes from the close of the minute before. LIVE, the orders wait for\n#      a condor on the same account that closes last night's legs in that\n#      minute (_let_condor_close). A chain that cannot be read is asked for\n#      again while the window lasts (DEF-444). Mode, settings and clock are\n#      looked at once more right before the orders (DEF-459).\n#   2. OPEN BOOK: at each minute boundary (second >= 2, minute changed)\n"),
        ('from app.config.strategy_loader import load_strategy_config\n',
         'from app.config.strategy_loader import load_strategy_config, load_strategy_config_ex\n'),
        ('from app.db import paper_price_repair as PPR   # ── OUTAGE_CATCHUP_20261224 ── (DEF-262)\nfrom app.engine.tsg.tsg_manager import TsgManager, STRATEGY_ID\n',
         'from app.db import paper_price_repair as PPR   # ── OUTAGE_CATCHUP_20261224 ── (DEF-262)\nfrom app.engine.entry_turn import entry_turn, too_old   # ── ENTRY_ON_TIME_20270101 ──\nfrom app.engine.tsg.tsg_manager import TsgManager, STRATEGY_ID\n'),
        ('ENTRY_GRACE_S = 120\n\n',
         'ENTRY_GRACE_S = 120\n# ── ENTRY_ON_TIME_20270101 ──\nCHAIN_RETRY_S = 1           # a chain that could not be read is asked for again after this…\nCHAIN_LAST_TRY_S = 10       # …until so little of the entry window is left: then the day is skipped with its alert\nCONDOR_WAIT_S = 10          # LIVE: the longest wait for a condor that is closing (on the VPS it took up to 8 s)\nCONDOR_LOOK_S = 0.2\nRETRY_SAY_S = 10            # no prices for so long: the user is told that it is still asking\n\n'),
        ('class TsgEngine:\n',
         'def nap(poll_s: float, wake_at: Optional[datetime], now: datetime) -> float:\n    """── ENTRY_ON_TIME_20270101 ── the pause before the next pass: poll_s, or less when the entry minute starts before that."""\n    return poll_s if wake_at is None else max(0.0, min(poll_s, (wake_at - now).total_seconds()))\n\n\nclass TsgEngine:\n\n    _wake_at: Optional[datetime] = None        # ── ENTRY_ON_TIME_20270101 ── today\'s entry, while it is still to come\n    _unread: Optional[str] = None              # the day on which the chain could not be read, until it can\n    _retry_said: Optional[str] = None          # the day on which the user was told so\n    _kept: Optional[str] = None                # the day on which an entry was tried, refused, and not given up\n'),
        ('\n    # ── main loop ───────────────────────────────────────────────────────\n',
         '\n    # ── ENTRY_ON_TIME_20270101 BEGIN ── (TD-298, DEF-444) ─────────────────\n    def _mode_now(self, cfg: dict) -> str:\n        """LIVE or PAPER as set at this moment, or OFF. "" = the settings file is there and cannot be read: nobody knows, ask again.\n        (The loader then gives the built-in settings, PAPER with 10 lots, and resolve_execution_mode() takes them for the user\'s.)"""\n        try:\n            if load_strategy_config_ex(self.sid)[1]:\n                write_audit_log(f"[{self.tag}][ENTRY] the settings cannot be read at this moment — asked again while the entry window lasts")\n                return ""\n        except Exception:\n            pass\n        mode, degraded = resolve_execution_mode(self.sid)\n        if degraded:\n            record_alert("TSG_MODE_DEGRADED",\n                         f"{self.sid} config unreadable — degraded to "\n                         "PAPER for today\'s entry",\n                         severity="error", strategy_id=self.sid,\n                         mode="paper")\n        return "OFF" if str(cfg.get("trade_execution_mode", "OFF")).upper() == "OFF" else mode\n\n    @staticmethod\n    def _has_prices(chain) -> bool:\n        expiry, rows, ltp = chain if chain else (None, [], {})\n        return bool(expiry and rows and any((v or 0) > 0 for v in (ltp or {}).values()))\n\n    @staticmethod\n    def _warm_list() -> None:\n        try:\n            from app.engine.ic.ic_selection import warm_list\n            warm_list()\n        except Exception:\n            pass\n\n    def _note_chain(self) -> None:\n        """The pick record names the second of these prices; the pick itself may come after the wait."""\n        try:\n            from app.engine import pick_record as _PR\n            _PR.chain_read(self.sid)\n        except Exception:\n            pass\n\n    def _mark_day(self, today: str) -> None:\n        """The entry time of the day was dealt with: a later start of the app has nothing to say about it (as Icarus and Icefield,\n        IC_LATE_ALERT_20261230). Read for the bell alone: no entry and no exit depends on it."""\n        try:\n            from app.engine.ic import ic_carry_store\n            ic_carry_store.mark_entry_day(self.sid, today)\n        except Exception as e:\n            write_audit_log(f"[{self.tag}][ENTRY] entry day not noted: {e!r}")\n\n    def _say_missed(self, cfg: dict, entry_hm: str, today: str) -> None:\n        """(DEF-460) The day\'s entry was really missed: the app was not running, the computer slept, or a pass hung. It is skipped as\n        before; what is new is that it is said, once. Nothing to say when Tigris is OFF, the market is closed, or the entry time was\n        dealt with before this start of the app."""\n        try:\n            from app.engine.ic import ic_carry_store\n            from app.utils.market_hours import is_market_open\n            raw = str(cfg.get("trade_execution_mode", "OFF")).upper()\n            if not is_market_open() or ic_carry_store.entry_day_marked(self.sid, today):\n                return\n            if raw == "OFF":                          # nothing to say; noted below, for it may be switched on later and the app restarted\n                pass\n            elif self._unread == today:               # it did ask, and no prices came\n                self.gm.enter_day((None, [], {}), mode=self._mode_now(cfg) or "PAPER")\n            else:\n                kept = self._kept == today            # each try was refused (margin short, holdings or settings not readable), until the end\n                self.gm._alert("TSG_SKIP" if kept else "TSG_LATE_SKIP",\n                               f"{self.sid}: " + ("nothing could be opened before the entry window ended" if kept else\n                                                  f"the app could not trade at the entry time ({entry_hm})") + " — NO ENTRY today",\n                               severity="warning", mode="live" if "LIVE" in raw else "paper")\n        except Exception as e:\n            write_audit_log(f"[{self.tag}][ENTRY] missed day not said: {e!r}")\n        self._mark_day(today)\n\n    def _let_condor_close(self, chain) -> bool:\n        """LIVE. Icarus and Icefield close last night\'s legs in this same minute, on the same account. Until they have bought back\n        their shorts that margin is not free, and a contract they still hold is refused to us or mixed with ours (28 Dec 2026: our\n        25300 PE, 31 Dec 2026: our wing 26200 CE). Our strikes come from `chain`, so they do not change by waiting. At most\n        CONDOR_WAIT_S, then the entry goes on as it always did. True = it waited."""\n        t0, first, why = time.monotonic(), "", ""\n        try:\n            condors = self._condors()\n            mine = self._strikes(chain) if condors else set()\n            while True:\n                why = next((w for w in (self._in_the_way(sid, gm, mine) for sid, gm in condors) if w), "")\n                if not why or time.monotonic() - t0 >= CONDOR_WAIT_S:\n                    break\n                first = first or why\n                time.sleep(CONDOR_LOOK_S)\n        except Exception as e:\n            write_audit_log(f"[{self.tag}][ENTRY][CONDOR_WAIT] {e!r} — not waiting")\n        if first:\n            write_audit_log(f"[{self.tag}][ENTRY] strikes chosen, orders after {time.monotonic() - t0:.1f} s: {first}"\n                            + (f"; still not done ({why}), the entry goes on" if why else ""))\n        return bool(first)\n\n    def _condors(self) -> list:\n        """The LIVE condors on this account whose morning close is due. None running, or none licensed: nothing to wait for."""\n        from app.engine.ic.ic_runtime import IC_STRATEGY_IDS, get_ic_manager\n        now, out = now_ist(), []\n        for sid in IC_STRATEGY_IDS:\n            gm = get_ic_manager(sid)\n            if gm is None or gm.is_paper() or not _BT._same_account(self.sid, sid):\n                continue\n            if now >= hm_to_dt(str((load_strategy_config(sid) or {}).get("next_open_time") or "09:16"), now):\n                out.append((sid, gm))\n        return out\n\n    def _strikes(self, chain) -> set:\n        """The contracts the caps give from this chain. Only to know what to wait for: the strikes are chosen in enter_day()."""\n        expiry, rows, ltp = chain\n        cfg, out = self._cfg(), set()\n        last = str(expiry) == now_ist().date().isoformat()\n        away = 0.0 if last else abs(float(cfg.get("wing_max_away", 0) or 0))     # Tigris 2\'s smaller limit for a wing, on all days but the last\n        for leg in TsgManager._legs_cfg(cfg):\n            cap = float(leg["premium_max"])\n            if away and leg["action"] == "BUY":\n                cap = min(cap, away)\n            under = [(ltp.get(r["tradingsymbol"]) or 0, r["tradingsymbol"]) for r in rows if r.get("instrument_type") == leg["opt_type"]]\n            under = [x for x in under if 0 < x[0] <= cap]\n            if under:\n                out.add(max(under, key=lambda x: x[0])[1])          # the first of two at one price, as select_strike takes it\n        return out\n\n    def _in_the_way(self, sid: str, gm, mine: set) -> str:\n        """What this condor still has to do before we trade: "" = nothing."""\n        core = gm.current_group()\n        legs = core.open_legs() if core is not None else []\n        for leg in legs:\n            if leg.carried and leg.is_short:\n                return f"{sid} still has to buy back {leg.symbol}"\n        for lid, leg in list(core.legs.items()) if core is not None else ():      # a closed leg whose stop order could not be taken off:\n            if leg.carried and leg.symbol in mine and gm.leg_runtime(lid).get("gtt_ids"):    # it would sell or buy into ours when it fires.\n                return f"{sid} still has a stop order in {leg.symbol}"            # Once the condor is done, the guard knows of it (DEF-441)\n        todays = {leg.symbol for leg in legs if not leg.carried}\n        for sym in sorted(mine - todays):\n            if sid in (_BT.LEDGER.holders(sym, self.sid) or {}):  # its open row in the trade book counts too, as for the guard\n                return f"{sid} still holds {sym}"\n        return ""\n    # ── ENTRY_ON_TIME_20270101 END ──────────────────────────────────────\n\n    # ── main loop ───────────────────────────────────────────────────────\n'),
        ('            time.sleep(max(0.5, sleep_s))\n',
         '            time.sleep(nap(max(0.5, sleep_s), self._wake_at, now_ist()))       # ── ENTRY_ON_TIME_20270101 ──\n'),
        ('    def _step(self, now: datetime) -> float:\n        # ── TRADING_DAY_GATE_20260816 BEGIN ── (2026-08-15 incident #1:\n',
         '    def _step(self, now: datetime) -> float:\n        self._wake_at = None                          # ── ENTRY_ON_TIME_20270101 ──\n        # ── TRADING_DAY_GATE_20260816 BEGIN ── (2026-08-15 incident #1:\n'),
        ('            if st == "IN_WINDOW":\n                mode, degraded = resolve_execution_mode(self.sid)\n                if degraded:\n                    record_alert("TSG_MODE_DEGRADED",\n                                 f"{self.sid} config unreadable — degraded to "\n                                 "PAPER for today\'s entry",\n                                 severity="error", strategy_id=self.sid,\n                                 mode="paper")\n                if str(cfg.get("trade_execution_mode", "OFF")).upper() \\\n                        == "OFF":\n                    return IDLE_POLL_S\n                self.gm.enter_day(self._chain(), mode=mode)\n                return OPEN_POLL_S\n',
         '            # ── ENTRY_ON_TIME_20270101 BEGIN ──\n            if st == "BEFORE":\n                self._wake_at = hm_to_dt(entry_hm, now)\n                if str(cfg.get("trade_execution_mode", "OFF")).upper() != "OFF":\n                    self._warm_list()\n            if st == "IN_WINDOW":\n                mode = self._mode_now(cfg)\n                if mode == "OFF":\n                    return IDLE_POLL_S\n                if not mode:\n                    self._kept = today\n                    return CHAIN_RETRY_S\n                began = now_ist()\n                chain = self._chain()\n                if not self._has_prices(chain):\n                    self._unread = today\n                    gone = (now + (now_ist() - began) - hm_to_dt(entry_hm, now)).total_seconds()\n                    left = grace_s - gone\n                    if left > CHAIN_LAST_TRY_S:       # (DEF-444) one refusal of Kite cost the whole day\n                        write_audit_log(f"[{self.tag}][ENTRY] the option prices could not be read — asked again in "\n                                        f"{CHAIN_RETRY_S} s (the entry window lasts {left:.0f} s more)")\n                        if gone >= RETRY_SAY_S and self._retry_said != today:\n                            self._retry_said = today\n                            until = hm_to_dt(entry_hm, now) + timedelta(seconds=grace_s)\n                            say = threading.Thread(target=self.gm._alert, kwargs=dict(severity="warning", mode=mode.lower()), daemon=True, args=(\n                                "TSG_ENTRY_RETRY", f"{self.sid}: the option prices cannot be read. Nothing is traded yet; it asks again until about {until:%H:%M}."))\n                            say.start()               # not in this thread: without a network each message hangs for ten seconds, and the prices wait\n                            say.join(0.3)\n                        return CHAIN_RETRY_S\n                    chain = (None, [], {})            # "no prices", not "no strike under the cap"\n                else:\n                    self._unread = None\n                    self._note_chain()\n                    if mode == "LIVE":\n                        self._let_condor_close(chain)\n                    mode = self._mode_now(self._cfg())          # it may have been changed while the prices were read, or while it waited\n                    if mode == "OFF":\n                        return IDLE_POLL_S\n                    if not mode:\n                        self._kept = today\n                        return CHAIN_RETRY_S\n                with entry_turn(self.sid, mode):\n                    if too_old(began, now_ist()):     # the computer slept, or the read hung: the next pass goes by the clock. It looks\n                        return CHAIN_RETRY_S          # again, or says that the day was missed\n                    self.gm.enter_day(chain, mode=mode)\n                if self.gm.latched_today():\n                    self._mark_day(today)\n                else:\n                    self._kept = today\n                return OPEN_POLL_S\n            # ── ENTRY_ON_TIME_20270101 END ──\n'),
        ('                write_audit_log(f"[{self.tag}][ENTRY] window missed — day skipped")\n            return IDLE_POLL_S\n',
         '                write_audit_log(f"[{self.tag}][ENTRY] window missed — day skipped")\n                self._say_missed(cfg, entry_hm, today)      # ── ENTRY_ON_TIME_20270101 ── (DEF-460)\n            return IDLE_POLL_S\n'),
    ],
    'backend/app/engine/tsg/tsg_live_core.py': [
        ('#     close. Entry IV anchors solve from the ACTUAL fill.\n',
         '#     close. Entry IV anchors solve from the prices the strikes were\n#     chosen from (── ENTRY_ON_TIME_20270101 ──; it was the actual fill).\n'),
        ('        """IV11 anchor from the actual fill. None → leg unmonitored today\n',
         '        """IV11 anchor (── ENTRY_ON_TIME_20270101 ── see tsg_manager._anchor_entry_ivs). None → leg unmonitored today\n'),
    ],
    'backend/app/engine/tsg/tsg_manager.py': [
        ("# backtest's iv_filter_open_days. Divergence-ledger note: the filter\n# solves from LTPs, the breaker anchors from FILLS — seconds and paise\n# apart, same machinery.\n",
         "# backtest's iv_filter_open_days. The filter and the breaker's anchors solve\n# from the same LTPs (── ENTRY_ON_TIME_20270101 ──; the anchors used the fills).\n"),
        ('from app.config.strategy_loader import load_strategy_config\nfrom app.risk.risk_mtm_guard import is_day_blocked\n',
         'from app.config.strategy_loader import load_strategy_config\nfrom app.engine.entry_turn import orders_through   # ── ENTRY_ON_TIME_20270101 ──\nfrom app.risk.risk_mtm_guard import is_day_blocked\n'),
        ('        cfg = self._cfg()\n        lot_size = int(cfg.get("lot_size", 65) or 65)\n',
         '        cfg = self._cfg()\n        # ── ENTRY_ON_TIME_20270101 ── (DEF-459) the lots and caps of real orders come from this read. A file that cannot be read gives the\n        # built-in settings (10 lots, PAPER) without a word; and the user may have switched Tigris off while the prices were read. The\n        # other way round, `mode` came from such a failed read: a LIVE day would quietly have become a paper one.\n        says = str(cfg.get("trade_execution_mode", mode) or "").strip().upper()\n        if (says in ("LIVE", "PAPER_LIVE")) != (mode == "LIVE"):\n            write_audit_log(f"[{_tg(self)}][ENTRY] {mode} was asked for, the settings say {says or \'nothing\'} at this moment (changed, or not readable) — "\n                            "no entry on this; asked again while the entry window lasts")\n            return False\n        lot_size = int(cfg.get("lot_size", 65) or 65)\n'),
        ('        self._entry_wip = None                 # ── TSG_CRASH_20261224 ── every leg is booked, or unwound\n        if ok:\n',
         '        self._entry_wip = None                 # ── TSG_CRASH_20261224 ── every leg is booked, or unwound\n        orders_through()                       # ── ENTRY_ON_TIME_20270101 ── the next basket on this account need not wait for our messages\n        if ok:\n'),
        ('                             f"once {leg.symbol} is not open at the broker")\n                self._alert("TSG_HEDGE_KEPT" if held else "TSG_ENTRY_UNWIND",\n',
         '                             f"once {leg.symbol} is not open at the broker")\n                orders_through()               # ── ENTRY_ON_TIME_20270101 ──\n                self._alert("TSG_HEDGE_KEPT" if held else "TSG_ENTRY_UNWIND",\n'),
        ('            iv = self._solve_strike_iv(\n                leg, leg.entry_price, ltp.get(sib) if sib else None, spot)\n',
         "            # ── ENTRY_ON_TIME_20270101 ── (TD-298) the short's own price of the same second as the index and the other option, as the\n            # backtest and the IV floor above solve it. WAS its fill: on LIVE that came seconds later, and now up to ten (the orders\n            # wait for a condor). Ten points of NIFTY in between moved the day's IV stop by 0.4 points of its 4.5.\n            iv = self._solve_strike_iv(\n                leg, ltp.get(leg.symbol) or leg.entry_price, ltp.get(sib) if sib else None, spot)\n"),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('    "too_late": "IC_LATE_SKIP SELECT_MISSED LATE_DECISION", "retry": "IC_ENTRY_RETRY OPT_FETCH",\n',
         '    "too_late": "IC_LATE_SKIP TSG_LATE_SKIP SELECT_MISSED LATE_DECISION", "retry": "IC_ENTRY_RETRY TSG_ENTRY_RETRY OPT_FETCH",\n'),
    ],
    'backend/app/parity/parity_core.py': [
        ('# minute before entry, the app a quote a few seconds into the entry minute, so a strike sitting at\n# the cap can fall on either side. Such a row is still "Different strike", but it now says so, with\n',
         '# minute before entry, the app a quote at the start of the entry minute (some seconds into it before\n# ENTRY_ON_TIME_20270101), so a strike sitting at the cap can fall on either side. Such a row is still "Different strike", but it now says so, with\n'),
        ('\ndef _cap_tie_at(b: dict, a: dict, rec: Optional[dict], own: float, other: Optional[float]) -> dict:\n',
         '\ndef by_cap(sid: str, side: str) -> bool:\n    """── ENTRY_ON_TIME_20270101 ── is this leg\'s strike the dearest under a premium cap? Velvet\'s short is not: it is chosen by its\n    distance from the index, so it can never be a tie at the cap."""\n    return not (sid == "VET_V1" and side == "SELL")\n\n\ndef _left_out(rec: Optional[dict]) -> Optional[str]:\n    """── ENTRY_ON_TIME_20270101 ── (DEF-445) LIVE: the strike the cap gives from the prices on record, when the app took a cheaper\n    one. Nothing but the account guard does that (broker_truth.open_block): the contract was not free on the account, because a\n    trade was open or on its way in it, or an old stop order stood in it. The record does not say which. A paper book has no\n    guard, and a wing taken for want of any under the cap is no case of it."""\n    if not rec or rec.get("book") != "LIVE" or not rec.get("pick") or rec.get("fallback") or rec.get("px") is None:\n        return None\n    under = [(float(x[1]), str(x[0])) for x in rec.get("near") or [] if len(x) >= 2 and float(x[1]) <= float(rec["cap"])]\n    best = max(under, default=None)\n    return best[1] if best and best[1] != rec["pick"] and best[0] > float(rec["px"]) else None\n\n\ndef _cap_tie_at(b: dict, a: dict, rec: Optional[dict], own: float, other: Optional[float]) -> dict:\n'),
        ('        out["text"] = f"picked {apart / 60:.0f} min apart: a timing difference, not a tie at the cap"\n        return out\n',
         '        out["text"] = f"picked {apart / 60:.0f} min apart: a timing difference, not a tie at the cap"\n        return out\n    if _left_out(rec) == bs:                               # ── ENTRY_ON_TIME_20270101 ── (DEF-445)\n        out.update(tie="blocked", sym=bs, bt_px=own, app_px=near.get(bs))\n        out["text"] = (f"the app would have taken {bs} too (₹{near[bs]:.2f}, cap ₹{cap:g}), but it was not free on the account "\n                       f"(another trade or an old stop order in it): it took the next strike")\n        return out\n'),
        ('            if r.get("status") != "DIFF_STRIKE" or not a or not b:\n',
         '            if r.get("status") != "DIFF_STRIKE" or not a or not b or not by_cap(sid, a.get("side")):\n'),
        ('            "cap_ties_likely": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and (r.get("cap_tie") or {}).get("tie") == "likely"),\n            "diff_strike_carried": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and r.get("carried_in")),\n',
         '            "cap_ties_likely": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and (r.get("cap_tie") or {}).get("tie") == "likely"),\n            "cap_blocked": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and (r.get("cap_tie") or {}).get("tie") == "blocked"),   # ── ENTRY_ON_TIME_20270101 ──\n            "diff_strike_carried": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and r.get("carried_in")),\n'),
        ('            return f"{name}{tag} ⚠ {n} strike tie{\'s\' if n != 1 else \'\'} at the cap" + sn_\n        return f"{name}{tag} ⚠ {n} different strike" + (f" · {k} tie{\'s\' if k != 1 else \'\'}" if k else "")\n',
         '            return f"{name}{tag} ⚠ {n} strike tie{\'s\' if n != 1 else \'\'} at the cap" + sn_\n        if n and s.get("cap_blocked", 0) >= n:             # ── ENTRY_ON_TIME_20270101 ──\n            return f"{name}{tag} ⚠ {n} strike{\'s\' if n != 1 else \'\'} not free" + sn_\n        return f"{name}{tag} ⚠ {n} different strike" + (f" · {k} tie{\'s\' if k != 1 else \'\'}" if k else "")\n'),
    ],
    'backend/app/parity/test_parity_cap_tie.py': [
        ('\nprint(f"\\n{OK[0]} passed, {len(FAILS)} failed")\n',
         '\n# ── TC-CAPTIE-0017…0019 ── ── ENTRY_ON_TIME_20270101 ── (DEF-445) the account guard left the backtest\'s strike out.\n# 23 Dec 2026, Icefield LIVE on the VPS: the adjustment buy at 12:43:45 saw 25550 CE at 115.90 under its ₹120 cap. Another\n# strategy on the account was short that call, so the app bought 25600 CE.\nC500, C550, C600 = "NIFTY26DEC25500CE", "NIFTY26DEC25550CE", "NIFTY26DEC25600CE"\nCHELD = {C550: [(T(12, 42), 117.0, 117.5, 114.0, 115.2), (T(12, 43), 115.85, 117.0, 114.5, 116.4)],\n         C600: [(T(12, 42), 93.0, 93.4, 91.0, 91.6), (T(12, 43), 92.00, 93.1, 91.2, 92.7)]}\n\n\ndef held_case(book="LIVE", pick=C600, prices=((C550, 115.9), (C600, 92.1)), took=C550, fallback=False, sid="IC_V4", at=T(12, 43, 45)):\n    root = Path(tempfile.mkdtemp(prefix="picksh_"))\n    PR.root = lambda: root\n    PR.note(sid, book, "ADJ", "L1A", "BUY", "CE", 120, pick, list(prices), fallback=fallback, now=at)\n    PR.root = _real\n    px = {C550: 115.85, C600: 92.00}[took]\n    rows = PC.match([leg(took, "BUY", px, T(12, 43), 90.0, T(14, 0))], [leg(pick, "BUY", dict(prices)[pick], at + 1, 95.0, T(14, 0), book=book)])\n    return PC.tag_cap_ties(rows, sid, book, D, CHELD, root)\n\n\nhr = held_case()\nh = hr[0]["cap_tie"]\ncheck("TC-CAPTIE-0017", "LIVE: the app saw the backtest\'s strike under its cap and took the next one: not free on the account, said in one plain sentence",\n      hr[0]["status"] == "DIFF_STRIKE" and h["tie"] == "blocked" and h["sym"] == C550 and (h["bt_px"], h["app_px"], h["cap"]) == (115.85, 115.9, 120.0)\n      and h["text"] == f"the app would have taken {C550} too (₹115.90, cap ₹120), but it was not free on the account (another trade or an old stop order in it): it took the next strike", h)\nhs = PC.summarise(hr)\ncheck("TC-CAPTIE-0017", "the summary counts it apart from the ties, the verdict is as before, the line says it in 30 characters",\n      (hs["cap_blocked"], hs["cap_ties"], hs["diff_strike"]) == (1, 0, 1) and hs["verdict"] == "same trades, different strikes"\n      and PC.line_for(dict(res, summary=hs)) == "Icefield ⚠ 1 strike not free"\n      and PC.line_for(dict(res, summary=dict(hs, diff_strike=2, cap_blocked=2))) == "Icefield ⚠ 2 strikes not free"\n      and PC.line_for(dict(res, summary=dict(hs, diff_strike=2, cap_blocked=1, cap_ties=1))) == "Icefield ⚠ 2 different strike · 1 tie", hs)\nx = held_case(book="PAPER")[0]["cap_tie"]\ncheck("TC-CAPTIE-0018", "a paper book has no guard: the same prices are not explained, as before", x["tie"] == "no" and "do not explain" in x["text"], x)\nx = held_case(fallback=True)[0]["cap_tie"]\ncheck("TC-CAPTIE-0018", "a wing taken for want of any under the cap is no case of it", x["tie"] != "blocked", x)\nx = held_case(prices=((C550, 120.4), (C600, 92.1)))[0]["cap_tie"]\ncheck("TC-CAPTIE-0018", "the strike stood over the cap when the app looked (120.40): a tie", x["tie"] == "yes", x)\nx = held_case(pick=C550, prices=((C550, 115.9), (C600, 115.9)), took=C600)[0]["cap_tie"]\ncheck("TC-CAPTIE-0018", "two strikes at the same price: nothing was left out", x["tie"] != "blocked", x)\nx = held_case(prices=((C550, 120.0), (C600, 92.1)))[0]["cap_tie"]\ncheck("TC-CAPTIE-0018", "the strike stood exactly at the cap (120.00), which still counts as under it: not free", x["tie"] == "blocked", x)\nx = held_case(prices=((C500, 118.0), (C550, 121.0), (C600, 92.1)))[0]["cap_tie"]\ncheck("TC-CAPTIE-0018", "the strike that was not free is a third one, the backtest\'s stood over the cap: a tie", x["tie"] == "yes" and x["sym"] == C550, x)\nx = held_case(at=T(12, 50, 45))[0]["cap_tie"]\ncheck("TC-CAPTIE-0018", "picked seven minutes apart: a timing difference, whatever was free", x["tie"] == "no" and "min apart" in x["text"], x)\ncheck("TC-CAPTIE-0018", "a result stored before this change reads as it did",\n      PC.line_for(dict(res, summary={k: v for k, v in hs.items() if k != "cap_blocked"})) == "Icefield ⚠ 1 different strike")\nvt = PC.tag_cap_ties(PC.match([b], [a]), "VET_V1", "PAPER", D, CIDX, none)[0]\ncheck("TC-CAPTIE-0019", "Velvet\'s short is chosen by its distance from the index, not by a cap: never called a tie", vt["status"] == "DIFF_STRIKE" and "cap_tie" not in vt, vt)\nvb = PC.tag_cap_ties(PC.match([dict(b, side="BUY")], [dict(a, side="BUY")]), "VET_V1", "PAPER", D, CIDX, none)[0]\ncheck("TC-CAPTIE-0019", "its wing has a cap: still labelled", (vb.get("cap_tie") or {}).get("tie") == "likely", vb)\n\nprint(f"\\n{OK[0]} passed, {len(FAILS)} failed")\n'),
    ],
    'backend/app/parity/test_vps_parity.py': [
        ('            ["backtest sold 25400 PE 09:16, VPS sold 25450 PE 09:16"]], w)\nMODE.update(SNX_V1="differ", BB_V3="same")\n',
         '            ["backtest sold 25400 PE 09:16, VPS sold 25450 PE 09:16"]], w)\nw = []                                                                    # ── ENTRY_ON_TIME_20270101 ── (DEF-445)\nfor tie in ("yes", "likely", "blocked", "no", None):\n    x = PC.match([dict(K1)], [sec(K2, 0, 11 * 60 + 30)])\n    x[0]["cap_tie"] = {"tie": tie}\n    w += VP.differences({"day": D.isoformat(), "rows": x})\nbase = "backtest sold 25400 PE 09:16, VPS sold 25450 PE 09:16"\ncheck("TC-PAR-0246 another strike says why when that is known: the price was on either side of the limit, or the backtest\'s strike was not free",\n      w == [f"{base} (one price was within the limit, the other over it)"] * 2 + [f"{base} (the backtest\'s strike was not free on its account)", base, base], w)\nMODE.update(SNX_V1="differ", BB_V3="same")\n'),
    ],
    'backend/app/parity/vps_parity.py': [
        ('            both(b, a, " (both prices stood at the limit)" if (r.get("cap_tie") or {}).get("tie") in ("yes", "likely") else "")\n',
         '            tie = (r.get("cap_tie") or {}).get("tie")\n            both(b, a, " (one price was within the limit, the other over it)" if tie in ("yes", "likely")      # ── ENTRY_ON_TIME_20270101 ──\n                 else " (the backtest\'s strike was not free on its account)" if tie == "blocked" else "")\n'),
    ],
    'backend/app/trust/test_trust_bridge.py': [
        ('\nshutil.rmtree(ROOT, ignore_errors=True)\n',
         '\n# ── TC-TRUST-0141: ── ENTRY_ON_TIME_20270101 ── (TD-298) "Other strike" told apart, through the whole calculation ──\nprint("another strike")\nfrom app.engine import pick_record as PR  # noqa: E402\nOTHER = "NIFTY26D2226450CE"                                            # the backtest\'s short; the app sold IC1\nf = TREE / "exports" / "trust_config.json"\nc = json.loads(f.read_text())\nc["sessions"].append({"day": DAY, "strategy_id": "IC_V2", "mode": "LIVE", "degraded": False, "config_hash": "h1"})\nf.write_text(json.dumps(c))\nr = sqlite3.connect(REC)\nr.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)",\n              [(OTHER, ts(DAY, hm), o, max(o, cl), min(o, cl), cl, "2026-12-22") for hm, o, cl in (("09:17:00", 84.0, 84.9), ("09:18:00", 85.4, 86.0), ("15:14:00", 30.0, 30.0))])\nr.commit()\nr.close()\nPR.root = lambda: TREE / "exports" / "picks"\nPR.note("IC_V2", "LIVE", "ENTRY", "L1", "SELL", "CE", 85, IC1, [(OTHER, 85.6), (IC1, 50.0)], now=ts(DAY, "09:18:01"))\n\n\ndef one_short(sid, d1, d2, by_day):\n    legs = [] if sid != "IC_V2" else [{"symbol": OTHER, "side": "SELL", "qty": 65, "entry_ts": ts(DAY, "09:18:00"), "exit_ts": ts(DAY, "15:14:00"),\n                                       "entry": 84.9, "exit": 30.0, "reason": "EOD", "condition": "L1"}]\n    return {"strategy_id": sid, "variants": 1, "took_s": 0.0, "notes": [], "legs": legs}\n\n\no = TJ.analyse(TREE, DAY, DAY, recorder=REC, replay=one_short)\nviews = (o["summary"].get("other_strike") or {}).get("IC_V2") or {}\nv = views.get("ALL") or {}\ncheck("TC-TRUST-0141", "the cap was 85: 84.90 on the backtest\'s candle, 85.60 in this machine\'s own pick record: the saved result says one tie, with the ₹ of the table\'s own line",\n      (v.get("n"), v.get("ties"), v.get("blocked")) == (1, 1, 0) and set(views) == set(TC.VIEWS) and v["rs"] == v["ties_rs"] == round(sum(float(x["contract"]) for x in o["pairs"] if x["line"] == "contract"), 2), (v, o["notes"]))\n\nshutil.rmtree(ROOT, ignore_errors=True)\n'),
    ],
    'backend/app/trust/trust_job.py': [
        ('# ── one run ──────────────────────────────────────────────────────────────────────────────────────────────\ndef analyse(tree, d_from: str, d_to: str, recorder=None, replay: Optional[Callable] = None,\n',
         '# ── one run ──────────────────────────────────────────────────────────────────────────────────────────────\n# ── ENTRY_ON_TIME_20270101 ── (TD-298) "Other strike": how much of it is only a tie at the cap\ndef other_strikes(pairs: List[dict], picks_root, recorder, prices=None, kills=(), cal=None) -> Dict[str, dict]:\n    """Per strategy and view: the legs on another strike than the backtest\'s ("n", "rs" = their ₹, the table\'s own line), how many\n    of them were a tie at the premium cap ("ties") or had the backtest\'s strike not free on the account ("blocked"), and the ₹ of\n    each. What a leg was is worked out as in the parity report (parity_core), from the machine\'s own pick records and the\n    recorder\'s candles, and noted on the pair; what is left over cannot be told."""\n    from app.engine import pick_record as PR\n    from app.parity import parity_core as PC\n    from app.trust import trust_core as TC\n\n    def leg(r, side):\n        sym, at = r[f"{side}_symbol"], datetime.fromisoformat(r[f"{side}_entry"])\n        p = TC.parse_symbol(sym)\n        return {"symbol": sym, "strike": p["strike"], "type": p["opt"], "entry": float(r[f"{side}_entry_px"]), "entry_ts": TC._epoch(at)}\n    out: Dict[str, dict] = {}\n    todo = [r for r in pairs if r.get("line") == "contract"]\n    if not todo:\n        return out\n    bars = TC.Bars(recorder, prices)\n    try:\n        for r in todo:\n            sid, tie = r["strategy"], None\n            try:\n                if not PC.by_cap(sid, "SELL"):             # (Velvet\'s pairs are its shorts)\n                    raise LookupError("no cap")\n                b, a = leg(r, "bt"), leg(r, "live")\n                day = datetime.fromisoformat(r["live_entry"]).date()\n                rec = PR.find(PR.load(day, picks_root), sid, "LIVE", a["symbol"], a["entry_ts"])\n                cidx = {s: sorted((t, *c) for t, c in bars.day(s, day).items() if abs(t - b["entry_ts"]) <= 600) for s in (b["symbol"], a["symbol"])}\n                tie = PC._cap_tie(b, a, rec, cidx)["tie"]\n            except Exception:\n                pass\n            r["cap_tie"] = tie or ""\n            for view in TC.VIEWS:\n                if all(TC.in_view(view, d, sid, kills, cal or {}) for d in str(r.get("days") or "").split(";") if d):\n                    v = out.setdefault(sid, {}).setdefault(view, {"n": 0, "rs": 0.0, "ties": 0, "ties_rs": 0.0, "blocked": 0, "blocked_rs": 0.0})\n                    rupees = float(r.get("contract") or 0)\n                    v["n"], v["rs"] = v["n"] + 1, round(v["rs"] + rupees, 2)\n                    k = "ties" if tie in ("yes", "likely") else "blocked" if tie == "blocked" else None\n                    if k:\n                        v[k], v[f"{k}_rs"] = v[k] + 1, round(v[f"{k}_rs"] + rupees, 2)\n    finally:\n        bars.close()\n    return out\n\n\ndef analyse(tree, d_from: str, d_to: str, recorder=None, replay: Optional[Callable] = None,\n'),
        ('    kills = {tuple(x.split(" ", 1)) for x in s.get("kill_days") or []}\n    for sid in sorted(bt):\n',
         '    kills = {tuple(x.split(" ", 1)) for x in s.get("kill_days") or []}\n    try:                                                   # ── ENTRY_ON_TIME_20270101 ──\n        s["other_strike"] = other_strikes(out["pairs"], tree / "exports" / "picks", recorder, prices, kills, cal)\n    except Exception as e:\n        notes.append(f"the legs on another strike could not be told apart ({type(e).__name__}); the other numbers stand")\n    for sid in sorted(bt):\n'),
    ],
    'frontend/src/components/analytics/TrustPanel.jsx': [
        ('const day = (d) => fmtDay(d, { weekday: false });\n\n',
         'const day = (d) => fmtDay(d, { weekday: false });\n/* ── ENTRY_ON_TIME_20270101 ── (TD-298) the legs on another strike: {n, rs, ties, ties_rs, blocked, blocked_rs} */\nfunction otherStrike(o) {\n  const left = o.n - o.ties - o.blocked;\n  return `${count(o.n, "leg")}: ${[[o.ties, count(o.ties, "tie at the cap", "ties at the cap"), o.ties_rs], [o.blocked, `${o.blocked} because the backtest\'s strike was not free on the account`, o.blocked_rs],\n    [left, `${left} not explained`, o.rs - o.ties_rs - o.blocked_rs]].filter(([k]) => k > 0).map(([, t, v]) => `${t} (${rs(v)})`).join(", ")}`;\n}\n\n'),
        ('  const sids = Array.from(new Set([...Object.keys(sum.S || {}), ...Object.keys(sum.G || {})])).sort();\n\n',
         '  const sids = Array.from(new Set([...Object.keys(sum.S || {}), ...Object.keys(sum.G || {})])).sort();\n  const told = sids.filter((sid) => { const o = ((sum.other_strike || {})[sid] || {})[view]; return o && o.ties + o.blocked > 0; });   // ── ENTRY_ON_TIME_20270101 ──\n\n'),
        ("          </div>\n          {/* ── TRUST_EDITION_20261218 ── the same sessions through the backtest at the app's current default settings */}\n",
         '          </div>\n          {/* ── ENTRY_ON_TIME_20270101 ── */}\n          {told.length > 0 && (\n            <div style={{ fontSize: 11, color: colors.text.muted, marginTop: spacing.xs }}>\n              Other strike. {told.map((sid) => `${nameOf(sid)}, ${otherStrike(sum.other_strike[sid][view])}.`).join(" ")}\n              {" "}A tie at the cap: LIVE and the backtest read the price of one strike at different moments; for one of them it was within the premium cap, for the other over it.\n            </div>\n          )}\n          {/* ── TRUST_EDITION_20261218 ── the same sessions through the backtest at the app\'s current default settings */}\n'),
    ],
    'frontend/src/pages/backtest/ParityPanel.jsx': [
        ('  if (r.status === "DIFF_STRIKE" && r.cap_tie && (r.cap_tie.tie === "yes" || r.cap_tie.tie === "likely")) return { ...base, t: "Different strike · tie at the cap" };\n  return base;\n',
         '  if (r.status === "DIFF_STRIKE" && r.cap_tie && (r.cap_tie.tie === "yes" || r.cap_tie.tie === "likely")) return { ...base, t: "Different strike · tie at the cap" };\n  /* ── ENTRY_ON_TIME_20270101 ── (DEF-445) the account guard left the backtest\'s strike out */\n  if (r.status === "DIFF_STRIKE" && r.cap_tie && r.cap_tie.tie === "blocked") return { ...base, t: "Different strike · not free" };\n  return base;\n'),
        ('              {s.hedge ? ` · ${s.hedge} hedge` : ""}{s.synthetic ? ` · ${s.synthetic} modelled` : ""}{s.open ? ` · ${s.open} still open` : ""}{s.manual_exits ? ` · ${s.manual_exits} manual exit${s.manual_exits > 1 ? "s" : ""}` : ""}{s.exit_missed ? ` · ${s.exit_missed} exit missed` : ""}{s.near_threshold ? ` · ${s.near_threshold} near-threshold` : ""}{s.cap_ties ? ` · ${s.cap_ties} tie at the cap` : ""}{/* ── PARITY_STOP_NEAR_20261221 ── */ s.stop_near ? ` · ${s.stop_near} stop near the line` : ""}{/* ── PARITY_POLISH_20261107 ── entries and exits counted apart */ s.entry_same_minute == null\n',
         '              {s.hedge ? ` · ${s.hedge} hedge` : ""}{s.synthetic ? ` · ${s.synthetic} modelled` : ""}{s.open ? ` · ${s.open} still open` : ""}{s.manual_exits ? ` · ${s.manual_exits} manual exit${s.manual_exits > 1 ? "s" : ""}` : ""}{s.exit_missed ? ` · ${s.exit_missed} exit missed` : ""}{s.near_threshold ? ` · ${s.near_threshold} near-threshold` : ""}{s.cap_ties ? ` · ${s.cap_ties} tie at the cap` : ""}{s.cap_blocked ? ` · ${s.cap_blocked} strike${s.cap_blocked > 1 ? "s" : ""} not free` : ""}{/* ── PARITY_STOP_NEAR_20261221 ── */ s.stop_near ? ` · ${s.stop_near} stop near the line` : ""}{/* ── PARITY_POLISH_20261107 ── entries and exits counted apart */ s.entry_same_minute == null\n'),
    ],
    'frontend/uitest/README.md': [
        ('    PYTHONPATH=../backend python3 uitest/test_ui_vps_parity.py  # 17 checks; its own port, so it may run while Scalp is open\n',
         '    PYTHONPATH=../backend python3 uitest/test_ui_vps_parity.py  # 20 checks; its own port, so it may run while Scalp is open\n\n## Trust: what the trades on another strike were (ENTRY_ON_TIME_20270101)\n\n    PYTHONPATH=../backend python3 uitest/test_ui_trust.py       # 11 checks; its own port, so it may run while Scalp is open\n'),
    ],
    'frontend/uitest/test_ui_vps_parity.py': [
        ('                 {"status": "EXTRA", "bt": None, "app": LEG("SENSEX26DEC82700PE", "12:16", "15:11"), "app_pnl": 200}]}\n',
         '                 {"status": "EXTRA", "bt": None, "app": LEG("SENSEX26DEC82700PE", "12:16", "15:11"), "app_pnl": 200},\n                 {"status": "DIFF_STRIKE", "bt": LEG("NIFTY26DEC25550CE", "12:43", "13:30"), "app": LEG("NIFTY26DEC25600CE", "12:43", "13:30"), "bt_pnl": 1, "app_pnl": 2,      # ── ENTRY_ON_TIME_20270101 ──\n                  "cap_tie": {"tie": "blocked", "text": "the app would have taken NIFTY26DEC25550CE too (₹115.90, cap ₹120), but it was not free on the account (another trade or an old stop order in it): it took the next strike"}}]}\nDIFF["summary"].update(diff_strike=1, cap_blocked=1)\n'),
        ('            check("TC-PAR-0238", pg.get_by_text("App (live)").count() == 0 and pg.get_by_text("Missed by Dhivakar VPS").count() == 1, f"{w}px: a comparison names the other computer, not \\"App\\"")\n            shot(pg, f"result-{w}-{theme}")\n',
         '            check("TC-PAR-0238", pg.get_by_text("App (live)").count() == 0 and pg.get_by_text("Missed by Dhivakar VPS").count() == 1, f"{w}px: a comparison names the other computer, not \\"App\\"")\n            check("TC-PAR-0247", pg.get_by_text("Different strike · not free").count() == 1 and pg.get_by_text("but it was not free on the account").count() == 1\n                  and "1 strike not free" in pg.inner_text("body"), f"{w}px: a strike the account guard left out is named, with its reason under it")\n            shot(pg, f"result-{w}-{theme}")\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/entry_turn.py': ('7f6c902675da1e3b', False,
    ('c-n<k(Qex|6n)oMTqrLRrl?LHx>lICWvH<QNSz_^7HmZ!&=O@4mPnPP>KMa-J?#UAePO?3hm>T;4Tc(qEs?zUo_p^(muIwQ#g@zR1?##OTyBKq__KPS+g{7G+XrXC8GZWqFMMgST;2Va-!Ajj_1i^$IlKINb}_q{cB9ps^UK$-V!FBhb&-*h'
     '9L~*_TVj>vnrzKU;YVZ3@3Nv$y|gI;ti(nOLrj*_<0To(v~^ZOlZQmi((HA1@iLpu61py!?gx|Wf>(k!<#gZ`4rC;x4{2D-@eFU$CS-&xxLe<oRMaTB0iH&wEkN`gSw)rj2qRu7S;Bh<3@JSbTT`Vur<Q5dh$`i>X!br2RgvAPF<Fz)8d=g#'
     '^#HW)_hSY-AvdRchBu8zSP5+`nObR^0EWxxsS8fMED<NAdo^U_!O@NhYp`d<Q#UmOYB+X#N|#(4Y--hS>VzJyu2=cJt5T~BiUBK$gS1f`Mm1-spaFt4M}CO+GwZlcJRl~A){Q+&Nb-+(br{m1(yFCAuX=EX=Q)YCLoTp^5wk)`69nTLupkU-'
     'aaa&79~>Yl%O7nc){}#ArDc+#O+hf?pVP%GodvfyZ~V(kywI0FXRhH0-k>bhxy&Ydf{vXQ1!|z0(i4?A>Ijqhx)!SKdPiW>@D7>7oWaqDp1X4QNF`tWa<{zCs1$_-pg;cn5|Xis^y%+^e27LBTSuc^t$bO*f7Nk`G9lE6(v_bF`P=K|0x=GC'
     'OkvBKDE_}t&b^bePiQoABng6`<RGq6IkJx2a?V^|)h?#<Z^1y-WP$S$hT#K3drxDXyc3vu0TJ7%@92m9P^=-9L3%q7F+ozIs0WT=9d8Y!e^OQ6K^bUB&AN%u6W>a<PXWLK(cCA39h%WMbBchK&S``mrxt8$@=>~|2#$D;jHwQ4$VW9qKFcL^'
     'b;xp6A0`$`C8TflpuK?!5@hs>Z`mFRVJ_6rQl*+k?I0l3sO83ht7Z_*iZ^_t8K~_D#kQy+1b3J%IMF(tP5IRrVF~#Tr|ubT-f#%W>c}r96uRXwp(u{skGFE8$QK=B$!!nmxQ|;+H83#4aX1LR|4dM>D#u|T8Bu1Kx=?(pO70)y><Kbl6M*#Y'
     'ed0x%whEn4QWPlVSL1B)r$yyVBj?0bFbw0g@6cYHo6jk9*F$(jiSWl4pO6~{xQ<f($cx^Mk94iomh0T=9%FGF4*4h|b7BmJ&B<V&m(k&b%PfwcXadvvz(a_A<7fCJ%3-d$vU+JUsJv4~I3VtR0K*MG#N>|!h5{}8A5LV?(Y$+qSaVLNFhcr!'
     'P*W6MEq`3x+%6aBZ20@)?)J@3S7DqT$Cjlns4g>5X76vCnzt!kH9NL9!!;+yVUG*W-4S4=%kem)ePqs{Locfnke)nq8irVExCJd(-`MCd>yN|c24_LO6MMAVGmRA=dZBsb$f0^WZ`osn(LC_x{26EB__S6N&r-A=7LoHg1UgZK`wO1&W-q4Y'
     'N=QtdCtIJ(KKKv1Gtxf')),
    'backend/app/engine/ic/test_ic_later_orders.py': ('ca47e35df3913f85', False,
    ('c-qZb{chVv68~RMv0#9POlVq?m9!OL;C!~6`0C1mtpl#78jCf#l6WGy40jntH4OA2`V9AAeUh8mT~eehIc{?}oDjzpcXoC@elt5WenIY7xa3)M$nyM<XY)AYhjDnQxKuO_X~GmQs3;;{$RJ;LUUXiN-+%iR{*lpma{Uv%8q>+ek0aXe_P_1+'
     'y1i=Eotz!?zyHoBXQT6j!C+t?-hA(o$?3t>7&jesd%f=Ozy2G3y#>CL1t+1%B2m1QL?2Ad!9>i6g2jlfef_|qf0a_DJX7SZToaZ>`nBY^-SQaXtGFOC{sq~lT#{KKQcI{*oXw?A3eF<J<}A)Y0H$CS{!0b24#)|a#R)g>LY8F$j^kzvaLLF#'
     '{sdf+;awRg>LAV<oO@l82n7$TSS>`U2qP;{2e^WWA_FBdxk43Z<e$6{(Sm^l6>VO`A+Rnbhoc0DFO@z=+amzN>oOaXFxu@s^369SUjwJ?h#aK&2;L+IAIUzi#%V4JMa-`xzN=moyn2#r+0o_;MZUI#B;q{B?`9<erYcT(y$atu)qW#G$52*c'
     '%nMQGG-Vl^gCQ)XOU&m5$;3xCB<BMF6>-Cavy2=QRw@Bz0ndC^Wx>4;(&|N@(9_x6CnuMq>&cBz-u>v4$>?T6Z!XUKj@LSR06%;d^CYT{4HFSAfyJFr3o4b!a~{E0Bn^=(P3MJA-UHru$p(8twpu2A6xta8LPJs1Ho2r%A4cO&rxWoRp$N^$'
     ')$9=}-q0vBn**=Pwz%w7@25_}=hC@_^=TA`%7w3H@3Ce;W}+bQjsOyYJeYIknk^nc2P_gm5T5+~azZah?{022Tin8MgIn(~;br#RKX}0>mXut&RzCd1GZM=<lZs^_cbQL6n#MYQ7)T33X=(96FBTjuq=f?`{KcRmuy)f%sRGDNMYiPYoT+eO'
     '89R=HDFVEY38Eq-?vb%xod#^s@-;#Ez{3zK0Y)vmgN0*q&JqC7j^Kr;1a>xXJ)bbMo(KkkLL$Ls05Vv_F)7J8oU~Coh3EtJ)~ywET$7ck$x6qFAYgsu)!X#(G|ry274lyJ(op`Hhoy=|MpF^-W9RDp-0?8!Z1^@bo)jg7Vzpq+4BV5MUz2Tl'
     '4;Pz8s~%fK7;u3Ei4>o&fk<!CW&nWHn>m_WFIB1<;GrwPfUXf)Cdgnd15l_;xSTqW(*jU^7H`g=#utu(ZUZ6#D8!U1T$%X9sZf41xjvbU-u*;Rug2#W?`|BQ+*c`KNH+33fEgG9dVZ|I;XTbBg`l-aMnv!ka8Foz7csbVq9JkX5N??Xyo49Y'
     '#<<?j!)JJ;i;nY}fitUe2SC)FTc6prd4QolbuN3(ZSYa8$>AY6s^~+OBvoE>H@B2dU6xJi6aLvJn0+wY)l}M}6{(>N0C*}6mu|1;x6cJPz9v0G1|h;B>EQw<m^8@YssfJmQ_NScH?0!QZBq-7Vs3@j$y$X}WO%PotQP3z>Zck11h-fWk}No_'
     'T&Y87zk*u1Cv9QCSgDRqXm~}FOuM(_^)Y$dtMeyC^$M2FxjXQN<jWtZH85S23d(>P7CO2r0f~H_#gJ#eYwH;aKrA+K2UaWu6bF(<C3oXYxs_1fCiXX$KXEkN;tC#`|1&+(-~<+Pt)ExmWC#XG3di<7)AFwL9pYRbK^Qof1IP2Mrl{IVXKDr)'
     ';gaW2V8M00TEvZP(ljhwQzvJCqo?mrF2?kFgjMDZg6gqnHsSF_t5`iYSUqtb>w&guQ(zdu`Vo0mg<K2S7pD|O9baLpx%gpJ8`~5i#@LqV?E31%htb&<$zG`UXe;~wDYQQ`oLfbYTkUI+fK`D{8d#yG4!p1^*%vFi7D4+WF1kK>3qSoqw{g$Z'
     'PCwTCUu*I`K;IDTLiu<X%G1DF(1P6co<h(gVfur9XP+Ff)&j!Rq9!(oLDgd$4<H)`MBn^6GQS36$Gb&fO&iF%g~ve+nVS(@T4x%U2%0YgroROkU_@gjsb0@fQ2Bp~lt&i+V~$FL_w*9(`9_x5<+C=~_6@ZYLHOn|iu96k2Gl1d<eG-RZhpAX'
     'QSPC4dwZRAwCyaploVj2quX?URJW!73zzM<)t<_yPuyyl>+@1Uc`jC2vrV7Hg;YZl!%YI3>HyKSrq5MERM-L8gn-T~;WM=ZM?Ss@7ho8$lK2!uG3b*i6d}D^Q{bYxX9-)bx7rot*RF8!O^}P+^;)lY((3vIiZo6p;6UimM@1nD*SXfS0C)v0'
     'eF+^?Ym+T##sWPuy){4g51p-b)Yq*7VM{k`Dp8p_p=MP!?LU=AvnP{i_7xd)J3Uo!-@4RxN;TLUnu9%e^mxx5{U_qm=Fu;N<$yAZ{Uu#31jSNi>$a_$)7?R78q~F}b8Huh(DvJ%X~?o_j5OQ~bpQqs2mqqG#cYMNZm#V2Ru{Fe9(s1E`v-&n'
     'zfeqV_bGe5@rGuiwmD^rqB7dE@J-S(t6HdS&3y8BdhmRU?CSeqw}UNt-Qx{$GV&<**-?Q`6;azi+XINNHU3xB_WSJp7H=bHQ$w(?okT)B=p0P})94K|wA??OF*8V;{}UmWW~d6N$GleMeQ80znWv1vESM;FwN(8#&*`a*17sO1?4-&&utuH-'
     'uZSHd4E4YV+AdrJL#;{1a8?;oBeI>)$vQQvV%@$2P{evd8ki?)xVuixXX_5Q1Gg{hH~e#m?azhYtFI88G4b{}*-VdH0D7zl7jEH<g;hd}9Fdpq^ygJ@``UX6Xp{g>?mfD~vf1McYzx<5sMKu?TzuFR=#i}3^ZdQ4Hi&{k=1B}`HUL3--t?e%'
     'yCsRnI07sy+moX--BQxd*X^8C`{t$l^9qzSWBV^EZNmZ>>zgaJQuaLrQcKM(Np?+n8e^yiC#*iwhKcO7=N0qGt5?gRz3F!ha{wBk?kKo89chpR6xz8JrS9fcO&G`+${&2VE5uTl0QD4`sC5ot`zx5hh4b&7SW?U@YiC%Go`!nb2kC0g6^)o;'
     'bP1kr5ult8p1VKW!ReUq^zN|Wk!++r*I8l<qa5$qLo>?`hX5#UxM;BJz3Fy$GAhJM;+*^5!HFlP&~<tz5>UkXM}KhC?VgTM4je)krJe_&ad6oz!0UL4-!<_TB^Wk?rK8@1=}aPq<4gRDh1>7;-}>ZRpB!~JeQXXj^NM9U*ShZgMuH*f2Hgi='
     'n-mP<-Z!6{WZxM&ILK>MZo8~CLg6!(%Y{&M#rZN>o2t-hAuj)Xj8bXfx%w|-Xfb^Mcn*YU+Nvz!Lg?xa6xHhd2N4*krT')),
    'backend/app/engine/test_entry_on_time.py': ('24c6580aa5a46ad2', False,
    ('c-rlK*>dAnmf$<T0u4up0UKhG)RGcyR!=%pX)8)rYEr85RBIF{h=e4RNP;H7q*NM3RP@7qz{Gq*|HJ%FeaW2dZdfR(?3#J#b~rOZEO$Bg+_Rr^zwoY-@m)Hf{3cl}ev{5`vU&QOGA+tDotMjpIG@L5HcPvUht3zBFTB6~@4v$T-r>plr$5FY'
     'PvY~V9}nX}Z}6tq@AcKw;Qam8;9x)U-XDJ0+S%EWi`@gc*z1Mf`Ma%;C;0VNuh;AU?XUk14eWS9uix*{kN)1!%f>vCY#dLMGF`^`a*{3!7)uC4InQpESrN&<-XQXh#>sM3c*%SMm+5tuPAA?p&+ojX^vc`R%NJ#q&%MPm8>fZ0zD?(NJ6n1*'
     'Rd1HfS7quIWwI=x-FaSmtA$tQ-gWjFZl~jXJ}IDM8q1JcMA+dFz42|H7tm-{7SO;lyMycNWj>>~##4Ca<=6B>dbvuk^JUtF<~*<0yT7Mr%QTsKyaqV%Md8746a0RB2QR=hX8Gq7?@k|h{6#)Xuky)*S4`7%QShi}&SQ8|;LLjmLjY#4=lzB*'
     '_wf>kMqSf?YiK$BoGxXKs*MGMBArCg;W!0|&`Uh>h`@|D9=serSbB?OWo9`^9z0l-1R>(Blj0kh=-^&~pQbZT<_P91n)<{`mMMI4mrgwB!b@(FYz~9VrYW__tF+GMlY9+}Pyncde2$-9uL=U(B%P?<L)GK<y?1={heMo$hi_jecd7Tg43;1n'
     'kMq?WhL@GM2K<6Vvt*v!;4;f^TEl|6_2${lZTThqNN-?%ghXDE%+%U;4P*s3ZvhT~Aq6a$g&+(<xH)0GVeHm;>ET)c7~uPSRVu))lLs}kT}GNk2FS65m0M1}!P|TH-Vz!H+?(agc{aZ(==Pg?)o8g)#-%sSiZT+g-@@Oj)%|-IQd#165wtK#'
     'X_SnDOPshM0PiRo@(^C}R&#7Cxq`*Ih82U!c?Cdre2Z6rj0=Fwl2;vYby2GR4({RkEGr6FJHeVF$!IG59*lXN!!84yC=0cMvThOoxaMY4#zKbu=^xL3_;_;q_WXyDP&aS!P~PVA?Uz$K+P!gny((ABG>*M&w#b*IM+loB9Vt2;xrZ=K@5^a+'
     'rS4?8y83gG&((Eas4HF|^{aT$56WAFA^>0CfZ^aaLfoXW@xUgqW9gB+hQA|yH=@rb>9kDv^+i(N!tm7Fr|^>>ln)D}T73Hq{+*^LfXT%o8B@0>XPwTcj~~yy5n^qC9|iyvSl~DgyUVo5r=Qax>@HyI&dcIra2a-BI$i9ro6U=KSq8nx!zNlE'
     'cwc+IwH|)h$%}3}|C}xJc^7bTl3pjPX&Lxu@7^At#^;A;=kbpp-yiys=l9`l4Jus6YoLQ=JVlBP!~fvD_`ffJ;QyQqy~CZ}fMEke>cY}qXE$A#JAn4)A)e+5V7vktaI?3+KR%Do&Og09Km7iW@w<;FACA61+ti|vcWD7PZ_Jw)$9wwe?-(Pu'
     '*v-bOQQ()-3p9E3?(kP>aS2;aaPjEfr(dJRBAupV;>ghE+2Qfu*<u&P16c2Pj8sXQKaM}19-c(r8IjskB$2Oc(F{&nJbHJgZ@qGiWpSfgflF&`&JX`iI96H|W<^b&{VFYf9@vfkVeqOJ@6++h2Hn*%zXR#5T&{r8LUZ4pzjlnOMROG|b7Cmc'
     '#i6?YiElsGBD_1*bZ?d{fxpDJ`D#fb%a1?2d>3|(&dww6^zGT%;rqz@@b>8V3~1$tF5SN9UBX|No%e752sZ<ellLO8--kcjq4(PVz5qV?VVMDs{D%15ZL*xFMFDb%;^_s7K*%M}SE<*3<DKN6J7-7laX>-fpPzjn|DlgWlcf?rj6AtJFn7Iy'
     'ABLTuS6N!ZXVYYMHA%eddE|YSz@M+~hF(k$1M6P+9H8E8_dA^q(D9~^haHkZQ3x}P6j;k71G-qoMLB^b4YIt8dwG6y^f3tK8~ksX0)L*v2m{rg^fbOr$9F+F2C+3kj)>9}aLBYwvgye8rHSmC9+>ucC1K&buSZ^A-v*&|4#V~@K(h8Oy~lF='
     '<UL};Pr!iig>+h^rWL}2E+85#2z*t4-D&g3qq8%o&Hrvl%+_zcN94Rb@bF^zrq{c~R(O_48QjhanGA?pv&bu8-QZrgSWGiunnUSP0Hs8P;447N$iorbhWzgg{sop?{w14V=OaMiu#0bk5-?i?A#mwy;C^LLsJ@GbS#SsMOYhRbhpxU4?|tD2'
     'orRKO1$T#}dhja=Xgk5*{_X$t2dJso7yI&0=-nV&r#+1F^7t0?gU-9d_|xx?LB2m#7jWmNqm%FH4ql+_0z(??Zuek%{<}lOe7du9u#0z2&7Hk|?H#^@?{u(zXzkHI?)yVe_v{}J;OD9Nxy?^`6#nrJKgFL<q(53Z1Pl2?l5>k&phksK8YVeN'
     'W~d#l6BKq)3I|;Z9vpv!IU&qQ`5GtFsrm#pt}9d)KxqXAHigcD!M^uC9eYT7kTl?Te>goGY7H62kWBu(D#{rMaNgDGA@T@PFygRta`gQV=Vrzrf*l?o`vRHWom~a1PyxYxV`pE(E>v&{{O^AMM?X@~3l)IWeg3eg7bbk_ygUAQc6ern(d+K1'
     '{`%dXYPjFsRc-BbdruA2NK|-4_T19NBc%BTG@ba<;oD>EEr8uL4~O0j?7b59ApIoO6t7V83xac8aNH(DPS4MrU-)dEuVYZP%ncEmW5dc&%QDYV#EiAT$pYx+r_dC<(0L6r2|z5ghsr<gvGSeP!F&ho&5tKnz%{3+16nsx6^=zoqxI`_#(?vM'
     '_fx){3aRyd|0BpisF}NZxL`604<&1kqyz)qFx!SzWNj$my&;Ac5cC{FOBZ_TP?yAh;%uIkaU8(zxCUIyCL_ZE$=WgU(MYm8+(Ax>3p4U@knn@L9-V;F8Of+(=Xp`4i?~ccu^;siD~UYm8@m?ILJVSLioDN=Muc(QtW0M`V7-U`6&CKn+lG69'
     '5Z*m{2VZ^<l={;jyW?q^ECcf#XV`@aMtp@smCI88P3IGRbt6~Pyg<HB-|;6%@ewdER-QZm4O7%z{rE#SD`JtNa^QJJa?nx(gVp!G9dSp1YM?d(W?d6E^8fjV;XnWAhu*iK(*g8%eRm>dKFMW>Z0XYD&F|DT8zbaLGEK>fCvV*#SG*u;too+{'
     'F};fNt+kAD=PFTfyFz?R)h{C72nG<S<yJPCrldNXMxFL>1RoL*9rQmvcR1JZ^)(5UA5gKauJ0W@!ar~Y*kce3!Ry(O){nkB@5b-Hi@*E$@pl(~S@@Umn!T2H-Nk)(wLmc;c(mCj(&C{vI3V1%x#v56u)7OHH?-ukWQv39#`AQ|hTD#Qh+C0v'
     '1ptHc9-#Ge34DhvgM=^Z$}Rvgtp;M=_4j~mBagWb+tY|HSEYiGo+a~#;I2DQ%Px@g07SzcB3zHHjj%NMDY3ln=VZD{VKZXSiRqy-EC$#z{WA!v7X^aSKbjY->+5WsAve8V0lQ(Ftc=;AW59Za<!8+4ua{}+J*1^yApsh>l}H(Y_5=U$*6_A)'
     'llo%kMM69X1*`=@HVmEi%H>0S8X~>nvb8UY^VM}W2hro99U|RDzQDGSV1yQe8H@mcF=klnOptLKWu1X08#Cn<YU~i=%GMxrV4*3|(0iPsWO|iPLDtxsc42bZ-4sa|tpbVg9z9?tKSgx7Ci6mi1GwNI1vCbPIYrc9Tf>v?{`|1ZMmV?-jw*XG'
     '(mT?;d`2(J3$IrR=L|tMtX^l+DdGPj5v*D#Ko{7YP7+R5C~rcZ+hd5$K>skXe>Dv_E(>|Dv;mAd1Y@LG3V4Z)eeoh$kPRT2;AEkd`hB|(SQXH8W1+Byp}=;sNw57$ldKW|Ckqulo97^GfrL9ES{vF6wq639;$$@e=>WKe>2IbL)%DOYlUMA+'
     'S?F}cw!WCylj&tltaeu1fM)7+#%xS?r{A+1J?owqH$Sqqrdw?pIga}17q(1dK)e76AqFi2E^#jNaYii8bobT$khZ)wTCh!<F_b)4_!HI<DV~Fry5sS*U>q^s6AQ>DM2f|d!5bDZ4Bq;~K;CnSzzmwfKhR*n@^-!)RcuAU9jwyNs~pz<dOlL~'
     'c$mQmAK?!&M5OJwg=lZ#BN`3<z^4}1n*o$iJc;m%HyZLly6Vak`RNW6BrtfB{{}3986A>c4&^?4!E^!dK-1SZ*2bG;<1*N^0V4LDk^g`N+&w_E^d69%Z-K})z+1EpE1Jnj%a0XAZc<~MjT*3MthqP6fZSP$%>L=y)5A|O{R(+G`Iay8P<7fU'
     'J1L^X>c55}h*%6kMAUTQ3LC`~gdm_|ZDNI%&+6Qa*$(<$gUY)uI}`?rkEthj<T5-Qhoy}$_Y!49I2r-k4C5~Hvay=-oiGq&N`_~S0ejFp4)ijxtkgk%H#%RgQe5aowgjrzB`RoHA>W{!kl&^AVkD|H-WJVzpcU(FrC0ZNo?f74qE7=F%!Zcr'
     'Js{?A(eHs0a2b+dA{&c&Z3fz740N^#5kUwPN*{U(MG<pRP;+RQ|9G`T_fvcW<ahy$8g&q1+U|l*yW?cJ%!r{NY}&M`3m<-fQivkm$yp$#@KH97#62&1;4BAq5=e?G;@AS4Qp@zBvm;s792Hq>h@h*oyBQ?Id_6aT18Fk8MRzl*V_uP?clx2t'
     'oZ$sHnjspC*kMmnK}d?Q13c0VJ#w+9^JeXn$s7x()N1qg0Azy&m5mSWj^NMG7TXYEi69nfOw*vwfe#e<eB_@T{<m|Ip<vs?$i}JQE&9pFCH)A)s>K)EHBiM7h=4^vfrf0rY8_JZJBL$yUz_iy={(S{hty8k&`tpiFxW6CHhcogu7ExM390O#'
     'lwm^rKOi`u+?E!lo&~AGMDB-8Eq6;ZVZgk+1ne7cd>=%Te%$Nz@K3h~zqFEXT7snz*rA7SieBUgMra2y&&iG}ZhY3k*%XVaCVh#Mn-3*QVLBB-6JsB4P#nlXqtJeO^4%98go45bpH3a@1auyuC`GN3v@L-FBvufcFlKCc1Tx1gSs;m#Ias#u'
     'u+^aLE-J!A*+&$)C1c3fIGinQIVp47nk1G%ZBRn%eSIyI{ZRYx<wesH!PCXyD)utSHU6sch)rI;siLZ~Kj`bPy*_h2CLP~`^3MP@7J#Hcx!n5ZTd&_E6M&8jx<S)4iN0jCLyL35@jn%_4fD-eavzY{pf*?oO3h%K05DCjc~Lk7%fv0A?5X#p'
     'gwx2ci{2%Aag@CY7ZRIsDHs4Sp5q=@K%%{kdTY<+?lgie5GK`BN{tg?U0KJ$;+q<2Dw^}WihU(|o3M|H^{3sAqeK_<_*n$nf`Rwjk$FYmMiH}>psP2!=<UbQA+$W99A*{@N6}1i)RycbRWSQZ!2q|PO&ZxLtZ1S{SuttUox#QdsisU~v~F!6'
     'bY^&<HllX%(DE|zd_(z4wdd~Ahob)WBWN;@KH6(yvV!=cI+2YGElBr<(10`*UTpO*(R)I~Hhdy3drt!I1$J<Wi<T9j_m;_goCbK0n4E~dG>9i29_b?}OqUBwbU=x>Ix`@gKT%NCJXsXCc^R+M^lthfvNC$iimtX>GIdVo#TsoR0{iQ133QH>'
     'GB(yA^@Tm2qc1siD6_G-Dnhhb0p7L<(&8T4B~?WOG3>NS*_M^mVzT*~%(#y}>M0nZM)n+B7NAZD*X0VmSTRO5;oXa^!4Ou&=YTt3OcX{6b-qD47-d{oJ)jlNn@>jjTihFi@s-+|09hd#dSAjVUR4CBy=$)&BWu`tq$iIMQm?TAQ4pXCs!VnG'
     '>22~kMc##hpd9d7MQ?u&!$8*?3$tj9ene>-?h~x>(TDEge><%_<Ib$7_;N(rGD;a1te(Or+9+31<y}~Ni~0k#k&Rg9qMr_TdVZA!It~k)Mgi89D62Uly(NCq>&UsDks?WDXr>&GPezUHN~n=7kf6Gw42(*nA@#)mq>CLWNxQ|0Xe2yT|64XY'
     '?P778p#!e)uF?k;y31Onvu|^SscaRk3$D0!Kl92(a6zt3<?k>S^MWkqTV8H{g_dC?)ms}r2)+M7ck+;C`m;4NA~>-)02-k^Pw&ehD5-7a(f5%am!(`$y9m4fb}v+R=1%9Qw<qMY79YUS+k)rX6QF*Ie;(D_o(>hDUr!R>umsUP07TUu%X1Z{'
     'z|P`AZ9CB8@+Dd+Q4j+7rt(6zL@kbK?gZ383KUoIw`dGoiV}e8on9}sB7jgRLj()bie+gQysvB=!dS@(hT7f+CA&F#AhIn`@`1sI7yV0xk7zGX7QDEq?z8g-IM<*@u|UTZ2XyM(+SYIF^Nk(-&OZBg5maP=NGCA`2nTC7B4piVRUB7}A}DZ-'
     '>n`Cp-J}J>n-uK;=tKHDuW=B{>o(Gawg^K}CX#v3@0tL3*(O36`Gx=d-~PYD5lFrPo{l{is9``p0uyjMDgCfRScs}S>Mw{$7+%JUeUqcq`^at(LO6WBOy)Ofu-glVuk~ywWkXCMn1it;`3YBPf|?I1pPYbD0{-2iIFpEuU{nMc6NMcF><T9r'
     '|F!t|A9wo5>Al|o(;s&G*H7Bz&qm0wi;PM5(V%CAZoy<PGBgeaYvqEjVmZIeQE0xK?Sf_wpCi471adOdU`Ugjb&-iw##Ei;IV+z-Wo4+~2hovn@A$Tr4pi{~jT%!LT3=BJkS$3+LYB=pVb73VD8eh09rIGVykPGmLAp_-<VL+<5hC1>)YA<#'
     'T<z>e>0_q98z4>LQ`oWA$cexhbhj%DQVFuysV`6yyostM4BItkVF=bNFeZiCf-&tFLl@=u@I*@{-kjQk?leQ^P2vHz<FnyNu)&(V+!0k2`sqjNUhB+v54s1NXTJTinG^B0EQ6fdBzkkg0DxIB6Iv$^JX>VG{OmfPPEqD2#|>owp_AImhGJN~'
     'c=CJp<W*D<t9}8&!R57_kMr)(Bt&^R?v%v4hJL*(Xy+S_AcUPl;c~J)_GKy4$>#7M1cwUjk@$;B@IkR!AiwFFFKMBiFF8m~xvq`WUv-+pOvEvaSI>He@uen@j^ko^^vR1u5oANpvZOva?YzLf+2q|+y1VVe#O9ivm~KO^e=(^VJeFC?AvukH'
     'F!+Q0sI@mn<f=D}l|}M~0VuSS%a?$oecS*o5JFuBFr5OHoR9YSBlMZX+DC>D(Mx7pbnhB?r&afy8lyXCrGyg<9A{Nh0!>|%0eliRD2W8RXVmZgy82zU4NL!3y;Tj1opB$IPTn5-_S9r>oG(SH7yX9ad_}q|2mlStzoU4uY<A|rZ-4{$Dje7%'
     'Z2N}i+T3N$5U4U3xovoi1v?lTvuk;&kyw&o+mu2|Nrr5h3N3zJ&yqAria>r!ax*D{r1`baM3iF4;4kI@0u=$uPQUvG=DoI2#Q$`7{t3fl%>}Q`CA?=rY`cvW>@pL?!I2{#&GKc=nU@QYr&2N_>TBkZ1LGD+3d#F}b}ks}?n7hY62M;KqFlgK'
     '2a&gP8L8V%v)p~t-PKW*<l=dOQ0T-?A^oRxL3ALH+~Z*!vz?zvs{s%q|C6Lc#>LMokZa@o`r6v00~e0HH!X17(=3%+6Ca(34iiL`hqN4WLMO<r<vO>;R`p_;ub}lwq|~0<jP0_bNNE9Xttcgu33~Zawmj}`f`42pH=g(ip78C*LAUo5d1|*r'
     '`YGC76zjz_Sj}<Y3btwSAF$!)73!=yL6&7um5GWB`y201f~9}5g8A8^2(Vxc0<CNy$8O}si~C5~C97s1d}Pxm^{e2(AnQvEpERamZQE1cR-ooE1E5KDgTo7KiW}^Mwuw=E94$u1ieZwu4BSEEIXWMb2g<b2>6-!EDMs5((cL~O5X91sKAiuN'
     '*%D8WZhrWPw~F)zJC-|JA5YKyC);8};Js`ziN`HAasTA(a7bNxyFI^VARp}Z`#^o4EOQUpvYQR<K-cjOp|{)c<*<o!Jw8>KDB*yUsgo#E*NYe&TDg6DI2`OrDdn&YD}zWf_~sKQLLM%c`4WgjF5Y<AEQKF7n+~~Q<dqK+x%7A!*T9GNQ~k0r'
     'weknDTo-q-<=_M*>XMiAE~bbifG3(|Fr+-j<WHal^VlRYP+b2!X4)~2IUc7itDrqy0nv@cEtsMoK6Oami#hl0-H(olC`O`;=s)FZ24A^*-4^(ng9?$MJCXyyEI2ah{6uOnonK6$-&n-Q@^SoYy38lH39>MBhs?F5t%3Cd)szLSPopO30#w({'
     'axUy$ctmDrM_}S^Q5aM)iH#9gDn1G=3L_p!V{Dg1se~6kzUg0b=WU7u^y0<^#v>Za&<n<~6L7^c{xk7iP6H;=YaCzrO_TCTHjwvPL%r4%$R1%ju!@UCCKZt1Xw6Qeh-w!E3WMPHTE0bqi(irAb{zlVNU?g=hw>Hb2PB0!mP?gO$Wg}mwKi?u'
     'kT6MNMJ4#i{{DhoemAbC;KmM5a<>MG4=Mzwj(-kRc)LYbT>xcwo5S7Dw67HjsK@pcE-}Cla47gW>(fXSm{vJ1A4`(AcQbxt1ouIY#n2Y}SAU!AUk#ErZ|$Mlupr{udl{klh&}z&@@Xj9KU^Y&a_4M=gq0CwYG_pLVvGh#j2MBiiyxteVJ|nS'
     '89VgoB0=SXas^o2;;qjzFK$Jyio*i>CCOf<he*F4vNUYNPxG5P5Q(JDvU!lJ&U5aZ&Ex2e=?{8MqH3QMn!o+^-w8ZS3Q&~f3EO2$L_TGhQSw#F$^Z?@3u-(rRPaZQ1|{LtSdOJJZ00kr#5||^G?<z=O_no9wteLSC<t28aKB5+A3zEIrVPLe'
     ')Nzlz1oDx$VG%Y#S3#*<!w#_wXvoC422T@u7K}%8RXpc9$)+n(uBuSk{(py-4i)NDyaSs`{cQFOG}_?(-u`f>H|!0%gJ!Ec+CkyDCL}B5zZXHNy<t_ghl3SSxkBniiJ_o{?uM7GhWIy@As$o*91!Zn+%xS0ZTO`O5nMTnV4JJ@P1+d$P1OXi'
     'His0?DcBZ}agM%2hnh{NwBW1Kx|3Xi9<!R^U9zt`!4?1}Ol9h)TYLI*t?_xk^#&9IXgS$t-P@#K+ZQPv5kmN42pWs4tD9A-ugh!K1dRf`B2BBYZ|pC>U@_3rqV3UDLs1>53{3Qqe(UW%1Ll1P%oTt&IWYQ`1LNa|4-K}hCO90}#TZb`g-<bA'
     '!trW~H;9&#qxOAmTDQm}ueCU)%ng+(X?w4PpR~+o4_2YuYxj@6X`N5Mrz|EQBD1-M%w?#bXOntmFA7}dd1$wTZG3vx(*XBytm?MolzYzi0!!TAG|hwdX_7l#&CNK6)TAu(P~2spEKJ;KZC*QT+)aHC6o_Sul&C3+>nfj44RhAk$?F6|?<fMD'
     'jZzfgNbhlxfq9w`^JdGGdVp3#^bA>C`~tJwl0~qqGK1F~sTgwp8$W4@4O~-L=3bAZ1OJXsx4VPg+Q%J}r1E?lTU0pEX@EH=d<Oq>2Y^n>PeB}){5R0_PJPbSqgPM*rQedA(=utLzCGU#2#(D&-yt$ho#4bnE52gT#gu%aJx%rd{xhVa9#yd!'
     'WSb=?S0AHjJu5n|Ni*9ZZ!u4*y3~!eYTacI&IR_!gyGV9*cJ-WK#vAJC&B^cUyfryDc1`~iNjbzq)0$tmZUA9C2m-iqJ$8(X%J>~4G~6FMzQTMiUGN#x4V6d)~cETHd|EpR2N}8yWb|KjR28X%kj>%JL(6-JlL+~M&uI6iXmXaYUwGq%}i03'
     '7Zr_*&?%~gVrf`h<aPBC<+J=^`%;4FIBH{uAfP&{C{Hh)xc3!s;hsJH0}&bl`N*X;rs0euFP=GiOCx{=?5;(>n<_J@Z2(m9hJ|ef3(iL&IdS@6JA|ZqXi7e<k}9Y&H#Sa=yE*!8#NuK?Y+$PqNWSruy_h&I@LMu3l=)P%eQZ_qy;7nRw3`aX'
     '3=GxhtXwgCV?L{`q(z+Kdh#)T_ru$x6QAV)pC`rBW#_gHHxXm;%{>n9vGE^%@3TnM?}@vV_rX@5HbTEYP+@sp&{5Gh6)Sf{gWO1icV)52YI1nF5nJ5aDE*!8?hEi|&=>q^zz&LYVFi^o4SGRX!^Xz-V&Ft%KZ(x}6DD|})g-x~Y%)=?GF3^='
     '$USZN`<gYy08e|3u;$e(mcb!U)JVuiJOlu%!8@b}gHZdr2t1Cz1CXMR^UFdUg5!L-loE&x;@q+#O%Q5RmA+AAQ>=iYBRncW0WhfTUL(({*5fh3dMZ?4Z`d8wV)d%^cD5TBn~Pd@r4s6l5-!AQzf2cNw&daj5k|_RZ|2F3)8Kc4^=K`hkLd4+'
     'U^BwMA}<?d^^{6nMS2xRB#5x)d>y4~zM=4UneTQ()}{H{_I;Tdb1DUn!G=R^YVbAxY-02W#*8ZiZ^!w6dKu26d0Na574)tIx)Ap0IHat?iET2|CWGvd4C1m3-sTecW{AWiUJh@bJW_5-(Ud0I(QT=4id!gEj>rhsD|Vtgc=(b0dokR;e6`dt'
     '>q?oMSQ!{C?-RQ!UX>X##w{ww16AgG`S6YKCaXeCDGDJm&nEue0P9^gpC*%f584zz*Y;$#e6l5xQ-DqWsLi0cLIl>gLoQDsSJ{Rl^eS5HqM5QcwPS0Ql-A|N-vXa>2(0}Ssq9OaQw?>4K-2(GiZaoDOXacVSZ9hLRDdA6*pe*Ih=piUaO$h)'
     't0_-a^bN*Oc*})n0wO2X{FdyYUzf|dTuTd-HV~~yN`xQR2EZayZ+g1Ol$5G^F$ddbUb@}a1rXVe$Owt0mSBVT-}J2VlvXw?LJ>wH>H1uPkS#&YONPc|p9{<{O_m25OcW9fEz2GGs|zXYJ&Ba5t6~U3^_%PLHwpFCoQQ8h*X%VJ^;)zSQ9WZ`'
     'R|L7Pi3&Gm6Jc(K#inItVpTS5{X9gb4@#?3q5P=JP<9&CDPS7<Yl5Nw0x-N*nd$dBuP?L{tT&X|i8PzWfEfx<(beCzQ<?8@!i#x2BS}X+(gDYzO<mr!Q<r@)9n8}b1KOoPSy~h@F|Dy^b;ahCj%t(V#?NZyi<ko(W@$2~So26|7k~Qq5|`KE'
     'z#A=KU!e_O)p)zYj{cG@oWu>1CrF&YP2}Q^)3BosR}4MO_xR)lw<2ZKc5s4Nf4I=1I!z)7v`8xjQUmfHPy%LHbE$3At@aVI+GPXWiJ<io=eF|zjKP@HTRz8uPB-ba2-Ms1AfE@@lpk+`pE=S1WMp3ghp3K=3iq(^byLv5KAV)FHFOF+ViQl^'
     'WQ7HxQR|<A$Y6?0v0lF#kJFT;2o576nEN192Yw`p8z=&ENiyxWqaYSq3l36oE2}zcvxifK_6{_cdx?#u=9s{%XX(`@|7xVFEpD*-p-sKHLKLfKtEr^~QM3)00;K9u8-kQVOFI(92oGyejc~io-zzMi=4CPJD@6UmgptZ&3zWldP!bQHs8~_$'
     'IxyojhzSCumtp@SYjR3OlVOhJUpFMNqKv5$F_<Kz7TPFa6~(1pF;is{5G<<OPSZmiuG${6YBB*$5LcyBGt27z!>M>!p(dRKkA!<QtbA(UYHog-L)IE#FXFt%Weq^-sm5TdGh$5C{M9O(mRm5GevcOan|g=@2mcY(EV93(j>Xr8vGV`Xlz}4Y'
     '4c5pe23@gzRk+2-BQr?=tvv4vZ6LF6fXp^pusTE$cLp{^giW1I0>6*3B|~y3KQGEkw9YJ>U_lnqON;DYh&Nj6v+*ryP2M_1zHQ7_Fv6|XLWu_0tyt1NZ<w7ek1H8iN`wu#<o19rb&;?^cSltT8+7*oyFTO0d))&w@z2$X!#mY6DUV0w-A7dT'
     'JQkK%gFw<o@KJb-+I5rTx95lP+3$`{{Yzr4oD4^&RAF=mNjW-j3_kj-+Oj_sdeO9d2DE$1hH6Rd_h9l*S%)xk28K2+8!NP`;s7(H-EBmzstE$rK4*JW`Oy6)K7=pd+W`Vqne5({$!I|UX!n{!-D?H;UVMnMhFss6LKb)daTYxe&OmV&L9fYH'
     '1WH<W@LJ&pi)tIOqu1T8?lBpJUGZ)&Y}#+;XpN|Ot0Ag=<0WefHl~=veD3`SD3WkUZ~cIez1Ipjj5mM#>%SZP(0w4LJkq_Vq4vqcQy%k|l@rDI8&S5j$A6Ygl+#GRP%)#BOfI=SSkJ~z@6j?c3+MQA1EHmLZ>F^L=xZz3@0EV31|dmH<jqU5'
     'T@U*UJD{b+WbUO{I7(6I*guS7hXM7Z%DL2w#l$&P@gaMW$aP%U9M6)$F(26Jpx7tBk5T&#6uAvAnuBE%qATqP8!3df$&9L>{1R$X4MprX8_vi|XT>J6x9aGfMKQ@7*Al1L=52JN5e;KlFLQBj1pY=*1OP|!RNE<Cy2xWl)ChG~(JxL(G0?_P'
     '-5e>|Eiuq4@Ee^8c#ay-NydE>DUPCCq<`q5oiV<SVswUbwB#W>9tS1a#_VjsPDb1l0b@jetNup(k1Nvhy$kHZ5Po$NrPybz$P8X29xQ1X!HzQMrP>LKYLyz{x`&!PjDj{V<)-?QwqQ)JyBV#Nf6$(ApmGcv<!n-L+O(UE4J+ENR}~AH<N7%F'
     '-34~DM+iek4xY%mNe*?uzjP^nMh-OlW8?&Vs82j1YEt1g`{Y6DaDeGefmmqo(a!TLKvH^4^>*nks`<l-CLua<I6*;euH(b+&rH2O5bCkVN3@UJ%ZGU>ANDN95~yCB;_6nBH1(YKvKYJ6&G2bc7|Q<cbBP9mwMx5T0WE4j=CVPBL6rA`N3=81'
     'tivaoeYjbtp-7$zu2YQ;Tq-NJyG?nc4A1_-E=!XG<g3r-2#}i7NNiaJkHe;utlHs<nFY7$gFvlfX0Z({ZVm>;+BeO$##dw?Wd-{xajU+BQ`8Cb%ZLP*q3*mW_i1QqSWEJf+Vot`{yLdX@ubl>!2%kV^NzQ0$6*t&XECRhj<$Fyv%q?6ocKA|'
     'JL$inLpt8U=v|uR6bOHw4dT|r!4UNEg3Mf8Z}nM%>D2P>yo3faox^^VdHjw^g#Zy~_3}YOxS8sqLqeUuK>%zygv0L;-iXNO97@8qzQ{Mp2SEfy+<X9r;`}e})8aVXeS6a|4tHSWnm2>8BVi;f#YOw3jrzut9YI}Su?83S7&gYRmSAb+{2&pb'
     'Nzm(X!2+xj8WqK?$X^mBTqw)x8V}Im8Zty5Or+XWE7(G52=7p{5cvnUiIG(B;Fh%%qSGabUZ6qrFDs|R<QVt|w`Acs=;q}O;SpuJ9aDGBAM6cwd*q|!nDmJ8x<yT?Qz)hf^H}PhG}9kCtmviWX&$Rh)hFrJ&9zj@%RH7CdfMb{@pY6FOO$9r'
     'u)P-LWT>iNKVvN%f-XR3fT8-K54@wwjTE;>wJQ@rCqltGSCvEYh#GecE0w7|n^eYZr^0FeVa#_PI|jxI=c*X;+m0q<YknIZbd(ie+vQ()S_6Hj&q^6tX4bF0HYBoM`WAs*#Un?Bpdl=EJOj0c>Q=&b<xB@hlTE+D_`UI<3k9ub{1u(L&Ab(}'
     '|NkIyvq?q8O-bO^OU&8N`2ROs*A7~2+WkHowfnu@Hb0-$43?6F!891%q{3gK0-aU7WeGj>yh3bC6TUOpLH{}h4(MRcN?_*8B5U@yxeku89bct4yp$>#Ng|M>f8d4W(BSU0U!3DNaCW@|@7s!7PzBSz$W{GYBoEJ8wv3w?=3hi6D?rPkYyj<b'
     '53uA2$AC^vK}4zfR&mvH20~<n*<h=W33}K9>iVi29d1(bgzfqcC3wLHkrqAtmsof!M}3^Xq?Q2?ug50_jntZ3*Q-&(!q5x-OJk~u`M8}HLi(DMZtA45edItJFO*<SqktRQ5Y54Om@7x5L^}kG#wo(r1_xjh;_qv}#71wP(&nuEdI^-TC%7hs'
     '3T;nIN1Y8CF<+qHLbBA;uf1)A9)s8|7}1#KVXKXy4xU!wts^hcElI*lLn=9KzgnQjD>EQogQ;9;!Ytl)ubpD;OQJa)0DNt6Nws7^2|&%PDc~4(W(7FZ5lOtSwF;stkWfs+dSx38zfN{(J&ExJAwKL<Yh+h1guN39ZZyzeS$wFp{t_W#hf6S7'
     'Hf5uHnWZWsC({+E<t90xJ>0DUUn?O>9P~+SZw)=oGR)-EX8-46lwS~%{4$h2*tS!G*G%%3qF)vuEwO`34n<g$R_ZDmRT`s((}{_IEy+)y0$u0Si=H&ems~miHGyc1rR>_^s9M;5I%23X4aYapx16D^Vk+Ht?TA>z=561%pu<I@|5`Dg=BFGu'
     'c5%6p^X?BRg4=N3+9I|vm4lvUDwX7JUH1^vXE|JJ=skW(D}<Q-B^jS-j<n2QDz7G<T%J69iRm31SB1ZAv>Rf<<0|Y`U^-(F)zArO^M<r~Gp?iuT{%64PP8%^iijfyYh66H%-s@JRX8YTu}+gwQ30qm%+ocO(bLtefFrx-a#&^INi&p#fOSDy'
     'sTJhjv=|OmUDMV!*37JXk8m6J;%wm$NezZ82@P_Ni4`lBjXHcPG@%Lrq0@LIY{S5C2%XL^%q8UGAt-`HFNjLur(}d@2vA=to5?C!F(7W9o(>05h5ix0hz2!h_;2#2R?+!$oyb_b*GWG3Y$&=r<vu!&Ij91!`_D~T+tY5On7A%iL!eNYrwJz3'
     'b}`*6VM!0?1w2{vOLLOzOLA9QT#>&!IzDcy?`fGvdv(Nk1(c*#IIf>sOW2x=)pCJVJ_GDuA3h+NDZ)h=AyBg<P}IPtY1L=Vs9yueO8t<7mU(Vl^V|?sa6ppD$LnidP(D&oz7r(DWX>Q}oC?<}oG?3vpKbS)DTJ*?COE~27m;1wv=UxWgU_=d'
     'Yu*$!@KLQ6n!UtW>_5NijU`I#G)OZ$W>S7sQzI;Hp=%~=cNv^lDVZ1&Wo=i9Rv2A}jsAzNkRSjeI|1eA$iX(GvAE#kNJO^`u!@`49F~jSzp5rxQ@Ep>^3x&#ZTD)yvc{P*Mc+Ez!s8J69puQ<!V3obIx8vcdPk+)r&&_21b!1)Y(|>JgrWj-'
     '&85Jwqjxtd4E^qIi^|>a?u$yHjs+sq_EW1a#z(f)Lav(N(hx)}5smshD#sdSpKGD?QIY8;Im>uSR#w6@zZ6th+rqpRrtfACp^x4<QYcnu3ay(C6avj^r#X=*Y)xIO;7(^<3xeegDjn9L&nW5-_OLU`dE4F5Id4O69|rM6_R}x;^aGs!-~R3Y'
     'pi==)^Ks)>Hzj0kn=(O^%{@(%&vIs%X-F5IqUP+CgJp)fIY*Enp`=O*gpu}vJ4%w6<y3xHtxdCK8xMPOJa6O&HU|Ka2d+||nWQFxo_OT^pI4w1WaWde;s(PDAEvlWZc-_*%MTdT&F1mWT}mf4pC5MLeLQ*p@l*WM+oSXNtW&*#32-mNf(<L8'
     '6=9-y>2hna%=7D^&O_t??#w;#>t>ZKCz2JBIU*dVZtCf<H~qNp)4r~vmNo4cV>7!=B~y50tNhLL+j-&qc+V5TpXWLg8My2sLA!ucx=I-zjAPn&Pv3cbs+}-ZqiLFcH7qM)z&{ou^*LHL4U5oU<tvIrLWKkAJ#|(LjV+IG1DOlCMu-z~!Sx2~'
     'QLBw;^Hj-b#`BH5;{l%xtZ=&Qdo|9|IBhw8K;}mC5Di25%c#4dp+9uSY;sEm&T3f|t8^M;4x6Dx2$<$Kn+Xo)TT<1~K9@d`VsRK`;IsCpYWa(CfUG(Fo^2{9wW$D4OhMq5eVbWcG`@Fvv9&{03pymJNRku*9Dut$3Mj%rA5QmNZpasIa`P3i'
     'aXI!;$wJ5(YYU7|UO}X^D^$1W7&J(#4XlBLLxs4{N-t6aYMo1H-7LFrvwLn7V=B1K8^3P<wB&asO^BFSjw1;#USL5C+CyHTB??fwdfRUt9M(=P!`o|{C{i((ZaG00@>YJK=|)Fti*>)&OY>*;=v0XXVH;Kpfj!X2ufCG8aw3mHL1Gse)*|d8'
     'e5wvS(oWy+@aq_{A+GjDIk!VDXnz%kSW>fT;C8)Bwv=miiIgXuj^jeXO(fhvscrkGtZ+~l?XNAwe=NsOEW?UNOt8|;QE&D~AtfQ<({PvLj~{;r+@<lr4kpb;%vOkeQ8d4Qc`@t{E*seP-?5gDcSG+pI^BA#%in=wjeRlPRORreR`*urG^)lE'
     'l?HwPX(LnIcW_r%AYsP|AF!e#Xp=eDsFoAW#1w<OnWNTziQB{ofiBrFGO^CiQZ7^s2)NA_?5B;K7$~4DC`pJ9sxA5U?1!V%)5G_Q75ur#=k#L1my^|OQEUj^6sHxXFl;_b0F!J7XpDg;SE~ng-WkA=k0yw-&m#ax_Bk%5F`YdUFW{3N(??2;'
     'Leg)C9=J(13eC1H3DeK0s0JRBlNWHgTHuOqcX#P{DyM-rx`BSrYCt#*ACy9NIc{UOOT~DHR?d$~#;Wd$79NYk3Ppo$Sse$tWu?>+4sAw)_NEjzwCT({dltQ^m9XbyevN&AYG=HF&sOzfTQk^Z&43ojDuKh>z=X(cV!a0~w967OTQjm=ut-&m'
     'aMSm`aE{hBh{0+riNgh2a&zE8sBPqAmj{7*^-$>I(FP|wuR()#vw*xkBBR0a4*WaNa`Fq1q75PZ1{@G6%uHA%01G)3w4nJ8>jbhH3#z+!Ge-1UF=DR~BSP&!E8<KjBpR)m&9heF9<(fi%r(<{c9X#c2CMIUBj3rHQ*4IN@_%L$&@<yeJ9_u2'
     '3m<<v{Qd~&=pQ-keTNbNDv#*MAa%Bi%9N1~O^!=Khc~u<y5rktCb}=_q#o{LD2+#+d^x1npPV!!jXK$c!p-SLdf~hC?(yOK?+-t9V^FU@X9#Y4c1_RgQ?!me!M$lOQ(ZZHx%RO0rh>z`gjNcpQYHRydNzCk8-G115;1A>d<-6*1v4)2gO@5G'
     'Sf3ChOw&2?ML#4Qj^vo45vP34@_AO~OQkix4r&ruErFp}aED;PHKim87(}he993wPU^>n99|TW2Wd>V`R7SXw2{zJkO9BleWxXS9XHFJFlom`eE(|nVVUZjdhqPF?Vfk2<oX8?tK*kgZh4Z(KWK|1UJs5&<f&LD4xyq?j#%em{$3DZyq6u*q'
     'mW&R595Jp~L3*vW@*NJ%GrAi`*AewrgdHf{gOo&8^^@y_-C^{t=cTuc!%k%y*LY~cE$SShIeM-k;CLga7i>@k1YQUH2EeNfq-A-5Ebj8czbQ)~o(0jw3;+8!`~Kz2N+=d3o;-}fw9u!sJhCop3}0d+)FwS=M}_ju^QHD=aO3QLkS#ztmeH@i'
     'hV{+!s&#XV^T~2iTJL}>!M&Kc9cY$-rb}Vo={;=v>4QGtA|a4N+e4>*vhhbqxES622NAl89!OMf2CL4;ELL1Ezd|vuO{Qk6(8a;)%4@Yd=?)r-YPpm86{=_b3Wc#YrZK$E|7HVBLQ;H*#|<~`U5cup_>%?*NyshRf9968LWR)05(c&MxE5Nz'
     ')b|KtUp%>rkvZ}q!U_b&>1YH{OlNvhwXeRl1Lt?Ts2}iwl}{E?<b_vf@KPYM6ey+AnqsNn2-1F4y%DW7s&*h{c5m@4dL)p`d@c0T>dF>(BHM3CG`fv0!1P*kX!d?7^3|D_wG4glH(n*Etv_fEP}v!{kfMq&nB?U~f)gqt5XeqLCk7QIn{Jdb'
     'fyJU*$ueN)IZV);t5enVeu>=-yEyuTW}nt!Vd(u&7K<)=wo1_50Zy3Ri(a8@92XDs@-}9xMB$zN)W)0V`Og5y!=2v1^8yLqk+L`Wf~u5rbV1lTJV6T^j!hki;+US`51#dckxqZf=GXZMk45R4<5INpI!l&!z*36^778nk!g|Oi8SWG<_TJ|l'
     'c5pV$$_Hj+|I9+NE+CN2C+R(TzpMyPJ}wsd^j+lLgM^163&31qa9oz>?5FNk!M^O^o{}2gp>dDL1K+^&GFinBX|gN=oNft}112A0W>9|s{|rK|zHn!1u@AQQ(Sk78+r@u&o$?IazJGd%N4zo&a5;+r3ztUXy9Lc@WO5Z3t1?FVH=;U_b`+on'
     '*RdVH!%j`|TiX84l#9PfwinDLmohhK_hp3U!-8=ng?IJf{RyxBWU7vO0au3ON=on$ePK8P<7<Vn(q_2MFqALy{-g%~r-nQ;lvYB$T4=bD(jAf4;6?t>RWYN2G=tqfm&SCml0pWegz-u=OeJN3I%x>XtpqXY_-*A0k%Daj=RYg$Y0oHOs*aoc'
     '#ty%6s@|x35_&zSiJj^TJKH_o!jmzBw548PIYVU=soI}+@E9V#xfqvdp>{3SVWl=P5Me<6pmtlDw?OIGaRpTSrna42;^Ytba)&N=tqD~QH2_+&)2~#rCkX_r_z$#4EE{FjI3O2AK*&N=_P(O>|5W>}Qi_rqRK{yL4SOoJ4Hna6oW^)V&K!0Q'
     'Ex=N#0msnjxbXT31!^0xh)r)>+3u%@emHDBbU=L@HdVjGVb!{K*QzpntYiseZa#^~IiNrty33>z&pG)@Drn}*l$g{-cG(47Lb0K^B|&2lnnff{iI+dTREG*TgtV)D-4Z&2IiWx*muw)(udi_iL^A=4dX>|cE_#=!3W(-lNGbuJ^oK2EOIVDa'
     'YUXYA?O)E1?dlJ8J&*@`Ty}43z|ZifI?b5sUg~k$1JTsnEGZI8I>Dz7T;7))0oDvxWllxThDR;ldt2UvaGc0{P}P}fL<GVRQ)FRN46t-izyU9fatYNsM#Y+k2ji3KQ}tmo0&=##6zReOWt$20Wy_2VYQS1w1l3ifvh}L6Xhqwmp*Bl=+v-H9'
     'p&bfI(|0&y<f#mWRVh<1vilb96^ZUrVVvSe=y{7gqpI|C4$!b<7?PofwnSH$bC5`b7b6Ij1mYXYl^;2gfrS$cy2fuLun?s}b%Z<4Bat9~RzK&IOioAi;JJl?*<Ya@ZN1awt}+lI`0(uiJeBUnaoMyVXfK?8>MrxVL=)09zY6@Xy6BFca@j-k'
     'Fe~Cowp2CfFJv!V$KBO@n$7Q|vPnG8*OK`|VF4srzfg&SzU0L7wbmugJ#+dwtToXjHmva^qylp5T$t=EWxgny1TgfXOlMpQ>B7GQF<lO>r&6+9`~@C>$RhWZ2fk?+@9MKpZG6O-=)yiGMRX(C9)XIk71Ie>5#$v%!mzT2Gqy{G!Kjkbzch2g'
     '7r0o7IVJch0uVL5h{rqv5V&*$9V}oZdRV@ZyLbVXHQC?W>GhflJ3N5elrFi%=qz8(DVdW>DQK@;!4RQ@8kCUlQCF1&$Y(IHj$`mD04j~k;>H@aHoVEw!OS0hShk@j)H|V*tnjx;zdk5%arv;IxD{4>7Rz*&t!6Qd5UnJG-V^d`d^q$j0`0*#'
     'zzWcpPf{VW5f!*gj}%HiZIz<ASryh`qQz!dffze|P)1*jcpb9M8H3)ldCH0n>qT-Kvj<JOnV_=w0+4bFnm#KOOPG=dOtLBN@*EnO0Xsyw2pgt^ikCEOljg*-bt{B+k~_39151a@Npupz^eThP29y7rmzez3xjU0g5=gPYWk!5QVvl&SsL;*|'
     'D|(HwRN+(=7sJ?f?3f?ZiSAu_18>8sXV+Oe>D1pffd)4jEH`23=ag)!HyM>+r8zLQmEMCJEC%1whtr^y2a2uzlWL95!RBuR`!zA2k_Kkd7Z}9Y2_iA#a1obzd<QH$XpC3=!VOFzZ5~7DOtmnM@X87bx!q_n+-<QKS`rQhdQf!fbYkOMHg}I<'
     '#B)TgXk#6QOp27m9-;`B@%q=Chy=AeKI0sEBP(yGG03LH`?4v#VyD$vv8yst>cN7I0mq0sigjV|^5w<WHU%J?&5L$oTs`LGY6sH_<89i?e)H*pUvL>&kw6JLYHw6&H1>kTK0f*Qlh)A<ZNL!VE37$Ek{8TQ18d9~bKZB-#%%K<yW*8)k(CqD'
     '5dm!u&!3|M#=Iz&uQG=f1u2)pPK%LF%-1Jj$PkK=3Kzm%{OJGd;ir%9e|U?`S5+>@w0IQeN3@`LC?yBvSurp$LmY92GJ1-+0(Op@K5ZeNvwX~_0Ttfg{^$R~geelkadS?S#lLvBAb(LZ8a$yOaU90KxRxwjAT|C7pwnfg7LAJumge(<mN%?<'
     'E4@d~e1uox^WT3uIWr5c%n)RYH)bo#oZwivXgguhB{XH0ukkzmy(4MPa=_4ho{fXBp|r4ii^6IHTATW7G=F`7QyDe49@am^vdgfr^&wK{Nd`3U6PhAt>EUvjF9TmPTP%}CdOybc7xrszb9j;=8wPKY#hD|b&iQnxGFbx7jtJbaPRpBObZ^;r'
     'QPmcasjm)5;2J1|;-ao!lwHb*4fxBFF;PGJGiZ%Xk6Q3WW!O*vI7Ww~QDPi<lh7PmLNIsYlE$FnUqyVL6TQ3TC9o~)Orp>E&lEA^QU*T#jj4vE7*muyz-C(H_8~KP0yDmEGLD==IGPrq2}cKh>$|k0$*YJF@9o31bY#|;k+2z{(PlLP=el|0'
     'RaS;1Jq+s|MV?w;X{J~3_fz|@wbRakh|UKa+8Pa?r9rU_*-R`pCZWfkiJSq92Z<0p#FJZF`<CKu;(o`743#SEoZUfgtwmmB<c?7x<d~(%k^$RNK;(fj;o~&36D8!3Ko>tK$x2b*W<+?7_*1z=k>X^>iCfiwd-DC^@y8QdEd4%%fjQ4=PN!0n'
     'rQ96SXE!$RtzsPww1p}^fi~Mvw$%*)v_{;rzqYM{RC>dxl@R95;{D8)=|Lb915O=eGQZ}%)CkxjEjcr^0)-k#1&(!I)Wr6RG@WzAq;<2EnFE{S<)N*hVv!p7l|^A~PgoNZ>UH~u{6i~@tZ1@E-&hcC_;4?LMI{Z~2>Qss+&fP}qFg33%b}3Y'
     '71Q&1tJ4Z9jO2~3=3F04PYz&ig~p%>8cwhJ5ZMG+5p}$o$=Qr85XT(10eq~Dhqdsp>t&jvKBv*<LNEMfHyQuD%9d$B@gpz}5#2gA+9)np$GfI2rSoJ>AebSsYzL+FcZjUkS#)N+wW!ABPrDkp7*2`F+B#X%F-eT=s2RJU#%hjc#d${(K!8!>'
     'Hxd5=kq6r@_>k{T=f7a+Cg=du?5Zo55=%=MgC?3uO?0Ccv~;DPVqoXo7oq9_V_TnjJ71MPx#`ajEnJH@zMeoZ;t`PF#=PO2hl=whC4Sb8;pOc5fulBJRcEI0ep6L*XP~~U3DuT^F5D94JVIVyI;79t@|-*5-ZT2R)6a`f)2Y<28#LEN>GuXs'
     'YF?4D?yfng6ivlD3~XZaDlZ))Av6=^lO`kE0H}bXn5p0rAXAM(2sT6*YpQ{Xp>*~42oIW1CW^QV!CJi^Z3M7NyPui>$Hv<3Sg5^TO}<vcT``Z?vc3eS8=VSps$#O5I>RGBu+hM3hLPv>XVN+tGp0JLb!4b)q9&x&8%ymme$tLdw#1Okm08Bk'
     '=O-zJ1#~`-l!E9r(qJ|Z8hm_NN<3Np8I0lgu*#lwAl&ayemXjNFO<zXY{a~r&C9T{ia;w0xdq*^OuG$1p)5jylod^AiJ~s`o4+b);R9RZ+DbOw|0N{mV7EeI_8F_%2H@b&bEg^zHZ>HT#{>z58G;oY-uNsTsl8@Vk>=9z8WAiL7Mmsc+;7T3'
     'QgM-1!7@o({SQ^&sRkH4yMj$}pyp2!ItG0)`FrZYStdGd^t(<ma(1b#et%(WevF%Zxx#8R)Zf1zJ#X~;boloDS>(m&83ZEukrNrQ&ey*laU_$~Xgs-&Jf!7a3EAzO9Ugbr%dAY}WHrf3Xa*Dh;M4le>Ly1wk_g&dImK*j7Mo~jYE!l!8%~az'
     'uuVkYbre6ErtSuMZ=NI_Bt=7#0rG5cT?3H#mdU7RjF@kEBOtuRsiMS#p#&jtN;TR#F~c{*xSH?Yp8Sp;MtCy73I-=7U?^r%2jI<t_M+(&xh${E*HqY(V#fklf?|Y8$t{oi5;?ZSm|~<A7%%j-hq5i7tMmBf2^A@&+R@mT6e|7j<<sNc(_@Ln'
     '0r*V}EvD$p67PKYxb^Y$+~-T*wF*+=6c8MFJwytc&H=O-4;Pr*_#TJ<=t(w2ZBi88;LSD-oIr1)H_K}DrkL_*x?kgb4|=^mJk!8F+1>5Y8AA3=RM=?*^e|Fh(dr~&O3>Uu0p#Sv@6T=Ma1;2sdH~;>OZS9rv<eP(_Xc~rss)eT=+-so)?tH('
     '|CN}*$$Mb9XY|(Dp^7pB{5?Czikk0_K6Phz=-$A(4`@k1%N(rQeTLqZJ2uqOH;YO4eNrYLKow2{1QtqA)75NVjPUS0wGrYnzf0$&v^iC&Fqe%CM4rzX>r?<*)n#%TKsPg0hrZzoS@;DTw*1QwXh=LRJ_j&`qm#4qPrv^W1ede;^zHc%5pM&f'
     'b6Oi1!Hg!GX;Kv4cS{(d7>jY2PRoT9ex(B_Yn5Fe5pqKfW3+Uj8BOYD4ZXo`f3V%%d9qF<q;oPiH+o-dr_b??bTHh-)|=th;4<|7**oYx8RZ=tL*o<71I1Z@SrZ^aR_Hk<F)u*e`kXEE`Gx<(#~%;zG%Kpw(=Eoybg>1Lk{n=dZ85P<mNO<~'
     'jo!yMJ*mt>G%c4x6sDf9Rp*lHvUBkwHfO0PlYBj=bIp}8j3~J_df_nQ<D;{4*iyoN^ey%$0&p;WvO^?kWK-YzB&xp?_yF$}^JG!n=4HH2)4S<IOi>>JqYQc#d4KWWjJ+`toe|QUX4ptYT|I5ISbrnsnDV<y1ems5&<B~+qm{T8nzlMdiGOqq'
     '43x-y_3KOp^BRrYK}i3J5co|bcLS+Ku7RPAcixuTHsrf)2cAjqz|kX`Xh$Cgr>k0t>)U+F>Fq;txN_kGCN&XrR7`-NJOp%%PU%2neYD9HpqbXUxg-x)zCydJVsl)Co#3&oSKZS=LkS+Fp;ANbkCKalc>rjfP>d_CEPW!GCh!cg7;j-2bVVdl'
     '-QMcA1Bp`bFpz{J$QhH$TxA8hs3qr=l3$w3#Qk!NsgD<cSiKpt=%|skj=p?8W~(W)b)4eEYaFh`v&9BsciRk~Mci!p#QROK-)5WO=Tt#HODi>3sm|lj)L&3UP&`*{8@nbv?$REK|8azBhkZy`dfm`*Jm9dPL^d`>SXC8~eAOmkohla7KKQMT'
     ';DLELvR<+_LC82U;e)zR76|<JsEXp9D8vvm(jtIi5<ABu5pvMJSxp#Ei(#u=OBokUj6gcWf1U#jW;Sy;0r~FWPCy%v2o1nT2l$awFRX!QTd%LX4_Y;fnvuiNZ~S`{F)3fJX)jffen;exmvD3`OGt=Ni9uu51jL21$`OqfXS+7_D4B(G-Xm`h'
     'j=TQGDp@Ic%M{3wQEU=OOqvQa`zIs(y%?lkhxi2WfPY_5GJy##vJh6UNb4Gq{@39-l0~0#68H=X7*Zr)oy7*Ka$KSPTUm{$9diVssl{AB-l86{N%FXB-{qufISQ0V!d=+;K2|c6RY!e?OQJU%Z_(e~cxKWYF34oprc*~**mUmkOFE<k5$2(G'
     't_4MUCR13RFQ00a>wWa_=hJ{@V(Kgip`e>>XM)r~^&$YFp^`0UfdP%m72kYFu09cK{Yvne^GE+b0MD4`cDvpznLnriwc<b10)CNE55S3r2Mx_Du8J^Dhn%~_p}8E|mQI+PM3l*;&VP(dJ_r!rKd)wsNI8}`9TPEqff^p3ACZ$g7n_bKaRs(G'
     'R~(2`01vW1G0*iP^-qsX`IdUfN)+R0e0F&Fo~#DjR7{SERLVUwGr>lcj~fHafU@SZ?kD;OeW8=EQo>=`9pC1dp4${w6)L)PE!*dD*<H;u46Y7#V5mEL;jlZneySYBXxi*yoJ<b`aw!XY8&kNjO|+j^U&R+Oa~LCPsumVW5H)WLKanasXf)I%'
     'B;+g>YhrU2rco6}nOiP-H7QZ*E6*JV{SQJP41OmxXV2@h^TURO%#5v|l!(z~xKo-JOln60pq+mD)I%R(vn`TvCUrAwwJen_&XO9q4<$j^AqjwQE6lAlUFop@Q*|Nrdg%@q?u|UNv^^|P+wTr`?M%mf9@uZ7F%FMzRGzyL_d9|=wW9GL{c(<?'
     ')M6<R;_xD-Gd>ykR=_qGx_Op>hgmX>QL?#s-Q18J?CsXiAKX0<W<c3)=r<z=Y4!X7dWGsbjJ(IGB;$e1w>9nlTs}|%5lk%NBGI(c^nllN%3dcsqfeg*&7aEgw<GU3{&;$LB2_Kq169aEry=4X|7pa-f#wl1R9#3HpT|C5d&abOwVN}ik!x3B'
     '8<OI%W33BPITPNHB6Y(N5~sU!O4G>rZ*tbX@c?2ur-1V%_xi(^I8cIwLP$}l1v&xS1<Tu9VL5X2&aUByj_?xK6&u}5cnK*<93r3akr$y=BM(0K8X!S;igGn}*4$oD^nFT6r)SnvO&wPSrf-GK^C{uTYA)cxMRs|KODlKoFBMH78{={{P37fK'
     'Q3i9+E)8|4fW-1W)qZlaR)|#bDKVgg+4YE2?Pb<UH9UxMRo0g?U9HhXUc*taFO2RN#Nf`q9yP$o?g^oTc*x&yS*z+tO={Dg9D0Jx@kxsSLnjW9YqF8n$nx`-h17C^kDN1sNXP@sztdGq(i`iL(Q=)U1%U#cSPGzjE{21~DAC@YKIzJYP&L>f'
     '@q{8-Ih0LPRa8}lF8Y#$4M6BgCU0YJ1BL~U_DKgm%II}n{>USHl#D^8zq*-!SjsM8St)`YI89+=CJlJUwbBLqf=62IC;h3(%eCbzd`jqtk{X`pidwr2^0zEIeFY@ojot$MGX4q}owy2c0lZ{Dxry`wuY$;i*ZzN>Kc2olJ3D-T(Yt&i%7Q5V'
     'h#2+Z?a}dB_#^@$x`3}ey2s>Cq)WVW_<rbNp(+0x&u0@Ae;am+2ax0Lvoh#=>T4$Gy|D9t0ru9fCj')),
    'backend/app/trust/test_trust_strikes.py': ('9995503982c8bc6c', False,
    ('c-oy<YjWF068?`<%#MEqNJxm_OBP+)6hqM)I<lk^X>D9w6$%80CPENEfT1Wx#j4c)*aK|k410&Yj!&{*&j5UhinEbjAZF0h)6@O+YhL~3WRayOqaZpF(F03XavDc9;}siu{!B#U6E8_lWV*=Yi4>W1)vKGyG?<CZPFC#mufMU+zx|5;ta~-M'
     '{pem_xr5&Ou3N2CPb*HvDZZM6i*ohswZ#UV^5FJEe^9PCwfg5@|AU`X;}y1SM_#y+fuFI@|N1u@&`vEjjhAfhMJpChn4Ah0iccAfBj!ahhAGpcu%$=^ro$EUm<$B-q@qqzF%K4V=6gwr#VMP5V>M5wqw{=~<qWVr7_vz!h>fE0d_P`9vV^VF'
     'q9A3T|M_2={XI@+V$9+Nk;ijIJNNu)5DBo0mk~<>f5uYb$LTmLR_9}pg2u;OD6$e;26C$9^wL1CAVeyXIF&h{bP)=h4W?<lEPG3D#U^nG4sReTi-cT45L;=E6^8qxW;230?Ze`%c*}kc11V~o;cD|mig_{#LSd-Wjy)-4Fc&QUT8vAKo?{V8'
     'Prv>WNBNS(lhZI56)SEqG>qHp>j67g1GCt{p3lbgZo+Jn;PIUAiS4SBaLY2{%m!G4G>(S+`|I~zeh*H&lOOus+nd|#x4ldK4IE6h;R)l@crLhQ9E@q}AT=#x0+hH9EQpxN`<?dXjoZGtan&v*#xK5eZ`y<J=~aKcXb;-%MelYy)BkYOy}j%8'
     'yBFMQ88FR`WOfoKru$H0S5S^+K*=^K#}1-Qq|&UEl%z^0u1gwmUCT~I7KabQv_PARNM^(8J(Qqz3p<1PCt$BoFM-e1U}Ij!Zf+SPZ2#=FShrrOZkH8+EEZzyjz_fS_Tr^A${@u8ZJnQDwPx_{V2#o1lYt8;m>YPQ(|D0)=ZzAZ2hjpXJ+D=8'
     'p11AZWxvF3+WmgFkA=hg5*t?Tjf?h2=&So9G2;j-&9YN1S8Js3&8W@|!x)PR^QXd}nbI$@$RkYpaWpQmv5;O6p7X*W!9;z~1NzgOVmJ29IdeACNg71boN$<MhT)U+*X)THuK^$;5Md^^T+|6{s0j{;RnN)yc@p_9PsYlBWlsbEEw43fH7k{S'
     'TC5KzGjr^%N^CmM@`I#8F4Bk*$HEV7vQ?19!13Ipjh?UuTVN45!RSfo`LM<>K{ScaVI#|?WtsHgcLXbglplKY(b!`%xN?h4_*L)i;A6FU(d|6V)=zTH*%$vdSU9aYh)~BPV2hbBgiJkO7HB}2hW=o=FwWp2o%YqmrN)EVH>-_W1x~_my4=D~'
     '<*em200hT5vn%?iiFrj>Z5$yyYZBersa?VBM$kd<DGf4KEm4|aPPNj~tUwB}Bg{B<wPNfXj&`Wmj_pvh>-1<eayjZp1+I}8HQU({LyHo~3`rsSq(uQA$U@w5Nx;2vC`Y5A<ml)foNB9HQz~iLuN(B+wCjaVnw2AzXH}(>s(rc<<`wJt2*4s7'
     '!&Kh*C%E|>frpJ2t7p5P?((Gboq}hxLOh#}(z7OO93g8cvIdde8@JsKtXxE8g*baW;)YN0TPG(QV2Ok;P0(6~Z;MCaQvmVPAi?B??e;t0ci*?|ECIdAJGb5TpvwmB?=HKn_m*9OclSqNzK=W^jkyJn*AX9pGqcs4d<y_1^jVYwM6{TT6rN?~'
     'ID|rT*W2t47wcUi-wasqYH+=&EZiL8t}|!m6J+aLU-s7)yK7&50G`cnOE3Jhc*)pzB@@!Y_f;UA&e=DNw<;B-NTnqxQi+bouv~2+Y)--$uCK<YtunI3Zmc}x>V$Le(bNZ3p0|1TL!6PEiDI%3jnC&$rFtcg#M@1;^Fx2fRFrTsZrt43X^ax8'
     '2p%n_2x%Ubl`#3B|2OxpN^$$Lcc-$cDj3y-n(lWmFS&M>61icC9Xj&!7@&Ofn9rZRCR8C0#LM$Sc?x*VR>h$r;t$DHr{{McK5oQ<Gb*w6ynpyC9+0CRivYDhDparI-qm+yYG1rlL#MqXQfE(7yY4-F78)oboE?h<aDC^QP%1jK>J4rc*(dQ('
     'A7ug3=?K9(3?2}wJxL=sdDIi?C0!(fYTFPs$vH2=JLE(j%FY${ufLux_cPcNN8W><eOmDrQ=4#Fj{*H)gk6B=Q5<55_UCH9&6F00s1T=8VuHkny^#1kxh8ihmc00V&*?Uta3r;(I@%5gJ-<2h_MEMa0yrHQWBSo&Uhk+fGxs$xRQlb5@et@o'
     'b6PV`eod9s9N-HX4#3+x%X7x{1IEu&S(EGhL{G|t<um)Vk()5r+?yvV%1~1r+pU1_AqZd0LPfqJFd}oDHC{NzF5}(Qb2P`i<~j+fOatcSdd1#Pxm2a(bxDhg66yg*f=TpQ|L3W`n1x9SdT76(vj4d1?z#i_&iT^_aO#bw%BO~*OHF>fV@6e('
     'AXev4G-A9D-r0(xXt+%D%qoVLm`=E=xaNEPJNZ>nKfzD1Ubo`t!Ly<X*UdLN6oD?8p^tsDZKoMp8k87gG}Mb^<Am|B!0Y{xw~-al#GNBZL~tjRX*?yrs=aP1P;%NU|3I(q{?}0$qa_|=s<Itv8lYhf$zDELQ3kb?`1w_XoZ?(dv^>Ryfj*p?'
     '-iOc|=FxpcaiNf*$}gA%dbzq`5aZ1q1C~iIq_1k=jY9ENwyPEm!QatJv(d13lv3GKimJDEG~yg;L^<AzI-$~)-w8CMkbD}W9LQ9~noX%49Icel;{d%x<csa)NDz(1V{3cXNIU?Bz88kDy1K5Rl4MvQzc}0w2U90>ly;60s6#3moGZ3J3Aynf'
     '>*W*B_A7;aHWMO2#Z9IQlu_}0_^25Hwl2wLF{%(BsUA$!UPHbTL|FV3`ot^Otv$Wne}NO^gQa1=Jmcnow_32M9}17G%0F@#!=ym_62+CG&@41Ko^e>e;N9BwcYVB&{%N1#n%a@@s6r|JaD~+=U7bAyVwowQmQ%o^xU^G1X5J`%02<Iy!sw|t'
     '&V5G43os@mAie0R!aL{?>fR2mXb^_w(Lzc%lj?#&6N-tXd${9qqjTA9Umb(dmZbY*=hFS5w}-Z>BFkX6t-D#;(Fk?gIgToHcqBy~WQk|p5~ZkyPEoptt?CN#3vpNBc$2zF%?iWn+A>KHX_hF=7IN>d6Nt|;y0|3oQ}IZLBCKmVxheAXGLC07'
     '-#FX2E#2|#`07h>$SLBGquR<M3^{vYDF5~+BlBr~_B^ugr?nOVXNnG*@R16S!p(Lf^8#|yFIkSaH;=+bj{1L)zF{YR62&JO0L*vZsc+SgSzE>^jb~`xx2aZ7p!FQ?R-|-I$-m{tk)@ZEHZ4~amvz_mGC~S1?cGJ2Uc}TDa&cj8DX@DijhBZB'
     'jFh(<v}37q8oe=*rg8c^+4{hlju8~b*U`Hm+lSR5l|qD3+@Sp<dfMFEt#fcAbcG@^)lHnWW)m+!jzOstO!V!XF1ho<h-SJMEhy^i{PHmq$vOC<{?`|FbU`Z~(f>M@@joS35HA')),
    'frontend/uitest/test_ui_trust.py': ('807dd5409338d4db', False,
    ('c-pmC>u%e~75=ZM7|a4|(vc`pzAIG$ucIWwI(A^mP8Y60jHr>sHAS+Vk!4j-QS7h&F8VV2I(d?QXNHt~OE!ycoxq;UIcLr}b1vVIb6(L>>0lNGI-e=+WefKCpZ{T<v;M_T!TDLx?|$e6%|`Q};WvEd^xxE)M~7~U9Va4Q=qOZG)+fdmn@@yh'
     'dLmgY$BLy16G@6`&XmrhTgm1!mma&2B4&d;ohzAF*$<c9(|%=?r-_!y@U>wVi2^AkjLdW(!dvVykxMp;?&Xk8jG(S&Q?X$AEWyc9ELkrUamFGrW-@6R-b{=ot>COXFp^FzOLI-KBMr)V;#DdPKjDy-TCnfGXD8kENW@CAB%7Ke2D2z08p@A9'
     '_1~YLeLU{JZ+l+7)Gk}-Nt*1iSw!xvKlABzt)?a^j(mH5`lfSHWogcO@6Y?awq3Y^<m;377v~>3?RqBkq^{F?ILXtgys2>9QZ%)St8%1LoUGTgg{oBW%OhSdN?@^e8aSp{8Af>`rqU_rVxZ`+69gmpE(l!LEk!|X<FA|v#V*<J{`rn2>EA?)'
     'b#@!gN@X7DNujG}|2QrQ4phsyGf>_jN`{WZ{pNw!z(1c?Sp(`AXP;m6S(}K)QWLu|!oBuyD#m-*gGDmAi*R{F<8ZUiU2?EP4iWkI?z$YnGeddr@ZvT=_KNv8EE=)(5{nX6k~2v$z`0woSM$PgcEg^R$b0QLAsb;Fk{pNEkFzX}LZPEHQT2Ce'
     'I!2_Pn0xg^meo&8%xP8sAj0$BV**}vNwf0G<b9;HazfXwva>XiZe=8*82NVwwXScf?79K3Tw${0cOsri-eT}(v&wj!Vq9x@I~Y$Qv%ZI6g3&I5ge$2ODTw(IrnwYD3_0B$tT34ri-fN#r`@v-Io;vYNGUnQRdE=d3mSy5B^RNlv5uxuGN#dF'
     'HU%pNX{HQ0h!#P1Z&@Q<3{fM-W0@B-GMN6(3nAeI*CBCVm3L%dET)5@U}1|bx3`B;s68a_^j0pEV>F}ydZ<u~h2(|kP6mmjso!jn-2+|BkIeKPMmu&CWY8r}bx^p5c6Q8$_2r(WGR}msCq7&~$%KO)zjD>>eClm<zlZMp`1BOy_u%gQ<>WN@'
     'vAdq1oOX`SXuSGjdXdoc2NIJiLq*kXD5G=wJuts8q@&1!gzlCU%*_o+8tP&gm<>%kgP8J^B4DtY+5JKOl4<At_niw9ciofVY8Q0ISm(UwAe?Icj<=6+JD{O|V8(ux?H}!VdlbvO-+LEaHTlLN-~;h~v*8_BK09<D_yr`8v2(QVS!rhEu0V0s'
     '=?7Q-V`(7pclY+))vD6F{P5xU;-`(<OphY!9`UGBcRTN0LE<MPY?D%rGI#vuYUP@2S2o+N`5Tiq>X2&B9rwi=YC>_N%)2W}dwWu~C@q`Qtb^elXLIh_V@|0-;R55MUZ7BwDDamnlU*{rRmE(38@3y#1h#RL3+aMarWl!yZpz|v<*q7~%21A&'
     '5#VSfS$bP#RHN}b)v}G!Y0LZ>iW7U)X4d8`j}q;SIAhDLkH@{<mJxkx<!-$_?w)QT&Xzh{u_Z}canxx;PuOG$y&MwnUbprejT`KOofd!{hBR2q!uht5SOToK)=oFolZr6<H*|LkTL?V_1RNYh|Gdg3RVsjFk+HoEw1aUh?_}KOVu&(V+8FA4'
     'gw?=H<UF9#L*3vml5^^+?Imj25Jjy;GWkSC;|ckH0*|9s%D<za2hp(2k5we<Kc?}m(1KgtvoXX%xDjkLE7v_GbpWNsEY<;uNoU$QY&05c0-5J2uoN|jaw$z5PEyPk!lK9n+1k*TULi+I*Ii2!!(k95sM#vaql|74#X-b9o#qfo+H|#?I$MgM'
     'm}lI!Rb^XCGg@uAuh$lNIaHMn-`=jH*@CH#E-3+9HVPprb8j?@0Z?M+XO$*xs`SpKciKJaob@_Y0861~s?D#CPrGlxh!lkj?F9kF*gG=6AK0)tSY%P1dN9=1=rihTM=!atfw#(F;A<{Qo7I=(8vs~Wv*}dii?1J$-a?dBo&$0w)cRWNEx}M~'
     'UIK`cLe>;!>i?ueI?F>-#;@05y)0I#f#2Dd8;gOAY5rys-HBU~v#XCi+874ZH)#h5f4}B8YyQ4n*J-hOP;2=3Ppi2|0%5x6!O`JiV`tyAO3FK<!3`-?7>dei>#Spv#$Da~hKIm)tG?Yomb^F=!G>TJxtTvWXPoNP;S;U1R=u9(l5)`_WZv36'
     '*lGIp@9Ls_#1wIvOFhdI@D{aTDx$<GvYR|bFlaH)DR(`!NWuUHur&h5e6w$OE<J=OfH=WedxC|-k4Y^c&Nh{4fPBq7gZ`u0)QiO|2`7%cm*Gr{0pL2pqqaq!RXmKws(lUonxr*_0yszkp&qrC5jH2O(zRTwGzPM-<+E6-_J`w-?73gq8i==+'
     'q&O<nQ^F02-P>mWI6LpZJ-<AAQ)L8YF5h%EH2lWh6kW8i2SwF(GJls)sNXR0gp0i8)VO?~<`$X7rd-nM&JpH^ySr;jxAn+YQ!Kw!!`&yO1mT0hA~2<zn|CZ?P~HPGnlj>gqbSD%E<|xcf3pR)?eDECZ21#MiKI(=BJupe``2UqIgd9NsHSj='
     '^LS4~7-!u3IYj^(!YE15k&Rf_Gu_*9AM@BI%=;&`{>5dlkEGo>q_pjZaumsU$hs%&3Vu5>5A+s0V1)Zv@n{c4#+=Xp`uFEwe)auBc-m(J8HyR2X!#1Ko8MCF=R9JTTIwj5l3v#4=^lpZEYT43%dh)K`$h`U$a_RPtQeL@>>V{-&pfsC3m}NP'
     'IPXW}98dQq1EyhDO%esYQG7`4$6EjL>(0?ZDbI3WNyNG4=5$)EzHrQlFXyWaXgiFhz@x7K@Za_&qe^0pRcxN-L-o4&;E>~uk2c9>8PloNQN}S7gY=Gin|^#}$W=n3bio67Zit#6V9oian+4%DzvnmX&u!K)X0KOX*`b9TH|$SsHm8^F8Xv7Y'
     'eYNz0{a|9^7&U7_fL29Ax&DkofR2@r!GZMZMu_{RyfTdk2o!aLBWh(VLmi|UJ%$~F&i^k_e`FB&)9^X?O4uV>oBsb0Kms?s37@qiM`;|Vb7c=g0hS4)68f46iX@@sctKyH=94I#&_Q@?kD*b5%tP=XV_`rnM}Vy}{XBL6Y0bBe)-%mg<xK_N'
     'Y^Yt1A)%TU0Y9X-wyZtlASf9kkrVm`;+XbQes(aIQAina)2(YTyH<cYF9S?LqN7>IrsTeG0;Css7?l)mco5#t%k}eSP$F*wg&wm0A?5q2m{0V1(OlUWu@R<I1dBmQ?n}k`dHC%%c=b0MfoJL@8h^V?-LG*xG3o*Diy6&@`DCep%29C#5*m|1'
     '2&Ql%lCgaJZ4_nPlJJKaUHQZAu6QY-k>vc5*wUNphYMZI@Am8uMPp(nGQY*MFU842CgVWVK!TJ*W}YRXWE0cw?6+<P6vn^FMT18x<+Jy%$<n-sYj95Dn0KhV!iCTmwJKXaTr3d3<)_b*^vTTeDftbFedadk@oK?p<-gjZ4>J')),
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
print('ok ENTRY_ON_TIME_20270101 applied: the strikes are chosen when the entry minute starts. The installed app does it after the next build, a VPS after its update.')
