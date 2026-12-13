# backend/app/backtest/strategies/ic_v1_engine.py
#
# ── IC_V1_ENGINE ── Iron Condor: time-entry premium-defined condor on
# NIFTY weeklies. Sell CE+PE nearest-below a premium cap (default ₹85) at a
# fixed entry time, buy far wings nearest-below a small cap (default ₹4),
# per-leg SL/TP in percent OR points, Move-To-Cost (MTC) cross-leg rule,
# EOD square-off.
#
# PURE MODULE by design: no app imports, no DB, no I/O. The runner shim
# (backtest_ic_runner) feeds it candles + config and persists what comes
# back — so every branch of the cross-leg state machine is unit-tested
# against synthetic candles with hand-computed expectations, per house rule.
#
# LOCKED CONVENTIONS (confirmed 2026-07-05):
#   * Entry price = CLOSE of the candle ENDING at entry time (09:18 entry →
#     close of the 09:17 candle, the day's 3rd 1m candle). Strike selection
#     uses that same close per candidate.
#   * Strike pick = highest premium ≤ cap ("premium lesser than", Quantman
#     semantics). SHORT legs fail CLOSED when nothing ≤ cap exists (selling a
#     richer premium changes the risk profile — skip the day, DIAG counts).
#     WING legs fall back to the cheapest available strike (fallback flagged,
#     DIAG counts) because the ATM±10 corpus often lacks ₹4 wings.
#   * Intrabar SL: candle range touching the trigger fills AT the trigger.
#     SL and TP inside one candle → SL fill + ambiguous_fill flag.
#   * MTC: when a short leg exits on SL, its partner short's SL is re-pinned
#     to the partner's OWN entry price, effective from the NEXT 1m candle —
#     same-candle sequencing on 1m data would be lookahead. TP (if any)
#     stays live after MTC. MTC is one-shot, not trailing.
#   * Both partner shorts breach their ORIGINAL SLs in the same candle →
#     both exit at their own SLs, MTC never activates, day flagged
#     double_sl (per-candle decisions are snapshotted BEFORE exits apply).
#   * EOD: any open leg exits at the close of its last candle strictly
#     before exit_time. Legs 3/4 (wings) have no SL/TP by default and always
#     ride to EOD.
#
# ══════════════════════════════════════════════════════════════════════
# ── IC_V2 (2026-07-20) ── two switches on top of the above. Both default
# OFF, and with both OFF this module is behaviourally IDENTICAL to IC_V1
# (simulate_day is a thin wrapper over simulate_session with the legacy
# arguments), so the IC_V1 runner path is untouched — verifiable by diff.
#
#   adjust_on_sl (D4/D5) — when a SHORT leg exits with reason "SL", a BUY
#     leg on the SAME option type is opened `adjust_delay_s` later (default
#     60s = the next 1m candle, matching Quantman's ReExecute delay). The
#     adjustment leg has its OWN premium cap, lots, SL and optional TP, all
#     runner-supplied. It is a genuine directional long on the side that
#     just broke — at the default ₹85 cap it is NOT a wing.
#       * trigger is reason == "SL" ONLY. An "MTC_COST" exit is a scratch,
#         not a loss, so it does NOT arm an adjustment (Quantman's
#         `Already Exited In Loss Is True`).
#       * double-SL day: BOTH adjustments fire (D4). Flagged
#         double_sl_adjust so the runner can bucket those days — a day that
#         ends long CE + long PE at ~₹85 × 24 lots each is the strategy's
#         worst case and deserves its own DIAG line.
#       * if no candle exists at the activation ts, the adjustment is
#         DROPPED, not slid (D-C2/b): buying next morning on yesterday's
#         15:29 signal is a different trade. Flagged adjust_dropped.
#       * the runner pre-selects the adjustment symbol/strike; if selection
#         failed it passes None and the engine flags adjust_no_strike.
#
#   exit_mode (D6) — "EOD" (IC_V1) or "NEXT_OPEN" (IC_V2).
#     NEXT_OPEN removes the daily square-off entirely: legs still open when
#     the session's candles run out CARRY overnight and close at the OPEN of
#     the candle stamped next_open_time on the next session that has data
#     for that symbol. On the contract's OWN EXPIRY DAY the position is
#     squared off intraday at expiry_exit_time instead (reason EOD).
#     A position can never outlive the backtest range: the runner closes
#     survivors with reason EOR.
#
#   GAP FILLS (TMA convention, carry only) — once positions cross a night,
#   an overnight gap can open a candle already through a level. In that
#   case the fill is at the OPEN, not at the level; the intraday at-level
#   convention is preserved for every non-carried candle.
# ══════════════════════════════════════════════════════════════════════
#
# ══════════════════════════════════════════════════════════════════════
# ── SYNTH_EVERYWHERE (2026-07-21) ── ENGINE-SIDE CHANGES ONLY.
#
# The synthetic-pricing work is overwhelmingly a RUNNER concern: the runner
# owns the corpus, so it owns IV implication, spot parity and strike walks.
# The engine needs exactly three things it did not have before:
#
#   1. ADJUSTMENT FILL PRICE MAY BE RUNNER-SUPPLIED. Previously the engine
#      filled an adjustment at the close of the candle stamped at the
#      activation minute, and DROPPED the adjustment when that candle was
#      missing. Under synth-everywhere the runner can hand over a
#      `fill_price` (a modelled premium at that exact minute) and a
#      `synthetic` flag. When `fill_price` is present the adjustment opens
#      even with no candle — a synthetic leg has no candles by definition.
#      A synthetic adjustment therefore also has no intrabar monitoring: it
#      rides to the session bound (or carries) unless the runner ALSO
#      supplies candles. This is deliberate and flagged
#      (`adjust_synth_unmonitored`) rather than silently modelled.
#
#   2. SYNTHETIC PROVENANCE MUST SURVIVE INTO THE TRADE ROW AND THROUGH A
#      CARRY. `synthetic` / `synth_kind` ride on leg state, on carry_out and
#      on the emitted trade dict, so the runner can bucket model-attributed
#      P&L (`syn_pnl_gross`) and so a synthetic leg carried across a night
#      is still recognisable as synthetic on the day it closes.
#
#   3. DARK-LEG MARKS NEED AN IV ANCHOR. A leg that goes dark takes its last
#      observed close with it; the runner rolls THAT leg's own IV forward
#      with tau decay (no fresh anchor — the whole band is dark by
#      definition). The engine preserves `last_close` / `last_ts` on
#      carry_out already; it now ALSO preserves them on the NEXT_OPEN_DARK
#      exit path so the runner can re-mark. Nothing else changes.
#
# With `fill_price` absent and no synthetic legs, every path below is
# byte-identical in behaviour to the 2026-07-20 build. `simulate_day` is
# untouched.
# ══════════════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════════════
# ── IC2_HEDGE_FLAT_20261117 ── hedge_close_when_flat (IC_V2, default OFF here)
#   The BUY wings (L3/L4 — BUY legs that are not ·ADJ) exist only to hedge
#   the shorts. Once every SELL leg of the session is CLOSED, the wings are
#   sold at the OPEN of the NEXT 1m candle (first price after the minute the
#   last short left), reason HEDGE_FLAT — an OPEN ·ADJ buy does not keep
#   them (── IC2_HEDGE_FLAT2_20261117 ──); one still pending (the delay after
#   the stop) does, until it opens or is dropped — instead of riding to the expiry close or
#   carrying overnight alone. A wing with no candle at that minute closes on
#   its next candle; with no candles left in the session (or none at all —
#   synthetic) it closes at its last mark and the runner re-prices a
#   synthetic one at that minute. Entry sessions only: a carried basket
#   leaves at next_open_time as a whole, as before.
#   OFF (default) ⇒ every path below is byte-identical to the previous build.
# ══════════════════════════════════════════════════════════════════════

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

PRICE_FLOOR = 0.05

# ══════════════════════════════════════════════════════════════════════
# ── IC_IV_SL BEGIN ── (2026-08-05; D1–D11 locked with the user)
#
# A SHORT leg's stop can now be expressed in IMPLIED VOL instead of
# premium. `sl_mode` gains two values on top of the existing pct/pts:
#
#   "iv"        sl_val is an ABSOLUTE IV level in PERCENT. The leg stops
#               out the first 1m CLOSE its strike's implied vol is at or
#               above sl_val/100.            (TSG's iv_sl_pct, IV3)
#   "iv_delta"  sl_val is vol POINTS above that leg's OWN entry IV. The
#               threshold is entry_iv + sl_val/100, so the rule measures
#               vol EXPANSION rather than a regime level.   (TSG's IV11)
#
# The two IV modes REPLACE the premium stop on that leg (D2): sl_price()
# returns None for them, so _eval_candle never fires a price SL there.
# TP is untouched and stays in its own pct/pts mode.
#
# The vol series itself is a RUNNER concern (it needs the corpus, parity
# spot and the IV solver). The engine receives it pre-computed as
# `iv_by_minute` + `iv_thresholds` and owns only the decision:
#
#   * LOSING-SIDE GATE (TSG IV9, D4): the exit additionally requires the
#     short to be in loss at that candle (close > entry_price). In a
#     directional move the WHOLE strike surface's vol lifts, so without
#     the gate the breaker lands on the winning far-OTM short — the only
#     side whose IV is numerically solvable — while the losing deep-ITM
#     short (intrinsic-dominated, solver → None) sails on. The gate also
#     keeps IV mode consistent with the premium stop it replaces, which
#     could only ever fire on a losing short anyway.
#   * FILL AT THE CLOSE (D8): IV is a candle-CLOSE reading, unlike the
#     intrabar high/low touch that drives SL/TP. The fill is that same
#     close — the mark that triggered is the mark that books, so trigger
#     and book can never diverge. Never flagged ambiguous.
#   * ORDERING (D8): a price TP is a real intrabar touch and outranks an
#     IV_SL on the same candle. Checked SL → TP → IV.
#   * IV_SL IS A STOP (D6): it arms MTC on the partner short and, in
#     IC_V2, arms the adjustment leg — semantically identical to "SL".
#     The exit_reason string stays IV_SL so the Exit Reasons split keeps
#     them apart. Same-candle double IV_SL counts as a double-SL day.
#
# DELIBERATE DIVERGENCES FROM TSG (all locked):
#   * NO one-shot latch (TSG IV4, D5). TSG latches because its basket is
#     jointly governed by a combined MTM; IC legs are independently
#     managed, exactly as their premium stops are. Each short's IV stop
#     fires on its own.
#   * NO hedge pairing (TSG IV3/IV_SL_HEDGE, D7). L3/L4 wings ride to
#     EOD untouched; IC_V2's adjustment already re-loads the broken side.
#
# MTC INTERACTION (documented, not special-cased): MTC is a CROSS-LEG
# rule, not "the SL parameter", so it still applies to an IV-mode leg —
# when the partner short stops out, this leg's `sl` is pinned to cost and
# it then carries BOTH a cost stop and its IV stop. Counted by the runner
# as iv_leg_mtc_pinned so the overlap is never invisible.
#
# BUY legs are out of scope (D3): an IV mode on a BUY leg leaves that leg
# with NO stop at all, counted loudly by the runner (iv_mode_on_buy_leg)
# rather than silently ignored.
# ══════════════════════════════════════════════════════════════════════
IV_SL_MODES = ("iv", "iv_delta")


def is_iv_sl_mode(mode) -> bool:
    """True when a leg's sl_mode delegates its stop to the IV series."""
    return str(mode or "") in IV_SL_MODES
# ── IC_IV_SL END ──


# ──────────────────────────────────────────────────────────────────────
# leg config normalization
# ──────────────────────────────────────────────────────────────────────
def norm_leg(raw: dict) -> dict:
    """Normalize a leg config. sl/tp value 0 or None = disabled.
    mode: 'pct' | 'pts' | 'iv' | 'iv_delta' (── IC_IV_SL ──; the IV modes
    are SELL-only and replace the premium stop — see the header block)."""
    return {
        "id": str(raw.get("id")),
        "action": str(raw.get("action", "SELL")).upper(),      # SELL | BUY
        "opt_type": str(raw.get("opt_type", "CE")).upper(),    # CE | PE
        "lots": int(raw.get("lots") or 0),
        "premium_max": float(raw.get("premium_max") or 0),
        "sl_val": float(raw.get("sl_val") or 0),
        "sl_mode": str(raw.get("sl_mode", "pct")),
        "tp_val": float(raw.get("tp_val") or 0),
        "tp_mode": str(raw.get("tp_mode", "pct")),
        "mtc_other_on_sl": bool(raw.get("mtc_other_on_sl")),
        "mtc_partner": raw.get("mtc_partner"),                 # partner leg id
    }


# ── IC_V2 BEGIN ──
def norm_adjust(raw: dict) -> dict:
    """Normalize ONE adjustment-leg config (the BUY opened when a short
    exits on SL). Shape mirrors norm_leg's SL/TP fields so sl_price/tp_price
    apply unchanged.

    `enabled` is an EXPLICIT switch so the UI can turn one short's
    adjustment off without zeroing its lots (and losing the sizing the user
    typed). lots 0 still disables — both gates must pass."""
    return {
        "enabled": bool(raw.get("enabled", True)) and int(raw.get("lots") or 0) > 0,
        "premium_max": float(raw.get("premium_max") or 0),
        "lots": int(raw.get("lots") or 0),
        "sl_val": float(raw.get("sl_val") or 0),
        "sl_mode": str(raw.get("sl_mode", "pct")),
        "tp_val": float(raw.get("tp_val") or 0),
        "tp_mode": str(raw.get("tp_mode", "pct")),
        # ── IC4_ED2_20261213 ── T: trailing target (0/0 = off). Armed once the
        # close is trail_arm % over entry; exits at the first close trail_pct %
        # under the best close. Reason TP, like the fixed target.
        "trail_arm": float(raw.get("trail_arm") or 0),
        "trail_pct": float(raw.get("trail_pct") or 0),
    }
# ── IC_V2 END ──


def sl_price(action: str, entry: float, val: float, mode: str) -> Optional[float]:
    # ── IC_IV_SL ── D2: an IV mode REPLACES the premium stop. Returning
    # None here is the single point that disarms _eval_candle's SL branch
    # for that leg, on every path that builds leg state (real entry,
    # synthetic entry, adjustment leg) — no caller needs to know.
    if is_iv_sl_mode(mode):
        return None
    if not val or val <= 0:
        return None
    if action == "SELL":   # loss when premium RISES
        return entry * (1 + val / 100.0) if mode == "pct" else entry + val
    return max(PRICE_FLOOR, entry * (1 - val / 100.0) if mode == "pct" else entry - val)


def tp_price(action: str, entry: float, val: float, mode: str) -> Optional[float]:
    if not val or val <= 0:
        return None
    if action == "SELL":   # profit when premium FALLS
        return max(PRICE_FLOOR, entry * (1 - val / 100.0) if mode == "pct" else entry - val)
    return entry * (1 + val / 100.0) if mode == "pct" else entry + val


# ──────────────────────────────────────────────────────────────────────
# strike selection
# ──────────────────────────────────────────────────────────────────────
def select_strike(candidates: List[Tuple[str, float]], premium_max: float,
                  fallback_cheapest: bool = False):
    """candidates: [(tradingsymbol, entry_candle_close)]. Returns
    (symbol, price, fallback_used) or None.
    Pick = HIGHEST premium ≤ cap; deterministic tie-break on symbol."""
    live = [(s, p) for s, p in candidates if p and p > 0]
    eligible = [(s, p) for s, p in live if p <= premium_max]
    if eligible:
        sym, px = sorted(eligible, key=lambda c: (-c[1], c[0]))[0]
        return sym, px, False
    if fallback_cheapest and live:
        sym, px = sorted(live, key=lambda c: (c[1], c[0]))[0]
        return sym, px, True
    return None


def entry_close(candles: List[dict], entry_ts: int,
                max_stale_s: int = 180) -> Optional[Tuple[int, float]]:
    """Close of the candle ENDING at entry time = latest candle with
    ts < entry_ts, within a staleness window. Returns (ts, close) or None."""
    best = None
    for cd in candles:
        if cd["ts"] < entry_ts and cd["ts"] >= entry_ts - max_stale_s:
            if best is None or cd["ts"] > best[0]:
                best = (cd["ts"], float(cd["close"]))
    return best


# ──────────────────────────────────────────────────────────────────────
# ── IC_V2 ── intrabar trigger evaluation (shared by intraday + carry)
# ──────────────────────────────────────────────────────────────────────
def _eval_candle(action: str, cd: dict, slp: Optional[float],
                 tpp: Optional[float], allow_gap: bool):
    """Decide what this candle does to an open leg.

    Returns (hit_sl, sl_fill, hit_tp, tp_fill) — fills are None when the
    corresponding leg wasn't hit.

    allow_gap=False is the IC_V1 intraday convention: a touched level fills
    AT the level, full stop. allow_gap=True adds the TMA carry rule — if the
    candle OPENS already beyond the level (an overnight gap), the fill is
    the OPEN, because there was never a print at the level to fill against.
    """
    o = float(cd["open"])
    h = float(cd["high"])
    lo = float(cd["low"])
    if action == "SELL":
        hit_sl = slp is not None and h >= slp
        hit_tp = tpp is not None and lo <= tpp
        sl_fill = (o if (allow_gap and slp is not None and o >= slp) else slp)
        tp_fill = (o if (allow_gap and tpp is not None and o <= tpp) else tpp)
    else:
        hit_sl = slp is not None and lo <= slp
        hit_tp = tpp is not None and h >= tpp
        sl_fill = (o if (allow_gap and slp is not None and o <= slp) else slp)
        tp_fill = (o if (allow_gap and tpp is not None and o >= tpp) else tpp)
    return hit_sl, sl_fill, hit_tp, tp_fill


# ──────────────────────────────────────────────────────────────────────
# session simulation
# ──────────────────────────────────────────────────────────────────────
def simulate_session(legs: List[dict],
                     candles_by_leg: Dict[str, List[dict]],
                     symbols_by_leg: Dict[str, str],
                     entry_ts: int,
                     eod_ts: Optional[int],
                     *,
                     exit_mode: str = "EOD",
                     carry_in: Optional[Dict[str, dict]] = None,
                     adjust_on_sl: bool = False,
                     adjust_cfg: Optional[Dict[str, dict]] = None,
                     adjust_delay_s: int = 60,
                     adjust_picks: Optional[Dict[str, dict]] = None,
                     hard_close_ts: Optional[int] = None,
                     hard_close_reason: str = "EOD",
                     next_open_ts: Optional[int] = None,
                     is_carry_day: bool = False,
                     entry_overrides: Optional[Dict[str, dict]] = None,
                     iv_by_minute: Optional[Dict[int, Dict[str, float]]] = None,
                     iv_thresholds: Optional[Dict[str, float]] = None,
                     adjust_fill: str = "close",
                     hedge_close_when_flat: bool = False,   # ── IC2_HEDGE_FLAT_20261117 ──
                     second_condor: Optional[dict] = None,  # ── IC4_ICEFIELD_20261211 ── H
                     rsi_hold: Optional[dict] = None) -> dict:   # ── IC4_ICEFIELD_20261211 ── R
    """Simulate ONE session for a condor — either its entry day or a
    carried day.

    ENTRY DAY (carry_in falsy): legs are opened from `legs` at entry_ts
    using the IC_V1 entry_close convention.
    CARRY DAY (carry_in given): no new entries; the supplied open-leg state
    is advanced through this session's candles.

    legs: norm_leg() dicts (only legs with lots > 0 and a selected symbol).
    candles_by_leg: leg id → ascending 1m candles [{ts, open, high, low,
      close}] for that leg's tradingsymbol, for THIS session.
    entry_ts: epoch of the entry minute (fills at close of the candle
      BEFORE it). Ignored on carry days.
    eod_ts: legacy EOD bound (exit_mode="EOD"). In NEXT_OPEN mode pass None
      and use hard_close_ts / next_open_ts instead.

    ── IC_V2 params ──
    exit_mode: "EOD" (IC_V1, daily square-off) | "NEXT_OPEN" (carry).
    carry_in: leg id → carried state dict from a previous session's
      `carry_out`. Falsy on an entry day.
    adjust_on_sl / adjust_cfg / adjust_delay_s / adjust_picks: see the
      module header. adjust_cfg maps SHORT leg id → norm_adjust() dict;
      adjust_picks maps SHORT leg id → {"symbol", "strike", "expiry",
      "candles"} pre-selected by the runner (candles = this session's 1m
      candles for the adjustment symbol). A missing pick flags
      adjust_no_strike.
    hard_close_ts: when set, every still-open leg closes at the last candle
      strictly before it, with hard_close_reason (expiry day / end of
      range). NEXT_OPEN mode only.
    next_open_ts: on a CARRY day, legs carried in close at the OPEN of the
      candle stamped this ts (or the first candle at/after it —
      next_open_fallback). NEXT_OPEN mode only.
    is_carry_day: enables gap fills for legs carried in.

    ── SYNTH_EVERYWHERE params ──
    entry_overrides: leg id → {"price": float, "symbol": str,
      "strike": float, "expiry": str, "synthetic": True,
      "synth_kind": "short"|"wing"}. When present for a leg, the engine
      SKIPS the entry_close lookup and opens that leg at the supplied
      price. Used for synthetic shorts/wings which have no corpus candles
      at all. A leg opened this way and given no candles is unmonitored —
      it rides to the session bound or carries, exactly as a wing does.

    ── IC_IV_SL params ──
    iv_by_minute: candle ts → {leg id: implied vol (DECIMAL)} for the
      SHORT legs whose sl_mode is an IV mode. A missing minute or a
      missing leg at a minute means the solve failed there → that leg
      simply skips its IV check on that candle (never a default trigger,
      never a fallback to a premium stop).
    iv_thresholds: leg id → trigger vol (DECIMAL). A leg absent from this
      dict is UNMONITORED for the session — that is how the runner
      expresses "no entry-IV anchor could be solved" and "synthetic short,
      excluded by D10". Both are fail-OPEN: the leg simply has no stop.
    Both default None ⇒ no IV monitoring ⇒ every path below is
    behaviourally identical to the pre-IC_IV_SL build.

    ── IC_ADJ_FILL_OPEN_20261101 param ──
    adjust_fill: "close" (default here — every caller before 1 Nov) books a
      real adjustment at the CLOSE of the activation-minute candle and starts
      watching it from the NEXT candle. "open" books it at that candle's OPEN
      and watches that same candle (every print after the open happened after
      the fill). Paper/live buy ~adjust_delay_s after the stop, part-way into
      that minute; on 5 paper adjustments (16–29 Oct) the close was dearer
      every time (mean −5.5 pts vs paper), the open within −0.85. A synthetic
      fill_price is unaffected (it is priced at the start of the minute).

    ── IC2_HEDGE_FLAT_20261117 param ──
    hedge_close_when_flat: sell the BUY wings (non-·ADJ BUY legs) at the next
      candle's OPEN once no SELL leg is open and no adjustment is pending —
      an open ·ADJ buy does not keep them (reason HEDGE_FLAT). Entry sessions only. Default False.

    adjust_picks entries MAY additionally carry:
      "fill_price": float — modelled premium at the activation minute.
        Present ⇒ the adjustment opens even with no candle at that minute
        (a synthetic leg has no candles), instead of being dropped.
      "synthetic": bool, "synth_kind": "adjust".

    ── IC4_ICEFIELD_20261211 params (Icefield) ──
    second_condor (H): {"ts": minute, "legs": {base leg id: {"symbol",
      "strike", "expiry", "candles"}}} chosen by the runner. At that minute,
      if every pick has a candle and NO SELL leg is open, a fresh condor opens
      at those closes as legs "<id>N": same lots / stop / MTC partner
      ("<partner>N"), no target, no adjustments of its own, no RSI hold.
      A pick with no candle at that minute but a "price" (a modelled wing,
      "synthetic": True) opens at that price, unmonitored, like the day's
      own synthetic wings.
      Wings sold for hedge-flat earlier do not block it. At most once.
    rsi_hold (R): {"rsi": {candle ts: NIFTY RSI}, "level": 70,
      "backstop_pct": 55, "from_tod": seconds after IST midnight, "restore":
      bool}. A condor short (not ·ADJ, not "<id>N", no MTC yet) whose stop is
      touched while the RSI of the PREVIOUS minute (ts-60, no look-ahead) is
      stretched against it (CE: >= level, PE: <= 100-level) is HELD: its stop
      moves to entry +backstop_pct. While held: RSI back inside and the close
      >= the original stop → closes at that close (reason SL); RSI back
      inside and the close below it → original stop restored (restore=True).
      No RSI reading → treated as "not stretched".

    Returns {"trades": [...], "carry_out": {...}, "flags": {...}}.
    carry_out is empty unless exit_mode == "NEXT_OPEN" and legs survived.
    Never raises on data gaps — degrades with flags."""
    legacy = exit_mode != "NEXT_OPEN"
    flags = {"double_sl": False, "mtc_activations": 0, "ambiguous": 0,
             "no_exit_data": 0,
             # ── IC_V2 ──
             "adjust_triggered": 0, "adjust_dropped": 0,
             "adjust_no_strike": 0, "double_sl_adjust": False,
             "next_open_closes": 0, "next_open_fallbacks": 0,
             "carried": 0, "gap_fills": 0,
             # ── SYNTH_EVERYWHERE ──
             "synth_entries": 0, "adjust_synth": 0,
             "adjust_synth_unmonitored": 0,
             # ── IC_IV_SL ──
             "iv_sl_exits": 0, "iv_leg_mtc_pinned": 0}

    adjust_cfg = adjust_cfg or {}
    adjust_picks = adjust_picks or {}
    carry_in = carry_in or {}
    entry_overrides = entry_overrides or {}
    # ── IC_IV_SL ── falsy-safe: {} and None both mean "not monitored".
    iv_by_minute = iv_by_minute or {}
    iv_thresholds = iv_thresholds or {}

    state: Dict[str, dict] = {}

    # ── carried legs first: they own their leg ids, and their entry data
    # comes from the ORIGINAL entry session, not today.
    for lid, cs in carry_in.items():
        st = dict(cs)
        st["open"] = True
        st["exit"] = None
        st["carried"] = True
        st["gap_ok"] = True          # crossed a night → gap fills apply
        state[lid] = st

    # ── entry-day legs
    if not carry_in:
        for leg in legs:
            lid = leg["id"]
            ov = entry_overrides.get(lid)
            if ov is not None and ov.get("price"):
                # ── SYNTH_EVERYWHERE ── modelled entry: no corpus lookup.
                epx = float(ov["price"])
                sym = ov.get("symbol") or symbols_by_leg.get(lid)
                flags["synth_entries"] += 1
                state[lid] = {
                    "leg": leg, "entry_price": epx,
                    "sl": sl_price(leg["action"], epx, leg["sl_val"], leg["sl_mode"]),
                    "tp": tp_price(leg["action"], epx, leg["tp_val"], leg["tp_mode"]),
                    "mtc_applied": False,
                    "open": True, "last_close": epx, "last_ts": entry_ts,
                    "entry_ts": entry_ts,
                    "symbol": sym,
                    "strike": ov.get("strike"), "expiry": ov.get("expiry"),
                    "carried": False, "gap_ok": False,
                    "is_adjust": False, "adjust_of": None,
                    "synthetic": True,
                    "synth_kind": ov.get("synth_kind") or "entry",
                    "exit": None,
                }
                continue
            ec = entry_close(candles_by_leg.get(lid) or [], entry_ts)
            if ec is None:
                continue    # runner pre-validates; belt-and-braces
            _, epx = ec
            state[lid] = {
                "leg": leg, "entry_price": epx,
                "sl": sl_price(leg["action"], epx, leg["sl_val"], leg["sl_mode"]),
                "tp": tp_price(leg["action"], epx, leg["tp_val"], leg["tp_mode"]),
                "mtc_applied": False,
                "open": True, "last_close": epx, "last_ts": entry_ts,
                "entry_ts": entry_ts,
                "symbol": symbols_by_leg.get(lid),
                "carried": False, "gap_ok": False,
                "is_adjust": False, "adjust_of": None,
                "synthetic": False, "synth_kind": None,
                "exit": None,   # (ts, price, reason, ambiguous)
            }

    # pending MTC: partner leg id → activation ts (next candle after trigger)
    pending_mtc: Dict[str, int] = {}
    # ── IC_V2 ── pending adjustments: short leg id → activation ts
    pending_adjust: Dict[str, int] = {}

    # ── IC2_HEDGE_FLAT_20261117 BEGIN ──
    hedge_on = bool(hedge_close_when_flat) and not carry_in
    hedge_flat_at: Optional[int] = None     # minute the orphaned wings are sold

    def _is_wing(st: dict) -> bool:
        return st["leg"]["action"] == "BUY" and not st.get("is_adjust")

    def _hedge_flat_now() -> bool:
        """Wings open, no SELL leg open, no adjustment still waiting to open.
        ── IC2_HEDGE_FLAT2_20261117 ── an OPEN ·ADJ buy no longer keeps them:
        the wings hedge the shorts only, and a long needs no hedge. A PENDING
        adjustment still does (live parity: selling the last legs before it
        opens would finalize the condor and drop the adjustment)."""
        if not any(st["open"] and _is_wing(st) for st in state.values()):
            return False
        if any(st["open"] and st["leg"]["action"] == "SELL" for st in state.values()):
            return False
        for _src in pending_adjust:
            _a = adjust_cfg.get(_src)
            if _a and _a.get("enabled", True) and int(_a.get("lots") or 0) > 0:
                return False
        return True
    if hedge_on:
        flags["hedge_flat_closes"] = 0
    sc_done = False                              # ── IC4_ICEFIELD_20261211 ── H opens at most once
    _rh = rsi_hold or {}
    _rh_rsi = _rh.get("rsi") or {}
    # ── IC2_HEDGE_FLAT_20261117 END ──

    # candle index per leg, rebuilt as adjustment legs join mid-session
    def _ts_index():
        lo_bound = 0 if carry_in else entry_ts
        hi_bound = eod_ts if legacy else None
        out = set()
        for lid in state:
            for cd in candles_by_leg.get(lid, []):
                ts = cd["ts"]
                if carry_in:
                    pass                       # carry day: whole session
                elif ts < lo_bound:
                    continue
                if hi_bound is not None and ts >= hi_bound:
                    continue
                if hard_close_ts is not None and ts >= hard_close_ts:
                    continue
                out.add(ts)
        return sorted(out)

    all_ts = _ts_index()
    by_leg_ts = {lid: {cd["ts"]: cd for cd in candles_by_leg.get(lid, [])}
                 for lid in state}

    for ts in all_ts:
        # ── IC_V2 ── 0) NEXT_OPEN close for carried legs, before anything
        # else: the carry exit is a scheduled event at a known minute, and
        # it outranks an SL/TP that the same candle might also show.
        if next_open_ts is not None and ts >= next_open_ts:
            for lid, st in state.items():
                if not st["open"] or not st.get("carried"):
                    continue
                cd = by_leg_ts.get(lid, {}).get(ts)
                if cd is None:
                    # ── ONE_NIGHT_MAX ── this leg has no candle at this
                    # minute. Do NOT `continue` past the close: the loop may
                    # never reach a ts this leg owns (all_ts is the UNION
                    # across legs), and a leg that is dark all session would
                    # then survive into carry_out and carry a SECOND night —
                    # observed as a 20/05 basket still open on 26/05. The
                    # close-out pass marks anything still carried at the end
                    # of the session (see NEXT_OPEN_DUE below); flag it here
                    # so that pass knows this leg was due today.
                    st["next_open_due"] = True
                    continue
                st["open"] = False
                st["exit"] = (ts, float(cd["open"]), "NEXT_OPEN", False)
                flags["next_open_closes"] += 1
                if ts > next_open_ts:
                    flags["next_open_fallbacks"] += 1

        # ── IC2_HEDGE_FLAT_20261117 ── 0b) sell orphaned wings at this OPEN
        if hedge_flat_at is not None and ts >= hedge_flat_at:
            for lid, st in state.items():
                if not st["open"] or not _is_wing(st):
                    continue
                if not candles_by_leg.get(lid):
                    # no corpus candles (synthetic wing): booked at the due
                    # minute; the runner re-prices it there
                    st["open"] = False
                    st["exit"] = (hedge_flat_at, st["last_close"], "HEDGE_FLAT", False)
                    flags["hedge_flat_closes"] += 1
                    continue
                cd = by_leg_ts.get(lid, {}).get(ts)
                if cd is None:
                    continue                    # wait for this wing's next candle
                st["open"] = False
                st["exit"] = (ts, float(cd["open"]), "HEDGE_FLAT", False)
                flags["hedge_flat_closes"] += 1

        # 1) apply due MTC re-pins BEFORE this candle's checks
        for lid, act_ts in list(pending_mtc.items()):
            st = state.get(lid)
            if st and st["open"] and ts >= act_ts and not st["mtc_applied"]:
                st["sl"] = st["entry_price"]          # cost; TP stays live
                st["mtc_applied"] = True
                flags["mtc_activations"] += 1
                # ── IC_IV_SL ── MTC is a CROSS-LEG rule, not the leg's own
                # stop parameter, so it still pins an IV-mode leg to cost.
                # That leg now carries a cost stop AND its IV stop; counted
                # so the overlap is never invisible in DIAG.
                if is_iv_sl_mode(st["leg"].get("sl_mode")):
                    flags["iv_leg_mtc_pinned"] += 1
                del pending_mtc[lid]

        # ── IC_V2 ── 1b) open due adjustment legs BEFORE this candle's
        # checks, so a leg opened at ts is live for ts's own range.
        for src_lid, act_ts in list(pending_adjust.items()):
            if ts < act_ts:
                continue
            del pending_adjust[src_lid]
            pick = adjust_picks.get(src_lid)
            if not pick or not pick.get("symbol"):
                flags["adjust_no_strike"] += 1
                continue
            acfg = adjust_cfg.get(src_lid) or {}
            # norm_adjust folds lots>0 into `enabled`; the lots check stays
            # for raw dicts passed straight in by tests.
            if not acfg.get("enabled", True) or int(acfg.get("lots") or 0) <= 0:
                continue
            acands = pick.get("candles") or []
            fill_cd = next((c for c in acands if c["ts"] == act_ts), None)
            # ── SYNTH_EVERYWHERE ── a runner-supplied modelled fill price
            # lets the adjustment open with no candle at all. Real candle
            # wins when both exist (reality over model, always).
            synth_fill = pick.get("fill_price")
            if fill_cd is None and not synth_fill:
                # C2/b: no candle at the activation minute → DROP, never
                # slide. Buying tomorrow on today's signal is another trade.
                flags["adjust_dropped"] += 1
                continue
            aid = f"{src_lid}A"
            aleg = {
                "id": aid, "action": "BUY",
                "opt_type": state[src_lid]["leg"]["opt_type"],
                "lots": int(acfg["lots"]),
                "premium_max": float(acfg.get("premium_max") or 0),
                "sl_val": float(acfg.get("sl_val") or 0),
                "sl_mode": str(acfg.get("sl_mode", "pct")),
                "tp_val": float(acfg.get("tp_val") or 0),
                "tp_mode": str(acfg.get("tp_mode", "pct")),
                "trail_arm": float(acfg.get("trail_arm") or 0),   # ── IC4_ED2_20261213 ── T
                "trail_pct": float(acfg.get("trail_pct") or 0),
                "mtc_other_on_sl": False, "mtc_partner": None,
            }
            is_synth_adj = fill_cd is None
            _fill_open = adjust_fill == "open" and fill_cd is not None   # ── IC_ADJ_FILL_OPEN_20261101 ──
            aepx = float(fill_cd["open" if _fill_open else "close"]) if fill_cd is not None \
                else float(synth_fill)
            state[aid] = {
                "leg": aleg, "entry_price": aepx,
                "sl": sl_price("BUY", aepx, aleg["sl_val"], aleg["sl_mode"]),
                "tp": tp_price("BUY", aepx, aleg["tp_val"], aleg["tp_mode"]),
                "mtc_applied": False,
                "open": True, "last_close": aepx, "last_ts": act_ts,
                "entry_ts": act_ts,
                "symbol": pick["symbol"], "strike": pick.get("strike"),
                "expiry": pick.get("expiry"),
                "carried": False, "gap_ok": False,
                "is_adjust": True, "adjust_of": src_lid,
                "synthetic": bool(is_synth_adj or pick.get("synthetic")),
                "synth_kind": ("adjust" if (is_synth_adj or pick.get("synthetic"))
                               else None),
                "exit": None,
            }
            candles_by_leg[aid] = acands
            by_leg_ts[aid] = {c["ts"]: c for c in acands}
            symbols_by_leg[aid] = pick["symbol"]
            flags["adjust_triggered"] += 1
            if state[aid]["synthetic"]:
                flags["adjust_synth"] += 1
                if not acands:
                    # no candles at all → no intrabar monitoring is possible.
                    # The leg rides to the bound (or carries). Counted so a
                    # run's unmonitored share is never invisible.
                    flags["adjust_synth_unmonitored"] += 1
            # the adjustment's OWN entry candle must not also exit it —
            # monitoring starts at the NEXT candle (entry-fill convention).
            # ── IC_ADJ_FILL_OPEN_20261101 ── filled at the OPEN, the rest of that candle is
            # after the fill, so it is watched (live watches from the fill).
            state[aid]["watch_from"] = act_ts if _fill_open else act_ts + 60

        # ── IC4_ICEFIELD_20261211 ── 1c) H: the second condor opens at its minute
        if second_condor and ts == second_condor.get("ts") and not sc_done:
            sc_done = True
            _new = {}
            for _lid0, _pk in (second_condor.get("legs") or {}).items():
                _c = next((c for c in (_pk.get("candles") or []) if c["ts"] == ts), None)
                _px0 = float(_c["close"]) if _c is not None else (float(_pk["price"]) if _pk.get("price") else None)
                if _px0 is None or _lid0 not in state:
                    _new = None
                    break
                _new[_lid0] = (_pk, _px0)
            if _new and not any(x["open"] and x["leg"]["action"] == "SELL" for x in state.values()):
                for _lid0, (_pk, _px) in _new.items():
                    _nid = _lid0 + "N"
                    _nl = dict(state[_lid0]["leg"])
                    _is_buy = _nl.get("action") == "BUY"
                    _nl.update({"id": _nid, "tp_val": 0.0,
                                "mtc_partner": (_nl["mtc_partner"] + "N") if _nl.get("mtc_partner") else None})
                    state[_nid] = {
                        "leg": _nl, "entry_price": _px,
                        "sl": (None if _is_buy else sl_price("SELL", _px, _nl["sl_val"], _nl.get("sl_mode", "pct"))),
                        "tp": None, "mtc_applied": False,
                        "open": True, "last_close": _px, "last_ts": ts, "entry_ts": ts,
                        "symbol": _pk["symbol"], "strike": _pk.get("strike"), "expiry": _pk.get("expiry"),
                        "carried": False, "gap_ok": False, "is_adjust": False, "adjust_of": None,
                        "synthetic": bool(_pk.get("synthetic")), "synth_kind": _pk.get("synth_kind"),
                        "second": True,
                        "watch_from": ts + 60, "exit": None,
                    }
                    candles_by_leg[_nid] = _pk.get("candles") or []
                    by_leg_ts[_nid] = {c["ts"]: c for c in candles_by_leg[_nid]}
                    symbols_by_leg[_nid] = _pk["symbol"]
                hedge_flat_at = None
                flags["second_condor"] = flags.get("second_condor", 0) + 1
            else:
                flags["second_condor_skipped"] = flags.get("second_condor_skipped", 0) + 1

        # 2) SNAPSHOT decisions for every open leg at this candle (so a
        #    same-candle double SL is decided on pre-exit state)
        decisions = []
        for lid, st in state.items():
            if not st["open"]:
                continue
            cd = by_leg_ts.get(lid, {}).get(ts)
            if cd is None:
                continue
            if ts < int(st.get("watch_from") or 0):
                continue
            # ── IC2_FIRST_CANDLE_HOLD_20261210 ── (DEF-149) first-candle rule, as
            # live: a leg CARRIED overnight takes NO exit (SL / TP / IV) before
            # next_open_time. Live cancels its GTTs pre-market and holds it
            # (ic_engine carry morning, ic_group_manager _carry_hold); the 09:16
            # morning close (step 0 above) is its sole exit. Marks still update.
            if st.get("carried") and next_open_ts is not None and ts < next_open_ts:
                st["last_close"] = float(cd["close"])
                st["last_ts"] = ts
                continue
            st["last_close"] = float(cd["close"])
            st["last_ts"] = ts
            action = st["leg"]["action"]
            allow_gap = bool(st.get("gap_ok"))
            hit_sl, sl_fill, hit_tp, tp_fill = _eval_candle(
                action, cd, st["sl"], st["tp"], allow_gap)
            # ── IC4_ICEFIELD_20261211 ── R: RSI hold on a condor short's stop
            if (_rh and action == "SELL" and not st.get("is_adjust")
                    and not st.get("second") and not st["mtc_applied"]):
                _r = _rh_rsi.get(ts - 60)
                _lvl = float(_rh.get("level") or 70)
                _str = (_r is not None) and ((_r >= _lvl) if st["leg"]["opt_type"] == "CE"
                                             else (_r <= 100 - _lvl))
                _cl = float(cd["close"])
                _tod = (ts + 19800) % 86400
                if hit_sl and not st.get("_held") and _str and _tod >= int(_rh.get("from_tod") or 0):
                    st["_held"] = True
                    st["_orig_sl"] = st["sl"]
                    st["sl"] = sl_price("SELL", st["entry_price"], float(_rh.get("backstop_pct") or 55), "pct")
                    hit_sl = False
                    hit_tp, tp_fill = False, None
                    flags["rsi_held"] = flags.get("rsi_held", 0) + 1
                elif st.get("_held") and not hit_sl and not _str and _cl >= st["_orig_sl"]:
                    hit_sl, sl_fill = True, _cl
                    flags["rsi_late_stop"] = flags.get("rsi_late_stop", 0) + 1
                elif _rh.get("restore") and st.get("_held") and not hit_sl and not _str and _cl < st["_orig_sl"]:
                    st["sl"] = st["_orig_sl"]
                    st["_held"] = False
                    flags["rsi_restored"] = flags.get("rsi_restored", 0) + 1
            # ── IC4_ED2_20261213 ── T: trailing target on an adjustment long.
            # Minute closes only (live watches the same closes). A stop or a
            # fixed target touched in this candle outranks the trail.
            if (st.get("is_adjust") and float(st["leg"].get("trail_pct") or 0) > 0
                    and float(st["leg"].get("trail_arm") or 0) > 0):
                _tc = float(cd["close"])
                st["trail_best"] = max(float(st.get("trail_best") or st["entry_price"]), _tc)
                if (not hit_sl and not hit_tp
                        and st["trail_best"] >= st["entry_price"] * (1 + float(st["leg"]["trail_arm"]) / 100.0)
                        and _tc <= st["trail_best"] * (1 - float(st["leg"]["trail_pct"]) / 100.0)):
                    hit_tp, tp_fill = True, _tc
                    flags["adj_trail_exits"] = flags.get("adj_trail_exits", 0) + 1
            if hit_sl:
                reason = "MTC_COST" if st["mtc_applied"] else "SL"
                decisions.append((lid, sl_fill, reason, hit_tp))
                if allow_gap and sl_fill != st["sl"]:
                    flags["gap_fills"] += 1
            elif hit_tp:
                decisions.append((lid, tp_fill, "TP", False))
                if allow_gap and tp_fill != st["tp"]:
                    flags["gap_fills"] += 1
            # ── IC_IV_SL BEGIN ── checked LAST (D8): SL and TP are real
            # intrabar touches and outrank a close-only vol reading.
            elif action == "SELL":
                _thr = iv_thresholds.get(lid) or 0.0
                _iv = (iv_by_minute.get(ts) or {}).get(lid)
                # LOSING-SIDE GATE (D4): close > entry ⇒ this short is in
                # loss right now. A winning short is never IV-closed, no
                # matter what its strike's vol reads.
                if (_thr > 0 and _iv is not None and _iv >= _thr
                        and float(cd["close"]) > st["entry_price"]):
                    # Fill AT THE CLOSE — the same mark the runner solved
                    # this minute's IV from, so trigger and book agree.
                    decisions.append((lid, float(cd["close"]), "IV_SL", False))
                    flags["iv_sl_exits"] += 1
            # ── IC_IV_SL END ──

        # 3) double-SL detection among MTC partner pairs (original SLs only)
        # ── IC_IV_SL ── D6: an IV_SL is a stop-out, so two shorts breaching
        # in one candle is a double-SL day whichever mode stopped them.
        sl_ids = {lid for lid, _p, r, _a in decisions if r in ("SL", "IV_SL")}
        double_pairs = set()
        for lid in sl_ids:
            partner = state[lid]["leg"].get("mtc_partner")
            if partner in sl_ids:
                double_pairs.add(lid)

        # 4) apply exits, then schedule MTC for survivors
        for lid, px, reason, ambiguous in decisions:
            st = state[lid]
            st["open"] = False
            st["exit"] = (ts, px, reason, ambiguous)
            if ambiguous:
                flags["ambiguous"] += 1
        if double_pairs:
            flags["double_sl"] = True
        for lid, _px, reason, _a in decisions:
            # ── IC_IV_SL ── D6: IV_SL arms MTC exactly as SL does.
            if reason not in ("SL", "IV_SL") or lid in double_pairs:
                continue
            st = state[lid]
            if not st["leg"]["mtc_other_on_sl"]:
                continue
            partner = st["leg"].get("mtc_partner")
            pst = state.get(partner)
            if pst and pst["open"] and not pst["mtc_applied"]:
                pending_mtc[partner] = ts + 60      # NEXT candle, not this one

        # ── ADJ_ON_MTC (2026-07-24 — D5 REVERSED, user decision) ── 4b)
        # arm adjustments on ANY intrabar stop exit of a SHORT: the original
        # SL *or* the moved-to-cost stop (MTC_COST). A cost scratch now
        # re-loads the broken side too, so the whipsaw sequence SL →
        # MTC_COST opens BOTH L1·ADJ and L2·ADJ in the same session.
        # EOD_MTC never reaches this block (it is stamped in the close-out
        # pass, never in `decisions`), so scheduled closes still never arm.
        # Same-candle double-SL arms both, as before.
        if adjust_on_sl:
            # ── IC_IV_SL ── D6: an IV stop-out re-loads the broken side too.
            armed_here = [lid for lid, _px, reason, _a in decisions
                          if reason in ("SL", "MTC_COST", "IV_SL")
                          and state[lid]["leg"]["action"] == "SELL"
                          and not state[lid].get("is_adjust")
                          and not state[lid].get("second")]   # ── IC4_ICEFIELD_20261211 ── H legs never adjust
            for lid in armed_here:
                pending_adjust[lid] = ts + int(adjust_delay_s)
            if len(armed_here) > 1:
                flags["double_sl_adjust"] = True

        # ── IC2_HEDGE_FLAT_20261117 ── 4c) no short left (── IC2_HEDGE_FLAT2_20261117 ──
        # ·ADJ buys do not count) → sell the wings at the NEXT open.
        if hedge_on and hedge_flat_at is None and _hedge_flat_now():
            hedge_flat_at = ts + 60

    # ── IC_V2 ── adjustments still pending when the session's candles run
    # out never got a fill minute → dropped (C2/b), not carried forward.
    #
    # ── SYNTH_EVERYWHERE ── EXCEPT when the runner supplied a modelled fill
    # price: a synthetic adjustment needs no candle, so a pending one whose
    # activation minute fell past the last candle in `all_ts` still opens.
    # It opens with no candles ⇒ unmonitored ⇒ rides to the bound / carries.
    for _src_lid, _act_ts in list(pending_adjust.items()):
        del pending_adjust[_src_lid]
        _pick = adjust_picks.get(_src_lid) or {}
        _acfg = adjust_cfg.get(_src_lid) or {}
        _fp = _pick.get("fill_price")
        if not (_fp and _pick.get("symbol")
                and _acfg.get("enabled", True)
                and int(_acfg.get("lots") or 0) > 0):
            flags["adjust_dropped"] += 1
            continue
        _aid = f"{_src_lid}A"
        _aleg = {
            "id": _aid, "action": "BUY",
            "opt_type": state[_src_lid]["leg"]["opt_type"],
            "lots": int(_acfg["lots"]),
            "premium_max": float(_acfg.get("premium_max") or 0),
            "sl_val": float(_acfg.get("sl_val") or 0),
            "sl_mode": str(_acfg.get("sl_mode", "pct")),
            "tp_val": float(_acfg.get("tp_val") or 0),
            "tp_mode": str(_acfg.get("tp_mode", "pct")),
            "trail_arm": float(_acfg.get("trail_arm") or 0),   # ── IC4_ED2_20261213 ── T
            "trail_pct": float(_acfg.get("trail_pct") or 0),
            "mtc_other_on_sl": False, "mtc_partner": None,
        }
        _aepx = float(_fp)
        state[_aid] = {
            "leg": _aleg, "entry_price": _aepx,
            "sl": sl_price("BUY", _aepx, _aleg["sl_val"], _aleg["sl_mode"]),
            "tp": tp_price("BUY", _aepx, _aleg["tp_val"], _aleg["tp_mode"]),
            "mtc_applied": False,
            "open": True, "last_close": _aepx, "last_ts": _act_ts,
            "entry_ts": _act_ts,
            "symbol": _pick["symbol"], "strike": _pick.get("strike"),
            "expiry": _pick.get("expiry"),
            "carried": False, "gap_ok": False,
            "is_adjust": True, "adjust_of": _src_lid,
            "synthetic": True, "synth_kind": "adjust",
            "watch_from": _act_ts + 60,
            "exit": None,
        }
        symbols_by_leg[_aid] = _pick["symbol"]
        flags["adjust_triggered"] += 1
        flags["adjust_synth"] += 1
        flags["adjust_synth_unmonitored"] += 1

    # 5) close-out for anything still open
    trades: List[dict] = []
    carry_out: Dict[str, dict] = {}
    # ── IC2_HEDGE_FLAT_20261117 ── wings still orphaned at session end (their
    # sell minute had no candle left, or the last short left on the final
    # candle): close at the last mark.
    hedge_end = hedge_on and (hedge_flat_at is not None or _hedge_flat_now())
    _last_ts = all_ts[-1] if all_ts else None
    for lid, st in list(state.items()):
        leg = st["leg"]
        if st["open"] and hedge_end and _is_wing(st):
            _hts = hedge_flat_at if hedge_flat_at is not None else (_last_ts or st["last_ts"])
            if _last_ts is not None and _hts > _last_ts:
                _hts = _last_ts
            st["exit"] = (_hts, st["last_close"], "HEDGE_FLAT", False)
            st["open"] = False
            flags["hedge_flat_closes"] += 1
        if st["open"]:
            if legacy or hard_close_ts is not None:
                # EOD square-off (IC_V1) or hard close (expiry / end of range)
                if st["last_ts"] <= st.get("entry_ts", entry_ts) and \
                        st["last_close"] == st["entry_price"]:
                    flags["no_exit_data"] += 1
                # EOD_MTC: survivor whose SL was moved to cost and never
                # breached — distinguishes "MTC rode to EOD" from a plain EOD
                # leg in the audit trail and the Exit Reasons split.
                reason = hard_close_reason if not legacy else "EOD"
                if st["mtc_applied"] and reason == "EOD":
                    reason = "EOD_MTC"
                st["exit"] = (st["last_ts"], st["last_close"], reason, False)
                st["open"] = False
            elif st.get("carried") and next_open_ts is not None:
                # ── ONE_NIGHT_MAX (2026-07-21) ── a position lives AT MOST
                # one night. Any leg carried INTO this session must leave it,
                # even if the session had no candle for it at/after
                # next_open_time (band-exit: the strike the market ran away
                # from stops being captured — carry_dark_legs). Marking it at
                # its stale last close would price the exit at yesterday's
                # premium; the runner therefore re-marks these SYNTHETICALLY
                # (rolling this leg's own IV forward with tau decay), with
                # intrinsic as the last-resort fallback. We book the leg here
                # with the stale mark and let the runner overwrite it — the
                # engine is corpus-blind and cannot price anything.
                st["open"] = False
                st["exit"] = (st["last_ts"], st["last_close"],
                              "NEXT_OPEN_DARK", False)
                flags["next_open_dark"] = flags.get("next_open_dark", 0) + 1
            else:
                # ── IC_V2 ── survives the night (ENTRY day only)
                carry_out[lid] = {
                    "leg": leg, "entry_price": st["entry_price"],
                    "sl": st["sl"], "tp": st["tp"],
                    "mtc_applied": st["mtc_applied"],
                    "last_close": st["last_close"], "last_ts": st["last_ts"],
                    "entry_ts": st.get("entry_ts", entry_ts),
                    "symbol": st.get("symbol") or symbols_by_leg.get(lid),
                    "strike": st.get("strike"), "expiry": st.get("expiry"),
                    "is_adjust": bool(st.get("is_adjust")),
                    "adjust_of": st.get("adjust_of"),
                    # ── SYNTH_EVERYWHERE ── provenance survives the night
                    "synthetic": bool(st.get("synthetic")),
                    "synth_kind": st.get("synth_kind"),
                    "watch_from": 0,
                }
                flags["carried"] += 1
                continue
        ets, epx, reason, ambiguous = st["exit"]
        trades.append({
            "leg": lid,
            "tradingsymbol": st.get("symbol") or symbols_by_leg.get(lid),
            "action": leg["action"], "opt_type": leg["opt_type"],
            "lots": leg["lots"],
            "entry_ts": st.get("entry_ts", entry_ts),
            "entry_price": st["entry_price"],
            "exit_ts": ets, "exit_price": epx, "exit_reason": reason,
            "sl_price": st["sl"], "tp_price": st["tp"],
            "mtc_applied": st["mtc_applied"],
            "ambiguous_fill": bool(ambiguous),
            # ── IC_V2 ── adjustment provenance (runner tags the row)
            "is_adjust": bool(st.get("is_adjust")),
            "adjust_of": st.get("adjust_of"),
            "strike": st.get("strike"), "expiry": st.get("expiry"),
            # ── SYNTH_EVERYWHERE ── model provenance (runner buckets P&L)
            "synthetic": bool(st.get("synthetic")),
            "synth_kind": st.get("synth_kind"),
            # last observed mark, for the runner's dark re-mark path
            "last_close": st.get("last_close"),
            "last_ts": st.get("last_ts"),
        })
    trades.sort(key=lambda t: (t["entry_ts"], t["leg"]))
    return {"trades": trades, "carry_out": carry_out, "flags": flags}


def simulate_day(legs: List[dict], candles_by_leg: Dict[str, List[dict]],
                 symbols_by_leg: Dict[str, str],
                 entry_ts: int, eod_ts: int) -> dict:
    """── IC_V1 BACK-COMPAT ── the original signature, unchanged semantics.
    Delegates to simulate_session with the legacy switches, so the IC_V1
    runner path is untouched by the IC_V2 work.

    Returns {"trades": [...], "flags": {double_sl, mtc_activations,
    ambiguous, no_exit_data}} exactly as before (extra IC_V2 flags ride
    along harmlessly; IC_V1's runner reads only the four it knows)."""
    res = simulate_session(legs, candles_by_leg, symbols_by_leg,
                           entry_ts, eod_ts, exit_mode="EOD")
    # IC_V1's runner sorts on leg id alone; preserve that ordering exactly.
    res["trades"].sort(key=lambda t: t["leg"])
    return {"trades": res["trades"], "flags": res["flags"]}


def leg_pnl(trade: dict, qty: int) -> float:
    """Gross P&L for one leg. SELL profits when premium falls."""
    d = trade["entry_price"] - trade["exit_price"]
    return (d if trade["action"] == "SELL" else -d) * qty