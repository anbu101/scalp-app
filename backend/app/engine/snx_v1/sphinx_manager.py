# backend/app/engine/snx_v1/sphinx_manager.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": fills, rows, alerts and the KILL path.
#
# The decisions are LiveDay's (sphinx_live.py) and the engine's; this class books them. Built on Beacon's and Ember's
# managers:
#   * any persistence import that failed REFUSES new entries (never trade from memory);
#   * paper_trades rows: group_id "SNX", trade_class = the leg (weekend, evening, morning, break), candle_ts = the signal minute's
#     candle, sl_price / tp_price = stop / target (0 = none);
#   * one lock around every buy and sale: the engine, KILL, "square off" and the 15:23 job may come at the same moment, and
#     only one of them may send an order.
# LIVE (off until Anbu switches it on in Settings): the real orders are SphinxOrders' (sphinx_orders.py, ── SNX_LIVE_SAFE_20261228 ──):
#   * a buy is sent once. Confirmed: a position. Cancelled with a part filled: a position of that part. Nothing filled: no
#     trade. Not settled in half a minute: followed until it is, and nothing else is bought before;
#   * a trade is closed in the book as soon as everything it has bought so far is sold. What its buy order still brings is a trade
#     of its own, sold at once; for the day's count of losing trades the parts of one buy are one trade;
#   * ── SNX_BROKER_STOP_20261229 ── the stop is an order at Zerodha too (sphinx_stop.py), which works while the app is closed; target and timed sales are the
#     engine's, while the app runs.
# Against the backtest: the paper fill is the price of the moment (the backtest pays the next minute's open, LIVE_FILL_20261229, and a small
# slippage); the stop sells at the first price seen at or under it, looked at every 2 seconds (the backtest: at the stop);
# while the app is closed nothing watches the position.
from __future__ import annotations

import threading
import time
import uuid
from contextlib import contextmanager
from typing import Callable, List, Optional, Tuple

from app.engine.snx_v1.sphinx_feed import minute_of_day
from app.engine.snx_v1.sphinx_orders import SphinxOrders
from app.risk.unread_settings import left_out              # ── ONE_READ_20270101 ──
from app.trading.expired_settle import settle_ts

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
PAGE_S = 600.0                     # ── SNX_LIVE_SAFE_20261228 ── the same kind of trouble with a real order goes to the phone at most this often
RING_S = 300.0                     # and trouble with a sale that stays rings in the bell this often, not with every try (each is in the log)
SAVE_S = 30.0                      # ── SAME_STRIKE_20270101 ── a real trade that the trade book did not take is tried again this often
READS, READ_PAUSE_S = 4, 1.0       # ── ONE_READ_20270101 ── a buy asks so often for settings that cannot be read, a second apart; then nothing is bought on this signal
STAYS = frozenset({"SNX_EXIT_STUCK", "SNX_SALE_OUT", "SNX_SECOND_SALE", "BROKER_UNREADABLE"})
INDEX_LOT = 25                     # Sensex units a lot, only when neither Settings nor the contract says it. ── SNX_LOT25_20270101 ──
LEG_WORDS = {"weekend": "Weekend trade", "evening": "Evening trade", "morning": "Morning breakout", "break": "Range break"}
EXIT_WORDS = {"SL": "stop", "TP": "target", "TIME": "time exit", "NEXT_MORNING": "morning sale",
              "MAKE_ROOM": "sold for the weekend or evening trade", "EOD": "square-off", "KILL": "KILL", "MANUAL": "closed by hand",
              "STALE": "stale row", "BROKER_FLAT": "closed at Zerodha already", "EXPIRED": "settled by the exchange"}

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
    from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade, grow_open_trade, get_conn
    from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──
except ImportError:
    _DEGRADED.append("paper_trades_repo")
    insert_paper_trade = close_paper_trade = grow_open_trade = get_conn = None  # type: ignore

try:
    from app.config.strategy_loader import load_strategy_config_ex
except ImportError:
    _DEGRADED.append("strategy_loader")
    load_strategy_config_ex = None  # type: ignore

try:
    from app.trading.zerodha_charges_calc import calculate_option_charges
    from app.utils.fo_exchange import charge_kw
except ImportError:
    _DEGRADED.append("charges")
    calculate_option_charges = charge_kw = None  # type: ignore


class SphinxPosition:
    def __init__(self, **k):
        self.sale: Optional[dict] = None                   # ── SNX_LIVE_SAFE_20261228 ── a real sale that was sent and has no end yet: tag, order, units
        self.booked_at = -1e9                              # when its units were last taken from Zerodha's list of orders
        self.sold_units, self.sold_value = 0, 0.0          # the part of a real position that is sold already
        self.priced = False                                # mark is a price really seen, not the buying price
        self.resumed = False                               # taken up after a restart: an earlier sale may still be at Zerodha
        self.leaving: Optional[str] = None                 # it has to go: tried until it is gone, whatever the price does
        self.by_stop = False                               # ── SNX_BROKER_STOP_20261229 ── its stop order at Zerodha has fired and sold it
        self.stop_tried, self.stop_lost, self.let_stop = False, 0, None      # one was sent; how often it was gone; the one that was given up, it may have sold
        self.stored = True                                 # the row in the trade book has all its units
        self.missing: Optional[dict] = None                # ── EMBER_F_20270101 ── another strategy holds the option too, and so many units of this trade are not there
        self.gone = False                                  # ── ORDER_FAULTS_20270101 ── Zerodha does not list its contract any more…
        self.ended: Optional[tuple] = None                 # …and its last day is over: what the exchange paid for a unit, on which day, in words
        # ── SAME_STRIKE_20270101 ──
        self.counted: dict = {}                            # orders by hand in sold_units: {order: [units, money]}
        self.hand_at, self.hand_seen, self.hand_wait = -1e9, (), None      # when the account is looked at next; what was bought and sold there then; since when a sale by hand is not clear
        self.dark_at = self.open_at = self.ended_at = self.gtt_at = None      # since when this trade's sale waits: for the books of the others, for the user's own order, for the settlement price, for the list of stop orders
        self.unsaved: Optional[dict] = None                # the row that the trade book did not take…
        self.save_at = -1e9                                # …and when it is tried again
        self.__dict__.update(k)


class SphinxManager(SphinxOrders):
    """One instance per process. The engine calls open_trade / close_trade; the state route reads pos and day_stats;
    kill_switch calls kill_adapter()."""

    _LOUD_WHEN_OFF = frozenset({"STALE_ROW", "STALE_FAIL", "CLOSE_ROW_FAIL", "PERSIST_DOWN", "ROW_FAIL", "LIVE_ROW_FAIL",
                                "DOUBLE_ENTRY", "EOD_BACKSTOP", "SNX_EXIT_STUCK", "SNX_SALE_OUT", "SNX_SHORT", "SNX_UNSOLD", "BROKER_UNREADABLE", "BROKER_FLAT",
                                "FILL_TIMEOUT", "SNX_ORDER_SETTLED", "SNX_ORDER_OPEN", "SNX_SOLD_TWICE", "SNX_SECOND_SALE", "SNX_NOTE_BAD",
                                "SNX_NOT_THERE", "RESUME_FAIL", "GTT_FAIL", "GTT_CANCEL_FAIL", "SNX_STOP_LATE", "SNX_STOP_GONE"})        # ── LIVE_DAY1_20261229 ── (RESUME_FAIL: a real trade may be open that the app cannot read)
    # ── BB3_LIVE_20261229 ── (TD-409) what is Sphinx's own; Beacon's manager says its own
    GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT = GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT
    ALONE = True                                           # ── LIVE_DAY1_20261229 ── a contract that another strategy holds is not bought (Beacon; ── EMBER_F_20270101 ── Sphinx too: Ember buys Sensex options now)

    def __init__(self, executor=None, *, cfg_fn: Optional[Callable] = None, notifier=None,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep):
        self.executor = executor
        self.cfg_fn = cfg_fn
        self._mode_was: Optional[str] = None               # ── ONE_READ_20270101 ── the mode of the last reading that came through…
        self._unread_since: Optional[int] = None           # …and since when the day could not be set up without one
        self.notifier = notifier
        self.clock, self.sleep = clock, sleep
        self.pos: Optional[SphinxPosition] = None
        self.price_fn: Optional[Callable[[str], Optional[float]]] = None      # the engine's: what the option sells for now
        self.kite_fn: Optional[Callable] = None            # ── ORDER_FAULTS_20270101 ── the engine's: Kite, for the index on the last day of a contract
        self.lock = threading.RLock()
        self._allow_degraded = False                       # tests only
        self.day_stats = {"entries": 0, "exits": {}, "refused": None}
        self._said = set()
        self.last_net: Optional[float] = None
        self._deep, self._out, self._who = 0, [], None     # phone messages wait until the lock is free
        self._mail, self._mail_lock, self._mailing = [], threading.Lock(), False
        self._paged, self._rang = {}, {}
        self.closed = 0                                    # trades closed in this run, whoever closed them
        self._orders_init()

    @contextmanager
    def _busy(self):
        """── SNX_LIVE_SAFE_20261228 ── One lock around every buy and sale. The phone messages of it go out after it, in order."""
        out: list = []
        try:
            with self.lock:
                self._deep, self._who = self._deep + 1, threading.get_ident()
                try:
                    yield
                finally:
                    self._deep -= 1
                    if not self._deep:
                        out, self._out, self._who = self._out, [], None
        finally:                                           # (also when something went wrong in the middle)
            self._post(out)

    def _post(self, out: list) -> None:
        """── SNX_LIVE_SAFE_20261228 ── Telegram may take 10 seconds for each chat, and the engine looks at what it holds every 2: so the messages go out from a
        thread of their own, in order."""
        if self.notifier is not None:                      # (tests)
            for x in out:
                self._notify(*x)
            return
        with self._mail_lock:
            self._mail += out
            if self._mailing or not self._mail:
                return
            self._mailing = True
        threading.Thread(target=self._mailman, name=f"{self.SID.lower()}_phone", daemon=True).start()

    def _mailman(self) -> None:
        while True:
            with self._mail_lock:
                if not self._mail:
                    self._mailing = False
                    return
                x = self._mail.pop(0)
            self._notify(*x)

    # ── config / mode ──
    def read(self) -> Tuple[dict, bool]:
        """── ONE_READ_20270101 ── (DEF-463) One reading of the settings file -> (the settings, could it NOT be read?). Then they are the built-in ones, PAPER with 10 lots
        and every trade switched on: fit to be shown, never to buy by."""
        if self.cfg_fn:
            cfg, unread = self.cfg_fn(), False
        else:
            try:
                cfg, unread = load_strategy_config_ex(self.SID)
            except Exception as e:                         # (what stands in the file is no settings; or there is no loader, _DEGRADED)
                cfg, unread = None, True
                write_audit_log(f"[{self.TAG}][SETTINGS] {e!r}")
        cfg = cfg or {}
        if not unread:
            self._mode_was, self._unread_since = self.mode_of(cfg), None
        return cfg, bool(unread)

    def cfg(self) -> dict:
        return self.read()[0]

    @staticmethod
    def mode_of(cfg: dict) -> str:
        m = _xm.normalize(cfg.get("trade_execution_mode", "PAPER"))
        return "LIVE" if m == "PAPER_LIVE" else m          # the paper twin is booked by paper_trades_repo

    def mode(self) -> str:
        """── ONE_READ_20270101 ── While the settings cannot be read: as they said it last. WAS: PAPER, so an OFF strategy came on, and a KILL that waited for an order was forgotten.
        (A buy does not go by this: _settings_to_buy.)"""
        cfg, unread = self.read()
        return self._mode_was if unread and self._mode_was else self.mode_of(cfg)

    def attach_executor(self, executor) -> None:
        self.executor = executor

    def qty(self, lot: Optional[int] = None, cfg: Optional[dict] = None) -> Tuple[int, int, int]:
        cfg = self.cfg() if cfg is None else cfg
        lots = max(1, int(cfg.get("lots") or 1))
        lot_size = int(cfg.get("lot_size") or 0) or int(lot or 0) or self.INDEX_LOT
        return lots, lot_size, lots * lot_size

    def net_of(self, entry: float, exit_px: float, qty: int, symbol: str = "SENSEX") -> float:
        """After charges, exactly as the row's net_pnl is worked out (BSE's rate for a Sensex option)."""
        ch = 0.0
        if calculate_option_charges is not None:
            ch = calculate_option_charges(entry_price=float(entry), exit_price=float(exit_px), qty=int(qty),
                                          direction="LONG", **charge_kw(symbol)).total_charges
        return round((float(exit_px) - float(entry)) * int(qty) - ch, 2)

    # ── alerts ──
    def live_left(self) -> bool:
        """── SNX_LIVE_SAFE_20261228 ── Is real money in it: a LIVE trade, or a real buy that is not settled. Also when the setting is PAPER or OFF by now."""
        return self.late is not None or (self.pos is not None and self.pos.mode == "LIVE")

    def _alert(self, code, msg, severity="warning", real=False, raw=""):
        """real = it is about a real order, whatever the setting says by now (after a KILL it says PAPER). raw = what the machine said: for the log and
        the bell's second line, not for the phone."""
        plain, msg = msg, f"{msg} ({raw})" if raw else msg
        write_audit_log(f"[{self.TAG}][{code}] {msg}")
        if code in STAYS:
            was = self._rang.get(code)
            if was and was[1] == severity and self.clock() - was[0] < RING_S:
                return
            self._rang[code] = (self.clock(), severity)
        try:
            m = str(self.mode() or "PAPER").upper()
        except Exception:
            m = "PAPER"
        if m == "OFF" and self.pos is None and self.late is None and code not in self._LOUD_WHEN_OFF:
            write_audit_log(f"[{self.TAG}][{code}][OFF_QUIET] strategy OFF and flat — kept out of the bell")
            return
        live = real or m == "LIVE" or self.live_left()     # ── SNX_LIVE_SAFE_20261228 ── (a real order may be out under PAPER)
        try:
            record_alert(code, msg, severity=severity, strategy_id=self.SID, mode="live" if live else m.lower())
        except Exception:
            pass
        if live and severity == "critical":                # ── SNX_LIVE_SAFE_20261228 ── what needs a look into Kite goes to the phone too
            self._page(code, plain)

    def _page(self, code, msg, severity="error"):
        t = self.clock()
        if t - self._paged.get(code, -1e9) < PAGE_S:
            return
        self._paged[code] = t
        x = ("notify_critical", {"severity": severity, "message": msg, "strategy_id": self.SID, "mode": "LIVE"})
        if self._who == threading.get_ident():             # in the middle of a buy or a sale: after it
            self._out.append(x)
        else:
            self._post([x])

    def alert_once(self, key, code, msg, severity="warning", raw=""):
        if key in self._said:
            return
        self._said.add(key)
        self._alert(code, msg, severity, raw=raw)

    def new_day(self):
        self.day_stats = {"entries": 0, "exits": {}, "refused": None}
        self._said = set()
        self._notes_of_before()                            # ── SNX_LIVE_SAFE_20261228 ── orders from before a restart, or of an earlier day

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
            write_audit_log(f"[{self.TAG}][NOTIFY_FAIL] {fn_name}: {e!r}")

    # ── entry ──
    def _settings_to_buy(self, symbol: str) -> Optional[dict]:
        """── ONE_READ_20270101 ── (DEF-463) The one reading a buy goes by: LIVE or not, how many lots, and is this kind of trade switched on. WAS two readings: when only the second one failed,
        a real order of the built-in 10 lots went out; when only the first one failed, a LIVE signal became a paper trade without a word. None = the file cannot be read, also not in the next
        three seconds: nothing is bought on this signal, and that is said (left_out)."""
        for n in range(READS):
            if n:
                self.sleep(READ_PAUSE_S)
            cfg, unread = self.read()
            if not unread:
                return cfg
        left_out(self.SID, symbol, was=self._mode_was)
        return None

    def day_waits(self, now_i: int) -> bool:
        """── ONE_READ_20270101 ── The engine is to set its day up, and the settings cannot be read. True = it waits, and asks again in some seconds. WHY: a day on the built-in settings has
        kinds of trade in it that the user has switched off. False = a trade of today is open (the app was started again) and it has lasted ten seconds: the day's rules have to sell it, and they are
        the same whatever the settings say; the engine then buys nothing that day. (Stop, target and timed sales work in any case, and an option of an earlier day needs no more.)"""
        if minute_of_day(now_i) < 9 * 60 + 15:
            return True                                    # (the ten seconds count from 09:15 on)
        self._unread_since = self._unread_since or now_i
        if self.late is None and (self.pos is None or self.pos.carried):
            left_out(self.SID, was=self._mode_was)         # (said when it lasts a minute)
            return True
        return now_i - self._unread_since < 10

    def open_trade(self, *, symbol: str, token: int, side: str, leg: str, ltp: Optional[float], sig_ts: int,
                   stop_frac: Optional[float] = None, target_frac: Optional[float] = None, lot: Optional[int] = None,
                   note: str = "", switch: Optional[str] = None) -> Optional[float]:
        """Buy one option. Returns the fill price, or None when nothing was bought (each refusal alerts). switch = the setting that has to be on for this kind of trade."""
        with self._busy():
            if _DEGRADED and not self._allow_degraded:
                self._alert("PERSIST_DOWN", f"degraded imports {_DEGRADED} — REFUSING to trade (never trade from memory)",
                            "critical")
                return None
            if self.pos is not None:
                self._alert("DOUBLE_ENTRY", f"{symbol} refused — a position is already open (one trade at a time)", "error")
                return None
            cfg = self._settings_to_buy(symbol)            # ── ONE_READ_20270101 ── (under the lock: a KILL that is over by now has set them to PAPER)
            if cfg is None:
                return None
            mode = self.mode_of(cfg)
            if mode == "OFF" or not cfg.get(switch, True):
                write_audit_log(f"[{self.TAG}][MODE_OFF] {leg} {symbol} entry ignored — {'strategy' if mode == 'OFF' else 'this kind of trade is'} OFF")
                return None
            if not ltp or float(ltp) <= 0:
                self._alert("NO_QUOTE", f"{symbol}: no price for the option right now — nothing bought", "error")
                return None
            # ── SNX_LIVE_SAFE_20261228 ── one trade at a time, also while nobody knows what the last order bought; and KILL is a stop
            wait = (f"the order for {self.late['symbol']} is not settled at Zerodha yet" if self.late is not None else
                    "KILL is not finished" if self.killed is not None and mode == "LIVE" else
                    "the stop order (GTT) of an earlier trade in this option is still at Zerodha and would sell this one too" if mode == "LIVE" and self._old_stop_in_the_way(symbol) else None)      # ── SNX_BROKER_STOP_20261229 ── (the contract the alert is about stands first)
            if wait:
                self._alert("NO_NEW_TRADES", f"{self.NAME}: {wait}, so BUY {symbol} was not sent.", "error")
                return None
            _, lot_size, qty = self.qty(lot, cfg)
            if qty <= 0:                                   # (Ember: DTE × lots is 0 for this day)
                write_audit_log(f"[{self.TAG}][NO_LOTS] {leg} {symbol} entry ignored — 0 lots today")
                return None
            b = {"symbol": symbol, "token": int(token or 0), "side": side, "leg": leg, "sig_ts": int(sig_ts), "stop": stop_frac,
                 "target": target_frac, "lot_size": lot_size, "qty": qty, "ltp": float(ltp)}
            got: Optional[Tuple[float, int]] = (float(ltp), qty)
            if mode == "LIVE":
                got = self._buy_live(b)
                if got is None:
                    if self.late is not None:              # an order nobody could settle: what it bought so far is the trade
                        self.follow(now=True)
                        self._tend_stop(True)              # ── SNX_BROKER_STOP_20261229 ──
                    return self.pos.entry_px if self.pos is not None else None
            if not self._book(b, mode, *got, note=note):
                return None
            if mode == "LIVE" and self.pos.row_id:
                self._write_note(None)                     # bought, and the trade is in the book
            if mode == "LIVE":
                self._tend_stop(True)                      # ── SNX_BROKER_STOP_20261229 ── its stop order goes to Zerodha
            if got[1] < qty:
                self._alert("SNX_PART_FILL", f"{symbol}: only {got[1]} units were bought, the rest of the order was cancelled. The app "
                            "goes on with these.", "warning")
            return self.pos.entry_px

    def _book(self, b: dict, mode: str, fill: float, qty: int, note: str = "") -> bool:
        """The option that was bought becomes the open trade: its row, the position, the phone message. -> False = a paper trade that
        could not be stored."""
        symbol, side, leg, fill, lots = b["symbol"], b["side"], b["leg"], round(float(fill), 2), max(1, int(qty) // b["lot_size"])
        stop, target = self._levels(b, fill)
        stop_px, target_px = (round(x, 2) if x else None for x in (stop, target))
        pid, left = str(uuid.uuid4()), None
        row = dict(paper_trade_id=pid, strategy_name=self.SID, trade_mode=mode, symbol=symbol, token=b["token"],
                   side=side, entry_price=fill, candle_ts=b["sig_ts"], sl_price=float(stop_px or 0.0),
                   tp_price=float(target_px or 0.0), rr=round(b["target"] / b["stop"], 2) if b["stop"] and b["target"] else 0.0,
                   lots=lots, lot_size=b["lot_size"], qty=int(qty), trade_direction="LONG", trade_class=leg)
        try:
            insert_paper_trade(group_id=self.GROUP, **row)
        except Exception as e:
            if mode != "LIVE":
                self._alert("ROW_FAIL", f"{symbol}: {e!r} — paper entry not stored, nothing bought", "error")
                return False
            self._alert("LIVE_ROW_FAIL", f"{symbol}: {qty} units are OPEN AT ZERODHA and could not be saved in the trade book. The app watches and sells them, "
                        "also after a restart. Is the disk full?", "critical", raw=repr(e))
            pid, left = None, row                          # ── SAME_STRIKE_20270101 ── (DEF-441) tried again: _save_again
        self.pos = SphinxPosition(row_id=pid, symbol=symbol, token=b["token"], side=side, leg=leg, entry_px=fill, qty=int(qty),
                                  lots=lots, mode=mode, sl=stop, tp=target, entry_ts=int(self.clock()), sig_ts=b["sig_ts"],
                                  mark=fill, priced=True, carried=False, booked_at=self.clock(), unsaved=left, save_at=self.clock() + SAVE_S)
        if mode == "LIVE":
            self._show()                                   # ── SAME_STRIKE_20270101 ── (DEF-441)
        self.day_stats["entries"] += not b.get("booked")   # (a late part of the same buy is no second entry)
        b["booked"], b["paid"] = int(b.get("booked") or 0) + int(qty), float(b.get("paid") or 0) + int(qty) * fill
        write_audit_log(f"[{self.TAG}][ENTRY][{mode}] {leg} {symbol} @ {fill} stop={stop_px} target={target_px} qty={qty} {note}")
        self._out.append(("notify_trade_entry", {
            "strategy_id": self.SID, "mode": mode, "symbol": symbol, "side": side, "entry_price": fill, "quantity": int(qty),
            "sl": stop_px, "tp": target_px, "note": f"{self.NAME} · {self.LEG_WORDS.get(leg, leg)} · {note}".strip(" ·")}))
        return True

    @staticmethod
    def _levels(b: dict, fill: float) -> Tuple[Optional[float], Optional[float]]:
        return fill * (1 - b["stop"]) if b["stop"] else None, fill * (1 + b["target"]) if b["target"] else None

    def _save_again(self, now: bool = False) -> None:
        """── SAME_STRIKE_20270101 ── (DEF-441) A real trade that the trade book did not take, or not with all its units: tried again every half minute. WAS: never, so it was
        in no list of trades and no other strategy saw it there. Written down once: a row that was stored although the answer was an error is found by its number."""
        p = self.pos
        if p is None or p.mode != "LIVE" or (p.row_id and p.stored) or not (p.row_id or p.unsaved) or (self.clock() < p.save_at and not now):
            return
        p.save_at = self.clock() + SAVE_S
        try:
            if not p.row_id:
                pid = p.unsaved["paper_trade_id"]
                if not self._rows("SELECT paper_trade_id FROM paper_trades WHERE paper_trade_id=?", (pid,)):
                    insert_paper_trade(group_id=self.GROUP, **p.unsaved)
                from app.db import live_rows
                table, key, _ = live_rows.where(get_conn(), pid)
                get_conn().execute(f"UPDATE {table} SET entry_time=? WHERE {key}=?", (int(p.entry_ts), pid))      # (when it was bought, not when it was saved)
                get_conn().commit()
                p.row_id, p.stored = pid, p.qty == p.unsaved["qty"]
                write_audit_log(f"[{self.TAG}][ROW] {p.symbol}: the trade is in the trade book now ({pid})")
                if self.stop is not None and self._for(self.stop, p):
                    self._stop_row(self.stop, self.stop.get("id"))
            if not p.stored:
                grow_open_trade(p.row_id, qty=p.qty, lots=p.lots, entry_price=p.entry_px, sl_price=round(p.sl or 0.0, 2), tp_price=round(p.tp or 0.0, 2))
                p.stored = True
            if self.late is None:
                self._write_note(None)                     # (the trade book has it: after a restart the note of its buy is not needed any more)
        except Exception as e:                             # (it was said when it failed first)
            write_audit_log(f"[{self.TAG}][ROW] {p.symbol}: still not in the trade book: {e!r}")

    def _store_units(self, p: SphinxPosition) -> None:
        if not p.row_id:
            return
        try:
            grow_open_trade(p.row_id, qty=p.qty, lots=p.lots, entry_price=p.entry_px, sl_price=round(p.sl or 0.0, 2), tp_price=round(p.tp or 0.0, 2))
            p.stored = True
        except Exception as e:
            p.stored = False
            self._alert("LIVE_ROW_FAIL", f"{p.symbol}: the trade has {p.qty} units AT ZERODHA, but the trade book could not be told. The app "
                        "watches all of them, and tries to save them again at the sale.", "critical", raw=repr(e))

    @staticmethod
    def _average(pos: SphinxPosition) -> float:
        return pos.sold_value / pos.sold_units if pos.sold_units else float(pos.mark or pos.entry_px)

    # ── exit ──
    def close_trade(self, *, reason: str, ltp: Optional[float] = None, again: bool = False) -> Optional[float]:
        """Close the open position (paper: at ltp, else what it sells for now, else its last price). Returns the price, or
        None when nothing was open or a real sale is not through yet (the engine tries again: again=True keeps to the pauses)."""
        with self._busy():
            pos = self.pos
            if pos is None:
                return None
            if pos.mode == "LIVE" and (again or reason not in ("KILL", "MANUAL")) and self.clock() < self._wait_until:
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
                    write_audit_log(f"[{self.TAG}][EXIT] {pos.symbol}: no price seen since the restart, booked at the buying price")
            if pos.mode == "LIVE":
                # ── SNX_LIVE_SAFE_20261228 ── it has to go, also after a restart: the engine goes on until it is gone (a KILL is the last word)
                pos.leaving = reason if reason == "KILL" else pos.leaving or reason
                self._keep_sale(pos)
                if self.late is not None:
                    self.follow(now=True)                  # what came late is sold with the rest
                got = self._sell_live(pos, px, reason)
                if got is None:
                    return None
                px, reason = got
            self._wait_n, self._wait_until = 0, 0.0
            px = round(px, 2)
            self._save_again(True)                         # ── SAME_STRIKE_20270101 ── (DEF-441)
            if not pos.stored:
                self._store_units(pos)
            if pos.row_id:
                try:
                    end = {"exit_time": settle_ts(pos.ended[1])} if reason == "EXPIRED" else {}      # ── ORDER_FAULTS_20270101 ── (DEF-435) at 15:30 of its last day: it is no result of today
                    close_paper_trade(paper_trade_id=pos.row_id, exit_price=px, exit_reason=reason, **end)
                except Exception as e:
                    self._alert("CLOSE_ROW_FAIL", f"{pos.symbol}: {e!r}", "error")
            self.day_stats["exits"][reason] = self.day_stats["exits"].get(reason, 0) + 1
            net = self.net_of(pos.entry_px, px, pos.qty, pos.symbol)
            write_audit_log(f"[{self.TAG}][EXIT][{pos.mode}] {reason} {pos.leg} {pos.symbol} @ {px} net={net:,.0f}")
            self.last_net = net
            self.pos, self.closed = None, self.closed + 1
            if pos.mode == "LIVE":
                self._keep_sale(None)
                self._watch_minus(pos.symbol)
                self._rang = {}                            # (the next trade's trouble is a new one, in the bell and on the phone)
                self._paged = {k: t for k, t in self._paged.items() if k in ("FILL_TIMEOUT", "SNX_ORDER_OPEN")}
                if self.late is not None:                  # ── SNX_LIVE_SAFE_20261228 ── what its buy order still brings is sold at once
                    self.late["leave"] = pos.leaving
                self._write_note(self.late)
            fn = {"SL": "notify_sl_exit", "TP": "notify_tp_exit"}.get(reason, "notify_manual_exit")
            self._out.append((fn, {"strategy_id": self.SID, "mode": pos.mode, "symbol": pos.symbol, "side": pos.side,
                                   "entry_price": pos.entry_px, "exit_price": px, "quantity": pos.qty,
                                   "pnl": round((px - pos.entry_px) * pos.qty, 2), "exit_reason": reason,
                                   "reason": self.EXIT_WORDS.get(reason, reason)}))
            return px

    # ── restart ──
    def _rows(self, sql, args) -> list:
        if get_conn is None:
            return []
        cur = get_conn().execute(on_book(get_conn(), sql), args)   # ── LIVE_TRADES_TABLE_20261229 ── LIVE rows are in `trades`
        return [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]

    _COLS = ("paper_trade_id, symbol, token, side, entry_price, exit_price, exit_reason, qty, lots, trade_mode, sl_price, tp_price,"
             " candle_ts, entry_time, exit_time, trade_class")

    def today_rows(self, day_start: int) -> list:
        """Today's rows (opened today), oldest first; twins left out."""
        return self._rows(f"SELECT {self._COLS} FROM paper_trades WHERE strategy_name=? AND candle_ts >= ?"
                          " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts", (self.SID, int(day_start)))

    def open_rows_any_day(self) -> list:
        """Oldest first, ── LIVE_DAY1_20261229 ── a real one before any paper one: the first is taken up, a second one is not watched."""
        rows = self._rows(f"SELECT {self._COLS} FROM paper_trades WHERE strategy_name=? AND exit_price IS NULL"
                          " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts", (self.SID,))
        return sorted(rows, key=lambda r: str(r.get("trade_mode") or "").upper() != "LIVE")

    def last_sale(self, day_start: int) -> Optional[int]:
        """When this strategy sold last today (epoch), whatever day it was bought; None = not yet."""
        r = self._rows("SELECT MAX(exit_time) AS t FROM paper_trades WHERE strategy_name=? AND exit_time >= ?"
                       " AND paper_trade_id NOT LIKE 'SHD:%'", (self.SID, int(day_start)))
        return int(r[0]["t"]) if r and r[0]["t"] else None

    @staticmethod
    def _leg_of(r: dict) -> str:
        """The leg of a row that does not say it."""
        return "morning"

    def resume_row(self, r: dict, carried: bool = False) -> SphinxPosition:
        sl, tp = (float(r[k]) if r.get(k) else None for k in ("sl_price", "tp_price"))
        self.pos = SphinxPosition(
            row_id=r.get("paper_trade_id"), symbol=r["symbol"], token=int(r.get("token") or 0), side=r["side"],
            leg=str(r.get("trade_class") or self._leg_of(r)), entry_px=float(r["entry_price"]), qty=int(r["qty"]),
            lots=int(r.get("lots") or 1), mode=str(r.get("trade_mode") or "PAPER").upper(), sl=sl, tp=tp,
            entry_ts=int(r.get("entry_time") or r.get("candle_ts") or 0), sig_ts=int(r.get("candle_ts") or 0),
            mark=float(r["entry_price"]), carried=bool(carried), resumed=True, booked_at=float(r.get("entry_time") or 0))
        if self.pos.mode == "LIVE":
            self._show()                                   # ── SAME_STRIKE_20270101 ── (DEF-441)
            self._take_up_sale(self.pos)                   # ── SNX_LIVE_SAFE_20261228 ── it was being sold when the app was closed
            if self.killed is not None:
                self.pos.leaving = "KILL"
        write_audit_log(f"[{self.TAG}][RESUME] open {self.pos.leg} {self.pos.symbol} @ {self.pos.entry_px} ({self.pos.mode})"
                        f"{' (from an earlier session)' if carried else ''} stop={sl} target={tp}")
        p = self.pos
        self._stop_back(p)                                 # ── SNX_BROKER_STOP_20261229 ── (its stop may have sold it meanwhile)
        return p

    def mark_stale(self, r: dict, why: str) -> None:
        """A row that cannot be watched (an intraday trade the app was closed through, or a second open one): closed at its
        buying price as STALE, never adopted."""
        rid = r.get("paper_trade_id")
        self._stop_of_row(r)                               # ── SNX_BROKER_STOP_20261229 ── no stop order outlives its row
        if close_paper_trade is not None and rid:
            try:
                close_paper_trade(paper_trade_id=rid, exit_price=float(r["entry_price"]), exit_reason="STALE")
            except Exception as e:
                self._alert("STALE_FAIL", f"{rid}: {e!r}", "error")
        live = str(r.get("trade_mode") or "").upper() == "LIVE"
        self._alert("STALE_ROW", f"{r.get('symbol')} ({r.get('trade_class') or 'trade'}) open since an earlier session — closed as "
                    f"STALE at its buying price; {why}" + (". IT MAY STILL BE OPEN AT ZERODHA: look in Kite." if live else ""),
                    "critical" if live else "error")

    # ── KILL, and "Close this trade" ──
    def _all_out(self, reason: str) -> int:
        """── SNX_LIVE_SAFE_20261228 ── The open trade is sold. A real buy that is not settled is taken back, and what it still buys is sold at once."""
        with self._busy():
            if self.late is not None:
                self.late["leave"] = reason
                self._write_note(self.late)
                self.follow(now=True)
            return 1 if self.close_trade(reason=reason) is not None else 0

    def close_by_hand(self) -> int:
        return self._all_out("MANUAL")

    def kill_all(self) -> int:
        n = self._all_out("KILL")
        write_audit_log(f"[{self.TAG}][KILL] flattened {n} position(s)")
        return n

    def open_left(self) -> int:
        """What a KILL has to wait for: an open trade, or a real buy that is not settled."""
        return int(self.pos is not None or self.late is not None)

    def kill_adapter(self) -> dict:
        """kill_switch contract: {"closed", "remaining", "detail"}."""
        n = self.kill_all()
        p, b = self.pos, self.late
        return {"closed": n, "remaining": self.open_left(),
                "detail": [f"{self.SID} closed {n}"] + ([f"its sale is not settled: {p.symbol}" if p.sale else f"still open: {p.symbol}"] if p else [])
                + ([f"a buy order is not settled: {b['symbol']}"] if b else [])}
