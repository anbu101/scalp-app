# backend/app/engine/bb_options/gtt_monitor.py
#
# BUG FIXES vs previous version:
#
# BUG1 FIX — Single-target TP hit left signal_engine permanently stuck:
#   After clear_trade_leg1(), if active_trade_leg2 is None (single-target),
#   signal_engine.notify_exit() is now called so new entries are allowed.
#
# BUG2 FIX — Partial position detection incorrectly closed leg2:
#   _close_leg1_keep_leg2() closes leg1 in DB only via clear_trade_leg1(),
#   leaving GTT2 and leg2 state completely untouched.
#
# BUG3 FIX — Trailing SL: cancel-before-place caused unprotected leg2:
#   Root cause A: old code cancelled GTT2 first; if new GTT placement
#     failed (Zerodha 0.25% proximity error), leg2 had NO protection and
#     the old gtt_id in state pointed to a cancelled GTT, causing the
#     GTTMonitor miss-loop to run forever (seen in prod logs 14:23–15:25).
#   Root cause B: LTPStore was used as last_price for the new GTT. Option
#     WS ticks can be stale (last tick near entry price), making breakeven_sl
#     and last_price too close → Zerodha rejects with "difference < 0.25%".
#
#   Fix A: PLACE-FIRST, CANCEL-AFTER. New GTT is confirmed before old one
#     is cancelled. If placement fails, old GTT remains active — leg2 stays
#     protected. State is only updated when new GTT is confirmed.
#   Fix B: Use REST kite.ltp() for the option's current price as last_price.
#     REST is always fresh. LTPStore is only used as a fallback when REST fails.
#   Fix C: If breakeven_sl >= current_ltp (LTP moved below entry — trade in
#     loss), skip trailing SL entirely and leave original GTT2 in place.
#
# BUG4 FIX — Simultaneous exits report P&L = 0 in Telegram:
#   Root cause: When BB_V1 and BB_V2 close within 1 second of each other,
#     both GTT monitors race to call kite.orders() and LTPStore.get().
#     One monitor's exit_price resolves to None (Zerodha order list hasn't
#     propagated yet / LTPStore stale for that option symbol).
#     _send_telegram() then executes:
#       safe_exit = exit_price if exit_price is not None else entry_price
#     ...which silently sets safe_exit = entry_price → P&L = 0.
#
#   Fix A (_handle_triggered): After LTPStore fallback, add REST kite.ltp()
#     as a final resolution step BEFORE close_trade() is called. This
#     guarantees the DB record always contains a valid numeric exit_price
#     even during simultaneous-exit races.
#
#   Fix B (_send_telegram): Read exit_price back from the DB record
#     (db_trade.get("exit_price")) as the primary source — it is
#     authoritative since close_trade() just wrote it moments before.
#     The passed-in exit_price parameter is used only as a secondary
#     fallback if the DB value is NULL.
#     NEVER fall back to entry_price — that produces silent P&L = 0.

import time
import threading
from app.event_bus.audit_logger import write_audit_log
from app.db.trades_repo import close_trade, get_trade_by_id
from app.marketdata.ltp_store import LTPStore
from app.config.strategy_loader import load_strategy_config
from app.risk.risk_mtm_guard import mtm_breach_bb
from app.execution import broker_truth as BT, order_notes as ON   # ── BB_WATCHER_20261225 ── (DEF-296)
from app.engine.bb_options.bb_trade_state_manager import stop_sale

# ── BB_WATCHER_20261225 ── (DEF-296)
FIRED = ("triggered", "disabled")                               # Kite: the stop order has fired (as before)
GONE  = ("cancelled", "deleted", "expired", "rejected")         # Kite: it is listed, and will never fire
LATER = "sells at its next exit signal, at the latest at 15:15. After that, or if you do not want to wait, close it in Kite."


def _day(ts=None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(time.time() if ts is None else ts))


class GTTMonitor:
    """
    Polls Zerodha GTT status every POLL_INTERVAL seconds.

    Supports single-target (one GTT per side) and multiple-targets
    (two GTTs per side — leg1 and leg2).

    CRITICAL SAFETY RULES:
    1. Network error on GTT fetch must NEVER close a trade.
    2. GTT status="triggered" alone is insufficient — must confirm fill.
    3. MISSING_THRESHOLD consecutive clean misses + position gone = close.
    4. Position verification always runs before acting on missing GTT.
    5. For trailing SL: place new GTT FIRST, cancel old only on success.

    ── BB_WATCHER_20261225 ── (DEF-296) and since it can read Kite again:
    6. The broker is asked through the executor's public calls only.
    7. A half is booked by the sale of its OWN stop order, once that is filled,
       or when the broker proves it gone. Nothing else closes it.
    8. Book, sell and trail only under _lock: BBTradeManager._exit has the same one.
    9. An exit that had to hold back a half (fired_halves) is repeated until it is closed.
    10. Kite does not name the sale of a fired stop order: taken for it is only an order that cannot be another one (_find_sale).
    """

    POLL_INTERVAL        = 30
    MISSING_THRESHOLD    = 3
    FILL_CONFIRM_RETRIES = 3

    def __init__(self, executor, signal_engine, ce_state, pe_state, strategy_id,
                trade_manager=None, trade_mode="LIVE"):
        self.executor      = executor
        self.signal_engine = signal_engine
        self.ce_state      = ce_state
        self.pe_state      = pe_state
        self.strategy_id   = strategy_id
        self.trade_manager = trade_manager
        self.trade_mode    = trade_mode
        self._running      = False
        self._missing_counts: dict = {}
        self._pending_fill:   dict = {}
        self._last_mtm_check_ts = 0.0
        # ── BB_WATCHER_20261225 ── (DEF-296)
        self._lock     = getattr(trade_manager, "_close_lock", None) or threading.RLock()
        self._said:    set = set()                      # (trade, stop order, what): each thing is said once
        self._fired:   dict = {}                        # {number: stop order} that Kite's last list shows as fired
        self._named:   dict = {}                        # {number: that stop order with the sale found for it}: Kite did not name one
        self._gtt_kill = BT.GttKillList(strategy_id)    # stop orders that could not be deleted: tried again
        if trade_manager is not None:
            trade_manager.watcher = self

    def start(self):
        self._running = True
        t = threading.Thread(target=self._loop, daemon=True, name="GTTMonitor")
        t.start()
        write_audit_log(f"[GTT_MONITOR] Started STRATEGY={self.strategy_id}")

    def stop(self):
        self._running = False

    # --------------------------------------------------
    # MAIN LOOP
    # --------------------------------------------------

    def _loop(self):
        while self._running:
            try:
                self._check_all()
            except Exception as e:
                write_audit_log(f"[GTT_MONITOR][ERROR] {e}")
            time.sleep(self.POLL_INTERVAL)

    def _check_all(self):
        self._gtt_kill.retry(self.executor, log=write_audit_log, page=self._page)   # ── BB_WATCHER_20261225 ── (DEF-296)
        try:
            reason = mtm_breach_bb(
                strategy_id=self.strategy_id,
                trade_mode=self.trade_mode,
                ce_state=self.ce_state,
                pe_state=self.pe_state,
                executor=self.executor,
            )
            if reason and self.trade_manager is not None:
                write_audit_log(
                    f"[GTT_MONITOR][MTM_SQUAREOFF] STRATEGY={self.strategy_id} "
                    f"{reason} — squaring off via trade_manager.eod_squareoff()"
                )
                self.trade_manager.eod_squareoff()
                return  # positions closing; skip GTT checks this cycle
        except Exception as e:
            write_audit_log(f"[GTT_MONITOR][MTM_CHECK_ERROR] {e}")
            
        for side in ("CE", "PE"):
            state = self.ce_state if side == "CE" else self.pe_state
            if not state or not state.in_trade:
                continue

            if state.active_trade and state.active_trade.gtt_id:
                self._check_gtt(
                    side=side, state=state,
                    gtt_id=state.active_trade.gtt_id,
                    leg=1,
                )

            # Re-check in_trade in case leg1 just cleared everything
            if state.in_trade and state.active_trade_leg2 and state.active_trade_leg2.gtt_id:
                self._check_gtt(
                    side=side, state=state,
                    gtt_id=state.active_trade_leg2.gtt_id,
                    leg=2,
                )
            self._finish_exit(side, state)      # ── BB_WATCHER_20261225 ── (DEF-296)

    # --------------------------------------------------
    # CHECK ONE GTT
    # --------------------------------------------------

    def _check_gtt(self, side: str, state, gtt_id: str, leg: int):

        # STEP 1: Fetch GTT list
        try:
            # STRICT_READS_ALL_20261115
            if not BT.infer_allowed(self.executor):
                return                      # outside the session nothing is inferred
            gtts = BT.gtts_strict(self.executor)   # ── BB_WATCHER_20261225 ── (DEF-296) was the private _kite, refused since v11.5.2
        except Exception as e:
            write_audit_log(
                f"[GTT_MONITOR][FETCH_FAIL] Network error — trade NOT closed. "
                f"side={side} leg={leg} GTT_ID={gtt_id} ERR={e}"
            )
            return

        # ── BB_WATCHER_20261225 ── (DEF-296)
        self._fired = {str(g.get("id")): g for g in gtts if g.get("status") in FIRED}
        trade_obj = state.active_trade if leg == 1 else state.active_trade_leg2
        if not trade_obj or trade_obj.gtt_id != gtt_id:
            return                          # an exit has closed it meanwhile

        # STEP 2: Find our GTT
        gtt = next(
            (g for g in gtts if str(g.get("id")) == str(gtt_id)),
            None,
        )

        if gtt is not None:
            if gtt_id in self._missing_counts:
                write_audit_log(
                    f"[GTT_MONITOR] GTT_ID={gtt_id} found again after "
                    f"{self._missing_counts[gtt_id]} miss(es) — resetting counter"
                )
            self._missing_counts.pop(gtt_id, None)

            status = gtt.get("status", "")
            if status not in FIRED + GONE:
                self._pending_fill.pop(gtt_id, None)
                return

            # ── BB_WATCHER_20261225 ── (DEF-296) only the filled sale of this very stop order books the half
            what, reason, oid, price, done = stop_sale(self.executor, gtt)
            if what == "filled":
                self._close_half(side, state, leg, trade_obj, gtt_id, reason, price, oid)
                return
            retry = self._pending_fill.get(gtt_id, 0) + 1
            self._pending_fill[gtt_id] = retry
            write_audit_log(
                f"[GTT_MONITOR] GTT_ID={gtt_id} {status}, its sale: {what} "
                f"order_id={oid} filled={done} side={side} leg={leg} look={retry}"
            )
            if retry < self.FILL_CONFIRM_RETRIES:
                return
            net = BT.own_net_qty(self.executor, trade_obj.symbol, self.strategy_id)
            if what == "unknown" and not oid and net is not None and any(o.get("status") != "COMPLETE" for o in self._sales_seen(trade_obj, set()) or []):
                what = "waits"                  # Kite does not name it, and there it is
            if what == "waits" and net == 0 and BT.flat_proven(self.executor, trade_obj.symbol, self.strategy_id, False, not_before_ts=trade_obj.entry_time, log=write_audit_log):
                # all of it was sold by hand: that sale must go, or it opens a short position. The exit takes it back and books.
                self.trade_manager._exit(side, effective_mode="LIVE", exit_reason="BROKER_EXIT")
            elif what == "waits":
                if not trade_obj.owed:          # an exit that waits for it says so itself
                    self._say_waits(trade_obj)
            else:
                self._without_stop(side, state, leg, trade_obj, gtt_id, gtt, done)
            return

        # STEP 3: GTT not found (clean fetch)
        self._pending_fill.pop(gtt_id, None)

        count = self._missing_counts.get(gtt_id, 0) + 1
        self._missing_counts[gtt_id] = count

        write_audit_log(
            f"[GTT_MONITOR] GTT_ID={gtt_id} not in broker list "
            f"side={side} leg={leg} "
            f"consecutive_clean_misses={count}/{self.MISSING_THRESHOLD}"
        )

        if count < self.MISSING_THRESHOLD:
            return

        # STEP 4: Threshold reached — verify broker position
        self._without_stop(side, state, leg, trade_obj, gtt_id, None, 0)   # ── BB_WATCHER_20261225 ── (DEF-296)

    # ── BB_WATCHER_20261225 BEGIN ── (DEF-296)
    def _without_stop(self, side, state, leg, trade_obj, gtt_id, gtt, done):
        """The stop order of this half is gone, or has fired without a sale that fills. The half stays open, and the user
        is told, unless the broker proves that it is closed. Kite nets a contract over all strategies: own_net_qty says
        nothing when another one holds it too."""
        symbol = trade_obj.symbol
        held   = sum(t.qty for t in (state.active_trade, state.active_trade_leg2) if t)
        net    = BT.own_net_qty(self.executor, symbol, self.strategy_id, log=write_audit_log)
        if net is None:
            self._say(trade_obj, "unclear", (
                f"{symbol}: the stop order of this trade is gone, and the app cannot tell whether the position of {trade_obj.qty} is still "
                f"there (another strategy holds the same contract, or Kite's positions cannot be read). Nothing was sold or booked. "
                f"Compare the trade with Kite."))
            return
        if net > held - trade_obj.qty:
            self._say(trade_obj, "bare", (
                f"{symbol}: no stop order protects this position of {min(net, trade_obj.qty - done)} any more. "
                + ("Its stop order fired, but the sale did not go through. " if gtt and gtt.get("status") in FIRED else "Its stop order is gone from Kite. ")
                + "The app keeps the trade open and " + ("tries to sell it every half minute until the market closes." if trade_obj.owed else LATER)))
            return
        other = state.active_trade_leg2 if leg == 1 else state.active_trade
        if other and str(other.gtt_id) in self._fired:
            theirs = stop_sale(self.executor, self._fired[str(other.gtt_id)])[0]
            if theirs == "filled" or (net and theirs != "dead"):
                return                          # the other half's own sale can be what is missing there: that one is settled first
        qty, price = BT.foreign_exit_fill(self.executor, symbol, False, want_qty=trade_obj.qty, not_before_ts=trade_obj.entry_time)
        if qty < trade_obj.qty:
            price = None
            if not BT.flat_proven(self.executor, symbol, self.strategy_id, False, not_before_ts=trade_obj.entry_time, log=write_audit_log):
                if net:
                    self._say(trade_obj, "unclear", (
                        f"{symbol}: {trade_obj.qty} of this trade are no longer in Kite's positions, and no sale there explains it. "
                        f"Nothing was sold or booked. Compare the trade with Kite."))
                return
        reason = self._infer_reason(gtt, price, trade_obj) if gtt and price and gtt.get("status") in FIRED else "BROKER_EXIT"
        self._close_half(side, state, leg, trade_obj, gtt_id, reason, price, None, net)

    def _close_half(self, side, state, leg, trade_obj, gtt_id, reason, price, oid, net=None):
        """Book it, and do what follows for the other half. Never beside an exit that is closing the same trade."""
        with self._lock:
            now = state.active_trade if leg == 1 else state.active_trade_leg2
            if now is not trade_obj or now.gtt_id != gtt_id:
                return                          # the exit was first
            self._missing_counts.pop(gtt_id, None)
            self._pending_fill.pop(gtt_id, None)
            leg2 = state.active_trade_leg2
            self._handle_triggered(side=side, state=state, leg=leg, exit_reason=reason, exit_price=price, exit_order_id=oid)
            if leg != 1 or not leg2 or state.active_trade is not None:
                return
            if net != 0 and reason == "GTT_SL" and str(leg2.gtt_id) in self._fired:
                write_audit_log(f"[GTT_MONITOR] leg2's own stop GTT={leg2.gtt_id} has fired too: its sale is the exit. side={side}")
            elif reason == "GTT_SL" or net == 0:
                # the stop: the other half goes too, as before. net == 0: it went with this one, and its stop order must go
                write_audit_log(f"[GTT_MONITOR] Leg1 {reason} → closing leg2. side={side}")
                self.trade_manager._exit(side, effective_mode="LIVE", exit_reason=reason)
                if state.active_trade_leg2 is leg2 and leg2.trade_id not in {k[0] for k in self._said}:
                    self._say(leg2, "unsold", (
                        f"{leg2.symbol}: the first half of this trade is closed by its stop, and the app could not sell the second half of {leg2.qty}. "
                        f"The app keeps it open and {LATER}"))
            elif load_strategy_config(self.strategy_id).get("trailing_sl", False):
                self._apply_trailing_sl(side=side, state=state)

    def _finish_exit(self, side, state):
        """An exit was asked for, and fired_halves had to hold back a half: the same exit again, until the half is closed or the
        market is. (The end of the day and the loss limit ask only once.) Then the user is told."""
        with self._lock:
            owed = [t for t in (state.active_trade, state.active_trade_leg2) if t and t.owed]
            if not owed:
                return
            day, _, reason = owed[0].owed.partition(" ")
            if BT.session_open() and day == _day():
                write_audit_log(f"[GTT_MONITOR] side={side}: the exit ({reason}) was held back, again")
                self.trade_manager._exit(side, effective_mode="LIVE", exit_reason=reason)
                return
            for t in owed:
                state.owe(t, "")
                self._say(t, "over", (
                    f"{t.symbol}: the market has closed, and the exit of this trade ({t.qty}) is not finished: its stop order had fired, but that sale "
                    f"was not seen to fill, and the app could not sell. The trade is still open in the app, and the app does not repeat this exit. "
                    f"Look at the position in Kite, and close it there on the next trading day if it is still there."))

    def fired_halves(self, side, state, legs, exit_reason) -> tuple:
        """Called by an exit that has just cancelled the stop orders of these halves (it holds the lock). One that had fired
        before has sent a sale of its own. Filled: the half is booked with it. It waits: it is cancelled first. That cannot be
        settled now: the half is held back, and the exit is owed (_finish_exit).
        → (the halves the exit must still sell, {trade id: (already sold, at what price, of how many)})"""
        sell, part, taken = [], {}, set()
        fired = lambda t: t.gtt_id and (t.owed or self.executor.gtt_last_state(t.gtt_id) in FIRED)
        for n, t in enumerate(legs):
            if not fired(t):
                sell.append(t)
                continue
            what, reason, oid, price, done = self._settle_sale(t)
            sales = []
            if what == "unknown" and not oid:
                sales = self._find_sale(state, t, [x for x in legs[n + 1:] if fired(x)], taken)
                if str(t.gtt_id) in self._named:
                    what, reason, oid, price, done = self._settle_sale(t)
            if what == "unknown" and oid and _day(t.entry_time) != _day() and self._pending_fill.get(t.gtt_id, 0) >= self.FILL_CONFIRM_RETRIES:
                book = self._orders(t)          # a trade of an earlier day: that sale can be too, and an order lives one day
                if book is not None and oid not in {str(o.get("order_id")) for o in book}:
                    what = "dead"
            write_audit_log(f"[GTT_MONITOR] exit side={side} leg={t.leg_number}: GTT_ID={t.gtt_id} had fired, its sale {oid}: {what} filled={done}")
            if what == "filled":
                self._handle_triggered(side=side, state=state, leg=1 if t is state.active_trade else 2,
                                       exit_reason=reason, exit_price=price, exit_order_id=oid)
            elif what == "waits" or (what == "unknown" and (oid or sales is None or sales)):
                state.owe(t, f"{_day()} {exit_reason}")
                self._say_waits(t, blind=bool(sales and not oid))   # it may still fill: a second sale would open a short position
            else:
                sell.append(t)
                if done and price:
                    part[t.trade_id] = (done, price, t.qty)
        return sell, part

    def _sale_of(self, t, gtts: dict) -> tuple:
        """stop_sale() for this half; where Kite names no sale, the one that _find_sale has found."""
        got = stop_sale(self.executor, gtts.get(str(t.gtt_id)))
        return stop_sale(self.executor, self._named[str(t.gtt_id)]) if got[0] == "unknown" and not got[2] and str(t.gtt_id) in self._named else got

    def _settle_sale(self, t) -> tuple:
        """Up to four looks at the sale of a stop order that has fired; if it waits, it is cancelled. → what _sale_of says last."""
        got, asked = ("unknown", None, None, None, 0), False
        for look in range(4):
            if look:
                time.sleep(1)
            try:
                got = self._sale_of(t, {str(g.get("id")): g for g in BT.gtts_strict(self.executor)})
                if got[0] == "waits" and not asked:
                    self.executor.cancel_order(got[2])
                    asked = True
            except Exception as e:
                write_audit_log(f"[GTT_MONITOR] GTT_ID={t.gtt_id} has fired, its sale {got[2]}: ERR={e}")
            if got[0] in ("filled", "dead"):
                break
        return got

    def _find_sale(self, state, t, later: list, taken: set):
        """Kite does not name the sale of this fired stop order: which order is it? Certain only when no other strategy holds the
        contract, and there are no more such sales than halves of this size without a named one (those are alike). Then it is kept
        in _named, and is as good as named. → []: there is none; the sales that can be it; None: Kite's answers do not say now"""
        halves = [x for x in (state.active_trade, state.active_trade_leg2) if x]
        try:
            gtts  = {str(g.get("id")): g for g in BT.gtts_strict(self.executor)}
            names = {str(x.gtt_id): self._sale_of(x, gtts)[2] for x in halves if x is not t}
        except Exception as e:
            write_audit_log(f"[GTT_MONITOR] GTT_ID={t.gtt_id}: its sale is not looked for ERR={e}")
            return None if self._sales_seen(t, taken) != [] else []
        sales = self._sales_seen(t, taken | set(names.values()))
        net   = BT.own_net_qty(self.executor, t.symbol, self.strategy_id, log=write_audit_log)
        if not sales or net is None:
            return sales if BT.LEDGER.shared(t.symbol, self.strategy_id) or not sales else None
        held = sum(x.qty for x in halves)
        if t.owed and net >= held:              # a look later, and nothing is missing: a filled sale is somebody else's
            sales = [o for o in sales if o.get("status") != "COMPLETE"]
        alike = 1 + len([x for x in later if x.qty == t.qty and not names.get(str(x.gtt_id))])
        if sales and len(sales) <= alike:
            if sales[0].get("status") == "COMPLETE" and net > held - t.qty:
                return None                     # filled, and the position does not show it (yet)
            oid, at = str(sales[0]["order_id"]), float(sales[0].get("average_price") or sales[0].get("price") or t.sl_price)
            sale = {"result": {"order_id": oid}}
            self._named[str(t.gtt_id)] = {"orders": [sale] if self._infer_reason({}, at, t) == "GTT_SL" else [{}, sale]}
            taken.add(oid)
            write_audit_log(f"[GTT_MONITOR] GTT_ID={t.gtt_id}: Kite does not name its sale, {oid} is the only one that can be it")
        return sales

    def _orders(self, t):
        """Kite's orders of today, or None: they cannot be read. An empty list says that too, if this trade was bought today."""
        try:
            book = self.executor.get_orders()
        except Exception as e:
            write_audit_log(f"[GTT_MONITOR] order book not read ERR={e}")
            return None
        return book or (None if _day(t.entry_time) == _day() or BT.read_positions(self.executor) is None else [])

    def _sales_seen(self, t, not_these: set):
        """The orders in Kite's book, waiting or filled, that can be the sale of this half's fired stop order. None: it cannot be read."""
        from app.execution.fill_pick import order_ts
        book, ours = self._orders(t), BT.app_order_ids()
        return None if book is None else [
            o for o in book if o.get("tradingsymbol") == t.symbol and o.get("transaction_type") == "SELL" and int(o.get("quantity") or 0) == t.qty
            and o.get("status") not in ON.DEAD and str(o.get("order_id") or "") not in ours | not_these and (order_ts(o) or t.entry_time) >= t.entry_time - 5]

    def _say_waits(self, t, blind: bool = False):
        if blind:
            self._say(t, "blind", (
                f"{t.symbol}: the stop order of this trade has fired, but Kite does not say which order is its sale of {t.qty}, and the app cannot tell it "
                f"from another one on this contract. So the app takes none back, sends no second sale beside it and keeps the trade open. "
                f"Cancel that sale in Kite if it still waits: the app then sells by itself within a minute, as long as the market is open."))
            return
        self._say(t, "owed" if t.owed else "waits", (
            f"{t.symbol}: the stop order of this trade has fired, but its sale of {t.qty} still waits at the exchange. The app sends no second "
            f"sale beside it and keeps the trade open. " + (
                "The app is closing this trade: every half minute, until the market closes, it tries to take that sale back and to sell by itself."
                if t.owed else "It is booked as soon as that one fills. Look at the order in Kite: if it does not fill, change its price there.")))

    def _say(self, t, kind: str, text: str):
        """A critical alert, once per trade, stop order and kind."""
        key = (t.trade_id, str(t.gtt_id), kind)
        if key not in self._said:
            self._said.add(key)
            self._page(text)

    def _page(self, text: str, severity: str = "error"):
        from app.config.strategy_display import codename
        name = codename(self.strategy_id)
        text = text.replace(self.strategy_id, name) if self.strategy_id in text else f"{name}: {text}"
        write_audit_log(f"[GTT_MONITOR][{self.strategy_id}][{severity}] {text}")
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({"message": text, "severity": severity, "strategy_id": self.strategy_id, "mode": "LIVE"})
        except Exception as e:
            write_audit_log(f"[TELEGRAM][CRITICAL_ERROR] {e}")
    # ── BB_WATCHER_20261225 END ──

    # --------------------------------------------------
    # BUG4 FIX (Fix A): Centralised exit-price resolution
    # Called before close_trade() to guarantee a valid price
    # is always written to DB, even during simultaneous exits.
    # --------------------------------------------------

    def _resolve_exit_price(
        self,
        symbol:     str,
        exit_price,
    ):
        """
        Hardened exit-price resolution chain:
          1. Use exit_price if already valid (came from the GTT's own fill)
          2. (── BB_WATCHER_20261225 ── (DEF-296) gone: any completed SELL on the
             contract, which could be another strategy's or an earlier trade's)
          3. LTPStore       — last WebSocket tick (may be stale)
          4. REST kite.ltp()— always fresh; handles stale LTPStore during
                              simultaneous exits (BUG4 scenario)

        Returns the best available price, or None only if every source
        fails (which triggers a clear audit-log warning).
        """
        if exit_price and exit_price > 0:
            return exit_price

        # Source 3: LTPStore (WebSocket tick)
        ltp_store_price = LTPStore.get(symbol)
        if ltp_store_price and ltp_store_price > 0:
            write_audit_log(
                f"[GTT_MONITOR][PRICE_RESOLVE] LTPStore "
                f"symbol={symbol} price={ltp_store_price}"
            )
            return ltp_store_price

        # Source 4: REST kite.ltp() — fresh even when LTPStore is stale.
        # This is the critical fallback for the simultaneous-exit race:
        # one monitor's LTPStore entry may not have updated yet, but
        # REST always returns the current market price.
        # ── BB_WATCHER_20261225 ── (DEF-296) through the executor's public call
        rest_ltp = self._fetch_option_ltp_rest(symbol)
        if rest_ltp:
            return rest_ltp

        write_audit_log(
            f"[GTT_MONITOR][PRICE_RESOLVE][WARN] All price sources exhausted "
            f"for symbol={symbol} — exit_price will be None in DB"
        )
        return None

    # --------------------------------------------------
    # HANDLE TRIGGERED
    # --------------------------------------------------

    def _handle_triggered(
        self,
        side:          str,
        state,
        leg:           int,
        exit_reason:   str,
        exit_price,
        exit_order_id=None,
    ):
        trade_obj = state.active_trade if leg == 1 else state.active_trade_leg2
        if not trade_obj:
            write_audit_log(
                f"[GTT_MONITOR] _handle_triggered: leg{leg} trade_obj is None — skipping"
            )
            return

        symbol   = trade_obj.symbol
        trade_id = trade_obj.trade_id
        gtt_id   = trade_obj.gtt_id

        # BUG4 Fix A: Use the hardened resolution chain before writing to DB.
        # The old inline resolution (kite.orders() → LTPStore) missed the
        # REST kite.ltp() fallback, leaving exit_price=None when both monitors
        # raced simultaneously. _resolve_exit_price() adds REST as the final
        # source, guaranteeing the DB record always gets a valid numeric price.
        exit_price = self._resolve_exit_price(
            symbol=symbol,
            exit_price=exit_price,
        )

        # ── BB_WATCHER_20261225 ── (DEF-296) KILL must not count this half, or the sale that closed it, for the other
        # one; and no other strategy may take that sale for its own.
        ON.leg_booked(self.strategy_id, symbol, gtt_id, exit_order_id, trade_obj.qty)
        BT.claim_orders([exit_order_id])

        # Write this leg to DB
        try:
            close_trade(
                trade_id=trade_id,
                exit_price=exit_price,
                exit_order_id=exit_order_id or str(gtt_id),
                exit_reason=exit_reason,
            )
        except Exception as e:
            write_audit_log(f"[GTT_MONITOR][CLOSE_FAIL] trade_id={trade_id} ERR={e}")
            return

        write_audit_log(
            f"[GTT_MONITOR][TRADE_CLOSED] "
            f"STRATEGY={self.strategy_id} side={side} leg={leg} "
            f"trade_id={trade_id} reason={exit_reason} exit={exit_price}"
        )

        self._write_exit_signal_to_chart(side=side, exit_reason=exit_reason)

        # ── BB_WATCHER_20261225 ── (DEF-296) only this half is closed; what follows for the other one: _close_half
        state.clear_leg(trade_obj)
        if not state.in_trade:
            self.signal_engine.notify_exit(side)
            write_audit_log(f"[GTT_MONITOR] full trade done. side={side}")

        self._send_telegram(
            trade_id=trade_id, trade_obj=trade_obj,
            side=side, leg=leg,
            exit_price=exit_price,
            exit_reason=exit_reason,
        )

    # --------------------------------------------------
    # BUG3 FIX: TRAILING SL — place-first, cancel-after
    # --------------------------------------------------

    def _apply_trailing_sl(self, side: str, state):
        """
        Replace GTT2 with a new GTT where SL = entry_price (breakeven).
        TP2 is kept intact.

        SAFETY ORDER:
          1. Fetch fresh REST LTP for the option (not LTPStore — may be stale)
          2. Validate: if current LTP ≤ breakeven_sl, skip (trade already at loss)
          3. Validate: Zerodha requires |last_price - trigger| > 0.25%
          4. PLACE new GTT first — if this fails, old GTT remains, leg2 stays protected
          5. Only CANCEL old GTT after new one is confirmed
          6. Update state with new gtt_id
        """
        leg2 = state.active_trade_leg2
        if not leg2:
            return

        entry_price = leg2.entry_price
        old_gtt_id  = leg2.gtt_id
        symbol      = leg2.symbol
        qty         = leg2.qty

        # Breakeven SL = entry price rounded to NFO tick (0.05)
        breakeven_sl = round(round(entry_price / 0.05) * 0.05, 2)

        if breakeven_sl <= 0:
            write_audit_log(
                f"[GTT_MONITOR][TRAILING_SL] Invalid breakeven "
                f"(entry_price={entry_price}) — skipping"
            )
            return

        # --------------------------------------------------
        # Step 1: Fetch FRESH REST LTP for the option.
        # LTPStore holds the last WS tick which may be stale
        # (e.g. still near entry price). Zerodha needs the
        # actual current market price as last_price parameter.
        # --------------------------------------------------
        current_ltp = self._fetch_option_ltp_rest(symbol)

        if current_ltp is None or current_ltp <= 0:
            # REST failed — fall back to LTPStore
            current_ltp = LTPStore.get(symbol)
            if current_ltp:
                write_audit_log(
                    f"[GTT_MONITOR][TRAILING_SL] REST LTP unavailable — "
                    f"using LTPStore ltp={current_ltp} for {symbol}"
                )

        if not current_ltp or current_ltp <= 0:
            write_audit_log(
                f"[GTT_MONITOR][TRAILING_SL] Cannot determine current LTP for "
                f"{symbol} — leaving original GTT in place (protected)"
            )
            return

        # --------------------------------------------------
        # Step 2: Guard — if LTP ≤ breakeven_sl the trade is
        # already at or below entry. Trailing SL makes no
        # sense here; leave original GTT2 in place.
        # --------------------------------------------------
        if current_ltp <= breakeven_sl:
            write_audit_log(
                f"[GTT_MONITOR][TRAILING_SL] LTP={current_ltp:.2f} ≤ "
                f"breakeven={breakeven_sl:.2f} — trade at loss, "
                f"keeping original GTT (protected)"
            )
            return

        # --------------------------------------------------
        # Step 3: Zerodha requires |last_price - trigger| > 0.25%.
        # Check before attempting placement to give a clear log
        # rather than a cryptic 500 error.
        # --------------------------------------------------
        min_gap = current_ltp * 0.0025
        if (current_ltp - breakeven_sl) <= min_gap:
            write_audit_log(
                f"[GTT_MONITOR][TRAILING_SL] Gap too small — "
                f"current_ltp={current_ltp:.2f} breakeven_sl={breakeven_sl:.2f} "
                f"gap={current_ltp - breakeven_sl:.2f} required>{min_gap:.2f}. "
                f"Keeping original GTT (protected)"
            )
            return

        # --------------------------------------------------
        # Step 4: PLACE NEW GTT FIRST.
        # If placement fails for any reason, old GTT remains
        # active and leg2 stays protected. We do NOT cancel
        # the old GTT until we have confirmed the new one.
        # --------------------------------------------------
        new_gtt_id = None
        try:
            new_gtt_id = self.executor.place_gtt_oco(
                symbol=symbol,
                qty=qty,
                sl_price=breakeven_sl,
                tp_price=leg2.tp_price,
                last_price=current_ltp,
            )
            write_audit_log(
                f"[GTT_MONITOR][TRAILING_SL] New GTT placed successfully — "
                f"symbol={symbol} sl_breakeven={breakeven_sl:.2f} "
                f"tp2={leg2.tp_price:.2f} ltp={current_ltp:.2f} "
                f"new_gtt_id={new_gtt_id}"
            )
        except Exception as e:
            write_audit_log(
                f"[GTT_MONITOR][TRAILING_SL] New GTT placement FAILED — "
                f"symbol={symbol} breakeven_sl={breakeven_sl:.2f} "
                f"ltp={current_ltp:.2f} ERR={e}. "
                f"Original GTT2={old_gtt_id} remains active — leg2 PROTECTED."
            )
            return  # Old GTT still active — do NOT cancel

        # --------------------------------------------------
        # Step 5: CANCEL OLD GTT only after new one confirmed.
        # ── BB_WATCHER_20261225 ── (DEF-296) Two stop orders for one half sell it twice (both have the
        # same target): exactly one may stay. The old one must be seen to be gone, and not because it has fired:
        # then its sale is the exit. In both cases the new one is taken back, and the old one stays in the state.
        # Neither can be deleted: the user is told, and the app goes on trying (_gtt_kill).
        # --------------------------------------------------
        # Gone does not say whether it had fired: then its sale is among Kite's orders.
        gone = not old_gtt_id or bool(self.executor.cancel_gtt_verified(old_gtt_id))
        old_fired = bool(gone and old_gtt_id) and self._had_fired(leg2)
        if gone and not old_fired:
            state.update_leg2_gtt(new_gtt_id=new_gtt_id, new_sl_price=breakeven_sl)
            return
        if self._deleted(new_gtt_id):
            write_audit_log(f"[GTT_MONITOR][TRAILING_SL] old GTT2={old_gtt_id} {'has fired' if old_fired else 'could not be deleted'} "
                            f"— new GTT={new_gtt_id} taken back, the old one is watched")
            return
        if old_fired and self.executor.gtt_last_state(new_gtt_id) in FIRED:
            self._say(leg2, "two", (
                f"{symbol}: both stop orders (GTT) of the same position of {qty} have fired while the app was replacing one by the other. "
                f"Look at Kite now: cancel a sale that still waits, and if the position there is short, buy {qty} back."))
            return
        if not old_fired:
            state.update_leg2_gtt(new_gtt_id=new_gtt_id, new_sl_price=breakeven_sl)
        extra = new_gtt_id if old_fired else old_gtt_id
        self._gtt_kill.add(extra, symbol, "trailing stop: the other of two")
        self._say(leg2, "two", (
            f"{symbol}: there are two stop orders (GTT) for the same position of {qty}, and Kite did not let the app delete one of them. "
            f"Delete the stop order {extra} in Kite: if both fire, the second one opens a short position. The app keeps trying too."))

    def _had_fired(self, t) -> bool:
        """── BB_WATCHER_20261225 ── (DEF-296) This half's stop order is gone: is one of the sales in Kite's book its own? Not one that
        Kite names as the sale of another stop order. "deleted" alone is no proof that it never fired (the app asks for the delete first and
        looks then), so only this counts: Kite says deleted, names no sale for it, that sale is filled, and nothing is missing in the position."""
        state = self.executor.gtt_last_state(t.gtt_id)
        if state in FIRED:
            return True
        own, others = set(), set()
        for g in BT.read_gtts(self.executor) or []:
            for o in g.get("orders") or []:
                res = o.get("result") or {}
                (own if str(g.get("id")) == str(t.gtt_id) else others).add(str((res.get("order_result") or {}).get("order_id") or res.get("order_id")))
        sales = self._sales_seen(t, others)
        net   = BT.own_net_qty(self.executor, t.symbol, self.strategy_id) if sales else None
        if net is None:
            return False
        if state in ("deleted", "cancelled") and net >= t.qty:
            sales = [o for o in sales if o.get("status") != "COMPLETE" or str(o.get("order_id")) in own]
        return bool(sales)

    def _deleted(self, gtt_id) -> bool:
        """── BB_WATCHER_20261225 ── (DEF-296) seen to be gone, without having fired."""
        return bool(self.executor.cancel_gtt_verified(gtt_id)) and self.executor.gtt_last_state(gtt_id) not in FIRED

    # --------------------------------------------------
    # REST LTP FETCH FOR OPTION
    # --------------------------------------------------

    def _fetch_option_ltp_rest(self, symbol: str) -> float:
        """
        Fetch fresh REST LTP for an NFO option symbol.
        Returns float or None on failure.
        """
        try:
            ltp = self.executor.resolve_ltp(symbol)   # ── BB_WATCHER_20261225 ── (DEF-296) was the private _kite
            if ltp and ltp > 0:
                write_audit_log(
                    f"[GTT_MONITOR][TRAILING_SL] REST LTP for {symbol} = {ltp:.2f}"
                )
                return float(ltp)
        except Exception as e:
            write_audit_log(
                f"[GTT_MONITOR][TRAILING_SL] REST LTP fetch failed "
                f"symbol={symbol} ERR={e}"
            )
        return None

    # --------------------------------------------------
    # EXIT RESOLUTION
    # --------------------------------------------------

    def _infer_reason(self, gtt: dict, exit_price: float, trade_obj) -> str:
        trigger_values = gtt.get("trigger_values") or []

        if exit_price and len(trigger_values) == 2:
            dist_sl = abs(exit_price - trigger_values[0])
            dist_tp = abs(exit_price - trigger_values[1])
            reason  = "GTT_SL" if dist_sl <= dist_tp else "GTT_TP"
            write_audit_log(
                f"[GTT_MONITOR] Reason inferred from fill vs triggers: "
                f"fill={exit_price} → {reason}"
            )
            return reason

        if exit_price and trade_obj:
            sl_price = trade_obj.sl_price
            tp_price = trade_obj.tp_price
            if sl_price and tp_price:
                dist_sl = abs(exit_price - sl_price)
                dist_tp = abs(exit_price - tp_price)
                return "GTT_SL" if dist_sl <= dist_tp else "GTT_TP"
            if sl_price and exit_price <= sl_price * 1.02:
                return "GTT_SL"

        if len(trigger_values) == 2:
            condition  = gtt.get("condition") or {}
            last_price = condition.get("last_price") or 0
            dist_sl    = abs(last_price - trigger_values[0])
            dist_tp    = abs(last_price - trigger_values[1])
            return "GTT_SL" if dist_sl <= dist_tp else "GTT_TP"

        if len(trigger_values) == 1:
            return "GTT_SL"

        return "BROKER_EXIT"

    # --------------------------------------------------
    # CHART MARKER
    # --------------------------------------------------

    def _write_exit_signal_to_chart(self, side: str, exit_reason: str):
        """
        Write EXIT_CE / EXIT_PE signal into futures_candles for the current
        3-minute bucket so BBPanel shows ✕ markers for all exit types.

        FIX C3: Uses strategy-specific signal column so BB_V2 exits appear
        on the correct chart overlay without overwriting BB_V1 signals.
        """
        try:
            from app.core.engine_registry import BB_ENGINE_REGISTRY
            from app.db.futures_candles_repo import insert_candle

            if not BB_ENGINE_REGISTRY:
                return

            # Find the engine for THIS strategy (not necessarily [0])
            engine = next(
                (e for e in BB_ENGINE_REGISTRY
                if getattr(e, "STRATEGY_ID", None) == self.strategy_id),
                BB_ENGINE_REGISTRY[0],   # safe fallback — same fut_symbol
            )

            fut_symbol    = engine.fut_symbol
            now           = int(time.time())
            bucket_ts     = (now // 180) * 180
            signal_action = f"EXIT_{side}"
            ltp           = LTPStore.get(fut_symbol) or 0.0

            is_v2 = (self.strategy_id == "BB_V2")

            insert_candle(
                symbol=fut_symbol,
                timeframe="3m",
                ts=bucket_ts,
                open_=ltp, high=ltp, low=ltp, close=ltp,
                indicators=None,
                # V1 path
                signal_action=(signal_action if not is_v2 else None),
                signal_reason=(exit_reason   if not is_v2 else None),
                # V2 path — isolated column, never clobbers V1
                signal_action_v2=(signal_action if is_v2 else None),
                signal_reason_v2=(exit_reason   if is_v2 else None),
            )

            write_audit_log(
                f"[GTT_MONITOR] Chart exit signal written: "
                f"strategy={self.strategy_id} symbol={fut_symbol} "
                f"ts={bucket_ts} signal={signal_action} col={'_v2' if is_v2 else ''}"
            )

        except Exception as e:
            write_audit_log(
                f"[GTT_MONITOR] Chart exit signal write failed (non-fatal): {e}"
            )

    # --------------------------------------------------
    # TELEGRAM
    # --------------------------------------------------

    def _send_telegram(
        self,
        trade_id:    str,
        trade_obj,
        side:        str,
        leg:         int,
        exit_price,
        exit_reason: str,
    ):
        """
        BUG4 Fix B: Read exit_price from the DB record as the primary source.

        close_trade() is always called before _send_telegram(), so the DB
        is the authoritative source for exit_price. Using the local
        exit_price parameter alone risks P&L = 0 when the parameter is None
        (simultaneous-exit race) because the old code fell back to
        entry_price: safe_exit = exit_price if ... else entry_price.

        Resolution priority:
          1. db_trade["exit_price"] — written by close_trade() moments ago
          2. exit_price parameter   — may be None in simultaneous-exit races
          3. None                   — pnl reported as None (never silently 0)
        """
        try:
            from app.api.telegram_api import notify_tp_exit, notify_sl_exit, notify_manual_exit

            db_trade    = get_trade_by_id(trade_id)
            entry_price = db_trade.get("entry_price") if db_trade else None

            # BUG4 Fix B: DB is authoritative — use it first.
            # Fall back to the parameter only if DB exit_price is NULL
            # (e.g. close_trade() somehow received None despite _resolve_exit_price).
            # NEVER fall back to entry_price — that silently produces P&L = 0.
            db_exit   = db_trade.get("exit_price") if db_trade else None
            safe_exit = db_exit if db_exit is not None else exit_price

            if safe_exit is None:
                write_audit_log(
                    f"[GTT_MONITOR][TELEGRAM_WARN] exit_price is None for "
                    f"trade_id={trade_id} symbol={trade_obj.symbol} — "
                    f"P&L will be reported as None"
                )

            qty = trade_obj.qty
            pnl = (
                (safe_exit - entry_price) * qty
                if safe_exit is not None and entry_price is not None
                else None
            )

            payload = {
                "strategy_id":  self.strategy_id,
                "mode":         "live",
                "symbol":       trade_obj.symbol,
                "side":         side,
                "leg":          leg,
                "qty":          qty,
                "entry_price":  entry_price,
                "exit_price":   safe_exit,
                "pnl":          pnl,
            }
            if exit_reason == "GTT_TP":
                notify_tp_exit(payload)
            elif exit_reason == "GTT_SL":
                notify_sl_exit(payload)
            else:
                payload["exit_reason"] = exit_reason
                notify_manual_exit(payload)

        except Exception as e:
            write_audit_log(f"[GTT_MONITOR][TELEGRAM_FAIL] {e}")