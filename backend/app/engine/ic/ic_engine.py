# backend/app/engine/ic/ic_engine.py
#
# IC (shared V1/V2) — Engine (entry scheduler + price watcher + carry/EOD state machine)
# ============================================================================
# IC has NO signal pipeline: no candles, no indicators, no selection loop.
# One scheduled entry per day, then watch the legs until exit.
#
#   PRICE FEED = REST POLL, NOT A 7th WEBSOCKET (unchanged; house doctrine).
#
# DAILY STATE MACHINE (evaluated every poll, IST fixed +05:30) — IC_V2
# semantics (locked 2026-07-26):
#
#   0. process_due() — scheduled MTC activations (+60s) and adjustment
#      placements (adjust_delay_s) fire here, every iteration.
#
#   1. CARRY MORNING (a carried group is open — restored at boot or held
#      in-memory across the night):
#      a. PRE-MARKET (< 09:15): cancel every carried leg's overnight GTTs
#         (first-candle rule: NOTHING may fire in 09:15–09:16). Retried
#         every iteration until all-clear; failure alerts CRITICAL.
#      b. 09:15 → next_open_time (09:16): HOLD. LTPs are polled for the UI
#         but NO exit evaluation runs (gm.set_carry_hold + no on_tick).
#      c. >= next_open_time: morning_square_off() retry loop — STRICT
#         market closes, shorts first, the SOLE exit executor (DA2: retries
#         until the broker cooperates, CRITICAL alert cadence while stuck).
#         The 09:18 entry stays blocked (open-book gate) until this
#         reconciles — a late morning close eats into/skips the entry
#         window by design (D8: block entry until resolved).
#
#   2. ENTRY WINDOW [entry_time, +grace]: unchanged, EXCEPT the attempt is
#      NOT consumed while the book is still open (carry morning overrun) —
#      the engine waits inside the window and LATE naturally skips the day.
#
#   3. SESSION END (exit_mode = NEXT_OPEN):
#      * expiry-day backstop: >= expiry_exit_time (15:28) →
#        expiry_square_off(today) — closes ONLY legs entered TODAY whose
#        expiry is TODAY (DA5). Continuous (APScheduler-death mitigation).
#      * carry commit: >= CARRY_COMMIT_HM (15:40:30, CAS_2026) with open legs →
#        commit_carry(): DA5 assert + persisted snapshot (DA1). Legs stay
#        open in memory; GTTs stay armed at the broker overnight (D3).
#      (exit_mode = EOD keeps the legacy continuous 15:28 full square-off.)
#
#   4. OPEN-GROUP price watch → REST-poll LTPs → LTPStore + on_tick().
#
# BOOT RESTORE (DA1): start() loads the carry snapshot if present. Same-day
# restart → plain restore. One night → restore + morning path takes over.
# gap > 3 days (weekend-adjusted alarm) → CRITICAL but STILL restore and
# close (closing late is strictly better than not closing). gap > 7 days →
# refuse + CRITICAL (something is deeply wrong; human decides).
# ============================================================================

import threading
import time
from datetime import datetime, date, timedelta, timezone
from typing import Optional

from app.event_bus.audit_logger import write_audit_log
from app.event_bus.inapp_events import record_alert
from app.config.strategy_loader import load_strategy_config, load_strategy_config_ex
from app.risk.strategy_max_loss_guard import resolve_execution_mode
from app.marketdata.ltp_store import LTPStore

from app.engine.entry_turn import entry_turn, too_old   # ── ENTRY_ON_TIME_20270101 ──
from app.engine.ic.ic_selection import (
    snapshot_weekly_chain, select_ic_strikes, build_chain_candidates, warm_list,
)
from app.engine.ic.ic_group_manager import ICGroupManager, DEFAULT_LEGS
from app.engine.ic import ic_carry_store
from app.services.still_working import all_priced, beat   # ── STILL_WORKING_20261224 ──

IST = timezone(timedelta(minutes=330))    # house rule: fixed offset, no pytz

IDLE_POLL_S    = 5
# ── CONTRACT_LIST_20261229 ── the last candle before the entry: read from 3 s after it closed (as Beacon and Sphinx do), asked
# again every 10 s (every 30 s when Kite does not answer: a request that hangs holds up the price checks of this loop), given up
# after 5 minutes
OPEN_DROP_SETTLE_S, OPEN_DROP_RETRY_S, OPEN_DROP_ERROR_S, OPEN_DROP_GIVE_UP_S = 3, 10, 30, 300
OPEN_POLL_S    = 4
MORNING_POLL_S = 2                        # tight loop while the 09:16 close retries
ENTRY_GRACE_S  = 120                      # config-overridable: entry_late_grace_s

# ── CAS_2026 BEGIN ──────────────────────────────────────────────────────────
# Carry commit instant: strictly after the LAST session candle completes.
#
# WAS (15, 30, 30) — "strictly after the 15:29 candle completes". From
# 2026-08-03 the NSE equity derivatives segment closes at 15:40 (Closing
# Auction Session rollout), so the last candle of the session is 15:39 and the
# commit instant moves to 15:40:30.
#
# THIS IS NOT COSMETIC. Two things hang off this constant:
#   1. The "Carrying overnight" banner in ICV1Panel is gated on the
#      carry_committed flag that commit_carry() sets, so at (15,30,30) it
#      appeared a full 10 minutes before the session actually ended.
#   2. More importantly, the carry-commit branch in _post_carry_step() does
#      `return IDLE_POLL_S`, which SKIPS step 4 (open-group price watch)
#      below it. At (15,30,30) the engine therefore stopped polling LTPs at
#      15:30:30 while NFO options kept trading to 15:40 — ten minutes of open
#      legs with no app-side SL/MTC evaluation. Broker-side GTTs stayed armed
#      throughout (D3), so this was a MONITORING gap rather than an
#      unprotected position, but it is a real gap and this closes it.
#
# Verified 2026-08-03 by tools/cas_observe.py poll: ATM CE/PE traded
# continuously through to 15:40 (they stop dead AT 15:40) with spreads only
# widening ~0.12 → ~0.19, so the 15:30–15:40 window is liquid enough to both
# monitor and act in. Note the NIFTY INDEX by contrast freezes at 15:15:01 —
# that is why spot-derived logic keeps its own earlier bound; see
# app/utils/market_hours.py (is_spot_continuous_session vs is_market_open).
# ── CAS_DEC2026_20261204 ── NFO closes 15:45 from 2026-12-07, so the commit moves to
# 15:45:30 for the same two reasons (last candle 15:44; price watch runs to
# the close). Was (15, 40, 30).
CARRY_COMMIT_HM_S = (15, 45, 30)
# ── CAS_2026 END ────────────────────────────────────────────────────────────

# Morning-close stuck-alert cadence (DA2)
MORNING_ALERT_EVERY_S = 120
# ── MORNING_ALERT_GRACE_20261116 ── the square-off sends shorts first, then
# the wings, over several 2 s passes; "NOT complete" is only raised once it
# has stayed incomplete this long (16 Nov: CRITICAL at 09:16:07, all three
# legs flat by 09:16:15). Alert only — orders and their timing are unchanged.
MORNING_ALERT_GRACE_S = 30
# ── PREMARKET_0914_20261116 ── carried legs keep their stop GTTs at Kite
# overnight; the pre-market teardown (first-candle rule) starts at 09:14,
# not at the first poll after midnight. If the app or the machine is down
# overnight the stops stay armed. Same value as ic_live_eod.PREMARKET_TEARDOWN_HM.
PREMARKET_TEARDOWN_HM = "09:14"
# ── OWN_STOP_20270102 ── so long before the entry the condor tries its old stop orders again itself. The broker check, which tries the
# lists that nobody has tried for a while, leaves Kite alone from 09:15 to 09:18.
OLD_STOPS_S = 180

# Carry age policy (DA1)
CARRY_ALARM_GAP_DAYS  = 3    # > this → extra CRITICAL (more than one night)
CARRY_REFUSE_GAP_DAYS = 7    # > this → refuse restore, human decides


def now_ist() -> datetime:
    return datetime.now(IST)


def hm_to_dt(hm: str, ref: datetime) -> datetime:
    """'09:18' → today's aware datetime at 09:18:00 IST."""
    h, m = hm.strip().split(":")
    return ref.replace(hour=int(h), minute=int(m), second=0, microsecond=0)


def entry_window_state(now: datetime, entry_hm: str, grace_s: int) -> str:
    """Pure: 'BEFORE' | 'IN_WINDOW' | 'LATE' relative to the entry instant."""
    entry_dt = hm_to_dt(entry_hm, now)
    if now < entry_dt:
        return "BEFORE"
    if (now - entry_dt).total_seconds() <= grace_s:
        return "IN_WINDOW"
    return "LATE"


def nap(poll_s: float, wake_at: Optional[datetime], now: datetime) -> float:
    """── ENTRY_ON_TIME_20270101 ── (TD-298) the pause before the next pass: poll_s, or less when the entry minute starts before that.
    The strikes are chosen from the prices at its start, as the backtest does from the close of the minute before (it was up to
    IDLE_POLL_S later)."""
    return poll_s if wake_at is None else max(0.0, min(poll_s, (wake_at - now).total_seconds()))


class ICEngine:

    _wake_at: Optional[datetime] = None        # ── ENTRY_ON_TIME_20270101 ── today's entry, while it is still to come
    _old_stops: Optional[threading.Thread] = None     # ── OWN_STOP_20270102 ── the try that is under way

    def __init__(self, group_manager: ICGroupManager, broker_manager):
        self.gm = group_manager
        # ── IC_SPLIT ── identity comes from the manager; the engine never
        # names a strategy on its own.
        self.sid = group_manager.strategy_id
        self.broker = broker_manager
        self._running = False
        self._attempt_date: Optional[str] = None   # in-memory once-per-day guard
        self._thread: Optional[threading.Thread] = None
        # ── IC_V2 ── carry-morning bookkeeping
        self._premarket_clear_date: Optional[str] = None  # date GTTs verified gone
        self._last_morning_alert_ts: float = 0.0
        self._morning_incomplete_since: Optional[datetime] = None  # MORNING_ALERT_GRACE_20261116
        self._entry_wait_logged_ts: float = 0.0
        self._retry_alert_date: Optional[str] = None   # entry-retry alert 1/day
        # ── IC_CARRY_FLAG_20260814 BEGIN ── session-rollover reconcile +
        # zombie-carry tripwire bookkeeping (prev_close watchdog precedent)
        self._session_date: Optional[str] = None
        self._zombie_alert_ts: float = 0.0
        # ── TRADING_DAY_GATE_20260816 ── once-per-date non-trading log
        self._non_trading_logged: Optional[str] = None
        self._open_drop_next = self._open_drop_since = 0.0   # ── CONTRACT_LIST_20261229 ── next and first look for the candle
        # ── IC_CARRY_FLAG_20260814 END ──
        # wire the adjustment chain provider (DA3)
        self.gm.attach_chain_provider(self._chain_provider)
        # ── IC4_ICEFIELD_20261211 ── R: NIFTY RSI from Kite 1m history (only read when a
        # config turns rsi_hold on — Icefield)
        try:
            from app.engine.ic.ic_rsi import LiveRSI
            _p = int(((load_strategy_config(self.sid) or {}).get("rsi_hold") or {}).get("rsi_period", 14) or 14)
            self._rsi = LiveRSI(lambda: self.broker.get_data_kite(), period=_p,
                                log=lambda m: write_audit_log(f"[IC][{self.sid}]{m[4:]}"))
            self.gm.attach_rsi_provider(self._rsi.rsi_for_candle)
        except Exception as e:
            write_audit_log(f"[IC][{self.sid}][RSI] provider not attached {e!r}")

    # ------------------------------------------------------------------
    def start(self):
        if self._running:
            return
        self._restore_carry_if_any()
        # ── IC_ORPHAN (2026-08-03) ── AFTER restore (owned-set accurate):
        # neutral-close unowned open PAPER rows; flag (never touch) LIVE.
        try:
            from app.engine.ic.ic_orphan_reconcile import reconcile_orphan_rows
            reconcile_orphan_rows(self.gm)
        except Exception as e:
            write_audit_log(f"[IC][{self.sid}][ENGINE][ORPHAN_ERR] {e!r}")
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name=f"{self.sid}Engine")
        self._thread.start()
        write_audit_log(f"[IC][{self.sid}][ENGINE] started")

    def stop(self):
        self._running = False

    def _loop(self):
        while self._running:
            try:
                slept = self._step(now_ist())
                beat(self.sid, None)                          # ── STILL_WORKING_20261224 ──
            except Exception as e:
                write_audit_log(f"[IC][{self.sid}][ENGINE][STEP_ERR] {repr(e)}")
                slept = IDLE_POLL_S
            time.sleep(nap(slept, self._wake_at, now_ist()))    # ── ENTRY_ON_TIME_20270101 ──

    # ------------------------------------------------------------------
    # ── WING_REACH_20261111 ── the ₹4 wings sit beyond ±1500 on most
    # non-expiry days (put skew, 3–5 sessions out): with IC's old band the
    # selector fell back to the cheapest strike INSIDE the band — a dearer,
    # closer wing than configured, flagged on the leg but never alerted.
    # ±3000 ≈ 242 symbols, still one kite.quote call (cap 500).
    def _wing_reach(self) -> float:
        try:
            return float(self._cfg().get("chain_strike_range", 3000) or 3000)
        except Exception:
            return 3000.0

    def _cfg(self) -> dict:
        try:
            return load_strategy_config(self.sid) or {}
        except Exception:
            return {}

    # ------------------------------------------------------------------
    # BOOT RESTORE (DA1)
    # ------------------------------------------------------------------
    def _restore_carry_if_any(self):
        # ── IC_RESTART (2026-07-31) ── restore precedence: CARRY file first
        # (overnight, committed 15:40:30 — was 15:30:30 pre-CAS_2026), else
        # the SESSION snapshot (written
        # on every mutation — covers a restart DURING market hours; the
        # 12:07 incident left 4 open legs completely unmanaged). Same-day
        # session → restored as today's live group, pendings included.
        # Prior-day session without a carry commit = the app died in the
        # evening before commit → adopt AS a carry (ONE_NIGHT_MAX applies
        # to a crashed book too) and let the morning machine close it.
        payload = ic_carry_store.load_carry(self.sid)
        if payload is None and not ic_carry_store.carry_exists(self.sid):
            self._restore_session_if_any()
            return
        if payload is None:
            if ic_carry_store.carry_exists(self.sid):
                # file present but unreadable/version-mismatched: NEVER
                # silently drop a live overnight book.
                write_audit_log(f"[IC][{self.sid}][CARRY][UNREADABLE] snapshot present but "
                                "unreadable — MANUAL intervention required")
                record_alert("IC_CARRY_UNREADABLE",
                             f"{self.sid}: overnight carry snapshot UNREADABLE — "
                             "check positions in Kite and square off manually.",
                             severity="error", strategy_id=self.sid)
                try:
                    from app.api.telegram_api import notify_critical
                    notify_critical({"message":
                        f"{self.sid}: carry snapshot unreadable at boot. If an "
                        "overnight IC position exists, close it MANUALLY.",
                        "severity": "error"})
                except Exception:
                    pass
            return

        entry_date_s = str(payload.get("entry_date") or "")
        try:
            gap_days = (now_ist().date() - date.fromisoformat(entry_date_s)).days
        except Exception:
            gap_days = 0
        # ── TRADING_DAY_GATE_20260816 ── (D3) ONE_NIGHT_MAX is a
        # TRADING-day contract: Fri→Mon over a weekend and Fri→Tue over a
        # holiday Monday are both "one night" (0 intervening sessions).
        # The ALARM below now fires on intervening TRADING days >= 1.
        # The REFUSE ceiling stays on CALENDAR days on purpose — a
        # 7-calendar-day-old snapshot is stale no matter what the
        # exchange calendar says.
        try:
            from app.utils.market_hours import intervening_trading_days
            gap_tdays = intervening_trading_days(
                date.fromisoformat(entry_date_s), now_ist().date())
        except Exception:
            gap_tdays = max(0, gap_days - 1)

        if gap_days > CARRY_REFUSE_GAP_DAYS:
            write_audit_log(f"[IC][{self.sid}][CARRY][REFUSED] snapshot {gap_days}d old — "
                            f"human intervention required")
            record_alert("IC_CARRY_STALE",
                         f"{self.sid}: carry snapshot is {gap_days} days old — "
                         f"NOT auto-restored. Verify Kite positions manually.",
                         severity="error", strategy_id=self.sid)
            # ── IC_STALE_CARRY_ONCE_20261128 ── (TD-134) alert ONCE per refused snapshot: keep it aside
            # (renamed, not deleted) so every later boot does not raise the same
            # alarm (Karthik, 28 Nov: a 103-day-old file alerted at each start).
            kept = ic_carry_store.archive_stale_carry(self.sid)
            tail = (f" The old snapshot is kept as {kept.name}; this alert will not repeat."
                    if kept else " (It could not be set aside, so this alert repeats at the next start.)")
            try:
                from app.api.telegram_api import notify_critical
                notify_critical({"message":
                    f"{self.sid}: refusing to restore a {gap_days}-day-old carry "
                    f"snapshot. Check Kite positions NOW." + tail,
                    "severity": "error"})
            except Exception:
                pass
            return

        ok = self.gm.restore_carry_payload(payload)
        if not ok:
            record_alert("IC_CARRY_RESTORE_FAIL",
                         f"{self.sid}: carry snapshot restore FAILED — verify "
                         "Kite positions manually.",
                         severity="error", strategy_id=self.sid)
            return

        if gap_tdays >= 1:   # TRADING_DAY_GATE_20260816 (was calendar gap)
            # at least one full trading session was missed: ONE_NIGHT_MAX
            # was violated by the app being closed. Close ASAP; loudly.
            record_alert("IC_CARRY_OVERDUE",
                         f"{self.sid}: carried position is {gap_days} days old "
                         f"(ONE_NIGHT_MAX exceeded — app was closed). It "
                         f"will be squared off at the next open window.",
                         severity="error", strategy_id=self.sid)
            try:
                from app.api.telegram_api import notify_critical
                notify_critical({"message":
                    f"{self.sid}: overnight carry is {gap_days} days old — "
                    f"closing at the next 09:16 window. Verify in Kite.",
                    "severity": "error"})
            except Exception:
                pass
        write_audit_log(f"[IC][{self.sid}][ENGINE] carry restored (entry_date="
                        f"{entry_date_s} gap_days={gap_days})")
        ic_carry_store.clear_session(self.sid)   # superseded by the carry restore

    # ------------------------------------------------------------------
    def _restore_session_if_any(self):
        payload = ic_carry_store.load_session(self.sid)
        if payload is None:
            if ic_carry_store.session_exists(self.sid):
                record_alert("IC_SESSION_UNREADABLE",
                             f"{self.sid}: mid-session snapshot present but "
                             "unreadable — verify open positions manually.",
                             severity="error", strategy_id=self.sid)
            return
        entry_date_s = str(payload.get("entry_date") or "")
        today_s = now_ist().strftime("%Y-%m-%d")
        try:
            gap_days = (now_ist().date() - date.fromisoformat(entry_date_s)).days
        except Exception:
            gap_days = 0

        if gap_days > CARRY_REFUSE_GAP_DAYS:
            record_alert("IC_SESSION_STALE",
                         f"{self.sid}: session snapshot is {gap_days} days old — "
                         f"NOT auto-restored. Verify positions manually.",
                         severity="error", strategy_id=self.sid)
            return

        adopt = entry_date_s != today_s
        ok = self.gm.restore_session_payload(payload, adopt_as_carry=adopt)
        if not ok:
            record_alert("IC_SESSION_RESTORE_FAIL",
                         f"{self.sid}: mid-session restore FAILED — verify open "
                         "positions manually.",
                         severity="error", strategy_id=self.sid)
            return
        if payload.get("adj_open") and not self.gm.has_open_group():     # ── ADJ_PART_FILL_20270102 ── nothing is open, only a buy is still
            write_audit_log(f"[IC][{self.sid}][ENGINE] the condor is closed, a buy of it is still followed (entry_date={entry_date_s})")
            return                                                       # asked about: what becomes of it, process_due tells the user
        if adopt:
            record_alert("IC_SESSION_ADOPTED",
                         f"{self.sid}: adopted a {entry_date_s} session that "
                         f"never carry-committed (app died before the "
                         f"15:45:30 commit) — "
                         f"treating as overnight carry; closes at the next "
                         f"open window.",
                         severity="error", strategy_id=self.sid)
            try:
                from app.api.telegram_api import notify_critical
                notify_critical({"message":
                    f"{self.sid}: restart adopted an uncommitted {entry_date_s} "
                    f"session as an overnight carry — it will be squared "
                    f"off at the next 09:16 window. Verify in Kite.",
                    "severity": "error"})
            except Exception:
                pass
        else:
            record_alert("IC_SESSION_RESTORED",
                         f"{self.sid}: mid-session restart — today's open group "
                         "restored and under management again.",
                         severity="info", strategy_id=self.sid)
        write_audit_log(f"[IC][{self.sid}][ENGINE] session restored (entry_date="
                        f"{entry_date_s} adopt_as_carry={adopt})")

    # ------------------------------------------------------------------
    # ADJ chain provider (DA3): fresh snapshot at activation time
    # ------------------------------------------------------------------
    def _chain_provider(self):
        kite_data = self.broker.get_data_kite()
        api_key, access_token = self._data_creds()
        expiry, rows, ltps = snapshot_weekly_chain(
            kite_data, api_key, access_token,
            strike_range=self._wing_reach())   # ── WING_REACH_20261111 ──
        if expiry is None or (rows and not any((v or 0) > 0 for v in (ltps or {}).values())):      # ── ENTRY_ON_TIME_20270101 ── (DEF-444)
            return None, [], [], {}                # contracts, and not one price: no answer, not "no strike under the cap"
        ce, pe, tokens = build_chain_candidates(rows, ltps)
        return expiry, ce, pe, tokens

    # ------------------------------------------------------------------
    def _step(self, now: datetime) -> float:
        """One scheduler iteration. Returns seconds to sleep."""
        self._wake_at = None                                    # ── ENTRY_ON_TIME_20270101 ──
        # ── TRADING_DAY_GATE_20260816 BEGIN ── (2026-08-15 incident #2:
        # Saturday morning machine cancelled a Friday carry's GTTs and
        # hammered morning_square_off against a closed exchange — the
        # machine was date+clock gated but calendar-blind). On a
        # non-trading day the WHOLE step idles: no entry, no carry
        # machine, no premarket GTT teardown, no session-end re-commit.
        # Carried legs are FROZEN exactly as an overnight process holds
        # them (carry_hold on) — GTTs stay armed, the machine arms on
        # the next genuine session. Fail OPEN on gate error: blocking a
        # real Monday square-off is worse than weekend noise
        # (is_trading_day itself never raises).
        try:
            from app.utils.market_hours import is_trading_day
            if not is_trading_day(now.date()):
                if self.gm.has_carried_open():
                    self.gm.set_carry_hold(True)
                d = now.strftime("%Y-%m-%d")
                if self._non_trading_logged != d:
                    self._non_trading_logged = d
                    write_audit_log(f"[IC][{self.sid}][GATE] non-trading "
                                    f"day ({d}) — engine idle; carried "
                                    f"legs (if any) frozen with GTTs "
                                    f"armed")
                return 60.0
        except Exception as e:
            write_audit_log(f"[IC][{self.sid}][GATE_ERR] {e!r} — "
                            f"proceeding as trading day")
        # ── TRADING_DAY_GATE_20260816 END ──
        cfg          = self._cfg()
        entry_hm     = cfg.get("entry_time", "09:18")
        grace        = int(cfg.get("entry_late_grace_s", ENTRY_GRACE_S))
        exit_mode    = str(cfg.get("exit_mode", "NEXT_OPEN") or "NEXT_OPEN").upper()
        next_open_hm = cfg.get("next_open_time", "09:16")
        expiry_hm    = cfg.get("expiry_exit_time", "15:28")
        legacy_hm    = cfg.get("exit_time", "15:28")
        today        = now.strftime("%Y-%m-%d")

        # ── IC_CARRY_FLAG_20260814 BEGIN ── (D2/D3) session-rollover
        # reconcile: on every date change (midnight IST for a process that
        # survives the night; first iteration after boot) verify that a
        # committed carry from a PRIOR date has its open legs flagged
        # carried, so the carry-morning machine below can arm. This is the
        # date-stamped self-heal for the 2026-08-14 incident class: a book
        # committed at 15:40:30 whose flags diverged (pre-fix build, or any
        # future path) is promoted here instead of silently bypassing the
        # 09:16 square-off.
        if self._session_date != today:
            self._session_date = today
            self._reconcile_carry_flags(today)
        # ── IC_CARRY_FLAG_20260814 END ──

        # 0) scheduled MTC / adjustment activations — every iteration
        # ── IC4_ICEFIELD_20261211 ── also while a second condor waits on a closed group
        if self.gm.has_open_group() or getattr(self.gm, "second_pending", lambda: False)():
            try:                                     # ── CONTRACT_LIST_20261229 ── before anything that is due
                self._settle_open_drop(now)
            except Exception as e:
                write_audit_log(f"[IC][{self.sid}][OPEN_DROP] {e!r} — the price at entry decides")
                try:                                 # an adjustment never waits for good, and this loop never stops here
                    self.gm.settle_open_drop_as_is()
                except Exception:
                    pass
            self.gm.process_due(int(time.time()))

        # 1) CARRY MORNING state machine
        if self.gm.has_carried_open():
            # ── SAME-DAY RESTART GUARD (2026-07-30 incident) ──────────────
            # An evening restart on the ENTRY DAY restores the carried group
            # (DA1) — but "NEXT_OPEN" means the NEXT SESSION, and this
            # machine was purely clock-gated: at 15:46 it saw "past 09:16"
            # and squared the carry off the same day it was committed. The
            # morning machine is legal only STRICTLY AFTER the carry's
            # entry date; on the entry day itself the legs are held exactly
            # as an unrestarted process holds them — GTTs armed, no
            # teardown, normal evening tick handling, machine arms at the
            # next boot/iteration on a later date. Unknown entry date
            # (legacy payload) falls through to the machine — closing is
            # the safer failure for a stale carry.
            ced = None
            try:
                ced = self.gm.carry_entry_date()
            except Exception:
                ced = None
            if ced and today <= ced:
                self.gm.set_carry_hold(False)
                # fall through to steps 2–4 (entry stays blocked by the
                # open-book gate; session-end commit is idempotent)
            else:
                return self._carry_morning_step(now, today, next_open_hm)

        return self._post_carry_step(now, today, cfg, entry_hm, grace,
                                     exit_mode, expiry_hm, legacy_hm)

    # ------------------------------------------------------------------
    def _carry_morning_step(self, now: datetime, today: str,
                            next_open_hm: str) -> float:
        """The original carry-morning machine, verbatim — reached only on a
        date STRICTLY AFTER the carry's entry date (or unknown entry date)."""
        if True:
            next_open_dt = hm_to_dt(next_open_hm, now)
            open_0915_dt = hm_to_dt("09:15", now)

            if now < open_0915_dt:
                # 1a. pre-market GTT teardown (retry until clear; idempotent)
                #     from 09:14 only (PREMARKET_0914_20261116)
                self.gm.set_carry_hold(True)
                if (now >= hm_to_dt(PREMARKET_TEARDOWN_HM, now)
                        and self._premarket_clear_date != today):
                    try:
                        if self.gm.premarket_cancel_gtts():
                            self._premarket_clear_date = today
                    except Exception as e:
                        write_audit_log(f"[IC][{self.sid}][ENGINE][PREMARKET_ERR] {e!r}")
                return IDLE_POLL_S

            if now < next_open_dt:
                # 1b. FIRST-CANDLE HOLD: prices for the UI, no exits.
                self.gm.set_carry_hold(True)
                if self._premarket_clear_date != today:
                    # degraded: teardown never completed pre-market (broker
                    # late?) — keep trying, a GTT firing here violates the
                    # first-candle rule and must stay loud.
                    try:
                        if self.gm.premarket_cancel_gtts():
                            self._premarket_clear_date = today
                    except Exception as e:
                        write_audit_log(f"[IC][{self.sid}][ENGINE][PREMARKET_ERR] {e!r}")
                self._poll_ltps(update_only=True)
                return MORNING_POLL_S

            # 1c. >= next_open: the SOLE exit executor, retry loop (DA2)
            self.gm.set_carry_hold(False)
            remaining = self.gm.morning_square_off()
            if remaining > 0:
                if self._morning_incomplete_since is None:
                    self._morning_incomplete_since = now
                stuck_s = (now - self._morning_incomplete_since).total_seconds()
                if (stuck_s >= MORNING_ALERT_GRACE_S and
                        time.time() - self._last_morning_alert_ts >= MORNING_ALERT_EVERY_S):
                    self._last_morning_alert_ts = time.time()
                    record_alert("IC_MORNING_STUCK",
                                 f"{self.sid}: morning square-off retrying — "
                                 f"{remaining} carried leg(s) still open.",
                                 severity="error", strategy_id=self.sid)
                    try:
                        from app.api.telegram_api import notify_critical
                        notify_critical({"message":
                            f"{self.sid}: 09:16 square-off NOT complete — "
                            f"{remaining} leg(s) still open, retrying. "
                            f"Check broker session / Kite.",
                            "severity": "error"})
                    except Exception:
                        pass
                return MORNING_POLL_S
            # carry fully closed → normal day continues next iteration
            self._morning_incomplete_since = None
            return MORNING_POLL_S

    # ── IC_CARRY_FLAG_20260814 BEGIN ──────────────────────────────────
    def _reconcile_carry_flags(self, today: str):
        """(D2/D3) Committed carry from a prior date whose open legs are
        NOT flagged carried → promote them and say so loudly. Runs on
        date rollover / first iteration; cheap and idempotent."""
        try:
            if not self.gm.carry_committed():
                return
            ced = self.gm.carry_entry_date()
            if not ced or ced >= today:
                return                      # entry day itself: guard in _step rules
            if not self.gm.has_open_group() or self.gm.has_carried_open():
                return                      # nothing open / already consistent
            n = self.gm.promote_committed_to_carried()
            if n:
                write_audit_log(f"[IC][{self.sid}][ENGINE][ROLLOVER] promoted {n} "
                                f"committed-but-unflagged leg(s) to carried "
                                f"(entry_date={ced}) — morning machine armed")
                record_alert("IC_CARRY_RECONCILED",
                             f"{self.sid}: overnight book from {ced} was open but "
                             f"not flagged carried — reconciled; it will be "
                             f"squared off at the next open window.",
                             severity="warning", strategy_id=self.sid)
        except Exception as e:
            write_audit_log(f"[IC][{self.sid}][ENGINE][ROLLOVER_ERR] {e!r}")
    # ── IC_CARRY_FLAG_20260814 END ────────────────────────────────────

    # ------------------------------------------------------------------
    def _post_carry_step(self, now: datetime, today: str, cfg: dict,
                         entry_hm: str, grace: int, exit_mode: str,
                         expiry_hm: str, legacy_hm: str) -> float:
        # ── IC_CARRY_FLAG_20260814 BEGIN ── (D4) zombie-carry tripwire:
        # an OPEN leg entered on a PRIOR date must never be managed by the
        # normal-day path — that is exactly the bypassed-morning-machine
        # state (2026-08-14 incident). Fail LOUD, promote, and hand the
        # next iteration to the carry-morning machine. With D1+D2/D3 in
        # place this should never fire; it is the last-line alarm.
        try:
            core = self.gm.current_group()
            stale = bool(core) and any(
                l.entry_date and l.entry_date < today
                for l in core.open_legs())
        except Exception:
            stale = False
        if stale:
            promoted = self.gm.promote_committed_to_carried()
            if time.time() - self._zombie_alert_ts >= MORNING_ALERT_EVERY_S:
                self._zombie_alert_ts = time.time()
                write_audit_log(f"[IC][{self.sid}][ENGINE][ZOMBIE_CARRY] prior-day "
                                f"open leg(s) reached the normal-day path — "
                                f"promoted {promoted}; routing to morning machine")
                record_alert("IC_CARRY_NOT_SQUARED_OFF",
                             f"{self.sid}: prior-day position was OPEN past the "
                             f"morning square-off window — reconciled now; it "
                             f"will be closed at/after the open window. Verify "
                             f"positions.",
                             severity="error", strategy_id=self.sid)
                try:
                    from app.api.telegram_api import notify_critical
                    notify_critical({"message":
                        f"{self.sid}: CARRY NOT SQUARED OFF — a prior-day "
                        f"position was still open outside the morning close "
                        f"machine. Auto-reconciled; verify in Kite/panel NOW.",
                        "severity": "error"})
                except Exception:
                    pass
            return MORNING_POLL_S
        # ── IC_CARRY_FLAG_20260814 END ──
        # 2) entry window — attempt NOT consumed while the book is open,
        #    and NOT consumed on TRANSIENT broker failures (2026-07-29 fix:
        #    a data-session refresh race at 09:18:02 consumed the whole day
        #    while 118s of grace remained). _attempt_entry returns "RETRY"
        #    for transient conditions (broker not ready, session/creds race,
        #    chain snapshot failure) and "FINAL" for definitive outcomes
        #    (opened, OFF, degraded config, selection skip, entry dead).
        #    LATE still hard-consumes — the grace window bounds all retries.
        if self._attempt_date != today:
            state = entry_window_state(now, entry_hm, grace)
            if state == "BEFORE":                               # ── ENTRY_ON_TIME_20270101 ──
                self._wake_at = hm_to_dt(entry_hm, now)
                if str(cfg.get("trade_execution_mode") or "PAPER").strip().upper() != "OFF":
                    warm_list()
                if (self._wake_at - now).total_seconds() <= OLD_STOPS_S:
                    self._old_stops_off()                       # ── OWN_STOP_20270102 ──
            if state == "IN_WINDOW":
                if self.gm.has_open_group():
                    # carry-morning overrun (D8: block until resolved).
                    if time.time() - self._entry_wait_logged_ts >= 30:
                        self._entry_wait_logged_ts = time.time()
                        write_audit_log(f"[IC][{self.sid}][ENGINE] entry window open but "
                                        "book not flat — waiting (D8)")
                    return MORNING_POLL_S
                result = self._attempt_entry(cfg)
                if result == "RETRY":
                    if self._retry_alert_date != today:
                        self._retry_alert_date = today
                        record_alert("IC_ENTRY_RETRY",
                                     f"{self.sid}: transient broker/data issue at "
                                     "entry time — retrying inside the grace "
                                     f"window (until {entry_hm} +{grace}s).",
                                     severity="warning",
                                     strategy_id=self.sid)
                    return MORNING_POLL_S   # tight retry inside the window
                self._attempt_date = today
                ic_carry_store.mark_entry_day(self.sid, today)   # ── IC_LATE_ALERT_20261230 ──
                return IDLE_POLL_S
            if state == "LATE":
                self._attempt_date = today
                write_audit_log(f"[IC][{self.sid}][ENGINE] woke LATE (> {grace}s past "
                                f"{entry_hm}) — skipping day (late-entry guard)")
                mode = self._missed_mode(today)   # ── IC_LATE_ALERT_20261230 ── the day is skipped either way; only a real miss is said
                if mode:
                    record_alert("IC_LATE_SKIP",
                                 f"{self.sid}: engine past entry window ({entry_hm} "
                                 f"+{grace}s) — no entry today",
                                 severity="warning", strategy_id=self.sid, mode=mode)
                    ic_carry_store.mark_entry_day(self.sid, today)
                return IDLE_POLL_S

        # 3) session-end handling for TODAY-entered legs
        if self.gm.has_open_group():
            if exit_mode == "EOD":
                # legacy continuous backstop — full square-off
                if now >= hm_to_dt(legacy_hm, now):
                    write_audit_log(f"[IC][{self.sid}][ENGINE] EOD backstop firing (legacy)")
                    self.gm.force_square_off_all(reason="EOD")
                    return IDLE_POLL_S
            else:
                # NEXT_OPEN: expiry-day 15:28 closes ONLY today's expiring
                # legs (DA5) — continuous backstop.
                if now >= hm_to_dt(expiry_hm, now):
                    n = self.gm.expiry_square_off(today)
                    if n:
                        write_audit_log(f"[IC][{self.sid}][ENGINE] expiry square-off "
                                        f"closed {n} leg(s)")
                # carry commit strictly after session end
                h, m, s = CARRY_COMMIT_HM_S
                commit_dt = now.replace(hour=h, minute=m, second=s, microsecond=0)
                if now >= commit_dt and self.gm.has_open_group() \
                        and not self.gm.carry_committed():
                    mode = "PAPER" if self.gm.is_paper() else "LIVE"
                    ok = self.gm.commit_carry(mode)
                    write_audit_log(f"[IC][{self.sid}][ENGINE] carry commit → {ok}")
                    return IDLE_POLL_S

        # 4) open-group price watch
        if self.gm.has_open_group():
            self._poll_ltps()
            return OPEN_POLL_S

        return IDLE_POLL_S

    # ------------------------------------------------------------------
    def _old_stops_off(self) -> None:
        """── OWN_STOP_20270102 ── (DEF-467) The entry goes around an option in which an old stop order of the last condor is still armed. From the
        close at 09:16 until the entry nobody looked whether it still is: Zerodha's stop-order service can be back, or the user has deleted it in
        Kite as the message asks. So it is tried again here (GttKillList: at most every 25 seconds), on a thread of its own: neither Zerodha nor
        Telegram holds up the entry."""
        try:
            if len(getattr(self.gm, "_gtt_kill", None) or ()) and not (self._old_stops and self._old_stops.is_alive()):
                self._old_stops = threading.Thread(target=self.gm._gtt_kill_retry, daemon=True, name=f"{self.sid}-old-stops")
                self._old_stops.start()
        except Exception as e:                                  # (the entry goes around them, as it does without this)
            write_audit_log(f"[IC][{self.sid}][ENGINE] the old stop orders were not tried: {e!r}")

    # ------------------------------------------------------------------
    def _missed_mode(self, today: str) -> str:
        """── IC_LATE_ALERT_20261230 ── (DEF-417) "live" or "paper" when today's entry was really missed, "" when there is nothing to
        say: the entry time was dealt with before this start of the app, the market is closed, or the strategy is OFF.
        Whatever cannot be read counts as missed: a miss that is not said is worse than one said twice."""
        try:
            if ic_carry_store.entry_day_marked(self.sid, today):
                return ""
            from app.utils.market_hours import is_market_open
            if not is_market_open():
                return ""
            raw = str(load_strategy_config(self.sid).get("trade_execution_mode") or "PAPER").strip().upper()
            return "" if raw == "OFF" else "live" if "LIVE" in raw else "paper"   # PAPER_LIVE: a real order was missed too
        except Exception:
            return "live"

    def _attempt_entry(self, cfg: dict) -> str:
        """Returns "FINAL" (attempt is consumed — opened, or a definitive
        skip) or "RETRY" (transient broker/data failure — the _step loop
        keeps retrying until the grace window expires). Fail-closed
        decisions (degraded config, OFF, market closed) stay FINAL per the
        original doctrine; only conditions that a few seconds can genuinely
        cure are RETRY."""
        # DEGRADED-READ GUARD (HA precedent: _ex loader for the mode-
        # sensitive decision).
        try:
            cfg_ex, degraded = load_strategy_config_ex(self.sid)
            if degraded:
                write_audit_log(f"[IC][{self.sid}][ENGINE] CONFIG DEGRADED at entry — "
                                "skipping day (fail closed)")
                record_alert("IC_MODE_DEGRADED",
                             f"{self.sid}: config unreadable at entry time — day "
                             "SKIPPED (fail closed). Check the config file.",
                             severity="error", strategy_id=self.sid)
                try:
                    from app.api.telegram_api import notify_critical
                    notify_critical({"message":
                        f"{self.sid}: config unreadable at entry time — no entry "
                        "today (fail closed).", "severity": "error"})
                except Exception:
                    pass
                return "FINAL"
            cfg = cfg_ex   # clean read is authoritative for this attempt
        except Exception as e:
            write_audit_log(f"[IC][{self.sid}][ENGINE] config read raised {e!r} — skip day")
            return "FINAL"

        raw_mode = (cfg.get("trade_execution_mode") or "PAPER").strip().upper()
        if raw_mode == "OFF":
            write_audit_log(f"[IC][{self.sid}][ENGINE] mode=OFF — no entry today")
            return "FINAL"

        mode, degraded = resolve_execution_mode(self.sid)
        if degraded:
            record_alert("IC_MODE_DEGRADED",
                         f"{self.sid}: config unreadable — forced PAPER this session",
                         severity="error", strategy_id=self.sid)

        # ── ENTRY_ON_TIME_20270101 ── (DEF-459) LIVE a moment ago, and not now: a file that cannot be read for an instant counts as Paper,
        # and a LIVE day would quietly become a paper one
        if mode != "LIVE" and raw_mode in ("LIVE", "PAPER_LIVE"):
            write_audit_log(f"[IC][{self.sid}][ENGINE] the settings said {raw_mode}, and a moment later they did not (changed, or not readable) — "
                            "RETRYING inside grace window")
            return "RETRY"

        # ── TRADING_DAY_GATE_20260816 ── market-day sanity, now FAIL
        # CLOSED (entry-path doctrine: doubt → no entry today) and
        # holiday-aware (is_market_open routes through the trading-day
        # gate). The old `except: pass` fail-open armed entries on any
        # import hiccup.
        try:
            from app.utils.market_hours import is_market_open
            if not is_market_open():
                write_audit_log(f"[IC][{self.sid}][ENGINE] market closed — no entry")
                return "FINAL"
        except Exception as e:
            write_audit_log(f"[IC][{self.sid}][ENGINE] market-open check "
                            f"raised {e!r} — no entry today (fail closed)")
            return "FINAL"

        try:
            if not self.broker.is_ready():
                write_audit_log(f"[IC][{self.sid}][ENGINE] broker not ready at entry — "
                                "RETRYING inside grace window")
                return "RETRY"
            kite_data = self.broker.get_data_kite()
            api_key, access_token = self._data_creds()
        except Exception as e:
            write_audit_log(f"[IC][{self.sid}][ENGINE] broker access failed: {e} — "
                            f"RETRYING inside grace window")
            return "RETRY"

        began = now_ist()                                  # ── ENTRY_ON_TIME_20270101 ──
        expiry, rows, ltps = snapshot_weekly_chain(
            kite_data, api_key, access_token,
            strike_range=self._wing_reach())   # ── WING_REACH_20261111 ──
        # ── ENTRY_ON_TIME_20270101 ── (DEF-444) contracts, and not one price: an answer like that used to cost the whole day
        if expiry is None or (rows and not any((v or 0) > 0 for v in (ltps or {}).values())):
            # Session-refresh races and instruments-regeneration windows land
            # here (2026-07-29 incident: InputException at 09:18:02 while the
            # data session refreshed at 09:18:02 and instruments.csv rebuilt
            # 09:18:02–04). A few seconds cures all of them.
            write_audit_log(f"[IC][{self.sid}][ENGINE] chain snapshot failed — RETRYING "
                            "inside grace window")
            return "RETRY"

        legs_cfg = cfg.get("legs") or DEFAULT_LEGS
        ce, pe, tokens = build_chain_candidates(rows, ltps)
        # ── OPEN_GUARD_20261217 ── LIVE: no leg on a contract held on the
        # other side on this account (any strategy, this one too) — the next
        # strike is taken; holdings that cannot be read → RETRY inside the
        # grace window (never opened blind). The contracts are claimed in
        # enter_day(); one taken in the same instant is selected around.
        _og_skip, _og_why = (self.gm.og_entry_skip(mode) if hasattr(self.gm, "og_entry_skip")
                             else (None, None))
        if _og_why:
            return "RETRY"
        _og_left = 3
        while True:
            selection = select_ic_strikes(legs_cfg, ce, pe, tokens, expiry, skip=_og_skip)
            try:                                           # ── PICK_RECORD_20261218 ── (TD-297) what the pick saw: log only
                from app.engine import pick_record as _PR
                _PR.note_ic(self.sid, mode, "ENTRY", legs_cfg, ce, pe, selection)
            except Exception:
                pass

            # ── IC4_ICEFIELD_20261211 ── today's adjustment switch, decided
            # before the first order (one quote; unreadable → adjustments on), settled by the last candle before the entry.
            if selection.ok:
                try:
                    self.gm.set_open_drop_block(self._open_drop_reason(cfg, kite_data))
                except Exception as e:
                    write_audit_log(f"[IC][{self.sid}][OPEN_DROP] check raised {e!r} — adjustments on")
                    self.gm.set_open_drop_block(None)
                _pct = self._open_drop_pct(cfg)          # ── CONTRACT_LIST_20261229 ── the candle has the last word
                if _pct:
                    self._open_drop_next = self._open_drop_since = 0.0
                    self.gm.await_open_drop({"entry_ts": int(hm_to_dt(cfg.get("entry_time", "09:18"), now_ist()).timestamp()),
                                             "pct": _pct})

            with entry_turn(self.sid, mode):                # ── ENTRY_ON_TIME_20270101 ──
                if too_old(began, now_ist()):
                    write_audit_log(f"[IC][{self.sid}][ENGINE] the prices are too old (the computer slept, or a request hung) — RETRYING inside grace window")
                    return "RETRY"
                opened = self.gm.enter_day(selection, mode=mode)
            _ref = getattr(self.gm, "og_refused", None)     # ── OPEN_GUARD_20261217 ──
            if not _ref:
                break
            _og_left -= 1
            if str(_ref[0]).startswith("UNKNOWN") or _og_left <= 0:
                write_audit_log(f"[IC][{self.sid}][OPEN_GUARD] entry not sent ({_ref[0]}) — "
                                f"RETRYING inside grace window")
                return "RETRY"
            self.gm.og_lose(_ref[1])
        write_audit_log(f"[IC][{self.sid}][ENGINE] entry attempt mode={mode} opened={opened}")
        return "FINAL"

    # ── IC4_ICEFIELD_20261211 ──────────────────────────────────────
    # ── CONTRACT_LIST_20261229 ── (TD-416, DEF-402; Anbu, 29 Dec 2026: "09:17 candle close")
    # adjust_open_drop_pct (percent, 0 = off): NIFTY's move from today's open to the close of the last 1-minute candle before
    # the entry time. Down MORE than the setting → no adjustment buys and no second condor today. The backtest's rule.
    # WAS: the last price at the second of the entry. On 29 Dec the VPS entered 13 s after the Mac, in a bounce: -0.17% against
    # -0.25%, and two adjustment legs were bought with real money that the rule forbids.
    # The condor does not wait for that candle: the price at entry is the first verdict, the candle replaces it a few seconds
    # later. An adjustment buy opens a minute after a stop at the earliest, and never before the verdict is final.
    def _open_drop_pct(self, cfg) -> float:
        try:
            pct = float(cfg.get("adjust_open_drop_pct") or 0)
        except (TypeError, ValueError):
            pct = 0.0
        return pct if pct > 0 and bool(cfg.get("adjust_on_sl", False)) else 0.0

    @staticmethod
    def _open_drop_why(o: float, last: float, pct: float, at: str) -> Optional[str]:
        mv = (last - o) / o * 100.0
        return (f"NIFTY {mv:+.2f}% from today's open {o:.1f} {at} (limit -{pct:g}%)") if mv < -pct else None

    def _open_drop_reason(self, cfg, kite) -> Optional[str]:
        """The first verdict, from the price at entry. A quote that cannot be read keeps the adjustments on."""
        pct = self._open_drop_pct(cfg)
        if not pct:
            return None
        key = "NSE:NIFTY 50"
        o = ltp = 0.0
        err = None
        try:
            q = (kite.quote([key]) or {}).get(key) or {}
            o = float((q.get("ohlc") or {}).get("open") or 0)
            ltp = float(q.get("last_price") or 0)
        except Exception as e:
            err = e
        if o <= 0 or ltp <= 0:
            write_audit_log(f"[IC][{self.sid}][OPEN_DROP] NIFTY open/LTP unreadable at entry "
                            f"(open={o} ltp={ltp} err={err!r}) — the candle decides")
            return None
        why = self._open_drop_why(o, ltp, pct, "at entry")
        write_audit_log(f"[IC][{self.sid}][OPEN_DROP] at entry NIFTY {(ltp - o) / o * 100.0:+.2f}% from open {o:.1f} "
                        f"(limit -{pct:g}%): adjustments {'off' if why else 'on'} until the last candle before the entry is read")
        return why

    def _settle_open_drop(self, now: datetime) -> None:
        """Reads the last candle before the entry and makes the verdict final. Every loop until it is done."""
        chk = self.gm.open_drop_check()
        if not chk:
            return
        ts, entry_ts, pct = now.timestamp(), int(chk["entry_ts"]), float(chk["pct"])
        if ts < max(entry_ts + OPEN_DROP_SETTLE_S, self._open_drop_next):
            return
        self._open_drop_next = ts + OPEN_DROP_RETRY_S
        self._open_drop_since = self._open_drop_since or ts          # the first look (after a restart: a new one)
        first, last = entry_ts - (entry_ts + 19800) % 86400 + (9 * 60 + 15) * 60, entry_ts - entry_ts % 60 - 60
        hm = datetime.fromtimestamp(last, IST).strftime("%H:%M")
        o = c = None
        why = ""
        try:
            from app.marketdata.kite_minutes import minute_candles
            rows = {r["ts"]: r for r in minute_candles(self.broker.get_data_kite(), 256265, first, last)}
            if first in rows and last in rows:
                o, c = float(rows[first]["open"]), float(rows[last]["close"])
            else:
                why = f"{len(rows)} candles, 09:15 or {hm} missing"
        except Exception as e:
            why = repr(e)
            self._open_drop_next = ts + OPEN_DROP_ERROR_S
        if o and c and o > 0 and c > 0:
            reason = self._open_drop_why(o, c, pct, f"at the {hm} close {c:.1f}")
            self.gm.settle_open_drop(reason)
            write_audit_log(f"[IC][{self.sid}][OPEN_DROP] NIFTY {(c - o) / o * 100.0:+.2f}% from open {o:.1f} to the {hm} close "
                            f"{c:.1f} (limit -{pct:g}%) — " + ("NO adjustments today" if reason else "adjustments on"))
            if reason:
                record_alert("IC_OPEN_DROP",
                             f"{self.sid}: {reason} — no adjustment buys today; the condor trades as usual",
                             severity="info", strategy_id=self.sid)
            return
        if ts < self._open_drop_since + OPEN_DROP_GIVE_UP_S:
            write_audit_log(f"[IC][{self.sid}][OPEN_DROP] the {hm} candle is not there yet ({why}) — asked again")
            return
        # not to be had: the price at entry stays the verdict of the day
        reason = self.gm.settle_open_drop_as_is()
        write_audit_log(f"[IC][{self.sid}][OPEN_DROP] the {hm} candle could not be read ({why}) — the price at entry decides: "
                        f"{reason or 'adjustments on'}")
        record_alert("IC_OPEN_DROP_UNREAD",
                     f"{self.sid}: NIFTY's {hm} candle could not be read, so the price at entry decides the opening-drop check: "
                     + (f"{reason}, no adjustment buys today" if reason else "adjustment buys stay on today"),
                     severity="warning", strategy_id=self.sid)

    def _data_creds(self):
        """api_key/access_token for instruments freshness check; best-effort."""
        try:
            k = self.broker.get_data_kite()
            return getattr(k, "api_key", None), getattr(k, "access_token", None)
        except Exception:
            return None, None

    # ------------------------------------------------------------------
    def _poll_ltps(self, update_only: bool = False):
        """REST-poll LTPs for open legs. update_only=True (first-candle
        hold): LTPStore refresh for the UI, NO exit evaluation."""
        core = self.gm.current_group()
        if core is None:
            return
        legs = core.open_legs()
        if not legs:
            return
        symbols = {}
        for leg in legs:
            rt = self.gm.leg_runtime(leg.leg_id)
            symbols[f"NFO:{leg.symbol}"] = (rt.get("token", 0), leg.symbol)
        try:
            kite = self.broker.get_data_kite()
            data = kite.ltp(list(symbols.keys()))
        except Exception as e:
            write_audit_log(f"[IC][{self.sid}][ENGINE][LTP_POLL_ERR] {e}")
            beat(self.sid, prices_ok=False)                   # ── STILL_WORKING_20261224 ──
            return
        beat(self.sid, prices_ok=all_priced(data, symbols))   # ── STILL_WORKING_20261224 ──
        for key, (token, sym) in symbols.items():
            row = data.get(key) or {}
            ltp = float(row.get("last_price") or 0.0)
            if ltp <= 0:
                continue
            try:
                LTPStore.update(sym, ltp)
            except Exception:
                pass
            if not update_only:
                self.gm.on_tick(token, ltp)