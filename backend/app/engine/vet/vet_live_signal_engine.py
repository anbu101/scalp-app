# backend/app/engine/vet/vet_live_signal_engine.py
#
# ── VET_V1 LIVE SIGNAL ENGINE ── (PST / TMA_V2 parity doctrine, verbatim)
# ============================================================================
# THE PARITY DESIGN: this engine contains NO signal logic of its own. At every
# completed 5-minute spot candle it re-runs the REAL backtest pipeline —
# app.backtest.engine.spot_resample.resample_spot + app.backtest.vet.vet_v1_engine
# .vet_states — over the day's growing 1m candle prefix with the prior N
# sessions as warmup, exactly as backtest_vet_runner does per day. Live
# signals therefore EQUAL backtest signals by construction, not by careful
# porting. The decision rule on top comes from vet_live_core.plan(), which is
# proven against a transcription of the runner's own decision block.
#
# WARMUP DEPTH (LD7): the backtest's warmup_sessions, verbatim — default 10.
# SMA(40)+ATR(40) on 5m needs ~40 bars (~1 session) to become valid at all,
# but the EMA10/20 chain and the CARRIED condition state both depend on how
# far back the replay started, so "enough for the SMA" is NOT enough for
# parity. The number here must equal the backtest's or signals diverge
# silently at the start of every day. It is asserted, not assumed.
#
# SESSION ANCHORING: resample_spot buckets from session_start + k*tf. Live
# must pass the SAME session_start_epoch (09:15 IST) the backtest uses, or
# every 5m bar is offset and the whole signal chain shifts. This is the single
# most likely source of a silent live/backtest divergence, so the anchor is
# computed in one place here and nowhere else.
#
# VALIDITY CONDITION — PREFIX STABILITY: a signal emitted for a completed 5m
# bar must never change as later candles append. vet_states is prefix-stable
# by construction (state at i reads bars[0..i] only), but the property is
# GUARDED at runtime anyway via vet_live_core.PrefixGuard: on any drift the
# engine FREEZES and emits nothing. Fail closed — never trade a signal stream
# that has already proven unreliable.
#
# ONLY COMPLETED CANDLES ENTER. The manager acts at the 5m boundary, mirroring
# the backtest's fill discipline (decision at 5m completion T, fill against
# the option close of the 1m bar stamped last1m_ts).
#
# ── VET_GAP_CLOSE_20261102 ── a bucket was "complete" only when its LAST
# minute (e.g. 14:39) arrived. When that one 1m spot candle never came (no
# tick in that minute / a feed blip), the bucket was never decided at all and
# the next decision came at the NEXT bucket's end — 5 minutes late.
# 2026-11-02 Velvet: the backtest flipped CE→PE at 14:39, the app at 14:44.
# Now the first minute of the NEXT bucket also closes the previous one: that
# bar is decided on the minutes it has (1 minute late, not 5), counted in
# status()["gap_closes"] and logged.
# ============================================================================

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

try:
    from app.backtest.engine.spot_resample import resample_spot
    from app.backtest.vet.vet_v1_engine import (
        EMA_FAST1_DEFAULT, EMA_FAST2_DEFAULT, RANGE_LEN_DEFAULT,
        TREND_LEN_DEFAULT, flip_guard_window_from_cfg, vet_states)
    from app.engine.vet.vet_live_core import HOLD, PrefixGuard, plan
except ImportError:                                        # standalone tests
    from spot_resample import resample_spot                 # type: ignore
    from vet_v1_engine import (                             # type: ignore
        EMA_FAST1_DEFAULT, EMA_FAST2_DEFAULT, RANGE_LEN_DEFAULT,
        TREND_LEN_DEFAULT, flip_guard_window_from_cfg, vet_states)
    from vet_live_core import HOLD, PrefixGuard, plan       # type: ignore

IST_OFFSET = 19800


def _log(msg: str) -> None:                    # ── VET_GAP_CLOSE_20261102 ──
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(msg)
    except Exception:
        pass
SESSION_OPEN_MIN = 9 * 60 + 15          # 09:15 IST


def session_start_epoch(any_ts_in_day: int) -> int:
    """09:15 IST of the calendar day containing `any_ts_in_day`.

    resample_spot anchors its buckets here; the backtest uses the same
    anchor. Getting this wrong shifts every 5m bar and silently changes
    every signal, so it lives in exactly one place.
    """
    ts = int(any_ts_in_day)
    day_start_utc = ((ts + IST_OFFSET) // 86400) * 86400 - IST_OFFSET
    return day_start_utc + SESSION_OPEN_MIN * 60


# ── VET_NEAR_OBS_20261106 BEGIN ── how far a bar is from each condition change
def bar_margins(bar, st) -> Dict:
    """Distances (index points) of one VALID bar from the two trend tests.

    to_up   > 0: the bar met the bullish test by that much (both open and close
                 above the channel top AND EMA fast1 above fast2); < 0: missed by it.
    to_down > 0: the same for the bearish test.
    The smaller of the two parts decides, because both must hold."""
    o, c = float(bar.open), float(bar.close)
    gap = float(st.ema_f1) - float(st.ema_f2)
    above = min(o, c) - float(st.ch_top)
    below = float(st.ch_bot) - max(o, c)
    return {"open": o, "close": c, "ch_top": float(st.ch_top), "ch_bot": float(st.ch_bot),
            "sma": float(st.sma_t), "ema_gap": round(gap, 2),
            "to_up": round(min(above, gap), 2), "to_down": round(min(below, -gap), 2)}
# ── VET_NEAR_OBS_20261106 END ──


class VetLiveSignalEngine:
    """Rebuilds VET signals from 1m spot candles, at 5m boundaries.

    Usage per session:
        eng = VetLiveSignalEngine(cfg, warmup_1m=<prior N sessions of 1m>)
        eng.on_minute(candle)          # every completed 1m spot candle
        sig = eng.latest_signal()      # None until a 5m bar completes
    """

    def __init__(self, cfg: Optional[Dict] = None,
                 warmup_1m: Optional[Sequence[Dict]] = None) -> None:
        c = dict(cfg or {})
        self.trend_len = int(c.get("trend_len") or TREND_LEN_DEFAULT)
        self.range_len = float(c.get("range_len") or RANGE_LEN_DEFAULT)
        self.ema_fast1 = int(c.get("ema_fast1") or EMA_FAST1_DEFAULT)
        self.ema_fast2 = int(c.get("ema_fast2") or EMA_FAST2_DEFAULT)
        self.tf_min = int(c.get("signal_tf") or 5)
        self.leg_action = str(c.get("leg_action") or "BUY").upper()
        self.warmup_sessions = int(c.get("warmup_sessions") or 10)
        # ── VET_FLIP_GUARD_20261207 ── the opening flip guard runs INSIDE
        # vet_states (pure engine), exactly as the backtest runs it. A bad
        # window is refused loudly and the sealed (unguarded) chain is used —
        # the backtest form aborts such a run; Settings validates it before save.
        self.flip_guard_window, self.flip_guard_error = flip_guard_window_from_cfg(c)
        if self.flip_guard_error:
            _log(f"[VET][SIG][FLIP_GUARD] {self.flip_guard_error} — guard OFF for this session")
        elif self.flip_guard_window:
            a, b = self.flip_guard_window
            _log(f"[VET][SIG][FLIP_GUARD] on: flips on bars starting {a // 60:02d}:{a % 60:02d}"
                 f"–{b // 60:02d}:{b % 60:02d} are held")

        # warmup 1m candles from PRIOR sessions, oldest first
        self.warmup_1m: List[Dict] = [dict(r) for r in (warmup_1m or [])]
        self.today_1m: List[Dict] = []
        self.guard = PrefixGuard()
        self._last_bar_ts: Optional[int] = None
        self._last_signal: Optional[Dict] = None
        self._states_cache: List = []
        self.gap_closes = 0                   # ── VET_GAP_CLOSE_20261102 ──

    # ── VET_FG_LIVE_20261209 BEGIN ── follow a Settings change mid-session
    def flip_guard_label(self) -> Optional[str]:
        """'HH:MM-HH:MM' while the guard is on, else None."""
        if not self.flip_guard_window:
            return None
        a, b = self.flip_guard_window
        return "{:02d}:{:02d}-{:02d}:{:02d}".format(a // 60, a % 60, b // 60, b % 60)

    def set_flip_guard(self, cfg: Optional[Dict]) -> Optional[Dict]:
        """Apply the flip-guard keys of `cfg` (Settings as saved now).

        Returns None when they mean the same window (and error) as before.
        Otherwise the new window is in force and today's 1m candles are
        replayed with it, so the condition chain and the prefix guard are the
        ones a restart with the new Settings would build. Decisions from the
        replay are discarded: the next COMPLETED 5m bar decides, as after a
        restart. A frozen engine is not replayed (a Settings change must never
        clear a freeze); its new window is recorded and used from the next start.
        → {"old", "new", "error", "replayed"} ("old"/"new" are labels or None)."""
        win, err = flip_guard_window_from_cfg(cfg or {})
        if win == self.flip_guard_window and err == self.flip_guard_error:
            return None
        old = self.flip_guard_label()
        self.flip_guard_window, self.flip_guard_error = win, err
        replayed = False
        if self.today_1m and not self.guard.frozen:
            candles = list(self.today_1m)
            gap_closes = self.gap_closes
            self.today_1m = []
            self.guard = PrefixGuard()
            self._last_bar_ts = None
            self._last_signal = None
            self._states_cache = []
            for c in candles:
                self.on_minute(c)
            self.gap_closes = gap_closes      # the replay is not a new gap
            replayed = True
        return {"old": old, "new": self.flip_guard_label(), "error": err, "replayed": replayed}
    # ── VET_FG_LIVE_20261209 END ──

    # ── FEED_RECOVERY_20261103 BEGIN ── repair a spot-candle hole while running
    def last_candle_ts(self) -> Optional[int]:
        return int(self.today_1m[-1]["ts"]) if self.today_1m else None

    def rebuild_today(self, candles: List[Dict]) -> int:
        """Replace today's 1m prefix with `candles` (Kite's series) and replay it
        — the restart backfill, run live. Decisions from the replay are DISCARDED
        (live resumes from the next completed bar); the prefix guard is rebuilt
        from the replay. Used by engine/feed_recovery.py after a feed stall."""
        self.today_1m = []
        self.guard = PrefixGuard()
        self._last_bar_ts = None
        self._last_signal = None
        self._states_cache = []
        n = 0
        for c in sorted(candles, key=lambda x: int(x["ts"])):
            self.on_minute(c)
            n += 1
        self.recoveries = getattr(self, "recoveries", 0) + 1
        return n
    # ── FEED_RECOVERY_20261103 END ──

    # ── warmup accounting ────────────────────────────────────────────────
    def warmup_session_count(self) -> int:
        days = {((int(r["ts"]) + IST_OFFSET) // 86400) for r in self.warmup_1m}
        return len(days)

    def warmup_ok(self) -> bool:
        """The engine refuses to trade on short warmup rather than emitting
        signals that quietly differ from the backtest's."""
        return self.warmup_session_count() >= self.warmup_sessions

    # ── ingest ───────────────────────────────────────────────────────────
    def on_minute(self, candle: Dict) -> Optional[Dict]:
        """Fold one COMPLETED 1m spot candle. Returns a signal dict when this
        minute closed a 5m bucket AND the decision changed, else None."""
        if self.guard.frozen:
            return None
        r = {"ts": int(candle["ts"]), "open": float(candle["open"]),
             "high": float(candle["high"]), "low": float(candle["low"]),
             "close": float(candle["close"])}
        if self.today_1m and r["ts"] <= self.today_1m[-1]["ts"]:
            return None                       # duplicate / out-of-order tick
        self.today_1m.append(r)
        return self._recompute()

    def _recompute(self) -> Optional[Dict]:
        if not self.today_1m:
            return None
        anchor = session_start_epoch(self.today_1m[0]["ts"])
        # Warmup is resampled on ITS OWN session anchors, then concatenated —
        # the same shape the backtest builds when it walks prior days.
        bars: List = []
        by_day: Dict[int, List[Dict]] = {}
        for r in self.warmup_1m:
            d = (int(r["ts"]) + IST_OFFSET) // 86400
            by_day.setdefault(d, []).append(r)
        for d in sorted(by_day):
            rows = sorted(by_day[d], key=lambda x: int(x["ts"]))
            bars += resample_spot(rows, self.tf_min,
                                  session_start_epoch(rows[0]["ts"]))
        today_bars = resample_spot(self.today_1m, self.tf_min, anchor)
        bars += today_bars
        if not today_bars:
            return None

        # ── only act when a 5m bucket has actually COMPLETED ──
        # The final bucket is still forming unless this minute is its last.
        last = today_bars[-1]
        bucket_end = last.ts + self.tf_min * 60 - 60
        if self.today_1m[-1]["ts"] < bucket_end:
            # ── VET_GAP_CLOSE_20261102 ── …but a minute of a LATER bucket
            # proves the previous bucket is over even if its last minute never
            # arrived: decide that bar now, on the bars before the forming one.
            prev = today_bars[-2] if len(today_bars) >= 2 else None
            if prev is None or (self._last_bar_ts is not None and prev.ts <= self._last_bar_ts):
                return None
            bars = bars[:-1]
            last = prev
            self.gap_closes += 1
            _log(f"[VET][SIG][GAP_CLOSE] 5m bar {last.ts} closed by the next bucket's first "
                 f"minute — its last 1m candle never arrived (last minute {last.last1m_ts})")
        if self._last_bar_ts is not None and last.ts <= self._last_bar_ts:
            return None

        states = vet_states(bars, ema_fast1=self.ema_fast1,
                            ema_fast2=self.ema_fast2,
                            trend_len=self.trend_len,
                            range_len=self.range_len,
                            flip_guard_window=self.flip_guard_window)   # ── VET_FLIP_GUARD_20261207 ──
        self._states_cache = states
        if not self.guard.check([b.ts for b in bars],
                                [s.condition for s in states]):
            # ── VET_NEAR_OBS_20261106 ── the freeze used to be silent: say why, once
            if not getattr(self, "_freeze_logged", False):
                self._freeze_logged = True
                _log(f"[VET][SIG][FROZEN] {self.guard.reason} — no further decisions today "
                     f"(the open position still exits by expiry / EOD rules)")
            return None                        # frozen — fail closed

        self._last_bar_ts = last.ts
        st = states[-1]
        if not st.valid:
            # ── VET_NEAR_OBS_20261106 ── say once why there is no signal yet
            if not getattr(self, "_invalid_logged", False):
                self._invalid_logged = True
                _log("[VET][SIG] indicators not valid yet (SMA/ATR still warming) — no signal on this bar")
            return None
        self._last_signal = {
            "bar_ts": last.ts, "last1m_ts": last.last1m_ts,
            "condition": int(st.condition), "spot": float(last.close),
            "in_range": bool(st.in_range), "dir_trend": int(st.dir_trend),
            "warmup_ok": self.warmup_ok(),
            # ── VET_NEAR_OBS_20261106 ── what the bar looked like, for the per-bar log line
            "prev_condition": int(states[-2].condition) if len(states) >= 2 else 0,
            # ── VET_FLIP_GUARD_20261207 ── the engine's own reading, and whether the guard held it
            "raw_condition": int(st.raw_condition if st.raw_condition is not None else st.condition),
            "guard_held": bool(st.guard_held),
            **bar_margins(last, st),
        }
        return self._last_signal

    # ── decision ─────────────────────────────────────────────────────────
    def decide(self, pos_side: Optional[str]) -> Dict:
        """Apply the (proven) live-core rule to the latest completed bar.

        Returns {"action": HOLD|ENTER|EXIT|FLIP, ...}. Always HOLD while the
        guard is frozen or warmup is short — both are refusals, not opinions.
        """
        sig = self._last_signal
        if sig is None or self.guard.frozen:
            return {"action": HOLD, "side": None, "reason": None,
                    "blocked": "frozen" if self.guard.frozen else "no_signal"}
        if not sig["warmup_ok"]:
            return {"action": HOLD, "side": None, "reason": None,
                    "blocked": (f"warmup {self.warmup_session_count()}"
                                f"/{self.warmup_sessions} sessions")}
        action, side, reason = plan(pos_side, sig["condition"],
                                    self.leg_action)
        return {"action": action, "side": side, "reason": reason,
                "bar_ts": sig["bar_ts"], "last1m_ts": sig["last1m_ts"],
                "spot": sig["spot"], "condition": sig["condition"],
                "blocked": None}

    def latest_signal(self) -> Optional[Dict]:
        return dict(self._last_signal) if self._last_signal else None

    def status(self) -> Dict:
        return {"frozen": self.guard.frozen, "freeze_reason": self.guard.reason,
                "warmup_sessions": self.warmup_session_count(),
                "warmup_required": self.warmup_sessions,
                "warmup_ok": self.warmup_ok(),
                "bars_today": len(self.today_1m),
                "gap_closes": self.gap_closes,          # ── VET_GAP_CLOSE_20261102 ──
                "recoveries": getattr(self, "recoveries", 0),   # ── FEED_RECOVERY_20261103 ──
                "last_bar_ts": self._last_bar_ts,
                "leg_action": self.leg_action,
                # ── VET_FLIP_GUARD_20261207 ──
                "flip_guard": (None if not self.flip_guard_window else
                               "{:02d}:{:02d}-{:02d}:{:02d}".format(
                                   self.flip_guard_window[0] // 60, self.flip_guard_window[0] % 60,
                                   self.flip_guard_window[1] // 60, self.flip_guard_window[1] % 60)),
                "flip_guard_error": self.flip_guard_error}