# backend/app/engine/bb_v3/beacon_engine.py
#
# ── BB3_PAPER_20261226 ── (TD-370) BB_V3 "Beacon": the live day loop. ── BB3_LIVE_20261229 ── (TD-409) PAPER and LIVE.
#
# Shape: that of Ember's first engine: its own daemon thread, REST only (no new KiteTicker), one tick() a second:
#   1. while a trade is open, the held option's price every 2 seconds: at or under the stop it sells. Nothing below can keep this
#      from running (it needs no warm-up and no chain); a sale that has to be made is tried until it is through (pos.leaving).
#      What is held from an earlier session is sold here too: the weekend call at 09:20, any other real option at 09:16;
#   2. every COMPLETED minute, in order, never skipped: Kite's 1-minute candles of the BankNifty index
#      (NSE:NIFTY BANK, the candles the backtest's Dhan download holds) go into LiveDay (beacon_live.py),
#      which answers with what to do now (sell, buy). A buy picks the option on the signal minute's candles:
#      10 strikes in the money first, then outward, the first monthly option at or under the price ceiling that
#      traded at least 300 units in that minute (Kite's own 1-minute option candles, volume included);
#   3. a backstop: anything bought today but the weekend call is sold from 15:22. A real position that will not go is tried
#      until 15:44, and then said (NFO options trade to 15:45).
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
from app.engine.bb_v3.beacon_live import LEGS, LiveDay, MIN_CANDLES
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
WINDOW = (9 * 60 + 5, 15 * 60 + 44)     # ── LIVE_DAY1_20261229 ── to 15:44 (was 15:31), as Sphinx's: options trade until 15:45, and an app started at 15:33 has to find
                                        # its open trade first, sell it, and look at the account after the sale
LIVE_UNTIL = WINDOW[1]
DECIDE_UNTIL = 15 * 60 + 31         # later only what is open is looked after: no warm-up, no decisions
PRICE_WAIT_S = 30                  # a sale that waits so long for a price: said, and a real one goes out without it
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
        self._reset_day(None)
        manager.price_fn = lambda sym: self._sale(sym)[1]            # ── BB3_LIVE_20261229 ── (KILL and "Close this trade" sell at a price of now)
        manager.kite_fn = lambda: self.feed.kite()                   # ── SAME_STRIKE_20270101 ── (DEF-442) as Ember's and Sphinx's engine: the order code asks Kite for what the exchange paid for an ended contract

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
        self._adopted = False                              # ── BB3_LIVE_20261229 ── the open rows of the trade book were read
        self._closed = self.gm.closed                      # the closed trades it knows of
        self.diag: Dict[str, int] = {}
        self.picks: List[dict] = []
        self.spot: Optional[dict] = None
        if day is not None:
            self.gm.new_day()

    def _bump(self, k: str, n: int = 1):
        self.diag[k] = self.diag.get(k, 0) + n

    def _m(self, now_i: int) -> int:
        """The session minute the clock stands in (09:15 = 0)."""
        return (int(now_i) - self.ds) // 60 - OPEN_MIN

    def _try(self, what: str, fn, *a):
        """── BB3_LIVE_20261229 ── One part of the tick: a fault in it is logged (once a minute) and never stops the parts after it."""
        try:
            return fn(*a)
        except Exception as e:
            self._bump("faults")
            k = (what, self.now_i // 60)
            if self.__dict__.get("_fault") != k:
                self._fault = k
                write_audit_log(f"[BB3][{what}][ERR] {e!r}")
            return None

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
        if not self._is_trading_day(d) or not WINDOW[0] <= hm <= WINDOW[1]:
            return
        if self.day != d:
            self._reset_day(d)
            self.ds = day_start_epoch_of(now_i)
        if not self.ready:
            self._try("BOOT", self._try_boot, now_i)
        self._try("LATE_BUY", self._follow, now_i)
        self._try("HELD", self._held, now_i)
        if self.ready and hm <= DECIDE_UNTIL:
            self._try("DECIDE", self._decide, now_i)

    def _decide(self, now_i: int) -> None:
        """2 ── decisions, completed minutes in order."""
        while self.next_m < NB and now_i >= self._boundary(self.next_m) + SETTLE_S:
            if not self._process_minute(self.next_m, now_i):
                break
            self.next_m += 1

    def _see(self, m: int, text: str) -> None:
        """One line for the panel's list of what it saw today."""
        if self.live is not None:
            self.live.seen.append((max(0, min(NB - 1, m)), text))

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
        return last, px

    # ── 1: what is held ── BB3_LIVE_20261229 ── (Sphinx's loop, sphinx_engine.py, with Beacon's times)
    def _follow(self, now_i: int) -> None:
        """A real buy nobody could settle: what it bought meanwhile is the open trade, or joins it."""
        if not self._adopted:                              # (the rows of the trade book are taken up first)
            return
        b = self.gm.late
        did, p, live = self.gm.follow(), self.gm.pos, self.live
        if not did or live is None:
            return
        m, leg = self._m(now_i), self.gm.LEG_WORDS.get(b["leg"], b["leg"])
        if p is None or did == "nothing":
            self._see(m, f"{leg}: its order is over, nothing was bought")
            return
        self._took(p)
        self._see(m, f"{leg}: its order filled late, {p.qty} units " + ("are sold at once" if p.leaving else "now"))

    def _took(self, p) -> None:
        """The open trade goes into the day's rules: its stop, and the put's slow exit (once armed it stays armed)."""
        h = self.live.hold
        armed = bool(h and h["leg"] == p.leg and h["armed"])
        if p.carried:                                      # (bought on an earlier session: only the way out counts)
            sig, entry_m = mm(self.ncfg["eod"]), mm(self.ncfg["weekend"]["buy"])
        else:
            sig, entry_m = self._m(p.sig_ts), self._m(p.entry_ts)
        p.sl = self.live.adopt(p.leg, p.side, sig, p.entry_px, entry_m, carried=p.carried, armed=armed)["stop"]

    def _held(self, now_i: int) -> None:
        pos, live = self.gm.pos, self.live
        if pos is None:
            if live is not None and (live.hold is not None or self.gm.closed != self._closed):      # closed outside the engine (KILL, the panel, the 15:23 job)
                self._sold()
            return
        m, at = self._m(now_i), minute_of_day(now_i)
        why = pos.leaving
        if pos.carried:
            out = self.gm._carried_at(pos.leg)
            if m < out and why not in ("KILL", "MANUAL"):
                why = None                                 # (also one that could not be sold yesterday: not in the first minute)
            elif why is None:
                why = "WEEKEND" if pos.leg == "weekend" else "EOD"
                if self.refused:
                    self.gm.alert_once(f"refused{pos.symbol}", "WEEKEND_EXIT", f"{pos.symbol}: sold now, although no new trades are taken today", "error")
        elif why is None and at >= BACKSTOP_MIN and pos.leg != "weekend":
            why = "EOD"
            self.gm.alert_once(f"backstop{pos.symbol}", "EOD_BACKSTOP", f"{pos.symbol} still open at {at // 60:02d}:{at % 60:02d} — sold now; the "
                               "15:21 square-off did not run", "critical")
        if why:
            pos.leaving = why                              # once it has to go it goes, whatever the price does meanwhile
        if m < 0 or 0 <= now_i - self._last_exit_poll < EXIT_POLL_S:      # ── LIVE_DAY1_20261229 ── (0 <=: the computer's clock may be set back)
            return
        self._last_exit_poll = now_i
        last, px = self._sale(pos.symbol)
        if px:
            pos.mark, pos.priced = px, True
        if why is None and not pos.carried and last and pos.sl is not None and last <= pos.sl:      # the stop reads trades only, as the backtest does
            why = pos.leaving = "SL"
        if why is not None:
            self._out(pos, why, last, px)

    def _out(self, pos, why: str, last: Optional[float], px: Optional[float]) -> None:
        """It has to go: sold at px, or it waits for a price (a real order finds one of its own after PRICE_WAIT_S)."""
        now_i = int(self.clock())
        if not px:
            self._bump("no_sale_price")
            pos.waits = getattr(pos, "waits", None) or now_i
            if now_i - pos.waits >= PRICE_WAIT_S:
                self.gm.alert_once(f"noprice{pos.symbol}{pos.sig_ts}{why}", "BROKER_UNREADABLE", f"{pos.symbol}: its sale "
                                   f"({self.gm.EXIT_WORDS.get(why, why)}) waits for a price: Kite gives none. Tried again every 2 seconds.", "error")
            if pos.mode != "LIVE" or now_i - pos.waits < PRICE_WAIT_S:
                self._unsold(pos)
                return
        else:
            pos.waits = None
        if self._sell(why, px, last) is None:
            self._unsold(pos)

    def _unsold(self, pos) -> None:
        """The last minute of the day, and a real option that had to go is still there."""
        n = pos.qty - pos.sold_units - int((pos.sale or {}).get("done") or 0)
        if minute_of_day(int(self.clock())) >= LIVE_UNTIL and pos.mode == "LIVE" and self.gm.pos is pos and n > 0:
            self.gm.alert_once(f"unsold{pos.symbol}{pos.sig_ts}", "SNX_UNSOLD", f"{pos.symbol}: {n} units could not be sold before trading ended. " + (
                "It expires today: the exchange settles it at its closing price." if self.expiry == self.day else
                "The app sends no more orders today and sells them on the next trading day, right after the market opens. Look at Positions in Kite."), "critical")

    def _sell(self, reason: str, px: Optional[float], last: Optional[float] = None) -> Optional[float]:
        """-> the price, or None: a real sale is not through yet (_held goes on with it)."""
        pos = self.gm.pos
        if pos is not None:
            pos.leaving = pos.leaving or reason
        got = self.gm.close_trade(reason=reason, ltp=px, again=True)
        if got is None:
            return None
        if px and px != last:
            self._bump("sold_at_bid")
            write_audit_log(f"[BB3][EXIT] ₹{px} is the best bid: the option had not traded for over {STALE_S} s")
        if self.live is not None:
            self._sold()
        return got

    def _sold(self) -> None:
        """The open trade is gone. The parts of one buy count as one trade among the day's losing ones."""
        unseen, self._closed = self.live.hold is None, self.gm.closed      # (its late buy came and was sold in one go: the engine never saw it)
        self.live.sold(self.gm.last_net)
        if self.gm.parts or unseen:
            try:
                self.live.losing = self._losing(self.gm.today_rows(self.ds))
            except Exception as e:
                write_audit_log(f"[BB3][EXIT] the day's losing trades could not be counted again: {e!r}")

    def _losing(self, rows: list) -> Dict[str, int]:
        """Today's closed trades that lost money, per kind of trade; rows of the same contract and signal are one trade."""
        net: Dict[tuple, float] = {}
        for r in rows:
            if r.get("exit_price") is None or str(r.get("exit_reason") or "") == "STALE":
                continue
            k = (str(r.get("trade_class") or self.gm._leg_of(r)), r["symbol"], r.get("candle_ts"))
            net[k] = net.get(k, 0.0) + self.gm.net_of(r["entry_price"], r["exit_price"], int(r["qty"]), r["symbol"])
        out = {leg: 0 for leg in LEGS}
        for (leg, _, _), v in net.items():
            out[leg] = out.get(leg, 0) + (v < 0)
        return out

    # ── boot: settings, warm-up, chain, restart ──
    def _try_boot(self, now_i: int) -> None:
        if self.refused:
            return
        if self.boot_attempts and now_i - self.boot_last_try < BOOT_RETRY_S:
            return
        self.boot_attempts += 1
        self.boot_last_try = now_i
        hm = minute_of_day(now_i)
        if not self._adopted:
            self._adopted = self._adopt_open()
            if not self._adopted:
                return                                     # ── BB3_LIVE_20261229 ── tried again in a minute; nothing is bought until they can be read
        if hm > DECIDE_UNTIL:
            return
        flat, unread = self.gm.read()
        if unread and self.gm.day_waits(now_i):            # ── ONE_READ_20270101 ── (the rules of the whole day come from here)
            self.boot_last_try = now_i - BOOT_RETRY_S + 5
            return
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
        self.next_day = self._next_session(self.day)
        gap = (self.next_day - self.day).days if self.next_day else None
        self.live = LiveDay(self.ncfg, prior, next_gap_days=gap,
                            expires_before_next=bool(self.next_day and self.expiry and self.expiry < self.next_day))
        self._gone_contract()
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
        q = self.gm.qty(self._lot())
        write_audit_log(f"[BB3][BOOT] armed: mode={self.gm.mode()} lots={q[0]} lot={q[1]} "
                        f"warm-up {len(prior)} sessions, monthly {self.expiry} ({len(self.strikes)} options), next session "
                        f"{self.next_day} (break {gap} days); {last + 1} minutes of today already decided"
                        f"{', 1 open' if self.gm.pos else ''}")
        if unread:                                         # ── ONE_READ_20270101 ──
            self._refuse("CFG_REFUSED", "its settings could not be read when the app started. The open trade is sold by its rules, nothing new is bought. Start the app again to change that", "critical")

    def _lot(self) -> int:
        """Units a lot, as the contracts say it (0 = they do not agree or do not say)."""
        lots = {v["lot"] for v in self.strikes.values() if v.get("lot")}
        return lots.pop() if len(lots) == 1 else 0

    def _catch_up(self, last: int, now_i: int) -> None:
        """Today's minutes before the start, decided again in order without buying. A sale they call for, or the
        stop the held option went through meanwhile, is made now. ── BB3_LIVE_20261229 ── Once it has to go (a real sale may
        take a while: _held goes on with it) no other exit is looked for."""
        p, by = self.gm.pos, {}
        if p is not None and not p.carried:
            try:
                by = {minute_of_day(c["ts"]) - OPEN_MIN: c for c in self.feed.today_minutes(p.token, now_i)
                      if c["volume"] > 0}
            except Exception as e:
                write_audit_log(f"[BB3][BOOT] {p.symbol} candles failed: {e!r} — its slow exit arms from now on")
        for m in range(0, last + 1):
            h, c = self.live.hold, by.get(m)
            stays = self.gm.pos is not None and not self.gm.pos.leaving
            if h is not None and stays and c is not None and m >= h["minute"]:
                if h["stop"] is not None and c["low"] <= h["stop"]:
                    self.gm._alert("LATE_EXIT", f"{self.gm.pos.symbol}: its stop {h['stop']:.2f} was passed at "
                                   f"{core.hm(m)} while the app was closed — sold now", "warning")
                    self._sell_now("SL")
                elif m > h["minute"]:
                    self.live.option_minute(m, (c["open"], c["high"], c["low"], c["close"]))
            for a in self.live.step(m):
                if a["do"] == "sell" and self.gm.pos is not None and not self.gm.pos.leaving:
                    self.gm._alert("LATE_EXIT", f"{self.gm.pos.symbol}: its exit came at {core.hm(m + 1)} while the "
                                   "app was closed — sold now", "warning")
                    self._sell_now(REASON.get(a["why"], "XOVER"))
        self.opt_fed = last

    def _sell_now(self, reason: str) -> None:
        """A sale the day's rules call for. Not through, or no price: _held goes on with it every 2 seconds."""
        pos = self.gm.pos
        pos.leaving = pos.leaving or reason
        last, px = self._sale(pos.symbol)
        if px:
            pos.mark, pos.priced = px, True
        self._out(pos, pos.leaving, last, px)

    def _refuse(self, code: str, msg: str, severity: str) -> None:
        self.refused = f"{code}: {msg}"
        self.gm.day_stats["refused"] = self.refused
        self.gm._alert(code, f"day refused — {msg}", severity)

    def _adopt_open(self) -> bool:
        """First thing of a day: an open row of today, or a weekend call of an earlier session, is taken up (its stop and its sale work
        from now on, even on a day that is refused). ── BB3_LIVE_20261229 ── A real position of an earlier session is always taken up and
        sold; a paper call or put of an earlier session is STALE. -> could the rows be read?"""
        p = self.gm.pos
        if p is not None and day_start_epoch_of(int(p.sig_ts or 0)) != self.ds:
            p.carried = True                    # held since an earlier session in this same run (the weekend call)
        try:
            for r in self.gm.open_rows_any_day():
                same = day_start_epoch_of(int(r.get("candle_ts") or 0)) == self.ds
                if self.gm.pos is not None and self.gm.pos.row_id == r.get("paper_trade_id"):
                    continue
                live = str(r.get("trade_mode") or "").upper() == "LIVE"
                if self.gm.pos is not None:
                    self.gm.mark_stale(r, "a second open row (one trade at a time)")
                elif same or live or r.get("trade_class") == "weekend":
                    self.gm.resume_row(r, carried=not same)
                else:
                    self.gm.mark_stale(r, "an intraday trade, the app was closed through its exit")
            if self.gm.pos is None:
                self.gm._keep_sale(None)                             # (a note of a sale that is over)
            return True
        except Exception as e:
            self.gm.alert_once("rows", "RESUME_FAIL", f"open rows could not be read: {e!r} — tried again every minute, nothing is bought until then", "error")
            if self.boot_attempts > 1 and (self.gm.mode() == "LIVE" or self.gm.live_left()):      # a minute later: a real trade may hang on it
                self.gm.alert_once("rows2", "RESUME_FAIL", "Beacon: the app cannot read its trade book, so it does not know whether a trade is open. Look at Positions in Kite: "
                                   "a BankNifty option of Beacon that is open there is not watched now. Tried again every minute.", "critical", raw=repr(e))
            return False

    def _gone_contract(self) -> None:
        """A paper weekend call whose contract is not listed any more has expired while the app was closed: nobody can price it. (A real
        one stays: its sale asks Zerodha, and what is not there any more is booked as closed there.)"""
        p = self.gm.pos
        if p is None or not p.carried or p.mode == "LIVE" or p.symbol in {v["sym"] for v in self.strikes.values()}:
            return
        self.gm.mark_stale({"paper_trade_id": p.row_id, "symbol": p.symbol, "trade_class": p.leg, "entry_price": p.entry_px,
                            "trade_mode": p.mode}, "its contract has expired while the app was closed")
        self.gm.pos = None

    def _restore(self) -> None:
        """Restart, once armed: today's losing trades, and the open trade into the day's rules."""
        live = self.live
        try:
            rows = self.gm.today_rows(self.ds)
        except Exception as e:
            self.gm._alert("RESUME_FAIL", f"{e!r} — the day's losing-trade count starts at 0", "error")
            rows = []
        live.losing, self._closed = self._losing(rows), self.gm.closed
        self.gm.day_stats["entries"] = n = len({(r["symbol"], r.get("candle_ts")) for r in rows})
        self.gm.parts = self.gm.parts or len(rows) > n     # a real buy of before the restart came in parts
        p = self.gm.pos
        if p is not None:
            self._took(p)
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
            self._sold()
        self._feed_option(now_i)
        for a in self.live.step(m):
            if a["do"] == "sell":
                if self.gm.pos is not None and not self.gm.pos.leaving:
                    self._sell_now(REASON.get(a["why"], "XOVER"))
            elif self.refused:                             # ── ONE_READ_20270101 ──
                continue
            elif self.gm.pos is not None:                  # ── BB3_LIVE_20261229 ── its sale is not through at Zerodha
                self._see(m, f"{a['leg']} {core.hm(a['sig'])}: the trade before it is not sold yet - not bought")
            else:
                late = int(self.clock()) - self._boundary(m)      # (a real sale just before may have taken its time)
                if late > LATE_S:
                    self._bump("late_buys")
                    self.gm.alert_once(f"late{m}", "LATE_DECISION", f"{a['leg']} signal of {core.hm(a['sig'])} decided "
                                       f"{late}s late — not bought", "warning")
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
        note = (f"signal {core.hm(a['sig'])}, BankNifty {a['spot']:,.0f}, strike {K} ({'ITM' if off < 0 else 'OTM' if off > 0 else 'ATM'}"
                f"{abs(off) if off else ''}), ceiling ₹{a['cap']:g}")
        px = self.gm.open_trade(symbol=meta["sym"], token=meta["token"], side=a["side"], leg=a["leg"], ltp=ltp,
                                sig_ts=self.ds + (OPEN_MIN + a["sig"]) * 60, stop_frac=stop_frac, lot=meta["lot"], note=note)
        if px is None:
            b = self.gm.late                               # ── BB3_LIVE_20261229 ── an order whose end nobody knows is not "did not go through"
            if b is not None:
                mine = b["leg"] == a["leg"] and b["sig_ts"] == self.ds + (OPEN_MIN + a["sig"]) * 60
                self._see(m, f"{a['leg']} {core.hm(a['sig'])}: " + ("its order is not settled at Zerodha yet" if mine else
                                                                   f"no order sent, the one for {b['symbol']} is not settled at Zerodha yet"))
            return False
        h = self.live.bought(a["leg"], a["side"], a["sig"], px, m + 1)
        self.gm.pos.sl = h["stop"]
        return True

    # ── panel ──
    def phase(self) -> str:
        if self.day is None:
            return "PRE_OPEN"
        p = self.gm.pos
        if self.refused and p is None:
            return "REFUSED"
        if p is not None:
            return "HOLDING_OVERNIGHT" if p.leg == "weekend" else "IN_POSITION"
        if not self.ready:
            return "BOOTING" if self._adopted or not self.boot_attempts else "NO_BOOK"      # ── BB3_LIVE_20261229 ── (its own trades cannot be read)
        hm = minute_of_day(self.now_i)
        if hm >= OPEN_MIN + mm(self.ncfg.get("weekend", {}).get("buy", "15:21")) + 1:
            return "DONE"
        return "WAITING"
