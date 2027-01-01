# backend/app/engine/snx_v1/sphinx_orders.py
#
# ── SNX_LIVE_SAFE_20261228 ── (TD-392, DEF-343) SNX_V1 "Sphinx": its real orders. One option is bought and sold again.
#
# What holds, whatever answer comes from Zerodha or does not come, and over a restart of the app:
#   * an order is written down before it is sent (state/snx_v1_buy.json, state/snx_v1_sale.json), with the tag it carries, and it
#     is sent once: after an answer that may hide a placed order the executor sends nothing more (order_tag(follow=True)), and
#     this class looks for the order by its tag in Zerodha's list of today's orders;
#   * a buy that is not settled in half a minute (`late`) is asked about every 5 to 30 seconds and its rest is cancelled, until it
#     is over. What it bought is the trade, or joins it; when that trade is sold already, it is a trade of its own and is sold at
#     once. Nothing else is bought before that;
#   * "it bought nothing" is believed after three readings over two minutes, not after one, and on the same day only from the list
#     of orders. While that list cannot be read, the holdings can say what it bought, never that it is over. On a later day the
#     holdings tell, from 09:15 on;
#   * a sale whose answer is lost is looked for before anything else is sent. Sent again only when a readable list has not shown it
#     for a minute; the given-up one is still looked for until the evening, taken back when it comes, and what it sells counts;
#   * for three minutes after a real sale the account is looked at: when it is short of the option, that is said;
#   * a sale sells what is there: Zerodha's list of positions may be half a minute behind its list of orders, so a smaller holding
#     is not believed right after the units were booked, and "nothing there" needs a proof (broker_truth.flat_proven);
#   * ── SNX_BROKER_STOP_20261229 ── (TD-418) the stop of a real trade is an order at Zerodha as well (a GTT, sphinx_stop.py): it is gone, or its order is taken over, before a sale is sent;
#   * ── ORDER_FAULTS_20270101 ── (TD-441) what the user sells in Kite counts from the second it stands in Zerodha's list of orders, at the price got there, also while the positions still show
#     the units (_by_hand): the app does not sell them once more. Left: a sale by hand in the same half second as the app's own, which nobody can know (SNX_SHORT says it);
#   * a trade that has to go stays so over a restart, with the part that is sold already; an unfinished KILL too: no new real
#     buy, and the mode goes to PAPER once nothing is left.
# Mixed into SphinxManager, which has the position, the rows and the alerts. ── BB3_LIVE_20261229 ── (TD-409) Beacon's real orders are this code too
# (bb_v3/beacon_manager.py): what is said here of Sphinx holds for both, each with its own notes on disk (state/bb_v3_*.json).
from __future__ import annotations

import json
import os
from contextlib import nullcontext
from typing import Dict, List, Optional, Tuple

from app.engine.snx_v1 import sphinx_core as core
from app.engine.snx_v1.sphinx_feed import day_start, minute_of_day, naive_ist
from app.engine.snx_v1.sphinx_live import carried_out
from app.engine.snx_v1.sphinx_stop import SphinxStop

try:
    from app.event_bus.audit_logger import write_audit_log
except ImportError:                                        # standalone tests

    def write_audit_log(msg):                              # type: ignore
        print(msg)

SID = "SNX_V1"
NEEDS = ("place_buy", "place_market_sell", "get_order_fill", "cancel_order", "get_open_positions_or_none", "get_orders")
FILL_S, SETTLE_S = 20.0, 8.0       # a real buy: so long to fill, then cancelled and so long to settle
ASK_AGAIN_S = (5.0, 30.0)          # an unsettled buy is asked about again after 5, 10 … 30 s
LONG_S = 300.0                     # after so long: one more alert; an order that Zerodha never answered and does not list has not arrived
GONE_S = 900.0                     # one that Zerodha did take (it has a number) and does not list: given up after so long
NONE_READS, NONE_S = 3, 120.0      # so many readings over so long must say "nothing" before it is believed
BLIND_S = 60.0                     # the list of orders cannot be read for so long: the holdings speak instead
LAG_S = 30.0                       # the list of positions may be so far behind the list of orders
THEIRS_S = 12.0                    # ── EMBER_F_20270101 ── what the others hold is asked every ten seconds while a trade is open: a sale uses that answer
RESEND_S = 60.0                    # a sale nobody answered is sent again when a readable list has not shown it for so long
WATCH_S = 1900.0                   # kill_switch's own watch over an unfinished KILL is over after this
SAY_S = 10.0                       # the panel speaks of a sale without an answer after this
MINUS_S = (5.0, 15.0, 45.0, 90.0, 180.0)      # so long after a real sale the account is looked at: is it short of the option now?
OVER = ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED")
MEMORY = ("booked", "paid", "ask", "n", "none", "blind", "seen")      # of a buy, this run only: after a restart the trade book says what is booked


class SphinxOrders(SphinxStop):
    """Needs of the manager: executor, clock, sleep, pos, _alert, alert_once, _rows, _book, _levels, _store_units, mode. The manager books every fill
    and announces it there (notify_trade_entry; notify_sl_exit, notify_tp_exit, notify_manual_exit)."""

    # ── BB3_LIVE_20261229 ── (TD-409) the names, so that Beacon (bb_v3/beacon_manager.py) sends its real orders through this same code
    SID, TAG, NAME = SID, "SNX", "Sphinx"

    @staticmethod
    def _carried_at(leg: str) -> int:
        """The minute an option of an earlier session is sold at: ── SNX_WEEKEND_20261229 ── 09:20 for a weekend option, else 09:16."""
        return carried_out(leg, core.leg_rules(core.FLAT_DEFAULTS))

    def _buy_kw(self, b: dict) -> dict:
        """What else place_buy is told: nothing, it prices the order itself (the last trade + 1%)."""
        return {}

    def _orders_init(self) -> None:
        self.late: Optional[dict] = None                   # the real buy that is not settled yet (its note, see _buy_live)
        self.lost: List[dict] = []                         # real sales of today given up because Zerodha never listed them
        self.minus: Dict[str, int] = {}                    # option -> by how many units the account is short, as the user was told
        self.killed: Optional[float] = None                # when KILL was pressed and could not finish (0 = before a restart)
        self.parts = False                                 # a buy of today came in more than one trade
        self._wait_n, self._wait_until = 0, 0.0            # back-off of a real sale
        self._sold_at = self._lost_at = -1e9               # when units were sold last; when the given-up sales were looked for last
        self.came: set = set()                             # options in which a sale that was given up came after all: a minus there is the app's own doing (in this run)
        self.after: List[dict] = []                        # the options that were sold last, looked at for a minus (_watch_minus)
        self._stop_init()                                  # ── SNX_BROKER_STOP_20261229 ──
        self._buys_known = False                           # this run has looked for buys of today from before a restart

    # ── the notes on disk ──
    @classmethod
    def _note_file(cls, what: str = "buy"):
        from app.utils.app_paths import APP_HOME
        return APP_HOME / "state" / f"{cls.SID.lower()}_{what}.json"

    def _write_note(self, d: Optional[dict], what: str = "buy") -> None:
        """What is being done with real money right now, on disk; None = nothing. A note that cannot be written stops nothing, and is said."""
        try:
            f = self._note_file(what)
            if d is None:
                f.unlink(missing_ok=True)
                return
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({k: v for k, v in d.items() if k not in MEMORY}))
            os.replace(tmp, f)
        except Exception as e:
            write_audit_log(f"[{self.TAG}][NOTE] {what} not written: {e!r}")
            if d is not None:
                self.alert_once("nonote", "LIVE_ROW_FAIL", f"{d.get('symbol') or self.NAME}: the app cannot write down what it does with real money. Is the disk "
                                "full? Keep the app running until the trade is closed: after a restart it would not know it.", "critical", raw=repr(e))

    def _read_note(self, what: str = "buy") -> Optional[dict]:
        """None = there is none. One that cannot be read is set aside, and said."""
        f = self._note_file(what)
        try:
            d = json.loads(f.read_text())
            if what == "buy":
                return dict(d, symbol=str(d["symbol"]), side=str(d["side"]), leg=str(d["leg"]), sig_ts=int(d["sig_ts"]), token=int(d.get("token") or 0),
                            lot_size=int(d["lot_size"]), qty=int(d["qty"]), before=int(d["before"]), sent=float(d["sent"]),
                            stop=None if d["stop"] is None else float(d["stop"]), target=None if d["target"] is None else float(d["target"]))
            sale, *lost = [x and dict(x, units=int(x["units"]), sent=float(x["sent"])) for x in [d.get("sale")] + [dict(x, symbol=str(x["symbol"])) for x in d.get("lost") or []]]
            return dict(d, symbol=str(d.get("symbol") or ""), sig_ts=int(d.get("sig_ts") or 0), sold_units=int(d.get("sold_units") or 0),
                        sold_value=float(d.get("sold_value") or 0), sale=sale, lost=lost)
        except FileNotFoundError:
            return None
        except Exception as e:
            try:
                os.replace(f, f.with_suffix(".bad"))
            except Exception:
                pass
            self._alert("SNX_NOTE_BAD", f"the app's own note about its last real {'buy' if what == 'buy' else 'sale'} cannot be read ({e!r}). Compare {self.NAME}'s "
                        "trade in the app with Orders and Positions in Kite.", "critical")
            return None

    def _notes_of_before(self) -> None:
        """A new day, or the app has just started: what the last run left behind."""
        now = self.clock()
        self.parts = False
        if self.late is None:
            self.late = self._read_note()
            if self.late is not None:
                write_audit_log(f"[{self.TAG}][BUY_NOTE] the real buy of {self.late['qty']} {self.late['symbol']} was not settled when the app was closed: "
                                "it is looked up")
        self._stop_of_before()                             # ── SNX_BROKER_STOP_20261229 ──
        if self.late is not None:
            self.late.update(ask=0.0, n=0, none=None, blind=None)
        n = self._read_note("sale") or {}
        self.lost = [x for x in n.get("lost") or [] if day_start(int(x["sent"])) == day_start(int(now))]
        ours, sold = {x["symbol"] for x in n.get("lost") or []}, set()
        try:
            sold = {r["symbol"] for r in self._rows("SELECT DISTINCT symbol FROM paper_trades WHERE strategy_name=? AND trade_mode='LIVE' AND exit_time >= ?"
                                                    " AND paper_trade_id NOT LIKE 'SHD:%'", (self.SID, day_start(int(now))))}
        except Exception as e:
            write_audit_log(f"[{self.TAG}][NOTE] today's sales cannot be read: {e!r}")
        for sym in ours | sold:
            self._watch_minus(sym, 0, 2 if sym in ours else 1)      # (sold twice while the app was closed, or in its last second?)
        if self._note_file("kill").exists():
            self.killed = self.killed or 0.0

    def _keep_sale(self, pos) -> None:
        """The trade that has to go, on disk: why, what of it is sold, and the sale that is out. pos None = there is none."""
        if pos is None:
            self._write_note({"lost": self.lost} if self.lost else None, "sale")
        else:
            self._write_note({"symbol": pos.symbol, "sig_ts": pos.sig_ts, "leaving": pos.leaving, "sold_units": pos.sold_units,
                              "sold_value": pos.sold_value, "sale": pos.sale, "lost": self.lost}, "sale")

    def _take_up_sale(self, pos) -> None:
        """After a restart: this trade was being sold."""
        n = self._read_note("sale")
        if n and n["symbol"] == pos.symbol and n["sig_ts"] == int(pos.sig_ts or 0):
            pos.leaving, pos.sold_units, pos.sold_value, pos.sale = n.get("leaving"), n["sold_units"], n["sold_value"], n["sale"]
            write_audit_log(f"[{self.TAG}][SALE_NOTE] {pos.symbol} was being sold ({pos.leaving}), {pos.sold_units} of {pos.qty} units are gone, "
                            f"its sale {pos.sale}")

    # ── what Zerodha says ──
    def _listed(self) -> Optional[List[dict]]:
        """Today's orders of the account; None = the list cannot be read."""
        from app.execution import broker_truth as BT
        return BT.read_orders(self.executor)

    @staticmethod
    def _works(o: dict) -> bool:
        return str(o.get("status") or "").upper() not in OVER

    @staticmethod
    def _filled(o: dict) -> int:
        n = int(o.get("filled_quantity") or 0)
        return n or (int(o.get("quantity") or 0) if str(o.get("status") or "").upper() == "COMPLETE" else 0)

    def _held(self, symbol: str) -> Optional[int]:
        """Units of the option in the account, None = the positions could not be read."""
        try:
            rows = self.executor.get_open_positions_or_none()
        except Exception as e:
            write_audit_log(f"[{self.TAG}][HOLDINGS] {symbol}: {e!r}")
            return None
        if rows is None:
            return None
        rows = [p for p in rows if (p.get("tradingsymbol") or p.get("symbol")) == symbol]
        try:
            self._moved = tuple(sum(int(p[f"day_{w}_quantity"]) for p in rows) for w in ("buy", "sell"))
        except Exception:
            self._moved = None
        return sum(int(p.get("quantity") or p.get("qty") or 0) for p in rows)

    _moved: Optional[Tuple[int, int]] = None               # ── ORDER_FAULTS_20270101 ── (bought, sold) today, by the positions that _held() read last; None = they do not say

    def _by_hand(self, pos, held: Optional[int]) -> Tuple[Optional[int], List[dict]]:
        """── ORDER_FAULTS_20270101 ── (DEF-429) The list of today's orders, read right after the positions: was this option sold, since it was bought, by an order that no part of the app has
        sent and nobody has counted yet? -> (the units that are really there, those sales, the earliest first). Zerodha's positions may be half a minute behind its orders, so what
        they do not show yet of the orders (_moved) is taken into account. No such sale, or the list cannot be read: held as it is. (A fault in here never holds up a sale.)"""
        try:
            from app.execution import broker_truth as BT
            from app.execution.fill_pick import order_ts
            book = [o for o in self._listed() or [] if o.get("tradingsymbol") == pos.symbol and self._filled(o) > 0]
            sales, ours = [o for o in book if str(o.get("transaction_type") or "").upper() == "SELL"], BT.app_order_ids()
            hand = [o for o in sales if not BT._app_tag(o) and str(o.get("order_id")) not in ours and (order_ts(o) or pos.entry_ts) >= pos.entry_ts - 5]
            if not hand or held is None or self._moved is None:
                return held, sorted(hand, key=lambda o: order_ts(o) or 0)
            sold = sum(map(self._filled, sales))
            there = max(0, held + max(0, sum(map(self._filled, book)) - sold - self._moved[0]) - max(0, sold - self._moved[1]))
            if there != held:
                write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: Zerodha's positions say {held}, with today's orders it is {there} units: sold in Kite just now")
            return there, sorted(hand, key=lambda o: order_ts(o) or 0)
        except Exception as e:
            write_audit_log(f"[{self.TAG}][HOLDINGS][ERR] {pos.symbol}: {e!r}")
            return held, []

    def _got_in_kite(self, hand: List[dict], n: int) -> Tuple[int, float, List[str]]:
        """── ORDER_FAULTS_20270101 ── (DEF-432) -> (how many of n missing units these sales explain, what they brought, the orders that are used up by that: one that still works is not)."""
        k, v, used = 0, 0.0, []
        for o in hand:
            try:
                q, px = self._filled(o), float(o.get("average_price") or 0)
            except Exception:
                continue
            take = min(q, n - k) if px > 0 else 0
            k, v = k + take, v + take * px
            if take == q and not self._works(o):
                used.append(str(o.get("order_id")))
        return k, v, used

    def _count_them(self, used: List[str]) -> None:
        """── ORDER_FAULTS_20270101 ── These sales by hand are in this trade now: they prove nothing for another one. (One for more than this trade had stays free, as in closed_outside.)"""
        from app.execution import broker_truth as BT
        BT.claim_orders(used)
        for oid in used:
            BT.note_order_owner(oid, self.SID, False)

    def _ended(self, pos) -> Optional[tuple]:
        """── ORDER_FAULTS_20270101 ── (DEF-435) Its contract is over (pos.gone: Zerodha does not list it any more, and the last day in its name is over), and the trade is still open in the
        app: (what the exchange paid for a unit, that day, in words). None = it is not over, or that price cannot be read."""
        if pos.ended is None and pos.gone and self.kite_fn is not None:
            try:
                from app.trading.expired_settle import settled_option
                pos.ended = settled_option(self.kite_fn(), pos.symbol, naive_ist(self.clock()).date())
            except Exception as e:
                write_audit_log(f"[{self.TAG}][ENDED] {pos.symbol}: {e!r}")
        return pos.ended

    def _settled(self, pos) -> Tuple[float, str]:
        """── ORDER_FAULTS_20270101 ── (DEF-435) Nothing is left to sell, whatever Zerodha still shows: the exchange has paid for it. (0 would read as "no price".)"""
        px, day, how = pos.ended
        rest = pos.qty - pos.sold_units
        pos.sold_units, pos.sold_value = pos.qty, pos.sold_value + self._gone(pos.symbol, rest, max(px, .05))
        self._alert("BROKER_FLAT", f"{pos.symbol}: its contract ended on {day:%d %b}, while the trade was open in the app. The exchange has settled it ({how}): ₹{px:,.2f} a unit is booked, "
                    "and no order is sent. If you had sold it in Kite before that, take the price from Kite.", "warning")
        return self._average(pos), "EXPIRED"

    _asked = ("", 0.0, 0)                                  # (the last answer of _theirs: option, when, units)

    def _theirs(self, symbol: str, old: float = 0.0) -> int:
        """── EMBER_F_20270101 ── (TD-438) Units of the option that other LIVE strategies have bought on the same account, by their own books: one may buy it after this one (see
        alone()). What they have only asked for does not count. old = "none" of so many seconds ago will do. 0 = none, or nobody can say."""
        sym, at, n = self._asked
        if old and sym == symbol and not n and 0 <= self.clock() - at <= old:
            return 0
        try:
            from app.execution import broker_truth as BT
            n = sum(max(0, int(n)) for n in (BT.LEDGER.holders(symbol, self.SID, booked=True) or {}).values())
        except Exception:
            n = 0
        self._asked = (symbol, self.clock(), n)
        return n

    def _by_orders(self, pos) -> Optional[int]:
        """Units left of a trade of today by Zerodha's list of today's orders, where every order of the option counts, also one given in Kite.
        None = it does not tell: it cannot be read, the option was not bought today, or a sale of it was given up because this list did not show it."""
        if pos.carried or day_start(int(pos.entry_ts)) != day_start(int(self.clock())) or any(x["symbol"] == pos.symbol for x in self.lost):
            return None
        n = {"BUY": 0, "SELL": 0}
        for o in self._listed() or []:
            side = str(o.get("transaction_type") or "").upper()
            if o.get("tradingsymbol") == pos.symbol and side in n:
                n[side] += self._filled(o)
        return n["BUY"] - n["SELL"] if n["BUY"] >= pos.qty else None

    def _bought_at(self, symbol: str) -> Optional[float]:
        """What a unit of the option cost that is in no trade yet, by the list of positions. Zerodha's average there is over every buy of the option, so
        what is in the app's trades is taken out of it."""
        try:
            for p in self.executor.get_open_positions_or_none() or []:
                if (p.get("tradingsymbol") or p.get("symbol")) != symbol:
                    continue
                n, v = int(p.get("day_buy_quantity") or 0), float(p.get("day_buy_value") or 0)
                r = self._rows("SELECT SUM(qty) AS n, SUM(qty * entry_price) AS v FROM paper_trades WHERE strategy_name=? AND trade_mode='LIVE' AND symbol=?"
                               " AND candle_ts >= ? AND paper_trade_id NOT LIKE 'SHD:%'", (self.SID, symbol, day_start(int(self.clock()))))[0] if v > 0 else {}
                n, v = n - int(r.get("n") or 0), v - float(r.get("v") or 0)
                if n > 0 and v > 0:
                    return v / n
                avg, q, t = float(p.get("average_price") or p.get("avg_price") or 0), int(p.get("quantity") or p.get("qty") or 0), self.pos      # (of an earlier day)
                u = t.qty - t.sold_units if t is not None and t.mode == "LIVE" and t.symbol == symbol else 0
                return (avg * q - u * t.entry_px) / (q - u) if q > u > 0 and avg * q > u * t.entry_px else avg or None
        except Exception as e:
            write_audit_log(f"[{self.TAG}][HOLDINGS] {symbol}: its price {e!r}")
        return None

    def _known(self, orders: List[dict], opens: bool) -> None:
        """These orders are this strategy's own: the checks of the app and KILL know them from now on, and what they have filled."""
        try:
            from app.execution import broker_truth as BT, order_notes as ON
            noted = ON.order_ids()
            for o in orders:
                oid, st, done = str(o.get("order_id")), str(o.get("status") or "").upper(), self._filled(o)
                if oid not in noted:
                    BT.claim_orders([oid])
                    BT.note_order_owner(oid, self.SID, opens)
                    ON.adopt(self.SID, opens, {"id": oid, "symbol": str(o.get("tradingsymbol") or ""), "side": "BUY" if opens else "SELL",
                                          "qty": int(o.get("quantity") or 0), "status": st, "filled": done}, self.executor, old=False)
                for n in ON.today(self.SID):
                    if n.oid == oid:
                        ON.learn(n, st, done)
        except Exception as e:
            write_audit_log(f"[{self.TAG}][ORDERS] {e!r}")

    def _take_back(self, o: dict, symbol: str) -> None:
        try:
            self.executor.cancel_order(str(o.get("order_id")), symbol=symbol)
        except Exception as e:
            write_audit_log(f"[{self.TAG}][CANCEL] {o.get('order_id')}: {e!r}")

    def _nothing(self, d: dict) -> bool:
        """One more reading in a row says "nothing". -> have enough of them said so for long enough?"""
        now = self.clock()
        first, n = d.get("none") or (now, 0)
        d["none"] = [first, n + 1]
        return n + 1 >= NONE_READS and now - first >= NONE_S

    @staticmethod
    def _sure_no(e) -> bool:
        """True = the order certainly never reached Zerodha, or Zerodha said no. The executor says so itself for an order that is followed."""
        said = getattr(e, "unclear", None)
        if said is not None:
            return not said
        if (getattr(e, "kite_exception", None) or type(e).__name__) in ("TradingDisabledError", "OpenRefused", "CloseRefused", "InputException", "OrderException",
                                                                        "MarginException", "TokenException", "PermissionException"):
            return True
        return str(e).startswith(("INVALID_", "SELL_INVALID_QTY", "BROKER_NOT_READY", "LTP unavailable", "TRADING_DISABLED", "OPEN_GUARD",
                                  "ACCOUNT_GUARD", "KILL", "INSTRUMENT_FETCH_FAILED", "LOT_SIZE_NOT_FOUND"))

    @staticmethod
    def _new_tag() -> Optional[str]:
        try:
            from app.execution import instance_guard as IG
            return IG.new_order_tag() or None
        except Exception:
            return None

    @staticmethod
    def _under(tag: Optional[str]):
        """with self._under(tag): the order goes out under this tag, once."""
        if not tag:
            return nullcontext()
        from app.execution import instance_guard as IG
        return IG.order_tag(tag, follow=True)

    def _drive(self, order_id, symbol: str, side: str, back: bool = False):
        """The order is watched until it is over. A buy gets 20 seconds and is cancelled then; a sale is chased; back = it is not wanted any more."""
        from app.execution.exit_order_driver import drive_exit_order
        kw = dict(chase_s=0.0 if back else FILL_S, settle_s=SETTLE_S, repeg=False) if back or side == "BUY" else {}
        return drive_exit_order(self.executor, str(order_id), symbol=symbol, side=side, log=write_audit_log, sleep=self.sleep, clock=self.clock, **kw)

    # ── a real buy ──
    def _no_order(self, symbol: str) -> bool:
        """Everything that has to be right before a real buy. -> True = it is not, and that is said."""
        if self.executor is None:
            self._alert("NO_EXECUTOR", f"{symbol}: Live is on, but the app has no order connection — nothing bought", "error")
            return True
        missing = [m for m in NEEDS if not callable(getattr(self.executor, m, None))]
        if missing:
            self._alert("EXEC_CONTRACT", f"LIVE blocked — the executor has no {missing}; no order was sent", "error")
            return True
        try:                                               # ── EMBER_F_20270101 ── (TD-438) the Stop button, the day's loss limit: said once a day, not at every signal
            from app.risk import account_guard as AG
            if AG.refuse(self.SID):
                return True
        except Exception as e:                             # (place_buy asks it too)
            write_audit_log(f"[{self.TAG}][GUARD] {e!r}")
        if not self._buys_known:                           # the first real buy of this run: is one from before a restart left?
            loose = self._loose_buy()
            if loose:
                self._alert("NO_NEW_TRADES", f"{self.NAME}: {loose}, so BUY {symbol} was not sent. Look at Orders and Positions in Kite.", "critical")
                return True
            self._buys_known = True
        return False

    def alone(self, symbol: str) -> bool:
        """── EMBER_F_20270101 ── (TD-438) May this contract be the one to buy? Not when another LIVE strategy holds it on the same account: a sale asks Zerodha how
        many units the account has, and could sell theirs. Asked while the strike is chosen, so the next one that fits is taken. On PAPER always yes; what cannot be
        read is refused by _buy_live."""
        if not self.ALONE or self.mode() != "LIVE":
            return True
        try:
            from app.execution import broker_truth as BT
            return not BT.LEDGER.holders(symbol, self.SID)
        except Exception:
            return True

    def _buy_live(self, b: dict) -> Optional[Tuple[float, int]]:
        """One real buy order. -> (average price, units bought) or None: nothing bought, or (self.late is set) not settled."""
        symbol, qty = b["symbol"], b["qty"]
        if self._no_order(symbol):
            return None
        # the account-wide rule (OPEN_GUARD_20261217, CL-27): a contract another strategy is short on this account is not
        # bought, nothing is bought while the holdings cannot be read, and a free one is claimed. place_buy asks once more.
        try:
            from app.execution import broker_truth as BT
            og = BT.open_claim(symbol, self.SID, "BUY", int(qty), alone=self.ALONE)      # ── ORDER_FAULTS_20270101 ── (DEF-434) asked and claimed in one step: two strategies cannot both find it free
        except Exception as e:                             # never open blind
            BT, og = None, f"the open-order check is unavailable ({e!r})"
        if og and BT is not None:
            BT.open_refused(self.SID, "BUY", symbol, og, where="signal skipped", final=True)
        elif og:
            self._alert("OPEN_GUARD_UNKNOWN", f"{symbol}: {og} — no order was sent", "error")
        if og:
            return None
        before = self._held(symbol)
        if before is None:
            self._alert("OPEN_GUARD_UNKNOWN", f"{symbol}: the positions at Zerodha cannot be read — no order was sent", "error")
            return None
        if before < 0:                                     # (it would only close the minus, and the app would watch units that are not there)
            self._alert("NO_NEW_TRADES", f"{self.NAME}: the account is SHORT {-before} units of {symbol}, so BUY {symbol} was not sent. Look at Positions in Kite and buy them "
                        "back there.", "critical")
            return None
        kw = self._buy_kw(b)
        b.update(tag=self._new_tag(), order=None, status=None, before=before, sent=self.clock(), leave=None, booked=0, paid=0.0)
        self._write_note(b)
        try:
            with self._under(b["tag"]):
                order_id, _, _ = self.executor.place_buy(symbol, b["token"], qty, **kw)
        except Exception as e:
            if self._sure_no(e):
                self._write_note(None)
                self._alert("BUY_FAIL", f"{symbol}: {e!r} — no order", "error")
                return None
            return self._unsettled(b, "no clear answer to the buy order", repr(e))
        b["order"] = str(order_id)
        self._write_note(b)
        r = self._drive(order_id, symbol, "BUY")
        if r.outcome in ("FILLED", "DEAD") and r.avg_price > 0 and (r.filled_qty > 0 or r.outcome == "FILLED"):
            return r.avg_price, int(r.filled_qty or qty)
        if r.outcome == "DEAD" and not r.filled_qty:
            self._write_note(None)
            self._alert("BUY_DEAD", f"{symbol} order {order_id} {r.status}: {r.message or 'not filled, cancelled'}", "error")
            return None
        return self._unsettled(b, "the buy order is not settled", f"order {order_id}, status {r.status}")

    def _unsettled(self, b: dict, why: str, raw: str) -> None:
        """Nobody knows how the order ended. From here on follow() asks for it, and nothing else is bought before it is settled."""
        self.late = b
        b.update(ask=0.0, n=0, none=None, told=True)       # (follow() comes next, and writes it down)
        self._alert("FILL_TIMEOUT", f"{b['symbol']}: {why}. The app asks Zerodha again until it is settled, cancels its rest, and watches and "
                    "sells what it has bought. No other buy before that.", "critical", raw=raw)

    def _is_mine(self, b: dict) -> bool:
        p = self.pos
        return p is not None and p.mode == "LIVE" and p.symbol == b["symbol"] and int(p.sig_ts or 0) == b["sig_ts"]

    def _in_book(self, b: dict) -> Tuple[int, float]:
        """(units of this buy that are in trades of the app, open or closed; what they cost)."""
        n, v = int(b.get("booked") or 0), float(b.get("paid") or 0)
        try:
            r = self._rows("SELECT SUM(qty) AS n, SUM(qty * entry_price) AS v FROM paper_trades WHERE strategy_name=? AND trade_mode='LIVE' AND symbol=?"
                           " AND candle_ts=? AND paper_trade_id NOT LIKE 'SHD:%'", (self.SID, b["symbol"], b["sig_ts"]))
            if r and int(r[0]["n"] or 0) > n:
                n, v = int(r[0]["n"]), float(r[0]["v"] or 0)
        except Exception as e:
            write_audit_log(f"[{self.TAG}][LATE_BUY] the trade book cannot be read: {e!r}")
        return n, v

    def _what_it_bought(self, b: dict, have: int, paid: float) -> Tuple[Optional[int], float, bool]:
        """-> (units the order has bought, None = nobody can say right now; the price of those that are in no trade yet; is it over?)."""
        now, symbol = self.clock(), b["symbol"]
        old = day_start(int(b["sent"])) != day_start(int(now))
        book = None if old else self._listed()
        if book is not None:
            b["blind"] = None
            mine = [o for o in book if (b.get("tag") and str(o.get("tag") or "") == b["tag"]) or (b.get("order") and str(o.get("order_id")) == b["order"])]
            if mine:
                b["none"] = None
                if not b.get("order"):
                    b["order"] = str(mine[0].get("order_id"))
                    self._write_note(b)
                self._known(mine, True)
                b["status"] = " + ".join(str(o.get("status")) for o in mine)
                works = [o for o in mine if self._works(o)]
                for o in works:                            # its rest is not wanted any more: 20 seconds were its time
                    self._take_back(o, symbol)
                n = sum(self._filled(o) for o in mine)
                value = sum(self._filled(o) * float(o.get("average_price") or 0) for o in mine)
                own = (value - paid) / (n - have) if n > have and value > 0 else 0.0
                return n, (own if own > 0 else value / n or self._bought_at(symbol) or 0.0) if n else 0.0, not works
            if b.get("order"):                             # it has a number, so Zerodha has it: the list is behind. Its rest is taken back by the number,
                self._take_back({"order_id": b["order"]}, symbol)
                if now - b["sent"] < GONE_S:               # and when it never comes back to the list, the holdings tell what it bought
                    return None, 0.0, False
            elif b.get("tag"):                             # no answer came to it, and the list does not have it
                there = self._held(symbol)
                if there is None:
                    b["none"] = None
                    return None, 0.0, False
                b["seen"] = there - b["before"]
                return 0, 0.0, self._nothing(b) and now - b["sent"] >= LONG_S
        elif not old:
            b["blind"] = b.get("blind") or now
            if b.get("tag") and now - b["blind"] < BLIND_S:
                b["none"] = None
                return None, 0.0, False
        # what the account holds more than before (a later day; the list of orders cannot be read; an order without a tag)
        open_ = self.pos.qty - self.pos.sold_units if self._is_mine(b) else 0
        held = None if old and minute_of_day(int(now)) < 9 * 60 + 15 else self._held(symbol)
        if held is None or now - self._sold_at < 2 * LAG_S or (have > open_ and not old):      # (after a sale they may still show what is sold)
            b["none"] = None
            return None, 0.0, False
        more = max(have, min(b["qty"], have - open_ + max(0, held - b["before"])))
        if more > have:
            b["none"] = None
            return more, self._bought_at(symbol) or 0.0, old or more >= b["qty"]
        # today "nothing" is not believed from the holdings alone: while the list cannot be read, the order may still work at Zerodha
        return more, 0.0, self._nothing(b) and (old or (now - b["sent"] >= LONG_S and (book is not None or not (b.get("tag") or b.get("order")))))

    def follow(self, now: bool = False) -> Optional[str]:
        """Called every second. The real buy nobody could settle: Zerodha is asked again, 5 to 30 seconds apart. What it bought is the
        trade, or joins it. -> "bought" = a trade began, "more" = it grew, "nothing" = the order is over and bought nothing, None."""
        with self._busy():
            self._look_for_lost()
            self._look_for_minus()
            did = None if self.late is None or (not now and self.clock() < self.late.get("ask", 0.0)) else self._ask_for_it(self.late)
            if not now:
                self._tend_stop(did is not None)           # ── SNX_BROKER_STOP_20261229 ── (now: in the middle of a buy or a sale)
            flat = self._kill_is_over()
        if flat:
            self._to_paper()
        return did

    def _ask_for_it(self, b: dict) -> Optional[str]:
        """One reading of the unsettled buy, see follow()."""
        did = None
        b["n"] = b.get("n", 0) + 1
        b["ask"] = self.clock() + min(ASK_AGAIN_S[1], ASK_AGAIN_S[0] * b["n"])
        symbol, (have, paid) = b["symbol"], self._in_book(b)
        units, price, over = self._what_it_bought(b, have, paid)
        if units is not None and units > have and price > 0 and (self.pos is None or self._is_mine(b)):
            if self.pos is not None:
                did = "more"
                self._grow(b, units, (paid + (units - have) * price) / units)
            else:
                did = "bought"
                self._book(b, "LIVE", price, units - have, note="its order was confirmed late")
                self.parts = self.parts or have > 0
                self.pos.carried = day_start(b["sig_ts"]) != day_start(int(self.clock()))
                self.pos.leaving = "KILL" if self.killed is not None else b.get("leave") or ("EOD" if have else None)      # its trade is over: sold at once
            have = units
        if units is not None and units < have:
            write_audit_log(f"[{self.TAG}][LATE_BUY] {symbol}: Zerodha says {units} units, the app has {have} in its trades")
        if over and units is not None and units <= have:
            did = did or (None if units else "nothing")
            self._over(b, units)
        else:
            self._write_note(b)
            write_audit_log(f"[{self.TAG}][LATE_BUY] {symbol}: order {b.get('order') or 'not found yet'}, status {b.get('status')}, bought "
                            f"{units}, in the trades {have}; asked again in {b['ask'] - self.clock():.0f} s")
            t = int(self.clock())
            early = day_start(int(b["sent"])) != day_start(t) and minute_of_day(t) < 9 * 60 + 20      # (of an earlier day: the holdings tell from 09:15 on)
            if t - b["sent"] >= LONG_S and not early:
                self.alert_once(f"late{b['sent']}", "SNX_ORDER_OPEN", f"{symbol}: the buy order of {naive_ist(int(b['sent'])):%d %b, %H:%M} "
                                "is still not settled. The app asks Zerodha on, but a late fill would be a position the app does not know "
                                "while it gets no answer. Look at Orders and Positions in Kite, and cancel what is open of it.", "critical")
        return did

    def _over(self, b: dict, units: int) -> None:
        """The buy is settled."""
        self.late, p = None, self.pos
        if p is None or (p.row_id and p.stored):
            self._write_note(None)
        else:
            self._write_note(b)                            # the trade is not in the trade book: after a restart this note finds it again
        extra, later = int(b.get("seen") or 0), day_start(int(b["sent"])) != day_start(int(self.clock()))
        out = self._carried_at(b["leg"])
        say = f"{units} of {b['qty']} units were bought. " + (
            "They are sold again." if p is None else "The app sells them now." if p.leaving or (later and minute_of_day(int(self.clock())) >= core.OPEN_MIN + out) else
            f"They are from an earlier day: the app sells them at {core.hm(out)}." if later else "The app goes on with these.")
        if not units:
            say = "nothing was bought." + (f" The account holds {extra} units of it that the app does not know and does not watch." if extra > 0 else "")
            say += " The app buys again at the next signal." if self.killed is None and self.mode() == "LIVE" else ""
        say = f"{b['symbol']}: the order is settled at Zerodha, {say}"
        self._alert("SNX_ORDER_SETTLED", say, "warning" if later or extra > 0 else "info", real=True)
        for k in ("FILL_TIMEOUT", "SNX_ORDER_OPEN", "SNX_ORDER_SETTLED"):
            self._paged.pop(k, None)
        if b.get("told"):                                  # the phone was told that it is not settled: it hears the end too
            self._page("SNX_ORDER_SETTLED", say, "warning" if later or extra > 0 else "info")

    def _grow(self, b: dict, units: int, price: float) -> None:
        """More units of the same order came in: one trade of all of them, at the order's average price."""
        p, was = self.pos, self.pos.qty
        p.qty, p.lots, p.entry_px = int(units), max(1, int(units) // b["lot_size"]), round(float(price), 2)
        p.sl, p.tp = self._levels(b, p.entry_px)
        p.booked_at = self.clock()
        b["booked"], b["paid"] = int(units), units * p.entry_px
        self._wait_n, self._wait_until = 0, 0.0            # (a trade that is being sold sells them with the next try, not after its pause)
        write_audit_log(f"[{self.TAG}][LATE_BUY] {p.symbol}: {units - was} more units came in, the trade has {units} @ {p.entry_px}")
        self._store_units(p)

    # ── orders of before a restart ──
    def _sent_today(self, opens: bool) -> Optional[List[dict]]:
        """This strategy's own real orders of today (buys or sales), as Zerodha lists them now, also those from before a restart
        of the app. [] = it sent none; None = the list could not be read."""
        try:
            from app.execution import broker_truth as BT
            mine = {oid for oid, (who, op) in BT.order_owners().items() if who == self.SID and op == opens}
            if not mine:
                return []
            listed = self.executor.get_orders() or []      # an empty list although it sent some = not read (no session)
            return [o for o in listed if str(o.get("order_id")) in mine] if listed else None
        except Exception as e:
            write_audit_log(f"[{self.TAG}][ORDERS] {e!r}")
            return None

    def _loose_buy(self) -> Optional[str]:
        """A real buy of today from before a restart that nobody follows. -> what is wrong, None = nothing."""
        sent = self._sent_today(True)
        if sent is None:
            return "Zerodha's list of today's orders cannot be read"
        booked: Dict[str, int] = {}
        if sent:
            try:
                for r in self._rows("SELECT symbol, qty FROM paper_trades WHERE strategy_name=? AND trade_mode='LIVE' AND candle_ts >= ?"
                                    " AND paper_trade_id NOT LIKE 'SHD:%'", (self.SID, day_start(int(self.clock())))):
                    booked[r["symbol"]] = booked.get(r["symbol"], 0) + int(r["qty"])
            except Exception as e:
                return f"the trade book cannot be read ({e!r})"
        for o in sent:
            sym = str(o.get("tradingsymbol"))
            booked[sym] = booked.get(sym, 0) - int(o.get("filled_quantity") or 0)
            if self._works(o):
                return f"the order {o.get('order_id')} for {sym} from before the restart still works at Zerodha"
        gone = next((s for s, n in booked.items() if n < 0), None)
        return f"{gone} was bought before the restart and is in no trade of the app" if gone else None

    def _sold_before(self, pos) -> bool:
        """After a restart: what the strategy's own sales have sold of this trade, and the one that may still work. -> could it be read?"""
        sent = self._sent_today(False)
        if sent is None:
            return False
        try:                                               # units that other trades in this option have sold today (the first half of the same buy, an earlier one)
            r = self._rows("SELECT SUM(qty) AS n FROM paper_trades WHERE strategy_name=? AND trade_mode='LIVE' AND symbol=? AND exit_time >= ? AND paper_trade_id != ?"
                           " AND paper_trade_id NOT LIKE 'SHD:%' AND COALESCE(exit_reason, '') NOT IN ('BROKER_FLAT', 'STALE')",
                           (self.SID, pos.symbol, day_start(int(self.clock())), str(pos.row_id or "")))
            others = int((r[0]["n"] if r else 0) or 0)
        except Exception as e:
            write_audit_log(f"[{self.TAG}][SALE_NOTE] {pos.symbol}: the trade book cannot be read: {e!r}")
            return False
        from app.execution.fill_pick import order_ts
        pos.resumed = False
        out, n, v = str((pos.sale or {}).get("order") or ""), 0, 0.0
        for o in sorted(sent, key=lambda o: order_ts(o) or 0):      # (what the others have sold was sold first)
            ts = order_ts(o)
            if o.get("tradingsymbol") != pos.symbol or str(o.get("order_id")) == out or (pos.sale and pos.sale.get("tag") and str(o.get("tag") or "") == pos.sale["tag"]):
                continue
            theirs = min(others, self._filled(o)) if not self._works(o) else 0
            others -= theirs
            if (ts is not None and ts < pos.entry_ts - 5) or 0 < theirs >= self._filled(o):
                continue
            if self._works(o):
                if not pos.sale:
                    pos.sale = {"tag": str(o.get("tag") or "") or None, "order": str(o.get("order_id")), "units": int(o.get("quantity") or 0),
                                "px": pos.mark, "sent": self.clock()}
                continue
            n, v = n + self._filled(o) - theirs, v + (self._filled(o) - theirs) * float(o.get("average_price") or 0)
        if n > pos.sold_units:
            pos.sold_units, pos.sold_value = min(n, pos.qty), v * min(1.0, pos.qty / n)
            write_audit_log(f"[{self.TAG}][SALE_NOTE] {pos.symbol}: {pos.sold_units} of {pos.qty} units were sold before the restart")
        self._keep_sale(pos)
        return True

    # ── a real sale ──
    def _wait(self, s: Optional[float] = None) -> float:
        if s is None:
            self._wait_n += 1
            s = min(60.0, 5.0 * self._wait_n)
        self._wait_until = self.clock() + s
        return s

    def _unreadable(self, pos, what: str) -> None:
        s = self._wait()
        self._alert("BROKER_UNREADABLE", f"{pos.symbol}: {what} at Zerodha cannot be read — no order sent, tried again in {s:.0f} s",
                    "critical" if self._wait_n > 2 else "error")

    def _sell_live(self, pos, px: float, reason: str) -> Optional[Tuple[float, str]]:
        """The real sale. -> (price of the whole position, reason to store), None = not (fully) sold yet: tried again."""
        if self.executor is None:
            self.alert_once(f"noexec{pos.symbol}{pos.sig_ts}", "NO_EXECUTOR", f"{pos.symbol} cannot be sold: the app has no order connection. "
                            "Sell it in Kite.", "critical")
            self._wait()
            return None
        if pos.resumed and not self._sold_before(pos):
            return self._unreadable(pos, "the list of today's orders")
        if not self._stop_off(pos, reason):                # ── SNX_BROKER_STOP_20261229 ── its stop order at Zerodha: gone, or the order it sent is pos.sale now
            return None
        if pos.by_stop and reason not in ("KILL", "MANUAL"):
            reason = "SL"
        if pos.sale and not (self._settle_sale if day_start(int(pos.sale["sent"])) == day_start(int(self.clock())) else self._sale_of_before)(pos):
            return None                                    # one was sent and nobody knows how it ended: asked first, nothing sent
        self._look_for_lost(now=True)                      # one that was given up may have come after all
        if pos.sold_units >= pos.qty:
            return self._average(pos), reason
        if self._ended(pos):
            return self._settled(pos)
        held, rest = self._held(pos.symbol), pos.qty - pos.sold_units
        theirs = self._theirs(pos.symbol, THEIRS_S if held == rest else 0.0)      # ── EMBER_F_20270101 ── (just these units are there: what the stop order's check was told within ten seconds will do)
        held, hand = self._by_hand(pos, held)
        if held is None or held < rest + theirs and not self._orders_behind(pos):      # (── SNX_BROKER_STOP_20261229 ── its stop order may have sold them, and for a minute only the holdings show it) not readable, behind, or empty by mistake: the orders of today tell what is left of a trade of today
            told = self._by_orders(pos)
            if held is None and theirs and told is not None:      # ── ORDER_FAULTS_20270101 ── (DEF-433) today's orders do not tell whose units are left: all of this trade's, or, once something was sold by hand, nobody knows
                told = None if hand else rest + theirs
            if told is not None and told > (held or 0):
                write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: Zerodha's positions say {held}, its orders of today {told} units: the orders count")
            held = told if held is None else max(held, told or 0)
        if held is None:
            return self._unreadable(pos, "the positions")
        if held < rest + theirs and self.clock() - pos.booked_at < LAG_S:
            self._wait(2.0)
            write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: Zerodha shows {held} units, {rest} were just bought — asked again")
            return None
        if pos.missing and held > pos.missing.get("left", held) and self.clock() - self._sold_at < LAG_S:      # ── EMBER_F_20270101 ── (the positions do not show the sale of the first part yet: what they show too much is not this trade's)
            self._wait(2.0)
            return None
        if theirs and held < rest + theirs:                # ── EMBER_F_20270101 ──
            rest = self._beside(pos, max(0, held - theirs), rest, px)
            if pos.missing:
                pos.missing["left"] = theirs
            if not rest:
                return (self._average(pos), reason if reason in ("KILL", "MANUAL") else "BROKER_FLAT") if pos.sold_units >= pos.qty else None
            held = rest
        if held <= 0:
            return self._not_there(pos, rest, px, reason, hand)
        if held < rest:
            k, v, used = self._got_in_kite(hand, rest - held)      # ── ORDER_FAULTS_20270101 ── (DEF-432)
            own, v = self._left_out(pos.symbol) > 0, v + self._gone(pos.symbol, rest - held - k, px)
            self._count_them(used)
            self._alert("SNX_PART_FILL", f"{pos.symbol}: {k} of its {rest} units were sold in Kite at ₹{v / k:,.2f}. The app books them at that price and sells the other {held}." if k == rest - held else
                        f"{pos.symbol}: Zerodha shows {held} units, the app {rest}. It sells the {held} that are there; the others were "
                        + ("probably sold by the app's sale that Zerodha does not list yet." if own else "closed outside the app.")
                        + f" At what price is not known: ₹{v / (rest - held):,.2f} is counted for them, compare the result with Kite.", "warning")
            pos.sold_units, pos.sold_value = pos.sold_units + rest - held, pos.sold_value + v
            rest = held
        pos.sale = {"tag": self._new_tag(), "order": None, "units": rest, "px": px, "sent": self.clock()}
        self._keep_sale(pos)                               # written down first, and sent under the note's tag
        try:
            with self._under(pos.sale["tag"]):
                pos.sale["order"] = str(self.executor.place_market_sell(pos.symbol, rest))
        except Exception as e:
            if self._sure_no(e):
                pos.sale = None
                self._keep_sale(pos)
                s = self._wait()
                self._alert("SNX_EXIT_STUCK", f"{pos.symbol}: the sale of {rest} units did not go through; tried again in {s:.0f} s, until it is sold", "critical", raw=repr(e))
            else:
                self._wait(ASK_AGAIN_S[0])
                self._alert("SNX_SALE_OUT", f"{pos.symbol}: no clear answer to the sale of {rest} units. It may be at Zerodha: the app looks for it there. When Zerodha has "
                            "not listed it for a minute, the app sends it once more, and says so if both were filled. Do not sell it in Kite meanwhile.", "critical", raw=repr(e))
            return None
        self._keep_sale(pos)
        return (self._average(pos), reason) if self._settle_sale(pos) and pos.sold_units >= pos.qty else None

    def _settle_sale(self, pos) -> bool:
        """The sale that was sent: how did it end? -> may (the rest) be sold now?"""
        s = pos.sale
        if not s.get("order"):
            book = self._listed() if s.get("tag") else []
            if book is None:
                s["none"] = None
                self._unreadable(pos, "the list of today's orders")
                return False
            mine = [o for o in book if str(o.get("tag") or "") == s["tag"]] if s.get("tag") else []
            if not mine:
                now = self.clock()
                first = s["none"] = s.get("none") or now
                if now - first < RESEND_S:
                    self._wait(ASK_AGAIN_S[0])
                    write_audit_log(f"[{self.TAG}][SALE] {pos.symbol}: the sale is not in Zerodha's list yet")
                    return False
                self.lost.append({"tag": s.get("tag"), "symbol": pos.symbol, "sig_ts": pos.sig_ts, "units": s["units"], "sent": s["sent"], "px": s.get("px")})
                pos.sale = None
                self._keep_sale(pos)
                write_audit_log(f"[{self.TAG}][SALE] {pos.symbol}: the sale of {s['units']} units has not arrived at Zerodha in {now - s['sent']:.0f} s: sent again")
                return True
            s["order"] = str(mine[0].get("order_id"))
            self._known(mine, False)
            self._keep_sale(pos)
        gone = pos.sold_units + int(s.get("done") or 0) >= pos.qty      # the sale that was given up came after all and has sold them: this one is taken back
        r = self._drive(s["order"], pos.symbol, "SELL", gone)
        if r.outcome == "UNRESOLVED":
            w = self._wait()
            if r.filled_qty and int(r.filled_qty) != s.get("done"):      # (for the next day, when no list shows it any more)
                s["done"], s["avg"] = int(r.filled_qty), float(r.avg_price or 0)
                over = pos.sold_units + s["done"] - pos.qty - s.get("over", 0)       # (more than there was, together with one that was given up: said at once)
                s["over"] = s.get("over", 0) + max(0, over)
                self._keep_sale(pos)
                if over > 0:
                    self._watch_minus(pos.symbol, over)
            if gone or pos.sold_units + int(s.get("done") or 0) >= pos.qty:
                self._alert("SNX_SECOND_SALE", f"{pos.symbol}: its units are sold, but a second sale is still open at Zerodha. Cancel it in Kite if you see it open "
                            f"there. The app also takes it back, asked again in {w:.0f} s", "critical", raw=f"order {s['order']}, status {r.status}")
            else:
                self._alert("SNX_SALE_OUT", f"{pos.symbol}: the sale of {s['units']} units is not confirmed. It may still work at Zerodha: no second order is sent, "
                            f"asked again in {w:.0f} s. Do not sell it in Kite meanwhile.", "critical", raw=f"order {s['order']}, status {r.status}")
            return False
        did = int(r.filled_qty or (s["units"] if r.outcome == "FILLED" else 0))
        n = min(did, pos.qty - pos.sold_units)
        if did - n > s.get("over", 0):
            self._watch_minus(pos.symbol, did - n - s.get("over", 0))
        if n > 0:
            pos.sold_units, pos.sold_value = pos.sold_units + n, pos.sold_value + n * float(r.avg_price or s.get("px") or pos.mark or pos.entry_px)
            self._sold_at = self.clock()
        pos.sale = None
        self._keep_sale(pos)
        if pos.sold_units < pos.qty and did < s["units"]:
            w = self._wait()
            self._alert("SNX_EXIT_STUCK", f"{pos.symbol}: Zerodha ended the sale with {n} of {s['units']} units sold; the rest is tried again in {w:.0f} s, until it is sold",
                        "critical", raw=f"order {s['order']}, status {r.status or r.outcome}. {r.message}")
            return False
        return True

    def _sale_of_before(self, pos) -> bool:
        """The sale was sent on an earlier day and had no end then. An order lives for its day, and today's list does not show it: the holdings tell
        what it has sold. -> may (the rest) be sold now?"""
        s, held = pos.sale, self._held(pos.symbol)
        if held is None:
            self._unreadable(pos, "the positions")
            return False
        held -= self._theirs(pos.symbol)                   # ── EMBER_F_20270101 ──
        n, px = min(int(s["units"]), max(0, pos.qty - pos.sold_units - held)), float(s.get("avg") or s.get("px") or pos.mark or pos.entry_px)
        k = min(n, pos.qty - pos.sold_units)
        pos.sold_units, pos.sold_value, pos.sale = pos.sold_units + k, pos.sold_value + k * px, None
        self._keep_sale(pos)
        if n > k:                                          # (together with one that was given up it has sold more than there was)
            self._watch_minus(pos.symbol, n - k)
        if n > int(s.get("done") or 0):
            self._alert("SNX_OLD_SALE", f"{pos.symbol}: {n} units were sold by an order of an earlier day, and the app does not know at what price. It counts them at "
                        f"₹{px:,.2f}: take the result of this trade from Kite.", "warning")
        write_audit_log(f"[{self.TAG}][SALE] {pos.symbol}: the sale {s.get('order') or 'without an answer'} of {s['units']} units is of an earlier day. The account holds {held} units, "
                        f"so it has sold {n}")
        return True

    def _beside(self, pos, own: int, rest: int, px: float) -> int:
        """── EMBER_F_20270101 ── (TD-438) Another LIVE strategy has bought this option too, and the account has fewer units than both together: own = what is left when
        theirs are taken off. Theirs are not sold. Ours that are missing were sold in Kite when an order there shows it, else when it stays so for two minutes (for some
        seconds the other strategy's book may still list what it has just sold). -> the units that may be sold now, 0 = none now."""
        from app.execution import broker_truth as BT
        t, miss = self.clock(), rest - own
        n, avg, ids = BT.closed_outside(self.executor, pos.symbol, self.SID, False, want=rest, entry_ts=pos.entry_ts)
        if n:
            say = f"{n} units of it were sold in Kite at ₹{avg:,.2f}. The app books them at that price and sends no order for them."
        else:
            m = pos.missing = pos.missing if pos.missing and pos.missing["n"] == miss else {"n": miss, "at": t, "k": 0}
            m["k"] += 1
            if m["k"] < NONE_READS or t - m["at"] < NONE_S:
                write_audit_log(f"[{self.TAG}][HOLDINGS] {pos.symbol}: another strategy holds it too, {own} of {rest} units are left for this one")
                if not own:
                    s = self._wait(None if t - m["at"] >= LAG_S else 2.0)
                    if t - m["at"] >= LAG_S:
                        self.alert_once(f"flat{pos.symbol}{pos.sig_ts}", "SNX_NOT_THERE", f"{pos.symbol}: Zerodha shows only the units of another strategy, and no sale explains "
                                        f"that. No order is sent. The app looks again in {s:.0f} s, and books it as closed when that stays so for 2 minutes.", "error")
                return own
            n, avg = miss, self._gone(pos.symbol, miss, px) / miss
            say = (f"{n} units of it are not in the account any more, only those of another strategy. At what price they were sold is not known: ₹{avg:,.2f} is booked, take the "
                   "result from Kite.")
        pos.missing = None
        pos.sold_units, pos.sold_value = pos.sold_units + n, pos.sold_value + n * avg
        self._keep_sale(pos)
        self._alert("BROKER_FLAT", f"{pos.symbol}: {say}", "warning")
        return min(own, pos.qty - pos.sold_units)

    def _not_there(self, pos, rest: int, px: float, reason: str, hand: List[dict]) -> Optional[Tuple[float, str]]:
        """The account shows nothing of it: believed with a proof only. ── ORDER_FAULTS_20270101 ── A sale by hand that explains it is that proof, and has its price."""
        from app.execution import broker_truth as BT
        k, v, used = self._got_in_kite(hand, rest)
        if k < rest and not BT.flat_proven(self.executor, pos.symbol, self.SID, False, not_before_ts=pos.entry_ts, clock=self.clock, log=write_audit_log):
            s = self._wait()
            self.alert_once(f"flat{pos.symbol}{pos.sig_ts}", "SNX_NOT_THERE", f"{pos.symbol}: Zerodha shows no holding of it, but no sale explains "
                            f"that. No order is sent. The app looks again in {s:.0f} s, and books it as closed when that stays so for 2 minutes.", "error")
            return None
        own = self._left_out(pos.symbol) >= rest > k
        pos.sold_units, pos.sold_value = pos.qty, pos.sold_value + v + self._gone(pos.symbol, rest - k, px)
        self._count_them(used)
        if k == rest:
            self._alert("BROKER_FLAT", f"{pos.symbol}: {'the rest of it' if rest < pos.qty else 'it'} was sold in Kite at ₹{v / k:,.2f}. The app books that price and sends no order.", "warning")
            return self._average(pos), reason if reason in ("KILL", "MANUAL") else "BROKER_FLAT"
        self._alert("BROKER_FLAT", f"{pos.symbol}: Zerodha shows no holding" + (", so the app's own sale that Zerodha does not list yet has sold it" if own else "")
                    + f" — only the row is closed, no order is sent. The price is not known: ₹{self._average(pos):,.2f} is booked, take the result from Kite.", "warning")
        return self._average(pos), "BROKER_FLAT" if reason not in ("KILL", "MANUAL") and not own else reason

    @staticmethod
    def _open_of(x: dict) -> int:
        """Units of a given-up sale that nobody has seen sold: neither the list (seen) nor by what is missing in the account (gone)."""
        return max(0, int(x["units"]) - int(x.get("seen") or 0) - int(x.get("gone") or 0))

    def _left_out(self, symbol: str) -> int:
        return sum(self._open_of(x) for x in self.lost if x["symbol"] == symbol)

    def _gone(self, symbol: str, n: int, px: float = 0.0) -> float:
        """So many units are gone without a sale the app knows: one that was given up has probably sold them, the last one first (when it was sent, the account
        still had them). When it is listed later they are not counted again. -> what they brought: at the price that sale was sent for, the others at px."""
        got = 0.0
        for x in reversed(self.lost):
            k = min(n, self._open_of(x)) if x["symbol"] == symbol else 0
            if k:
                x["gone"], n, got = int(x.get("gone") or 0) + k, n - k, got + k * float(x.get("px") or px)
        return got + n * px

    def _look_for_lost(self, now: bool = False) -> None:
        """Sales that were given up because Zerodha never listed them: one that comes after all is taken back, and what it sells counts: for the open
        trade in that option, be it a later one, else as sold twice."""
        t = self.clock()
        self.lost = [x for x in self.lost if day_start(int(x["sent"])) == day_start(int(t))]
        if not self.lost or self.executor is None or (not now and t - self._lost_at < ASK_AGAIN_S[1]):
            return
        self._lost_at, book = t, self._listed()
        for x in list(self.lost):
            o = next((o for o in book or [] if x.get("tag") and str(o.get("tag") or "") == x["tag"]), None)
            if o is None:
                continue
            self._known([o], False)
            done, was, p = self._filled(o), int(x.get("seen") or 0), self.pos
            wait = p is None and self.late is not None and self.late["symbol"] == x["symbol"]      # (first it has to be known what that buy has bought)
            if self._works(o):
                self._take_back(o, x["symbol"])
            elif not wait:
                self.lost.remove(x)
            if wait:
                continue
            n, x["seen"], v = max(0, done - was), max(done, was), done * float(o.get("average_price") or 0)      # what it has sold since the last look
            px, x["value"] = (v - float(x.get("value") or 0)) / n if n and v else 0.0, v
            for y in [x] + [y for y in self.lost if y is not x and y["symbol"] == x["symbol"]]:      # units that were missed in the account: now it is known who sold them
                k = min(n, int(y.get("gone") or 0))
                y["gone"], n = int(y.get("gone") or 0) - k, n - k
            if x not in self.lost and x["gone"]:
                self._gone(x["symbol"], x["gone"])         # (it is over and has not sold them: another one that was given up has)
            if done > 0:
                self.came.add(x["symbol"])
            more = min(n, p.qty - p.sold_units) if p is not None and p.mode == "LIVE" and p.symbol == x["symbol"] else 0
            if more > 0:
                p.sold_units, p.sold_value, self._sold_at = p.sold_units + more, p.sold_value + more * (px if px > 0 else p.mark), t
                if p.sold_units >= p.qty:
                    p.leaving = p.leaving or "BROKER_FLAT"         # (a trade that did not have to go yet: it is gone)
                    if p.sale and p.sale.get("order"):             # the one that was sent in its place is not wanted any more
                        self._take_back({"order_id": p.sale["order"]}, p.symbol)
            self._keep_lost()
            write_audit_log(f"[{self.TAG}][SALE] {x['symbol']}: the sale {o.get('order_id')} that was given up came after all: {o.get('status')}, {done} units sold")
            if n > 0 or (done > 0 and x not in self.lost):
                self._watch_minus(x["symbol"], n - more)

    def _keep_lost(self) -> None:
        p = self.pos
        self._keep_sale(p if p is not None and p.mode == "LIVE" and (p.leaving or p.sale or p.sold_units) else None)

    def _watch_minus(self, symbol: str, twice: int = 0, ours: int = 0) -> None:
        """A sale has ended: for three minutes the account is looked at. twice = so many units more were sold than the app had; ours: 2 = a sale of the
        app was given up in this option, 1 = nobody knows (after a restart), 0 = nothing of that kind."""
        for a in [a for a in self.after if a["symbol"] == symbol]:
            self.after.remove(a)
            twice, ours = twice + a["twice"], max(ours, a["ours"])
        self.after.append({"symbol": symbol, "sent": self.clock(), "n": 0, "twice": twice, "blind": 0, "ours": ours})

    def _look_for_minus(self) -> None:
        """Is the account short of an option that was sold just now? Two sales of the app may have filled, or the user has sold it in Kite while the app's
        sale was on its way. What counts is what the account shows; only when that cannot be read, what the app has worked out."""
        t = self.clock()
        for a in [a for a in self.after if t >= a["sent"] + MINUS_S[a["n"]]]:
            sym, twice, held = a["symbol"], a["twice"], self._held(a["symbol"])
            if held is None and not twice:
                a["sent"] = t + ASK_AGAIN_S[-1] - MINUS_S[a["n"]]      # (nothing to say without it: asked again later)
                continue
            a["n"], a["blind"] = a["n"] + 1, a["blind"] + 1 if held is None else 0
            short, end, said = max(0, -(held or 0)), a["n"] >= len(MINUS_S), self.minus.get(sym, 0)
            if end:
                self.after.remove(a)
            if held is not None and not short:
                self.minus.pop(sym, None)                  # (it was bought back)
            if held is not None and short < twice + said and a["n"] < 3:
                continue                                   # (Zerodha's positions can be behind its orders: the number has to be right)
            new = short > said or (short > 0 and twice > 0)
            if not new and not (twice and (end or a["blind"] > 1)):
                continue
            a["twice"] = 0                                 # (said now; what comes on top until the end is said then)
            ours = twice > 0 or a["ours"] > 1 or sym in self.came or any(x["symbol"] == sym for x in self.lost)      # (one that was given up, and Zerodha does not show it yet)
            if held is None:
                self.minus[sym] = said + twice
            if short:
                self.minus[sym] = short
                n = short - said - twice
                if n > 0:
                    q = n - self._left_out(sym)
                    self._gone(sym, n)
                    if q > 0 and self.pos is not None and self.pos.symbol == sym and self.pos.sale:
                        self.pos.sale["over"] = self.pos.sale.get("over", 0) + q      # (probably the sale that is still open: not said once more when that is seen)
                    self._keep_lost()
            code, why = ("SNX_SOLD_TWICE", "a sale that Zerodha had not shown for a minute was filled after all") if ours else (
                "SNX_SHORT", "more of it was sold than bought, by the app or in Kite" if a["ours"] else "it was probably sold in Kite as well")
            what = (f"the account is SHORT {short} units of it now, {why}. Look at Positions in Kite and buy them back there." if short else
                    f"{why}, so {twice} units were sold twice. " + (f"The account may be SHORT {said + twice} units of it now: look at Positions in Kite and buy them back there."
                                                                    if held is None else f"The account shows {held} units of it now: compare with Positions in Kite."))
            self._paged.pop(code, None)                    # (each of these is a new one for the phone)
            self._alert(code, f"{sym}: {what}", "critical", real=True)

    # ── KILL ──
    def _kill_is_over(self) -> bool:
        """A KILL that could not finish at once: no new real buy, and to PAPER when nothing is left. In the same run kill_switch's own watch
        does that; after a restart, or when that watch is over, this does. -> is it time now?"""
        if self.killed is None or (self.mode() == "LIVE" and (self.pos is not None or self.late is not None or self.clock() - self.killed < WATCH_S)):
            return False
        self.kill_pressed(False)
        return self.mode() == "LIVE"

    def kill_pressed(self, on: bool = True) -> None:
        """KILL is pressed (kill_switch says so before it waits for anything): no new real buy from now on, and a restart in the middle goes on with it.
        on = False: it is over. Takes no lock: a buy may hold it for half a minute."""
        self.killed = self.clock() if on else None
        self._write_note({"at": self.clock()} if on else None, "kill")

    def kill_waits(self) -> str:
        """KILL waits for …: the one order without an end, and what the app does by itself. "" = it waits for none."""
        p, b, then = self.pos, self.late, " and then goes to PAPER" if self.mode() == "LIVE" else ""
        if p is not None and p.sale:
            return (f"the sale of {p.symbol}: Zerodha has not said yet how it ended. The app asks again, sells what is left{then}. "
                    "Do not sell it in Kite meanwhile. You need not press KILL again.")
        if p is None and b is not None:
            return (f"the buy order of {b['symbol']}: Zerodha has not said yet how it ended. No trade is open. The app sells at once what it still "
                    f"buys{then}. Look at Orders in Kite. You need not press KILL again.")
        return ""

    def _to_paper(self) -> None:
        try:
            from app.execution import kill_switch as KS
            KS.now_flat(self.SID)
        except Exception as e:
            self._alert("KILL_SWITCH", f"{self.SID}: now flat — MODE FLIP FAILED ({e!r}), set PAPER in Settings", "error")

    def unsettled(self) -> Optional[dict]:
        """For the panel: the real order whose end nobody knows, None = there is none. (The names are those of a trade: standard_view.py lets them through.)"""
        b, p = self.late, self.pos
        s = p.sale if p is not None else None
        if s and self.clock() - s["sent"] < SAY_S:         # (every sale is out for a second or two)
            s = None
        if s:                                              # (first: who sells it in Kite meanwhile may be short)
            return {"action": "SELL", "symbol": p.symbol, "qty": s["units"], "entry_ts": int(s["sent"]), "order": s.get("order")}
        if b is not None:
            return {"action": "BUY", "symbol": b["symbol"], "qty": b["qty"], "entry_ts": int(b["sent"]), "order": b.get("order")}
        return None
