# backend/app/engine/snx_v1/sphinx_manager.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": fills, rows, alerts and the KILL path.
#
# The decisions are LiveDay's (sphinx_live.py) and the engine's; this class books them. Built on Beacon's and Ember's
# managers:
#   * any persistence import that failed REFUSES new entries (never trade from memory);
#   * paper_trades rows: group_id "SNX", trade_class = the leg (evening, morning, break), candle_ts = the signal minute's
#     candle, sl_price / tp_price = stop / target (0 = none);
#   * one lock around every buy and sale: the engine, KILL, "square off" and the 15:23 job may come at the same moment, and
#     only one of them may send an order.
# LIVE (off until Anbu switches it on in Settings):
#   * a buy is sent once. Confirmed: a position. Cancelled with a part filled: a position of that part. Nothing filled: no
#     trade. Not to be settled at all: no position is guessed, a loud alert, and no more real buys that day;
#   * a sale reads the holdings first (cannot be read = no order, tried again; nothing there = only the row is closed),
#     then sells what is there and follows the order until it is settled. An order nobody could settle is asked about
#     again before anything else is sent;
#   * after a restart of the app the orders it sent earlier in the day are looked up first (broker_truth keeps whose order it
#     is): a sale that still works is followed, never sent twice; a buy that still works, or that filled and is in no trade,
#     stops real buys for the day;
#   * no stop order at the broker: stop, target and the timed sales are the engine's, while the app runs.
# Against the backtest: the paper fill is the price of the moment (the backtest pays the next minute's close and a small
# slippage); the stop sells at the first price seen at or under it, looked at every 2 seconds (the backtest: at the stop);
# while the app is closed nothing watches the position.
from __future__ import annotations

import threading
import time
import uuid
from typing import Callable, List, Optional, Tuple

from app.engine.snx_v1.sphinx_feed import day_start

try:
    from app.risk import execution_modes as _xm
except Exception:                                          # standalone tests
    class _xm:                                             # type: ignore
        @staticmethod
        def normalize(raw, default="PAPER"):
            m = str(raw or default).strip().upper().replace("+", "_").replace(" ", "_")
            return m if m in ("OFF", "PAPER", "LIVE", "PAPER_LIVE") else default

STRATEGY_ID = "SNX_V1"
GROUP = "SNX"
INDEX_LOT = 20                     # Sensex units a lot, only when neither Settings nor the contract says it
NEEDS = ("place_buy", "place_market_sell", "get_order_fill", "cancel_order", "get_open_positions_or_none")
FILL_S, SETTLE_S = 20.0, 8.0       # a real buy: so long to fill, then cancelled and so long to settle
LEG_WORDS = {"evening": "Evening trade", "morning": "Morning breakout", "break": "Range break"}
EXIT_WORDS = {"SL": "stop", "TP": "target", "TIME": "time exit", "NEXT_MORNING": "09:16 sale",
              "MAKE_ROOM": "sold for the evening trade", "EOD": "square-off", "KILL": "KILL", "MANUAL": "closed by hand",
              "STALE": "stale row", "BROKER_FLAT": "closed at Zerodha already"}

_DEGRADED: List[str] = []

try:
    from app.event_bus.audit_logger import write_audit_log
except ImportError:
    _DEGRADED.append("audit_logger")

    def write_audit_log(msg):                              # type: ignore
        print(msg)

try:
    from app.event_bus.inapp_events import record_alert
except ImportError:
    _DEGRADED.append("inapp_events")

    def record_alert(*a, **k):                             # type: ignore
        print("ALERT", a, k)

try:
    from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade, get_conn
except ImportError:
    _DEGRADED.append("paper_trades_repo")
    insert_paper_trade = close_paper_trade = get_conn = None  # type: ignore

try:
    from app.config.strategy_loader import load_strategy_config
except ImportError:
    _DEGRADED.append("strategy_loader")
    load_strategy_config = None  # type: ignore

try:
    from app.trading.zerodha_charges_calc import calculate_option_charges
    from app.utils.fo_exchange import charge_kw
except ImportError:
    _DEGRADED.append("charges")
    calculate_option_charges = charge_kw = None  # type: ignore


class SphinxPosition:
    def __init__(self, **k):
        self.sell_order: Optional[str] = None              # a real sale nobody could settle yet
        self.sold_units, self.sold_value = 0, 0.0          # the part of a real position that is sold already
        self.priced = False                                # mark is a price really seen, not the buying price
        self.resumed = False                               # taken up after a restart: an earlier sale may still be at Zerodha
        self.__dict__.update(k)


class SphinxManager:
    """One instance per process. The engine calls open_trade / close_trade; the state route reads pos and day_stats;
    kill_switch calls kill_adapter()."""

    _LOUD_WHEN_OFF = frozenset({"STALE_ROW", "STALE_FAIL", "CLOSE_ROW_FAIL", "PERSIST_DOWN", "ROW_FAIL", "LIVE_ROW_FAIL",
                                "DOUBLE_ENTRY", "EOD_BACKSTOP", "SNX_EXIT_STUCK", "BROKER_UNREADABLE", "BROKER_FLAT",
                                "FILL_TIMEOUT"})

    def __init__(self, executor=None, *, cfg_fn: Optional[Callable] = None, notifier=None,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep):
        self.executor = executor
        self.cfg_fn = cfg_fn
        self.notifier = notifier
        self.clock, self.sleep = clock, sleep
        self.pos: Optional[SphinxPosition] = None
        self.price_fn: Optional[Callable[[str], Optional[float]]] = None      # the engine's: what the option sells for now
        self.lock = threading.RLock()
        self._allow_degraded = False                       # tests only
        self.day_stats = {"entries": 0, "exits": {}, "refused": None}
        self._said = set()
        self.last_net: Optional[float] = None
        self.no_live: Optional[str] = None                 # why no more real buys today
        self._wait_n, self._wait_until = 0, 0.0            # back-off of a real sale
        self._buys_known = False                           # this run has looked for buys of today from before a restart

    # ── config / mode ──
    def cfg(self) -> dict:
        if self.cfg_fn:
            return self.cfg_fn() or {}
        if load_strategy_config is None:
            return {}
        try:
            return load_strategy_config(STRATEGY_ID) or {}
        except Exception:
            return {}

    def mode(self) -> str:
        m = _xm.normalize(self.cfg().get("trade_execution_mode", "PAPER"))
        return "LIVE" if m == "PAPER_LIVE" else m          # the paper twin is booked by paper_trades_repo

    def attach_executor(self, executor) -> None:
        self.executor = executor

    def qty(self, lot: Optional[int] = None) -> Tuple[int, int, int]:
        cfg = self.cfg()
        lots = max(1, int(cfg.get("lots") or 1))
        lot_size = int(cfg.get("lot_size") or 0) or int(lot or 0) or INDEX_LOT
        return lots, lot_size, lots * lot_size

    def net_of(self, entry: float, exit_px: float, qty: int, symbol: str = "SENSEX") -> float:
        """After charges, exactly as the row's net_pnl is worked out (BSE's rate for a Sensex option)."""
        ch = 0.0
        if calculate_option_charges is not None:
            ch = calculate_option_charges(entry_price=float(entry), exit_price=float(exit_px), qty=int(qty),
                                          direction="LONG", **charge_kw(symbol)).total_charges
        return round((float(exit_px) - float(entry)) * int(qty) - ch, 2)

    # ── alerts ──
    def _alert(self, code, msg, severity="warning"):
        write_audit_log(f"[SNX][{code}] {msg}")
        try:
            m = str(self.mode() or "PAPER").upper()
        except Exception:
            m = "PAPER"
        pos = self.pos
        if m == "OFF" and pos is None and code not in self._LOUD_WHEN_OFF:
            write_audit_log(f"[SNX][{code}][OFF_QUIET] strategy OFF and flat — kept out of the bell")
            return
        live = m == "LIVE" or (pos is not None and pos.mode == "LIVE")
        try:
            record_alert(code, msg, severity=severity, strategy_id=STRATEGY_ID, mode="live" if live else m.lower())
        except Exception:
            pass

    def alert_once(self, key, code, msg, severity="warning"):
        if key in self._said:
            return
        self._said.add(key)
        self._alert(code, msg, severity)

    def new_day(self):
        self.day_stats = {"entries": 0, "exits": {}, "refused": None}
        self._said = set()
        self.no_live = None

    def _notify(self, fn_name, payload):
        target = self.notifier
        if target is None:
            try:
                from app.api import telegram_api as target
            except Exception:
                return
        try:
            getattr(target, fn_name)(payload)
        except Exception as e:
            write_audit_log(f"[SNX][NOTIFY_FAIL] {fn_name}: {e!r}")

    # ── entry ──
    def open_trade(self, *, symbol: str, token: int, side: str, leg: str, ltp: Optional[float], sig_ts: int,
                   stop_frac: Optional[float] = None, target_frac: Optional[float] = None, lot: Optional[int] = None,
                   note: str = "") -> Optional[float]:
        """Buy one option. Returns the fill price, or None when nothing was bought (each refusal alerts)."""
        with self.lock:
            if _DEGRADED and not self._allow_degraded:
                self._alert("PERSIST_DOWN", f"degraded imports {_DEGRADED} — REFUSING to trade (never trade from memory)",
                            "critical")
                return None
            if self.pos is not None:
                self._alert("DOUBLE_ENTRY", f"{symbol} refused — a position is already open (one trade at a time)", "error")
                return None
            mode = self.mode()
            if mode == "OFF":
                write_audit_log(f"[SNX][MODE_OFF] {leg} {symbol} entry ignored — strategy OFF")
                return None
            if not ltp or float(ltp) <= 0:
                self._alert("NO_QUOTE", f"{symbol}: no price for the option right now — nothing bought", "error")
                return None
            lots, lot_size, qty = self.qty(lot)
            fill, part = round(float(ltp), 2), False
            if mode == "LIVE":
                got = self._buy_live(symbol, token, qty, leg)
                if got is None:
                    return None
                fill, bought = round(got[0], 2), int(got[1])
                part, qty = bought < qty, bought
                lots = max(1, qty // lot_size)
            stop = fill * (1 - stop_frac) if stop_frac else None
            target = fill * (1 + target_frac) if target_frac else None
            stop_px, target_px = (round(x, 2) if x else None for x in (stop, target))
            pid = str(uuid.uuid4())
            try:
                insert_paper_trade(
                    paper_trade_id=pid, strategy_name=STRATEGY_ID, trade_mode=mode, symbol=symbol, token=int(token or 0),
                    side=side, entry_price=fill, candle_ts=int(sig_ts), sl_price=float(stop_px or 0.0),
                    tp_price=float(target_px or 0.0), rr=round(target_frac / stop_frac, 2) if stop_frac and target_frac else 0.0,
                    lots=lots, lot_size=lot_size, qty=qty, trade_direction="LONG", group_id=GROUP, trade_class=leg)
            except Exception as e:
                if mode != "LIVE":
                    self._alert("ROW_FAIL", f"{symbol}: {e!r} — paper entry not stored, nothing bought", "error")
                    return None
                self._alert("LIVE_ROW_FAIL", f"{symbol}: {e!r} — {qty} units are OPEN AT ZERODHA and could not be saved. The app "
                            "watches them until it is closed; after a restart it would not know them.", "critical")
                pid = None
            self.pos = SphinxPosition(row_id=pid, symbol=symbol, token=int(token or 0), side=side, leg=leg, entry_px=fill, qty=qty,
                                      lots=lots, mode=mode, sl=stop, tp=target, entry_ts=int(self.clock()), sig_ts=int(sig_ts),
                                      mark=fill, priced=True, carried=False)
            self.day_stats["entries"] += 1
            write_audit_log(f"[SNX][ENTRY][{mode}] {leg} {symbol} @ {fill} stop={stop_px} target={target_px} qty={qty} {note}")
            if part and not self.no_live:                  # (an unsettled order has said so itself: its rest may still fill)
                self._alert("SNX_PART_FILL", f"{symbol}: only {qty} units were bought, the rest of the order was cancelled. The app "
                            "goes on with these.", "warning")
        self._notify("notify_trade_entry", {
            "strategy_id": STRATEGY_ID, "mode": mode, "symbol": symbol, "side": side, "entry_price": fill, "quantity": qty,
            "sl": stop_px, "tp": target_px, "note": f"Sphinx · {LEG_WORDS.get(leg, leg)} · {note}".strip(" ·")})
        return fill

    # ── LIVE orders ──
    @staticmethod
    def _sure_no(e) -> bool:
        """True = the order certainly never reached Zerodha, or Zerodha said no."""
        if type(e).__name__ in ("TradingDisabledError", "OpenRefused", "CloseRefused", "RelayBrokerRejection", "InputException",
                                "OrderException", "MarginException", "TokenException", "PermissionException"):
            return True
        return str(e).startswith(("INVALID_", "SELL_INVALID_QTY", "BROKER_NOT_READY", "LTP unavailable", "TRADING_DISABLED",
                                  "OPEN_GUARD", "ACCOUNT_GUARD", "KILL"))

    def _held(self, symbol: str) -> Optional[int]:
        """Units of the option in the account, None = the positions could not be read."""
        try:
            rows = self.executor.get_open_positions_or_none()
        except Exception as e:
            write_audit_log(f"[SNX][HOLDINGS] {symbol}: {e!r}")
            return None
        if rows is None:
            return None
        return sum(int(p.get("quantity") or p.get("qty") or 0) for p in rows if (p.get("tradingsymbol") or p.get("symbol")) == symbol)

    def _sent_today(self, opens: bool) -> Optional[List[dict]]:
        """This strategy's own real orders of today (buys or sales), as Zerodha lists them now, also those from before a restart
        of the app. [] = it sent none; None = the list could not be read."""
        try:
            from app.execution import broker_truth as BT
            mine = {oid for oid, (who, op) in BT.order_owners().items() if who == STRATEGY_ID and op == opens}
            if not mine:
                return []
            listed = self.executor.get_orders() or []      # an empty list although it sent some = not read (no session)
            return [o for o in listed if str(o.get("order_id")) in mine] if listed else None
        except Exception as e:
            write_audit_log(f"[SNX][ORDERS] {e!r}")
            return None

    @staticmethod
    def _works(o: dict) -> bool:
        return str(o.get("status") or "").upper() not in ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED")

    def _loose_buy(self) -> Optional[str]:
        """A real buy of today from before a restart that nobody follows. -> what is wrong, None = nothing."""
        sent = self._sent_today(True)
        if sent is None:
            return "Zerodha's list of today's orders cannot be read"
        booked: dict = {}
        if sent:
            try:
                for r in self._rows("SELECT symbol, qty FROM paper_trades WHERE strategy_name=? AND trade_mode='LIVE' AND candle_ts >= ?"
                                    " AND paper_trade_id NOT LIKE 'SHD:%'", (STRATEGY_ID, day_start(int(self.clock())))):
                    booked[r["symbol"]] = booked.get(r["symbol"], 0) + int(r["qty"])
            except Exception as e:
                return f"the trade book cannot be read ({e!r})"
        for o in sent:
            sym = str(o.get("tradingsymbol"))
            booked[sym] = booked.get(sym, 0) - int(o.get("filled_quantity") or 0)
            if self._works(o):
                return f"the order {o.get('order_id')} for {sym} from before the restart still works at Zerodha"
        lost = next((s for s, n in booked.items() if n < 0), None)
        return f"{lost} was bought before the restart and is in no trade of the app" if lost else None

    def _drive(self, order_id, symbol: str, side: str):
        from app.execution.exit_order_driver import drive_exit_order
        kw = dict(chase_s=FILL_S, settle_s=SETTLE_S, repeg=False) if side == "BUY" else {}
        return drive_exit_order(self.executor, str(order_id), symbol=symbol, side=side, log=write_audit_log, sleep=self.sleep,
                                clock=self.clock, **kw)

    def _buy_live(self, symbol: str, token: int, qty: int, leg: str) -> Optional[Tuple[float, int]]:
        """One real buy order. -> (average price, units bought) or None: nothing bought, or nothing that is certain."""
        if self.executor is None:
            self._alert("NO_EXECUTOR", f"{symbol}: Live is on, but the app has no order connection — nothing bought", "error")
            return None
        missing = [m for m in NEEDS if not callable(getattr(self.executor, m, None))]
        if missing:
            self._alert("EXEC_CONTRACT", f"LIVE blocked — the executor has no {missing}; no order was sent", "error")
            return None
        if self.no_live:
            self._alert("NO_NEW_TRADES", f"Sphinx: BUY {symbol} not sent, no more real buys today ({self.no_live}).", "error")
            return None
        before = self._held(symbol)
        if before is None:
            self._alert("OPEN_GUARD_UNKNOWN", f"{symbol}: the positions at Zerodha cannot be read — no order was sent", "error")
            return None
        if not self._buys_known:                           # the first real buy of this run: is one from before a restart left?
            loose = self._loose_buy()
            if loose:
                self._alert("NO_NEW_TRADES", f"Sphinx: BUY {symbol} not sent ({loose}). Look at Orders and Positions in Kite.", "critical")
                return None
            self._buys_known = True
        # the account-wide rule (OPEN_GUARD_20261217, CL-27): a contract another strategy is short on this account is not
        # bought, nothing is bought while the holdings cannot be read, and a free one is claimed. place_buy asks once more.
        try:
            from app.execution import broker_truth as _BT
            og = _BT.open_claim(symbol, STRATEGY_ID, "BUY", int(qty))
        except Exception as e:                             # never open blind
            _BT, og = None, f"the open-order check is unavailable ({e!r})"
        if og:
            if _BT is not None:
                _BT.open_refused(STRATEGY_ID, "BUY", symbol, og, where="signal skipped", final=True)
            else:
                self._alert("OPEN_GUARD_UNKNOWN", f"{symbol}: {og} — no order was sent", "error")
            return None
        try:
            order_id, _, _ = self.executor.place_buy(symbol, int(token or 0), int(qty))
        except Exception as e:
            if self._sure_no(e):
                self._alert("BUY_FAIL", f"{symbol}: {e!r} — no order", "error")
                return None
            return self._settle_unknown(symbol, qty, before, f"no clear answer to the order ({e!r})")
        r = self._drive(order_id, symbol, "BUY")
        if r.outcome == "FILLED" and r.avg_price > 0:
            return r.avg_price, int(r.filled_qty or qty)
        if r.outcome == "DEAD":
            if r.filled_qty > 0 and r.avg_price > 0:
                return r.avg_price, int(r.filled_qty)
            self._alert("BUY_DEAD", f"{symbol} order {order_id} {r.status}: {r.message or 'not filled, cancelled'}", "error")
            return None
        return self._settle_unknown(symbol, qty, before, f"order {order_id} is not settled (status {r.status})", r)

    def _settle_unknown(self, symbol: str, qty: int, before: int, why: str, r=None) -> Optional[Tuple[float, int]]:
        """Nobody knows how a buy order ended: what the account holds more than before is ours; no real buy after it today."""
        self.no_live = f"the order for {symbol} was never confirmed"
        now = self._held(symbol)
        more = None if now is None else max(0, now - before)
        if more:
            px = float(getattr(r, "avg_price", 0) or 0) or self._bought_at(symbol) or 0.0
            if px > 0:
                self._alert("FILL_TIMEOUT", f"{symbol}: {why}. Zerodha shows {more} units more than before: the app takes them as "
                            "this trade and watches them." + ("" if more >= int(qty) else " The rest of the order may still fill: cancel it "
                            "in Kite under Orders.") + " No more real buys today.", "critical")
                return px, min(more, int(qty))
        self._alert("FILL_TIMEOUT", f"{symbol}: {why}. The app has no trade from it and sends no second order. Look at Orders and "
                    "Positions in Kite: a late fill would be a position the app does not know. No more real buys today.", "critical")
        return None

    def _bought_at(self, symbol: str) -> Optional[float]:
        try:
            for p in self.executor.get_open_positions_or_none() or []:
                if (p.get("tradingsymbol") or p.get("symbol")) == symbol:
                    return float(p.get("average_price") or p.get("avg_price") or 0) or None
        except Exception:
            pass
        return None

    def _wait(self) -> float:
        self._wait_n += 1
        s = min(60.0, 5.0 * self._wait_n)
        self._wait_until = self.clock() + s
        return s

    def _sell_live(self, pos: SphinxPosition, px: float, reason: str) -> Optional[Tuple[float, str]]:
        """The real sale. -> (price of the whole position, reason to store), None = not (fully) sold yet: tried again."""
        if self.executor is None:
            self.alert_once(f"noexec{pos.symbol}", "NO_EXECUTOR", f"{pos.symbol} cannot be sold: the app has no order connection. "
                            "Sell it in Kite.", "critical")
            self._wait()
            return None
        if pos.resumed and not pos.sell_order:             # was a sale sent before the restart? It may still work at Zerodha
            sent = self._sent_today(False)
            if sent is None:
                s = self._wait()
                self._alert("BROKER_UNREADABLE", f"{pos.symbol}: Zerodha's list of today's orders cannot be read — no order sent, tried "
                            f"again in {s:.0f} s", "error")
                return None
            pos.resumed = False
            pos.sell_order = next((str(o.get("order_id")) for o in sent if o.get("tradingsymbol") == pos.symbol and self._works(o)), None)
        if pos.sell_order:                                 # an earlier sale nobody could settle: ask first, send nothing
            r = self._drive(pos.sell_order, pos.symbol, "SELL")
            if r.outcome == "UNRESOLVED":
                s = self._wait()
                self._alert("SNX_EXIT_STUCK", f"{pos.symbol}: the sale {pos.sell_order} is still not settled at Zerodha "
                            f"(status {r.status}); no second order is sent, asked again in {s:.0f} s", "critical")
                return None
            pos.sell_order = None
            if self._sold_part(pos, r):
                return self._average(pos), reason
        held = self._held(pos.symbol)
        if held is None:
            s = self._wait()
            self._alert("BROKER_UNREADABLE", f"{pos.symbol}: the positions at Zerodha cannot be read — no order sent, tried again "
                        f"in {s:.0f} s", "error")
            return None
        rest = pos.qty - pos.sold_units
        if held <= 0:
            self._alert("BROKER_FLAT", f"{pos.symbol}: Zerodha shows no holding — only the row is closed, no order is sent",
                        "warning")
            pos.sold_units, pos.sold_value = pos.qty, pos.sold_value + rest * px
            return self._average(pos), "BROKER_FLAT" if reason not in ("KILL", "MANUAL") else reason
        if held < rest:
            self._alert("SNX_PART_FILL", f"{pos.symbol}: Zerodha shows {held} units, the app {rest}. It sells the {held} that are "
                        "there; the others were closed outside the app.", "warning")
            pos.sold_units, pos.sold_value = pos.sold_units + rest - held, pos.sold_value + (rest - held) * px
            rest = held
        try:
            order_id = self.executor.place_market_sell(pos.symbol, rest)
        except Exception as e:
            s = self._wait()
            self._alert("SNX_EXIT_STUCK", f"{pos.symbol}: the sale did not go through ({e!r}); tried again in {s:.0f} s", "critical")
            return None
        r = self._drive(order_id, pos.symbol, "SELL")
        if r.outcome == "UNRESOLVED":
            pos.sell_order = str(order_id)
            s = self._wait()
            self._alert("SNX_EXIT_STUCK", f"{pos.symbol}: the sale {order_id} is not confirmed (status {r.status}). It may still "
                        f"work at Zerodha: no second order is sent, asked again in {s:.0f} s", "critical")
            return None
        if self._sold_part(pos, r, rest, px):
            return self._average(pos), reason
        s = self._wait()
        self._alert("SNX_EXIT_STUCK", f"{pos.symbol}: the sale {order_id} ended {r.status or r.outcome} with {r.filled_qty} of {rest} "
                    f"units sold; the rest is tried again in {s:.0f} s. {r.message}", "critical")
        return None

    @staticmethod
    def _sold_part(pos: SphinxPosition, r, rest: Optional[int] = None, px: float = 0.0) -> bool:
        """Book what a settled sale order sold. -> is everything sold now?"""
        rest = pos.qty - pos.sold_units if rest is None else rest
        n = int(r.filled_qty or (rest if r.outcome == "FILLED" else 0))
        n = min(n, rest)
        if n > 0:
            pos.sold_units += n
            pos.sold_value += n * float(r.avg_price or px or pos.mark or pos.entry_px)
        return pos.sold_units >= pos.qty

    @staticmethod
    def _average(pos: SphinxPosition) -> float:
        return pos.sold_value / pos.sold_units if pos.sold_units else float(pos.mark or pos.entry_px)

    # ── exit ──
    def close_trade(self, *, reason: str, ltp: Optional[float] = None) -> Optional[float]:
        """Close the open position (paper: at ltp, else what it sells for now, else its last price). Returns the price, or
        None when nothing was open or a real sale is not through yet (the caller tries again)."""
        with self.lock:
            pos = self.pos
            if pos is None:
                return None
            if pos.mode == "LIVE" and reason not in ("KILL", "MANUAL") and self.clock() < self._wait_until:
                return None
            px = float(ltp or 0) or None
            if px is None and self.price_fn is not None:
                try:
                    px = float(self.price_fn(pos.symbol) or 0) or None
                except Exception:
                    px = None
            if px is None:
                px = float(pos.mark or pos.entry_px)
                if not pos.priced:
                    write_audit_log(f"[SNX][EXIT] {pos.symbol}: no price seen since the restart, booked at the buying price")
            if pos.mode == "LIVE":
                got = self._sell_live(pos, px, reason)
                if got is None:
                    return None
                px, reason = got
            self._wait_n, self._wait_until = 0, 0.0
            px = round(px, 2)
            if pos.row_id:
                try:
                    close_paper_trade(paper_trade_id=pos.row_id, exit_price=px, exit_reason=reason)
                except Exception as e:
                    self._alert("CLOSE_ROW_FAIL", f"{pos.symbol}: {e!r}", "error")
            self.day_stats["exits"][reason] = self.day_stats["exits"].get(reason, 0) + 1
            net = self.net_of(pos.entry_px, px, pos.qty, pos.symbol)
            write_audit_log(f"[SNX][EXIT][{pos.mode}] {reason} {pos.leg} {pos.symbol} @ {px} net={net:,.0f}")
            self.last_net = net
            self.pos = None
        fn = {"SL": "notify_sl_exit", "TP": "notify_tp_exit"}.get(reason, "notify_manual_exit")
        self._notify(fn, {"strategy_id": STRATEGY_ID, "mode": pos.mode, "symbol": pos.symbol, "side": pos.side,
                          "entry_price": pos.entry_px, "exit_price": px, "quantity": pos.qty,
                          "pnl": round((px - pos.entry_px) * pos.qty, 2), "exit_reason": reason,
                          "reason": EXIT_WORDS.get(reason, reason)})
        return px

    # ── restart ──
    def _rows(self, sql, args) -> list:
        if get_conn is None:
            return []
        cur = get_conn().execute(sql, args)
        return [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]

    _COLS = ("paper_trade_id, symbol, token, side, entry_price, exit_price, exit_reason, qty, lots, trade_mode, sl_price, tp_price,"
             " candle_ts, entry_time, exit_time, trade_class")

    def today_rows(self, day_start: int) -> list:
        """Today's rows (opened today), oldest first; twins left out."""
        return self._rows(f"SELECT {self._COLS} FROM paper_trades WHERE strategy_name=? AND candle_ts >= ?"
                          " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts", (STRATEGY_ID, int(day_start)))

    def open_rows_any_day(self) -> list:
        return self._rows(f"SELECT {self._COLS} FROM paper_trades WHERE strategy_name=? AND exit_price IS NULL"
                          " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts", (STRATEGY_ID,))

    def last_sale(self, day_start: int) -> Optional[int]:
        """When this strategy sold last today (epoch), whatever day it was bought; None = not yet."""
        r = self._rows("SELECT MAX(exit_time) AS t FROM paper_trades WHERE strategy_name=? AND exit_time >= ?"
                       " AND paper_trade_id NOT LIKE 'SHD:%'", (STRATEGY_ID, int(day_start)))
        return int(r[0]["t"]) if r and r[0]["t"] else None

    def resume_row(self, r: dict, carried: bool = False) -> SphinxPosition:
        sl, tp = (float(r[k]) if r.get(k) else None for k in ("sl_price", "tp_price"))
        self.pos = SphinxPosition(
            row_id=r.get("paper_trade_id"), symbol=r["symbol"], token=int(r.get("token") or 0), side=r["side"],
            leg=str(r.get("trade_class") or "morning"), entry_px=float(r["entry_price"]), qty=int(r["qty"]),
            lots=int(r.get("lots") or 1), mode=str(r.get("trade_mode") or "PAPER").upper(), sl=sl, tp=tp,
            entry_ts=int(r.get("entry_time") or r.get("candle_ts") or 0), sig_ts=int(r.get("candle_ts") or 0),
            mark=float(r["entry_price"]), carried=bool(carried), resumed=True)
        write_audit_log(f"[SNX][RESUME] open {self.pos.leg} {self.pos.symbol} @ {self.pos.entry_px} ({self.pos.mode})"
                        f"{' (from an earlier session)' if carried else ''} stop={sl} target={tp}")
        return self.pos

    def mark_stale(self, r: dict, why: str) -> None:
        """A row that cannot be watched (an intraday trade the app was closed through, or a second open one): closed at its
        buying price as STALE, never adopted."""
        rid = r.get("paper_trade_id")
        if close_paper_trade is not None and rid:
            try:
                close_paper_trade(paper_trade_id=rid, exit_price=float(r["entry_price"]), exit_reason="STALE")
            except Exception as e:
                self._alert("STALE_FAIL", f"{rid}: {e!r}", "error")
        live = str(r.get("trade_mode") or "").upper() == "LIVE"
        self._alert("STALE_ROW", f"{r.get('symbol')} ({r.get('trade_class') or 'trade'}) open since an earlier session — closed as "
                    f"STALE at its buying price; {why}" + (". IT MAY STILL BE OPEN AT ZERODHA: look in Kite." if live else ""),
                    "critical" if live else "error")

    # ── KILL ──
    def kill_all(self) -> int:
        n = 1 if self.close_trade(reason="KILL") is not None else 0
        write_audit_log(f"[SNX][KILL] flattened {n} position(s)")
        return n

    def kill_adapter(self) -> dict:
        """kill_switch contract: {"closed", "remaining", "detail"}."""
        n = self.kill_all()
        p = self.pos
        return {"closed": n, "remaining": 0 if p is None else 1,
                "detail": [f"SNX_V1 closed {n}"] + ([f"still open: {p.symbol}"] if p else [])}
