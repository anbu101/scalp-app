# backend/app/backtest/engine/lot_compounding.py
#
# ── LOT_COMP_20260924 ── calendar-stepped lot compounding for backtest runners.
#
#   Config keys (top level, every strategy):
#     lot_comp_step_months  int  months per step (0 / absent = OFF)
#     lot_comp_add_lots     int  lots added at each step (0 / absent = OFF)
#
#   tier(day)  = months elapsed from the run's date_from  //  step
#   lots(day)  = base_lots + tier × add_lots          (the configured lots)
#   mult(day)  = lots(day) / base_lots                (ratio applied to legs)
#
#   "Months elapsed" is anniversary-based on date_from: a run starting
#   2020-01-15 with step 3 steps on 2020-04-15, 2020-07-15, … A run that
#   starts on the 1st therefore steps on calendar-month boundaries.
#
#   Every leg of a multi-leg config scales by the SAME ratio, rounded, min
#   1 lot, so 10/10/10/10 → 11/11/11/11 and a 10-main / 10-hedge spread
#   stays balanced. Rupee-denominated knobs (MTM SL/target, ₹ loss caps)
#   scale by the same ratio — they were sized for the base lots, so a fixed
#   ₹ figure at 2× lots would be a different, tighter strategy.
#
#   A carried position keeps the lots it was opened with; the new tier
#   applies to NEW entries only (each runner stores qty on the position).
#
#   OFF (either key ≤ 0) ⇒ every method is the identity, so an existing
#   config reproduces byte-for-byte.
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

FENCE = "LOT_COMP_20260924"
KEY_STEP = "lot_comp_step_months"
KEY_ADD = "lot_comp_add_lots"
KEY_ANCHOR = "lot_comp_anchor"
# ── LOT_COMP_MAX_20260924 ──
KEY_MAX = "lot_comp_max_lots"      # int, 0 / absent = uncapped; below base = ignored
KEY_SCALE_RS = "lot_comp_scale_rs"   # bool, absent = True (₹ knobs scale with lots)
# ── LOT_COMP_EQ_20260924 ── equity-based sizing
KEY_MODE = "lot_comp_mode"                 # "calendar" (default) | "equity"
KEY_CPL = "lot_comp_capital_per_lot"       # ₹ that fund ONE lot (equity mode)
# ── LOT_COMP_DD_20260924 ── drawdown guard (both modes; needs capital per lot)
KEY_DD = "lot_comp_dd_limit_pct"           # % of equity peak; 0 / absent / ≥100 = off
# ── LOT_COMP_DD2_20260924 ── guard shape + release rule
KEY_DD_MODE = "lot_comp_dd_mode"           # "hard" (default) | "proportional"
KEY_DD_RELEASE = "lot_comp_dd_release_pct"  # hard mode: % of the drawdown regained to release (100 = new high)
# ── LOT_COMP_TAX_20260924 ── tax on realised profits, settled per tax year
KEY_TAX = "lot_comp_tax_pct"                  # 0 / absent = off
KEY_TAX_FY = "lot_comp_tax_fy_start_month"    # default 4 (Indian FY: 1 Apr – 31 Mar)
_IST = 5 * 3600 + 30 * 60
# ── DHAN_RECORDED_SPAN_20261212 ── a run made of PARTS (a recorded-data backtest:
# the Dhan segment, then the recorded blocks around skipped days) carries its
# sizing from part to part. The caller sets RESUME before each later part to
# {"anchor": the whole run's start, "trades": every trade of the earlier parts,
#  "days": every session of the earlier parts}; a LotCompounder built while it is
# set tiers off the anchor and replays begin_day() over those days, so equity,
# the drawdown guard and the tax year carry on where the last part stopped.
import contextvars as _cv
RESUME: "_cv.ContextVar" = _cv.ContextVar("lot_comp_resume", default=None)


def fy_of(d: date, start_month: int = 4) -> date:
    """Start date of the tax year containing `d`."""
    m = int(start_month or 4)
    return date(d.year if d.month >= m else d.year - 1, m, 1)


def fy_next(start: date) -> date:
    return date(start.year + 1, start.month, 1)


def fy_label(start: date) -> str:
    return f"{start.year}-{(start.year + 1) % 100:02d}"


def _trade_exit_day(t) -> Optional[date]:
    ts = _tget(t, "exit_ts")
    if ts is None:
        return None
    try:
        return (datetime(1970, 1, 1) + timedelta(seconds=int(ts) + _IST)).date()
    except (TypeError, ValueError, OverflowError):
        return None


def lot_comp_tax_active(cfg) -> bool:
    """Tax needs an equity basis: equity mode, or a DD guard with capital per lot."""
    if not isinstance(cfg, dict):
        return False
    try:
        if float(cfg.get(KEY_TAX) or 0) <= 0 or float(cfg.get(KEY_CPL) or 0) <= 0:
            return False
        if lot_comp_is_equity(cfg):
            return True
        dd = float(cfg.get(KEY_DD) or 0)
        return 0 < dd < 100 and parse_lot_comp(cfg) != (0, 0)
    except (TypeError, ValueError):
        return False


def fy_tax_schedule(trades, rate_pct, fy_start_month: int = 4, run_to=None) -> dict:
    """Pure FY-by-FY tax schedule from a trade list (any runner shape).
    Each FY: net of trades CLOSED in it, carry-in of prior losses, taxable,
    tax, carry-out. A FY is `settled` when a session after its end exists
    in the run (run_to > fy end); the last, open FY is accrued. Used by
    persist_run for the summary stamp and mirrored in the UI."""
    try:
        rate = float(rate_pct or 0) / 100.0
    except (TypeError, ValueError):
        rate = 0.0
    if rate <= 0:
        return {"on": False}
    m = int(fy_start_month or 4)
    buckets: Dict[date, float] = {}
    for t in (trades or ()):
        v = _trade_net(t)
        xd = _trade_exit_day(t)
        if v is None or xd is None:
            continue
        k = fy_of(xd, m)
        buckets[k] = buckets.get(k, 0.0) + v
    if not buckets:
        return {"on": True, "rate_pct": rate * 100, "fy_start_month": m, "fys": [], "paid": 0.0, "accrued": 0.0}
    rt = _as_date(run_to)
    fys, carry, paid, accrued = [], 0.0, 0.0, 0.0
    start, last = min(buckets), max(buckets)
    while start <= last:
        nxt = fy_next(start)
        net = buckets.get(start, 0.0)
        taxable = net + carry
        tax = rate * taxable if taxable > 0 else 0.0
        carry_out = 0.0 if taxable > 0 else taxable
        settled = (rt > (nxt - timedelta(days=1))) if rt is not None else (start != last)
        fys.append({"fy": fy_label(start), "start": start.isoformat(), "end": (nxt - timedelta(days=1)).isoformat(),
                    "net": net, "carry_in": carry, "taxable": taxable, "tax": tax, "carry_out": carry_out,
                    "settled": settled})
        if settled:
            paid += tax
        else:
            accrued += tax
        carry = carry_out
        start = nxt
    return {"on": True, "rate_pct": rate * 100, "fy_start_month": m, "fys": fys, "paid": paid, "accrued": accrued}


def lot_comp_is_equity(cfg) -> bool:
    """True when the config asks for equity-based sizing with a usable
    capital-per-lot. Path-dependent: sharded runners must go serial."""
    if not isinstance(cfg, dict):
        return False
    if str(cfg.get(KEY_MODE) or "calendar").strip().lower() != "equity":
        return False
    try:
        return float(cfg.get(KEY_CPL) or 0) > 0
    except (TypeError, ValueError):
        return False


def _tget(t, k):
    return t.get(k) if isinstance(t, dict) else getattr(t, k, None)


def _trade_net(t):
    """Realised NET of a CLOSED trade object of any runner's shape; None for
    an open one (exit not yet booked). net_pnl → net → (pnl|gross) − charges."""
    if _tget(t, "exit_price") is None and _tget(t, "exit_ts") is None:
        return None
    for k in ("net_pnl", "net"):
        v = _tget(t, k)
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                return None
    g = _tget(t, "pnl")
    if g is None:
        g = _tget(t, "gross")
    if g is None:
        return None
    try:
        return float(g) - float(_tget(t, "charges") or 0.0)
    except (TypeError, ValueError):
        return None


def parse_lot_comp(cfg: Optional[dict]) -> Tuple[int, int]:
    """→ (step_months, add_lots); (0, 0) when OFF or unparseable."""
    if not isinstance(cfg, dict):
        return 0, 0
    try:
        step = int(float(cfg.get(KEY_STEP) or 0))
        add = int(float(cfg.get(KEY_ADD) or 0))
    except (TypeError, ValueError):
        return 0, 0
    if step <= 0 or add <= 0:
        return 0, 0
    return step, add


def _as_date(d) -> Optional[date]:
    if d is None:
        return None
    if isinstance(d, date):
        return d
    try:
        return date.fromisoformat(str(d)[:10])
    except ValueError:
        return None


def months_elapsed(start: date, day: date) -> int:
    """Whole calendar months from `start` to `day`, anniversary-based.
    2020-01-15 → 2020-04-14 = 2; → 2020-04-15 = 3. Days before start → 0."""
    if day < start:
        return 0
    m = (day.year - start.year) * 12 + (day.month - start.month)
    if day.day < start.day:
        m -= 1
    return max(0, m)


class LotCompounder:
    """Per-run helper. Construct once at runner setup; call per day."""

    __slots__ = ("step", "add", "start", "base", "on", "_tier_cache", "_seen",
                 "max_lots", "scale_rs_on",   # ── LOT_COMP_MAX_20260924 ──
                 "mode", "cpl", "_eq_lots", "_eq_day", "_eq_equity", "_eq_ladder",   # ── LOT_COMP_EQ_20260924 ──
                 "dd_limit", "dd_guard_on", "dd_peak", "dd_active", "_dd_events", "_dd_days",   # ── LOT_COMP_DD_20260924 ──
                 "dd_mode", "dd_release", "dd_trough", "_dd_factor", "_dd_breached",   # ── LOT_COMP_DD2_20260924 ──
                 "tax_rate", "tax_fy_month", "tax_on", "tax_paid", "tax_carry", "_tax_fy", "_tax_fys", "_tax_trades",   # ── LOT_COMP_TAX_20260924 ──
                 "_prior")   # ── DHAN_RECORDED_SPAN_20261212 ──

    def __init__(self, cfg: Optional[dict], date_from, base_lots) -> None:
        self.step, self.add = parse_lot_comp(cfg)
        # Parallel-sharded runners (IC/TSG/V1/V3) hand each child a slice of
        # the range; the child receives the RUN's start as lot_comp_anchor so
        # every shard tiers off the same calendar.
        anchor = cfg.get(KEY_ANCHOR) if isinstance(cfg, dict) else None
        _rs = RESUME.get()                                  # ── DHAN_RECORDED_SPAN_20261212 ──
        if anchor is None and _rs:
            anchor = _rs.get("anchor")
        self.start = _as_date(anchor) or _as_date(date_from)
        try:
            self.base = max(0, int(base_lots or 0))
        except (TypeError, ValueError):
            self.base = 0
        # ── LOT_COMP_MAX_20260924 ── ladder cap + ₹-knob switch
        try:
            _mx = int(float((cfg or {}).get(KEY_MAX) or 0)) if isinstance(cfg, dict) else 0
        except (TypeError, ValueError):
            _mx = 0
        self.max_lots = _mx if _mx >= self.base else 0      # 0 = uncapped
        _sr = (cfg or {}).get(KEY_SCALE_RS, True) if isinstance(cfg, dict) else True
        self.scale_rs_on = (str(_sr).strip().lower() not in ("0", "false", "no", "off")
                            if isinstance(_sr, str) else bool(_sr))
        # ── LOT_COMP_EQ_20260924 ── sizing mode. Equity mode ignores step/add;
        # lots follow realised P&L via begin_day(). Same cap / ₹-knob switch.
        self.mode = ("equity" if isinstance(cfg, dict)
                     and str(cfg.get(KEY_MODE) or "calendar").strip().lower() == "equity"
                     else "calendar")
        try:
            self.cpl = float((cfg or {}).get(KEY_CPL) or 0) if isinstance(cfg, dict) else 0.0
        except (TypeError, ValueError):
            self.cpl = 0.0
        if self.cpl <= 0:
            self.cpl = 0.0
        if self.mode == "equity":
            self.on = self.base > 0 and self.cpl > 0
        else:
            self.on = (self.step > 0 and self.add > 0 and self.base > 0
                       and self.start is not None)
        self._eq_lots = self.base
        self._eq_day = None
        self._eq_equity = float(self.base) * self.cpl
        self._eq_ladder: List[tuple] = []   # (day, lots) at each change
        # ── LOT_COMP_DD_20260924 ── drawdown guard state
        try:
            _dd = float((cfg or {}).get(KEY_DD) or 0) if isinstance(cfg, dict) else 0.0
        except (TypeError, ValueError):
            _dd = 0.0
        self.dd_limit = _dd / 100.0 if 0 < _dd < 100 else 0.0
        self.dd_guard_on = bool(self.on and self.dd_limit > 0 and self.cpl > 0)
        self.dd_peak = float(self.base) * self.cpl
        self.dd_active = False
        self._dd_events: List[dict] = []
        self._dd_days = 0
        # ── LOT_COMP_DD2_20260924 ── shape + release
        _m = str((cfg or {}).get(KEY_DD_MODE) or "hard").strip().lower() if isinstance(cfg, dict) else "hard"
        self.dd_mode = "proportional" if _m.startswith("prop") else "hard"
        try:
            _rel = float((cfg or {}).get(KEY_DD_RELEASE) or 100) if isinstance(cfg, dict) else 100.0
        except (TypeError, ValueError):
            _rel = 100.0
        self.dd_release = (_rel / 100.0) if 0 < _rel < 100 else 1.0
        self.dd_trough = self.dd_peak
        self._dd_factor = 1.0
        self._dd_breached = False
        # ── LOT_COMP_TAX_20260924 ── FY tax withdrawal (needs an equity basis)
        try:
            _tx = float((cfg or {}).get(KEY_TAX) or 0) if isinstance(cfg, dict) else 0.0
        except (TypeError, ValueError):
            _tx = 0.0
        self.tax_rate = _tx / 100.0 if 0 < _tx < 100 else 0.0
        try:
            _fm = int((cfg or {}).get(KEY_TAX_FY) or 4) if isinstance(cfg, dict) else 4
        except (TypeError, ValueError):
            _fm = 4
        self.tax_fy_month = _fm if 1 <= _fm <= 12 else 4
        self.tax_on = bool(self.on and self.tax_rate > 0 and self.cpl > 0
                           and (self.mode == "equity" or self.dd_guard_on))
        self.tax_paid = 0.0
        self.tax_carry = 0.0
        self._tax_fy: Optional[date] = None
        self._tax_fys: List[dict] = []
        self._tax_trades = None
        self._tier_cache: Dict[date, int] = {}
        self._seen: Dict[int, List[date]] = {}   # tier → [first_day, last_day]
        self._prior: tuple = ()                  # ── DHAN_RECORDED_SPAN_20261212 ── earlier parts' trades
        if _rs and self.on and (self.mode == "equity" or self.dd_guard_on or self.tax_on):
            self._resume(_rs.get("trades") or (), _rs.get("days") or ())

    def _resume(self, trades, days) -> None:
        """── DHAN_RECORDED_SPAN_20261212 ── replay begin_day() over the earlier
        parts' sessions, each day seeing the trades closed before it (as the
        runner did), then keep those trades so this part's equity, guard and tax
        count them."""
        closed = []
        for t in trades or ():
            xd = _trade_exit_day(t)
            if xd is not None and _trade_net(t) is not None:
                closed.append((xd, t))
        closed.sort(key=lambda p: p[0])
        seen, i = [], 0
        for d in sorted({x for x in (_as_date(y) for y in days or ()) if x is not None}):
            while i < len(closed) and closed[i][0] < d:
                seen.append(closed[i][1])
                i += 1
            self.begin_day(d, seen)
        self._prior = tuple(t for _, t in closed)
        self._eq_day = None

    # ── core ──────────────────────────────────────────────────────────
    def tier(self, day) -> int:
        if not self.on or self.mode == "equity":   # ── LOT_COMP_EQ_20260924 ── no calendar tiers
            return 0
        d = _as_date(day)
        if d is None:
            return 0
        t = self._tier_cache.get(d)
        if t is None:
            t = months_elapsed(self.start, d) // self.step
            self._tier_cache[d] = t
            rng = self._seen.get(t)
            if rng is None:
                self._seen[t] = [d, d]
            else:
                if d < rng[0]:
                    rng[0] = d
                if d > rng[1]:
                    rng[1] = d
        return t

    def lots(self, day) -> int:
        """Configured-lots equivalent for this day (base + tier × add), or the
        equity-sized lots set by begin_day() in equity mode."""
        if not self.on:
            return self.base
        if self.mode == "equity":   # ── LOT_COMP_EQ_20260924 ──
            n = self._eq_lots
        else:
            n = self.base + self.tier(day) * self.add
            if self.max_lots:   # ── LOT_COMP_MAX_20260924 ──
                n = min(n, self.max_lots)
        if self.dd_guard_on and self.dd_mode == "proportional":   # ── LOT_COMP_DD2_20260924 ──
            n = max(min(n, self.base), int(round(n * self._dd_factor)))
        elif self.dd_active:   # ── LOT_COMP_DD_20260924 ── hard drop: never above base while guarded
            n = min(n, self.base)
        return n

    def mult(self, day) -> float:
        if not self.on:
            return 1.0
        return self.lots(day) / float(self.base)

    # ── scaling helpers (identity when OFF) ───────────────────────────
    def scale_lots(self, n, day) -> int:
        """Scale ANY leg's lots by today's ratio. 0 stays 0 (a skip);
        positive values round to nearest and never drop below 1."""
        n = int(n or 0)
        if not self.on or n <= 0:
            return max(0, n)
        return max(1, int(round(n * self.mult(day))))

    def scale_qty(self, qty, lot_size, day) -> int:
        qty = int(qty or 0)
        ls = int(lot_size or 0)
        if not self.on or qty <= 0 or ls <= 0:
            return max(0, qty)
        return self.scale_lots(int(round(qty / ls)), day) * ls

    def scale_legs(self, legs, day, key: str = "lots") -> list:
        """Copies of `legs` (list of dicts) with `key` scaled."""
        if not self.on:
            return legs
        return [dict(l, **{key: self.scale_lots(l.get(key, 0), day)})
                for l in legs]

    def scale_rs(self, value, day) -> float:
        """Rupee knob for this day. 0 (= off) stays 0; sign is preserved."""
        try:
            v = float(value or 0)
        except (TypeError, ValueError):
            return value
        if not self.on or v == 0 or not self.scale_rs_on:   # ── LOT_COMP_MAX_20260924 ── toggle
            return v
        return v * self.mult(day)

    def rs_mult(self, day) -> float:
        """Ratio applied to ₹ knobs today: mult(day) when they scale, else 1.
        Runners that book a RUN-cumulative ₹ total in base-lot units (V5)
        divide by this, so a fixed ₹ cap is compared against raw rupees."""
        return self.mult(day) if (self.on and self.scale_rs_on) else 1.0

    # ── LOT_COMP_EQ_20260924 ── equity-based sizing ────────────────────
    def equity_lots(self, realised_net) -> int:
        """lots = ⌊(base × cpl + realised_net) ÷ cpl⌋, min 1, capped."""
        if not (self.on and self.cpl > 0):
            return self.base
        try:
            eqty = float(self.base) * self.cpl + float(realised_net or 0.0)
        except (TypeError, ValueError):
            eqty = float(self.base) * self.cpl
        n = int(eqty // self.cpl)
        n = max(1, n)
        return min(n, self.max_lots) if self.max_lots else n

    def begin_day(self, day, trades) -> int:
        """Call once per sim day BEFORE sizing (a second call for the same day
        is a no-op). Equity mode: re-sizes from the realised net of every
        CLOSED trade in `trades` (open ones are skipped — their exit is not
        booked yet). Calendar mode / OFF: returns today's lots unchanged.
        Runners pass their own trade list (any shape; see _trade_net)."""
        if not self.on or (self.mode != "equity" and not self.dd_guard_on):   # ── LOT_COMP_DD_20260924 ── guard needs equity in calendar mode too
            return self.lots(day)
        d = _as_date(day)
        if d is None or d == self._eq_day:
            return self.lots(day)
        if self._prior:                                   # ── DHAN_RECORDED_SPAN_20261212 ── earlier parts count
            trades = list(self._prior) + list(trades or ())
        net = 0.0
        for t in (trades or ()):
            v = _trade_net(t)
            if v is not None:
                net += v
        self._eq_day = d
        if self.tax_on:   # ── LOT_COMP_TAX_20260924 ── settle any FY that ended before today
            self._tax_settle(d, trades)
        self._eq_equity = float(self.base) * self.cpl + net - self.tax_paid
        # ── LOT_COMP_DD_20260924 ── guard: breach at ≥ limit below the peak, hard
        # drop to base, released only by a NEW equity high
        if self.dd_guard_on:
            eqty = self._eq_equity
            if eqty > self.dd_peak:                       # new equity high
                self.dd_peak = eqty
                self.dd_trough = eqty
                if self.dd_active or self._dd_breached:
                    self.dd_active = False
                    self._dd_breached = False
                    self._dd_events.append({"type": "recover", "day": d.isoformat(), "equity": eqty})
            dd = (self.dd_peak - eqty) / self.dd_peak if self.dd_peak > 0 else 0.0
            if self.dd_mode == "proportional":   # ── LOT_COMP_DD2_20260924 ── continuous, no latch
                self._dd_factor = max(0.0, 1.0 - dd / self.dd_limit)
                if dd >= self.dd_limit:
                    if not self.dd_active:
                        self.dd_active = True
                        self._dd_breached = True
                        self._dd_events.append({"type": "breach", "day": d.isoformat(), "equity": eqty,
                                                "peak": self.dd_peak, "dd_pct": round(100.0 * dd, 2)})
                else:
                    self.dd_active = False
                if self._dd_factor < 1.0:
                    self._dd_days += 1
            else:                                          # hard drop, latched
                if self.dd_active:
                    if eqty < self.dd_trough:
                        self.dd_trough = eqty
                    span = self.dd_peak - self.dd_trough
                    # ── LOT_COMP_DD2_20260924 ── early release once release_pct of the
                    # drawdown is regained (100% = the new-high branch above)
                    if (self.dd_release < 1.0 and span > 0
                            and eqty >= self.dd_trough + self.dd_release * span):
                        self.dd_active = False
                        self._dd_events.append({"type": "recover", "day": d.isoformat(), "equity": eqty,
                                                "regained_pct": round(100.0 * (eqty - self.dd_trough) / span, 2)})
                elif dd >= self.dd_limit:
                    self.dd_active = True
                    self.dd_trough = eqty
                    self._dd_events.append({"type": "breach", "day": d.isoformat(), "equity": eqty,
                                            "peak": self.dd_peak, "dd_pct": round(100.0 * dd, 2)})
                if self.dd_active:
                    self._dd_days += 1
        if self.mode == "equity":
            self._eq_lots = self.equity_lots(net - self.tax_paid)   # ── LOT_COMP_TAX_20260924 ── after withdrawals
        eff = self.lots(d)
        if not self._eq_ladder or eff != self._eq_ladder[-1][1]:
            self._eq_ladder.append((d, eff))
        return eff

    # ── LOT_COMP_TAX_20260924 ── FY settlement ─────────────────────────
    def _tax_settle(self, d: date, trades) -> None:
        self._tax_trades = trades
        fy = fy_of(d, self.tax_fy_month)
        if self._tax_fy is None:
            self._tax_fy = fy
            return
        while self._tax_fy < fy:            # one settlement per FY, gaps included
            start, nxt = self._tax_fy, fy_next(self._tax_fy)
            net = 0.0
            for t in (trades or ()):
                v = _trade_net(t)
                xd = _trade_exit_day(t)
                if v is not None and xd is not None and start <= xd < nxt:
                    net += v
            taxable = net + self.tax_carry
            tax = self.tax_rate * taxable if taxable > 0 else 0.0
            carry_out = 0.0 if taxable > 0 else taxable
            self._tax_fys.append({"fy": fy_label(start), "start": start.isoformat(),
                                  "end": (nxt - timedelta(days=1)).isoformat(), "net": net,
                                  "carry_in": self.tax_carry, "taxable": taxable, "tax": tax,
                                  "carry_out": carry_out, "settled": True, "settled_on": d.isoformat()})
            if tax > 0:
                self.tax_paid += tax
                self.dd_peak -= tax          # a withdrawal is not a drawdown
                self.dd_trough -= tax
            self.tax_carry = carry_out
            self._tax_fy = nxt

    def _tax_diag(self) -> dict:
        if not self.tax_on:
            return {"on": False}
        accrued, open_fy, open_net = 0.0, None, 0.0
        if self._tax_fy is not None:
            start, nxt = self._tax_fy, fy_next(self._tax_fy)
            for t in (self._tax_trades or ()):
                v = _trade_net(t)
                xd = _trade_exit_day(t)
                if v is not None and xd is not None and start <= xd < nxt:
                    open_net += v
            taxable = open_net + self.tax_carry
            accrued = self.tax_rate * taxable if taxable > 0 else 0.0
            open_fy = fy_label(start)
        return {"on": True, "rate_pct": round(self.tax_rate * 100, 4), "fy_start_month": self.tax_fy_month,
                "paid": self.tax_paid, "carry": self.tax_carry, "fys": list(self._tax_fys),
                "open_fy": open_fy, "open_net": open_net, "accrued": accrued}

    # ── reporting ─────────────────────────────────────────────────────
    def peak_lots(self, date_to) -> int:
        d = _as_date(date_to)
        if not self.on or d is None:
            return self.base
        if self.mode == "equity":   # ── LOT_COMP_EQ_20260924 ── what the run reached so far
            return max([n for _, n in self._eq_ladder] or [self.base])
        n = self.base + (months_elapsed(self.start, d) // self.step) * self.add
        return min(n, self.max_lots) if self.max_lots else n   # ── LOT_COMP_MAX_20260924 ──

    def diag(self) -> dict:
        if not self.on:
            return {"on": False}
        if self.mode == "equity":   # ── LOT_COMP_EQ_20260924 ──
            return {
                "on": True, "mode": "equity", "capital_per_lot": self.cpl,
                "base_lots": self.base, "max_lots": self.max_lots or None,
                "scale_rs": self.scale_rs_on, "equity": self._eq_equity,
                "ladder": [{"from": d.isoformat(), "lots": n} for d, n in self._eq_ladder],
                "dd_guard": self._dd_diag(),   # ── LOT_COMP_DD_20260924 ──
                "tax": self._tax_diag(),   # ── LOT_COMP_TAX_20260924 ──
            }
        return {
            "on": True, "mode": "calendar", "step_months": self.step, "add_lots": self.add,
            "base_lots": self.base,
            "max_lots": self.max_lots or None, "scale_rs": self.scale_rs_on,   # ── LOT_COMP_MAX_20260924 ──
            "tiers": [{"tier": t, "lots": (min(self.base + t * self.add, self.max_lots)
                                         if self.max_lots else self.base + t * self.add),
                       "from": rng[0].isoformat(), "to": rng[1].isoformat()}
                      for t, rng in sorted(self._seen.items())],
            "dd_guard": self._dd_diag(),   # ── LOT_COMP_DD_20260924 ──
            "tax": self._tax_diag(),   # ── LOT_COMP_TAX_20260924 ──
            "ladder": [{"from": d.isoformat(), "lots": n} for d, n in self._eq_ladder],
        }

    def _dd_diag(self) -> dict:   # ── LOT_COMP_DD_20260924 ──
        if not self.dd_guard_on:
            return {"on": False}
        return {"on": True, "limit_pct": round(self.dd_limit * 100.0, 4), "peak": self.dd_peak,
                "active": self.dd_active, "days": self._dd_days, "events": list(self._dd_events),
                "mode": self.dd_mode, "release_pct": round(self.dd_release * 100.0, 2),   # ── LOT_COMP_DD2_20260924 ──
                "trough": self.dd_trough, "factor": round(self._dd_factor, 4)}

    def describe(self) -> str:
        if not self.on:
            return "lot_comp OFF"
        if self.mode == "equity":   # ── LOT_COMP_EQ_20260924 ──
            return (f"lot_comp equity cpl={self.cpl:.0f} base={self.base}"
                    f"{(' tax=' + format(self.tax_rate * 100, 'g') + '%') if self.tax_on else ''}"   # ── LOT_COMP_TAX_20260924 ──
                    f"{(' dd=' + format(self.dd_limit * 100, 'g') + '%') if self.dd_guard_on else ''}"   # ── LOT_COMP_DD_20260924 ──
                    f"{(' max=' + str(self.max_lots)) if self.max_lots else ''}"
                    f"{'' if self.scale_rs_on else ' rs=fixed'}")
        return (f"lot_comp step={self.step}mo add={self.add} "
                f"base={self.base} start={self.start.isoformat()}"
                f"{(' max=' + str(self.max_lots)) if self.max_lots else ''}"
                f"{(' dd=' + format(self.dd_limit * 100, 'g') + '%') if self.dd_guard_on else ''}"   # ── LOT_COMP_DD_20260924 ──
                f"{(' tax=' + format(self.tax_rate * 100, 'g') + '%') if self.tax_on else ''}"   # ── LOT_COMP_TAX_20260924 ──
                f"{'' if self.scale_rs_on else ' rs=fixed'}")   # ── LOT_COMP_MAX_20260924 ──
