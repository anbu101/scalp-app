# backend/app/config/strategy_loader.py

import json
import os
import tempfile
import contextvars
from copy import deepcopy
from pathlib import Path

from app.event_bus.audit_logger import write_audit_log

STRATEGY_DIR = Path.home() / ".scalp-app" / "strategies"
STRATEGY_DIR.mkdir(parents=True, exist_ok=True)

# ====================================================================
# BACKTEST CONFIG OVERRIDE  (BT_CONFIG_OVERRIDE BEGIN)
# --------------------------------------------------------------------
# The live signal engine (StrategyEngine.on_candle) loads its SL/RR params by
# calling load_strategy_config(strategy_id) INLINE — i.e. it reads the on-disk
# Settings file. The backtest must instead feed the params entered on the
# Backtest page. Editing the live engine is forbidden and reimplementing
# on_candle would risk drift, so we inject the override HERE, at the single
# chokepoint every reader already uses.
#
# Mechanism: a ContextVar holding {strategy_id: override_dict}. The backtest
# runner SETS it (in the same thread that drives on_candle) for the duration of
# a run, then RESETS it. load_strategy_config merges the override OVER the
# normal merged config on every return path.
#
# SAFETY: a ContextVar is scoped to the current execution context. When unset
# (every live code path) load_strategy_config behaves EXACTLY as before — zero
# impact on live trading. A ContextVar is NOT inherited by threads started via
# threading.Thread, so a live worker thread cannot see a backtest override.
# ====================================================================

_BT_CONFIG_OVERRIDE = contextvars.ContextVar("scalp_bt_config_override", default=None)


def set_backtest_config_override(overrides_by_strategy: dict):
    """Install per-strategy config overrides for the current execution context.
    overrides_by_strategy maps strategy_id -> partial config dict (deep-merged
    over the on-disk/default config). Returns a token for clear_…(). Call from
    the SAME thread that will invoke on_candle."""
    return _BT_CONFIG_OVERRIDE.set(dict(overrides_by_strategy or {}))


def clear_backtest_config_override(token=None):
    """Remove the override installed by set_backtest_config_override()."""
    _BT_CFG_CACHE.clear()   # ── SCALP_BT_CFG_CACHE_20260826 ──
    try:
        if token is not None:
            _BT_CONFIG_OVERRIDE.reset(token)
        else:
            _BT_CONFIG_OVERRIDE.set(None)
    except Exception:
        _BT_CONFIG_OVERRIDE.set(None)


def _apply_bt_override(strategy_id: str, cfg: dict) -> dict:
    """If a backtest override is active for this strategy, deep-merge it over
    cfg and return. Otherwise return cfg unchanged. Never reads disk."""
    ov = _BT_CONFIG_OVERRIDE.get()
    if not ov:
        return cfg
    strat_ov = ov.get(strategy_id)
    if not strat_ov:
        return cfg
    merged = deepcopy(cfg)
    deep_update(merged, strat_ov)
    return merged
# BT_CONFIG_OVERRIDE END

DEFAULT_STRATEGY_CONFIGS = {

    # ==================================================
    # SCALP_V1 — Option SHORT SELLING
    # target_override removed (fixed-target concept does
    # not apply to short selling; TP = prev red candle low)
    #
    # SAFETY: default execution mode is PAPER, NOT LIVE.
    # A default of LIVE meant that any read-failure fallback
    # (see load_strategy_config) silently armed live order
    # routing. Paper is the only safe default — a missed live
    # trade is opportunity cost; an unintended live order is
    # real money at risk.
    #
    # SL PARAMS (config keys unchanged; UI labels use clearer names):
    #   min_sl_points      → "Risk Min SL"  — skip entry if risk_distance < this
    #   risk_max_sl_points → "Risk Max SL"  — skip entry if risk_distance > this (0 = off)
    #   max_sl_points      → "Max SL Cap"   — clamp final sl_price (0 = off)
    # ==================================================
    "SCALP_V1": {
        "min_sl_points":      5,
        "max_sl_points":      20,
        "risk_max_sl_points": 0,
        "risk_reward_ratio":  1,

        "session": {
            "primary": {
                "start": "10:00",
                "end":   "15:00"
            },
            "secondary": {
                "enabled": False,
                "start":   "10:00",
                "end":     "14:30"
            }
        },

        "option_premium": {
            "min": 150,
            "max": 200
        },

        "quantity": {
            "lots":     10,
            "lot_size": 65
        },

        # ── SCALP_V1_BT_FILTERS_20260823 BEGIN (D1 blackout, D2 daily cap) ──
        # entry_blackout: half-open window [start, end) on the ENTRY decision
        # timestamp (candle close). Entry-only — never blocks SL/TP/EOD exits.
        # Default OFF: existing behavior unchanged until enabled via override.
        "entry_blackout": {
            "enabled": False,
            "start":   "12:00",
            "end":     "14:00"
        },
        # max_trades_per_day: strategy-wide ENTRY cap per trading day.
        # 0 = off. Unparseable value = fail-closed (all entries blocked).
        "max_trades_per_day": 0,
        # ── SCALP_V1_PARALLEL_20260823 ── backtest-only: N>1 shards the date
        # range into N processes; results byte-identical to serial. 1 = off.
        "parallel_workers": 1,
        # ── SCALP_V1_ENTRY_SIZING_20260823 ── D8.2 risk-normalized sizing
        # (constant rupee risk via lots) + D8.3 overextension entry gate
        # (skip when EMA8-EMA20_low spread exceeds threshold; 0 = off).
        "risk_sizing": {
            "enabled":    False,
            "rupee_risk": 13000
        },
        "entry_max_spread_points": 0,
        # ── SCALP_V1_EMA_GATE_20260824 ── D10.1 configurable-EMA slope gate
        # (default 144 per decision; any period the user wants) + D10.2 TP
        # multiplier. Both inert at these defaults.
        "ema_gate": {
            "enabled":        True,
            "period":         89,
            "slope_lookback": 30,
            "min_slope_pts":  1.0
        },
        "tp_multiplier": 3.5,
        # ── SCALP_V1_FRESH_ENTRY_20260824 ── entries require cond_all to
        # flip true THIS candle (kills boundary bursts). Off = classic.
        "require_fresh_entry": True,
        # ── SCALP_V1_MTM_STOP_20260824 ── daily MTM loss stop, rupees
        # (realized gross + open unrealized). 0 = off. Breach closes the
        # open position (reason MTM) and halts entries for the day.
        "daily_max_mtm_loss": 0,
        # ── SCALP_V1_HEDGE_LEG_20260824 ── optional protective BUY on every
        # main entry: highest-premium same-type/expiry contract <= max_premium.
        # Backtest measures the hedge's COST; the margin benefit is live-side.
        "hedge_leg": {
            "enabled":     False,
            "max_premium": 8.0
        },
        # ── SCALP_V1_VWAP_20260825 ── entry requires premium close BELOW its
        # session VWAP by >= min_below_pts (0 = any amount). Off = classic.
        # ── SCALP_V1_ATM_SKEW_20260826 ── D15: sell only the side the ATM
        # pair prices as cheaper (CE sell needs ATM PE dearer, and vice
        # versa). Largely a MONEYNESS rule via put-call parity — see the
        # apply script's header before reading results.
        "atm_skew_filter": {
            "enabled":      True,
            "min_diff_pts": 0,
            # ── SCALP_V1_ATM_SKEW_FLIP_20260826 ── False = sell the cheaper
            # side (as originally specified, falsified on the full corpus);
            # True = sell the dearer side (the inverted hypothesis).
            "invert":       True,
            # ── SCALP_V1_ATM_SKEW_PARITY_20260826 ── compare the parity
            # RESIDUAL (sk + sd + carry) rather than raw sk, so the rule reads
            # genuine richness instead of where spot sits in the strike grid.
            "parity_adjust": False,
            "carry_pts":     6.5
        },
        "vwap_filter": {
            "enabled":       True,
            "min_below_pts": 0
        },
        # ── SCALP_V1_BT_FILTERS_20260823 END ──

        "trade_side_mode":      "BOTH",
        "trade_execution_mode": "PAPER"
    },

    # ==================================================
    # BB_V1 DEFAULT  (unchanged)
    # ==================================================
    "BB_V1": {
        "trade_execution_mode": "PAPER",

        "sl_pct":  25,
        "tp_pct":  100,
        "lots":    10,

        "multiple_targets": False,
        "tp1_pct":          15,
        "tp2_pct":          80,
        "lots_leg1":        1,
        "lots_leg2":        9,
        "trailing_sl":      False,

        "max_premium":         305,
        "max_trades_per_side": 10,

        "auto_square_off_time": "15:15",
        "session_start":        "09:15",
        "session_end":          "15:14",

        "st_exit_gap": 0,
    },

    # ==================================================
    # BB_V2 DEFAULT  (unchanged)
    # ==================================================
    "BB_V2": {
        "trade_execution_mode": "PAPER",

        "sl_pct": 25,
        "tp_pct": 75,

        "ce_lots": 10,
        "pe_lots": 10,

        "max_premium":         305,
        "max_trades_per_side": 10,

        "auto_square_off_time": "15:15",
        "session_start":        "09:15",
        "session_end":          "15:14",
    },

    # ==================================================
    # HA_V1 DEFAULT  (unchanged)
    # ==================================================
    "HA_V1": {
        "trade_execution_mode": "PAPER",

        "risk_reward_ratio": 2.8,

        # Screenshot rebaseline 2026-08-04: skip entry if (entry − SL) < this
        "min_sl_points": 18,

        "target_override": {
            "enabled": False,
            "points":  8
        },

        "option_premium": {
            "min": 150,
            "max": 200
        },

        "quantity": {
            "lots":     1,
            "lot_size": 65
        },

        "max_trades_per_side": 1,

        "session": {
            "primary": {
                "start": "09:30",
                "end":   "13:00"
            },
            "secondary": {
                "enabled": False,
                "start":   "09:15",
                "end":     "15:20"
            }
        },

        "trade_side_mode": "BOTH",
    },

    # ==================================================
    # SCALP_V3 DEFAULT — TEST option-BUYING hedge clone of SCALP_V1
    # ==================================================
    # Reuses SCALP_V1's selection + signal generation verbatim. DIVERGES at
    # execution: the signalling contract (e.g. 24500CE) is TRACKED for its own
    # SL/TP but NEVER traded; instead V3 BUYS the highest-premium opposite-side
    # option (e.g. 24450PE) and protects it with an SL-only GTT at
    # (hedge_fill - max_sl_points). The hedge exits when EITHER the signal
    # contract hits its SL/TP, OR the hedge's own SL fires.
    #
    # Read by:
    #   - StrategyEngine(SCALP_V3) : min_sl_points, risk_max_sl_points,
    #                                risk_reward_ratio, max_sl_points
    #                                (signal-contract SL/TP math + entry gates)
    #   - scalp_v3_manager         : hedge_sl_points (= hedge SL distance:
    #                                  hedge_sl = hedge_fill - hedge_sl_points),
    #                                quantity.{lots,lot_size}, session.primary,
    #                                trade_execution_mode, max_loss/max_profit
    #   - scalp_v3_engine          : option_premium.{min,max}, trade_side_mode
    #
    # NOTE: max_sl_points caps the SIGNAL-contract SL (entry + max_sl) ONLY.
    # risk_max_sl_points rejects the signal upstream if risk_distance exceeds it
    # (0 = off). The hedge protective-stop distance is a SEPARATE field,
    # hedge_sl_points (fill - hedge_sl_points), read by scalp_v3_manager.
    # Option-A fallback: if hedge_sl_points is absent from an old config, the
    # manager falls back to max_sl_points so behaviour is unchanged until set.
    #
    # NOTE: trade_side_mode here gates the SIGNAL side, not the traded side
    # (the traded instrument is always the opposite of the signal). "CE" =>
    # only CE signals fire => only PE hedges bought. "BOTH" = no restriction.
    #
    # Isolation: no other strategy reads this entry. Removing SCALP_V3 = delete
    # this dict key + the scalp_v3 package + drop the scalp_v3_trades table.
    # ==================================================
    "SCALP_V3": {
        "trade_execution_mode": "PAPER",
 
        # Signal-contract entry math (cloned from SCALP_V1).
        # max_sl_points caps the SIGNAL contract SL ONLY (no longer the hedge).
        # risk_max_sl_points rejects the signal if risk_distance > this (0 = off).
        "min_sl_points":      5,
        "max_sl_points":      20,
        "risk_max_sl_points": 0,
        "risk_reward_ratio":  1.7,
 
        # Hedge SL-only GTT distance (points below the hedge fill). DECOUPLED
        # from max_sl_points. If absent in an old config file, the manager
        # falls back to max_sl_points (Option A) so existing behaviour is
        # preserved until the user sets this in the UI.
        "hedge_sl_points":   20,
 
        # Daily risk limits (rupees, 0 = disabled). MTM guard is OFF for V3
        # for now (test strategy); EOD square-off is the live-position backstop.
        "max_loss":   0,
        "max_profit": 0,
 
        "session": {
            "primary": {
                "start": "09:30",
                "end":   "11:00"
            },
            "secondary": {
                "enabled": False,
                "start":   "10:00",
                "end":     "14:30"
            }
        },
 
        "option_premium": {
            "min": 150,
            "max": 200
        },
 
        "quantity": {
            "lots":     10,
            "lot_size": 65
        },
 
        "trade_side_mode": "BOTH",
    },
 
    # ── SCALP_V5 BEGIN ──
    # ==================================================
    # SCALP_V5 DEFAULT — TEST option-BUYING, 3-minute candles
    # ==================================================
    # Read by:
    #   - StrategyEngine? NO — V5 uses its OWN ScalpV5Engine (4-gate LONG).
    #   - scalpv5_tick_engine : sl_points, tp_points (read live per candle),
    #                            timeframe, session.primary, trade_side_mode
    #   - scalpv5_manager     : trade_execution_mode, quantity.{lots,lot_size},
    #                            session.primary, max_loss, max_profit (self-MTM)
    #   - scalpv5_selection_loop : option_premium.{min,max}, timeframe
    #
    # SL/TP semantics (NEW — pure fixed points, NOT V1's risk-distance model):
    #   sl_points → SL = entry - sl_points   (0 = disabled)
    #   tp_points → TP = entry + tp_points   (0 = disabled)
    # When SL=0 & TP=0 the trade runs purely to its EMA exit (candle closes < EMA20_HIGH).
    #
    # max_loss / max_profit (rupees, 0 = disabled) enforced by the V5 manager's
    # self-contained MTM (V5 writes scalpv5_trades, which the shared risk guards
    # do not read). On breach: force-exit + session re-entry block.
    #
    # SAFETY: default execution mode is PAPER. enabled=False in the registry.
    #
    # Isolation: no other strategy reads this entry.
    # ==================================================
    "SCALP_V5": {
        "trade_execution_mode": "PAPER",

        # ── SCALP_V5_LIVE_EOD_SETTINGS_20260826 ── live/paper square-off time
        # (IST, 15:00–15:29). "15:25" == the legacy cron slot. The backtest
        # grid favours "15:15" on net, drawdown AND worst year.
        "eod_squareoff_time": "15:15",
 
        "timeframe": "3m",
 
        # Fixed-point SL/TP (0 = disabled)
        "sl_points": 16,
        "tp_points": 0,
 
        # Daily risk limits (rupees, 0 = disabled) — self-contained MTM
        "max_loss":   0,
        "max_profit": 0,
 
        "session": {
            "primary": {
                "start": "10:15",
                "end":   "14:30"
            },
            "secondary": {
                "enabled": False,
                "start":   "10:00",
                "end":     "14:30"
            }
        },
 
        "option_premium": {
            "min": 150,
            "max": 200
        },
 
        "quantity": {
            "lots":     10,
            "lot_size": 65
        },
 
        "trade_side_mode": "BOTH",
    },
    # ── SCALP_V5 END ──
    # ── IC BEGIN (IC_SPLIT: shared V1/V2, 2026-08-04) ──
    # ==================================================
    # TWO defaults for ONE shared engine (app/engine/ic/). legs[] schema is
    # IDENTICAL to the backtest (§3 of IC_V1_STRATEGY_HANDOFF): lots 0
    # disables a leg (0 on L3/L4 = pure short strangle); sl_val/tp_val 0 =
    # disabled; sl_mode/tp_mode: "pct" | "pts". lot_size is USER-SET
    # (Settings) — never hardcoded in engine code. freeze_qty: NSE per-order
    # freeze limit (1800 for NIFTY, Mar-2026); the group manager slices any
    # leg qty above floor(freeze/lot_size)*lot_size. Both ship OFF.
    #
    # IC_V1 — LEGACY condor (backtest IC_V1 parity): exit_mode "EOD" (full
    # square-off at exit_time, continuous engine backstop + 15:25 job), NO
    # adjustments, NO overnight carry. The V2-only keys are present but
    # explicitly OFF — same switch semantics as the backtest engine, where
    # "both switches off" is provably byte-identical to IC_V1.
    # ==================================================
    "IC_V1": {
        "trade_execution_mode": "OFF",
        "entry_time": "09:18",
        "exit_time":  "15:15",  # CAS_2026: square-off pre-CAS-freeze (was 15:28)
        "entry_late_grace_s": 120,
        "freeze_qty": 1800,
        "allow_strangle_degrade": False,
        "margin_guard": True,

        # ── legacy semantics: both IC_V2 switches OFF ──
        "exit_mode": "EOD",
        "adjust_on_sl": False,
        "adjust_only": False,

        # SL-GTT limit buffer (percent above trigger for the buy-back
        # limit). Gap defence layer 1 — the historical 0.3% rests
        # off-market on any fast move.
        "gtt_limit_buffer_pct": 5,

        "quantity": {
            "lot_size": 65
        },

        "legs": [
            {"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 10,
             "premium_max": 85, "sl_val": 42, "sl_mode": "pct",
             "tp_val": 0, "tp_mode": "pct",
             "mtc_other_on_sl": True, "mtc_partner": "L2"},
            {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 10,
             "premium_max": 85, "sl_val": 42, "sl_mode": "pct",
             "tp_val": 0, "tp_mode": "pct",
             "mtc_other_on_sl": True, "mtc_partner": "L1"},
            {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": 10,
             "premium_max": 4, "sl_val": 0, "sl_mode": "pct",
             "tp_val": 0, "tp_mode": "pct",
             "mtc_other_on_sl": False, "mtc_partner": None},
            {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": 10,
             "premium_max": 4, "sl_val": 0, "sl_mode": "pct",
             "tp_val": 0, "tp_mode": "pct",
             "mtc_other_on_sl": False, "mtc_partner": None},
        ],
    },
    # ==================================================
    # IC_V2 — the pre-split live behavior, verbatim (backtest IC_V2 parity).
    # ==================================================
    "IC_V2": {
        "trade_execution_mode": "OFF",
        "entry_time": "09:18",
        "exit_time":  "15:28",
        "entry_late_grace_s": 120,
        "freeze_qty": 1800,
        "allow_strangle_degrade": False,
        "margin_guard": True,

        # ── IC_V2 SEMANTICS (locked 2026-07-26, backtest-validated) ──
        # exit_mode NEXT_OPEN = ONE_NIGHT_MAX: legs open at session end
        # carry ONE night and close at next session's next_open_time
        # unconditionally (incl. expiry day — MORNING_SQUARE_OFF fix).
        # The expiry-day square-off (expiry_exit_time) applies ONLY to
        # legs entered that day. exit_mode "EOD" restores legacy IC_V1.
        "exit_mode": "NEXT_OPEN",
        "next_open_time": "09:16",
        "expiry_exit_time": "15:15",

        # ADJ_ON_MTC: a short stop exit (SL *or* MTC_COST, 2026-07-24
        # reversal) arms a BUY adjustment on the same side after
        # adjust_delay_s. Strike = highest premium <= premium_max at
        # activation, FAIL CLOSED. adjust_only=True runs the condor as a
        # SIMULATION and books only ·ADJ legs (backtest ADJ_ONLY).
        "adjust_on_sl": True,
        "adjust_delay_s": 60,
        "adjust_only": False,
        # ── IC2_HEDGE_FLAT_20261117 ── when no short (L1/L2) is open any more,
        # sell the L3/L4 wings at once (·ADJ buys do not keep them —
        # IC2_HEDGE_FLAT2_20261117) instead of holding them to the expiry
        # close / next morning.
        "hedge_close_when_flat": True,
        "adjust": {
            "L1": {"enabled": True, "lots": 5, "premium_max": 100,
                   "sl_val": 30, "sl_mode": "pct", "tp_val": 100, "tp_mode": "pct"},
            "L2": {"enabled": True, "lots": 5, "premium_max": 100,
                   "sl_val": 30, "sl_mode": "pct", "tp_val": 100, "tp_mode": "pct"},
        },

        # SL-GTT limit buffer (percent above trigger for the buy-back
        # limit). Gap defence layer 1 — the historical 0.3% rests
        # off-market on any fast move.
        "gtt_limit_buffer_pct": 5,

        "quantity": {
            "lot_size": 65
        },

        "legs": [
            {"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 10,
             "premium_max": 100, "sl_val": 42, "sl_mode": "pct",
             "tp_val": 0, "tp_mode": "pct",
             "mtc_other_on_sl": True, "mtc_partner": "L2"},
            {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 10,
             "premium_max": 100, "sl_val": 42, "sl_mode": "pct",
             "tp_val": 0, "tp_mode": "pct",
             "mtc_other_on_sl": True, "mtc_partner": "L1"},
            {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": 10,
             "premium_max": 4, "sl_val": 0, "sl_mode": "pct",
             "tp_val": 0, "tp_mode": "pct",
             "mtc_other_on_sl": False, "mtc_partner": None},
            {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": 10,
             "premium_max": 4, "sl_val": 0, "sl_mode": "pct",
             "tp_val": 0, "tp_mode": "pct",
             "mtc_other_on_sl": False, "mtc_partner": None},
        ],
    },
    # ── IC4_ICEFIELD_20261211 BEGIN ── Icefield = Icarus (IC_V2) + the 10-11 Dec study's picks:
    #   A  put adjustment buy (L2·ADJ): premium cap ₹88, target 90%  ── IC4_PUT_CAP88_20261211
    #      (was cap 100 / target 80; the call adjustment buy keeps Icarus's cap)
    #   D  no adjustment buys on a day NIFTY is down > 0.2% from its open at entry
    #   H  second condor: when BOTH shorts are stopped, sell a fresh condor
    #      (same legs, same rules) delay_min after the last short closed,
    #      if that is no later than cutoff. Never more than one condor open.
    #   R  RSI hold: a short that reaches its stop while NIFTY's RSI (1-minute,
    #      seeded from the previous session) is stretched that way (>= level for
    #      a call, <= 100-level for a put) is held; it closes when RSI comes back
    #      and the premium is still at/above the stop, or at the backstop.
    #      Live: the broker GTT sits at the backstop; the stop level is
    #      watched in the app.
    # FIRST BOOT: the seed is the user's own IC_V2.json (mode OFF) with these
    # keys laid on top — see _ic4_seed_from_ic2 below.
    # (IC_V4 is added right after this dict: Icarus's default + IC4_FEATURES.)
    # ── IC4_ICEFIELD_20261211 END ──
    # ── IC END ──
    # ── PST_REMOVAL_20260909 ── PST_SELL / PST_HEDGE defaults removed (strategies retired).
    # ── TMA_V1 BEGIN ──
    # ==================================================
    # TMA_V1 DEFAULT — Triple-EMA (5/13/89 @5m spot) credit spread on NIFTY
    # weekly options. Schema per the frozen 2026-07-19 build spec:
    # { mode, trade_mode, cut_neg_mtm_eod, session_start/end, exit_time,
    #   wing_mode (real_fallback|skip — NO synthetic in live),
    #   c1: { sell: {premium_max, lots, sl_pct, tp_pct, sl_unit, tp_unit},
    #         buy: {premium_max, lots}, max_trades_per_day } }
    # sl_unit/tp_unit: PCT | PTS | ABS (per-field; wrong-side ABS clamps
    # off — identical math to the backtest runner's SLTP_UNITS block).
    # Ships mode=PAPER (spec decision — paper AND live built now; go-live
    # readiness is the user's call, flipped in Settings).
    # ==================================================
    "TMA_V1": {
        "trade_execution_mode": "PAPER",
        "trade_mode": "POSITIONAL",        # INTRADAY | POSITIONAL
        "cut_neg_mtm_eod": True,           # "Cut losers, carry winners"
        "session_start": "09:15",
        "session_end":   "15:15",
        "exit_time":     "15:15",
        "wing_mode": "real_fallback",      # real_fallback | skip
        "margin_guard": False,             # screenshot 2026-08-04: guard off

        "quantity": {
            "lot_size": 65
        },

        "c1": {
            "sell": {"premium_max": 150, "lots": 10,
                     "sl_pct": 13, "tp_pct": 1,
                     "sl_unit": "PCT", "tp_unit": "ABS"},
            "buy":  {"premium_max": 5, "lots": 10},
            "max_trades_per_day": 0
        },
    },
    # ── TMA_V1 END ──
    # ── TMA_V2 BEGIN ──
    # ==================================================
    # TMA_V2 DEFAULT — four-EMA STACK (13/55/89/144 @5m NIFTY spot) credit
    # spread on weekly options. Config mirrors the BACKTEST runner's shape
    # (s1.main = the SOLD monitored leg, s1.hedge = the deep-OTM wing) so
    # live and backtest configs are read the same way.
    #
    # ── FROZEN STUDY VALUES (2026-08-19, 6.5-year walk-forward) ──
    # xover_exit_ref 55, ema144_slope_gate True and the always-on crossover
    # exit are LOCKED: they are config keys (LD2 — emergency-adjustable and
    # visible in /strategy-config) but are deliberately NOT rendered in the
    # Settings UI. Live is SELL-spread ONLY — there is no BUY mode here.
    # max_extension_pct IS user-facing (0.8 default; its optimum is flat
    # across 0.5-1.5, so it is safe to tune). min_extension_pct is not
    # wired live at all (the floor was tested and rejected: +32% per-trade
    # quality but -49% of entries — TMA_V2 is volume-constrained).
    # Ships mode=PAPER; LIVE is a Settings flip.
    # ==================================================
    # ── BRK_V1 BEGIN ──
    # Defaults are SEALED CONFIG A (bible 2026-09-02): net ₹12.04L /
    # DD ₹2.88L / net/DD 4.18 at 10 lots over 2020-08..2026-08; per lot
    # net ₹1.20L, DD ₹28.8K. Config B is s2_enabled=True (adds the 10:25
    # second window: +₹4.57L, DD ₹2.43L combined — S2 slice is 2020/2024-
    # weighted and NEGATIVE through 2026; see the bible's paper mandate).
    #
    # ── LIVE / BACKTEST DIVERGENCE LEDGER (read before trusting live) ──
    # 1. ENTRY FILL. Backtest fills at the decision minute's 1m OPEN; live
    #    buys at the decision instant and records the real fill (spread +
    #    slippage, usually adverse on a breakout candle).
    # 2. EXITS. Backtest SL/TP trigger on bar low/high and fill AT the
    #    level. Live SL+TP are ONE OCO GTT firing on ticks: an intraminute
    #    touch the 1m bar never printed can fire live, and fills slip.
    #    Same-bar SL+TP collisions resolved pessimistically (SL) in the
    #    backtest have no deterministic live equivalent.
    # 3. SELECTION. Backtest reads the close of the bar ending at 09:25;
    #    live samples chain LTPs at 09:25:00 — same instant, different
    #    transport; a stale quote on an illiquid strike can differ.
    # 4. CHARGES. Backtest uses the fleet charges model; live pays actual.
    "BRK_V1": {
        "trade_execution_mode": "PAPER",
        "underlying": "NIFTY",

        # ── sealed Config A (frozen; changing these leaves the seal) ──
        "select_time": "09:25",
        "select_below": 180,
        "select_min": 0,
        "break_above": 180,
        "sustain_candles": 1,
        "entry_first": "09:30",
        "entry_last": "09:30",
        "both_policy": "first",     # first | higher | skip
        "sl_pts": 16,               # premium points below entry
        "tp_pts": 46,               # premium points above entry (0 = none)
        "eod_square_off": "15:15",
        "skip_expiry_day": False,
        # ── DTE_LOT_MULT_LIVE_20260911 ── BRK trades EXPIRY DAY ONLY (0DTE).
        # Split-half DTE analysis 2026-09-11: BRK's edge is confined to 0DTE.
        "dte_lot_mult": {},

        # ── Config B switch: sealed second session (OFF by default) ──
        "s2_enabled": True,
        "s2_select_time": "10:25",
        "s2_entry_first": "10:30",
        "s2_entry_last": "10:30",
        "s2_only_if_flat": True,    # never double capital (LD-sheet)
        "s2_only_if_loss": True,    # redeploy only after a losing morning

        # ── falsified levers kept OFF; runner supports them for research ──
        "trail_mode": "lock", "trail_trigger_pts": 0, "trail_lock_pts": 0,
        "trail_gap": 0, "time_stop_min": 0, "time_stop_need_pts": 0,
        "fallback_enabled": False, "fallback_min_pts": 0,

        "quantity": {"lot_size": 65, "lots": 1},   # LD9: paper starts at 1
    },
    # ── BRK_V1 END ──
    # ── ORB_V1 BEGIN ──
    # Defaults are SEALED CONFIG A (target +50% — risk-first). Config B is
    # target_value 60 (profit-first) — reachable from Settings without a
    # code change. Everything else is FROZEN by the 2026-09-03 seal
    # (docs/ORB_V1_BIBLE.pdf); changing it leaves the study.
    #
    # ── LIVE / BACKTEST DIVERGENCE LEDGER ──
    # 1. TP: backtest books AT the level intrabar; live/paper exit at the
    #    first 1m CLOSE >= level (paper then books AT the level; live takes
    #    the market fill). Live fills later-or-equal — conservative side.
    # 2. SL: identical by construction (spot_sl_trigger=close, evaluated
    #    per completed 1m bar, sold at the next print).
    # 3. Entry: backtest fills the next 1m open; live market-buys seconds
    #    after the signal close and crosses the spread.
    # 4. Spot bars: live 1m OHLC is built from polled quotes (~1-2s); a
    #    sub-second wick the poll misses can skip an entry the backtest
    #    took. Touch-entry only — exits are close-based and unaffected.
    "ORB_V1": {
        "trade_execution_mode": "PAPER",
        "underlying": "NIFTY",
        "lots": 1,
        "lot_size": 0,                    # 0 = index constant (65)
        # ── DTE_LOT_MULT_LIVE_20260911 ── ORB skips EXPIRY DAY (0DTE): its
        # 0DTE edge is gone in the Tuesday era (2024–26 net/DD 0.08); BRK
        # takes that day. Together: one 10-lot book across the week.
        "dte_lot_mult": {},
        "orb_minutes": 15,
        "timeframe_minutes": 5,
        "trigger_source": "high",
        "breakout_buffer_pts": 0,
        "direction": "BOTH",
        "both_side_policy": "pessimistic",
        "premium_min": 150,
        "premium_max": 200,
        "target_mode": "pct",
        "target_value": 50,               # Config A; 60 = Config B
        "spot_sl_mode": "points",
        "sl_dist_mode": "pct",
        "sl_points": 0.04,
        "spot_sl_trigger": "close",
        "entry_block_time": "12:00",
        "eod_square_off": "13:00",
        "max_trades_per_day": 2,          # regime-complementary — never 1
        "max_trades_per_side": 1,
        "skip_expiry_day": False,
    },
    # ── ORB_V1 END ──
    # ── EMC_V1_LIVE_20261011 BEGIN ── the SEALED configuration (2026-10-11,
    # backtest d0df644b: ₹62.15L / DD ₹4.40L at 10 lots, 2020–26, 7/7 years).
    # Keys are the backtest runner's own vocabulary — the live engine parses
    # them with the runner's _merge_cfg / validate. User-facing: mode, lots,
    # DTE × lots. Everything else is sealed.
    # Live/backtest divergence ledger: (1) paper fills SL/TP at the first
    # polled LTP through the level (backtest: AT the level); (2) entries at
    # the market right after the decision minute (backtest: next 1m open);
    # (3) no broker-side stop while the app is down; (4) a pending setup is
    # not resurrected after a restart; (5) ── EMC_E_SEAL_20261212 ── nor is a
    # pending re-arm after a TP (E11); (6) live warms the E10 arming state on
    # the last warm-up sessions only (the backtest from its run start) — the
    # same convergence the EMA pair already relies on.
    "EMC_V1": {
        "trade_execution_mode": "PAPER",
        "underlying": "NIFTY",
        "lots": 1,
        "lot_size": 0,                    # 0 = index constant (65)
        "dte_lot_mult": {},
        "skip_expiry_day": False,
        "spot_tf": 5, "opt_tf": 5,
        "ema_fast": 7, "ema_slow": 20,
        "warmup_sessions": 5, "opt_warmup_sessions": 3, "opt_min_bars": 0,
        "opt_check": "intrabar",
        "direction": "BOTH",
        "first_candle_cross": True,
        "sel_prem_min": 150, "sel_prem_max": 200, "sel_pick": "highest",
        "fill_mode": "next_open",
        "sl_pts": 31, "tp_pts": 100,
        "trail_on": False, "trail_trigger_pts": 20, "trail_gap_pts": 15,
        "xover_exit": True,
        "arm_skip_from": "09:30",
        "arm_skip_to": "11:00",           # ── EMC_E_SEAL_20261212 ── was 10:00
        "entry_cutoff": "14:00", "eod_square_off": "15:15",
        "max_trades_per_day": 0, "max_losses_per_day": 4,
        # ── EMC_E_SEAL_20261212 ── Edition E (TD-194, 12 Dec 2026): backtest
        # 2020-08..2026-08, 10 lots, ₹0 slippage: ₹58.89L / DD ₹2.19L / 10 of 73
        # months losing (the 2026-10-11 seal: ₹50.92L / ₹4.56L / 28 on the same
        # realigned data). Runner vocabulary (E10–E13 in emc_v1_engine).
        "arm_hyst_pct": 0.0075,           # a cross arms once EMA7 is 0.0075 % past EMA20
        "rearm_after_tp": True,           # after a target, arm the same side again
        "blackout_no_entry": True,        # no entries inside the 09:30–11:00 blackout
        "expiry_sl_pts": 18,              # expiry day: SL 18 (31 on other days)
        "expiry_entry_cutoff": "13:15",   # expiry day: no new entries from 13:15
    },
    # ── EMC_V1_LIVE_20261011 END ──
    # ── BB3_PAPER_20261226 ── BEGIN — BB_V3 "Beacon" (TD-370): the BB3 study's candidate L, the backtest runner's own defaults
    # (engine/bb_v3/beacon_core.FLAT_DEFAULTS; test_beacon_engine checks they agree). Only mode and lots change in
    # Settings; the mode can be OFF, PAPER or LIVE (BB3_LIVE_20261229, TD-409). PAPER by default.
    "BB_V3": {
        "trade_execution_mode": "PAPER",
        "candle_min": 2, "bb_len": 20, "rsi_len": 14, "max_signals": 10,
        "call_on": True, "call_bb_k": 1.5, "call_rsi": 70.0, "call_st_len": 7, "call_st_mult": 2.0,
        "call_from": "09:15", "call_until": "15:10", "call_cap": 800.0, "call_stop_pct": 15.0, "call_max_losing": 2,
        "put_on": True, "put_bb_k": 2.0, "put_rsi": 25.0, "put_st_len": 10, "put_st_mult": 2.0,
        "put_from": "09:15", "put_until": "12:30", "put_cap": 800.0, "put_stop_pct": 10.0, "put_max_losing": 0,
        "put_gap_filter": True, "put_gap_max": 0.0,
        "put_slow_arm_pct": 20.0, "put_slow_min": 10, "put_slow_st_len": 10, "put_slow_st_mult": 3.0,
        "guard_on": True, "guard_from": "10:00", "guard_until": "11:15",
        "weekend_on": True, "weekend_up": 0.4, "weekend_quiet": 0.2, "weekend_cap": 500.0, "weekend_gap_days": 2,
        "weekend_buy": "15:21", "weekend_sell": "09:20",
        "itm_steps": 10, "min_volume": 300,
        "eod_square_off": "15:20",
        "lots": 10, "lot_size": 0,        # 0 = the contract's own lot (30)
    },
    # ── BB3_PAPER_20261226 ── END
    # ── SNX_V1_20261228 ── BEGIN — SNX_V1 "Sphinx" (TD-390): what Settings can change. The rules are fixed and are NOT here: they come
    # from engine/snx_v1/sphinx_core.FLAT_DEFAULTS, for the backtest and the live engine alike (test_snx_places checks that
    # every value below is the one there).
    "SNX_V1": {
        "trade_execution_mode": "PAPER",
        "lots": 10, "lot_size": 0,        # 0 = the contract's own lot (20; 25 from the 7 Jan 2027 expiry)
        "weekend_on": True, "evening_on": True, "morning_on": True, "break_on": True,      # ── SNX_WEEKEND_20261229 ── weekend_on
    },
    # ── SNX_V1_20261228 ── END
    # ── VET_V1 BEGIN ──
    # ── VET_SELL_SEAL_20261016 ── Defaults are the ONE sealed configuration
    # of Bible Edition 2: NIFTY Sell Positional + Wing — SELL, carried
    # overnight, wing ≤ ₹3, trend 36, ATM −1 (net ₹96.9L, MaxDD ₹6.98L,
    # 7/7 years, 3 Aug 2020 → 7 Aug 2026 at 10 lots; plan with ≈ ₹8L DD —
    # the trend 32/38 plateau neighbours). Chosen over Edition 1's 40 / −2
    # sell config (₹107.2L / ₹10.73L) on a trend × offset grid. The option-
    # BUY configs (Buy A, Buy B, DIXON) are retired from the bible; BUY
    # stays selectable in Settings but is no longer a studied default.
    #
    # ── LIVE / BACKTEST DIVERGENCE LEDGER (read before trusting live) ──
    # 1. WINGS ARE REAL-ONLY LIVE. wing_mode="real_fallback": if no listed
    #    contract sits at or under hedge_max_premium, the entry is SKIPPED.
    #    The backtest may synthesise one. In the sell-positional study 57%
    #    of wings (1,713 of 2,981) were synthetic, so live WILL take
    #    materially fewer sell trades than that backtest unless the cap is
    #    raised. This is the largest known divergence in the strategy.
    # 2. FILLS. Backtest fills at the 1m option close; live crosses a
    #    spread and slips.
    # 3. NO STOP. sl_pct/tp_pct are 0 by design. A SELL position carrying
    #    overnight has NO stop — the wing is the only backstop. SL 40/60/100%,
    #    TP 90%, daily stops and trade caps were tested under SELL in Bible
    #    Edition 2 and rejected (VET_SELL_SEAL_20261016).
    #    ── VET_ED31_20261213 ── Edition 3.1 (13 Dec 2026) adopts a cap of 2 entries a
    #    day and no new entry from 14:30: 2020-01-01..2026-12-11 at 10 lots
    #    ₹113.5L / max DD ₹4.46L vs the Edition 3 seal ₹129.2L / ₹7.19L
    #    (TD-207). The signal, the strikes and the wing are unchanged.
    #    ── VET_MIN_PREMIUM_20261222 ── (TD-324) no entry in an option under ₹30. On 22 Dec 2026
    #    LIVE sold 25350PE at ₹11.15 at 14:00 on expiry day: about ₹390 a lot to gain after
    #    charges, ₹2,857 a lot to lose. 2020-01-01..2026-12-21 at 10 lots, ₹0.25 slippage a leg:
    #    ₹107.9L / max DD ₹4.05L vs ₹106.2L / ₹4.07L without it. A risk rule, not a profit rule.
    "VET_V1": {
        "trade_execution_mode": "PAPER",
        "underlying": "NIFTY",

        # ── signal (frozen study params; changing these leaves the study) ──
        "signal_tf": 5,
        "trend_len": 36,            # ── VET_SELL_SEAL_20261016 ── (was 40)
        "range_len": 0.618,
        "ema_fast1": 10,
        "ema_fast2": 20,
        "warmup_sessions": 10,      # MUST equal the backtest's or signals
                                    # diverge silently at each day's start
        # ── VET_FLIP_GUARD_20261207 ── opening flip guard (TD-163): flips on 5m
        # bars STARTING in [start, end) IST are held; from `end` VET follows the
        # engine again. Same keys as the backtest.
        # ── VET_FG_LIVE_20261209 ── ON 09:25–11:00 by default (Bible Edition 3
        # seal; was OFF 09:30–10:00). A saved VET_V1.json that has these keys
        # keeps its own values; one without them picks this default up.
        "flip_guard_enabled": True,
        "flip_guard_start": "09:25",
        "flip_guard_end": "11:00",

        # ── expression: the four modes live here ──
        "leg_action": "SELL",       # BUY | SELL   ── VET_SELL_SEAL_20261016 ── (was BUY)
        "strike_selection": "atm",
        "atm_offset": -1,           # negative = in-the-money   ── VET_SELL_SEAL_20261016 ── (was -2)
        # ── VET_STRIKE_DTE_20261210 ── offset by CALENDAR days to expiry
        # (TD-179); {} = OFF, atm_offset every day. The 10 Dec 2026 study's
        # "Suggested" is {"0": 0, "4+": -3} with atm_offset -1 (expiry day ATM,
        # 1-3 days -1, 4+ days -3). Keys N / A-B / N+. Same key as the backtest.
        # ── VET_DEFAULTS_ED3_20261210 ── Suggested is the default (Bible Ed. 3,
        # 10 Dec: ₹134.3L / DD ₹4.23L with the ₹4 wing; was {} = off). A saved
        # VET_V1.json that has the key keeps its own value.
        "atm_offset_by_dte": {"0": 0, "4+": -3},
        "hedge_enabled": True,      # SELL only; wing budget below   ── VET_SELL_SEAL_20261016 ── (was False)
        "hedge_max_premium": 4.0,   # ── VET_DEFAULTS_ED3_20261210 ── (was 5.0; Bible Ed. 3, 10 Dec)
        "wing_mode": "real_fallback",   # real_fallback | skip — NEVER synthetic live

        # ── session / lifecycle ──
        "eod_square": False,        # True = intraday, False = carry overnight   ── VET_SELL_SEAL_20261016 ── (was True)
        "session_start": "09:15",
        "entry_cutoff": "14:30",    # ── VET_ED31_20261213 ── (was 15:00; Bible Ed. 3.1, 13 Dec: no new entry from 14:30, a FLIP after it is exit-only)
        "exit_time": "15:15",
        "rollover_enabled": False,

        # ── risk: OFF by design, see divergence ledger note 3 ──
        "sl_pct": 0,
        "tp_pct": 0,
        "daily_mtm_cap": 0,
        "max_trades_per_day": 2,    # ── VET_ED31_20261213 ── (was 0; Bible Ed. 3.1: the opening entry + one flip, a 2nd flip exits and stays flat till the next session)

        # ── selection filters (0 = off) ──
        # ── VET_MIN_PREMIUM_20261222 ── (was 0) a cheaper pick is skipped and asked again at the
        # next 5m bar, as the backtest. premium_min_set marks a file whose value was seen on the
        # Settings page: see _vet_min_premium_move for one saved before this.
        "premium_min": 30,
        "premium_min_set": True,
        "premium_max": 0,
        "min_entry_dte": 0,
        "max_entry_dte": 0,
        "min_entry_volume": 0,

        "quantity": {"lot_size": 65, "lots": 10},
        # ── VET_DTE_LIVE_20261005 ── per-DTE lots / day skip, off by default.
        # Same key + resolver as BRK/ORB (app.engine.dte_live).
        "dte_lot_mult": {},
        # ── MARGIN_CHECK_20261224 ── (TD-341) LIVE: the account is checked for the whole basket
        # before the first order. Not a strategy rule: no backtest reads it. OFF until it is switched on
        # (Anbu 24 Dec 2026): it asks the broker once more, up to about a second before the entry.
        "margin_guard": False,
    },
    # ── VET_V1 END ──
    "TMA_V2": {
        "trade_execution_mode": "PAPER",
        "trade_mode": "POSITIONAL",        # INTRADAY | POSITIONAL
        "cut_neg_mtm_eod": True,           # ── TMA2_CUT_DEFAULT_20261215 ── Bible Ed 1: carry winners, cut losers (was False: carry all)
        "session_start": "09:15",
        "session_end":   "15:10",          # ── TMA2_DEFAULTS_TR_20261211 ── was 15:00 (L)
        "exit_time":     "15:15",
        "wing_mode": "real_fallback",      # real_fallback | skip (NO synthetic live)
        "margin_guard": False,

        # ── LOCKED STUDY PARAMS (UI-hidden, LD2) ──
        "xover_exit_ref": 55,              # EMA13 x EMA55 crossover exit
        "ema144_slope_gate": True,
        # ── USER-FACING STUDY PARAM ──
        "max_extension_pct": 0.8,          # entry-freshness gate (% of spot)
        # ── TMA2_TREND_RULES_20261211 ── optional trend rules (TD-188, Dec 2026
        # study): W weak-open put skip, XH hold past the crossover while in
        # profit, E one strike further out on expiry day.
        # ── TMA2_DEFAULTS_TR_20261211 ── ON by default since v12.0.62 with
        # TP ₹5, entry end 15:10 and hedge ≤ ₹3 (the Bible Ed 1 setup). A saved
        # config without this key keeps the rules OFF (see the load migration).
        "trend_rules": {"enabled": True, "weak_open_pct": 0.15,
                        "xover_hold_pct": 20, "expiry_strike_step": 1},
        # ── TMA2_WEEKEND_KICKER_20261214 ── weekend kicker (TD-216): on a Friday,
        # a spread entered that day, still open at 15:15 and not at a loss, gets
        # the other side's option priced <= premium_max bought at the 15:16
        # candle (same expiry, same quantity) and sold at the 09:20 candle of
        # the next session. ON by default since the release after v12.0.69; a
        # saved config whose trend rules are off keeps it OFF (load migration).
        # buy_time / sell_time are the study's values (not on the Settings page).
        "weekend_kicker": {"enabled": True, "premium_max": 120,
                           "buy_time": "15:16", "sell_time": "09:20"},
        # ── TMA2_EXPIRY_GAP_20261227 ── expiry-day gap rule G (TD-388): on the contract's
        # expiry day, no new entry when NIFTY opens more than gap_pct % from the previous
        # session's close, up or down; a position already open is kept. OFF by default
        # (Anbu, 27 Dec 2026): the built rule adds only Rs 0.74 L over 2020-26 at 10 lots.
        "expiry_gap": {"enabled": False, "gap_pct": 0.25},

        "quantity": {
            "lot_size": 65
        },

        "s1": {
            "main":  {"premium_max": 200, "lots": 10,
                      "sl_pct": 12, "tp_pct": 5,      # ── TMA2_DEFAULTS_TR_20261211 ── was ₹10 (T)
                      "sl_unit": "PCT", "tp_unit": "ABS"},
            "hedge": {"premium_max": 3, "lots": 10},  # ── TMA2_DEFAULTS_TR_20261211 ── was ₹5 (H3)
            "max_trades_per_day": 0
        },
    },
    # ── TMA_V2 END ──
    # ── TSG_V1 BEGIN ──
    # TSG_V1 DEFAULT — 09:16 weekly strangle (backtest-validated config
    # 2026-08-02: MTM SL 35k, target 0, IV Δ+4 pts, trail rejected).
    # expiry_lots (LD5): 0/blank = lots; a nonzero value overrides lots on
    # the contract's expiry day only (live/paper-only knob).
    # ==================================================
    "TSG_V1": {
        "trade_execution_mode": "PAPER",
        "entry_time": "09:16",
        "exit_time": "15:15",
        "entry_late_grace_s": 120,
        "lots": 10,
        "expiry_lots": 12,
        "lot_size": 65,
        "mtm_sl_per_lot": 3500,   # ── TSG_SL_PER_LOT_20261015 ── ₹ PER LOT; day SL = this × the day's lots (0 = off)
        "mtm_sl": 35000,          # read-only mirror = per-lot × lots (recomputed on every load; never read by the engine)
        "mtm_sl_hard_mult": 1.05,   # ── TSG_HARD_STOP_20260911 ── intra-minute hard stop at −SL×1.05 (0 = off)
        "mtm_target": 0,
        "iv_sl_delta_pts": 4,
        "iv_sl_pct": 25,
        "min_entry_iv": 0.10,   # LD11/IV13 entry-IV floor (validated 2026-08-03)
        "margin_guard": False,  # ── MARGIN_CHECK_20261224 ── (TD-341) LIVE only, see VET_V1
        "legs": [
            {"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 120},
            {"id": "L2", "action": "SELL", "opt_type": "PE", "premium_max": 120},
            {"id": "L3", "action": "BUY", "opt_type": "CE", "premium_max": 8},
            {"id": "L4", "action": "BUY", "opt_type": "PE", "premium_max": 8},
        ],
    },
    # ── TSG_V1 END ──
    # ── TSG_V2_20261216 BEGIN ──
    # TSG_V2 "Tigris 2" — TSG_V1 + wings ₹5, IV stop Δ4.5 pts, profit bank
    # ₹4,500/lot (₹45k at 10 lots) re-striking the shorts until 14:30, and a
    # CE BUY ≤ ₹100 after an IV stop and after the basket SL (trail: armed
    # at +75 %, exits 25 % under its best close), exit 15:29. Study
    # 2026-12-15 on the TSG_V1 export 2020-01..2026-12 at ₹0 slippage:
    # Net ₹53.4L → ₹80.3L, max DD ₹3.44L → ₹3.43L, losing months 13 → 11.
    # Ships PAPER: LIVE is the user's Settings flip.
    "TSG_V2": {
        "trade_execution_mode": "PAPER",
        "entry_time": "09:16",
        "exit_time": "15:29",
        "entry_late_grace_s": 120,
        "lots": 10,
        "expiry_lots": 0,         # 0 = same as lots (the study traded 10 lots every day)
        "lot_size": 65,
        "mtm_sl_per_lot": 3500,
        "mtm_sl": 35000,          # read-only mirror = per-lot × lots
        "mtm_sl_hard_mult": 1.05,
        "mtm_target": 0,
        "iv_sl_delta_pts": 4.5,
        "iv_sl_pct": 0,
        "min_entry_iv": 0.10,
        "mtm_bank_per_lot": 3500,          # ₹ per lot; bank = this × the day's lots (0 = off)  ── TSG_V2_ED11_20261216 ── was 4500
        "bank_reentry_cutoff": "14:30",
        "bank_max_per_day": 0,
        "adj_buy_ce_max": 110,             # CE adjustment buy: highest premium ≤ this (0 = off)  ── TSG_V2_ED11_20261216 ── was 100
        "adj_buy_pe_max": 0,               # PE adjustment buy off (study: puts did not pay)
        "adj_after_iv_sl": True,
        "adj_after_mtm_sl": True,
        "adj_sl_pct": 0,
        "adj_tp_pct": 0,
        "adj_trail_arm_pct": 75,
        "adj_trail_giveback_pct": 25,
        "adj_cutoff": "",
        "adj_sl_from": "14:00",            # ── TSG_V2_ED11_20261216 ── the buy after the basket SL only from this time (blank = any time)
        # ── TSG_V2_ED2_20261217 ── Edition 2 (TD-264): wings ≤ ₹3.5 away from expiry (the legs' ₹5 on
        # expiry day), the buy after the basket SL on expiry day only, the noon trend buy.
        # A file saved before Edition 2 has none of these keys, so it reads them from here.
        # Backtest (native runner, 1,466 days to 11 Dec 2026, ₹0 / 0.25 / 0.50 a leg): Net ₹103.9 / 81.3 / 58.7 L
        # (── TSG_V2_HELD_20261217 ── DEF-205: ₹104.1 / 81.5 / 58.9 L while the adjustment buy could take a held CE).
        "wing_max_away": 3.5,              # ₹: BUY legs' cap away from expiry (0 = the legs' own)
        "adj_sl_expiry_only": True,
        "noon_buy": True,
        "noon_time": "12:00",
        "noon_move_pct": 0.25,             # % NIFTY move since entry that triggers it
        "noon_cap": 120,                   # ₹: dearest option ≤ this
        "noon_stop_pct": 40,
        "noon_be_pct": 50,
        "noon_check": "13:30",             # sold here if below entry (blank = no check)
        "noon_min_mtm_per_lot": 2000,      # ₹/lot: no noon buy when the day MTM is below −this × lots
        "margin_guard": False,             # ── MARGIN_CHECK_20261224 ── (TD-341) LIVE only, the 09:16 basket; see VET_V1
        "legs": [
            {"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 120},
            {"id": "L2", "action": "SELL", "opt_type": "PE", "premium_max": 120},
            {"id": "L3", "action": "BUY", "opt_type": "CE", "premium_max": 5},
            {"id": "L4", "action": "BUY", "opt_type": "PE", "premium_max": 5},
        ],
    },
    # ── TSG_V2_20261216 END ──
}


# ── IC4_ICEFIELD_20261211 BEGIN ── Icefield (IC_V4) defaults ────────────────────────────
IC4_FEATURES = {
    "trade_execution_mode": "OFF",
    "adjust_open_drop_pct": 0.2,                  # D
    # ── IC4_ED2_20261213 ── Edition 2 (TD-208): call adjustment cap ₹120, both adjustment
    # buys on a TRAILING target (armed at +75 %, closed 25 % under the best close) in place
    # of the fixed 100 % / 90 % one. Put cap ₹88 stays (── IC4_PUT_CAP88_20261211 ──).
    "adjust": {"L1": {"premium_max": 120, "tp_val": 0, "trail_arm": 75, "trail_pct": 25},
               "L2": {"premium_max": 88, "tp_val": 0, "trail_arm": 75, "trail_pct": 25}},   # A / C / T
    "second_condor": {                            # H
        "enabled": True,
        "delay_min": 30,          # minutes after the last short closed
        "cutoff": "14:30",        # no second condor after this time  ── IC4_ED2_20261213 ── S
    },
    "rsi_hold": {                                 # R
        "enabled": True,
        "rsi_level": 70,          # call: RSI >= level; put: RSI <= 100 - level
        "rsi_period": 14,         # NIFTY 1-minute closes, Wilder smoothing
        "backstop_pct": 55,       # a held short still closes at entry +55%
        "from_time": "09:30",     # no hold before this time
        "restore": True,          # RSI back + premium under the stop -> stop restored
    },
}


def _ic4_merge(dst: dict, src: dict) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _ic4_merge(dst[k], v)
        else:
            dst[k] = deepcopy(v)


def _ic4_overlay(cfg: dict) -> dict:
    """Lay IC4_FEATURES over an Icarus-shaped config. Adjustment lots follow
    the condor's short lots (the study's rule: adjustment lots = condor lots)."""
    out = deepcopy(cfg)
    _ic4_merge(out, IC4_FEATURES)
    shorts = [l for l in (out.get("legs") or []) if l.get("action") == "SELL"]
    for i, side in enumerate(("L1", "L2")):
        a = (out.get("adjust") or {}).get(side)
        if isinstance(a, dict) and i < len(shorts):
            a["lots"] = int(shorts[i].get("lots") or a.get("lots") or 0)
    return out


def _ic4_seed_from_ic2(default: dict) -> dict:
    """First boot only (IC_V4.json absent): Icefield starts as a CLONE of the
    user's own Icarus config (~/.scalp-app/strategies/IC_V2.json — their lots,
    times, stops), mode OFF, with A/D/H/R on top. No IC_V2.json (or unreadable)
    → the built-in default. IC_V2.json is only read, never written."""
    try:
        with _get_strategy_path("IC_V2").open("r", encoding="utf-8") as f:
            ic2 = json.load(f)
        if not isinstance(ic2, dict) or not ic2.get("legs"):
            return default
        base = deepcopy(DEFAULT_STRATEGY_CONFIGS.get("IC_V2", {}))
        _ic4_merge(base, ic2)
        write_audit_log("[CONFIG][IC_V4] first boot — seeded from IC_V2.json (mode OFF) + A/D/H/R")
        return _ic4_overlay(base)
    except Exception as e:
        write_audit_log(f"[CONFIG][IC_V4] IC_V2.json not usable for the seed ({e!r}) — built-in default")
        return default


DEFAULT_STRATEGY_CONFIGS["IC_V4"] = _ic4_overlay(DEFAULT_STRATEGY_CONFIGS["IC_V2"])
# ── IC4_ICEFIELD_20261211 END ──


# ── VET_MIN_PREMIUM_20261222 ── (TD-324) until this release every VET_V1.json was saved with
# premium_min 0, a key the Settings page never showed, so nobody chose it. A file without
# premium_min_set that sells options gets the ₹30 default. Read-time only (file untouched). The
# next save writes premium_min_set, and from then on the file's value is followed, 0 (off) too.
def _vet_min_premium_move(saved, merged: dict) -> None:
    if not isinstance(saved, dict) or "premium_min_set" in saved:
        return
    try:
        if float(saved.get("premium_min") or 0) == 0:
            sells = str(merged.get("leg_action") or "").upper() == "SELL"
            merged["premium_min"] = DEFAULT_STRATEGY_CONFIGS["VET_V1"]["premium_min"] if sells else 0
    except (TypeError, ValueError) as e:
        write_audit_log(f"[CONFIG][VET_MIN_PREMIUM] skipped: {e!r}")


def _get_strategy_path(strategy_id: str) -> Path:
    return STRATEGY_DIR / f"{strategy_id}.json"


# ── DEGRADED_READ_EX BEGIN ──────────────────────────────────────────
# load_strategy_config_ex is the NEW authoritative loader. It returns
# (config, degraded) where degraded=True means the on-disk config could not
# be read cleanly this instant and the returned dict is the in-memory
# default. Callers that make mode-sensitive decisions (e.g. HA_V1's
# HATradeManager._mode) MUST use this form so a transient I/O fault can be
# told apart from a genuine user setting.
#
# load_strategy_config (below) is a thin wrapper preserving the original
# signature and behaviour for every existing caller — zero behavioural
# change on clean reads.
#
# EXISTS() HOLE (closed 2026-07-06 — fd-exhaustion incident):
#   The previous `if not path.exists(): seed()` pre-check was unsafe under
#   OSError(24, 'Too many open files'): Path.exists() swallows OSError and
#   returns False, mis-routing an EXISTING file into the seed branch —
#   which runs save_strategy_config(default) and CLOBBERS the user's tuned
#   config. We now attempt the open directly and route on exception type:
#     FileNotFoundError → positively-confirmed absent → seed (first run)
#     any other error   → degraded → in-memory default, file UNTOUCHED
# ────────────────────────────────────────────────────────────────────

def _load_strategy_config_ex_uncached(strategy_id: str):   # ── SCALP_BT_CFG_CACHE_20260826 ──
    """
    Load a strategy config, merging the persisted file over the hardcoded
    default. Returns (config, degraded).

    SAFETY (revised — the 2026-06-15 paper→live flip postmortem):
      Previously, ANY read failure on an EXISTING file ran
      `save_strategy_config(strategy_id, default)` and returned the default.
      That was catastrophic: a transient I/O fault (the same fault throwing
      "unable to open database file" elsewhere) would OVERWRITE the user's
      real on-disk config with defaults — and SCALP_V1's default was LIVE.
      A momentary glitch thus became a PERMANENT paper→live flip that punched
      real orders until noticed by hand the next day.

      BEHAVIOUR:
        - File CONFIRMED ABSENT (FileNotFoundError from the open itself —
          genuine first run): seed the default to disk and return it. If even
          the seed write fails (I/O fault), return the default in-memory and
          flag degraded.
        - File PRESENT but UNREADABLE this instant (transient I/O, fd
          exhaustion, or genuine corruption): return the default IN MEMORY
          for this single call, but DO NOT TOUCH THE FILE. The next clean
          read recovers the user's real settings. The degraded read is
          logged LOUDLY so it is never again an invisible flip.

      This change protects EVERY key in the file (premium ranges, lot sizes,
      sessions, …), not just the execution mode — a transient read can no
      longer silently reset a user's tuned parameters to defaults.
    """
    path    = _get_strategy_path(strategy_id)
    default = deepcopy(DEFAULT_STRATEGY_CONFIGS.get(strategy_id, {}))

    try:
        with path.open("r", encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        # Positively-confirmed absent — genuine first run. Seed the default.
        if strategy_id == "IC_V4":                        # ── IC4_ICEFIELD_20261211 ──
            default = _ic4_seed_from_ic2(default)
        # (Safe: there is no user data to clobber, and the default is now
        # PAPER for every strategy.) Best-effort: a seed-write failure under
        # an I/O fault must not raise into the caller.
        try:
            save_strategy_config(strategy_id, default)
        except Exception as e:
            write_audit_log(
                f"[CONFIG][SEED_FAILED] {strategy_id}: config file absent and "
                f"the seed write failed ({e!r}) — using in-memory default this "
                f"call (degraded)."
            )
            return _apply_bt_override(strategy_id, default), True
        return _apply_bt_override(strategy_id, default), False
    except Exception as e:
        # File EXISTS (or existence could not be confirmed) but could not be
        # read/parsed right now. DO NOT WRITE. Return the default in-memory
        # only; leave the on-disk file intact so a later clean read recovers
        # the user's real config. Log loudly so this is traceable in seconds,
        # not hours.
        write_audit_log(
            f"[CONFIG][READ_DEGRADED] {strategy_id}: existing config could not be "
            f"read ({e!r}) — using IN-MEMORY default for THIS call only, file left "
            f"UNTOUCHED. Execution mode falls back to PAPER. If this repeats, the "
            f"machine has an I/O/disk problem that must be fixed."
        )
        return _apply_bt_override(strategy_id, default), True

    merged = deepcopy(default)
    deep_update(merged, cfg)

    # ── IC4_ED2_20261213 ── Icefield Edition 2 became the IC_V4 default in the
    # release after v12.0.67. A file saved before it has no trail_arm key: one
    # still on Edition 1's adjustment values (call cap as Icarus, put 88 / 90,
    # second condor by 14:00) moves to Edition 2 in full — the study picked
    # those values, nobody typed them. A hand-edited one keeps its own values
    # with the trail OFF, so it never runs half of Edition 2.
    if strategy_id == "IC_V4" and isinstance(cfg, dict) and isinstance(cfg.get("adjust"), dict) \
            and "trail_arm" not in (cfg["adjust"].get("L1") or {}):
        _a1 = cfg["adjust"].get("L1") or {}
        _a2 = cfg["adjust"].get("L2") or {}
        _ic2 = (DEFAULT_STRATEGY_CONFIGS.get("IC_V2") or {}).get("adjust") or {}
        _ed1 = (_a1.get("premium_max") == (_ic2.get("L1") or {}).get("premium_max")
                and _a1.get("tp_val") == (_ic2.get("L1") or {}).get("tp_val")
                and _a2.get("premium_max") == 88 and _a2.get("tp_val") == 90
                and (cfg.get("second_condor") or {}).get("cutoff", "14:00") == "14:00")
        if _ed1:
            for _s in ("L1", "L2"):
                merged["adjust"][_s].update({k: v for k, v in IC4_FEATURES["adjust"][_s].items()})
            merged.setdefault("second_condor", {})["cutoff"] = IC4_FEATURES["second_condor"]["cutoff"]
        else:
            for _s in ("L1", "L2"):
                merged["adjust"][_s].update({"trail_arm": 0, "trail_pct": 0})
        # ── IC_ADJ_GRID_20261214 ── save the decision into the file, once: only the keys
        # it decides (adjustment cap / TP / trail, second-condor cutoff); everything else
        # stays as the user saved it. The next load has trail_arm and skips this block,
        # so the line below is logged once, not on every read (DEF-165).
        _own = deepcopy(cfg)
        for _s in ("L1", "L2"):
            _own["adjust"][_s] = {**(_own["adjust"].get(_s) or {}),
                                  **{k: merged["adjust"][_s][k] for k in ("premium_max", "tp_val", "trail_arm", "trail_pct")
                                     if k in merged["adjust"][_s]}}
        if _ed1:
            _own["second_condor"] = {**(_own.get("second_condor") or {}), "cutoff": merged["second_condor"]["cutoff"]}
        try:
            save_strategy_config(strategy_id, _own)
            write_audit_log("[CONFIG][IC_V4] Edition 2: adjustment buys cap 120/88, trailing target 75/25, "
                            "second condor by 14:30 (file was on Edition 1's values; saved)" if _ed1 else
                            "[CONFIG][IC_V4] trail keys saved at 0 / 0 (hand-edited adjustment values kept)")
        except Exception as _e:
            if "IC_V4" not in _IC4_ED2_SAVE_WARNED:
                _IC4_ED2_SAVE_WARNED.add("IC_V4")
                write_audit_log(f"[CONFIG][IC_V4] Edition 2 migration applied in memory; the file could not be "
                                f"saved ({_e!r}) — it is retried on the next load")

    # ── TMA2_DEFAULTS_TR_20261211 ── the trend rules became a default in
    # v12.0.62. A TMA_V2 config saved before v12.0.61 has no trend_rules key
    # and still holds its own TP / entry end / hedge: keep its rules OFF, so
    # a running setup never switches on half the study setup by itself.
    if strategy_id == "TMA_V2" and isinstance(cfg, dict) and "trend_rules" not in cfg:
        merged["trend_rules"] = {**merged.get("trend_rules", {}), "enabled": False}

    # ── TMA2_WEEKEND_KICKER_20261214 ── the weekend kicker became a default in
    # the release after v12.0.69. It was studied on the trend-rule setup: a file
    # saved before it (no weekend_kicker key) gets it ON when its trend rules
    # are on, and OFF when they are off — a setup on its own values never
    # switches on a study add-on by itself. A saved switch is always followed.
    if strategy_id == "TMA_V2" and isinstance(cfg, dict) and "weekend_kicker" not in cfg \
            and not (merged.get("trend_rules") or {}).get("enabled"):
        merged["weekend_kicker"] = {**merged.get("weekend_kicker", {}), "enabled": False}

    # ── EMC_E_SEAL_20261212 ── Edition E became the EMC_V1 default in
    # the release after v12.0.62. A file saved before it (no arm_hyst_pct key) that still holds
    # the untouched 2026-10-11 seal moves to E in full (its blackout 09:30–10:00
    # becomes 09:30–11:00; the new keys come from the default above) — the
    # seal is not user-editable, so nobody chose those values. A file whose
    # sealed keys were edited by hand keeps them, with the E rules OFF, so it
    # never runs half of Edition E.
    if strategy_id == "EMC_V1" and isinstance(cfg, dict) and "arm_hyst_pct" not in cfg:
        _seal = {"ema_fast": 7, "ema_slow": 20, "sl_pts": 31, "tp_pts": 100, "sel_prem_min": 150,
                 "sel_prem_max": 200, "entry_cutoff": "14:00", "eod_square_off": "15:15",
                 "max_losses_per_day": 4, "arm_skip_from": "09:30", "arm_skip_to": "10:00"}
        if all(k not in cfg or cfg[k] == v for k, v in _seal.items()):
            merged["arm_skip_to"] = "11:00"
        else:
            merged.update({"arm_hyst_pct": 0.0, "rearm_after_tp": False, "blackout_no_entry": False,
                           "expiry_sl_pts": 0, "expiry_entry_cutoff": ""})

    # --------------------------------------------------
    # MIGRATION: strip target_override from persisted
    # SCALP_V1 configs (it no longer applies).
    # --------------------------------------------------
    if strategy_id == "SCALP_V1":
        merged.pop("target_override", None)

    # --------------------------------------------------
    # MIGRATION: ce_lots / pe_lots → lots  (BB_V1)
    # --------------------------------------------------
    if strategy_id == "BB_V1":
        if merged.get("lots") == 1:
            old = cfg.get("ce_lots") or cfg.get("pe_lots")
            if old and int(old) > 1:
                merged["lots"] = int(old)

        total = merged.get("lots", 1)
        l1    = merged.get("lots_leg1", 1)
        l2    = merged.get("lots_leg2", 1)
        if merged.get("multiple_targets") and (l1 + l2 != total):
            merged["lots_leg1"] = (total + 1) // 2
            merged["lots_leg2"] = total // 2

    # --------------------------------------------------
    # MIGRATION: BB_V2 ce_lots / pe_lots guard
    # --------------------------------------------------
    if strategy_id == "BB_V2":
        if merged.get("lots") == 1:
            old = cfg.get("ce_lots") or cfg.get("pe_lots")
            if old and int(old) > 1:
                merged["lots"] = int(old)

    # --------------------------------------------------
    # ── TSG_SL_PER_LOT_20261015 ── MTM SL is entered PER LOT.
    # A file saved before this patch holds only the basket total `mtm_sl`
    # at its own `lots`: derive per-lot from it (read-time, file untouched)
    # so today's stop is unchanged to the rupee. `mtm_sl` is then rewritten
    # as a read-only mirror (per-lot × lots) for readers showing the total.
    # --------------------------------------------------
    if strategy_id in ("TSG_V1", "TSG_V2"):   # ── TSG_V2_20261216 ──
        try:
            _lots = max(1, int(merged.get("lots") or 1))
            if (str(cfg.get("mtm_sl_per_lot") if cfg.get("mtm_sl_per_lot") is not None else "").strip() == ""
                    and str(cfg.get("mtm_sl") if cfg.get("mtm_sl") is not None else "").strip() != ""):
                merged["mtm_sl_per_lot"] = round(abs(float(cfg.get("mtm_sl") or 0)) / _lots, 2)
            _pl = abs(float(merged.get("mtm_sl_per_lot") or 0))
            merged["mtm_sl_per_lot"] = _pl
            merged["mtm_sl"] = round(_pl * _lots, 2)
        except Exception as e:
            write_audit_log(f"[CONFIG][TSG_SL_PER_LOT] migration skipped: {e!r}")

    # --------------------------------------------------
    # ── TSG_V2_ED11_20261216 ── TSG_V2 Edition 1.1 (TD-247). A file saved before it has no
    # `adj_sl_from`: it gets 14:00 (the default) and, where it still holds the
    # Edition 1 value, bank 4,500 → 3,500 /lot and CE buy cap 100 → 110.
    # Read-time only (file untouched); a value the user changed is kept. The
    # first Settings save writes `adj_sl_from`, so this never runs again.
    # --------------------------------------------------
    if strategy_id == "TSG_V2" and isinstance(cfg, dict) and "adj_sl_from" not in cfg:
        try:
            if float(cfg.get("mtm_bank_per_lot", 3500) or 0) == 4500:
                merged["mtm_bank_per_lot"] = 3500
            if float(cfg.get("adj_buy_ce_max", 110) or 0) == 100:
                merged["adj_buy_ce_max"] = 110
        except Exception as e:
            write_audit_log(f"[CONFIG][TSG_V2_ED11] migration skipped: {e!r}")

    if strategy_id == "VET_V1":   # ── VET_MIN_PREMIUM_20261222 ──
        _vet_min_premium_move(cfg, merged)

    # BACKTEST override (no-op when unset) — LAST step so it wins over disk.
    return _apply_bt_override(strategy_id, merged), False


# ── SCALP_BT_CFG_CACHE_20260826 BEGIN ────────────────────────────────
# Backtest-ONLY read cache. Profile (D13): StrategyEngine's entry path
# calls load_strategy_config on every signal-candidate candle — 7,487
# disk reads + json parses + merge deepcopies per month-run (~24% of
# serial runtime) for a value that is CONSTANT while a backtest override
# is installed (_apply_bt_override wins over disk, LAST).
#
#   • NO override active (all of live, always): straight delegation to
#     the unchanged original body — zero live behaviour change. The gate
#     is the SAME _BT_CONFIG_OVERRIDE truthiness _apply_bt_override uses.
#   • Override active: first read computes via the original path and is
#     cached, identity-pinned to the override object — a new run installs
#     a new override dict, which invalidates by `is` comparison. Degraded
#     reads are NEVER cached (transient I/O faults must stay transient).
#     Subsequent reads return a deepcopy of the cached result, preserving
#     the private-dict-per-caller contract every existing caller has.
_BT_CFG_CACHE: dict = {}


def load_strategy_config_ex(strategy_id: str):
    """Cached facade over _load_strategy_config_ex_uncached. Public name,
    signature and semantics unchanged for every caller; see the fence
    comment above for the exact cache contract."""
    ov = _BT_CONFIG_OVERRIDE.get()
    if not ov or strategy_id not in ov:
        return _load_strategy_config_ex_uncached(strategy_id)
    hit = _BT_CFG_CACHE.get(strategy_id)
    if hit is not None and hit[0] is ov:
        return deepcopy(hit[1]), False
    cfg, degraded = _load_strategy_config_ex_uncached(strategy_id)
    if degraded:
        return cfg, degraded
    _BT_CFG_CACHE[strategy_id] = (ov, cfg)
    return deepcopy(cfg), False
# ── SCALP_BT_CFG_CACHE_20260826 END ──────────────────────────────────


def load_strategy_config(strategy_id: str) -> dict:
    """
    Original public loader — thin wrapper over load_strategy_config_ex.
    Identical return value and semantics for every existing caller; the
    degraded flag is simply dropped. Callers that must distinguish a degraded
    read (HA_V1 mode resolution) use load_strategy_config_ex directly.
    """
    cfg, _degraded = load_strategy_config_ex(strategy_id)
    return cfg
# ── DEGRADED_READ_EX END ────────────────────────────────────────────


_IC4_ED2_SAVE_WARNED = set()   # ── IC_ADJ_GRID_20261214 ── a failed migration save is logged once per run


def save_strategy_config(strategy_id: str, cfg: dict):
    path = _get_strategy_path(strategy_id)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f"{strategy_id}_",
        suffix=".json"
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
    # ── PARITY_CAPTURE_20261029 ── every saved config is also logged (with its
    # time) in the recorder, so the parity ledger replays a day with the config
    # that was live at each minute — not only the 09:14 snapshot. Admin only,
    # deduplicated by hash, on its own short thread (never waits on a recorder
    # lock), lazy import; can never fail or slow a save.
    try:
        from app.recorder.rec_jobs import record_config_change_async
        record_config_change_async(strategy_id, cfg)
    except Exception:
        pass
    # ── TRUST_KEEP_20261217 ── (TD-275) the same save is kept in exports/trust_config.json, which the nightly
    # backup carries; the recorder is off on a VPS. Admin only, by hash, own short thread; cannot fail a save.
    try:
        from app.trust.trust_keep import record_change_async
        record_change_async(strategy_id, cfg)
    except Exception:
        pass


def deep_update(base: dict, incoming: dict):
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_update(base[k], v)
        else:
            base[k] = v