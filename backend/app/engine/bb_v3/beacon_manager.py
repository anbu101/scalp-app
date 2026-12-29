# backend/app/engine/bb_v3/beacon_manager.py
#
# ── BB3_PAPER_20261226 ── (TD-370) BB_V3 "Beacon": fills, paper rows, alerts and the kill path.
#
# The decisions are LiveDay's (beacon_live.py, the backtest's own functions); this class books them. Built on
# EmcManager's pattern (Ember):
#   * any persistence import that failed REFUSES new entries (never trade from memory);
#   * PAPER only: Beacon goes LIVE only after its paper weeks (the BB3 Bible's plan), so LIVE and PAPER + LIVE
#     are refused with an alert and nothing is bought;
#   * generic paper_trades rows: group_id "BB3", trade_class = the leg (call, put, weekend), candle_ts = the
#     signal minute's candle, sl_price = the stop (0 for the weekend call).
# Divergence ledger against the backtest: (1) the paper fill is the price of the moment (the backtest pays the
# next minute's close + Rs 2; its "live" mode the next minute's open); (2) the stop sells at the first price seen
# at or under it, looked at every 2 seconds (the backtest: at the stop); (3) while the app is closed nothing
# watches the position.
from __future__ import annotations

import time
import uuid
from typing import Callable, Optional

try:
    from app.risk import execution_modes as _xm
except Exception:                                          # standalone tests
    class _xm:                                             # type: ignore
        @staticmethod
        def normalize(raw, default="PAPER"):
            m = str(raw or default).strip().upper().replace("+", "_").replace(" ", "_")
            return m if m in ("OFF", "PAPER", "LIVE", "PAPER_LIVE") else default

STRATEGY_ID = "BB_V3"
GROUP = "BB3"
INDEX_LOT = 30                     # BankNifty units a lot (lot_size 0 = this, as in the backtest)
EXIT_WORDS = {"SL": "stop", "XOVER": "SuperTrend exit", "SLOW": "slow exit", "EOD": "15:20 square-off",
              "WEEKEND": "09:20 sale of the weekend call", "KILL": "KILL", "MANUAL": "closed by hand", "STALE": "stale row"}

_DEGRADED = []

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
    from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──
except ImportError:
    _DEGRADED.append("paper_trades_repo")
    insert_paper_trade = close_paper_trade = get_conn = None  # type: ignore

try:
    from app.config.strategy_loader import load_strategy_config
except ImportError:
    _DEGRADED.append("strategy_loader")
    load_strategy_config = None  # type: ignore

try:
    from app.backtest.charges.charges_model import charges_for_long_trade
except ImportError:
    _DEGRADED.append("charges_model")
    charges_for_long_trade = None  # type: ignore


class BeaconPosition:
    def __init__(self, **k):
        self.__dict__.update(k)


class BeaconManager:
    """One instance per process. The engine calls open_trade / close_trade; the state route reads state();
    kill_switch calls kill_adapter()."""

    _LOUD_WHEN_OFF = frozenset({"STALE_ROW", "STALE_FAIL", "CLOSE_ROW_FAIL", "PERSIST_DOWN", "ROW_FAIL",
                                "DOUBLE_ENTRY", "EOD_BACKSTOP"})

    def __init__(self, *, cfg_fn: Optional[Callable] = None, notifier=None, clock: Callable[[], float] = time.time):
        self.cfg_fn = cfg_fn
        self.notifier = notifier
        self.clock = clock
        self.pos: Optional[BeaconPosition] = None
        self.lot_size: Optional[int] = None          # the contract's own lot, when the chain gave one
        self._allow_degraded = False                 # tests only
        self.day_stats = {"entries": 0, "exits": {}, "refused": None}
        self._said = set()
        self.last_net: Optional[float] = None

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
        return _xm.normalize(self.cfg().get("trade_execution_mode", "PAPER"))

    def qty(self):
        cfg = self.cfg()
        lots = max(1, int(cfg.get("lots") or 1))
        lot_size = int(cfg.get("lot_size") or 0) or int(self.lot_size or 0) or INDEX_LOT
        return lots, lot_size, lots * lot_size

    def net_of(self, entry: float, exit_px: float, qty: Optional[int] = None) -> float:
        q = int(qty if qty is not None else (self.pos.qty if self.pos else self.qty()[2]))
        ch = 0.0
        if charges_for_long_trade is not None:
            ch = charges_for_long_trade(entry_price=float(entry), exit_price=float(exit_px), qty=q).total_charges
        return round((float(exit_px) - float(entry)) * q - ch, 2)

    # ── alerts ──
    def _alert(self, code, msg, severity="warning"):
        write_audit_log(f"[BB3][{code}] {msg}")
        try:
            m = str(self.mode() or "PAPER").upper()
        except Exception:
            m = "PAPER"
        if m == "OFF" and getattr(self, "pos", None) is None and code not in self._LOUD_WHEN_OFF:
            write_audit_log(f"[BB3][{code}][OFF_QUIET] strategy OFF and flat — kept out of the bell")
            return
        try:
            record_alert(code, msg, severity=severity, strategy_id=STRATEGY_ID,
                         mode="live" if m in ("LIVE", "PAPER_LIVE") else m.lower())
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
            write_audit_log(f"[BB3][NOTIFY_FAIL] {fn_name}: {e!r}")

    # ── entry ──
    def open_trade(self, *, symbol: str, token: int, side: str, leg: str, ltp: Optional[float],
                   sig_ts: int, stop: Optional[float], entry_spot: Optional[float] = None,
                   note: str = "") -> Optional[float]:
        """Buy one option on PAPER. Returns the fill price, or None when nothing was bought (each refusal alerts)."""
        if _DEGRADED and not self._allow_degraded:
            self._alert("PERSIST_DOWN", f"degraded imports {_DEGRADED} — REFUSING to trade (never trade from memory)",
                        "critical")
            return None
        if self.pos is not None:
            self._alert("DOUBLE_ENTRY", f"{symbol} refused — a position is already open (one trade at a time)", "error")
            return None
        mode = self.mode()
        if mode == "OFF":
            write_audit_log(f"[BB3][MODE_OFF] {leg} {symbol} entry ignored — strategy OFF")
            return None
        if mode != "PAPER":
            self.alert_once("live", "LIVE_REFUSED", f"mode {mode}: Beacon trades on PAPER only until its paper weeks "
                            "are done (TD-370) — nothing bought. Set it to PAPER in Settings.", "error")
            return None
        if not ltp or float(ltp) <= 0:
            self._alert("NO_QUOTE", f"{symbol}: no price for the paper fill — entry forfeited", "error")
            return None
        fill = round(float(ltp), 2)
        lots, lot_size, qty = self.qty()
        stop_px = round(float(stop), 2) if stop else None
        pid = None
        if insert_paper_trade is not None:
            try:
                pid = str(uuid.uuid4())
                insert_paper_trade(
                    paper_trade_id=pid, strategy_name=STRATEGY_ID, trade_mode="PAPER", symbol=symbol,
                    token=int(token or 0), side=side, entry_price=fill, candle_ts=int(sig_ts),
                    sl_price=float(stop_px or 0.0), tp_price=0.0, rr=0.0, lots=lots, lot_size=lot_size, qty=qty,
                    trade_direction="LONG", group_id=GROUP, trade_class=leg)
            except Exception as e:
                self._alert("ROW_FAIL", f"{symbol}: {e!r} — paper entry not stored, nothing bought", "error")
                return None
        self.pos = BeaconPosition(row_id=pid, symbol=symbol, token=int(token or 0), side=side, leg=leg, entry_px=fill,
                                  qty=qty, lots=lots, mode="PAPER", sl=stop, entry_ts=int(self.clock()),
                                  sig_ts=int(sig_ts), entry_spot=entry_spot, mark=fill, carried=False)
        self.day_stats["entries"] += 1
        write_audit_log(f"[BB3][ENTRY][PAPER] {leg} {symbol} @ {fill} stop={stop_px} qty={qty} {note}")
        self._notify("notify_trade_entry", {
            "strategy_id": STRATEGY_ID, "mode": "PAPER", "symbol": symbol, "side": side, "entry_price": fill,
            "quantity": qty, "sl": stop_px, "tp": None, "note": f"Beacon {leg} · {note}".strip()})
        return fill

    # ── exit ──
    def close_trade(self, *, reason: str, ltp: Optional[float] = None) -> Optional[float]:
        """Close the open position at ltp (else its last price). Returns the price, or None when nothing was open."""
        pos = self.pos
        if pos is None:
            return None
        px = round(float(ltp if ltp else (pos.mark or pos.entry_px)), 2)
        if close_paper_trade is not None and pos.row_id:
            try:
                close_paper_trade(paper_trade_id=pos.row_id, exit_price=px, exit_reason=reason)
            except Exception as e:
                self._alert("CLOSE_ROW_FAIL", f"{pos.symbol}: {e!r}", "error")
        self.day_stats["exits"][reason] = self.day_stats["exits"].get(reason, 0) + 1
        net = self.net_of(pos.entry_px, px, pos.qty)
        write_audit_log(f"[BB3][EXIT][{pos.mode}] {reason} {pos.leg} {pos.symbol} @ {px} net={net:,.0f}")
        fn = {"SL": "notify_sl_exit"}.get(reason, "notify_manual_exit")
        self._notify(fn, {"strategy_id": STRATEGY_ID, "mode": pos.mode, "symbol": pos.symbol, "side": pos.side,
                          "entry_price": pos.entry_px, "exit_price": px, "quantity": pos.qty,
                          "pnl": round((px - pos.entry_px) * pos.qty, 2), "exit_reason": reason,
                          "reason": EXIT_WORDS.get(reason, reason)})
        self.last_net = net
        self.pos = None
        return px

    # ── restart ──
    def _rows(self, sql, args):
        if get_conn is None:
            return []
        cur = get_conn().execute(on_book(get_conn(), sql), args)   # ── LIVE_TRADES_TABLE_20261229 ── LIVE rows are in `trades`
        return [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]

    def today_rows(self, day_start: int) -> list:
        """Today's rows (opened today), oldest first; twins left out."""
        return self._rows(
            "SELECT paper_trade_id, symbol, token, side, entry_price, exit_price, exit_reason, qty, lots, trade_mode,"
            " sl_price, candle_ts, entry_time, trade_class FROM paper_trades WHERE strategy_name=? AND candle_ts >= ?"
            " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts", (STRATEGY_ID, int(day_start)))

    def open_rows_any_day(self) -> list:
        return self._rows(
            "SELECT paper_trade_id, symbol, token, side, entry_price, qty, lots, trade_mode, sl_price, candle_ts,"
            " entry_time, trade_class FROM paper_trades WHERE strategy_name=? AND exit_price IS NULL"
            " AND paper_trade_id NOT LIKE 'SHD:%' ORDER BY candle_ts", (STRATEGY_ID,))

    def resume_row(self, r: dict, carried: bool = False) -> BeaconPosition:
        sl = float(r["sl_price"]) if r.get("sl_price") else None
        self.pos = BeaconPosition(
            row_id=r.get("paper_trade_id"), symbol=r["symbol"], token=int(r.get("token") or 0), side=r["side"],
            leg=str(r.get("trade_class") or ("call" if r["side"] == "CE" else "put")), entry_px=float(r["entry_price"]),
            qty=int(r["qty"]), lots=int(r.get("lots") or 1), mode=str(r.get("trade_mode") or "PAPER").upper(), sl=sl,
            entry_ts=int(r.get("entry_time") or r.get("candle_ts") or 0), sig_ts=int(r.get("candle_ts") or 0),
            entry_spot=None, mark=float(r["entry_price"]), carried=bool(carried))
        write_audit_log(f"[BB3][RESUME] open {self.pos.leg} {self.pos.symbol} @ {self.pos.entry_px}"
                        f"{' (from an earlier session)' if carried else ''} stop={sl}")
        return self.pos

    def mark_stale(self, r: dict, why: str) -> None:
        """An intraday row open since an earlier session (the app was closed through its exit): closed at its entry
        price as STALE, never adopted."""
        rid = r.get("paper_trade_id")
        if close_paper_trade is not None and rid:
            try:
                close_paper_trade(paper_trade_id=rid, exit_price=float(r["entry_price"]), exit_reason="STALE")
            except Exception as e:
                self._alert("STALE_FAIL", f"{rid}: {e!r}", "error")
        self._alert("STALE_ROW", f"{r.get('symbol')} ({r.get('trade_class') or 'trade'}) open since an earlier session — "
                    f"closed as STALE at its entry price; {why}", "error")

    def kill_all(self) -> int:
        n = 1 if self.close_trade(reason="KILL") is not None else 0
        write_audit_log(f"[BB3][KILL] flattened {n} position(s)")
        return n

    def kill_adapter(self) -> dict:
        """kill_switch contract: {"closed", "remaining", "detail"}."""
        n = self.kill_all()
        return {"closed": n, "remaining": 0 if self.pos is None else 1,
                "detail": [f"BB_V3 closed {n}"] + ([f"still open: {self.pos.symbol}"] if self.pos else [])}
