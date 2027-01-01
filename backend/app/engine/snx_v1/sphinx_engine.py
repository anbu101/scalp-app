# backend/app/engine/snx_v1/sphinx_engine.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": the live day loop (PAPER and LIVE).
#
# Shape: Beacon's (its own daemon thread, REST only, one tick() a second). In the order of one tick:
#   1. what is held: its price every 2 seconds (stop, target), the timed sales (09:16, 09:20, 15:01, 15:11), the 15:22 backstop.
#      Nothing below can keep this from running: it needs no warm-up, no chain and no gauge;
#   2. the minute's one quote call: a second after each minute from 09:21 on, all three indexes and their option chains in
#      one answer (price, day volume, open interest). An answer more than 15 s late is no good: the minute is missed;
#   3. candles for the minutes nobody asked (09:15 to 09:20, all before a restart), one contract a second in a thread of its
#      own, never in the first 6 seconds of a minute, when the app's other strategies ask;
#   4. every COMPLETED minute, in order, once: LiveDay (sphinx_live.py, the backtest's own rules) says what to do. A buy
#      takes the option by the prices and units of the signal minute, and pays the price of the moment;
#   5. after 15:30 the day's option lines are kept for the gauge of the days to come (sphinx_lines.py).
# Kite's limits are one quote call and three candle calls a second for the whole app. This engine: one quote call a minute,
# one every 2 seconds while a morning or break option is held, one candle call a minute, and the fill of item 3.
# Fail-closed rules (each alerts): fewer than 15 Sensex sessions of warm-up, empty settings, no Sensex contracts -> no buys
# (an open position is still managed); a decision more than 60 s after its minute closed buys nothing; a Sensex minute that
# does not come holds the decisions until it does; no gauge -> no range break, the other trades go on.
from __future__ import annotations

import threading
import time
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from app.event_bus.audit_logger import write_audit_log
from app.services.still_working import beat
from app.engine.snx_v1 import sphinx_core as core
from app.engine.snx_v1 import sphinx_lines as SL
from app.engine.snx_v1.sphinx_core import INDEXES, NB, OPEN_MIN, SIDES, hm, mm
from app.engine.snx_v1.sphinx_feed import EXCH, KEY, SAY, TOKEN, SphinxFeed, day_start, epoch_of, in_words, minute_of_day, naive_ist
from app.engine.snx_v1.sphinx_live import SAY_LEG, SAY_SIDE, Chain, LiveDay, carried_out, due
from app.engine.snx_v1.sphinx_manager import EXIT_WORDS, SphinxManager

SETTINGS = ("lots", "lot_size", "weekend_on", "evening_on", "morning_on", "break_on")      # everything else is sphinx_core.FLAT_DEFAULTS
SETTLE_S = 3                       # let the minute's candle publish before reading it
FIRST_M = 2                        # no rule can signal before 09:17 has closed: no candle is asked for before 09:18
ASK_FROM_M = 5                     # the first quote call is at 09:21 (for 09:20)
ASK_AFTER_S, ASK_UNTIL_S, ASK_EVERY_S, ASK_ANYWAY_S = 1, 15, 2, 6      # (after 6 s the chains go before the held option)
SPOT_WAIT_S = 90                   # then alert that the index minute is missing (decisions wait for it)
EVENING_WAIT_S = 45                # so long the evening reading waits for the 15:14 candles of NIFTY and BankNifty
LATE_S = 60                        # a decision older than this buys nothing
BOOT_RETRY_S = 60
EXIT_POLL_S, EVENING_POLL_S = 2, 15
MIN_PRIOR, KEEP_PRIOR = 15, 45     # sessions before today: fewer than 15 = no buys; at most 45 are used
WITHOUT_TRIES = 5                  # so many tries a minute apart, then the day goes on without NIFTY's or BankNifty's warm-up
PICK_FETCHES, PICK_PAUSE_S = 10, 0.35     # option candles asked for at most when the signal minute had no answer (three a second)
CEIL_SLACK = 1.10                  # a strike whose price now is over 1.1 x the limit is not asked for
BACKSTOP_MIN = 15 * 60 + 22        # anything but a weekend or evening option: sold from 15:22
FILL_AFTER_S, FILL_EVERY_S, FILL_TRIES, FILL_ROWS_S = 6, 1.0, 3, 900
REFILL_MISSED = 3                  # so many missed minutes: read the candles again (at most every 15 minutes)
HISTORY_DAYS, HISTORY_FROM = 60, 8 * 60
MORE_UNTIL, MORE_EVERY_S = 9 * 60 + 30, 600      # ── SNX_HANDOUT_20261230 ── too few days, or no answer from the licence server: asked again
WINDOW = (9 * 60 + 5, 15 * 60 + 44)
KEEP_MINUTES = 338                 # a day with fewer known minutes is not kept for the gauge
GAUGE_SAY_M = 20                   # 09:35: say once that there is no gauge
QUIET_M = 5                        # ── SNX_LIVE_SAFE_20261228 ── an index whose option prices came today and stay away so many minutes: said once


def _own_history(store, upto: date) -> dict:
    from app.utils.app_paths import APP_HOME
    return SL.ensure_history(store, APP_HOME / "backtest" / "backtest.db", upto, sessions=HISTORY_DAYS)


def _app_history(store, upto: date) -> dict:
    """── SNX_HANDOUT_20261230 ── (TD-427) What this machine's own candles give, then the days it lacks from the licence server
    (or, on the Mac that has them, the days for the others)."""
    from app.engine.snx_v1 import sphinx_share as SH
    r = _own_history(store, upto)
    r.update(SH.after_history(store, upto))
    f = r.get("fetched")
    r["again"] = bool(f and (f["why"] or SH.short(store, upto)))
    return r


class SphinxEngine:
    def __init__(self, manager: SphinxManager, broker_manager=None, *, feed: Optional[SphinxFeed] = None, store=None,
                 history_fn: Optional[Callable] = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, trading_day_fn: Optional[Callable[[date], bool]] = None,
                 threads: bool = True):
        self.gm = manager
        self.feed = feed or SphinxFeed(lambda: broker_manager.get_data_kite())
        self.clock, self.sleep = clock, sleep
        self.trading_day_fn = trading_day_fn
        self.threads = threads                             # False = the two background jobs run inside tick() (tests)
        self._store, self._store_tried = store, store is not None
        self._history_fn = history_fn or _app_history
        self.lock = threading.RLock()                      # the chains' arrays (tick and the fill thread)
        self._quote_at = 0.0
        self.feed.pace = self._pace
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self.last_poll_ts: Optional[int] = None
        self._saw: Optional[bool] = None
        self._hist_day: Optional[date] = None
        self._hist_busy = self._hist_new = False
        self._hist_again: Optional[float] = None           # ── SNX_HANDOUT_20261230 ── when to ask for the missing days again
        self.hist_note: Optional[str] = None
        self.rules = core.leg_rules(core.FLAT_DEFAULTS)
        self._reset_day(None)
        manager.price_fn = lambda sym: self._sale(sym)[1]
        manager.kite_fn = lambda: self.feed.kite()                   # ── ORDER_FAULTS_20270101 ──

    def _reset_day(self, day: Optional[date]) -> None:
        self.day, self.ds = day, None
        self.ready, self.refused = False, None
        self.live: Optional[LiveDay] = None
        self.chains: Dict[str, Chain] = {}
        self.cfg: dict = dict(core.FLAT_DEFAULTS)
        self.expiry = self.next_day = None
        self.sessions: List[date] = []
        self.past: Dict[str, list] = {ix: [] for ix in INDEXES}
        self.before: List[tuple] = []
        self.left = -1
        self.next_m, self.first_m = 0, None
        self.boot_tries, self.boot_at, self.boot_alerted = 0, 0.0, False
        self._adopted, self._without = False, 0             # open rows read; tries with Sensex but without another index
        self._closed = self.gm.closed                      # ── SNX_LIVE_SAFE_20261228 ── the closed trades it knows of
        self._prior: Dict[str, dict] = {}
        self.asked = -1                                    # the last minute whose answer came or was given up
        self.answers = self.missed = 0
        self._ask_at = self._strikes_at = self._poll_at = self._priced_at = 0
        self._index_at = {}                                # index -> when its candles were asked for last
        self._filling, self._fill_at = False, 0
        # ── SNX_LIVE_SAFE_20261228 ── index -> [asked minutes in a row without its option prices, the first of them]; those that were said
        self._gaps: Dict[str, list] = {}
        self._silent: set = set()
        self._heard, self._cut = True, 0                   # did Kite answer for every option of the last pick that was asked for? those left out by the engine's own limit
        self._tries: Dict[tuple, int] = {}
        self.lines: Dict[str, Optional[dict]] = {}
        self.gauge_at: Optional[int] = None
        self.gauge_x: Optional[float] = None
        self.kept = False
        self.now_i, self._mode = 0, "PAPER"
        self.diag: Dict[str, int] = {}
        self.picks: List[dict] = []
        self.spot: Optional[dict] = None
        if day is not None:
            self.gm.new_day()

    # ── small helpers ──
    def _pace(self) -> None:
        """Kite takes one quote call a second: this engine keeps a second between its own."""
        wait = self._quote_at + 1.0 - self.clock()
        if 0 < wait <= 1.0:
            self.sleep(wait)
        self._quote_at = self.clock()

    def _bump(self, k: str, n: int = 1):
        self.diag[k] = self.diag.get(k, 0) + n

    def _m(self, now_i: int) -> int:
        """The session minute the clock stands in (09:15 = 0)."""
        return (int(now_i) - self.ds) // 60 - OPEN_MIN

    def _end(self, m: int) -> int:
        """Epoch at which session minute m has closed."""
        return self.ds + (OPEN_MIN + m + 1) * 60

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

    def _ahead(self) -> tuple:
        """── SNX_WEEKEND_20261229 ── (calendar days to the next session, (may an option be held to it, else why not)). A session on a
        Saturday or Sunday (a Budget day) is not known to the calendar: the sale is then on the session after it."""
        self.next_day = self._next_session(self.day)
        ok = self.next_day is not None and self.expiry >= self.next_day
        return (self.next_day - self.day).days if self.next_day else None, (ok, "" if ok else "the contract ends before the next session")

    def _next_session(self, d: date) -> Optional[date]:
        return next((x for x in (d + timedelta(days=k) for k in range(1, 12)) if self._is_trading_day(x)), None)

    def _left(self, d: date, expiry) -> int:
        """Sessions after d up to and including the expiry day: the known ones, after the last of them the calendar."""
        e = date.fromisoformat(expiry[:10]) if isinstance(expiry, str) else expiry
        last = self.sessions[-1] if self.sessions else d
        n = sum(1 for s in self.sessions if d < s <= e)
        x = max(d, last) + timedelta(days=1)
        while x <= e:
            n += self._is_trading_day(x)
            x += timedelta(days=1)
        return n

    def _try(self, what: str, fn, *a):
        """One part of the tick: a fault in it is logged (once a minute) and never stops the parts after it."""
        try:
            return fn(*a)
        except Exception as e:
            self._bump("faults")
            k = (what, self.now_i // 60)
            if self.__dict__.get("_fault") != k:
                self._fault = k
                write_audit_log(f"[SNX][{what}][ERR] {e!r}")
            return None

    # ── thread ──
    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="snx_v1_engine", daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False

    def _loop(self):
        write_audit_log("[SNX][ENGINE] loop up")
        while self._running:
            try:
                self._saw = None
                self.tick(self.clock())
                beat("SNX_V1", self._saw)
            except Exception as e:
                write_audit_log(f"[SNX][ENGINE][ERR] {e!r}")
            self.sleep(1.0)
        write_audit_log("[SNX][ENGINE] loop down")

    # ── one step ──
    def tick(self, now: float) -> None:
        now_i = int(now)
        self.now_i = self.last_poll_ts = now_i
        d, at = naive_ist(now_i).date(), minute_of_day(now_i)
        if not self._is_trading_day(d):
            return
        if self._hist_day != d and HISTORY_FROM <= at < 15 * 60 + 30:
            self._try("HISTORY", self._history_start, d)
        elif self._hist_again and now_i >= self._hist_again and not self._hist_busy and at < MORE_UNTIL:      # ── SNX_HANDOUT_20261230 ──
            self._try("HISTORY", self._history_start, d)
        if not WINDOW[0] <= at <= WINDOW[1]:
            return
        if self.day != d:
            self._reset_day(d)
            self.ds = day_start(now_i)
            self.first_m = self._m(now_i)
        self._mode = self.gm.mode()
        if not self.ready:
            self._try("BOOT", self._try_boot, now_i)
        self._try("LATE_BUY", self._follow, now_i)
        self._try("HELD", self._held, now_i)
        if not self.ready:
            return
        if self._mode != "OFF":
            self._try("ASK", self._ask, now_i)
            self._try("FILL", self._fill, now_i)
        self._try("DECIDE", self._decide, now_i)
        self._try("KEEP", self._keep_lines, now_i)

    # ── 1: what is held ──
    def _sale(self, sym: str) -> Tuple[Optional[float], Optional[float]]:
        """(last trade, what the option sells for now), None = not known."""
        self._priced_at = int(self.clock())
        try:
            last, px = self.feed.sale_quote(sym, self._priced_at)
        except Exception:
            last, px = None, None
        self._saw = px is not None
        return last, px

    def _follow(self, now_i: int) -> None:
        """── SNX_LIVE_SAFE_20261228 ── (DEF-343) A real buy nobody could settle: what it bought meanwhile is the open trade, or joins it."""
        if not self._adopted:                              # (the rows of the trade book are taken up first)
            return
        b = self.gm.late
        did, p, live = self.gm.follow(), self.gm.pos, self.live
        if not did or live is None:
            return
        m, leg = max(0, min(NB - 1, self._m(now_i))), SAY_LEG.get(b["leg"], b["leg"])
        if p is None or did == "nothing":
            live._see(m, f"{leg}: its order is over, nothing was bought")
            return
        self._took(p.leg, SIDES.index(p.side), self._m(p.sig_ts), p.entry_px, self._m(p.entry_ts), carried=p.carried)
        live._see(m, f"{leg}: its order filled late, {p.qty} units " + ("are sold at once" if p.leaving else "now"))

    def _took(self, leg: str, side: int, sig: int, px: float, minute: int, carried: bool = False) -> None:
        self.live.bought(leg if leg in self.live.legs else "morning", side, sig, px, minute, carried=carried)
        for sg in self.live.signals:
            if sg["m"] == sig and sg["leg"] == leg and sg["side"] == side:
                sg["done"] = True

    def _held(self, now_i: int) -> None:
        pos, live = self.gm.pos, self.live
        if pos is None:
            if live is not None and (live.hold is not None or self.gm.closed != self._closed):      # closed outside the engine (KILL, the panel, the 15:23 job)
                self._sold(self._m(now_i))
            return
        m, at = self._m(now_i), minute_of_day(now_i)
        why = getattr(pos, "leaving", None) or due(pos.leg, pos.carried, m, self.rules)
        if pos.carried and m < carried_out(pos.leg, self.rules) and why not in ("KILL", "MANUAL"):
            why = None                                               # ── SNX_LIVE_SAFE_20261228 ── (one that could not be sold yesterday: at 09:16 too)
        if why is None and at >= BACKSTOP_MIN and pos.leg not in core.NIGHTS:
            why = "EOD"
            self.gm.alert_once(f"backstop{pos.symbol}", "EOD_BACKSTOP", f"{pos.symbol} still open at {at // 60:02d}:{at % 60:02d} — "
                               f"sold now; its own sale at {hm(self.rules[pos.leg]['out'])} did not run", "critical")
        if why:
            pos.leaving = why                                        # once it has to go it goes, whatever the price does meanwhile
        every = EVENING_POLL_S if pos.leg in core.NIGHTS and why is None else EXIT_POLL_S
        if 0 <= now_i - self._poll_at < every or (why is None and pos.carried) or m < 0:      # ── LIVE_DAY1_20261229 ── (0 <=: the computer's clock may be set back)
            return
        self._poll_at = now_i
        last, px = self._sale(pos.symbol)
        if px:
            pos.mark, pos.priced = px, True
        if why is None:
            if last and pos.sl is not None and last <= pos.sl:       # the stop reads trades only, as the backtest does
                why = pos.leaving = "SL"
            elif px and pos.tp is not None and px >= pos.tp:
                why = pos.leaving = "TP"
        if why is None:
            return
        out = self.rules[pos.leg]["out"] if why in ("TIME", "NEXT_MORNING") else None
        if out is not None and self.first_m is not None and self.first_m > out:
            self.gm.alert_once(f"late{pos.symbol}", "LATE_EXIT", f"{pos.symbol}: its {hm(out)} sale came while the app was closed — "
                               "sold now", "warning")
        if not px:
            self._bump("no_sale_price")
            pos.waits = getattr(pos, "waits", None) or now_i
            if now_i - pos.waits >= 30:
                self.gm.alert_once(f"noprice{pos.symbol}{pos.sig_ts}{why}", "BROKER_UNREADABLE", f"{pos.symbol}: its sale ({EXIT_WORDS.get(why, why)}) "
                                   "waits for a price: Kite gives none. Tried again every 2 seconds.", "error")
            if pos.mode != "LIVE" or now_i - pos.waits < 30:
                self._unsold(pos, at)
                return                                               # (── SNX_LIVE_SAFE_20261228 ── a real order finds a price of its own)
        else:
            pos.waits = None
        if self._sell(why, px, last) is None:
            self._unsold(pos, at)

    def _unsold(self, pos, at: int) -> None:
        """── SNX_LIVE_SAFE_20261228 ── The last minute of the day, and a real option that had to go is still there."""
        n = pos.qty - pos.sold_units - int((pos.sale or {}).get("done") or 0)
        if at >= WINDOW[1] and pos.mode == "LIVE" and self.gm.pos is pos and n > 0:
            self.gm.alert_once(f"unsold{pos.symbol}{pos.sig_ts}", "SNX_UNSOLD", f"{pos.symbol}: {n} units could not be sold before trading ended. " + (
                "It expires today: the exchange settles it at its closing price." if self.expiry == self.day else
                "The app sends no more orders today and sells them on the next trading day, right after the market opens. Look at Positions in Kite."), "critical")

    def _sell(self, why: str, px: Optional[float], last: Optional[float] = None) -> Optional[float]:
        got = self.gm.close_trade(reason=why, ltp=px, again=True)
        if got is not None:
            if px and last is not None and px != last:
                self._bump("sold_at_bid")
                write_audit_log(f"[SNX][EXIT] ₹{px} is the best bid: the option had not traded for over a minute")
            if self.live is not None:
                self._sold(self._m(int(self.clock())))
        return got

    def _sold(self, m: int) -> None:
        """The open trade is gone. ── SNX_LIVE_SAFE_20261228 ── The parts of one buy count as one trade among the day's losing ones."""
        unseen, self._closed = self.live.hold is None, self.gm.closed      # (its late buy came and was sold in one go: the engine never saw it)
        self.live.sold(self.gm.last_net, m)
        if self.gm.parts or unseen:
            try:
                self.live.losing = self._losing(self.gm.today_rows(self.ds))
            except Exception as e:
                write_audit_log(f"[SNX][EXIT] the day's losing trades could not be counted again: {e!r}")

    def _losing(self, rows: list) -> Dict[str, int]:
        """Today's closed trades that lost money, per kind of trade; rows of the same contract and signal are one trade."""
        net: Dict[tuple, float] = {}
        for r in rows:
            if r.get("exit_price") is None or str(r.get("exit_reason") or "") == "STALE":
                continue
            k = (str(r.get("trade_class") or "morning"), r["symbol"], r.get("candle_ts"))
            net[k] = net.get(k, 0.0) + self.gm.net_of(r["entry_price"], r["exit_price"], int(r["qty"]), r["symbol"])
        out = {leg: 0 for leg in core.LEGS}
        for (leg, _, _), v in net.items():
            out[leg] = out.get(leg, 0) + (v < 0)
        return out

    # ── boot: settings, warm-up, contracts, restart ──
    def _refuse(self, code: str, msg: str, severity: str) -> None:
        self.refused = f"{code}: {msg}"
        self.gm.day_stats["refused"] = self.refused
        self.gm._alert(code, f"day refused — {msg}", severity)

    def _blind(self, at: int, code: str, msg: str, refuse_code: str) -> None:
        """Something the day needs is not there yet: say it at 09:20, give the day up at 15:00."""
        write_audit_log(f"[SNX][BOOT] {msg} — tried again every {BOOT_RETRY_S} s")
        if at >= 9 * 60 + 20 and not self.boot_alerted:
            self.boot_alerted = True
            self.gm._alert(code, f"{msg}: Sphinx buys nothing until it is there", "error")
        if at >= 15 * 60:
            self._refuse(refuse_code, f"{msg} by 15:00 — not trading today", "error")

    def _try_boot(self, now_i: int) -> None:
        if self.refused or (self.boot_tries and now_i - self.boot_at < BOOT_RETRY_S):
            return
        self.boot_tries += 1
        self.boot_at = now_i
        at = minute_of_day(now_i)
        if not self._adopted:
            self._adopted = self._adopt_open()
            if not self._adopted:
                return                                       # tried again in a minute; nothing is bought until they can be read
        flat = self.gm.cfg() or {}
        if not flat:
            return self._refuse("CFG_MISSING", "strategy settings empty — the loader path is broken?", "critical")
        self.cfg = dict(core.FLAT_DEFAULTS, **{k: flat[k] for k in SETTINGS if k in flat})
        for ix in INDEXES:
            if ix in self._prior:
                continue
            try:
                raw = self.feed.index_sessions(ix, self.day)
            except Exception as e:
                write_audit_log(f"[SNX][BOOT] {SAY[ix]} warm-up failed: {e!r}")
                continue
            days = {d: core.index_day(r) for d, r in raw.items() if len(r) >= core.MIN_CANDLES}
            if len(days) >= MIN_PRIOR:
                self._prior[ix] = days
            else:
                write_audit_log(f"[SNX][BOOT] {SAY[ix]}: {len(days)} of {MIN_PRIOR} sessions of warm-up")
            self.sleep(0.4)                                          # Kite: three candle calls a second for the whole app
        if "S" not in self._prior:
            return self._blind(at, "WARMUP", "no Sensex warm-up (the sessions before today)", "NO_WARMUP")
        gone = [SAY[ix] for ix in INDEXES if ix not in self._prior]
        self._without += bool(gone)
        if gone and self._without < WITHOUT_TRIES:                   # (a refused call when everybody asks at once is no reason)
            return self._blind(at, "WARMUP", f"no warm-up of {in_words(gone)}", "NO_WARMUP")
        try:
            listed = self.feed.chains(self.day)
        except Exception as e:
            listed = {}
            write_audit_log(f"[SNX][BOOT] instrument list failed: {e!r}")
        if "S" not in listed:
            return self._blind(at, "NO_CHAIN", "no Sensex weekly options listed", "NO_CHAIN")
        self._arm(now_i, listed, gone)

    def _arm(self, now_i: int, listed: dict, gone: List[str]) -> None:
        self.sessions = sorted(self._prior["S"])
        prior = {ix: [d[k] for k in sorted(d)][-KEEP_PRIOR:] for ix, d in self._prior.items()}
        self.expiry = listed["S"][0]
        gap, held = self._ahead()
        self.live = LiveDay(self.cfg, prior, evening_day=held, gap_days=gap)      # ── SNX_WEEKEND_20261229 ──
        self.chains = {ix: Chain(ix, *listed[ix]) for ix in INDEXES if ix in listed and self.live.ur.get(ix)}
        self._gone_contract()
        self._restore()
        self._load_history()
        self.next_m = min(NB, max(0, self._m(now_i) - 1))            # the minute that closed last; the ones before are past
        self._read_index("S", now_i)
        self._missed_exit(now_i)
        self.ready = True
        lot = {v["lot"] for v in listed["S"][1].values()}
        write_audit_log(
            f"[SNX][BOOT] armed: mode={self._mode} lots={self.cfg['lots']} lot={self.cfg['lot_size'] or sorted(lot)} "
            f"weekend={self.cfg['weekend_on']} evening={self.cfg['evening_on']} morning={self.cfg['morning_on']} break={self.cfg['break_on']}; warm-up "
            f"{len(prior['S'])} sessions to {self.sessions[-1]}{', without ' + in_words(gone) if gone else ''}; "
            + "; ".join(f"{SAY[ix]} {c.expiry} ({len(c.listed)} contracts)" for ix, c in self.chains.items())
            + f"; next session {self.next_day}{' (a break: weekend trade)' if self.live.night else ''}, {self.left} left to the expiry; gauge history "
            + ", ".join(f"{SAY[ix]} {len(self.past[ix])}" for ix in INDEXES)
            + (f"; first minute decided {hm(self.next_m)}" if 0 <= self.next_m < NB else "") + (", 1 open" if self.gm.pos else ""))
        lv, ur = self.live.lv, self.live.ur
        write_audit_log(f"[SNX][BOOT] Sensex yesterday {lv['c']:,.2f}, R1 {lv['r1']:,.2f}, S1 {lv['s1']:,.2f}; usual day range "
                        + ", ".join(f"{SAY[ix]} {ur[ix]:,.1f}" for ix in INDEXES if ur.get(ix))
                        + ("" if self.live.moved is None else f"; it closed {self.live.moved:+.2f} usual day ranges from the close before")
                        + ("" if self.live.no_side is None else f": no morning or break {SAY_SIDE[self.live.no_side]} today"))

    def _adopt_open(self) -> bool:
        """First thing of a day: an open row of today, or the weekend or evening option of an earlier session, is taken up (its sale
        works from now on, whatever else fails). A real position of an earlier session is always taken up and sold; a paper one
        that is no weekend or evening trade is STALE. -> could the rows be read?"""
        p = self.gm.pos
        if p is not None and day_start(int(p.sig_ts or 0)) != self.ds:
            p.carried = True                                         # held since an earlier session in this same run
        try:
            for r in self.gm.open_rows_any_day():
                same = day_start(int(r.get("candle_ts") or 0)) == self.ds
                if self.gm.pos is not None and self.gm.pos.row_id == r.get("paper_trade_id"):
                    continue
                live = str(r.get("trade_mode") or "").upper() == "LIVE"
                if self.gm.pos is not None:
                    self.gm.mark_stale(r, "a second open row (one trade at a time)")
                elif same or live or r.get("trade_class") in core.NIGHTS:
                    self.gm.resume_row(r, carried=not same)
                else:
                    self.gm.mark_stale(r, "a day trade, the app was closed through its sale")
            if self.gm.pos is None:
                self.gm._keep_sale(None)                             # (a note of a sale that is over)
            return True
        except Exception as e:
            self.gm.alert_once("rows", "RESUME_FAIL", f"open rows could not be read: {e!r} — tried again every minute, nothing is bought until then", "error")
            if self.boot_tries > 1 and (self.gm.mode() == "LIVE" or self.gm.live_left()):      # ── SNX_LIVE_SAFE_20261228 ── a minute later: a real trade may hang on it
                self.gm.alert_once("rows2", "RESUME_FAIL", "Sphinx: the app cannot read its trade book, so it does not know whether a trade is open. Look at Positions in Kite: "
                                   "a Sensex option of Sphinx that is open there is not watched now. Tried again every minute.", "critical", raw=repr(e))
            return False

    def _gone_contract(self) -> None:
        """A carried paper option whose contract is not listed any more has expired while the app was closed. ── ORDER_FAULTS_20270101 ── (DEF-435) A real one stays until its
        sale: that asks Zerodha (its stop order may have sold it before), and books what the exchange paid for it (_settled)."""
        p = self.gm.pos
        if p is None or not p.carried or p.symbol in {v["sym"] for v in self.chains["S"].listed.values()}:
            return
        p.gone = True
        if p.mode == "LIVE":
            return
        self.gm.mark_stale({"paper_trade_id": p.row_id, "symbol": p.symbol, "trade_class": p.leg, "entry_price": p.entry_px,
                            "trade_mode": p.mode}, "its contract has expired while the app was closed")
        self.gm.pos = None

    def _restore(self) -> None:
        """Restart in the day: today's losing trades, when it sold last, and the open trade into the day's rules."""
        ds, live = self.ds, self.live
        try:
            rows, last = self.gm.today_rows(ds), self.gm.last_sale(ds)
        except Exception as e:
            self.gm._alert("RESUME_FAIL", f"{e!r} — the day's losing-trade count starts at 0", "error")
            rows, last = [], None
        live.losing, self._closed = self._losing(rows), self.gm.closed
        if last is not None:
            live.sold_m = self._m(last)
        self.gm.day_stats["entries"] = n = len({(r["symbol"], r.get("candle_ts")) for r in rows})
        self.gm.parts = self.gm.parts or len(rows) > n     # ── SNX_LIVE_SAFE_20261228 ── a buy of before the restart came in parts
        p = self.gm.pos
        if p is not None:
            live.bought(p.leg if p.leg in live.legs else "morning", SIDES.index(p.side), self._m(p.sig_ts), p.entry_px,
                        self._m(p.entry_ts), carried=p.carried)
        if rows or p:
            write_audit_log(f"[SNX][RESUME] today: {len(rows)} entries, losing {live.losing}{', 1 open' if p else ''}")

    def _missed_exit(self, now_i: int) -> None:
        """An option bought today that went through its stop or its target while the app was closed is sold now."""
        p = self.gm.pos
        if p is None or p.carried or (p.sl is None and p.tp is None) or self.first_m is None or self.first_m <= self._m(p.entry_ts):
            return
        try:
            rows = self.feed.today(p.token, self.ds, now_i)
        except Exception as e:
            write_audit_log(f"[SNX][BOOT] {p.symbol} candles failed: {e!r} — its stop works from now on")
            return
        for m in sorted(rows):
            if m <= self._m(p.entry_ts) or not rows[m][4]:
                continue
            why = "SL" if p.sl is not None and rows[m][2] <= p.sl else "TP" if p.tp is not None and rows[m][1] >= p.tp else None
            if why:
                self.gm._alert("LATE_EXIT", f"{p.symbol}: its {EXIT_WORDS[why]} was passed at {hm(m)} while the app was closed — "
                               "sold now", "warning")
                p.leaving = why
                return

    # ── the sessions before today: the gauge's history ──
    def store(self):
        if self._store is None and not self._store_tried:
            self._store_tried = True
            try:
                self._store = SL.LinesStore()
            except Exception as e:
                self.hist_note = "the file with the option history cannot be opened"
                write_audit_log(f"[SNX][HISTORY] {e!r}")
        return self._store

    def _history_start(self, d: date) -> None:
        self._hist_day, self._hist_again = d, None
        st = self.store()
        if st is None or self._hist_busy:
            return
        self._hist_busy = True

        def job():
            t0 = time.monotonic()
            try:
                r = self._history_fn(st, d - timedelta(days=1)) or {}
                self.hist_note = r.get("why")
                miss, thin = ({SAY[ix]: len(v) for ix, v in (r.get(k) or {}).items() if v} for k in ("missing", "thin"))
                few = f"; too little of the option chain stored for {thin}, any lines the app kept itself stay" if thin else ""      # ── THIN_HISTORY_20261229 ──
                if r.get("again"):                                   # ── SNX_HANDOUT_20261230 ──
                    self._hist_again = self.clock() + MORE_EVERY_S
                got, sent = r.get("fetched") or {}, r.get("sent") or {}
                few += f"; from the licence server { {SAY[ix]: n for ix, n in got['got'].items()} or 'nothing new'}{', ' + got['why'] if got['why'] else ''}" if got else ""
                few += f"; handed out { {SAY[ix]: n for ix, n in sent['sent'].items()} or 'nothing new'}{', ' + sent['why'] if sent['why'] else ''}" if sent else ""
                write_audit_log(f"[SNX][HISTORY] {r.get('sessions', 0)} sessions looked at, last {r.get('last')}; {r.get('built', 0)} days "
                                f"worked out, {r.get('kept', 0)} known; missing {miss or 'none'}{few}; {r.get('why') or 'complete'}; "
                                f"{time.monotonic() - t0:.0f} s")
            except Exception as e:
                self.hist_note = "the option history could not be read"
                write_audit_log(f"[SNX][HISTORY][ERR] {e!r}")
            finally:
                self._hist_busy, self._hist_new = False, True
        self._job(job, "snx_v1_history")

    def _job(self, fn, name: str) -> None:
        if self.threads:
            threading.Thread(target=fn, name=name, daemon=True).start()
        else:
            fn()

    def _load_history(self) -> None:
        """The lines of the last sessions, for the gauge (20) and the evening's price check (59)."""
        self._hist_new = False
        self.left = self._left(self.day, self.expiry)
        st = self.store()
        if st is None:
            return
        self.sessions = sorted(set(self.sessions) | {d for d in st.days("S") if d < self.day})
        self.left = self._left(self.day, self.expiry)
        self.past = SL.recent(st, self.sessions)
        self.before = SL.late_prices(st, self.sessions, self._left)

    # ── 2: the minute's quote call ──
    def _strikes(self, now_i: int) -> bool:
        """Which strikes to ask for: around the index, from 09:20 on. False = no index price yet."""
        if all(c.K for c in self.chains.values()):
            return True
        if now_i < self.ds + (9 * 60 + 20) * 60 + 5 or now_i - self._strikes_at < 5:
            return False
        self._strikes_at = now_i
        for ix, c in self.chains.items():
            if not c.K and self._read_index(ix, now_i):
                rows = self.live.rows[ix]
                shut = [r[3] for r in rows.values()]
                with self.lock:                                      # after a late start: for the whole way the index went today
                    for px in (min(shut), max(shut), rows[max(rows)][3]):
                        c.around(px)
        return any(c.K for c in self.chains.values())

    def _read_index(self, ix: str, now_i: int) -> bool:
        """Today's finished 1-minute candles of an index. -> is there any?"""
        try:
            for m, r in self.feed.today(TOKEN[ix], self.ds, now_i).items():
                self.live.add(ix, m, r)
        except Exception as e:
            write_audit_log(f"[SNX][INDEX] {SAY[ix]} {e!r} — tried again")
        rows = self.live.rows[ix]
        if ix == "S" and rows:
            m = max(rows)
            self.spot = {"close": rows[m][3], "ts": self._end(m)}
        if rows and ix in self.chains:
            with self.lock:
                self.chains[ix].index_minutes({m: r[3] for m, r in rows.items()})
        return bool(rows)

    def _ask(self, now_i: int) -> None:
        if not self.chains or not self._strikes(now_i):
            return
        m = self._m(now_i) - 1                                       # the minute that has just closed
        if not ASK_FROM_M <= m < NB or self.asked >= m:
            return
        late = now_i - self._end(m)
        if late > ASK_UNTIL_S:
            self.asked = m
            if self.first_m is not None and m >= self.first_m:
                self.missed += 1
                write_audit_log(f"[SNX][CHAIN] {hm(m)}: no answer from Kite in {ASK_UNTIL_S} s — a missed minute")
            if self._ask_at >= self._end(m):                         # (while the app sleeps or the strategy is off nobody asks)
                self._came(m, {ix: False for ix, c in self.chains.items() if c.K})
            return
        if late < ASK_AFTER_S or now_i - self._ask_at < ASK_EVERY_S or (now_i <= self._priced_at and late < ASK_ANYWAY_S):
            return                                                   # (one quote call a second: the held option's was now)
        self._ask_at = now_i
        with self.lock:
            asked = {ix: c.contracts() for ix, c in self.chains.items() if c.K}
        names = [KEY[ix] for ix in asked] + [f"{EXCH[ix]}:{v['sym']}" for ix in asked for _, v in asked[ix]]
        t0 = time.monotonic()
        try:
            q = self.feed.quotes(names)
        except Exception as e:
            self._bump("ask_failed")
            write_audit_log(f"[SNX][CHAIN] {hm(m)}: {e!r} — tried again")
            return
        took, late = time.monotonic() - t0, int(self.clock()) - self._end(m)
        if late > ASK_UNTIL_S:                                       # ── SNX_LIVE_SAFE_20261228 ── (by now these are the prices of a later moment: the next look gives the minute up)
            return
        words = [self._take(ix, m, asked[ix], q) for ix in asked]
        if not any(w for w in words):
            return
        self.asked = m
        self.answers += 1
        self._came(m, {ix: bool(w) for ix, w in zip(asked, words)})
        if self.answers <= 5 or self.answers % 60 == 0 or not all(words):
            write_audit_log(f"[SNX][CHAIN] {hm(m)}: {len(names)} names in {took:.2f} s, {late} s after the minute; "
                            + "; ".join(w or f"{SAY[ix]} NOTHING" for ix, w in zip(asked, words)))

    # ── SNX_LIVE_SAFE_20261228 ── (DEF-349) an index whose option prices stop: the range break takes no signal while one is missing
    def _came(self, m: int, came: Dict[str, bool]) -> None:
        """Minute m was asked for: whose option prices came?"""
        for ix, ok in came.items():
            if ok:
                self._gaps.pop(ix, None)
                self._silent.discard(ix)
            else:
                self._gaps.setdefault(ix, [0, m])[0] += 1
        self._say_silent(m)

    def _gone_quiet(self) -> Dict[str, int]:
        """The indexes that answered today and have not in the last minutes that were asked for -> the first minute missing."""
        with self.lock:
            seen = {ix for ix, c in self.chains.items() if c.snap.any()}
        return {ix: g[1] for ix, g in self._gaps.items() if ix in seen and g[0] >= QUIET_M}

    def _say_silent(self, m: int) -> None:
        if self.live is None:
            return
        new = {ix: q for ix, q in self._gone_quiet().items() if ix not in self._silent}
        gauge = self.live.legs["break"]["on"] and m <= mm(self.cfg["break_until"])
        if "S" in new and m <= mm(self.cfg["evening_read"]):
            self._silent.update(new)
            self._no_prices(f"No option prices of {in_words(new)} since {hm(min(new.values()))}", gauge)
        elif new and gauge and "S" not in self._silent:              # (while Sensex has none it waits already)
            self._silent.update(new)
            self.gm._alert("SNX_GAUGE_OFF", f"Range break waits: no option prices of {in_words(new)} since {hm(min(new.values()))}. "
                           "The other trades go on. It comes back by itself when the prices do.", "warning")

    def _no_prices(self, what: str, gauge: bool) -> None:
        """No chain of Sensex. A signal of the two other trades still asks for its few options one by one."""
        self.gm.alert_once(f"none{what}", "SNX_NO_PRICES", what + (": the range break waits for them" if gauge else "") + ". The other trades are still tried, option by option.", "error")

    def _take(self, ix: str, m: int, asked: list, q: dict) -> str:
        """One chain out of the answer. -> what came, in words ("" = nothing usable)."""
        px_ix = float((q.get(KEY[ix]) or {}).get("last_price") or 0)
        said, n, atm = {}, [0, 0, 0, 0], (core.nearest(px_ix, core.STEP[ix]), 0)
        for key, v in asked:
            r = q.get(f"{EXCH[ix]}:{v['sym']}")
            if r is None:
                continue
            px, dv, oi = float(r.get("last_price") or 0), int(r.get("volume") or 0), float(r.get("oi") or 0)
            at = epoch_of(r.get("last_trade_time"))
            today = day_start(at) == self.ds if at is not None else dv > 0
            if not today or px <= 0:                                 # yesterday's price is no price
                px, dv = None, 0
            said[key] = (px, dv, oi or None)
            n[0] += 1
            n[1] += px is not None
            n[2] += dv > 0
            n[3] += oi > 0
        if px_ix <= 0 or not n[1]:
            return ""
        c = self.chains[ix]
        with self.lock:
            c.take(m, said, px_ix)
            c.around(px_ix)
        px, dv, oi = said.get(atm) or (None, None, None)
        return (f"{SAY[ix]} {px_ix:,.2f} exp {c.expiry}: {len(asked)} asked, {n[0]} came, {n[1]} with a price, {n[2]} with units, "
                f"{n[3]} with open interest ({atm[0]:.0f} CE: price {px}, units today {dv}, open interest {oi})")

    # ── 3: candles for the minutes nobody asked ──
    def _fill(self, now_i: int) -> None:
        if self._filling or not self.chains or now_i < self._end(ASK_FROM_M) + FILL_AFTER_S or self._m(now_i) > NB:
            return
        m = min(NB - 1, self._m(now_i) - 1)
        with self.lock:
            # a strike is read after its first answer: from then on the units of its minutes come from the answers
            todo = [(ix, k, v) for ix, c in self.chains.items() for k, v in c.contracts()
                    if k not in c.filled and k in c.day_vol and self._tries.get((ix, k), 0) < FILL_TRIES]
            whole = {ix for ix, c in self.chains.items() if c.day_vol and not c.loaded}
            if not todo and now_i - self._fill_at >= FILL_ROWS_S:
                whole = {ix for ix, c in self.chains.items() if c.day_vol and len(c.missed(m - 1)) >= REFILL_MISSED}
                todo = [(ix, k, v) for ix in whole for k, v in self.chains[ix].contracts()]
            mid = {ix: float(np.median(c.K)) if c.K else 0.0 for ix, c in self.chains.items()}
        if not todo and not whole:
            return
        # nearest strikes first, the three chains in turn
        todo.sort(key=lambda t: (abs(t[1][0] - mid[t[0]]) / core.STEP[t[0]], t[0], t[1][1]))
        self._filling, self._fill_at = True, now_i
        self._job(lambda: self._fill_job(self.day, todo, whole, m), "snx_v1_fill")

    def _fill_job(self, day: date, todo: list, whole: set, upto: int) -> None:
        """Ask for these contracts' candles of today, one a second. whole = the chains whose minutes up to `upto` count as
        known after it."""
        t0, n, failed, last = time.monotonic(), {ix: [0, 0, 0] for ix in INDEXES}, 0, None
        try:
            queue = list(todo)
            while queue:
                if self.day != day:
                    return
                if self.threads:
                    if not self._running:
                        return
                    s = int(self.clock()) % 60
                    if s < FILL_AFTER_S:                              # the other strategies' seconds
                        self.sleep(FILL_AFTER_S - s)
                        continue
                ix, key, v = queue.pop(0)
                now = int(self.clock())
                try:
                    rows = self.feed.today(v["token"], self.ds, now, oi=True)
                    with self.lock:
                        if self.day != day:
                            return
                        self.chains[ix].candles(key, rows, min(NB - 1, (now - self.ds) // 60 - OPEN_MIN - 1))
                except Exception as e:
                    failed, last = failed + 1, e
                    self._tries[(ix, key)] = self._tries.get((ix, key), 0) + 1
                    if self._tries[(ix, key)] < FILL_TRIES:
                        queue.append((ix, key, v))
                    self.sleep(2.0)
                    continue
                n[ix][0] += 1
                n[ix][1] += bool(rows)
                n[ix][2] += any(r[5] > 0 for r in rows.values())
                self.sleep(FILL_EVERY_S)
            for ix in whole:
                self._read_index(ix, int(self.clock()))
                with self.lock:
                    self.chains[ix].covered(upto)
            if whole or failed:
                write_audit_log(f"[SNX][FILL] candles of 09:15 to {hm(upto)}: " + "; ".join(
                    f"{SAY[ix]} {a} contracts answered, {b} with candles, {o} with open interest" for ix, (a, b, o) in n.items() if a or ix in whole)
                    + f"; {failed} calls failed{f' ({last!r})' if last else ''}; {time.monotonic() - t0:.0f} s")
        finally:
            self._filling = False

    # ── 4: decisions, completed minutes in order ──
    def _decide(self, now_i: int) -> None:
        if self._hist_new and not self._hist_busy:
            self._load_history()
        while self.next_m < NB and now_i >= self._end(max(self.next_m, FIRST_M)) + SETTLE_S:
            if not self._minute(self.next_m, now_i):
                break
            self.next_m += 1

    def _have(self, ix: str, m: int, now_i: int) -> bool:
        """Is the index candle of minute m (or a later one) in? Asked for at most every 2 seconds."""
        rows = self.live.rows[ix]
        if (not rows or max(rows) < m) and now_i - self._index_at.get(ix, 0) >= 2:
            self._index_at[ix] = now_i
            self._read_index(ix, now_i)
        return bool(rows) and max(rows) >= m

    def _minute(self, m: int, now_i: int) -> bool:
        late = now_i - self._end(m)
        decides = m <= mm(self.cfg["evening_read"])                 # after 15:14 the minutes are only read for the days to come
        if not self._have("S", m, now_i) and (decides or late < ASK_UNTIL_S):
            if decides and late >= SPOT_WAIT_S:
                self.gm.alert_once(f"spot{m // 15}", "SPOT_MISSING", f"no Sensex candle for {hm(m)} after {SPOT_WAIT_S} s — decisions "
                                   "wait for it (the sales still work)", "error")
            return False
        evening = m == mm(self.cfg["evening_read"])
        if evening and not all([self._have(ix, m, now_i) for ix in ("N", "B")]) and late < EVENING_WAIT_S:
            return False
        if evening and self.next_day is not None and (self._next_session(self.day) or self.next_day) > self.next_day:
            # ── SNX_WEEKEND_20261229 ── a holiday was entered since the morning (an earlier date is a holiday file that cannot be read: not believed)
            self.live.ahead(*self._ahead())
            self.left = self._left(self.day, self.expiry)
            write_audit_log(f"[SNX] the next session is {self.next_day} now{' (a break: weekend trade)' if self.live.night else ''}, {self.left} left to the expiry")
        reading = self._mode != "OFF" and any(c.K for c in self.chains.values())
        if reading and m >= ASK_FROM_M and self.asked < m and late <= ASK_UNTIL_S:
            return False                                             # its answer may still come
        flat, unread = self.gm.read()
        if not unread:                                               # ── ONE_READ_20270101 ── (DEF-463) else as they were: the built-in settings have all four on
            self.live.switches(flat)
        x = self._gauge(m) if reading and m >= ASK_FROM_M else float("nan")
        with self.lock:
            kn = [c.known() for c in self.chains.values() if c.snap.any()]        # (a chain that never answered is not in the gauge)
        self.live.shaky = {z for z in (m, m - 1, m - 2) if z >= 0 and any(not k[z] for k in kn)}
        self._say_gauge(m, x)
        s = self.lines.get("S") or {}
        for a in self.live.step(m, x, s.get("p"), self.before, self.left):
            if a["do"] == "sell":
                p = self.gm.pos
                if p is not None:
                    p.leaving = a["why"]
                    last, px = self._sale(p.symbol)
                    if px is None or self._sell(a["why"], px, last) is None:
                        self.live._see(m, f"{'Weekend' if self.live.night and self.live.legs['weekend']['on'] else 'Evening'} trade: not bought, the open trade could not be sold in time")
                        break
                continue
            if self.gm.pos is not None:
                break
            if late > LATE_S:
                self._bump("late_buys")
                self.gm.alert_once(f"late{m}", "LATE_DECISION", f"{SAY_LEG[a['leg']]} signal of {hm(a['sig'])} decided {late} s after its "
                                   "minute — not bought", "warning")
                continue
            if self._mode == "OFF":
                self._bump("off")
                continue
            if self._buy(a, m):
                break
        return True

    def _gauge(self, m: int) -> float:
        """The gauge at minute m, NaN = no reading. Keeps today's lines (the evening's price check reads them)."""
        with self.lock:
            self.lines = {ix: (self.chains[ix].lines(m, self.live.ur.get(ix)) if ix in self.chains else None) for ix in INDEXES}
        x = float(core.gauge(self.lines, self.past)[m])
        if np.isfinite(x):
            self.gauge_x, self.gauge_at = x, m
        return x

    def gauge_note(self) -> Optional[str]:
        """Why there is no gauge right now, in words; None = it reads (or it is not needed)."""
        if self.live is None or not self.live.legs["break"]["on"] or self._mode == "OFF":
            return None
        m = min(self.next_m, NB) - 1
        quiet = self._gone_quiet()                                   # ── SNX_LIVE_SAFE_20261228 ──
        if quiet:
            return f"no option prices of {in_words(quiet)} since {hm(min(quiet.values()))}"
        if self.gauge_at is not None and self.gauge_at >= m:
            return None
        if m < ASK_FROM_M:
            return "starts at 09:21"
        if not any(c.K for c in self.chains.values()) or not self.answers:
            return "Kite gives no option prices"
        if not any(c.loaded for c in self.chains.values()):
            return "the first minutes of the day are being read"
        with self.lock:
            oi = [ix for ix, c in self.chains.items() if c.K and c.has_oi()]
        if not oi:
            return "Kite sends no open interest for the options"
        n = max(len(self.past[ix]) for ix in oi)
        if n < core.GAUGE_MIN:
            return f"the option history has only {n} of the {core.GAUGE_MIN} sessions it needs" + (" so far" if self._hist_busy else "")
        return "the option prices cannot be read against the days before"

    def _say_gauge(self, m: int, x: float) -> None:
        if GAUGE_SAY_M <= m <= mm(self.cfg["break_until"]) and np.isfinite(x) and self.live.legs["break"]["on"] and not self._hist_busy:
            # ── THIN_HISTORY_20261229 ── the gauge reads, but an index has too few days behind it and takes no part: said once
            few = {SAY[ix]: len(self.past[ix]) for ix in self.chains if len(self.past[ix]) < core.GAUGE_MIN}
            if few:
                self.gm.alert_once("gauge_short", "SNX_GAUGE_SHORT", f"The range break is judged without {in_words(few)} today: of the {core.GAUGE_MIN} earlier days "
                                   f"needed, {' and '.join(str(n) for n in few.values())} are stored. A backtest can show other trades.", "warning")
        if m < GAUGE_SAY_M or m > mm(self.cfg["break_until"]) or np.isfinite(x) or self.gauge_at is not None:
            return
        if not self.answers:                                         # ── SNX_LIVE_SAFE_20261228 ── not one answer since the first question of this run
            n, first = max(self._gaps.values(), default=(0, 0))
            if n >= QUIET_M and self.live.legs["break"]["on"] and self._mode != "OFF":
                self._no_prices(f"Kite gives no option prices since {hm(first)}", True)
            return
        why = self.gauge_note()
        if why and not self._filling and not self._hist_busy and "being read" not in why:
            self.gm.alert_once("gauge", "SNX_GAUGE_OFF", f"Range break is off today: {why}. The other trades go on. "
                               "It comes back by itself when that changes.", "warning")

    # ── a buy ──
    def _pick(self, a: dict, m: int) -> Optional[Tuple[float, int]]:
        """sphinx_core.pick_strike on the signal minute. -> (strike, steps out of the money) or None."""
        c, side, cap = self.chains["S"], a["side"], float(a["cap"])
        with self.lock:
            fast = bool(c.K) and m >= 1 and bool(c.snap[m]) and bool(c.snap[m - 1])
            if fast:
                k = core.pick_strike(a["spot"], side, cap, lambda K: c.quote(K, side, m) if (K, side) in c.listed and self.gm.alone(c.listed[(K, side)]["sym"]) else None, self.cfg)      # ── EMBER_F_20270101 ──
        self._heard, self._cut = True, 0                             # ── SNX_LIVE_SAFE_20261228 ── (DEF-350) "no option" and "no answer" are two things
        if fast:
            return self._picked(a, k, 0)
        # no answer for that minute (before 09:21, or a missed one): what they cost now, then the minute's candles, a few
        near = core.nearest(a["spot"], core.STEP["S"])
        meta = {K: v for (K, s), v in c.listed.items() if s == side and abs(K - near) <= 10 * core.STEP["S"] + 1}
        names, now_q, asked, blind = [f"BFO:{v['sym']}" for v in meta.values()], {}, [0], [0]
        for k in range(3):
            try:
                now_q = self.feed.quotes(names)
                break
            except Exception as e:
                write_audit_log(f"[SNX][PICK] {e!r}")
                self.sleep(1.0)

        def quote(K):
            v = meta.get(K)
            if v is None or not self.gm.alone(v["sym"]):             # ── EMBER_F_20270101 ── (another LIVE strategy holds it: the next strike)
                return None
            r = now_q.get(f"BFO:{v['sym']}") or {}
            px = float(r.get("last_price") or 0)
            if r and (px > cap * CEIL_SLACK or int(r.get("volume") or 0) < float(self.cfg["min_units"])):
                return px, 0                                         # too dear, or not that many units the whole day
            if asked[0] >= PICK_FETCHES:
                self._cut += 1                                       # (the engine's own limit: no fault of Kite's)
                return None
            for k in range(3):
                self.sleep(PICK_PAUSE_S)
                asked[0] += 1
                try:
                    x = self.feed.one_minute(v["token"], self.ds, m)
                    return None if x is None else (x[3], x[4])
                except Exception as e:
                    write_audit_log(f"[SNX][PICK] {v['sym']} {e!r}")
                    self.sleep(1.0)
            blind[0] += 1
            return None
        k = core.pick_strike(a["spot"], side, cap, quote, self.cfg)
        self._heard = k is not None or not blind[0]                  # an option that could not be read may have been the one
        return self._picked(a, k, asked[0])

    def _picked(self, a, k, asked: int):
        self.picks = (self.picks + [{"at": hm(a["sig"]), "leg": a["leg"], "strike": k[0] if k else None, "asked": asked}])[-6:]
        return k

    def _buy(self, a: dict, m: int) -> bool:
        k, say = self._pick(a, m), f"{SAY_LEG[a['leg']]}, {SAY_SIDE[a['side']]}"
        if k is None:
            self._bump("no_option")
            if not self._heard:
                self.live._see(m, f"{say}: Kite did not give the option prices of that minute — not bought")
                self.gm._alert("NO_QUOTE", f"{say} of {hm(m)}: Kite did not give the option prices of that minute — nothing bought", "error")
                return False
            self.live._see(m, f"{say}: " + (f"none of the {PICK_FETCHES} options looked at" if self._cut else f"no option up to ₹{a['cap']:,.0f}")
                           + f" traded {self.cfg['min_units']} units in that minute — not bought")
            write_audit_log(f"[SNX][PICK] {a['leg']} {hm(m)}: no option at or under ₹{a['cap']:,.2f} that traded "
                            f"{self.cfg['min_units']} units in that minute — not bought")
            return False
        K, off = k
        v = self.chains["S"].listed[(K, a["side"])]
        ltp = None
        for n in range(3):
            try:
                ltp = self.feed.ltp(v["sym"])
            except Exception as e:
                write_audit_log(f"[SNX][PICK] price of {v['sym']}: {e!r}")
            if ltp:
                break
            self.sleep(1.0)
        r = self.live.legs[a["leg"]]
        note = (f"signal {hm(m)}, Sensex {a['spot']:,.0f}, strike {K:.0f} ({'ITM' if off < 0 else 'OTM' if off > 0 else 'ATM'}"
                f"{abs(off) if off else ''}), limit ₹{a['cap']:,.0f}")
        px = self.gm.open_trade(symbol=v["sym"], token=v["token"], side=SIDES[a["side"]], leg=a["leg"], ltp=ltp,
                                sig_ts=self.ds + (OPEN_MIN + m) * 60, stop_frac=r["stop"], target_frac=r["target"],
                                lot=v["lot"], note=note, switch=f"{a['leg']}_on")
        if px is None:                                               # ── SNX_LIVE_SAFE_20261228 ── an order whose end nobody knows is not "did not go through"
            b = self.gm.late
            mine = b is not None and b["leg"] == a["leg"] and b["sig_ts"] == self.ds + (OPEN_MIN + m) * 60
            self.live._see(m, f"{say}: " + ("the buy did not go through" if b is None else "its order is not settled at Zerodha yet" if mine else
                                            f"no order sent, the one for {b['symbol']} is not settled at Zerodha yet"))
            return False
        self._took(a["leg"], a["side"], m, px, self._m(int(self.clock())))
        return True

    # ── 5: the day's lines, for the days to come ──
    def _keep_lines(self, now_i: int) -> None:
        if self.kept or self.next_m < NB or self._filling or now_i < self._end(NB - 1) + 10:
            return
        self.kept = True
        st = self.store()
        if st is None:
            return
        words = []
        for ix, c in self.chains.items():
            with self.lock:
                n, x = int(c.known().sum()), c.lines(NB - 1, self.live.ur.get(ix)) if c.K else None
            if x is None or n < KEEP_MINUTES:
                words.append(f"{SAY[ix]} not kept ({n} of {NB} minutes known)")
                continue
            ok = st.put(ix, self.day, x, expiry=c.expiry.isoformat(), src=SL.LIVE)
            words.append(f"{SAY[ix]} {'kept' if ok else 'is there already from the stored candles'} ({n} minutes, open interest in "
                         f"{int(np.isfinite(x['c']).sum())})")
        write_audit_log("[SNX][LINES] today's option lines for the gauge: " + "; ".join(words))

    # ── panel ──
    def phase(self) -> str:
        if self.day is None:
            return "PRE_OPEN"
        p = self.gm.pos
        if self.refused and p is None:
            return "REFUSED"
        if p is not None:
            return "HOLDING_OVERNIGHT" if p.leg in core.NIGHTS else "IN_POSITION"
        if not self.ready:
            return "BOOTING" if self._adopted or not self.boot_tries else "NO_BOOK"      # ── SNX_LIVE_SAFE_20261228 ── (its own trades cannot be read)
        return "DONE" if self.next_m > mm(self.cfg["evening_read"]) else "WAITING"
