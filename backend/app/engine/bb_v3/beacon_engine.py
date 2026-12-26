# backend/app/engine/bb_v3/beacon_engine.py
#
# ── BB3_PAPER_20261226 ── (TD-370) BB_V3 "Beacon": the live day loop (PAPER).
#
# Shape: EmcEngine's (Ember): its own daemon thread, REST only (no new KiteTicker), one tick() a second:
#   1. while a trade is open, the held option's price every 2 seconds: at or under the stop it sells;
#   2. every COMPLETED minute, in order, never skipped: Kite's 1-minute candles of the BankNifty index
#      (NSE:NIFTY BANK, the candles the backtest's Dhan download holds) go into LiveDay (beacon_live.py),
#      which answers with what to do now (sell, buy). A buy picks the option on the signal minute's candles:
#      10 strikes in the money first, then outward, the first monthly option at or under the price ceiling that
#      traded at least 300 units in that minute (Kite's own 1-minute option candles, volume included);
#   3. a backstop: anything bought today but the weekend call is sold from 15:22.
# Fail-closed rules (each alerts): the warm-up (the index's sessions before today) short, the settings refused by
# the backtest's own check, no BankNifty monthly chain → the DAY is refused (an open position is still managed);
# a decision taken more than LATE_S after its minute closed buys nothing (sells still go); a minute that does not
# come holds the decisions until it does (the stop and the backstop still work).
from __future__ import annotations

import threading
import time
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional

from app.event_bus.audit_logger import write_audit_log
from app.services.still_working import beat
from app.engine.bb_v3 import beacon_core as core
from app.engine.bb_v3.beacon_core import NB, mm
from app.engine.bb_v3.beacon_live import LiveDay, MIN_CANDLES
from app.engine.bb_v3.beacon_manager import BeaconManager

IST = 5 * 3600 + 30 * 60
SPOT_TOKEN = 260105                # NSE:NIFTY BANK
OPEN_MIN = 9 * 60 + 15             # minute 0 of the session, as minutes of the day
SETTLE_S = 3                       # let the minute's candle publish before reading it
SPOT_WAIT_S = 90                   # then alert that the index minute is missing (decisions wait for it)
LATE_S = 60                        # a decision older than this buys nothing
BOOT_RETRY_S = 60
EXIT_POLL_S = 2                    # the stop's price cadence while a trade is open
STALE_S = 60                       # last trade older than this: the option is worth its best bid, not that trade
PRIOR_SESSIONS = 40                # the index's sessions before today that warm the indicators up
MIN_PRIOR = 15                     # fewer: the day is refused
WARM_DAYS = 59                     # calendar days asked for (Kite gives up to 60 days of minutes a request)
PICK_FETCHES = 6                   # option candles asked for at most, per pick
CEIL_SLACK = 1.10                  # a strike whose price now is over 1.1 x the ceiling is not asked for
BACKSTOP_MIN = 15 * 60 + 22        # anything bought today but the weekend call: sold from 15:22
REASON = {"lane": "XOVER", "slow": "SLOW", "eod": "EOD", "weekend": "WEEKEND"}


def _naive_ist(ts: int) -> datetime:
    return datetime.utcfromtimestamp(int(ts) + IST)


def day_start_epoch_of(ts: int) -> int:
    return int(ts) - (int(ts) + IST) % 86400


def minute_of_day(ts: int) -> int:
    return ((int(ts) + IST) % 86400) // 60


class BeaconFeed:
    """All broker data access (injectable for tests)."""

    def __init__(self, kite_fn: Callable, instruments_fn: Optional[Callable] = None):
        self.kite_fn = kite_fn
        self.instruments_fn = instruments_fn

    def kite(self):
        try:
            return self.kite_fn()
        except Exception:
            return None

    def hist(self, token: int, frm: datetime, to: datetime) -> List[dict]:
        k = self.kite()
        if k is None:
            raise RuntimeError("data kite unavailable")
        rows = k.historical_data(instrument_token=int(token), from_date=frm, to_date=to, interval="minute") or []
        out = []
        for r in rows:
            d = r["date"]
            ts = int(d.timestamp()) if hasattr(d, "timestamp") else int(d)
            out.append({"ts": ts - ts % 60, "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]),
                        "close": float(r["close"]), "volume": int(r.get("volume") or 0)})
        out.sort(key=lambda c: c["ts"])
        return out

    def index_sessions(self, today: date) -> Dict[date, dict]:
        """{session: {minute: (o, h, l, c)}} of the index for the days before today (minute 0 = 09:15)."""
        frm = datetime(today.year, today.month, today.day, 9, 0) - timedelta(days=WARM_DAYS)
        to = datetime(today.year, today.month, today.day, 0, 0) - timedelta(minutes=1)
        out: Dict[date, dict] = {}
        for c in self.hist(SPOT_TOKEN, frm, to):
            t = _naive_ist(c["ts"])
            m = t.hour * 60 + t.minute - OPEN_MIN
            if 0 <= m < NB and t.date() < today:
                out.setdefault(t.date(), {})[m] = (c["open"], c["high"], c["low"], c["close"])
        return out

    def today_minutes(self, token: int, now: int) -> List[dict]:
        """Today's completed 1-minute candles of token."""
        ds = day_start_epoch_of(now)
        rows = self.hist(token, _naive_ist(ds + OPEN_MIN * 60), _naive_ist(now))
        return [c for c in rows if c["ts"] + 60 <= now and day_start_epoch_of(c["ts"]) == ds]

    def option_minute(self, token: int, ds: int, m: int) -> Optional[tuple]:
        """(o, h, l, c, volume) of token's candle at minute m of the session starting at ds, or None (no trade)."""
        t = ds + (OPEN_MIN + m) * 60
        for c in self.hist(token, _naive_ist(t), _naive_ist(t + 60)):
            if c["ts"] == t:
                return c["open"], c["high"], c["low"], c["close"], c["volume"]
        return None

    def quote(self, symbols: List[str]) -> Dict[str, float]:
        k = self.kite()
        if k is None or not symbols:
            return {}
        q = k.quote([f"NFO:{s}" for s in symbols]) or {}
        out = {s: float((q.get(f"NFO:{s}") or {}).get("last_price") or 0) for s in symbols}
        try:
            from app.marketdata.ltp_store import LTPStore
            for s, v in out.items():
                if v > 0:
                    LTPStore.update(s, v)
        except Exception:
            pass
        return out

    def sale_quote(self, sym: str, now: int) -> tuple:
        """(last traded price, what it sells for now), each None when unknown. A deep in-the-money option can stop
        trading for an hour while it keeps moving: its last price is then old, and only the best bid is real."""
        k = self.kite()
        if k is None:
            return None, None
        q = (k.quote([f"NFO:{sym}"]) or {}).get(f"NFO:{sym}") or {}
        last = float(q.get("last_price") or 0) or None
        buys = (q.get("depth") or {}).get("buy") or []
        bid = float((buys[0] or {}).get("price") or 0) if buys else 0.0
        at = q.get("last_trade_time")
        try:
            if isinstance(at, str):
                at = datetime.fromisoformat(at)
            age = None if at is None else now - (int(at.timestamp()) if at.tzinfo else
                                                 int((at - datetime(1970, 1, 1)).total_seconds()) - IST)
        except Exception:
            age = None
        px = bid if bid > 0 and (last is None or (age is not None and age > STALE_S)) else last
        if px:
            try:
                from app.marketdata.ltp_store import LTPStore
                LTPStore.update(sym, px)
            except Exception:
                pass
        return last, px

    def chain(self, today: date):
        """-> (monthly expiry, {(strike, 'CE'|'PE'): {"sym", "token", "lot"}}) of BankNifty's current monthly
        options (the last expiry of the nearest month that has not expired), or (None, {})."""
        import pandas as pd
        df = None
        k = self.kite()
        if self.instruments_fn is not None:
            df = self.instruments_fn()
        else:
            try:
                from app.fetcher.zerodha_instruments import load_instruments_df
                df = load_instruments_df(getattr(k, "api_key", None), getattr(k, "access_token", None))
            except Exception:
                df = None
            if (df is None or df.empty) and k is not None:
                df = pd.DataFrame(k.instruments("NFO") or [])
                if not df.empty:
                    df["expiry"] = pd.to_datetime(df["expiry"], errors="coerce").dt.date
                    df["strike"] = pd.to_numeric(df["strike"], errors="coerce").fillna(0.0)
        if df is None or df.empty:
            return None, {}
        o = df[(df["name"] == "BANKNIFTY") & (df["instrument_type"].isin(["CE", "PE"]))]
        if "exchange" in o.columns:
            o = o[o["exchange"] == "NFO"]
        o = o[o["expiry"].apply(lambda x: isinstance(x, date) and x >= today)]
        if o.empty:
            return None, {}
        monthly: Dict[tuple, date] = {}
        for e in o["expiry"].unique():
            key = (e.year, e.month)
            monthly[key] = max(monthly.get(key, e), e)
        exp = min(monthly.values())
        rows = {}
        for r in o[o["expiry"] == exp].to_dict("records"):
            rows[(int(round(float(r["strike"]))), r["instrument_type"])] = {
                "sym": r["tradingsymbol"], "token": int(r["instrument_token"]), "lot": int(r.get("lot_size") or 0)}
        return exp, rows


class BeaconEngine:
    def __init__(self, manager: BeaconManager, broker_manager=None, *, feed: Optional[BeaconFeed] = None,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 trading_day_fn: Optional[Callable[[date], bool]] = None):
        self.gm = manager
        self.feed = feed or BeaconFeed(lambda: broker_manager.get_data_kite())
        self.clock, self.sleep = clock, sleep
        self.trading_day_fn = trading_day_fn
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self.last_poll_ts: Optional[int] = None
        self._saw: Optional[bool] = None
        self._at_bid = False
        self._reset_day(None)

    def _reset_day(self, day: Optional[date]):
        self.day = day
        self.ds: Optional[int] = None
        self.ready = False
        self.refused: Optional[str] = None
        self.live: Optional[LiveDay] = None
        self.cfg: dict = {}
        self.ncfg: dict = {}
        self.expiry: Optional[date] = None
        self.next_day: Optional[date] = None
        self.strikes: Dict[tuple, dict] = {}
        self.next_m = 0
        self.fed = -1
        self.opt_fed = -1
        self.boot_attempts = 0
        self.boot_last_try = 0.0
        self.boot_alerted = False
        self.now_i = 0
        self._last_exit_poll = 0
        self.diag: Dict[str, int] = {}
        self.picks: List[dict] = []
        self.spot: Optional[dict] = None
        if day is not None:
            self.gm.new_day()

    def _bump(self, k: str, n: int = 1):
        self.diag[k] = self.diag.get(k, 0) + n

    def _is_trading_day(self, d: date) -> bool:
        if d.weekday() >= 5:
            return False
        try:
            if self.trading_day_fn is not None:
                return bool(self.trading_day_fn(d))
            from app.utils.market_hours import is_trading_day
            return bool(is_trading_day(d))
        except Exception:
            return True

    def _next_session(self, d: date) -> Optional[date]:
        for k in range(1, 12):
            x = d + timedelta(days=k)
            if self._is_trading_day(x):
                return x
        return None

    # ── thread ──
    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="bb_v3_engine", daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False

    def _loop(self):
        write_audit_log("[BB3][ENGINE] loop up")
        while self._running:
            try:
                self._saw = None
                self.tick(self.clock())
                beat("BB_V3", self._saw)
            except Exception as e:
                write_audit_log(f"[BB3][ENGINE][ERR] {e!r}")
            self.sleep(1.0)
        write_audit_log("[BB3][ENGINE] loop down")

    # ── one step ──
    def _boundary(self, m: int) -> int:
        """Epoch at which session minute m has closed."""
        return self.ds + (OPEN_MIN + m + 1) * 60

    def tick(self, now: float) -> None:
        now_i = int(now)
        self.now_i = now_i
        self.last_poll_ts = now_i
        d = _naive_ist(now_i).date()
        hm = minute_of_day(now_i)
        if not self._is_trading_day(d) or hm < 9 * 60 + 5 or hm > 15 * 60 + 31:
            return
        if self.day != d:
            self._reset_day(d)
            self.ds = day_start_epoch_of(now_i)
        if not self.ready:
            self._try_boot(now_i)
        pos = self.gm.pos
        # 1 ── the stop
        if pos is not None and now_i - self._last_exit_poll >= EXIT_POLL_S:
            self._last_exit_poll = now_i
            last, px = self._sale(pos.symbol)
            if px:
                pos.mark = px
            if last and pos.sl is not None and last <= pos.sl:      # the stop reads trades only, as the backtest does
                self._sell("SL", px)
        # 3 ── the backstop (also on a refused day that adopted a position)
        pos = self.gm.pos
        if pos is not None and hm >= BACKSTOP_MIN and not (pos.leg == "weekend"):
            self.gm._alert("EOD_BACKSTOP", f"{pos.symbol} still open at {hm // 60:02d}:{hm % 60:02d} — sold now; the "
                           "15:21 square-off did not run", "critical")
            self._sell("EOD", self._sale(pos.symbol)[1])
        if pos is not None and pos.leg == "weekend" and pos.carried and not self.ready \
                and hm >= OPEN_MIN + mm(core.DEFAULTS["weekend"]["sell"]) + 5:
            self.gm.alert_once("wk_refused", "WEEKEND_EXIT", f"{pos.symbol}: the weekend call is sold now "
                               "(the day is refused, so its 09:20 sale was not taken)", "error")
            self._sell("WEEKEND", self._sale(pos.symbol)[1])
        if not self.ready:
            return
        # 2 ── decisions, completed minutes in order
        while self.next_m < NB and now_i >= self._boundary(self.next_m) + SETTLE_S:
            if not self._process_minute(self.next_m, now_i):
                break
            self.next_m += 1

    def _ltp(self, sym: str) -> Optional[float]:
        try:
            return self.feed.quote([sym]).get(sym) or None
        except Exception:
            return None

    def _sale(self, sym: str) -> tuple:
        """(last trade, what the option sells for now): the open trade's price."""
        try:
            last, px = self.feed.sale_quote(sym, int(self.clock()))
        except Exception:
            last, px = None, None
        self._saw = px is not None
        self._at_bid = bool(px) and px != last
        return last, px

    def _sell(self, reason: str, ltp: Optional[float]) -> Optional[float]:
        px = self.gm.close_trade(reason=reason, ltp=ltp)
        if px is not None and self._at_bid:
            self._bump("sold_at_bid")
            write_audit_log(f"[BB3][EXIT] ₹{px} is the best bid: the option had not traded for over {STALE_S} s")
        if px is not None and self.live is not None:
            self.live.sold(getattr(self.gm, "last_net", None))
        return px

    # ── boot: settings, warm-up, chain, restart ──
    def _try_boot(self, now_i: int) -> None:
        if self.refused:
            return
        if self.boot_attempts and now_i - self.boot_last_try < BOOT_RETRY_S:
            return
        self.boot_attempts += 1
        self.boot_last_try = now_i
        hm = minute_of_day(now_i)
        if self.boot_attempts == 1:
            self._adopt_open()
        flat = self.gm.cfg() or {}
        if not flat:
            return self._refuse("CFG_MISSING", "strategy settings empty — the loader path is broken?", "critical")
        try:
            from app.backtest.bb3.backtest_bb3_runner import merge_cfg
            cfg, bad = merge_cfg({k: v for k, v in flat.items() if k != "trade_execution_mode"})
        except Exception as e:
            return self._refuse("CFG_REFUSED", f"settings could not be read: {e!r}", "critical")
        if bad:
            return self._refuse("CFG_REFUSED", bad, "critical")
        self.cfg, self.ncfg = cfg, core.nested(cfg)
        try:
            raw = self.feed.index_sessions(self.day)
        except Exception as e:
            raw = {}
            write_audit_log(f"[BB3][BOOT] warm-up fetch failed: {e!r}")
        prior = []
        for dd in sorted(raw):
            c = core.clean_day(raw[dd])
            if c is not None and c["n"] >= MIN_CANDLES:
                prior.append(c)
        prior = prior[-PRIOR_SESSIONS:]
        if len(prior) < MIN_PRIOR:
            msg = f"index warm-up {len(prior)}/{MIN_PRIOR} sessions (attempt {self.boot_attempts})"
            write_audit_log(f"[BB3][BOOT] {msg} — retrying every {BOOT_RETRY_S}s")
            if hm >= 9 * 60 + 20 and not self.boot_alerted:
                self.boot_alerted = True
                self.gm._alert("WARMUP", f"{msg} at 09:20 — Beacon is blind until it loads", "error")
            if hm >= 15 * 60:
                self._refuse("NO_WARMUP", "no index warm-up by 15:00 — not trading today", "error")
            return
        try:
            self.expiry, self.strikes = self.feed.chain(self.day)
        except Exception as e:
            self.expiry, self.strikes = None, {}
            write_audit_log(f"[BB3][BOOT] chain failed: {e!r}")
        if not self.strikes:
            if hm >= 9 * 60 + 20 and not self.boot_alerted:
                self.boot_alerted = True
                self.gm._alert("NO_CHAIN", "no BankNifty monthly options listed — Beacon waits for the list", "error")
            if hm >= 15 * 60:
                self._refuse("NO_CHAIN", "no BankNifty monthly options by 15:00 — not trading today", "error")
            return
        lots = {v["lot"] for v in self.strikes.values() if v.get("lot")}
        if len(lots) == 1:
            self.gm.lot_size = lots.pop()
        self.next_day = self._next_session(self.day)
        gap = (self.next_day - self.day).days if self.next_day else None
        self.live = LiveDay(self.ncfg, prior, next_gap_days=gap,
                            expires_before_next=bool(self.next_day and self.expiry and self.expiry < self.next_day))
        self._restore()
        # today's minutes so far: decided again without buying (a sale they call for is made now)
        try:
            done = self.feed.today_minutes(SPOT_TOKEN, now_i)
        except Exception as e:
            done = []
            write_audit_log(f"[BB3][BOOT] today's minutes failed: {e!r} — decisions start as minutes arrive")
        self._feed_index(done)
        last = self.fed
        self._catch_up(last, now_i)
        self.next_m = last + 1
        self.ready = True
        write_audit_log(f"[BB3][BOOT] armed: mode={self.gm.mode()} lots={self.gm.qty()[0]} lot={self.gm.qty()[1]} "
                        f"warm-up {len(prior)} sessions, monthly {self.expiry} ({len(self.strikes)} options), next session "
                        f"{self.next_day} (break {gap} days); {last + 1} minutes of today already decided"
                        f"{', 1 open' if self.gm.pos else ''}")

    def _catch_up(self, last: int, now_i: int) -> None:
        """Today's minutes before the start, decided again in order without buying. A sale they call for, or the
        stop the held option went through meanwhile, is made now."""
        p, by = self.gm.pos, {}
        if p is not None and not p.carried:
            try:
                by = {minute_of_day(c["ts"]) - OPEN_MIN: c for c in self.feed.today_minutes(p.token, now_i)
                      if c["volume"] > 0}
            except Exception as e:
                write_audit_log(f"[BB3][BOOT] {p.symbol} candles failed: {e!r} — its slow exit arms from now on")
        for m in range(0, last + 1):
            h, c = self.live.hold, by.get(m)
            if h is not None and self.gm.pos is not None and c is not None and m >= h["minute"]:
                if h["stop"] is not None and c["low"] <= h["stop"]:
                    self.gm._alert("LATE_EXIT", f"{self.gm.pos.symbol}: its stop {h['stop']:.2f} was passed at "
                                   f"{core.hm(m)} while the app was closed — sold now", "warning")
                    self._sell("SL", self._sale(self.gm.pos.symbol)[1])
                elif m > h["minute"]:
                    self.live.option_minute(m, (c["open"], c["high"], c["low"], c["close"]))
            for a in self.live.step(m):
                if a["do"] == "sell" and self.gm.pos is not None:
                    self.gm._alert("LATE_EXIT", f"{self.gm.pos.symbol}: its exit came at {core.hm(m + 1)} while the "
                                   "app was closed — sold now", "warning")
                    self._sell(REASON.get(a["why"], "XOVER"), self._sale(self.gm.pos.symbol)[1])
        self.opt_fed = last

    def _refuse(self, code: str, msg: str, severity: str) -> None:
        self.refused = f"{code}: {msg}"
        self.gm.day_stats["refused"] = self.refused
        self.gm._alert(code, f"day refused — {msg}", severity)

    def _adopt_open(self) -> None:
        """Restart, first thing: an open row of today, or a weekend call from an earlier session, is taken up (its
        stop and the backstops work from now on, even on a day that is refused); any other open row is STALE."""
        p = self.gm.pos
        if p is not None and day_start_epoch_of(int(p.sig_ts or 0)) != self.ds:
            p.carried = True                    # held since an earlier session in this same run (the weekend call)
        try:
            for r in self.gm.open_rows_any_day():
                same = day_start_epoch_of(int(r.get("candle_ts") or 0)) == self.ds
                if self.gm.pos is not None and self.gm.pos.row_id == r.get("paper_trade_id"):
                    continue
                if (same or r.get("trade_class") == "weekend") and self.gm.pos is None:
                    self.gm.resume_row(r, carried=not same)
                elif same or r.get("trade_class") == "weekend":
                    self.gm.mark_stale(r, "a second open row (one trade at a time)")
                else:
                    self.gm.mark_stale(r, "an intraday trade, the app was closed through its exit")
        except Exception as e:
            self.gm._alert("RESUME_FAIL", f"open rows could not be read: {e!r}", "error")

    def _restore(self) -> None:
        """Restart, once armed: today's losing trades, and the open trade into the day's rules."""
        ds, live = self.ds, self.live
        try:
            rows = self.gm.today_rows(ds)
        except Exception as e:
            self.gm._alert("RESUME_FAIL", f"{e!r} — the day's losing-trade count starts at 0", "error")
            return
        for r in rows:
            if r.get("exit_price") is None or str(r.get("exit_reason") or "") == "STALE":
                continue
            if self.gm.net_of(r["entry_price"], r["exit_price"], int(r["qty"])) < 0:
                leg = str(r.get("trade_class") or "call")
                live.losing[leg] = live.losing.get(leg, 0) + 1
        self.gm.day_stats["entries"] = len(rows)
        p = self.gm.pos
        if p is not None:
            sig = (p.sig_ts - ds) // 60 - OPEN_MIN if not p.carried else mm(self.ncfg["eod"])
            entry_m = (p.entry_ts - ds) // 60 - OPEN_MIN if not p.carried else mm(self.ncfg["weekend"]["buy"])
            live.adopt(p.leg, p.side, sig, p.entry_px, entry_m, carried=p.carried)
            p.sl = live.hold["stop"]
        if rows or p:
            write_audit_log(f"[BB3][RESUME] today: {len(rows)} entries, losing {live.losing}"
                            f"{', 1 open' if p else ''}")

    # ── per minute ──
    def _feed_index(self, candles: List[dict]) -> None:
        for c in candles:
            m = minute_of_day(c["ts"]) - OPEN_MIN
            if 0 <= m < NB and m > self.fed:
                self.live.add(m, (c["open"], c["high"], c["low"], c["close"]))
                self.fed = m
                self.spot = {"close": c["close"], "ts": c["ts"] + 60}

    def _feed_option(self, now_i: int) -> None:
        """The held option's completed candles of today (a put's slow exit arms on their closes)."""
        h, p = self.live.hold if self.live else None, self.gm.pos
        if h is None or p is None or h.get("arm") is None or h.get("armed") or p.carried:
            return
        try:
            for c in self.feed.today_minutes(p.token, now_i):
                m = minute_of_day(c["ts"]) - OPEN_MIN
                if m > self.opt_fed and c["volume"] > 0:
                    self.opt_fed = m
                    if self.live.option_minute(m, (c["open"], c["high"], c["low"], c["close"])):
                        write_audit_log(f"[BB3][ARMED] {p.symbol} closed {c['close']} at {core.hm(m)} — slow exit armed")
        except Exception as e:
            self.gm.alert_once(f"optfetch{now_i // 300}", "OPT_FETCH", f"{p.symbol}: {e!r}", "warning")

    def _process_minute(self, m: int, now_i: int) -> bool:
        if self.fed < m:
            try:
                self._feed_index(self.feed.today_minutes(SPOT_TOKEN, now_i))
            except Exception as e:
                write_audit_log(f"[BB3][SPOT_FETCH] {e!r} — will retry")
            if self.fed < m:
                if now_i - self._boundary(m) >= SPOT_WAIT_S:
                    self.gm.alert_once(f"spotmiss{m}", "SPOT_MISSING", f"no BankNifty candle for {core.hm(m)} after "
                                       f"{SPOT_WAIT_S}s — decisions wait for it (the stop still works)", "error")
                return False
        if self.gm.pos is None and self.live.hold is not None:       # closed outside the engine (KILL, the panel)
            self.live.sold(getattr(self.gm, "last_net", None))
        self._feed_option(now_i)
        late = now_i - self._boundary(m) > LATE_S
        for a in self.live.step(m):
            if a["do"] == "sell":
                if self.gm.pos is not None:
                    self._sell(REASON.get(a["why"], "XOVER"), self._sale(self.gm.pos.symbol)[1])
            elif self.gm.pos is None:
                if late:
                    self._bump("late_buys")
                    self.gm.alert_once(f"late{m}", "LATE_DECISION", f"{a['leg']} signal of {core.hm(a['sig'])} decided "
                                       f"{now_i - self._boundary(m)}s late — not bought", "warning")
                    continue
                if self._buy(a, m):
                    self.opt_fed = m
        return True

    def _pick(self, a: dict) -> Optional[tuple]:
        """beacon_core.pick_strike on the signal minute's option candles. -> (strike, offset) or None."""
        side, sig, cap = a["side"], a["sig"], float(a["cap"])
        pick = self.ncfg["pick"]
        step = int(pick["step"])
        a0 = int(round(a["spot"] / step) * step)
        sg = 1 if side == "CE" else -1
        order = [a0 + sg * off * step for off in range(-int(pick["itm_steps"]), 11)]
        syms = [self.strikes[(K, side)]["sym"] for K in order if (K, side) in self.strikes]
        try:
            now = self.feed.quote(syms)
        except Exception:
            now = {}
        asked = [0]
        seen = {}

        def quote(K):
            meta = self.strikes.get((K, side))
            if meta is None:
                return None
            ltp = now.get(meta["sym"]) or 0
            if ltp > cap * CEIL_SLACK:
                return ltp, 0                       # too dear now: not asked for (fails the ceiling)
            if asked[0] >= PICK_FETCHES:
                return None
            asked[0] += 1
            c = None
            for k in range(2):
                try:
                    c = self.feed.option_minute(meta["token"], self.ds, sig)
                except Exception:
                    c = None
                if c is not None:
                    break
                if k == 0:
                    self.sleep(2.0)
            seen[K] = c
            if c is None or not (c[4] or 0) > 0:
                return None
            return c[3], c[4]
        k = core.pick_strike(a["spot"], side, quote, cap, pick)
        self.picks = (self.picks + [{"at": core.hm(sig), "leg": a["leg"], "strike": k[0] if k else None,
                                     "asked": asked[0]}])[-6:]
        return k

    def _buy(self, a: dict, m: int) -> bool:
        k = self._pick(a)
        if k is None:
            self._bump("no_option")
            write_audit_log(f"[BB3][PICK] {a['leg']} {core.hm(a['sig'])}: no option at or under ₹{a['cap']:g} that "
                            "traded 300 in that minute — not bought")
            return False
        K, off = k
        meta = self.strikes[(K, a["side"])]
        ltp = self._ltp(meta["sym"])
        stop_frac = None
        lane = self.live.lane_of(a["leg"])
        if lane is not None and a["leg"] != "weekend":
            stop_frac = lane["stop"]
        stop = ltp * (1 - stop_frac) if (ltp and stop_frac) else None
        note = (f"signal {core.hm(a['sig'])}, BankNifty {a['spot']:,.0f}, strike {K} ({'ITM' if off < 0 else 'OTM' if off > 0 else 'ATM'}"
                f"{abs(off) if off else ''}), ceiling ₹{a['cap']:g}")
        px = self.gm.open_trade(symbol=meta["sym"], token=meta["token"], side=a["side"], leg=a["leg"], ltp=ltp,
                                sig_ts=self.ds + (OPEN_MIN + a["sig"]) * 60, stop=stop, entry_spot=a["spot"], note=note)
        if px is None:
            return False
        h = self.live.bought(a["leg"], a["side"], a["sig"], px, m + 1)
        self.gm.pos.sl = h["stop"]
        return True

    # ── panel ──
    def phase(self) -> str:
        if self.day is None:
            return "PRE_OPEN"
        if self.refused and self.gm.pos is None:
            return "REFUSED"
        if not self.ready:
            return "BOOTING"
        p = self.gm.pos
        if p is not None:
            return "HOLDING_OVERNIGHT" if p.leg == "weekend" else "IN_POSITION"
        hm = minute_of_day(self.now_i)
        if hm >= OPEN_MIN + mm(self.ncfg.get("weekend", {}).get("buy", "15:21")) + 1:
            return "DONE"
        return "WAITING"
