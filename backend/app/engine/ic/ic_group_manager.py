# backend/app/engine/ic/ic_group_manager.py
#
# IC (shared V1/V2) — Group Manager (live + paper) — IC_V2 SEMANTICS available
# per config (2026-07-26 lock); IC_SPLIT 2026-08-04: one instance per strategy.
# ============================================================================
# Modeled on scalp_v2_group_manager.py (single authoritative close path,
# GTT cancel-verified-before-flatten, REST-primary price resolution, backstop
# handoff ownership rule). The strategy STATE MACHINE lives in
# ic_live_core.GroupCore — this class only does I/O around it.
# Decisions D1–D9 locked 2026-07-06; IC_V2 amendment DA1–DA6 + first-candle
# rule locked 2026-07-26.
#
# ENTRY MODEL: one scheduled entry per day at entry_time (09:18) on the
#   engine's thread; synchronous slice-by-slice fill confirm; D2 wings-first;
#   D6 all-or-unwind. UNCHANGED by the IC_V2 amendment.
#
# ── IC_V2 SEMANTICS OWNED HERE ─────────────────────────────────────────────
#   MTC (D2=a)   : on a short's confirmed stop fill, the partner re-pin is
#     SCHEDULED at fill+60s (_pending_mtc). Until activation the partner
#     keeps its ORIGINAL SL GTT — protected throughout. At activation,
#     core.mtc_activation_decision() decides REPIN (cancel-verified partner
#     GTTs first — two armed BUYs on one short would fill 2× and leave us
#     LONG — then place the cost-stop GTT) or MARKET_OUT (LTP at/through
#     cost, or unknown). Deviation ladder unchanged from D5:
#       cancel unverified → keep ORIGINAL SL + CRITICAL (never market-out
#       against an armed GTT); cancels ok but placement fails → UNPROTECTED
#       → MARKET_OUT immediately.
#   ADJ_ON_MTC   : any short stop exit with reason SL *or* MTC_COST arms an
#     adjustment BUY on the same option type (_pending_adjust), activating
#     adjust_delay_s later. Strike selected AT ACTIVATION from a fresh chain
#     snapshot (DA3): highest premium <= adjust.premium_max, FAIL CLOSED.
#     Activation past ADJ_CUTOFF_HM is DROPPED (the backtest's C2/b "no
#     candle at the activation minute" analog). Adjustment legs get their
#     own SL/TP protection (sell-side GTT for the long) and can carry.
#   ONE_NIGHT_MAX: exit_mode "NEXT_OPEN". Session end on a non-expiry entry
#     day → commit_carry(): DA5 assert, persist snapshot (ic_carry_store),
#     legs stay open in memory, GTTs stay armed at the broker overnight
#     (D3: broker-side protection is exactly what an overnight hold needs —
#     the app/machine is likely asleep). NRML product → legally holdable.
#   CARRY MORNING (first-candle rule): pre-market (before 09:15) every
#     carried leg's GTTs are cancel-verified (premarket_cancel_gtts) so
#     nothing can fire inside 09:15–09:16. From next_open_time (09:16) the
#     morning_square_off() retry loop is the SOLE exit executor — market
#     orders, STRICT mode (an order failure leaves the leg OPEN for the next
#     retry, unlike the legacy EOD path), shorts first. GTTs are NEVER
#     re-armed while the retry loop runs: an armed buy-back GTT concurrent
#     with market-close retries is the double-buy accidental-long hazard.
#   EXPIRY SCOPING (DA5): the 15:28 square-off closes ONLY legs entered
#     TODAY whose expiry is TODAY (expiry_square_off). A leg carried INTO
#     its expiry day was already closed at 09:16.
#   ADJ_ONLY     : the condor legs run as PHANTOMS — full state machine
#     (SLs fire, MTC re-pins, adjustments arm on the identical timeline)
#     but no broker orders, no GTTs, no DB rows. Only ·ADJ legs are booked
#     (paper row or live orders per mode). Backtest parity: the runner's
#     core_legs_suppressed behavior.
#
# D7 latch: unchanged (persisted, set BEFORE the first order). PLUS the
#   open-book gate: an active group (incl. a restored carry) blocks entry.
# D8 margin guard: unchanged (advisory-fail-open).
# D9 paper: unchanged — paper legs run this exact class.
# IC_GROUPING: unchanged; adjustment legs share the condor's group_id with
#   trade_class "<src>A" so the Analytics CondorCard shows them in-context.
# ISOLATION: owns only its OWN strategy_id's state. BB/HA/SCALP/PST/TMA untouched.
# ============================================================================

import json
import os
import tempfile
import copy
import threading
import time
import uuid
from contextlib import nullcontext   # ── ACCOUNT_GUARD_20261224 ──
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.event_bus.audit_logger import write_audit_log
from app.config.strategy_loader import load_strategy_config
from app.config.global_loader import load_global_config
from app.risk.strategy_max_loss_guard import check_strategy_max_loss
from app.risk.risk_mtm_guard import is_day_blocked
from app.marketdata.ltp_store import LTPStore
from app.event_bus.inapp_events import record_alert
from app.db.trades_repo import insert_trade, close_trade
from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade
from app.api.telegram_api import (
    notify_trade_entry,
    notify_group_entry,          # ── GROUP_ENTRY ── one message per basket
    notify_sl_exit,
    notify_tp_exit,
    notify_manual_exit,
    notify_critical,
)

from app.engine.ic.ic_live_core import (
    GroupCore, LegCore, StrikePick, slice_qty, sl_price, tp_price,
    select_strike,
    G_OPEN, G_CLOSING, G_CLOSED, G_ABORTED,
    G_ENTERING,                    # ── ADJ_PART_FILL_20270102 ──
    L_OPEN, L_CLOSED, L_PENDING,   # ── IC4_ICEFIELD_20261211 ── L_PENDING: second-condor entry
    MTC_REPIN, MTC_MARKET_OUT, MTC_DELAY_S, ADJ_ARM_REASONS,
)
from app.engine.ic.ic_selection import ICSelection
# ── IC4_ICEFIELD_20261211 ── RSI hold helpers. ic_rsi has no app imports, so a
# stubbed package (test harnesses) loads the sibling file by path instead.
try:
    from app.engine.ic.ic_rsi import stretched as _rsi_stretched, minute_start as _minute_start
except ImportError:
    import importlib.util as _ilu
    _sp = _ilu.spec_from_file_location("_ic_rsi_local", str(Path(__file__).with_name("ic_rsi.py")))
    _icr = _ilu.module_from_spec(_sp)
    _sp.loader.exec_module(_icr)
    _rsi_stretched, _minute_start = _icr.stretched, _icr.minute_start
from app.engine.ic import ic_carry_store
# ── NO_ANSWER_20261228 ── an order the broker said neither yes nor no to. It has no app imports either, so the same way in a stubbed package
try:
    from app.execution import no_answer as _NA
except ImportError:
    import importlib.util as _ilu
    _sp = _ilu.spec_from_file_location("_no_answer_local", str(Path(__file__).resolve().parents[2] / "execution" / "no_answer.py"))
    _NA = _ilu.module_from_spec(_sp)
    _sp.loader.exec_module(_NA)


# ── BROKER_TRUTH_20261114 BEGIN ── shared broker-truth rules (strict reads,
# live ledger). Loaded by path when the package is stubbed (test harnesses);
# the path-loaded copy is shared with ic_gtt_monitor through sys.modules.
def _bt():
    global _BT
    try:
        return _BT
    except NameError:
        pass
    try:
        from app.execution import broker_truth as bt
    except Exception:
        import importlib.util
        import sys as _sys
        bt = _sys.modules.get("_broker_truth")
        if bt is None:
            spec = importlib.util.spec_from_file_location(
                "_broker_truth",
                Path(__file__).resolve().parents[2] / "execution" / "broker_truth.py")
            bt = importlib.util.module_from_spec(spec)
            _sys.modules["_broker_truth"] = bt
            spec.loader.exec_module(bt)
    _BT = bt
    return bt
# ── BROKER_TRUTH_20261114 END ──


# ── ACCOUNT_GUARD_20261224 ── (TD-338) "No new trades today"; a harness that
# stubs the `app` package has no such state
def _no_new_trades(sid: str, what: str, then: str = "") -> Optional[str]:
    try:
        from app.risk import account_guard as ag
    except ImportError:
        return None
    return ag.refuse(sid, what, then)


def _orders_through() -> None:
    """── ENTRY_ON_TIME_20270101 ── the next basket on this account need not wait for our messages (engine/entry_turn.py)"""
    try:
        from app.engine.entry_turn import orders_through
    except ImportError:
        return
    orders_through()


def _adjustment():
    try:
        from app.risk import account_guard as ag
    except ImportError:
        return nullcontext()
    return ag.adjustment()


# ── FILL_TRUTH_20261102 BEGIN ── shared exit-fill rule (app/execution/fill_pick.py),
# loaded by path when the app package is stubbed (standalone test harness).
def _fill_pick():
    global _FP
    try:
        return _FP
    except NameError:
        pass
    try:
        from app.execution import fill_pick as fp
    except Exception:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_fill_truth_fill_pick",
            Path(__file__).resolve().parents[2] / "execution" / "fill_pick.py")
        fp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fp)
    _FP = fp
    return fp
# ── FILL_TRUTH_20261102 END ──

IST = timezone(timedelta(minutes=330))    # house rule: fixed offset, no pytz

LTP_STALENESS_SEC = 30

# Synchronous entry fill confirmation. Protected limits at 09:18 fill in
# seconds; a leg that hasn't filled in 45s is dead for our purposes (D6).
_ENTRY_FILL_CAP_S       = 45
_ENTRY_FILL_POLL_S      = 0.3   # ── ENTRY_FAST_CONFIRM_20261109 ── was 2 s: wings and shorts are confirmed one after
                                #   another, so every leg waited up to 2 s past its fill
_DEAD_ORDER_STATUSES    = {"REJECTED", "CANCELLED", "LAPSED"}

# ── IC_EXIT_CONFIRM_20261026 ── live exits are DRIVEN to a confirmed fill
# (re-peg / cancel / confirm — app.execution.exit_order_driver). Before this,
# _flatten_live placed the exit and returned FLAT immediately: every live IC
# close was booked at LTP whether or not it filled, and a resting unfilled
# limit stayed working (the TMA_V2 2026-10-26 09:35 stray-fill shape).
try:
    from app.execution.exit_order_driver import drive_exit_order
except ImportError:      # harnesses that stub the `app` package: load by path
    import importlib.util as _ilu
    _sp = _ilu.spec_from_file_location(
        "_exit_order_driver",
        Path(__file__).resolve().parents[2] / "execution" / "exit_order_driver.py")
    _m = _ilu.module_from_spec(_sp)
    import sys as _sys
    _sys.modules["_exit_order_driver"] = _m      # dataclass needs it registered
    _sp.loader.exec_module(_m)
    drive_exit_order = _m.drive_exit_order
# ── WING_FAST_FILL_20261111 ── shared hedge-wing placement + fast confirm
try:
    from app.execution.wing_entry import place_wing, confirm_wing
except ImportError:      # harnesses that stub the `app` package: load by path
    import importlib.util as _ilu2
    _sp2 = _ilu2.spec_from_file_location(
        "_wing_entry", Path(__file__).resolve().parents[2] / "execution" / "wing_entry.py")
    _m2 = _ilu2.module_from_spec(_sp2)
    import sys as _sys2
    _sys2.modules["_wing_entry"] = _m2
    _sp2.loader.exec_module(_m2)
    place_wing, confirm_wing = _m2.place_wing, _m2.confirm_wing
_EXIT_CHASE_S           = 25      # per slice: re-peg window before cancel
_EXIT_REPEG_EVERY_S     = 4
_EXIT_RETRY_BACKOFF_S   = 20      # stuck leg: next attempt no sooner than this
_EXIT_REALERT_S         = 300     # stuck leg: re-page cadence

# ── IC_V2 ── adjustment activation cutoff (IST minutes-from-midnight).
# The backtest drops an adjustment whose activation minute has no candle
# (session candles end 15:29); live mirrors it with a clock cutoff.
ADJ_CUTOFF_MIN = 15 * 60 + 29

# ── IC_ADJ_CHAIN_RETRY_20261121 ── a chain snapshot that fails at activation
# (13 Nov 2026 10:46:40: one kite.quote ReadTimeout, 7 s) dropped the L1
# adjustment for good. The activation is re-queued through process_due (the
# engine loop never blocks) every ADJ_CHAIN_RETRY_S, up to ADJ_CHAIN_RETRIES
# more times, then dropped with the same alert as before (fail closed).
ADJ_CHAIN_RETRIES = 3
ADJ_CHAIN_RETRY_S = 5
# ── ADJ_PART_FILL_20270102 ── (DEF-446) an adjustment buy that is neither filled nor cancelled: asked again this often, until this minute
# of the day (the night's list of legs waits for it)
ADJ_FOLLOW_S = 5
ADJ_FOLLOW_UNTIL_MIN = 15 * 60 + 55
ADJ_HAND_WAIT_S = 60.0           # so long nobody can say what of a buy the user has sold already: then what is there for certain gets its stop order
ADJ_EXPIRED_MIN      = 15 * 60 + 30      # an option that expires today is traded until then

# ── IC2_HEDGE_FLAT_20261117 ── orphaned wings are sold only while the market
# takes orders (09:15–15:30 IST); outside it they stay for the morning close.
HEDGE_FLAT_FROM_MIN  = 9 * 60 + 15
HEDGE_FLAT_UNTIL_MIN = 15 * 60 + 30

STATE_DIR  = Path.home() / ".scalp-app" / "state"


# ── IC_SPLIT (2026-08-04) ── the manager is INSTANTIATED PER STRATEGY
# ("IC_V1" | "IC_V2"); every persisted artifact (latch/carry/session), DB
# row and alert is scoped by self.strategy_id. No module-level identity.
def _latch_path(strategy_id: str) -> Path:
    return STATE_DIR / f"{strategy_id}_day_latch.json"

DEFAULT_LEGS = [
    {"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 24, "premium_max": 85,
     "sl_val": 42, "sl_mode": "pct", "tp_val": 0, "tp_mode": "pct",
     "mtc_other_on_sl": True, "mtc_partner": "L2"},
    {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 24, "premium_max": 85,
     "sl_val": 42, "sl_mode": "pct", "tp_val": 0, "tp_mode": "pct",
     "mtc_other_on_sl": True, "mtc_partner": "L1"},
    {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": 24, "premium_max": 4,
     "sl_val": 0, "sl_mode": "pct", "tp_val": 0, "tp_mode": "pct",
     "mtc_other_on_sl": False, "mtc_partner": None},
    {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": 24, "premium_max": 4,
     "sl_val": 0, "sl_mode": "pct", "tp_val": 0, "tp_mode": "pct",
     "mtc_other_on_sl": False, "mtc_partner": None},
]

# Backtest DEFAULT_ADJUST parity (backtest_ic_runner.py)
DEFAULT_ADJUST = {
    "L1": {"enabled": True, "lots": 24, "premium_max": 85,
           "sl_val": 25, "sl_mode": "pct", "tp_val": 0, "tp_mode": "pct"},
    "L2": {"enabled": True, "lots": 24, "premium_max": 85,
           "sl_val": 25, "sl_mode": "pct", "tp_val": 0, "tp_mode": "pct"},
}


def _now_ist() -> datetime:
    return datetime.now(IST)


def _min_of_day(dt: datetime) -> int:
    return dt.hour * 60 + dt.minute


class ICGroupManager:

    def __init__(self, strategy_id: str, executor=None,
                 ltp_resolver: Optional[Callable] = None,
                 chain_provider: Optional[Callable] = None):
        """
        strategy_id    : "IC_V1" | "IC_V2" — REQUIRED, no default: silently
                         misrouting a condor between instances is the exact
                         failure this parameter exists to prevent (IC_SPLIT).
        executor       : ZerodhaOrderExecutor (None in pure-paper startup).
        ltp_resolver   : callable(symbol)->float|None. REST-primary.
        chain_provider : callable()->(expiry, ce_cands, pe_cands, tokens) —
                         fresh weekly-chain snapshot for adjustment strike
                         selection at activation time (DA3). Injected by the
                         runtime/engine; None → adjustments alert + drop.
        """
        self.strategy_id     = str(strategy_id)
        self.executor        = executor
        self._ltp_resolver   = ltp_resolver
        self._chain_provider = chain_provider
        self._core: Optional[GroupCore] = None
        self._rt: Dict[str, dict] = {}     # leg_id -> runtime extras
        self._paper = True
        self._mutex = threading.RLock()
        # ── IC2_HEDGE_RACE_20261119 ── short stop paths still running (between
        # the leg turning CLOSED and its MTC / adjustment being scheduled).
        # The hedge-flat check must not sell the wings inside that window.
        self._stop_inflight = 0
        self._stuck: set = set()           # ── STUCK_STOP_20270101 ── ids of stop orders that a forced close had to leave at the broker (_stuck_stops)
        self._sleep, self._clock = time.sleep, time.time   # ── IC_EXIT_CONFIRM_20261026 ── test-injectable
        self._entry_lock = threading.Lock()
        # ── IC_GROUPING ── per-condor key shared by all legs (incl. ·ADJ).
        self._group_id: Optional[str] = None
        # ── BROKER_TRUTH_20261114 ── tell the other strategies what we hold
        try:
            _bt().LEDGER.register(self.strategy_id, self._ledger_view)
            # ── GTT_KILL_LIST_20261115 ── GTTs of closed legs still to cancel
            self._gtt_kill = _bt().GttKillList(self.strategy_id)
            _bt().LEDGER.register_stops(self.strategy_id, self._stuck_stops)     # ── STUCK_STOP_20270101 ── …and those of legs that are being closed
        except Exception as _e:
            write_audit_log(f"[IC][{self.strategy_id}][LEDGER] register failed {_e!r}")
        # ── IC_V2 ── phantom condor (ADJ_ONLY)
        self._adjust_only = False
        # ── IC_PAPER_FALLBACK_20261103 ── LIVE entry refused on margin in
        # PAPER_LIVE → today's group runs PAPER-only at the paper twin's size
        self._paper_fallback = False
        self._last_margin: Optional[tuple] = None   # (required, available) of the last check
        # ── IC_V2 ── scheduled actions (intraday only; DROPPED at carry
        # commit — backtest parity: pending re-pins/adjustments do not
        # survive the session).
        self._pending_mtc:    Dict[str, int] = {}   # partner_id -> activate_ts
        self._pending_adjust: Dict[str, int] = {}   # src_leg_id -> activate_ts
        self._adj_chain_tries: Dict[str, int] = {}  # ── IC_ADJ_CHAIN_RETRY_20261121 ── src -> failed snapshots
        self._adj_open: Dict[str, dict] = {}        # ── ADJ_PART_FILL_20270102 ── src -> the buy that is out, or whose end nobody knows yet
        self._adj_lock = threading.RLock()          # (held while bought units join: with their stop order and their row, in one piece)
        self._forced = 0                            # (how often everything was closed: nothing is bought on a decision from before that)
        self._closing_reason: Optional[str] = None  # (set by a forced close; saved with the session)
        self._second_out = False                    # (the orders of the second condor are going out)
        # ── IC4_ICEFIELD_20261211 ── set by the engine at entry: why no
        # adjustment may be armed today (NIFTY opened down more than
        # adjust_open_drop_pct), None = adjustments allowed.
        self._adj_open_drop: Optional[str] = None
        # ── CONTRACT_LIST_20261229 ── (DEF-402) the verdict above is not final yet: the last candle before the entry is still
        # to be read. {"entry_ts": …, "pct": …}, None = final.
        self._open_drop_check: Optional[dict] = None
        # ── IC_V2 ── carry lifecycle
        self._carry_committed = False   # this session committed a carry
        self._carry_entry_date: Optional[str] = None   # "YYYY-MM-DD" of the
                                        # carried legs' entry day — the 09:16
                                        # close is legal only STRICTLY AFTER it
        # ── IC4_ICEFIELD_20261211 ── Icefield: H (second condor) + R (RSI hold)
        self._rsi_provider: Optional[Callable] = None   # candle ts -> NIFTY RSI | None
        self._second: Optional[dict] = None             # {"due": ts} while H waits
        self._second_done: Optional[str] = None         # IST date H was decided
        self._carry_hold = False        # engine-set: suppress carried-leg
                                        # tick exits before next_open (first-
                                        # candle rule; engine also gates)

    def attach_executor(self, executor):
        self.executor = executor

    def attach_ltp_resolver(self, fn):
        self._ltp_resolver = fn

    def attach_chain_provider(self, fn):
        self._chain_provider = fn

    def attach_rsi_provider(self, fn):          # ── IC4_ICEFIELD_20261211 ──
        self._rsi_provider = fn

    def set_carry_hold(self, hold: bool):
        self._carry_hold = bool(hold)

    # ==================================================================
    # CONFIG
    # ==================================================================

    def _cfg(self) -> dict:
        try:
            return load_strategy_config(self.strategy_id) or {}
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][CFG_READ_FAIL] {e} — using safe defaults")
            return {}

    def _cfg_order(self) -> Optional[dict]:
        """── ENTRY_ON_TIME_20270101 ── (DEF-459) the settings that give a later order of the day its size (adjustment buy, second condor).
        None = they cannot be read at this moment: _cfg() then gives the built-in ones, 10 lots, without a word."""
        cfg = self._cfg()
        try:
            from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS, load_strategy_config_ex
        except ImportError:
            return cfg
        if cfg and cfg != DEFAULT_STRATEGY_CONFIGS.get(self.strategy_id):
            return cfg
        cfg, unread = load_strategy_config_ex(self.strategy_id)        # the built-in ones: the user's own, or a file that cannot be read?
        return None if unread else cfg

    def _legs_cfg(self, cfg) -> List[dict]:
        legs = cfg.get("legs") or DEFAULT_LEGS
        return [dict(l) for l in legs]

    def _lot_size(self, cfg) -> int:
        return int(cfg.get("quantity", {}).get("lot_size", 65))

    def _freeze_qty(self, cfg) -> int:
        return int(cfg.get("freeze_qty", 1800))

    def _place_oco(self, **kw):
        """── OCO_STOP_BUFFER_20261116 ── DEF-035: the stop leg of a stop+target
        GTT uses the configured buffer. An executor that does not take
        limit_buffer (other brokers, older fakes) places it as before."""
        try:
            return self.executor.place_gtt_oco(**kw)
        except TypeError as e:
            if "limit_buffer" not in str(e) or "limit_buffer" not in kw:
                raise
            kw.pop("limit_buffer")
            return self.executor.place_gtt_oco(**kw)

    def _gtt_buffer(self, cfg) -> float:
        """SL-GTT limit buffer multiplier (gap defence layer 1). Default 5%
        — the pre-amendment 0.3% factor fails on any fast move."""
        pct = float(cfg.get("gtt_limit_buffer_pct", 5) or 5)
        return 1.0 + max(0.0, pct) / 100.0

    def _adjust_enabled(self, cfg) -> bool:
        return bool(cfg.get("adjust_on_sl", False))

    # ── IC4_ICEFIELD_20261211 BEGIN ── Icefield (IC_V4) settings; absent = off (IC_V1/IC_V2)
    @staticmethod
    def _hm_min(v, default: str) -> int:
        t = str(v or default)
        try:
            return int(t[:2]) * 60 + int(t[3:5])
        except (TypeError, ValueError):
            return int(default[:2]) * 60 + int(default[3:5])

    def _rsi_hold_cfg(self, cfg) -> Optional[dict]:
        r = cfg.get("rsi_hold") or {}
        if not r.get("enabled"):
            return None
        return {"level": float(r.get("rsi_level", 70) or 70),
                "backstop_pct": float(r.get("backstop_pct", 55) or 55),
                "from_min": self._hm_min(r.get("from_time"), "09:30"),
                "restore": bool(r.get("restore", True))}

    def _second_cfg(self, cfg) -> Optional[dict]:
        c = cfg.get("second_condor") or {}
        if not c.get("enabled"):
            return None
        if str(cfg.get("exit_mode", "NEXT_OPEN") or "NEXT_OPEN").upper() != "NEXT_OPEN":
            return None
        return {"delay_s": int(float(c.get("delay_min", 30) or 0) * 60),
                "cutoff_min": self._hm_min(c.get("cutoff"), "14:00")}

    @staticmethod
    def _is_second(leg) -> bool:
        return (not leg.is_adjust) and leg.leg_id.endswith("N")
    # ── IC4_ICEFIELD_20261211 END ──

    # ── IC2_HEDGE_FLAT_20261117 ── default ON for the carry model (IC_V2);
    # IC_V1 (EOD) keeps its wings to the daily square-off unless set.
    def _hedge_flat_enabled(self, cfg) -> bool:
        v = cfg.get("hedge_close_when_flat")
        if v is None:
            return str(cfg.get("exit_mode", "NEXT_OPEN") or "NEXT_OPEN").upper() == "NEXT_OPEN"
        return bool(v)

    # ── IC4_ICEFIELD_20261211 ──
    def set_open_drop_block(self, reason: Optional[str]) -> None:
        """Engine, at each entry attempt: a reason string = no adjustment
        buys for today's condor; None = adjustments as configured."""
        self._adj_open_drop = str(reason) if reason else None
        self._open_drop_check = None                 # ── CONTRACT_LIST_20261229 ──

    # ── CONTRACT_LIST_20261229 ── (DEF-402)
    def await_open_drop(self, check: dict) -> None:
        """The verdict just set comes from the price at entry. Until the engine has read the last candle before the entry, a
        stop arms its adjustment and the second condor as usual, and neither opens: process_due holds them for the final one."""
        self._open_drop_check = dict(check)

    def open_drop_check(self) -> Optional[dict]:
        return self._open_drop_check

    def settle_open_drop(self, reason: Optional[str]) -> None:
        """The final verdict of the day, kept over a restart."""
        self.set_open_drop_block(reason)
        self._persist_session()

    def settle_open_drop_as_is(self) -> Optional[str]:
        """The candle cannot be had: the first verdict becomes the final one."""
        self.settle_open_drop(self._adj_open_drop)
        return self._adj_open_drop

    def _adjust_delay_s(self, cfg) -> int:
        return int(cfg.get("adjust_delay_s", 60) or 60)

    def _adjust_cfg_for(self, cfg, src_leg_id: str) -> Optional[dict]:
        raw = cfg.get("adjust") or (DEFAULT_ADJUST if self._adjust_enabled(cfg) else {})
        a = raw.get(src_leg_id)
        if not a:
            return None
        if not bool(a.get("enabled", True)) or int(a.get("lots") or 0) <= 0:
            return None
        return dict(a)

    # ── IC_GROUPING ── mint one condor key per entry ──────────────────
    def _new_group_id(self) -> str:
        return f"IC-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}"

    # ==================================================================
    # D7 — persisted one-entry-per-day latch
    # ==================================================================

    def _latch_today(self) -> bool:
        try:
            lp = _latch_path(self.strategy_id)
            if not lp.exists():
                return False
            d = json.loads(lp.read_text())
            return d.get("date") == datetime.now().strftime("%Y-%m-%d")
        except Exception as e:
            # Unreadable latch: FAIL CLOSED (assume entered).
            write_audit_log(f"[IC][{self.strategy_id}][LATCH_READ_FAIL] {e} — assuming ENTERED")
            return True

    def _set_latch(self, mode: str):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({
            "date": datetime.now().strftime("%Y-%m-%d"),
            "entered_at": datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
        })
        fd, tmp = tempfile.mkstemp(dir=str(STATE_DIR),
                                   prefix=f".{self.strategy_id.lower()}_latch_")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, _latch_path(self.strategy_id))
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][LATCH_WRITE_FAIL] {e}")
            try:
                os.unlink(tmp)
            except Exception:
                pass

    # ==================================================================
    # ENTRY — called by ic_engine at entry_time on a dedicated thread
    # ==================================================================

    def _entry_reservation(self, selection) -> Dict[str, int]:
        """── RESERVE_SIGNED_20261115 ── the contracts this entry will hold,
        signed (short negative) with their real quantity. It used to reserve
        +1 for every leg: during the entry another strategy saw Icarus's
        SHORTS as longs — opposite-side avoidance then let it BUY them and
        stopped it selling them, and the quantities were wrong."""
        out: Dict[str, int] = {}
        picks = selection.picks or {}
        try:
            cfg = self._cfg()
            lot = self._lot_size(cfg)
            for lc in self._legs_cfg(cfg):
                p = picks.get(lc.get("id"))
                if p is None or not getattr(p, "symbol", None) or int(lc.get("lots", 0)) <= 0:
                    continue
                q = int(lc["lots"]) * lot
                out[p.symbol] = out.get(p.symbol, 0) + (-q if str(lc.get("action")).upper() == "SELL" else q)
        except Exception:
            out = {}
        for p in picks.values():                 # a leg the config does not describe: still shared
            s = getattr(p, "symbol", None)
            if s and s not in out:
                out[s] = 1
        return out

    # ── OPEN_GUARD_20261217 BEGIN ── the account-wide rule for opening legs
    def og_entry_skip(self, mode: str):
        """LIVE: (skip(symbol, action), None) for select_ic_strikes — a
        contract held on the other side on this account (any strategy, this
        one included) is left out — or (None, why) when holdings cannot be
        read (never opened blind). Paper: (None, None), the backtest's pick."""
        self.og_refused = None
        self._og_lost = set()
        if str(mode).upper() != "LIVE":
            return None, None
        bt, sid, lost = _bt(), self.strategy_id, self._og_lost
        why = bt.open_block("", sid, "BUY")
        if bt.is_unknown(why):
            bt.open_refused(sid, "OPEN", "", why, where="condor entry — retried inside the grace window")
            return None, why
        said = set()

        def skip(sym, action):
            if sym in lost:
                return True
            why = bt.open_block(sym, sid, action)
            if why and "old stop order" in str(why) and why not in said:          # ── OWN_STOP_20270102 ── the log says why it is not the rule's strike
                said.add(why)
                write_audit_log(f"[IC][{sid}][OPEN_GUARD] {sym} left out of the choice — {why}")
            return bool(why)
        return skip, None

    def og_lose(self, symbol: str) -> None:
        """A contract another strategy claimed in the same instant: left out
        of the next selection."""
        getattr(self, "_og_lost", set()).add(str(symbol))
        write_audit_log(f"[IC][{self.strategy_id}][OPEN_GUARD] {symbol} taken in the same "
                        f"instant — selecting around it")

    def _og_legs(self, picks: Dict[str, object], cfg=None):
        """[(symbol, action, qty)] of an entry's picks {leg id: pick}."""
        out = []
        try:
            cfg = cfg or self._cfg()
            lot = self._lot_size(cfg)
            acts = {lc.get("id"): (str(lc.get("action")).upper(), int(lc.get("lots", 0)) * lot)
                    for lc in self._legs_cfg(cfg)}
        except Exception:
            acts = {}
        for lid, p in (picks or {}).items():
            s = getattr(p, "symbol", None)
            a, q = acts.get(lid) or (None, 0)
            if s and a in ("BUY", "SELL"):      # a leg the config does not describe: the order layer checks it
                out.append((s, a, q))
        return out
    # ── OPEN_GUARD_20261217 END ──

    def enter_day(self, selection: ICSelection, *, mode: str) -> bool:
        if not self._entry_lock.acquire(blocking=False):
            write_audit_log(f"[IC][{self.strategy_id}][ENTRY] re-entrant call blocked")
            return False
        try:
            self._unwind_report = None                     # ── IC_ENTRY_FAIL_REPORT_20261105 ──
            # ── OPEN_GUARD_20261217 ── LIVE: every contract of the condor is
            # claimed at once before the first order; a refusal sends nothing
            # (og_refused tells the engine to select around it / retry)
            self.og_refused = None
            if str(mode).upper() == "LIVE" and getattr(selection, "ok", False):
                _why, _sym = _bt().open_claim_legs(self.strategy_id, self._og_legs(selection.picks))
                if _why:
                    self.og_refused = (_why, _sym)
                    _bt().open_refused(self.strategy_id, "OPEN", _sym, _why, where="condor entry")
                    return False
            # ── BROKER_TRUTH_20261114 ── from before the first order until
            # our own state shows the legs, other strategies must see these
            # contracts as shared (their exits then use their own fills only).
            if str(mode).upper() == "LIVE":
                try:
                    _bt().LEDGER.reserve(self.strategy_id, self._entry_reservation(selection))
                except Exception:
                    pass
            ok = self._enter_day_impl(selection, mode=mode)
            rep = self._unwind_report
            if not ok and rep is not None:
                # ── IC_ENTRY_FAIL_REPORT_20261105 ── 2026-11-04 09:18: three legs
                # filled, the fourth was rejected for funds, the three were
                # unwound — and the PAPER book got nothing (it is a twin of live
                # rows). Paper has no margin: when every filled leg is confirmed
                # closed, PAPER_LIVE re-enters the same condor PAPER-only.
                paper = False
                if rep["clean"] and self._paper_fallback_allowed():
                    write_audit_log(f"[IC][{self.strategy_id}][PAPER_FALLBACK] LIVE entry failed at "
                                    f"{rep['dead']} and was unwound — re-entering PAPER-only")
                    paper = bool(self._enter_day_impl(selection, mode=mode, _paper_retry=True))
                _orders_through()
                self._send_unwind_report(rep, paper)
                return paper
            return ok
        finally:
            try:
                _bt().LEDGER.release(self.strategy_id)     # ── BROKER_TRUTH_20261114 ──
                _bt().LEDGER.unclaim(self.strategy_id)     # ── OPEN_GUARD_20261217 ──
            except Exception:
                pass
            self._entry_lock.release()

    # ── BROKER_TRUTH_20261114 ── the LIVE legs this manager holds right now
    # ({symbol: signed qty}). Over-reports on purpose (a leg stays listed
    # until it is CLOSED in our own state); phantoms and paper hold nothing.
    def _ledger_view(self) -> Dict[str, int]:
        core = self._core
        if core is None or self._paper:
            return {}
        out: Dict[str, int] = {}
        for leg in list(core.legs.values()):
            if leg.state != L_OPEN:
                continue
            if (self._rt.get(leg.leg_id) or {}).get("phantom"):
                continue
            q = int(getattr(leg, "qty", 0) or 0) or 1
            out[leg.symbol] = out.get(leg.symbol, 0) + (-q if leg.is_short else q)
        return out

    # ── STUCK_STOP_20270101 ── (DEF-462)
    def _stuck_stops(self) -> Dict[str, str]:
        """{GTT id: contract} of the stop orders at the broker that would outlive their leg. The account guard asks for them before another
        strategy, or this one (── OWN_STOP_20270102 ──), opens a trade (broker_truth.leftover_stops): when such a stop order fires, it
        closes that trade. They are
          * those that a forced close had to leave (_flatten_live), from that moment on. They go on the list (_gtt_kill) only when the whole
            condor is done, which takes half a minute and more when Zerodha's stop-order service is down;
          * on the morning after, all that are still on record of a leg carried overnight: they are taken off from 09:14 on, so what is there
            now could not be taken off, or nobody can tell, and its leg is about to be closed.
        One that is off, or is on the list, is not on record any more. Only reads: no lock, no order, no call to the broker."""
        core = self._core
        if core is None or self._paper:
            return {}
        out, day = {}, self._carry_entry_date
        due = not day or day < _now_ist().strftime("%Y-%m-%d")      # (no date: the morning close is due too, as in the engine)
        for lid, leg in list(core.legs.items()):
            for gid in list((self._rt.get(lid) or {}).get("gtt_ids") or []):
                if str(gid) in self._stuck or (due and leg.carried and leg.state == L_OPEN):
                    out[str(gid)] = leg.symbol
        return out

    def _enter_day_impl(self, selection: ICSelection, *, mode: str, _paper_retry: bool = False) -> bool:
        cfg = self._cfg()
        # ── ENTRY_ON_TIME_20270101 ── (DEF-459) the lots of real orders come from this read. A file that cannot be read gives the built-in
        # settings (10 lots, OFF) without a word; or the user has just switched the strategy. No order: the engine asks again in two seconds.
        # Not for the paper retry after a real entry that was undone: that one must never lead to a second real entry.
        says = str(cfg.get("trade_execution_mode", mode) or "").strip().upper()
        if mode == "LIVE" and not _paper_retry and says not in ("LIVE", "PAPER_LIVE"):
            self.og_refused = (f"UNKNOWN: the settings say {says or 'nothing'} at this moment, not LIVE (changed, or not readable)", None)
            return False

        # ── gates ──────────────────────────────────────────────────────
        # Open-book gate (D8 amendment): ANY active group — today's, or a
        # carried group whose 09:16 close has not fully reconciled — blocks.
        if self._core is not None and self._core.state not in (G_CLOSED, G_ABORTED):
            write_audit_log(f"[IC][{self.strategy_id}][ENTRY] group already active → drop (open-book gate)")
            return False
        if self._latch_today() and not _paper_retry:      # the retry follows this morning's own failed attempt
            write_audit_log(f"[IC][{self.strategy_id}][ENTRY] day latch set → drop (D7)")
            return False
        if is_day_blocked(self.strategy_id):
            write_audit_log(f"[IC][{self.strategy_id}][ENTRY] MTM day-block → drop")
            return False
        try:
            if not load_global_config().get("trade_on", False):
                write_audit_log(f"[IC][{self.strategy_id}][ENTRY] trade_on=FALSE → drop")
                return False
        except Exception:
            return False
        try:
            over = check_strategy_max_loss(self.strategy_id)
            if over:
                if over == "SETTINGS_UNREADABLE" and not _paper_retry:      # ── SETTINGS_KEPT_20270102 ── (DEF-470) no limit was reached, nobody can read it: as above
                    self.og_refused = ("UNKNOWN: the daily limits cannot be read at this moment", None)
                write_audit_log(f"[IC][{self.strategy_id}][ENTRY] RISK_LIMIT_HIT ({over}) → drop")
                return False
        except Exception:
            return False   # fail closed

        # ── selection outcome ─────────────────────────────────────────
        if not selection.ok:
            write_audit_log(f"[IC][{self.strategy_id}][ENTRY] NO ENTRY TODAY — {selection.skip_reason}")
            record_alert("IC_NO_ENTRY", f"{self.strategy_id} skipped: {selection.skip_reason}",
                         severity="warning", strategy_id=self.strategy_id, mode=mode.lower())
            return False

        if selection.wing_absent and not cfg.get("allow_strangle_degrade", False):
            write_audit_log(
                f"[IC][ENTRY] wings absent {selection.wing_absent} and "
                f"strangle-degrade disabled → skip day (D6 policy)"
            )
            record_alert("IC_WING_ABSENT",
                         f"{self.strategy_id} skipped: wings absent {selection.wing_absent}",
                         severity="error", strategy_id=self.strategy_id, mode=mode.lower())   # ── WING_REACH_20261111 ── was warning
            try:
                notify_critical({"message": f"{self.strategy_id} NO ENTRY today: hedge "
                                            f"wing(s) {selection.wing_absent} missing",
                                 "severity": "error", "strategy_id": self.strategy_id,
                                 "mode": mode.lower()})
            except Exception:
                pass
            return False

        # ── WING_REACH_20261111 BEGIN ── a wing above its cap (cheapest-real
        # fallback) used to be stored as a flag and nothing else.
        try:
            _cap = {lc["id"]: lc.get("premium_max") for lc in self._legs_cfg(cfg)}
            _fb = [f"{lid} {p.symbol} @ ₹{p.ltp:g} (cap ₹{_cap.get(lid)})"
                   for lid, p in selection.picks.items() if p.fallback]
            if _fb:
                _m = (f"{self.strategy_id}: no wing <= cap in the chain — "
                      f"took the cheapest real strike: " + "; ".join(_fb))
                write_audit_log(f"[IC][{self.strategy_id}][WING] {_m}")
                record_alert("IC_WING_FALLBACK", _m, severity="warning",
                             strategy_id=self.strategy_id, mode=mode.lower())
                notify_critical({"message": _m, "severity": "warning",
                                 "strategy_id": self.strategy_id,
                                 "mode": mode.lower()})
        except Exception as _we:
            write_audit_log(f"[IC][{self.strategy_id}][WING] alert failed {_we!r}")
        # ── WING_REACH_20261111 END ──

        legs_cfg  = self._legs_cfg(cfg)
        lot_size  = self._lot_size(cfg)
        freeze    = self._freeze_qty(cfg)
        self._paper = (mode != "LIVE")
        self._paper_fallback = False                # ── IC_PAPER_FALLBACK_20261103 ──
        # ── IC_V2 ── ADJ_ONLY: condor legs are phantoms regardless of mode
        self._adjust_only = bool(cfg.get("adjust_only", False)) and \
            self._adjust_enabled(cfg)

        self._group_id = self._new_group_id()

        core = GroupCore()
        rt: Dict[str, dict] = {}
        entry_ts   = int(time.time())
        today_str  = _now_ist().strftime("%Y-%m-%d")
        expiry_str = selection.expiry.isoformat() if selection.expiry else ""

        for lc in legs_cfg:
            lid = lc["id"]
            if int(lc.get("lots", 0)) <= 0 or lid not in selection.picks:
                continue
            pick = selection.picks[lid]
            qty  = int(lc["lots"]) * lot_size
            try:
                slices = slice_qty(qty, freeze, lot_size)
            except ValueError as e:
                write_audit_log(f"[IC][{self.strategy_id}][ENTRY][CONFIG_FAIL] {e} → skip day")
                return False
            sl = sl_price(lc["action"], pick.ltp, float(lc.get("sl_val") or 0), lc.get("sl_mode", "pct"))
            tp = tp_price(lc["action"], pick.ltp, float(lc.get("tp_val") or 0), lc.get("tp_mode", "pct"))
            core.legs[lid] = LegCore(
                leg_id=lid, action=lc["action"], opt_type=lc["opt_type"],
                symbol=pick.symbol, qty=qty, entry_price=pick.ltp,
                sl=sl, tp=tp,
                mtc_partner=lc.get("mtc_partner"),
                wing_fallback=pick.fallback,
                entry_date=today_str, expiry=expiry_str,
            )
            rt[lid] = {
                "token": selection.tokens.get(lid, 0),
                "slices": slices,
                "order_ids": [],
                "gtt_ids": [],
                "db_id": None,
                "paper": self._paper,
                "phantom": self._adjust_only,
                # ── IC_FILL_ANCHOR_20261102 ── re-anchored on the fill (LIVE)
                "levels": {"action": lc["action"], "sl_val": float(lc.get("sl_val") or 0),
                           "sl_mode": lc.get("sl_mode", "pct"), "tp_val": float(lc.get("tp_val") or 0),
                           "tp_mode": lc.get("tp_mode", "pct")},
            }
            self._arm_rsi_hold(rt[lid], lc["action"], pick.ltp, cfg)   # ── IC4_ICEFIELD_20261211 ── R

        shorts = [l for l in core.legs.values() if l.is_short]
        if len(shorts) != 2:
            write_audit_log(f"[IC][{self.strategy_id}][ENTRY] expected 2 shorts, got {len(shorts)} → skip")
            return False

        if _paper_retry:                                  # ── IC_ENTRY_FAIL_REPORT_20261105 ──
            self._enter_paper_fallback(core, rt, cfg, lot_size, freeze)
            mode = "PAPER"
        # ── ACCOUNT_GUARD_20261224 ── (TD-338) no new LIVE trade today: nothing is
        # sent, the day is over for this strategy (as a margin block); PAPER_LIVE
        # keeps its paper book going on its own, exactly like a margin block
        if not self._paper:
            _pf = self._paper_fallback_allowed()
            if _no_new_trades(self.strategy_id, "today's trade",
                              "The paper book trades on its own today." if _pf else ""):
                if not _pf:
                    return False
                self._enter_paper_fallback(core, rt, cfg, lot_size, freeze)
                mode = "PAPER"
        # ── D8 margin guard (live only, real orders only) ──────────────
        if not self._paper and not self._adjust_only and not self._margin_ok(core, cfg):
            req, avl = self._last_margin or (0.0, 0.0)
            _raw, _buf = getattr(self, "_last_margin_raw", None) or (req, 0.0)   # ── IC_MARGIN_HEADROOM_20261105 ──
            nums = ((f" (required ₹{_raw:,.0f} + {_buf:g}% headroom = ₹{req:,.0f}, available ₹{avl:,.0f})"
                     if _buf else f" (required ₹{req:,.0f}, available ₹{avl:,.0f})") if req else "")
            # ── IC_PAPER_FALLBACK_20261103 ── in PAPER_LIVE the paper book is a
            # twin of the LIVE rows, so a margin-blocked LIVE entry used to
            # silence paper too (2026-11-03 09:18). Paper has no margin: run
            # today's group PAPER-only, sized like the twin would have been.
            if self._paper_fallback_allowed():
                record_alert("IC_MARGIN_BLOCK",
                             f"{self.strategy_id} LIVE entry blocked: margin shortfall{nums} — "
                             f"the paper book trades on its own today (PAPER_LIVE)",
                             severity="warning", strategy_id=self.strategy_id, mode="live")
                self._enter_paper_fallback(core, rt, cfg, lot_size, freeze)
                mode = "PAPER"
            else:
                record_alert("IC_MARGIN_BLOCK", f"{self.strategy_id} entry blocked: margin shortfall{nums}",
                             severity="error", strategy_id=self.strategy_id, mode="live")
                return False

        # ── D7: latch BEFORE the first order ───────────────────────────
        self._set_latch(mode)

        with self._mutex:
            self._core = core
            self._rt = rt
            self._carry_committed = False
            self._pending_mtc.clear()
            self._pending_adjust.clear()
            self._adj_open.clear()                   # ── ADJ_PART_FILL_20270102 ──
            core.begin_entry()

        write_audit_log(
            f"[IC][ENTRY][{mode}]{'[ADJ_ONLY]' if self._adjust_only else ''} "
            f"group_id={self._group_id} expiry={expiry_str} "
            + " ".join(f"{l.leg_id}={l.symbol}@{l.entry_price}" for l in core.legs.values())
        )

        if self._adjust_only:
            return self._enter_phantom()
        if self._paper:
            return self._enter_paper(entry_ts)
        return self._enter_live(entry_ts)

    # ── PAPER entry (D9: same object graph, no broker) ─────────────────
    def _enter_paper(self, entry_ts: int) -> bool:
        core = self._core
        for leg in core.legs.values():
            self._insert_row(leg, entry_ts, order_id="PAPER")
            core.leg_filled(leg.leg_id)
        self._notify_entry("paper")
        self._persist_session()   # IC_RESTART
        write_audit_log(f"[IC][{self.strategy_id}][ENTRY][PAPER] group OPEN")
        return True

    # ── IC_V2 ── PHANTOM entry (ADJ_ONLY): full state machine, zero I/O ─
    def _enter_phantom(self) -> bool:
        core = self._core
        for leg in core.legs.values():
            core.leg_filled(leg.leg_id)
        record_alert("IC_ADJ_ONLY",
                     f"{self.strategy_id} ADJ_ONLY: condor is SIMULATED (no orders, no "
                     "rows) — only adjustment legs will be booked.",
                     severity="info", strategy_id=self.strategy_id,
                     mode="paper" if self._paper else "live")
        self._persist_session()   # IC_RESTART
        write_audit_log(f"[IC][{self.strategy_id}][ENTRY][PHANTOM] condor simulated (ADJ_ONLY) — group OPEN")
        return True

    # ── LIVE entry: D2 wings→shorts, synchronous confirm, D6 unwind ────
    def _enter_live(self, entry_ts: int) -> bool:
        core = self._core
        order = ["L3", "L4", "L1", "L2"]          # wings first (D2)
        for lid in order:
            leg = core.legs.get(lid)
            if leg is None:
                continue
            ok = self._place_and_confirm(leg)
            if not ok:
                self._unwind_after_dead(lid)
                return False
            core.leg_filled(lid)

        # ── IC_FILL_ANCHOR_20261102 ── SL/TP from the confirmed fill (the
        # backtest's construction), not the selection LTP — before any GTT
        for leg in core.legs.values():
            self._anchor_on_fill(leg)

        # shorts protected only after ALL legs confirmed
        for leg in core.legs.values():
            if leg.is_short:
                self._protect_short(leg)

        self._insert_all_rows(entry_ts)
        _orders_through()                              # ── ENTRY_ON_TIME_20270101 ──
        self._notify_entry("live")
        self._persist_session()   # IC_RESTART
        write_audit_log(f"[IC][{self.strategy_id}][ENTRY][LIVE] group OPEN")
        return True

    def _place_and_confirm(self, leg: LegCore) -> bool:
        """Place every slice of one leg, confirm all fills synchronously.
        Patches leg.entry_price to the qty-weighted avg fill."""
        rt = self._rt[leg.leg_id]
        fills: List[tuple] = []      # (qty, avg_price)
        for chunk in rt["slices"]:
            try:
                if leg.is_short:
                    oid, limit_px, _ = self.executor.place_sell_entry(
                        symbol=leg.symbol, token=rt["token"], qty=chunk)
                else:
                    oid, limit_px, _ = self._place_wing_buy(
                        leg.symbol, rt["token"], chunk)
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][ENTRY][{leg.leg_id}][PLACE_FAIL] {e}")
                rt["entry_dead"] = {"status": "NOT PLACED", "msg": str(e),   # ── IC_ENTRY_FAIL_REPORT_20261105 ──
                                    "unknown": _NA.unknown(e)}               # ── NO_ANSWER_20261228 ── (DEF-369)
                if rt["entry_dead"]["unknown"]:
                    rt["entry_dead"]["status"], rt["no_answer"] = "NOT CONFIRMED", True
                if fills:                            # ── ADJ_PART_FILL_20270102 ── (DEF-474) the parts before this one were bought (sold)
                    rt["entry_partial_fills"], rt["slices"] = fills, [int(q) for q, _ in fills]
                return False
            rt["order_ids"].append(oid)
            if leg.is_adjust:                        # ── ADJ_PART_FILL_20270102 ── after a restart the app goes on with this order
                self._persist_session()

            if leg.is_short:
                avg = self._confirm_fill(oid)
            else:
                # ── WING_FAST_FILL_20261111 ── re-priced off a fresh ask every
                # 2 s (was: LTP+1%, no re-price, up to 45 s)
                _wr = confirm_wing(self.executor, str(oid), leg.symbol,
                                   cap_s=_ENTRY_FILL_CAP_S, start_px=limit_px or None,
                                   poll_s=_ENTRY_FILL_POLL_S, log=write_audit_log,
                                   sleep=self._sleep, clock=self._clock)
                self._last_fill_info = {"status": _wr.status,
                                        "status_message": _wr.message}
                avg = float(_wr.avg_price or 0.0) if _wr.outcome == "FILLED" else None
            if avg is None:
                # ── IC_EXIT_CONFIRM_20261026 ── cancel AND confirm: a fill
                # that wins the cancel race must be tracked, never orphaned.
                r = drive_exit_order(self.executor, str(oid), symbol=leg.symbol,
                                     side=("SELL" if leg.is_short else "BUY"),
                                     chase_s=0, repeg=False, log=write_audit_log,
                                     sleep=self._sleep, clock=self._clock)
                if r.outcome == "UNRESOLVED":
                    if not leg.is_adjust:            # ── ADJ_PART_FILL_20270102 ── (an adjustment is followed: _follow_adjust)
                        self._alert_stuck(leg, "ENTRY", f"entry order {oid} could not be "
                                          f"confirmed filled OR cancelled — check Kite "
                                          f"Orders → Open NOW")
                    # ── SAME_STRIKE_20270101 ── (DEF-439) it can have filled meanwhile (the alert takes a moment): look once more.
                    _r = drive_exit_order(self.executor, str(oid), symbol=leg.symbol, side=("SELL" if leg.is_short else "BUY"), chase_s=0,
                                          repeg=False, log=write_audit_log, sleep=self._sleep, clock=self._clock)
                    rt["entry_open"] = str(oid) if _r.outcome == "UNRESOLVED" else None
                    r = _r if _r.outcome != "UNRESOLVED" or _r.filled_qty >= r.filled_qty else r      # (unread now: what was seen counts)
                late = r.filled_qty or (chunk if r.outcome == "FILLED" else 0)
                if late > 0:                         # ── ADJ_PART_FILL_20270102 ── (WAS: and a price: units without one were forgotten)
                    fills.append((late, r.avg_price if r.avg_price > 0 else limit_px or leg.entry_price))
                    write_audit_log(f"[IC][{self.strategy_id}][ENTRY][{leg.leg_id}]"
                                    f"[LATE_FILL] order={oid} {late}@{r.avg_price}")
                if r.outcome != "FILLED":
                    info = getattr(self, "_last_fill_info", None) or {}     # ── IC_ENTRY_FAIL_REPORT_20261105 ──
                    rt["entry_dead"] = {"order_id": str(oid),
                                        "status": str(info.get("status") or "NOT FILLED"),
                                        "msg": str(info.get("status_message") or "")}
                    rt["entry_partial_fills"] = fills
                    # ── SAME_STRIKE_20270101 ── (DEF-439) the unwind closes what was filled, not the whole order: the rest would be another
                    # strategy's lots. (The order may still be filling, and nobody else is in the contract: then the position says how much.)
                    if not rt.get("entry_open") or self._observed_qty(leg) is None:
                        rt["slices"] = [int(q) for q, _ in fills] or rt["slices"]
                    write_audit_log(f"[IC][{self.strategy_id}][ENTRY][{leg.leg_id}][DEAD] order={oid}")
                    return False
                continue
            fills.append((chunk, avg if avg > 0 else limit_px))

        total = sum(q for q, _ in fills)
        if total > 0:
            leg.entry_price = sum(q * p for q, p in fills) / total
        if leg.is_adjust:
            rt["entry_partial_fills"] = fills        # ── ADJ_PART_FILL_20270102 ── (all of it: _activate_adjust takes it over)
        return True

    def _place_wing_buy(self, symbol, token, qty):
        # ── WING_FAST_FILL_20261111 ── ask + max(₹1, 20%) (was LTP + 1%)
        oid, px = place_wing(self.executor, symbol, token, qty)
        return oid, float(px or 0.0), qty

    def _confirm_fill(self, order_id: str) -> Optional[float]:
        deadline = time.time() + _ENTRY_FILL_CAP_S
        while time.time() < deadline:
            try:
                info = self.executor.get_order_fill(order_id) or {}
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][FILL_POLL_ERR] {order_id} {e}")
                info = {}
            status = (info.get("status") or "").upper()
            self._last_fill_info = info                   # ── IC_ENTRY_FAIL_REPORT_20261105 ──
            if status == "COMPLETE":
                return float(info.get("avg_price") or 0.0)
            if status in _DEAD_ORDER_STATUSES:
                return None
            time.sleep(_ENTRY_FILL_POLL_S)
        return None

    def _unwind_after_dead(self, dead_leg_id: str):
        core = self._core
        to_unwind = core.leg_entry_dead(dead_leg_id)
        write_audit_log(f"[IC][{self.strategy_id}][UNWIND] dead={dead_leg_id} unwinding={to_unwind}")
        # ── IC_EXIT_CONFIRM_20261026 ── shorts before wings; a partial fill on
        # the DEAD leg is flattened too (it is a real position the core never
        # saw); an unwind that cannot be confirmed is paged, never silent.
        dead = core.legs.get(dead_leg_id)
        part = self._entry_filled(dead)        # ── SAME_STRIKE_20270101 ── also what an unconfirmed order has filled since
        closed, stuck = [], []                          # ── IC_ENTRY_FAIL_REPORT_20261105 ──
        if dead is not None and part:
            unsure = (self._rt.get(dead_leg_id) or {}).get("no_answer")      # ── ADJ_PART_FILL_20270102 ── (a later part of this entry; the buy-back clears it)
            with _NA.last_try() as t:          # ── NO_ANSWER_20261228 ── nobody tries an unwind again
                st, _ = self._flatten_live(dead, reason="UNWIND", force=True)
            if unsure:                         # …and the wing waits for that order as before (_covers_unsure)
                self._rt[dead_leg_id]["no_answer"] = True
            if st != "FLAT" and not t.gone and t.unsure:
                self._alert_stuck(dead, "UNWIND", "unwind not confirmed — it may still be open, all of it or a part. Look under "
                                  "Orders and Positions in Kite, and close there only what is still open (shorts before wings)")
                stuck.append(dead)
            elif st != "FLAT" and not t.gone:
                self._alert_stuck(dead, "UNWIND", "partial entry fill could not be "
                                  "flattened — position STILL OPEN at the broker")
                stuck.append(dead)
        if (self._rt.get(dead_leg_id) or {}).get("entry_open") and dead not in stuck:
            stuck.append(dead)                 # ── SAME_STRIKE_20270101 ── its order may still fill: never "no live position is open"
        order_ = sorted(to_unwind, key=lambda i: (0 if core.legs[i].is_short else 1, i))
        for lid in order_:
            leg = core.legs[lid]
            if self._covers_unsure(leg):       # ── NO_ANSWER_20261228 ──
                stuck.append(leg)
                core.record_unwind(lid, exit_price=leg.entry_price)
                continue
            st, px = "FAIL", None
            for _attempt in range(2):
                with _NA.last_try() as t:      # ── NO_ANSWER_20261228 ──
                    st, px = self._flatten_live(leg, reason="UNWIND", force=True)
                if t.gone:                     # (closed by hand while the app waited for the answer)
                    st = "FLAT"
                if st == "FLAT" or t.unsure:   # (unsure: the user has been told that the app sends no more)
                    break
            if st != "FLAT" and t.unsure:      # ── NO_ANSWER_20261228 ── never "close it" when some of it may be closed
                self._alert_stuck(leg, "UNWIND", "unwind not confirmed — it may still be open, all of it or a part. Look under "
                                  "Orders and Positions in Kite, and close there only what is still open (shorts before wings)")
                stuck.append(leg)
            elif st != "FLAT":
                self._alert_stuck(leg, "UNWIND", "unwind not confirmed — position "
                                  "STILL OPEN at the broker, close it manually "
                                  "(shorts before wings)")
                stuck.append(leg)
            else:
                closed.append((leg, float(leg.entry_price or 0.0), float(px) if px is not None else None))
            core.record_unwind(lid, exit_price=px if px is not None else leg.entry_price)
        # ── IC_ENTRY_FAIL_REPORT_20261105 ── reported by enter_day once it knows
        # whether the paper book carries on (one clear message, not two)
        dead_rt = self._rt.get(dead_leg_id) or {}
        self._unwind_report = {"dead": dead_leg_id, "dead_leg": dead, "why": dead_rt.get("entry_dead") or {},
                               "closed": closed, "stuck": stuck, "clean": not stuck}
        write_audit_log(f"[IC][{self.strategy_id}][UNWIND] done: closed={[l.leg_id for l, _, _ in closed]} "
                        f"stuck={[l.leg_id for l in stuck]}")

    # ── SAME_STRIKE_20270101 BEGIN ── (DEF-439) an entry order that is neither filled nor cancelled (rt["entry_open"])
    def _entry_filled(self, leg: Optional[LegCore]) -> bool:
        """Is anything of this failed entry in the account? (an unconfirmed order: also what came after the last look, when the position can say so)"""
        rt = self._rt.get(leg.leg_id) or {} if leg is not None else {}
        return bool(rt.get("entry_partial_fills") or (rt.get("entry_open") and self._observed_qty(leg)))

    def _entry_works(self, leg_id: str) -> bool:
        """The unconfirmed order can still fill: the wing of that short stays."""
        oid = (self._rt.get(leg_id) or {}).get("entry_open")
        try:
            st = str((self.executor.get_order_fill(oid) or {}).get("status") or "").upper() if oid else "COMPLETE"
        except Exception:
            st = ""
        return st != "COMPLETE" and st not in _DEAD_ORDER_STATUSES
    # ── SAME_STRIKE_20270101 END ──

    def _covers_unsure(self, wing: LegCore) -> bool:
        """── NO_ANSWER_20261228 ── (DEF-369) an order for the short that this wing covers (its sale, or its buy-back) had no answer
        from the broker, and the short may be open: the wing is not sold, and the user is told what to do."""
        for lid, s in self._core.legs.items() if not wing.is_short else ():
            if (s.is_short and s.opt_type == wing.opt_type and ((self._rt.get(lid) or {}).get("no_answer") or (self._rt.get(lid) or {}).get("entry_open"))
                    and (self._entry_works(lid) or _NA.short_there(self.executor, self.strategy_id, s.symbol))):     # ── SAME_STRIKE_20270101 ── + entry_open
                msg = (f"{self.strategy_id}: {wing.symbol} ({wing.leg_id}, LONG x{wing.qty}) is KEPT on purpose: nobody can say yet whether the "
                       f"short {s.symbol} is open, and this leg covers it. Look in Kite under Orders and under Positions: buy back {s.symbol} "
                       f"first if it is there, then sell {wing.symbol}. The app does neither.")
                record_alert("IC_HEDGE_KEPT", msg, severity="error", strategy_id=self.strategy_id, symbol=wing.symbol, mode="live")
                try:
                    notify_critical({"message": msg, "severity": "error"})
                except Exception:
                    pass
                return True
        return False

    # ── IC_ENTRY_FAIL_REPORT_20261105 BEGIN ──
    @staticmethod
    def _leg_word(leg) -> str:
        return f"{'SELL' if leg.is_short else 'BUY'} {leg.symbol}"

    def _send_unwind_report(self, rep: dict, paper: bool) -> None:
        """One clear message: which leg failed and why, what was closed at what
        price and cost, what is still open (if anything), and what happens next."""
        sid = self.strategy_id
        dead, why = rep.get("dead_leg"), rep.get("why") or {}
        msg = str(why.get("msg") or "").strip().replace("\n", " ")
        if len(msg) > 180:
            msg = msg[:177] + "…"
        status = str(why.get("status") or "not filled")
        head = (f"{sid} LIVE entry failed — {rep['dead']} {self._leg_word(dead) if dead else ''} was "
                f"{status.upper() if status else 'NOT FILLED'} by Zerodha" + (f": \"{msg}\"" if msg else "") + ".")
        lines = [head]
        cost = 0.0
        if rep["closed"]:
            lines.append(f"The {len(rep['closed'])} leg(s) already filled were closed at once:")
            for leg, ent, ex in rep["closed"]:
                if ex is None:
                    lines.append(f"  {leg.leg_id} {self._leg_word(leg)} {ent:.2f} → closed")
                    continue
                pnl = ((ent - ex) if leg.is_short else (ex - ent)) * int(leg.qty or 0)
                cost += pnl
                lines.append(f"  {leg.leg_id} {self._leg_word(leg)} {ent:.2f} → {ex:.2f}")
            lines.append(f"  Unwind result ₹{cost:,.0f} before charges.")
        if rep["stuck"]:
            lines.append("⚠ NOT confirmed closed — check Kite Positions NOW: "
                         + ", ".join(f"{l.leg_id} {self._leg_word(l)}" for l in rep["stuck"]))
        if why.get("unknown"):                 # ── NO_ANSWER_20261228 ──
            lines.append("Nobody can say yet whether that one order arrived: look at Orders and Positions in Kite.")
        elif not rep["stuck"]:
            lines.append("No live position is open.")
        if paper:
            lines.append("Paper: today's condor runs in the paper book on its own (PAPER_LIVE).")
        else:
            lines.append("No further live entry today.")
        text = "\n".join(lines)
        short = (f"{sid} LIVE entry failed at {rep['dead']} ({status}"
                 + (f": {msg[:80]}" if msg else "") + f") · {len(rep['closed'])} filled leg(s) closed, "
                 f"₹{cost:,.0f}" + (" · ⚠ legs still open — check Kite" if rep["stuck"] else "")
                 + (" · paper book trades on" if paper else ""))
        write_audit_log(f"[IC][{sid}][ENTRY_FAIL] " + text.replace("\n", " | "))
        record_alert("IC_UNWOUND", short, severity="error", strategy_id=sid, mode="live")
        try:
            notify_critical({"message": text, "severity": "error"})
        except Exception:
            pass
    # ── IC_ENTRY_FAIL_REPORT_20261105 END ──

    # ==================================================================
    # SHORT PROTECTION (D4) — gap-buffered limits
    # ==================================================================

    # ── IC4_ICEFIELD_20261211 BEGIN ── R: the broker GTT of an RSI-hold short sits at the
    # BACKSTOP; leg.sl stays the stop level the app watches (tick check).
    def _arm_rsi_hold(self, rt: dict, action: str, price: float, cfg) -> None:
        rh = self._rsi_hold_cfg(cfg)
        if rh is None or action != "SELL" or not price or price <= 0:
            return
        rt["rsi_hold"] = True
        rt["rsi_held"] = False
        rt["backstop"] = sl_price("SELL", float(price), rh["backstop_pct"], "pct")

    # ── IC4_ED2_20261213 BEGIN ── T: trailing target on an adjustment long. The
    # broker GTT covers the STOP only (the fixed target is off in Edition 2);
    # the app watches the minute closes, as the backtest does
    # (ic_v1_engine: trail_arm / trail_pct on ·ADJ legs). Keep the app running.
    @staticmethod
    def _trail_spec(acfg: dict, entry: float) -> Optional[dict]:
        arm = float((acfg or {}).get("trail_arm") or 0)
        pct = float((acfg or {}).get("trail_pct") or 0)
        if arm <= 0 or pct <= 0 or not entry or float(entry) <= 0:
            return None
        return {"arm": arm, "pct": pct, "best": float(entry), "armed": False}

    def _adj_trail_minute_check(self, now_ts: int) -> None:
        """Once per minute for each open ·ADJ long with a trail, on the candle
        that just closed (c): best = max(best, close); armed once best is
        trail_arm % over entry; armed and close <= best × (1 − trail_pct %) →
        close now (reason TP). Backtest: ic_v1_engine step 2."""
        core = self._core
        if core is None or core.state != G_OPEN:
            return
        c = _minute_start(now_ts) - 60
        for leg in list(core.open_legs()):
            rt = self._rt.get(leg.leg_id) or {}
            tr = rt.get("trail")
            if not leg.is_adjust or not tr or leg.state != L_OPEN or leg.carried:
                continue
            if int(rt.get("trail_checked") or 0) >= c:
                continue
            rt["trail_checked"] = c
            close = (rt.get("ltp_by_min") or {}).get(c)
            if close is None:
                close = (rt.get("ltp_by_min") or {}).get(str(c)) or rt.get("last_ltp")
            if close is None:
                continue
            close = float(close)
            entry = float(leg.entry_price or 0)
            if entry <= 0:
                continue
            was = float(tr.get("best") or entry)
            tr["best"] = max(was, close)
            arm_px = entry * (1 + float(tr["arm"]) / 100.0)
            if not tr.get("armed") and tr["best"] >= arm_px:
                tr["armed"] = True
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][TRAIL][ARMED] {leg.leg_id} {leg.symbol} "
                                f"best {tr['best']:.2f} >= {arm_px:.2f} (+{tr['arm']:g}%) — closes "
                                f"{tr['pct']:g}% under the best close")
                self._persist_session()
            elif tr.get("armed") and tr["best"] > was:   # ── IC_TRAIL_VIEW_20261222 ── (DEF-235) a restart keeps this high, so the SL never loosens
                self._persist_session()
            floor = tr["best"] * (1 - float(tr["pct"]) / 100.0)
            if tr.get("armed") and close <= floor:
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][TRAIL][EXIT] {leg.leg_id} {leg.symbol} "
                                f"close {close:.2f} <= {floor:.2f} (best {tr['best']:.2f}) — closing")
                record_alert("IC_ADJ_TRAIL",
                             f"{self.strategy_id} {leg.leg_id} {leg.symbol} trailing target: close "
                             f"{close:.2f} after a best of {tr['best']:.2f} — closed",
                             severity="info", strategy_id=self.strategy_id, symbol=leg.symbol,
                             mode="paper" if self._paper else "live")
                if self._close_leg(leg.leg_id, reason="TP", ltp_hint=close):
                    core.finalize_if_done()
                    self._after_close_housekeeping()
    # ── IC4_ED2_20261213 END ──

    def _gtt_stop(self, leg: LegCore) -> Optional[float]:
        rt = self._rt.get(leg.leg_id) or {}
        if rt.get("rsi_hold") and rt.get("backstop") and not leg.mtc_repinned:
            return float(rt["backstop"])
        return leg.sl

    def _rsi_drop(self, leg_id: str, why: str) -> None:
        rt = self._rt.get(leg_id) or {}
        if rt.get("rsi_hold"):
            rt["rsi_hold"] = False
            rt["rsi_held"] = False
            write_audit_log(f"[IC][{self.strategy_id}][RSI_HOLD] {leg_id} off — {why}")

    def _rsi_prev(self, ts: int) -> Optional[float]:
        """RSI of the candle that closed before the minute holding ts."""
        fn = self._rsi_provider
        if fn is None:
            return None
        try:
            return fn(_minute_start(ts) - 60)
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][RSI_HOLD] provider raised {e!r}")
            return None

    def _rsi_hold_on_touch(self, leg: LegCore, ltp: float) -> bool:
        """The tick reached leg.sl. True = do NOT stop now (held, or still
        held under the backstop). False = stop as normal."""
        rt = self._rt.get(leg.leg_id) or {}
        if not rt.get("rsi_hold") or leg.mtc_repinned or leg.carried:
            return False
        bs = float(rt.get("backstop") or 0)
        if rt.get("rsi_held"):
            return bool(bs) and ltp < bs
        rh = self._rsi_hold_cfg(self._cfg())
        if rh is None or _min_of_day(_now_ist()) < rh["from_min"]:
            return False
        now = int(self._clock())
        r = self._rsi_prev(now)
        if not _rsi_stretched(r, leg.opt_type, rh["level"]):
            return False
        if bs and ltp >= bs:
            return False
        rt["rsi_held"] = True
        rt["rsi_held_min"] = _minute_start(now)
        write_audit_log(f"[IC][{self.strategy_id}][RSI_HOLD][HELD] {leg.leg_id} {leg.symbol} "
                        f"ltp={ltp} >= stop {leg.sl} but NIFTY RSI {r:.1f} is stretched "
                        f"(level {rh['level']:g}) — held; backstop {bs}")
        record_alert("IC_RSI_HOLD",
                     f"{self.strategy_id} {leg.leg_id} {leg.symbol} reached its stop {leg.sl} "
                     f"with NIFTY RSI {r:.0f} — held (closes when RSI eases with the premium "
                     f"still at/over the stop, or at {bs})",
                     severity="info", strategy_id=self.strategy_id, symbol=leg.symbol,
                     mode="paper" if self._paper else "live")
        self._persist_session()
        return True

    def _rsi_minute_check(self, now_ts: int) -> None:
        """Once per minute for each HELD short, on the candle that just
        closed (c): RSI of the candle before it back inside the level →
        close at once if the premium closed c at/over the stop, else put the
        stop back (restore). Backtest: ic_v1_engine rsi_hold."""
        core = self._core
        if core is None or core.state != G_OPEN:
            return
        held = [l for l in core.open_legs()
                if l.is_short and (self._rt.get(l.leg_id) or {}).get("rsi_held")]
        if not held:
            return
        rh = self._rsi_hold_cfg(self._cfg()) or {"level": 70.0, "restore": True}
        c = _minute_start(now_ts) - 60
        for leg in held:
            rt = self._rt[leg.leg_id]
            if c <= int(rt.get("rsi_held_min") or 0) or int(rt.get("rsi_checked") or 0) >= c:
                continue
            rt["rsi_checked"] = c
            r = self._rsi_prev(c)
            if _rsi_stretched(r, leg.opt_type, rh["level"]):
                continue
            close = (rt.get("ltp_by_min") or {}).get(c) or rt.get("last_ltp")
            if close is None:
                continue
            if float(close) >= float(leg.sl or 0):
                write_audit_log(f"[IC][{self.strategy_id}][RSI_HOLD][LATE_STOP] {leg.leg_id} "
                                f"RSI {r} eased, premium {close} >= stop {leg.sl} — closing")
                rt["rsi_held"] = False
                self._short_stop_path(leg, float(close))
            elif rh.get("restore", True):
                rt["rsi_held"] = False
                write_audit_log(f"[IC][{self.strategy_id}][RSI_HOLD][RESTORED] {leg.leg_id} "
                                f"RSI {r} eased, premium {close} < stop {leg.sl} — stop back on")
                self._persist_session()
    # ── IC4_ICEFIELD_20261211 END ──

    # ── IC_FILL_ANCHOR_20261102 BEGIN ──
    def _anchor_on_fill(self, leg: LegCore) -> None:
        """Re-derive SL/TP from the leg's confirmed fill (entry_price, already
        patched to the qty-weighted fill by _place_and_confirm) with the SAME
        formulas the backtest applies to its entry. LIVE only — paper/phantom
        legs enter at the LTP, so nothing changes there. Runs BEFORE the
        leg's GTTs are placed, so the broker levels are the anchored ones."""
        rt = self._rt.get(leg.leg_id) or {}
        spec = rt.get("levels")
        if self._paper or rt.get("phantom") or not spec or not leg.entry_price or leg.entry_price <= 0:
            return
        sl = sl_price(spec["action"], float(leg.entry_price), spec["sl_val"], spec["sl_mode"])
        tp = tp_price(spec["action"], float(leg.entry_price), spec["tp_val"], spec["tp_mode"])
        if rt.get("rsi_hold"):                     # ── IC4_ICEFIELD_20261211 ── backstop off the fill too
            self._arm_rsi_hold(rt, spec["action"], float(leg.entry_price), self._cfg())
        if rt.get("trail"):                        # ── IC4_ED2_20261213 ── the trail's best starts at the fill
            rt["trail"]["best"] = float(leg.entry_price)
        if (sl, tp) == (leg.sl, leg.tp):
            return
        write_audit_log(f"[IC][{self.strategy_id}][LEVELS][FILL_ANCHOR] {leg.leg_id} {leg.symbol} "
                        f"fill={leg.entry_price:.2f} SL {leg.sl}→{sl} TP {leg.tp}→{tp}")
        leg.sl, leg.tp = sl, tp
    # ── IC_FILL_ANCHOR_20261102 END ──

    def _protect_short(self, leg: LegCore):
        rt = self._rt[leg.leg_id]
        if rt.get("phantom"):
            return
        buf = self._gtt_buffer(self._cfg())
        for chunk in rt["slices"]:
            gid = None
            try:
                if leg.tp and leg.tp > 0:
                    gid = self._place_oco(
                        symbol=leg.symbol, qty=chunk,
                        sl_price=self._gtt_stop(leg), tp_price=leg.tp,   # ── IC4_ICEFIELD_20261211 ──
                        direction="SHORT",
                        limit_buffer=buf,          # ── OCO_STOP_BUFFER_20261116 ── DEF-035
                    )
                else:
                    gid = self.executor.place_gtt_sl_only_short(
                        symbol=leg.symbol, qty=chunk, sl_price=self._gtt_stop(leg),   # ── IC4_ICEFIELD_20261211 ──
                        limit_buffer=buf,
                    )
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][GTT_FAIL][{leg.leg_id}] {e} — tick monitor is sole protection"
                                f" until the retry places it (every {self.GTT_RETRY_S}s)")   # ── DAY2_FEED_20261201 ──
                record_alert("IC_GTT_FAIL",
                             f"{leg.symbol} SL GTT failed — tick-monitor only, retrying every "
                             f"{self.GTT_RETRY_S}s",
                             severity="error", strategy_id=self.strategy_id,
                             symbol=leg.symbol, mode="live")
                rt.setdefault("gtt_retry", []).append(chunk)   # ── DAY2_FEED_20261201 ──
            if gid:
                rt["gtt_ids"].append(str(gid))

    # ── DAY2_FEED_20261201 BEGIN ─────────────────────────────────────
    # 2026-12-01: L1's SL GTT failed at entry (a stale stored price read
    # "already through the stop") and nothing tried again: the leg rode on
    # the tick check alone until its stop hit. The GTT monitor now calls this
    # every sweep; a failed slice is re-placed at most every GTT_RETRY_S.
    # Never for carried legs (their GTTs are cleared pre-market on purpose),
    # never while the leg is exiting; a GTT that lands after the leg started
    # closing is cancelled at once (kill list if the cancel is unproven).
    GTT_RETRY_S = 60

    def retry_failed_protection(self) -> int:
        core = self._core
        if core is None or self._paper or self.executor is None:
            return 0
        placed_n = 0
        for leg in list(core.open_legs()):
            if not leg.is_short or leg.carried or not leg.sl:
                continue
            now = self._clock()
            with self._mutex:
                rt = self._rt.get(leg.leg_id)
                if rt is None or rt.get("phantom") or rt.get("_exiting") or rt.get("exit_again") or leg.state != L_OPEN:       # ── EXIT_AGAIN_20270102 ──
                    continue
                todo = list(rt.get("gtt_retry") or [])
                if not todo or now - float(rt.get("_gtt_retry_ts") or 0) < self.GTT_RETRY_S:
                    continue
                rt["_gtt_retry_ts"] = now
            buf = self._gtt_buffer(self._cfg())
            left, err = [], None
            for chunk in todo:
                gid = None
                try:
                    if leg.tp and leg.tp > 0:
                        gid = self._place_oco(symbol=leg.symbol, qty=chunk, sl_price=self._gtt_stop(leg),
                                              tp_price=leg.tp, direction="SHORT", limit_buffer=buf)
                    else:
                        gid = self.executor.place_gtt_sl_only_short(   # ── IC4_ICEFIELD_20261211 ── backstop for R shorts
                            symbol=leg.symbol, qty=chunk, sl_price=self._gtt_stop(leg), limit_buffer=buf)
                except Exception as e:
                    err = e
                if not gid:
                    left.append(chunk)
                    continue
                with self._mutex:
                    keep = leg.state == L_OPEN and not rt.get("_exiting")
                    if keep:
                        rt.setdefault("gtt_ids", []).append(str(gid))
                if not keep:
                    self._retry_gtt_unwanted(leg, gid)
                    return placed_n
                placed_n += 1
                write_audit_log(f"[IC][{self.strategy_id}][GTT_RETRY][OK][{leg.leg_id}] {leg.symbol} "
                                f"qty={chunk} SL={leg.sl} gtt={gid}")
            with self._mutex:
                rt["gtt_retry"] = left
            self._persist_session()
            if left:
                write_audit_log(f"[IC][{self.strategy_id}][GTT_RETRY][FAIL][{leg.leg_id}] {leg.symbol} "
                                f"{len(left)} slice(s) still without a GTT: {err} — tick monitor guards it, "
                                f"next try in {self.GTT_RETRY_S}s")
            else:
                record_alert("IC_GTT_RETRY_OK",
                             f"{leg.symbol} SL GTT placed on retry (SL {leg.sl}) — broker stop armed",
                             severity="info", strategy_id=self.strategy_id,
                             symbol=leg.symbol, mode="live")
        return placed_n

    def _retry_gtt_unwanted(self, leg: LegCore, gid) -> None:
        gone = False
        try:
            gone = bool(self.executor.cancel_gtt_verified(gid)) and not _bt().stop_fired(self.executor, gid)     # ── SAME_STRIKE_20270101 ── (DEF-437) fired: the kill list says so to the user
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][GTT_RETRY][CANCEL_ERR] gtt={gid} {e!r}")
        write_audit_log(f"[IC][{self.strategy_id}][GTT_RETRY][LATE] {leg.symbol} gtt={gid} landed while "
                        f"{leg.leg_id} was closing — " + ("cancelled" if gone else "kept for kill retry"))
        if not gone:
            kl = getattr(self, "_gtt_kill", None)
            if kl is not None:
                kl.add(gid, leg.symbol, f"{leg.leg_id} closing, retry GTT not confirmed cancelled")
                self._gtt_kill_retry()
    # ── DAY2_FEED_20261201 END ───────────────────────────────────────

    def _protect_adjust_long(self, leg: LegCore):
        """SL/TP protection for an ·ADJ long. Sell-side GTT(s)."""
        rt = self._rt[leg.leg_id]
        if rt.get("phantom") or self._paper:
            return
        buf = self._gtt_buffer(self._cfg())
        for chunk in rt["slices"]:
            gid = None
            try:
                if leg.sl and leg.tp:
                    gid = self._place_oco(
                        symbol=leg.symbol, qty=chunk,
                        sl_price=leg.sl, tp_price=leg.tp,
                        limit_buffer=buf,          # ── OCO_STOP_BUFFER_20261116 ── DEF-035
                    )
                elif leg.sl:
                    gid = self.executor.place_gtt_sl_only_long(
                        symbol=leg.symbol, qty=chunk, sl_price=leg.sl,
                        limit_buffer=buf,
                    )
                elif leg.tp:
                    gid = self.executor.place_gtt_tp_only_long(
                        symbol=leg.symbol, qty=chunk, tp_price=leg.tp)
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][GTT_FAIL][{leg.leg_id}] {e} — "
                                f"tick monitor is sole protection")
                record_alert("IC_GTT_FAIL",
                             f"{leg.symbol} ·ADJ SL GTT failed — tick-monitor only",
                             severity="error", strategy_id=self.strategy_id,
                             symbol=leg.symbol, mode="live")
            if gid:
                rt["gtt_ids"].append(str(gid))

    # ==================================================================
    # TICK FAST PATH — called by ic_engine per tick (token, ltp)
    # ==================================================================

    def on_tick(self, token: int, ltp: float):
        core = self._core
        if core is None or core.state != G_OPEN or not ltp or ltp <= 0:
            return
        # ── IC4_ICEFIELD_20261211 ── EVERY open leg on this token sees the tick: a
        # second-condor short can sit on the same strike as a still-open ·ADJ
        # buy (Icefield). Before, the first match returned and the other leg
        # never saw its price. With one leg per token (IC_V1/IC_V2) nothing changes.
        for leg in core.open_legs():
            if core.state != G_OPEN:
                return
            rt = self._rt.get(leg.leg_id) or {}
            if rt.get("token") != token or leg.state != L_OPEN:
                continue
            # ── first-candle rule (belt-and-braces; engine gates too):
            # carried legs take NO tick exits — the 09:16 morning close is
            # the sole exit executor on a carry morning.
            if leg.carried and self._carry_hold:
                return
            if leg.is_short:
                if rt.get("rsi_hold"):                     # ── IC4_ICEFIELD_20261211 ── R needs the minute's last price
                    rt["last_ltp"] = ltp
                    _m = _minute_start(self._clock())
                    _bm = rt.setdefault("ltp_by_min", {})
                    _bm[_m] = ltp
                    for _k in [k for k in _bm if k < _m - 180]:
                        del _bm[_k]
                if leg.sl and ltp >= leg.sl:
                    if self._rsi_hold_on_touch(leg, ltp):   # ── IC4_ICEFIELD_20261211 ── R
                        continue
                    self._short_stop_path(leg, ltp)
                elif leg.tp and ltp <= leg.tp:
                    if self._close_leg(leg.leg_id, reason="TP", ltp_hint=ltp):
                        core.finalize_if_done()
                        self._after_close_housekeeping()
            else:
                if rt.get("trail"):                        # ── IC4_ED2_20261213 ── T needs the minute's last price
                    rt["last_ltp"] = ltp
                    _m = _minute_start(self._clock())
                    _bm = rt.setdefault("ltp_by_min", {})
                    _bm[_m] = ltp
                    for _k in [k for k in _bm if isinstance(k, int) and k < _m - 180]:
                        del _bm[_k]
                if leg.sl and ltp <= leg.sl:
                    closed = self._close_leg(leg.leg_id, reason="SL", ltp_hint=ltp)
                    if closed:
                        core.finalize_if_done()
                        self._after_close_housekeeping()
                elif leg.tp and ltp >= leg.tp:
                    if self._close_leg(leg.leg_id, reason="TP", ltp_hint=ltp):
                        core.finalize_if_done()
                        self._after_close_housekeeping()
            # (no return: another open leg may share this token — see above)

    # ── IC_V2 ── monitor escalation entry point (triggered-unfilled GTT)
    def escalate_unfilled_gtt(self, *, leg_id: str):
        """The GTT monitor confirmed: GTT triggered, limit UNFILLED,
        position still open (gap past the limit buffer). Market-out through
        the single close path. Shorts route the full stop path so MTC /
        adjustment consequences still fire; longs (·ADJ) close generically.
        force-flavored: consumed/armed GTTs are cancel-attempted but never
        allowed to DEFER (a consumed GTT will never fill this exit)."""
        core = self._core
        if core is None:
            return
        leg = core.legs.get(leg_id)
        if leg is None or leg.state != L_OPEN:
            return
        if leg.is_short:
            self._short_stop_path(leg, ltp_hint=None, escalate=True)
        else:
            self._close_leg(leg_id, reason="SL", force=True)
            self._core.finalize_if_done()
            self._after_close_housekeeping()

    # ── short stop: single authoritative path (tick AND backstop) ──────
    def _short_stop_path(self, leg: LegCore, ltp_hint: Optional[float],
                         already_filled_at: Optional[float] = None,
                         escalate: bool = False):
        """
        Handles BOTH the original SL and the moved-to-cost stop (the core
        translates the reason). already_filled_at: set by the backstop when
        the broker GTT already filled (exit price known). escalate: monitor-
        confirmed triggered-unfilled GTT — flatten with force (no DEFER).
        """
        core = self._core
        with self._mutex:
            if leg.state != L_OPEN:
                return
            exiting = self._rt[leg.leg_id].setdefault("_exiting", False)
            if exiting:
                return
            self._rt[leg.leg_id]["_exiting"] = True
            self._stop_inflight += 1          # ── IC2_HEDGE_RACE_20261119 ──
            closes = self._forced if core.state == G_OPEN else -1      # ── ADJ_PART_FILL_20270102 ── (everything is being closed already: nothing follows)
        try:
            self._short_stop_path_body(leg, ltp_hint, already_filled_at, escalate, closes)
        finally:
            with self._mutex:
                self._stop_inflight -= 1

    def _short_stop_path_body(self, leg: LegCore, ltp_hint: Optional[float],
                              already_filled_at: Optional[float], escalate: bool, closes: int):
        """── IC2_HEDGE_RACE_20261119 ── the original _short_stop_path body,
        run while _stop_inflight is held (unchanged logic)."""
        core = self._core
        if already_filled_at is not None:
            exit_px = already_filled_at
        elif self._paper or self._rt[leg.leg_id].get("phantom"):
            exit_px = self._premium(leg.symbol, ltp_hint) or leg.sl
        else:
            status, px = self._flatten_safe(leg, reason="SL", force=escalate)
            if status == "DEFER":
                return   # GTT still armed — backstop will land here with the fill
            if status == "FAIL":
                # ── IC_EXIT_CONFIRM_20261026 ── buy-back NOT confirmed: the
                # short is still open. Nothing booked; the next tick (after
                # the backoff) drives the remembered order / retries.
                with self._mutex:
                    self._rt[leg.leg_id]["_exiting"] = False
                self._exit_open(leg, "SL")           # ── EXIT_AGAIN_20270102 ──
                return
            exit_px = px or self._premium(leg.symbol, ltp_hint) or leg.sl

        ts = int(time.time())
        res = core.on_short_stop_filled(leg.leg_id, exit_price=exit_px, ts=ts)
        self._finish_close(leg)   # DB + telegram (skips phantoms)

        # ── IC_V2 ── schedule the partner re-pin (next-minute effective)
        mp = res.get("mtc_pending")
        if mp:
            self._pending_mtc[mp["partner"]] = int(mp["activate_ts"])
            write_audit_log(f"[IC][{self.strategy_id}][MTC][SCHEDULED] partner={mp['partner']} "
                            f"activate_ts={mp['activate_ts']} (+{MTC_DELAY_S}s)")

        # ── IC_V2 ── ADJ_ON_MTC: arm the adjustment (config-gated)
        ap = res.get("adjust_pending")
        if ap and not self._is_second(leg):          # ── IC4_ICEFIELD_20261211 ── H legs never adjust
            self._schedule_adjust(ap["src"], ts)
        self._rsi_drop(leg.leg_id, "closed")         # ── IC4_ICEFIELD_20261211 ──
        if not self._closed_since(closes):           # ── ADJ_PART_FILL_20270102 ──
            self._maybe_schedule_second(ts)          # ── IC4_ICEFIELD_20261211 ── H
            self._closed_since(closes)

        core.finalize_if_done()
        self._after_close_housekeeping()   # persists session when still open

    # ==================================================================
    # IC_V2 — SCHEDULED ACTIONS (engine calls process_due every iteration)
    # ==================================================================

    def process_due(self, now_ts: Optional[int] = None):
        """Execute due MTC activations and adjustment placements. Engine
        thread only. Poll cadence (4–5s) bounds activation slack; documented
        as +60s (+poll) — the 'next minute' in a tick world."""
        self._gtt_kill_retry()          # ── GTT_KILL_LIST_20261115 ── also with no group
        if self._core is None:
            return
        now_ts = int(now_ts if now_ts is not None else time.time())

        # ── IC_EXIT_CONFIRM_20261026 ── a bulk close (MTM / MANUAL / EOD /
        # KILL) that left legs OPEN is retried here: on_tick only acts on
        # G_OPEN groups, so before this a stuck leg waited for the EOD
        # backstop. Carry mornings are owned by morning_square_off.
        core = self._core
        if (core.state == G_CLOSING and core.open_legs() and not self._paper
                and getattr(self, "_closing_reason", None)
                and not any(l.carried for l in core.open_legs())
                and now_ts >= getattr(self, "_close_retry_at", 0)):
            self._close_retry_at = now_ts + _EXIT_RETRY_BACKOFF_S
            write_audit_log(f"[IC][{self.strategy_id}][CLOSE_RETRY] "
                            f"{[l.leg_id for l in core.open_legs()]} still open "
                            f"— retrying {self._closing_reason}")
            self.force_square_off_all(reason=self._closing_reason)

        # ── SAME_STRIKE_20270101 ── (DEF-439) an exit that waits because the account has too few lots (_too_few): its stop order is off, so
        # it is asked again here, also when the price has gone back and no tick asks for it. (Carried legs: morning_square_off.)
        # ── EXIT_AGAIN_20270102 ── (DEF-493) and so is every exit that Zerodha has refused (exit_again, _exit_open): a stop, a target, a
        # move to cost that closes at the market.
        for leg in list(core.open_legs()) if core.state == G_OPEN and not self._paper else ():
            rt = self._rt.get(leg.leg_id) or {}
            refused = rt.get("exit_again") or {}
            again = (rt.get("_few") or {}).get("reason") or refused.get("reason")
            if not again or leg.carried or now_ts < max(float(rt.get("exit_retry_at") or 0), float(refused.get("at") or 0)) or self._wing_held(leg):
                continue
            if refused:
                refused["at"] = now_ts + _EXIT_RETRY_BACKOFF_S
                if again != "MTC_MARKET_OUT" and self._guarded(leg):      # its stop order is armed after all and guards it as before (a move to cost goes on: that stop waits at the old level)
                    rt.pop("exit_again")
                    self._persist_session()
                    continue
                if not rt.get("_few") and not self._can_look(leg):       # the user may have closed it by hand since then (at its stop or target a tick still asks at once)
                    self._exit_fail(leg, again, "Zerodha has refused its exit, and now Zerodha's lists cannot be read. The app waits for them, so that it does not close what is closed already", backoff=False)
                    continue
            if leg.is_short and again == "SL":
                self._short_stop_path(leg, None)
            elif again == "MTC_MARKET_OUT":
                self._mtc_market_out(leg, None, force=bool(rt.get("_few") or refused.get("force")))
            elif self._close_leg(leg.leg_id, reason=again, force=again not in ("SL", "TP")):
                core.finalize_if_done()
                self._after_close_housekeeping()

        for partner_id, act_ts in list(self._pending_mtc.items()):
            if now_ts < act_ts:
                continue
            del self._pending_mtc[partner_id]
            self._activate_mtc(partner_id)

        for src, w in list(self._adj_open.items()):      # ── ADJ_PART_FILL_20270102 ── (before a new one is bought)
            if now_ts >= int(w.get("next") or 0):
                self._follow_adjust(src, now_ts)

        # ── CONTRACT_LIST_20261229 ── nothing opens on a verdict that is not final: it waits (and the wings with it) until the
        # engine has read the candle, or has given up on it after 5 minutes
        for src, act_ts in list(self._pending_adjust.items()):
            if now_ts < act_ts or self._open_drop_check:
                continue
            closes = self._forced                    # ── ADJ_PART_FILL_20270102 ── (read before it is taken off the list)
            if self._pending_adjust.pop(src, None) is not None:
                self._activate_adjust(src, closes)

        self._rsi_minute_check(now_ts)               # ── IC4_ICEFIELD_20261211 ── R
        self._adj_trail_minute_check(now_ts)         # ── IC4_ED2_20261213 ── T
        if self._second and not self._open_drop_check and now_ts >= int(self._second.get("due") or 0):   # ── IC4_ICEFIELD_20261211 ── H
            self._open_second_condor(now_ts)

        self._close_orphan_hedges()   # ── IC2_HEDGE_FLAT_20261117 ──

    # ── IC2_HEDGE_FLAT_20261117 BEGIN ─────────────────────────────────
    def _close_orphan_hedges(self) -> int:
        """The BUY wings (L3/L4) only hedge the shorts. When no SHORT is open
        any more — closed by SL/TP/MTC — and no adjustment is waiting to open,
        sell them now (reason HEDGE_FLAT), even while an ·ADJ buy is OPEN
        (── IC2_HEDGE_FLAT2_20261117 ──: a long needs no hedge). A PENDING
        adjustment still holds them: selling the last legs first would
        finalize the condor and the engine would never open it. Replaces
        holding them to the expiry close or the next morning. Backtest parity: hedge_close_when_flat. Market hours
        only; never on a carried book (the 09:16 morning close owns it).
        STRICT close: a failed sell leaves the wing open and is retried on
        the next engine iteration. Returns the number of wings closed."""
        core = self._core
        if core is None or core.state != G_OPEN:
            return 0
        open_legs = core.open_legs()
        wings = [l for l in open_legs if not l.is_short and not l.is_adjust]
        if not wings or any(l.is_short for l in open_legs):   # ── IC2_HEDGE_FLAT2_20261117 ──
            return 0
        if any(l.state == L_PENDING for l in core.legs.values()):   # ── IC4_ICEFIELD_20261211 ── H entry in flight
            return 0
        with self._mutex:                       # ── IC2_HEDGE_RACE_20261119 ──
            if self._stop_inflight:
                # a short's stop is being booked on another thread (GTT
                # monitor): its adjustment is not armed yet. 19 Nov 2026 live:
                # the wings were sold in that window, the condor closed and
                # L1·ADJ was never bought (paper, same thread, was fine).
                return 0
            if any(l.is_short for l in core.open_legs()):
                return 0
        if self._pending_adjust or self._adj_open or self._carry_committed or any(l.carried for l in open_legs):     # ── ADJ_PART_FILL_20270102 ── + _adj_open
            return 0
        if not self._hedge_flat_enabled(self._cfg()):
            return 0
        if not (HEDGE_FLAT_FROM_MIN <= _min_of_day(_now_ist()) < HEDGE_FLAT_UNTIL_MIN):
            return 0
        if getattr(self, "_hedge_flat_group", None) != self._group_id:
            self._hedge_flat_group = self._group_id
            write_audit_log(f"[IC][{self.strategy_id}][HEDGE_FLAT] no short open — "
                            f"selling wing(s) {[l.leg_id for l in wings]} "
                            f"{[l.symbol for l in wings]}")
        n = 0
        for leg in sorted(wings, key=lambda l: l.leg_id):
            if self._close_leg(leg.leg_id, reason="HEDGE_FLAT", force=True, strict=True):
                n += 1
        core.finalize_if_done()
        self._after_close_housekeeping()
        if n:
            record_alert("IC_HEDGE_FLAT",
                         f"{self.strategy_id}: no short open — {n} hedge wing(s) sold "
                         f"({', '.join(l.symbol for l in wings if l.state == L_CLOSED)})",
                         severity="info", strategy_id=self.strategy_id,
                         mode="paper" if self._paper else "live")
        return n
    # ── IC2_HEDGE_FLAT_20261117 END ───────────────────────────────────

    # ── MTC activation (decision AT activation, D2=a) ──────────────────
    def _activate_mtc(self, partner_id: str):
        core = self._core
        partner = core.legs.get(partner_id)
        if partner is None:
            return
        if (self._rt.get(partner_id) or {}).get("exit_again"):       # ── EXIT_AGAIN_20270102 ── it is being closed: no new stop order beside that
            write_audit_log(f"[IC][{self.strategy_id}][MTC][ACTIVATE] partner={partner_id} its exit goes on — no-op")
            return
        partner_ltp = self._premium(partner.symbol, None)
        action = core.mtc_activation_decision(partner_id, partner_ltp)
        if action is None:
            write_audit_log(f"[IC][{self.strategy_id}][MTC][ACTIVATE] partner={partner_id} no "
                            f"longer actionable — no-op")
            return
        if action["action"] == MTC_MARKET_OUT:
            write_audit_log(f"[IC][{self.strategy_id}][MTC][ACTIVATE] partner={partner_id} "
                            f"ltp={partner_ltp} at/through cost → MARKET_OUT")
            self._mtc_market_out(partner, partner_ltp)       # ── EXIT_AGAIN_20270102 ── (asked again until it is done)
            return
        self._repin_partner(partner_id, action["cost_stop"])

    def _mtc_market_out(self, partner: LegCore, ltp: Optional[float], force: bool = False):
        """── EXIT_AGAIN_20270102 ── The move to cost closes the leg at the market, now or when process_due asks again."""
        closes = self._forced                        # ── ADJ_PART_FILL_20270102 ──
        self._close_leg(partner.leg_id, reason="MTC_MARKET_OUT", ltp_hint=ltp, force=force)
        self._rsi_drop(partner.leg_id, "MTC market-out")     # ── IC4_ICEFIELD_20261211 ──
        if not self._closed_since(closes):
            self._maybe_schedule_second(int(time.time()))    # ── IC4_ICEFIELD_20261211 ── H
            self._closed_since(closes)
        self._after_close_housekeeping()

    def _exit_open(self, leg: LegCore, reason: str, force: bool = False):
        """── EXIT_AGAIN_20270102 ── (DEF-493) The exit of a leg has failed, and its stop order is off. These three reasons have nothing
        else that asks again (a close of everything, the wings, 15:28 and 09:16 have): process_due does, also after a restart and when
        the price has gone back. (Not once the legs are put by for the night: they are `carried` then.)"""
        if reason not in ("SL", "TP", "MTC_MARKET_OUT") or self._core.state != G_OPEN:
            return
        self._rt[leg.leg_id]["exit_again"] = {"reason": reason, "force": bool(force), "at": int(time.time()) + _EXIT_RETRY_BACKOFF_S}
        self._persist_session()

    def _guarded(self, leg: LegCore) -> bool:
        """── EXIT_AGAIN_20270102 ── Zerodha shows a stop order armed for every part of the leg."""
        rt = self._rt[leg.leg_id]
        try:
            return bool(rt["gtt_ids"]) and len(rt["gtt_ids"]) >= len(rt["slices"]) and all(self.executor.get_gtt_status(g) == "active" for g in rt["gtt_ids"])
        except Exception:
            return False

    def _can_look(self, leg: LegCore) -> bool:
        """── EXIT_AGAIN_20270102 ── Can it be seen whether the leg was closed outside the app? The positions say it; when another strategy
        holds the contract too, only the stop orders and the orders do (closed_outside)."""
        bt, ex = _bt(), self.executor
        return bt.read_positions(ex) is not None and (not bt.LEDGER.shared(leg.symbol, self.strategy_id)
                                                      or (bt.read_gtts(ex) is not None and bt.read_orders(ex) is not None))

    def _say_again(self, rt: dict, what: str) -> bool:
        """── EXIT_AGAIN_20270102 ── False when the same was said about this leg less than five minutes ago."""
        said, now = rt.setdefault("_said", {}), time.time()
        if now - said.get(what, 0) < _EXIT_REALERT_S:
            return False
        said[what] = now
        return True

    def _repin_partner(self, partner_id: str, cost_stop: float):
        core = self._core
        partner = core.legs[partner_id]
        rt = self._rt[partner_id]

        self._rsi_drop(partner_id, "moved to cost (MTC)")   # ── IC4_ICEFIELD_20261211 ── R stops at MTC
        if self._paper or rt.get("phantom"):
            core.confirm_repin(partner_id)
            write_audit_log(f"[IC][{self.strategy_id}][MTC][{'PHANTOM' if rt.get('phantom') else 'PAPER'}] "
                            f"{partner.symbol} SL re-pinned to cost {cost_stop}")
            self._persist_session()   # IC_RESTART
            return

        # 1) cancel ALL partner GTTs, verified (cancel-first: see header)
        for gid in list(rt["gtt_ids"]):
            gone = False
            try:
                gone = self.executor.cancel_gtt_verified(gid)
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][MTC][CANCEL_ERR] gtt={gid} {e}")
            if not gone:
                write_audit_log(f"[IC][{self.strategy_id}][MTC][CANCEL_UNVERIFIED] gtt={gid} — "
                                f"KEEPING ORIGINAL SL (no repin, no market-out)")
                try:
                    notify_critical({"message":
                        f"{self.strategy_id} MTC: could not cancel GTT {gid} on {partner.symbol}. "
                        f"Partner stays on ORIGINAL SL {partner.sl}. "
                        f"DELETE MANUALLY in Kite if you want the cost stop.",
                        "severity": "error"})
                except Exception:
                    pass
                return   # protected at original SL — bounded deviation from D5
            # ── SAME_STRIKE_20270101 ── (DEF-437) it fired while it was being taken off: the leg is stopped out. A new stop
            # would stand on a leg that is gone and close another strategy's lots: the stop path takes over (the id stays).
            if _bt().stop_fired(self.executor, gid):
                write_audit_log(f"[IC][{self.strategy_id}][MTC][ALREADY_FIRED] {partner.symbol} gtt={gid} — no re-pin, the stop is the exit")
                self._short_stop_path(partner, None)
                return
            self._gtt_off(rt, gid)

        # 2) place cost-stop GTT(s); failure here = UNPROTECTED → market out
        placed = []
        buf = self._gtt_buffer(self._cfg())
        try:
            for chunk in rt["slices"]:
                gid = self.executor.place_gtt_sl_only_short(
                    symbol=partner.symbol, qty=chunk, sl_price=cost_stop,
                    limit_buffer=buf)
                placed.append(str(gid))
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][MTC][REPIN_PLACE_FAIL] {e} → MARKET_OUT partner (D5)")
            for gid in placed:      # don't leave partial protection armed
                try:
                    if self.executor.cancel_gtt_verified(gid) and not _bt().stop_fired(self.executor, gid):
                        continue
                except Exception:
                    pass
                rt["gtt_ids"].append(gid)     # ── SAME_STRIKE_20270101 ── (DEF-437) fired, or still there: _flatten_live counts what it has closed
            self._mtc_market_out(partner, None, force=bool(rt["gtt_ids"]))       # ── EXIT_AGAIN_20270102 ──
            return

        rt["gtt_ids"] = placed
        rt["gtt_retry"] = []          # ── DAY2_FEED_20261201 ── every slice re-pinned
        core.confirm_repin(partner_id)
        self._persist_session()   # IC_RESTART
        write_audit_log(f"[IC][{self.strategy_id}][MTC][LIVE] {partner.symbol} SL re-pinned to cost {cost_stop} "
                        f"gtts={placed}")
        record_alert("IC_MTC", f"{partner.symbol} SL moved to cost {cost_stop}",
                     severity="info", strategy_id=self.strategy_id,
                     symbol=partner.symbol, mode="live")

    # ── IC4_ICEFIELD_20261211 BEGIN ── H: Icefield's second condor ─────────
    # Both of today's condor shorts stopped (SL / cost stop / MTC market-out)
    # → a fresh condor (legs "<id>N": same lots, caps, stops, MTC; no target,
    # no adjustments, no RSI hold) delay_min after the later stop, if that is
    # no later than the cutoff. Off on a day the opening-drop rule (D) blocks
    # adjustments, and without adjust_on_sl — the backtest's rule. Once a day.
    # A restart after the condor has fully closed forgets a waiting H (the
    # session file is cleared with the group); it is logged, never guessed.
    H_STOP_REASONS = ("SL", "MTC_COST", "MTC_MARKET_OUT", "IV_SL")
    H_LATE_S = 300                     # opened at most 5 min after its time

    def _maybe_schedule_second(self, ts: int) -> None:
        core = self._core
        cfg = self._cfg()
        sc = self._second_cfg(cfg)
        if core is None or sc is None or self._second is not None:
            return
        today = _now_ist().strftime("%Y-%m-%d")
        if self._second_done == today or self._adjust_only:
            return
        base = [l for l in core.legs.values()
                if l.is_short and not l.is_adjust and not self._is_second(l)
                and not l.carried and (not l.entry_date or l.entry_date == today)]
        if len(base) != 2:
            return
        if any(l.state != L_CLOSED or l.exit_reason not in self.H_STOP_REASONS for l in base):
            return
        self._second_done = today
        if not self._adjust_enabled(cfg) or (getattr(self, "_adj_open_drop", None) and not getattr(self, "_open_drop_check", None)):   # ── CONTRACT_LIST_20261229 ──
            write_audit_log(f"[IC][{self.strategy_id}][SECOND] both shorts stopped — no second "
                            f"condor today (adjustments off: "
                            f"{getattr(self, '_adj_open_drop', None) or 'adjust_on_sl false'})")
            return
        due = int(ts) + sc["delay_s"]
        due_min = _min_of_day(datetime.fromtimestamp(due, tz=timezone(timedelta(hours=5, minutes=30))))
        if due_min > sc["cutoff_min"]:
            write_audit_log(f"[IC][{self.strategy_id}][SECOND] both shorts stopped — second condor "
                            f"would be due after the cutoff → none today")
            return
        self._second = {"due": due}
        write_audit_log(f"[IC][{self.strategy_id}][SECOND][SCHEDULED] both shorts stopped — "
                        f"second condor at {datetime.fromtimestamp(due).strftime('%H:%M:%S')}")
        record_alert("IC_SECOND_SCHEDULED",
                     f"{self.strategy_id}: both shorts stopped — a second condor is due at "
                     f"{datetime.fromtimestamp(due).strftime('%H:%M')}",
                     severity="info", strategy_id=self.strategy_id,
                     mode="paper" if self._paper else "live")
        self._persist_session()

    def _cancel_second(self, why: str) -> None:
        if self._second:
            write_audit_log(f"[IC][{self.strategy_id}][SECOND][CANCELLED] {why}")
            self._second = None

    def _open_second_condor(self, now_ts: int) -> bool:
        cfg = self._cfg_order()
        if cfg is None:                              # ── ENTRY_ON_TIME_20270101 ── (DEF-459) asked again until its time has passed
            return False
        sec, self._second, closes = self._second, None, self._forced
        core = self._core
        tag = f"[IC][{self.strategy_id}][SECOND]"
        mode = "paper" if self._paper else "live"

        def _again() -> bool:                        # ── ADJ_PART_FILL_20270102 ── at the next pass, unless everything was closed meanwhile
            self._second = sec
            return _skip(CLOSED) if self._closed_since(closes) else False

        CLOSED = "everything was closed meanwhile"

        def _skip(why: str, sev: str = "warning") -> bool:
            write_audit_log(f"{tag}[SKIP] {why}")
            record_alert("IC_SECOND_SKIPPED", f"{self.strategy_id}: no second condor — {why}",
                         severity=sev, strategy_id=self.strategy_id, mode=mode)
            self._persist_session()
            return False

        if core is None or self._second_cfg(cfg) is None:
            return _skip("Icefield second condor is off now")
        if self._adj_open_drop:                      # ── CONTRACT_LIST_20261229 ──
            return _skip(self._adj_open_drop, "info")
        if now_ts - int(sec.get("due") or now_ts) > self.H_LATE_S:
            return _skip("its time passed while the app was busy/away, or could not read the prices or the settings")
        if any(l.state == L_OPEN and l.is_short for l in core.legs.values()):
            return _skip("a short is open")
        if any(l.leg_id.endswith("N") and not l.is_adjust for l in core.legs.values()):
            return _skip("already opened today")
        if is_day_blocked(self.strategy_id):
            return _skip("MTM day-block")
        if not self._paper and _no_new_trades(self.strategy_id, "the second condor"):   # ── ACCOUNT_GUARD_20261224 ── new sold legs
            self._persist_session()
            return False
        try:
            if not load_global_config().get("trade_on", False):
                return _skip("trading is switched off")
            over = check_strategy_max_loss(self.strategy_id)
            if over == "SETTINGS_UNREADABLE":        # ── SETTINGS_KEPT_20270102 ── (DEF-470) asked again until its time has passed
                self._second = sec
                return False
            if over:
                return _skip("strategy max-loss reached")
        except Exception as e:
            return _skip(f"risk check failed {e!r}")
        if self._chain_provider is None:
            return _skip("no chain provider", "error")
        try:
            expiry, ce, pe, tokens = self._chain_provider()
        except Exception as e:
            expiry, ce, pe, tokens = None, [], [], {}
            write_audit_log(f"{tag} chain snapshot raised {e!r}")
        if expiry is None:                           # ── ENTRY_ON_TIME_20270101 ── (DEF-444) one refusal of Kite cost the second condor:
            write_audit_log(f"{tag} chain snapshot failed — asked again")      # asked again at the next pass, until its time has passed
            return _again()
        from app.engine.ic.ic_selection import select_ic_strikes
        legs_cfg = self._legs_cfg(cfg)
        # never the contract of today's adjustment buy (open or closed — the
        # backtest's rule): the two would net to zero at the broker, and every
        # exit check reads the broker's net quantity for this strategy.
        adj_syms = {l.symbol for l in core.legs.values() if l.is_adjust}
        if adj_syms:
            ce = [c for c in ce if c[1] not in adj_syms]
            pe = [c for c in pe if c[1] not in adj_syms]
        # ── OPEN_GUARD_20261217 ── LIVE: nor a contract held on the other side
        # on this account (another strategy's, or a wing of this condor still
        # open); unreadable holdings → not now, retried until its time passes
        _og_skip = None
        if not self._paper:
            _og_skip, _og_why = self.og_entry_skip("LIVE")
            if _og_why:
                return _again()
        sel = select_ic_strikes(legs_cfg, ce, pe, tokens, expiry, skip=_og_skip)
        try:                                               # ── PICK_RECORD_20261218 ── (TD-297) what the pick saw: log only
            from app.engine import pick_record as _PR
            _PR.note_ic(self.strategy_id, "PAPER" if self._paper else "LIVE", "SECOND", legs_cfg, ce, pe, sel)
        except Exception:
            pass
        if not sel.ok:
            return _skip(f"strike selection: {sel.skip_reason}")
        if sel.wing_absent:
            return _skip(f"hedge wing(s) {sel.wing_absent} missing")

        lot_size, freeze = self._lot_size(cfg), self._freeze_qty(cfg)
        today_str = _now_ist().strftime("%Y-%m-%d")
        expiry_str = sel.expiry.isoformat() if sel.expiry else ""
        new_legs: List[LegCore] = []
        rt_new: Dict[str, dict] = {}
        for lc in legs_cfg:
            lid = lc["id"]
            if int(lc.get("lots", 0)) <= 0 or lid not in sel.picks:
                continue
            pick = sel.picks[lid]
            nid = lid + "N"
            qty = int(lc["lots"]) * lot_size
            if self._paper_fallback:
                qty = self._twin_qty(nid, qty, lot_size, lc["opt_type"], pick.symbol)
            try:
                slices = slice_qty(qty, freeze, lot_size)
            except ValueError as e:
                return _skip(f"quantity: {e}", "error")
            sl = sl_price(lc["action"], pick.ltp, float(lc.get("sl_val") or 0), lc.get("sl_mode", "pct"))
            new_legs.append(LegCore(
                leg_id=nid, action=lc["action"], opt_type=lc["opt_type"],
                symbol=pick.symbol, qty=qty, entry_price=pick.ltp, sl=sl, tp=None,
                mtc_partner=(lc["mtc_partner"] + "N") if lc.get("mtc_partner") else None,
                wing_fallback=pick.fallback, entry_date=today_str, expiry=expiry_str))
            rt_new[nid] = {
                "token": sel.tokens.get(lid, 0), "slices": slices,
                "order_ids": [], "gtt_ids": [], "db_id": None,
                "paper": self._paper, "phantom": False, "second": True,
                "levels": {"action": lc["action"], "sl_val": float(lc.get("sl_val") or 0),
                           "sl_mode": lc.get("sl_mode", "pct"), "tp_val": 0.0, "tp_mode": "pct"},
            }
        if sum(1 for l in new_legs if l.is_short) != 2:
            return _skip("expected 2 shorts")
        if not self._paper:
            probe = GroupCore()
            for l in new_legs:
                probe.legs[l.leg_id] = l
            if not self._margin_ok(probe, cfg):
                return _skip("margin shortfall", "error")
            # ── OPEN_GUARD_20261217 ── claimed at once; refused → not now (re-armed)
            _why, _sym = _bt().open_claim_legs(self.strategy_id,
                                               [(l.symbol, l.action, int(l.qty)) for l in new_legs])
            if _why:
                _bt().open_refused(self.strategy_id, "OPEN", _sym, _why,
                                   where="second condor — retried until its time passes")
                return _again()
        if self._forced != closes:                   # ── ADJ_PART_FILL_20270102 ── (DEF-481) the last look before the legs are on the book
            try:
                _bt().LEDGER.unclaim(self.strategy_id, [l.symbol for l in new_legs])
            except Exception:
                pass
            return _skip(CLOSED)

        with self._mutex:
            self._rt.update(rt_new)
            core.add_second_legs(new_legs)
        ids = [l.leg_id for l in new_legs]
        write_audit_log(f"{tag}[ENTRY][{mode.upper()}] expiry={expiry_str} "
                        + " ".join(f"{l.leg_id}={l.symbol}@{l.entry_price}" for l in new_legs))
        entry_ts = int(time.time())
        if self._paper:
            for leg in new_legs:
                self._insert_row(leg, entry_ts, order_id="PAPER")
                core.leg_filled(leg.leg_id)
        else:
            try:
                _bt().LEDGER.reserve(self.strategy_id, {l.symbol: (-l.qty if l.is_short else l.qty)
                                                        for l in new_legs})
            except Exception:
                pass
            self._second_out = True                  # ── ADJ_PART_FILL_20270102 ──
            try:
                order = [i for i in ("L3N", "L4N", "L1N", "L2N") if i in core.legs] + \
                        [i for i in ids if i not in ("L3N", "L4N", "L1N", "L2N")]
                for lid in order:
                    leg = core.legs[lid]
                    if self._forced != closes:       # ── ADJ_PART_FILL_20270102 ──
                        return self._stop_second(new_legs, entry_ts, closes)
                    if not self._place_and_confirm(leg):
                        self._unwind_second(lid, ids, closes)
                        self._close_the_rest(closes)
                        return False
                    core.leg_filled(lid)
                self._second_out = False
                with self._mutex:                    # from here until they have their stop orders and rows no other thread closes them
                    late = self._forced != closes
                    if not late:
                        for leg in new_legs:
                            self._rt[leg.leg_id]["joining"] = True
                if late:                             # (closed while the last order was out)
                    return self._stop_second(new_legs, entry_ts, closes)
                for leg in new_legs:
                    self._anchor_on_fill(leg)
                for leg in new_legs:
                    if leg.is_short:
                        self._protect_short(leg)
                for leg in new_legs:
                    self._book_second(leg, entry_ts)
            finally:
                self._second_out = False
                for leg in new_legs:
                    self._rt[leg.leg_id].pop("joining", None)
                try:
                    _bt().LEDGER.release(self.strategy_id)
                    _bt().LEDGER.unclaim(self.strategy_id)    # ── OPEN_GUARD_20261217 ──
                except Exception:
                    pass
        self._persist_session()
        self._close_the_rest(closes)                 # ── ADJ_PART_FILL_20270102 ── (everything was closed meanwhile: before the messages)
        self._notify_entry(mode, only=ids)
        record_alert("IC_SECOND_OPENED",
                     f"{self.strategy_id}: second condor sold — "
                     + ", ".join(f"{l.leg_id} {l.symbol} @ {l.entry_price:g}" for l in new_legs),
                     severity="info", strategy_id=self.strategy_id, mode=mode)
        return True

    # ── ADJ_PART_FILL_20270102 BEGIN ── (DEF-481) everything is closed while the second condor's orders go out. What was opened takes the
    # ordinary way of closing: one thread for each leg, its wing stays as long as it is open, and a refused order is tried again.
    def _stop_second(self, legs: List[LegCore], entry_ts: int, closes: int) -> bool:
        for leg in legs:
            self._core.mark_dead(leg.leg_id)         # (only what was not opened)
        self._second_out = False
        mine = [l for l in legs if l.state in (L_OPEN, L_CLOSED)]
        for leg in mine:
            self._book_second(leg, entry_ts)
        write_audit_log(f"[IC][{self.strategy_id}][SECOND][STOPPED] everything was closed meanwhile — opened by then: {[l.leg_id for l in mine]}")
        record_alert("IC_SECOND_SKIPPED", f"{self.strategy_id}: no second condor — everything was closed meanwhile"
                     + (f". The {len(mine)} leg(s) that were opened by then are closed too" if mine else ""),
                     severity="warning", strategy_id=self.strategy_id, mode="live")
        self._close_the_rest(closes)
        return False

    def _book_second(self, leg: LegCore, entry_ts: int) -> None:
        """Its row in the trade book; closed at once when a close on another thread was quicker than the row."""
        rt = self._rt[leg.leg_id]
        self._insert_row(leg, entry_ts, order_id=(rt["order_ids"][0] if rt["order_ids"] else ""))
        if leg.state == L_CLOSED:
            self._close_row(leg)

    def _close_the_rest(self, closes: int) -> None:
        if self._forced != closes:
            if self._core.open_legs():
                self.force_square_off_all(reason=self._closing_reason or "MANUAL")
            else:
                self._core.finalize_if_done()
                self._after_close_housekeeping()
    # ── ADJ_PART_FILL_20270102 END ──

    def _unwind_second(self, dead_id: str, ids: List[str], closes: Optional[int] = None) -> None:
        """A second-condor leg's entry died: flatten the H legs that DID fill
        (shorts first) and mark the rest dead. The day's other legs (an ·ADJ
        still riding) are untouched — no group abort."""
        core = self._core
        filled = [core.legs[i] for i in ids if core.legs[i].state == L_OPEN]
        filled.sort(key=lambda l: (0 if l.is_short else 1, l.leg_id))
        stuck = []
        dead = core.legs.get(dead_id)
        if self._entry_filled(dead):           # ── SAME_STRIKE_20270101 ── also what an unconfirmed order has filled since
            unsure = (self._rt.get(dead_id) or {}).get("no_answer")          # ── ADJ_PART_FILL_20270102 ── (as in _unwind_after_dead)
            with _NA.last_try() as t:          # ── NO_ANSWER_20261228 ──
                st, _ = self._flatten_live(dead, reason="UNWIND", force=True)
            if unsure:
                self._rt[dead_id]["no_answer"] = True
            if st != "FLAT" and not t.gone:
                stuck.append(dead)
        if (self._rt.get(dead_id) or {}).get("entry_open") and dead not in stuck:
            stuck.append(dead)                 # ── SAME_STRIKE_20270101 ── its order may still fill
        for leg in list(filled):
            kept = self._covers_unsure(leg)    # ── NO_ANSWER_20261228 ── (asks Zerodha and tells the user: not under the lock)
            with self._mutex:                  # ── ADJ_PART_FILL_20270102 ── (everything is being closed on another thread: what it has begun it ends)
                rt = self._rt[leg.leg_id]
                busy = leg.state != L_OPEN or rt.get("_exiting") or (closes is not None and self._forced != closes and self._wing_held(leg) and not kept)
                if not busy:
                    rt["_exiting"] = True
            if busy:
                filled.remove(leg)
                continue
            if kept:
                stuck.append(leg)
                core.record_unwind(leg.leg_id, exit_price=leg.entry_price)
                continue
            st, px = "FAIL", None
            try:
                for _ in range(2):
                    with _NA.last_try() as t:  # ── NO_ANSWER_20261228 ──
                        st, px = self._flatten_live(leg, reason="UNWIND", force=True)
                    if t.gone:
                        st = "FLAT"
                    if st == "FLAT" or t.unsure:   # (unsure: the user has been told that the app sends no more)
                        break
            except BaseException:
                rt["_exiting"] = False
                raise
            if st != "FLAT" and t.unsure:      # ── NO_ANSWER_20261228 ──
                stuck.append(leg)
                self._alert_stuck(leg, "UNWIND", "unwind not confirmed — it may still be open, all of it or a part. Look under "
                                  "Orders and Positions in Kite, and close there only what is still open (shorts before wings)")
            elif st != "FLAT":
                stuck.append(leg)
                self._alert_stuck(leg, "UNWIND", "second-condor unwind not confirmed — position "
                                  "STILL OPEN at the broker, close it manually (shorts before wings)")
            core.record_unwind(leg.leg_id, exit_price=px if px is not None else leg.entry_price)
        for i in ids:
            core.mark_dead(i)
        msg = (f"{self.strategy_id}: second condor entry failed at {dead_id} — "
               f"{sum(l not in stuck for l in filled)} filled leg(s) closed" + (" · ⚠ legs still open — check Kite" if stuck else ""))
        write_audit_log(f"[IC][{self.strategy_id}][SECOND][UNWIND] {msg}")
        record_alert("IC_UNWOUND", msg, severity="error", strategy_id=self.strategy_id, mode="live")
        try:
            notify_critical({"message": msg, "severity": "error"})
        except Exception:
            pass
        core.finalize_if_done()
        self._after_close_housekeeping()
    # ── IC4_ICEFIELD_20261211 END ──

    # ── ADJ scheduling + activation ────────────────────────────────────
    def _schedule_adjust(self, src_leg_id: str, trigger_ts: int):
        cfg = self._cfg()
        if not self._adjust_enabled(cfg):
            return
        if src_leg_id.endswith("N"):                 # ── IC4_ICEFIELD_20261211 ── second condor: no adjustments
            return
        if self._adjust_cfg_for(cfg, src_leg_id) is None:
            write_audit_log(f"[IC][{self.strategy_id}][ADJ] {src_leg_id} stop exit — adjustment "
                            f"disabled/zero-lots for this leg → not armed")
            return
        _open = self._open_drop_check           # read first: the engine may settle it while a monitor thread is here
        if self._adj_open_drop and not _open:   # ── IC4_ICEFIELD_20261211 ── · CONTRACT_LIST_20261229
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][OPEN_DROP] {src_leg_id} stop exit — "
                            f"{self._adj_open_drop} → not armed")
            return
        aid = f"{src_leg_id}A"
        if self._core is not None and aid in self._core.legs:
            write_audit_log(f"[IC][{self.strategy_id}][ADJ] {aid} already exists → not re-armed")
            return
        if self._core is not None and self._core.state == G_CLOSED:
            # ── IC2_HEDGE_RACE_20261119 ── the engine stops calling process_due
            # once the condor is closed, so this adjustment could never open.
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][LOST] {src_leg_id} stop exit after the "
                            f"condor closed — adjustment NOT armed")
            record_alert("IC_ADJ_DROPPED",
                         f"{self.strategy_id} adjustment for {src_leg_id} not placed — the condor "
                         f"was already closed when its stop was booked",
                         severity="error", strategy_id=self.strategy_id,
                         mode="paper" if self._paper else "live")
            return
        act_ts = trigger_ts + self._adjust_delay_s(cfg)
        self._pending_adjust[src_leg_id] = act_ts
        write_audit_log(f"[IC][{self.strategy_id}][ADJ][ARMED] src={src_leg_id} activate_ts={act_ts}")
        self._persist_session()   # IC_RESTART (pending survives a restart)

    def _activate_adjust(self, src_leg_id: str, closes: Optional[int] = None):
        """closes: how often everything had been closed when this adjustment came up (ADJ_PART_FILL_20270102)."""
        closes = self._forced if closes is None else closes
        core = self._core
        cfg  = self._cfg_order()
        if cfg is None:                              # ── ENTRY_ON_TIME_20270101 ── (DEF-459) asked again, as after a chain that cannot be read
            self._pending_adjust[src_leg_id] = int(time.time()) + ADJ_CHAIN_RETRY_S
            write_audit_log(f"[IC][{self.strategy_id}][ADJ] the settings cannot be read — {src_leg_id} again in {ADJ_CHAIN_RETRY_S}s")
            self._closed_since(closes)               # ── ADJ_PART_FILL_20270102 ──
            self._persist_session()
            return
        src  = core.legs.get(src_leg_id)
        acfg = self._adjust_cfg_for(cfg, src_leg_id)
        if src is None or acfg is None:
            return
        if self._adj_open_drop:                      # ── CONTRACT_LIST_20261229 ── armed before the verdict was final
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][OPEN_DROP] {src_leg_id} — {self._adj_open_drop} → not bought")
            return

        now = _now_ist()
        if _min_of_day(now) >= ADJ_CUTOFF_MIN:
            # C2/b analog: activation past the last tradable minute → DROP.
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][DROPPED] src={src_leg_id} activation "
                            f"past {ADJ_CUTOFF_MIN//60:02d}:{ADJ_CUTOFF_MIN%60:02d} IST")
            record_alert("IC_ADJ_DROPPED",
                         f"{self.strategy_id} adjustment for {src_leg_id} dropped — "
                         f"activation past session cutoff",
                         severity="warning", strategy_id=self.strategy_id)
            return

        # ── DA3: fresh chain snapshot, fail CLOSED ─────────────────────
        if self._chain_provider is None:
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][NO_CHAIN_PROVIDER] cannot select strike → drop")
            record_alert("IC_ADJ_NO_STRIKE",
                         f"{self.strategy_id} adjustment for {src_leg_id} dropped — no chain provider",
                         severity="error", strategy_id=self.strategy_id)
            return
        try:
            expiry, ce_cands, pe_cands, tokens = self._chain_provider()
            _chain_err = None if expiry is not None else "CHAIN_EMPTY"
        except Exception as e:
            expiry, _chain_err = None, f"CHAIN_FAIL {e!r}"
        if self._forced != closes:                   # ── ADJ_PART_FILL_20270102 ── everything was closed while the prices were fetched
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][CLOSED] {src_leg_id} — everything was closed meanwhile → not bought")
            return
        if _chain_err is not None:
            # ── IC_ADJ_CHAIN_RETRY_20261121 ── retry a failed snapshot before
            # giving up; the pending entry keeps the wings held meanwhile.
            _n = self._adj_chain_tries.get(src_leg_id, 0) + 1
            if _n <= ADJ_CHAIN_RETRIES:
                self._adj_chain_tries[src_leg_id] = _n
                self._pending_adjust[src_leg_id] = int(time.time()) + ADJ_CHAIN_RETRY_S
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][CHAIN_RETRY] {src_leg_id} "
                                f"{_chain_err} — retry {_n}/{ADJ_CHAIN_RETRIES} in {ADJ_CHAIN_RETRY_S}s")
                self._closed_since(closes)           # ── ADJ_PART_FILL_20270102 ──
                self._persist_session()
                return
            self._adj_chain_tries.pop(src_leg_id, None)
            if _chain_err == "CHAIN_EMPTY":
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][CHAIN_EMPTY] → drop "
                                f"(after {ADJ_CHAIN_RETRIES} retries)")
                record_alert("IC_ADJ_NO_STRIKE",
                             f"{self.strategy_id} adjustment for {src_leg_id} dropped — empty chain",
                             severity="error", strategy_id=self.strategy_id)
            else:
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][{_chain_err}] → drop "
                                f"(after {ADJ_CHAIN_RETRIES} retries)")
                record_alert("IC_ADJ_NO_STRIKE",
                             f"{self.strategy_id} adjustment for {src_leg_id} dropped — chain snapshot failed",
                             severity="error", strategy_id=self.strategy_id)
            return
        self._adj_chain_tries.pop(src_leg_id, None)

        cands = ce_cands if src.opt_type == "CE" else pe_cands
        # ── BROKER_TRUTH_20261114 ── never BUY a contract another strategy is
        # SHORT (e.g. Velvet's or Timberwolf's short strike): the two would
        # cancel at the broker and the later exit could be refused for
        # margin. Take the next candidate under the cap instead. LIVE only —
        # the paper book keeps the backtest's pick.
        # ── OPEN_GUARD_20261217 ── …nor one THIS strategy is short, nor while
        # who holds what cannot be read (it used to buy blind then); the pick
        # is claimed before the order.
        _acap = float(acfg.get("premium_max") or 0)
        try:
            _aq = int(acfg.get("lots") or 0) * self._lot_size(cfg)
        except Exception:
            _aq = 0
        pick, _og_why = _bt().open_pick(
            cands, self.strategy_id, "BUY", _aq,
            lambda pool: select_strike(pool, cap=_acap, fallback_cheapest=False),
            live=not self._paper, log=write_audit_log, tag=f"[IC][{self.strategy_id}][ADJ]")
        try:                                               # ── PICK_RECORD_20261218 ── (TD-297) what the pick saw: log only
            from app.engine import pick_record as _PR
            _PR.note(self.strategy_id, "PAPER" if self._paper else "LIVE", "ADJ", f"{src_leg_id}A", "BUY",
                     src.opt_type, _acap, getattr(pick, "symbol", None), cands, px=getattr(pick, "ltp", None))
        except Exception:
            pass
        if pick is None and _og_why:
            _bt().open_refused(self.strategy_id, "BUY", "", _og_why,
                               where=f"adjustment for {src_leg_id} dropped", final=True)
            return
        if pick is None:
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][NO_STRIKE] src={src_leg_id} "
                            f"cap={acfg.get('premium_max')} → drop (fail closed)")
            record_alert("IC_ADJ_NO_STRIKE",
                         f"{self.strategy_id} adjustment for {src_leg_id}: no strike ≤ "
                         f"₹{acfg.get('premium_max')} — dropped",
                         severity="warning", strategy_id=self.strategy_id)
            return

        lot_size = self._lot_size(cfg)
        freeze   = self._freeze_qty(cfg)
        qty      = int(acfg["lots"]) * lot_size
        if self._paper_fallback:                    # ── IC_PAPER_FALLBACK_20261103 ── twin size
            qty = self._twin_qty(f"{src_leg_id}A", qty, lot_size, src.opt_type, None)
        try:
            slices = slice_qty(qty, freeze, lot_size)
        except ValueError as e:
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][CONFIG_FAIL] {e} → drop")
            return

        aid = f"{src_leg_id}A"
        leg = LegCore(
            leg_id=aid, action="BUY", opt_type=src.opt_type,
            symbol=pick.symbol, qty=qty, entry_price=pick.ltp,
            sl=sl_price("BUY", pick.ltp, float(acfg.get("sl_val") or 0),
                        acfg.get("sl_mode", "pct")),
            tp=tp_price("BUY", pick.ltp, float(acfg.get("tp_val") or 0),
                        acfg.get("tp_mode", "pct")),
            is_adjust=True, adjust_of=src_leg_id,
            entry_date=now.strftime("%Y-%m-%d"),
            expiry=expiry.isoformat() if hasattr(expiry, "isoformat") else str(expiry),
        )
        self._rt[aid] = {
            "token": tokens.get(pick.symbol, 0),
            "slices": slices, "order_ids": [], "gtt_ids": [],
            "db_id": None, "paper": self._paper, "phantom": False,
            "levels": {"action": "BUY", "sl_val": float(acfg.get("sl_val") or 0),       # ── IC_FILL_ANCHOR_20261102 ──
                       "sl_mode": acfg.get("sl_mode", "pct"), "tp_val": float(acfg.get("tp_val") or 0),
                       "tp_mode": acfg.get("tp_mode", "pct")},
            "trail": self._trail_spec(acfg, pick.ltp),   # ── IC4_ED2_20261213 ── T (None = no trail)
        }
        entry_ts = int(time.time())
        w = self._adj_open[src_leg_id] = {           # ── ADJ_PART_FILL_20270102 ── noted (LIVE: and saved) before the order goes out: _follow_adjust
            "leg": leg, "rt": {k: v for k, v in self._rt[aid].items() if k not in ("slices", "order_ids", "gtt_ids")}, "slices": list(slices),
            "ids": self._rt[aid]["order_ids"], "seen": {}, "taken": {}, "entry_ts": entry_ts, "day": now.strftime("%Y-%m-%d"), "out": True}
        if self._paper or self._forced != closes:    # (paper: nothing to follow. Or everything was closed: the last look before the order)
            self._adj_open.pop(src_leg_id)
        if self._forced != closes:
            self._rt.pop(aid, None)
            return

        if self._paper:
            core.add_adjust_leg(leg)
            self._insert_row(leg, entry_ts, order_id="PAPER")
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][PAPER] {aid} {leg.symbol}@{leg.entry_price} "
                            f"qty={qty} sl={leg.sl} tp={leg.tp}")
        else:
            # LIVE: place + confirm synchronously (engine thread, house-OK)
            try:                                       # ── BROKER_TRUTH_20261114 ──
                _bt().LEDGER.reserve(self.strategy_id, {leg.symbol: int(qty)})   # ── RESERVE_SIGNED_20261115 ── a long, real qty
            except Exception:
                pass
            # ── ADJ_PART_FILL_20270102 ── (DEF-446) WAS: anything but a complete fill dropped the adjustment, and with it the units that were
            # bought. What is bought is a leg; an order whose end nobody knows yet is followed until it has one (_adj_open).
            try:
                self._persist_session()
                with _adjustment():                    # ── ACCOUNT_GUARD_20261224 ── a running trade's own buy: always allowed
                    ok = self._place_and_confirm(leg)
                rt = self._rt[aid]
                w["seen"] = {str(o): [int(q), float(p or 0)] for o, (q, p) in zip(w["ids"], rt.get("entry_partial_fills") or [])}
                w["open"], over = rt.get("entry_open"), ok or not rt.get("entry_open")
                w["unknown"] = bool((rt.get("entry_dead") or {}).get("unknown"))      # (the last order had no answer: no_answer.py stays with it)
            finally:
                w["out"] = False                       # (from here on other threads may look at it too)
                self._rt.pop(aid, None)
                try:
                    _bt().LEDGER.release(self.strategy_id, {leg.symbol: 1})   # ── LEDGER_BOOT_20261115 ── only the adjustment's
                except Exception:
                    pass
            self._take_over(src_leg_id, w, fresh=True)
            if over:
                self._end_follow(src_leg_id, w)
            else:
                w["next"], w["told"] = entry_ts + ADJ_FOLLOW_S, self._clock()
                self._hold_claim(w)
                self._persist_session()
                self._adjust_unsure(w)
            return
        self._say_adjust(leg)

    # ── ADJ_PART_FILL_20270102 BEGIN ── (TD-456, DEF-446) what an adjustment buy has bought is a leg of the condor, however its order ended.
    # self._adj_open[src], from before the order until its end is known, also over a restart: leg = what was ordered; rt = what every leg made
    # of it starts with; slices / ids = the orders; seen = {order: [units, price]}, bought for certain; taken = what of it is a leg already.
    def _take_over(self, src: str, w: dict, fresh: bool = False, last: bool = False) -> Optional[bool]:
        """What is bought for certain and is not a leg yet becomes one: with its stop order at Zerodha, its row and its message. A later part of
        the same buy is a leg of its own (L1A, L1AA, …). When everything was closed meanwhile (w["sell"]: KILL, by hand), it is sold at once.
        None: of some of it nobody can say now whether the user has sold it already; look again (last: there is no next look)."""
        def news():
            out = []
            for oid, (q, px) in list(w["seen"].items()):
                q0, p0 = w["taken"].get(oid) or (0, 0.0)
                if q > q0:
                    px = px or w["leg"].entry_price
                    out.append((oid, q - q0, (q * px - q0 * (p0 or px)) / (q - q0), px))
            return out
        todo = news()
        if not todo or self._core is None:
            return False
        o, now = w["leg"], _now_ist()
        # learnt only after its contract had stopped trading: no leg that nobody could sell
        gone = not fresh and bool(o.expiry) and (o.expiry, ADJ_EXPIRED_MIN) <= (now.strftime("%Y-%m-%d"), _min_of_day(now))
        hand, ids = (0, []) if fresh or gone else self._sold_by_hand(w, sum(q for _, q, _, _ in todo))
        seen, wait = todo, hand is None
        if wait:
            since, sure = w.setdefault("since", self._clock()), ids
            if not last and self._clock() - since < ADJ_HAND_WAIT_S:
                return None
            # not longer without a stop order, as far as they are there for certain (sure); the others wait on, or the user is told at the end of the day
            hand, ids, todo, left = 0, [], [], (sum(q for _, q, _, _ in seen) if sure is None and last else sure or 0)
            for oid, q, price, px in seen:
                if left > 0:
                    todo.append((oid, min(q, left), price, px))
                    left -= q
            wait = [x[:2] for x in todo] != [x[:2] for x in seen]
            if not todo:
                return None
        else:
            w.pop("since", None)
        with self._adj_lock:
            if news() != seen:
                return False                         # another thread was quicker
            qty = sum(q for _, q, _, _ in todo)
            for oid, q, price, px in todo:           # (how many, and the average price of just those)
                q0, p0 = w["taken"].get(oid) or (0, 0.0)
                w["taken"][oid] = [int(q0) + q, (q0 * (p0 or px) + q * price) / (q0 + q)]
            if ids:
                _bt().claim_orders(ids)              # (they have served: no later look takes them for the sale of the rest)
            if gone or hand >= qty:
                self._persist_session()
            else:
                aid = f"{src}A"
                while aid in self._core.legs:
                    aid += "A"                       # (the trade book knows an adjustment by the A at the end)
                leg = LegCore.from_carry(dict(o.to_carry(), leg_id=aid, qty=qty - hand, entry_price=sum(q * p for _, q, p, _ in todo) / qty))
                leg.carried = False
                rt = self._rt[aid] = dict(copy.deepcopy(w["rt"]), order_ids=[x for x, _, _, _ in todo], gtt_ids=[], joining=True,
                                          slices=slice_qty(leg.qty, self._freeze_qty(self._cfg()), self._lot_size(self._cfg())) if hand or wait else [q for _, q, _, _ in todo])
                try:                                 # (saved after each step: a restart in between neither takes them twice nor places a second stop order)
                    self._core.add_adjust_leg(leg)
                    self._persist_session()
                    # ── IC_FILL_ANCHOR_20261102 ── SL/TP off the CONFIRMED FILL (was:
                    # the pick LTP, "fill-independent"). 2026-11-02 L2·ADJ: picked at
                    # 91.20, bought at 88.30 → SL 63.84 / TP 182.40 vs the backtest's
                    # 61.42 / 175.50 off its own entry; anchored on the fill: 61.81 / 176.60.
                    self._anchor_on_fill(leg)
                    self._protect_adjust_long(leg)
                    self._persist_session()
                    self._insert_row(leg, w["entry_ts"], late=not fresh, order_id=rt["order_ids"][0])
                finally:
                    rt["joining"] = False            # (_close_leg leaves it alone until here)
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][LIVE] {aid} {leg.symbol}@{leg.entry_price} "
                                f"qty={leg.qty} sl={leg.sl} tp={leg.tp} gtts={rt['gtt_ids']}")
        joined = not gone and hand < qty
        if joined and w.get("sell"):
            self.force_square_off_all(reason=w["sell"])            # (before the messages: Telegram may take its time)
        if hand:
            self._tell("IC_ADJ_BY_HAND", f"{self.strategy_id}: {hand} of the {qty} {o.symbol} that the adjustment {o.leg_id} had bought were already sold in Kite, not by the "
                       f"app. The app does not count them: take their result from Kite." + (f" It goes on with the other {qty - hand}." if hand < qty else ""), o)
        if gone:
            self._tell("IC_ADJ_EXPIRED", f"{self.strategy_id}: {qty} {o.symbol} ({o.leg_id}) were bought, and the app learnt of it only after the option had stopped trading. "
                       f"They cannot be sold any more: the exchange settles them. Take the result from Kite.", o)
        if joined:
            self._say_adjust(leg)
            if w.get("sell") and leg.state == L_OPEN:              # (everything was closed in just these seconds)
                self.force_square_off_all(reason=w["sell"])
        return None if wait else joined

    def _end_follow(self, src: str, w: dict, over: bool = True) -> None:
        """Nobody asks about this buy any more: it is over, or the day is (over=False)."""
        with self._adj_lock:
            if self._adj_open.get(src) is not w:
                return                               # another thread was quicker
            self._adj_open.pop(src)
            try:
                _bt().LEDGER.unclaim(self.strategy_id, [w["leg"].symbol])    # ── OPEN_GUARD_20261217 ──
            except Exception:
                pass
            self._after_close_housekeeping()         # (saves; a condor that is closed and waits for nothing any more clears its file)
        o, known, wanted = w["leg"], sum(q for q, _ in w["taken"].values()), sum(int(c) for c in w["slices"])
        more = sum(int(q) for q, _ in w["seen"].values()) - known
        write_audit_log(f"[IC][{self.strategy_id}][ADJ][END] {o.leg_id} {o.symbol} bought={known} of {wanted} over={over}")
        sold = " They are sold, because everything was closed." if w.get("sell") else ""
        if more > 0:
            self._tell("IC_ADJ_UNKNOWN", f"{self.strategy_id}: until the end of the day nobody could say how the order for {o.symbol} ({o.leg_id}) ended for {more} of {wanted} units: they were bought, "
                       f"but Zerodha's lists do not show whether they are still in the account. The app does not watch these {more}, and there is no stop order on them. "
                       f"Look at Positions in Kite and sell there what the app does not show.", o)
        elif not over:
            self._tell("IC_ADJ_UNKNOWN", f"{self.strategy_id}: until the end of the day nobody could say how the order {w.get('open') or ''} for {o.symbol} ({o.leg_id}, BUY {wanted}) "
                       f"ended. {known} are known to be bought, and the app has taken care of them; it does not watch what may have been bought besides. "
                       f"Look at Positions in Kite and sell there what the app does not show.", o)
        elif not known:
            record_alert("IC_ADJ_DROPPED", f"{self.strategy_id} adjustment {o.leg_id} entry failed, nothing was bought — dropped",
                         severity="error", strategy_id=self.strategy_id, mode="live")
        elif known < wanted:
            rest = ("nobody can say yet whether the rest was bought too: look at Orders and Positions in Kite" if w.get("unknown") else "the rest of the order was not filled")
            record_alert("IC_ADJ_PART", f"{self.strategy_id}: the adjustment {o.leg_id} bought {known} of {wanted} {o.symbol}, {rest}."
                         + (sold or f" The app treats these {known} like a complete adjustment, with their own stop."),
                         severity="warning", strategy_id=self.strategy_id, symbol=o.symbol, mode="live")

    def _say_adjust(self, leg: LegCore) -> None:
        try:
            notify_trade_entry({
                "strategy_id": self.strategy_id,
                "mode": "paper" if self._paper else "live",
                "symbol": leg.symbol, "side": leg.leg_id,
                "action": getattr(leg, "action", "") or "BUY",   # ── TRADE_SIDE_20261216 ── (TD-253) adjustments are bought legs
                "entry_price": leg.entry_price, "quantity": leg.qty,
                "sl": leg.sl, "tp": leg.tp,
            })
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][TG_ENTRY_FAIL] {e}")
        record_alert("IC_ADJUST",
                     f"{self.strategy_id} adjustment {leg.leg_id}: BUY {leg.symbol} @ {leg.entry_price}",
                     severity="info", strategy_id=self.strategy_id,
                     symbol=leg.symbol,
                     mode="paper" if self._paper else "live")
        self._persist_session()   # IC_RESTART

    def _tell(self, code: str, msg: str, leg: LegCore) -> None:
        record_alert(code, msg, severity="error", strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")
        try:
            notify_critical({"message": msg, "severity": "error"})
        except Exception:
            pass

    def _adjust_unsure(self, w: dict) -> None:
        o, known = w["leg"], sum(q for q, _ in w["taken"].values())
        more = sum(int(q) for q, _ in w["seen"].values()) - known
        if more > 0:
            self._tell("IC_ADJ_OPEN", f"{self.strategy_id}: nobody can say yet how the order for {o.symbol} ({o.leg_id}) ended for {more} units: they were bought, but Zerodha's lists do not "
                       f"show whether all of them are still in the account. So far {'they are not sold' if w.get('sell') else 'there is no stop order on them'}. The app goes on asking. "
                       f"Look at Positions in Kite.", o)
            return
        care = ("sells what it has bought, because everything was closed" if w.get("sell") else "takes over what it has bought, with a stop order")
        self._tell("IC_ADJ_OPEN", f"{self.strategy_id}: nobody can say yet how the order {w.get('open') or ''} for {o.symbol} ({o.leg_id}, BUY {sum(int(c) for c in w['slices'])}) ended: "
                   f"neither filled nor cancelled. {known} are known to be bought so far. The app goes on asking and {care}. Look at Orders in Kite.", o)

    def _hold_claim(self, w: dict) -> None:
        """Meanwhile the option counts as this strategy's for the others (a claim runs out by itself: renewed at every look)."""
        rest = sum(int(c) for c in w["slices"]) - sum(q for q, _ in w["taken"].values())
        try:
            _bt().LEDGER.claim(w["leg"].symbol, self.strategy_id, "BUY", max(1, rest))
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][CLAIM_ERR] {w['leg'].symbol} {e!r}")

    def _adjust_look(self, w: dict, patience: float) -> bool:
        """Are all orders of this buy over? What each has bought goes into w["seen"]. One that still works is cancelled."""
        leg = w["leg"]
        if w.get("lost"):                            # the app was ended while the order was out: was one sent whose number is not noted?
            book = _bt().read_orders(self.executor)
            if book is None:
                return False
            owners = _bt().order_owners()
            for o in book:
                oid, t = str(o.get("order_id") or ""), _fill_pick().order_ts(o)
                if (oid and oid not in w["ids"] and str(o.get("tradingsymbol") or "") == leg.symbol and str(o.get("transaction_type") or "").upper() == "BUY"
                        and (_bt()._app_tag(o) or oid in owners) and (owners.get(oid) or (self.strategy_id, True))[0] == self.strategy_id
                        and t is not None and t >= w["entry_ts"] - 2):
                    w["ids"].append(oid)
            w["lost"] = False
        over = True
        for n, oid in enumerate(list(w["ids"])):
            try:
                i = self.executor.get_order_fill(str(oid)) or {}
            except Exception:
                i = {}
            st, q, px = str(i.get("status") or "").upper(), int(i.get("filled_qty") or 0), float(i.get("avg_price") or 0)
            if st != "COMPLETE" and st not in _DEAD_ORDER_STATUSES:
                r = drive_exit_order(self.executor, str(oid), symbol=leg.symbol, side="BUY", chase_s=0, settle_s=patience, repeg=False,
                                     log=write_audit_log, sleep=self._sleep, clock=self._clock)
                if r.outcome == "UNRESOLVED":
                    over, w["open"] = False, str(oid)
                st, q, px = str(r.status or "").upper(), r.filled_qty, r.avg_price
            if st == "COMPLETE" and not q and n < len(w["slices"]):
                q = int(w["slices"][n])
            if q > int((w["seen"].get(str(oid)) or [0])[0]):
                w["seen"][str(oid)] = [q, px]
        return over

    def _sold_by_hand(self, w: dict, qty: int):
        """(how many of these `qty` units the user has already sold in Kite, by which orders): the account has fewer, and sales that are not
        the app's explain it. (The positions alone are no proof: they can lag behind a fill.) On them no stop order may go: it would open a short.
        (None, n): that cannot be told now; n of them are there for certain, beside what the legs hold (None: not known either)."""
        leg, bt = w["leg"], _bt()
        try:
            there = self._observed_qty(leg)
            both = there is None and bt.LEDGER.shared(leg.symbol, self.strategy_id)      # (another strategy is in the option too)
            if there is None and not both:
                return None, None
            on = [l for l in self._core.open_legs() if l.symbol == leg.symbol and not l.is_short]
            mine = sum(l.qty for l in on)
            if both:                                 # (what is left for this strategy when the others' units are taken off)
                there = bt.lots_left(self.executor, leg.symbol, self.strategy_id, False)
                if there is None:
                    return None, None
            short = mine + qty - there
            if short <= 0:
                return 0, []
            lot = max(1, self._lot_size(self._cfg()))
            sure = max(0, min(qty, there - mine)) // lot * lot
            # a stop order of a part that is a leg already may have fired, and the stop monitor has not booked it yet: its sale is no sale by hand
            gtts, book = bt.read_gtts(self.executor), bt.read_orders(self.executor)
            if gtts is None or book is None:
                return None, sure
            own, fired, sold = {str(g) for l in on for g in self._rt[l.leg_id].get("gtt_ids") or []}, set(), 0
            for g in gtts:
                res = [o.get("result") or {} for o in g.get("orders") or []]
                names = {str(i) for i in ((r.get("order_result") or {}).get("order_id") or r.get("order_id") for r in res) if i}
                if str(g.get("id")) in own:          # (the user can have stop orders of their own in this option: those are sales by hand)
                    fired |= names
                    if (not names and str(g.get("status") or "").lower() == "triggered"
                            and not any(str((r.get("order_result") or {}).get("status") or "").lower() == "failed" for r in res)):
                        return None, sure            # (it does not name its order yet)
                    sold += sum(int(o.get("filled_quantity") or 0) for o in book if str(o.get("order_id")) in names)
            # what closed a part that is not open any more is booked already: no sale by hand either
            past = [self._rt.get(l.leg_id) or {} for l in self._core.legs.values() if l.symbol == leg.symbol and l not in on]
            done = {str(i) for rt in past for i in [*str(rt.get("exit_order_id") or "").split(","), *(rt.get("exit_fill_oids") or [])] if i}
            if both:
                if sold:
                    return None, sure                # (the stop monitor books it at its next look; then the rest can be told)
                n = int(bt.closed_outside(self.executor, leg.symbol, self.strategy_id, False, want=mine + qty, entry_ts=w["entry_ts"],
                                          entry_order_id=(w["ids"] or [None])[0], own_ids=done)[0])
                return (min(qty, n), []) if n else (None, sure)      # (0: not proven, which is not the same as nothing sold)
            ours = bt.app_order_ids() | fired | done
            hand = [o for o in book if str(o.get("tradingsymbol") or "") == leg.symbol and str(o.get("transaction_type") or "").upper() == "SELL"
                    and int(o.get("filled_quantity") or 0) and str(o.get("order_id")) not in ours and not bt._app_tag(o)
                    and (_fill_pick().order_ts(o) or 0) >= w["entry_ts"]]
            return max(0, min(sum(int(o["filled_quantity"]) for o in hand), short - sold, qty)), [str(o["order_id"]) for o in hand]
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][ADJ][HAND_ERR] {leg.symbol} {e!r}")
            return 0, []

    def _follow_adjust(self, src: str, now_ts: int, patience: float = 0.0) -> None:
        """One more look at an adjustment buy that had no end."""
        w = self._adj_open.get(src)
        if w is None or w.get("out") or self._core is None:
            return
        now = _now_ist()
        old = w["day"] != now.strftime("%Y-%m-%d")   # (Zerodha lists the orders of today only)
        last = old or _min_of_day(now) >= ADJ_FOLLOW_UNTIL_MIN
        over = not old and self._adjust_look(w, patience)
        clear = old or self._take_over(src, w, last=last) is not None
        if last or (over and clear):
            self._end_follow(src, w, over)
            return
        w["next"] = now_ts + ADJ_FOLLOW_S
        self._hold_claim(w)
        if self._clock() - float(w.get("told") or 0) >= _EXIT_REALERT_S:
            w["told"] = self._clock()
            self._adjust_unsure(w)

    def _look_once_more(self) -> None:
        """Everything is closed: one patient look at a buy that is still followed (one: the next tries of a close come every 20 seconds)."""
        for src, w in list(self._adj_open.items()):
            if not w.get("waited") and not w.get("out"):
                w["waited"] = True
                self._follow_adjust(src, int(time.time()), patience=6.0)
    # ── ADJ_PART_FILL_20270102 END ──

    # ==================================================================
    # BACKSTOP HANDOFF (ic_gtt_monitor → here; monitor never mutates)
    # ==================================================================

    def on_backstop_leg_exit(self, *, leg_id: str, exit_price: float, reason: str,
                             exit_order_id: Optional[str] = None):
        core = self._core
        if core is None:
            return
        leg = core.legs.get(leg_id)
        if leg is None or leg.state != L_OPEN:
            return
        # ── FILL_TRUTH_20261102 ── a leg can never be closed by its own entry
        # order (2026-11-02: L1·ADJ booked at its entry BUY). Refuse; the
        # monitor re-resolves on its next sweep.
        rt = self._rt.setdefault(leg_id, {})
        ids = [x for x in str(exit_order_id or "").split(",") if x]
        own = {str(x) for x in (rt.get("order_ids") or [])}
        if ids and own.intersection(ids):
            write_audit_log(f"[IC][{self.strategy_id}][FILL_TRUTH][REFUSED] {leg_id} "
                            f"{leg.symbol} exit order {exit_order_id} is the leg's own "
                            f"ENTRY — close NOT booked")
            record_alert("IC_EXIT_FILL_REFUSED",
                         f"{self.strategy_id}: {leg.symbol} ({leg_id}) — the exit fill "
                         f"offered was the leg's own entry order; not booked. Check Kite.",
                         severity="error", strategy_id=self.strategy_id)
            return
        if ids:
            rt["exit_order_id"] = ",".join(ids)
        if leg.is_short and reason == "SL":
            # GTT filled at broker → run the FULL stop path with a known fill
            self._short_stop_path(leg, ltp_hint=exit_price,
                                  already_filled_at=exit_price)
            return
        with self._mutex:
            if leg.state != L_OPEN:
                return
        core.close_leg(leg_id, exit_price, reason)
        self._finish_close(leg)
        core.finalize_if_done()
        self._after_close_housekeeping()

    # ==================================================================
    # GENERIC CLOSE / FORCED EXITS
    # ==================================================================

    def _close_leg(self, leg_id: str, *, reason: str, ltp_hint=None,
                   force=False, strict=False) -> bool:
        """Returns True when the leg is CLOSED after this call (or already
        was). strict=True (morning square-off): a live order failure leaves
        the leg OPEN for retry instead of booking a fictitious close."""
        core = self._core
        leg = core.legs.get(leg_id)
        if leg is None:
            return True
        with self._mutex:
            if leg.state != L_OPEN:
                return True
            if self._rt[leg_id].get("_exiting") or self._rt[leg_id].get("joining"):      # ── ADJ_PART_FILL_20270102 ── + joining (_take_over)
                return False
            self._rt[leg_id]["_exiting"] = True

        if not (self._paper or self._rt[leg_id].get("phantom")) \
                and time.time() < float(self._rt[leg_id].get("exit_retry_at") or 0):
            with self._mutex:
                self._rt[leg_id]["_exiting"] = False
            return False       # ── IC_EXIT_CONFIRM_20261026 ── stuck-leg backoff
        if self._paper or self._rt[leg_id].get("phantom"):
            px = self._premium(leg.symbol, ltp_hint)
            # ── BROKER_SESSION_GUARD_20261022 ── 2026-10-22: no Kite login →
            # the 09:16 PAPER morning close booked every carried leg AT ENTRY
            # (fake ₹0). A STRICT close with no price now behaves like LIVE:
            # leg stays OPEN, engine retries, closes at the first real price.
            if px is None:
                if strict and not self._rt[leg_id].get("phantom"):
                    with self._mutex:
                        self._rt[leg_id]["_exiting"] = False
                    self._noprice_note(leg, reason, deferred=True)
                    return False
                if not self._rt[leg_id].get("phantom"):
                    self._noprice_note(leg, reason, deferred=False)
                px = leg.entry_price
        else:
            status, px = self._flatten_safe(leg, reason=reason, force=force,
                                            strict=strict)
            if status == "DEFER":
                return False   # armed GTT owns this exit; backstop closes it
            if status == "FAIL":
                # strict path: order could not be placed — leg stays OPEN,
                # _exiting cleared for the next retry iteration.
                with self._mutex:
                    self._rt[leg_id]["_exiting"] = False
                if not strict:
                    self._exit_open(leg, reason, force)      # ── EXIT_AGAIN_20270102 ──
                return False
            if px is None:
                px = self._premium(leg.symbol, ltp_hint)
                if px is None:      # ── BROKER_SESSION_GUARD_20261022 ──
                    self._noprice_note(leg, reason, deferred=False)
                    px = leg.entry_price
        core.close_leg(leg_id, px, reason)
        self._finish_close(leg)
        return True

    def _drop_pendings(self, why: str) -> None:      # ── ADJ_PART_FILL_20270102 ──
        self._pending_adjust.clear()
        self._pending_mtc.clear()
        self._cancel_second(why)                     # ── IC4_ICEFIELD_20261211 ── (DEF-481: also of a condor that is closed by now)

    def _closed_since(self, closes: int) -> bool:    # ── ADJ_PART_FILL_20270102 ──
        """Was everything closed since `closes` was read? Then nothing stays on the list. (Asked AFTER something was put there: the close
        counts first and clears the list last, so one of the two always sees the other.)"""
        if self._forced == closes:
            return False
        self._drop_pendings("everything was closed meanwhile")
        return True

    def force_square_off_all(self, reason: str = "EOD") -> int:
        """MTM / MANUAL / legacy-EOD — flatten everything, shorts first."""
        with self._mutex:                        # ── ADJ_PART_FILL_20270102 ── nothing is bought after this on a decision from before it
            self._forced += 1
            if self._core is not None and self._core.state == G_OPEN:
                self._core.state, self._closing_reason = G_CLOSING, reason
        self._drop_pendings(f"square-off {reason}")
        for w in list(self._adj_open.values()):
            w["sell"] = reason                   # what it has bought is sold as soon as that is known (_take_over)
        core = self._core
        if core is None or core.state not in (G_OPEN, G_CLOSING):
            self._after_close_housekeeping()
            self._look_once_more()
            return 0
        with self._mutex:
            core.state = G_CLOSING
        self._closing_reason = reason            # ── IC_EXIT_CONFIRM_20261026 ──
        self._persist_session()
        legs = sorted(core.open_legs(), key=lambda l: (0 if l.is_short else 1, l.leg_id))
        n, tried = 0, set()
        for leg in legs:
            if self._wing_held(leg):
                continue
            if not self._rt[leg.leg_id].get("joining"):
                tried.add(leg.leg_id)
            if self._close_leg(leg.leg_id, reason=reason, force=True):
                n += 1
                self._persist_session()          # ── ADJ_PART_FILL_20270102 ── (ended in the middle: the next start knows what is closed already)
        with self._adj_lock:                     # ── ADJ_PART_FILL_20270102 ── an adjustment was joining: it has its stop order and its row now.
            pass                                 # (Last: the sold legs above do not wait for it.)
        for leg in [l for l in core.open_legs() if l.is_adjust and l.leg_id not in tried]:
            if self._close_leg(leg.leg_id, reason=reason, force=True):
                n += 1
        self._drop_pendings(f"square-off {reason}")      # (a stop that was booked while all this was closed has armed them again)
        core.finalize_if_done()
        self._after_close_housekeeping()
        self._look_once_more()
        write_audit_log(f"[IC][{self.strategy_id}][SQUAREOFF] reason={reason} closed={n} state={core.state}")
        return n

    # ── IC_V2 ── DA5: expiry-day 15:28 closes ONLY legs entered today ──
    def expiry_square_off(self, today_str: str) -> int:
        core = self._core
        if core is None or core.state not in (G_OPEN, G_CLOSING):
            return 0
        targets = [l for l in core.open_legs()
                   if l.expiry == today_str and l.entry_date == today_str]
        if not targets:
            return 0
        # ── ADJ_PART_FILL_20270102 ── nothing is bought any more, and what a buy that hangs still brings is sold at once
        self._forced += 1
        self._drop_pendings("expiry day 15:28")
        for w in list(self._adj_open.values()):
            w["sell"] = w.get("sell") or "EOD"
        targets.sort(key=lambda l: (0 if l.is_short else 1, l.leg_id))
        n = 0
        for leg in targets:
            if self._wing_held(leg):
                continue
            if self._close_leg(leg.leg_id, reason="EOD", force=True):
                n += 1
        core.finalize_if_done()
        self._after_close_housekeeping()
        write_audit_log(f"[IC][{self.strategy_id}][EXPIRY_SQUAREOFF] date={today_str} closed={n}")
        return n

    # ==================================================================
    # IC_V2 — ONE_NIGHT_MAX: carry commit / restore / morning close
    # ==================================================================

    def commit_carry(self, mode: str) -> bool:
        """Session end, non-expiry entry day: persist the open legs. Legs
        stay OPEN in memory (evening display); GTTs stay armed at the broker
        (D3). Pending MTC/ADJ are DROPPED (backtest parity)."""
        core = self._core
        if core is None or core.state not in (G_OPEN, G_CLOSING):
            return False
        if self._carry_committed:
            return True
        for src in list(self._adj_open):         # ── ADJ_PART_FILL_20270102 ── what a buy without an end has bought belongs on this list
            self._follow_adjust(src, int(time.time()), patience=6.0)
        if self._adj_open:                       # (the engine asks again; at 15:55 _follow_adjust ends it)
            write_audit_log(f"[IC][{self.strategy_id}][CARRY] waits for the end of the order for {[w['leg'].symbol for w in self._adj_open.values()]}")
            return False
        if self._pending_mtc or self._pending_adjust:
            write_audit_log(f"[IC][{self.strategy_id}][CARRY] dropping pending at commit "
                            f"mtc={list(self._pending_mtc)} "
                            f"adjust={list(self._pending_adjust)} (parity: "
                            f"pendings never survive the session)")
            self._pending_mtc.clear()
            self._pending_adjust.clear()
        for leg in core.open_legs():             # ── EXIT_AGAIN_20270102 ──
            if self._rt[leg.leg_id].pop("exit_again", None) and not self._guarded(leg):
                self._rt[leg.leg_id]["_bare"] = True
        try:
            leg_dicts = core.carry_snapshot()   # DA5 assert inside
        except RuntimeError as e:
            write_audit_log(f"[IC][{self.strategy_id}][CARRY][ASSERT_FAIL] {e}")
            try:
                notify_critical({"message": f"{self.strategy_id} CARRY ASSERT: {e}. "
                                            f"NOT carrying — investigate now.",
                                 "severity": "error"})
            except Exception:
                pass
            return False
        if not leg_dicts:
            return False
        rt_out = {}
        for d in leg_dicts:
            lid = d["leg_id"]
            rt = self._rt.get(lid) or {}
            rt_out[lid] = {
                "token": rt.get("token", 0),
                "slices": list(rt.get("slices") or []),
                "gtt_ids": list(rt.get("gtt_ids") or []),
                "db_id": rt.get("db_id"),
                "phantom": bool(rt.get("phantom")),
                # ── FILL_TRUTH_20261102 ── survive a restart: exit-fill scoping
                "order_ids": [str(x) for x in (rt.get("order_ids") or [])],
                "entry_ts": rt.get("entry_ts"),
                "exit_order_id": rt.get("exit_order_id"),
                # ── EXIT_AGAIN_20270102 ── what of it is closed already
                "exit_fills": [list(x) for x in rt.get("exit_fills") or []], "exit_fill_oids": [str(x) for x in rt.get("exit_fill_oids") or []],
            }
        payload = {
            "entry_date": _now_ist().strftime("%Y-%m-%d"),
            "committed_at": _now_ist().isoformat(timespec="seconds"),
            "group_id": self._group_id,
            "paper": self._paper,
            "paper_fallback": self._paper_fallback,       # ── IC_PAPER_FALLBACK_20261103 ──
            "mode": mode,
            "adjust_only": self._adjust_only,
            "mtc_fired": core.mtc_fired,
            "double_sl_minute": core.double_sl_minute,
            "legs": leg_dicts,
            "rt": rt_out,
        }
        ok = ic_carry_store.save_carry(self.strategy_id, payload)
        if not ok:
            try:
                notify_critical({"message":
                    f"{self.strategy_id}: CARRY SNAPSHOT SAVE FAILED — an app restart "
                    "tonight will FORGET the open overnight position. Fix "
                    "disk/permissions or square off manually.",
                    "severity": "error"})
            except Exception:
                pass
            record_alert("IC_CARRY_FAIL", f"{self.strategy_id} carry snapshot save FAILED",
                         severity="error", strategy_id=self.strategy_id)
            return False
        self._carry_committed = True
        self._carry_entry_date = payload["entry_date"]
        for leg in core.open_legs():             # ── EXIT_AGAIN_20270102 ──
            if self._rt[leg.leg_id].pop("_bare", None):
                self._alert_stuck(leg, "overnight", "Zerodha has refused its exit until now. It stays open overnight without a stop order. "
                                                    "The app closes it at the next open. Check it in Kite")
        # ── IC_CARRY_FLAG_20260814 BEGIN ────────────────────────────────
        # (D1 root fix, 2026-08-14 incident) Mark the IN-MEMORY legs as
        # carried AT COMMIT TIME. Previously `carried` was set only on the
        # boot-restore paths (from_carry / adopt_as_carry), so a process
        # that SURVIVED the night held legs with carried=False — next
        # morning has_carried_open() was False, the carry-morning machine
        # (pre-market GTT teardown, first-candle hold, 09:16 square-off)
        # was silently bypassed, and the book stayed open all day while
        # the engine fired IC_LATE_SKIP at 09:20. Safe on the entry-day
        # evening: tick exits are suppressed only under carried AND
        # _carry_hold (on_tick), and the same-day restart guard in
        # ICEngine._step (today <= carry_entry_date) keeps the morning
        # machine disarmed until a strictly later date.
        for _leg in core.open_legs():
            _leg.carried = True
        # ── IC_CARRY_FLAG_20260814 END ──────────────────────────────────
        ic_carry_store.clear_session(self.strategy_id)   # IC_RESTART: carry file takes over
        record_alert("IC_CARRY",
                     f"{self.strategy_id} carrying {len(leg_dicts)} leg(s) overnight — "
                     f"closes at next session open window.",
                     severity="info", strategy_id=self.strategy_id,
                     mode="paper" if self._paper else "live")
        try:
            # ── CLOSE_MSG_FIX_20261029 ── was notify_manual_exit ("POSITION
            # CLOSED · Manual · ₹0") while the legs stay open
            from app.api.telegram_api import notify_overnight_carry
            notify_overnight_carry({
                "strategy_id": self.strategy_id,
                "mode": "paper" if self._paper else "live",
                "symbol": ", ".join(d["symbol"] for d in leg_dicts),
                "side": "CARRY",
                "entry_price": None, "exit_price": None,
                "quantity": sum(int(d["qty"]) for d in leg_dicts),
                "pnl": None, "reason": "OVERNIGHT_CARRY_COMMITTED",
            })
        except Exception:
            pass
        return True

    def restore_carry_payload(self, payload: dict) -> bool:
        """Boot-time restore (DA1). Rebuilds core+rt with carried legs."""
        with self._mutex:
            if self._core is not None and self._core.state in (G_OPEN, G_CLOSING):
                write_audit_log(f"[IC][{self.strategy_id}][CARRY][RESTORE] active group present — "
                                "refusing to overwrite")
                return False
            try:
                legs = payload.get("legs") or []
                core = GroupCore.restore_carry(
                    legs,
                    mtc_fired=bool(payload.get("mtc_fired")),
                    double_sl_minute=bool(payload.get("double_sl_minute")),
                )
                if not core.legs:
                    return False
                rt_in = payload.get("rt") or {}
                rt: Dict[str, dict] = {}
                for lid in core.legs:
                    r = rt_in.get(lid) or {}
                    rt[lid] = {
                        "token": int(r.get("token") or 0),
                        "slices": list(r.get("slices") or []),
                        "order_ids": [str(x) for x in (r.get("order_ids") or [])],   # ── FILL_TRUTH_20261102 ──
                        "gtt_ids": [str(g) for g in (r.get("gtt_ids") or [])],
                        "db_id": r.get("db_id"),
                        "paper": bool(payload.get("paper", True)),
                        "phantom": bool(r.get("phantom")),
                        "entry_ts": r.get("entry_ts"),
                        "exit_order_id": r.get("exit_order_id"),
                        "exit_fills": [(int(q), float(px)) for q, px in r.get("exit_fills") or []], "exit_fill_oids": [str(x) for x in r.get("exit_fill_oids") or []],      # ── EXIT_AGAIN_20270102 ──
                        # ── IC4_ICEFIELD_20261211 ── R
                        "rsi_hold": bool(r.get("rsi_hold")), "rsi_held": bool(r.get("rsi_held")),
                        "rsi_held_min": r.get("rsi_held_min"), "backstop": r.get("backstop"), "trail": r.get("trail"),   # ── IC4_ED2_20261213 ──
                    }
                self._core = core
                self._rt = rt
                self._paper = bool(payload.get("paper", True))
                self._paper_fallback = bool(payload.get("paper_fallback"))   # ── IC_PAPER_FALLBACK_20261103 ──
                self._adjust_only = bool(payload.get("adjust_only"))
                self._group_id = payload.get("group_id")
                self._carry_committed = True   # already persisted
                self._carry_entry_date = str(payload.get("entry_date") or "") or None
                self._pending_mtc.clear()
                self._pending_adjust.clear()
                self._adj_open.clear()               # ── ADJ_PART_FILL_20270102 ──
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][CARRY][RESTORE_FAIL] {e!r}")
                return False
        write_audit_log(
            f"[IC][CARRY][RESTORED] group_id={self._group_id} "
            f"entry_date={payload.get('entry_date')} "
            f"legs={list(self._core.legs)} paper={self._paper}"
        )
        return True

    # ── IC_RESTART (2026-07-31) ── mid-session persistence. The 12:07
    # restart incident: the group lived only in memory (carry file exists
    # only after 15:30:30), so a mid-day restart left open legs completely
    # unmanaged — no SL evaluation, no MTC, no adjustments, no session-end
    # handling. Session snapshot is written on EVERY group mutation and
    # cleared when the group finalizes (or when the carry commit
    # supersedes it).

    def _persist_session(self):
        core = self._core
        if core is None:
            return
        if core.state == G_ENTERING:                 # ── ADJ_PART_FILL_20270102 ── (a close in the middle of the entry: the entry saves itself once it is done)
            return
        if core.state in (G_CLOSED, G_ABORTED) and not self._adj_open:     # ── ADJ_PART_FILL_20270102 ── + _adj_open
            ic_carry_store.clear_session(self.strategy_id)
            return
        rt_out = {}
        for lid in core.legs:
            rt = self._rt.get(lid) or {}
            rt_out[lid] = {
                "token": rt.get("token", 0),
                "slices": list(rt.get("slices") or []),
                "gtt_ids": list(rt.get("gtt_ids") or []),
                "gtt_retry": list(rt.get("gtt_retry") or []),   # ── DAY2_FEED_20261201 ──
                "db_id": rt.get("db_id"),
                "phantom": bool(rt.get("phantom")),
                # ── FILL_TRUTH_20261102 ── survive a restart: exit-fill scoping
                "order_ids": [str(x) for x in (rt.get("order_ids") or [])],
                "entry_ts": rt.get("entry_ts"),
                "exit_order_id": rt.get("exit_order_id"),
                # ── EXIT_AGAIN_20270102 ── what of it is closed already
                "exit_fills": [list(x) for x in rt.get("exit_fills") or []], "exit_fill_oids": [str(x) for x in rt.get("exit_fill_oids") or []],
                # ── IC4_ICEFIELD_20261211 ── R
                "rsi_hold": bool(rt.get("rsi_hold")), "rsi_held": bool(rt.get("rsi_held")),
                "rsi_held_min": rt.get("rsi_held_min"), "backstop": rt.get("backstop"),
                "trail": rt.get("trail"),   # ── IC4_ED2_20261213 ── T
                "exit_again": dict(rt.get("exit_again") or {}) or None,      # ── EXIT_AGAIN_20270102 ──
            }
        ic_carry_store.save_session(self.strategy_id, {
            "entry_date": (next((l.entry_date for l in core.legs.values()
                                 if l.entry_date), None)
                           or _now_ist().strftime("%Y-%m-%d")),
            "saved_at": _now_ist().isoformat(timespec="seconds"),
            "group_id": self._group_id,
            "paper": self._paper,
            "paper_fallback": self._paper_fallback,       # ── IC_PAPER_FALLBACK_20261103 ──
            "adjust_only": self._adjust_only,
            "core": core.session_snapshot(),
            "rt": rt_out,
            "pending_mtc": dict(self._pending_mtc),
            "pending_adjust": dict(self._pending_adjust),
            "closing_reason": self._closing_reason if core.state == G_CLOSING else None,      # ── ADJ_PART_FILL_20270102 ── (a close goes on after a restart)
            "adj_open": {src: dict(w, leg=w["leg"].to_carry(), ids=[str(x) for x in w["ids"]]) for src, w in list(self._adj_open.items())},      # ── ADJ_PART_FILL_20270102 ──
            "second": dict(self._second) if self._second else None,   # ── IC4_ICEFIELD_20261211 ── H
            "second_done": self._second_done,
            "adj_open_drop": self._adj_open_drop,     # ── IC4_ICEFIELD_20261211 ──
            "open_drop_check": self._open_drop_check,  # ── CONTRACT_LIST_20261229 ──
        })

    def restore_session_payload(self, payload: dict, *,
                                adopt_as_carry: bool = False) -> bool:
        """Boot-time mid-session restore. adopt_as_carry=True (prior-day
        snapshot without a carry commit — the app died in the evening): the
        open legs are marked carried and the carry-morning machine closes
        them at the next open window (ONE_NIGHT_MAX enforcement on a
        crashed book). Pendings restore only for same-day (a prior-day
        pending MTC/ADJ is meaningless)."""
        with self._mutex:
            if self._core is not None and self._core.state in (G_OPEN, G_CLOSING):
                write_audit_log(f"[IC][{self.strategy_id}][SESSION][RESTORE] active group present "
                                "— refusing to overwrite")
                return False
            try:
                core = GroupCore.restore_session(payload.get("core") or {})
                if not core.legs:
                    return False
                rt_in = payload.get("rt") or {}
                rt: Dict[str, dict] = {}
                for lid in core.legs:
                    r = rt_in.get(lid) or {}
                    rt[lid] = {
                        "token": int(r.get("token") or 0),
                        "slices": list(r.get("slices") or []),
                        "order_ids": [str(x) for x in (r.get("order_ids") or [])],   # ── FILL_TRUTH_20261102 ──
                        "gtt_ids": [str(g) for g in (r.get("gtt_ids") or [])],
                        "gtt_retry": [int(q) for q in (r.get("gtt_retry") or [])],   # ── DAY2_FEED_20261201 ──
                        "db_id": r.get("db_id"),
                        "paper": bool(payload.get("paper", True)),
                        "phantom": bool(r.get("phantom")),
                        "entry_ts": r.get("entry_ts"),
                        "exit_order_id": r.get("exit_order_id"),
                        "exit_fills": [(int(q), float(px)) for q, px in r.get("exit_fills") or []], "exit_fill_oids": [str(x) for x in r.get("exit_fill_oids") or []],      # ── EXIT_AGAIN_20270102 ──
                        # ── IC4_ICEFIELD_20261211 ── R
                        "rsi_hold": bool(r.get("rsi_hold")), "rsi_held": bool(r.get("rsi_held")),
                        "rsi_held_min": r.get("rsi_held_min"), "backstop": r.get("backstop"), "trail": r.get("trail"),   # ── IC4_ED2_20261213 ──
                        "exit_again": r.get("exit_again"),       # ── EXIT_AGAIN_20270102 ──
                    }
                self._core = core
                self._rt = rt
                self._paper = bool(payload.get("paper", True))
                self._paper_fallback = bool(payload.get("paper_fallback"))   # ── IC_PAPER_FALLBACK_20261103 ──
                self._adjust_only = bool(payload.get("adjust_only"))
                self._group_id = payload.get("group_id")
                self._pending_mtc.clear()
                self._pending_adjust.clear()
                self._closing_reason = (payload.get("closing_reason") or "MANUAL") if core.state == G_CLOSING else None      # ── ADJ_PART_FILL_20270102 ──
                self._adj_open.clear()               # ── ADJ_PART_FILL_20270102 ── (one of an earlier day: its first look tells the user)
                for src, w in (payload.get("adj_open") or {}).items():
                    self._adj_open[str(src)] = dict(w, leg=LegCore.from_carry(w["leg"]), next=0, out=False, lost=bool(w.get("out") or w.get("lost")))
                if adopt_as_carry:
                    for leg in core.open_legs():
                        leg.carried = True
                    self._carry_committed = True
                    self._carry_entry_date = \
                        str(payload.get("entry_date") or "") or None
                else:
                    self._carry_committed = False
                    self._carry_entry_date = None
                    # ── IC4_ICEFIELD_20261211 ── same day: keep today's verdict
                    self._adj_open_drop = payload.get("adj_open_drop") or None
                    self._open_drop_check = payload.get("open_drop_check") or None   # ── CONTRACT_LIST_20261229 ──
                    self._second = payload.get("second") or None          # ── IC4_ICEFIELD_20261211 ── H
                    self._second_done = payload.get("second_done") or None
                    self._pending_mtc.update(
                        {str(k): int(v) for k, v in
                         (payload.get("pending_mtc") or {}).items()})
                    self._pending_adjust.update(
                        {str(k): int(v) for k, v in
                         (payload.get("pending_adjust") or {}).items()})
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][SESSION][RESTORE_FAIL] {e!r}")
                return False
        write_audit_log(
            f"[IC][SESSION][RESTORED] group_id={self._group_id} "
            f"entry_date={payload.get('entry_date')} "
            f"legs={list(self._core.legs)} adopt_as_carry={adopt_as_carry} "
            f"pending_mtc={list(self._pending_mtc)} "
            f"pending_adjust={list(self._pending_adjust)}"
        )
        return True

    def has_carried_open(self) -> bool:
        core = self._core
        if core is None:
            return False
        return any(l.carried for l in core.open_legs())

    # ── IC_CARRY_FLAG_20260814 BEGIN ────────────────────────────────────
    def promote_committed_to_carried(self) -> int:
        """Self-heal (D2/D4): a committed carry whose open legs are NOT
        flagged carried (overnight process survival on a pre-fix build, or
        any future flag divergence) is promoted so the carry-morning
        machine can arm. Returns the number of legs promoted. Idempotent;
        never touches closed legs."""
        core = self._core
        if core is None:
            return 0
        n = 0
        with self._mutex:
            for leg in core.open_legs():
                if not leg.carried:
                    leg.carried = True
                    n += 1
        if n:
            write_audit_log(f"[IC][{self.strategy_id}][CARRY][PROMOTED] {n} open leg(s) "
                            f"flagged carried (committed-but-unflagged book)")
            self._persist_session()
        return n
    # ── IC_CARRY_FLAG_20260814 END ──────────────────────────────────────

    # ── first-candle rule: pre-market GTT teardown ─────────────────────
    def premarket_cancel_gtts(self) -> bool:
        """Cancel (verified) every carried leg's GTTs so nothing can fire in
        09:15–09:16. Returns True when NO GTT remains armed. Paper/phantom:
        trivially True. Idempotent."""
        core = self._core
        if core is None:
            return True
        # ── GTT_VERIFY_STRICT_20261112 ── broker not readable yet (the app
        # often boots before the day's Kite login): don't attempt, don't
        # forget any id, retry next poll. Alert once a day, only from 09:10.
        if not self._paper and any(l.carried for l in core.open_legs()):
            probe = getattr(self.executor, "get_gtts_or_none", None)
            if callable(probe):
                try:
                    readable = probe() is not None
                except Exception:
                    readable = False
                if not readable:
                    now = _now_ist()
                    write_audit_log(f"[IC][{self.strategy_id}][PREMARKET] broker GTT list not readable "
                                    f"yet (Kite login pending?) — overnight GTTs kept on record, retrying")
                    if now.strftime("%H:%M") >= "09:10" and \
                            getattr(self, "_premarket_alert_date", None) != now.date():
                        self._premarket_alert_date = now.date()
                        try:
                            notify_critical({"message":
                                f"{self.strategy_id}: Kite not reachable pre-market — overnight GTTs "
                                "could not be cancelled yet. Log in to Kite now; the app keeps "
                                "retrying and cancels them before the 09:16 square-off.",
                                "severity": "error"})
                        except Exception:
                            pass
                        record_alert("IC_PREMARKET_GTT",
                                     f"{self.strategy_id}: overnight GTTs not cancelled yet — "
                                     f"Kite not reachable pre-market", severity="error",
                                     strategy_id=self.strategy_id)
                    return False
        all_clear = True
        for leg in core.open_legs():
            if not leg.carried:
                continue
            rt = self._rt.get(leg.leg_id) or {}
            if self._paper or rt.get("phantom"):
                rt["gtt_ids"] = []
                continue
            for gid in list(rt.get("gtt_ids") or []):
                # ── PREMARKET_FIRED_KEEP_20261116 ── from 09:15 (late boot,
                # late Kite login, a retry after a failed 09:14 teardown) the
                # stop may already have FIRED. A verified "cancel" reports a
                # triggered GTT as gone; forgetting its id made the 09:16
                # square-off buy the short back a second time — on a shared
                # strike from the other strategy's short. A fired GTT is
                # kept on the leg: nothing is armed, and the square-off's
                # flatten adopts its order / books its fill.
                try:
                    st0 = self.executor.get_gtt_status(gid)
                except Exception:
                    st0 = None
                if st0 == "triggered":
                    write_audit_log(f"[IC][{self.strategy_id}][PREMARKET][FIRED] gtt={gid} on "
                                    f"{leg.symbol} already triggered — kept for the square-off")
                    continue
                gone = False
                try:
                    gone = self.executor.cancel_gtt_verified(gid)
                except Exception as e:
                    write_audit_log(f"[IC][{self.strategy_id}][PREMARKET][CANCEL_ERR] gtt={gid} {e}")
                if gone:
                    last = None
                    try:
                        last = getattr(self.executor, "gtt_last_state", lambda _g: None)(gid)
                    except Exception:
                        last = None
                    if last == "triggered":      # fired between the read and the cancel
                        write_audit_log(f"[IC][{self.strategy_id}][PREMARKET][FIRED] gtt={gid} on "
                                        f"{leg.symbol} triggered during the cancel — kept for the square-off")
                        continue
                    self._gtt_off(rt, gid)
                else:
                    all_clear = False
                    write_audit_log(f"[IC][{self.strategy_id}][PREMARKET][CANCEL_UNVERIFIED] "
                                    f"gtt={gid} on {leg.symbol} still armed")
        if not all_clear and getattr(self, "_premarket_fail_alert_date", None) == _now_ist().date():
            write_audit_log(f"[IC][{self.strategy_id}][PREMARKET] overnight GTT cancel still incomplete — retrying")
        elif not all_clear:
            self._premarket_fail_alert_date = _now_ist().date()   # ── GTT_VERIFY_STRICT_20261112 ── once a day
            try:
                notify_critical({"message":
                    f"{self.strategy_id}: could not cancel all overnight GTT(s) pre-market "
                    "(Kite not logged in yet, or the GTT list could not be read). Retrying; "
                    "the 09:16 square-off cancels them again before closing. Check Kite GTTs.",
                    "severity": "error"})
            except Exception:
                pass
            record_alert("IC_PREMARKET_GTT",
                         f"{self.strategy_id}: overnight GTT cancel incomplete pre-market",
                         severity="error", strategy_id=self.strategy_id)
        else:
            write_audit_log(f"[IC][{self.strategy_id}][PREMARKET] overnight GTTs cleared")
        return all_clear

    def morning_square_off(self) -> int:
        """From next_open_time: STRICT market close of every carried leg,
        shorts first. The engine calls this repeatedly until it returns 0
        (retry loop, DA2). GTTs are never re-armed while this runs (double-
        buy hazard). Returns the number of carried legs STILL OPEN."""
        core = self._core
        if core is None:
            return 0
        carried = [l for l in core.open_legs() if l.carried]
        if not carried:
            core.finalize_if_done()
            self._after_close_housekeeping()
            return 0
        with self._mutex:
            if core.state == G_OPEN:
                core.state = G_CLOSING
        carried.sort(key=lambda l: (0 if l.is_short else 1, l.leg_id))
        for leg in carried:
            if self._wing_held(leg):
                continue
            self._close_leg(leg.leg_id, reason="NEXT_OPEN", force=True, strict=True)
        core.finalize_if_done()
        self._after_close_housekeeping()
        remaining = sum(1 for l in core.open_legs() if l.carried)
        if remaining == 0:
            write_audit_log(f"[IC][{self.strategy_id}][MORNING] carry fully closed (NEXT_OPEN)")
        return remaining

    def _after_close_housekeeping(self):
        """Whenever the group could have finalized: a finalized group with a
        carry/session snapshot on disk must clear it, else a stale snapshot
        restores ghost legs at the next boot. A still-open group persists
        its session snapshot here (IC_RESTART)."""
        core = self._core
        if core is None:
            return
        self._gtt_leftovers_to_kill()   # ── GTT_KILL_LIST_20261115 ──
        if core.state in (G_CLOSED, G_ABORTED):
            if ic_carry_store.carry_exists(self.strategy_id):
                ic_carry_store.clear_carry(self.strategy_id)
            self._persist_session()     # ── ADJ_PART_FILL_20270102 ── (clears it, unless a buy is still followed)
            self._sweep_orphan_gtts()   # ── GTT_VERIFY_STRICT_20261112 ──
        else:
            self._persist_session()

    # ── GTT_KILL_LIST_20261115 BEGIN ── a CLOSED leg must leave nothing armed.
    # A forced close flattens even when the leg's GTT could not be cancelled
    # or verified. Such an id used to stay on the closed leg: the closing
    # sweep below finds leftovers by symbol and only on a FLAT, unshared
    # contract, so on a strike another strategy still held it was never
    # retried (reproduced: it fired, closed Tigris's short and left +65).
    # Every GTT id still recorded on a closed leg now goes to the kill list
    # and is retried BY ID until the broker confirms it gone.
    def _gtt_leftovers_to_kill(self):
        core = self._core
        kl = getattr(self, "_gtt_kill", None)
        if core is None or kl is None or self._paper or self.executor is None:
            return
        for leg in list(core.legs.values()):
            if leg.state == L_OPEN:
                continue
            rt = self._rt.get(leg.leg_id) or {}
            if rt.get("phantom") or not rt.get("gtt_ids"):
                continue
            for gid in list(rt["gtt_ids"]):
                status = "unread"
                try:
                    status = self.executor.get_gtt_status(gid)
                except Exception:
                    status = None
                # active, or state unknown → must be killed; anything else
                # (triggered / missing / cancelled …) is already spent or gone
                if status in (None, "active", "unread"):
                    kl.add(gid, leg.symbol, f"{leg.leg_id} closed, GTT not confirmed cancelled")
                    write_audit_log(f"[IC][{self.strategy_id}][GTT_KILL] gtt={gid} on {leg.symbol} "
                                    f"({leg.leg_id} closed) not confirmed cancelled — kept for retry")
                elif status == "triggered":
                    # the leg's own fired stop: make sure it left nothing resting
                    # ── LATE_STOPS_20270102 ── (DEF-506) …but one that a forced close had to leave can have fired into the closed leg: what it bought or
                    # sold then belongs to nobody. The list looks into the account (here nothing is read: other legs may still have to be closed)
                    left = str(gid) in self._stuck
                    kl.add(gid, leg.symbol, f"{leg.leg_id} closed over a fired stop", spent=True, look=left)
            rt["gtt_ids"] = []
        self._gtt_kill_retry()

    def _gtt_kill_retry(self):
        kl = getattr(self, "_gtt_kill", None)
        if kl is None or not len(kl) or self.executor is None:
            return

        def _page(msg, sev="error"):
            record_alert("IC_ORPHAN_GTT", msg, severity=sev,
                         strategy_id=self.strategy_id, mode="live")
            try:
                notify_critical({"message": msg, "severity": sev,
                                 "strategy_id": self.strategy_id, "mode": "live"})
            except Exception:
                pass
        try:
            kl.retry(self.executor, log=write_audit_log, page=_page)
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][GTT_KILL][ERR] {e!r}")
    # ── GTT_KILL_LIST_20261115 END ──

    # ── GTT_VERIFY_STRICT_20261112 BEGIN ── closing safety net.
    # 12 Nov 2026: the carried condor was squared off at 09:16 but two of
    # its GTTs (the L1 cost-stop and the L2·ADJ OCO) stayed armed at Kite —
    # their ids had been dropped by a pre-market "cancel" that could not
    # actually reach the broker. Whatever the cause, a CLOSED live group
    # must leave nothing armed: once the group closes, any ACTIVE GTT on one
    # of its symbols, for one of its leg quantities, while the broker
    # position on that symbol is FLAT, is this group's leftover → cancel it
    # (verified) and alert. A symbol another strategy still holds is not
    # flat, so its GTTs are never touched. Runs once per group.
    def _sweep_orphan_gtts(self):
        core = self._core
        if core is None or self._paper or self.executor is None:
            return
        gid_key = self._group_id or id(core)
        if getattr(self, "_orphan_swept_for", None) == gid_key:
            return
        get_l = getattr(self.executor, "get_gtts_or_none", None)
        get_p = getattr(self.executor, "get_open_positions_or_none", None)
        if not callable(get_l) or not callable(get_p):
            return
        want: Dict[str, set] = {}
        for leg in core.legs.values():
            rt = self._rt.get(leg.leg_id) or {}
            if rt.get("phantom"):
                continue
            q = {int(x) for x in (rt.get("slices") or []) if x} or {int(leg.qty or 0)}
            want.setdefault(leg.symbol, set()).update(q)
        if not want:
            self._orphan_swept_for = gid_key
            return
        try:
            gtts, pos = get_l(), get_p()
        except Exception as e:
            gtts, pos = None, None
            write_audit_log(f"[IC][{self.strategy_id}][ORPHAN_GTT][READ_ERR] {e!r}")
        if gtts is None or pos is None:
            write_audit_log(f"[IC][{self.strategy_id}][ORPHAN_GTT] broker GTTs/positions unreadable "
                            f"— sweep retried at the next close housekeeping")
            return
        held = {}
        for p in pos:
            s = str(p.get("tradingsymbol") or p.get("symbol") or "")
            held[s] = held.get(s, 0) + int(p.get("quantity") or 0)
        found = []
        for g in gtts:
            if str(g.get("status") or "").lower() != "active":
                continue
            sym = str((g.get("condition") or {}).get("tradingsymbol") or "")
            if sym not in want or held.get(sym, 0) != 0:
                continue
            # ── BROKER_TRUTH_20261114 ── net 0 can be two strategies on
            # opposite sides of one contract; a GTT there may be THEIRS.
            if _bt().LEDGER.shared(sym, self.strategy_id):
                continue
            qtys = {int(o.get("quantity") or 0) for o in (g.get("orders") or [])} - {0}
            if qtys and not (qtys & want[sym]):
                continue
            found.append((str(g.get("id")), sym))
        left = []
        for gid, sym in found:
            ok = False
            try:
                ok = self.executor.cancel_gtt_verified(gid) and not _bt().stop_fired(self.executor, gid)     # ── SAME_STRIKE_20270101 ── (DEF-437) fired is not "cancelled"
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][ORPHAN_GTT][CANCEL_ERR] gtt={gid} {e!r}")
            write_audit_log(f"[IC][{self.strategy_id}][ORPHAN_GTT] {sym} gtt={gid} armed on a flat "
                            f"position after the group closed → {'CANCELLED' if ok else 'STILL ARMED'}")
            if not ok:
                left.append(f"{sym} (GTT {gid})")
                kl = getattr(self, "_gtt_kill", None)
                if kl is not None:               # ── LATE_STOPS_20270102 ── (DEF-492) the account guard has to know of it
                    kl.add(gid, sym, "no record of it, found when the condor was closed", told=True)
        if found:
            msg = (f"{self.strategy_id}: {len(found)} GTT(s) were still armed after the position "
                   f"closed — " + ("all cancelled." if not left else
                                    "could NOT cancel: " + ", ".join(left) + ". DELETE THEM IN KITE NOW."))
            record_alert("IC_ORPHAN_GTT", msg, severity="error" if left else "warning",
                         strategy_id=self.strategy_id, mode="live")
            try:
                notify_critical({"message": msg, "severity": "error" if left else "warning",
                                 "strategy_id": self.strategy_id, "mode": "live"})
            except Exception:
                pass
        if not left:
            self._orphan_swept_for = gid_key
    # ── GTT_VERIFY_STRICT_20261112 END ──

    # ── ADJ_PART_FILL_20270102 BEGIN ── (DEF-480) two closers at the same moment: KILL took a stop order off the list, the other one could
    # not find it there, and its error left the leg marked as "being closed" for good: no later try touched it
    def _flatten_safe(self, leg: LegCore, **kw):
        try:
            return self._flatten_live(leg, **kw)
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ERR] {leg.leg_id} {leg.symbol} {e!r} — tried again")
            return "FAIL", None

    @staticmethod
    def _gtt_off(rt: dict, gid) -> None:
        """This stop order is not on the leg any more (another thread may have said so already)."""
        try:
            rt["gtt_ids"].remove(gid)
        except ValueError:
            pass
    # ── ADJ_PART_FILL_20270102 END ──

    def _flatten_live(self, leg: LegCore, *, reason: str, force: bool,
                      strict: bool = False):
        """── OWN_STOP_20270102 ── (DEF-468) The exit is _flatten_now(). What it has to tell the user about a stop order that does not come off is
        told when that exit is through, also when it failed. It used to go out before the exit order, which then waited for Telegram: up to
        10 seconds for each channel. What the exit says after that waits with it, so the messages keep their order (_tell_in_turn)."""
        rt = self._rt[leg.leg_id]
        say: List[dict] = []
        rt["_say"] = say
        try:
            return self._flatten_now(leg, reason=reason, force=force, strict=strict, say=say)
        finally:
            rt.pop("_say", None)
            _NA.page(notify_critical, say)

    def _tell_in_turn(self, leg: LegCore, alert: dict) -> None:
        """── OWN_STOP_20270102 ── (DEF-468) At once, as ever; but after "delete the stop order" when this exit still has that to tell."""
        say = (self._rt.get(leg.leg_id) or {}).get("_say")
        if say:
            say.append(alert)
            return
        try:
            notify_critical(alert)
        except Exception:
            pass

    def _flatten_now(self, leg: LegCore, *, reason: str, force: bool, strict: bool, say: List[dict]):
        """
        Cancel this leg's GTTs (verified), then flatten at market/protected.
        force=True (EOD/MTM/UNWIND/NEXT_OPEN): flatten even if a GTT stays
        armed (CRITICAL alert). force=False (tick SL/TP path): armed GTT →
        DEFER. strict=True: an ORDER-PLACEMENT failure returns ("FAIL",None)
        so the caller leaves the leg OPEN for retry (morning close).
        Returns ("FLAT", price_hint|None) | ("DEFER", None) | ("FAIL", None).
        """
        rt = self._rt[leg.leg_id]
        for gid in list(rt["gtt_ids"]):
            # ── IC_GTT_RACE_20260814 BEGIN ── (D1) broker-truth first.
            # 2026-08-14 incident (IC_V2 LIVE): the sold-leg SL GTT fired
            # at 13:46:00 (position flat); the tick-SL path then ran
            # cancel_gtt_verified(), which by design reports a "triggered"
            # GTT as gone/spent → the app believed it disarmed the GTT
            # pre-fire and placed its OWN buyback at 13:46:03, opening an
            # accidental LONG. A triggered GTT means the broker already
            # executed (or is executing) this leg's exit.
            #   not force → DEFER: the GTT monitor confirms the real fill
            #               and books the close (existing handoff).
            #   force     → the cancel is pointless (spent trigger); fall
            #               through WITHOUT cancelling — the position
            #               guard below (D2) decides whether any order is
            #               still needed. If the trigger's resting limit
            #               is unfilled the guard sees the open position
            #               and flattens; the monitor's resting-limit
            #               cleanup + CRITICAL alert covers the overlap.
            status = None
            try:
                status = self.executor.get_gtt_status(gid)
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][STATUS_ERR] gtt={gid} {e}")
            # ── SAME_STRIKE_20270101 ── (DEF-437) the stop can fire between this look and the cancel, and the cancel answers True
            # then too ("gone or triggered"). So it is asked what it saw last: a stop that fired IS the exit. An order of the app
            # beside it would close the lots of another strategy in the same contract.
            gone = False
            if status != "triggered":
                try:
                    gone = self.executor.cancel_gtt_verified(gid)
                except Exception as e:
                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][CANCEL_ERR] gtt={gid} {e}")
                if gone and _bt().stop_fired(self.executor, gid):
                    status = "triggered"
            if status == "triggered":
                # (a leg in several parts is counted order by order below: the monitor books ALL of it on the first part's fill)
                # ── SAME_STRIKE_20270101 ── (and a stop whose own order is not filled, the price is past its limit: go on with THAT order now.
                # Waiting for the monitor's three looks would leave the leg open for a minute.)
                if not force and len(rt["slices"]) < 2 and not self._stop_unfilled(leg, gid):
                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ALREADY_FIRED] "
                                    f"{leg.symbol} gtt={gid} triggered at the broker — "
                                    f"NOT placing app exit; monitor books the real fill")
                    if self._say_again(rt, f"fired {gid}"):      # ── EXIT_AGAIN_20270102 ──
                        record_alert("IC_GTT_ALREADY_FIRED",
                                     f"{self.strategy_id}: SL GTT on {leg.symbol} already "
                                     f"executed at the broker — app exit suppressed "
                                     f"(double-fire guard); booking follows the broker fill.",
                                     severity="warning", strategy_id=self.strategy_id)
                    rt["_exiting"] = False    # backstop owns the close
                    return ("DEFER", None)
                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][SPENT_GTT] "
                                f"{leg.symbol} gtt={gid} triggered — skipping cancel; "
                                f"position guard decides the order")
                # ── GTT_KILL_LIST_20261115 ── the triggered GTT's own order may
                # still REST (gap past its limit). Placing our exit next to it
                # leaves that limit working after the leg is booked closed —
                # nothing watches a closed leg, and it fills later into a flat
                # contract. ADOPT it: the driver below re-pegs / cancels it and
                # counts what it filled, before any new order is placed.
                try:
                    # ── SAME_STRIKE_20270101 ── (DEF-437) a stop that has just fired does not name its order at once: ask again for
                    # 3 seconds (not when the position already shows that the leg is gone). Only the last look takes a resting order that
                    # fits: before that it can be the user's own, or another strategy's stop.
                    for _look in range(4):
                        _ids = _bt().fired_gtt_orders(
                            self.executor, gid, symbol=leg.symbol if _look == 3 else None, short=leg.is_short,
                            qtys=[int(c) for c in rt["slices"]]) or []
                        _obs = None if _ids or _look == 3 else self._observed_qty(leg)
                        if _ids or _look == 3 or (_obs is not None and ((_obs >= 0) if leg.is_short else (_obs <= 0))):
                            break
                        self._sleep(1.0)
                    if _ids and len(rt["slices"]) > 1:
                        self._gtt_off(rt, gid)        # ── SAME_STRIKE_20270101 ── its order is followed here from now on, not by the monitor
                    for _oid in _ids:
                        if _oid not in rt.setdefault("exit_working", []) and _oid not in (rt.get("exit_fill_oids") or []):     # ── SAME_STRIKE_20270101 ── counted once, also at the next try
                            rt["exit_working"].append(_oid)
                            _bt().claim_orders([_oid])
                            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ADOPT] {leg.symbol} "
                                            f"GTT order {_oid} adopted for the exit")
                    # The GTT has not listed its order yet: what a broker-placed
                    # (non-app) exit order on this contract already FILLED is
                    # this stop's fill — count it, so it is not bought again.
                    if not _ids and not rt.get("exit_fills") and not rt.get("exit_working"):
                        _q, _px = _bt().foreign_exit_fill(
                            self.executor, leg.symbol, leg.is_short,
                            want_qty=sum(int(c) for c in rt["slices"]),
                            not_before_ts=rt.get("entry_ts"))
                        if _q and _px:
                            rt.setdefault("exit_fills", []).append((_q, _px))
                            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][GTT_FILL] {leg.symbol} "
                                            f"the fired GTT already filled {_q} @{_px}")
                        elif self._observed_qty(leg) is None and rt.get("_unnamed_told") != gid:     # ── SAME_STRIKE_20270101 ── (DEF-437)
                            rt["_unnamed_told"] = gid
                            self._alert_stuck(leg, reason,
                                              f"its stop order (GTT {gid}) has fired, but Zerodha does not show which order it placed, so that one could not be "
                                              f"confirmed filled OR cancelled. The app sends its own exit now. Another strategy holds the same contract (or the "
                                              f"positions cannot be read): look at Orders in Kite, and if {leg.qty} of it were {'bought back' if leg.is_short else 'sold'} "
                                              f"twice, {'sell' if leg.is_short else 'buy'} them again once")
                except Exception as e:
                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ADOPT_ERR] gtt={gid} {e!r}")
                continue
            # ── IC_GTT_RACE_20260814 END ──
            if gone:
                self._gtt_off(rt, gid)
                continue
            if not force:
                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][DEFER] {leg.symbol} gtt={gid} still armed "
                                f"— deferring to GTT/backstop (no double-fire)")
                rt["_exiting"] = False    # allow backstop to run the close
                self._exit_open(leg, reason)         # ── EXIT_AGAIN_20270102 ── (it can be off all the same, when the list could not be read: process_due looks again)
                return ("DEFER", None)
            self._stuck.add(str(gid))     # ── STUCK_STOP_20270101 ── (DEF-462) a note in memory for the account guard (_stuck_stops), nothing else
            # ── BLIND_STOP_20261115 ── O1: the GTT could not be read, so it may
            # have fired already. What the stop placed (working or filled) is
            # adopted / counted — the exit below buys only what is still open.
            if status is None:
                try:
                    _tot = sum(int(c) for c in rt["slices"])
                    _w, _q, _px = _bt().blind_stop_orders(
                        self.executor, leg.symbol, leg.is_short,
                        qtys=[int(c) for c in rt["slices"]] + [_tot],
                        want_qty=_tot - sum(q for q, _ in rt.get("exit_fills") or []),
                        stop_px=getattr(leg, "sl", None), not_before_ts=rt.get("entry_ts"))
                    for _oid in _w:
                        if _oid not in rt.setdefault("exit_working", []):
                            rt["exit_working"].append(_oid)
                    if _q and _px:
                        rt.setdefault("exit_fills", []).append((_q, _px))
                    if _w or _q:
                        write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][BLIND_STOP] {leg.symbol} "
                                        f"gtt={gid} unreadable — its stop already placed "
                                        f"{len(_w)} working, filled {_q} @{_px}: adopted, not bought again")
                except Exception as e:
                    write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][BLIND_STOP_ERR] gtt={gid} {e!r}")
            if not self._say_again(rt, f"{reason} {gid}") and rt.get("exit_again"):       # ── EXIT_AGAIN_20270102 ── (only the tries every 20 seconds are quiet)
                continue
            say.append({"message":                # ── OWN_STOP_20270102 ── (DEF-468) after the exit (_flatten_live)
                f"{self.strategy_id} {reason}: GTT {gid} on {leg.symbol} could not be cancelled "
                f"but position is being flattened NOW. DELETE THE GTT MANUALLY in Kite.",
                "severity": "error"})

        # ── IC_EXIT_CONFIRM_20261026 ── FIRST settle any exit order a previous
        # attempt left working (drive → filled / cancelled). Must precede the
        # position guard: a leg the user flattened manually while our old
        # order still rests would otherwise be booked flat with that order
        # LIVE — the TMA_V2 2026-10-26 09:35 stray fill.
        for oid in list(rt.get("exit_working") or []):
            r = self._drive_exit(oid, leg)
            if r.outcome == "UNRESOLVED":
                return self._exit_fail(leg, reason, f"order {oid} could not be "
                                       f"confirmed filled OR cancelled — CANCEL IT in "
                                       f"Kite (Orders → Open)")
            rt["exit_working"].remove(oid)
            if r.filled_qty > 0 and r.avg_price > 0:
                rt.setdefault("exit_fills", []).append((r.filled_qty, r.avg_price))
                rt.setdefault("exit_fill_oids", []).append(str(oid))   # EXIT_OID_SAVE_20261116
        if _bt().LEDGER.shared(leg.symbol, self.strategy_id):
            self._count_closed_outside(leg, reason)        # ── SAME_STRIKE_20270101 ── (DEF-439)
        if rt.get("exit_fills"):
            # ── BROKER_TRUTH_20261114 ── our own fills for the whole leg ARE
            # the exit, whatever the net position reads (another strategy
            # may hold the same contract).
            if sum(q for q, _ in rt["exit_fills"]) >= sum(int(c) for c in rt["slices"]):
                return self._exit_done(leg, rt["exit_fills"])
            obs0 = self._observed_qty(leg)
            if obs0 is not None and ((obs0 >= 0) if leg.is_short else (obs0 <= 0)):
                return self._exit_done(leg, rt["exit_fills"])

        # ── IC_GTT_RACE_20260814 BEGIN ── (D2/D3) broker-truth guard on
        # the flatten orders. Covers EVERY live close path through here
        # (tick SL/TP, morning square-off, EOD, MTM, UNWIND, kill): never
        # place an exit for a leg the broker says is already flat.
        #   observed None → positions UNREADABLE: place exactly as before
        #                   (protecting a live short outranks the bounded
        #                   double-order risk).
        #   flat/crossed  → SKIP orders, book the broker's actual last
        #                   fill (D3), say so loudly.
        #   partial       → close only the observed open quantity.
        qty_to_close = None      # None = full slices as before
        # ── BROKER_TRUTH_20261114 ── the net position is ours only when no
        # other strategy holds this contract; shared / unreadable → None →
        # place exactly our own quantity and trust our own fills.
        observed = self._observed_qty(leg)
        expected = sum(int(c) for c in rt["slices"])
        if observed is not None and 0 < (-observed if leg.is_short else observed) < expected:
            observed = self._after_other_exit(leg, observed)     # ── SAME_STRIKE_20270101 ── (DEF-439)
        if observed is not None:
            already_flat = (observed >= 0) if leg.is_short else (observed <= 0)
            # ── FLAT_NEEDS_PROOF_20261115 ── one flat reading with no fill of
            # ours books nothing and sends nothing until it is proven.
            if already_flat and not rt.get("exit_fills") and not self._flat_proven(leg):
                return self._exit_fail(leg, reason, _bt().FLAT_UNPROVEN_WHY)
            if already_flat:
                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ALREADY_FLAT] "
                                f"{leg.symbol} net_qty={observed} at the broker — "
                                f"orders SKIPPED (double-fire guard); booking broker fill")
                record_alert("IC_FLATTEN_SKIPPED",
                             f"{self.strategy_id}: {leg.symbol} was already flat at "
                             f"the broker at {reason} — exit orders skipped, close "
                             f"booked at the broker fill. Verify in Kite.",
                             severity="warning", strategy_id=self.strategy_id)
                self._tell_in_turn(leg, {"message":       # ── OWN_STOP_20270102 ──
                    f"{self.strategy_id} {reason}: {leg.symbol} already flat at "
                    f"the broker — app exit orders SKIPPED (double-fire guard). "
                    f"Close booked from the broker fill; verify positions in Kite.",
                    "severity": "warning"})
                px = self._last_fill_px(leg.symbol,
                                        "BUY" if leg.is_short else "SELL", leg=leg)
                return ("FLAT", px if px else self._premium(leg.symbol, None))
            open_qty = abs(observed)
            if open_qty < expected:
                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][PARTIAL] "
                                f"{leg.symbol} open {open_qty} < expected {expected} "
                                f"— closing only the open quantity")
                qty_to_close = min(open_qty, expected - sum(q for q, _ in rt.get("exit_fills") or []))     # ── SAME_STRIKE_20270101 ── never more than the leg still has to close
        # ── IC_GTT_RACE_20260814 END ──
        # ── SAME_STRIKE_20270101 ── (DEF-439) another strategy holds the contract too: never more than the account has. (Not while an
        # order of the app is without an answer, or was noted before a restart: that one is looked for below, and explains what is gone.)
        elif reason != "UNWIND" and not rt.get("no_answer") and not self._exit_noted_before(leg):
            _end, qty_to_close = self._too_few(leg, reason)
            if _end:
                return _end

        # ── IC_EXIT_CONFIRM_20261026 BEGIN ── every slice is DRIVEN to a
        # confirmed outcome. Unfilled → cancelled → leg stays OPEN ("FAIL"),
        # nothing booked, retried after a backoff. An order whose cancel
        # cannot be confirmed is remembered (rt["exit_working"]) and driven
        # again BEFORE any new order is placed for this leg — never two
        # buy-backs working at once.
        fills = rt.setdefault("exit_fills", [])
        working = rt.setdefault("exit_working", [])
        # ── BROKER_TRUTH_20261114 ── no usable net position (unreadable /
        # shared) and an earlier attempt partly filled → close only what is
        # left of OUR quantity, never the full slices again.
        _net_basis = qty_to_close is not None          # ── EXIT_ONCE_ALL_20261115 ── read from the position
        if qty_to_close is None and fills:
            _left = sum(int(c) for c in rt["slices"]) - sum(q for q, _ in fills)
            if _left > 0:
                qty_to_close = _left
        remaining = qty_to_close
        _had = sum(q for q, _ in fills)                  # ── SAME_STRIKE_20270101 ── (DEF-439) counted before this try
        if not getattr(self, "_run_id", None):           # ── EXIT_ONCE_ALL_20261115 ──
            self._run_id = uuid.uuid4().hex[:8]
        for _si, chunk in enumerate(self._rt[leg.leg_id]["slices"]):
            if remaining is not None:
                if remaining <= 0:
                    break
                chunk = min(int(chunk), remaining)
                remaining -= chunk
            try:
                # ── EXIT_ONCE_ALL_20261115 ── noted before it is sent; after a
                # restart the order sent before it is driven, not sent again.
                _c = int(chunk)
                if leg.is_short:
                    _place = (lambda _c=_c: self.executor.place_buy_exit(
                        symbol=leg.symbol, qty=_c, reason=reason))
                else:
                    _place = (lambda _c=_c: self.executor.place_market_sell(leg.symbol, _c))
                oid = _bt().send_exit_once(
                    self.strategy_id, f"{self._group_id}:{leg.leg_id}:{_si}", self.executor,
                    symbol=leg.symbol, txn=("BUY" if leg.is_short else "SELL"), qty=_c,
                    reason=reason, place=_place, run=self._run_id, log=write_audit_log,
                    net_based=_net_basis)
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][ORDER_FAIL] "
                                f"{leg.symbol} {e} — leg stays OPEN for retry")
                rt["no_answer"] = _NA.no_answer(e)       # ── NO_ANSWER_20261228 ── (_covers_unsure)
                if rt["no_answer"] and reason == "UNWIND":
                    return ("FAIL", None)                # (nothing tries it again: the unwind says what the user has to do)
                # placement failed → no order exists → no backoff needed
                return self._exit_fail(leg, reason, f"exit order {'not confirmed' if rt['no_answer'] else 'rejected'}: {e}",     # ── NO_ANSWER_20261228 ──
                                       backoff=False)
            if str(oid) in (rt.get("exit_fill_oids") or []):      # ── EXIT_AGAIN_20270102 ── the order noted before a restart, and it is counted already: the next try sends the rest
                return ("FAIL", None)
            working.append(str(oid))
            rt["no_answer"] = False                      # ── NO_ANSWER_20261228 ──
            r = self._drive_exit(str(oid), leg)
            if r.outcome == "UNRESOLVED":
                return self._exit_fail(leg, reason, f"order {oid} could not be "
                                       f"confirmed filled OR cancelled — CANCEL IT in "
                                       f"Kite (Orders → Open)")
            working.remove(str(oid))
            if r.filled and r.avg_price > 0:          # COMPLETE ⇒ whole slice
                fills.append((r.filled_qty or int(chunk), r.avg_price))
                rt.setdefault("exit_fill_oids", []).append(str(oid))   # EXIT_OID_SAVE_20261116
            elif r.filled_qty > 0 and r.avg_price > 0:
                fills.append((r.filled_qty, r.avg_price))
                rt.setdefault("exit_fill_oids", []).append(str(oid))   # EXIT_OID_SAVE_20261116
            if not r.filled:
                break                      # stop placing; broker truth decides
        filled_all = sum(q for q, _ in fills) >= sum(int(c) for c in rt["slices"]) \
            if qty_to_close is None else sum(q for q, _ in fills) - _had >= qty_to_close       # ── SAME_STRIKE_20270101 ── was: anything filled, ever
        # ── BROKER_TRUTH_20261114 ── ORDER TRUTH FIRST. Our own orders filled
        # the whole leg → it is closed. (13 Nov: Velvet's identical check
        # read Timberwolf's short on the same strike as "still open" after
        # its own buy-back had filled, and bought again.)
        if sum(q for q, _ in fills) >= sum(int(c) for c in rt["slices"]):
            return self._exit_done(leg, fills)
        obs = self._observed_qty(leg)
        if obs is not None:
            if (obs >= 0) if leg.is_short else (obs <= 0):
                # ── FLAT_NEEDS_PROOF_20261115 ── our order died unfilled and
                # the leg reads flat: prove it before booking.
                if fills or self._flat_proven(leg):
                    return self._exit_done(leg, fills)
                return self._exit_fail(leg, reason, _bt().FLAT_UNPROVEN_WHY)
        elif filled_all:
            return self._exit_done(leg, fills)
        return self._exit_fail(leg, reason, "exit did not fill — position STILL OPEN")

    def _drive_exit(self, oid: str, leg: LegCore):
        return drive_exit_order(self.executor, oid, symbol=leg.symbol,
                                side=("BUY" if leg.is_short else "SELL"),
                                chase_s=_EXIT_CHASE_S,
                                repeg_every_s=_EXIT_REPEG_EVERY_S,
                                log=write_audit_log, sleep=self._sleep,
                                clock=self._clock)

    def _observed_qty(self, leg: LegCore) -> Optional[int]:
        """── BROKER_TRUTH_20261114 ── broker net qty that is certainly OURS:
        None when the positions are unreadable OR another strategy holds the
        same contract (then our own orders' fills are the only truth)."""
        return _bt().own_net_qty(self.executor, leg.symbol, self.strategy_id,
                                 log=write_audit_log)

    # ── SAME_STRIKE_20270101 BEGIN ── (DEF-439)
    def _count_closed_outside(self, leg: LegCore, reason: str) -> None:
        """Another strategy holds this contract too, so the net position does not say what is left of this leg. What the user provably
        closed by hand in Kite counts as this leg's own fill, at the price in Kite, and only the rest is sent (as Timberwolf does).
        Not proven: nothing changes."""
        rt = self._rt[leg.leg_id]
        total = sum(int(c) for c in rt["slices"])
        want = total - sum(q for q, _ in rt.get("exit_fills") or [])
        q, px, ids = _bt().closed_outside(self.executor, leg.symbol, self.strategy_id, leg.is_short, want=want, entry_ts=rt.get("entry_ts"),
                                          entry_order_id=(rt.get("order_ids") or [None])[0], own_ids=rt.get("exit_fill_oids") or [])
        if not q:
            return
        rt.setdefault("exit_fills", []).append((q, px))
        rt.setdefault("exit_fill_oids", []).extend(ids)
        rest = want - q
        msg = (f"{self.strategy_id}: {q} of the {total} {leg.symbol} ({leg.leg_id}) were already {'bought back' if leg.is_short else 'sold'} in Kite, not by the app, at ₹{px:.2f}. "
               + (f"The app closes only the other {rest}." if rest else "The app sends no order for them and books that price.")
               + " Another strategy still holds the same contract. Please check it in Kite.")
        write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][CLOSED_IN_KITE] {reason} orders={ids} {msg}")
        record_alert("IC_EXIT_STUCK" if rest else "IC_FLATTEN_SKIPPED", msg, severity="warning", strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")

    def _stop_unfilled(self, leg: LegCore, gid) -> bool:
        """The stop has fired, and the order it has placed is known and not filled. False: filled, or nobody can tell yet. Only an order
        that the stop itself names counts: a resting order that looks like it can be the user's, or another strategy's stop."""
        try:
            for oid in _bt().fired_gtt_orders(self.executor, gid) or []:
                if str((self.executor.get_order_fill(oid) or {}).get("status") or "COMPLETE").upper() != "COMPLETE":
                    return True
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][STOP_READ_ERR] gtt={gid} {e!r}")
        return False

    def _after_other_exit(self, leg: LegCore, observed: int) -> int:
        """The account shows only a part of this leg. An order that closed lots of the contract a moment ago (another strategy's exit, or the
        last try of this one) may not be in the positions yet, and its lots would be sold twice: look again until they change, or until
        that order is 10 seconds old. Without such an order nobody waits, nor when this leg's own orders explain what is gone."""
        try:
            fp, side, rt = _fill_pick(), "BUY" if leg.is_short else "SELL", self._rt[leg.leg_id]
            closed = [o for o in self.executor.get_orders() or [] if str(o.get("tradingsymbol") or "") == leg.symbol
                      and str(o.get("transaction_type") or "").upper() == side and int(o.get("filled_quantity") or 0)]
            last = max((max(fp.order_ts(o) or 0, fp.order_ts({"exchange_timestamp": o.get("exchange_update_timestamp")}) or 0)      # (when it was sent, when it filled)
                        for o in closed), default=0)
            wait, own = 10, {str(i) for i in rt.get("exit_fill_oids") or []}
            if all(str(o.get("order_id")) in own for o in closed) \
                    and sum(int(o["filled_quantity"]) for o in closed) == sum(int(c) for c in rt["slices"]) - abs(observed):
                # only this leg's own orders closed lots today, and the positions show just that: nothing to wait for. (A leg of an
                # earlier day: a sale by hand of that day is not in the list any more, so a short second look.)
                wait = 0 if self._clock() - (rt.get("entry_ts") or 0) < 12 * 3600 else 3
            for _ in range(min(wait, int(last + wait - self._clock()) + 1)):
                self._sleep(1.0)
                again = self._observed_qty(leg)
                if again is None or again != observed:
                    return observed if again is None else again
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][SETTLE_ERR] {leg.symbol} {e!r}")
        return observed

    def _net_below(self, leg: LegCore, want: int):
        """(what the account has of this contract on this leg's side, what of it is certainly this leg's) when that is less than the
        `want` this leg still has to close. None = it has enough. False = nobody can tell (an opposite leg of another strategy, an order
        on its way, positions that cannot be read)."""
        sign = -1 if leg.is_short else 1
        left = _bt().lots_left(self.executor, leg.symbol, self.strategy_id, leg.is_short)
        held = None if left is None else _bt().LEDGER.settled(leg.symbol, self.strategy_id)
        if not held or any(sign * q < 0 for q in held.values()):
            return False
        net = left + sum(sign * q for q in held.values())
        return (max(0, net), max(0, left)) if net < want else None

    def _too_few(self, leg: LegCore, reason: str):
        """Nothing proves what became of this leg, but the account has less than it still has to close (Kite's Exit button sells the lots
        of both strategies): sending all of it would open a naked position. Ask again, as long as for a leg that reads flat (two minutes);
        then only what is certainly this leg's goes out. Returns (the answer of _flatten_live or None, the quantity to close or None = all)."""
        rt, bt = self._rt[leg.leg_id], _bt()
        want = sum(int(c) for c in rt["slices"]) - sum(q for q, _ in rt.get("exit_fills") or [])
        few, now, seen = self._net_below(leg, want), self._clock(), rt.get("_few") or {}
        if seen and now - seen["last"] > bt.FLAT_FORGET_S:
            seen = {}
        looked = few is not False
        if few and not seen:
            seen = {"first": now, "n": 0}
            for _ in range(3):                             # (the positions can be a moment behind an entry)
                self._sleep(1.0)
                more = self._net_below(leg, want)
                if more is None:
                    few = None
                    break
                few = more or few
        elif not looked and seen:
            # one failed read does not undo what was seen: the two minutes go on. Seen often enough, it counts at their end too.
            if seen["n"] >= bt.FLAT_MIN_READS or now - seen["first"] < bt.FLAT_MIN_SPAN_S:
                few = seen["few"]
            else:
                self._alert_stuck(leg, reason, f"Kite showed too few of it two minutes ago, and since then the positions cannot be read. The app sends its exit for all {want} now. "
                                               f"Another strategy holds the same contract. Check Orders and Positions in Kite")
        if not few:
            rt.pop("_few", None)
            return None, None
        rt["_few"] = seen = {"first": seen["first"], "n": seen["n"] + bool(looked), "last": now, "few": few, "reason": reason}
        if seen["n"] < bt.FLAT_MIN_READS or now - seen["first"] < bt.FLAT_MIN_SPAN_S:
            return self._exit_fail(leg, reason, f"Kite shows only {few[0]} of the {want} that are still to be {'bought back' if leg.is_short else 'sold'}, and no order "
                                                f"explains it. Another strategy holds the same contract. No order was sent; the app looks again for two minutes, "
                                                f"then it books what is gone as closed. Check Orders and Positions in Kite", by_hand=False), None
        msg = (f"{self.strategy_id} {reason}: {leg.symbol} ({leg.leg_id}): Kite has shown only {few[0]} of its {want} for two minutes. Another strategy holds the same "
               f"contract. The app " + (f"closes only {few[1]}" if few[1] else "sends no order for it") + " and books the rest as closed. Check Orders and Positions in Kite.")
        write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][TOO_FEW] {msg}")
        record_alert("IC_FLATTEN_SKIPPED", msg, severity="warning", strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")
        return (None, few[1]) if few[1] else (self._exit_done(leg, rt.get("exit_fills") or []), None)

    def _exit_noted_before(self, leg: LegCore) -> bool:
        """An exit order of this leg was sent before the app was started again (or nobody can look): send_exit_once takes that one up first."""
        for k, r in _bt().exit_intents(self.strategy_id).items():
            if k.startswith(f"{self._group_id}:{leg.leg_id}:") and r.get("run") != getattr(self, "_run_id", None):
                order, readable = _bt().find_tagged(self.executor, r.get("tag"))
                if order is not None or not readable:
                    return True
        return False
    # ── SAME_STRIKE_20270101 END ──

    def _flat_proven(self, leg: LegCore) -> bool:
        """── FLAT_NEEDS_PROOF_20261115 ── see broker_truth.flat_proven."""
        rt = self._rt.get(leg.leg_id) or {}
        return _bt().flat_proven(self.executor, leg.symbol, self.strategy_id, leg.is_short,
                                 not_before_ts=rt.get("entry_ts"), clock=self._clock,
                                 log=write_audit_log)

    def _exit_done(self, leg: LegCore, fills):
        rt = self._rt[leg.leg_id]
        q = sum(f[0] for f in fills)
        px = (sum(f[0] * f[1] for f in fills) / q) if q > 0 else \
            self._last_fill_px(leg.symbol, "BUY" if leg.is_short else "SELL", leg=leg)
        # ── EXIT_OID_SAVE_20261116 ── DEF-034: the orders that filled this
        # exit are saved with the close (the 16 Nov 09:16 square-off rows had
        # no exit order id). Our own filled orders win over a looked-up one.
        _oids = list(dict.fromkeys(rt.pop("exit_fill_oids", None) or []))
        if _oids:
            rt["exit_order_id"] = ",".join(_oids)
        rt["exit_fills"], rt["exit_working"] = [], []
        if len(rt.get("slices") or []) == 1:       # ── LATE_STOPS_20270102 ── (DEF-495) (with more, a fill can be counted twice: DEF-515)
            self._say_over(leg, q - int(rt["slices"][0]))
        rt.pop("exit_retry_at", None)
        if rt.pop("exit_alerted_at", None):
            self._tell_in_turn(leg, {"message": f"{self.strategy_id}: {leg.symbol} "      # ── OWN_STOP_20270102 ──
                                                f"({leg.leg_id}) exit now CONFIRMED"
                                                + (f" @{px:.2f}" if px else "") + ".",
                                     "severity": "warning"})
        return ("FLAT", px if px else self._premium(leg.symbol, None))

    def _say_over(self, leg: LegCore, n: int) -> None:
        """── LATE_STOPS_20270102 ── (DEF-495) The app's exit had filled a part when the old stop order fired for the whole leg: n units too many. They
        belong to no strategy: the account guard shuts the option, and the user is told when this exit is through (no order waits for that)."""
        if n <= 0:
            return
        try:
            _bt().LEDGER.note_over(self.strategy_id, leg.symbol)
            msg = (f"{self.strategy_id}: {leg.symbol} ({leg.leg_id}): the app's exit and the old stop order (GTT) have both filled. {n} too many were "
                   f"{'bought' if leg.is_short else 'sold'}, and no strategy knows of them. Look under Positions in Kite and "
                   f"{'SELL' if leg.is_short else 'BUY'} {n} of it there once.")
            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][OVER] {msg}")
            alert = {"message": msg, "severity": "error"}
            say = (self._rt.get(leg.leg_id) or {}).get("_say")
            if say is not None:
                say.append(alert)
            else:
                _NA.page(notify_critical, [alert])
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][OVER_ERR] {leg.symbol} +{n} {e!r}")

    def _exit_fail(self, leg: LegCore, reason: str, why: str, *,
                   backoff: bool = True, by_hand: bool = True):
        rt = self._rt[leg.leg_id]
        if backoff:
            rt["exit_retry_at"] = time.time() + _EXIT_RETRY_BACKOFF_S
        write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][STUCK] {leg.leg_id} "
                        f"{leg.symbol} {reason}: {why}")
        now = time.time()
        if now - float(rt.get("exit_alerted_at") or 0) >= _EXIT_REALERT_S:
            rt["exit_alerted_at"] = now
            extra = ""
            if leg.is_short:
                extra = (" Its wing is being KEPT until the short is flat. To "
                         "flatten manually: BUY the short first, then SELL the wing.")
                if not by_hand:                          # ── SAME_STRIKE_20270101 ── what is left there can be another strategy's
                    extra = (" Its wing is being KEPT until then. Do not buy it back by hand before you have checked in Kite that this "
                             "leg is still open: what is left there can belong to the other strategy.")
            self._alert_stuck(leg, reason, why + "." + extra + " App retries automatically.")
        return ("FAIL", None)

    def _alert_stuck(self, leg: LegCore, reason: str, why: str):
        msg = (f"{self.strategy_id} {reason}: {leg.symbol} ({leg.leg_id}, "
               f"{'SHORT' if leg.is_short else 'LONG'} x{leg.qty}) — {why}")
        record_alert("IC_EXIT_STUCK", msg, severity="error",
                     strategy_id=self.strategy_id, symbol=leg.symbol, mode="live")
        self._tell_in_turn(leg, {"message": msg, "severity": "error"})      # ── OWN_STOP_20270102 ──

    def _wing_held(self, leg: LegCore) -> bool:
        """A WING (non-adjust BUY) is not sold while a SHORT of the same
        option type is still OPEN: selling it would leave a naked short
        (and the broker rejects it on margin — 2026-10-26)."""
        if leg.is_short or leg.is_adjust or self._paper:
            return False
        core = self._core
        # ── ADJ_PART_FILL_20270102 ── + PENDING: its sale is on its way (the second condor: who sells it sees the close, and undoes all of it)
        held = any(l.is_short and l.opt_type == leg.opt_type and (l.state == L_OPEN or (l.state == L_PENDING and self._second_out))
                   for l in list(core.legs.values()))
        if held:
            write_audit_log(f"[IC][{self.strategy_id}][WING_HELD] {leg.leg_id} "
                            f"{leg.symbol} kept — its {leg.opt_type} short is still open")
        return held
        # ── IC_EXIT_CONFIRM_20261026 END ──

    # ── IC_GTT_RACE_20260814 BEGIN ── (D3) broker fill truth
    def _last_fill_px(self, symbol: str, side: str, *, leg: Optional[LegCore] = None) -> Optional[float]:
        """COMPLETE fill of the given side that closed `leg` (broker order
        book). Used when flatten orders are skipped because the broker already
        closed the leg — the booked close must be the REAL fill, not a model
        price. Returns None when unresolvable.
        ── FILL_TRUTH_20261102 ── was "newest fill of that side on the symbol":
        after an ADJ bought the strike whose short had just been stopped, the
        short's exit lookup would take the ADJ's ENTRY. Now scoped to the
        leg (at/after its entry, never another leg's entry/exit order)."""
        try:
            orders = self.executor.get_orders() or []
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][FILL_READ_ERR] {e}")
            return None
        fp = _fill_pick()
        floor, excl, want = None, set(), None
        if leg is not None:
            rt = self._rt.get(leg.leg_id) or {}
            floor = rt.get("entry_ts")
            excl = set(self.known_order_ids(except_exit_of=leg.leg_id))
            want = int(leg.qty or 0) or None
        px, ids = fp.pick_exit_fill(orders, symbol=symbol, exit_side=side,
                                    not_before_ts=floor, exclude_ids=excl, want_qty=want)
        if px:
            if leg is not None and ids:
                self._rt.setdefault(leg.leg_id, {})["exit_order_id"] = ",".join(ids)
            return float(px)
        write_audit_log(f"[IC][{self.strategy_id}][FLATTEN][FILL_UNRESOLVED] "
                        f"no COMPLETE {side} found for {symbol} — booking model price")
        return None

    def known_order_ids(self, *, except_exit_of: Optional[str] = None) -> List[str]:
        """── FILL_TRUTH_20261102 ── every order id this group already owns:
        all legs' entry orders + every other leg's exit order."""
        out: List[str] = []
        for lid, rt in (self._rt or {}).items():
            out.extend(str(x) for x in (rt.get("order_ids") or []) if x)
            if lid != except_exit_of and rt.get("exit_order_id"):
                out.extend(x for x in str(rt["exit_order_id"]).split(",") if x)
        return out
    # ── IC_GTT_RACE_20260814 END ──

    # ==================================================================
    # PRICE / DB / NOTIFY plumbing
    # ==================================================================

    # ── BROKER_SESSION_GUARD_20261022 ── no-price exits are never silent
    def _noprice_note(self, leg, reason: str, *, deferred: bool) -> None:
        rt = self._rt.setdefault(leg.leg_id, {})
        now = time.time()
        if deferred:
            if now - float(rt.get("_noprice_log_ts") or 0) >= 60:
                rt["_noprice_log_ts"] = now
                write_audit_log(f"[IC][{self.strategy_id}][NOPRICE][DEFER] "
                                f"{leg.leg_id} {leg.symbol} {reason}: no fresh "
                                f"price — leg stays OPEN, retrying (never "
                                f"booked at entry)")
            return
        write_audit_log(f"[IC][{self.strategy_id}][NOPRICE][AT_ENTRY] "
                        f"{leg.leg_id} {leg.symbol} {reason}: closed with NO "
                        f"price — booked at entry {leg.entry_price}")
        if not rt.get("_noprice_alerted"):
            rt["_noprice_alerted"] = True
            record_alert("IC_NOPRICE_EXIT",
                         f"{self.strategy_id}: {leg.symbol} closed ({reason}) "
                         f"with NO market price — booked at entry "
                         f"{leg.entry_price}; this leg's P&L is not real. "
                         f"Check the broker session.",
                         severity="warning", strategy_id=self.strategy_id,
                         symbol=leg.symbol)

    def _premium(self, symbol: str, hint: Optional[float]) -> Optional[float]:
        if hint and hint > 0:
            return float(hint)
        if self._ltp_resolver is not None:
            try:
                v = self._ltp_resolver(symbol)
                if v and v > 0:
                    return float(v)
            except Exception as e:
                write_audit_log(f"[IC][{self.strategy_id}][LTP_RESOLVER_ERR] {symbol} {e}")
        try:
            res = LTPStore.get_with_timestamp(symbol)
            if res:
                ltp, ts = res
                if ltp and ltp > 0 and (time.time() - ts) <= LTP_STALENESS_SEC:
                    return float(ltp)
        except Exception:
            pass
        return None

    def _insert_all_rows(self, entry_ts: int):
        for leg in self._core.legs.values():
            rt = self._rt[leg.leg_id]
            oid = rt["order_ids"][0] if rt["order_ids"] else ""
            self._insert_row(leg, entry_ts, order_id=oid)

    def _insert_row(self, leg: LegCore, entry_ts: int, *, order_id: str, late: bool = False):
        rt = self._rt[leg.leg_id]
        rt.setdefault("entry_ts", int(entry_ts))   # ── FILL_TRUTH_20261102 ── exit-fill floor
        if rt.get("phantom"):
            return   # ADJ_ONLY: suppressed core legs are never booked
        direction = "SHORT" if leg.is_short else "LONG"
        cfg = self._cfg()
        lot_size = self._lot_size(cfg)
        group_id = self._group_id
        try:
            if self._paper:
                pid = str(uuid.uuid4())
                insert_paper_trade(
                    paper_trade_id=pid, strategy_name=self.strategy_id,
                    trade_mode="PAPER", symbol=leg.symbol, token=rt["token"],
                    side=leg.opt_type, entry_price=leg.entry_price,
                    candle_ts=entry_ts, sl_price=leg.sl or 0.0,
                    tp_price=leg.tp or 0.0, rr=0.0,
                    lots=leg.qty // max(1, lot_size), lot_size=lot_size,
                    qty=leg.qty, trade_direction=direction,
                    group_id=group_id, trade_class=leg.leg_id,
                )
                rt["db_id"] = pid
            else:
                tid = str(uuid.uuid4())
                insert_trade(
                    trade_id=tid, strategy_id=self.strategy_id,
                    # ── IC_SLOT_NS ── uniq_open_trade_per_slot is UNIQUE(slot)
                    # WHERE exit_time IS NULL — on slot ALONE. Bare "L1".."L4"
                    # collides across IC_V1/IC_V2 (and with V2 overnight-carry
                    # rows), silently rejecting the second entrant's inserts.
                    # Prefix with strategy_id (TSG_LIVE_BOOK convention); closes
                    # are unaffected — they go by rt["db_id"], never by slot.
                    slot=f"{self.strategy_id}_{leg.leg_id}",
                    symbol=leg.symbol, token=rt["token"],
                    entry_price=leg.entry_price, qty=leg.qty,
                    buy_order_id=order_id, sl_price=leg.sl or 0.0,
                    tp_price=leg.tp or 0.0, tp_mode="GTT",
                    state="PROTECTED", trade_direction=direction,
                    group_id=group_id, trade_class=leg.leg_id,
                    **({"entry_time": int(entry_ts)} if late else {}),      # ── ADJ_PART_FILL_20270102 ── when it was bought, not when that was known
                )
                rt["db_id"] = tid
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][DB_INSERT_FAIL][{leg.leg_id}] {e}")

    def _close_row(self, leg: LegCore) -> None:      # ── ADJ_PART_FILL_20270102 ── (was a part of _finish_close)
        rt = self._rt.get(leg.leg_id) or {}
        db_id = rt.get("db_id")
        try:
            if db_id:
                if self._paper:
                    close_paper_trade(paper_trade_id=db_id,
                                      exit_price=leg.exit_price or 0.0,
                                      exit_reason=leg.exit_reason or "")
                else:
                    close_trade(trade_id=db_id,
                                exit_price=leg.exit_price,
                                exit_order_id=rt.get("exit_order_id"),   # ── FILL_TRUTH_20261102 ──
                                exit_reason=leg.exit_reason or "")
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][DB_CLOSE_FAIL][{leg.leg_id}] {e}")

    def _finish_close(self, leg: LegCore):
        rt = self._rt.get(leg.leg_id) or {}
        if rt.get("phantom"):
            write_audit_log(
                f"[IC][LEG_CLOSE][PHANTOM] {leg.leg_id} {leg.symbol} "
                f"reason={leg.exit_reason} exit={leg.exit_price} pnl={leg.pnl()} "
                f"(ADJ_ONLY simulation — not booked)"
            )
            return
        self._close_row(leg)
        payload = {
            "strategy_id": self.strategy_id,
            "mode": "paper" if self._paper else "live",
            "symbol": leg.symbol, "side": leg.leg_id,
            "entry_price": leg.entry_price, "exit_price": leg.exit_price,
            "quantity": leg.qty, "pnl": leg.pnl(),
            "reason": leg.exit_reason,
        }
        try:
            r = leg.exit_reason or ""
            if r in ("SL", "MTC_COST", "MTC_MARKET_OUT"):
                notify_sl_exit(payload)
            elif r == "TP":
                notify_tp_exit(payload)
            else:
                notify_manual_exit(payload)
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][TG_EXIT_FAIL] {e}")
        write_audit_log(
            f"[IC][LEG_CLOSE] {leg.leg_id} {leg.symbol} reason={leg.exit_reason} "
            f"exit={leg.exit_price} pnl={leg.pnl()}"
        )

    def _notify_entry(self, mode: str, only: Optional[List[str]] = None):   # ── IC4_ICEFIELD_20261211 ── only: H legs
        # ── GROUP_ENTRY BEGIN ──
        # WAS: one notify_trade_entry per leg -> 4 near-identical messages
        # with no basket context. NOW: one composite basket message. The
        # in-app feed also gets ONE event (fired inside notify_group_entry),
        # so a condor entry is one tone, not four.
        # Phantom legs stay excluded, exactly as before.
        legs = []
        for leg in self._core.legs.values():
            if (self._rt.get(leg.leg_id) or {}).get("phantom"):
                continue
            if only is not None and leg.leg_id not in only:
                continue
            legs.append({
                "leg_id":      leg.leg_id,
                "action":      leg.action,
                "opt_type":    leg.opt_type,
                "symbol":      leg.symbol,
                "qty":         leg.qty,
                "entry_price": leg.entry_price,
            })
        if not legs:
            return
        sl_bits = [f"{l.leg_id} {l.sl:,.2f}"
                   for l in self._core.legs.values()
                   if l.is_short and l.sl and (only is None or l.leg_id in only)
                   and not (self._rt.get(l.leg_id) or {}).get("phantom")]
        expiry = next((l.expiry for l in self._core.legs.values()
                       if l.expiry), "")
        try:
            notify_group_entry({
                "strategy_id":    self.strategy_id,   # label = codename (UI_MASK)
                "mode":           mode,
                "expiry":         expiry,
                "risk":           ([["Short SL", " · ".join(sl_bits)]]
                                   if sl_bits else []),
                "legs":           legs,
            })
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][TG_ENTRY_FAIL] {e}")
        # ── GROUP_ENTRY END ──

    # ── IC_PAPER_FALLBACK_20261103 BEGIN ──
    def _paper_fallback_allowed(self) -> bool:
        """Only on a CLEAN PAPER_LIVE read (the mode where a paper book exists
        alongside live). LIVE-only keeps the hard block."""
        try:
            from app.risk.execution_modes import shadow_active
            return bool(shadow_active(self.strategy_id))
        except Exception:
            return False

    def _twin_qty(self, leg_id: str, live_qty: int, lot_size: int, opt_type, symbol) -> int:
        """The quantity the paper twin of this leg would have carried."""
        try:
            from app.trading.paper_lots import resolve_twin_lots
            live_lots = max(1, int(live_qty) // max(1, int(lot_size)))
            tl, _ = resolve_twin_lots(self.strategy_id, live_lots, side=opt_type, symbol=symbol,
                                      trade_class=leg_id)
            return max(1, int(tl)) * int(lot_size)
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][PAPER_FALLBACK][SIZE_ERR] {leg_id}: {e!r} — live size")
            return int(live_qty)

    def _enter_paper_fallback(self, core: GroupCore, rt: Dict[str, dict], cfg, lot_size: int, freeze: int) -> None:
        self._paper = True
        self._paper_fallback = True
        for lid, leg in core.legs.items():
            q = self._twin_qty(lid, leg.qty, lot_size, leg.opt_type, leg.symbol)
            if q != leg.qty:
                write_audit_log(f"[IC][{self.strategy_id}][PAPER_FALLBACK] {lid} {leg.symbol} "
                                f"{leg.qty} → {q} (paper twin size)")
                leg.qty = q
                try:
                    rt[lid]["slices"] = slice_qty(q, freeze, lot_size)
                except Exception:
                    rt[lid]["slices"] = [q]
            rt[lid]["paper"] = True
        write_audit_log(f"[IC][{self.strategy_id}][PAPER_FALLBACK] LIVE refused on margin — "
                        f"today's group runs PAPER-only (no broker orders)")
    # ── IC_PAPER_FALLBACK_20261103 END ──

    def _margin_ok(self, core: GroupCore, cfg) -> bool:
        """D8 — ADVISORY-FAIL-OPEN: only a CONFIRMED shortfall blocks."""
        if not cfg.get("margin_guard", True):
            return True
        fn = getattr(self.executor, "get_basket_margin", None)
        if fn is None:
            write_audit_log(f"[IC][{self.strategy_id}][MARGIN] get_basket_margin unavailable — proceeding (fail open)")
            return True
        try:
            basket = [
                {"symbol": l.symbol, "qty": l.qty,
                 "transaction_type": "SELL" if l.is_short else "BUY"}
                for l in core.legs.values()
            ]
            res = fn(basket) or {}
            required  = float(res.get("required") or 0.0)
            available = float(res.get("available") or 0.0)
            # ── IC_MARGIN_HEADROOM_20261105 ── Kite's basket figure is an
            # ESTIMATE taken before the four orders go in one by one.
            # 2026-11-04 09:18: basket said ₹1,26,373 against ₹1,36,993
            # available (pass); 5 s later the 4th leg was rejected needing
            # ₹1,38,009 (+9.2%). Three real legs were bought and dumped.
            # Require headroom (config margin_buffer_pct, default 5; 0 = old rule).
            try:
                buf = max(0.0, float(cfg.get("margin_buffer_pct", 5) or 0.0))
            except (TypeError, ValueError):
                buf = 5.0
            need = required * (1.0 + buf / 100.0)
            self._last_margin = (need, available)        # ── IC_PAPER_FALLBACK_20261103 ──
            self._last_margin_raw = (required, buf)
            if required > 0 and available > 0 and need > available:
                write_audit_log(f"[IC][{self.strategy_id}][MARGIN][BLOCK] required={required:.0f} "
                                f"+{buf:g}% headroom={need:.0f} available={available:.0f}")
                return False
            write_audit_log(f"[IC][{self.strategy_id}][MARGIN][OK] required={required:.0f} "
                            f"+{buf:g}% headroom={need:.0f} available={available:.0f}")
            return True
        except Exception as e:
            write_audit_log(f"[IC][{self.strategy_id}][MARGIN][ERR] {e} — proceeding (fail open)")
            return True

    # ==================================================================
    # KILL SWITCH (2026-07-26 lock: overrides EVERYTHING, incl. the
    # first-candle rule — a human pressing KILL means NOW)
    # ==================================================================

    def kill_all(self) -> dict:
        """
        Emergency stop for the active group. Sequence (approved doctrine):
          1. Drop pending MTC/ADJ (nothing new may fire mid-kill).
          2. Cancel EVERY open leg's GTTs, cancel-VERIFIED. ANY unverified
             cancel → ABORT before flattening (never market-out against an
             armed GTT — the double-fire accidental-position hazard) and
             report which GTTs survived for manual deletion in Kite.
          3. force_square_off_all(reason="MANUAL") — shorts first; carried
             legs close too (kill overrides the 09:16 wait).
          4. Housekeeping clears the carry snapshot once finalized;
             pendings stay cleared.
        Returns {"ok", "closed", "remaining", "stuck_gtts": [...]}.
        Never flips the mode — the kill route owns the PAPER flip, and only
        after this reports fully flat.
        """
        core = self._core
        if core is None or core.state not in (G_OPEN, G_CLOSING):
            n = self.force_square_off_all(reason="MANUAL")      # ── ADJ_PART_FILL_20270102 ── (the second condor that waits, a buy without an end)
            left = (len(core.open_legs()) if core is not None else 0) + len(self._adj_open)
            return {"ok": not left, "closed": n, "remaining": left, "stuck_gtts": []}

        write_audit_log(f"[IC][{self.strategy_id}][KILL] initiated — pendings dropped "
                        f"mtc={list(self._pending_mtc)} "
                        f"adjust={list(self._pending_adjust)}")
        self._pending_mtc.clear()
        self._pending_adjust.clear()
        self._cancel_second("kill switch")           # ── IC4_ICEFIELD_20261211 ──

        # ── 2: full GTT sweep, abort on ANY survivor ──
        stuck: list = []
        if not self._paper:
            for leg in core.open_legs():
                rt = self._rt.get(leg.leg_id) or {}
                if rt.get("phantom"):
                    continue
                for gid in list(rt.get("gtt_ids") or []):
                    gone = False
                    try:
                        gone = self.executor.cancel_gtt_verified(gid)
                    except Exception as e:
                        write_audit_log(f"[IC][{self.strategy_id}][KILL][CANCEL_ERR] gtt={gid} {e}")
                    if gone:
                        if not _bt().stop_fired(self.executor, gid):     # ── SAME_STRIKE_20270101 ── (DEF-437) fired: it stays, _flatten_live counts its order
                            self._gtt_off(rt, gid)
                    else:
                        stuck.append({"leg_id": leg.leg_id,
                                      "symbol": leg.symbol, "gtt_id": str(gid)})
        if stuck:
            write_audit_log(f"[IC][{self.strategy_id}][KILL][ABORT] unverified GTT cancels: {stuck} "
                            f"— NOT flattening (armed-GTT double-fire hazard)")
            try:
                notify_critical({"message":
                    f"{self.strategy_id} KILL ABORTED: could not cancel GTT(s) "
                    + ", ".join(f"{s['gtt_id']}({s['symbol']})" for s in stuck)
                    + ". DELETE THEM MANUALLY in Kite, then press KILL again.",
                    "severity": "error"})
            except Exception:
                pass
            record_alert("IC_KILL_ABORT",
                         f"{self.strategy_id} kill aborted — {len(stuck)} GTT(s) still "
                         f"armed. Delete manually, then retry.",
                         severity="error", strategy_id=self.strategy_id)
            remaining = len(core.open_legs())
            return {"ok": False, "closed": 0, "remaining": remaining,
                    "stuck_gtts": stuck}

        # ── 3: flatten everything (reason MANUAL — existing DB vocabulary) ──
        closed = self.force_square_off_all(reason="MANUAL")
        remaining = len(core.open_legs()) + len(self._adj_open)      # ── ADJ_PART_FILL_20270102 ── + a buy whose end nobody knows
        write_audit_log(f"[IC][{self.strategy_id}][KILL] square-off closed={closed} "
                        f"remaining={remaining} state={core.state}")
        record_alert("IC_KILL",
                     f"{self.strategy_id} KILL: {closed} leg(s) closed"
                     + (f", {remaining} STILL OPEN" if remaining else ""),
                     severity="error" if remaining else "info",
                     strategy_id=self.strategy_id)
        return {"ok": remaining == 0, "closed": closed,
                "remaining": remaining, "stuck_gtts": []}

    # ==================================================================
    # INSPECTION (API / UI / monitor)
    # ==================================================================

    def current_group(self) -> Optional[GroupCore]:
        return self._core

    def leg_runtime(self, leg_id: str) -> dict:
        return dict(self._rt.get(leg_id) or {})

    # ── IC_TRAIL_VIEW_20261222 ── (TD-319) read only: what the Dashboard panel and the Fleet report show of T
    def trail_view(self, leg_id: str) -> Optional[dict]:
        """The trailing SL of an open adjustment buy, as _adj_trail_minute_check works it: `high` = the best 1-minute
        close since entry, `arm_at` = the high at which it starts, `sl` = the level a 1-minute close at or under closes
        the leg (None until it has started). None when the leg has no trail, is closed, or was carried overnight."""
        try:
            leg = self._core.legs.get(leg_id)
            tr = (self._rt.get(leg_id) or {}).get("trail")
            if leg is None or not tr or not leg.is_adjust or leg.state != L_OPEN or leg.carried:
                return None
            entry = float(leg.entry_price or 0)
            if entry <= 0:
                return None
            arm, pct = float(tr["arm"]), float(tr["pct"])
            high, armed = max(float(tr.get("best") or entry), entry), bool(tr.get("armed"))
            return {"armed": armed, "high": round(high, 2), "arm_at": round(entry * (1 + arm / 100.0), 2),
                    "sl": round(high * (1 - pct / 100.0), 2) if armed else None, "arm_pct": arm, "give_pct": pct}
        except Exception:
            return None

    def is_paper(self) -> bool:
        return self._paper

    def is_adjust_only(self) -> bool:
        return self._adjust_only

    def carry_committed(self) -> bool:
        return self._carry_committed

    def carry_entry_date(self):
        """'YYYY-MM-DD' the carried legs were entered, or None."""
        return self._carry_entry_date

    def pending_view(self) -> dict:
        return {
            "mtc": dict(self._pending_mtc),
            "adjust": dict(self._pending_adjust),
        }

    def has_open_group(self) -> bool:
        return self._core is not None and self._core.state in (G_OPEN, G_CLOSING)

    def second_pending(self) -> bool:            # ── IC4_ICEFIELD_20261211 ── H waits on process_due
        return bool(self._second or self._adj_open)     # ── ADJ_PART_FILL_20270102 ── (so does a buy without an end, also when all else is closed)