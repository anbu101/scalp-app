#!/usr/bin/env python3
"""apply_outage_catchup.py — OUTAGE_CATCHUP_20261224 (DEF-262, DEF-263, DEF-264)

What an internet outage did wrong on 24 Dec 2026, and what changes:
  DEF-262  Tigris / Tigris 2 closed PAPER legs at the last price seen, however old. They now try one fresh
           quote, say so when the price is old, and put the close right from Kite's 1-minute candles
           (last closed minute before the exit) once the connection is back.
  DEF-263  The data recorder counted "no connection" as a real attempt and finished the day after three. A
           day now stays open while the connection is the problem, and the backup is taken again after it.
  DEF-264  Timberwolf ignored what a PAPER position did inside a price gap. When its candles are back it now
           walks the missed minutes in order (stop, target, crossover) before the current one. LIVE unchanged.

Run from the repo root:  python3 apply_outage_catchup.py            apply (idempotent)
                         python3 apply_outage_catchup.py --rollback  put the .bak files back
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FENCE = "OUTAGE_CATCHUP_20261224"
BAK = f".bak-{FENCE}"
ROOT = Path.cwd()
COPY = ROOT / "desktop" / "src-tauri"
E = "backend/app/engine/"
MGR, LOOP = E + "tma2/tma2_trade_manager.py", E + "tma2/tma2_selection_loop.py"
TSG, TENG = E + "tsg/tsg_manager.py", E + "tsg/tsg_engine.py"
REPO = "backend/app/db/paper_trades_repo.py"
PULL, JOBS, ROUTES = ("backend/app/recorder/" + x for x in ("rec_pull.py", "rec_jobs.py", "rec_routes.py"))
TREC = "backend/app/recorder/test_recorder.py"
# the code each target must already carry (parent fence)
PARENT = {TREC: "DATA_RECORDER_20261029", MGR: "TMA2_WEEKEND_KICKER_20261214", LOOP: "FEED_RECOVERY_20261103", TSG: "TSG_CRASH_20261224",
          TENG: "TSG_CRASH_20261224", REPO: "PAPER_STT_SIDE_20261121", PULL: "CHAIN_GAP_20261126",
          JOBS: "RECORDER_OFF_VPS_20261215", ROUTES: "SEAM_CHECK_20261031"}

TREC_NEW = '''print("── 9b. OUTAGE_CATCHUP_20261224: no internet is not an answer about the day (DEF-263)")
O = date(2025, 2, 10)                                       # Monday; front expiry Thu 13 Feb
RJ.STATE.kite_backoff_until = 0
RD.CUTOVER = O
_w = RD.connect()                                           # the days of the sections above lie later in the calendar
_w.execute("UPDATE day_status SET final_at=1 WHERE final_at IS NOT NULL")
_w.commit()
pas(O, 14, 45)
bars0 = RP.day_status(rec(), O).get("bars")
KITE.offline, KITE.calls = ConnectionError("Max retries exceeded"), []
r = pas(O, 15, 40, 10)
st = RP.day_status(rec(), O)
check("offline at 15:40: the day stays open and no attempt is used up", "final" in steps(r) and not st.get("final_at")
      and st.get("attempts") == 0 and st.get("quality") == "partial", st)
check("…it stops asking after 5 contracts in a row", len({c_[0] for c_ in KITE.calls}) == 5, len({c_[0] for c_ in KITE.calls}))
KITE.calls = []
r = pas(O, 15, 45)
check("…waits 10 minutes, and says why", "backoff" in steps(r) and not KITE.calls and "could not be reached" in (RJ.STATE.last_error or ""),
      (r, RJ.STATE.last_error))
for h_, m_ in ((15, 51), (16, 2), (16, 13), (16, 50)):
    r = pas(O, h_, m_)
st = RP.day_status(rec(), O)
check("offline for an hour: still open after 5 final pulls (was: finished after 3)", not st.get("final_at") and st.get("bars") == bars0, st)
check("…16:50: the day's backup is made even so", "backup" in steps(r), r)
KITE.offline = type("TokenException", (Exception,), {})("Incorrect api_key or access_token.")
pas(O, 17, 5)
check("an expired login does not finish the day either", not RP.day_status(rec(), O).get("final_at"))
KITE.offline = None
r = pas(O, 19, 45)
st = RP.day_status(rec(), O)
check("back at 19:45: the day is completed by itself, clean", "final" in steps(r) and st.get("final_at") and st.get("quality") == "clean"
      and st.get("bars") > bars0, (r, st))
check("…and the backup is taken again, once", "backup" in steps(r) and "backup" not in steps(pas(O, 19, 47)),
      (steps(r), RD.get_meta(rec(), "last_backup"), RJ.catchup_days(rec(), O), RJ.STATE.last_pass))
# offline until the contracts have left Kite: partial, never 'clean'
RD.CUTOVER = date(2025, 2, 11)
pas(date(2025, 2, 11), 14, 45)
KITE.offline = ConnectionError("Max retries exceeded")
pas(date(2025, 2, 11), 15, 41)
conn_ = _w                                                  # 24 Dec: every contract's last pull had failed
for t_, s_ in conn_.execute("SELECT instrument_token, tradingsymbol FROM band WHERE day='2025-02-11' AND expiry='2025-02-13'").fetchall():
    conn_.execute("INSERT INTO pull_log (day, instrument_token, tradingsymbol, pulled_at, status) VALUES ('2025-02-11',?,?,1,'error')", (t_, s_))
conn_.commit()
KITE.offline = None
RJ.STATE.kite_backoff_until = 0
pas(date(2025, 2, 15), 11, 0)
pas(date(2025, 2, 15), 11, 1)                               # three past days per pass, newest first
st = RP.day_status(rec(), date(2025, 2, 11))
check("back only after the expiry: finished as partial, not clean", st.get("final_at") and st.get("quality") == "partial"
      and st.get("lost_n") > 0, st)
RD.CUTOVER = date(2026, 9, 1)
RJ.STATE.kite_backoff_until = 0

'''

EDITS = [
    # ── DEF-264 ─────────────────────────────────────────────────────────
    (MGR, '''        self._sold_gap_streak = 0
        self._gap_alerted = False
        # ── TMA2_WEEKEND_KICKER_20261214 ── the kicker's long''', '''        self._sold_gap_streak = 0
        self._gap_alerted = False
        # ── OUTAGE_CATCHUP_20261224 ── (DEF-264) PAPER: minutes missed by a price gap
        self._gap_fn = None            # fn(leg, from_ts, to_ts) -> [1m candles] from Kite
        self._watch = None             # (group_id, last minute this position was checked)
        self._gap = None               # {"gid", "from", "tries"} while missed minutes are owed
        # ── TMA2_WEEKEND_KICKER_20261214 ── the kicker's long'''),
    (MGR, '''        if oc is None:
            self._sold_gap_streak += 1
''', '''        if oc is None:
            self._watch_gap_start(g, ts)         # ── OUTAGE_CATCHUP_20261224 ──
            self._sold_gap_streak += 1
'''),
    (MGR, '''        # ── TMA_LTP_BACKSTOP END ──
        after = g["sig_ts"] if ist_day_start(g["sig_ts"]) == dk \\
            else dk + (9 * 60 + 15) * 60        # carried day: session0 (runner)
        if int(g.get("xh_after") or 0) > after:   # ── TMA2_TREND_RULES_20261211 ── XH
            after = int(g["xh_after"])
        xts = xover_fn(g["trend_side"], after) if xover_fn else None
        res = step_candle(g["pos"], oc, xts)
''', '''        # ── TMA_LTP_BACKSTOP END ──
        if self._gap_owed(g, ts):                # ── OUTAGE_CATCHUP_20261224 ── the missed minutes come
            return                               # first: gap_catch_up(), later in this same minute
        res = step_candle(g["pos"], oc, self._xover_ts(g, dk, xover_fn))
'''),
    (MGR, '''    # ── TMA2_TREND_RULES_20261211 ── XH: hold through a crossover while the
''', '''    @staticmethod
    def _xover_ts(g: Dict, dk: int, xover_fn) -> Optional[int]:
        after = g["sig_ts"] if ist_day_start(g["sig_ts"]) == dk \\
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
        span = f"{(lo + 19800) % 86400 // 3600:02d}:{(lo + 19800) % 3600 // 60:02d}–" \\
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
'''),
    (LOOP, '''                    write_audit_log(f"[TMA2][RECOVER] check failed: {_e!r}")
''', '''                    write_audit_log(f"[TMA2][RECOVER] check failed: {_e!r}")
            self._gap_catch_up(ts, chain, not _suppress)   # ── OUTAGE_CATCHUP_20261224 ──
'''),
    (LOOP, '''                self.manager.on_signal(sig, chain)
        # EOD belt-and-braces''', '''                self.manager.on_signal(sig, chain)
        else:
            self._gap_catch_up(ts, chain, False)           # ── OUTAGE_CATCHUP_20261224 ──
        # EOD belt-and-braces'''),
    (LOOP, '''    def on_minute(self, ts: int, spot_candle: Optional[dict], chain) -> None:
''', '''    # ── OUTAGE_CATCHUP_20261224 ── (DEF-264) a PAPER position's missed minutes
    def _gap_catch_up(self, ts: int, chain, ready: bool) -> None:
        fn = getattr(self.manager, "gap_catch_up", None)
        if fn is None:
            return
        try:
            fn(ts, chain, self.sig_engine.xover_ts_for, ready=ready)
        except Exception as e:
            write_audit_log(f"[TMA2][GAP][CATCHUP] failed: {e!r}")

    def on_minute(self, ts: int, spot_candle: Optional[dict], chain) -> None:
'''),
    (LOOP, '''    coord = TMA2MinuteCoordinator(sig_engine, manager, exit_min, notify=notify, recovery=_recovery)
''', '''    # ── OUTAGE_CATCHUP_20261224 ── (DEF-264)
    from app.marketdata.kite_minutes import minute_candles
    manager._gap_fn = lambda leg, lo, hi: minute_candles(_kite_now(), leg.get("token"), lo, hi)
    coord = TMA2MinuteCoordinator(sig_engine, manager, exit_min, notify=notify, recovery=_recovery)
'''),
    # ── DEF-262 ─────────────────────────────────────────────────────────
    (TSG, '''            return {s: float(v) for s, v in
                    (self._quote_fn(symbols) or {}).items() if v}
''', '''            out = {s: float(v) for s, v in
                   (self._quote_fn(symbols) or {}).items() if v}
            if out and hasattr(self, "_px_seen"):     # ── OUTAGE_CATCHUP_20261224 ── when each price was seen
                self._px_seen.update(dict.fromkeys(out, self._clock()))
            return out
'''),
    (TSG, '''        self._sleep, self._clock = time.sleep, time.time   # test-injectable
        # ── TSG_CRASH_20261224 ──''', '''        self._sleep, self._clock = time.sleep, time.time   # test-injectable
        self._px_seen: Dict[str, float] = {}        # ── OUTAGE_CATCHUP_20261224 ── symbol → time of its last quote
        # ── TSG_CRASH_20261224 ──'''),
    (TSG, '''        for n, lid in enumerate(ids):
            leg = self._core.legs[lid]
            r = reason
''', '''        old = self._refresh_old_marks(asked) if self._paper else []   # ── OUTAGE_CATCHUP_20261224 ──
        for n, lid in enumerate(ids):
            leg = self._core.legs[lid]
            r = reason
'''),
    (TSG, '''                px = leg.last_mark if leg.last_mark else leg.entry_price
                self._book_exit(leg, px, r)
''', '''                px = leg.last_mark if leg.last_mark else leg.entry_price
                self._book_exit(leg, px, r)
                if lid in old and self._paper_row_ids.get(lid):   # ── OUTAGE_CATCHUP_20261224 ──
                    PPR.queue(_sid(self), self._paper_row_ids[lid], lid, float(px), int(leg.exit_ts or _ts()))
'''),
    (TSG, '''    def _book_exit(self, leg: TsgLeg, px: float, reason: str,
''', '''    # ── OUTAGE_CATCHUP_20261224 BEGIN ── (DEF-262)
    # 2026-12-24: the internet was gone from 14:59, and the PAPER day was closed
    # at 15:15 / 15:29 with the 14:59 prices, silently and for good.
    def _refresh_old_marks(self, ids: List[str]) -> List[str]:
        """The legs whose last price is over a minute old even after one more
        try. They are closed at that price, said so, and put right later."""
        legs = {i: self._core.legs[i] for i in ids}

        def old():
            now = self._clock()
            return [i for i, l in legs.items() if now - self._px_seen.get(l.symbol, 0) > PPR.OLD_S]
        late = old()
        if late:
            px = self._quotes([legs[i].symbol for i in late])
            for i in late:
                if px.get(legs[i].symbol):
                    legs[i].last_mark = px[legs[i].symbol]
            late = old()
        if late:
            self._alert("TSG_OLD_PRICE", f"{_sid(self)}: no fresh prices, so {len(late)} PAPER leg(s) are closed "
                        "at the last price seen. The app corrects them from the broker's 1-minute candles when "
                        "the connection is back.", severity="warning", mode="paper")
        return late

    def repair_paper_closes(self, kite) -> int:
        """Engine loop, about once a minute while something is queued."""
        done = PPR.run(_sid(self), kite)
        with self._lock:
            for d in done:                        # the panel's own copy of the day
                l = self._core.legs.get(d["leg_id"]) if self._core else None
                if l is not None and l.state == L_CLOSED and l.exit_ts == d["exit_ts"] and l.exit_price == d["old"]:
                    before = l.pnl() or 0.0
                    l.exit_price = d["new"]
                    self._core.realized += (l.pnl() or 0.0) - before
            if done:
                self._persist()
        if done:
            self._notify(f"{_sid(self)} PAPER close corrected after the outage: "
                         + ", ".join(f"{d['symbol']} {d['old']:g} → {d['new']:g}" for d in done)
                         + f" (net {sum(d['net_change'] for d in done):+,.0f})")
        return len(done)
    # ── OUTAGE_CATCHUP_20261224 END ───────────────────────────────────

    def _book_exit(self, leg: TsgLeg, px: float, reason: str,
'''),
    (TSG, '''from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade
''', '''from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade
from app.db import paper_price_repair as PPR   # ── OUTAGE_CATCHUP_20261224 ── (DEF-262)
'''),
    (TENG, '''    def _step(self, now: datetime) -> float:
''', '''    # ── OUTAGE_CATCHUP_20261224 ── (DEF-262) any hour, any day: closes still owed a real price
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
'''),
    (TENG, '''                sleep_s = IDLE_POLL_S
            time.sleep(max(0.5, sleep_s))
''', '''                sleep_s = IDLE_POLL_S
            self._repair_paper()                      # ── OUTAGE_CATCHUP_20261224 ──
            time.sleep(max(0.5, sleep_s))
'''),
    (TENG, '''from app.engine.tsg.tsg_manager import TsgManager, STRATEGY_ID
''', '''from app.db import paper_price_repair as PPR   # ── OUTAGE_CATCHUP_20261224 ── (DEF-262)
from app.engine.tsg.tsg_manager import TsgManager, STRATEGY_ID
'''),
    (REPO, '''def close_paper_trade(
''', '''# ── OUTAGE_CATCHUP_20261224 ── (DEF-262)
def reprice_closed_paper_trade(paper_trade_id: str, expected_price: float, new_price: float):
    """Put a real exit price on a CLOSED PAPER row that was closed at an old
    one. Only while the row still holds `expected_price` (a row corrected
    meanwhile is left alone). Exit time and reason stay. Returns the change of
    the net P&L, or None when nothing was written."""
    conn = get_conn()
    r = conn.execute(
        "SELECT entry_price, qty, COALESCE(trade_direction, 'LONG'), exit_price, net_pnl FROM paper_trades "
        "WHERE paper_trade_id = ? AND state = 'CLOSED' AND trade_mode = 'PAPER'", (paper_trade_id,)).fetchone()
    if not r or r[3] is None or abs(float(r[3]) - float(expected_price)) > 1e-6:
        return None
    entry, qty, new = float(r[0]), int(r[1]), float(new_price)
    short = str(r[2]).upper() == "SHORT"
    gross = ((entry - new) if short else (new - entry)) * qty
    ch = calculate_option_charges(entry_price=entry, exit_price=new, qty=qty, direction="SHORT" if short else "LONG")
    net = gross - ch.total_charges
    cur = conn.execute(
        "UPDATE paper_trades SET exit_price=?, pnl_points=?, pnl_value=?, brokerage=?, stt=?, exchange_charges=?, "
        "sebi_charges=?, stamp_duty=?, gst=?, total_charges=?, net_pnl=? "
        "WHERE paper_trade_id=? AND state='CLOSED' AND trade_mode='PAPER' AND exit_price=?",
        (new, gross / qty if qty else 0, gross, ch.brokerage, ch.stt, ch.exchange_charges, ch.sebi_charges,
         ch.stamp_duty, ch.gst, ch.total_charges, net, paper_trade_id, r[3]))
    conn.commit()
    if cur.rowcount != 1:
        return None
    write_audit_log(f"[DB][PAPER] REPRICED trade_id={paper_trade_id} exit {float(r[3]):g} -> {new:g} "
                    f"net {float(r[4] or 0):.2f} -> {net:.2f} (closed on an old price)")
    return net - float(r[4] or 0)


def close_paper_trade(
'''),
    # ── DEF-263 ─────────────────────────────────────────────────────────
    (PULL, '''FINAL_RETRIES = 3
''', '''FINAL_RETRIES = 3
# ── OUTAGE_CATCHUP_20261224 ── (DEF-263) 24 Dec 2026: no internet from 14:59; three final pulls of 279
# failures each marked the day finished at 77 %, and nothing tried again. "Could not reach or log in to
# Kite" is not an answer about the day: it uses up no attempt and never finishes one.
OFFLINE_ERRORS = ("ConnectionError", "ConnectTimeout", "ReadTimeout", "Timeout", "SSLError", "ProxyError",
                  "ChunkedEncodingError", "ConnectionResetError", "gaierror", "OSError",
                  "NetworkException", "TokenException")
OFFLINE_STREAK = 5                  # this many in a row: stop asking for the rest


def _offline(err: Optional[str]) -> bool:
    return bool(err) and err.split(":", 1)[0] in OFFLINE_ERRORS
'''),
    (PULL, '''        if err and not rows:
            errors += 1
    rng = _spot_range(conn, d)
    if not rng:
        _save_status(conn, d, final=final, notes=notes + ["no NIFTY spot bars from Kite for this day"],
                     errors=errors + 1, now=now)
        return {"day": d.isoformat(), "error": "no spot bars"}
''', '''        if err and not rows:
            errors += 1
            offline = streak = int(_offline(err))      # ── OUTAGE_CATCHUP_20261224 ──
    rng = _spot_range(conn, d)
    if not rng:
        _save_status(conn, d, final=final, notes=notes + ["no NIFTY spot bars from Kite for this day"],
                     errors=errors + 1, now=now, offline=bool(offline))
        return {"day": d.isoformat(), "error": "no spot bars", "offline": bool(offline)}
'''),
    (PULL, '''    notes: List[str] = []
    errors = 0
    if end < first:
''', '''    notes: List[str] = []
    errors = 0
    offline = streak = 0                               # ── OUTAGE_CATCHUP_20261224 ──
    if end < first:
'''),
    (PULL, '''            if inst["token"] not in logged_expired and _last_ts(conn, inst["token"], d) is None:
                _log(conn, d, inst, None, None, 0, "expired", "contract expired before it was recorded")
            continue
''', '''            if inst["token"] not in logged_expired and _last_ts(conn, inst["token"], d) is None:
                _log(conn, d, inst, None, None, 0, "expired", "contract expired before it was recorded")
            elif inst["token"] not in logged_expired:      # ── OUTAGE_CATCHUP_20261224 ── its last pull failed
                _l = conn.execute("SELECT status FROM pull_log WHERE day=? AND instrument_token=? ORDER BY id DESC "
                                  "LIMIT 1", (d.isoformat(), inst["token"])).fetchone()
                if _l and _l[0] == "error":
                    _log(conn, d, inst, None, None, 0, "expired", "contract expired before its day was complete")
            continue
'''),
    (PULL, '''        if err and not rows:
            errors += 1
    st = _save_status(conn, d, final=final, notes=notes, errors=errors, now=now)
    return st
''', '''        if err and not rows:
            errors += 1
            streak = streak + 1 if _offline(err) else 0    # ── OUTAGE_CATCHUP_20261224 ──
            offline += int(_offline(err))
            if streak >= OFFLINE_STREAK:
                break
        else:
            streak = 0
    st = _save_status(conn, d, final=final, notes=notes, errors=errors, now=now, offline=bool(offline))
    return dict(st, offline=bool(offline))
'''),
    (PULL, '''def _save_status(conn, d: date, *, final: bool, notes: List[str], errors: int, now: int) -> dict:
''', '''def _save_status(conn, d: date, *, final: bool, notes: List[str], errors: int, now: int,
                 offline: bool = False) -> dict:
'''),
    (PULL, '''    attempts = int(prev.get("attempts") or 0) + (1 if final else 0)
''', '''    attempts = int(prev.get("attempts") or 0) + (1 if final and not offline else 0)   # ── OUTAGE_CATCHUP_20261224 ──
'''),
    (PULL, '''    done = final and (errors == 0 or attempts >= FINAL_RETRIES)
''', '''    done = final and not offline and (errors == 0 or attempts >= FINAL_RETRIES)   # ── OUTAGE_CATCHUP_20261224 ──
'''),
    (JOBS, '''def backup(conn, d: date) -> Optional[dict]:
''', '''def _finished_since(conn, last: dict) -> bool:
    """── OUTAGE_CATCHUP_20261224 ── (DEF-263) a day was completed after the last
    backup, which therefore holds it incomplete."""
    return bool(last.get("at")) and conn.execute(
        "SELECT 1 FROM day_status WHERE final_at > ? LIMIT 1", (int(last["at"]),)).fetchone() is not None


def backup(conn, d: date, at: Optional[int] = None) -> Optional[dict]:
'''),
    (JOBS, '''               "bytes": dst_path.stat().st_size}
''', '''               "bytes": dst_path.stat().st_size, "at": int(at or RP.now_ts())}   # ── OUTAGE_CATCHUP_20261224 ──
'''),
    (JOBS, '''    conn = RD.connect()
    kite = None

    def _k():
''', '''    conn = RD.connect()
    kite = None
    offline = False                                  # ── OUTAGE_CATCHUP_20261224 ── (DEF-263)

    def _k():
'''),
    (JOBS, '''            done["steps"].append(("incremental", RP.pull_day(conn, _k(), today, final=False, reason="open", now=now)))
            st = RP.day_status(conn, today)
        if trading and not st.get("final_at"):
''', '''            done["steps"].append(("incremental", RP.pull_day(conn, _k(), today, final=False, reason="open", now=now)))
            st = RP.day_status(conn, today)
            offline = bool(done["steps"][-1][1].get("offline"))   # ── OUTAGE_CATCHUP_20261224 ──
        if trading and not st.get("final_at") and not offline:
'''),
    (JOBS, '''                st = RP.day_status(conn, today)
        outside = ''', '''                st = RP.day_status(conn, today)
                offline = bool(done["steps"][-1][1].get("offline"))   # ── OUTAGE_CATCHUP_20261224 ──
        outside = '''),
    (JOBS, '''            for d in catchup_days(conn, today)[:CATCHUP_PER_PASS]:
                done["steps"].append(("catchup", d.isoformat(),
                                      RP.pull_day(conn, _k(), d, final=True, reason="catchup", now=now)))
            for d in special_days(conn, today, now)[:CATCHUP_PER_PASS]:   # ── VET_FEED_PARITY_20261109 ──
''', '''            for d in catchup_days(conn, today)[:CATCHUP_PER_PASS]:
                if offline:                          # ── OUTAGE_CATCHUP_20261224 ──
                    break
                done["steps"].append(("catchup", d.isoformat(),
                                      RP.pull_day(conn, _k(), d, final=True, reason="catchup", now=now)))
                offline = bool(done["steps"][-1][2].get("offline"))
            for d in ([] if offline else special_days(conn, today, now)[:CATCHUP_PER_PASS]):   # ── VET_FEED_PARITY_20261109 ──
'''),
    (JOBS, '''            if day_closed and last.get("day") != today.isoformat() and conn.execute(
                    "SELECT 1 FROM day_status LIMIT 1").fetchone():
                done["steps"].append(("backup", backup(conn, today)))
        STATE.last_error = None
''', '''            if day_closed and (last.get("day") != today.isoformat()
                               or (_finished_since(conn, last) and not catchup_days(conn, today))) and conn.execute(
                    "SELECT 1 FROM day_status LIMIT 1").fetchone():
                done["steps"].append(("backup", backup(conn, today, at=now)))
        STATE.last_error = None
        if offline:                                  # ── OUTAGE_CATCHUP_20261224 ──
            STATE.last_error = "Kite could not be reached; the day stays open and is pulled again"
            STATE.kite_backoff_until = now + KITE_BACKOFF_S
            _audit(f"{STATE.last_error} (retry in {KITE_BACKOFF_S // 60} min)")
'''),
    (TREC, '''        self.fail = set()                                   # tokens that raise

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        self.calls.append((int(instrument_token), from_date, to_date))
''', '''        self.fail = set()                                   # tokens that raise
        self.offline = None                                 # OUTAGE_CATCHUP_20261224: every call raises this

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        self.calls.append((int(instrument_token), from_date, to_date))
        if self.offline:
            raise self.offline
'''),
    (TREC, '''print("── 10. gates")
''', TREC_NEW + '''print("── 10. gates")
'''),
    (ROUTES, '''    started = RJ._spawn(RJ.run_pass, force_day=d)
''', '''    RJ.STATE.kite_backoff_until = 0          # ── OUTAGE_CATCHUP_20261224 ── asked by hand: do not wait
    started = RJ._spawn(RJ.run_pass, force_day=d)
'''),
]

NEW = {
    "backend/app/marketdata/kite_minutes.py": '''# backend/app/marketdata/kite_minutes.py
#
# ── OUTAGE_CATCHUP_20261224 ── one contract's 1-minute candles from Kite, as plain dicts.
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List

IST = timezone(timedelta(hours=5, minutes=30))


def _epoch(d) -> int:
    if isinstance(d, str):
        d = datetime.fromisoformat(d)
    return int((d if d.tzinfo else d.replace(tzinfo=IST)).timestamp())


def minute_candles(kite, token, lo_ts: int, hi_ts: int) -> List[dict]:
    """[{ts, open, high, low, close}] oldest first, for the minutes that START in
    lo_ts..hi_ts. Raises when Kite cannot be asked; [] = Kite has none."""
    if kite is None or not token:
        raise RuntimeError("no Kite session or no contract token")

    def s(t):
        return datetime.fromtimestamp(int(t), IST).strftime("%Y-%m-%d %H:%M:%S")
    out = [{"ts": _epoch(r["date"]), "open": float(r["open"]), "high": float(r["high"]),
            "low": float(r["low"]), "close": float(r["close"])}
           for r in kite.historical_data(int(token), s(lo_ts), s(hi_ts + 59), "minute") or []]
    return sorted((c for c in out if lo_ts <= c["ts"] <= hi_ts), key=lambda c: c["ts"])
''',
    "backend/app/db/paper_price_repair.py": '''# backend/app/db/paper_price_repair.py
#
# ── OUTAGE_CATCHUP_20261224 ── (DEF-262) PAPER closes booked on an old price.
# Such a close is queued here (a small file, so a restart does not lose it) and
# put right from Kite's 1-minute candles as soon as Kite answers: the close of
# the last minute that ended before the exit, which is the backtest's price.
# PAPER rows only, and only while the row still holds the price booked then.
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import List, Optional

from app.db.paper_trades_repo import get_conn, reprice_closed_paper_trade
from app.event_bus.audit_logger import write_audit_log
from app.marketdata.kite_minutes import minute_candles

OLD_S = 60                  # a price older than this is old
SETTLE_S = 120              # give Kite this long to have the exit's minute
KEEP_S = 7 * 86400          # the contract has expired by then: give up, and say so
_LOCK = threading.RLock()


def _path() -> Path:
    return Path.home() / ".scalp-app" / "state" / "paper_price_repair.json"


def _load() -> List[dict]:
    try:
        v = json.loads(_path().read_text())
        return v if isinstance(v, list) else []
    except FileNotFoundError:
        return []
    except Exception as e:
        write_audit_log(f"[PAPER_REPAIR] list unreadable: {e!r}")
        return []


def _save(items: List[dict]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent))
    with os.fdopen(fd, "w") as f:
        json.dump(items, f)
    os.replace(tmp, p)


def queue(sid: str, paper_trade_id: str, leg_id: str, booked: float, exit_ts: int) -> None:
    """Never raises: the close itself is already booked."""
    try:
        with _LOCK:
            _save([i for i in _load() if i["id"] != paper_trade_id]
                  + [{"sid": sid, "id": paper_trade_id, "leg_id": leg_id, "booked": booked, "exit_ts": exit_ts}])
        write_audit_log(f"[PAPER_REPAIR] {sid} {leg_id} closed at an old price {booked:g} - queued")
    except Exception as e:
        write_audit_log(f"[PAPER_REPAIR] queue failed for {paper_trade_id}: {e!r}")


def pending(sid: str) -> bool:
    return any(i["sid"] == sid for i in _load())


def _drop(paper_trade_id: str) -> None:
    with _LOCK:
        _save([i for i in _load() if i["id"] != paper_trade_id])


def run(sid: str, kite, now: Optional[float] = None) -> List[dict]:
    """One pass over this strategy's queue. Returns the rows it changed."""
    now, fixed = time.time() if now is None else now, []
    for i in [x for x in _load() if x["sid"] == sid]:
        minute = int(i["exit_ts"]) // 60 * 60
        if now < minute + SETTLE_S:
            continue
        r = get_conn().execute("SELECT symbol, token, entry_time, exit_price FROM paper_trades WHERE paper_trade_id=? "
                               "AND state='CLOSED' AND trade_mode='PAPER'", (i["id"],)).fetchone()
        if not r or r[3] is None or abs(float(r[3]) - float(i["booked"])) > 1e-6:
            write_audit_log(f"[PAPER_REPAIR] {sid} {i['leg_id']}: the row changed meanwhile - left alone")
            _drop(i["id"])
            continue
        lo = max(int(r[2] or 0) // 60 * 60, (minute + 19800) // 86400 * 86400 - 19800)
        try:
            c = minute_candles(kite, r[1], lo, minute - 60)
        except Exception as e:
            c = []
            write_audit_log(f"[PAPER_REPAIR] {sid} {r[0]}: {e!r} - tried again in a minute")
        if not c:
            if now > minute + KEEP_S:
                write_audit_log(f"[PAPER_REPAIR] {sid} {r[0]}: no candles from Kite in 7 days - the old price stays")
                _drop(i["id"])
            continue
        change = reprice_closed_paper_trade(i["id"], float(r[3]), c[-1]["close"])
        _drop(i["id"])
        if change is not None:
            fixed.append({"leg_id": i["leg_id"], "symbol": r[0], "old": float(r[3]), "new": c[-1]["close"],
                          "exit_ts": i["exit_ts"], "net_change": change})
    return fixed
''',
}
TEST_ENGINE = r'''# backend/app/engine/test_outage_catchup.py
#
# ── OUTAGE_CATCHUP_20261224 ── the internet goes away during the session
#   DEF-264  Timberwolf: what a PAPER position did inside a price gap is booked at its own minute
#   DEF-262  Tigris: a PAPER close on an old price is said so and corrected from Kite's candles
# The real coordinator, managers, chain store and paper_trades table; only Kite is made up.
# Run standalone:  python3 test_outage_catchup.py
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp(prefix="outage_")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.engine.tma2 import test_tma2_e2e as E                   # noqa: E402
from app.engine.tma2 import tma2_selection_loop as LOOP          # noqa: E402
from app.engine.tma2.tma2_tick_engine import TMA2ChainStore      # noqa: E402
from app.engine.tsg import test_tsg_v2_live as T                 # noqa: E402
from app.engine.tsg import tsg_engine as TE                      # noqa: E402
from app.db import paper_price_repair as PPR                     # noqa: E402
from app.db import paper_trades_repo as PR                       # noqa: E402
from app.db.migrations.runner import run_migrations          # noqa: E402
from app.db import sqlite as DB                                  # noqa: E402

REAL_INSERT, REAL_CLOSE = PR.insert_paper_trade, PR.close_paper_trade
FAILS = []
SELL, HEDGE = E.SELL, E.HEDGE


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── Timberwolf ──────────────────────────────────────────────────────
class Sig:
    xover = None

    def xover_ts_for(self, side, after):
        return self.xover

    def on_spot_candle(self, c):
        return []


class Rec:
    ok = True

    def before_candle(self, ts):
        return not self.ok


class Day:
    """One spread, sold 160 (stop 179.2, target 10) at 09:26, watched normally until 09:29."""
    def __init__(self, mode="PAPER"):
        self.m, self.kite, _, self.db = E.setup(mode=mode)
        self.ch, self.sig, self.rec = TMA2ChainStore(), Sig(), Rec()
        for s in list(E.CE_CHAIN) + list(E.PE_CHAIN):
            self.ch.put_meta(s, int(s[10:15]), "2026-10-27", s[-2:], 1000 + int(s[10:15]))
        self.co = LOOP.TMA2MinuteCoordinator(self.sig, self.m, 15 * 60 + 25, recovery=self.rec)
        self.kc, self.down, self.asked = {}, False, 0
        self.m._gap_fn = self.fetch
        self.t0 = E.ist(9, 26)
        self.ch.now = self.t0
        for s, p in {**E.CE_CHAIN, **E.PE_CHAIN}.items():
            self.bar(s, self.t0 - 60, p)            # the pick reads the minute before the signal
            self.bar(s, self.t0, p)
        E.enter(self.m, self.ch)
        for k in (1, 2, 3):
            self.live(k)

    def at(self, k):
        return self.t0 + 60 * k

    def bar(self, s, t, p, hi=None, lo=None):
        self.ch.put_candle(s, self.c(t, p, hi, lo))

    @staticmethod
    def c(t, p, hi=None, lo=None):
        return {"ts": t, "open": p, "high": hi or p, "low": lo or p, "close": p}

    def fetch(self, leg, lo, hi):
        self.asked += 1
        if self.down:
            raise ConnectionError("no route")
        return [c for c in self.kc.get(leg["symbol"], []) if lo <= c["ts"] <= hi]

    def live(self, k, p=160.0, h=4.5, spot=True):
        t = self.ch.now = self.at(k)
        self.bar(SELL, t, p)
        self.bar(HEDGE, t, h)
        self.co.on_minute(t, self.c(t, 22560.0) if spot else None, self.ch)

    def dead(self, a, b):
        for k in range(a, b):
            self.ch.now = self.at(k)
            self.co.on_minute(self.at(k), None, self.ch)

    def gap(self, a, b, at=None, hi=None, lo=None, hedge=4.5):
        """Kite's candles of minutes a..b-1; minute `at` spikes."""
        self.kc = {SELL: [self.c(self.at(k), 160.0, *((hi, lo) if k == at else (None, None))) for k in range(a, b)],
                   HEDGE: [self.c(self.at(k), hedge) for k in range(a, b)]}

    def rows(self):
        return sqlite3.connect(self.db).execute("SELECT status, exit_ts, exit_price, exit_reason FROM tma2_trades "
                                                "ORDER BY id").fetchall()


def t_tma_stop_in_gap():
    d = Day()
    check("TMA: a spread is open and no candles were asked for", d.m.group is not None and d.asked == 0)
    d.gap(4, 24, at=9, hi=185.0, hedge=3.0)
    d.dead(4, 24)
    d.live(24)
    r = d.rows()
    check("TMA: a stop crossed inside the gap is booked at its own minute and price",
          d.m.group is None and r[0] == ("CLOSED", d.at(9), 179.2, "SL"), str(r))
    check("TMA: the hedge is sold at its price of that minute", r[1][1:3] == (d.at(9), 3.0), str(r))


def t_tma_target_and_order():
    d = Day()
    d.gap(4, 24, at=7, lo=9.0)
    d.kc[SELL][10] = d.c(d.at(14), 160.0, 190.0)
    d.dead(4, 24)
    d.live(24)
    check("TMA: the target came before the stop, so the target is booked",
          d.rows()[0][1:] == (d.at(7), 10.0, "TP"), str(d.rows()))


def t_tma_xover_in_gap():
    d = Day()
    d.gap(4, 24, at=15, hi=190.0)
    d.dead(4, 24)
    d.sig.xover = d.at(12)
    d.live(24)
    check("TMA: a crossover inside the gap comes before a later stop", d.rows()[0][1:] == (d.at(12), 160.0, "XOVER"),
          str(d.rows()))


def t_tma_nothing_due():
    d = Day()
    d.gap(4, 24)
    d.dead(4, 24)
    d.live(24)
    n = d.asked
    d.live(25)
    check("TMA: nothing due in the gap: the trade stays open, Kite is asked once",
          d.m.group is not None and n == 1 and d.asked == 1, f"{n} {d.asked}")
    d.live(26, p=181.0)
    check("TMA: … and the stop works as before afterwards", d.rows()[0][1:] == (d.at(26), 181.0, "SL"), str(d.rows()))


def t_tma_quiet_minute():
    d = Day()
    d.gap(3, 4)                      # Kite has 09:29 and, rightly, nothing for 09:30: nobody traded
    d.dead(4, 5)
    d.live(5, p=181.0)
    check("TMA: a minute without trades delays nothing and warns nobody", d.rows()[0][1:] == (d.at(5), 181.0, "SL")
          and not any(c == "TMA_GAP_UNCHECKED" for c, _ in E.ALERTS), f"{d.rows()} {E.ALERTS}")


def t_tma_sleep_without_minutes():
    d = Day()
    d.gap(4, 24, at=9, hi=185.0)
    d.live(24)                       # the computer slept: on_minute was not even called in between
    check("TMA: a gap from sleep is caught up too", d.rows()[0][1:] == (d.at(9), 179.2, "SL"), str(d.rows()))


def t_tma_waits_for_kite():
    d = Day()
    d.gap(4, 27, at=9, hi=185.0)
    d.dead(4, 24)
    d.down = True
    d.live(24)
    check("TMA: Kite not back: the trade is not decided yet", d.m.group is not None)
    d.down, d.rec.ok = False, False
    d.live(25)
    check("TMA: indicators not rebuilt: still waiting", d.m.group is not None)
    d.rec.ok = True
    d.live(26)
    check("TMA: both back: booked at its own minute", d.rows()[0][1:] == (d.at(9), 179.2, "SL"), str(d.rows()))


def t_tma_gives_up():
    d = Day()
    d.dead(4, 24)
    d.down = True
    for k in range(24, 28):
        d.live(k)
    d.live(28, p=182.0)
    check("TMA: Kite stays away: after 5 minutes the candles seen since decide, and it is said",
          d.rows()[0][1:] == (d.at(28), 182.0, "SL") and any(c == "TMA_GAP_UNCHECKED" for c, _ in E.ALERTS),
          f"{d.rows()} {E.ALERTS}")


def t_tma_live_untouched():
    d = Day(mode="LIVE")
    check("TMA LIVE: open", d.m.group is not None and d.m.group["mode"] == "LIVE")
    d.gap(4, 24, at=9, hi=185.0)
    ev = len(d.kite.events)
    d.dead(4, 24)
    d.live(24)
    check("TMA LIVE: the gap books nothing and places nothing (the broker's stop owns it)",
          d.m.group is not None and d.asked == 0 and len(d.kite.events) == ev, str(d.kite.events[ev:]))


# ── Tigris ──────────────────────────────────────────────────────────
class KiteMinutes:
    def __init__(self):
        self.px, self.down, self.calls = {}, False, []

    def historical_data(self, token, a, b, interval):
        self.calls.append((token, a, b))
        if self.down:
            raise ConnectionError("no route")
        lo, hi = (int(datetime.fromisoformat(x).replace(tzinfo=T.TM.IST).timestamp()) for x in (a, b))
        return [{"date": datetime.fromtimestamp(t, T.TM.IST), "open": p, "high": p, "low": p, "close": p}
                for t, p in sorted(self.px.get(token, {}).items()) if lo <= t <= hi]


def tigris(mode="PAPER"):
    m, kite, _ = T.setup()
    run_migrations(DB.get_conn())
    T.TM.insert_paper_trade = T.V2M.insert_paper_trade = REAL_INSERT
    T.TM.close_paper_trade = REAL_CLOSE
    clock = [1_800_000_000.0]
    m._clock = lambda: clock[0]
    PR.time.time = T.TM.time.time = lambda: clock[0]
    if PPR._path().exists():
        PPR._path().unlink()
    ok = m.enter_day(T.chain(), mode=mode)
    check(f"TSG {mode}: day open", ok and len(m._core.open_ids()) == 4)
    m.refresh_display()
    return m, kite, clock


def paper():
    return {r[0]: r[1:] for r in DB.get_conn().execute(
        "SELECT trade_class, exit_price, net_pnl, exit_reason, exit_time, state, total_charges, pnl_value FROM paper_trades")}


def t_tsg_fresh_close():
    m, kite, clock = tigris()
    clock[0] += 4
    m.square_off_all("EOD")
    check("TSG: a close on fresh prices queues nothing and warns nobody",
          not PPR.pending("TSG_V2") and not any(c == "TSG_OLD_PRICE" for c, _ in T.ALERTS), str(T.ALERTS))


def t_tsg_quote_back_at_close():
    m, kite, clock = tigris()
    clock[0] += 900
    kite.set_px(T.CE2, 40.0)
    m.square_off_all("EOD")
    check("TSG: old marks, but Kite answers at the close: that price is used, nothing queued",
          m._core.legs["L1"].exit_price == 40.0 and not PPR.pending("TSG_V2"))


def t_tsg_outage_and_repair():
    m, kite, clock = tigris()
    m._quote_fn = lambda syms: {}
    clock[0] += 960
    m.square_off_all("EOD")
    exit_min = int(clock[0]) // 60 * 60
    a = paper()
    check("TSG: outage at the close: closed at the last price seen, warned, all four queued",
          a["L1"][0] == 84.0 and a["L1"][4] == "CLOSED" and len(json.loads(PPR._path().read_text())) == 4
          and sum(c == "TSG_OLD_PRICE" for c, _ in T.ALERTS) == 1, f"{a} {T.ALERTS}")
    k = KiteMinutes()
    tok = {l.leg_id: 1000 + int(l.symbol[10:15]) for l in m._core.legs.values()}
    real = {"L1": 45.0, "L2": 159.0, "L3": 2.0, "L4": 4.8}          # L4: the old price was right
    for lid, p in real.items():
        k.px[tok[lid]] = {exit_min - 120: 1.0, exit_min - 60: p, exit_min: 999.0}
    clock[0] = exit_min + 60
    check("TSG: not before Kite can have the exit's minute", m.repair_paper_closes(k) == 0 and not k.calls)
    clock[0], k.down = exit_min + 7200, True
    check("TSG: Kite away: nothing changes, all stay queued", m.repair_paper_closes(k) == 0 and paper() == a
          and PPR.pending("TSG_V2"))
    k.down = False
    check("TSG: another strategy's pass touches none of it", PPR.run("TSG_V1", k, now=clock[0]) == [] and paper() == a)
    before = m._core.realized
    m.repair_paper_closes(k)
    b = paper()
    check("TSG: corrected to the close of the last minute before the exit", {x: b[x][0] for x in b} == real, str(b))
    check("TSG: reason and time of the exit stay", all(b[x][2:5] == a[x][2:5] for x in a), str(b))
    check("TSG: net = gross − charges, on the new price", all(abs(r[6] - r[5] - r[1]) < 0.01 for r in b.values())
          and abs(b["L1"][6] - (84 - 45) * 65) < 0.01, str(b))
    want = sum(b[x][6] - a[x][6] for x in a)
    check("TSG: the panel's day total follows", abs(m._core.realized - before - want) < 0.01
          and m._core.legs["L1"].exit_price == 45.0, f"{m._core.realized} {before} {want}")
    check("TSG: the queue is empty, a second pass does nothing", not PPR.pending("TSG_V2") and m.repair_paper_closes(k) == 0
          and paper() == b)


def t_tsg_row_corrected_by_hand():
    m, kite, clock = tigris()
    m._quote_fn = lambda syms: {}
    clock[0] += 960
    m.square_off_all("EOD")
    c = DB.get_conn()
    c.execute("UPDATE paper_trades SET exit_price=50 WHERE trade_class='L1'")
    c.commit()
    k, em = KiteMinutes(), int(clock[0]) // 60 * 60
    k.px = {1000 + int(l.symbol[10:15]): {em - 60: 77.0} for l in m._core.legs.values()}
    clock[0] += 600
    m.repair_paper_closes(k)
    check("TSG: a row corrected by hand meanwhile is left alone", paper()["L1"][0] == 50 and paper()["L2"][0] == 77.0)


def t_tsg_gives_up():
    m, kite, clock = tigris()
    m._quote_fn = lambda syms: {}
    clock[0] += 960
    m.square_off_all("EOD")
    a = paper()
    clock[0] += 8 * 86400
    m.repair_paper_closes(KiteMinutes())
    check("TSG: no candles in 7 days: given up, the row stays", not PPR.pending("TSG_V2") and paper() == a)


def t_tsg_engine_calls_it():
    m, kite, clock = tigris()
    m._quote_fn = lambda syms: {}
    clock[0] += 960
    m.square_off_all("EOD")
    k, em = KiteMinutes(), int(clock[0]) // 60 * 60
    k.px = {1000 + int(l.symbol[10:15]): {em - 60: 77.0} for l in m._core.legs.values()}
    e = object.__new__(TE.TsgEngine)
    e.sid, e.tag, e.gm = "TSG_V2", "TSG2", m
    e.broker = type("B", (), {"get_data_kite": lambda s: k})()
    clock[0] += 600
    e._repair_paper()
    check("TSG: the engine loop runs the repair, on any day", paper()["L1"][0] == 77.0)


def t_live_row_never_repriced():
    m, kite, clock = tigris()
    c = DB.get_conn()
    c.execute("UPDATE paper_trades SET trade_mode='LIVE', state='CLOSED', exit_price=10 WHERE trade_class='L1'")
    c.commit()
    pid = c.execute("SELECT paper_trade_id FROM paper_trades WHERE trade_class='L1'").fetchone()[0]
    check("A LIVE row is never repriced", PR.reprice_closed_paper_trade(pid, 10, 20) is None and paper()["L1"][0] == 10)


ALL = [t_tma_stop_in_gap, t_tma_target_and_order, t_tma_xover_in_gap, t_tma_nothing_due, t_tma_quiet_minute, t_tma_sleep_without_minutes,
       t_tma_waits_for_kite, t_tma_gives_up, t_tma_live_untouched, t_tsg_fresh_close, t_tsg_quote_back_at_close,
       t_tsg_outage_and_repair, t_tsg_row_corrected_by_hand, t_tsg_gives_up, t_tsg_engine_calls_it,
       t_live_row_never_repriced]

if __name__ == "__main__":
    for t in ALL:
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(f"{t.__name__} raised {e!r}", False)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES: {FAILS}")
        sys.exit(1)
    print(f"\nALL OUTAGE CATCH-UP CHECKS PASSED ({len(ALL)} scenarios)")
'''
NEW["backend/app/engine/test_outage_catchup.py"] = TEST_ENGINE

TARGETS = list(dict.fromkeys(p for p, _, _ in EDITS))


def die(msg):
    sys.exit(f"STOP: {msg}")


def write(path: Path, text: str):
    fd, tmp = tempfile.mkstemp(dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    if path.exists():
        shutil.copymode(path, tmp)
    else:
        os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def copies(rel):
    """the desktop build copy, when that tree exists"""
    c = COPY / rel
    return [c] if c.parent.is_dir() else []


def rollback():
    for rel in TARGETS:
        for p in [ROOT / rel] + copies(rel):
            b = p.with_name(p.name + BAK)
            if b.exists():
                os.replace(b, p)
                print("restored", p.relative_to(ROOT))
    for rel in NEW:
        for p in [ROOT / rel] + copies(rel):
            if p.exists() and FENCE in p.read_text(encoding="utf-8"):
                p.unlink()
                print("removed ", p.relative_to(ROOT))


def main():
    args = sys.argv[1:]
    if args not in ([], ["--rollback"]):
        die(f"unknown option {args}; only --rollback exists")
    if not (ROOT / "backend/app/main.py").exists() and not (ROOT / "REPO_MAP.md").exists():
        die("run this from the repo root")
    if args:
        return rollback()
    src = {rel: (ROOT / rel).read_text(encoding="utf-8") for rel in TARGETS}
    on = [rel for rel in TARGETS if FENCE in src[rel]]
    if len(on) == len(TARGETS):
        return print("already applied, nothing to do")
    if on:
        die(f"half applied: {on}. Run --rollback first")
    dirty = subprocess.run(["git", "status", "--porcelain", "--", *TARGETS, *NEW], cwd=ROOT, capture_output=True,
                           text=True, check=True).stdout.strip()
    if dirty:
        die("these files have uncommitted changes:\n" + dirty)
    for rel in TARGETS:
        if PARENT[rel] not in src[rel]:
            die(f"{rel}: parent {PARENT[rel]} is missing")
    out = dict(src)
    for rel, old, new in EDITS:
        if out[rel].count(old) != 1:
            die(f"{rel}: anchor found {out[rel].count(old)} times:\n{old[:200]}")
        out[rel] = out[rel].replace(old, new)
    out.update(NEW)
    for rel, text in out.items():
        compile(text, rel, "exec")
    for rel, text in out.items():
        for p in [ROOT / rel] + copies(rel):
            if p.exists() and rel in src:
                if p.read_text(encoding="utf-8") != src[rel]:
                    print("note: the build copy differs and is replaced:", p.relative_to(ROOT))
                shutil.copy2(p, p.with_name(p.name + BAK))
            write(p, text)
            print("wrote   ", p.relative_to(ROOT))
    print("done:", FENCE)


if __name__ == "__main__":
    main()
