# backend/app/engine/tsg/tsg_manager.py
#
# TSG_V1 — Manager (live + paper) — Phase 1 (LD1–LD10, locked 2026-08-02)
# ============================================================================
# Wrapper around the PURE tsg_live_core.TsgDayCore: owns time, data, orders,
# persistence, notifications. The core owns every DECISION — this file must
# never re-implement a rule the core (and therefore the backtest) already
# owns. Modeled on ic_group_manager.py minus everything TSG doesn't have:
# no GTTs, no MTC, no adjustments, no carry. Every exit is an engine-driven
# basket close at 1m boundaries.
#
#   PAPER (Phase 1 validated path): fills at the evaluated mark; rows via
#     paper_trades_repo — same object graph as live (IC D9 doctrine).
#   LIVE (pre-wired, gated by resolve_execution_mode — Phase 2 flips the
#     config, not the code): market entries buys-first with all-or-unwind,
#     market exits with synchronous confirm; failures alert CRITICAL and
#     retry on the next tick rather than silently dropping.
#
# PERSISTENCE (LD6): every mutation snapshots core.to_state() to
# ~/.scalp-app/state/TSG_V1_session.json (atomic tempfile+fsync+os.replace —
# ic_carry_store pattern). Boot restores a SAME-DAY session only; a stale
# session is archived to audit and cleared (TSG holds nothing overnight).
#
# LD11 / IV13 (2026-08-03): ENTRY-IV FLOOR. min_entry_iv (decimal, 0=off,
# validated 0.10: +5.9% net at unchanged day-DD, walk-forward PASS on both
# halves). Decided from LADDER LTPs at selection time — BEFORE any order —
# using the same parity-spot + OTM-preference solve as the anchors. Mean
# of the shorts' pre-entry IVs below the floor → day SKIPPED (state
# D_SKIPPED + skip_reason, surfaced on the dashboard panel + TSG_SKIP
# alert). Unsolvable → FAIL-OPEN (enter; audit-logged), matching the
# backtest's iv_filter_open_days. The filter and the breaker's anchors solve
# from the same LTPs (── ENTRY_ON_TIME_20270101 ──; the anchors used the fills).
#
# IV INPUTS (LD2/IV10): once per minute the manager batch-quotes the open
# legs + each short strike's OPPOSITE-type sibling, infers parity spot from
# the shorts' strikes (S ≈ C − P + K, short-tau approximation — documented
# divergence: backtest uses the r-discounted ladder solve), and solves each
# short's strike IV OTM-side-first via ic_synth_wing.implied_vol (a pure
# pricing module — no live/backtest coupling beyond math).
# ============================================================================

import json
import os
import uuid
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone, date as _date
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.event_bus.audit_logger import write_audit_log
from app.execution.exit_order_driver import drive_exit_order   # ── TSG_EXIT_CONFIRM_20261026 ──
from app.execution.wing_entry import place_wing   # ── WING_FAST_FILL_20261111 ──
from app.execution import broker_truth as _BT     # ── BROKER_TRUTH_20261114 ──
from app.execution import instance_guard as _IG   # ── EXIT_INTENT_20261115 ──
from app.execution import no_answer as _NA        # ── NO_ANSWER_20261228 ──
from app.execution import margin_check as _MC     # ── MARGIN_CHECK_20261224 ── (TD-341)
from app.engine.scalp_common.live_exit import NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY, closed_by_hand   # ── SAME_STRIKE_20270101 ── (DEF-439)
from app.event_bus.inapp_events import record_alert
from app.services.still_working import beat   # ── STILL_WORKING_20261224 ──
from app.config.strategy_loader import load_strategy_config
from app.engine.entry_turn import orders_through   # ── ENTRY_ON_TIME_20270101 ──
from app.risk.risk_mtm_guard import is_day_blocked
from app.risk.strategy_max_loss_guard import check_strategy_max_loss
from app.risk import account_guard as _AG            # ── ACCOUNT_GUARD_20261224 ──
from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade
from app.db import paper_price_repair as PPR   # ── OUTAGE_CATCHUP_20261224 ── (DEF-262)
# ── TSG_LIVE_BOOK ── live legs were never written to any table (see
# _book_live_row); IC's D9 doctrine is paper->paper_trades, live->trades.
from app.db.trades_repo import insert_trade, close_trade
from app.backtest.ic import ic_synth_wing as SW

from app.engine.tsg.tsg_live_core import (
    TsgDayCore, TsgLeg, resolve_lots,
    resolve_mtm_sl,   # ── TSG_SL_PER_LOT_20261015 ──
    D_IDLE, D_OPEN, D_PARTIAL, D_CLOSED, D_ABORTED, D_SKIPPED,
    L_OPEN,
    D_ENTERING, L_PENDING, L_CLOSED, L_DEAD,   # ── TSG_CRASH_20261224 ──
)

IST = timezone(timedelta(minutes=330))
STRATEGY_ID = "TSG_V1"

STATE_DIR = Path.home() / ".scalp-app" / "state"
SESSION_PATH = STATE_DIR / "TSG_V1_session.json"

DEFAULT_LEGS = [
    {"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 85},
    {"id": "L2", "action": "SELL", "opt_type": "PE", "premium_max": 85},
    {"id": "L3", "action": "BUY", "opt_type": "CE", "premium_max": 5},
    {"id": "L4", "action": "BUY", "opt_type": "PE", "premium_max": 5},
]


def _now_ist() -> datetime:
    return datetime.now(IST)


def _ts() -> int:
    return int(time.time())


# ── TSG_EXIT_CONFIRM_20261026 ── exit-order driving (see _drain_exits)
_EXIT_CHASE_S = 25
_EXIT_REPEG_EVERY_S = 4
_EXIT_REALERT_S = 300


# ── FLEET_EOD_ALERT_FIX_20260908 ── one-line, Telegram-sized reason text.
def _reason_text(status, msg, limit=220) -> str:
    s = " ".join(str(msg or "").split())
    out = f"{status}: {s}" if s else str(status or "")
    return out if len(out) <= limit else out[:limit - 1] + "…"



# ── ENTRY_FAST_CONFIRM_20261109 ── entry fill polls every 0.3 s (was 1 s): legs are bought and sold
# one after another, so each poll interval delays the next leg.
_ENTRY_POLL_S = 0.3

def _sid(o) -> str:
    """── TSG_V2_20261216 ── the strategy id of a manager (TSG_V1 for a
    stand-in object without one — tests call methods on SimpleNamespace)."""
    return getattr(o, "STRATEGY_ID", STRATEGY_ID)


def _tg(o) -> str:
    """── TSG_V2_20261216 ── the audit-log tag of a manager ("TSG" = TSG_V1)."""
    return getattr(o, "_TAG", "TSG")


class TsgManager:
    # ── TSG_V2_20261216 ── one manager class for the Tigris family: TSG_V1
    # keeps every id, file name, message and log tag it had; a subclass
    # (tsg_v2_manager.TsgV2Manager) sets its own and adds its rules.
    STRATEGY_ID = STRATEGY_ID
    CORE_CLS = TsgDayCore
    _TAG = "TSG"

    def _session_path(self) -> Path:
        """TSG_V1: the module's SESSION_PATH (read at call time, so a test's
        patch holds); any other id: STATE_DIR/<id>_session.json."""
        if _sid(self) == "TSG_V1":
            return SESSION_PATH
        return STATE_DIR / f"{_sid(self)}_session.json"

    def _configure_core(self, core, cfg: dict, lots: int) -> None:
        """Hook: a subclass sets its own rules on the day's core (TSG_V1: none)."""
        return None

    def __init__(self, executor=None, quote_fn: Optional[Callable] = None):
        """executor: ZerodhaOrderExecutor (None in pure-paper startup —
        attach_executor() later; house rule: pre-built by the runtime so a
        mid-session PAPER→LIVE flip needs no restart).
        quote_fn(symbols: List[str]) -> {symbol: ltp} — injectable for
        tests; the runtime wires a batched data-kite quote."""
        self.executor = executor
        self._quote_fn = quote_fn
        self._lock = threading.RLock()
        self._core: Optional[TsgDayCore] = None
        self._paper = True
        self._entry_date: Optional[str] = None     # once-per-day latch
        self._expiry_iso: str = ""
        self._token_by_sym: Dict[str, dict] = {}   # symbol → chain row meta
        self._sibling: Dict[str, str] = {}         # short leg_id → opp symbol
        self._paper_row_ids: Dict[str, str] = {}   # leg_id → paper_trade_id
        # ── TSG_LIVE_BOOK ── leg_id → trades.trade_id (LIVE mode). Persisted
        # in the session file: a mid-day restart that loses these leaves the
        # rows OPEN forever, and tomorrow's entry then trips
        # uniq_open_trade_per_slot on the same slot.
        self._live_row_ids: Dict[str, str] = {}
        self._group_id: Optional[str] = None
        self._lot_size = 65
        # ── TSG_EXIT_CONFIRM_20261026 ── live exits that are asked but not yet
        # CONFIRMED: leg_id → reason; leg_id → working order id; leg_id →
        # [(qty, px)] fills. Persisted in the session file.
        self._pending_exits: Dict[str, str] = {}
        self._unsure_shorts: set = set()       # ── NO_ANSWER_20261228 ── shorts whose order the broker did not answer
        self._kept_since: Dict[str, Optional[float]] = {}      # their hedges: held since; None = the user has been told
        self._exit_working: Dict[str, str] = {}
        self._exit_fills: Dict[str, list] = {}
        self._exit_alerted_at: Dict[str, float] = {}
        self._intent_unknown: set = set()          # ── EXIT_INTENT_20261115 ──
        self._exit_settled: set = set()            # exit order ids whose fills are counted
        self._run_id = uuid.uuid4().hex[:8]         # notes of THIS run are never "recovered"
        self._sleep, self._clock = time.sleep, time.time   # test-injectable
        self._px_seen: Dict[str, float] = {}        # ── OUTAGE_CATCHUP_20261224 ── symbol → time of its last quote
        # ── TSG_CRASH_20261224 ── (DEF-245) the entry on its way: the order that may be at
        # the broker without being in our own state yet (None = none). In the session file
        # only while it is set; see _note_entry / _recover_entry.
        self._entry_wip: Optional[dict] = None
        self._wip_alerted_at = 0.0
        self._margin_alert_day: Optional[str] = None   # ── MARGIN_CHECK_20261224 ── one alert a day
        # ── BROKER_TRUTH_20261114 ── tell the other strategies what we hold
        try:
            _BT.LEDGER.register(_sid(self), self._ledger_view)
        except Exception:
            pass
        self._restore_session()
        self._sweep_stale_live_rows()   # ── TSG_STALE_SWEEP ──
        self._check_after_restart()     # ── TSG_CRASH_20261224 ── (DEF-245)

    # ── wiring ──────────────────────────────────────────────────────────
    def attach_executor(self, executor):
        self.executor = executor

    def attach_quote_fn(self, fn: Callable):
        self._quote_fn = fn

    # ── config ──────────────────────────────────────────────────────────
    def _cfg(self) -> dict:
        try:
            return load_strategy_config(_sid(self)) or {}
        except Exception:
            return {}

    @staticmethod
    def _legs_cfg(cfg: dict) -> List[dict]:
        legs = cfg.get("legs")
        return legs if isinstance(legs, list) and legs else DEFAULT_LEGS

    # ── panel state ─────────────────────────────────────────────────────
    def snapshot(self) -> Optional[dict]:
        with self._lock:
            if self._core is None:
                return None
            d = self._core.to_state()
            d["paper"] = self._paper
            d["expiry"] = self._expiry_iso
            marks = {i: (self._core.legs[i].last_mark)
                     for i in self._core.legs}
            d["day_mtm"] = self._core.day_mtm(
                {i: m for i, m in marks.items() if m is not None}) \
                if self._core.state in (D_OPEN, D_PARTIAL) else \
                self._core.realized
            return d

    def has_open_day(self) -> bool:
        with self._lock:
            return (self._core is not None
                    and self._core.state in (D_OPEN, D_PARTIAL))

    def latched_today(self) -> bool:
        return self._entry_date == _now_ist().date().isoformat()

    # ── ENTRY (LD3/LD5) ─────────────────────────────────────────────────
    def enter_day(self, chain, *, mode: str) -> bool:
        """chain = (expiry_date, rows, ltp_by_symbol) from
        snapshot_weekly_chain (fail-closed: (None, [], {}) → no entry)."""
        with self._lock:
            return self._enter_day_impl(chain, mode=mode)

    def _enter_day_impl(self, chain, *, mode: str) -> bool:
        today = _now_ist().date().isoformat()
        if self.latched_today():
            return False
        if self.has_open_day():
            write_audit_log(f"[{_tg(self)}][ENTRY] open book — entry blocked")
            return False
        try:
            if is_day_blocked(_sid(self)):
                write_audit_log(f"[{_tg(self)}][ENTRY] day blocked — NO ENTRY")
                self._entry_date = today
                return False
        except Exception:
            pass
        try:
            over = check_strategy_max_loss(_sid(self))
            if over == "SETTINGS_UNREADABLE":      # ── SETTINGS_KEPT_20270102 ── (DEF-470) no limit was reached, nobody can read it: the day stays open
                write_audit_log(f"[{_tg(self)}][ENTRY] the daily limits cannot be read at this moment — asked again while the entry window lasts")
                return False
            if over:
                self._alert("TSG_MAX_LOSS",
                            f"{_sid(self)} max-loss guard active — NO ENTRY today",
                            severity="warning", mode=mode.lower())
                self._entry_date = today
                return False
        except Exception:
            pass
        # ── ACCOUNT_GUARD_20261224 ── (TD-338) no new LIVE trade today: like the max-loss day, over before any order
        if mode == "LIVE" and _AG.refuse(_sid(self), "today's trade"):
            self._entry_date = today
            return False

        expiry, rows, ltp = chain if chain else (None, [], {})
        if not expiry or not rows:
            self._alert("TSG_NO_CHAIN",
                        f"{_sid(self)}: chain snapshot unavailable — NO ENTRY "
                        "today (fail closed)", severity="warning",
                        mode=mode.lower())
            self._entry_date = today
            return False

        cfg = self._cfg()
        # ── ENTRY_ON_TIME_20270101 ── (DEF-459) the lots and caps of real orders come from this read. A file that cannot be read gives the
        # built-in settings (10 lots, PAPER) without a word; and the user may have switched Tigris off while the prices were read. The
        # other way round, `mode` came from such a failed read: a LIVE day would quietly have become a paper one.
        says = str(cfg.get("trade_execution_mode", mode) or "").strip().upper()
        if (says in ("LIVE", "PAPER_LIVE")) != (mode == "LIVE"):
            write_audit_log(f"[{_tg(self)}][ENTRY] {mode} was asked for, the settings say {says or 'nothing'} at this moment (changed, or not readable) — "
                            "no entry on this; asked again while the entry window lasts")
            return False
        lot_size = int(cfg.get("lot_size", 65) or 65)
        self._lot_size = lot_size
        is_expiry = (str(expiry) == today)
        base_lots = int(cfg.get("lots", 1) or 1)
        lots = resolve_lots(base_lots,
                            int(cfg.get("expiry_lots", 0) or 0), is_expiry)
        # LD5a (2026-08-03): MTM SL/target scale with the day's lots so the
        # PER-LOT risk geometry stays exactly what the backtest validated
        # (₹35k @ 10 lots ≡ ₹3.5k/lot). The expiry lot-scaling analysis was
        # linear P&L scaling — which scales the SL implicitly — so this
        # rule matches the evidence, not just intuition. IV knobs are vol-
        # points (lot-independent) and deliberately do NOT scale.
        risk_scale = (lots / base_lots) if base_lots > 0 else 1.0

        ladder: Dict[str, list] = {"CE": [], "PE": []}
        meta: Dict[str, dict] = {}
        for r in rows:
            sym = r.get("tradingsymbol")
            it = r.get("instrument_type")
            px = ltp.get(sym)
            if sym and it in ("CE", "PE") and px and px > 0:
                ladder[it].append((sym, float(px)))
                meta[sym] = r
        self._token_by_sym = meta
        self._expiry_iso = str(expiry)

        # ── OPEN_GUARD_20261217 ── LIVE: holdings on this account that cannot
        # be read → no entry yet (the engine retries while the entry window
        # lasts; a missed window skips the day). Never opened blind.
        _og_live = (mode == "LIVE")
        if _og_live:
            _og_why = _BT.open_block("", _sid(self), "BUY")
            if _BT.is_unknown(_og_why):
                _BT.open_refused(_sid(self), "OPEN", "", _og_why,
                                 where="basket entry — retried while the entry window lasts")
                return False

        core = self.CORE_CLS(
            # ── TSG_SL_PER_LOT_20261015 ── per-lot × the day's lots (expiry lots
            # included); a never-migrated config keeps the LD5a ratio rule.
            mtm_sl=resolve_mtm_sl(cfg, lots, base_lots),
            mtm_sl_hard_mult=abs(float(cfg.get("mtm_sl_hard_mult", 1.05) or 0)),   # ── TSG_HARD_STOP_20260911 ──
            mtm_target=abs(float(cfg.get("mtm_target", 0) or 0)) * risk_scale,
            iv_sl_pct=abs(float(cfg.get("iv_sl_pct", 0) or 0)),
            iv_sl_delta_pts=abs(float(cfg.get("iv_sl_delta_pts", 4) or 0)),
            entry_date=today,
        )
        self._configure_core(core, cfg, lots)   # ── TSG_V2_20261216 ──
        write_audit_log(   # ── TSG_SL_PER_LOT_20261015 ──
            f"[{_tg(self)}][SL] day SL ₹{core.mtm_sl:,.0f} = "
            + (f"₹{abs(float(cfg.get('mtm_sl_per_lot') or 0)):,.0f}/lot × {lots} lots"
               if cfg.get("mtm_sl_per_lot") is not None and str(cfg.get("mtm_sl_per_lot")).strip() != ""
               else f"legacy total × {risk_scale:.2f}")
            + (" [EXPIRY-DAY]" if is_expiry else ""))
        planned, _og_why = self._og_plan(
            core, ladder, self._legs_cfg(cfg), lot_size, lots, meta,
            # ── TSG_WING_GUARD_20261111 ── backtest fail-open parity
            bool(cfg.get("wing_fallback_cheapest", True)), _og_live)
        if _og_why:                                    # ── OPEN_GUARD_20261217 ── not latched: retried
            _BT.open_refused(_sid(self), "OPEN", "", _og_why,
                             where="basket entry — retried while the entry window lasts")
            return False
        # ── MARGIN_CHECK_20261224 ── (TD-341) LIVE: the four legs against the account, before anything
        # of today is noted down. Short → no order, not latched: asked again while the entry window lasts.
        if _og_live and self._margin_refused(planned, cfg):
            return False
        try:                                               # ── PICK_RECORD_20261218 ── (TD-297) what the pick saw: log only
            from app.engine import pick_record as _PR
            _PR.note_tsg(_sid(self), mode, "ENTRY", self._legs_cfg(cfg), ladder, planned)
        except Exception:
            pass
        self._core = core
        self._entry_date = today
        if planned is None:
            self._alert("TSG_SKIP",
                        f"{_sid(self)} skipped today: {core.skip_reason}",
                        severity="warning", mode=mode.lower())
            self._persist()
            return False

        # ── TSG_WING_GUARD_20261111 BEGIN ── a hedge wing must never go
        # missing in silence (2026-11-11: L4 BUY PE dropped, no alert).
        _cfg_n = len(self._legs_cfg(cfg))
        _absent = [n for n in core.wing_notes if " ABSENT " in n]
        for _n in core.wing_notes:
            write_audit_log(f"[{_tg(self)}][WING] {_n}")
        if _absent and str(cfg.get("wing_absent_policy", "SKIP")
                           ).upper() != "ENTER":
            core.state = D_SKIPPED
            core.skip_reason = ("hedge wing missing — " + "; ".join(_absent)
                                + " — NOT entering an unhedged short")
            for _l in planned:
                core.legs.pop(_l.leg_id, None)
            self._alert("TSG_WING_MISSING",
                        f"{_sid(self)} NO ENTRY today: {core.skip_reason}",
                        severity="error", mode=mode.lower())
            self._persist()
            return False
        if core.wing_notes or len(planned) < _cfg_n:
            self._alert("TSG_WING_MISSING" if _absent else "TSG_WING_FALLBACK",
                        f"{_sid(self)} entering {len(planned)}/{_cfg_n} legs: "
                        + "; ".join(core.wing_notes or
                                    [f"{_cfg_n - len(planned)} leg(s) not planned"]),
                        severity="error" if _absent else "warning",
                        mode=mode.lower())
        # ── TSG_WING_GUARD_20261111 END ──

        # ── LD11 / IV13 ── entry-IV floor from ladder LTPs (pre-order)
        floor = abs(float(cfg.get("min_entry_iv", 0) or 0))
        if floor > 0:
            _spot = self._parity_spot(ltp)
            _eivs = []
            for l in planned:
                if not l.is_short:
                    continue
                _sib = self._sibling_symbol(l)
                _iv = self._solve_strike_iv(
                    l, dict(ladder[l.opt_type]).get(l.symbol),
                    ltp.get(_sib) if _sib else None, _spot)
                if _iv is not None:
                    _eivs.append(_iv)
            if _eivs:
                _mean = sum(_eivs) / len(_eivs)
                if _mean < floor:
                    core.state = D_SKIPPED
                    core.skip_reason = (f"entry IV {_mean:.3f} below floor "
                                        f"{floor:g} — dead low-vol day "
                                        f"(IV13)")
                    self._alert("TSG_SKIP",
                                f"{_sid(self)} NO ENTRY: {core.skip_reason}",
                                severity="warning", mode=mode.lower())
                    write_audit_log(f"[{_tg(self)}][IV_FLOOR] {core.skip_reason}")
                    self._persist()
                    return False
                write_audit_log(f"[{_tg(self)}][IV_FLOOR] entry IV {_mean:.3f} >= "
                                f"{floor:g} — clear to enter")
            else:
                write_audit_log(f"[{_tg(self)}][IV_FLOOR] entry IVs unsolvable — "
                                "fail-open (entering)")

        self._paper = (mode != "LIVE")
        entry_px = {l.leg_id: dict(ladder[l.opt_type]).get(l.symbol)
                    for l in planned}
        # ── TSG_CRASH_20261224 ── (DEF-245) what a restart needs to finish this entry: the
        # planned prices and the quotes the entry IVs are solved from. LIVE: written before
        # every order (_note_entry); PAPER: once, before the first row.
        _ks = {l.strike for l in planned if l.is_short}
        self._entry_wip = {"kind": "PAPER" if self._paper else "ENTRY", "px": entry_px,
                           "ltp": {s: ltp.get(s) for s, m in meta.items()
                                   if float(m.get("strike") or 0) in _ks}}
        # ── BROKER_TRUTH_20261114 ── live: reserve the contracts first
        if self._paper:
            self._persist()                    # ── TSG_CRASH_20261224 ──
            ok = self._enter_paper(planned, entry_px)
        else:
            self._reserve_entry(planned)
            try:
                ok = self._enter_live(planned, entry_px)
            finally:
                try:
                    _BT.LEDGER.release(_sid(self))
                    _BT.LEDGER.unclaim(_sid(self))     # ── OPEN_GUARD_20261217 ── own state shows the legs now
                except Exception:
                    pass
        self._entry_wip = None                 # ── TSG_CRASH_20261224 ── every leg is booked, or unwound
        orders_through()                       # ── ENTRY_ON_TIME_20270101 ── the next basket on this account need not wait for our messages
        if ok:
            self._anchor_entry_ivs(ltp)
            self._persist()
            _rs = (f" risk×{risk_scale:.2f} (SL ₹{core.mtm_sl:,.0f})"
                   if abs(risk_scale - 1.0) > 1e-9 else "")
            self._notify(f"{_sid(self)} ENTERED ({'paper' if self._paper else 'LIVE'})"
                         f" lots={lots}{' [EXPIRY-DAY]' if is_expiry else ''}{_rs}: "
                         + ", ".join(f"{l.leg_id} {l.action} {l.symbol}"
                                     for l in planned)
                         + (" ⚠ " + "; ".join(core.wing_notes)          # ── TSG_WING_GUARD_20261111 ──
                            if core.wing_notes else ""))
            # ── GROUP_ENTRY ── Telegram basket message (was: never sent —
            # _notify only reaches the in-app bell, so TSG entries were
            # silent on Telegram since launch).
            self._notify_group_entry(lots, is_expiry)
        return ok

    def _enter_paper(self, planned: List[TsgLeg], entry_px: Dict,
                     have: Optional[Dict[str, str]] = None) -> bool:
        for l in planned:
            px = entry_px.get(l.leg_id)
            self._core.leg_filled(l.leg_id, px, order_id="PAPER")
            if have and l.leg_id in have:      # ── TSG_CRASH_20261224 ── its row was written before the restart
                self._paper_row_ids[l.leg_id] = have[l.leg_id]
                continue
            try:
                pid = str(uuid.uuid4())
                tok = int((self._token_by_sym.get(l.symbol) or {})
                          .get("instrument_token") or 0)
                insert_paper_trade(
                    paper_trade_id=pid, strategy_name=_sid(self),
                    trade_mode="PAPER", symbol=l.symbol, token=tok,
                    side=l.opt_type, entry_price=float(px),
                    candle_ts=_ts(), sl_price=0.0, tp_price=0.0, rr=0.0,
                    lots=l.qty // max(1, self._lot_size),
                    lot_size=self._lot_size, qty=l.qty,
                    trade_direction="SHORT" if l.is_short else "LONG",
                    group_id=None, trade_class=l.leg_id)
                self._paper_row_ids[l.leg_id] = pid
            except Exception as e:
                write_audit_log(f"[{_tg(self)}][PAPER][ROW_FAIL] {l.leg_id}: {e!r}")
        write_audit_log(f"[{_tg(self)}][ENTRY][PAPER] day OPEN")
        return True

    # ── BROKER_TRUTH_20261114 BEGIN ──
    def _ledger_view(self) -> Dict[str, int]:
        """LIVE legs held now ({symbol: signed qty}); over-reports on purpose
        (a leg stays listed until it is closed in our own state)."""
        core = self._core
        if core is None or self._paper:
            return {}
        out: Dict[str, int] = {}
        for leg in list(core.legs.values()):
            if leg.state != L_OPEN or not leg.symbol:
                continue
            q = int(leg.qty or 0)
            if q:
                out[leg.symbol] = out.get(leg.symbol, 0) + (-q if leg.is_short else q)
        # ── TSG_CRASH_20261224 ── (DEF-245) an entry order that may have filled counts as held
        # until it is looked up (during a normal entry the reservation says the same)
        leg = self._wip_leg()
        if leg is not None and leg.symbol and leg.symbol not in out:
            out[leg.symbol] = -int(leg.qty) if leg.is_short else int(leg.qty)
        return out

    def _og_plan(self, core, ladder, legs_cfg, lot_size, lots, meta, wing_fallback, live):
        """── OPEN_GUARD_20261217 ── LIVE: plan_entry() with every contract
        blocked for this strategy left out (the next strike), then all the
        planned contracts claimed at once. A contract another strategy
        claimed in the same instant is planned around (3 tries).
        (planned, None) · (None, None) = the day's own skip (plan_entry) ·
        (None, why) = no entry now. Paper: plan_entry() unchanged."""
        if not live:
            return core.plan_entry(ladder, legs_cfg, lot_size, lots, meta,
                                   wing_fallback=wing_fallback), None
        sid = _sid(self)
        lost = set()

        def skip(sym, action):
            return sym in lost or bool(_BT.open_block(sym, sid, action))
        why = None
        for _ in range(3):
            planned = core.plan_entry(ladder, legs_cfg, lot_size, lots, meta,
                                      wing_fallback=wing_fallback, skip=skip)
            if planned is None:
                return None, None
            why, sym = _BT.open_claim_legs(sid, [(l.symbol, l.action, int(l.qty)) for l in planned])
            if not why:
                return planned, None
            for l in planned:
                core.legs.pop(l.leg_id, None)
            if _BT.is_unknown(why):
                return None, why
            lost.add(sym)
            write_audit_log(f"[{_tg(self)}][OPEN_GUARD] {sym} taken in the same instant "
                            f"({why}) — planning around it")
        return None, f"contracts kept being taken in the same instant (last: {why})"

    # ── MARGIN_CHECK_20261224 BEGIN ── (TD-341) until now a shortfall showed at the third or
    # fourth leg: two wings bought, a short rejected, all of it sold again at a loss.
    def _margin_refused(self, planned: Optional[List[TsgLeg]], cfg: dict) -> bool:
        """LIVE entry only. True = the broker confirms the basket is not affordable."""
        if not planned or len(planned) < len(self._legs_cfg(cfg)):
            return False                       # the day's own skip, or a missing wing: reported below
        short = _MC.shortfall(self.executor, [{"symbol": l.symbol, "qty": int(l.qty), "transaction_type": l.action}
                                              for l in planned],
                              cfg, tag=f"[{_tg(self)}][ENTRY]", log=write_audit_log)
        if short is None:
            return False
        _BT.LEDGER.unclaim(_sid(self))         # not opened: free for the other strategies
        today = _now_ist().date().isoformat()
        if self._margin_alert_day != today:
            self._margin_alert_day = today
            self._alert("TSG_MARGIN_SHORT",
                        f"{_sid(self)} NOT entered: margin is short ({short}). No order was sent. It tries "
                        "again until the entry window ends; after that the day is skipped.",
                        severity="error", mode="live")
        return True
    # ── MARGIN_CHECK_20261224 END ──

    def _reserve_entry(self, planned: List[TsgLeg]) -> None:
        """Reserve the day's contracts before the first order so other
        strategies treat them as shared until our own state shows them."""
        try:
            _BT.LEDGER.reserve(_sid(self), {
                l.symbol: (-int(l.qty) if l.is_short else int(l.qty)) for l in planned})
        except Exception:
            pass
    # ── BROKER_TRUTH_20261114 END ──

    def _enter_live(self, planned: List[TsgLeg], entry_px: Dict) -> bool:
        """LD3: buys before sells; all-or-unwind (IC D6)."""
        if self.executor is None:
            self._alert("TSG_NO_EXECUTOR",
                        f"{_sid(self)} LIVE entry impossible — executor missing",
                        severity="error", mode="live")
            self._core.state = D_ABORTED
            return False
        # ── TSG_EXEC_CONTRACT_20260825 ── fail-closed preflight: verify the
        # attached executor (raw or router-wrapped) exposes every method this
        # entry path calls, BEFORE the first order. 2026-08-25 incident: the
        # missing method surfaced mid-basket (after L3 filled); it must abort
        # with ZERO orders placed instead.
        _required = ("place_buy", "place_sell_entry", "get_order_fill",
                     "cancel_order", "modify_order", "fresh_buy_entry_limit",
                     "fresh_sell_entry_limit", "place_market_sell",
                     "place_buy_exit")
        _missing = [m for m in _required
                    if not callable(getattr(self.executor, m, None))]
        if _missing:
            self._alert("TSG_EXEC_CONTRACT",
                        f"{_sid(self)} LIVE entry blocked — executor missing "
                        f"{', '.join(_missing)} (no orders placed)",
                        severity="error", mode="live")
            self._core.state = D_ABORTED
            return False
        order = ["L3", "L4", "L1", "L2"]
        for lid in order:
            leg = self._core.legs.get(lid)
            if leg is None:
                continue
            res = self._place_and_confirm(leg)
            if not res["ok"]:
                # ── TSG_ENTRY_REPEG ── D5: a cancel that lands AFTER a
                # partial fill leaves a live residual position that the
                # in-memory core never knew about. Flatten it FIRST, then
                # run the normal all-or-unwind of already-open legs —
                # otherwise the abort path unwinds the hedges and walks
                # away from a naked partial short.
                if res["filled_qty"] > 0:
                    self._flatten_entry_residual(leg, res["filled_qty"])
                # ── NO_ANSWER_20261228 ── (DEF-369) nobody knows whether this short was sold: its hedge waits (_hedge_held)
                held = self._core.hedge_of(lid) if leg.is_short and res.get("unknown") else None
                if held:
                    self._unsure_shorts.add(lid)
                unwound = list(self._core.leg_entry_dead(lid))
                for open_id in unwound:              # ── TSG_EXIT_CONFIRM_20261026 ──
                    self._pending_exits.setdefault(open_id, "UNWIND")
                self._entry_wip = None               # ── TSG_CRASH_20261224 ── this leg is settled
                self._drain_exits()
                self._persist()
                # ── FLEET_EOD_ALERT_FIX_20260908 ── say WHICH order died
                # and WHY (2026-09-08: an "Insufficient funds" rejection
                # surfaced on the phone as a bare "entry failed at L2").
                _why = res.get("reason") or "no broker reason"
                _part = (f" · partial {res['filled_qty']}/{leg.qty} flattened"
                         if res["filled_qty"] > 0 else "")
                _unw = ", ".join(i for i in unwound if i != held) or "nothing open"
                if held:                       # ── NO_ANSWER_20261228 ──
                    _unw += (f" · {held} {self._core.legs[held].symbol} kept: nobody can say yet whether {leg.symbol} was sold. The app sells it "
                             f"once {leg.symbol} is not open at the broker")
                orders_through()               # ── ENTRY_ON_TIME_20270101 ──
                self._alert("TSG_HEDGE_KEPT" if held else "TSG_ENTRY_UNWIND",
                            f"{_sid(self)} LIVE entry failed at {lid} "
                            f"({leg.action} {leg.symbol} x{leg.qty}) — {_why}"
                            f"{_part} · unwound: {_unw}",
                            severity="error", mode="live")
                self._start_post_abort_reconcile(*([held] if held else []))  # ── TSG_ENTRY_TEARDOWN_20260825 (E5)
                return False
            self._core.leg_filled(lid, res["avg"])
            self._book_live_row(leg)          # ── TSG_LIVE_BOOK ──
        write_audit_log(f"[{_tg(self)}][ENTRY][LIVE] day OPEN")
        return True

    # ── TSG_ENTRY_REPEG BEGIN ──────────────────────────────────────────
    # D1–D5 (2026-08-10 L1 incident: SELL 24650CE limit 75.00 vs falling
    # bid; single-shot order sat OPEN 22s, timeout-cancelled, whole day
    # aborted −₹26 on the hedge round-trip).
    #
    #   D1  re-peg loop: on an unfilled slice, MODIFY the working order
    #       (same order_id — no cancel/re-place orphan window) to a fresh
    #       touch-referenced price; cancel+abort only after the last slice.
    #       Old behaviour == entry_repeg_max = 0.
    #   D2  fresh prices come from executor.fresh_{sell,buy}_entry_limit
    #       (best bid / best ask, LTP fallback).
    #   D3  tiered buffer lives in the executor (_entry_limit_price).
    #   D4  [TSG][ENTRY_WAIT] heartbeat every poll — the incident log was
    #       silent for the entire 22s window.
    #   D5  post-cancel fill state (filled_qty / avg) is read back and
    #       returned so the abort path can flatten a partial residual.
    #
    # Config (TSG_V1 strategy config; defaults preserve the old ~20s
    # total envelope): entry_fill_timeout_s = seconds per slice (5),
    # entry_repeg_max = number of MODIFY attempts after the initial
    # placement (3). Worst case ≈ (1 + max) × timeout.
    def _place_and_confirm(self, leg: TsgLeg) -> dict:
        """Returns {"ok": bool, "avg": float|None, "filled_qty": int}."""
        fail = {"ok": False, "avg": None, "filled_qty": 0}
        oid = None
        try:
            tok = (self._token_by_sym.get(leg.symbol) or {}).get(
                "instrument_token")
            with _IG.order_tag(self._note_entry(leg)):   # ── TSG_CRASH_20261224 ── (DEF-245) on disk first
                if leg.is_short:
                    oid, limit_px, _ = self.executor.place_sell_entry(
                        symbol=leg.symbol, token=tok, qty=leg.qty)
                else:
                    # ── WING_FAST_FILL_20261111 ── ask + max(₹1, 20%) (was LTP + 1%)
                    oid, limit_px = place_wing(self.executor, leg.symbol, tok, leg.qty)
            res = self._confirm_entry_with_repeg(leg, oid, limit_px)
            if res["ok"]:
                leg.entry_order_id = oid
            return res
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][ENTRY][{leg.leg_id}][PLACE_FAIL] {e!r}")
            # ── TSG_ENTRY_TEARDOWN_20260825 ── if an order_id exists, a
            # working order may exist at the broker: cancel + read back
            # (adopting a raced fill) instead of walking away — the exact
            # walk-away that orphaned the 2026-08-25 L4 fill.
            if oid is not None:
                try:
                    res = self._cancel_and_readback(leg, oid, None)
                    if res["ok"]:
                        leg.entry_order_id = oid
                    return res
                except Exception as e2:
                    write_audit_log(
                        f"[{_tg(self)}][ENTRY][{leg.leg_id}][TEARDOWN_FAIL] {e2!r}")
            fail["reason"] = _reason_text("PLACE_FAIL", repr(e))   # ── FLEET_EOD_ALERT_FIX_20260908 ──
            fail["unknown"] = _NA.unknown(e)                       # ── NO_ANSWER_20261228 ── (DEF-369) it may be there all the same
            return fail

    def _confirm_entry_with_repeg(self, leg: TsgLeg, oid,
                                  limit_px) -> dict:
        cfg = self._cfg()
        _hb = [0.0]                  # ── ENTRY_FAST_CONFIRM_20261109 ── heartbeat at most once a second
        slice_s = max(2, int(cfg.get("entry_fill_timeout_s", 5) or 5))
        max_repegs = max(0, int(cfg.get("entry_repeg_max", 3) or 3))
        if not leg.is_short:
            # ── WING_FAST_FILL_20261111 ── wings re-price every 2 s off a fresh
            # ask (same ~20 s envelope: 2 s × 10); shorts unchanged.
            slice_s = max(1, int(cfg.get("wing_fill_timeout_s", 2) or 2))
            max_repegs = max(0, int(cfg.get("wing_repeg_max", 9) or 9))
        t0 = time.time()
        attempt = 0                     # 0 = initial placement
        # ── TSG_ENTRY_TEARDOWN_20260825 ── place_buy returns (oid, 0.0,
        # qty); the 0.0 seed made the heartbeat read "limit=0.0" and defeated
        # the price-unchanged check. Treat falsy as unknown.
        cur_limit = limit_px if limit_px else None
        try:
            while attempt <= max_repegs:
                slice_t0 = time.time()
                while time.time() - slice_t0 < slice_s:
                    st = {}
                    try:
                        st = self.executor.get_order_fill(oid) or {}
                    except Exception:
                        pass
                    status = (st.get("status") or "").upper()
                    filled = int(st.get("filled_qty") or 0)
                    if status in ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED") \
                            or time.time() - _hb[0] >= 1.0:          # ── ENTRY_FAST_CONFIRM_20261109 ──
                        _hb[0] = time.time()
                        write_audit_log(
                            f"[{_tg(self)}][ENTRY_WAIT] leg={leg.leg_id} order_id={oid} "
                            f"status={status or 'PENDING'} filled={filled}/{leg.qty} "
                            f"attempt={attempt}/{max_repegs} "
                            f"limit={cur_limit} elapsed={time.time() - t0:.0f}s")
                    if status == "COMPLETE":
                        avg = float(st.get("avg_price") or 0.0)
                        return {"ok": True,
                                "avg": avg if avg > 0 else cur_limit,
                                "filled_qty": filled or leg.qty}
                    if status in ("REJECTED", "CANCELLED", "LAPSED"):
                        # ── FLEET_EOD_ALERT_FIX_20260908 ── keep the
                        # broker's text (2026-09-08: "Insufficient funds …"
                        # never reached the alert).
                        reason = _reason_text(status, st.get("status_message"))
                        write_audit_log(
                            f"[{_tg(self)}][ENTRY][{leg.leg_id}] order {status} "
                            f"broker-side — no re-peg possible ({reason})")
                        return {"ok": False, "avg": None,
                                "filled_qty": filled, "reason": reason}
                    time.sleep(_ENTRY_POLL_S)                 # ── ENTRY_FAST_CONFIRM_20261109 ── was 1.0 s
                attempt += 1
                if attempt > max_repegs:
                    break
                # ── TSG_ENTRY_TEARDOWN_20260825 ── the quote/MODIFY step of
                # the re-peg is best-effort: ANY failure here (2026-08-25:
                # AttributeError through the un-forwarding router) degrades to
                # "keep the current limit and wait another slice". It must
                # never escape this loop — escaping is what skipped the
                # cancel below and orphaned the working L4 order.
                try:
                    fresh = (self.executor.fresh_sell_entry_limit(leg.symbol)
                             if leg.is_short
                             else (getattr(self.executor, "fresh_wing_buy_limit", None)   # ── WING_FAST_FILL_20261111 ──
                                   or self.executor.fresh_buy_entry_limit)(leg.symbol))
                    if fresh is None:
                        write_audit_log(
                            f"[{_tg(self)}][ENTRY_REPEG] leg={leg.leg_id} "
                            f"attempt={attempt}"
                            f" — no fresh quote, keeping limit {cur_limit}")
                        continue
                    new_limit, ref, src = fresh
                    if (not leg.is_short and cur_limit is not None
                            and new_limit < cur_limit):
                        new_limit = cur_limit        # ── WING_FAST_FILL_20261111 ── a wing bid never moves down
                    if (cur_limit is not None
                            and abs(new_limit - cur_limit) < 0.049):
                        write_audit_log(
                            f"[{_tg(self)}][ENTRY_REPEG] leg={leg.leg_id} "
                            f"attempt={attempt}"
                            f" — price unchanged ({new_limit} ~ {cur_limit}), "
                            f"waiting another slice")
                        continue
                    ok = self.executor.modify_order(oid, price=new_limit,
                                                    symbol=leg.symbol)
                    if ok is None:
                        write_audit_log(
                            f"[{_tg(self)}][ENTRY_REPEG] leg={leg.leg_id} "
                            f"attempt={attempt}"
                            f" — MODIFY failed, keeping limit {cur_limit}")
                        continue
                    write_audit_log(
                        f"[{_tg(self)}][ENTRY_REPEG] leg={leg.leg_id} "
                        f"attempt={attempt} "
                        f"order_id={oid} {cur_limit} -> {new_limit} "
                        f"(ref={ref} src={src})")
                    cur_limit = new_limit
                except Exception as e:
                    write_audit_log(
                        f"[{_tg(self)}][ENTRY_REPEG] leg={leg.leg_id} "
                        f"attempt={attempt}"
                        f" — re-peg step failed ({e!r}), keeping limit "
                        f"{cur_limit}")
                    continue
        except Exception as e:
            # ── TSG_ENTRY_TEARDOWN_20260825 ── belt-and-braces: NOTHING
            # that goes wrong while an entry order is working may skip the
            # cancel/readback below.
            write_audit_log(
                f"[{_tg(self)}][ENTRY][{leg.leg_id}][WAIT_LOOP_FAIL] {e!r} — "
                f"falling through to cancel/readback")
        # exhausted (or wait-loop failure) → cancel, then read back the
        # post-cancel fill state (D5) — shared with the PLACE_FAIL path.
        return self._cancel_and_readback(leg, oid, cur_limit)

    # ── TSG_ENTRY_TEARDOWN_20260825 BEGIN ── shared teardown for a working
    # entry order (re-peg exhaust, wait-loop failure, or post-placement
    # exception). Invariant: once an entry order_id exists, EVERY abort path
    # runs this — cancel first, then read back a terminal state, adopting a
    # cancel-raced COMPLETE fill instead of walking away from it.
    def _cancel_and_readback(self, leg: TsgLeg, oid, cur_limit) -> dict:
        try:
            self.executor.cancel_order(oid, symbol=leg.symbol)
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][ENTRY][{leg.leg_id}][CANCEL_FAIL] {e!r}")
        filled, avg, status = 0, 0.0, ""
        smsg = ""                        # ── FLEET_EOD_ALERT_FIX_20260908 ──
        cancel_t0 = time.time()
        while time.time() - cancel_t0 < 5:
            try:
                st = self.executor.get_order_fill(oid) or {}
                status = (st.get("status") or "").upper()
                filled = int(st.get("filled_qty") or 0)
                avg = float(st.get("avg_price") or 0.0)
                smsg = st.get("status_message") or smsg   # ── FLEET_EOD_ALERT_FIX_20260908 ──
                if status == "COMPLETE":
                    # cancel raced a full fill — the leg is actually ours
                    write_audit_log(
                        f"[{_tg(self)}][ENTRY][{leg.leg_id}] cancel raced a "
                        f"COMPLETE fill — accepting leg")
                    return {"ok": True,
                            "avg": avg if avg > 0 else cur_limit,
                            "filled_qty": filled or leg.qty}
                if status in ("CANCELLED", "REJECTED", "LAPSED"):
                    break
            except Exception:
                pass
            time.sleep(1.0)
        if status not in ("CANCELLED", "REJECTED", "LAPSED"):
            # 2026-08-25: the L4 order was still WORKING when the day closed
            # and filled 10s later, untracked. If no terminal state is
            # confirmed, say so LOUDLY instead of a silent filled=0.
            self._alert(
                "TSG_ENTRY_ORDER_UNRESOLVED",
                f"{_sid(self)}: entry order {oid} on {leg.leg_id} ({leg.symbol}) "
                f"NOT confirmed cancelled — it may still be working at the "
                f"broker. CHECK KITE ORDERS NOW",
                severity="error", mode="live")
        write_audit_log(
            f"[{_tg(self)}][ENTRY][{leg.leg_id}] entry timed out — cancelled "
            f"(filled={filled}/{leg.qty} avg={avg})")
        return {"ok": False,
                "avg": avg if filled > 0 else None,
                "filled_qty": filled,
                # ── FLEET_EOD_ALERT_FIX_20260908 ── REJECTED carries the
                # broker text; a timeout says so instead of nothing.
                "reason": (_reason_text(status, smsg) if status == "REJECTED"
                           else _reason_text(status or "UNRESOLVED",
                                             "unfilled after re-peg window"))}
    # ── TSG_ENTRY_TEARDOWN_20260825 END ──

    def _flatten_entry_residual(self, leg: TsgLeg, filled_qty: int) -> None:
        """D5: flatten the partially-filled residual of an aborted entry.
        NFO fills arrive in lot multiples, so filled_qty always satisfies
        the executor's lot-size validation."""
        t = None                               # ── NO_ANSWER_20261228 ──
        try:
            write_audit_log(
                f"[{_tg(self)}][ENTRY_PARTIAL] leg={leg.leg_id} {leg.symbol} "
                f"residual={filled_qty} — flattening before unwind")
            # ── TSG_CRASH_20261224 ── (DEF-245) noted like every other exit, so a restart
            # finds this order instead of sending a second one
            with _NA.last_try() as t, _IG.order_tag(_BT.exit_intent_note(       # ── NO_ANSWER_20261228 ── last_try: nobody tries it again
                    _sid(self), leg.leg_id, leg.symbol, "BUY" if leg.is_short else "SELL",
                    filled_qty, "UNWIND", now=self._clock(), run=self._run_id)):
                if leg.is_short:
                    oid = self.executor.place_buy_exit(
                        leg.symbol, filled_qty, "ENTRY_PARTIAL_UNWIND")
                else:
                    oid = self.executor.place_market_sell(leg.symbol,
                                                          filled_qty)
            # ── TSG_EXIT_CONFIRM_20261026 ── driven (re-peg, cancel, confirm)
            r = self._drive(oid, leg)
            avg = r.avg_price if (r.filled and r.avg_price > 0) else None
            if avg is None and r.outcome == "UNRESOLVED":
                self._alert(
                    "TSG_PARTIAL_STUCK",
                    f"{_sid(self)}: residual flatten order {oid} on {leg.leg_id} "
                    f"({leg.symbol}) could not be confirmed filled OR "
                    f"cancelled — CANCEL IT in Kite and CHECK POSITIONS NOW",
                    severity="error", mode="live")
            if avg is None:
                self._alert(
                    "TSG_PARTIAL_STUCK",
                    f"{_sid(self)}: partial entry residual on {leg.leg_id} "
                    f"({leg.symbol} qty={filled_qty}) could not be "
                    f"confirmed flat — CHECK KITE POSITIONS NOW",
                    severity="error", mode="live")
            else:
                write_audit_log(
                    f"[{_tg(self)}][ENTRY_PARTIAL] {leg.leg_id} residual flat "
                    f"@ {avg}")
        except Exception as e:
            if t is not None and t.gone:       # ── NO_ANSWER_20261228 ── closed by hand while the app waited for the answer
                write_audit_log(f"[{_tg(self)}][ENTRY_PARTIAL] {leg.leg_id} residual is gone at the broker")
                return
            self._alert(
                "TSG_PARTIAL_STUCK",
                f"{_sid(self)}: flatten of partial entry residual FAILED for "
                f"{leg.leg_id} ({leg.symbol} qty={filled_qty}): {e!r} — "
                f"CHECK KITE POSITIONS NOW",
                severity="error", mode="live")
    # ── TSG_ENTRY_REPEG END ────────────────────────────────────────────

    # ── TSG_ENTRY_TEARDOWN_20260825 (E5) ── post-abort reconciliation.
    def _start_post_abort_reconcile(self, held: Optional[str] = None) -> None:
        """After an entry abort/unwind, watch broker positions for today's
        TSG symbols in a READ-ONLY daemon thread (6 checks x 5s). The
        2026-08-25 orphan filled 10 SECONDS after the day closed — an
        immediate single check would have missed it. Alert-only, fail-closed:
        a background thread never places orders. Uses the STRICT positions
        read (None = could-not-read, never mistaken for flat)."""
        try:
            syms = {l.symbol for l in self._core.legs.values() if l.symbol
                    and l.leg_id != held}      # ── NO_ANSWER_20261228 ── the hedge that is kept on purpose is no leak
        except Exception:
            syms = set()
        if not syms or self.executor is None:
            return

        def _watch():
            for _ in range(6):
                time.sleep(5)
                try:
                    fn = getattr(self.executor,
                                 "get_open_positions_or_none", None)
                    pos = fn() if callable(fn) else None
                    if pos is None:
                        continue
                    # ── BROKER_TRUTH_20261114 ── a position another strategy
                    # legitimately holds on the same contract is not a leak
                    # (the alert says "CLOSE MANUALLY" — it must be right).
                    leaks = []
                    for p in pos:
                        s_ = p.get("tradingsymbol")
                        if s_ not in syms:
                            continue
                        others = _BT.LEDGER.others(s_, _sid(self))
                        if others is None:
                            continue
                        if int(p.get("quantity") or 0) != int(others):
                            leaks.append(p)
                    if leaks:
                        det = ", ".join(
                            f"{p.get('tradingsymbol')} "
                            f"qty={p.get('quantity')}" for p in leaks)
                        self._alert(
                            "TSG_ORPHAN_POSITION",
                            f"{_sid(self)}: broker shows OPEN position(s) after "
                            f"abort/unwind: {det} — UNTRACKED by the app, "
                            f"CLOSE MANUALLY IN KITE NOW",
                            severity="error", mode="live")
                        return
                except Exception:
                    pass

        threading.Thread(target=_watch, daemon=True,
                         name="tsg-post-abort-reconcile").start()

    # ── TSG_CRASH_20261224 BEGIN ── (DEF-245) the app dies during the entry ──────────────
    # WAS: the four legs went out one after another and the session file was written only
    # after the last one. Died in between → the restarted app knew no leg, could enter the
    # day a second time (the short doubled), and KILL called the empty memory "flat".
    # NOW: before each order the file holds the day's latch, all planned legs, every leg
    # booked so far and a NOTE of the one order about to go out, with the tag it will carry.
    # The restarted app looks that order up at the broker (_recover_entry, once a minute
    # and first thing in KILL): all legs there → the day goes on; anything less → what a leg
    # failing in a normal entry does: close the open legs, no entry today, page the owner.
    # Broker unreadable → the known legs stay under the day's stop loss, page, ask again.
    def _note_entry(self, leg: TsgLeg) -> Optional[str]:
        """Write down that the order for `leg` is about to go out; returns the tag to send
        it under. An order that cannot be written down is not sent."""
        tag = _IG.new_order_tag()
        self._entry_wip = dict(self._entry_wip or {"kind": "ENTRY"},
                               leg=leg.leg_id, tag=tag, ts=self._clock())
        for wait in (0.05, 0.1, 0.2, 0.4, 0.8, 0):   # a virus scanner can hold the file for a moment
            if self._persist() is not False:
                return tag
            time.sleep(wait)
        raise RuntimeError("the entry could not be written to disk, so the order was not sent")

    def _wip_leg(self) -> Optional[TsgLeg]:
        """The LIVE leg whose entry order is noted and not settled yet."""
        w, core = self._entry_wip, self._core
        if not w or core is None or self._paper:
            return None
        leg = core.legs.get(str(w.get("leg") or ""))
        return leg if leg is not None and leg.state == L_PENDING else None

    def unfinished(self) -> bool:
        """Work that on_minute() must go on with although no day is open: an entry a restart
        interrupted, or a LIVE exit that is not confirmed yet."""
        with self._lock:
            return self._core is not None and (
                bool(self._entry_wip) or (bool(self._pending_exits) and not self._paper))

    def _recover_entry(self) -> None:
        """Settle the noted entry, if there is one. Never raises."""
        if not self._entry_wip or self._core is None:
            return
        try:
            if self._paper:
                self._recover_paper(self._entry_wip)
            else:
                self._recover_live(self._entry_wip)
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][ENTRY_RECOVER_FAIL] {e!r}")

    def _recover_live(self, w: dict) -> None:
        core, leg = self._core, self._wip_leg()
        if leg is None:                        # settled before the app stopped
            if w.get("leg") and core.state == D_ENTERING:
                return self._end_entry(w, "")
            self._entry_wip = None
            self._persist()
            return
        res, why = self._look_up_entry(leg, w)
        if res is None:
            if core.state == D_ENTERING and core.open_ids():
                core.state = D_PARTIAL         # the day's stop loss and the EOD exit watch the known legs
                self._persist()
            if why and self._clock() - self._wip_alerted_at >= _EXIT_REALERT_S:
                self._wip_alerted_at = self._clock()
                known = ", ".join(core.legs[i].symbol for i in core.open_ids())
                self._alert("TSG_ENTRY_UNKNOWN",
                            f"{_sid(self)}: the app restarted while an order was on its way, and {why}. "
                            f"It is not known whether {leg.action} {leg.symbol} x{leg.qty} went through. "
                            + (f"Known open legs, watched with the day's stop loss: {known}. " if known else
                               "No other leg is known to be open. ")
                            + "No new entry today. The app checks again every minute; please look at "
                              "the orders and positions in Kite.", severity="error", mode="live")
            return
        write_audit_log(f"[{_tg(self)}][ENTRY_RECOVER] {leg.leg_id} {leg.symbol}: {res}")
        self._settle_entry(w, leg, res)

    def _look_up_entry(self, leg: TsgLeg, w: dict):
        """What became of the noted order: ({"filled", "avg", "oid", "what"}, "") or
        (None, why) = cannot tell yet (why "" = too early to say). A working order is
        cancelled first, as a normal entry does when a leg does not fill."""
        try:
            # positions first: the order book reads empty, not failed, before the login
            pos = _BT.read_positions(self.executor) if self.executor is not None else None
            if pos is None:
                return None, "the broker cannot be read"
            # ── ANGEL_STRICT_20261229 ── (TD-414) Angel One's orders carry no tag: "not found" would say the order never
            # went, while it may still be working there.
            if _BT.is_angel(self.executor):
                return None, "Angel One's order book cannot be searched for that order"
            o, readable = _BT.find_tagged(self.executor, w.get("tag"))
            if not readable:
                return None, "the broker's order book cannot be read"
            if o is None:
                if self._clock() - float(w.get("ts") or 0) < 60:       # the order book can lag
                    return None, ""
                others = _BT.LEDGER.others(leg.symbol, _sid(self))
                extra = int(pos.get(leg.symbol, 0)) - int(others or 0) - sum(
                    -l.qty if l.is_short else l.qty for l in self._core.legs.values()
                    if l.state == L_OPEN and l.symbol == leg.symbol)
                if others is None or extra * (-1 if leg.is_short else 1) > 0:
                    return None, f"the broker shows {leg.symbol} {extra:+d} without an order of that entry"
                return {"filled": 0, "avg": 0.0, "oid": None, "what": "never reached the broker"}, ""
            oid, done = str(o.get("order_id")), ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED")
            _BT.claim_orders([oid])
            st = self.executor.get_order_fill(oid) or {}
            if (st.get("status") or "").upper() not in done:
                try:
                    self.executor.cancel_order(oid, symbol=leg.symbol)
                except Exception as e:
                    write_audit_log(f"[{_tg(self)}][ENTRY_RECOVER][CANCEL_FAIL] {oid}: {e!r}")
                for _ in range(10):
                    st = self.executor.get_order_fill(oid) or {}
                    if (st.get("status") or "").upper() in done:
                        break
                    self._sleep(0.5)
            status = (st.get("status") or "").upper()
            if status not in done:
                return None, f"its order {oid} is still working and could not be cancelled"
            filled = min(int(leg.qty), int(st.get("filled_qty") or 0) or
                         (int(leg.qty) if status == "COMPLETE" else 0))
            avg = float(st.get("avg_price") or o.get("average_price") or o.get("price")
                        or (w.get("px") or {}).get(leg.leg_id) or 0.0)
            return {"filled": filled, "avg": avg, "oid": oid, "what":
                    "filled" if filled >= int(leg.qty) else f"filled {filled} of {leg.qty}" if filled
                    else "did not fill (" + _reason_text(status, st.get("status_message")) + ")"}, ""
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][ENTRY_RECOVER][READ_FAIL] {e!r}")
            return None, "the broker cannot be read"

    def _settle_entry(self, w: dict, leg: TsgLeg, res: dict) -> None:
        """The noted order's outcome is known: book it, then finish or undo the entry."""
        full = res["filled"] >= int(leg.qty)
        if res["filled"] > 0:
            leg.qty = int(res["filled"])
            self._core.leg_filled(leg.leg_id, res["avg"])
            if full:
                self._book_recovered(leg)
        else:
            self._core.leg_entry_dead(leg.leg_id)
        self._end_entry(w, f"{leg.action} {leg.symbol}: {res['what']}. ", part=not full)

    def _book_recovered(self, leg: TsgLeg) -> None:
        """The leg's trade row: the one written just before the app stopped, else a new one."""
        for r in self._unknown_rows(noted=True) or []:
            if r["trade_class"] == leg.leg_id and r["symbol"] == leg.symbol:
                self._live_row_ids[leg.leg_id] = r["trade_id"]
                return
        self._book_live_row(leg)

    def _end_entry(self, w: dict, what: str, part: bool = False) -> None:
        core = self._core
        if not part and not self._pending_exits and all(l.state == L_OPEN for l in core.legs.values()):
            self._finish_entry(w)
        else:
            self._undo_entry(what)

    def _finish_entry(self, w: dict) -> None:
        """Every planned leg is open: the rest of a normal entry (IV anchors, save, tell)."""
        core = self._core
        core.state = D_OPEN
        self._anchor_entry_ivs(w.get("ltp") or {})
        self._entry_wip = None
        self._persist()
        msg = (f"{_sid(self)}: the app restarted in the middle of today's entry. All "
               f"{len(core.legs)} legs are open, so the day goes on as normal.")
        if self._paper:
            self._notify(msg)
        else:
            self._alert("TSG_ENTRY_RECOVERED", msg, severity="warning", mode="live")
        self._lot_size = int(self._cfg().get("lot_size", 65) or 65)
        self._notify_group_entry(max(l.qty for l in core.legs.values()) // max(1, self._lot_size),
                                 self._expiry_iso == self._entry_date)

    def _undo_entry(self, what: str) -> None:
        """Not every leg is there: the same as a leg failing in a normal entry."""
        core = self._core
        for l in list(core.legs.values()):
            if l.state == L_PENDING:
                core.leg_entry_dead(l.leg_id)
        core.state = D_ABORTED
        found = core.open_ids()
        for i in found:
            self._pending_exits.setdefault(i, "UNWIND")
        self._entry_wip = None
        self._persist()
        self._drain_exits()
        left = [core.legs[i].symbol for i in core.open_ids()]
        self._alert("TSG_ENTRY_UNWIND",
                    f"{_sid(self)}: the app restarted in the middle of today's entry. {what}"
                    + ("Found open and closed again: " + ", ".join(
                        core.legs[i].symbol for i in found if core.legs[i].symbol not in left) + ". "
                       if len(found) > len(left) else "" if found else "No leg was open. ")
                    + (f"NOT closed yet: {', '.join(left)}. The app tries again every minute. " if left else "")
                    + "No new entry today.", severity="error", mode="live")
        self._start_post_abort_reconcile()

    def _recover_paper(self, w: dict) -> None:
        """PAPER: every leg fills at its planned price, so the entry is simply finished;
        rows written before the app stopped are kept, not written twice."""
        from app.db.paper_trades_repo import get_all_open_paper_trades
        midnight, core = self._midnight(), self._core
        have = {r["trade_class"]: r["paper_trade_id"] for r in get_all_open_paper_trades(_sid(self))
                if int(r.get("entry_time") or 0) >= midnight
                and r.get("trade_class") in core.legs and core.legs[r["trade_class"]].symbol == r["symbol"]}
        self._enter_paper([l for l in core.legs.values() if l.state == L_PENDING], w.get("px") or {}, have)
        self._finish_entry(w)

    # ── what may be open although our own memory does not show it ──
    @staticmethod
    def _midnight() -> int:
        return int(_now_ist().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())

    def _unknown_rows(self, noted: bool = False) -> Optional[List[dict]]:
        """Today's open LIVE trade rows of this strategy that no leg of ours belongs to
        (the noted order's own row only with noted=True). None = cannot be read."""
        cols = ("trade_id", "trade_class", "symbol", "qty", "trade_direction", "entry_price")
        try:
            from app.db.sqlite import get_conn
            rows = [dict(zip(cols, r)) for r in get_conn().execute(
                f"SELECT {', '.join(cols)} FROM trades WHERE strategy_id = ? "
                "AND exit_time IS NULL AND entry_time >= ? ORDER BY entry_time",
                (_sid(self), self._midnight())).fetchall()]
        except Exception as e:
            if "no such table" in str(e):
                return []
            write_audit_log(f"[{_tg(self)}][ROWS_UNREADABLE] {e!r}")
            return None
        known, wip = set(self._live_row_ids.values()), self._wip_leg()
        return [r for r in rows if r["trade_id"] not in known
                and (noted or wip is None or r["trade_class"] != wip.leg_id)]

    def _check_after_restart(self) -> None:
        """At start-up: open LIVE rows of today that nothing manages used to be passed over
        in silence, and the day could be entered on top of them. Now: page, and no entry."""
        try:
            rows = self._unknown_rows()
            if rows:
                self._entry_date = _now_ist().date().isoformat()
                self._alert("TSG_UNKNOWN_ROWS",
                            f"{_sid(self)}: the trade book shows {len(rows)} open LIVE leg(s) of today that the "
                            f"app does not know after the restart: "
                            + ", ".join(f"{r['trade_direction']} {r['symbol']} x{r['qty']}" for r in rows)
                            + ". Nothing is watching them. Check the positions in Kite; KILL closes the ones "
                              "that are still there. No new entry today.", severity="error", mode="live")
            if self._wip_leg() is not None and not _BT.session_open():
                self._alert("TSG_ENTRY_UNKNOWN",
                            f"{_sid(self)}: the app restarted in the middle of today's entry and the market is "
                            "closed now. Check the positions in Kite.", severity="error", mode="live")
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][RESTART_CHECK_FAIL] {e!r}")

    def open_exposure(self):
        """(how many, [what]) may still be open for this strategy: our own open legs, an entry
        order not looked up yet, open LIVE rows no leg belongs to and — when none of that
        shows anything — the day's contracts at the broker beyond what other strategies
        hold. -1 = cannot tell. Reads only and takes no lock: KILL asks while exits run."""
        core, wip = self._core, self._wip_leg()
        legs = list(core.legs.values()) if core is not None else []
        out = [f"{l.leg_id} {l.symbol} is still open" for l in legs if l.state == L_OPEN]
        if wip is not None:
            out.append(f"{wip.leg_id} {wip.symbol}: its entry order was on its way when the app "
                       f"restarted and is not checked yet")
        rows = self._unknown_rows()
        if rows is None and not out:
            return -1, ["the trade book cannot be read"]
        out += [f"{r['symbol']} x{r['qty']} is open in the trade book but unknown to the app — "
                f"check it in Kite" for r in rows or []]
        if out or core is None or self._paper or self.executor is None:
            return len(out), out
        pos = _BT.read_positions(self.executor)
        if pos is None:
            # every leg closed on a confirmed fill: flat, as before. A leg given up as "not filled" has no
            # such proof, so only a readable broker can say it is flat (Angel has no strict read: as before).
            dead = sorted({l.symbol for l in legs if l.state == L_DEAD})
            if dead and _BT._strict_capable(self.executor, "get_open_positions_or_none"):
                return -1, [f"the broker cannot be read, so it is not known whether {', '.join(dead)} is open — "
                            f"check it in Kite"]
            return 0, []
        for sym, side in sorted({(l.symbol, -1 if l.is_short else 1) for l in legs
                                 if l.state in (L_CLOSED, L_DEAD)}):
            others = _BT.LEDGER.others(sym, _sid(self))
            own = None if others is None else int(pos.get(sym, 0)) - int(others)
            if own and own * side > 0:         # on the other side it cannot be this strategy's leg
                out.append(f"{sym} {own:+d} is still at the broker although the app has it closed — "
                           f"check it in Kite")
        return len(out), out

    def _adopt_unknown_rows(self) -> List[str]:
        """KILL: take over open rows no leg belongs to, so they are closed like any leg — only
        when the contract is this strategy's alone, or its quantity is at the broker on top
        of what the others hold. Anything else is left alone and named."""
        rows, pos = self._unknown_rows(), None
        if rows and self.executor is not None and not (self._core is not None and self._paper):
            pos = _BT.read_positions(self.executor)
        if pos is None:
            return []
        ids = []
        for r in rows:
            sym, short, qty = r["symbol"], r["trade_direction"] == "SHORT", int(r["qty"] or 0)
            others = _BT.LEDGER.others(sym, _sid(self))
            if others is None:
                continue
            own = (int(pos.get(sym, 0)) - int(others)) * (-1 if short else 1)
            if _BT.LEDGER.shared(sym, _sid(self)) and own < qty:
                continue
            if self._core is None:
                self._core, self._paper = self.CORE_CLS(entry_date=self._entry_date or ""), False
                self._core.state = D_ABORTED
            lid = str(r["trade_class"] or sym)
            while lid in self._core.legs:
                lid += "+"
            leg = TsgLeg(leg_id=lid, action="SELL" if short else "BUY", opt_type=sym[-2:], symbol=sym,
                         qty=qty, state=L_OPEN, entry_price=float(r["entry_price"] or 0))
            self._core.legs.update(self.CORE_CLS.from_state({"legs": {lid: leg.to_state()}}).legs)
            self._live_row_ids[lid] = r["trade_id"]
            ids.append(lid)
        return ids
    # ── TSG_CRASH_20261224 END ──────────────────────────────────────────

    def _confirm_fill(self, oid, timeout_s: int = 20) -> Optional[float]:   # ── ENTRY_FAST_CONFIRM_20261109 ── polls every _ENTRY_POLL_S
        """Synchronous fill confirm — the PST_FILL_TIMEOUT lesson: poll the
        order, never assume."""
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            try:
                st = self.executor.get_order_fill(oid) or {}
                status = (st.get("status") or "").upper()
                if status == "COMPLETE":
                    avg = st.get("average_price") or st.get("avg_price")
                    return float(avg) if avg else None
                if status in ("REJECTED", "CANCELLED"):
                    return None
            except Exception:
                pass
            time.sleep(_ENTRY_POLL_S)
        return None

    # ── entry IV anchoring (IV11 via IV10 preference) ───────────────────
    def _expiry_ts(self) -> int:
        try:
            y, m, d = (int(x) for x in self._expiry_iso.split("-"))
            dt = datetime(y, m, d, 15, 30, tzinfo=IST)
            return int(dt.timestamp())
        except Exception:
            return _ts() + 24 * 3600

    def _parity_spot(self, px: Dict[str, float]) -> Optional[float]:
        """S ≈ C − P + K averaged over the shorts' strikes (short-tau
        approximation; divergence-ledger item)."""
        vals = []
        for lid in ("L1", "L2"):
            leg = (self._core.legs or {}).get(lid)
            if leg is None:
                continue
            k = leg.strike
            ce = pe = None
            for sym, m in self._token_by_sym.items():
                if float(m.get("strike") or 0) == k:
                    if m.get("instrument_type") == "CE":
                        ce = px.get(sym)
                    elif m.get("instrument_type") == "PE":
                        pe = px.get(sym)
            if ce and pe:
                vals.append(ce - pe + k)
        return (sum(vals) / len(vals)) if vals else None

    def _sibling_symbol(self, leg: TsgLeg) -> Optional[str]:
        want = "PE" if leg.opt_type == "CE" else "CE"
        for sym, m in self._token_by_sym.items():
            if (float(m.get("strike") or 0) == leg.strike
                    and m.get("instrument_type") == want):
                return sym
        return None

    def _solve_strike_iv(self, leg: TsgLeg, own_px: Optional[float],
                         opp_px: Optional[float], spot: Optional[float]
                         ) -> Optional[float]:
        if not spot or spot <= 0:
            return None
        tau = SW.tau_years(_ts(), self._expiry_ts())
        is_call = leg.opt_type == "CE"
        own = (own_px, is_call) if own_px else None
        opp = (opp_px, not is_call) if opp_px else None
        own_otm = (leg.strike > spot) if is_call else (leg.strike < spot)
        order = ([own, opp] if own_otm or opp is None else [opp, own])
        for cand in order:
            if cand is None:
                continue
            iv = SW.implied_vol(cand[0], cand[1], spot, leg.strike, tau)
            if iv is not None:
                return iv
        return None

    def _anchor_entry_ivs(self, ltp: Dict[str, float]) -> None:
        spot = self._parity_spot(ltp)
        for lid in ("L1", "L2"):
            leg = self._core.legs.get(lid)
            if leg is None:
                continue
            sib = self._sibling_symbol(leg)
            self._sibling[lid] = sib or ""
            # ── ENTRY_ON_TIME_20270101 ── (TD-298) the short's own price of the same second as the index and the other option, as the
            # backtest and the IV floor above solve it. WAS its fill: on LIVE that came seconds later, and now up to ten (the orders
            # wait for a condor). Ten points of NIFTY in between moved the day's IV stop by 0.4 points of its 4.5.
            iv = self._solve_strike_iv(
                leg, ltp.get(leg.symbol) or leg.entry_price, ltp.get(sib) if sib else None, spot)
            self._core.set_entry_iv(lid, iv)
            if iv is None and leg.is_short:
                write_audit_log(f"[{_tg(self)}][IV] entry IV unsolvable for {lid} — "
                                f"unmonitored today (parity: "
                                f"iv_entry_solve_fail)")

    # ── PER-MINUTE EVALUATION (LD2/LD4) ─────────────────────────────────
    def on_minute(self, now: datetime) -> None:
        with self._lock:
            self._recover_entry()              # ── TSG_CRASH_20261224 ── (DEF-245)
            # ── TSG_EXIT_CONFIRM_20261026 ── unconfirmed exits are re-driven
            # every minute, in ANY state. Before this, begin_close() set
            # D_CLOSING and the early return below meant a stuck leg was
            # never retried until the EOD backstop (which then placed a
            # SECOND order beside the first, still-working one).
            if self._pending_exits and self._core is not None:
                self._drain_exits()
            if self._core is None or self._core.state not in (D_OPEN,
                                                              D_PARTIAL):
                return
            syms = [self._core.legs[i].symbol for i in self._core.open_ids()]
            syms += [s for s in self._sibling.values() if s]
            px = self._quotes(list(dict.fromkeys(syms)))
            if not px:
                beat(self.STRATEGY_ID, prices_ok=False)   # ── STILL_WORKING_20261224 ──
                return
            marks = {i: px.get(self._core.legs[i].symbol)
                     for i in self._core.open_ids()}
            beat(self.STRATEGY_ID, prices_ok=all(marks.values()))   # ── STILL_WORKING_20261224 ──
            spot = self._parity_spot(px)
            ivs: Dict[str, Optional[float]] = {}
            for lid in ("L1", "L2"):
                leg = self._core.legs.get(lid)
                if leg is None or leg.state != L_OPEN or not leg.is_short:
                    continue
                ivs[lid] = self._solve_strike_iv(
                    leg, marks.get(lid),
                    px.get(self._sibling.get(lid) or ""), spot)
                if ivs[lid] is not None:
                    leg.last_iv = ivs[lid]
            decision = self._core.evaluate_minute(marks, ivs)
            self._persist()
            if decision is None:
                return
            reason, ids = decision
            self._execute_exits(ids, reason)

    def refresh_display(self) -> None:
        """~4 s refresh from the engine: update leg.last_mark + leg.last_iv
        for the panel. Decisions remain the property of on_minute at 1m
        closes (LD2 backtest parity) with ONE exception —
        ── TSG_HARD_STOP_20260911 ── the intra-minute HARD STOP
        (day MTM ≤ −mtm_sl × mtm_sl_hard_mult) is evaluated here and exits
        immediately, because a minute is long enough for a spike to run a
        ₹3,500 SL to −4,228 (2026-09-11). Target / trail / IV stay
        minute-close. Side benefit: the D11 carry-forward fallback inside
        evaluate_minute falls back to a seconds-old price."""
        with self._lock:
            if self._core is None or self._core.state not in (D_OPEN,
                                                              D_PARTIAL):
                return
            syms = [self._core.legs[i].symbol for i in self._core.open_ids()]
            syms += [s for s in self._sibling.values() if s]
            px = self._quotes(list(dict.fromkeys(syms)))
            if not px:
                return
            spot = self._parity_spot(px)
            for i in self._core.open_ids():
                leg = self._core.legs[i]
                mk = px.get(leg.symbol)
                if mk is not None:
                    leg.last_mark = mk
                if leg.is_short and leg.iv_threshold is not None:
                    iv = self._solve_strike_iv(
                        leg, mk, px.get(self._sibling.get(i) or ""), spot)
                    if iv is not None:
                        leg.last_iv = iv
            # ── TSG_HARD_STOP_20260911 ── runaway-loss guard on the refresh
            try:
                dec = self._core.evaluate_hard_stop(
                    {i: self._core.legs[i].last_mark
                     for i in self._core.open_ids()})
            except Exception as e:
                write_audit_log(f"[{_tg(self)}][HARD_STOP][EVAL_FAIL] {e!r}")
                dec = None
            if dec is not None:
                reason, ids = dec
                _mtm = self._core.day_mtm({i: self._core.legs[i].last_mark
                                           for i in ids})
                write_audit_log(
                    f"[{_tg(self)}][HARD_STOP] day MTM {_mtm:,.0f} ≤ "
                    f"-{self._core.hard_stop_level():,.0f} "
                    f"(SL {self._core.mtm_sl:,.0f} × "
                    f"{max(1.0, self._core.mtm_sl_hard_mult):.2f}) — "
                    f"intra-minute exit of {ids}")
                self._execute_exits(ids, reason)
                self._persist()

    def _quotes(self, symbols: List[str]) -> Dict[str, float]:
        try:
            if self._quote_fn is None or not symbols:
                return {}
            out = {s: float(v) for s, v in
                   (self._quote_fn(symbols) or {}).items() if v}
            if out and hasattr(self, "_px_seen"):     # ── OUTAGE_CATCHUP_20261224 ── when each price was seen
                self._px_seen.update(dict.fromkeys(out, self._clock()))
            return out
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][QUOTES_FAIL] {e!r}")
            return {}

    # ── EXIT EXECUTION ──────────────────────────────────────────────────
    def _execute_exits(self, ids: List[str], reason: str) -> None:
        self._core.begin_close() if reason in ("MTM_SL", "MTM_TARGET",
                                               "EOD", "KILL", "MANUAL") \
            else None
        # ── GROUP_EXIT ── remember what this batch was ASKED to close; a
        # live _market_close can leave a leg OPEN (unconfirmed fill retries
        # next tick), so the message is built from what ACTUALLY closed.
        asked = [lid for lid in ids
                 if (self._core.legs.get(lid) is not None
                     and self._core.legs[lid].state == L_OPEN)]
        old = self._refresh_old_marks(asked) if self._paper else []   # ── OUTAGE_CATCHUP_20261224 ──
        for n, lid in enumerate(ids):
            leg = self._core.legs[lid]
            r = reason
            if reason == "IV_SL" and not leg.is_short:
                r = "IV_SL_HEDGE"
            if self._paper:
                px = leg.last_mark if leg.last_mark else leg.entry_price
                self._book_exit(leg, px, r)
                if lid in old and self._paper_row_ids.get(lid):   # ── OUTAGE_CATCHUP_20261224 ──
                    PPR.queue(_sid(self), self._paper_row_ids[lid], lid, float(px), int(leg.exit_ts or _ts()))
            elif leg.state == L_OPEN:
                self._pending_exits.setdefault(lid, r)   # ── TSG_EXIT_CONFIRM_20261026 ──
        if not self._paper:
            self._drain_exits()
        self._persist()
        self._notify_group_exit(asked, reason)

    # ── OUTAGE_CATCHUP_20261224 BEGIN ── (DEF-262)
    # 2026-12-24: the internet was gone from 14:59, and the PAPER day was closed
    # at 15:15 / 15:29 with the 14:59 prices, silently and for good.
    def _refresh_old_marks(self, ids: List[str]) -> List[str]:
        """The legs whose last price is over a minute old even after one more
        try. They are closed at that price, said so, and put right later."""
        legs = {i: self._core.legs[i] for i in ids}

        def old():
            now = self._clock()
            return [i for i, l in legs.items() if now - self._px_seen.get(l.symbol, 0) > PPR.OLD_S]
        late = old()
        if late:
            px = self._quotes([legs[i].symbol for i in late])
            for i in late:
                if px.get(legs[i].symbol):
                    legs[i].last_mark = px[legs[i].symbol]
            late = old()
        if late:
            self._alert("TSG_OLD_PRICE", f"{_sid(self)}: no fresh prices, so {len(late)} PAPER leg(s) are closed "
                        "at the last price seen. The app corrects them from the broker's 1-minute candles when "
                        "the connection is back.", severity="warning", mode="paper")
        return late

    def repair_paper_closes(self, kite) -> int:
        """Engine loop, about once a minute while something is queued."""
        done = PPR.run(_sid(self), kite)
        with self._lock:
            for d in done:                        # the panel's own copy of the day
                l = self._core.legs.get(d["leg_id"]) if self._core else None
                if l is not None and l.state == L_CLOSED and l.exit_ts == d["exit_ts"] and l.exit_price == d["old"]:
                    before = l.pnl() or 0.0
                    l.exit_price = d["new"]
                    self._core.realized += (l.pnl() or 0.0) - before
            if done:
                self._persist()
        if done:
            self._notify(f"{_sid(self)} PAPER close corrected after the outage: "
                         + ", ".join(f"{d['symbol']} {d['old']:g} → {d['new']:g}" for d in done)
                         + f" (net {sum(d['net_change'] for d in done):+,.0f})")
        return len(done)
    # ── OUTAGE_CATCHUP_20261224 END ───────────────────────────────────

    def _book_exit(self, leg: TsgLeg, px: float, reason: str,
                   exit_order_id: Optional[str] = None) -> None:
        self._core.leg_exited(leg.leg_id, px, reason, ts=_ts())
        if not self._paper:
            _BT.exit_intent_done(_sid(self), leg.leg_id)   # ── EXIT_INTENT_20261115 ──
        try:
            pid = self._paper_row_ids.get(leg.leg_id)
            if self._paper and pid is not None:
                close_paper_trade(
                    paper_trade_id=pid, exit_price=float(px),
                    exit_reason=reason,
                    trade_direction="SHORT" if leg.is_short else "LONG")
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][PAPER][CLOSE_FAIL] {leg.leg_id}: {e!r}")
        # ── TSG_LIVE_BOOK ── close the trades row so the day's realized P&L
        # survives the session file, which is deleted on the next day's boot.
        try:
            tid = self._live_row_ids.get(leg.leg_id)
            if not self._paper and tid is not None:
                close_trade(trade_id=tid, exit_price=float(px),
                            exit_order_id=exit_order_id, exit_reason=reason)
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][LIVE][CLOSE_FAIL] {leg.leg_id}: {e!r}")
        pnl = leg.pnl()
        self._notify(f"{_sid(self)} EXIT {leg.leg_id} {leg.symbol} {reason} "
                     f"@ {px} (pnl {pnl:+.0f})" if pnl is not None else
                     f"{_sid(self)} EXIT {leg.leg_id} {reason} @ {px}")
        if self._core.state == D_CLOSED:
            self._notify(f"{_sid(self)} DAY CLOSED — realized "
                         f"{self._core.realized:+.0f}")

    # ── TSG_EXIT_CONFIRM_20261026 BEGIN ─────────────────────────────────
    # LIVE exits drain a queue (self._pending_exits) in a safe order:
    #   * SHORTS first;
    #   * a HEDGE is held while the short it protects (core.hedge_of) is
    #     still OPEN — selling it would leave a naked short, and the broker
    #     rejects it on margin anyway (TMA_V2 2026-10-26 09:29:48);
    #   * every order is DRIVEN: re-pegged toward the touch, cancelled at the
    #     deadline, outcome confirmed. A leg is booked ONLY on a confirmed
    #     fill (or when the broker shows it flat). An order whose cancel could
    #     not be confirmed is remembered and driven again before any new
    #     order for that leg — never two exits working for one leg.
    # Before: one 20s confirm; on timeout the order was left WORKING, the
    # hedge was sold anyway, and the next attempt placed a SECOND buy-back.
    def _drive(self, oid, leg: TsgLeg):
        return drive_exit_order(self.executor, str(oid), symbol=leg.symbol,
                                side=("BUY" if leg.is_short else "SELL"),
                                chase_s=_EXIT_CHASE_S,
                                repeg_every_s=_EXIT_REPEG_EVERY_S,
                                log=write_audit_log, sleep=self._sleep,
                                clock=self._clock)

    def _observed_qty(self, symbol: str) -> Optional[int]:
        """── BROKER_TRUTH_20261114 ── broker net qty that is certainly OURS;
        None when unreadable OR another strategy holds the same contract."""
        return _BT.own_net_qty(self.executor, symbol, _sid(self),
                               log=write_audit_log)

    def _flat_proven(self, leg: TsgLeg) -> bool:
        """── FLAT_NEEDS_PROOF_20261115 ── see broker_truth.flat_proven."""
        return _BT.flat_proven(self.executor, leg.symbol, _sid(self), leg.is_short,
                               clock=self._clock, log=write_audit_log)

    # ── SAME_STRIKE_20270101 BEGIN ── (DEF-439)
    def _count_by_hand(self, leg: TsgLeg, fills: list) -> Optional[int]:
        """Another strategy holds the contract too: what the user has closed of this leg in Kite is put to its fills (with the order ids, so
        that a retry or a restart does not count it again). → how many may be sent now, None = no limit known."""
        n, px, ids, room = closed_by_hand(
            _sid(self), self.executor, leg.symbol, leg.is_short, leg.qty - sum(f[0] for f in fills), leg.qty, entry_ts=self._midnight(),
            entry_order_id=leg.entry_order_id, own_ids=[i for f in fills if len(f) > 2 for i in f[2]], sleep=self._sleep)
        if n:
            fills.append((n, px, ids))
            self._persist()
        return room
    # ── SAME_STRIKE_20270101 END ──

    def _last_fill(self, symbol: str, txn: str) -> Optional[float]:
        try:
            for o in reversed(self.executor.get_orders() or []):
                if (o.get("tradingsymbol") == symbol
                        and o.get("transaction_type") == txn
                        and (o.get("status") or "").upper() == "COMPLETE"
                        and float(o.get("average_price") or 0) > 0):
                    return float(o["average_price"])
        except Exception:
            pass
        return None

    def _hedge_held(self, leg: TsgLeg) -> bool:
        if leg.is_short:
            return False
        for sid in list(self._unsure_shorts):  # ── NO_ANSWER_20261228 ── (DEF-369) its order had no answer: it may be there, or still come
            s = self._core.legs.get(sid)
            if s is not None and self._core.hedge_of(sid) != leg.leg_id:      # (any other long leg goes out as it should)
                continue
            if s is not None and s.state != L_OPEN and _NA.short_there(self.executor, _sid(self), s.symbol):
                self._say_kept(leg, s)
                return True
            self._unsure_shorts.discard(sid)
        for sid, s in self._core.legs.items():
            if s.is_short and s.state == L_OPEN and self._core.hedge_of(sid) == leg.leg_id:
                return True
        return False

    def _say_kept(self, leg: TsgLeg, short: TsgLeg) -> None:
        """── NO_ANSWER_20261228 ── a hedge that is due to be sold and has been held for five minutes: once, what the user has to do."""
        t0 = self._kept_since.setdefault(leg.leg_id, self._clock())
        if leg.leg_id not in self._pending_exits or t0 is None or self._clock() - t0 < 300:
            return
        self._kept_since[leg.leg_id] = None
        self._alert("TSG_HEDGE_KEPT",
                    f"{_sid(self)}: {leg.symbol} (LONG x{leg.qty}) is KEPT on purpose: nobody can say yet whether the short {short.symbol} is open, "
                    f"and this leg covers it. Look in Kite under Orders and under Positions: buy back {short.symbol} first if it is there, then sell "
                    f"{leg.symbol}. The app sells it by itself as soon as it can see that the short is not open.", severity="error", mode="live")

    def _recover_exit_intents(self) -> None:
        """── EXIT_INTENT_20261115 ── an exit noted (and maybe sent) before a
        restart, whose order id never reached the session file: find it by
        its tag. Found → driven like any working exit. Not found and older
        than a minute → it never reached the broker. Unreadable → that leg
        sends nothing until the book can be read."""
        self._intent_unknown = set()
        core = self._core
        if core is None or self.executor is None:
            return
        try:
            notes = _BT.exit_intents(_sid(self))
        except Exception:
            return
        for lid, rec in notes.items():
            leg = core.legs.get(lid)
            if leg is None or leg.state != L_OPEN:
                _BT.exit_intent_done(_sid(self), lid)
                continue
            if lid in self._exit_working or rec.get("run") == self._run_id:
                continue                      # the session / this run already knows its order
            o, readable = _BT.find_tagged(self.executor, rec.get("tag"))
            if o is not None and str(o.get("order_id")) in self._exit_settled:
                continue                      # already driven and counted before the restart
            if o is not None:
                self._exit_working[lid] = str(o.get("order_id"))
                self._pending_exits.setdefault(lid, rec.get("reason") or "RESTART")
                _BT.claim_orders([str(o.get("order_id"))])
                write_audit_log(f"[{_tg(self)}][EXIT][INTENT_FOUND] {lid} {leg.symbol} order "
                                f"{o.get('order_id')} ({o.get('status')}) sent before the "
                                f"restart — driving it, not sending another")
                self._persist()
            elif not readable or self._clock() - float(rec.get("ts") or 0) < 60:
                self._intent_unknown.add(lid)
                self._pending_exits.setdefault(lid, rec.get("reason") or "RESTART")
            else:
                self._pending_exits.setdefault(lid, rec.get("reason") or "RESTART")
                _BT.exit_intent_done(_sid(self), lid)
                write_audit_log(f"[{_tg(self)}][EXIT][INTENT_NOT_SENT] {lid} {leg.symbol} — the "
                                f"exit noted before the restart never reached the broker")

    def _drain_exits(self) -> None:
        core = self._core
        if core is None or self.executor is None:
            return
        if not self._paper:
            self._recover_exit_intents()   # ── EXIT_INTENT_20261115 ──
        for lid in list(self._pending_exits):
            if core.legs.get(lid) is None or core.legs[lid].state != L_OPEN:
                self._pending_exits.pop(lid, None)
        order = sorted(self._pending_exits,
                       key=lambda i: (0 if core.legs[i].is_short else 1, i))
        for lid in order:
            leg = core.legs[lid]
            if self._hedge_held(leg):
                write_audit_log(f"[{_tg(self)}][EXIT][HEDGE_HELD] {lid} {leg.symbol} — "
                                f"its short is still open")
                continue
            if self._market_close(leg, self._pending_exits[lid]):
                self._pending_exits.pop(lid, None)
        self._persist()

    def _market_close(self, leg: TsgLeg, reason: str) -> bool:
        """Confirmed close of one leg. True = booked closed."""
        lid = leg.leg_id
        txn = "BUY" if leg.is_short else "SELL"
        fills = self._exit_fills.setdefault(lid, [])
        why = ""
        oid = None
        try:
            oid = self._exit_working.get(lid)
            if oid:                                    # a previous attempt's order
                r = self._drive(oid, leg)
                if r.outcome == "UNRESOLVED":
                    return self._exit_stuck(leg, reason, f"order {oid} could not be "
                                            f"confirmed filled OR cancelled — CANCEL "
                                            f"IT in Kite (Orders → Open)")
                self._exit_settled.add(str(self._exit_working.pop(lid, None) or ""))   # ── EXIT_INTENT_20261115 ──
                if r.avg_price > 0 and (r.filled_qty or r.filled):
                    fills.append((r.filled_qty or leg.qty, r.avg_price))
            if lid in self._intent_unknown:            # ── EXIT_INTENT_20261115 ──
                return self._exit_stuck(leg, reason, "an exit sent before the restart "
                                        "cannot be checked yet (order book unreadable) — "
                                        "nothing sent until it can")
            # ── BROKER_TRUTH_20261114 ── ORDER TRUTH FIRST: our own fills for
            # the whole leg are the exit, whatever the net position reads
            # (another strategy may hold the same contract).
            room = None
            if sum(f[0] for f in fills) >= leg.qty:
                obs, flat = None, False
            else:
                obs = self._observed_qty(leg.symbol)
                flat = obs is not None and ((obs >= 0) if leg.is_short else (obs <= 0))
                # ── FLAT_NEEDS_PROOF_20261115 ── flat with no fill of ours:
                # one reading books nothing and sends nothing until proven.
                if flat and not fills and not self._flat_proven(leg):
                    return self._exit_stuck(leg, reason, _BT.FLAT_UNPROVEN_WHY)
                # ── SAME_STRIKE_20270101 ── (DEF-439) a shared contract: our own quantity went out also when the user had closed
                # this leg in Kite already, and that closed the other strategy's lots or opened a naked position.
                if obs is None:
                    room = self._count_by_hand(leg, fills)
                    if room == 0 and sum(f[0] for f in fills) < leg.qty:
                        # (also after a part of ours has filled: one empty answer of Kite booked the whole leg, and the rest stayed open)
                        if not _BT.flat_proven(self.executor, leg.symbol, _sid(self), leg.is_short, not_before_ts=_BT.NO_ORDER_PROVES,
                                               clock=self._clock, log=write_audit_log):      # (no order of the list is proof: it may be the other strategy's)
                            return self._exit_stuck(leg, reason, NOTHING_LEFT_WHY)
                        flat = True
            if not flat and not (obs is None and sum(f[0] for f in fills) >= leg.qty):
                # ── BROKER_TRUTH_20261114 ── no usable net position → our own
                # quantity minus our own fills so far
                qty = (max(0, leg.qty - sum(f[0] for f in fills)) or leg.qty) \
                    if obs is None else min(leg.qty, abs(obs))
                short_of = room is not None and room < qty   # ── SAME_STRIKE_20270101 ── never more than Kite still shows
                qty = room if short_of else qty
                # ── EXIT_INTENT_20261115 ── write down "an exit is on its way"
                # under the tag it will carry: if the app dies before the id
                # below is saved, the restart finds this order, not a 2nd one.
                with _IG.order_tag(_BT.exit_intent_note(_sid(self), lid, leg.symbol, txn, qty, reason,
                                                         now=self._clock(), run=self._run_id)):
                    if leg.is_short:
                        oid = self.executor.place_buy_exit(leg.symbol, qty, reason)
                    else:
                        oid = self.executor.place_market_sell(leg.symbol, qty)
                self._exit_working[lid] = str(oid)
                self._persist()
                r = self._drive(oid, leg)
                if r.outcome == "UNRESOLVED":
                    return self._exit_stuck(leg, reason, f"order {oid} could not be "
                                            f"confirmed filled OR cancelled — CANCEL "
                                            f"IT in Kite (Orders → Open)")
                self._exit_settled.add(str(self._exit_working.pop(lid, None) or ""))   # ── EXIT_INTENT_20261115 ──
                if r.avg_price > 0 and (r.filled_qty or r.filled):
                    fills.append((r.filled_qty or qty, r.avg_price))
                if sum(f[0] for f in fills) >= leg.qty:   # ── BROKER_TRUTH_20261114 ── our fills cover the leg
                    flat = True
                else:
                    obs = self._observed_qty(leg.symbol)
                    flat = (obs is not None and ((obs >= 0) if leg.is_short else (obs <= 0))) \
                        or (obs is None and r.filled and not short_of)
                    if (flat and obs is not None and not fills
                            and not self._flat_proven(leg)):         # ── FLAT_NEEDS_PROOF_20261115 ──
                        return self._exit_stuck(leg, reason, _BT.FLAT_UNPROVEN_WHY)
                why = f"exit did not fill ({r.status} {r.message})".strip() if not (short_of and r.filled) else \
                    ONLY_SO_MANY_WHY.format(qty)       # ── SAME_STRIKE_20270101 ──
            else:
                flat = True
            if not flat:
                return self._exit_stuck(leg, reason, why or "exit did not fill")
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][EXIT][{lid}][FAIL] {e!r}")
            return self._exit_stuck(leg, reason, f"exit order failed: {e}")
        q = sum(f[0] for f in fills)
        px = (sum(f[0] * f[1] for f in fills) / q) if q else \
            (self._last_fill(leg.symbol, txn) or leg.last_mark or leg.entry_price)
        self._exit_fills.pop(lid, None)
        if self._exit_alerted_at.pop(lid, None):
            self._alert("TSG_EXIT_RECOVERED",
                        f"{_sid(self)}: {lid} {leg.symbol} exit now CONFIRMED @ {px:.2f}",
                        severity="warning", mode="live")
        self._book_exit(leg, px, reason,
                        exit_order_id=(str(oid) if oid else None))
        return True

    def _exit_stuck(self, leg: TsgLeg, reason: str, why: str) -> bool:
        write_audit_log(f"[{_tg(self)}][EXIT][STUCK] {leg.leg_id} {leg.symbol} {reason}: "
                        f"{why} — nothing booked, retrying next minute")
        now = time.time()
        if now - self._exit_alerted_at.get(leg.leg_id, 0) >= _EXIT_REALERT_S:
            self._exit_alerted_at[leg.leg_id] = now
            extra = ""
            if leg.is_short and not why.startswith(("Kite shows nothing", "Kite showed only")):      # ── SAME_STRIKE_20270101 ── (never "buy it back" when Kite shows none)
                h = self._core.hedge_of(leg.leg_id)
                hs = self._core.legs[h].symbol if h else None
                extra = (f" SHORT STILL OPEN; its hedge {hs} is KEPT. To flatten "
                         f"manually: BUY {leg.symbol} FIRST, then SELL {hs}."
                         if hs else " SHORT STILL OPEN.")
            self._alert("TSG_EXIT_STUCK",
                        f"{_sid(self)} {reason}: exit of {leg.leg_id} {leg.symbol} "
                        f"x{leg.qty} NOT CONFIRMED — {why}.{extra} App retries "
                        f"every minute.", severity="error", mode="live")
        return False
    # ── TSG_EXIT_CONFIRM_20261026 END ───────────────────────────────────

    # ── EOD / MANUAL / KILL ─────────────────────────────────────────────
    def square_off_all(self, reason: str = "EOD") -> int:
        with self._lock:
            if self._core is None:
                return 0
            ids = self._core.open_ids()
            if not ids:
                return 0
            self._execute_exits(ids, reason)
            return len(ids)

    def kill_all(self) -> dict:
        """LD7 adapter for app.execution.kill_switch. Flatten everything,
        report; the kill framework owns verified-flat + mode flip."""
        with self._lock:
            # ── TSG_CRASH_20261224 ── (DEF-245) WAS: no leg in memory → "flat". Now an entry a
            # restart interrupted is settled first, open rows nobody manages are taken over
            # when they are provably ours, and "flat" needs the trade book and the broker to
            # agree; what may be open is named in "detail".
            gone = {i for i, l in (self._core.legs if self._core else {}).items() if l.state == L_CLOSED}
            self._recover_entry()
            for take in (lambda: self._core.open_ids() if self._core else [], self._adopt_unknown_rows):
                ids = list(take())
                if ids:
                    self._execute_exits(ids, "KILL")
            left, names = self.open_exposure()
            out = {"ok": left == 0, "flat": left == 0,
                   "closed": [i for i, l in (self._core.legs if self._core else {}).items()
                              if l.state == L_CLOSED and i not in gone]}
            if left:
                out["detail"] = names
            return out

    # ── TSG_LIVE_BOOK BEGIN ────────────────────────────────────────────
    def _book_live_row(self, leg: TsgLeg) -> None:
        """Write a filled LIVE leg into `trades`, mirroring IC's D9 doctrine
        (paper -> paper_trades, live -> trades).

        WAS: nothing. _enter_live placed orders and recorded them ONLY in the
        in-memory core and the session JSON — which _restore_session deletes
        on the next day's boot ("TSG holds nothing overnight"). Live P&L was
        therefore absent from the EOD card, Analytics, the CSV export and all
        history, and was permanently gone the following morning.

        SLOT NAMESPACING: uniq_open_trade_per_slot is UNIQUE(slot) WHERE
        exit_time IS NULL — on slot ALONE, not (strategy_id, slot). IC books
        its legs as bare "L1".."L4", so a TSG leg using the same value would
        collide with an open IC live leg and one of the two inserts would be
        rejected. Prefixing with the strategy id sidesteps that without a
        migration. (The IC_V1-vs-IC_V2 collision on that index is the same
        latent bug and is NOT fixed here — it needs a schema change.)
        """
        try:
            if self._group_id is None:
                self._group_id = f"{_sid(self)}_{self._entry_date or _now_ist().date().isoformat()}"
            tid = str(uuid.uuid4())
            tok = int((self._token_by_sym.get(leg.symbol) or {})
                      .get("instrument_token") or 0)
            insert_trade(
                trade_id=tid, strategy_id=_sid(self),
                slot=f"{_sid(self)}_{leg.leg_id}",
                symbol=leg.symbol, token=tok,
                entry_price=float(leg.entry_price or 0.0), qty=leg.qty,
                buy_order_id=leg.entry_order_id or "TSG",
                # TSG carries no per-leg SL/TP — risk is the GROUP MTM stop,
                # so these are 0.0 and tp_mode is MANUAL (no GTT is placed).
                sl_price=0.0, tp_price=0.0, tp_mode="MANUAL",
                state="PROTECTED",
                trade_direction="SHORT" if leg.is_short else "LONG",
                group_id=self._group_id, trade_class=leg.leg_id,
            )
            self._live_row_ids[leg.leg_id] = tid
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][LIVE][ROW_FAIL] {leg.leg_id}: {e!r}")
    # ── TSG_LIVE_BOOK END ──────────────────────────────────────────────

    # ── persistence (LD6, ic_carry_store pattern) ───────────────────────
    def _persist(self) -> bool:                # ── TSG_CRASH_20261224 ── False = nothing was written
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            payload = {"version": 1, "entry_date": self._entry_date,
                       "paper": self._paper, "expiry": self._expiry_iso,
                       "sibling": self._sibling,
                       "paper_rows": self._paper_row_ids,
                       "live_rows": self._live_row_ids,   # ── TSG_LIVE_BOOK ──
                       "group_id": self._group_id,
                       # ── TSG_EXIT_CONFIRM_20261026 ──
                       "pending_exits": self._pending_exits,
                       "exit_working": self._exit_working,
                       "exit_fills": self._exit_fills,
                       "exit_settled": sorted(x for x in self._exit_settled if x),   # ── EXIT_INTENT_20261115 ──
                       **({"unsure_shorts": sorted(self._unsure_shorts)} if self._unsure_shorts else {}),   # ── NO_ANSWER_20261228 ── only then
                       # slim chain meta — _parity_spot() needs strike/type
                       # pairs AFTER a restart (LD6 gap caught by the
                       # restart-path integration smoke 2026-08-02)
                       "meta": {s: {"strike": m.get("strike"),
                                    "instrument_type":
                                        m.get("instrument_type"),
                                    "instrument_token":
                                        m.get("instrument_token")}
                                for s, m in self._token_by_sym.items()},
                       "core": self._core.to_state() if self._core else None}
            if self._entry_wip:                # ── TSG_CRASH_20261224 ── only while an entry is on its way
                payload["entry_wip"] = self._entry_wip
            fd, tmp = tempfile.mkstemp(dir=str(STATE_DIR))
            with os.fdopen(fd, "w") as f:
                json.dump(payload, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._session_path())
            return True
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][PERSIST_FAIL] {e!r}")
            return False

    def _restore_session(self) -> None:
        try:
            if not self._session_path().exists():
                return
            payload = json.loads(self._session_path().read_text())
            today = _now_ist().date().isoformat()
            if payload.get("entry_date") != today:
                write_audit_log(f"[{_tg(self)}][RESTORE] stale session "
                                f"({payload.get('entry_date')}) — cleared "
                                "(TSG holds nothing overnight)")
                self._session_path().unlink(missing_ok=True)
                return
            core = payload.get("core")
            self._core = self.CORE_CLS.from_state(core) if core else None
            self._entry_date = payload.get("entry_date")
            self._paper = bool(payload.get("paper", True))
            self._expiry_iso = payload.get("expiry") or ""
            self._sibling = payload.get("sibling") or {}
            self._paper_row_ids = {k: v for k, v in
                                   (payload.get("paper_rows") or {}).items()}
            self._live_row_ids = {k: v for k, v in
                                  (payload.get("live_rows") or {}).items()}
            self._group_id = payload.get("group_id")
            self._token_by_sym = payload.get("meta") or {}
            # ── TSG_EXIT_CONFIRM_20261026 ── a restart mid-exit resumes it
            self._pending_exits = dict(payload.get("pending_exits") or {})
            self._exit_working = dict(payload.get("exit_working") or {})
            self._exit_fills = {k: [tuple(x) for x in v] for k, v in
                                (payload.get("exit_fills") or {}).items()}
            self._exit_settled = set(payload.get("exit_settled") or [])   # ── EXIT_INTENT_20261115 ──
            self._unsure_shorts = set(payload.get("unsure_shorts") or [])  # ── NO_ANSWER_20261228 ──
            _w = payload.get("entry_wip")          # ── TSG_CRASH_20261224 ── absent in every older file
            self._entry_wip = _w if isinstance(_w, dict) else None
            try:                                   # ── EXIT_INTENT_20261115 ──
                for _lid, _rec in _BT.exit_intents(_sid(self)).items():
                    _lg = self._core.legs.get(_lid) if self._core else None
                    if (_lg is not None and _lg.state == L_OPEN and not self._paper
                            and _rec.get("run") != self._run_id):
                        self._pending_exits.setdefault(_lid, _rec.get("reason") or "RESTART")
            except Exception:
                pass
            write_audit_log(f"[{_tg(self)}][RESTORE] same-day session restored "
                            f"(state={self._core.state if self._core else '-'})")
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][RESTORE_FAIL] {e!r} — starting clean")

    # ── TSG_STALE_SWEEP BEGIN ──────────────────────────────────────────
    def _sweep_stale_live_rows(self) -> None:
        """Boot-time close of PREVIOUS-DAY TSG rows stuck OPEN in `trades`.

        WHY: a mid-day restart that loses the session file drops
        _live_row_ids, so _book_exit can no longer close those rows.
        They stay OPEN forever and tomorrow's entry then trips
        uniq_open_trade_per_slot on the same TSG_V1_L* slots — every
        insert fails and the day goes invisible again (the exact
        pre-v10.0.9 Analytics blackout, resurrected).

        SCOPE — deliberately conservative:
          * strategy_id = 'TSG_V1' AND exit_time IS NULL AND
            entry_time < today's IST midnight ONLY. TSG holds nothing
            overnight, so any open TSG row from a previous day is
            definitionally stale bookkeeping, never a live position.
          * SAME-DAY orphans are left alone here: after a same-day restart
            the broker position may still be live, and closing the row
            would misrepresent it. _check_after_restart() pages about
            them (── TSG_CRASH_20261224 ──, DEF-245).

        Rows are closed via close_trade() (audit trail + double-close
        trigger semantics) with exit_price=None and reason STALE_SWEEP —
        pnl_value renders as None in history; the alert tells the admin
        to reconcile the day's P&L from the Kite orderbook. Fail-open:
        boot must never break on a sweep error.
        """
        try:
            from app.db.sqlite import get_conn   # deferred: keep boot path lean
            midnight = int(_now_ist().replace(
                hour=0, minute=0, second=0, microsecond=0).timestamp())
            conn = get_conn()
            rows = conn.execute(
                """
                SELECT trade_id, slot, symbol, entry_time
                FROM trades
                WHERE strategy_id = ?
                  AND exit_time IS NULL
                  AND entry_time < ?
                """,
                (_sid(self), midnight),
            ).fetchall()
            if not rows:
                return
            for r in rows:
                tid = r[0]
                close_trade(trade_id=tid, exit_price=None,
                            exit_order_id=None, exit_reason="STALE_SWEEP")
                write_audit_log(
                    f"[{_tg(self)}][STALE_SWEEP] closed stuck row trade_id={tid} "
                    f"slot={r[1]} sym={r[2]} entry_ts={r[3]}")
            record_alert(
                "TSG_STALE_SWEEP",
                f"{_sid(self)}: closed {len(rows)} stale open row(s) from a "
                f"previous day (lost session). P&L for those legs is NOT "
                f"recorded — reconcile from the Kite orderbook.",
                severity="warning", strategy_id=_sid(self), mode="live")
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][STALE_SWEEP_FAIL] {e!r}")
    # ── TSG_STALE_SWEEP END ────────────────────────────────────────────

    # ── GROUP_ENTRY BEGIN ──────────────────────────────────────────────
    def _notify_group_entry(self, lots: int, is_expiry: bool) -> None:
        """ONE composite Telegram message for the day's 4-leg entry.

        Deferred import: keeps app.api off TSG's boot path (no cycle risk),
        matching the ha_trade_manager / gtt_monitor pattern. Fully
        best-effort — a notification must never break the entry path.
        """
        try:
            from app.api.telegram_api import notify_group_entry
            legs = [{
                "leg_id":      l.leg_id,
                "action":      l.action,
                "opt_type":    l.opt_type,
                "symbol":      l.symbol,
                "strike":      l.strike,
                "qty":         l.qty,
                "entry_price": l.entry_price,
            } for l in self._core.legs.values() if l.state == L_OPEN]
            if not legs:
                return
            risk = []
            if self._core.mtm_sl:
                risk.append(["Group SL", f"-₹{self._core.mtm_sl:,.0f}"])
                _hs = getattr(self._core, "hard_stop_level", lambda: 0.0)()   # ── TSG_HARD_STOP_20260911 ──
                if _hs > 0:
                    risk.append(["Hard stop (intra-min)", f"-₹{_hs:,.0f}"])
            if self._core.mtm_target:
                risk.append(["Target", f"+₹{self._core.mtm_target:,.0f}"])
            notify_group_entry({
                "strategy_id":    _sid(self),   # label = codename (UI_MASK)
                "mode":           "paper" if self._paper else "live",
                "expiry":         self._expiry_iso,
                "lots":           lots,
                "lot_size":       self._lot_size,
                "risk":           risk,
                "note":           " · ".join(x for x in (   # ── TSG_WING_GUARD_20261111 ──
                    "expiry-day sizing" if is_expiry else "",
                    "⚠ " + "; ".join(self._core.wing_notes)
                    if getattr(self._core, "wing_notes", None) else "") if x),
                "legs":           legs,
            })
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][TG_ENTRY_FAIL] {e!r}")
    # ── GROUP_ENTRY END ────────────────────────────────────────────────

    # ── GROUP_EXIT BEGIN ───────────────────────────────────────────────
    def _notify_group_exit(self, asked_ids, reason: str) -> None:
        """ONE composite Telegram message per exit batch (was: nothing —
        _notify only reaches the in-app bell, so TSG exits, including
        MTM_SL stop-outs, were Telegram-silent).

        Reports only legs that actually reached CLOSED with a fill, so a
        partial live close reports the truth and flags the remainder.
        """
        try:
            if self._core is None or not asked_ids:
                return
            from app.api.telegram_api import notify_group_exit
            legs, stuck = [], []
            for lid in asked_ids:
                l = self._core.legs.get(lid)
                if l is None:
                    continue
                if l.state == L_OPEN or l.exit_price is None:
                    stuck.append(lid)
                    continue
                legs.append({
                    "leg_id":      l.leg_id,
                    "action":      l.action,
                    "opt_type":    l.opt_type,
                    "symbol":      l.symbol,
                    "strike":      l.strike,
                    "qty":         l.qty,
                    "entry_price": l.entry_price,
                    "exit_price":  l.exit_price,
                    "pnl":         l.pnl(),
                })
            if not legs:
                return
            _r = self._core.realized
            totals = [["Day realized",
                       f"{'-' if _r < 0 else '+'}₹{abs(_r):,.0f}"]]
            still_open = len(self._core.open_ids())
            totals.append(["Book", "FLAT" if still_open == 0
                           else f"{still_open} leg(s) still open"])
            note = ""
            if stuck:
                note = (f"{len(stuck)} leg(s) unconfirmed ({', '.join(stuck)})"
                        f" — retrying next tick")
            notify_group_exit({
                "strategy_id": _sid(self),   # label = codename (UI_MASK)
                "mode":        "paper" if self._paper else "live",
                "expiry":      self._expiry_iso,
                "reason":      reason,
                "legs":        legs,
                "totals":      totals,
                "note":        note,
                "footer":      "gross, before charges",
            })
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][TG_EXIT_FAIL] {e!r}")
    # ── GROUP_EXIT END ─────────────────────────────────────────────────

    # ── TG_ALERTS BEGIN ────────────────────────────────────────────────
    def _alert(self, code: str, msg: str, *, severity: str = "warning",
               mode: Optional[str] = None) -> None:
        """record_alert (in-app bell) + a Telegram CRITICAL mirror.

        record_alert is in-app ONLY, so every TSG operational alert —
        including TSG_EXIT_STUCK, an unconfirmed LIVE exit — never reached
        the phone. IC already mirrors its equivalents via notify_critical;
        this brings TSG to parity. Best-effort: the mirror can never break
        the caller.
        """
        m = mode or ("paper" if self._paper else "live")
        record_alert(code, msg, severity=severity,
                     strategy_id=_sid(self), mode=m)
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({"severity": severity, "message": msg,
                             "strategy_id": _sid(self)})
        except Exception as e:
            write_audit_log(f"[{_tg(self)}][TG_ALERT_FAIL] {code}: {e!r}")
    # ── TG_ALERTS END ──────────────────────────────────────────────────

    # ── notifications (best-effort) ─────────────────────────────────────
    def _notify(self, msg: str) -> None:
        write_audit_log(f"[{_tg(self)}] {msg}")
        try:
            record_alert("TSG_EVENT", msg, severity="info",
                         strategy_id=_sid(self),
                         mode="paper" if self._paper else "live")
        except Exception:
            pass