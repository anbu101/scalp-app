# backend/app/backtest/tsg/backtest_tsg_runner.py
#
# ── TSG_V1 RUNNER ── Time StranGle + hedges over the 1m corpus.
# ══════════════════════════════════════════════════════════════════════
# ── TSG_V1 BEGIN ── (2026-07-31; D1–D11 locked with the user)
#
# STRATEGY (deliberately simple — the point is a clean MTM-target baseline):
#   * Every day, at a configurable entry time (default 09:16), enter 4 legs:
#       L1 = SELL CE, highest premium ≤ sell cap   (default ₹85)
#       L2 = SELL PE, highest premium ≤ sell cap   (default ₹85)
#       L3 = BUY  CE, highest premium ≤ hedge cap  (default ₹5)
#       L4 = BUY  PE, highest premium ≤ hedge cap  (default ₹5)
#     Per-leg lots (D8). Entry fills at the close of the candle ENDING at
#     entry time — identical convention to IC ("prev-candle close").
#   * NO per-leg SL, NO per-leg TP, NO MTC, NO adjustments, NO carry.
#   * COMBINED MTM TARGET (D5): on every 1m candle close after entry, the
#     gross MTM of ALL open legs is summed. The first minute it reaches
#     mtm_target (₹, default 5000; 0 = disabled) ALL legs exit at that
#     minute's marks, reason MTM_TARGET.
#   * COMBINED MTM SL: same evaluation, opposite side. mtm_sl is entered as
#     a POSITIVE ₹ number (0 = disabled); the first minute combined MTM
#     ≤ -mtm_sl ALL legs exit at that minute's marks, reason MTM_SL. One
#     number can't satisfy both bounds, so target/SL can never collide on
#     the same candle. No intra-candle touch detection for either — candle
#     closes only, consistent throughout.
#   * IV SL (per-leg, IV1–IV8): iv_sl_pct (percent, 0 = off) monitors the
#     SELL legs' implied vol per 1m close (mark + parity spot + tau via
#     SW.implied_vol). A short at/above the level exits with its same-side
#     hedge (IV_SL / IV_SL_HEDGE); the FIRST IV exit disarms IV checks for
#     the day (one-shot), survivors keep running under the day-MTM TP/SL
#     (day MTM = realized + unrealized) until EOD. Precedence per minute:
#     MTM SL → MTM target → IV. Synthetic shorts hold entry IV flat, so in
#     practice only real shorts can trigger.
#   * IV9 (LOSING-SIDE GATE): the IV SL fires ONLY on a short currently in
#     loss (mark > entry). Rationale: in a directional move the whole
#     strike surface's vol spikes; without this gate the exit lands on the
#     WINNING far-OTM short — the only side whose IV is numerically
#     solvable — while the losing deep-ITM short (intrinsic-dominated,
#     solver → None) sails on. Observed live on a crash day; the gate
#     encodes the actual intent: cut the leg that is blowing up.
#   * IV10 (STRIKE VOL VIA OTM SIDE): each short's monitored IV is its
#     STRIKE's vol, solved from whichever option at that strike is OTM vs
#     parity spot (parity makes CE/PE IV equal at a strike; the OTM one is
#     the solvable one), falling back to the short's own type. This keeps
#     the losing ITM short's vol measurable exactly when it matters.
#   * IV11 (RELATIVE MODE): iv_sl_delta_pts > 0 switches the trigger from
#     an absolute level to vol EXPANSION: per-leg threshold = that leg's
#     OWN entry IV + delta points. Motivated by 6y of data where the
#     absolute 25% level fired within 5 minutes of entry on 66% of its
#     exits — in a high-vol regime the level is already breached at the
#     bell, making it a regime filter, not a circuit breaker. Precedence
#     over iv_sl_pct when both set. A short whose entry IV can't be
#     solved is unmonitored that day (diag iv_entry_solve_fail).
#   * TRAILING DAY-MTM LOCK (TL1-TL6): mtm_trail_arm (₹, 0=off) +
#     mtm_trail_giveback (₹). The running day-MTM peak (realized +
#     unrealized — composes with partial IV exits) ARMS the trail once it
#     reaches the arm level; thereafter the first 1m close where day MTM
#     <= peak - giveback exits ALL open legs (MTM_TRAIL). Motivated by 6y
#     of data: the ₹1L hard target fired twice ever, while EOD days
#     dominate — good mornings decayed into mediocre closes. The trail
#     banks the middle of the distribution without capping the right
#     tail. Per-minute precedence: MTM SL → target → TRAIL → IV.
#   * IV12 (2026-08-03, backtest-only experiment): iv_keep_hedge=true
#     changes the IV exit from PAIR (short + its hedge, IV3) to SHORT-ONLY:
#     the crossing short closes as IV_SL, its wing STAYS OPEN and exits
#     later via MTM_SL / MTM_TARGET / TRAIL / EOD like any survivor. On a
#     genuine vol event the kept wing is long convexity in the blowup's
#     direction. One-shot latch (IV4) and losing-gate (IV9) unchanged.
#   * IV13 (2026-08-03): min_entry_iv (decimal, 0 = off) — ENTRY-IV FLOOR.
#     After the IV11 anchors are solved, if the MEAN of the shorts' entry
#     IVs is below the floor the day is SKIPPED (no trades). Motivation:
#     offline decile analysis of the validated run — the sub-0.11 entry-IV
#     decile was the ONLY negative decile (−₹484/day avg): premium-capped
#     strikes sit too close to spot to pay for the obligation. skip<0.10
#     added +4.8% net at unchanged day-DD and passed walk-forward. Uses
#     the SAME solve as IV11, so live parity is automatic when ported.
#     Requires delta mode (iv_sl_delta_pts > 0) for the anchors; both
#     shorts unsolvable → FAIL-OPEN (enter; diag iv_filter_open_days).
#   * Otherwise ALL legs exit at the EOD candle (default 15:25), reason EOD.
#   * Nearest weekly expiry only, expected-expiry fail-closed gate — the
#     exact policy IC uses (D7). Trades every day incl. expiry day.
#
# SYNTH POLICY (D9/D10 — user chose "synthetic like IC" for missing strikes):
#   * Real strike ≤ cap wins always. When none exists:
#       SHORTS → synthesise via the IC synth primitive (_synth_leg_at);
#                if the solver fails, the day is SKIPPED (selling a richer
#                premium is a different trade — same doctrine as IC).
#       WINGS  → synthesise; solver failure fails OPEN to the cheapest real
#                strike; nothing at all → wing absent (strangle) + diag.
#   * A ₹5 wing will be synthetic on MOST non-expiry days: the ATM±10
#     corpus band rarely contains sub-₹5 strikes mid-week. syn_pnl_share
#     in the summary says how much of the curve is model-attributed.
#
# INTRADAY SYNTH MARKS (differs from IC, deliberately — documented):
#   IC only ever marks a synthetic leg at discrete exits, so a fresh IV
#   anchor per mark is affordable. TSG needs a mark EVERY MINUTE for the
#   combined-MTM check; re-anchoring IV per minute would be hundreds of
#   thousands of implied-vol solves per multi-year run. Policy here:
#     * imply the leg's OWN IV once at entry (comes free from
#       _synth_leg_at), HOLD it flat all day;
#     * per minute: parity spot from the in-memory week ladder + tau decay
#       → BS re-price. (This is IC's dark-mark tier-(b) applied intraday.)
#     * the BOOKED exit uses the SAME mark that triggered (or the EOD mark
#       from the same series) so booked P&L at an MTM exit ≈ mtm_target —
#       trigger and book are never allowed to diverge.
#     * no parity spot at a minute (thin ladder) → carry the last mark,
#       diag mtm_no_spot_minutes.
#   ⚠ Same bias warning as IC: held-IV marks are a model. Read
#   syn_pnl_net / syn_pnl_share_pct before believing an equity curve.
#
# MISSING-CANDLE MTM (D11): a real leg with no candle at a minute is
# marked at its last known close (carry-forward), diag mtm_stale_marks.
#
# REUSE, NOT COPY: strike selection, entry fill, synth pricing, charges
# and the persisted row shape are IMPORTED from the IC backtest module
# (ic_v1_engine + backtest_ic_runner + ic_synth_wing). Nothing in the IC
# files is modified — TSG is import-only downstream of them. If an IC
# refactor ever renames those helpers this file fails LOUD at import.
# ── TSG_V1 END ──
#
# ── TSG_V2_20261216 BEGIN ── ADJUSTMENT BUY (TSG_V2 "Tigris 2"; off for TSG_V1)
#   adj_buy_ce_max / adj_buy_pe_max (₹, 0 = off per type): after a stop, BUY
#   one option of the type named below, the highest REAL premium ≤ that cap
#   (the RESTRIKE ladder pick), same qty as the stopped short, adj_delay_min
#   minutes later (default 1 = the next minute's close). It is a leg of the
#   basket: day MTM, the MTM SL / hard stop and the bank all count it; the
#   bank never closes it (bank closes SELL legs only).
#     * adj_after_iv_sl: after an IV_SL, the type of each crossed short.
#     * adj_after_mtm_sl: after the basket MTM SL (minute close or hard
#       stop), the type of the short with the worst loss per unit at that
#       minute. The basket stays closed; only the buy runs on, under its own
#       exits, until EOD ("post-SL": no basket SL / bank / IV any more).
#   Exits of a buy (per 1m close, after the bank check, before IV):
#     ADJ_SL     close ≤ entry × (1 − adj_sl_pct/100)          (0 = off)
#     ADJ_TP     close ≥ entry × (1 + adj_tp_pct/100)          (0 = off)
#     ADJ_TRAIL  best close ≥ entry × (1 + adj_trail_arm_pct/100) and then
#                close ≤ best × (1 − adj_trail_giveback_pct/100) (arm 0 = off)
#   No buy lands on the EOD minute or after adj_cutoff ("HH:MM", blank = none).
#   ── TSG_V2_ED11_20261216 ── adj_sl_from ("HH:MM", blank = any time): the buy after the
#   basket MTM SL is placed only when its landing minute is at or after this
#   time (Edition 1.1: 14:00). An earlier SL ends the day like TSG_V1's.
#   The IV-stop buy is not affected.
# ── TSG_V2_ED2_20261217 ── Edition 2 (TD-264, 17 Dec 2026):
#   wing_max_away (₹, 0 = off): away from expiry the wings (BUY legs) cost at most
#     this (Edition 2: 3.5); on expiry day they keep their own cap (5).
#   adj_sl_expiry_only: the buy after the basket SL only on expiry day.
#   NOON BUY (noon_buy): at noon_time (12:00, on the 11:59 close) when the index has
#     moved ≥ noon_move_pct (0.25%) since the entry minute, BUY one option the way
#     it moved (up → CE, down → PE): the dearest with a print in the last 3 minutes,
#     ₹0.5 … noon_cap (120), never a symbol the basket holds; lots = the basket's
#     SELL lots. Not when the day MTM is below −noon_min_mtm_per_lot × lots
#     (2,000/lot) at noon, nor after the basket SL. Exits: a resting stop at
#     −noon_stop_pct (40%) that fills at the stop when the minute's low reaches it
#     (at the minute's high when the whole minute is below it); after a 1m close
#     ≥ +noon_be_pct (50%) the stop moves to entry; at noon_check (13:30) sold on
#     the close if below entry; else EOD. Its MTM (open or booked) counts in the day
#     SL and the hard stop, never in the bank; the basket SL closes it on that
#     minute's close; no buy after the basket SL while it shows a profit or loss.
#     Row: id "NOON", BUY, reasons NOON_SL / NOON_BE / NOON_TIME / MTM_SL / EOD.
#   Rows: id "<root>ADJ<n>", direction BUY, entry at the landing minute.
# ── TSG_V2_HELD_20261217 ── (DEF-205) the bank's RESTRIKE re-entry and the adjustment buy never
#   take a contract the basket holds when they land: its open legs (re-entered shorts and buys
#   under their own symbols, landings earlier in the same minute) and the noon buy, unless its
#   resting stop fills inside that minute (live closes it on the ~4 s refresh, before the
#   minute's landings). They take the next one on the ladder, as live does (TsgV2DayCore.pick
#   leaves out every open or pending leg). A banked short is closed by its re-entry minute, so
#   its own contract stays available. TSG_V2 only (skip_held); TSG_V1 picks as before.
#   Study 2026-12-15 (TSG_V1 export 2020-01..2026-12, ₹0 slippage): CE cap
#   100, PE off, after IV + after SL, arm 75 / give 25, with wings ₹5, IV Δ
#   4.5, bank ₹45k RESTRIKE ≤14:30: Net ₹53.4L → ₹80.3L, DD ₹3.44L → ₹3.43L.
# ── TSG_V2_20261216 END ──
# ══════════════════════════════════════════════════════════════════════

from __future__ import annotations

import sqlite3
import uuid
from datetime import date
from typing import Callable, Dict, List, Optional, Tuple
from app.backtest.util import compact_store as _cs   # ── COMPACT_CANDLES_20261225 ──

# try/except import: app path in production; bare names for standalone tests
try:
    from app.backtest.ic.ic_v1_engine import select_strike, entry_close
    from app.backtest.ic.backtest_ic_runner import (
        ICTrade, IST, LOT_SIZE, _day_start_epoch, _hm_to_min,
        _resolve_charges, _spot_from_ladder, _anchor_iv, _synth_leg_at,
    )
    from app.backtest.ic import ic_synth_wing as SW
except ImportError:  # standalone test harness
    from ic_v1_engine import select_strike, entry_close          # type: ignore
    from backtest_ic_runner import (                             # type: ignore
        ICTrade, IST, LOT_SIZE, _day_start_epoch, _hm_to_min,
        _resolve_charges, _spot_from_ladder, _anchor_iv, _synth_leg_at,
    )
    import ic_synth_wing as SW                                   # type: ignore

# canonical 4-leg template (no SL/TP/MTC fields — TSG has none by design)
DEFAULT_TSG_LEGS = [
    {"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 1, "premium_max": 85},
    {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 1, "premium_max": 85},
    {"id": "L3", "action": "BUY",  "opt_type": "CE", "lots": 1, "premium_max": 5},
    {"id": "L4", "action": "BUY",  "opt_type": "PE", "lots": 1, "premium_max": 5},
]

# ── TSG_V2_20261216 ── TSG_V2 ("Tigris 2") backtest rules = the 2026-12-15 study
# pick (Bible TSG_V2 Edition 1). A TSG_V2 run starts from these; any key the
# caller sends wins. strategy_loader holds the live/paper twin.
# ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247, 16 Dec): bank 35,000 (was 45,000), CE buy
# cap 110 (was 100), the buy after the basket SL only from 14:00 (was any
# time). Study: Net 80.29 L -> 77.88 L, DD 3.43 L -> 3.30 L, worst day
# -92.6k -> -56.8k, days <= -45k 44 -> 6, weeks <= -1 L 11 -> 4.
TSG_V2_BT_DEFAULTS = {
    "entry_time": "09:16", "exit_time": "15:29",
    "mtm_target": 0, "mtm_sl_per_lot": 3500, "mtm_sl_basis": "DAILY",
    "mtm_check": "intrabar", "mtm_sl_hard_mult": 1.05,
    "iv_sl_pct": 0, "iv_sl_delta_pts": 4.5, "iv_keep_hedge": False,
    "min_entry_iv": 0.10, "mtm_trail_arm": 0, "mtm_trail_giveback": 0,
    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the bank is ₹3,500 PER LOT × the day's SELL lots, live's own
    # key and rule (strategy_loader mtm_bank_per_lot, tsg_v2_manager). It was "mtm_bank_target": 35000, one
    # figure for the run whatever its lots: right at the Edition's 10 lots (3,500 × 10), 5× too far at 2 lots.
    "mtm_bank_per_lot": 3500, "bank_mode": "RESTRIKE", "bank_max_per_day": 0,   # ── TSG_V2_ED11_20261216 ── was 4,500 a lot
    "bank_reentry_cutoff": "14:30",
    "adj_buy_ce_max": 110, "adj_buy_pe_max": 0,   # ── TSG_V2_ED11_20261216 ── was 100
    "adj_after_iv_sl": True, "adj_after_mtm_sl": True,
    "adj_sl_from": "14:00",                       # ── TSG_V2_ED11_20261216 ── post-SL buy from 14:00
    "adj_sl_pct": 0, "adj_tp_pct": 0,
    "adj_trail_arm_pct": 75, "adj_trail_giveback_pct": 25, "adj_delay_min": 1,
    "adj_cutoff": "",
    # ── TSG_V2_ED2_20261217 ── Edition 2: wings ≤ ₹3.5 away from expiry, the post-SL buy on expiry
    # day only, the noon trend buy. This runner, 1,466 days to 11 Dec 2026 (recorded days
    # included), slippage ₹0 / 0.25 / 0.50 a leg: Net ₹103.9 L / 81.3 L / 58.7 L. The study's
    # ₹105.0 L let the noon buy take an option the basket held; this never does (next strike).
    # ── TSG_V2_HELD_20261217 ── (DEF-205) ₹104.1 / 81.5 / 58.9 L before: on 10 expiry days the CE
    # adjustment buy took the CE the noon buy held; it now takes the next strike, as live does.
    "wing_max_away": 3.5, "adj_sl_expiry_only": True,
    "noon_buy": True, "noon_time": "12:00", "noon_move_pct": 0.25, "noon_cap": 120,
    "noon_stop_pct": 40, "noon_be_pct": 50, "noon_check": "13:30",
    "noon_min_mtm_per_lot": 2000,
    "legs": [
        {"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 10, "premium_max": 120},
        {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 10, "premium_max": 120},
        {"id": "L3", "action": "BUY",  "opt_type": "CE", "lots": 10, "premium_max": 5},
        {"id": "L4", "action": "BUY",  "opt_type": "PE", "lots": 10, "premium_max": 5},
    ],
}


def _blank(v) -> bool:
    """── TSG2_BANK_PER_LOT_20261219 ── a per-lot key that is absent or empty (0 is a value: off)."""
    return v is None or str(v).strip() == ""


def norm_tsg_leg(raw: dict) -> dict:
    return {
        "id": str(raw.get("id")),
        "action": str(raw.get("action", "SELL")).upper(),   # SELL | BUY
        "opt_type": str(raw.get("opt_type", "CE")).upper(),  # CE | PE
        "lots": int(raw.get("lots") or 0),
        "premium_max": float(raw.get("premium_max") or 0),
    }


# ──────────────────────────────────────────────────────────────────────
# PURE decision core — no I/O, unit-testable (house pattern: decision
# logic pure, plumbing in the runner).
# ──────────────────────────────────────────────────────────────────────
def leg_mtm(action: str, entry: float, mark: float, qty: int) -> float:
    """Gross rupee MTM of one leg at a mark. SELL profits when premium
    falls; BUY profits when it rises."""
    d = (entry - mark) if action == "SELL" else (mark - entry)
    return d * qty


# ── CHAIN_GAP_20261126 BEGIN ── (DEF-077, TD-096)
# A SELL leg's pick is the highest premium ≤ its cap. In a whole chain the
# strike just past it (the cheapest premium above the cap) is its neighbour,
# one strike away. When the two sit more than CHAIN_GAP_MAX_STEPS strikes
# apart, the strikes in between — the ones a live order near the cap would
# have sold — are missing from the data, and the backtest would sell a far,
# cheap strike instead (22 Oct 2026 recorded chain: L2 sold 21400PE @5.80
# against a ₹120 cap, the next recorded PE was 22700 @220). The day is
# skipped (days_chain_gap). No strike above the cap at all proves nothing
# (an expiry-day chain can sit wholly below the cap): the pick stands.
# Wings (BUY, a few rupees, far out) are not checked.
CHAIN_GAP_MAX_STEPS = 2


def chain_step(underlying: str) -> float:
    return 100.0 if str(underlying or "").upper() == "BANKNIFTY" else 50.0


def cap_gap(pool: List[Tuple[str, float]], pick, cap: float, meta_by_sym: Dict[str, dict],
            step: float) -> Optional[str]:
    """None when the chain is whole at the cap, else a note naming the gap."""
    above = [(s, p) for s, p in pool if p and p > cap]
    if not above or not pick:
        return None
    nxt = sorted(above, key=lambda c: (c[1], c[0]))[0]
    k0 = (meta_by_sym.get(pick[0]) or {}).get("strike")
    k1 = (meta_by_sym.get(nxt[0]) or {}).get("strike")
    if k0 is None or k1 is None:
        return None
    # ── CHAIN_GAP_FIX_20261126 ── (DEF-106) count the strikes MISSING between the pick and the next
    # strike above the cap, not their distance: with several strikes at the pick's premium (a flat
    # far-OTM tail) the tie-break can pick a far one whose neighbours are all there, and the
    # distance alone skipped whole chains (18 of 30 days on test_tsg_sl_per_lot's corpus).
    have = {round(float((meta_by_sym.get(s) or {}).get("strike")), 2) for s, _p in pool
            if (meta_by_sym.get(s) or {}).get("strike") is not None}
    lo, hi = sorted((float(k0), float(k1)))
    n_between = int(round((hi - lo) / step)) - 1
    missing = sum(1 for i in range(1, n_between + 1) if round(lo + i * step, 2) not in have)
    if missing < CHAIN_GAP_MAX_STEPS:
        return None
    return (f"{pick[0]} @{float(pick[1]):.2f} vs next {nxt[0]} @{float(nxt[1]):.2f} "
            f"({hi - lo:.0f} pts apart, {missing} strikes missing between them, cap {cap:g})")
# ── CHAIN_GAP_20261126 END ──


def simulate_tsg_day(
    leg_specs: List[dict],
    minutes: List[int],
    marks_by_minute: Dict[int, Dict[str, float]],
    mtm_target: float,
    mtm_sl: float = 0.0,
    iv_sl_pct: float = 0.0,
    iv_by_minute: Optional[Dict[int, Dict[str, float]]] = None,
    hedge_map: Optional[Dict[str, str]] = None,
    iv_thresholds: Optional[Dict[str, float]] = None,
    mtm_trail_arm: float = 0.0,
    mtm_trail_giveback: float = 0.0,
    iv_keep_hedge: bool = False,
    mtm_sl_basis: str = "DAILY",   # ── TSG_MTM_BASIS_20260821 ── "DAILY"|"POSITION" (SL only)
    # ── TSG_BANK_20260911 ── profit bank + re-entry (see module note)
    mtm_bank_target: float = 0.0,
    bank_mode: str = "SAME",              # "SAME" | "RESTRIKE"
    bank_max_per_day: int = 0,            # 0 = unlimited
    bank_reentry_cutoff_ts: Optional[int] = None,    # SAME UNIT AS `minutes` (epoch) ── TSG_BANK_FIX1_20260911 ──
    restrike_fn: Optional[Callable[[int, str, float], Optional[dict]]] = None,
    # ── TSG_MTM_INTRABAR_20261031 ── see the note in the loop
    adverse_by_minute: Optional[Dict[int, Dict[str, tuple]]] = None,
    mtm_check: str = "close",              # "close" | "intrabar"
    mtm_sl_hard_mult: float = 1.05,        # ── TSG_MTM_INTRABAR_FIX1_20261101 ── live hard-stop multiple (0 = intrabar off)
    # ── TSG_V2_20261216 ── adjustment BUY after a stop (module note); all off by default
    adj_caps: Optional[Dict[str, float]] = None,     # {"CE": 100, "PE": 0}
    adj_after_iv: bool = True,
    adj_after_sl: bool = False,
    adj_sl_pct: float = 0.0,
    adj_tp_pct: float = 0.0,
    adj_trail_arm_pct: float = 0.0,
    adj_trail_pct: float = 25.0,
    adj_delay: int = 1,
    adj_cutoff_ts: Optional[int] = None,             # same unit as `minutes`
    adj_sl_from_ts: Optional[int] = None,            # ── TSG_V2_ED11_20261216 ── post-SL buy not before this (same unit)
    noon: Optional[dict] = None,                     # ── TSG_V2_ED2_20261217 ── the noon buy (module note); None = off
    skip_held: bool = False,                         # ── TSG_V2_HELD_20261217 ── restrike_fn(m, type, cap, held): never a held contract
) -> dict:
    """Per-leg exit engine for the basket.

    leg_specs: [{id, action, entry_price, qty}]
    minutes:   ascending mark timestamps; the LAST one is the EOD bound.
    marks_by_minute[m][leg_id] = resolved mark (carry-forward already done).
    iv_by_minute[m][sell_leg_id] = implied vol (decimal) for monitored SELL
        legs at minute m; a missing entry means the solve failed → that leg
        skips the IV check that minute (IV2).
    hedge_map[sell_id] = the BUY leg that exits alongside it (IV3/IV8).

    Semantics (IV1–IV8 locked with the user):
      * per minute, in order: day-MTM SL → day-MTM target → IV check (IV5);
        the MTM exits close EVERYTHING open at that minute's marks.
      * day MTM = realized P&L of already-closed legs + unrealized of open
        legs (IV6) — so after a partial IV exit the MTM TP/SL keeps
        governing the survivors.
      * IV level rule (IV3): a monitored SELL with iv >= iv_sl_pct/100
        exits (IV_SL) together with its hedge (IV_SL_HEDGE). ONE-SHOT
        (IV4): the first IV exit disarms IV monitoring for the day; both
        shorts crossing on the SAME candle exit together on that candle.
      * LOSING-SIDE GATE (IV9): the IV trigger additionally requires the
        short to be in loss at that candle (mark > entry). A winning
        short is never IV-closed regardless of its vol reading.
      * IV12 keep-hedge: iv_keep_hedge=True closes ONLY the crossing
        short on IV_SL; its hedge stays open (exits MTM/TRAIL/EOD with the
        rest). Pair semantics (IV3) when False.
      * TRAILING LOCK (TL1-TL6): peak of day MTM >= mtm_trail_arm arms
        the trail; thereafter day MTM <= peak - mtm_trail_giveback exits
        ALL open legs (MTM_TRAIL). Checked after SL/target, before IV.
        Either knob <= 0 disables. Returns "trail_armed" for diag.
      * survivors run to EOD (reason EOD) unless MTM TP/SL fires first.
      * mtm_target/mtm_sl/iv_sl_pct <= 0 disable their respective checks.

    Returns {"exits": {leg_id: {"ts","reason","price"}},
             "day_exit_reason", "mtm_final", "peak_mtm", "trough_mtm"}.
    day_exit_reason is the reason that closed the LAST open leg(s).

    ── TSG_BANK_20260911 ── PROFIT BANK (mtm_bank_target > 0): when
    day MTM − bank_base ≥ target, every open SELL leg closes at that
    minute's mark (MTM_BANK); hedges stay. At the NEXT minute the shorts
    re-enter: SAME = same contract at that minute's mark (reuses the
    source leg's mark + IV series); RESTRIKE = restrike_fn(minute,
    opt_type, premium_max) → {"symbol","entry_price","marks":{m:px}}
    or None (not re-entered). bank_base := day MTM at re-entry. New ids
    are "<root>#<n>". Precedence: SL → target → TRAIL → BANK → IV; on the
    re-entry minute the shorts re-enter first, then SL/target/trail
    evaluate the fresh position. Cutoff: no bank if
    the re-entry minute is past bank_reentry_cutoff_ts (same unit as
    `minutes`, i.e. epoch in the runner) or is the EOD
    minute. leg_specs may carry opt_type / premium_max (RESTRIKE needs
    them). Adds "banks", "bank_reentry_fail", "reentries" to the result.
    """
    thr = (iv_sl_pct or 0.0) / 100.0
    # ── IV11 ── per-leg thresholds (decimal) override the flat level; legs
    # absent from a provided dict are unmonitored (no anchor, no trigger).
    def _thr(i: str) -> float:
        return (iv_thresholds.get(i, 0.0) if iv_thresholds is not None
                else thr)
    iv_armed = ((thr > 0 or bool(iv_thresholds))
                and iv_by_minute is not None)
    hedge_map = hedge_map or {}
    spec = {ls["id"]: ls for ls in leg_specs}
    open_ids = [ls["id"] for ls in leg_specs]
    exits: Dict[str, dict] = {}
    realized = 0.0
    peak = float("-inf")
    trough = float("inf")
    last_m = minutes[-1]
    # ── TSG_BANK_20260911 ── state
    bank_on = mtm_bank_target > 0
    bank_mode = "RESTRIKE" if str(bank_mode or "").upper() == "RESTRIKE" else "SAME"
    banks = 0
    bank_fail = 0
    bank_base = 0.0
    pending: Optional[tuple] = None          # (m_next, [closed SELL specs])
    reentries: Dict[str, dict] = {}
    alias: Dict[str, str] = {}               # new_id -> id whose mark/IV series it reuses

    def _mk(i: str, marks: Dict[str, float]) -> float:
        return marks[alias.get(i, i)]

    def _unreal(marks: Dict[str, float]) -> float:
        return sum(leg_mtm(spec[i]["action"], spec[i]["entry_price"],
                           _mk(i, marks), spec[i]["qty"]) for i in open_ids)

    def _close(i: str, m: int, reason: str, marks: Dict[str, float]) -> None:
        nonlocal realized
        realized += leg_mtm(spec[i]["action"], spec[i]["entry_price"],
                            _mk(i, marks), spec[i]["qty"])
        exits[i] = {"ts": m, "reason": reason, "price": _mk(i, marks)}
        open_ids.remove(i)

    day_reason = "EOD"
    # ── TSG_V2_20261216 ── adjustment-buy state
    adj_caps = {k: float(v or 0) for k, v in (adj_caps or {}).items()}
    adj_on = any(v > 0 for v in adj_caps.values())
    adj_delay = max(1, int(adj_delay or 1))
    adj_pend: List[tuple] = []        # (minute, opt_type, src leg id, "IV"|"SL")
    post_sl = False                   # basket stopped; only adjustment buys run on
    # ── TSG_V2_ED2_20261217 ── the noon buy: its own leg, outside the basket (bank, IV, hard-stop
    # scenarios); its MTM (open or booked) joins the day SL and the hard stop.
    nb: Optional[dict] = None
    nb_val = 0.0
    nb_skip = ""

    def _nb_close(m: int, px: float, why: str) -> None:
        nonlocal nb_val
        nb.update(open=False, xts=m, xp=float(px), reason=why)
        nb_val = (float(px) - nb["ep"]) * nb["qty"]

    def _nb_step(m: int) -> None:
        nonlocal nb_val
        if nb is None or not nb["open"] or m <= nb["ets"]:
            return
        hl = nb["hl"].get(m)                       # the candle that closes at m
        if hl is not None and nb["stp"] is not None and hl[1] <= nb["stp"] + 1e-9:
            _nb_close(m, min(nb["stp"], hl[0]), "NOON_BE" if nb["be_on"] else "NOON_SL")
            return
        x = nb["close"].get(m)
        if x is None:
            return
        nb["best"] = max(nb["best"], x)
        nb_val = (x - nb["ep"]) * nb["qty"]
        if noon.get("be_pct") and nb["best"] >= nb["ep"] * (1 + noon["be_pct"] / 100.0) - 1e-9:   # exact +50 % arms
            nb["stp"] = max(nb["stp"] or 0.0, nb["ep"])
            nb["be_on"] = True
        if noon.get("check_ts") is not None and m == noon["check_ts"] and x < nb["ep"]:
            _nb_close(m, x, "NOON_TIME")

    def _nb_open(m: int, day_mtm: float) -> None:
        nonlocal nb, nb_val, nb_skip
        if noon.get("min_mtm") and day_mtm < -float(noon["min_mtm"]):
            nb_skip = "day MTM"
            return
        held = set()
        for i in open_ids:
            s = (reentries.get(i) or {}).get("symbol") or spec[i].get("symbol")
            if s:
                held.add(s)
        rr = None
        try:
            rr = noon["pick_fn"](m, noon["dir"], float(noon["cap"]), held)
        except Exception:
            rr = None
        if not rr:
            nb_skip = "no strike"
            return
        ep = float(rr["price"])
        nb = {"symbol": rr["symbol"], "strike": rr.get("strike"), "expiry": rr.get("expiry"),
              "typ": noon["dir"], "ets": m, "ep": ep, "qty": int(noon["qty"]),
              "close": rr["close"], "hl": rr["hl"], "best": ep, "be_on": False, "open": True,
              "stp": (ep * (1 - float(noon["stop_pct"]) / 100.0) if noon.get("stop_pct") else None),
              "xts": None, "xp": None, "reason": None}
        nb_val = 0.0

    def _nb_clip(m: int, why: str) -> None:
        if nb is not None and nb["open"]:
            _nb_close(m, nb["close"].get(m, nb["ep"]), why)

    # ── TSG_V2_HELD_20261217 ── (DEF-205) the contracts held when a landing at m is picked
    def _held(m: int) -> set:
        out = set()
        for i in open_ids:
            s = (reentries.get(i) or {}).get("symbol") or spec[i].get("symbol")
            if s:
                out.add(s)
        if nb is not None and nb["open"]:
            hl = nb["hl"].get(m)
            if not (m > nb["ets"] and hl is not None and nb["stp"] is not None
                    and hl[1] <= nb["stp"] + 1e-9):   # its stop fills inside this minute: closed first
                out.add(nb["symbol"])
        return out

    def _pick(m: int, ot: str, cap: float) -> Optional[dict]:
        if restrike_fn is None:
            return None
        args = (m, ot, cap, _held(m)) if skip_held else (m, ot, cap)
        try:
            return restrike_fn(*args)
        except Exception:
            return None

    def _adj_sched(mi: int, src: str, kind: str) -> None:
        mn = mi + adj_delay
        if mn >= len(minutes) - 1:
            return                                    # never on / after the EOD minute
        if adj_cutoff_ts is not None and minutes[mn] > adj_cutoff_ts:
            return
        ot = str(spec[src].get("opt_type") or "")
        if adj_caps.get(ot, 0.0) > 0:
            adj_pend.append((minutes[mn], ot, src, kind))

    def _adj_sched_sl(mi: int, m: int) -> None:
        if nb is not None and abs(nb_val) > 1e-9:    # ── TSG_V2_ED2_20261217 ── not while the noon buy shows a P&L
            return
        ls = [x for x in exits if exits[x]["ts"] == m and spec[x]["action"] == "SELL"]
        if ls:
            w = max(ls, key=lambda x: exits[x]["price"] - spec[x]["entry_price"])
            # ── TSG_V2_ED11_20261216 ── no post-SL buy landing before adj_sl_from
            mn = mi + adj_delay
            if (adj_sl_from_ts is not None and mn < len(minutes)
                    and minutes[mn] < adj_sl_from_ts):
                return
            _adj_sched(mi, w, "SL")

    def _adj_exits(m: int, marks: Dict[str, float]) -> None:
        for i in [x for x in list(open_ids) if spec[x].get("adj")]:
            px = _mk(i, marks)
            e = spec[i]["entry_price"]
            spec[i]["adj_best"] = max(spec[i]["adj_best"], px)
            best = spec[i]["adj_best"]
            why = None
            if adj_sl_pct > 0 and px <= e * (1 - adj_sl_pct / 100.0):
                why = "ADJ_SL"
            elif adj_tp_pct > 0 and px >= e * (1 + adj_tp_pct / 100.0):
                why = "ADJ_TP"
            elif (adj_trail_arm_pct > 0 and best >= e * (1 + adj_trail_arm_pct / 100.0)
                  and px <= best * (1 - adj_trail_pct / 100.0)):
                why = "ADJ_TRAIL"
            if why:
                _close(i, m, why, marks)
    # ── TSG_MTM_INTRABAR_FIX1_20261101 ── previous minute's prices per open leg
    # (entry price before the first minute) + whether the hard stop fired.
    prev_px: Dict[str, float] = {ls["id"]: float(ls["entry_price"]) for ls in leg_specs}
    hard_stop = False
    for mi, m in enumerate(minutes):
        marks = marks_by_minute[m]
        # ── TSG_V2_20261216 ── adjustment buys due this minute land first
        if adj_pend:
            for (_m0, ot, src_id, _kind) in [x for x in adj_pend if x[0] == m]:
                rr = _pick(m, ot, adj_caps.get(ot, 0.0))   # ── TSG_V2_HELD_20261217 ──
                if not rr or m not in (rr.get("marks") or {}):
                    continue
                nid = f"{src_id.split('#')[0]}ADJ{len(reentries)}"
                for mm, px in rr["marks"].items():
                    if mm in marks_by_minute and mm >= m:
                        marks_by_minute[mm][nid] = float(px)
                ep = float(rr["marks"][m])
                spec[nid] = dict(spec[src_id], id=nid, action="BUY",
                                 entry_price=ep, adj=True, adj_best=ep)
                open_ids.append(nid)
                reentries[nid] = {"src_id": src_id, "root": src_id.split("#")[0],
                                  "ts": m, "entry_price": ep,
                                  "qty": spec[nid]["qty"], "symbol": rr.get("symbol"),
                                  "strike": rr.get("strike"), "expiry": rr.get("expiry"),
                                  "action": "BUY"}
            adj_pend[:] = [x for x in adj_pend if x[0] != m]
        if post_sl:
            _adj_exits(m, marks)
            continue
        # ── TSG_BANK_20260911 ── pending re-entry lands at this minute
        if pending is not None and pending[0] == m:
            for src in pending[1]:
                root = src["id"].split("#")[0]
                new_id = f"{root}#{banks}"
                if bank_mode == "RESTRIKE":
                    rr = _pick(m, src.get("opt_type", ""),   # ── TSG_V2_HELD_20261217 ──
                               float(src.get("premium_max") or 0))
                    if not rr or m not in (rr.get("marks") or {}):
                        bank_fail += 1
                        continue
                    for mm, px in rr["marks"].items():
                        if mm in marks_by_minute and mm >= m:
                            marks_by_minute[mm][new_id] = float(px)
                    entry_px = float(rr["marks"][m])
                    symbol = rr.get("symbol")
                    extra = {"strike": rr.get("strike"), "expiry": rr.get("expiry")}
                else:
                    alias[new_id] = alias.get(src["id"], src["id"])
                    entry_px = float(marks[alias[new_id]])
                    symbol = None                     # runner: source leg's
                    extra = {}
                spec[new_id] = dict(src, id=new_id, entry_price=entry_px)
                open_ids.append(new_id)
                h = hedge_map.get(src["id"])
                if h:
                    hedge_map[new_id] = h
                reentries[new_id] = {"src_id": src["id"], "root": root,
                                     "ts": m, "entry_price": entry_px,
                                     "qty": spec[new_id]["qty"],
                                     "symbol": symbol, **extra}
            pending = None
            bank_base = realized + _unreal(marks)
        mtm = realized + _unreal(marks)
        peak = max(peak, mtm)
        trough = min(trough, mtm)
        if noon is not None:                          # ── TSG_V2_ED2_20261217 ── own exits first
            _nb_step(m)
        if not open_ids:
            if noon is not None and nb is None and not nb_skip and m == noon["ts"]:
                _nb_open(m, mtm)
            continue          # all closed mid-day; keep peak/trough honest
        # ── TSG_MTM_BASIS_20260821 BEGIN ── SL basis (D2: SL only).
        # DAILY = realized + unrealized (IV6, unchanged default);
        # POSITION = unrealized of OPEN legs only (= mtm - realized) —
        # after a partial IV exit the survivors get a fresh SL runway.
        # mtm_target / trail / peak / trough stay on day MTM by design.
        _sl_mtm = (mtm if mtm_sl_basis != "POSITION" else (mtm - realized)) + nb_val   # ── TSG_V2_ED2_20261217 ── + noon buy
        # ── TSG_MTM_INTRABAR_FIX1_20261101 BEGIN ── replaces the 20261031 range
        # check (it summed every leg's own worst price — short CE high + short
        # PE high + wings at their lows — states no single spot path produces,
        # and it stopped at −SL where live holds until −SL × hard mult).
        # Live (tsg_live_core / tsg_manager) decides −SL on the 1m close (LD2)
        # and has ONE intra-minute check: the HARD STOP, day MTM ≤ −mtm_sl ×
        # mtm_sl_hard_mult on the ~4 s refresh, market exit at once. Modelled:
        #   • level = mtm_sl × max(1, mult); mult ≤ 0 → off (≡ mtm_check close).
        #   • the minute is bounded by two COHERENT scenarios: spot at the top
        #     of the minute (every CE leg at its high, every PE leg at its low,
        #     bought or sold alike) and spot at the bottom (the reverse). Legs
        #     with no fresh range (synthetic, RESTRIKE re-entries, no opt_type)
        #     stay at their mark in both.
        #   • close above the level, a scenario at/below it → exit this minute,
        #     legs interpolated from the close toward that scenario so the
        #     basket lands on −level (where live's hard stop fires).
        #   • close itself at/below the level (minute ran straight through) →
        #     live's hard stop fired inside it: exit at −level, interpolated
        #     from the previous minute's prices toward this close.
        #   • the MTM TARGET is never checked intrabar (live: close only).
        #     Trail / IV / bank stay on the close.
        # Fills at the level are a floor — live market fills slip on fast
        # minutes (parity ledger "Exit fills").
        _hard = (mtm_sl * max(1.0, float(mtm_sl_hard_mult))
                 if (mtm_check == "intrabar" and mtm_sl > 0
                     and (mtm_sl_hard_mult or 0) > 0) else 0.0)
        if _hard > 0:
            _base = 0.0 if mtm_sl_basis != "POSITION" else realized
            _ad = (adverse_by_minute or {}).get(m) or {}

            def _scen(i, up):
                hl = _ad.get(alias.get(i, i))
                ot = str(spec[i].get("opt_type") or "").upper()
                if not hl or ot not in ("CE", "PE"):
                    return _mk(i, marks)
                hi, lo = hl
                return hi if (ot == "CE") == up else lo

            def _bv(prices):                       # ── TSG_V2_ED2_20261217 ── + the noon buy (on its close)
                return nb_val + realized - _base + sum(
                    leg_mtm(spec[i]["action"], spec[i]["entry_price"], prices[i], spec[i]["qty"])
                    for i in open_ids)

            def _walk(frm, to, goal):
                fv, tv = _bv(frm), _bv(to)
                a = (fv - goal) / (fv - tv) if fv != tv else 1.0
                a = min(1.0, max(0.0, a))
                # paisa-rounded like every booked price, so gross P&L stays exact
                # under lot scaling (basket lands within ±½ paisa × qty per leg)
                return {alias.get(i, i): round(frm[i] + a * (to[i] - frm[i]), 2) for i in open_ids}

            _now = {i: _mk(i, marks) for i in open_ids}
            _goal = -_hard
            _hit = None
            if _sl_mtm <= _goal:
                _hit = _walk({i: prev_px.get(i, _now[i]) for i in open_ids}, _now, _goal)
            elif _ad:
                _up = {i: _scen(i, True) for i in open_ids}
                _dn = {i: _scen(i, False) for i in open_ids}
                _vu, _vd = _bv(_up), _bv(_dn)
                _w, _wp = (_vu, _up) if _vu <= _vd else (_vd, _dn)
                if _w <= _goal:
                    _hit = _walk(_now, _wp, _goal)
            if _hit is not None:
                for i in list(open_ids):
                    _close(i, m, "MTM_SL", {**marks, **_hit})
                _nb_clip(m, "MTM_SL")              # ── TSG_V2_ED2_20261217 ──
                day_reason = "MTM_SL"
                hard_stop = True
                if adj_on and adj_after_sl:          # ── TSG_V2_20261216 ──
                    _adj_sched_sl(mi, m)
                    post_sl = True
                    continue
                break
        prev_px = {i: _mk(i, marks) for i in open_ids}
        # ── TSG_MTM_INTRABAR_FIX1_20261101 END ──
        if mtm_sl > 0 and _sl_mtm <= -mtm_sl:
            # ── TSG_MTM_BASIS_20260821 END ──
            for i in list(open_ids):
                _close(i, m, "MTM_SL", marks)
            _nb_clip(m, "MTM_SL")                  # ── TSG_V2_ED2_20261217 ──
            day_reason = "MTM_SL"
            if adj_on and adj_after_sl:              # ── TSG_V2_20261216 ──
                _adj_sched_sl(mi, m)
                post_sl = True
                continue
            break
        if mtm_target > 0 and mtm >= mtm_target:
            for i in list(open_ids):
                _close(i, m, "MTM_TARGET", marks)
            _nb_clip(m, "MTM_TARGET")              # ── TSG_V2_ED2_20261217 ──
            day_reason = "MTM_TARGET"
            break
        if (mtm_trail_arm > 0 and mtm_trail_giveback > 0
                and peak >= mtm_trail_arm
                and mtm <= peak - mtm_trail_giveback):
            for i in list(open_ids):
                _close(i, m, "MTM_TRAIL", marks)
            _nb_clip(m, "MTM_TRAIL")               # ── TSG_V2_ED2_20261217 ──
            day_reason = "MTM_TRAIL"
            break
        if noon is not None and nb is None and not nb_skip and m == noon["ts"]:   # ── TSG_V2_ED2_20261217 ── after the day's stops
            _nb_open(m, mtm)
        # ── TSG_BANK_20260911 ── bank the open shorts, re-enter next minute
        if (bank_on and pending is None
                and (bank_max_per_day <= 0 or banks < bank_max_per_day)
                and (mtm - bank_base) >= mtm_bank_target):
            m_next = minutes[mi + 1] if mi + 1 < len(minutes) else None
            shorts = [i for i in open_ids if spec[i]["action"] == "SELL"]
            if (shorts and m_next is not None and m_next < last_m
                    and (bank_reentry_cutoff_ts is None
                         or m_next <= bank_reentry_cutoff_ts)):   # ── TSG_BANK_FIX1_20260911 ──
                closed = [spec[i] for i in shorts]
                for i in shorts:
                    _close(i, m, "MTM_BANK", marks)
                banks += 1
                pending = (m_next, closed)
        if adj_on:                                   # ── TSG_V2_20261216 ──
            _adj_exits(m, marks)
        if iv_armed:
            ivs = iv_by_minute.get(m) or {}
            crossed = [i for i in list(open_ids)
                       if spec[i]["action"] == "SELL"
                       and ivs.get(alias.get(i, i)) is not None
                       and _thr(alias.get(i, i)) > 0
                       and ivs[alias.get(i, i)] >= _thr(alias.get(i, i))
                       and _mk(i, marks) > spec[i]["entry_price"]]   # IV9/IV11 (alias: TSG_BANK_20260911)
            if crossed:
                for i in crossed:
                    if i in open_ids:
                        _close(i, m, "IV_SL", marks)
                    if iv_keep_hedge:
                        continue          # IV12: wing rides on
                    h = hedge_map.get(i)
                    if h and h in open_ids:
                        _close(h, m, "IV_SL_HEDGE", marks)
                if adj_on and adj_after_iv:          # ── TSG_V2_20261216 ──
                    for i in crossed:
                        _adj_sched(mi, i, "IV")
                iv_armed = False                      # IV4: one-shot
                if not open_ids:
                    day_reason = "IV_SL"
    for i in list(open_ids):                          # EOD square-off
        _close(i, last_m, "EOD", marks_by_minute[last_m])
    _nb_clip(last_m, "EOD")                          # ── TSG_V2_ED2_20261217 ──
    mtm_final = realized
    peak = max(peak, mtm_final)
    trough = min(trough, mtm_final)
    return {"exits": exits, "day_exit_reason": day_reason,
            "mtm_final": mtm_final, "peak_mtm": peak, "trough_mtm": trough,
            "trail_armed": (mtm_trail_arm > 0 and peak >= mtm_trail_arm),
            "hard_stop": hard_stop,   # ── TSG_MTM_INTRABAR_FIX1_20261101 ──
            # ── TSG_BANK_20260911 ──
            "banks": banks, "bank_reentry_fail": bank_fail,
            "reentries": reentries,
            # ── TSG_V2_ED2_20261217 ── the noon buy (None = not taken; noon_skip says why when it was due)
            "noon": (None if nb is None else {k: nb[k] for k in ("symbol", "strike", "expiry", "typ", "ets",
                                                                 "ep", "xts", "xp", "reason", "qty")}),
            "noon_skip": nb_skip}


# ──────────────────────────────────────────────────────────────────────
# summary — same key surface as IC's so every downstream reader
# (persist_run summary_json, results panel, run comparison) just works.
# ──────────────────────────────────────────────────────────────────────
def _empty_summary() -> dict:
    return {"total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0,
            "gross_pnl": 0.0, "total_charges": 0.0, "net_pnl": 0.0,
            "max_drawdown": 0.0, "ambiguous_fills": 0}


def _summarize(trades: List[ICTrade], diag: dict) -> dict:
    closed = [t for t in trades if t.exit_price is not None]
    if not closed:
        s = _empty_summary()
        s["diag_tsg"] = diag
        return s
    nets = [t.net_pnl for t in closed]
    eq = peak = mdd = 0.0
    for t in sorted(closed, key=lambda x: (x.entry_ts or 0, x.condition)):
        eq += t.net_pnl
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    wins = sum(1 for n in nets if n > 0)
    losses = sum(1 for n in nets if n < 0)

    syn = [t for t in closed if t.synthetic]
    real = [t for t in closed if not t.synthetic]
    diag["syn_legs"] = len(syn)
    diag["real_legs"] = len(real)
    diag["syn_pnl_gross"] = round(sum(t.pnl for t in syn), 2)
    diag["real_pnl_gross"] = round(sum(t.pnl for t in real), 2)
    diag["syn_pnl_net"] = round(sum(t.net_pnl for t in syn), 2)
    diag["real_pnl_net"] = round(sum(t.net_pnl for t in real), 2)
    _tot = sum(abs(t.pnl) for t in closed) or 1.0
    diag["syn_pnl_share_pct"] = round(
        100.0 * sum(abs(t.pnl) for t in syn) / _tot, 2)

    return {
        "total_trades": len(closed), "wins": wins, "losses": losses,
        "win_rate": round(100.0 * wins / len(closed), 2),
        "gross_pnl": round(sum(t.pnl for t in closed), 2),
        "total_charges": round(sum(t.charges for t in closed), 2),
        "net_pnl": round(sum(nets), 2),
        "max_drawdown": round(mdd, 2),
        "ambiguous_fills": 0,     # TSG has no level fills → never ambiguous
        "syn_pnl_net": diag["syn_pnl_net"],
        "real_pnl_net": diag["real_pnl_net"],
        "syn_pnl_share_pct": diag["syn_pnl_share_pct"],
        "diag_tsg": diag,
    }


# ──────────────────────────────────────────────────────────────────────
# runner
# ──────────────────────────────────────────────────────────────────────
def run_tsg_backtest(
    *,
    db_path: str,
    strategy_id: str,           # "TSG_V1"
    underlying: str,            # "NIFTY"
    date_from: date,
    date_to: date,
    config_override: Optional[dict] = None,
    progress_cb: Optional[Callable[[dict], None]] = None,
    cancel_cb: Optional[Callable[[], bool]] = None,
) -> Dict:
    try:
        from app.event_bus.audit_logger import audit_muted
        with audit_muted():
            return _run_tsg_backtest_impl(
                db_path=db_path, strategy_id=strategy_id,
                underlying=underlying, date_from=date_from, date_to=date_to,
                config_override=config_override,
                progress_cb=progress_cb, cancel_cb=cancel_cb)
    except ImportError:
        return _run_tsg_backtest_impl(
            db_path=db_path, strategy_id=strategy_id, underlying=underlying,
            date_from=date_from, date_to=date_to,
            config_override=config_override,
            progress_cb=progress_cb, cancel_cb=cancel_cb)


def _run_tsg_backtest_impl(
    *,
    db_path: str,
    strategy_id: str,
    underlying: str,
    date_from: date,
    date_to: date,
    config_override: Optional[dict] = None,
    progress_cb: Optional[Callable[[dict], None]] = None,
    cancel_cb: Optional[Callable[[], bool]] = None,
) -> Dict:
    """config keys:
      entry_time       "HH:MM"  (default "09:16") — fills at prev-candle close
      exit_time        "HH:MM"  (default "15:25") — EOD square-off
      mtm_target       float ₹  (default 5000; 0 = disabled)
      mtm_sl           float ₹  POSITIVE (default 0 = disabled); exit ALL
                       legs when combined MTM <= -mtm_sl (reason MTM_SL)
      mtm_sl_per_lot   float ₹ PER LOT (── TSG_SL_PER_LOT_20261015 ──).
                       Present → each day's SL = this × that day's SELL-leg
                       lots (after DTE × lots and lot compounding; the
                       'fixed ₹' toggle does not freeze it) and mtm_sl is
                       ignored. 0 = off. Absent → mtm_sl, unchanged.
      mtm_sl_basis     "DAILY"|"POSITION" (default DAILY); DAILY = day
                       MTM (realized + unrealized, IV6); POSITION =
                       unrealized of open legs only. SL only
                       (── TSG_MTM_BASIS_20260821 ──)
      mtm_check        "intrabar"|"close" (default intrabar) ── TSG_MTM_INTRABAR_20261031 /
                       FIX1_20261101 ── intrabar adds live's intra-minute HARD
                       STOP: coherent spot-up / spot-down bound of the minute
                       at/below −SL × mtm_sl_hard_mult → exit at that level.
                       close = the per-minute-close check only (runs < 31 Oct).
      mtm_sl_hard_mult float (default 1.05, live's default; 0 = off,
                       clamped ≥ 1). The −SL check itself stays on the close.
      iv_sl_pct        float %  (default 0 = disabled); per-minute implied
                       vol of a SELL leg >= this level exits that short +
                       its hedge (IV_SL / IV_SL_HEDGE), one-shot per day
      min_entry_iv     decimal (default 0 = off); IV13 entry-IV floor:
                       mean of shorts' solved ENTRY IVs below this → day
                       skipped (needs iv_sl_delta_pts > 0 for anchors)
      iv_keep_hedge    bool (default false); IV12: IV_SL closes ONLY the
                       crossing short — its hedge wing stays open to
                       MTM/EOD (no IV_SL_HEDGE rows in this mode)
      mtm_trail_arm    float ₹ (default 0 = off); day-MTM peak >= arm
                       activates the trail (TL1-TL6)
      mtm_trail_giveback float ₹; once armed, day MTM <= peak - giveback
                       exits ALL open legs (MTM_TRAIL)
      iv_sl_delta_pts  float vol-points (default 0 = off); RELATIVE IV SL:
                       per-leg trigger = entry IV + delta/100 (IV11).
                       Precedence over iv_sl_pct. IV9/IV10 unchanged.
      parallel_workers int (default 1 = serial). N>1 shards the date range
                       into N contiguous chunks run in separate processes
                       (days are independent in TSG — no carry). Results
                       are IDENTICAL to serial; only wall-clock changes.
                       Requires the freeze_support() guard in main.py in
                       the running bundle. Children are forced serial.
      legs             list of up to 4 leg dicts (see DEFAULT_TSG_LEGS)
      mtm_bank_target  float ₹ (default 0 = off) ── TSG_BANK_20260911 ──
                       day MTM − bank_base ≥ target closes the open SELL
                       legs (MTM_BANK); they re-enter next minute
      mtm_bank_per_lot float ₹ PER LOT (── TSG2_BANK_PER_LOT_20261219 ──, DEF-225).
                       Present (any number, 0 = off) → the bank target is
                       this × the day's SELL-leg lots (after DTE × lots and
                       compounding), as live sets it, and mtm_bank_target is
                       not read. Absent / blank → mtm_bank_target, one figure
                       for the run (a run saved before this replays the same).
      bank_mode        "SAME" | "RESTRIKE" (default SAME): same contracts
                       vs fresh premium-cap selection from the ladder
      bank_max_per_day int (default 0 = unlimited)
      bank_reentry_cutoff "HH:MM" (default 14:30): no bank when the
                       re-entry minute would be later than this
      skew_mult        float (default 1.0) — WING synthetic premiums
      short_skew_mult  float (default 1.0) — SHORT synthetic premiums
                       (IC's adjust_skew_mult doctrine: one multiplier tuned
                       for a ₹5 wing is the wrong correction for an ₹85 leg)
    """
    from app.backtest.data.candle_source import CandleSource
    from app.event_bus.audit_logger import write_audit_log
    try:
        from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    except ImportError:
        from app.backtest.engine.backtest_selector import expected_expiry_for_day

    cfg = config_override or {}
    if strategy_id == "TSG_V2":   # ── TSG_V2_20261216 ── the edition's rules fill any key a caller left out
        _v2d = dict(TSG_V2_BT_DEFAULTS)
        # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) a config that names the bank as a run total and no
        # per-lot figure (every run saved before this change) keeps its total: the default per lot stays out.
        if "mtm_bank_target" in cfg and _blank(cfg.get("mtm_bank_per_lot")):
            _v2d.pop("mtm_bank_per_lot", None)
        cfg = {**_v2d, **cfg}
    entry_min = _hm_to_min(cfg.get("entry_time", "09:16"), 9 * 60 + 16)
    exit_min = _hm_to_min(cfg.get("exit_time", "15:25"), 15 * 60 + 25)
    mtm_target = float(cfg.get("mtm_target", 5000) or 0)
    mtm_sl = abs(float(cfg.get("mtm_sl", 0) or 0))   # sign-tolerant: -2500 ≡ 2500
    # ── TSG_SL_PER_LOT_20261015 ── per-lot SL wins over the basket total
    _sl_pl_raw = cfg.get("mtm_sl_per_lot")
    sl_per_lot = (None if _sl_pl_raw is None or str(_sl_pl_raw).strip() == ""
                  else abs(float(_sl_pl_raw or 0)))

    def _tsg_sell_lots(_legs) -> int:
        return max([int(l.get("lots") or 0) for l in _legs
                    if str(l.get("action", "")).upper() == "SELL"] or [0])
    # ── TSG_MTM_BASIS_20260821 ── anything not exactly "POSITION"
    # normalizes to "DAILY" (fail-closed to current IV6 semantics).
    # ── TSG_MTM_INTRABAR_20261031 ── default intrabar (matches the live engine);
    # "close" reproduces the per-minute-close check every earlier run used.
    mtm_check = "close" if str(cfg.get("mtm_check", "intrabar")).lower() == "close" else "intrabar"
    # ── TSG_MTM_INTRABAR_FIX1_20261101 ── same key + default as live
    # (strategy_loader TSG_HARD_STOP_20260911): intrabar = live's hard stop at
    # −SL × this; 0 = no intra-minute stop (≡ close). Clamped ≥ 1 in the core.
    _hm_raw = cfg.get("mtm_sl_hard_mult", 1.05)
    try:
        mtm_sl_hard_mult = abs(float(1.05 if _hm_raw in (None, "") else _hm_raw))
    except (TypeError, ValueError):
        mtm_sl_hard_mult = 1.05
    mtm_sl_basis = ("POSITION" if str(cfg.get("mtm_sl_basis", "DAILY")
                    or "DAILY").strip().upper() == "POSITION" else "DAILY")
    iv_sl_pct = abs(float(cfg.get("iv_sl_pct", 0) or 0))
    iv_sl_delta_pts = abs(float(cfg.get("iv_sl_delta_pts", 0) or 0))
    mtm_trail_arm = abs(float(cfg.get("mtm_trail_arm", 0) or 0))
    iv_keep_hedge = bool(cfg.get("iv_keep_hedge", False))
    min_entry_iv = abs(float(cfg.get("min_entry_iv", 0) or 0))
    mtm_trail_giveback = abs(float(cfg.get("mtm_trail_giveback", 0) or 0))
    iv_active = iv_sl_delta_pts > 0 or iv_sl_pct > 0
    parallel_workers = int(cfg.get("parallel_workers", 1) or 1)
    # ── TSG_BANK_20260911 ──
    mtm_bank_target = abs(float(cfg.get("mtm_bank_target", 0) or 0))
    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) per lot wins over the run total, as the SL's per lot does
    bank_per_lot = (None if _blank(cfg.get("mtm_bank_per_lot"))
                    else abs(float(cfg.get("mtm_bank_per_lot") or 0)))
    bank_mode = ("RESTRIKE" if str(cfg.get("bank_mode", "SAME") or "SAME")
                 .strip().upper() == "RESTRIKE" else "SAME")
    bank_max_per_day = max(0, int(cfg.get("bank_max_per_day", 0) or 0))
    bank_cutoff_min = _hm_to_min(cfg.get("bank_reentry_cutoff", "14:30"),
                                 14 * 60 + 30)
    bank_diag_level = mtm_bank_target if mtm_bank_target > 0 else 1000.0
    # ── TSG_V2_20261216 ── adjustment BUY after a stop (module note)
    adj_caps = {"CE": abs(float(cfg.get("adj_buy_ce_max", 0) or 0)),
                "PE": abs(float(cfg.get("adj_buy_pe_max", 0) or 0))}
    adj_after_iv = bool(cfg.get("adj_after_iv_sl", True))
    adj_after_sl = bool(cfg.get("adj_after_mtm_sl", False))
    adj_sl_pct = abs(float(cfg.get("adj_sl_pct", 0) or 0))
    adj_tp_pct = abs(float(cfg.get("adj_tp_pct", 0) or 0))
    adj_trail_arm_pct = abs(float(cfg.get("adj_trail_arm_pct", 0) or 0))
    adj_trail_pct = abs(float(cfg.get("adj_trail_giveback_pct", 25) or 0))
    adj_delay = max(1, int(cfg.get("adj_delay_min", 1) or 1))
    _adj_cut = str(cfg.get("adj_cutoff", "") or "").strip()
    adj_cutoff_min = _hm_to_min(_adj_cut, -1) if _adj_cut else -1
    adj_cutoff_min = None if adj_cutoff_min < 0 else adj_cutoff_min
    _adj_from = str(cfg.get("adj_sl_from", "") or "").strip()   # ── TSG_V2_ED11_20261216 ──
    adj_sl_from_min = _hm_to_min(_adj_from, -1) if _adj_from else -1
    adj_sl_from_min = None if adj_sl_from_min < 0 else adj_sl_from_min
    # ── TSG_V2_ED2_20261217 ── Edition 2 (module note); every key is off when absent (TSG_V1)
    wing_max_away = abs(float(cfg.get("wing_max_away", 0) or 0))
    adj_sl_expiry_only = bool(cfg.get("adj_sl_expiry_only", False))
    noon_on = bool(cfg.get("noon_buy", False))
    noon_min = _hm_to_min(cfg.get("noon_time", "12:00") or "12:00", 12 * 60)
    noon_move = abs(float(cfg.get("noon_move_pct", 0.25) or 0))
    noon_cap = abs(float(cfg.get("noon_cap", 120) or 0))
    noon_stop = abs(float(cfg.get("noon_stop_pct", 40) or 0))
    noon_be = abs(float(cfg.get("noon_be_pct", 50) or 0))
    _nchk = str(cfg.get("noon_check", "13:30") or "").strip()
    noon_check_min = _hm_to_min(_nchk, -1) if _nchk else -1
    noon_min_pl = abs(float(cfg.get("noon_min_mtm_per_lot", 2000) or 0))
    from app.backtest.engine.dte_lots import parse_dte_lot_mult   # ── DTE_LOT_MULT_20260911 ──
    dte_lot_mult = parse_dte_lot_mult(cfg.get("dte_lot_mult"))
    skew_mult = float(cfg.get("skew_mult", 1.0) or 1.0)
    short_skew_mult = float(cfg.get("short_skew_mult", 1.0) or 1.0)

    raw_legs = cfg.get("legs") or DEFAULT_TSG_LEGS
    legs_cfg = [norm_tsg_leg(l) for l in raw_legs if int(l.get("lots") or 0) > 0]
    from app.backtest.engine.lot_compounding import LotCompounder as _LotComp   # ── LOT_COMP_20260924 ──
    _comp = _LotComp(cfg, date_from, max((int(l["lots"]) for l in legs_cfg), default=0))
    if sl_per_lot is not None:   # ── TSG_SL_PER_LOT_20261015 ── base-day total (reporting)
        mtm_sl = sl_per_lot * _tsg_sell_lots(legs_cfg)
    if bank_per_lot is not None:   # ── TSG2_BANK_PER_LOT_20261219 ── base-day total (reporting)
        mtm_bank_target = bank_per_lot * _tsg_sell_lots(legs_cfg)
        bank_diag_level = mtm_bank_target if mtm_bank_target > 0 else 1000.0
    _comp_rs0 = (mtm_target, mtm_sl, mtm_trail_arm, mtm_trail_giveback, mtm_bank_target)
    if not any(l["action"] == "SELL" for l in legs_cfg):
        return {"run_id": None, "aborted": True,
                "reason": f"{strategy_id} needs at least one SELL leg with lots > 0",
                "trades": [], "summary": _empty_summary(),
                "config": cfg, "strategy_id": strategy_id}
    if exit_min <= entry_min:
        return {"run_id": None, "aborted": True,
                "reason": f"{strategy_id}: exit_time must be after entry_time",
                "trades": [], "summary": _empty_summary(),
                "config": cfg, "strategy_id": strategy_id}

    charges_short, charges_long = _resolve_charges()

    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    src = CandleSource(db_path)

    lo_all = _day_start_epoch(date_from)
    hi_all = _day_start_epoch(date_to) + 86400
    rows = _cs.option_day_rows(cur, underlying, lo_all, hi_all)   # ── COMPACT_CANDLES_20261225 ── the same days, in either format
    sim_days = [date.fromisoformat(r["d"]) for r in rows]
    if not sim_days:
        conn.close()
        try:
            src.close()
        except Exception:
            pass
        return {"run_id": None, "aborted": True,
                "reason": f"no {underlying} option data in range",
                "trades": [], "summary": _empty_summary(),
                "config": cfg, "strategy_id": strategy_id}

    # ── TSG_PARALLEL BEGIN ── shard the day range across processes.
    # Each worker re-enters THIS impl over a contiguous date slice with
    # workers forced to 1 — so per-day logic is byte-identical to serial by
    # construction. Parent merges trades + integer diag counters and
    # re-summarizes. Cancel is honoured between chunk completions.
    if parallel_workers > 1 and len(sim_days) >= parallel_workers * 2 and _comp.mode != "equity":   # ── LOT_COMP_EQ_20260924 ── equity sizing runs serially
        conn.close()
        try:
            src.close()
        except Exception:
            pass
        import math as _math
        import multiprocessing as _mp
        from concurrent.futures import ProcessPoolExecutor, as_completed
        n = min(parallel_workers, 8)
        step = _math.ceil(len(sim_days) / n)
        chunks = [sim_days[i:i + step] for i in range(0, len(sim_days), step)]
        child_cfg = dict(cfg)
        child_cfg["parallel_workers"] = 1
        child_cfg.setdefault("lot_comp_anchor", date_from.isoformat())   # ── LOT_COMP_20260924 ── shards tier off the RUN start
        merged_trades: List[ICTrade] = []
        merged_diag: Dict[str, float] = {}
        days_done = 0
        try:
            with ProcessPoolExecutor(
                    max_workers=n,
                    mp_context=_mp.get_context("spawn")) as pool:
                futs = {pool.submit(
                    _tsg_parallel_worker, db_path, strategy_id, underlying,
                    ch[0].isoformat(), ch[-1].isoformat(), child_cfg): ch
                    for ch in chunks}
                for fut in as_completed(futs):
                    if cancel_cb and cancel_cb():
                        pool.shutdown(wait=False, cancel_futures=True)
                        break
                    out = fut.result()
                    merged_trades.extend(out["trades"])
                    for k, v in out["diag"].items():
                        if isinstance(v, bool) or not isinstance(v, int):
                            continue          # params/floats: parent's own
                        merged_diag[k] = merged_diag.get(k, 0) + v
                    days_done += len(futs[fut])
                    if progress_cb:
                        progress_cb({"day": days_done,
                                     "total_days": len(sim_days),
                                     "date": futs[fut][-1].isoformat()})
        except Exception as exc:
            # spawn unavailable / worker crash → loud, not silent-serial:
            # a silent fallback would mask a missing freeze_support guard.
            return {"run_id": None, "aborted": True,
                    "reason": f"{strategy_id} parallel execution failed: "
                              f"{exc!r} — rerun with parallel_workers=1",
                    "trades": [], "summary": _empty_summary(),
                    "config": cfg, "strategy_id": strategy_id}
        merged_trades.sort(key=lambda t: (t.entry_ts or 0, t.condition))
        base_diag = {
            "days_total": len(sim_days),
            "mtm_target": mtm_target, "mtm_sl": mtm_sl,
            "mtm_sl_basis": mtm_sl_basis,   # ── TSG_MTM_BASIS_20260821 ──
            "mtm_check": mtm_check,         # ── TSG_MTM_INTRABAR_20261031 ──
            "mtm_sl_hard_mult": mtm_sl_hard_mult,   # ── TSG_MTM_INTRABAR_FIX1_20261101 ──
            "iv_sl_pct": iv_sl_pct, "parallel_workers": n,
            "skew_mult": skew_mult, "short_skew_mult": short_skew_mult,
        }
        if sl_per_lot is not None:   # ── TSG_SL_PER_LOT_20261015 ──
            base_diag["mtm_sl_per_lot"] = sl_per_lot
        if bank_per_lot is not None:   # ── TSG2_BANK_PER_LOT_20261219 ──
            base_diag["mtm_bank_per_lot"] = bank_per_lot
        for k, v in merged_diag.items():
            if k != "days_total":
                base_diag[k] = v
        summary = _summarize(merged_trades, base_diag)
        write_audit_log(
            f"[BACKTEST][{strategy_id}] {underlying} {date_from}→{date_to}: "
            f"PARALLEL x{n}, {base_diag.get('days_entered', 0)}/"
            f"{len(sim_days)} days entered, {len(merged_trades)} leg-trades, "
            f"net {summary['net_pnl']}")
        return {"run_id": str(uuid.uuid4()), "summary": summary,
                "config": cfg, "trades": merged_trades,
                "strategy_id": strategy_id}
    # ── TSG_PARALLEL END ──

    diag = {
        "days_total": len(sim_days), "days_entered": 0,
        "days_uncovered": 0, "days_no_short_strike": 0,
        "days_chain_gap": 0,            # ── CHAIN_GAP_20261126 ──
        # ── DTE_LOT_MULT_20260911 ──
        "dte_lot_mult": {str(k): v for k, v in dte_lot_mult.items()},
        "dte_skipped_days": 0, "dte_scaled_days": 0, "dte_unknown_days": 0,
        "days_no_entry_price": 0,
        "wing_fallback_days": 0, "wing_absent_days": 0,
        "mtm_target": mtm_target, "mtm_sl": mtm_sl,
        **({"mtm_sl_per_lot": sl_per_lot} if sl_per_lot is not None else {}),   # ── TSG_SL_PER_LOT_20261015 ──
        "mtm_sl_basis": mtm_sl_basis,   # ── TSG_MTM_BASIS_20260821 ──
        "mtm_check": mtm_check,         # ── TSG_MTM_INTRABAR_20261031 ──
        "mtm_sl_hard_mult": mtm_sl_hard_mult, "mtm_hard_stop_days": 0,   # ── TSG_MTM_INTRABAR_FIX1_20261101 ──
        "iv_sl_pct": iv_sl_pct, "iv_sl_delta_pts": iv_sl_delta_pts,
        "iv_mode": ("delta" if iv_sl_delta_pts > 0 else
                    "absolute" if iv_sl_pct > 0 else "off"),
        "iv_entry_solve_fail": 0,
        "mtm_trail_arm": mtm_trail_arm,
        "mtm_trail_giveback": mtm_trail_giveback,
        "mtm_trail_exit_days": 0, "trail_armed_days": 0,
        "iv_keep_hedge": iv_keep_hedge, "iv_kept_hedges": 0,
        "min_entry_iv": min_entry_iv,
        "iv_filter_skipped_days": 0, "iv_filter_open_days": 0,
        "mtm_exit_days": 0, "mtm_sl_exit_days": 0, "eod_exit_days": 0,
        # ── TSG_BANK_20260911 ──
        "mtm_bank_target": mtm_bank_target, "bank_mode": bank_mode,
        **({"mtm_bank_per_lot": bank_per_lot} if bank_per_lot is not None else {}),   # ── TSG2_BANK_PER_LOT_20261219 ── then mtm_bank_target = the base-day total
        "bank_max_per_day": bank_max_per_day,
        "bank_reentry_cutoff": cfg.get("bank_reentry_cutoff", "14:30"),
        "bank_events": 0, "bank_days": 0, "bank_reentry_fail": 0,
        "bank_reentry_legs": 0,
        "adj_buy_legs": 0,                     # ── TSG_V2_20261216 ──
        "bank_sl_basis_warning": bool(mtm_bank_target > 0
                                      and mtm_sl_basis != "POSITION"),
        "bank_diag_level": bank_diag_level,
        "peak_ge_level_days": 0,               # day peak MTM ≥ level
        "peak_ge_level_closed_below_days": 0,  # …and closed below the level
        "peak_ge_level_neg_close_days": 0,     # …and closed negative
        "iv_sl_days": 0, "iv_sl_legs": 0, "iv_sl_hedge_legs": 0,
        "iv_solve_fail_minutes": 0,
        "mtm_stale_marks": 0,        # real-leg carry-forward marks (D11)
        "mtm_no_spot_minutes": 0,    # synth mark carried: no parity spot
        "skew_mult": skew_mult, "short_skew_mult": short_skew_mult,
        "syn_short_days": 0, "syn_short_legs": 0, "syn_short_fail": 0,
        "syn_wing_days": 0, "syn_wing_legs": 0, "syn_wing_fail": 0,
        # populated by _summarize
        "syn_legs": 0, "real_legs": 0,
        "syn_pnl_gross": 0.0, "real_pnl_gross": 0.0,
        "syn_pnl_net": 0.0, "real_pnl_net": 0.0, "syn_pnl_share_pct": 0.0,
    }
    trades: List[ICTrade] = []

    def _emit(*, leg: dict, symbol: str, strike, expiry, entry_ts: int,
              entry_price: float, exit_ts: int, exit_price: float,
              exit_reason: str, synthetic: bool, synth_kind: Optional[str]
              ) -> None:
        """One leg → one ICTrade row. Charges direction-aware, exactly the
        IC convention, so persist_run's non-hedge branch reads it as-is."""
        qty = int(leg["lots"]) * LOT_SIZE
        gross = leg_mtm(leg["action"], entry_price, exit_price, qty)
        charges = 0.0
        fn = charges_short if leg["action"] == "SELL" else charges_long
        if fn is not None:
            try:
                cr = fn(entry_price=entry_price, exit_price=exit_price, qty=qty)
                charges = float(getattr(cr, "total_charges", 0.0))
                gross = float(getattr(cr, "gross_pnl", gross))
            except Exception:
                charges = 0.0
        tag = leg["id"] + ("·SYN" if synthetic else "")
        trades.append(ICTrade(
            tradingsymbol=symbol, symbol=symbol,
            instrument_type=leg["opt_type"],
            strike=strike, expiry=expiry,
            direction=leg["action"],
            entry_ts=entry_ts, entry_price=round(entry_price, 2),
            sl=None, tp=None,                      # TSG: no per-leg levels
            exit_ts=exit_ts, exit_price=round(exit_price, 2),
            exit_reason=exit_reason, qty=qty,
            condition=tag, ambiguous_fill=False,
            pnl=round(gross, 2), charges=round(charges, 2),
            net_pnl=round(gross - charges, 2),
            gross=round(gross, 2), net=round(gross - charges, 2),
            ambiguous=False,
            synthetic=synthetic, synth_kind=synth_kind,
        ))

    # ── DTE_LOT_MULT_20260911 ── corpus trading-day calendar (sessions)
    _dte_cal: List[str] = []
    if dte_lot_mult:
        from app.backtest.repo.trading_calendar import trading_dates as _td
        _dte_cal = _td(underlying, db_path)
        if not _dte_cal:
            write_audit_log(f"[BACKTEST][{strategy_id}] dte_lot_mult set but the "
                            f"corpus calendar is empty — multiplier ignored")
    from app.backtest.engine.dte_lots import lots_for_day as _lots_for_day, dte_for_day as _dte_for_day

    for di, d in enumerate(sim_days, start=1):
        if cancel_cb and cancel_cb():
            break
        if progress_cb:
            progress_cb({"day": di, "total_days": len(sim_days),
                         "date": d.isoformat()})

        day_start = _day_start_epoch(d)
        entry_ts = day_start + entry_min * 60
        eod_ts = day_start + exit_min * 60

        universe = src.contracts_active_on_day(underlying, day_start)
        if not universe:
            diag["days_uncovered"] += 1
            continue
        want_expiry = expected_expiry_for_day(d).isoformat()
        week = [c for c in universe if c.get("expiry") == want_expiry]
        if not week:
            diag["days_uncovered"] += 1
            write_audit_log(f"[BACKTEST][{strategy_id}] {d}: expected expiry "
                            f"{want_expiry} not in corpus — day skipped")
            continue
        # ── DTE_LOT_MULT_20260911 ── per-day leg lots (0 = skip)
        _legs_day = legs_cfg
        if dte_lot_mult:
            _dte = _dte_for_day(_dte_cal, d.isoformat(), want_expiry) if _dte_cal else None
            _l1, _tag = _lots_for_day(1, dte_lot_mult, _dte)
            if _tag == "skip":
                diag["dte_skipped_days"] += 1
                continue
            if _tag == "scaled":
                diag["dte_scaled_days"] += 1
                _m = float(dte_lot_mult.get(int(_dte)))
                _legs_day = [dict(l, lots=max(1, int(round(int(l["lots"]) * _m))))
                             for l in legs_cfg]
            elif _tag == "unknown":
                diag["dte_unknown_days"] += 1

        _comp.begin_day(d, trades)   # ── LOT_COMP_EQ_20260924 ── equity mode re-sizes from realised net
        # ── LOT_COMP_20260924 ── today's leg lots (on top of DTE) + ₹ basket knobs
        if _comp.on:
            _legs_day = _comp.scale_legs(_legs_day, d)
            mtm_target = _comp.scale_rs(_comp_rs0[0], d)
            mtm_sl = _comp.scale_rs(_comp_rs0[1], d)
            mtm_trail_arm = _comp.scale_rs(_comp_rs0[2], d)
            mtm_trail_giveback = _comp.scale_rs(_comp_rs0[3], d)
            mtm_bank_target = _comp.scale_rs(_comp_rs0[4], d)
        # ── TSG_SL_PER_LOT_20261015 ── the SL follows the lots this day really
        # trades (DTE × lots + compounding above) — per-lot × SELL lots.
        if sl_per_lot is not None:
            mtm_sl = sl_per_lot * _tsg_sell_lots(_legs_day)
        # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) so does the bank: per lot × this day's SELL lots,
        # live's rule (tsg_v2_manager: mtm_bank_per_lot × the day's lots).
        if bank_per_lot is not None:
            mtm_bank_target = bank_per_lot * _tsg_sell_lots(_legs_day)
        # ── TSG_V2_ED2_20261217 ── expiry day or not: the wings' cap and the post-SL buy
        _is_exp = (d.isoformat() == want_expiry)
        if wing_max_away > 0 and not _is_exp:
            _legs_day = [dict(l, premium_max=min(float(l["premium_max"]), wing_max_away))
                         if l["action"] == "BUY" else l for l in _legs_day]
        _adj_after_sl_day = adj_after_sl and (_is_exp or not adj_sl_expiry_only)

        # ── in-memory candle cache for the whole week list. preload_day
        # bulk-loads the entire day in ONE query into CandleSource's cache,
        # so the per-symbol calls below are dict lookups, not SQL (~40
        # queries/day → 1). Every ladder below is built from this cache —
        # zero DB hits inside the minute loop.
        try:
            src.preload_day(underlying, day_start)
        except Exception:
            pass          # cache miss path still works, just slower
        candles_by_sym: Dict[str, List[dict]] = {}
        meta_by_sym: Dict[str, dict] = {}
        for c in week:
            sym = c["tradingsymbol"]
            meta_by_sym[sym] = c
            candles_by_sym[sym] = [
                {"ts": x.ts, "close": float(x.close),
                 "high": float(x.high), "low": float(x.low)}       # ── TSG_MTM_INTRABAR_20261031 ──
                for x in src.candles_1m_for_symbol_day(sym, day_start)]

        def _ladder_at(ts: int) -> Dict[str, list]:
            """{"CE": [(sym, px)], "PE": [...]} from the cache — latest
            close of a candle ENDING at-or-before ts (candle ts < ts),
            same convention as entry_close."""
            out: Dict[str, list] = {"CE": [], "PE": []}
            for sym, cds in candles_by_sym.items():
                best = None
                for cd in cds:
                    if cd["ts"] < ts:
                        if best is None or cd["ts"] > best[0]:
                            best = (cd["ts"], cd["close"])
                    else:
                        break          # cds are ts-ascending
                if best and best[1] > 0:
                    out[meta_by_sym[sym]["instrument_type"]].append(
                        (sym, best[1]))
            return out

        expiry_d = date.fromisoformat(want_expiry)
        expiry_ts = _day_start_epoch(expiry_d) + (15 * 3600 + 30 * 60)

        # ── entry ladder + selection ──
        cand = _ladder_at(entry_ts)

        selected: Dict[str, dict] = {}   # leg_id -> spec
        skip_day = None
        day_legs: List[dict] = []
        day_syn_short = False
        day_syn_wing = False
        wing_fb = False

        for leg in _legs_day:   # ── DTE_LOT_MULT_20260911 ──
            pool = cand.get(leg["opt_type"], [])
            pick = select_strike(pool, leg["premium_max"])
            if pick is not None and leg["action"] == "SELL":     # ── CHAIN_GAP_20261126 ──
                _gap = cap_gap(pool, pick, leg["premium_max"], meta_by_sym, chain_step(underlying))
                if _gap:
                    write_audit_log(f"[BACKTEST][{strategy_id}] {d}: {leg['id']} chain gap at the cap — "
                                    f"{_gap} — day skipped")
                    skip_day = "chain_gap"
                    break
            if pick is not None:
                sym = pick[0]
                m = meta_by_sym.get(sym, {})
                selected[leg["id"]] = {
                    "symbol": sym, "price": float(pick[1]),
                    "strike": m.get("strike"), "expiry": m.get("expiry"),
                    "synthetic": False, "synth_kind": None,
                }
                day_legs.append(leg)
                continue

            # nothing real ≤ cap → synthesise (D9/D10)
            sk = short_skew_mult if leg["action"] == "SELL" else skew_mult
            spec, why = _synth_leg_at(
                src=src, week=week, meta_by_sym=meta_by_sym,
                day_start=day_start, ts=entry_ts, expiry_ts=expiry_ts,
                opt_type=leg["opt_type"], cap=leg["premium_max"],
                underlying=underlying, want_expiry=want_expiry,
                skew_mult=sk, ladder=cand)
            if spec is not None:
                selected[leg["id"]] = {
                    "symbol": spec["symbol"], "price": float(spec["price"]),
                    "strike": spec["strike"], "expiry": want_expiry,
                    "synthetic": True,
                    "synth_kind": ("short" if leg["action"] == "SELL"
                                   else "wing"),
                    "iv": spec["iv"],
                }
                day_legs.append(leg)
                if leg["action"] == "SELL":
                    diag["syn_short_legs"] += 1
                    day_syn_short = True
                else:
                    diag["syn_wing_legs"] += 1
                    day_syn_wing = True
                continue

            if leg["action"] == "SELL":
                diag["syn_short_fail"] += 1
                diag[f"syn_short_fail_{why}"] = \
                    diag.get(f"syn_short_fail_{why}", 0) + 1
                skip_day = "no_short_strike" if pool else "no_entry_price"
                break

            # wing: solver failed → fail OPEN to cheapest real
            diag["syn_wing_fail"] += 1
            diag[f"syn_wing_fail_{why}"] = \
                diag.get(f"syn_wing_fail_{why}", 0) + 1
            fpick = select_strike(pool, leg["premium_max"],
                                  fallback_cheapest=True)
            if fpick is None:
                diag["wing_absent_days"] += 1
                continue      # wing absent today; degrades to strangle
            sym = fpick[0]
            m = meta_by_sym.get(sym, {})
            selected[leg["id"]] = {
                "symbol": sym, "price": float(fpick[1]),
                "strike": m.get("strike"), "expiry": m.get("expiry"),
                "synthetic": False, "synth_kind": None,
            }
            day_legs.append(leg)
            wing_fb = True

        if skip_day:
            diag[f"days_{skip_day}"] += 1
            continue
        if wing_fb:
            diag["wing_fallback_days"] += 1
        if day_syn_short:
            diag["syn_short_days"] += 1
        if day_syn_wing:
            diag["syn_wing_days"] += 1

        # ── per-minute mark series, entry+60s .. eod_ts inclusive ──
        minutes = list(range(entry_ts + 60, eod_ts + 1, 60))
        if not minutes:
            diag["days_no_entry_price"] += 1
            continue

        # real legs: pointer-walk their own candles (O(minutes+candles));
        # synth legs: parity spot per minute + held entry IV + tau decay.
        marks_by_minute: Dict[int, Dict[str, float]] = {m: {} for m in minutes}
        adverse_by_minute: Dict[int, Dict[str, tuple]] = {m: {} for m in minutes}   # ── TSG_MTM_INTRABAR_20261031 ──

        # precompute parity spot per minute ONCE — shared by synth marks
        # AND by per-minute IV solves for the shorts (IV2).
        any_synth = any(s["synthetic"] for s in selected.values())
        need_spot = any_synth or iv_active
        spot_by_minute: Dict[int, Optional[float]] = {}
        if need_spot:
            # ONE incremental pass: a cursor per symbol advances monotonically
            # across the minute loop (O(minutes·syms + candles) total), vs the
            # old _ladder_at-per-minute which rescanned every symbol's candles
            # from the top each minute (O(minutes·syms·candles) — the dominant
            # cost of a run once synth marks or the IV SL are active).
            _syms = list(candles_by_sym.keys())
            _typ = {s: meta_by_sym[s]["instrument_type"] for s in _syms}
            _cur = {s: 0 for s in _syms}
            _lastpx: Dict[str, float] = {}
            last_spot: Optional[float] = None
            for m in minutes:
                for s in _syms:
                    cds = candles_by_sym[s]
                    i = _cur[s]
                    n = len(cds)
                    while i < n and cds[i]["ts"] < m:
                        _lastpx[s] = cds[i]["close"]
                        i += 1
                    _cur[s] = i
                lad: Dict[str, list] = {"CE": [], "PE": []}
                for s, px in _lastpx.items():
                    if px > 0:
                        lad[_typ[s]].append((s, px))
                sp = _spot_from_ladder(lad, meta_by_sym,
                                       SW.tau_years(m, expiry_ts))
                if sp is None or sp <= 0:
                    diag["mtm_no_spot_minutes"] += 1
                    sp = last_spot
                else:
                    last_spot = sp
                spot_by_minute[m] = sp

        for lid, spec in selected.items():
            leg = next(l for l in day_legs if l["id"] == lid)
            if not spec["synthetic"]:
                cds = candles_by_sym.get(spec["symbol"], [])
                idx = 0
                last_px = spec["price"]
                last_from_candle_ts: Optional[int] = None
                last_hl = None
                for m in minutes:
                    while idx < len(cds) and cds[idx]["ts"] < m:
                        last_px = cds[idx]["close"]
                        last_from_candle_ts = cds[idx]["ts"]
                        try:                                  # ── TSG_MTM_INTRABAR_20261031 ──
                            last_hl = (float(cds[idx]["high"]), float(cds[idx]["low"]))
                        except (KeyError, TypeError, ValueError):
                            last_hl = None
                        idx += 1
                    if (last_from_candle_ts is None
                            or m - last_from_candle_ts > 60):
                        diag["mtm_stale_marks"] += 1     # D11 carry-forward
                    elif last_hl is not None:
                        adverse_by_minute[m][lid] = last_hl   # this minute's range (fresh candles only)
                    marks_by_minute[m][lid] = last_px
            else:
                iv = float(spec["iv"])
                is_call = leg["opt_type"] == "CE"
                sk = (short_skew_mult if leg["action"] == "SELL"
                      else skew_mult)
                last_px = spec["price"]
                for m in minutes:
                    sp = spot_by_minute.get(m)
                    if sp is not None:
                        px = SW.price_wing(is_call, sp,
                                           float(spec["strike"]),
                                           SW.tau_years(m, expiry_ts), iv,
                                           skew_mult=sk)
                        if px is not None and px > 0:
                            last_px = px
                    marks_by_minute[m][lid] = last_px

        # ── per-minute IV for monitored shorts (IV2) ──
        # Real shorts: solve from that minute's mark + parity spot + tau.
        # Synthetic shorts: held entry IV by construction (IV7) — included
        # for consistency but it can only "cross" if already >= level.
        iv_by_minute: Optional[Dict[int, Dict[str, float]]] = None
        iv_thresholds: Optional[Dict[str, float]] = None   # ── IV11 ──
        if iv_active:
            iv_by_minute = {m: {} for m in minutes}
            if iv_sl_delta_pts > 0:
                iv_thresholds = {}
            entry_tau = SW.tau_years(entry_ts, expiry_ts)
            entry_spot = _spot_from_ladder(cand, meta_by_sym, entry_tau)
            for l in day_legs:
                if l["action"] != "SELL":
                    continue
                lid = l["id"]
                spec = selected[lid]
                if spec["synthetic"]:
                    for m in minutes:
                        iv_by_minute[m][lid] = float(spec["iv"])
                    if iv_thresholds is not None:
                        iv_thresholds[lid] = (float(spec["iv"])
                                              + iv_sl_delta_pts / 100.0)
                    continue
                is_call = l["opt_type"] == "CE"
                k = float(spec["strike"])
                # ── IV10 ── the strike's OTM sibling carries the solvable
                # vol once this short goes ITM; precompute its mark series
                # (same pointer-walk as real-leg marks, carry-forward).
                opp_sym = None
                for sym2, m2 in meta_by_sym.items():
                    if (float(m2.get("strike") or 0) == k
                            and m2.get("instrument_type") != l["opt_type"]):
                        opp_sym = sym2
                        break
                opp_marks: Dict[int, float] = {}
                if opp_sym and candles_by_sym.get(opp_sym):
                    cds2 = candles_by_sym[opp_sym]
                    j = 0
                    lastp = None
                    for m in minutes:
                        while j < len(cds2) and cds2[j]["ts"] < m:
                            lastp = cds2[j]["close"]
                            j += 1
                        if lastp is not None:
                            opp_marks[m] = lastp
                _entry_px = float(spec["price"])
                # ── IV11 ── per-leg threshold anchored to ENTRY IV, solved
                # with the same OTM-preference as the minute loop below.
                if iv_thresholds is not None:
                    e_iv = None
                    if entry_spot is not None and entry_spot > 0:
                        e_own = (_entry_px, is_call)
                        e_opp = None
                        for s2, px2 in cand.get(
                                "PE" if is_call else "CE", []):
                            if float(meta_by_sym.get(s2, {}).get("strike")
                                     or 0) == k:
                                e_opp = (px2, not is_call)
                                break
                        e_own_otm = ((k > entry_spot) if is_call
                                     else (k < entry_spot))
                        for cand2 in ([e_own, e_opp] if e_own_otm or
                                      e_opp is None else [e_opp, e_own]):
                            if cand2 is None:
                                continue
                            e_iv = SW.implied_vol(cand2[0], cand2[1],
                                                  entry_spot, k, entry_tau)
                            if e_iv is not None:
                                break
                    if e_iv is None:
                        diag["iv_entry_solve_fail"] += 1
                        continue      # leg unmonitored today (no anchor)
                    iv_thresholds[lid] = e_iv + iv_sl_delta_pts / 100.0
                for m in minutes:
                    if marks_by_minute[m][lid] <= _entry_px:
                        continue      # IV9 would reject anyway — skip solve
                    sp = spot_by_minute.get(m)
                    if sp is None:
                        diag["iv_solve_fail_minutes"] += 1
                        continue
                    tau = SW.tau_years(m, expiry_ts)
                    own = (marks_by_minute[m][lid], is_call)
                    opp = ((opp_marks[m], not is_call)
                           if m in opp_marks else None)
                    own_otm = (k > sp) if is_call else (k < sp)
                    order = [own, opp] if own_otm or opp is None else [opp, own]
                    iv = None
                    for _c in order:      # NB: never rebind `cand` (entry ladder)
                        if _c is None:
                            continue
                        iv = SW.implied_vol(_c[0], _c[1], sp, k, tau)
                        if iv is not None:
                            break
                    if iv is None:
                        diag["iv_solve_fail_minutes"] += 1
                    else:
                        iv_by_minute[m][lid] = iv

        # sell -> same-opt_type hedge pairing (IV3); absent wing → short
        # exits alone (IV8, hedge_map simply has no entry).
        # ── IV13 ── entry-IV floor: mean of shorts' entry IVs (raw
        # anchor = stored threshold − Δ; identical for real and synthetic
        # shorts) below the floor → dead low-vol day, skip before booking
        # anything. No anchors solvable → fail-open with a diag mark.
        if min_entry_iv > 0:
            _eivs = [v - iv_sl_delta_pts / 100.0
                     for v in (iv_thresholds or {}).values()]
            if _eivs:
                if (sum(_eivs) / len(_eivs)) < min_entry_iv:
                    diag["iv_filter_skipped_days"] += 1
                    continue
            else:
                diag["iv_filter_open_days"] += 1

        hedge_map = {}
        for l in day_legs:
            if l["action"] != "SELL":
                continue
            for h in day_legs:
                if h["action"] == "BUY" and h["opt_type"] == l["opt_type"]:
                    hedge_map[l["id"]] = h["id"]
                    break

        # ── TSG_BANK_20260911 ── RESTRIKE callback: highest REAL premium
        # ≤ cap on the ladder at the re-entry minute (same select_strike as
        # the 09:16 entry, same "candle ending at t" fill), marks carried
        # forward exactly like a real leg. No mid-day synth by design.
        def _restrike(m_next: int, opt_type: str, premium_max: float, held=None):
            pool = _ladder_at(m_next).get(opt_type, [])
            if held:              # ── TSG_V2_HELD_20261217 ── (DEF-205) never a contract the basket holds
                pool = [c for c in pool if c[0] not in held]
            pick = select_strike(pool, premium_max)
            if pick is None:
                return None
            sym = pick[0]
            cds = candles_by_sym.get(sym, [])
            series: Dict[int, float] = {}
            idx = 0
            last_px = float(pick[1])
            for mm in minutes:
                while idx < len(cds) and cds[idx]["ts"] < mm:
                    last_px = cds[idx]["close"]
                    idx += 1
                if mm >= m_next:
                    series[mm] = last_px
            mt = meta_by_sym.get(sym, {})
            return {"symbol": sym, "entry_price": series[m_next],
                    "marks": series, "strike": mt.get("strike"),
                    "expiry": mt.get("expiry")}

        # ── TSG_V2_ED2_20261217 ── the noon buy: direction from the index, pick + candles from this day's chain
        noon_arg = None
        _n_ts = day_start + noon_min * 60
        if noon_on and minutes and minutes[0] <= _n_ts <= minutes[-1]:
            _s0, _s1 = src.spot_at(underlying, entry_ts), src.spot_at(underlying, _n_ts)
            if _s0 is None:   # ── INDEX_HISTORY_20261228 ── no index candle before the entry (162 old days lack their 09:15):
                _s0 = src.spot_open_at(underlying, entry_ts)   # the entry minute's own open, about a point away; live has a second source too
            _mv = ((_s1 / _s0 - 1.0) * 100.0) if (_s0 and _s1) else 0.0
            if _mv != 0.0 and abs(_mv) >= noon_move:
                def _noon_pick(m_at: int, ot: str, cap: float, held: set):
                    cands = []
                    for sym, cds in candles_by_sym.items():
                        if meta_by_sym[sym]["instrument_type"] != ot or sym in held:
                            continue
                        last = None
                        for cd in cds:
                            if cd["ts"] < m_at:
                                last = cd
                            else:
                                break
                        if last is None or last["ts"] < m_at - 180 or not (0.5 <= last["close"] <= cap):
                            continue      # a print in the last 3 minutes, ₹0.5 … cap
                        cands.append((-last["close"], float(meta_by_sym[sym].get("strike") or 0), sym))
                    if not cands:
                        return None
                    sym = min(cands)[2]
                    cds, j, lp = candles_by_sym[sym], 0, None
                    close: Dict[int, float] = {}
                    hl: Dict[int, tuple] = {}
                    for mm in minutes:
                        while j < len(cds) and cds[j]["ts"] < mm:
                            lp = cds[j]["close"]
                            if cds[j]["ts"] == mm - 60:
                                hl[mm] = (cds[j]["high"], cds[j]["low"])
                            j += 1
                        if mm >= m_at and lp is not None:
                            close[mm] = float(lp)
                    mt = meta_by_sym.get(sym, {})
                    return {"symbol": sym, "price": close[m_at], "close": close, "hl": hl,
                            "strike": mt.get("strike"), "expiry": mt.get("expiry")}
                _nl = _tsg_sell_lots(_legs_day)
                noon_arg = {"ts": _n_ts, "dir": "CE" if _mv > 0 else "PE", "cap": noon_cap,
                            "stop_pct": noon_stop, "be_pct": noon_be, "qty": _nl * LOT_SIZE,
                            "min_mtm": noon_min_pl * _nl, "pick_fn": _noon_pick,
                            "check_ts": (day_start + noon_check_min * 60) if noon_check_min >= 0 else None}
        # ── pure basket simulation (per-leg exits) ──
        leg_specs = [{"id": l["id"], "action": l["action"],
                      "entry_price": selected[l["id"]]["price"],
                      "symbol": selected[l["id"]].get("symbol"),   # ── TSG_V2_ED2_20261217 ── the noon buy never takes a held symbol
                      "qty": int(l["lots"]) * LOT_SIZE,
                      "opt_type": l["opt_type"],                 # ── TSG_BANK_20260911 ──
                      "premium_max": l["premium_max"]}
                     for l in day_legs]
        res = simulate_tsg_day(leg_specs, minutes, marks_by_minute,
                               mtm_target, mtm_sl,
                               iv_sl_pct=iv_sl_pct,
                               iv_by_minute=iv_by_minute,
                               hedge_map=hedge_map,
                               iv_thresholds=iv_thresholds,
                               mtm_trail_arm=mtm_trail_arm,
                               mtm_trail_giveback=mtm_trail_giveback,
                               iv_keep_hedge=iv_keep_hedge,
                               mtm_sl_basis=mtm_sl_basis,   # ── TSG_MTM_BASIS_20260821 ──
                               adverse_by_minute=adverse_by_minute, mtm_check=mtm_check,   # ── TSG_MTM_INTRABAR_20261031 ──
                               mtm_sl_hard_mult=mtm_sl_hard_mult,   # ── TSG_MTM_INTRABAR_FIX1_20261101 ──
                               mtm_bank_target=mtm_bank_target,   # ── TSG_BANK_20260911 ──
                               bank_mode=bank_mode,
                               bank_max_per_day=bank_max_per_day,
                               # ── TSG_BANK_FIX1_20260911 ── epoch on the
                               # day's clock; a bare minute-of-day never
                               # compared true against epoch minutes.
                               bank_reentry_cutoff_ts=day_start + bank_cutoff_min * 60,
                               restrike_fn=_restrike,
                               # ── TSG_V2_20261216 ── adjustment BUY (off unless a cap > 0)
                               adj_caps=adj_caps, adj_after_iv=adj_after_iv,
                               adj_after_sl=_adj_after_sl_day, adj_sl_pct=adj_sl_pct,   # ── TSG_V2_ED2_20261217 ── per day
                               adj_tp_pct=adj_tp_pct, adj_trail_arm_pct=adj_trail_arm_pct,
                               adj_trail_pct=adj_trail_pct, adj_delay=adj_delay,
                               adj_cutoff_ts=(None if adj_cutoff_min is None
                                              else day_start + adj_cutoff_min * 60),
                               adj_sl_from_ts=(None if adj_sl_from_min is None   # ── TSG_V2_ED11_20261216 ──
                                               else day_start + adj_sl_from_min * 60),
                               noon=noon_arg,                    # ── TSG_V2_ED2_20261217 ──
                               skip_held=(strategy_id == "TSG_V2"))   # ── TSG_V2_HELD_20261217 ── live's pick (DEF-205)

        diag["days_entered"] += 1
        # ── TSG_BANK_20260911 ── bank + peak/give-back diag
        if res.get("banks"):
            diag["bank_events"] += int(res["banks"])
            diag["bank_days"] += 1
        diag["bank_reentry_fail"] += int(res.get("bank_reentry_fail") or 0)
        _re = (res.get("reentries") or {}).values()   # ── TSG_V2_20261216 ── adjustment buys counted apart
        diag["bank_reentry_legs"] += sum(1 for v in _re if v.get("action") != "BUY")
        diag["adj_buy_legs"] += sum(1 for v in _re if v.get("action") == "BUY")
        if res["peak_mtm"] >= bank_diag_level:
            diag["peak_ge_level_days"] += 1
            if res["mtm_final"] < bank_diag_level:
                diag["peak_ge_level_closed_below_days"] += 1
            if res["mtm_final"] < 0:
                diag["peak_ge_level_neg_close_days"] += 1
        if res["day_exit_reason"] == "MTM_TARGET":
            diag["mtm_exit_days"] += 1
        elif res["day_exit_reason"] == "MTM_SL":
            diag["mtm_sl_exit_days"] += 1
        elif res["day_exit_reason"] == "MTM_TRAIL":
            diag["mtm_trail_exit_days"] += 1
        elif res["day_exit_reason"] == "IV_SL":
            pass          # counted below via iv_sl_days; no EOD survivor day
        else:
            diag["eod_exit_days"] += 1
        if res.get("trail_armed"):
            diag["trail_armed_days"] += 1
        if res.get("hard_stop"):   # ── TSG_MTM_INTRABAR_FIX1_20261101 ──
            diag["mtm_hard_stop_days"] += 1
        if iv_keep_hedge:
            diag["iv_kept_hedges"] += sum(
                1 for e in res["exits"].values() if e["reason"] == "IV_SL")
        _iv_legs = sum(1 for e in res["exits"].values()
                       if e["reason"] == "IV_SL")
        if _iv_legs:
            diag["iv_sl_days"] += 1
            diag["iv_sl_legs"] += _iv_legs
            diag["iv_sl_hedge_legs"] += sum(
                1 for e in res["exits"].values()
                if e["reason"] == "IV_SL_HEDGE")

        for l in day_legs:
            spec = selected[l["id"]]
            ex = res["exits"][l["id"]]
            _emit(leg=l, symbol=spec["symbol"], strike=spec.get("strike"),
                  expiry=spec.get("expiry"), entry_ts=entry_ts,
                  entry_price=spec["price"], exit_ts=ex["ts"],
                  exit_price=ex["price"], exit_reason=ex["reason"],
                  synthetic=bool(spec["synthetic"]),
                  synth_kind=spec.get("synth_kind"))
        # ── TSG_BANK_20260911 ── re-entered shorts → one row each
        for new_id, info in (res.get("reentries") or {}).items():
            root = info["root"]
            l0 = next(l for l in day_legs if l["id"] == root)
            leg2 = dict(l0, id=new_id, action=info.get("action", l0["action"]))   # ── TSG_V2_20261216 ── adjustment rows are BUYs
            ex = res["exits"][new_id]
            if info.get("symbol"):                      # RESTRIKE
                _emit(leg=leg2, symbol=info["symbol"], strike=info.get("strike"),
                      expiry=info.get("expiry") or want_expiry,
                      entry_ts=info["ts"], entry_price=info["entry_price"],
                      exit_ts=ex["ts"], exit_price=ex["price"],
                      exit_reason=ex["reason"], synthetic=False,
                      synth_kind=None)
            else:                                       # SAME
                s0 = selected[root]
                _emit(leg=leg2, symbol=s0["symbol"], strike=s0.get("strike"),
                      expiry=s0.get("expiry"), entry_ts=info["ts"],
                      entry_price=info["entry_price"],
                      exit_ts=ex["ts"], exit_price=ex["price"],
                      exit_reason=ex["reason"],
                      synthetic=bool(s0["synthetic"]),
                      synth_kind=s0.get("synth_kind"))
        _nb = res.get("noon")                         # ── TSG_V2_ED2_20261217 ── the noon buy -> one BUY row
        if _nb and _nb.get("xts") is not None:
            _emit(leg={"id": "NOON", "action": "BUY", "opt_type": _nb["typ"],
                       "lots": int(_nb["qty"]) // LOT_SIZE},
                  symbol=_nb["symbol"], strike=_nb.get("strike"),
                  expiry=_nb.get("expiry") or want_expiry, entry_ts=_nb["ets"],
                  entry_price=_nb["ep"], exit_ts=_nb["xts"], exit_price=_nb["xp"],
                  exit_reason=_nb["reason"], synthetic=False, synth_kind=None)

    conn.close()
    try:
        src.close()
    except Exception:
        pass

    summary = _summarize(trades, diag)
    write_audit_log(
        f"[BACKTEST][{strategy_id}] {underlying} {date_from}→{date_to}: "
        f"{diag['days_entered']}/{diag['days_total']} days entered, "
        f"{len(trades)} leg-trades, net {summary['net_pnl']}, "
        f"IVfilter skipped {diag['iv_filter_skipped_days']}d, "
        f"MTM exits {diag['mtm_exit_days']} / SL {diag['mtm_sl_exit_days']} "
        f"/ TRAIL {diag['mtm_trail_exit_days']} "
        f"(armed {diag['trail_armed_days']}d) "
        f"/ EOD {diag['eod_exit_days']}, "
        f"IV-SL days {diag['iv_sl_days']} (shorts {diag['iv_sl_legs']}, "
        f"hedges {diag['iv_sl_hedge_legs']}, "
        f"solveFail {diag['iv_solve_fail_minutes']}m), "
        f"wingFB {diag['wing_fallback_days']} / absent "
        f"{diag['wing_absent_days']}, "
        f"SYN short {diag['syn_short_legs']}/wing {diag['syn_wing_legs']} "
        f"(fail {diag['syn_short_fail']}/{diag['syn_wing_fail']}), "
        f"staleMarks {diag['mtm_stale_marks']}, "
        f"noSpotMin {diag['mtm_no_spot_minutes']}, "
        f"SYN net {diag['syn_pnl_net']} of {summary['net_pnl']} "
        f"({diag['syn_pnl_share_pct']}% by |P&L|), "
        f"skips: uncovered {diag['days_uncovered']} / "
        f"noShort {diag['days_no_short_strike']} / "
        f"chainGap {diag.get('days_chain_gap', 0)} / "
        f"noEntryPx {diag['days_no_entry_price']}, "
        f"BANK {diag['bank_mode'] if diag['mtm_bank_target'] > 0 else 'off'} "
        f"events {diag['bank_events']} on {diag['bank_days']}d "
        f"(reentry legs {diag['bank_reentry_legs']}, fail "
        f"{diag['bank_reentry_fail']}), peak≥{diag['bank_diag_level']:.0f}: "
        f"{diag['peak_ge_level_days']}d, closed below "
        f"{diag['peak_ge_level_closed_below_days']}d, closed neg "
        f"{diag['peak_ge_level_neg_close_days']}d"
        + (" ⚠ bank with mtm_sl_basis=DAILY: the bank locks nothing"
           if diag["bank_sl_basis_warning"] else "")
    )
    return {"run_id": str(uuid.uuid4()), "summary": summary,
            "config": cfg, "trades": trades, "strategy_id": strategy_id}


# ── TSG_PARALLEL ── module-level worker (must be importable by spawn).
def _tsg_parallel_worker(db_path: str, strategy_id: str, underlying: str,
                         date_from_iso: str, date_to_iso: str,
                         cfg: dict) -> dict:
    out = run_tsg_backtest(
        db_path=db_path, strategy_id=strategy_id, underlying=underlying,
        date_from=date.fromisoformat(date_from_iso),
        date_to=date.fromisoformat(date_to_iso),
        config_override=cfg, progress_cb=None, cancel_cb=None)
    if out.get("aborted"):
        raise RuntimeError(f"chunk {date_from_iso}..{date_to_iso} aborted: "
                           f"{out.get('reason')}")
    return {"trades": out["trades"],
            "diag": out["summary"].get("diag_tsg", {})}