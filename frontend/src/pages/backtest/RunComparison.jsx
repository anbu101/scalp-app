// frontend/src/pages/backtest/RunComparison.jsx
//
// Backtest Run Comparison — an analytics tool (not just a viewer) for the
// Backtest page. Lists every persisted run with the PARAMETERS used and an
// EXHAUSTIVE KPI set, and lets you filter, sort, multi-select to compare
// side-by-side (with deltas + overlaid equity curves), inspect one run, and
// delete unwanted runs.
//
// DATA SOURCES (existing API, plus two small backend additions):
//   GET    /api/backtest/runs?limit=N      → [{run_id, strategy_id, underlying,
//            date_from, date_to, status, created_at, finished_at, summary, config}]
//          (config now included — see backend additions doc)
//   GET    /api/backtest/runs/{run_id}      → full run incl. trades (lazy-loaded
//            only when a run is opened/compared, so KPIs match Backtest.jsx exactly)
//   DELETE /api/backtest/runs/{run_id}      → delete a run (backend addition)
//
// KPI PARITY: this file imports `computeMetrics` from Backtest.jsx so every KPI
// (profit factor, expectancy, return/DD, hold times, streaks, exit-reason
// splits, day/instrument/side breakdowns, equity curve) is byte-for-byte what
// the run's own Summary/Advanced tabs show. No KPI is re-implemented here.
//
// This component is self-contained and takes the shared design primitives +
// helpers as props from the host page, so it never duplicates tokens or math.

import React, { useEffect, useState, useMemo, useCallback, useRef } from "react";
import AiPanel from "./AiPanel";   // ── AI_PANEL ──
import ReportView, { buildReportHtml } from "./ReportView";   // ── REPORT_VIEW ──
import { tsgBankText } from "./tsgBankPerLot";   // ── TSG2_BANK_PER_LOT_20261219 ──
import { lotCompOf, lotCompChip, scaleLots, lotSizeOf, perBaseLotOf } from "./lotCompounding";   // ── LOT_COMP_20260924 ── ── LOT_COMP_EQ_20260924 ──
import { fibParamSummary, isFibConfig } from "./fibConfig";   // ── FIB_V1_20261224 ──
import { bb3ParamSummary, bb3Stored, isBb3Config } from "./beaconConfig";   // ── BB3_BACKTEST_20261226 ──
import { snxParamSummary, snxForCompare, isSnxConfig } from "./sphinxConfig";   // ── SNX_V1_20261228 ──
import { emberParamSummary, isEmberConfig, runGroup } from "./emberConfig";   // ── EMBER_F_20270101 ──
import { Button } from "../../components/kit/ui";   // ── UI_SAY_IT_20261225 ──
import { fmtDay, fmtMoney, fmtStamp } from "../../components/kit/format";   // ── UI_ONE_LOOK_20261225 ──
import { differing, flatten, keyWords, partsOfLine, partsText, runDiffs, valueWords } from "./runDiff";   // ── UI_ONE_LOOK_20261225 ── what tells the runs of one strategy apart
import { fmtIcSl, brkParamSummary, orvParamSummary, orbParamSummary, stfcParamSummary, emcParamSummary } from "./paramFormat";   // ── STRAT_PRUNE_20261216 ── cbo/fvg formatters gone   // ── EMC_V1_20261011 ──   // ── FVG_V1_20260916 ── ── STFC_OPT_20260913 ──   // ── IC_IV_SL ── ── CBO_PARAMS_EXPORT_20260830 ──

// Persisted column (metric) selection — survives navigation + app restart.
// Bump the version suffix if the default set changes meaningfully.
const COLS_LS_KEY = "scalp_compare_metric_cols_v1";

function loadSelectedKeys(allDefs) {
  try {
    const raw = localStorage.getItem(COLS_LS_KEY);
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr)) {
        // keep only keys that still exist (defs can change across versions)
        const valid = new Set(allDefs.map((d) => d.key));
        const filtered = arr.filter((k) => valid.has(k));
        if (filtered.length) return new Set(filtered);
      }
    }
  } catch { /* ignore */ }
  return new Set(allDefs.filter((d) => d.def).map((d) => d.key));  // defaults
}

function saveSelectedKeys(set) {
  try { localStorage.setItem(COLS_LS_KEY, JSON.stringify([...set])); } catch { /* ignore */ }
}

/* ============================================================================
   ── PARAMS_FULL BEGIN ──
   Parameter model — the FULL union of config keys across every strategy the
   backtest supports (SCALP_V1/V3/V4/V5, HA_V1, HA_SELL), each with a
   short human label and a getter. Drives the params columns + compare rows.
   Rows where NO selected run sets the param are hidden automatically, so each
   comparison only shows the knobs that actually apply.
   ========================================================================== */
const _fmtConds = (arr) =>
  Array.isArray(arr) && arr.length
    ? arr.map((c) => String(c).replace("COND", "C")).join("+")
    : null;

const PARAM_DEFS = [
  { key: "date_from",        label: "From",           get: (r) => r.date_from },
  { key: "date_to",          label: "To",             get: (r) => r.date_to },
  { key: "premium_min",      label: "Prem min",       get: (r) => r.config?.option_premium?.min },
  { key: "premium_max",      label: "Prem max",       get: (r) => r.config?.option_premium?.max },
  // WICK_V1 (retired) — kept so archived runs still render their params
  { key: "timeframe",        label: "Timeframe (m)",  get: (r) => r.config?.timeframe_minutes },
  { key: "top_wick_min",     label: "Top wick min",   get: (r) => r.config?.top_wick_min },
  { key: "dual_side",        label: "1 CE + 1 PE",    get: (r) => (r.config?.dual_side_mode ? "ON" : null) },
  // V1 / hedge / HA
  { key: "rr",               label: "R:R",            get: (r) => r.config?.risk_reward_ratio },
  { key: "min_sl",           label: "Min SL",         get: (r) => r.config?.min_sl_points },
  { key: "max_sl",           label: "Max SL cap",     get: (r) => r.config?.max_sl_points },
  { key: "risk_max_sl",      label: "Risk Max SL",    get: (r) => r.config?.risk_max_sl_points },
  { key: "hedge_sl",         label: "Hedge SL",       get: (r) => r.config?.hedge_sl_points },
  // V5 (and retired WICK) absolute points
  { key: "sl_points",        label: "SL pts",         get: (r) => r.config?.sl_points },
  { key: "tp_points",        label: "TP pts",         get: (r) => r.config?.tp_points },
  // HA-specific
  { key: "fixed_target",     label: "Fixed target",   get: (r) => (r.config?.target_override?.enabled ? `${r.config.target_override.points} pts` : null) },
  { key: "entry_conds",      label: "Entry conds",    get: (r) => _fmtConds(r.config?.entry_conditions) },
  // ── HA_COND1_RETRACE ── the config-diff matrix decides "same params or not"
  // by string equality on this value; a retrace run and a market-entry run
  // with otherwise identical params differ ONLY here.
  { key: "c1_retrace",       label: "C1 retrace",     get: (r) => (r.config?.cond1_retrace?.enabled ? `${r.config.cond1_retrace.frac ?? 0.5}× / ${r.config.cond1_retrace.ttl_bars ?? 5}b` : null) },
  // ── HA_COND_WINDOWS / HA_DAILY_CAP ── partitioned and capped runs must
  // never diff as identical params against unrestricted ones.
  { key: "cond_windows",     label: "Cond windows",   get: (r) => { const w = r.config?.condition_windows; return (w && Object.keys(w).length) ? Object.entries(w).map(([c, v]) => `${String(c).replace("COND", "C")} ${v.start}–${v.end}`).join(" · ") : null; } },
  // ── SCALP_V1_BT_FILTERS_UI_20260823 ── a blackout-filtered run and an
  // unfiltered run must never diff as identical params in the matrix.
  { key: "entry_blackout",   label: "Entry blackout", get: (r) => (r.config?.entry_blackout?.enabled ? `${r.config.entry_blackout.start}–${r.config.entry_blackout.end}` : null) },
  // ── SCALP_V1_ENTRY_SIZING_20260823 ── a sized run and a fixed-lots run
  // must never diff as identical params; likewise spread-gated vs open.
  { key: "risk_sizing",      label: "Risk sizing",    get: (r) => (r.config?.risk_sizing?.enabled ? `₹${r.config.risk_sizing.rupee_risk}/trade` : null) },
  { key: "max_spread",       label: "Max spread pts", get: (r) => (Number(r.config?.entry_max_spread_points) > 0 ? String(r.config.entry_max_spread_points) : null) },
  // ── SCALP_V1_EMA_GATE_20260824 ──
  { key: "ema_gate",         label: "EMA gate",       get: (r) => (r.config?.ema_gate?.enabled ? `${r.config.ema_gate.period}/${r.config.ema_gate.slope_lookback}b ≥${r.config.ema_gate.min_slope_pts}` : null) },
  { key: "tp_mult",          label: "TP multiplier",  get: (r) => (Number(r.config?.tp_multiplier) > 0 && Number(r.config?.tp_multiplier) !== 1 ? `${r.config.tp_multiplier}×` : null) },
  { key: "v3_confirm",       label: "Entry confirm",  get: (r) => (r.config?.entry_confirmation?.enabled ? "1 candle" : null) },   // ── SCALP_V3_CONFIRM_20260826 ──
  { key: "fresh_entry",      label: "Fresh entry",    get: (r) => (r.config?.require_fresh_entry ? "on" : null) },   // ── SCALP_V1_FRESH_ENTRY_20260824 ──
  { key: "mtm_stop",         label: "Daily MTM stop", get: (r) => (Number(r.config?.daily_max_mtm_loss) > 0 ? `₹${r.config.daily_max_mtm_loss}` : null) },   // ── SCALP_V1_MTM_STOP_20260824 ──
  { key: "hedge_leg",        label: "Hedge leg",      get: (r) => (r.config?.hedge_leg?.enabled ? `buy ≤₹${r.config.hedge_leg.max_premium}` : null) },   // ── SCALP_V1_HEDGE_LEG_20260824 ──
  { key: "vwap_filter",      label: "VWAP filter",    get: (r) => { if (!r.config?.vwap_filter?.enabled) return null; const _mb = Number(r.config.vwap_filter.min_below_pts) || 0; return _mb < 0 ? `within +${-_mb}` : `below ≥${_mb}`; } },   // ── SCALP_V1_UI_TIDY_20260827 ── Config B's band reads "within +10"
  { key: "atm_skew",         label: "ATM skew",       get: (r) => (r.config?.atm_skew_filter?.enabled ? `${r.config.atm_skew_filter.invert ? "dearer" : "cheaper"} ${r.config.atm_skew_filter.parity_adjust ? `parity ${r.config.atm_skew_filter.carry_pts}` : "raw"} ≥${Number(r.config.atm_skew_filter.min_diff_pts) || 0}` : null) },   // ── SCALP_V1_ATM_SKEW_PARITY_20260826 ── direction AND basis AND carry, so no two skew runs can diff as identical params
  { key: "eod_squareoff",    label: "EOD square-off", get: (r) => ((r.config?.eod_squareoff_time || r.config?.eod_square_off) ? String(r.config.eod_squareoff_time || r.config.eod_square_off) : "day end (legacy)") }   /* ── CBO_PARAMS_EXPORT_20260830 ── CBO's key is eod_square_off */,   // ── SCALP_V5_EOD_UI_20260825 ── always shown: legacy vs parity is the headline difference
  { key: "day_cap",          label: "Max trades/day", get: (r) => (Number(r.config?.max_trades_per_day) > 0 ? String(r.config.max_trades_per_day) : null) },
  { key: "max_trades_side",  label: "Max trades/side",get: (r) => r.config?.max_trades_per_side },
  { key: "tp_hold",          label: "TP hold candles",get: (r) => r.config?.tp_hold_extra_candles || null },
  // IC_V1
  { key: "ic_entry",         label: "Entry time",     get: (r) => r.config?.entry_time },
  { key: "ic_exit",          label: "EOD time",       get: (r) => r.config?.exit_time },
  // ── IC_IV_SL ── fmtIcSl, NOT an inline template. The config-diff matrix
  // decides "same params or not" by STRING EQUALITY on this value, so a
  // premium stop of 30% and a vol stop of 30% IV rendering alike would make
  // two structurally different runs compare as identical.
  { key: "ic_legs",          label: "Legs",           get: (r) => Array.isArray(r.config?.legs) ? r.config.legs.filter((l) => Number(l.lots) > 0).map((l) => `${l.id}:${l.action === "SELL" ? "S" : "B"}${l.opt_type}<${l.premium_max}${l.sl_val ? ` ${fmtIcSl(l.sl_val, l.sl_mode)}` : ""}${Number(l.tp_val) ? ` TP${l.tp_val}${l.tp_mode === "pts" ? "p" : "%"}` : ""}${l.mtc_other_on_sl ? "·MTC" : ""}`).join(" ") : null },   // ── IC2_SHORT_TP_SKIP_EXP_20261015 ── TP shown
  // ── IC_V2 BEGIN ── carry + adjustment params as first-class compare rows
  { key: "ic_hold",          label: "IC hold",        get: (r) => r.config?.exit_mode === "NEXT_OPEN" ? `→ ${r.config.next_open_time || "09:16"} open` : (Array.isArray(r.config?.legs) && r.config.legs.some((l) => l.action && l.opt_type) ? "Daily EOD" : null) },
  { key: "ic_expiry_exit",   label: "IC expiry EOD",  get: (r) => r.config?.exit_mode === "NEXT_OPEN" ? (r.config.expiry_exit_time || "15:28") : null },
  { key: "ic_adj_delay",     label: "IC adj delay",   get: (r) => r.config?.adjust_on_sl ? `${r.config.adjust_delay_s ?? 60}s` : null },
  { key: "ic_adj_ce",        label: "IC adj CE (L1)", get: (r) => { const a = r.config?.adjust_on_sl ? r.config?.adjust?.L1 : null; return (a && a.enabled !== false && Number(a.lots) > 0) ? `<${a.premium_max} ${a.lots}L SL${a.sl_val}${a.sl_mode === "pts" ? "p" : "%"}${Number(a.tp_val) ? ` TP${a.tp_val}${a.tp_mode === "pts" ? "p" : "%"}` : ""}` : null; } },
  { key: "ic_adj_pe",        label: "IC adj PE (L2)", get: (r) => { const a = r.config?.adjust_on_sl ? r.config?.adjust?.L2 : null; return (a && a.enabled !== false && Number(a.lots) > 0) ? `<${a.premium_max} ${a.lots}L SL${a.sl_val}${a.sl_mode === "pts" ? "p" : "%"}${Number(a.tp_val) ? ` TP${a.tp_val}${a.tp_mode === "pts" ? "p" : "%"}` : ""}` : null; } },
  // ── ADJ_ONLY ── execution mode as its own row: full-condor vs adjust-only
  // runs with identical legs differ ONLY here; without this row the compare
  // matrix hides the one knob that changed.
  { key: "ic_expiry_contract", label: "IC expiry day", get: (r) => r.config?.expiry_day_contract === "next" ? "next week, carried" : (r.config?.exit_mode === "NEXT_OPEN" ? "this week, closed that day" : null) },   // ── IC2_EXPIRY_NEXT_20261103 ──
  { key: "ic_hedge_flat", label: "IC hedges when flat", get: (r) => r.config?.exit_mode === "NEXT_OPEN" ? (r.config?.hedge_close_when_flat ? "sold" : "held") : null },   // ── IC2_HEDGE_FLAT_20261117 ──
  { key: "ic_short_tp_exp",  label: "IC short TP expiry", get: (r) => r.config?.short_tp_skip_expiry ? "off on expiry day" : (Array.isArray(r.config?.legs) && r.config.legs.some((l) => l.action === "SELL" && Number(l.tp_val) > 0) ? "all days" : null) },   // ── IC2_SHORT_TP_SKIP_EXP_20261015 ──
  // ── IC4_ICEFIELD_20261211 ── Icefield rows
  { key: "ic_open_drop", label: "IC no adj if open down", get: (r) => r.config?.exit_mode === "NEXT_OPEN" ? (Number(r.config?.adjust_open_drop_pct) > 0 ? `> ${r.config.adjust_open_drop_pct}%` : "off") : null },
  { key: "ic_second", label: "IC second condor", get: (r) => r.config?.second_condor ? (r.config.second_condor.enabled ? `+${r.config.second_condor.delay_min ?? 30}m ≤ ${r.config.second_condor.cutoff || "14:00"}` : "off") : null },
  { key: "ic_rsi_hold", label: "IC RSI hold", get: (r) => r.config?.rsi_hold ? (r.config.rsi_hold.enabled ? `${r.config.rsi_hold.rsi_level ?? 70} · bs ${r.config.rsi_hold.backstop_pct ?? 55}% · ${r.config.rsi_hold.from_time || "09:30"}` : "off") : null },
  { key: "ic_exec",          label: "IC execution",   get: (r) => r.config?.adjust_only ? "ADJ-only" : (r.config?.adjust_on_sl ? "Full condor" : null) },
  // ── IC_V2 END ──
  // ── VET_V1 ── trend_len + range_len is unique to VET configs. A swing
  // system: the carry row matters more than any overlay row, so it leads.
  { key: "vet_signal",   label: "VET signal",     get: (r) => (r.config?.trend_len != null && r.config?.range_len != null) ? `EMA${r.config.ema_fast1}/${r.config.ema_fast2} · SMA${r.config.trend_len}±ATR×${r.config.range_len}` : null },
  { key: "vet_tf",       label: "VET timeframe",  get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && r.config?.timeframe_minutes) ? `${r.config.timeframe_minutes}m` : null },
  { key: "vet_carry",    label: "VET carry",      get: (r) => (r.config?.trend_len != null && r.config?.range_len != null) ? (r.config.eod_square ? `squared ${r.config.exit_time}` : "overnight") : null },
  { key: "vet_leg",      label: "VET leg",        get: (r) => (r.config?.trend_len != null && r.config?.range_len != null) ? (r.config.leg_action === "SELL" ? "SELL" : "BUY") : null },
  { key: "vet_hedge",    label: "VET hedge wing", get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && r.config?.leg_action === "SELL") ? (r.config.hedge_enabled ? `≤₹${r.config.hedge_max_premium}` : "naked") : null },
  { key: "vet_dir",      label: "VET direction",  get: (r) => (r.config?.trend_len != null && r.config?.range_len != null) ? (r.config.direction || "BOTH") : null },
  { key: "vet_strike",   label: "VET strike",     get: (r) => (r.config?.trend_len != null && r.config?.range_len != null) ? (r.config.strike_selection === "premium" ? `≤${r.config.premium_max}` : `ATM${Number(r.config.atm_offset) > 0 ? `+${r.config.atm_offset}` : (Number(r.config.atm_offset) < 0 ? r.config.atm_offset : "")}`) : null },
  { key: "vet_underlying", label: "VET underlying", get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && r.config?.underlying && r.config.underlying !== "NIFTY") ? r.config.underlying : null },
  { key: "vet_lots",     label: "VET lots",       get: (r) => (r.config?.trend_len != null && r.config?.range_len != null) ? r.config?.lots : null },
  { key: "vet_roll",     label: "VET rollover",   get: (r) => (r.config?.trend_len != null && r.config?.range_len != null) ? (r.config.rollover_enabled ? `@${r.config.roll_time}` : "OFF") : null },
  { key: "vet_dte",      label: "VET min DTE",    get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && Number(r.config?.min_entry_dte) > 0) ? r.config.min_entry_dte : null },
  { key: "vet_sltp",     label: "VET SL / TP %",  get: (r) => { const c = r.config || {}; if (c.trend_len == null || c.range_len == null) return null; const sl = Number(c.sl_pct) > 0 ? `SL${c.sl_pct}%` : null; const tp = Number(c.tp_pct) > 0 ? `TP${c.tp_pct}%` : null; return (sl || tp) ? [sl, tp].filter(Boolean).join(" / ") : "none"; } },
  { key: "vet_atm_pct",  label: "VET offset (% spot)", get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && Number(r.config?.atm_offset_pct || 0) !== 0) ? `${r.config.atm_offset_pct}%` : null },
  { key: "vet_prem_pct", label: "VET premium band %", get: (r) => { const c = r.config || {}; if (c.trend_len == null || c.range_len == null) return null; const lo = Number(c.premium_pct_min) > 0 ? `≥${c.premium_pct_min}%` : null; const hi = Number(c.premium_pct_max) > 0 ? `≤${c.premium_pct_max}%` : null; return (lo || hi) ? [lo, hi].filter(Boolean).join(" ") : null; } },
  { key: "vet_max_dte",  label: "VET max DTE", get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && Number(r.config?.max_entry_dte) > 0) ? r.config.max_entry_dte : null },
  { key: "vet_minvol",   label: "VET min volume", get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && Number(r.config?.min_entry_volume) > 0) ? r.config.min_entry_volume : null },
  { key: "vet_cap",      label: "VET trades/day", get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && Number(r.config?.max_trades_per_day) > 0) ? r.config.max_trades_per_day : null },
  { key: "vet_flipguard", label: "VET flip guard", get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && r.config?.flip_guard_enabled) ? `${r.config.flip_guard_start}–${r.config.flip_guard_end}` : null },   // ── VET_FLIP_GUARD_20261207 ──
  { key: "vet_daycap",   label: "VET daily MTM stop", get: (r) => (r.config?.trend_len != null && r.config?.range_len != null && Number(r.config?.max_daily_mtm_loss) > 0) ? `₹${Number(r.config.max_daily_mtm_loss).toLocaleString("en-IN")}` : null },
  // ── TSG_V1 ── mtm_target is unique to TSG configs; entry/exit/legs render
  // via the ic_* rows above (identical config keys by design).
  { key: "tsg_mtm",          label: "MTM target ₹", get: (r) => (r.config?.mtm_target != null && Number(r.config.mtm_target) > 0) ? r.config.mtm_target : null },
  { key: "tsg_mtm_sl",       label: "MTM SL ₹",     get: (r) => (r.config?.mtm_sl_per_lot != null && r.config.mtm_sl_per_lot !== "") ? (Number(r.config.mtm_sl_per_lot) > 0 ? `-${r.config.mtm_sl_per_lot}/lot` : null) : (Number(r.config?.mtm_sl) > 0 ? `-${r.config.mtm_sl}` : null) },   // ── TSG_MTM_SL / TSG_SL_PER_LOT_20261015 ──
  { key: "tsg_mtm_sl_basis", label: "SL basis",     get: (r) => r.config?.mtm_sl_basis || null },   // ── TSG_MTM_BASIS_20260821 ──
  { key: "tsg_iv_sl",        label: "IV SL %",      get: (r) => Number(r.config?.iv_sl_pct) > 0 ? r.config.iv_sl_pct : null },   // ── TSG_IV_SL ──
  { key: "tsg_iv_delta",     label: "IV SL Δpts",   get: (r) => Number(r.config?.iv_sl_delta_pts) > 0 ? `+${r.config.iv_sl_delta_pts}` : null },   // ── TSG_IV_SL_DELTA ──
  { key: "tsg_trail",        label: "Trail arm/gb", get: (r) => (Number(r.config?.mtm_trail_arm) > 0 && Number(r.config?.mtm_trail_giveback) > 0) ? `${r.config.mtm_trail_arm}/${r.config.mtm_trail_giveback}` : null },   // ── TSG_TRAIL ──
  { key: "tsg_iv12",         label: "IV keep hedge", get: (r) => r.config?.iv_keep_hedge ? "yes" : null },   // ── TSG_IV12 ──
  { key: "tsg2_bank",        label: "Bank ₹",       get: (r) => tsgBankText(r.config) ? `${tsgBankText(r.config).slice(1)} ${r.config.bank_mode === "RESTRIKE" ? "restrike" : "same"}` : null },   // ── TSG_V2_20261216 ── ── TSG2_BANK_PER_LOT_20261219 ── "3500/lot", or an older run's total
  { key: "tsg2_adj",         label: "Buy after stop", get: (r) => (Number(r.config?.adj_buy_ce_max) > 0 || Number(r.config?.adj_buy_pe_max) > 0) ? `CE≤${r.config.adj_buy_ce_max || 0} PE≤${r.config.adj_buy_pe_max || 0}${r.config.adj_after_iv_sl !== false ? " ·IV" : ""}${r.config.adj_after_mtm_sl ? " ·SL" : ""} trail ${r.config.adj_trail_arm_pct || 0}/${r.config.adj_trail_giveback_pct || 0}` : null },   // ── TSG_V2_20261216 ──
  { key: "tsg_iv13",         label: "Min entry IV", get: (r) => Number(r.config?.min_entry_iv) > 0 ? `${r.config.min_entry_iv}` : null },   // ── TSG_IV13 ──
  { key: "tsg_short_skew",   label: "Short skew",   get: (r) => (r.config?.short_skew_mult != null && Number(r.config.short_skew_mult) !== 1) ? r.config.short_skew_mult : null },
  // shared risk / session / size
  { key: "max_loss",         label: "Max Loss ₹",     get: (r) => r.config?.max_loss },
  { key: "max_profit",       label: "Max Profit ₹",   get: (r) => r.config?.max_profit },
  // ── V3_RISK_LIMITS ──
  { key: "daily_max_loss",     label: "Day Max Loss ₹",   get: (r) => r.config?.daily_max_loss },
  { key: "daily_max_profit",   label: "Day Max Profit ₹", get: (r) => r.config?.daily_max_profit },
  { key: "monthly_max_loss",   label: "Mon Max Loss ₹",   get: (r) => r.config?.monthly_max_loss },
  { key: "monthly_max_profit", label: "Mon Max Profit ₹", get: (r) => r.config?.monthly_max_profit },
  // ── V3_TRADE_COUNT_LIMITS ──
  { key: "max_trades_day",       label: "Max trades/day",      get: (r) => r.config?.max_trades_per_day },
  { key: "max_trades_side_day",  label: "Max trades/side/day", get: (r) => r.config?.max_trades_per_side_per_day },
  { key: "side",             label: "Side",           get: (r) => r.config?.trade_side_mode },
  { key: "sess_start",       label: "Sess start",     get: (r) => r.config?.session?.primary?.start },
  { key: "sess_end",         label: "Sess end",       get: (r) => r.config?.session?.primary?.end },
  { key: "lots",             label: "Lots",           get: (r) => r.config?.quantity?.lots },
  // ── VAP_V1 ── (vwap + v1 is unique to VAP_V1 configs)
  { key: "vap_mode", label: "VAP mode", get: (r) => (r.config?.vwap && r.config?.v1) ? (r.config.mode === "SELL" ? "SELL opposite + hedge" : "BUY signal side") : null },
  { key: "vap_signal", label: "VAP signal band", get: (r) => (r.config?.vwap && r.config?.v1) ? `<${r.config.signal_premium_max}${Number(r.config.min_premium) > 0 ? ` ≥${r.config.min_premium}` : ""} @${r.config.selection_time}` : null },
  { key: "vap_buffer", label: "VAP buffer", get: (r) => (r.config?.vwap && r.config?.v1 && Number(r.config.vwap_buffer_pct) > 0) ? `${r.config.vwap_buffer_pct}%` : null },
  { key: "vap_ema", label: "VAP EMA filter", get: (r) => (r.config?.vwap && r.config?.v1 && Number(r.config.ema_period) > 0) ? `EMA${r.config.ema_period} @${r.config.ema_basis_minutes || 1}m` : null },
  { key: "vap_vol", label: "VAP vol filter", get: (r) => (r.config?.vwap && r.config?.v1 && Number(r.config.vol_mult) > 0) ? `${r.config.vol_mult}× last ${r.config.vol_lookback || 12}` : null },
  { key: "vap_sides", label: "VAP sides", get: (r) => (r.config?.vwap && r.config?.v1) ? (r.config.allow_both_sides === false ? "One slot" : "CE+PE") : null },
  { key: "vap_arm", label: "VAP arm first", get: (r) => (r.config?.vwap && r.config?.v1 && r.config.require_arm_first) ? "ON" : null },
  { key: "vap_sl", label: "VAP SL", get: (r) => (r.config?.vwap && r.config?.v1) ? (r.config.sl_mode === "ATR" ? `ATR${r.config.atr_period}×${r.config.atr_mult}` : `${r.config.sl_pct}%`) : null },
  { key: "vap_slcap", label: "VAP SL cap", get: (r) => (r.config?.vwap && r.config?.v1 && Number(r.config.max_sl_pct) > 0) ? `${r.config.max_sl_pct}%` : null },
  { key: "vap_grace", label: "VAP SL grace", get: (r) => (r.config?.vwap && r.config?.v1 && Number(r.config.sl_grace_min) > 0) ? `${r.config.sl_grace_min}m${Number(r.config.sl_grace_disaster_pct) > 0 ? ` / dis ${r.config.sl_grace_disaster_pct}%` : ""}` : null },
  { key: "vap_tp", label: "VAP TP", get: (r) => (r.config?.vwap && r.config?.v1) ? (r.config.tp_mode === "RR" ? `RR ${r.config.rr}` : `${r.config.tp_pct}%`) : null },
  { key: "vap_main", label: "VAP traded leg", get: (r) => { const c = (r.config?.vwap && r.config?.v1) ? r.config.v1.main : null; if (!c) return null; return r.config.mode === "SELL" ? `<${c.premium_max} ${c.lots}L` : `${c.lots}L (signal contract)`; } },
  { key: "vap_hedge", label: "VAP hedge", get: (r) => { const c = (r.config?.vwap && r.config?.v1 && r.config?.mode === "SELL") ? r.config.v1.hedge : null; return c ? `<${c.premium_max} ${c.lots}L${r.config.wing_mode && r.config.wing_mode !== "synthetic" ? ` (${r.config.wing_mode})` : ""}` : null; } },
  { key: "vap_cap", label: "VAP cap/leg", get: (r) => (r.config?.vwap && r.config?.v1 && Number(r.config.v1.max_trades_per_day)) ? r.config.v1.max_trades_per_day : null },
  { key: "vap_sess", label: "VAP entries", get: (r) => (r.config?.vwap && r.config?.v1 && r.config?.session_start) ? `${r.config.session_start}–${r.config.session_end}` : null },
  // ── TMA_V2 ── (ema4 + s1 is unique to TMA_V2 configs)
  { key: "tma2_mode",  label: "TMA2 mode",  get: (r) => (r.config?.ema4 && r.config?.s1) ? (r.config.mode === "SELL" ? "SELL (spread)" : "BUY") : null },
  { key: "tma2_xover", label: "TMA2 xover exit", get: (r) => (r.config?.ema4 && r.config?.s1) ? (r.config.xover_exit_enabled === false ? "OFF" : `ON (13/${Number(r.config.xover_exit_ref) || 89})`) : null },   // ── XOVER_TOGGLE / 2026-CHOP ──
  { key: "tma2_ext_min", label: "TMA2 min ext %", get: (r) => (r.config?.ema4 && r.config?.s1 && Number(r.config.min_extension_pct) > 0) ? `${r.config.min_extension_pct}%` : null },   // ── EXT_BAND ──
  { key: "tma2_ext",   label: "TMA2 max ext %", get: (r) => (r.config?.ema4 && r.config?.s1 && Number(r.config.max_extension_pct) > 0) ? `${r.config.max_extension_pct}%` : null },   // ── 2026-CHOP ──
  { key: "tma2_rules", label: "TMA2 trend rules", get: (r) => (r.config?.ema4 && r.config?.s1 && r.config.trend_rules?.enabled) ? `W ${Number(r.config.trend_rules.weak_open_pct) || 0}% · XH ${Number(r.config.trend_rules.xover_hold_pct) || 0}% · E ${Number(r.config.trend_rules.expiry_strike_step) || 0}` : null },   // ── TMA2_TREND_RULES_20261211 ──
  { key: "tma2_gap", label: "TMA2 expiry-day gap", get: (r) => (r.config?.ema4 && r.config?.s1 && r.config.expiry_gap?.enabled) ? `${Number(r.config.expiry_gap.gap_pct) || 0}%` : null },   // ── TMA2_EXPIRY_GAP_20261227 ──
  { key: "tma2_slope", label: "TMA2 144 slope", get: (r) => (r.config?.ema4 && r.config?.s1 && r.config.ema144_slope_gate) ? "ON" : null },   // ── 2026-CHOP ──
  { key: "tma2_brake", label: "TMA2 SL brake", get: (r) => (r.config?.ema4 && r.config?.s1 && Number(r.config.sl_streak_count) > 0) ? `${r.config.sl_streak_count}SL/${r.config.sl_streak_cooldown_days || 5}d` : null },   // ── SL_STREAK_COOLDOWN ──
  { key: "tma2_maxloss", label: "TMA2 cap/trade", get: (r) => (r.config?.ema4 && r.config?.s1 && Number(r.config.max_loss_per_trade) > 0) ? `₹${r.config.max_loss_per_trade}` : null },   // ── MAX_LOSS_PER_TRADE ──
  { key: "tma2_hold",  label: "TMA2 hold",  get: (r) => (r.config?.ema4 && r.config?.s1) ? (r.config.trade_mode === "POSITIONAL" ? "Positional" : "Intraday") : null },   // ── POSITIONAL ──
  { key: "tma2_main",  label: "TMA2 main leg", get: (r) => { const c = r.config?.ema4 ? r.config?.s1?.main : null; if (!c) return null; const f = (v, x) => { const m = x === "PTS" ? "p" : x === "ABS" ? "@" : "%"; return m === "@" ? `@${v}` : `${v}${m}`; }; return `<${c.premium_max} ${c.lots}L SL${f(c.sl_pct, c.sl_unit)} TP${f(c.tp_pct, c.tp_unit)}`; } },   // ── SLTP_UNITS ──
  { key: "tma2_hedge", label: "TMA2 hedge", get: (r) => { const c = (r.config?.ema4 && r.config?.mode === "SELL") ? r.config?.s1?.hedge : null; return c ? `<${c.premium_max} ${c.lots}L${r.config.wing_mode && r.config.wing_mode !== "synthetic" ? ` (${r.config.wing_mode})` : ""}` : null; } },
  { key: "tma2_sess",  label: "TMA2 session", get: (r) => (r.config?.ema4 && r.config?.s1 && r.config?.session_start) ? `${r.config.session_start}–${r.config.session_end}` : null },
  // ── TMA_V1 ── (ema + c1/c2 is unique to TMA configs)
  { key: "tma_hold",  label: "TMA hold",   get: (r) => (r.config?.ema && r.config?.c1) ? (r.config.trade_mode === "POSITIONAL" ? "Positional" : "Intraday") : null },   // ── POSITIONAL ──
  { key: "tma_mtm",   label: "TMA EOD cut", get: (r) => (r.config?.ema && r.config?.c1 && r.config.trade_mode === "POSITIONAL") ? (r.config.cut_neg_mtm_eod ? "Cut losers" : "Carry all") : null },   // ── NEG_MTM_EOD_CUT ──
  { key: "tma_sell",  label: "TMA sell leg", get: (r) => { const c = r.config?.ema ? r.config?.c1?.sell : null; if (!c) return null; const lg = c.sl_tp_unit === "PTS" ? "p" : "%"; const f = (v, x) => { const m = !x ? lg : x === "PTS" ? "p" : x === "ABS" ? "@" : "%"; return m === "@" ? `@${v}` : `${v}${m}`; }; return `<${c.premium_max} ${c.lots}L SL${f(c.sl_pct, c.sl_unit)} TP${f(c.tp_pct, c.tp_unit)}`; } },   // ── SPREAD_V2 / SLTP_UNITS ──
  { key: "tma_buy",   label: "TMA hedge",   get: (r) => { const c = r.config?.ema ? r.config?.c1?.buy : null; return c ? `<${c.premium_max} ${c.lots}L${r.config.wing_mode && r.config.wing_mode !== "synthetic" ? ` (${r.config.wing_mode})` : ""}` : null; } },
  { key: "tma_c2_diff", label: "C2 diff ≥",  get: (r) => (r.config?.ema && r.config?.c1 && r.config?.c2 && Number(r.config.c2.min_diff)) ? `${r.config.c2.min_diff} pts` : null },   // ── C2_DIFF_FILTER ── own row so diff sweeps compare at a glance
  { key: "tma_sess",  label: "TMA session", get: (r) => (r.config?.ema && r.config?.c1 && r.config?.c2 && r.config?.session_start) ? `${r.config.session_start}–${r.config.session_end}` : null },
  // PST
  { key: "pst_prem",  label: "Premium <",  get: (r) => r.config?.signal_tf ? r.config?.premium_max : null },
  { key: "pst_legs",  label: "PST legs",   get: (r) => r.config?.signal_tf && Array.isArray(r.config?.legs) ? r.config.legs.filter((l) => Number(l.lots) > 0).map((l) => `${l.id}:${l.lots}L SL${l.sl_pct}% TG${l.spot_tg_points}p`).join(" ") : null },
  { key: "pst_side",  label: "Side",       get: (r) => r.config?.signal_tf ? r.config?.side_mode : null },
  { key: "pst_levels",  label: "Levels",     get: (r) => r.config?.signal_tf && Array.isArray(r.config?.allowed_levels) && r.config.allowed_levels.length ? r.config.allowed_levels.join("+") : null },   // ── PST_SELL_ENTRY_FILTERS_20260828 ──
  { key: "pst_expskip", label: "Expiry day", get: (r) => (r.config?.signal_tf && r.config?.skip_expiry_day ? "SKIP" : null) },   // ── PST_SELL_ENTRY_FILTERS_20260828 ──
  { key: "pst_confirm", label: "Confirm",    get: (r) => (r.config?.signal_tf && Number(r.config?.confirm_minutes) > 0 ? `${r.config.confirm_minutes}m` : null) },   // ── PST_SELL_CONFIRM_20260828 ──
];
/* ── PARAMS_FULL END ── */

/* ============================================================================
   KPI model — the exhaustive list. Each KPI knows how to read its value from a
   computeMetrics() result (m) and the run summary (s), how to format it, and
   which direction is "good" (for delta coloring in compare view).
   dir:  +1 → higher is better, -1 → lower is better, 0 → neutral
   ========================================================================== */
// Derived period stats from computeMetrics' daily/weekly/monthly/yearly
// aggregates. Each aggregate row is {key,label,pnl,trades,wins}; a "win
// period" is pnl>0, a "loss period" is pnl<0.
function periodStats(m) {
  const count = (arr, pred) => (arr || []).reduce((n, r) => n + (pred(r) ? 1 : 0), 0);
  return {
    winDays:    count(m?.daily,   (r) => r.pnl > 0),
    lossDays:   count(m?.daily,   (r) => r.pnl < 0),
    winWeeks:   count(m?.weekly,  (r) => r.pnl > 0),
    lossWeeks:  count(m?.weekly,  (r) => r.pnl < 0),
    winMonths:  count(m?.monthly, (r) => r.pnl > 0),
    lossMonths: count(m?.monthly, (r) => r.pnl < 0),
    // ── YEARLY ── (m.yearly exists once Backtest.jsx ships the yearly aggregate)
    winYears:   count(m?.yearly,  (r) => r.pnl > 0),
    lossYears:  count(m?.yearly,  (r) => r.pnl < 0),
  };
}

// Exit-reason COUNT for a given reason from computeMetrics' exitReasons.
function exitCount(m, reason) {
  const er = (m?.exitReasons || []).find((x) => x.reason === reason);
  return er ? er.trades : 0;
}

// The exit reasons we surface as toggleable count rows (union of the common
// ones across strategies). Unknown reasons still appear in the Exit-reason
// matrix section below; these are just the quick-add count columns.
// ── V3_RISK_LIMITS ── period-guard reasons added to the quick-add columns
const EXIT_REASON_KEYS = ["TP", "SL", "SL_AFTER_TP", "EOD", "SPOT_TG", "SPOT_SL", "EMA_EXIT", "SIG_TP", "SIG_SL", "MAX_LOSS", "MAX_PROFIT",
  "DAILY_MAX_LOSS", "DAILY_MAX_PROFIT", "MONTHLY_MAX_LOSS", "MONTHLY_MAX_PROFIT",
  // ── IC_V1 / IC_V2 ── condor exits: MTC scratch, carry close, range end
  "MTC_COST", "EOD_MTC", "NEXT_OPEN", "NEXT_OPEN_MTC", "EOR",
  "HEDGE_FLAT",   // ── IC2_HEDGE_FLAT_20261117 ── IC_V2 wings sold once no short was open
  // ── TSG_V1 ── combined-MTM basket exits + per-leg IV SL + trailing lock
  "MTM_TARGET", "MTM_SL", "MTM_TRAIL", "IV_SL", "IV_SL_HEDGE",
  // ── BRK_V1_UI_20260830 ── BRK_V1 raised-stop exit
  "TRAIL",
  // ── BRK_V1_TIMESTOP_20260831 ── BRK_V1 time-stop exit
  "TIME"];

// ── MARGIN_COLUMNS ── capital spec per run. Three kinds:
//   api   → structure priced by Zerodha's basket API (shorts & spreads);
//           sig keys the per-day cache so identical configs share one quote
//   local → BUY-only strategies: capital = premium cap × qty (no API —
//           buying blocks the premium, not SPAN)
//   null  → unknown config shape: show — rather than a wrong number
// ── WICK_PST_V1_REMOVAL ── WICK_V1 / PST_V1 retained here on purpose: this
// set drives the capital calc for ARCHIVED runs, which still exist in
// backtest.db. Dropping them would make old runs price as unknown-shape.
const BUY_ONLY = new Set(["SCALP_V3", "SCALP_V5", "HA_V1",
  "WICK_V1", "PST_V1", "PST_HEDGE", "BB_V1", "BB_V2"]);
const SHORT_ONE_LEG = new Set(["SCALP_V1", "SCALP_V2", "PST_SELL"]);
function capitalSpecBaseOf(run) {   // ── LOT_COMP_20260924 ── base-lots spec; capitalSpecOf(run, which) wraps it
  const c = run?.config || {};
  const lot = String(run?.strategy_id || "").startsWith("BB") ? 30 : 65;
  const cap = c.option_premium?.max ?? c.premium_max;
  const lots = c.quantity?.lots
    ?? (Array.isArray(c.legs) ? c.legs.reduce((a, l) => a + (Number(l.lots) || 0), 0) : null)
    ?? c.lots;
  // TMA v2 spread
  if (c.ema && c.c1?.sell) {
    const sl = c.c1.sell, bl = c.c1.buy || {};
    const legs = [
      { side: "PE", action: "SELL", premium_max: sl.premium_max, lots: sl.lots },
      { side: "PE", action: "BUY", premium_max: bl.premium_max, lots: bl.lots }];
    return { kind: "api", legs, sig: JSON.stringify(legs) };
  }
  // IC-style explicit legs (action + opt_type per leg)
  if (Array.isArray(c.legs) && c.legs.some((l) => l.action && l.opt_type)) {
    const legs = c.legs.filter((l) => Number(l.lots) > 0)
      .map((l) => ({ side: l.opt_type, action: l.action, premium_max: l.premium_max, lots: l.lots }));
    if (!legs.length) return null;
    // ── IC_V2 ── adjustment legs are bought only AFTER a short stops out,
    // so they never appear in cfg.legs — but on a double-SL day BOTH are
    // open and carried overnight. Quoting the entry basket alone understates
    // the peak requirement by two near-ATM longs. Include them in the priced
    // basket, and keep them in the cache signature so an adjust-enabled run
    // never shares a quote with the same condor without adjustments.
    const adjLegs = [];
    if (c.adjust_on_sl && c.adjust) {
      for (const [lid, a] of Object.entries(c.adjust)) {
        if (!a || a.enabled === false || !(Number(a.lots) > 0)) continue;
        const src = c.legs.find((l) => l.id === lid);
        adjLegs.push({ side: src?.opt_type || (lid === "L2" ? "PE" : "CE"),
          action: "BUY", premium_max: a.premium_max, lots: a.lots });
      }
    }
    // ── ADJ_ONLY ── core legs are signal-tracked but never booked, so the
    // capital basket is the adjustment BUYs alone (long premium, no SPAN).
    // Quoting the full condor would overstate an adjust-only run's capital
    // ~10× and corrupt Return-on-capital in exactly the comparison this
    // toggle exists for. adjust_only stays in the sig via the leg list
    // itself differing, so it never shares a cache entry with a full run.
    const all = c.adjust_only ? adjLegs : [...legs, ...adjLegs];
    if (!all.length) return null;
    return { kind: "api", legs: all, sig: JSON.stringify(all) };
  }
  // ── VET_V1 ── BUY-only, so capital is premium outlay — local math, no
  // margin API. With ATM selection there is no premium cap to size from
  // (the strike is chosen by moneyness, and its premium varies run to
  // run), so the column stays BLANK rather than inventing a number: an
  // invented denominator would silently corrupt return-on-capital for
  // every VET row in the comparison.
  if (run?.strategy_id === "VET_V1" || (c.trend_len != null && c.range_len != null)) {
    const vLot = Number(c.lot_size) > 0 ? Number(c.lot_size) : lot;
    if (!Number(c.lots) || !Number(c.premium_max)) return null;
    return { kind: "local", amount: Number(c.premium_max) * Number(c.lots) * vLot };
  }
  // ── VAP_COMPARE_FIX ── VAP nests its cap at v1.main.premium_max, which
  // the generic `option_premium.max ?? premium_max` lookup above never
  // reaches — without this arm the margin and return-on-capital columns
  // stay blank for every VAP run. SELL is a two-leg spread (short the
  // opposite side + same-side wing); BUY is premium outlay, local math.
  if (run?.strategy_id === "VAP_V1" || (c.vwap && c.v1)) {
    const mn = c.v1?.main || {}, hd = c.v1?.hedge || {};
    const mLots = Number(mn.lots) || 0;
    if (!mLots) return null;
    if (c.mode === "SELL") {
      if (!Number(mn.premium_max)) return null;
      const legs = [{ side: "PE", action: "SELL", premium_max: Number(mn.premium_max), lots: mLots }];
      if (Number(hd.premium_max) > 0)
        legs.push({ side: "PE", action: "BUY", premium_max: Number(hd.premium_max), lots: Number(hd.lots) || mLots });
      return { kind: "api", legs, sig: JSON.stringify(legs) };
    }
    // BUY mode buys the SIGNAL contract, so its cap is signal_premium_max.
    const bCap = Number(c.signal_premium_max) || 0;
    if (!bCap) return null;
    return { kind: "local", amount: bCap * mLots * lot };
  }
  // single-leg shorts (SCALP_V1/V2 grouped lots, PST_SELL summed legs)
  if (SHORT_ONE_LEG.has(run?.strategy_id) && cap && lots) {
    const legs = [{ side: "PE", action: "SELL", premium_max: cap, lots }];
    return { kind: "api", legs, sig: JSON.stringify(legs) };
  }
  // buy-only: local math, no API
  if (BUY_ONLY.has(run?.strategy_id) && cap && lots) {
    return { kind: "local", amount: Number(cap) * Number(lots) * lot };
  }
  return null;
}
// ── LOT_COMP_20260924 ── a compounded run needs TWO capital figures: the
// base-lots basket (what the run started with) and the peak-lots basket at
// its final tier (what you must hold by the end). Every leg scales by the
// same ratio the runner applied; the peak sig differs from the base sig, so
// the two quotes never share a cache entry. Un-compounded runs: peak ≡ base.
function capitalSpecOf(run, which = "base") {
  const spec = capitalSpecBaseOf(run);
  if (!spec || which !== "peak") return spec;
  const lc = lotCompOf(run?.config, run?.date_from, run?.date_to, run?.summary);   // ── LOT_COMP_EQ_20260924 ── actual peak when persisted
  if (!lc || !(lc.mult > 1)) return spec;
  if (spec.kind === "local") {
    const lots = lc.base > 0 ? lc.base : 1;
    return { ...spec, amount: spec.amount * (scaleLots(lots, lc.mult) / lots) };
  }
  const legs = spec.legs.map((l) => ({ ...l, lots: scaleLots(l.lots, lc.mult) }));
  return { kind: "api", legs, sig: JSON.stringify(legs) };
}
function marginSigOf(run) {   // api-kind sig (cache key); null otherwise
  const spec = capitalSpecOf(run);
  return spec?.kind === "api" ? spec.sig : null;
}
function marginSigsOf(run) {   // ── LOT_COMP_20260924 ── base + peak sigs (deduped)
  const a = capitalSpecOf(run, "base"), b = capitalSpecOf(run, "peak");
  return [...new Set([a, b].filter((s) => s?.kind === "api").map((s) => s.sig))];
}

// ── HEADER_FILTERS ── tiny expression parser for per-column threshold
// filters: ">30", "<=4,00,000", "=37", "30" (→ >=), with L / Cr suffixes
// ("30L" = 30,00,000). Returns null (no filter) or a predicate over the raw
// column value; unparseable text filters nothing rather than everything.
function parseColFilter(txt) {
  const t = String(txt || "").trim();
  if (!t) return null;
  const m = t.match(/^(>=|<=|>|<|=)?\s*([\d.,]+)\s*(l|cr)?$/i);
  if (!m) return null;
  let v = Number(m[2].replace(/,/g, ""));
  if (!Number.isFinite(v)) return null;
  const suf = (m[3] || "").toLowerCase();
  if (suf === "l") v *= 100000;
  if (suf === "cr") v *= 10000000;
  const op = m[1] || ">=";
  return (x) => {
    if (x == null) return false;
    if (op === ">") return x > v;
    if (op === "<") return x < v;
    if (op === ">=") return x >= v;
    if (op === "<=") return x <= v;
    return x === v;
  };
}

function makeKpiDefs(fmtInr, marginOf = () => null) {
  const money = (v) => fmtMoney(v, { sign: false });   // ── UI_ONE_LOOK_20261225 ── one way to write money
  const num2 = (v) => (v == null ? "—" : v === Infinity ? "∞" : Number(v).toFixed(2));
  const pct = (v) => (v == null ? "—" : `${Number(v).toFixed(1)}%`);
  const int = (v) => (v == null ? "—" : String(v));
  const dur = (s) => {
    if (!s) return "—";
    s = Math.round(s);
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60), rs = s % 60;
    if (m < 60) return rs ? `${m}m ${rs}s` : `${m}m`;
    const h = Math.floor(m / 60), rm = m % 60;
    return `${h}h ${rm}m`;
  };
  // `def` flag = shown by default; others are off until the user adds them.
  const base = [
    { key: "net",         group: "Headline", label: "Net P&L",        dir: +1, def: true,  fmt: money, get: (m, s) => s?.net_pnl ?? m?.totalPnL },
    { key: "gross",       group: "Headline", label: "Gross P&L",      dir: +1, def: true,  fmt: money, get: (m, s) => s?.gross_pnl },
    { key: "charges",     group: "Headline", label: "Charges",        dir: -1, def: true,  fmt: money, get: (m, s) => s?.total_charges == null ? null : -Math.abs(s.total_charges) },
    { key: "trades",      group: "Headline", label: "Trades",         dir: 0,  def: true,  fmt: int,   get: (m, s) => s?.total_trades ?? m?.totalTrades },
    { key: "winRate",     group: "Headline", label: "Win rate",       dir: +1, def: true,  fmt: pct,   get: (m, s) => s?.win_rate ?? m?.winRate },
    { key: "maxDD",       group: "Risk",     label: "Max drawdown",   dir: -1, def: true,  fmt: money, get: (m, s) => (s?.max_drawdown != null ? -Math.abs(s.max_drawdown) : (m ? -Math.abs(m.maxDrawdown) : null)) },
    { key: "returnToDD",  group: "Risk",     label: "Return ÷ Max DD",dir: +1, def: true,  fmt: num2,  get: (m) => m?.returnToDD },
    // ── MARGIN_COLUMNS ── live basket-margin per config signature (today's
    // proxy; fetched via the ₹ Margins button; identical configs share one quote)
    { key: "marginReq",   group: "Capital",  label: "Capital/Margin", dir: -1, def: true,  fmt: money, get: (m, s, r) => marginOf(r)?.amount ?? null },
    { key: "rom",         group: "Capital",  label: "Return on capital", dir: +1, def: true, fmt: pct,  get: (m, s, r) => { const q = marginOf(r); const net = s?.net_pnl ?? m?.totalPnL; return (q?.amount > 0 && net != null) ? (100 * net / q.amount) : null; } },
    // ── LOT_COMP_20260924 ── compounded runs: the basket at the FINAL tier
    // (what must be held by the end) and the return against it. Blank (—)
    // for un-compounded runs, where the base rows already say it all.
    { key: "marginPeak",  group: "Capital",  label: "Capital (peak lots)", dir: -1, def: true, fmt: money, get: (m, s, r) => (lotCompOf(r?.config, r?.date_from, r?.date_to, r?.summary)?.mult > 1 ? (marginOf(r, "peak")?.amount ?? null) : null) },
    { key: "romPeak",     group: "Capital",  label: "Return on peak capital", dir: +1, def: true, fmt: pct, get: (m, s, r) => { if (!(lotCompOf(r?.config, r?.date_from, r?.date_to, r?.summary)?.mult > 1)) return null; const q = marginOf(r, "peak"); const net = s?.net_pnl ?? m?.totalPnL; return (q?.amount > 0 && net != null) ? (100 * net / q.amount) : null; } },
    // ── LOT_COMP_EQ_20260924 ── per BASE lot: a compounded run on its flat twin's
    // scale (each trade's net ÷ its own size ratio). Equal to the headline
    // figures when the run never changed size.
    // ── LOT_COMP_TAX_20260924 ── from the persist_run stamp (blank for runs without tax)
    { key: "taxPaid",     group: "Capital", label: "Tax withdrawn (FY)", dir: -1, def: true, fmt: money, get: (m, s) => (s?.lot_comp_tax_paid != null ? -Math.abs(Number(s.lot_comp_tax_paid) + Number(s.lot_comp_tax_accrued || 0)) : null) },
    { key: "netAfterTax", group: "Capital", label: "Net after tax", dir: +1, def: true, fmt: money, get: (m, s) => (s?.lot_comp_tax_paid != null && s?.net_pnl != null ? Number(s.net_pnl) - Number(s.lot_comp_tax_paid) - Number(s.lot_comp_tax_accrued || 0) : null) },
    { key: "netPerBaseLot", group: "Capital", label: "Net / base lots", dir: +1, def: true, fmt: money, get: (m) => m?.perBaseLot?.net ?? null },
    { key: "ddPerBaseLot",  group: "Capital", label: "Max DD / base lots", dir: -1, def: true, fmt: money, get: (m) => (m?.perBaseLot?.maxDD != null ? -Math.abs(m.perBaseLot.maxDD) : null) },
    { key: "rddPerBaseLot", group: "Capital", label: "Return ÷ DD / base lots", dir: +1, def: true, fmt: num2, get: (m) => m?.perBaseLot?.returnToDD ?? null },
    { key: "profitFactor",group: "Edge",     label: "Profit factor",  dir: +1, def: true,  fmt: num2,  get: (m) => m?.profitFactor },
    { key: "expectancy",  group: "Edge",     label: "Expectancy/trade",dir: +1, def: true,  fmt: money, get: (m) => m?.expectancy },
    { key: "winLoss",     group: "Edge",     label: "Win/Loss size",  dir: +1, def: false, fmt: num2,  get: (m) => m?.winLossRatio },
    { key: "avgWin",      group: "Edge",     label: "Avg win",        dir: +1, def: false, fmt: money, get: (m) => m?.avgWinX },
    { key: "avgLoss",     group: "Edge",     label: "Avg loss",       dir: +1, def: false, fmt: money, get: (m) => m?.avgLossX },
    { key: "wins",        group: "Counts",   label: "Wins",           dir: +1, def: true,  fmt: int,   get: (m, s) => s?.wins ?? m?.wins },
    { key: "losses",      group: "Counts",   label: "Losses",         dir: -1, def: true,  fmt: int,   get: (m, s) => s?.losses ?? m?.losses },
    { key: "bestWinStk",  group: "Streaks",  label: "Win streak (max)", dir: +1, def: true,  fmt: int,  get: (m) => m?.bestWinStreak },
    { key: "bestLossStk", group: "Streaks",  label: "Loss streak (max)",dir: -1, def: true,  fmt: int,  get: (m) => m?.bestLossStreak },
    { key: "largestWin",  group: "Tails",    label: "Largest win",    dir: +1, def: true,  fmt: money, get: (m) => m?.largestWin },
    { key: "largestLoss", group: "Tails",    label: "Largest loss",   dir: +1, def: true,  fmt: money, get: (m) => m?.largestLoss },
    // ── Period win/loss counts (derived) ──
    { key: "winDays",     group: "Periods",  label: "Profitable days",dir: +1, def: false, fmt: int,   get: (m) => (m ? periodStats(m).winDays : null) },
    { key: "lossDays",    group: "Periods",  label: "Loss days",      dir: -1, def: false, fmt: int,   get: (m) => (m ? periodStats(m).lossDays : null) },
    { key: "winWeeks",    group: "Periods",  label: "Win weeks",      dir: +1, def: false, fmt: int,   get: (m) => (m ? periodStats(m).winWeeks : null) },
    { key: "lossWeeks",   group: "Periods",  label: "Loss weeks",     dir: -1, def: false, fmt: int,   get: (m) => (m ? periodStats(m).lossWeeks : null) },
    { key: "winMonths",   group: "Periods",  label: "Win months",     dir: +1, def: false, fmt: int,   get: (m) => (m ? periodStats(m).winMonths : null) },
    { key: "lossMonths",  group: "Periods",  label: "Loss months",    dir: -1, def: false, fmt: int,   get: (m) => (m ? periodStats(m).lossMonths : null) },
    // ── YEARLY ──
    { key: "winYears",    group: "Periods",  label: "Win years",      dir: +1, def: false, fmt: int,   get: (m) => (m ? periodStats(m).winYears : null) },
    { key: "lossYears",   group: "Periods",  label: "Loss years",     dir: -1, def: false, fmt: int,   get: (m) => (m ? periodStats(m).lossYears : null) },
    { key: "avgHold",     group: "Holding",  label: "Avg hold",       dir: 0,  def: false, fmt: dur,   get: (m) => m?.avgHold },
    { key: "medHold",     group: "Holding",  label: "Median hold",    dir: 0,  def: false, fmt: dur,   get: (m) => m?.medHold },
    { key: "avgHoldWin",  group: "Holding",  label: "Avg hold (wins)",dir: 0,  def: false, fmt: dur,   get: (m) => m?.avgHoldWin },
    { key: "avgHoldLoss", group: "Holding",  label: "Avg hold (losses)",dir: 0,def: false, fmt: dur,   get: (m) => m?.avgHoldLoss },
    { key: "ambiguous",   group: "Quality",  label: "Ambiguous fills",dir: -1, def: false, fmt: int,   get: (m, s) => s?.ambiguous_fills },
  ];
  // ── Exit-reason COUNT rows (one per reason, derived) ──
  const exitDefs = EXIT_REASON_KEYS.map((reason) => ({
    key: `exit_${reason}`,
    group: "Exit counts",
    label: `${reason} count`,
    dir: 0,
    def: false,
    fmt: int,
    get: (m) => (m ? exitCount(m, reason) : null),
  }));
  return [...base, ...exitDefs];
}

const STRAT_LABEL = { SCALP_V1: "V1", BB_V3: "BB3" /* ── BB3_BACKTEST_20261226 ── */, SNX_V1: "SNX" /* ── SNX_V1_20261228 ── */, SCALP_V3: "V3", SCALP_V5: "V5", HA_V1: "HA", HA_SELL: "HAS", WICK_V1: "WICK", IC_V1: "IC", IC_V2: "IC2", IC_V4: "IC4", IC_V3: "IC3" /* ── IC3_BACKTEST_20261205 ── */, PST_V1: "PST", PST_SELL: "PSTS", PST_HEDGE: "PSTH", TMA_V1: "TMA", TMA_V2: "TMA2", TSG_V1: "TSG", TSG_V2: "TSG2" /* ── TSG_V2_20261216 ── */, VAP_V1: "VAP", VET_V1: "VET", BRK_V1: "BRK", ORV_V1: "ORV", ORB_V1: "ORB", STFC_V1: "STFC", EMC_V1: "EMC", FIB_V1: "FIB" /* ── FIB_V1_20261224 ── */ };   /* ── COMPARE_EMC_CHIP_20261012 ── */   // ── BRK_V1_UI_20260830 ── ── ORB_PCT_20260903 ──
const STATUS_COLOR = (c, status) =>
  status === "done" ? c.profit : status === "error" ? c.loss : status === "cancelled" ? c.warning : c.text.muted;

/* Sort comparator for the runs table. */
// ── PARAMS_FULL ── Compact, distinguishing parameter summary for a run (used
// in the runs-table Key params column, equity legend, compare headers, CSV).
// Built FROM PARAM_DEFS so it can never drift out of sync with the matrix —
// every param the matrix knows about appears here when set. From/To are
// skipped (they have their own Period column).
const SUMMARY_SKIP = new Set(["date_from", "date_to"]);
const SUMMARY_SHORT = {
  premium_min: "prem≥", premium_max: "prem≤", timeframe: "tf", top_wick_min: "wick≥",
  dual_side: "", rr: "RR", min_sl: "minSL", max_sl: "maxSL", risk_max_sl: "rMaxSL",
  hedge_sl: "hSL", sl_points: "SL", tp_points: "TP", fixed_target: "tgt",
  entry_conds: "", max_trades_side: "cap", tp_hold: "hold", max_loss: "ML",
  max_profit: "MP", side: "", sess_start: "", sess_end: "", lots: "",
  // ── V3_RISK_LIMITS ──
  daily_max_loss: "dML", daily_max_profit: "dMP",
  monthly_max_loss: "mML", monthly_max_profit: "mMP",
  // ── V3_TRADE_COUNT_LIMITS ──
  max_trades_day: "capD", max_trades_side_day: "capS",
};
// ── COMPARE_NET_AFTER_TAX_20260924 ── null when the run carried no tax stamp
function netAfterTaxOf(s) {
  if (!s || s.lot_comp_tax_paid == null || s.net_pnl == null) return null;
  return Number(s.net_pnl) - (Number(s.lot_comp_tax_paid) || 0) - (Number(s.lot_comp_tax_accrued) || 0);
}

// ── LOT_COMP_20260924 ── compounding tag leads the summary for every strategy
function paramSummary(run) {
  const base = paramSummaryBase(run);
  const chip = lotCompChip(run?.config, run?.date_from, run?.date_to);
  return chip ? `Compound ${chip} · ${base}` : base;
}
// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 27) the strategies that write their settings in one line themselves; null = the parameter list below
function ownLine(cfg) {
  // ── CBO_PARAMS_EXPORT_20260830 ── CBO configs use their own field names;
  // walking the generic PARAM_DEFS against them interpolated other
  // strategies' keys ("below ≥0", "9/undefinedb ≥undefined") and every run
  // rendered alike. Detection key: both_side_policy + breakout_buffer_pts
  // (unique to CBO shapes on this page).
  // ── ORB_V1_UI_20260903 ── MUST run before the CBO check: ORB configs also
  // carry both_side_policy + breakout_buffer_pts. Key: orb_minutes +
  // both_side_policy (ORV lacks the policy, CBO lacks orb_minutes).
  if (isFibConfig(cfg)) return fibParamSummary(cfg);   // ── FIB_V1_20261224 ──
  if (isBb3Config(cfg)) return bb3ParamSummary(cfg);   // ── BB3_BACKTEST_20261226 ──
  if (isSnxConfig(cfg)) return snxParamSummary(cfg);   // ── SNX_V1_20261228 ──
  if (isEmberConfig(cfg)) return emberParamSummary(cfg);   // ── EMBER_F_20270101 ── a run of the older rules has its line below
  if (cfg.sel_prem_min != null && cfg.ema_slow != null) {   // ── EMC_V1_20261011 ── key: sel_prem_min + ema_slow
    return emcParamSummary(cfg);
  }
  if (cfg.st_len != null && cfg.st_mult != null) {   // ── STFC_OPT_20260913 ── key: st_len + st_mult
    return stfcParamSummary(cfg);
  }
  if (cfg.orb_minutes != null && cfg.both_side_policy != null) {
    return orbParamSummary(cfg);
  }
  // ── BRK_V1_UI_20260830 ── BRK configs use their own field names.
  if (cfg.select_below != null && cfg.break_above != null) {
    return brkParamSummary(cfg);
  }
  // ── ORV_V1_UI_20260903 ── same shared formatter in both consumers.
  if (cfg.orb_minutes != null && cfg.atr_pct != null) {
    return orvParamSummary(cfg);
  }
  return null;
}
function paramSummaryBase(run) {
  const cfg = run.config || {};
  const own = ownLine(cfg);
  if (own != null) return own;
  const parts = [];
  // premium range as one token
  if (cfg.option_premium) parts.push(`prem ${cfg.option_premium.min}-${cfg.option_premium.max}`);
  for (const p of PARAM_DEFS) {
    if (SUMMARY_SKIP.has(p.key) || p.key === "premium_min" || p.key === "premium_max") continue;
    if (p.key === "sess_start" || p.key === "sess_end") continue;   // merged below
    if (p.key === "side" && cfg.trade_side_mode === "BOTH") continue; // BOTH = default, skip in compact view
    const v = p.get(run);
    if (v == null || v === "" || v === 0) continue;
    const pre = SUMMARY_SHORT[p.key];
    parts.push(pre ? `${pre}${typeof v === "string" && pre.endsWith("≥") ? "" : " "}${v}`.trim() : String(v));
  }
  if (cfg.session?.primary) parts.push(`${cfg.session.primary.start}-${cfg.session.primary.end}`);
  if (cfg.quantity?.lots != null) parts.push(`${cfg.quantity.lots}L`);
  return parts.join(" · ");
}
// ── UI_ONE_LOOK_20261225 BEGIN ── (TD-360, finding 27) the same settings with the names of the side-by-side view, one part each
const partName = (label) => { const s = label.replace(/^(VET|IC|TMA2?|VAP|PST) /, ""); return s[0].toUpperCase() + s.slice(1); };   // the strategy's name stands beside it
const legText = (l) => `${l.action === "SELL" ? "sell" : "buy"} ${l.opt_type} <${l.premium_max}${l.sl_val ? ` ${fmtIcSl(l.sl_val, l.sl_mode)}` : ""}${Number(l.tp_val) ? ` TP${l.tp_val}${l.tp_mode === "pts" ? "p" : "%"}` : ""}${l.mtc_other_on_sl ? " MTC" : ""}`;
function paramParts(run) {
  const cfg = run?.config || {};
  const chip = lotCompChip(run?.config, run?.date_from, run?.date_to);
  const out = chip ? [{ name: "Compound", value: chip }] : [];
  const own = ownLine(cfg);
  if (own != null) return [...out, ...partsOfLine(own)];
  if (cfg.option_premium) out.push({ name: "Premium", value: `${cfg.option_premium.min}–${cfg.option_premium.max}` });
  const told = new Set();                                                  // "Max trades/day 2" and "Trades/day 2", "Timeframe (m) 5" and "Timeframe 5m" are one setting
  for (const p of PARAM_DEFS) {
    if (p.key === "eod_squareoff" && (cfg.exit_time || cfg.expiry_exit_time)) continue;      // these end their day themselves, and say when
    if (SUMMARY_SKIP.has(p.key) || ["premium_min", "premium_max", "sess_start", "sess_end", "lots"].includes(p.key)) continue;
    if (p.key === "side" && cfg.trade_side_mode === "BOTH") continue;
    const v = p.get(run);
    if (v == null || v === "" || v === 0) continue;
    if (p.key === "ic_legs") { cfg.legs.filter((l) => Number(l.lots) > 0).forEach((l) => out.push({ name: `Leg ${l.id}`, value: legText(l) })); continue; }
    const name = partName(p.label), same = `${name.toLowerCase().replace(/^max | \(m\)$/g, "")}|${String(v).replace(/m$/, "")}`;
    if (told.has(same)) continue;
    told.add(same);
    out.push({ name, value: String(v) });
  }
  if (cfg.session?.primary) out.push({ name: "Session", value: `${cfg.session.primary.start}–${cfg.session.primary.end}` });
  if (cfg.quantity?.lots != null) out.push({ name: "Lots", value: String(cfg.quantity.lots) });
  return out;
}
const forDiff = (runs) => runs.map((r) => ({ id: r.run_id, group: runGroup(r) /* ── EMBER_F_20270101 ── its two sets of rules are never held against each other */, config: isSnxConfig(r.config) ? snxForCompare(r.config) : isBb3Config(r.config) ? bb3Stored(r.config) /* ── LIVE_FILL_20261229 ── */ : r.config }));   // ── SNX_WEEKEND_20261229 ── a Sphinx run from before the weekend trade ran without it: "off", not "not set"
const diffsOf = (runs) => runDiffs(forDiff(runs));
/** One run's line; name = how the page calls its strategy. The only run of its strategy has nothing to be held against: all its settings. */
function diffWords(d, run, name) {
  if (d?.state === "same") return `Same settings as the other ${name}${isEmberConfig(run.config) ? " Edition F" : ""} runs here`;   // ── EMBER_F_20270101 ──
  return partsText(d?.state === "differs" ? d.parts : paramParts(run)) || "—";
}
/** What the settings filter looks through: the old short form, the names, and every setting in the words of the list and the report. */
const settingsHay = (r) => `${paramSummary(r)} · ${partsText(paramParts(r))} · ${partsText(Object.entries(flatten(r.config || {})).map(([k, v]) => ({ name: keyWords(k), value: valueWords(k, v) })))}`.toLowerCase();
// ── UI_ONE_LOOK_20261225 END ──

function cmp(a, b) {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b));
}

export default function RunComparison({
  // shared design + helpers injected from Backtest.jsx (single source of truth)
  colors, spacing, typography, pnlStyle,
  Card, KpiTile,
  apiCall, fmtInr, computeMetrics, EquityCurve,
  onOpenRun,                 // (run_id) => void : jump to the main results view
  onDownloadRuns,            // ── RUN_CSV_DOWNLOAD_20261016 ── (run_ids, onProgress) => {ok, fail}
}) {
  // ── MARGIN_COLUMNS ── sig → estimate; per-day localStorage cache (SPAN
  // is point-in-time, so quotes older than today are stale by definition)
  const [margins, setMargins] = useState(() => {
    // ── MARGIN_COLUMNS ── seed ONLY successful quotes from the daily cache;
    // errors (e.g. "not logged in yet") must NOT survive a reload, or a
    // pre-login page visit bricks the column for the whole day.
    try {
      const raw = JSON.parse(localStorage.getItem(`scalp_margin_cache_${new Date().toISOString().slice(0, 10)}`)) || {};
      return Object.fromEntries(Object.entries(raw).filter(([, v]) => v && v.ok));
    } catch { return {}; }
  });
  const marginFor = useCallback((r, which = "base") => {   // ── LOT_COMP_20260924 ── which: "base" | "peak"
    const spec = capitalSpecOf(r, which);
    if (!spec) return null;
    if (spec.kind === "local") return { amount: spec.amount, kind: "buy" };
    const q = margins[spec.sig];
    if (q?.ok) return { amount: q.hedged_total, kind: "margin" };
    if (q && !q.ok) return { error: q.error || "margin fetch failed" };
    return null;
  }, [margins]);
  const KPI_DEFS = useMemo(() => makeKpiDefs(fmtInr, marginFor), [fmtInr, marginFor]);   // ── after marginFor (TDZ)
  // ── HEADER_FILTERS ── per-column threshold expressions
  const [colFilters, setColFilters] = useState({});

  const [runs, setRuns] = useState([]);
  // ── MARGIN_COLUMNS ── AUTO-fetch: one live quote per distinct
  // (caps × lots) signature, once per calendar day (errors cached too so a
  // missing Kite session never loops). No button — the column just fills.
  const marginFetching = React.useRef(false);
  useEffect(() => {
    const sigs = [...new Set(runs.flatMap(marginSigsOf).filter(Boolean))]   // ── LOT_COMP_20260924 ── base + peak quotes
      .filter((g) => !(g in margins));
    if (!sigs.length || marginFetching.current) return;
    marginFetching.current = true;
    (async () => {
      const next = { ...margins };
      for (const g of sigs) {
        try {
          next[g] = await apiCall("/api/backtest/margin-estimate", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ legs: JSON.parse(g) }),   // ── GENERIC_LEGS ──
          });
        } catch (e) { next[g] = { ok: false, error: String(e.message || e) }; }
      }
      setMargins(next);
      try {
        const okOnly = Object.fromEntries(Object.entries(next).filter(([, v]) => v && v.ok));
        localStorage.setItem(`scalp_margin_cache_${new Date().toISOString().slice(0, 10)}`, JSON.stringify(okOnly));
      } catch { /* ignore */ }
      marginFetching.current = false;
    })();
  }, [runs, margins, apiCall]);   // ── after `runs` exists (TDZ fix)
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [limit, setLimit] = useState(300);

  // selection for compare (set of run_id)
  const [selected, setSelected] = useState(() => new Set());
  // lazily-loaded full detail (trades + computed metrics) per run_id
  const [detail, setDetail] = useState({});   // run_id -> { trades, metrics }
  const [detailLoading, setDetailLoading] = useState({}); // run_id -> bool

  // filters
  // ── STRAT_MULTISELECT ── empty Set = All; chips toggle membership
  const [fStrategy, setFStrategy] = useState(() => new Set());
  const [fStatus, setFStatus] = useState("ALL");
  const [fSearch, setFSearch] = useState("");
  const [fProfitableOnly, setFProfitableOnly] = useState(false);
  const [fFavOnly, setFFavOnly] = useState(false);   // ── RUN_FAVOURITES_20260830 ──

  // sorting
  const [sortKey, setSortKey] = useState("created_at");
  const [sortDir, setSortDir] = useState("desc");

  // view mode
  const [mode, setMode] = useState("table");   // "table" | "compare"

  // inline status (replaces window.alert which Tauri's webview blocks)
  const [msg, setMsg] = useState(null);        // {kind:"ok"|"err"|"info", text}

  // ── REPORT_ENGINE BEGIN ── deterministic report over the selected runs
  const [report, setReport] = useState(null);       // {markdown, file}
  const [reportBusy, setReportBusy] = useState(false);
  const [reportRaw, setReportRaw] = useState(false);   // ── REPORT_VIEW ── raw .md toggle
  const generateReport = useCallback(async () => {
    if (selected.size < 2) return;
    setReportBusy(true);
    setMsg({ kind: "info", text: "Generating report…" });
    try {
      const d = await apiCall("/api/backtest/report", {
        method: "POST",
        body: JSON.stringify({ run_ids: [...selected], title: `report-${selected.size}runs` }),
      });
      setReport({ markdown: d.markdown, file: d.file });
      setMsg({ kind: "ok", text: `Report saved: ${String(d.file).split("/").pop()}` });
    } catch (e) {
      setMsg({ kind: "err", text: `Report failed: ${String(e.message || e)}` });
    } finally { setReportBusy(false); }
  }, [apiCall, selected]);
  // ── REPORT_ENGINE END ──

  // ── REPORT_LIBRARY BEGIN ── saved reports browser
  const [libOpen, setLibOpen] = useState(false);
  const [lib, setLib] = useState([]);            // [{name, size, modified}]
  const [libBusy, setLibBusy] = useState(false);
  const loadLibrary = useCallback(async () => {
    setLibBusy(true);
    try { const d = await apiCall("/api/backtest/reports"); setLib(d.reports || []); }
    catch (e) { setMsg({ kind: "err", text: `Couldn't list reports: ${String(e.message || e)}` }); }
    finally { setLibBusy(false); }
  }, [apiCall]);
  // open → refresh; also refresh after a new report is generated while open
  useEffect(() => { if (libOpen) loadLibrary(); }, [libOpen, loadLibrary, report]);
  const openSavedReport = useCallback(async (name) => {
    try {
      const d = await apiCall(`/api/backtest/reports/${encodeURIComponent(name)}`);
      setReport({ markdown: d.markdown, file: name });
    } catch (e) { setMsg({ kind: "err", text: `Couldn't open ${name}: ${String(e.message || e)}` }); }
  }, [apiCall]);
  const deleteSavedReport = useCallback(async (name) => {
    try {
      await apiCall(`/api/backtest/reports/${encodeURIComponent(name)}`, { method: "DELETE" });
      setLib((l) => l.filter((r) => r.name !== name));
      setReport((r) => (r && String(r.file).endsWith(name) ? null : r));
    } catch (e) { setMsg({ kind: "err", text: `Delete failed: ${String(e.message || e)}` }); }
  }, [apiCall]);
  // ── REPORT_LIBRARY END ──

  // ── AI_PANEL BEGIN ──
  const [aiOpen, setAiOpen] = useState(false);
  const [narrateBusy, setNarrateBusy] = useState(false);
  const addNarrative = useCallback(async () => {
    if (!report) return;
    const name = String(report.file).split("/").pop();
    setNarrateBusy(true);
    setMsg({ kind: "info", text: "Writing narrative locally… (up to a couple of minutes on Intel/CPU)" });
    try {
      const d = await apiCall("/api/backtest/ai/narrate", {
        method: "POST", body: JSON.stringify({ report: name }),
      });
      setReport({ markdown: d.markdown, file: name });
      setMsg({ kind: "ok", text: `Narrative added by ${d.model} in ${d.seconds}s.` });
    } catch (e) {
      setMsg({ kind: "err", text: String(e.message || e) });
    } finally { setNarrateBusy(false); }
  }, [apiCall, report]);
  // ── AI_PANEL END ──

  useEffect(() => {
    if (msg && msg.kind === "ok") {
      const t = setTimeout(() => setMsg(null), 4000);
      return () => clearTimeout(t);
    }
  }, [msg]);

  const reload = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const d = await apiCall(`/api/backtest/runs?limit=${limit}`);
      setRuns(d.runs || []);
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setLoading(false);
    }
  }, [apiCall, limit]);

  useEffect(() => { reload(); }, [reload]);

  // ── lazy-load a run's trades + metrics (for compare / inspect) ──
  const ensureDetail = useCallback(async (runId) => {
    if (detail[runId] || detailLoading[runId]) return;
    setDetailLoading((s) => ({ ...s, [runId]: true }));
    try {
      const d = await apiCall(`/api/backtest/runs/${runId}`);
      const trades = d.trades || [];
      const metrics = computeMetrics(trades);
      // ── LOT_COMP_EQ_20260924 ── per-BASE-lot scoreboard (net ÷ each trade's size ratio)
      if (metrics) {
        const cfg0 = d.config || {};
        const run0 = runs.find((x) => x.run_id === runId);
        metrics.perBaseLot = perBaseLotOf(trades, cfg0, (t) => lotSizeOf(cfg0, run0?.strategy_id, run0?.underlying || cfg0.underlying, t.expiry));
      }
      setDetail((s) => ({ ...s, [runId]: { trades, metrics, summary: d.summary, config: d.config } }));
    } catch {
      setDetail((s) => ({ ...s, [runId]: { trades: [], metrics: null } }));
    } finally {
      setDetailLoading((s) => ({ ...s, [runId]: false }));
    }
  }, [apiCall, computeMetrics, detail, detailLoading, runs]);   // ── LOT_COMP_EQ_20260924 ── runs for strategy/underlying

  // when entering compare mode, fetch detail for all selected runs
  useEffect(() => {
    if (mode !== "compare") return;
    selected.forEach((rid) => ensureDetail(rid));
  }, [mode, selected, ensureDetail]);

  const toggleSelect = useCallback((rid) => {
    setSelected((prev) => {
      const next = new Set(prev);
      next.has(rid) ? next.delete(rid) : next.add(rid);
      return next;
    });
  }, []);

  // ── RUN_FAVOURITES_20260830 ── favourite star / note. Optimistic local update, then
  // PATCH; on failure the row is restored from the server response or reload.
  const setMeta = useCallback(async (rid, patch) => {
    setRuns((rs) => rs.map((r) => (r.run_id === rid ? { ...r, ...patch } : r)));
    try {
      const d = await apiCall(`/api/backtest/runs/${rid}/meta`, {
        method: "PATCH", body: JSON.stringify(patch),
      });
      setRuns((rs) => rs.map((r) => (r.run_id === rid ? { ...r, favourite: d.favourite, note: d.note } : r)));
    } catch (e) {
      setMsg({ kind: "err", text: `Could not save: ${String(e.message || e)}` });
      reload();
    }
  }, [apiCall, reload]);

  const del = useCallback(async (rid) => {
    // No window.confirm — Tauri's webview doesn't reliably support it (it can
    // silently return false, making the button appear dead). Backtest runs are
    // regenerable, so we delete directly and report status inline.
    setMsg({ kind: "info", text: "Deleting…" });
    try {
      await apiCall(`/api/backtest/runs/${rid}`, { method: "DELETE" });
      setRuns((rs) => rs.filter((r) => r.run_id !== rid));
      setSelected((prev) => { const n = new Set(prev); n.delete(rid); return n; });
      setDetail((d) => { const n = { ...d }; delete n[rid]; return n; });
      setMsg({ kind: "ok", text: "Run deleted." });
    } catch (e) {
      setMsg({ kind: "err", text: `Delete failed: ${String(e.message || e)}` });
    }
  }, [apiCall]);

  const delSelected = useCallback(async () => {
    if (!selected.size) return;
    setMsg({ kind: "info", text: `Deleting ${selected.size} run(s)…` });
    const ids = [...selected];
    const deleted = [];
    const failed = [];
    for (const rid of ids) {
      try {
        await apiCall(`/api/backtest/runs/${rid}`, { method: "DELETE" });
        deleted.push(rid);
      } catch (e) {
        failed.push({ rid, msg: String(e.message || e) });
      }
    }
    if (deleted.length) {
      const delSet = new Set(deleted);
      setRuns((rs) => rs.filter((r) => !delSet.has(r.run_id)));
      setSelected((prev) => {
        const n = new Set(prev);
        deleted.forEach((rid) => n.delete(rid));
        return n;
      });
    }
    if (failed.length) {
      setMsg({ kind: "err", text: `Deleted ${deleted.length}, failed ${failed.length}. First error: ${failed[0].msg}` });
    } else {
      setMsg({ kind: "ok", text: `Deleted ${deleted.length} run(s).` });
    }
  }, [apiCall, selected]);

  // ── UI_ONE_LOOK_20261225 ── made once per run, when the filter first asks for it
  const hayOf = useMemo(() => { const made = new Map(); return (r) => { if (!made.has(r.run_id)) made.set(r.run_id, settingsHay(r)); return made.get(r.run_id); }; }, [runs]);

  // ── derived: filtered + sorted rows ──
  const filtered = useMemo(() => {
    let rows = runs.slice();
    if (fStrategy.size) rows = rows.filter((r) => fStrategy.has(r.strategy_id));   // ── STRAT_MULTISELECT ──
    if (fStatus !== "ALL") rows = rows.filter((r) => (r.status || "") === fStatus);
    if (fProfitableOnly) rows = rows.filter((r) => (r.summary?.net_pnl ?? 0) > 0);
    if (fFavOnly) rows = rows.filter((r) => !!r.favourite);   // ── RUN_FAVOURITES_20260830 ──
    // ── HEADER_FILTERS ── numeric thresholds + params text, per column
    const FILTER_VAL = {
      gross: (r) => r.summary?.gross_pnl,
      charges: (r) => (r.summary?.total_charges != null ? Math.abs(r.summary.total_charges) : null),
      net: (r) => r.summary?.net_pnl,
      netAfterTax: (r) => netAfterTaxOf(r.summary),   // ── COMPARE_NET_AFTER_TAX_20260924 ──
      winRate: (r) => r.summary?.win_rate,
      trades: (r) => r.summary?.total_trades,
      maxDD: (r) => r.summary?.max_drawdown,
      margin: (r) => marginFor(r, "peak")?.amount,   // ── LOT_COMP_20260924 ── filter on the peak
    };
    for (const [k, txt] of Object.entries(colFilters)) {
      if (k === "params") {
        // ── HEADER_FILTERS ── '&'-separated terms, ALL must match (AND)
        const terms = String(txt || "").toLowerCase().split("&")
          .map((t) => t.trim()).filter(Boolean);
        if (terms.length) rows = rows.filter((r) => {
          return terms.every((t) => hayOf(r).includes(t));   // ── UI_ONE_LOOK_20261225 ──
        });
        continue;
      }
      const pred = parseColFilter(txt);
      if (pred && FILTER_VAL[k]) rows = rows.filter((r) => pred(FILTER_VAL[k](r)));
    }
    if (fSearch.trim()) {
      const q = fSearch.trim().toLowerCase();
      rows = rows.filter((r) =>
        (r.run_id || "").toLowerCase().includes(q) ||
        (r.strategy_id || "").toLowerCase().includes(q) ||
        (r.date_from || "").includes(q) ||
        (r.date_to || "").includes(q) ||
        (r.note || "").toLowerCase().includes(q)   // ── RUN_FAVOURITES_20260830 ── notes are searchable
      );
    }
    const getSort = (r) => {
      switch (sortKey) {
        case "favourite":   return r.favourite ? 1 : 0;   // ── RUN_FAVOURITES_20260830 ──
        case "strategy_id": return r.strategy_id;
        case "created_at":  return r.created_at;
        case "net":         return r.summary?.net_pnl;
        case "netAfterTax": return netAfterTaxOf(r.summary);   // ── COMPARE_NET_AFTER_TAX_20260924 ──
        case "gross":       return r.summary?.gross_pnl;
        case "charges":     return r.summary?.total_charges;
        case "winRate":     return r.summary?.win_rate;
        case "trades":      return r.summary?.total_trades;
        case "maxDD":       return r.summary?.max_drawdown;
        case "margin":      return marginFor(r, "peak")?.amount;   // ── MARGIN_COLUMNS ── ── LOT_COMP_20260924 ── sort on the peak (≡ base when not compounded)
        case "date_from":   return r.date_from;
        default:            return r.created_at;
      }
    };
    rows.sort((a, b) => {
      const r = cmp(getSort(a), getSort(b));
      return sortDir === "asc" ? r : -r;
    });
    return rows;
  }, [runs, fStrategy, fStatus, fProfitableOnly, fFavOnly, fSearch, sortKey, sortDir, colFilters, marginFor, hayOf]);   // ── RUN_FAVOURITES_20260830 ──

  const setSort = (key) => {
    if (sortKey === key) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else { setSortKey(key); setSortDir("desc"); }
  };

  // ── SELECT_ALL BEGIN ── select/clear every VISIBLE (filtered) row at once.
  // Operates on the filtered set, not all runs, so it composes with the
  // strategy/status/search filters (e.g. filter to HA → select all → compare).
  const allFilteredSelected = useMemo(
    () => filtered.length > 0 && filtered.every((r) => selected.has(r.run_id)),
    [filtered, selected]
  );
  const toggleSelectAll = useCallback(() => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (filtered.length && filtered.every((r) => next.has(r.run_id))) {
        filtered.forEach((r) => next.delete(r.run_id));   // all on → clear visible
      } else {
        filtered.forEach((r) => next.add(r.run_id));      // otherwise → select visible
      }
      return next;
    });
  }, [filtered]);
  // ── SELECT_ALL END ──

  const selectedRuns = useMemo(
    () => runs.filter((r) => selected.has(r.run_id)),
    [runs, selected]
  );
  const side = mode === "compare" && selectedRuns.length >= 2;   // ── UI_SAY_IT_20261225 ── with fewer there is nothing to put side by side

  // ── styles ──
  const c = colors;
  const th = (key, label, align = "left") => (
    <th
      onClick={key ? () => setSort(key) : undefined}
      style={{
        padding: "9px 10px", textAlign: align, ...typography.label, color: c.text.muted,
        borderBottom: `2px solid ${c.border.light}`, whiteSpace: "nowrap",
        cursor: key ? "pointer" : "default", userSelect: "none",
      }}
    >
      {label}{sortKey === key ? (sortDir === "asc" ? " ▲" : " ▼") : ""}
    </th>
  );
  const chip = (active) => ({
    padding: "5px 12px", borderRadius: 6, cursor: "pointer", fontSize: 12, fontWeight: 600,
    border: `1px solid ${active ? c.primary : c.border.light}`,
    background: active ? c.primaryBg : c.bg.secondary,
    color: active ? c.primary : c.text.secondary,
  });
  // ── RUN_CSV_DOWNLOAD_20261016 ── per-row and bulk CSV download (shared helper in Backtest.jsx)
  const [dlBusy, setDlBusy] = useState(false);
  const dlRuns = useCallback(async (ids) => {
    if (!onDownloadRuns || !ids.length || dlBusy) return;
    setDlBusy(true);
    setMsg({ kind: "info", text: `Preparing ${ids.length} CSV${ids.length > 1 ? "s" : ""}…` });
    try {
      const r = await onDownloadRuns(ids, ({ i, n }) => setMsg({ kind: "info", text: `Downloading ${i}/${n}…` }));
      setMsg(r.fail.length
        ? { kind: "err", text: `Downloaded ${r.ok}, failed ${r.fail.length}: ${r.fail.join(" · ")}` }
        : { kind: "ok", text: `Downloaded ${r.ok} CSV${r.ok > 1 ? "s" : ""} to your Downloads folder` });
    } catch (e) {
      setMsg({ kind: "err", text: `Download failed: ${String(e?.message || e)}` });
    } finally {
      setDlBusy(false);
    }
  }, [onDownloadRuns, dlBusy]);

  const smallBtn = (variant) => ({
    padding: "6px 12px", borderRadius: 6, border: "none", cursor: "pointer", fontSize: 12, fontWeight: 600,
    background: variant === "primary" ? c.primary : variant === "danger" ? c.loss : c.bg.tertiary,
    color: variant === "primary" ? c.onPrimary : variant === "danger" ? "#fff" : c.text.primary,
  });

  /* ── TOOLBAR ── */
  const toolbar = (
    <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg }}>
      <div style={{ display: "flex", gap: spacing.md, alignItems: "center", flexWrap: "wrap" }}>
        <input
          placeholder="Search run id / date…"
          value={fSearch} onChange={(e) => setFSearch(e.target.value)}
          style={{
            padding: "7px 10px", borderRadius: 6, border: `1px solid ${c.border.light}`,
            background: c.bg.secondary, color: c.text.primary, fontSize: 13, outline: "none", minWidth: 200,
          }}
        />
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {/* ── WICK_PST_V1_REMOVAL ── retired strategies dropped from the
              filter chips. Archived WICK_V1 / PST_V1 runs are NOT hidden —
              they still appear under "ALL", just without a dedicated chip. */}
          {["ALL", "SCALP_V1", "SCALP_V3", "SCALP_V5", "HA_V1", "IC_V1", "IC_V2", "IC_V3", "IC_V4", "TMA_V1", "TMA_V2", "TSG_V1", "TSG_V2" /* ── TSG_V2_20261216 ── */, "VET_V1", "BRK_V1", "ORB_V1", "STFC_V1", "EMC_V1", "FIB_V1" /* ── FIB_V1_20261224 ── */, "BB_V3" /* ── BB3_BACKTEST_20261226 ── */, "SNX_V1" /* ── SNX_V1_20261228 ── */ /* ── STRAT_PRUNE_20261216 ── GC/CBO/FVG chips gone */ /* ── COMPARE_EMC_CHIP_20261012 ── */ /* ── IC3_BACKTEST_20261205 ── */ ].map((sId) /* ── ORB_UICLEAN_20260903 ── ORV chip retired; historical ORV runs list under ALL */ => ( /* ── RUN_FAVOURITES_20260830 ── CBO/BRK chips */ /* ── VAP_BT_UI_HIDE_20260827 ── VAP_V1 filter chip removed; historical VAP runs still list under ALL */
            <button key={sId}
              style={chip(sId === "ALL" ? fStrategy.size === 0 : fStrategy.has(sId))}
              title={sId === "ALL" ? "Clear strategy filter" : "Click to toggle — combine several strategies"}
              onClick={() => setFStrategy((prev) => {   /* ── STRAT_MULTISELECT ── */
                if (sId === "ALL") return new Set();
                const next = new Set(prev);
                if (next.has(sId)) next.delete(sId); else next.add(sId);
                return next;
              })}>
              {sId === "ALL" ? "All" : STRAT_LABEL[sId]}
            </button>
          ))}
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          {["ALL", "done", "error", "cancelled"].map((st) => (
            <button key={st} style={chip(fStatus === st)} onClick={() => setFStatus(st)}>
              {st === "ALL" ? "Any status" : st}
            </button>
          ))}
        </div>
        <button style={chip(fProfitableOnly)} onClick={() => setFProfitableOnly((v) => !v)}>
          Profitable only
        </button>
        <button style={chip(fFavOnly)} onClick={() => setFFavOnly((v) => !v)} title="Only runs you starred">
          ★ Favourites
        </button>
        {/* ── SELECT_ALL ── toolbar counterpart of the header checkbox */}
        <button style={chip(allFilteredSelected)} onClick={toggleSelectAll}>
          {allFilteredSelected ? "Clear all" : "Select all"}
        </button>

        <div style={{ marginLeft: "auto", display: "flex", gap: spacing.sm, alignItems: "center" }}>
          {msg && (
            <span style={{ fontSize: 12, fontWeight: 600,
              color: msg.kind === "ok" ? c.profit : msg.kind === "err" ? c.loss : c.text.muted }}>
              {msg.text}
            </span>
          )}
          <span style={{ fontSize: 12, color: c.text.muted }}>
            {filtered.length} run{filtered.length === 1 ? "" : "s"}
            {selected.size ? ` · ${selected.size} selected` : ""}
          </span>
          {/* ── UI_SAY_IT_20261225 ── (TD-356, DEF-280) the way into the side-by-side view, lost when "Report" took this button's place in v9.3.9 */}
          {!side
            ? <Button data-testid="side-by-side" kind={selected.size < 2 ? "quiet" : "primary"} disabled={selected.size < 2} title="Tick two runs or more"
                onClick={() => setMode("compare")}>Compare side by side{selected.size ? ` (${selected.size})` : ""}</Button>
            : <Button data-testid="all-runs" onClick={() => setMode("table")}>← All runs</Button>}
          {/* ── REPORT_ENGINE ── */}
          <button style={smallBtn("default")} disabled={selected.size < 2 || reportBusy}
            onClick={generateReport}
            title="Deterministic report: leaderboard, sensitivity, year slices, robust ranking (worst-year first)">
            {reportBusy ? "Generating…" : `📄 Report (${selected.size})`}
          </button>
          {/* ── REPORT_LIBRARY ── */}
          <button style={smallBtn("default")} onClick={() => setLibOpen((v) => !v)}
            title="Browse saved reports">
            {libOpen ? "▾ Saved" : "▸ Saved"}
          </button>
          {/* ── AI_PANEL ── */}
          <button style={smallBtn("default")} onClick={() => setAiOpen((v) => !v)} title="Local AI setup — models & narratives">
            {aiOpen ? "▾ AI" : "▸ AI"}
          </button>
          {/* ── RUN_CSV_DOWNLOAD_20261016 ── the ticked runs as CSV files, one per run */}
          {selected.size > 0 && onDownloadRuns && (
            <button style={smallBtn("default")} disabled={dlBusy} onClick={() => dlRuns([...selected])}
              title="Download every ticked run as the same CSV the results page exports (one file per run)">
              {dlBusy ? "Downloading…" : `⬇ CSV (${selected.size})`}
            </button>
          )}
          {selected.size > 0 && !side && (
            <button style={smallBtn("danger")} onClick={delSelected}>Delete selected</button>
          )}
          <button style={smallBtn("default")} onClick={reload}>↻ Refresh</button>
        </div>
      </div>
    </Card>
  );

  if (loading) {
    return <div style={{ padding: 40, textAlign: "center", color: c.text.muted, fontSize: 13 }}>Loading runs…</div>;
  }
  if (err) {
    return (
      <Card elevated style={{ padding: spacing.lg }}>
        <div style={{ color: c.loss, fontSize: 13 }}>Couldn't load runs: {err}</div>
        <button style={{ ...smallBtn("default"), marginTop: spacing.md }} onClick={reload}>Try again</button>
      </Card>
    );
  }
  if (!runs.length) {
    return (
      <Card elevated style={{ padding: "48px 0", textAlign: "center" }}>
        <div style={{ fontSize: 14, color: c.text.secondary, marginBottom: 6 }}>No saved runs yet</div>
        <div style={{ fontSize: 12, color: c.text.muted }}>Run a backtest and it'll show up here to filter, compare, and analyse.</div>
      </Card>
    );
  }

  return (
    <div>
      {toolbar}
      {/* ── REPORT_LIBRARY BEGIN ── */}
      {libOpen && (
        <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: spacing.md }}>
            <span style={{ fontSize: 14, fontWeight: 600, color: c.text.primary }}>Saved reports</span>
            <span style={{ fontSize: 11, ...typography.mono, color: c.text.muted }}>~/.scalp-app/backtest/reports</span>
            <button style={{ ...smallBtn("default"), marginLeft: "auto" }} onClick={loadLibrary}>↻</button>
          </div>
          {libBusy ? (
            <div style={{ color: c.text.muted, fontSize: 12 }}>Loading…</div>
          ) : !lib.length ? (
            <div style={{ color: c.text.muted, fontSize: 12 }}>No saved reports yet — select 2+ runs and press 📄 Report.</div>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
              <tbody>
                {lib.map((r) => (
                  <tr key={r.name} style={{ borderTop: `1px solid ${c.border.dark}` }}>
                    <td style={{ padding: "8px 10px" }}>
                      <button onClick={() => openSavedReport(r.name)}
                        style={{ border: "none", background: "transparent", cursor: "pointer",
                          color: c.primary, fontSize: 12, fontWeight: 600, fontFamily: "monospace", padding: 0 }}>
                        {r.name}
                      </button>
                    </td>
                    <td style={{ padding: "8px 10px", textAlign: "right", ...typography.mono, fontSize: 11, color: c.text.tertiary, whiteSpace: "nowrap" }}>
                      {fmtStamp(r.modified)}
                    </td>
                    <td style={{ padding: "8px 10px", textAlign: "right", ...typography.mono, fontSize: 11, color: c.text.muted }}>
                      {(r.size / 1024).toFixed(1)} KB
                    </td>
                    <td style={{ padding: "8px 10px", textAlign: "right", width: 40 }}>
                      <button onClick={() => deleteSavedReport(r.name)} title="Delete report file"
                        style={{ border: "none", background: "transparent", cursor: "pointer", color: c.loss, fontSize: 13 }}>🗑</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}
      {/* ── REPORT_LIBRARY END ── */}
      {/* ── AI_PANEL ── */}
      {aiOpen && <AiPanel colors={c} spacing={spacing} typography={typography} Card={Card} apiCall={apiCall} />}
      {/* ── REPORT_ENGINE BEGIN ── */}
      {report && (
        <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg }}>
          <div style={{ display: "flex", alignItems: "center", gap: spacing.md, marginBottom: spacing.md }}>
            <span style={{ fontSize: 14, fontWeight: 600, color: c.text.primary }}>Report</span>
            <span style={{ fontSize: 11, ...typography.mono, color: c.text.muted }}>{report.file}</span>
            <div style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
              <button style={smallBtn("default")} disabled={narrateBusy} onClick={addNarrative}
                title="Fill section 7 with observations written by the local model — every number stays computed">
                {narrateBusy ? "Writing…" : "✨ Narrative"}
              </button>
              {/* ── REPORT_VIEW ── */}
              <button style={smallBtn("default")} onClick={() => setReportRaw((v) => !v)}
                title="Toggle between the rendered view and the raw markdown">
                {reportRaw ? "Rendered" : "Raw .md"}
              </button>
              <button style={smallBtn("default")} title="Self-contained dark HTML — opens in any browser, share it anywhere"
                onClick={() => {
                  const base = (String(report.file).split("/").pop() || "report.md").replace(/\.md$/, "");
                  const blob = new Blob([buildReportHtml(report.markdown, base)], { type: "text/html;charset=utf-8;" });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = url; a.download = `${base}.html`;
                  document.body.appendChild(a); a.click(); document.body.removeChild(a);
                  setTimeout(() => URL.revokeObjectURL(url), 1000);
                }}>↓ .html</button>
              <button style={smallBtn("default")} onClick={() => {
                const blob = new Blob([report.markdown], { type: "text/markdown;charset=utf-8;" });
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url; a.download = String(report.file).split("/").pop() || "report.md";
                document.body.appendChild(a); a.click(); document.body.removeChild(a);
                setTimeout(() => URL.revokeObjectURL(url), 1000);
              }}>↓ .md</button>
              <button style={smallBtn("default")} onClick={() => setReport(null)}>Close</button>
            </div>
          </div>
          {/* ── REPORT_VIEW ── rendered by default; Raw toggle for the source */}
          {reportRaw ? (
            <pre style={{ margin: 0, maxHeight: "65vh", overflow: "auto", fontSize: 12,
              lineHeight: 1.55, fontFamily: "'JetBrains Mono','Fira Code',monospace",
              color: c.text.secondary, whiteSpace: "pre" }}>{report.markdown}</pre>
          ) : (
            <ReportView markdown={report.markdown} colors={c} typography={typography} />
          )}
        </Card>
      )}
      {/* ── REPORT_ENGINE END ── */}
      {!side ? (
        <RunsTable
          rows={filtered} c={c} spacing={spacing} typography={typography} pnlStyle={pnlStyle}
          Card={Card} fmtInr={fmtInr} th={th}
          selected={selected} toggleSelect={toggleSelect}
          allSelected={allFilteredSelected} toggleSelectAll={toggleSelectAll}
          onDelete={del} onOpenRun={onOpenRun} onMeta={setMeta}   /* ── RUN_FAVOURITES_20260830 ── */
          onDownload={onDownloadRuns ? (rid) => dlRuns([rid]) : null} dlBusy={dlBusy}   /* ── RUN_CSV_DOWNLOAD_20261016 ── */
          STRAT_LABEL={STRAT_LABEL} STATUS_COLOR={STATUS_COLOR}
          marginFor={marginFor} colFilters={colFilters} setColFilters={setColFilters}
        />
      ) : (
        <CompareView
          runs={selectedRuns} detail={detail} detailLoading={detailLoading}
          c={c} spacing={spacing} typography={typography} pnlStyle={pnlStyle}
          Card={Card} fmtInr={fmtInr} EquityCurve={EquityCurve}
          KPI_DEFS={KPI_DEFS} PARAM_DEFS={PARAM_DEFS} STRAT_LABEL={STRAT_LABEL}
          onOpenRun={onOpenRun}
        />
      )}
    </div>
  );
}

/* ── RUN_FAVOURITES_20260830 ── one-line note beside the settings. Click the text (or ✎) to
   edit; Enter / blur saves, Esc cancels. No window.prompt — Tauri's webview
   blocks it. */
function RunNote({ value, c, onSave }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value || "");
  useEffect(() => { if (!editing) setDraft(value || ""); }, [value, editing]);
  const commit = () => {
    setEditing(false);
    if ((draft || "").trim() !== (value || "").trim()) onSave(draft);
  };
  if (editing) {
    return (
      <input autoFocus type="text" value={draft} placeholder="Note for this run…"
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit();
          if (e.key === "Escape") { setDraft(value || ""); setEditing(false); }
        }}
        style={{ marginTop: 4, width: "100%", boxSizing: "border-box", background: c.bg.primary,
          border: `1px solid ${c.primary}`, borderRadius: 4, color: c.text.primary, fontSize: 11, padding: "2px 6px" }} />
    );
  }
  return (
    <div onClick={() => setEditing(true)} title={value ? `${value}\n(click to edit)` : "Add a note"}
      style={{ fontSize: 12, fontStyle: value ? "italic" : "normal", cursor: "text",   /* ── UI_ONE_LOOK_20261225 ── beside the settings, not under them */
        color: value ? c.warning : c.text.muted, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
      {value ? `✎ ${value}` : "✎ add note"}
    </div>
  );
}

/* ============================================================================
   RUNS TABLE — sortable, selectable, with inline params + headline KPIs.
   ========================================================================== */
function RunsTable({
  rows, c, spacing, typography, pnlStyle, Card, fmtInr, th,
  selected, toggleSelect, allSelected, toggleSelectAll,
  onDelete, onOpenRun, STRAT_LABEL, STATUS_COLOR,
  marginFor, colFilters, setColFilters,   // ── MARGIN_COLUMNS / HEADER_FILTERS ──
  onMeta,                                 // ── RUN_FAVOURITES_20260830 ── (rid, {favourite?, note?})
  onDownload, dlBusy,                     // ── RUN_CSV_DOWNLOAD_20261016 ──
}) {
  // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 27) two lines per run: the figures, and under them its settings over the whole width.
  // One line of settings shows what differs from the other runs of the same strategy in this list; a press shows all of them.
  const diffs = useMemo(() => diffsOf(rows), [rows]);
  const [openRows, setOpenRows] = useState(() => new Set());
  const [allOpen, setAllOpen] = useState(false);
  const flip = (rid) => setOpenRows((prev) => { const n = new Set(prev); if (!n.delete(rid)) n.add(rid); return n; });
  // the tax column stands only where a run has tax to show
  const withTax = !!colFilters.netAfterTax || rows.some((r) => netAfterTaxOf(r.summary) != null);
  const cols = 13 + (withTax ? 1 : 0);
  const cell = { padding: "8px 8px 2px", whiteSpace: "nowrap" };                 // nowrap: an amount never breaks after its minus
  const num = { ...cell, textAlign: "right", fontVariantNumeric: "tabular-nums" };
  const line = `2px solid ${c.border.light}`;
  // ── HEADER_FILTERS ── one small input per filterable column
  const filterCell = (key, ph, align = "right", span = 1) => (
    <th colSpan={span} style={{ padding: "2px 6px 6px", borderBottom: line }}>
      <input type="text" value={colFilters[key] || ""} placeholder={ph}
        onChange={(e) => setColFilters((f) => ({ ...f, [key]: e.target.value }))}
        style={{ width: "100%", minWidth: 54, boxSizing: "border-box", background: c.bg.primary,
          border: `1px solid ${c.border.dark}`, borderRadius: 4, color: c.text.secondary,
          fontSize: 11, padding: "2px 5px", textAlign: align }} />
    </th>
  );
  const none = (key) => <th key={key} style={{ borderBottom: line }} />;
  const small = { fontSize: 11, color: c.text.muted };
  const lakh = (x) => `₹${(x / 100000).toFixed(2)}L`;
  const plan = (x) => `plan ₹${(x * 1.25 / 100000).toFixed(1)}–${(x * 1.4 / 100000).toFixed(1)}L`;
  /* ── MARGIN_COLUMNS ── snapshot + funding band (snapshot × 1.25–1.4: adverse drift, SPAN refiles 5×/day, MTM drag;
     heuristic, NOT an API figure — sort/filter use the snapshot) */
  const marginCell = (r) => {
    const mv = marginFor?.(r);
    if (mv == null) return "—";
    // ── LOT_COMP_20260924 ── compounded run: base → peak (peak carries the plan band)
    const lcRow = lotCompOf(r?.config, r?.date_from, r?.date_to, r?.summary);
    const pv = lcRow?.mult > 1 ? marginFor?.(r, "peak") : null;
    if (pv && !mv.error) {
      if (pv.error) return (<>{lakh(mv.amount)}<div style={small}>peak: no quote yet</div></>);
      return (<>{lakh(mv.amount)}<span style={small}> → </span>{lakh(pv.amount)}
        <div style={small}>{lcRow.base} → {lcRow.peak} lots{pv.kind === "buy" ? ", buys only" : `, ${plan(pv.amount)}`}</div></>);
    }
    if (mv.error) return <span title={`${mv.error} — retried on next page load / Refresh`} style={{ color: c.text.muted }}>—!</span>;
    return (<>{lakh(mv.amount)}<div style={small}>{mv.kind === "buy" ? "buys only" : plan(mv.amount)}</div></>);
  };

  return (
    <Card style={{ overflowX: "auto" }}>
      <table data-testid="runs-table" style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
        <thead style={{ background: c.bg.tertiary }}>
          <tr>
            {/* ── SELECT_ALL ── header checkbox: toggles every visible row */}
            <th style={{ padding: "9px 10px", width: 32, borderBottom: line, textAlign: "center" }}>
              <input type="checkbox" checked={!!allSelected} onChange={toggleSelectAll}
                title={allSelected ? "Clear all visible" : "Select all visible"} />
            </th>
            {th("favourite", "★", "center")}   {/* ── RUN_FAVOURITES_20260830 ── */}
            {th("strategy_id", "Strat")}
            {th("created_at", "When")}
            {th("date_from", "Period")}
            {/* ── GROSS_CHARGES ── gross + charges alongside net so a run's cost
                drag is visible in the list (option-buying at high trade counts
                is charge-heavy; net alone hides edge-vs-cost). */}
            {/* ── MARGIN_COLUMNS ── today's basket margin per config, auto-fetched */}
            {th("margin", "Margin", "right")}
            {th("gross", "Gross", "right")}
            {th("charges", "Charges", "right")}
            {th("net", "Net", "right")}
            {withTax && th("netAfterTax", "Net after tax", "right")}   {/* ── COMPARE_NET_AFTER_TAX_20260924 ── */}
            {th("winRate", "Win%", "right")}
            {th("trades", "Trades", "right")}
            {th("maxDD", "Max DD", "right")}
            <th style={{ padding: "4px 9px", borderBottom: line, textAlign: "right", whiteSpace: "nowrap" }}>
              <button type="button" data-testid="settings-all" onClick={() => { setAllOpen((v) => !v); setOpenRows(new Set()); }}
                style={{ border: "none", background: "transparent", cursor: "pointer", color: c.primary, fontSize: 12, fontWeight: 600, padding: 0 }}>
                {allOpen ? "Only what differs" : "Show the main settings"}
              </button>
            </th>
          </tr>
          {/* ── HEADER_FILTERS ── threshold row: ">30", "<4L", ">=30L", "=37";
              plain number means >=; L/Cr suffixes supported */}
          <tr>
            {none("tick")}{none("star")}   {/* ── RUN_FAVOURITES_20260830 ── ★ column */}
            {filterCell("params", "settings, e.g. sl % 30 & lots 10", "left", 3)}
            {filterCell("margin", "e.g. <10L")}
            {filterCell("gross", "e.g. >30L")}
            {filterCell("charges", "e.g. <6L")}
            {filterCell("net", "e.g. >30L")}
            {withTax && filterCell("netAfterTax", "e.g. >25L")}
            {filterCell("winRate", ">30")}
            {filterCell("trades", ">1000")}
            {filterCell("maxDD", "e.g. <4L")}
            {none("actions")}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const s = r.summary || {};
            const isSel = selected.has(r.run_id);
            const bg = isSel ? c.primaryBg : i % 2 ? c.bg.secondary : c.bg.primary;
            const name = STRAT_LABEL[r.strategy_id] || r.strategy_id;
            const open = allOpen !== openRows.has(r.run_id);
            const d = diffs.get(r.run_id);
            const tax = withTax ? netAfterTaxOf(s) : null;

            return (
              <React.Fragment key={r.run_id}>
              <tr data-run={r.run_id} style={{ background: bg, borderTop: `1px solid ${c.border.dark}` }}>
                <td style={{ ...cell, textAlign: "center" }}>
                  <input type="checkbox" checked={isSel} onChange={() => toggleSelect(r.run_id)} />
                </td>
                {/* ── RUN_FAVOURITES_20260830 ── star toggle */}
                <td style={{ ...cell, padding: "8px 4px 2px", textAlign: "center" }}>
                  <button title={r.favourite ? "Unmark favourite" : "Mark favourite"}
                    onClick={() => onMeta?.(r.run_id, { favourite: !r.favourite })}
                    style={{ border: "none", background: "transparent", cursor: "pointer", fontSize: 15, lineHeight: 1,
                      color: r.favourite ? c.warning : c.text.muted }}>
                    {r.favourite ? "★" : "☆"}
                  </button>
                </td>
                <td style={{ ...cell, fontWeight: 700 }}>{name}</td>
                <td style={{ ...cell, fontSize: 12, color: c.text.tertiary }}>{fmtStamp(r.created_at)}
                  {r.status && r.status !== "done" && <span style={{ fontWeight: 700, color: STATUS_COLOR(c, r.status) }}> {r.status}</span>}</td>
                <td style={{ ...cell, fontSize: 12, color: c.text.tertiary }}>{fmtDay(r.date_from, { weekday: false })} → {fmtDay(r.date_to, { weekday: false })}
                  {/* ── AUDIT_FIXES_20261224 ── (DEF-248) the run may have been stopped half-way */}
                  {r.ends_early && <div style={{ fontSize: 11, fontWeight: 600, color: c.warning, marginTop: 2 }}>last trade {r.ends_early}</div>}</td>
                <td style={{ ...num, color: c.text.secondary }}
                  title="Today's Zerodha basket margin for this run's caps × lots (identical configs share one quote). 'plan' = snapshot × 1.25–1.4 — the intraday funding band to hold against adverse drift, SPAN refiles and MTM drag; a stated heuristic, not an exchange figure.">
                  {marginCell(r)}
                </td>
                {/* ── GROSS_CHARGES ── gross (signed) + charges (always debit) + net */}
                <td style={{ ...num, ...pnlStyle(s.gross_pnl) }}>{fmtMoney(s.gross_pnl)}</td>
                <td style={{ ...num, color: c.loss }}>{s.total_charges != null ? fmtMoney(-Math.abs(s.total_charges)) : "—"}</td>
                <td style={{ ...num, fontWeight: 700, ...pnlStyle(s.net_pnl) }}>{fmtMoney(s.net_pnl)}</td>
                {/* ── COMPARE_NET_AFTER_TAX_20260924 ── net − FY tax withdrawn − tax due; — when the run had no tax */}
                {withTax && (tax == null
                  ? <td style={{ ...num, color: c.text.muted }}>—</td>
                  : <td style={{ ...num, fontWeight: 600, ...pnlStyle(tax) }}
                      title={`tax withdrawn ${fmtInr(Number(s.lot_comp_tax_paid) || 0)}${Number(s.lot_comp_tax_accrued) > 0 ? ` · due ${fmtInr(Number(s.lot_comp_tax_accrued))}` : ""}`}>{fmtMoney(tax)}</td>)}
                <td style={{ ...num, color: c.text.secondary }}>{s.win_rate != null ? `${s.win_rate.toFixed(0)}%` : "—"}</td>
                <td style={num}>{s.total_trades ?? "—"}</td>
                <td style={{ ...num, color: c.loss }}>{s.max_drawdown != null ? fmtInr(s.max_drawdown) : "—"}</td>
                <td style={{ ...cell, textAlign: "right" }}>
                  {onDownload && (   /* ── RUN_CSV_DOWNLOAD_20261016 ── */
                    <button title="Download this run's CSV" disabled={dlBusy}
                      onClick={() => onDownload(r.run_id)}
                      style={{ border: "none", background: "transparent", cursor: dlBusy ? "default" : "pointer", color: c.text.secondary, fontSize: 12, fontWeight: 600, marginRight: 8 }}>
                      ⬇ CSV
                    </button>
                  )}
                  <button title="Open in results"
                    onClick={() => onOpenRun?.(r.run_id)}
                    style={{ border: "none", background: "transparent", cursor: "pointer", color: c.primary, fontSize: 12, fontWeight: 600, marginRight: 8 }}>
                    Open
                  </button>
                  <button title="Delete run"
                    onClick={() => onDelete(r.run_id)}
                    style={{ border: "none", background: "transparent", cursor: "pointer", color: c.loss, fontSize: 13 }}>
                    🗑
                  </button>
                </td>
              </tr>
              {/* maxWidth 0: a long line is cut at the table's width and never makes the table wider */}
              <tr data-testid="run-settings" style={{ background: bg }}>
                <td colSpan={2} />
                <td colSpan={cols - 2} style={{ padding: "0 9px 8px", maxWidth: 0 }}>
                  <div style={{ display: "flex", gap: 16, alignItems: "baseline" }}>
                    <button type="button" title={open ? "Show only what differs" : "Show the main settings of this run"} onClick={() => flip(r.run_id)}
                      style={{ flex: "0 1 auto", minWidth: 0, padding: 0, border: "none", background: "transparent", cursor: "pointer", textAlign: "left", font: "inherit",
                        fontSize: 12, lineHeight: 1.55, color: c.text.secondary, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: open ? "normal" : "nowrap" }}>
                      <span style={{ color: c.text.muted }}>{open ? "▾ " : "▸ "}</span>
                      {open ? partsText(paramParts(r)) || "—" : diffWords(d, r, name)}
                    </button>
                    {/* ── RUN_FAVOURITES_20260830 ── inline note editor */}
                    <div style={{ flex: "1 0 auto", maxWidth: "45%", minWidth: 0 }}>
                      <RunNote value={r.note} c={c} onSave={(note) => onMeta?.(r.run_id, { note })} />
                    </div>
                  </div>
                </td>
              </tr>
              </React.Fragment>
            );
          })}
        </tbody>
      </table>
    </Card>
  );
}

/* ============================================================================
   COMPARE VIEW — side-by-side params + exhaustive KPIs with best/worst
   highlighting and delta-vs-baseline, plus overlaid equity curves.
   ========================================================================== */
function CompareView({
  runs, detail, detailLoading, c, spacing, typography, pnlStyle,
  Card, fmtInr, EquityCurve, KPI_DEFS, PARAM_DEFS, STRAT_LABEL, onOpenRun,
}) {
  const [baselineIdx, setBaselineIdx] = useState(0);
  const [allParams, setAllParams] = useState(false);   // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 27) settings that are the same in every column stay folded
  const wrapRef = useRef(null);
  const [w, setW] = useState(760);
  useEffect(() => {
    if (!wrapRef.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(320, e.contentRect.width - 32)));
    ro.observe(wrapRef.current);
    setW(Math.max(320, wrapRef.current.offsetWidth - 32));
    return () => ro.disconnect();
  }, []);
  // ── Column (metric) picker state — persisted in localStorage ──   ── UI_ONE_LOOK_20261225 ── above the early return: below it, the page broke when the second run was ticked
  const [selectedKeys, setSelectedKeys] = useState(() => loadSelectedKeys(KPI_DEFS));
  const [pickerOpen, setPickerOpen] = useState(false);
  useEffect(() => { saveSelectedKeys(selectedKeys); }, [selectedKeys]);

  if (runs.length < 2) {
    return <Card elevated style={{ padding: 32, textAlign: "center", color: c.text.muted, fontSize: 13 }}>Select at least two runs to compare.</Card>;
  }

  const cols = runs.map((r) => ({
    run: r,
    d: detail[r.run_id],
    loading: detailLoading[r.run_id],
  }));

  // ── UI_ONE_LOOK_20261225 ── what differs between these runs, in the heads, the legend and the list of settings
  const diffs = diffsOf(runs);
  // the names and the rule of the list and the report: a setting counts when it differs between runs of one strategy
  const { keys, flat } = differing(forDiff(runs));
  const rowOf = (k) => ({ key: k, label: keyWords(k), vals: cols.map(({ run: r }) => (k in flat.get(r.run_id) || keys.get(runGroup(r)).includes(k) ? valueWords(k, flat.get(r.run_id)[k]) : null)) });
  const differ = [...new Set([...keys.values()].flat())].map(rowOf);
  const shownParams = allParams ? [...new Set([...flat.values()].flatMap((f) => Object.keys(f)))].sort().map(rowOf) : differ;

  // Per-KPI: compute each run's raw value, find best (by dir), format + delta.
  const valueFor = (def, col) => def.get(col.d?.metrics, col.run.summary, col.run);   // ── MARGIN_COLUMNS ── run passed for config-derived defs

  const colHead = (col, idx) => {
    const r = col.run;
    const isBase = idx === baselineIdx;
    return (
      <th key={r.run_id} style={{ padding: "10px 12px", textAlign: "right", minWidth: 150, verticalAlign: "bottom",
        borderBottom: `2px solid ${c.border.light}`, background: isBase ? c.primaryBg : "transparent" }}>
        <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 4 }}>
          <span style={{ fontSize: 13, fontWeight: 700, color: c.text.primary }}>{STRAT_LABEL[r.strategy_id] || r.strategy_id}</span>
          <span style={{ fontSize: 11, ...typography.mono, color: c.text.muted }}>{r.run_id.slice(0, 8)}</span>
          <span style={{ fontSize: 11, fontWeight: 500, color: c.text.tertiary, whiteSpace: "nowrap" }}>{fmtDay(r.date_from, { weekday: false })} → {fmtDay(r.date_to, { weekday: false })}</span>
          {/* ── UI_ONE_LOOK_20261225 ── at most three lines; the settings stand in the list below */}
          {diffs.get(r.run_id)?.state !== "only" && (
            <span title={partsText(paramParts(r))} style={{ fontSize: 11, fontWeight: 500, color: c.text.muted, maxWidth: 220, textAlign: "right", lineHeight: 1.35,
              display: "-webkit-box", WebkitBoxOrient: "vertical", WebkitLineClamp: 3, overflow: "hidden" }}>{diffWords(diffs.get(r.run_id), r, STRAT_LABEL[r.strategy_id] || r.strategy_id)}</span>
          )}
          <div style={{ display: "flex", gap: 6, marginTop: 2 }}>
            <button onClick={() => setBaselineIdx(idx)}
              style={{ border: "none", background: "transparent", cursor: "pointer",
                fontSize: 11, fontWeight: 700, color: isBase ? c.primary : c.text.muted }}>
              {isBase ? "● baseline" : "set baseline"}
            </button>
            <button onClick={() => onOpenRun?.(r.run_id)}
              style={{ border: "none", background: "transparent", cursor: "pointer", fontSize: 11, fontWeight: 700, color: c.primary }}>open</button>
          </div>
        </div>
      </th>
    );
  };

  const anyLoading = cols.some((col) => col.loading || !col.d);

  const toggleKey = (key) =>
    setSelectedKeys((prev) => {
      const next = new Set(prev);
      next.has(key) ? next.delete(key) : next.add(key);
      return next;
    });
  const setAll = (on) =>
    setSelectedKeys(on ? new Set(KPI_DEFS.map((d) => d.key)) : new Set());
  const resetDefaults = () =>
    setSelectedKeys(new Set(KPI_DEFS.filter((d) => d.def).map((d) => d.key)));

  // group KPIs by their `group` for sectioned rows (all defs, for the picker)
  const groups = [];
  const seen = {};
  KPI_DEFS.forEach((def) => {
    if (!seen[def.group]) { seen[def.group] = []; groups.push([def.group, seen[def.group]]); }
    seen[def.group].push(def);
  });

  // Only the groups/defs the user has enabled (drives the rendered matrix).
  const visibleGroups = groups
    .map(([group, defs]) => [group, defs.filter((d) => selectedKeys.has(d.key))])
    .filter(([, defs]) => defs.length > 0);

  // ── Download the comparison as CSV (params + visible KPIs, one col per run) ──
  const downloadComparisonCsv = () => {
    const esc = (v) => {
      if (v == null) return "";
      const s = String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [];
    // header row: Metric, then one column per run (strategy + short id)
    lines.push(["Metric", ...cols.map((col) => `${STRAT_LABEL[col.run.strategy_id] || col.run.strategy_id} ${col.run.run_id.slice(0, 8)}`)].map(esc).join(","));
    lines.push(["run_id", ...cols.map((col) => col.run.run_id)].map(esc).join(","));
    lines.push(["period", ...cols.map((col) => `${col.run.date_from} to ${col.run.date_to}`)].map(esc).join(","));
    lines.push(["params", ...cols.map((col) => paramSummary(col.run))].map(esc).join(","));
    lines.push("");
    // params section (raw values)
    lines.push("PARAMETERS");
    PARAM_DEFS.forEach((p) => {
      const vals = cols.map((col) => p.get(col.run));
      if (vals.every((v) => v == null || v === "")) return;
      lines.push([p.label, ...vals.map((v) => (v == null ? "" : v))].map(esc).join(","));
    });
    lines.push("");
    // visible KPI sections (raw numeric values, not formatted, for spreadsheet use)
    visibleGroups.forEach(([group, defs]) => {
      lines.push(group.toUpperCase());
      defs.forEach((def) => {
        const vals = cols.map((col) => def.get(col.d?.metrics, col.run.summary, col.run));
        lines.push([def.label, ...vals.map((v) => (v == null || v === Infinity ? "" : v))].map(esc).join(","));
      });
      lines.push("");
    });
    const csv = lines.join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
    const a = document.createElement("a");
    a.href = url;
    a.download = `backtest_comparison_${cols.length}runs_${stamp}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const fmtDelta = (def, v, base) => {
    if (v == null || base == null || def.dir === 0) return null;
    const diff = v - base;
    if (!isFinite(diff) || diff === 0) return null;
    const better = def.dir > 0 ? diff > 0 : diff < 0;
    const arrow = diff > 0 ? "▲" : "▼";
    return { text: `${arrow} ${def.fmt(Math.abs(diff))}`, color: better ? c.profit : c.loss };
  };

  return (
    <div ref={wrapRef}>
      {/* ── COLUMN (metric) PICKER ── */}
      <Card elevated style={{ padding: spacing.md, marginBottom: spacing.lg }}>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap" }}>
          <button
            onClick={() => setPickerOpen((v) => !v)}
            style={{ padding: "6px 12px", borderRadius: 6, border: `1px solid ${c.border.light}`,
              background: c.bg.secondary, color: c.text.primary, cursor: "pointer", fontSize: 12, fontWeight: 600 }}>
            {pickerOpen ? "▾ Metrics" : "▸ Metrics"} ({selectedKeys.size})
          </button>
          <span style={{ fontSize: 11, color: c.text.muted }}>
            Pick which rows to show. Choice is remembered.
          </span>
          <div style={{ marginLeft: "auto", display: "flex", gap: 6 }}>
            <button onClick={downloadComparisonCsv} title="Download the comparison matrix as CSV"
              style={{ padding: "5px 10px", borderRadius: 6, border: "none", cursor: "pointer", fontSize: 11, fontWeight: 600, background: c.primary, color: c.onPrimary }}>↓ CSV</button>
            <button onClick={resetDefaults} style={{ padding: "5px 10px", borderRadius: 6, border: "none", cursor: "pointer", fontSize: 11, fontWeight: 600, background: c.bg.tertiary, color: c.text.primary }}>Defaults</button>
            <button onClick={() => setAll(true)} style={{ padding: "5px 10px", borderRadius: 6, border: "none", cursor: "pointer", fontSize: 11, fontWeight: 600, background: c.bg.tertiary, color: c.text.primary }}>All</button>
            <button onClick={() => setAll(false)} style={{ padding: "5px 10px", borderRadius: 6, border: "none", cursor: "pointer", fontSize: 11, fontWeight: 600, background: c.bg.tertiary, color: c.text.primary }}>None</button>
          </div>
        </div>
        {pickerOpen && (
          <div style={{ marginTop: spacing.md, display: "flex", flexDirection: "column", gap: spacing.md }}>
            {groups.map(([group, defs]) => (
              <div key={group}>
                <div style={{ fontSize: 10, fontWeight: 800, letterSpacing: 0.5, textTransform: "uppercase", color: c.text.muted, marginBottom: 6 }}>{group}</div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {defs.map((d) => {
                    const on = selectedKeys.has(d.key);
                    return (
                      <button key={d.key} onClick={() => toggleKey(d.key)}
                        style={{ padding: "4px 10px", borderRadius: 14, cursor: "pointer", fontSize: 11, fontWeight: 600,
                          border: `1px solid ${on ? c.primary : c.border.light}`,
                          background: on ? c.primaryBg : c.bg.secondary,
                          color: on ? c.primary : c.text.muted }}>
                        {on ? "✓ " : ""}{d.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* equity overlay */}
      <Card elevated style={{ padding: 16, marginBottom: spacing.lg }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <span style={{ fontSize: 14, fontWeight: 600 }}>Equity curves (overlay)</span>
          <span style={{ fontSize: 11, color: c.text.muted }}>net cumulative P&L per run</span>
        </div>
        {anyLoading ? (
          <div style={{ padding: "48px 0", textAlign: "center", color: c.text.muted, fontSize: 13 }}>Loading run trades…</div>
        ) : (
          <EquityOverlay cols={cols} width={w} height={260} c={c} fmtInr={fmtInr} STRAT_LABEL={STRAT_LABEL} diffs={diffs} />
        )}
      </Card>

      {/* params + KPI matrix (scrolls vertically; header stays put) */}
      <Card style={{ overflow: "auto", maxHeight: "70vh" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
          <thead style={{ background: c.bg.tertiary, position: "sticky", top: 0, zIndex: 1 }}>
            <tr>
              <th style={{ padding: "10px 12px", textAlign: "left", ...typography.label, color: c.text.muted, borderBottom: `2px solid ${c.border.light}`, background: c.bg.tertiary }}>Metric</th>
              {cols.map((col, idx) => colHead(col, idx))}
            </tr>
          </thead>
          <tbody>
            {/* PARAMS section */}
            {/* ── UI_ONE_LOOK_20261225 ── only what differs; the rest on demand */}
            <SectionRow span={cols.length + 1} c={c} label={allParams ? "All settings" : differ.length ? `Settings that differ: ${differ.length}` : keys.size > 1 ? "Settings: every strategy has its own" : "Settings: nothing differs"}
              more={(
                <button type="button" data-testid="params-all" onClick={() => setAllParams((v) => !v)}
                  style={{ border: "none", background: "transparent", cursor: "pointer", color: c.primary, fontSize: 12, fontWeight: 600, padding: 0, marginLeft: 12, textTransform: "none", letterSpacing: 0 }}>
                  {allParams ? "Only what differs" : "Show all settings"}
                </button>
              )} />
            {shownParams.map(({ key, label, vals }) => {
              return (
                <tr key={key} style={{ borderTop: `1px solid ${c.border.dark}` }}>
                  <td style={{ padding: "7px 12px", color: c.text.secondary, fontWeight: 600 }}>{label}</td>
                  {vals.map((v, idx) => {
                    const base = vals[baselineIdx];
                    const diff = idx !== baselineIdx && v !== base;
                    return (
                      <td key={idx} style={{ padding: "7px 12px", textAlign: "right", ...typography.mono,
                        color: diff ? c.text.primary : c.text.muted,
                        fontWeight: diff ? 700 : 400,
                        background: idx === baselineIdx ? c.primaryBg : "transparent" }}>
                        {v == null || v === "" ? "—" : String(v)}
                      </td>
                    );
                  })}
                </tr>
              );
            })}

            {/* KPI sections — only the user-enabled metrics */}
            {visibleGroups.map(([group, defs]) => (
              <React.Fragment key={group}>
                <SectionRow label={group} span={cols.length + 1} c={c} />
                {defs.map((def) => {
                  const raw = cols.map((col) => valueFor(def, col));
                  const nums = raw.filter((v) => typeof v === "number" && isFinite(v));
                  let bestVal = null;
                  if (def.dir !== 0 && nums.length) bestVal = def.dir > 0 ? Math.max(...nums) : Math.min(...nums);
                  const base = raw[baselineIdx];
                  return (
                    <tr key={def.key} style={{ borderTop: `1px solid ${c.border.dark}` }}>
                      <td style={{ padding: "7px 12px", color: c.text.secondary, fontWeight: 600 }}>{def.label}</td>
                      {raw.map((v, idx) => {
                        const isBest = def.dir !== 0 && v != null && v === bestVal && nums.length > 1;
                        const delta = idx !== baselineIdx ? fmtDelta(def, v, base) : null;
                        return (
                          <td key={idx} style={{ padding: "7px 12px", textAlign: "right", whiteSpace: "nowrap", ...typography.mono,
                            background: idx === baselineIdx ? c.primaryBg : isBest ? c.successBg : "transparent" }}>
                            <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end" }}>
                              <span style={{ fontWeight: isBest ? 800 : 600,
                                color: isBest ? c.profit : c.text.primary }}>{def.fmt(v)}</span>
                              {delta && <span style={{ fontSize: 11, color: delta.color }}>{delta.text}</span>}
                            </div>
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </React.Fragment>
            ))}

            {/* Exit-reason mini-matrix (net per reason, if metrics present) */}
            <ExitReasonRows cols={cols} c={c} typography={typography} fmtInr={fmtInr} baselineIdx={baselineIdx} />

            {/* ── COND_MATRIX ── Entry-condition mini-matrix (HA runs). Same
                shape as exit reasons: net · trades · win% per condition per
                run — the direct read-out for the condition-isolation workflow
                (queue C1/C2/C3/all → compare here). */}
            <EntryConditionRows cols={cols} c={c} typography={typography} fmtInr={fmtInr} baselineIdx={baselineIdx} />
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function SectionRow({ label, span, c, more = null }) {
  return (
    <tr>
      <td colSpan={span} style={{ padding: "8px 12px", background: c.bg.secondary,
        fontSize: 11, fontWeight: 800, letterSpacing: 0.5, textTransform: "uppercase", color: c.text.muted,
        borderTop: `2px solid ${c.border.light}` }}>{label}{more}</td>
    </tr>
  );
}

function ExitReasonRows({ cols, c, typography, fmtInr, baselineIdx }) {
  // union of exit reasons across runs
  const reasons = new Set();
  cols.forEach((col) => (col.d?.metrics?.exitReasons || []).forEach((er) => reasons.add(er.reason)));
  if (!reasons.size) return null;
  const reasonList = [...reasons].sort();
  const lookup = (col, reason) => (col.d?.metrics?.exitReasons || []).find((er) => er.reason === reason);
  return (
    <>
      <SectionRow label="Exit reasons (net · trades · win%)" span={cols.length + 1} c={c} />
      {reasonList.map((reason) => (
        <tr key={reason} style={{ borderTop: `1px solid ${c.border.dark}` }}>
          <td style={{ padding: "7px 12px", color: c.text.secondary, fontWeight: 600 }}>{reason}</td>
          {cols.map((col, idx) => {
            const er = lookup(col, reason);
            return (
              <td key={idx} style={{ padding: "7px 12px", textAlign: "right", ...typography.mono,
                background: idx === baselineIdx ? c.primaryBg : "transparent" }}>
                {er ? (
                  <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end" }}>
                    <span style={{ color: er.pnl >= 0 ? c.profit : c.loss, fontWeight: 700, whiteSpace: "nowrap" }}>{fmtMoney(er.pnl)}</span>
                    <span style={{ fontSize: 11, color: c.text.muted, whiteSpace: "nowrap" }}>
                      {er.trades}t · {er.trades ? Math.round((er.wins / er.trades) * 100) : 0}%
                    </span>
                  </div>
                ) : <span style={{ color: c.text.muted }}>—</span>}
              </td>
            );
          })}
        </tr>
      ))}
    </>
  );
}

/* ── COND_MATRIX BEGIN ── per-entry-condition rows for HA_V1 / HA_SELL runs.
   Reads metrics.entryConditions (computed in Backtest.jsx's computeMetrics
   from each trade's `condition` field). Renders nothing for non-HA runs. */
function EntryConditionRows({ cols, c, typography, fmtInr, baselineIdx }) {
  const conds = new Set();
  cols.forEach((col) => (col.d?.metrics?.entryConditions || []).forEach((ec) => conds.add(ec.reason)));
  if (!conds.size) return null;
  const condList = [...conds].sort();
  const lookup = (col, cond) => (col.d?.metrics?.entryConditions || []).find((ec) => ec.reason === cond);
  return (
    <>
      <SectionRow label="Entry conditions (net · trades · win%)" span={cols.length + 1} c={c} />
      {condList.map((cond) => (
        <tr key={cond} style={{ borderTop: `1px solid ${c.border.dark}` }}>
          <td style={{ padding: "7px 12px", color: c.text.secondary, fontWeight: 600 }}>{cond}</td>
          {cols.map((col, idx) => {
            const ec = lookup(col, cond);
            return (
              <td key={idx} style={{ padding: "7px 12px", textAlign: "right", ...typography.mono,
                background: idx === baselineIdx ? c.primaryBg : "transparent" }}>
                {ec ? (
                  <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end" }}>
                    <span style={{ color: ec.pnl >= 0 ? c.profit : c.loss, fontWeight: 700, whiteSpace: "nowrap" }}>{fmtMoney(ec.pnl)}</span>
                    <span style={{ fontSize: 11, color: c.text.muted, whiteSpace: "nowrap" }}>
                      {ec.trades}t · {ec.trades ? Math.round((ec.wins / ec.trades) * 100) : 0}%
                    </span>
                  </div>
                ) : <span style={{ color: c.text.muted }}>—</span>}
              </td>
            );
          })}
        </tr>
      ))}
    </>
  );
}
/* ── COND_MATRIX END ── */

/* ── overlaid equity curves (multi-series, net cumulative) ── */
function EquityOverlay({ cols, width, height, c, fmtInr, STRAT_LABEL, diffs }) {
  const series = cols
    .map((col, i) => {
      const eq = col.d?.metrics?.equityCurve;
      if (!eq || eq.length < 2) return null;
      return { idx: i, run: col.run, points: eq.map((p) => p.value) };
    })
    .filter(Boolean);

  if (!series.length) {
    return <div style={{ padding: "40px 0", textAlign: "center", color: c.text.muted, fontSize: 13 }}>No closed trades to chart</div>;
  }

  const PAL = [c.primary, "#f97316", "#a855f7", "#14b8a6", "#ec4899", "#b59b1f", "#64748b"];   // ── UI_ONE_LOOK_20261225 ── no curve in the green or red of a profit or loss
  const P = { top: 16, right: 16, bottom: 24, left: 76 };
  const W = width - P.left - P.right;
  const H = height - P.top - P.bottom;
  const maxLen = Math.max(...series.map((s) => s.points.length));
  const allVals = series.flatMap((s) => s.points).concat([0]);
  const minV = Math.min(...allVals), maxV = Math.max(...allVals);
  const range = (maxV - minV) || 1;
  const px = (i, len) => P.left + (len <= 1 ? 0 : (i / (len - 1)) * W);
  const py = (v) => P.top + H - ((v - minV) / range) * H;
  const y0 = py(0);
  const ticks = Array.from({ length: 5 }, (_, i) => minV + (range / 4) * i);

  return (
    <div>
      <svg width={width} height={height} style={{ display: "block", overflow: "visible" }}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={P.left} y1={py(t)} x2={P.left + W} y2={py(t)} stroke={c.border.dark} strokeWidth={0.5} />
            <text x={P.left - 6} y={py(t) + 4} textAnchor="end" fontSize={9} fill={c.text.muted} fontFamily="monospace">
              {fmtMoney(t, { sign: false })}
            </text>
          </g>
        ))}
        {minV < 0 && maxV > 0 && (
          <line x1={P.left} y1={y0} x2={P.left + W} y2={y0} stroke={c.text.muted} strokeWidth={1} strokeDasharray="4 3" opacity={0.5} />
        )}
        {series.map((s) => {
          const color = PAL[s.idx % PAL.length];
          const d = s.points.map((v, i) => `${i === 0 ? "M" : "L"} ${px(i, s.points.length).toFixed(1)} ${py(v).toFixed(1)}`).join(" ");
          return <path key={s.run.run_id} d={d} fill="none" stroke={color} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" opacity={0.9} />;
        })}
      </svg>
      {/* legend — strategy, short id, params, end P&L */}
      <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
        {series.map((s) => {
          const color = PAL[s.idx % PAL.length];
          const end = s.points[s.points.length - 1];
          const summary = diffWords(diffs.get(s.run.run_id), s.run, STRAT_LABEL[s.run.strategy_id] || s.run.strategy_id);   // ── UI_ONE_LOOK_20261225 ──
          return (
            <div key={s.run.run_id} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 11 }}>
              <span style={{ width: 14, height: 3, background: color, borderRadius: 2, flexShrink: 0 }} />
              <span style={{ color: c.text.secondary, fontWeight: 700, whiteSpace: "nowrap" }}>
                {STRAT_LABEL[s.run.strategy_id] || s.run.strategy_id} {s.run.run_id.slice(0, 6)}
              </span>
              <span style={{ color: c.text.muted, fontSize: 11, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {summary || "—"}
              </span>
              <span style={{ fontFamily: "monospace", color: end >= 0 ? c.profit : c.loss, marginLeft: "auto", flexShrink: 0, fontWeight: 700 }}>
                {fmtMoney(end)}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}