# backend/app/engine/snx_v1/sphinx_stop.py
#
# ── SNX_BROKER_STOP_20261229 ── (TD-418) the stop of a real trade of SNX_V1 "Sphinx" and BB_V3 "Beacon" as an order at Zerodha: a GTT that sells the option when
# it trades at the stop. It works while the app, its computer or the internet is down. A trade without a stop by design (sl None: Sphinx's evening and
# weekend trades, Beacon's weekend call) gets none, and a PAPER trade never does.
#
# What holds:
#   * THE LEVEL is the stop of the true average price, on the tick; the order's limit is 5% under it (as Timberwolf's), so that it fills in a fast fall.
#   * ONE at a time, for exactly the units held. More units came in: the old one is taken off, that is confirmed, and a new one is placed.
#   * WRITTEN DOWN (state/<sid>_stop.json, and trades.sl_order_id, where KILL looks) before it is sent, and its number as soon as it is there. After a lost
#     answer or a restart Zerodha's list is searched for it before another one is placed.
#   * NEVER TWO SALES. Every sale of the app, whatever the reason, goes through _stop_off() first: it goes on when the GTT is gone, or when it has fired: then
#     the order it sent becomes the app's own sale (pos.sale), and _settle_sale() drives it until it is sold and books it at its fill.
#   * THE APP'S OWN STOP (a price every 2 seconds) stays. At the stop it looks at the GTT: fired → its order is taken over. Still active → Zerodha gets one more
#     look, 2 seconds later; then the GTT is taken off and the app sells.
#   * NEVER FOR EVER. A GTT that can neither be taken off nor read holds a sale up for STUCK_S (at the stop for LAG_S); when the list of orders cannot be read either, for BLIND_S.
#     Then the app sells, says so, and goes on taking the GTT off (GttKillList). A fault in this file lets the sale go on.
#   * A GTT that cannot be placed, or is gone at Zerodha, is said, and tried again. No GTT outlives its trade: one whose trade is over is taken off until it is gone.
# Mixed into SphinxOrders; the engines know nothing of it: the manager calls it at the buy, once a second (follow) and at every sale.
from __future__ import annotations

import json
from typing import List, Optional, Tuple

from app.engine.snx_v1.sphinx_feed import day_start, minute_of_day

try:
    from app.event_bus.audit_logger import write_audit_log
except ImportError:                                        # standalone tests

    def write_audit_log(msg):                              # type: ignore
        print(msg)

GTT_NEEDS = ("place_gtt_sl_only_long", "cancel_gtt_verified", "gtt_last_state", "get_gtts_or_none")
BUFFER = 1.05                      # the limit of the GTT's order: the stop / 1.05
LOOK_S = 10.0                      # the GTT of an open trade is looked at this often
GRACE_S = 2.0                      # at the stop, and Zerodha still shows it active: so long until the app looks again and then sells by itself
FIRED_S = 10.0                     # it has fired: its order is in Zerodha's list by then, or there is none
STUCK_S, BLIND_S = 15.0, 45.0      # it can be neither taken off nor seen to have fired: so long a sale waits; and when the list of orders cannot be read
MISSING_S = 30.0                   # a new GTT may be missing in Zerodha's list for so long
LAG_S = 30.0                       # the list of positions may be so far behind the list of orders
LEFT_S = 25.0                      # one whose trade is over is taken off again this often
RETRY_S = (5.0, 60.0)              # a GTT that was not placed: tried again after 5, 10, 20 … 60 s
NEAR = (0.005, 0.10)               # so near to the stop (half a percent, 10 paise) none is placed: Zerodha refuses it (0.25%, 9 paise), and the app's own stop is about to act
LOOK_SOON_S = 5.0                  # one that was sent and never answered is looked for this often
GHOST_S = (180.0, 900.0)           # one that never came is looked for so long after it was sent: it may come late; ── SAME_STRIKE_20270101 ── (DEF-442) and then every 25 seconds up to a quarter of an hour (WAS given up after 3 minutes: fired later, it sells what another strategy holds)
LOST_N = 3                         # so often it was gone (somebody deletes it in Kite?): not placed again
OPENS = 9 * 60 + 15
DEAD = ("cancelled", "deleted", "disabled", "expired", "rejected")


class SphinxStop:
    """Needs of the manager: executor, clock, pos, close_trade, _alert, _page, alert_once, _busy; of SphinxOrders: _write_note, _note_file, _keep_sale, _known,
    _listed, _held, _by_orders, _works, _sure_no, _wait."""

    def _stop_init(self) -> None:
        self.stop: Optional[dict] = None                   # the GTT of the open trade: symbol, sig_ts, id (None = sent, no answer yet), units, px, sent
        self._stop_at = self._left_at = -1e9               # when it is looked at next; when those of closed trades were taken off last
        self._stop_n, self._stop_said = 0, False           # tries that failed in a row for this trade; the user was told
        self._place_at = self._ghost_at = -1e9
        self._stop_trade = None                     # when one may be placed again; the trade these numbers are for
        self._ghosts: List[dict] = []                      # sent, never answered, not found, and the trade went on without them
        self._left = None                                  # GttKillList: GTTs without a trade

    # ── small things ──
    @staticmethod
    def _trigger(px: float) -> float:
        return round(round(float(px) / 0.05) * 0.05, 2)    # (as place_gtt_sl_only_long rounds it)

    @staticmethod
    def _for(s: Optional[dict], p) -> bool:
        return s is not None and p is not None and p.mode == "LIVE" and s["symbol"] == p.symbol and s["sig_ts"] == int(p.sig_ts or 0)

    def stop_at_zerodha(self) -> bool:
        """Does the open trade have its stop order at Zerodha, as far as the app knows? (still_working.py)"""
        return self._for(self.stop, self.pos) and bool(self.stop.get("id"))

    def _stops_work(self) -> bool:
        ex = self.executor
        if ex is None or any(not callable(getattr(ex, m, None)) for m in GTT_NEEDS):
            return False
        from app.execution import broker_truth as BT
        if str(getattr(ex, "broker", "ZERODHA")).upper() != "ZERODHA" or BT.is_angel(ex):
            self.alert_once(f"nogtt{self.pos.symbol}", "GTT_FAIL", f"{self.pos.symbol}: the app places stop orders at Zerodha only. It watches the stop itself every 2 seconds, "
                            "so keep it running.", "error")
            return False
        return True

    def _read_gtts(self) -> Optional[List[dict]]:
        from app.execution import broker_truth as BT
        return BT.read_gtts(self.executor)

    @staticmethod
    def _state(row: Optional[dict]) -> str:
        return "missing" if row is None else str(row.get("status") or "unknown").lower()

    @staticmethod
    def _same(g: dict, symbol: str, units: int, px: float, states=("active",)) -> bool:
        """A GTT that sells so many units of the option at this level, with the app's own limit, and has no second level (a target)."""
        c, o = g.get("condition") or {}, g.get("orders") or []
        at = c.get("trigger_values") or []
        return (str(g.get("status") or "").lower() in states and c.get("tradingsymbol") == symbol and len(at) == 1 == len(o) and abs(float(at[0]) - px) < 0.051
                and str(o[0].get("transaction_type") or "").upper() == "SELL" and int(o[0].get("quantity") or 0) == units
                and abs(float(o[0].get("price") or 0) - px / BUFFER) < 0.051)

    def _find(self, rows: Optional[List[dict]], s: dict) -> Optional[dict]:
        """Its line in Zerodha's list. One that was sent and never answered is found by what it is."""
        if s.get("id"):
            return next((g for g in rows or [] if str(g.get("id")) == s["id"]), None)
        left = set(self._stops_left().ids())
        mine = [g for g in rows or [] if str(g.get("id")) not in left and self._same(g, s["symbol"], s["units"], s["px"], ("active", "triggered"))]
        row = next((g for g in mine if self._state(g) == "active"), None) or next((g for g in mine if (self._when(g.get("created_at")) or 0) >= s["sent"] - 5), None)
        if row is not None:
            self._has_id(s, row)
        return row

    @staticmethod
    def _when(v) -> Optional[int]:
        from app.execution.fill_pick import order_ts
        return order_ts({"order_timestamp": v}) if v else None

    def _has_id(self, s: dict, row: dict) -> None:
        from app.execution import order_notes as ON
        s["id"] = str(row.get("id"))
        self._write_note(s, "stop")
        self._stop_row(s, s["id"])
        ex = self.executor
        if callable(getattr(ex, "keep_gtt", None)):
            ex.keep_gtt(s["id"])                           # (its watch over lost answers would take it off as nobody's)
        ON.adopt_gtt(self.SID, s["id"], s["symbol"], ex)
        write_audit_log(f"[{self.TAG}][STOP] {s['symbol']}: its stop order is at Zerodha: GTT {s['id']}, {s['units']} units at {s['px']}")

    def _stop_row(self, s: dict, gid: Optional[str]) -> None:
        """Its number in the trade book: KILL and the pages read it there."""
        try:
            from app.db import live_rows
            from app.db.sqlite import get_conn
            if self._for(s, self.pos) and self.pos.row_id:
                live_rows.set_stop(get_conn(), self.pos.row_id, gid)
        except Exception as e:
            write_audit_log(f"[{self.TAG}][STOP] its number is not in the trade book: {e!r}")

    # ── over a restart ──
    def _stop_of_before(self) -> None:
        """A new day, or the app has just started: the note of the last run."""
        if self.stop is not None:
            return
        f = self._note_file("stop")
        try:
            d = json.loads(f.read_text())
            self.stop = dict(d, symbol=str(d["symbol"]), sig_ts=int(d["sig_ts"]), id=str(d["id"]) if d.get("id") else None, units=int(d["units"]), px=float(d["px"]),
                             sent=float(d["sent"]))
        except FileNotFoundError:
            pass
        except Exception as e:                             # (the trade book has the number too)
            write_audit_log(f"[{self.TAG}][STOP] its note cannot be read: {e!r}")

    def _stop_back(self, p) -> None:
        """An open trade was taken up after a restart: its stop order is looked at now. When it has sold the option meanwhile, that is booked."""
        with self._busy():
            if p.mode == "LIVE" and p.sl and self.stop is None and p.row_id:
                try:
                    from app.db import live_rows
                    from app.db.sqlite import get_conn
                    gid = live_rows.get_stop(get_conn(), p.row_id)
                    if gid:
                        self.stop = {"symbol": p.symbol, "sig_ts": int(p.sig_ts or 0), "id": gid, "units": p.qty, "px": self._trigger(p.sl), "sent": float(p.entry_ts)}
                except Exception as e:
                    write_audit_log(f"[{self.TAG}][STOP] its number cannot be read in the trade book: {e!r}")
            self._tend_stop(True)

    def _stop_of_row(self, r: dict) -> None:
        """A row that is closed without a sale: the stop order whose number stands in it is taken off."""
        try:
            from app.db import live_rows
            from app.db.sqlite import get_conn
            gid = live_rows.get_stop(get_conn(), r.get("paper_trade_id")) if str(r.get("trade_mode") or "").upper() == "LIVE" else None
            if gid and gid != (self.stop or {}).get("id"):      # (that one goes by itself, _tend)
                self._stops_left().add(gid, str(r.get("symbol")), "its row was closed")
        except Exception as e:
            write_audit_log(f"[{self.TAG}][STOP] {r.get('symbol')}: its stop order's number cannot be read: {e!r}")

    # ── once a second, and right after a buy ──
    def _tend_stop(self, now: bool = False) -> None:
        try:
            self._tend(now)
        except Exception as e:                             # (the app's own stop goes on)
            self._stop_at = self.clock() + LOOK_S
            write_audit_log(f"[{self.TAG}][STOP][ERR] {e!r}")

    def _tend(self, now: bool) -> None:
        t, p = self.clock(), self.pos
        self._look_for_ghosts(t)
        self._take_left_off(t)
        key = p and (p.symbol, p.sig_ts, p.row_id)
        if key != self._stop_trade:
            self._stop_trade, self._stop_n, self._stop_said, self._place_at = key, 0, False, -1e9
        if self.stop is not None and not self._for(self.stop, p):
            if t < self._stop_at and not now:
                return
            self._stop_at = t + LOOK_S
            self._leave(self.stop, "its trade is closed")
            if self.stop is not None:                      # (sent without an answer, and the list cannot be read: first it has to be known)
                if p is not None and p.mode == "LIVE" and p.sl and not p.carried and not p.leaving and t >= self._place_at:
                    self._not_placed(p, t, "Zerodha's list of GTT orders cannot be read, and an earlier one may still be there")
                return
            now = True
        if p is None or p.mode != "LIVE" or not p.sl or p.leaving or p.sale or (t < self._stop_at and not now) or not self._stops_work():
            return
        s, units, px = self.stop, self._to_cover(p, t), self._trigger(p.sl)
        if s is None:
            if units <= 0 and p.stop_tried:                # ── EMBER_F_20270101 ──
                self._bare(p)
            return self._place(p, units, px, t)
        self._stop_at = t + (LOOK_S if s["id"] else LOOK_SOON_S)
        rows = self._read_gtts()
        if rows is None:                                   # nothing is known, nothing is done
            if not s["id"] and t >= self._place_at:
                self._not_placed(p, t, "no answer, and Zerodha's list of GTT orders cannot be read")
            return
        row = self._find(rows, s)
        if row is None and not s["id"] and self._its_order(p, s)[1] is None:
            return self._place(p, units, px, t)
        st, order = self._state(row), None
        if st == "missing":
            s["miss"] = s.get("miss", 0) + 1
            if s["miss"] < 2 or t - s["sent"] < MISSING_S:
                return
            order = self._its_order(p, s)[1]
        elif st not in ("triggered",) + DEAD:
            s["miss"] = 0
            for g in rows:                                 # a second one of the same kind (sent twice, after a lost answer) would sell once more
                if str(g.get("id")) != s["id"] and self._same(g, s["symbol"], s["units"], s["px"]):
                    self._stops_left().add(str(g.get("id")), s["symbol"], "sent twice")
                    self._left_at = -1e9
            if (units, px) == (s["units"], s["px"]):
                return
            st, row = self._take_off(p, s)                 # it covers something else than what is held
            if st in ("there", "blind"):                   # it is still there, or nobody can say: no second one beside it
                s["stuck"] = s.get("stuck", 0) + 1
                if s["stuck"] == 3:
                    self._alert("GTT_FAIL", f"{p.symbol}: its stop order at Zerodha is for {s['units']} units, the trade has {units}, and Zerodha does not let the app replace it. The app "
                                "watches the stop itself every 2 seconds, so keep it running, and goes on trying.", "critical")
                return
        if st in ("triggered", "fired") or order:
            if minute_of_day(int(t)) < OPENS:              # (on an earlier day: the holdings tell from 09:15 on what it sold)
                return
            self._stop_at = t + 1.0
            if self._fired(p, s, row):
                self.close_trade(reason="SL")
            return
        self._stop_gone(s)
        if units <= 0:                                     # ── EMBER_F_20270101 ── (TD-438) first: WAS after the next question, so a stop order that the user took off with the option was promised again
            self._bare(p)
        elif st != "gone":
            p.stop_lost = p.stop_lost + 1
            self._stop_said = True
            self._alert("GTT_FAIL", f"{p.symbol}: its stop order is gone at Zerodha ({st}). The app watches the stop itself every 2 seconds, so keep it running" + (
                ", and places the order again." if p.stop_lost < LOST_N else f". It was gone {p.stop_lost} times, so it is not placed again."), "critical" if p.stop_lost >= LOST_N else "error")
        self._place(p, units, px, t)

    def _bare(self, p) -> None:
        self.alert_once(f"bare{p.symbol}{p.sig_ts}", "SNX_NOT_THERE", f"{p.symbol}: Zerodha shows no units of this trade any more, so it has no stop order there: that would "
                        "open a new position. The app books the trade as closed when its exit comes.", "error")

    def _to_cover(self, p, t: float) -> int:
        """The units the stop order has to sell: those of the trade. Fewer only when Zerodha's positions and its orders of today both say that some were sold outside
        the app: a GTT for units that are not there opens a new position."""
        n = p.qty - p.sold_units
        if p.carried or t - p.booked_at < LAG_S:
            return n
        held, theirs = self._held(p.symbol), self._theirs(p.symbol) or 0      # ── EMBER_F_20270101 ── (TD-438) another strategy's units of the same option are not this trade's
        if held is None or held >= n + theirs:
            return n
        told = self._by_orders(p)
        return n if told is None or told >= n + theirs else max(held - theirs, told - theirs, 0)

    def _place(self, p, units: int, px: float, t: float) -> None:
        if t < self._place_at:                             # (tried a moment ago)
            return
        self._stop_at = t + LOOK_S
        if p.carried or units <= 0 or p.stop_lost >= LOST_N:      # (a day trade of yesterday is sold in the first minutes)
            return
        if p.priced and p.mark <= p.sl + max(p.sl * NEAR[0], NEAR[1]):
            self._stop_at = t + 2.0
            return
        s = {"symbol": p.symbol, "sig_ts": int(p.sig_ts or 0), "id": None, "units": units, "px": px, "sent": t}
        if (p.resumed or p.stop_tried) and self._hand_sales(True):      # ── SAME_STRIKE_20270101 ── (DEF-440) sold by hand meanwhile? Then the units in the account may be another strategy's, and this order would sell them
            self._stop_at = self.clock() + 2.0
            return
        if p.resumed or p.stop_tried:   # one may be there already
            rows = self._read_gtts()
            if rows is None:
                return self._not_placed(p, t, "Zerodha's list of GTT orders cannot be read")
            old = self.stop
            for x in ([old] if old is not None and not old["id"] else []) + [s]:
                if self._find(rows, x) is not None:
                    self.stop = x
                    if self._state(self._find(rows, x)) != "active":      # (it has fired already: looked at in a second)
                        self._stop_at = t + 1.0
                        return
                    return self._in_place(p)
        if self.stop is not None and not self.stop["id"] and self.stop not in self._ghosts:      # ── SAME_STRIKE_20270101 ── (DEF-442) the one before had no answer: should it come after this trade is over, it has to go too
            self._ghosts.append(self.stop)
        p.stop_tried, self.stop = True, s
        self._write_note(s, "stop")
        try:
            gid = self.executor.place_gtt_sl_only_long(p.symbol, units, px, limit_buffer=BUFFER)
            if not gid:
                raise RuntimeError("no number came back")
        except Exception as e:
            if self._sure_no(e) or str(e).startswith(("Invalid SL-GTT", "SL_GTT_LONG", "INVALID_QTY", "BROKER_NOT_READY")):
                self.stop = None
                self._write_note(None, "stop")
            return self._not_placed(p, t, repr(e))
        s["id"] = str(gid)
        self._write_note(s, "stop")
        self._stop_row(s, s["id"])
        write_audit_log(f"[{self.TAG}][STOP] {p.symbol}: stop order placed at Zerodha: GTT {gid}, {units} units at {px}")
        self._in_place(p)

    def _in_place(self, p) -> None:
        self._stop_n, self._stop_at = 0, self.clock() + LOOK_S
        if self._stop_said:
            self._stop_said = False
            say = f"{p.symbol}: its stop order is at Zerodha now ({self.stop['px']:,.2f})."
            self._alert("SNX_STOP_BACK", say, "info")
            if "GTT_FAIL" in self._paged:                  # (the phone was told that there is none)
                self._paged.pop("GTT_FAIL")
                self._page("SNX_STOP_BACK", say, "info")

    def _not_placed(self, p, t: float, why: str) -> None:
        self._stop_n += 1
        now = self.clock()                                 # (a relay that does not answer takes its time: the app's own stop gets three times as much)
        self._place_at = now + max(min(RETRY_S[1], RETRY_S[0] * 2 ** (self._stop_n - 1)), 3 * (now - t))
        self._stop_at = min(now + LOOK_SOON_S, self._place_at) if self.stop is not None else self._place_at
        write_audit_log(f"[{self.TAG}][STOP] {p.symbol}: not placed, try {self._stop_n} ({why}); again in {self._place_at - now:.0f} s")
        if self._stop_n == 2:
            self._stop_said = True
            self._alert("GTT_FAIL", f"{p.symbol}: its stop order ({self._trigger(p.sl):,.2f}) could not be placed at Zerodha. The app watches the stop itself every 2 seconds, so keep "
                        "it running, and goes on trying to place the order.", "critical", raw=why)

    # ── it is taken off, or it has fired ──
    def _its_order(self, p, s: dict) -> Tuple[bool, Optional[dict]]:
        """(can today's orders be read?, the order the GTT has sent): a sale of its units at its limit that no part of the app has sent. The list of GTTs may be behind."""
        from app.execution import broker_truth as BT
        from app.execution.fill_pick import order_ts
        book, limit = self._listed(), self._trigger(max(0.05, s["px"] / BUFFER))
        if book is None:
            return False, None
        ours = BT.app_order_ids()
        for o in book:
            ts = order_ts(o)
            if (o.get("tradingsymbol") == s["symbol"] and str(o.get("transaction_type") or "").upper() == "SELL" and int(o.get("quantity") or 0) == s["units"]
                    and abs(float(o.get("price") or 0) - limit) < 0.051 and not BT._app_tag(o) and str(o.get("order_id")) not in ours and (ts is None or ts >= s["sent"] - 5)):
                return True, o
        return True, None

    def _take_off(self, p, s: dict) -> Tuple[str, Optional[dict]]:
        """The GTT is to go. -> ("gone" | "fired" | "there": it could not be taken off, or nobody can say | "blind": and the list of orders cannot be read, its line)."""
        rows = self._read_gtts()
        row = self._find(rows, s)
        st = "unreadable" if rows is None else self._state(row)
        if st == "missing" and not s["id"]:                # never arrived, or its order says that it has (one that comes later is taken back by the executor's own watch)
            seen, order = self._its_order(p, s)
            self._holdings_decide(p, s)                    # (nobody can be sure)
            if s not in self._ghosts:
                self._ghosts.append(s)
            return ("fired" if order is not None else "gone" if seen else "blind"), None
        if st == "triggered":
            return "fired", row
        ok = st in DEAD
        if not ok and s["id"]:
            try:
                ok = bool(self.executor.cancel_gtt_verified(s["id"], retries=0))
                if ok and str(self.executor.gtt_last_state(s["id"]) or "").lower() == "triggered":
                    return "fired", self._find(self._read_gtts(), s)
            except Exception as e:
                ok = False
                write_audit_log(f"[{self.TAG}][STOP] {s['symbol']}: GTT {s['id']} not taken off: {e!r}")
        seen, order = self._its_order(p, s)                # it may have fired in this very moment
        if order is not None:
            return "fired", row
        return ("gone" if ok else "there" if seen else "blind"), row

    def _fired(self, p, s: dict, row: Optional[dict]) -> bool:
        """It has fired. Its order becomes the app's sale of this trade. -> go on? False = its order is not listed yet, asked again in a second."""
        from app.execution.fill_pick import order_ts
        t = self.clock()
        first = s.setdefault("fired", t)
        res = [o.get("result") or {} for o in (row or {}).get("orders") or []]
        oid = next((str(i) for i in ((r.get("order_result") or {}).get("order_id") or r.get("order_id") for r in res) if i), None)
        no = next((str((r.get("order_result") or {}).get("rejection_reason") or "refused") for r in res
                   if str((r.get("order_result") or {}).get("status") or "").lower() == "failed"), None)
        seen, order = True, None
        if oid:
            order = next((o for o in self._listed() or [] if str(o.get("order_id")) == oid), None)
        elif not no:
            seen, order = self._its_order(p, s)
        if order is None and not oid:
            if not no and t - first < (FIRED_S if seen else BLIND_S):
                self._wait(1.0)
                return False
            self._alert("GTT_FAIL", f"{p.symbol}: its stop order was triggered at Zerodha, but no order came of it" + (f" ({no})" if no else "") + ". The app sells it now.", "critical")
            if p.leaving not in ("KILL", "MANUAL"):
                p.leaving = "SL"
            if no:
                self._stop_gone(s, fired=True)
            else:
                self._leave(s, "its order was not listed", spent=True)      # (one that comes later is cancelled)
            return True
        oid = oid or str(order.get("order_id"))
        when = order_ts(order or {}) or next((x for x in (order_ts({"order_timestamp": v}) for v in [r.get("timestamp") for r in res] + [(row or {}).get("updated_at")] if v) if x), None)
        when = float(when or (s["sent"] if p.carried else t))
        if p.sale and str(p.sale.get("order")) != oid:     # a sale of the app is out already: this one may not sell as well
            self._leave(s, "a sale of the app is out", spent=True)
            return True
        write_audit_log(f"[{self.TAG}][STOP] {p.symbol}: GTT {s['id']} has fired, its order {oid} ({(order or {}).get('status')}) is the sale of this trade"
                        + (f" (it had to go: {p.leaving})" if p.leaving else ""))
        # ── SAME_STRIKE_20270101 ── (over: units of this very order that were counted as sold by hand, before it was known as this one: not units that were sold twice)
        p.sale = p.sale or {"tag": None, "order": oid, "units": s["units"], "px": s["px"], "sent": when, "over": int((p.counted.get(oid) or [0])[0])}
        p.by_stop = True
        if p.leaving not in ("KILL", "MANUAL"):
            p.leaving = "SL"
        self._keep_sale(p)                                 # first: from here on this note has it
        if day_start(int(when)) == day_start(int(t)):      # (one of an earlier day is no sale of today: these files are read as today's, and Zerodha lists it no more)
            from app.execution import broker_truth as BT
            BT.claim_orders([oid])                         # (KILL may have written it down already, and _known() passes over it then)
            BT.note_order_owner(oid, self.SID, False)
            self._known([order or {"order_id": oid, "tradingsymbol": p.symbol, "quantity": s["units"], "status": ""}], False)
        self._stop_gone(s, fired=True)
        return True

    def _look_for_ghosts(self, t: float) -> None:
        """A GTT that was sent without an answer has come after all: nobody needs it."""
        self._ghosts = [s for s in self._ghosts if not s["id"] and t - s["sent"] < GHOST_S[1] and s is not self.stop]
        if self._ghosts and t - self._ghost_at >= (LOOK_SOON_S if t - self._ghosts[-1]["sent"] < GHOST_S[0] else LEFT_S):
            from app.execution import order_notes as ON
            others = {str(g["id"]) for sid in ON.sids() if sid != self.SID for g in ON.gtts(sid)}      # ── SAME_STRIKE_20270101 ── (one that another strategy has noted as its own is not this one's, whatever it looks like)
            self._ghost_at, rows = t, [g for g in self._read_gtts() or [] if str(g.get("id")) not in others]
            for s in self._ghosts:
                g = next((g for g in rows or [] if str(g.get("id")) != (self.stop or {}).get("id") and self._same(g, s["symbol"], s["units"], s["px"])
                          and (self._when(g.get("created_at")) or 0) >= s["sent"] - 5), None)
                if g is not None and self.stop is not None and not self.stop["id"] and self._same(g, self.stop["symbol"], self.stop["units"], self.stop["px"]):
                    continue                               # (it may be the open trade's: _tend finds out)
                if g is not None:
                    s["id"] = str(g.get("id"))
                    self._stops_left().add(s["id"], s["symbol"], "it came late, its trade is closed")
                    self._left_at = -1e9

    def _stop_gone(self, s: dict, fired: bool = False) -> None:
        self.stop = None
        self._write_note(None, "stop")
        if not fired:
            self._stop_row(s, None)
            if s["id"]:
                from app.execution import order_notes as ON
                ON.gtt_gone(self.SID, s["id"])

    # ── before every sale of the app ──
    def _stop_off(self, p, reason: str) -> bool:
        """-> may the app go on with its sale? The GTT is gone, or has fired and p.sale is the order it sent. False: asked again in a second or two."""
        s = self.stop
        if not self._for(s, p) or s.get("let"):
            if p.let_stop is None or p.sale:
                return True
            try:                                           # it was given up: is the order it sent in the list now?
                order = self._its_order(p, p.let_stop)[1]
                return order is None or self._fired(p, p.let_stop, None)
            except Exception as e:
                write_audit_log(f"[{self.TAG}][STOP][ERR] {p.symbol}: {e!r}")
                return True
        try:
            return self._off(p, s, reason)
        except Exception as e:                             # a fault in here never holds up a sale
            write_audit_log(f"[{self.TAG}][STOP][ERR] {p.symbol}: {e!r}")
            self._let(p, s)
            return True

    def _off(self, p, s: dict, reason: str) -> bool:
        t = self.clock()
        first = s.setdefault("ask", t)
        if reason == "SL" and "fired" not in s and t - first < GRACE_S:      # Zerodha sells at this price by itself, and its list may be a moment behind
            rows = self._read_gtts()
            row = self._find(rows, s)
            if self._state(row) == "active":
                self._wait(GRACE_S / 2)
                return False
        how, row = self._take_off(p, s)
        if how == "fired" or "fired" in s:
            return self._fired(p, s, row)
        if how == "gone":
            write_audit_log(f"[{self.TAG}][STOP] {p.symbol}: GTT {s['id']} is off, the app sells ({reason})")
            self._stop_gone(s)
            return True
        waited = self.clock() - first
        # ── SAME_STRIKE_20270101 ── (DEF-442) in an option that another strategy holds too, a second sale takes its units: there the wait is longer than Zerodha's lists are behind
        if waited < (BLIND_S if how == "blind" or self._theirs(p.symbol, LOOK_S) else LAG_S if reason == "SL" else STUCK_S):      # (at the stop it has probably just fired, and every list is behind)
            self._wait(2.0)
            write_audit_log(f"[{self.TAG}][STOP] {p.symbol}: GTT {s['id']} is not off yet ({how}), its sale ({reason}) waits, {waited:.0f} s so far")
            return False
        self._let(p, s)
        return True

    def _holdings_decide(self, p, s: dict) -> None:
        """This GTT may have sold, and the list of orders may not show it yet: for a minute units that are missing in the holdings are not sold (_sell_live)."""
        s.setdefault("let_at", self.clock())
        p.let_stop = s

    def _orders_behind(self, p) -> bool:
        return p.let_stop is not None and self.clock() - p.let_stop["let_at"] < 2 * LAG_S

    def _old_stop_in_the_way(self, symbol: str) -> bool:
        """A stop order of an earlier trade in this option is still at Zerodha: it would sell the next one too. (One more try to take it off.)"""
        try:
            if symbol in self._stops_left().symbols():
                self._take_left_off(self.clock(), True)
            return symbol in self._stops_left().symbols()
        except Exception as e:
            write_audit_log(f"[{self.TAG}][STOP][ERR] {symbol}: {e!r}")
            return True

    def _let(self, p, s: dict) -> None:
        """It cannot be taken off now, and the sale does not wait any longer."""
        self._alert("GTT_CANCEL_FAIL", f"{p.symbol}: its stop order (GTT) could not be taken off at Zerodha. The app sells the option now and goes on taking it off. If Kite still shows it "
                    "after the sale, delete it there: it would open a new position.", "critical")
        self._holdings_decide(p, s)                        # (it may have sold them)
        self.came.add(p.symbol)                            # (a minus would be the app's own doing)
        try:
            self._leave(s, "it could not be taken off before the sale", retry=False)
        except Exception as e:
            write_audit_log(f"[{self.TAG}][STOP][ERR] {e!r}")
        s["let"] = True                                    # (one without a number stays in the note, and is looked for after the sale)

    # ── a GTT without a trade ──
    def _stops_left(self):
        if self._left is None:
            from app.execution import broker_truth as BT
            self._left = BT.GttKillList(self.SID)
            self._left.trade_open = self._is_its_trade_open      # ── LATE_STOPS_20270102 ── (DEF-501)
        return self._left

    def _is_its_trade_open(self, gid) -> bool:
        """── LATE_STOPS_20270102 ── (DEF-501) This stop order was given up for a sale of the app, and the trade is still open: what it has sold may be its exit."""
        s = getattr(self.pos, "let_stop", None) if self.pos is not None else None
        return bool(s) and str(s.get("id")) == str(gid)

    def _leave(self, s: dict, why: str, spent: bool = False, retry: bool = True) -> None:
        """Nobody needs it any more, and it is taken off until it is gone (over a restart too)."""
        if not s["id"]:
            rows = self._read_gtts()
            if rows is None:
                return
            self._find(rows, s)
        if s["id"] and not self._long_fired(s["id"]):
            self._stops_left().add(s["id"], s["symbol"], why, spent=spent)
        self._stop_gone(s, fired=True)                     # (for KILL it is there until it is seen to be gone)
        if retry:
            self._take_left_off(self.clock(), True)

    def _long_fired(self, gid: str) -> bool:
        """It fired on an earlier day: its order ended that evening, and no list shows it any more. There is nothing left to take off."""
        g = next((g for g in self._read_gtts() or [] if str(g.get("id")) == str(gid)), None)
        at = self._when((g or {}).get("updated_at"))
        return self._state(g) == "triggered" and at is not None and day_start(at) < day_start(int(self.clock()))

    def _take_left_off(self, t: float, now: bool = False) -> None:
        left = self._stops_left()
        if len(left) and self.executor is not None and (now or t - self._left_at >= LEFT_S):
            self._left_at = t
            for gid in left.ids():
                if self._long_fired(gid):
                    left.drop(gid)
            left.retry(self.executor, log=write_audit_log, page=self._left_says, force=True)

    def _left_says(self, msg: str, severity: str = "error") -> None:
        code = "SNX_STOP_GONE" if severity == "warning" else "SNX_STOP_OPEN" if "still OPEN" in msg else "SNX_STOP_LATE" if "has TRIGGERED" in msg else "GTT_CANCEL_FAIL"
        self._alert(code, msg, "warning" if severity == "warning" else "critical", real=True)
