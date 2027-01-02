# backend/app/engine/emc/ember_engine.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: the live day loop (PAPER and LIVE).
#
# Shape: Sphinx's (snx_v1/sphinx_engine.py; the parts that are the same are inherited): its own daemon thread, REST only, one tick() a second.
#   08:00    the option history of the last 35 sessions of both indexes: from this computer's own candles, what is missing from the licence
#            server, asked again every 10 minutes until 09:14 (until 13:00 while too little of it is there to trade);
#   09:05    settings, the sessions of both indexes before today, the contract lists. Which index today is: Sensex on the day its weekly
#            contract ends (and NIFTY's does not), else NIFTY. A change in Settings counts until 09:15; then the day is fixed and written down
#            (the mode, the lots and DTE x lots count at every buy).
# In the order of one tick:
#   1. the minute's one quote call, 2 seconds after the minute (4, 6 … when it fails; Sphinx asks at 1, 3, 5 …): both indexes, both option chains and
#      the option that is held. An answer more than 15 s late is no good: the minute is missed;
#   2. what is held: its own price every 2 seconds (stop, target), and the last sale of its way in (15:01, a trap after 90 minutes). Needs no reading;
#   3. candles for the minutes nobody asked (a start in the middle of the day), one contract a second in a thread of its own;
#   4. every COMPLETED minute, in order, once: EmberDay (ember_live.py: the functions the backtest uses) says what to sell and what to buy. A buy
#      takes the option by the prices and units of the signal minute, and pays the price of the moment;
#   5. after 15:30 the lines of both chains are kept for the days to come (ember_lines.py), also of the index that was not traded.
# Fail-closed rules (each alerts): empty settings, no sessions or contracts of today's index, lines of fewer than 9 of the last 14 sessions -> no buys (an
# open trade is still sold); a signal more than 60 s old is not bought; Sensex that cannot be read before 09:15 -> NIFTY that day; Sensex whose prices stop
# later -> no new trade that day. A minute without prices has no reading, and neither has one with more than two of the 45 minutes before it missing:
# Pause and Trend wait then.
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np

from app.event_bus.audit_logger import write_audit_log
from app.services.still_working import beat
from app.engine.emc import ember_core as core
from app.engine.emc import ember_lines as EL
from app.engine.emc.ember_core import INDEXES, NB, OPEN_MIN, SIDES, STEP, hm, mm
from app.engine.emc.ember_live import ENOUGH, OF_LAST, EmberDay, chain_lines, way, whole
from app.engine.emc.ember_manager import EXIT_WORDS, INDEX_LOT, LATE_OUT_M
from app.engine.snx_v1.sphinx_engine import (ASK_UNTIL_S, BOOT_RETRY_S, CEIL_SLACK, EXIT_POLL_S, FILL_AFTER_S, FILL_EVERY_S, FILL_ROWS_S,
                                             FILL_TRIES, HISTORY_FROM, KEEP_MINUTES, LATE_S, MORE_EVERY_S, PICK_FETCHES, PICK_PAUSE_S,
                                             QUIET_M, REFILL_MISSED, SPOT_WAIT_S, WINDOW, SphinxEngine)
from app.engine.snx_v1.sphinx_feed import KEY, SAY, TOKEN, SphinxFeed, day_start, in_words, minute_of_day, naive_ist
from app.engine.snx_v1.sphinx_live import Chain
from app.utils.fo_exchange import fo_exchange, quote_key

HISTORY_DAYS = 35                  # sessions of each index worked out in the morning (a reading looks back 30)
MORE_UNTIL = 9 * 60 + 14           # it is work for this computer, and the morning put is looked at from 09:19 on: not asked for again after that, unless Ember waits for it
SETTLE_S = 4                       # the minute's index candle is read a second after Sphinx and Beacon read theirs
ASK_AFTER_S, ASK_EVERY_S = 2, 2
STRIKES_AFTER_S, STRIKES_EVERY_S = 20, 5       # 09:15:20: the index price the strikes are chosen around
UNITS_FROM_OPEN = 3                # a first answer in the first three minutes: the units of the day are those of these minutes
FIX_AT, OPEN_AT = 9 * 60 + 14, 9 * 60 + 15
SAY_AT, GIVE_UP_AT = 9 * 60 + 20, 15 * 60
WITHOUT_TRIES = 3                  # started later than 09:14: so many tries with one index missing
READ_TRIES = 10                    # the same while only its days before are missing and are being worked out right now (the very first start)
LOOK_S = 60                        # nobody looked for so long: the computer slept
BUY_TRIES = 3                      # a signal can stand for many minutes: so many buys of it may fail, then it is left alone


def _app_history(store, upto: date) -> dict:
    """What this machine's own candles give, then the days it lacks from the licence server (or, on the Mac that has them, the days for the others)."""
    from app.utils.app_paths import APP_HOME
    r = EL.ensure_history(store, APP_HOME / "backtest" / "backtest.db", upto, sessions=HISTORY_DAYS)
    try:
        from app.engine.emc import ember_share as SH
    except ImportError:
        return r
    r.update(SH.after_history(store, upto))
    f = r.get("fetched")
    r["again"] = bool(f and (f["why"] or SH.short(store, upto)))
    return r


class EmberFeed(SphinxFeed):
    """Sphinx's, for two indexes: the exchange of an option is read from its symbol. said = the answer of the minute's one quote call while the tick
    that asked for it runs: the option that is held is in it and needs no call of its own."""

    said: dict = {}

    def quotes(self, keys: List[str]) -> dict:
        return {k: self.said[k] for k in keys} if self.said and all(k in self.said for k in keys) else super().quotes(keys)

    def ltp(self, sym: str, exch: str = "") -> Optional[float]:
        return super().ltp(sym, exch or fo_exchange(sym))

    def sale_quote(self, sym: str, now: int, exch: str = "") -> Tuple[Optional[float], Optional[float]]:
        return super().sale_quote(sym, now, exch or fo_exchange(sym))


class EmberEngine(SphinxEngine):
    def __init__(self, manager, broker_manager=None, *, feed: Optional[EmberFeed] = None, history_fn=None, **kw):
        super().__init__(manager, feed=feed or EmberFeed(lambda: broker_manager.get_data_kite()), history_fn=history_fn or _app_history, **kw)

    def _reset_day(self, day: Optional[date]) -> None:
        super()._reset_day(day)
        self.cfg, self.saved = dict(core.FLAT_DEFAULTS), {}
        self.live: Optional[EmberDay] = None
        self.past: Dict[str, list] = {ix: [] for ix in INDEXES}      # what the last 30 sessions said
        self.days: Dict[str, List[date]] = {ix: [] for ix in INDEXES}      # the sessions before today
        self.ix: Optional[str] = None                      # the index traded today
        self.why: Optional[str] = None                     # why it is that one, when that is worth a word
        self.left: Optional[int] = None                    # sessions left to the end of its contract
        self.size: Optional[dict] = None                   # the lots of the next buy, units a lot, and what made them (dte_lots)
        self._note_since, self._note_lost = None, False    # ── ONE_READ_MORE_20270102 ── since when today's note cannot be read; the day was set up without it
        self.fixed = False                                 # written down: today's index does not change any more
        self.read_m: Optional[int] = None                  # the last minute that was read
        self._units: Dict[str, dict] = {}                  # the units of the day of every option in the last answer
        self._none: Tuple[int, int, int] = (-1, 0, 0)      # the minute whose index candle does not come, since when it is asked for, and when it was asked for last
        self._got: Tuple[int, dict] = (-1, {})             # the minute the option chains are asked for, and what came of each index so far
        self.gm.left = None

    # ── small helpers ──
    def _try(self, what: str, fn, *a):
        """One part of the tick: a fault in it is logged (once a minute) and never stops the parts after it."""
        try:
            return fn(*a)
        except Exception as e:
            self._bump("faults")
            k = (what, self.now_i // 60)
            if self.__dict__.get("_fault") != k:
                self._fault = k
                write_audit_log(f"[EMC][{what}][ERR] {e!r}")
            return None

    @property
    def last_m(self) -> int:
        """The last minute that can give a signal (13:00)."""
        return mm(self.cfg["last_signal"])

    def _out_by(self, pos) -> int:
        """The minute by which the open option is sold whatever the readings say."""
        return LATE_OUT_M if pos.carried else core.out_by(pos.leg, self._m(pos.entry_ts), self.cfg)

    # ── thread ──
    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="emc_v1_engine", daemon=True)
        self._thread.start()

    def _loop(self):
        write_audit_log("[EMC][ENGINE] loop up")
        while self._running:
            try:
                self._saw = None
                self.tick(self.clock())
                beat("EMC_V1", self._saw)
            except Exception as e:
                write_audit_log(f"[EMC][ENGINE][ERR] {e!r}")
            self.sleep(1.0)
        write_audit_log("[EMC][ENGINE] loop down")

    # ── one step ──
    def tick(self, now: float) -> None:
        now_i = int(now)
        self.now_i = self.last_poll_ts = now_i
        d, at = naive_ist(now_i).date(), minute_of_day(now_i)
        if not self._is_trading_day(d):
            return
        until = OPEN_MIN + self.last_m if self.day == d and str(self.refused or "").startswith("EMC_NO_HISTORY") else MORE_UNTIL
        if (self._hist_day != d and HISTORY_FROM <= at < 15 * 60 + 30) or (self._hist_again and now_i >= self._hist_again and not self._hist_busy and at < until):
            self._try("HISTORY", self._history_start, d)
        if not WINDOW[0] <= at <= WINDOW[1]:
            return
        if self.day != d:
            self._reset_day(d)
            self.ds = day_start(now_i)
            self.first_m = self._m(now_i)
        self._mode = self.gm.mode()
        self.feed.said = {}
        try:
            if self.ready and not self.fixed:
                self._try("BOOT", self._fix, at)
            if not self.ready:
                self._try("BOOT", self._try_boot, now_i)
            self._try("LATE_BUY", self._follow, now_i)
            if self.ready and (self._mode != "OFF" or self.gm.pos is not None):
                self._try("ASK", self._ask, now_i)
            self._try("HELD", self._held, now_i)
            if not self.ready:
                return
            if self._mode != "OFF":
                self._try("FILL", self._fill, now_i)
            self._try("DECIDE", self._decide, now_i)
            self._try("KEEP", self._keep_lines, now_i)
        finally:
            self.feed.said = {}

    # ── what is held ──
    def _follow(self, now_i: int) -> None:
        """A real buy nobody could settle: what it bought meanwhile is the open trade, or joins it."""
        if not self._adopted:                              # (the rows of the trade book are taken up first)
            return
        b = self.gm.late
        did, p, live = self.gm.follow(), self.gm.pos, self.live
        if not did or live is None:
            return
        m, say = max(0, min(NB - 1, self._m(now_i))), way(b["leg"], SIDES.index(b["side"]))
        if p is None or did == "nothing":
            live.see(m, f"{say}: its order is over, nothing was bought")
            return
        self._took(p)
        live.see(m, f"{say}: its order filled late, {p.qty} units " + ("are sold at once" if p.leaving else "now"))

    def _took(self, p) -> None:
        """The open option of the trade book is the one of the day's rules."""
        self.live.bought(p.leg if p.leg in core.PARTS else "trend", SIDES.index(p.side), self._m(p.sig_ts), p.entry_px, self._m(p.entry_ts), carried=p.carried)

    def _held(self, now_i: int) -> None:
        pos, live = self.gm.pos, self.live
        if pos is None:
            if live is not None and (live.hold is not None or self.gm.closed != self._closed):      # closed outside the engine (KILL, the panel, the 15:17 job)
                self._sold(self._m(now_i))
            return
        m, at, why = self._m(now_i), minute_of_day(now_i), pos.leaving
        if m < 0 or (pos.carried and m < LATE_OUT_M and why not in ("KILL", "MANUAL")):      # one that could not be sold in its own session: at 09:16
            return
        out = self._out_by(pos)
        if why is None and m >= out:
            why = "TIME" if pos.leg == "trap" and not pos.carried and out - 1 - self._m(pos.entry_ts) >= core.TRAP_HOLD else "EOD"
            if not pos.carried and self.first_m is not None and self.first_m > out:
                self.gm.alert_once(f"late{pos.symbol}", "LATE_EXIT", f"{pos.symbol}: its {hm(out)} sale came while the app was closed — sold now", "warning")
        if why:
            pos.leaving = why                              # once it has to go it goes, whatever the price does meanwhile
        if 0 <= now_i - self._poll_at < EXIT_POLL_S and quote_key(pos.symbol) not in self.feed.said:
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
        if not px:
            self._bump("no_sale_price")
            pos.waits = getattr(pos, "waits", None) or now_i
            if now_i - pos.waits >= 30:
                self.gm.alert_once(f"noprice{pos.symbol}{pos.sig_ts}{why}", "BROKER_UNREADABLE", f"{pos.symbol}: its sale ({EXIT_WORDS.get(why, why)}) "
                                   "waits for a price: Kite gives none. Tried again every 2 seconds.", "error")
            if pos.mode != "LIVE" or now_i - pos.waits < 30:         # (after that a real order finds a price of its own)
                self._unsold(pos, at)
                return
        else:
            pos.waits = None
        if self._sell(why, px, last) is None:
            self._unsold(pos, at)

    def _unsold(self, pos, at: int) -> None:
        """Sphinx's, for two indexes: an option of an earlier day can be the other index's, so the text speaks of the end of its own contract."""
        n, c = pos.qty - pos.sold_units - int((pos.sale or {}).get("done") or 0), self.chains.get("S" if fo_exchange(pos.symbol) == "BFO" else "N")
        if at >= WINDOW[1] and pos.mode == "LIVE" and self.gm.pos is pos and n > 0:
            self.gm.alert_once(f"unsold{pos.symbol}{pos.sig_ts}", "SNX_UNSOLD", f"{pos.symbol}: {n} units could not be sold before trading ended. " + (
                "It expires today: the exchange settles it at its closing price." if c is not None and c.expiry == self.day else
                "The app sends no more orders today and sells them on the next trading day, right after the market opens. Look at Positions in Kite."), "critical")

    def _sell(self, why: str, px: Optional[float], last: Optional[float] = None) -> Optional[float]:
        got = self.gm.close_trade(reason=why, ltp=px, again=True)
        if got is not None:
            if px and last is not None and px != last:
                self._bump("sold_at_bid")
                write_audit_log(f"[EMC][EXIT] ₹{px} is the best bid: the option had not traded for over a minute")
            if self.live is not None:
                self._sold(self._m(int(self.clock())))
        return got

    def _sold(self, m: int) -> None:
        """The open trade is gone. The parts of one buy count as one trade among the day's losing ones: they are read from the trade book again."""
        live, unseen = self.live, self.live.hold is None   # (its late buy came and was sold in one go: the engine never saw it)
        self._closed = self.gm.closed
        live.sold(self.gm.last_net, m)
        if self.gm.parts or unseen:
            try:
                live.restore(self._trades(self.gm.today_rows(self.ds)), m)
            except Exception as e:
                write_audit_log(f"[EMC][EXIT] the day's trades could not be counted again: {e!r}")

    def _trades(self, rows: list) -> List[tuple]:
        """Today's finished trades out of the trade book, oldest first: (way in, side, what it made after charges, the minute it was sold in). Rows of the same contract
        and signal are one trade; one that is closed as STALE has made nothing."""
        by: Dict[tuple, list] = {}
        for r in rows:
            by.setdefault((r["symbol"], r.get("candle_ts")), []).append(r)
        out = []
        for rs in by.values():
            if any(r.get("exit_price") is None for r in rs):
                continue                                   # (still open: _took)
            leg = str(rs[0].get("trade_class") or "")
            net = sum(self.gm.net_of(r["entry_price"], r["exit_price"], int(r["qty"]), r["symbol"]) for r in rs if str(r.get("exit_reason") or "") != "STALE")
            out.append((leg if leg in core.PARTS else "trend", SIDES.index(rs[0]["side"]), net, max(self._m(r.get("exit_time") or r["candle_ts"]) for r in rs)))
        return out

    # ── boot: settings, which index, contracts, restart ──
    def _settings(self) -> Tuple[dict, bool]:
        """-> (what Settings can change, could they NOT be read? Then these are the built-in ones)."""
        flat, unread = self.gm.read()
        return {k: flat[k] for k in core.LIVE_KEYS if k in flat}, unread

    def _blind(self, at: int, code: str, msg: str, refuse_code: str) -> None:
        """Something the day needs is not there yet: say it at 09:20, give the day up at 15:00."""
        write_audit_log(f"[EMC][BOOT] {msg} — tried again every {BOOT_RETRY_S} s")
        if at >= SAY_AT and not self.boot_alerted:
            self.boot_alerted = True
            self.gm._alert(code, f"{msg}: Ember buys nothing until it is there", "error")
        if at >= GIVE_UP_AT:
            self._refuse(refuse_code, f"{msg} by 15:00 — not trading today", "error")

    def _try_boot(self, now_i: int) -> None:
        if self.refused or (self.boot_tries and now_i - self.boot_at < BOOT_RETRY_S):
            return
        self.boot_tries += 1
        self.boot_at = now_i
        if not self._adopted:
            self._adopted = self._adopt_open()
            if not self._adopted:
                return                                     # tried again in a minute; nothing is bought until they can be read
        self.saved, unread = self._settings()
        if unread and self.gm.day_waits(now_i):            # ── ONE_READ_20270101 ── (the day is set up once, with the user's settings: a second time after 09:15 would mix its option prices up)
            self.boot_at = now_i - BOOT_RETRY_S + 5
            return
        note = self._day_note()
        if note is None:                                   # ── ONE_READ_MORE_20270102 ── (DEF-473)
            self._note_since = self._note_since or now_i
            nothing = self.gm.late is None and (self.gm.pos is None or self.gm.pos.carried)      # (to be sold today: as day_waits())
            if nothing or now_i - self._note_since < 10:
                self.boot_at = now_i - BOOT_RETRY_S + 5
                return nothing and self._blind(minute_of_day(now_i), "MODE_DEGRADED", "the app cannot read what it wrote down about today", "CFG_REFUSED")
        self._note_lost = note is None                     # (a trade of today is open: the day's rules have to sell it)
        if not self.saved:
            return self._refuse("CFG_MISSING", "strategy settings empty — the loader path is broken?", "critical")
        self.cfg = dict(core.FLAT_DEFAULTS, **self.saved)
        for ix in INDEXES:
            if ix in self._prior:
                continue
            try:
                raw = self.feed.index_sessions(ix, self.day)
            except Exception as e:
                write_audit_log(f"[EMC][BOOT] {SAY[ix]}: the sessions before today failed: {e!r}")
                continue
            days = {d: core.index_day(r) for d, r in raw.items() if len(r) >= core.MIN_CANDLES}
            if len(days) >= core.RANGE_DAYS:
                self._prior[ix] = days
            else:
                write_audit_log(f"[EMC][BOOT] {SAY[ix]}: {len(days)} of {core.RANGE_DAYS} sessions before today")
            self.sleep(0.4)                                # Kite: three candle calls a second for the whole app
        try:
            listed = {ix: v for ix, v in self.feed.chains(self.day).items() if ix in INDEXES}
        except Exception as e:
            listed = {}
            write_audit_log(f"[EMC][BOOT] instrument list failed: {e!r}")
        self._load_history()
        self._choose(now_i, listed, note or {})
        if (unread or self._note_lost) and self.ready and not str(self.refused or "").startswith("DAY_REFUSED"):      # ── ONE_READ_20270101 ── (a day that is given up stays that, also after the next start)
            self._refuse("CFG_REFUSED", f"its {'settings' if unread else 'notes of today'} could not be read when the app started. The open trade is sold by its rules, nothing new is bought. Start the app again to change that", "critical")

    def _lacks(self, ix: str, listed: dict) -> Optional[str]:
        """Why this index cannot be traded, in words; None = it can."""
        return ("the broker does not give its sessions of the last weeks" if ix not in self._prior else
                "its options are not in the broker's list of contracts" if ix not in listed else None)

    def _short(self, ix: str) -> Optional[str]:
        n = sum(p is not None for p in self.past[ix][-OF_LAST:])
        return None if n >= ENOUGH else (f"the option prices of only {n} of its last {OF_LAST} sessions are stored on this computer, Ember needs {ENOUGH}"
                                         + (" (they are being read)" if self._hist_busy else ""))

    def _choose(self, now_i: int, listed: dict, note: dict) -> None:
        """Which index is it today? Whatever is missing is waited for until 09:14; what was fixed today before a restart stays."""
        at, p = minute_of_day(now_i), self.gm.pos
        if not note and p is not None and not p.carried:             # (an update in the middle of the day: the version before kept no note)
            ix = "S" if fo_exchange(p.symbol) == "BFO" else "N"
            note = {"index": ix, "why": f"an option of {SAY[ix]} that was bought today is open"}
        ends = {ix: listed[ix][0] if ix in listed else self._stored_end(ix) for ix in INDEXES}
        left = {ix: None if e is None else core.sessions_left(self.day, e, self.days[ix], self._is_trading_day) for ix, e in ends.items()}
        ix, self.why = note.get("index") or core.index_of(left["N"], left["S"], self.cfg), note.get("why")
        lacks = {i: self._lacks(i, listed) or (self._short(i) if i == ix else None) for i in INDEXES}
        can = [i for i in INDEXES if self._lacks(i, listed) is None]
        if not note and can and any(lacks.values()):
            self._without += 1
            if at < FIX_AT or self._without < (READ_TRIES if self._hist_busy and ix in can else WITHOUT_TRIES):
                write_audit_log("[EMC][BOOT] waits for " + "; ".join(f"{SAY[i]}: {w}" for i, w in lacks.items() if w))
                return
        if not note and ix == "S":
            self.why = "Sensex's weekly contract ends today"
            if lacks["S"] and "N" in can and not ("S" in can and self._short("N")):      # (only the days before are missing, and NIFTY's too: they come together)
                self.why, ix = f"{self.why}, but the app cannot read Sensex", "N"
                self.gm._alert("EMC_NIFTY_DAY", f"Sensex's weekly contract ends today, but the app cannot read Sensex: {lacks['S']}. Ember trades NIFTY today instead.", "warning")
        if ix not in can:
            return self._blind(at, "WARMUP" if ix not in self._prior else "NO_CHAIN", f"{SAY[ix]}: {lacks[ix]}", "NO_WARMUP" if ix not in self._prior else "NO_CHAIN")
        self._arm(now_i, listed, ix, left[ix], note.get("stopped"))

    def _arm(self, now_i: int, listed: dict, ix: str, left: int, stopped: Optional[str]) -> None:
        self.ix, self.left, self.expiry = ix, left, listed[ix][0]
        self.gm.left = left
        prior = [self._prior[ix][k] for k in sorted(self._prior[ix])]
        self.live = EmberDay(ix, self.cfg, prior, left)
        self.live.history(self.past[ix])
        self.chains = {i: Chain(i, *listed[i]) for i in INDEXES if i in listed}
        own = next(iter(listed[ix][1].values()))["lot"] or INDEX_LOT[ix]
        lot = int(self.cfg[f"lot_size_{ix.lower()}"] or 0) or own
        if lot % own:                                      # (Zerodha refuses every order of it)
            self.gm.alert_once("lot_size", "EMC_LOT_SIZE", f"Settings say {lot} units a lot for {SAY[ix]}, but a contract has {own}: lots of {own} are traded today", "warning")
            lot = own
        self.size = {"lots": None, "lot": lot, "tag": None}
        self._gone_contract(listed)
        self._restore()
        self.next_m = min(NB, max(0, self._m(now_i) - 1))            # the minute that closed last; the ones before are past
        self._read_index(ix, now_i)
        self._missed_exit(now_i)
        self.ready = True
        if stopped:
            self.refused = self.gm.day_stats["refused"] = stopped
        self._lots()
        self._say_history(minute_of_day(now_i))
        write_audit_log(
            f"[EMC][BOOT] armed: mode={self._mode}, {SAY[ix]} today ({self._ends()}, {self.expiry}{'; ' + self.why if self.why else ''}); {self.size['lots']} lots of {lot} ({self.size['tag']}); on: "
            f"{', '.join(self.live.parts) or 'nothing'}, Sensex on its expiry day {'on' if self.cfg['sensex_expiry_on'] else 'off'}; {len(prior)} sessions to {self.days[ix][-1]}, "
            f"usual day range {self.live.u:,.1f}; " + "; ".join(f"{SAY[i]} {c.expiry} ({len(c.listed)} contracts)" for i, c in self.chains.items()) + "; option history "
            + ", ".join(f"{SAY[i]} {self._stored(i)}" for i in INDEXES) + (f"; first minute decided {hm(self.next_m)}" if self.next_m < NB else "")
            + (", 1 open" if self.gm.pos else "") + (f"; REFUSED {self.refused}" if self.refused else ""))

    def _ends(self) -> str:
        return "its weekly contract ends today" if self.left == 0 else f"{self.left} session{'s' if self.left != 1 else ''} left to the end of its contract"

    def _lots(self) -> bool:
        """The lots of the next buy, as Settings have them now. DTE × lots of 0 = no trades on this day, as long as Settings say so. -> are there any?"""
        cfg, unread = self.gm.read()
        if unread and self.size["tag"] is not None:        # ── ONE_READ_20270101 ── (as they were: the built-in ones know no DTE × lots)
            return self.size["lots"] > 0
        (lots, tag), was = self.gm.lots_now(cfg), str(self.refused or "").split(":")[0]
        if (lots, tag) != (self.size["lots"], self.size["tag"]):
            if self.size["tag"] is not None:
                write_audit_log(f"[EMC][LOTS] Settings were changed: {lots} lots from the next trade on ({tag})")
            self.size = {**self.size, "lots": lots, "tag": tag}
        if not lots and was in ("", "EMC_NO_HISTORY"):
            self.refused = self.gm.day_stats["refused"] = f"DTE_SKIP: {SAY[self.ix]}, {self._ends()}: DTE × lots is 0 for this day in Settings, no trades today"
            self.gm.alert_once("skip", "DTE_SKIP", f"{SAY[self.ix]}, {self._ends()}: no trades today (DTE × lots in Settings is 0 for this day)", "info")
        elif lots and was == "DTE_SKIP":
            self.refused = self.gm.day_stats["refused"] = None
        return lots > 0

    def _stored(self, ix: str) -> int:
        """Of how many of the last 30 sessions is it known what the options said?"""
        return sum(p is not None for p in self.past[ix])

    def _stored_end(self, ix: str) -> Optional[date]:
        """No contract list of an index: the end of the contract its last stored session had, when that is not over."""
        st, days = self.store(), self.days[ix]
        x = st.get(ix, days[-1]) if st is not None and days else None
        e = date.fromisoformat(x["expiry"]) if x else None
        return e if e is not None and e >= self.day else None

    def _say_history(self, at: int) -> None:
        """Without what the last sessions said a reading means nothing: no trade until enough of them are there. They may still come."""
        why, was = self._short(self.ix), str(self.refused or "").startswith("EMC_NO_HISTORY")
        if why is None:
            if was:
                self.refused = self.gm.day_stats["refused"] = None
                write_audit_log("[EMC][HISTORY] enough sessions now: Ember trades")
            return
        if self.refused is None or was:
            self.refused = self.gm.day_stats["refused"] = f"EMC_NO_HISTORY: {SAY[self.ix]}: {why}"
            if not self._hist_busy and (at >= SAY_AT or not self._hist_again):
                self.gm.alert_once("history", "EMC_NO_HISTORY", f"No new trades: {SAY[self.ix]}: {why}. It starts by itself when they are there.", "error")

    # ── today's index on disk: a restart does not choose again ──
    def _day_note(self) -> Optional[dict]:
        """{} = there is none of today. ── ONE_READ_MORE_20270102 ── (DEF-473) None = there is one, and it cannot be read. WAS: that counted as none, so a day
        that had been given up traded again after a restart, and the index was chosen anew."""
        f = self.gm._note_file("day")
        try:
            d = json.loads(f.read_text())
            return d if d["day"] == self.day.isoformat() and d["index"] in INDEXES else {}
        except FileNotFoundError:
            return {}
        except Exception as e:
            write_audit_log(f"[EMC][NOTE] today's index could not be read: {e!r}")
            try:
                return {} if f.stat().st_mtime < self.ds else None      # (one of an earlier day says nothing about today)
            except OSError:
                return None

    def _keep_day(self) -> None:
        self.fixed = True
        try:
            f = self.gm._note_file("day")
            f.parent.mkdir(parents=True, exist_ok=True)
            stopped = self.refused if str(self.refused or "").startswith("DAY_REFUSED") else None
            if self._note_lost and not stopped:            # ── ONE_READ_MORE_20270102 ── (what stands there may say that the day is given up)
                return
            tmp = f.with_suffix(".tmp")                    # (never half a note)
            tmp.write_text(json.dumps({"day": self.day.isoformat(), "index": self.ix, "why": self.why, "stopped": stopped}))
            os.replace(tmp, f)
        except Exception as e:
            write_audit_log(f"[EMC][NOTE] today's index could not be written down: {e!r}")

    def _fix(self, at: int) -> None:
        """Settings count as they stand at 09:15; from then on the day is fixed."""
        if at >= OPEN_AT:
            return self._keep_day()
        new, unread = self._settings()
        if new and new != self.saved and not unread:       # ── ONE_READ_20270101 ──
            write_audit_log("[EMC][BOOT] Settings were changed before 09:15: the day is set up again")
            self.ready, self.refused, self.boot_at = False, None, 0
            self.gm.day_stats["refused"] = None

    # ── restart ──
    def _adopt_open(self) -> bool:
        """First thing of a day: an open row of today, or a real one of an earlier session, is taken up (its sale works from now on, whatever else
        fails); a paper one of an earlier session is STALE. -> could the rows be read?"""
        p = self.gm.pos
        if p is not None and day_start(int(p.sig_ts or 0)) != self.ds:
            p.carried = True                               # held since an earlier session in this same run
        try:
            for r in self.gm.open_rows_any_day():
                same = day_start(int(r.get("candle_ts") or 0)) == self.ds
                if self.gm.pos is not None and self.gm.pos.row_id == r.get("paper_trade_id"):
                    continue
                if self.gm.pos is not None:
                    self.gm.mark_stale(r, "a second open row (one trade at a time)")
                elif same or str(r.get("trade_mode") or "").upper() == "LIVE":
                    self.gm.resume_row(r, carried=not same)
                else:
                    self.gm.mark_stale(r, "a day trade, the app was closed through its sale")
            if self.gm.pos is None:
                self.gm._keep_sale(None)                   # (a note of a sale that is over)
            return True
        except Exception as e:
            self.gm.alert_once("rows", "RESUME_FAIL", f"open rows could not be read: {e!r} — tried again every minute, nothing is bought until then", "error")
            if self.boot_tries > 1 and (self.gm.mode() == "LIVE" or self.gm.live_left()):      # a minute later: a real trade may hang on it
                self.gm.alert_once("rows2", "RESUME_FAIL", "Ember: the app cannot read its trade book, so it does not know whether a trade is open. Look at Positions in Kite: "
                                   "an option of Ember that is open there is not watched now. Tried again every minute.", "critical", raw=repr(e))
            return False

    def _gone_contract(self, listed: dict) -> None:
        """A paper option of an earlier session whose contract is not listed any more has expired while the app was closed. ── ORDER_FAULTS_20270101 ── (DEF-435) A real one stays
        until its sale: that asks Zerodha (its stop order may have sold it before), and books what the exchange paid for it (_settled)."""
        p = self.gm.pos
        ix = "S" if p is not None and fo_exchange(p.symbol) == "BFO" else "N"
        if p is None or not p.carried or ix not in listed or p.symbol in {v["sym"] for v in listed[ix][1].values()}:
            return
        p.gone = True
        if p.mode == "LIVE":
            return
        self.gm.mark_stale({"paper_trade_id": p.row_id, "symbol": p.symbol, "trade_class": p.leg, "entry_price": p.entry_px, "trade_mode": p.mode},
                           "its contract has expired while the app was closed")
        self.gm.pos = None

    def _restore(self) -> None:
        """Restart in the day: today's trades out of the trade book (PAPER and LIVE), when it sold last, and the open one, into the day's rules."""
        try:
            rows, last = self.gm.today_rows(self.ds), self.gm.last_sale(self.ds)
        except Exception as e:
            self.gm._alert("RESUME_FAIL", f"{e!r} — the day's losing-trade count starts at 0", "error")
            rows, last = [], None
        self._closed = self.gm.closed
        self.live.restore(self._trades(rows), -1 if last is None else self._m(last))
        self.gm.day_stats["entries"] = n = len({(r["symbol"], r.get("candle_ts")) for r in rows})
        self.gm.parts = self.gm.parts or len(rows) > n     # a buy of before the restart came in parts
        if self.gm.pos is not None:
            self._took(self.gm.pos)
        if rows or self.gm.pos:
            write_audit_log(f"[EMC][RESUME] today: {n} trades, losing {self.live.book.losing}{', 1 open' if self.gm.pos else ''}")

    def _missed_exit(self, now_i: int) -> None:
        """An option bought today that went through its stop or target, or that the index or the averages said to sell, while the app was closed is sold now."""
        p, live = self.gm.pos, self.live
        if p is None or p.carried or p.leaving or self.first_m is None or self.first_m <= self._m(p.entry_ts):
            return
        rows, b, last = {}, self._m(p.entry_ts), min(NB, self._m(now_i)) - 1
        try:
            rows = self.feed.today(p.token, self.ds, now_i)
        except Exception as e:
            write_audit_log(f"[EMC][BOOT] {p.symbol} candles failed: {e!r} — its stop works from now on")
        live.read(last, None, None)                        # (without the option prices of those minutes: the index and the averages only)
        there = max(live.rows[self.ix], default=-1)
        for m in range(b, last + 1):
            r = rows.get(m) if m > b else None
            why = ("SL" if r and r[4] and p.sl is not None and r[2] <= p.sl else "TP" if r and r[4] and p.tp is not None and r[1] >= p.tp else
                   live.leaves(m) if m <= there else None)
            if why:
                self.gm._alert("LATE_EXIT", f"{p.symbol}: its time to be sold ({EXIT_WORDS[why]}) was {hm(m)}, while the app was closed — sold now", "warning")
                p.leaving = why
                return

    # ── the sessions before today: what the readings are measured against ──
    def store(self):
        if self._store is None and not self._store_tried:
            self._store_tried = True
            try:
                self._store = EL.LinesStore()
            except Exception as e:
                self.hist_note = "the file with the option history cannot be opened"
                write_audit_log(f"[EMC][HISTORY] {e!r}")
        return self._store

    def _history_start(self, d: date) -> None:
        self._hist_day, self._hist_again = d, None
        st = self.store()
        if st is None or self._hist_busy:
            return
        self._hist_busy = True

        def job():
            t0 = time.monotonic()
            by = lambda x: ", ".join(f"{SAY[ix]} {v if isinstance(v, (int, str)) else len(v)}" for ix, v in (x or {}).items() if v) or "none"
            try:
                r = self._history_fn(st, d - timedelta(days=1)) or {}
                self.hist_note = r.get("why")
                if r.get("again"):
                    self._hist_again = self.clock() + MORE_EVERY_S
                got, sent = r.get("fetched"), r.get("sent")
                write_audit_log(f"[EMC][HISTORY] sessions looked at: {by(r.get('sessions'))}; last {by(r.get('last'))}; {r.get('built', 0)} worked out, {r.get('kept', 0)} known; missing "
                                f"{by(r.get('missing'))}; too little of the chain stored {by(r.get('thin'))}; {r.get('why') or 'complete'}"
                                + (f"; from the licence server {by(got['got'])}{', ' + got['why'] if got['why'] else ''}" if got else "")
                                + (f"; handed out {by(sent['sent'])}{', ' + sent['why'] if sent['why'] else ''}" if sent else "") + f"; {time.monotonic() - t0:.0f} s")
            except Exception as e:
                self.hist_note = "the option history could not be read"
                write_audit_log(f"[EMC][HISTORY][ERR] {e!r}")
            finally:
                self._hist_busy, self._hist_new = False, True
        self._job(job, "emc_v1_history")

    def _load_history(self) -> None:
        """What the last 30 sessions of both indexes said."""
        self._hist_new = False
        st = self.store()
        for ix in INDEXES:
            self.days[ix] = sorted(set(self._prior.get(ix) or ()) | {d for d in (st.days(ix) if st is not None else ()) if d < self.day})
            self.past[ix] = EL.past(st, ix, self.days[ix]) if st is not None else []

    # ── the minute's quote call ──
    def _strikes(self, now_i: int) -> bool:
        """Which strikes to ask for: around the index as soon as it has a price; after a late start for the whole way it went today. -> are there any?"""
        todo = [ix for ix, c in self.chains.items() if not c.K]
        if todo and now_i >= self._end(-1) + STRIKES_AFTER_S and now_i - self._strikes_at >= STRIKES_EVERY_S:
            self._strikes_at = now_i
            read = self._m(now_i) > 0 and all([self._read_index(ix, now_i) for ix in todo])
            q = {} if read else self.feed.quotes([KEY[ix] for ix in todo])
            with self.lock:
                for ix in todo:
                    px = [r[3] for _, r in sorted(self.live.rows[ix].items())] or [float((q.get(KEY[ix]) or {}).get("last_price") or 0)]
                    for x in (min(px), max(px), px[-1]):
                        if x > 0:
                            self.chains[ix].around(x)
        return any(c.K for c in self.chains.values())

    def _read_index(self, ix: str, now_i: int) -> bool:
        """Today's finished 1-minute candles of an index. -> is there any?"""
        got = {}
        try:
            got = self.feed.today(TOKEN[ix], self.ds, now_i)
        except Exception as e:
            write_audit_log(f"[EMC][INDEX] {SAY[ix]} {e!r} — tried again")
        with self.lock:
            for m, r in got.items():
                self.live.add(ix, m, r)
            rows = self.live.rows[ix]
            if rows and ix in self.chains:
                self.chains[ix].index_minutes({m: r[3] for m, r in rows.items()})
            if rows and ix == self.ix:
                m = max(rows)
                self.spot = {"close": rows[m][3], "ts": self._end(m)}
            return bool(rows)

    def _ask(self, now_i: int) -> None:
        if not self.chains or not self._strikes(now_i):
            return
        m = self._m(now_i) - 1                             # the minute that has just closed
        if not 0 <= m < NB or self.asked >= m:
            return
        late, got = now_i - self._end(m), self._got[1] if self._got[0] == m else {}
        if late > ASK_UNTIL_S:
            self.asked = m
            if any(got.values()):                          # only the index that is not traded today has answered
                self.answers += 1
            elif self.first_m is not None and m >= self.first_m:
                self.missed += 1
            if self.first_m is not None and m >= self.first_m:
                write_audit_log(f"[EMC][CHAIN] {hm(m)}: no answer from Kite{f' for {SAY[self.ix]}' if any(got.values()) else ''} in {ASK_UNTIL_S} s — a missed minute")
            if self._ask_at >= self._end(m):               # (while the app sleeps or the strategy is off nobody asks)
                self._came(m, {ix: bool(got.get(ix)) for ix, c in self.chains.items() if c.K})
            return
        if late < ASK_AFTER_S or now_i - self._ask_at < ASK_EVERY_S:
            return
        self._ask_at = now_i
        with self.lock:
            asked = {ix: c.contracts() for ix, c in self.chains.items() if c.K}
            for ix in asked if m < UNITS_FROM_OPEN else ():
                for key, _ in asked[ix]:
                    self.chains[ix].day_vol.setdefault(key, (-1, 0))
        names = [KEY[ix] for ix in asked] + [quote_key(v["sym"]) for ix in asked for _, v in asked[ix]]
        p = self.gm.pos
        if p is not None and quote_key(p.symbol) not in names:
            names.append(quote_key(p.symbol))
        t0 = time.monotonic()
        try:
            q = self.feed.quotes(names)
        except Exception as e:
            self._bump("ask_failed")
            write_audit_log(f"[EMC][CHAIN] {hm(m)}: {e!r} — tried again")
            return
        took, late = time.monotonic() - t0, int(self.clock()) - self._end(m)
        if late > ASK_UNTIL_S:                             # (by now these are the prices of a later moment: the next look gives the minute up)
            return
        self.feed.said = q
        got = {ix: got.get(ix) or self._take(ix, m, asked[ix], q) for ix in asked}
        self._got = (m, got)
        if not got.get(self.ix):                           # today's own index is asked for again, as long as these are prices of this minute
            return
        self.asked = m
        self.answers += 1
        self._came(m, {ix: bool(w) for ix, w in got.items()})
        if self.answers <= 5 or self.answers % 60 == 0 or not all(got.values()):
            write_audit_log(f"[EMC][CHAIN] {hm(m)}: {len(names)} names in {took:.2f} s, {late} s after the minute; " + "; ".join(w or f"{SAY[ix]} NOTHING" for ix, w in got.items()))

    def _take(self, ix: str, m: int, asked: list, q: dict) -> str:
        """Sphinx's, and: an answer in which no option of the chain has a unit more than in the one before is that one once more. It is no answer: old
        prices would be read as those of this minute."""
        units = {key: int((q.get(quote_key(v["sym"])) or {}).get("volume") or 0) for key, v in asked}
        was, self._units[ix] = self._units.get(ix), units
        if was and not any(n > was.get(key, n) for key, n in units.items()):
            return ""
        return super()._take(ix, m, asked, q)

    # ── prices that stop ──
    def _gone_quiet(self) -> Dict[str, int]:
        """The indexes without option prices in the last five minutes that were asked for -> the first minute missing."""
        return {ix: g[1] for ix, g in self._gaps.items() if g[0] >= QUIET_M}

    def _say_silent(self, m: int) -> None:
        new = {ix: q for ix, q in self._gone_quiet().items() if ix not in self._silent}
        self._silent.update(new)
        if new:
            write_audit_log(f"[EMC][CHAIN] no option prices of {in_words(new)} since {hm(min(new.values()))}")
        if self.ix not in new or not self._can_give_up() or m > self.last_m:
            return
        if self.ix == "S":
            self._give_up(f"no option prices of Sensex since {hm(new['S'])}")
        elif not self.refused:
            self.gm._alert("SPOT_MISSING", f"No option prices of NIFTY since {hm(new['N'])}: Pause and Trend wait for them. They come back by themselves when the prices do.", "error")

    def _can_give_up(self) -> bool:
        """── ONE_READ_20270101 ── No refusal stands yet, or only the one for settings that could not be read: that one ends with the next start, a day that is given up does not."""
        return str(self.refused or "CFG_REFUSED").startswith("CFG_REFUSED")

    def _give_up(self, msg: str) -> None:
        """Sensex's prices have stopped on a day that is Sensex's: nothing new is bought today, also not on NIFTY. An open trade is still sold by its rules."""
        self._refuse("DAY_REFUSED", f"{msg}: Ember buys nothing more today" + (", its open trade is still sold by its rules and at its own price" if self.gm.pos is not None else ""), "error")
        self._keep_day()

    # ── candles for the minutes nobody asked ──
    def _fill(self, now_i: int) -> None:
        if self._filling or not self.chains or not 0 < self._m(now_i) <= NB or (self._fill_at and now_i - self._fill_at < FILL_ROWS_S):
            return
        m = min(NB - 1, self._m(now_i) - 1)
        with self.lock:
            todo = [(ix, k, v) for ix, c in self.chains.items() if c.K and len(c.missed(m - 1)) >= REFILL_MISSED for k, v in c.contracts()]
            mid = {ix: float(np.median(c.K)) if c.K else 0.0 for ix, c in self.chains.items()}
        if not todo:
            return
        todo.sort(key=lambda t: (t[0] != self.ix, abs(t[1][0] - mid[t[0]]) / STEP[t[0]], t[1][1]))      # today's index first, its nearest strikes first
        self._filling, self._fill_at = True, now_i
        self._job(lambda: self._fill_job(self.day, todo, m), "emc_v1_fill")

    def _fill_job(self, day: date, todo: list, upto: int) -> None:
        """Ask for these contracts' candles of today, one a second, one chain after the other: the minutes up to `upto` count as known as soon as its own are in."""
        t0, failed, last, words, tries = time.monotonic(), 0, None, [], {}
        try:
            for ix in dict.fromkeys(t[0] for t in todo):
                queue, n, got = [t[1:] for t in todo if t[0] == ix], 0, 0
                while queue:
                    if self.day != day or (self.threads and not self._running):
                        return
                    s = int(self.clock()) % 60
                    if self.threads and s < FILL_AFTER_S:              # the other strategies' seconds
                        self.sleep(FILL_AFTER_S - s)
                        continue
                    key, v = queue.pop(0)
                    now = int(self.clock())
                    try:
                        rows = self.feed.today(v["token"], self.ds, now, oi=True)
                    except Exception as e:
                        failed, last, tries[key] = failed + 1, e, tries.get(key, 0) + 1
                        if tries[key] < FILL_TRIES:
                            queue.append((key, v))
                        self.sleep(2.0)
                        continue
                    with self.lock:
                        if self.day != day:
                            return
                        self.chains[ix].candles(key, rows, min(NB - 1, (now - self.ds) // 60 - OPEN_MIN - 1))
                    n, got = n + 1, got + bool(rows)
                    self.sleep(FILL_EVERY_S)
                self._read_index(ix, int(self.clock()))
                with self.lock:
                    self.chains[ix].covered(upto)
                words.append(f"{SAY[ix]} {n} contracts answered, {got} with candles")
            write_audit_log(f"[EMC][FILL] candles of 09:15 to {hm(upto)}: {'; '.join(words)}; {failed} calls failed{f' ({last!r})' if last else ''}; {time.monotonic() - t0:.0f} s")
        finally:
            self._filling = False

    # ── decisions, completed minutes in order ──
    def _decide(self, now_i: int) -> None:
        if self._hist_new and not self._hist_busy:
            self._load_history()
            self.live.history(self.past[self.ix])
        self._lots()
        self._say_history(minute_of_day(now_i))
        while self.next_m < NB and now_i >= self._end(self.next_m) + SETTLE_S:
            if not self._minute(self.next_m, now_i):
                break
            self.next_m += 1

    def _minute(self, m: int, now_i: int) -> bool:
        """Minute m has closed: read it, sell what the rules sell, buy what they buy. -> False = its candle or its answer may still come."""
        late, held, c = now_i - self._end(m), self.gm.pos, self.chains[self.ix]
        needed = held is not None or m <= self.last_m                # after 13:00 without a trade the minutes are only read for the panel
        if not self._have(self.ix, m, now_i) and (needed or late < ASK_UNTIL_S):
            if needed:
                self._no_index(m, now_i)
            return False
        asking = bool(c.K) and (self._mode != "OFF" or held is not None)
        if asking and self.asked < m and late <= ASK_UNTIL_S:
            return False
        with self.lock:
            rows = self.live.rows[self.ix]
            lines, ok = (chain_lines(c, m, first=rows[0][3] if 0 in rows else None), whole(c, m)) if c.K else (None, None)
            found = self.live.read(m, lines, ok)
        self.read_m = m
        why = self.live.leaves(m) if held is not None and held.leaving is None else None
        if why:
            held.leaving, self._poll_at = why, 0
            self._held(now_i)                                        # (and every 2 seconds from now on, until it is sold)
        if self.refused:
            return True
        for part, side in self.live.wants(m, found):
            if self._mode == "OFF":
                self._bump("off")
            elif late > LATE_S:
                self._too_late(part, side, m, late)
            elif self._buy(part, side, m):
                break
        return True

    def _no_index(self, m: int, now_i: int) -> None:
        """The index candle of minute m does not come. The decisions wait for it; on a Sensex day five minutes of that end the day for new trades.
        Counted from the first time it was asked for, and anew when nobody looked for a minute: after the computer slept the minute is old, and the network
        is back some seconds later."""
        first = self._none[1] if self._none[0] == m and now_i - self._none[2] <= LOOK_S else now_i - SETTLE_S
        self._none = (m, first, now_i)
        waited = now_i - first
        if waited < SPOT_WAIT_S:
            return
        self.gm.alert_once(f"spot{m // 15}", "SPOT_MISSING", f"no {SAY[self.ix]} candle for {hm(m)} after {SPOT_WAIT_S} s — decisions wait for it (the stop and the last "
                           "sale of an open trade still work)", "error")
        if self.ix == "S" and waited >= 60 * QUIET_M and self._can_give_up():
            self._give_up(f"no Sensex prices since {hm(m)}")

    def _too_late(self, part: str, side: int, m: int, late: int) -> None:
        self._bump("late_buys")
        self.live.see(m, f"{way(part, side)}: signal, seen too late, not bought")
        self.gm.alert_once(f"late{self._signal_of(part, side)}", "LATE_DECISION", f"{way(part, side)}: signal of {hm(m)} decided {late} s after its minute — not bought", "warning")

    def _signal_of(self, part: str, side: int) -> tuple:
        """A signal that stands for many minutes rings the bell once."""
        return part, side, self.live.standing(part, side)["m"]

    def waits_for(self) -> Optional[str]:
        """Why there is no reading right now, in words; None = there is one (or nobody needs it)."""
        if self.live is None or self._mode == "OFF" or self.read_m is None or self.read_m > self.last_m and self.gm.pos is None:
            return None
        if np.isfinite(self.live.quiet[self.read_m]) and np.isfinite(self.live.loud[self.read_m]):
            return None
        quiet = self._gone_quiet()
        if self.ix in quiet:
            return f"no option prices of {SAY[self.ix]} since {hm(quiet[self.ix])}"
        if not self.live.enough:
            return self._short(self.ix)
        c = self.chains[self.ix]
        if not c.K or not c.snap.any():
            return "Kite gives no option prices"
        if self._filling or not c.known()[self.read_m]:
            return "the first minutes of the day are being read" if self._filling else f"no option prices for {hm(self.read_m)}"
        n = len([x for x in c.missed(self.read_m) if x > self.read_m - 45])
        return f"{n} of the last 45 minutes have no prices" if n > 2 else "the option prices cannot be read against the days before"

    # ── a buy ──
    def _pick(self, part: str, side: int, m: int) -> Optional[Tuple[float, int]]:
        """ember_core.pick_strike on the signal minute. -> (strike, steps out of the money) or None. A strike whose contract another LIVE strategy holds is passed over."""
        c, spot = self.chains[self.ix], float(self.live.d.c[m])
        cap, units = core.dearest(spot, self.size["lot"], self.cfg), float(self.cfg[f"min_units_{self.ix.lower()}"])
        free = lambda K: (K, side) in c.listed and self.gm.alone(c.listed[(K, side)]["sym"])
        self._heard, self._cut = True, 0                             # "no option" and "no answer" are two things
        with self.lock:
            fast = bool(c.K) and bool(c.snap[m]) and (m == 0 or bool(c.snap[m - 1]))
            if fast:
                k = core.pick_strike(self.ix, spot, side, cap, units, lambda K: c.quote(K, side, m) if free(K) else None, self.cfg)
        if fast:
            return self._picked(part, m, k, 0)
        # no answer for that minute: what they cost now, then the minute's candles, a few
        near = core.nearest(spot, c.step)
        meta = {K: v for (K, s), v in c.listed.items() if s == side and abs(K - near) <= 10 * c.step + 1}
        now_q, asked, blind = {}, [0], [0]
        for _ in range(3):
            try:
                now_q = self.feed.quotes([quote_key(v["sym"]) for v in meta.values()])
                break
            except Exception as e:
                write_audit_log(f"[EMC][PICK] {e!r}")
                self.sleep(1.0)

        def quote(K):
            v = meta.get(K)
            if v is None or not free(K):
                return None
            r = now_q.get(quote_key(v["sym"])) or {}
            px = float(r.get("last_price") or 0)
            if r and (px > cap * CEIL_SLACK or int(r.get("volume") or 0) < units):
                return px, 0                                         # too dear, or not that many units the whole day
            if asked[0] >= PICK_FETCHES:
                self._cut += 1                                       # (the engine's own limit: no fault of Kite's)
                return None
            for _ in range(3):
                self.sleep(PICK_PAUSE_S)
                asked[0] += 1
                try:
                    x = self.feed.one_minute(v["token"], self.ds, m)
                    return None if x is None else (x[3], x[4])
                except Exception as e:
                    write_audit_log(f"[EMC][PICK] {v['sym']} {e!r}")
                    self.sleep(1.0)
            blind[0] += 1
            return None
        k = core.pick_strike(self.ix, spot, side, cap, units, quote, self.cfg)
        self._heard = k is not None or not blind[0]                  # an option that could not be read may have been the one
        return self._picked(part, m, k, asked[0])

    def _picked(self, part: str, m: int, k, asked: int):
        self.picks = (self.picks + [{"at": hm(m), "leg": part, "strike": k[0] if k else None, "asked": asked}])[-6:]
        return k

    def _buy(self, part: str, side: int, m: int) -> bool:
        """One signal of minute m. -> True = nothing else is bought in this minute."""
        signal, say, units, sig_ts = self.live.standing(part, side), way(part, side), self.cfg[f"min_units_{self.ix.lower()}"], self.ds + (OPEN_MIN + m) * 60
        if signal["fails"] >= BUY_TRIES:
            return False
        k, spot = self._pick(part, side, m), float(self.live.d.c[m])
        cap = core.dearest(spot, self.size["lot"], self.cfg)
        if k is None:
            self._bump("no_option")
            if not self._heard:
                self.live.see(m, f"{say}: Kite did not give the option prices of that minute — not bought")
                self.gm.alert_once(f"unheard{self._signal_of(part, side)}", "NO_QUOTE", f"{say} of {hm(m)}: Kite did not give the option prices of that minute — nothing bought", "error")
                return False
            self.live.see(m, f"{say}: " + (f"none of the {PICK_FETCHES} options looked at" if self._cut else f"no option up to ₹{cap:,.0f}") + f" traded {units} units in that minute — not bought")
            write_audit_log(f"[EMC][PICK] {part} {hm(m)}: no option at or under ₹{cap:,.2f} that traded {units} units in that minute — not bought")
            return False
        K, off = k
        v, ltp = self.chains[self.ix].listed[(K, side)], None
        for _ in range(3):
            try:
                ltp = self.feed.ltp(v["sym"])
            except Exception as e:
                write_audit_log(f"[EMC][PICK] price of {v['sym']}: {e!r}")
            if ltp:
                break
            self.sleep(1.0)
        late = int(self.clock()) - self._end(m)
        if late > LATE_S:                                            # (the search for the option took too long)
            self._too_late(part, side, m, late)
            return False
        if not self._lots():                                         # (saved in Settings while the option was looked for)
            return True
        note = f"signal {hm(m)}, {SAY[self.ix]} {spot:,.0f}, strike {K:.0f} ({'ITM' if off < 0 else 'OTM' if off > 0 else 'ATM'}{abs(off) if off else ''}), limit ₹{cap:,.0f}"
        px = self.gm.open_trade(symbol=v["sym"], token=v["token"], side=SIDES[side], leg=part, ltp=ltp, sig_ts=sig_ts, stop_frac=float(self.cfg["stop_pct"]) / 100,
                                target_frac=float(self.cfg["target_pct"]) / 100 if part in core.TARGETS else None, lot=self.size["lot"], note=note)
        if px is None:                                               # (an order whose end nobody knows is not "did not go through")
            b = self.gm.late
            mine = b is not None and b["leg"] == part and b["sig_ts"] == sig_ts
            signal["fails"] += b is None
            self.live.see(m, f"{say}: " + ("the buy did not go through" + (f" {BUY_TRIES} times, this signal is left alone" if signal["fails"] >= BUY_TRIES else "") if b is None else
                                           "its order is not settled at Zerodha yet" if mine else f"no order sent, the one for {b['symbol']} is not settled at Zerodha yet"))
            return b is not None
        self._took(self.gm.pos)
        return True

    # ── the day's lines, for the days to come ──
    def _keep_lines(self, now_i: int) -> None:
        if self.kept or self.next_m < NB or self._filling or now_i < self._end(NB - 1) + 10:
            return
        self.kept, st, words = True, self.store(), []
        if st is None:
            return
        from app.engine.emc.ember_share import whole as worth        # (a day once kept is never replaced from the licence server)
        for ix, c in self.chains.items():
            with self.lock:
                n, rows = int((c.known() & np.isfinite(c.ixc)).sum()), self.live.rows[ix]
                x = chain_lines(c, NB - 1, first=rows[0][3] if 0 in rows else None) if c.K and n >= KEEP_MINUTES else None
            if x is None or not worth(x):
                words.append(f"{SAY[ix]} not kept ({f'{n} of {NB} minutes known' if x is None else 'its lines are not whole'})")
            else:
                ok = st.put(ix, self.day, x, expiry=c.expiry.isoformat(), src=EL.LIVE)
                words.append(f"{SAY[ix]} {'kept' if ok else 'is there already from the stored candles'} ({n} minutes)")
        write_audit_log("[EMC][LINES] what today's options said, for the days to come: " + "; ".join(words))

    # ── panel ──
    def over(self) -> bool:
        """Is the day all of this is about over? From midnight to 09:05, over a weekend and on a holiday: the next one is not looked at yet."""
        return self.day is not None and bool(self.now_i) and naive_ist(int(self.now_i)).date() != self.day      # (0 = its very first look still runs)

    def phase(self) -> str:
        if self.day is not None and self.gm.pos is not None:
            return "IN_POSITION"
        if self.day is None or self.over():
            return "PRE_OPEN"
        if self.refused:
            return "REFUSED"
        if not self.ready:
            return "BOOTING" if self._adopted or not self.boot_tries else "NO_BOOK"      # (its own trades cannot be read)
        if self.now_i >= self._end(mm(self.cfg["out"])):
            return "DONE"
        return "NO_NEW_ENTRIES" if self.live.book.done or self.next_m > self.last_m else "WAITING"
