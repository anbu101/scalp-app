#!/usr/bin/env python3
# apply_same_strike.py — fence SAME_STRIKE_20270101
# apply_same_strike.py - fence SAME_STRIKE_20270101 (TD-443; DEF-437 to DEF-442). Goes on top of apply_order_faults.py (TD-441).
# 1 Jan 2027, Anbu: "A buy/sell order of Ember should not close any other strategies legs (if same strike is choosen by both the strategies)." Then: "Fix them all".
# Zerodha keeps one line per contract and account. When two strategies have chosen the same strike, an order too many closes the other one's leg. Six gaps, now closed:
# - DEF-437 a stop order at Zerodha that fires in the moment in which the app takes it off is not followed by a second order (Icarus, Icefield, Ionic, Timberwolf).
# - DEF-437 a condor's or Timberwolf's stop order that fires in the moment in which the app takes it off is not followed by a second order.
# - DEF-438 the same for Breaker; and a fired stop whose own order rests unfilled is taken back first, never a second order beside it.
# - DEF-439 what the user has closed by hand in Kite is counted: no exit sends more than is left of its own lots (Velvet, Tigris, Timberwolf, condors, Outrider, Breaker, Scalp V3, V5).
# - DEF-440 Ember, Sphinx and Beacon book a sale by hand within seconds of Zerodha showing it, and take their stop order off. On LIVE they buy again at the next signal; the alert says so.
# - DEF-442 a stop order that Zerodha did not delete, or that arrives late, is looked for again and taken off in the 45-second job.
# - DEF-442 a stop order that Zerodha did not delete, or that arrives late, is looked for again and taken off; three rare faults in how Ember, Sphinx and Beacon count a sale by hand.
# Left as it is, on purpose: two exits in the same instant, and an exit in the seconds in which Zerodha's positions are still behind a sale by hand in Kite (advice: close with the app's own button).
# Run: python3 apply_same_strike.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'SAME_STRIKE_20270101'
PARENTS = {'backend/app/execution/broker_truth.py': 'ORDER_FAULTS_20270101', 'backend/app/engine/snx_v1/sphinx_orders.py': 'ORDER_FAULTS_20270101', 'backend/app/engine/snx_v1/sphinx_manager.py': 'SNX_LOT25_20270101', 'backend/app/engine/snx_v1/sphinx_stop.py': 'EMBER_F_20270101', 'backend/app/event_bus/alert_words.py': 'EMBER_F_20270101', 'backend/app/engine/ic/ic_group_manager.py': 'CONTRACT_LIST_20261229', 'backend/app/engine/tma2/tma2_trade_manager.py': 'NO_ANSWER_20261228', 'backend/app/engine/vet/vet_manager.py': 'NO_ANSWER_20261228', 'backend/app/engine/tsg/tsg_manager.py': 'ANGEL_STRICT_20261229', 'backend/app/engine/brk/brk_manager.py': 'LIVE_TRADES_TABLE_20261229', 'backend/app/engine/orb/orb_manager.py': 'LIVE_TRADES_TABLE_20261229', 'backend/app/engine/scalp_common/live_exit.py': 'NO_ANSWER_20261228', 'backend/app/execution/zerodha_executor.py': 'SNX_BROKER_STOP_20261229', 'backend/app/recon/recon_core.py': 'STOP_AUDIT_20261224'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_same_strike.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/emc/test_ember_same_strike.py',
 'backend/app/engine/ic/test_ic_same_strike.py',
 'backend/app/engine/test_same_strike_exits.py',
 'backend/app/engine/tma2/test_tma2_same_strike.py',
 'backend/app/execution/test_same_strike_ledger.py',
 'backend/app/execution/test_broker_truth.py',
 'backend/app/execution/test_broker_truth_mutkill_exit.py',
 'backend/app/engine/snx_v1/test_sphinx_stop.py',
 'backend/app/engine/bb_v3/test_beacon_orders.py',
 'backend/app/engine/tma2/test_tma2_e2e.py',
 'backend/app/engine/tma2/test_tma2_weekend_kicker_live.py',
 'backend/app/engine/tma2/test_tma_fill_truth.py',
 'backend/app/engine/tma2/test_tma_paper_fallback.py',
 'backend/app/engine/test_fleet_adversarial.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_safety_layers.py',
 'backend/app/event_bus/test_alert_words.py',
 'backend/app/recon/test_stop_audit.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/engine/bb_v3/beacon_engine.py': [
        ('        manager.price_fn = lambda sym: self._sale(sym)[1]            # ── BB3_LIVE_20261229 ── (KILL and "Close this trade" sell at a price of now)\n',
         '        manager.price_fn = lambda sym: self._sale(sym)[1]            # ── BB3_LIVE_20261229 ── (KILL and "Close this trade" sell at a price of now)\n'
         "        manager.kite_fn = lambda: self.feed.kite()                   # ── SAME_STRIKE_20270101 ── (DEF-442) as Ember's and Sphinx's engine: the order code asks Kite for what the exchange paid for an ended contract\n"),
    ],
    'backend/app/engine/brk/brk_engine.py': [
        ('                self.gm.close_trade(reason=R_EOD)   # LTP fallback inside\n',
         '                self.gm.close_trade(reason=R_EOD)   # LTP fallback inside\n'
         '            elif pos.again:                         # ── SAME_STRIKE_20270101 ──\n'
         '                self.gm.close_trade(reason=pos.again)\n'),
        ('                                      tp_px=pos.tp_px, m=m)\n',
         '                                      tp_px=pos.tp_px, m=m) or pos.again\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-438) pos.again: its stop has fired and the sale of it was not through yet. The price can be back above the\n'
         '        # stop by now; without asking again the trade stayed open until 15:15 with its lots sold, and another strategy took its own for gone.\n'),
    ],
    'backend/app/engine/brk/brk_manager.py': [
        ('# sell. PAPER exits are engine ticks priced at LTP.\n',
         '# sell. PAPER exits are engine ticks priced at LTP.\n'
         "# (SAME_STRIKE_20270101: the GTT's own sale is looked at. One that rests\n"
         '# unfilled is cancelled after STOP_REST_S, and only the rest is sold.)\n'),
        ('\n'
         'import time\n',
         '\n'
         'import threading\n'
         'import time\n'),
        ('\n'
         'STRATEGY_ID = "BRK_V1"\n',
         '\n'
         'try:                                                       # ── SAME_STRIKE_20270101 ── (DEF-438, DEF-439)\n'
         '    from app.execution import broker_truth as _BT\n'
         '    from app.engine.scalp_common.live_exit import closed_by_hand\n'
         '    from app.execution.exit_order_driver import drive_exit_order\n'
         'except ImportError as _e:                                  # pure-test only: the exit goes as before\n'
         '    write_audit_log(f"[BRK] exits cannot look at the lots of other strategies: {_e!r}")\n'
         '    _BT, drive_exit_order, closed_by_hand = None, None, lambda *a, **k: (0, None, [], None)\n'
         '\n'
         'STRATEGY_ID = "BRK_V1"\n'),
        ('FILL_TIMEOUT_S = 45\n',
         'FILL_TIMEOUT_S = 45\n'
         'STOP_REST_S = 25                                           # ── SAME_STRIKE_20270101 ── so long the sale of a fired stop may rest unfilled\n'),
        ('                 "sl_px", "tp_px", "qty", "lots", "mode", "gtt_id")\n',
         '                 "sl_px", "tp_px", "qty", "lots", "mode", "gtt_id",\n'
         '                 "entry_ts", "entry_oid",                  # ── SAME_STRIKE_20270101 ── a sale by hand must be later than the entry\n'
         '                 "stop_ids", "rest_since", "rest_told",    # its stop has fired: the order(s) of it, since when that is known, told that it cannot be cancelled\n'
         '                 "again")                                  # the reason of an exit that is not through: the engine asks again, whatever the price does now\n'),
        ('        self._close_next_ts = 0.0     # earliest next close attempt\n',
         '        self._close_next_ts = 0.0     # earliest next close attempt\n'
         '        self._closing = threading.Lock()   # ── SAME_STRIKE_20270101 ── one closing at a time\n'),
        ('                               lots=lots, mode="LIVE", gtt_id=gtt_id)\n',
         '                               lots=lots, mode="LIVE", gtt_id=gtt_id,\n'
         '                               entry_ts=_now(), entry_oid=order_id)\n'),
        ('    def close_trade(self, *, reason: str, ltp: Optional[float] = None) -> bool:\n',
         '    def close_trade(self, *, reason: str, ltp: Optional[float] = None) -> bool:\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-438) KILL, or the 15:16 job, in the seconds in which the engine takes off the resting sale of a fired\n'
         '        # stop: both sold the same lots (a naked short). As in Velvet: who comes second sends nothing; the engine goes on until it is closed.\n'
         '        if not self._closing.acquire(blocking=False):\n'
         '            pos = self.pos\n'
         '            if pos is not None:\n'
         '                pos.again = pos.again or reason\n'
         '            write_audit_log(f"[BRK][EXIT] {reason}: a closing is already running")\n'
         '            return False\n'
         '        try:\n'
         '            return self._close_trade(reason=reason, ltp=ltp)\n'
         '        finally:\n'
         '            self._closing.release()\n'
         '\n'
         '    def _close_trade(self, *, reason: str, ltp: Optional[float] = None) -> bool:\n'),
        ('        if pos.mode == "LIVE" and self.executor is not None:\n'
         '            # ── 1. reconcile the GTT before touching anything ──\n'
         '            if pos.gtt_id:\n'
         '                status = None\n'
         '                try:\n'
         '                    status = self.executor.get_gtt_status(pos.gtt_id)\n'
         '                except Exception as e:\n'
         '                    write_audit_log(f"[BRK][EXIT] gtt status read raised {e!r}")\n'
         '                if status == "triggered":\n'
         '                    write_audit_log(f"[BRK][EXIT] GTT {pos.gtt_id} already "\n'
         '                                    f"FIRED at the broker — closing row "\n'
         '                                    f"only, no orders")\n'
         '                    self._close_row(pos, px, reason)\n'
         '                    self._close_ok()\n'
         '                    return True\n',
         '        if pos.mode == "LIVE" and self.executor is not None:\n'
         '            done, val = 0, 0.0                 # ── SAME_STRIKE_20270101 ── sold already, and for how much\n'
         '            # ── 1. reconcile the GTT before touching anything ──\n'
         '            if pos.gtt_id:\n'
         '                status = None\n'
         '                try:\n'
         '                    status = self.executor.get_gtt_status(pos.gtt_id)\n'
         '                except Exception as e:\n'
         '                    write_audit_log(f"[BRK][EXIT] gtt status read raised {e!r}")\n'),
        ('                                       f"will retry")\n'
         '                    return False\n',
         '                                       f"will retry")\n'
         '                    return False\n'
         '                fired, cancelled = status == "triggered" or bool(pos.stop_ids), False      # (stop_ids: seen as fired before; it may be gone from the list since)\n'),
        ('                    cancelled = self.executor.cancel_gtt_verified(pos.gtt_id)\n',
         '                    if not fired:\n'
         '                        cancelled = self.executor.cancel_gtt_verified(pos.gtt_id)\n'
         '                        # ── SAME_STRIKE_20270101 ── (DEF-438) cancelled = True also when the stop fired in that moment: its own\n'
         '                        # order has sold our lots then, and a sale on top of it takes the lots of another strategy.\n'
         '                        fired = _BT is not None and (_BT.stop_fired(self.executor, pos.gtt_id) if cancelled else\n'
         '                                                     self.executor.get_gtt_status(pos.gtt_id) == "triggered")\n'),
        ('                except Exception as e:\n'
         '                    cancelled = False\n'
         '                    write_audit_log(f"[BRK][EXIT] cancel_gtt raised {e!r}")\n',
         '                except Exception as e:\n'
         '                    write_audit_log(f"[BRK][EXIT] cancel_gtt raised {e!r}")\n'),
        ('                if not cancelled and self._broker_flat(pos.symbol):\n',
         '                if fired:\n'
         '                    pos.again = pos.again or reason   # ── SAME_STRIKE_20270101 ── its lots are sold, or will be: also when the price is back above the stop\n'
         '                    done, avg, working = self._stop_sale(pos)\n'
         '                    if working:                # its order rests at Kite: a second sale would go beyond our lots\n'
         '                        return False\n'
         '                    if done is None or done >= pos.qty:\n'
         '                        write_audit_log(f"[BRK][EXIT] GTT {pos.gtt_id} already "\n'
         '                                        f"FIRED at the broker — closing row "\n'
         '                                        f"only, no orders")\n'
         '                        self._close_row(pos, avg or px, reason)\n'
         '                        self._close_ok()\n'
         '                        return True\n'
         '                    val = done * (avg or px)   # (Kite refused that order, or cancelled the rest of it: ours to sell)\n'
         "                # ── SAME_STRIKE_20270101 ── neither taken off nor read, and Kite shows none of ours beside the other strategy's:\n"
         '                # it may have fired. Look again (3 times, then as before).\n'
         '                left = None\n'
         '                if not fired and not cancelled and _BT is not None and self._close_fail_n < 3 and _BT.LEDGER.shared(pos.symbol, STRATEGY_ID):\n'
         '                    left = _BT.lots_left(self.executor, pos.symbol, STRATEGY_ID, False)\n'
         '                if left is not None and left <= 0:\n'
         '                    pos.again = pos.again or reason\n'
         '                    self._close_failed("GTT_STATUS_UNREADABLE", f"{pos.symbol}: the stop order could not be read, and Kite shows only the lots that another "\n'
         '                                       f"strategy holds. NO order placed, the app looks again")\n'
         '                    return False\n'
         '                if not fired and not cancelled and self._broker_flat(pos.symbol):\n'),
        ('                if not cancelled:\n',
         '                if not fired and not cancelled:\n'),
        ('                                f"risk, check broker)", "critical")\n',
         '                                f"risk, check broker)", "critical")\n'
         '            # ── SAME_STRIKE_20270101 ── (DEF-439) another strategy holds the option too, and the user has sold ours in Kite already:\n'
         "            # the flat gate below sees the other's lots, and the sale took them.\n"
         '            n, avg, _, room = closed_by_hand(STRATEGY_ID, self.executor, pos.symbol, False, pos.qty - done, pos.qty, entry_ts=pos.entry_ts,\n'
         '                                             entry_order_id=pos.entry_oid, own_ids=pos.stop_ids or (), sleep=time.sleep, own_sales=True)\n'
         '            done, val = done + n, val + n * (avg or px)\n'
         '            if done >= pos.qty:\n'
         '                self._close_row(pos, val / done, reason)\n'
         '                self._close_ok()\n'
         '                return True\n'),
        ('            if self._broker_flat(pos.symbol):\n',
         "            if room == 0 or self._broker_flat(pos.symbol):   # (0: what is there is an intraday trade of the user's)\n"),
        ('                                f"{pos.symbol} — closing row only, no sell")\n'
         '                self._close_row(pos, px, reason)\n',
         '                                f"{pos.symbol} — closing row only, no sell")\n'
         '                self._close_row(pos, (val + (pos.qty - done) * px) / pos.qty, reason)\n'),
        ('                sell_id = self.executor.place_market_sell(pos.symbol, pos.qty)\n',
         '                sell_id = self.executor.place_market_sell(pos.symbol, pos.qty - done if room is None else min(pos.qty - done, room))\n'),
        ('                return False\n'
         '        self._close_row(pos, px, reason)\n',
         '                return False\n'
         '            px = (val + (pos.qty - done) * px) / pos.qty   # ── SAME_STRIKE_20270101 ── with what was sold before\n'
         '        self._close_row(pos, px, reason)\n'),
        ('\n'
         '    def _broker_flat(self, symbol: str) -> bool:\n',
         '\n'
         '    def _stop_sale(self, pos: BrkPosition) -> tuple:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-438) The stop order has fired: (sold, average price, may it still sell?) of its own order.\n'
         '        (None, None, False): Kite does not say within a few seconds which order that is; the trade is booked as before.\n'
         '        An order that rests above the price may never fill: after STOP_REST_S it is cancelled, and the caller sells what is left. Only when\n'
         '        Kite says that it is off, because two orders could both fill: until then no second one is sent, and it is tried again."""\n'
         '        pos.rest_since = pos.rest_since or time.time()\n'
         '        for look in range(3):\n'
         '            if look:\n'
         '                time.sleep(FILL_POLL_S)\n'
         '            fills, over = [], False            # (sold, price) of each order that Kite shows\n'
         '            try:\n'
         '                pos.stop_ids = _BT.fired_gtt_orders(self.executor, pos.gtt_id) or pos.stop_ids\n'
         '                seen = [f for f in (self.executor.get_order_fill(i) or {} for i in pos.stop_ids or []) if f.get("status")]\n'
         '                fills = [(int(f.get("filled_qty") or 0), float(f.get("avg_price") or 0)) for f in seen]\n'
         '                over = len(seen) == len(pos.stop_ids or []) and all(f["status"] in ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED") for f in seen)\n'
         '            except Exception:                  # (or no broker_truth: pure-test only)\n'
         '                pass\n'
         '            if fills and (over or sum(q for q, _ in fills) >= pos.qty):\n'
         '                break\n'
         '        else:\n'
         '            if not pos.stop_ids:\n'
         '                here = _BT.lots_left(self.executor, pos.symbol, STRATEGY_ID, False) if _BT is not None else None\n'
         '                if here is None or here < pos.qty:\n'
         '                    return None, None, False\n'
         '                if self._close_fail_n >= 3:    # Kite names no order, but our lots are all still there: looked at 3 times, now they are sold like any other\n'
         '                    return 0, None, False\n'
         '            if not pos.stop_ids or time.time() - pos.rest_since < STOP_REST_S:\n'
         '                self._close_failed("RECONCILE_NEEDED", f"{pos.symbol}: the stop order of this trade has fired, but Kite does not show the sale as filled yet. "\n'
         '                                   f"The app sends no second sale now and keeps the trade open. If that stays so for about half a minute, it cancels that order "\n'
         '                                   f"and sells what is left itself. Please look at that order in Kite")\n'
         '                return 0, None, True\n'
         '            off = [drive_exit_order(self.executor, i, symbol=pos.symbol, side="SELL", chase_s=0, repeg=False,      # cancel it, and wait for Kite to say so\n'
         '                                    log=write_audit_log, sleep=time.sleep, clock=time.time) for i in pos.stop_ids]\n'
         '            if any(d.outcome == "UNRESOLVED" for d in off):\n'
         '                if not pos.rest_told:          # (said at once, not at the next tenth try)\n'
         '                    pos.rest_told, self._close_fail_n = True, 0\n'
         '                self._close_failed("RECONCILE_NEEDED", f"{pos.symbol}: the stop of this trade has fired but is not filled, and its resting order could not be cancelled. "\n'
         '                                   f"Cancel it in Kite (Orders, Open): then the app sells what is left. It sends no second sale before that, and tries again")\n'
         '                return 0, None, True\n'
         '            fills = [(d.filled_qty, d.avg_price) for d in off]\n'
         '            left = pos.qty - sum(q for q, _ in fills)\n'
         '            if left > 0:\n'
         '                self._alert("RECONCILE_NEEDED", f"{pos.symbol}: the stop of this trade triggered but did NOT fill, or only a part of it: the price is below its limit. "\n'
         '                            f"The app has cancelled that order and closes the {left} that are left now")\n'
         '        _BT.claim_orders(pos.stop_ids)\n'
         '        for i in pos.stop_ids:\n'
         '            _BT.note_order_owner(i, STRATEGY_ID, False)\n'
         '        n = sum(q for q, _ in fills)\n'
         '        return n, (sum(q * p for q, p in fills) / n if n else None), False\n'
         '\n'
         '    def _broker_flat(self, symbol: str) -> bool:\n'),
        ('        """True ONLY on a positive broker read showing no holding.\n',
         '        """True ONLY on a positive broker read showing no holding (sold short is none either: SAME_STRIKE_20270101).\n'),
        ('            if p.get("tradingsymbol") == symbol                     and int(p.get("quantity") or 0) != 0:\n',
         '            if p.get("tradingsymbol") == symbol                     and int(p.get("quantity") or 0) > 0:\n'),
        ('                    mode=d["trade_mode"], gtt_id=gtt)\n',
         '                    mode=d["trade_mode"], gtt_id=gtt,\n'
         '                    entry_ts=int(d.get("candle_ts") or 0))\n'),
    ],
    'backend/app/engine/emc/test_ember_orders.py': [
        ('        check("TC-EMF-0293", f"{E.EN.SAY[ix]}: the user sells the option in Kite and deletes its stop order, whichever of the two comes first: the app says that Zerodha shows no units of it any more, and no new stop order is placed or promised",\n'
         '              got == [(0, 1, True, False, True)] * 2, (got, state()))\n',
         '        check("TC-EMF-0293", f"{E.EN.SAY[ix]}: the user sells the option in Kite and deletes its stop order, whichever of the two comes first: the trade is booked as sold in Kite, and no new stop order is placed or promised",\n'
         '              got == [(0, 0, False, False, False)] * 2 and [(r["state"], r["exit_reason"]) for r in rows()] == [("CLOSED", "BROKER_FLAT")], (got, state()))\n'),
        ('            m.close_by_hand()\n',
         '            m.close_by_hand()\n'
         '        elif m.pos is None:                                                        # ── SAME_STRIKE_20270101 ── (booked already, when it was seen)\n'
         '            pass\n'),
        ('        run(e, CLOCK.t, CLOCK.t + 20 + late)\n'
         '        m.pos.leaving = "EOD"\n',
         '        run(e, CLOCK.t, CLOCK.t + 20 + late)\n'
         '        if m.pos is not None:                                                      # ── SAME_STRIKE_20270101 ── (else it is booked already)\n'
         '            m.pos.leaving = "EOD"\n'),
    ],
    'backend/app/engine/ic/ic_group_manager.py': [
        ('                                      f"Orders → Open NOW")\n',
         '                                      f"Orders → Open NOW")\n'
         '                    # ── SAME_STRIKE_20270101 ── (DEF-439) it can have filled meanwhile (the alert takes a moment): look once more.\n'
         '                    _r = drive_exit_order(self.executor, str(oid), symbol=leg.symbol, side=("SELL" if leg.is_short else "BUY"), chase_s=0,\n'
         '                                          repeg=False, log=write_audit_log, sleep=self._sleep, clock=self._clock)\n'
         '                    rt["entry_open"] = str(oid) if _r.outcome == "UNRESOLVED" else None\n'
         '                    r = _r if _r.outcome != "UNRESOLVED" or _r.filled_qty >= r.filled_qty else r      # (unread now: what was seen counts)\n'),
        ('                    rt["entry_partial_fills"] = fills\n',
         '                    rt["entry_partial_fills"] = fills\n'
         '                    # ── SAME_STRIKE_20270101 ── (DEF-439) the unwind closes what was filled, not the whole order: the rest would be another\n'
         "                    # strategy's lots. (The order may still be filling, and nobody else is in the contract: then the position says how much.)\n"
         '                    if not rt.get("entry_open") or self._observed_qty(leg) is None:\n'
         '                        rt["slices"] = [int(q) for q, _ in fills] or rt["slices"]\n'),
        ('        part = (self._rt.get(dead_leg_id) or {}).get("entry_partial_fills") or []\n',
         '        part = self._entry_filled(dead)        # ── SAME_STRIKE_20270101 ── also what an unconfirmed order has filled since\n'),
        ('                stuck.append(dead)\n'
         '        order_ = sorted(to_unwind, key=lambda i: (0 if core.legs[i].is_short else 1, i))\n',
         '                stuck.append(dead)\n'
         '        if (self._rt.get(dead_leg_id) or {}).get("entry_open") and dead not in stuck:\n'
         '            stuck.append(dead)                 # ── SAME_STRIKE_20270101 ── its order may still fill: never "no live position is open"\n'
         '        order_ = sorted(to_unwind, key=lambda i: (0 if core.legs[i].is_short else 1, i))\n'),
        ('\n'
         '    def _covers_unsure(self, wing: LegCore) -> bool:\n',
         '\n'
         '    # ── SAME_STRIKE_20270101 BEGIN ── (DEF-439) an entry order that is neither filled nor cancelled (rt["entry_open"])\n'
         '    def _entry_filled(self, leg: Optional[LegCore]) -> bool:\n'
         '        """Is anything of this failed entry in the account? (an unconfirmed order: also what came after the last look, when the position can say so)"""\n'
         '        rt = self._rt.get(leg.leg_id) or {} if leg is not None else {}\n'
         '        return bool(rt.get("entry_partial_fills") or (rt.get("entry_open") and self._observed_qty(leg)))\n'
         '\n'
         '    def _entry_works(self, leg_id: str) -> bool:\n'
         '        """The unconfirmed order can still fill: the wing of that short stays."""\n'
         '        oid = (self._rt.get(leg_id) or {}).get("entry_open")\n'
         '        try:\n'
         '            st = str((self.executor.get_order_fill(oid) or {}).get("status") or "").upper() if oid else "COMPLETE"\n'
         '        except Exception:\n'
         '            st = ""\n'
         '        return st != "COMPLETE" and st not in _DEAD_ORDER_STATUSES\n'
         '    # ── SAME_STRIKE_20270101 END ──\n'
         '\n'
         '    def _covers_unsure(self, wing: LegCore) -> bool:\n'),
        ('            if (s.is_short and s.opt_type == wing.opt_type and (self._rt.get(lid) or {}).get("no_answer")\n'
         '                    and _NA.short_there(self.executor, self.strategy_id, s.symbol)):\n',
         '            if (s.is_short and s.opt_type == wing.opt_type and ((self._rt.get(lid) or {}).get("no_answer") or (self._rt.get(lid) or {}).get("entry_open"))\n'
         '                    and (self._entry_works(lid) or _NA.short_there(self.executor, self.strategy_id, s.symbol))):     # ── SAME_STRIKE_20270101 ── + entry_open\n'),
        ('            gone = bool(self.executor.cancel_gtt_verified(gid))\n',
         '            gone = bool(self.executor.cancel_gtt_verified(gid)) and not _bt().stop_fired(self.executor, gid)     # ── SAME_STRIKE_20270101 ── (DEF-437) fired: the kill list says so to the user\n'),
        ('\n'
         '        for partner_id, act_ts in list(self._pending_mtc.items()):\n',
         '\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-439) an exit that waits because the account has too few lots (_too_few): its stop order is off, so\n'
         '        # it is asked again here, also when the price has gone back and no tick asks for it. (Carried legs: morning_square_off.)\n'
         '        for leg in list(core.open_legs()) if core.state == G_OPEN and not self._paper else ():\n'
         '            rt = self._rt.get(leg.leg_id) or {}\n'
         '            again = (rt.get("_few") or {}).get("reason")\n'
         '            if not again or leg.carried or now_ts < float(rt.get("exit_retry_at") or 0) or self._wing_held(leg):\n'
         '                continue\n'
         '            if leg.is_short and again == "SL":\n'
         '                self._short_stop_path(leg, None)\n'
         '            elif self._close_leg(leg.leg_id, reason=again, force=again not in ("SL", "TP")):\n'
         '                core.finalize_if_done()\n'
         '                self._after_close_housekeeping()\n'
         '\n'
         '        for partner_id, act_ts in list(self._pending_mtc.items()):\n'),
        ('                return   # protected at original SL — bounded deviation from D5\n',
         '                return   # protected at original SL — bounded deviation from D5\n'
         '            # ── SAME_STRIKE_20270101 ── (DEF-437) it fired while it was being taken off: the leg is stopped out. A new stop\n'
         "            # would stand on a leg that is gone and close another strategy's lots: the stop path takes over (the id stays).\n"
         '            if _bt().stop_fired(self.executor, gid):\n'
         '                write_audit_log(f"[IC][{self.strategy_id}][MTC][ALREADY_FIRED] {partner.symbol} gtt={gid} — no re-pin, the stop is the exit")\n'
         '                self._short_stop_path(partner, None)\n'
         '                return\n'),
        ('                    self.executor.cancel_gtt_verified(gid)\n',
         '                    if self.executor.cancel_gtt_verified(gid) and not _bt().stop_fired(self.executor, gid):\n'
         '                        continue\n'),
        ('            self._close_leg(partner_id, reason="MTC_MARKET_OUT", ltp_hint=None)\n',
         '                rt["gtt_ids"].append(gid)     # ── SAME_STRIKE_20270101 ── (DEF-437) fired, or still there: _flatten_live counts what it has closed\n'
         '            self._close_leg(partner_id, reason="MTC_MARKET_OUT", ltp_hint=None, force=bool(rt["gtt_ids"]))\n'),
        ('        if dead is not None and (self._rt.get(dead_id) or {}).get("entry_partial_fills"):\n',
         '        if self._entry_filled(dead):           # ── SAME_STRIKE_20270101 ── also what an unconfirmed order has filled since\n'),
        ('                stuck.append(dead)\n'
         '        for leg in filled:\n',
         '                stuck.append(dead)\n'
         '        if (self._rt.get(dead_id) or {}).get("entry_open") and dead not in stuck:\n'
         '            stuck.append(dead)                 # ── SAME_STRIKE_20270101 ── its order may still fill\n'
         '        for leg in filled:\n'),
        ('                ok = self.executor.cancel_gtt_verified(gid)\n',
         '                ok = self.executor.cancel_gtt_verified(gid) and not _bt().stop_fired(self.executor, gid)     # ── SAME_STRIKE_20270101 ── (DEF-437) fired is not "cancelled"\n'),
        ('                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][STATUS_ERR] gtt={gid} {e}")\n',
         '                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][STATUS_ERR] gtt={gid} {e}")\n'
         '            # ── SAME_STRIKE_20270101 ── (DEF-437) the stop can fire between this look and the cancel, and the cancel answers True\n'
         '            # then too ("gone or triggered"). So it is asked what it saw last: a stop that fired IS the exit. An order of the app\n'
         '            # beside it would close the lots of another strategy in the same contract.\n'
         '            gone = False\n'
         '            if status != "triggered":\n'
         '                try:\n'
         '                    gone = self.executor.cancel_gtt_verified(gid)\n'
         '                except Exception as e:\n'
         '                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][CANCEL_ERR] gtt={gid} {e}")\n'
         '                if gone and _bt().stop_fired(self.executor, gid):\n'
         '                    status = "triggered"\n'),
        ('                if not force:\n',
         "                # (a leg in several parts is counted order by order below: the monitor books ALL of it on the first part's fill)\n"
         '                # ── SAME_STRIKE_20270101 ── (and a stop whose own order is not filled, the price is past its limit: go on with THAT order now.\n'
         "                # Waiting for the monitor's three looks would leave the leg open for a minute.)\n"
         '                if not force and len(rt["slices"]) < 2 and not self._stop_unfilled(leg, gid):\n'),
        ('                    _ids = _bt().fired_gtt_orders(\n'
         '                        self.executor, gid, symbol=leg.symbol, short=leg.is_short,\n'
         '                        qtys=[int(c) for c in rt["slices"]]) or []\n',
         '                    # ── SAME_STRIKE_20270101 ── (DEF-437) a stop that has just fired does not name its order at once: ask again for\n'
         '                    # 3 seconds (not when the position already shows that the leg is gone). Only the last look takes a resting order that\n'
         "                    # fits: before that it can be the user's own, or another strategy's stop.\n"
         '                    for _look in range(4):\n'
         '                        _ids = _bt().fired_gtt_orders(\n'
         '                            self.executor, gid, symbol=leg.symbol if _look == 3 else None, short=leg.is_short,\n'
         '                            qtys=[int(c) for c in rt["slices"]]) or []\n'
         '                        _obs = None if _ids or _look == 3 else self._observed_qty(leg)\n'
         '                        if _ids or _look == 3 or (_obs is not None and ((_obs >= 0) if leg.is_short else (_obs <= 0))):\n'
         '                            break\n'
         '                        self._sleep(1.0)\n'
         '                    if _ids and len(rt["slices"]) > 1:\n'
         '                        rt["gtt_ids"].remove(gid)        # ── SAME_STRIKE_20270101 ── its order is followed here from now on, not by the monitor\n'),
        ('                    for _oid in _ids:\n'
         '                        if _oid not in rt.setdefault("exit_working", []):\n',
         '                    for _oid in _ids:\n'
         '                        if _oid not in rt.setdefault("exit_working", []) and _oid not in (rt.get("exit_fill_oids") or []):     # ── SAME_STRIKE_20270101 ── counted once, also at the next try\n'),
        ('                                            f"the fired GTT already filled {_q} @{_px}")\n'
         '                except Exception as e:\n'
         '                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ADOPT_ERR] gtt={gid} {e!r}")\n'
         '                continue\n'
         '            # ── IC_GTT_RACE_20260814 END ──\n'
         '            gone = False\n'
         '            try:\n'
         '                gone = self.executor.cancel_gtt_verified(gid)\n'
         '            except Exception as e:\n'
         '                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][CANCEL_ERR] gtt={gid} {e}")\n',
         '                                            f"the fired GTT already filled {_q} @{_px}")\n'
         '                        elif self._observed_qty(leg) is None and rt.get("_unnamed_told") != gid:     # ── SAME_STRIKE_20270101 ── (DEF-437)\n'
         '                            rt["_unnamed_told"] = gid\n'
         '                            self._alert_stuck(leg, reason,\n'
         '                                              f"its stop order (GTT {gid}) has fired, but Zerodha does not show which order it placed, so that one could not be "\n'
         '                                              f"confirmed filled OR cancelled. The app sends its own exit now. Another strategy holds the same contract (or the "\n'
         '                                              f"positions cannot be read): look at Orders in Kite, and if {leg.qty} of it were {\'bought back\' if leg.is_short else \'sold\'} "\n'
         '                                              f"twice, {\'sell\' if leg.is_short else \'buy\'} them again once")\n'
         '                except Exception as e:\n'
         '                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ADOPT_ERR] gtt={gid} {e!r}")\n'
         '                continue\n'
         '            # ── IC_GTT_RACE_20260814 END ──\n'),
        ('                rt.setdefault("exit_fill_oids", []).append(str(oid))   # EXIT_OID_SAVE_20261116\n'
         '        if rt.get("exit_fills"):\n',
         '                rt.setdefault("exit_fill_oids", []).append(str(oid))   # EXIT_OID_SAVE_20261116\n'
         '        if _bt().LEDGER.shared(leg.symbol, self.strategy_id):\n'
         '            self._count_closed_outside(leg, reason)        # ── SAME_STRIKE_20270101 ── (DEF-439)\n'
         '        if rt.get("exit_fills"):\n'),
        ('        observed = self._observed_qty(leg)\n'
         '        if observed is not None:\n'
         '            already_flat = (observed >= 0) if leg.is_short else (observed <= 0)\n'
         '            # ── FLAT_NEEDS_PROOF_20261115 ── one flat reading with no fill of\n'
         '            # ours books nothing and sends nothing until it is proven.\n'
         '            if already_flat and not rt.get("exit_fills") and not self._flat_proven(leg):\n'
         '                return self._exit_fail(leg, reason, _bt().FLAT_UNPROVEN_WHY)\n'
         '            if already_flat:\n'
         '                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ALREADY_FLAT] "\n'
         '                                f"{leg.symbol} net_qty={observed} at the broker — "\n'
         '                                f"orders SKIPPED (double-fire guard); booking broker fill")\n'
         '                record_alert("IC_FLATTEN_SKIPPED",\n'
         '                             f"{self.strategy_id}: {leg.symbol} was already flat at "\n'
         '                             f"the broker at {reason} — exit orders skipped, close "\n'
         '                             f"booked at the broker fill. Verify in Kite.",\n'
         '                             severity="warning", strategy_id=self.strategy_id)\n'
         '                try:\n'
         '                    notify_critical({"message":\n'
         '                        f"{self.strategy_id} {reason}: {leg.symbol} already flat at "\n'
         '                        f"the broker — app exit orders SKIPPED (double-fire guard). "\n'
         '                        f"Close booked from the broker fill; verify positions in Kite.",\n'
         '                        "severity": "warning"})\n'
         '                except Exception:\n'
         '                    pass\n'
         '                px = self._last_fill_px(leg.symbol,\n'
         '                                        "BUY" if leg.is_short else "SELL", leg=leg)\n'
         '                return ("FLAT", px if px else self._premium(leg.symbol, None))\n'
         '            open_qty = abs(observed)\n'
         '            expected = sum(int(c) for c in self._rt[leg.leg_id]["slices"])\n',
         '        observed = self._observed_qty(leg)\n'
         '        expected = sum(int(c) for c in rt["slices"])\n'
         '        if observed is not None and 0 < (-observed if leg.is_short else observed) < expected:\n'
         '            observed = self._after_other_exit(leg, observed)     # ── SAME_STRIKE_20270101 ── (DEF-439)\n'
         '        if observed is not None:\n'
         '            already_flat = (observed >= 0) if leg.is_short else (observed <= 0)\n'
         '            # ── FLAT_NEEDS_PROOF_20261115 ── one flat reading with no fill of\n'
         '            # ours books nothing and sends nothing until it is proven.\n'
         '            if already_flat and not rt.get("exit_fills") and not self._flat_proven(leg):\n'
         '                return self._exit_fail(leg, reason, _bt().FLAT_UNPROVEN_WHY)\n'
         '            if already_flat:\n'
         '                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ALREADY_FLAT] "\n'
         '                                f"{leg.symbol} net_qty={observed} at the broker — "\n'
         '                                f"orders SKIPPED (double-fire guard); booking broker fill")\n'
         '                record_alert("IC_FLATTEN_SKIPPED",\n'
         '                             f"{self.strategy_id}: {leg.symbol} was already flat at "\n'
         '                             f"the broker at {reason} — exit orders skipped, close "\n'
         '                             f"booked at the broker fill. Verify in Kite.",\n'
         '                             severity="warning", strategy_id=self.strategy_id)\n'
         '                try:\n'
         '                    notify_critical({"message":\n'
         '                        f"{self.strategy_id} {reason}: {leg.symbol} already flat at "\n'
         '                        f"the broker — app exit orders SKIPPED (double-fire guard). "\n'
         '                        f"Close booked from the broker fill; verify positions in Kite.",\n'
         '                        "severity": "warning"})\n'
         '                except Exception:\n'
         '                    pass\n'
         '                px = self._last_fill_px(leg.symbol,\n'
         '                                        "BUY" if leg.is_short else "SELL", leg=leg)\n'
         '                return ("FLAT", px if px else self._premium(leg.symbol, None))\n'
         '            open_qty = abs(observed)\n'),
        ('                qty_to_close = open_qty\n',
         '                qty_to_close = min(open_qty, expected - sum(q for q, _ in rt.get("exit_fills") or []))     # ── SAME_STRIKE_20270101 ── never more than the leg still has to close\n'),
        ('        # ── IC_GTT_RACE_20260814 END ──\n'
         '\n',
         '        # ── IC_GTT_RACE_20260814 END ──\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-439) another strategy holds the contract too: never more than the account has. (Not while an\n'
         '        # order of the app is without an answer, or was noted before a restart: that one is looked for below, and explains what is gone.)\n'
         '        elif reason != "UNWIND" and not rt.get("no_answer") and not self._exit_noted_before(leg):\n'
         '            _end, qty_to_close = self._too_few(leg, reason)\n'
         '            if _end:\n'
         '                return _end\n'
         '\n'),
        ('        remaining = qty_to_close\n',
         '        remaining = qty_to_close\n'
         '        _had = sum(q for q, _ in fills)                  # ── SAME_STRIKE_20270101 ── (DEF-439) counted before this try\n'),
        ('            if qty_to_close is None else sum(q for q, _ in fills) > 0 and remaining == 0\n',
         '            if qty_to_close is None else sum(q for q, _ in fills) - _had >= qty_to_close       # ── SAME_STRIKE_20270101 ── was: anything filled, ever\n'),
        ('\n'
         '    def _flat_proven(self, leg: LegCore) -> bool:\n',
         '\n'
         '    # ── SAME_STRIKE_20270101 BEGIN ── (DEF-439)\n'
         '    def _count_closed_outside(self, leg: LegCore, reason: str) -> None:\n'
         '        """Another strategy holds this contract too, so the net position does not say what is left of this leg. What the user provably\n'
         "        closed by hand in Kite counts as this leg's own fill, at the price in Kite, and only the rest is sent (as Timberwolf does).\n"
         '        Not proven: nothing changes."""\n'
         '        rt = self._rt[leg.leg_id]\n'
         '        total = sum(int(c) for c in rt["slices"])\n'
         '        want = total - sum(q for q, _ in rt.get("exit_fills") or [])\n'
         '        q, px, ids = _bt().closed_outside(self.executor, leg.symbol, self.strategy_id, leg.is_short, want=want, entry_ts=rt.get("entry_ts"),\n'
         '                                          entry_order_id=(rt.get("order_ids") or [None])[0], own_ids=rt.get("exit_fill_oids") or [])\n'
         '        if not q:\n'
         '            return\n'
         '        rt.setdefault("exit_fills", []).append((q, px))\n'
         '        rt.setdefault("exit_fill_oids", []).extend(ids)\n'
         '        rest = want - q\n'
         '        msg = (f"{self.strategy_id}: {q} of the {total} {leg.symbol} ({leg.leg_id}) were already {\'bought back\' if leg.is_short else \'sold\'} in Kite, not by the app, at ₹{px:.2f}. "\n'
         '               + (f"The app closes only the other {rest}." if rest else "The app sends no order for them and books that price.")\n'
         '               + " Another strategy still holds the same contract. Please check it in Kite.")\n'
         '        write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][CLOSED_IN_KITE] {reason} orders={ids} {msg}")\n'
         '        record_alert("IC_EXIT_STUCK" if rest else "IC_FLATTEN_SKIPPED", msg, severity="warning", strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")\n'
         '\n'
         '    def _stop_unfilled(self, leg: LegCore, gid) -> bool:\n'
         '        """The stop has fired, and the order it has placed is known and not filled. False: filled, or nobody can tell yet. Only an order\n'
         '        that the stop itself names counts: a resting order that looks like it can be the user\'s, or another strategy\'s stop."""\n'
         '        try:\n'
         '            for oid in _bt().fired_gtt_orders(self.executor, gid) or []:\n'
         '                if str((self.executor.get_order_fill(oid) or {}).get("status") or "COMPLETE").upper() != "COMPLETE":\n'
         '                    return True\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][STOP_READ_ERR] gtt={gid} {e!r}")\n'
         '        return False\n'
         '\n'
         '    def _after_other_exit(self, leg: LegCore, observed: int) -> int:\n'
         '        """The account shows only a part of this leg. An order that closed lots of the contract a moment ago (another strategy\'s exit, or the\n'
         '        last try of this one) may not be in the positions yet, and its lots would be sold twice: look again until they change, or until\n'
         '        that order is 10 seconds old. Without such an order nobody waits, nor when this leg\'s own orders explain what is gone."""\n'
         '        try:\n'
         '            fp, side, rt = _fill_pick(), "BUY" if leg.is_short else "SELL", self._rt[leg.leg_id]\n'
         '            closed = [o for o in self.executor.get_orders() or [] if str(o.get("tradingsymbol") or "") == leg.symbol\n'
         '                      and str(o.get("transaction_type") or "").upper() == side and int(o.get("filled_quantity") or 0)]\n'
         '            last = max((max(fp.order_ts(o) or 0, fp.order_ts({"exchange_timestamp": o.get("exchange_update_timestamp")}) or 0)      # (when it was sent, when it filled)\n'
         '                        for o in closed), default=0)\n'
         '            wait, own = 10, {str(i) for i in rt.get("exit_fill_oids") or []}\n'
         '            if all(str(o.get("order_id")) in own for o in closed) \\\n'
         '                    and sum(int(o["filled_quantity"]) for o in closed) == sum(int(c) for c in rt["slices"]) - abs(observed):\n'
         "                # only this leg's own orders closed lots today, and the positions show just that: nothing to wait for. (A leg of an\n"
         '                # earlier day: a sale by hand of that day is not in the list any more, so a short second look.)\n'
         '                wait = 0 if self._clock() - (rt.get("entry_ts") or 0) < 12 * 3600 else 3\n'
         '            for _ in range(min(wait, int(last + wait - self._clock()) + 1)):\n'
         '                self._sleep(1.0)\n'
         '                again = self._observed_qty(leg)\n'
         '                if again is None or again != observed:\n'
         '                    return observed if again is None else again\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][SETTLE_ERR] {leg.symbol} {e!r}")\n'
         '        return observed\n'
         '\n'
         '    def _net_below(self, leg: LegCore, want: int):\n'
         '        """(what the account has of this contract on this leg\'s side, what of it is certainly this leg\'s) when that is less than the\n'
         '        `want` this leg still has to close. None = it has enough. False = nobody can tell (an opposite leg of another strategy, an order\n'
         '        on its way, positions that cannot be read)."""\n'
         '        sign = -1 if leg.is_short else 1\n'
         '        left = _bt().lots_left(self.executor, leg.symbol, self.strategy_id, leg.is_short)\n'
         '        held = None if left is None else _bt().LEDGER.settled(leg.symbol, self.strategy_id)\n'
         '        if not held or any(sign * q < 0 for q in held.values()):\n'
         '            return False\n'
         '        net = left + sum(sign * q for q in held.values())\n'
         '        return (max(0, net), max(0, left)) if net < want else None\n'
         '\n'
         '    def _too_few(self, leg: LegCore, reason: str):\n'
         '        """Nothing proves what became of this leg, but the account has less than it still has to close (Kite\'s Exit button sells the lots\n'
         '        of both strategies): sending all of it would open a naked position. Ask again, as long as for a leg that reads flat (two minutes);\n'
         '        then only what is certainly this leg\'s goes out. Returns (the answer of _flatten_live or None, the quantity to close or None = all)."""\n'
         '        rt, bt = self._rt[leg.leg_id], _bt()\n'
         '        want = sum(int(c) for c in rt["slices"]) - sum(q for q, _ in rt.get("exit_fills") or [])\n'
         '        few, now, seen = self._net_below(leg, want), self._clock(), rt.get("_few") or {}\n'
         '        if seen and now - seen["last"] > bt.FLAT_FORGET_S:\n'
         '            seen = {}\n'
         '        looked = few is not False\n'
         '        if few and not seen:\n'
         '            seen = {"first": now, "n": 0}\n'
         '            for _ in range(3):                             # (the positions can be a moment behind an entry)\n'
         '                self._sleep(1.0)\n'
         '                more = self._net_below(leg, want)\n'
         '                if more is None:\n'
         '                    few = None\n'
         '                    break\n'
         '                few = more or few\n'
         '        elif not looked and seen:\n'
         '            # one failed read does not undo what was seen: the two minutes go on. Seen often enough, it counts at their end too.\n'
         '            if seen["n"] >= bt.FLAT_MIN_READS or now - seen["first"] < bt.FLAT_MIN_SPAN_S:\n'
         '                few = seen["few"]\n'
         '            else:\n'
         '                self._alert_stuck(leg, reason, f"Kite showed too few of it two minutes ago, and since then the positions cannot be read. The app sends its exit for all {want} now. "\n'
         '                                               f"Another strategy holds the same contract. Check Orders and Positions in Kite")\n'
         '        if not few:\n'
         '            rt.pop("_few", None)\n'
         '            return None, None\n'
         '        rt["_few"] = seen = {"first": seen["first"], "n": seen["n"] + bool(looked), "last": now, "few": few, "reason": reason}\n'
         '        if seen["n"] < bt.FLAT_MIN_READS or now - seen["first"] < bt.FLAT_MIN_SPAN_S:\n'
         '            return self._exit_fail(leg, reason, f"Kite shows only {few[0]} of the {want} that are still to be {\'bought back\' if leg.is_short else \'sold\'}, and no order "\n'
         '                                                f"explains it. Another strategy holds the same contract. No order was sent; the app looks again for two minutes, "\n'
         '                                                f"then it books what is gone as closed. Check Orders and Positions in Kite", by_hand=False), None\n'
         '        msg = (f"{self.strategy_id} {reason}: {leg.symbol} ({leg.leg_id}): Kite has shown only {few[0]} of its {want} for two minutes. Another strategy holds the same "\n'
         '               f"contract. The app " + (f"closes only {few[1]}" if few[1] else "sends no order for it") + " and books the rest as closed. Check Orders and Positions in Kite.")\n'
         '        write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][TOO_FEW] {msg}")\n'
         '        record_alert("IC_FLATTEN_SKIPPED", msg, severity="warning", strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")\n'
         '        return (None, few[1]) if few[1] else (self._exit_done(leg, rt.get("exit_fills") or []), None)\n'
         '\n'
         '    def _exit_noted_before(self, leg: LegCore) -> bool:\n'
         '        """An exit order of this leg was sent before the app was started again (or nobody can look): send_exit_once takes that one up first."""\n'
         '        for k, r in _bt().exit_intents(self.strategy_id).items():\n'
         '            if k.startswith(f"{self._group_id}:{leg.leg_id}:") and r.get("run") != getattr(self, "_run_id", None):\n'
         '                order, readable = _bt().find_tagged(self.executor, r.get("tag"))\n'
         '                if order is not None or not readable:\n'
         '                    return True\n'
         '        return False\n'
         '    # ── SAME_STRIKE_20270101 END ──\n'
         '\n'
         '    def _flat_proven(self, leg: LegCore) -> bool:\n'),
        ('                   backoff: bool = True):\n',
         '                   backoff: bool = True, by_hand: bool = True):\n'),
        ('                         "flatten manually: BUY the short first, then SELL the wing.")\n',
         '                         "flatten manually: BUY the short first, then SELL the wing.")\n'
         "                if not by_hand:                          # ── SAME_STRIKE_20270101 ── what is left there can be another strategy's\n"
         '                    extra = (" Its wing is being KEPT until then. Do not buy it back by hand before you have checked in Kite that this "\n'
         '                             "leg is still open: what is left there can belong to the other strategy.")\n'),
        ('                        rt["gtt_ids"].remove(gid)\n',
         '                        if not _bt().stop_fired(self.executor, gid):     # ── SAME_STRIKE_20270101 ── (DEF-437) fired: it stays, _flatten_live counts its order\n'
         '                            rt["gtt_ids"].remove(gid)\n'),
    ],
    'backend/app/engine/orb/orb_manager.py': [
        ('    load_strategy_config = None  # type: ignore\n',
         '    load_strategy_config = None  # type: ignore\n'
         '\n'
         'try:                                                       # ── SAME_STRIKE_20270101 ── (DEF-439)\n'
         '    from app.engine.scalp_common.live_exit import closed_by_hand\n'
         'except ImportError:                                        # tests only: the exit goes as before\n'
         '    _DEGRADED.append("closed_by_hand")\n'
         '    closed_by_hand = lambda *a, **k: (0, None, [], None)   # type: ignore  # noqa: E731\n'),
        ('        entry_px = float(ltp)\n',
         '        entry_px, order_id = float(ltp), None\n'),
        ('                                  tp_prem=core_pos.tp_prem,\n'
         '                                  entry_ts=sig_ts + 60)\n',
         '                                  tp_prem=core_pos.tp_prem,\n'
         '                                  entry_ts=sig_ts + 60, entry_oid=order_id)   # ── SAME_STRIKE_20270101 ──\n'),
        ('            holding = None\n',
         '            holding, done, val, room = None, 0, 0.0, None\n'),
        ('                if not holding:\n',
         '                # ── SAME_STRIKE_20270101 ── (DEF-439) another strategy holds the option too, and the user has sold ours in Kite already:\n'
         "                # `holding` above is then the other's lots, and the sale below took them.\n"
         '                done, avg, _, room = closed_by_hand(\n'
         '                    STRATEGY_ID, self.executor, pos.symbol, False, pos.qty, pos.qty, entry_ts=pos.entry_ts, entry_order_id=getattr(pos, "entry_oid", None),\n'
         '                    sleep=time.sleep, own_sales=True)\n'
         '                val = done * (avg or px)\n'
         '                if done >= pos.qty:\n'
         '                    px = val / done\n'
         '                    self._close_row(pos, px, reason)\n'
         '                    if self.day is not None:\n'
         '                        self.day.on_position_closed()\n'
         '                    self.pos = None\n'
         '                    self._close_backoff_n = 0\n'
         '                    return True\n'
         "                if not holding or room == 0:         # (0: what is there is an intraday trade of the user's)\n"),
        ('                                f"(reconcile-first)", "warning")\n',
         '                                f"(reconcile-first)", "warning")\n'
         '                    px = (val + (pos.qty - done) * px) / pos.qty   # ── SAME_STRIKE_20270101 ──\n'),
        ('                order_id = self.executor.place_market_sell(pos.symbol, pos.qty)\n',
         '                order_id = self.executor.place_market_sell(pos.symbol, pos.qty - done if room is None else min(pos.qty - done, room))\n'),
        ('                            f"BE OPEN AT THE BROKER", "critical")\n',
         '                            f"BE OPEN AT THE BROKER", "critical")\n'
         '            px = (val + (pos.qty - done) * px) / pos.qty   # ── SAME_STRIKE_20270101 ── with what was sold before\n'),
        ('                entry_ts=int(r.get("candle_ts") or 0))\n',
         '                entry_ts=int(r.get("candle_ts") or 0), entry_oid=None)\n'),
    ],
    'backend/app/engine/scalp_common/live_exit.py': [
        ('# PAPER does not come here.\n',
         '# PAPER does not come here.\n'
         '#\n'
         '# ── SAME_STRIKE_20270101 ── (DEF-439) closed_by_hand(), below, is for the other strategies too: Breaker, Outrider, Velvet, Tigris and\n'
         '# Tigris 2 ask it before their own closing order goes out.\n'),
        ('    threading.Thread(target=fn, daemon=True, name=name).start()\n',
         '    threading.Thread(target=fn, daemon=True, name=name).start()\n'
         '\n'
         '\n'
         '# ── SAME_STRIKE_20270101 BEGIN ── (DEF-439) Kite shows one line per contract for the whole account. Where another strategy holds the same\n'
         '# contract, an exit could not see that the user had closed its lots in Kite already: it sent its whole quantity, and that took the\n'
         "# other strategy's lots, or opened a naked position where the user had closed the whole line.\n"
         "LAG_S, LOOKS = 2.0, 5                                         # Kite or a strategy's book may be a few seconds behind: how often to look\n"
         'NOTHING_LEFT_WHY = ("Kite shows nothing of this contract any more, although another strategy holds it too in the app\'s books, and no order says why. NOT booked, and no "\n'
         '                    "order sent: it would open a new position. Look at Positions and Orders in Kite; the app books it when this stays so for two minutes")\n'
         'ONLY_SO_MANY_WHY = ("Kite showed only {} of it, and those are closed now. Nothing of it is left in Kite, so send no order for it by hand: that would open a new position. "\n'
         '                    "The app books it when this stays so for two minutes")\n'
         '_TOLD: set = set()                                            # what the user has been told already (an exit asks at every try)\n'
         '\n'
         '\n'
         'def closed_by_hand(sid: str, ex, sym: str, short: bool, want: int, qty: int, *, entry_ts, entry_order_id=None, own_ids=(),\n'
         '                   sleep: Callable, own_sales: bool = False) -> Tuple[int, Optional[float], list, Optional[int]]:\n'
         '    """Asked just before a strategy\'s own closing order. want: what is still to be closed of the qty lots of this leg.\n'
         '    -> (n, price, order ids, room)\n'
         '      n     so many of them were closed in Kite by hand, at that price: count them, send no order for them. own_ids: orders by hand that\n'
         "            are counted already. own_sales: count the strategy's own sales too (one that the app sent and was killed before it booked it).\n"
         '      room  at most so many may be sent now: more would open a position the other way round. None: no limit is known.\n'
         '    A contract that nobody else holds, or positions that cannot be read: (0, None, [], None), the exit goes as before. Costs one look at\n'
         '    the positions; the lists of stops and orders are read only when lots are missing. What cannot be told apart is asked again for a few\n'
         '    seconds, then the exit goes as before (but never beyond what the account still has), and the user is told. Never raises."""\n'
         '    room = None\n'
         '    try:\n'
         '        if want <= 0 or not BT.LEDGER.shared(sym, sid):\n'
         '            return 0, None, [], None\n'
         '        sign, look = -1 if short else 1, 0\n'
         '\n'
         '        def shown(rows) -> int:\n'
         '            return sign * sum(int(p.get("quantity") or 0) for p in rows if str(p.get("tradingsymbol") or "") == str(sym) and BT._nrml(p))\n'
         '        while True:\n'
         '            look += 1\n'
         '            rows = ex.get_open_positions_or_none()\n'
         '            if rows is None:\n'
         '                break\n'
         '            net = shown(rows)\n'
         '            held = BT.LEDGER.settled(sym, sid)\n'
         '            if not held:                                      # None: another strategy is opening a trade here right now, nobody knows whose the lots are\n'
         '                if net < want and look < (LOOKS if held is None else 2):\n'
         '                    sleep(LAG_S)\n'
         '                    continue\n'
         '                # {}: the other one has booked its exit while we asked, so what Kite shows is all there is. Without this limit our whole\n'
         '                # quantity went into a contract that the user had emptied. (It was read twice: the other one may have been on the other side.)\n'
         '                return 0, None, [], (None if held is None else max(0, net))\n'
         '            theirs = [sign * q for q in held.values()]\n'
         '            room = None if any(q < 0 for q in theirs) else max(0, net)            # (one that holds the other side hides ours in the net)\n'
         '            missing = want + sum(theirs) - net\n'
         '            if missing <= 0:\n'
         '                break\n'
         '            n, px, ids = _outside(ex, sid, sym, short, want, entry_ts, entry_order_id, own_ids, net == 0)\n'
         '            if n:\n'
         '                _tell_by_hand(sid, sym, short, n, qty, want - n, px, ids)\n'
         '                return n, px, ids, room\n'
         '            mine, by_app, by_user = _closings(ex, sid, sym, short, entry_ts, entry_order_id, own_ids)\n'
         '            if own_sales and mine:                            # sold, and not booked: the app was stopped in between\n'
         '                q = min(want, missing, sum(x[1] for x in mine))\n'
         '                v = sum(x[1] * x[2] for x in mine) / sum(x[1] for x in mine) * q\n'
         '                n, px, ids, room = closed_by_hand(sid, ex, sym, short, want - q, qty, entry_ts=entry_ts, entry_order_id=entry_order_id,\n'
         '                                                  own_ids=own_ids, sleep=sleep) if q < want else (0, None, [], room)\n'
         '                write_audit_log(f"[{sid}][EXIT][SOLD_BEFORE] {sym}: {q} of {want} are closed by its own order(s) {[x[0] for x in mine]} of before")\n'
         '                return q + n, (v + n * (px or 0)) / (q + n) or None, [x[0] for x in mine] + ids, room\n'
         '            if not by_user and by_app >= missing:             # the others are closing theirs now, only their book is behind\n'
         '                break\n'
         '            if look >= (LOOKS if by_user else 2):\n'
         '                rows = ex.get_open_positions_or_none() if room else None              # the lists took a moment: the other one may have sold the rest in it\n'
         '                if rows is not None:\n'
         '                    net = shown(rows)\n'
         '                    room = min(room, max(0, net))\n'
         '                _tell_unclear(sid, sym, short, net, want + sum(theirs), want if room is None else min(want, room))\n'
         '                break\n'
         '            sleep(LAG_S)\n'
         '    except Exception as e:                                    # nothing in here may keep a position from being closed\n'
         '        write_audit_log(f"[{sid}][EXIT][OUTSIDE_ERR] {sym}: {e!r}")\n'
         '    return 0, None, [], room\n'
         '\n'
         '\n'
         'def _outside(ex, sid: str, sym: str, short: bool, want: int, entry_ts, entry_order_id, own_ids, all_gone: bool) -> Tuple[int, Optional[float], list]:\n'
         '    """broker_truth.closed_outside(), without one case that proves nothing: an order by hand for MORE than what is missing of ours while the\n'
         "    account still has lots (closed_outside claims only an order that is not). Its other lots were somebody's, maybe of a strategy that has\n"
         '    counted them and still lists them until its trade is finished: then ours are the ones that are left, and nobody would close them."""\n'
         '    n, px, ids = BT.closed_outside(ex, sym, sid, short, want=want, entry_ts=entry_ts, entry_order_id=entry_order_id, own_ids=own_ids)\n'
         '    if not n or not px or not (all_gone or all(BT.order_owners().get(str(i)) == (sid, False) for i in ids)):\n'
         '        return 0, None, []\n'
         '    return n, px, ids\n'
         '\n'
         '\n'
         'def _closings(ex, sid: str, sym: str, short: bool, entry_ts, entry_order_id, own_ids) -> Tuple[list, int, int]:\n'
         '    """Who has closed lots of this contract since the leg was opened: ([(order id, quantity, price)] of this strategy itself, the quantity of\n'
         '    other orders of the app and of stop orders, the quantity of the user\'s own orders)."""\n'
         '    fired = {str(r.get("order_id") or (r.get("order_result") or {}).get("order_id") or "")\n'
         '             for g in BT.read_gtts(ex) or [] for r in [o.get("result") or {} for o in g.get("orders") or []]}\n'
         '    book, ours, owners = BT.read_orders(ex) or [], BT.app_order_ids(), BT.order_owners()\n'
         '    since = next((order_ts(o) for o in book if entry_order_id and str(o.get("order_id")) == str(entry_order_id)), None) or entry_ts or 0\n'
         '    mine, by_app, by_user, counted = [], 0, 0, {str(i) for i in own_ids}\n'
         '    for o in book:\n'
         '        oid, n = str(o.get("order_id") or ""), int(o.get("filled_quantity") or 0)\n'
         '        if (str(o.get("tradingsymbol") or "") != str(sym) or str(o.get("transaction_type") or "").upper() != ("BUY" if short else "SELL")\n'
         '                or n <= 0 or oid in counted or (order_ts(o) or since) < since or not BT._nrml(o)):\n'
         '            continue\n'
         '        who, app = owners.get(oid), BT._app_tag(o)\n'
         '        if app and who == (sid, False):\n'
         '            mine.append((oid, n, float(o.get("average_price") or 0)))\n'
         '        elif app or oid in fired or (oid in ours and who != (sid, False)):\n'
         '            by_app += n\n'
         '        else:\n'
         '            by_user += n\n'
         '    return mine, by_app, by_user\n'
         '\n'
         '\n'
         'def _once(sid: str, sym: str, *what) -> bool:\n'
         '    key = (MH._now_ist().date(), sid, sym, *what)\n'
         '    new = key not in _TOLD\n'
         '    _TOLD.add(key)\n'
         '    return new\n'
         '\n'
         '\n'
         'def _tell_by_hand(sid: str, sym: str, short: bool, n: int, qty: int, rest: int, px: float, ids) -> None:\n'
         '    try:\n'
         '        from app.config.strategy_display import codename\n'
         '        msg = (f"{codename(sid)}: {n} of its {qty} {sym} were already {\'bought back\' if short else \'sold\'} in Kite, not by the app, at ₹{px:.2f}. "\n'
         '               + (f"The app closes only the other {rest}. " if rest else "The app sends no order for them and books that price. ")\n'
         '               + "Another strategy still holds the same contract. Please check it in Kite.")\n'
         '        write_audit_log(f"[{sid}][EXIT][CLOSED_IN_KITE] {msg}")\n'
         '        if _once(sid, sym, *ids):\n'
         '            record_alert("TMA_CLOSED_IN_KITE", msg, severity="warning", strategy_id=sid, mode="live", symbol=sym)\n'
         '    except Exception:                                         # (what is counted stays counted)\n'
         '        pass\n'
         '\n'
         '\n'
         'def _tell_unclear(sid: str, sym: str, short: bool, net: int, of: int, sends: int) -> None:\n'
         '    try:\n'
         '        from app.config.strategy_display import codename\n'
         '        msg = (f"{codename(sid)}: Kite shows only {max(0, net)} of the {of} {sym} that it and another strategy hold together. The app cannot tell whose "\n'
         '               "lots are missing. " + (f"It {\'buys back\' if short else \'sells\'} {sends} now. " if sends else "It sends no order, because that would open a new position. ")\n'
         '               + "Please check this contract in Kite: it may have to be corrected there by hand.")\n'
         '        write_audit_log(f"[{sid}][EXIT][UNCLEAR] {msg}")\n'
         '        if _once(sid, sym, net, of):\n'
         '            record_alert("RECONCILE_NEEDED", msg, severity="warning", strategy_id=sid, mode="live", symbol=sym)\n'
         '    except Exception:\n'
         '        pass\n'
         '# ── SAME_STRIKE_20270101 END ──\n'),
        ("        by_others.sort(key=lambda x: x[1] in named)          # (another stop order's sale is the last that can be this trade's)\n",
         "        by_others.sort(key=lambda x: x[1] in named)          # (another stop order's sale is the last that can be this trade's)\n"
         '        if shared and not st.tried and st.stop != "fired" and not self._one_try(ex) and any(x[1] not in named for x in by_others):\n'
         '            self._count_by_hand(ex, st, row)                 # ── SAME_STRIKE_20270101 ── (DEF-439) on the first try too\n'
         '            if self._left(st, row) <= 0:\n'
         '                return self._book(st, row)\n'
         '            own, net, others = self._own(ex, sym)\n'),
        ('        return self._sell(ex, st, row, n)\n',
         '        return self._sell(ex, st, row, n)\n'
         '\n'
         '    def _count_by_hand(self, ex, st: _Closing, row: dict) -> None:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-439) Another strategy holds the contract too, and somebody has sold some of it in Kite. What is\n'
         '        proven to be of this trade counts as sold; before, the first try sold its whole quantity once more, out of the other\'s lots."""\n'
         '        sym, want = row["symbol"], self._left(st, row)\n'
         '        for look in (1, 2):\n'
         '            n, px, ids = _outside(ex, self.sid, sym, False, want, row["entry_ts"], row["order_id"], list(st.fills), self._own(ex, sym)[1] == 0)\n'
         '            if n:\n'
         '                for i, oid in enumerate(ids):                # (all of it under the first order; the others are only known)\n'
         '                    st.fills[str(oid)] = (0 if i else n, px, False)\n'
         '                _tell_by_hand(self.sid, sym, False, n, row["qty"], want - n, px, ids)\n'
         '                return\n'
         '            if look == 1:\n'
         '                self._time().sleep(LAG_S)                    # a sale of a moment ago: the positions may be behind it\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_manager.py': [
        ('RING_S = 300.0                     # and trouble with a sale that stays rings in the bell this often, not with every try (each is in the log)\n',
         'RING_S = 300.0                     # and trouble with a sale that stays rings in the bell this often, not with every try (each is in the log)\n'
         'SAVE_S = 30.0                      # ── SAME_STRIKE_20270101 ── a real trade that the trade book did not take is tried again this often\n'),
        ('        self.ended: Optional[tuple] = None                 # …and its last day is over: what the exchange paid for a unit, on which day, in words\n',
         '        self.ended: Optional[tuple] = None                 # …and its last day is over: what the exchange paid for a unit, on which day, in words\n'
         '        # ── SAME_STRIKE_20270101 ──\n'
         '        self.counted: dict = {}                            # orders by hand in sold_units: {order: [units, money]}\n'
         '        self.hand_at, self.hand_seen, self.hand_wait = -1e9, (), None      # when the account is looked at next; what was bought and sold there then; since when a sale by hand is not clear\n'
         "        self.dark_at = self.open_at = self.ended_at = self.gtt_at = None      # since when this trade's sale waits: for the books of the others, for the user's own order, for the settlement price, for the list of stop orders\n"
         '        self.unsaved: Optional[dict] = None                # the row that the trade book did not take…\n'
         '        self.save_at = -1e9                                # …and when it is tried again\n'),
        ('        pid = str(uuid.uuid4())\n',
         '        pid, left = str(uuid.uuid4()), None\n'
         '        row = dict(paper_trade_id=pid, strategy_name=self.SID, trade_mode=mode, symbol=symbol, token=b["token"],\n'
         '                   side=side, entry_price=fill, candle_ts=b["sig_ts"], sl_price=float(stop_px or 0.0),\n'
         '                   tp_price=float(target_px or 0.0), rr=round(b["target"] / b["stop"], 2) if b["stop"] and b["target"] else 0.0,\n'
         '                   lots=lots, lot_size=b["lot_size"], qty=int(qty), trade_direction="LONG", trade_class=leg)\n'),
        ('            insert_paper_trade(\n'
         '                paper_trade_id=pid, strategy_name=self.SID, trade_mode=mode, symbol=symbol, token=b["token"],\n'
         '                side=side, entry_price=fill, candle_ts=b["sig_ts"], sl_price=float(stop_px or 0.0),\n'
         '                tp_price=float(target_px or 0.0), rr=round(b["target"] / b["stop"], 2) if b["stop"] and b["target"] else 0.0,\n'
         '                lots=lots, lot_size=b["lot_size"], qty=int(qty), trade_direction="LONG", group_id=self.GROUP, trade_class=leg)\n',
         '            insert_paper_trade(group_id=self.GROUP, **row)\n'),
        ('            pid = None\n',
         '            pid, left = None, row                          # ── SAME_STRIKE_20270101 ── (DEF-441) tried again: _save_again\n'),
        ('                                  mark=fill, priced=True, carried=False, booked_at=self.clock())\n',
         '                                  mark=fill, priced=True, carried=False, booked_at=self.clock(), unsaved=left, save_at=self.clock() + SAVE_S)\n'
         '        if mode == "LIVE":\n'
         '            self._show()                                   # ── SAME_STRIKE_20270101 ── (DEF-441)\n'),
        ('        return fill * (1 - b["stop"]) if b["stop"] else None, fill * (1 + b["target"]) if b["target"] else None\n',
         '        return fill * (1 - b["stop"]) if b["stop"] else None, fill * (1 + b["target"]) if b["target"] else None\n'
         '\n'
         '    def _save_again(self, now: bool = False) -> None:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-441) A real trade that the trade book did not take, or not with all its units: tried again every half minute. WAS: never, so it was\n'
         '        in no list of trades and no other strategy saw it there. Written down once: a row that was stored although the answer was an error is found by its number."""\n'
         '        p = self.pos\n'
         '        if p is None or p.mode != "LIVE" or (p.row_id and p.stored) or not (p.row_id or p.unsaved) or (self.clock() < p.save_at and not now):\n'
         '            return\n'
         '        p.save_at = self.clock() + SAVE_S\n'
         '        try:\n'
         '            if not p.row_id:\n'
         '                pid = p.unsaved["paper_trade_id"]\n'
         '                if not self._rows("SELECT paper_trade_id FROM paper_trades WHERE paper_trade_id=?", (pid,)):\n'
         '                    insert_paper_trade(group_id=self.GROUP, **p.unsaved)\n'
         '                from app.db import live_rows\n'
         '                table, key, _ = live_rows.where(get_conn(), pid)\n'
         '                get_conn().execute(f"UPDATE {table} SET entry_time=? WHERE {key}=?", (int(p.entry_ts), pid))      # (when it was bought, not when it was saved)\n'
         '                get_conn().commit()\n'
         '                p.row_id, p.stored = pid, p.qty == p.unsaved["qty"]\n'
         '                write_audit_log(f"[{self.TAG}][ROW] {p.symbol}: the trade is in the trade book now ({pid})")\n'
         '                if self.stop is not None and self._for(self.stop, p):\n'
         '                    self._stop_row(self.stop, self.stop.get("id"))\n'
         '            if not p.stored:\n'
         '                grow_open_trade(p.row_id, qty=p.qty, lots=p.lots, entry_price=p.entry_px, sl_price=round(p.sl or 0.0, 2), tp_price=round(p.tp or 0.0, 2))\n'
         '                p.stored = True\n'
         '            if self.late is None:\n'
         '                self._write_note(None)                     # (the trade book has it: after a restart the note of its buy is not needed any more)\n'
         '        except Exception as e:                             # (it was said when it failed first)\n'
         '            write_audit_log(f"[{self.TAG}][ROW] {p.symbol}: still not in the trade book: {e!r}")\n'),
        ('            px = round(px, 2)\n',
         '            px = round(px, 2)\n'
         '            self._save_again(True)                         # ── SAME_STRIKE_20270101 ── (DEF-441)\n'),
        ('        if self.pos.mode == "LIVE":\n',
         '        if self.pos.mode == "LIVE":\n'
         '            self._show()                                   # ── SAME_STRIKE_20270101 ── (DEF-441)\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_orders.py': [
        ("#     the units (_by_hand): the app does not sell them once more. Left: a sale by hand in the same half second as the app's own, which nobody can know (SNX_SHORT says it);\n",
         "#     the units (_by_hand): the app does not sell them once more. Left: a sale by hand in the same half second as the app's own, which nobody can know (SNX_SHORT says it);\n"
         "#   * ── SAME_STRIKE_20270101 ── (TD-443) no order of it closes what another strategy has bought of the same option: a sale by hand is booked when it is seen, not at the trade's exit\n"
         '#     (_hand_sales), what the others hold is asked again where it matters (_theirs, None = nobody can say), and the others see what this one holds or may still get (_in_hand, _hold_claim);\n'),
        ('from app.engine.snx_v1.sphinx_stop import SphinxStop\n',
         'from app.engine.snx_v1.sphinx_stop import STUCK_S, SphinxStop\n'),
        ('THEIRS_S = 12.0                    # ── EMBER_F_20270101 ── what the others hold is asked every ten seconds while a trade is open: a sale uses that answer\n',
         'THEIRS_S = 12.0                    # ── EMBER_F_20270101 ── what the others hold is asked every ten seconds while a trade is open: a sale uses that answer\n'
         'HAND_S = 10.0                      # ── SAME_STRIKE_20270101 ── so often the account is looked at for units of the open trade that were sold by hand\n'),
        ('        self._buys_known = False                           # this run has looked for buys of today from before a restart\n',
         '        self._buys_known = False                           # this run has looked for buys of today from before a restart\n'
         '        self._sod: Dict[str, Tuple[int, int]] = {}         # ── SAME_STRIKE_20270101 ── option -> (day, units the account had of it when that day began)\n'
         '        self._shown = False                                # …the other strategies can ask this one what it holds (_show)\n'
         '\n'
         '    # ── SAME_STRIKE_20270101 ── (DEF-441) what the other LIVE strategies see of this one\n'
         '    def _in_hand(self) -> Dict[str, int]:\n'
         '        """Its real units, for broker_truth.LEDGER. It takes no lock: another strategy asks from its own thread."""\n'
         '        p = self.pos\n'
         '        return {p.symbol: p.qty - p.sold_units} if p is not None and p.mode == "LIVE" and p.qty > p.sold_units else {}\n'
         '\n'
         '    def _show(self) -> None:\n'
         '        """From the first real trade in hand on, the others ask the strategy itself: WHY: its row in the trade book may not be written (a full disk) or not be readable,\n'
         '        and then the option looked free. Not earlier: a manager that has not taken up its rows yet would say "nothing", and the open row has to speak for it."""\n'
         '        if not self._shown:\n'
         '            try:\n'
         '                from app.execution import broker_truth as BT\n'
         '                BT.LEDGER.register(self.SID, self._in_hand)\n'
         '                self._shown = True\n'
         '            except Exception as e:\n'
         '                write_audit_log(f"[{self.TAG}][LEDGER] {e!r}")\n'
         '\n'
         '    def _hold_claim(self, b: Optional[dict]) -> None:\n'
         '        """A buy that is not settled may fill any minute: as long as that is so, no other strategy may open the other side of this option (a claim lasts 150 seconds only)."""\n'
         '        try:\n'
         '            from app.execution import broker_truth as BT\n'
         '            if b is not None and day_start(int(b["sent"])) == day_start(int(self.clock())):\n'
         '                BT.open_claim(b["symbol"], self.SID, "BUY", int(b["qty"]))\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[{self.TAG}][LEDGER] {e!r}")\n'),
        ('            self.late.update(ask=0.0, n=0, none=None, blind=None)\n',
         '            self.late.update(ask=0.0, n=0, none=None, blind=None)\n'
         '            self._hold_claim(self.late)                    # ── SAME_STRIKE_20270101 ── (DEF-441)\n'),
        ('                              "sold_value": pos.sold_value, "sale": pos.sale, "lost": self.lost}, "sale")\n',
         '                              "sold_value": pos.sold_value, "sale": pos.sale, "counted": pos.counted, "lost": self.lost}, "sale")\n'),
        ('            pos.leaving, pos.sold_units, pos.sold_value, pos.sale = n.get("leaving"), n["sold_units"], n["sold_value"], n["sale"]\n',
         '            pos.leaving, pos.sold_units, pos.sold_value, pos.sale = n.get("leaving"), n["sold_units"], n["sold_value"], n["sale"]\n'
         '            pos.counted = {str(k): [int(x[0]), float(x[1])] for k, x in (n.get("counted") or {}).items()}      # ── SAME_STRIKE_20270101 ──\n'),
        ('        rows = [p for p in rows if (p.get("tradingsymbol") or p.get("symbol")) == symbol]\n',
         '        from app.execution import broker_truth as BT\n'
         '        rows = [p for p in rows if (p.get("tradingsymbol") or p.get("symbol")) == symbol and BT._nrml(p)]      # ── SAME_STRIKE_20270101 ── (DEF-442) NRML: an intraday (MIS) line of the user is a position of its own at Zerodha\n'
         '        net = sum(int(p.get("quantity") or p.get("qty") or 0) for p in rows)\n'),
        ('            self._moved = tuple(sum(int(p[f"day_{w}_quantity"]) for p in rows) for w in ("buy", "sell"))\n',
         '            self._moved = tuple(sum(int(p[f"day_{w}_quantity"]) for p in rows) for w in ("buy", "sell"))\n'
         '            if rows:                                       # ── SAME_STRIKE_20270101 ── (kept: a line that has come to 0 is not in this list any more)\n'
         '                self._sod[symbol] = (day_start(int(self.clock())), net - self._moved[0] + self._moved[1])\n'),
        ('        return sum(int(p.get("quantity") or p.get("qty") or 0) for p in rows)\n',
         '        return net\n'),
        ('    def _by_hand(self, pos, held: Optional[int]) -> Tuple[Optional[int], List[dict]]:\n',
         '    def _had(self, symbol: str) -> int:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-442) Units of the option that the account had when the day began (minus = short), which today\'s orders do not tell: a short of yesterday that is\n'
         '        bought back today is a BUY that brings nothing, and a sale of yesterday\'s units takes none of this trade\'s. 0 = none, or not known."""\n'
         '        day, n = self._sod.get(symbol, (0, 0))\n'
         '        return n if day == day_start(int(self.clock())) else 0\n'
         '\n'
         '    def _by_hand(self, pos, held: Optional[int], old: float = 0.0) -> Tuple[Optional[int], Optional[List[dict]], Optional[int]]:\n'),
        ("        sent and nobody has counted yet? -> (the units that are really there, those sales, the earliest first). Zerodha's positions may be half a minute behind its orders, so what\n"
         '        they do not show yet of the orders (_moved) is taken into account. No such sale, or the list cannot be read: held as it is. (A fault in here never holds up a sale.)"""\n',
         '        sent and nobody has counted yet? -> (the units that are really there, those sales, the earliest first, None = the list cannot be read; ── SAME_STRIKE_20270101 ── the units of the\n'
         "        other strategies, None = nobody can say: see _theirs). Zerodha's positions may be half a minute behind its orders, so what they do not show yet of the orders (_moved) is taken\n"
         '        into account. No such sale, or the list cannot be read: held as it is. (A fault in here never holds up a sale.)"""\n'
         '        self._hand_open, self._not_ours, self._they_sold, self._they_got, self._agree = 0, set(), 0, 0, False\n'
         '        self._stops_dark, self._own_fired, self._late, self._doubt = False, False, 0, False\n'),
        ('            book = [o for o in self._listed() or [] if o.get("tradingsymbol") == pos.symbol and self._filled(o) > 0]\n'
         '            sales, ours = [o for o in book if str(o.get("transaction_type") or "").upper() == "SELL"], BT.app_order_ids()\n'
         '            hand = [o for o in sales if not BT._app_tag(o) and str(o.get("order_id")) not in ours and (order_ts(o) or pos.entry_ts) >= pos.entry_ts - 5]\n',
         '            listed, sym = self._listed(), pos.symbol\n'
         '            if listed is None:\n'
         '                return held, None, self._theirs(sym, old)\n'
         '            listed = [o for o in listed if o.get("tradingsymbol") == sym and BT._nrml(o)]\n'
         '            book = [o for o in listed if self._filled(o) > 0]\n'
         '            sales, ours, owners = [o for o in book if str(o.get("transaction_type") or "").upper() == "SELL"], BT.app_order_ids(), BT.order_owners()\n'
         '            loose = [o for o in listed if str(o.get("transaction_type") or "").upper() == "SELL" and not BT._app_tag(o) and str(o.get("order_id")) not in ours\n'
         '                     and (self._works(o) or self._filled(o) > 0)]\n'
         '            hand = [o for o in loose if self._filled(o) > 0 and (order_ts(o) or pos.entry_ts) >= pos.entry_ts - 5]\n'
         '            sold = sum(map(self._filled, sales))\n'
         '            bought = sum(map(self._filled, book)) - sold\n'
         '            self._agree = (bought, sold) == self._moved\n'
         '            # ── SAME_STRIKE_20270101 ── (DEF-440) an answer of some seconds ago will not do once something was sold by hand, and what another strategy has bought is its own from the\n'
         '            # moment its order has filled, not only when its book shows it\n'
         '            theirs = self._theirs(sym, 0.0 if hand else old)\n'
         '            got: Dict[str, int] = {}\n'
         '            for o in book:\n'
         '                who, opens = owners.get(str(o.get("order_id"))) or (None, None)\n'
         '                buys = str(o.get("transaction_type") or "").upper() == "BUY"\n'
         '                if who and who != self.SID and opens == buys:\n'
         '                    got[who] = got.get(who, 0) + (self._filled(o) if buys else -self._filled(o))\n'
         '            if loose:\n'
         '                shared = theirs != 0 or any(n > 0 for n in got.values())\n'
         "                stops = self._stops_of_others(loose, shared)      # (DEF-442) another strategy's stop order has sold its own units: no sale by hand\n"
         '                self._not_ours, self._stops_dark = stops or set(), stops is None and shared      # (the list of stop orders cannot be read: then nobody knows that here. WAS: "none")\n'
         '                hand = [o for o in hand if str(o.get("order_id")) not in self._not_ours]\n'
         '                self._hand_open = sum(max(0, int(o.get("quantity") or 0) - self._filled(o)) for o in loose if self._works(o) and str(o.get("order_id")) not in self._not_ours)\n'
         '            for o in sales:\n'
         '                who, opens = owners.get(str(o.get("order_id"))) or (None, None)\n'
         '                if (order_ts(o) or pos.entry_ts) >= pos.entry_ts - 5 and (str(o.get("order_id")) in self._not_ours or who in self._holds and not opens):\n'
         '                    self._they_sold += self._filled(o)\n'
         '            spare = sum(self._filled(o) for o in sales if str(o.get("order_id")) in self._not_ours or str(o.get("order_id")) in ours and str(o.get("order_id")) not in owners)\n'
         '            self._they_got = max(0, sum(max(0, n) for n in got.values()) - spare)\n'
         "            # ── SAME_STRIKE_20270101 ── (DEF-442) Do the books of the others still list what today's orders show as sold? _late = so many units, all their orders and what the account had when\n"
         "            # the day began taken into account; _doubt = it may be so (units of yesterday may be anybody's). Until their books are right a sale by hand explains nothing that is missing.\n"
         '            books = sum(max(0, n) for n in self._holds.values()) + spare - sum(got.values())\n'
         '            self._late = max(0, books - max(0, self._had(sym) - (pos.qty if pos.carried else 0)))\n'
         '            self._doubt = bool(theirs) and self._they_sold > 0 and books > 0\n'
         '            if hand and theirs is not None:\n'
         '                theirs += max(0, sum(max(0, n - max(0, self._holds.get(who, 0))) for who, n in got.items()) - spare)\n'
         '            over = [o for o in hand if (pos.counted.get(str(o.get("order_id"))) or [0])[0] >= self._filled(o)]      # (its units are all counted already)\n'
         '            self._count_them(pos, [(str(o.get("order_id")), 0, 0.0, True) for o in over if not self._works(o)])\n'
         '            hand = sorted([o for o in hand if o not in over], key=lambda o: order_ts(o) or 0)\n'),
        ('                return held, sorted(hand, key=lambda o: order_ts(o) or 0)\n'
         '            sold = sum(map(self._filled, sales))\n'
         '            there = max(0, held + max(0, sum(map(self._filled, book)) - sold - self._moved[0]) - max(0, sold - self._moved[1]))\n',
         '                return held, hand, theirs\n'
         '            there = max(0, held + max(0, bought - self._moved[0]) - max(0, sold - self._moved[1])) if held or any(self._moved) else max(0, self._had(sym) + bought - sold)\n'),
        ('                write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: Zerodha\'s positions say {held}, with today\'s orders it is {there} units: sold in Kite just now")\n'
         '            return there, sorted(hand, key=lambda o: order_ts(o) or 0)\n',
         '                write_audit_log(f"[{self.TAG}][HOLDINGS] {sym}: Zerodha\'s positions say {held}, with today\'s orders it is {there} units: sold in Kite just now")\n'
         '            return there, hand, theirs\n'),
        ('            return held, []\n',
         '            return held, [], self._theirs(pos.symbol, old)\n'),
        ('    def _got_in_kite(self, hand: List[dict], n: int) -> Tuple[int, float, List[str]]:\n'
         '        """── ORDER_FAULTS_20270101 ── (DEF-432) -> (how many of n missing units these sales explain, what they brought, the orders that are used up by that: one that still works is not)."""\n',
         "    # of the last _by_hand(): units that the user's own open orders would still sell; the sales of other strategies' stop orders; units that strategies which still list the option have\n"
         '    # sold of it since this trade began; units that the others have bought of it today; do the positions show just what the orders say?\n'
         '    _hand_open, _not_ours, _they_sold, _they_got, _agree = 0, frozenset(), 0, 0, False\n'
         "    # ── SAME_STRIKE_20270101 ── …others hold it, something was sold, and the list of stop orders cannot be read; this trade's own stop order has fired; units that the others' books list\n"
         "    # though today's orders show them as sold; may that be so?\n"
         '    _stops_dark, _own_fired, _late, _doubt = False, False, 0, False\n'
         '\n'
         '    def _stops_of_others(self, sales: List[dict], shared: bool) -> Optional[set]:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-442) Those of these sales (no part of the app has sent them) that came from a stop order (GTT) of another strategy. Zerodha\'s list of GTTs may be\n'
         '        behind: one that it still shows as active is known by its units and its limit. While nobody else holds the option only a GTT that a strategy has noted counts: any other one is the\n'
         '        user\'s own, and it has sold this trade\'s units. None = the list cannot be read. (_own_fired: one of them, or the list itself, says that this trade\'s own stop order has fired.)"""\n'
         '        from app.execution import order_notes as ON\n'
         '        rows, own, let, out = self._read_gtts(), str((self.stop or {}).get("id")), str((self.pos and self.pos.let_stop or {}).get("id")), set()\n'
         '        if rows is None:\n'
         '            return None\n'
         '        known = {str(g["id"]) for sid in ON.sids() if sid != self.SID for g in ON.gtts(sid)}\n'
         '        for g in rows:\n'
         '            gid, its = str(g.get("id")), set()\n'
         '            if gid == let or not (shared or gid in known or gid == own):\n'
         '                continue\n'
         '            for x in g.get("orders") or []:\n'
         '                r = x.get("result") or {}\n'
         '                oid = str((r.get("order_result") or {}).get("order_id") or r.get("order_id") or "")\n'
         '                its |= {str(o.get("order_id")) for o in sales if (str(o.get("order_id")) == oid if oid else (\n'
         '                    (g.get("condition") or {}).get("tradingsymbol") == o.get("tradingsymbol") and str(g.get("status") or "").lower() in ("active", "triggered")\n'
         '                    and int(x.get("quantity") or 0) == int(o.get("quantity") or 0) and abs(float(x.get("price") or 0) - float(o.get("price") or 0)) < 0.051))}\n'
         '            if gid == own:                                 # ── SAME_STRIKE_20270101 ── (known by its number, also when the user has changed its level in Kite)\n'
         '                self._own_fired = bool(its) or str(g.get("status") or "").lower() == "triggered"\n'
         '            else:\n'
         '                out |= its\n'
         '        return out\n'
         '\n'
         '    def _got_in_kite(self, pos, hand: Optional[List[dict]], n: int) -> Tuple[int, float, List[tuple]]:\n'
         '        """── ORDER_FAULTS_20270101 ── (DEF-432) -> (how many of n missing units these sales explain, what they brought, for _count_them: each order, its units, its money, is it used up by\n'
         '        that). ── SAME_STRIKE_20270101 ── (DEF-442) Of an order that goes on filling only what is new since it was counted last."""\n'),
        ('        for o in hand:\n',
         '        for o in hand or []:\n'),
        ('                q, px = self._filled(o), float(o.get("average_price") or 0)\n',
         '                q, px, oid = self._filled(o), float(o.get("average_price") or 0), str(o.get("order_id"))\n'
         '                was, paid = pos.counted.get(oid) or (0, 0.0)\n'
         '                new = q - int(was)\n'
         '                px = (q * px - paid) / new if px > 0 and new > 0 else 0.0\n'),
        ('            take = min(q, n - k) if px > 0 else 0\n'
         '            k, v = k + take, v + take * px\n'
         '            if take == q and not self._works(o):\n'
         '                used.append(str(o.get("order_id")))\n',
         '            take = min(new, n - k) if px > 0 else 0\n'
         '            if take > 0:\n'
         '                k, v = k + take, v + take * px\n'
         '                used.append((oid, take, take * px, take == new and not self._works(o)))\n'),
        ('    def _count_them(self, used: List[str]) -> None:\n',
         '    def _count_them(self, pos, used: List[tuple]) -> None:\n'),
        ('        BT.claim_orders(used)\n'
         '        for oid in used:\n',
         '        for oid, n, v, _ in used:\n'
         '            was = pos.counted.get(oid) or (0, 0.0)\n'
         '            pos.counted[oid] = [was[0] + n, was[1] + v]\n'
         '        over = [x[0] for x in used if x[3]]\n'
         '        BT.claim_orders(over)\n'
         '        for oid in over:\n'),
        ('            BT.note_order_owner(oid, self.SID, False)\n',
         '            BT.note_order_owner(oid, self.SID, False)\n'
         '\n'
         '    def _hand_sales(self, now: bool = False) -> Optional[str]:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-440) Called every second, and before a stop order is placed again (now). Were units of the open trade sold by hand in Kite? WAS asked only at the\n'
         "        trade's exit: another strategy may have bought the same option by then, and its units looked like this trade's. So it is booked as soon as Zerodha's positions and its list of\n"
         '        orders both show it, at the price got there; when nothing is left the trade is closed. The positions are read every 10 seconds, the orders only when something was bought or sold.\n'
         '        -> "booked"; "wait" = something was sold by hand, and it is not clear yet what; None."""\n'
         '        p, t = self.pos, self.clock()\n'
         '        if (p is None or p.mode != "LIVE" or p.leaving or p.sale or p.gone or self.executor is None or (t < p.hand_at and not now) or t - p.booked_at < LAG_S\n'
         '                or minute_of_day(int(t)) < 9 * 60 + 15):\n'
         '            return None\n'
         '        p.hand_at = t + HAND_S\n'
         '        try:\n'
         '            held, rest = self._held(p.symbol), p.qty - p.sold_units\n'
         '            if held is None or (not now and self._moved is not None and self._moved == p.hand_seen):\n'
         '                return None\n'
         '            there, hand, theirs = self._by_hand(p, held)\n'
         '            if hand is None:\n'
         '                return None\n'
         '            if hand and self._for(self.stop, p):\n'
         '                seen, order = self._its_order(p, self.stop)\n'
         '                if order is not None or self._own_fired or not seen:      # its own stop order has fired: _tend_stop books that (not seen: the orders could not be read, asked again)\n'
         '                    self._stop_at, p.hand_at = -1e9, t + 2.0\n'
         '                    return "wait"\n'
         '            miss = 0 if theirs is None else rest + theirs - max(held, there)\n'
         '            k, v, used = self._got_in_kite(p, hand, miss)\n'
         "            if k <= 0 or self._stops_dark or self._doubt or (theirs and k < miss):      # (beside another strategy only when these sales explain all that is missing, and the others' stop orders and books can be told)\n"
         "                if not hand or (theirs is not None and there == held and miss <= 0):      # nothing by hand, or it was the user's own units: until something moves again\n"
         '                    p.hand_seen, p.hand_wait = self._moved if theirs is not None and miss <= 0 and self._agree else (), None\n'
         '                    return None\n'
         '                p.hand_wait, p.hand_at = p.hand_wait or t, t + 2.0\n'
         '                if t - p.hand_wait < 2 * LAG_S:\n'
         '                    return "wait"\n'
         "                p.hand_at = t + HAND_S                     # (it does not become clear: the trade's exit asks again)\n"
         '                return None\n'
         '            k, v, used = self._got_in_kite(p, hand, min(miss, rest))\n'
         '            self._count_them(p, used)\n'
         '            p.sold_units, p.sold_value, p.hand_wait, p.hand_seen = p.sold_units + k, p.sold_value + v, None, ()\n'
         '            left = p.qty - p.sold_units\n'
         '            p.leaving = None if left else "BROKER_FLAT"    # (its stop order may not go at once: the engine tries on)\n'
         '            self._keep_sale(p)\n'
         '            if left:\n'
         '                self._alert("SNX_PART_FILL", f"{p.symbol}: {k} of its {rest} units were sold in Kite at ₹{v / k:,.2f} and are booked at that price. The app closes only the other {left}, when the "\n'
         '                            "trade\'s exit comes.", "warning")\n'
         '            else:\n'
         '                self._alert("BROKER_FLAT", f"{p.symbol}: {\'it\' if rest == p.qty else \'the rest of it\'} was sold in Kite at ₹{v / k:,.2f}. The app books that price"\n'
         '                            + (", takes its stop order off" if self._for(self.stop, p) else "") + " and sends no order."\n'
         '                            # ── SAME_STRIKE_20270101 ── (DEF-440) the trade is over now, not at its exit: WHY: the strategy is free for the next signal, and "sends no order" sounded like the end of the day\n'
         '                            + (f" {self.NAME} buys again at the next signal; set {self.NAME} to PAPER if you do not want that." if self.killed is None and self.mode() == "LIVE" else ""), "warning")\n'
         '            if not left:\n'
         '                self.close_trade(reason="BROKER_FLAT")\n'
         '            return "booked"\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[{self.TAG}][HOLDINGS][ERR] {p.symbol}: {e!r}")\n'
         '            return None\n'),
        ('    def _theirs(self, symbol: str, old: float = 0.0) -> int:\n',
         '    _holds: Dict[str, int] = {}                            # ── SAME_STRIKE_20270101 ── …and who holds them (not _who: that is the thread that holds the lock, in sphinx_manager.py)\n'
         '\n'
         '    def _theirs(self, symbol: str, old: float = 0.0) -> Optional[int]:\n'),
        ('        alone()). What they have only asked for does not count. old = "none" of so many seconds ago will do. 0 = none, or nobody can say."""\n',
         '        alone()). What they have only asked for does not count. old = "none" of so many seconds ago will do. ── SAME_STRIKE_20270101 ── (DEF-440) None = nobody can say. WAS 0, "none"."""\n'),
        ('            n = sum(max(0, int(n)) for n in (BT.LEDGER.holders(symbol, self.SID, booked=True) or {}).values())\n',
         '            who = BT.LEDGER.holders(symbol, self.SID, booked=True)\n'),
        ('            n = 0\n',
         '            who = None\n'
         '        self._holds = {} if who is None else {str(k): int(x) for k, x in who.items()}\n'
         '        if who is None:\n'
         '            self._asked = ("", 0.0, 0)\n'
         '            return None\n'
         '        n = sum(max(0, x) for x in self._holds.values())\n'),
        ('\n'
         '    def _by_orders(self, pos) -> Optional[int]:\n',
         '\n'
         '    def _dark(self, pos, what: str) -> bool:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-440) What the other strategies hold cannot be read, and it matters here. -> is it asked again first? For half a minute, no longer: then the sale\n'
         '        goes on by what Zerodha shows, and that is said."""\n'
         '        t = self.clock()\n'
         '        pos.dark_at = pos.dark_at or t\n'
         '        if t - pos.dark_at < LAG_S:\n'
         '            self._wait(2.0)\n'
         '            write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: {what}, and the books of the other strategies cannot be read — asked again")\n'
         '            return True\n'
         '        self.alert_once(f"dark{pos.symbol}{pos.sig_ts}", "BROKER_UNREADABLE", f"{pos.symbol}: {what}, and the app cannot read whether other strategies hold this option too. It has waited "\n'
         '                        f"{LAG_S:.0f} seconds and sells now what Zerodha still shows of this trade. Compare the app\'s trades with Positions in Kite.", "critical")\n'
         '        return False\n'
         '\n'
         '    def _by_orders(self, pos) -> Optional[int]:\n'),
        ('        """Units left of a trade of today by Zerodha\'s list of today\'s orders, where every order of the option counts, also one given in Kite.\n',
         '        """Units left of a trade of today by Zerodha\'s list of today\'s orders, where every order of the option counts, also one given in Kite\n'
         '        (── SAME_STRIKE_20270101 ── and what the account had of it when the day began).\n'),
        ('            return None\n'
         '        n = {"BUY": 0, "SELL": 0}\n',
         '            return None\n'
         '        from app.execution import broker_truth as BT\n'
         '        n = {"BUY": 0, "SELL": 0}\n'),
        ('            if o.get("tradingsymbol") == pos.symbol and side in n:\n',
         '            if o.get("tradingsymbol") == pos.symbol and side in n and BT._nrml(o):\n'),
        ('        return n["BUY"] - n["SELL"] if n["BUY"] >= pos.qty else None\n',
         '        return self._had(pos.symbol) + n["BUY"] - n["SELL"] if n["BUY"] >= pos.qty else None\n'),
        ('            return None\n'
         '        kw = self._buy_kw(b)\n',
         '            return None\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-441) a seller drops its claim when its entry is not confirmed, and that order may still fill: it would be netted with this buy.\n'
         '        # (A sale of its own that was given up is looked for, and what it sells counts: _look_for_lost. An old stop order of another strategy in this option is asked for in open_claim.\n'
         '        # The list cannot be read: as before.)\n'
         '        ours, own = BT.app_order_ids(), {oid for oid, (who, _) in BT.order_owners().items() if who == self.SID} | {str(x.get("tag")) for x in self.lost}\n'
         '        out = next((o for o in self._listed() or [] if o.get("tradingsymbol") == symbol and str(o.get("transaction_type") or "").upper() == "SELL" and self._works(o) and BT._nrml(o)\n'
         '                    and (BT._app_tag(o) or str(o.get("order_id")) in ours) and not own & {str(o.get("order_id")), str(o.get("tag"))}), None)\n'
         '        if out is not None:\n'
         '            self._alert("NO_NEW_TRADES", f"{self.NAME}: an order of the app to sell {symbol} ({out.get(\'order_id\')}) still works at Zerodha, so BUY {symbol} was not sent. Look at Orders in "\n'
         '                        "Kite.", "error")\n'
         '            return None\n'
         '        kw = self._buy_kw(b)\n'),
        ('        self.late = b\n',
         '        self.late = b\n'
         '        self._hold_claim(b)                                # ── SAME_STRIKE_20270101 ── (DEF-441)\n'),
        ('                b["seen"] = there - b["before"]\n',
         '                b["seen"] = there - b["before"] - (self._bought_by_others(symbol, True) or 0)      # ── SAME_STRIKE_20270101 ──\n'),
        ('        more = max(have, min(b["qty"], have - open_ + max(0, held - b["before"])))\n',
         '        others = self._bought_by_others(symbol, old or now - b["sent"] >= LONG_S)\n'
         '        if others is None:\n'
         '            b["none"] = None\n'
         '            return None, 0.0, False\n'
         '        more = max(have, min(b["qty"], have - open_ + max(0, held - b["before"] - others)))\n'),
        ('        return more, 0.0, self._nothing(b) and (old or (now - b["sent"] >= LONG_S and (book is not None or not (b.get("tag") or b.get("order")))))\n',
         '        return more, 0.0, self._nothing(b) and (old or (now - b["sent"] >= LONG_S and (book is not None or not (b.get("tag") or b.get("order")))))\n'
         '\n'
         '    def _bought_by_others(self, symbol: str, at_last: bool) -> Optional[int]:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-440) Units of the option that other strategies have bought since this one\'s order was sent (nobody had any then, see ALONE; minus = sold short):\n'
         '        they are in the account and not of this order. WAS counted as its own, with a stop order on them. None = not clear now: a book cannot be read, or one of them is buying or\n'
         '        selling it at this moment. at_last = asked for long enough: what stands in the books."""\n'
         '        try:\n'
         '            from app.execution import broker_truth as BT\n'
         '            asked, held = BT.LEDGER.holders(symbol, self.SID), BT.LEDGER.holders(symbol, self.SID, booked=True)\n'
         '        except Exception:\n'
         '            asked = held = None\n'
         '        if asked is None or held is None:\n'
         '            return 0 if at_last else None\n'
         '        return sum(held.values()) if at_last or asked == held else None\n'),
        ('                self._tend_stop(did is not None)           # ── SNX_BROKER_STOP_20261229 ── (now: in the middle of a buy or a sale)\n',
         '                sold = self._hand_sales()                  # ── SAME_STRIKE_20270101 ── (DEF-440)\n'
         '                self._save_again()                         # ── SAME_STRIKE_20270101 ── (DEF-441)\n'
         '                self._tend_stop(did is not None or sold == "booked")      # ── SNX_BROKER_STOP_20261229 ── (now: in the middle of a buy or a sale)\n'),
        ('        b["ask"] = self.clock() + min(ASK_AGAIN_S[1], ASK_AGAIN_S[0] * b["n"])\n',
         '        b["ask"] = self.clock() + min(ASK_AGAIN_S[1], ASK_AGAIN_S[0] * b["n"])\n'
         '        self._hold_claim(b)                                # ── SAME_STRIKE_20270101 ── (DEF-441)\n'),
        ('        self.late, p = None, self.pos\n',
         '        self.late, p = None, self.pos\n'
         '        try:                                               # ── SAME_STRIKE_20270101 ── (DEF-441) what it bought is in hand and seen there (_in_hand): the option is free, or held\n'
         '            from app.execution import broker_truth as BT\n'
         '            BT.LEDGER.unclaim(self.SID, [b["symbol"]])\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[{self.TAG}][LEDGER] {e!r}")\n'),
        ('        p.booked_at = self.clock()\n',
         '        p.booked_at, p.hand_seen = self.clock(), ()\n'),
        ('            if o.get("tradingsymbol") != pos.symbol or str(o.get("order_id")) == out or (pos.sale and pos.sale.get("tag") and str(o.get("tag") or "") == pos.sale["tag"]):\n',
         '            if o.get("tradingsymbol") != pos.symbol or str(o.get("order_id")) in (out, *pos.counted) or (pos.sale and pos.sale.get("tag") and str(o.get("tag") or "") == pos.sale["tag"]):\n'),
        ('            n, v = n + self._filled(o) - theirs, v + (self._filled(o) - theirs) * float(o.get("average_price") or 0)\n',
         '            n, v = n + self._filled(o) - theirs, v + (self._filled(o) - theirs) * float(o.get("average_price") or 0)\n'
         '        n, v = n + sum(x[0] for x in pos.counted.values()), v + sum(x[1] for x in pos.counted.values())      # ── SAME_STRIKE_20270101 ── (and what the note says was sold by hand)\n'),
        ('        if self._ended(pos):\n',
         '        if self._ended(pos):\n'
         "            pos.ended_at = pos.ended_at or self.clock()    # ── SAME_STRIKE_20270101 ── (DEF-442) one reading of the last half hour that failed is asked for again, for two minutes; WAS: the day's close for good\n"
         '            if "approximate" in str(pos.ended[2]) and self.clock() - pos.ended_at < NONE_S:\n'
         '                pos.ended = None\n'
         '                self._wait(15.0)\n'
         '                return None\n'),
        ("        theirs = self._theirs(pos.symbol, THEIRS_S if held == rest else 0.0)      # ── EMBER_F_20270101 ── (just these units are there: what the stop order's check was told within ten seconds will do)\n"
         '        held, hand = self._by_hand(pos, held)\n',
         "        held, hand, theirs = self._by_hand(pos, held, THEIRS_S if held == rest else 0.0)      # ── EMBER_F_20270101 ── (just these units are there: what the stop order's check was told within ten seconds will do)\n"
         "        if theirs is None:                                 # ── SAME_STRIKE_20270101 ── (DEF-440) nothing sold by hand: this trade's units are there, and only these are sold\n"
         '            if hand and self._dark(pos, "units of it were sold in Kite"):\n'
         '                return None\n'
         "            theirs = self._they_got if hand else 0         # (what today's orders say that the others have bought)\n"
         '        else:\n'
         '            pos.dark_at = None\n'
         '        if not self._stops_dark:\n'
         '            pos.gtt_at = None\n'
         "        elif hand and 0 < (held or 0) < rest + theirs:     # ── SAME_STRIKE_20270101 ── (DEF-442) something was sold, and the list that says whether it was another strategy's stop order cannot be read: asked again for half a minute, then it explains nothing (_beside waits on)\n"
         '            pos.gtt_at = pos.gtt_at or self.clock()\n'
         '            if self.clock() - pos.gtt_at < LAG_S:\n'
         '                self._wait(2.0)\n'
         '                write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: units were sold, by hand or by another strategy\'s stop order, and Zerodha\'s list of those cannot be read — asked again")\n'
         '                return None\n'
         '            hand, n = [], self._bought_by_others(pos.symbol, False)\n'
         '            theirs = theirs if n is None else max(0, n)    # (what stands in their books, when none of them is buying or selling it)\n'),
        ('            return None\n'
         '        if theirs and held < rest + theirs:                # ── EMBER_F_20270101 ──\n',
         '            return None\n'
         '        there = held\n'
         '        if theirs and held < rest + theirs:                # ── EMBER_F_20270101 ──\n'),
        ('            rest = self._beside(pos, max(0, held - theirs), rest, px)\n',
         '            rest = self._beside(pos, held, theirs, rest, px, hand)\n'),
        ('            k, v, used = self._got_in_kite(hand, rest - held)      # ── ORDER_FAULTS_20270101 ── (DEF-432)\n',
         '            k, v, used = self._got_in_kite(pos, hand, rest - held)      # ── ORDER_FAULTS_20270101 ── (DEF-432)\n'),
        ('            own, v = self._left_out(pos.symbol) > 0, v + self._gone(pos.symbol, rest - held - k, px)\n'
         '            self._count_them(used)\n',
         '            own, v = self._left_out(pos.symbol) > 0, v + self._gone(pos.symbol, rest - held - k, px)\n'
         '            self._count_them(pos, used)\n'),
        ('            rest = held\n',
         '            rest = held\n'
         "        if self._hand_open > max(0, there - theirs - rest):      # ── SAME_STRIKE_20270101 ── (DEF-442) the user's own order is open for these very units: both would sell them\n"
         '            pos.open_at = pos.open_at or self.clock()\n'
         '            self.alert_once(f"handopen{pos.symbol}{pos.sig_ts}", "SNX_EXIT_STUCK", f"{pos.symbol}: has to be sold, and your own order in Kite to sell {self._hand_open} units of it is still open. "\n'
         '                            f"The app waits {STUCK_S:.0f} seconds for it and then sells the {rest} units itself. Cancel it in Kite then: filled later, it would open a new position.", "critical")\n'
         '            if self.clock() - pos.open_at < STUCK_S:\n'
         '                self._keep_sale(pos)\n'
         '                self._wait(2.0)\n'
         '                return None\n'),
        ('        held -= self._theirs(pos.symbol)                   # ── EMBER_F_20270101 ──\n',
         '        theirs = self._theirs(pos.symbol)                  # ── EMBER_F_20270101 ──\n'
         '        if theirs is None and self._dark(pos, "a sale of an earlier day had no clear end"):      # ── SAME_STRIKE_20270101 ── (DEF-440)\n'
         '            return False\n'
         '        held -= theirs or 0\n'),
        ('    def _beside(self, pos, own: int, rest: int, px: float) -> int:\n',
         '    def _beside(self, pos, there: int, theirs: int, rest: int, px: float, hand: Optional[List[dict]]) -> int:\n'),
        ('        t, miss = self.clock(), rest - own\n'
         '        n, avg, ids = BT.closed_outside(self.executor, pos.symbol, self.SID, False, want=rest, entry_ts=pos.entry_ts)\n',
         '        t, own, gone = self.clock(), max(0, there - theirs), rest + theirs - there\n'
         '        miss = rest - own\n'
         '        m = pos.missing if pos.missing and pos.missing["n"] == miss else {"n": miss, "at": t, "k": 0}\n'
         '        stays = m["k"] + 1 >= NONE_READS and t - m["at"] >= NONE_S\n'
         "        # ── SAME_STRIKE_20270101 ── (DEF-440) the sales by hand explain every unit that is missing. (DEF-442) Not while the other strategy's book may list what it has just sold: then they\n"
         "        # may have been the user's own units, and this trade's are all there\n"
         '        if hand and not (self._doubt and (not stays or self._late >= gone)) and self._got_in_kite(pos, hand, gone)[0] == gone:\n'
         '            n, avg, used = self._got_in_kite(pos, hand, miss)\n'
         '            avg /= n\n'
         '            self._count_them(pos, used)\n'
         '        else:                                              # (own_ids: what an earlier trade or this one has counted, and the stop orders of others, are no sale by hand of these units)\n'
         '            own_ids = {oid for oid, (who, opens) in BT.order_owners().items() if who == self.SID and not opens} | set(pos.counted) | self._not_ours\n'
         '            n, avg, ids = BT.closed_outside(self.executor, pos.symbol, self.SID, False, want=rest, entry_ts=pos.entry_ts, own_ids=own_ids)\n'),
        ('            m = pos.missing = pos.missing if pos.missing and pos.missing["n"] == miss else {"n": miss, "at": t, "k": 0}\n'
         '            m["k"] += 1\n'
         '            if m["k"] < NONE_READS or t - m["at"] < NONE_S:\n',
         '            pos.missing, m["k"] = m, m["k"] + 1\n'
         '            if not stays:\n'),
        ('                return own\n',
         '                return own\n'
         "            if self._late >= gone and there >= rest:       # ── SAME_STRIKE_20270101 ── (DEF-442) today's orders show who has sold them: the other strategy, whose book is late (all it has bought and sold: an earlier sale that its book knows is none). WAS: booked as closed, with the units still at Zerodha\n"
         '                write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: the units that are missing were sold by the other strategy, its book still lists them: the {rest} of this trade are sold")\n'
         '                pos.missing = None\n'
         '                return rest\n'),
        ('    def _not_there(self, pos, rest: int, px: float, reason: str, hand: List[dict]) -> Optional[Tuple[float, str]]:\n',
         '    def _not_there(self, pos, rest: int, px: float, reason: str, hand: Optional[List[dict]]) -> Optional[Tuple[float, str]]:\n'),
        ('        k, v, used = self._got_in_kite(hand, rest)\n',
         '        k, v, used = self._got_in_kite(pos, hand, rest)\n'),
        ('        pos.sold_units, pos.sold_value = pos.qty, pos.sold_value + v + self._gone(pos.symbol, rest - k, px)\n'
         '        self._count_them(used)\n',
         '        pos.sold_units, pos.sold_value = pos.qty, pos.sold_value + v + self._gone(pos.symbol, rest - k, px)\n'
         '        self._count_them(pos, used)\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_stop.py': [
        ('GHOST_S = 180.0                    # one that never came is looked for so long after it was sent: it may come late\n',
         'GHOST_S = (180.0, 900.0)           # one that never came is looked for so long after it was sent: it may come late; ── SAME_STRIKE_20270101 ── (DEF-442) and then every 25 seconds up to a quarter of an hour (WAS given up after 3 minutes: fired later, it sells what another strategy holds)\n'),
        ("        held, theirs = self._held(p.symbol), self._theirs(p.symbol)      # ── EMBER_F_20270101 ── (TD-438) another strategy's units of the same option are not this trade's\n",
         "        held, theirs = self._held(p.symbol), self._theirs(p.symbol) or 0      # ── EMBER_F_20270101 ── (TD-438) another strategy's units of the same option are not this trade's\n"),
        ('        s = {"symbol": p.symbol, "sig_ts": int(p.sig_ts or 0), "id": None, "units": units, "px": px, "sent": t}\n',
         '        s = {"symbol": p.symbol, "sig_ts": int(p.sig_ts or 0), "id": None, "units": units, "px": px, "sent": t}\n'
         "        if (p.resumed or p.stop_tried) and self._hand_sales(True):      # ── SAME_STRIKE_20270101 ── (DEF-440) sold by hand meanwhile? Then the units in the account may be another strategy's, and this order would sell them\n"
         '            self._stop_at = self.clock() + 2.0\n'
         '            return\n'),
        ('                    return self._in_place(p)\n',
         '                    return self._in_place(p)\n'
         '        if self.stop is not None and not self.stop["id"] and self.stop not in self._ghosts:      # ── SAME_STRIKE_20270101 ── (DEF-442) the one before had no answer: should it come after this trade is over, it has to go too\n'
         '            self._ghosts.append(self.stop)\n'),
        ('        p.sale = p.sale or {"tag": None, "order": oid, "units": s["units"], "px": s["px"], "sent": when}\n',
         '        # ── SAME_STRIKE_20270101 ── (over: units of this very order that were counted as sold by hand, before it was known as this one: not units that were sold twice)\n'
         '        p.sale = p.sale or {"tag": None, "order": oid, "units": s["units"], "px": s["px"], "sent": when, "over": int((p.counted.get(oid) or [0])[0])}\n'),
        ('        self._ghosts = [s for s in self._ghosts if not s["id"] and t - s["sent"] < GHOST_S and s is not self.stop]\n'
         '        if self._ghosts and t - self._ghost_at >= LOOK_SOON_S:\n'
         '            self._ghost_at, rows = t, self._read_gtts()\n',
         '        self._ghosts = [s for s in self._ghosts if not s["id"] and t - s["sent"] < GHOST_S[1] and s is not self.stop]\n'
         '        if self._ghosts and t - self._ghost_at >= (LOOK_SOON_S if t - self._ghosts[-1]["sent"] < GHOST_S[0] else LEFT_S):\n'
         '            from app.execution import order_notes as ON\n'
         '            others = {str(g["id"]) for sid in ON.sids() if sid != self.SID for g in ON.gtts(sid)}      # ── SAME_STRIKE_20270101 ── (one that another strategy has noted as its own is not this one\'s, whatever it looks like)\n'
         '            self._ghost_at, rows = t, [g for g in self._read_gtts() or [] if str(g.get("id")) not in others]\n'),
        ('        if waited < (BLIND_S if how == "blind" else LAG_S if reason == "SL" else STUCK_S):      # (at the stop it has probably just fired, and every list is behind)\n',
         "        # ── SAME_STRIKE_20270101 ── (DEF-442) in an option that another strategy holds too, a second sale takes its units: there the wait is longer than Zerodha's lists are behind\n"
         '        if waited < (BLIND_S if how == "blind" or self._theirs(p.symbol, LOOK_S) else LAG_S if reason == "SL" else STUCK_S):      # (at the stop it has probably just fired, and every list is behind)\n'),
    ],
    'backend/app/engine/snx_v1/test_sphinx_stop.py': [
        ('    check("TC-SPH-0386", "the user sells it in Kite: the GTT is taken off within a minute or two, for it would open a new position", not K.active() and K.account() == 0 and "SNX_NOT_THERE" in codes(), full())\n',
         '    check("TC-SPH-0386", "the user sells it in Kite: the GTT is taken off within a minute or two, for it would open a new position", not K.active() and K.account() == 0 and "BROKER_FLAT" in codes(), full())      # ── SAME_STRIKE_20270101 ── (WAS SNX_NOT_THERE: now it is booked at the price got in Kite)\n'),
    ],
    'backend/app/engine/test_fleet_adversarial.py': [
        ('        BT.reset_app_orders()            # a new fake broker reuses order ids\n',
         '        BT.reset_app_orders()            # a new fake broker reuses order ids\n'
         '    for f in BT._kill_dir().glob("*_gtt_kill.json"):      # ── SAME_STRIKE_20270101 ── …and has none of the stop orders that an earlier case left behind\n'
         '        f.unlink()\n'
         '    BT._KILL_NOW.clear(), BT._KILL_READ.clear()\n'),
    ],
    'backend/app/engine/tma2/test_tma2_e2e.py': [
        ('    SL.load_strategy_config_ex = lambda sid: (cfg, False)\n',
         '    SL.load_strategy_config_ex = lambda sid: (cfg if sid == "TMA_V2" else {}, False)   # the others are OFF\n'),
    ],
    'backend/app/engine/tma2/test_tma2_weekend_kicker_live.py': [
        ('        CFG["weekend_kicker"] = dict(wk)\n'
         '    SL.load_strategy_config_ex = lambda sid: (CFG, False)\n',
         '        CFG["weekend_kicker"] = dict(wk)\n'
         '    SL.load_strategy_config_ex = lambda sid: (CFG if sid == "TMA_V2" else {}, False)   # the others are OFF\n'),
        ('    m, k, ch = setup()\n'
         '    SL.load_strategy_config_ex = lambda sid: (CFG, False)\n',
         '    m, k, ch = setup()\n'
         '    SL.load_strategy_config_ex = lambda sid: (CFG if sid == "TMA_V2" else {}, False)   # the others are OFF\n'),
    ],
    'backend/app/engine/tma2/test_tma_paper_fallback.py': [
        ('E.SL.load_strategy_config_ex = lambda sid: (cfg1, False)\n',
         'E.SL.load_strategy_config_ex = lambda sid: (cfg1 if sid == "TMA_V1" else {}, False)   # the others are OFF\n'),
    ],
    'backend/app/engine/tma2/tma2_trade_manager.py': [
        ('from app.risk import account_guard as _AG                       # noqa: E402  ── ACCOUNT_GUARD_20261224 ──\n',
         'from app.risk import account_guard as _AG                       # noqa: E402  ── ACCOUNT_GUARD_20261224 ──\n'
         'from app.engine.scalp_common.live_exit import NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY, closed_by_hand   # noqa: E402  ── SAME_STRIKE_20270101 ── (DEF-439)\n'
         '_SHORTAGE_S = 150.0          # ── SAME_STRIKE_20270101 ── Kite showed nothing, and then gives no answer: so long that reading still counts\n'),
        ('        if status == "triggered":\n'
         '            self._defer_to_gtt = True\n'
         '            write_audit_log(f"[{self._sid}][SL][ALREADY_FIRED] gtt={gid} is "\n'
         '                            f"triggered at the broker — NOT placing app exit; "\n'
         '                            f"monitor will book the real fill + close hedge")\n'
         '            record_alert("TMA_GTT_ALREADY_FIRED",\n'
         '                         f"TMA_V2: SL GTT already executed at the broker — "\n'
         '                         f"app exit suppressed (double-fire guard); booking "\n'
         '                         f"follows the broker fill.",\n'
         '                         severity="warning", strategy_id=self._sid,\n'
         '                         mode="live")\n',
         '        if status == "triggered":\n'
         '            self._sl_already_fired(gid)\n'),
        ('            write_audit_log(f"[{self._sid}][SL][CANCEL_ERR] gtt={gid} {e}")\n',
         '            write_audit_log(f"[{self._sid}][SL][CANCEL_ERR] gtt={gid} {e}")\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-437) it can fire between that look and the cancel, and the cancel answers True then too. Its id was\n'
         "        # dropped and the app bought back a second time, beside the stop's own order: that closed another strategy's short.\n"
         '        if gone and _BT.stop_fired(self.executor, gid):\n'
         '            if self.group is g:                      # (the monitor may have booked it in the meantime)\n'
         '                self._sl_already_fired(gid)\n'
         '            return\n'),
        ('                        f"GTT + backstop own this exit (no double-fire)")\n',
         '                        f"GTT + backstop own this exit (no double-fire)")\n'
         '\n'
         '    def _sl_already_fired(self, gid) -> None:\n'
         '        self._defer_to_gtt = True\n'
         '        write_audit_log(f"[{self._sid}][SL][ALREADY_FIRED] gtt={gid} is "\n'
         '                        f"triggered at the broker — NOT placing app exit; "\n'
         '                        f"monitor will book the real fill + close hedge")\n'
         '        record_alert("TMA_GTT_ALREADY_FIRED",\n'
         '                     f"TMA_V2: SL GTT already executed at the broker — "\n'
         '                     f"app exit suppressed (double-fire guard); booking "\n'
         '                     f"follows the broker fill.",\n'
         '                     severity="warning", strategy_id=self._sid,\n'
         '                     mode="live")\n'),
        ('                            _fired = _BT.fired_gtt_orders(\n'
         '                                self.executor, gid, symbol=g["sell"]["symbol"], short=True,\n'
         '                                qtys=[int(g["sell"]["qty"])])\n',
         '                            _fired = self._stop_orders(gid, g["sell"]["symbol"], int(g["sell"]["qty"]))   # ── SAME_STRIKE_20270101 ──\n'),
        ('                                                    f"already filled {_q} @{_px}")\n',
         '                                                    f"already filled {_q} @{_px}")\n'
         '                                else:\n'
         '                                    self._stop_unnamed(gid, g["sell"], reason)   # ── SAME_STRIKE_20270101 ──\n'),
        ('        st["working"].pop(leg, None)\n',
         '        st["working"].pop(leg, None)\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-439) every order is counted once: _room() finds the orders from before a restart again by their ids\n'
         '        if str(oid) in st.setdefault("own_ids", []):\n'
         '            return False\n'),
        ('            fills.append((r.filled_qty, r.avg_price))\n',
         '            fills.append((r.filled_qty, r.avg_price))\n'
         '            st["own_ids"].append(str(oid))\n'),
        ('                fired = _BT.fired_gtt_orders(self.executor, gid, symbol=sym, short=True,\n'
         '                                             qtys=[int(g["sell"]["qty"])])\n',
         '                fired = self._stop_orders(gid, sym, int(g["sell"]["qty"]))   # ── SAME_STRIKE_20270101 ──\n'),
        ('                    return True\n'
         '                return False\n',
         '                    return True\n'
         '                self._stop_unnamed(gid, g["sell"], st["reason"])   # ── SAME_STRIKE_20270101 ──\n'
         '                return False\n'),
        ('                st["_slow_look"] = st.get("attempts")\n',
         '                st["_slow_look"] = st.get("attempts")\n'
         '                st["_no_answer"] = self._clock() - t0 >= 7     # ── SAME_STRIKE_20270101 ── (so long the Kite client waits)\n'),
        ('\n'
         '    def _exit_sell_leg(self, g: Dict, st: dict) -> bool:\n',
         '\n'
         '    # ── SAME_STRIKE_20270101 BEGIN ── (DEF-437, DEF-439)\n'
         '    def _stop_orders(self, gid, sym: str, qty: int) -> list:\n'
         '        """The order(s) of the stop that has fired. Kite does not name them at once: asked again for 3 seconds, because an order\n'
         '        of the app beside it buys back twice."""\n'
         '        for look in range(4):\n'
         '            if look:\n'
         '                self._sleep(1.0)\n'
         '            ids = _BT.fired_gtt_orders(self.executor, gid, symbol=sym, short=True, qtys=[qty])\n'
         '            if ids:\n'
         '                return ids\n'
         '        return []\n'
         '\n'
         '    def _stop_unnamed(self, gid, sell: dict, reason: str) -> None:\n'
         '        """Its order is still not known, and on a shared contract the position does not tell either: the exit goes on, as before."""\n'
         '        if self._net_qty(sell["symbol"]) is not None:\n'
         '            return\n'
         '        msg = (f"{self._sid} {reason}: the stop order (GTT {gid}) on {sell[\'symbol\']} has fired, but Kite does not show which order it placed. The app "\n'
         '               f"sends its own buy-back now. Another strategy holds the same contract (or the positions cannot be read): look at Orders in Kite, and if "\n'
         '               f"{sell[\'qty\']} of it were bought back twice, sell them again once.")\n'
         '        write_audit_log(f"[{self._sid}][EXIT][STOP_UNNAMED] {msg}")\n'
         '        record_alert("TMA_EXIT_STUCK", msg, severity="error", strategy_id=self._sid, mode="live", symbol=sell["symbol"])\n'
         '        try:\n'
         '            notify_critical({"message": msg, "severity": "error"})\n'
         '        except Exception:\n'
         '            pass\n'
         '\n'
         '    def _room(self, g: Dict, st: dict, leg: str) -> tuple:\n'
         '        """Another strategy holds the contract too, and _count_closed_outside() has found nothing (more). -> (room, seen)\n'
         '          room  at most so many may be sent now: more would open a position the other way round. None: no limit is known, the exit goes as before.\n'
         '          seen  Kite has shown that just now (else it is what it showed before, and now it gives no answer).\n'
         '        Lots that prove to be closed by hand in the meantime are put to the fills. One look at the positions when nothing is missing."""\n'
         '        L, short = g["sell" if leg == "SELL" else "hedge"], leg == "SELL"\n'
         '        fills, sym, qty, room = st["sell_fills" if short else "hedge_fills"], L["symbol"], int(L["qty"]), None\n'
         '        if self.group and self.kick and sym == self.kick["symbol"] == self.group["sell"]["symbol"]:\n'
         '            return None, False                         # (the weekend trade and the short hide each other in the net)\n'
         '        try:\n'
         '            rec = _BT.exit_intents(self._sid).get(f"{g.get(\'group_id\')}:{leg}") or {}\n'
         '            if rec and rec.get("run") != getattr(self, "_run_id", None):\n'
         '                o, readable = _BT.find_tagged(self.executor, rec.get("tag"))\n'
         '                if not readable or (o and str(o.get("status") or "").upper() not in ("COMPLETE", "CANCELLED", "REJECTED", "LAPSED")):\n'
         '                    return None, False                 # an order from before a restart still works (or nobody can tell): it is taken up first\n'
         '            if st.get("_slow_look") != st.get("attempts"):\n'
         '                mine = st.setdefault("own_ids", [])\n'
         '                # own_sales: a closing that needed two orders, and the app was started again: its note names only the last one. The first was\n'
         "                # forgotten, and its lots were bought back once more, out of the other strategy's.\n"
         '                n, px, ids, room = closed_by_hand(self._sid, self.executor, sym, short, qty - sum(q for q, _ in fills), qty, entry_ts=g.get("sig_ts"),\n'
         '                                                  entry_order_id=L.get("order_id"), own_ids=mine + [g.get("_stop_oid")], sleep=self._sleep, own_sales=True)\n'
         '                if n:                                  # (Kite can list an order without its price)\n'
         '                    fills.append((n, px or (st["model_sell_px"] if short else self._hedge_exit_price(g, st["exit_ts"]))))\n'
         '                    mine += ids\n'
         '            elif not st.get("_no_answer"):             # the broker is slow: only the positions, and only once\n'
         '                net, held = _BT._net_beside(self.executor, sym, self._sid) or (0, {})\n'
         '                if held and all((q < 0) == short for q in held.values()):\n'
         '                    room = max(0, -net if short else net)\n'
         '        except Exception as e:\n'
         '            write_audit_log(f"[{self._sid}][EXIT][ROOM_ERR] {sym} {e!r}")\n'
         '        caps, got = st.setdefault("caps", {}), sum(q for q, _ in fills)      # {leg: (so much of it can be closed in all, when Kite showed that)}\n'
         '        if room is not None:\n'
         '            if room < qty - got:\n'
         '                caps[leg] = (got + room, self._clock())\n'
         '            else:\n'
         '                caps.pop(leg, None)\n'
         '            return room, True\n'
         '        cap, at = caps.get(leg) or (None, 0.0)\n'
         '        if cap is None:\n'
         '            return None, False\n'
         '        if cap or self._clock() - at < _SHORTAGE_S:\n'
         '            return max(0, cap - got), False\n'
         '        # it showed nothing at all, and since then it does not answer: that can have been a wrong answer, and an exit is never blocked for good\n'
         '        caps.pop(leg)\n'
         '        record_alert("RECONCILE_NEEDED", f"Timberwolf: Kite showed too few {sym}, and now the app cannot see any more what is left of it. It {\'buys back\' if short else \'sells\'} "\n'
         '                     f"its own {qty - got} now. Please check this contract in Kite: it may have to be corrected there by hand.",\n'
         '                     severity="warning", strategy_id=self._sid, mode="live", symbol=sym)\n'
         '        return None, False\n'
         '\n'
         '    def _nothing_left(self, sym: str, short: bool) -> bool:\n'
         '        """Kite shows nothing of a shared contract any more. True = it stayed so (three looks over two minutes): the leg is over. No order\n'
         '        of the list proves that: it can be the other strategy\'s stop order."""\n'
         '        return _BT.flat_proven(self.executor, sym, self._sid, short, not_before_ts=_BT.NO_ORDER_PROVES, clock=self._clock, log=write_audit_log)\n'
         '    # ── SAME_STRIKE_20270101 END ──\n'
         '\n'
         '    def _exit_sell_leg(self, g: Dict, st: dict) -> bool:\n'),
        ('        self._drop_old_stop_order(g, st)               # ── TMA2_OWN_LOTS_20261225 ──\n',
         '        self._drop_old_stop_order(g, st)               # ── TMA2_OWN_LOTS_20261225 ──\n'
         '        had = len(st["sell_fills"])\n'),
        ('            return False\n'
         '        # ── BROKER_TRUTH_20261114 ── ORDER TRUTH FIRST: our own fills for the\n',
         '            return False\n'
         '        counted = len(st["sell_fills"]) > had               # ── SAME_STRIKE_20270101 ── (an order that Kite lists without a price is not)\n'
         '        # ── BROKER_TRUTH_20261114 ── ORDER TRUTH FIRST: our own fills for the\n'),
        ('                return self._exit_sell_leg(g, st)\n'
         '        observed = self._net_qty(sym)\n',
         '                return self._exit_sell_leg(g, st)\n'
         '        observed, room = self._net_qty(sym), None\n'),
        ('        if observed is None:                           # ── TMA2_OWN_LOTS_20261225 ── (DEF-302)\n'
         '            got += self._count_closed_outside(g, st, "SELL")\n',
         '        if observed is None:                           # ── TMA2_OWN_LOTS_20261225 ── (DEF-302)\n'
         '            shared = _BT.LEDGER.shared(sym, self._sid)\n'
         '            got += self._count_closed_outside(g, st, "SELL")\n'),
        ('            if got >= qty:\n',
         '            # ── SAME_STRIKE_20270101 ── (DEF-439) what is left unexplained: never more than Kite still shows. The whole quantity went out,\n'
         '            # and where the user had closed a part of the line that opened a position the other way round.\n'
         '            if got < qty:\n'
         '                room, seen = self._room(g, st, "SELL")\n'
         '                got = sum(q for q, _ in st["sell_fills"])\n'
         '                if room is None and shared:\n'
         '                    observed = self._net_qty(sym)      # (the other strategy may have booked its exit while we asked: then all that is there is ours)\n'
         '            if got >= qty or (room == 0 and seen and self._nothing_left(sym, True)):\n'),
        ('                st["sell_px"] = self._vwap(st["sell_fills"])\n',
         '                st["sell_px"] = self._vwap(st["sell_fills"]) or st["model_sell_px"]\n'),
        ('                return True\n'
         '        # ── FLAT_NEEDS_PROOF_20261115 ── flat with no fill of ours: prove it\n',
         '                return True\n'
         '            if room == 0:\n'
         '                st["last_error"] = NOTHING_LEFT_WHY\n'
         '                return False\n'
         '        # ── FLAT_NEEDS_PROOF_20261115 ── flat with no fill of ours: prove it\n'),
        ('            return True\n'
         '        if settled and observed is None:\n'
         '            # our order COMPLETE but positions unreadable: the fill is truth\n',
         '            return True\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-439) …but if its lots are counted, they are fewer than ours, and Kite shows more: it was for a part\n'
         '        # only (Kite had shown too few). The whole leg was booked, and the rest stayed short without a hedge.\n'
         '        if settled and observed is None and not (counted and room):\n'
         '            # our order COMPLETE but positions unreadable: the fill is truth\n'),
        ('        buy_qty = (qty - got) if observed is None else min(qty, -observed)\n',
         '        buy_qty = (qty - got) if observed is None else min(qty, -observed)\n'
         '        if room is not None:\n'
         '            buy_qty = min(buy_qty, room)               # ── SAME_STRIKE_20270101 ── never more than Kite still shows\n'),
        ('        if filled and after is None:\n',
         '        fewer = observed is None and got < sum(q for q, _ in st["sell_fills"]) < qty      # ── SAME_STRIKE_20270101 ── the order was not for the whole rest\n'
         '        if filled and after is None and not fewer:\n'),
        ('            st["sell_px"] = self._vwap(st["sell_fills"]) or st["model_sell_px"]\n'
         '            return True\n'
         '        return False\n',
         '            st["sell_px"] = self._vwap(st["sell_fills"]) or st["model_sell_px"]\n'
         '            return True\n'
         '        if filled and after is None and fewer:         # ── SAME_STRIKE_20270101 ── looked at again in the next minute\n'
         '            st["last_error"] = ONLY_SO_MANY_WHY.format(sum(q for q, _ in st["sell_fills"]) - got)\n'
         '        return False\n'),
        ('        sym, qty = g["hedge"]["symbol"], int(g["hedge"]["qty"])\n',
         '        sym, qty = g["hedge"]["symbol"], int(g["hedge"]["qty"])\n'
         '        had = len(st["hedge_fills"])\n'),
        ('            return False\n'
         '        got = sum(q for q, _ in st["hedge_fills"])          # ── BROKER_TRUTH_20261114 ──\n',
         '            return False\n'
         '        counted = len(st["hedge_fills"]) > had               # ── SAME_STRIKE_20270101 ── (an order that Kite lists without a price is not)\n'
         '        got = sum(q for q, _ in st["hedge_fills"])          # ── BROKER_TRUTH_20261114 ──\n'),
        ('            return True\n'
         '        observed = self._net_qty(sym)\n',
         '            return True\n'
         '        observed, room = self._net_qty(sym), None\n'),
        ('        if observed is None:                           # ── TMA2_OWN_LOTS_20261225 ── (DEF-302)\n'
         '            got += self._count_closed_outside(g, st, "HEDGE")\n',
         '        if observed is None:                           # ── TMA2_OWN_LOTS_20261225 ── (DEF-302)\n'
         '            shared = _BT.LEDGER.shared(sym, self._sid)\n'
         '            got += self._count_closed_outside(g, st, "HEDGE")\n'),
        ('            if qty > 0 and got >= qty:\n',
         '            if got < qty:                              # ── SAME_STRIKE_20270101 ── (DEF-439) as in _exit_sell_leg\n'
         '                room, seen = self._room(g, st, "HEDGE")\n'
         '                got = sum(q for q, _ in st["hedge_fills"])\n'
         '                if room is None and shared:\n'
         '                    observed = self._net_qty(sym)\n'
         '            if qty > 0 and (got >= qty or (room == 0 and seen and self._nothing_left(sym, False))):\n'),
        ('                st["hedge_px"] = self._vwap(st["hedge_fills"])\n',
         '                st["hedge_px"] = self._vwap(st["hedge_fills"]) or self._hedge_exit_price(g, st["exit_ts"])\n'),
        ('                return True\n'
         '        if (qty > 0 and observed is not None and observed <= 0 and not st["hedge_fills"]\n',
         '                return True\n'
         '            if room == 0:\n'
         '                st["last_error"] = NOTHING_LEFT_WHY\n'
         '                return False\n'
         '        if (qty > 0 and observed is not None and observed <= 0 and not st["hedge_fills"]\n'),
        ('            return True\n'
         '        if settled and observed is None:\n'
         '            st["hedge_done"] = True\n',
         '            return True\n'
         '        if settled and observed is None and not (counted and room):     # ── SAME_STRIKE_20270101 ── as in _exit_sell_leg\n'
         '            st["hedge_done"] = True\n'),
        ('        sell_qty = (qty - got) if observed is None else min(qty, observed)\n',
         '        sell_qty = (qty - got) if observed is None else min(qty, observed)\n'
         '        if room is not None:\n'
         '            sell_qty = min(sell_qty, room)             # ── SAME_STRIKE_20270101 ── never more than Kite still shows\n'),
        ('            return False\n'
         '        if (sum(q for q, _ in st["hedge_fills"]) >= qty\n',
         '            return False\n'
         '        fewer = observed is None and got < sum(q for q, _ in st["hedge_fills"]) < qty     # ── SAME_STRIKE_20270101 ── the order was not for the whole rest\n'
         '        if (sum(q for q, _ in st["hedge_fills"]) >= qty\n'),
        ('                or (after is not None and after <= 0) or (filled and after is None)):\n',
         '                or (after is not None and after <= 0)\n'
         '                or (filled and after is None and not fewer)):\n'),
        ('                              or self._hedge_exit_price(g, st["exit_ts"]))\n'
         '            return True\n'
         '        return False\n',
         '                              or self._hedge_exit_price(g, st["exit_ts"]))\n'
         '            return True\n'
         '        if filled and after is None and fewer:         # ── SAME_STRIKE_20270101 ── looked at again in the next minute\n'
         '            st["last_error"] = ONLY_SO_MANY_WHY.format(sum(q for q, _ in st["hedge_fills"]) - got)\n'
         '        return False\n'),
        ('                        f"err={err!r} — nothing booked, retrying next minute")\n',
         '                        f"err={err!r} — nothing booked, retrying next minute")\n'
         '        gone = err.startswith(("Kite shows nothing", "Kite showed only"))      # ── SAME_STRIKE_20270101 ── (never "buy it back" when Kite shows none)\n'
         '        cap = (st.get("caps") or {}).get(leg)          # (…nor more than Kite showed)\n'
         '        left = cap[0] - sum(q for q, _ in st["sell_fills" if leg == "SELL" else "hedge_fills"]) if cap else (sell if leg == "SELL" else hedge)["qty"]\n'
         '        leg = leg + "_GONE" if gone else leg           # (told even when the same leg was reported as open before)\n'),
        ('        if leg == "SELL":\n',
         '        if gone:\n'
         '            msg = (f"{self._sid} {st[\'reason\']}: exit of {(sell if leg == \'SELL_GONE\' else hedge)[\'symbol\']} NOT CONFIRMED — {err}."\n'
         '                   + (f" Hedge {hedge[\'symbol\']} is being KEPT (not sold)." if leg == "SELL_GONE" else "") + " The app looks again every minute.")\n'
         '            err = ""\n'
         '        elif leg == "SELL":\n'),
        ('                   f"x{sell[\'qty\']} NOT FILLED — SHORT IS STILL OPEN. Hedge "\n',
         '                   f"x{left} NOT FILLED — SHORT IS STILL OPEN. Hedge "\n'),
        ('                   f"{hedge[\'symbol\']} x{hedge[\'qty\']} did NOT fill — long "\n',
         '                   f"{hedge[\'symbol\']} x{left} did NOT fill — long "\n'),
        ('                     symbol=(sell if leg == "SELL" else hedge)["symbol"])\n',
         '                     symbol=(sell if leg.startswith("SELL") else hedge)["symbol"])\n'),
        ('                        f"working={working} err={err!r} — nothing booked, retrying next minute")\n',
         '                        f"working={working} err={err!r} — nothing booked, retrying next minute")\n'
         '        gone = err.startswith(("Kite shows nothing", "Kite showed only"))      # ── SAME_STRIKE_20270101 ── (never "sell it" when Kite shows none)\n'),
        ('               f"the long is still open. The app retries every minute, or SELL it manually in Kite.")\n',
         '               f"the long is still open. The app retries every minute, or SELL it manually in Kite.")\n'
         '        if gone:\n'
         '            msg, err = f"{self._sid}: weekend kicker {k[\'symbol\']} x{k[\'qty\']}: sale NOT CONFIRMED — {err}. The app looks again every minute.", ""\n'),
    ],
    'backend/app/engine/tsg/tsg_manager.py': [
        ('from app.execution import margin_check as _MC     # ── MARGIN_CHECK_20261224 ── (TD-341)\n',
         'from app.execution import margin_check as _MC     # ── MARGIN_CHECK_20261224 ── (TD-341)\n'
         'from app.engine.scalp_common.live_exit import NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY, closed_by_hand   # ── SAME_STRIKE_20270101 ── (DEF-439)\n'),
        ('\n'
         '    def _last_fill(self, symbol: str, txn: str) -> Optional[float]:\n',
         '\n'
         '    # ── SAME_STRIKE_20270101 BEGIN ── (DEF-439)\n'
         '    def _count_by_hand(self, leg: TsgLeg, fills: list) -> Optional[int]:\n'
         '        """Another strategy holds the contract too: what the user has closed of this leg in Kite is put to its fills (with the order ids, so\n'
         '        that a retry or a restart does not count it again). → how many may be sent now, None = no limit known."""\n'
         '        n, px, ids, room = closed_by_hand(\n'
         '            _sid(self), self.executor, leg.symbol, leg.is_short, leg.qty - sum(f[0] for f in fills), leg.qty, entry_ts=self._midnight(),\n'
         '            entry_order_id=leg.entry_order_id, own_ids=[i for f in fills if len(f) > 2 for i in f[2]], sleep=self._sleep)\n'
         '        if n:\n'
         '            fills.append((n, px, ids))\n'
         '            self._persist()\n'
         '        return room\n'
         '    # ── SAME_STRIKE_20270101 END ──\n'
         '\n'
         '    def _last_fill(self, symbol: str, txn: str) -> Optional[float]:\n'),
        ('            # (another strategy may hold the same contract).\n',
         '            # (another strategy may hold the same contract).\n'
         '            room = None\n'),
        ('                    return self._exit_stuck(leg, reason, _BT.FLAT_UNPROVEN_WHY)\n'
         '            if not flat and not (obs is None and sum(f[0] for f in fills) >= leg.qty):\n',
         '                    return self._exit_stuck(leg, reason, _BT.FLAT_UNPROVEN_WHY)\n'
         '                # ── SAME_STRIKE_20270101 ── (DEF-439) a shared contract: our own quantity went out also when the user had closed\n'
         "                # this leg in Kite already, and that closed the other strategy's lots or opened a naked position.\n"
         '                if obs is None:\n'
         '                    room = self._count_by_hand(leg, fills)\n'
         '                    if room == 0 and sum(f[0] for f in fills) < leg.qty:\n'
         '                        # (also after a part of ours has filled: one empty answer of Kite booked the whole leg, and the rest stayed open)\n'
         '                        if not _BT.flat_proven(self.executor, leg.symbol, _sid(self), leg.is_short, not_before_ts=_BT.NO_ORDER_PROVES,\n'
         "                                               clock=self._clock, log=write_audit_log):      # (no order of the list is proof: it may be the other strategy's)\n"
         '                            return self._exit_stuck(leg, reason, NOTHING_LEFT_WHY)\n'
         '                        flat = True\n'
         '            if not flat and not (obs is None and sum(f[0] for f in fills) >= leg.qty):\n'),
        ('                    if obs is None else min(leg.qty, abs(obs))\n',
         '                    if obs is None else min(leg.qty, abs(obs))\n'
         '                short_of = room is not None and room < qty   # ── SAME_STRIKE_20270101 ── never more than Kite still shows\n'
         '                qty = room if short_of else qty\n'),
        ('                        or (obs is None and r.filled)\n',
         '                        or (obs is None and r.filled and not short_of)\n'),
        ('                why = f"exit did not fill ({r.status} {r.message})".strip()\n',
         '                why = f"exit did not fill ({r.status} {r.message})".strip() if not (short_of and r.filled) else \\\n'
         '                    ONLY_SO_MANY_WHY.format(qty)       # ── SAME_STRIKE_20270101 ──\n'),
        ('            extra = ""\n'
         '            if leg.is_short:\n',
         '            extra = ""\n'
         '            if leg.is_short and not why.startswith(("Kite shows nothing", "Kite showed only")):      # ── SAME_STRIKE_20270101 ── (never "buy it back" when Kite shows none)\n'),
    ],
    'backend/app/engine/vet/vet_manager.py': [
        ('    _sp4.loader.exec_module(_NA)\n',
         '    _sp4.loader.exec_module(_NA)\n'
         'try:                                                       # ── SAME_STRIKE_20270101 ── (DEF-439)\n'
         '    from app.engine.scalp_common.live_exit import NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY, closed_by_hand\n'
         'except ImportError:                                        # standalone tests: as before\n'
         '    NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY, closed_by_hand = "", "", lambda *a, **k: (0, None, [], None)\n'),
        ('                ok = self._unwind_long(wing_row["tradingsymbol"], _eq)\n',
         '                ok = self._unwind_long(wing_row["tradingsymbol"], _eq, _oid(wing_oid))\n'),
        ('    def _unwind_long(self, sym: str, qty: int) -> bool:\n',
         '    def _unwind_long(self, sym: str, qty: int, bought: Optional[str] = None) -> bool:\n'
         '        # ── SAME_STRIKE_20270101 ── (DEF-439) the user may have sold this wing in Kite while the short was being tried: where another\n'
         "        # strategy holds the contract too, the app then sold that one's lots.\n"
         '        for look in (1, 2, 3):\n'
         '            n, _, _, room = closed_by_hand("VET_V1", self.executor, sym, False, qty, qty, entry_ts=int(self._clock()) - 300,\n'
         '                                           entry_order_id=bought, sleep=self._sleep)\n'
         '            if n >= qty:\n'
         '                return True\n'
         '            if room != 0:\n'
         '                qty = qty - n if room is None else min(qty - n, room)\n'
         '                break\n'
         '            if look < 3:                       # (bought a moment ago: the positions may not show it yet)\n'
         '                self._sleep(2.0)\n'
         '        else:\n'
         '            self._page(f"VET_V1: wing unwind of {sym} x{qty} NOT confirmed — {NOTHING_LEFT_WHY.split(\'. NOT booked\')[0]}. The app sends no order for it, because that would "\n'
         '                       f"open a new position. Look at Positions in Kite, and sell there only what is still open.")\n'
         '            return False\n'),
        ('        return False\n'
         '\n',
         '        return False\n'
         '\n'
         '    def _count_by_hand(self, st: Dict, key: str, leg: Dict, short: bool, fills: list) -> Optional[int]:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-439) Another strategy holds the contract too: what the user has closed of this leg in Kite is\n'
         '        put to its fills. → how many may be sent now, None = no limit known."""\n'
         '        sym, qty, seen = leg["tradingsymbol"], self._leg_qty(leg), st.setdefault(key + "_ids", [])\n'
         '        n, px, ids, room = closed_by_hand("VET_V1", self.executor, sym, short, qty - sum(f[0] for f in fills), qty, entry_ts=leg.get("entry_ts"),\n'
         '                                          entry_order_id=leg.get("entry_order_id"), own_ids=seen, sleep=self._sleep)\n'
         '        if n:\n'
         '            fills.append((n, px))\n'
         '            seen += ids\n'
         '        return room\n'
         '\n'),
        ('        # the exit; the net position is consulted only when it is ours alone.\n',
         '        # the exit; the net position is consulted only when it is ours alone.\n'
         '        room, _ik = None, f"{(self.pos or {}).get(\'group_id\')}:{key}"      # ── EXIT_ONCE_ALL_20261115 ──\n'),
        ('                return False\n'
         '        if not flat:\n',
         '                return False\n'
         '            # ── SAME_STRIKE_20270101 ── (DEF-439) a shared contract: our own quantity went out also when the user had closed this leg\n'
         "            # in Kite already, and that closed the other strategy's lots or opened a naked position. (An order that an earlier run of\n"
         '            # the app has sent is taken up first, below: what it closed is not by hand.)\n'
         '            if obs is None:\n'
         '                rec = _BT.exit_intents("VET_V1").get(_ik) or {}\n'
         '                if rec.get("run") in (None, getattr(self, "_run_id", None)) or _BT.find_tagged(self.executor, rec.get("tag"))[0] is None:\n'
         '                    room = self._count_by_hand(st, key, leg, short, fills)\n'
         '                if room == 0 and sum(f[0] for f in fills) < qty:\n'
         '                    # (also after a part of ours has filled: one empty answer of Kite booked the whole leg, and the rest stayed open)\n'
         '                    if not _BT.flat_proven(self.executor, sym, "VET_V1", short, not_before_ts=_BT.NO_ORDER_PROVES, clock=self._clock,\n'
         "                                           log=write_audit_log):      # (no order of the list is proof: it may be the other strategy's)\n"
         '                        st["why"] = NOTHING_LEFT_WHY\n'
         '                        return False\n'
         '                    flat = True\n'
         '        if not flat:\n'),
        ('                _ik = f"{(self.pos or {}).get(\'group_id\')}:{key}"      # ── EXIT_ONCE_ALL_20261115 ──\n',
         '                short_of = room is not None and room < left   # ── SAME_STRIKE_20270101 ── never more than Kite still shows\n'
         '                left = room if short_of else left\n'),
        ('                    obs = self._net_qty(sym)\n',
         '                    obs = self._net_qty(sym)\n'
         '                    if obs is None and r.filled:       # ── SAME_STRIKE_20270101 ── (an order of before a restart, next to lots closed by hand)\n'
         '                        self._count_by_hand(st, key, leg, short, fills)\n'),
        ('                        or (obs is None and r.filled)\n',
         '                        or (obs is None and r.filled and (not short_of or sum(f[0] for f in fills) >= qty))\n'),
        ('                    st["why"] = f"exit did not fill ({r.status})"\n',
         '                    st["why"] = ONLY_SO_MANY_WHY.format(left) if short_of and r.filled else f"exit did not fill ({r.status})"      # ── SAME_STRIKE_20270101 ──\n'),
        ('                if stuck == "main":\n',
         '                if str(st.get("why")).startswith(("Kite shows nothing", "Kite showed only")):   # ── SAME_STRIKE_20270101 ── (never "buy it back" when Kite shows none)\n'
         '                    msg = (f"VET_V1 {st[\'reason\']}: exit of {(main if stuck == \'main\' else wing)[\'tradingsymbol\']} NOT CONFIRMED — {st[\'why\']}."\n'
         '                           + (f" Wing {wing[\'tradingsymbol\']} KEPT." if wing and stuck == "main" else "") + " App retries every minute.")\n'
         '                elif stuck == "main":\n'),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('_k("stuck", "error", "{N}: close not confirmed", "{sym} may still be open. The app tries again. Check Orders and Positions in Kite.")\n',
         '_k("stuck", "error", "{N}: close not confirmed", "{sym} may still be open. The app tries again. Check Orders and Positions in Kite.")\n'
         '# ── SAME_STRIKE_20270101 ── (DEF-437, DEF-439) Timberwolf and another strategy hold the same contract, and a part of it was closed in Kite\n'
         '_k("none_left", "error", "{N}: check your position in Kite", "Kite shows nothing of {sym} any more, and the app does not know why. Send no order for it: that could open a new position. The app looks again every minute.")\n'
         '_k("stop_unnamed", "error", "{N}: check your orders in Kite", "The stop of {sym} was triggered, but Kite does not show its order, so the app sent its own. Look at Orders in Kite: if it was bought back twice, sell it again once.",\n'
         '   std=(None, "The app sent an order for {sym}, but an earlier one may have filled too. Look at Orders in Kite: if it was bought back twice, sell it again once."))\n'),
        ('    "stuck": "TMA_EXIT_STUCK VET_EXIT_STUCK TSG_EXIT_STUCK IC_MORNING_STUCK TMA2_KICKER_STUCK SNX_EXIT_STUCK",   # ── SNX_V1_20261228 ── SNX_EXIT_STUCK\n',
         '    "stuck": "VET_EXIT_STUCK TSG_EXIT_STUCK IC_MORNING_STUCK SNX_EXIT_STUCK",   # ── SNX_V1_20261228 ── SNX_EXIT_STUCK\n'),
        ('    "IC_ORPHAN_GTT": "old_stop", "TMA_ORPHAN_GTT": "old_stop", "IC_EXIT_STUCK": "stuck", "SELL_FAIL": "untracked",\n',
         '    "IC_ORPHAN_GTT": "old_stop", "TMA_ORPHAN_GTT": "old_stop", "IC_EXIT_STUCK": "stuck", "TMA_EXIT_STUCK": "stuck", "TMA2_KICKER_STUCK": "stuck", "SELL_FAIL": "untracked",\n'),
        ('    (r"The app closes only the other \\d+", "part_there"),\n',
         '    (r"The app closes only the other \\d+", "part_there"),\n'
         '    (r"(: exit of \\S+|: sale) NOT CONFIRMED —", "none_left"), (r"has fired, but Kite does not show which order it placed", "stop_unnamed"),      # ── SAME_STRIKE_20270101 ──\n'
         '    (r"Kite showed too few ", "mismatch"), (r"NOT FILLED — SHORT IS STILL OPEN|, but the hedge sell of|the sell did NOT fill; the long", "stuck"),      # (they quote the broker too)\n'),
    ],
    'backend/app/event_bus/test_alert_words.py': [
        ('from app.config.strategy_display import STRATEGY_DISPLAY     # noqa: E402\n',
         'from app.config.strategy_display import STRATEGY_DISPLAY     # noqa: E402\n'
         'from app.engine.scalp_common.live_exit import NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY   # noqa: E402\n'),
        ('    ("SNX_SHORT", "SENSEX26D3185000CE: the account is SHORT 200 units of it now, more of it was sold than bought, by the app or in Kite. Look at Positions in Kite and buy them back there.", "short_now"),\n',
         '    ("SNX_SHORT", "SENSEX26D3185000CE: the account is SHORT 200 units of it now, more of it was sold than bought, by the app or in Kite. Look at Positions in Kite and buy them back there.", "short_now"),\n'
         '    # ── SAME_STRIKE_20270101 ── Timberwolf, where another strategy holds the same contract\n'
         '    ("TMA_EXIT_STUCK", f"TMA_V2 EOD: exit of {SYM} NOT CONFIRMED — {NOTHING_LEFT_WHY}. Hedge NIFTY26N1724300PE is being KEPT (not sold). The app looks again every minute.", "none_left"),\n'
         '    ("TMA_EXIT_STUCK", f"TMA_V2 EOD: exit of {SYM} NOT CONFIRMED — {ONLY_SO_MANY_WHY.format(65)}. The app looks again every minute.", "none_left"),\n'
         '    ("TMA2_KICKER_STUCK", f"TMA_V2: weekend kicker {SYM} x65: sale NOT CONFIRMED — {NOTHING_LEFT_WHY}. The app looks again every minute.", "none_left"),\n'
         '    ("TMA_EXIT_STUCK", f"TMA_V2 EOD: buy-back of {SYM} x130 NOT FILLED — SHORT IS STILL OPEN. Hedge NIFTY26N1724300PE is being KEPT (not sold). App retries every minute. Broker: order REJECTED: "\n'
         '                       "margin is short, KILL is closing it", "stuck"),\n'),
        ('          ("gtt_monitor.py", "_page"), ("live_exit.py", "_page"), ("live_exit.py", "_tell"), ("live_exit.py", "_unconfirmed")}      # read at _say, and by closing_texts()\n',
         '          ("recon_core.py", "page"), ("gtt_monitor.py", "_page"), ("live_exit.py", "_page"), ("live_exit.py", "_tell"), ("live_exit.py", "_unconfirmed")}      # read at _say, by closing_texts(), and (recon_core.py: old stop orders of closed trades) at _page of broker_truth.py\n'),
    ],
    'backend/app/execution/broker_truth.py': [
        ('\n'
         '    def holders(self, symbol: str, me: Optional[str] = None, booked: bool = False) -> Optional[Dict[str, int]]:\n',
         '\n'
         '    # ── SAME_STRIKE_20270101 ── (DEF-439) a claim lasts 150 seconds, and for so long settled() could not say whose lots are whose, although the\n'
         '    # trade was bought and booked long ago: an exit in that time sold its whole quantity, also when the user had just closed the line in Kite.\n'
         '    def _arrived(self, sid: str, sym: str, q: int, exp: float) -> bool:\n'
         '        """Is the order behind this claim of `sid` over, all of it bought or sold? Then its own state shows it. The claim is dropped (when the trade\n'
         '        ends, nobody could tell any more). An open row in the trade book says it too, a minute after the claim: some rows are written\n'
         '        before the order has filled, and the book is read every few seconds only. In the middle of its orders (reserved): no."""\n'
         '        if self._reserved.get(sid):\n'
         '            return False\n'
         '        have = int((self._view(sid, True) or {}).get(sym, 0))\n'
         '        if have * q > 0 and abs(have) >= abs(q):\n'
         '            self.unclaim(sid, [sym])\n'
         '            return True\n'
         '        if self._clock() < exp - CLAIM_TTL_S + 60:\n'
         '            return False\n'
         '        have = int((_db_holders().get(sym) or {}).get(sid) or 0)\n'
         '        return have * q > 0 and abs(have) >= abs(q)\n'
         '\n'
         '    def holders(self, symbol: str, me: Optional[str] = None, booked: bool = False) -> Optional[Dict[str, int]]:\n'),
        ('        with self._lock:\n'
         '            sids = set(self._providers) | set(self._reserved) | set(self._claims)   # ── OPEN_GUARD_20261217 ──\n',
         '        with self._lock:\n'
         '            for sid, cl in list(self._claims.items()):        # ── SAME_STRIKE_20270101 ── (DEF-439) those whose trade is in hand now\n'
         '                if str(symbol) in cl:\n'
         '                    self._arrived(sid, str(symbol), *cl[str(symbol)])\n'
         '            sids = set(self._providers) | set(self._reserved) | set(self._claims)   # ── OPEN_GUARD_20261217 ──\n'),
        ('                        continue\n'
         '                    if _same_account(str(me), sid):\n',
         '                        continue\n'
         '                    if sid in (_DB_BOOK.get("old") or ()) and self._providers.get(sid):\n'
         '                        continue                      # ── SAME_STRIKE_20270101 ── (DEF-441) read earlier, not now: its own view knows better\n'
         '                    if _same_account(str(me), sid):\n'),
        ('            for sid in set(self._reserved) | set(self._claims):\n',
         '            for sid in set(self._reserved) | set(self._claims):\n'
         '                q, exp = (self._claims.get(sid) or {}).get(sym, (0, 0.0))\n'),
        ('                        or (self._claims.get(sid) or {}).get(sym, (0, 0.0))[1] > now):\n',
         '                        or (exp > now and not self._arrived(sid, sym, q, exp))):      # ── SAME_STRIKE_20270101 ── (DEF-439)\n'),
        ('                    return f"{sid} {\'is short\' if q < 0 else \'holds\'} {sym} ({q:+d})"\n',
         '                    return f"{sid} {\'is short\' if q < 0 else \'holds\'} {sym} ({q:+d})"\n'
         '            # ── SAME_STRIKE_20270101 ── (DEF-441) a stop order that outlived its trade would close this new position when it fires.\n'
         '            # On either side: the list does not say which way that order goes.\n'
         '            for sid, gid in leftover_stops(sym, me):\n'
         '                return (f"an old stop order of {sid} (GTT {gid}) in {sym} could not be taken off at Zerodha yet, and it would close "\n'
         '                        "this trade when it fires. Delete it in Kite (GTT tab)")\n'),
        ('_DB_TTL_S = 3.0\n',
         '_DB_TTL_S = 3.0\n'
         '# ── SAME_STRIKE_20270101 ── (DEF-441) what the last good read showed of a strategy with open LIVE legs: {strategy: (when, {symbol: signed qty})}.\n'
         '# While its rows cannot be read it still holds them, for _DB_KEEP_S: shorter than the two minutes after which a strategy books a part\n'
         '# it misses as gone (FLAT_MIN_SPAN_S), so that an old read never closes a trade in the book. And nothing is opened while that is so\n'
         '# (_db_unknown), whatever its mode is now, for _DB_SEEN_S: a leg can be carried over a long weekend.\n'
         '_DB_LAST: Dict[str, tuple] = {}\n'
         '_DB_KEEP_S = 100.0\n'
         '_DB_SEEN_S = 4 * 86400.0\n'),
        ('    any failure reads as "nothing known" (the registered views still apply)."""\n'
         '    if not DB_FALLBACK:\n'
         '        return {}\n'
         '    import time as _t\n'
         '    now = _t.time()\n'
         '    if now - float(_DB_BOOK["ts"]) < _DB_TTL_S:\n'
         '        return _DB_BOOK["who"]                        # type: ignore[return-value]\n'
         '    who: Dict[str, Dict[str, int]] = {}\n'
         '    bad: List[str] = []\n'
         '    err = ""\n'
         '    try:\n'
         '        from app.recon import recon_core as _RC\n'
         '        _qty, who, bad = _RC.app_book(_db_sids())\n'
         '    except Exception as e:\n'
         '        who, err = {}, f"{type(e).__name__}: {e}"[:160]\n'
         '    _DB_BOOK["ts"], _DB_BOOK["who"] = now, (who or {})\n',
         '    a failure reads as what the last good read showed (_DB_LAST), then as\n'
         '    "nothing known" (the registered views still apply)."""\n'
         '    if not DB_FALLBACK:\n'
         '        return {}\n'
         '    import time as _t\n'
         '    now = _t.time()\n'
         '    if now - float(_DB_BOOK["ts"]) < _DB_TTL_S:\n'
         '        return _DB_BOOK["who"]                        # type: ignore[return-value]\n'
         '    who: Dict[str, Dict[str, int]] = {}\n'
         '    bad: List[str] = []\n'
         '    err = ""\n'
         '    try:\n'
         '        from app.recon import recon_core as _RC\n'
         '        _qty, who, bad = _RC.app_book(_db_sids())\n'
         '    except Exception as e:\n'
         '        who, err = {}, f"{type(e).__name__}: {e}"[:160]\n'),
        ('    _DB_BOOK["err"] = err\n',
         '    _DB_BOOK["err"] = err\n'
         '    # ── SAME_STRIKE_20270101 ── (DEF-441) an open real leg stays known while it cannot be read\n'
         '    who, old = {s: dict(h) for s, h in (who or {}).items()}, set()\n'
         '    for sid in [x for x in list(_DB_LAST) if not err and x not in _DB_BOOK["bad"]]:      # type: ignore[operator]\n'
         '        _DB_LAST.pop(sid, None)                       # read now: what follows is what it holds\n'
         '    for sid in {x for h in who.values() for x in h}:\n'
         '        _DB_LAST[sid] = (now, {s: h[sid] for s, h in who.items() if sid in h})\n'
         '    for sid, (at, legs) in list(_DB_LAST.items()):\n'
         '        if (err or sid in _DB_BOOK["bad"]) and 0 <= _t.time() - at <= _DB_KEEP_S:        # type: ignore[operator]\n'
         '            old.add(sid)\n'
         '            for s, q in legs.items():\n'
         '                who.setdefault(s, {})[sid] = q\n'
         '    _DB_BOOK["old"] = old\n'
         '    _DB_BOOK["ts"], _DB_BOOK["who"] = now, who\n'),
        ('    """Every strategy this licence can run, on ANY account (was: the\n'
         '    Zerodha-bound ones only); holders() keeps the same-account ones."""\n',
         '    """Every strategy, on ANY account (was: the Zerodha-bound ones only);\n'
         '    holders() keeps the same-account ones. ── SAME_STRIKE_20270101 ── (DEF-441)\n'
         '    Whatever the licence says now: it decides what may START (and can end while\n'
         '    the app runs); who holds a contract is a fact, and the strategy goes on."""\n'),
        ('    return [s for s in F.FLEET_IDS if F._allowed(s)]\n',
         '    return list(F.FLEET_IDS)\n'),
        ('        if m is None or m in _LIVE_MODES:\n',
         '        # ── SAME_STRIKE_20270101 ── (DEF-441) set to PAPER or OFF, it keeps its real position until the exit: one seen at the last\n'
         '        # good read counts as well. One that never had a LIVE leg stops nobody.\n'
         '        if m is None or m in _LIVE_MODES or time.time() - (_DB_LAST.get(sid) or (0.0,))[0] <= _DB_SEEN_S:\n'),
        ('    return out or None\n'
         '\n',
         '    return out or None\n'
         '\n'
         '\n'
         '# ── SAME_STRIKE_20270101 ── (DEF-437, DEF-438)\n'
         'def stop_fired(executor, gtt_id) -> bool:\n'
         '    """cancel_gtt_verified() answers True also for a stop order that has FIRED while it was being taken off. True = the last\n'
         '    look of that call found it triggered: its own order closes the leg, and another one would close somebody else\'s lots."""\n'
         '    try:\n'
         '        return str(executor.gtt_last_state(gtt_id) or "").lower() == "triggered"\n'
         '    except Exception:\n'
         '        return False                                  # (an executor without it: as before)\n'
         '\n'),
        ('            self._items = {}\n',
         '            self._items = {}\n'
         '        self._note()\n'
         '\n'
         '    def _note(self) -> None:\n'
         '        """── SAME_STRIKE_20270101 ── (DEF-441) The same list for leftover_stops(), in memory: also when the disk is full."""\n'
         '        try:\n'
         '            _KILL_NOW[str(self._file())] = (self.sid, {g: str(v.get("symbol")) for g, v in self._items.items() if not v.get("spent")})\n'
         '        except Exception:\n'
         '            pass\n'),
        ('    def _save(self) -> None:\n',
         '    def _save(self) -> None:\n'
         '        self._note()\n'),
        ('            self._last = now\n',
         '            self._last = now\n'
         '            _KILL_TRIED[str(self._file())] = now      # ── SAME_STRIKE_20270101 ── (DEF-441) its owner is at work (retry_left_stops)\n'),
        ('        return len(self._items)\n'
         '_SHARED_LOGGED: Dict[tuple, float] = {}\n',
         '        return len(self._items)\n'
         '\n'
         '\n'
         '# ── SAME_STRIKE_20270101 ── (DEF-441) whose stop orders may still be at the broker although their trade is closed? Such an order closes\n'
         '# the units of whoever holds the contract when it fires. Asked before every opening order, so it reads no file: every list notes its\n'
         '# contents here (GttKillList._note), and the lists of strategies that are not running are read once.\n'
         '_KILL_NOW: Dict[str, tuple] = {}              # {the list\'s file: (strategy, {GTT id: contract})}, without those that have fired ("spent")\n'
         '_KILL_READ: set = set()\n'
         '\n'
         '\n'
         'def leftover_stops(symbol: str, me: Optional[str] = None) -> List[tuple]:\n'
         '    """[(strategy, GTT id)] of the stop orders in `symbol` that could not be taken off yet, of every other strategy on\n'
         '    the account of `me` (me=None: of all). Never raises."""\n'
         '    try:\n'
         '        home, out = _kill_dir(), []\n'
         '        if str(home) not in _KILL_READ:\n'
         '            for f in home.glob("*_gtt_kill.json"):\n'
         '                if str(f) not in _KILL_NOW:\n'
         '                    GttKillList(f.name[:-len("_gtt_kill.json")])\n'
         '            _KILL_READ.add(str(home))\n'
         '        for path, (sid, gtts) in list(_KILL_NOW.items()):\n'
         '            if symbol in gtts.values() and sid != me and Path(path).parent == home and (me is None or _same_account(me, sid)):\n'
         '                out += [(sid, g) for g, sym in gtts.items() if sym == symbol]\n'
         '        return out\n'
         '    except Exception:\n'
         '        return []\n'
         '\n'
         '\n'
         "_KILL_TRIED: Dict[str, float] = {}            # {the list's file: when its strategy last tried}\n"
         'KILL_IDLE_S = 150.0                           # (the slowest of them tries once a minute)\n'
         '\n'
         '\n'
         'def retry_left_stops(executor_of, *, log=None, page=None) -> None:\n'
         '    """── SAME_STRIKE_20270101 ── (DEF-441) Called by the broker check\'s job, never from an order. Each strategy takes its own old stop orders\n'
         '    off. One that is OFF after a restart (or has lost its licence) does not run, so nobody tried: the stop order stayed armed, and its\n'
         '    contract stayed refused to all others, also after the user had deleted it in Kite. A list that nobody has tried for a while is tried\n'
         '    here. page(strategy, text, severity). Never raises."""\n'
         '    import time as _t\n'
         '    try:\n'
         '        for f in _kill_dir().glob("*_gtt_kill.json"):\n'
         '            now, sid = _t.time(), f.name[:-len("_gtt_kill.json")]\n'
         '            at = _KILL_TRIED.setdefault(str(f), now)  # (after a start its strategy comes first)\n'
         '            if now - at < KILL_IDLE_S or f.stat().st_size <= 2:      # ("{}")\n'
         '                continue\n'
         '            left = GttKillList(sid)                   # from the disk: what its strategy has written last\n'
         '            if len(left):\n'
         '                left.retry(executor_of(sid), log=log, page=lambda m, sev="error", sid=sid: page and page(sid, m, sev))\n'
         '                _KILL_TRIED[str(f)] = at              # (that was not its strategy)\n'
         '    except Exception as e:\n'
         '        if log is not None:\n'
         '            log(f"[GTT_KILL] old stop orders of strategies that do not run: {e!r}")\n'
         '\n'
         '\n'
         '_SHARED_LOGGED: Dict[tuple, float] = {}\n'),
        ('\n'
         'def _exit_order_seen(executor, symbol: str, short: bool, not_before_ts=None) -> bool:\n',
         '\n'
         'NO_ORDER_PROVES = 2 ** 40          # ── SAME_STRIKE_20270101 ── as not_before_ts: no order of the list counts as proof (also one without a time)\n'
         '\n'
         '\n'
         'def _exit_order_seen(executor, symbol: str, short: bool, not_before_ts=None) -> bool:\n'
         '    if not_before_ts == NO_ORDER_PROVES:\n'
         '        return False\n'),
    ],
    'backend/app/execution/test_broker_truth_mutkill_exit.py': [
        ('#   TC-EXEC-0399  _db_sids: only the strategies the licence allows\n',
         '#   TC-EXEC-0399  _db_sids: every strategy of the fleet, whatever the licence allows (SAME_STRIKE_20270101, DEF-441)\n'),
        ('        check("TC-EXEC-0399 _db_sids: only the fleet strategies the licence allows, in fleet order",\n'
         '              got == [s for s in F.FLEET_IDS if s in ok] and set(got) == ok, got)\n',
         '        check("TC-EXEC-0399 _db_sids: every strategy of the fleet, in fleet order, whatever the licence allows (an open leg is a fact)",\n'
         '              got == F.FLEET_IDS and got is not F.FLEET_IDS, got)\n'),
    ],
    'backend/app/execution/zerodha_executor.py': [
        ('                    return self._unanswered(e, find, op_name, symbol, host, tag, unclear)\n',
         '                    return self._unanswered(e, find, op_name, symbol, host, tag, unclear)\n'
         '                if unclear:                            # ── SAME_STRIKE_20270101 ── (DEF-442) the relay before had no answer: its order can still come\n'
         '                    self._watch_late(find, op_name, symbol, None)\n'
         '                    e.unclear = True                   # (no sure "no" for a sender that keeps a note of it: Sphinx\'s stop order)\n'),
        ('                self._watch_late(find, op_name, symbol, None)\n'
         '            raise\n',
         '                self._watch_late(find, op_name, symbol, None)\n'
         '                e.unclear = True                       # ── SAME_STRIKE_20270101 ── (DEF-442)\n'
         '            raise\n'),
    ],
    'backend/app/recon/recon_core.py': [
        ('#   app    = every licensed strategy bound to ZERODHA → its OPEN LIVE legs from\n',
         '#   app    = every licensed strategy bound to ZERODHA, and one whose licence ended\n'
         '#            with a LIVE leg open (SAME_STRIKE_20270101) → its OPEN LIVE legs from\n'),
        ('# Never places, modifies or cancels an order; never edits a trade row. The\n',
         '# Never places, modifies or cancels an order; never edits a trade row. (Its JOB\n'
         '# also takes off old stop orders of closed trades that no running strategy takes\n'
         '# off: _left_stops, SAME_STRIKE_20270101.) The\n'),
        ('        pass\n'
         '\n'
         '\n'
         'def zerodha_strategies() -> List[str]:\n',
         '        pass\n'
         '\n'
         '\n'
         'def _on_zerodha() -> List[str]:\n'),
        ('            if F._allowed(sid) and resolve_broker(sid) == "ZERODHA":\n',
         '            if resolve_broker(sid) == "ZERODHA":\n'),
        ('            continue\n'
         '    return out\n'
         '\n',
         '            continue\n'
         '    return out\n'
         '\n'
         '\n'
         'def zerodha_strategies() -> List[str]:\n'
         '    """The strategies this licence can run on Zerodha and, ── SAME_STRIKE_20270101 ── (DEF-441), every other one that holds an open\n'
         '    LIVE leg there now: a licence that ends while the app runs does not close it. Without such a leg it is not in here."""\n'
         '    from app.api import fleet_today_routes as F\n'
         '    from app.execution import broker_truth as BT\n'
         '    sids = _on_zerodha()\n'
         '    if all(map(F._allowed, sids)):\n'
         '        return sids\n'
         '    held = {sid for h in BT._db_holders().values() for sid in h}\n'
         '    return [s for s in sids if F._allowed(s) or s in held]\n'
         '\n'),
        ('            vm, vconfirmed, vresolved = value_pass(conn, pos, sids, skip, ign, now)\n',
         "            # ── SAME_STRIKE_20270101 ── (DEF-441) every strategy's fills of today count, also of one without licence that is flat again:\n"
         "            # in a contract it shared, Zerodha's list of today has them too\n"
         '            vm, vconfirmed, vresolved = value_pass(conn, pos, _on_zerodha(), skip, ign, now)\n'),
        ('\n'
         'def recon_job() -> None:\n',
         '\n'
         'def _goes_on() -> bool:\n'
         '    """── SAME_STRIKE_20270101 ── (DEF-441) Admin licence only (phase 1). But a licence that ends while the app runs (it reads as a standard\n'
         '    one then) does not switch the check off while LIVE legs are open, or while that cannot be read: the strategies go on with them."""\n'
         '    if is_admin():\n'
         '        _STATE["on"] = True\n'
         '        return True\n'
         '    if not _STATE.get("on"):\n'
         '        return False\n'
         '    app, _who, bad = app_book(zerodha_strategies())\n'
         '    return bool(app or bad)\n'
         '\n'
         '\n'
         'def _left_stops() -> None:\n'
         '    """── SAME_STRIKE_20270101 ── (DEF-441) On every licence: the old stop orders of strategies that are OFF since the last start are tried here\n'
         '    (broker_truth.retry_left_stops); they can fire only while the market is open, so in the same window as the check."""\n'
         '    from app.execution import broker_truth as BT\n'
         '    from app.execution.executor_factory import get_executor_for_strategy\n'
         '    now = now_ts()\n'
         '    m = mod_of(now)\n'
         '    if not (WINDOW_FROM <= m < WINDOW_TO) or BURST_FROM <= m < BURST_TO or not trading_day(ist(now).date()):\n'
         '        return\n'
         '\n'
         '    def page(sid: str, msg: str, sev: str) -> None:\n'
         '        from app.event_bus.inapp_events import record_alert\n'
         '        from app.api.telegram_api import notify_critical\n'
         '        record_alert("TMA_ORPHAN_GTT", msg, severity=sev, strategy_id=sid, mode="live")\n'
         '        notify_critical({"message": msg, "severity": sev, "mode": "live"})      # (without a strategy: every channel gets it)\n'
         '    BT.retry_left_stops(get_executor_for_strategy, log=_audit, page=page)\n'
         '\n'
         '\n'
         'def recon_job() -> None:\n'),
        ('    """APScheduler entry, every POLL_S seconds. Admin licence only (phase 1)."""\n',
         '    """APScheduler entry, every POLL_S seconds. The check: admin licence only (phase 1), see _goes_on."""\n'),
        ('        if is_admin():\n',
         '        _left_stops()\n'
         '    except Exception as e:                                     # (the check goes on)\n'
         '        _audit(f"old stop orders not tried: {e!r}")\n'
         '    try:\n'
         '        if _goes_on():\n'),
    ],
    'backend/app/recon/test_stop_audit.py': [
        ('check("TC-SAUD-0038 no strategy on the licence any more: the check has nothing to compare, so a told finding is not \'fixed\'",\n'
         '      not r["ran"] and len(crit()) == 1 and not info() and len(SA.view()["issues"]) == 1, (r, BELL))\n',
         'check("TC-SAUD-0038 the licence ends while the leg is open: its stop is still looked for, and a told finding is not \'fixed\'",      # ── SAME_STRIKE_20270101 ── (DEF-441) WAS: no check at all\n'
         '      r["ran"] and r["ok"] and len(crit()) == 1 and not info() and len(SA.view()["issues"]) == 1, (r, BELL))\n'),
    ],
    'backend/app/trading/recovery.py': [
        ('from app.brokers.zerodha_manager import ZerodhaManager\n',
         'from app.brokers.zerodha_manager import ZerodhaManager\n'
         'from app.execution.broker_truth import LEDGER\n'),
        ('                    trade.buy_price = broker_pos.get("average_price", trade.buy_price)\n'
         '                    trade.qty = abs(broker_pos.get("quantity", trade.qty))\n',
         '                    # ── SAME_STRIKE_20270101 ── (TD-443) Zerodha shows one line per contract for the whole account. Its quantity and its\n'
         "                    # average price are this trade's only when no other strategy holds the contract, and never more than the trade\n"
         '                    # sold or bought itself: the exit would close what is not its own.\n'
         '                    held = abs(int(broker_pos.get("quantity") or 0))\n'
         '                    if held <= int(trade.qty or 0) and not LEDGER.shared(symbol, strategy_id):\n'
         '                        trade.buy_price = broker_pos.get("average_price", trade.buy_price)\n'
         '                        trade.qty = held\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/emc/test_ember_same_strike.py': ('d8aaa631c0018883', False,
    ('c-qx{X>!}xx#)kb0zrN>=+HDtNp_nGyGoYnZkGqSBy~C+J{B${LJ}hqU=yGvm7lA!h`WX?EGv26aAq8EknB{w)V*#I!@(K8dHnOAo-K>Tv-3&zEX_U#^ZW8T&vtkI9GoW?H)%G0mdxjH=W3Fr&(hh&vobBpIGvrRi?~Q;X<U?x$xYgt-v|Hs'
     '*Z&6p`QLxR{{^Rq9|rO1*~!~?gSgx7zG!#a9eFQ0d;N58Z?_Sg9X*9d-aUnz?f?Ai-|fzem(8Hv-QUL_-RFDoV|Vuj{@C5??)(|16dq<lz8I&AAioR-IEP@iEXp9u%iv;~7io}W_d#A>!wr~MQl?k;KNP_<y(*f)<T8L80ZuyLNe7c6xVVPb'
     'vf%taIEVLIVQ>b|@HZ~<aSE>_C4Z_JoX)Q&*&Tdi9K1@Ci#!X8>tvC_#G)d*i$8as74$?*?-#Hq%|Ki!%6xAAo+Vjwl`h~?Bba0`WRTCx35-bJOEO-=`?r4^sD%XQ%ljfYd~-H92_|I^z8VBig4csLu$%23t!-JrOV>#e6!~-vS73ec@;HS('
     'SZ0&5z-3<J^x>25CS`gM+?t<LU&0~I^X1ib85EQ3f;K8kKjR}Xa1)2g@*usNl(ZTA6PL(4XHBicQ=>1y#L|?%Nt4qbgkj-`l4+5{Z8#5{>>|H~Gg!h(@O;nV#l@s7(~Q1(dp()LapR`Y?BIzaEz4;-K7f~buW(tD><U&}=J05d;2ULdn=fvx'
     'DRy~^#Vnal5w^0l2%<!Sn%pxwnWCIbr!)di*H|+`WMv=e72M2!B9vZE7Ab5Vp9DO9515oL#tA^hhqtHAU<xk<(@6n$0q7erMTEuV0`?#)n>58mI!*2ao=qBDr_(uZD!?H8M(~GG4g6GK*b08bnGmkvR^$2O04ah(ArB-C4v&tGfBkr-j)V4D'
     '+#^5&sK{?%BkzkAO%IOfX>tow`sMh;povhBr6ukT{e8a3Zve&#bpuIRwx%mPli569z}8<cVe{3m`(o#Ek<Ws8QeICd=YhEX34ZSEoD4o42Yvbx#qlM8N*p&@ixj~3a~d^TbJ()1EQWid9T=#EW3(n2U{4vfn|OW^jqof8#cabyV@G}(Cf?$S'
     'w_xI}%7(`aJP<hblVHvN{tUbHN74%hd+lxzL_B^vMo1~j9>Vc_3DAJsKT8%jX$gp&!R8crfb(f`kv4b}Hk*=|e{}eMaB>C!_v)+}9Krv+KR$W~|M~T#8NeaFIehybZoYYYatim~oV;zq>HgLXj?aD>z!Pxo?3Z5wH~=IsuG0%RY9hS=*+?(}'
     'Y_6|oGa$EFd;=r~z&cGn!+-46?gZQaZ<c??;j=VZ;J<feOt_P0Q}}njm|VbD03hL!A_d}%5L}eWqNM+nn{JidrB}zV-wt3OJ|3S9PB%C|4|Fh7XxStm0ps+;&l{}Q8hz(Cfamb-QT(^PF!(nA`?Ds@HmB(+3W}8KmPsf-Y%nS2zeFl_UL7C5'
     'gZX{=8U){La<@!xfd~<}6Z-<{v-A4!clZ>6=P>*jj)v{g&TogmpTfl`#HWxbhs_|w37;>^GSBc=XTR6(;2-bazJDJAHt&qn%i!}Qy^R_@0>?#KE*Duao?Mg>E=WFep2BHHK!YdKe%NXEI$ap%$&;H~@m?5)#$EtdSft66>18i?zTegqKM6j*'
     'eRK9ZVs%q8SXd;E*>17qVKb1$GAoD-^U#8!wcv~NWt?T}0uXEwHRuAMF`!-wTS1T?!CoQ5ftllsX=U^evZA8@2Ka5-5NpBzASy*+xex@8K5^E1KY0D~-~_1W)dU$<1hfFRtzmAO_%Qt2n&&)a`m0sk&(8Cy*vaH7ft`eB;i{Nd|9RWpOyYX;'
     'c|Za}LIjasgzcM6vL!M}*qw#i1@EGf2t`EMT4nGT{uZo}#F@T%6E5DQ>AZioSi<y;jp1p1lWh^pM@&+y&-wrwO#<n3EWTb$#%Vu%_3Q7Uy&DyYHoq0pNe^ZWLd%$$HG)~TBv^#ayUFk|5PeGCP_<zo3FDW7K2Q|=SWi)7SXMqyv-o0~OlA?y'
     '6P85}!HjunIc&5b?rJeO96SI*N^;dFMxnL|U^b26>r7swd>GOn@njs1?1%U|%o!d-7HmICGqI-Kkc;6xG*$s<F@$-IV5Wp3S82(MX*U2CqO7t5K?(;RJQXXn4|tjJZv57GFe!`hU}zMQ1_7&s97#aFP-G1hgEYB86t^KL2iU=5>;urx&c_Mv'
     'cP|)5=R*L<BrB2&q{wl3KTpFEfYUJiW0?T3m-nz|!6kelZUz9w=SV}Dr{U^vY3U?F@V<vE$<wG~fK$fXaD>m%R@yA-#cl@#79x8lI0{PL*g+ax=t(o2z`U=-nHEI1&B@YSiP5}k;i6DZ!<oVx$jm3WOn7Pa{MIm1nDx$8UdH&T>f8|E7@J}}'
     'EjXlM2m;Ikcy~-fhTPYj=SqhM^UUj}MjM;^j*HIVbO7u~J(FC)W$VYE`Yd^QPGF}<CS$#jCl|1YyJ3g7@(!oRk{(X)4z?SwTx`BmOteTAbyy@ySy2NS?+%Fetk-|@|I?~1X|qBNYf9}WtEyWhvM3#2$SU7yb}ShX;fYaWjX|@`<Te4EWMveZ'
     '^Oh>Nn!iw}gzgGb08#={sqa&e(Z%8$g31BZl6*x!@OZEDThtf{VIoWJX#=T@Y~iQN*Q5x<zeo<EdksxG6(2{y?F-RIQ^j{J_#{yIHbLE$&>dQ(dSHGBcSul=S}*tYi!Q@puy3Mxq#qJudt_ciL=_;Yt|chyv7iCl_Yw4U5d4QBN%@Ge@HcLx'
     'L{~(!`JKKD;#q;TL|-W<Gki{*1rA83<lKIW>;5Y(9JolQ+oT;Y#F`p<eiok>44!4J2k;KXAjWyh^FtE>K@dsi2n-3ELv}1pDK3#yFY;wJj^J3H1g)1Znn6cTleUNXqI{ux7Q4n7UIuE@<v#T+MUGUx=vuNcbDZbKnF25mCHx|fPLL@h)h9~_'
     '&IkY$cuJ(Vl{C#LG);z5#3!Rykxr*YAo-CNx&_wtV6RYg4$yogri23dKhi}$zE0p3SQoJvKqHtMsXV2PrhJg7zOlX=2*U_%BO$1T;u0f;c?br$g8ga*hhD0MGtMt7#LJd=dqU^p#byYm{LU<F8t0Hqr_pBw`iP~<5RmkA@EZ0@{C;(E{BCd('
     'zj=RnrY;UggpBY<B*Z;LO~L9u<I-S-t<TAH38>wG^MRkBAg!SpK5|e;3c3<RB*=8c3pTo27|NGhf0Xx4sc!(yjp^(g4t_Qz9Z{5mhqth``@HR-?2ZQ;7|sPfwV&7%i&!-A=u%C+Xva|Ukn^d5Ytm6+8WJ23GSGNa2)iAFGu*kS%K|C|cwbH~'
     '%hUjI$!lytT%;uU5pTks#3RP1c3-xI{TT+HrkCYG4UeT=!m%a75#M64M7W26nsiVw`2zz<gcX5BrXrXjX62V;c_-^^VZ$-Oa70jvzyYuc0|T6f$Dalt!v@Pqf=uAE7U&|26OaXOHCU>$i44AjJ1uCvfC`ez1j^8@DKK_COM1RTm(T_kIcx?#'
     'h=V;rp#KZ)<r4w{lyf_PNY8j$#sZ^6leuQ#62QvvG(W(-hoPMT=6;Cv>2-1kJG<?6V_VLJkSdgeZ~!X_nQ*d*c6*&q(b}D*)?~U8eH^x5#gnc@|L35#<IwmWO^1OiUR-;4gG7spUX3^5ZKABKUNgl-h-J{G*Gond25KCvNHcAo(IOsW9Gn~A'
     '%;h2_qcCGb4qz|Q&Ynfs^gwCbL<^*QE5x0uphH7Mnhl^ZWHEs?sKmHaRmlm(QLQ{{DFq+y6iDn=&k$#@IXG9KlBWhh=}_l29H#Pu1pRNuVaNg=)v_AFHw@Xl;f4MxwC`HbPDB`1qb-ZB;2^aQ22O;36cgBv)>Do#=|%ma@QFF>>vQB70n7lp'
     'M3<F|4ITnzRD(XR&)^C0c-XXPI#G1^YsAurpz02!Z$jTSjCwGqNo3Xmwu(B1vKgsTZPJJ~R)`*@?<n&mu%R~a44TAaZ27`!D&*5ynq;<KP~ic#`P4MedNhGGS{X|9xB`^uYo+;(6g7`pRmF%s#0XO;5-wr654TECXP{i=<ThLzWFYPZ3CK|k'
     'Avz_CvK~!pb$~3_0vE6c_LN(0avj7lDM;Kx{7|yHM;Nb)^25gp=oPUwO{Or5;s&=3f5dZir=@6seAi;r9i!{JmQtDU0)I$6p=?q;Kt3D``2(;>!{&}-!!$uM5^rh+%y=2U?0+|&8*gj+SxZ3o5nQtTJRjc&Wxj+53iH@;6X9(+5(fm3q78>6'
     'O`F10g9~D{yTtQSBu}pZeeF3a>9<nq)iOD3CtKucj=(X{-;dr*wA2f7dSGatOmNXEA2vx8rSCIsQ{pM^Qv+=idtHZq`nj6mQ$$ozaMj~B^>~V%HKZqu9rI$d>up`iw{?E+5pb9%iN_iKrE;#qbA<Y`i4_dD7u|oFWaABK8FR_`1|;1Cs2BES'
     'GJmn@%er321vcgcmfCAyt~Vxm-|jkJUu(0evD^5>5}$tsmQnML^OBEc_>4jS1=jI=jp<0+al~@i{8FO~*O+c1?b(6l3HhtM1x|3U;G2eR2%+gV*J``qKHAHUibGCQ<$-aXO+(NE;TDY%K$hRWe}7<*qU9W49Ajt^k+=XRl>)Mj8@(Vj4kAS8'
     '&=w`eSrs=nk<y^4^l!=wzZYAp3USGtkRG;SuNnNfxfG|2l;23OGv%yD$3ax#hz-99p4UZMSp@9D_BLC~mSs_+wqv-3;n$$4tNR#Nswi8Bqc0?mB2G1Jjr|8}LvVi>O2v*yrCk}!uX1EHq$%B^+o-r@;j73EUXxtqjB!FpAdfJIU1&LBTTp(a'
     'boQ=A@d$7g2isAmeGQTxr>Q>PD?Wl{ftwwK<8+#q={S72enIrIOm2kiWQnqus50IHf!f&!O&o5whRfY9@(dYokxKSKo^4$CBFU~&R8D$3D>x|+@PB!P8n=xPR|xQ8GW>OIyfM5d>|+tufobqG00Pu)*z0^=E1CZ2;YP~v3t#7Bb9cN(sZkus'
     '!38q-795~?YaLuxCHFG&GtCTwewpyZ7AV>&9zY{0V>C*`93hLtA>kJXCr++LN4I5&4NOrkg)vRGAkET8s|HoW20+s6GNTBYm4d7l0xM#eDT4MQ$wX8#Xd~l_q`CsB>kYA;dh6{tS=<<kQ73o?(*I+)is9$4iDwG`HaLs_hVBUbc;i86y~0sq'
     'd3W5Ss^Fm;b+ybY^Yr7}dPDNd)zV;7yDTKjaB%Jl$S%5Cf^@L}s)Uru@xyqWB^S8}<0YPh9%hQVyiFATQH+B&JhQY_Cu1G>6fKNvs~X>EP0XCW5jw82^;T`q4YtTV(k8qiz~Z13t)TJA4qDjU8)-qbinpkNx(9myI&D+zA-$M9RK5rp00owU'
     '$UuMyk&Kh`DLV%l$OxL?rRk;eB$Huk3iJ_K2nO;4d^Bw{an%p#_eng!|F*)*RugQox9`B>!(DHJW8O!hg(s7=2oa6$bl4P{vLops`Ss(;;PCa~tM`MjAsid#L~G{$9blQ@*o576?u7k1DC-!;FqJM;170?x>)C!Z>6aGL23ii`N!Z8qks#yY'
     '^*-q6_^erS;{}_i#HBb{EPzap9cC{VgIPqJ-~@|={Tj>2kX2$9?UB^>9sa*rWHv^V6aV3`V^)4asp)^=xZL2VHO*o5!~wrPFcewQCIJrTNDW(Pdf?j(jxzjH1~1aRUygsX7tuPOPO`DkN4`Of|9}4VZy77&7+Y<y^LojAW~drhA@gxNHo0P{'
     'GQ5Cp{CdUF#}Sb3u8_v!*ww}0f*lN5K3I_ELSvxXvC#W2<5_Dkx67C-mDmg95@jA3aNIOJ&kWK6^qWSs)5^_em{;DT)n>0rX#}I-AgCU)J>9YsH67oFNbF$sW5%CkD;txud-j`9MjucW?X$d9ZW~Xq2*&~rM{Gi(WzfDOVW^jO#Bo#pod_t@'
     'yu$NcFSj`T`1knu<TWsi)4|ypU?g*kge8Gy{ZkcA!BMvuhm7!snGugo^PwYQVrnM~2rxqb6VMs$m~16wj09awz~`~-Xd!WtOo|j<`o{oB&>zdRD2rBlcaailELtZ3Q)fW8^CeJR(w2~lk1+(^)s|w#85L<X$stewtB)92SocE8ZbaL}$?8LP'
     'sGQbF#A|bU39!Eg33qMV6!2aH=f;z<z&PRYGptF8X-i@`4V6iZ84pUd?P5Z$<e=z!$CJ^nAQA^{e>_Um)tH63B3pBeTwocT=%JE>EP6%=f}Z$#9I3EXk=0h_xx-VH^oj_=DbpB<gXyUvqk4j>U8s(zDJ;21t<&E>G);pptrIP}t?qu4^+1nJ'
     'H>P(luF-kjcp!?9QJvHF=$L?5amHnUh76G(EG&hTzL6P6PRoJ;(&=TxN<y)ir_HPD?`Rot@ZpGMKxXFZS=|1sJS_l4BTyD+{h8z8a*Sg|qw4ZGYF(3GwNQT5$|JMZWj>wew^8+0t*MNeCJLqi)ID#O=d49;`Iulj;uxjA^<I-B5l9}Ye%qu$'
     'I^vo0mUv7C{yu?LnFH<XAGOYetRR!Djt1mTz3PYOFom0tQi2fN2vb8~oEgjnpDE}4PP^Sg447QSWzmli%;l~H&p^3oqs^}YO2_jyOA7JjBDv_ZlV+Ni{jOz1=abtruI1!j&(d2?&$ALq#5$bpk-n6aWvU8%qb<^4`>pmqi#voeX81l*&?rY`'
     'yZ^G&^31BU|F~JPyycrzr`>5;Qdo6f+xRWKU=*Ic{V)itt9tIlt{k;=3XAF7z!P)48)z?RVE{+8+5^dsb8Uu~RxDRYHxa+eS}3YT63xV<`&O|5mQDfzrN(2xQ_+iO=geq_rs=6u0gV3GVeNClxCnNzl-_C)GVLbQG9U$5j4f{oL4s2EQ0TV2'
     'B`*m$+JefjahrViq@zx+V)ez!6(sL|*Nh?zyok^5WB#baS?wtq_6s>Vw)G2Lw9`=LfYeDJj5Ii+{DEI$ZAqF^(O3NCYl9LeH5;N3;EL&Zg<%6Vsv&%y1c}iDqyJ_6j~u75jqRhF#wnMxa&&kte*G#Y9=@ET_dGgJ#{HpudDPfm(G?|4ii$-='
     'Iwq0J3yHi?nmW#8d>%_*g|-W!Lq)F+s8IfSf+x9V1*00u(^Zy7FK|g+j#Aq#Z);Q09a*zQMDpl@Aw6YB&&W7Oo+UKc!AkAK2JsN4wj4+zr!AW_x&m`fF%|MPYpNoejwCU;lhW=zq&ZM#f{=61b@mvlY3KDOJFS+`qT=)}y;u^{o8>4>d^-Fz'
     'I0-ie9eNCH^G$jfhlpWSee+jS;p+q-B*gLzp~zY$%c&SlNGtq(HWDuGd!9tO7LH4ie35C_0E()H;y~^SJT)Hzg2G2T$$<XfTj}M-a&Zf+TU)^^*)Wq}p3Ko^pmHg>O3}5E`Oc(NffK`ss>}m|zAo1w>r7meZG!SJSr-cw@=~oG(x;bm5vP-|'
     'Nw1*;4uo1Q0{mw^tEN%a++uPW@}6FUh(J?B;2rjMN9;u5V<s*s(g|rz!(A(N5nkCKvS3BfZ$gfCCWjjl(dyxlnM&@?BIOubE?}hgnvMXiDr!3?h418KT!BPnIW^mO<H(94>RUWo_5H$gv9K;VOqNSZ(d6v9Qo_+f8<37GTo$BJtc7FX16^UX'
     'wk`<=R25w}HG^1IVNVp3A;NR1iCkGhwCO_y?fMM8^eW~#z<Df6!}07X5TWUTX}n+UZdM9D$7`WzNdJHk(0h>no`~`a(*(n5JNqh<*BhKz*ji<lODQ1IRzM9&dLz(UYxtx$kD-737ns3SUncOED)C=|DQnL{cRzF#e@|cxr6m!Uz>!V(^-G5K'
     'Wc4^z8bDSu)4?LhEfyVPANl80I3<C}<ezO?k>@=lPYex)6j5($9<$`0V<Jsg3{9;m@}g<GF1cnKRgwdmF3e~Lk}BhN(&wY9t+!zYiBDt}7fU`NV-`BG*mFbnic#<+*mH~)WO}8IRyOJ{UxljE#LqVAwn?Vy>yX&-4n7|15+M4oN%%@&X;r%C'
     '(q_%3WZ^w3q~{cabLrq!o&!s}LQ$=cg|0+hwU`)nEPMfY9UqCc)yA-WFF|R1^5n(<UbZlwU=^QPI>0cCC<GZHIZq0TYaLGt$|%KG#XKy^>YoR?=a(X2ZG$M$6<J~|Q{jRz2a0VAMm8AL5F3Vo1mUQa-eHM96L-*CjDZSQRLz6ON;6nMjIki*'
     'Z+vRjLdka+VhWxnFfkjOfLGC90lPwR-E2+xAPP>>-56$Q?M=-yhS~@cHH;2(?1^tFf`+$@<=d3)s!`=nFAQT$?ZF@zRo>il-mIUt+y~3*!{?$dp?XD`4;X^IkdZ7{l}7VO{{076g5e*m0-zYHuNg)m{3#Ag=VR)N?7)`BA-QKr7ZxIv0G~DX'
     'LRLTW!jOWo78|QbQHW2De~Yn-UubN8oxW_x`mUnqds0C(k&S7npdG?%2Q*?e&FGOcOlXhgVxkIsq40js@hUP}g(O_73WA**lW}}5Nab1?)gi&0zNqtb=~d(<lhPpa+SDbAXOW%9bh8|=Udp_JBOWmBfb;A`tfNcwU5BJ|HX}0#>zp3$G_{we'
     'DU?2$7ugh{Obr<$FKU!^cmTnHfPzpxSw>O1GmP#G_`Iv61}itFc1Pb;-O(aeLz(Ns4~HLrJp>4=&%1Q?L#WtD>m;$_{fmSzy`p|get_`6{NS+_1sNob@H!0VW0ud#3LNldGMN@mhDtuB@7wt-9+pI*d90A$Vyz{!cr7#Ca0AkZ>)n(mJ)C|f'
     'iu%dzpVd(DZ%IV<B@sa~jTq>jiPW9(o(ic<IHH)`iamjaml$--bfYOK0L@vZ>?|;+NY%f<(!Zkmz@${6kR1~Tw?vc`D8b674c#VCe-mlMF?4PY44WL{zBkpELRFYbkljgmYW*jzlB|?%hFucUo+7YAVTL?c{v`ul@!(X(q#<>pE-?|JJe3b2'
     '8efPMNwMd;UWXf@su=p}LJ3TV<+-lNFqaaahk|)TU87`MLRBV3K=(RB07Zw|h5*!;if9+z<Dff#HC<{TzQ^$Y7wOcBO!7uNIL1P=+5sJhk-|e;*I2W>D^tL9%QN`lMJN0){*n|xHB(Wnpg^Zd<`hrk07a9^mH=bD)iMRw0#(*(ge0Uds%DfO'
     'C@t75>~O=33KKwzpk>ieXPYFIQDGOW#Wez05gu*p5Oo&SEfg$42Us_g#r;6*jLSTREq2vGRgoU{P}EUT%#yHwBCVC8q`G7oBKOzT3;pEm5!^g-3leil`N>trqG%zG9{F=k`Y<`v&;k{T>hL1@5mXy9DS(UE;1$^aNr9ftMsIbX$0p&Ps>-Y<'
     'sPkI|1rQ7i|9ff#1t2L8acv==FYE&ys_U7@QlWSgeGY2zwoxg!v&@bTKOVs(fPSu2{LtHuBa^pX=ML6|Uxpu#<Bx;i;<J;(*Mn1<w8V@W6Evk&xxQ*VNphgeWLkn5ZQfykMw}rpRz6PdWwfM-5CR>JWD{yRk!Ns{Gc%yBQslK!$wnkCNyglx'
     'MY+fij9?;Rj1t9RWdN84LsgOpA>0hNCg|=PNAtx4)x97>WrWodl6|Uhj?Xw*jRbA7T(kiQE1&%8$#Q%!LSPyK+tPn7%Xe@}@8MA3z&{*zwJ{7IY9-@w6ux}<<Bu<prLgtV<`Lv?$S*HL?eBnb@nzikm_y_EMd{~2M1WIG%5o85+5FIcIusHS'
     '?yENv5p4|;%Jo#oi+rx;S_jB4+0kW0e-O1hn;;n6=D^qV>Tqe4i^+hjtEU@qUJH=yu0rD`eT5CCgeB67tNEi+T8AT__w>65X!u%oe9yQH>iB_y8R#0+HN2a!i&@$y`(59NPZV{#HBtc$nN3QY_%ua4D>ZWfoKW?-zXjpXB-x+eAtmuegaJs8'
     't*|N`9yV5LpHYSy_knAC$$h8>ei|zl<V+Ojal5BT`Jh`{+k<-R(B?#fFc7`kIH@1K<upXEzMe*Bx26b(DXY#q{!##VOn$gfB@0al+mO#_#NlV@<r1~S@I$hIX%A$yG#uexw+sK6Y4@9GY~B6FN^jnJE<Nw+Wj<eD@Bov#R&w~d8c}>G-Wmd?'
     'mbN<2tE2L~=3P}<k#xVI5t*+tjbs6ARd5?b^Pl>%7;c5;?zLU<k6>A)O39*;b~m6*Weo*<yoF@Dm?&*9VpQ4=0xSVU>KSRW)eJl%)Q*<l3otc_XfPG|!hK7n6;;%aM!XZ9P?D)AX=aGYM72|@eD9Hr02wSR=I}Fx9(Y6Xg!Q9cDR=-!1mjdL'
     'k2WnB>%q006tY#QhG?w(*=}V3Uts{FN={;UX6^ERZZ#QS9Brkfpd5PJVNL9NsjELwRP49vs1ix=<cwu<UU6l6nd2`iQnJ&PfZiXJhvf%8UzzEx)hhWlsMT>$%Vdlgu8X1dxNeFA*EJ3i8$_Bkp#d_?DjHO4-D)+DYpn6xIFP3jyD;dh$_E%t'
     'puQvu;FN}p^n>s%s2DSb{o#JMjV_yr>f}<<TKq+^XG6F~zu+181<#KfBPYdm>%_^m$+doB3P)I%3^J-o(uP;o7gH2fxtt>OM$YucJbVp{1)<BVy&-+1z!f^JF8W41e6qq<{pHFXyO^t?T24-v?dVjm!QbDW#iwV#9=&4~BD~L+3oRXSCfR6Z'
     'B)rddU&mTuDQoMguPvkH>330s%3T%VVHK#-br>tspdc_sYL;j(l)}xmt+A9e>&0At1C!Vff(kd*WlhOIEK8$vAztB^=kf_U*4>IocU4z*p>-&}?z@)t$wf_qM?rRTt5k5S((S`bH`O#s=uk5D%1mvfc7_bv<mAdDwomJt&GosJCMq==-@0V5'
     '|0sx>uRn^F<&qFHkd1-tM>_Z|i(&M)$)u=(<D>HY&o?~VRVTSR+rGKR=(Z;^Bb5z77q65hRox2pW=8{6Ut3zWc&CW8OvgqAs$59UxQhotVp12YBC<h$tOjbqa;~iWF0#8t2t550ghSp<Pct0(yX!|)mF|T7M1`ip#3yW4GVKiWyEQGr%<Q02'
     'Dk93HAp4P_RUy7AMH{&E?&2DS<bL?^&2dO(g{q}ta&-kNKhwDWaDIoGP9PV>%DjMx&}oWX^8QfTEH*Vzs17C1U>r14bQ)qX@#g!tAKqf4ia9K4c~Qb-Pd=cVRqYt<1xNpoA+h4hShZPpd)D=4iHt*5@r3atD`iK42b5*ZVVc;Q2a^uy{5$He'
     'F8{TCSyH=!+<MDJrJ9sedK2!{LR+=)DOU7QYwO!<b)Lq(jIOHV9JL028+<%FRmzd>(1$Ke8En?4EG07+;7id9+Fwl_Y(>e`nv#Z=80Z>)HmulVN?Tcd&C+5yi~b;p_@l|nC^eAq%U-%4kzY*b!JY(jIpACk2skrK?$E<n^TkFjsotyckC-(Y'
     '6jeqF%9J%CUbYY(P3f!^<l3xoWf?@Q20K*hK@_0SU*psYu1(rA;_umVA~P9{iuE*~1LeC_c|o!$jnLHqye+c`<>afP^`sICBZ)Y|nqE3>84jQWJ_g6%ug+s_l{kstvKDc-z4M52glo&A?d_Xk+_;ejfY7XE;D&A-AhmF1mJ)l<)w5+MZnvS^'
     'y6R=oD%^1+H^S5UfDM^6Qm;<CC8sb6#4HIVIwz4_`swiGEPg{hWsTxc8mHGO%S1*syXdxMySCj5m#}ne)z8)x3m?N#He)A>6EKJ7q=715;OiC6fB=iN&ZDcxwR>#T@SEz}ru0HRCmZWJmemHxNV;z<P$=A6XjFA*_S{4>7sVunqIiZ`KErkb'
     'M!$Kk^~SY&(0zUBRQh4k+HIrYysI)}1g&jySdA4)QSFt$b#O5$LsV?1%5q#s4&M<k>gX=!9b9&oW5+p$OIY({-Y4f#cnR*x^15p?#3`8?B|<8+NU&K``^%weTmY<4rhJj1!YH~{I;2YGnFv;jqTvx^hDz7MVgh)De9$9u?24e~1;<X~b)qCg'
     '!%6fun=ebRk7y(a05uRGFDP!Ucrk2L#8W|Ln99IE`|XXY<2%u3KcAh2y}(=?j@%f57zYo0t-+-(;y2pL5ZyR7kDTVuT_2pN+GDhjUSIe@2I={UnDd21jxRHS-49$|#h00p_NM%>wYk4ud%Mb5(y2B63DUv*CD`*&n~Z7<;R8fz5?@_gt27x|'
     'BQ5$0r&MgwO1BaG6x3BK-rsc!kWm>^qXL;(p|~3TS>))2LPJ2)*PG78JpraDZ|>{n9JCou7%+|{!#ZR^3#aZS5TJ=lY7&OZRpl%eBHv(TZ^bqT_irKt5=j~-_eIQ9(jiBd;Q}60RiL<l2ks+W6hgQ`hE&=V(6JaE(N(nReFMA0F!YJzTwNri'
     'sH1Fxp?m1@=&9%@*{5E1?cga80IFw%1dnk$%H*KU*@XyEjHnq?8J+#|E5`nS0Mn*~LSwdujhi~rkS)w=HKQ^d+iiN^&J|D(Mh;oS0tJ21b*54)i4-b$Vi;y=8IG!Ti*V~fNaVV9B_%?!!J5}cu?AGnzKT=?nq)pJ@gJ%1K4nR2RQc3gs=V+`'
     'jLTHLsQakmW!eUTbAs<?gsoU7^gc$Y*3Un!d*QF}f}{P4D34`n9G%&bNBwQNX8f@M)RLVA0hpR7QNUb0IWI&;eWOy3apQjRTlS1M%E(vQwWyAxn@m2kjf`NFek%XtR(#II=cj1Aepqfa!iC7G;Dl~c;xXlw5nh^EbvvwCaGqS;aM;)^UtpCX'
     '?~+{kxUNIamd$bST)ugK8@Fh)JM>Er_hk)rm6?YTOcDe$;-t{wCSKPHsgI|>9G{$R5YM{zLWBW&kMh!t@^B7z<)Lc7nx_v=gdJm4C)!y<yXfpb#B5E8tag?d9%Ll-@V4ogLremv`LDFL0F}HMwk;F9D13o?e$&+47G^cu$lzijsDqd_2<al?'
     '!|>2V$Z9LPaUDt)!t*h!;$p>?LmZQ{8yu!-m|5FeV!+bUCZ7bD)s+NjoZi}$H}#Poh-lr=<ln?n432Aa6#V!$71h@os=NW;ynj}!%=;9pD<U&AceLqg<L2~ups)~2&L!!$x5@-bo@i-jWQ7}Ma+{Q*K3ZL<$L5s9v}kQ_BD2~NuM8PjZPr@l'
     '?f$lD48BO#T*^%BUhaoS#~(huADj(B8DkqeLjnDPN$9KC&)N)n=)a_jkILor;q7Utu`Hh32&PdAh3R-UvBXa;dScT;^RkdPr8ne@BRuv5Q<QExxF8&Lp_mw6!KuL&xfHnclnvE(6h|-MC55hB33udWOMVQgY}eNcMoS^lMrXP3ZTsu4i;mkW'
     'x?w$$@HP9WY2d~Qs7mvSV4oXOv*m;+siv}}nk?Jc&|0RC>tqepN3B{U8&`hdZL+&zFWt6iqTAT6w*H18XWLN}X@qGyt<6`G57LX#c@Q&w^hA|=I=6DwxYFuaq&uZiTrQhFiFdBG+bPQ!M(lMEefHX0v;p>-(S4CymIs$B(TY>?w{~3NFqJ0u'
     '&0VG*8M?+*TIsIkDnDMi`#~|O!YOo_ETrp*Y?(lzs-=HD{@yM8wrsmEAJU*$11?(E*!8NCi~U|(qyI>qEzMtY@!p6Qmk}{WB9CQp;o{>8?hS~i4&4mPXg=FB%x56+q_!O&drwL`x9nZ3Yb01+V3-Y(D=o>BG1ll%BwQ6VA0rY_oBd_ZsGy$p'
     '3c$u;Ia@elMUho1=;m_@=;lh~UqL-3#jIWA0vBb4j$j}R_ag?F8niyNCU-Dv<i}^f{Mr}|clY*tyDvas*+nB^>kW{7RG?ZQc$PVQ21EiZW8|kvREa`1wCuElCr^UsRg$DK>e#B*e%YfU3*L-6A?un+rX2C%s6DXv^l_uU5a1*!K{kyr49qrt'
     'sA)Y|F$~Hy70ZZsIZbZvBX%22GC+$Zdc0yP<&BlH@)_<LhI{AY4>-GY@fp>hd?FW}^|LC`!b5h4BvkG`-<OtF8i^!qSa4XiCI~rb_ytQ)p<rdqD5OTsy@0A2hu5IWsUOq)R{c##gKtjr1f3^E*}{GsShL_Mnz~!<ucNJ}uBOqt#wcT?PkbZ8'
     ')R&)vc6BLq=c!ppeU+|vmSa`?>^_iP9zw4bkyO5io}M1D9$k>wBZ%k%T4t>;A8x!kd28SX%4?$8&ZcNmNxWY>L)-<EOWl|(>a6u{@OymxhDy>8yZWqeLH0&VGe-50rXzwm;3rA%Hvk{lL9N>`3X()sFlw#<t%hCmoG~4F;zNRyaKb~%XjpN-'
     'GqN}=Dz_mBG>iOhGE3@$e$7~m+AyYl6#}7XG}VkSYT2Q*NMu|K)N~G{)T7}FUN}v&BE3U*Ic9v2<A`vG_C~szjK=R=bw&=iV2h1NrBR_U9PlFCIX{T(5?ytW$vZg|H2Y<znc%59rUolVB$O*^Y})}<M3gbaSfbwIr6>$U789&gtQq|M)7ujx'
     'vQ^-LTcw@3ukSS@F|+zw$Ikki%;spXgax#?(MIe1JpR1fI!_ZgyI3^efWvw<U=|3JqW0+-*L;(MzM`w55FGbg0$iC;Jc@Ns6y#zDZ(q81u^1y2N$it&jlg>T&-6m7k*@|V9%Mi>iD2x@6l8UE{SEwz<Y4&OhCN;l>{9*&kD#&|sF%o93c?bl'
     '&C(_qy-5;np+%tJ0(kIaoWocMB3LIIRBfCDtWef05kI-Q=nWOx*3W#`bZthrjC<Uu{6{KvPQNhgii{iIHGLaf522ic{V41>YAF<7<(PQJ#?z|bdX<)<9G;HSl-ZWmHEs$+wJ|heazIBiDwl#RR!4yweX%pC8vhTz_djZ-1X5XktLD9-j_GQb'
     'sBdOpwF*!4Om&Sy-#TDF%)7kqgZxT`y!s*8h^-~SeUlOsL{M}n=L<Ly0#`)NIaHfI*yNBWt`v<~97f1HN)#yC0y<IQ1~Dy66>X2S%?`irn887OrEj>tV3L>q;>t_tR2A99u$tZ`veaex1*h^AXb<ho*Oiv@!d?Jr9AjO|I;JojB=_3{zLV(V'
     'M(O(Ea@|(PCi<oVdut6V)VP=e7SZA-4jMCY_NnCaH!`tU>H7YF_nKgLk!{sjnIk;86b+a`Coq@cbX~F#AOxtxgTZ<kS9&P)hC8w<MNw6HnQdSJ!Z|4m(7XP-o(U+S8dZ7CoIJy7h`vj6$bR5Sj%;sH6!(wv9t6*-nYZc>b>f(OQs5Q@wZ^hV'
     'oWQmT;WloNHfg6uDI2Jlw|DpVw+*i+K-3mYBH<KM>1IsP`N*&!-9CCtB<6f+#86NYMc3+%HWD>@RtbC^+nub7#}AED2(1>7MmCtQm7TWXQao$L+HD7h$|NkZeRB}j1|}mk6m1f#U!T&f!mi&@$oKyj<clJ%4gE?-1m4L5zH0alHXehmPWZJu'
     'dTOtSv;p2G_a?=uC371SBeTfK3c84P&j(ROkA1n4j9C*k?x8E&2Zz@YnWhmoCQ>om?K;Zy+-e~%j-ozKr_wH57J)!2Vss0aQQoqk2~#$=UwtKr<Y27}oDf?zIoaIq%eu|y;a*LN5;rw-_<6Xxnu#zYGiHxgk^?2xbiS#lsFn`wJIFjitT1}b'
     'HP)J2Ymx8!$QN~iUC;O1E79%2eBFzuLhajaxBVP{E7YVj{|N^perX}9Q9c37beq^(ho&zqPc&5wOwq*13a1%{rMvglmhK@oAk9%5uz%+ElJ6VNp`NxWsc07N=2z(8t{*I~tFMBJ;RKRtc*3oMs3dEG={hSoV=D1V0c!X*W}a6(L&M(QXnk(T'
     'YEKZ&8G)eF9wF@jV)|lVU4*TWSG#*{rU8oc(LVKbIr>W~(dcH7H0{81hn}LXPhO!-lxiG;L4lF1EFiD0t>$dM-wZI3Nh@0^Y^?GpWlSuAvRIz$+K(Vt7(e#*ojbAw6y8vOW1b29*rIk@Z5#L16<t=5o$cFZ+j~xyc+7{NbBPiXX5A{Gs;By<'
     'Q2^g0TwwF{xY2PkOH1(eRl*lppQ^i$BwIpDC7p+~LyxBST~xcRSbzoQ57z!Xg4up8#s9HF@!ix45s4)0ga|r$AX3Dtv5i*M41J1rFpLot@EkLBs-XZTpkq!R_c2!veu~`Hs-LU!q3379!k}{ZD}F%AUY0LpCNS>aL13odQS72j2Q;2)N&}!B'
     'n}DNZd_qmwfKm%L*9X5z2KU-@?K({MR&rT88utRR1Vp<Y&|3LR;l*Z=bKU)y-tgLMqlt>@iz30A>aWY#R0WR!7344zJyll3pQ~_lX^PNh2u>s`WY2(<I!JKE?|Omb+oYOTie^>9;Os1My9S2Yu1(X72WP6+%vHHxU1@Ziz}?N0w{R+r2QeUo'
     'A3^n0T=tHvsxBI~vmqaDAi$I4w?RT!Z88`Z){m>HU@8ra?t2r#9+?D23)m<P?7yA@COr<g^qqCdUn?maRXjAw+XF%Z|MRbZ>uRV*{>g!19!1%U>M3$0uB0j6s9>Kay_P<@6)#syB_4^yFbJ(BuFu<k;!0WfE_&FhA;$i&BzmwBMP04sVfk4u'
     '1b|7f>7^*<Vq0?!dR#+qz4;AP+IE}j8><MMOM2%R8?&;ku$Mx*(a5NUQSkuocwAM*Xa}mb1GH~)JDqE7scXAg1^E-l#x9F1t4#o15c`DvZPQnDh)Sm$pd%|ZZpa>(Y9t|!W+bv<4so&7=-U@Bsj2Y2QC*Y0{f56XiDf4@E0f$kpfbr46Gb*C'
     'O5!d{?5S$b@vx@2madV)1X4HSzOrvL;hJ)Xt(PyFL8ls(ElKN({p!7SYp0Se3=gys!%&&hg5h#Lk^yiqFI^t4HZHtd$woEm(g6J9&I$~$+n%&52SC87_rLPVHD22_mQ}QsJjkvpr)Qwhib*;iX|c}~mQl^44GCq}E}5F?V$f-Os|D|w3vL3O'
     '^_TOWEO+~^g`8ygw4+*+Ea&d3wUY?$xvBlA%5>UpNjFcGTpL;lBB&e$6JUac$~d}cJ%?Ycjg{o=y!Rp6R~<mA3zH<$Q?0y9v?ym<#LClUV5PX@r(6tLq{VVtBDV2!?r%zsZ&Y~mPt?k6!}9q}qcZF1@%z{D*>7);2BDSI+#oB}H1b({h%v~$'
     '$yj8d*qj;xsk5RAnc}+AgDhpV1swEMM!ZspC>;1XrM|@mbsPthrIy<0k}%U^E|pV^CDV=rUEj!Lc8#rT?mLy!tV;f>WSSk}DGS)0=VQ@pmC}RZCC;$8O{FQNyq(mRR&pzvn*R=kH{D3I_E|-~-1OjjO&T@=%;(@wTYc$k!{|`Wp6)tBcwIV}'
     'YkRPzR$aporP?bzDU3qE>`YZbcBR<%5c7}JK{hl0c%H6FbR?Dd8k<dLl!_|TfiRL)$`kUcQO9VQYl^}Ou$lA?6aa>7U8SX6M*|~(jd(dK_yn`NxqW0uR+LdVJ(nY2L`@;|TjYgZKvGySF>D&+vdyAgo_=XJx4vEt^E=AwHC(BcXg(Rq_fyd6'
     '`BEE>T8A{ph>B-@(R<Xh$+D3(3p+Zr?v1pS8uRh@G#^!0(ZBEXK0j*xW6+X$7p+v*0xMc4X)->W%u?inAvyQZcQ!_@D4@&kJ%d}jvr1<*n$Nh6WRi!}x_eMLtsRF^*YSn!8mlDRi*ykMgG7*VO_K?aeNyH6quCp4O$k_)Id?X^ZV0ZG_FGhn'
     'N>x(j&J?0pp3l!qj;Bf;(?yDL@X|KwC;v5`({&LR^=3(37jumm;ICS?sU7maO<Y&lhPd)TczX6y{qOMA(d)sR&~G)W$FbddnBFx5cx)bqJFi*%`Mu^`Bm-O|i^T-}Bsfi@?VqrcQEWB-RIrEkjov1pRx$ll9sOQw&w2~CU3T8nz@)i~<gBl*'
     'D)PF&aZa}xsk0jVYT7D)w~X=4J-2JKz*qTBN82<TSQ9M!d~Y2Uw>+do+88X2904YuOsZ?^0C2pkn-Se}>)2uRt?VhA-Ya=g_Zji}E?2uNx65tbBv4g%@Fg}@XQq@LMTuNk(YvCDqTKIULd6f=?6z526qwg0d$Nce=(ZG#(TA)%T4&Uv{W1)`'
     ';9p-wn^N)witV7p8E(^ifQAqGWSIxV{80$I&zC@?h(u9FB%Vbplrm$M{{ce8;KgodO|UMuS4Plcp+biC!GDF-9KC&;69i8%9(DzVk0G_<Z`e{}+PVZ>k=~s30uLt$7=zM$dro!I8vyEf4q83dhHX4p@{Yt12ReocVdGjfw}sU&v*120*GJdj'
     'ZW@y|HdjQ1c!U1-{n4^kUDm4Dph?Uyx@%##A5`L^P&WQy6b4xN3jwAm^BW@8gc=q(<Fv6d<<zJ)=<K;caa~%ryZgdZVa8<NqUn(efy0mqmIx=*`wU^WS4BKYjjGNU62yE~0+?ma@0lHgYfus9HHGgfhkB{-ky{H78JR{-?Ni4YJ&d%1-xx_s'
     '<=?0utvF>}TubZ&(}HA*D$PB0Lq=pES$COXdUns0fARbf=wOX_MUXJ^d*+-BjFgRA+Fs_<X?}aa&86_OnDuQq(rmJ>_gr+RBQD_iG{!$s98AUNg4=hucISlWhk<KkrguB^%ZOn#acwm0b@?N*XZ=gjbe@tIvE7o30K?8mf9CN0;N<MoAMg@W'
     ')6$FU<gq>569WB$(pKX#7k$nuE!1C~wcZb2|2#Oct}<CZYMuW6L0coRb^V<|#Ahwt@;(w(#xPn2%MbLAT4%@ahS<V}B`MNXrYVT@=Kv%q!cNP1ztg5%dq9l1Ecy|$Q=ytSf@jZy=UA7p(+HkWq5-#^StJ+z7PT<R%RagxxFZwHjRZV3TZExF'
     '2NLEu_l&&J!f}KhwXVsYUZ_bp{D9%vF>;%>1i>Zw%Tl&fruWBHW+Ow0w=x?WTsqR=BEK)`e&QkaLxZ9-_2vZUu(5_zV_9`1d@|}EH=f|6YqZ8%S%8cdjo8DlxdZwEvP#rmT0{-!%qu|80p|2mX?R`D2U&q2^9L1yOBy126<R$}f-x6wW(vnG'
     '1!Y|@VPnPrjNIJ(hS96ale>@dsQI++@a-+kpv<;N5#wT>UQE!kST)-&0KAgLy^(f8mU!}jgXmGHtTLjs<@EyBXcT6=CY!C5q>^$D8t?ct6>`*NvYeKd-P7=D3|jAxe<p|5@R#HFuit+B`E)cKoSckAH%1THS|@O_;vxzKSGz(9dGxo#-%lUn'
     '<EGIc;^J;^)$5|`D}Rga4Cwn>HuL31IEw#Me#chSt>jKVp}K0fyWD_TxH$~_{ylSDt96W7i&i*KxcQ6-h~?^e<X9mEmtp^&#0kI4299iHszr}l=Q=gIj97>KN~YlFyij3oryO_LjP^R6j%(aAOboUCW4*q}u9OF5Hr`&}vygFic=Ge$%qZgr'
     'f1SPkFj$%F_;|sfRw(ca2KBVKj`tHixA{L^`Y*@;CJiVwgYQ(T={=0aQ@r6%{XjG$-=Ge*w{->pfVE_j5Bo53r7=fErjTR;hA`>Fa81=n+z%p`M=cCFj2adNX=vWd<@Ss`xAlahQ^SBIX(*G$Ra*Lp1Kq_$YJ)ylW*Z@+7(Pu{cf$!Zm;6(z'
     '#-f6bMo-%Am36DPVK3|QXuRBGW7{KhTx<ue3$$HK6HpUBT~`1Mg@8B~wKn2dQ~-m$o%LagG*qAdZPb=j6E>uAj~`cYBpES-QWox`4g=VPgz#UuVTgOP^D-0?6oNw75Df@IEO`@;({$c22?h*1xtydJD?)2BHqZ8(0o5SKCq>$~l9Iw|My?69'
     'Qlhr5Zi4Gtlc=PbttqqcL6~6}H1GTPVlgSP>KGzg%?sVpMhtqhMpe7q^jXSVT&c)82_q;s$$}-|TUJV;w#Qb98up4hG|PUuDe=iP0d!qVlwioRFWEPWGM!@#&1Xgv5~3&LvE<JOTXvoTWOldL0YLJIZ=7YaP0y;CY01T~5(EV{^~AUlG3PoU'
     'b&CaDVa<06R25qgqZjBiMPw?L+N2x_Y;eq_a;P?0ES4jFlsU!FkVU!7G4NdWVHJImo0U$hO}EEZ)9i55G|T!nt+Ja<vusV%O@3@T5x7k^D5PoFy_>G;(NKgFHxRdbIM?z0ys0wo>%M3KL-;)G^hPN5&0BGdDq2kXxOvye1;7ym)(Y+B|72)y'
     'jKahB?}JZ=r>CJD|IOjs_oqyNF2gU#%;-wvE8Q8q?gd|dXa+yD{+UnIEtv}^XkrJ)GRA2GpiGd`ig_Y2h+_nsI2NX2s~qCu0;As(#TF`+42$b!IhnQ=vl6y6I%}PM_|yzQ&x8YvsWws3*PV`WOOTsKi;Kq2{{weRjlB')),
    'backend/app/engine/ic/test_ic_same_strike.py': ('6c2973af9d96d246', False,
    ('c-rlK>2llHndpB#1;W%VgWWJgQcK%(G*ybN?sm0zX=2alst|~TBt#^@20+UiT~*~F<{9R}@+9|L&W-~vlDcPZ)paE;i3HC2?du<dvt)dg=951q^ZB3B{36TKKV{=T)oE47**LC}SsGV$nO&v5`OVfJxBeLX^FRLq{|k-|-X6wB$DdyRau^T$'
     '!yo#C{y=^g9>03Jv$Nd|>dQ137x|<ps~~(mPRd0U1+T~Hd6rHm-5|?@BBv+nG8xywbyi;nNnXHfWdO4#b$W3#3i2W-$_ac_oCgW4fJY3*)1peN;QBJDX(E0N2fQq%ld2aS!-t;^58lWZW=Wo0z#~aM39`C^8H#x@EAp&{FVE7;3_iz!$~2jZ'
     '8PAh(GJ&CU`~s%_ahj&}lZs~fC9Bh?)nzhICqXhE7mK`pVJxIdr&IWmRrDFH<2bu0;qS1zEXo>pgWup02laIk@G)22UT`=&<2P}YXGL)p!PNLWEvm9NK%c=oU(@m?7$;R4z;#x9mN>pxT98~MSzhr`;h1m}I1W9RCgV%7;~J0iI)TB{yzarg'
     'L2&%?DO~g~Py7A;;Gh5aFZl2CAP8R_{`hof`v<<{X?lUDa-AD%3eK|<?kA(OgL9t2fcV$-Wi}Q|o6mzfxx$C=IL@8fhJBiCdr!^woM&59skr`$oIN<Z2`=eea=MrxEb{3Mj2ppX=%H(X3V0L%98dlXE=ht|28ZrUz5N4E4I3r+s_Nth&Yczt'
     'hw~yx;NWtYwOCwS!rE!BJeVh?fC1bZ+(SB1`_CqmDNUW^LHaGL?HPyLwAmrfcn<e9!3{Ame$CSB5xoUya${c8ILQH70CW+;;k0Mz<V7$qs;th6ymFrbu%6IqBxNeV{RJ(;^ABg9m)STCE(*9FBoer1x?CET?-mane%6(}ne71`-}Z3eY^F*P'
     '74@FZYeGi?96UQ1b~+W?22iEBiv_?g9`QJhf<-<}D}YS^rn6#l6QomscL5300#KqZ3TG|DA+Kd`#ad`f6Jv`LoE^_DM+{Zy7u=*ZqmH$TC-Q4L4|(g7w7KWAO=}t`$le)r<?$N#3lw0Qo&&^Prnx~&0njV4=@Ejpg+l_X<r_>?aHR7xO_>P5'
     'Vm>YMQ4q{;>dPYE4ytjP&Fkt<<sy%(1z=AF#C|i*kj>^u)2f?F{#s|VRQ-N4Pphr-vX})Ez&QLWFdmzv(>md==Sh7z&CcYvAK=feEf}?jU-W>0rDYxVBivVrUxslEFq6h{w+9DbOuwdK7oIHvSE`fk({A_PFAwl#wE^6<prrA|A}J^FIkEyI'
     '2?xRQe}4oZ`ZXB^hdceDH6D!+PqVKn4)bHM=09sZIyAVU9^X(e8_T1EI|7DV-oPalfbfqo9)E_5eSP>C<6V@+Vje5D48y*B`=IgaI+pyLM|=Nn<MH5sbSLo`k4+5zQ~dJH`=i5GQSiq2?fr+tcdg@n1t^No7L^<#0coI)uK~S@ksN&9@ch1|'
     ';|0=nIo?@WT%~1PmkSh{s^Blj4;zm^D9RXQ9{6#CV;=r^|M7^9#Xvt(+OO{>mW@{;d6r|*AABJ&)TfvCzz<m4RNciaDX#$aE{jD;i+lU?y5nvAc<}noQLrDJoNgUO!3X&5$KFx=`epp`Fp|H1I9wl>HCYD^LV{rxycrM?e=~d`MaE2gCq<X7'
     '&ouF8o;bMIKNczBZIWc(Y;S#`F{_(dINaUY1v=SzdD!W0I3@`{lfN&jn&iE+#SLudAP6UELOdPjTL6PCf@izkt&dS~43iF???%C3yMMo3SSN@=KqOA>NwxLsA_F459~|`Px2>(MNqQcPFVpc=h-^KgH=|&Z)=4(q?{vDOEgThOpS%vwJ14hK'
     'imM=a5@hG}Bnuo*-o8FMdUAIf+~OE_o#6Wbo(=x_kN*sAk+<+@-ILMte*YA{hL`yxx>gh^^jI)um!^b=<Ttzq{72B%1Na3-ObZ5<v^Ab4AOoS48y@sNCD-_ySa+w>dCxim(SACc^xGID;|r8fkl98E@c0V+Jt=x5_KbpCDXEND?z@W|4TC_i'
     'M)7Q#RW+(SfH~tD2qjA#s2_=w8>d3+0dz$`0AceSQCG;tN>Zv>auI?Hh@~Zr2722f$DM*~b55c=j0G&>hU8aPrf>yXJgbr$l*wpz)-8B=OQJ)OX+BNH>7)l|M9+$806O~gH!4N(1VvFmg9Pq|KV`jeKX`{a-#x(7IN3a{@9^A6x>jO3pDLjD'
     'HJrp2O^QGo#~E<4I1WLP1gUQRt*gPJTFlcDWEJ%ce5=2N=X<#Ih<}}z#bhyt%iIrc;aYF+j5+f3I;PVSvwWAp|G&F3rn*dU^V2k^Cwi=b>d8PO(a++)GOZV7u2-mMkYlUI&$B$4PM!Dh&I=Tujp<Hc5u;Q4Is8}js<eiEB#UVsb|jp~2<4!#'
     '&E_2dVnAaW3FKwK`7X+Ia`&JbjngSg4Py5f*~HlS1?-z%g$JtMMG8*=ZsRju)S}=V<&%KA7xX{}rmYth5Y7Glpu_0VA@sO7=>TCpE2f=OwK>8(Yg6-Ya!&lNH!tR)@nY9{7QO)K`vN2<7;+z9T@xTfLMedeh;&;JR7!2Os6f31e1u!DXQM^I'
     'X~*+#=8_05w_5JrIA1(91ME;xD~s!j&fPe2{0vV(0*`vGYo0Z&MPe@=E>MTCJduZgN{27bCY^K$q)I$>9I88N?n{pK6j)IM7}c9i_=B~yPuqN)c6icZn5IiRnPlTSG(J1&!;u1?1c2U0g3~>94;NRWPZEHRv8#EM{P@YKIx$V(i1ElnHiqar'
     '0|VEI6`g{IK$^?b6?eAeMe7pjwTvk^kyg^EX`MuI9jd~UoRs#Jh#LU%Isq9*AsCJ+k&H(>1r~kMxR6`t%~1fdL+95;lGj;%1AqQ{NAtm_zd8f<fPv27#Bc?_dN0Y`ByEsRoj!rJtezVF6qFnO>VU-2@hnEtcDbBWeS>HX6Lbych=TfC4sX^s'
     '#?=8QJeKA(VK=j_t%74KmT4k6PH*xLa}LRQzMa6wr@?nYIOz3v@kHPW!jr%J>%VpQMEbqwyIpvp9Pf92K6v-4qeUFDgDSyBSVePfH7(`{U?XiNHI1b8Wr@Z)CT+B#X>ya6k;i%(2n#Z+RJ7YRHY`sQHo1Qs(HM-VBZvQrBcO-rH+?KAQh8&b'
     '2*gu1G>7NCE4T!>`op&`<G&6%8f8d+4aNIC5@kTUyb+@e_-fVDe>v{GIehig;U}PNaF*FDR3om%AV5A@l)z5me$W=2pkOsc^HJf*8E8C1`5>8{O+ZJwm75-^P2VX31b^_A8>~|=v`jBhuq@R|BRzvNDX;~}C)HUXtEi?iT4LjAkza(2So`X>'
     '`243a38?#cafG}C1+*%>MlGB4^1hIJ_)Z#<56n#f$qU&~C=A(bJwdz2RhrI`4gzMK1Lpvq*%f*U8HmCvo9uT$&-?2Tj-)2dX8*Wc0F<Cf??2N0!LvRnYl!drB)4i^;8@!XGqOpBplTsvlfi$QUUV59TrCrIG1EN(N}G`J`R@;hiX^;$*NcH+'
     '0o4cM6r){Ba%&`3bDR|JIKBcIH=bm~A*RJy*!hlb3_tGuy()50yc&n35meZ+>Clp@W;X|!MnQ)-OG%B$$%CLIDFFOwmS4%WkPgV_Ns7~tJ%WRZBtm@R3UQKdn*U^hv4?<$@?;PHBM0k|EvI5D0DkiN<y$gXl#`ggQWycJKY@#yRTrRJlK6W)'
     'QtwN>E>sVRwU7g9pGKV)$t0Gpu$avJ7ivo1mwM`I6tH*!qlHyhf=i6Zz`rWR6F@BZ15jm#vXPgJX#C`-G$sfGUWg<O<vcMcgX+kkVCTKMiqjkh;s=4w<AKR9$;yad62M*cKxH~PBGKyU$KYuY9_x_>`+$wnW6rgGzaQ-Nw;WWyvancivU7oL'
     '_BJHSX=FM8{q5TIB^Cxd687Oy!-W}S6Xk|N$B^)QkgFgmYlTb2bV5*=jm5&Vu>gbDFMmQ?>07Zxb?30o3I~_QyZr_y!5fK!X+4jHiM!m_@F7Us{2Qw`-L9Iq2gDTUQY8MMQ&kuu4p}{+Khy6gbqzEo1|E`uELav_Gn5iwhdt*rJ?E^*dAmSU'
     'V8h49Z`qbhV9}FX<R#fRh$qIED2_Bdw}~L0IvFtFJ5(Cb4T7Q$s6zRLBz5SO6LfNx&WaNF1%50{n2P>=MVmreRcPx>KueRihe*V?*E8;C%Tj95auI5*QimY)OSmh9late~4+r(rC-CGcP@GxuH4TgIs#6zt=sETotk{RX7FN#CJAzJxSZq6<'
     'CpSoYBFD)f2ogU;yW!E00la>9eE9D82*4yw%Fw#LnYcSP8>W-+oJ1-nm--&x4A?IXTwyL0zcyo|;BsHOc%7(?MC|7#@z8QotJ^~kagK-2OoFENGX|jre~5s<^qBmJkB&eP+riJaOnQgTvTMK;_fr(!fdf_X1bI0cDhx)`1tno`ATEQb*9Be>'
     '9Ku1zx}v0q`e%w1QaB_?Bkr;IgCBn}Na+_Mr61WOQ3I=1V@5%k2uj*rN=hS>|5-#elI+kStYYm`WnD4Qwl`js=x<|R5J(5`aCHKYo{E>{D*bQAWlayCbWobeCZIx#_v&nXCEhcPXU6FR7~?aMJ5UWeKrSsCJXW!&LzdSCV3M+O@Zm$prZP%a'
     'VS;lhq9_2ZK&TT==Xx<81t%fsKf(VAjt<|viIkHV<W!;mbx$Q&N;N(#NX^YFG%DfJZ{{g3vS?_(^qEp5PrI7<Sc2>c-sR|Y%duy`yRbPnX2373mEX)rcI3S`XY9%|r?8R+=@s!OnGvd^123NNOK8N6gmql#WY<M`g=VUra})r5iwS6Ce3kNw'
     'YTzt*N8gcy&4!ed8J$54A{HNm0AJW{GM$FkMDXbm`jtm8_moZyNJ9He0un1jfuZ}sI$v@m0>&z^P6?Z4gSawf^UE*r<q?J=VDy7lx8bELv@Xa!8>l~3qSb`#Ew!ZU0&>{^i9C!oa=?ZTag$D`+pFf&48Dy7?I@7i-4?>`gioH1^ws+T=FU9Q'
     '&>}nR5oN-2R>60)3f}lr#G~NPpyu}n13{bUYd#1ZfPb?f5uXbY{-p5)xnglnd(0T5Gh88@1%c`bJWKw1x-(juO*DK5>Fgy6%!NnxIvq0MJ?w}H1^m1P+3HuzS|g4UsH<f;y3^G3<mvY46nCIP>_mjsNT7@pSH&7RODtz8iZMzH5(BLHKgOS!'
     'G(Y6yK!rz|B@#F6zHr&#1qnMO&KP_|`m(ObeocZq=#tNR%snJY#s?$*oF8X@T*r(v<2|E5%%Nou2`h_yUQ{Kua}3K!y;)KC9FQRqAVfwM=};ui7=yt&kpZuK?F5IXO}&N8L;@g<GxBWuEcoX?{!0e53EL>sAEXo)3lJ8NDx$$lM5M87<FRP*'
     '*Fxxt1o=s=kVk6^TE0MP;gKk;TgLAY0`Lok7x)eE&ls@+z!4oC6+6=Cxsx%iVjKmrNrf4GQP~24KR$T#>G0syzr{bk{&e^Xd71CzTsV5Z1dhh?Nb~etEoia!9H#6%U@aicP-*K#_q$HNwC7pT#9Gl5u2+Ji3PmN3nAL&emhxIfj3sXaS4N*I'
     '2P{YuRn3okq+>A)tEMPsQ6OM~QG*sJXpUzfD*SQu2L9;4Ep=Eqm)!oO&!^ORGwkrqB0!*J15P!b)noDP!1FCH4`fgKNFz14qUm+av6eAHszIQX($J()WH81tzwl*{cg+%{L4^ed)$a{Vs`Z84X)dT8bhNXpd96bcS4-ib#-T5xUU0okz9JFv'
     'OL5Ch^R}i%72u3`ctcvmg8wmn;v9jE>^5{CYzp2(qG5t)ksKt#Ed_8#UZ5s`?nE}|@qsS~JO^?PT+n$OD5>Y5jrDuG0!ok+p4i$GECp4EIeGQaIJ?UBTPG!m5U6mc7B`|3>8_e+n$5DB<|;9yHH0-kMIXSRyCERMa}`=EmqX1)5U_0+#Q3Ut'
     'ugqc5yG$k*=2GbtgR<&KabHQBB~v5mhM`FWPVi_J%=0cJXfy%n_`@;)qPH7h?<GONz{UtfBW2a0s11-IJBROI;UsU5-{Oy7UcY(MF^o7XV9*DL42!sfVH?@njr8Y3{#e7Q287;Xj#0Pa?Uxaa_yK<m?@YfvY7~ZUOxAkPjYvqvEuzbg_QXb4'
     '<54=2xB`W<Ok)tX@U;lv(Ze&0oSQ(h6Wqchcdlq#DO?beU+`wgeD2(&uk^*>fM}^hN@>KbBsM9tB}C{E$|WF<qbr&uLE?$<axu4nNfA-J2?Ha<XCIc+R{rFJ5EWRD!2|q*IzRxL5Dpx4udB|fjG#a1l<6$Va+aIm-F_D>GVo249xp%GGkLN^'
     'hA}j>Oce$pK7xkI^tNKGBf|?G2uGAlUSzn1&_N}R6~pTqr-eG74WG;PKlAZn^XZ}exYtUgnAT6G@@e3;yF?LpcO?R&nq0&9V7L_f(T-k|?2=Dn5jk>CfrOQ)27zBHtPJ{Vx){%sG63F?YQZ1FBav~8jARDR-e_SOE76>&UK=CW4fwza@ggIo'
     '1VAd8Vl>}PFi%8Ak`C3At5jNzu~4n0acW4;8qV?02ggzr&T6H><(TF|95%E0h2*Sc?`w-1GI0LOa-8=w9l;RpEw<FC87L1U@|r6NZp3jwB;S4v4zpY)wjcxT!(s_=pM3(9NG~hWHsglVZygYlyOw@YZGnCYv$cWQUK7lWxKAreRHPAEQKA4Z'
     'IyO|p7s@FZ_aN*G;kFRLtAJQdRd;EsJRswy@K4i-FC2NjDV;wSKn;RF@6&;u3{LTg@Hf!K;KOYXz||BW^E*h(QaF($PJl{-%(>v=#YzL@0t-JQq=esn7wj1n53gM-!yL_H+^)7Q17kg30JH1bE}bu0Fn$>6`(Y_e<`i;?d#begmpN3fL#JhW'
     'oFUu<hHZ!>B%xaYz(yiLt}2Akj4)3T5*)9#1Pa3rx*^~|Vf!Du_ku}sg@_kToJCmN1K6`aZ4+q_Mfa5@Urf_EaGmLnmMpy|?Uz9+se}p+cB^O_NevQpVpll|j+{Z4P;?0yXwK1E#zD}@4V@axCI_E;Xs!pSps0w$FRzc|qvL;l`3nXwB{u-%'
     '90|P0t3`<luC#h-p`yMn;%dsFD9Vq3{!5f=uM0|xtb!1A{qKW4jFh9;oweMVWV@9?Lfic&HYb4pHfkyd0S<6wgz!qAp!z@ungGU*@Qy8A<7mW&qdO60#gWr^8fQA(D#D34q#9|M&gWo_4xP7{7{J0pWTtJB8D+Uud6G_>J7|K(Glf-1DL4^Z'
     '=_8T78f{@$;Q+>RH1{}L+;Gw?X9nvr@HRDt5~wWlS3?<&Ak#kCRxJ_`5|!qfUUYrZOybHiu>Z8SBpHeC7<?H8N0f8Z^_e&wGm&j2@(bK6Y<TO#<c7Y3Rtv@wGiKMTEv#$ccy^|AE6$yfWLsMQFt{Y*40A&TB|*W6TM(CTn98JW4D>8v5cAqN'
     'R+y*7-C^7!S4c4EmDlhgpL6Znjt;~j8gq;zBHkHZkw@Hi_6nZM-j_tm^GX?KWgS6Yxx85c#t|!>AY}M_DH86=h&0xrxy04ON@cBF8{+U)uT1}*j%zF4L`J)jbNgn-hj%S9H_EZ*WQacan;nEM$K;@9c;wStpmJx(*#ONNG2j$-XDm)Yx84cL'
     '&$tD}3j~P72n<ap+%lvgFV~qvvLl<Y1BLw^h&b~V8%&Nim#JLh9oaC@dc~A_a6>tND_vR+-aJKe=%)ntNlBF6oGE*Aav<b243@jgRKG5xxwz)#!Hib8PGcV{V~w7-=~sj2S`3K-o6-@7JG&t{#E@?t0lb0T(i2h`c}F8f6J5uqa+P863u3I4'
     'Q>a~8R5&8kGPYQwq_>DnHp8?|T*$&lzcFu=b1o;ctGw=tHzGRVzO!UX)IxkTD<;|bO-zOZ!SD8VBjJQKWGi`7K=~>bQTBGFjg^vdRS6FGFtbIUM@8^;P}<%WI#(VK)BhXL>CC+ZM_6=jVnbxYOB;D`2K5KR5g6W-MhH7r#y9+rMHs<2f!CI^'
     'b;4F25WTr64{*a(%@m^-=+_`6G`J}6zeqvRdA}SeL1m4EYUV`V3_D%g%0~K{J_?SZh<wMRc)Q#elGnd4W^)OpGFl36FcA^p_Xu)bQ(Jp(R@jnGA~FUWr$~pc!(#BU6&`qUvSWBZJ(nqq5d{Sb`@jXsI?9G5Tu5uh26^2^mXipL4<{Ei-vzGi'
     's>j*GG2JnVUuFt1y!heNiOU(X;7ULey6y~TybZnj&sAhnGe)ISp+`c0k%rI~zy46h>}=xMAKpu!Tq&kW!RApSyE!;I_e4cYmkz=d$>`0LHPZF9YQtuQ_&mv`mB?h1iIr0spXg{jIof`|H#3;Aq6B^jKrwVR8NJo#s7h}l*s>D`NdTahOdeNg'
     'H!`dp3ZV$)Ec*>b!jk;p>P<qcTe4?yTP=r333>YT9!8JaF3Qi_`-a7i>AH0^QR~r&U{3G(EVU|W3D_b!>e@Y?Yss+@%6GfAZ(AXw^PtPxKX_UDa4ptuEHliP`&~CN8vVw&d)^zDnWJi=&Ye^GtF5V?oHh_y%F2(A%4L#)Z2t+QIRN3qvMkCF'
     '?@;(qOEeaz6T`s<3zq&h)aO@YTenf)0ftzgq^*goCNWqdwNNa$X^O~bIc$uOqDs&(Br9yw)esF+F4e^QEyzT)hD0;y6K@sbyR%$TcG46b37<UM7}-WerJqMluLsa2whc40*20qOTnFue;>xW$Jxin;hhhK=_t2XAQ4kqD%ps(Ri-Z#diTIfa'
     'GJSRU=J5EC0!_ze3<!x>>S2ySRr$x+1SFz}s1ZC9iSeVB$83USC?Qk$9N@U-Y`C?e=m`Vt0O|$?*zxt~QWCEkIZu)Llji5zBJk<S$J3?7zYM7u>--?Y)T#=X8%>xQ)nz90CO4I3h__(|X$8O(dTg~9(hwTjwo<uGBcgmoaHU6Dp`^~U^dieE'
     'WqoFuAFxhMgPNMh-?dtYiet>Nj$^9T)6q|MTn<DYiwGyO)hWX@>6Hn5))#{oU#ujs*73V!j=`1h9aBT=l+w%YF9HobWlTk3FGI+YWQx*OgkOs{ElP!D()l;?kT255(6*6GoX~Y--XhzJQoWQf`S{c8pME;ToB~p%jwt1eowEa<S9VsE7>l<K'
     '4mT3md*fmTyq6PW5p7@p^{}%nFUDd!si;k;L8<C4w+fK2&<fuat2fMVZPuuvFjdp@9B{Bkx{>CcMrAiN*zmjk=cB<MBc6zk5z$;Ez)CMC39^ZlcagI?SBbmY5BeUXQ>&G!&FA;-@XIk-1DC0rIOD_2vkwA=`}i1YkVdJZ(<EaPLb+((0XyUL'
     'rJkcn7i*S07<#sa<dVsH(33?;0)xE(o^7N;HvY%ovkc9+1YBFosJM~GT9+u;#0E3iQR10f$iT!xX`jJZ2H{$^&CRBx1?vu88U`FQoyds0ryG=ZJ~SBLD_v+ExAlGF2_AeWt34MO*xz<FyL6_L<c126Rx*H9G$_DmFOg!l=|u_YTs9HlXfi7`'
     '(I<`H7kfnR!a5PF-s`}0*NlTxsdx&GO~358sSv8Lkv~w?e|bwUaE)XZc?O=?R1@?3f%QPkZehK5nu^J~8Ih6ilEXL{Db|vZvR*QsKP9DwMkQ6uKxHPSi268q5nL$BEDL4dfv6|NKm4~r(VNZ4-YYEcCa&m*b+5>Cus;O1Pel6*Q4>Jbc%#hR'
     'CvL@`C&`qo0M<iykt?=Xatb~S5{A!~CWGiO=1%n)5S>YAB!6~D!~ONq<NOMrdg>K<<0Op$9UEMJFu+BJS+34>XiK+U5sm49nHN|XnjVkjF6VpC0?&Qx_`5ayI%Xobho?Ciip#SpIf+Ev@cj{dDP}tb0G^Meisbe<*(lBbasMZCa&Ka)GkL%K'
     'm#ZGV`~{DTLy$ijQRPHnzMOhOw1e-1-A4%19`?0zS+QnmR1!ye;2ijhJY8WoVL2ep&GA%D3d;dhzoK3zlXtCLf%URVTF$^s*cCfqv=IJXJRUQKFOsc=3_oAKz>Tyf@QNsLuI|~AU~C6}BS^>`A-WoM17!D9Vejo%JC>G}%hV3{riJS&GonV1'
     'H@v$e>PU%T3^FTnST}#IN<}cA&|f>2M<YyJRr~03tzR=roUuHn=zlv_d=oOPknFRCWS<*I_AuNTX!z&0UDQTER!_j$8({mnC7oa!-r6CeX#vV|@ZR2BBcO8tPAz!$$L<=o)-@Dy6^d`EP!$4Rby+N?(y7rDm)0+cG8}4BWd`3_xw3*<tyk_u'
     'bqLZqc}8NsB_;`~^}s49UT*o^6mQnK_Q6_2jjIq4&L@^PM4-7OGe-uQF^{#C+ITF6k7*QI&l1=M$qz8)47UM+5r%M4Xz54Cex6Y{JNlb!`9r9&Wa1fF7DTqTn`S;{b&qfI5s+h9d|Cl$ZIcgr(jQV?#FklH>1J=Y>z8KsHmAr<erW{`;&BN3'
     'gA*(OxZ6t9cN~Gp8d6@rSt<$3H#EnO0$ZL)0GL2kmd$I{%tdp94os<MMap>y3;&Lf7D?52K`4&78~h2kVrQ6JjQ@VD8{tMUZfAhswphtB7!%0~Us_TXHUc*CL+>xI9OJpF?^U3!H?sG4kG>u5$~ZPpIIRwyT^WYXf*;`pfR{-4L0%zH<wZ-X'
     'As_(yANO`G6cAqiM!xyF$Y63bhYECClYeN^$Il0T9DpQuWs0Sqlp?`p`1V;;Ab_PJ=-qbca_sEu0o(KbCdjd*$j^BuK}3YMXe&j9uIIJpUIWm5a|_K!gmJXt!k+1S_WBic(#ptG1w{xscheNW-(&(90SEB>2*kdX>a3NCxEiV(;bkj>NR80Z'
     'Q6N)uH^hgBsb4<`d5yGL)hD$jXBa60*E|qcCzHpSo$JeDB1YnaNuL(8@K;$vH5LUe)m1Wu+3x>7mnY;jYUUebGv76(HH=lchs5>~4)D0UwojHq#YJy5G?*NsIE*DIenTVHGdbZQ%ieWe<l3C2yB<eP^A?`HVS+MxzbJ?bxmZCG<OvFNq)&Ej'
     '`7WtF>8h)YSN+vR1(uqNJm+Af`AgH3OzS85i-ngnTx)^BD01J_4~g95MS%^ms63KrT_jr0^#kf6nHSeU=B!=*<+um$$FMEzst~3ig|aNJnysj<!lUQYq^A1oz=9f&N+%62nVmN92Bulb`mz|cuY;<lj1z#cQE-vW_kn5|?j1x`>XC%~(8Ap5'
     'd1V#xC(Z*SSWj#yYdw<fmvBvdX*T0qKjbU$L{*92KUwAW!q)Zw1xWDaW6c)P=KB$_^SQFTM2MTKR%AA8N6#>&mQxNMmG&?y1fbFKg-2QqyoD}gAqzkZs!1(-bKL`HSL*<#Jc{>Az6$JbD0IcXM?!5^yBdWxl&I^BD-3q1j?J=amek|RP7C$0'
     ';Y&ArR9H1=y-%Vt%6KL(QQn{soSOOlLK7Ael+26qop^&L3J$dfVf-ENaATBEM><@RpncGi?W|tjZn+N-I|Qn$lE~PpCYdB>Q(Zv^M50-iFKTuV8ik?_OhY)z4Se$y=nxl+M?ywl>P(-@s!y5Ok`z|L*hmRoMKM{KPkCRgGsLL%D&@82R&pVp'
     '$AcjhJnz%OS4t+A$@CoWLU8Jl6kgGow=o!6u_4ZBZvcn8ZE!dUhI{?sI(3BW7NINQq;<VHvRKK@bv=R@4+IYpXdzV5n{BmZOi=Zbp7zQjOF(gNcS8!*Qd`v!<N;eYbRyf5ylBC<yDMEM%gXZ_?NSFV0hgdXQ&aGa#b3dwu9KUl<#u<c_k825'
     'U{mZ=jfsuIWwMo_rX^UC3W<wsaV-1^DRsf~cXmms)t;){%gIf3znR@+NA)~N(%ByR_eRAUII7K5H|#x%=Et~48TLj}Sfz|=5{0<MBjJ%mH4(J)fC^_V$_QTYIyKHjnjI}w$|kPkXsse>_oKbC2PhlXo`xIhtd5UA!@@ihpfTaw*GF9rviCOK'
     '{Pz^*y-Y;=LX7Z6n)V2QgvAT>GI#;aScJ=LBJ8$UlUA*8F&lYEE`kb0yON1s5zQL~L=P^H_gmYj)&d08aaT$}mT>#9TiJ2Cmisgpb?7plPFj^jbt{?P(U5!}<%}OqAXY8kv0(P`-F*V{^*K!nP2sG*s*;|ss-U?(Lu)N&*;4%dGNpcl_Y;YX'
     'V^WP%Eo=6$zflK;?Oo^KsBX2WeV0%807-q6EClg>)F>R!sfxryDE?6twHDo_r<L+%qRd}l3%`m<0Zw3%0Xm-LUYSkHWiAQh1d4zYKE6lB6TbT}O7H_5^I0(g(p)Ssxma~j8R?i=RgcD`!;y}!6`j7Y)z*Va?-F*bT75MSdj&UcDKkU<k(ks<'
     'boYwh*Y^t;U{BWsbK@w(Q70FEmyCii)@Ho0+wEaH>+A5B^yaKc%E@c&ky<Y1b=bAioe2{#gu3L|4bp!pHVNe^8SEB>q%HzOlqGQM@@C|#*}SPEF8wx6=XKCnrXG9_@+<q4aUuJg-nh@R=X0X{J`tqb&rRo9noj^5?2~8P0!1*^0ts}A;~1mE'
     'SQLg~X1d~U%8oc&6c+wAMO@5G5JWtQQ`}+0_Tb=IKQ1Y2NX3qHL#1)nK`Km}E+0F9_yHg+`g*ep6>ON6r&K(tK*H@`rwB$)t3Q!-V9ls{nTx<L<X5=2V}oA!+GTR?u{dFwO>TT>P#e4N5@(zT(){Y{__?kppu0>OVwJ%tOhCa9GfIUjK*;yr'
     '?ZXgr&sA950<8hT9b*_Q!E$g@yawHrk}B9xDC4$W9rW?5Yd1_PglIky*N9vbEwW5xYHfP{;(t`f^JdVpRoxIHhtc}9nGlWv$!PJC5;rnDtK6Yo>M$dvW}G5d92pf5GPEgAq>M{N2piqXTcGfn2#dBrAEpQJ<EoWv9bIL}b0%Gpb0Fd_&~at@'
     '_6fx8l0X2&XbjX$;Io~=^cmq3OLho&{oJV8A>y~ufPAHUU2@A{D{qB4l`wyl>DMg1mKr?VM1GM5p*p1DcK@IM_%HbJyc;|$8)cCLD?HDzpPdMij|j;DY0@;`hs{`}iixels@@C)VEhdq`<v{@gVj!r;22eC(JqD}O;l>;9!)volxQ4vT+HTJ'
     'Yh}t*ZeUbF@K!bGuuvd$Yc(!h$j}fEWP9PM(P$0n=?j{Ks^skBXtI)v=vf0~V*<RT!(SqCi)1|+6dk5Tjy>&#PH)wce_T3(Y>MmRa-9<9H7ZlCDT>yWiD)WhpO8^oI2tukslE`V0G5Kq-MgN2L9KfHHJ#0}(nm`7poz62Lfaj+n4FD9^ju-V'
     'l+D!=XyKxJ^V7kpQ_)RCOatpKPCER4tlL1_Bgq2K&SU$a2T2J*efBYu@w*&eyWckxI{8-RT|OPS^-18|mejqLCr_vnn#T>#V6<ge=x)Sv@1jk$(}Y?de&N)?r|59`jXn`Fmv^@s2l$i@&^-p@1l8&BEc>08@85o)vO`he9_UBUf%e@46{#Uc'
     'bVrqBld#E1%@B`O99012R9J3ALX)4kh-C-wKWPp~*-S7Ty>}%3aN<b#)_l_mGV}Oz7T8aQJnc3zn60dlCtaknGc(TPpo;ya7F~)_aC;}qixpf=6Y!q$c5zPltWEgA8>8<Q`88X`Sm5SAg~eb3V;I7C<2${QDU}xz2W%ef(5$=81B6qv^m=QU'
     '>v?a9=wee;<>>boX_kH1mFP(lOKh@Ve=a%^>WD@+Ao=<dk-f7zXQ|_+Qg=Lw!5u5d-6s+Z{8{de%ybY;f?HUeO8Ixh1w(}NRh6S^2n*?KaAkoODL|VunW8GbPBIL4%1rFUQgOC<p<K!}C!UqHY9yk96-XHEHWJziG#Ys~A2E@lJ%3$GgdbJZ'
     'kKGE~8+yJXUEQwl)_Dg)N%qx<$jdm&NmO`44|5NNQCg0!+~%50m%+o(4-X=lO7m6kSu6vefdn6;NDe}Q(bh>=Z}755fsC}|yOVc@s^&F`Zd}6-pCQfJP6JHxh6ko`%`AwBtET<^S^7TJb^Z%nJbgt5a~1fDwj4X~_lU?6<#CY$LAQ<ijB`e$'
     'Q&^Y8ii5$X=9n9_-v$Dh9w(F{u2be#_wyb7nQ`_KVajxl2g^rTVW^Ny1@?j%$?)8y3veF9e&k*_RjRU)8z+o7fV(ksh}%IJ?}IeKi&Ul*p9AIusDK5xM|U0L+g>%FW_8$k_x{-6q3qr0bddu}=r=*063<f#<PWhCK;Ml7ZNUj<FZik-IUeEG'
     'T5fLGpt&62cZ-X;lR|@$-Jn$);gvvL#?a6#6<Lgu*ys}}Bnzn9>0GpvAgcfl$G&5no4fvrBnSCMMJ2a=ahDAMX`tbH)k55w`$9z*RY!m{nT1G5YeyjlZ=OauIrR{2&&sR<7t|K#$KL1o^~?Cfp|DSg@CHmK|K;$*F`oZ?Q37bE!V3Hl4Db^Q'
     '1=rn`q@1PBwfXzdr4lj&T2o~+mfZGu<HN~xI+Af&^dQH7;kh%&kkv5Kp#~<+7Up{9?h<%RAY4wrmw|*Xyn56y;;b%AW57r&=~gXqK{C_<ms0Lym9DJn@Zk+g9}rvkM>Aqj`W%}P-^NtlXjfC_g_E#j@Nu;me?P>e*C|Nj`;A&lOQY?@x8BeV'
     'f;Jp;>z;A>>rA4yiF?B<;d{GRoG%^*AA)wLxJJ?8_O=y!do5$c2yKAPUV?Jm+6hHqC?#SF{A>?OA@O-6P|*pUZ%b@x2Gnm9A}=B&mxfQY#H2e(8@mPw@!7VXr`6xm40guwo1BwZba81GHmP?l+nSmoqq@t*qi%jhm`)S^DE%f1WF=dnxMT3L'
     '2IZoRbCOn2xA6B*FisNLB8~<RJ7v@v!Br>=eTIU^KCi+sbI1XxLOYJAEuQ}Zzt??1PyMDo`y#kIZNmAX1g%D@5vdHggGL2*T$#|@J>eb8&S^z=gf-hXwU6Hhqhq7UIpHQvuj{`Wo^L!}lr1@0LFS%v3XOxsok-tCTLAM4Tnt5}_O@uuCR7?6'
     'NtEB%B-mZT07We(TnrNa%ln7Z_6DKt?cQyCQ@#K#hsNwQXiSrSKPX7dnQwcI`8=>Q5h4}ag;e}dtt!|k`cJ{}S{~s-&|Gmd$xYHYQej{mqNt+4u#heXXhddMz3QgC$jQGZ(>m4=`yUiWwoX{7n{H(@!48$UnVPv)?V)C>tc@+<VVG96UL{<&'
     'GR=mlVF+v^Rc>hAlK2~yShDM<9C^~zoJtBU(79vRU}7z)2;kVPz+@rr*yYSonV0E#XNw!dawjY8gsivXnW*ARIBZvB6UzS7#89p;Q_@S#F5x8m_{A6-l^eCs-~x>W(F{sqGmD_T;s94%f2LbP;_BUcY3p{&HnR70ou!p!mVU>MgdQkh84OS1'
     'skF$|zP^2YA!L1`h~R?7FFHDLYRwW=zN_fA7q3T@CC^ffOSyMw)&CEJe#9{7M)=`&_a4V7OSQ29;S6+GRkDq8#`uAxx~fzFE=86m`3><w|1r>N9;?RAuo1{jMiFsJPSrUS@r<%_nw#?1Wa7iUYQG5Ak{9j~4&+h=%5-dZ$X&GUYQRP-c|*~&'
     'b2hc71mFEl!@=>?A2TF;Q=a^ra8={sVP8D#2!TVZOLw!*lV|*)6>@M7AYHRp>?)bHZMlzwHfR14kC<1g!~x5oB_)DxJKAWq%CrlZ5k#<H;J2yBR8?|JODd_^>`~eX7;CRN<6=5R`APJEk$;lH!@LKJGOyi@*;5R#VPjY#78{RHbvO?DB@qL#'
     '&Z#&+sHK`i`NC|MG^Je!4<83e#!3Z7+9@(HM9w6Mf`Sr?r(~v;E9-eTNxQ?HhAdp{H1a6$2$WI2sVZQWXPi(sH}c8+b~WiQC>+ZrSpEhA*bi_MPMe7KwqI2!zUXOApCJ5mdxvnav(v+<LJsC8Hba4ft19O^)NQZdTkc5S3vQpR4v$!~PQKCJ'
     'XGvopRpeRHlzCFsdheq~t2lc6_~(OTaS$TYhXNC}Wi-RNS!cZ)akT|$kUdMQ3{y>;eh(@7Ws_4Uv`a{S=v`cgdaPfLANiNRygS~OUEbXj(SWVtbfY;L0XD108zv%oiruc$xWWP+%Q|eg@0Fy)>B1x^1XB`2CG;Jy)3-vr^x&kmHf><gH(L!*'
     '!t?ywCV7T%AY-R;HFGy&xRfNaB;LBEWXophf9v!FIJkGe8}!x9ib-~U6SL#a4D1rnD+00ThuIEL`8m;el&2Y46F6cU`9SHkp=+gMo<pA?6t>P$rca5?IJ1lzUK>Ru*7ejJ`PI3l)k}@|r{e~v7pJX`*lZhU2hVMCJgMCW@S7;91|&Mqs>`%8'
     '{LmT(H}3P(q+Oe~reH=-;SVt)bBvOx$>u3e5t%$p1nSMR%^bjPZI55;n|-OO_?^L6u5nGiPBjXZagnWiqKJw%^>F}Io5bI5G>l}#*BfX};#z41brQ$Sk_+6+#3>L$Hl(UBrWP4%>J#h<JdLCm%@#&L%H-UL<xVv%yr@wT1X!C7yKYx;%VY#c'
     'bZ5KA{>)3#A*?<Zoa=5|;mzVHeX7_>gC8MjAyL?1!oP*Wx3=@FMF{-CDb0=0tcnaV<ZymF0?6KOBTf`GpvnVPFI*Q2TIghoJq2LhBB0y}5uxI|xsl!5#3}<WgJHCy>T$LEn<^n+JsFHn8<rIn#G?D}d^ug)LqeB~G94UCSd)YMe#KY(^k=J;'
     'Qv4p3cZS=~+Cc+8z?&9&e{xZXL!?MKLc?qJe3ha%7Du-2HOuQ*<vZ5Oc5J`1mW=(Cfdh|JLdRQ^cM}cK<RtBv?_?u=u|+dVXpD^HrPjdx`{gp*PBrFkGf>x}Mj17GQA&KVvn$eXEC<G%`w}C8gVUeQ$?A@DPn|(my1CJz#!!V%OAb3lO;V%*'
     'ijQa_uiF7m`ff8jxgkfjc^?v8Ov_}E4tv~P&Kq^C2`@M<uJh2c6*f1rCNuOf!nK%SEECEfko|to_>SiYRV~%;ME0cYAEi7Kx>C56m}@uzmfoKg3x@S8s05@c@#5h^SlU{a>$hmwNqco`W<}J~VsE!e&e{{QGYm{U*D0q5I?YMxK-g-fau6hu'
     '$Uy{G1e*7Pr~hJvrdB$pi?NADrqonbURD;MkV%{v<xDWngfNnc+$tkd>M(XrB!3!G+Lb3QvXn`Y_5)S~x|O_VON=tr%FNy(Mna!v6Gy-#ezO@ZYP=7JAamwCPf65slA=V`BL8V7L2<g)sEt^fD|<>SgX!@ZN}j;`(Ack(tLvPT`4KBj)ynFv'
     'I$YgbH42tD3L`seG8bvO6B%IWO{87Ux-18$YIeT?(N^8F$Rru*+^S}%z6#8@O|4vEQ0MD-i`kIm8RJB7!u4fj83bh31OHc3M6W!)jcrS@A8h37PT6RouDgvkBTE9EpHkI21K2Qv*u=6CM=s?v9U<VULp$gz+A(uQIOF^<g?GE}4KP;$<+@cv'
     'qZuZEQ`nX9QtxC@8vgXp(u}y=cf&<P(H}*xt@gAm2XYU9Q|uOA7#44KQr0YApWzubYp9f>ZpujqzQV%nM0QS2x9)*C7X|txPfQ@iD)BWsVzRHP3!##A|LeQYuiw40**8YnG+eExUVgoeO;tr+PP5)bD?oFUk$_zEC)UKjG;lis+eR)0j_81~'
     'r)npi1{_D{$Ai~oqx$j9!Extw1voz6wG$p50G}`ptU-aEnln<vm^JuCAT1nU$hH(ps7)vPOhOR6QVwmz@;_ALR#%}gDp8Q;rs_oTA%ZaRVyW~*)Iw&WdX;!K86v&;8!qo}iU4S*uxe;TUC7gmMXriItZA`pVIaWW#ExAPk*j)%$GWauKoOU8'
     'f=wAfa$Bl#w66J&)DareY+1$?1rTbn5RtV3ahq=M1Wf`CkOpw_b6xrLpr>+-)%L^<l|^k_U_)fXy5QI)AD|H|Q4v>YP^%4${|{Of?{j=>+x>K!(K3}p&?gn3&b8JU6Aha5tlL8T{mL3+K#R&|WV}0_{+h~~CO*%6Mnm)(V~x5>RMT=wb8c=u'
     '<U)czEluP-NmVUW2j#OIEkDemrtZ)7cKUrq-dXPOpR{N&Z8ph8j}<9zH$cDBl1^OpGDmBxybZ)_^$dj+GXYbw9kre?V*9!yl{;=EF!JcFwpo7#vo%jtGEZckI}bbFXPQIy+YWOe?Urkp7#w(2`D3fi3L|e9Gc9EsUH&|l1buQiBfP)H(G6A|'
     '-IgeCg~{lX7_f$t4pG4q=w-<o+T`#fDvey#Nv9RrK!j27+z&%kw_-65@eH+>zriej<1jJwX-$IAg!&PAYdK<G`zO0S!{oq}SsNYPWJtLKj?$yNODo!gIa&uBZk}{N<XKGXj;i(I{*BgyEt$B*j!UlfgmOB6X4HPEj6_a6af9u!RE}?iwke}T'
     'LJZ$}tr+D=$Fg6*4&2}p!K#`PO{uqv`oJU`*I{XGAK46UmxRmismn58QL@gG+$~j;5u#d)KxH0>Dn2s`PK>Hcc#2$t#<J1`f7loJW~RUG^Zrgv6A2n68G^Z3F2Js~?D*<D2^g`8JsA^oQJ$_fg$@gfsCX0gxHuKleod!eQ{tTn(;7YgN}n$a'
     'snYQw^r5Wa6p8jEm8{}vsQP573x7I34iG=3v$iWy0-JsbxIE~cC*x!Ss4j4$^Vh>;Y8n;=w@0Jk=|?l?OSzSiQ*y-}R(4d$)4v?|-W<OA>F`r;k&mZIHVf5&8>FSFI>Ctu3`;Hwsr>Rm8gO!3jRKZaWN{GOTMu?K6J?8jy>rvv(g~KB<E8<5'
     'fq4<YRDrU(n<&!@1lCgRB2p{hM>z!0IUR)k3T5c&O)L}ps6g2M5l0hzgb${o?iPo!Qb1dLwm64{><@bVVWVBB1&|it5fR2cE9;%4(ijDazOw8hZzfKyFj?TB6aeMMH%5-_WC{dS=10sj5?sv$7Bl8M3U(>@qbkSyqCLy1uBh6cH~+R_pA(s|'
     'V1yY`?1C(8XOMdzTN`#g0W>nA%j)D~M!+cYf=9vSXgZ=ZIPSgMFbT9KYxv{qni9#-ikW^=>8>ZjK$l6YrOkD5$7W>-iYPV{2`ynpB!`i}QNvc)^6Bl#(JY3K0m9a>9I<UiKX=S@e7qvy8jZd}x{aB%)tYOh%6F=Z&^q_v3t?*9jon4t3}sUG'
     'c7$IL0IY&~$ORffPOj~aBElWEa-HjzMfNTt{_<hANJ>i4f{Er!E>=I4{pXg1ITL}HCEvn}lMa!v&Z)L+vJBPxnoJj|pv3T)RVoo<Q+6K*(-V?pDLNY4yE8=v)<AzCs8n3kLD+TaW5L}KlqE5Ugw)+a6C8~zl7b?i>b+$}wx4Lx1edUk{4}Y+'
     'ws`>D6mUj@!8sX8wQN8*ODz((B6Vn0>_Q-Akp#OOA-1Q<__E8G=t%7{i_U7eqG-uTjbnE~71;ufEc%tPlyF99U3Q9T+DC@plH4GXyEQm*7<{Kn#<j;|0w%(6kvokC2b*@ajjnGe==HF>LYmsv3O;i#0EQ9orn{MgGrckJ*0sF<{7$-Kk%*z8'
     'T$T<O-k@>%Lf@8<SY()=RLQVV9Hotlvc%-okqPUG8;_&T>pJhsTT>NEA9iyey|ma3ZFWfa+Jx6y`8pS`ygBeTH4p=o3OjJ6yOi`!7?I^kc_VP}T-aaCF4@$X3*XtJci4P45m}S9D9AmLy1^v5v7AIW3@9*k#x!qxHj9Y4)?LOa69L{Qv*qAf'
     'zu%haLXvB%Nazmraha63T2iE`{Ia5~(R^LF7Fstow}a(Koy^?l&!5|QIM`}W+ND@}z#DmDdV;%_vD+)BdN`P2n{JgYUCS~nT#uCAj2*Gv{AQz`jWmj^8F~xXH{8%ru73URG?Z`PZI`XD4KUs`kk@t5-{yD0EnLT4<QlakNtXn6Xwm)Eg7__<'
     '$em9VccpM`<tD~K1#DbVd>L;RN<@9_cI>q1{Mu5sw@9EmZ&@R-;WJ(7u6HHnCY>hT7|qSGfZR$MfP@QFL=ubSMR{blbzFy2a2Z}t)m^r}5Z#ReHo_>=3o!~*mMDfM{^j+XH}SjopONhIAD<2nUg^J%KfOMDWyaP38YFdHhJQJZXq>K95@K28'
     'jWmX`G%w9PUa8)V#)5|oe{;P65WjHBS)rxTvN<}1t&$9G_Y-3NEIlksAcY_tPtm6U9{_-Kx}LzpsSJ5ASAr&cT*8_m%Wse0T9q}7Eg5}G*K1nr2Ti6kX!E%O@u-&};Ud`ujmMOZ);6|LF}OK|W#VDJAz-*%<Z+RcDN$P9sZkTwbpLyC=Gfnl'
     '1s#C5P(EaHAQ5AL!SQr4k$px0^4`Ee>D<mjd4esaE|6QJ2ka);)w4>Zpf_P=`J$*cLc~zKwX@sff;YI(5jq5B=rWQtk2JFjB<9$mh|41o8gY~WGBoRX9TY-BBg!*ux<x6i3PL34BN4*{7pBk;fr?zE)0p9(qT*Gu1l-oAm%Y5Wj#0veU#ah>'
     'c=Yf`VnXS+biAm6_rQF>S4z0Y3o7N{beWh?X`k1JG#tkGbbDpW%^fa_MY%s1L?R>}?~ONxzs<67S;#*{KQo}jG}P;thjbMLQ!wStJgs_18P@ZDhx}xYqvIkcNuAKL_obDTSzK1}S9HMYI}Q%XD(}ZQTw|oJT38Pl@^l(c>v?6ij*~ri6ocR3'
     'Fkzg~nk<rkWAx#Ou|>Y==^RI<U>$!%ASX~n`+Bg8woRkd1?qiN`&gr^k8fFz3VSc^9uX#@%l@7NP||6ggkqBYs@n)DK|CR6bMU_aE2!~r(-Whh&{+$Hc7#hN>#11Ju-l9}<z>Uz*ft=KVI|&x7eF-NFPw;fhJ*qoT4E@e_SltSp!_GE^ZVnU'
     '4?i7w!ej;Ys)DC{{K9ma18Fwy%RG2Q&8@~ML>q#SLhvoOs^ZobFBW0UFzRz05NTnDZ(oYfsGvB0bo}-}#JcihM%y?PC$O9h2V^K|SS%Owt(gwI{kaGDWq&3vb}}-`pRO5UE7`a!&Zs9udq3tvQ~`^G2Io=>aix5xg?po?ZtYfY27J%~FidMq'
     'e_!6)nQYSHS)$DxR!$-2mm&wKm`>cRIL+?%`u(NRu-hCBJCc<@l$=J~j0=fK8P9A7ViX(z#>A#&#al!<FBR8L9Oi}I6mO_9HZ&p|4Ehj(&RgY9#ITv*SRDspI(Q3ghmqNINGXmp{Pnt+ih>AS8VJ;8v6+tQ=7>@U!qRE*U9hc_&fHK#nTa;s'
     '0e%yzLW2~j0WhMZQmb*nN|5uI4VK@asW9*K`<n%8UsJ(KVU|*NeNER&(uB}k2G4hwfy|BsnO?7lqPf{qmMv~lk3t}+RKqPU0Oh&o$aB%sm?naV$O0$Z)izYBRX1h`p~<+$wyh+?x9Ckm_aY+-yCL?u*_FsZbOzCl)GTX(jx4s+10=!Z>m*v>'
     'DC_zQP3kU2Jf6&b0F?pb84O9^Ro|6N3`88A%@*%(rkeecD*!1Islax!S(9~V87%A?u+Xq;Q=k(YK-uR`l|Nq)wa|s2fwxU6Zh0ndE<>|So?2kR25y9mP9%zY=FWa~9eX-3u7A<ewZzM>3zJ(nD0^4xC63Y|LMV;8vrVKId`Wt4Ih00eRWU$#'
     'cAlk18=(svm7=uwcSc6|XoEUDm(&4Owf2$OW5SJl^~>A+zSM)%IL)ZTz2M)|vY1>ZPOEN#*LYY7hFFv}bB-hrP+A`~uTSy?ENjYj7Eyu;b?y_h7zP<YdErBmv|o^pM9>Y%rPu^XL&1`+i}I?nD1@XAiZakSxa5L9{4=&sbpyW~Y!_7En*1-m'
     'M@ZHIxiF5=+7QQNWRBxmlI3yS(P=^F+}@)$>}>$@q7^8|sn#)@we@eZLKDR)2s0^uTVEG(HO1b3_!qf^;bD<qf=Ws`i$u@fnCOC<Z&s8!wc)6-F?NnWlPVS*&J|B#c^vH*iO!|?^ZK%wrtvf*l#Su!%!gW9Z_CA$k=+8-Gh?GmRn+KT5SjIE'
     'qedmo$XDYkYSzPu+$^rh9~csO#8^Yrgo#1tIPZw2nz!e9Pr|~TS;4?mzz8UE!+a|mav#!<jN9F(PWal4`r?3uJWg?&wrVCn?a^{T?jMJ?>Vml%N0P0acdTWy^=T5^rhh2qngOKgmF7nOcYcdxm%i=Z(Nl-7M!_w8U~aj(si>k`DBR>c0K9+j'
     '=1uVO{kvE1KLtkzZx507y#D1dc=_|;%U_Oy4+lp_Xw%#Jzx>vXb^')),
    'backend/app/engine/test_same_strike_exits.py': ('186deafa0594c7a4', False,
    ('c-rNC*>c<1wdlLP0%1Q0jA4d@C|T@gQXb@PpSCTRq_myVQ6V4+N{mQ=20+O=x~j_4{eWBN8_tL2OYR!>h=G&j+@!9n+a^I^WAC-sJnbKxK`^`yqtPFN`TP%IbUBH_KV)H=`Dri<{WMD^*P$PNn`CKYez)_(&JWH%{`>FnpL6>1!;yb_cJl7m'
     'Bfs5jA2eIdmi*0qbM*H4Ugw49@Q1^?b9Ng$Fj|m>my<AcuHxy)$*w{NU*inp2!0x7P8`91q4Vn`3!Pv%j2BVXaL(X1oPiUMomWX1T!)G094}yMBlrX}`YoK^gqi1@O)is3D*tubo^v`3qsh<-q7i&dCIfiYG*03DupTGAjhtzWAEN19&xzs;'
     'W(2?DdvIzo{FTT_-+4|jO=IWwDvapYMG8M&1u2g>f@!2NEM*e$><4%7BfK_Fc$s39U4Ctv#dG*+B!(DIl5oTeJvn;$-kAkaa2Y14GYGFH5d#VqJ{6CQgJCcV5m*7e?0I?>%)=2}zYbv@0&qW;EW(-a(g$&TO;Euv2!n=mbQ30b&M<)WPvO_p'
     '2{I?7Yy8qQi~z(zMx%;X$ghAu9t|hH<M0ibiQ}BTehxVD>+@!FulbL^|4*~o?KpB1d-Qe<3K#;=VX9z<-;*#)?)XER1xc10w7W-x?l&EU5V<?{TXe@k+YxBe1L(pgO~Xsixt&CpJaL>geuGT}#6+5Kf^i1R4gji?DF7FipWNjJKj_flFS?Gz'
     'IUGx(pX2iQ=~bL${K6=PO&cuk>bZel?9)Jp0GtBK_Gof|A}Ij3Foi>gz~P}ow?&KD0A>vs3@{!6E&TfK{d<p>2SA1kw^y)9!yrO*9}rrN>>=B{Q|&#NOa@d-#E*Eb$aOY}7Fme9f@I9EGjI)d0fEXiJDyAtdhqxhwoklX(GP$r6PzHjXVGbP'
     'aTc9cy9{3x(I_M)#6cuMqM63G^p1Hl84CCTdvh`v1@Rx|JEjNIa5_x|b)`An>a-7N0-Zf$0%}lTSu+^RK$PO#ek9=I(u3#@-UVE4grJh3$q*C(fklKcybW+`PZm+naprfxh@y^@0s_pl^bg4*^3w%SIx^wSIQC>VN9;om8-B~ClYzW)6$bOK'
     '^2;QapVF^Wcuz-ty-VfCES$|@H$(OP3ULQ8TwS=Ehw08ZiD%9TxJ@=ecE~@;?|_N$_b8lZ0e}22VE6pUJjkwKdh&@+@O5VgUf;kU8j}dnC3Bk|vN9KcbbTLZ<NNgnY+ekc?bhMm1n4w9Z(r2wTRsdA>J<Z21*`Kf7eO-e$I~zbwwF3Doi+db'
     '07U;a=s8Dw&9*f#4dqWKHzAJq*4gw=<-l2b>EE=~$iF;lVA>nNw8ltnO*#ywbN{B}C*eHCH=J}lzIfBs*ShNu+`y^&Nqn2iSHzJ|BI=PdZp?rc2iYW!)W|?e5wdld;m1b|%w!@5y@ZVf3X2{KW2WZDAi2i>ef}z6@+!GL;tP)+nBYB(6Laj>'
     '`1KJ3%b{?5p}!!MUp)>KaiY);KAHm`KYC#NzX*!sWbhuYy$SBN8<?pB#KR0ky%>{TLOdTP{{G8j2EOSO$j|`Fht9SG-*l~Ufs)N(yIai|7?B(ld6F^U+3BM;FE=nSJ8SIr)&qlni2vud@3$~JLALgY8Owp?JoU&Q#FdQ){uT}w$l5gF#h|13'
     'S+dBki1N-n)~kI`^*~oan)$fNzzvip*AtLbp#1pP2EUtt$OMVL;f!I>sp7-4Ah`y3T*ZroruN~NjoIeTyVEnLuha-vsTM9PsA<2`X@WR^`|{oUQ_p#I^dA5D<@o&@c<TJZ6aVjg0c-N?m!lK7TKo9!?b%=2`)}HZ?QXZ(e0@~&?2FB2^V3mn'
     '$pk?~yaWAi4jLd@XzfGiO*jluE8l^)fA*Yrul?6Y@UFLwQ~x*EqqmLE{^>6-PmbPrbd7&s4GA`9z@Q}i!XpJ#n;&qUtq=8;Zri~(w>nMdDgOMRwfUTxiFQG{^K~%+WvTDHY|y8j(@!rye>`I7@4Wxg@Y8t!#&F-62D8BkEUgGEBv4{|j<~Y{'
     'XakzAJB~mp+ZlypXLuD3uU)*!L!B0E#8H@mf!43p>b)JD6sYG>=8kLU_q(V->^hS%-RXo=Fl~1~ygNPJeYkM$ag2wW^UQ&JoqzoOznyzj4tcctdGD~<ynvtKVZKD5MVm>F1+T2rE8!;j3(o=n5Z1{B;LC6c!)cJF&g*GByyiP=wHjLeq$>+6'
     'N*ezS&@ofc5$Db<z7cjy#MbJqupH)7u;W59yUFQrMXyU6Fe;6X5cB;>1T^fsVC;-R>8|(C>=`!zW9VOa#T++jJdK0Q&FY@hY&3U_$3YxS#pCcS803p25<}2kH1|GC5?~Oc>DpHh>0xLgVhU+pL#cEsd=a*W=akm1-}PmC6l741Yy#+^A&pRR'
     'Up7vHTl`d4Fh54Vn1UIcBzNq=_%^%>qRSBI1lQAWl0aIHZ13?NAeM*D-xev_&STUX*tw&;IcU%Vw~WxlY_JX9<L$Z)kk4I*Bify+?U{e0EwWc8OnLf@TP{B06vf9V28c()a4NndcNQN<z-YzC8O%;|zK_5&f#U>#%ARxoATQiM=$9|%VFHGc'
     'n&bRi4(3C|WEhh$8jz>tSK1e`sm8LS@YW}giG}|j48q_4{@PgjRWL%<5Jq%IgKjqVJWKBMz4%9Brku2XgB)AkKAuE?pSkB@JDnJ<b>nsCFp1uUeINdb8)=xqI)cSCb88ZLd_<iz3ubeW8pwq-6x=%6m2&ljrA$ye=IiJ9`t!N|thO9^%>2B0'
     ';r!G$VVmXVrtSxvL5y|hb?f)}dF#Th7dBW@jhr9jl7E?H{!N%n#*=U)w&`*LEEk<}6A-U^#`Ix+3MuV5%?)&w#LcLS2v?jwK-QmsW7xqA(sSg?@ZS2xc`d!04dQ7Hu-90ae6=Ei5||(r$d}V+WTUkxzO9wv5D~>r1!9!}2dAgOhvr}mjM$&Y'
     '>4dCLKt#~OKu5`Kx+ZTaDQfDOnqFbNAhswbuw?jp5uNZ^_<VlR+d!_n$Uu7R9nYkUSFdwMF$p}-C~i@AyF{P;9|Uu}3$r}V)xIu*D4S$=wF~E2Uvns2i3>l2)_{H_y}8YL9{7kVxY4*8;9~TZgfL!s=A4fvLl9o(IDO!l^1c19fG|lsS`4#('
     '4K#pSo#2CaC@KTy*Z@v7OWpcKZYzlutg&@`W366=ImTc)Y(YHV07p>Zl)Og*$-wwNBRRv$oQL(s;%t0iW7#6rRA29{gE#on9!Xsgq|-@CF&ix&)12ekA=`lb*5S8IupQ8H9=R|%d7CORq#!kryBTPjC~f;J^s;YJzjg`+Ld^iY(9PIU&0(FM'
     'BSJ<%67z2jn3$0JLU%(mM=D?V=Ni>Ff${Ti=kVSOdtb#xxM%(i$rK;ZWIq|nhfR5jlZOe@3amkX@3^f-vx|^|-w8&q{`?mKqh{l<i;7e-?ALyI`SDGyUNsYI4q^vjDnbJ%P2as1Km@`{C!>Dt=)-IOw^mJSSTCb8lK|+AAO$2WV}3mqgOV`@'
     '6<iXoeTpVYs7}L6RATPo?LFr!>nhicD9qIC@e6SlnqadI?BOfjhL)csA+|VrG#mrs)mh{H(VL%-PJq@f0do=3DD3d5^XIJ#zDs}u9~1CEEC(G$ul#j9orc4#Jkp`oLDncp@i0gP*G7&siz!s%z6YE16_}+4Ho{LZvmxMsA56m}(`M5!9))24'
     'c+M=nq<=xz>4_JJ<+^we-B6d7)Bsi)x!1;y0TJE;1>bRC5x>X~teo`A26@3<1+gSVX$>#Ye9eZXSfGcO{C6MEjy|59+85uxe|hGg9vywumybU-d>$EK;-eQL#mlsR>LzI-njnPn_#OV6cPF0l_4WJX*S`Y9$oDS;8I9TX2tT{?Bpgq^^?|J>'
     '*FG3^9v~6vS8`DQ%`5-a@$s*X#T+9UZkG02Ve17(v*JFg&VyjoN1ZxM60}6=IY7Z61JwohvgV(`<ZDQ;8K{ERq$L8G_;oFbZIL0VMa_Pb2#(lQ-7*~oW0f&3j6Pwgw&$F?K>W`Ca*(ZgirlnNtY64&6)!z^W0J*D3ipAW_c5S@;y5l5(XlDj'
     '>soofmYQ?a>|I!T07`Gr;F2L|0mzzOe)?47DBRtQke*p_@ntBF2^vU1E|OKh7EDoo+)0KbS1_ZA3<1+|L?QuvFWbwJGm|3??tBynK8?uU1Yo8y8DNH$7@?LrxRbyInTGe$JItUy29mQYBmSx_@EJO&@Fg`NK|Io&^q93AUy0mV9l_Hg(9A&P'
     'Z&2Vn#aFoF8v8AJ&VBTNtQ7g<eLQ|}K&8P4;D-6PUZXum-$g{v!;)3fh6rSeum8UP?FbJfP|eB528Ks<q{o%f7+3K+M5qwix!zkBbp+TA^2(EmUzb9B8c?JiQ!J!JqP@q&4NDfGt3$tx_Yp1)g$p%wMHtHkghcJ)==GUnyw+#W!rPPM56(Q8'
     'lkXN@nmV6<IXXE~*yZDn_y6P^pS(FbabEp}GZDzvblx1DzINWf`|$3}0paU8B(i|NjKgerr453d8kN{8w3`5yfK_*nLXH7;JDG=4q)o=gBGuC5dRjbxj)(cP00pO50L^=s*R)$RCnevnrQ6b7Ty3r>bfEY;XR!ze4Kl>b$xWzsl4Tog!EB!0'
     'VPrZO!0lQF6Q^)%Ja2UWntNmFhb2%M*WLhF&W;!;_t}G%1@cx5Ele_3iD3{qFdgLbr~~y|;swY!UNv4N*CIaPzHD&X58hdOb@D5zTfo=Hm;N~FOMT{Eb7lO3L)O@igQwshKb`zn2v_#IAhl}g)SuH0t$p~G&BeD)^TFFG1vMxkq4~Pn`***g'
     'i~Q>%&Ws<Nv<HF!HA-7;n(0Nm<Pz^6<(3VkC3zHX+#p_DUS-Y~)VEvBrkBeYLOg<BUhFB7WW;5y5Fp4(4tW9Zzw~g32CPk`BQ(H-AoquG+mM%rWPU?<HBChT2!ST8F+l0UUp)S)uJ$gsulz%hVj_Y=-f(x;AS0geiiA5FtuRm)Ux!h@MT#}('
     'brgcg0?_PW)8XSZoA+rQa06`Lw?3>MKI7(n>$f`aLtVr=gl^29B6h&;3(Fdm<fd@0U0a^DYhh`c3X0r3PpKuDkITb-kW2!9<W;+BAolmX=rj)Lid;42%gJTK+tL_qulHhUaJ!fzyZUQp2APy!yA~2)vP}vy9#lF-<LrmUgf33^@th+{jAAPU'
     '10aIgQ$kZbN1me-g+PIVyP}w~io~P4{21WLUCpEpp`sx~NpPQEkRWE8<O``fM=Z-5^Ej294_LMNpvU*uD_1@s$rGv!I~E;s4FC(7Scqv*F2cOdnufTaWEwx@5{MD0NGd8`f-`k%pedgop{6Rv$lWCD>5}ahZo4ny$->pcrrg-2h;Vc)Ez=?t'
     'T6ywE7cr-S8Qypltv$VYtKs&Po4giG%eKA<=_06^Wj4PbfweVBpt^~^wIFB58<53ckiw?nIP>(A1Y&sE8Zc`bApSnkLxD~XBW+;R(m0MxIbJ|!!69`_<y!iW&yq#x@qkMe5(I|uW@(QXC;))0vv8zSP6?Npf03#QSUQVmpx_zv$ZzvDTg^d_'
     'B+ZPq<lv~-6V8^*%$$QhCrMiMN6m(jZ){>;=YDrU;aZv?hii8q@)5RSyqIz%)&wcKp;h3Gz^l?Q?{_u4SGy#O696qIrwom2f(CGCDKkXU^d%-22k@dSn<Co<b+|ZWo+}APM3l3F6RDjf;y|AR3^jFe_&S?_Ps*!uZ*~O|twVxB3t1vE6om=O'
     'dYp9FD`1M+ScMq?E#PSbU|dEq!me=XviwNGo~jPm@6uJw3HK1gSjsGy3@-bTNhjRz)*q)0tQNNWC{{Pl+X$S$EoO7DI#Zz@OlBxFb3#$%Q;Y0^4P?x|lJx>rtB|t5bm%H!G<!{mh$(~oF3e=Ug{5qC8%iLS@u$ZN#l3+>ES-0bc$CXKUqoW6'
     '0$?mEIqjPzCXU071*B`hF)#oWZ!+D)KXRSPgo0f%g`U2cj3daTu-(Zshm9D4g^O#j2Ib>>-nuxi1vg;=7Aku)Y8MvI*o<G8<F4i&IT{dG^$5~g%fX<2?d0e`j$WV90?;Q8nv1XEgOY@P;5?cn94}H%_uvgS6h>w)TM<JEZVjt&%b15Qa42%7'
     '3~+<F7MO#vVZeyOhS{cy?V9XsIfCr773yv%CaQK?WdRVP;#VKj0rDH1C6mibfW)XK5+Bq4`9&Q!6-bB7T1SGI<p4UU$jp=FM^a0W;vkT~-HMfb7v6^ot&hrLf*B`n$IxS+PC+X{R6}1a10|uW4NrDYvxlG16w?J#f++%684}3L1e++bL9VUA'
     'QWH$UN@Q(XiGX(EXnjt&rI236%`_IHhXf@;-o@on2^2<h=HHkr<b7VdX=!DkXPB-i4}wJ0I8o%3MR!gX$&5f3U)e*}FvB7wu_aok!7z4RM=Nr+rs=!F1SA~GKsWq838p?mp5R7z6xg%O8WYT!ylR?Fn~pJY-Ha0be0Ek7yCZ)iau+`ze>(b@'
     '`<-dVH*!w;eNlWS?y2x<k?!u|1&Rh)^Z`4zx8HaHOxAQ&Qe`UFWCSUor3?&ls=utC6l#4WbO8)@N0$xf`5)<i%%Pd-0<qLk5-??uNe2}Lxk+W9&6?U*Dbh08AEvH3&+(?8oT!}l^w#1P{10;rGZ)b2JgFVZv}RyA5EG8<_7r0q2sf&HAzAG%'
     'hP00`g7Th19JK*_2O?r)plHWy($f<RgJgOKznNRyZpzo_`)&iIqkaW%u2iU&V<vi8%Q-p)`gBGkRy_5^T%TEU?KDd!TQH$J&F=l+A@3yJq*f9Q+SQKIUF8ZF7A^XM2Jz^Qzw)D$70$Ppn9wy*T{}P@(^W9Vs10ZB=c+YH%a!uPtlBh00P>$7'
     'l{<>(JHy>$&lE2^uRP1B9s;9aVKW|VCps7~)rj%><;T}B0w_u<r~H~j0agyhCY~{5O>F!V4*k>z4GbuSR^idL3ZW%txI`&iifp^=E*S_k816nejYgx?qM=O^C9jzyW<~&3*Uc0L_6s1T7zlv3i~4=M7j_;~!18;C<i@i{D787$bH7_t83E^D'
     'wX}HOYGv=q-zkByQ{Ynuf6|<3DN7Q%KwIbn`&|+(FPf%ntU&luU0Ajm`$+kD`~6BY93+!5(X)#YvnHbpF@X}IFQM>YO3~veN7&dq!KeT+6*7F$J|bI=?ATs(+yjh4<Tmdy<W@pSYtYUC*(!NI*Ot_>lizgZn&6~iV(>b<*xc#Err6*}1m;*|'
     '*zQh=tqtcjJI*GVOih#q0xJv~i!f95eMZ~3T(X%OUEUDW9BzrJtsUjWCU|M7u^{reArK0nYPBouluq-&<QF9lKqB8(SIC+)@1mh%eKPtGS-D_+U7rp7C4K&S5yFvkMYQNiwpDGj@b2O8Eo9>n{?&O>8;0J%=}t?{nC&sS(`=UAtUSCz&sldz'
     '2P9Kq+qf%Cl-{D(o}M;ZJ77VA@V*c3P&wdgr|OOmLT@MwRIP?=E^bxgKofHKpj*Y7U@MjgW@{US$l)vw<mXrnME0Ao38fTj;e5He2aNfBC6n6XdVXQ}ccWb;ut-v|0jPc_+cp@6E?1Uff~?3~zyiEgZs$zqEAlEpLZEGfHYs{+Km|mhSTEF9'
     '391T`WO5UxcG1p)m>mz-?`w`_n19O(NnbVF9c#cUmUjH%6DIahMIgPDO8`w)moq&3VyB86&~q%GX`l9L<-7#?J(sK9tkFPWK(UUVvvKgCVnDL_f(bz7WDz0nJW7%{ak<v+=-V(fk}UH4SqU~zXzIgwHlKzl)l4H(a1-H0Ks>BcnwIKHFQl%7'
     'XiiOkko7ZE?|0>^r+2%uvXgi<D?+SCp>=?2(t}ipIBJXE!0sMimA0HI3nbp}O0$K$Ta#4uS*pxhfGarLvZ+<8VihXb?!!v`i-zCE1<Wax-cxH*$j7OC*r+UxZ@1w_hPz){ni3D$Fp0ttl;L($IcAUzPcpOY3^xEb)&e3{eu}hv<@>0w#bbz<'
     'IG|m<dH3<>TK*X->y!EX+N<)692qhpZ##{wo|o5x!VtDB-ZO?e`*ngTd7EHDLrnRkLVgsiJ8Gi#bzQ0;Dlu<+XdDz5;}tbd%*Mwz$|BC&di`8F4a-Qrs6ZSF=X8EML0!X*H~10JDDp1S;8N7~(pdQw6m4d*1>90i4pn#<&`9P!XB6@QNlDMl'
     'h?vfe&AE6|O^@Q;LAHU0A@k%}n^5&^QjHK7M5{O9nU}4}&@nHR?|iT<t#s2_MVtehjx7DqCI$=$5enuj*>WV4|5+hok2SUGd}7KoLky&C7fLy5p5e%pNUEX_+esOC9#2M?ek+i;Cw8P3++2z<Y0seyPUWnod|kYts8d}T$BSqLpGBp%7}TGI'
     'X$m|XeyG(RN`$1XpXUL(Z;Hq*O~&Q6A@k>H0Z0{7Rn|c{GL-Hmel1;{GAGIvfL0R~fLxX0JtF@@p+FHm`atf6y=ZX*m3AuRvNH?r1UzxEI*t$H%0WGY<xKKvODp+`Z6!VluUKND2y1b<5MLp)t(|GE2<n>n<kSFxKoc9)Dr^Zdzxke2<gr95'
     'SkFFhGg(~v6>>gsQE$4DY5QGBrh+2YGn8A+Va2jVfi~6Jnn=&6tAN2vB9LgiItgdwU`sWMdn!GeDPa&|qB_}dr53iC$^uwk;qLgiL*#BruD_jf1Wztzp^tF)M+5$?ED$A!dg|cQ21-(^WoFKcUaR5ANUGQL(o+t69$YF!%fmI6%Vp<jA}yO?'
     'fQUKJ4s7TADraQ5T(phNX}7egDCS=a+Y%>UFXIFpJLop5cXd$SvDB`WAi(rWD+$;prU06Zo_To@xL&IF(PpXM1W6e@)zO^R=1E1x*fRUks5`ULb(_L@rgYsS^TLoXbm+qB@Qw=Zpdv%bM1Az)av6SkoTt?^)k<nr@Wm5dkU6@yE;=c>$Z0yX'
     '$y6_Hgib||>Z{3&y7H7wXwOs-F^=k#QDkv_=NHQqueS8O&<uGt04CWiJFiSVHavxo8V;Mou7eu9=<$4~F}`FS6^Y-b*Qlt$dCvW=or0%)GE{)G-{n^!IQcF4iX);dOc0O2@C?vpLv7nu`e|s$%|l~rWFfERtl|8b^g7k)GgK0o_EC$m6K2SN'
     'AhKpur*X}uIA^9U&GdZU4CO4fTD@j-`wSYi9pb^?!eQ3%sj-Ids^+RfOgAoJAz_0WgZ7cmMTb=P{z2a1bI~KcSs8xm-3(aiy{>=cMl;l927Y?L?Ptg^0*G!~QGDxh5|1oRblc7LK5}{DL#-CEsO-Nc(KznEJ3Z4q3Z5k02UdeUptx-`BHwLQ'
     'a!-48a?kD6om<#)%;quct0_fFkn75#YJS<$x@sz@7Vmk|ifW1Oc3Cyo)$3Fy6su*KOe-@42Gr%u;F|O_3Tb>2w!P~)2aE?O@Y@G<+b~{|^t8flh%Yf6hlU<=&_JJHnaAI8++Yyjn0@cY&Wk;YqcZ)fL^#>z9O(m{+xEm{5K!}s)(cbQ7#>zv'
     '2Ga;E&j1$dhO%u2IBTRWYMixJUH}0>bXx>`Cbjz1>JMaWp#m@ibxB}vi$t6D!LqEbyg6%n=UV9GY#&&RQKgY`?|N%9MGm<Xzoh-$?>cTy{MHNdw=~5o)7g>OQi$3gssk4kPY<LUQFL4=lsHhhBURXiheRL%5Vw9TI%lO1g#bXuEf8^2-fR+L'
     'xR=~J=!Jp5N>u&j`8iAIsk@Yz%zTOSny8h4ceb&Vdjn%ZB--hag%0*)+*nD7(FtDf<&`N%CJ-*8zk(srez6AXU>dj;9ixN^XAzOQC0M<sJN2CEEI{@b6n$gGG^03LSv04!;vQvbuB%0@lW@1n)YSXZE-^F@BtDjJqtd>}i&eF$hvhze#mNnq'
     'rDEben^al1TCc>q=Ba&XH`h)^+RSV`;JTA-_-|G5321SY+TQB48k@IG{=q<6LU1damWhBM8YH0f$P_*D!33~l72I8ec^sgXf%LeeJH}m`?c%<$j)d5a+^n_7ts}4v9Ol-0pgMz6V`9pq3U2Oe==Pds)P97${)Gz@3}?VpA08eqEXL@`#uRoX'
     'SXrBjN;bT2vf=qRIcIAB(Z=>4ni*G)aiGU=S0#iL^FByutW5fltva}0oiWQJoZ%Ks8t_J8mLNsODx)}r{W;qGlSd*|SJEpjG!(i8%3y)8D23M{>>L?ynoYpK%4uU~pK2S@Ix}iY{3UyEgA!#~IPd9-d~OE7?F6`9x}5rrB7f;}&v^}uBqw2{'
     '8HMdIThnWwJG#kcQrHWoLVo1S|JU_08(jc45kXZ*+FDxAFJ#TgRBvsDSFU|Xgr_#5D8+hCmaEMXzUpO#_XWphX))OrLTrQP7P1oV$s`!FaB3BV2-4kDhzSQZJE=m`hA?30<#(03GSM#L&T>pjbq2QZwX2d!JRRi~9bC;AzqlkhGxntIY1Ay!'
     'mkMLyOO_zAF~)v10=M%^#YKKRJ_Gc{C`i0OvF%XLDQ7fc%;waA`dX-LYFL+Xh#EV$7c3l>SK5zYqu>z>R_yk86H;*9tsD6&#iZ~m525V`%x+^p$fzn1Z~gr^O0_%a2-F(KWyMogB`Q}RhTy3=Tp&&tlh#Ch8#SC`SWE)u1R_@;va@Zo0G5lv'
     'P6C<awB)uj8Zu%VRN@3*$xTV8WcBr7W(`mRf++@!^rfR4;0Ab!TIXZ0ymN#cuFFV7!!U}A0j3+nM-XAp_Gf057oEG-z`y5<^vZ=<SgHql-{=)EOucY^f*E@V8{v&^he~hP=OxgubzW+NnvQBOKi69F^Yj>4^!iNzVK=-1ttQI93~SSFbV;4@'
     'aAi;aapbP(x{vTj7(F*(M6a}GP9CKUr-h~@fWBwU#M(fyTUJe<i;n_8^i0+5XY|QseWnkq2c$|a)4l`(w)+WZam1c%ZpNwnlFYOW|EN)hN#8x*xt#)Z7(d18ZIHlJeUDdVAWJ-VzZTqMne#{OgDrZdG-3gON`4i6{|jJOSOuGGBaewdc&CK|'
     'g$>Swh8VEvHU(CZ^P2L>6*=E&%XFW1<d-4;vf7=>No`y(-^6&@#y(UbuJ-mDP5W$ttC$Y3xn9zgf5&<P*RF1Hulv^?57MW<tCLnms;a1=x4KfGX#Ok0?XSwKCXb{n>^XLI#*+kQ*z31gDP3&ii;TW^QQf@Pi~!&rs5f0WKhZv}%4rvYEFX8w'
     'JoEw~flWg3$cub4VCQ#z=gUPg@m#bi$I+fSZrOPNUySnrlxTa#y+GCB03T02ysvR!)4oSWH|zPcC8}~^3%ib>p)6M3bhxLFe~GNtBJoD04H~UQb9Z<nH@0v~Nnhr&^Gs+b)b8a=$x8s8lw{|XqrX>?5v*>cd?Ncrs{?fEP9sp~6@qeh+|DzD'
     'bhHi2B6Zel9v7c0paR<^?yNr(*bw%y(yZCfnk9(9qM}@}D+K)7&1U)bS|L6cBYcmj^Qepq+F?aQ6C|}7xi7CB8F+yDPNR!v`89ANA7n?pAmJ1h{!WH-5Ti|X_IG6tT<oP^02rRHV7qUZ2Xlf<X}D#*^0XgeY51no*{~>Io*RsIX_%&bda~%='
     'f&6}NU-5aX-b7ftMujw45s%29@Jccuq(8zIMfb?>9~_S7u*0e7qqlP!wDO*d{FpHs7dapXYA9TD-s@bH8M@mYUPn;YzAy%#$bRDRv~f1GoNXXN*LW&;YG{E`xft-QT9qi)tlF><B*L|<ba-5O#O7E|T~XxX<`tEkS-X*wnvGI2IngW?rQHN1'
     'cJtqY@Jx{sc2<>qard(<7WQ2deqA797f-CQD?66dk3@0abI=j0Ske8o#CYE;kk<P9ulJtZ^W2$ha3{-BN991oi}Ic13W<};ILpGwt00oK0$IZMq*0{(#3_{8%ZiiNepY^Cg=cDsd)3hSDY>n>ZM4jNLvO<dJ%hO^&0)8?g;m$!!TY&PFqsU<'
     '`QbTkS?uFi+@oz`S&wN5-Cf=g8d<VfmRH@5V`UHML#yiq&)PaVLpH7w!6mh4h%cK4+T_N!4xf7G_l-6KI0}Q~7B*N^47l*ldT#%BSsXc|IAqGbjwmvMZp>aW?;tPRR`zLJr#<o-e&fRpTJ4nppR*mlJMA6hG6M?4x2%y!RRa+ik2<-!uzCN4'
     'riQe>?+a-u`$(pyEa++{A5MGD099>Jjkep6<<%-hKX1uotP=sYXtlZ?p1g4W@%R79_uv!>EWOfJ96#!~52pF(VgrhUB6x{A21%y*JeHS(z7j6&zwsTBXeA#75|NZ`Hd9?z!?GebSDe@YFsT&1TQ^=ll-<9ss9_5SKtS&!4%w^h)mRjx#Ria$'
     'RUHqg5ItoN<`psLriwWux$t39rp?XA5o20W+uEk;5Q%3$YnCU-Bq_Hh&=l)!^)XSNu=6mX`I<XAi3S;1TSy^Pl2(&!WoLUlM-g9!%AI^yzSy#yJ&_v$?8Uq}!fCm2Qq<ge46Cbtv(l|qQcAU|oJv(KR5CXXf8x0{v|u`~X1%_sWgM%#bA7jY'
     'zq@O~byvW3SD4oWY!s2@)XsbS`{Bp(!mC`XGn!h7)={LOCCQV8A_CE@{^^3)h$^M{#c*JXD)ibCk@+X;DX+Su0I;`l3TW2`3@`;FQFMclU2Ul?0GLOQ;+fr+`J!<MSfLKvjq?5J$r7<A5q<+wn?xyP>Zm|)Mc?|;UR7qpJ&{t9p{Wg8G3*p!'
     '>1>jwfNfi_+M+#aG&IY<O!mPns8(xkwLC^->%C~3dtrBx6rM1Z{<vfp@`d3pR!I_L=8j=(7}U430Umc+0FQ?E!Ilb;c~Z^W9&7_r)`DpobBV7)GPa!Y&~iL;5>FIWr|I!216U&(g_2hbm7&^*UcUOZ(d7AKSKP6Vr^SuNEzP3}pG;{Z1nWGG'
     'sF#?mSu^>(D&vCGI(4Yy@ghqmqks2P9e0jTUiq)z{)~tF^5J_v>lJtsDa!AfK5ouF$&MP641Cd|0Z+5TOX!XqC!p{eKhSkfTJ_U-kx(O!+STOpinJ}%!7+k3Sd7PT2OoylwB%K7G)Y1_9TlH^b$s><JqcUwV->tVkEfF%cJ8RnL3B)j-m(eC'
     'scY#Rr#w|Fna4mJbi5#39Kmh+mtiI@i+g&`VWV|mj3JhQHxmxqg1yG64EgcI)tg|tz{_21Ey8tAWLr}86W-ox_nJ+7AdE+T`gH+<#K*FI{HY^;ng!oPWtERbRzTtKbG!Hhf&}-&p5HtPXOqPY_eD-bT?)S8NX_PhJOCFqw(5Aq<Hm6^C_Nq#'
     'QK|HJL<$QFL=z)YgFA{iOvaNi>EofdY2$Q)O~5{4L;E?lyVK5kyzkBz2#WBNXCBUFn-_7*EQl7tl;Ul<Tk0}14_PCuBN@D(+=Op}I~OkaqyqZkJRV;4VgHRLQqCX#;Jn!1Yc`$V^S`vde$}E%k6r|TRvf+fL`NqcKl<pz+@2f2YRI%|>NtVD'
     'l!Y?C^}&k9X^Kn?NMrqWw<}IqoLu?<qTDt-=eD-r{g6f6D<eB5lGWv``_I1_4Vx^T+9e+Xr>h-upCLnv?J0q=!VzBddzU&ja|*pn{@cp8ch~a8ZtGyp&jkU|E^T~?Hl01Q{qNwTEKG>|43x}AAfY*-gKhmPIy1DSSpg!I(b?0iwXE_2M0qE`'
     'x_0wH(QYP;edg5G3ZjrAo!5$7GBG2v84kN_Ssqyxos#|MTM~XNDc36LweH%kIY}*8Dgzub5?vtx?7tWENWkGq(QK5vXqCHI%c(-Uitp(UBEGV-#M`sPhJR9TkK**}dwXV$U<8`B&%cjUzLEP+bqF1-a0tEl|IHy(L2}>CAyh#*1q8PpLOWaS'
     'anTSwluTE+NK{9aCw0<n;dpr}H%k$K+j<Yy0Or8<zvvEb%w0+77M%&=9t2o#{gy<VyAqVVY!@5~PX>eirU?RCF!EyZ1CsL($r%emz2y!lBTSN!AJ4)u>SbElRc7-bN^|`dGCCNgycWNO)0;5+_x4!`&&8XUe<{ff#k9~4|8J*;nnsh*^~Yd1'
     'WK!2htRuVYZG+e}wJ(Erh$MUX6^vbaK*&ut)vk4+#Efhl&YvGQZg2-`za5<kjtQ5Lu4-qeKXb5JD+sU78t;$Z{Cso*^7nF*W?-VF*j0Jf@Il2ux5>>Uyfvk<FUlO?6WKt;0tnL%9HZH2z^Z}rU4sJ_={X1@(<B;eljsI>O0U96lJ;HqGt~jq'
     '$#4U6)^0Q;uuJ*q#6d<Jz{5U5^2%pb88l{k7h9nfu{(g~SCJVBZ!R%m`4&8p>ceY<C^h+U{s;uZP2$f!y!3x-*VH*`G~s*;9@;0Le)5plAu#HNsvWvZrCBjGp0cwL7xau$`@izUt!a}K#`{Pq6=XSX43kM#)#_*8JUp82%q0PAZr<8^$xVF5'
     '%Kre|4vft#{FY5817fGZ)7|vz6o{eIz=lBKPyz~c!a54oVK1LkNbV3fp&}~y2MfrP^Y#VYj!>bh65UBiwhx+ymwpnXjZ2M$L_sKhmNo0#RtVp1H5H<JK%~Drr7FOWe+Hf@It5XNrX+Cy#!cuV0K|H&ZU2VtGi^76K1wi4?&v{0eQsZ7h?kzZ'
     'W{laO=a!C~`S@-#A5YN0O_<qfS)WBt!k!di#%d}=T1#+vP&RK-G*c_Cb<*wF1{eJZiFhe9cyW1^iJnE|F%aTj^}rWO<EE#bzWVcDK*XKW`b-&zKi{8H2j<UMlTW{B>RTc21YuReW?-%1Niz8idctZ9xAqyE$WzXJ9otpmg7&QPrD7He?^sQ2'
     'w%TzR#27tqtZI}|tQo+G><GBCg+-@wVBr=**sqIDZH-Qh6o^j-R%jrdO%Mfc<LS5%qA|{}Go4$5#hv+>dIe<}ZIjBURHx6Cc=enh0jSkv)GBP>hnMd@=C)73tsLdn+MzsAxA!+A>dq?fod7gpw%bN#RfvO$(~2LHFbRMwSfw_>RzbC#DAs`K'
     '8o)%AeFIqTSq))Id1S%kNKXhrR-UW2*XYz&Le4}{Te~mie8C_!dB8aX@`5UN9eknllhX>H?{5dmBI9say{oSa%<eK@sj#F##`Cex=@tBqz~!Teu%L*W7DyZ2Y6X!ItN~rI)^&}12uq@1o$C6$KmglLH>0Wnk|&SOKI36Zvd|25fSbUs)(0$X'
     'N0krD_0B(6q^#z5P-diB64mn4;THpItk>jKOQ9c$p~=_eoX6H7P@7k_#>LuG`2F)m1qSY~CTG>l#X4YKQ?|t`nYfMgR?!$uX1E62F>UMoR_T&E=fwS|VgSpu3YFTrSCQGuZ0#`u&BDqgoX4Icwc&XzJT$-u6z18Ny^?cke0}6PDD#c%Dv591'
     'U&FgW93-Q6Xs#uTdFBdEl{aG2#hfaQicgf6djDX0f7!7wB0Yq(#J;#}+bbdqmL?cIn{A3KJB@xv*!=#xk7q|8&rWsWKVE$M{^gl}dUW*BBDWg}yB*tMu!xk)K=~Sk&5xFNAN03O2J3Gc!||m@`_qTZC-AQ}>pUPXU_ltRhx^1w(b0}C%8zKE'
     'aV(;5h5xmy1Ks?6_VF8&QBDi-jhLbOHis$7FCvsr9a4agR5~{RTjhiL;0W6oD~2<K#UkwJQchUj`^+@_4lDExg|yuEV6Sf3$ri&b^0EWwWlE*aDImo#)TAT|g*ch^j2?p`m{G`-EA7lAw3!tKoj~eUa#txh>jgO0v;A_G)CL-o=<&2H%waJ<'
     'DYo+|{dm(N62w_4u+c^IS*J->@r7zhT&;M6g5`cDhYDByNyl`JuOSW&sa=cVXUZXFXCuUXu_RTKMDC;WGmA9{)^S(2u{;VWccgeK45EsrVJnOm+92ssFY_`8lv(a<Sb+i9VyDwwQ=vXI&wgjn8u6}8;#@e+_s>QyHEguLy+&YcO%Km<O@wTW'
     'zVplR`#0FTQf-0Jkn^){$jRQ2)rHzWC@!c@=9tKny?-P?bFd%F@x@7$gAlNNBxQ7j0+St?Famn5jRu?Nx-I90c47-j#=5`|Hh3nxCY)D2e6hkYyb|jUn!*_<&Z#gkNOUG34~|%(?3^Ii&P(pe$Wn0(N;^isE^2Ama#&b&GO9)fq{K;SJmwDd'
     'yCf(2y_O5><6x1}SJxG7Q%zKXlPX*xow;^gqRP{2s~g=l5qcZM6Vv$)h_|9^H^7Hg+<Lu={tTxg={06c)tk`nX1*q_uX2zV9OI0p#!M=yL=XsYZ}kd{1N7`8e}Gwx!&~ckQ?uPi&GLv2sQlkP`HM_Fg2oEJ^}0^^C8F`DoIU5ge5Ts9+_#r='
     'iR2tqD@5rt5~W*qgXS8EKm|LnX*+HpZ61Cm2X*c=wHY4@4^L2xpX^NTX)_WSx3yRIpf#YO%st~UvdSh<XhcOyuC<CZo`uFT>P8QKQ7OSr2eIPb5<w5Y+@Y?}&@YsjZDFR$cQib9gK!uuDEW@qI7MDrzoQl+2*Ro~n+<sQDl4EG6{&T}=k3#U'
     'Y_!dzt7#AbHyN3E!|J3f8PfrCNGsh2l5-&4=mgGag{^LU_JP5T)}nJ~0VAY2DL!{%Ja<cRc@U9_4JLhdxBQgmABx^G($ar)au^7^><T=rYmJrd)M%%=YgM<<Z;IURC9M)AZHXhf8o8rN%DUjZi{^{WIQSe?<i&VA8BUNlj~Bp6t<%l(Af%3j'
     '1h>sH1u8}grpB(N_HkZ};$WxZ>bUzIA<a*mc(m$VujWDf-nj?L-re<>#CHdD@)mp;?mnF3SQpMiK7wbo(UJWM4N=IkJ<qux@807854LMHpPap`Ce0a^CE)=1aP`Sv`rIxGDc)<KJd~wYf&~;zgJf2gZYKQ^ihDd`uq(Mn@hIjsM=M#2WG~1o'
     '&I^V$F1^Nd&zASa%DA+Vh;=r(OeU!({&m{_9w}MO@zTpeK9F(p6fY>B1N82-|C%8lI6$DDoerdb_$MR=!Bmv~ZI!TKh89z}a{nwTG_jL&=mE+Ue#&$mOpuAk*kKD6C15P>!svuMC74VR9GD6QBDq0&HPxG?+|6^^kW!>iqllr|p(2`ht;%pA'
     '#Rt>T;Fn$@Z`&Uw=r5)ohgvKmn%Mp^y0X;l(fiQQMR3@24R^D;M)aT~=;%>tFY6|^JU(h}Y1d+pIX&=my`fW~gf1=k6u^Xc7(1)eZ*LoKd`|i<iT^M_idiKqqn5e(l>1&R9ze8>G33K;KKVraq*|+3`6t`%_MYDD6<I0ohC#AOH_AxiM;?=n'
     ';xV%;?mAr-X@iH|;^y;XIRv0&{?!<;;lA>#D!iCwbZT2S+wNR<gG`n+b66@2i4x~e&S-cFy7Shfp=HGLSv1x*iKzZKDDN*XVZ)SmoFRp*c^CM^aCzPVT7NQ#?`@Nxk;Yg(V}XV%%lNud(=>PBGau>V+s3I6KYTi>%H=Swyls5;&ra377xmH;'
     'Z%l4mNr@Y$e{An0ETgZ@5<Awz3>n`?%coz!cLSZ@`*?IYhdpz|R2i*a5{Q;5?y9yJo;ph}WgJ?Ck7@q$n-OcK>+)NjO^h_ivP9<4%in5sR_W~Vb=Ra-FIw;TSWe=mB$oNN2U!@sSqgq>4$YFFoS~iZz0_{?du7+i->lQ@)md8=xi<#~t8;I>'
     'Wr;V2%PLoQ*VCCcMk5c5A*@Qfaa@^@SIEaRl5mJ1Wbg?gO9?qu3L3_kwIXgyieeUy_A)7*llm&F=)Lkam8IfPIbnRA7bG)76Wc&&e-EaTYe3#yk|SnMq_ci&<f7wNcNjD>A^_QLvFX1-Fw7t-eXa+hdyeUlEFD^+R~E-~_H_{PkF@JOyFs2R'
     '10}&K<Ami{*=gjuW|pzs{9!=rTMHd*?Cze&D_Fy>#RPUmirogPe?^wVdKe^gA65#ae73`;nGNgV#M5Or{7YmptWZ}sPH8CF?tE46<{Iju==$(aNOSn^sS6v~2Wu15MgT6!GF+Z=zLNBwgtT6i71)~F?v*#)6Wza;7S>vaP*1}#WwMCyo#=}e'
     '2<sh7aB(SB1h@g&Rp;-24=UXGczpbkI&<NX+WugH4WGpMmvp7jJ&LZ*;+xRN{!=}t*=Tp=<zX<d(P^ym0v?GW?%Pur2lCObx<vabI#G3+2DHTMCh&hYqt;W?IO9%I_%QA;_LlO4TWVEB!l@RF{)XMOfUYOWosUQ%7A2cc;h@qyJ}UT?+ho+v'
     'sIgs^(#`0%=?TmtAM%goUOweoR;9jFwD?Qo)0etedc+L;d+0gs>O$g@O5m3b*yY#1Qv7lKLD^oL#}pxI?=`VS!-Xt}_hEK$oq548c-+JS%?nroo??T|wqVDTK4Ob9%h+1;-@H5VjIT5`oR@8#pn3P^mH+Da_*Z!*F1Dx&TQ4xxH16L&&_N)5'
     'Y%UZgNxvp-J7rXHd9+RjCKFIP+3^I`Fj6ODf+Yuv67_rnBg~au!tgslP4W`V=i)@<T&HAm&|~*A^aCJVpSRl2Tl+Q4V5YiL_@{kQmWC|efakw=4iUmT`QzFu_6z@AQcbRB_e+BrjECDsPw}tZ7{zeVQ&|*lm>q|RiUk>(gZ!fGbXPc1%psL<'
     '*|CBlQA34)iKOaFA{zAkdf^MBaTawdLeLuYOR)eETZqg`<LVfKs14>Qg6EtwbTC5+KlrEbYdW+*EW+rhO;hmcz!KGy<`cFa!b=JOWZcWI7p8^si7gbk|G7NKw77~28P`%Fyj{(XHV;6oI_%=HXB&JnY=|6A86kuyXHPIhDx(Wd+c<(kK(E{{'
     '2Jfd$D)jm&+d91~)YWXOZD~JE$Fo%}LqC~$g=JvPIV8&gybNZmfVDP6I*)H`<}E3@{Z!D1Y?RBdd#4y<7w(NG#GgD>^Qlq5ZIGA<YRs6`*MG@cB%_*xyb4~v-oxmVS&9r>xNoKGp0&w;+eQcLZ|#B$clN|?)wcGlw%2m3MmRsZR|-NYIe0e$'
     'Ou~)YOq#M42;V_bb9hp=w<O6^biuZjfn#^!H(=dnV7IGCZ_n~NmF?{$BeIlEBjoVrE?))8TR?X3s_GskEy(*+Eiwo^TC-T)gv_GpcC{R7SMfP`W2xQ41m0dv+Hw}c<y3+3(jqQVpEh>A7x%MU;W84@qBWgGPwN`mLN+ZmM78wMNlT~0Fq#ZK'
     '_&1ph!hfeOQafndplt<K6>E{{FqqD{&k{G}6&-O+oAVXt6aeY8(4w`^g2&4*n#!o0fW$<@iE-xSV<TChZG4#oeCRN?fyQP!QcmE6tYgZn+W&ga@!2m&C&gyKhLO^KQFa<?NuS^kzcfI5zV#>Uft3xK%Ns)}%gAUC^`Rp>4S(o9s^{=c2j+^<'
     '|4J2}*f|TMPN%P5zW?O^)&Y%TTsylLP<p5ttv?k3^I6p=FwlvaTbqC}5v7YH^iv?+Ss=C~{FXCP;gvc>>B7QJ5hZ@>2qA|{x#@6#5!T8-cEyi%5P`zd!imG+BL5SVe>zT$^K8$B5l=(u8J=_+z!kvY^KUxb*T|J0{K=?KV3`MVnHEePk)uGS'
     '1NR9Z)J1Nv+}1ZypXE>3XIWg~9?QgwW!q(W@3h})n-{Wq{{?>ESrV2Jw+?}?OhcbZ=L-9j`MT>fe^<Sq#m~9}G+zJ^^}k|{0e`jU*}`dw2dDiP##dQ_(vRg1+LHOCtH9fp;O#C2@6vA7YL+GQ!+!DfouKAqbNO?}=x%L6syKP_O?n*JaNQa)'
     'CWRQ(tlmHlY9+__$TjgTUE>ym7&O~a-M7ZIKYx1j^6bdD&mNr9qcbr}B<B8~M1QUO;Y0sV*s{g$VMQb>Scx(6FrLjOS<X-6gJ9<UlBM$m_%EvKGQqShJKsuDGap~}AOoD>yv(Oz`JPJM8S0!^lC<XO#CD5GfzsS)vOun+?#T9&r|*9D&py>k'
     '*JbsqETE+|3=W~EhgOHl<&bFsBcbC3<ZQr5#}0)0tw0KNL)W~a?q(AA%u``G{vXz;bz4pAZ$gz8x1q-om*C-qlt+f8sZstwf;GZCJH~2*uh&?OU`!U*yL=th3JZM)7^<cWUK)!e1V1g3c?UYD+?pAR6e;1Cc3sv9_PqT|67FB@<C)U;IFpCX'
     'k24iVl#tra8XO;;XViAB>-O=?9%MOIy><^_!l$xxEsO3RTygQN(K4kGTh`LRIa7V({mGq2y5<HQ=nd+9*OvENK)tyf>Q4z!q0+XW4Dnx>aQzMq`&WW<&9endq1*j#=(+~v4o%2?R|i}rWJ)Sp%HULX^5XXa8>`G#HS-r;%`6cVl&fUeul;;>'
     'W)y5)8g*}%S?0&XSR(a4JwqqG7-$bSrRQmuxR><{8QbDCx4t}-h!4RcZJ>XCU&E#`Qw(F?i(2Qx1yHeixQK^`hl@>+;jn2ULtxsHKu|(p$iM+pnUDuwX~{kDBM~rCQc1KPEh5vC5ZQAYaVZ9UZ^=+(VAl<_yk&RrZF0=yc?PL7in;#d3MQgj'
     '_ggKVmXx)(JTVtp*uDvJv`plfWF>vfR11d7ST!}nQw7xIajOGW%^<L($~E|Cfp+xI6KLjMCjq(?or6Q8t?D%f#r^p=#E%!P&4k-w+XlSl;{io2#Dga%(@=QkGSCeoAk8ty?A8d@g*2c%{=sn-JFh=2)Da^857h{jU&;q)9~1m|$ylSl$msYe'
     'lKRtWd<)Pa-)pUMtE3N?<}E!bmC2?n+HVOj%;~3>pFavGwH%kM3iJ%uiY3TwwTY)1^LXwy4XS>^riaT?uPgAjW8$sdI&5jX!wnAfmPy#GhpeZ&sqSD5(|p^*ZB#emr8XKBmLjxvROi#mDAH#&vk_?;?0*mJE)46`z{X%!qhC`@O>~N;_+b|I'
     'n}weE+(d+e=Jo*-SpMpjRM!6$hy1I^mYX%4SNIgJgSSdBc}x=-#jrx4DXEpyVtJD|w<LQGkA7W*DIJw5^6!KR8WXNGoPYf9|3kV{&-gJ&uTwgV7oN#DrH=FJeq`g@MKXr_uz4FVLw=Gt5=MfF=*eKQx3C0YR*X`A64@!tE>Z@EnlQ`4`jW!n'
     'Wfl5fg=46y^0$!EN0o17z5DZ-@J)5pfZfiZtc^i_R-KBX;_{Rnk58q$&HJ+W_&3os0F(qEIO*ay`jL3b@4qs;RC%v8QH#1#!^0Q@I|g1ryjyvzZj)e6egmu19QCaL%AsPOYjzOT?XDGobm7RA;rAQ|S85kOm}Bk;i->qgkQG_^Wqht$gXJF#'
     '@Z7zPv_{v60NV7pD_Rr<&UBJx=xxCEMD<dSy3kxH<M+AlbE7)O74NUqJ#nB)^^-iI@vVGNzA4vDL-+w<mo)sfth0B`<BifDY~|~#p~I2Rf>eqr7<oP(F@#P&`jyaCenS(@yrXc!nZ7t!@YxF1K;$Mi4_wo@CkO$AysL;)V98Gwl8Cjd1`s(-'
     '!VE7VHOQtBy*vP|PKxU8TsH9U%xqwLh_bwDp=ID1BcLd-Pu%|=WnjW%UWF%=PPeMJySJo5#mXF<L?}L#f{NuQEEmeVO|43)#&bENa}Ybvoz{i!K_JDn;h7#tKFk!826w_mT@zK#n7h2ncPN_dhZEAP*ohkmYoO>r1VM+U**b@3mi%#RgPL%N'
     ';?%HURmgCdMVbH2ZmNRc_PhK_oCPJzOD_+CcgCHZ>{+fgFFa#e0Bm)|aj|b2`LEY`&xqgCUj80Wcly?RnG|2ik}=Q1Y8tm<YGxoJz@Q-=4UJ+Iu(fHK9V{S;|EbQ~QdZ`K7~akY$TD+jq3^0*6j&JHS*~Z63bRDgO|KNNbl!H^bENu;<2^|s'
     'Kkr^ND7z@doHmzPa7|~efe<95F`8t@qAd$3Y<DHiBQ?bgL6c0wP;XJWe8fCD;D}-2N3jzsc_I&k^WNSC@>!SB6A9(HJgEeatb$29u3Rzx$}1KRQ3E?v)9Mv43`R-@%eKPszvb}B+iUGT^8OXg0qdwat3!pVKC3iekbEbRGOX!7F#=nBfM=+i'
     '-Jz2xoeZXOCw_G9f$=>Qj5h(-KRPYlE0a*)<zKi)9In)<BEaZ^M(?8#znPhhIW5VxIQzO;-Wl_Y=RBwL<V9ni)ymhqVK|<I(~;HK19Pkl;%_puM+B8bv|}itI`t708_?25T6Gl{T<Rl)3hYLTA?9Q*?nJ9fnj5twNhXv@q!Ra-Urf=XD^DPj'
     '+R~1t(q8724Ba;~r^_mn`kAU8%WHLVMY-fpv0&6O1T64(&}Dk-AJHn)?jo=r?#hm~(=Sn7(ejCP?Y)*Nv=zp?$fU1m-a@A<sy&CnMYm3|0Sx&<cg|PH0ZAxudrtA4HX}8fmD^GQF;sR+B(fkmih8a^MEuKTTArS_=IM^&xYbuDzfvCs>7!D9'
     'k)_8Q%cn{mBfxfvNsu<csw4u4O6vb*8jRs=NU2xdydt9xjFp?+RFDwt^>f;1*jc!j7L}rXEYoAD7&`!Y&gr(wF(KV0l=vo{3%S;c(%#U_fv&5Tij;}MWMGI2j&DhdE8J+(x7C^}e-gMohkQRl!ZvIIR#NRvLxZsvoBevZ1q)uq9G-kI?Dfl!'
     'uK`~Ozj8K4AD}6dq}8=%8TS#jHCQ2xX?@R~D9?xB-8&VlqYFx&gtK{e=Lb=GTTtJPv=Y>^guX@TBm-0JGPVRUqwkzri6r7V_GM8=n6mbqWyh;k4^!S3%Q%#cglqx7&GWkrPfhiE)~gFPz36I#RNEWNFM~-|Q%3!2``vR)kHdi(f2n@R$TK}B'
     'n^ceS6Tg&JMC4MJQZ$Oc!u_wB?T#Z{EsP1+iVItaW03{&GDH%}@v4`dXHX5lGCP~Icxe@=w#4z&wGaN}ra<C~$dD2#Q|GlAw!j;q3*%zRdoAM_yYW?&UK3EU*HB+gNsEfoP0V>L+Vx7`#O6>bQD)m#DwJZvLZleA-l~OmAkR`F%gZr0H5Y>|'
     '?k?L*+KMQg!4pfzbiT!CEq{^|=?0__h;{=)usgQiVK;!Q2y)Pt;4a~Zb3Oppr+QuLP-#_=<7U&Yor`Y37o|H|aQxv-ZqX;QErziUVFXoh{!1&-izlF5!UX(V5G-j4WA<d~n8Be{FG8}t6rWaxvTQxi9tC|}-9EBL;oJXJx%*@+A&{5n6b2xE'
     'ud>^$eu%|PW=pb?li1MgD~of#gA_>v(rGA@W>_z4g^PQDm0fhh#kwKcN3o?5OP8l6j%93*Vy-z49O=@`3Ps17oC(9H9|{wO{B>rt%KKfjnX)7v?x$Q;O@z&q#TykrlRiGShe)uJCF~V>V#&c9Sxj}y)N#Y5ajau{qVQHR==zU#krK7rptoLP'
     'BobILz86`mN^5107k3%NCXR*E3iRTn+P*9|g7?nq_$<|^GOo%-)kwOM-2oxSu!hqj#HM4Egb67`7gY!1kE$g>v0fEh6W!)o6Rk}lbjK}w3{TJAy?^gexSSb+ga5vLcXE1GtJkaSy%A|-IL8uJz5XG=B5UJx%`+s6MtdhL<{Ow+nK<N0rK_Q)'
     '2QWs=>RIi27-{v{M2uxh`MIU@iWpBxcv&cdn_&V{gPP+91lIf02ZzCG{G4wqRXpUKL%{kRPx#3;tErc>=llw9_Z*Up&c8(`Z=WVEr8ug+_YX>-lhaNfVQ^$tNah@S^-bMG^s@7saJ<w+T^J%DDtoTzja|>bFir*=ztD50*}Q*vU}h@8tB)61'
     'G8wJ&?lL0!EGyZ(x+-`RDG~L0<yny8)k?cr@5T9Mv1`0|eX$PHQCiiK=@cqp5BE$RTxilgp{4UdzvR15f?=jT(=;N=Gg9e+GYDq|vf(VAr$)agc~(?jmg*i~M%E)Xib{oenNgaw$rr%Pj?RHNk1iTiUhUr2v4bmJYZ}*{Il#<OFsPAhbzQOU'
     '8rW)LPf4`L<m`GZxIu@#X}QGOtJ*ajc1iHtiUe1a$bRM0+b{i>2pKsu&fTHPG7DCPgmTk$X;P$uj0FzW_RJ=s>YHhS(r&<t_sW*=fUfPvWfCvumP%(FeNxplp3KFU4IJGcEV3+)+;N@OXje-O=$2f2+9KfhiH)NgBLXxf$7I;?)`~vW#jH?@'
     'PvYQda3|91a$U@}?joO@*W&Bi1&)JOlhRS(I*nU-I7MO@cD7BI#544?Ho_Y)x&g9j0~EGI+~rJWa}?^=lV}9&B_Hsy8gUfTMb{J)GYWt%ZKYbVhX<VGh-N>5`j#^pF=U7Jgtz9&ha;f?O7&tCdj|V)CL^iq591N$r=YzxGf1H(OSp_vIA><M'
     'Dl3dNZlflD<!f|21+K}wDnROzE(aGWs{((mv))P>2|ghi#sX$q>#NuV5njl*ZQKC<B|Q+UATK(sPSaTS;j21#it+-D#*aPT0v*H4Z&Zw_fz1EKWhG-c9{{)-Pbt?hp|EAfDVt!-<u;{cqgHGQEMOL7!>inONU~Z)*HL^MmBdB!kvK4X!UU8C'
     'eJUTd0q8UzHX<BzK+r-`Jz&+gy(n6(6LRYzZ^}j8)RAfIj-w!)uqG+2AKc|Pn7-;jTRyO+kBBT6Oxsq2{c{d_EOfzTcY3tamwtYs!%Db(ccVyizJ#S1P$p?*^(Y}nr?Ay2YnZKA^ueP2M9P!t$5KYn?_h1c%49)9pOk44t$Jwyx^5=m^_@2B'
     'u7-qP8b&}MmD;2$o~sNvHxCb2H2>B5Ci##Fyznk!_YAn=8OI{U#kKRm#2LrDDJt(?MyJu0vW4s~Il5RMVqSGL1w!9yGx`!VlD^}Dj8CqqD=18rKBFHdm0!@Dm!GrSSbh{|mGiUY|HZV-fhUW?J#j*wybnK%gLSO4v_0!2J&z9%@<g*g&&cKT'
     'tYi}}7b^5D|FkDfTu-Q<p44(Y&6n#tfRw(E?lj*ge(w7e&GAK+Gr5E?LJJyDa(Q#!>Rl)!c}!af5VR6R=?U7JsG&v{avp!PX{nIqWTjrvn<9hALOR^eQD@vC*Ub5hg>r_nF~ohdepFW*^JD^=9gLStC6SKLdt>^dpn4dfi)To_K~ly-Cs{<&'
     'DUZTvp17gVMQD5&=Rc!+M7y^y-+^3waPVlua70!8bV-!*|0m{-ICD(QAIXlLcPZtMx~<&Jph*5-PBxLH')),
    'backend/app/engine/tma2/test_tma2_same_strike.py': ('4c5a155e58b4e3f8', False,
    ('c-qZ9>vG#Ry8rzYSmsBlhEXLsc57w5XVTQ!&D3c+v3Ij)d^{XVqGYZlQWfbs9*<}G5c>@KV11JFT>uauL5XsloRi7Tynw)m?|#D*F^b0XIGubOtybU0=`2a(Z;NF#__m1iBE<iNd9;kfyjUmmxVyUDd$RXL{PFMK;kP(@_3k7*JOA+Zr;~8d'
     '8+_O6_xkFd|KrJ<=P&lZ3k3h?s3Xpk<tSd?WQ(bY(uw#-y!b6HM6`}YewD2YkxfN$1wX*|1b>g7TV(0Xx_6V{g%p0r;-{pDVM5V(oL#3yKrcjM6{+E(LM&iSBFV*gk>&A3jBdphK9!{K;7xSP4^6T-7im_&7jDJP6+8*wEpq%Q{2Z_2t}*?m'
     'xrjd{g-GMy;<d;De7RU=Yn%uSmeQnP1<7K8E4#^G!iX>gj(>%7hsiABX(3<;ep%k=idQ%>_-tNeE0L`yFg#6fnyg`dH&@9bCOE)ui6WZAwFDPB#Ub%JPHPCm!A$aaoWW?L>)YqJ$6^%c$pipVz)IlB4=1lq#WG5xS-j5SCVYQFL#*RyAwNBh'
     '#u2>Y<K^iZL60!ih>_i-Ap!}oqSF;80E=5OjtFwuJQq;`vxw;`4+m?-9V&PQykqJ|0E65-{&@sLbm4s=&R;(V6#MCUZ*bK6<M;o-Kl?)Tj}8<{3=Vsht$nEhO;E;B)rI)eY7r$Vg6$>T;BBmJ&N9h!_;2;|FZlD{2}TY16rf{qm0ja^c%85g'
     '0OIr-XCyDIvOFo0EX{d0$5D!?HX>ldx^WrsbpR2f^oXFhjH8tHyE=>Sc@{^438F+46GvcG3GOP+5Ah^LB(X=@?-4lndoKhac#KRy6l>V;K;(<;2FNBaa$ZYb06hibr?;o4l`#$uXpF;wfCq6G=!3Y%G>#_#fZ`_O>E((x<!~aJ7BFet2YA0X'
     'f^lX;4MQFSi8f1NT}uRIy10ecmq~gJ)U}A<ZJ5l5>vSl@>K3*j-52?Iove!d+x2xC=GQ=lh?~2!xMaCPew5$ld((Bc1a?wfEs~Lt*MET@_x9j!7jJX{o#J)j_X1>EKHl`ha0<H+hMg{~HUl>2ci`DI;D3Ixf7$6g@MU;W&8<#_BFe?7X!Gj{'
     ';QFu8P@KHz4S0c$(d2ht1>%SEK)eaW`@erU3k3W=e;0_40ikIO$U9xcF(Ahxj(!8w;q3_o5JVt;y-x6!+VRSl`O~l|UEY*#K8_ZvaGWidz})5c7s+pNNK}f;`{%}`?7eyQ_Vi2~i;K&>kfsIyr+@eM_9pR^|L=E(d-&=UZiey-T{!(`H#~oT'
     '`eSztYgv~U*T6{ElQ3GqM!`Gh@9ZmEK<$r!vH`##3$y?O*0AQ`*Ku*ZPQ_GCaC{Yy=Y9&$1c><n-AP<T$>P}a<g8cgBrW`@cX9VLn+x$&BvX1)#0y}&Pv5;gJ9~P6DeiELdrv$Q@T~ab_kW8!#4jGLb1^*X^)BHyyv&yrlQhPHPx2h$A$5o6'
     'fWHXTUD!MzEShjf!#INZ$=S-~;p<U)>rcCLpvi6;7v0~Y#dVzf9rYRsgAmzauHW`N@8gw{4~zo97*V(~FS$Z4g~|c)@Cd|a7v7*Z=YdFZ@9BGixbrjv_J#sz&104%e?T5e|G#I%$ku|lV49+q;QPkw@c1k)!VK0O>Z@V44pU&=UMCQ~8e2Wd'
     'KhYijki0P~3gg9230edPtkg$Ad<;)U1?=1$X9I)a#EuEx<qP;Ly}*l?;@Pq2TQ}qu;9wG^@mFpR8{p?Gd`w|iw3cV8Q!#5(6;+BK{F=WBXNnLf7G~2BCKlqvOxl*D{Zh;|CNKrTkMr*8)5X~(<4PCT-~(gxe)#);!|s4?(UErmOyTMi-dh1F'
     '^?Q7sSRG&~{lFyanOX|L327X7<n`>TAOTcWSxCTb*N6l28TxRJf<6Z=53nATJJ$OS4|u?;<{1#}p+?!?@4d7XuY~noBp}v6uHwmz6y<rmD!jnJB4FmQTyYGX)t5j5kQ^R#E@|3xq-eZ*cSZ#DafmCtr+d?GG3d_L+4V|&@MqL<@D>XY82F-h'
     'iEn%Fe>wRXhW7b$0goG$&vhChJ}N<uig31=fF7j5!GO3?tORxENg~zFA|n+XW~Q{LY)z0YRmo8{xg`dki>qXbZvfco8Q4|}PRQdt`W$O3hvtrZ$V-+qeh6|Bf0}klgybDojp*$Slc5pD^sL9K-A^aKoXe~D=$HouC8+3F)0$`&jN2#VEAWPQ'
     'b`DCNAjrGNf&Ea^4AeCqoJGA4DC+n31F=77-k&i6A&oy3N`E7jm)5A5h*r(n2tf?zo!1rvm=a*EAV^83`T$<I6-VPM6pQ1yQ^8|Uo+d~DWSfybOyt-OwUJ++ot&O}r0f9oNMzU8i0}B`>(lpVCqH`3APzbXoJV{&kh+S^q$2@{f$&MsX@sF>'
     '53t5mvVviiqEY&KffB-!gh0k_V~Uaq!b;VmH5c5%?fRx&j+)LD8|Z;zc*yK<C)7ssoSDCsRyiWv^<u$9DTzkf`HNe{;)pTgP>s9}<RfAXjoxCPaa-+;b~Cl-@F4NEja;qDx^||M{>VuuH_|Ls8n<cCD%3{X+Cwcom2;rA4jS;$!elA<st8Ro'
     '^5bR4fxGIB9Z|SH{<0{%h-PrfuM2eC<<54i$Y=c~CtZj2HpVRE!C-l2O8_!kp6utr=d}{ZtIlC|E1DR<Jfxp^=H<_DcM&Z|lSshgeY)i5uuwxM^I$0`2?4?&99xm$#P(0Yn#pZtsUVU98H12~;6dkliN4t2p7Ls0Y+glZX3ohPAIC#2sDcWs'
     'CU&eHaPkq}dpS3-2ydGS)Wvw+1PTA%w?T5PWN7@}q-N|%{Zdj{h<+rkTY`YhZ<k1Gvz!%jwi3<^PU2}Ehnl|!8#Evj;3Gc6Sm`O!)=!KqGhh?0Grq&LFJLCHF3}S^{dyvKh;qzDx9B*!)ni-8Mw3C66MYnb{O~yfU4US)xB@~1;H+_$rU}Yq'
     '`Nl`y;qvw}N1DB;=^bcwdZqfN`5oaD`-O^iG%i?cF~)0Pwruo}b$i@KDYX_;YNw6g**Ct!)H&7U$;P;FujY=v)4xP4zGZf9?Tz8FH0iCX@4l3h5Dim<Xyua8AzRX@z6+CBqx<nDlk3TuyIF*(x1V>81$4Rp##M<O3RX<Dxc%hC2gwARP0#oF'
     'ah{u-cq<dwyfu=hOEw|N;ux(FP3JVdKz>%~vNiHAM>lp9kP$}20nco+yUvIQWAVrD|EVjYT9HY;pe3^d=}XYs?>RJ!P4aLDK7e>1FINR{`ZNcDA-w?6f~@3bSBDh2%@1fPH&o<qF%^kX5)y4j!%6L^PYqbg$))8av{*|;*FUXVi9h|tp&1B}'
     '6oc+a8C$CAXJm;W#*lI<m06UMiyL6779lx_h>!qXs}GZLXq_=@uHnZcA&AoM%jFv(hYbA|9J$DW9T)NJmUM(Eup(CKSpirfXvHX=VvwxjbW!#Osp3xEO^e+ON1S(ARk?UR7+#jtm~~g#%J<?=V;Er;hefhPxASrZgCL~jDBZM&m<h~Cjk6v3'
     '0!0vhiP1FIE#$EQ;e$pK!c<tk6j{VIvM+bHq7RbBM-C6(@yeDK6{iY^P-Dr~=`M}{atrrkDC1J_<7%BL_0ZB=Ig+7CDX3H9%T_e#rab@RG7#tMYk)J$sLofRL{=uFJY)(`nq(fw=%v0Z-OlLIMqSe52T@B*vm0**tq>#?4uVoqj$sQdwnG5;'
     '%hC+_1~A&^HN1%ydE9AXCUM|YMm~8%Zom)(k^{6T1!oG{1rnU?-bdKLHjU@qqFLoc=v=^BP`x#zpL|a|hk*keU&`;AlZpoNvtGat!k=$KGG_a51^%S?2j5ih(Od8_`mloDWgvgXeYk8OsC`H9IH;gyeg%I|So*LfG%P(QlGqHr4X+}}SOidz'
     'LyPbakcAvyFurYu(#P0F1KL_<NX;nrP_r~6%@p2cw;=ppENo+}hZvOgEs`kcV!_JWM(UtZ394mW34mL5N%k*{z{(};Xxg){{8@Q0e0)|$QZ55}lVd5D?6trbjoZEQHgBI)m%aqSxt$*yWzD0}>DME(CQ-6KQVw#88D0T`k^^^HL++r8*9tRG'
     '6e-3*Sn3585=1B&MA*c#wZ};Acp1UEv6C(+KJfKpRy#+xc*Y@y9@+%9*k(AR7~tW7*!kBJ(_@PskD$RrK&WP;))w#73nLUl0Yqd{Du1TQ+yxGLZH90}oT4v_=(f}uh7{e(Zc=h9MHP=%luNBMAkGV<&gNfUDm<nY-Qbb3wE_e&TzrlW>1M~1'
     'O+w<&qCY63JQ5cvD}a*CHU)>wIaQrjRYKJ-wfFfu1E1^oU-6h%D!dQxfXk2YJD^u>(QE^8re+6kH>tVw-VN+{-t7GO`Te<g^Y-)<4g1o^qo!shX*g8hpwUB9$Ib&2@l`lVxkzOyS8hbCaJHo&Jv?xjjDgdUPux$%G0>MB%>dT}nMcUH&#ksr'
     '!ma^gA8WE5(;;)_4$^)j#i)tCy`A;g2H-{H?@-jlIWg$)vIEn&WW`eoBvl!#AS5uHLZ0{puT=J)9s+wP;Q#FwbvPJ(*{H)Vq*88x=t+AN@qHUIH?3^kfT4BwU?pm8M*{4mx&}XGQfLR|P+Y}&;7ID1#Lu#pF}F+Y5|qlifdKW-dnIQ;j~_k7'
     'VQflnFzy+CG99XJFE@#&f8MS>M;5ZX;Pr_{P;aAz(un=AoAF`ZE!_e5W;9x$KY%pD_N;OPSDcubP-K~y#y3F~St9f~lVD$Jk(!EG@*Aa7OYZ_x+ak)#H4@>W6o&U5g1e4K$lNZT_b)k0X<<`cG}DONBJpiJsT(-W23Jx=t{zIU3YyJ0Ce<kf'
     'Ynd~{<QwG$Q{4xX^_%$(DE;)NuP#(#g>^LWl!4%m9`3+lVz+uP-9Ld;>ox})m3v4hD=E2YAPiwz4QtAvBC!}lnRAD~T{yEjYiYYM+!<S%)v5~9*h0RjWsoAcMt`QiKM2H&1H&+_?BY^x;#ItuY;`kkngJ>mE;M;@*oY>F4h1SGX<lkPj2zWX'
     '*M%3n>GYO12bHE(dN=S&e_w^GhE7C4f4#<{myA1!`hYY<(Ql%)H4AeXfKH{WqHpbzHsr{W+w4rlX*hg|kCn*tHP8>ky<ZCh#|>#n!x9su=UGaiK-Ea75YGbZeiT-!h!H9107Mfh>|`N_7XGmw*{g7!kDIxUY4AN54=S4G7tvTGU{PVYS!d~N'
     'SKRXV`zU`<4}m`~wxgGHolz)ue_*@JEY8=2C!<oSiOVc17B3Cj3s1Moa1^g07F7n&10F)V$Y;pj&_`}dFyXV!CzVPXWtL@=P7A+;!o}t=VuMS<bUoy8to8Yg&W9=n);tWDEuRIP67wrqXi-|ota+@J(pp+jHv))R;zJ{O@#r9^$!h)3m?`PG'
     'ddeoQ7MU|GG22R0Lb*kyEL1UA$l5HzeJ->zGr044uIE6h74YfP?m7Ms5%~^4#NKi<pMW(hlm(s7^(h;v56_OpulhPnOlPFAhnQnzA*>8*0{3jEv+I#kE1h8?1tm#<UW#Q3<%JIY%?dj0PJNx;-%ft~>xm4z5sbPRAyFoZl{r*%Rqy2HaVO$r'
     '_l5?lL)N^j=tq?GfR3Go{X<UqTtuVX|Fv_k+?jVzDb4F?eXUPX{ye?cu8$#%9*qmi0>S#yhG3<ky{h~gqA5pmOG~ZQG=@v3_^#E1;_+PDYp`Z=T;S?cAg)vN7EO+OUEmQ{$z&3z$85dmDxh;URi5O(uJc0iQCtPEv~j#Z!44bF1wt=5O)tX='
     '*IVWDE#upjYTsmhrNY|<TWJ%slxUVrjAA0Jqbgy3;pOpS;ay&Mv!V!-iFeu2DKvo$vXQf#=7>c<A@KcVnxK!6L;GeSkY=efPIbV0x>jn~UOH<ghK_Lpoz%T7^&0D5?Ib5y+w8)lWr#l=)5;OY;2I#^C|htarji7OcflOJ#*p2y@FwvhF3?f3'
     'r>dEF@yIFGaj{O~{MZ!r>br#M>WjSe3;6NU936%S5(4>L371)=I-fd~P#U7mq!zO%?<0W1Ea68~c1izI#uRB+tv4`uM~FJytHNGqA(x{D<#fzqtP&cX5>o5zCie~403C<uBA+DV!e4g?H7E&#Fw5^?4adc0IXitHUmR8^jbL7@?KObCu7DV3'
     'HJbr$OuSksLjm*8if-#5SeLO_J@t&LK(80YG3DZv**wO>msK#~8l*zml6)`(N>2s^NtHhXZ=oR?s`OPQ%7&OMP9z2c`HX}F(!2W(T~c5HYf46|yfUAI_Ln$Po9JA=uo6#8zL75^c4@8%k3JK<?t$&+M$t^wu=ygK0D+AQgu$JMA}cJgei5Dl'
     'NK9D{_A#rN?ol!}+|C#33gBO!rEtkRqhw_OM>4z4u5l1zz4z{%rB-2`a=syG&+)2B760DI6j!WU$t10Bx%wWUP8`h>uKNVRG}L!gGljD00XeRT3vSClw{wIzr=h{#-z__Rb3kSF3E+!yB0sCAxFOAECKtjFl#Hcw;mMjPxyMcUDc_H5W4E5A'
     '&tRAGLUl2ahKQBM>IID{^=xB+c2qvl$E*(E$G|Q?y!V^+75xga??=mS{p0uls8uYpG$}H&r~pI3=rU?J0CzS~pwurK#CS7@vXo{m`GD!v<Y6bMla1De{|^~}1C_=WG!1)*w2T_1a#nhUUMc(VlbKS>is-bAno=hU#aqbYb%zBWzhVSG$iN0R'
     '4|G>#xT!9ky828Tzf1#)l_K`o-o<t$$44a)O^&H@bIGbP+r`MF308T_&M}nmQRy4gI$M3mWXYX9S~bX(ro+H69f)Vwv)C;qyHVW&erqZ_s`wrY-bn57jEswp_{*_?FIN>&ssFi^J~P?4qPS><W!qklbiiHto|Jt<uB|jqXwy{;UKL=$-m0v>'
     'q$p)3HBOL)#_s+9@+9Y0F#EknMw5Pg<Uo^c;2vvmOYoxK4h_hm%-4)CFlyPDhUYIeqgF20p6ql}fTfColiy-^8VqhTl2+U#(mlyF>=}IC+7>tb2EDD$z|s!JWJISSY!;p8vWv-*{o>@)Y%Uvb^g%q1Y~K`^d`Q^#(Gh2|af(%pDpO{ZCWdnx'
     'TH!CVI@2nmo)J&26R*m$q-iLG!{q)n-ViNqijV3Z0)&tc-FWFQmavt58MMRr2!q$e&pnw9UGle~i#;j-@X-`wUAR#m0d%-CCGJ#xsm#nK#jn9+b?Sp<V5C*<iHUncJS5Lk#V~HNHH<pcB10<?01@=~r84}=cxJGq+GLdjH*jS%ZBmf=YFqzy'
     'gOW5bgl#hwYmBQ=GQ9|t6}r`h^7{_4txAG?XZiN-8ikxCGY!_2Xlm#j@3*USB`QBw{X|-`?Coyz26wTuA)#bZXD6@U|NJAU^S4|qX6XIQ{D|$9+UOm!gZp{`s#}Qp{x;5~Q-L@?Z84!OQ9%B)IATE4opyfn4ZZTLPI=<Xr-;uJ+$R-#D{hYu'
     'RfL}4g}1TX!6U$-0|5-a^LMX)dVWS8t!#o;p?CWBA1C;;^zaUOI1k2y|HI#CG^VhD@Ke7>UV8qyZgXM<pNHWh9QK!!+Ag9upI@CsINbTWE&vXH2nle$Js6HQ8S%WC64-hrH(q&7yGP)o?@xcEr2y84Kq7GI;IMbEU3PNsTKVfRmLuMD;a`7n'
     '(Cgu{VM%8ET-M$LhVeynH+0=1TVN%h;3yzz#Je@?`);2bd;M_UJ;fl}2VlK30AIZJy|=H!e+<x4!;d+p_<(YNCuXxM)pAF5H7c`toBIfuZi}0FNL!MmDSDPPb_R8q1(4hoB}IEkM4mInocj)xD>O!|xg#YrY)CSf2w`TJ8_5Z-#Dpdxw6p>#'
     'dOo&wxI0XiO(3Z%oclfQJ7%#bt~!(amDNsJ{#=QGYJO~WuNoSWN~&R(yS<b-cxJbqm$r+MQfaFFZY#MG&B^Z4v?NO6B%7Wi&qlW&sK2l|TB;Dmk?(FHm$56IMyT7p$CQ}i#$q6Q6HF^F6!5n9_rgbYmNPDkZNv0BS}bmL#<P5iM}9Puikc~w'
     'l{&HqvocVVTz93DX$<t&GnF$f+22_`#i)OD&{Q~NQUo)1q=`j5Gh+;aIPHR*NaGu9&(g3FeFyp@;x(_SP4_*s*HT&B$;O4V;K-G$YMEc$lUkKItFY28dGoF+q*}Srz;I@&3fG;hhsahN1hQK-+h_o3%-7+@S@_eKQ=E5cU1Ot41zqrCHA5$8'
     'o&8b2_+oQP$l$*8@SxsCIT<+#JgyqU9xc=2o@?K^fNfaiZ2={nN;`^FprBQTaU)Y|sv<{yvt2b{QyQ|&YTMG^L;Fb05849o*|B(0^>XsyeyffiIC2wTpxip$DM-6=cTJqfVN{n|8{0eF)uBwP*XGqmzs`Pdz=D#EofoCwFJmW~m99J#VA^M#'
     '5{RU@<dhW|cB<A!*;&%${Xjs`OW48ZvlHAA8Yo*_zSV&4w(+o<DQ#y%#H;(xj+$i}>jvMdyMIz}P=Yw)6{ehJ*BAj!WlX5p38OTQ7q_d}pLaIA)(u0v8T#{1tL>K=qzN_L#t#P0>VGb*;xs_5X2Aoe?|=TQ5=K%b^L1G)Rc_-B4x0*NO2N_&'
     '8{AT(v2?YO@yw~Ci`km_ybSWqjdm|6(k7FIjw|zt1Xj37Csf+yWvo5L6FQ$DRT>A{g&49%?}bjvlHK&;qFBVJEL1swOh^o<WS-b8Wxrf_=<z~vdr9dXn6t?Cf9Zm=wm+LwhZSj@DhDzP$&D^A+3DKglt(?Y!E!d&3|$TX7_EyBw{$M1_2{i^'
     'YQ!W#ptA0J4w?F5(5Q#)OKr>Dj?nHLy`eaWGe9(M$#g$FbR#QdTx)1F%uqe%jd&O5i2x>{0$HsSQEYZ&i&>k*=1eoXi<67zeqLS3?p+O?O=#_caWp6$`6osm$1cT^4h(8;2Vh`O6S9o-&R8X>MUA<r<05kE6I*8Z+)%;Kb)k9-sV#Tl#*R9<'
     '&7&wz>OzReXdYD4)!jP%LBRW2^HM4WzoO!Fs!S#X>sxlD_e)OR{xlyv#OEs32YuAe_>f1%5Q*TjWFIhcCxCRocI_Rb0L;o0G5GvY28FPB6zA7aPI^oX0XA@!6-AsH4cUMtnDRz?m38Z2szRd~Y6(J`ZE>wVcCC|Zt;T3_rP3pg9m30kNXfq#'
     'AFZH?6b=ZDBwB=MFKRay-C1UnWO^GCtzns@9U!VV=d8b_OQ?+dQY4U%L`~t7EEgaNp#ejipk;lNAZ#rRHwwhI0;j)83fYpCm=fTmyVtYDwD)$Fxf*HC%tY@-g~WX$cmzeoVGr+!!C>{;64xwtsdHeL2;P_`S_%w>P;M!3aKJ}CDV8p|h9;#z'
     ')TSvlV!If<HgSuo81v_rba;o=2=;Bu9$cuTFt@2RpOar?m7aSTZE0y-(HML{N=_}UCY2(#K6}*css^dwY1{(ND%#v}-#p04B|-CS8CNYKK|Z9SJjlt+AZ_lUUlWEp`2c%^yng@lo3|g{sn#&{Bm`3fGIL8Eed2a$^6{}DBwu9;P0`tnl;Z5y'
     '(1v^t?PL(sT11n~IDxCyE+mgiOO5h;H`CB?D@ACTTRDYccS>;*#E#@+HNM$}gqlvzs3YH!j?pk0IvH0hhifd$*wTf&+!7_Rkw??0x<3SoHI9CKP}YcQ{Mc}CL&;q`U)n-%BCa;1@?GO;6%^mH$i*x%ld2D8AW5GN>_AJjZhQ8`&ZkjqmjOGc'
     'PgXhE=Qovux45f0{NX&c=9qEY&LsN>-*YLy+!aIXb~T#V(0s0Xc;m39*UO-uvOpr0fyVr<Q8U?+Yu4zzL;TyZ)!YMG$~iJ!?9dOI0oN(JQMoNTLae=&^u!h%@?4kH(c4238&JDhbMN<t>g>>zn}l=>V<Zr^JrdLpM{rvj)EHIwbEXKYbScv;'
     '_N+tLY(v=^0=?+9qt=pXc@uUG0p_TVixS{wud_4-Q4er9S+BFT@9C9$ofgNpnR7;Uf+zn4&8bl|DWfsm4<XOX?jXR9j&_LuRhf+D-VTg2vnmk5{Tfq!T;;j4+pusIKk{)tB}=8cM&_$c^>B^c>!^WaHR)Y}qI04KS=6Q|Dc?*=L-X_`#l_I)'
     '(9FCjNsv4BjqrS0_-p4rY7Y?=5!rEi-YAXN*O;yXJPp&3B9_Lohy2$H0yvK<s3$kHP(NS^X7>@@Q!UTT^WrMqw6<yFw#S=f0J)qLQh+d6#70KAwdvDrf%%Jurc<f*do%|)E8}0w$bEpGv&F<~Zo}uW+G>@YR*6w|;bD3TprBP$&+wyrX&#Yq'
     '2r+yqi?R`zHgC#m^`E-iPa9-3PHqEj1?@;9FP962$m&<9lb6a8myQ}K_7d|jL3qXC9Yjl~1BLln#bUL*4l7lN%ByP9sGS<qqa6@cx!J!If8o<)=FNc=g?NuEE$6nU_>2=eD@|Lz2pjzTN`q!GC$)bn55<|}4Q|K1N`j!<ck&Po!rfk1yBUrS'
     'I&ILZx#w5O+#aB1RQTFwC>w_Zhc8$4dC5z!D>_B(=tXUFYA#iu(pxCk^I^(KXV@6Ah2iTt5KfD`s;H>;>B{36l6Uwq0$w~#FtxCayvp_}kEq9b87^p%=@6<lxjGeHb~P}L$hk4%V61vjMYYVhOv{33%v2E{BdV{kMLQ8U3LI1+@D@BoZEw`6'
     '@P^LuUuOIZ!J-q^De?E1CF^xcoOfdN;gPU=#}4=Y(4b;8#PYzIM66oynD)0%_lF=xsA-%+g);AhLTSc$svF-r0Tfu=>L8x%&r^Id5Bnxkc66R1!ZggAc1K*P&MABhWJzt+s^4}8VR0K5EcTDmA}MZ<X<RBvSv!>iTmwyiUAA^%Tkx`8TE($>'
     'D-KvKEdzo<DN(FcWx(8s0s7Ae)S8UoDK!rM`k>d@ayDQ!Ie$ZgkX;Tn+O|F`&S@;K7JtkfZ8p~EV94W1S!&j-o#CqXYTbs2a^MA}ejyC|ZV>kE4u*=vT5EKMO|E1^*|lf8zKbmyk2S@gDSCgdGKM~@g+3TIBbQ~v+(;gr+S1H1g+a+#?Lc37'
     'j?`lsJKMau1VYdjni|6b>v{eD-7lvn=O<q0>l#Cwk2*DjVX%me`fK~n`mpJ(&-3NlWToy?uB);oP(;!;Jf!=+jny9&RzDU}Pa2!b);uSCEOnOcf<(?nvTd=5vE`Yg&Fq7NUV#fe8f_XBO{fB%q4GPlI*=*mM)yes$;DO9IND<P)OVQpt=3M|'
     'e>zn!ted$q=SE}?C#aMGg^)8g_qGPU8V<*+Hi}h;<1vca)7n(9Tc26&2-Hn&E=}78;C0cL<gd`^(bCj9b%2_di?uu03HEWkrH8%P&@~YuNUX4J5a_}lF4<X|hsSHHrAd$koS$FuYsgj`s<e6Yrq??HS0Y3$43>x2a#Y0n<FLJH8Lqklsz+sP'
     'aciX&$ae3tJhZgj-RI+M7UfNuxfL;jAj4XLFC~&6t#NxZ3;qAs^Q19>+=*9P`+DzqR7q2x_f5Dtd!z#?cE?nW<mF)m<&ko@D$;^l<1-&P^mTDr>Q}qsuJos%>*&FiXTheE2}rqm)x{5lqwAu`Qko^et`s;Uy6t2C0<3lKSPDmI98^$st##Av'
     'Muuw-dlivu1c@v6oS&=bufO1uLC!Td4#7|vb9DTtv+!ZHj`LhQ(f}!vg|uoW=w4725Grn`PQ%qFh4JBhc-p(}4pd_DO>`?@Ytu=Ky3!iHxRXwp^|kKkW@IMqU{ds6xDV@cHQi5|Xv#u!<as<XTKK?O-~`H37-G(N7?S1`hD+F#FqH8Y{Ms}n'
     'WfrV{Ory`HA$&SSZx&1<l+z2j5Y#y7H?U7}46LrPLD`TZkcFK=nW`T+v-X3!Uo()TY2ZC*F)6H3`8n^VX;-c9-k_XfeOpn;Q^R8te;UWDLY&Y)3AazGxV@6)3YD$`o9<W{?mW7@+NJ5hwvT;VXMOYP?dh4)9;co)P0o{;h`abtYc*%sCVHj5'
     '(EmyAaHHvN=boNA`Ee-j=z_WA{5J0*{`q~`ew7A*_g?`OpTB+g!^ww_?@!;5Yxp_4hQ;f@oxJ|(O#Jfd46W(T-v0uKw4N>')),
    'backend/app/execution/test_same_strike_ledger.py': ('476af25afe083108', False,
    ('c-qx{>r&fTw(x(RLZki>Ijy*j2}y9qQ$>iA<_m!orhC#uQ)+=_&|piBC5JF6s?I~4Cp=H`t=qmyGB(NdsX3{c#=7mx+Uvg8TKfm@JifS2ve8fRZ1z*~CAnCXX`cO5CPf()@id8wa-Lo%(IgpNCiC{}cH@VQAH4th@Bf1TdBffJgJ^hiy#H<x'
     'bvxbXoz2dsdKR3#e)9C`)=Tg8;0^rP4CP0+<@vjrm(NGZ+{?#ao+Tdi5tqs3tyf&-i^<5#^3uDQ<VE7e*{zqCSMaKO=TYHJlFP!oxk@tc9G<~&F0Sxhc+JBhdpu;nM|WoNyo4Wd>0RZMQQ?jAIo-d3OKAV%B41=>+xz=fE-%F1MV>)t7p0dL'
     '-aLs%-gur*=_9y3N}$*L8or0&d`_q_7{VmINU{qYz-<BJzk!jD%sbN@K8wvfq2V;c*Fw6R&jcPc&I=8LbLcUK)d4t-z3U{I6$}jcvnUaGX<6vehA;~3G*-a9A*hVgc~Qd6;s$TU0KL4RnN468$q3;AgP0UKLzIA+K$|0&`Xs*f&gc2!@(Nmj'
     '>+zz9CvE7*qxS$d6AL7v0YVAWgiFGiP=*7I!GD9Hz+gbQ28;3JZ{9%R-7(B7nYTjh^%~y3xJoXd-G3zWd~_8bVLSRem@AEBco9!xz=~p$mmz``Rx2au#NNBKOr8{1@eC%amwEsza_e2h031Mkz@)UiqNSoq?e6Uz{c?E1$N-SJjMJ>(M>xr%'
     'O$5LIQ1cB0$6NH|WbX;k#JeY*%@-Z_J?`!*1;iUn&tZOoaj;@DoPN*yHJN-)N}Np$FVPA!76Ry#QAn-HL<AwIA^2dC0Wwtk-}Jn8yKSR%mY?UNTj}@$dIlUT;KBpUI8Oi>l9%wh8ZhA_^#3`Yq$3$cVP36v*X8Njiw8YVfdug@gZ>C{#9-A8'
     'g9N5}6$>-~6A$)(9U!TPgw>NI{tS)4JNTh$0GLO03|kFjxXj_xJTn;XE(or_>aC#8xzBkr%jYGI93E&`TtcTWaUd|MQut7YTrA~ps{?xK(bS>Acs^1+_v(X$SAcZ@rMu)9m(FObt#5nwV?vReTtPZbh|l2QG?$<&gflVNkyqxU__hZ#@W#+>'
     ';`wv~5Ne!GCWSXj$Kzz~SG#@2Q09>XniAX4e2ke30Ipnb)rIe>HK5Ms`As4GFwTS-5;I;#Y&$?~OjSh!^qPAgc0UY`p?jEzbU_S@2!+-c|57(@4^=8O^jGZ>$cy*}vQ-+}Brb@5XC(`o%}z(SDN)T;G8qARjZ4Mq8Ei%<@L+u$%r!`dtP1y?'
     'u4h9OP?{%6jb$Wiu3#7jlr+x@0CAlPVFcCog?bcJ^f$x?sWBoSXgF0E#Heh`%<())aP4zg<!T2=4K)98zL<L>M0tytfw=OK^w=;>d*q}VOzTW&XWIc0L58ItF9|GqG8uaT%CpO~fS~{pd`^>_77iWZlmi&&3lLu3`EA4cR{H}|fUmC7?2_;u'
     '*3SZ5&uAsk1|n(o^XH8?G+$&a<eAapWDz{)Ojh1BEeh<Al$)4&k{2N5Pty!UXu-tc=oXV?T;d2tm@cEEZb#7(;=lR4Su3$<<pu|o3d>@7=7=thJg_i!!&gX#P1x84Ws*hLD6b4A0IqSq0Ng?CwY7R|M8~K(EvIJCUp<E&;WMB>c=<^JsC}!j'
     '14l7q+<--g#sE{QEddoV4KUR}|9MV-T{cM)V?2IIn9nL|jC>a{a*`uHUFKfk7a&whza{id+@(HvO;<6=CBTcGNV-CFA(td%Hh^atuAA_zGS90GZ&x`Ew#q8Gh%cp&xB#lQLu7(NCDCd%3jj-2fgUf4d^#5`zNohIoL6a-7T3gU7C>+swQ#bA'
     '+uh95vP`mG73|DqdCJx1UwEj1BwtwXVvt))o|e@Qc076>(X#ctllcO`lTB`k**FBq`Z(g0S^WjKM@pJVBn|5kYAv!zJ@4qv8xLsyA`v1g5Yn*Bs9tLp8n04GyU(}l`VnCIKl5`U97fT2K21jU&`B$SwNFTOmOfrKGJZqo!Z&z15Ijp*cK5kx'
     '6F`)6B7spdNdU)5`OQd)4_SN?mn=b+FBdv^KTE!pq=JOZ&~Z5s=K;FOmsvWmGMeXrREjNXsKXF&0GD}BF$|vBJcVC5sE9?Jj!4E4*8`p-yq6(BPf3SkR00rIdwo%tRK)jrA#k*WEXc`lR=7r54K5hjW8f14az*}x71-%boR&)FRlD9HYP>*c'
     '1-*85dYjv*GU1OGp%OZH)d{8H&F$XPZ5P>KY!e$zUJ~id=WJm^0~(g}j#d~egF!1PwRzt(i8JC2J%VEB(l@{|na)aHL!c=(Ur>gI=s%d3xY!JftmZmkR?ft+wNoVyw3k?gJXc09uPJe2TGcDmj1aD5_rA1T36qp<0MV-jag`7PH4v3R(G;rv'
     'c9{i;QHb^x8|Q=*%7RzDYi&cQsksX;NpbSkp0+&WAW(t;)#3^9cAVG^82tg0>|}z1oB!g3W{TgWEC#0OXr#>4LR9~jrN<gpj5O<4#{x3z74&_LJ_1sAnZvRfg*qrvZqFW=^4>5^cyY)o=2s>;s`e=5<)Yf<wx=y%;v@?|NTlmqf*I2pG5@%@'
     'Mo<!f8TJ!0x796xT_$wG_z4eCj89>ZG<+i_i*&>s&v<4G1&L!OP|mT+fPpM60wXg`z963zyJ$8;<DIeZcgakR=kpYKMi)#GQof)Wts_}ntlG0MWzt>AL^gPnqw+<%SI?+)VgkdOUnGn;uvQKiWD3V;)xMs4)(k{XvK?1Fjn(3{TFgRy>n1L7'
     '6=5oid9uto(cOGeoe!%K^W>rwMpzip3b<DN9$4mZ1|5ER#MYzIk(GKpO2i|>`fN#bQ2>G&z!6#bI7}cn5h{Mmc(JM~TxAH|ZT%kfFGP>nPHazE`pT8WZ<-+?eSKQQS(%o%)WB>Ga-5M@>(VSM<@IX!&vf@Jb*^GCq}WF#{F0hDN8-vvMAJKp'
     '(Vz(uE?uGS^Gf?fXvE#6NyAh#ajPmytWL1n^b1Y*Xq*-CElG|99Ukl&AaY#;a^(FxMup6q0n^B{Ew8wkr?ay731oLvEMRy=dv^P9zj``FZ<Ci7>R0h;0*!6y%Uk`V1ObSew7yQK=J)LklxE@rBOptB<jEs-9nuG&WR)@h{1^Js=#yDoUQN<-'
     '^~DFc+}MDg+xVcJW}u;!0q6uU`T!pWQG^4DqE;JlHV2FhT5a_Afogr)J!`c#@}iw&pVN7swTq-2CF6K8DFc7Fw|np*IvEU4qW4Fy2Y%@Jn?MRY3V>N#!%U5ZHP)z{FOU}%-m4RD>AxRfwLir@Z}7C!wVKQ>K}NR=Sl(H5kx!?l@d>cVNEp9&'
     '@NxYntD{WBJspifFU>*Mfc6G&9yH2olS+Mw67Bjfyy4(`nnX0bPD>ahpdkDpwt4dITbeY#qB(i*RUZ|n{^};<S*pHe9V!Ce42Z<-k^^n;7}OCE#AQTYO6$p+WvzmZFitOPu$<&Ea%6<$!J2p^O_)a8V);hrX*L2$L<8A<<=y+Qd6Z;Q6^TJd'
     'x{PQeg-~+%;3ntjcT^411>igj$m6|`jn;TEVw4~5t~YVidSRy2IN5^O+F;LH<6rYAr9q9Ds8#c{qiLMQm%K(N!}seqIXVXpG$U34jTI5P@m2fG!6NH<$jD~jsx-VY92}l_eV~ta3M>wW7PP#F|HC%D6R>PA=kXM^7m$LJ394?um*aEXj#7#='
     'h+ca(EC|#TE&=;tF|%)nIW##<VH8N5MH^i}hH6oWnTM;Ibl(ot&;sE58*g^^0c-o->Dk7|(EAO3`G@;&PJZh?|9`uOo$c=Si|x(_V*Hic9lX7PQehZ+ul5gL?;pN}U%wn44|ZQeGhgpQ`ag)1l?(BM_f?U6k9J}4TXRPU_%5`)Q0%8^*cjN@'
     'JvhMree<&4^G^N8{u#_-k%BP)oJ`=BACJH^@$WYFhln^z#0FaI2B7}Wi$2)X;xp)PbpU432;Npwx(yal01dP@4v&rw;X#^}fqEE3qxNkQgW&`}K#rAH^b2@m=xugG4@7kNuQVIyeQcqPp8!!!XSgyE>i`j1H1L;py?B&uqaL*7@!oNp-q_fE'
     ')kdaim|Y)K<>~ndaAA~Ql!02Q*2eIF-_*=jc(D2aEutQPk%`^N4_qIB9<6*Ea49Iz`1i^8@3-zYHa0+gpiR061neXS1#86b+{E*&X!SO5$<r~mkE)_z3<ykEB6EXZ!+-NQg_RaPt9=9vfDk#J4A6-Y_?j?jyBxa%6@@-b%Edfm(Agt^Au4#`'
     'Y@LzH@W}%bWHG`SUE85IO3FB$^nG6@0D3vB^w>ZB`Y6Blyhk`A+K?x8_0jwN;qcMjnfDdjxbwXqJ$Uzb!w#PO&HKtt!bA9!e|vuc`t!w7Ev@#T+m?cxdSW0%L=2J{EZPwbx}{cueSiV7>P6A_f89OUe+|TpieDe-MCJk?AMEc94u=>gvU~Ci'
     '&@tQse!72hFnAAtkwf51EbxZZ+9@{*L`8^&O{#9mqaH}(zVDxa+P?Kf0v4vp6g4i{j<jMm(ESF|stq5|hp$fB(d$>ytD~cLr+!)ZXE2CPyCZ#!L6f~weKb-9yzUT@YV=_6`t1PL{{mOsq7U6jz@RpKQnaTe@LvxO1}6jW&GFHD9(v)g_p&YP'
     '>Yt#Ro0ifqQ`W@<7)Q`Dyw%)c0#VnMX;tn<$AdS&3<s~H;b3rBdnn*-FJ{QH0ze7?aEQFMkG%Ul9`#RQfs^?h5uZLo-wvV}QflC13kSQy6BH29yZwWM=<w+8<^soQu1=2k2d@?V2n6C1Y?N0gp~tlL^{(X%5_=nCS2)`1bTWxXDLiXmPV(~r'
     '_=VNjxV^|GX?87ND%9tz<GnVa_CQS)Nd@>LP4lyTfsTd#A;^L1hqHVZ_<07?F;7wF0NfOH!9O!=#82W0=rM)454am;C~Z4ug2rUmGIRP=f><bSr+pB_voHP44y=Wtp<O%R0=;hH-7^H##umK4dL8Hh?eR7;8PrtLks_%mgPy$~``#uqlbW6t'
     'Sihrm)F1ovuk_KK9~!kB*Q!rr<`+>U^nDzePct~rCw=$>kHHws`kNtn*ZMvw66D;C$gR<zeF-;~=ma3tM_{r7N+O@NXtU-0^pp3j<2{D|K*JMh>N#O<Ig?Ae0<@*S=ws~1=S2Vj;?K9~W>lpAO8R&K5A+L5hs2X*XA}q^nDNo!TjJgb_`d<*'
     'nO6^gJ~~E<xCFyzhETLXbpiNQSokHZ(w0{i%mqnkL)qe|U)7dMkK-inkel+ZkAowj6aVH!ziBQjoqjEP-X|ir0-%A&)xgm-VEiGlw!ITsYrytj-UoZTVD0|>=fPnOPLBv6kGvCn_yl1!IDmKQ$KmUi%}ud^;{iE$iFbSZL+|hxQ0U$sAN}&d'
     'd-a=i>9^YBq`bI_Clk;vaRpHEAmDnttS$y%3A_Qz8C_AXC_;N$DV1R*u#EhQ=)UCbSoV_w#BOB!rWOa-xFdC$YxoxBf~3qFjN4&|$FK%{;vyS#1D808Qdr3-3NY>=^d3LXlG0*s#RA9@Rzkn_^<&Q?4gpGg&wBws?po$;Xrm1cC}xLkxesAN'
     'q@$Yw@Jyr2vWx&<(s7Df8;u2TAp!%Y%t4v%Kefh%Y8<wQbLxGAv6b?kV`0LKQuI5bt*O1=4mkqHFg+rpQ@@!lJMZ#L0gY#00^+F#2$$+pm|VeHEXX0ADR3Ad1GFDdzd=Jm0y)4`r~>iS`V94x%Tx8)8N$ZCMAZ&RHvOFV!Y9;~0wSXdKhq9+'
     '-{`?isf0+CZxA)@zWUX^6#g`=a%Fv61}E?d5(Jz24mwykAmdUXsX<ei7;ij9`Ix2Mb&V|T0Mtszaj4w>pyPVyixhpqX<6lA!$G?mx5|Cd7kx2n&U;m-S3qMy0FZCAuM|S9c^NC`AA{qg*FW$2@OBDw0cNY;?ktrX8h6tyLJw`9e6q?t+@4;K'
     '@OLnqC*$->AMMub2;cQl)_FesZ2z+W%|k)501+Bk@RRAE2KgykYgrK!-;L18j7BftCUcOPC*M=fa=9$#7yem`L_m)GA3JFCqA6vC@FN&!z@K8|QP)cSp5Iz}SQe<KRTR+_ntZuPW+f_hV9sU7YU94}k~&%eCXqd(<JoOd#<%`&{f|Kz$rK{o'
     '4py=q6mIs#DBYJSnhiG6xC4Li@x%V{0M%+xmP63Nj|aaVy|ZuZ9USewi%xdmqeZUo?jI`aPj2YTs;A`F!AbP%X3brqqGSELmaTTP9j32Yq4fvv_ppr+RIQGAh=Ndw=f{sxhQVV?aJlv>Puo1bxw=IU2qB^2CTh6AQd;fV1VljutY{LEo*8<;'
     '_%|z~5E~ksL$3o5l?U$AlQdHgnbb%iT%$xqF79Y!>L09}GQjodp^Z?r5c2n-`dZ9+_A~fSFnTTYIe3aYokffGYO|c8&Jwo5B(l6ABwcTO)?@tCmMn$<B&Y(}@#?(Mru89?Wdx1Ux7i!H+u{*fh>9y2jK&}z1s@wdmZHXeXu%uI-@EJzv0Uoe'
     '_-3s7&27HEjGGdTuOrFlhRLZ2ekUZnXJVpw)6s-WVO#@7X4orW!c8jpi>Vd*8O{xwLB7k)2s(p)a2lWzf8f(xU?M>5yB|LIpvB;ejO_55ECy+rPjFR$b5Q$@=-o2NKp=^3uJR^KNJr>-JLR}1Vr*~PZw>|k^8MFC;eHr0*hl;OU#wwAhD%jU'
     '{FR&x<~BV1xPqr~ugT4dPUk7I=%uKP)<l$0gwUFUuVW<P!-~&q+aXoUeUADH*->l|i?Kj==1E+j{W>^$?bprFIx=@_!H7LEH|>zqnAgmSJH%jTj%%G_@CGGiaQsx6=c_VGD9VA~uH}T_7m`XLAp;!aSDN51mtF{+`h<Ci;Iz>FMigPnvDVRj'
     'O|QB8fh-!nD{t`qC5uRJp4lS|aEKueEVOzL)hw5^Llnn$FU4Fah586#XSleX!h*q17)qnn=LY+eMAaz1?FY83S9YbCV6=}xzpy!^XnKb6e*ruLrqD6A#4ImT-haX`s*Q33+A(E2CVXfViTP_qiS41M!Us+ADh6?g#C-VX2$y9BP+DA+bm#az'
     'ayX;v_PkGbj+aB5$^g76z!Mn+j2&B-DOxr%i-+n2l=_WY^2yP`Yu4b<aY*hzv!PM~b4P%o<yGGHeG0;ap70~3Jm5Pm{8%O%!3azX61pr*c9sLs$Pj=9LoZug_Hh@=HLD5?yIM?08Te;@4zH4@+jxMe`>NA5Mc~X4vO#9e)#el89?kNbs4NIU'
     'nfXwpLf;Ey%xOREVfgBg-qUUGv6rImsca@PV(i9v2ONg!y2J>jaGX{7f;nSRo;Ass6^vS9q54gT^|2YT&KI|lg-I+l@g|7+MZ$NG%if)7tp;f_Pzp^bohrp9LomrAt`rLBHoj&$VZRdk;PvOB*A@ALp%}UKviHQxc)KCD`r~n#5yAJNM?085'
     'dRv{&pCV(fyBZ+BAwcfb5@Uj%o=Mjp%CpW=1#4?bilEYab#4_3mEO{9!%*iBs+1`^gHUA{;s{B;fcC8$mQ2E$VoVFGw(vNq2nC8-n7-GQT*)lJK1dX7vMTrX=cC~X>2UZ2ef4<zWAz558_=NC)peIw+Z8A&&Y+-;73n^dY0=lA{;a0ADZQwP'
     'uvV*GN&v1<w(hkD1VcqVX~6V*Xyv@&^*RPUePG6?QQal?ljA@|eIYUJb1Flu*X7)-kSvfF#6WeSx~@T<5<2g(o=)EHM!$BUqbHkNod!;~55RotJbo}4@6@Syc;L6{Obz=09`el`6h5zTP`Cp!f(PJ}!DYSPeWvfK_q((aw8>nTN2nO8_s#!)'
     '@B*8+sLbk~l}wAYpRL40jHkCzajSvH*3fdhnksyfB1^l;Cu2gU{flIrCKI*^typ6BVN>ofTm76XT)1w4I90eyV`dXjw7S0c6tEWWH(@PBsPQZskoG>y{+jpbhr4YZGs&B()(vZWzUH)T)qRgEWd4ffQk(_`fFV=J@B`AP^wWQ{L~PQi&Km{*'
     '2-AJq(P{(cftWd0z;&%69qO3%tjXhG=YwOEI(?Rm8VVrbR<fJ!&uLrtnO!mY&V5iM{T6Sa@s0diu8B!nFA0BaIUe7oS?2$VeqF|hMTP^6&nHPhmU5rAZT?+OvCr_V*;geh6?d)uTAx>Y$ZR~60F!t$3MeK^Z7%cHlnk|XKMQ5dAwDU2;pewl'
     'OXVde^jkUp^MorhRGo2a44PAS`nZvRO+@Dy(i8j!Qo=Ip(aU8s+p(sJua77*e0gH{qsrVLQ2~P`6$u{Q*+dgM1r9=?AsD$e_vJMV8l1GgMOMC$4yTY!3SHI$^Is=v<`SVshh}%7^B5Pvdd*k9aJ&alP7A<n$^r`r_O05>yd+xv6^EnaQxq4t'
     '<zBpV^j0+>aWPVh_jnp<hZ4VO5<q0(ArC!s1H~-CGM?md8I+)0ub@bbK^mP$_#E8;by`uB!3J8AWbS6ph;|kNkfu93fX5wB2e#0{F}xfHfuRA+^GBuSBuO&8zfc_qvCoe!+FO{Yr)rrDB~T=8OYJ<^kf2bDW}&gOX-Z9~T?H>7oNm=Ba_C|j'
     'C=l$D9`)J@p=45vdi}eprt!P)QT-z%NRuaN5v7CM3}tj@e^uaD#x{CNP@XJ(a7d<5!_`?x?HUxLM5YMSPnvMdMuDGq4F=d8{5$p<s*D<aE4J_5iW)qX{t<~d9&5FCcc<(99M8{lhgpZ~)+wp7FgB|f<x8+QDZ>++#P35&cGe{z0&PsST!jG_'
     'Q`W+4QG9f_C|V8dXtfA{MUKsqDkc*-!Kx2%Ag#>}LI?iE)uOCPtdC12*1uQbbR$RIf&DqyT1U4nD}h>NVXI7Sg<x()oBM0mAZNQ;H1Bsg+gNJ*3f~sdqD0AhOV==$b6pfdrO#G0R8o(p<TFT1r!-E_N{v;Xq%{;7HNSP<HQ0`Ie9)C#JZN9`'
     'VFK?mFDvp6IXg-`5OmwNl&cA0dbN-L>9H^Z?chiL{;~Js+0#yEsl5cfD#5r8KprCco{E8E6+A*zMBJmHQJOZ^D7r}!%pz@x9mJB)5ouwqp3<tyNe)+ZSshFnl@*Tqg5R5G1}Wg$><GQ*+^pWRT^>w*sP4pASrKOA11m2r+4i8|fBmJwIQ%5y'
     '>Mcz;$3gBApUBIkBZ%3>C6{9GAQ`Lq7~fMh_+1r?vX~Tn*`~r#Hmd8V#!J?S>-ez%<m=rx`jR9Aoa;r<o&&NwbaY|z@k?b*7y~+NDhCD&U!y*m#XWqS?M4RGL&kg~K5$)($@rkS;L;L`*|ukEF?XdqP~FWUm-1dcw^;-UYJ<*Q3A>#q?3|*Q'
     'P~<II>o~tvB~EI(AuK6Ien*(l9@O1OB&&=+l{7!{#ltw1{bEo{A%^u0YK`B}N4TO@i)~|}nF!i46jVu)&b~ySH+9-96+VcRGpF!|M@!b}`C8S?tg5Vl0;-x>s_ULeNi&Rew-PxhC*<8=@F5z)lg(tO<^2^C=nzzI4t7tX_xp#@@WU?rCxj8U'
     '504H9(GX#|ycLR<x8HW$L-!U?`_FI-;i#hXTNC=KQX)jbrL>RAzO51uO^VV>DMDozDPyr?rcU`E!P}D)FO{04c6DChlP$Fad`X%v1$?qXhoQU0B*FlU2raRIvN=cv$2^Ocr0*pZXiQUJFT|22sPcu?22faAdATO648JYQcQE_|+~|dt)k9)*'
     'mpFd<+DE<C&F-Uz*AwFnKuDuPTCDO%x76H2FQQ?nMKYSu^;+(>CZ`qF*^99L3P1`Lknp;RJ^1eHpx+T7RWop_rc$ejI5Gct(<8+Sypd&C;GN(U84D*80eyi+goy$a<6tzSSHJw`%esg%cG2@L&=G+djXWHauYv(;QEj#~OzaUpa|e5E1>is1'
     'LDYG;1f{AUP7Nzb8c;&9%HXg%;)9DLQd|r@T--Y45o30JQ{}`!Dk_6rCGnT84;{d43ba|ld@ROPu@b9@Gk!^vaU_@WxLtCJ?0rr--*oQY$6Y$-j>t1hk%TAhVm3+9`7Ys!|MOq}?IGK4fmUfe^n`M@m5zmJQp{`V8?@rL2|sE!7`do^Bk@X@'
     '#tsY#BxK~JFB`mjM3jr$?;vNjC3-E`{^wb@SPWBb!F@+9OpS`zwT+84xA0n6!}G7Ag6*2+4QjPc=t^`wOqJz8+*xZimU7f3z_(tzhXK~1-ZkOQHykZgscI)K2h?T*T?LKHK~W8{RBJt0E>vpSX+qW;t>ZD{Y^w(MrCtYgIw*G)f&){WY15RI'
     'KE0Vj@qqNA3X26izLeD0>W8f}H_}k8S0nL|w<j5`w_?|Am9R#EW}2k#7my&RF?;B?QN+PyE|NZ}zLF7_P9`f{V1`W1fJ_G6gSrzX!hin!IeQX)s$Ymo7nW?b-dvj_tcR3aI_8_Vg_hT@48@^kO3><Rl$Elx@dWktTPeY)TcQ<o{o<?)8g5{2'
     'tcR}55;%zrmAL}_g#oovah^HICN<H%omszn75%zpFbmCcl~-=%#H+iuJM&)s0Tag%fHb;99E&f#S4n)q*%8G}N(JgT(kEkc(v*TU_^}?^*3sc<wQgL<)rnR0-^^6ZU0DgZC(Eg-(}hcUKZ8?l(QB0ji`9yJ7e802awd5QcOZ5T-wqDIVDp!N'
     'M7s-Q^1In(GVzWwosH7d)j?JGaA;RAt~pE_R>MK{W*)5kC=!#s;;kCO$D`tVp?8ntk|(jAlFXLDrv=~_Dy~vuV-(-A>K@Y8b2OK~mt2S-r227foJYhF%5;qt7U(ngsZ}0^6O}pD@22MkSvvw<sl-6)D8lk{Tx<YzN!4-Se$zrF)AWHoeoyn4'
     'OPg=1B(j-ozGz5Z1i>4b(C4nRJG<6WnMAl$_IYZ;yE%?$=_)`g?z%0Zre_}7J!<ufp7vf-Id5#aUZa=U2%lmg5CtOW=m1ri1pCB*_XGamWd;9{VMUm_upSLi@I#*`hn2q*nyv9PQ%jX~td;^g8gk{I?h7nSm4h6|TyS#y0M?I^&*?=X3sLC@'
     'dd3dw>%NW`pn1id#&LH422t_+yNjnwrTCc42QH`DC?uLB0{U2rwS)OgX4ncQ*YH4lAAVcQ&tiESXpn)F8u^XuchF#J0juhxX*|D9*fXTQ`>4NLwh%9rfFl1J`vJI&tEvO9&QqWgvTBPGXb;c4qFq?@k)l@>r_mlyVyuS7T0Rn+&VLh2OZ0k%'
     '3VYU2xxZFfH&t`Y6t!P(!8W%#YN0T0YDr9`_yd<Y13%iXK=BHFR&iL?h=5^TYFC~r*nmzTJ0D@*T$4b3$BOR#EgKILySljf?!%_AWE>Jbj!I$EAi7qygb|v>(WP4(ff&{?EI>L<q+VGD94je`lrs98@ouL|&-Ef1meYWC$5o*c3Z_BW{_cm?'
     'nFsuYRY_H{o)7jQs{;(&0Atf|qXh}IW!W9FOMu14t%}rmmzQ0NJ;&7;H9GxEms)k=Hwz3%CVS2?S}v8I#zV$^Cp@U(9wUVY0Pk^847`Oa<=k)=EkFNfa#5lUfeWSItoXLvZ>U&rdzemVljIPcekgAOw>U;0SHIdS?rG4jEVUysH6g>#SWjjj'
     'V|nHA|Ev&KDqOBbgjIOd)SIOe$}}4aV@8|y=;*#WFa?)GH)lSngmiMbQuT1&p^~tVkW)^%h?^<N$rSaELFnxP!5$s8@hAM*!}splLu<R6XEG-)B~B;WS-atg8bR{Kj%cuT32SpA`Lc`w!H|X_CqQuJDncbIhNo32Xd@*v2J}bV(n({d90*|5'
     '7LwZXL0q<a-?D?vb?SG$SzHt~k2fuYrDk9jqB@)KkGTB9iWi6{A!}*0Fz?XUNS=kzQ;IrmWyJG%iaYKUSy0Z?%S#M+0vhc5xB)pqO~%PL=`%1@zDZxQP1L89D^m1N5zc3IK+DO8@WR)6^^~5ccIbRJZw0eW^pK@iPOT_JI+pE7fW=<B^#0Zd'
     ';Ph%`V(=X&0n`3RkkUv5Vw~aAYFc>&vDJhFWGqeue>SB43a<f3&c!SU{9V#WaYK8z@8i*vXj%9Dd4kMRrHBg_b&ZIn*t0nbenk@U=9FZ%)BlnfDm**EJ~~0pN-(Z1W`LnOEWtaUa}8&G(51Ie@=zUWg4KRX$-<(e26P%<1#kJxvD&c<j%+n&'
     '#BijUEvwRz<61}yJb@CWZ~)^7fd#dXamcSIm+Y7z31}rzJF?SFZ~BXj7GLdiJ8}<=Foq+*&`K4g2_l>;l1twIu={o}v@;9$b`SRekq58I7o^?*74*~xfmXzqR4ItJTIb1(hSm!2A85!U2z7I<Wox{n{PUrEIs?1k+~XPa%Ht|ffiOOzX+bd{'
     '?nW9P;ovhCii=FIh|Rp)5q=+KInB!w(0IAgTzlsV3+VA-2!sM$eg~1nr_#L^OsSp@K8g6`44-_%{^8LH8fm7Mmz_+19}QC1RRSbE)Q}u}iiQyGCuzzPrjsMW&bgG$x@eit74C4Da|=t|uuVO$VAWp`tJJX}QZJ_&qn6jmp&8~CY}1{ufl|*J'
     'PdZUmF)8g950Aa)=o3esHs^`btYX7Z8V*L0R5_~x&Pt{#D@m)0$xrt(P_@e4CCglg#`D!Dvp5F^hs{T|&}md~SAK)eMHf=}kSXw9E|^!YQR?-nY_H~8#Ld{bZr!5AcHbeX<=mk%!E5o)N-e+@?BL$V-In5uv@9^A(3*pVzpdqXU<p=P!SSWi'
     'aDXD|oCDUXr3yC%XHO>ijg--h#&Cr=U~N}5erV;jKp#s4w>aTk)nY>e&M|OwKbtK|t!f7Pm&LwN88j*;fU4rE12%+<|5p#Yt>~#_6j%E2Pgq^kTU^t`W_-4WLp^QOl_M-blHW^Mb;5aJ9XF(F%*fe75&>x+Kh(1|3nh)3&dap5hzIEnE?6F_'
     'F5u`^Ao_h8MMYzCva%ki8kjB|8@KTUCGS7DP#>N{69?pei@|yau_hU5g{h6>`##SrRqjFZrIhH8da1V`X{v>FNG~%%tN0p6?2(g^j!Cy3=~%tx{ykmg^<?<IeS%SfSg1XbplPfG{&pYG{x`SQi#X#~l%pglsDhL@IIc)ZO-wOZps7oBeh@pn'
     'KMe3s<Bq*uQhTcQoH-%HYC6zKFMhFU3Qd2s%1moFFp5m}KH%#)zK*vXvybbO_Ssz4b)+da(JCbU3@=wz_T-w@=;P~iHX)^rhaS6z{13-RCxg8cN;Wrjt?`|(UR0W^N1IAKTpL`cRu;WVsYQM+2*IUynjKbR<|^@kJDs{HlfL`#a!Yn?CAbtK'
     'Vd%j<xpu2AT{|V0#36k=*lSCSgdmVzoWF5OX+it1w|e-<2#GaO6{3E<&JcDY$Kt4yXV4)ONo_5+?9epyu8pgmNT9f~V`=aOlrh93RH!{B8SQitiB9cI1KegfGfAl~o?8htLD{BC@MT+LtfGvFVq19c!+*bf_{;9WG8b}pyZI10+Ly3+l!&h?'
     'e{zpkGu*7*Vd9c==!n)#50Cg&4C1f&bx8{hIQX}tg9Y7kguLnT@xE$=mCRw4(RG=Z_Z8Z7SCEdaTfTr>-R(OZ<Ys&O+ZGEii0;2-)t<R$>%m}}5ADMT%2yw%19e4Ipl!`WXCEF&#q{8<TR{WU=(1EywQA6p00g<XW@Yy-A${X6A@6-Pua;PO'
     '_mb299_c)H7XeZFo<k1#T~1?`-4%ykDn~cMvzPiD<v*QZR!~WeI8<b?t}Go(q@J6vQc1g#yC!%;w(fhz4s$%@%c#yQv$dw~YV!hD?p0R1wo%_SQoU7QU;h{1c?zYo{C?Q9nmSR>+5B;1-1&s7#)HPaKS9x@l3=V&IH@U*9|K=8itZoq@DK8Z'
     'uxr~MvB^CN9m!G)yfa6;>ggT5dBf_jKA3?sR~i*xPIiZpP?#Bf>Nn`aIP7I%hMb4PGi`|#JHdCF&bav#&b1l5Av4RILz&O@L0nc0RL`!OZ<Ti;?c|zv8-;+eWa71Cnf5U{3PYEcRD{GM$|W|;u5=c9f6(WDV20il&#h*Uk*O4^qZR1AdlPz#'
     'zLUyZ7{37*!vf8FLXJKvTZwNh%gyEasSlir_qvMV>6x9_k2{a!@k45=t4elwB-Xv9(N|Zt!_S@4QWjqDiV^ccS~GcpmC&*K%b-i3dQ*6jsZHxPNZ7HmkotPj_qCXdt<49f^<aK!LZSAxydEwPaRvH|Qc;xjtyXUrD8PDN8ZWfDDfQbc5zI~<'
     'cNIynx{$l7`X^z}m7r)_gQ*FV=i7GuwzNP#S95;^cH!iZ9MviWAT2{T0-Q>Bwe&7|V+tVd%CO@bNuBc;uo4Hx9dITD)mU)zoODSqatm|73GIkAd%LT+jDg0w@CiA7PT~2PeJF|N1Cvckb*9NZc-#~wXW?)i%Fnb)ML?2%$hXgILZ2X_yyOKH'
     '8!)2WE-Rsvx6nE6hdLqFgw9!a){a1SylD!hR({>8a5l<@P`qskLs^>2AyPu*1N`SHsOjCEPD>|1$X?ePivnDCO8j(+0I8mYhGgmwPe43+yT|Wk+Y!(5n6}QA=5?syZEbCbEnN#8x%aA`Xz%aFb9XuI?&>J>{GNo2N_;)V5>SYf6az!N2+hVY'
     'DfF31+CWZ`UR<flidgI1C`2y0t&_lo9$Re3a@OK4syLzVJS-5tIlDuzKUE#CvAQZMVmQuPn8?u6LioBV)Xu05m)22JJ^og4<V)h<b%bHPy5;7_QqgGoTz1uNvU;wu9_V_4%i`rY`ySVKiRFM;S4rX!^35)W_~3t@bz0x1GQq%?<~vnnJf`SS'
     'dC_pGKzgCY4+|e9CO|v=EYUp_WL)MVU_>j$d0{z!-VD5o0R(a^u51vRqFpRiP-@{Sx-g<TIEvy#w3q`c5U+X32(vrpv<dU1iiV#SX;LoL_O3!SH>oTY>3Tb0W`>MHi1Jv7ZPOG1!^>xt$1lv|O<<Q#pH{B7)%&Y8y;h@%;FuAlGt#kQ?va=1'
     'c;{A#Z191c3Psrr?T%Bs7OgIdmMc;O{%wL)QLrX|4P82+F%!He-e%W(OjYRsi>}PiDIK@y1Q}4VxhjXiRYO?cv++;sQRgfxp=QbdxVX0Y$=b#geWylJv>X=l6y@Oy%|z;Svs2MkxpF15Hi{|i?DRG}NH&|>Jwyu8NzGookPF#f>|0kl7kL{n'
     'h^gSxs~}7=30FXi)o5TQ_6OgDVUt!y7p*0VnFGYeQcrppm#jgMHLC-d6|DWW%vo-CX#qyV^SV;#Npz4(t$MKXLT_v7`kb4P4X#_`rU2KEFwsQ{RS9^NL|iQckL8=P+kon@Tbc;TWEPkemgGd_FSYt=1(B<@5~_GFU|FRN>5NZQe>nULc+1<j'
     'gX47+BRPSpVwiF83r1yY)%TWtWMr|aSS=loPO3O=f^+UP@Srm1b2W`ZzC<Bv(s$O@ZW_YjmPveS9wiKGJnL!V+F!@sIjsG|l@1H4k4-x(lUpTXGu|2e_wR3S{JKB*`;b_m_Z|OKrSoKjyKS0Ys4{m<RlmF#BeGihAX>D^Biuw{x!gCb<T9T1'
     'pIQeN|3NSOVHdu_%1Xfe0JeX?+kYtkk_2ALE)|tuG9@?K-XOj}U*R0v@J#YP9TZt{8B#PjNKnOl)cLrLPDBEs<CTL?p%EOgm9_?a$J*09L;1Y&Byl|7S+ZVek00=C!^A*mbjZ{-u}rSjqPAi29Quql9j@CEyvBRjhC$m^ZteD)4$hHaU@K}p'
     'p3Z<PHKf&L<QdICnzLlH;ti=-C5*&;=HyE9Ns;o|Y1XSm{N<;5$C#Krje%SNbf~i~xoZs@dQ?7yHNnHq{86Z8Xz!ep&L<kA&fs;Aua%c9-<f`IHTArLp09;Hf>=a~=`oJtQC3*it(d_ZT+tyd-KcFwKv74OmcqwH_sBa1t&)@bPO1p0gGi-F'
     'kX^TaNgX`$b5lR3Pc|)JR}W*g9DV`&`*dMEQX6C-9#u!Hf)9&83Cwy+287{3aXRI}ug91GqQVh~FR8;e3TCNhY{^81fd}lWO25u9tT+j0R;3(<4!p>k3hQbF;BKelZ)fhHnBi@NJAnb;SFv$6W|9<<ZIle`j%^GIDCQS^|L5I9Rg+bX0y^7}'
     'T4892NwYU`R$@$w;j4P99rrRr#VU0vlb$K<CPl+!$C3r^6`<r4a}}|~3}+^4?**6eWtOTxn&t&<8#1RZCdtgiBGFaI0go6?a!>9iOh3Z2o1>IsCi5Jlh7LZqd5n>QrTH%TLY`*{(?&2zx{SoyaQqD0x;T(z)~DeJJ#nv}pcDKQ4?)5urhb(l'
     'gq9c!)2TOjTyjF;*!yJ1YByw&e$-(%f*{fW3}*qDPLR@SA<izs>K>L>sAY{UR^<d62e-P)^x`d13qh7B!!I_)&ua-@Wq^C}B^&XetI)9u35-}MO~*pAPG&Z$RRSz#`rw%>diPu9$8x^0s%)up3T4mQ)X{Ly8by^4WWN{ueRs&^A5nd3jzXZd'
     '$N#k&;|cV3_G;KRS6^J`RD<g21`|3QRi#w28p{qsJYG=IOuOB_Z%vW6nj-@-`TpTroGL=hx)ud=tIcR@Ii&t{Ou2~K8z!)jz$UxW1?$8&88Eam`c&R7DT>2Ib<{^o5VC7keU=e2vP}{lQbC-z>XX;(j-oNp%Ny#=59EMYsa-ryR&6ZWn?|(i'
     '$%NT`MgD&*w!*ugn;3h+tHg~i!9i)l%`?5pwEbW}>ZE3)?<UV87-@79->ymcRsR+5ACnqO$95(2&xy)KF`G4#mC&(VS3cM8BqQIxEiQ>^IvVjw!CIv*d||QV-fA_)PbfL=R(`H3AHblBq~V<!s&7=wYH;iIt;~w#PRAM)y`?G;J-75aJax{h'
     '8r(D>0<+zVMIT97PAUZAq#VIoImKYtAQrVOc00>GXN(E=kEm6zh}^UoxL49&(bN(`-qKzYs%}|`0~Zl6l)s3bGb(U|76R2x<5Mr=iE^DSGTQCMG;mcd+Z44xpTY0G*;HXcMd!yNw(==q=zNor)ZAlqw5xUO10PeyzA|`fJCO66h&A+8<mtaU'
     'erF8bO+iMm9VfTzfl}#tTWqOO!oXS|ey=X@)KgXptQLiLA;)!$6bugRRnOWW*G<Zbq3ys7d12HdNaMOxGwJEhZmj5`72QFp4vv1{uw4eOy=}!n!?l&w;I-A2(0ko8OIfIC3e;dotxy0~LlhinXc4F;`2uT!t;e#fMm~jUM_eAa!K<XIQQF5m'
     'ELls2<+_d3SAJW$mT~AZCv@BqsC#As@R&D8U!Z;w=o6K3rArb3WiL=8S6o0<?RH$*Xk1ilS4z~ebFLT}FOBM6C*<S)^dbt3l|#^paMU<pf!^R^^QlMl%xI62%q6kIrX2~XvQQ+;$(4bBXQ1xuI3o$JlCVzkQAxEP>K6k(fYuBov6-I4!eqI8'
     'LZ>s6b_~Fw4rs@0x+plSIZ1JBIwWgOocyb=k{vJ_X=kTHg0tyR#-<E+sWu~l8gOIp=>3O-!3oyl_nD>FPi?Hm`Qw?5cP9T0+XkWY1)4z8`|6W7hqa8JUE{0gol+VcOawCl)Ui#WI!<CUdcN}_dfw?obhhqU=!SA7Gtz}<dlmk_Sv^eY$3DHZ'
     '<hTgr47iG)aXbA>MK*IT0l++Bmp9s+@Xg^-baecBa2$O&KKgYq6sKd~_Wg+zW{s7|x2dC(;agJ`zOk7`vfg@%$)2K;3TZKMB-2@WE5$Jo>5<Dysc$YGspNB|$_OE%7pPKuR+Vtv0BH4uidB#ipsL`dQ|?8bpQ}nwX}(X9=SnPKgbkZbn1VqY'
     '%Car?QYb+*1f&B37==L52*{mA+5&onOknM)I0@trf|J9bc>yFpPSHBuBzjKqKn&EXqKJH05t#RB7DeJdLIfLUgkEJN!C6s4wt~6FEsIbe-g<MDht;#G!`h*`p?lbC=$xWi%QdQ>C>R<?bN#eI*_yVFMGKt+tisyaN1=T_Oz0ln5n6{3G>ps?'
     'TMzA0&7oB&IINVR4J(yG!%88_&?&4K*2>I<PMNaMse#onLKO`fI`LDX9l{bifdrwmhZoweo3O#E3mqjgtf>$UL$VWzLN_fXtOnwTy4p_IAbRerKr^-v$yuX#j8weA`eg|wDmV}I-8QiM3}Js!DOIBPbwmD19yt}m8+s94J72un-9OOY@3H??'
     'MMR8Y(vK8fJ_4H}Yu)v{ugPELcPcB++Qb1GriQG<WE>$h_<Qyh_cZ8f>yF+UyoQG8#+_xA7Pm#4@<KMHmOeEA-|rqAc*EWIg9sS!{=0$4in_P=^I-4Y(EG4E9Aen_#{UOvBr2-')),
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
print("ok SAME_STRIKE_20270101 applied: no order of one strategy closes another strategy's leg. Next: commit, push, release.")
