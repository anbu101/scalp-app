#!/usr/bin/env python3
# apply_own_stop.py — fence OWN_STOP_20270102
# (TD-453; DEF-467, DEF-468, DEF-494). Goes on top of STUCK_STOP_20270101.
# LIVE, while Zerodha's stop-order service is down: a trade is closed by force, its stop order (GTT) cannot be taken off and stays armed, and the user is told to delete it in Kite.
# 1. DEF-467. The account guard keeps every OTHER strategy out of that option, because the old stop order would close their trade when it fires. The strategy's own next trade was let in: Icarus and Icefield sold the
#    same strike again at 09:18, beside their own old stop order. Now it counts for its own strategy as well, and the next strike is taken.
#    The rule stands in the guard and not in the condor: the danger is in the option, whoever's stop it was, and the guard is asked before every opening order. So one place covers the condor's entry, its adjustment
#    buy, Icefield's second condor, and Timberwolf, which had the same gap. Sphinx, Ember and Beacon go on trying to take the old one off themselves first. Bollinger V1 and V2 buy nothing in that option then.
#    So that the condor steps aside only when it has to, its engine tries its old stop orders again in the last three minutes before the entry (every 25 seconds, on a thread of its own, the entry never waits for it):
#    between the close at 09:16 and the entry nobody looked whether they had gone in the meantime, or whether the user had deleted them in Kite. The log names an option that is left out for it.
# 2. DEF-468. The message "could not be cancelled ... DELETE THE GTT MANUALLY" went out before the exit order, which waited for Telegram: up to 10 seconds for each channel, and the condor's second short waited for the
#    first one's message as well. Now the exit comes first, and then the message goes out on a thread of its own: same text, same number of messages, also when the exit fails. Icarus, Icefield and Timberwolf.
#    What the exit says after that ("the position is still open", "exit now confirmed") waits with it, so the messages keep their order. The bell in the app leaves a critical alert out when another one came less than
#    3 seconds before it; these come one right after the other, so the bell is given them directly.
# - The rest of the exit path is as before: orders, retries, bookings, all other messages. On an ordinary day and on PAPER nothing changes.
# 3. DEF-494. When the old stop order fires in an option that is empty by then, it still opens a position nobody wanted, and the app says so: delete it in Kite, as the message asks. But then the app forgot it, and the
#    next strategy could sell that option: Zerodha nets the new trade with that position, and the strategy believes in a trade that the account does not have. Now the guard keeps the option shut for everybody until the
#    evening (the app is not told when the user has closed the position in Kite; a restart forgets it). Not when the app books that order as the exit of the strategy's own trade after all: Zerodha's lists can be half
#    a minute behind, and Sphinx and Ember then let go of a stop order that has just done its work. (When ANOTHER strategy takes it for its exit, the option stays shut: that trade can be smaller, and the rest stays in
#    the account.) Nor when Zerodha has refused the order of that stop order: nothing was traded then, and the message says so now. One that fires in the very second in which the app takes it off is no longer called
#    "cancelled", and two tries at the same moment tell the user once.
# - Still open, older, found on the way: the ordinary "closed" message after each leg of a condor goes out before the next leg's exit order, which waits for Telegram as well (DEF-485, TD-457).
# - New checklist item CL-32: a message after which the same function can still send an exit order. In today's code it finds Bollinger V1 and V2, Tomahawk and Scalp V1 (DEF-479), which are not changed here.
# - Tests: test_own_stop.py (the real engine, the real managers and the real order layer on one made-up account). Two shared test helpers changed: each condor test starts without old stop orders of the one before it,
#   and the Fleet's account sends messages at once, so that a check right after an exit sees them. test_alert_words.py, which looks for words for every alert text in the source, reads the collected ones as well.
# Run: python3 apply_own_stop.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'OWN_STOP_20270102'
PARENTS = {'backend/app/engine/ic/ic_engine.py': 'ENTRY_ON_TIME_20270101', 'backend/app/engine/ic/ic_group_manager.py': 'STUCK_STOP_20270101', 'backend/app/engine/ic/test_ic_group_manager.py': 'ENTRY_ON_TIME_20270101', 'backend/app/engine/ic/test_ic_stuck_stop.py': 'STUCK_STOP_20270101', 'backend/app/engine/snx_v1/sphinx_orders.py': 'SAME_STRIKE_20270101', 'backend/app/engine/snx_v1/test_sphinx_stop.py': 'SNX_BROKER_STOP_20261229', 'backend/app/engine/test_fleet_live.py': 'OPEN_GUARD_20261217', 'backend/app/engine/tma2/tma2_trade_manager.py': 'SAME_STRIKE_20270101', 'backend/app/event_bus/test_alert_words.py': 'SAME_STRIKE_20270101', 'backend/app/execution/broker_truth.py': 'STUCK_STOP_20270101', 'backend/app/execution/no_answer.py': 'NO_ANSWER_20261228', 'backend/app/execution/test_same_strike_ledger.py': 'SAME_STRIKE_20270101', 'scripts/checklist/items.py': 'OFF_REST_20261228', 'scripts/test_reliability_checklist.py': 'OFF_REST_20261228'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_own_stop.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/test_own_stop.py',
 'backend/app/engine/ic/test_ic_stuck_stop.py',
 'backend/app/engine/ic/test_ic_same_strike.py',
 'backend/app/engine/ic/test_ic_group_manager.py',
 'backend/app/engine/ic/test_ic_hedge_race.py',
 'backend/app/engine/ic/test_ic_gtt_strict.py',
 'backend/app/engine/ic/test_ic_open_guard.py',
 'backend/app/engine/ic/test_ic4_icefield.py',
 'backend/app/engine/test_entry_on_time.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_fleet_adversarial.py',
 'backend/app/engine/test_same_strike_exits.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/engine/tma2/test_tma2_same_strike.py',
 'backend/app/engine/tma2/test_tma2_exit_paths.py',
 'backend/app/engine/bb_options/test_bb_watcher.py',
 'backend/app/execution/test_same_strike_ledger.py',
 'backend/app/execution/test_open_guard.py',
 'backend/app/execution/test_broker_truth.py',
 'backend/app/execution/test_no_answer.py',
 'backend/app/engine/ic/test_ic_engine_monitor_eod.py',
 'backend/app/engine/snx_v1/test_sphinx_stop.py',
 'backend/app/engine/ic/test_ic_open_drop_close.py',
 'backend/app/engine/ic/test_ic_later_orders.py',
 'backend/app/event_bus/test_alert_words.py',
 'scripts/test_reliability_checklist.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/engine/ic/ic_engine.py': [
        ('PREMARKET_TEARDOWN_HM = "09:14"\n',
         'PREMARKET_TEARDOWN_HM = "09:14"\n'
         '# ── OWN_STOP_20270102 ── so long before the entry the condor tries its old stop orders again itself. The broker check, which tries the\n'
         '# lists that nobody has tried for a while, leaves Kite alone from 09:15 to 09:18.\n'
         'OLD_STOPS_S = 180\n'),
        ("    _wake_at: Optional[datetime] = None        # ── ENTRY_ON_TIME_20270101 ── today's entry, while it is still to come\n",
         "    _wake_at: Optional[datetime] = None        # ── ENTRY_ON_TIME_20270101 ── today's entry, while it is still to come\n"
         '    _old_stops: Optional[threading.Thread] = None     # ── OWN_STOP_20270102 ── the try that is under way\n'),
        ('                    warm_list()\n',
         '                    warm_list()\n'
         '                if (self._wake_at - now).total_seconds() <= OLD_STOPS_S:\n'
         '                    self._old_stops_off()                       # ── OWN_STOP_20270102 ──\n'),
        ('\n'
         '        return IDLE_POLL_S\n'
         '\n',
         '\n'
         '        return IDLE_POLL_S\n'
         '\n'
         '    # ------------------------------------------------------------------\n'
         '    def _old_stops_off(self) -> None:\n'
         '        """── OWN_STOP_20270102 ── (DEF-467) The entry goes around an option in which an old stop order of the last condor is still armed. From the\n'
         "        close at 09:16 until the entry nobody looked whether it still is: Zerodha's stop-order service can be back, or the user has deleted it in\n"
         '        Kite as the message asks. So it is tried again here (GttKillList: at most every 25 seconds), on a thread of its own: neither Zerodha nor\n'
         '        Telegram holds up the entry."""\n'
         '        try:\n'
         '            if len(getattr(self.gm, "_gtt_kill", None) or ()) and not (self._old_stops and self._old_stops.is_alive()):\n'
         '                self._old_stops = threading.Thread(target=self.gm._gtt_kill_retry, daemon=True, name=f"{self.sid}-old-stops")\n'
         '                self._old_stops.start()\n'
         '        except Exception as e:                                  # (the entry goes around them, as it does without this)\n'
         '            write_audit_log(f"[IC][{self.sid}][ENGINE] the old stop orders were not tried: {e!r}")\n'
         '\n'),
    ],
    'backend/app/engine/ic/ic_group_manager.py': [
        ('        return (lambda sym, action: sym in lost or bool(bt.open_block(sym, sid, action))), None\n',
         '        said = set()\n'
         '\n'
         '        def skip(sym, action):\n'
         '            if sym in lost:\n'
         '                return True\n'
         '            why = bt.open_block(sym, sid, action)\n'
         '            if why and "old stop order" in str(why) and why not in said:          # ── OWN_STOP_20270102 ── the log says why it is not the rule\'s strike\n'
         '                said.add(why)\n'
         '                write_audit_log(f"[IC][{sid}][OPEN_GUARD] {sym} left out of the choice — {why}")\n'
         '            return bool(why)\n'
         '        return skip, None\n'),
        ('        strategy opens a trade (broker_truth.leftover_stops): when such a stop order fires, it closes that trade. They are\n',
         '        strategy, or this one (── OWN_STOP_20270102 ──), opens a trade (broker_truth.leftover_stops): when such a stop order fires, it\n'
         '        closes that trade. They are\n'),
        ('                      strict: bool = False):\n',
         '                      strict: bool = False):\n'
         '        """── OWN_STOP_20270102 ── (DEF-468) The exit is _flatten_now(). What it has to tell the user about a stop order that does not come off is\n'
         '        told when that exit is through, also when it failed. It used to go out before the exit order, which then waited for Telegram: up to\n'
         '        10 seconds for each channel. What the exit says after that waits with it, so the messages keep their order (_tell_in_turn)."""\n'
         '        rt = self._rt[leg.leg_id]\n'
         '        say: List[dict] = []\n'
         '        rt["_say"] = say\n'
         '        try:\n'
         '            return self._flatten_now(leg, reason=reason, force=force, strict=strict, say=say)\n'
         '        finally:\n'
         '            rt.pop("_say", None)\n'
         '            _NA.page(notify_critical, say)\n'
         '\n'
         '    def _tell_in_turn(self, leg: LegCore, alert: dict) -> None:\n'
         '        """── OWN_STOP_20270102 ── (DEF-468) At once, as ever; but after "delete the stop order" when this exit still has that to tell."""\n'
         '        say = (self._rt.get(leg.leg_id) or {}).get("_say")\n'
         '        if say:\n'
         '            say.append(alert)\n'
         '            return\n'
         '        try:\n'
         '            notify_critical(alert)\n'
         '        except Exception:\n'
         '            pass\n'
         '\n'
         '    def _flatten_now(self, leg: LegCore, *, reason: str, force: bool, strict: bool, say: List[dict]):\n'),
        ('            try:\n'
         '                notify_critical({"message":\n'
         '                    f"{self.strategy_id} {reason}: GTT {gid} on {leg.symbol} could not be cancelled "\n'
         '                    f"but position is being flattened NOW. DELETE THE GTT MANUALLY in Kite.",\n'
         '                    "severity": "error"})\n'
         '            except Exception:\n'
         '                pass\n',
         '            say.append({"message":                # ── OWN_STOP_20270102 ── (DEF-468) after the exit (_flatten_live)\n'
         '                f"{self.strategy_id} {reason}: GTT {gid} on {leg.symbol} could not be cancelled "\n'
         '                f"but position is being flattened NOW. DELETE THE GTT MANUALLY in Kite.",\n'
         '                "severity": "error"})\n'),
        ('                try:\n'
         '                    notify_critical({"message":\n'
         '                        f"{self.strategy_id} {reason}: {leg.symbol} already flat at "\n'
         '                        f"the broker — app exit orders SKIPPED (double-fire guard). "\n'
         '                        f"Close booked from the broker fill; verify positions in Kite.",\n'
         '                        "severity": "warning"})\n'
         '                except Exception:\n'
         '                    pass\n',
         '                self._tell_in_turn(leg, {"message":       # ── OWN_STOP_20270102 ──\n'
         '                    f"{self.strategy_id} {reason}: {leg.symbol} already flat at "\n'
         '                    f"the broker — app exit orders SKIPPED (double-fire guard). "\n'
         '                    f"Close booked from the broker fill; verify positions in Kite.",\n'
         '                    "severity": "warning"})\n'),
        ('            try:\n'
         '                notify_critical({"message": f"{self.strategy_id}: {leg.symbol} "\n'
         '                                            f"({leg.leg_id}) exit now CONFIRMED"\n'
         '                                            + (f" @{px:.2f}" if px else "") + ".",\n'
         '                                 "severity": "warning"})\n'
         '            except Exception:\n'
         '                pass\n',
         '            self._tell_in_turn(leg, {"message": f"{self.strategy_id}: {leg.symbol} "      # ── OWN_STOP_20270102 ──\n'
         '                                                f"({leg.leg_id}) exit now CONFIRMED"\n'
         '                                                + (f" @{px:.2f}" if px else "") + ".",\n'
         '                                     "severity": "warning"})\n'),
        ('                     strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")\n'
         '        try:\n'
         '            notify_critical({"message": msg, "severity": "error"})\n'
         '        except Exception:\n'
         '            pass\n',
         '                     strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")\n'
         '        self._tell_in_turn(leg, {"message": msg, "severity": "error"})      # ── OWN_STOP_20270102 ──\n'),
    ],
    'backend/app/engine/ic/test_ic_group_manager.py': [
        ('            monkeypatch.setitem(_B._DB_BOOK, _k, _v)\n',
         '            monkeypatch.setitem(_B._DB_BOOK, _k, _v)\n'
         '    if hasattr(_B, "_kill_dir"):       # ── OWN_STOP_20270102 ── (DEF-467) …and no old stop order of the case before: an entry looks at its own ones too\n'
         '        monkeypatch.setattr(_B, "_kill_dir", lambda: tmp_path)\n'),
    ],
    'backend/app/engine/ic/test_ic_stuck_stop.py': [
        ("# moment on no other strategy may open a trade there. The REAL condor manager on the Fleet's one Kite-shaped account (the helpers of\n"
         '# test_ic_same_strike.py); the account guard is asked at EVERY step of the close: each log line, alert, order and pause.\n',
         '# moment on no other strategy may open a trade there, and since OWN_STOP_20270102 the condor itself may not either. The REAL\n'
         "# condor manager on the Fleet's one Kite-shaped account (the helpers of test_ic_same_strike.py); the account guard is asked at\n"
         '# EVERY step of the close: each log line, alert, order and pause.\n'),
        ('    check("TC-STRK-0380 a condor on Paper has no stop order at the broker; a strategy on another account is not concerned; the condor itself is not refused by its own (as before)",\n'
         '          paper == {} and elsewhere == [] and BT.leftover_stops(S, "VET_V1") and BT.leftover_stops(S, "IC_V2") == [], (paper, elsewhere, BT.leftover_stops(S, "IC_V2")))\n',
         '    check("TC-STRK-0380 a condor on Paper has no stop order at the broker; a strategy on another account is not concerned; the condor itself is, like every other one",      # ── OWN_STOP_20270102 ── (DEF-467) was: not by its own\n'
         '          paper == {} and elsewhere == [] and BT.leftover_stops(S, "VET_V1") and BT.leftover_stops(S, "IC_V2") == BT.leftover_stops(S, "VET_V1"), (paper, elsewhere, BT.leftover_stops(S, "IC_V2")))\n'),
        ('    check("TC-STRK-0384 Icarus and Icefield on one account, neither stop order comes off: both are named, and each condor is refused on account of the other\'s; one comes off: still refused; both: free for the sellers",\n'
         '          all_ == [("IC_V2", g1), ("IC_V4", g2)] and each == ([("IC_V4", g2)], [("IC_V2", g1)]) and half == ([("IC_V4", g2)], []) and free(S) == SELLERS, (all_, each, half, free(S)))\n',
         '    check("TC-STRK-0384 Icarus and Icefield on one account, neither stop order comes off: both are named, and each condor is refused on account of both; one comes off: still refused; both: free for the sellers",\n'
         '          all_ == [("IC_V2", g1), ("IC_V4", g2)] and each == (all_, all_) and half == ([("IC_V4", g2)], []) and free(S) == SELLERS, (all_, each, half, free(S)))      # ── OWN_STOP_20270102 ── was: of the other\'s only\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_orders.py': [
        ('        # (A sale of its own that was given up is looked for, and what it sells counts: _look_for_lost. An old stop order of another strategy in this option is asked for in open_claim.\n',
         '        # (A sale of its own that was given up is looked for, and what it sells counts: _look_for_lost. An old stop order in this option, its own too (OWN_STOP_20270102), is asked for in open_claim.\n'),
    ],
    'backend/app/engine/snx_v1/test_sphinx_stop.py': [
        ('          sent() == [("BUY", 200)] and clean(K, m) and exits() == [(74.0, "SL")], full())\n',
         '          sent() == [("BUY", 200)] and clean(K, m) and exits() == [(74.0, "SL")], full())\n'
         '    free = [who for who in ("SNX_V1", "EMC_V1", "VET_V1") if C.BT.LEDGER.block(SYM, who, "BUY") is None]      # ── OWN_STOP_20270102 ── (DEF-494)\n'
         '    check("TC-STRK-0438", "...that stop order was let go of before the lists came, so the app took it for an old one that has fired. Its sale is booked as this trade\'s: the option is free for the next trade, "\n'
         '          "of Sphinx and of the others", "SNX_STOP_LATE" in codes() and len(free) == 3, (free, codes()))\n'),
    ],
    'backend/app/engine/test_fleet_live.py': [
        ('from app.execution import broker_truth as BT                          # noqa: E402\n',
         'from app.execution import broker_truth as BT                          # noqa: E402\n'
         'from app.execution import no_answer as NA                             # noqa: E402\n'),
        ('SPOT = 25100.0\n',
         'SPOT = 25100.0\n'
         'PAGE_THREAD = NA._start_page\n'
         'NA._start_page = lambda fn: fn()      # ── OWN_STOP_20270102 ── (DEF-468) an exit tells the user things on a thread of its own; here at once, so that a check right after the exit sees them\n'),
    ],
    'backend/app/engine/tma2/tma2_trade_manager.py': [
        ('            # same-instant claims; unreadable → no entry. Other books only\n'
         "            # (own=False): this strategy's own legs are one spread at a time,\n"
         "            # and a stuck weekend kicker is TMA2_KICKER_BLOCK's (at the fill).\n",
         '            # same-instant claims; unreadable → no entry. Of the books only the\n'
         "            # others' (own=False): this strategy's own legs are one spread at a time,\n"
         "            # and a stuck weekend kicker is TMA2_KICKER_BLOCK's (at the fill). An old\n"
         '            # stop order that is still armed counts, its own too (OWN_STOP_20270102).\n'),
        ('        self._exiting = True\n',
         '        self._exiting = True\n'
         '        say: List[dict] = []                     # ── OWN_STOP_20270102 ── (DEF-468) told when the exit is through: no order waits for Telegram\n'),
        ('                                   seed_working=_seed_working or {})\n'
         '        finally:\n'
         '            self._exiting = False\n'
         '\n'
         '    def _exit_group_inner(self, g: Dict, res: Optional[dict], *, forced: bool,\n'
         '                          sell_already_flat: bool, seed_working: dict) -> None:\n',
         '                                   seed_working=_seed_working or {}, say=say)\n'
         '        finally:\n'
         '            self._exiting = False\n'
         '            _NA.page(notify_critical, say)\n'
         '\n'
         '    def _exit_group_inner(self, g: Dict, res: Optional[dict], *, forced: bool,\n'
         '                          sell_already_flat: bool, seed_working: dict, say: List[dict]) -> None:\n'),
        ('                    try:\n'
         '                        notify_critical({"message":\n'
         '                            f"{self._sid} {reason}: GTT {gid} on "\n'
         '                            f"{g[\'sell\'][\'symbol\']} could not be cancelled but "\n'
         '                            f"the position is being flattened NOW. DELETE THE "\n'
         '                            f"GTT MANUALLY in Kite.", "severity": "error"})\n'
         '                    except Exception:\n'
         '                        pass\n',
         '                    say.append({"message":       # ── OWN_STOP_20270102 ── (DEF-468) after the exit (_exit_group)\n'
         '                        f"{self._sid} {reason}: GTT {gid} on "\n'
         '                        f"{g[\'sell\'][\'symbol\']} could not be cancelled but "\n'
         '                        f"the position is being flattened NOW. DELETE THE "\n'
         '                        f"GTT MANUALLY in Kite.", "severity": "error"})\n'),
        ('            self._exit_stuck(g, st, "SELL")\n'
         '            return\n'
         '        if not st["hedge_done"] and not self._exit_hedge_leg(g, st):\n'
         '            self._exit_stuck(g, st, "HEDGE")\n',
         '            self._exit_stuck(g, st, "SELL", say)\n'
         '            return\n'
         '        if not st["hedge_done"] and not self._exit_hedge_leg(g, st):\n'
         '            self._exit_stuck(g, st, "HEDGE", say)\n'),
        ('    def _exit_stuck(self, g: Dict, st: dict, leg: str) -> None:\n',
         '    def _exit_stuck(self, g: Dict, st: dict, leg: str, say: List[dict]) -> None:\n'),
        ('                     symbol=(sell if leg.startswith("SELL") else hedge)["symbol"])\n',
         '                     symbol=(sell if leg.startswith("SELL") else hedge)["symbol"])\n'
         '        if say:                                  # ── OWN_STOP_20270102 ── "delete the stop order" still waits to be told: this comes after it, as before\n'
         '            say.append({"message": msg, "severity": "error"})\n'
         '            return\n'),
    ],
    'backend/app/event_bus/test_alert_words.py': [
        ('        if name == "notify_critical" and c.args:\n'
         '            d = c.args[0]\n',
         '        # ── OWN_STOP_20270102 ── what an exit has to say is collected (say.append, _tell_in_turn) and sent when it is through: read where the text is made\n'
         '        later = name in ("append", "_tell_in_turn") and c.args and isinstance(c.args[-1], ast.Dict) and "message" in [getattr(k, "value", "") for k in c.args[-1].keys]\n'
         '        if later or name == "notify_critical" and c.args:\n'
         '            d = c.args[-1] if later else c.args[0]\n'),
        ('          ("ic_group_manager.py", "_page"), ("ic_group_manager.py", "_send_unwind_report"), ("tma2_trade_manager.py", "_page"),\n',
         '          ("ic_group_manager.py", "_page"), ("ic_group_manager.py", "_tell_in_turn"), ("ic_group_manager.py", "_send_unwind_report"), ("tma2_trade_manager.py", "_page"),\n'),
    ],
    'backend/app/execution/broker_truth.py': [
        ('        _APP_ORDERS_OWNER.clear()\n',
         '        _APP_ORDERS_OWNER.clear()\n'
         "    LEDGER._fired.clear()            # ── OWN_STOP_20270102 ── (…and has nothing of the last one's in its account)\n"),
        ('        self._stops: Dict[str, list] = {}             # ── STUCK_STOP_20270101 ── sid -> who answers for its stop orders (stuck_stops)\n',
         '        self._stops: Dict[str, list] = {}             # ── STUCK_STOP_20270101 ── sid -> who answers for its stop orders (stuck_stops)\n'
         '        self._fired: List[tuple] = []                 # ── OWN_STOP_20270102 ── (strategy, GTT id, contract, its orders, noticed at): see note_fired\n'),
        ('    # ── STUCK_STOP_20270101 END ──\n',
         '    # ── STUCK_STOP_20270101 END ──\n'
         '\n'
         '    def note_fired(self, sid: str, gtt_id: str, symbol: str, orders=()) -> None:\n'
         '        """── OWN_STOP_20270102 ── (DEF-494) An old stop order of `sid` has fired although its trade was closed (GttKillList.retry): the account\n'
         '        holds what it bought or sold, and no strategy knows of it. A new trade on the other side would be netted with that, and its strategy\n'
         '        would believe in a leg that the account does not have. The app is not told when the user closes it in Kite, so block() keeps the\n'
         '        contract shut for FIRED_S (in memory: a restart forgets it).\n'
         '        `orders`: what it has sent and what was filled. When the app books all of them as the exit of that trade (claim_orders), it was no old\n'
         "        stop order: Zerodha's lists were behind, and it was let go too early. Then this does not count. That can happen before this, or later as\n"
         '        long as `sid` still has the trade in its book. Once it has not, only another strategy can take such an order for its own exit: its leg can\n'
         '        be smaller, and the rest stays in the account. So this counts then, and also when no number is known."""\n'
         '        sid, sym, ids = str(sid), str(symbol), frozenset(map(str, orders))\n'
         '        with self._lock:\n'
         '            if not ids <= app_order_ids() and not (self._view(sid, True) or {}).get(sym) and not (_db_holders().get(sym) or {}).get(sid):\n'
         '                ids = frozenset()\n'
         '            self._fired.append((sid, str(gtt_id), sym, ids, self._clock()))\n'),
        ("        apart (TMA2's stuck-kicker rule). alone=True: nobody else may have\n",
         "        apart (TMA2's stuck-kicker rule); an old stop order of `me` counts\n"
         '        all the same (── OWN_STOP_20270102 ──). alone=True: nobody else may have\n'),
        ('            # On either side: the list does not say which way that order goes.\n',
         "            # On either side: the list does not say which way that order goes. ── OWN_STOP_20270102 ── (DEF-467) `me`'s own count as well.\n"),
        ('                        "this trade when it fires. Delete it in Kite (GTT tab)")\n',
         '                        "this trade when it fires. Delete it in Kite (GTT tab)")\n'
         '            for sid, gid, s, ids, at in self._fired:          # ── OWN_STOP_20270102 ── …and what one that has fired left in the account (note_fired)\n'
         '                if s == sym and self._clock() - at < FIRED_S and _same_account(me, sid) and not (ids and ids <= app_order_ids()):\n'
         '                    return (f"an old stop order of {sid} (GTT {gid}) in {sym} has fired although its trade was closed. What it bought or sold "\n'
         '                            "belongs to no strategy, and Zerodha would net this trade with it. Look under Positions in Kite. The app opens nothing in this option "\n'
         '                            "until the evening, also when you have closed that position")\n'),
        ('            self._stops.clear()                       # ── STUCK_STOP_20270101 ──\n',
         '            self._stops.clear()                       # ── STUCK_STOP_20270101 ──\n'
         '            self._fired.clear()                       # ── OWN_STOP_20270102 ──\n'),
        ('CLAIM_TTL_S = 150.0              # pick → order sequence → own state shows the leg\n',
         'CLAIM_TTL_S = 150.0              # pick → order sequence → own state shows the leg\n'
         'FIRED_S = 12 * 3600.0            # ── OWN_STOP_20270102 ── until the evening (LiveLedger.note_fired)\n'),
        ('    def _settle_fired(executor, gid, _log):\n'
         '        """A listed GTT has fired. Cancel whatever its order still has resting.\n'
         '        Returns (order ids STILL working, filled quantity or None if unknown)."""\n',
         '    def _settle_fired(executor, gid, _log, sent=None):\n'
         '        """A listed GTT has fired. Cancel whatever its order still has resting.\n'
         '        Returns (order ids STILL working, filled quantity or None if unknown).\n'
         '        ── OWN_STOP_20270102 ── `sent`: a list that gets the ids of its orders that have filled something. An order that Zerodha has refused\n'
         '        ("failed", without an id) has filled nothing."""\n'),
        ('        oids = []\n',
         '        oids, refused = [], []\n'),
        ('        if not oids:\n'
         '            return [], None\n',
         '            refused.append(not oid and str((res.get("order_result") or {}).get("status") or "").lower() == "failed")      # ── OWN_STOP_20270102 ──\n'
         '        if not oids:\n'
         '            return [], 0 if refused and all(refused) else None\n'),
        ('                filled += int(info.get("filled_qty") or 0)\n',
         '                filled += int(info.get("filled_qty") or 0)\n'
         '                if sent is not None and int(info.get("filled_qty") or 0):      # ── OWN_STOP_20270102 ──\n'
         '                    sent.append(oid)\n'),
        ('                resting, done_q = self._settle_fired(executor, gid, _log)\n',
         '                sent: list = []                       # ── OWN_STOP_20270102 ──\n'
         '                resting, done_q = self._settle_fired(executor, gid, _log, sent)\n'),
        ('                    continue\n'
         '                _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym} FIRED before it could be "\n',
         '                    continue\n'
         '                if done_q != 0:\n'
         '                    LEDGER.note_fired(self.sid, gid, sym, sent)      # ── OWN_STOP_20270102 ── (first: from here on it is off the list)\n'
         '                with self._lock:\n'
         '                    if self._items.pop(gid, None) is None:\n'
         '                        continue                                     # (another try beside this one has said it)\n'
         '                changed = True\n'
         '                _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym} FIRED before it could be "\n'),
        ('                            f"unintended trade on {sym} NOW.")\n'
         '                with self._lock:\n'
         '                    self._items.pop(gid, None)\n'
         '                changed = True\n'
         '                continue\n',
         '                            f"unintended trade on {sym} NOW.")\n'
         '                continue\n'),
        ('            with self._lock:\n'
         '                if ok:\n'
         '                    self._items.pop(gid, None)\n',
         '            if ok and stop_fired(executor, gid):\n'
         '                continue                                      # ── OWN_STOP_20270102 ── it has fired just now: not "cancelled". The next try says so\n'
         '            with self._lock:\n'
         '                if ok:\n'
         '                    if self._items.pop(gid, None) is None:\n'
         '                        continue                              # ── OWN_STOP_20270102 ── (another try beside this one has said it)\n'),
        ('    """[(strategy, GTT id)] of the stop orders in `symbol` that could not be taken off yet, of every other strategy on\n'
         '    the account of `me` (me=None: of all). Never raises."""\n',
         '    """[(strategy, GTT id)] of the stop orders in `symbol` that could not be taken off yet, of every strategy on the\n'
         '    account of `me` (me=None: of all). ── OWN_STOP_20270102 ── (DEF-467) `me` included: when such an order fires, it closes\n'
         '    whatever is in that contract, and its own strategy\'s next trade there as well. Never raises."""\n'),
        ('            if symbol in gtts.values() and sid != me and Path(path).parent == home and (me is None or _same_account(me, sid)):\n'
         '                out += [(sid, g) for g, sym in gtts.items() if sym == symbol]\n'
         '        for sid, g, sym in stuck:                         # ── STUCK_STOP_20270101 ──\n'
         '            if sym == symbol and sid != me and (me is None or _same_account(me, sid)) and (sid, g) not in out:\n',
         '            if symbol in gtts.values() and Path(path).parent == home and (me is None or _same_account(me, sid)):      # ── OWN_STOP_20270102 ──\n'
         '                out += [(sid, g) for g, sym in gtts.items() if sym == symbol]\n'
         '        for sid, g, sym in stuck:                         # ── STUCK_STOP_20270101 ──\n'
         '            if sym == symbol and (me is None or _same_account(me, sid)) and (sid, g) not in out:      # ── OWN_STOP_20270102 ──\n'),
    ],
    'backend/app/execution/no_answer.py': [
        ('    threading.Thread(target=fn, daemon=True, name="no-answer-page").start()\n',
         '    threading.Thread(target=fn, daemon=True, name="no-answer-page").start()\n'
         '\n'
         '\n'
         'def page(notify: Callable, alerts: list) -> None:\n'
         '    """── OWN_STOP_20270102 ── (DEF-468) What an exit has to tell the user, one after the other and on a thread of its own: no order, booking or next leg\n'
         '    waits for Telegram. Never raises."""\n'
         '    def send():\n'
         '        for a in alerts:\n'
         '            _bell(a)\n'
         '            try:\n'
         '                notify(a)\n'
         '            except Exception as e:\n'
         '                _audit(f"[PAGE_ERR] {e!r}")\n'
         '    if not alerts:\n'
         '        return\n'
         '    try:\n'
         '        _start_page(send)\n'
         '    except Exception as e:                      # (no thread to be had: the user is told all the same)\n'
         '        _audit(f"[PAGE_ERR] {e!r}")\n'
         '        send()\n'
         '\n'
         '\n'
         'def _bell(alert: dict) -> None:\n'
         '    """notify_critical leaves an alert out of the bell in the app when another critical one came less than three seconds before. These come one right after\n'
         '    the other, so the bell gets such a one here."""\n'
         '    try:\n'
         '        from app.event_bus.inapp_events import recent_alert_within, record_alert\n'
         '        sid = str(alert.get("strategy_id") or "")\n'
         '        if recent_alert_within(sid, 3.0):\n'
         '            record_alert("CRITICAL", str(alert.get("message", "")), severity=str(alert.get("severity") or "error"), strategy_id=sid)\n'
         '    except Exception as e:\n'
         '        _audit(f"[PAGE_ERR] {e!r}")\n'),
    ],
    'backend/app/execution/test_same_strike_ledger.py': [
        ("#   TC-STRK-0202  the strategy's own re-entry is not stopped by this rule\n",
         "#   TC-STRK-0202  the strategy's own old stop order counts for its next entry too, until it is off (since OWN_STOP_20270102; before that it did not)\n"),
        ('#   TC-STRK-0209  stop_fired: True only for a stop order whose own order is out\n',
         '#   TC-STRK-0209  stop_fired: True only for a stop order whose own order is out\n'
         '#   ... and it fires (DEF-494, OWN_STOP_20270102): the option stays shut, unless that was the exit of a trade after all\n'
         '#   TC-STRK-0434  shut for everybody; free as soon as the app books its sale as the exit of that trade, which its strategy still has in its book\n'
         '#   TC-STRK-0435  booked before the app looks at the list: free at once\n'
         '#   TC-STRK-0436  two orders: free when both are booked; one that has filled nothing does not count\n'
         '#   TC-STRK-0437  Zerodha does not say which order it has sent: shut, whatever else the app books\n'
         '#   TC-STRK-0439  its trade is over, and another strategy takes that order for its own exit: still shut, a part of it can be left in the account\n'
         '#   TC-STRK-0440  Zerodha has refused its order: nothing was traded, the option is free; not when that is said of one of two orders, or of none\n'
         '#   TC-STRK-0441  its order has filled in part, and the app cancels the rest: shut\n'
         '#   TC-STRK-0442  two tries of one list at the same time: the user is told once\n'
         '#   TC-STRK-0443  there is no gap between the list and the lock, and the message waits for neither\n'
         "#   TC-STRK-0444  found by the broker check's job, for a strategy that does not run: shut\n"
         '#   TC-STRK-0445  Timberwolf, which asks about the others only, is kept out as well\n'
         '#   TC-STRK-0449  what does not count as "its trade is still in the book": a claim, another strategy\'s trade there, a trade in another option\n'
         '#   TC-STRK-0450  two orders, one booked before the trade was over, the other one later by somebody: still shut\n'),
        ('import tempfile\n',
         'import tempfile\n'
         'import threading\n'),
        ('    left_by("EMC_V1", k)\n'
         '    why = tries(orders_of("EMC_V1", k).place_buy, X, 1, 650)\n'
         '    check("TC-STRK-0202 Ember\'s own list does not stop Ember here (its order code asks it before this, and takes the old one off first)",\n'
         '          why is None and k.net == {X: 650} and BT.leftover_stops(X, "EMC_V1") == [] and [s for s, _g in BT.leftover_stops(X)] == ["EMC_V1"], (why, k.net))\n',
         '    gid, kl = left_by("EMC_V1", k)\n'
         '    why, none = tries(orders_of("EMC_V1", k).place_buy, X, 1, 650), sent(k)\n'
         '    named = BT.leftover_stops(X, "EMC_V1")\n'
         '    kl.drop(gid)\n'
         '    again = tries(orders_of("EMC_V1", k).place_buy, X, 1, 650)\n'
         "    # ── OWN_STOP_20270102 ── (DEF-467) until then a strategy's own list stopped only the others\n"
         '    check("TC-STRK-0202 Ember\'s own old stop order counts for Ember too, it would sell what Ember buys there: the buy is not sent. Its order code takes the old one off before it buys, and then the buy goes out",\n'
         '          why and gid in why and none == [] and named == [("EMC_V1", gid)] and again is None and k.net == {X: 650}, (why, none, named, again, k.net))\n'),
        ('          and BT.stop_fired(types.SimpleNamespace(gtt_last_state=down), gid) is False, (gone, fired, never, off, k.net))\n',
         '          and BT.stop_fired(types.SimpleNamespace(gtt_last_state=down), gid) is False, (gone, fired, never, off, k.net))\n'
         '\n'
         '\n'
         '# ── OWN_STOP_20270102 ── (DEF-494) it has fired: did it sell what belongs to nobody, or was it the exit of its trade after all?\n'
         'def has_fired(*filled, booked=(), named=True, trade=False, beside=None):\n'
         '    """Ember has let go of its stop order, and it fires. `filled`: the units of each order that it has sent; `booked`: the app has booked these (their places) as the exit of a trade before it looks at\n'
         '    its list; `trade`: Ember still has that trade in its book ("says so": it answers for itself, its row is not written); `beside`: writes down first what else there is.\n'
         '    -> (who may open something in X now, the numbers of these orders)"""\n'
         '    fresh()\n'
         '    k = Account(**{X: 650})\n'
         '    if beside:\n'
         '        beside()\n'
         '    gid, kl = left_by("EMC_V1", k)\n'
         '    if trade == "says so":\n'
         '        says_so(X)\n'
         '    elif trade:\n'
         '        holds("EMC_V1", 650)\n'
         '    k.set_px(X, 69.0)\n'
         '    first, ids = k.orders[-1], []\n'
         '    for n, units in enumerate(filled):\n'
         '        ids.append(f"Z{n}")\n'
         '        k.orders.append(dict(first, order_id=ids[-1], quantity=650, filled_quantity=units, status="COMPLETE" if units else "CANCELLED"))\n'
         '    k.orders.remove(first)\n'
         '    k.gtts[gid]["orders"] = [{"result": {"order_result": {"order_id": i}}} for i in ids] if named else [{"result": None}]\n'
         '    BT.claim_orders([ids[n] for n in booked])\n'
         '    left = kl.retry(ExecutionRouter(k), force=True)\n'
         '    assert not left and k.gtts[gid]["status"] == "triggered", (left, k.gtts)\n'
         '    return may_open(), ids\n'
         '\n'
         '\n'
         'def asked_for():\n'
         '    assert BT.LEDGER.claim(X, "EMC_V1", "BUY", 650) is None and BT.LEDGER._view("EMC_V1") == {X: 650}\n'
         '\n'
         '\n'
         'def says_so(sym):\n'
         '    VIEWS[:] = [type("Ember", (), {"legs": lambda self: {sym: 650}})()]\n'
         '    BT.LEDGER.register("EMC_V1", VIEWS[0].legs)\n'
         '\n'
         '\n'
         'def may_open():\n'
         '    return [(who, side) for who in ("EMC_V1", "SNX_V1", "VET_V1", "TSG_V2") for side in ("BUY", "SELL") if BT.open_block(X, who, side) is None]\n'
         '\n'
         '\n'
         'def books_exit(ids):\n'
         '    """The app books these orders as the exit of Ember\'s trade. -> who may open something in X now"""\n'
         '    BT.claim_orders(ids)\n'
         '    get_conn().execute("DELETE FROM trades")\n'
         '    BT.LEDGER.unregister("EMC_V1")\n'
         '    BT.LEDGER.unclaim("EMC_V1")\n'
         '    again()\n'
         '    return may_open()\n'
         '\n'
         '\n'
         'def t_left_booked():\n'
         '    shut, ids = has_fired(650, trade=True)\n'
         '    everybody = books_exit(ids)\n'
         '    itself = has_fired(650, trade="says so")\n'
         '    itself = itself[0], books_exit(itself[1])\n'
         '    check("TC-STRK-0434 an old stop order has fired, and no strategy books what it sold: nobody opens anything in that option. When the app books it as the exit of that trade after all (Zerodha\'s lists were behind, "\n'
         '          "the trade was still in the strategy\'s book), the option is free from then on", shut == [] and len(everybody) == 8 and itself == (shut, everybody), (shut, everybody, itself))\n'
         '    at_once, _ = has_fired(650, booked=(0,))\n'
         '    check("TC-STRK-0435 ...booked before the app looks at its list of old stop orders: free at once", at_once == everybody, at_once)\n'
         '    one, ids = has_fired(130, 520, booked=(0,), trade=True)\n'
         '    both = books_exit(ids[1:])\n'
         '    empty, _ = has_fired(650, 0, booked=(0,))\n'
         '    check("TC-STRK-0436 ...it has sent two orders: free when both are booked, not with one of them; one that has filled nothing does not count", one == [] and both == empty == everybody, (one, both, empty))\n'
         '    blank, ids = has_fired(650, named=False)\n'
         '    BT.claim_orders(ids + ["another one"])\n'
         '    check("TC-STRK-0437 ...and Zerodha does not say which order it has sent: shut, whatever the app books", blank == [] and may_open() == [], (blank, may_open()))\n'
         '    over, ids = has_fired(650)\n'
         '    BT.claim_orders(ids)\n'
         '    check("TC-STRK-0439 ...Ember\'s trade was over when it fired. Another strategy that closes its own trade in that option takes the order for its exit, and its trade was smaller: a part of it is left in the account, so it "\n'
         '          "stays shut", over == [] and may_open() == [], (over, may_open()))\n'
         '    others = {}\n'
         '    for name, beside in (("asked for it two minutes ago, its claim is still there", asked_for), ("another strategy\'s trade there", lambda: holds("SNX_V1", 130)),\n'
         '                         ("its row: a trade in another option", lambda: holds("EMC_V1", 650, sym=Y)), ("its own answer: a trade in another option", lambda: says_so(Y))):\n'
         '        now, ids = has_fired(650, beside=beside)\n'
         '        others[name] = len(now), len(books_exit(ids))\n'
         '    check("TC-STRK-0449 ...only a trade of Ember\'s own in that very option is \\"still in its book\\": not one that it has only asked for, not another strategy\'s trade there, not its own trade in another option. Whoever books the "\n'
         '          "order then, the option stays shut", set(others.values()) == {(0, 0)}, others)\n'
         '    now, ids = has_fired(130, 520, booked=(0,))\n'
         '    check("TC-STRK-0450 ...it has sent two orders, and the app had booked only one of them when Ember\'s trade was over: shut, also when somebody books the other one later", now == [] and books_exit(ids) == [], (now, may_open()))\n'
         '    check("TC-STRK-0445 ...Timberwolf asks about the OTHER strategies only (its own trades it keeps apart itself): kept out of that option as well", all(\n'
         '        "has fired" in (BT.open_block(X, "TMA_V2", side, False) or "") for side in ("BUY", "SELL")), BT.open_block(X, "TMA_V2", "SELL", False))\n'
         '\n'
         '\n'
         'def fires(px=69.9, **gtt):\n'
         '    """Ember\'s trade is closed, and its old stop order fires: at 69.90 its order sells everything, at 69.00 it waits at 69.80. -> (account, GTT id, the list, its order)"""\n'
         '    fresh()\n'
         '    k = Account(**{X: 650})\n'
         '    gid, kl = left_by("EMC_V1", k)\n'
         '    k.set_px(X, px)\n'
         '    return k, gid, kl, k.orders[-1]\n'
         '\n'
         '\n'
         'def t_left_fired():\n'
         '    no = {"order_result": {"status": "failed", "order_id": "", "rejection_reason": "Your order price is lower than the current lower circuit limit of 70.65. Place an order within the daily range."}}\n'
         '    got = []\n'
         '    for results in ([no], [no, None], [no, {"order_result": {"status": "success", "order_id": ""}}], []):\n'
         '        k, gid, kl, _o = fires()\n'
         '        k.orders.clear(), k.net.update({X: 650})\n'
         '        k.gtts[gid]["orders"] = [{"result": r} for r in results]\n'
         '        said = []\n'
         '        left = kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error", said=said: said.append((sev, m)))\n'
         '        got.append((len(may_open()), left, [(sev, "No trade resulted" in m, "unintended trade" in m) for sev, m in said]))\n'
         '    unsure = (0, 0, [("error", False, True)])\n'
         '    check("TC-STRK-0440 an old stop order fires, and Zerodha refuses its order (its list says \\"failed\\", without an order number, as Kite\'s documentation shows it): nothing was traded, the user is told so, and the option is free. When "\n'
         '          "that is not said of all its orders, or the list names none yet, it counts as an unintended trade", got == [(8, 0, [("warning", True, False)]), unsure, unsure, unsure], got)\n'
         '\n'
         '    k, gid, kl, o = fires(69.0)\n'
         '    o.update(filled_quantity=130, pending_quantity=520)\n'
         '    k.net[X] -= 130\n'
         '    said = []\n'
         '    left = kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": said.append(m))\n'
         '    check("TC-STRK-0441 its order sells 130 of 650, and the app cancels the rest: the user is told of the 130, and the option is shut",\n'
         '          left == 0 and o["status"] == "CANCELLED" and len(said) == 1 and "filled 130." in said[0] and may_open() == [], (left, o["status"], said, may_open()))\n'
         '\n'
         '    k, gid, kl, _o = fires()\n'
         '    seen, real = [], BT.LEDGER.note_fired\n'
         '    BT.LEDGER.note_fired = lambda *a, **kw: (seen.append(("the lock", kl.ids())), real(*a, **kw))[1]\n'
         '    try:\n'
         '        kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": seen.append(("the message", may_open())))\n'
         '    finally:\n'
         '        del BT.LEDGER.note_fired\n'
         '    check("TC-STRK-0443 the stop order is on the list until the lock is there, and the lock is there before the message goes out, which can take half a minute: at no moment can a strategy open something in that option",\n'
         '          seen == [("the lock", [gid]), ("the message", [])] and not kl.ids(), (seen, kl.ids()))\n'
         '\n'
         '    k, gid = rests("TMA_V2", **{X: 650})\n'
         '    k.set_px(X, 69.9)\n'
         '    job(k)\n'
         '    said = [m for m in SENT["telegram"] if gid in str(m)]\n'
         '    check("TC-STRK-0444 Timberwolf does not run, and the broker check\'s job finds that its old stop order has fired and has sold: the user is told once of the unintended trade, and the option is shut",\n'
         '          len(said) == 1 and "unintended trade" in str(said[0]) and may_open() == [] and len(BT.GttKillList("TMA_V2")) == 0, (said, may_open()))\n'
         '\n'
         '\n'
         'def side_by_side(fired):\n'
         '    """Two tries of one list at the same time: the first waits for Zerodha\'s answer until the second is through. -> (what the user is told, how many may open something, what is left on the list)"""\n'
         '    fresh()\n'
         '    k = Account(**{X: 650})\n'
         '    gid, kl = left_by("EMC_V1", k)\n'
         '    said, asked, answer = [], threading.Event(), threading.Event()\n'
         '    k.stuck = True\n'
         '    kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": said.append(m))\n'
         '    k.stuck = False\n'
         '    if fired:\n'
         '        k.set_px(X, 69.9)\n'
         '    name = "get_gtts" if fired else "cancel_gtt_verified"\n'
         '    real = getattr(k, name)\n'
         '\n'
         '    def slow(*a, **kw):\n'
         '        if threading.current_thread() is first:\n'
         '            asked.set()\n'
         '            answer.wait(20)\n'
         '        return real(*a, **kw)\n'
         '    setattr(k, name, slow)\n'
         '    first = threading.Thread(target=lambda: kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": said.append(m)), daemon=True)\n'
         '    first.start()\n'
         '    assert asked.wait(20)\n'
         '    kl.retry(ExecutionRouter(k), force=True, page=lambda m, sev="error": said.append(m))\n'
         '    answer.set()\n'
         '    first.join(20)\n'
         '    return [next((w for w in ("STILL ARMED", "now CANCELLED", "unintended trade") if w in m), m) for m in said], len(may_open()), kl.ids()\n'
         '\n'
         '\n'
         'def t_left_twice():\n'
         '    off, fired = side_by_side(False), side_by_side(True)\n'
         '    check("TC-STRK-0442 Zerodha answers slowly, and a second try begins while the first still waits: that the stop order is off, or that it has fired, is told once, by the try that gets there first",\n'
         '          off == (["STILL ARMED", "now CANCELLED"], 8, []) and fired == (["STILL ARMED", "unintended trade"], 0, []), (off, fired))\n'),
        ('               t_left_sells, t_left_buys, t_left_own, t_left_cleared, t_left_restart, t_left_account, t_left_reads, t_left_disk_full, t_left_exits, t_stop_fired,\n',
         '               t_left_sells, t_left_buys, t_left_own, t_left_cleared, t_left_restart, t_left_account, t_left_reads, t_left_disk_full, t_left_exits, t_stop_fired, t_left_booked, t_left_fired, t_left_twice,\n'),
    ],
    'scripts/checklist/items.py': [
        ('#                              ── OFF_REST_20261228 ── CL-31 (DEF-391)\n',
         '#                              ── OFF_REST_20261228 ── CL-31 (DEF-391)\n'
         '#                              ── OWN_STOP_20270102 ── CL-32 (DEF-468)\n'),
        ('\n'
         'ITEMS = [\n',
         '\n'
         '# ── CL-32 the exit order goes out before the message about it (DEF-468) ──\n'
         '# ── OWN_STOP_20270102 ── notify_critical() sends to Telegram in the same thread and waits up to 10 seconds for each channel: an exit order\n'
         '# that comes after it waits too. Read per function: what can still run after the message, until the function is left. On 2 Jan 2027 it reported\n'
         "# five places in the whole app, each of them true: Bollinger V1 and V2, Tomahawk, Scalp V1 twice (DEF-479), and the condors' message about a\n"
         '# wing above its cap, for which the orders of the entry wait. A message sent through a helper (_alert, _page) is not seen.\n'
         'SAY_NOW = re.compile(r"(?<!def )\\b(?:notify_critical|send_telegram_message)\\(")\n'
         'EXIT_CALLS = {"place_buy_exit", "place_market_sell", "place_exit", "drive_exit_order"}\n'
         '\n'
         '\n'
         'def _called(n):\n'
         '    """What it calls: functions of this file (name(…), self.name(…)), and the exit orders of any object."""\n'
         '    out = set()\n'
         '    for c in ast.walk(n):\n'
         '        if isinstance(c, ast.Call):\n'
         '            f = c.func\n'
         '            name = getattr(f, "attr", None) or getattr(f, "id", "")\n'
         '            if isinstance(f, ast.Name) or name in EXIT_CALLS or getattr(getattr(f, "value", None), "id", "") in ("self", "cls"):\n'
         '                out.add(name)\n'
         '    return out\n'
         '\n'
         '\n'
         'def _order_after(fn, line, orders):\n'
         '    """The line of an exit order that can still go out after `line` in this function: below it, in the next round of a loop around it, or in a\n'
         '    `finally`. None when there is none."""\n'
         '    way, block = [], fn                              # from the function inwards to the message\n'
         '    while block is not None:\n'
         '        here = None\n'
         '        for part in ("body", "orelse", "handlers", "finalbody"):\n'
         '            rows = getattr(block, part, None)\n'
         '            for i, st in enumerate(rows if isinstance(rows, list) else []):\n'
         '                if st.lineno <= line <= (st.end_lineno or st.lineno):\n'
         '                    here = st\n'
         '                    way.append((block, part, rows, i))\n'
         '        block = here\n'
         '    left = []                                        # how the rows are left: a return or raise, continue, break\n'
         '\n'
         '    def look(rows):\n'
         '        for st in rows:\n'
         '            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):\n'
         '                continue                             # (only defined here)\n'
         '            if _called(st) & orders:\n'
         '                return st.lineno\n'
         '            if isinstance(st, (ast.Return, ast.Raise, ast.Continue, ast.Break)):\n'
         '                left.append(type(st))\n'
         '                return None\n'
         '        return None\n'
         '    for block, part, rows, i in reversed(way):\n'
         '        at = None\n'
         '        if not left and part != "handlers":\n'
         '            at = look(rows[i + 1:]) or (look(block.orelse) if part == "body" and isinstance(block, ast.Try) and not left else None)\n'
         '        if at is None and isinstance(block, ast.Try) and part != "finalbody":\n'
         '            at = look(block.finalbody)\n'
         '        if at is None and part == "body" and isinstance(block, (ast.For, ast.AsyncFor, ast.While)):\n'
         '            if not left or left[0] is ast.Continue:\n'
         '                del left[:]\n'
         '                at = look([block.test] if isinstance(block, ast.While) else []) or look(rows)\n'
         '            if left and left[0] in (ast.Continue, ast.Break):\n'
         '                del left[:]\n'
         '        if at is not None:\n'
         '            return at\n'
         '    return None\n'
         '\n'
         '\n'
         'def said_before_exit(src, lines):\n'
         '    """Of `lines` (added line numbers that send a message), those after which the same function can still place an exit order, itself or\n'
         '    through functions of the same file that lead to one: [(line, function, line of that order)]."""\n'
         '    tree = ast.parse(src)\n'
         '    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]\n'
         '    calls, orders, n = [(fn.name, _called(fn)) for fn in funcs], set(EXIT_CALLS), 0\n'
         '    while n != len(orders):\n'
         '        n = len(orders)\n'
         '        orders |= {name for name, c in calls if c & orders}\n'
         '    later = {c.lineno for lam in ast.walk(tree) if isinstance(lam, ast.Lambda) for c in ast.walk(lam) if isinstance(c, ast.Call)}\n'
         '    out = []\n'
         '    for line in lines:\n'
         '        inner = [fn for fn in funcs if fn.lineno <= line <= (fn.end_lineno or fn.lineno)]\n'
         '        if inner and line not in later:              # (a lambda is run later, by somebody else)\n'
         '            fn = max(inner, key=lambda x: x.lineno)\n'
         '            at = _order_after(fn, line, orders)\n'
         '            if at is not None:\n'
         '                out.append((line, fn.name, at))\n'
         '    return out\n'
         '\n'
         '\n'
         'def cl32(ctx):\n'
         '    fs = []\n'
         '    for f in ctx.files:\n'
         '        if f.status == "D" or not (f.path.startswith(EXEC_DIRS) and f.path.endswith(".py")) or is_test(f.path):\n'
         '            continue\n'
         '        lines = [n for n, t in f.added if SAY_NOW.search(t) and not t.strip().startswith("#")]\n'
         '        if lines:\n'
         '            fs.append((f, lines))\n'
         '    if not fs:\n'
         '        return False, [], ""\n'
         '    out = []\n'
         '    for f, lines in fs:\n'
         '        try:\n'
         '            bad = said_before_exit(f.new_text(), lines)\n'
         '        except (SyntaxError, ValueError):            # (no Python that can be read)\n'
         '            continue\n'
         '        for n, name, at in bad:\n'
         '            out.append(f"{f.path}:{n} ({name}): this message goes out before the exit order at line {at}, and the order "\n'
         '                       f"waits for Telegram, up to 10 seconds for each channel (DEF-468). Collect it and send it when the "\n'
         '                       f"exit is through: no_answer.page(notify_critical, [...])")\n'
         '    return True, out, f"{len(fs)} file(s) scanned"\n'
         '\n'
         '\n'
         'ITEMS = [\n'),
        ('                   "LIVE strategies waited for the warm-up of strategies nobody used)"),\n',
         '                   "LIVE strategies waited for the warm-up of strategies nobody used)"),\n'
         '    dict(id="CL-32", kind="auto", title="The exit order goes out before the message about it", fn=cl32,\n'
         '         trigger="an added line in backend/app engine, risk, trading or jobs (not tests) calls notify_critical( or "\n'
         '                 "send_telegram_message(",\n'
         '         check="no exit order (place_buy_exit / place_market_sell / place_exit / drive_exit_order, or a function of the same "\n'
         '               "file that leads to one) can still go out after it in the same function: below it, in the next round of a loop, "\n'
         '               "in a finally; the message is collected and sent after the exit, on its own thread (no_answer.page)",\n'
         '         incidents="DEF-468 (2 Jan 2027: a forced exit of Icarus, Icefield or Timberwolf whose stop order could not be taken "\n'
         '                   "off first told the user so, and the exit order waited for Telegram; with Telegram hanging 20 seconds the "\n'
         '                   "condor\'s second short waited a minute)"),\n'),
    ],
    'scripts/test_reliability_checklist.py': [
        ('#                                     ── OFF_REST_20261228 ── (DEF-391) TC-GATE-0111…0112 (CL-31); 0038/0040 count 31 items\n',
         '#                                     ── OFF_REST_20261228 ── (DEF-391) TC-GATE-0111…0112 (CL-31)\n'
         '#                                     ── OWN_STOP_20270102 ── (DEF-468) TC-GATE-0113…0114 (CL-32); 0038/0040 count 32 items\n'),
        ('chk("TC-GATE-0038", "--list shows 31 items, each with trigger, check and incidents",\n'
         '    "31 items" in out and out.count("incidents:") == 31 and out.count("trigger:") == 31, out[:300])\n',
         'chk("TC-GATE-0038", "--list shows 32 items, each with trigger, check and incidents",\n'
         '    "32 items" in out and out.count("incidents:") == 32 and out.count("trigger:") == 32, out[:300])\n'),
        ('\n'
         '# ── items.py itself ──────────────────────────────────────────────────\n',
         '\n'
         '# ── OWN_STOP_20270102 ── CL-32: the exit order goes out before the message about it (DEF-468) ──\n'
         'd = repo()\n'
         'SAY = "        try:\\n            notify_critical({\'message\': \'delete it\'})\\n        except Exception:\\n            pass\\n"\n'
         'CONDOR = ("def _flatten(ex, leg, force):\\n    if not ex.cancel(leg):\\n        if not force:\\n            return \'DEFER\'\\n" + SAY\n'
         '          + "    return BT.drive_exit_order(place=lambda: ex.place_buy_exit(leg))\\n")\n'
         'WOLF = ("class M:\\n    def _exit(self, g):\\n        if g.stuck:\\n            for a in (1, 2):\\n                send_telegram_message(\'delete it\')\\n"\n'
         '        "        if self._sell_leg(g):\\n            return 1\\n\\n    def _sell_leg(self, g):\\n        return self.ex.place_exit(g)\\n")\n'
         'DEEP = ("class M:\\n    def _now(self, leg):\\n        return self.ex.place_exit(leg)\\n\\n    def _live(self, leg):\\n        return self._now(leg)\\n\\n"\n'
         '        "    def close(self, leg):\\n" + SAY + "        return self._live(leg)\\n\\n"\n'
         '        "    def all(self, legs):\\n        for leg in legs:\\n            if self.stuck(leg):\\n                notify_critical({\'message\': \'delete it\'})\\n                continue\\n"\n'
         '        "            self._live(leg)\\n\\n"\n'
         '        "    def last(self, leg):\\n        try:\\n            notify_critical({\'message\': \'delete it\'})\\n            return 1\\n        finally:\\n            self._live(leg)\\n")\n'
         'got = [one(d, p, t) for p, t in (("backend/app/engine/nova/nova_manager.py", CONDOR), ("backend/app/trading/nova_exit.py", WOLF),\n'
         '                                 ("backend/app/engine/nova/nova_deep.py", DEEP))]\n'
         'outs = [o for _, o, _ in got]\n'
         'chk("TC-GATE-0113", "CL-32: a message before an exit order of the same function fails, naming the order\'s line and DEF-468: the order stands below it, in a "\n'
         '    "function of the same file (also through several), in the next round of a loop, or in a finally",\n'
         '    [status_of(f, "CL-32") for _, _, f in got] == ["fail"] * 3\n'
         '    and "nova_manager.py:6 (_flatten)" in outs[0] and "exit order at line 9" in outs[0] and "DEF-468" in outs[0]\n'
         '    and "nova_exit.py:5 (_exit)" in outs[1] and "exit order at line 6" in outs[1]\n'
         '    and all(x in outs[2] for x in ("nova_deep.py:10 (close)", "order at line 13", "nova_deep.py:18 (all)", "order at line 20", "nova_deep.py:24 (last)", "order at line 27")),\n'
         '    [(f, o[-900:]) for _, o, f in got])\n'
         'AFTER = ("def _flatten(ex, leg):\\n    say = []\\n    if not ex.cancel(leg):\\n        say.append({\'message\': \'delete it\'})\\n"\n'
         '         "    try:\\n        return ex.place_buy_exit(leg)\\n    finally:\\n        NA.page(notify_critical, say)\\n")\n'
         'OTHERS = ("def leave(ex, leg):\\n    if leg.gone:\\n        notify_critical({\'message\': \'gone\'})\\n        return None\\n    for _ in range(3):\\n"\n'
         '          "        if ex.busy:\\n            notify_critical({\'message\': \'busy\'})\\n            break\\n    else:\\n        return ex.place_exit(leg)\\n"\n'
         '          "    notify_critical({\'message\': \'not sold\'})\\n\\n\\n"\n'
         '          "def aside(ex, leg, con):\\n    Thread(target=lambda: notify_critical({\'message\': \'x\'})).start()\\n    return ex.place_exit(leg)\\n\\n\\n"\n'
         '          "def close(ex, leg):\\n    return ex.place_exit(leg)\\n\\n\\n"\n'
         '          "def report(con):\\n    notify_critical({\'message\': \'x\'})\\n\\n    def again():\\n        return close(1, 2)\\n    con.close()\\n    return again\\n")\n'
         'got = [one(d, p, t) for p, t in (("backend/app/engine/nova/nova_after.py", AFTER), ("backend/app/engine/nova/nova_others.py", OTHERS),\n'
         '                                 ("backend/app/engine/nova/test_nova_exit.py", CONDOR), ("backend/app/api/nova_api.py", CONDOR))]\n'
         'chk("TC-GATE-0114", "CL-32: a message that is collected and sent after the exit does not trigger it; one that a return or a break parts from the "\n'
         '    "order, that stands below it or is sent by a thread passes, and so does one above another object\'s close() or above a function that is only defined; "\n'
         '    "a test and code that trades nothing are not looked at",\n'
         '    [status_of(f, "CL-32") for _, _, f in got] == [None, "pass", None, None], [(f, o[-500:]) for _, o, f in got])\n'
         'shutil.rmtree(d, ignore_errors=True)\n'
         '\n'
         '# ── items.py itself ──────────────────────────────────────────────────\n'),
        ('chk("TC-GATE-0040", "items: unique ids CL-01…CL-31, kind auto|ack, every item names its incidents",\n'
         '    ids == [f"CL-{n:02d}" for n in range(1, 32)] and all(i["kind"] in ("auto", "ack") and i["incidents"]\n',
         'chk("TC-GATE-0040", "items: unique ids CL-01…CL-32, kind auto|ack, every item names its incidents",\n'
         '    ids == [f"CL-{n:02d}" for n in range(1, 33)] and all(i["kind"] in ("auto", "ack") and i["incidents"]\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/test_own_stop.py': ('090bb2099b4ad390', False,
    ('c-qx{>vG#hmhgW)MK4lc1x#R=q%OAT;nvDA?YJz<ilxNfRa7XD1SLcyz!0Emu1i(>5Z^O=54KP8olD<vBPqu_Gn<-`C7{ul)2Gk<oc>M>!_i%oj30;d`Qs?LiIeDY9%Xruu96_j)44xi?|rxTo%rwn`(N-s@$SP}aB=zWJm|K&PuiV!SG{mAUpzWE'
     '+;54~*S`%s5hi2tAJHNm--h330y}z?F2>P9WYOYNJc>k|i7|}P6Cu1^gn4wc7NcpJMHxJS2jfT#*J6?`Mv*7tocj>mhx_XCvITP*g-Md;Vi<`$ghhySGNFO9JX}LJi&->&Ci2@zEMZg}F;Ays_#wv8G|FKPxrh_-Ce9-tdK2Qs;N_!(qbEXK!Z+b)'
     'lrEE8+$_VzSlmVPT%^f#P5r&Q{CV(R%{zuEr%QM{fp;PNJI~`Z@x|*=xL9T${2NW;2nNQfUB<Ivv{<Fn3ABrnXpH^E3jv@IN%T4ArPFNmf6!tPF-UQ6T!RISRl0-+x8bLV;Wvh5!Qi<_(v_ekWC%urA&#P<ou_G!I;3&oaePPHLa?*}@{|EGi?S@d'
     '0l*A#wE(+S1mMBnhY<`AQD4z#ctI2M#OgL4-HKHR@Ey|>E&=Q}i*P2~<s7%6(*|@HrOB9Q7=_S$bPJmrO<Q`sMObiqk=>??-0nIz6U=xgA~A^<8Gzyp;Gm~AN}(0MF%VTNyA28XZWmEF#!e*25Ecl4_k)vDfy2XivoL`#7SshF8;`o8Hr6JqA?P`8'
     '*fd<j&orUuFQ-wI!wE@~h!F8nb{o!NO$z&5Y;+q<=g|V!1v809d_dz7oX_RxPMuO3%6=KnqJVc5-nMu{FMoP;aryquqxSyOqyPS||JU9>KJY~QpnFVMCKm_Oft_7IkGW_c_c~8;X^V7ub4w5b=uG9Bi+vt+JJ{zz_YnI$I1*yANN3zJVy5cvNWjYC'
     'DZXGJaA$z}c$5g}1r&!(xe4Qh_X`gEZJgYQTWFIB#3SkerdyiKew!w<zfY3^91fH6(E&7o0bRoK<AYWYIv=LvHJwZtG+Fadabh2AGkFnxiV|p0g6#1jLl%a_wS?n8mRUZ-voc(+c@c^vAZcWTX2_R&I;JJG+rmPr(lXl&^Y%XPpoL-{AF59g?4&vL'
     'xRARjnj@x9<1E*BUIcl0lmi;2b41wkgnm9Hz&;V?aLHq(_f?*&o`qXL56x1Z6^|`WOOZpIL}?D4CyZTf8vTgJ9Y)hBZxEo@d@gPxSPKynCIXq&KM*_*@yF2d`7NBgXXYS^w`mgR0JU;AGx%nN=>C2QEKAG*Gty*VWTQnq&$GviB{0h+9N!EN;w~&T'
     'p3RYh0Z?+FzSDT9p71~Lz+VEIsi)aGQ@=8KLbOv4;#s7BU(cg#kB;3u%x|F^*`YXxKlk>aA0J=%aRMwccLA1w8ZN$cgJ2R*qabMca4OR2r^szV+XW)-W8uUjr`6ii<5Vb+0NVLR?DF4tum^vJJux@{=|Q*|f|^hl`5a9<Yw;2QfIb7zk4I`DFsh^%'
     'FyiaMZsXMS2mcGE@uw&lA@7o%zY2ajeRnZ<;fYi0w|D1*v!?!F2Pg53`d*UlU>GO3MH$ZV<oUxU2t)-sSY~>`2|NzyG4=O+aC-Wn4nIeuB~dQfVUh-6lC6+?W#a7Qp%9$OGonx-q`kj9Ie*a3oBj~b^<rn?;x5XA+jP00#lHP{*Z%e{J@Fj=|N5u5'
     'qA%X~@ar4@IsJr3doMk40<@<K?=F4#<I=}J{g?h_ckkuN>(dK<fxqpIZllqiC;nW<5s<SBPn>(=7kV$>T>A3erGJ4x&hf`DdmlaVkq3a^Ui#U3=5`OBw&9RD=L4s;+u<llWWeJRB<ThAJOY>lVd}KoJ<&ZpIBbib2E<rsIB^aF_z;eh__w3>-Um;7'
     ';7NVJNqq=j{}h}L#6$l3jyOcVN}*Sf0&)RjT(<ZA*HakhZ1C|CdjH~_cAOr<$~o=AFX#BnKK$|le>uQky7!)H_E9za*sW`~_tU$x7w_KVmbk71^Zl*sz-tz$9S{xq;Q>EnR!Y=qZyZekc)2@i_4aV)izr_%67ePLi9d-Q0{{6F`NhP)L$M#)`ta{8'
     'b6X;wh(GUTAGp9uCow21xT(W*$`Um&bM6bM$!NJiQW@NUpfm@{i9Og|!<RX*VA1bOf}(~ZHN~BH;)k1foE3)*r&CwX^d`@<tDEa92fG0%Tw_m8ILd*9IW!#-RHzT=Su1P?Z?rfkU;WemkH9iZ7bsh~Sv>ZLVfW8c6tY>@pg$z69LE8+Jr36_T=vAv'
     'MGSx8G2wNCP9rrVqfwHuT+k{}A0_DkRRmHcT^tsLmzd=9mM<RtD+}b3%*#_IMT8bigeEj0`jdj-mBesba0xAXantd{O_$!{xIsF>ea9ow^2*P;4uA8;M>QFr5fE-Vh)g8F;Qqs>BASAbL-3#vh%&i^lk-I+=_zQ+qi7l+5^*c&gdxc=#Q*qj9Es=2'
     '4Z{ot1-n<dGePzzXvPstc+$eTv<arQXF+4WVXxFxK*tQ$KJh`2%3C(->uCTo|C<q$eEF-?zX(;BrQ^hB={V{;Xn}AHa%j~}iVadbl*obGB&<CJw3#pB5lC{l+i`B8N|fiw)73Tu9{^<)&Rkzo6OUIP(9>YPNI%6W#S%*3i;Om6u~-MFytpqz*f?G@'
     'FepEmhWY3=K>3H^tYr28(8pgU(>S?vXK|Jx?9;pc<zgAN6n%Cz&XX$ijOBck=fq74JY=|*Yo5)Qd4w!v41M$902Wxn>jALIfrKOs@3AcDUjSpCMrWW*X7g|qxgZ$_@NF32iu==WHXH*723W)yKS$|wtzY0Q>0RAp?5o&Kt7X6y<~a!9C1|?zXKNe3'
     'axJwIwfZ?(EZ6`-<`lW~&+~WzIvG-gIco6f9cq4k-dL9#jV1`6aXiXh+^1<8jsv|nEdEtD%wt1NpoOo1a1(!cyhj1b?R|$RGB7e$69ZH|gYg0g!F-hW+dKo1vWFQl*(6;BptJ#-R3Mx9@C*n>22x^no94kPiteUs2Aggteh7iV{BXDG30E!ps&kDD'
     '`7<=?`0aa`vNK%9)3Jm&kc@GRSdy7u7U>EY=ro@LKXr>hYk7NxJ#gyaWO@Rc*h9#A^$h`TrM50L<}(8yNfo68-|{yMZuwDZek)+S!L$fWW--nRh*1=T%W<3s)6|;v%(DPF0aUp0L4pNc&qXb2)@t2L5*AJg>2Wu4-#}*sTnB_+xUWHG0{lgWogl-e'
     'y#>kW?aw}ZAjvg;Cl3OQ0T53S1+T72y7f!b<A&IuCqC&emF!{YduGo7nlf%x#;qL#C9w)75e4#ixT^}#uH^!fHhesd68Fw$KFj062{2PzlYJD<tA{wjAA;I5omy?|6(WGE3v6EGgBB|Hji9b%v^;1Zcb+z~nAdsPWJcTr0VGyv4GBRiU0L!74xso5'
     'T3-6Kj8j68<Uf#LMt6QLe(Z}*x2<5CuIN+v7nJt-6bUq{PW@w;Xq*74@1ymOZA^X1(N{6ZEJdE#LRHIE@V7w9Y#(0u0f04{&GUfP$?XdKx@P{kQnI&9#}bfP9?dfncFD8`#01#c2xfVRbfn)w;|^MN`^+F3fld6JI%69nOMab0v?>$)d#H6yKsMGE'
     '=5QXOf}UB{B46+<dT51^ttP-8xjQsq!*<@%2`3Xp(t6modg5-1LP4IUcMV&tWCoDTfE7-m`PKCfyA%|+i8LEJ7-4b~xdc-LsQ6KU40TvKBNNgEVB~~hK_J*GGf|KbGx10qioYRJ|E(`-+E8zbPwEF7&=Mx(c8=g@CLTW)N9`8>qp`L0^8e5~iM|>A'
     'Sstr=I1UT%@1`hMWx03+ZyuuXk^n*W(ODE`%Y`&dcMml_NdvwmQqe4m^UIO=A*1*4M+s2Y;X+jQ7-HoGBJwCMWAy}ElUINNCo?8#ZkVQ1?itXK>~ooNRalRZAcklIb6drpVDIr1)_hXMfl`-$q#!tTt(n2B*rC!dHGMeski<vPe8PHE4-=415tXIc'
     'z&aP6(YY*zvh_^dX{lW|#-rRfq~5H6j6Uwfv7INt(_zqi08>S|G;R(ApVAQP+#2YoWc|Nqlyd-k7EPyF#We>AM;2*V037ZNl~vYeuxr$$us_7iVT4UYs&$<io476G4U8HIr?i(&ev4ijsUIztQ_JaytT98c>gsk4(kj9VUr9R&>ULxZA`cDOU+~eF'
     'k3I3|7c`3TzaM%6f5KnC+*4C+`;Z!^Q6V)!^y4vFP@uOfZggFmHT5%{x+r2?%?K%GY?Z+|113AuXp$QbEgad~6cjuM8_n2Xyq=jq$c!?(rXf3wV{4H6=&|cw;9SuHbxsp*;jaJ;CgWP4We|8ghpR`OZtvPUVRxhn&Oc*korAXDZatJRm0iFgIhu0O'
     '*?;0cIc$~KH%%=Ay<l$7p_XPAj0Y)b!JyQU0+-}A@oCw|8&!AcEeaQI-N@Ef!eK|zfu6G9p0bw;Bmidkb5QF0M%d1xPkkp^EYgM3QzJ=IIBRV@pikrh?FrxawL^+Ddz2pGi>$_(PJVM4g`gabh%~8fPhxl01o)XbN+jrqIUlnHC`5~*q~Xb<%Wi9A'
     '?ZzFi1~-RIg)3AKC{9;m@e-(64v@eQ0#r4fl7drvHminEMpfHVnTdbti;Me*9pK$8TCJM1i|1C_fB4AZL#MJjKGN9is(sA|wNrRjwker2NPV~V_AHJN6j*|`CX<PcX1{0f%0{cF#&<XZqVs*3rrV(>y<%H7#DGjzqU#(tKn99T`k4&@E^Mk{O=a3k'
     '#tF8^pLY5mx6;w;ssXOrR)g%T*=&imYT@7A2dPf!+;4nf_LJ7;<9sZSb0M&ZB2|heT#5j~U;z-@G5SKvl~SzNkqA9evJXivt&E~7>_Ht!<%$U@%B9LANg8BNJ4^&LSNKH&qH-*2SSRkB3T~+1HuchCm~{`k_3UWl?v{+z@+>^Wmb|-(xZzYC4=FgK'
     '1UXNF-t4Zn%u8YEpjX(P!nxUSTKJ$?5GvA!Drr!*cx|+Co#4&u)6?MW-3RnR@gJa*zHls6OIdu-2ML;^%^{y(`lo{zuLkecQ}IB594nrZMKcsgSs_ma5FM$UjN|OCWMiN|FMVl0S7NR-TqElD$qH7#Q^#!`Xc3dRxxn}<K5)Y*2N5H&L|<0KYuGFw'
     'q`L(9A5uozL^$5&z!e;zbm}lDt#Fnm6ceCT1ZGE#d#*X)HtF&~l(89Mw4+K2GidS%dP-ll<iGu6kpBvnp84mii)-ld_=(?eV2(Q*I1rMvm#^OsUf8tk$fJP0Fw?<080;iaGJb?-pY#c<Pb(U*#F3sUcJ+N`Gdr_&$jK_K4lt^;d6rYNQ}$}Y;5UGr'
     '(b(Ctt2W>3_CFH&D|KBw=w{=72%1iL72I9hVYHI&1UO>n;T#1u73>ryC>=M_Bo)8L0d%xkHkra8fs^yWd#BaN9xi>*V&ucC3Z|;J+eMx3F0lyTS-KJ}dPXt1Ce)J%&TWX!v05jV8mh^6wTolSG9Sx*wQa~Ug0^q#IT47Bi>8g-2f``0k?@+dcjV`Z'
     'Ss36vK4$6^W4PmFiRwMYhOS_O()NeJq|-2-$%sXY4FsW@gnJ@+94&}q%UEwcA5o;8FwcS%LOKe}g(ILB>5{yTg+oJ>j+b1;271KYH@ykeq+y}1gDeVU@2d`-u8V^3TxiZxG!J3$$tyS8=@fA^S6`ewSK(v<D@OFT@)S4O^4vHlXRijQ@6HAeX(aKO'
     '=mPi84sYi_2Jhd!`1!=CdK1Xlx|tQ!yBO+bMeArlrvsZVAl;n-Eu{eSljJ6vig&QDWQ*--wmD8&wIuvP8p1)+D%`gkqZ(&Ko8w$cyA|$8?o5nr#7JkD#bU;>^(rE{h7!q`@o|bO&s~|R8lh<WE@yW!=(fS?cCGB&fF|tT#8<Ag-BVlgWFhSf=(i!-'
     'ADX>d7|i99H<TJ`3RCsh)cNMBo;f9VnJz7qTNfRBECbUqC58P9G`JV;qoczX<0IRPkbj@I7#%0h7w8=0dV*ii-hf<qcF&tm+ABdnO!!QgbO+i6nZbZ2(mGrQP6IF^V19;kd@(pZb=ZCQS<k@}6nWOVu1D+b(1jsN8&iw%7$=Sx%9M>LXq*XcUL(JP'
     'TqJatK^wQSXgnq{2MKGeH+dWgg;t?cq^I~VMk^<gVzx9<)Y~|QMN-{Ws-leb<Vs4}I7I6u0TrN%Z0K72AP$&BAT|*`S_i^~w&V$H6{4z)(@A@r{#Qg*<pD*nGim(GX7t?+mMZIqB}PvCQ6y3BK9V;XY7Oe*o*o>hJp{=Bw#cn<WU*aV+K;Q=iRS1z'
     ';cynv*l9FVpz}!%y~#Xr(Cuhzqc-1h=gP8BQh#LDk<w$I5H8!9C}DP&`IK}b#e*!0BvM1OHK{~5MB;ZcQG634#Dh%>JDG;0+@)kZ$^mIG9GS<QDbg3R{gosG*PHgJtM{mAK9XLP32CBoioSS`+eWa20hEf%nNLhoEKeXOgcMCi$*yW_!)|DObst@?'
     'v`U|drHhuIzo9piMk>ANm)bTMgc!;@Y}0Px{83Cao^z`(`$4h3wUKvjqFl_;6N}O^C5nL59%aZ$^eo_@5m~<@i8({Iq_Z9T0S3V1<gczPXh)8PJzIz=zckF=iiDz(l$?NG9mGL;XqlpMQa*ZE(5vZ5G_?l+$=Y&Cm1qbBGgt}@hjWpmKTaqFOrr6c'
     'EMBwlv&$~uRskxgBDt+?D-5Nzr{M(bS5AOyCFQkfAhKj;OB6|I|A?ncD=L``aAk_LNZQ2iC(beSs14^d;rEuANV+9eNTqgo@<AzwQD7cpLauX5r?St}gH92FoQK8jB|hI_ok?xO-$bYFw`-4!+%Sol@`IhNhRqZ%3Ktm1Yp{ibVIJ*+OtOE35iEIX'
     '{t`c8_=8tzeJtC7bm|qx5Rc^8DkyDSH`tN-yuI=Bsw{Yb%SC1rCUi_Ai6&VgAC#koV6(}*%sE&V?r8de$l_Y=Ga8Rxdq&!719rBanZFMaTR}C#W{#)e*%xd=kdc3$XtNF|Az)q;b)=6xe!0;o-u<66ipxVH6(k)oLCVp<H#uJ<&sz_WMApXXUQ&yG'
     'h3LtF6xF+1wa`e=5syW?CNNJ6&V~usThq}P<jTHV8`(+$mJK|<s=^ePYyqhOISDgroC?~lYY`@<T+e7>E5*81Tn{NMNvg7fQ7<VVFqt~jq8+=}Ow&wC?RKJOfDb6k{_(5pmdbEv(>ujmG}FB>S-Z{(4Fr6~VzjAJs6#PM0uO>3j;Vm!ON#ZV2z?aR'
     'a7a-NoY|0~n)>BlD-;;7#-5UQFJC&ww%Pj&xKVH%ib;QBoQE=0kfP*_118O{@Cge0dJ$Erw%}7kc2{txDKCx+V}hlO!)TT!xG2Pn#oDoqul4A7a8&j{njj&qF(9I4fEDod*fuNy06m-+D4Jw&?&)l-I<Jc4bhri_Lvng$-(TA@ZN>94R6=jr6Y7f#'
     'BN7nFwnGyfvS-QUT~g_YK;t^e0m|5c;p>PCJxzX*xXE8Nc56)O8I-TKx~D!18abyQ8|L#*u9Hh`9H*?+T2d@10lhEmv^SONc6sqiKDvB+B7ggBa2fp8!QTdNf0DmFe~!P%lZoT3Zc{f~&-xeE@sojfSMJKAh%&Y*t?<m6c}UZMJju_0{ddQhpyCP9'
     '6ywSyyOB$_G}Y(z-nR_YE0_dmv&#m7`DbW-#~!p|9B3uv$}2pZe{MBcFXFs8ysAu{o>0v3f>f(!Iefoeuol#N@feqteE=jMlsjvTZy1ujmgzkSTMP=tP8x!RuxHF@_r*zr7+z~_mSiNP@*i~pN{A6jlp|{*{<e}9i}La~6p<;}LnEnllvH_5#L{D?'
     'YKush1tECksFg$vpkgfJ1GES$vhji<p|*ubH9MQT*E;yA7_^ANN))wN8v!-5oHr^)u_31FD`O!q%&!h|B%)A`J>Hgx$2u0PW3bdD0rIFRLND6UQYIu91&Sw$4lD@WS*C43VT@jbn~5arTQZ>|4YUnN>mubS_o(d!sPwL2*FgF550xfXAQ7Fz-oX=='
     '30WB+PR>EWg)wBgkji9s9KXBoA6F;v9Ub3}iuj<zIu6%`&Zl8cAl_+M7_QJ{gR5>;cGRuNO~?GF&P}Hw0k2kcNXwI|Nd9%R^lB$%q0=Vn+p!}<m0Pyxqj+Hb7mOR!Mlj@i93vrJAUIfEtSQU!5gHI}Dn%g_AUKgbS(m30C(@6?bMOj#?N#Y8$^O=Y'
     '6787Lo<^jQptQqj;uF$0_^JKLNJj{H=;U_+`|ydD4_FtmHWNN{<@Tc-0`dYS>+2_cim#=nmAbM<!r>FDk?_;NY0*G5WJ8!YdA-ozXk1_<TA=uVB*V}w6eY`m#D|srb0~@%q2QS<r8#(JahMIX-o@rq$t@^L30*7r(Uw6D+9;RcRGu8xx4?)X6)0KJ'
     'G4{Jwi1Q!I8Ky>sR(^94`+8bn=IUxn>OgcP3*K~UM<h!>%_y3xh#(G^K9kz?iee~{r|U=}m9=2Go#Tv9&I*j3Bg|Lqt|<Gxi#mp-*LV%_MVfct?HE|JDUzs$;Wx4Ry=}}_^YpV+iYfs2<uupIc$KMdVX`$L&2<sYRb;FQ*WVPJ>q-S1rDenx_zP2l'
     'T?7Zo(f2KdkXaa$#j1AYYH<yyyT40Fufax3WJc!=%gRzj<Z@SRfR0sog+gKO9V^sLCcT=<fKsy6G=$4VSpqMgfvFwuRv+74!d*NHcH|tpN?;bnxVhR0@Nb3IIxxIRj6L6q+8g7O$!ZkF<E>%**oZ@o2*vA`^>xyvG2UMK6RhWDwCFs(S;U$2#Mq~z'
     'M(5)?GlT`5<3rpGO5T9USj8MWpvFm*Lj#Hm0OR5svhpJZ`f*$g$GFs`y6ec6x|gM}DB4c!m6T&N>AGJW1d`JeSM-vS#q+G+l`pet@F|?a>!bEP9mFfD8IvXwb%-OgsP+ZUvT>>FQLcD^>+Ab+DAs}XVbydTD@gV2aAR%HuspzMb*hQstE0gCSX=O1'
     '{Q{WE|90t@`}*vrqjte>hSU<XyyYHM6IU7o8MFo9nO(roSO@InR8_X6oDs#t`jqozc>;nE9Zb&K%eNL_YONVxX~|G!oS0bl2(cBzwkr~vpeI0ZYc<3Lw!&Ag&YVzAzEw_+3K(?5fLxfi8nB?iPMMu_1OHsKyt1wUxEh$O=Yx_lNR7k`YXbS;-3zBx'
     'vK85j>omtyH5^zxIUMkYx;85N=2Yp~)Rv2ale&y#7S>I<UevW$hQ?KT<-l@4oXyv8oN<s82T_F<s8Z0CgM=4Tys2=NW5s~-yCh?R5TGAPQU#RU8RfXJZlA`YUW0fHjbIc|%CIh-dWh4mp8?I+$rdAr&aw0A^3rJ#1P-1m;_Cu}wu+eP0!Fsj#(m3m'
     '@ygU!)!ePE_*6~6wd2>>Ttk8cN&b97a4<e4&~;+#3}#wJX0~T#0y@V<SwPv<lnh;{&5MEgzBoEW+g8r@Fm^bx7&DBfDGZ&b?1*Q?+pTITobo9M=In*gbLZ5j^iDb)R7^Vi0VF_(-n&PK#`(l}4G+;YPcHyg9s=yTRT3B^`si3YrTCc;b{xx7(w6kD'
     ';YaeYw<^WV%Joz^yv!=1D*nDke2fl@#sTVC$U>&5jLtvzJNr+8HW!LeG3HG;#ymq@B$1+8icA|57$K8%VFX4NTU8ClTT1xm432`X#yPAMDjD5i_tA7h#VZIW%uuRY#SIDX1!g!^VOoV4x_Eqjr36k2qdSKG{B|jU<q`>+>O|Je!^ZQ^WfyvsfdCDN'
     '94vu+qGXLc0WskQh)Q42LAujR{Td3%b;V>{yxj(mR3J?;B=DR%=&hqq3#*h45m=zEHb9g>3ZW)e5)~3OJ6KLB+pS4pWK4AH3k}r3+T@(p)qJz#<x1#Q{7?!D9{+NV5Py1rK`lohDD0B%!PWz^Ut+Eu#&UU90ZMcBOcBbbCVL#IJz!{oo0dg~3Wv4C'
     'jQY5V-Sfw-I&?-;F(qoV`uy~biSB6k?U>KPhB7Y9zlqVEc22AvsRKzhk>E(#A}Rbp>B6`TOh8#<Rc;=yh7M*8HW$w*#VKW($gCHH$DE90A)D4zVM{F?R0>v>QYLL%?zZ(E^6Zf0k-8k~36L*BQNRuC8U1h|m0alD8}_sHOo}fXxtkzUaAL7i&lNH('
     '8-ZrYB+^$rL%jcGV129ymZiK%c?}nhnU$r&7o^A4Wv(mp4ws+Xs69TADm5C1Na>hzNyCi;?x?a#g_XK=vzDsl6YxCxUz{ijhd}ZjRS*zEvcq*Sqsnz?hjQ?YPbTn}(>dt1+s?fm1ld?;sADP$ZPdxM-K>tPdex`hDy>y2+Ib;m^IK8FuOovG1krw{'
     '99fE?VHm2$Cuvi0j{@<O1eZ4X%7I59Ap9sgg@_ys6N;~T-Rr+nOgHw?Z-O3X*Ey33lQji)A4Y_qZXv=dH=#&|i=wBg+*6;FE+b*sB1a)C4<VyZbTuLS0s&MzRP0ZYrq<>j*hPo9tf{pCPu5LH#4UN{*$J|}9#Ji^l#4aNXr*dD76djB6D$a5sQ}j9'
     '8vo=8H=7iPi+86lJb^#Ep7<Gkn?SPBq}UfP{fpqYOI<(wu%mrrT)z9_=actXK^I%A(%h_iT7|+{H0!nxy@HQ~wO~^RN=dpJrY`Z^zQsLIcd@QBnNqeyLC5XUR5Ge}hrcO>nY!wgRht#MaqKe7HC2^MI!dXqvXZUKn#5KEk7}ED?JVIN4#4mFL~Lwj'
     '<A(h*R}SL8gVt%=gaUh4u~5RZo_K^CDR;F;yLt~C{zmh4Rezb`(<t<tVUh5o)uq+s!P%T8Z3-%5Dr9ZHO5w2(K`A_*R9Ea*6~Vzk)+cKosh?E&Fhd2Wv+n_8Q&kRts1!h65R7C1k%}{>R<!{%pohw}LyO@uTXSZcwl$VF+Y>yE!&c+AR|)R1O>SyS'
     'y=|3Tdn%ZTNoRbMgwy64Z+wKYM>xV?Bd8K|xs2Hs<n7jBZ?_hG>qXWn){tx*#u8(TW^1B+-TeoZJ=<3ItlK@P9C54QS<S`{WnHkXCBb^S`j-we14K)g7^UkqmGW}D5`N!Q^Z^7m!JXh;f^f|lHRPl5Tr%ypl8qj8EdS@u5nf;<p>1v6C}jHIP(BG@'
     '-YcGynt%fG3p?J9l)90apdE4-L@rq(?d!b$Hwhn1>)CKmvsc8PVcigX%pu1zr3vHUu~whTQISP!WuPxPd8w}-p)V7dd~x=%5TY!9>8fA$orf9H9>V-(99i&w@bcG-!HeKxFgU9yHqmEK%2IuC;!na6oOt(+f|*-hVPz#_9&*+@!Y%Z{{o+ZhD6x6!'
     'j~t~PG{uo~rSyW`upTxzv`j0~fdtcjmFI5&XHO~1#x@6H6F(e}-5az!V*nHyJgqg$1S}E|+~~7UDqw(X;5rSZndlb7<yz*073+4ZP!H|h#_d<d1Z05_8{qcy+9XWu%w!|64GmF?qO!;ftr}Aa6FY>IMsIQlmb1YtA)j^$UV;&NRAKXq+IjSOgjYXe'
     'aR-><ds7T1s`ds`va3!+t=0xeXg493c1fagnRFygi7^L!r|-p7vELLbT?$StrXk4`jN&yGR>8>`X!r2R3Z<2sRNeAtnK*#-v5n)=FC|3z#mv1^Tj1RSuZ2?qT@=@Vb266>k&|`<&e0F<6`Jg?OP^fX^;D%$*0<)X%)nKEcF-bWrQ!lG`sH~di^!${'
     '%He_Z>eWx!ZiucqHR}$FH>HmbQR1;IA++IoV3R)>03VD&xgUEpJIgeKDVF^r%6=@Ptjx-wYPcA%$Z?x0c=CoR7>5&O>JOdxK_9Rbo<ybN10-MJHV0ffh<=>kBcr(!8{ySN<mPbF8eS8JTvkc@v?LB~!kzngy>(ENRKy)KkUUuo0sFJ&KpaY+$gn~;'
     '@tzI0;9W71#><4NI~i(Qm1?*O8$~#9wyI1$l9CLAM;$eN!RdpqVia!qCRzIqMNbUySHQgaZJYrAdJdzYzxR1Mox=DaoBYPXSib>9)Us+}c4Z<WtLhbF*rLR`F|`ugYzcPye%)u5?Ll`eV~(-^t06&Uh{F%Dj@U#DWsxe4T)<r5Rnrc1QLa=(j-llh'
     'Gve3>jjy%&&Ja4YDY8zs^pY!Z$bF=6sqIr%sHvvBw}TY(5D6xmqer764ixJ#VH=VMoL9#V3k326QXp_BUHS+kjQqytmd&^d;e84tH+#!BBFOMaMif&;(5jlxcpb~THn}p8-N!6k%VZr?;uK;smaz6rw4wImVxk-}xrc(<iz@JQbO29soRD<;U3fy*'
     'y)(h>g$hVk8!N@lGEBVjaYE?F>En*l4bbq7TQeG!K9;Rp_P!9k!Hub?5}U41{fFrmdq1C?y}&{_g+f(21Xc`}xwD5iaRe8aC+{!Gc6omCY7kuhjI~f7pxjH6GDSm2&s@Rm+BYPth#F3rkojxMbj7!0qV9}EEK0Y-4U}d{A`b)AqqrBO3rx~zJX!2Q'
     'wUD7annbesCDvDh_%vA0d?E|PRExL~%GcdiZc1lRPzWu<SLV(vLMMZ&k!Dd1?iA&nAc<D2$w@1Vd0_eB0H;1DUP0)Ft~F<Ml+A)#Whi&k6Sw>!3*b7fGzT;QAtSYzHr?@posLVKd?uBoF$?$-U{3Yk3Boyy6|aid#Yw9!Ja#gUTb1hK)E{n<VrYmK'
     '^_Q3wioDdeC=O1>3yh9{;b*0RtDc<7_W-owchW|Spws>km~lK=2Wah$M|h#sWw-nc?LW8)4v|6h5ETAoU7h2**rQ9lAmBUZ)i~BOOF^r{6YdI@tn@U#<1EI@H(Q<@$t|jCdSy|f%*-GVurx<<BPp(wH4KyPJ5K4+O})=pm+uRFb}zobclSN<>he;2'
     'xxoi%B1`l&6DsiqdcRkRRfrJ72v0v+F>|WSaQ5zlFJ25z2bTi@#GSf-dvf;c$?568>pU!E4jIaK7;@PY@@@ikmFFFX0=j%`e;{g6T+G#HleL7c5I;X-IeSH1uFXX!7`8+VK^bSxPB4}wT;u_YwPvR#NssQ}*?xy>B1mg7NxX)-aa0<X|H077Xpx6;'
     'vTN#g(`}bud*kJ%@ab(;SJX)pea#Xo=9JAPSxUZYdrLK)G~{bTqG9_$*Q`f4bFl|$ft6{8wl&nm_Zdy$mhbzP;sH10dLv6IEfmX*Y0jl<i{M#9jwN;c+mJ3(9YwY}VvN?63nVzsvn`djTqgKwFmOSD3(D~`<k*~V2VKA9i+5y#9;LUHJ2>C5gDy5L'
     'b|CF$AL^fWTi2>k#AaFi0b+_wH)T7HDW{EvjrO(%_Z88)7Ew7qxQ4fLxV5w&p;7We)yi39CA1DCRipdOJrfWq&mAjoeabed#*J{PyKmRuF6RiJSuBg|lkALZMsDXBuqm`9%c0uq2&X{WI3lpR4CmLg53kQ&5Q)cJHY;g19gV^awZJAd=}^auR1iZZ'
     '`(|PV%&1oo>{$V#qwmSkY_!xB4=CL#sLGmf0fTUgRem)IrwCtF`+$vtnK4bQU;@f%!nnc}xm1_WbRVpD@!f}&xb;v5*zwpb=*GDrM^YenJcW>bg-Pg7z<br<70Km_nqUwRzQtend)KOV;aI=#UL$WLYXBh!Ps%+-Lh|!FP&htQI+<)L%egrx^EvWc'
     'st_42^K=%Hs5D&{8<zsri^xzL&4<W)^{7)jsYZlRte!sPdskS?lPQfbA5S;XzS4pePZUAESVVtBBklZu#!{v2#Rzkia`O*7ztwVFPbjv^a)cvR7jr(fFj71tjA>=xA#qDvU;dr^9#{haC6t%1-@hHa_}#J4ynK@mLP_o9%hQufr;L^c7txlATm+x)'
     'Z^6#$EQ)C7VHz0?&YY>1HHnA*_Z<~6s3cG$1MlgIXL-t(`T;a*7>c^W`l4m&o^g^83ThUmV*C_BsbUe8r?svg>dv@xypmF-NhWIejt4pgK-j{;Z-CL>u88c3(sY_Cdp)VgO`Y1inJ>sH$lK_7naawNh$!YsBL#L@z;;48M$jVpEfKyeQb4p?f?sv6'
     '>9Z>Xo(7ogOmT_!5%xDpV-J;`WSkRKg}%_@!7m#GtG_=EH4($7#hPz29FNe5B!09jV2IHzmnS97vo=kr#-h|Sw@fIcd8XL@7OHAl9(AgKLPv~!3a4B^lLLS12`eLAm99z>3MgQCq$Fl2B;8S}W1O=mQ!E$t0Hpg0I-9}iw({%bX&Ay}?y_$p|1)Z)'
     'L#&t{je|e)+S0{Tud|wS{jGRD*(}1Cy{h^;DCr7EiuNM@6r+4IK>J6@8?HZWC>+~9Dg%!7)i4ocPAT$#Ca3kcL{W2HfipKZ7_q=zgP(G4mOYT&kM@Dq%Dq%~chxq4wR88(*J@cidIkP7>Qg4`&c^XoD)8=Vz6b>WvOHW0=TK#&8myO;r>A#%XT1Ab'
     '@`(PaDgsqE{RuibBR)22LFU>9YehW{TQ@wiDCpsqDcsm*#2~5zuqn};3U%6I<Y_W{;MEab@#97uVes5A<<e>3I4KG`gMTd@;G0Q<)f7?X#rtHcOo80>O(<4lM&j-kv?{thwU`s$<EYYQRWX(VAJj#pF@scJEb+a`scv$uNij)E{0}xaP%f!;{tcf|'
     '^?7xG(kAPzTdK*7mFUr;+iH@NYPaDbuH-7bj|;_;rJ1tn{zWbXj}>9H#Zks?*OgZ0+Dscr>~*1}v3XLP3ZymjS2E|<6S7xTvDhknnxwKyv^z;!B@QLtFX_HEVqxgfNxsjy4=T9B-${5?c29Tw4Mf?01Uc@sw-ve89(K7`y@Iue)DO+YIlbJoY8;m?'
     'G{#ow!cDT3EVm?id5!S+ZD{kxb1R9m#keaZc$>FnBWu@8+2guW4Xjy*%^G~rm`k#3QgEYUSBgZ8TN{yC-RZzLfvuF?vc{_jbK{}@E?C#GtdLs3(@KoF6Hn%(QQAY+SgyK?S(*`y(4kw@f-RilO##GdX4W;l8c_tlY+3m-63zi#ozdv2Gcgk1!l(9E'
     'd}HJduenvF$$7@{6z27q!xpWm+q}>n-#XyJ;%}n7ud2x5R|<1Cd*1-3xVm~t8OePDs9nL;|09hPw_}xKHW#W;-i#k-!1w@ft*@kIio&Szv~Rj(rDlXuh;gUgE`>S76An4GiI#~K;Ods$YH$FlLB(igtU-`XqiF87F(`b4qp{O%ax|h-c^c^(Ud#nA'
     '7G2LQTR=q;S9M76TFy*hDvMR9hKEyOG?H78aTkVTM@6x;vlR*|gA%NZLYOF23YjV@K|F(k_8fC_4)(+t2`Je%B}*CnR1a2i28R4WZ3`LIU^lT}Tif?FvWc9lCvRkgJ~tKz@9f*<X-N~(8#PWz0&~17j+uBGqv~u&#0IIX)U+l$kirvo4NPdxBit^`'
     '?vlCm7u1Z-ffY&nea0MYtc<BugPY+mS`v<BkqIu9VzQM?lC4+kq}Q^PCoQ@geD<ZQlWP+vo89y8PG8iz$0@_FR!}n63)qqpCGL?0*ePi{58T`a#{<rDuRf9EE7V`ult*MpHCOn0`pPtUp<9K4ek*j_W&-XU;^{8C1}HaMO*>E1T0@u?v29;&qD@+h'
     'XdZ<*-~C}{em@hxJM1)leIYI`U!R@|bZq|a6#9*G)mOoN++^)7qGG|Kwpp!KDET#rSE6ksmX+vVr=}vW-CFLAU8uAMHf6`%uK4Z=OrtD%&7{DD(Ro-8vl7V1=b|pYPZHB{Pq^5v5~Dbm5eXGAUlsQ^Heq+>J?DC%>Ez*dWZegCvM0Wfe>2Fj-e~D?'
     '$jq~V@@e69w@tUHIad8G44A`xy_c%O`0r(L?i^COFP^WzV0GSNaW*=Mc5ur>K>_Bfm@p!Rl*{V4!8f;7?|h^R7=>d}A~8#AgwN1DJt`Zz8Q&Wf=d$wCcy>1GCL8pUT{Ms#34D$AQPez2I)N7MSg$Cn9bQ?}C}|m`-l}*@b-|j2_%Jut8LstW?txM@'
     'VDuf-6!S`=t`cof_14$!+Vu$vNN5Y&HG=h52_4rvOWC^@i6~>PEqk-n&2lWIl+MHa)-KK%<K69JOevR<QdmTh;;`_JLr>pA%@)z+(A>of#|+b50Gjh<j#bEwbzK^uN9lZRV*2ON2&)gz=IJ7z#zTLZ$5S7l253_YCa~85(2EemlwF4|x^u*j;v6Q-'
     'vj%*`L?wC<aQmR8Zo>d2WFDeUl3_g5V?kf=!0XKCC1zJRoR3-tW_Hf1)8TeJA#Cg751q&|qDno{f@)6%+}52HYK_da&M-v2R4jvukE{!QfIEkukk|^%^(ah_Z~sQASqD`m5mya>HDva^lj<T~sZL@IRU8N@kEle^=jx42x#O@Y95K@ehTc!2NC(bQ'
     '5{h`sE)}}(BNTjLimX*bP8N#TFabAoCkADB=<Of;=84N!GW*wch@1sLJ|D*k%EV0G{Q25ZxzA2Gj~{C@6Z}Ch_oOYu6Z2bAD{=cc8@uB_jgGJR+BA6|-{3c2+C}QGio}<F>$VwCrKO<$$`2+0eY!wL$_{tY+Df8fDS{@UBop~gmF*;YgFwK4<?St`'
     '^$>Xb;yKU-z}^u8g2OX8s>NeYf))?}*~z)S`UQW74u&b_I?9iM%J9cLZQZ(fi;jvWGCeecBuf5VMoR@1qEsHrU<_wJ0HG?!dSpRBnYR2Gi$!*z*_CF(*K}i%)dG`MvQfCu7jq`HeI_zir|8N+DAL7f6<5Xy6)aNHk?W{S%WU@rLXtffvLDko$!O^$'
     '089^1m~o}T)R%;mqP5JJfXt8nwWJzn&&*w45+`$Y*43#h93u955*diIVlCQ=X`RNmD=uvIcGnw8<B8G(i}tsTVQ`JPIQY;;yc%3YLH||tOE`_i4@(bhTO}H`uqfbB+tdNz!=@uZ;cG=U^fQT38_M?mCA)sHT5cw#9GVxZI+2C{?4rkQHuFT{WL**>'
     'Cu`R}pIJ#})A%k5Lfeh^kfK3D6EoLi1eLNs^Ph!v0r7&Pt))+4!&PD0re$d;1NsLJVCg=>Fw3lC1_K1hcE{53j}m%Ty^|5?1;3)pkaQ4(%Hp3moceSxtm|WR-W+=_JO=K6#`D5hHTN_$5nw=H#?0~y{bkkgXYW<vydtCWh#CMoAsGlzm@ku^vJ0(V'
     'C{~dqb-^QE=`wm<Fq^PbQ=+m6f|t`5Y^|P53r}Q?FZ_5x7g$?9P8`R+0?DLu@(48vHI;aj3Qo*#TlFunM--_QAX^(?)YS!rYv^u-YOs~`uHyD9Bl1SI^e>G&3e==-I~5lxQjY3|KHZi)p>1Kji?o8RG2#WI>$V76R*ABd$${EHRd@e3B%LFYHw4KP'
     '2$k?qv&p!Lo3{9>*O9gKtLY5zwquN3w9_W=9RHO5O!`$`BU$amep`!5SDjw>x`a=KG~R~TiLZ*E*dd1E0eH0=nK-rr8bBu-Mx6a7Zzr?j7R)7lvqoB>350DDsyj0eIlj9R(!#dLzyKXYzkO!_4AMQWqc(^-wRT|vR&apI=Op1S82+{G>9!4UO#}d`'
     '3zef@^nz{J0iIlof7ajI@@>@(SpF6b2NYotXabsH5KtUK5X{0j2?EDlDKMcrPHrB^vOYN%;S1WwcvHN*CfY09NZ=J5a$d2Zn^(vn_9~GIUe%lDNoCzasQCh`;ZGb{r{c>b@zp}^ov#&;YD#CZ^#QF^qX<nvrLtY}sZY~^xsFPAm|}9ng|>@3g=s1i'
     '>X+zW7WSNLuNmEDy0nUTC#x_Y-MYG#E6t$_x!;p7NW|%F>z-N-Ui8EldSK57tuy3PmBq5T1Ni;~oe>|-;Mlx77eD<x`034sI6t|#7+@&h{|EjfCfN')),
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
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    bad = [(t, r) for t, r in zip(TESTS, res) if r.returncode or "no such file" in (r.stdout + r.stderr).lower()]
    idle = [t for t, r in zip(TESTS, res) if "1 not runnable here" in r.stdout]
    print(f"  {len(TESTS) - len(bad) - len(idle)} of {len(TESTS)} suites pass" + (f"; not runnable with this Python: {', '.join(idle)}" if idle else ""))
    if bad:
        for t, r in bad: print(f"--- {t}\n" + (r.stdout + r.stderr)[-2500:])
        undo(); die("suites failed - restored")
print('ok OWN_STOP_20270102 applied: a strategy no longer opens a trade beside its own old stop order, and the message about a stop order that cannot be taken off goes out after the exit order, not before it. The installed app does it after the next build, a VPS after its update.')
