# backend/app/engine/ha_options/ha_trade_manager.py
"""
HA Trade Manager
================
Handles all trade lifecycle for HA_V1.

EXIT DESIGN (CRITICAL):
  TP  → checked on EVERY TICK (live price).  As soon as ltp >= tp_price the
        trade is closed immediately, regardless of candle boundary.

  SL  → checked on CANDLE CLOSE only.  Wicks that cross SL mid-candle are
        ignored; only a candle that CLOSES at or below SL triggers an exit.

  This applies identically to PAPER and LIVE modes.

  DEGRADED-READ SAFETY (2026-07-06 fd-exhaustion incident):
    An OPEN LIVE trade is ALWAYS live-managed, no matter what the config
    read resolves to this instant. Previously check_tp_on_tick /
    check_sl_on_close branched on _mode() FIRST; during a degraded config
    read _mode() resolved to the default (PAPER) and the PAPER branch never
    looked at self._live — so a live position went UNMONITORED for the
    duration of the fault. Both monitors now check self._live before
    resolving mode. Additionally _mode() itself now HOLDS the last-known
    effective mode on a degraded read (instead of adopting the default),
    which also stops the PAPER→LIVE transition-alert spam a flapping read
    produced (41 pairs on 2026-07-06).

ENTRY FILL RESOLUTION (FIX):
  HA entry runs on the WS tick thread (via _on_candle_close), and HA's whole
  exit design is "TP on every tick".  The previous _enter_live() blocked that
  thread up to 120s polling for the fill — freezing TP/SL monitoring for the
  ENTIRE HA universe while one entry waited.  It also could not tell a slow
  fill apart from a rejected order, so a dead order would time out and then
  proceed to record a phantom position and monitor it.

  NEW (Option 1 — background confirm):
    enter() places the BUY, records the trade in self._live using the LIMIT
    price as the provisional entry, sets up monitoring, and returns True
    IMMEDIATELY — the tick thread is never blocked.  A background thread then
    confirms the true fill:
      COMPLETE → patch entry_price (in-memory + DB) for accurate P&L
      DEAD     → remove the phantom from self._live, close the DB row, and call
                 the engine's on_entry_dead(symbol, side) hook to roll back
                 monitoring + signal-engine state
      timeout  → leave the provisional entry, log RECONCILE_NEEDED (120s cap)

  SL/TP are FILL-INDEPENDENT:
    SL = the signal's red-candle low (fixed).
    TP = computed from the SIGNAL entry_ltp (NOT the fill) so it never moves
         when the fill lands.  Only the recorded entry_price is patched.

EXECUTION MODES:
  LIVE  → real broker orders.
  PAPER → simulated orders via PaperTradeRecorder.
  OFF   → strategy still collects ticks/candles/EMA, but NO NEW ENTRIES.
          Exits for an already-open trade still run.

LIVE ORDER DESIGN:
  Entry  → protected limit BUY at LTP × 1.03 (3% buffer).
  TP     → NO GTT.  Tick-level monitor handles TP via limit SELL.
  SL     → NO GTT.  Candle-close monitor places a limit SELL when close <= sl.

PAPER EOD/MTM SQUARE-OFF (FIX):
  eod_squareoff() in PAPER mode previously only cleared signal-engine flags and
  returned WITHOUT closing the open paper trade in the DB. The MTM guard calls
  eod_squareoff() on a breach (and re-calls it every ~3s while day-blocked), so
  the position stayed OPEN forever while the flags were cleared on a loop. Now
  the PAPER path force-exits every open paper trade (via PaperTradeRecorder,
  the same call used by the TP/SL paths) before clearing flags — so a paper
  position is actually closed on EOD / MTM square-off.
"""

import json
import re
import time
import uuid
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Optional, Dict

from app.risk.strategy_max_loss_guard import evaluate_strategy_risk
from app.event_bus.audit_logger import write_audit_log
from app.risk import execution_modes as _xm   # ── FLEET_MODES_20260923 ──
from app.marketdata.ltp_store import LTPStore
from app.config.strategy_loader import (
    load_strategy_config,
    load_strategy_config_ex,
)
from app.db.trades_repo import insert_trade, close_trade, update_gtt
from app.trading.paper_trade_recorder import PaperTradeRecorder
from app.db.paper_trades_repo import (
    get_open_paper_trades_by_side,
)
from app.engine.ha_options.ha_signal_engine import HASignalEngine
from app.event_bus.inapp_events import record_alert
from app.utils.market_hours import FNO_CLOSE, FNO_EXPIRY_CLOSE, MARKET_OPEN, is_trading_day   # ── HA_RESTART_20261225 ──
from app.execution import broker_truth as _BT                      # ── HA_EXIT_FILL_20261217 ──
from app.execution import no_answer as _NA                         # ── NO_ANSWER_20261228 ──
from app.execution.exit_order_driver import (                      # ── HA_EXIT_FILL_20261217 ──
    drive_exit_order,
    DriveResult,
)
from app.api.telegram_api import (
    notify_trade_entry,
    notify_sl_exit,
    notify_tp_exit,
    notify_manual_exit,
)


# Background entry-fill confirmation (LIVE entries).
# Never on the critical path — monitoring is already live by the time this
# runs; it only patches the recorded entry_price or rolls back a dead order.
_ENTRY_FILL_CONFIRM_CAP_S   = 120
_ENTRY_FILL_POLL_INTERVAL_S = 2

# Terminal "dead" Kite order statuses — order never opened a position.
_DEAD_ORDER_STATUSES = {"REJECTED", "CANCELLED", "LAPSED"}

# ── EXIT_SELL_BACKOFF constants ───────────────────────────────────
# Applies to the app-driven SELL path (SL / EOD / MANUAL). After a failed
# exit sell, suppress re-entry for _EXIT_RETRY_COOLDOWN_S; after
# _EXIT_MAX_ATTEMPTS consecutive fails, HALT that side (no more sells),
# alert Telegram-critical, and require manual/reconcile intervention.
# Rationale: a naked-long exit that the broker structurally rejects (relay
# margin math / non-whitelisted IP) must NEVER spin at tick rate.
_EXIT_RETRY_COOLDOWN_S = 15
_EXIT_MAX_ATTEMPTS     = 5

# ── HA_EXIT_FILL_20261217 ── (DEF-208) an app exit SELL is driven to a settled
# outcome by the shared driver (app.execution.exit_order_driver, as Timberwolf
# and Velvet do): re-pegged toward the touch for _EXIT_CHASE_S, then cancelled
# and read back. Only what FILLED is booked; a dead sell is a failed attempt (the
# back-off above); a sell that cannot be confirmed filled or cancelled is kept on
# the trade and no second sell goes while it can still fill. Before: HA waited
# up to 60 s for a price and closed the trade at the LTP whatever the order did.
_EXIT_CHASE_S       = 25
_EXIT_REPEG_EVERY_S = 4
_EXIT_POLL_S        = 1.0
_EXIT_SETTLE_S      = 6.0

_IST = timezone(timedelta(hours=5, minutes=30))   # ── HA_RESTART_20261225 ── trading days
_DAY_END = "15:25"            # ── HA_RESTART_20261225 ── when api_server's ha_live_eod_job runs

# ──────────────────────────────────────────────────────────────────
# Live trade record
# ──────────────────────────────────────────────────────────────────

class _LiveTrade:
    __slots__ = (
        "trade_id", "symbol", "side", "qty",
        "entry_price", "sl_price", "tp_price",
        "entry_order_id", "fill_confirmed",
        "tp_gtt_id",
        "exit_fills", "exit_working",       # ── HA_EXIT_FILL_20261217 ──
        "short_since",
        # ── HA_RESTART_20261225 ── (DEF-295) a trade picked up again after a restart
        "restored", "entry_time", "tp_todo", "seen",
        # …and for every trade: an exit that was asked for is carried out until it is booked
        "exit_wanted", "wanted_at", "asked", "asked_fails", "exit_checked", "settled", "told",
    )

    def __init__(self, trade_id, symbol, side, qty,
                 entry_price, sl_price, tp_price,
                 entry_order_id=None, fill_confirmed=False,
                 tp_gtt_id=None):
        self.trade_id       = trade_id
        self.symbol         = symbol
        self.side           = side
        self.qty            = qty
        self.entry_price    = entry_price
        self.sl_price       = sl_price
        self.tp_price       = tp_price
        self.entry_order_id = entry_order_id
        self.fill_confirmed = fill_confirmed
        self.tp_gtt_id      = tp_gtt_id     # broker-side TP backstop GTT id
        # ── HA_EXIT_FILL_20261217 ── app exit sells: [(qty, avg price)] filled so
        # far (a part fill keeps the rest open), and the id of a sell that could
        # not be confirmed filled or cancelled (no second sell while it is set).
        self.exit_fills     = []
        self.exit_working   = None
        # When the broker first showed fewer of HA's lots than it holds while
        # another strategy holds (or is opening) the contract; None otherwise.
        self.short_since    = None
        # ── HA_RESTART_20261225 ── (DEF-295)
        self.restored       = False    # loaded from the trades table, not entered in this run
        self.entry_time     = time.time()    # when it was bought (epoch s)
        self.tp_todo        = False    # its target order still has to be found or placed
        self.seen           = None     # how much of it the broker showed last (None: nothing since the restart)
        # Every trade: the reason of the exit that was asked for (it stays until the
        # trade is booked: _carry_out_exits), when, whether the try now running was asked
        # for (or is the 30 s loop's own), and how many of the asked ones failed.
        self.exit_wanted    = None
        self.wanted_at      = 0.0
        self.asked          = True
        self.asked_fails    = 0
        self.exit_checked   = True     # False: a sell may be at the broker that the app has no id of
        self.settled        = set()    # exit orders already counted: never counted twice
        self.told           = set()    # what the user was already told about this trade


# ──────────────────────────────────────────────────────────────────
# Trade manager
# ──────────────────────────────────────────────────────────────────

class HATradeManager:

    # Limit-order buffer above LTP for BUY entries.
    ENTRY_LIMIT_BUFFER = 1.03   # LTP × 1.03

    def __init__(
        self,
        strategy_id: str,
        trade_mode: str,
        executor,
        signal_engine: HASignalEngine,
        config: dict,
        engine=None,            # back-reference to HAOptionsTickEngine for hooks
    ):
        self.strategy_id   = strategy_id
        self._startup_mode = trade_mode
        self.executor      = executor
        self.signal_engine = signal_engine
        self.config        = config
        self._engine       = engine    # may be set later via attach_engine()

        # Fallbacks (constructor-time values)
        self._rr_fallback       = float(config.get("risk_reward_ratio", 2.0))
        self._lot_fallback      = int(config.get("quantity", {}).get("lots", 1))
        self._lot_size_fallback = int(config.get("quantity", {}).get("lot_size", 65))

        # Live trade state — keyed by side ("CE" / "PE")
        self._live: Dict[str, _LiveTrade] = {}

        # Guard: prevents double-exit when TP fires from two rapid ticks
        # before the first exit finishes placing the sell order.
        self._tp_exit_in_progress: set = set()   # set of sides currently exiting

        # ── EXIT_SELL_BACKOFF BEGIN ───────────────────────────────
        # Per-side failure tracking for the app-driven SELL path (SL / EOD /
        # MANUAL only — TP is GTT-exclusive as of 2026-07-07). A failed live
        # exit used to return without clearing _live and with no backoff, so
        # check_*_on_* re-entered _exit_live on every subsequent tick/candle —
        # producing 1000+ rejected resells in one incident (naked-long exit
        # rejected by relay margin + non-whitelisted IP). These bound retries.
        self._exit_fail_count: Dict[str, int]   = {}   # side -> consecutive fails
        self._exit_fail_at:    Dict[str, float] = {}   # side -> last-fail epoch
        self._exit_halted:     set              = set()  # sides given up on (alerted)
        # Throttle for the tick-path TP reconcile probe (≤1/sec/side).
        self._tp_recon_probe_at: Dict[str, float] = {}
        # ── EXIT_SELL_BACKOFF END ─────────────────────────────────

        # Tracks the last EFFECTIVE mode so _mode() can fire an edge-triggered
        # notice the instant the effective mode changes (e.g. PAPER→LIVE). None
        # until the first _mode() call seeds it.
        self._last_effective_mode: Optional[str] = None

        # ── DEGRADED_HOLD BEGIN ───────────────────────────────────
        # True when the most recent _mode() call hit a degraded config read
        # (file present but unreadable this instant — e.g. fd exhaustion).
        # enter() refuses new entries while this is set: a degraded read also
        # means _rr()/_qty() would silently use DEFAULTS instead of the user's
        # tuned values, so entering under a degraded read risks a wrong-size
        # live order. Exits are unaffected (they use the SL/TP stored on the
        # trade at entry time).
        self._cfg_read_degraded: bool = False
        # ── DEGRADED_HOLD END ─────────────────────────────────────

        # ── GLOBAL_ARB_GATE BEGIN ─────────────────────────────────
        # Single global "HA is occupied" authority for the one-trade-at-a-time
        # arbitration window (applies to BOTH paper and live). "Occupied" means
        # EITHER an arbitration election is pending OR a trade is open. The
        # open-trade half is computed from real state (self._live / open paper
        # rows) so it can never desync; only the pending half is a flag, with
        # exactly two transitions (arm_pending / clear_pending).
        #
        # The window itself lives in the tick engine; the manager owns the gate
        # because it is the authority on open/closed truth (it owns self._live
        # and the exit paths). Every exit path calls clear_pending() defensively
        # so the gate releases the instant a trade closes.
        self._arb_pending: bool = False
        self._arb_lock = threading.Lock()
        # ── GLOBAL_ARB_GATE END ───────────────────────────────────

        # ── HA_EXIT_FILL_20261217 ── an exit sell left working is settled from the
        # exit call (candle-close thread) and from the GTT reconcile loop: one at a
        # time, so it is never booked twice.
        self._exit_settle_lock = threading.Lock()

        # ── HA_RESTART_20261225 ── (DEF-295) after a restart the open LIVE trade is
        # taken from the trades table (restore_live). _run_id marks the exit orders of
        # this run (broker_truth.send_exit_once); _known_live are the trades this run
        # entered or loaded already, never loaded twice; _unmanaged are open rows that
        # cannot be watched, told once.
        self._run_id = uuid.uuid4().hex[:8]
        self._known_live: set = set()
        self._unmanaged: Dict[str, str] = {}       # trade_id -> side
        self._expired: Dict[str, dict] = {}        # …those whose contract has expired: the row
        self._expired_tries, self._expired_at = 0, 0.0
        self._restore_failed: Optional[bool] = None    # None = not read yet
        self._restore_lock = threading.Lock()
        self._resume_lock = threading.Lock()
        self._side_locks = {"CE": threading.Lock(), "PE": threading.Lock()}
        self.restore_live()

    def attach_engine(self, engine):
        """Wire the tick engine back-reference (for on_entry_dead rollback)."""
        self._engine = engine

    # ── GLOBAL_ARB_GATE BEGIN ─────────────────────────────────────
    # Public gate API used by the tick engine's arbitration window.

    def _has_open_trade(self) -> bool:
        """True if ANY HA position is currently open (live OR paper). Computed
        from real state so it can never drift from a stale flag."""
        if self._live:
            return True
        # ── HA_RESTART_20261225 ── (DEF-295) the open trades could not be read yet: one
        # may be open, so nothing new is opened until they were.
        if self._restore_failed:
            return True
        try:
            for side in ("CE", "PE"):
                if get_open_paper_trades_by_side(
                    strategy_name=self.strategy_id, side=side,
                ):
                    return True
        except Exception as e:
            # Fail SAFE: if we can't tell, treat as occupied so we never open a
            # second concurrent trade. A transient False-positive only delays an
            # entry; a False-negative would breach the one-trade invariant.
            write_audit_log(f"[HA][ARB][OPEN_CHECK_ERR] {e} — assuming occupied")
            return True
        return False

    def ha_is_occupied(self) -> bool:
        """The global gate. Occupied = an election is pending OR a trade is
        open. The tick engine checks this before arming a new window and before
        entering an elected winner."""
        with self._arb_lock:
            if self._arb_pending:
                return True
        return self._has_open_trade()

    def arm_pending(self) -> bool:
        """Mark the gate occupied because an arbitration window has been armed.
        Returns True if newly armed, False if already occupied (caller must NOT
        arm a second window). Atomic under the lock."""
        with self._arb_lock:
            if self._arb_pending:
                return False
            # Also refuse if a trade is already open (belt-and-suspenders; the
            # caller checks ha_is_occupied first, but state can change between).
            if self._has_open_trade():
                return False
            self._arb_pending = True
            return True

    def clear_pending(self) -> None:
        """Release the pending half of the gate. Called by the tick engine after
        an election resolves (win or cancel), and defensively by every exit path
        so the gate can never stay stuck occupied after a trade closes. Idempotent."""
        with self._arb_lock:
            self._arb_pending = False
    # ── GLOBAL_ARB_GATE END ───────────────────────────────────────

    # ── Live config readers ───────────────────────────────────────

    def _mode(self) -> str:
        """
        Returns the current EFFECTIVE trade mode from live config, honoring a
        runtime switch (Decision: honor immediately). Valid values: "LIVE",
        "PAPER", "OFF".

        Unlike BB (which pins PAPER-until-restart), HA honors a mid-session
        PAPER→LIVE switch: the next entry goes live. _enter_live fails SAFE if
        the executor / trade session isn't ready (refuse + DEAD_ENTRY alert), so
        honoring the switch can never crash or silently paper-fill a live entry.

        An edge-triggered notice (log + in-app alert) fires the instant the
        effective mode CHANGES, so the switch is never silent. This method is
        called on every tick/candle, so the notice is gated on a real change to
        avoid spam.

        ── DEGRADED_HOLD ──
        A DEGRADED config read (file present but unreadable this instant — fd
        exhaustion, transient I/O) previously returned the loader's in-memory
        DEFAULT, whose execution mode is PAPER. With HA configured LIVE, every
        degraded/clean read pair produced a spurious PAPER→LIVE "transition"
        (41 alert-pairs on 2026-07-06) — and worse, mis-routed tick/candle
        processing down the paper path while a live position was open.

        NOW: on a degraded read we HOLD the last-known effective mode (or the
        startup mode if none was ever observed), fire NO transition notice, and
        set self._cfg_read_degraded so enter() refuses new entries this cycle.
        A degraded read is an I/O fault, not a user decision — it must never
        masquerade as a mode switch.
        """
        # ── DEGRADED_HOLD BEGIN ───────────────────────────────────
        cfg, degraded = load_strategy_config_ex(self.strategy_id)
        self._cfg_read_degraded = degraded

        if degraded:
            held = self._last_effective_mode or self._startup_mode
            # Loud in the audit log (the loader already logged READ_DEGRADED
            # with the underlying error), but NO transition alert — nothing
            # actually changed.
            write_audit_log(
                f"[HA][TRADE_MODE][DEGRADED_HOLD] config unreadable this call — "
                f"holding effective mode {held}; new entries refused this cycle."
            )
            return held

        m = _xm.normalize(cfg.get("trade_execution_mode", self._startup_mode),
                          default=self._startup_mode)          # ── FLEET_MODES_20260923 ──
        m = "LIVE" if m == "PAPER_LIVE" else m                # twin booked by trades_repo
        if m not in ("LIVE", "PAPER", "OFF"):
            m = self._startup_mode
        # ── DEGRADED_HOLD END ─────────────────────────────────────

        self._note_mode_transition(m)
        return m

    def _note_mode_transition(self, effective_mode: str) -> None:
        """
        Edge-triggered: fire a log + in-app alert ONLY when the effective mode
        actually changes. Seeds silently on the first observation so startup
        doesn't fire a spurious transition. Never raises.

        NOTE (DEGRADED_HOLD): this is only ever called from _mode() on a CLEAN
        config read — a degraded read holds the previous mode and never reaches
        here, so a flapping read can no longer fire transition alerts.
        """
        prev = self._last_effective_mode
        if prev == effective_mode:
            return

        # First observation — seed without alerting.
        if prev is None:
            self._last_effective_mode = effective_mode
            return

        self._last_effective_mode = effective_mode

        try:
            write_audit_log(
                f"[HA][TRADE_MODE] Effective mode changed {prev} → {effective_mode} "
                f"(startup={self._startup_mode}) — takes effect on the next entry/exit"
            )
        except Exception:
            pass

        # A PAPER→LIVE switch is the safety-critical one: prompt the user to
        # verify the trade session is authenticated, since the next entry will
        # attempt a real broker order (and will fail SAFE with a DEAD_ENTRY
        # alert if the session isn't ready).
        try:
            if effective_mode == "LIVE":
                record_alert(
                    code="RECONCILE_NEEDED",
                    message=(
                        f"HA_V1 switched to LIVE mid-session — the next entry will "
                        f"place a REAL broker order. Verify the trade session is "
                        f"connected. (If it isn't, the entry is refused safely with "
                        f"an alert; no silent paper fill.)"
                    ),
                    severity="warning",
                    strategy_id=self.strategy_id,
                    mode="live",
                )
            else:
                record_alert(
                    code="RECONCILE_NEEDED",
                    message=f"HA_V1 effective mode is now {effective_mode}.",
                    severity="info",
                    strategy_id=self.strategy_id,
                    mode=effective_mode.lower(),
                )
        except Exception:
            pass

    def is_off(self) -> bool:
        """True when the strategy is in OFF mode — new entries suppressed."""
        return self._mode() == "OFF"

    def _rr(self) -> float:
        try:
            return float(
                load_strategy_config(self.strategy_id).get(
                    "risk_reward_ratio", self._rr_fallback
                ) or self._rr_fallback
            )
        except Exception:
            return self._rr_fallback

    def _qty(self) -> int:
        try:
            cfg = load_strategy_config(self.strategy_id)
            lots = int(cfg.get("quantity", {}).get("lots", self._lot_fallback) or self._lot_fallback)
            size = int(cfg.get("quantity", {}).get("lot_size", self._lot_size_fallback) or self._lot_size_fallback)
            return lots * size
        except Exception:
            return self._lot_fallback * self._lot_size_fallback

    def _apply_target_override(self, entry_price: float, rr_tp: float) -> float:
        """
        Returns the effective TP price.
        If target_override.enabled and points > 0, returns entry_price + points;
        otherwise returns the R:R computed value unchanged.
        """
        try:
            override = load_strategy_config(self.strategy_id).get(
                "target_override", {}
            )
            if override.get("enabled") and float(override.get("points", 0)) > 0:
                fixed_tp = entry_price + float(override["points"])
                write_audit_log(
                    f"[HA] target_override active: "
                    f"fixed_tp={fixed_tp:.2f} "
                    f"(entry={entry_price:.2f} + {override['points']} pts)"
                )
                return fixed_tp
        except Exception:
            pass
        return rr_tp

    # ── ENTRY ─────────────────────────────────────────────────────

    def enter(self, symbol: str, side: str, entry_ltp: float, sl_price: float) -> bool:
        """
        Place entry order.  Returns True once the order is PLACED and the trade
        is registered for monitoring (Option 1 — the true fill is confirmed in
        the background; True no longer means "filled", it means "placed and
        being monitored").

        TP calculation (FILL-INDEPENDENT — uses the SIGNAL entry_ltp):
          1. Fixed target override (target_override.enabled = True)
             TP = entry_ltp + override.points
          2. R:R ratio (default)
             TP = entry_ltp + (entry_ltp - sl_price) × RR
        """
        mode = self._mode()

        # ── DEGRADED_HOLD BEGIN ── entry refusal on a degraded config read ──
        # If the config could not be read cleanly this instant, _rr()/_qty()/
        # _apply_target_override below would silently use the DEFAULT config
        # (e.g. lots=1) instead of the user's tuned values — a live order at
        # the wrong size. Refuse the entry outright; the signal is consumed
        # (matching every other entry-refusal path) and the fault is loud.
        if self._cfg_read_degraded:
            write_audit_log(
                f"[HA][ENTRY_REFUSED_DEGRADED] {symbol} side={side} — config "
                f"read degraded this cycle; entry refused (params would fall "
                f"back to defaults). Fix the machine's I/O/fd issue."
            )
            record_alert(
                code="RECONCILE_NEEDED",
                message=(
                    f"{symbol} ({side}): HA_V1 entry refused — strategy config "
                    f"could not be read cleanly (I/O fault). No order placed."
                ),
                severity="warning",
                strategy_id=self.strategy_id,
                symbol=symbol,
                mode=mode.lower(),
            )
            return False
        # ── DEGRADED_HOLD END ─────────────────────────────────────

        if mode == "OFF":
            write_audit_log(
                f"[HA][OFF][ENTRY_SUPPRESSED] {symbol} side={side} "
                f"— strategy is OFF, no entry taken"
            )
            return False

        rr   = self._rr()
        qty  = self._qty()

        risk_block = evaluate_strategy_risk(self.strategy_id)
        if risk_block:
            write_audit_log(
                f"[HA][RISK_BLOCK] {symbol} side={side} reason={risk_block}"
            )
            return False

        risk = entry_ltp - sl_price
        if risk <= 0:
            write_audit_log(
                f"[HA][ENTRY_ABORT] {symbol} invalid risk "
                f"entry={entry_ltp:.2f} sl={sl_price:.2f}"
            )
            return False

        # TP from SIGNAL entry (fill-independent), then optional override.
        rr_tp    = entry_ltp + risk * rr
        tp_price = self._apply_target_override(entry_ltp, rr_tp)

        write_audit_log(
            f"[HA][ENTRY] {symbol} side={side} mode={mode} "
            f"entry={entry_ltp:.2f} sl={sl_price:.2f} tp={tp_price:.2f} "
            f"rr={rr} qty={qty}"
        )

        if mode == "PAPER":
            return self._enter_paper(symbol, side, entry_ltp, sl_price, tp_price)
        else:
            return self._enter_live(symbol, side, entry_ltp, sl_price, tp_price, qty)

    # ── PAPER ENTRY ───────────────────────────────────────────────

    def _enter_paper(
        self, symbol: str, side: str,
        entry_ltp: float, sl_price: float, tp_price: float,
    ) -> bool:
        paper_id = PaperTradeRecorder.record_entry(
            strategy_id=self.strategy_id,
            symbol=symbol,
            token=0,
            entry_price=entry_ltp,
            sl_price=sl_price,
            tp_price=tp_price,
            candle_ts=int(datetime.now().timestamp()),
        )
        if not paper_id:
            write_audit_log(
                f"[HA][PAPER][BLOCKED] {symbol} already has open {side} trade"
            )
            return False
        write_audit_log(f"[HA][PAPER][OK] {symbol} id={paper_id}")
        return True

    # ── LIVE ENTRY (Option 1 — non-blocking) ──────────────────────

    def _enter_live(
        self, symbol: str, side: str,
        entry_ltp: float, sl_price: float, tp_price: float, qty: int,
    ) -> bool:
        if side in self._live:
            write_audit_log(f"[HA][LIVE][SKIP] {side} already has open trade")
            return False

        # ── HA_RESTART_20261225 ── (DEF-295) an open row on this side that cannot be
        # watched (restore_live): the trades table takes one open row a side, so a new
        # trade would have none and be lost at the next restart.
        if side in self._unmanaged.values():
            self.restore_live()                    # it may have been closed since
        if side in self._live:
            return False
        if side in self._unmanaged.values():
            write_audit_log(f"[HA][LIVE][SKIP] {symbol} side={side} — an older open trade on this side is unsolved")
            if not self._said_today("refused " + " ".join(t for t, x in self._unmanaged.items() if x == side)):
                record_alert(
                    code="DEAD_ENTRY",
                    message=(f"{symbol} ({side}): Harbor did not buy. An older {side} trade is still open in "
                             f"the app and is not settled yet, and a second one could not be recorded. No "
                             f"order was placed. The same goes for every {side} signal until then; this is "
                             f"said once a day."),
                    severity="error", strategy_id=self.strategy_id, symbol=symbol, mode="live",
                )
            return False

        # ── Guard: no executor → fail-safe (clean alert, no crash) ──────
        # The trade manager can resolve to LIVE at runtime even if the engine
        # was started before a trade session existed. Rather than crash with
        # 'NoneType has no attribute broker_manager', refuse the entry cleanly
        # and alert so the user knows the broker/trade session isn't wired.
        # ── HA_LIVE_ORDERS_20261217 ── only "no executor" is checked here: the
        # facade every strategy gets has no broker_manager (that check refused
        # every LIVE buy); a session that isn't ready is refused by the executor.
        if self.executor is None:
            write_audit_log(
                f"[HA][LIVE][NO_EXECUTOR] {symbol} side={side} — executor/trade "
                f"session not ready; live entry refused (fail-safe)."
            )
            record_alert(
                code="DEAD_ENTRY",
                message=(
                    f"{symbol} ({side}): live entry refused — broker/trade session "
                    f"not ready. Reconnect the trade session (Connections) and retry. "
                    f"No order was placed."
                ),
                severity="error",
                strategy_id=self.strategy_id,
                symbol=symbol,
                mode="live",
            )
            return False

        # ── HA_LIVE_ORDERS_20261217 ── the open-order guard (OPEN_GUARD_20261217, CL-27):
        # HA asks the account-wide rule itself before it buys. Its signal, SL and TP
        # belong to the contract that signalled, so a contract another strategy on
        # this account is short (or is opening short) is not bought, and no other
        # strike is taken instead; nor is anything bought while the holdings cannot be
        # read. An in-app alert either way, and a page only for unreadable holdings
        # (the trade is lost), as Timberwolf's skipped signal. A free contract is
        # claimed, so the other strategies see HA's buy before its row shows.
        # place_buy's own check (the facade's) stays the backstop.
        try:
            from app.execution import broker_truth as _og_bt
            _og = _og_bt.open_claim(symbol, self.strategy_id, "BUY", qty)
        except Exception as e:                      # never open blind
            _og_bt, _og = None, f"the open-order check is unavailable ({type(e).__name__}: {e})"
        if _og:
            write_audit_log(f"[HA][LIVE][OPEN_GUARD] {symbol} side={side} — not bought: {_og}")
            if _og_bt is not None:
                _og_bt.open_refused(self.strategy_id, "BUY", symbol, _og, where="signal skipped", final=True)
            else:
                record_alert(
                    code="DEAD_ENTRY",
                    message=f"{symbol} ({side}): live entry refused — {_og}. No order was placed.",
                    severity="error",
                    strategy_id=self.strategy_id,
                    symbol=symbol,
                    mode="live",
                )
            return False

        # Place protected limit BUY (3% above LTP)
        limit_price = round(round(entry_ltp * self.ENTRY_LIMIT_BUFFER / 0.05) * 0.05, 2)

        write_audit_log(
            f"[HA][LIVE][BUY] {symbol} ltp={entry_ltp:.2f} limit={limit_price:.2f}"
        )

        try:
            # ── HA_LIVE_ORDERS_20261217 ── the facade's public place_buy, the call
            # every strategy makes (its open-order check is the backstop), with HA's
            # own limit; the executor sends it LIMIT, NRML, on NFO, tagged (ORDER_ONCE).
            res = self.executor.place_buy(symbol=symbol, token=0, qty=qty, price=limit_price)
            order_id = res[0] if isinstance(res, (tuple, list)) else res
        except Exception as e:
            write_audit_log(f"[HA][LIVE][BUY_FAIL] {symbol} ERR={repr(e)}")
            if _NA.unknown(e):          # ── NO_ANSWER_20261228 ── (DEF-369) nobody knows whether it was placed: its alert has said so
                return False
            record_alert(
                code="DEAD_ENTRY",
                message=f"{symbol} ({side}): buy order placement failed ({e}). No position opened.",
                severity="error",
                strategy_id=self.strategy_id,
                symbol=symbol,
                mode="live",
            )
            return False

        # ── Record trade IMMEDIATELY with provisional (limit) entry ──
        # SL/TP are fill-independent (SL=red low, TP from signal entry), so
        # monitoring is correct from this instant. The background thread will
        # patch entry_price to the true fill for P&L accuracy.
        trade_id = str(uuid.uuid4())
        self._known_live.add(trade_id)     # ── HA_RESTART_20261225 ── before its row exists
        try:
            insert_trade(
                trade_id=trade_id,
                strategy_id=self.strategy_id,
                slot=side,
                symbol=symbol,
                token=0,
                entry_price=limit_price,
                qty=qty,
                buy_order_id=order_id,
                sl_price=sl_price,
                tp_price=tp_price,
                tp_mode="GTT",
            )
        except Exception as e:
            write_audit_log(f"[HA][LIVE][DB_FAIL] {e}")

        self._live[side] = _LiveTrade(
            trade_id=trade_id,
            symbol=symbol,
            side=side,
            qty=qty,
            entry_price=limit_price,     # provisional
            sl_price=sl_price,
            tp_price=tp_price,
            entry_order_id=order_id,
            fill_confirmed=False,
        )

        write_audit_log(
            f"[HA][LIVE][ENTRY_PROVISIONAL] {symbol} side={side} "
            f"entry≈{limit_price:.2f} (limit; fill pending) "
            f"sl={sl_price:.2f} tp={tp_price:.2f} — monitoring live"
        )

        try:
            notify_trade_entry({
                "strategy_id": self.strategy_id,
                "mode": "live",
                "symbol": symbol,
                "side": side,
                "entry_price": limit_price,
                "quantity": qty,
                "sl": sl_price,
                "tp": tp_price,
            })
        except Exception as e:
            write_audit_log(f"[HA][TELEGRAM][ENTRY_FAIL] {e}")

        # ── Confirm fill in the background (never blocks the tick thread) ──
        self._spawn_fill_confirm(side, trade_id, order_id, symbol)

        return True

    # ── BACKGROUND FILL CONFIRMATION ──────────────────────────────

    def _spawn_fill_confirm(self, side, trade_id, order_id, symbol):
        threading.Thread(
            target=self._confirm_fill_worker,
            args=(side, trade_id, order_id, symbol),
            daemon=True,
            name=f"ha-fill-{side}-{trade_id[:8]}",
        ).start()

    def _confirm_fill_worker(self, side, trade_id, order_id, symbol):
        """
        Poll the order book for the true fill (≤120s).

        COMPLETE → patch entry_price (in-memory + DB) for accurate P&L.
        DEAD     → remove the phantom from self._live, close the DB row, and
                   roll back engine monitoring + signal state via on_entry_dead.
        timeout  → leave the provisional entry; log RECONCILE_NEEDED.

        Uses get_order_fill if available (distinguishes DEAD from pending);
        falls back to get_last_avg_price if the executor lacks it.
        """
        start = time.time()

        while time.time() - start < _ENTRY_FILL_CONFIRM_CAP_S:
            status = None
            avg    = 0.0
            try:
                if hasattr(self.executor, "get_order_fill"):
                    info   = self.executor.get_order_fill(order_id)
                    status = (info.get("status") or "").upper()
                    avg    = info.get("avg_price") or 0.0
                else:
                    avg = self.executor.get_last_avg_price(order_id) or 0.0
            except Exception as e:
                write_audit_log(f"[HA][FILL_POLL_ERR] {symbol} order_id={order_id} ERR={e}")
                time.sleep(_ENTRY_FILL_POLL_INTERVAL_S)
                continue

            if status == "COMPLETE" or (status is None and avg > 0):
                if avg > 0:
                    self._apply_confirmed_fill(side, trade_id, symbol, float(avg))
                    return
                # COMPLETE but price not yet populated — wait one more cycle.

            elif status in _DEAD_ORDER_STATUSES:
                # ── HA_RESTART_20261225 ── (DEF-295) what a buy that ended had bought is
                # held: kept, not dropped (an exit cancels the rest of a working buy).
                trade = self._live.get(side)
                if trade is not None and trade.trade_id == trade_id and int(info.get("filled_qty") or 0) > 0:
                    self._entry_dead_or_part(side, trade, status, info)
                    if avg > 0:
                        self._apply_confirmed_fill(side, trade_id, symbol, float(avg))
                    return
                self._handle_dead_entry(side, trade_id, symbol, status)
                return

            time.sleep(_ENTRY_FILL_POLL_INTERVAL_S)

        write_audit_log(
            f"[HA][FILL_TIMEOUT][RECONCILE_NEEDED] {symbol} side={side} "
            f"order_id={order_id} — true fill not confirmed in "
            f"{_ENTRY_FILL_CONFIRM_CAP_S}s; recorded entry remains the limit estimate."
        )
        record_alert(
            code="FILL_TIMEOUT",
            message=f"{symbol} ({side}): fill not confirmed in {_ENTRY_FILL_CONFIRM_CAP_S}s; recorded entry is the limit estimate and will be corrected on reconcile.",
            severity="info",
            strategy_id=self.strategy_id,
            symbol=symbol,
            mode="live",
        )

    def _apply_confirmed_fill(self, side, trade_id, symbol, fill_price: float):
        """Patch entry_price to the true fill — only if still the active trade."""
        trade = self._live.get(side)
        if trade is None or trade.trade_id != trade_id:
            write_audit_log(
                f"[HA][FILL_STALE] {symbol} side={side} trade_id={trade_id} "
                f"fill={fill_price:.2f} — trade no longer active, skipping"
            )
            return

        trade.entry_price    = fill_price
        trade.fill_confirmed = True

        # ── ENTRY CORRECTION (limit → true fill) ──────────────────────
        # Allowed by migration 009 ONLY while state='BUY_PLACED'. This MUST run
        # BEFORE the GTT link below flips the row to PROTECTED (which re-locks
        # entry_price). If this UPDATE fails, DO NOT place a TP GTT — the row is
        # not in a known-good state and the position may already be exiting.
        entry_patched = False
        try:
            from app.db.sqlite import get_conn
            conn = get_conn()
            cur = conn.execute(
                "UPDATE trades SET entry_price = ? "
                "WHERE trade_id = ? AND exit_time IS NULL AND state = 'BUY_PLACED'",
                (fill_price, trade_id),
            )
            conn.commit()
            entry_patched = (cur.rowcount > 0)
        except Exception as e:
            write_audit_log(f"[HA][FILL_DB_UPDATE_FAIL] {symbol} trade_id={trade_id} ERR={e}")

        write_audit_log(
            f"[HA][LIVE][FILL_CONFIRMED] {symbol} side={side} "
            f"entry updated → {fill_price:.2f}"
        )

        # ── HA_TP_GTT BEGIN ── broker-side TP backstop ───────────────
        # Place a TP-ONLY GTT so the broker exits at TP even if the app goes
        # blind (lost tick sub / crash / kill) — the exact failure that left a
        # position naked past TP. TP-only (not OCO) because HA's SL is candle-
        # close-evaluated and a broker SL-GTT would fire on intra-candle wicks.
        # Best-effort: a GTT failure alerts but does NOT break fill-confirm; the
        # app-side tick monitor still guards TP (degrades to prior behaviour, not
        # worse). Linked via update_gtt(), which also flips state → PROTECTED and
        # thereby RE-LOCKS entry_price (must run AFTER the entry correction above).
        # ── HA_RESTART_20261225 ── (DEF-295) after a restart the target order may be at
        # the broker already: _restore_tp looks first (called by resume_restored). And a
        # trade that is being closed needs none.
        if trade.restored or trade.exit_wanted:
            return
        if entry_patched:
            try:
                fresh_ltp = LTPStore.get(symbol) or fill_price
                gtt_id = self.executor.place_gtt_tp_only_long(
                    symbol=symbol,
                    qty=trade.qty,
                    tp_price=trade.tp_price,
                    last_price=fresh_ltp,
                )
                trade.tp_gtt_id = str(gtt_id)
                try:
                    update_gtt(trade_id=trade_id, gtt_id=str(gtt_id))
                except Exception as e:
                    write_audit_log(f"[HA][TP_GTT_LINK_FAIL] {symbol} gtt={gtt_id} ERR={e}")
                write_audit_log(
                    f"[HA][LIVE][TP_GTT_PLACED] {symbol} side={side} "
                    f"tp={trade.tp_price:.2f} gtt_id={gtt_id} — broker backstop armed"
                )
                if self._live.get(side) is not trade:    # ── HA_RESTART_20261225 ── closed meanwhile
                    self._end_tp(trade)
            except Exception as e:
                write_audit_log(
                    f"[HA][LIVE][TP_GTT_FAIL] {symbol} side={side} tp={trade.tp_price:.2f} "
                    f"ERR={e} — app-side tick monitor still guards TP (no broker backstop)"
                )
                record_alert(
                    code="RECONCILE_NEEDED",
                    message=(
                        f"{symbol} ({side}): TP backstop GTT could not be placed "
                        f"({e}). App-side TP monitoring is active, but there is no "
                        f"broker-side exit if the app goes offline. Consider a manual "
                        f"GTT or watch the position."
                    ),
                    severity="warning",
                    strategy_id=self.strategy_id,
                    symbol=symbol,
                    mode="live",
                )
        # ── HA_TP_GTT END ──

    def _handle_dead_entry(self, side, trade_id, symbol, status):
        """
        Entry order never opened a position. Remove the phantom from in-memory
        state, close the DB row, and roll back engine monitoring + signal state.
        No-op if the trade is no longer the active one.
        """
        trade = self._live.get(side)
        if trade is None or trade.trade_id != trade_id:
            write_audit_log(
                f"[HA][DEAD_ENTRY_STALE] {symbol} side={side} trade_id={trade_id} "
                f"status={status} — trade no longer active"
            )
            return

        write_audit_log(
            f"[HA][DEAD_ENTRY] {symbol} side={side} trade_id={trade_id} "
            f"status={status} — removing phantom, rolling back monitoring"
        )

        # Remove in-memory trade (stops TP/SL checks immediately).
        self._live.pop(side, None)

        # Close the DB row as a no-fill abort.
        try:
            close_trade(
                trade_id=trade_id,
                exit_price=None,
                exit_order_id=None,
                exit_reason="ENTRY_REJECTED",
            )
        except Exception as e:
            write_audit_log(f"[HA][DEAD_ENTRY][DB_CLOSE_FAIL] {symbol} trade_id={trade_id} ERR={e}")

        # Roll back signal-engine state directly.
        try:
            self.signal_engine.notify_exit(side)
        except Exception:
            pass

        # ── GLOBAL_ARB_GATE BEGIN ── release pending half: a dead elected entry
        # must not leave the gate stuck occupied.
        self.clear_pending()
        # ── GLOBAL_ARB_GATE END ──

        # Roll back engine monitoring (remove from _active_trade_symbols).
        if self._engine is not None:
            try:
                self._engine.on_entry_dead(symbol, side)
            except Exception as e:
                write_audit_log(f"[HA][DEAD_ENTRY][ENGINE_HOOK_FAIL] {symbol} ERR={e}")

        # Alert.
        record_alert(
            code="DEAD_ENTRY",
            message=f"{symbol} ({side}): buy order {status.lower()} — phantom removed, monitoring rolled back. No position opened.",
            severity="error",
            strategy_id=self.strategy_id,
            symbol=symbol,
            mode="live",
        )
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({
                "message": (
                    f"HA_V1 entry order {status} for {symbol} ({side})\n"
                    f"trade_id={trade_id} — no position opened.\n"
                    f"Phantom removed, monitoring rolled back."
                ),
                "severity": "warning",
            })
        except Exception:
            pass


    # ══════════════════════════════════════════════════════════════
    # TP-GTT FILL RECONCILIATION
    # Detect a broker TP-only GTT that fired while the app was blind
    # (lost ticks / crashed / restarted) and close the DB row as GTT_TP.
    # DB-driven so it works even after a restart (in-memory _live is empty).
    # ══════════════════════════════════════════════════════════════

    def reconcile_gtt_exits(self):
        """
        For every OPEN live HA trade in the DB, check whether its TP-only GTT has
        fired at the broker. If the GTT is triggered/gone AND the broker position
        is flat, close the DB row as GTT_TP with a resolved exit price, and — if
        the app is still running and holds the trade in memory — clean up _live,
        release the arbitration gate, and notify.

        Called from the tick engine's 30s subscription-retry loop (no new thread).
        Only meaningful in LIVE; paper trades have no broker GTT. Every broker
        read is guarded so a transient failure can NEVER close a trade.
        """
        # ── HA_RESTART_20261225 ── (DEF-295) an open LIVE trade is live-managed in every
        # mode: load it if a restart left it out, finish what the restart cut short, and
        # carry out an exit that was asked for and is not done. (Only here, in the 30 s
        # loop: a price tick or an exit that looks for a fired target order must not
        # start another exit.)
        self.restore_live()
        self.resume_restored()
        self._reconcile_gtt_rows()
        self._settle_expired()
        self._carry_out_exits()

    def _reconcile_gtt_rows(self):
        # Only live mode has broker GTTs to reconcile.
        if self._mode() not in ("LIVE", "OFF") and not self._live:   # ── HA_RESTART_20261225 ──
            return

        self.settle_working_exits()     # ── HA_EXIT_FILL_20261217 ── (DEF-208)

        try:
            from app.db.trades_repo import get_open_trades_for_strategy
            open_rows = get_open_trades_for_strategy(self.strategy_id)
        except Exception as e:
            write_audit_log(f"[HA][GTT_RECON][DB_ERR] {e}")
            return

        if not open_rows:
            return

        # ── GTT_FETCH_STRICT BEGIN ── Fetch broker GTT list ONCE, STRICTLY.
        # get_gtts() returns [] on failure — indistinguishable from "no GTTs
        # at broker", which under this reconcile makes every linked GTT look
        # "gone". get_gtts_or_none() returns None unless the read truly
        # succeeded; None → never close this cycle. hasattr fallback keeps
        # this edit safe even if the executor edit hasn't landed yet.
        try:
            if hasattr(self.executor, "get_gtts_or_none"):
                gtts = self.executor.get_gtts_or_none()
            else:
                gtts = self.executor.get_gtts()
        except Exception as e:
            write_audit_log(f"[HA][GTT_RECON][GTT_FETCH_FAIL] {e} — no close this cycle")
            return
        if gtts is None:
            write_audit_log(
                "[HA][GTT_RECON][GTT_FETCH_NONE] broker GTT list unavailable — "
                "no close this cycle"
            )
            return
        # ── GTT_FETCH_STRICT END ──

        # Fetch positions ONCE for flat-confirmation. Failure → skip closes.
        try:
            from app.execution import broker_truth as _bt_all   # STRICT_READS_ALL_20261115
            positions = _bt_all.positions_strict(self.executor, in_session_only=True)
        except Exception as e:
            write_audit_log(f"[HA][GTT_RECON][POS_FETCH_FAIL] {e} — no close this cycle")
            return
        for t in list(self._live.values()):      # ── HA_RESTART_20261225 ── the broker shows its lots
            if t.restored:
                self._own_lots(t, positions)

        for row in open_rows:
            try:
                self._reconcile_one_gtt(row, gtts, positions)
            except Exception as e:
                write_audit_log(
                    f"[HA][GTT_RECON][ROW_ERR] trade_id={row.get('trade_id')} ERR={e}"
                )

    def _reconcile_one_gtt(self, row, gtts, positions):
        trade_id = row.get("trade_id")
        symbol   = row.get("symbol")
        gtt_id   = row.get("sl_order_id")   # HA links the TP GTT here via update_gtt
        tp_price = row.get("tp_price")

        # No GTT recorded → not a GTT-protected trade (or GTT placement failed at
        # entry). Leave it to the app-side monitor / EOD; nothing to reconcile.
        if not gtt_id:
            return

        # Is the GTT still ACTIVE at the broker? If so, the trade is genuinely
        # open — do nothing.
        g = next((x for x in gtts if str(x.get("id")) == str(gtt_id)), None)
        if g is not None and g.get("status") == "active":
            return

        # ── HA_RESTART_20261225 ── (DEF-295) a trade from before the restart.
        _t = next((t for t in list(self._live.values()) if t.trade_id == trade_id), None)
        _back = _t is not None and _t.restored
        if _back and (_t.exit_working or not _t.exit_checked):
            return          # an app sell comes first: it decides price and reason
        if _t is not None and not _t.exit_checked and _t.side not in self._exit_halted:
            return          # an app sell comes first: it decides price and reason
        if (g is None or str(g.get("status") or "").lower() != "triggered") and trade_id in self._unmanaged:
            return          # expired contract, no fired target order: nothing says how it ended

        # GTT is triggered OR gone from the list → it may have fired. CONFIRM the
        # position is actually flat before closing (BB safety rule 2).
        qty_open = sum(
            abs(p.get("quantity", 0))
            for p in positions
            if p.get("tradingsymbol") == symbol and p.get("quantity", 0) != 0
        )
        own_flat = False
        if qty_open > 0 and g is not None and str(g.get("status") or "").lower() == "triggered":
            # ── HA_EXIT_FILL_20261217 ── (DEF-209) the broker nets every strategy on
            # this account: when another strategy holds the contract too, HA's own
            # flat is "nothing beyond the others' lots". Only with positive proof
            # the GTT fired (status triggered, not merely gone from the list).
            _others = self._others_lots(symbol)
            if _others:
                _net_q = sum(int(p.get("quantity") or 0) for p in positions
                             if p.get("tradingsymbol") == symbol)
                # The GTT's own order decides when the GTT names it: the ledger also
                # counts another strategy's entry still in flight (OPEN_GUARD's
                # claim), which the broker does not show yet. Without a named order
                # (or not in today's book), the ledger rule.
                _st = self._gtt_order_status(symbol, g)
                own_flat = (_st == "COMPLETE") if _st else (_net_q - _others) <= 0
                if own_flat:
                    write_audit_log(
                        f"[HA][GTT_RECON][OWN_FLAT] {symbol} gtt={gtt_id} net={_net_q} "
                        f"other strategies {_others:+d} ({self._holders_txt(symbol)})"
                        + (f", its order {_st}" if _st else "")
                        + " — HA_V1's own lots are gone: booking its GTT exit"
                    )
                elif _st:
                    write_audit_log(
                        f"[HA][GTT_RECON][GTT_ORDER_NOT_DONE] {symbol} gtt={gtt_id} its order "
                        f"is {_st} — HA_V1's lot may still be at the broker"
                    )
        if qty_open > 0 and not own_flat:
            # GTT gone but position still open — NOT a completed TP fill. Could be
            # a mid-cancel or a broker lag. Do not close.
            write_audit_log(
                f"[HA][GTT_RECON][POS_STILL_OPEN] {symbol} gtt={gtt_id} "
                f"qty_open={qty_open} — not closing"
            )
            return

        # ── HA_RESTART_20261225 ── (DEF-295) right after a restart one flat answer is no
        # proof, and a target order that is merely gone did not fire for sure.
        _proof_px = None
        if _back and str((g or {}).get("status") or "").lower() != "triggered":
            _proof_px = self._flat_proven(_t)
            if not _proof_px and _t.seen is None:
                return
            tp_price = None          # not the target's price: nothing says that it fired

        # Confirmed: GTT fired and the position is flat → this was a TP exit the
        # app missed. Resolve a REAL exit price (never entry_price).
        exit_price = self._resolve_gtt_exit_price(symbol, gtt=g, tp_price=tp_price)
        if isinstance(_proof_px, float):     # ── HA_RESTART_20261225 ── the sell that closed it
            exit_price = _proof_px

        try:
            close_trade(
                trade_id=trade_id,
                exit_price=exit_price,
                exit_order_id=str(gtt_id),
                exit_reason="GTT_TP",
            )
        except Exception as e:
            write_audit_log(f"[HA][GTT_RECON][CLOSE_FAIL] trade_id={trade_id} ERR={e}")
            return

        write_audit_log(
            f"[HA][GTT_RECON][CLOSED_GTT_TP] {symbol} trade_id={trade_id} "
            f"gtt={gtt_id} exit={exit_price} — broker TP fired while app was blind"
        )

        # Clean up in-memory + gate + signal state IF the app is still running and
        # still holds this trade (Scenario A). After a restart (Scenario B) _live
        # is empty and there's nothing to clean — the DB close above is enough.
        side = "CE" if (symbol or "").endswith("CE") else "PE"
        trade = self._live.get(side)
        if trade is not None and trade.trade_id == trade_id:
            entry_price = trade.entry_price
            qty         = trade.qty
            self._live.pop(side, None)
            # ── EXIT_SELL_BACKOFF (reconcile reset) ── GTT closed it; clear any
            # app-side exit-failure/halt state so a later trade on this side is
            # not blocked by a stale halt.
            self._exit_fail_count.pop(side, None)
            self._exit_fail_at.pop(side, None)
            self._exit_halted.discard(side)
            self._tp_recon_probe_at.pop(side, None)
            try:
                self.signal_engine.notify_exit(side)
            except Exception:
                pass
            self.clear_pending()
            try:
                pnl = (exit_price - entry_price) * qty if exit_price is not None else None
                notify_tp_exit({
                    "strategy_id": self.strategy_id,
                    "mode": "live",
                    "symbol": symbol,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "pnl": pnl,
                })
            except Exception as e:
                write_audit_log(f"[HA][GTT_RECON][NOTIFY_FAIL] {symbol} ERR={e}")

    @staticmethod
    def _gtt_order_ids(gtt):
        """── HA_EXIT_FILL_20261217 ── the order ids a fired GTT names (its result)."""
        return {
            str(((o.get("result") or {}).get("order_result") or {}).get("order_id") or "")
            for o in ((gtt or {}).get("orders") or [])
        } - {""}

    def _gtt_order_status(self, symbol, gtt):
        """── HA_EXIT_FILL_20261217 ── status of the order a fired GTT placed
        (COMPLETE, OPEN, REJECTED, …); None when it names none or the book does
        not have it."""
        try:
            oids = self._gtt_order_ids(gtt)
            if not oids:
                return None
            for o in self.executor.get_orders():
                if str(o.get("order_id")) in oids:
                    return str(o.get("status") or "").upper() or None
        except Exception as e:
            write_audit_log(f"[HA][GTT_RECON][GTT_ORDER_FAIL] {symbol} ERR={e}")
        return None

    def _resolve_gtt_exit_price(self, symbol, gtt=None, tp_price=None):
        """
        Best real exit price for a GTT that fired, in order:
          1. broker completed SELL for this symbol (kite.orders average_price)
          2. the GTT's own orders[].result.average_price (if populated)
          3. REST LTP (fresh)
          4. tp_price (the trigger — we know it fired at/around this)
        NEVER entry_price (that silently yields P&L = 0).
        """
        # 0. ── HA_EXIT_FILL_20261217 ── the order the GTT itself placed (its result
        # names it): on a contract another strategy trades too, the first SELL in
        # the book may be that strategy's.
        try:
            _oids = self._gtt_order_ids(gtt)
            if _oids:
                for o in self.executor.get_orders():
                    if (str(o.get("order_id")) in _oids and o.get("status") == "COMPLETE"
                            and float(o.get("average_price") or 0) > 0):
                        return float(o["average_price"])
        except Exception as e:
            write_audit_log(f"[HA][GTT_RECON][GTT_ORDER_FAIL] {symbol} ERR={e}")

        # 1. Completed SELL from the order book.
        try:
            for o in self.executor.get_orders():
                if (o.get("tradingsymbol") == symbol
                        and o.get("transaction_type") == "SELL"
                        and o.get("status") == "COMPLETE"):
                    avg = o.get("average_price")
                    if avg and float(avg) > 0:
                        return float(avg)
        except Exception as e:
            write_audit_log(f"[HA][GTT_RECON][ORDERS_FAIL] {symbol} ERR={e}")

        # 2. GTT's own result payload.
        try:
            if gtt:
                for o in (gtt.get("orders") or []):
                    res = o.get("result") or {}
                    ap = res.get("average_price")
                    if ap and float(ap) > 0:
                        return float(ap)
        except Exception:
            pass

        # 3. REST LTP (fresh). ── HA_LIVE_ORDERS_20261217 ── the facade's public read
        try:
            rest = self.executor.resolve_ltp(symbol)
            if rest and float(rest) > 0:
                return float(rest)
        except Exception:
            pass

        # 4. The TP trigger — we know it fired at/above this.
        if tp_price and float(tp_price) > 0:
            return float(tp_price)
        return None
    
    # ══════════════════════════════════════════════════════════════
    # TP  —  checked on EVERY TICK (live price)
    # ══════════════════════════════════════════════════════════════

    def check_tp_on_tick(self, symbol: str, ltp: float):
        """
        Called by ha_tick_engine on EVERY incoming tick for this symbol.
        Exits the trade immediately when ltp >= tp_price.
        """
        LTPStore.update(symbol, ltp)

        side = "CE" if symbol.endswith("CE") else "PE"

        # ── LIVE_FIRST_MONITOR BEGIN ──────────────────────────────
        # An OPEN LIVE trade is ALWAYS live-managed, regardless of what mode
        # resolves to this instant. Previously the mode branch ran FIRST, and
        # a degraded config read (resolving PAPER) routed the tick down the
        # paper path — which never inspects self._live — leaving a live
        # position unmonitored for the duration of the fault (2026-07-06).
        # Bonus: while a live trade is open, the per-tick config read in
        # _mode() is skipped entirely on this hot path.
        if side in self._live:
            self._check_live_tp_tick(symbol, side, ltp)
            return

        mode = self._mode()

        if mode in ("PAPER", "OFF"):
            # No live trade open (checked above) — monitor any open paper
            # trade. (OFF: manage whatever is actually open, as before.)
            self._check_paper_tp_tick(symbol, side, ltp)
        # LIVE with no open live trade: nothing to monitor on this tick.
        # ── LIVE_FIRST_MONITOR END ────────────────────────────────

    def _check_paper_tp_tick(self, symbol: str, side: str, ltp: float):
        open_trades = get_open_paper_trades_by_side(
            strategy_name=self.strategy_id,
            side=side,
        )
        for t in open_trades:
            if t["symbol"] != symbol:
                continue
            tp = t.get("tp_price") or 0
            if tp <= 0:
                continue
            if HASignalEngine.tp_hit(ltp, tp):
                write_audit_log(
                    f"[HA][PAPER][TP_TICK] {symbol} ltp={ltp:.2f} tp={tp:.2f}"
                )
                PaperTradeRecorder.force_exit(
                    paper_trade_id=t["paper_trade_id"],
                    strategy_id=self.strategy_id,
                    symbol=symbol,
                    reason="TP",
                )
                self.signal_engine.notify_exit(side)
                # ── GLOBAL_ARB_GATE BEGIN ── release on paper close
                self.clear_pending()
                # ── GLOBAL_ARB_GATE END ──
                break

    def _check_live_tp_tick(self, symbol: str, side: str, ltp: float):
        # ── HA_TP_GTT_ONLY BEGIN ──────────────────────────────────
        # TP is executed EXCLUSIVELY by the broker-side TP-only GTT placed at
        # entry. The app NEVER places a TP sell (previously it did: it cancelled
        # the GTT and sold itself — which, on a non-whitelisted-IP / relay-margin
        # machine, could not sell and looped 1000+ rejected resells, 2026-07-07).
        #
        # On a tick that reaches/exceeds TP we do exactly ONE thing: ask the
        # broker whether the GTT has already fired and the position is flat. If
        # so, reconcile_gtt_exits closes the DB row as GTT_TP and cleans up
        # _live. If the GTT hasn't fired yet, we do NOTHING and let the next
        # tick (or the 30s subscription-retry sweep) catch it. No app-side sell,
        # no GTT cancel, no retry loop.
        trade = self._live.get(side)
        if not trade or trade.symbol != symbol:
            return
        if side in self._tp_exit_in_progress:
            return
        if not HASignalEngine.tp_hit(ltp, trade.tp_price):
            return

        # Throttle broker reconcile probes to at most once/sec/side on the hot
        # tick path (the 30s sweep is the unconditional backstop).
        now = time.time()
        last = self._tp_recon_probe_at.get(side, 0.0)
        if now - last < 1.0:
            return
        self._tp_recon_probe_at[side] = now

        write_audit_log(
            f"[HA][LIVE][TP_TICK] {symbol} ltp={ltp:.2f} tp={trade.tp_price:.2f} "
            f"— GTT-owned; probing broker for fill (no app sell)"
        )
        self._tp_exit_in_progress.add(side)
        try:
            # Reuse the exact DB-driven reconcile the 30s sweep uses. It is
            # fully broker-guarded: a transient read failure closes nothing.
            self._reconcile_gtt_rows()
        except Exception as e:
            write_audit_log(f"[HA][LIVE][TP_RECON_TICK_ERR] {symbol} ERR={e}")
        finally:
            self._tp_exit_in_progress.discard(side)
        # ── HA_TP_GTT_ONLY END ────────────────────────────────────

    # ══════════════════════════════════════════════════════════════
    # SL  —  checked on CANDLE CLOSE only
    # ══════════════════════════════════════════════════════════════

    def check_sl_on_close(self, symbol: str, candle_close: float):
        """
        Called by ha_tick_engine after EVERY completed 1-minute candle.
        Exits when candle_close <= sl_price.
        """
        LTPStore.update(symbol, candle_close)

        side = "CE" if symbol.endswith("CE") else "PE"

        # ── LIVE_FIRST_MONITOR BEGIN ──────────────────────────────
        # Same rule as check_tp_on_tick: an open LIVE trade is always
        # live-managed, no matter what the config read resolves to.
        if side in self._live:
            self._check_live_sl_close(symbol, side, candle_close)
            return

        mode = self._mode()

        if mode in ("PAPER", "OFF"):
            self._check_paper_sl_close(symbol, side, candle_close)
        # LIVE with no open live trade: nothing to monitor on this close.
        # ── LIVE_FIRST_MONITOR END ────────────────────────────────

    def _check_paper_sl_close(self, symbol: str, side: str, candle_close: float):
        open_trades = get_open_paper_trades_by_side(
            strategy_name=self.strategy_id,
            side=side,
        )
        for t in open_trades:
            if t["symbol"] != symbol:
                continue
            sl = t.get("sl_price") or 0
            if sl <= 0:
                continue
            if HASignalEngine.sl_hit(candle_close, sl):
                write_audit_log(
                    f"[HA][PAPER][SL_CLOSE] {symbol} "
                    f"close={candle_close:.2f} sl={sl:.2f}"
                )
                PaperTradeRecorder.force_exit(
                    paper_trade_id=t["paper_trade_id"],
                    strategy_id=self.strategy_id,
                    symbol=symbol,
                    reason="SL",
                )
                self.signal_engine.notify_exit(side)
                # ── GLOBAL_ARB_GATE BEGIN ── release on paper close
                self.clear_pending()
                # ── GLOBAL_ARB_GATE END ──
                break

    def _check_live_sl_close(self, symbol: str, side: str, candle_close: float):
        trade = self._live.get(side)
        if not trade or trade.symbol != symbol:
            return
        if side in self._tp_exit_in_progress:
            return
        if HASignalEngine.sl_hit(candle_close, trade.sl_price):
            write_audit_log(
                f"[HA][LIVE][SL_CLOSE] {symbol} "
                f"close={candle_close:.2f} sl={trade.sl_price:.2f}"
            )
            self._exit_live(side, "SL", exit_price_hint=candle_close)

    # ══════════════════════════════════════════════════════════════
    # Legacy shim
    # ══════════════════════════════════════════════════════════════

    def check_sl_tp_on_close(self, symbol: str, candle_close: float):
        """DEPRECATED shim. Prefer check_sl_on_close() + check_tp_on_tick()."""
        self.check_sl_on_close(symbol, candle_close)

    # ══════════════════════════════════════════════════════════════
    # Shared live exit
    # ══════════════════════════════════════════════════════════════

    def _exit_live(
        self,
        side: str,
        reason: str,
        exit_price_hint: Optional[float] = None,
        asked: bool = True,
    ):
        """asked: by the stop, the day's end, KILL or the loss limit. False: the 30 s loop
        repeats an exit that was asked for and is not done."""
        # ── HA_RESTART_20261225 ── (DEF-295) the request is kept until the trade is booked
        # (_carry_out_exits), whatever stops this try. One exit per side at a time: the
        # candle check, the day's end, KILL and the loss limit each call from their own
        # thread, and two of them reading "still held" together would sell twice.
        trade = self._live.get(side)
        if trade is None:
            return
        new = asked and reason != "TP" and self._want_exit(trade, reason)
        lock = self._side_locks.setdefault(side, threading.Lock())
        if not lock.acquire(blocking=False):
            if not asked:
                return
            if not lock.acquire(timeout=60):
                write_audit_log(f"[HA][LIVE][EXIT_BUSY] {side} reason={reason} — another exit is still running")
                return
        try:
            if self._live.get(side) is trade:    # not the next trade of this side
                trade.asked = asked
                if new:
                    # the day's end after a stop that failed: no pause, and its own five tries
                    self._exit_fail_count.pop(side, None)
                    if not trade.exit_working:       # (that one is read once a pause)
                        self._exit_fail_at.pop(side, None)
                    self._exit_halted.discard(side)
                    trade.asked_fails = 0
                self._exit_live_one(side, reason, exit_price_hint)
        finally:
            lock.release()

    def _exit_live_one(
        self,
        side: str,
        reason: str,
        exit_price_hint: Optional[float] = None,
    ):
        trade = self._live.get(side)
        if not trade:
            return

        symbol   = trade.symbol
        qty      = trade.qty
        trade_id = trade.trade_id

        # ── HA_TP_GTT_ONLY GUARD BEGIN ────────────────────────────
        # TP is GTT-exclusive: the app must NEVER place a TP sell. If some future
        # caller passes reason="TP" it's a regression — route it to the GTT
        # reconcile instead of selling, and log loudly.
        if reason == "TP":
            write_audit_log(
                f"[HA][LIVE][TP_VIA_EXIT_LIVE_BLOCKED] {symbol} — TP is GTT-only; "
                f"redirecting to reconcile_gtt_exits (no app sell)"
            )
            try:
                self._reconcile_gtt_rows()
            except Exception as e:
                write_audit_log(f"[HA][LIVE][TP_RECON_REDIRECT_ERR] {symbol} ERR={e}")
            return
        # ── HA_TP_GTT_ONLY GUARD END ──────────────────────────────

        # ── EXIT_SELL_BACKOFF (pre-sell gate) BEGIN ───────────────
        # Bound the app-driven SELL path (SL / EOD / MANUAL) so a broker-rejected
        # exit can never spin at tick/candle rate.
        if side in self._exit_halted:
            # Already gave up on this side and alerted — do not resell. Only a
            # restart, a manual close, or GTT reconcile clears it.
            # ── HA_RESTART_20261225 ── …but the 30 s loop's own tries never use up those
            # of the stop, the day's end and KILL: each of these still gets its try,
            # up to _EXIT_MAX_ATTEMPTS that failed, as before the loop.
            if not trade.asked or trade.asked_fails >= _EXIT_MAX_ATTEMPTS:
                return
            self._exit_halted.discard(side)

        # ── HA_RESTART_20261225 ── (DEF-295) a trade from before the restart: first its
        # past (a sell already sent, a buy still working), then the exit.
        # The same for a buy of this run that is not known to be filled.
        if trade.restored or not trade.exit_checked or not trade.fill_confirmed:
            if not self._ready_to_exit(side, trade, reason):
                return
            trade = self._live.get(side)
            if trade is None or trade.trade_id != trade_id:
                return
            qty = trade.qty

        # ── HA_EXIT_FILL_20261217 ── (DEF-208) an earlier exit sell that could not
        # be confirmed filled or cancelled may still be working at the broker:
        # settle it first (at most once per cooldown) and never send a second
        # sell while it can still fill.
        if trade.exit_working:
            if time.time() - self._exit_fail_at.get(side, 0.0) >= _EXIT_RETRY_COOLDOWN_S:
                self._settle_working_exit(side, trade, reason)
            return

        _now = time.time()
        _fails = self._exit_fail_count.get(side, 0)
        # ── HA_EXIT_FILL_20261217 ── a shortfall being waited out (FLAT_GUARD,
        # below) is looked at again once per cooldown, like a retry.
        if (_fails == 0 and trade.short_since is not None
                and _now - self._exit_fail_at.get(side, 0.0) < _EXIT_RETRY_COOLDOWN_S):
            return
        if _fails > 0:
            # Within cooldown window → skip this attempt silently.
            if _now - self._exit_fail_at.get(side, 0.0) < _EXIT_RETRY_COOLDOWN_S:
                return
            # ── PAUSE_EXITS_20261224 ── (DEF-243) a retry used to be held back while
            # the Trading switch was off. The switch stops new trades only: the
            # retry goes, bounded by the cooldown above and _EXIT_MAX_ATTEMPTS.
        # ── EXIT_SELL_BACKOFF (pre-sell gate) END ─────────────────

        # ── FLAT_GUARD BEGIN ──────────────────────────────────────
        # Never place an app-driven exit SELL without positively confirming
        # the broker still holds the position. 2026-07-13: the TP GTT fired at
        # 12:14 but the app (blind — GTT_RECON column bug) EOD-sold into a
        # flat book at 15:25; only a margin rejection prevented a naked short.
        #
        # Semantics: suppress the sell ONLY on a POSITIVE flat confirmation
        # from a SUCCESSFUL positions read. Any read failure → proceed to
        # flatten (a genuinely open position must always be closable).
        # get_open_positions() is deliberately NOT used: it returns [] when
        # the session isn't ready, indistinguishable from genuinely flat.
        flat_confirmed = False
        # ── HA_EXIT_FILL_20261217 ── what is left to sell (a part fill keeps the
        # rest), and whether any of the broker's lots are HA's own (DEF-209).
        sell_qty = self._exit_remaining(trade)
        not_seen = None
        _wait = None               # a shortfall still within the claim time (below)
        _wait_first = False
        _unread = False            # ── HA_RESTART_20261225 ──
        try:
            # ── HA_LIVE_ORDERS_20261217 ── the facade's strict positions read:
            # None = the book could not be read (never taken as flat).
            _net = self.executor.get_open_positions_or_none()
            if _net is None:
                raise RuntimeError("positions book unreadable")
            _mine = [p for p in _net if p.get("tradingsymbol") == symbol]
            _qty_open = sum(abs(int(p.get("quantity") or 0)) for p in _mine)
            # ── HA_EXIT_FILL_20261217 ── (DEF-209) the broker nets every strategy on
            # this account into one position: HA's own lots are what is left beyond
            # the other strategies' (broker_truth's ledger: their registered views
            # and the open rows of the rest). The whole quantity hid HA's own flat
            # (its TP GTT filled) when another strategy held the contract, and the
            # sell then closed THAT strategy's lots.
            _net_q = sum(int(p.get("quantity") or 0) for p in _mine)
            _others = self._others_lots(symbol)
            if _others is None:
                write_audit_log(
                    f"[HA][LIVE][FLAT_GUARD][OTHERS_UNKNOWN] {symbol} net={_net_q} — other "
                    f"strategies' lots cannot be read; the whole quantity decides (as before)"
                )
            # HA only ever buys: its own lots are never more than the account is
            # long. (A view may over-report a leg mid-exit: another strategy's
            # short the broker no longer has must not make HA sell short.)
            _own = None if _others is None else min(_net_q - _others, _net_q)
            if (_net_q if _own is None else _own) > 0:
                trade.seen = int(_net_q if _own is None else _own)     # ── HA_RESTART_20261225 ──
            # ── HA_EXIT_FILL_20261217 ── (OPEN_GUARD_20261217) the ledger counts
            # another strategy's entry from the moment it is sent (its claim, for up
            # to CLAIM_TTL_S), before the broker shows those lots. So when the
            # broker shows none of HA's lots beyond the other strategies', on a
            # contract another strategy holds or is opening, it may be that entry
            # still in flight: no count (no halt, no page) until it has lasted that
            # long. Nothing is sold either way; lots the broker does show beyond the
            # others' are sold at once (an EOD exit gets no later call).
            _claim_s = float(getattr(_BT, "CLAIM_TTL_S", 0.0) or 0.0)
            _short = (_qty_open > 0 and _own is not None and _own <= 0
                      and (_others or 0) > 0)
            if not _short:
                trade.short_since = None
            elif _claim_s > 0:
                if trade.short_since is None:
                    trade.short_since = time.time()
                    _wait_first = True
                if time.time() - trade.short_since < _claim_s:
                    _wait = (f"broker net {_net_q}, other strategies {_others:+d} "
                             f"({self._holders_txt(symbol)})")
            if _qty_open == 0:
                flat_confirmed = True
                write_audit_log(
                    f"[HA][LIVE][FLAT_GUARD] {symbol} reason={reason} — "
                    f"broker position already FLAT; suppressing app exit sell"
                )
            elif _wait:
                not_seen = _wait
            elif _own is not None and _own <= 0:
                not_seen = (f"broker net {_net_q}, other strategies {_others:+d}"
                            + (f" ({self._holders_txt(symbol)})" if _others else ""))
            elif _own is not None and _own < sell_qty:
                write_audit_log(
                    f"[HA][LIVE][FLAT_GUARD][OWN_LOTS] {symbol} reason={reason} — the broker "
                    f"shows {_own} of HA_V1's {sell_qty} (net {_net_q}, other strategies "
                    f"{_others:+d}); selling {_own} only"
                )
                sell_qty = _own
            elif _others:
                write_audit_log(
                    f"[HA][LIVE][FLAT_GUARD][SHARED] {symbol} net={_net_q} other strategies "
                    f"{_others:+d} ({self._holders_txt(symbol)}) — selling HA_V1's own {sell_qty}"
                )
        except Exception as e:
            write_audit_log(
                f"[HA][LIVE][FLAT_GUARD][POS_READ_FAIL] {symbol} ERR={e} — "
                f"cannot confirm flat; proceeding to flatten"
            )
            _unread = True

        # ── HA_RESTART_20261225 ── (DEF-295) nothing the broker said since the restart
        # shows these lots: they may have been sold while the app was down. No blind sell.
        if _unread and trade.restored and not trade.seen:
            self._not_yet(side, trade, reason, "positions", (
                f"Harbor wants to sell {symbol} ({reason}), but Zerodha's positions cannot be read since "
                f"the app started, so the app cannot tell whether the lots are still there. Nothing was "
                f"sent; it tries again every half minute. Check Kite. If you must not wait, sell there "
                f"and delete its target order (GTT) if it has one."))
            return
        if _unread and trade.restored:     # part of it may have been sold before the restart
            sell_qty = min(sell_qty, trade.seen)

        if flat_confirmed:
            # Preferred close: the GTT reconcile (real exit price, GTT_TP
            # reason, memory + arb-gate cleanup, Telegram notify).
            try:
                self._reconcile_gtt_rows()
            except Exception as e:
                write_audit_log(f"[HA][LIVE][FLAT_GUARD][RECON_ERR] {symbol} ERR={e}")

            trade = self._live.get(side)
            if trade is None or trade.trade_id != trade_id:
                return  # reconcile closed it — done

            # ── HA_RESTART_20261225 ── (DEF-295) one flat answer after a restart is no
            # proof (it can be read empty around the login).
            _proof_px = None
            if trade.restored:
                _proof_px = self._flat_proven(trade)
                if not _proof_px and trade.seen is None:
                    self._not_yet(side, trade, reason, "flat", (
                        f"Kite shows no {symbol} any more, but Harbor's trade in it is still open in the app "
                        f"and no sell order explains it. Nothing was sent and nothing is booked yet; the app "
                        f"looks again every half minute and books it once that is confirmed."))
                    return

            # Reconcile could not close it (no GTT linked, or GTT still ARMED
            # — e.g. a manual close in Kite). An armed GTT on a flat book will
            # fire a SELL later = naked short → cancel it first (said if it cannot be).
            self._end_tp(trade)

            # ── HA_RESTART_20261225 ── the sell that proves it gives the price
            # (never the target's price for a trade that only reads flat after a restart,
            # and none at all when it is not even known to have been bought)
            if isinstance(_proof_px, float):
                exit_price = _proof_px
            elif trade.restored and not trade.fill_confirmed:
                exit_price = None
            else:
                exit_price = self._resolve_gtt_exit_price(
                    symbol, gtt=None, tp_price=None if trade.restored else trade.tp_price
                )
            if trade.exit_fills:        # ── HA_EXIT_FILL_20261217 ── part sold by the app
                exit_price = self._exit_vwap(trade, rest_px=exit_price)
            try:
                close_trade(
                    trade_id=trade_id,
                    exit_price=exit_price,
                    exit_order_id=None,
                    exit_reason=f"{reason}_FLAT",
                )
            except Exception as e:
                write_audit_log(
                    f"[HA][LIVE][FLAT_GUARD][DB_CLOSE_FAIL] {trade_id} ERR={e}"
                )

            del self._live[side]
            self._exit_fail_count.pop(side, None)
            self._exit_fail_at.pop(side, None)
            self._exit_halted.discard(side)
            self._tp_recon_probe_at.pop(side, None)
            try:
                self.signal_engine.notify_exit(side)
            except Exception:
                pass
            self.clear_pending()

            record_alert(
                code="RECONCILE_NEEDED",
                message=(
                    f"{symbol} ({side}): HA_V1 {reason} exit found the broker "
                    f"position already flat. No sell placed; trade closed as "
                    f"{reason}_FLAT at {'a price not known' if exit_price is None else exit_price}. "
                    f"Verify in Kite."
                ),
                severity="warning",
                strategy_id=self.strategy_id,
                symbol=symbol,
                mode="live",
            )
            try:
                _pnl = (
                    (exit_price - trade.entry_price) * qty
                    if exit_price is not None else None
                )
                notify_manual_exit({
                    "strategy_id": self.strategy_id,
                    "mode": "live",
                    "symbol": symbol,
                    "entry_price": trade.entry_price,
                    "exit_price": exit_price,
                    "pnl": _pnl,
                    "exit_reason": f"{reason}_FLAT",
                })
            except Exception as e:
                write_audit_log(f"[HA][TELEGRAM][EXIT_FAIL] {e}")
            return

        if not_seen is not None:
            # ── HA_EXIT_FILL_20261217 ── (DEF-209) the broker shows none of HA_V1's
            # own lots: what it holds belongs to another strategy (or the account
            # is short). Never sell it. A TP GTT that fired is booked by the
            # reconcile; anything else stays open, alerted, and is retried with
            # the exit back-off (halted after _EXIT_MAX_ATTEMPTS).
            try:
                self._reconcile_gtt_rows()
            except Exception as e:
                write_audit_log(f"[HA][LIVE][FLAT_GUARD][RECON_ERR] {symbol} ERR={e}")
            trade = self._live.get(side)
            if trade is None or trade.trade_id != trade_id:
                return  # the reconcile booked HA's GTT exit — done
            if _wait:
                # Another strategy's entry may still be in flight: wait it out
                # (no sell, no count), looked at again once per cooldown.
                self._exit_fail_at[side] = time.time()
                _claim_s = int(float(getattr(_BT, "CLAIM_TTL_S", 0.0) or 0.0))
                write_audit_log(
                    f"[HA][LIVE][FLAT_GUARD][WAIT_OTHERS] {symbol} reason={reason} — "
                    f"{not_seen}: none of HA_V1's {sell_qty} beyond the other strategies' "
                    f"lots, and one may be opening the contract; no sell, not counted for up "
                    f"to {_claim_s}s (an entry in flight), looked at again in "
                    f"{_EXIT_RETRY_COOLDOWN_S}s"
                )
                if _wait_first:
                    _g = getattr(trade, "tp_gtt_id", None)
                    record_alert(
                        code="RECONCILE_NEEDED",
                        message=(
                            f"{symbol} ({side}): HA_V1 {reason} exit: the broker shows none "
                            f"of HA_V1's {sell_qty} beyond the other strategies' lots "
                            f"({not_seen}), and another strategy's entry on this contract may "
                            f"still be in flight. No sell for now: it could close that "
                            f"strategy's lots. The app looks again on each exit check (every "
                            f"{_EXIT_RETRY_COOLDOWN_S} s at most) and sells HA_V1's lots once "
                            f"the broker shows them; if it still does not after {_claim_s} s, "
                            f"it counts the tries and stops after {_EXIT_MAX_ATTEMPTS}. Check "
                            f"the position in Kite."
                            + (f" If HA_V1's lot was closed by hand, delete its TP GTT {_g} "
                               f"there." if _g else "")
                        ),
                        severity="warning",
                        strategy_id=self.strategy_id,
                        symbol=symbol,
                        mode="live",
                    )
                return
            write_audit_log(
                f"[HA][LIVE][FLAT_GUARD][OWN_LOTS_NOT_SEEN] {symbol} reason={reason} — "
                f"{not_seen}: none of HA_V1's {sell_qty} at the broker; no sell (it would "
                f"close another strategy's lots or go short)"
            )
            if not self._exit_fail_count.get(side):
                _g = getattr(trade, "tp_gtt_id", None)
                record_alert(
                    code="RECONCILE_NEEDED",
                    message=(
                        f"{symbol} ({side}): HA_V1 {reason} exit: the broker does not "
                        f"show HA_V1's {sell_qty} ({not_seen}). No sell placed: it would "
                        f"close another strategy's lots or go short. The trade stays open "
                        f"in the app; the app checks again every {_EXIT_RETRY_COOLDOWN_S} s "
                        f"and stops after {_EXIT_MAX_ATTEMPTS} tries. Check the position "
                        f"in Kite."
                        + (f" Its TP GTT {_g} is still armed: delete it in Kite if HA_V1's "
                           f"lot is closed." if _g else "")
                    ),
                    severity="warning",
                    strategy_id=self.strategy_id,
                    symbol=symbol,
                    mode="live",
                )
            self._exit_sell_failed(side, symbol, reason,
                                   RuntimeError(f"HA_V1's lots not at the broker: {not_seen}"))
            return
        # ── FLAT_GUARD END ────────────────────────────────────────

        # ── HA_TP_GTT BEGIN ── cancel the broker TP backstop before we sell ──
        # This exit is app-driven (SL on candle close / EOD / a TP tick the app
        # itself saw). The broker-side TP GTT must be cancelled FIRST so it can't
        # later fire a SELL on a position we're already closing (orphan-GTT).
        # cancel_gtt_verified re-checks the broker so we know it's truly gone;
        # fall back to plain cancel_gtt if the executor lacks the verified form.
        # A cancel failure NEVER blocks the flatten below — we sell regardless
        # and page if it is still there once the trade is closed (_end_tp).
        if getattr(trade, "tp_gtt_id", None):
            # ── HA_RESTART_20261225 ── (DEF-295) its number is forgotten only once it is known
            # to be gone: the next try, or the booking (_end_tp), cancels it again.
            _gtt = trade.tp_gtt_id
            gone = self._cancel_tp(trade)
            # It could not be cancelled because it had fired: its own order is the closing
            # order (working or filled).
            sell_qty = self._take_fired_tp(side, trade, _gtt, sell_qty, reason)
            if sell_qty is None:        # not readable: the id stays, looked at again
                return
            if gone:
                trade.tp_gtt_id = None
            if sell_qty <= 0:
                return
        # ── HA_TP_GTT END ──

        # Fetch fresh LTP via REST for the limit sell price.
        # ── HA_LIVE_ORDERS_20261217 ── the facade's public read (REST, else the
        # stored tick), the one SCALP_V3 / SCALP_V5 price their exits with.
        ltp = None
        try:
            rest_ltp = self.executor.resolve_ltp(symbol)
            if rest_ltp and float(rest_ltp) > 0:
                ltp = float(rest_ltp)
        except Exception as e:
            write_audit_log(f"[HA][LIVE][EXIT_LTP_REST_FAIL] {e}")

        if not ltp or ltp <= 0:
            ltp = exit_price_hint or LTPStore.get(symbol) or trade.entry_price

        # App-driven exits (SL / EOD / MANUAL) flatten with a protective limit
        # 3% through the LTP to cross the spread. (TP never reaches here — it is
        # GTT-exclusive; see HA_TP_GTT_ONLY GUARD above.)
        limit_price = round(round(ltp * 0.97 / 0.05) * 0.05, 2)

        exit_order_id = None
        try:
            # ── HA_LIVE_ORDERS_20261217 ── the facade's public exit, with HA's own
            # limit; the executor sends it LIMIT, NRML, on NFO, tagged (ORDER_ONCE).
            # ── HA_EXIT_FILL_20261217 ── sell_qty: HA's own lots still to sell.
            # ── HA_RESTART_20261225 ── (DEF-295) noted before it is sent, so that a restart
            # right after finds it at the broker instead of selling again.
            exit_order_id = _BT.send_exit_once(
                self.strategy_id, trade_id, self.executor, symbol=symbol, txn="SELL", qty=sell_qty,
                reason=reason, run=self._run_id, now=time.time(), log=write_audit_log, net_based=True,
                place=lambda: self.executor.place_market_sell(symbol=symbol, qty=sell_qty, price=limit_price),
            )
            if not exit_order_id or str(exit_order_id) == "None":
                raise RuntimeError("the broker returned no order id")
            write_audit_log(
                f"[HA][LIVE][SELL_PLACED] {symbol} "
                f"reason={reason} limit={limit_price:.2f} order={exit_order_id}"
                + (f" qty={sell_qty} of {qty}" if sell_qty != qty else "")
            )
        except Exception as e:
            # ── EXIT_SELL_BACKOFF (failure) ── ── HA_EXIT_FILL_20261217 ── counted
            # in _exit_sell_failed (the same log, halt, alert and page as before).
            # Don't clear state — bounded retry on next tick/candle after cooldown.
            trade.exit_checked = False  # ── HA_RESTART_20261225 ── its answer may be what was lost
            if isinstance(e, _NA.NotKnownYet):     # ── NO_ANSWER_20261228 ── (DEF-369) nothing was sent: that is no failed try
                self._exit_fail_at[side] = time.time()
                write_audit_log(f"[HA][LIVE][EXIT_WAITS] {symbol} reason={reason}: {e}")
                return
            self._exit_sell_failed(side, symbol, reason, e)
            return

        # ── HA_EXIT_FILL_20261217 ── (DEF-208) the broker's answer decides: the sell
        # is driven to a settled outcome (re-pegged toward the touch, then cancelled
        # and read back) and only what FILLED is booked. Before: a 60 s wait for a
        # price, then the trade was closed at the LTP whatever the order did.
        r = drive_exit_order(
            self.executor, exit_order_id, symbol=symbol, side="SELL",
            chase_s=_EXIT_CHASE_S, repeg_every_s=_EXIT_REPEG_EVERY_S,
            poll_s=_EXIT_POLL_S, settle_s=_EXIT_SETTLE_S,
            log=write_audit_log, sleep=time.sleep, clock=time.time,
            start_px=limit_price,
        )
        self._take_exit_result(side, trade, reason, r, sell_qty, ltp)

    # ── HA_EXIT_FILL_20261217 BEGIN ── (DEF-208, DEF-209) the live exit's helpers
    @staticmethod
    def _exit_remaining(trade) -> int:
        """HA's quantity no app exit sell has filled yet (a part fill keeps the rest)."""
        return int(trade.qty) - sum(int(q) for q, _ in (trade.exit_fills or []))

    # ── HA_RESTART_20261225 BEGIN ── (DEF-295)
    def _cancel_tp(self, trade) -> bool:
        """Cancel the target order. True = checked: it is gone (or has fired)."""
        gtt = trade.tp_gtt_id
        try:
            if hasattr(self.executor, "cancel_gtt_verified"):
                gone = bool(self.executor.cancel_gtt_verified(gtt))
            else:
                self.executor.cancel_gtt(gtt)
                gone = True
        except Exception as e:
            write_audit_log(f"[HA][LIVE][TP_GTT_CANCEL_WARN] {trade.symbol} gtt={gtt} ERR={e}")
            gone = False
        write_audit_log(f"[HA][LIVE][{'TP_GTT_CANCELLED' if gone else 'TP_GTT_ORPHAN'}] {trade.symbol} gtt={gtt}"
                        + ("" if gone else " may STILL BE ARMED after the cancel"))
        return gone

    def _end_tp(self, trade, sold=False) -> None:
        """The trade is closed: a target order that is still there would sell lots it no
        longer has. sold: closed by the app's own sell, so one that fired sold as well."""
        gtt = trade.tp_gtt_id
        if not gtt:
            return
        gone = self._cancel_tp(trade)
        trade.tp_gtt_id = None
        if not gone:
            self._tell(trade, "armed", (
                f"Harbor's trade in {trade.symbol} is closed, but its target order {gtt} could not be cancelled "
                f"at Zerodha. If Kite still shows it, delete it there: it would sell {trade.symbol} again."))
        elif sold and self._tp_fired(gtt):
            for oid in _BT.fired_gtt_orders(self.executor, gtt, symbol=trade.symbol, short=False,
                                            qtys=[trade.qty]) or []:
                try:
                    self.executor.cancel_order(oid)
                except Exception as e:            # filled already, or not readable: the user looks
                    write_audit_log(f"[HA][LIVE][TP_FIRED_CANCEL_FAIL] {trade.symbol} order={oid} ERR={e}")
            self._tell(trade, "twice", (
                f"Harbor's trade in {trade.symbol} was sold by the app, and its target order {gtt} has fired too. "
                f"The app has tried to cancel the order it placed. Look in Kite now: cancel that order if it is "
                f"still working; if it has sold, buy the extra lots back."))

    def _tp_fired(self, gtt) -> bool:
        try:
            return self.executor.gtt_last_state(gtt) == "triggered"
        except Exception:
            return False                          # this broker does not say
    # ── HA_RESTART_20261225 END ──

    @staticmethod
    def _exit_vwap(trade, rest_px=None):
        """Average price of the exit fills so far, the rest (if any) at rest_px."""
        fills = list(trade.exit_fills or [])
        rest = int(trade.qty) - sum(int(q) for q, _ in fills)
        if rest > 0 and rest_px:
            fills.append((rest, float(rest_px)))
        n = sum(int(q) for q, _ in fills)
        if n <= 0:
            return rest_px
        return round(sum(int(q) * float(p) for q, p in fills) / n, 2)

    def _others_lots(self, symbol):
        """Signed quantity the OTHER strategies on this account hold on `symbol`
        (broker_truth's ledger); None = it cannot be known."""
        try:
            return _BT.LEDGER.others(symbol, self.strategy_id)
        except Exception as e:
            write_audit_log(f"[HA][LIVE][LEDGER_ERR] {symbol} ERR={e}")
            return None

    def _holders_txt(self, symbol) -> str:
        try:
            h = _BT.LEDGER.holders(symbol, self.strategy_id) or {}
        except Exception:
            h = {}
        return ", ".join(f"{k} {int(v):+d}" for k, v in sorted(h.items())) or "none"

    def _exit_sell_failed(self, side, symbol, reason, err):
        """EXIT_SELL_BACKOFF (failure): count a failed exit try; after
        _EXIT_MAX_ATTEMPTS in a row HALT that side, alert and page."""
        self._exit_fail_count[side] = self._exit_fail_count.get(side, 0) + 1
        self._exit_fail_at[side]    = time.time()
        attempts = self._exit_fail_count[side]
        trade = self._live.get(side)             # ── HA_RESTART_20261225 ── see _exit_live
        if trade is not None and trade.asked:
            trade.asked_fails += 1
        write_audit_log(
            f"[HA][LIVE][EXIT_SELL_FAIL] {symbol} reason={reason} "
            f"attempt={attempts}/{_EXIT_MAX_ATTEMPTS} ERR={repr(err)}"
        )
        if attempts >= _EXIT_MAX_ATTEMPTS:
            # Give up on the app-side sell for this side. Do NOT clear _live
            # (the position may truly be open and still needs GTT/manual
            # exit) but STOP reselling. Alert loudly. GTT reconcile or a
            # restart clears the halt.
            self._exit_halted.add(side)
            # ── HA_RESTART_20261225 ── one such page, not one a try. It goes out after a "still" page
            # too: that one says the app tries again, and now it has stopped.
            paged = trade is not None and "halted" in trade.told
            if trade is not None:
                trade.told.add("halted")
            write_audit_log(
                f"[HA][LIVE][EXIT_SELL_HALTED] {symbol} side={side} — "
                f"{attempts} consecutive failures; app-side exit DISABLED for "
                f"this side. Check broker/relay/IP; GTT or manual exit required."
            )
            record_alert(
                code="RECONCILE_NEEDED",
                message=(
                    f"{symbol} ({side}): HA_V1 {reason} exit sell failed "
                    f"{attempts}x and is now HALTED. Last error: {err}. If the "
                    f"position is still open, exit via Kite manually — the app "
                    f"will not keep retrying."
                ),
                severity="error",
                strategy_id=self.strategy_id,
                symbol=symbol,
                mode="live",
            )
            if paged:
                return attempts
            try:
                from app.api.telegram_api import notify_critical
                notify_critical({
                    "message": (
                        f"HA_V1 {reason} exit for {symbol} FAILED {attempts}x "
                        f"and is HALTED (no more auto-resells). "
                        f"Last error: {err}. Check the position in Kite."
                    ),
                    "severity": "error",
                })
            except Exception:
                pass
        return attempts

    def _take_exit_result(self, side, trade, reason, r, ordered, fallback_px):
        """Act on a settled exit sell (a DriveResult): book only what filled."""
        symbol = trade.symbol
        oid = r.order_id
        if r.outcome == "UNRESOLVED":
            # Neither filled nor cancelled, as far as the broker could say: it may
            # still fill. Keep it on the trade and send no second sell while it can.
            looks = int((trade.exit_working or {}).get("looks") or 0) + 1
            trade.exit_working = {"oid": oid, "qty": int(ordered), "reason": reason,
                                  "px": float(fallback_px or 0.0), "looks": looks}
            self._exit_fail_at[side] = time.time()
            write_audit_log(
                f"[HA][LIVE][EXIT_UNRESOLVED] {symbol} reason={reason} order={oid} "
                f"status={r.status} filled={r.filled_qty} look={looks} — not booked; no new "
                f"sell while it may still fill (checked again every {_EXIT_RETRY_COOLDOWN_S}s)"
            )
            if looks == 1:
                record_alert(
                    code="RECONCILE_NEEDED",
                    message=(
                        f"{symbol} ({side}): HA_V1 {reason} exit sell {oid} could not be "
                        f"confirmed filled or cancelled (status {r.status or 'unknown'}). "
                        f"It may still be working at the broker, so the trade stays open "
                        f"in the app and no second sell is sent; the app checks the order "
                        f"again every {_EXIT_RETRY_COOLDOWN_S} s. Check it in Kite."
                    ),
                    severity="error",
                    strategy_id=self.strategy_id,
                    symbol=symbol,
                    mode="live",
                )
            elif looks == 2:
                # Paged only once a second look, a cooldown later, still cannot settle
                # it (CL-06: never on the first look at an order that may be working).
                trade.told.add("unresolved")     # ── HA_RESTART_20261225 ──
                try:
                    from app.api.telegram_api import notify_critical
                    notify_critical({
                        "message": (
                            f"HA_V1 {reason} exit sell {oid} for {symbol} is still "
                            f"UNCONFIRMED after {looks} looks (status {r.status or 'unknown'}): "
                            f"the broker takes no cancel and it may still fill. The trade "
                            f"stays open; check the order in Kite."
                        ),
                        "severity": "error",
                    })
                except Exception:
                    pass
            return

        trade.exit_working = None
        trade.settled.add(str(oid))              # ── HA_RESTART_20261225 ──
        filled = int(r.filled_qty or 0)
        if r.outcome == "FILLED" and filled <= 0:
            filled = int(ordered)              # COMPLETE with no quantity given: all of it
        if filled > 0:
            px = float(r.avg_price or 0.0)
            if px <= 0:
                try:
                    px = float(self.executor.get_last_avg_price(oid) or 0.0)
                except Exception:
                    px = 0.0
            trade.exit_fills.append((filled, px if px > 0 else float(fallback_px or 0.0)))
            if trade.seen is not None:           # ── HA_RESTART_20261225 ──
                trade.seen = max(0, trade.seen - filled)
        if r.outcome == "FILLED" or self._exit_remaining(trade) <= 0:
            self._book_live_exit(side, trade, reason, oid, fallback_px)
            return

        # DEAD: rejected / cancelled / lapsed with HA's lots (or some) still open.
        left = self._exit_remaining(trade)
        if filled > 0:
            write_audit_log(
                f"[HA][LIVE][EXIT_PART] {symbol} reason={reason} order={oid} filled "
                f"{filled} of {ordered} ({r.status}) — {left} left open; not booked yet"
            )
            record_alert(
                code="RECONCILE_NEEDED",
                message=(
                    f"{symbol} ({side}): HA_V1 {reason} exit sold {filled} of {ordered} "
                    f"(order {oid} {r.status}). {left} stay open: the app sells them on "
                    f"its next try and books the trade once they are sold."
                ),
                severity="warning",
                strategy_id=self.strategy_id,
                symbol=symbol,
                mode="live",
            )
        elif not self._exit_fail_count.get(side):
            # The first in a row: before, such a sell was booked as closed anyway.
            record_alert(
                code="RECONCILE_NEEDED",
                message=(
                    f"{symbol} ({side}): HA_V1 {reason} exit sell {oid} ended {r.status} "
                    f"with nothing filled" + (f" ({r.message})" if r.message else "")
                    + f". The trade stays open in the app and at the broker; the app sells "
                    f"again, {_EXIT_RETRY_COOLDOWN_S} s at the earliest and about every half "
                    f"minute, until it is sold or {_EXIT_MAX_ATTEMPTS} tries have failed."
                ),
                severity="warning",
                strategy_id=self.strategy_id,
                symbol=symbol,
                mode="live",
            )
        self._exit_sell_failed(side, symbol, reason, RuntimeError(
            f"order {oid} {r.status}" + (f": {r.message}" if r.message else "")
            + f" (filled {filled} of {ordered})"))

    def _settle_working_exit(self, side, trade, reason=None):
        """Read an exit sell left UNRESOLVED again; cancel it if it still rests."""
        if not self._exit_settle_lock.acquire(blocking=False):
            return                      # the other thread is settling it right now
        try:
            if trade.exit_working and self._live.get(side) is trade:
                self._settle_working_exit_locked(side, trade, reason)
        finally:
            self._exit_settle_lock.release()

    def _settle_working_exit_locked(self, side, trade, reason=None):
        w = trade.exit_working or {}
        oid = w.get("oid")
        reason = w.get("reason") or reason
        info = {}
        try:
            info = self.executor.get_order_fill(oid) or {}
        except Exception as e:
            write_audit_log(f"[HA][LIVE][EXIT_SETTLE_READ_FAIL] {trade.symbol} order={oid} ERR={e}")
        status = str(info.get("status") or "").upper()
        if status == "COMPLETE" or status in _DEAD_ORDER_STATUSES:
            r = DriveResult("FILLED" if status == "COMPLETE" else "DEAD", str(oid),
                            float(info.get("avg_price") or 0.0),
                            int(info.get("filled_qty") or 0), status,
                            str(info.get("status_message") or ""))
        else:
            r = drive_exit_order(
                self.executor, oid, symbol=trade.symbol, side="SELL", chase_s=0,
                poll_s=_EXIT_POLL_S, settle_s=_EXIT_SETTLE_S, repeg=False,
                log=write_audit_log, sleep=time.sleep, clock=time.time,
            )
        write_audit_log(
            f"[HA][LIVE][EXIT_SETTLE] {trade.symbol} order={oid} → {r.outcome} "
            f"status={r.status} filled={r.filled_qty}"
        )
        self._take_exit_result(side, trade, reason, r, int(w.get("qty") or trade.qty),
                               w.get("px"))

    def settle_working_exits(self):
        """Exit sells left working are read again here too (the GTT reconcile
        loop), so a late fill is booked even when no SL candle or EOD comes."""
        for side, trade in list(self._live.items()):
            if not getattr(trade, "exit_working", None) or side in self._exit_halted:
                continue
            if time.time() - self._exit_fail_at.get(side, 0.0) < _EXIT_RETRY_COOLDOWN_S:
                continue
            try:
                self._settle_working_exit(side, trade)
            except Exception as e:
                write_audit_log(f"[HA][LIVE][EXIT_SETTLE_ERR] {trade.symbol} ERR={e}")

    def _book_live_exit(self, side, trade, reason, exit_order_id, fallback_px=None):
        """Close the trade on what the app's exit sells filled (their average)."""
        symbol, qty, trade_id = trade.symbol, trade.qty, trade.trade_id
        exit_price = self._exit_vwap(trade) or fallback_px or trade.entry_price
        sold = sum(int(q) for q, _ in trade.exit_fills)
        # ── HA_RESTART_20261225 ── (DEF-295) before the row is closed: a closed row is not looked at after a
        # restart, so an app that dies right after closing it would leave the target order armed and nobody told.
        try:
            self._end_tp(trade, sold=True)
        except Exception as e:                   # never in the way of the booking
            write_audit_log(f"[HA][LIVE][TP_END_ERR] {symbol} ERR={e!r}")
        try:
            close_trade(
                trade_id=trade_id,
                exit_price=exit_price,
                exit_order_id=exit_order_id,
                exit_reason=reason,
            )
        except Exception as e:
            write_audit_log(f"[HA][LIVE][DB_CLOSE_FAIL] {e}")

        if self._live.get(side) is trade:
            del self._live[side]
        try:
            _BT.exit_intent_done(self.strategy_id, trade_id)     # ── HA_RESTART_20261225 ──
        except Exception:
            pass
        # ── EXIT_SELL_BACKOFF (success reset) ──
        self._exit_fail_count.pop(side, None)
        self._exit_fail_at.pop(side, None)
        self._exit_halted.discard(side)
        self._tp_recon_probe_at.pop(side, None)
        self.signal_engine.notify_exit(side)
        # ── GLOBAL_ARB_GATE BEGIN ── release pending half on close
        self.clear_pending()
        # ── GLOBAL_ARB_GATE END ──
        self._end_tp(trade, sold=True)           # ── HA_RESTART_20261225 ── one the fill thread placed meanwhile

        write_audit_log(
            f"[HA][LIVE][EXIT_OK] {symbol} side={side} "
            f"reason={reason} fill={exit_price:.2f}"
            + (f" sold={sold} of {qty}" if sold != qty else "")
        )
        if sold < qty:
            record_alert(
                code="RECONCILE_NEEDED",
                message=(
                    f"{symbol} ({side}): HA_V1 {reason} exit: the app sold {sold} of "
                    f"{qty}; the broker did not show the rest as HA_V1's (other "
                    f"strategies on the contract: {self._holders_txt(symbol)}). Trade "
                    f"closed at {exit_price} on what was sold. Check the position and "
                    f"the P&L in Kite."
                ),
                severity="warning",
                strategy_id=self.strategy_id,
                symbol=symbol,
                mode="live",
            )

        try:
            pnl = (exit_price - trade.entry_price) * qty
            payload = {
                "strategy_id": self.strategy_id,
                "mode": "live",
                "symbol": symbol,
                "entry_price": trade.entry_price,
                "exit_price": exit_price,
                "pnl": pnl,
            }
            if reason == "SL":
                notify_sl_exit(payload)
            elif reason in ("TP", "EOD_SQUARE_OFF"):
                notify_tp_exit(payload)
            else:
                payload["exit_reason"] = reason
                notify_manual_exit(payload)
        except Exception as e:
            write_audit_log(f"[HA][TELEGRAM][EXIT_FAIL] {e}")
    # ── HA_EXIT_FILL_20261217 END ──

    # ── HA_RESTART_20261225 BEGIN ── (DEF-295, DEF-260) ───────────────────────
    # After a restart the open LIVE trade is only a row in the trades table. The app
    # checks the stop, closes at the day's end and answers KILL from self._live, so the
    # row is loaded back into it: in every mode, paused or not, broker ready or not.
    # What needs the broker (the fill, the target order, a sell sent just before the
    # restart) follows in resume_restored, every 30 s until it is settled.

    def restore_live(self) -> int:
        """Load open LIVE rows this run does not know yet. No broker call, no order.
        Called at the start and by the 30 s loop (a read that failed is repeated)."""
        if not self._restore_lock.acquire(blocking=False):
            return 0
        try:
            return self._restore_live()
        except Exception as e:
            if self._restore_failed is not False:        # not read once since the start
                self._restore_failed = True
            write_audit_log(f"[HA][RESTORE][DB_ERR] {e!r} — open trades not read"
                            + ("; no new trade until they are" if self._restore_failed else ""))
            return 0
        finally:
            self._restore_lock.release()

    def _restore_live(self) -> int:
        from app.db.sqlite import get_conn
        cols = ("trade_id", "slot", "symbol", "entry_time", "entry_price", "qty", "buy_order_id",
                "sl_price", "tp_price", "sl_order_id", "state")
        # Its own read: get_open_trades_for_strategy answers [] when the read FAILS and
        # leaves out the buy order id.
        rows = [dict(zip(cols, tuple(r))) for r in get_conn().execute(
            f"SELECT {', '.join(cols)} FROM trades WHERE strategy_id = ? AND exit_time IS NULL "
            f"ORDER BY entry_time, rowid", (self.strategy_id,)).fetchall()]
        self._restore_failed = False
        ids = {r["trade_id"] for r in rows}
        for tid in [t for t in self._unmanaged if t not in ids]:
            self._unmanaged.pop(tid, None)           # closed meanwhile
            self._expired.pop(tid, None)
        n = 0
        for r in rows:
            tid, sym = r["trade_id"], str(r["symbol"] or "")
            side = str(r["slot"] or "").upper()
            if side not in ("CE", "PE"):
                side = "CE" if sym.endswith("CE") else "PE"
            held = self._live.get(side)
            if tid in self._known_live or (held is not None and held.trade_id == tid):
                continue
            if self._contract_expired(sym):
                self._expired.setdefault(tid, r)     # nothing to sell any more: _settle_expired
                self._cannot_watch(tid, side, sym, None)
                continue
            if held is not None:
                self._cannot_watch(tid, side, sym, (
                    f"Harbor has two open {side} trades in the app. It watches {held.symbol}; the second one, "
                    f"{r['qty']} of {sym}, is NOT watched (no stop, no close at the day's end) until the first "
                    f"is closed. Check both in Kite. Close the second one there, and "
                    f"delete its target order (GTT) if it has one."))
                continue
            t = _LiveTrade(trade_id=tid, symbol=sym, side=side, qty=int(r["qty"]),
                           entry_price=float(r["entry_price"] or 0), sl_price=float(r["sl_price"] or 0),
                           tp_price=float(r["tp_price"] or 0), entry_order_id=r["buy_order_id"],
                           fill_confirmed=str(r["state"]) == "PROTECTED", tp_gtt_id=r["sl_order_id"] or None)
            t.restored, t.entry_time = True, int(r["entry_time"] or 0)
            t.tp_todo, t.exit_checked = True, False
            self._known_live.add(tid)
            self._unmanaged.pop(tid, None)
            self._live[side] = t
            n += 1
            # An exit asked for before the restart is still wanted: its target order is off.
            rec = _BT.exit_intents(self.strategy_id).get(str(tid))
            if rec:
                self._want_exit(t, rec.get("reason") or "SL", rec.get("ts"))
            write_audit_log(
                f"[HA][RESTORE] {sym} side={side} trade_id={tid} qty={t.qty} entry={t.entry_price} "
                f"sl={t.sl_price} tp={t.tp_price} state={r['state']} target={t.tp_gtt_id} — watched again")
            self._tell(t, "back", (
                f"Harbor watches its open trade in {sym} again after the restart: stop {t.sl_price:.2f} on the "
                f"candle close, target {t.tp_price:.2f}, "
                + ("and the sale that was asked for before it is finished now." if rec else
                   f"close at {_DAY_END} on the next trading day (today's has passed)." if self._day_end_passed() else
                   "close at the day's end.")), severity="info", page=False)
        if n:
            self.mark_live_in_trade()
        return n

    def is_restored(self, symbol) -> bool:
        return any(t.restored and t.symbol == symbol for t in list(self._live.values()))

    def mark_live_in_trade(self) -> None:
        """The signal engine knows every open LIVE trade (also after its daily reset);
        the day's trade count is not touched."""
        for side in list(self._live):
            try:
                setattr(self.signal_engine, f"{side.lower()}_in_trade", True)
                if side not in self._live:           # closed by another thread just now
                    self.signal_engine.notify_exit(side)
            except Exception:
                pass

    @staticmethod
    def _day(ts):
        return datetime.fromtimestamp(float(ts or 0), _IST).date()

    @staticmethod
    def _expiry(symbol):
        """The contract's expiry day: from the exchange's list, else (it no longer lists an
        expired one) from its name; None when neither says."""
        try:
            from app.risk import gap_risk as _gr
            exp = _gr._listed_expiry(symbol)
            if exp is not None:
                return exp
        except Exception:
            pass
        m = re.match(r"^[A-Z]+(\d{2})(?:([1-9OND])(\d{2})|([A-Z]{3}))\d+(?:CE|PE)$", str(symbol))
        try:
            y = 2000 + int(m.group(1))
            if not m.group(4):
                return date(y, {"O": 10, "N": 11, "D": 12}.get(m.group(2)) or int(m.group(2)), int(m.group(3)))
            from app.backtest.engine.expiry_calendar import expected_expiry_for_day
            mon = datetime.strptime(m.group(4), "%b").month      # monthly: the month's last expiry
            d = date(y + mon // 12, mon % 12 + 1, 1) - timedelta(days=1)
            while expected_expiry_for_day(d).month != mon:
                d -= timedelta(days=1)
            return expected_expiry_for_day(d)
        except Exception:
            return None

    def _contract_expired(self, symbol) -> bool:
        exp = self._expiry(symbol)
        return exp is not None and exp < self._day(time.time())

    def _said_today(self, key) -> bool:
        """Was this said today already? Kept on disk: a restart does not say it again."""
        day = self._day(time.time()).isoformat()
        try:
            from app.utils.app_paths import STATE_DIR
            f = Path(STATE_DIR) / f"{self.strategy_id}_said.json"
            try:
                d = {k: v for k, v in json.loads(f.read_text(encoding="utf-8")).items() if v == day}
            except Exception:
                d = {}
            if key in d:
                return True
            d[key] = day
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(d), encoding="utf-8")
        except Exception as e:
            write_audit_log(f"[HA][SAID_TODAY_ERR] {e!r}")
        return False

    @staticmethod
    def _index_kite():
        from app.api.zerodha_routes import zerodha_manager
        return zerodha_manager.get_data_kite() or zerodha_manager.get_trade_kite()

    def _settle_expired(self) -> None:
        """An open row of a contract that has expired: booked at the exchange's final
        settlement, as Timberwolf's and Velvet's are (app/trading/expired_settle.py). Only
        when the broker can be read and shows neither the lots nor a fired target order
        (that one is booked by _reconcile_gtt_rows). No order; else said once a day."""
        if not self._expired or self.executor is None or time.time() - self._expired_at < 300:
            return
        self._expired_at = time.time()
        self._expired_tries += 1
        for tid, r in list(self._expired.items()):
            sym, side, done = r["symbol"], self._unmanaged.get(tid), []
            exp = self._expiry(sym)

            def close(_row, exit_ts, exit_price, exit_reason, **_):
                # the table takes no price of 0: one tick stands for "expired worthless"
                if close_trade(trade_id=tid, exit_price=max(float(exit_price), 0.05), exit_order_id=None,
                               exit_reason=exit_reason, exit_time=exit_ts):
                    done.append(float(exit_price))
            try:
                fired = any(str(g.get("id")) == str(r["sl_order_id"]) and g.get("status") == "triggered"
                            for g in _BT.gtts_strict(self.executor))
                held = any(p.get("tradingsymbol") == sym and p.get("quantity")
                           for p in _BT.positions_strict(self.executor))
                if not fired and not held:
                    from app.trading.expired_settle import settle_open_rows
                    settle_open_rows(
                        sid=self.strategy_id, kite=self._index_kite(), today=self._day(time.time()),
                        rows=[dict(id=tid, tradingsymbol=sym, expiry=exp.isoformat(), mode="LIVE", direction="BUY",
                                   entry_price=r["entry_price"], qty=r["qty"])],
                        close_fn=close, stale_fn=lambda *_: None)
            except Exception as e:
                write_audit_log(f"[HA][RESTORE][SETTLE_ERR] {sym} ERR={e!r}")
            if done:
                self._unmanaged.pop(tid, None)
                self._expired.pop(tid, None)
                self._say(sym, (
                    f"Harbor's trade in {sym} was still open in the app when the contract expired on {exp:%d %b}. "
                    f"The exchange has settled it, and the app has booked it at that settlement, {done[0]:.2f}. No "
                    f"order was sent. If you had sold it in Kite before, use Kite's figure for the profit."),
                    severity="warning")
            elif self._expired_tries > 1 and not self._said_today(f"expired {tid}"):
                self._say(sym, (
                    f"Harbor's trade in {sym} is still open in the app, but the contract has expired. No order is "
                    f"sent. The app books it at the exchange's settlement as soon as it can read that price and "
                    f"Zerodha no longer shows the lots; it tries every 5 minutes. Until then Harbor buys no new "
                    f"{side} live. There is nothing to do in Kite but to stay logged in."))

    def _tell(self, trade, key, message, severity="error", page=True, second=False) -> None:
        """One alert (and, when it matters, one page) per trade and matter; second=True:
        only when a second look, 30 s later, says the same."""
        if key in trade.told:
            return
        if second and f"{key}?" not in trade.told:
            trade.told.add(f"{key}?")
            return
        trade.told.add(key)
        self._say(trade.symbol, message, severity, page)

    def _say(self, symbol, message, severity="error", page=True) -> None:
        try:
            record_alert(code="RECONCILE_NEEDED", message=message, severity=severity,
                         strategy_id=self.strategy_id, symbol=symbol, mode="live")
        except Exception as e:
            write_audit_log(f"[HA][RESTORE][ALERT_FAIL] {e!r}")
        if page:
            try:
                from app.api.telegram_api import notify_critical
                notify_critical({"message": message, "severity": severity})
            except Exception:
                pass

    def _cannot_watch(self, trade_id, side, symbol, message) -> None:
        if trade_id in self._unmanaged:
            return
        self._unmanaged[trade_id] = side
        write_audit_log(f"[HA][RESTORE][NOT_WATCHED] {symbol} side={side} trade_id={trade_id}")
        if message:
            self._say(symbol, message)

    # What was said about an exit that hangs. One of them is enough for one request.
    _EXIT_SAID = {"session", "prior", "entry", "positions", "flat", "fired", "unresolved", "halted", "still"}

    def _want_exit(self, trade, reason, ts=None) -> bool:
        """An exit was asked for. The day's end (also KILL and the loss limit) is not made
        a stop again by a later candle. True = the first such request that day."""
        today = self._day(trade.wanted_at) == self._day(time.time())
        if today and trade.exit_wanted in ("EOD_SQUARE_OFF", reason):
            return False
        trade.exit_wanted, trade.wanted_at = reason, float(ts or time.time())
        trade.told -= {k for x in self._EXIT_SAID for k in (x, f"{x}?")}
        if str(trade.trade_id) not in _BT.exit_intents(self.strategy_id):
            # on disk too (the note a sell gets anyway): a restart before the sell went out
            # finds that nothing of it is at the broker, and closes the trade
            _BT.exit_intent_note(self.strategy_id, trade.trade_id, trade.symbol, "SELL", self._exit_remaining(trade),
                                 reason, now=trade.wanted_at, run=self._run_id)
        return True

    def _trading_end(self, symbol) -> str:
        exp = self._expiry(symbol)
        return f"{FNO_EXPIRY_CLOSE if exp == self._day(time.time()) else FNO_CLOSE:%H:%M}"

    def _day_end_passed(self) -> bool:
        now = datetime.fromtimestamp(time.time(), _IST)
        return is_trading_day(now.date()) and f"{now:%H:%M}" >= _DAY_END

    def _carry_out_exits(self) -> None:
        """An exit that was asked for and is not booked yet is tried again here, every 30 s,
        with the same pause and the same five tries, until trading ends that day."""
        for side, trade in list(self._live.items()):
            end = self._trading_end(trade.symbol)
            hm = datetime.fromtimestamp(time.time(), _IST).strftime("%H:%M")
            over = hm >= end
            if not trade.exit_wanted or self._day(trade.wanted_at) != self._day(time.time()):
                if trade.restored and self._day_end_passed() and not over:
                    self._tell(trade, "missed", (
                        f"Harbor's trade in {trade.symbol} is still open, and the app was started after today's close "
                        f"at {_DAY_END}, so it will not close it today. Sell it in Kite before {end}, and delete its "
                        f"target order there, or "
                        + ("the exchange settles it." if end != f"{FNO_CLOSE:%H:%M}" else
                           "it stays open overnight.")), second=True)
                continue
            if not over and hm >= f"{MARKET_OPEN:%H:%M}" and self._exit_fail_count.get(side, 0) < _EXIT_MAX_ATTEMPTS:
                try:
                    self._exit_live(side, trade.exit_wanted, asked=False)
                except Exception as e:
                    write_audit_log(f"[HA][LIVE][EXIT_AGAIN_ERR] {trade.symbol} ERR={e!r}")
            if (self._live.get(side) is trade and not trade.told & self._EXIT_SAID
                    and (over or (trade.exit_wanted == "EOD_SQUARE_OFF" and time.time() - trade.wanted_at >= 60))):
                self._tell(trade, "still", (
                    f"Harbor was asked to close {trade.symbol} "
                    + ("(its stop)" if trade.exit_wanted == "SL" else "(day's end, KILL or loss limit)")
                    + f" and {self._exit_remaining(trade)} are still open. "
                    + ("Trading in it has ended for today, so the app sends nothing more. Check Kite." if over else
                       f"The app tries again every half minute until {end}, {_EXIT_MAX_ATTEMPTS} times at most. Look "
                       f"at the orders in Kite before you sell there: the app's own may be working.")), second=True)

    def _not_yet(self, side, trade, reason, key, message) -> None:
        """Nothing may be sent yet: tried again every 30 s, and said when the second look
        finds the same (right after a restart the first one often does)."""
        write_audit_log(f"[HA][RESTORE][EXIT_WAITS] {trade.symbol} side={side} reason={reason} why={key}")
        self._tell(trade, key, message, second=True)

    def _own_lots(self, trade, pos=None) -> Optional[int]:
        """Harbor's lots the broker shows on the contract; None = cannot be read."""
        try:
            pos = _BT.positions_strict(self.executor) if pos is None else pos
            net = sum(int(p.get("quantity") or 0) for p in pos if p.get("tradingsymbol") == trade.symbol)
        except Exception as e:
            write_audit_log(f"[HA][RESTORE][POS_READ_FAIL] {trade.symbol} ERR={e}")
            return None
        others = self._others_lots(trade.symbol)
        own = net if others is None else min(net - others, net)
        if own > 0:
            trade.seen = own
        return own

    def _flat_proven(self, trade):
        """The broker reads flat: the average price of the outside sells that explain it,
        True when it stayed flat (broker_truth's rule), False while that is open."""
        left = self._exit_remaining(trade)
        q, px = _BT.foreign_exit_fill(self.executor, trade.symbol, False, want_qty=left,
                                      not_before_ts=trade.entry_time)
        if q >= left and px:
            return float(px)
        return _BT.flat_proven(self.executor, trade.symbol, self.strategy_id, False,
                               not_before_ts=trade.entry_time, clock=time.time, log=write_audit_log)

    def _prior_exit_checked(self, side, trade) -> Optional[bool]:
        """Was an exit sell sent that the app has no order id of: just before the restart, or
        one whose answer was lost? Found → it becomes the trade's working exit (settled
        like any other). False = cannot be read; None = not at the broker, but it was asked
        for under a minute ago and may still show."""
        if trade.exit_checked:
            return True
        rec = _BT.exit_intents(self.strategy_id).get(str(trade.trade_id))
        if rec:
            o, readable = _BT.find_tagged(self.executor, rec.get("tag"))
            wait = rec.get("run") != self._run_id or not trade.asked    # a new stop, day's end or KILL does not
            if o is not None and str(o.get("order_id")) in trade.settled:
                pass                             # followed to its end and counted already
            elif o is not None:
                trade.exit_working = {"oid": str(o.get("order_id")), "qty": int(rec.get("qty") or trade.qty),
                                      "reason": rec.get("reason") or "SL",
                                      "px": float(o.get("price") or 0) or trade.entry_price, "looks": 0}
                _BT.claim_orders([str(o.get("order_id"))])
                write_audit_log(f"[HA][RESTORE][EXIT_FOUND] {trade.symbol} order={o.get('order_id')} "
                                f"({o.get('status')}) was sent already — followed, not sent again")
            elif not readable or (wait and self._session_missing()):
                return False
            elif wait and time.time() - float(rec.get("ts") or 0) < 60:
                return None
        trade.exit_checked = True
        return True

    def _session_missing(self) -> bool:
        """True while the broker's answers are empty because there is no session yet
        (get_orders answers [] then)."""
        try:
            _BT.positions_strict(self.executor)
            return False
        except Exception:
            return True

    def _ready_to_exit(self, side, trade, reason) -> bool:
        """Before an exit of a restored trade, after a sell without an answer, or while the buy
        is not known to be filled. False = nothing may be sent now."""
        if self.executor is None:
            self._not_yet(side, trade, reason, "session", (
                f"Harbor wants to sell {trade.symbol} ({reason}), but the app has no broker session. Log in "
                f"(Connections); the app sells as soon as it is connected. Or sell in Kite, and delete "
                f"its target order (GTT) there if it has one."))
            return False
        checked = self._prior_exit_checked(side, trade)
        if checked is None:
            return False
        if not checked:
            self._not_yet(side, trade, reason, "prior", (
                f"Harbor wants to sell {trade.symbol} ({reason}), but the app may have sent that sell already "
                f"and cannot check it yet. No second sell is sent; it looks again every half minute. Check the order in Kite."))
            return False
        if trade.exit_working:
            return True                          # settled first, below
        if not trade.fill_confirmed and not self._entry_settled(side, trade, reason):
            return False
        if trade.tp_todo:
            # A target order placed just before the restart and not written down: the
            # exit must cancel it, or it sells lots that are gone.
            try:
                gid = self._find_tp(trade)
                if gid is not None:
                    self._link_tp(trade, gid)
            except Exception as e:
                write_audit_log(f"[HA][RESTORE][TP_LOOK_FAIL] {trade.symbol} ERR={e} — going on with the exit")
                if not trade.tp_gtt_id:
                    self._tell(trade, "orphan", (
                        f"Harbor is closing {trade.symbol} ({reason}) and could not read the target orders in Kite. "
                        f"If a target order for {trade.symbol} is still there afterwards, delete it."))
        return True

    def _entry_settled(self, side, trade, reason) -> bool:
        """The buy may still be working: cancel the rest of it before the exit, or it
        fills after the trade is closed. True = go on with what was bought."""
        for cancel in (True, False):
            info = self._buy_info(trade)
            if info is None:
                if self._others_lots(trade.symbol) == 0 and (self._own_lots(trade) or 0) >= trade.qty:
                    return True                  # the broker shows all of it: bought whole
                self._not_yet(side, trade, reason, "entry", (
                    f"Harbor wants out of {trade.symbol} ({reason}), but Zerodha's orders cannot be read, so the "
                    f"app cannot tell whether its buy order {trade.entry_order_id} is still working. Nothing was "
                    f"sent; it tries again every half minute. Check Kite."))
                return False
            st = str(info.get("status") or "").upper()
            if st == "COMPLETE" and float(info.get("avg_price") or 0) > 0:
                self._apply_confirmed_fill(side, trade.trade_id, trade.symbol, float(info["avg_price"]))
            if not st or st == "COMPLETE":
                return True                      # filled, or not in the book: the position decides
            if st in _DEAD_ORDER_STATUSES:
                return self._entry_dead_or_part(side, trade, st, info)
            if cancel:
                try:
                    self.executor.cancel_order(trade.entry_order_id)
                except Exception as e:
                    write_audit_log(f"[HA][RESTORE][ENTRY_CANCEL_FAIL] {trade.symbol} ERR={e}")
                time.sleep(1.0)                  # the book shows a cancel a moment later
        self._not_yet(side, trade, reason, "entry", (
            f"Harbor wants out of {trade.symbol} ({reason}), but its buy order {trade.entry_order_id} is still "
            f"working and could not be cancelled. Cancel it in Kite. The app tries again every half minute."))
        return False

    def _buy_info(self, trade):
        """How the buy stands (as get_order_fill); {} = the order book was read and does not
        have it; None = it could not be read (get_order_fill answers both the same)."""
        try:
            info = self.executor.get_order_fill(trade.entry_order_id) or {}
        except Exception:
            info = {}
        if info.get("status") or self._day(trade.entry_time) < self._day(time.time()):
            return info                          # an order lives one day: an older one works no more
        try:
            book = self.executor.get_orders()
            if book is None or (not book and self._session_missing()):
                return None
        except Exception:
            return None
        o = next((x for x in book if str(x.get("order_id")) == str(trade.entry_order_id)), None)
        return {} if o is None else {"status": o.get("status"), "avg_price": o.get("average_price"),
                                     "filled_qty": o.get("filled_quantity")}

    def _entry_dead_or_part(self, side, trade, status, info) -> bool:
        """A buy that ended without filling whole. True = some lots were bought: kept."""
        got = int(info.get("filled_qty") or 0)
        if got <= 0:
            self._handle_dead_entry(side, trade.trade_id, trade.symbol, status)
            return False
        if got < trade.qty:
            self._tell(trade, "part", (
                f"Harbor's buy of {trade.symbol} ended {status} with {got} of {trade.qty} bought. The app watches "
                f"and closes the {got}. The trade's row still says {trade.qty}, so its profit in the app will be "
                f"wrong: use Kite's figure."))
            trade.qty = got
        return True

    def resume_restored(self) -> None:
        """What a restart cut short, for each restored trade: a sell sent just before it,
        the buy's fill, the target order. Every 30 s."""
        if self.executor is None or not any(t.restored for t in list(self._live.values())):
            return
        if not self._resume_lock.acquire(blocking=False):
            return
        try:
            for side, trade in list(self._live.items()):
                if not trade.restored or side in self._exit_halted:
                    continue
                lock = self._side_locks.setdefault(side, threading.Lock())
                if not lock.acquire(blocking=False):
                    continue                     # an exit of this side is running
                try:
                    self._resume_one(side, trade)
                except Exception as e:
                    write_audit_log(f"[HA][RESTORE][RESUME_ERR] {trade.symbol} ERR={e!r}")
                finally:
                    lock.release()
        finally:
            self._resume_lock.release()

    def _resume_one(self, side, trade) -> None:
        if self._live.get(side) is not trade or not self._prior_exit_checked(side, trade) or trade.exit_working:
            return
        if not trade.fill_confirmed:
            info = self.executor.get_order_fill(trade.entry_order_id) or {}
            st, avg = str(info.get("status") or "").upper(), float(info.get("avg_price") or 0)
            if st in _DEAD_ORDER_STATUSES and not self._entry_dead_or_part(side, trade, st, info):
                return
            if (st == "COMPLETE" or st in _DEAD_ORDER_STATUSES) and avg > 0:
                self._apply_confirmed_fill(side, trade.trade_id, trade.symbol, avg)
            elif not st and self._day(trade.entry_time) < self._day(time.time()):
                # Bought on an earlier day: today's book cannot have the order. The
                # position decides; the price stays the estimate it was recorded with.
                own = self._own_lots(trade)
                if own is None:
                    return
                if own <= 0:
                    self._tell(trade, "notheld", second=True, message=(
                        f"Harbor's trade in {trade.symbol} from an earlier day is still open in the app, but Kite "
                        f"does not show its lots. No order is sent. Check Kite's order history for that day."))
                    return
                trade.fill_confirmed = True
                self._tell(trade, "price", (
                    f"Harbor's {trade.symbol} was bought on an earlier day and its fill was never read. The lots "
                    f"are in Kite, so the app watches them; the entry price {trade.entry_price:.2f} is only the "
                    f"order's limit."), severity="warning", page=False)
            elif time.time() - trade.entry_time > _ENTRY_FILL_CONFIRM_CAP_S:
                self._tell(trade, "unfilled", (
                    f"Harbor's buy order {trade.entry_order_id} for {trade.symbol} is not confirmed filled "
                    f"(status {st or 'not readable'}). The app keeps looking. Check the order in Kite."),
                    severity="warning", page=False)
        if trade.fill_confirmed and trade.tp_todo and not trade.exit_wanted:
            self._restore_tp(side, trade)

    def _find_tp(self, trade):
        """The broker's target order of this trade: the one written down if it is still there
        (the exit cancels it before it sells; it may be deleted in Kite), else one the app
        has not written down, else None. Raises when the list cannot be read."""
        want = round(round(trade.tp_price / 0.05) * 0.05, 2)
        gtts = _BT.gtts_strict(self.executor)
        if any(str(g.get("id")) == str(trade.tp_gtt_id) and g.get("status") in ("active", "triggered") for g in gtts):
            return trade.tp_gtt_id
        for g in gtts:
            c, o = g.get("condition") or {}, (g.get("orders") or [{}])
            vals = c.get("trigger_values") or g.get("trigger_values") or []
            if (str(c.get("tradingsymbol") or g.get("tradingsymbol") or "") == trade.symbol
                    and len(o) == 1 and len(vals) <= 1 and (not vals or abs(float(vals[0]) - want) < 0.03)
                    and str(o[0].get("transaction_type") or "").upper() == "SELL"
                    and int(o[0].get("quantity") or 0) == trade.qty
                    and (g.get("status") == "active" or (
                        g.get("status") == "triggered" and self._gtt_since(g, trade.entry_time)))):
                return str(g.get("id"))
        return None

    def _link_tp(self, trade, gid, found=True) -> None:
        same, trade.tp_gtt_id, trade.tp_todo = gid == trade.tp_gtt_id, gid, False
        if same:
            return
        write_audit_log(f"[HA][RESTORE][TP_GTT] {trade.symbol} tp={trade.tp_price} gtt_id={gid} — "
                        + ("found at the broker, linked, not placed again" if found else "placed"))
        try:
            update_gtt(trade_id=trade.trade_id, gtt_id=gid)
        except Exception as e:
            write_audit_log(f"[HA][RESTORE][TP_GTT_LINK_FAIL] {trade.symbol} gtt={gid} ERR={e}")

    def _restore_tp(self, side, trade) -> None:
        """The target order of a restored trade: link the one the broker has, else place
        one, only for lots the broker shows. Nothing while either cannot be read."""
        try:
            gid = self._find_tp(trade)
        except Exception as e:
            write_audit_log(f"[HA][RESTORE][TP_WAITS] {trade.symbol} ERR={e} — target orders not readable")
            return
        if gid is not None:
            self._link_tp(trade, gid)
            return
        lost = trade.tp_gtt_id
        own = self._own_lots(trade)
        if own is None:
            return
        if own <= 0:
            self._tell(trade, "notheld", second=True, message=(
                f"Harbor's trade in {trade.symbol} is open in the app, but Kite does not show its lots. No target "
                f"order was placed and nothing is sold. Check Kite."))
            return
        try:
            gid = str(self.executor.place_gtt_tp_only_long(
                symbol=trade.symbol, qty=min(own, trade.qty), tp_price=trade.tp_price,
                last_price=LTPStore.get(trade.symbol) or None))
        except Exception as e:
            write_audit_log(f"[HA][RESTORE][TP_GTT_FAIL] {trade.symbol} ERR={e} — tried again")
            self._tell(trade, "tp", (
                f"Harbor's target order for {trade.symbol} could not be placed after the restart ({e}). The stop "
                f"and the close at the day's end are watched by the app, which tries again every half minute."),
                severity="warning", page=False)
            return
        self._link_tp(trade, gid, found=False)
        if lost:
            self._tell(trade, "again", (
                f"Harbor's target order for {trade.symbol} was no longer at Zerodha after the restart. The app has "
                f"placed it again at {trade.tp_price:.2f}."), severity="warning", page=False)

    @staticmethod
    def _gtt_since(g, ts) -> bool:
        try:
            v = g.get("created_at")
            d = v if isinstance(v, datetime) else datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")
            return (d if d.tzinfo else d.replace(tzinfo=_IST)).timestamp() >= float(ts) - 5
        except Exception:
            return False

    def _take_fired_tp(self, side, trade, gtt_id, sell_qty, reason) -> Optional[int]:
        """The target order had already fired when the exit went to cancel it: its order
        is the closing order. Returns what is left to sell; 0 = nothing; None = nothing may
        be sent before the broker can be read."""
        if not self._tp_fired(gtt_id):
            return sell_qty
        oids = own = None
        try:
            for wait in (2.0, 0.0):               # Kite names the order a moment after it fires
                gtts, book = _BT.gtts_strict(self.executor), self.executor.get_orders()
                if book is None or (not book and self._session_missing()):
                    raise RuntimeError("order book unreadable")
                seen = SimpleNamespace(get_gtts_or_none=lambda: gtts, get_orders=lambda: book)
                oids = _BT.fired_gtt_orders(seen, gtt_id, symbol=trade.symbol, short=False,
                                            qtys=[trade.qty, sell_qty])
                if oids:
                    break
                time.sleep(wait)
            own = None if oids else self._own_lots(trade)
        except Exception as e:
            write_audit_log(f"[HA][LIVE][TP_FIRED_READ_FAIL] {trade.symbol} gtt={gtt_id} ERR={e}")
        if not oids and own is None:
            self._not_yet(side, trade, reason, "fired", (
                f"Harbor wants to sell {trade.symbol} ({reason}), but its target order {gtt_id} has fired and the "
                f"app cannot read what became of it. No second sell is sent; it looks again every half minute. "
                f"Check the orders in Kite."))
            return None
        trade.tp_gtt_id = None                    # spent: from here its own order counts
        if not oids:                              # fired, and no order of it works: what is still held?
            return max(0, min(own, sell_qty))
        _BT.claim_orders(oids)
        for oid in oids:
            try:
                info = self.executor.get_order_fill(oid) or {}
            except Exception:
                info = {}                         # drive_exit_order asks again, and says UNRESOLVED
            st = str(info.get("status") or "").upper()
            if st == "COMPLETE" or st in _DEAD_ORDER_STATUSES:
                r = DriveResult("FILLED" if st == "COMPLETE" else "DEAD", str(oid),
                                float(info.get("avg_price") or 0), int(info.get("filled_qty") or 0), st, "")
            else:
                r = drive_exit_order(
                    self.executor, oid, symbol=trade.symbol, side="SELL", chase_s=0, poll_s=_EXIT_POLL_S,
                    settle_s=_EXIT_SETTLE_S, repeg=False, log=write_audit_log, sleep=time.sleep, clock=time.time)
            write_audit_log(f"[HA][LIVE][TP_FIRED] {trade.symbol} gtt={gtt_id} order={oid} → {r.outcome} "
                            f"filled={r.filled_qty} — it is the closing order")
            if r.outcome == "UNRESOLVED":
                self._take_exit_result(side, trade, "GTT_TP", r, trade.qty, trade.tp_price)
                return 0
            if int(r.filled_qty or 0) > 0:
                trade.exit_fills.append((int(r.filled_qty), float(r.avg_price or 0) or trade.tp_price))
            if self._exit_remaining(trade) <= 0:
                self._book_live_exit(side, trade, "GTT_TP", oid, trade.tp_price)
                return 0
        return min(sell_qty, self._exit_remaining(trade))
    # ── HA_RESTART_20261225 END ──

    # ── PAPER force-exit (used by EOD / MTM square-off) ───────────

    def _squareoff_paper(self, reason: str = "EOD_SQUARE_OFF") -> int:
        """
        Force-close every OPEN paper trade for this strategy (both sides), then
        clear signal-engine flags. Returns the count closed.

        This is what makes EOD / MTM square-off actually CLOSE a paper position
        instead of only clearing in-memory flags (which left the row OPEN and
        made the MTM guard re-fire every cycle).
        """
        closed = 0
        for side in ("CE", "PE"):
            try:
                open_trades = get_open_paper_trades_by_side(
                    strategy_name=self.strategy_id,
                    side=side,
                )
            except Exception as e:
                write_audit_log(f"[HA][PAPER][EOD_FETCH_ERR] side={side} ERR={e}")
                open_trades = []

            for t in open_trades:
                try:
                    PaperTradeRecorder.force_exit(
                        paper_trade_id=t["paper_trade_id"],
                        strategy_id=self.strategy_id,
                        symbol=t["symbol"],
                        reason=reason,
                    )
                    closed += 1
                    write_audit_log(
                        f"[HA][PAPER][EOD_CLOSE] {t['symbol']} side={side} "
                        f"id={t['paper_trade_id']} reason={reason}"
                    )
                except Exception as e:
                    write_audit_log(
                        f"[HA][PAPER][EOD_CLOSE_ERR] id={t.get('paper_trade_id')} ERR={e}"
                    )

            # Clear the signal-engine in-trade flag for the side regardless.
            if side in self._live:       # ── HA_RESTART_20261225 ── …not of an open LIVE trade
                continue
            try:
                self.signal_engine.notify_exit(side)
            except Exception:
                pass

        # ── GLOBAL_ARB_GATE BEGIN ── EOD/MTM closed paper positions; release.
        self.clear_pending()
        # ── GLOBAL_ARB_GATE END ──
        return closed

    # ── EOD square-off ────────────────────────────────────────────

    def eod_squareoff(self):
        """
        End-of-day / MTM square-off. Routes by what is actually open.

        PAPER (or OFF with no live trade): force-CLOSE open paper trades, then
        clear flags. (Previously this only cleared flags and left the paper
        position OPEN — so the MTM guard re-fired every ~3s forever.)

        LIVE (or OFF with a live trade): exit each live side via _exit_live.
        ── HA_RESTART_20261225 ── (DEF-295) an open LIVE trade is closed in PAPER too.
        """
        mode = self._mode()

        if mode == "PAPER" or (mode == "OFF" and not self._live):
            closed = self._squareoff_paper(reason="EOD_SQUARE_OFF")
            write_audit_log(
                f"[HA][{mode}][EOD] Paper square-off complete "
                f"— {closed} trade(s) closed, signal flags cleared"
            )
            if not self._live:           # ── HA_RESTART_20261225 ──
                return

        for side in list(self._live.keys()):
            write_audit_log(f"[HA][LIVE][EOD] Closing {side}")
            try:
                self._exit_live(side, "EOD_SQUARE_OFF")
            except Exception as e:
                write_audit_log(
                    f"[HA][LIVE][EOD_FAIL] side={side} ERR={repr(e)}"
                )