# backend/app/engine/tsg/tsg_engine.py
#
# TSG_V1 — Engine (entry scheduler + minute evaluator)  — LD2/LD3/LD8
# ============================================================================
# Mirrors ic_engine.py minus everything TSG lacks (no carry, no GTTs, no
# MTC). One scheduled entry per day, then ONE evaluation per minute at
# hh:mm:02 on the last completed 1m close (LD2 — backtest parity), plus a
# continuous EOD backstop (APScheduler-silent-death mitigation, LD8).
#
# DAILY STATE MACHINE (poll loop, IST fixed +05:30, no pytz):
#   1. ENTRY WINDOW [entry_time, +grace]: resolve mode via
#      resolve_execution_mode (LIVE only when positively confirmed —
#      degraded reads alert and drop to PAPER), snapshot the weekly chain
#      (fail closed), gm.enter_day(). LATE skips the day with an alert.
#      ── ENTRY_ON_TIME_20270101 ── (TD-298) the chain is read when the entry
#      minute starts, not up to IDLE_POLL_S later: the backtest chooses its
#      strikes from the close of the minute before. LIVE, the orders wait for
#      a condor on the same account that closes last night's legs in that
#      minute (_let_condor_close). A chain that cannot be read is asked for
#      again while the window lasts (DEF-444). Mode, settings and clock are
#      looked at once more right before the orders (DEF-459).
#   2. OPEN BOOK: at each minute boundary (second >= 2, minute changed)
#      → gm.on_minute(now).
#   3. EOD: now >= exit_time → gm.square_off_all("EOD"), continuously
#      retried while anything stays open.
# ============================================================================

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.event_bus.audit_logger import write_audit_log
from app.event_bus.inapp_events import record_alert
from app.config.strategy_loader import load_strategy_config, load_strategy_config_ex
from app.risk.strategy_max_loss_guard import resolve_execution_mode

from app.db import paper_price_repair as PPR   # ── OUTAGE_CATCHUP_20261224 ── (DEF-262)
from app.engine.entry_turn import entry_turn, too_old   # ── ENTRY_ON_TIME_20270101 ──
from app.engine.tsg.tsg_manager import TsgManager, STRATEGY_ID
from app.execution import broker_truth as _BT   # ── TSG_CRASH_20261224 ──
from app.services.still_working import beat   # ── STILL_WORKING_20261224 ──

IST = timezone(timedelta(minutes=330))

IDLE_POLL_S = 5
OPEN_POLL_S = 2
DISPLAY_POLL_S = 4          # panel LTP/IV refresh cadence (display only)
ENTRY_GRACE_S = 120
# ── ENTRY_ON_TIME_20270101 ──
CHAIN_RETRY_S = 1           # a chain that could not be read is asked for again after this…
CHAIN_LAST_TRY_S = 10       # …until so little of the entry window is left: then the day is skipped with its alert
CONDOR_WAIT_S = 10          # LIVE: the longest wait for a condor that is closing (on the VPS it took up to 8 s)
CONDOR_LOOK_S = 0.2
RETRY_SAY_S = 10            # no prices for so long: the user is told that it is still asking


def now_ist() -> datetime:
    return datetime.now(IST)


def hm_to_dt(hm: str, ref: datetime) -> datetime:
    h, m = hm.strip().split(":")
    return ref.replace(hour=int(h), minute=int(m), second=0, microsecond=0)


def entry_window_state(now: datetime, entry_hm: str, grace_s: int) -> str:
    entry_dt = hm_to_dt(entry_hm, now)
    if now < entry_dt:
        return "BEFORE"
    if (now - entry_dt).total_seconds() <= grace_s:
        return "IN_WINDOW"
    return "LATE"


def nap(poll_s: float, wake_at: Optional[datetime], now: datetime) -> float:
    """── ENTRY_ON_TIME_20270101 ── the pause before the next pass: poll_s, or less when the entry minute starts before that."""
    return poll_s if wake_at is None else max(0.0, min(poll_s, (wake_at - now).total_seconds()))


class TsgEngine:

    _wake_at: Optional[datetime] = None        # ── ENTRY_ON_TIME_20270101 ── today's entry, while it is still to come
    _unread: Optional[str] = None              # the day on which the chain could not be read, until it can
    _retry_said: Optional[str] = None          # the day on which the user was told so
    _kept: Optional[str] = None                # the day on which an entry was tried, refused, and not given up

    def __init__(self, manager: TsgManager, broker_manager):
        self.gm = manager
        # ── TSG_V2_20261216 ── one engine class for the Tigris family: the id,
        # config and log tag come from the manager (TSG_V1: unchanged)
        self.sid = getattr(manager, "STRATEGY_ID", STRATEGY_ID)
        self.tag = getattr(manager, "_TAG", "TSG")
        self.broker = broker_manager
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_eval_minute: Optional[str] = None   # "YYYY-MM-DD HH:MM"
        self._last_display_ts: float = 0.0
        self._late_alert_date: Optional[str] = None
        # ── TRADING_DAY_GATE_20260816 ── once-per-date non-trading log
        self._non_trading_logged: Optional[str] = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop,
                                        name=("tsg-engine" if self.sid == STRATEGY_ID else f"{self.sid.lower()}-engine"), daemon=True)
        self._thread.start()
        write_audit_log(f"[{self.tag}][ENGINE] started")

    def stop(self):
        self._running = False

    def _cfg(self) -> dict:
        try:
            return load_strategy_config(self.sid) or {}
        except Exception:
            return {}

    def _chain(self):
        """snapshot_weekly_chain via broker creds; (None, [], {}) on any
        failure — the manager treats that as NO ENTRY (fail closed)."""
        try:
            from app.engine.ic.ic_selection import snapshot_weekly_chain
            kite = self.broker.get_data_kite()
            if kite is None:
                # NEVER silent (2026-08-03 lesson: the first live entry
                # attempt failed with no log line — only the manager's
                # generic NO_ENTRY alert). Name the actual cause.
                write_audit_log(f"[{self.tag}][CHAIN_FAIL] data kite unavailable "
                                "(broker not connected / not logged in)")
                return (None, [], {})
            # Creds are BEST-EFFORT (IC _data_creds pattern, off the kite
            # object itself): snapshot_weekly_chain only uses them for an
            # instruments-freshness check. Missing creds must NOT block
            # the entry — gating on them caused the 2026-08-03 09:16
            # NO_ENTRY with a healthy broker.
            api_key, access_token = self._data_creds(kite)
            # ── TSG_WING_GUARD_20261111 ── wider band than IC's ±1500.
            # 2026-11-11: spot ~25,350, 4 sessions to expiry — no PE <= the
            # ₹8 wing cap existed inside spot−1500, so L4 was silently
            # dropped and the day ran an unhedged put. The ₹8 CE wing that
            # was found sat ~1,450 pts out, i.e. on the band's edge too.
            # ±3000 ≈ 242 symbols: still ONE kite.quote call (cap 500).
            rng = float(self._cfg().get("chain_strike_range", 3000) or 3000)
            return snapshot_weekly_chain(kite, api_key, access_token,
                                         strike_range=rng)
        except Exception as e:
            write_audit_log(f"[{self.tag}][CHAIN_FAIL] {e!r}")
            return (None, [], {})

    def _data_creds(self, kite=None):
        try:
            k = kite if kite is not None else self.broker.get_data_kite()
            return (getattr(k, "api_key", None),
                    getattr(k, "access_token", None))
        except Exception:
            return (None, None)

    def _quote_many(self, symbols):
        try:
            kite = self.broker.get_data_kite()
            if kite is None or not symbols:
                return {}
            q = kite.quote([f"NFO:{s}" for s in symbols]) or {}
            out = {}
            for k, row in q.items():
                sym = k.split(":", 1)[-1]
                v = float((row or {}).get("last_price") or 0)
                if v > 0:
                    out[sym] = v
            # ── TSG_LTP_PUBLISH ── (2026-08-12) TSG was the only strategy
            # not publishing into LTPStore, so the Trades page (/ltp_snapshot)
            # and the Telegram position-update job could only price TSG rows
            # when SOME OTHER engine happened to publish the same symbols
            # (HA's wide WS universe, IC's chain poll). Whether that happened
            # depended on which tick engines won a WS slot on that machine —
            # hence identical builds showing LTP/gross on one friend's
            # machine and dashes on another's. Publishing here (the single
            # choke point for ALL TSG quoting: minute loop, entry, exits)
            # makes TSG rows self-sufficient on every machine, paper and
            # live, at zero extra network cost. Best-effort: a store failure
            # must never break quoting.
            try:
                from app.marketdata.ltp_store import LTPStore
                for sym, v in out.items():
                    LTPStore.update(sym, v)
            except Exception:
                pass
            return out
        except Exception as e:
            write_audit_log(f"[{self.tag}][QUOTE_FAIL] {e!r}")
            return {}

    # ── TSG_V2_ED2_20261217 ── the NIFTY index for TSG_V2's noon buy (None when unreadable)
    def _index_ltp(self):
        try:
            kite = self.broker.get_data_kite()
            if kite is None:
                return None
            q = kite.ltp(["NSE:NIFTY 50"]) or {}
            v = float((q.get("NSE:NIFTY 50") or {}).get("last_price") or 0)
            return v if v > 0 else None
        except Exception as e:
            write_audit_log(f"[{self.tag}][SPOT_FAIL] {e!r}")
            return None

    # ── ENTRY_ON_TIME_20270101 BEGIN ── (TD-298, DEF-444) ─────────────────
    def _mode_now(self, cfg: dict) -> str:
        """LIVE or PAPER as set at this moment, or OFF. "" = the settings file is there and cannot be read: nobody knows, ask again.
        (The loader then gives the built-in settings, PAPER with 10 lots, and resolve_execution_mode() takes them for the user's.)"""
        try:
            if load_strategy_config_ex(self.sid)[1]:
                write_audit_log(f"[{self.tag}][ENTRY] the settings cannot be read at this moment — asked again while the entry window lasts")
                return ""
        except Exception:
            pass
        mode, degraded = resolve_execution_mode(self.sid)
        if degraded:
            record_alert("TSG_MODE_DEGRADED",
                         f"{self.sid} config unreadable — degraded to "
                         "PAPER for today's entry",
                         severity="error", strategy_id=self.sid,
                         mode="paper")
        return "OFF" if str(cfg.get("trade_execution_mode", "OFF")).upper() == "OFF" else mode

    @staticmethod
    def _has_prices(chain) -> bool:
        expiry, rows, ltp = chain if chain else (None, [], {})
        return bool(expiry and rows and any((v or 0) > 0 for v in (ltp or {}).values()))

    @staticmethod
    def _warm_list() -> None:
        try:
            from app.engine.ic.ic_selection import warm_list
            warm_list()
        except Exception:
            pass

    def _note_chain(self) -> None:
        """The pick record names the second of these prices; the pick itself may come after the wait."""
        try:
            from app.engine import pick_record as _PR
            _PR.chain_read(self.sid)
        except Exception:
            pass

    def _mark_day(self, today: str) -> None:
        """The entry time of the day was dealt with: a later start of the app has nothing to say about it (as Icarus and Icefield,
        IC_LATE_ALERT_20261230). Read for the bell alone: no entry and no exit depends on it."""
        try:
            from app.engine.ic import ic_carry_store
            ic_carry_store.mark_entry_day(self.sid, today)
        except Exception as e:
            write_audit_log(f"[{self.tag}][ENTRY] entry day not noted: {e!r}")

    def _say_missed(self, cfg: dict, entry_hm: str, today: str) -> None:
        """(DEF-460) The day's entry was really missed: the app was not running, the computer slept, or a pass hung. It is skipped as
        before; what is new is that it is said, once. Nothing to say when Tigris is OFF, the market is closed, or the entry time was
        dealt with before this start of the app."""
        try:
            from app.engine.ic import ic_carry_store
            from app.utils.market_hours import is_market_open
            raw = str(cfg.get("trade_execution_mode", "OFF")).upper()
            if not is_market_open() or ic_carry_store.entry_day_marked(self.sid, today):
                return
            if raw == "OFF":                          # nothing to say; noted below, for it may be switched on later and the app restarted
                pass
            elif self._unread == today:               # it did ask, and no prices came
                self.gm.enter_day((None, [], {}), mode=self._mode_now(cfg) or "PAPER")
            else:
                kept = self._kept == today            # each try was refused (margin short, holdings or settings not readable), until the end
                self.gm._alert("TSG_SKIP" if kept else "TSG_LATE_SKIP",
                               f"{self.sid}: " + ("nothing could be opened before the entry window ended" if kept else
                                                  f"the app could not trade at the entry time ({entry_hm})") + " — NO ENTRY today",
                               severity="warning", mode="live" if "LIVE" in raw else "paper")
        except Exception as e:
            write_audit_log(f"[{self.tag}][ENTRY] missed day not said: {e!r}")
        self._mark_day(today)

    def _let_condor_close(self, chain) -> bool:
        """LIVE. Icarus and Icefield close last night's legs in this same minute, on the same account. Until they have bought back
        their shorts that margin is not free, and a contract they still hold is refused to us or mixed with ours (28 Dec 2026: our
        25300 PE, 31 Dec 2026: our wing 26200 CE). Our strikes come from `chain`, so they do not change by waiting. At most
        CONDOR_WAIT_S, then the entry goes on as it always did. True = it waited."""
        t0, first, why = time.monotonic(), "", ""
        try:
            condors = self._condors()
            mine = self._strikes(chain) if condors else set()
            while True:
                why = next((w for w in (self._in_the_way(sid, gm, mine) for sid, gm in condors) if w), "")
                if not why or time.monotonic() - t0 >= CONDOR_WAIT_S:
                    break
                first = first or why
                time.sleep(CONDOR_LOOK_S)
        except Exception as e:
            write_audit_log(f"[{self.tag}][ENTRY][CONDOR_WAIT] {e!r} — not waiting")
        if first:
            write_audit_log(f"[{self.tag}][ENTRY] strikes chosen, orders after {time.monotonic() - t0:.1f} s: {first}"
                            + (f"; still not done ({why}), the entry goes on" if why else ""))
        return bool(first)

    def _condors(self) -> list:
        """The LIVE condors on this account whose morning close is due. None running, or none licensed: nothing to wait for."""
        from app.engine.ic.ic_runtime import IC_STRATEGY_IDS, get_ic_manager
        now, out = now_ist(), []
        for sid in IC_STRATEGY_IDS:
            gm = get_ic_manager(sid)
            if gm is None or gm.is_paper() or not _BT._same_account(self.sid, sid):
                continue
            if now >= hm_to_dt(str((load_strategy_config(sid) or {}).get("next_open_time") or "09:16"), now):
                out.append((sid, gm))
        return out

    def _strikes(self, chain) -> set:
        """The contracts the caps give from this chain. Only to know what to wait for: the strikes are chosen in enter_day()."""
        expiry, rows, ltp = chain
        cfg, out = self._cfg(), set()
        last = str(expiry) == now_ist().date().isoformat()
        away = 0.0 if last else abs(float(cfg.get("wing_max_away", 0) or 0))     # Tigris 2's smaller limit for a wing, on all days but the last
        for leg in TsgManager._legs_cfg(cfg):
            cap = float(leg["premium_max"])
            if away and leg["action"] == "BUY":
                cap = min(cap, away)
            under = [(ltp.get(r["tradingsymbol"]) or 0, r["tradingsymbol"]) for r in rows if r.get("instrument_type") == leg["opt_type"]]
            under = [x for x in under if 0 < x[0] <= cap]
            if under:
                out.add(max(under, key=lambda x: x[0])[1])          # the first of two at one price, as select_strike takes it
        return out

    def _in_the_way(self, sid: str, gm, mine: set) -> str:
        """What this condor still has to do before we trade: "" = nothing."""
        core = gm.current_group()
        legs = core.open_legs() if core is not None else []
        for leg in legs:
            if leg.carried and leg.is_short:
                return f"{sid} still has to buy back {leg.symbol}"
        for lid, leg in list(core.legs.items()) if core is not None else ():      # a closed leg whose stop order could not be taken off:
            if leg.carried and leg.symbol in mine and gm.leg_runtime(lid).get("gtt_ids"):    # it would sell or buy into ours when it fires.
                return f"{sid} still has a stop order in {leg.symbol}"            # Once the condor is done, the guard knows of it (DEF-441)
        todays = {leg.symbol for leg in legs if not leg.carried}
        for sym in sorted(mine - todays):
            if sid in (_BT.LEDGER.holders(sym, self.sid) or {}):  # its open row in the trade book counts too, as for the guard
                return f"{sid} still holds {sym}"
        return ""
    # ── ENTRY_ON_TIME_20270101 END ──────────────────────────────────────

    # ── main loop ───────────────────────────────────────────────────────
    def _loop(self):
        self.gm.attach_quote_fn(self._quote_many)
        if hasattr(self.gm, "attach_spot_fn"):
            self.gm.attach_spot_fn(self._index_ltp)   # ── TSG_V2_ED2_20261217 ──
        while self._running:
            try:
                sleep_s = self._step(now_ist())
                beat(self.sid, None)            # ── STILL_WORKING_20261224 ──
            except Exception as e:
                write_audit_log(f"[{self.tag}][ENGINE][STEP_ERR] {e!r}")
                sleep_s = IDLE_POLL_S
            self._repair_paper()                      # ── OUTAGE_CATCHUP_20261224 ──
            time.sleep(nap(max(0.5, sleep_s), self._wake_at, now_ist()))       # ── ENTRY_ON_TIME_20270101 ──

    # ── OUTAGE_CATCHUP_20261224 ── (DEF-262) any hour, any day: closes still owed a real price
    _repair_at = 0.0

    def _repair_paper(self) -> None:
        if time.time() - self._repair_at < 60:
            return
        self._repair_at = time.time()
        try:
            if PPR.pending(self.sid):
                kite = self.broker.get_data_kite()
                if kite is not None:
                    self.gm.repair_paper_closes(kite)
        except Exception as e:
            write_audit_log(f"[{self.tag}][PAPER_REPAIR] {e!r}")

    def _step(self, now: datetime) -> float:
        self._wake_at = None                          # ── ENTRY_ON_TIME_20270101 ──
        # ── TRADING_DAY_GATE_20260816 BEGIN ── (2026-08-15 incident #1:
        # Saturday 09:16 entry-window evaluation on a stale Friday chain).
        # Non-trading day → NOTHING runs: no entry eval, no latch, no LATE
        # alert, no EOD backstop, no chain snapshot. Fail OPEN on a gate
        # error — a broken gate must never freeze the EOD backstop on a
        # real trading day (is_trading_day itself never raises; this
        # try is belt-and-braces around the import).
        try:
            from app.utils.market_hours import is_trading_day
            if not is_trading_day(now.date()):
                d = now.date().isoformat()
                if self._non_trading_logged != d:
                    self._non_trading_logged = d
                    write_audit_log(f"[{self.tag}][GATE] non-trading day "
                                    f"({d}) — engine idle")
                return 60.0
        except Exception as e:
            write_audit_log(f"[{self.tag}][GATE_ERR] {e!r} — proceeding as "
                            f"trading day")
        # ── TRADING_DAY_GATE_20260816 END ──
        cfg = self._cfg()
        entry_hm = str(cfg.get("entry_time", "09:16"))
        exit_hm = str(cfg.get("exit_time", "15:26"))
        grace_s = int(cfg.get("entry_late_grace_s", ENTRY_GRACE_S)
                      or ENTRY_GRACE_S)
        today = now.date().isoformat()

        # 3. EOD backstop — continuous while anything stays open (LD8)
        if now.strftime("%H:%M") >= exit_hm and self.gm.has_open_day():
            n = self.gm.square_off_all("EOD")
            if n:
                write_audit_log(f"[{self.tag}][EOD] squared off {n} leg(s)")
            return OPEN_POLL_S

        # ── TSG_CRASH_20261224 ── (DEF-245) no open day, but work left: an entry a restart
        # interrupted, or a LIVE exit not confirmed yet (its alert says "App retries every
        # minute"; with the day CLOSING or ABORTED nothing called on_minute for it)
        if (self.gm.unfinished() and not self.gm.has_open_day() and now.second >= 2
                and now.strftime("%Y-%m-%d %H:%M") != self._last_eval_minute and _BT.session_open()):
            self._last_eval_minute = now.strftime("%Y-%m-%d %H:%M")
            self.gm.on_minute(now)

        # 1. entry window
        if not self.gm.latched_today() and not self.gm.has_open_day():
            st = entry_window_state(now, entry_hm, grace_s)
            # ── ENTRY_ON_TIME_20270101 BEGIN ──
            if st == "BEFORE":
                self._wake_at = hm_to_dt(entry_hm, now)
                if str(cfg.get("trade_execution_mode", "OFF")).upper() != "OFF":
                    self._warm_list()
            if st == "IN_WINDOW":
                mode = self._mode_now(cfg)
                if mode == "OFF":
                    return IDLE_POLL_S
                if not mode:
                    self._kept = today
                    return CHAIN_RETRY_S
                began = now_ist()
                chain = self._chain()
                if not self._has_prices(chain):
                    self._unread = today
                    gone = (now + (now_ist() - began) - hm_to_dt(entry_hm, now)).total_seconds()
                    left = grace_s - gone
                    if left > CHAIN_LAST_TRY_S:       # (DEF-444) one refusal of Kite cost the whole day
                        write_audit_log(f"[{self.tag}][ENTRY] the option prices could not be read — asked again in "
                                        f"{CHAIN_RETRY_S} s (the entry window lasts {left:.0f} s more)")
                        if gone >= RETRY_SAY_S and self._retry_said != today:
                            self._retry_said = today
                            until = hm_to_dt(entry_hm, now) + timedelta(seconds=grace_s)
                            say = threading.Thread(target=self.gm._alert, kwargs=dict(severity="warning", mode=mode.lower()), daemon=True, args=(
                                "TSG_ENTRY_RETRY", f"{self.sid}: the option prices cannot be read. Nothing is traded yet; it asks again until about {until:%H:%M}."))
                            say.start()               # not in this thread: without a network each message hangs for ten seconds, and the prices wait
                            say.join(0.3)
                        return CHAIN_RETRY_S
                    chain = (None, [], {})            # "no prices", not "no strike under the cap"
                else:
                    self._unread = None
                    self._note_chain()
                    if mode == "LIVE":
                        self._let_condor_close(chain)
                    mode = self._mode_now(self._cfg())          # it may have been changed while the prices were read, or while it waited
                    if mode == "OFF":
                        return IDLE_POLL_S
                    if not mode:
                        self._kept = today
                        return CHAIN_RETRY_S
                with entry_turn(self.sid, mode):
                    if too_old(began, now_ist()):     # the computer slept, or the read hung: the next pass goes by the clock. It looks
                        return CHAIN_RETRY_S          # again, or says that the day was missed
                    self.gm.enter_day(chain, mode=mode)
                if self.gm.latched_today():
                    self._mark_day(today)
                else:
                    self._kept = today
                return OPEN_POLL_S
            # ── ENTRY_ON_TIME_20270101 END ──
            if st == "LATE" and self._late_alert_date != today:
                self._late_alert_date = today
                write_audit_log(f"[{self.tag}][ENTRY] window missed — day skipped")
                self._say_missed(cfg, entry_hm, today)      # ── ENTRY_ON_TIME_20270101 ── (DEF-460)
            return IDLE_POLL_S

        # 2. minute evaluator (LD2): hh:mm with second >= 2, once per minute
        if self.gm.has_open_day():
            evaluated = False
            if now.second >= 2:
                key = now.strftime("%Y-%m-%d %H:%M")
                if key != self._last_eval_minute:
                    self._last_eval_minute = key
                    self.gm.on_minute(now)
                    self._last_display_ts = time.time()
                    evaluated = True
            # display-only LTP/IV refresh between evaluations (never
            # evaluates exits — see TsgManager.refresh_display)
            if not evaluated and \
                    time.time() - self._last_display_ts >= DISPLAY_POLL_S:
                self._last_display_ts = time.time()
                try:
                    self.gm.refresh_display()
                except Exception as e:
                    write_audit_log(f"[{self.tag}][DISPLAY_ERR] {e!r}")
            return 1.0
        return IDLE_POLL_S