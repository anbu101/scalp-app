# backend/app/engine/tsg/tsg_v2_core.py
#
# ── TSG_V2_20261216 ── TSG_V2 ("Tigris 2") — PURE day core for live + paper.
# ============================================================================
# TSG_V1's core (tsg_live_core.TsgDayCore) plus the three rules the backtest
# runner applies for TSG_V2 (backtest_tsg_runner: TSG_BANK_20260911 RESTRIKE
# and TSG_V2_20261216 adjustment BUY). Same order, every 1m close:
#
#   landings due (the wrapper places them first: adjustment buys, then the
#   bank's re-entered shorts)  →  MTM SL  →  MTM target  →  BANK  →
#   adjustment-buy exits  →  IV stop (one-shot, losing side)
#
#   BANK (RESTRIKE): day MTM − bank_base ≥ bank_target closes every OPEN
#     SELL (MTM_BANK); their wings stay. The next minute each re-enters at
#     the highest premium ≤ its own cap on the live chain ("L1#n"). A
#     re-entered short has no IV stop (backtest: no IV anchor). bank_base
#     := day MTM once they are in. No bank if the re-entry minute would be
#     later than bank_cutoff or on/after the exit minute; bank_max 0 = no cap.
#   ADJUSTMENT BUY: after an IV stop (each crossed short) and after the
#     basket MTM SL (the short with the worst loss per unit), BUY one option
#     of that type — highest premium ≤ adj cap (CE ₹100, PE 0 = off), same
#     qty — at the next minute ("L1ADJn"). It counts in day MTM (SL, hard
#     stop, bank) but the bank never closes it. Its exits: ADJ_SL / ADJ_TP /
#     ADJ_TRAIL (best close ≥ entry × (1 + arm%) then close ≤ best × (1 −
#     give%)). After the basket SL only the buy runs on ("post-SL"): no
#     basket SL, hard stop, bank or IV any more.
#   ── TSG_V2_ED11_20261216 ── adj_sl_from ("HH:MM", blank = any time): the buy after the
#     basket SL is queued only when its landing minute is at or after this
#     time (Edition 1.1: 14:00); an earlier SL ends the day. IV-stop buys are
#     not affected.
#   ── TSG_V2_ED2_20261217 ── Edition 2: adj_sl_expiry_only — the buy after the basket SL only
#     on expiry day (is_expiry). NOON BUY: at noon_time (12:00 close) when the index
#     moved ≥ noon_move_pct since entry (spot_ref) and the day MTM ≥ −noon_min_mtm,
#     BUY the dearest CE (up) / PE (down) ≤ noon_cap (≥ ₹0.5, never a held symbol),
#     landed the same minute ("NOON"). Its exits: a resting stop at −noon_stop_pct
#     (any price: 1m close or the ~4 s refresh), moved to entry after a 1m close
#     ≥ +noon_be_pct; at noon_check sold if the close is below entry; else EOD. Its
#     MTM counts in the day SL / hard stop, never in the bank; the basket SL closes
#     it; no buy after the basket SL while it shows a profit or loss.
#
# The wrapper (tsg_v2_manager) owns time, quotes, orders and persistence;
# this file owns every decision and is JSON-persistable (to_state/from_state).
# ============================================================================

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

from app.engine.tsg.tsg_live_core import (
    D_CLOSED, D_CLOSING, D_OPEN, D_PARTIAL, L_CLOSED, L_DEAD, L_OPEN,
    L_PENDING, TsgDayCore, TsgLeg, leg_mtm, select_strike,
)


def next_hhmm(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    t = h * 60 + m + 1
    return f"{t // 60:02d}:{t % 60:02d}"


@dataclass
class TsgV2Leg(TsgLeg):
    cap: float = 0.0          # premium cap the leg was picked with (bank re-entry uses it)
    root: str = ""            # L1..L4 of the original basket
    adj: bool = False         # an adjustment BUY
    adj_best: float = 0.0     # best 1m close since entry (trail)
    kind: str = ""            # "" basket · "BANK" re-entered short · "IV"/"SL" adjustment buy
    noon: bool = False        # ── TSG_V2_ED2_20261217 ── the noon buy (kind "NOON")
    stop_px: float = 0.0      # its resting stop (0 = none)
    be_on: bool = False       # stop moved to entry
    noon_chk: bool = False    # noon_check done

    @classmethod
    def from_state(cls, d: dict) -> "TsgV2Leg":
        return cls(**d)


@dataclass
class TsgV2DayCore(TsgDayCore):
    # bank (RESTRIKE)
    bank_target: float = 0.0
    bank_cutoff: str = "14:30"
    bank_max: int = 0
    banks: int = 0
    bank_base: float = 0.0
    bank_fail: int = 0
    # adjustment buy
    adj_ce_max: float = 0.0
    adj_pe_max: float = 0.0
    adj_after_iv: bool = True
    adj_after_sl: bool = False
    adj_sl_pct: float = 0.0
    adj_tp_pct: float = 0.0
    adj_trail_arm_pct: float = 0.0
    adj_trail_pct: float = 25.0
    adj_cutoff: str = ""
    adj_sl_from: str = ""     # ── TSG_V2_ED11_20261216 ── post-SL buy only from this HH:MM
    # ── TSG_V2_ED2_20261217 ── Edition 2
    is_expiry: bool = False           # today is the basket's expiry day
    adj_sl_expiry_only: bool = False  # the buy after the basket SL only on expiry day
    noon_on: bool = False
    noon_time: str = "12:00"
    noon_move_pct: float = 0.25
    noon_cap: float = 120.0
    noon_stop_pct: float = 40.0
    noon_be_pct: float = 50.0
    noon_check: str = "13:30"
    noon_min_mtm: float = 0.0         # ₹ (per lot × lots): no noon buy below −this
    noon_qty: int = 0
    spot_ref: Optional[float] = None  # spot at entry
    spot_src: str = ""                # "index" | "parity" (noon reads the same source)
    noon_done: str = ""               # "" not yet · DUE · TAKEN · why not
    adj_fail: int = 0
    # orders the wrapper places at its next minute: dicts
    # {kind: BANK|IV|SL, src, root, opt_type, cap, qty, action}
    pending: List[dict] = field(default_factory=list)
    post_sl: bool = False
    stopped: bool = False     # kill / manual / EOD: nothing new lands
    n_new: int = 0

    # ── config ──────────────────────────────────────────────────────────
    def adj_cap(self, ot: str) -> float:
        return float(self.adj_ce_max if ot == "CE" else self.adj_pe_max if ot == "PE" else 0) or 0.0

    def adj_on(self) -> bool:
        return self.adj_ce_max > 0 or self.adj_pe_max > 0

    # ── entry: legs carry their cap + root ─────────────────────────────
    def plan_entry(self, ladder, legs_cfg, lot_size, lots, meta, wing_fallback=False, skip=None):
        planned = super().plan_entry(ladder, legs_cfg, lot_size, lots, meta,
                                     wing_fallback=wing_fallback, skip=skip)   # ── OPEN_GUARD_20261217 ──
        if planned is None:
            return None
        caps = {c["id"]: float(c.get("premium_max") or 0) for c in legs_cfg}
        out = []
        for l in planned:
            v = TsgV2Leg(**asdict(l), cap=caps.get(l.leg_id, 0.0), root=l.leg_id)
            self.legs[l.leg_id] = v
            out.append(v)
        return out

    # ── hedges never resolve to an adjustment buy ──────────────────────
    def hedge_of(self, short_id: str) -> Optional[str]:
        s = self.legs[short_id]
        for i, l in self.legs.items():
            if (l.action == "BUY" and l.opt_type == s.opt_type and l.state == L_OPEN
                    and not getattr(l, "adj", False) and not getattr(l, "noon", False)):
                return i
        return None

    # ── states ──────────────────────────────────────────────────────────
    def adj_open(self) -> List[str]:
        return [i for i in self.open_ids() if getattr(self.legs[i], "adj", False)]

    def evaluable(self) -> bool:
        if self.state in (D_OPEN, D_PARTIAL):
            return True
        return self.post_sl and bool(self.adj_open())

    def busy(self) -> bool:
        """Anything still to do today: open legs or an order to land."""
        return bool(self.open_ids()) or (bool(self.pending) and not self.stopped)

    def stop_new(self) -> None:
        self.stopped = True
        self.pending = []

    # ── TSG_V2_ED2_20261217 the noon buy ─────────────────────────────────
    def noon_ids(self) -> List[str]:
        return [i for i, l in self.legs.items() if getattr(l, "noon", False)]

    def noon_mtm(self, eff: Dict[str, Optional[float]]) -> float:
        v = 0.0
        for i in self.noon_ids():
            l = self.legs[i]
            if l.entry_price is None:
                continue
            if l.state == L_OPEN:
                mk = eff.get(i) if eff.get(i) is not None else l.last_mark
                if mk is not None:
                    v += leg_mtm(l.action, l.entry_price, mk, l.qty)
            elif l.state == L_CLOSED and l.exit_price is not None:
                v += leg_mtm(l.action, l.entry_price, l.exit_price, l.qty)
        return v

    def noon_wants_spot(self, now_hhmm: str) -> bool:
        return self.noon_on and not self.noon_done and not self.stopped and now_hhmm >= self.noon_time

    def noon_stop_hit(self, marks: Dict[str, Optional[float]]) -> Optional[Tuple[str, List[str]]]:
        """The noon buy's resting stop, on any price (1m close or the ~4 s refresh)."""
        for i in self.noon_ids():
            l = self.legs[i]
            if l.state != L_OPEN or not l.stop_px:
                continue
            px = marks.get(i) if marks.get(i) is not None else l.last_mark
            if px is not None and px <= l.stop_px + 1e-9:
                return ("NOON_BE" if l.be_on else "NOON_SL", [i])
        return None

    def _noon_minute(self, eff: Dict[str, float], now_hhmm: str) -> List[Tuple[str, List[str]]]:
        hit = self.noon_stop_hit(eff)
        if hit:
            return [hit]
        out: List[Tuple[str, List[str]]] = []
        for i in self.noon_ids():
            l = self.legs[i]
            px = eff.get(i)
            if l.state != L_OPEN or l.entry_price is None or px is None:
                continue
            l.adj_best = max(l.adj_best or l.entry_price, px)
            if self.noon_be_pct > 0 and l.adj_best >= l.entry_price * (1 + self.noon_be_pct / 100.0) - 1e-9:
                l.stop_px = max(l.stop_px or 0.0, l.entry_price)
                l.be_on = True
            if self.noon_check and not l.noon_chk and now_hhmm >= self.noon_check:
                l.noon_chk = True
                if px < l.entry_price:
                    out.append(("NOON_TIME", [i]))
        return out

    def noon_decide(self, now_hhmm: str, exit_hhmm: str, spot: Optional[float],
                    day_mtm: float) -> Optional[str]:
        """Once, at noon_time: queue the noon buy (kind NOON) or note why not."""
        if not self.noon_wants_spot(now_hhmm) or self.post_sl:
            return None
        if now_hhmm > next_hhmm(next_hhmm(self.noon_time)) or now_hhmm >= exit_hhmm:
            self.noon_done = f"late ({now_hhmm})"
            return None
        if not self.spot_ref or not spot:
            self.noon_done = "no spot"
            return None
        mv = (float(spot) / float(self.spot_ref) - 1.0) * 100.0
        if mv == 0 or abs(mv) < self.noon_move_pct:
            self.noon_done = f"move {mv:+.2f}%"
            return None
        if self.noon_min_mtm > 0 and day_mtm < -self.noon_min_mtm:
            self.noon_done = f"day MTM {day_mtm:,.0f}"
            return None
        ot = "CE" if mv > 0 else "PE"
        self.noon_done = f"DUE {ot} {mv:+.2f}%"
        self.pending.append({"kind": "NOON", "src": "", "root": "NOON", "opt_type": ot,
                             "cap": float(self.noon_cap), "qty": int(self.noon_qty),
                             "action": "BUY", "move": round(mv, 3)})
        return ot

    # ── per-minute evaluation ───────────────────────────────────────────
    def evaluate_minute_v2(self, marks: Dict[str, Optional[float]],
                           ivs: Dict[str, Optional[float]],
                           now_hhmm: str, exit_hhmm: str,
                           spot: Optional[float] = None,   # ── TSG_V2_ED2_20261217 ── index spot for the noon buy
                           ) -> List[Tuple[str, List[str]]]:
        """One 1m close. Returns [(reason, leg_ids)] to exit, in order; may
        queue landings in self.pending for the wrapper's next minute."""
        if not self.evaluable():
            return []
        for i in self.open_ids():
            if i in marks and marks[i] is not None:
                self.legs[i].last_mark = marks[i]
        eff = {i: self.legs[i].last_mark for i in self.open_ids()}
        if any(v is None for v in eff.values()):
            return []
        if self.post_sl:
            return self._adj_exits(eff)
        nx = self._noon_minute(eff, now_hhmm) if self.noon_ids() else []   # ── TSG_V2_ED2_20261217 ──
        mtm = self.day_mtm(eff)
        self.peak_mtm = max(self.peak_mtm, mtm)
        self.trough_mtm = min(self.trough_mtm, mtm)
        if self.mtm_sl > 0 and mtm <= -self.mtm_sl:
            self._after_basket_sl(eff, now_hhmm, exit_hhmm)
            return [("MTM_SL", self.open_ids())]
        if self.mtm_target > 0 and mtm >= self.mtm_target:
            return [("MTM_TARGET", self.open_ids())]
        out: List[Tuple[str, List[str]]] = list(nx)
        self.noon_decide(now_hhmm, exit_hhmm, spot, mtm)   # ── TSG_V2_ED2_20261217 ──
        nxt = next_hhmm(now_hhmm)
        banked: set = set()
        if (self.bank_target > 0 and not any(p["kind"] == "BANK" for p in self.pending)
                and (self.bank_max <= 0 or self.banks < self.bank_max)
                and (mtm - self.noon_mtm(eff) - self.bank_base) >= self.bank_target):   # ── TSG_V2_ED2_20261217 ── bank: basket only
            shorts = [i for i in self.open_ids() if self.legs[i].is_short]
            if shorts and nxt < exit_hhmm and nxt <= self.bank_cutoff and not self.stopped:
                self.banks += 1
                for i in shorts:
                    l = self.legs[i]
                    l.iv_threshold = None   # closing: never IV-stopped while its live exit confirms
                    self.pending.append({"kind": "BANK", "src": i, "root": l.root or i.split("#")[0],
                                         "opt_type": l.opt_type, "cap": float(l.cap or 0),
                                         "qty": l.qty, "action": "SELL", "n": self.banks})
                out.append(("MTM_BANK", shorts))
                banked = set(shorts)
        adj_x = self._adj_exits(eff)
        out += adj_x
        if not self.iv_armed_used:
            crossed: List[str] = []
            for i in self.open_ids():
                l = self.legs[i]
                if i in banked or not l.is_short or l.iv_threshold is None:
                    continue
                iv = ivs.get(i)
                if iv is None:
                    continue
                if iv >= l.iv_threshold and eff[i] > l.entry_price:
                    crossed.append(i)
            if crossed:
                self.iv_armed_used = True
                ids: List[str] = []
                for i in crossed:
                    ids.append(i)
                    h = self.hedge_of(i)
                    if h and h not in ids:
                        ids.append(h)
                    if self.adj_on() and self.adj_after_iv:
                        self._queue_adj(i, "IV", nxt, exit_hhmm)
                out.append(("IV_SL", ids))
        return out

    def _adj_exits(self, eff: Dict[str, float]) -> List[Tuple[str, List[str]]]:
        out = []
        for i in self.adj_open():
            l = self.legs[i]
            px = eff.get(i, l.last_mark)
            if px is None or l.entry_price is None:
                continue
            e = l.entry_price
            l.adj_best = max(l.adj_best or e, px)
            why = None
            if self.adj_sl_pct > 0 and px <= e * (1 - self.adj_sl_pct / 100.0):
                why = "ADJ_SL"
            elif self.adj_tp_pct > 0 and px >= e * (1 + self.adj_tp_pct / 100.0):
                why = "ADJ_TP"
            elif (self.adj_trail_arm_pct > 0 and l.adj_best >= e * (1 + self.adj_trail_arm_pct / 100.0)
                  and px <= l.adj_best * (1 - self.adj_trail_pct / 100.0)):
                why = "ADJ_TRAIL"
            if why:
                out.append((why, [i]))
        return out

    def _queue_adj(self, src: str, kind: str, land_hhmm: str, exit_hhmm: str) -> None:
        l = self.legs[src]
        cap = self.adj_cap(l.opt_type)
        if cap <= 0 or self.stopped or land_hhmm >= exit_hhmm:
            return
        if self.adj_cutoff and land_hhmm > self.adj_cutoff:
            return
        self.pending.append({"kind": kind, "src": src, "root": l.root or src.split("#")[0],
                             "opt_type": l.opt_type, "cap": cap, "qty": l.qty,
                             "action": "BUY"})

    def _after_basket_sl(self, eff: Dict[str, float], now_hhmm: str, exit_hhmm: str) -> None:
        if not (self.adj_on() and self.adj_after_sl):
            return
        if self.adj_sl_expiry_only and not self.is_expiry:   # ── TSG_V2_ED2_20261217 ── expiry day only
            return
        # eff = the legs open when the stop was decided (they may be closed by now)
        shorts = [i for i in eff if i in self.legs and self.legs[i].is_short
                  and eff[i] is not None]
        if shorts:
            w = max(shorts, key=lambda i: eff[i] - (self.legs[i].entry_price or 0))
            land = next_hhmm(now_hhmm)
            _nb = bool(self.noon_ids()) and abs(self.noon_mtm(eff)) > 1e-9   # ── TSG_V2_ED2_20261217 ── noon buy shows a P&L
            if not _nb and not (self.adj_sl_from and land < self.adj_sl_from):   # ── TSG_V2_ED11_20261216 ──
                self._queue_adj(w, "SL", land, exit_hhmm)
        self.post_sl = True

    def evaluate_hard_stop(self, marks):
        if self.post_sl:
            return None
        dec = super().evaluate_hard_stop(marks)
        if dec is not None:
            eff = {i: (marks.get(i) if marks.get(i) is not None else self.legs[i].last_mark)
                   for i in self.open_ids()}
            self._hard_eff = eff
        return dec

    def after_hard_stop(self, now_hhmm: str, exit_hhmm: str) -> None:
        """Wrapper calls this once it acted on evaluate_hard_stop."""
        eff = getattr(self, "_hard_eff", None) or {
            i: self.legs[i].last_mark for i in self.open_ids()}
        self._hard_eff = None
        self._after_basket_sl(eff, now_hhmm, exit_hhmm)

    # ── landings (the wrapper's next minute) ───────────────────────────
    def take_landings(self, now_hhmm: str, exit_hhmm: str, only: Optional[tuple] = None) -> List[dict]:
        """Pending orders the wrapper should place now. A bank re-entry waits
        while the short it replaces is still OPEN (live exit not confirmed);
        past the bank cutoff it is dropped."""
        if self.stopped or now_hhmm >= exit_hhmm:
            self.pending = []
            return []
        take, keep = [], []
        for p in self.pending:
            if only is not None and p["kind"] not in only:   # ── TSG_V2_ED2_20261217 ── the noon buy lands the same minute
                keep.append(p)
                continue
            if p["kind"] == "BANK":
                src = self.legs.get(p["src"])
                if src is not None and src.state == L_OPEN:
                    if now_hhmm > self.bank_cutoff:
                        self.bank_fail += 1
                        continue
                    keep.append(p)
                    continue
            take.append(p)
        self.pending = keep
        # adjustment buys first, then the bank's shorts (backtest order)
        return [p for p in take if p["kind"] != "BANK"] + [p for p in take if p["kind"] == "BANK"]

    def pick(self, p: dict, ladder: Dict[str, List[Tuple[str, float]]]
             ) -> Optional[Tuple[str, float]]:
        """Highest premium ≤ cap on the live chain (the runner's RESTRIKE pick)."""
        used = {l.symbol for l in self.legs.values() if l.state in (L_OPEN, L_PENDING)}
        pool = [(s, px) for s, px in ladder.get(p["opt_type"], []) if s not in used
                and (p["kind"] != "NOON" or px >= 0.5)]   # ── TSG_V2_ED2_20261217 ──
        r = select_strike(pool, float(p["cap"]))
        return (r[0], r[1]) if r else None

    def add_landing(self, p: dict, symbol: str, strike: float, expiry: str) -> TsgV2Leg:
        self.n_new += 1
        if p["kind"] == "BANK":
            lid = f"{p['root']}#{p.get('n', self.banks)}"
            while lid in self.legs:
                lid += "b"
        elif p["kind"] == "NOON":                  # ── TSG_V2_ED2_20261217 ──
            lid = "NOON"
            while lid in self.legs:
                lid += "b"
        else:
            lid = f"{p['root']}ADJ{self.n_new}"
        l = TsgV2Leg(leg_id=lid, action=p["action"], opt_type=p["opt_type"],
                     symbol=symbol, strike=float(strike or 0), expiry=str(expiry or ""),
                     qty=int(p["qty"]), cap=float(p["cap"]), root=p["root"],
                     adj=(p["kind"] not in ("BANK", "NOON")), kind=p["kind"],
                     noon=(p["kind"] == "NOON"))   # ── TSG_V2_ED2_20261217 ──
        self.legs[lid] = l
        return l

    def landing_failed(self, p: dict, leg_id: Optional[str] = None) -> None:
        if p["kind"] == "BANK":
            self.bank_fail += 1
        elif p["kind"] == "NOON":                  # ── TSG_V2_ED2_20261217 ──
            self.noon_done = "not filled"
        else:
            self.adj_fail += 1
        if leg_id and leg_id in self.legs:
            self.legs[leg_id].state = L_DEAD

    def landing_filled(self, leg_id: str, price: float, order_id: Optional[str] = None) -> None:
        l = self.legs[leg_id]
        l.entry_price = float(price)
        l.entry_order_id = order_id
        l.last_mark = float(price)
        l.adj_best = float(price) if l.adj else 0.0
        l.state = L_OPEN
        l.iv_threshold = None             # re-entered shorts: no IV anchor (backtest parity)
        if l.noon:                        # ── TSG_V2_ED2_20261217 ── resting stop from the fill
            l.adj_best = float(price)
            l.stop_px = float(price) * (1 - self.noon_stop_pct / 100.0) if self.noon_stop_pct > 0 else 0.0
            self.noon_done = "TAKEN"
        if self.state == D_CLOSED:
            self.state = D_OPEN

    def landings_done(self, landed_bank: bool) -> None:
        """After a minute's landings: bank base := day MTM (new legs at their fill)."""
        if landed_bank:
            _e = {i: self.legs[i].last_mark for i in self.open_ids()}
            self.bank_base = self.day_mtm(_e) - self.noon_mtm(_e)   # ── TSG_V2_ED2_20261217 ── basket only
        if self.open_ids() and self.state == D_CLOSED:
            self.state = D_OPEN

    # ── exit bookkeeping: a closed basket with an open buy stays live ──
    def leg_exited(self, leg_id, price, reason, ts=None):
        super().leg_exited(leg_id, price, reason, ts=ts)
        rem = self.open_ids()
        if rem and self.post_sl and all(getattr(self.legs[i], "adj", False) for i in rem):
            self.state = D_OPEN

    # ── persistence ─────────────────────────────────────────────────────
    @classmethod
    def from_state(cls, d: dict) -> "TsgV2DayCore":
        legs = {i: TsgV2Leg.from_state(x) for i, x in (d.get("legs") or {}).items()}
        known = set(cls.__dataclass_fields__)
        c = cls(**{k: v for k, v in d.items()
                   if k in known and k not in ("legs", "peak_mtm", "trough_mtm")})
        c.legs = legs
        pk, tr = d.get("peak_mtm"), d.get("trough_mtm")
        c.peak_mtm = float("-inf") if pk is None else pk
        c.trough_mtm = float("inf") if tr is None else tr
        return c


def realized_of(core: TsgV2DayCore) -> float:
    return sum(leg_mtm(l.action, l.entry_price, l.exit_price, l.qty)
               for l in core.legs.values()
               if l.state == L_CLOSED and l.entry_price is not None and l.exit_price is not None)
