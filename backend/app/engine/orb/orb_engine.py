# backend/app/engine/orb/orb_engine.py
#
# ── ORB_V1 ENGINE ── live day loop. Fence: ORB_LIVE_20260903
# ── ORB_RECONCILE_20260911 ── origin/main (FLEET) + SILENTZERO's
#    module-level import and cfg guard; see the apply script.
#
# Clone of BrkEngine's shape: own thread, direct kite quotes (the Part-2b
# note in brk_engine — direct quotes sidestep the ChainStore aligned-ts
# scar entirely). Responsibilities: build 1m SPOT bars from polled quotes,
# feed each COMPLETED bar to OrbLiveDay (the parity core), select the
# option on a SIGNAL from the weekly-chain snapshot, and run the three
# engine exits (premium TP at 1m closes, spot-close SL from the core,
# 13:00 EOD). Mid-day restart: warm-replays today's completed bars from
# kite historical 1m candles, then re-adopts the open row.

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from app.event_bus.audit_logger import write_audit_log
from app.services.still_working import beat   # ── STILL_WORKING_20261224 ──
from app.risk.unread_settings import left_out   # ── ONE_READ_MORE_20270102 ──
from app.engine.orb.orb_manager import OrbManager, STRATEGY_ID
from app.engine.orb.orb_live_core import OrbLiveDay
from app.backtest.orb.orb_v1_engine import OrbBar, SESSION_OPEN_MIN
from app.backtest.orb.backtest_orb_runner import pick_candidate
# ── ORB_SILENTZERO_20260905 (kept by ORB_RECONCILE_20260911) ── MODULE-LEVEL
# on purpose: the original lazy import pointed at a module that does not
# exist and the try/except turned every signal into a silent NO_CANDIDATE.
# Top-level imports are what Gate-2 and the real-import smoke can catch.
from app.engine.ic.ic_selection import snapshot_weekly_chain

IST = timezone(timedelta(hours=5, minutes=30))
IDLE_POLL_S = 2.0
OPEN_POLL_S = 1.0
UNREAD_POLL_S = 5.0       # ── ONE_READ_MORE_20270102 ──
SPOT_KEY = "NSE:NIFTY 50"


def now_ist() -> datetime:
    return datetime.now(IST)


class OrbEngine:
    # ── ONE_READ_MORE_20270102 ── (DEF-502) the settings cannot be read when the day is to be set up
    _unset = False                         # the day waits for them
    _sell_only = False                     # a trade was open: the day is set up on the built-in ones, for its sale only
    _unread_since = 0

    def __init__(self, manager: OrbManager, broker_manager):
        self.gm = manager
        self.broker = broker_manager
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._day_key: Optional[str] = None
        self._spot_bar: Optional[dict] = None      # forming 1m bar
        self._chain_meta: Dict[str, dict] = {}     # symbol -> {token, type}
        # ── ORB_PANEL_V2_20260916 ── dashboard telemetry (read by the state
        # route; prices themselves tick to the UI through LTPStore).
        self.last_spot: Optional[float] = None
        self.last_spot_ts: Optional[int] = None
        self.last_marks: Dict[str, float] = {}
        self.last_poll_ts: Optional[int] = None
        self._resumed_pending = False
        # ── ORB_REPLAY_RETRY_20260911 ── late-armed day waiting for its
        # kite-historical prefix; live spot is NOT folded while pending.
        self._replay_pending = False
        self._replay_armed_at: Optional[datetime] = None
        self._replay_last_try: float = 0.0
        self._replay_warned = False

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="orb-engine")
        self._thread.start()

    def stop(self):
        self._running = False

    # ── quotes ──
    def _kite(self):
        try:
            return self.broker.get_data_kite()
        except Exception:
            return None

    def _spot_ltp(self) -> Optional[float]:
        kite = self._kite()
        if kite is None:
            return None
        try:
            q = kite.quote([SPOT_KEY]) or {}
            v = float(q.get(SPOT_KEY, {}).get("last_price") or 0) or None
            if v:
                self.last_spot, self.last_spot_ts = v, int(time.time())
                try:                                   # TSG_LTP_PUBLISH doctrine
                    from app.marketdata.ltp_store import LTPStore
                    LTPStore.update("NIFTY50", v)      # ── ORB_PANEL_V2_20260916 ──
                except Exception:
                    pass
            return v
        except Exception:
            return None

    def _quote_many(self, symbols: List[str]) -> Dict[str, float]:
        kite = self._kite()
        if kite is None or not symbols:
            return {}
        try:
            q = kite.quote([f"NFO:{s}" for s in symbols]) or {}
            out = {s: float(q.get(f"NFO:{s}", {}).get("last_price") or 0)
                   for s in symbols}
            try:                                       # TSG_LTP_PUBLISH doctrine
                from app.marketdata.ltp_store import LTPStore
                for s, v in out.items():               # ── ORB_PANEL_V2_20260916 ──
                    if v > 0:
                        LTPStore.update(s, v)
                        self.last_marks[s] = v
            except Exception:
                pass
            return out
        except Exception:
            return {}

    def _chain_snapshot(self) -> Dict[str, float]:
        """symbol -> premium for the EXPECTED weekly expiry (LD7); caches
        token/type meta for selection.

        ── FLEET_EOD_ALERT_FIX_20260908 ── ORB never traded since launch:
        (1) the import pointed at app.marketdata.chain_snapshot, a module
        that does not exist (BRK/TSG/GC import it from ic_selection), so
        every SIGNAL raised ImportError → {} → NO_CANDIDATE; (2) the real
        function returns (expiry, rows, ltp_by_symbol), not a dict, so
        `.items()` would have failed next. Both fixed; failures now also
        raise an in-app alert instead of an audit-log-only line.
        """
        kite = self._kite()
        if kite is None:
            self.gm._alert("CHAIN_FAIL", "data kite unavailable (broker not "
                           "connected / not logged in) — signal forfeited",
                           "error")
            return {}
        try:
            api_key = getattr(kite, "api_key", None)
            access_token = getattr(kite, "access_token", None)
            expiry, rows, ltp = snapshot_weekly_chain(kite, api_key,
                                                      access_token)
        except Exception as e:
            self.gm._alert("CHAIN_FAIL", f"{e!r} — signal forfeited", "error")
            return {}
        if not rows:
            self.gm._alert("CHAIN_FAIL", "empty weekly chain snapshot "
                           "(fail-closed) — signal forfeited", "error")
            return {}
        prints: Dict[str, float] = {}
        for row in rows:
            try:
                sym = str(row.get("tradingsymbol") or "")
                if not sym:
                    continue
                prints[sym] = float((ltp or {}).get(sym) or 0)
                self._chain_meta[sym] = {
                    "token": row.get("instrument_token") or row.get("token"),
                    "instrument_type": row.get("instrument_type")
                    or ("CE" if sym.endswith("CE") else "PE")}
            except Exception:
                continue
        write_audit_log(f"[ORB][CHAIN] expiry={expiry} symbols={len(prints)} "
                        f"quoted={sum(1 for p in prints.values() if p > 0)}")
        return prints

    # ── day lifecycle ──
    def _day_start_epoch(self, now: datetime) -> int:
        mid = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return int(mid.timestamp())

    def _roll_day(self, now: datetime):
        key = now.strftime("%Y-%m-%d")
        if key == self._day_key and not (self._sell_only and self.gm.pos is None):
            return
        cfg, unread = self.gm.read()
        waited = self._unset
        self._unset = unread and self._day_waits(now)
        if self._unset:
            return
        self._sell_only, self._unread_since = unread, 0
        self._day_key = key
        self._spot_bar = None
        cfg = dict(cfg)
        if "orb_minutes" not in cfg or "sl_points" not in cfg:
            # ── ORB_SILENTZERO_20260905 (kept by ORB_RECONCILE_20260911) ──
            # an empty/partial config means the loader path is broken; the
            # old code KeyError'd on every bar into the loop's catch-all —
            # a perfectly silent zero-trade day (2026-09-05). Fail closed
            # and SAY SO once.
            self.gm._alert("CFG_MISSING", "strategy config empty/partial — "
                           "day refused (loader path broken?)", "critical")
            self.gm.day = None
            self.gm.day_stats = {"signals": 0, "entries": 0, "exits": {},
                                 "refused": "CFG_MISSING", "frozen": None}
            return
        # ── DTE_LOT_MULT_LIVE_20260911 ── per-DTE lots / day skip
        from app.engine.dte_live import resolve_day_lots as _rdl
        _lots, _dte, _tag = _rdl(cfg, int(cfg.get("lots") or 1), now.date(), "[ORB]")
        self.gm.day_lots = None
        if _tag == "skip":
            self.gm._alert("DTE_SKIP", f"today is {_dte}DTE — no ORB trading "
                           f"(dte_lot_mult)", "info")
            self.gm.day = None
            self.gm.day_stats = {"signals": 0, "entries": 0, "exits": {},
                                 "refused": f"DTE_SKIP {_dte}DTE", "frozen": None}
            return
        if _tag == "scaled":
            self.gm.day_lots = int(_lots)
        self.gm.day = OrbLiveDay(day_start_epoch=self._day_start_epoch(now),
                                 cfg=cfg)
        self.gm.day_stats = {"signals": 0, "entries": 0, "exits": {},
                             "refused": None, "frozen": None}
        write_audit_log(f"[ORB][DAY] armed {key} cfg_target="
                        f"{cfg.get('target_value')}")
        # ── FLEET_EOD_ALERT_FIX_20260908 / ORB_LATEBOOT ── a day armed
        # after the first session minute has already missed bars; compute_orb
        # is fail-closed on ANY missing 09:15–09:29 bucket, so without a
        # replay every post-09:15 boot/restart refused the whole day.
        # _warm_replay rebuilds the prefix from kite historical 1m and
        # adopt_resumed_position() is a no-op when there is no row.
        _hm = now.hour * 60 + now.minute
        # ── ORB_REPLAY_RETRY_20260911 ── the first attempt usually runs
        # before the broker session is restored (engine thread starts at
        # boot); stay PENDING and retry from the loop until it succeeds.
        self._replay_pending = False
        self._replay_armed_at = None
        self._replay_last_try = 0.0
        self._replay_warned = False
        if self.gm.pos is not None or _hm > SESSION_OPEN_MIN or waited:
            self._replay_pending = True
            self._replay_armed_at = now
            self._replay_if_pending(now)

    def _day_waits(self, now: datetime) -> bool:
        """── ONE_READ_MORE_20270102 ── (DEF-502) The settings cannot be read. True = the day is not set up yet, and they are asked for again in some seconds.
        WHY: a day on the built-in settings has another opening range and other limits than the user's. False = a trade is open, and it has lasted ten
        seconds: the day is set up to sell it (its stop and target stand in its row). Nothing is bought then; when the trade is sold, the day is set up
        anew with the user's settings."""
        pos, t = self.gm.pos, int(now.timestamp())
        left_out(STRATEGY_ID, was=pos.mode if pos else None)
        self._unread_since = self._unread_since or t
        return pos is None or t - self._unread_since < 10

    def _replay_if_pending(self, now: datetime) -> bool:
        """── ORB_REPLAY_RETRY_20260911 ── True while the day still waits
        for its replayed prefix (caller must not fold live spot)."""
        if not self._replay_pending:
            return False
        kite = self._kite()
        if kite is None:
            if not self._replay_warned and self._replay_armed_at is not None \
                    and (now - self._replay_armed_at) >= timedelta(minutes=3):
                self._replay_warned = True
                self.gm._alert("REPLAY_WAIT", "ORB waiting for the broker "
                               "session to rebuild today's bars — no live "
                               "bars are being built until it does")
            return True
        if time.time() - self._replay_last_try < 30.0:
            return True                     # historical error backoff
        self._replay_last_try = time.time()
        self._warm_replay(now)
        return self._replay_pending

    def _warm_replay(self, now: datetime):
        """Restart with an open row: rebuild the core from today's completed
        1m bars (kite historical), then re-adopt the position (parity)."""
        kite = self._kite()
        day = self.gm.day
        if kite is None or day is None:
            write_audit_log("[ORB][RESUME] no kite yet — replay pending "
                            "(retried every poll; live bars not folded)")
            return
        try:
            spot_token = 256265                      # NIFTY 50 index token
            frm = now.replace(hour=9, minute=15, second=0, microsecond=0)
            candles = kite.historical_data(spot_token, frm, now, "minute") or []
            fed = 0
            for c in candles:
                ts = int(c["date"].timestamp())
                ts -= ts % 60
                if ts // 60 * 60 + 60 > int(now.timestamp()):
                    break                            # forming bar — skip
                acts = day.process(OrbBar(ts, float(c["open"]), float(c["high"]),
                                          float(c["low"]), float(c["close"])))
                fed += 1
                # ── ORB_REPLAY_RETRY_20260911 ── actions were dropped here
                for a in acts:
                    if a[0] == "LEVELS":
                        write_audit_log(f"[ORB][LEVELS] high={a[1]} low={a[2]} (replay)")
                    elif a[0] == "DAY_REFUSED":
                        self.gm.day_stats["refused"] = a[1]
                        self.gm._alert("DAY_REFUSED", a[1] + " (during replay)")
                    elif a[0] == "FROZEN":
                        self.gm.day_stats["frozen"] = a[1]
                        self.gm._alert("FROZEN", f"{a[1]} (during replay)", "critical")
                    elif a[0] == "SIGNAL":
                        # a signal from BEFORE the restart: never trade it
                        # now; release the slot so later signals can fire
                        day.on_entry_abandoned()
                        write_audit_log(f"[ORB][RESUME] past {a[1]} signal at "
                                        f"{datetime.fromtimestamp(a[2], IST).strftime('%H:%M')} "
                                        f"skipped (replay)")
            if fed == 0:
                write_audit_log("[ORB][RESUME] historical returned no completed "
                                "bars — replay still pending")
                return
            # ── ORB_DAY_COUNTERS_20260911 ── closed-today rows back into the
            # per-day budget, BEFORE the open row is grafted (which counts).
            try:
                self.gm.restore_day_counters()
            except Exception as _ce:
                write_audit_log(f"[ORB][RESUME][COUNTERS_FAIL] {_ce!r}")
            self.gm.adopt_resumed_position()
            self._resumed_pending = False
            self._replay_pending = False
            write_audit_log(f"[ORB][RESUME] warm-replayed {fed} bars"
                            f"; levels={day.orb_high}/{day.orb_low}"
                            f"{' — REFUSED' if day.refused else ''}")
        except Exception as e:
            write_audit_log(f"[ORB][RESUME][FAIL] {e!r} — replay still pending")

    # ── 1m spot bar builder ──
    def _fold_spot(self, ltp: float, now: datetime) -> Optional[OrbBar]:
        """Accumulate the forming minute; return the COMPLETED bar when the
        minute rolls over, else None."""
        mts = int(now.timestamp())
        mts -= mts % 60
        b = self._spot_bar
        if b is None or b["ts"] != mts:
            done = None
            if b is not None and b["ts"] < mts:
                done = OrbBar(b["ts"], b["o"], b["h"], b["l"], b["c"])
            self._spot_bar = {"ts": mts, "o": ltp, "h": ltp, "l": ltp,
                              "c": ltp}
            return done
        b["h"] = max(b["h"], ltp)
        b["l"] = min(b["l"], ltp)
        b["c"] = ltp
        return None

    # ── signal → selection → entry ──
    def _on_signal(self, side: str, sig_ts: int, spot_close: float):
        if self._sell_only:                # ── ONE_READ_MORE_20270102 ──
            self.gm.day.on_entry_abandoned()
            return
        self.gm.day_stats["signals"] += 1
        prints = self._chain_snapshot()
        trade = cfg, _ = self.gm.to_trade(f"NIFTY {side}")      # ── ONE_READ_MORE_20270102 ── the option and the order by one reading
        if cfg is None:
            self.gm.day.on_entry_abandoned()
            return
        sided = {s: p for s, p in prints.items()
                 if self._chain_meta.get(s, {}).get("instrument_type") == side
                 and p > 0}
        sym = pick_candidate(sided, below=float(cfg.get("premium_max") or 200),
                             floor=float(cfg.get("premium_min") or 150))
        if sym is None:
            # ── FLEET_EOD_ALERT_FIX_20260908 ── in-app bell, not just the log
            self.gm._alert("NO_CANDIDATE",
                           f"{side} signal — no option in premium band "
                           f"{cfg.get('premium_min')}-{cfg.get('premium_max')} "
                           f"({len(sided)} {side} quotes) — signal forfeited")
            if self.gm.day:
                self.gm.day.on_entry_abandoned()
            return
        self.gm.open_trade(symbol=sym,
                           token=int(self._chain_meta[sym].get("token") or 0),
                           side=side, ltp=sided[sym], entry_spot=spot_close,
                           sig_ts=sig_ts, trade=trade)

    # ── per-completed-minute drive ──
    def _on_completed_bar(self, bar: OrbBar):
        day = self.gm.day
        if day is None:
            return
        acts = day.process(bar)
        for a in acts:
            if a[0] == "LEVELS":
                write_audit_log(f"[ORB][LEVELS] high={a[1]} low={a[2]}")
            elif a[0] == "DAY_REFUSED":
                self.gm.day_stats["refused"] = a[1]
                self.gm._alert("DAY_REFUSED", a[1])
            elif a[0] == "FROZEN":
                self.gm.day_stats["frozen"] = a[1]
                self.gm._alert("FROZEN", f"{a[1]} — flattening", "critical")
                if self.gm.pos is not None:
                    q = self._quote_many([self.gm.pos.symbol])
                    self.gm.close_trade(reason="FROZEN",
                                        ltp=q.get(self.gm.pos.symbol))
            elif a[0] == "SIGNAL":
                self._on_signal(a[1], a[2], bar.close)
            elif a[0] == "STOP_CLOSE_BREACH" and self.gm.pos is not None:
                q = self._quote_many([self.gm.pos.symbol])
                self.gm.close_trade(reason="SL",
                                    ltp=q.get(self.gm.pos.symbol))
            elif a[0] == "EOD_SQUARE_OFF" and self.gm.pos is not None:
                q = self._quote_many([self.gm.pos.symbol])
                self.gm.close_trade(reason="EOD",
                                    ltp=q.get(self.gm.pos.symbol))
        # ── premium TP at 1m closes (LD4 rev B) ──
        pos = self.gm.pos
        if pos is not None and day.position is not None:
            q = self._quote_many([pos.symbol])
            mark = q.get(pos.symbol)
            if mark and mark >= pos.tp_prem:
                # paper books AT the level (backtest convention); live takes
                # the market fill from close_trade's sell.
                px = pos.tp_prem if pos.mode == "PAPER" else mark
                self.gm.close_trade(reason="TP", ltp=px)

    # ── main loop ──
    def _loop(self):
        write_audit_log("[ORB][ENGINE] loop up")
        while self._running:
            try:
                now = now_ist()
                hm = now.hour * 60 + now.minute
                self.last_poll_ts = int(now.timestamp())   # ── ORB_PANEL_V2_20260916 ── heartbeat
                if now.weekday() >= 5 or hm < SESSION_OPEN_MIN or hm > 13 * 60 + 30:
                    time.sleep(10)
                    continue
                try:
                    from app.utils.market_hours import is_trading_day
                    if not is_trading_day(now.date()):
                        time.sleep(60)
                        continue
                except Exception:
                    pass
                if self.mode_off() and self.gm.pos is None:   # ── FLEET_MODES_20260923 ── OFF with a
                    time.sleep(10)                              # position open keeps
                    continue                                    # managing it to exit
                self._roll_day(now)
                if self._unset:                      # ── ONE_READ_MORE_20270102 ──
                    beat(STRATEGY_ID, prices_ok=None)
                    time.sleep(UNREAD_POLL_S)
                    continue
                if self._replay_if_pending(now):     # ── ORB_REPLAY_RETRY_20260911 ──
                    time.sleep(IDLE_POLL_S)
                    continue
                ltp = self._spot_ltp()
                if ltp:
                    done = self._fold_spot(ltp, now)
                    if done is not None:
                        self._on_completed_bar(done)
                beat(STRATEGY_ID, prices_ok=bool(ltp))        # ── STILL_WORKING_20261224 ──
                time.sleep(OPEN_POLL_S if self.gm.pos else IDLE_POLL_S)
            except Exception as e:
                write_audit_log(f"[ORB][ENGINE][ERR] {e!r}")
                time.sleep(IDLE_POLL_S)
        write_audit_log("[ORB][ENGINE] loop down")

    def mode_off(self) -> bool:
        return self.gm.mode() == "OFF"
