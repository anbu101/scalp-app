# backend/app/engine/tsg/tsg_v2_manager.py
#
# ── TSG_V2_20261216 ── TSG_V2 ("Tigris 2") — manager (live + paper).
# ============================================================================
# TSG_V1's manager (tsg_manager.TsgManager: entry, IV anchors, exits driven to
# a confirmed fill, broker-truth ledger, session file, Telegram) with the
# TSG_V2 day core (tsg_v2_core.TsgV2DayCore) and the mid-day orders it asks
# for:
#   * the bank's re-entered shorts (SELL, highest premium ≤ the leg's cap);
#   * the adjustment BUY after an IV stop / after the basket MTM SL.
# They are placed at the next 1m evaluation, before that minute is judged —
# the backtest's landing order. Picks come from one quote of the day's
# weekly chain (the entry snapshot's symbols). LIVE orders go through the
# same entry path as the 09:16 legs (_place_and_confirm: limit, re-peg,
# cancel + read-back); a failed one is DEAD for the day with an alert and
# nothing else changes (backtest: bank_reentry_fail). A bank re-entry waits
# until the short it replaces is confirmed closed (no two shorts on one
# wing). Kill / manual square-off / EOD stop anything still to land.
# Session: ~/.scalp-app/state/TSG_V2_session.json. Ships PAPER.
# ── TSG_V2_ED2_20261217 ── Edition 2: the wings cost ≤ wing_max_away away from expiry (the
# legs' own cap on expiry day); the buy after the basket SL only on expiry day; the
# noon buy (tsg_v2_core): spot_ref = the NIFTY index at entry (the parity spot when
# the index cannot be read; noon reads the same source), landed in the minute it is
# decided, its resting stop also checked on the ~4 s refresh.
# ============================================================================

import uuid
from datetime import datetime
from typing import Dict, List, Optional

from app.event_bus.audit_logger import write_audit_log
from app.db.paper_trades_repo import insert_paper_trade
from app.execution import broker_truth as _BT
from app.risk import account_guard as _AG            # ── ACCOUNT_GUARD_20261224 ──
from app.services.still_working import beat   # ── STILL_WORKING_20261224 ──

from app.engine.tsg.tsg_live_core import (
    D_ABORTED, D_CLOSED, D_CLOSING, D_IDLE, D_OPEN, D_PARTIAL, D_SKIPPED, L_OPEN,
)
from app.engine.tsg.tsg_manager import TsgManager, _now_ist, _ts
from app.engine.tsg.tsg_v2_core import TsgV2DayCore

STRATEGY_ID = "TSG_V2"


class TsgV2Manager(TsgManager):
    STRATEGY_ID = STRATEGY_ID
    CORE_CLS = TsgV2DayCore
    _TAG = "TSG2"

    # ── rules onto the day's core ──────────────────────────────────────
    def _configure_core(self, core, cfg: dict, lots: int) -> None:
        f = lambda k, d=0.0: abs(float(cfg.get(k, d) or 0))   # noqa: E731
        core.bank_target = f("mtm_bank_per_lot") * max(0, int(lots))
        core.bank_cutoff = str(cfg.get("bank_reentry_cutoff", "14:30") or "14:30")
        core.bank_max = int(cfg.get("bank_max_per_day", 0) or 0)
        core.adj_ce_max = f("adj_buy_ce_max")
        core.adj_pe_max = f("adj_buy_pe_max")
        core.adj_after_iv = bool(cfg.get("adj_after_iv_sl", True))
        core.adj_after_sl = bool(cfg.get("adj_after_mtm_sl", True))
        core.adj_sl_pct = f("adj_sl_pct")
        core.adj_tp_pct = f("adj_tp_pct")
        core.adj_trail_arm_pct = f("adj_trail_arm_pct")
        core.adj_trail_pct = f("adj_trail_giveback_pct", 25)
        core.adj_cutoff = str(cfg.get("adj_cutoff", "") or "")
        core.adj_sl_from = str(cfg.get("adj_sl_from", "") or "").strip()   # ── TSG_V2_ED11_20261216 ──
        # ── TSG_V2_ED2_20261217 ── Edition 2
        core.is_expiry = bool(getattr(self, "_v2_is_expiry", False))
        core.adj_sl_expiry_only = bool(cfg.get("adj_sl_expiry_only", False))
        core.noon_on = bool(cfg.get("noon_buy", False))
        core.noon_time = str(cfg.get("noon_time", "12:00") or "12:00").strip()
        core.noon_move_pct = f("noon_move_pct", 0.25)
        core.noon_cap = f("noon_cap", 120)
        core.noon_stop_pct = f("noon_stop_pct", 40)
        core.noon_be_pct = f("noon_be_pct", 50)
        core.noon_check = str(cfg.get("noon_check", "13:30") or "").strip()
        core.noon_min_mtm = f("noon_min_mtm_per_lot", 2000) * max(0, int(lots))
        core.noon_qty = max(0, int(lots)) * int(getattr(self, "_lot_size", 65) or 65)
        write_audit_log(
            f"[TSG2][RULES] bank ₹{core.bank_target:,.0f} (≤{core.bank_cutoff}) · "
            f"buy CE≤{core.adj_ce_max:g} PE≤{core.adj_pe_max:g} after "
            f"{'IV ' if core.adj_after_iv else ''}{'SL' if core.adj_after_sl else ''}"
            f"{(' from ' + core.adj_sl_from) if (core.adj_after_sl and core.adj_sl_from) else ''} · "
            f"trail {core.adj_trail_arm_pct:g}/{core.adj_trail_pct:g}"
            # ── TSG_V2_ED2_20261217 ──
            + (" · SL buy on expiry day only" if core.adj_sl_expiry_only else "")
            + (" · today is expiry day" if core.is_expiry else "")
            + (f" · noon buy {core.noon_time} ±{core.noon_move_pct:g}% ≤₹{core.noon_cap:g} "
               f"stop {core.noon_stop_pct:g}% BE +{core.noon_be_pct:g}% check {core.noon_check or '-'} "
               f"skip below −₹{core.noon_min_mtm:,.0f}" if core.noon_on else " · noon buy off"))

    # ── TSG_V2_ED2_20261217 ── expiry day or not (set before the base entry runs)
    def _enter_day_impl(self, chain, *, mode: str) -> bool:
        expiry = chain[0] if chain else None
        self._v2_is_expiry = bool(expiry) and str(expiry) == _now_ist().date().isoformat()
        ok = super()._enter_day_impl(chain, mode=mode)
        core = self._core
        if ok and core is not None and core.noon_on and not core.spot_ref:
            s, src = self._index_spot(), "index"
            if not s:
                try:
                    s, src = self._parity_spot((chain[2] if chain and len(chain) > 2 else {}) or {}), "parity"
                except Exception:
                    s = None
            if s:
                core.spot_ref, core.spot_src = float(s), src
                write_audit_log(f"[TSG2][NOON] spot at entry {s:,.2f} ({src})")
            else:
                core.noon_done = "no spot at entry"
                self._alert("TSG_NOON_NO_SPOT", f"{self.STRATEGY_ID}: no NIFTY spot at entry — "
                            "no noon buy today", severity="warning", mode=mode.lower())
            self._persist()
        return ok

    def _legs_cfg(self, cfg: dict) -> List[dict]:
        legs = TsgManager._legs_cfg(cfg)
        cap = abs(float(cfg.get("wing_max_away", 0) or 0))
        if cap > 0 and not getattr(self, "_v2_is_expiry", True):
            legs = [dict(l, premium_max=min(float(l.get("premium_max") or cap), cap))
                    if str(l.get("action", "")).upper() == "BUY" else l for l in legs]
        return legs

    _spot_fn = None

    def attach_spot_fn(self, fn) -> None:
        self._spot_fn = fn

    def _index_spot(self) -> Optional[float]:
        try:
            v = self._spot_fn() if self._spot_fn is not None else None
            return float(v) if v and float(v) > 0 else None
        except Exception as e:
            write_audit_log(f"[TSG2][SPOT_FAIL] {e!r}")
            return None

    def _noon_spot(self, px: Dict[str, float]) -> Optional[float]:
        c = self._core
        return self._parity_spot(px) if c.spot_src == "parity" else self._index_spot()

    def _exit_hm(self) -> str:
        return str(self._cfg().get("exit_time", "15:29") or "15:29")

    # ── the engine keeps calling on_minute while anything is to do ─────
    def has_open_day(self) -> bool:
        with self._lock:
            c = self._core
            if c is None:
                return False
            if c.state in (D_OPEN, D_PARTIAL):
                return True
            if c.state in (D_IDLE, D_SKIPPED, D_ABORTED):
                return False
            return c.busy()

    # ── PER-MINUTE ─────────────────────────────────────────────────────
    def on_minute(self, now: datetime) -> None:
        with self._lock:
            self._recover_entry()          # ── TSG_CRASH_20261224 ── (DEF-245)
            core = self._core
            if self._pending_exits and core is not None:
                self._drain_exits()
            if core is None or core.state in (D_IDLE, D_SKIPPED, D_ABORTED):
                return
            now_hm, exit_hm = now.strftime("%H:%M"), self._exit_hm()
            if core.pending:
                self._land(now_hm, exit_hm)
            if not core.evaluable():
                self._persist()
                return
            syms = [core.legs[i].symbol for i in core.open_ids()]
            syms += [s for s in self._sibling.values() if s]
            px = self._quotes(list(dict.fromkeys(syms)))
            if not px:
                beat(self.STRATEGY_ID, prices_ok=False)   # ── STILL_WORKING_20261224 ──
                return
            marks = {i: px.get(core.legs[i].symbol) for i in core.open_ids()}
            beat(self.STRATEGY_ID, prices_ok=all(marks.values()))   # ── STILL_WORKING_20261224 ──
            spot = self._parity_spot(px)
            ivs: Dict[str, float] = {}
            for lid in ("L1", "L2"):
                leg = core.legs.get(lid)
                if leg is None or leg.state != L_OPEN or not leg.is_short \
                        or leg.iv_threshold is None:
                    continue
                ivs[lid] = self._solve_strike_iv(
                    leg, marks.get(lid), px.get(self._sibling.get(lid) or ""), spot)
                if ivs[lid] is not None:
                    leg.last_iv = ivs[lid]
            _nd0 = core.noon_done                       # ── TSG_V2_ED2_20261217 ──
            _sp = self._noon_spot(px) if core.noon_wants_spot(now_hm) else None
            decisions = core.evaluate_minute_v2(marks, ivs, now_hm, exit_hm, spot=_sp)
            self._persist()
            if core.noon_done != _nd0:
                write_audit_log(f"[TSG2][NOON] {now_hm} {core.noon_done} (spot {_sp} vs {core.spot_ref} "
                                f"{core.spot_src})")
                if not core.noon_done.startswith("DUE"):
                    self._notify(f"{self.STRATEGY_ID} noon buy: none today — {core.noon_done}")
            for reason, ids in decisions:
                ids = [i for i in ids if core.legs[i].state == L_OPEN]
                if ids:
                    write_audit_log(f"[TSG2][{reason}] {ids}")
                    self._execute_exits(ids, reason)
            if any(p.get("kind") == "NOON" for p in core.pending):   # ── TSG_V2_ED2_20261217 ── lands this minute
                self._land(now_hm, exit_hm, only=("NOON",))
            if any(p.get("kind") in ("IV", "SL") for p in core.pending):
                write_audit_log(f"[TSG2][ADJ] queued for {now_hm}+1: "
                                + ", ".join(f"{p['opt_type']}≤{p['cap']:g} after {p['kind']}"
                                            for p in core.pending if p.get("kind") != "BANK"))

    def refresh_display(self) -> None:
        super().refresh_display()
        with self._lock:
            core = self._core
            if core is not None and getattr(core, "_hard_eff", None) is not None:
                core.after_hard_stop(_now_ist().strftime("%H:%M"), self._exit_hm())
                self._persist()
            # ── TSG_V2_ED2_20261217 ── the noon buy's resting stop on the ~4 s refresh
            if core is not None and core.state in (D_OPEN, D_PARTIAL) and core.noon_ids():
                hit = core.noon_stop_hit({})
                if hit:
                    reason, ids = hit
                    ids = [i for i in ids if core.legs[i].state == L_OPEN and i not in self._pending_exits]
                    if ids:
                        l = core.legs[ids[0]]
                        write_audit_log(f"[TSG2][{reason}] {ids} {l.last_mark} ≤ stop {l.stop_px:.2f}")
                        self._execute_exits(ids, reason)
                        self._persist()

    # ── mid-day orders ─────────────────────────────────────────────────
    def _land(self, now_hm: str, exit_hm: str, only: Optional[tuple] = None) -> None:
        try:
            self._land_minute(now_hm, exit_hm, only)
        finally:                           # ── ACCOUNT_GUARD_20261224 ── left behind, it would let later orders past a Stop
            _BT.LEDGER.release(self.STRATEGY_ID, {"(bank)": 0})

    def _land_minute(self, now_hm: str, exit_hm: str, only: Optional[tuple]) -> None:
        core = self._core
        reqs = core.take_landings(now_hm, exit_hm, only=only)   # ── TSG_V2_ED2_20261217 ──
        if not reqs:
            return
        if self._wip_leg() is not None:    # ── TSG_CRASH_20261224 ── an order from before the restart is not
            for r in reqs:                 # explained yet: open nothing more
                core.landing_failed(r)
            self._alert("TSG_LANDING_SKIP", f"{self.STRATEGY_ID}: {len(reqs)} order(s) of this minute not placed — "
                        "an order from before the restart is not checked yet", severity="warning")
            self._persist()
            return
        types = {r["opt_type"] for r in reqs}
        syms = [s for s, m in self._token_by_sym.items()
                if (m or {}).get("instrument_type") in types]
        px = self._quotes(syms)
        ladder: Dict[str, List] = {"CE": [], "PE": []}
        for s, p in px.items():
            it = (self._token_by_sym.get(s) or {}).get("instrument_type")
            if it in ladder and p and p > 0:
                ladder[it].append((s, float(p)))
        landed_bank, bank_no = False, None
        for n, r in enumerate(reqs, 1):
            what = (f"{'SELL' if r['action'] == 'SELL' else 'BUY'} {r['opt_type']} ≤ ₹{r['cap']:g}"
                    f" ({'bank re-entry' if r['kind'] == 'BANK' else ('noon buy, index ' + format(r.get('move', 0), '+.2f') + '%') if r['kind'] == 'NOON' else 'adjustment after ' + r['kind']})")   # ── TSG_V2_ED2_20261217 ──
            # ── ACCOUNT_GUARD_20261224 ── (TD-338) no new LIVE trade today: the bank's re-sold shorts and the noon
            # buy are new risk and are dropped (as when no strike fits); an adjustment buy still lands. The bank's
            # shorts are asked for once and kept reserved until the last is placed: both are sold, or neither
            if not self._paper and r["kind"] in ("BANK", "NOON"):
                if r["kind"] == "NOON":
                    no = _AG.refuse(self.STRATEGY_ID, what)
                else:
                    if bank_no is None:
                        _BT.LEDGER.reserve(self.STRATEGY_ID, {"(bank)": 0})     # 0 = seen by the order layer only
                        bank_no = bool(_AG.refuse(self.STRATEGY_ID, what))
                    no = bank_no
                if no:
                    core.landing_failed(r)
                    continue
            pick, _og_why = self._og_pick(core, r, ladder)   # ── OPEN_GUARD_20261217 ──
            try:                                           # ── PICK_RECORD_20261218 ── (TD-297) what the pick saw: log only
                from app.engine import pick_record as _PR
                _PR.note(self.STRATEGY_ID, "PAPER" if self._paper else "LIVE", r.get("kind"), r.get("root") or r.get("kind"),
                         r["action"], r["opt_type"], r["cap"], (pick[0] if pick else None), ladder.get(r["opt_type"]),
                         px=(pick[1] if pick else None))
            except Exception:
                pass
            if pick is None and _og_why:
                core.landing_failed(r)
                _BT.open_refused(self.STRATEGY_ID, r["action"], "", _og_why, where=what, final=True)
                continue
            if pick is None:
                core.landing_failed(r)
                self._alert("TSG_LANDING_SKIP",
                            f"{self.STRATEGY_ID}: no strike for {what} — not placed "
                            f"(chain quotes {len(px)})", severity="warning")
                continue
            sym, p = pick
            meta = self._token_by_sym.get(sym) or {}
            leg = core.add_landing(r, sym, meta.get("strike"), self._expiry_iso)
            if self._paper:
                core.landing_filled(leg.leg_id, p, "PAPER")
                self._paper_row(leg, p)
                ok = True
            else:
                ok = self._land_live(leg, r, what, reqs[n:])
            if ok:
                landed_bank = landed_bank or r["kind"] == "BANK"
                self._notify(f"{self.STRATEGY_ID} {leg.leg_id} {leg.action} {leg.symbol} "
                             f"@ {leg.entry_price} — {what}")
                self._notify_landing(leg, what)   # ── FLEET_BOOK_GUARD_20261218 ──
        core.landings_done(landed_bank)
        self._persist()

    # ── FLEET_BOOK_GUARD_20261218 ── (DEF-222) a mid-day order that filled is a trade entry like any
    # other. _land() rang only the in-app bell, so the noon buy, a bank re-entry and the adjustment buy
    # reached neither Telegram nor the Fleet Monitor (18 Dec: the VPS's 12:00 LIVE noon buy). Their
    # exits were already sent (_execute_exits → _notify_group_exit). Best-effort: never breaks a landing.
    def _notify_landing(self, leg, what: str) -> None:
        try:
            from app.api.telegram_api import notify_trade_entry
            stop = float(getattr(leg, "stop_px", 0) or 0)
            notify_trade_entry({
                "strategy_id": self.STRATEGY_ID,     # label = codename (UI_MASK)
                "mode":        "paper" if self._paper else "live",
                "symbol":      leg.symbol,
                "side":        f"{leg.action} {leg.opt_type}",
                "action":      leg.action,
                "entry_price": leg.entry_price,
                "quantity":    leg.qty,
                "sl":          stop if stop > 0 else None,
                "note":        what,
            })
        except Exception as e:
            write_audit_log(f"[TSG2][TG_LANDING_FAIL] {getattr(leg, 'leg_id', '?')}: {e!r}")

    def _og_pick(self, core, r: dict, ladder):
        """── OPEN_GUARD_20261217 ── LIVE: pick()'s own rule (the dearest
        eligible strike this basket does not hold) with every contract held
        on the other side on this account left out — the next strike — and
        the pick claimed before the order. (pick, None) · (None, None) =
        nothing eligible · (None, why) = blocked / unreadable. Paper: pick()."""
        def choose(pool):
            lad = {"CE": [], "PE": []}
            for s, p in pool:
                it = (self._token_by_sym.get(s) or {}).get("instrument_type")
                if it in lad:
                    lad[it].append((s, p))
            return core.pick(r, lad)
        cands = [c for k in ("CE", "PE") for c in ladder.get(k, [])]
        side = "SELL" if r["action"] == "SELL" else "BUY"
        return _BT.open_pick(cands, self.STRATEGY_ID, side, int(r.get("qty") or 0), choose,
                             live=not self._paper, log=write_audit_log,
                             tag=f"[{self.STRATEGY_ID}][{r.get('kind')}]")

    def _land_live(self, leg, r: dict, what: str, rest=()) -> bool:
        core = self._core
        if self.executor is None:
            core.landing_failed(r, leg.leg_id)
            self._alert("TSG_NO_EXECUTOR",
                        f"{self.STRATEGY_ID} LIVE {what} impossible — executor missing",
                        severity="error", mode="live")
            return False
        self._reserve_entry([leg])
        # ── TSG_CRASH_20261224 ── written before the order; "rest" = this minute's orders not started yet,
        # "open" = the basket is open as it goes out
        self._entry_wip = {"kind": "LAND", "req": dict(r), "rest": [dict(x) for x in rest],
                           "open": core.state in (D_OPEN, D_PARTIAL) and not core.post_sl}
        try:
            if r["kind"] in ("IV", "SL"):            # ── ACCOUNT_GUARD_20261224 ── a running trade's own adjustment buy
                with _AG.adjustment():
                    res = self._place_and_confirm(leg)
            else:
                res = self._place_and_confirm(leg)
        finally:
            try:
                _BT.LEDGER.release(self.STRATEGY_ID, {leg.symbol: 0})   # ── ACCOUNT_GUARD_20261224 ── not the bank's other short
            except Exception:
                pass
        if res.get("ok"):
            core.landing_filled(leg.leg_id, res["avg"], leg.entry_order_id)
            try:
                _BT.LEDGER.unclaim(self.STRATEGY_ID, [leg.symbol])   # ── OPEN_GUARD_20261217 ── own state shows it
            except Exception:
                pass
            self._book_live_row(leg)
            self._entry_wip = None         # ── TSG_CRASH_20261224 ── settled; the next save says so
            return True
        if res.get("filled_qty", 0) > 0:
            self._flatten_entry_residual(leg, res["filled_qty"])
        if leg.is_short and res.get("unknown"):      # ── NO_ANSWER_20261228 ── (DEF-369) it may have been sold: the hedge
            self._unsure_shorts.add(leg.leg_id)      # waits for it when the basket closes (_hedge_held)
        core.landing_failed(r, leg.leg_id)
        self._entry_wip = None             # ── TSG_CRASH_20261224 ──
        self._alert("TSG_LANDING_FAIL",
                    f"{self.STRATEGY_ID} LIVE {what} failed ({leg.symbol} x{leg.qty}) — "
                    f"{res.get('reason') or 'no broker reason'}; nothing else changed",
                    severity="error", mode="live")
        return False

    # ── TSG_CRASH_20261224 BEGIN ── (DEF-245) what a restart finds: see tsg_manager._recover_entry
    def _settle_entry(self, w: dict, leg, res: dict) -> None:
        """An order of the day (bank re-entry, adjustment buy, noon buy) is settled on its own:
        filled → the leg is kept, as if the app had never stopped; filled in part, or the day
        stopped or the basket closed meanwhile (a short would stand without its hedge) → closed
        again; not filled → dead for the day. The basket stays."""
        if w.get("kind") != "LAND":
            return super()._settle_entry(w, leg, res)
        core, r = self._core, dict(w.get("req") or {})
        full = res["filled"] >= int(leg.qty)
        gone = core.stopped or (bool(w.get("open")) and (core.post_sl or core.state not in (D_OPEN, D_PARTIAL)))
        if res["filled"] > 0:
            leg.qty = int(res["filled"])
            core.landing_filled(leg.leg_id, res["avg"], res["oid"])
            if full:
                self._book_recovered(leg)
                core.landings_done(r.get("kind") == "BANK")
            else:
                core.landing_failed(r)
            if not full or gone:
                self._pending_exits.setdefault(leg.leg_id, "UNWIND")
        else:
            core.landing_failed(r, leg.leg_id)
        rest = [dict(x) for x in w.get("rest") or []]      # the other orders of that minute: due again,
        if gone or self._clock() - float(w.get("ts") or 0) > 300:   # but never long after it
            for x in rest:
                core.landing_failed(x)
        else:
            core.pending = rest + core.pending
        self._entry_wip = None
        self._persist()
        self._drain_exits()
        self._alert("TSG_ENTRY_RECOVERED",
                    f"{self.STRATEGY_ID}: the app restarted while {leg.action} {leg.symbol} x{leg.qty} was on its "
                    f"way: the order {res['what']}. "
                    + ("The leg is open and managed as normal." if leg.state == L_OPEN and leg.leg_id not in
                       self._pending_exits else "It is being closed again." if leg.state == L_OPEN else
                       "It was closed again." if res["filled"] > 0 else
                       "Nothing of it is open; the other legs are managed as normal."),
                    severity="warning" if full and not gone else "error", mode="live")

    def _finish_entry(self, w: dict) -> None:
        core = self._core
        if core.noon_on and not core.spot_ref:       # the entry's own spot, from the quotes it was made on
            s = self._parity_spot(w.get("ltp") or {})
            if s:
                core.spot_ref, core.spot_src = float(s), "parity"
            else:
                core.noon_done = "no spot at entry"
        super()._finish_entry(w)

    def _undo_entry(self, what: str) -> None:
        self._core.stop_new()
        super()._undo_entry(what)
    # ── TSG_CRASH_20261224 END ──

    def _paper_row(self, leg, px: float) -> None:
        try:
            pid = str(uuid.uuid4())
            tok = int((self._token_by_sym.get(leg.symbol) or {}).get("instrument_token") or 0)
            insert_paper_trade(
                paper_trade_id=pid, strategy_name=self.STRATEGY_ID,
                trade_mode="PAPER", symbol=leg.symbol, token=tok,
                side=leg.opt_type, entry_price=float(px),
                candle_ts=_ts(), sl_price=0.0, tp_price=0.0, rr=0.0,
                lots=leg.qty // max(1, self._lot_size),
                lot_size=self._lot_size, qty=leg.qty,
                trade_direction="SHORT" if leg.is_short else "LONG",
                group_id=None, trade_class=leg.leg_id)
            self._paper_row_ids[leg.leg_id] = pid
        except Exception as e:
            write_audit_log(f"[TSG2][PAPER][ROW_FAIL] {leg.leg_id}: {e!r}")

    # ── nothing new lands after a stop of the day ──────────────────────
    def square_off_all(self, reason: str = "EOD") -> int:
        with self._lock:
            if self._core is not None and reason in ("EOD", "MANUAL", "KILL"):
                self._core.stop_new()
                self._persist()
        return super().square_off_all(reason)

    def kill_all(self) -> dict:
        with self._lock:
            if self._core is not None:
                self._core.stop_new()
                self._persist()
        return super().kill_all()

    def snapshot(self):
        d = super().snapshot()
        if d is not None and self._core is not None and self._core.state not in (D_OPEN, D_PARTIAL) \
                and self._core.open_ids():
            c = self._core
            d["day_mtm"] = c.day_mtm({i: c.legs[i].last_mark for i in c.open_ids()
                                      if c.legs[i].last_mark is not None})
        return d


__all__ = ["TsgV2Manager", "STRATEGY_ID", "D_CLOSED", "D_CLOSING"]
