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
# ============================================================================

import uuid
from datetime import datetime
from typing import Dict, List

from app.event_bus.audit_logger import write_audit_log
from app.db.paper_trades_repo import insert_paper_trade
from app.execution import broker_truth as _BT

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
        write_audit_log(
            f"[TSG2][RULES] bank ₹{core.bank_target:,.0f} (≤{core.bank_cutoff}) · "
            f"buy CE≤{core.adj_ce_max:g} PE≤{core.adj_pe_max:g} after "
            f"{'IV ' if core.adj_after_iv else ''}{'SL' if core.adj_after_sl else ''}"
            f"{(' from ' + core.adj_sl_from) if (core.adj_after_sl and core.adj_sl_from) else ''} · "
            f"trail {core.adj_trail_arm_pct:g}/{core.adj_trail_pct:g}")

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
                return
            marks = {i: px.get(core.legs[i].symbol) for i in core.open_ids()}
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
            decisions = core.evaluate_minute_v2(marks, ivs, now_hm, exit_hm)
            self._persist()
            for reason, ids in decisions:
                ids = [i for i in ids if core.legs[i].state == L_OPEN]
                if ids:
                    write_audit_log(f"[TSG2][{reason}] {ids}")
                    self._execute_exits(ids, reason)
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

    # ── mid-day orders ─────────────────────────────────────────────────
    def _land(self, now_hm: str, exit_hm: str) -> None:
        core = self._core
        reqs = core.take_landings(now_hm, exit_hm)
        if not reqs:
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
        landed_bank = False
        for r in reqs:
            what = (f"{'SELL' if r['action'] == 'SELL' else 'BUY'} {r['opt_type']} ≤ ₹{r['cap']:g}"
                    f" ({'bank re-entry' if r['kind'] == 'BANK' else 'adjustment after ' + r['kind']})")
            pick = core.pick(r, ladder)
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
                ok = self._land_live(leg, r, what)
            if ok:
                landed_bank = landed_bank or r["kind"] == "BANK"
                self._notify(f"{self.STRATEGY_ID} {leg.leg_id} {leg.action} {leg.symbol} "
                             f"@ {leg.entry_price} — {what}")
        core.landings_done(landed_bank)
        self._persist()

    def _land_live(self, leg, r: dict, what: str) -> bool:
        core = self._core
        if self.executor is None:
            core.landing_failed(r, leg.leg_id)
            self._alert("TSG_NO_EXECUTOR",
                        f"{self.STRATEGY_ID} LIVE {what} impossible — executor missing",
                        severity="error", mode="live")
            return False
        self._reserve_entry([leg])
        try:
            res = self._place_and_confirm(leg)
        finally:
            try:
                _BT.LEDGER.release(self.STRATEGY_ID)
            except Exception:
                pass
        if res.get("ok"):
            core.landing_filled(leg.leg_id, res["avg"], leg.entry_order_id)
            self._book_live_row(leg)
            return True
        if res.get("filled_qty", 0) > 0:
            self._flatten_entry_residual(leg, res["filled_qty"])
        core.landing_failed(r, leg.leg_id)
        self._alert("TSG_LANDING_FAIL",
                    f"{self.STRATEGY_ID} LIVE {what} failed ({leg.symbol} x{leg.qty}) — "
                    f"{res.get('reason') or 'no broker reason'}; nothing else changed",
                    severity="error", mode="live")
        return False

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
