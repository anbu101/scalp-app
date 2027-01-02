#!/usr/bin/env python3
# apply_adj_part_fill.py — fence ADJ_PART_FILL_20270102
# (TD-456; DEF-446, DEF-474, DEF-480 to DEF-483). Goes on top of STUCK_STOP_20270101, with or without ONE_READ.
# LIVE, Icarus and Icefield: the extra buy after a stopped leg was filled only in part, or Zerodha did not say how its order ended, and the app dropped it: the units bought
# stayed in the account without a leg, a stop order or an exit. Now they are a leg of that size with its own stop order, and an order without an end is asked about until it has one.
# With it: a close by hand or KILL also takes off what is still to come (adjustments, Icefield's second condor), two closes at once leave nothing open, and a close goes on after a restart.
# Run: python3 apply_adj_part_fill.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'ADJ_PART_FILL_20270102'
PARENTS = {'backend/app/engine/ic/ic_group_manager.py': 'STUCK_STOP_20270101', 'backend/app/engine/ic/ic_engine.py': 'ENTRY_ON_TIME_20270101', 'backend/app/execution/test_no_answer.py': 'NO_ANSWER_20261228', 'backend/app/event_bus/alert_words.py': 'EMBER_F_20270101', 'backend/app/execution/kill_switch.py': 'EMBER_F_20270101', 'backend/app/db/trades_repo.py': 'HA_RESTART_20261225', 'backend/app/trading/paper_lots.py': 'TSG_V2_20261216', 'backend/app/trust/trust_core.py': 'SNX_LOT25_20270101'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_adj_part_fill.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/ic/test_ic_adjust_part.py',
 'backend/app/engine/ic/test_ic_same_strike.py',
 'backend/app/engine/ic/test_ic_later_orders.py',
 'backend/app/engine/ic/test_ic4_icefield.py',
 'backend/app/engine/ic/test_ic_group_manager.py',
 'backend/app/engine/ic/test_ic_account_guard.py',
 'backend/app/engine/ic/test_ic_open_drop_close.py',
 'backend/app/engine/test_entry_on_time.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_fleet_adversarial.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/engine/test_account_guard_fleet.py',
 'backend/app/event_bus/test_alert_words.py',
 'backend/app/execution/test_no_answer.py',
 'backend/app/engine/ic/test_ic_engine_monitor_eod.py',
 'backend/app/execution/test_execution_router_contract.py',
 'backend/app/trading/test_paper_lots.py',
 'backend/app/trust/test_trust_tsg2.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/db/trades_repo.py': [
        ('    # ── IC_GROUPING END ──\n',
         '    # ── IC_GROUPING END ──\n'
         '    entry_time: Optional[int] = None,      # ── ADJ_PART_FILL_20270102 ── None = now; else when it was bought (the app learnt of it later)\n'),
        ('                int(time.time()),\n',
         '                int(entry_time or time.time()),\n'),
        ('                                trade_class=trade_class)\n',
         '                                trade_class=trade_class, candle_ts=entry_time)      # ── ADJ_PART_FILL_20270102 ── + candle_ts\n'),
    ],
    'backend/app/engine/ic/ic_engine.py': [
        ('            return\n'
         '        if adopt:\n',
         '            return\n'
         '        if payload.get("adj_open") and not self.gm.has_open_group():     # ── ADJ_PART_FILL_20270102 ── nothing is open, only a buy is still\n'
         '            write_audit_log(f"[IC][{self.sid}][ENGINE] the condor is closed, a buy of it is still followed (entry_date={entry_date_s})")\n'
         '            return                                                       # asked about: what becomes of it, process_due tells the user\n'
         '        if adopt:\n'),
    ],
    'backend/app/engine/ic/ic_group_manager.py': [
        ('import tempfile\n',
         'import tempfile\n'
         'import copy\n'),
        ('    G_OPEN, G_CLOSING, G_CLOSED, G_ABORTED,\n',
         '    G_OPEN, G_CLOSING, G_CLOSED, G_ABORTED,\n'
         '    G_ENTERING,                    # ── ADJ_PART_FILL_20270102 ──\n'),
        ('ADJ_CHAIN_RETRY_S = 5\n',
         'ADJ_CHAIN_RETRY_S = 5\n'
         '# ── ADJ_PART_FILL_20270102 ── (DEF-446) an adjustment buy that is neither filled nor cancelled: asked again this often, until this minute\n'
         "# of the day (the night's list of legs waits for it)\n"
         'ADJ_FOLLOW_S = 5\n'
         'ADJ_FOLLOW_UNTIL_MIN = 15 * 60 + 55\n'
         'ADJ_HAND_WAIT_S = 60.0           # so long nobody can say what of a buy the user has sold already: then what is there for certain gets its stop order\n'
         'ADJ_EXPIRED_MIN      = 15 * 60 + 30      # an option that expires today is traded until then\n'),
        ('        self._adj_chain_tries: Dict[str, int] = {}  # ── IC_ADJ_CHAIN_RETRY_20261121 ── src -> failed snapshots\n',
         '        self._adj_chain_tries: Dict[str, int] = {}  # ── IC_ADJ_CHAIN_RETRY_20261121 ── src -> failed snapshots\n'
         '        self._adj_open: Dict[str, dict] = {}        # ── ADJ_PART_FILL_20270102 ── src -> the buy that is out, or whose end nobody knows yet\n'
         '        self._adj_lock = threading.RLock()          # (held while bought units join: with their stop order and their row, in one piece)\n'
         '        self._forced = 0                            # (how often everything was closed: nothing is bought on a decision from before that)\n'
         '        self._closing_reason: Optional[str] = None  # (set by a forced close; saved with the session)\n'
         '        self._second_out = False                    # (the orders of the second condor are going out)\n'),
        ('            self._pending_adjust.clear()\n'
         '            core.begin_entry()\n',
         '            self._pending_adjust.clear()\n'
         '            self._adj_open.clear()                   # ── ADJ_PART_FILL_20270102 ──\n'
         '            core.begin_entry()\n'),
        ('                    rt["entry_dead"]["status"], rt["no_answer"] = "NOT CONFIRMED", True\n',
         '                    rt["entry_dead"]["status"], rt["no_answer"] = "NOT CONFIRMED", True\n'
         '                if fills:                            # ── ADJ_PART_FILL_20270102 ── (DEF-474) the parts before this one were bought (sold)\n'
         '                    rt["entry_partial_fills"], rt["slices"] = fills, [int(q) for q, _ in fills]\n'),
        ('            rt["order_ids"].append(oid)\n',
         '            rt["order_ids"].append(oid)\n'
         '            if leg.is_adjust:                        # ── ADJ_PART_FILL_20270102 ── after a restart the app goes on with this order\n'
         '                self._persist_session()\n'),
        ('                    self._alert_stuck(leg, "ENTRY", f"entry order {oid} could not be "\n'
         '                                      f"confirmed filled OR cancelled — check Kite "\n'
         '                                      f"Orders → Open NOW")\n',
         '                    if not leg.is_adjust:            # ── ADJ_PART_FILL_20270102 ── (an adjustment is followed: _follow_adjust)\n'
         '                        self._alert_stuck(leg, "ENTRY", f"entry order {oid} could not be "\n'
         '                                          f"confirmed filled OR cancelled — check Kite "\n'
         '                                          f"Orders → Open NOW")\n'),
        ('                if r.filled_qty > 0 and r.avg_price > 0:\n'
         '                    fills.append((r.filled_qty, r.avg_price))\n',
         '                late = r.filled_qty or (chunk if r.outcome == "FILLED" else 0)\n'
         '                if late > 0:                         # ── ADJ_PART_FILL_20270102 ── (WAS: and a price: units without one were forgotten)\n'
         '                    fills.append((late, r.avg_price if r.avg_price > 0 else limit_px or leg.entry_price))\n'),
        ('                                    f"[LATE_FILL] order={oid} {r.filled_qty}@{r.avg_price}")\n',
         '                                    f"[LATE_FILL] order={oid} {late}@{r.avg_price}")\n'),
        ('            leg.entry_price = sum(q * p for q, p in fills) / total\n',
         '            leg.entry_price = sum(q * p for q, p in fills) / total\n'
         '        if leg.is_adjust:\n'
         '            rt["entry_partial_fills"] = fills        # ── ADJ_PART_FILL_20270102 ── (all of it: _activate_adjust takes it over)\n'),
        ('        if dead is not None and part:\n',
         '        if dead is not None and part:\n'
         '            unsure = (self._rt.get(dead_leg_id) or {}).get("no_answer")      # ── ADJ_PART_FILL_20270102 ── (a later part of this entry; the buy-back clears it)\n'),
        ('                st, _ = self._flatten_live(dead, reason="UNWIND", force=True)\n'
         '            if st != "FLAT" and not t.gone and t.unsure:\n',
         '                st, _ = self._flatten_live(dead, reason="UNWIND", force=True)\n'
         '            if unsure:                         # …and the wing waits for that order as before (_covers_unsure)\n'
         '                self._rt[dead_leg_id]["no_answer"] = True\n'
         '            if st != "FLAT" and not t.gone and t.unsure:\n'),
        ('            self._stop_inflight += 1          # ── IC2_HEDGE_RACE_20261119 ──\n',
         '            self._stop_inflight += 1          # ── IC2_HEDGE_RACE_20261119 ──\n'
         '            closes = self._forced if core.state == G_OPEN else -1      # ── ADJ_PART_FILL_20270102 ── (everything is being closed already: nothing follows)\n'),
        ('            self._short_stop_path_body(leg, ltp_hint, already_filled_at, escalate)\n',
         '            self._short_stop_path_body(leg, ltp_hint, already_filled_at, escalate, closes)\n'),
        ('                              already_filled_at: Optional[float], escalate: bool):\n',
         '                              already_filled_at: Optional[float], escalate: bool, closes: int):\n'),
        ('            status, px = self._flatten_live(leg, reason="SL", force=escalate)\n',
         '            status, px = self._flatten_safe(leg, reason="SL", force=escalate)\n'),
        ('        self._maybe_schedule_second(ts)              # ── IC4_ICEFIELD_20261211 ── H\n',
         '        if not self._closed_since(closes):           # ── ADJ_PART_FILL_20270102 ──\n'
         '            self._maybe_schedule_second(ts)          # ── IC4_ICEFIELD_20261211 ── H\n'
         '            self._closed_since(closes)\n'),
        ('\n'
         '        # ── CONTRACT_LIST_20261229 ── nothing opens on a verdict that is not final: it waits (and the wings with it) until the\n',
         '\n'
         '        for src, w in list(self._adj_open.items()):      # ── ADJ_PART_FILL_20270102 ── (before a new one is bought)\n'
         '            if now_ts >= int(w.get("next") or 0):\n'
         '                self._follow_adjust(src, now_ts)\n'
         '\n'
         '        # ── CONTRACT_LIST_20261229 ── nothing opens on a verdict that is not final: it waits (and the wings with it) until the\n'),
        ('            del self._pending_adjust[src]\n'
         '            self._activate_adjust(src)\n',
         '            closes = self._forced                    # ── ADJ_PART_FILL_20270102 ── (read before it is taken off the list)\n'
         '            if self._pending_adjust.pop(src, None) is not None:\n'
         '                self._activate_adjust(src, closes)\n'),
        ('        if self._pending_adjust or self._carry_committed or any(l.carried for l in open_legs):\n',
         '        if self._pending_adjust or self._adj_open or self._carry_committed or any(l.carried for l in open_legs):     # ── ADJ_PART_FILL_20270102 ── + _adj_open\n'),
        ('                            f"ltp={partner_ltp} at/through cost → MARKET_OUT")\n',
         '                            f"ltp={partner_ltp} at/through cost → MARKET_OUT")\n'
         '            closes = self._forced                    # ── ADJ_PART_FILL_20270102 ──\n'),
        ('            self._maybe_schedule_second(int(time.time()))    # ── IC4_ICEFIELD_20261211 ── H\n',
         '            if not self._closed_since(closes):\n'
         '                self._maybe_schedule_second(int(time.time()))    # ── IC4_ICEFIELD_20261211 ── H\n'
         '                self._closed_since(closes)\n'),
        ('                return\n'
         '            rt["gtt_ids"].remove(gid)\n',
         '                return\n'
         '            self._gtt_off(rt, gid)\n'),
        ('        sec, self._second = self._second, None\n',
         '        sec, self._second, closes = self._second, None, self._forced\n'),
        ('        mode = "paper" if self._paper else "live"\n',
         '        mode = "paper" if self._paper else "live"\n'
         '\n'
         '        def _again() -> bool:                        # ── ADJ_PART_FILL_20270102 ── at the next pass, unless everything was closed meanwhile\n'
         '            self._second = sec\n'
         '            return _skip(CLOSED) if self._closed_since(closes) else False\n'
         '\n'
         '        CLOSED = "everything was closed meanwhile"\n'),
        ('            self._second = sec                       # asked again at the next pass, until its time has passed\n'
         '            write_audit_log(f"{tag} chain snapshot failed — asked again")\n'
         '            return False\n',
         '            write_audit_log(f"{tag} chain snapshot failed — asked again")      # asked again at the next pass, until its time has passed\n'
         '            return _again()\n'),
        ('            if _og_why:\n'
         '                self._second = sec\n'
         '                return False\n',
         '            if _og_why:\n'
         '                return _again()\n'),
        ('                                   where="second condor — retried until its time passes")\n'
         '                self._second = sec\n'
         '                return False\n',
         '                                   where="second condor — retried until its time passes")\n'
         '                return _again()\n'
         '        if self._forced != closes:                   # ── ADJ_PART_FILL_20270102 ── (DEF-481) the last look before the legs are on the book\n'
         '            try:\n'
         '                _bt().LEDGER.unclaim(self.strategy_id, [l.symbol for l in new_legs])\n'
         '            except Exception:\n'
         '                pass\n'
         '            return _skip(CLOSED)\n'),
        ('            except Exception:\n'
         '                pass\n'
         '            try:\n'
         '                order = [i for i in ("L3N", "L4N", "L1N", "L2N") if i in core.legs] + \\\n',
         '            except Exception:\n'
         '                pass\n'
         '            self._second_out = True                  # ── ADJ_PART_FILL_20270102 ──\n'
         '            try:\n'
         '                order = [i for i in ("L3N", "L4N", "L1N", "L2N") if i in core.legs] + \\\n'),
        ('                    leg = core.legs[lid]\n',
         '                    leg = core.legs[lid]\n'
         '                    if self._forced != closes:       # ── ADJ_PART_FILL_20270102 ──\n'
         '                        return self._stop_second(new_legs, entry_ts, closes)\n'),
        ('                        self._unwind_second(lid, ids)\n',
         '                        self._unwind_second(lid, ids, closes)\n'
         '                        self._close_the_rest(closes)\n'),
        ('                    core.leg_filled(lid)\n',
         '                    core.leg_filled(lid)\n'
         '                self._second_out = False\n'
         '                with self._mutex:                    # from here until they have their stop orders and rows no other thread closes them\n'
         '                    late = self._forced != closes\n'
         '                    if not late:\n'
         '                        for leg in new_legs:\n'
         '                            self._rt[leg.leg_id]["joining"] = True\n'
         '                if late:                             # (closed while the last order was out)\n'
         '                    return self._stop_second(new_legs, entry_ts, closes)\n'),
        ('                    rt = self._rt[leg.leg_id]\n'
         '                    self._insert_row(leg, entry_ts, order_id=(rt["order_ids"][0] if rt["order_ids"] else ""))\n'
         '            finally:\n'
         '                try:\n',
         '                    self._book_second(leg, entry_ts)\n'
         '            finally:\n'
         '                self._second_out = False\n'
         '                for leg in new_legs:\n'
         '                    self._rt[leg.leg_id].pop("joining", None)\n'
         '                try:\n'),
        ('                    pass\n'
         '        self._notify_entry(mode, only=ids)\n'
         '        record_alert("IC_SECOND_OPENED",\n'
         '                     f"{self.strategy_id}: second condor sold — "\n'
         '                     + ", ".join(f"{l.leg_id} {l.symbol} @ {l.entry_price:g}" for l in new_legs),\n'
         '                     severity="info", strategy_id=self.strategy_id, mode=mode)\n'
         '        self._persist_session()\n',
         '                    pass\n'
         '        self._persist_session()\n'
         '        self._close_the_rest(closes)                 # ── ADJ_PART_FILL_20270102 ── (everything was closed meanwhile: before the messages)\n'
         '        self._notify_entry(mode, only=ids)\n'
         '        record_alert("IC_SECOND_OPENED",\n'
         '                     f"{self.strategy_id}: second condor sold — "\n'
         '                     + ", ".join(f"{l.leg_id} {l.symbol} @ {l.entry_price:g}" for l in new_legs),\n'
         '                     severity="info", strategy_id=self.strategy_id, mode=mode)\n'),
        ('    def _unwind_second(self, dead_id: str, ids: List[str]) -> None:\n',
         "    # ── ADJ_PART_FILL_20270102 BEGIN ── (DEF-481) everything is closed while the second condor's orders go out. What was opened takes the\n"
         '    # ordinary way of closing: one thread for each leg, its wing stays as long as it is open, and a refused order is tried again.\n'
         '    def _stop_second(self, legs: List[LegCore], entry_ts: int, closes: int) -> bool:\n'
         '        for leg in legs:\n'
         '            self._core.mark_dead(leg.leg_id)         # (only what was not opened)\n'
         '        self._second_out = False\n'
         '        mine = [l for l in legs if l.state in (L_OPEN, L_CLOSED)]\n'
         '        for leg in mine:\n'
         '            self._book_second(leg, entry_ts)\n'
         '        write_audit_log(f"[IC][{self.strategy_id}][SECOND][STOPPED] everything was closed meanwhile — opened by then: {[l.leg_id for l in mine]}")\n'
         '        record_alert("IC_SECOND_SKIPPED", f"{self.strategy_id}: no second condor — everything was closed meanwhile"\n'
         '                     + (f". The {len(mine)} leg(s) that were opened by then are closed too" if mine else ""),\n'
         '                     severity="warning", strategy_id=self.strategy_id, mode="live")\n'
         '        self._close_the_rest(closes)\n'
         '        return False\n'
         '\n'
         '    def _book_second(self, leg: LegCore, entry_ts: int) -> None:\n'
         '        """Its row in the trade book; closed at once when a close on another thread was quicker than the row."""\n'
         '        rt = self._rt[leg.leg_id]\n'
         '        self._insert_row(leg, entry_ts, order_id=(rt["order_ids"][0] if rt["order_ids"] else ""))\n'
         '        if leg.state == L_CLOSED:\n'
         '            self._close_row(leg)\n'
         '\n'
         '    def _close_the_rest(self, closes: int) -> None:\n'
         '        if self._forced != closes:\n'
         '            if self._core.open_legs():\n'
         '                self.force_square_off_all(reason=self._closing_reason or "MANUAL")\n'
         '            else:\n'
         '                self._core.finalize_if_done()\n'
         '                self._after_close_housekeeping()\n'
         '    # ── ADJ_PART_FILL_20270102 END ──\n'
         '\n'
         '    def _unwind_second(self, dead_id: str, ids: List[str], closes: Optional[int] = None) -> None:\n'),
        ('        if self._entry_filled(dead):           # ── SAME_STRIKE_20270101 ── also what an unconfirmed order has filled since\n',
         '        if self._entry_filled(dead):           # ── SAME_STRIKE_20270101 ── also what an unconfirmed order has filled since\n'
         '            unsure = (self._rt.get(dead_id) or {}).get("no_answer")          # ── ADJ_PART_FILL_20270102 ── (as in _unwind_after_dead)\n'),
        ('                st, _ = self._flatten_live(dead, reason="UNWIND", force=True)\n'
         '            if st != "FLAT" and not t.gone:\n',
         '                st, _ = self._flatten_live(dead, reason="UNWIND", force=True)\n'
         '            if unsure:\n'
         '                self._rt[dead_id]["no_answer"] = True\n'
         '            if st != "FLAT" and not t.gone:\n'),
        ('        for leg in filled:\n'
         '            if self._covers_unsure(leg):       # ── NO_ANSWER_20261228 ──\n',
         '        for leg in list(filled):\n'
         '            kept = self._covers_unsure(leg)    # ── NO_ANSWER_20261228 ── (asks Zerodha and tells the user: not under the lock)\n'
         '            with self._mutex:                  # ── ADJ_PART_FILL_20270102 ── (everything is being closed on another thread: what it has begun it ends)\n'
         '                rt = self._rt[leg.leg_id]\n'
         '                busy = leg.state != L_OPEN or rt.get("_exiting") or (closes is not None and self._forced != closes and self._wing_held(leg) and not kept)\n'
         '                if not busy:\n'
         '                    rt["_exiting"] = True\n'
         '            if busy:\n'
         '                filled.remove(leg)\n'
         '                continue\n'
         '            if kept:\n'),
        ('            for _ in range(2):\n'
         '                with _NA.last_try() as t:      # ── NO_ANSWER_20261228 ──\n'
         '                    st, px = self._flatten_live(leg, reason="UNWIND", force=True)\n'
         '                if t.gone:\n'
         '                    st = "FLAT"\n'
         '                if st == "FLAT" or t.unsure:   # (unsure: the user has been told that the app sends no more)\n'
         '                    break\n',
         '            try:\n'
         '                for _ in range(2):\n'
         '                    with _NA.last_try() as t:  # ── NO_ANSWER_20261228 ──\n'
         '                        st, px = self._flatten_live(leg, reason="UNWIND", force=True)\n'
         '                    if t.gone:\n'
         '                        st = "FLAT"\n'
         '                    if st == "FLAT" or t.unsure:   # (unsure: the user has been told that the app sends no more)\n'
         '                        break\n'
         '            except BaseException:\n'
         '                rt["_exiting"] = False\n'
         '                raise\n'),
        ('    def _activate_adjust(self, src_leg_id: str):\n',
         '    def _activate_adjust(self, src_leg_id: str, closes: Optional[int] = None):\n'
         '        """closes: how often everything had been closed when this adjustment came up (ADJ_PART_FILL_20270102)."""\n'
         '        closes = self._forced if closes is None else closes\n'),
        ('            write_audit_log(f"[IC][{self.strategy_id}][ADJ] the settings cannot be read — {src_leg_id} again in {ADJ_CHAIN_RETRY_S}s")\n',
         '            write_audit_log(f"[IC][{self.strategy_id}][ADJ] the settings cannot be read — {src_leg_id} again in {ADJ_CHAIN_RETRY_S}s")\n'
         '            self._closed_since(closes)               # ── ADJ_PART_FILL_20270102 ──\n'),
        ('            expiry, _chain_err = None, f"CHAIN_FAIL {e!r}"\n',
         '            expiry, _chain_err = None, f"CHAIN_FAIL {e!r}"\n'
         '        if self._forced != closes:                   # ── ADJ_PART_FILL_20270102 ── everything was closed while the prices were fetched\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][ADJ][CLOSED] {src_leg_id} — everything was closed meanwhile → not bought")\n'
         '            return\n'),
        ('                                f"{_chain_err} — retry {_n}/{ADJ_CHAIN_RETRIES} in {ADJ_CHAIN_RETRY_S}s")\n',
         '                                f"{_chain_err} — retry {_n}/{ADJ_CHAIN_RETRIES} in {ADJ_CHAIN_RETRY_S}s")\n'
         '                self._closed_since(closes)           # ── ADJ_PART_FILL_20270102 ──\n'),
        ('        entry_ts = int(time.time())\n'
         '\n',
         '        entry_ts = int(time.time())\n'
         '        w = self._adj_open[src_leg_id] = {           # ── ADJ_PART_FILL_20270102 ── noted (LIVE: and saved) before the order goes out: _follow_adjust\n'
         '            "leg": leg, "rt": {k: v for k, v in self._rt[aid].items() if k not in ("slices", "order_ids", "gtt_ids")}, "slices": list(slices),\n'
         '            "ids": self._rt[aid]["order_ids"], "seen": {}, "taken": {}, "entry_ts": entry_ts, "day": now.strftime("%Y-%m-%d"), "out": True}\n'
         '        if self._paper or self._forced != closes:    # (paper: nothing to follow. Or everything was closed: the last look before the order)\n'
         '            self._adj_open.pop(src_leg_id)\n'
         '        if self._forced != closes:\n'
         '            self._rt.pop(aid, None)\n'
         '            return\n'
         '\n'),
        ('            except Exception:\n'
         '                pass\n'
         '            try:\n'
         "                with _adjustment():                    # ── ACCOUNT_GUARD_20261224 ── a running trade's own buy: always allowed\n",
         '            except Exception:\n'
         '                pass\n'
         '            # ── ADJ_PART_FILL_20270102 ── (DEF-446) WAS: anything but a complete fill dropped the adjustment, and with it the units that were\n'
         '            # bought. What is bought is a leg; an order whose end nobody knows yet is followed until it has one (_adj_open).\n'
         '            try:\n'
         '                self._persist_session()\n'
         "                with _adjustment():                    # ── ACCOUNT_GUARD_20261224 ── a running trade's own buy: always allowed\n"),
        ('                if ok:\n'
         '                    core.add_adjust_leg(leg)           # our own state now shows the leg\n'
         '            finally:\n'
         '                try:\n'
         "                    _bt().LEDGER.release(self.strategy_id, {leg.symbol: 1})   # ── LEDGER_BOOT_20261115 ── only the adjustment's\n"
         '                    _bt().LEDGER.unclaim(self.strategy_id, [leg.symbol])    # ── OPEN_GUARD_20261217 ──\n',
         '                rt = self._rt[aid]\n'
         '                w["seen"] = {str(o): [int(q), float(p or 0)] for o, (q, p) in zip(w["ids"], rt.get("entry_partial_fills") or [])}\n'
         '                w["open"], over = rt.get("entry_open"), ok or not rt.get("entry_open")\n'
         '                w["unknown"] = bool((rt.get("entry_dead") or {}).get("unknown"))      # (the last order had no answer: no_answer.py stays with it)\n'
         '            finally:\n'
         '                w["out"] = False                       # (from here on other threads may look at it too)\n'
         '                self._rt.pop(aid, None)\n'
         '                try:\n'
         "                    _bt().LEDGER.release(self.strategy_id, {leg.symbol: 1})   # ── LEDGER_BOOT_20261115 ── only the adjustment's\n"),
        ('            if not ok:\n'
         '                self._rt.pop(aid, None)\n'
         '                write_audit_log(f"[IC][{self.strategy_id}][ADJ][LIVE][DEAD] {aid} entry failed → dropped")\n'
         '                record_alert("IC_ADJ_DROPPED",\n'
         '                             f"{self.strategy_id} adjustment {aid} entry failed — dropped",\n'
         '                             severity="error", strategy_id=self.strategy_id, mode="live")\n'
         '                return\n'
         '            # ── IC_FILL_ANCHOR_20261102 ── SL/TP off the CONFIRMED FILL (was:\n'
         '            # the pick LTP, "fill-independent"). 2026-11-02 L2·ADJ: picked at\n'
         "            # 91.20, bought at 88.30 → SL 63.84 / TP 182.40 vs the backtest's\n"
         '            # 61.42 / 175.50 off its own entry; anchored on the fill: 61.81 / 176.60.\n'
         '            self._anchor_on_fill(leg)\n'
         '            self._protect_adjust_long(leg)\n'
         '            self._insert_row(leg, entry_ts, order_id=(\n'
         '                self._rt[aid]["order_ids"][0] if self._rt[aid]["order_ids"] else ""))\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][ADJ][LIVE] {aid} {leg.symbol}@{leg.entry_price} "\n'
         '                            f"qty={qty} sl={leg.sl} tp={leg.tp} "\n'
         '                            f"gtts={self._rt[aid][\'gtt_ids\']}")\n'
         '\n'
         '        try:\n',
         '            self._take_over(src_leg_id, w, fresh=True)\n'
         '            if over:\n'
         '                self._end_follow(src_leg_id, w)\n'
         '            else:\n'
         '                w["next"], w["told"] = entry_ts + ADJ_FOLLOW_S, self._clock()\n'
         '                self._hold_claim(w)\n'
         '                self._persist_session()\n'
         '                self._adjust_unsure(w)\n'
         '            return\n'
         '        self._say_adjust(leg)\n'
         '\n'
         '    # ── ADJ_PART_FILL_20270102 BEGIN ── (TD-456, DEF-446) what an adjustment buy has bought is a leg of the condor, however its order ended.\n'
         '    # self._adj_open[src], from before the order until its end is known, also over a restart: leg = what was ordered; rt = what every leg made\n'
         '    # of it starts with; slices / ids = the orders; seen = {order: [units, price]}, bought for certain; taken = what of it is a leg already.\n'
         '    def _take_over(self, src: str, w: dict, fresh: bool = False, last: bool = False) -> Optional[bool]:\n'
         '        """What is bought for certain and is not a leg yet becomes one: with its stop order at Zerodha, its row and its message. A later part of\n'
         '        the same buy is a leg of its own (L1A, L1AA, …). When everything was closed meanwhile (w["sell"]: KILL, by hand), it is sold at once.\n'
         '        None: of some of it nobody can say now whether the user has sold it already; look again (last: there is no next look)."""\n'
         '        def news():\n'
         '            out = []\n'
         '            for oid, (q, px) in list(w["seen"].items()):\n'
         '                q0, p0 = w["taken"].get(oid) or (0, 0.0)\n'
         '                if q > q0:\n'
         '                    px = px or w["leg"].entry_price\n'
         '                    out.append((oid, q - q0, (q * px - q0 * (p0 or px)) / (q - q0), px))\n'
         '            return out\n'
         '        todo = news()\n'
         '        if not todo or self._core is None:\n'
         '            return False\n'
         '        o, now = w["leg"], _now_ist()\n'
         '        # learnt only after its contract had stopped trading: no leg that nobody could sell\n'
         '        gone = not fresh and bool(o.expiry) and (o.expiry, ADJ_EXPIRED_MIN) <= (now.strftime("%Y-%m-%d"), _min_of_day(now))\n'
         '        hand, ids = (0, []) if fresh or gone else self._sold_by_hand(w, sum(q for _, q, _, _ in todo))\n'
         '        seen, wait = todo, hand is None\n'
         '        if wait:\n'
         '            since, sure = w.setdefault("since", self._clock()), ids\n'
         '            if not last and self._clock() - since < ADJ_HAND_WAIT_S:\n'
         '                return None\n'
         '            # not longer without a stop order, as far as they are there for certain (sure); the others wait on, or the user is told at the end of the day\n'
         '            hand, ids, todo, left = 0, [], [], (sum(q for _, q, _, _ in seen) if sure is None and last else sure or 0)\n'
         '            for oid, q, price, px in seen:\n'
         '                if left > 0:\n'
         '                    todo.append((oid, min(q, left), price, px))\n'
         '                    left -= q\n'
         '            wait = [x[:2] for x in todo] != [x[:2] for x in seen]\n'
         '            if not todo:\n'
         '                return None\n'
         '        else:\n'
         '            w.pop("since", None)\n'
         '        with self._adj_lock:\n'
         '            if news() != seen:\n'
         '                return False                         # another thread was quicker\n'
         '            qty = sum(q for _, q, _, _ in todo)\n'
         '            for oid, q, price, px in todo:           # (how many, and the average price of just those)\n'
         '                q0, p0 = w["taken"].get(oid) or (0, 0.0)\n'
         '                w["taken"][oid] = [int(q0) + q, (q0 * (p0 or px) + q * price) / (q0 + q)]\n'
         '            if ids:\n'
         '                _bt().claim_orders(ids)              # (they have served: no later look takes them for the sale of the rest)\n'
         '            if gone or hand >= qty:\n'
         '                self._persist_session()\n'
         '            else:\n'
         '                aid = f"{src}A"\n'
         '                while aid in self._core.legs:\n'
         '                    aid += "A"                       # (the trade book knows an adjustment by the A at the end)\n'
         '                leg = LegCore.from_carry(dict(o.to_carry(), leg_id=aid, qty=qty - hand, entry_price=sum(q * p for _, q, p, _ in todo) / qty))\n'
         '                leg.carried = False\n'
         '                rt = self._rt[aid] = dict(copy.deepcopy(w["rt"]), order_ids=[x for x, _, _, _ in todo], gtt_ids=[], joining=True,\n'
         '                                          slices=slice_qty(leg.qty, self._freeze_qty(self._cfg()), self._lot_size(self._cfg())) if hand or wait else [q for _, q, _, _ in todo])\n'
         '                try:                                 # (saved after each step: a restart in between neither takes them twice nor places a second stop order)\n'
         '                    self._core.add_adjust_leg(leg)\n'
         '                    self._persist_session()\n'
         '                    # ── IC_FILL_ANCHOR_20261102 ── SL/TP off the CONFIRMED FILL (was:\n'
         '                    # the pick LTP, "fill-independent"). 2026-11-02 L2·ADJ: picked at\n'
         "                    # 91.20, bought at 88.30 → SL 63.84 / TP 182.40 vs the backtest's\n"
         '                    # 61.42 / 175.50 off its own entry; anchored on the fill: 61.81 / 176.60.\n'
         '                    self._anchor_on_fill(leg)\n'
         '                    self._protect_adjust_long(leg)\n'
         '                    self._persist_session()\n'
         '                    self._insert_row(leg, w["entry_ts"], late=not fresh, order_id=rt["order_ids"][0])\n'
         '                finally:\n'
         '                    rt["joining"] = False            # (_close_leg leaves it alone until here)\n'
         '                write_audit_log(f"[IC][{self.strategy_id}][ADJ][LIVE] {aid} {leg.symbol}@{leg.entry_price} "\n'
         '                                f"qty={leg.qty} sl={leg.sl} tp={leg.tp} gtts={rt[\'gtt_ids\']}")\n'
         '        joined = not gone and hand < qty\n'
         '        if joined and w.get("sell"):\n'
         '            self.force_square_off_all(reason=w["sell"])            # (before the messages: Telegram may take its time)\n'
         '        if hand:\n'
         '            self._tell("IC_ADJ_BY_HAND", f"{self.strategy_id}: {hand} of the {qty} {o.symbol} that the adjustment {o.leg_id} had bought were already sold in Kite, not by the "\n'
         '                       f"app. The app does not count them: take their result from Kite." + (f" It goes on with the other {qty - hand}." if hand < qty else ""), o)\n'
         '        if gone:\n'
         '            self._tell("IC_ADJ_EXPIRED", f"{self.strategy_id}: {qty} {o.symbol} ({o.leg_id}) were bought, and the app learnt of it only after the option had stopped trading. "\n'
         '                       f"They cannot be sold any more: the exchange settles them. Take the result from Kite.", o)\n'
         '        if joined:\n'
         '            self._say_adjust(leg)\n'
         '            if w.get("sell") and leg.state == L_OPEN:              # (everything was closed in just these seconds)\n'
         '                self.force_square_off_all(reason=w["sell"])\n'
         '        return None if wait else joined\n'
         '\n'
         '    def _end_follow(self, src: str, w: dict, over: bool = True) -> None:\n'
         '        """Nobody asks about this buy any more: it is over, or the day is (over=False)."""\n'
         '        with self._adj_lock:\n'
         '            if self._adj_open.get(src) is not w:\n'
         '                return                               # another thread was quicker\n'
         '            self._adj_open.pop(src)\n'
         '            try:\n'
         '                _bt().LEDGER.unclaim(self.strategy_id, [w["leg"].symbol])    # ── OPEN_GUARD_20261217 ──\n'
         '            except Exception:\n'
         '                pass\n'
         '            self._after_close_housekeeping()         # (saves; a condor that is closed and waits for nothing any more clears its file)\n'
         '        o, known, wanted = w["leg"], sum(q for q, _ in w["taken"].values()), sum(int(c) for c in w["slices"])\n'
         '        more = sum(int(q) for q, _ in w["seen"].values()) - known\n'
         '        write_audit_log(f"[IC][{self.strategy_id}][ADJ][END] {o.leg_id} {o.symbol} bought={known} of {wanted} over={over}")\n'
         '        sold = " They are sold, because everything was closed." if w.get("sell") else ""\n'
         '        if more > 0:\n'
         '            self._tell("IC_ADJ_UNKNOWN", f"{self.strategy_id}: until the end of the day nobody could say how the order for {o.symbol} ({o.leg_id}) ended for {more} of {wanted} units: they were bought, "\n'
         '                       f"but Zerodha\'s lists do not show whether they are still in the account. The app does not watch these {more}, and there is no stop order on them. "\n'
         '                       f"Look at Positions in Kite and sell there what the app does not show.", o)\n'
         '        elif not over:\n'
         '            self._tell("IC_ADJ_UNKNOWN", f"{self.strategy_id}: until the end of the day nobody could say how the order {w.get(\'open\') or \'\'} for {o.symbol} ({o.leg_id}, BUY {wanted}) "\n'
         '                       f"ended. {known} are known to be bought, and the app has taken care of them; it does not watch what may have been bought besides. "\n'
         '                       f"Look at Positions in Kite and sell there what the app does not show.", o)\n'
         '        elif not known:\n'
         '            record_alert("IC_ADJ_DROPPED", f"{self.strategy_id} adjustment {o.leg_id} entry failed, nothing was bought — dropped",\n'
         '                         severity="error", strategy_id=self.strategy_id, mode="live")\n'
         '        elif known < wanted:\n'
         '            rest = ("nobody can say yet whether the rest was bought too: look at Orders and Positions in Kite" if w.get("unknown") else "the rest of the order was not filled")\n'
         '            record_alert("IC_ADJ_PART", f"{self.strategy_id}: the adjustment {o.leg_id} bought {known} of {wanted} {o.symbol}, {rest}."\n'
         '                         + (sold or f" The app treats these {known} like a complete adjustment, with their own stop."),\n'
         '                         severity="warning", strategy_id=self.strategy_id, symbol=o.symbol, mode="live")\n'
         '\n'
         '    def _say_adjust(self, leg: LegCore) -> None:\n'
         '        try:\n'),
        ('                "symbol": leg.symbol, "side": aid,\n',
         '                "symbol": leg.symbol, "side": leg.leg_id,\n'),
        ('                     f"{self.strategy_id} adjustment {aid}: BUY {leg.symbol} @ {leg.entry_price}",\n',
         '                     f"{self.strategy_id} adjustment {leg.leg_id}: BUY {leg.symbol} @ {leg.entry_price}",\n'),
        ('        self._persist_session()   # IC_RESTART\n'
         '\n',
         '        self._persist_session()   # IC_RESTART\n'
         '\n'
         '    def _tell(self, code: str, msg: str, leg: LegCore) -> None:\n'
         '        record_alert(code, msg, severity="error", strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")\n'
         '        try:\n'
         '            notify_critical({"message": msg, "severity": "error"})\n'
         '        except Exception:\n'
         '            pass\n'
         '\n'
         '    def _adjust_unsure(self, w: dict) -> None:\n'
         '        o, known = w["leg"], sum(q for q, _ in w["taken"].values())\n'
         '        more = sum(int(q) for q, _ in w["seen"].values()) - known\n'
         '        if more > 0:\n'
         '            self._tell("IC_ADJ_OPEN", f"{self.strategy_id}: nobody can say yet how the order for {o.symbol} ({o.leg_id}) ended for {more} units: they were bought, but Zerodha\'s lists do not "\n'
         '                       f"show whether all of them are still in the account. So far {\'they are not sold\' if w.get(\'sell\') else \'there is no stop order on them\'}. The app goes on asking. "\n'
         '                       f"Look at Positions in Kite.", o)\n'
         '            return\n'
         '        care = ("sells what it has bought, because everything was closed" if w.get("sell") else "takes over what it has bought, with a stop order")\n'
         '        self._tell("IC_ADJ_OPEN", f"{self.strategy_id}: nobody can say yet how the order {w.get(\'open\') or \'\'} for {o.symbol} ({o.leg_id}, BUY {sum(int(c) for c in w[\'slices\'])}) ended: "\n'
         '                   f"neither filled nor cancelled. {known} are known to be bought so far. The app goes on asking and {care}. Look at Orders in Kite.", o)\n'
         '\n'
         '    def _hold_claim(self, w: dict) -> None:\n'
         '        """Meanwhile the option counts as this strategy\'s for the others (a claim runs out by itself: renewed at every look)."""\n'
         '        rest = sum(int(c) for c in w["slices"]) - sum(q for q, _ in w["taken"].values())\n'
         '        try:\n'
         '            _bt().LEDGER.claim(w["leg"].symbol, self.strategy_id, "BUY", max(1, rest))\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][ADJ][CLAIM_ERR] {w[\'leg\'].symbol} {e!r}")\n'
         '\n'
         '    def _adjust_look(self, w: dict, patience: float) -> bool:\n'
         '        """Are all orders of this buy over? What each has bought goes into w["seen"]. One that still works is cancelled."""\n'
         '        leg = w["leg"]\n'
         '        if w.get("lost"):                            # the app was ended while the order was out: was one sent whose number is not noted?\n'
         '            book = _bt().read_orders(self.executor)\n'
         '            if book is None:\n'
         '                return False\n'
         '            owners = _bt().order_owners()\n'
         '            for o in book:\n'
         '                oid, t = str(o.get("order_id") or ""), _fill_pick().order_ts(o)\n'
         '                if (oid and oid not in w["ids"] and str(o.get("tradingsymbol") or "") == leg.symbol and str(o.get("transaction_type") or "").upper() == "BUY"\n'
         '                        and (_bt()._app_tag(o) or oid in owners) and (owners.get(oid) or (self.strategy_id, True))[0] == self.strategy_id\n'
         '                        and t is not None and t >= w["entry_ts"] - 2):\n'
         '                    w["ids"].append(oid)\n'
         '            w["lost"] = False\n'
         '        over = True\n'
         '        for n, oid in enumerate(list(w["ids"])):\n'
         '            try:\n'
         '                i = self.executor.get_order_fill(str(oid)) or {}\n'
         '            except Exception:\n'
         '                i = {}\n'
         '            st, q, px = str(i.get("status") or "").upper(), int(i.get("filled_qty") or 0), float(i.get("avg_price") or 0)\n'
         '            if st != "COMPLETE" and st not in _DEAD_ORDER_STATUSES:\n'
         '                r = drive_exit_order(self.executor, str(oid), symbol=leg.symbol, side="BUY", chase_s=0, settle_s=patience, repeg=False,\n'
         '                                     log=write_audit_log, sleep=self._sleep, clock=self._clock)\n'
         '                if r.outcome == "UNRESOLVED":\n'
         '                    over, w["open"] = False, str(oid)\n'
         '                st, q, px = str(r.status or "").upper(), r.filled_qty, r.avg_price\n'
         '            if st == "COMPLETE" and not q and n < len(w["slices"]):\n'
         '                q = int(w["slices"][n])\n'
         '            if q > int((w["seen"].get(str(oid)) or [0])[0]):\n'
         '                w["seen"][str(oid)] = [q, px]\n'
         '        return over\n'
         '\n'
         '    def _sold_by_hand(self, w: dict, qty: int):\n'
         '        """(how many of these `qty` units the user has already sold in Kite, by which orders): the account has fewer, and sales that are not\n'
         "        the app's explain it. (The positions alone are no proof: they can lag behind a fill.) On them no stop order may go: it would open a short.\n"
         '        (None, n): that cannot be told now; n of them are there for certain, beside what the legs hold (None: not known either)."""\n'
         '        leg, bt = w["leg"], _bt()\n'
         '        try:\n'
         '            there = self._observed_qty(leg)\n'
         '            both = there is None and bt.LEDGER.shared(leg.symbol, self.strategy_id)      # (another strategy is in the option too)\n'
         '            if there is None and not both:\n'
         '                return None, None\n'
         '            on = [l for l in self._core.open_legs() if l.symbol == leg.symbol and not l.is_short]\n'
         '            mine = sum(l.qty for l in on)\n'
         "            if both:                                 # (what is left for this strategy when the others' units are taken off)\n"
         '                there = bt.lots_left(self.executor, leg.symbol, self.strategy_id, False)\n'
         '                if there is None:\n'
         '                    return None, None\n'
         '            short = mine + qty - there\n'
         '            if short <= 0:\n'
         '                return 0, []\n'
         '            lot = max(1, self._lot_size(self._cfg()))\n'
         '            sure = max(0, min(qty, there - mine)) // lot * lot\n'
         '            # a stop order of a part that is a leg already may have fired, and the stop monitor has not booked it yet: its sale is no sale by hand\n'
         '            gtts, book = bt.read_gtts(self.executor), bt.read_orders(self.executor)\n'
         '            if gtts is None or book is None:\n'
         '                return None, sure\n'
         '            own, fired, sold = {str(g) for l in on for g in self._rt[l.leg_id].get("gtt_ids") or []}, set(), 0\n'
         '            for g in gtts:\n'
         '                res = [o.get("result") or {} for o in g.get("orders") or []]\n'
         '                names = {str(i) for i in ((r.get("order_result") or {}).get("order_id") or r.get("order_id") for r in res) if i}\n'
         '                if str(g.get("id")) in own:          # (the user can have stop orders of their own in this option: those are sales by hand)\n'
         '                    fired |= names\n'
         '                    if (not names and str(g.get("status") or "").lower() == "triggered"\n'
         '                            and not any(str((r.get("order_result") or {}).get("status") or "").lower() == "failed" for r in res)):\n'
         '                        return None, sure            # (it does not name its order yet)\n'
         '                    sold += sum(int(o.get("filled_quantity") or 0) for o in book if str(o.get("order_id")) in names)\n'
         '            # what closed a part that is not open any more is booked already: no sale by hand either\n'
         '            past = [self._rt.get(l.leg_id) or {} for l in self._core.legs.values() if l.symbol == leg.symbol and l not in on]\n'
         '            done = {str(i) for rt in past for i in [*str(rt.get("exit_order_id") or "").split(","), *(rt.get("exit_fill_oids") or [])] if i}\n'
         '            if both:\n'
         '                if sold:\n'
         '                    return None, sure                # (the stop monitor books it at its next look; then the rest can be told)\n'
         '                n = int(bt.closed_outside(self.executor, leg.symbol, self.strategy_id, False, want=mine + qty, entry_ts=w["entry_ts"],\n'
         '                                          entry_order_id=(w["ids"] or [None])[0], own_ids=done)[0])\n'
         '                return (min(qty, n), []) if n else (None, sure)      # (0: not proven, which is not the same as nothing sold)\n'
         '            ours = bt.app_order_ids() | fired | done\n'
         '            hand = [o for o in book if str(o.get("tradingsymbol") or "") == leg.symbol and str(o.get("transaction_type") or "").upper() == "SELL"\n'
         '                    and int(o.get("filled_quantity") or 0) and str(o.get("order_id")) not in ours and not bt._app_tag(o)\n'
         '                    and (_fill_pick().order_ts(o) or 0) >= w["entry_ts"]]\n'
         '            return max(0, min(sum(int(o["filled_quantity"]) for o in hand), short - sold, qty)), [str(o["order_id"]) for o in hand]\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][ADJ][HAND_ERR] {leg.symbol} {e!r}")\n'
         '            return 0, []\n'
         '\n'
         '    def _follow_adjust(self, src: str, now_ts: int, patience: float = 0.0) -> None:\n'
         '        """One more look at an adjustment buy that had no end."""\n'
         '        w = self._adj_open.get(src)\n'
         '        if w is None or w.get("out") or self._core is None:\n'
         '            return\n'
         '        now = _now_ist()\n'
         '        old = w["day"] != now.strftime("%Y-%m-%d")   # (Zerodha lists the orders of today only)\n'
         '        last = old or _min_of_day(now) >= ADJ_FOLLOW_UNTIL_MIN\n'
         '        over = not old and self._adjust_look(w, patience)\n'
         '        clear = old or self._take_over(src, w, last=last) is not None\n'
         '        if last or (over and clear):\n'
         '            self._end_follow(src, w, over)\n'
         '            return\n'
         '        w["next"] = now_ts + ADJ_FOLLOW_S\n'
         '        self._hold_claim(w)\n'
         '        if self._clock() - float(w.get("told") or 0) >= _EXIT_REALERT_S:\n'
         '            w["told"] = self._clock()\n'
         '            self._adjust_unsure(w)\n'
         '\n'
         '    def _look_once_more(self) -> None:\n'
         '        """Everything is closed: one patient look at a buy that is still followed (one: the next tries of a close come every 20 seconds)."""\n'
         '        for src, w in list(self._adj_open.items()):\n'
         '            if not w.get("waited") and not w.get("out"):\n'
         '                w["waited"] = True\n'
         '                self._follow_adjust(src, int(time.time()), patience=6.0)\n'
         '    # ── ADJ_PART_FILL_20270102 END ──\n'
         '\n'),
        ('            if self._rt[leg_id].get("_exiting"):\n',
         '            if self._rt[leg_id].get("_exiting") or self._rt[leg_id].get("joining"):      # ── ADJ_PART_FILL_20270102 ── + joining (_take_over)\n'),
        ('            status, px = self._flatten_live(leg, reason=reason, force=force,\n',
         '            status, px = self._flatten_safe(leg, reason=reason, force=force,\n'),
        ('\n'
         '    def force_square_off_all(self, reason: str = "EOD") -> int:\n',
         '\n'
         '    def _drop_pendings(self, why: str) -> None:      # ── ADJ_PART_FILL_20270102 ──\n'
         '        self._pending_adjust.clear()\n'
         '        self._pending_mtc.clear()\n'
         '        self._cancel_second(why)                     # ── IC4_ICEFIELD_20261211 ── (DEF-481: also of a condor that is closed by now)\n'
         '\n'
         '    def _closed_since(self, closes: int) -> bool:    # ── ADJ_PART_FILL_20270102 ──\n'
         '        """Was everything closed since `closes` was read? Then nothing stays on the list. (Asked AFTER something was put there: the close\n'
         '        counts first and clears the list last, so one of the two always sees the other.)"""\n'
         '        if self._forced == closes:\n'
         '            return False\n'
         '        self._drop_pendings("everything was closed meanwhile")\n'
         '        return True\n'
         '\n'
         '    def force_square_off_all(self, reason: str = "EOD") -> int:\n'),
        ('        """MTM / MANUAL / legacy-EOD — flatten everything, shorts first."""\n',
         '        """MTM / MANUAL / legacy-EOD — flatten everything, shorts first."""\n'
         '        with self._mutex:                        # ── ADJ_PART_FILL_20270102 ── nothing is bought after this on a decision from before it\n'
         '            self._forced += 1\n'
         '            if self._core is not None and self._core.state == G_OPEN:\n'
         '                self._core.state, self._closing_reason = G_CLOSING, reason\n'
         '        self._drop_pendings(f"square-off {reason}")\n'
         '        for w in list(self._adj_open.values()):\n'
         '            w["sell"] = reason                   # what it has bought is sold as soon as that is known (_take_over)\n'),
        ('        core = self._core\n'
         '        if core is None or core.state not in (G_OPEN, G_CLOSING):\n'
         '            return 0\n'
         '        with self._mutex:\n',
         '        core = self._core\n'
         '        if core is None or core.state not in (G_OPEN, G_CLOSING):\n'
         '            self._after_close_housekeeping()\n'
         '            self._look_once_more()\n'
         '            return 0\n'
         '        with self._mutex:\n'),
        ('        self._closing_reason = reason            # ── IC_EXIT_CONFIRM_20261026 ──\n'
         '        self._cancel_second(f"square-off {reason}")   # ── IC4_ICEFIELD_20261211 ──\n',
         '        self._closing_reason = reason            # ── IC_EXIT_CONFIRM_20261026 ──\n'
         '        self._persist_session()\n'),
        ('        legs = sorted(core.open_legs(), key=lambda l: (0 if l.is_short else 1, l.leg_id))\n'
         '        n = 0\n',
         '        legs = sorted(core.open_legs(), key=lambda l: (0 if l.is_short else 1, l.leg_id))\n'
         '        n, tried = 0, set()\n'),
        ('                continue\n'
         '            if self._close_leg(leg.leg_id, reason=reason, force=True):\n'
         '                n += 1\n'
         '        core.finalize_if_done()\n',
         '                continue\n'
         '            if not self._rt[leg.leg_id].get("joining"):\n'
         '                tried.add(leg.leg_id)\n'
         '            if self._close_leg(leg.leg_id, reason=reason, force=True):\n'
         '                n += 1\n'
         '                self._persist_session()          # ── ADJ_PART_FILL_20270102 ── (ended in the middle: the next start knows what is closed already)\n'
         '        with self._adj_lock:                     # ── ADJ_PART_FILL_20270102 ── an adjustment was joining: it has its stop order and its row now.\n'
         '            pass                                 # (Last: the sold legs above do not wait for it.)\n'
         '        for leg in [l for l in core.open_legs() if l.is_adjust and l.leg_id not in tried]:\n'
         '            if self._close_leg(leg.leg_id, reason=reason, force=True):\n'
         '                n += 1\n'
         '        self._drop_pendings(f"square-off {reason}")      # (a stop that was booked while all this was closed has armed them again)\n'
         '        core.finalize_if_done()\n'),
        ('        self._after_close_housekeeping()\n'
         '        write_audit_log(f"[IC][{self.strategy_id}][SQUAREOFF] reason={reason} closed={n} state={core.state}")\n',
         '        self._after_close_housekeeping()\n'
         '        self._look_once_more()\n'
         '        write_audit_log(f"[IC][{self.strategy_id}][SQUAREOFF] reason={reason} closed={n} state={core.state}")\n'),
        ('            return 0\n'
         '        targets.sort(key=lambda l: (0 if l.is_short else 1, l.leg_id))\n',
         '            return 0\n'
         '        # ── ADJ_PART_FILL_20270102 ── nothing is bought any more, and what a buy that hangs still brings is sold at once\n'
         '        self._forced += 1\n'
         '        self._drop_pendings("expiry day 15:28")\n'
         '        for w in list(self._adj_open.values()):\n'
         '            w["sell"] = w.get("sell") or "EOD"\n'
         '        targets.sort(key=lambda l: (0 if l.is_short else 1, l.leg_id))\n'),
        ('            return True\n'
         '        if self._pending_mtc or self._pending_adjust:\n',
         '            return True\n'
         '        for src in list(self._adj_open):         # ── ADJ_PART_FILL_20270102 ── what a buy without an end has bought belongs on this list\n'
         '            self._follow_adjust(src, int(time.time()), patience=6.0)\n'
         '        if self._adj_open:                       # (the engine asks again; at 15:55 _follow_adjust ends it)\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][CARRY] waits for the end of the order for {[w[\'leg\'].symbol for w in self._adj_open.values()]}")\n'
         '            return False\n'
         '        if self._pending_mtc or self._pending_adjust:\n'),
        ('                self._pending_adjust.clear()\n'
         '            except Exception as e:\n',
         '                self._pending_adjust.clear()\n'
         '                self._adj_open.clear()               # ── ADJ_PART_FILL_20270102 ──\n'
         '            except Exception as e:\n'),
        ('            return\n'
         '        if core.state in (G_CLOSED, G_ABORTED):\n',
         '            return\n'
         '        if core.state == G_ENTERING:                 # ── ADJ_PART_FILL_20270102 ── (a close in the middle of the entry: the entry saves itself once it is done)\n'
         '            return\n'
         '        if core.state in (G_CLOSED, G_ABORTED) and not self._adj_open:     # ── ADJ_PART_FILL_20270102 ── + _adj_open\n'),
        ('            "pending_adjust": dict(self._pending_adjust),\n',
         '            "pending_adjust": dict(self._pending_adjust),\n'
         '            "closing_reason": self._closing_reason if core.state == G_CLOSING else None,      # ── ADJ_PART_FILL_20270102 ── (a close goes on after a restart)\n'
         '            "adj_open": {src: dict(w, leg=w["leg"].to_carry(), ids=[str(x) for x in w["ids"]]) for src, w in list(self._adj_open.items())},      # ── ADJ_PART_FILL_20270102 ──\n'),
        ('                self._pending_adjust.clear()\n'
         '                if adopt_as_carry:\n',
         '                self._pending_adjust.clear()\n'
         '                self._closing_reason = (payload.get("closing_reason") or "MANUAL") if core.state == G_CLOSING else None      # ── ADJ_PART_FILL_20270102 ──\n'
         '                self._adj_open.clear()               # ── ADJ_PART_FILL_20270102 ── (one of an earlier day: its first look tells the user)\n'
         '                for src, w in (payload.get("adj_open") or {}).items():\n'
         '                    self._adj_open[str(src)] = dict(w, leg=LegCore.from_carry(w["leg"]), next=0, out=False, lost=bool(w.get("out") or w.get("lost")))\n'
         '                if adopt_as_carry:\n'),
        ('                        continue\n'
         '                    rt["gtt_ids"].remove(gid)\n',
         '                        continue\n'
         '                    self._gtt_off(rt, gid)\n'),
        ('                ic_carry_store.clear_carry(self.strategy_id)\n'
         '            ic_carry_store.clear_session(self.strategy_id)\n',
         '                ic_carry_store.clear_carry(self.strategy_id)\n'
         '            self._persist_session()     # ── ADJ_PART_FILL_20270102 ── (clears it, unless a buy is still followed)\n'),
        ('\n'
         '    def _flatten_live(self, leg: LegCore, *, reason: str, force: bool,\n',
         '\n'
         '    # ── ADJ_PART_FILL_20270102 BEGIN ── (DEF-480) two closers at the same moment: KILL took a stop order off the list, the other one could\n'
         '    # not find it there, and its error left the leg marked as "being closed" for good: no later try touched it\n'
         '    def _flatten_safe(self, leg: LegCore, **kw):\n'
         '        try:\n'
         '            return self._flatten_live(leg, **kw)\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ERR] {leg.leg_id} {leg.symbol} {e!r} — tried again")\n'
         '            return "FAIL", None\n'
         '\n'
         '    @staticmethod\n'
         '    def _gtt_off(rt: dict, gid) -> None:\n'
         '        """This stop order is not on the leg any more (another thread may have said so already)."""\n'
         '        try:\n'
         '            rt["gtt_ids"].remove(gid)\n'
         '        except ValueError:\n'
         '            pass\n'
         '    # ── ADJ_PART_FILL_20270102 END ──\n'
         '\n'
         '    def _flatten_live(self, leg: LegCore, *, reason: str, force: bool,\n'),
        ('                        rt["gtt_ids"].remove(gid)        # ── SAME_STRIKE_20270101 ── its order is followed here from now on, not by the monitor\n',
         '                        self._gtt_off(rt, gid)        # ── SAME_STRIKE_20270101 ── its order is followed here from now on, not by the monitor\n'),
        ('            if gone:\n'
         '                rt["gtt_ids"].remove(gid)\n',
         '            if gone:\n'
         '                self._gtt_off(rt, gid)\n'),
        ('        held = any(l.is_short and l.opt_type == leg.opt_type and l.state == L_OPEN\n'
         '                   for l in core.open_legs())\n',
         '        # ── ADJ_PART_FILL_20270102 ── + PENDING: its sale is on its way (the second condor: who sells it sees the close, and undoes all of it)\n'
         '        held = any(l.is_short and l.opt_type == leg.opt_type and (l.state == L_OPEN or (l.state == L_PENDING and self._second_out))\n'
         '                   for l in list(core.legs.values()))\n'),
        ('    def _insert_row(self, leg: LegCore, entry_ts: int, *, order_id: str):\n',
         '    def _insert_row(self, leg: LegCore, entry_ts: int, *, order_id: str, late: bool = False):\n'),
        ('                    state="PROTECTED", trade_direction=direction,\n'
         '                    group_id=group_id, trade_class=leg.leg_id,\n'
         '                )\n',
         '                    state="PROTECTED", trade_direction=direction,\n'
         '                    group_id=group_id, trade_class=leg.leg_id,\n'
         '                    **({"entry_time": int(entry_ts)} if late else {}),      # ── ADJ_PART_FILL_20270102 ── when it was bought, not when that was known\n'
         '                )\n'),
        ('            write_audit_log(f"[IC][{self.strategy_id}][DB_INSERT_FAIL][{leg.leg_id}] {e}")\n'
         '\n'
         '    def _finish_close(self, leg: LegCore):\n',
         '            write_audit_log(f"[IC][{self.strategy_id}][DB_INSERT_FAIL][{leg.leg_id}] {e}")\n'
         '\n'
         '    def _close_row(self, leg: LegCore) -> None:      # ── ADJ_PART_FILL_20270102 ── (was a part of _finish_close)\n'),
        ('        rt = self._rt.get(leg.leg_id) or {}\n'
         '        if rt.get("phantom"):\n'
         '            write_audit_log(\n'
         '                f"[IC][LEG_CLOSE][PHANTOM] {leg.leg_id} {leg.symbol} "\n'
         '                f"reason={leg.exit_reason} exit={leg.exit_price} pnl={leg.pnl()} "\n'
         '                f"(ADJ_ONLY simulation — not booked)"\n'
         '            )\n'
         '            return\n'
         '        db_id = rt.get("db_id")\n',
         '        rt = self._rt.get(leg.leg_id) or {}\n'
         '        db_id = rt.get("db_id")\n'),
        ('            write_audit_log(f"[IC][{self.strategy_id}][DB_CLOSE_FAIL][{leg.leg_id}] {e}")\n'
         '\n'
         '        payload = {\n',
         '            write_audit_log(f"[IC][{self.strategy_id}][DB_CLOSE_FAIL][{leg.leg_id}] {e}")\n'
         '\n'
         '    def _finish_close(self, leg: LegCore):\n'
         '        rt = self._rt.get(leg.leg_id) or {}\n'
         '        if rt.get("phantom"):\n'
         '            write_audit_log(\n'
         '                f"[IC][LEG_CLOSE][PHANTOM] {leg.leg_id} {leg.symbol} "\n'
         '                f"reason={leg.exit_reason} exit={leg.exit_price} pnl={leg.pnl()} "\n'
         '                f"(ADJ_ONLY simulation — not booked)"\n'
         '            )\n'
         '            return\n'
         '        self._close_row(leg)\n'
         '        payload = {\n'),
        ('            return {"ok": True, "closed": 0, "remaining": 0, "stuck_gtts": []}\n',
         '            n = self.force_square_off_all(reason="MANUAL")      # ── ADJ_PART_FILL_20270102 ── (the second condor that waits, a buy without an end)\n'
         '            left = (len(core.open_legs()) if core is not None else 0) + len(self._adj_open)\n'
         '            return {"ok": not left, "closed": n, "remaining": left, "stuck_gtts": []}\n'),
        ('                            rt["gtt_ids"].remove(gid)\n',
         '                            self._gtt_off(rt, gid)\n'),
        ('        closed = self.force_square_off_all(reason="MANUAL")\n'
         '        remaining = len(core.open_legs())\n',
         '        closed = self.force_square_off_all(reason="MANUAL")\n'
         '        remaining = len(core.open_legs()) + len(self._adj_open)      # ── ADJ_PART_FILL_20270102 ── + a buy whose end nobody knows\n'),
        ('        return bool(self._second)',
         '        return bool(self._second or self._adj_open)     # ── ADJ_PART_FILL_20270102 ── (so does a buy without an end, also when all else is closed)'),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('_k("buy_open", "error", "{N}: a buy is not confirmed yet", "Zerodha has not said how the order{for_sym} ended. The app asks again until it knows, sells what was bought when its time comes, and buys nothing else before that.")\n',
         '_k("buy_open", "error", "{N}: a buy is not confirmed yet", "Zerodha has not said how the order{for_sym} ended. The app asks again until it knows, sells what was bought when its time comes, and buys nothing else before that.")\n'
         '# ── ADJ_PART_FILL_20270102 ── (DEF-446) Icarus, Icefield: the extra buy after a stop\n'
         '_k("adj_part", "warning", "{N}: smaller extra buy", "Only part of the order{for_sym} was filled, the rest is over. The app watches what was bought and sells it by its rules.")\n'
         '_k("adj_open", "error", "{N}: a buy is not confirmed yet", "Zerodha has not said how the order{for_sym} ended. The app asks again until it knows, and takes care of what was bought. Look at Orders in Kite.",\n'
         '   std=(None, "Zerodha has not said how the order{for_sym} ended. The app asks again until it knows, then it watches what was bought. Look at Orders in Kite."))\n'
         '_k("adj_lost", "error", "{N}: check your position in Kite", "The app never learned how its order{for_sym} ended. If Kite shows more of it than the app, sell that there.")\n'
         '_k("adj_hand", "warning", "{N}: you sold a part in Kite", "What you have sold of {sym} in Kite, the app does not count. Take the result of that part from Kite.")\n'
         '_k("expired_kite", "error", "{N}: result only in Kite", "What the app bought of {sym} could not be sold before the option ended. The exchange settles it. Take the result from Kite.")\n'),
        ('    "close_all": "CLOSE_ALL", "one_short": "SNX_GAUGE_SHORT",\n',
         '    "close_all": "CLOSE_ALL", "one_short": "SNX_GAUGE_SHORT",\n'
         '    "adj_part": "IC_ADJ_PART", "adj_open": "IC_ADJ_OPEN", "adj_lost": "IC_ADJ_UNKNOWN", "adj_hand": "IC_ADJ_BY_HAND", "expired_kite": "IC_ADJ_EXPIRED",      # ── ADJ_PART_FILL_20270102 ──\n'),
        ('    (r"nobody can say whether the main entry order on ", "unsure"),\n',
         '    (r"nobody can say whether the main entry order on ", "unsure"),\n'
         '    (r"nobody can say yet how the order .* ended", "adj_open"), (r"nobody could say how the order .* ended", "adj_lost"),\n'
         '    (r"were already sold in Kite, not by the app\\. The app does not count them", "adj_hand"), (r"learnt of it only after the option had stopped trading", "expired_kite"),      # ── ADJ_PART_FILL_20270102 ──\n'),
    ],
    'backend/app/execution/kill_switch.py': [
        ('                legs = 1\n',
         '                legs = 1\n'
         '            legs += len(getattr(gm, "_adj_open", None) or ())      # ── ADJ_PART_FILL_20270102 ── a buy whose end nobody knows is not "flat"\n'),
        ('        return bool(gm and gm.has_open_group() and not gm.is_paper())\n',
         '        return bool(gm and (gm.has_open_group() or getattr(gm, "_adj_open", None)) and not gm.is_paper())      # ── ADJ_PART_FILL_20270102 ── + _adj_open\n'),
    ],
    'backend/app/execution/test_no_answer.py': [
        ('    g.strategy_id, g.executor, g._group_id, g._paper, g._run_id, g._sleep, g._clock = sid, x, "G1", False, "r", sleep, now\n',
         '    g.strategy_id, g.executor, g._group_id, g._paper, g._run_id, g._sleep, g._clock = sid, x, "G1", False, "r", sleep, now\n'
         '    g._mutex = threading.RLock()                                      # ── ADJ_PART_FILL_20270102 ──\n'),
        ('          out[0][0] == {"L4": 65} and out[0][1] == 1 and "NOT confirmed closed" in out[0][2] and "Nobody can say yet" in out[0][2] and out[1][0] == {} and out[1][1] == 0 and "No live position is open" in out[1][2], out)\n',
         '          out[0][0] == {"L4": 65} and out[0][1] == 1 and "NOT confirmed closed" in out[0][2] and "Nobody can say yet" in out[0][2] and out[1][0] == {} and out[1][1] == 0 and "No live position is open" in out[1][2], out)\n'
         '\n'
         '    out = []                                                          # ── ADJ_PART_FILL_20270102 ── (DEF-474) two orders for one leg\n'
         '    for sid, second in (("IC_V2", False), ("IC_V4", True)):\n'
         '        g, core, unwind, net = condor(sid, second)\n'
         '        g.executor = like(g.executor)\n'
         '        dead, sell, n = ("L2N" if second else "L2"), g.executor.place_sell_entry, []\n'
         '\n'
         '        def first_only(**kw):\n'
         '            n.append(1)\n'
         '            if len(n) > 1:\n'
         '                raise lost("SELL_ENTRY", False)\n'
         '            return sell(**kw)\n'
         '        g.executor.place_sell_entry = first_only\n'
         '        g._rt[dead]["slices"] = [65, 65]\n'
         '        g._place_and_confirm(core.legs[dead])\n'
         '        K.positions = raises(RuntimeError("Read timed out"))\n'
         '        unwind("L2")\n'
         '        out.append((net(), len(said("KEPT on purpose", "24500PE"))))\n'
         '    check("TC-NOANS-0076 the short put is sold in two orders, the first is filled, nobody knows about the second → the first is bought back, and the put hedge stays (Icarus, and Icefield\'s second condor)",\n'
         '          out == [({"L4": 65}, 1)] * 2, out)\n'),
    ],
    'backend/app/trading/paper_lots.py': [
        ('        if tc.endswith("A") and tc[:-1] in ("L1", "L2"):   # adjustment leg "L1A"\n'
         '            p = f"adjust.{tc[:-1]}.lots"\n',
         '        if tc.endswith("A") and tc.rstrip("A") in ("L1", "L2"):   # adjustment leg "L1A" ── ADJ_PART_FILL_20270102 ── bought in parts: "L1AA" too\n'
         '            p = f"adjust.{tc.rstrip(\'A\')}.lots"\n'),
    ],
    'backend/app/trust/trust_core.py': [
        ('    if fam == "IC" and ("ADJ" in cond or re.fullmatch(r"L\\dA", lab)):\n'
         '        return "ADJ"\n',
         '    if fam == "IC" and ("ADJ" in cond or re.fullmatch(r"L\\dA+", lab)):\n'
         '        return "ADJ"                                       # ── ADJ_PART_FILL_20270102 ── A+: one that was bought in parts (L1A, L1AA)\n'),
        ('                pairs.append((li, best[1], status))\n',
         '                pairs.append((li, best[1], status))\n'
         '    # ── ADJ_PART_FILL_20270102 ── an adjustment that was bought in parts (L1A, L1AA) is one purchase in the backtest: every part meets that one\n'
         '    part = {i: m.group(1) for i, L in enumerate(live) if family(L.get("strategy")) == "IC" and (m := re.fullmatch(r"(L\\d)A+", str(L.get("leg") or "").upper()))}\n'
         '    for li in [i for i in part if i not in used_l]:\n'
         '        L = live[li]\n'
         '        mate = next((p for p in pairs if part.get(p[0]) == part[li] and live[p[0]]["symbol"] == L["symbol"] and live[p[0]]["strategy"] == L["strategy"]\n'
         '                     and live[p[0]]["entry_dt"].date() == L["entry_dt"].date()), None)\n'
         '        if mate:\n'
         '            used_l.add(li)\n'
         '            pairs.append((li, mate[1], mate[2]))\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/ic/test_ic_adjust_part.py': ('97dbe4620cd09802', False,
    ('c-q~4`*Pdnz2N_P3LIuSA{&??sf%qU?2hX=J>EEp9lLG1S`7n{Accwq6aciuqtQ$s;ylAXSf6Bnm+y`bASf$ocQZ*ug20FG^1EL@3ofGBRh-Vhh_0`{h|^_~#$P0}FUq(mr^##@&HuiEPuEdi_OG`GpB;P_{PVy60sjUszW$%nw=aJDF#YEB'
     'n>W+ZVDxk_9E{|z-49<sIX*cJgRftG^W^yWv=_XdMfs)(qI3=)<3$p$=0TPQZ(jf9)i@|G<A7haj?*%@*ldHO2o}j|72{ni_?iYdi7?3W;D5z=HouHuF7qrdf;20GBH9L**-em?0W2n-_k+J)MrCjl6~RTeSzeYnUKFh2WsoiCb+as;XL%Uh'
     'B;_SMRs`8i8Wd%A4R4so@B_{i9x5`J=qkB_38vd1gGci(gNt~P<#C7u!7O0wf_a`@U&CabmEa)dWmd$&CdHQ&WweF6U^R5(Y?f_OSX2?mX>hTHrCen5Z9n(`KmPdY#TzlpU>&8=GR}EUGz`phoxzY<4imVDFO!ttoyXCNR}d_sSu~Gvlktad'
     'R&iV&!ZOo1_%<oyC&gui6Bcs_y0BI9)Qe~xPm3~#Rl}+G`tXV%`0(-xocY@)gTY|<&wu<M`13q~EyYv8eG=Oosd*H1Ir|vr&f~)YJwAlTix_^E6E1@88g^CeRCyVtG+AEE8V@-7827$3PVbOU4K_O8IxiXVOO9}ksTiX~kbpU*ae~Jv;VXp='
     'o<->_#%}@^;Y1hNYL(p-2vV>=$qGLth4Y$Ye$6qw<_1T{^94YorvUhzyHEM<=d^LN6@UeR8Nlu;#>2nFy@R<#w0X3xe01w%K8ITXaFY_2f0OaE@SYNOXoev8<0c&k!SxnkEj<c~S)N>%#TWS|ofaE7>;jH)KTJ>7*BQ*<??sl%&&9ToAInRC'
     'vw4y()rDjoA1v~09n7OL#&3c6MSc(Io_V|~BfjxEDlb>bg}m=Ad_6dTcl7axev%e(UUmn78)e?bAG^~j99TS^_WH0t+3I85?ZLe{oPKe3bl&Sd_~GHhABG3j7F3Z30pb1oVD~?t0TBKYje}RmgAwlz98#YTsh`Z`9>M59Me{8TkBIUZ<1O=S'
     'b3Ik`r3hZX{BG~@;NR&g`4~@UI4v>wpQbP0{P6zO*CBlR;q9yM!{Cj&@`kR|j{6aIc6tHaLJS26l9$sPz+%F!7k}Mz-M8^<Qzk$N#dsHab`|H-GT#90hXMciq0M*)-@JJJ=6x^;&dv|shr!!0_$dtD!T0y?`|ut9|Cav$6aD|)?lZRtS#b$7'
     'D?*2XAcecesfWSv`H3KnKnUV!c8T2V;FnDj0|SANVX!Q5fNTTbFS6{a;Hil_;1k^hfB8Q6K)1qQy8GbZU>+}m*=0Pt>ZTE5EKV*A=5ZM%t4XKR8z11ruk$1=yNk}*-C=eW1cyPgpgV(j1$^%CyVvjEAKsq_cR0p<C-^*odxL-e<G+JDL?|Au'
     'cQ$@L7@Wh;@GxH@)`7fSj|H#n(JSF5`3uhh|DogP!vO<PqY3xK5-wtZ%Wjd(C!N<Xr+*oB!eEid@qfjW;j_U23DGi7ipe(-yhE(1)9Jh!lDL4ZmH1*wN5P=-C2`%Vgfid6^2Rj2ErS(oWFN+&F&Di53uL@B8~9JXod2ka@gH976+E}-Ujf<X'
     'Vfs0+A-J<oRDX`2iYS>AAco>Ux)V@WP%i*&Wc`z16|FDkQSkfUU)_wwNOH%nZhGn|8oBNvey#5@IFn?t<>#ivh4s_(v6!cPa4uHYFJfRbw_QM%(?NgG3-u+yqTw-KqdN(3y9*>P#Z4Sv^VO)p1tP$A7hwRW*6H<uTb3~KiJ~wBOZXeIP#mE@'
     '#W?`O5`0eVY&yW*B=SN#T;lxWw0qTOiKNH-i|~%ztB?Qd_Id!*r$ZVdkIPLCuMm*8f_daPuVQklAq%BBrj>_<h7-66<R1j-f}hiX1M~QN5)|SKLINJb?8>~Zcc*`yXS28{rT~q!2!#imEzSj5`sDN^qyx2Q<v{cj#c3c4Uj{$pLqD^~Q4r|?'
     'b|(a;Pz!kYKY9Z1%#kRmMF7g;7#dy0Lhxb|t)?iroc(kT8;)0YFUhmpF#GO8EJ*%@56?C^@@D33z^VaOivALY28ejkk-LMhE!6Wc?N=a+Zb?NTL2(8YB_JN+(N18wZ-!&kDDdQ12&T=l^bDa^s67#ryi3Nxs{c#51sO9B5}@7+OubWwZCe-J'
     '9&YKXpA-Uw3C34_A-BQX0R9o=@5TC%kQMI!oOPFH9iT&T2f!LW!X(5e5LlKV0(8!MG^-^~iH<CqmB`$YZSX8`jP3d&TXoLytv{WMS0XsTOx%|u$agauHZz75LO+a`;p<7Bw1%Y>!f%M)n}RQPP;gLZ2sm9Jh)ci(6>!pd`QrPRuim_Q^>xPv'
     'cAOo&LMQ|HsHENT?F@wPWz5Rp&pg`Cg4@D`qt!~CVHOgB)=LddVtv(5<C4LeJ`&i0Krld>A@q$WxF-HQ{bdt@Zh?ougZDSrC@^<<$rD(QT%5XfA{Q$un)(5VS%mu3GM)mDp2d@^{`D<R2DVtdo7gH*Sl+-*T5R&TTSFoQ6;P^psMI^&L(rO('
     'GIc?^=N!c;)cHuOf@?~#ve+VXXnL7N<ml#Uh8s-W*<}7iO@jUZ`7G$d<Ck>u5<_`8Jw=;PYev>Q)4aDoP2-!Xumy-qc!NvN^lh5=0WbM|M4LILp}XqBJeieUApPs8oLveD1Q%E^z|-+u_1t%eiSg*;;CoPu)h&X^<F#J>+(Kt4y<lSxBt)Ne'
     '2z(IX5LQmwY%%GnQGOMd+9*Q|0e0NnXF<S?nd7;7$vYkrVK?Dn6E4%8!R9(Bv*2gC`)3!m8FZP!rSkE|Kx!ruZE)JfV|vnq#_wP>@tYT&CGM6t86U32#fC=%Bw5OGBIyU)O<3T-UqhnDrzgRhELpfo1=Bx?E&QC?BS$Q~s=-!<td#c3guk-^'
     'a0$Etr%rD}tSE0mvjHXq+i+`9AN(hUXGq}D+yL$;F7U@c|E=RfmBci6Ovbqz8|h4}a|dQk1YZtUMvRnogG&l_WfKBgApL+ih9a&&JpK?`xJ(odU-t*~I=rddJMbd78cU(?C!lU?^mUMPmd)d;bTK2KnuWoX`8-S3C>|)gaVv|VxcN8umobUV'
     'UR|*mTmpzlxPq=yAnC(#$AC`aV{kS~+wAqebdiJ<7P!Qcs=CBF_M&5&R6#pV=J!5Rc!5}IO5)CjIkwAFmeoDR?oN1MAACgCP&jIWLL4_Tbt$sZ@KqF6;o2#`T@yrgiIuFpJR=$V9E7$Nz@ZS@&Q4Fx=`J!fAeat7=<G%zkEC_5p57zC37Q^G'
     'ZEVe(fvssXM{+a!{XUU2T%NY=BX1Bs1W5(M;ArqWpt@`(jswCX{Im^jV%SXyt7Rutf;FwI+j$SNCS1iajz=I_or^6aeV8dX?GvCQtXVz`w7u5|5J$!ugdLdmbKFCA1PJRe=t+^3T~ALW>%b+iGT2)@UjUoR;h%MLEyjmIE|dWl|8vG)v={IR'
     'BELI55sN#U!_A7z(F1dS02O|9<gi?Ayue?K6|*r9?psTeu{KEt*_4PN1KvqjlVGSd8+L4Lm_(6H0p|%oRA%IDn#E&*ORyoKFgOK=!gq66*&;Lr&_wC1hip|iJt3<CT}Pr#7jc8DSH;}F{_%&mZ$TZQqkx+v?KI$Cy;#{oV84%t{pb1@zd594'
     'Gfs@n(D1y7P)-6Ni9`W_#4*T6pxv#ul4_v0E2N#$vOdxgBG=hfJg@ALNec!H9bMMv(gGF7ES;9yYtlC}6KZ-|AC%UXGc?GI&l@yC0gJ??!{8n4pn-qAbC<j!9unoPu@KqhNYEmF0uB3BD(@ljhS35RG>fMNtTB&)9WSP^-M~3s{Q#Qifj%hn'
     'oKD%5Ge`fAbUY<#QGzBlW~vpj=Lg9Pz^XyS;7C^Sq6`fJPbNut$~vTMQ=<IvQ_tGFpPcP8(Hp_^%F+52jdv{+YG?ms?ko-wrCZ+9{>Nyw0f_J63)OT4@vqxxy7>NmU--f#`*gVJr|tezz31eb%}X@=E~6wJE6AT^Kw!ytW>Z+(7whpEi@U9}'
     '@G)GQwW{qodom<wcTULKU7^#tTO5UYn8xiT(cRcWSnE0|*~f&o)z^P{CHAfWO$05@wg;-e%Az@6kdjglJ(zd*EEQ%q@CaFdy0?Vxw}|dE7Te>{ywyP)D~aQ`XLw<n%!R3ktaTxbR(F2Sf=db`0Esb8fIp9o(?McJlg9TFpUmJUP-_sQ;GKer'
     '!W?-j$ozW7LD0izoxDV0rbea-`7U#dd3!5V0s#5d`hso4fQkFtFi@=%!W=png;z+Kv0b~h)*K!KPo4)f`QQ@Zx~Q4T*rY>6jEqJ`RUqx60S-9;q7y!VD4Bc)XHcczKFXr?4ky&$H&ZYkPfKClomEWoF>Kes6UgXk8%Nk@b%-PiB!yfu{PYP*'
     '!fY^sGx`~x{~7I5iw${|GPK#H<j*qgouI3-N>4E=5~xF;iOEv&uUFA5)`l-jv6reh%)l1y@f||xA6h@)6XG{`E*&4Z7=nJQA2Cj29ly%+EC+g&7MsN)nI))3EkLv{I=#wcFfN7-A+-VS%KO!+jxOJTPOs_rFZ$nS<+mw-_TP|l=m)Fg=TQRM'
     'd|YR$P<!LEA<zy=TaUE#7&<D&JE4v$ju5p}V=j)SN`y(eL5~K0UDX9KK)?|LShKycm5w_cut(K!G?5N-lL@3`QD%|kpx1VBj;7_=uwKE{JD8JDmWdcBg_pQ4TuyR>F}G5D1s|5Q<*Yaxk65=MAAnTc&TX|1rzw;osX_S_D7djk2i7WKjT&sj'
     '<36Ok;V_1%8gywNS*VcWKW`ySw-b7V`$qW$H^Y=YT)rs44`_M?`dXO{%gZF6*U%K(SXd!7KUqe-BYR7)K+61kJQFtF&N|9rww(tdEltsHw{wuB!e)mfimQq(Y*<A_Ns0gfEKgD^3(~ed4usJcQHk7|AqR-4*v1-EXn_X1>^jJy&-XzXV(7m|'
     'vSPx%f)#uk`5O8t0Ul7kKpKak0dj;6hh)Y}6b`!}S^YH(gaFYIcA6Uy^g2C<1j3y!L^K9`#285Y`%Ry8V-%hJH1SIL-Y0<(1Yr1Dgvnwe<1l1+L=NOCpHJy$?HoewKMdBza?-)Tl*uAgkrq6V44CMuJ55W`Vk!6#$=(HM$z{CUPJu8klBM-}'
     '-wl?J3dWkif8&5G<nXDB0S}C%Q-A~F6Scg7jtP!Yu^)Y_qgP;PNSrsahNGIOPK=M_Kq4Qj(ELEmVT_`ScJl$#Cr^iFD+tzQmQ@%6B7x8d8dTRSuVlGbd};7&S+F@=HJ&R80gga;cdKxX_(1?G!f0-!9*_7Zq>493h){2iJHoDlKap8KN1D?;'
     'GO$a8z3>T>N;V1p_@V#i)z^P|^<y8k1{7U@L9F9R=P$25O#d>p6vYZD91WyFsuFSnJBcS`x|Th5Z?702<7L^B!mwjXBm5TL8`M(_cQ>gx0Yyqv2%-tC7BI=E5+r(eL^Dw-y=RrOjp4XKGvXV>*};!&p(koe-`gFgGEIWEjz8jg0dUKSoAQXE'
     'QQ=+EY5>%Ui~((Jw-mB*UUSkzX`-}jwS-F2I3vBbQE>%pXY-`6eixDm6rn<1Mnew%7p7h7h)_}HH5g{ypU7!SSC#ozK-3jV`W?^jdzyD`kLibe!?<W6&n_8ZG{Wr?&WoUou3`a;G%^A>3Jhahz6eDx1#*Z?2ip_EZh{=6OnCQhESG}0lkB(K'
     ')0))^;&%wnQogV}0p>pMDOJn;4(*+<ZuOD&B)~RY5?3w=_&Om05zo>9BD|<18hx4VsR%qui!)p!6%nY3aLa(FcYw_=fB5e0n^zyCiLL@i5~FLDcWeamZ~(<DTVJo@GG1+iXn|pEz)YF8Qre55X$j)#P+DIG4NzM2i6Bq*LXbr!DW3BMeuh^G'
     'nwg<dwu?dfRnfAigixhjAuw?~>I^WUr~@i`rF@+az8qXO@A&ik2g9Fxz#cW+I!1Zi1J4mxPxK_P1Dz0U&A_ch`PavIE))*#r@V3;oj;{{A@d*1$64BP6w@u~v#l8ISf7xa)+b)tb!n)BHLQKWz*EE?8P)qj9goyb)C1j?Vh1Cj4*ca|`d9Im'
     '6oD3)NWpHXtuA9>oWUfKm7w(YMJ;t_2}mn<GNO^gKL8A)k4yFx!zJ<)t5_nSi*N}qz<$l)Glj3*H&L>AlwY~%@0k%UzydNQ?e74yQ&voqf<j(}JynZkv@r|HW4gIaR>G0Ej-!;m5)~nzIxlgofDHg=39@z}#J$v@Jit!=o`Fhkf*UWhDrNa4'
     'Fil$Ief#UH_{LC;-wH~q4lHYPi;~ZR6fhgu+sh2q6RP)X>2n|%!IrE<o||S1f?8<YhjT!&f`bbr@wY_^Thsy|>Cz&5lI(WQo3Q&=6`v{mB0&=wld3v5S(B->ji1KQSyGe9>Ug{QaJzp^Y~7=V(*65J&an-kLK@w0I!O?TYBWh%Rm^)<XQRN$'
     '($dC4eJNezw#x0g$S^A{Ck$(A$rCHnNTUQOA4b8CReHFGq=n2AU#Jnu6k>%zf&&|-ir{!%7i_zRRWDE)`}Q@Uv}3iaC9Umj;orUZ{?9L9P}9?6yp&<a80HF21RvGbDsqZBFhi3AP(b&#-&~|_t8mu}6!}eJKu5?p&rH-HBLa%how-$vQ>KOq'
     'B27Y^(p}Nw^(BmBQ6m{?DXsmX&2E)9K-f$?7PB<=QEA#1zwD=d2g9+$Wq;C)_7Or*LJavw!AgYmm}I_T$15%o4tc^f9}Hzcz(r&XWy}r;#{#^<-Ab%Bl*^1d^q`z|;@hO00*x%PRD?Z<F<E5y#9I^~BPCg?BQAu*ZH3$MD<oTMg-lghW4|1W'
     'o4~e9n1TPl1)_RRbi_DhTQ_v>ifu$h@@hi9)NIM_*a_<}y%AnLs=p^ltu0iu@wtWA*?zlgq|^%40tu09el+G~RFKFf=ZZQN{UCe<BBi0*hGiZd86j{~0>Ml0v<zAwuEjZ)La2rb7o1-wbXSf^F$tuhg#<<75;<P6pOTRYQ4tmLD7K2;Lel^a'
     '>!nPRabo&A?OqE*{-U2!kQM!fL*%H7%WRWRhCp)GNxCWH$?-`j<dDhH&=!SSMSp35X#db9mFcdM>;QVWNDEz_M_Y9G5ON%7Khv)om{tWsHin6v=a@f+DT*tD36i>d6CsVL)sjfwPfA*#gfqw2#M=%}kmxMnQaZ7S<l?0}BNA?mVR4$X=m@$q'
     'j-ETeH&R>K^s2=(9$SW~c__yoKy-4tZ_wb9C8xG-f<J%%?e{<YReB0&<KgLDd(mxq^1NH);OzXqr?##J8cq}^vkDBUN-)Ed@yW@!R@g$mA`=E`!w?mBVUdeveXrXJHr0TjPHk*Ez8MqCaaYj0O|L|4lcOC?07LqPr{g+6@S1dQ)M)5*E)|ed'
     'qtefG@%X@Ia=X-b;b5f!8jYsC2a_PdI+*x0uo>HAqN+QHqoet(IiNrkPElreE>6JMu_mSp`!6N7>2<V4@C;jtb*Nlr*X0y=E!{i8)AJx~@VTz6(*<f;Oosb8I*v~D66fgk6q*7`{*u7KHlW2gp|tZYLDkp~g~|^nRg;3!n5bZuCl1#Dk{Z*n'
     'Bn!Ju!#iE4A{hX;GeIV7n1Bser%C{DBq=d*Lzb%D&<o3TWJ(@p>}ykqw+`*L1dqCO20Q$<n!@l&sAH&_B!w$|Q;KZz%&~YGQp$oPc#T?wa1Rko_v1_!n5QBn+V;V!0v$(#p+*e;T637sodgT1{K1M_a|y@85~tc*O`8jH!N*uEM+zA0WKOj3'
     'ad8B<M5bw)POP((6K_0@dm7XzlydguczkX}!1zj^1^@Q()I?gDFqyKpktHE)hZU*20wl-M=xg{;$2tX*vdwBe@AyG@+{0b|QbvE_WPjJdSKsa9Vt;pT`R3SE4>0iEhnFJtRk%ILw<%11J`P=%{@?^ydP1}P2HWaJ4^<RosF)1PT4Pm%QF$fQ'
     'uA&>04!RTi+?34=SI)`v77j?GK!6nh@_0f_34B_`AfZHq2KLn!`Rtr7u4%nd%4O4-Gp50Z7=SU4)(;RMSeOrkOVe>3>W|8-%K|yxX&P~<jKeLlHXeyt8!`@b&Kiz3jvup#7Q2i{VDFsw<J;>5wTw$KfBFmDFketmX6JW*d-A*Wli$rzdb(`n'
     '8A=bXoAzzBB#Cmr$q36SykVLYMsVlt<Q9|^eDmIspzx@S1ift&3CgE)E7f2s2qyf9Lc#hRwpx9>)E~_}FpE19SD;s2C7fW~?OI_G=&FW;A-Y6~IwqqKKjNubKT75#eh2nxKm5nPP5<-7_g~B35iYFXU;Xs<^^dRUcRK%gKE<Q4;(Kwv6wvtM'
     'uYLTC)ev|kxHD(?@f>L3=hh9Kmp{J#@cJd$Z>`&YAJD_We>nNaO}574QE-P3-IMw+Q=d4^S?Yc$2H?AZI?#mKDT5#HG5<87Fg9Z*7L%m_07Gk$C5xg$6y70a<+o;`T<wy~44>xUsmVw&Oixa=o{Q|(NJ^p-Z+TV%YmlW(R~ZHiiu!o!ValXh'
     'Wj9@&L$E&$zSxu{mXj=k>zpDMjB^oINFAGp8Ru99*Bpj|$z>7M{s;Qh1+5bp$3!|fYo+9FJ7c+JCO2JDG=V<bd+n>Rr;_HB?)?~m(H-<hy-LQGe8fonsMc#>Kd_xU!K|p}=wOHNoa%jMFxj)gInQe}Xu{1C=}QyZyfnF`cx<yv#Yrn?Hs%r#'
     'a4NzoLw+E(tx50xR(lLg{nwMKUGbqY^a9m#l+~S~3@vgb2aSFSH+<3KlsKEY&MBodNcYk?Xt2VQCqYu%j>Pd`y*jK7OEHhQU`y8)W^iYUrZJp2ek)rzh%OvGD;`2gb2J#8J{b<544=x<iVeaA73`RkW=(_DR>~2|;0+nF0V=6TInjLaW_Vh2'
     ')Tp_-pL8T?su)$K(lB@Um8$*dyI3@mb(g!i1z|88!hcWUKM;XN&%yxyl>e2ai)_NWHGiqtJa|0@{Rxc?7E5G5IMSG381N{1APj!t+72iW8x;%-<f=a@r&1xQx7T&#Qh!MUf`|R{nL(h<Qk)bEg_F@Xd{JSWG+UNBP<xk~yx$I0Z3<7(I52u9'
     'YqM*psq^;RhGL>PjDla9xewA|Pw{zFCZ^OBZfgXyTP_Ldu&2{#$bfkq$2`6+6q~K8|I|He5CQ=om>1Ty)17%=@CWt_iu%29c=2jwY$*F)?ApqDkFENIwKT@8Ui<tR=+}GKB2+;<2?gil*I9=A<T+p`wE(zjDu1giR!;}6VOOj?RM|bMM((KN'
     'H5u-c{ZogDH30t1fLNKXXP!=(Wlf;YD?oRfa^b3AIuQ%%#3M`aw?JFLLT%a%F}jv{GyE)Xo_<=J6YNX~%Ti+&$!b6nRdCCWCbth3&aE5u*(Darf?d6RIL&!z<*1}+gmQuu2=QFqL!_PN@y8^-QKiLL4e3_896WvA3qDo5;8#sih}|Uu?8O57'
     'Bm;mlRApU^8f>D_H^Q7SANXlO1KRp(P@f@Up3?$KtSCKrh=sg?9#pXMbl?xQAegNoi#i2PZP}q`b959pg}18eeik|+f}9z3fJqMQak(cB8P(+%GYmr%MmDq(y_Jb;Z$^&w%?Ikz9nurbMQ%JoQ`bs1ZmXzf<i+4yX=Cs%w$BEg#b&iK@7`q&'
     'RhkN(2K>|&2BF1d(Ms)W*88fX)hU70EJkV1XeXP(9&@U2zIIaNO-mSV1sX?qCl0JT5pxNyrg#LaWlR0~GjBwr!6ZBono!zirRYYJa!tcl>vSk}IFy?1aNw!tVQ8|jF#Ejyn+Q`;n_;Wk+SZMyi93p?Nub2%Xqr5l-+&WpI4#R==~bmECpb!R'
     '<KETIW=BPd(_tlGwf4wR3}TLc2d}yZ5V;YlhPqpm8GWj4{p@8T8)N7x)6yimw$`U{Cmy8~nl36=O*B9mgVu}`C1D#L(h@t7#$U$8v~{4-Pogk=LtDy6Ak(>R^FqK!#R{mxJ{GT?Xem;oxrhR%Y{w-)$Nbl@ch%UiYLPZs@FpWHI~zN$snuf_'
     '5hBM3o?gdm)1nRUy2dQ~7+~dM@9Rxjb<g1i_bHIUhc2u4W8~B4^`VvGyrgB?Y+0s{kgXjQ^>K&$h=^)LcBlfrTN!4wH;3o$0afFZ_FmgE)4p{Gz0NvUI&j|6DzQsZSRe{hz>s8-P#mJ*y-SqM0Z8&BE+)q!YtKTfH={!{o5M(;Ln~y8{Cpgs'
     '7{U%-89|fCa1z*cItWe-vP1Ih*y#OKx6_gR)>*VEDCM_ts%|1F+r`PO!tuFI_CZXp4m+@dI{YYj1sObEEi59RpLMb;keIFT$vP!h7cZ`a%&4E(Uiy~6@X5PIzyp}c-HMfun8<QvHh4KzmrHEvP=-=aQ+Kgj!_1sAMylyZK>1hF{yq-6QK{UE'
     '^4A>Iysn<h6Pm!Vht*H4G%jVv?*S73i-Y`6kD3!@$ly=bdFE7_a8XfDC1E5+>2qay&{1$0IUww0CD1a;9mUwKx1#t^&-e{~`YIUW1KNHiR9W(R8;&ySd_@q1D1orUYFC!(&qg@We$KO+9OZU=-$>!L(<Tfq`Xzf*B5nZa)@-pNRaFq&+5pwx'
     'Bu(1Sab<G}Q_8-o4NCBi(Uepzqz^h?gmOAvTjub&Hsh7~Q1$p79dobnIH#4xpt7)5LdEH^K2!8`7b2t$4_^iz8_}NVR=Y}-xoFKI1;f%EE|g^o$6H1Vp$H$YQs9eu_SSGx!BCQxtMtc);sY`Op%OjE$y7$oc3mV#4rMX}_8lND%lg`AbB+nC'
     '(cVAU4|^4eTB(C(f$*oQSK4mq_2wZO;9%%?HBevz!3hSqay~Q0w;c_}cEbUcN9avlZA|k%yH$Dlw>$FkJ%VHVBet6u)Kox{4BtfQOLp42hwPRV+@x5y4C(J^A9af&M<gB~81g8x)vNuEx?1r&>UHfdDUXbJT(v%MC(SG;!iSPCQ)t*Hc-k;z'
     'Es=gx7+=`<VC`~FPWp~2w{O|Y>swVysZVZfVjK;G?b(UZIUoh%1pgN$My(FLa1u`k@^DxHmRgi7)^1{eia4yPK@am3f4&M%2URz|5ph|mm)@YAh?dZRUOxe2ynl$F^cs{_l$fxlJQG(L)qTCmK{W+YZ5x+X?6+hH53gNudg{D;6)nyF*7DWN'
     'G;qJ;Ti_N+N*$vy<ta0p76=7JB|29qQA_vD{<$m-nejptlqr{nG$`#szIYhqB2&@c6BrYHEuyWs<>66PmX&A@`fArxT~*shzKypRS(MLTW8g!+xh@}&dIOkY)*J@BD04z>)^>0b8j;I<J8rgK#<#N==24lM{n&L>6vj(a-RskiJyG{mvtoA$'
     'ORcIPpFXWiMM}zQ08-EuveX@0U$`z8bDoGAamVa#kri188PQ~?t904$-c+;A!%uOCRK=URN@ri0m)-rOLf>Rql08{1bBvu_hUQx%KgX)0RdB!UhcX1uQ9R>>f81IrVmi@W%{7qQ1ZMf`AzS&ERX|%b1Rw99pU>-S|1>Dbf?QJ9xCIBgur-hB'
     'mRL;|>WL<uo|9rFQjx^Un>vw;xJhb3{z_3qj7KM$NQMZ%Mdbko2u%oNC*=dP&U<!&IR^bHnNp@*m{1@7qX`;hr%w%?<Nk6TOaj#@teO=_%#Z~n9LWp@59x{sBR4|E8}2g1ERJy2HXXCwGX6$YYqfdZ8|#n%>orhY-qW~0b(0wr*wb`tYSby_'
     'A=ppvS_y7TlLdPaIPrE>{{w^aCS5j{2ng;D%`8XiT28>lUCYUcf!FWHRt^pq{Z#UZDv8-~Xl3Un+W?l(^h7v0Q3qA?ebq%kG3tBqO%<uYsq^39MgD{ebd)DRJ{b6l34_wGG69VecSikYbl*jXud0TmYCFl>v~A|R(tV^trJfE|?i{K&isk9f'
     'I%&o(im@ijtYBh+XW4orl)-LpySD3OM#US-2TOQTb1<5?{lO^yU|0Dx#J!4LpjGdMR)xLhG3-MA80GIr<66b*^vG4bt~@QfjqUOl#}{?Ndfp0Oyp99crH#Q&Q!K~4S2&$6x5ZWP0U%BXAz32f(^2nXrTCwYj5=NfWH$mHHNQM81lT1a6^nbd'
     'qMj(bw+eDZ0vMIrlkLPg5v^Vnd*?#qMbWi83O)%=hZuhN6&gZ^#!bZvegiG!src<wHd+)t)}D;U=dE-|$9`};@D%)hPz>%O+vGCWbsV5-!?n{fylMuj+?r|_7mrp<{OOS^^U&JtX&A0-t{>yC^{rHWQtu1d7}Tt!O_j2JJ2)KGl}xWr`B>T_'
     'Sm3wPgZ;%Hga@|9{>5F>3HJ>e^@ueO-CFH+B@cD+6j5wtXTif!NW~UDx#Hn^XT`(OgG(N+t0fOdzh=$D^&T}3AD%*At&CU&)Dw03!l_0{A|UC3$W;#sNcSknsFEq)s+&(co(@AfWOVPIKCRO2J;olt9N@Ld>|+-ODpcm6T?d@%%UYTW(6q|>'
     'WvQy-jUwyr<QJJTv#3p}-2<Ftc5Pkg!LCTvr>8bS7V){<5fu3`K#XWmLklgvwGCyJYgyBpOq4T{)6p9l`YEYDMci~Q9kg;e$h6hQnhZN6M<>PFdwwhxlqjJ;ffqd+44OlqmA=FQ4AF|T96Z4XM2kFq>UJiU#jnUAZ0DaCos>h-sX+uEmrf!c'
     'dJM5S4td~2%nyFVgfc2UBo+<t;Qg(%Dbl;*oR-nT2LvTG?3p<v(AHr1bTE)JXb6TEHZ~CxZ$!aA!zlP(@arewa$XEiz_caf!I9;JSXM{|q}H*x4b_r%$Kmb@eO9)R@A@K!m4tsQW8VBhE3ZcQ%2bP2n8sdS!a;Q_Cg85^yTd&hKS*eW!&DJi'
     'z;!m%50h!hMU24g1U$+ZqP$3oQrb+o5SupOXojvT(5u2))c2IXvKpUY14HKbI105S^1fx4Er%oG^9+=kVmjYYFURtetm&QuvkW_0e9z-m92K!q<VydxNlE%wzdhU#?{V%89t6^Nhhb1Xb{0G0`Jn_UVM98+_mmGCi&D>=63YRTl4>Ba39F_g'
     'j?|1wqx}M9i)oRl;>Oxp`pUFozpE__{cbN8JeE{<=5AJ@^7+&2%_9#<=E3M>I!f&p!GmFwn~p)z0dg%89_pj)1r1s)_ohA;BJM=O-3X|V?-LNKzB9ot;p`dJN#>2Gm|S<OJwd{CjYjM?O?K@#uC~efe<HS6gSi{u(@rL9)n>%5rREFtxw*_l'
     ')Tiu3$hAuZ5$QCr+0R7MkBTOM|0v#8STd=j@;bv|Y<{}CDit?eKywKO!*c9<#vzt+noOt&*$sLhas+RZa?{0SCQ(F2ZMZ=kp3vve2=9LdnmtG5yO*@HnY!}??^oH)xRO0Ioi5oYJe_ti2pG=Z6TBi6cM8?SHUKin-<_FQv>39B%S|1xH;&Pz'
     'knK9xH~NGY3+Em;)j%&-2B-6tu4rVNi}-a=u5hHD8IyhnCkH|(P8=Eid3C*fJZP%LtzBk)n)Qjl*2aN1YzJ#rV(AmpX~SiJA2m0F2GzM4V&d*}uh=b7_vV`TU%aA+rf;12!FwWhhi4#DLah4+z1qErZx31qPpMRl(XdhK7<mgN622R?V?<RF'
     '#(KLdi4hhl;)?D7sqc-@7EBZHrs#-Kflk-gE`M+>^19?Go$++mO~T-opVS?e&Jv-(O)(~myR<Ti4_VZx&t4WaB+efgey<5AvBBexkB<82_3K#-WMnlTb7KyK<wED$qdSUa@@!>ysn&@Nm^@4n;}*TKG7S1N;NbaQ-t70LC!5Dq)wAz9@Y>E;'
     'Bp0JuKu1G6=_0>ju>P|nwVz>qT}={ib>9?n<s!8xGb+tJ76Jb<S_Wey7YnYnZEu5X!SPla;nWWExd$c)GnUZJm^ir=264&|7TsAJvV_T`Eb+`9fVa9iq)U4H^a%2mRaWAQJlAeW48dZWy}PnjmBV|KU~g?FQ<}C}8(C<I6)2G1VgE#?o~)L='
     '-r2|w`Ng>Mi9Zd7mq`&NExDT^jCVywzC$2I)XFZ##)&&M-J%;(bhgboI$JAA$2MbOn$C#QbYS3aWh6UI=eJ7LF}AEyqpOBG99yY8b~_P*8=wHujMO7PcQo=CyLW^O7&X^61xUq@Smh1q$&M%4xWj6vsQ6zEEp3@6^x&F1ZV@juCYMb$wI0P0'
     'QLUeG5p!lXTj^_RtodXVE?Yy4Ga?mR<iX;PQ%d|0R2h>|H>+5X5JOK_w;B|MWORW)IcU9aMjh6!$y~#6Iat_*L6}pEa1vehq{f%M>s7mxQqj=+6zX_(>L%_s6t1%hbI8g<vU5?jl8I@D`h>(?yEMl^yX@UP5^pOGX(vv`7dhg%g|W~m(Zc;J'
     'J$@E+Z)68*rZ1~#i!rrnaf1;d=x^#(V{f+A;G6Bv=o@5E?UK&p{wC!a#1wakb{!BIRlFkdq)M#^j@pj>@j6>qoAn0dOlT{`@1lyV3Yn}poVny_`?eocS+%A+__L>0KRp#t!)PG<$h;+Et8=wgkzF+trv~yjk%<H$O;Y#<u{c^Gnmf}n3_DRr'
     '`VXU&2HnOb1%1$c2zNFLbmVKK2qzFm-X8KNpP)&irAQg`l!$W`8`vNjG+03zzo;nebrUn?sn+Cc`A?)EKvS%mNE*d~YDy6oY^>C1G)3y$eQPJ`^3C2Fif-oQCsawah1^|b8Edx5Q$0}Cj;xW9o;@hyLPdJx!<XoVvQqjj5r}0lov=$j2dvtH'
     'l5Qd#$C~w2yHT1z22f`9qzv6Si{3-TpHSvScr)}Gpj1boli7!aL5@HtfGuF9z*YfuzkOfxoF{TUXX=fQ{rJI_^g)RU;UY!j!kr>894WqgEmV2{2IwMi*l<IssNcTtbK^B~xEE7$k59ap?ePY--V_oU;|D*&B$R6aw-ztLyjHZ`h;1}>)h&nr'
     'c$QH!N8Sqj;!y%j_<oMw1u~H-B0f_=zc6MQFSlH@QabQdqZ%Dp#DFY%{7E|-`QrfYymchtVji#I1~f{Y8~y?P5r$)10q@_VNz}4rnwvLoc`IEfiwtr(@TUsfl_49Nq`7T}{EYbdAW#AkP7CFZwBRlkNL;Atyqp%lPBjh<4hjDck(B?v$kP6N'
     'vj*P6J;~VL_z^`Tq$(ec_GYS>{JA8mWb*8s>q3U)kK~TDJe=o59@Ozhaa&z^s@mO4m3oE~Y8hY^IssJv)&&oU)vKP^(DcIjT9a9EW1KUFh9SFS4Tb3_cU_UKW9gjJCH?|8<VgxUs;@@-SUOLyn_f*g)ZV(8E4o&@|Hy2hmZB^7$En%>k?=}K'
     '!sEvRD4Zc~H#JG(CX`i2KWoGsAjLjXps|I;u!WFH86<{`$~;@vQoGb=#AubwWplTVF_b(l@w>`PvH0HnLNYu_*5m68Io^jKMXx_<*2gwxru83w1kL?2niII|FCe3AuL0oS!y1s?+;!Fo>OG9>W3pf-Gla8jE)$(toribyH`ge#QEtJ#fcz{?'
     '>1D`>@C(09e$&CT{Mwi5wJZXlja)?+sY)Z<)X@7=o~>4BHu675`9GCk?t5KNBmm4(<nz*=cIp4qWIpL2Qb}G%7i4l-vC7Ix2X&NUyS~U)6VSg)Q1#OZNUlbHz~q$bqx@2CCzzECO4?LL5luQ74J2+H;(g_{_%;&X)_{AH&YwPD%MTqGHyMtO'
     'j%EK)C)>+BVEZr_8t_XErf_`zb#zT3Ro7c&E5!!oFcDZNV+zSRE=4WIr)Y&Pf=)=lL7pYx%=1-@p?{1SFlG9+A&3u1TJDMA8xDT$7(N-smk6JTQQ2C$NsNFW%deEBUplr*uD(Z}5K*<ws%dRIzYbctp=OJv2-IU)L4qU&#c;r0-H(Q0TjZO;'
     'VBMl8o03j>9TULAG`c_)c}&I&K%#lPinddrlyHeU)uV%Uv4C%#(b4$idFNhQgUFPz5Giyd<{>!;`Csg#yyI~@X^8hlREwP77m{u?8ObD>CZ9UZ6D^+0Vj`z2s6(ZoA&zP-wiGW%*G_?^GzBm(h}&R;a;X3!?WX+j45QG9ffz<`snj88p{eJ8'
     'NMN}FdJ&;&#qJfBW!c>$@{$dIi?X)m@yu5^0CgSoNq8E6pc2UzkC(4dh<N+T^^TzdZL{wFvZJE_#v-BScG)d^l=W0K2jGIFE9DLVa>tOr-1iQ=Ar+461{Q4|4!%X@a}rVU#N~257hE@kJ7<)P+Z*4jUJs7qKw}P(N~}jS*OjbM@}o)_B+gmI'
     'OsvCzd1Tdq;flMmv5uYTU3^ywkij=p&&FG~Xm{dYr3e+~{BhC$UTrBJN^a#ZgxSMA3hF#C>CJ39L0uUNQ<tN|TxV&5At<QuK3)x<#%jOVkA|xKKEZu^5_GYA7oQOC%--d9Dyj8e`xWq1Stc%01uJaVnTFxJ!$ar14ufu`=_dZnLm*^t<Fbc='
     'xY|C27B50iq;{qX<n!q*IvDe7)f+PbOjI~KwD;<ev&NOSMVl*JHqngqozQBDi=!2nSuRw_$gVI%g%~ia1#gpuGjneBMZ(UWg^%0R#7f`?T+p87jd7*Q<JepstvQfl-+TlaGnLHeTysgNSr$d(YHUOFjeEi_+C@}qx6@3yozVJJ#wnS|45w42'
     'kj`r9jV2_-5I&<}HO_CrKf*?*;{)Gz)D+^`QLfw<v{+pZH4${EP$iE*69gg42r0&91FiB1D!Bv?vR5^bn-Q85DUcYAg`{`iTy9Nwv{6=~OQ!FT2-979-|GmwlF%%;jI(TrMR+60UgM1wMwoj1fNJ6W>+HHRh5%77D~xz;QlJxx5j@37=jcJo'
     'vMOJ2b{F66?yfScna}ytF?=cG9=JDbE<2BI*aGd@SJ911b!NU442m=(D~#L`qrz~@;K;`gkgOl4F?QpVvL(=&N?T*eAXMNR_EMBP5LR<l%Csq6>sLtC`d4R8{c6b?O<7Wpn#kc@TlW*wK8AxMS(AWKQB@r<N|U3g6ct!{h0`|1Uh^i!ayDf%'
     'JxXel<B)I4kg6&E`RF;^+O05dXhX#5&7-H>85{#Jc*k^=fEvfSY5|1^-QDdq?_odO2A{?GZ`hI${|*|w?UiOrVQr@+UxK=DouE&j%}<k2n_h>?7oVzPflMTu-X&i!sCH<o!K~vQ?EoW!g1UZ8gkB1GgqH|7U)DPOtD#4esvDDz&p8~dQv!D{'
     'kUwSV6m9Aq9Uq3hcDvqNLh&Tp!`O7)Iq&&jbN+y~1;c@=-m3hRwqNqH;$rc4O5|)!(I)W$aS6Y2^rdX$PK%K3aract-JKORRSKdiXy!vs1*=OITlP#$3HcQhtNx_f{(Q{Cskr5i2+1-kDfT=ET03qbh)DIsPi+TV$R|&(aFP5j&e;%kWPDh3'
     'Ax)pEmMu$$8+5%0^B(aDJ^g{N%dWWDI9}keFZzpB3?~8~(OQ6izv*-NC<KKskzl}+c>06Ts<~A0QSQiC)irP^;FH>ISqbk;(J7FFUPn$ij51-{O8Kx-0xXX)z>r#H1fACaz>7sPOOU24HdxvIps7VxeM&9Q+U=W1J$38w{Ar-4YIZ|cc_bW-'
     'Ec)_FQx0}<C4gE)$*Q2jAWCN<Frc=o(sU!^o2XbI2}`gkZIn@&aN>!F^-vK_E!vFzXtosTSvquFO1xLzT(Wf>rL@<Uc?I_DShmUhp8I6-pCSJleeX+m(Y~%)dyC2JhsT2kZeMxgJ%|VVfH}zNz^!UWQoKMew0)WBKWCIWb*{ApKiXO5o=uLq'
     'L>Bsa(eOX0E$eZOVW*+L+@2laEbOk>W;`!zTW{|&ktGt?9LfG8U>(s4HO6h*o^`xq2d<Nbf{lf1t5xj^_}@-L!m~<;7z^+L5$^C%?lt+K6=DEA5DJ|%Lfpjln{iv1tw`UjAW<n5Ae4~fxtZz4;b=9+T-uCZy&E$-`dU~dTwO?~!czfiBm&uz'
     'nfA1}O0KCq`8vu$0-I)6{}0fC5$6@u(}JZ{r<~T^3q4AKzpgpmA9{=<7Ltmobgjg#$HRl?&3Ir`To6tcZ1qaf^+ETJR)E=5x}FJxG=sbj)&x8VHrFcJ@&VShy7bM5DJEnR5Sc5k3PO<ko^n_m%bb%6+6=WVoq)FVNxDZ=a9uGY$<1*;iB9xY'
     '7F@*+qpJ1RspnwG*TssGuUl4ZFl+qS16V?T*I%9hlwdu?I!kvX{KFl67p?Kyu9VA0XM`>bfJ0TP0C*Qx7-9QWL>dk%h*UjVv--YHl7mg<))f}wi8xYQRlnYp(jq_>TGDoIqMX`<`S4`lK8p2XsX2OBlgedxBav}}vPPc>7NnrA=_=z&s&C)8'
     'H{(=PTp?x$&rnmtu)>$D{$wi@3C=#eBmoM)cCjxQhZ<o-kaSd#$!Z+jV*F5&$3zA2_cuR$|EJD<Pg@M7kr@B*-_Z;4;YfD7uc#fvp>V6vRNuV*%PXdD1*edfm{>&FLul7Ty_Taf&>WhY$I3bCyee2$2ZqNt+kgK08m4^Cx0!KRccR8jXG~U6'
     '`h#1GVN&<^)Q?*3HvPtTfAMDcg}5{v+}|6~nrCm{pfNaGf$&g*C__(b*AHfskSb2KS|+fwFpUZP$D5goiVfZF5pO2is?pi1K9A%k_iDFwWQYDGF~yWqwPo^BP^OB$g#f9{fLvUXp%~VId9>^;9dbcPyf&n3pVQ}&^ZVTr^A~XiOPoI3a?f^V'
     '5&!mP*r)BfS5bo~;ESL&N)FdCSAWzMA*i^au)?{Kd3Kx*ax}K+=J@27wM8TP!H*=P7Ze20H{!Dx9%N+JziWKnPUp!UM&0^AMVCIU%b69!*i^A}sDkPTJEsibbmB~Vmyjt`tU8%efY!w-N#`b1Y2izH=CpUDsB~Z??!(D9hooD~uGp3(i{}PN'
     'oem2Vnm{F4le_`U4oATQW`bry8CDgzhzb^v=j@KqP`AJ~q(&J66&)yAd==9ypQaQRZU12Q{!$6kRA*TF_VA^!-BgAFiyQQeo(A^FSI(fWhfp`b2$tfCwwcj_&E&zBZ&15o9x@FkPL#v^%_IFl*#9wpBCPW&5r8EK(f1&?k~4IFG0gK(2eYii'
     ';4QW0M5bMkAm4>XuLgooH^xq73NiRCy(P<^R*SwbrSX>PMmd=h%jQgpvnRuIbI&?32}(_%(L|Q5=?ZjyixYBsaGn(G549tm#a4nX-Yx@l7sB(BPGl$oLevCc|F%oui<oJEFgnDB&j$nVUZmCP?NtBCN3&!MDAt%SFFiq^`xGv+;<j6B9qjC9'
     'VY>)rf2adP??o}!<Z9YujTADZ9J`QA9DwIVy%9R}Mn!p)3!}--n%mabS4=xFjY6!NE4xsg)(ujhTMou5^M?MCY767>er4Qf=A@wArjB|^1>xVn@Bg)G-NRk<)VCS*hqa-up9NjRx>jaVC-)b8i)Yo9*{i=^Rn3!C55e$zPrabBknWtlV%mG2'
     'fv|$J4sthl;>f!&=GJHowHC8j)dkmKST;gpO~l*I^F=bE&e+|Y7oD1;C57~8M=d_Pg~1-!gqXU*B!lY}qUFI}wxF|8mEX}Z_hq4RQIJW)dXQ1mjWfSVWrqdEvaTRLoHr@bM>{RELT1*5dsvU=qA|iw!l7L%wB%w_Y_;^G#qcp_M~Gf$!V1f2'
     '?-yIu`wRu9o6IgnDjY-Jmcvc9S!KlKEk%t_uwQnUKWac3Q%c^M`Y~OD)`QuLjKj|3#Rd&j7+Jl+s5;V!0l9C?eydIVMv(X{6oIx(#|?5%S&6myQcv*3)LPJdCfycYSM_dEDuMHrFJ6;>@`mwpkgi?W<wKUCsJ?}X{Q{7JDQfMBc}?{&u|}tj'
     'XN^0mCB1(%KU1AUtF>FG6@{x1Fb|=TmBnPgded7|f#e(NCdTk=^r1kw9&5i3hKa=2rJb)Y<4d`*37g7|T4Q7nSIuHfGErl^tD`QhJv@k3ExkOCMjGsv5Upqc*D*77dZy2ns+es8B2)z^&;{Bc!RX%%2}p<eG!&S#vVM2VOc~RPJLhIe9p2vi'
     'CY(9h$(%_y^YLa;la_d`ERL76&SL|I;V<PIBxA1d+9Jb<?rwh8!6az0n4A}*YT%tM7+j}s?vnfOI~<0pvOvP%C=8B87!Rg$=GN}OZM1Ffz!=n~UQ6Xest@(tr_SpgrEuD_OH6oAsW&6JN@bBu$_jE@J<E^|qdPoX3zGE90Igf(bF*^;b);aW'
     '=1MbeyYA6il-&z$HJ>j^3MV(%yU(*)4YA-VE+VN0xZ<>!;85`4W+J?+)5T;_n{m^U_nEHSDbHwngKz73Z)LQf?g+A&>S<S160f6JthT-Hw>fMB8zGTf0)ri;3s=_|RLS*O>Ufd&rXzk@GLp2!XkhK7C9E5%hS*g2!j2DTz^1A~hEv)XwiE`I'
     'HAzbG?McpFBL1hvV)zPr9`8%1Jkz%$JSw_FQ^?1Ih~8t05E>%zj95A|+qQ^K3Y%?VdRMfp)=KbLQ`t1>E628-N(o`JQ@y#M#>mxDRdKCYmgGWZd>^W{cxhidtB0Q+n!f$2O~*9ij7}bEo)X8qLtOihT5+u@cJ5K^SB~wfq4=|yif&`s+W5o8'
     '5<<Bd|Nj_zj%37y!q!GR50z!Mi$F`|jDmF|cB77~3YM_vR17zb7MREGjsR*Gn_+%Cm5Vc6aSJJx+^vMyGOD+UP$Fr>%20wda%0k2PT?|0^zc6$$Yu9ZBf<vnPiCM#S-5XEaIK+t()&mbLyD5dTqcqA_q}6DS&PE&6&t<iCt$S=B{G^}Wp@H+'
     '?R+a-LWINm3RtM_wMOq&QANY_Mpg{fRl3;q_M4UO<|IbdSbOKp{)L8n#}tQsxw`WzY43dd>g@+Km|So2Ypk6`vc;K7yYMu^5y30x)k(G}^^awu#Fj89tv6+S3t|zF*gPg@V74hIgZ|*8M_r}69AjbxC-M_APt&_wl{!8>PpWq^mowp4^lEs8'
     '2YqDEU?Oz!!`Q@e9h+!CThR-c@xF=N4=vMySzZ|x9P;AsWCAy$?uK32S(L<6L|<6*(Go{$aA6d(#o%r6E`$ZQqZn8F!|1Yn6Wev~J~`Yoa!RoqiVusel#doKH>obvqn4;bK@ZHr0C0{-eUT39&`z1QRg*O>33HoJ&(ISJ`557!wil9T=$35e'
     'yzEMu1i*Aya|_PfLB@+=b5(LN*LXH`B6Xao+4fY^Y8(O*6G|R<-dOaXHmA$->V%sQ;1y9|55t^7QJ!H!4SaS}+Zs{Rd*pB`;>y0ku{*`bhXl%=N<?6^RoK9EL73zV%D&9<t5%V*+}EaH6t<wFvFnc$J=PQ}>uC@~n72DB*38k0N@;f_qvJkp'
     'XFoGS9;vBvwoqAH2YXuannXH-UzkldM1ZUW(hqMtR3#svmr8=U0Ep8JMS<$#a)V|Dt{B1Lf|3Mv5q^YGlLJ-Bpukjz-)>xX$;PJaPNQ;y5h=A+J~BlL%)Pof>lnk4*`h*UPytug78rhfP;cI|BXv&f`0>`uLiEHPvg(@RrnQ@QD+a&sgsfJ*'
     '9$r3Du!nNm+ZS(N{TRCaNf@8ensyhJ_tKAE32MCov7wC9F||#@;3&?!R0ciVU}=l9Pv=;;(a8sZ8%9^9Pk?%Ke}cBAUM0%v;`nXUHpFu-t&FISl~xD)Ao^!2%i~a#=~Kqa15e34dXpc^NxYeeU`4Kag02N8vQht_nRkYf;vCx8QDtnSk4xrP'
     'aES`Zb~xs4`b&vH_eLwZN^v<={m+U(G)3EGSz;g}mY$;(0XCh`J7i=c%H9XQntUh6ee0LXnpDl2hQcP^LVrzpWgfQnG`Qnqhx0$gIMKs<Z+&p9=?LedZ|%kl0#gha5GCfuie=i>;gn=+3?iM*#1gIabPrOv<=@Og-8z`0xt3cRa`_hu{~uxu'
     'IP0k)BZ2xtKM~UqztCsx&LTFK6$#4wZe%l;XTZWv$N{_fzA>rqn8F>;sVPA3pmk+RKV14EV^iDN9MYQ#ja}H=KuuZ)3ZI?3km<eA2y^bzz@~62iy9#jq8~+ZZ)#D)_4L^UKxR(6t(ynP8)sp8u{EyL<H4sQ%`;C)#k=%g0=$l+Xod)B=tr=)'
     'J4C>+L4s;C>Ybw6jH+z`mEWXL?Mi@`F3Q*fiQ1G@9Ja+KvRgi=Agpwh>`W7Q3_PivzIn;ctfd`B`BbDfw4uqYoKLD9y@eu3(Kk)y=7yvCdUJ-&dqYX)SXUUgOXdQxwyx_*Icw<}GxmVJXE`1Oc<vPIJ@i*S)rheBTt$Ucf*?^K6<4$7dMB8B'
     'CK6l_3*36ASnJd-lWLS@MT7vBLa`h8QujU5o`JDcoYQb4_!So`HM$ZZ>F@bmxh8|eGN=3|xi+lgDtVn#9u+I2R=l+WfON^Q(-W>4#z#I0x&wO+I4k~rt?GXn9^MI-$8`(7&@PE*ZYA(omB@PLZ53wgbjEPkKn1^1kJ?ZWK%1gus?I6$S7Nxs'
     '=O?YD(9dMqq$+L3W*^!|@TCE~4%Bj+vpk;v%G_Ac?KQRr(6q(kye>&N_BZZ!oCPqT<iZW-YPdq;+j5^4ck=Yln~2JO<fRm@y9dvJs*rvayxYevVOQT~SU5dVf-PZZnSn;(Def0?GVGSAO|QA`_I{GZ=(I+%0MZG#AO#E~a$q-Mts$dh(J04!'
     'P~FK{Ty(!t`B_+csZyJ{ZI+XAxuF(SjY5e-Dlmx&A-5NN#TiXFBq~*@4o+b}m7ygFGriysvRjN($BG6E`H_&|ON&986nP4nJ){=tXVNF2&I>?;R{f<T0<NN^$o{*C;dg3n{u9ymgB|LoR|sh$5EhcbdtG6~n1b@=H6XG-<$3h9cIjbt>3fI*'
     '^$_dlpGwR~$r^)*g6y9RGK9Itt1RH7o$+zmW-hveW4>$0FEO2Sxsx+Wao}-!ISoh8B$teI=BA7!r+zfLpOZJ0lhW92oqZdZMvo`mh)a9!$ppKWOpZH&JPz*p#ZV=H1_DahR$q^hyNPz4jv%}Ma5^htkE42G?V5d(g6!sHo%@KypovB}i0VV`'
     'wm5xs<hJ23?LAI+18Z|bM!*)$3JmULoyAzUK9KF&C})_9!B#CtvInRZ^$FSS=3)l6%cFv`dLs;`><m}9E(<Te==6RK2|4J>t!g6<qq87hU&Q&8dZFR5WB6mwE$JNh<J&&RUvV)Ugim0gombzzG|ZK8|CbWotEVS=cx_C9?f1N(!l^K;_(;Ga'
     'hk~OUgF{he8&d)Ul;SNe-|f7@wOB1EfC<R1E=oA>@Z^n!D;L9+OoaCi3?M`0U@kUWlsJfe&<i?3mk^_fRgSGf)gW(ujJvpF)4vR{>^Ae|p80N1VQX=JuQH`7_Y-M(Xtt3PvUcBmlMJK2f<xp3kVW%*W=6Gc3xT5vlfBRJEHXf;PYMEnr-wt9'
     'mcV1<{X}P%`%AWr|JkRFYl?LtN-X2hdq6uLu1QKma|P^!n&2fFwB-Jd)fuq<#UwcKH~R6L`sH4>>G+d6nF53r3b%HvaELzLtHy2wr#re4>?$oM)XoO7wzp0b`WNHz!5tf*p@a1)P6qG}3Cew4*BYS+=_0AX?~(XocP|!Jl*ge#w^3S+8iSq<'
     'd0t#WaZ%o5wbZRQj-IyfEABYNsMRI+32!T0?^To%rjSA}sj4D=TZnKeA@v~dgs_Sr9~mI73r7SKhH+ig`AT@*@d9;$Z7+xK>A7nvPh<3at?`JRa`~A$38!LzMbRl*$_R<E1F@R6s-iHHN*FWKR*sEFiVx%6haz=>W$WI)i#zSrdog4aIvyHB'
     'kPpldx~hba54gg;Y%;5##imhY!kNj3r{dxBR-09o0Z(>7kE~werfH?3*s$gGkiazdmJ$^bq38-LyJ$K6VH@<Zn%ax4G&CJhBg_8RbWfliHi#mcT*tfU+-VCGly;Tk5<>>4Q`Q{<p)mK1D+H{(%nBI|MAXb7l|mubni#r@R6WZZjKeh~^gE<r'
     '_&zV0tKW60&F|P{d7G!bZvoPcczLhV(6`#?x8{^3PJI324{zTZ&6*h_%sbw``0<11=k^c~-}D|+W#tSup<tt8%?Cn(3ZYRdiBxmybQ5252zN&Q&Z3-V3$5=7M)Nu8B7B={FU;`}6HQCQKn6f;A`tq@?F2}zjQvvAfWd&GpGV7Bw$mL9f-i!j'
     'o=-VdDnTnd)lr?D>LErcvhkquy}#NmLgWD^f2uK-96gl{{-gn<1U5yGLpom>JRL{`M7+d{7cph9auIgp@I=K9nL&&?4{fYT@2Hw2`J60-JnODdcf-K64Q%VGZ*)h-hH(0aVujy(dM|JqqMr<k3fxNhc+^+I!&AQU+<S$3U`YD}Y&_4xc|X3@'
     'edA-HiZ?Wiu?CGu2mAS7WRnOll<pK6GytmZyk;O>+oEIQb$dEJoT6hjlSQYyi8Tj1bcZ%NLlr5W`Hw{?gUInQjvLE@QGpP__q2>2<+5lbf%>?vojhFL(#=Svb(NfoI~N5E!SsX&)@(d~DUAUZN_FIz#AQl0T|0gRU8{K)aiPEz1biQ9(Zk$&'
     'dOZQs)%hnv(_d#<TsZe$fdFQJVHPa@l}7HMqx$9A9!|26kZshh&eo`Y*Qni1D)$bZI$6+KI5wPn9^;(d`s#ZHYc$jbl#((PpVeD8hOMg&Em9jR?lQ|M8k;T0;BWV2MZ~4qaUbyRaitX}mORwP9=yk&P%nP8bFdmz4etvpgW(K%2Q7^ZZ4C^2'
     'Sqtpui5`FGbHiGI>{W*2YNJ7ot-!ch>G{Gs@TJu*>5eg~3XO*VjfbMy9tD>i2A?zfeGVUOO&McSr1=2f?6n;@!51>7YL_M8Q<<n^v^N5C?1a?0*jX7MLHk)SVa+JUWS5(gtBHz)MPCKdGnD&pduGuEZh3gdo{uv`H)?Wtes1(*2j$4jvf->b'
     'r?{e71sRPoXXn)%b9niZZTtyPKT<sW$%e}_8Al99178GcQ_G+-PnJvUr~wq<?5+b0XS3ou)*QcUTu`yd9ggZ#Gy`Md;VORTc0`z~EZU>Ob#6A%xxc?Zce@e6>S`*;;+DwrDD|?>4v+4@4(Tnq4HY`lE;i`5$qI&$3g{>u^HOqR(rAicb3N9a'
     'Txj^Ewgd}%c#W?42kl%zB~p3rspgcWs`;?yllqIYl4RqFTBIr99PA2OZwy$c99aV8tfw_IRKT2;dvzW6Mnl8niV4x#`g#?Yu{H5!@{wj9Nc~O*v{2eP*&wK@J&pv2yow*Uf939`l#LDLc9EU783CpaY~=-<)+Yw+z!z%COx@E(b90UxBufrQ'
     '(W7>66s-B}wshbA1l)<!*Vyui8(JO>dlpUZvJgQ!p_9TSh!p{MV~+zKq9ckgjL~)J>3IMb`B3Ox9ie{S>XYNFM7;1^T;LX;NQTki<}C#x9+NjYHr?YM5obw~DRZoYl0+h>M$%!P6-Khj>=KhI<%N5*MA8LCaNxFy-Uz5`tMMjuQS=r-n*k_u'
     'FZ<U~lCxgH4~jMq>;sTjn79K#TnK>^wA#2pBQT9|ktcJI=FaTf_2Y6t7~oEv&KQQe$JWCk4losqny#~Xw`cVI8B1$WN&J{PwbHva0hgw`D&idNZbE^S444Mmh=Epd69rWYRo;b}Ccyh->q80=qOb+ZHsQQ5^M2tNx{T&jNP}{&V81bEopB63'
     'E7WE3!^{7C^|fpSVO=`+^u)t4hUeDTktoh~QGkjE63(BnP3Tv`07^IERbYa7)FC|(OSKZpzz>orvR$wa8tlUynTIK%p}O_QM6=A^9zssmeOM2TW|Eaq4DzVcy|`lBwBdOuV<8U?K+u{_5wE9HvS3W7SdC{o?dX!>3wB#$QeTd#MM8B7smwU0'
     '#8NZ~=W))bDl`DE!Re(OUpD35viM1)go?UHQ&bLAZfhw@mQSw|Y#*w=au|vFDmqCUSM;33@O&LFl$S|vez$6)<Atc0vftOBiNI{Ic|zx(|NRg6H@I7*eYsEfhFWa(?4}JfOD>2W-LL3R!d4JRepNIcXqi<yiboe$`!pTc!<mz-{>_WmZ{DlA'
     '5*=%rTnTm_+{OQq%Q?ew(<9Y|{_pe-g*N)NcTab{`WhHAT`-qiY>Pf+nh*IJ4*<`<c=ILzsQvT%58u7|{zHI9{3qYMhKqoQFTZ^c7v8@|ggp4aB%?F(')),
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
print('ok ADJ_PART_FILL_20270102 applied: what an adjustment buy of Icarus or Icefield has bought stays a leg of the condor. The installed app does it after the next build, a VPS after its update.')
