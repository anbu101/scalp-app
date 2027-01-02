#!/usr/bin/env python3
# apply_exit_again.py — fence EXIT_AGAIN_20270102
# (TD-460; DEF-493, DEF-505). Goes on top of ADJ_PART_FILL_20270102.
# LIVE, Icarus and Icefield: when a leg is closed, its stop order is taken off first and then the order goes out. Zerodha refused that order once, and nobody asked again
# unless the price touched the level once more: a sold option stayed open without a stop order at Zerodha. Now the app tries again every 20 seconds (stop, target, move to cost),
# also after a restart. Before the night the user is told when a leg is still open that way. The same when the stop order cannot be taken off, or nobody can say. Otherwise nothing changes.
# Run: python3 apply_exit_again.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'EXIT_AGAIN_20270102'
PARENTS = {'backend/app/engine/ic/ic_group_manager.py': 'ADJ_PART_FILL_20270102', 'backend/app/event_bus/alert_words.py': 'ADJ_PART_FILL_20270102'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_exit_again.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/ic/test_ic_exit_again.py',
 'backend/app/engine/ic/test_ic_same_strike.py',
 'backend/app/engine/ic/test_ic_adjust_part.py',
 'backend/app/engine/ic/test_ic_group_manager.py',
 'backend/app/engine/ic/test_ic4_icefield.py',
 'backend/app/engine/ic/test_ic_gtt_retry.py',
 'backend/app/engine/ic/test_ic_hedge_flat.py',
 'backend/app/engine/ic/test_ic_later_orders.py',
 'backend/app/engine/ic/test_ic_stuck_stop.py',
 'backend/app/engine/ic/test_ic_engine_monitor_eod.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_fleet_adversarial.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/engine/test_account_guard_fleet.py',
 'backend/app/event_bus/test_alert_words.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/engine/ic/ic_group_manager.py': [
        ('                if rt is None or rt.get("phantom") or rt.get("_exiting") or leg.state != L_OPEN:\n',
         '                if rt is None or rt.get("phantom") or rt.get("_exiting") or rt.get("exit_again") or leg.state != L_OPEN:       # ── EXIT_AGAIN_20270102 ──\n'),
        ('                    self._rt[leg.leg_id]["_exiting"] = False\n',
         '                    self._rt[leg.leg_id]["_exiting"] = False\n'
         '                self._exit_open(leg, "SL")           # ── EXIT_AGAIN_20270102 ──\n'),
        ('        # it is asked again here, also when the price has gone back and no tick asks for it. (Carried legs: morning_square_off.)\n',
         '        # it is asked again here, also when the price has gone back and no tick asks for it. (Carried legs: morning_square_off.)\n'
         '        # ── EXIT_AGAIN_20270102 ── (DEF-493) and so is every exit that Zerodha has refused (exit_again, _exit_open): a stop, a target, a\n'
         '        # move to cost that closes at the market.\n'),
        ('            again = (rt.get("_few") or {}).get("reason")\n'
         '            if not again or leg.carried or now_ts < float(rt.get("exit_retry_at") or 0) or self._wing_held(leg):\n',
         '            refused = rt.get("exit_again") or {}\n'
         '            again = (rt.get("_few") or {}).get("reason") or refused.get("reason")\n'
         '            if not again or leg.carried or now_ts < max(float(rt.get("exit_retry_at") or 0), float(refused.get("at") or 0)) or self._wing_held(leg):\n'),
        ('                continue\n'
         '            if leg.is_short and again == "SL":\n',
         '                continue\n'
         '            if refused:\n'
         '                refused["at"] = now_ts + _EXIT_RETRY_BACKOFF_S\n'
         '                if again != "MTC_MARKET_OUT" and self._guarded(leg):      # its stop order is armed after all and guards it as before (a move to cost goes on: that stop waits at the old level)\n'
         '                    rt.pop("exit_again")\n'
         '                    self._persist_session()\n'
         '                    continue\n'
         '                if not rt.get("_few") and not self._can_look(leg):       # the user may have closed it by hand since then (at its stop or target a tick still asks at once)\n'
         '                    self._exit_fail(leg, again, "Zerodha has refused its exit, and now Zerodha\'s lists cannot be read. The app waits for them, so that it does not close what is closed already", backoff=False)\n'
         '                    continue\n'
         '            if leg.is_short and again == "SL":\n'),
        ('                self._short_stop_path(leg, None)\n',
         '                self._short_stop_path(leg, None)\n'
         '            elif again == "MTC_MARKET_OUT":\n'
         '                self._mtc_market_out(leg, None, force=bool(rt.get("_few") or refused.get("force")))\n'),
        ('            return\n'
         '        partner_ltp = self._premium(partner.symbol, None)\n',
         '            return\n'
         '        if (self._rt.get(partner_id) or {}).get("exit_again"):       # ── EXIT_AGAIN_20270102 ── it is being closed: no new stop order beside that\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][MTC][ACTIVATE] partner={partner_id} its exit goes on — no-op")\n'
         '            return\n'
         '        partner_ltp = self._premium(partner.symbol, None)\n'),
        ('            closes = self._forced                    # ── ADJ_PART_FILL_20270102 ──\n'
         '            self._close_leg(partner_id, reason="MTC_MARKET_OUT", ltp_hint=partner_ltp)\n'
         '            self._rsi_drop(partner_id, "MTC market-out")     # ── IC4_ICEFIELD_20261211 ──\n'
         '            if not self._closed_since(closes):\n'
         '                self._maybe_schedule_second(int(time.time()))    # ── IC4_ICEFIELD_20261211 ── H\n'
         '                self._closed_since(closes)\n'
         '            self._after_close_housekeeping()\n',
         '            self._mtc_market_out(partner, partner_ltp)       # ── EXIT_AGAIN_20270102 ── (asked again until it is done)\n'),
        ('        self._repin_partner(partner_id, action["cost_stop"])\n',
         '        self._repin_partner(partner_id, action["cost_stop"])\n'
         '\n'
         '    def _mtc_market_out(self, partner: LegCore, ltp: Optional[float], force: bool = False):\n'
         '        """── EXIT_AGAIN_20270102 ── The move to cost closes the leg at the market, now or when process_due asks again."""\n'
         '        closes = self._forced                        # ── ADJ_PART_FILL_20270102 ──\n'
         '        self._close_leg(partner.leg_id, reason="MTC_MARKET_OUT", ltp_hint=ltp, force=force)\n'
         '        self._rsi_drop(partner.leg_id, "MTC market-out")     # ── IC4_ICEFIELD_20261211 ──\n'
         '        if not self._closed_since(closes):\n'
         '            self._maybe_schedule_second(int(time.time()))    # ── IC4_ICEFIELD_20261211 ── H\n'
         '            self._closed_since(closes)\n'
         '        self._after_close_housekeeping()\n'
         '\n'
         '    def _exit_open(self, leg: LegCore, reason: str, force: bool = False):\n'
         '        """── EXIT_AGAIN_20270102 ── (DEF-493) The exit of a leg has failed, and its stop order is off. These three reasons have nothing\n'
         '        else that asks again (a close of everything, the wings, 15:28 and 09:16 have): process_due does, also after a restart and when\n'
         '        the price has gone back. (Not once the legs are put by for the night: they are `carried` then.)"""\n'
         '        if reason not in ("SL", "TP", "MTC_MARKET_OUT") or self._core.state != G_OPEN:\n'
         '            return\n'
         '        self._rt[leg.leg_id]["exit_again"] = {"reason": reason, "force": bool(force), "at": int(time.time()) + _EXIT_RETRY_BACKOFF_S}\n'
         '        self._persist_session()\n'
         '\n'
         '    def _guarded(self, leg: LegCore) -> bool:\n'
         '        """── EXIT_AGAIN_20270102 ── Zerodha shows a stop order armed for every part of the leg."""\n'
         '        rt = self._rt[leg.leg_id]\n'
         '        try:\n'
         '            return bool(rt["gtt_ids"]) and len(rt["gtt_ids"]) >= len(rt["slices"]) and all(self.executor.get_gtt_status(g) == "active" for g in rt["gtt_ids"])\n'
         '        except Exception:\n'
         '            return False\n'
         '\n'
         '    def _can_look(self, leg: LegCore) -> bool:\n'
         '        """── EXIT_AGAIN_20270102 ── Can it be seen whether the leg was closed outside the app? The positions say it; when another strategy\n'
         '        holds the contract too, only the stop orders and the orders do (closed_outside)."""\n'
         '        bt, ex = _bt(), self.executor\n'
         '        return bt.read_positions(ex) is not None and (not bt.LEDGER.shared(leg.symbol, self.strategy_id)\n'
         '                                                      or (bt.read_gtts(ex) is not None and bt.read_orders(ex) is not None))\n'
         '\n'
         '    def _say_again(self, rt: dict, what: str) -> bool:\n'
         '        """── EXIT_AGAIN_20270102 ── False when the same was said about this leg less than five minutes ago."""\n'
         '        said, now = rt.setdefault("_said", {}), time.time()\n'
         '        if now - said.get(what, 0) < _EXIT_REALERT_S:\n'
         '            return False\n'
         '        said[what] = now\n'
         '        return True\n'),
        ('            self._close_leg(partner_id, reason="MTC_MARKET_OUT", ltp_hint=None, force=bool(rt["gtt_ids"]))\n'
         '            self._after_close_housekeeping()\n',
         '            self._mtc_market_out(partner, None, force=bool(rt["gtt_ids"]))       # ── EXIT_AGAIN_20270102 ──\n'),
        ('                    self._rt[leg_id]["_exiting"] = False\n'
         '                return False\n',
         '                    self._rt[leg_id]["_exiting"] = False\n'
         '                if not strict:\n'
         '                    self._exit_open(leg, reason, force)      # ── EXIT_AGAIN_20270102 ──\n'
         '                return False\n'),
        ('            self._pending_adjust.clear()\n'
         '        try:\n',
         '            self._pending_adjust.clear()\n'
         '        for leg in core.open_legs():             # ── EXIT_AGAIN_20270102 ──\n'
         '            if self._rt[leg.leg_id].pop("exit_again", None) and not self._guarded(leg):\n'
         '                self._rt[leg.leg_id]["_bare"] = True\n'
         '        try:\n'),
        ('                "exit_order_id": rt.get("exit_order_id"),\n'
         '            }\n',
         '                "exit_order_id": rt.get("exit_order_id"),\n'
         '                # ── EXIT_AGAIN_20270102 ── what of it is closed already\n'
         '                "exit_fills": [list(x) for x in rt.get("exit_fills") or []], "exit_fill_oids": [str(x) for x in rt.get("exit_fill_oids") or []],\n'
         '            }\n'),
        ('        self._carry_entry_date = payload["entry_date"]\n',
         '        self._carry_entry_date = payload["entry_date"]\n'
         '        for leg in core.open_legs():             # ── EXIT_AGAIN_20270102 ──\n'
         '            if self._rt[leg.leg_id].pop("_bare", None):\n'
         '                self._alert_stuck(leg, "overnight", "Zerodha has refused its exit until now. It stays open overnight without a stop order. "\n'
         '                                                    "The app closes it at the next open. Check it in Kite")\n'),
        ('                        "gtt_ids": [str(g) for g in (r.get("gtt_ids") or [])],\n'
         '                        "db_id": r.get("db_id"),\n'
         '                        "paper": bool(payload.get("paper", True)),\n'
         '                        "phantom": bool(r.get("phantom")),\n'
         '                        "entry_ts": r.get("entry_ts"),\n'
         '                        "exit_order_id": r.get("exit_order_id"),\n'
         '                        # ── IC4_ICEFIELD_20261211 ── R\n'
         '                        "rsi_hold": bool(r.get("rsi_hold")), "rsi_held": bool(r.get("rsi_held")),\n'
         '                        "rsi_held_min": r.get("rsi_held_min"), "backstop": r.get("backstop"), "trail": r.get("trail"),   # ── IC4_ED2_20261213 ──\n'
         '                    }\n'
         '                self._core = core\n',
         '                        "gtt_ids": [str(g) for g in (r.get("gtt_ids") or [])],\n'
         '                        "db_id": r.get("db_id"),\n'
         '                        "paper": bool(payload.get("paper", True)),\n'
         '                        "phantom": bool(r.get("phantom")),\n'
         '                        "entry_ts": r.get("entry_ts"),\n'
         '                        "exit_order_id": r.get("exit_order_id"),\n'
         '                        "exit_fills": [(int(q), float(px)) for q, px in r.get("exit_fills") or []], "exit_fill_oids": [str(x) for x in r.get("exit_fill_oids") or []],      # ── EXIT_AGAIN_20270102 ──\n'
         '                        # ── IC4_ICEFIELD_20261211 ── R\n'
         '                        "rsi_hold": bool(r.get("rsi_hold")), "rsi_held": bool(r.get("rsi_held")),\n'
         '                        "rsi_held_min": r.get("rsi_held_min"), "backstop": r.get("backstop"), "trail": r.get("trail"),   # ── IC4_ED2_20261213 ──\n'
         '                    }\n'
         '                self._core = core\n'),
        ('                "exit_order_id": rt.get("exit_order_id"),\n'
         '                # ── IC4_ICEFIELD_20261211 ── R\n',
         '                "exit_order_id": rt.get("exit_order_id"),\n'
         '                # ── EXIT_AGAIN_20270102 ── what of it is closed already\n'
         '                "exit_fills": [list(x) for x in rt.get("exit_fills") or []], "exit_fill_oids": [str(x) for x in rt.get("exit_fill_oids") or []],\n'
         '                # ── IC4_ICEFIELD_20261211 ── R\n'),
        ('                "trail": rt.get("trail"),   # ── IC4_ED2_20261213 ── T\n',
         '                "trail": rt.get("trail"),   # ── IC4_ED2_20261213 ── T\n'
         '                "exit_again": dict(rt.get("exit_again") or {}) or None,      # ── EXIT_AGAIN_20270102 ──\n'),
        ('                        "gtt_retry": [int(q) for q in (r.get("gtt_retry") or [])],   # ── DAY2_FEED_20261201 ──\n'
         '                        "db_id": r.get("db_id"),\n'
         '                        "paper": bool(payload.get("paper", True)),\n'
         '                        "phantom": bool(r.get("phantom")),\n'
         '                        "entry_ts": r.get("entry_ts"),\n'
         '                        "exit_order_id": r.get("exit_order_id"),\n'
         '                        # ── IC4_ICEFIELD_20261211 ── R\n'
         '                        "rsi_hold": bool(r.get("rsi_hold")), "rsi_held": bool(r.get("rsi_held")),\n'
         '                        "rsi_held_min": r.get("rsi_held_min"), "backstop": r.get("backstop"), "trail": r.get("trail"),   # ── IC4_ED2_20261213 ──\n'
         '                    }\n'
         '                self._core = core\n'
         '                self._rt = rt\n'
         '                self._paper = bool(payload.get("paper", True))\n'
         '                self._paper_fallback = bool(payload.get("paper_fallback"))   # ── IC_PAPER_FALLBACK_20261103 ──\n'
         '                self._adjust_only = bool(payload.get("adjust_only"))\n'
         '                self._group_id = payload.get("group_id")\n'
         '                self._pending_mtc.clear()\n',
         '                        "gtt_retry": [int(q) for q in (r.get("gtt_retry") or [])],   # ── DAY2_FEED_20261201 ──\n'
         '                        "db_id": r.get("db_id"),\n'
         '                        "paper": bool(payload.get("paper", True)),\n'
         '                        "phantom": bool(r.get("phantom")),\n'
         '                        "entry_ts": r.get("entry_ts"),\n'
         '                        "exit_order_id": r.get("exit_order_id"),\n'
         '                        "exit_fills": [(int(q), float(px)) for q, px in r.get("exit_fills") or []], "exit_fill_oids": [str(x) for x in r.get("exit_fill_oids") or []],      # ── EXIT_AGAIN_20270102 ──\n'
         '                        # ── IC4_ICEFIELD_20261211 ── R\n'
         '                        "rsi_hold": bool(r.get("rsi_hold")), "rsi_held": bool(r.get("rsi_held")),\n'
         '                        "rsi_held_min": r.get("rsi_held_min"), "backstop": r.get("backstop"), "trail": r.get("trail"),   # ── IC4_ED2_20261213 ──\n'
         '                        "exit_again": r.get("exit_again"),       # ── EXIT_AGAIN_20270102 ──\n'
         '                    }\n'
         '                self._core = core\n'
         '                self._rt = rt\n'
         '                self._paper = bool(payload.get("paper", True))\n'
         '                self._paper_fallback = bool(payload.get("paper_fallback"))   # ── IC_PAPER_FALLBACK_20261103 ──\n'
         '                self._adjust_only = bool(payload.get("adjust_only"))\n'
         '                self._group_id = payload.get("group_id")\n'
         '                self._pending_mtc.clear()\n'),
        ('                    record_alert("IC_GTT_ALREADY_FIRED",\n'
         '                                 f"{self.strategy_id}: SL GTT on {leg.symbol} already "\n'
         '                                 f"executed at the broker — app exit suppressed "\n'
         '                                 f"(double-fire guard); booking follows the broker fill.",\n'
         '                                 severity="warning", strategy_id=self.strategy_id)\n',
         '                    if self._say_again(rt, f"fired {gid}"):      # ── EXIT_AGAIN_20270102 ──\n'
         '                        record_alert("IC_GTT_ALREADY_FIRED",\n'
         '                                     f"{self.strategy_id}: SL GTT on {leg.symbol} already "\n'
         '                                     f"executed at the broker — app exit suppressed "\n'
         '                                     f"(double-fire guard); booking follows the broker fill.",\n'
         '                                     severity="warning", strategy_id=self.strategy_id)\n'),
        ('                rt["_exiting"] = False    # allow backstop to run the close\n',
         '                rt["_exiting"] = False    # allow backstop to run the close\n'
         '                self._exit_open(leg, reason)         # ── EXIT_AGAIN_20270102 ── (it can be off all the same, when the list could not be read: process_due looks again)\n'),
        ('                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][BLIND_STOP_ERR] gtt={gid} {e!r}")\n',
         '                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][BLIND_STOP_ERR] gtt={gid} {e!r}")\n'
         '            if not self._say_again(rt, f"{reason} {gid}") and rt.get("exit_again"):       # ── EXIT_AGAIN_20270102 ── (only the tries every 20 seconds are quiet)\n'
         '                continue\n'),
        ('                                       backoff=False)\n',
         '                                       backoff=False)\n'
         '            if str(oid) in (rt.get("exit_fill_oids") or []):      # ── EXIT_AGAIN_20270102 ── the order noted before a restart, and it is counted already: the next try sends the rest\n'
         '                return ("FAIL", None)\n'),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('_k("stuck", "error", "{N}: close not confirmed", "{sym} may still be open. The app tries again. Check Orders and Positions in Kite.")\n',
         '_k("stuck", "error", "{N}: close not confirmed", "{sym} may still be open. The app tries again. Check Orders and Positions in Kite.")\n'
         '# ── EXIT_AGAIN_20270102 ── (DEF-493) Icarus, Icefield: Zerodha refused the exit until the market closed\n'
         '_k("open_night", "error", "{N}: a position stays open overnight", "{sym} has no stop order tonight, because Zerodha did not accept the order that closes it. The app closes it right after the market opens. Look at Positions in Kite.",\n'
         '   std=(None, "Zerodha did not accept the order that closes {sym}. The app closes it right after the market opens. Look at Positions in Kite."))\n'),
        ('    (r"were already sold in Kite, not by the app\\. The app does not count them", "adj_hand"), (r"learnt of it only after the option had stopped trading", "expired_kite"),      # ── ADJ_PART_FILL_20270102 ──\n',
         '    (r"were already sold in Kite, not by the app\\. The app does not count them", "adj_hand"), (r"learnt of it only after the option had stopped trading", "expired_kite"),      # ── ADJ_PART_FILL_20270102 ──\n'
         '    (r"has refused its exit until now\\. It stays open overnight", "open_night"),      # ── EXIT_AGAIN_20270102 ──\n'),
    ],
    'backend/app/event_bus/test_alert_words.py': [
        ('    # ── SAME_STRIKE_20270101 ── Timberwolf, where another strategy holds the same contract\n',
         '    # ── SAME_STRIKE_20270101 ── Timberwolf, where another strategy holds the same contract\n'
         '    ("IC_EXIT_STUCK", f"IC_V2 overnight: {SYM} (L2, SHORT x195) — Zerodha has refused its exit until now. It stays open overnight without a stop order. "\n'
         '                      "The app closes it at the next open. Check it in Kite", "open_night"),      # ── EXIT_AGAIN_20270102 ──\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/ic/test_ic_exit_again.py': ('d90acabb14701220', False,
    ('c-qZ9>2ljfn*a3_J<Jb*2~3lesKm@DRf;WVRF-Yo(o8waRbe2qDPc$gGyqECs8p4Qm}l4r%aiPPbOYTuc*st6U5QNsjYju(pUrQ?l|P)waP-`t&!5ZiItb<SVE8<hN$LedPu>Tq=U@9l*qSeQzS;Rk{QjTc;6HKv>EyyY`sL{4o!4!5zi)Ti'
     'U46^Bc=c@mpzVrR$FHC5zu0Svlc66k65)p<_$bGLoQ^~kiqn&S9QVb4$v7I__#&3$MIsZC-bfL}BN@XdKNZ7igjanrmDeqCk|rWaqdAX&<pha{#$$1{#OFd+BoR%3>&AP2GLa)e8xV^y4W@#xkD^ez!k@zMJ9v(sna9CUiW@%>*Kn5r(-J?+'
     'aTLSQD4fzOL@4i5kw%N*4ZIkyz#<ZVrXM$6*oQ?Y5pH#!2C&^E^_LRA!Taul^d?%QI3nAPfZZx!w8RCx>f`azsTfA#D2m0*5B+N#127CU5N1&rq!EJQO5Ox;2NxJif2t-N`$K;u5!86&^;F7q7vKe(dlRJcS#smgak0Z;1h5ef>|EpBAN^|q'
     'pXPp?0^*x3c!dxbFP|NMI{M{VyWQ^m{@ee+KQ9E$#%}|#G7d+5A$@?)1eXLrLSz&s=(K5q4osk)5ddc~jY8ODU))4@@L&pnVsxc(AV)5s3P6Ngfd}Y)DS+2ygx|_A2(JsT>GEs3@ETv>X7HhLFrDITeyA3H<A>J?Ph(&M(FMSYi6X{9EJuaO'
     '_jvL>nmh);!Tc~QQ!G;C4I&FBcyn@kDu4j5WO^rM_#^LQ98IUuU6PS2%>Ho!L?h-)pp9@(B*QqEr^)kp5qil25S9Qcw&K@dHjiM>$uij)$I(oT{8Xj^(5kwDpGR_<`a8x29y<5an`v;RN1nmgogJ8{g*RG32na|W;PE7l9lYsy9>7(4Ub6+D'
     'h^DvFX~Ni8hG{a`yKFX}{BY;#55t4m&dP)hyef{)#QHzqh%ox>_r>vkyIY(OS>J=D1QX<aaelt-d<1PkW{Z*83WgfyF#B~JE#_Xv`-wPt`F891;6HB~+)8f<l1xwji}&*M{rT}LSDYH3-k%-6tDWy&4i_ZI)D%~7G?B5F#*6d@*Y@+pCi~ra'
     'eROhqE)K=ua_8I?XRi3<iVyJp=&S|b;qNp0`xE{BVLdE~ZBfh){ppnC<9v}aH#4$lKnW=JND8~6^P&f;0A(nOCX`d4S#~}z0trvSN09X(m}x!gB7CCj@Gsoj+1VM%u^8US;lv36{VvI9SBzxp2h+nwquJlVrGY{SQ)k>5JnTjjA$CPDrjbHU'
     'K|buhJvl$$eY_M8ILBi{d?#S6`2Dy4hzBHXo~=3Pzi78F;Wj+XmuQP&lp1rvE1UF67^Ls;8t@MRyagx(u|W%Nsx7eOb;iI;%NaoI9-tE*c2LeP4;vRzgj#0_!#*#7+7rF6Mx#-sv*85*Wm1nyuqLb_LFA$)Xo+zP<#+<H&2%n2Boe?6s*x5<'
     'OfQ(Yti%rCi3!L(SN+@aLV4%0=ErerKD<4Z<CJI$cCbS?af39}LDBAtZ+-ax+sR!s2Mj<97ITQZC!nVI1)xA*CU>oCnL3Rm9yVOjI66CPH1R%t%I7fFp+P)pfd&BEA#GZt;B9K1KZ&+I0Z&5ro*jx#>0ayyfaQ;9z|7=v97nMOD9WdgWx9w%'
     '0$Opm3{V4d040Xt&dzY^Cy988i_I{Lb_c15Su|QqNv0v53RXxW0gXZGYSRLxAt0akjcCkJ;CTV?n&&x*oC2YZ4e;ZY7QO3GO#Ru_2t<TJv;v?x4Isl$(>R-n2)SPbfg0uDv}#O7?EYx!jB^@(4~7f9hb#|}9d2$u&HV+caMsr%y^DmRv@kM+'
     '3YY~b9B*WdHkQjY1XIjpk^q>%`h*)3IZrdnwzo$Fp3)7F>n&b0e)7n={&;-x@mKHXqnB^qzkcn3Z2bA6b@J}w_}v9c?3Zugal##J$`xJEh&4du7lR(~5)fL5Riy<pxM$?j7w>=(HFKd*B{{8E2(l#@FFmkJ(qKpos-7S9)p*SVqd`MKp>fGH'
     's1P((=(v)gotz{X9X3v0djIGGkImBI;YGZV7N07TB-wu25qCbDzF@bqjSRA0oOa<l3Uovy{yU3qfhHrMTG*rm^ES~8n@BlNGUK@gTQzW*p-5u_Hb>SF!GhI6wq}#J7_zu&Fh3Pw0rb+39ZM#|DspPIAA(!f6FEB*#VUxQ%YgGcHe~WGh^xgC'
     'V01)&4{EZ$xQZ6nHz_(62V^mUal79II`?B>6w&FnTL`=YU^a$C6#$BR!NH3q>KLS~Rr>=omsF8NS(6;{g5~_MXYZHI8W1+qD4HaFwx!XdL&70-P7W4qAI6YRmNTa5H03-Aq~W1?9)lYo9rb?k{5ie8X(G*H-tP`+fN>icid4QeFc;HgPB;Xw'
     'c^nOaKRjCX*c^0CQUQhx7cttfYy&#^0P>S?z0)8`o$D5E*MsdQPP2)`cFi_{)3kMr@$xA2fPW{hLS38=rfA@J!RT_(NWrKJ8<&~Ro!`S<(2!Tr^s;Iz08S7rASdS<k>ngBDyPUP^Lv+k78{G~EYnDklmDFG{}YK6eMv;C@~joE8GnG{f8sne'
     'FmuFBvw`H1yjE{+ngZ9{1dN*B@2m%j4UPHzstIvnYWGNEiL$BGo)x_hoa;dYq=&@$;N$0XsXl>nxdycgqLQ$Cjo4K$@`ov!?$>Dw_$Bnh9Q5ACrLtWvHQYTUe-CXfjeML9-iY%#nVh8$`wf$_qnN@cJWe^jx1i@yfZ`L^5nu^736}FnUoQ|C'
     'iiS)=Hh)AbZrU|$IE9+VX}4h;Mw3<|!6UnO&hQEFThe&xF@bz5I<1a9IyYKjc;n~4|5}($iIJXtm96!0!wg}7ogIuG`yBgOaJVQXF-UsD7qcK-q#$9(DFvfg3+=L$WTGtD!4V1JASGb+RrCTm)Xk$dS+pb?j~nhz*{1;@01n{IfM4a4X`4Tz'
     'uCpdxn@ZR%o1bKzg7NN5yRJFT)%Iz#WRDWg{{l8`5#?p`bS0A7trwL@*lVxFLRVv<)oSHIxCdOBLJhhI0MtZ7RowW~agLoS04hd9bSN8c0d(xxGN5417#jhllYr5RhWy)$m)_f>k8h4Iy!U^<XjCAA{D4*{)4>@rTe}kGT?KO*X+nF)W(%}$'
     'Ui%=MH(`!CGS7r74(0t$!FB8uv7%<N@xbsm!M~SLzm~<COkE=on@9FCRmynE<bo!3WpEIl&}1X6OFpuns9@)oSUNv7G4mxDvA7~b4~RZAAyC4T_;c`$uGsIi+Q2#htTXu5>Ec&YVxkk98DxY{zY3k5qlW3GX`Ft7d*{cer^ZbKvG5S<&4YH!'
     ';Ghbos$i)7Lgd3j?87dCfFcoOHvz16&rf$%M1sx2-A5G)^}+qy9P<={F;QL;ZGH{X{UXk3X*s4pt--Xv0@0tEWj<WPesyuCT=VsFV=`cwFUjQ?u~G;n5Qfqi;C7orKV(IlvsLPYeZkS9sXvt3_TyL^7^!p>wZE54J<LIP$xRd+j&T@yIKNX7'
     '-l&KgR0VZ%BYxdmVRh<tD@By8fj6C*?rbKsdc{yZrioBx=hT|p{N+?qrtd?r-+dSrMOEUfLe12Ou7Z48uWD+<SV6(tLaa)5Jx#SdNrfELV&eeUeFMIql>o}pLayGL9%5w3R;hw$kt#a}?hG8FFQT*$%}Y1Gn>igG=Z-SVcT;xX+1vyz6Fg{!'
     'Hn5#ID8Nbq>)M}Vv~vI+9N6Sn;+gQ-!Utx(LT&T!VD1=EO!_eB^e>y2)xd_gndvf2kTHEGxvj)8RtdJ;QgqwepLU75fC=~pdReggZcqI6&=#ujeXm0pfSDcI0laC@2H)hTLkcrF=6IJjIq3gz*{mUuP6ur}&5o4011-a8NEIU@e+S$gy%}CC'
     '4)9?+O9ZpAPEa(wOj>2*2=)vf7VX*xAv5zSI5k~1*p0&RuzXj2)KW=BjN2QDoK9ESr(tIDqvS@VYWWYQ{6LFTSld<!%T-ig77C4*@87*X`S|wumARj1oy(Gq!`J(lTWh>OgatI5!|0A)3;(uaNmAaqi5Br;r{^ksAMSOUM$FNQA4L;*+Hll|'
     '(QF2?b?C?O5|@ASk7KogP}r1gE~nG2#VlLEGe4fllv2H<B@A<iF`J|T*f!|NX<czcRSdvQVE{O%&@k&7GL0fqFlK5RAO)MLGGaolHVR%JU^oK2g|78PEuZa|_)HNTlOn0WAQic<M+>hkMS!&?i<#5NMiK3CmgI~-qWqcV6sf&W&17Gqptd8L'
     'jfi6{-EOB8d6%xpLgaem8xq|?t=nZp8!)CP?l8H41Fx1kOd|**{hZ*6vYyQFoa!oK1Qw6vk$wZKbP3#qA_>$frXCVs7+po9Wkz;Had~;og89pigEUyyYk+3tqm;Tz!ECM7>x}qv6$lA+ZJx|1L$1tn*3__pU@Er|krOOFNCO}3+o1$mjxu@{'
     'jWBaU((C|en0TR<GTWMHDaT@F?{dQ**X=1|pgzTk>Au>upqT?b%QK*~i0bH4G4H9AXt$J!tV%nYE8a%sC~j(Rpr^7xl%HUkh^0;sdSHKjs28<Lks6jIzs^J*rl&Szao|RHVKk<41Iz<jkr5@NIfTuravYOc&*W|7HD?j|lbyXbj@sCKD7Ymk'
     '(4#?v>E8Ri@WC&{2sDv-gv>o@@mdBTc-#F;q>TuJ(>`W)%%C$93*QS93{hkJd^wkVn|(q2^uab#a@c+?r@Y_@4*d|N3Ham8!B`sjG%l9+F6G6F9=Tg^XyJ`RIVF!41Z6M|6m84<s#|%+^f~}EZzcuSIAGn57O%U>8dw-Q<4R&Cf^zr;7|!D;'
     'mBTdilS}kw1*CONhZYy6o65?@AVZ>snrPfgpdltUGSs_dsAG~i0@s_g4FUqT>(<!m+gal!iMZZzUm1P;YV?l<iV0JB?g=Uv1yR410>jB@+nF8IZuP#HPWP(m)Lgl$_RQ&(O$a})k|aBu?VQYjc#=4*4mB6)`YVU_E3ikE$|~Q9)Jc^LKdN+G'
     'v6cZ0T!7VLUW<$FcGfJZ%pYp<_yc_S(kN1~1AAoz?`t0-!<rS1L!+L2EptblxhKI?h?Ob{1<XqzqB+^M3YF1VN`_Ubb&D^j-R6eG+B2Q08t;BP(eWom_o}F3?`b}c%7hac3>qksG0w6inizbzTvwRsSjFwBs?%UcnuF%#*o{hV9KFRG`vDp%'
     'N*#fPQHQDn5(!pjl_yrJpSbD<YqE)uYH7&ELgs=XCz|<ms%oc1`P++^m>dVOQOFGCXrsX@0^Ha%DZVPj4K|rIXa7r5>6NMS%`?52HL~Bo9fjea^YfM}oySU`>iVdPqN<7*p0T6--l`N?_eG{5i5}tIS&zsSwR^ByWhDb^7S030{IS_r6s2+k'
     'KulDGgg$PT@d0&~q*-GD+Vyd8i}RCT51#o39(m1Hh;k|^ro2h;6`s7w8j)w`bGH(JJLSB3S^qvTL6@>6k5q_@i*t$go9mnk?AZWa!^JG%=wNv!mRg7gc4AaB>!!T9Ift#{;xgy4_&Yjl&4C>-8Q|g`N>3cDO#be5!~;C_SdHO62a2*pj0$vS'
     'acUg|QH?1|K>Fd5UE|iRKV3+wGQ-hTHEKC2{8CPh8Hlf@7&g18PE~S6z4M3qjT9msMQkDiv0zWs7ly*SRT<Dp3mbu)eAEYPRJUDcgzR<mby5Y4W=vv7wc<Kl8`brr#13#Fu&+pP1?k2tyaCg#(Tr8~q#BuA3ku{PsQy48vkf`Y)QIrHVu)&0'
     'aq2e8wlwwjx~{A*w~!_!iBZA+ds%y>Yxr8a7gA>qb3vcGQmVe+PpAb?SN$s`fLV_$PHXa~`E7$b6?3VStRT@-%DlVqCB4DAMPSVv{}xGHhPv!KFXpvY&VIxyY6gm*I@XF^9gr}teNETyP6^r&<t`V<7|aU5t(7Carx@&4sOYFX8^kx*RNA1*'
     '@KGygdMgl5PN?1qHZ!b(F$J9bIMXMjJwA)Sf(wKK;xk7XEoA~oz$cVs`D*Z|0{Gk!wUc!)HSU&bcd}9^7}<W&?;O<Ui=KiMxQ6K{4r68E<5juJTAy_9K<%oqnSjK*$|Q}b9i?C1macwbkzdR}8U`r)JtIG!;A*%wP9>J|8t&IvSgcBkbk>QQ'
     'VbIA}DRQjQ50cafM52@j?SRG1s2=7~5};$3G_b^=!NKQ7vnAfEkT|k8#RIV=8@3dqkTBcCxTU+)Czh4y>$PPn3Oj<32p@P6eOwJlVEp1mu@^?6q<Uw*<{_0YU`f_u^+Qy6pIy!$$I)sp*--xKHXjEF&`YxkiW`<D+^yuA9XXh|IlQ(9G`U5G'
     'R8zLkzbZgb86Ty4zV*$@7{Eeey0BE3Pd$ISI-h#}RQ)57^%*y8=)XyoV>u)jCw}4rNv=?=x=RI<+3kz7MzhvMX6D8X!Lmrz!UA|Jd4*+ef4gE@mH=73KV`=h>1sOb^eU<>Rc`_k-ZW!ij_lx-O8vc=4gS4&fXN@l13>h#U&>HW1P|O1c-w*-'
     '8LF7XR{^hCgf*OQeetEPR;cjJ3byyOuI9E}ez`QvKWs3_gILP$!`=q0K^b)E-iItUZrmrq;&dtz+a=vwv?lQ>*KVLN&C4{njzQKTkrK_gBu`h<6{b6#hXy|i?1)c1Qt3NSMyq*v+}PNZA*Ca<Vf>x=u#q9Ty{%Ztdam*#ESk^76tL*F#lw3)'
     'Y~XOHlsVnfFDsDm!>({H7{E7%MUh5PbGHcm-Cd*3pS&@eh`T8K%%uq`3W}?fF{ald$&1Wl`P#%N0HwRX(o}t+L&4f-5=MRrR=!jjCffSS>h=xSYh}r7vq)8|vzMjysManf_6yxTDCaW?&!SrkZ6&IULb|HT{rtRjJiC&yDq;VeE)PF!TKvAY'
     '0DiL~_*HRBVvlTQi$6>rVUy;ddeZ&EtQ93`_59Oo3xW>^{t`BiRBor@EP@|1my8@ChcpICK=KsS`5|Sld%z7m7Fe#&(QGQhU&%D<7>BFvKdfS#I@YOVpI%n}sU5wD>VH?VkpBb@$`|g}vd{lzFHWV1?qty)E$}<FZd$Kfs%~E`hKcjLZM#HR'
     '7Y4=>E{^~cTs>x%-?HgZ4gl<7)h(8h)Rh3j?OttLno;6qB~iDLPIaNY7>_C-8zG9sSl)p%n<l#cGCSW0KzV-g@y)Y#cW<w$^FTXW2)hob&!_kLWSMf7R_e&6L-FvbFAjQ-TXX^$4`==QwIr5RqgTZoYvkCT1-RrUx|1Utwu(SVWNly(^o_bk'
     'JWe5}G^<xh^%1!`4uLiS%F@ISR*3~u0054vdV)-H%iW){(^Gb3EYd4g9AQudeBMxHH2rv{3V{9uM~59ZBoB%wm?8(Q2qldwU&sw@ZpmiPiGuuYgkoNiLzZv;)wODw953&rcbd%>dh2)2+U}!z*G#pImn~R}5v<kmmy!+LT}|x!s~xtAk}{+9'
     'R|h$eN7yz*3UI5PHC5G{9k`(DB6KB;IuT6u8m;o*vKlO_<|=c$I<*d2$c~rwh~<ENwFq1RK&bjjX!R>ti2Pyg<1##{Odx}*?shTbIoC)h80|3QK;@c+V3fc|ZU9+Rx#t=&72uq9MFZRFqCTv!?Q;Z%J~x$k(v$wgD}8D;#+p^&d(G<C&1z)w'
     'Y+e=MsQU^aeYsJHvUgC2Tnu&;S;j`ObtaTL++%}G^pg@;Up36nY#wAf5qIC$Wt12=r;F6)$k87v5g;AM>42vjnf!5ueYxMRETS$UZoj?SlC18A!L)`h=dbJlPq!-*sI9hBflMr{Pds?c(={VTP?JxuXk)cgUu^g18!=wQT){!btYrTh1=(iW'
     'rmCXCK1gF-nCedoRjmnEJ)u>hKGJ2GwoeOqSrt91HOIPHQPPjwd&YI~+g0@!&EcN-R)qGg>cXUri<9#06k*zS^E}WhvwU^M4=KP1VfAO%^{<J6?04!LA6)Se0;IdW$1G_SsbdI%$P724ipjPPDwf+PDuW>eMIFN~QdeEU3Q!h2S1yN8C8n#D'
     '%Wc<6Sp~y7sZ@1tG9|<lZm*K+<l%*~ByXr`E6sC*rE-=R-;>#&T{>5nXyENWtPAK~o$^OSr_Kse_qRJjPH}8r+35l2%a~52@uzSr89dwTU#dkK=W2nCPZxi_Xq_Iv`sMgzYY`5oelT;a^-!6>p>S?NXWZ`BHvT;80?jdc!EkV9rK%-tv}40Z'
     '9qGipkcBt!Jxzt{EgBT}53D8OyBQR->PE%F3yn8@cbFg5ORq@|53=_phkIFTlmWwoUJIq#-a%WNvHEzj!ugb1I#?piT1vlAr8dJNHSU=8a!WK>+r0TA15M|kY3pr1dkyT$zUkZLyXjRNvsQ7=X3etoF??iXRGn?~BsG`=qwXv>bJQ$~u^-dp'
     'f<zCD;$rx^veB$;Vt-#P7K#$VY)!_IbTpo7ya&0+G8&CHl+)T;<Kk6aGSFuZ<MXW1=B6jyteA{DiR~zxC1T4(@RbaRqW&Ep7$H`3XUT*t^5_N?gNDJyDuWK4+^j|ZYjt*R>-$xhMPJltzfsS0;@^^6iFJD*yJ-ZT{u0a9H1bD$K_4qu=T~%9'
     '0e*xh4h2Ah2jzCiQZqd}en4h2>v>k}L&3I0=Tr`Qs!{zjmlwGlexijB8gYuAED;W!<V$I8G?S7Bod-I&Y;s?yTYkc9fuLivjYzB2sX*{hu$lWy1dN)l4kCLxACg3z@66h@vJMHhdK6=+omcMEcH7r((;lAtRd=8Pl5&sr6MbTNKM&$1_@m1;'
     ')wF*|YkncoUC7^==O!`zt~oG?EEdYpk+8%_Z@#}qkxW{ONkV@P4!=4uiLPzVc4dm$&yNGh-SR>am_u1KS{gQ2!Q!aCv)qqQ<B$V&<%oHjCg*w7fdFO=U+E->V(!O2Ugb&kZTnfzRrx3lojvf^R<C{K)~PQ#B;pItK0z_!R*7G{!56B<bAI2b'
     'Co|iPHzLG!FUBvM&-OIh@Ac|cLCy<zagbtkSkW?DF<BM7&Uot1GwVPU^JEIUjVz6r-it?}=mS$4f8;qR1(8}lJ2U}SO)2J<{X9w4k)-AsXfT%h;x;4pYs?v~jHrL5ra~2GHp0wX#jn2(uRW1Gf5`hRh`MxSB3w`%NHi9eO^_s3F;RrVm6|g8'
     '<x_hq=rff6ugJ0x>wf|jPFm<W4pvbad{t$*NF@5KWI0krz^z4yb+MzOdAyFiCwPXl)#Kh#w85bX`$YCa?$LVKAabVOO!@Il#gnMoxsF5>4k@$-R`f3y7v9n7$K#_{zk07vKH`C2h{a)M>zUJ)wdX<MFaS6EttfR!q6*>j?{t{aZ7LJ#*<~VE'
     '5_2=?-%%B6lGfIVm?8+fM6e3vfK%{cbJb~U^@hOrHK(oVqf+?SwZ2AY_Ufe2IF|C?GB5ksh%dgO0*9O}6hK)i1>Dd-(*5tQ*~(%bUztBrnSjo+4#Z1b0I<<Xn=byILuLi@i?d^dDh?0|^)EVfthOkm@31L;Djo^6&6%UyCRgnfQ;gGwSlHWV'
     '8*O^*s11Rq9rHLt<)w1exyYr{vtAva9$y@bi@zNUU~lpE=-uCsPEUU&A)VHorM3S<)zPtabqMCK-PN8Asd;$CnTvQXXOb%+pwE$<O6qbp&tIGwM=x4-_)q!Skh7+3qi3fR_PcaA;ZA@*=z>z)^GNu4-VEs3^BQ?JZ_MdD<4k)uJLA*M4+e8p'
     'gTAZV9Neljp{spdgRu3lGpQdfd>Dr<y{1RAavQ8jJE;>ISsr;ml=D;^(?0>1GZtF>^zVhmK!Nl#0alt!Uv1HHJeaSLL$ZFnY22`u$=o&)5ArXuUNeA}9w~41zrzPa3f*l!(x~HCeepmS%q`<@tszBemgfoJd7xbS-N$G2yN}}K-;Q6tITvR~'
     '=O9|)`Tqqnz=Zb')),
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
        from concurrent.futures import ThreadPoolExecutor
        one = lambda t: subprocess.run([sys.executable, rs, t], cwd=repo, env=env, capture_output=True, text=True)
        with ThreadPoolExecutor(4) as ex: res = list(ex.map(one, TESTS))      # side by side, four at a time
        for i, t in enumerate(TESTS):                         # a busy computer can make a test with a short clock fail: once more, by itself
            if res[i].returncode:
                print(f"  once more by itself: {t}"); res[i] = one(t)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    bad = [(t, r) for t, r in zip(TESTS, res) if r.returncode or "no such file" in (r.stdout + r.stderr).lower()]
    idle = [t for t, r in zip(TESTS, res) if "1 not runnable here" in r.stdout]
    print(f"  {len(TESTS) - len(bad) - len(idle)} of {len(TESTS)} suites pass" + (f"; not runnable with this Python: {', '.join(idle)}" if idle else ""))
    if bad:
        for t, r in bad: print(f"--- {t}\n" + (r.stdout + r.stderr)[-2500:])
        undo(); die("suites failed - restored")
print('ok EXIT_AGAIN_20270102 applied: an exit of Icarus or Icefield that Zerodha refuses is tried again until it is done. The installed app does it after the next build, a VPS after its update.')
