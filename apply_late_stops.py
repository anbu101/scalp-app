#!/usr/bin/env python3
# apply_late_stops.py — fence LATE_STOPS_20270102
# (TD-458; DEF-486, DEF-492, DEF-495, DEF-500, DEF-501, DEF-506, DEF-521). Goes on top of OWN_STOP_20270102 and EXIT_AGAIN_20270102.
# LIVE, while Zerodha does not take a stop order (GTT) off: who is told of it, and when does the account guard keep its option shut? NO ORDER AND NO BOOKING OF ANY EXIT CHANGES.
# 1. DEF-486. Timberwolf told the guard of a stop order it had to leave only when its whole trade was finished. When the bought leg found no buyer, another strategy could open a trade in the sold option meanwhile. Now the
#    guard asks Timberwolf itself, as it asks the condors since TD-452: from before the buy-back on. Also when the app is started again in the middle of such an exit (the account does not match, Timberwolf stops, as ever).
#    A stop order that has fired as the ordinary stop does not count. After such a start the stop order goes on the list on disk, only to
#    be WATCHED: the app never takes it off (it may still protect a part of the short) and says nothing about it. The app's broker check looks at it every few minutes; when it is gone (deleted in Kite), the option is free again.
# 2. DEF-492. A stop order without a record that is found when Icarus or Icefield is closed: the user was told to delete it, the guard was not told. Now it goes on the list of old stop orders: its option is shut, and it is
#    tried again every minute. So its user can get the two messages of every old stop order on that list as well: "STILL ARMED", at the earliest ten minutes after the first message, and "now CANCELLED".
#    When another strategy is short in the same option, it is left alone and nobody is told, as before: it can be that strategy's own live stop order. A stop order that reaches Zerodha late while its trade is open is left
#    as it is, too: Sphinx, Ember and Beacon take it over as their stop, and on that list they would not find it and place a second one (found by the review of the first version of this script).
# 3. DEF-495. The app's exit had filled a part (65 of 195), then the old stop order filled the whole leg: 65 too many stayed in the account and nobody was told. NEW MESSAGE for Icarus and Icefield, after the exit: how many
#    are too many and what to do. Only for a leg with one stop order; with two or more (above 1,800 units) a fill can be counted twice (DEF-515). STILL OPEN (DEF-522): when the watch over the stop orders notices
#    it before the next exit try does, nobody is told, as before. Timberwolf's own comparison with the account said so already. The guard keeps the option shut until the evening.
# 4. DEF-506. An old stop order that fired while the OTHER legs were still being closed was taken for the ordinary stop of its leg: nobody was told of it as such (Timberwolf's own comparison with the account said that something
#    is there), and the option stayed open. Now its option is shut at once, and the message "has TRIGGERED ... unintended trade" comes when the account has shown units that no strategy has in its books twice, a minute apart
#    (Zerodha's positions can be behind). When the app has booked its order, or the account shows nothing left over, it was the exit: no message, as before. When the account cannot be read for ten minutes, the message comes.
#    An order of it that WAITS at Zerodha (the price was past its limit) is taken off with the same message as before; for Timberwolf that is new, it was left waiting.
# 5. DEF-500. An old stop order that fired on an earlier day was called "still OPEN" every ten minutes and never left the list. CHANGED MESSAGE: told once, with the day, that it may have opened a position; then it leaves the
#    list. The option stays shut until the evening, unless the account shows that nothing is left of it. For the ordinary stop of a leg nobody is told.
# 6. DEF-501. After an outage of Zerodha's lists the app told of "an unintended trade" although that sale was the trade's exit (Sphinx, Ember, Beacon). NO MESSAGE any more when the app has booked all its orders as
#    the exit of this very strategy, or has booked them and the account shows twice, a minute apart, that nothing is left over. While that trade is still open the message waits, ten minutes at most. When the app could not book
#    the order (it closed the trade as "price not known"), or units are left over, the message comes as before. (Sphinx, Ember and Beacon count what they sold too much themselves: "the account is SHORT ... units".)
# - DEF-521 (test only): test_own_stop.py could not pass after 13:30 by the clock.
# - Undo while such a watched stop order of point 1 is on Timberwolf's list (TMA_V2_gtt_kill.json, "watch"): the old code would take that stop order off. Delete it in Kite first, or close what is left of the short.
# - Nothing for the checklist: none of the six can be read from a diff (each needs an outage at a certain moment).
# - Tests: test_late_stops.py (the real managers on one made-up account), one more case in test_sphinx_stop.py. TC-STRK-0438 expected the false message of DEF-501; it expects none now.
# Run: python3 apply_late_stops.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'LATE_STOPS_20270102'
PARENTS = {'backend/app/engine/ic/ic_group_manager.py': 'EXIT_AGAIN_20270102', 'backend/app/engine/snx_v1/sphinx_stop.py': 'SAME_STRIKE_20270101', 'backend/app/engine/snx_v1/test_sphinx_stop.py': 'OWN_STOP_20270102', 'backend/app/engine/test_own_stop.py': 'OWN_STOP_20270102', 'backend/app/engine/tma2/tma2_trade_manager.py': 'OWN_STOP_20270102', 'backend/app/event_bus/alert_words.py': 'SAME_STRIKE_20270101', 'backend/app/execution/broker_truth.py': 'OWN_STOP_20270102'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_late_stops.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/test_late_stops.py',
 'backend/app/engine/bb_options/test_bb_watcher.py',
 'backend/app/engine/ic/test_ic4_icefield.py',
 'backend/app/engine/ic/test_ic_adjust_part.py',
 'backend/app/engine/ic/test_ic_engine_monitor_eod.py',
 'backend/app/engine/ic/test_ic_group_manager.py',
 'backend/app/engine/ic/test_ic_gtt_strict.py',
 'backend/app/engine/ic/test_ic_hedge_race.py',
 'backend/app/engine/ic/test_ic_later_orders.py',
 'backend/app/engine/ic/test_ic_open_drop_close.py',
 'backend/app/engine/ic/test_ic_open_guard.py',
 'backend/app/engine/ic/test_ic_same_strike.py',
 'backend/app/engine/ic/test_ic_stuck_stop.py',
 'backend/app/engine/snx_v1/test_sphinx_stop.py',
 'backend/app/engine/test_account_guard_fleet.py',
 'backend/app/engine/test_entry_on_time.py',
 'backend/app/engine/test_fleet_adversarial.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_own_stop.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/engine/test_same_strike_exits.py',
 'backend/app/engine/tma2/test_tma2_exit_paths.py',
 'backend/app/engine/tma2/test_tma2_same_strike.py',
 'backend/app/event_bus/test_alert_words.py',
 'backend/app/execution/test_broker_truth.py',
 'backend/app/execution/test_no_answer.py',
 'backend/app/execution/test_open_guard.py',
 'backend/app/execution/test_same_strike_ledger.py',
 'backend/app/execution/test_zerodha_relay_contract.py',
 'backend/app/recon/test_recon.py',
 'backend/app/services/test_relay_slots.py',
 'backend/app/engine/ic/test_ic_exit_again.py',
 'backend/app/engine/ic/test_ic_gtt_retry.py',
 'backend/app/engine/ic/test_ic_hedge_flat.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/engine/ic/ic_group_manager.py': [
        ('                    kl.add(gid, leg.symbol, f"{leg.leg_id} closed over a fired stop", spent=True)\n',
         '                    # ── LATE_STOPS_20270102 ── (DEF-506) …but one that a forced close had to leave can have fired into the closed leg: what it bought or\n'
         '                    # sold then belongs to nobody. The list looks into the account (here nothing is read: other legs may still have to be closed)\n'
         '                    left = str(gid) in self._stuck\n'
         '                    kl.add(gid, leg.symbol, f"{leg.leg_id} closed over a fired stop", spent=True, look=left)\n'),
        ('                left.append(f"{sym} (GTT {gid})")\n',
         '                left.append(f"{sym} (GTT {gid})")\n'
         '                kl = getattr(self, "_gtt_kill", None)\n'
         '                if kl is not None:               # ── LATE_STOPS_20270102 ── (DEF-492) the account guard has to know of it\n'
         '                    kl.add(gid, sym, "no record of it, found when the condor was closed", told=True)\n'),
        ('        rt["exit_fills"], rt["exit_working"] = [], []\n',
         '        rt["exit_fills"], rt["exit_working"] = [], []\n'
         '        if len(rt.get("slices") or []) == 1:       # ── LATE_STOPS_20270102 ── (DEF-495) (with more, a fill can be counted twice: DEF-515)\n'
         '            self._say_over(leg, q - int(rt["slices"][0]))\n'),
        ('        return ("FLAT", px if px else self._premium(leg.symbol, None))\n'
         '\n',
         '        return ("FLAT", px if px else self._premium(leg.symbol, None))\n'
         '\n'
         '    def _say_over(self, leg: LegCore, n: int) -> None:\n'
         '        """── LATE_STOPS_20270102 ── (DEF-495) The app\'s exit had filled a part when the old stop order fired for the whole leg: n units too many. They\n'
         '        belong to no strategy: the account guard shuts the option, and the user is told when this exit is through (no order waits for that)."""\n'
         '        if n <= 0:\n'
         '            return\n'
         '        try:\n'
         '            _bt().LEDGER.note_over(self.strategy_id, leg.symbol)\n'
         '            msg = (f"{self.strategy_id}: {leg.symbol} ({leg.leg_id}): the app\'s exit and the old stop order (GTT) have both filled. {n} too many were "\n'
         '                   f"{\'bought\' if leg.is_short else \'sold\'}, and no strategy knows of them. Look under Positions in Kite and "\n'
         '                   f"{\'SELL\' if leg.is_short else \'BUY\'} {n} of it there once.")\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][OVER] {msg}")\n'
         '            alert = {"message": msg, "severity": "error"}\n'
         '            say = (self._rt.get(leg.leg_id) or {}).get("_say")\n'
         '            if say is not None:\n'
         '                say.append(alert)\n'
         '            else:\n'
         '                _NA.page(notify_critical, [alert])\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][OVER_ERR] {leg.symbol} +{n} {e!r}")\n'
         '\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_stop.py': [
        ('        return self._left\n',
         '            self._left.trade_open = self._is_its_trade_open      # ── LATE_STOPS_20270102 ── (DEF-501)\n'
         '        return self._left\n'
         '\n'
         '    def _is_its_trade_open(self, gid) -> bool:\n'
         '        """── LATE_STOPS_20270102 ── (DEF-501) This stop order was given up for a sale of the app, and the trade is still open: what it has sold may be its exit."""\n'
         '        s = getattr(self.pos, "let_stop", None) if self.pos is not None else None\n'
         '        return bool(s) and str(s.get("id")) == str(gid)\n'),
    ],
    'backend/app/engine/snx_v1/test_sphinx_stop.py': [
        ('          "of Sphinx and of the others", "SNX_STOP_LATE" in codes() and len(free) == 3, (free, codes()))\n',
         '          "of Sphinx and of the others, and the user is not told of an unintended trade", "SNX_STOP_LATE" not in codes() and len(free) == 3, (free, codes()))      # ── LATE_STOPS_20270102 ── (DEF-501: was told)\n'
         '\n'
         '    K, m, e, buy = app()\n'
         '    buy()\n'
         '    goes_on(e, 60, 100.0)\n'
         '    K.gtt_blind = K.blind = True\n'
         '    goes_on(e, 90, 74.0)\n'
         '    K.gtt_blind = K.blind = False\n'
         '    goes_on(e, 260, 100.0)\n'
         '    told = [a[1] for a in ALERTS if "has TRIGGERED" in str(a[1])]\n'
         '    check("TC-LSTOP-0065", "both lists cannot be read for 90 seconds, and the stop order sells the option in that time: the app sends no sale, the trade is closed once, and the user is not told of an unintended trade",\n'
         '          sent() == [("BUY", 200)] and clean(K, m) and len(exits()) == 1 and not told, (told, codes(), full()))\n'),
    ],
    'backend/app/engine/test_own_stop.py': [
        ('        ICM.load_strategy_config = lambda s: dict(plain(s), second_condor={"enabled": True, "delay_min": 30, "cutoff": "14:00"})\n',
         '        ICM.load_strategy_config = lambda s: dict(plain(s), second_condor={"enabled": True, "delay_min": 30, "cutoff": "23:59"})      # ── LATE_STOPS_20270102 ──\n'),
    ],
    'backend/app/engine/tma2/tma2_trade_manager.py': [
        ('            self._gtt_kill = _BT.GttKillList(self._sid)\n',
         '            self._gtt_kill = _BT.GttKillList(self._sid)\n'
         '            _BT.LEDGER.register_stops(self._sid, self._stuck_stops)\n'),
        ('    # ── BROKER_TRUTH_20261114 END ──\n',
         '    # ── BROKER_TRUTH_20261114 END ──\n'
         '\n'
         '    def _stuck_stops(self) -> Dict[str, str]:\n'
         '        """── LATE_STOPS_20270102 ── (DEF-486) {GTT id: contract}: the stop order that a forced close had to leave at the broker. It goes on the list\n'
         '        (_gtt_kill) only when the whole trade is finished, and the bought leg may find no buyer for long. The account guard asks here\n'
         '        until then. The stop order of a trade that is not being closed is no such order, nor one that has fired as its exit (the monitor\n'
         '        takes its number away first). Only reads: no lock, no call to the broker."""\n'
         '        g, out = self.group, {}\n'
         '        if g and g.get("mode") == "LIVE" and g.get("exit_state") and g["sell"].get("gtt_id"):\n'
         '            out[str(g["sell"]["gtt_id"])] = g["sell"]["symbol"]\n'
         '        return out\n'),
        ('            return\n'
         '        if not st["hedge_done"] and not self._exit_hedge_leg(g, st):\n',
         '            return\n'
         '        if sum(q for q, _ in st["sell_fills"]) > int(g["sell"]["qty"]) and not st.get("_over"):\n'
         '            st["_over"] = True                   # ── LATE_STOPS_20270102 ── (DEF-495) the user is told by _recon_tick, the account guard here\n'
         '            _BT.LEDGER.note_over(self._sid, g["sell"]["symbol"])\n'
         '        if not st["hedge_done"] and not self._exit_hedge_leg(g, st):\n'),
        ('                                f"not confirmed cancelled at close — kept for retry")\n',
         '                                f"not confirmed cancelled at close — kept for retry")\n'
         '            elif status == "triggered" and not set(_BT.fired_gtt_orders(self.executor, gid) or [""]) <= _BT.app_order_ids():\n'
         '                # ── LATE_STOPS_20270102 ── (DEF-506) it can have fired after the short was bought back, and then what it bought belongs to nobody\n'
         '                kl.add(gid, g["sell"]["symbol"], "group closed over its fired stop", spent=True, look=True)\n'),
        ('\n'
         '    # ── RESTART ADOPTION ─────────────────────────────────────────────\n',
         '\n'
         '    def _note_left_stop(self, sell: dict, net: int) -> None:\n'
         '        """── LATE_STOPS_20270102 ── (DEF-486) The app was started again in the middle of a forced close: the short is bought back, all of it or a part,\n'
         '        and its stop order may still be at the broker. Nobody runs this trade any more, so the account guard is told. Nothing is taken\n'
         '        off: what is left of the short has no other protection. One that has fired or is gone does not count. It goes on the list on disk\n'
         '        (watch): the app drops this object after such a start, and its broker check goes through the lists of strategies that do not run."""\n'
         '        gid = sell.get("sell_gtt_id")\n'
         '        if not gid or net <= -int(sell["qty"]):\n'
         '            return\n'
         '        try:\n'
         '            status = self.executor.get_gtt_status(gid) if self.executor is not None else None\n'
         '        except Exception:\n'
         '            status = None\n'
         '        if status in (None, "active"):\n'
         '            if self._gtt_kill is not None:\n'
         '                self._gtt_kill.add(gid, sell["tradingsymbol"], "its trade could not be taken up after a restart", watch=True)\n'
         '\n'
         '    # ── RESTART ADOPTION ─────────────────────────────────────────────\n'),
        ('                    self.disabled = True\n',
         '                    self.disabled = True\n'
         '                    self._note_left_stop(sell, s_net)        # ── LATE_STOPS_20270102 ──\n'),
        ('                self.disabled = True\n'
         '                write_audit_log(f"[{self._sid}][RECON] positions check failed "\n',
         '                self.disabled = True\n'
         '                self._note_left_stop(sell, 0)            # ── LATE_STOPS_20270102 ── (nobody knows what is left of the short)\n'
         '                write_audit_log(f"[{self._sid}][RECON] positions check failed "\n'),
        ('        }\n'
         '        self._exiting = False\n',
         '        }\n'
         '        if getattr(self, "_gtt_kill", None) is not None:\n'
         '            self._gtt_kill.unwatch(self.group["sell"]["gtt_id"])      # ── LATE_STOPS_20270102 ── (it is the stop order of a trade that runs again)\n'
         '        self._exiting = False\n'),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('    (r"was closed — has TRIGGERED|fired as well", "extra_pos"), (r"Then delete its GTT|Its stop is GTT|It has no stop GTT", "close_yourself"),\n',
         '    (r"was closed — has TRIGGERED|fired as well|old stop order \\(GTT\\) have both filled", "extra_pos"), (r"Then delete its GTT|Its stop is GTT|It has no stop GTT", "close_yourself"),      # ── LATE_STOPS_20270102 ──\n'),
    ],
    'backend/app/execution/broker_truth.py': [
        ('\n'
         '    def unregister(self, sid: str) -> None:\n',
         '\n'
         '    def note_over(self, sid: str, symbol: str) -> None:\n'
         '        """── LATE_STOPS_20270102 ── (DEF-495) The exit of `sid` and its old stop order have BOTH filled, together more than the leg had. The rest is in\n'
         '        the account and belongs to no strategy, so block() keeps the contract shut as after note_fired(). There a note does not count once its\n'
         '        orders are booked as the exit; here they are booked, so this one names none."""\n'
         '        with self._lock:\n'
         '            self._fired.append((str(sid), "", str(symbol), frozenset(), self._clock()))\n'
         '\n'
         '    def unregister(self, sid: str) -> None:\n'),
        ('                if s == sym and self._clock() - at < FIRED_S and _same_account(me, sid) and not (ids and ids <= app_order_ids()):\n',
         '                if s == sym and self._clock() - at < FIRED_S and _same_account(me, sid) and not (ids and ids <= app_order_ids()):\n'
         '                    if not gid:                               # ── LATE_STOPS_20270102 ── (note_over)\n'
         '                        return (f"the exit of {sid} and its old stop order in {sym} have both filled. What is too much belongs to no strategy, and Zerodha "\n'
         '                                "would net this trade with it. Look under Positions in Kite. The app opens nothing in this option until the evening, also "\n'
         '                                "when you have closed that position")\n'),
        ('# ── SAME_STRIKE_20270101 ── (DEF-437, DEF-438)\n',
         '# ── SAME_STRIKE_20270101 ── (DEF-437, DEF-438)\n'
         'def fired_before_today(executor, gtt_id) -> Optional[str]:\n'
         '    """── LATE_STOPS_20270102 ── (DEF-500) The day ("2027-01-04") on which a stop order has fired, when that was before today; else None (also when\n'
         '    nobody can say). The order it sent ended that evening: it cannot wait any more, and today\'s list of orders does not show it."""\n'
         '    import time as _t\n'
         '    from datetime import datetime\n'
         '    row = next((g for g in read_gtts(executor) or [] if str(g.get("id")) == str(gtt_id)), None)\n'
         '    if row is None or str(row.get("status") or "").lower() != "triggered":\n'
         '        return None\n'
         '    when = [str((o.get("result") or {}).get("timestamp") or "")[:10] for o in row.get("orders") or []]\n'
         '    day = max([d for d in when if d], default="") or str(row.get("updated_at") or "")[:10]\n'
         '    try:\n'
         '        return day if datetime.strptime(day, "%Y-%m-%d").date() < datetime.fromtimestamp(_t.time(), _IST).date() else None\n'
         '    except ValueError:\n'
         '        return None\n'
         '\n'
         '\n'),
        ('    REPAGE_S = 600.0\n',
         '    REPAGE_S = 600.0\n'
         '    WAIT_S, AGREE_S = 600.0, 50.0             # ── LATE_STOPS_20270102 ── (_look, _was_exit, _twice)\n'),
        ('        self._last = 0.0\n',
         '        self._last = 0.0\n'
         '        self.trade_open: Optional[Callable] = None     # ── LATE_STOPS_20270102 ── (_was_exit)\n'),
        ('            _KILL_NOW[str(self._file())] = (self.sid, {g: str(v.get("symbol")) for g, v in self._items.items() if not v.get("spent")})\n',
         '            _KILL_NOW[str(self._file())] = (self.sid, {g: str(v.get("symbol")) for g, v in self._items.items() if not v.get("spent") or v.get("look")})\n'),
        ('    SPENT_MAX_TRIES = 20\n'
         '\n'
         '    def add(self, gtt_id, symbol: str, why: str = "", *, spent: bool = False) -> None:\n',
         '    def unwatch(self, gtt_id) -> None:\n'
         '        """── LATE_STOPS_20270102 ── (DEF-486) Its trade runs again. Only for one that was watched; any other stays on the list."""\n'
         '        with self._lock:\n'
         '            if (self._items.get(str(gtt_id)) or {}).get("watch"):\n'
         '                self.drop(gtt_id)\n'
         '\n'
         '    SPENT_MAX_TRIES = 20\n'
         '\n'
         '    def add(self, gtt_id, symbol: str, why: str = "", *, spent: bool = False, told: bool = False, look: bool = False, watch: bool = False) -> None:\n'),
        ('        stop is dropped silently."""\n'
         '        import time as _t\n'
         '        with self._lock:\n',
         '        stop is dropped silently.\n'
         '        ── LATE_STOPS_20270102 ── told=True: the user has just been asked to delete it; the list says so again only after REPAGE_S.\n'
         '        look=True (with spent): was that the exit of its leg, or did it come on top of it? Asked once its order is finished (_look).\n'
         '        watch=True: never taken off and never told, its strategy has stopped and it may still protect a part. Its option stays shut until it is gone."""\n'
         '        import time as _t\n'
         '        with self._lock:\n'
         '            if look and str(gtt_id) in self._items:        # ── LATE_STOPS_20270102 ── (on the list as a fired one already)\n'
         '                if self._items[str(gtt_id)].get("spent"):\n'
         '                    self._items[str(gtt_id)]["look"] = True; self._save()\n'
         '                return\n'),
        ('                                        "since": _t.time(), "paged": 0.0, "tries": 0,\n'
         '                                        "spent": bool(spent)}\n'
         '            self._save()\n',
         '                                        "since": _t.time(), "paged": _t.time() if told else 0.0, "tries": 0, **({"look": True} if look else {}), **({"watch": True} if watch else {}),\n'
         '                                        "spent": bool(spent)}\n'
         '            self._save()\n'
         '\n'
         '    # ── LATE_STOPS_20270102 BEGIN ──\n'
         '    @staticmethod\n'
         '    def _over(executor, gid, _log) -> Optional[str]:\n'
         '        """(DEF-500) Asked only when its order seems to wait: the day on which the stop order fired, when that was not today."""\n'
         '        try:\n'
         '            return fired_before_today(executor, gid)\n'
         '        except Exception as e:\n'
         '            _log(f"[GTT_KILL] the day of fired GTT {gid} could not be read: {e!r}")\n'
         '            return None\n'
         '\n'
         '    def _nobodys(self, executor, sym) -> Optional[int]:\n'
         '        """How many units of this option are in the account that no strategy has in its books? None = nobody can say."""\n'
         '        try:\n'
         '            n = lots_left(executor, sym, self.sid, False)\n'
         '            with LEDGER._lock:\n'
         '                mine = LEDGER._view(self.sid)\n'
         '            return None if n is None or mine is None else n - int(mine.get(sym, 0))\n'
         '        except Exception:\n'
         '            return None\n'
         '\n'
         '    def _unintended(self, gid, sym, filled, day=None) -> str:\n'
         '        if day:                                            # (DEF-500)\n'
         '            return (f"{self.sid}: GTT {gid} on {sym} — left armed after its position was "\n'
         '                    f"closed — has TRIGGERED on {day}, when the app did not look any more. It may have "\n'
         '                    f"opened a position that no strategy knows of. Check Positions in Kite for {sym} NOW.")\n'
         '        return (f"{self.sid}: GTT {gid} on {sym} — left armed after its position was "\n'
         '                f"closed — has TRIGGERED"\n'
         '                + (f" and filled {filled}" if filled else "")\n'
         '                + f". Check Kite Orders and Positions for an "\n'
         '                  f"unintended trade on {sym} NOW.")\n'
         '\n'
         '    def _expired(self, meta, now: float) -> bool:\n'
         '        """WAIT_S is over, and it was looked at all the while: after a night without the app the wait begins again."""\n'
         '        if now - float(meta.get("last") or 0) > self.WAIT_S:\n'
         '            meta["wait"] = now\n'
         '        meta["last"] = now\n'
         '        return now - meta["wait"] >= self.WAIT_S\n'
         '\n'
         '    def _twice(self, meta, n, now: float) -> bool:\n'
         '        """Zerodha\'s positions can be some seconds behind its orders: `n` counts only when it was the same AGREE_S ago."""\n'
         '        seen = meta.get("seen")\n'
         '        if n is not None and (not seen or seen[0] != n):\n'
         '            meta["seen"] = [n, now]\n'
         '            return False\n'
         '        return n is not None and now - seen[1] >= self.AGREE_S\n'
         '\n'
         '    def _look(self, executor, sym, sent, meta, now: float) -> str:\n'
         '        """A stop order has fired, its order is finished and nothing of it waits; `sent`: the orders that filled something. Was it the "exit" of its leg,\n'
         '        does what it filled belong to "nobody", or can that not be said yet ("wait", WAIT_S at most)?"""\n'
         '        if sent and set(sent) <= app_order_ids():\n'
         '            return "exit"                                  # (the app has booked it; when that was too much, the exit has said so: note_over)\n'
         '        n = self._nobodys(executor, sym)\n'
         '        if self._twice(meta, n, now):\n'
         '            return "nobody" if n else "exit"\n'
         '        return "nobody" if self._expired(meta, now) else "wait"\n'
         '\n'
         '    def _was_exit(self, executor, sym, sent, meta, now: float) -> str:\n'
         '        """(DEF-501) An old stop order that stayed armed has sold: "exit" when the app has booked all its orders as the exit of a trade. Sphinx, Ember and Beacon\n'
         '        write down whose it was. The others do not: then the account has to show as well that nothing is left over (another strategy can have taken them\n'
         '        for its own exit, and that leg can be smaller). "wait": not yet, WAIT_S at most; its option stays shut meanwhile."""\n'
         '        owners = order_owners()\n'
         '        if set(sent) <= app_order_ids():\n'
         '            if all(owners.get(str(o)) == (self.sid, False) for o in sent):\n'
         '                return "exit"\n'
         '            n = self._nobodys(executor, sym)\n'
         '            if n == 0:\n'
         '                return "exit" if self._twice(meta, n, now) else "wait"\n'
         '        try:                                               # (its trade is still open, says its strategy, and may book that sale in a moment)\n'
         '            if self.trade_open is not None and self.trade_open(meta["gid"]):\n'
         '                return "nobody" if self._expired(meta, now) else "wait"\n'
         '        except Exception:\n'
         '            pass\n'
         '        return "nobody"\n'
         '    # ── LATE_STOPS_20270102 END ──\n'),
        ('                status = None\n',
         '                status = None\n'
         '            if meta.get("watch"):                 # ── LATE_STOPS_20270102 ── (DEF-486) only: is it still there?\n'
         '                if status not in (None, "active"):\n'
         '                    if status == "triggered":      # (what it filled belongs to nobody)\n'
         '                        LEDGER.note_fired(self.sid, gid, sym)\n'
         '                    with self._lock:\n'
         '                        changed = self._items.pop(gid, None) is not None or changed\n'
         '                    _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym}: the stop order of a trade that could not be taken up is {status}")\n'
         '                continue\n'),
        ('                resting, _dq = self._settle_fired(executor, gid, _log) if ids else ([], None)\n',
         '                sent: list = []\n'
         '                resting, _dq = self._settle_fired(executor, gid, _log, sent) if ids else ([], None)\n'
         "                # ── LATE_STOPS_20270102 BEGIN ── (no lock here: an exit that adds to this list must not wait for Zerodha's answer or a message)\n"
         '                day = self._over(executor, gid, _log) if resting else None       # (DEF-500)\n'
         '                if day:\n'
         '                    resting, n_before = [], []\n'
         '                was, tell = None, False\n'
         '                if meta.get("look") and not resting:                             # (DEF-506) its order is finished now. Was it the exit?\n'
         '                    if ids and (_dq or day):\n'
         '                        meta["fired"] = [sent, _dq, day]\n'
         '                    if meta.get("fired") or ids and _dq is None or not ids and int(meta.get("tries") or 0) + 1 >= self.SPENT_MAX_TRIES:\n'
         '                        sent, _dq, day = meta.get("fired") or [[], None, None]\n'
         '                        was = self._look(executor, sym, sent, meta, now)\n'
         '                        if was == "nobody":\n'
         '                            LEDGER.note_fired(self.sid, gid, sym, sent)          # (first: from here on it is off the list)\n'
         '                # ── LATE_STOPS_20270102 END ──\n'),
        ('                    if ids:\n'
         '                        self._items.pop(gid, None)\n',
         '                    if ids or was:\n'
         '                        if was != "wait":                                        # ── LATE_STOPS_20270102 ──\n'
         '                            tell = self._items.pop(gid, None) is not None and was == "nobody"\n'),
        ('                        continue\n'
         '                    cur["tries"] = int(cur.get("tries") or 0) + 1\n'
         '                    if cur["tries"] >= self.SPENT_MAX_TRIES:\n'
         '                        self._items.pop(gid, None)\n'
         '                        _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym}: fired stop never "\n'
         '                             f"listed its order — dropped")\n'
         '                continue\n'
         '            if status == "triggered":\n',
         '                    else:\n'
         '                        cur["tries"] = int(cur.get("tries") or 0) + 1\n'
         '                        if cur["tries"] >= self.SPENT_MAX_TRIES:\n'
         '                            self._items.pop(gid, None)\n'
         '                            _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym}: fired stop never "\n'
         '                                 f"listed its order — dropped")\n'
         '                if tell:                                                         # ── LATE_STOPS_20270102 ──\n'
         '                    _page(self._unintended(gid, sym, _dq, day))\n'
         '                continue\n'
         '            if status == "triggered" or meta.get("fired"):\n'),
        ('                resting, done_q = self._settle_fired(executor, gid, _log, sent)\n',
         '                resting, done_q = self._settle_fired(executor, gid, _log, sent)\n'
         '                # ── LATE_STOPS_20270102 BEGIN ──\n'
         '                before = self._over(executor, gid, _log) if resting else None      # (DEF-500) it fired on an earlier day: nothing waits any more\n'
         '                if before:\n'
         '                    resting, done_q = [], None\n'
         '                    if self._nobodys(executor, sym) == 0:        # (and nothing is left of it in the account: its option stays open)\n'
         '                        done_q = 0\n'
         '                if not resting and done_q is None and meta.get("fired"):           # (it has gone from Zerodha\'s list while the message waited)\n'
         '                    sent, done_q = meta["fired"][:2]\n'
         '                if sent and done_q and not resting:                                # (DEF-501)\n'
         '                    meta.update(fired=[sent, done_q, None], gid=gid)\n'
         '                    was = self._was_exit(executor, sym, sent, meta, now)\n'
         '                    if was == "exit":\n'
         '                        with self._lock:\n'
         '                            self._items.pop(gid, None)\n'
         '                        _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym} has fired, and that was the exit of the trade (its order(s): {sent})")\n'
         '                    changed = True\n'
         '                    if was != "nobody":\n'
         '                        continue\n'
         '                # ── LATE_STOPS_20270102 END ──\n'),
        ('                if done_q == 0:\n',
         '                if done_q == 0 and not before:\n'),
        ('                    _page(f"{self.sid}: GTT {gid} on {sym} — left armed after its position was "\n'
         '                          f"closed — has TRIGGERED"\n'
         '                          + (f" and filled {done_q}" if done_q else "")\n'
         '                          + f". Check Kite Orders and Positions for an "\n'
         '                            f"unintended trade on {sym} NOW.")\n',
         '                    _page(self._unintended(gid, sym, done_q, before))\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/test_late_stops.py': ('8ab587c615d58b63', False,
    ('c-qx{`*Pbxy669TiXKd*0%Tx>q%O9p<vB-V%NbV`%dvEloYk@rhyY0pNq`1G%UYMK_96BO_esuo>25S`B<0H_>q=}A1RC96fA{|N*MAka!DJC7;rGFM{e6_o;w1XMi1NZ;21VrOMY_(t_5HzL5B@6t-~atT@SnIiyFT}?t}kC-`Gelzaj)MSsGscX'
     '=Z}t#pE%;;<uB($5hNmAh5{QAX%<GAuz$F|c0@4`3h_UqEDh&@2;)#BX(5VW5s7p<^~A69RK&R`@Y!@K;=+ZNLUA{b5)q~m{4$S3Fqx#Aq=0VCHbEAOMHH>!)?B3PB2E*L&o{-t!>>X-KY#J)=*fu?*YWB$%I?zTl-tH;_+fgBNR#C~zXjX5o2Sc2'
     '6j=~P;x5R=G*04t9)+HGmEMVImaeFQRl152d{)E>JQGjmbUAtt4KAbL9ds8y-A3~`3B9sEPX|I=CeU(R%+pOF0+B@%pph%4Ff2LPKuppkOf#g$WSQnsIHblmIgk?jgu`%+ao{zerTLy?7&nq@z5X`mUd@9L2D4m7A-rH6WCgX5P&2jZlDFY6OpawV'
     'lU+!VMl_K@24qT8u?i9(Uj*Nh^fnFezs-5x_?zx;*}3B$Ov=jw-jYQ);uz_Toq)eGd{xfP-9~XTlLU~gfNcT4BtWf<pUJ{F39@_H`zcK!G-1B2XS@yO3%D~1vSkeK3WNKhu<`<iD=uH3zp_O1E`r7ic*81AHXsoEVw1s&;2s)6KBHdD(zG(RKE5p%'
     'c>tsO_3WzT3g{euCeGqk8*_^HK=**i33MUEDZsn2d7R8Q=Vup4?qC*WISvIIc(IJ4;#>S0i67%4dX&$DHO?^$3bL)7)yX_aW>G#A^aI>7k9Z0_5a4HzE>N}~^?E1A%vxC#EXCCt82J5A<jH&gU7s~XPS;3BfQoRSb8j}uP>A(C@N{x0@<|r2i~Rd+'
     'llb`tx`di!Pkj@w)@fEC{}<8wVj176E3=9El;7v-V=;$L0t3wSg?JU|&-d#{-+31Wi!7QRko<=5O1x9ZAJupMbsZFQc(MBNHGDldfR}psgBK?-VTIjufe|trf3$rc<R$Wb$IGHTUA~KK2ky;KJ$x^$cw#xuCq54k>d_#r(z}F6C4gTp#omAZ3bOb%'
     '7>e^FP}#!Hqars14!e~*Ja(8I4@4j-{M${gC;*(C75*JCQI0P@`*ol98121}CL0nR*<O<RL6U=rV{5O@_Ure-!H=%EcEt-<{2l&zyNM%EU`bSnk+}5Ww@dFD|9XLc{hdC_doDe=>)^^2uU+x8E3Pgtp1a~7=g)sQhX(tHFcZ%%Up>Ekb44v(;RCPn'
     'ub=TRzWdUX_rpu*iAzsDbMWHq<pn-@Gd@7^^sit31ozR$tLw8j*YFdvmJ0**VD3Qe`fHHigRAq4i*tIXZM}Tv|1z*#K_8Cr!}U*R^3wIy5AxG5=hyx(eG6FPAdIFU&Cz6GCjqvN=E4<WR0Q#IWLeJe0Liz`K#kb8CB*Bqt1BTa5l`t>5iRowz6$I-'
     'TzACZ1U3Z!*jDYXDcpAR0eO|1cW#D#P^sgOV`OW54cv})93SEL;vXW52h$HCPn}fVM!jk0_bb^)%d&o*--A-S2Qxj(V$iq0L?8l%R*-B8$-ap^0!3ZSW2KD$UD#4n<!R!AngeBr#ud#Peqfcm!sZ=#6TR^cUI)|l_iHbO&iS{?6vzl20)dQyh!#!^'
     'Py|&wTtMqCr)o@(XHl`q(Bj|U^u{>$V7av6o5SS7_sfx@!Lg^%EVjLVUk(^mIn2!jb?*kIk%iGTzwqurdKjMS_X2u7^%kH`c^Du&BeC$-?{DA*+_!}XqV2EW+v=4qSK&D|6;n_*b6fTc-$}lVZTUaGytwdRUH*z($6tV-pO@dR-@H73uDA^U%z!lt'
     'U=ftN#PKHJ0A;qL+g)S3KyZHnhSm>b_|2Ow(_7p6&Yu+pUH1M7Q)sri_BP2fP8PBqc>Dro@J*$4xC(=S;Q^=lM7-Qq!<z>=k{|7eY*x<Q4RZ5}r+9^3n|ffe3Y<*58L#jiV`yoz4Dwt&LoTUI;3^F_VBvp9;r?COVrg@~CAV#|&~t~~@qKV43*QIz'
     'yM%5{mJ4Ty3=J=biG;8EPHd9yf*WL)`981E_pDNohct;NyKc<EJy^?k=K76ZA^tW3v3PIyJWyxTWg37~N`dCy$~n~?PRf_4={6Kzf>i&H(rkP3qx4p2Lej*hQPWG%ATkZ}8w*Elje!hAXS$1SDzf{MA@1X788T0S%ePz_Keacey9Zs<QH+cVhGta2'
     'KmBR{BjOc)p*yT)mIatUyJ80F3Qd@K<7r)Qu-UK-e-Av?k`}<a9Qu%s#aM(qdC<Aa700+{NDi@~v0~KE6h(mk14S|QiUFFt&1Av8o$ZLxNPPI%`jgUAS@h3nQrwWO#R;^a&D+g=l(7_%J-6w3QY6$JYB2ZHsog(x#bHl2mZSFtYTizPAu@0`f(aT7'
     'ADu#L45orEqw5G-@itw`Yha*@O>T`@Ii#ox79Q)Bo2i%dhU2keM97w*hv0OPcEE%p!f^Nil)6nfvw1-dF<1|b184KP3BV`=ysd1dLLdBHJ_z9ria<y-C;ALku!U0wk0tj!VKJ*E^Zn$OB@oG?!8BwbPA1DuXugfDDmex+;w$@Sxd)}2Ml&+Y(#@Lr'
     'pkOPE?I3aJ3iKqw$#dxPrAH&PnQ0vv=HJu5Gd8;L)fF~B<Kj1`lgNj{^E`^sXreeU#bKjM17;Fqx*_=kK&(edc9*_Uh(-g0ZbNVYp;&mzjxp0pMr;Pz<@hN0yS*n@q(X|D_cz1An3(51*%4sFF>?NmZT<Z}|I1?c69#0npCKJlXRL=ViItNzRVI&}'
     '6zPL1M-V<?lMb|ouPMzf*|ZE}J^Qflild%kRSg*eY2X;QDncu059bfBLc|y+ope7!x(CZV6%emRDqt2E&}FU>*H`Js(KbdNT2Zv~PAOeLuJ-#}<0i=;KYE)ru*|7eCl!BT;jv*R^LNr~BiRwy!=odEWNpuAwlDn`2xN0qIlZq!>tm#K3o%i$kyt9L'
     'hS`yZKbcOaLzA!JK`<Ra<r%!PF$sDCY6FZzsl{)`$|{&LUCxAR#E{?0H0^1-NCl2w0E0zMGnPjY=r2l9V250oB|nMo*atk&ZVY|3A*d+c!|mS%@c(y<J7aRO9Tle7bQ9bh#uGVjH9IAF%<v_#2hH{+ua!N5PIAv4YR6hw;e_(5D({7<CAV&lCn@S|'
     'n05?8ax&L2RqyB*@J}g>mq}W-*GL9EsW<OU1%_$Ssd#@g7>`S?s4xpZzW2O7bTYptEgvIgD7VZZ>?$gSMdp{mR)WcnfFe?xNgE<&_*l9rO!DCehzrRGj4-q}lz!y~{`~`xXGp((d>|3G3dc@QN{57;-WVK06yQ80pJdk<?k>O!U`YpqBjPp;eu>Q*'
     'Nm{2iZ+?CU5eiIG=OjI8#K)bDSCXvz_)TQ~QQ-kEqx~0~wX4-xt~}q*bay(vVfxil$#=^%{)Wah^k_><b>%9f1)vZno9t@Z0W=-kVE74h#ApDNm$-_<a7j6nN;m+FKY?3O&s5^s4CDg(WF!HI2^DSXit>h(Y8;Mc;AKZkaJX-*@Yat*^t|Z_pMO-J'
     '@p=doO@8}Gxl0h`MI#HBncz#sgC8+3zb)=ZoTCGuD7*J5(K71yD9+_eMLxpB7{-Yn#oFXTEl0q+cvG>4+wlW-lgwYW*L(%L7bh@N8_d#BTrskqVXrV@6?3Q0`<7#}4*xMIF^|Go^iWc;PT4{U=_t07;&=xk_8Qc<G_kYPo=3PGHBawGC<z8jn0o9X'
     '27&kn^IMY13||Z+;Ra_Kwc1=I1Y{Z#dVq3e&CsX~D|BCYFm3q_ynS3od8in}Xc>VhSo-d0X|zO(M*B8ZWbtekWu1*}5?rkaZkH{c19gmi#mzxu%V2dI24XhkjACnh%Q!C@y@R0PhoblqY~cm`Y^zMN;{{=8&oINua$;GS3oIt{(RH?oN(#5<+3?Q_'
     'y7j`l9(d5?;2IU|Pn_JbF|2<<m)}I|)COM0HH8sr_wW{YikAS=j4pZVTiJBd!y!kBt%7Z*=0vZc`{2C#$PeHt!2ifABU<9|uHw~t8NI?dbsbD1d!6RQs`-eiI20c&U>l2RX)+4f0e!Q@3EZ0xwZy;>Jwog4CP<37xQDNAKXP&y1dQ_o&^Cmh(F&CD'
     '_+!&WToKc|)$xf(FlZQs79+BIxxGMQQL;@pQ>t#z#<y9zpryP>c_76+(+LFR2=x2Vf<P2Di&f+vres^PO`>(U3Vr-C^fBMsh<paUUgbwz!N!!Hys7qRIdznxMQyW;rUe@<SFv}F?hlR^mqbS8MHh*dNAH04K^!Xoe5G<b0p0=Oi1ZfKEO)X#MK1KH'
     'nhOk=UD7(BzIvd5uwS@pIua`{jB^xH4y;yHU-uLyYbjP;uF6wR1Gib(U<zSz#e;M!Ze=5`^LPQDQ_7{2x<a9a5u|4JMv_$~JIWjm_9V>UH;NEsGWN9YPwA+<mTxM<MRYMLPLQIPk+G?HEz;e^G#muQ^sPg4f*@jc?i~gqwrtp~g#S6Og?7&1qmyHp'
     'LlT@GO`%dTHK}W#=f<3BF+A?_N&7v@eGrU7`JDM27dNXJj-gIOxs^;R#bRBtI)-y%ouvgBd?~;9o>P_NQy3YY<_m5SN)l5f@>S+VhlVJ6^rfoI;8xUTc74uVdO+uQcbMSQ8ubUA)IU<$5JFGz^Mtp7;UWg2HQSM6bXQ4IS#C?#g7F?Lxeiu4)iIW%'
     '>(ngK`wB;z%(jOou|G|YISb0c(NNq`UbE22=4hFMNdv}_T-1<q&Nx$M6ZB2IWZ=rXD53aASaZTcA%;fhtO*LFfl>_AvAS5!AZaCJ*+M<H;xlchB_%p4Ir%#2Is?ppA4#WiX-d)N!97#)Hkt&K7@(C8qELVkrR7qAgAC$Xt|@oaD`$%|VrmobX~|@w'
     'Ok?60oE2A+13o%8y>UG$$Ey|S)X@6vjB`5Dd3DBJ!yZVE0mh$E8V4KEvurmb_hBtt0(=7R!Ox(I?Dsc)Bl8Wthr!|BThum3Csj9WUnN}~%L%coZbeLj1p9SM%NQYMCRopc9v$vuIP0cw55>ACSF1rw@4b^L54X4yvXgqHj%<y~SiQ>dI7gMRv!(!*'
     '+t%*j4ov7X46y{t(fbKOxF$=Z7QAr~k_9^aCjQ)+{HSOJyKKX4Jmm7dinKsX9T{Qfkg+v31_&w%QomfugwW!U={vK3o!%vKu(n^Uf`JcFKgZqvGEE^EPm(BehKw1_qoTk-!9@gFP&!@GWy5u-70%FRt-Wpqsmkw@Nt{+Lt=G6{K8<Id^xnZ`PJ@tP'
     'QdbxCdu5aY%5aVH>SJe?wBGgGl}sWk02ZO`JRFW{pk-+I<i#haa4{r9B}?Pgal1@dmEPEm0;-r{d~XZD16L|XqMoHdR|q(8L_a?gHvaQB(SQ1+*K@=-;>pQTuZI^7#dqTH1OgWpGJ<kYh+0OgM%>asX&_u;vyKq1qOaG3+se~~C_(^h4VA&kuZ;C{'
     'MgdnoHam3{&k_(k`-1v)0X`RBIj5<s^)ZiNy6?bO-zZ?mUHK}E=FOH>jDFDw+qaFpb*+T_{yIJMeWx_{Dpr$tO9=g@ObeOWCdQ}tNmsaRprjTvNfP1If3Pn=Sz>-fagh&1^p%KM@K`;Vq$kw;;tlw(ak)-jyhTocahFLdyhDDJcid&b`F^kofe6cV'
     'W^_Z1hqDcp>>oV|4!%EwzT+e9`HL{PCq(E-k_hZRsM$2TR~H=F2|~JbHiN(F3<%1L%V3}pNfLdmCMWIRuAouYBdGlRX|RfyCW&Eax31tM43CjN+gI2f)K+?8eAZ?4`5{3dyXA8N^Y!J`%j=hyug)%H8Z+`WVAMBqoX$sfik7I1J_KOJ6$<IQpkToY'
     'WZwObZ$;gN=*tJ@h(0?3)I=_E=Unkl_D|hh6RmPQaBDpSrn)IDhnH;<km+t4Ww(zT1&LB;sy+Oo7d9Kfs!Go>C$V?WXA`hyOYE23>Eb*tVH#U3F$Z%pccGkBPN#qp4D&9h4Uw7p1r}!lP(_iu(Pzg5zJfn(SA)MTaq~VIj1}SgYl|{f{Mpk1<5B9n'
     'Ku+l@Mf?<UV3aDpB!-OE+DynNCEE!53nP}8<}LYqkf$HL6g=f5hN#kpr`wbFvw6zV7|?J*;fj4l=<ELBWAE{?gs#9>uXpS?wZ+94U8fAFNq)PG%Xp1j;>Ok9A@J}fnrHOOfAm6N9t0Pmmo}olI1N-rJn`09v<k8Xhy;WSlZY03jMOv3LX|sm3f~C{'
     'pEok&+f$*&3s-4|;k2KFHpwC%OhMU5!K&?MMe{Oo6*QIKiCJsQNYWYUM5W5i09*osOSzkxf;Z@i4>;!^%MC_I>E6>}|AZGTX_YiEql7}{6XvwlNb)Ph#HXz*=$yNx>`aU+wF}yMLx^XYuHk6J47<>YGxpgiDK65~s;{A;C?mZLQN~LW@yio#{6@5I'
     '1G3Pa5_?4)TM>JX&gBHSk{#UE)|9-P2$4jtY4CIVa!V~Gf83H+uK|)yO%Buj@+s-=R364??w*7ddvucw$J<{0_)ET;G+F1H+10!Bg2L}T?LRSB{D@)<=DhUCwVpb-TxMGreXDw#0sZ=fUbe|eU&_f4GbNPgFc-`d1dC5WPpPcpsgg>Bvn=C9B)5~*'
     'cGopyXPy|v#z-rJd#$VMmlqe}?9ET-&vkYU?*Yq&97+$nL}6$9a0cdZP}FDya<3sSZ|CK>;3Y7CQ<hql8=LF>cWqf~H7FF_Xtf4k$)%Ykbf-)>Uwgl87s+wO&XRoAEUiix6D;D+rKa1ZvK4DqGhuS`P1B4$%!JiK*esf1dMC3>u%`AiuZH4L|FHLw'
     '7?tASv3LZNeJJ6G9&KqI8Lj#2EPWRf2wAl^KG@5ao$h0Onx5I<Q0>AYEu0#Q9Fz$q4Lz(g0lXL!Zu}&BaI{XvDMs4sOZ#0yol?hSk|7Pk4iwbNvD~dpU@lDXOiAoayLN8n4vm$$3vwUgIOql?n+(j%8AwNlzzg2ONs!;_(pe$5Rv-clMG!+R0p4~F'
     '-l|-fY1z@~>Xjg}aW-%MmCa|-yBNeqQk)apz^^&b+^Ilt&;;5>nnBt>>-x>hAAoOgkB<18zN+@>TF#!{pG-iHE75??G8ge=fm!DB%gR=u%3dOgsBJMMb<eWuVX{iHse8C~^S`4Jh)27t+2yU37&nm7BLukNwM~M<MMo>?Sg*eJaAYoKzR<*|hfUZ3'
     '4V~cvhIkQB$`CF;zy$)PPvc!cTMav<1b^a6#26Vj=yMO)_8KjoEqmg4C;`Aaa@yN`jyA1-q_uuP%gf|{6nCk?#^BxD0zXpb->u+@75YDlGX<}wbu<Vx7jhMCsJCd>)+dpHCC`=oUS`yB<J|k3!H|)Xm=b?>ad~x)`^+#IOi-fE^@L9T<UMTATHh4|'
     'SDe&YvxV>KJlD-<Wn^)?1Q(g1GhM7^T<h_*DvMTHmf+V?Pa#?YtyJz8DJiXk%Ka$*h#|1?!4dui96N%JEk?k*$tY=&ISe6YX<?PB()TeR<NI16(>f0G8F4yqir14s-J5JO+?(uEe&2S;Df8Y1%T0tzwfR~WPIxhluYYQKY1@R+#8=m*tD8p95)!2='
     '{MuVWYo74YE>HNdcUm_wdON`WKC-D3v^r=g0W?Gm<!fq!PB&<qemFMtg8}w5HgJ$_PN$~As4cLSIhYD4IM>w=PHP%PZ`Wy2C#3<cn#uATPJGpkuFVhYmcG<2h)*NAEHw*$>een5&C;S(jvkD0+=|!UOSKqC?dIj}3PvjzwVy)?PE)sNy)t7!{vN7j'
     '4}ms?dFHh2ps9DLF31mo`R^gXjR3K0FVCs@=1$@55Zn?B-H=p<kF;&D>D;R@I58G>T{E%SWOl{jyLi2kmpmS_BQOu%MXCzSpKCAd<uB)N5F$f8luiqF)6(8NUiA6m=Vm&0`2;NJKYFP2kPnrT?o35OLk5-^QC)Gc^fAVUC=er_RT{?Adq2gOVIdaM'
     '7;U*re+t^Nz~x4WgX%`Ym76z5))g+RkXEnZe5<dbRYN^?S-3!ZGY8u<ENuN+HP239?-v;hq0&Yw&_NE_YVi(x+T!WrJeb)q_vM}(qrvMxJ?<`&bi29F@s4V)lRaNbbz;U8+Nsn@;+?JtM@dDPs>G*kQSB&F)s0pSyQUKcqY*VNGe(3%Gcrc-Q?)V^'
     '4~?@&a4(jw;MCIj#RW9f_@N!%r`}%XLYtUor*($gJufw}RR^r5yAQYN?!ylEiXq3+9V+1mZOqfgAeFpdSp}<Em21nkYur~vd6HVKr#VPSZdM*cX0e!U>-pz;W}8^sm}t4j2;nqWLzu^p8lUKtbHq0}jZGBe%4XFzGF0+~4N#y76)Hy;$W5upzNck6'
     'v5LjqHeC90?fqtMBh_QlKdRK;r|a&9`X!C~xy;)}#>3LVPFULzcc6*NiB}*N$G$)m4(bH2zzc?E#7x4xLD+XS#BK|#Yuj@1tI0jaUfs5hx{7Ja)WRo2g6afDw9j@E_Yg0y!+vSoWw^`#>W%S-N3EV33aD1g9u<khHSS5e0y@RHLg|?ZvO?$NQMhQm'
     'jMJm#irEgFzNsOAB%~xdw(-(sl`NF|Ot8Mz+v1+)DSE$-CI~|8SzB1EDc8+Cj3$d2fLCe8&wllM{Ak~Nu;S1fV$5X~IezHzHa?3>lu<2@p|H*_&fi>PDpF%l=&`b_mIiWI^eqk}xfck&A;biKS@P<=Wo(rzZz^N%^4dCCmS1vQ=wWn-6=hk9&~j@c'
     'o3`A8_I<RL40GY8Dfbqa2R;h>qVEh1C<N&Y4RUC!tXcPlJ<;I;XpckDN^WqLm9ji>0g<@aB-r$8ji!~bdfwy8E`zjSgghk^=2;)dQkXjh<CxZzp%vU&P4)tl2MW2rUgF{!)tQqyMQK0o$~A7;6U!~PB3SCyKz65uptDD#fci2*pj-no?P```JbUDd'
     'uoxZos`yZ{T16H|iZ+yJaCcRDQj5E+2OBHAJ2qUIPqBj&7L^;I%UerM7(3?7J5|8S1mL2i2#e37i2;k185$T<iK9m6l`=GNYl@%%ez?rv<a+4q0O_N4@!Q%@ll2tH>u?-00hmBPFzQ_apE&h(hg#+@p3)0$9`(nFGylto-Iyx<@D3e`cXXh!KM!6f'
     'Eedvo>h;OY1MkZuP^YGdpJsl7+H#~<^d5{Dvu_fOtRj}iep4;ELi~@B;o&}_85$!n|At22!@-Xoq=JHC;d5`t^-%t}cVg_rZ>_OPQ%i^vv(T#87fKW-v|z@&#vdMNS2Ipz)Cju)%6>MeiG|Kzk#yASd{h9qyXt)y?3ANbe9g<vcMK`Wvk5Bhv)8XJ'
     'vYGTr+qyDe&Uc3?VMjX>-XSwdC9<yE(HUj$Ut*-DH#%x$D5s4`OMaVN3FZYhCjLmSySDnuIIZtmR#$!EL7n^`ww8+EYRU9MRC`K;qTd5PR;E;_#1Bv+INKx*MOz*5J8zw?VZx#a3)s+F(W$zK#VFK8{gBrBI0PU$?k19O80GWS7iq0BvEJTH1H9GU'
     '(zXEMNW-xd2y0lD?V2Epv05~Yp>Q=nz$h3dAzW3#r+pi_6m_GqA;lc{7P-|>Mi|O1kdA5%Sy_<DKP}@vGxOn=F`;r~DJ-0$yNf=<9W7o25;g-)4#Wu!CrRUCR8E4w^v6cz%WI`1sz2*kxdsfI^(n@Ji>e_VO>T*L>d2(Lh}JZ>R3A!dewh#3zQA(S'
     'e=zKZy|g*>IWITzMawwCvf@QbzZl?}7GRW#wJ~T#aW(w(=w}#-e$2=beC>p2bE&i?;$EeR$57P=B$Mh{q>kmd*8JlGFkwf7O7gH#eI}4)X0j+ZOX)ExN}5=`&Q)J7Z$XO4h`w91bl2iC<NInds1e`)VJUD~sED#J)+)$mabkU)ba%BH+-cMPHnQ4('
     'KHfX5@LpxHHqa#uyCOx(V@nPsQya}Zbw&VK1hl(xA&fQKheDa!@()Urw`ZibvGX63w34poCsvbFUL_Uad63`O?Jss_wEl%v=nSu?=-h#RWTw4_Z9YofC#lxFVAlklo?(|?(YZUfk><ipwjb;1^A>h99ED1~$*svM%@8QqOj?~!kYtn<xEYo^>Ty66'
     ';s<oPSUFWnyu9ormr4qf7Ey3pcA@cIEW_1^{daup@3olS?Sx?bPM!PRL}66Q#I&gWGKWC8<2uw}(Hf=g9ibT+fbD?~2;6?L+s#{!O$Tk8wm5`-aGb|7>sD|NII(iF8~3-BY_G0twUuwL4VQfO)_}65&U;HVsj?kgbwd+R`JlZn#FwTyRFRf0{@;wJ'
     'NO<~3@c*Ep-foP_%+12gNEN&R=AW^_KU`l+eDoy1dexYX;&T$N%*sO}+K^cBaP-fhzc@~;es4AZc4Z|<BaQlx`5#VM|Lk<;MvSiN+?7>oQcJ0R6?9ZB7z8!dUKWG;cSFD1b@eVS3Vxw~2K*1IPp4csVd@cItpW^BOjS2W{WuHOE=G|nDPJ_49Z+K0'
     '6C!a{J@1&1RfAq_UB)ovr{t1i2keFxAe#OKCf^`jQ%q{UXwz%0Z(6CTcQOfT9wb2>Nf;snY5S^1tOJCWgyB{8WruY_TyDCwr39(3T8wr@p2yW#<x|W{1rFRu4R6*Mjvn=Dre;_-+I(7)Iy;LY?R>sP6Tbul!;C3m?O2_XwfqDqFzMt9aPRm}!dVm#'
     'JczwWz}ShPzojE#thdyXfu=D)!Q6s1<@WNToh<_jU(q+Ka0ge3A$~%Ii@drmk;cR8*f+<#yp@$tG%M?@HfPQ8ysvnriXa>1Xxo77SgNOiH&u03R6VYsl!GaAFBSJmjrCW~eDNVJTx^*Wb7qY%owRGP_>J}K?A0?oRpvRC_WZ!Sj&Qy0!1qRuzo)6u'
     'a<ZBDV~(k~k8tA?ykD&e;AIIJvG3+76-$X2;EFaR3KHgG;055vLVYPxXhZUM%~O^@DV!a>3zpPZft&4^J>g+bJo>jXvnEr}E@oH<KsejTPr8zgc!3WK>)g9Wpy5<%Cf3p<pdw&Y<ao$}gEbY?6?yI%fSscJ!{g`#v<8MG;kCFB_olRU!xesI0RVbl'
     'zM#AHTBfcQzD$|WG9iw@KXtB}hngQhfD^Y`n+tPzDA3ERYdraEy~O$i^K_Gq`rr$2Zg|vlyz)V(S(6{t7W~9TDRAws=XSjof70*Ei)>28WUO!g>(Mu>N8g0vn|}<y`Dysg6>2Nq@JHoF&50(?t;5muo#v7ttvCX+ZPxUR9~2|%1q(Jo#HdD&Gd9K~'
     '{aLPAQR3>_#?8Rx9-Uc)g2KCz`cFJv^2X>k30b|{hylYeq>`AbGxuW28xhUAn#eO1J4>TkNR3{5&C<j2lP2gJF6mOV#9V}~u$1)E-)8I}Q6YwHrz&uj!a^-VC{Hgl@qg7ol-BkeEAYFkn(kP_-*sw4Gg?|`v|_yyDi=W=Nkqv|5~D1K+Meo^K@$S@'
     'mo5*JD6PGDQo^+$1do2R&12_EXUB0(07Jc1m<mI=8w!BPi_2_su^d^42LRXj*OT5>n}4j<#lCG#jf6s*nzF7LpHGUeX<S)>>Hz7wrT<IKs453|9vxw7aPglHOqG5w)jN;}yq2htJu0TEx&>t2jnV|n-y@+ASX5|H@8CqUKIjpm1#Zx|UGvCNxtq)Q'
     'dC}ZZt=%kI3*b_gi>*%Bj+s`byUKfVUi;hUwZ5&M+$F{n#d&Sw5LJt|J2GO5N@bTe;!BJvS6`@sqqh;KvS6}{NZSacv1hE*N+MMW)J&ot54J5UN!)0K_lKPfSzTX}3rUjUK7$eu89uvuMv%he?<~c6d{}eXlavqXHIR?WT_>+xp}wSEK)F?z7Lr}2'
     '1n#KMn`H}I`J*CR1bJux<8|3heCRVN#BOe#LAnWaRC@eu_!al7O?uLaD9f16Rb3UL(0x=G)a2?aUy~4xn58cdkHf>a%pHQ_PjSc|mI6Rn6ZXgqV2I*2Mu;O83k)&kN8G%Inf>p+!}_dy?kQ?tO?~J}BS#jE5*1GwCM(a(Fe+5k;Qv2wb@Z&OSHJOz'
     'vu(Z`){2X%3ha{8<{)ug8w3M0qp~^9w56zX(0Yo3tanVskDtOHuh$9~pw#)**hu^6;oFG!Gg@RRu*O&|my-A}7n@~aIf$kE@KGWq=q_LV)b?8(nyH&0$HSYqQ~@gsH_I|6<#rt|wVhH8X`=yG-&6@Hk&=yr9VW{lUa4bFZ=k7hBU^>f!I+yqDLf97'
     '6!Ft|kaU#U)S2(_kyh?NzBZ?xtMk#RkR#&%RxiEH$tHyDN$+3cYu6C7UA}g0XV6!1yBk&j1)da%mMw*t-b?wP^wg<chAXUg+*FJH^M1B;L2LbZbYsA^VXLRngOTU+?r~=K1f;loI>6Eg+wF6dmBp>v>4(Mv&8TfO$@IC0`&eFs=I1{>Gife0Hy$3a'
     '7xnw%?A7J<KhEEj;CZtkl1>{U*P@BzquEqsLZvrwu2!JPG3_X~2J&8Zs)ClMjfHO`=h$hd8|l`jwXTx=frQ(SIs?T%2J6Me@GFeSl^?fsnXI!qLkE}n>JHXZh5y9;_9?->%?On;Mcdg=1+hn+6ge~s<m+Q0^r5=wsv?;T`NW-Ha#=(cy_Db^na^&i'
     'ak+vRi~toz?J<4GK?6lmtB6@GJ;roUzTLwo#Wv}w=SX33+9mRV`tPJozY(mBS?>-H%@DW}qY@n}VZWRN*#@ZhauQ8rI;pBmZa8kEYB!@URaB~uhn0$nQ7h>pAAU-7^{>-(pRD5^V@O`tOidyFWXb(f<5<O&Ef`c(4Y#)Ke}rL@zJ&+RA0PGwuLbaV'
     'k39W|sEdNd5+ct<v<9XCpRT*co1QN0)n0Ud+~=LexN%8s5vSrQY*$qAG^{mP<e$cI-Lx);fTwHJ2H`wdT>Dgbgw`Cj>j-mE;_KT|f1L@C$0ue|NVA|i!GV{Karw?A!YK?nE#(QjZJnBTztOt1)5^)s3XGqw{Iu5Vq$2iRE`GHqhmfAA@DVGdlTUk_'
     'qfWw}JSj5=FqYIzDQRf(E_FyrI=3CcPl+fqqOb2(KCPWDlUN)^D<_3M_e~tuHf6e#A`eSpmGeV-27>6F6V-`?Jb9|>22`o26V#G|Urev=N06^T2(AtUZ(gQFPE~w3jiA4}?Pc+sHPXM5Th^#(Uh69kpi2|=>a$p_dDY^gb*uyY|LB|1?BllYonmlE'
     'n7yVA=$-D8lgD%dQIPPaM8o(|go-EfCXD8|Z>s;C&mblbI##$N>CV-xg4{uc2R3~<Bl?-T!!VkZ3R11ZY;~TFwu_pFieC+A4o9STs?K^%g+~a4Rhmi48sA36T_ksGVKIs&`y0Dh^iQLyc1C-HPoQ=^;l-yv?($xa$||{xbMFWNwV_R_CprC*?)E<1'
     'i%ZlCu71)~{I#4K8{bc|2DQZBlb!qIyG|$V*oXfmk0`CD2S4BN9IK6jI?tq6bFxj+^wHYvQdMvp=0_f2_nA`Mx>``xpDI=Jg_WjhWt!a3e=Jcjr{<ILguu3Nq+6*zR&!Az3%KS*OF&{A*oJE$vWl0WLgO+KD34l~+o9XbCheVw-JW!%j(r7RnvW~|'
     '(u!q|!WnU?5C(fFgwwB|^M4pKb`9oe_h3%G@?e^b|3rJgWXz-nQO<#4<gyeP#&0-<{4<|>FgVe;@G9f)l`Z=t13W%DkWbXBuZw!}2cMcdXdb#=y@3`egCd@+qGFzg@*pQNDSRw=I^z=}X*GE$Y>feSDkT(l7vW`<1VrH!veOl0^}8+9-lH%GB=;F&'
     'nyk!NAYxw5BW+pOo#Q;+l{0%{9@DB^*J%(hbKVn_L~`Iw)jTZEXf=-;sGopKp<3(KLp+TD2iP5fl{NS4E*L)e<@Kd@z~~X57gT(Pgp7pU`h&Z5ik%kk%o_9tk015=@SpV+INiFuAOw7k-8Hu9+q^uZ6pv0z)x0T47*1;xt*9shMgg5Xf7s3Q52cfI'
     '-e__gGI7%%ce)Z!j1!s-0M}0JV&`_)Dt58+Jm*d)uZA+zGrep5@N<H=gR<ri7GkrJ`$Onf1>%1u>m&wY;~1*646v9N3S%9c<-f9b6(}^q)8!&QE%ll{*+r1eqM|$mk8v%y81s})4n=xluV4@sE&1Yb!XR3u4aDQz<0EEKfz7>trg35)8>fPnc9#x7'
     'nR{{W2Ux_wb~<W}s}nW|Lf)<cWJN22BbizG4xnyRvDCmgAx@I2+%>MoY+V6NLs!_f8RZts^F1Aq4MQsLt4>eFG(9kiYdTCVfa}ljpK1f6gA__{oDW=Myt%9o+2$(NHP5z~u(m@hRBPQWO6938Dw?3vCG(If^dJ!_H{4@z66D~YDUjuz%>Gvu4ti&q'
     '@tDeSs`|uoLlX&!BmPb46TBAk28U4XT+$X3zF;XnR3L|HJCjxgSZp#uSeY@oSr7w3-{5M&DmurRu<@X9J^|3$l?~!1tHEPew*H70LEdg~n;U3C@+sP)=tB7db#-clxd$;GrHkNI-zP|z@2`S5@qMeTkT&Jx1PZ?}%Y-5h4K<0Y&S`X;M-#c#`sQxE'
     '4x4Lkz;bJNMuWKP43AWvS`wN0VVZcV(;p4I->Wl^5772eJW8RTCJ<C4wzGAC)izisH%msbdnN()fmF_N-xeM-b4Q_U5#jF0yM)H=t?$hWU=8hooiX-@Owd<5r+;ul@tDEt{puL(ESN-%6GQY>kH`eHo7A?2zBqe%aiyelYE{U`j2ns%(O)u?maPh)'
     'LEty%XBYm}_1T;2>VDDt9P8a~mQjAg$NrAh&DSq~I<KF{klY2uL_tr1A*sL3+5cb32jpb>)%i$woj)In4|KuoJHDO}u~LY*0eJrG;zC@UU7tTfSrX6wasKSbEAjg53Xkz|4*nYr7pip')),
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
print('ok LATE_STOPS_20270102 applied: the account guard knows of every old stop order at once, and the messages about them are true. No order changes. The installed app does it after the next build, a VPS after its update.')
