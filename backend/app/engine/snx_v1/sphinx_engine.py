# backend/app/engine/snx_v1/sphinx_engine.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": the live day loop (PAPER and LIVE).
#
# Shape: Beacon's (its own daemon thread, REST only, one tick() a second). In the order of one tick:
#   1. what is held: its price every 2 seconds (stop, target), the timed sales (09:16, 15:01, 15:11), the 15:22 backstop.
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
# does not come holds the decisions until it does; no gauge -> no range break, the two other trades go on.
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
from app.engine.snx_v1.sphinx_feed import EXCH, KEY, SAY, TOKEN, SphinxFeed, day_start, epoch_of, minute_of_day, naive_ist
from app.engine.snx_v1.sphinx_live import SAY_LEG, SAY_SIDE, Chain, LiveDay, due
from app.engine.snx_v1.sphinx_manager import EXIT_WORDS, SphinxManager

SETTINGS = ("lots", "lot_size", "evening_on", "morning_on", "break_on")      # everything else is sphinx_core.FLAT_DEFAULTS
SETTLE_S = 3                       # let the minute's candle publish before reading it
FIRST_M = 2                        # no rule can signal before 09:17 has closed: no candle is asked for before 09:18
ASK_FROM_M = 5                     # the first quote call is at 09:21 (for 09:20)
ASK_AFTER_S, ASK_UNTIL_S, ASK_EVERY_S = 1, 15, 2
SPOT_WAIT_S = 90                   # then alert that the index minute is missing (decisions wait for it)
EVENING_WAIT_S = 45                # so long the evening reading waits for the 15:14 candles of NIFTY and BankNifty
LATE_S = 60                        # a decision older than this buys nothing
BOOT_RETRY_S = 60
EXIT_POLL_S, EVENING_POLL_S = 2, 15
MIN_PRIOR, KEEP_PRIOR = 15, 45     # sessions before today: fewer than 15 = no buys; at most 45 are used
WITHOUT_TRIES = 5                  # so many tries a minute apart, then the day goes on without NIFTY's or BankNifty's warm-up
PICK_FETCHES, PICK_PAUSE_S = 10, 0.35     # option candles asked for at most when the signal minute had no answer (three a second)
CEIL_SLACK = 1.10                  # a strike whose price now is over 1.1 x the limit is not asked for
BACKSTOP_MIN = 15 * 60 + 22        # anything but the evening option: sold from 15:22
FILL_AFTER_S, FILL_EVERY_S, FILL_TRIES, FILL_ROWS_S = 6, 1.0, 3, 900
REFILL_MISSED = 3                  # so many missed minutes: read the candles again (at most every 15 minutes)
HISTORY_DAYS, HISTORY_FROM = 60, 8 * 60
WINDOW = (9 * 60 + 5, 15 * 60 + 44)
KEEP_MINUTES = 338                 # a day with fewer known minutes is not kept for the gauge
GAUGE_SAY_M = 20                   # 09:35: say once that there is no gauge


def _app_history(store, upto: date) -> dict:
    from app.utils.app_paths import APP_HOME
    return SL.ensure_history(store, APP_HOME / "backtest" / "backtest.db", upto, sessions=HISTORY_DAYS)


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
        self.hist_note: Optional[str] = None
        self.rules = core.leg_rules(core.FLAT_DEFAULTS)
        self._reset_day(None)
        manager.price_fn = lambda sym: self._sale(sym)[1]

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
        self._prior: Dict[str, dict] = {}
        self.asked = -1                                    # the last minute whose answer came or was given up
        self.answers = self.missed = 0
        self._ask_at = self._strikes_at = self._poll_at = self._priced_at = 0
        self._index_at = {}                                # index -> when its candles were asked for last
        self._filling, self._fill_at = False, 0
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
        if not WINDOW[0] <= at <= WINDOW[1]:
            return
        if self.day != d:
            self._reset_day(d)
            self.ds = day_start(now_i)
            self.first_m = self._m(now_i)
        self._mode = self.gm.mode()
        if not self.ready:
            self._try("BOOT", self._try_boot, now_i)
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

    def _held(self, now_i: int) -> None:
        pos, live = self.gm.pos, self.live
        if pos is None:
            if live is not None and live.hold is not None:           # closed outside the engine (KILL, the panel, the 15:23 job)
                live.sold(self.gm.last_net, self._m(now_i))
            return
        m, at = self._m(now_i), minute_of_day(now_i)
        why = getattr(pos, "leaving", None) or due(pos.leg, pos.carried, m, self.rules)
        if why is None and at >= BACKSTOP_MIN and pos.leg != "evening":
            why = "EOD"
            self.gm.alert_once(f"backstop{pos.symbol}", "EOD_BACKSTOP", f"{pos.symbol} still open at {at // 60:02d}:{at % 60:02d} — "
                               f"sold now; its own sale at {hm(self.rules[pos.leg]['out'])} did not run", "critical")
        pos.leaving = why                                            # once it has to go it goes, whatever the price does meanwhile
        every = EVENING_POLL_S if pos.leg == "evening" and why is None else EXIT_POLL_S
        if now_i - self._poll_at < every or (why is None and pos.carried) or m < 0:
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
                self.gm.alert_once(f"noprice{pos.symbol}{why}", "BROKER_UNREADABLE", f"{pos.symbol}: its sale ({EXIT_WORDS.get(why, why)}) "
                                   "waits for a price: Kite gives none. Tried again every 2 seconds.", "error")
            return
        pos.waits = None
        self._sell(why, px, last)

    def _sell(self, why: str, px: Optional[float], last: Optional[float] = None) -> Optional[float]:
        got = self.gm.close_trade(reason=why, ltp=px)
        if got is not None:
            if px and last is not None and px != last:
                self._bump("sold_at_bid")
                write_audit_log(f"[SNX][EXIT] ₹{px} is the best bid: the option had not traded for over a minute")
            if self.live is not None:
                self.live.sold(self.gm.last_net, self._m(int(self.clock())))
        return got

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
            return self._blind(at, "WARMUP", f"no warm-up of {' and '.join(gone)}", "NO_WARMUP")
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
        self.expiry, self.next_day = listed["S"][0], self._next_session(self.day)
        ok = self.next_day is not None and self.expiry >= self.next_day
        self.live = LiveDay(self.cfg, prior, evening_day=(ok, "" if ok else "the contract ends before the next session"))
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
            f"evening={self.cfg['evening_on']} morning={self.cfg['morning_on']} break={self.cfg['break_on']}; warm-up "
            f"{len(prior['S'])} sessions to {self.sessions[-1]}{', without ' + ' and '.join(gone) if gone else ''}; "
            + "; ".join(f"{SAY[ix]} {c.expiry} ({len(c.listed)} contracts)" for ix, c in self.chains.items())
            + f"; next session {self.next_day}, {self.left} left to the expiry; gauge history "
            + ", ".join(f"{SAY[ix]} {len(self.past[ix])}" for ix in INDEXES)
            + (f"; first minute decided {hm(self.next_m)}" if 0 <= self.next_m < NB else "") + (", 1 open" if self.gm.pos else ""))
        lv, ur = self.live.lv, self.live.ur
        write_audit_log(f"[SNX][BOOT] Sensex yesterday {lv['c']:,.2f}, R1 {lv['r1']:,.2f}, S1 {lv['s1']:,.2f}; usual day range "
                        + ", ".join(f"{SAY[ix]} {ur[ix]:,.1f}" for ix in INDEXES if ur.get(ix)))

    def _adopt_open(self) -> bool:
        """First thing of a day: an open row of today, or the evening option of an earlier session, is taken up (its sale works
        from now on, whatever else fails). A real position of an earlier session is always taken up and sold; a paper one
        that is no evening trade is STALE. -> could the rows be read?"""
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
                elif same or live or r.get("trade_class") == "evening":
                    self.gm.resume_row(r, carried=not same)
                else:
                    self.gm.mark_stale(r, "a day trade, the app was closed through its sale")
            return True
        except Exception as e:
            self.gm.alert_once("rows", "RESUME_FAIL", f"open rows could not be read: {e!r} — tried again every minute, nothing is bought until then", "error")
            return False

    def _gone_contract(self) -> None:
        """A carried option whose contract is not listed any more has expired while the app was closed."""
        p = self.gm.pos
        if p is None or not p.carried or p.symbol in {v["sym"] for v in self.chains["S"].listed.values()}:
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
        for r in rows:
            if r.get("exit_price") is None or str(r.get("exit_reason") or "") == "STALE":
                continue
            if self.gm.net_of(r["entry_price"], r["exit_price"], int(r["qty"]), r["symbol"]) < 0:
                leg = str(r.get("trade_class") or "morning")
                live.losing[leg] = live.losing.get(leg, 0) + 1
        if last is not None:
            live.sold_m = self._m(last)
        self.gm.day_stats["entries"] = len(rows)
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
        self._hist_day = d
        st = self.store()
        if st is None or self._hist_busy:
            return
        self._hist_busy = True

        def job():
            t0 = time.monotonic()
            try:
                r = self._history_fn(st, d - timedelta(days=1)) or {}
                self.hist_note = r.get("why")
                miss = {SAY[ix]: len(v) for ix, v in (r.get("missing") or {}).items() if v}
                write_audit_log(f"[SNX][HISTORY] {r.get('sessions', 0)} sessions looked at, last {r.get('last')}; {r.get('built', 0)} days "
                                f"worked out, {r.get('kept', 0)} known; missing {miss or 'none'}; {r.get('why') or 'complete'}; "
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
            return
        if late < ASK_AFTER_S or now_i - self._ask_at < ASK_EVERY_S or now_i <= self._priced_at:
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
        took = time.monotonic() - t0
        words = [self._take(ix, m, asked[ix], q) for ix in asked]
        if not any(w for w in words):
            return
        self.asked = m
        self.answers += 1
        if self.answers <= 5 or self.answers % 60 == 0 or not all(words):
            write_audit_log(f"[SNX][CHAIN] {hm(m)}: {len(names)} names in {took:.2f} s, {late} s after the minute; "
                            + "; ".join(w or f"{SAY[ix]} NOTHING" for ix, w in zip(asked, words)))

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
        reading = self._mode != "OFF" and any(c.K for c in self.chains.values())
        if reading and m >= ASK_FROM_M and self.asked < m and late <= ASK_UNTIL_S:
            return False                                             # its answer may still come
        flat = self.gm.cfg() or {}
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
                        self.live._see(m, "Evening trade: not bought, the open trade could not be sold in time")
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
        if m < GAUGE_SAY_M or m > mm(self.cfg["break_until"]) or np.isfinite(x) or self.gauge_at is not None:
            return
        why = self.gauge_note()
        if why and not self._filling and not self._hist_busy and "being read" not in why:
            self.gm.alert_once("gauge", "SNX_GAUGE_OFF", f"Range break is off today: {why}. The morning and the evening trade go on. "
                               "It comes back by itself when that changes.", "warning")

    # ── a buy ──
    def _pick(self, a: dict, m: int) -> Optional[Tuple[float, int]]:
        """sphinx_core.pick_strike on the signal minute. -> (strike, steps out of the money) or None."""
        c, side, cap = self.chains["S"], a["side"], float(a["cap"])
        with self.lock:
            fast = bool(c.K) and m >= 1 and bool(c.snap[m]) and bool(c.snap[m - 1])
            if fast:
                k = core.pick_strike(a["spot"], side, cap, lambda K: c.quote(K, side, m), self.cfg)
        if fast:
            return self._picked(a, k, 0)
        # no answer for that minute (before 09:21, or a missed one): what they cost now, then the minute's candles, a few
        near = core.nearest(a["spot"], core.STEP["S"])
        meta = {K: v for (K, s), v in c.listed.items() if s == side and abs(K - near) <= 10 * core.STEP["S"] + 1}
        names, now_q, asked = [f"BFO:{v['sym']}" for v in meta.values()], {}, [0]
        for k in range(3):
            try:
                now_q = self.feed.quotes(names)
                break
            except Exception as e:
                write_audit_log(f"[SNX][PICK] {e!r}")
                self.sleep(1.0)

        def quote(K):
            v = meta.get(K)
            if v is None:
                return None
            r = now_q.get(f"BFO:{v['sym']}") or {}
            px = float(r.get("last_price") or 0)
            if r and (px > cap * CEIL_SLACK or int(r.get("volume") or 0) < float(self.cfg["min_units"])):
                return px, 0                                         # too dear, or not that many units the whole day
            if asked[0] >= PICK_FETCHES:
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
            return None
        return self._picked(a, core.pick_strike(a["spot"], side, cap, quote, self.cfg), asked[0])

    def _picked(self, a, k, asked: int):
        self.picks = (self.picks + [{"at": hm(a["sig"]), "leg": a["leg"], "strike": k[0] if k else None, "asked": asked}])[-6:]
        return k

    def _buy(self, a: dict, m: int) -> bool:
        k, say = self._pick(a, m), f"{SAY_LEG[a['leg']]}, {SAY_SIDE[a['side']]}"
        if k is None:
            self._bump("no_option")
            self.live._see(m, f"{say}: no option up to ₹{a['cap']:,.0f} traded {self.cfg['min_units']} units in that minute — not bought")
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
                                lot=v["lot"], note=note)
        if px is None:
            self.live._see(m, f"{say}: the buy did not go through")
            return False
        self.live.bought(a["leg"], a["side"], m, px, self._m(int(self.clock())))
        for sg in self.live.signals:
            if sg["m"] == m and sg["leg"] == a["leg"] and sg["side"] == a["side"]:
                sg["done"] = True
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
            return "HOLDING_OVERNIGHT" if p.leg == "evening" else "IN_POSITION"
        if not self.ready:
            return "BOOTING"
        return "DONE" if self.next_m > mm(self.cfg["evening_read"]) else "WAITING"
