# backend/app/engine/tma2/tma2_trade_manager.py
#
# ── TMA_V2 TRADE MANAGER ── (paper parity + Session-C live hardening)
# ============================================================================
# ── TMA_V2 ── One open GROUP at a time, EITHER direction (backtest D2:
# a single S1 slot shared by E1 and E2 — unlike V1's per-condition slots):
# SELL leg (monitored — carries SL/TP, drives EVERY exit) + BUY hedge (same
# option type, deeper OTM; follows the SELL leg's exit minute). Rows in
# tma2_trades linked by group_id, direction SELL|BUY, mode stamped per entry.
#
# TWO-PHASE ENTRY (PST doctrine — the paper↔backtest parity fix): the signal
# ts is the 5m-bar COMPLETION boundary; selection is priced on the candle
# stamped ts−60 (the last COMPLETED 1m option candle); the fill candle
# (stamped ts) has not completed yet — stage pending at signal time (gates +
# selection + a full config snapshot travel together), fill when minute ts
# completes. Monitoring starts at ts+60. PAPER fills at candle closes
# (parity-proven by test_tma2_live_core); LIVE fills are real (divergence
# ledger: live fill ≈ candle close, documented + accepted, IC precedent).
#
# LIVE EXECUTION (Session-C hardening, per the frozen build spec):
#   * BUY hedge placed FIRST and its fill CONFIRMED before the SELL is
#     placed (margin sequencing). SELL dead/unfilled after the hedge filled
#     → IMMEDIATE hedge unwind (market sell) + loud Telegram critical.
#   * Short SL via GTT: single-trigger BUY at the SL level
#     (place_gtt_sl_only_short); gtt id persisted (sell_gtt_id — load-
#     bearing for restart adoption, V3 doctrine).
#   * TP + XOVER + MTM_CUT + EOD/expiry square-off are ENGINE-DRIVEN market
#     exits: cancel_gtt_verified FIRST, then exit. Non-forced (TP/XOVER):
#     cancel unverified → DO NOT exit (armed GTT + market buy = double-buy
#     risk, IC doctrine) — alert, retry next minute. Forced (EOD/MTM/
#     expiry): flatten even if the cancel is unverified (being short past
#     the bound is worse) + CRITICAL "delete GTT manually" alert.
#   * Tick/candle SL detection in LIVE defers to the GTT: try the verified
#     cancel once; disarmed → market-exit both legs (reason SL); still
#     armed → DEFER — the GTT + backstop monitor own the exit.
#   * Margin pre-check (spec): required from executor.get_basket_margin —
#     the SAME Zerodha basket-margin engine behind /api/backtest/
#     margin-estimate (GENERIC_LEGS), called in-process through the
#     executor instead of the HTTP route. Skip + alert if
#     available < required × 1.25. ADVISORY-FAIL-OPEN (IC D8): only a
#     CONFIRMED shortfall blocks.
#
# DYNAMIC MODE (PST/V3 doctrine): mode read fresh per SIGNAL via
# load_strategy_config_ex; degraded read → entry skipped (fail closed to
# PAPER-side inaction); the mode is STAMPED on the position and every exit
# routes by the STAMP — a Settings flip mid-position can never paper-close
# a live broker position.
#
# TRADE MODES: INTRADAY (default) hard-closes daily at exit_time.
# POSITIONAL carries overnight; hard close only on the CONTRACT's expiry day
# (era-aware — expiry stamped from the chain at entry); optional
# NEG_MTM_EOD_CUT (cut_neg_mtm_eod) re-arms each carried day.
#
# RESTART ADOPTION: OPEN tma2_trades rows on boot — INTRADAY: prior-day rows
# → STALE (alerted); today's rows adopted. POSITIONAL: prior-day rows are a
# legitimate carry → adopted (watch_from=0, carried-day convention); LIVE
# adoption cross-checks broker net qty per symbol and DISABLES the manager
# on mismatch (fail closed, PST recon pattern). GTT reconciliation is LOUD:
# an adopted LIVE sell leg whose persisted GTT is missing at the broker
# raises a CRITICAL naked-short alert — never a silent no-op.
# ============================================================================

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime
from typing import Dict, List, Optional

# ── FLEET_MODES_20260923 ── shared mode vocabulary (harness-safe stand-in when app is absent)
try:
    from app.risk import execution_modes as _xm
except Exception:                                          # standalone tests
    class _xm:                                             # type: ignore
        @staticmethod
        def normalize(raw, default="PAPER"):
            m = str(raw or default).strip().upper().replace("+", "_").replace(" ", "_")
            return m if m in ("OFF", "PAPER", "LIVE", "PAPER_LIVE") else default
        @staticmethod
        def wants_live(m): return _xm.normalize(m) in ("LIVE", "PAPER_LIVE")
        @staticmethod
        def entries_allowed(m): return _xm.normalize(m) != "OFF"
        @staticmethod
        def book(m): return "LIVE" if _xm.wants_live(m) else "PAPER"
        @staticmethod
        def boot_mode(raw, allow_off=True):
            m = _xm.normalize(raw)
            return "LIVE" if m == "PAPER_LIVE" else ("PAPER" if (m == "OFF" and not allow_off) else m)
        @staticmethod
        def strategy_mode(sid, default="PAPER"): return default

try:
    from app.engine.tma2.tma2_common import (STRATEGY_ID, TABLE, TMA2Repo,
                                           hm_to_min, ist_day_start, leg_net)
    from app.engine.tma2.tma2_live_core import (hard_close,
                                              mtm_cut_after_data_gap,
                                              new_position, sltp_levels,
                                              step_candle)
except ImportError:  # standalone tests
    from tma2_common import (STRATEGY_ID, TABLE, TMA2Repo,      # type: ignore
                            hm_to_min, ist_day_start, leg_net)
    from tma2_live_core import (hard_close, mtm_cut_after_data_gap,  # type: ignore
                               new_position, sltp_levels, step_candle)

try:
    from app.backtest.ic.ic_v1_engine import select_strike
except ImportError:
    from ic_v1_engine import select_strike  # type: ignore
try:   # ── TMA2_TREND_RULES_20261211 ── the backtest's E helper (parity)
    from app.backtest.tma.tma_v2_engine import (parse_trend_rules, step_strike_out,
                                                weak_open_blocks)
except ImportError:
    from tma_v2_engine import (parse_trend_rules, step_strike_out,  # type: ignore
                               weak_open_blocks)

try:
    from app.event_bus.audit_logger import write_audit_log
except ImportError:
    def write_audit_log(msg: str) -> None:
        print(msg)

try:   # ── TMA2_WEEKEND_KICKER_20261214 ── the backtest's parser + day test (parity)
    from app.backtest.tma.tma_v2_engine import (WK_COND, WK_REASON, is_friday,
                                                parse_weekend_kicker)
except ImportError:
    from tma_v2_engine import (WK_COND, WK_REASON, is_friday,  # type: ignore
                               parse_weekend_kicker)

try:   # ── TMA2_EXPIRY_GAP_20261227 ── the backtest's rule G (parity)
    from app.backtest.tma.tma_v2_engine import (expiry_gap_blocks, expiry_gap_pct_of,
                                                parse_expiry_gap)
except ImportError:
    from tma_v2_engine import (expiry_gap_blocks, expiry_gap_pct_of,  # type: ignore
                               parse_expiry_gap)

# ── TMA_TG_NOTIFY ── best-effort trade notifications (never break trading)
try:
    from app.api.telegram_api import (notify_critical, notify_manual_exit,
                                      notify_sl_exit, notify_tp_exit,
                                      notify_trade_entry)
except ImportError:  # standalone tests
    def notify_trade_entry(d): pass
    def notify_tp_exit(d): pass
    def notify_sl_exit(d): pass
    def notify_manual_exit(d): pass
    def notify_critical(d): pass

try:
    from app.event_bus.inapp_events import record_alert
except ImportError:
    def record_alert(*a, **k): pass

# ── TMA_LTP_BACKSTOP ── the MAIN feed's LTP store (an INDEPENDENT socket
# from TMA's own KiteTicker) — used only when the sold-leg candle stream
# gaps while a position is open (2026-07-20: SL fired minutes late because
# TMA-socket candles went missing; the main feed kept pricing the contract
# on the dashboard the whole time).
try:
    from app.marketdata.ltp_store import LTPStore
except ImportError:  # standalone tests
    LTPStore = None

# ── EXIT_STATE_MACHINE_20261026 ── exit-order driver (shared with TMA_V1)
try:
    from app.execution.exit_order_driver import drive_exit_order
except ImportError:  # standalone tests
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    from app.execution.exit_order_driver import drive_exit_order
# ── WING_FAST_FILL_20261111 ── shared hedge-wing placement + fast confirm
from app.execution.wing_entry import place_wing, confirm_wing   # noqa: E402
from app.execution import broker_truth as _BT                   # noqa: E402  ── BROKER_TRUTH_20261114 ──
from app.execution import no_answer as _NA                      # noqa: E402  ── NO_ANSWER_20261228 ──
from app.risk import account_guard as _AG                       # noqa: E402  ── ACCOUNT_GUARD_20261224 ──
from app.engine.scalp_common.live_exit import NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY, closed_by_hand   # noqa: E402  ── SAME_STRIKE_20270101 ── (DEF-439)
_SHORTAGE_S = 150.0          # ── SAME_STRIKE_20270101 ── Kite showed nothing, and then gives no answer: so long that reading still counts
OG_PENDING_TTL_S = 240.0     # ── OPEN_GUARD_20261217 ── signal → next-candle fill → own state

# ── TMA2_TREND_RULES_20261211 BEGIN ── optional trend rules (TD-188), the
# backtest runner's cfg["trend_rules"] mirrored live (SELL only, as live is):
#   W  skip a bullish signal (sell PE) while the signal bar's spot is more than
#      weak_open_pct % below today's 09:15 open (the signal engine stamps
#      day_open on each signal; no 09:15 bar → the rule is not applied);
#   XH skip a crossover exit while the sold leg is >= xover_hold_pct % in
#      profit at the exit candle's close; the next crossover bar after that
#      candle is watched (group["xh_after"]); stop / TP / EOD unchanged;
#   E  on the contract's expiry day sell the strike expiry_strike_step strikes
#      cheaper (further OTM) than the cap pick.
# W and E read the per-signal config snapshot; XH re-reads the config at the
# crossover (falls back to the value stamped at entry on a degraded read), so
# a Settings change applies mid-session. 0 = that rule off.
def _trend_rules(cfg) -> dict:
    return parse_trend_rules(cfg, "SELL")      # live is SELL-spread only
# ── TMA2_TREND_RULES_20261211 END ──


# ── FILL_TRUTH_TMA_20261102 BEGIN ── shared exit-fill rule (app/execution/fill_pick.py,
# FILL_TRUTH_20261102). Loaded by path when the app package is stubbed.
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
        from pathlib import Path as _P
        spec = importlib.util.spec_from_file_location(
            "_fill_truth_fill_pick", _P(__file__).resolve().parents[2] / "execution" / "fill_pick.py")
        fp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fp)
    _FP = fp
    return fp


def _entry_floor(orders, entry_order_id, fallback_ts=None):
    """Broker time of the leg's own entry order (today's book), else the
    group's signal time — exits are only looked for at/after it."""
    fp = _fill_pick()
    if entry_order_id:
        for o in orders or []:
            if str(o.get("order_id") or o.get("orderid") or "") == str(entry_order_id):
                t = fp.order_ts(o)
                if t:
                    return t
    return int(fallback_ts) if fallback_ts else None
# ── FILL_TRUTH_TMA_20261102 END ──


_ENTRY_FILL_CAP_S = 45          # IC's synchronous entry confirm cap
_EXIT_CHASE_S = 25              # per exit order: re-peg window before cancel
_EXIT_REPEG_EVERY_S = 4         # re-peg cadence inside that window
_EXIT_REALERT_EVERY = 5         # stuck exit: re-alert every N attempts (≈min)
_RECON_EVERY_S = 120            # broker position reconciliation cadence
_GTT_LIMIT_BUFFER_PCT = 5.0     # SL-GTT limit above trigger (IC_V2 precedent)
_ENTRY_FILL_POLL_S = 0.3   # ── ENTRY_FAST_CONFIRM_20261109 ── was 2 s: 2026-11-09 the hedge filled 13:56:03 and the
                           # poll saw it ~13:56:05 — the short sold 2 s late on a falling option
_DEAD_ORDER_STATUSES = {"REJECTED", "CANCELLED", "LAPSED"}
MARGIN_BUFFER = 1.25            # spec: skip if available < required × 1.25


class TMA2TradeManager:
    """API (called by the minute coordinator):
       on_minute(ts, spot_candle, chain)   — exits/fills FIRST
       on_signal(sig, chain)               — entries (same boundary, after)
       force_eod(ts)                       — scheduler safety net
       on_backstop_sell_exit(...)          — GTT monitor handoff
    Chain duck-type: candle(sym, ts), symbols(side), meta(sym),
    last_close_at_or_before(sym, ts)."""

    def __init__(self, cfg: dict, repo: TMA2Repo, executor=None, notify=None):
        self.disabled = False
        self.repo = repo
        self.executor = executor          # house ZerodhaOrderExecutor (may be None)
        self.notify = notify
        self._sid = STRATEGY_ID
        # boot snapshot (refreshed per signal via _cfg_snapshot)
        self._boot_cfg = dict(cfg or {})
        self.exit_min = hm_to_min(cfg.get("exit_time", "15:25"), 15 * 60 + 25)
        # group state
        self.group: Optional[Dict] = None   # see _stage/_complete for shape
        self.pending: Optional[dict] = None
        self.busy_until: int = -1
        self.taken_today: int = 0
        self._day_key: Optional[int] = None
        self._mtm_armed_day: Optional[int] = None
        self._exiting = False               # single-close latch (IC doctrine)
        self._defer_to_gtt = False          # live SL deferred to GTT/backstop
        self._sleep, self._clock = time.sleep, time.time   # test-injectable
        # ── BROKER_RECON_20261026 ──
        self._closed_live_syms: set = set()
        # ── BROKER_TRUTH_20261114 ── tell the other strategies what we hold
        try:
            _BT.LEDGER.register(self._sid, self._ledger_view)
        except Exception as _e:
            write_audit_log(f"[{self._sid}][LEDGER] register failed {_e!r}")
        # ── GTT_KILL_LIST_20261115 ── GTTs of closed groups still to cancel
        try:
            self._gtt_kill = _BT.GttKillList(self._sid)
            _BT.LEDGER.register_stops(self._sid, self._stuck_stops)
        except Exception as _e:
            self._gtt_kill = None
            write_audit_log(f"[{self._sid}][GTT_KILL] init failed {_e!r}")
        self._recon_last_ts = 0
        self._recon_suspect: Dict[str, int] = {}
        self._recon_alerted: set = set()
        # ── TMA_LTP_BACKSTOP ── sold-leg candle-stream health
        self._sold_gap_streak = 0
        self._gap_alerted = False
        # ── OUTAGE_CATCHUP_20261224 ── (DEF-264) PAPER: minutes missed by a price gap
        self._gap_fn = None            # fn(leg, from_ts, to_ts) -> [1m candles] from Kite
        self._watch = None             # (group_id, last minute this position was checked)
        self._gap = None               # {"gid", "from", "tries"} while missed minutes are owed
        # ── TMA2_WEEKEND_KICKER_20261214 ── the kicker's long (own row, own life)
        self.kick: Optional[Dict] = None
        self._wk_lock = threading.Lock()       # ── ACCOUNT_GUARD_20261224 ── one sale at a time
        self.kick_pending: Optional[dict] = None
        self._wk_chain = None
        self._wk_warned = None
        self._wk_err_day = None
        self.diag = {"signals_taken": 0, "skipped_stale": 0, "skipped_busy": 0,
                     "skipped_cap": 0, "skipped_select": 0, "skipped_hedge": 0,
                     "skipped_config": 0, "skipped_margin": 0,
                     "skipped_no_executor": 0, "ambiguous": 0,
                     "hedge_fallback": 0, "unwinds": 0,
                     "sold_candle_gaps": 0, "sold_gap_streak": 0,
                     "carry_first_candle_skipped": 0,
                     "last_sold_candle_ts": 0, "ltp_backstop_exits": 0}

    # ── config ───────────────────────────────────────────────────────
    def _cfg_snapshot(self) -> Optional[dict]:
        """ONE fresh read per SIGNAL: mode + every entry-shaping parameter
        travel together into the pending entry (no mixed vintages).
        Degraded read → None (entry skipped, fail closed)."""
        try:
            from app.config.strategy_loader import load_strategy_config_ex
            cfg, degraded = load_strategy_config_ex(self._sid)
            if degraded:
                write_audit_log(f"[{self._sid}] degraded config read — "
                                f"entry skipped (fail closed)")
                return None
        except ImportError:
            cfg = self._boot_cfg          # harness / standalone
        except Exception:
            return None
        cfg = cfg or self._boot_cfg
        # ── TMA_V2 CONFIG SHAPE ── s1.main (the SOLD, monitored leg) and
        # s1.hedge, mirroring the backtest runner's config exactly. The
        # internal snapshot keys keep the sell_*/buy_* names because in
        # SELL mode the main leg IS the sold leg (V2 is SELL-only live).
        s1 = cfg.get("s1") or {}
        sell = dict(s1.get("main") or {})
        buy = dict(s1.get("hedge") or {})
        m = str(cfg.get("trade_execution_mode", "PAPER")).upper()
        tm = str(cfg.get("trade_mode", "INTRADAY")).upper()
        wing = str(cfg.get("wing_mode", "real_fallback")).lower()
        if wing not in ("real_fallback", "skip"):
            wing = "real_fallback"        # NO synthetic in live (spec)
        snap = {
            "mode": _xm.book(m), "exec_mode": _xm.normalize(m),   # ── FLEET_MODES_20260923 ──
            "trade_mode": tm if tm in ("INTRADAY", "POSITIONAL") else "INTRADAY",
            "cut_neg_mtm_eod": bool(cfg.get("cut_neg_mtm_eod", False)),
            "wing_mode": wing,
            "lot_size": int((cfg.get("quantity") or {}).get("lot_size", 65)),
            "margin_guard": bool(cfg.get("margin_guard", True)),
            # ── EXIT_STATE_MACHINE_20261026 ── SL-GTT limit buffer above the
            # trigger. The executor default (0.3%) rests off-market on any
            # fast move — the same gap that left 2026-10-26's app buy-back
            # unfilled. IC_V2 precedent: 5%.
            "gtt_limit_buffer_pct": float(cfg.get("gtt_limit_buffer_pct",
                                                  _GTT_LIMIT_BUFFER_PCT) or 0),
            "sell_premium_max": float(sell.get("premium_max", 0) or 0),   # ── FAIL_CLOSED_LOTS ──
            "sell_lots": int(sell.get("lots", 0) or 0),   # ── FAIL_CLOSED_LOTS ──
            "sl_pct": float(sell.get("sl_pct", 0) or 0),
            "tp_pct": float(sell.get("tp_pct", 0) or 0),
            "sl_unit": str(sell.get("sl_unit") or sell.get("sl_tp_unit") or "PCT"),
            "tp_unit": str(sell.get("tp_unit") or sell.get("sl_tp_unit") or "PCT"),
            "buy_premium_max": float(buy.get("premium_max", 0) or 0),     # ── FAIL_CLOSED_LOTS ──
            "buy_lots": int(buy.get("lots", 0) or 0),     # ── FAIL_CLOSED_LOTS ──
            "max_tpd": int(s1.get("max_trades_per_day", 0) or 0),
            "tr": _trend_rules(cfg),   # ── TMA2_TREND_RULES_20261211 ──
            "gap": parse_expiry_gap(cfg, "SELL"),   # ── TMA2_EXPIRY_GAP_20261227 ── live is SELL-spread only
        }
        self.exit_min = hm_to_min(cfg.get("exit_time", "15:25"), self.exit_min)
        return snap

    def _roll_day(self, ts: int) -> None:
        dk = ist_day_start(ts)
        if dk != self._day_key:
            self._day_key = dk
            self.taken_today = 0
            self._closed_live_syms = set()       # ── BROKER_RECON_20261026 ──
            self._recon_suspect = {}
            self._recon_alerted = set()

    def _eod_ts(self, ts: int) -> int:
        return ist_day_start(ts) + self.exit_min * 60

    def _today_iso(self, ts: int) -> str:
        return datetime.utcfromtimestamp(ist_day_start(ts)
                                         + 5 * 3600 + 30 * 60 + 60
                                         ).strftime("%Y-%m-%d")

    # ── TMA2_EXPIRY_GAP_20261227 ── today is the traded contract's expiry day. The chain
    # holds one expiry (expected_expiry_for_day: the backtest's want_expiry), as rule E reads it.
    def _expiry_today(self, chain, ts: int) -> bool:
        try:
            for side in ("CE", "PE"):
                for s in chain.symbols(side) or []:
                    return str((chain.meta(s) or {}).get("expiry") or "") == self._today_iso(ts)
        except Exception:
            return False
        return False

    # ── ENTRY — signal → pending (two-phase) ─────────────────────────
    def on_signal(self, sig: dict, chain) -> None:
        if self.disabled:
            return
        ts = int(sig["ts"])
        self._roll_day(ts)
        if sig.get("stale"):
            self.diag["skipped_stale"] += 1
            self._sig_log(ts, sig, "skipped_stale")
            return
        snap = self._cfg_snapshot()
        if snap is None:
            self.diag["skipped_config"] += 1
            self._sig_log(ts, sig, "skipped_config_degraded")
            return
        if snap["sell_lots"] <= 0 or snap["buy_lots"] <= 0:
            # spec: both legs must be sized — they enter together
            self.diag["skipped_config"] += 1
            self._sig_log(ts, sig, "skipped_lots_zero (both legs required)")
            return
        if snap.get("exec_mode") == "OFF":   # ── FLEET_MODES_20260923 ── no new entries
            self.diag["skipped_config"] += 1
            self._sig_log(ts, sig, "skipped_mode_off (no new entries)")
            return
        # ── TMA2_EXPIRY_GAP_20261227 ── G (before W and busy, as the backtest): on expiry
        # day, a 09:15 open more than the limit away from the previous close → no new entry.
        # Open positions are never touched here. Unknown open / close → taken, as W.
        _gl = float(snap.get("gap") or 0)
        if _gl > 0 and self._expiry_today(chain, ts):
            _gp = expiry_gap_pct_of(sig.get("day_open"), sig.get("prev_close"))
            if _gp is None:
                write_audit_log(f"[{self._sid}][EXPIRY_GAP] check skipped — no 09:15 open or "
                                f"previous close for today (signal taken as usual)")
            elif expiry_gap_blocks(_gp, _gl):
                self.diag["skipped_expiry_gap"] = self.diag.get("skipped_expiry_gap", 0) + 1
                self._sig_log(ts, sig, f"skipped_expiry_gap (expiry day: 09:15 open "
                                       f"{float(sig['day_open']):.2f} is {_gp:+.2f}% from the previous "
                                       f"close {float(sig['prev_close']):.2f}, more than {_gl:g}%)")
                return
        # ── TMA2_TREND_RULES_20261211 ── W (before busy, as the backtest)
        _tr = snap.get("tr") or {}
        if _tr.get("weak", 0) > 0 and sig.get("side") == "CE":
            _do = sig.get("day_open")
            if _do is None:
                write_audit_log(f"[{self._sid}][TREND_RULES] weak-open check skipped — "
                                f"no 09:15 bar for today (signal taken as usual)")
            elif weak_open_blocks("CE", sig["spot"], _do, _tr["weak"]):
                self.diag["skipped_weak_open"] = self.diag.get("skipped_weak_open", 0) + 1
                self._sig_log(ts, sig, f"skipped_weak_open (spot {float(sig['spot']):.2f} "
                                       f"< 09:15 open {float(_do):.2f} − {_tr['weak']:g}%)")
                return
        if ts < self.busy_until or self.group or self.pending:
            self.diag["skipped_busy"] += 1
            self._sig_log(ts, sig, "skipped_busy")
            return
        if snap["max_tpd"] and self.taken_today >= snap["max_tpd"]:
            self.diag["skipped_cap"] += 1
            self._sig_log(ts, sig, f"skipped_daily_cap ({self.taken_today})")
            return
        if ts >= self._eod_ts(ts):
            return

        # SELECTION on the candle stamped ts-60 (last COMPLETED 1m candle) —
        # backtest parity. sell_side = OPPOSITE of the trend side.
        sell_side = "PE" if sig["side"] == "CE" else "CE"
        cands = []
        for sym in chain.symbols(sell_side):
            c = chain.candle(sym, ts - 60)
            if c and float(c["close"]) > 0:
                cands.append((sym, float(c["close"])))
        # ── BROKER_TRUTH_20261114 ── LIVE: never SELL a contract another
        # strategy is LONG, nor BUY (hedge) one another strategy is SHORT —
        # opposite sides cancel at the broker and the later exit can be
        # refused for margin. The next candidate is taken instead.
        _live = str(snap.get("mode", "")).upper() == "LIVE"
        _sell_cands = cands
        if _live:
            # ── OPEN_GUARD_20261217 ── open_block(): the same rule, plus
            # same-instant claims; unreadable → no entry. Of the books only the
            # others' (own=False): this strategy's own legs are one spread at a time,
            # and a stuck weekend kicker is TMA2_KICKER_BLOCK's (at the fill). An old
            # stop order that is still armed counts, its own too (OWN_STOP_20270102).
            _og = _BT.open_block("", self._sid, "SELL", own=False)
            if _BT.is_unknown(_og):
                self.diag["skipped_select"] += 1
                self._sig_log(ts, sig, "skipped_open_guard (holdings unreadable)")
                _BT.open_refused(self._sid, "OPEN", "", _og, where="signal skipped", final=True)
                return
            _sell_cands = []
            for _s, _p in cands:
                _who = _BT.open_block(_s, self._sid, "SELL", own=False)
                if _who:
                    write_audit_log(f"[{self._sid}] {_s} not sold — {_who}")
                else:
                    _sell_cands.append((_s, _p))
        pick = select_strike(_sell_cands, snap["sell_premium_max"])
        if pick is None:
            self.diag["skipped_select"] += 1
            self._sig_log(ts, sig, "skipped_selection (no sell strike ≤ cap)")
            return
        # ── TMA2_TREND_RULES_20261211 ── E: expiry day → N strikes cheaper
        if _tr.get("step", 0) > 0:
            try:
                _pm = chain.meta(pick[0]) or {}
            except Exception:
                _pm = {}
            if str(_pm.get("expiry") or "") == self._today_iso(ts):
                _np = step_strike_out(_sell_cands, pick, _tr["step"],
                                      float(snap.get("buy_premium_max") or 0))
                if _np is not pick:
                    write_audit_log(f"[{self._sid}][TREND_RULES] expiry day — {pick[0]} @{pick[1]:g} "
                                    f"→ {_np[0]} @{_np[1]:g} ({_tr['step']} strike(s) further out)")
                    pick = _np
                    self.diag["expiry_step_picks"] = self.diag.get("expiry_step_picks", 0) + 1
        sell_sym = pick[0]
        # hedge ladder: SAME side, deeper OTM, priced at ts-60; live is
        # REAL STRIKES ONLY — wing_mode real_fallback (cheapest real,
        # flagged) or skip (drop the signal). NO synthetic (spec).
        ladder = [(s, p) for (s, p) in cands if s != sell_sym]
        if _live:                                  # ── BROKER_TRUTH_20261114 ── / OPEN_GUARD_20261217
            ladder = [(s, p) for (s, p) in ladder
                      if not _BT.open_block(s, self._sid, "BUY", own=False)]
        hpick = select_strike(ladder, snap["buy_premium_max"])
        hedge_fb = False
        if hpick is None and snap["wing_mode"] == "real_fallback":
            hpick = select_strike(ladder, snap["buy_premium_max"],
                                  fallback_cheapest=True)
            hedge_fb = hpick is not None
        if hpick is None:
            self.diag["skipped_hedge"] += 1
            self._sig_log(ts, sig, f"skipped_hedge (wing_mode={snap['wing_mode']})")
            try:   # ── WING_REACH_20261111 ── a skipped signal is never silent
                record_alert("TMA2_HEDGE_MISSING",
                             f"{self._sid}: signal SKIPPED — no hedge for SELL "
                             f"{sell_sym} (wing_mode={snap['wing_mode']})",
                             severity="error", strategy_id=self._sid,
                             mode=str(snap.get("mode", "")).lower())
            except Exception:
                pass
            return
        if hedge_fb:
            self.diag["hedge_fallback"] += 1
            write_audit_log(f"[{self._sid}] hedge fell back to cheapest real "
                            f"{hpick[0]} @{hpick[1]} (cap {snap['buy_premium_max']})")
            # ── WING_REACH_20261111 ── was audit-log only
            _m = (f"{self._sid}: no hedge <= ₹{snap['buy_premium_max']:g} in the "
                  f"chain — using cheapest real {hpick[0]} @ ₹{hpick[1]:g}")
            try:
                record_alert("TMA2_HEDGE_FALLBACK", _m, severity="warning",
                             strategy_id=self._sid, mode=str(snap.get("mode", "")).lower())
                notify_critical({"message": _m, "severity": "warning",
                                 "strategy_id": self._sid,
                                 "mode": str(snap.get("mode", "")).lower()})
            except Exception:
                pass

        if _live:      # ── OPEN_GUARD_20261217 ── both contracts claimed until the boundary fill
            _l = snap["lot_size"]
            _og, _og_sym = _BT.open_claim_legs(self._sid, [(sell_sym, "SELL", snap["sell_lots"] * _l),
                                                           (hpick[0], "BUY", snap["buy_lots"] * _l)],
                                               ttl=OG_PENDING_TTL_S, own=False)
            if _og:
                self.diag["skipped_select"] += 1
                self._sig_log(ts, sig, f"skipped_open_guard ({_og_sym}: {_og})")
                _BT.open_refused(self._sid, "OPEN", _og_sym, _og, where="signal skipped", final=True)
                return
        self._sig_log(ts, sig, f"taken → pending fill SELL {sell_sym} "
                               f"+ BUY {hpick[0]}{' (FB)' if hedge_fb else ''}")
        self.pending = {"sig": dict(sig), "fill_ts": ts, "snap": snap,
                        "sell_symbol": sell_sym, "hedge_symbol": hpick[0],
                        "hedge_fallback": hedge_fb}
        # ── ENTRY_FAST_CONFIRM_20261109 ── LIVE: the margin pre-check runs NOW, during the waiting
        # minute, not at the boundary (it cost ~0.5–1 s there). Same check,
        # same fail-open semantics; its verdict rides on the snapshot.
        if snap.get("mode") == "LIVE" and snap.get("margin_guard") and self.executor is not None:
            try:
                lot = snap["lot_size"]
                snap["_margin_pre"] = bool(self._margin_ok(
                    sell_sym, snap["sell_lots"] * lot, hpick[0], snap["buy_lots"] * lot))
                write_audit_log(f"[{self._sid}][MARGIN][PRE] checked at signal time — "
                                f"{'ok' if snap['_margin_pre'] else 'SHORTFALL'}")
            except Exception as e:
                write_audit_log(f"[{self._sid}][MARGIN][PRE] failed ({e!r}) — re-checked at the boundary")

    def _sig_log(self, ts, sig, outcome):
        write_audit_log(f"[{self._sid}][SIG] ts={ts} trend={sig.get('side')} "
                        f"→ {outcome}")

    # ── ENTRY — fill at the boundary (paper parity / live sequencing) ─
    def _complete_pending(self, chain) -> None:
        pend, self.pending = self.pending, None
        sig = pend["sig"]
        ts = int(sig["ts"])
        snap = pend["snap"]
        sell_sym, hedge_sym = pend["sell_symbol"], pend["hedge_symbol"]
        fill_c = chain.candle(sell_sym, ts)
        hfill_c = chain.candle(hedge_sym, ts)
        if fill_c is None or hfill_c is None:      # backtest: fill None → skip
            self.diag["skipped_select"] += 1
            write_audit_log(f"[{self._sid}] fill candle missing "
                            f"(sell={fill_c is not None} hedge={hfill_c is not None}) "
                            f"— signal dropped (backtest parity)")
            return
        mode = snap["mode"]
        # ── TMA2_WEEKEND_KICKER_20261214 ── a LIVE kicker whose sale has not
        # finished: its contract is never traded from the other side meanwhile
        _k = self.kick
        if (mode == "LIVE" and _k and _k.get("mode") == "LIVE"
                and _k.get("symbol") in (sell_sym, hedge_sym)):
            self.diag["skipped_select"] += 1
            write_audit_log(f"[{self._sid}] signal dropped — {_k['symbol']} is still held by the "
                            f"weekend kicker (its sell has not filled)")
            record_alert("TMA2_KICKER_BLOCK",
                         f"{self._sid}: signal SKIPPED — {_k['symbol']} is still held by the weekend "
                         f"kicker, whose sell has not filled",
                         severity="warning", strategy_id=self._sid, mode="live")
            return
        lot = snap["lot_size"]
        sell_qty = snap["sell_lots"] * lot
        buy_qty = snap["buy_lots"] * lot
        smeta = chain.meta(sell_sym) or {}
        hmeta = chain.meta(hedge_sym) or {}

        if mode == "LIVE":
            if self.executor is None:
                self.diag["skipped_no_executor"] += 1
                write_audit_log(f"[{self._sid}] LIVE mode but no executor — "
                                f"entry skipped (fail closed)")
                record_alert("TMA_NO_EXECUTOR",
                             "TMA_V2: LIVE mode but broker executor missing — entry skipped",
                             severity="error", strategy_id=self._sid, mode="live")
                return
            self._live_block = None                # ── PAPER_FALLBACK_20261103 ──
            # ── OPEN_GUARD_20261217 ── still free at the boundary? (claimed at
            # the signal; re-claimed here) — refused → nothing is sent
            _og, _og_sym = _BT.open_claim_legs(self._sid, [(sell_sym, "SELL", sell_qty),
                                                           (hedge_sym, "BUY", buy_qty)], own=False)
            if _og:
                self.diag["skipped_select"] += 1
                write_audit_log(f"[{self._sid}] signal dropped at the boundary — {_og_sym}: {_og}")
                _BT.open_refused(self._sid, "OPEN", _og_sym, _og, where="signal dropped at the fill boundary",
                                 final=True)
                return
            # ── BROKER_TRUTH_20261114 ── reserve the two contracts before the
            # first order: other strategies treat them as shared until our
            # own group shows them.
            try:
                _BT.LEDGER.reserve(self._sid, {sell_sym: -int(sell_qty),
                                               hedge_sym: int(buy_qty)})
            except Exception:
                pass
            try:
                entered = self._enter_live(sig, snap, chain,
                                           sell_sym, hedge_sym, sell_qty, buy_qty,
                                           smeta, hmeta,
                                           model_sell=float(fill_c["close"]),
                                           model_hedge=float(hfill_c["close"]),
                                           hedge_fb=pend["hedge_fallback"])
            finally:
                try:
                    _BT.LEDGER.release(self._sid)
                    _BT.LEDGER.unclaim(self._sid, [sell_sym, hedge_sym])   # ── OPEN_GUARD_20261217 ──
                except Exception:
                    pass
            if not entered:
                # ── PAPER_FALLBACK_20261103 ── PAPER_LIVE: the paper book is a
                # twin of the LIVE rows, so a margin-refused LIVE entry used to
                # silence paper too (IC_V2, 2026-11-03). Paper has no margin:
                # enter PAPER-only, sized exactly like the twin would have been.
                if not (self._live_block in ("MARGIN", "NO_NEW_TRADES") and self._paper_fallback_allowed(snap)):
                    return
                _why = "on margin" if self._live_block == "MARGIN" else "by no new trades today"   # ── ACCOUNT_GUARD_20261224 ──
                s_q, b_q = self._twin_qtys(snap, sell_sym, hedge_sym, sell_qty, buy_qty)
                write_audit_log(f"[{self._sid}][PAPER_FALLBACK] LIVE refused {_why} — "
                                f"PAPER-only entry {sell_sym} x{s_q} + hedge {hedge_sym} x{b_q}")
                record_alert("TMA_MARGIN_BLOCK" if self._live_block == "MARGIN" else "NO_NEW_TRADES",
                             f"TMA_V2: LIVE entry blocked {_why} — the paper book trades "
                             f"this signal on its own (PAPER_LIVE)",
                             severity="warning", strategy_id=self._sid, mode="live")
                self._enter_paper(sig, snap, sell_sym, hedge_sym, s_q, b_q, smeta, hmeta,
                                  sell_fill=float(fill_c["close"]),
                                  hedge_fill=float(hfill_c["close"]),
                                  hedge_fb=pend["hedge_fallback"])
        else:
            self._enter_paper(sig, snap, sell_sym, hedge_sym,
                              sell_qty, buy_qty, smeta, hmeta,
                              sell_fill=float(fill_c["close"]),
                              hedge_fill=float(hfill_c["close"]),
                              hedge_fb=pend["hedge_fallback"])
        self.taken_today += 1
        self.diag["signals_taken"] += 1

    # ── PAPER_FALLBACK_20261103 BEGIN ──
    def _paper_fallback_allowed(self, snap) -> bool:
        """Only when the strategy runs PAPER_LIVE (clean read)."""
        if str(snap.get("exec_mode") or "").upper() != "PAPER_LIVE":
            return False
        try:
            from app.risk.execution_modes import shadow_active
            return bool(shadow_active(self._sid))
        except Exception:
            return False

    def _twin_qtys(self, snap, sell_sym, hedge_sym, sell_qty, buy_qty):
        """The quantities the paper twins of these two legs would have carried."""
        lot = max(1, int(snap.get("lot_size") or 65))
        out = []
        for tc, sym, q in (("SELL", sell_sym, sell_qty), ("BUY", hedge_sym, buy_qty)):
            try:
                from app.trading.paper_lots import resolve_twin_lots
                tl, _ = resolve_twin_lots(self._sid, max(1, int(q) // lot), symbol=sym, trade_class=tc)
                out.append(max(1, int(tl)) * lot)
            except Exception as e:
                write_audit_log(f"[{self._sid}][PAPER_FALLBACK][SIZE_ERR] {tc}: {e!r} — live size")
                out.append(int(q))
        return out[0], out[1]
    # ── PAPER_FALLBACK_20261103 END ──

    def _mk_group_id(self) -> str:
        return f"TMA-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}"

    def _build_group(self, *, sig, snap, mode, sell_sym, hedge_sym,
                     sell_qty, buy_qty, smeta, hmeta, sell_entry,
                     hedge_entry, hedge_fb, entry_order_id=None,
                     hedge_order_id=None) -> Dict:
        ts = int(sig["ts"])
        sl_level, tp_level = sltp_levels(sell_entry, snap["sl_pct"],
                                         snap["tp_pct"], snap["sl_unit"],
                                         snap["tp_unit"])
        gid = self._mk_group_id()
        pos = new_position(entry_ts=ts, entry_price=sell_entry,
                           sl_price=sl_level, tp_price=tp_level)
        group = {
            # ── E1/E2 ── the stack condition travels ON THE GROUP: sig is
            # only in scope here, and _persist_entry / adoption both need it.
            "cond": str(sig.get("cond") or "E1"),
            "group_id": gid, "mode": mode, "trend_side": sig["side"],
            "sig_ts": ts, "trade_mode": snap["trade_mode"],
            "cut_neg_mtm_eod": snap["cut_neg_mtm_eod"],
            "expiry": smeta.get("expiry"),
            "sell": {"symbol": sell_sym, "qty": sell_qty,
                     "token": smeta.get("token"), "strike": smeta.get("strike"),
                     "side": ("PE" if sig["side"] == "CE" else "CE"),
                     "entry": sell_entry, "sl": sl_level, "tp": tp_level,
                     "db_id": None, "gtt_id": None,
                     "order_id": entry_order_id},
            "hedge": {"symbol": hedge_sym, "qty": buy_qty,
                      "token": hmeta.get("token"), "strike": hmeta.get("strike"),
                      "side": ("PE" if sig["side"] == "CE" else "CE"),
                      "entry": hedge_entry, "db_id": None,
                      "order_id": hedge_order_id, "fallback": hedge_fb},
            "pos": pos,
            "xh_pct": float((snap.get("tr") or {}).get("hold", 0) or 0),   # ── TMA2_TREND_RULES_20261211 ──
        }
        return group

    def _persist_entry(self, group: Dict) -> None:
        g = group
        common = dict(group_id=g["group_id"], mode=g["mode"],
                      trend_side=g["trend_side"], expiry=g["expiry"],
                      entry_ts=g["sig_ts"] + 60,      # fill-candle completion stamp
                      condition=str(g.get("cond") or "E1"))   # ── E1/E2 ──
        g["sell"]["db_id"] = self.repo.insert_leg({
            **common, "direction": "SELL",
            "tradingsymbol": g["sell"]["symbol"], "token": g["sell"]["token"],
            "instrument_type": g["sell"]["side"], "strike": g["sell"]["strike"],
            "qty": g["sell"]["qty"], "entry_price": round(g["sell"]["entry"], 2),
            "sl": (round(g["sell"]["sl"], 2) if g["sell"]["sl"] is not None else None),
            "tp": (round(g["sell"]["tp"], 2) if g["sell"]["tp"] is not None else None),
            "entry_order_id": g["sell"].get("order_id"),
            "sell_gtt_id": g["sell"].get("gtt_id"),
        })
        g["hedge"]["db_id"] = self.repo.insert_leg({
            **common, "direction": "BUY",
            "tradingsymbol": g["hedge"]["symbol"], "token": g["hedge"]["token"],
            "instrument_type": g["hedge"]["side"], "strike": g["hedge"]["strike"],
            "qty": g["hedge"]["qty"],
            "entry_price": round(g["hedge"]["entry"], 2),
            "sl": None, "tp": None,
            "entry_order_id": g["hedge"].get("order_id"),
        })
        try:   # ── TMA_TG_NOTIFY ──
            notify_trade_entry({
                "strategy_id": self._sid, "mode": g["mode"].lower(),
                "symbol": g["sell"]["symbol"], "side": g["sell"]["side"],
                "entry_price": round(g["sell"]["entry"], 2),
                "quantity": g["sell"]["qty"], "sl": g["sell"]["sl"],
                "tp": g["sell"]["tp"], "trade_direction": "SHORT",
                "note": (f"credit spread · hedge BUY {g['hedge']['symbol']} "
                         f"@{g['hedge']['entry']:.2f} x{g['hedge']['qty']}"
                         + (" (cheapest-real fallback)" if g["hedge"]["fallback"] else "")),
            })
        except Exception:
            pass
        write_audit_log(f"[{self._sid}][ENTER][{g['mode']}] group={g['group_id']} "
                        f"SELL {g['sell']['symbol']} @{g['sell']['entry']:.2f} "
                        f"x{g['sell']['qty']} sl={g['sell']['sl']} tp={g['sell']['tp']} "
                        f"| BUY {g['hedge']['symbol']} @{g['hedge']['entry']:.2f} "
                        f"x{g['hedge']['qty']} expiry={g['expiry']}")

    def _enter_paper(self, sig, snap, sell_sym, hedge_sym, sell_qty, buy_qty,
                     smeta, hmeta, *, sell_fill, hedge_fill, hedge_fb) -> None:
        self.group = self._build_group(
            sig=sig, snap=snap, mode="PAPER", sell_sym=sell_sym,
            hedge_sym=hedge_sym, sell_qty=sell_qty, buy_qty=buy_qty,
            smeta=smeta, hmeta=hmeta, sell_entry=sell_fill,
            hedge_entry=hedge_fill, hedge_fb=hedge_fb)
        self._exiting = False
        self._defer_to_gtt = False
        self._persist_entry(self.group)

    # ── LIVE entry: margin guard → BUY first → SELL confirm → GTT ────
    # ── BROKER_TRUTH_20261114 BEGIN ──
    def _ledger_view(self) -> Dict[str, int]:
        """LIVE legs held now ({symbol: signed qty}); over-reports on purpose
        (both legs stay listed until the group is finished)."""
        out: Dict[str, int] = {}
        _k = getattr(self, "kick", None)   # ── TMA2_WEEKEND_KICKER_20261214 ── the kicker's long
        if _k and _k.get("mode") == "LIVE":
            out[_k["symbol"]] = int(_k["qty"])
        g = self.group
        if not g or g.get("mode") != "LIVE":
            return out
        sq = int((g.get("sell") or {}).get("qty") or 0)
        if sq:
            out[g["sell"]["symbol"]] = -sq
        hq = int((g.get("hedge") or {}).get("qty") or 0)
        if hq:
            hs = g["hedge"]["symbol"]
            out[hs] = out.get(hs, 0) + hq
        return out

    # ── BROKER_TRUTH_20261114 END ──

    def _stuck_stops(self) -> Dict[str, str]:
        """── LATE_STOPS_20270102 ── (DEF-486) {GTT id: contract}: the stop order that a forced close had to leave at the broker. It goes on the list
        (_gtt_kill) only when the whole trade is finished, and the bought leg may find no buyer for long. The account guard asks here
        until then. The stop order of a trade that is not being closed is no such order, nor one that has fired as its exit (the monitor
        takes its number away first). Only reads: no lock, no call to the broker."""
        g, out = self.group, {}
        if g and g.get("mode") == "LIVE" and g.get("exit_state") and g["sell"].get("gtt_id"):
            out[str(g["sell"]["gtt_id"])] = g["sell"]["symbol"]
        return out

    def _enter_live(self, sig, snap, chain, sell_sym, hedge_sym, sell_qty,
                    buy_qty, smeta, hmeta, *, model_sell, model_hedge,
                    hedge_fb) -> bool:
        if _AG.refuse(self._sid, "this trade"):          # ── ACCOUNT_GUARD_20261224 ── (TD-338) before any order
            self._live_block = "NO_NEW_TRADES"
            return False
        # margin pre-check (spec ×1.25; IC advisory-fail-open semantics)
        _pre = snap.get("_margin_pre")                      # ── ENTRY_FAST_CONFIRM_20261109 ── checked at signal time
        if snap["margin_guard"] and not (_pre if _pre is not None else self._margin_ok(
                sell_sym, sell_qty, hedge_sym, buy_qty)):
            self.diag["skipped_margin"] += 1
            self._live_block = "MARGIN"            # ── PAPER_FALLBACK_20261103 ──
            record_alert("TMA_MARGIN_BLOCK",
                         "TMA_V2 entry blocked: margin shortfall (< required × 1.25)",
                         severity="error", strategy_id=self._sid, mode="live")
            try:
                notify_critical({"message": "TMA_V2: entry SKIPPED — available "
                                            "margin below required × 1.25.",
                                 "severity": "warning"})
            except Exception:
                pass
            return False

        # 1) BUY hedge FIRST; fill CONFIRMED before any SELL exists.
        try:
            # ── WING_FAST_FILL_20261111 ── ask + max(₹1, 20%) (was LTP + 1%)
            h_oid, h_lim = place_wing(self.executor, hedge_sym,
                                      int(hmeta.get("token") or 0), buy_qty)
        except Exception as e:
            write_audit_log(f"[{self._sid}][LIVE][HEDGE_PLACE_FAIL] {e} — no entry")
            return False
        # ── WING_FAST_FILL_20261111 ── re-priced off a fresh ask every 2 s
        # (was: no re-price, up to 45 s while the SELL waited)
        _wr = confirm_wing(self.executor, h_oid, hedge_sym, cap_s=_ENTRY_FILL_CAP_S,
                           start_px=h_lim, poll_s=_ENTRY_FILL_POLL_S,
                           log=write_audit_log, sleep=self._sleep, clock=self._clock)
        h_fill = float(_wr.avg_price or 0.0) if _wr.outcome == "FILLED" else None
        if h_fill is None:
            # ── EXIT_STATE_MACHINE_20261026 ── cancel AND confirm: a cancel
            # that loses the race to a fill must not leave an untracked long.
            r = self._cancel_and_settle(h_oid, hedge_sym, "BUY")
            if r.outcome == "FILLED" or (r.outcome == "DEAD" and r.filled_qty > 0):
                h_fill = r.avg_price
                if r.filled_qty and r.filled_qty < buy_qty:
                    write_audit_log(f"[{self._sid}][LIVE][HEDGE_PARTIAL] {hedge_sym} "
                                    f"{r.filled_qty}/{buy_qty} — sizing SELL to match")
                    buy_qty = sell_qty = int(r.filled_qty)
                else:
                    write_audit_log(f"[{self._sid}][LIVE][HEDGE_LATE_FILL] order={h_oid} "
                                    f"filled @{h_fill} during cancel — continuing entry")
            elif r.outcome == "UNRESOLVED":
                self._entry_unresolved(h_oid, hedge_sym, "hedge BUY", None)
                return False
            else:
                write_audit_log(f"[{self._sid}][LIVE][HEDGE_DEAD] order={h_oid} — no entry")
                record_alert("TMA2_ENTRY_FAIL", "TMA_V2: hedge BUY never filled — no entry",
                             severity="warning", strategy_id=self._sid, mode="live")
                return False

        # 2) SELL leg; rejection after hedge fill → immediate hedge unwind.
        try:
            s_oid, s_limit, _ = self.executor.place_sell_entry(
                symbol=sell_sym, token=int(smeta.get("token") or 0), qty=sell_qty)
        except Exception as e:
            if _NA.unknown(e):                 # ── NO_ANSWER_20261228 ── (DEF-369) the short may exist: the hedge covers it
                self._entry_unresolved("(no number)", sell_sym, "SELL entry", hedge_sym)
                return False
            write_audit_log(f"[{self._sid}][LIVE][SELL_PLACE_FAIL] {e} — unwinding hedge")
            self._unwind_hedge(hedge_sym, buy_qty, h_fill,
                               cond=str(sig.get("cond") or "E1"))
            return False
        s_fill = self._confirm_fill(s_oid)
        if s_fill is None:
            r = self._cancel_and_settle(s_oid, sell_sym, "SELL")
            if r.outcome == "FILLED" or (r.outcome == "DEAD" and r.filled_qty > 0):
                # Filled (fully, or partially before the cancel): the short
                # EXISTS — track it. Hedge qty >= short qty keeps it covered.
                s_fill = r.avg_price
                if r.filled_qty and r.filled_qty < sell_qty:
                    write_audit_log(f"[{self._sid}][LIVE][SELL_PARTIAL] {sell_sym} "
                                    f"{r.filled_qty}/{sell_qty} — tracking the "
                                    f"partial short (hedge x{buy_qty} covers it)")
                    sell_qty = int(r.filled_qty)
                else:
                    write_audit_log(f"[{self._sid}][LIVE][SELL_LATE_FILL] order={s_oid} "
                                    f"filled @{s_fill} during cancel — tracking it")
            elif r.outcome == "UNRESOLVED":
                # The short may exist: keep the hedge (it covers it) and page.
                self._entry_unresolved(s_oid, sell_sym, "SELL entry", hedge_sym)
                return False
            else:
                write_audit_log(f"[{self._sid}][LIVE][SELL_DEAD] order={s_oid} — unwinding hedge")
                self._unwind_hedge(hedge_sym, buy_qty, h_fill,
                                   cond=str(sig.get("cond") or "E1"))
                return False

        # 3) group + SL GTT off the ACTUAL SELL fill (backtest computes
        #    levels off the entry premium = the fill — same anchor).
        self.group = self._build_group(
            sig=sig, snap=snap, mode="LIVE", sell_sym=sell_sym,
            hedge_sym=hedge_sym, sell_qty=sell_qty, buy_qty=buy_qty,
            smeta=smeta, hmeta=hmeta,
            sell_entry=(s_fill if s_fill > 0 else float(s_limit or model_sell)),
            hedge_entry=(h_fill if h_fill > 0 else model_hedge),
            hedge_fb=hedge_fb, entry_order_id=s_oid, hedge_order_id=h_oid)
        self._exiting = False
        self._defer_to_gtt = False
        g = self.group
        if g["sell"]["sl"] is not None:
            try:
                gid = self.executor.place_gtt_sl_only_short(
                    symbol=sell_sym, qty=sell_qty, sl_price=g["sell"]["sl"],
                    limit_buffer=1.0 + max(0.3, snap.get(
                        "gtt_limit_buffer_pct", _GTT_LIMIT_BUFFER_PCT)) / 100.0)
                if gid:
                    g["sell"]["gtt_id"] = str(gid)
            except Exception as e:
                write_audit_log(f"[{self._sid}][LIVE][GTT_FAIL] {e} — "
                                f"candle monitor is sole SL protection")
                record_alert("TMA_GTT_FAIL",
                             f"{sell_sym} SL GTT failed — app-monitored SL only",
                             severity="error", strategy_id=self._sid,
                             symbol=sell_sym, mode="live")
        self._persist_entry(g)
        if g["sell"]["gtt_id"] and g["sell"]["db_id"]:
            self.repo.update_leg(g["sell"]["db_id"],
                                 sell_gtt_id=g["sell"]["gtt_id"])
        return True

    def _unwind_hedge(self, hedge_sym: str, qty: int, entry_fill: float,
                      cond: str = "E1") -> None:
        """SELL rejected AFTER the hedge filled: flatten the hedge NOW and
        say so loudly (spec). Records an UNWIND row pair for the audit trail
        (hedge only — the SELL never existed)."""
        self.diag["unwinds"] += 1
        exit_px = entry_fill
        t_unwind = int(time.time())          # ── FILL_TRUTH_TMA_20261102 ──
        # ── EXIT_STATE_MACHINE_20261026 ── the unwind is DRIVEN (re-peg,
        # cancel, confirm). If it does not fill, the hedge is NOT booked as
        # unwound: the alert says it is still open.
        flat = False
        t = None                               # ── NO_ANSWER_20261228 ──
        try:
            with _NA.last_try() as t:          # ── NO_ANSWER_20261228 ── nobody tries this sale again
                oid = self.executor.place_market_sell(hedge_sym, qty)
            r = self._drive(str(oid), hedge_sym, "SELL")
            if r.filled and r.avg_price > 0:
                exit_px, flat = r.avg_price, True
            elif r.outcome == "DEAD":
                n = self._net_qty(hedge_sym)
                flat = n is not None and n <= 0
                if flat:
                    exit_px = (r.avg_price or self._last_fill_px(
                                   hedge_sym, "SELL", not_before=t_unwind - 120)
                               or entry_fill)
        except Exception as e:
            write_audit_log(f"[{self._sid}][UNWIND][ORDER_FAIL] {hedge_sym} {e} "
                            f"— POSITION MAY BE LIVE, intervene manually")
            if t is not None and t.gone:       # ── NO_ANSWER_20261228 ── sold by hand while the app waited for the answer
                flat = True
                exit_px = self._last_fill_px(hedge_sym, "SELL", not_before=t_unwind - 120) or entry_fill
        if not flat:
            msg = (f"{self._sid}: SELL entry FAILED after the hedge filled, and "
                   f"the hedge unwind did NOT fill — {hedge_sym} x{qty} LONG IS "
                   f"STILL OPEN. SELL it manually in Kite (check Orders → Open "
                   f"first).")
            if t is not None and t.unsure:     # ── NO_ANSWER_20261228 ── never "sell x65" when some of it may be sold
                msg = (f"{self._sid}: SELL entry FAILED after the hedge filled, and the hedge unwind is NOT confirmed — {hedge_sym} x{qty} LONG "
                       f"may still be open, all of it or a part. Look under Orders and Positions in Kite, and sell there only what is still open.")
            write_audit_log(f"[{self._sid}][UNWIND][NOT_FILLED] {hedge_sym} x{qty}")
            record_alert("TMA_UNWIND_FAIL", msg, severity="error",
                         strategy_id=self._sid, mode="live", symbol=hedge_sym)
            try:
                notify_critical({"message": msg, "severity": "error"})
            except Exception:
                pass
            return
        gid = self._mk_group_id()
        db_id = self.repo.insert_leg({
            "group_id": gid, "mode": "LIVE", "direction": "BUY",
            "tradingsymbol": hedge_sym, "qty": qty,
            "entry_ts": int(time.time()), "entry_price": round(entry_fill, 2),
            "condition": str(cond or "E1"),   # ── E1/E2 ── from the signal
            "status": "OPEN"})
        if db_id:
            gross, charges, net = leg_net("BUY", entry_fill, exit_px,
                                          max(1, qty // 65))
            self.repo.close_leg(db_id, exit_ts=int(time.time()),
                                exit_price=exit_px, exit_reason="UNWIND",
                                ambiguous=False, pnl=gross, charges=charges,
                                net_pnl=net)
        record_alert("TMA_UNWOUND",
                     f"TMA_V2: SELL leg rejected after hedge fill — hedge "
                     f"{hedge_sym} unwound @{exit_px:.2f}",
                     severity="error", strategy_id=self._sid, mode="live")
        try:
            notify_critical({"message": f"TMA_V2: SELL entry FAILED after the "
                                        f"hedge filled. Hedge {hedge_sym} x{qty} "
                                        f"unwound @{exit_px:.2f}. No entry.",
                             "severity": "error"})
        except Exception:
            pass

    def _cancel_and_settle(self, order_id, symbol: str, side: str):
        """Entry order timed out: cancel it and CONFIRM the outcome (no re-peg
        — entry pricing is the TSG_ENTRY_REPEG doctrine's job, not this)."""
        return drive_exit_order(self.executor, str(order_id), symbol=symbol,
                                side=side, chase_s=0, log=write_audit_log,
                                sleep=self._sleep, clock=self._clock)

    def _entry_unresolved(self, oid, symbol: str, what: str,
                          keep_hedge: Optional[str]) -> None:
        msg = (f"{self._sid}: {what} order {oid} on {symbol} could not be "
               f"confirmed filled OR cancelled — it may still be working. "
               f"Check Kite Orders → Open and Positions NOW."
               + (f" Hedge {keep_hedge} was KEPT because the short may exist."
                  if keep_hedge else " No SELL was placed."))
        write_audit_log(f"[{self._sid}][LIVE][ENTRY_UNRESOLVED] {what} order={oid}")
        record_alert("TMA2_ENTRY_UNRESOLVED", msg, severity="error",
                     strategy_id=self._sid, mode="live", symbol=symbol)
        try:
            notify_critical({"message": msg, "severity": "error"})
        except Exception:
            pass

    def _confirm_fill(self, order_id) -> Optional[float]:
        """IC's synchronous confirm: avg_price on COMPLETE; None on DEAD or
        timeout."""
        if not order_id:
            return None
        deadline = time.time() + _ENTRY_FILL_CAP_S
        while time.time() < deadline:
            try:
                info = self.executor.get_order_fill(order_id) or {}
            except Exception as e:
                write_audit_log(f"[{self._sid}][FILL_POLL_ERR] {order_id} {e}")
                info = {}
            status = (info.get("status") or "").upper()
            if status == "COMPLETE":
                return float(info.get("avg_price") or 0.0)
            if status in _DEAD_ORDER_STATUSES:
                return None
            time.sleep(_ENTRY_FILL_POLL_S)
        return None

    def _margin_ok(self, sell_sym, sell_qty, hedge_sym, buy_qty) -> bool:
        """required/available from the executor's basket-margin call — the
        same Zerodha engine behind /api/backtest/margin-estimate. ADVISORY-
        FAIL-OPEN (IC D8): can't-compute ≠ shortfall. Block only a CONFIRMED
        available < required × MARGIN_BUFFER."""
        fn = getattr(self.executor, "get_basket_margin", None)
        if fn is None:
            write_audit_log(f"[{self._sid}][MARGIN] get_basket_margin "
                            f"unavailable — proceeding (fail open)")
            return True
        try:
            basket = [{"symbol": hedge_sym, "qty": buy_qty,
                       "transaction_type": "BUY"},
                      {"symbol": sell_sym, "qty": sell_qty,
                       "transaction_type": "SELL"}]
            res = fn(basket) or {}
            required = float(res.get("required") or 0.0)
            available = float(res.get("available") or 0.0)
            if required > 0 and available > 0 \
                    and available < required * MARGIN_BUFFER:
                write_audit_log(f"[{self._sid}][MARGIN][BLOCK] "
                                f"required={required:.0f} ×{MARGIN_BUFFER} "
                                f"> available={available:.0f}")
                return False
            return True
        except Exception as e:
            write_audit_log(f"[{self._sid}][MARGIN][ERR] {e} — proceeding (fail open)")
            return True

    # ── PER-MINUTE MONITORING (coordinator ordering: this runs FIRST) ─
    def on_minute(self, ts: int, spot_candle: Optional[dict], chain,
                  xover_fn=None) -> None:
        """── TMA2_WEEKEND_KICKER_20261214 ── the minute, in order: the weekend
        kicker's sale (so its contract is flat before any new entry), the
        spread's own minute (_on_minute_core — unchanged), then the kicker's
        staging / buy, which reads the spread as that minute left it."""
        if self.disabled:
            return
        self._wk_chain = chain
        self._wk_step("exit", ts, chain)
        self._on_minute_core(ts, spot_candle, chain, xover_fn=xover_fn)
        self._wk_step("entry", ts, chain)

    def _on_minute_core(self, ts: int, spot_candle: Optional[dict], chain,
                        xover_fn=None) -> None:
        """xover_fn(trend_side, after_ts)->ts|None is injected by the
        coordinator (signal engine's xover_ts_for — same indicator stream
        as the signals)."""
        if self.disabled:
            return
        self._roll_day(ts)
        self._gtt_kill_retry()          # ── GTT_KILL_LIST_20261115 ── any minute, any hour

        # ── SESSION_GATE BEGIN ── (2026-07-21 incident — FIRST statement
        # after the disabled check, deliberately: nothing in this method may
        # act outside market hours.)
        # The tick engine's boundary timer runs 24x7, so on_minute fires all
        # night and all weekend. Every one of those minutes has no candle
        # (the market is shut), so the gap streak climbed unbounded from
        # 15:30 to 09:15 — the 08:08 and 09:08 "socket suspect" alerts were
        # emitted at times when NIFTY options do not trade. At 09:15 the LTP
        # backstop then read a stale overnight LTP and booked a positional
        # carry as SL. The market never traded there during the guarded
        # window; the exit was manufactured by our own dead-stream logic.
        # 15:30 is the outer bound and 15:25 (EOD) sits inside it, so the
        # square-off paths below are unaffected.
        #
        # ── CAS_NOTE (2026-08-03) — DO NOT CHANGE 15:30 TO 15:40 ──────────
        # From 2026-08-03 the NFO segment closes at 15:40, NOT 15:30. It is
        # tempting to bump the bound below to (15*60+40) for "correctness".
        # DO NOT. This gate exists to stop the LTP backstop from manufacturing
        # an SL off a stale spot read (the 2026-07-21 incident described above),
        # and the CAS rollout makes the 15:35–15:40 window a SECOND legitimate
        # spot-silence period: NIFTY constituents stop continuous trading at
        # 15:15, the index goes indicative through the auction, and after CAS
        # matching (~15:35) the index is expected to stop updating entirely
        # while options keep trading to 15:40.
        #
        # Extending this bound to 15:40 would therefore let _sold_gap_streak
        # accumulate on a spot feed that is CORRECTLY silent, with the LTP
        # backstop still armed — reproducing the exact 2026-07-21 false-SL
        # failure at the other end of the day.
        #
        # Correct bound for SPOT-derived staleness logic is 15:15 (CAS start)
        # or 15:30. Correct bound for OPTION-LTP-driven logic is 15:40. Two
        # clocks, never one — see app/utils/market_hours.py
        # (is_spot_continuous_session vs is_market_open).
        #
        # 15:30 is kept (not tightened to 15:15) because TMA's exit_min is
        # 15:25 and must stay INSIDE this gate. Tightening to 15:15 would put
        # the EOD square-off outside the gate and silently disable it.
        # ── CAS_NOTE END ─────────────────────────────────────────────────
        _dk_gate = ist_day_start(ts)
        _mins = (ts - _dk_gate) // 60
        _weekday = datetime.utcfromtimestamp(ts + 5 * 3600 + 30 * 60).weekday() < 5
        if not (_weekday and (9 * 60 + 15) <= _mins <= (15 * 60 + 30)):
            self._sold_gap_streak = 0        # never accumulate off-hours
            self._gap_alerted = False
            self.diag["sold_gap_streak"] = 0
            return
        # ── SESSION_GATE END ──

        eod = self._eod_ts(ts)

        # pending fill completion (two-phase entry)
        if self.pending is not None:
            if ts >= eod:
                self.pending = None            # never fill at/after EOD
            elif ts >= self.pending["fill_ts"]:
                self._complete_pending(chain)
        try:
            self._recon_tick(ts)                 # ── BROKER_RECON_20261026 ──
        except Exception as e:
            write_audit_log(f"[{self._sid}][RECON][ERR] {e!r}")
        g = self.group
        if not g or self._exiting:
            return
        # ── EXIT_STATE_MACHINE_20261026 ── a LIVE exit that could not finish
        # is retried FIRST, every minute, before any SL/TP evaluation.
        if g.get("exit_state"):
            self._exit_group(None, forced=True)
            return

        positional = g["trade_mode"] == "POSITIONAL"
        expiry_today = (g.get("expiry") == self._today_iso(ts))
        hard_today = (not positional) or expiry_today
        dk = ist_day_start(ts)

        # ── NEG_MTM_EOD_CUT arming — positional only, re-arms daily on
        # days with no hard close (runner convention).
        if positional and g["cut_neg_mtm_eod"] and not hard_today \
                and self._mtm_armed_day != dk:
            self._mtm_armed_day = dk
            g["pos"]["mtm_pending"] = True
            g["pos"]["mtm_cut_ts"] = eod

        # hard close boundary (EOD daily / expiry-day close)
        if hard_today and ts >= eod:
            self._exit_group(hard_close(g["pos"], "EOD"), forced=True)
            return
        # data-gap MTM fallback at the boundary (engine post-loop check)
        if positional and not hard_today and ts >= eod \
                and g["pos"].get("mtm_pending"):
            r = mtm_cut_after_data_gap(g["pos"])
            g["pos"]["mtm_pending"] = False
            if r is not None:
                self._exit_group(r, forced=True)
            return

        # ── CARRY_WARMUP BEGIN ── (D-carry)
        # On a CARRIED day the first minute of the session is the gap-open
        # auction print: wildest candle of the day, routinely spiking through
        # a stop that the rest of the minute retraces. A position that
        # survived the night is not exited on that candle — monitoring
        # starts at 09:16. Applies ONLY to carried positions (entered on an
        # earlier day); a position entered today already starts mid-session.
        entered_today = (ist_day_start(g["sig_ts"]) == dk)
        if (not entered_today) and _mins <= (9 * 60 + 15):
            self.diag["carry_first_candle_skipped"] += 1
            write_audit_log(f"[{self._sid}][CARRY] first session candle skipped "
                            f"for carried group {g['group_id']} — monitoring "
                            f"resumes 09:16 (gap-open auction ignored)")
            return
        # ── CARRY_WARMUP END ──

        oc = chain.candle(g["sell"]["symbol"], ts)
        # ── TMA_LTP_BACKSTOP BEGIN ──
        # A missing candle is parity-faithful in the BACKTEST (the corpus
        # gap is real market silence). LIVE, a persistent gap on a near-ATM
        # sold strike means OUR socket starved — the market kept trading.
        # Track the streak LOUDLY, and guard SL/TP off the MAIN feed's LTP
        # (independent socket) so a dead stream can never again hold a
        # breached stop open. Level-fill convention; candle path stays the
        # primary, untouched, whenever candles flow.
        if oc is None:
            self._watch_gap_start(g, ts)         # ── OUTAGE_CATCHUP_20261224 ──
            self._sold_gap_streak += 1
            self.diag["sold_candle_gaps"] += 1
            self.diag["sold_gap_streak"] = self._sold_gap_streak
            if self._sold_gap_streak >= 3 and not self._gap_alerted:
                self._gap_alerted = True
                write_audit_log(f"[{self._sid}][GAP] sold-leg candle missing "
                                f"{self._sold_gap_streak} consecutive min "
                                f"({g['sell']['symbol']}) — TMA socket suspect; "
                                f"LTP backstop guarding SL/TP")
                record_alert("TMA_CANDLE_GAP",
                             f"TMA_V2: no candles for {g['sell']['symbol']} for "
                             f"{self._sold_gap_streak} min — own socket suspect; "
                             f"SL/TP guarded via main-feed LTP",
                             severity="warning", strategy_id=self._sid,
                             symbol=g["sell"]["symbol"])
            # Freshness is the whole safety property here: a 10-second-old
            # tick is evidence, an overnight one is a trap (2026-07-21).
            ltp = self._fresh_main_ltp(g["sell"]["symbol"], max_age_s=20)
            if ltp is not None:
                sl, tp = g["sell"].get("sl"), g["sell"].get("tp")
                res = None
                if sl is not None and ltp >= float(sl):
                    res = {"exit_ts": ts, "exit_price": float(sl),
                           "exit_reason": "SL", "ambiguous": False}
                elif tp is not None and ltp <= float(tp):
                    res = {"exit_ts": ts, "exit_price": float(tp),
                           "exit_reason": "TP", "ambiguous": False}
                if res is not None:
                    self.diag["ltp_backstop_exits"] += 1
                    write_audit_log(f"[{self._sid}][BACKSTOP_LTP] candle gap + "
                                    f"main-feed ltp={ltp:.2f} breaches "
                                    f"{res['exit_reason']} — exiting at level")
                    if res["exit_reason"] == "SL" and g["mode"] == "LIVE":
                        self._live_sl_detected(res)
                    else:
                        self._exit_group(res, forced=False)
            return
        self._sold_gap_streak = 0
        self._gap_alerted = False
        self.diag["sold_gap_streak"] = 0
        self.diag["last_sold_candle_ts"] = ts
        # ── TMA_LTP_BACKSTOP END ──
        if self._gap_owed(g, ts):                # ── OUTAGE_CATCHUP_20261224 ── the missed minutes come
            return                               # first: gap_catch_up(), later in this same minute
        res = step_candle(g["pos"], oc, self._xover_ts(g, dk, xover_fn))
        if res is None:
            return
        if res["exit_reason"] == "XOVER" and self._xover_hold(g, res):
            return
        if res["exit_reason"] == "SL" and g["mode"] == "LIVE":
            self._live_sl_detected(res)
            return
        self._exit_group(res, forced=(res["exit_reason"] == "MTM_CUT"))

    @staticmethod
    def _xover_ts(g: Dict, dk: int, xover_fn) -> Optional[int]:
        after = g["sig_ts"] if ist_day_start(g["sig_ts"]) == dk \
            else dk + (9 * 60 + 15) * 60        # carried day: session0 (runner)
        if int(g.get("xh_after") or 0) > after:   # ── TMA2_TREND_RULES_20261211 ── XH
            after = int(g["xh_after"])
        return xover_fn(g["trend_side"], after) if xover_fn else None

    # ── OUTAGE_CATCHUP_20261224 BEGIN ── (DEF-264)
    # 2026-12-24: no candles 11:09–11:48. The paper stop was crossed at 11:27,
    # the price was back below it at 11:48, and the trade ran on until 13:24.
    # When the sold leg's candles return, a PAPER position first walks the
    # missed minutes (Kite's 1m candles, in order, the same step_candle) and
    # only then the current one. LIVE is untouched: its stop rests at the
    # broker, and an order can not be placed in the past.
    GAP_TRIES = 5                   # one a minute; then the current candle decides alone

    def _watch_gap_start(self, g: Dict, ts: int) -> None:
        w = self._watch
        if w is None or w[0] != g["group_id"] or ist_day_start(w[1]) != ist_day_start(ts):
            self._watch = (g["group_id"], ts - 60)

    def _gap_owed(self, g: Dict, ts: int) -> bool:
        """A sold-leg candle is here. True = minutes before it were missed and
        are not looked at yet (the caller leaves this candle to gap_catch_up)."""
        gid, w = g["group_id"], self._watch
        if self._gap is not None and self._gap["gid"] != gid:
            self._gap = None
        if g["mode"] == "LIVE" or self._gap_fn is None:
            return False
        if self._gap is not None:
            return True
        if w is None or w[0] != gid or ts - w[1] <= 60 or ist_day_start(w[1]) != ist_day_start(ts):
            self._watch = (gid, ts)
            return False
        self._gap = {"gid": gid, "from": w[1] + 60, "tries": 0}
        return True

    def gap_catch_up(self, ts: int, chain, xover_fn=None, *, ready: bool = True) -> None:
        """Called by the coordinator once a minute, after the indicators were
        rebuilt (`ready`) and before this minute's signals."""
        gap, g = self._gap, self.group
        if gap is None:
            return
        if not g or g["group_id"] != gap["gid"] or self._exiting:
            self._gap = None
            return
        gap["tries"] += 1
        last_try = gap["tries"] >= self.GAP_TRIES
        if not ready and not last_try:
            return
        lo, why, rows, upto = int(gap["from"]), "no candles from Kite", {}, 0
        try:                                     # one minute more than missed: a minute nobody traded in
            got = self._gap_fn(g["sell"], lo - 60, ts) or []      # is empty, and that is an answer too
            upto = max((int(c["ts"]) for c in got), default=0)
            rows = {int(c["ts"]): c for c in got if lo <= int(c["ts"]) < ts}
        except Exception as e:
            why = repr(e)
        if upto < ts - 180 and not last_try:
            return                               # Kite not back, or a few minutes behind: next minute
        span = f"{(lo + 19800) % 86400 // 3600:02d}:{(lo + 19800) % 3600 // 60:02d}–" \
               f"{(ts + 19800) % 86400 // 3600:02d}:{(ts + 19800) % 3600 // 60:02d}"
        self._gap, self._watch = None, (g["group_id"], ts)
        if not upto:
            write_audit_log(f"[{self._sid}][GAP][CATCHUP] {span}: {why} — the missed minutes are NOT checked")
            record_alert("TMA_GAP_UNCHECKED",
                         f"{self._sid}: the prices of {span} could not be fetched, so a stop or target the "
                         f"PAPER trade {g['sell']['symbol']} passed in that time is not booked.",
                         severity="warning", strategy_id=self._sid, symbol=g["sell"]["symbol"])
        dk, n = ist_day_start(ts), 0
        for t in range(lo, int(ts) + 60, 60):
            c = rows.get(t) or chain.candle(g["sell"]["symbol"], t)
            if not c:
                continue
            n += 1
            res = step_candle(g["pos"], c, self._xover_ts(g, dk, xover_fn))
            if res is None or (res["exit_reason"] == "XOVER" and self._xover_hold(g, res)):
                continue
            if t < ts:
                self._gap_hedge_candles(g, lo, ts, chain)
                write_audit_log(f"[{self._sid}][GAP][CATCHUP] {span}: {res['exit_reason']} was reached inside "
                                f"the gap — booked at its own minute, {(ts - t) // 60} min ago")
            self._exit_group(res, forced=(res["exit_reason"] == "MTM_CUT"))
            return
        write_audit_log(f"[{self._sid}][GAP][CATCHUP] {span}: {n} minutes checked, no exit was due")

    def _gap_hedge_candles(self, g: Dict, lo: int, ts: int, chain) -> None:
        """The hedge's missed candles go into the chain store, so its exit is
        priced at the exit minute and not at the last price before the gap."""
        try:
            for c in self._gap_fn(g["hedge"], lo, ts) or []:
                if lo <= int(c["ts"]) < ts:
                    chain.put_candle(g["hedge"]["symbol"], c)
        except Exception as e:
            write_audit_log(f"[{self._sid}][GAP][CATCHUP] hedge candles: {e!r} — last known price used")
    # ── OUTAGE_CATCHUP_20261224 END ───────────────────────────────────

    # ── TMA2_TREND_RULES_20261211 ── XH: hold through a crossover while the
    # short is >= xover_hold_pct % in profit at the candle close.
    def _xover_hold(self, g: Dict, res: dict) -> bool:
        hold = None
        try:
            from app.config.strategy_loader import load_strategy_config_ex
            cfg, degraded = load_strategy_config_ex(self._sid)
            if not degraded and cfg:
                hold = _trend_rules(cfg)["hold"]
        except ImportError:
            hold = _trend_rules(self._boot_cfg)["hold"]
        except Exception:
            hold = None
        if hold is None:                      # degraded read → the entry's value
            hold = float(g.get("xh_pct") or 0)
        ep, xp = float(g["pos"]["entry_price"]), float(res["exit_price"])
        if hold <= 0 or ep <= 0 or (ep - xp) / ep < hold / 100.0:
            return False
        g["xh_after"] = int(res["exit_ts"])
        self.diag["xover_holds"] = self.diag.get("xover_holds", 0) + 1
        write_audit_log(f"[{self._sid}][TREND_RULES] crossover exit held — {g['sell']['symbol']} "
                        f"{(ep - xp) / ep * 100:.1f}% in profit (≥ {hold:g}%); next crossover bar watched")
        return True

    # ── LIVE SL: the GTT owns it (IC defer doctrine) ─────────────────
    def _live_sl_detected(self, res: dict) -> None:
        g = self.group
        gid = g["sell"].get("gtt_id")
        if not gid:
            # no GTT ever placed → app-monitored SL is the protection
            self._exit_group(res, forced=True)
            return
        if self._defer_to_gtt:
            return                              # backstop owns it already
        # ── TMA_GTT_RACE_20260814 BEGIN ── (D1) broker-truth first.
        # 2026-08-14 incident: the GTT fired at 10:10:47 (position flat);
        # the 10:10-candle SL evaluation then ran cancel_gtt_verified(),
        # which by design reports a "triggered" GTT as gone/spent → the
        # app believed it disarmed the GTT pre-fire and placed its OWN
        # buyback at 10:11:04, opening an accidental LONG. A triggered
        # GTT means the exit ALREADY HAPPENED at the broker — hand off to
        # the GTT monitor, which books the real fill price and closes the
        # hedge (on_backstop_sell_exit, sell_already_flat=True).
        status = None
        try:
            status = self.executor.get_gtt_status(gid)
        except Exception as e:
            write_audit_log(f"[{self._sid}][SL][STATUS_ERR] gtt={gid} {e}")
        if status == "triggered":
            self._sl_already_fired(gid)
            return
        # status None (unreadable) / "missing" / "active" / other → the
        # existing cancel-verified flow decides; the _exit_group position
        # guard (D2) closes the residual race either way.
        # ── TMA_GTT_RACE_20260814 END ──
        gone = False
        try:
            gone = self.executor.cancel_gtt_verified(gid)
        except Exception as e:
            write_audit_log(f"[{self._sid}][SL][CANCEL_ERR] gtt={gid} {e}")
        # ── SAME_STRIKE_20270101 ── (DEF-437) it can fire between that look and the cancel, and the cancel answers True then too. Its id was
        # dropped and the app bought back a second time, beside the stop's own order: that closed another strategy's short.
        if gone and _BT.stop_fired(self.executor, gid):
            if self.group is g:                      # (the monitor may have booked it in the meantime)
                self._sl_already_fired(gid)
            return
        if gone:
            g["sell"]["gtt_id"] = None
            self._exit_group(res, forced=True)   # disarmed → we exit
            return
        self._defer_to_gtt = True
        write_audit_log(f"[{self._sid}][SL][DEFER] gtt={gid} still armed — "
                        f"GTT + backstop own this exit (no double-fire)")

    def _sl_already_fired(self, gid) -> None:
        self._defer_to_gtt = True
        write_audit_log(f"[{self._sid}][SL][ALREADY_FIRED] gtt={gid} is "
                        f"triggered at the broker — NOT placing app exit; "
                        f"monitor will book the real fill + close hedge")
        record_alert("TMA_GTT_ALREADY_FIRED",
                     f"TMA_V2: SL GTT already executed at the broker — "
                     f"app exit suppressed (double-fire guard); booking "
                     f"follows the broker fill.",
                     severity="warning", strategy_id=self._sid,
                     mode="live")

    # ── GTT backstop handoff (monitor → here; monitor never mutates) ─
    def on_backstop_sell_exit(self, *, exit_price: float, reason: str) -> None:
        g = self.group
        if not g or self._exiting:
            return
        g["sell"]["gtt_id"] = None
        self._exit_group({"exit_ts": int(time.time()) // 60 * 60,
                          "exit_price": float(exit_price),
                          "exit_reason": reason, "ambiguous": False},
                         forced=True, sell_already_flat=True)

    # ── EXIT_STATE_MACHINE_20261026 ── GTT triggered but its LIMIT rests
    # unfilled (gap past the buffer; IC_V2 "layer 2" doctrine). The monitor
    # hands over the GTT's resting order id; the sell-leg driver ADOPTS that
    # order (re-pegs it, cancels on timeout) — it never places a second
    # buy-back while that order may still be working.
    def escalate_unfilled_gtt(self, *, stale_order_id: Optional[str] = None,
                              exit_price: Optional[float] = None) -> None:
        g = self.group
        if not g or self._exiting:
            return
        g["sell"]["gtt_id"] = None
        st_seed = {"SELL": str(stale_order_id)} if stale_order_id else {}
        if stale_order_id:                     # ── BLIND_STOP_20261115 ── ours now
            _BT.claim_orders([str(stale_order_id)])
        write_audit_log(f"[{self._sid}][EXIT][GTT_UNFILLED] {g['sell']['symbol']} "
                        f"GTT triggered, limit unfilled — adopting order "
                        f"{stale_order_id or '(unknown)'} for re-peg")
        self._exit_group({"exit_ts": int(time.time()) // 60 * 60,
                          "exit_price": float(exit_price or g["sell"]["sl"]
                                              or g["sell"]["entry"]),
                          "exit_reason": "SL", "ambiguous": False},
                         forced=True, _seed_working=st_seed)

    # ── SINGLE AUTHORITATIVE CLOSE PATH ──────────────────────────────
    # ── EXIT_STATE_MACHINE_20261026 BEGIN ── (2026-10-26 incident)
    # LIVE exits are a RESUMABLE two-stage state machine stored on the group
    # (g["exit_state"]):
    #   stage SELL  — buy back the short. The order is DRIVEN to a settled
    #                 outcome (re-peg toward the touch, cancel at the deadline,
    #                 confirm). Broker position is the truth for "is it flat".
    #   stage HEDGE — runs ONLY once the short is confirmed flat. Selling the
    #                 hedge while the short is open is never attempted again:
    #                 it is the order the broker rejected on 2026-10-26 (naked
    #                 margin), and if it had gone through it would have left a
    #                 naked short.
    # If a stage cannot complete, NOTHING is booked: the group stays open
    # with exit_state, the DB rows stay OPEN (restart adoption sees the truth),
    # a precise alert says which leg is open and what to do, and on_minute
    # retries every minute. An order whose cancel could not be confirmed is
    # remembered and settled before any new order for that leg is placed.
    # Booking uses broker fills only — never model prices — for LIVE legs
    # (model price is used only when the broker shows the leg flat but no
    # fill can be read, and the audit log says so).
    def _exit_group(self, res: Optional[dict], *, forced: bool,
                    sell_already_flat: bool = False,
                    _seed_working: Optional[dict] = None) -> None:
        g = self.group
        if not g or self._exiting:
            return
        self._exiting = True
        say: List[dict] = []                     # ── OWN_STOP_20270102 ── (DEF-468) told when the exit is through: no order waits for Telegram
        try:
            self._exit_group_inner(g, res, forced=forced,
                                   sell_already_flat=sell_already_flat,
                                   seed_working=_seed_working or {}, say=say)
        finally:
            self._exiting = False
            _NA.page(notify_critical, say)

    def _exit_group_inner(self, g: Dict, res: Optional[dict], *, forced: bool,
                          sell_already_flat: bool, seed_working: dict, say: List[dict]) -> None:
        live = g["mode"] == "LIVE"
        st = g.get("exit_state")

        if not live:
            # PAPER: unchanged — model fills, single pass.
            self._book_exit(g, int(res["exit_ts"]), float(res["exit_price"]),
                            self._hedge_exit_price(g, int(res["exit_ts"])),
                            res["exit_reason"], bool(res.get("ambiguous")))
            self._finish_group(g, int(res["exit_ts"]))
            return

        if st is None:
            reason = res["exit_reason"]
            # cancel-verified first (engine-driven exits). Non-forced
            # (TP/XOVER): unverified cancel → DO NOT exit (double-buy risk).
            gid = g["sell"].get("gtt_id")
            if gid and not sell_already_flat:
                gone = False
                try:
                    gone = self.executor.cancel_gtt_verified(gid)
                except Exception as e:
                    write_audit_log(f"[{self._sid}][EXIT][CANCEL_ERR] gtt={gid} {e}")
                # ── GTT_KILL_LIST_20261115 ── a GTT that has ALREADY triggered may
                # have its limit still resting (gap). Adopt that order for the
                # buy-back instead of placing a second one beside it.
                # ── EXIT_LATENCY_20261115 ── whether it had triggered is read from
                # what the verified cancel just SAW (gtt_last_state): no extra
                # read of the GTT list before the buy-back.
                if gone and "SELL" not in seed_working:
                    try:
                        _seen = getattr(self.executor, "gtt_last_state", None)
                        if callable(_seen) and _seen(gid) == "triggered":
                            _fired = self._stop_orders(gid, g["sell"]["symbol"], int(g["sell"]["qty"]))   # ── SAME_STRIKE_20270101 ──
                            if _fired:
                                _BT.claim_orders(_fired)
                                seed_working = dict(seed_working, SELL=_fired[0])
                                g["_stop_oid"] = _fired[0]     # ── TMA2_OWN_LOTS_20261225 ──
                                write_audit_log(f"[{self._sid}][EXIT][ADOPT] GTT {gid} already "
                                                f"triggered — its order {_fired[0]} adopted")
                            else:
                                # not listed yet: a broker-placed (non-app) buy that
                                # already filled on this contract is this stop's fill
                                _q, _px = _BT.foreign_exit_fill(
                                    self.executor, g["sell"]["symbol"], True,
                                    want_qty=int(g["sell"]["qty"]), not_before_ts=g.get("sig_ts"))
                                if _q and _px:
                                    g["_gtt_prefill"] = (_q, _px)
                                    write_audit_log(f"[{self._sid}][EXIT][GTT_FILL] the fired GTT "
                                                    f"already filled {_q} @{_px}")
                                else:
                                    self._stop_unnamed(gid, g["sell"], reason)   # ── SAME_STRIKE_20270101 ──
                                if getattr(self, "_gtt_kill", None) is not None:
                                    # its order is not listed yet: make sure it
                                    # leaves nothing resting once it is
                                    self._gtt_kill.add(gid, g["sell"]["symbol"],
                                                       "forced exit over a fired stop", spent=True)
                    except Exception as e:
                        write_audit_log(f"[{self._sid}][EXIT][ADOPT_ERR] gtt={gid} {e!r}")
                if gone:
                    g["sell"]["gtt_id"] = None
                elif not forced:
                    write_audit_log(f"[{self._sid}][EXIT][RETRY] {reason}: gtt "
                                    f"{gid} still armed — retrying next minute")
                    record_alert("TMA_GTT_STUCK",
                                 f"{self._sid} {reason} exit blocked: GTT {gid} "
                                 f"could not be cancelled — retrying",
                                 severity="warning", strategy_id=self._sid,
                                 mode="live")
                    return
                else:
                    # ── BLIND_STOP_20261115 ── O1: the GTT could not be read, so it
                    # may have fired already: adopt / count what the stop placed.
                    try:
                        _seen = getattr(self.executor, "gtt_last_state", None)
                        if "SELL" not in seed_working and (not callable(_seen) or _seen(gid) is None):
                            _w, _q, _px = _BT.blind_stop_orders(
                                self.executor, g["sell"]["symbol"], True,
                                qtys=[int(g["sell"]["qty"])], want_qty=int(g["sell"]["qty"]),
                                stop_px=g["sell"].get("sl"), not_before_ts=g.get("sig_ts"))
                            if _w:
                                seed_working = dict(seed_working, SELL=_w[0])
                            elif _q and _px:
                                g["_gtt_prefill"] = (_q, _px)
                            if _w or _q:
                                write_audit_log(f"[{self._sid}][EXIT][BLIND_STOP] gtt={gid} unreadable — "
                                                f"its stop already placed {_w or ''} filled {_q} @{_px}: "
                                                f"adopted, not bought again")
                    except Exception as e:
                        write_audit_log(f"[{self._sid}][EXIT][BLIND_STOP_ERR] gtt={gid} {e!r}")
                    say.append({"message":       # ── OWN_STOP_20270102 ── (DEF-468) after the exit (_exit_group)
                        f"{self._sid} {reason}: GTT {gid} on "
                        f"{g['sell']['symbol']} could not be cancelled but "
                        f"the position is being flattened NOW. DELETE THE "
                        f"GTT MANUALLY in Kite.", "severity": "error"})
            st = g["exit_state"] = {
                "reason": reason, "exit_ts": int(res["exit_ts"]),
                "ambiguous": bool(res.get("ambiguous")),
                "model_sell_px": float(res["exit_price"]),
                "sell_done": bool(sell_already_flat),
                "sell_px": (float(res["exit_price"]) if sell_already_flat
                            else None),
                "sell_fills": ([g.pop("_gtt_prefill")] if g.get("_gtt_prefill") else []),
                "hedge_done": False, "hedge_px": None,
                "hedge_fills": [], "working": dict(seed_working),
                "attempts": 0, "alerted": set(), "started": time.time(),
            }
            write_audit_log(f"[{self._sid}][EXIT][START] group={g['group_id']} "
                            f"{reason} sell_flat={bool(sell_already_flat)}")
        for _leg, _oid in (seed_working or {}).items():
            st["working"].setdefault(_leg, _oid)
        # ── BLIND_STOP_20261115 ── a stop fill confirmed by the GTT monitor
        # while this exit was already under way IS the short's exit (the flag
        # used to count only when the exit started fresh).
        if sell_already_flat and not st["sell_done"] and st.get("attempts", 0) > 0:
            _q = int(g["sell"]["qty"]) - sum(q for q, _ in st["sell_fills"])
            if _q > 0:
                st["sell_fills"].append((_q, float(res["exit_price"])))
                write_audit_log(f"[{self._sid}][EXIT][GTT_FILL] stop fill {_q} "
                                f"@{res['exit_price']} confirmed during the exit — counted")
        st["attempts"] += 1

        if not st["sell_done"] and not self._exit_sell_leg(g, st):
            self._exit_stuck(g, st, "SELL", say)
            return
        if sum(q for q, _ in st["sell_fills"]) > int(g["sell"]["qty"]) and not st.get("_over"):
            st["_over"] = True                   # ── LATE_STOPS_20270102 ── (DEF-495) the user is told by _recon_tick, the account guard here
            _BT.LEDGER.note_over(self._sid, g["sell"]["symbol"])
        if not st["hedge_done"] and not self._exit_hedge_leg(g, st):
            self._exit_stuck(g, st, "HEDGE", say)
            return

        if st["attempts"] > 1 or "SELL" in st["alerted"] or "HEDGE" in st["alerted"]:
            try:
                notify_critical({"message":
                    f"{self._sid}: exit COMPLETED after {st['attempts']} attempts "
                    f"— {g['sell']['symbol']} bought back @{st['sell_px']:.2f}, "
                    f"{g['hedge']['symbol']} sold @{st['hedge_px']:.2f}. "
                    f"Both legs flat.", "severity": "warning"})
            except Exception:
                pass
        self._book_exit(g, st["exit_ts"], st["sell_px"], st["hedge_px"],
                        st["reason"], st["ambiguous"])
        self._closed_live_syms.update({g["sell"]["symbol"], g["hedge"]["symbol"]})
        self._finish_group(g, st["exit_ts"])

    def _finish_group(self, g: Dict, exit_ts: int) -> None:
        self._gtt_leftover_to_kill(g)           # ── GTT_KILL_LIST_20261115 ──
        self.busy_until = exit_ts + 60          # run-day parity
        self.group = None
        self._defer_to_gtt = False

    # ── GTT_KILL_LIST_20261115 BEGIN ── a forced exit (EOD / kill / stop with
    # no verifiable cancel) flattens the short even when its SL GTT could not
    # be cancelled — and the group, with the GTT id, was then dropped. That
    # GTT stayed armed with nothing tracking it (reproduced: it fired later
    # and left the account long). The id is now kept on a persisted list and
    # cancelled BY ID, verified, every minute until the broker confirms.
    def _gtt_leftover_to_kill(self, g: Dict) -> None:
        kl = getattr(self, "_gtt_kill", None)
        try:
            gid = (g.get("sell") or {}).get("gtt_id")
            if kl is None or not gid or g.get("mode") != "LIVE" or self.executor is None:
                return
            status = None
            try:
                status = self.executor.get_gtt_status(gid)
            except Exception:
                status = None
            if status in (None, "active"):
                kl.add(gid, g["sell"]["symbol"], "group closed, SL GTT not confirmed cancelled")
                write_audit_log(f"[{self._sid}][GTT_KILL] gtt={gid} on {g['sell']['symbol']} "
                                f"not confirmed cancelled at close — kept for retry")
            elif status == "triggered" and not set(_BT.fired_gtt_orders(self.executor, gid) or [""]) <= _BT.app_order_ids():
                # ── LATE_STOPS_20270102 ── (DEF-506) it can have fired after the short was bought back, and then what it bought belongs to nobody
                kl.add(gid, g["sell"]["symbol"], "group closed over its fired stop", spent=True, look=True)
            g["sell"]["gtt_id"] = None
        except Exception as e:
            write_audit_log(f"[{self._sid}][GTT_KILL][ERR] {e!r}")

    def _gtt_kill_retry(self) -> None:
        kl = getattr(self, "_gtt_kill", None)
        if kl is None or not len(kl) or self.executor is None:
            return

        def _page(msg, sev="error"):
            record_alert("TMA_ORPHAN_GTT", msg, severity=sev,
                         strategy_id=self._sid, mode="live")
            try:
                notify_critical({"message": msg, "severity": sev})
            except Exception:
                pass
        try:
            kl.retry(self.executor, log=write_audit_log, page=_page)
        except Exception as e:
            write_audit_log(f"[{self._sid}][GTT_KILL][ERR] {e!r}")
    # ── GTT_KILL_LIST_20261115 END ──

    # ── broker truth helpers ─────────────────────────────────────────
    def _net_qty(self, symbol: str) -> Optional[int]:
        """── BROKER_TRUTH_20261114 ── broker net quantity that is certainly
        OURS (0 when absent). None = unreadable OR another strategy holds the
        same contract — every caller then places exactly our own quantity
        and treats our own COMPLETE fill as the truth."""
        return _BT.own_net_qty(self.executor, symbol, self._sid,
                               log=write_audit_log)

    def _flat_proven(self, g: Dict, symbol: str, short: bool) -> bool:
        """── FLAT_NEEDS_PROOF_20261115 ── see broker_truth.flat_proven."""
        return _BT.flat_proven(self.executor, symbol, self._sid, short,
                               not_before_ts=g.get("sig_ts"), clock=self._clock,
                               log=write_audit_log)

    @staticmethod
    def _vwap(fills) -> Optional[float]:
        q = sum(f[0] for f in fills)
        return (sum(f[0] * f[1] for f in fills) / q) if q > 0 else None

    def _drive(self, oid: str, symbol: str, side: str):
        return drive_exit_order(self.executor, oid, symbol=symbol, side=side,
                                chase_s=_EXIT_CHASE_S,
                                repeg_every_s=_EXIT_REPEG_EVERY_S,
                                log=write_audit_log, sleep=self._sleep,
                                clock=self._clock)

    def _settle_leg_order(self, st: dict, leg: str, symbol: str, side: str
                          ) -> Optional[bool]:
        """Drive the leg's remembered working order (ours from a previous
        attempt, or a GTT's resting order). True = it filled; False = dead
        (cleared; caller re-reads the position); None = STILL unresolved —
        caller must not place another order for this leg."""
        oid = st["working"].get(leg)
        if not oid:
            return False
        r = self._drive(oid, symbol, side)
        fills = st["sell_fills" if leg == "SELL" else "hedge_fills"]
        if r.outcome == "UNRESOLVED":
            return None
        st["working"].pop(leg, None)
        # ── SAME_STRIKE_20270101 ── (DEF-439) every order is counted once: _room() finds the orders from before a restart again by their ids
        if str(oid) in st.setdefault("own_ids", []):
            return False
        if r.filled_qty > 0 and r.avg_price > 0:
            fills.append((r.filled_qty, r.avg_price))
            st["own_ids"].append(str(oid))
        return r.filled

    def _exit_once(self, g, leg, sym, txn, q, reason, place, net_based=False):
        """── EXIT_ONCE_ALL_20261115 ── live exits: noted first, found again after a restart."""
        if not getattr(self, "_run_id", None):
            self._run_id = uuid.uuid4().hex[:8]
        return _BT.send_exit_once(self._sid, f"{g.get('group_id')}:{leg}", self.executor,
                                  symbol=sym, txn=txn, qty=q, reason=reason, place=place,
                                  run=self._run_id, now=self._clock(), log=write_audit_log,
                                  net_based=net_based)

    def _recheck_sell_gtt(self, g: Dict, st: dict, want: int) -> bool:
        """BLIND_STOP_20261115 — True when the stop GTT turns out to have
        placed an order (now adopted in st["working"]) or a fill (counted)."""
        gid, sym = g["sell"]["gtt_id"], g["sell"]["symbol"]
        gone = False
        try:
            gone = self.executor.cancel_gtt_verified(gid)
        except Exception as e:
            write_audit_log(f"[{self._sid}][EXIT][RECHK_CANCEL_ERR] gtt={gid} {e}")
        _seen = getattr(self.executor, "gtt_last_state", None)
        seen = _seen(gid) if callable(_seen) else None
        if gone:
            g["sell"]["gtt_id"] = None
        try:
            if seen == "triggered":
                fired = self._stop_orders(gid, sym, int(g["sell"]["qty"]))   # ── SAME_STRIKE_20270101 ──
                if getattr(self, "_gtt_kill", None) is not None:
                    self._gtt_kill.add(gid, sym, "exit retry over a fired stop", spent=True)
                if fired:
                    _BT.claim_orders(fired)
                    st["working"]["SELL"] = fired[0]
                    g["_stop_oid"] = fired[0]                  # ── TMA2_OWN_LOTS_20261225 ──
                    write_audit_log(f"[{self._sid}][EXIT][RECHK] GTT {gid} fired — its order "
                                    f"{fired[0]} adopted")
                    return True
                q, px = _BT.foreign_exit_fill(self.executor, sym, True, want_qty=want,
                                              not_before_ts=g.get("sig_ts"))
                if q and px:
                    st["sell_fills"].append((q, px))
                    write_audit_log(f"[{self._sid}][EXIT][RECHK] GTT {gid} fired — filled {q} @{px}")
                    return True
                self._stop_unnamed(gid, g["sell"], st["reason"])   # ── SAME_STRIKE_20270101 ──
                return False
            if seen is None and not gone:
                w, q, px = _BT.blind_stop_orders(self.executor, sym, True,
                                                 qtys=[int(g["sell"]["qty"])], want_qty=want,
                                                 stop_px=g["sell"].get("sl"),
                                                 not_before_ts=g.get("sig_ts"))
                if w:
                    st["working"]["SELL"] = w[0]
                elif q and px:
                    st["sell_fills"].append((q, px))
                if w or q:
                    write_audit_log(f"[{self._sid}][EXIT][BLIND_STOP] retry: gtt={gid} unreadable — "
                                    f"its stop already placed {w or ''} filled {q} @{px}: adopted")
                    return True
        except Exception as e:
            write_audit_log(f"[{self._sid}][EXIT][RECHK_ERR] gtt={gid} {e!r}")
        return False

    # ── TMA2_OWN_LOTS_20261225 BEGIN ── (DEF-302)
    def _drop_old_stop_order(self, g: Dict, st: dict) -> None:
        """The stop fired on an EARLIER day: the order it placed then can neither fill nor be cancelled any more, and
        today's book does not have it. Driving it says UNRESOLVED for good (as Tomahawk, TC-ACCG-0297: let go).
        Kept, as before, when the book cannot be read, when the stop fired today (the book can be behind), and on a
        contract another strategy holds unless our whole short is still there (that order may have filled)."""
        oid = st["working"].get("SELL")
        if not oid or oid != g.get("_stop_oid"):
            return
        today = ist_day_start(int(self._clock()))
        if ist_day_start(int(g["sig_ts"])) == today:
            return                                     # entered today: so its stop fired today
        book = _BT.read_orders(self.executor)
        if book is None or any(str(o.get("order_id")) == str(oid) for o in book):
            return
        rows = _BT.read_gtts(self.executor)
        if rows is None:
            return
        for r in rows:
            res = [o.get("result") or {} for o in r.get("orders") or []]
            if str(oid) in {str((x.get("order_result") or {}).get("order_id") or x.get("order_id")) for x in res}:
                when = next((x["timestamp"] for x in res if x.get("timestamp")), None) or r.get("updated_at")
                if when and str(when)[:10] == datetime.fromtimestamp(today, _BT._IST).date().isoformat():
                    return
        sym, want = g["sell"]["symbol"], int(g["sell"]["qty"]) - sum(q for q, _ in st["sell_fills"])
        if self._net_qty(sym) is None:                 # shared, or the positions are unreadable
            left = _BT.lots_left(self.executor, sym, self._sid, True)
            if left is not None and left < want:
                want -= self._count_closed_outside(g, st, "SELL")     # …or closed by hand today
            if left is None or (want > 0 and left < want):
                return
        st["working"].pop("SELL", None)
        write_audit_log(f"[{self._sid}][EXIT][OLD_STOP_ORDER] {sym}: order {oid} of its stop is of an earlier day and "
                        f"no longer at the broker — let go, the buy-back goes out")

    def _count_closed_outside(self, g: Dict, st: dict, leg: str) -> int:
        """Another strategy holds this contract too (or the positions are unreadable: then nothing is proven). What
        the user has closed of OUR lots in Kite counts as this leg's fill. → the quantity counted now."""
        L, short = g["sell" if leg == "SELL" else "hedge"], leg == "SELL"
        fills = st["sell_fills" if short else "hedge_fills"]
        sym, qty = L["symbol"], int(L["qty"])
        want = qty - sum(q for q, _ in fills)
        # the weekend trade is LONG of the contract this trade is short of: the two hide each other in the net
        if want <= 0 or (self.group and self.kick and sym == self.kick["symbol"] == self.group["sell"]["symbol"]):
            return 0
        if st.get("_slow_look") == st.get("attempts"):
            return 0                                   # the broker's lists hang: this attempt does not wait for them again
        t0 = self._clock()
        try:
            mine = st.setdefault("own_ids", [])
            q, px, ids = _BT.closed_outside(
                self.executor, sym, self._sid, short, want=want, entry_ts=g.get("sig_ts"),
                entry_order_id=L.get("order_id"), own_ids=mine + [g.get("_stop_oid")])
        except Exception as e:
            write_audit_log(f"[{self._sid}][EXIT][OUTSIDE_ERR] {sym} {e!r}")
            return 0
        if not q or not px:
            if self._clock() - t0 > 3:
                st["_slow_look"] = st.get("attempts")
                st["_no_answer"] = self._clock() - t0 >= 7     # ── SAME_STRIKE_20270101 ── (so long the Kite client waits)
            return 0
        mine += ids
        fills.append((q, px))
        rest = want - q
        msg = (f"Timberwolf: {q} of its {qty} {sym} were already {'bought back' if short else 'sold'} in Kite, not by "
               f"the app, at ₹{px:.2f}. "
               + (f"The app closes only the other {rest}. " if rest else "The app sends no order for them and books that price. ")
               + "Another strategy still holds the same contract. Please check it in Kite.")
        write_audit_log(f"[{self._sid}][EXIT][CLOSED_OUTSIDE] {sym}: {q} of {want} @{px} by order(s) {ids} — "
                        f"{rest} left to close")
        record_alert("TMA_CLOSED_IN_KITE", msg, severity="warning", strategy_id=self._sid, mode="live", symbol=sym)
        return q
    # ── TMA2_OWN_LOTS_20261225 END ──

    # ── SAME_STRIKE_20270101 BEGIN ── (DEF-437, DEF-439)
    def _stop_orders(self, gid, sym: str, qty: int) -> list:
        """The order(s) of the stop that has fired. Kite does not name them at once: asked again for 3 seconds, because an order
        of the app beside it buys back twice."""
        for look in range(4):
            if look:
                self._sleep(1.0)
            ids = _BT.fired_gtt_orders(self.executor, gid, symbol=sym, short=True, qtys=[qty])
            if ids:
                return ids
        return []

    def _stop_unnamed(self, gid, sell: dict, reason: str) -> None:
        """Its order is still not known, and on a shared contract the position does not tell either: the exit goes on, as before."""
        if self._net_qty(sell["symbol"]) is not None:
            return
        msg = (f"{self._sid} {reason}: the stop order (GTT {gid}) on {sell['symbol']} has fired, but Kite does not show which order it placed. The app "
               f"sends its own buy-back now. Another strategy holds the same contract (or the positions cannot be read): look at Orders in Kite, and if "
               f"{sell['qty']} of it were bought back twice, sell them again once.")
        write_audit_log(f"[{self._sid}][EXIT][STOP_UNNAMED] {msg}")
        record_alert("TMA_EXIT_STUCK", msg, severity="error", strategy_id=self._sid, mode="live", symbol=sell["symbol"])
        try:
            notify_critical({"message": msg, "severity": "error"})
        except Exception:
            pass

    def _room(self, g: Dict, st: dict, leg: str) -> tuple:
        """Another strategy holds the contract too, and _count_closed_outside() has found nothing (more). -> (room, seen)
          room  at most so many may be sent now: more would open a position the other way round. None: no limit is known, the exit goes as before.
          seen  Kite has shown that just now (else it is what it showed before, and now it gives no answer).
        Lots that prove to be closed by hand in the meantime are put to the fills. One look at the positions when nothing is missing."""
        L, short = g["sell" if leg == "SELL" else "hedge"], leg == "SELL"
        fills, sym, qty, room = st["sell_fills" if short else "hedge_fills"], L["symbol"], int(L["qty"]), None
        if self.group and self.kick and sym == self.kick["symbol"] == self.group["sell"]["symbol"]:
            return None, False                         # (the weekend trade and the short hide each other in the net)
        try:
            rec = _BT.exit_intents(self._sid).get(f"{g.get('group_id')}:{leg}") or {}
            if rec and rec.get("run") != getattr(self, "_run_id", None):
                o, readable = _BT.find_tagged(self.executor, rec.get("tag"))
                if not readable or (o and str(o.get("status") or "").upper() not in ("COMPLETE", "CANCELLED", "REJECTED", "LAPSED")):
                    return None, False                 # an order from before a restart still works (or nobody can tell): it is taken up first
            if st.get("_slow_look") != st.get("attempts"):
                mine = st.setdefault("own_ids", [])
                # own_sales: a closing that needed two orders, and the app was started again: its note names only the last one. The first was
                # forgotten, and its lots were bought back once more, out of the other strategy's.
                n, px, ids, room = closed_by_hand(self._sid, self.executor, sym, short, qty - sum(q for q, _ in fills), qty, entry_ts=g.get("sig_ts"),
                                                  entry_order_id=L.get("order_id"), own_ids=mine + [g.get("_stop_oid")], sleep=self._sleep, own_sales=True)
                if n:                                  # (Kite can list an order without its price)
                    fills.append((n, px or (st["model_sell_px"] if short else self._hedge_exit_price(g, st["exit_ts"]))))
                    mine += ids
            elif not st.get("_no_answer"):             # the broker is slow: only the positions, and only once
                net, held = _BT._net_beside(self.executor, sym, self._sid) or (0, {})
                if held and all((q < 0) == short for q in held.values()):
                    room = max(0, -net if short else net)
        except Exception as e:
            write_audit_log(f"[{self._sid}][EXIT][ROOM_ERR] {sym} {e!r}")
        caps, got = st.setdefault("caps", {}), sum(q for q, _ in fills)      # {leg: (so much of it can be closed in all, when Kite showed that)}
        if room is not None:
            if room < qty - got:
                caps[leg] = (got + room, self._clock())
            else:
                caps.pop(leg, None)
            return room, True
        cap, at = caps.get(leg) or (None, 0.0)
        if cap is None:
            return None, False
        if cap or self._clock() - at < _SHORTAGE_S:
            return max(0, cap - got), False
        # it showed nothing at all, and since then it does not answer: that can have been a wrong answer, and an exit is never blocked for good
        caps.pop(leg)
        record_alert("RECONCILE_NEEDED", f"Timberwolf: Kite showed too few {sym}, and now the app cannot see any more what is left of it. It {'buys back' if short else 'sells'} "
                     f"its own {qty - got} now. Please check this contract in Kite: it may have to be corrected there by hand.",
                     severity="warning", strategy_id=self._sid, mode="live", symbol=sym)
        return None, False

    def _nothing_left(self, sym: str, short: bool) -> bool:
        """Kite shows nothing of a shared contract any more. True = it stayed so (three looks over two minutes): the leg is over. No order
        of the list proves that: it can be the other strategy's stop order."""
        return _BT.flat_proven(self.executor, sym, self._sid, short, not_before_ts=_BT.NO_ORDER_PROVES, clock=self._clock, log=write_audit_log)
    # ── SAME_STRIKE_20270101 END ──

    def _exit_sell_leg(self, g: Dict, st: dict) -> bool:
        sym, qty = g["sell"]["symbol"], int(g["sell"]["qty"])
        self._drop_old_stop_order(g, st)               # ── TMA2_OWN_LOTS_20261225 ──
        had = len(st["sell_fills"])
        settled = self._settle_leg_order(st, "SELL", sym, "BUY")
        if settled is None:
            return False
        counted = len(st["sell_fills"]) > had               # ── SAME_STRIKE_20270101 ── (an order that Kite lists without a price is not)
        # ── BROKER_TRUTH_20261114 ── ORDER TRUTH FIRST: our own fills for the
        # whole short are the exit, whatever the net position reads.
        got = sum(q for q, _ in st["sell_fills"])
        if got >= qty:
            st["sell_done"] = True
            st["sell_px"] = self._vwap(st["sell_fills"]) or st["model_sell_px"]
            return True
        # ── BLIND_STOP_20261115 ── a retry while the stop GTT was never verified
        # gone: it may have fired since the last attempt. Look (once per
        # attempt) before buying back; anything it placed is adopted / counted.
        if (st.get("attempts", 0) > 1 and g["sell"].get("gtt_id")
                and not st["working"].get("SELL") and st.get("_gtt_rechk") != st["attempts"]):
            st["_gtt_rechk"] = st["attempts"]
            if self._recheck_sell_gtt(g, st, qty - got):
                return self._exit_sell_leg(g, st)
        observed, room = self._net_qty(sym), None
        if observed is None:                           # ── TMA2_OWN_LOTS_20261225 ── (DEF-302)
            shared = _BT.LEDGER.shared(sym, self._sid)
            got += self._count_closed_outside(g, st, "SELL")
            # ── SAME_STRIKE_20270101 ── (DEF-439) what is left unexplained: never more than Kite still shows. The whole quantity went out,
            # and where the user had closed a part of the line that opened a position the other way round.
            if got < qty:
                room, seen = self._room(g, st, "SELL")
                got = sum(q for q, _ in st["sell_fills"])
                if room is None and shared:
                    observed = self._net_qty(sym)      # (the other strategy may have booked its exit while we asked: then all that is there is ours)
            if got >= qty or (room == 0 and seen and self._nothing_left(sym, True)):
                st["sell_done"] = True
                st["sell_px"] = self._vwap(st["sell_fills"]) or st["model_sell_px"]
                return True
            if room == 0:
                st["last_error"] = NOTHING_LEFT_WHY
                return False
        # ── FLAT_NEEDS_PROOF_20261115 ── flat with no fill of ours: prove it
        if (observed is not None and observed >= 0 and not st["sell_fills"]
                and not self._flat_proven(g, sym, True)):
            st["last_error"] = _BT.FLAT_UNPROVEN_WHY
            return False
        if observed is not None and observed >= 0:
            # Flat at the broker: our fill, a GTT fill, or a manual exit.
            px = self._vwap(st["sell_fills"])
            if px is None:
                px = self._last_buy_fill_px(sym)
                write_audit_log(f"[{self._sid}][EXIT][ALREADY_FLAT] {sym} "
                                f"net_qty={observed} at the broker — no buy-back "
                                f"placed; booking "
                                f"{'broker fill' if px else 'MODEL price'}")
                if not settled:
                    record_alert("TMA_BUYBACK_SKIPPED",
                                 f"{self._sid}: {sym} was already flat at the "
                                 f"broker at {st['reason']} — buy-back skipped, "
                                 f"exit booked at the broker fill. Verify in Kite.",
                                 severity="warning", strategy_id=self._sid,
                                 mode="live")
            st["sell_done"] = True
            st["sell_px"] = float(px or st["model_sell_px"])
            return True
        # ── SAME_STRIKE_20270101 ── (DEF-439) …but if its lots are counted, they are fewer than ours, and Kite shows more: it was for a part
        # only (Kite had shown too few). The whole leg was booked, and the rest stayed short without a hedge.
        if settled and observed is None and not (counted and room):
            # our order COMPLETE but positions unreadable: the fill is truth
            st["sell_done"] = True
            st["sell_px"] = self._vwap(st["sell_fills"]) or st["model_sell_px"]
            return True
        # no usable net position (unreadable / shared) → what is left of OURS
        buy_qty = (qty - got) if observed is None else min(qty, -observed)
        if room is not None:
            buy_qty = min(buy_qty, room)               # ── SAME_STRIKE_20270101 ── never more than Kite still shows
        if observed is not None and -observed < qty:
            write_audit_log(f"[{self._sid}][EXIT][PARTIAL] {sym} open short "
                            f"{-observed} < {qty} — buying back only the open qty")
        try:
            oid = self._exit_once(g, "SELL", sym, "BUY", buy_qty, st["reason"],   # ── EXIT_ONCE_ALL_20261115 ──
                                  lambda: self.executor.place_buy_exit(symbol=sym, qty=buy_qty,
                                                                       reason=st["reason"]),
                                  net_based=observed is not None)
        except Exception as e:
            write_audit_log(f"[{self._sid}][EXIT][BUYBACK_PLACE_FAIL] {sym} {e}")
            st["last_error"] = str(e)
            return False
        st["working"]["SELL"] = str(oid)
        filled = self._settle_leg_order(st, "SELL", sym, "BUY")
        if filled is None:
            return False
        if sum(q for q, _ in st["sell_fills"]) >= qty or (
                filled and buy_qty == qty and observed is not None):
            st["sell_done"] = True
            st["sell_px"] = self._vwap(st["sell_fills"]) or st["model_sell_px"]
            return True
        # dead / partial / unreadable earlier — let broker truth decide
        after = self._net_qty(sym)
        if (after is not None and after >= 0 and not st["sell_fills"]
                and not self._flat_proven(g, sym, True)):      # ── FLAT_NEEDS_PROOF_20261115 ──
            st["last_error"] = _BT.FLAT_UNPROVEN_WHY
            return False
        if after is not None and after >= 0:
            st["sell_done"] = True
            st["sell_px"] = (self._vwap(st["sell_fills"])
                             or self._last_buy_fill_px(sym) or st["model_sell_px"])
            return True
        fewer = observed is None and got < sum(q for q, _ in st["sell_fills"]) < qty      # ── SAME_STRIKE_20270101 ── the order was not for the whole rest
        if filled and after is None and not fewer:
            st["sell_done"] = True
            st["sell_px"] = self._vwap(st["sell_fills"]) or st["model_sell_px"]
            return True
        if filled and after is None and fewer:         # ── SAME_STRIKE_20270101 ── looked at again in the next minute
            st["last_error"] = ONLY_SO_MANY_WHY.format(sum(q for q, _ in st["sell_fills"]) - got)
        return False

    def _exit_hedge_leg(self, g: Dict, st: dict) -> bool:
        sym, qty = g["hedge"]["symbol"], int(g["hedge"]["qty"])
        had = len(st["hedge_fills"])
        settled = self._settle_leg_order(st, "HEDGE", sym, "SELL")
        if settled is None:
            return False
        counted = len(st["hedge_fills"]) > had               # ── SAME_STRIKE_20270101 ── (an order that Kite lists without a price is not)
        got = sum(q for q, _ in st["hedge_fills"])          # ── BROKER_TRUTH_20261114 ──
        if qty > 0 and got >= qty:
            st["hedge_done"] = True
            st["hedge_px"] = (self._vwap(st["hedge_fills"])
                              or self._hedge_exit_price(g, st["exit_ts"]))
            return True
        observed, room = self._net_qty(sym), None
        if observed is None:                           # ── TMA2_OWN_LOTS_20261225 ── (DEF-302)
            shared = _BT.LEDGER.shared(sym, self._sid)
            got += self._count_closed_outside(g, st, "HEDGE")
            if got < qty:                              # ── SAME_STRIKE_20270101 ── (DEF-439) as in _exit_sell_leg
                room, seen = self._room(g, st, "HEDGE")
                got = sum(q for q, _ in st["hedge_fills"])
                if room is None and shared:
                    observed = self._net_qty(sym)
            if qty > 0 and (got >= qty or (room == 0 and seen and self._nothing_left(sym, False))):
                st["hedge_done"] = True
                st["hedge_px"] = self._vwap(st["hedge_fills"]) or self._hedge_exit_price(g, st["exit_ts"])
                return True
            if room == 0:
                st["last_error"] = NOTHING_LEFT_WHY
                return False
        if (qty > 0 and observed is not None and observed <= 0 and not st["hedge_fills"]
                and not self._flat_proven(g, sym, False)):     # ── FLAT_NEEDS_PROOF_20261115 ──
            st["last_error"] = _BT.FLAT_UNPROVEN_WHY
            return False
        if observed is not None and observed <= 0:
            px = self._vwap(st["hedge_fills"])
            if px is None:
                px = self._last_fill_px(sym, "SELL")
                write_audit_log(f"[{self._sid}][EXIT][HEDGE_ALREADY_FLAT] {sym} "
                                f"net_qty={observed} — no sell placed; booking "
                                f"{'broker fill' if px else 'MODEL price'}")
            st["hedge_done"] = True
            st["hedge_px"] = float(px or self._hedge_exit_price(g, st["exit_ts"]))
            return True
        if settled and observed is None and not (counted and room):     # ── SAME_STRIKE_20270101 ── as in _exit_sell_leg
            st["hedge_done"] = True
            st["hedge_px"] = (self._vwap(st["hedge_fills"])
                              or self._hedge_exit_price(g, st["exit_ts"]))
            return True
        sell_qty = (qty - got) if observed is None else min(qty, observed)
        if room is not None:
            sell_qty = min(sell_qty, room)             # ── SAME_STRIKE_20270101 ── never more than Kite still shows
        if sell_qty <= 0:                       # hedge-less group (qty 0): nothing to sell
            st["hedge_done"] = True
            st["hedge_px"] = self._hedge_exit_price(g, st["exit_ts"])
            return True
        try:
            oid = self._exit_once(g, "HEDGE", sym, "SELL", sell_qty, st["reason"],   # ── EXIT_ONCE_ALL_20261115 ──
                                  lambda: self.executor.place_market_sell(sym, sell_qty),
                                  net_based=observed is not None)
        except Exception as e:
            write_audit_log(f"[{self._sid}][EXIT][HEDGE_PLACE_FAIL] {sym} {e}")
            st["last_error"] = str(e)
            return False
        st["working"]["HEDGE"] = str(oid)
        filled = self._settle_leg_order(st, "HEDGE", sym, "SELL")
        if filled is None:
            return False
        after = self._net_qty(sym)
        if (after is not None and after <= 0 and not st["hedge_fills"]
                and not self._flat_proven(g, sym, False)):     # ── FLAT_NEEDS_PROOF_20261115 ──
            st["last_error"] = _BT.FLAT_UNPROVEN_WHY
            return False
        fewer = observed is None and got < sum(q for q, _ in st["hedge_fills"]) < qty     # ── SAME_STRIKE_20270101 ── the order was not for the whole rest
        if (sum(q for q, _ in st["hedge_fills"]) >= qty
                or (after is not None and after <= 0)
                or (filled and after is None and not fewer)):
            st["hedge_done"] = True
            st["hedge_px"] = (self._vwap(st["hedge_fills"])
                              or self._last_fill_px(sym, "SELL")
                              or self._hedge_exit_price(g, st["exit_ts"]))
            return True
        if filled and after is None and fewer:         # ── SAME_STRIKE_20270101 ── looked at again in the next minute
            st["last_error"] = ONLY_SO_MANY_WHY.format(sum(q for q, _ in st["hedge_fills"]) - got)
        return False

    def _exit_stuck(self, g: Dict, st: dict, leg: str, say: List[dict]) -> None:
        """A leg could not be closed this attempt. Nothing is booked; the
        group stays open and on_minute retries. Alert once per stage, then
        every _EXIT_REALERT_EVERY attempts."""
        sell, hedge = g["sell"], g["hedge"]
        working = st["working"].get(leg)
        err = st.pop("last_error", "")
        write_audit_log(f"[{self._sid}][EXIT][STUCK] group={g['group_id']} "
                        f"stage={leg} attempt={st['attempts']} working={working} "
                        f"err={err!r} — nothing booked, retrying next minute")
        gone = err.startswith(("Kite shows nothing", "Kite showed only"))      # ── SAME_STRIKE_20270101 ── (never "buy it back" when Kite shows none)
        cap = (st.get("caps") or {}).get(leg)          # (…nor more than Kite showed)
        left = cap[0] - sum(q for q, _ in st["sell_fills" if leg == "SELL" else "hedge_fills"]) if cap else (sell if leg == "SELL" else hedge)["qty"]
        leg = leg + "_GONE" if gone else leg           # (told even when the same leg was reported as open before)
        first = leg not in st["alerted"]
        if not first and st["attempts"] % _EXIT_REALERT_EVERY:
            return
        st["alerted"].add(leg)
        if gone:
            msg = (f"{self._sid} {st['reason']}: exit of {(sell if leg == 'SELL_GONE' else hedge)['symbol']} NOT CONFIRMED — {err}."
                   + (f" Hedge {hedge['symbol']} is being KEPT (not sold)." if leg == "SELL_GONE" else "") + " The app looks again every minute.")
            err = ""
        elif leg == "SELL":
            msg = (f"{self._sid} {st['reason']}: buy-back of {sell['symbol']} "
                   f"x{left} NOT FILLED — SHORT IS STILL OPEN. Hedge "
                   f"{hedge['symbol']} is being KEPT (not sold). App retries "
                   f"every minute. To flatten manually: BUY {sell['symbol']} "
                   f"FIRST, then SELL {hedge['symbol']}.")
        else:
            msg = (f"{self._sid} {st['reason']}: short {sell['symbol']} is "
                   f"closed @{(st['sell_px'] or 0):.2f}, but the hedge sell of "
                   f"{hedge['symbol']} x{left} did NOT fill — long "
                   f"hedge still open. App retries every minute, or SELL it "
                   f"manually.")
        if working:
            msg += (f" Order {working} could not be confirmed cancelled — "
                    f"CANCEL IT in Kite (Orders → Open) before acting.")
        if err:
            msg += f" Broker: {err[:160]}"
        record_alert("TMA_EXIT_STUCK", msg, severity="error",
                     strategy_id=self._sid, mode="live",
                     symbol=(sell if leg.startswith("SELL") else hedge)["symbol"])
        if say:                                  # ── OWN_STOP_20270102 ── "delete the stop order" still waits to be told: this comes after it, as before
            say.append({"message": msg, "severity": "error"})
            return
        try:
            notify_critical({"message": msg, "severity": "error"})
        except Exception:
            pass

    # ── TMA_GTT_RACE_20260814 BEGIN ── (D3) broker fill truth
    def _last_buy_fill_px(self, symbol: str) -> Optional[float]:
        return self._last_fill_px(symbol, "BUY")

    def _last_fill_px(self, symbol: str, txn: str,
                      not_before: Optional[int] = None) -> Optional[float]:
        """COMPLETE <txn> fill that closed the open group's leg on `symbol`
        (broker order book). Used when the leg is already flat at the broker —
        the booked exit must be the REAL fill. Returns None when nothing
        resolvable; caller keeps the model price and the audit log flags it.
        ── FILL_TRUTH_TMA_20261102 ── was "newest <txn> on the symbol" (an
        earlier trade's exit on the same strike could be taken). Now: at/after
        the leg's own entry order (else the group's signal time / not_before),
        never the group's entry ids, earliest qualifying fill."""
        try:
            orders = self.executor.get_orders() or []
        except Exception as e:
            write_audit_log(f"[{self._sid}][EXIT][FILL_READ_ERR] {e}")
            return None
        g = getattr(self, "group", None) or {}
        sell, hedge = g.get("sell") or {}, g.get("hedge") or {}
        leg = sell if sell.get("symbol") == symbol else (
            hedge if hedge.get("symbol") == symbol and int(hedge.get("qty") or 0) else {})
        excl = [x for x in (sell.get("order_id"), hedge.get("order_id")) if x]
        floor = not_before or _entry_floor(orders, leg.get("order_id"), g.get("sig_ts") if leg else None)
        px, _ = _fill_pick().pick_exit_fill(
            orders, symbol=symbol, exit_side=txn, not_before_ts=floor, exclude_ids=excl,
            want_qty=int(leg.get("qty") or 0) or None)
        if px:
            return float(px)
        write_audit_log(f"[{self._sid}][EXIT][FILL_UNRESOLVED] no COMPLETE "
                        f"{txn} found for {symbol} — booking model price")
        return None
    # ── TMA_GTT_RACE_20260814 END ──

    # ── BROKER_RECON_20261026 ── periodic position reconciliation (LIVE).
    # Read-only + alert-only: never places or cancels anything. Watches the
    # open group's two symbols (expected −qty / +qty) and, for the rest of
    # the day, every symbol a LIVE group has closed on (expected 0) — the
    # 2026-10-26 stray 09:35 fill would have been flagged within 4 minutes.
    # A mismatch must persist across two consecutive reads before alerting
    # (a GTT can legitimately fire between sweeps). Other strategies or
    # manual trades on the same strike will also trip it — the alert says so.
    def _recon_tick(self, ts: int) -> None:
        if self.executor is None or ts - self._recon_last_ts < _RECON_EVERY_S:
            return
        self._recon_last_ts = ts
        g = self.group
        watch: Dict[str, int] = {s: 0 for s in self._closed_live_syms}
        if g is not None:
            if g.get("exit_state") or g["mode"] != "LIVE":
                watch.pop(g["sell"]["symbol"], None)
                watch.pop(g["hedge"]["symbol"], None)
            else:
                watch[g["sell"]["symbol"]] = -int(g["sell"]["qty"])
                watch[g["hedge"]["symbol"]] = int(g["hedge"]["qty"])
        _k = getattr(self, "kick", None)   # ── TMA2_WEEKEND_KICKER_20261214 ── its long is expected
        if _k and _k.get("mode") == "LIVE":
            if _k.get("exit_state"):
                watch.pop(_k["symbol"], None)
            else:
                watch[_k["symbol"]] = watch.get(_k["symbol"], 0) + int(_k["qty"])
        if not watch:
            return
        try:
            pos = self.executor.get_open_positions_or_none()
        except Exception:
            pos = None
        if pos is None:
            return
        net = {p.get("tradingsymbol"): int(p.get("quantity") or 0) for p in pos}
        for sym, exp in watch.items():
            # ── BROKER_TRUTH_20261114 ── another strategy on the same contract
            # is not a mismatch (13 Nov: "broker −260, expected −130" while
            # Velvet was short the same strike). Unknown → judge next time.
            exp = _BT.expected_net(sym, self._sid, exp)
            if exp is None:
                continue
            got = net.get(sym, 0)
            key = (sym, got)
            if got == exp:
                self._recon_suspect.pop(sym, None)
                continue
            if self._recon_suspect.get(sym) != got:
                self._recon_suspect[sym] = got        # first sighting: wait
                continue
            if key in self._recon_alerted:
                continue
            self._recon_alerted.add(key)
            msg = (f"{self._sid} RECON: {sym} broker net qty {got}, expected "
                   f"{exp}. Possible stray order fill, GTT action or a manual/"
                   f"other-strategy trade. Check Kite Orders → Open and "
                   f"Positions.")
            write_audit_log(f"[{self._sid}][RECON][MISMATCH] {sym} got={got} exp={exp}")
            record_alert("TMA_RECON_MISMATCH", msg, severity="error",
                         strategy_id=self._sid, mode="live", symbol=sym)
            try:
                notify_critical({"message": msg, "severity": "error"})
            except Exception:
                pass
    # ── EXIT_STATE_MACHINE_20261026 END ──

    def _hedge_exit_price(self, g: Dict, exit_ts: int) -> float:
        """Backtest _hedge_exit_price shape: candle at exit_ts, else last
        candle ≤ exit_ts, else entry (flagged)."""
        px = None
        chain = g.get("_chain_ref")
        try:
            if chain is not None:
                px = chain.last_close_at_or_before(g["hedge"]["symbol"], exit_ts)
        except Exception:
            px = None
        if px is None:
            px = float(g["hedge"].get("last_close") or g["hedge"]["entry"])
            write_audit_log(f"[{self._sid}] hedge exit fallback to "
                            f"{'last mark' if g['hedge'].get('last_close') else 'entry'} "
                            f"for {g['hedge']['symbol']}")
        return float(px)

    # ── TMA_LTP_BACKSTOP ──
    def _fresh_main_ltp(self, symbol: str, max_age_s: int = 30):
        """Fresh LTP from the MAIN feed's store, or None. Stale (>30s) reads
        are rejected — the LTPStore-can-be-stale house rule."""
        if LTPStore is None:
            return None
        try:
            res = LTPStore.get_with_timestamp(symbol)
            if res:
                ltp, t = res
                if ltp and ltp > 0 and (time.time() - t) <= max_age_s:
                    return float(ltp)
        except Exception:
            pass
        return None

    def note_chain(self, chain) -> None:
        """Coordinator gives the manager a chain reference each minute so
        exit pricing can read hedge candles without threading params."""
        if self.group is not None:
            self.group["_chain_ref"] = chain
            hc = chain.candle(self.group["hedge"]["symbol"], chain.now)
            if hc:
                self.group["hedge"]["last_close"] = float(hc["close"])

    def _book_exit(self, g, exit_ts, sell_px, hedge_px, reason, amb) -> None:
        # leg_net takes LOTS (pst_common.LOT_SIZE=65, the fixed NIFTY
        # constant); qty is lots*65 by construction at entry.
        s_gross, s_ch, s_net = leg_net("SELL", g["sell"]["entry"], sell_px,
                                       g["sell"]["qty"] // 65)
        h_gross, h_ch, h_net = leg_net("BUY", g["hedge"]["entry"], hedge_px,
                                       g["hedge"]["qty"] // 65)
        if g["sell"]["db_id"] is not None:
            self.repo.close_leg(g["sell"]["db_id"], exit_ts=exit_ts,
                                exit_price=sell_px, exit_reason=reason,
                                ambiguous=amb, pnl=s_gross, charges=s_ch,
                                net_pnl=s_net)
        if g["hedge"]["db_id"] is not None:
            self.repo.close_leg(g["hedge"]["db_id"], exit_ts=exit_ts,
                                exit_price=hedge_px, exit_reason=reason,
                                ambiguous=False, pnl=h_gross, charges=h_ch,
                                net_pnl=h_net)
        if amb:
            self.diag["ambiguous"] += 1
        net = round(s_net + h_net, 2)
        write_audit_log(f"[{self._sid}][EXIT][{g['mode']}] group={g['group_id']} "
                        f"{reason}{' AMB' if amb else ''} sell@{sell_px:.2f} "
                        f"hedge@{hedge_px:.2f} net={net:.0f}")
        try:   # ── TMA_TG_NOTIFY ──
            _d = {"strategy_id": self._sid, "mode": g["mode"].lower(),
                  "symbol": g["sell"]["symbol"], "side": g["sell"]["side"],
                  "entry_price": round(g["sell"]["entry"], 2),
                  "exit_price": round(sell_px, 2), "pnl": net,
                  "note": (f"spread net incl hedge · "
                           f"hedge exit @{hedge_px:.2f}"
                           + (" · AMBIGUOUS minute" if amb else ""))}
            if reason == "TP":
                notify_tp_exit(_d)
            elif reason == "SL":
                notify_sl_exit(_d)
            else:
                _d["note"] = reason + " · " + _d["note"]
                notify_manual_exit(_d)
        except Exception:
            pass

    # ── TMA2_WEEKEND_KICKER_20261214 BEGIN ── weekend kicker (TD-216) ──────
    # The backtest runner's cfg["weekend_kicker"] mirrored live (same parser,
    # same pure helpers). Minute by minute, on a Friday:
    #   on_minute(buy_time − 1 min, i.e. the 15:15 candle), after the spread's
    #     own exits: a spread entered TODAY, POSITIONAL, not on its expiry day,
    #     still open and not at a loss (sold leg's last close before this
    #     candle <= its entry) → the other side's option priced <= premium_max
    #     on this candle's close is STAGED (self.kick_pending);
    #   on_minute(buy_time, the 15:16 candle): it is BOUGHT — PAPER at that
    #     candle's close, LIVE by a real limit order (LTP + 1 %, re-pegged off
    #     the ask, 45 s cap) — same expiry, same quantity as the sold leg, mode
    #     as stamped on the spread. Its own row in tma2_trades: direction BUY,
    #     condition "WK", its own group_id (TMAK-…).
    # On the next session, on_minute(sell_time, the 09:20 candle), BEFORE the
    # spread's own work: it is SOLD (PAPER at the last close; LIVE through the
    # same driven sell the hedge uses, retried every minute until flat),
    # whatever the spread did meanwhile. No stop. KILL sells it too.
    # A fault here never reaches the spread's own minute (_wk_step).
    def _wk_cfg(self) -> Optional[dict]:
        """Fresh config → the parsed kicker settings (+ exec_mode); None on a
        degraded read (nothing new is bought on one)."""
        try:
            from app.config.strategy_loader import load_strategy_config_ex
            cfg, degraded = load_strategy_config_ex(self._sid)
            if degraded:
                return None
        except ImportError:
            cfg = self._boot_cfg          # harness / standalone
        except Exception:
            return None
        cfg = cfg or self._boot_cfg
        wk = parse_weekend_kicker(
            cfg, "SELL", str(cfg.get("trade_mode", "INTRADAY")).upper() == "POSITIONAL")
        if wk["error"] and self._wk_warned != wk["error"]:
            self._wk_warned = wk["error"]
            write_audit_log(f"[{self._sid}][KICKER] {wk['error']} — kicker off until fixed in Settings")
        wk["exec_mode"] = _xm.normalize(str(cfg.get("trade_execution_mode", "PAPER")).upper())
        return wk

    def _wk_page(self, code: str, msg: str, severity: str = "error", symbol: str = "") -> None:
        write_audit_log(f"[{self._sid}][KICKER][{code}] {msg}")
        try:
            record_alert(code, msg, severity=severity, strategy_id=self._sid,
                         mode="live", symbol=symbol)
        except Exception:
            pass
        if severity == "error":
            try:
                notify_critical({"message": msg, "severity": "error"})
            except Exception:
                pass

    def _wk_step(self, what: str, ts: int, chain) -> None:
        """One kicker step, fenced off from the spread's own minute."""
        if self.disabled:
            return
        try:
            if what == "kill":
                self._wk_kill(int(ts), chain)
                return
            day = ist_day_start(ts)
            mins = (ts - day) // 60
            weekday = datetime.utcfromtimestamp(ts + 5 * 3600 + 30 * 60).weekday() < 5
            if not (weekday and (9 * 60 + 15) <= mins <= (15 * 60 + 30)):
                return                      # same session gate as on_minute
            if what == "exit":
                self._wk_exit_tick(ts, day, mins, chain)
            else:
                self._wk_entry_tick(ts, day, mins, chain)
        except Exception as e:
            write_audit_log(f"[{self._sid}][KICKER][ERR] {what}: {e!r}")
            k = self.kick or self.kick_pending
            if k and k.get("mode") == "LIVE" and self._wk_err_day != ist_day_start(ts):
                self._wk_err_day = ist_day_start(ts)
                self._wk_page("TMA2_KICKER_ERR",
                              f"{self._sid}: weekend kicker step '{what}' failed ({e!r}) — check "
                              f"{k.get('symbol')} in Kite Positions and Orders.", symbol=str(k.get("symbol") or ""))

    # ── stage (15:15 candle) and buy (15:16 candle) ──────────────────
    def _wk_entry_tick(self, ts: int, day: int, mins: int, chain) -> None:
        p = self.kick_pending
        if p is not None:
            if ts >= p["fill_ts"]:
                self.kick_pending = None
                if ist_day_start(p["fill_ts"]) == day and self.kick is None:
                    self._wk_buy(p, ts, chain)
            return
        g = self.group
        if self.kick is not None or not g or g.get("exit_state") or self._exiting:
            return
        if not is_friday(day) or g.get("trade_mode") != "POSITIONAL":
            return
        if ist_day_start(g["sig_ts"]) != day or g.get("expiry") == self._today_iso(ts):
            return                          # entered today; never an option that expires today
        wk = self._wk_cfg()
        if not wk or not wk["on"] or mins != wk["buy_min"] - 1:
            return
        if int(g["sig_ts"]) + 60 >= ts:     # runner: the spread's fill is before this candle
            return
        if wk["exec_mode"] == "OFF":
            write_audit_log(f"[{self._sid}][KICKER] mode OFF — no new entries, no kicker")
            return
        sell = g["sell"]
        mark = None
        try:
            mark = chain.last_close_at_or_before(sell["symbol"], ts - 60)
        except Exception:
            mark = None
        if mark is not None and float(mark) > float(g["pos"]["entry_price"]):
            self.diag["kick_skipped_loss"] = self.diag.get("kick_skipped_loss", 0) + 1
            write_audit_log(f"[{self._sid}][KICKER] not bought — {sell['symbol']} is at a loss "
                            f"({float(mark):.2f} > entry {float(g['pos']['entry_price']):.2f})")
            return
        side = "CE" if sell["side"] == "PE" else "PE"
        live = g["mode"] == "LIVE"
        cands = []
        for sym in chain.symbols(side):
            c = chain.candle(sym, ts)
            if not c or float(c["close"]) <= 0:
                continue
            try:
                _exp = (chain.meta(sym) or {}).get("expiry")
            except Exception:
                _exp = None
            if _exp and g.get("expiry") and str(_exp) != str(g["expiry"]):
                continue
            cands.append((sym, float(c["close"])))
        # ── OPEN_GUARD_20261217 ── LIVE: never a contract held short on this
        # account (another strategy's, or this one's) — the next strike —
        # claimed until the buy; unreadable holdings → no kicker (alerted)
        pick, _og = _BT.open_pick(cands, self._sid, "BUY", int(sell["qty"]),
                                  lambda pool: select_strike(pool, wk["cap"]), live=live,
                                  log=write_audit_log, tag=f"[{self._sid}][KICKER]",
                                  ttl=OG_PENDING_TTL_S)
        if pick is None and _og:
            self.diag["kick_no_strike"] = self.diag.get("kick_no_strike", 0) + 1
            _BT.open_refused(self._sid, "BUY", "", _og, where="weekend kicker not bought", final=True)
            return
        if pick is None:
            self.diag["kick_no_strike"] = self.diag.get("kick_no_strike", 0) + 1
            write_audit_log(f"[{self._sid}][KICKER] not bought — no {side} priced ≤ ₹{wk['cap']:g}")
            return
        self.kick_pending = {"fill_ts": ts + 60, "symbol": pick[0], "model": float(pick[1]),
                             "side": side, "mode": g["mode"], "qty": int(sell["qty"]),
                             "trend_side": g["trend_side"], "expiry": g.get("expiry"),
                             "sell_min": int(wk["sell_min"]), "spread": g["group_id"]}
        write_audit_log(f"[{self._sid}][KICKER] staged BUY {pick[0]} @{pick[1]:g} x{int(sell['qty'])} "
                        f"({g['mode']}) beside spread {g['group_id']} — fills on the next candle")

    def _wk_unclaim(self, sym: str) -> None:
        """── OPEN_GUARD_20261217 ── the claim made when the kicker was staged."""
        try:
            _BT.LEDGER.unclaim(self._sid, [sym])
        except Exception:
            pass

    def _wk_buy(self, p: dict, ts: int, chain) -> None:
        sym = p["symbol"]
        c = chain.candle(sym, ts)
        if c is None:                       # runner: no fill candle → no kicker
            self.diag["kick_nofill"] = self.diag.get("kick_nofill", 0) + 1
            write_audit_log(f"[{self._sid}][KICKER] {sym}: fill candle missing — not bought (backtest parity)")
            return
        try:
            meta = chain.meta(sym) or {}
        except Exception:
            meta = {}
        qty, entry, oid = int(p["qty"]), float(c["close"]), None
        if p["mode"] == "LIVE":
            got = self._wk_buy_live(sym, meta, qty)
            if got is None:
                self._wk_unclaim(sym)
                return
            qty, px, oid = got
            entry = px if px > 0 else entry
        k = {"group_id": f"TMAK-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}",
             "mode": p["mode"], "symbol": sym, "token": meta.get("token"),
             "strike": meta.get("strike"), "side": p["side"], "trend_side": p["trend_side"],
             "expiry": p.get("expiry") or meta.get("expiry"), "qty": qty, "entry": entry,
             "entry_ts": ts, "entry_day": ist_day_start(ts), "order_id": oid,
             "sell_min": p.get("sell_min"), "db_id": None, "exit_state": None}
        self.kick = k                       # tracked from here on, whatever the DB says
        self._wk_unclaim(sym)               # ── OPEN_GUARD_20261217 ── self.kick shows it now
        k["db_id"] = self.repo.insert_leg({
            "group_id": k["group_id"], "mode": k["mode"], "direction": "BUY",
            "tradingsymbol": sym, "token": k["token"], "instrument_type": k["side"],
            "trend_side": k["trend_side"], "strike": k["strike"], "expiry": k["expiry"],
            "qty": qty, "entry_ts": k["entry_ts"], "entry_price": round(entry, 2),
            "sl": None, "tp": None, "entry_order_id": oid, "condition": WK_COND})
        self.diag["kick_bought"] = self.diag.get("kick_bought", 0) + 1
        write_audit_log(f"[{self._sid}][KICKER][ENTER][{k['mode']}] {k['group_id']} BUY {sym} "
                        f"@{entry:.2f} x{qty} — sold on the next session's sell-time candle")
        if k["db_id"] is None and k["mode"] == "LIVE":
            self._wk_page("TMA2_KICKER_DB",
                          f"{self._sid}: weekend kicker {sym} x{qty} was BOUGHT but could not be saved. "
                          f"The app still holds it until it restarts — if it restarts before the next "
                          f"session, sell {sym} manually.", symbol=sym)
        try:
            notify_trade_entry({
                "strategy_id": self._sid, "mode": k["mode"].lower(), "symbol": sym,
                "side": k["side"], "entry_price": round(entry, 2), "quantity": qty,
                "sl": None, "tp": None, "trade_direction": "LONG",
                "note": "weekend kicker · no stop · sold on the next session (09:20 candle)"})
        except Exception:
            pass

    def _wk_buy_live(self, sym: str, meta: dict, qty: int):
        """(filled qty, average price, order id) or None. Never raises."""
        if _AG.refuse(self._sid, "the weekend kicker"):  # ── ACCOUNT_GUARD_20261224 ── (TD-338) a new bought option, not a hedge
            return None
        if self.executor is None:
            self._wk_page("TMA_NO_EXECUTOR", f"{self._sid}: weekend kicker not bought — "
                          f"LIVE mode but the broker executor is missing", symbol=sym)
            return None
        try:
            _BT.LEDGER.reserve(self._sid, {sym: int(qty)})
        except Exception:
            pass
        try:
            try:
                out = self.executor.place_buy(sym, int(meta.get("token") or 0), qty)
            except Exception as e:
                if _NA.unknown(e):             # ── NO_ANSWER_20261228 ── (DEF-369) not refused: its alert has said so
                    return None
                self._wk_page("TMA2_KICKER_FAIL",
                              f"{self._sid}: weekend kicker {sym} x{qty} NOT bought — the order was "
                              f"refused ({str(e)[:160]}). Nothing is open; the spread is unaffected.",
                              severity="warning", symbol=sym)
                return None
            oid = out[0] if isinstance(out, (tuple, list)) else out
            if oid is None or str(oid) in ("", "None"):
                write_audit_log(f"[{self._sid}][KICKER] {sym}: buy not placed (no order id)")
                return None
            oid = str(oid)
            try:
                r = drive_exit_order(self.executor, oid, symbol=sym, side="BUY",
                                     chase_s=_ENTRY_FILL_CAP_S, repeg_every_s=2.0,
                                     step_pct=0.0, max_extra_pct=0.0,
                                     poll_s=_ENTRY_FILL_POLL_S, repeg=True,
                                     log=write_audit_log, sleep=self._sleep, clock=self._clock,
                                     fresh_fn=getattr(self.executor, "fresh_buy_entry_limit", None))
            except Exception as e:
                self._wk_page("TMA2_KICKER_UNRESOLVED",
                              f"{self._sid}: weekend kicker buy order {oid} on {sym} could not be "
                              f"followed ({e!r}) — it may have filled. Check Kite Orders and Positions; "
                              f"a filled {sym} x{qty} is NOT tracked by the app: sell it manually.",
                              symbol=sym)
                return None
            if r.outcome == "FILLED":
                return (int(r.filled_qty) if 0 < int(r.filled_qty or 0) <= qty else qty,
                        float(r.avg_price or 0.0), oid)
            if r.outcome == "DEAD" and int(r.filled_qty or 0) > 0:
                write_audit_log(f"[{self._sid}][KICKER][PARTIAL] {sym} {r.filled_qty}/{qty} — tracking the fill")
                return int(r.filled_qty), float(r.avg_price or 0.0), oid
            if r.outcome == "UNRESOLVED":
                self._wk_page("TMA2_KICKER_UNRESOLVED",
                              f"{self._sid}: weekend kicker buy order {oid} on {sym} could not be "
                              f"confirmed filled OR cancelled — it may still be working. Check Kite "
                              f"Orders → Open and Positions; a filled {sym} is NOT tracked by the app.",
                              symbol=sym)
                return None
            self._wk_page("TMA2_KICKER_FAIL",
                          f"{self._sid}: weekend kicker {sym} x{qty} NOT bought — order {oid} "
                          f"{r.status or 'did not fill'} {(r.message or '')[:120]}. Nothing is open.",
                          severity="warning", symbol=sym)
            return None
        finally:
            try:
                _BT.LEDGER.release(self._sid, {sym: int(qty)})
            except Exception:
                pass

    # ── sell (next session, sell_time candle) ─────────────────────────
    def _wk_exit_tick(self, ts: int, day: int, mins: int, chain) -> None:
        k = self.kick
        if not k or day <= int(k["entry_day"]):
            return
        sm = k.get("sell_min")
        if sm is None:                      # adopted after a restart: Settings, else 09:20
            wk = self._wk_cfg()
            sm = k["sell_min"] = int((wk or {}).get("sell_min") or (9 * 60 + 20))
        if mins < int(sm):
            return
        self._wk_sell(k, ts, chain, WK_REASON)

    def _wk_sell(self, k: dict, ts: int, chain, reason: str) -> None:
        # ── ACCOUNT_GUARD_20261224 ── the spread's latch (_exiting) does not cover the kicker: KILL in the same seconds
        # as its own sale sold it twice.
        if not self._wk_lock.acquire(blocking=False):
            write_audit_log(f"[{self._sid}][KICKER] {reason}: its sale is already running")
            return
        try:
            if self.kick is k:                 # not sold in the meantime
                self._wk_sell_inner(k, ts, chain, reason)
        finally:
            self._wk_lock.release()

    def _wk_sell_inner(self, k: dict, ts: int, chain, reason: str) -> None:
        sym = k["symbol"]
        model = None
        try:
            model = chain.last_close_at_or_before(sym, ts) if chain is not None else None
        except Exception:
            model = None
        if k["mode"] != "LIVE":
            if model is None:               # no price yet today: wait for one
                if k.get("_noprice_day") != ist_day_start(ts):
                    k["_noprice_day"] = ist_day_start(ts)
                    write_audit_log(f"[{self._sid}][KICKER] {sym}: no candle yet — sale waits for a price")
                return
            self._wk_book(k, ts, float(model), reason)
            return
        if self.executor is None:
            if not k.get("_noexec"):
                k["_noexec"] = True
                self._wk_page("TMA_NO_EXECUTOR", f"{self._sid}: weekend kicker {sym} x{k['qty']} "
                              f"cannot be sold — broker executor missing. SELL it manually in Kite.",
                              symbol=sym)
            return
        st = k.get("exit_state")
        if st is None:
            st = k["exit_state"] = {"working": {}, "hedge_fills": [], "sell_fills": [],
                                    "hedge_done": False, "hedge_px": None, "exit_ts": ts,
                                    "reason": reason, "attempts": 0, "alerted": False}
            write_audit_log(f"[{self._sid}][KICKER][EXIT][START] {k['group_id']} {reason} SELL {sym} x{k['qty']}")
        st["attempts"] += 1
        st["exit_ts"] = ts
        # the hedge's own driven sell (order truth first, broker position
        # second, re-peg, cancel + confirm, sent once across a restart)
        leg = {"group_id": k["group_id"], "mode": "LIVE", "sig_ts": int(k["entry_ts"]) - 60,
               "hedge": {"symbol": sym, "qty": int(k["qty"]), "entry": float(k["entry"]),
                         "order_id": k.get("order_id"),   # ── TMA2_OWN_LOTS_20261225 ──
                         "last_close": model},
               "_chain_ref": chain}
        if not self._exit_hedge_leg(leg, st):
            self._wk_stuck(k, st)
            return
        self._closed_live_syms.add(sym)
        if st["attempts"] > 1 or st.get("alerted"):
            try:
                notify_critical({"message": f"{self._sid}: weekend kicker {sym} SOLD "
                                            f"@{float(st['hedge_px']):.2f} after {st['attempts']} attempts — flat.",
                                 "severity": "warning"})
            except Exception:
                pass
        self._wk_book(k, int(st["exit_ts"]), float(st["hedge_px"]), st["reason"])

    def _wk_stuck(self, k: dict, st: dict) -> None:
        err = st.pop("last_error", "")
        working = st["working"].get("HEDGE")
        write_audit_log(f"[{self._sid}][KICKER][EXIT][STUCK] {k['group_id']} attempt={st['attempts']} "
                        f"working={working} err={err!r} — nothing booked, retrying next minute")
        gone = err.startswith(("Kite shows nothing", "Kite showed only"))      # ── SAME_STRIKE_20270101 ── (never "sell it" when Kite shows none)
        if st.get("alerted") and st["attempts"] % _EXIT_REALERT_EVERY:
            return
        st["alerted"] = True
        msg = (f"{self._sid}: weekend kicker {k['symbol']} x{k['qty']} — the sell did NOT fill; "
               f"the long is still open. The app retries every minute, or SELL it manually in Kite.")
        if gone:
            msg, err = f"{self._sid}: weekend kicker {k['symbol']} x{k['qty']}: sale NOT CONFIRMED — {err}. The app looks again every minute.", ""
        if working:
            msg += (f" Order {working} could not be confirmed cancelled — CANCEL IT in Kite "
                    f"(Orders → Open) before acting.")
        if err:
            msg += f" Broker: {err[:160]}"
        self._wk_page("TMA2_KICKER_STUCK", msg, symbol=k["symbol"])

    def _wk_book(self, k: dict, exit_ts: int, px: float, reason: str) -> None:
        gross, charges, net = leg_net("BUY", float(k["entry"]), float(px),
                                      max(1, int(k["qty"]) // 65))
        if k.get("db_id") is not None:
            self.repo.close_leg(k["db_id"], exit_ts=int(exit_ts), exit_price=float(px),
                                exit_reason=reason, ambiguous=False, pnl=gross,
                                charges=charges, net_pnl=net)
        self.kick = None
        write_audit_log(f"[{self._sid}][KICKER][EXIT][{k['mode']}] {k['group_id']} {reason} "
                        f"{k['symbol']} {float(k['entry']):.2f} → {float(px):.2f} net={net:.0f}")
        try:
            notify_manual_exit({
                "strategy_id": self._sid, "mode": k["mode"].lower(), "symbol": k["symbol"],
                "side": k["side"], "entry_price": round(float(k["entry"]), 2),
                "exit_price": round(float(px), 2), "pnl": round(net, 2),
                "note": f"{reason} · weekend kicker"})
        except Exception:
            pass

    def _wk_kill(self, ts: int, chain) -> None:
        self.kick_pending = None
        k = self.kick
        if not k:
            return
        mts = ts // 60 * 60
        if k["mode"] != "LIVE":
            px = None
            try:
                px = chain.last_close_at_or_before(k["symbol"], mts) if chain is not None else None
            except Exception:
                px = None
            if px is None:
                px = float(k["entry"])
                write_audit_log(f"[{self._sid}][KICKER][KILL] {k['symbol']}: no price — booked at entry")
            self._wk_book(k, mts, float(px), "KILL")
            return
        self._wk_sell(k, mts, chain, "KILL")

    def _wk_adopt(self, rows: List[dict]) -> None:
        """Restart: the kicker's OPEN row (condition WK) is held again. No
        broker cross-check here — the driven sell reads the broker itself
        (already flat → booked at the broker fill, nothing sent)."""
        rows = sorted(rows, key=lambda r: int(r["id"]))
        r = rows[0]
        if len(rows) > 1:
            self._wk_page("TMA_MULTI_GROUP",
                          f"{self._sid}: {len(rows)} open weekend-kicker rows in tma2_trades — "
                          f"holding {r['tradingsymbol']}, review the rest manually",
                          symbol=str(r["tradingsymbol"]))
        self.kick = {"group_id": r["group_id"], "mode": str(r.get("mode") or "PAPER").upper(),
                     "symbol": r["tradingsymbol"], "token": r.get("token"),
                     "strike": r.get("strike"), "side": r.get("instrument_type"),
                     "trend_side": r.get("trend_side"), "expiry": r.get("expiry"),
                     "qty": int(r["qty"]), "entry": float(r["entry_price"]),
                     "entry_ts": int(r["entry_ts"]),
                     "entry_day": ist_day_start(int(r["entry_ts"])),
                     "order_id": r.get("entry_order_id"), "sell_min": None,
                     "db_id": r["id"], "exit_state": None}
        write_audit_log(f"[{self._sid}][KICKER][ADOPT] {r['group_id']} {r['tradingsymbol']} "
                        f"x{r['qty']} ({self.kick['mode']}) held again")
    # ── TMA2_WEEKEND_KICKER_20261214 END ──

    # ── EOD safety net (cron + coordinator belt-and-braces) ──────────
    def force_eod(self, ts: int) -> None:
        """Re-runs the boundary decision the candle path makes at exit_time:
        INTRADAY / expiry-day → hard close; positional MTM-cut if armed and
        marking negative; positional non-expiry carry → deliberate no-op."""
        g = self.group
        if self.disabled or not g or self._exiting:
            return
        positional = g["trade_mode"] == "POSITIONAL"
        expiry_today = (g.get("expiry") == self._today_iso(ts))
        if (not positional) or expiry_today:
            self._exit_group(hard_close(g["pos"], "EOD"), forced=True)
            return
        if g["cut_neg_mtm_eod"] and g["pos"].get("mtm_pending"):
            r = mtm_cut_after_data_gap(g["pos"])
            g["pos"]["mtm_pending"] = False
            if r is not None:
                self._exit_group(r, forced=True)

    # ── KILL SWITCH (2026-07-26) ── ADDITIVE. force_eod deliberately
    # no-ops a POSITIONAL non-expiry carry; a human pressing KILL means
    # NOW, so this hard-closes unconditionally through the SAME forced
    # exit path (cancel-verified GTT first; unverified → the forced path's
    # own retry/alert semantics keep the group open for the next attempt
    # rather than double-firing). No parity-relevant logic is touched —
    # this only composes existing exits.
    def kill_close(self, ts: int) -> None:
        self._wk_step("kill", ts, self._wk_chain)   # ── TMA2_WEEKEND_KICKER_20261214 ── its long too
        g = self.group
        if self.disabled or not g or self._exiting:
            return
        self._exit_group(hard_close(g["pos"], "EOD"), forced=True)

    def _note_left_stop(self, sell: dict, net: int) -> None:
        """── LATE_STOPS_20270102 ── (DEF-486) The app was started again in the middle of a forced close: the short is bought back, all of it or a part,
        and its stop order may still be at the broker. Nobody runs this trade any more, so the account guard is told. Nothing is taken
        off: what is left of the short has no other protection. One that has fired or is gone does not count. It goes on the list on disk
        (watch): the app drops this object after such a start, and its broker check goes through the lists of strategies that do not run."""
        gid = sell.get("sell_gtt_id")
        if not gid or net <= -int(sell["qty"]):
            return
        try:
            status = self.executor.get_gtt_status(gid) if self.executor is not None else None
        except Exception:
            status = None
        if status in (None, "active"):
            if self._gtt_kill is not None:
                self._gtt_kill.add(gid, sell["tradingsymbol"], "its trade could not be taken up after a restart", watch=True)

    # ── RESTART ADOPTION ─────────────────────────────────────────────
    def adopt_rows(self, rows: List[dict], *, kite=None) -> None:
        """Rebuild the open group from OPEN tma2_trades rows (both legs of one
        group_id). Caller has already applied the INTRADAY prior-day →
        STALE rule; whatever arrives here is legitimate to adopt. LIVE
        adoption cross-checks broker net qty (fail closed → disabled) and
        GTT presence (LOUD naked-short alert if missing — never silent)."""
        if not rows:
            return
        # ── TMA2_WEEKEND_KICKER_20261214 ── the kicker's own row is not a spread
        _wk = [r for r in rows if str(r.get("condition") or "") == WK_COND]
        if _wk:
            self._wk_adopt(_wk)
            rows = [r for r in rows if str(r.get("condition") or "") != WK_COND]
            if not rows:
                return
        by_gid: Dict[str, List[dict]] = {}
        for r in rows:
            by_gid.setdefault(r["group_id"], []).append(r)
        gid, legs = sorted(by_gid.items())[0]
        if len(by_gid) > 1:
            write_audit_log(f"[{self._sid}][ADOPT] {len(by_gid)} open groups "
                            f"found — adopting {gid}, others need manual review")
            record_alert("TMA_MULTI_GROUP",
                         f"TMA_V2: {len(by_gid)} open groups in tma2_trades — "
                         f"adopted {gid}, review the rest manually",
                         severity="error", strategy_id=self._sid)
        sell = next((r for r in legs if r["direction"] == "SELL"), None)
        hedge = next((r for r in legs if r["direction"] == "BUY"), None)
        if sell is None:
            write_audit_log(f"[{self._sid}][ADOPT] group {gid} has no SELL "
                            f"leg — cannot adopt, review manually")
            return
        mode = str(sell.get("mode", "PAPER")).upper()

        if mode == "LIVE" and kite is not None:
            try:
                net = {}
                for p in kite.positions().get("net", []):
                    net[p.get("tradingsymbol")] = int(p.get("quantity") or 0)
                # ── BROKER_TRUTH_20261114 ── our quantity must be THERE; more
                # on the same contract (another strategy, or a manual trade)
                # is not a reason to abandon a live short. Less than ours, or
                # the wrong side, still fails closed.
                s_net = net.get(sell["tradingsymbol"], 0)
                want_ok = s_net <= -int(sell["qty"])
                extra = s_net != -int(sell["qty"])
                if hedge is not None:
                    h_net = net.get(hedge["tradingsymbol"], 0)
                    want_ok = want_ok and h_net >= int(hedge["qty"])
                    extra = extra or h_net != int(hedge["qty"])
                if want_ok and extra:
                    write_audit_log(f"[{self._sid}][ADOPT] broker holds MORE than this "
                                    f"group on its contracts (another strategy / manual "
                                    f"trade) — adopting our own quantity only")
                if not want_ok:
                    self.disabled = True
                    self._note_left_stop(sell, s_net)        # ── LATE_STOPS_20270102 ──
                    write_audit_log(f"[{self._sid}][RECON] broker positions "
                                    f"do not match tma2_trades rows — manager "
                                    f"DISABLED (fail closed), resolve manually")
                    try:
                        notify_critical({"message":
                            "TMA_V2 RECON MISMATCH: broker positions ≠ "
                            "tma2_trades open rows — TMA2 disabled, resolve "
                            "manually.", "severity": "error"})
                        from app.services.still_working import told
                        told(self._sid)                       # ── STILL_WORKING_20261224 ──
                    except Exception:
                        pass
                    return
            except Exception as e:
                self.disabled = True
                self._note_left_stop(sell, 0)            # ── LATE_STOPS_20270102 ── (nobody knows what is left of the short)
                write_audit_log(f"[{self._sid}][RECON] positions check failed "
                                f"({e}) — manager DISABLED (fail closed)")
                return

        snap = self._cfg_snapshot() or {}
        entered_today = ist_day_start(int(sell["entry_ts"])) \
            == ist_day_start(int(time.time()))
        pos = new_position(
            entry_ts=int(sell["entry_ts"]) - 60,
            entry_price=float(sell["entry_price"]),
            sl_price=sell.get("sl"), tp_price=sell.get("tp"),
            watch_from=(None if entered_today else 0))   # carried-day rule
        self.group = {
            "group_id": gid, "mode": mode,
            "trend_side": sell.get("trend_side") or
                          ("CE" if sell.get("instrument_type") == "PE" else "PE"),
            "sig_ts": int(sell["entry_ts"]) - 60,
            "trade_mode": snap.get("trade_mode", "INTRADAY"),
            "cut_neg_mtm_eod": snap.get("cut_neg_mtm_eod", False),
            "expiry": sell.get("expiry"),
            "sell": {"symbol": sell["tradingsymbol"], "qty": int(sell["qty"]),
                     "token": sell.get("token"), "strike": sell.get("strike"),
                     "side": sell.get("instrument_type"),
                     "entry": float(sell["entry_price"]),
                     "sl": sell.get("sl"), "tp": sell.get("tp"),
                     "db_id": sell["id"], "gtt_id": sell.get("sell_gtt_id"),
                     "order_id": sell.get("entry_order_id")},
            "hedge": ({"symbol": hedge["tradingsymbol"], "qty": int(hedge["qty"]),
                       "token": hedge.get("token"), "strike": hedge.get("strike"),
                       "side": hedge.get("instrument_type"),
                       "entry": float(hedge["entry_price"]),
                       "db_id": hedge["id"], "order_id": hedge.get("entry_order_id"),
                       "fallback": False}
                      if hedge is not None else
                      {"symbol": sell["tradingsymbol"], "qty": 0, "token": None,
                       "strike": None, "side": sell.get("instrument_type"),
                       "entry": 0.0, "db_id": None, "order_id": None,
                       "fallback": False}),
            "pos": pos,
        }
        if getattr(self, "_gtt_kill", None) is not None:
            self._gtt_kill.unwatch(self.group["sell"]["gtt_id"])      # ── LATE_STOPS_20270102 ── (it is the stop order of a trade that runs again)
        self._exiting = False
        self._defer_to_gtt = False
        write_audit_log(f"[{self._sid}][ADOPT] group {gid} adopted "
                        f"(mode={mode}, entered_today={entered_today}, "
                        f"gtt={self.group['sell']['gtt_id']})")

        # GTT reconciliation — LOUD, never a silent no-op (spec).
        if mode == "LIVE" and self.executor is not None \
                and self.group["sell"]["sl"] is not None:
            gid_gtt = self.group["sell"]["gtt_id"]
            present = False
            try:
                gtts = self.executor.get_gtts() or []
                present = any(str(x.get("id")) == str(gid_gtt) for x in gtts)
            except Exception as e:
                write_audit_log(f"[{self._sid}][ADOPT][GTT_CHECK_ERR] {e} — "
                                f"treating GTT as UNVERIFIED (alerting)")
            if not present:
                write_audit_log(f"[{self._sid}][ADOPT][NAKED] LIVE short "
                                f"{self.group['sell']['symbol']} adopted with "
                                f"NO verifiable SL GTT — candle SL is sole "
                                f"protection. ALERTING.")
                try:
                    notify_critical({"message":
                        f"TMA_V2: adopted LIVE short "
                        f"{self.group['sell']['symbol']} but its SL GTT "
                        f"({gid_gtt}) is NOT at the broker. App-monitored SL "
                        f"only — re-create the GTT or exit manually.",
                        "severity": "error"})
                except Exception:
                    pass