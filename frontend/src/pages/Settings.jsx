import { Fragment, useEffect, useRef, useState } from "react";   // ── SETTINGS_OTHERS_20261117 ── useRef
import { loadStrategySettings, saveStrategyConfig } from "../api";   // ── AUDIT_FIXES_20261224 ── loadStrategySettings
import { useStrategyVisibility, refreshStrategyVisibility, splitOthers } from "../hooks/useStrategyVisibility";   // ── LVB_SETTINGS_20261117 ── ── SETTINGS_OTHERS_20261117 ── splitOthers
import { DotCluster, Chevron, Collapse } from "../components/OthersGroup";   // ── SETTINGS_OTHERS_20261117 ──
import { colors, spacing, typography, alpha } from "../tokens";   // ── THEME_PHASE1_20260831 ── alpha()
import { useIsMobile } from "../hooks/useIsMobile";
import AppSettingsSection from "../components/AppSettingsSection";
import { useEntitlements } from "../hooks/useEntitlements";
import AccountSelector from "../components/AccountSelector"; // ACC2
import SettingsLoadFailed from "../components/SettingsLoadFailed";   // ── AUDIT_FIXES_20261224 ── (DEF-256)
import PaperLotsSection, { adminPaperRows, isPaperLive } from "../components/PaperLotsSection";   // ── PAPER_LOTS_20261030 ──
// ── UI_MASK ── non-admin licenses get the lots-only settings surface
import LotsOnlySettings from "./LotsOnlySettings";
import { useLiveConfirm } from "../components/LiveConfirm";   // ── LIVE_CONFIRM_20261224 ── (TD-340)
// ── UI_ROLES_20261215 ── the Debug button (components/DebugPanel) is no longer shown — unused
// ── CAS_2026 ── single source of truth for session boundaries
import { MARKET_START_HM, FNO_END_HM } from "../marketSession";

/* ─────────────────────────────────────────────
   Settings-specific token aliases
───────────────────────────────────────────── */

const settingsSpacing = { ...spacing, xxl: 28 };

const label = {
  fontSize: 10, fontWeight: 500, letterSpacing: "0.5px",
  textTransform: "uppercase", color: colors.text.muted,
};

/* ─────────────────────────────────────────────
   Strategy accent colours — MUST match the Dashboard
   StrategyHost META map so the colour code is identical
   across both pages. APP is a settings-only item and
   gets a neutral grey so it stays visually distinct.
───────────────────────────────────────────── */

const STRATEGY_ACCENT = {
  SCALP_V1: colors.warning ?? "#f59e0b",
  SCALP_V3: "#ec4899",
  SCALP_V5: "#06b6d4",
  BB_V1:    colors.primary ?? "#3b82f6",
  BB_V2:    "#3b82f6",
  HA_V1:    "#14b8a6",
  IC_V1:    "#14b8a6",   // ── IC_SPLIT ──
  IC_V2:    "#6366f1",   // ── IC_SPLIT ── was "IC_V1"
  IC_V4:    "#0ea5e9",   // ── IC4_ICEFIELD_20261211 ──
  // ── SETTINGS_OTHERS_20261117 ── the rest get the Dashboard's accents (StrategyHost META), so the
  // rail and the Others dot cluster are not a row of identical blue
  TMA_V1:   "#8b5cf6",
  TMA_V2:   "#c084fc",
  VET_V1:   "#34d399",
  ORB_V1:   "#f59e0b",
  EMC_V1:   "#e11d48",
  BRK_V1:   "#fb923c",
  TSG_V1:   "#d946ef",
  APP:      colors.text.muted,
};

/* ─────────────────────────────────────────────
   Layout helpers
───────────────────────────────────────────── */

/* ─────────────────────────────────────────────
   Default configs
───────────────────────────────────────────── */

const DEFAULT_SCALP_CONFIG = {
  trade_execution_mode: "PAPER",
  min_sl_points:     0,
  max_sl_points:     0,
  risk_max_sl_points: 0,
  risk_reward_ratio: 1,
  risk_reward_ratio: 1,
  max_loss:   0,
  max_profit: 0,
  // ── CAS_2026 ── fallback defaults only (real values come from the backend
  // via getStrategyConfig). NFO closes 15:40 from 2026-08-03.
  session: {
    primary:   { start: MARKET_START_HM, end: FNO_END_HM },
    secondary: { enabled: false, start: MARKET_START_HM, end: FNO_END_HM },
  },
  option_premium: { min: 0, max: 0 },
  quantity:       { lots: 1, lot_size: 65 },
};

const DEFAULT_BB_CONFIG = {
  trade_execution_mode: "PAPER",
  sl_pct:               20,
  tp_pct:               100,
  lots:                 1,
  multiple_targets:     false,
  tp1_pct:              50,
  tp2_pct:              100,
  lots_leg1:            1,
  lots_leg2:            1,
  trailing_sl:          false,
  max_premium:          200,
  max_trades_per_side:  2,
  auto_square_off_time: "15:15",
  session_start:        "09:15",
  session_end:          "15:15",
  st_exit_gap:          20,
  max_loss:   0,
  max_profit: 0,
};

const DEFAULT_BB_V2_CONFIG = {
  trade_execution_mode: "PAPER",
  sl_pct:               20,
  tp_pct:               100,
  max_premium:          300,
  max_trades_per_side:  10,
  ce_lots:              1,
  pe_lots:              1,
  auto_square_off_time: "15:15",
  session_start:        "09:15",
  session_end:          "15:15",
  max_loss:   0,
  max_profit: 0,
};

const DEFAULT_HA_CONFIG = {
  trade_execution_mode: "PAPER",
  risk_reward_ratio:    2.0,
  min_sl_points:        0,
  max_loss:   0,
  max_profit: 0,
  target_override:      { enabled: false, points: 0 },
  option_premium:       { min: 50, max: 300 },
  quantity:             { lots: 1, lot_size: 65 },
  max_trades_per_side:  10,
  // ── HA_COND_FILTER ── enabled entry conditions (subset of COND1/2/3).
  // The load path deep-merges DEFAULT_HA_CONFIG under the stored config, so
  // existing saved configs auto-backfill to ALL at load — matching the
  // backend's fail-open default.
  entry_conditions:     ["COND1", "COND2", "COND3"],
  trade_side_mode:      "BOTH",
  session: {
    primary:   { start: "09:15", end: "15:20" },
    secondary: { enabled: false, start: "09:15", end: "15:20" },
  },
};

// ── TMA_V1 BEGIN ──
// "HH:MM" → minutes-since-midnight, for the entry-window validity warning
// (mirrors the backend's hm_to_min; bad input sorts as -1 so it warns).
function hmToMinUI(v) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(v || "").trim());
  if (!m) return -1;
  return Number(m[1]) * 60 + Number(m[2]);
}

// Mirrors the backend default in strategy_loader (frozen 2026-07-19 spec).
const DEFAULT_TMA_CONFIG = {
  trade_execution_mode: "PAPER",
  trade_mode: "INTRADAY",
  cut_neg_mtm_eod: false,
  session_start: "09:15",
  session_end: "15:00",
  exit_time: "15:25",
  wing_mode: "real_fallback",
  margin_guard: true,
  quantity: { lot_size: 65 },
  c1: {
    sell: { premium_max: 100, lots: 1, sl_pct: 30, tp_pct: 50, sl_unit: "PCT", tp_unit: "PCT" },
    buy:  { premium_max: 3, lots: 1 },
    max_trades_per_day: 0,
  },
};
// ── TMA_V1 END ──

// ── TMA_V2 BEGIN ──
// Mirrors the backend default in strategy_loader (frozen study 2026-08-19).
// The LOCKED study params (xover_exit_ref 55, ema144_slope_gate, the
// always-on crossover exit, SELL-only execution) are deliberately NOT in
// this object and NOT rendered: they are backend config keys only, so the
// UI can never drift them. max_extension_pct IS user-facing.
const DEFAULT_TMA2_CONFIG = {
  trade_execution_mode: "PAPER",
  trade_mode: "POSITIONAL",
  cut_neg_mtm_eod: true,   // ── TMA2_CUT_DEFAULT_20261215 ── carry winners, cut losers (Bible Ed 1)
  session_start: "09:15",
  session_end: "15:10",   // ── TMA2_DEFAULTS_TR_20261211 ── Bible Ed 1 setup is the default (was 15:00, TP ₹10, hedge ₹5, rules off)
  exit_time: "15:25",
  wing_mode: "real_fallback",
  margin_guard: false,
  max_extension_pct: 0.8,
  trend_rules: { enabled: true, weak_open_pct: 0.15, xover_hold_pct: 20, expiry_strike_step: 1 },   // ── TMA2_TREND_RULES_20261211 ──
  weekend_kicker: { enabled: true, premium_max: 120 },   // ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216)
  quantity: { lot_size: 65 },
  s1: {
    main:  { premium_max: 200, lots: 10, sl_pct: 12, tp_pct: 5, sl_unit: "PCT", tp_unit: "ABS" },
    hedge: { premium_max: 3, lots: 10 },
    max_trades_per_day: 0,
  },
};
// ── TMA2_TREND_RULES_20261211 ── the Dec 2026 study's Suggested trend rules (TD-188)
const TMA2_TREND_RULES_SUGGESTED = { enabled: true, weak_open_pct: 0.15, xover_hold_pct: 20, expiry_strike_step: 1 };
// ── TMA2_WEEKEND_KICKER_20261214 ── Friday buy of the other side's option, sold next session (TD-216)
function tma2KickerError(c) {
  const k = c?.weekend_kicker || {};
  if (!k.enabled) return "";
  const p = Number(k.premium_max);
  if (!(p >= 1 && p <= 1000)) return "Prem ≤ ₹ must be 1–1000";
  return "";
}
function tma2TrendRulesError(c) {
  const t = c?.trend_rules || {};
  if (!t.enabled) return "";
  const w = Number(t.weak_open_pct), h = Number(t.xover_hold_pct), e = Number(t.expiry_strike_step);
  if (!(w >= 0 && w <= 2)) return "Weak open must be 0–2 %";
  if (!(h >= 0 && h <= 100)) return "Hold must be 0–100 %";
  if (!(Number.isInteger(e) && e >= 0 && e <= 3)) return "Expiry-day strikes must be 0, 1, 2 or 3";
  return "";
}
// ── TMA_V2 END ──
// ── ORB_V1 BEGIN ── SEALED strategy: only these three knobs are
// user-facing; every other parameter is frozen backend-side by the
// 2026-09-03 seal (docs/ORB_V1_BIBLE.pdf) and survives saves untouched
// because the saved payload merges OVER backend defaults.
const DEFAULT_ORB_CONFIG = {
  trade_execution_mode: "PAPER",
  lots: 1,
  dte_lot_mult: { "0": 0 },   // ── DTE_LOT_MULT_LIVE_20260911 ── skip expiry day
  target_value: 50,        // 50 = Config A (risk-first) · 60 = Config B
};
// ── ORB_V1 END ──
// ── EMC_V1_LIVE_20261011 BEGIN ── SEALED strategy: only mode, lots and
// DTE × lots are user-facing; every other key is frozen backend-side by the
// 2026-10-11 seal and survives saves untouched (the form starts from the
// loaded config, merged over these defaults).
const DEFAULT_EMC_CONFIG = {
  trade_execution_mode: "PAPER",
  lots: 1,
  dte_lot_mult: {},
};
// ── EMC_V1_LIVE_20261011 END ──

// ── VET_V1 BEGIN ──
// Mirrors backend strategy_loader defaults — ── VET_SELL_SEAL_20261016 ── the
// one sealed config of Bible Edition 2: NIFTY Sell Positional + Wing, trend 36,
// ATM −1, wing ≤ ₹3, carried overnight. Frozen study keys (signal_tf, range_len, ema pair, warmup,
// wing_mode) are deliberately NOT here and NOT rendered — the saved config
// is merged OVER these defaults, so the UI can never drop or drift them.
// ── BRK_V1 BEGIN ── sealed Config A defaults (bible 2026-09-02). The
// sealed signal keys (select/break 180, window, SL 16 / TP 46, EOD 15:15)
// are backend-frozen and NOT rendered — only mode, lots and the Config B
// second-session switch live here. Mirrors the strategy_loader default.
const DEFAULT_BRK_CONFIG = {
  trade_execution_mode: "PAPER",
  s2_enabled: false,
  s2_only_if_flat: true,
  s2_only_if_loss: true,
  quantity: { lots: 1, lot_size: 65 },
  dte_lot_mult: { "1": 0, "2": 0, "3": 0, "4": 0 },   // ── DTE_LOT_MULT_LIVE_20260911 ── expiry day only
};
// ── BRK_V1 END ──
const DEFAULT_VET_CONFIG = {
  trade_execution_mode: "PAPER",
  leg_action: "SELL",      // ── VET_SELL_SEAL_20261016 ── (was BUY)
  eod_square: false,       // carry overnight (was intraday)
  hedge_enabled: true,     // wing on (was off)
  hedge_max_premium: 4,    // ── VET_DEFAULTS_ED3_20261210 ── = the backend default (Bible Ed. 3, 10 Dec; was 5)
  trend_len: 36,
  atm_offset: -1,
  atm_offset_by_dte: { "0": 0, "4+": -3 },   // ── VET_DEFAULTS_ED3_20261210 ── Suggested is the default (was {} = off)
  entry_cutoff: "14:30",   // ── VET_ED31_20261213 ── (was 15:00; Bible Ed. 3.1, 13 Dec)
  exit_time: "15:15",
  sl_pct: 0,
  tp_pct: 0,
  max_trades_per_day: 2,   // ── VET_ED31_20261213 ── (was 0; Bible Ed. 3.1: the opening entry + one flip)
  premium_min: 30,         // ── VET_MIN_PREMIUM_20261222 ── (was 0 = off, and not shown)
  premium_min_set: true,   // saved with it: the loader then follows the file's value, 0 too
  quantity: { lot_size: 65, lots: 10 },
  dte_lot_mult: {},   // ── VET_DTE_LIVE_20261005 ── off
  // ── VET_FLIP_GUARD_20261207 ── opening flip guard (TD-163)
  // ── VET_FG_LIVE_20261209 ── on 09:25–11:00 by default (Bible Edition 3; was off 09:30–10:00)
  flip_guard_enabled: true,
  flip_guard_start: "09:25",
  flip_guard_end: "11:00",
  margin_guard: false,  // ── MARGIN_CHECK_20261224 ── (TD-341) LIVE only; OFF until it is switched on
};
// ── VET_FLIP_GUARD_20261207 ── same rule as the backend (vet_v1_engine.flip_guard_window_from_cfg):
// HH:MM, start < end, both inside the 09:15–15:30 session. "" = valid.
function vetFlipGuardError(c) {
  if (!c || !c.flip_guard_enabled) return "";
  const hm = (v) => { const m = /^(\d{1,2}):(\d{2})$/.exec(String(v || "").trim()); if (!m) return null;
    const h = +m[1], mi = +m[2]; return h < 24 && mi < 60 ? h * 60 + mi : null; };
  const a = hm(c.flip_guard_start), b = hm(c.flip_guard_end);
  if (a === null || b === null) return "Times must be HH:MM";
  if (!(555 <= a && a < b && b <= 930)) return "Start must be before end, both inside 09:15–15:30";
  return "";
}
// ── VET_STRIKE_DTE_20261210 ── ATM offset by CALENDAR days to expiry (TD-179).
// Same rule as backend/app/backtest/engine/dte_offset.py: keys N, A-B or N+;
// whole-strike offsets within ±10; days no key covers use the plain ATM offset.
const VET_OFFSET_DTE_SUGGESTED = { "0": 0, "4+": -3 };
function parseOffsetByDte(text) {
  const out = {};
  const parts = String(text || "").replace(/;/g, ",").split(",").map((p) => p.trim()).filter(Boolean);
  for (const p of parts) {
    const m = /^(\d{1,3})\s*(?:(-)\s*(\d{1,3})|(\+))?\s*:\s*([+-]?\d+(?:\.0+)?)$/.exec(p);
    if (!m) return { map: {}, error: `"${p}" is not DAYS:OFFSET (e.g. 0:0, 1-3:-1, 4+:-3)` };
    const a = Number(m[1]);
    if (m[2] && Number(m[3]) < a) return { map: {}, error: `range ${m[1]}-${m[3]} runs backwards` };
    const key = m[2] ? `${a}-${Number(m[3])}` : m[4] ? `${a}+` : String(a);
    const off = Math.trunc(Number(m[5]));
    if (Math.abs(off) > 10) return { map: {}, error: `offset ${off} for ${key} is beyond ±10 strikes` };
    if (key in out) return { map: {}, error: `day ${key} is given twice` };
    out[key] = off;
  }
  return { map: out, error: "" };
}
function fmtOffsetByDte(v) {
  if (typeof v === "string") return v;            // an unparsed entry is shown as typed
  if (!v || typeof v !== "object") return "";
  const start = (k) => parseInt(k, 10);
  return Object.keys(v).sort((a, b) => start(a) - start(b)).map((k) => `${k}:${Number(v[k])}`).join(", ");
}
function vetOffsetDteError(c) {
  const v = c && c.atm_offset_by_dte;
  if (typeof v !== "string") return "";
  return parseOffsetByDte(v).error;
}
function OffsetByDteInput({ value, onCommit, style }) {
  const [text, setText] = useState(fmtOffsetByDte(value));
  useEffect(() => { setText(fmtOffsetByDte(value)); }, [JSON.stringify(value ?? {})]);
  return (
    <input type="text" value={text} placeholder="off — e.g. 0:0, 4+:-3" style={style}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => { const r = parseOffsetByDte(text); onCommit(r.error ? text : r.map); }} />
  );
}
// ── VET_V1 END ──

// ── TSG_V1 BEGIN ──
// Mirrors the backend default in strategy_loader (backtest-validated
// 2026-08-02: MTM SL 35k · target 0 · IV Δ+4 · trail rejected).
const DEFAULT_TSG_CONFIG = {
  trade_execution_mode: "PAPER",
  entry_time: "09:16",
  exit_time: "15:26",
  entry_late_grace_s: 120,
  lots: 1,
  expiry_lots: 0,
  lot_size: 65,
  mtm_sl_per_lot: 3500,   // ── TSG_SL_PER_LOT_20261015 ── ₹ PER LOT; day SL = this × the day's lots
  mtm_sl: 35000,          // read-only mirror (per-lot × lots) for older readers
  mtm_sl_hard_mult: 1.05,   // ── TSG_HARD_STOP_20260911 ──
  mtm_target: 0,
  iv_sl_delta_pts: 4,
  iv_sl_pct: 0,
  min_entry_iv: 0.10,
  margin_guard: false,  // ── MARGIN_CHECK_20261224 ── (TD-341) LIVE only; OFF until it is switched on
  legs: [
    { id: "L1", action: "SELL", opt_type: "CE", premium_max: 85 },
    { id: "L2", action: "SELL", opt_type: "PE", premium_max: 85 },
    { id: "L3", action: "BUY", opt_type: "CE", premium_max: 5 },
    { id: "L4", action: "BUY", opt_type: "PE", premium_max: 5 },
  ],
};
// ── TSG_V1 END ──
// ── TSG_V2_20261216 ── TSG_V2 "Tigris 2" — mirrors strategy_loader (Bible TSG_V2 Edition 1)
// ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247): bank 3,500/lot, CE buy cap 110, the buy after the basket SL from 14:00
// ── TSG_V2_ED2_20261217 ── Edition 2 (TD-264): wings ≤ ₹3.5 away from expiry, the post-SL buy on expiry day only, the noon buy
const DEFAULT_TSG2_CONFIG = {
  ...DEFAULT_TSG_CONFIG,
  exit_time: "15:29",
  lots: 10,
  expiry_lots: 0,
  iv_sl_delta_pts: 4.5,
  mtm_bank_per_lot: 3500,
  bank_reentry_cutoff: "14:30",
  bank_max_per_day: 0,
  adj_buy_ce_max: 110,
  adj_buy_pe_max: 0,
  adj_after_iv_sl: true,
  adj_after_mtm_sl: true,
  adj_sl_pct: 0,
  adj_tp_pct: 0,
  adj_trail_arm_pct: 75,
  adj_trail_giveback_pct: 25,
  adj_sl_from: "14:00",
  wing_max_away: 3.5,
  adj_sl_expiry_only: true,
  noon_buy: true,
  noon_time: "12:00",
  noon_move_pct: 0.25,
  noon_cap: 120,
  noon_stop_pct: 40,
  noon_be_pct: 50,
  noon_check: "13:30",
  noon_min_mtm_per_lot: 2000,
  legs: [
    { id: "L1", action: "SELL", opt_type: "CE", premium_max: 120 },
    { id: "L2", action: "SELL", opt_type: "PE", premium_max: 120 },
    { id: "L3", action: "BUY", opt_type: "CE", premium_max: 5 },
    { id: "L4", action: "BUY", opt_type: "PE", premium_max: 5 },
  ],
};

// ── PST_REMOVAL_20260909 ── PST default config object removed (PST_SELL / PST_HEDGE retired).

const DEFAULT_SCALP_V3_CONFIG = {
  trade_execution_mode: "PAPER",
  min_sl_points:        5,
  max_sl_points:        20,
  risk_max_sl_points:   0,
  hedge_sl_points:      20,
  risk_reward_ratio:    1.7,
  hedge_sl_points:      20,
  risk_reward_ratio:    1.7,
  max_loss:   0,
  max_profit: 0,
  option_premium: { min: 150, max: 200 },
  quantity: { lots: 15, lot_size: 65 },
  session: {
    primary:   { start: "09:30", end: "15:20" },
    secondary: { enabled: false, start: "10:00", end: "14:30" },
  },
  trade_side_mode: "BOTH",
};

// ── SCALP_V5_LIVE_EOD_SETTINGS_20260826 ── "1515" / "15.15" / " 15:15 " all
// canonicalise to "15:15"; anything unparseable or outside the watchdog
// window reverts to "15:25" (the backstop), never to an empty value.
function canonEodHm(raw) {
  const s = String(raw ?? "").trim();
  const m = s.match(/^(\d{1,2})\s*[:.]?\s*(\d{2})$/);
  if (!m) return "15:25";
  const h = Number(m[1]), mi = Number(m[2]);
  const mins = h * 60 + mi;
  if (!(h >= 0 && h <= 23 && mi >= 0 && mi <= 59)) return "15:25";
  if (mins < 15 * 60 || mins > 15 * 60 + 29) return "15:25";
  return `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`;
}

const DEFAULT_SCALP_V5_CONFIG = {
  trade_execution_mode: "PAPER",
  eod_squareoff_time:   "15:25",   // ── SCALP_V5_LIVE_EOD_SETTINGS_20260826 ──
  timeframe:            "3m",
  sl_points:            0,
  tp_points:            0,
  max_loss:   0,
  max_profit: 0,
  option_premium: { min: 100, max: 300 },
  quantity: { lots: 1, lot_size: 65 },
  session: {
    primary:   { start: "09:15", end: "15:20" },
    secondary: { enabled: false, start: "10:00", end: "14:30" },
  },
  trade_side_mode: "BOTH",
};

// ── IC BEGIN (IC_SPLIT: shared V1/V2) ──
// Legs schema identical to the backtest (IC_V1_STRATEGY_HANDOFF §3):
// lots 0 disables a leg (0 on L3/L4 = short strangle); sl/tp 0 = disabled;
// *_mode: "pct" | "pts". lot_size is user-set here — never hardcoded.
const DEFAULT_IC_V2_CONFIG = {
  trade_execution_mode: "OFF",
  entry_time: "09:18",
  exit_time:  "15:28",
  entry_late_grace_s: 120,
  freeze_qty: 1800,
  allow_strangle_degrade: false,
  margin_guard: true,
  // ── IC_V2 (2026-07-26) ── ONE_NIGHT_MAX carry + ADJ_ON_MTC adjustments.
  // Mirrors the loader defaults EXACTLY — a Settings save must never
  // silently downgrade the backtest-validated semantics.
  exit_mode: "NEXT_OPEN",          // NEXT_OPEN = carry 1 night · EOD = legacy
  next_open_time: "09:16",
  expiry_exit_time: "15:28",
  adjust_on_sl: true,
  adjust_delay_s: 60,
  adjust_only: false,
  hedge_close_when_flat: true,     // ── IC2_HEDGE_FLAT_20261117 ── sell L3/L4 once no short is open
  adjust: {
    L1: { enabled: true, lots: 24, premium_max: 85,
          sl_val: 25, sl_mode: "pct", tp_val: 0, tp_mode: "pct" },
    L2: { enabled: true, lots: 24, premium_max: 85,
          sl_val: 25, sl_mode: "pct", tp_val: 0, tp_mode: "pct" },
  },
  gtt_limit_buffer_pct: 5,
  quantity: { lot_size: 65 },
  legs: [
    { id: "L1", action: "SELL", opt_type: "CE", lots: 24, premium_max: 85,
      sl_val: 42, sl_mode: "pct", tp_val: 0, tp_mode: "pct",
      mtc_other_on_sl: true, mtc_partner: "L2" },
    { id: "L2", action: "SELL", opt_type: "PE", lots: 24, premium_max: 85,
      sl_val: 42, sl_mode: "pct", tp_val: 0, tp_mode: "pct",
      mtc_other_on_sl: true, mtc_partner: "L1" },
    { id: "L3", action: "BUY", opt_type: "CE", lots: 24, premium_max: 4,
      sl_val: 0, sl_mode: "pct", tp_val: 0, tp_mode: "pct",
      mtc_other_on_sl: false, mtc_partner: null },
    { id: "L4", action: "BUY", opt_type: "PE", lots: 24, premium_max: 4,
      sl_val: 0, sl_mode: "pct", tp_val: 0, tp_mode: "pct",
      mtc_other_on_sl: false, mtc_partner: null },
  ],
};

// ── IC_SPLIT ── IC_V1 = the LEGACY condor: same leg template, but
// exit_mode EOD, no carry, no adjustments. Mirrors the loader default
// exactly (a Settings save must never invent semantics).
const DEFAULT_IC_V1_CONFIG = {
  ...structuredClone(DEFAULT_IC_V2_CONFIG),
  exit_mode: "EOD",
  adjust_on_sl: false,
  adjust_only: false,
  hedge_close_when_flat: false,    // ── IC2_HEDGE_FLAT_20261117 ── IC_V1 keeps wings to its EOD square-off
};

// ── IC4_ICEFIELD_20261211 ── Icefield (IC_V4) = Icarus + the 10-11 Dec study's
// picks. Mirrors the loader default (IC4_FEATURES). The app seeds IC_V4.json
// from your own IC_V2.json on first boot, so these apply only without one.
const DEFAULT_IC_V4_CONFIG = {
  ...structuredClone(DEFAULT_IC_V2_CONFIG),
  adjust_open_drop_pct: 0.2,                                  // D
  adjust: {   // ── IC4_ED2_20261213 ── Edition 2: call cap ₹120, both buys on a trailing target (arm +75%, trail 25%, fixed TP off)
    L1: { ...DEFAULT_IC_V2_CONFIG.adjust.L1, premium_max: 120, tp_val: 0, trail_arm: 75, trail_pct: 25 },
    L2: { ...DEFAULT_IC_V2_CONFIG.adjust.L2, premium_max: 88, tp_val: 0, trail_arm: 75, trail_pct: 25 },   // A  ── IC4_PUT_CAP88_20261211 ── put adj: cap ₹88
  },
  second_condor: { enabled: true, delay_min: 30, cutoff: "14:30" },   // H  ── IC4_ED2_20261213 ── S
  rsi_hold: { enabled: true, rsi_level: 70, rsi_period: 14, backstop_pct: 55,
              from_time: "09:30", restore: true },           // R
};

const IC_DEFAULTS = { IC_V1: DEFAULT_IC_V1_CONFIG, IC_V2: DEFAULT_IC_V2_CONFIG, IC_V4: DEFAULT_IC_V4_CONFIG };
const IC_SIDS = ["IC_V1", "IC_V2", "IC_V4"];
const IC_CARRY_SIDS = ["IC_V2", "IC_V4"];   // ── IC4_ICEFIELD_20261211 ── carry + adjustments (Icarus family)
// ── IC END ──

/* ─────────────────────────────────────────────
   Primitive input components
───────────────────────────────────────────── */

function Input({ type = "text", value, onChange, min, max, step, disabled, style }) {
  return (
    <input
      type={type} value={value} onChange={onChange}
      min={min} max={max} step={step} disabled={disabled}
      style={{
        padding: "5px 9px", borderRadius: 5,
        border:  `1px solid ${disabled ? colors.border.dark : colors.border.medium}`,
        background: disabled ? colors.bg.tertiary : colors.bg.input,
        color:      disabled ? colors.text.muted  : colors.text.primary,
        fontSize: 12, outline: "none", width: "100%",
        transition: "border-color 0.15s",
        ...style,
      }}
      onFocus={(e) => !disabled && (e.target.style.borderColor = colors.primary)}
      onBlur={(e)  => (e.target.style.borderColor = disabled ? colors.border.dark : colors.border.medium)}
    />
  );
}

function Select({ value, onChange, disabled, children, style }) {
  return (
    <select
      value={value} onChange={onChange} disabled={disabled}
      style={{
        padding: "5px 9px", borderRadius: 5,
        border:  `1px solid ${disabled ? colors.border.dark : colors.border.medium}`,
        background: disabled ? colors.bg.tertiary : colors.bg.input,
        color:      disabled ? colors.text.muted  : colors.text.primary,
        fontSize: 12, outline: "none",
        transition: "border-color 0.15s",
        cursor: disabled ? "not-allowed" : "pointer",
        ...style,
      }}
      onFocus={(e) => !disabled && (e.target.style.borderColor = colors.primary)}
      onBlur={(e)  => (e.target.style.borderColor = disabled ? colors.border.dark : colors.border.medium)}
    >
      {children}
    </select>
  );
}

function Checkbox({ checked, onChange, label: lbl, disabled }) {
  return (
    <label style={{
      display: "flex", alignItems: "center", gap: 7,
      cursor: disabled ? "not-allowed" : "pointer",
      fontSize: 12, color: disabled ? colors.text.muted : colors.text.secondary,
      userSelect: "none",
      opacity: disabled ? 0.5 : 1,
    }}>
      <input type="checkbox" checked={checked} onChange={onChange} disabled={disabled}
        style={{ width: 13, height: 13, accentColor: colors.primary, flexShrink: 0, cursor: disabled ? "not-allowed" : "pointer" }} />
      {lbl}
    </label>
  );
}

function TimeRange({ startValue, endValue, onStartChange, onEndChange, disabled }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
      <Input type="time" value={startValue} onChange={onStartChange} disabled={disabled} style={{ width: 96 }} />
      <span style={{ fontSize: 11, color: colors.text.muted, flexShrink: 0 }}>to</span>
      <Input type="time" value={endValue}   onChange={onEndChange}   disabled={disabled} style={{ width: 96 }} />
    </div>
  );
}

/* ─────────────────────────────────────────────
   Mode toggle.
───────────────────────────────────────────── */

const MODE_LABEL = {
  OFF:   "⏸ Off",
  PAPER: "🧪 Paper",
  LIVE:  "🟢 Live",
  PAPER_LIVE: "🧪+🟢 Paper+Live",   // ── FLEET_MODES_20260923 ──
};
const ALL_MODES = ["OFF", "PAPER", "LIVE", "PAPER_LIVE"];   // ── FLEET_MODES_20260923 ── every strategy
const isLiveMode = (m) => m === "LIVE" || m === "PAPER_LIVE";   // ── FLEET_MODES_20260923 ──

function modeActiveColor(m) {
  if (m === "LIVE")  return colors.success;
  if (m === "PAPER_LIVE") return colors.warning;   // ── FLEET_MODES_20260923 ──
  if (m === "PAPER") return colors.primary;
  return colors.text.muted;          // OFF — neutral
}

function ModeToggle({ value, onChange, modes = ALL_MODES }) {   // ── FLEET_MODES_20260923 ──
  const isMobile = useIsMobile();
  return (
    <div style={{ display: "flex", width: isMobile ? "100%" : "auto", gap: 3, background: colors.bg.tertiary, padding: 3, borderRadius: 6, border: `1px solid ${colors.border.medium}` }}>
      {modes.map((m) => {
        const active = value === m;
        const activeBg = modeActiveColor(m);
        return (
          <button key={m} onClick={() => onChange(m)}
            style={{
              flex: isMobile ? 1 : undefined,
              padding: isMobile ? "8px 14px" : "4px 14px",
              borderRadius: 4, border: "none",
              background: active ? activeBg : "transparent",
              color:      active ? (m === "OFF" ? colors.bg.primary : "#fff") : colors.text.muted,
              fontSize: 11, fontWeight: 600, cursor: "pointer",
              transition: "all 0.15s ease",
              textTransform: "uppercase", letterSpacing: "0.3px",
            }}
          >
            {MODE_LABEL[m] || m}
          </button>
        );
      })}
    </div>
  );
}

/* ── HA-specific: CE / BOTH / PE toggle ── */
function SideToggle({ value, onChange }) {
  return (
    <div style={{ display: "flex", gap: 3, background: colors.bg.tertiary, padding: 3, borderRadius: 6, border: `1px solid ${colors.border.medium}` }}>
      {["CE", "BOTH", "PE"].map((m) => {
        const active = value === m;
        return (
          <button key={m} onClick={() => onChange(m)}
            style={{
              padding: "4px 12px",
              borderRadius: 4, border: "none",
              background: active ? colors.primary : "transparent",
              color:      active ? "#fff" : colors.text.muted,
              fontSize: 11, fontWeight: 600, cursor: "pointer",
              transition: "all 0.15s ease",
            }}
          >
            {m}
          </button>
        );
      })}
    </div>
  );
}

function SaveButton({ onClick, saving, status, disabled }) {   // ── AUDIT_FIXES_20261224 ── disabled
  const off = saving || disabled;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: spacing.sm }}>
      {status && (
        <span style={{
          padding: "3px 10px", borderRadius: 5, fontSize: 11, fontWeight: 600,
          background: status === "success" ? colors.successBg : colors.warningBg,
          color:      status === "success" ? colors.success    : colors.warning,
          border: `1px solid ${(status === "success" ? colors.success : colors.warning)}30`,
        }}>
          {status === "success" ? "✓ Saved" : "✗ Failed"}
        </span>
      )}
      <button onClick={onClick} disabled={off}
        style={{
          padding: "6px 18px", borderRadius: 5, border: "none",
          background: off ? colors.bg.tertiary : colors.primary,
          color: disabled ? colors.text.muted : "#fff", fontSize: 12, fontWeight: 600,
          cursor: off ? "not-allowed" : "pointer",
          transition: "background 0.15s",
        }}
        onMouseEnter={(e) => !off && (e.target.style.background = colors.primaryHover)}
        onMouseLeave={(e) => !off && (e.target.style.background = colors.primary)}
      >
        {saving ? "Saving…" : "Save"}
      </button>
    </div>
  );
}

const LABEL_W = 160;

// ── DTE_LOT_MULT_LIVE_20260911 ── "0:0, 4:1.5" ⇄ {0:0, 4:1.5}; edits commit on blur
function fmtDteMult(obj) {
  if (!obj || typeof obj !== "object") return "";
  return Object.keys(obj).sort((a, b) => Number(a) - Number(b)).map((k) => `${k}:${Number(obj[k])}`).join(", ");
}
function parseDteMult(s) {
  const out = {};
  String(s || "").replace(/;/g, ",").split(",").forEach((part) => {
    const m = part.match(/^\s*(\d+)\s*(?:DTE)?\s*:\s*([0-9]*\.?[0-9]+)\s*$/i);
    if (m) out[String(Number(m[1]))] = Math.max(0, Number(m[2]));
  });
  return out;
}
function DteMultInput({ value, onCommit, style }) {
  const [text, setText] = useState(fmtDteMult(value));
  useEffect(() => { setText(fmtDteMult(value)); }, [JSON.stringify(value || {})]);
  return (
    <input type="text" value={text} placeholder="e.g. 0:0, 4:1.5" style={style}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => onCommit(parseDteMult(text))} />
  );
}
const DTE_HELP = "Per-DTE lot multiplier. DTE = trading sessions to this week's expiry (Tue era: Wed=4 … Mon=1, Tue=0; a holiday week shifts naturally). Format 1:0, 2:0 · absent DTE = ×1 · 0 = SKIP that day (in-app DTE_SKIP notice, no orders) · lots = max(1, round(lots × mult)). Applied when the day arms; changes take effect from the next trading day. Blank = every day at base lots.";

function Field({ label: lbl, helper, children, indent, error }) {
  const isMobile = useIsMobile();
  return (
    <div style={{
      display: "flex",
      flexDirection: isMobile ? "column" : "row",
      alignItems: isMobile ? "flex-start" : "center",
      gap: isMobile ? spacing.xs : spacing.md,
      padding: isMobile ? "8px 0" : "6px 0",
      paddingLeft: indent ? 20 : 0,
      borderBottom: `1px solid ${error ? alpha(colors.danger, 25) : colors.border.dark}`,
    }}>
      <div style={{ flexShrink: 0, width: isMobile ? "100%" : LABEL_W }}>
        <div style={{ fontSize: 12, color: colors.text.secondary, fontWeight: 500 }}>{lbl}</div>
        {helper && <div style={{ fontSize: 10, color: colors.text.muted, marginTop: 1, lineHeight: 1.4 }}>{helper}</div>}
        {error   && <div style={{ fontSize: 10, color: colors.danger,   marginTop: 2 }}>{error}</div>}
      </div>
      <div style={{ flex: 1, minWidth: 0, width: isMobile ? "100%" : undefined }}>{children}</div>
    </div>
  );
}

function Group({ title, children, highlight }) {
  return (
    <div style={{ marginBottom: spacing.xl }}>
      <div style={{
        ...label,
        marginBottom: spacing.xs, paddingBottom: 4,
        borderBottom: `1px solid ${highlight ? alpha(colors.primary, 38) : colors.border.medium}`,
        color: highlight ? colors.primary : colors.text.muted,
      }}>
        {title}
      </div>
      {children}
    </div>
  );
}

function ModeChip({ mode }) {
  const isLive = isLiveMode(mode);   // ── FLEET_MODES_20260923 ──
  const isOff  = mode === "OFF";
  const bg   = isOff ? "rgba(148,163,184,0.12)" : isLive ? "rgba(16,185,129,0.12)" : "rgba(59,130,246,0.12)";
  const fg   = isOff ? colors.text.muted : isLive ? colors.success : colors.primary;
  const text = isOff ? "⏸ Off" : mode === "PAPER_LIVE" ? "🧪+🟢 Paper+Live" : isLive ? "🟢 Live" : "🧪 Paper";   // ── FLEET_MODES_20260923 ──
  return (
    <span style={{
      fontSize: 11, fontWeight: 600, padding: "3px 10px", borderRadius: 5,
      background: bg,
      color:      fg,
      border:     `1px solid ${fg}25`,
      textTransform: "uppercase", letterSpacing: "0.3px",
    }}>
      {text}
    </span>
  );
}

/* ─────────────────────────────────────────────
   Lot split validator  (BB_V1)
───────────────────────────────────────────── */

function lotSplitError(lots, leg1, leg2, multipleTargets) {
  if (!multipleTargets) return null;
  if (leg1 + leg2 !== lots) {
    return `Leg 1 (${leg1}) + Leg 2 (${leg2}) must equal total lots (${lots})`;
  }
  if (leg1 < 1 || leg2 < 1) {
    return "Each leg must have at least 1 lot";
  }
  return null;
}

/* ─────────────────────────────────────────────
   Strategy meta (rail + detail headers)

   Sub-headers are intentionally generic — no engine /
   indicator / mechanism names are exposed in the UI.
───────────────────────────────────────────── */

const STRATEGY_META = {
  SCALP_V1: { name: "Scalp V1",     sub: "NIFTY options · intraday" },
  SCALP_V3: { name: "Scalp V3",     sub: "NIFTY options · intraday" },
  SCALP_V5: { name: "Scalp V5",     sub: "NIFTY options · intraday" },
  IC_V1:    { name: "Iron Condor V1", sub: "NIFTY weekly · time-entry · daily square-off" },   // ── IC_SPLIT ──
  IC_V2:    { name: "Iron Condor V2", sub: "NIFTY weekly · time-entry" },   // ── IC_SPLIT ── was "IC_V1"
  IC_V4:    { name: "Iron Condor V4", sub: "NIFTY weekly · Icarus + second condor + RSI hold" },   // ── IC4_ICEFIELD_20261211 ──
  TMA_V1:   { name: "TMA V1",       sub: "NIFTY weekly · trend credit spread" },   // ── TMA_V1 ──
  TMA_V2:   { name: "TMA V2",       sub: "NIFTY weekly · 4-EMA stack credit spread" },   // ── TMA_V2 ──
  VET_V1:   { name: "VET V1",       sub: "NIFTY 5m trend · buy or sell, intraday or carry" },   // ── VET_V1 ──
  ORB_V1:   { name: "ORB V1",       sub: "15m ORB breakout · sealed · flat by 13:00" },   // ── ORB_V1 ──
  EMC_V1:   { name: "EMC V1",       sub: "EMA 7/20 cross · sealed · flat by 15:15" },   // ── EMC_V1_LIVE_20261011 ──
  BRK_V1:   { name: "BRK V1",       sub: "09:25 \u20B9180 breakout · SL 16 / TP 46 · EOD 15:15" },   // ── BRK_V1 ──
  TSG_V1:   { name: "TSG V1",       sub: "NIFTY weekly · 09:16 time strangle" },   // ── TSG_V1 ──
  TSG_V2:   { name: "TSG V2",       sub: "Tigris 2 · bank re-strike + CE buy after a stop" },   // ── TSG_V2_20261216 ──
  BB_V1:    { name: "BB V1",        sub: "BANKNIFTY options" },
  BB_V2:    { name: "BB V2",        sub: "BANKNIFTY options" },
  HA_V1:    { name: "Heikin Ashi",  sub: "NIFTY options" },
  APP:      { name: "App Settings", sub: "Notifications · sounds · pages" },   // ── PAGE_VISIBILITY_20261117 ── was "… · pop-ups"
};

/* ─────────────────────────────────────────────
   Sidebar rail item — one selectable strategy row.
───────────────────────────────────────────── */

function StrategyRailItem({ id, name, mode, accent, active, dirty, onClick }) {
  const isLive = isLiveMode(mode);   // ── FLEET_MODES_20260923 ──
  const isOff  = mode === "OFF";
  const dot    = mode == null ? colors.text.muted : isOff ? colors.text.muted : isLive ? colors.success : colors.primary;
  const modeLabel = mode == null ? "" : isOff ? "OFF" : mode === "PAPER_LIVE" ? "PAPER+LIVE" : isLive ? "LIVE" : "PAPER";   // ── FLEET_MODES_20260923 ──
  const ac = accent || colors.primary;
  return (
    <button
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      style={{
        display: "flex", alignItems: "center", gap: spacing.sm,
        width: "100%", textAlign: "left",
        padding: `${spacing.sm}px ${spacing.md}px`,
        borderRadius: 8,
        border: `1px solid ${active ? `${ac}66` : "transparent"}`,
        background: active ? `${ac}1f` : "transparent",
        cursor: "pointer",
        transition: "background 0.15s ease, border-color 0.15s ease",
        position: "relative",
        overflow: "hidden",
      }}
      onMouseEnter={(e) => { if (!active) e.currentTarget.style.background = alpha(colors.bg.secondary, 50); }}
      onMouseLeave={(e) => { if (!active) e.currentTarget.style.background = "transparent"; }}
    >
      <span style={{
        position: "absolute", left: 0, top: 0, bottom: 0,
        width: 3, borderRadius: "2px 0 0 2px",
        background: ac, opacity: active ? 1 : 0.55,
        transition: "opacity 0.2s ease",
      }} />
      <span style={{
        width: 8, height: 8, borderRadius: "50%", flexShrink: 0, marginLeft: 2,
        background: dot, boxShadow: `0 0 6px ${dot}66`,
      }} />
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{
          display: "flex", alignItems: "center", gap: 6,
          fontSize: 13, fontWeight: 600,
          color: active ? colors.text.primary : colors.text.secondary,
        }}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{name}</span>
          {dirty && (
            <span title="Unsaved changes" style={{
              width: 6, height: 6, borderRadius: "50%",
              background: colors.warning, flexShrink: 0,
            }} />
          )}
        </div>
        <div style={{
          ...label, marginTop: 2,
          color: colors.text.muted, fontSize: 9,
        }}>
          {id}{modeLabel ? ` · ${modeLabel}` : ""}
        </div>
      </div>
    </button>
  );
}

/* ─────────────────────────────────────────────
   Detail pane
───────────────────────────────────────────── */

function DetailPane({ id, name, meta, mode, onSave, saving, status, children, extra, failed }) {   // ── PAPER_LOTS_20261030 ── extra   ── AUDIT_FIXES_20261224 ── failed
  return (
    <div style={{
      background:   colors.bg.secondary,
      border:       `1px solid ${colors.border.medium}`,
      borderRadius: 12,
      overflow:     "hidden",
      height:       "100%",
      width:        failed ? "100%" : undefined,   // ── AUDIT_FIXES_20261224 ── the form is what makes the pane wide
      display:      "flex",
      flexDirection: "column",
    }}>
      {/* Header */}
      <div style={{
        padding:        `${spacing.md}px ${spacing.xl}px`,
        background:     colors.bg.tertiary,
        borderBottom:   `1px solid ${colors.border.medium}`,
        display:        "flex",
        alignItems:     "center",
        justifyContent: "space-between",
        flexShrink:     0,
        gap:            spacing.md,
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.md, minWidth: 0 }}>
          <span style={{
            ...label, background: colors.bg.primary, color: colors.text.muted,
            padding: "3px 8px", borderRadius: 4,
            border: `1px solid ${colors.border.medium}`, flexShrink: 0,
          }}>
            {id}
          </span>
          <span style={{ fontSize: 16, fontWeight: 700, color: colors.text.primary, flexShrink: 0 }}>
            {name}
          </span>
          <span style={{
            fontSize: 11, color: colors.text.muted,
            overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
          }}>
            {meta}
          </span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, flexShrink: 0 }}>
          {failed ? null : <ModeChip mode={mode} />}
          <SaveButton onClick={onSave} saving={saving} status={status} disabled={failed} />
        </div>
      </div>

      {/* Scrollable config body */}
      <div style={{
        flex: 1, overflowY: "auto",
        padding: `${spacing.lg}px ${spacing.xl}px ${spacing.xl}px`,
      }}>
        <style>{`
          .sv2-detail-flow {
            column-gap: 28px;
            column-count: 2;
            max-width: 1180px;
            margin: 0 auto;
          }
          .sv2-detail-flow > * {
            break-inside: avoid;
            -webkit-column-break-inside: avoid;
            page-break-inside: avoid;
          }
          @media (max-width: 1180px) {
            .sv2-detail-flow { column-count: 1; max-width: 720px; }
          }
        `}</style>
        {/* ── ACC2 ── D2c per-strategy execution-account selector.
            Mounted ONCE here so every strategy pane gets it; a
            registry-absent strategy simply shows the default and saves are
            filtered server-side by STRATEGY_SIDE membership. */}
        {failed ? null : (   /* ── AUDIT_FIXES_20261224 ── (DEF-256) one message for the section, then everything again after Retry */
        <div style={{ maxWidth: 1180, margin: "0 auto", marginBottom: spacing.md }}>
          <AccountSelector strategyId={id} />
        </div>
        )}
        {/* ── PAPER_LOTS_20261030 ── paper-twin size, shown only in PAPER+LIVE */}
        {extra ? (
          <div style={{ maxWidth: 1180, margin: "0 auto", marginBottom: spacing.md }}>{extra}</div>
        ) : null}
        <div className="sv2-detail-flow">
          {children}
        </div>
      </div>
    </div>
  );
}


/* ─────────────────────────────────────────────
   Settings page
───────────────────────────────────────────── */

// ── UI_MASK BEGIN ──────────────────────────────────────────────────────
// Export-level fork so the admin component's hook order is untouched.
// Fail CLOSED: render nothing until the first license read resolves —
// a fail-open flash here would briefly expose the full admin form
// (unlike panel chrome, which follows the Phase 3 fail-open convention).
export default function Settings() {
  const { loaded, isAdminUi } = useEntitlements();
  if (!loaded) return null;
  if (!isAdminUi) return <LotsOnlySettings />;
  return <AdminSettings />;
}
// ── UI_MASK END ────────────────────────────────────────────────────────

function AdminSettings() {
  const isMobile = useIsMobile();
  const { allowsStrategy } = useEntitlements();
  const { askSave, dialog: confirmDialog } = useLiveConfirm();   // ── LIVE_CONFIRM_20261224 ── (TD-340)
  const [primaryId, setPrimaryId] = useState("SCALP_V1");

  // ── SCALP_V1 ──────────────────────────────
  const [scalpConfig, setScalpConfig] = useState(null);
  const [scalpStatus, setScalpStatus] = useState("");
  const [scalpSaving, setScalpSaving] = useState(false);

  // ── BB_V1 ─────────────────────────────────
  const [bbConfig, setBBConfig] = useState(null);
  const [bbStatus, setBBStatus] = useState("");
  const [bbSaving, setBBSaving] = useState(false);

  // BB_V2:
  const [bbV2Config, setBBV2Config] = useState(null);
  const [bbV2Status, setBBV2Status] = useState("");
  const [bbV2Saving, setBBV2Saving] = useState(false);

  // ── HA_V1 ─────────────────────────────────
  const [haConfig, setHAConfig] = useState(null);
  const [haStatus, setHAStatus] = useState("");
  const [haSaving, setHASaving] = useState(false);


  // ── SCALP_V3 ──────────────────────────────
  const [scalpV3Config, setScalpV3Config] = useState(null);
  const [scalpV3Status, setScalpV3Status] = useState("");
  const [scalpV3Saving, setScalpV3Saving] = useState(false);


    // ── SCALP_V5 ──────────────────────────────
  const [scalpV5Config, setScalpV5Config] = useState(null);
  const [scalpV5Status, setScalpV5Status] = useState("");
  const [scalpV5Saving, setScalpV5Saving] = useState(false);

  // ── IC ── (IC_SPLIT: one state map per instance, sid-keyed)
  const [icConfigs, setICConfigs] = useState({ IC_V1: null, IC_V2: null, IC_V4: null });   // ── IC4_ICEFIELD_20261211 ──
  const [icStatus,  setICStatus]  = useState({ IC_V1: "",   IC_V2: "",   IC_V4: "" });
  const [icSaving,  setICSaving]  = useState({ IC_V1: false, IC_V2: false, IC_V4: false });

  // ── TMA_V1 BEGIN ──
  const [tmaConfig, setTmaConfig] = useState(null);
  const [tmaStatus, setTmaStatus] = useState("");
  const [tmaSaving, setTmaSaving] = useState(false);
  // ── TMA_V1 END ──
  // ── TMA_V2 BEGIN ──
  const [tma2Config, setTma2Config] = useState(null);
  const [tma2Status, setTma2Status] = useState("");
  const [tma2Saving, setTma2Saving] = useState(false);
  // ── TMA_V2 END ──
  // ── ORB_V1 BEGIN ──
  const [orbConfig, setOrbConfig] = useState(null);
  const [orbStatus, setOrbStatus] = useState("");
  const [orbSaving, setOrbSaving] = useState(false);
  // ── ORB_V1 END ──
  // ── EMC_V1_LIVE_20261011 BEGIN ──
  const [emcConfig, setEmcConfig] = useState(null);
  const stratVis = useStrategyVisibility();   // ── SETTINGS_OTHERS_20261117 ── (was lvbVis; STRAT_PRUNE_20261216: LVB_V1 rail row gone)
  // ── SETTINGS_OTHERS_20261117 ── rail "Others" group open state (declared here, above the
  // first-paint early return, so the hook order never changes)
  const railPickedRef = useRef(false);   // the user clicked a rail row (vs. the "SCALP_V1" default)
  const [railOthersOpen, setRailOthersOpen] = useState(() => { try { return localStorage.getItem("scalp.settings.othersOpen") === "1"; } catch { return false; } });
  const [emcStatus, setEmcStatus] = useState("");
  const [emcSaving, setEmcSaving] = useState(false);
  // ── EMC_V1_LIVE_20261011 END ──
  // ── VET_V1 BEGIN ──
  const [vetConfig, setVetConfig] = useState(null);
  const [vetStatus, setVetStatus] = useState("");
  const [vetSaving, setVetSaving] = useState(false);
  // ── VET_V1 END ──
  // ── BRK_V1 BEGIN ──
  const [brkConfig, setBrkConfig] = useState(null);
  const [brkStatus, setBrkStatus] = useState("");
  const [brkSaving, setBrkSaving] = useState(false);
  // ── BRK_V1 END ──
  // ── TSG_V1 BEGIN ──
  const [tsgConfig, setTsgConfig] = useState(null);
  const [tsgStatus, setTsgStatus] = useState("");
  const [tsgSaving, setTsgSaving] = useState(false);
  // ── TSG_V1 END ──
  const [tsg2Config, setTsg2Config] = useState(null);   // ── TSG_V2_20261216 ──
  const [tsg2Status, setTsg2Status] = useState("");
  const [tsg2Saving, setTsg2Saving] = useState(false);
  // ── AUDIT_FIXES_20261224 BEGIN ── (DEF-256) strategies whose settings could not be read: {id: {unreadable}}.
  // Their form and their Save stay away until a load succeeds. The loaders still fill in the defaults
  // (the first-paint gate below needs a value), but nobody sees them or can save them.
  const [loadFailed, setLoadFailed] = useState({});
  async function fetchSettings(sid) {
    try {
      const cfg = await loadStrategySettings(sid);
      setLoadFailed((p) => (p[sid] ? { ...p, [sid]: null } : p));
      return cfg;
    } catch (e) {
      setLoadFailed((p) => ({ ...p, [sid]: { unreadable: !!e.unreadable } }));
      throw e;
    }
  }
  function retryFailed() {
    const load = { SCALP_V1: loadScalp, SCALP_V3: loadScalpV3, SCALP_V5: loadScalpV5, BB_V1: loadBB, BB_V2: loadBBV2, HA_V1: loadHA,
      TMA_V1: loadTMA, TMA_V2: loadTMA2, VET_V1: loadVET, ORB_V1: loadORB, EMC_V1: loadEMC, BRK_V1: loadBRK, TSG_V1: loadTSG, TSG_V2: loadTSG2 };
    return Promise.all(Object.keys(loadFailed).filter((sid) => loadFailed[sid]).map((sid) => (load[sid] || (() => loadIC(sid)))()));
  }
  // ── AUDIT_FIXES_20261224 END ──
  useEffect(() => { loadScalp(); loadBB(); loadBBV2(); loadHA(); loadScalpV3(); loadScalpV5(); IC_SIDS.forEach(loadIC); loadTMA(); loadTMA2(); loadTSG(); loadTSG2(); loadVET(); loadBRK(); loadORB(); loadEMC(); }, []);   // ── EMC_V1_LIVE_20261011 ── loadEMC   // ← TSG_V1, TMA_V2, VET_V1, BRK_V1 added

  // ── SCALP_V1 load / update / save ──────────
  async function loadScalp() {
    try {
      const d = await fetchSettings("SCALP_V1");
      setScalpConfig({
        ...DEFAULT_SCALP_CONFIG, ...d,
        trade_execution_mode: d?.trade_execution_mode || "PAPER",
        session: {
          ...DEFAULT_SCALP_CONFIG.session, ...d?.session,
          primary:   { ...DEFAULT_SCALP_CONFIG.session.primary,   ...d?.session?.primary   },
          secondary: { ...DEFAULT_SCALP_CONFIG.session.secondary, ...d?.session?.secondary },
        },
        option_premium: { ...DEFAULT_SCALP_CONFIG.option_premium, ...d?.option_premium },
        quantity:       { ...DEFAULT_SCALP_CONFIG.quantity,       ...d?.quantity       },
      });
    } catch { setScalpConfig({ ...DEFAULT_SCALP_CONFIG }); }
  }

  function updateScalp(path, value) {
    const u = structuredClone(scalpConfig);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setScalpConfig(u);
  }

  async function saveScalp() {
    setScalpSaving(true);
    try {
      await saveStrategyConfig("SCALP_V1", scalpConfig);
      setScalpStatus("success"); setTimeout(() => setScalpStatus(""), 3000);
    } catch {
      setScalpStatus("error");  setTimeout(() => setScalpStatus(""), 3000);
    } finally { setScalpSaving(false); }
  }

  // ── BB_V1 load / update / save ─────────────
  async function loadBB() {
    try {
      const d = await fetchSettings("BB_V1");
      const migratedLots = d?.lots ?? d?.ce_lots ?? d?.pe_lots ?? DEFAULT_BB_CONFIG.lots;
      setBBConfig({
        ...DEFAULT_BB_CONFIG,
        ...d,
        lots: Number(migratedLots),
      });
    } catch { setBBConfig({ ...DEFAULT_BB_CONFIG }); }
  }

  function updateBB(path, value) {
    const u = structuredClone(bbConfig);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setBBConfig(u);
  }

  async function saveBB() {
    if (bbConfig.multiple_targets) {
      const err = lotSplitError(
        bbConfig.lots, bbConfig.lots_leg1, bbConfig.lots_leg2, true
      );
      if (err) { alert(err); return; }
    }
    setBBSaving(true);
    try {
      await saveStrategyConfig("BB_V1", bbConfig);
      setBBStatus("success"); setTimeout(() => setBBStatus(""), 3000);
    } catch {
      setBBStatus("error");  setTimeout(() => setBBStatus(""), 3000);
    } finally { setBBSaving(false); }
  }

  // ── BB_V2 load / update / save ─────────────
  async function loadBBV2() {
    try {
      const d = await fetchSettings("BB_V2");
      setBBV2Config({ ...DEFAULT_BB_V2_CONFIG, ...d });
    } catch {
      setBBV2Config({ ...DEFAULT_BB_V2_CONFIG });
    }
  }

  function updateBBV2(path, value) {
    const u = structuredClone(bbV2Config);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setBBV2Config(u);
  }

  async function saveBBV2() {
    setBBV2Saving(true);
    try {
      await saveStrategyConfig("BB_V2", bbV2Config);
      setBBV2Status("success"); setTimeout(() => setBBV2Status(""), 3000);
    } catch {
      setBBV2Status("error");  setTimeout(() => setBBV2Status(""), 3000);
    } finally { setBBV2Saving(false); }
  }

  // ── Smart lot-split updater (BB_V1) ─────────
  function handleLotsChange(newTotal) {
    const t  = Math.max(1, Number(newTotal));
    const l1 = Math.min(bbConfig.lots_leg1, t - 1) || 1;
    const l2 = t - l1;
    setBBConfig(u => ({ ...u, lots: t, lots_leg1: l1, lots_leg2: l2 }));
  }

  function handleLeg1Change(newLeg1) {
    const l1    = Math.max(1, Number(newLeg1));
    const total = bbConfig.lots;
    const safe1 = Math.min(l1, total - 1);
    setBBConfig(u => ({ ...u, lots_leg1: safe1, lots_leg2: total - safe1 }));
  }

  function handleLeg2Change(newLeg2) {
    const l2    = Math.max(1, Number(newLeg2));
    const total = bbConfig.lots;
    const safe2 = Math.min(l2, total - 1);
    setBBConfig(u => ({ ...u, lots_leg2: safe2, lots_leg1: total - safe2 }));
  }

  // ── HA_V1 load / update / save ─────────────
  async function loadHA() {
    try {
      const d = await fetchSettings("HA_V1");
      setHAConfig({
        ...DEFAULT_HA_CONFIG, ...d,
        target_override: { ...DEFAULT_HA_CONFIG.target_override, ...d?.target_override },
        option_premium:  { ...DEFAULT_HA_CONFIG.option_premium,  ...d?.option_premium  },
        quantity:        { ...DEFAULT_HA_CONFIG.quantity,         ...d?.quantity        },
        session: {
          ...DEFAULT_HA_CONFIG.session, ...d?.session,
          primary:   { ...DEFAULT_HA_CONFIG.session.primary,   ...d?.session?.primary   },
          secondary: { ...DEFAULT_HA_CONFIG.session.secondary, ...d?.session?.secondary },
        },
      });
    } catch { setHAConfig({ ...DEFAULT_HA_CONFIG }); }
  }

  function updateHA(path, value) {
    const u = structuredClone(haConfig);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setHAConfig(u);
  }

  async function saveHA() {
    setHASaving(true);
    try {
      await saveStrategyConfig("HA_V1", haConfig);
      setHAStatus("success"); setTimeout(() => setHAStatus(""), 3000);
    } catch {
      setHAStatus("error");  setTimeout(() => setHAStatus(""), 3000);
    } finally { setHASaving(false); }
  }

  // ── SCALP_V3 load / update / save ──────────
  async function loadScalpV3() {
    try {
      const d = await fetchSettings("SCALP_V3");
      setScalpV3Config({
        ...DEFAULT_SCALP_V3_CONFIG, ...d,
        option_premium: { ...DEFAULT_SCALP_V3_CONFIG.option_premium, ...d?.option_premium },
        quantity:       { ...DEFAULT_SCALP_V3_CONFIG.quantity,       ...d?.quantity       },
        session: {
          ...DEFAULT_SCALP_V3_CONFIG.session, ...d?.session,
          primary:   { ...DEFAULT_SCALP_V3_CONFIG.session.primary,   ...d?.session?.primary   },
          secondary: { ...DEFAULT_SCALP_V3_CONFIG.session.secondary, ...d?.session?.secondary },
        },
      });
    } catch { setScalpV3Config({ ...DEFAULT_SCALP_V3_CONFIG }); }
  }

  function updateScalpV3(path, value) {
    const u = structuredClone(scalpV3Config);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setScalpV3Config(u);
  }

  async function saveScalpV3() {
    setScalpV3Saving(true);
    try {
      await saveStrategyConfig("SCALP_V3", scalpV3Config);
      setScalpV3Status("success"); setTimeout(() => setScalpV3Status(""), 3000);
    } catch {
      setScalpV3Status("error");  setTimeout(() => setScalpV3Status(""), 3000);
    } finally { setScalpV3Saving(false); }
  }
 
  // ── TMA_V1 BEGIN ── load / update / save (PST pattern; nested c1 merged
  // defensively so a partial saved config never renders undefined inputs)
  async function loadTMA() {
    try {
      const d = await fetchSettings("TMA_V1");
      setTmaConfig({
        ...DEFAULT_TMA_CONFIG, ...d,
        quantity: { ...DEFAULT_TMA_CONFIG.quantity, ...(d?.quantity || {}) },
        c1: {
          ...DEFAULT_TMA_CONFIG.c1, ...(d?.c1 || {}),
          sell: { ...DEFAULT_TMA_CONFIG.c1.sell, ...(d?.c1?.sell || {}) },
          buy:  { ...DEFAULT_TMA_CONFIG.c1.buy,  ...(d?.c1?.buy  || {}) },
        },
      });
    } catch { setTmaConfig({ ...DEFAULT_TMA_CONFIG }); }
  }
  function updateTMA(path, value) {
    const u = structuredClone(tmaConfig);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setTmaConfig(u);
  }
  async function saveTMA() {
    setTmaSaving(true);
    try {
      await saveStrategyConfig("TMA_V1", tmaConfig);
      setTmaStatus("success"); setTimeout(() => setTmaStatus(""), 3000);
    } catch {
      setTmaStatus("error");  setTimeout(() => setTmaStatus(""), 3000);
    } finally { setTmaSaving(false); }
  }
  // ── TMA_V1 END ──

  // ── TMA_V2 BEGIN ── load / update / save. The saved payload is merged
  // OVER the defaults, so backend-only keys the UI never renders
  // (xover_exit_ref, ema144_slope_gate) are preserved on save rather than
  // dropped — the UI must not be able to unset a locked study param.
  async function loadTMA2() {
    try {
      const d = await fetchSettings("TMA_V2");
      setTma2Config({
        ...DEFAULT_TMA2_CONFIG, ...d,
        quantity: { ...DEFAULT_TMA2_CONFIG.quantity, ...(d?.quantity || {}) },
        trend_rules: { ...DEFAULT_TMA2_CONFIG.trend_rules, ...(d?.trend_rules || {}) },   // ── TMA2_TREND_RULES_20261211 ──
        weekend_kicker: { ...DEFAULT_TMA2_CONFIG.weekend_kicker, ...(d?.weekend_kicker || {}) },   // ── TMA2_WEEKEND_KICKER_20261214 ──
        s1: {
          ...DEFAULT_TMA2_CONFIG.s1, ...(d?.s1 || {}),
          main:  { ...DEFAULT_TMA2_CONFIG.s1.main,  ...(d?.s1?.main  || {}) },
          hedge: { ...DEFAULT_TMA2_CONFIG.s1.hedge, ...(d?.s1?.hedge || {}) },
        },
      });
    } catch { setTma2Config({ ...DEFAULT_TMA2_CONFIG }); }
  }
  function updateTMA2(path, value) {
    const u = structuredClone(tma2Config);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setTma2Config(u);
  }
  async function saveTMA2() {
    if (tma2TrendRulesError(tma2Config) || tma2KickerError(tma2Config)) { setTma2Status("error"); setTimeout(() => setTma2Status(""), 3000); return; }   // ── TMA2_TREND_RULES_20261211 ──
    setTma2Saving(true);
    try {
      await saveStrategyConfig("TMA_V2", tma2Config);
      setTma2Status("success"); setTimeout(() => setTma2Status(""), 3000);
    } catch {
      setTma2Status("error");  setTimeout(() => setTma2Status(""), 3000);
    } finally { setTma2Saving(false); }
  }
  // ── TMA_V2 END ──

  // ── ORB_V1 BEGIN ── load / update / save. Sealed strategy — the form
  // exposes mode/lots/target only; everything else lives in backend
  // defaults and merges through unharmed.
  async function loadORB() {
    try {
      const d = await fetchSettings("ORB_V1");
      setOrbConfig({ ...DEFAULT_ORB_CONFIG, ...d });
    } catch { setOrbConfig({ ...DEFAULT_ORB_CONFIG }); }
  }
  const updateORB = (k, v) => setOrbConfig((c) => ({ ...c, [k]: v }));
  async function saveORB() {
    // ── ORB_SAVESTATUS_20260905 ── the status pill speaks TOKENS
    // ("success"/"error"), not sentences — "Saved." rendered as ✗ Failed
    // on a save that had actually persisted (found 2026-09-05).
    setOrbSaving(true);
    try {
      await saveStrategyConfig("ORB_V1", orbConfig);
      setOrbStatus("success"); setTimeout(() => setOrbStatus(""), 3000);
    } catch {
      setOrbStatus("error");   setTimeout(() => setOrbStatus(""), 3000);
    } finally { setOrbSaving(false); }
  }
  // ── ORB_V1 END ──
  // ── EMC_V1_LIVE_20261011 BEGIN ── load / update / save (sealed: mode, lots, DTE × lots).
  async function loadEMC() {
    try {
      const d = await fetchSettings("EMC_V1");
      setEmcConfig({ ...DEFAULT_EMC_CONFIG, ...d });
    } catch { setEmcConfig({ ...DEFAULT_EMC_CONFIG }); }
  }
  const updateEMC = (k, v) => setEmcConfig((c) => ({ ...c, [k]: v }));
  async function saveEMC() {
    setEmcSaving(true);
    try {
      await saveStrategyConfig("EMC_V1", emcConfig);
      setEmcStatus("success"); setTimeout(() => setEmcStatus(""), 3000);
    } catch {
      setEmcStatus("error");   setTimeout(() => setEmcStatus(""), 3000);
    } finally { setEmcSaving(false); }
  }
  // ── EMC_V1_LIVE_20261011 END ──
  // ── VET_V1 BEGIN ── load / update / save. Saved payload merged OVER
  // defaults so backend-only frozen keys (signal_tf, range_len, EMA pair,
  // warmup_sessions, wing_mode) survive every save untouched.
  async function loadVET() {
    try {
      const d = await fetchSettings("VET_V1");
      setVetConfig({
        ...DEFAULT_VET_CONFIG, ...d,
        quantity: { ...DEFAULT_VET_CONFIG.quantity, ...(d?.quantity || {}) },
      });
    } catch { setVetConfig({ ...DEFAULT_VET_CONFIG }); }
  }
  function updateVET(path, value) {
    const u = structuredClone(vetConfig);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setVetConfig(u);
  }
  async function saveVET() {
    // ── VET_FLIP_GUARD_20261207 ── never save a window the engine would refuse
    if (vetFlipGuardError(vetConfig)) { setVetStatus("error"); setTimeout(() => setVetStatus(""), 3000); return; }
    // ── VET_STRIKE_DTE_20261210 ── never save a days-to-expiry map the engine would ignore
    if (vetOffsetDteError(vetConfig)) { setVetStatus("error"); setTimeout(() => setVetStatus(""), 3000); return; }
    setVetSaving(true);
    try {
      // ── VET_HEDGE_FIX_20261012 ── hedge_enabled is DERIVED from what the form
      // shows (SELL + Wing Max > 0 → wing ON; 0 → naked). Before this, the flag
      // flipped only when the ₹ field itself was edited, so a SELL config could
      // display "₹3" while trading naked.
      const toSave = { ...vetConfig,
        hedge_enabled: String(vetConfig.leg_action || "").toUpperCase() === "SELL" && Number(vetConfig.hedge_max_premium) > 0 };
      await saveStrategyConfig("VET_V1", toSave);
      setVetConfig(toSave);
      setVetStatus("success"); setTimeout(() => setVetStatus(""), 3000);
    } catch {
      setVetStatus("error");  setTimeout(() => setVetStatus(""), 3000);
    } finally { setVetSaving(false); }
  }
  // ── VET_V1 END ──
  // ── BRK_V1 BEGIN ── load / update / save. Saved payload merged OVER
  // defaults (incl. nested quantity) so backend-only sealed keys survive
  // every save untouched.
  async function loadBRK() {
    try {
      const d = await fetchSettings("BRK_V1");
      setBrkConfig({
        ...DEFAULT_BRK_CONFIG, ...d,
        quantity: { ...DEFAULT_BRK_CONFIG.quantity, ...(d?.quantity || {}) },
      });
    } catch { setBrkConfig({ ...DEFAULT_BRK_CONFIG }); }
  }
  function updateBRK(path, value) {
    const u = structuredClone(brkConfig);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setBrkConfig(u);
  }
  async function saveBRK() {
    setBrkSaving(true);
    try {
      await saveStrategyConfig("BRK_V1", brkConfig);
      setBrkStatus("success"); setTimeout(() => setBrkStatus(""), 3000);
    } catch {
      setBrkStatus("error");  setTimeout(() => setBrkStatus(""), 3000);
    } finally { setBrkSaving(false); }
  }
  // ── BRK_V1 END ──

  // ── TSG_V1 BEGIN ── load / update / save (legs merged by index so a
  // partial saved config never renders undefined leg inputs)
  async function loadTSG() {
    try {
      const d = await fetchSettings("TSG_V1");
      const legs = DEFAULT_TSG_CONFIG.legs.map((dl, i) => ({
        ...dl, ...((d?.legs || [])[i] || {}),
      }));
      setTsgConfig({ ...DEFAULT_TSG_CONFIG, ...d, legs });
    } catch { setTsgConfig({ ...DEFAULT_TSG_CONFIG }); }
  }
  function updateTSG(path, value) {
    const u = structuredClone(tsgConfig);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setTsgConfig(u);
  }
  async function saveTSG() {
    setTsgSaving(true);
    try {
      // ── TSG_SL_PER_LOT_20261015 ── per-lot is the input; mtm_sl is its mirror
      const _slLot = Math.abs(Number(tsgConfig.mtm_sl_per_lot) || 0);
      await saveStrategyConfig("TSG_V1", { ...tsgConfig, mtm_sl_per_lot: _slLot,
        mtm_sl: _slLot * Math.max(1, Number(tsgConfig.lots) || 1) });
      setTsgStatus("success"); setTimeout(() => setTsgStatus(""), 3000);
    } catch {
      setTsgStatus("error");  setTimeout(() => setTsgStatus(""), 3000);
    } finally { setTsgSaving(false); }
  }
  // ── TSG_V1 END ──
  // ── TSG_V2_20261216 BEGIN ── same pattern, own config id
  async function loadTSG2() {
    try {
      const d = await fetchSettings("TSG_V2");
      const legs = DEFAULT_TSG2_CONFIG.legs.map((dl, i) => ({
        ...dl, ...((d?.legs || [])[i] || {}),
      }));
      setTsg2Config({ ...DEFAULT_TSG2_CONFIG, ...d, legs });
    } catch { setTsg2Config({ ...DEFAULT_TSG2_CONFIG }); }
  }
  function updateTSG2(path, value) {
    const u = structuredClone(tsg2Config);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setTsg2Config(u);
  }
  async function saveTSG2() {
    setTsg2Saving(true);
    try {
      const _slLot = Math.abs(Number(tsg2Config.mtm_sl_per_lot) || 0);
      await saveStrategyConfig("TSG_V2", { ...tsg2Config, mtm_sl_per_lot: _slLot,
        mtm_sl: _slLot * Math.max(1, Number(tsg2Config.lots) || 1) });
      setTsg2Status("success"); setTimeout(() => setTsg2Status(""), 3000);
    } catch {
      setTsg2Status("error");  setTimeout(() => setTsg2Status(""), 3000);
    } finally { setTsg2Saving(false); }
  }
  // ── TSG_V2_20261216 END ──


  // ── SCALP_V5 load / update / save ──────────
  async function loadScalpV5() {
    try {
      const d = await fetchSettings("SCALP_V5");
      setScalpV5Config({
        ...DEFAULT_SCALP_V5_CONFIG, ...d,
        option_premium: { ...DEFAULT_SCALP_V5_CONFIG.option_premium, ...d?.option_premium },
        quantity:       { ...DEFAULT_SCALP_V5_CONFIG.quantity,       ...d?.quantity       },
        session: {
          ...DEFAULT_SCALP_V5_CONFIG.session, ...d?.session,
          primary:   { ...DEFAULT_SCALP_V5_CONFIG.session.primary,   ...d?.session?.primary   },
          secondary: { ...DEFAULT_SCALP_V5_CONFIG.session.secondary, ...d?.session?.secondary },
        },
      });
    } catch { setScalpV5Config({ ...DEFAULT_SCALP_V5_CONFIG }); }
  }
 
  function updateScalpV5(path, value) {
    const u = structuredClone(scalpV5Config);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setScalpV5Config(u);
  }
 
  async function saveScalpV5() {
    setScalpV5Saving(true);
    try {
      await saveStrategyConfig("SCALP_V5", scalpV5Config);
      setScalpV5Status("success"); setTimeout(() => setScalpV5Status(""), 3000);
    } catch {
      setScalpV5Status("error");  setTimeout(() => setScalpV5Status(""), 3000);
    } finally { setScalpV5Saving(false); }
  }

  // ── Loading guard ───────────────────────────
  // ── RENDER_GUARD ── every config dereferenced below (mode list, save
  // map, panels) must be non-null here, or the page crashes on first
  // paint before the loaders resolve. Adding a strategy = adding it here.
  if (!scalpConfig || !bbConfig || !bbV2Config || !haConfig || !scalpV3Config || !scalpV5Config || !icConfigs.IC_V1 || !icConfigs.IC_V2 || !icConfigs.IC_V4 || !tmaConfig || !tma2Config || !tsgConfig || !tsg2Config || !vetConfig || !brkConfig || !orbConfig || !emcConfig) {   /* ── EMC_V1_LIVE_20261011 ── emcConfig in the first-paint gate */   // ← TSG_V1, TMA_V2, BRK_V1, ORB_V1 added — ── ORB_BOOTFIX_20260904 ── a config missing from this gate crashes Settings on first paint (orbConfig was null at render)
    return (
      <div style={{ padding: settingsSpacing.xxl, background: colors.bg.page, color: colors.text.primary, minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>   {/* ── THEME_KOLAM_P2_20260906 ── */}
        <span style={{ fontSize: 13, color: colors.text.muted }}>Loading settings…</span>
      </div>
    );
  }

  const multipleTargets = bbConfig.multiple_targets;
  const canEnableMulti  = bbConfig.lots >= 2;
  const splitErr        = lotSplitError(
    bbConfig.lots, bbConfig.lots_leg1, bbConfig.lots_leg2, multipleTargets
  );

  const leg1Options = Array.from({ length: bbConfig.lots - 1 }, (_, i) => i + 1);
  const leg2Options = Array.from({ length: bbConfig.lots - 1 }, (_, i) => i + 1);

  // ── IC load / update / save (IC_SPLIT: every fn takes the sid) ──────
  async function loadIC(sid) {
    const DEF = IC_DEFAULTS[sid];
    try {
      const d = await fetchSettings(sid);
      const legs = Array.isArray(d?.legs) && d.legs.length === 4
        ? DEF.legs.map((dl, i) => ({ ...dl, ...d.legs[i] }))
        : DEF.legs.map((dl) => ({ ...dl }));
      setICConfigs((prev) => ({ ...prev, [sid]: {
        ...structuredClone(DEF), ...d,
        trade_execution_mode: d?.trade_execution_mode || "OFF",
        quantity: { ...DEF.quantity, ...d?.quantity },
        // ── IC_V2 ── deep-merge per-side adjust blocks: a partial saved
        // shape must never clobber unset sub-keys back to undefined.
        adjust: {
          L1: { ...DEF.adjust.L1, ...d?.adjust?.L1 },
          L2: { ...DEF.adjust.L2, ...d?.adjust?.L2 },
        },
        // ── IC4_ICEFIELD_20261211 ── Icefield blocks, deep-merged the same way
        ...(DEF.second_condor ? { second_condor: { ...DEF.second_condor, ...d?.second_condor } } : {}),
        ...(DEF.rsi_hold ? { rsi_hold: { ...DEF.rsi_hold, ...d?.rsi_hold } } : {}),
        legs,
      } }));
    } catch {
      setICConfigs((prev) => ({ ...prev, [sid]: structuredClone(DEF) }));
    }
  }
  function updateIC(sid, path, value) {
    setICConfigs((prev) => {
      const u = structuredClone(prev[sid]);
      path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
      return { ...prev, [sid]: u };
    });
  }
  function updateICLegFor(sid, idx, key, value) {
    setICConfigs((prev) => {
      const u = structuredClone(prev[sid]);
      u.legs[idx][key] = value;
      return { ...prev, [sid]: u };
    });
  }
  // ── IC_V2 ── adjustment block updater (side = "L1" | "L2")
  function updateICAdjustFor(sid, side, key, value) {
    setICConfigs((prev) => {
      const u = structuredClone(prev[sid]);
      if (!u.adjust) u.adjust = structuredClone(IC_DEFAULTS[sid].adjust);
      u.adjust[side][key] = value;
      return { ...prev, [sid]: u };
    });
  }
  async function saveIC(sid) {
    setICSaving((p) => ({ ...p, [sid]: true }));
    try {
      await saveStrategyConfig(sid, icConfigs[sid]);
      setICStatus((p) => ({ ...p, [sid]: "success" }));
      setTimeout(() => setICStatus((p) => ({ ...p, [sid]: "" })), 3000);
    } catch {
      setICStatus((p) => ({ ...p, [sid]: "error" }));
      setTimeout(() => setICStatus((p) => ({ ...p, [sid]: "" })), 3000);
    } finally {
      setICSaving((p) => ({ ...p, [sid]: false }));
    }
  }

  // ── Rail metadata (id + live mode for status dot) ──
  const RAIL = [
    { id: "SCALP_V1", mode: scalpConfig.trade_execution_mode },
    { id: "SCALP_V3", mode: scalpV3Config.trade_execution_mode },
    { id: "SCALP_V5", mode: scalpV5Config.trade_execution_mode },
    { id: "IC_V1",    mode: icConfigs.IC_V1.trade_execution_mode },
    { id: "IC_V2",    mode: icConfigs.IC_V2.trade_execution_mode },
    { id: "IC_V4",    mode: icConfigs.IC_V4.trade_execution_mode },   // ── IC4_ICEFIELD_20261211 ──
    { id: "TMA_V1",   mode: tmaConfig.trade_execution_mode },   // ── TMA_V1 ──
    { id: "TMA_V2",   mode: tma2Config.trade_execution_mode },   // ── TMA_V2 ──
    { id: "VET_V1",   mode: vetConfig.trade_execution_mode },   // ── VET_V1 ──
    { id: "ORB_V1",   mode: orbConfig.trade_execution_mode },   // ── ORB_V1 ──
    { id: "EMC_V1",   mode: emcConfig.trade_execution_mode },   // ── EMC_V1_LIVE_20261011 ──
    { id: "BRK_V1",   mode: brkConfig.trade_execution_mode },   // ── BRK_V1 ──
    { id: "TSG_V1",   mode: tsgConfig.trade_execution_mode },   // ── TSG_V1 ──
    { id: "TSG_V2",   mode: tsg2Config.trade_execution_mode },   // ── TSG_V2_20261216 ──
    { id: "BB_V1",    mode: bbConfig.trade_execution_mode },
    { id: "BB_V2",    mode: bbV2Config.trade_execution_mode },
    { id: "HA_V1",    mode: haConfig.trade_execution_mode },
    { id: "APP",      mode: null },
  ].filter((s) => s.id === "APP" || allowsStrategy(s.id))
    .map((s) => (loadFailed[s.id] ? { ...s, mode: null } : s));   // ── AUDIT_FIXES_20261224 ── (DEF-256) a mode we did not read is not shown

  // ── SETTINGS_OTHERS_20261117 BEGIN ── switched-off strategies (OFF + flat + no trade today, saved
  // state — never the unsaved toggle, so a row does not jump while you edit) fold into ONE "Others"
  // group from two up; App Settings stays last. The group opens while the selection is inside it.
  const [railShown, railOthers] = splitOthers(RAIL.filter((s) => s.id !== "APP"), stratVis.isHidden, (s) => s.id);
  const railApp = RAIL.filter((s) => s.id === "APP");
  const othersHasActive = railOthers.some((s) => s.id === primaryId);
  const othersOpen = railOthersOpen || othersHasActive;
  const toggleRailOthers = () => setRailOthersOpen((o) => {
    const next = othersHasActive ? true : !o;
    try { localStorage.setItem("scalp.settings.othersOpen", next ? "1" : "0"); } catch {}
    return next;
  });
  const othersAccents = railOthers.map((x) => STRATEGY_ACCENT[x.id] || colors.text.muted);
  const othersSub = `${railOthers.length} switched off`
    + (othersHasActive && !railOthersOpen ? ` · ${STRATEGY_META[primaryId]?.name || primaryId}` : "");
  // the default selection never lands inside Others — only a click puts it there
  if (!railPickedRef.current && othersHasActive && railShown.length > 0) {
    setPrimaryId(railShown[0].id);
  }
  const pickRail = (id) => { railPickedRef.current = true; setPrimaryId(id); };
  // ── SETTINGS_OTHERS_20261117 END ──

  if (!RAIL.some((s) => s.id === primaryId)) {
    setPrimaryId(RAIL[0]?.id ?? "APP");
  }

  // ── Detail header props per strategy ──
  const detailProps = {
    SCALP_V1: { mode: scalpConfig.trade_execution_mode, onSave: saveScalp,   saving: scalpSaving,  status: scalpStatus },
    SCALP_V3: { mode: scalpV3Config.trade_execution_mode, onSave: saveScalpV3, saving: scalpV3Saving, status: scalpV3Status },
    SCALP_V5: { mode: scalpV5Config.trade_execution_mode, onSave: saveScalpV5, saving: scalpV5Saving, status: scalpV5Status },
    IC_V1:    { mode: icConfigs.IC_V1.trade_execution_mode, onSave: () => saveIC("IC_V1"), saving: icSaving.IC_V1, status: icStatus.IC_V1 },
    IC_V2:    { mode: icConfigs.IC_V2.trade_execution_mode, onSave: () => saveIC("IC_V2"), saving: icSaving.IC_V2, status: icStatus.IC_V2 },
    IC_V4:    { mode: icConfigs.IC_V4.trade_execution_mode, onSave: () => saveIC("IC_V4"), saving: icSaving.IC_V4, status: icStatus.IC_V4 },   // ── IC4_ICEFIELD_20261211 ──
    TMA_V1:   { mode: tmaConfig.trade_execution_mode,     onSave: saveTMA,     saving: tmaSaving,     status: tmaStatus },   // ── TMA_V1 ──
    TMA_V2:   { mode: tma2Config.trade_execution_mode,    onSave: saveTMA2,    saving: tma2Saving,    status: tma2Status },   // ── TMA_V2 ──
    VET_V1:   { mode: vetConfig.trade_execution_mode,     onSave: saveVET,     saving: vetSaving,     status: vetStatus },   // ── VET_V1 ──
    ORB_V1:   { mode: orbConfig.trade_execution_mode,     onSave: saveORB,     saving: orbSaving,     status: orbStatus },   // ── ORB_V1 ──
    EMC_V1:   { mode: emcConfig.trade_execution_mode,     onSave: saveEMC,     saving: emcSaving,     status: emcStatus },   // ── EMC_V1_LIVE_20261011 ──
    BRK_V1:   { mode: brkConfig.trade_execution_mode,     onSave: saveBRK,     saving: brkSaving,     status: brkStatus },   // ── BRK_V1 ──
    TSG_V1:   { mode: tsgConfig.trade_execution_mode,     onSave: saveTSG,     saving: tsgSaving,     status: tsgStatus },   // ── TSG_V1 ──
    TSG_V2:   { mode: tsg2Config.trade_execution_mode,    onSave: saveTSG2,    saving: tsg2Saving,    status: tsg2Status },   // ── TSG_V2_20261216 ──
    BB_V1:    { mode: bbConfig.trade_execution_mode,     onSave: saveBB,      saving: bbSaving,     status: bbStatus },
    BB_V2:    { mode: bbV2Config.trade_execution_mode,   onSave: saveBBV2,    saving: bbV2Saving,   status: bbV2Status },
    HA_V1:    { mode: haConfig.trade_execution_mode,     onSave: saveHA,      saving: haSaving,     status: haStatus },
  };

  function renderDetailBody(id) {
    switch (id) {
      case "SCALP_V1": return (<>
            <Group title="Execution">
              <Field label="Mode" helper="LIVE = real orders · PAPER = simulated">
                <ModeToggle value={scalpConfig.trade_execution_mode} onChange={(v) => updateScalp(["trade_execution_mode"], v)} />
              </Field>
            </Group>

            <Group title="Risk Management">
              <Field label="Risk Min SL" helper="Skip trade if risk distance is below this">
                <Input type="number" min="0" value={scalpConfig.min_sl_points}
                  onChange={(e) => updateScalp(["min_sl_points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Risk Max SL" helper="0 = disabled · skip trade if risk distance exceeds this">
                <Input type="number" min="0" value={scalpConfig.risk_max_sl_points}
                  onChange={(e) => updateScalp(["risk_max_sl_points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Max SL Cap" helper="0 = disabled · caps the final stop-loss distance">
                <Input type="number" min="0" value={scalpConfig.max_sl_points}
                  onChange={(e) => updateScalp(["max_sl_points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Risk / Reward" helper="Target-to-stop multiplier">
                <Input type="number" step="0.1" min="0" value={scalpConfig.risk_reward_ratio}
                  onChange={(e) => updateScalp(["risk_reward_ratio"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            {/* ── SCALP_V1_LIVE_SETTINGS_20260825 ── redesign gates (sealed
                backtest config: RR 1 · EMA gate 89/30 ≥1 · TP 3.5× · session
                10:00–15:00). Fresh entry is HARDCODED ON in the engine. */}
            <Group title="Signal Gates (Redesign)">
              <Field label="EMA Gate" helper="Sell only when the gate EMA of the premium has FALLEN ≥ min slope over the lookback. Unwarmed slope blocks entries (fail-closed).">
                <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: colors.text.secondary, userSelect: "none", cursor: "pointer" }}>
                  <input type="checkbox" checked={!!scalpConfig.ema_gate?.enabled}
                    onChange={(e) => updateScalp(["ema_gate", "enabled"], e.target.checked)}
                    style={{ width: 13, height: 13, accentColor: colors.primary, flexShrink: 0 }} />
                  Enabled
                </label>
              </Field>
              {!!scalpConfig.ema_gate?.enabled && (<>
                <Field label="Gate EMA Period" helper="Sealed config: 89 · keep ≤ 300 (warmup depth)">
                  <Input type="number" min="10" max="300" value={scalpConfig.ema_gate?.period ?? 144}
                    onChange={(e) => updateScalp(["ema_gate", "period"], Math.max(10, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Slope Lookback (bars)" helper="Slope measured across this many 1-minute bars · sealed: 30">
                  <Input type="number" min="1" value={scalpConfig.ema_gate?.slope_lookback ?? 30}
                    onChange={(e) => updateScalp(["ema_gate", "slope_lookback"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Min Slope (pts)" helper="Required decline over the lookback · sealed: 1">
                  <Input type="number" min="0" step="0.1" value={scalpConfig.ema_gate?.min_slope_pts ?? 0}
                    onChange={(e) => updateScalp(["ema_gate", "min_slope_pts"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </>)}
              <Field label="TP Multiplier" helper="Target sits risk × this below entry · 1 = classic prev-red-low · sealed: 3.5">
                <Input type="number" min="0.5" step="0.1" value={scalpConfig.tp_multiplier ?? 1}
                  onChange={(e) => updateScalp(["tp_multiplier"], Math.max(0.5, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="VWAP Filter" helper="Sell only when the premium closes below its session average by ≥ min pts. OFF in the sealed config (regime-shaped in backtest); available as the labelled challenger.">
                <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: colors.text.secondary, userSelect: "none", cursor: "pointer" }}>
                  <input type="checkbox" checked={!!scalpConfig.vwap_filter?.enabled}
                    onChange={(e) => updateScalp(["vwap_filter", "enabled"], e.target.checked)}
                    style={{ width: 13, height: 13, accentColor: colors.primary, flexShrink: 0 }} />
                  Enabled
                </label>
              </Field>
              {/* ── SCALP_V1_LIVE_CONFIGB_20260827 ── clamp removed: the
                  negative tolerance band is a sealed Config B parameter now,
                  not an unvalidated exploration. NEGATIVE = allow entries up
                  to that many points ABOVE the session average. */}
              {!!scalpConfig.vwap_filter?.enabled && (
                <Field label="Min Pts Below" helper="0 = below by any amount · NEGATIVE = tolerance band, e.g. -10 allows entries within +10 of the session average (Config B)">
                  <Input type="number" step="0.5" value={scalpConfig.vwap_filter?.min_below_pts ?? 0}
                    onChange={(e) => updateScalp(["vwap_filter", "min_below_pts"], Number(e.target.value))}
                    style={{ maxWidth: 120 }} />
                </Field>
              )}
              {/* ── SCALP_V1_LIVE_CONFIGB_20260827 ── ATM skew (Config B).
                  "Sell dearer side" is the validated direction; the original
                  "cheaper" direction lost money on the full corpus and is
                  kept only so historical configs still render. */}
              <Field label="ATM Skew" helper="Compares the ATM call and put of the traded expiry at signal time. Quote failure blocks the entry (fail-closed).">
                <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: colors.text.secondary, userSelect: "none", cursor: "pointer" }}>
                  <input type="checkbox" checked={!!scalpConfig.atm_skew_filter?.enabled}
                    onChange={(e) => updateScalp(["atm_skew_filter", "enabled"], e.target.checked)}
                    style={{ width: 13, height: 13, accentColor: colors.primary, flexShrink: 0 }} />
                  Enabled
                </label>
              </Field>
              {!!scalpConfig.atm_skew_filter?.enabled && (<>
                <Field label="Skew Direction" helper="Config B: sell the dearer side">
                  <Select value={scalpConfig.atm_skew_filter?.invert ? "dearer" : "cheaper"}
                    onChange={(e) => updateScalp(["atm_skew_filter", "invert"], e.target.value === "dearer")}
                    style={{ maxWidth: 200 }}>
                    <option value="dearer">Sell dearer side (Config B)</option>
                    <option value="cheaper">Sell cheaper side (falsified)</option>
                  </Select>
                </Field>
                <Field label="Min Skew Pts" helper="Config B: 0">
                  <Input type="number" min="0" step="0.5" value={scalpConfig.atm_skew_filter?.min_diff_pts ?? 0}
                    onChange={(e) => updateScalp(["atm_skew_filter", "min_diff_pts"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </>)}
            </Group>

            <Group title="Risk Limits (Daily)">
              <div style={{
                marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5,
              }}>
                Daily realised-P&L limits. When hit, no new entries are taken for the
                rest of the day (open trades run to their own exit). 0 = disabled.
              </div>
              <Field label="Max Loss (₹)" helper="Stop new entries after losing this much today. 0 = off">
                <Input type="number" min="0" value={scalpConfig.max_loss}
                  onChange={(e) => updateScalp(["max_loss"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
              <Field label="Max Profit (₹)" helper="Stop new entries after gaining this much today. 0 = off">
                <Input type="number" min="0" value={scalpConfig.max_profit}
                  onChange={(e) => updateScalp(["max_profit"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
            </Group>

            <Group title="Option Premium Filter">
              <Field label="Minimum Premium" helper="Skip options below this price">
                <Input type="number" min="0" value={scalpConfig.option_premium.min}
                  onChange={(e) => updateScalp(["option_premium", "min"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Maximum Premium" helper="Skip options above this price">
                <Input type="number" min="0" value={scalpConfig.option_premium.max}
                  onChange={(e) => updateScalp(["option_premium", "max"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Trading Sessions">
              <Field label="Primary Session" helper="Main trading window">
                <TimeRange
                  startValue={scalpConfig.session.primary.start}
                  endValue={scalpConfig.session.primary.end}
                  onStartChange={(e) => updateScalp(["session", "primary", "start"], e.target.value)}
                  onEndChange={(e)   => updateScalp(["session", "primary", "end"],   e.target.value)} />
              </Field>
              <Field label="Secondary Session">
                <Checkbox
                  checked={scalpConfig.session.secondary.enabled}
                  onChange={(e) => updateScalp(["session", "secondary", "enabled"], e.target.checked)}
                  label="Enable secondary trading window" />
              </Field>
              <Field label="Secondary Times" helper="Active only when secondary is enabled" indent>
                <TimeRange
                  startValue={scalpConfig.session.secondary.start}
                  endValue={scalpConfig.session.secondary.end}
                  disabled={!scalpConfig.session.secondary.enabled}
                  onStartChange={(e) => updateScalp(["session", "secondary", "start"], e.target.value)}
                  onEndChange={(e)   => updateScalp(["session", "secondary", "end"],   e.target.value)} />
              </Field>
            </Group>

            <Group title="Order Quantity">
              <Field label="Number of Lots" helper={`1 lot = ${scalpConfig.quantity.lot_size} units`}>
                <Input type="number" min="1" value={scalpConfig.quantity.lots}
                  onChange={(e) => updateScalp(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>
          
</>);
      case "BB_V1":    return (<>
            {/* ── Execution ── */}
            <Group title="Execution">
              <Field label="Mode" helper="Changes take effect on next trade cycle">
                <ModeToggle value={bbConfig.trade_execution_mode} onChange={(v) => updateBB(["trade_execution_mode"], v)} />
              </Field>
              <Field label="Session Start" helper="Strategy starts scanning after this time">
                <Input type="time" value={bbConfig.session_start}
                  onChange={(e) => updateBB(["session_start"], e.target.value)}
                  style={{ width: 108 }} />
              </Field>
              <Field label="Session End" helper="No new entries after this time">
                <Input type="time" value={bbConfig.session_end}
                  onChange={(e) => updateBB(["session_end"], e.target.value)}
                  style={{ width: 108 }} />
              </Field>
              <Field label="Auto Square-Off" helper="All open positions closed at this time">
                <Input type="time" value={bbConfig.auto_square_off_time}
                  onChange={(e) => updateBB(["auto_square_off_time"], e.target.value)}
                  style={{ width: 108 }} />
              </Field>
            </Group>

            {/* ── Lots ── */}
            <Group title="Order Quantity">
              <Field label="Total Lots" helper="Both CE and PE trades use this lot count">
                <Input type="number" min="1" max="20" value={bbConfig.lots}
                  onChange={(e) => handleLotsChange(e.target.value)}
                  style={{ maxWidth: 100 }} />
              </Field>
            </Group>

            {/* ── Risk Parameters ── */}
            <Group title="Risk Parameters">
              <Field label="Stop Loss %" helper="% of entry price — 0 = disabled. Applied to all legs.">
                <Input type="number" step="0.1" min="0" max="100" value={bbConfig.sl_pct}
                  onChange={(e) => updateBB(["sl_pct"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field
                label="Take Profit %"
                helper={multipleTargets ? "Disabled — using TP1 / TP2 below" : "% of entry price — 0 = disabled"}
              >
                <Input type="number" step="0.1" min="0" max="500"
                  value={bbConfig.tp_pct}
                  disabled={multipleTargets}
                  onChange={(e) => updateBB(["tp_pct"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>
                      
            <Group title="Risk Limits (Daily)">
              <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                Daily realised-P&L limits. When hit, no new entries for the rest of the
                day (open trades run to their own exit). 0 = disabled.
              </div>
              <Field label="Max Loss (₹)" helper="Stop new entries after losing this much today. 0 = off">
                <Input type="number" min="0" value={bbConfig.max_loss}
                  onChange={(e) => updateBB(["max_loss"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
              <Field label="Max Profit (₹)" helper="Stop new entries after gaining this much today. 0 = off">
                <Input type="number" min="0" value={bbConfig.max_profit}
                  onChange={(e) => updateBB(["max_profit"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
            </Group>

            {/* ── Multiple Targets ── */}
            <Group title="Multiple Targets" highlight={multipleTargets}>
              <Field
                label="Enable"
                helper={!canEnableMulti ? "Increase Total Lots to ≥ 2 to enable" : "Split the trade into two legs with separate targets"}
              >
                <Checkbox
                  checked={multipleTargets}
                  disabled={!canEnableMulti}
                  onChange={(e) => {
                    const enabled = e.target.checked;
                    if (enabled) {
                      const total = bbConfig.lots;
                      const l1    = Math.max(1, Math.floor(total / 2));
                      const l2    = total - l1;
                      setBBConfig(u => ({ ...u, multiple_targets: true, lots_leg1: l1, lots_leg2: l2 }));
                    } else {
                      updateBB(["multiple_targets"], false);
                    }
                  }}
                  label="Multiple Targets"
                />
              </Field>

              <Field label="Target 1 %" helper="Take profit % for the first leg (book partial profit)" indent>
                <Input type="number" step="0.1" min="1" max="500"
                  value={bbConfig.tp1_pct}
                  disabled={!multipleTargets}
                  onChange={(e) => updateBB(["tp1_pct"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>

              <Field label="Target 2 %" helper="Take profit % for the runner leg (must be ≥ Target 1)" indent>
                <Input type="number" step="0.1" min="1" max="1000"
                  value={bbConfig.tp2_pct}
                  disabled={!multipleTargets}
                  onChange={(e) => updateBB(["tp2_pct"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
                {multipleTargets && bbConfig.tp2_pct < bbConfig.tp1_pct && (
                  <div style={{ fontSize: 10, color: colors.warning, marginTop: 3 }}>
                    ⚠ Target 2 is lower than Target 1
                  </div>
                )}
              </Field>

              <Field
                label="Leg 1 Lots"
                helper="Lots to close at Target 1"
                indent
                error={splitErr && multipleTargets ? splitErr : null}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {multipleTargets && bbConfig.lots >= 2 ? (
                    <Select
                      value={bbConfig.lots_leg1}
                      onChange={(e) => handleLeg1Change(Number(e.target.value))}
                      disabled={!multipleTargets}
                      style={{ maxWidth: 100 }}
                    >
                      {leg1Options.map((n) => (
                        <option key={n} value={n}>{n} lot{n > 1 ? "s" : ""}</option>
                      ))}
                    </Select>
                  ) : (
                    <Input type="number" min="1" value={bbConfig.lots_leg1} disabled style={{ maxWidth: 100 }} />
                  )}
                  <span style={{ fontSize: 11, color: colors.text.muted }}>of {bbConfig.lots} total</span>
                </div>
              </Field>

              <Field label="Leg 2 Lots" helper="Remaining lots — runs to Target 2 (auto-calculated)" indent>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <Input type="number" value={bbConfig.lots_leg2} disabled style={{ maxWidth: 100, opacity: 0.7 }} />
                  <span style={{ fontSize: 11, color: colors.text.muted }}>lots (auto)</span>
                </div>
              </Field>

              <Field label="Trailing SL" helper="After Target 1 is hit, move Leg 2 stop loss to breakeven (entry price)" indent>
                <Checkbox
                  checked={bbConfig.trailing_sl}
                  disabled={!multipleTargets}
                  onChange={(e) => updateBB(["trailing_sl"], e.target.checked)}
                  label="Move Leg 2 SL to breakeven after Target 1 hit"
                />
              </Field>
            </Group>

            {/* ── Trade Filters ── */}
            <Group title="Trade Filters">
              <Field label="Max Premium (₹)" helper="Skip options above this price">
                <Input type="number" min="1" value={bbConfig.max_premium}
                  onChange={(e) => updateBB(["max_premium"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Max Trades / Side" helper="CE and PE limits are independent">
                <Input type="number" min="1" max="10" value={bbConfig.max_trades_per_side}
                  onChange={(e) => updateBB(["max_trades_per_side"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            {/* ── Exit Criteria ── */}
            <Group title="Exit Criteria">
              <Field
                label="Exit Gap"
                helper="Exit when candle close is within this many points of the exit level. 0 = exact level."
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <Input
                    type="number" min="0" max="100" step="1"
                    value={bbConfig.st_exit_gap ?? 30}
                    onChange={(e) => {
                      const raw = Number(e.target.value);
                      const val = isNaN(raw) ? 30 : Math.min(100, Math.max(0, raw));
                      updateBB(["st_exit_gap"], val);
                    }}
                    style={{ maxWidth: 100 }}
                  />
                  <span style={{ fontSize: 11, color: colors.text.muted }}>points (0 – 100)</span>
                </div>
              </Field>
            </Group>


</>);
      case "BB_V2":    return (<>
            <Group title="Execution">
              <Field label="Mode" helper="LIVE = real orders · PAPER = simulated">
                <ModeToggle
                  value={bbV2Config.trade_execution_mode}
                  onChange={(v) => updateBBV2(["trade_execution_mode"], v)}
                />
              </Field>
              <Field label="Session Start">
                <Input type="time" value={bbV2Config.session_start}
                  onChange={(e) => updateBBV2(["session_start"], e.target.value)}
                  style={{ width: 108 }} />
              </Field>
              <Field label="Session End">
                <Input type="time" value={bbV2Config.session_end}
                  onChange={(e) => updateBBV2(["session_end"], e.target.value)}
                  style={{ width: 108 }} />
              </Field>
              <Field label="Auto Square-Off">
                <Input type="time" value={bbV2Config.auto_square_off_time}
                  onChange={(e) => updateBBV2(["auto_square_off_time"], e.target.value)}
                  style={{ width: 108 }} />
              </Field>
            </Group>

            <Group title="Risk Parameters">
              <Field label="Stop Loss %" helper="% of entry price">
                <Input type="number" step="0.1" min="0" max="100"
                  value={bbV2Config.sl_pct}
                  onChange={(e) => updateBBV2(["sl_pct"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Take Profit %" helper="% of entry price">
                <Input type="number" step="0.1" min="0" max="100"
                  value={bbV2Config.tp_pct}
                  onChange={(e) => updateBBV2(["tp_pct"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Trade Filters">
              <Field label="Max Premium (₹)">
                <Input type="number" min="1" value={bbV2Config.max_premium}
                  onChange={(e) => updateBBV2(["max_premium"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Max Trades / Side">
                <Input type="number" min="1" max="10" value={bbV2Config.max_trades_per_side}
                  onChange={(e) => updateBBV2(["max_trades_per_side"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="CE Lots">
                <Input type="number" min="1" value={bbV2Config.ce_lots}
                  onChange={(e) => updateBBV2(["ce_lots"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="PE Lots">
                <Input type="number" min="1" value={bbV2Config.pe_lots}
                  onChange={(e) => updateBBV2(["pe_lots"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Risk Limits (Daily)">
              <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                Daily realised-P&L limits. When hit, no new entries for the rest of the
                day (open trades run to their own exit). 0 = disabled.
              </div>
              <Field label="Max Loss (₹)" helper="Stop new entries after losing this much today. 0 = off">
                <Input type="number" min="0" value={bbV2Config.max_loss}
                  onChange={(e) => updateBBV2(["max_loss"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
              <Field label="Max Profit (₹)" helper="Stop new entries after gaining this much today. 0 = off">
                <Input type="number" min="0" value={bbV2Config.max_profit}
                  onChange={(e) => updateBBV2(["max_profit"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
            </Group>

          
</>);
      case "HA_V1":    return (<>
            {/* ── Execution ──
                OFF keeps data collection running while suppressing NEW entries.
                Any open trade still exits normally. */}
            <Group title="Execution">
              <Field label="Mode" helper="LIVE = real orders · PAPER = simulated · OFF = no new entries">
                <ModeToggle
                  value={haConfig.trade_execution_mode}
                  onChange={(v) => updateHA(["trade_execution_mode"], v)}
                  modes={ALL_MODES}
                />
              </Field>
              {haConfig.trade_execution_mode === "OFF" && (
                <div style={{
                  marginTop: spacing.sm,
                  padding: spacing.sm,
                  background: "rgba(148,163,184,0.08)",
                  border: "1px solid rgba(148,163,184,0.25)",
                  borderRadius: 5,
                  fontSize: 11,
                  color: colors.text.muted,
                  lineHeight: 1.6,
                }}>
                  <strong style={{ color: colors.text.secondary }}>⏸ OFF</strong> — the
                  strategy takes <strong>no new entries</strong>. Any trade that
                  is already open will still be managed to its TP / SL / EOD exit.
                </div>
              )}
              <Field label="Trade Side" helper="Which option sides to trade">
                <SideToggle value={haConfig.trade_side_mode} onChange={(v) => updateHA(["trade_side_mode"], v)} />
              </Field>
            </Group>

            {/* ── Risk Management ── */}
            <Group title="Risk Management">
              <Field
                label="Risk : Reward"
                helper={haConfig.target_override?.enabled
                  ? "Disabled — using fixed target points below"
                  : "Target-to-stop multiplier. Default 1:2"}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ fontSize: 12, color: colors.text.muted }}>1 :</span>
                  <Input
                    type="number" step="0.1" min="0.1"
                    value={haConfig.risk_reward_ratio}
                    disabled={haConfig.target_override?.enabled}
                    onChange={(e) => updateHA(["risk_reward_ratio"], Math.max(0.1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }}
                  />
                </div>
              </Field>

              {/* ── Fixed Target Override ── */}
              <Field label="Fixed Target Override">
                <Checkbox
                  checked={haConfig.target_override?.enabled ?? false}
                  onChange={(e) => updateHA(["target_override", "enabled"], e.target.checked)}
                  label="Use fixed target points instead of R:R" />
              </Field>
              <Field
                label="Target Points"
                helper="TP = entry price + this value. Active only when override is on."
                indent
              >
                <Input
                  type="number" min="0" step="0.5"
                  disabled={!haConfig.target_override?.enabled}
                  value={haConfig.target_override?.points ?? 0}
                  onChange={(e) => updateHA(["target_override", "points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }}
                />
              </Field>

              <Field
                label="Min SL (points)"
                helper="Skip entry if the signal SL distance (entry − SL) is below this. 0 = disabled."
              >
                <Input type="number" min="0" step="0.5" value={haConfig.min_sl_points}
                  onChange={(e) => updateHA(["min_sl_points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>

              <Field label="Max Trades / Side" helper="Daily ceiling per CE or PE side">
                <Input type="number" min="1" max="20" value={haConfig.max_trades_per_side}
                  onChange={(e) => updateHA(["max_trades_per_side"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>

              {/* ── HA_COND_FILTER BEGIN ── entry-condition multi-select.
                  Applies in BOTH PAPER and LIVE (gate sits in the shared
                  signal path in ha_tick_engine, before arbitration). The last
                  enabled chip cannot be turned off — empty is ambiguous; the
                  backend treats absent/empty as ALL, so we never persist one. */}
              <Field label="Entry Conditions"
                helper="Only selected conditions may enter (PAPER and LIVE). At least one must stay on.">
                <div style={{ display: "flex", gap: 8 }}>
                  {["COND1", "COND2", "COND3"].map((cond) => {
                    const list = Array.isArray(haConfig.entry_conditions) && haConfig.entry_conditions.length
                      ? haConfig.entry_conditions : ["COND1", "COND2", "COND3"];
                    const on = list.includes(cond);
                    const lastOn = on && list.length === 1;
                    return (
                      <button key={cond} type="button"
                        title={lastOn ? "At least one condition must stay enabled" : cond}
                        onClick={() => {
                          if (lastOn) return;   /* never allow an empty set */
                          const next = on
                            ? list.filter((x) => x !== cond)
                            : ["COND1", "COND2", "COND3"].filter((x) => list.includes(x) || x === cond);
                          updateHA(["entry_conditions"], next);
                        }}
                        style={{
                          padding: "6px 14px", borderRadius: 6, fontSize: 13, fontWeight: 700,
                          cursor: lastOn ? "not-allowed" : "pointer",
                          border: `1px solid ${on ? colors.primary : colors.border.light}`,   /* ── THEME_PHASE2B_20260831 ── */
                          background: on ? "rgba(59,130,246,0.15)" : "transparent",
                          color: on ? colors.primary : colors.text.tertiary,
                          opacity: lastOn ? 0.8 : 1,
                        }}>
                        {cond.replace("COND", "C")}
                      </button>
                    );
                  })}
                </div>
              </Field>
              {/* ── HA_COND_FILTER END ── */}
            </Group>

            {/* ── Option Premium Filter ── */}
            <Group title="Option Premium Filter">
              <Field label="Minimum Premium" helper="Skip options below this price">
                <Input type="number" min="0" value={haConfig.option_premium.min}
                  onChange={(e) => updateHA(["option_premium", "min"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Maximum Premium" helper="Skip options above this price">
                <Input type="number" min="0" value={haConfig.option_premium.max}
                  onChange={(e) => updateHA(["option_premium", "max"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            {/* ── Order Quantity ── */}
            <Group title="Order Quantity">
              <Field label="Number of Lots" helper={`1 lot = ${haConfig.quantity.lot_size} units`}>
                <Input type="number" min="1" value={haConfig.quantity.lots}
                  onChange={(e) => updateHA(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Risk Limits (Daily)">
              <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                Daily realised-P&L limits. When hit, no new entries for the rest of the
                day (open trades run to their own exit). 0 = disabled.
              </div>
              <Field label="Max Loss (₹)" helper="Stop new entries after losing this much today. 0 = off">
                <Input type="number" min="0" value={haConfig.max_loss}
                  onChange={(e) => updateHA(["max_loss"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
              <Field label="Max Profit (₹)" helper="Stop new entries after gaining this much today. 0 = off">
                <Input type="number" min="0" value={haConfig.max_profit}
                  onChange={(e) => updateHA(["max_profit"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
            </Group>

            {/* ── Trading Sessions ── */}
            <Group title="Trading Sessions">
              <Field label="Primary Session" helper="Entry window">
                <TimeRange
                  startValue={haConfig.session.primary.start}
                  endValue={haConfig.session.primary.end}
                  onStartChange={(e) => updateHA(["session", "primary", "start"], e.target.value)}
                  onEndChange={(e)   => updateHA(["session", "primary", "end"],   e.target.value)} />
              </Field>
              <Field label="Secondary Session">
                <Checkbox
                  checked={haConfig.session.secondary.enabled}
                  onChange={(e) => updateHA(["session", "secondary", "enabled"], e.target.checked)}
                  label="Enable secondary trading window" />
              </Field>
              <Field label="Secondary Times" helper="Active only when secondary is enabled" indent>
                <TimeRange
                  startValue={haConfig.session.secondary.start}
                  endValue={haConfig.session.secondary.end}
                  disabled={!haConfig.session.secondary.enabled}
                  onStartChange={(e) => updateHA(["session", "secondary", "start"], e.target.value)}
                  onEndChange={(e)   => updateHA(["session", "secondary", "end"],   e.target.value)} />
              </Field>
            </Group>
          
</>);
      case "TMA_V1": return (<>
              {/* ── TMA_V1 BEGIN ── Redesigned 2026-07-20 to the IC_V1 layout
                  system (Group / Field / Input / Select), replacing the
                  hand-rolled grid. Signal params (EMA 5/13/89 @5m) stay
                  absent by design — fixed for backtest parity, and the
                  house convention is that indicator names aren't exposed. */}
              <Group title="Execution">
                <Field label="Mode" helper="PAPER = simulated at candle closes · LIVE = real orders (hedge bought first, GTT stop, cancel-verified exits). Applies from the NEXT entry — an open position keeps the mode it was opened with.">
                  <ModeToggle value={tmaConfig.trade_execution_mode}
                    onChange={(v) => updateTMA(["trade_execution_mode"], v)} />
                </Field>
                <Field label="Trade Mode" helper="INTRADAY squares off every day at Exit Time · POSITIONAL carries overnight and hard-closes only on the contract's expiry day">
                  <Select value={tmaConfig.trade_mode}
                    onChange={(e) => updateTMA(["trade_mode"], e.target.value)}
                    style={{ maxWidth: 210 }}>
                    <option value="INTRADAY">INTRADAY — square off daily</option>
                    <option value="POSITIONAL">POSITIONAL — carry to expiry</option>
                  </Select>
                </Field>
                <Field label="Entry Window" helper="New entries only. Signals outside this window are logged and skipped; exits and monitoring continue past it.">
                  <TimeRange
                    startValue={tmaConfig.session_start}
                    endValue={tmaConfig.session_end}
                    onStartChange={(e) => updateTMA(["session_start"], e.target.value)}
                    onEndChange={(e) => updateTMA(["session_end"], e.target.value)} />
                </Field>
                <Field label="Exit Time" helper="EOD square-off (INTRADAY, and POSITIONAL on expiry day). Also the moment the negative-mark cut is evaluated.">
                  <Input value={tmaConfig.exit_time}
                    onChange={(e) => updateTMA(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Max Trades/Day" helper="0 = unlimited. One spread is open at a time regardless.">
                  <Input type="number" min="0" value={tmaConfig.c1.max_trades_per_day}
                    onChange={(e) => updateTMA(["c1", "max_trades_per_day"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                {/* WINDOW_GUARD — the loop ABORTS at boot (no trading, log-only)
                    unless start < end ≤ exit. Surface it here rather than let
                    a saved config silently kill tomorrow's session. */}
                {!(hmToMinUI(tmaConfig.session_start) < hmToMinUI(tmaConfig.session_end)
                   && hmToMinUI(tmaConfig.session_end) <= hmToMinUI(tmaConfig.exit_time)) && (
                  <div style={{ marginTop: spacing.xs, padding: "8px 10px", borderRadius: 6,
                    background: "#7f1d1d33", border: "1px solid #ef444466",
                    fontSize: 11, color: "#fca5a5", lineHeight: 1.5 }}>
                    Invalid window: entry start must be earlier than entry end, and entry end
                    no later than exit time. TMA will refuse to trade at next start-up.
                  </div>
                )}
              </Group>

              <Group title="Legs (sell = monitored · hedge = follows)">
                <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  Strike = highest premium ≤ cap, priced on the candle before the signal. The
                  SELL leg goes on the side OPPOSITE the trend and carries every exit (stop,
                  target, trend reversal, EOD); the hedge is the same side, deeper OTM, and
                  exits in the same minute. Both legs must be sized — the spread is
                  all-or-nothing. Stop/target 0 disables that level.
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "72px minmax(64px, 1fr) minmax(64px, 1fr) minmax(126px, 1fr) minmax(126px, 1fr)", gap: 6, alignItems: "center", fontSize: 11, overflowX: "auto", paddingBottom: 2 /* ── PHONE_FIT_20261215 ── */ }}>
                  <span style={{ color: colors.text.muted }}>Leg</span>
                  <span style={{ color: colors.text.muted }}>Lots</span>
                  <span style={{ color: colors.text.muted }}>Prem ≤ ₹</span>
                  <span style={{ color: colors.text.muted }}>SL</span>
                  <span style={{ color: colors.text.muted }}>TP</span>

                  <span style={{ fontWeight: 700, color: "#ef4444" }}>SELL</span>
                  <Input type="number" min="1" value={tmaConfig.c1.sell.lots}
                    onChange={(e) => updateTMA(["c1", "sell", "lots"], Math.max(1, Number(e.target.value)))} />
                  <Input type="number" min="0" step="0.5" value={tmaConfig.c1.sell.premium_max}
                    onChange={(e) => updateTMA(["c1", "sell", "premium_max"], Math.max(0, Number(e.target.value)))} />
                  <div style={{ display: "flex", gap: 3 }}>
                    <Input type="number" min="0" value={tmaConfig.c1.sell.sl_pct}
                      onChange={(e) => updateTMA(["c1", "sell", "sl_pct"], Math.max(0, Number(e.target.value)))} />
                    <Select value={tmaConfig.c1.sell.sl_unit}
                      onChange={(e) => updateTMA(["c1", "sell", "sl_unit"], e.target.value)} style={{ width: 62 }}>
                      <option value="PCT">%</option><option value="PTS">pts</option><option value="ABS">₹</option>
                    </Select>
                  </div>
                  <div style={{ display: "flex", gap: 3 }}>
                    <Input type="number" min="0" value={tmaConfig.c1.sell.tp_pct}
                      onChange={(e) => updateTMA(["c1", "sell", "tp_pct"], Math.max(0, Number(e.target.value)))} />
                    <Select value={tmaConfig.c1.sell.tp_unit}
                      onChange={(e) => updateTMA(["c1", "sell", "tp_unit"], e.target.value)} style={{ width: 62 }}>
                      <option value="PCT">%</option><option value="PTS">pts</option><option value="ABS">₹</option>
                    </Select>
                  </div>

                  <span style={{ fontWeight: 700, color: "#10b981" }}>HEDGE</span>
                  <Input type="number" min="1" value={tmaConfig.c1.buy.lots}
                    onChange={(e) => updateTMA(["c1", "buy", "lots"], Math.max(1, Number(e.target.value)))} />
                  <Input type="number" min="0" step="0.5" value={tmaConfig.c1.buy.premium_max}
                    onChange={(e) => updateTMA(["c1", "buy", "premium_max"], Math.max(0, Number(e.target.value)))} />
                  <span style={{ fontSize: 10, color: colors.text.muted }}>follows sell</span>
                  <span style={{ fontSize: 10, color: colors.text.muted }}>follows sell</span>
                </div>
                <div style={{ marginTop: spacing.sm, fontSize: 10, color: colors.text.muted, lineHeight: 1.5 }}>
                  Units: % of the sold entry premium · pts from entry · ₹ absolute level. An
                  absolute level on the wrong side of entry is ignored rather than fired.
                </div>
              </Group>

              <Group title="Sizing & Ops">
                <Field label="Lot Size" helper="NIFTY lot size (65). Update here on an NSE revision — never hardcoded.">
                  <Input type="number" min="1" value={tmaConfig.quantity.lot_size}
                    onChange={(e) => updateTMA(["quantity", "lot_size"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Margin Guard" helper="Basket-margin check before entry. Confirmed shortfall (available < required × 1.25) blocks the entry; API errors fail OPEN (advisory).">
                  <input type="checkbox" checked={!!tmaConfig.margin_guard}
                    onChange={(e) => updateTMA(["margin_guard"], e.target.checked)} />
                </Field>
                <Field label="Hedge Fallback" helper="If NO strike sits under the hedge cap: ON = take the cheapest real strike (flagged on the dashboard) · OFF = skip the signal. There is no synthetic hedge.">
                  <input type="checkbox" checked={tmaConfig.wing_mode === "real_fallback"}
                    onChange={(e) => updateTMA(["wing_mode"], e.target.checked ? "real_fallback" : "skip")} />
                </Field>
                {/* AT_EOD_DAILY — mirrors the backtest's "At EOD time, daily"
                    dropdown (carry all / cut losers). A disabled checkbox read
                    as "missing option" (2026-07-21); an explicit two-choice
                    control that only renders for POSITIONAL is clearer, and
                    INTRADAY gets a plain statement of what it does instead. */}
                {tmaConfig.trade_mode === "POSITIONAL" ? (
                  <Field label="At EOD, Daily" helper="Evaluated at Exit Time on every carried day (not on the contract's expiry day, which always squares off).">
                    <Select value={tmaConfig.cut_neg_mtm_eod ? "ON" : "OFF"}
                      onChange={(e) => updateTMA(["cut_neg_mtm_eod"], e.target.value === "ON")}
                      style={{ maxWidth: 230 }}>
                      <option value="OFF">Carry all overnight</option>
                      <option value="ON">Cut losers, carry winners</option>
                    </Select>
                  </Field>
                ) : (
                  <Field label="At EOD, Daily" helper="INTRADAY squares off every position at Exit Time — nothing is carried, so there is nothing to cut.">
                    <span style={{ fontSize: 12, color: colors.text.muted }}>Square off everything</span>
                  </Field>
                )}
              </Group>
              {/* ── TMA_V1 END ── */}
      </>);

      case "BRK_V1": return (<>
              {/* ── BRK_V1 BEGIN ── Sealed Config A; the only decisions a
                  user makes are mode, size and whether Config B's second
                  session runs. Frozen and NOT rendered: select 09:25 <₹180,
                  break ≥₹180 (09:29 close), buy 09:30, SL −16 / TP +46,
                  EOD 15:15 — changing those leaves the seal. */}
              <Group title="Execution">
                <Field label="Mode" helper="PAPER = simulated at 1m closes · LIVE = real orders; SL+TP ride as ONE OCO GTT at the broker, cancelled-verified before any engine exit.">
                  <ModeToggle value={brkConfig.trade_execution_mode}
                    onChange={(v) => updateBRK(["trade_execution_mode"], v)} />
                </Field>
                <Field label="Lots" helper="65 qty per lot. Sealed evidence is per-lot linear: net ₹1.20L / DD ₹28.8K per lot over 2020-08..2026-08.">
                  <input type="number" min={1} max={100}
                    value={brkConfig.quantity.lots}
                    onChange={(e) => updateBRK(["quantity", "lots"], Math.max(1, parseInt(e.target.value || "1", 10)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                {/* ── DTE_LOT_MULT_LIVE_20260911 ── */}
                <Field label="DTE × lots (0 = skip day)" helper={"DEFAULT 1:0, 2:0, 3:0, 4:0 = BRK trades EXPIRY DAY ONLY. 2020–26 split-half: BRK's edge is confined to 0DTE (net/DD 7.1 / 4.4 by half); on 1–3DTE it earns ₹4.8L in six years at net/DD 1.5. ORB takes the other days. " + DTE_HELP}>
                  <DteMultInput value={brkConfig.dte_lot_mult} onCommit={(o) => updateBRK(["dte_lot_mult"], o)} style={{ maxWidth: 220 }} />
                </Field>
              </Group>
              <Group title="Second session (Config B)">
                <Field label="Enable 10:25 window" helper="Config B: a second selection at 10:25, decision at 10:30 — same levels, same SL/TP. Backtest: +₹4.6L combined, BUT the slice is 2020/2024-weighted and NEGATIVE through 2026. Paper mandate: track the BRK·S2 slice separately; if it stays negative after a full paper quarter, switch this OFF.">
                  <input type="checkbox" checked={!!brkConfig.s2_enabled}
                    onChange={(e) => updateBRK(["s2_enabled"], e.target.checked)} />
                </Field>
                {brkConfig.s2_enabled && (<>
                  <Field label="Only if flat" helper="Skip the 10:30 decision minute while the morning trade is still open — capital is never doubled. Part of the sealed Config B; leave ON.">
                    <input type="checkbox" checked={!!brkConfig.s2_only_if_flat}
                      onChange={(e) => updateBRK(["s2_only_if_flat"], e.target.checked)} />
                  </Field>
                  <Field label="Only after a losing morning" helper="The second shot only redeploys after the morning LOST (or never traded). A profitable morning ends the day. Part of the sealed Config B; leave ON.">
                    <input type="checkbox" checked={!!brkConfig.s2_only_if_loss}
                      onChange={(e) => updateBRK(["s2_only_if_loss"], e.target.checked)} />
                  </Field>
                </>)}
              </Group>
              <Group title="Sealed (read-only)">
                <div style={{ fontSize: 12, color: colors.text.muted, lineHeight: 1.7 }}>
                  Select 09:25 nearest-below ₹180 (CE + PE) · buy the side whose 09:29 close holds ≥₹180, at 09:30 · SL −16 / TP +46 premium pts · EOD 15:15 · one trade per session · expected weekly only.
                  <div style={{ marginTop: 6 }}>Evidence, falsified levers and the paper mandate: <i>BRK_V1_Strategy_Bible_20260902.pdf</i>.</div>
                </div>
              </Group>
              {/* ── BRK_V1 END ── */}
            </>);
      case "ORB_V1": return (<>
              {/* ── ORB_V1 BEGIN ── sealed strategy — three knobs only. */}
              <div style={{ fontSize: 12, marginBottom: 10, opacity: 0.85 }}>
                Static 15m opening-range breakout on NIFTY, long weekly options.
                Entries ≤12:00, everything closed by 13:00, spot stop 0.04%
                evaluated on 1m closes, max 2 trades/day (never reduce — the two
                daily trades hedge each other's regimes). All of that is SEALED;
                only the three fields below are meant to change.
              </div>
              <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginBottom: 10 }}>
                <label style={{ fontSize: 12 }}>Mode<br/>
                  <select value={orbConfig.trade_execution_mode}
                          onChange={(e) => updateORB("trade_execution_mode", e.target.value)}>
                    <option value="OFF">OFF</option>
                    <option value="PAPER">PAPER</option>
                    <option value="LIVE">LIVE</option>
                    <option value="PAPER_LIVE">PAPER+LIVE</option>{/* ── FLEET_MODES_20260923 ── */}
                  </select>
                </label>
                <label style={{ fontSize: 12 }}>Lots<br/>
                  <input type="number" min="1" style={{ width: 70 }} value={orbConfig.lots}
                         onChange={(e) => updateORB("lots", Number(e.target.value) || 1)} />
                </label>
                {/* ── DTE_LOT_MULT_LIVE_20260911 ── */}
                <label style={{ fontSize: 12 }} title={"DEFAULT 0:0 = ORB SKIPS EXPIRY DAY. 2024–26 ORB 0DTE net/DD 0.08 (₹29k in 2.6 years) while BRK 0DTE made ₹3.9L on the same days — BRK takes expiry day, ORB the other four. ORB 4DTE is its strongest day (net/DD 21). " + DTE_HELP}>DTE × lots (0 = skip)<br/>
                  <DteMultInput value={orbConfig.dte_lot_mult} onCommit={(o) => updateORB("dte_lot_mult", o)} style={{ width: 200 }} />
                </label>
                <label style={{ fontSize: 12 }}>Profit target<br/>
                  <select value={Number(orbConfig.target_value)}
                          onChange={(e) => updateORB("target_value", Number(e.target.value))}>
                    <option value={50}>Config A — +50% (risk-first)</option>
                    <option value={60}>Config B — +60% (profit-first)</option>
                  </select>
                </label>
              </div>
              <div style={{ fontSize: 11, opacity: 0.7, marginBottom: 8 }}>
                Promotion gate: ≥2 expiry cycles of PAPER with paper-vs-backtest
                parity before LIVE. Full doctrine: <i>docs/ORB_V1_BIBLE.pdf</i>.
              </div>
              {/* ── ORB_V1 END ── */}
            </>);
      case "EMC_V1": return (<>
              {/* ── EMC_V1_LIVE_20261011 BEGIN ── sealed strategy — mode, lots, DTE × lots only. */}
              <div style={{ fontSize: 12, marginBottom: 10, opacity: 0.85 }}>
                "Ember": a NIFTY 5-minute EMA7/EMA20 cross (on candle close) arms the weekly CE (up) or PE (down)
                with the highest premium in ₹150–200; it is bought once its own 5-minute EMA7 is on the trend's side of
                its EMA20. SL −31 / TP +100 premium pts, exit on the opposite spot cross, no setups armed 09:30–10:59,
                no new entries from 14:00, stop after 4 losing trades, flat by 15:15. {/* ── EMC_E_SEAL_20261212 ── */}Edition E
                (12 Dec 2026): a cross arms only once EMA7 is 0.0075 % past EMA20; after a target the same side is armed
                again; a setup from before 09:30 does not enter inside the 09:30–11:00 blackout; on expiry day the SL is
                18 pts and there are no new entries from 13:15. All of that is SEALED; only the three fields below are
                meant to change.
              </div>
              <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginBottom: 10 }}>
                <label style={{ fontSize: 12 }}>Mode<br/>
                  <select value={emcConfig.trade_execution_mode}
                          onChange={(e) => updateEMC("trade_execution_mode", e.target.value)}>
                    <option value="OFF">OFF</option>
                    <option value="PAPER">PAPER</option>
                    <option value="LIVE">LIVE</option>
                    <option value="PAPER_LIVE">PAPER+LIVE</option>
                  </select>
                </label>
                <label style={{ fontSize: 12 }}>Lots<br/>
                  <input type="number" min="1" style={{ width: 70 }} value={emcConfig.lots}
                         onChange={(e) => updateEMC("lots", Number(e.target.value) || 1)} />
                </label>
                <label style={{ fontSize: 12 }} title={"Blank = every day at base lots. " + DTE_HELP}>DTE × lots (0 = skip)<br/>
                  <DteMultInput value={emcConfig.dte_lot_mult} onCommit={(o) => updateEMC("dte_lot_mult", o)} style={{ width: 200 }} />
                </label>
              </div>
              <div style={{ fontSize: 11, opacity: 0.7, marginBottom: 8 }}>
                Mode and lots apply from the NEXT entry (an open position keeps the mode and size it was opened with);
                DTE × lots is read once when the day arms. OFF stops new entries and an open position is still managed
                to its exit. Engine exits only (no broker-side stop while the app is down). Promotion gate: one month of PAPER with realised slippage and
                expectancy measured against the backtest's ₹3,562/trade (Edition E, data to 11 Dec 2026){/* ── EMC_FORM_EDE_20261215 ── */} before LIVE. Doctrine: <i>EMC_V1_Ember_Bible_EdE_20261212.pdf</i>{/* ── EMC_BIBLE_EDE_20261212 ── */} (the 2026-10-11 seal: <i>EMC_V1_Strategy_Bible_20261011.pdf</i>).
              </div>
              {/* ── EMC_V1_LIVE_20261011 END ── */}
            </>);
      case "VET_V1": return (<>
              {/* ── VET_V1 BEGIN ── One runtime; ONE sealed config (Bible Edition 2,
                  VET_SELL_SEAL_20261016): Sell Positional + Wing, trend 36, ATM −1. Frozen and NOT rendered (LD2):
                  signal_tf 5m, range 0.618, EMA 10/20, warmup 10 sessions,
                  wing_mode real_fallback (live wings are REAL contracts or
                  the entry is skipped — never synthetic). */}
              <Group title="Execution">
                <Field label="Mode" helper="PAPER = simulated at candle closes · LIVE = real orders. In SELL mode the wing is BOUGHT FIRST, then the short — a failed short sells the wing back; the account is never briefly naked.">
                  <ModeToggle value={vetConfig.trade_execution_mode}
                    onChange={(v) => updateVET(["trade_execution_mode"], v)} />
                </Field>
                <Field label="Leg Action" helper="BUY: up-trend buys CE, down-trend buys PE — loss bounded at premium. SELL: up-trend SHORTS the PE, down-trend SHORTS the CE — theta becomes income, the tail becomes unbounded unless winged, and capital is SPAN margin.">
                  <Select value={vetConfig.leg_action}
                    onChange={(e) => updateVET(["leg_action"], e.target.value)}
                    style={{ maxWidth: 240 }}>
                    <option value="BUY">BUY options (long)</option>
                    <option value="SELL">SELL options (short)</option>
                  </Select>
                </Field>
                <Field label="Trade Style" helper="INTRADAY squares off daily at Exit Time. POSITIONAL carries overnight — the sealed sell config's mode; ~30% of its positions hold overnight and gap nights are real MTM calls. A contract is closed on its own expiry day in BOTH styles.">
                  <Select value={vetConfig.eod_square ? "INTRADAY" : "POSITIONAL"}
                    onChange={(e) => updateVET(["eod_square"], e.target.value === "INTRADAY")}
                    style={{ maxWidth: 260 }}>
                    <option value="INTRADAY">INTRADAY — square off daily</option>
                    <option value="POSITIONAL">POSITIONAL — carry overnight</option>
                  </Select>
                </Field>
                <Field label="Hedge Wing Max ₹ (SELL only, 0 = naked)" helper="Protective long option of the same type & expiry, dearest REAL contract at or under this. No real wing under the cap → the entry is SKIPPED, never taken bare. Default ₹4 (Bible Edition 3, 10 Dec; was ₹5). Backtests priced some wings synthetically; live never does — expect fewer sell entries than the study at tight caps.">
                  <Input type="number" min="0" step="0.5"
                    disabled={vetConfig.leg_action !== "SELL"}
                    value={vetConfig.hedge_max_premium}
                    onChange={(e) => {
                      // ── VET_WING_INPUT_FIX_20261101 ── ONE state update. Two
                      // updateVET calls each cloned the same stale vetConfig, so the
                      // second (hedge_enabled) overwrote the first (the ₹ value) and
                      // every keystroke snapped back to the saved number.
                      const v = Math.max(0, Number(e.target.value) || 0);
                      setVetConfig((c) => ({ ...c, hedge_max_premium: v, hedge_enabled: v > 0 }));
                    }}
                    style={{ maxWidth: 100 }} />
                  {/* ── VET_HEDGE_FIX_20261012 ── the saved flag must match what is shown */}
                  {String(vetConfig.leg_action || "").toUpperCase() === "SELL" && Number(vetConfig.hedge_max_premium) > 0 && !vetConfig.hedge_enabled && (
                    <div style={{ color: "#f87171", fontSize: 11.5, fontWeight: 600, marginTop: 6, maxWidth: 380 }}>
                      ⚠ The SAVED config has the wing OFF (hedge_enabled = false) — paper/live shorts are NAKED although ₹{vetConfig.hedge_max_premium} is shown. Press Save to switch the wing on.
                    </div>
                  )}
                  {String(vetConfig.leg_action || "").toUpperCase() === "SELL" && !(Number(vetConfig.hedge_max_premium) > 0) && (
                    <div style={{ color: "#fbbf24", fontSize: 11.5, marginTop: 6, maxWidth: 380 }}>
                      Wing Max 0 → shorts are sold NAKED (unbounded tail, full margin).
                    </div>
                  )}
                </Field>
                <Field label="Entry Cutoff" helper="Default 14:30 (Bible Edition 3.1, 13 Dec 2026; was 15:00). New entries only: a FLIP after the cutoff degrades to exit-only (backtest parity) — the book ends the day flat or holding, never freshly entered. Study 2020 – Dec 2026 at 10 lots, with the cap of 2 below: 14:30 gives ₹113.5L / max DD ₹4.46L against ₹111.3L / ₹4.46L at 15:00; 13:00 or earlier costs net.">
                  <Input value={vetConfig.entry_cutoff}
                    onChange={(e) => updateVET(["entry_cutoff"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Exit Time" helper="INTRADAY square-off moment. Ignored by POSITIONAL except on a contract's expiry day.">
                  <Input value={vetConfig.exit_time}
                    onChange={(e) => updateVET(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Lots" helper="NIFTY lot 65. The Edition 3.1 study is at 10 lots — plan for ≈ ₹6L drawdown and a ≈ −₹2L worst month at 10 lots (abandonment ≈ ₹7.5L; the backtest's worst was ₹4.46L / −₹1.9L) and scale to the drawdown you can hold, not the net you'd like.">
                  <Input type="number" min="1" value={vetConfig.quantity.lots}
                    onChange={(e) => updateVET(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── VET_DTE_LIVE_20261005 ── */}
                <Field label="DTE × lots (0 = skip day)" helper={"VET trades the front weekly only and never rolls live, so this is the same DTE the Backtest knob buckets by (backtest DTE 5 = rolls, which live never takes). Skip day = no NEW entries; an open or carried position is still managed to its exit and a FLIP becomes exit-only. Carried positions always close at the size they opened. " + DTE_HELP}>
                  <DteMultInput value={vetConfig.dte_lot_mult} onCommit={(o) => updateVET(["dte_lot_mult"], o)} style={{ maxWidth: 220 }} />
                </Field>
                <Field label="Max Trades/Day" helper="Default 2 (Bible Edition 3.1, 13 Dec 2026; was 0 = unlimited): the opening entry plus one flip; a second flip in the day exits and stays flat until the next session. Counts every entry (open-state resume, signal, flip); one position is open at a time regardless. Study 2020 – Dec 2026 at 10 lots: cap 2 ₹111.3L / max DD ₹4.46L vs no cap ₹129.2L / ₹7.19L — days with 3+ entries lost money over the whole history. Needs the flip guard ON (guard off with the cap: ₹85L / ₹6.3L). Caps of 3 or 4 do nothing for drawdown.">
                  <Input type="number" min="0" value={vetConfig.max_trades_per_day}
                    onChange={(e) => updateVET(["max_trades_per_day"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
              </Group>
              <Group title="Signal">
                <Field label="Trend Length" helper="Bars in the regime SMA/ATR. Sealed: 36. For the sell config, 32–38 is one plateau (drawdown ₹7–8L at 10 lots); 40 steps up to ≈ ₹10L. Values outside 32–38 leave the studied config.">
                  <Input type="number" min="10" value={vetConfig.trend_len}
                    onChange={(e) => updateVET(["trend_len"], Math.max(10, Number(e.target.value)))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── VET_FLIP_GUARD_20261207 ── opening flip guard (TD-163) */}
                <Field label="Opening flip guard" helper="On by default, 09:25 to 11:00 (Bible Edition 3). A flip signal on a 5-minute bar that STARTS inside the window is ignored and the position held before it carries on; from the window's end VET follows the signal again (it may flip right then). Exits to flat are never held. Study 7–8 Dec 2026 (2020–Aug 2026, 10 lots): net ₹121.6L vs ₹92.5L with the guard off, max DD ₹4.7L vs ₹6.8L — but the window was found on that same history, so expect less live. Changing it mid-session applies from the next 5-minute bar: today's bars are re-read with the new window, as a restart would.">
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <Select value={vetConfig.flip_guard_enabled ? "ON" : "OFF"}
                      onChange={(e) => updateVET(["flip_guard_enabled"], e.target.value === "ON")}
                      style={{ maxWidth: 100 }}>
                      <option value="OFF">Off</option>
                      <option value="ON">On</option>
                    </Select>
                    <Input value={vetConfig.flip_guard_start ?? "09:25"} disabled={!vetConfig.flip_guard_enabled}
                      onChange={(e) => updateVET(["flip_guard_start"], e.target.value)}
                      style={{ maxWidth: 80 }} />
                    <span style={{ opacity: 0.7 }}>to</span>
                    <Input value={vetConfig.flip_guard_end ?? "11:00"} disabled={!vetConfig.flip_guard_enabled}
                      onChange={(e) => updateVET(["flip_guard_end"], e.target.value)}
                      style={{ maxWidth: 80 }} />
                  </div>
                  {vetFlipGuardError(vetConfig) && (
                    <div style={{ color: "#f87171", fontSize: 11.5, fontWeight: 600, marginTop: 6 }}>
                      ⚠ {vetFlipGuardError(vetConfig)} — not saved
                    </div>
                  )}
                </Field>
                <Field label="ATM Offset (strikes)" helper="Negative = in-the-money. Sealed: −1 (one strike ITM). −2 earns ≈ ₹12L more over six years at 10 lots but with a worse worst month and larger drawdowns. Positive = out-of-the-money.">
                  <Input type="number" value={vetConfig.atm_offset}
                    onChange={(e) => updateVET(["atm_offset"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── VET_STRIKE_DTE_20261210 ── ATM offset by calendar days to expiry (TD-179) */}
                <Field label="ATM offset by days to expiry"
                  helper={"Default 0:0, 4+:−3 (Bible Edition 3, 10 Dec). Blank or Off = the ATM Offset above every day. DAYS:OFFSET, days = CALENDAR days from today to the expiry of the contract entered (Friday before a Tuesday expiry = 4). Keys N, A-B or N+; days not listed use the ATM Offset above. Suggested (10 Dec study, with ATM Offset −1): 0:0, 4+:−3 → ATM on expiry day, −1 at 1–3 days, −3 at 4+ days; with the ₹4 wing ₹134.3L / ₹4.23L drawdown at 10 lots vs ₹122.8L / ₹4.52L without it, about ₹1.5–2.5k more margin per lot on 4+ day entries. Applies to the next entry, also mid-session; an open position keeps its strike."}
                  error={vetOffsetDteError(vetConfig) ? `${vetOffsetDteError(vetConfig)} — not saved` : ""}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <OffsetByDteInput value={vetConfig.atm_offset_by_dte}
                      onCommit={(v) => updateVET(["atm_offset_by_dte"], v)}
                      style={{ maxWidth: 200, padding: "5px 9px", borderRadius: 5, fontSize: 12,
                               border: `1px solid ${colors.border.medium}`, background: colors.bg.input,
                               color: colors.text.primary, outline: "none" }} />
                    <button type="button" onClick={() => updateVET(["atm_offset_by_dte"], { ...VET_OFFSET_DTE_SUGGESTED })}
                      title="0:0, 4+:-3 — with ATM Offset −1 this is the study's Suggested setup"
                      style={{ padding: "4px 10px", borderRadius: 5, fontSize: 11.5, cursor: "pointer",
                               border: `1px solid ${colors.border.medium}`, background: "transparent", color: colors.text.secondary }}>
                      Use Suggested
                    </button>
                    <button type="button" onClick={() => updateVET(["atm_offset_by_dte"], {})}
                      style={{ padding: "4px 10px", borderRadius: 5, fontSize: 11.5, cursor: "pointer",
                               border: `1px solid ${colors.border.medium}`, background: "transparent", color: colors.text.secondary }}>
                      Off
                    </button>
                  </div>
                </Field>
                {/* ── VET_MIN_PREMIUM_20261222 ── (TD-324) */}
                <Field label="Minimum Premium ₹ (0 = off)" helper="Default ₹30 (22 Dec 2026; was off). The chosen strike is not traded while its price is under this: there is little left to earn and the loss stays large. Velvet looks again at every 5-minute bar until the Entry Cutoff, and trades if the price is high enough by then. A flip still closes the open position. Study 2020 – 21 Dec 2026 at 10 lots with ₹0.25 slippage: ₹107.9L / max DD ₹4.05L against ₹106.2L / ₹4.07L without it; ₹50 earned the same with a larger drawdown (₹4.59L). Applies to the next entry, also mid-session.">
                  <Input type="number" min="0" value={vetConfig.premium_min ?? 30}
                    onChange={(e) => updateVET(["premium_min"], Math.max(0, Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── VET_SLTP_LIVE_20261015 ── SL/TP now applied live (backtest parity) */}
                <Field label="SL % of entry premium (0 = off)" helper="⚠ The sealed config runs 0 — the exit IS the signal. SL 40 / 60 / 100% was tested under SELL (Bible Edition 2) and none improved the result. Non-zero here leaves the sealed config. Live: checked at each 5-minute close on the option's last 1-minute close (as the backtest), stamped on the position at entry; after an SL/TP exit, no re-entry until the trend changes.">
                  <Input type="number" min="0" value={vetConfig.sl_pct}
                    onChange={(e) => updateVET(["sl_pct"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="TP % of entry premium (0 = off)" helper="⚠ 0 in the sealed config — a 90% target was tested under SELL and cost ≈ ₹5L of net with more drawdown.">
                  <Input type="number" min="0" value={vetConfig.tp_pct}
                    onChange={(e) => updateVET(["tp_pct"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              {/* ── MARGIN_CHECK_20261224 ── (TD-341) */}
              <Group title="Sizing & Ops">
                <Field label="Margin Guard" helper="LIVE only, off by default. Basket-margin check before entry; it adds up to about a second to the entry. Confirmed shortfall (available < required + 5%) blocks the entry, and it is asked again at the next 5-minute bar; API errors fail OPEN (advisory).">
                  <input type="checkbox" checked={!!vetConfig.margin_guard}
                    onChange={(e) => updateVET(["margin_guard"], e.target.checked)} />
                </Field>
              </Group>
              {/* ── VET_SELL_SEAL_20261016 ── one sealed config · ── VET_ED31_20261213 ── Edition 3.1 text */}
              <Group title="Sealed configuration (reference)">
                <div style={{ fontSize: 12.5, lineHeight: 1.55, opacity: 0.85 }}>
                  <div><b>NIFTY Sell Positional + Wing, Edition 3.1</b> — SELL · POSITIONAL · trend 36 · ATM −1 with 0:0, 4+:−3 by days to expiry · wing ≤₹4 · flip guard 09:25–11:00 · cap 2 entries/day · no new entry from 14:30 · SL/TP 0 · no daily stop &nbsp;(2020-01-01 → 2026-12-11 at 10 lots: net ₹113.5L · max DD ₹4.46L · plan ≈ ₹6L) ← defaults</div>
                  <div style={{ marginTop: 4 }}>Since 22 Dec 2026 also a minimum premium of ₹30 (TD-324), a risk rule: the study's result is about the same with and without it.</div>
                  <div style={{ marginTop: 4 }}>Edition 3 (no cap, 15:00 cutoff) on the same span: ₹129.2L / max DD ₹7.19L; Edition 2 base ₹91.8L / ₹6.69L. About half the study's wings were model-priced; live buys only real wings, so it takes fewer entries than the backtest at a ₹4 cap.</div>
                  <div style={{ marginTop: 4 }}>Retired: NIFTY Buy A, NIFTY Buy B, DIXON Monthly Buy (option buying is not used). Full doctrine, worked trades and limitations: <i>VET_V1_Strategy_Bible_Ed3</i> PDF; the Edition 3.1 defaults and the study table are in the QA Register (TD-207, 13 Dec 2026).</div>
                </div>
              </Group>
              {/* ── VET_V1 END ── */}
            </>);
      case "TMA_V2": return (<>
              {/* ── TMA_V2 BEGIN ── Same layout system as TMA_V1. What is
                  DELIBERATELY ABSENT (frozen by the 2026-08-19 walk-forward
                  study, backend config keys only — LD2): execution mode is
                  always SELL+hedge, the crossover exit is always ON at
                  EMA13×EMA55, and the EMA144 slope gate is always ON. Signal
                  periods (13/55/89/144 @5m) are fixed for backtest parity.
                  Only Max Extension is exposed, because its optimum is flat
                  across 0.5-1.5 and it is the one regime-facing knob. */}
              <Group title="Execution">
                <Field label="Mode" helper="PAPER = simulated at candle closes · LIVE = real orders (hedge bought first, GTT stop, cancel-verified exits). Applies from the NEXT entry — an open position keeps the mode it was opened with.">
                  <ModeToggle value={tma2Config.trade_execution_mode}
                    onChange={(v) => updateTMA2(["trade_execution_mode"], v)} />
                </Field>
                <Field label="Trade Mode" helper="INTRADAY squares off every day at Exit Time · POSITIONAL carries overnight and hard-closes only on the contract's expiry day">
                  <Select value={tma2Config.trade_mode}
                    onChange={(e) => updateTMA2(["trade_mode"], e.target.value)}
                    style={{ maxWidth: 210 }}>
                    <option value="INTRADAY">INTRADAY — square off daily</option>
                    <option value="POSITIONAL">POSITIONAL — carry to expiry</option>
                  </Select>
                </Field>
                <Field label="Entry Window" helper="New entries only. Signals outside this window are logged and skipped; exits and monitoring continue past it.">
                  <TimeRange
                    startValue={tma2Config.session_start}
                    endValue={tma2Config.session_end}
                    onStartChange={(e) => updateTMA2(["session_start"], e.target.value)}
                    onEndChange={(e) => updateTMA2(["session_end"], e.target.value)} />
                </Field>
                <Field label="Exit Time" helper="EOD square-off (INTRADAY, and POSITIONAL on expiry day). Also the moment the negative-mark cut is evaluated.">
                  <Input value={tma2Config.exit_time}
                    onChange={(e) => updateTMA2(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Max Trades/Day" helper="0 = unlimited. One spread is open at a time regardless — in either direction.">
                  <Input type="number" min="0" value={tma2Config.s1.max_trades_per_day}
                    onChange={(e) => updateTMA2(["s1", "max_trades_per_day"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                {/* WINDOW_GUARD — the loop ABORTS at boot (no trading, log-only)
                    unless start < end ≤ exit. Surface it here rather than let
                    a saved config silently kill tomorrow's session. */}
                {!(hmToMinUI(tma2Config.session_start) < hmToMinUI(tma2Config.session_end)
                   && hmToMinUI(tma2Config.session_end) <= hmToMinUI(tma2Config.exit_time)) && (
                  <div style={{ marginTop: spacing.xs, padding: "8px 10px", borderRadius: 6,
                    background: "#7f1d1d33", border: "1px solid #ef444466",
                    fontSize: 11, color: "#fca5a5", lineHeight: 1.5 }}>
                    Invalid window: entry start must be earlier than entry end, and entry end
                    no later than exit time. TMA V2 will refuse to trade at next start-up.
                  </div>
                )}
              </Group>

              <Group title="Entry filter">
                <Field label="Max Extension %" helper="Skips a signal when the fast and slow averages have already spread this far apart (as % of spot) — the move is late and prone to snapping back. 0 disables it. Backtested best around 0.5-1.5; 0.8 is the shipped value.">
                  <Input type="number" min="0" step="0.05" value={tma2Config.max_extension_pct}
                    onChange={(e) => updateTMA2(["max_extension_pct"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
              </Group>

              {/* ── TMA2_TREND_RULES_20261211 ── optional trend rules (TD-188) */}
              <Group title="Trend rules">
                <Field label="Trend rules (Dec 2026 study)"
                  helper={"On in a new setup since v12.0.62 (with TP ₹5, entry end 15:10, hedge ≤ ₹3); a setup saved before keeps its own values. W — skip a bullish signal (sell PE) while NIFTY is more than Weak open % below its 09:15 open. XH — ignore the crossover exit while the sold leg is at least Hold % in profit (stop, target and EOD unchanged). E — on expiry day, sell this many strikes further out than the Prem ≤ ₹ pick. 0 turns a rule off. The study's full setup is Use Suggested plus, on this page, SELL TP ₹5 (unit ₹), Entry Window end 15:10 and HEDGE Prem ≤ ₹3 (about 15% more margin): backtest 2020–26 ₹74.6L / DD ₹2.90L vs ₹59.4L / ₹3.00L. Applies mid-session."}
                  error={tma2TrendRulesError(tma2Config) ? `${tma2TrendRulesError(tma2Config)} — not saved` : ""}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <Select value={tma2Config.trend_rules?.enabled ? "ON" : "OFF"}
                      onChange={(e) => updateTMA2(["trend_rules", "enabled"], e.target.value === "ON")}
                      style={{ maxWidth: 90 }}>
                      <option value="OFF">Off</option>
                      <option value="ON">On</option>
                    </Select>
                    <span style={{ fontSize: 11, opacity: 0.75 }}>Weak open %</span>
                    <Input type="number" min="0" step="0.05" value={tma2Config.trend_rules?.weak_open_pct ?? 0.15}
                      disabled={!tma2Config.trend_rules?.enabled}
                      onChange={(e) => updateTMA2(["trend_rules", "weak_open_pct"], Math.max(0, Number(e.target.value)))}
                      style={{ maxWidth: 70 }} />
                    <span style={{ fontSize: 11, opacity: 0.75 }}>Hold %</span>
                    <Input type="number" min="0" step="1" value={tma2Config.trend_rules?.xover_hold_pct ?? 20}
                      disabled={!tma2Config.trend_rules?.enabled}
                      onChange={(e) => updateTMA2(["trend_rules", "xover_hold_pct"], Math.max(0, Number(e.target.value)))}
                      style={{ maxWidth: 64 }} />
                    <span style={{ fontSize: 11, opacity: 0.75 }} title="Strikes further out on expiry day">Expiry +</span>
                    <Input type="number" min="0" max="3" step="1" value={tma2Config.trend_rules?.expiry_strike_step ?? 1}
                      disabled={!tma2Config.trend_rules?.enabled}
                      onChange={(e) => updateTMA2(["trend_rules", "expiry_strike_step"], Math.max(0, Math.round(Number(e.target.value))))}
                      style={{ maxWidth: 56 }} />
                    <button type="button" onClick={() => updateTMA2(["trend_rules"], { ...TMA2_TREND_RULES_SUGGESTED })}
                      title="On · 0.15 % · 20 % · 1 strike — for the study's full setup also set TP ₹5, entry end 15:10 and hedge ₹3 on this page"
                      style={{ padding: "4px 10px", borderRadius: 5, fontSize: 11.5, cursor: "pointer",
                               border: `1px solid ${colors.border.medium}`, background: "transparent", color: colors.text.secondary }}>
                      Use Suggested
                    </button>
                    <button type="button" onClick={() => updateTMA2(["trend_rules", "enabled"], false)}
                      style={{ padding: "4px 10px", borderRadius: 5, fontSize: 11.5, cursor: "pointer",
                               border: `1px solid ${colors.border.medium}`, background: "transparent", color: colors.text.secondary }}>
                      Off
                    </button>
                  </div>
                </Field>
              </Group>

              {/* ── TMA2_WEEKEND_KICKER_20261214 ── weekend kicker (TD-216) */}
              <Group title="Weekend kicker">
                <Field label="Weekend kicker (Friday → next trading day)"
                  helper={"On a Friday, when a spread sold that day is still open at 15:15 and not at a loss, the other side's option (a CE when a PE is sold, a PE when a CE is sold) priced at or under Prem ≤ ₹ is bought at the 15:16 candle — same expiry, same quantity as the sold leg — and sold at the 09:20 candle of the next trading day, whatever the spread does meanwhile. No stop. The spread's margin is unchanged; the buy needs funds for the premium (up to about ₹7,800 a lot at ₹120). Positional mode only. On in a new setup since v12.0.70; a setup saved with the trend rules off keeps it off. Backtest 2020–26 at 10 lots: +₹17.7L on top of the spread (77 buys, 67 % winners); the two Fridays in the unseen Sep–Dec 2026 data both lost. Applies from the next Friday 15:15."}
                  error={tma2KickerError(tma2Config) ? `${tma2KickerError(tma2Config)} — not saved` : ""}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <Select value={tma2Config.weekend_kicker?.enabled ? "ON" : "OFF"}
                      onChange={(e) => updateTMA2(["weekend_kicker", "enabled"], e.target.value === "ON")}
                      style={{ maxWidth: 90 }}>
                      <option value="OFF">Off</option>
                      <option value="ON">On</option>
                    </Select>
                    <span style={{ fontSize: 11, opacity: 0.75 }}>Prem ≤ ₹</span>
                    <Input type="number" min="1" step="5" value={tma2Config.weekend_kicker?.premium_max ?? 120}
                      disabled={!tma2Config.weekend_kicker?.enabled}
                      onChange={(e) => updateTMA2(["weekend_kicker", "premium_max"], Math.max(0, Number(e.target.value)))}
                      style={{ maxWidth: 80 }} />
                    {tma2Config.weekend_kicker?.enabled && tma2Config.trade_mode !== "POSITIONAL" && (
                      <span style={{ fontSize: 11, color: colors.text.muted }}>needs Positional mode — off while Intraday</span>
                    )}
                  </div>
                </Field>
              </Group>

              <Group title="Legs (sell = monitored · hedge = follows)">
                <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  Strike = highest premium ≤ cap, priced on the candle before the signal. The
                  SELL leg goes on the side OPPOSITE the trend and carries every exit (stop,
                  target, trend reversal, EOD); the hedge is the same side, deeper OTM, and
                  exits in the same minute. Both legs must be sized — the spread is
                  all-or-nothing. Stop/target 0 disables that level.
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "72px minmax(64px, 1fr) minmax(64px, 1fr) minmax(126px, 1fr) minmax(126px, 1fr)", gap: 6, alignItems: "center", fontSize: 11, overflowX: "auto", paddingBottom: 2 /* ── PHONE_FIT_20261215 ── */ }}>
                  <span style={{ color: colors.text.muted }}>Leg</span>
                  <span style={{ color: colors.text.muted }}>Lots</span>
                  <span style={{ color: colors.text.muted }}>Prem ≤ ₹</span>
                  <span style={{ color: colors.text.muted }}>SL</span>
                  <span style={{ color: colors.text.muted }}>TP</span>

                  <span style={{ fontWeight: 700, color: "#ef4444" }}>SELL</span>
                  <Input type="number" min="1" value={tma2Config.s1.main.lots}
                    onChange={(e) => updateTMA2(["s1", "main", "lots"], Math.max(1, Number(e.target.value)))} />
                  <Input type="number" min="0" step="0.5" value={tma2Config.s1.main.premium_max}
                    onChange={(e) => updateTMA2(["s1", "main", "premium_max"], Math.max(0, Number(e.target.value)))} />
                  <div style={{ display: "flex", gap: 3 }}>
                    <Input type="number" min="0" value={tma2Config.s1.main.sl_pct}
                      onChange={(e) => updateTMA2(["s1", "main", "sl_pct"], Math.max(0, Number(e.target.value)))} />
                    <Select value={tma2Config.s1.main.sl_unit}
                      onChange={(e) => updateTMA2(["s1", "main", "sl_unit"], e.target.value)} style={{ width: 62 }}>
                      <option value="PCT">%</option><option value="PTS">pts</option><option value="ABS">₹</option>
                    </Select>
                  </div>
                  <div style={{ display: "flex", gap: 3 }}>
                    <Input type="number" min="0" value={tma2Config.s1.main.tp_pct}
                      onChange={(e) => updateTMA2(["s1", "main", "tp_pct"], Math.max(0, Number(e.target.value)))} />
                    <Select value={tma2Config.s1.main.tp_unit}
                      onChange={(e) => updateTMA2(["s1", "main", "tp_unit"], e.target.value)} style={{ width: 62 }}>
                      <option value="PCT">%</option><option value="PTS">pts</option><option value="ABS">₹</option>
                    </Select>
                  </div>

                  <span style={{ fontWeight: 700, color: "#10b981" }}>HEDGE</span>
                  <Input type="number" min="1" value={tma2Config.s1.hedge.lots}
                    onChange={(e) => updateTMA2(["s1", "hedge", "lots"], Math.max(1, Number(e.target.value)))} />
                  <Input type="number" min="0" step="0.5" value={tma2Config.s1.hedge.premium_max}
                    onChange={(e) => updateTMA2(["s1", "hedge", "premium_max"], Math.max(0, Number(e.target.value)))} />
                  <span style={{ fontSize: 10, color: colors.text.muted }}>follows sell</span>
                  <span style={{ fontSize: 10, color: colors.text.muted }}>follows sell</span>
                </div>
                <div style={{ marginTop: spacing.sm, fontSize: 10, color: colors.text.muted, lineHeight: 1.5 }}>
                  Units: % of the sold entry premium · pts from entry · ₹ absolute level. An
                  absolute level on the wrong side of entry is ignored rather than fired.
                </div>
              </Group>

              <Group title="Sizing & Ops">
                <Field label="Lot Size" helper="NIFTY lot size (65). Update here on an NSE revision — never hardcoded.">
                  <Input type="number" min="1" value={tma2Config.quantity.lot_size}
                    onChange={(e) => updateTMA2(["quantity", "lot_size"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Margin Guard" helper="Basket-margin check before entry. Confirmed shortfall (available < required × 1.25) blocks the entry; API errors fail OPEN (advisory).">
                  <input type="checkbox" checked={!!tma2Config.margin_guard}
                    onChange={(e) => updateTMA2(["margin_guard"], e.target.checked)} />
                </Field>
                <Field label="Hedge Fallback" helper="If NO strike sits under the hedge cap: ON = take the cheapest real strike (flagged on the dashboard) · OFF = skip the signal. There is no synthetic hedge.">
                  <input type="checkbox" checked={tma2Config.wing_mode === "real_fallback"}
                    onChange={(e) => updateTMA2(["wing_mode"], e.target.checked ? "real_fallback" : "skip")} />
                </Field>
                {tma2Config.trade_mode === "POSITIONAL" ? (
                  <Field label="At EOD, Daily" helper="Evaluated at Exit Time on every carried day (not on the contract's expiry day, which always squares off).">
                    <Select value={tma2Config.cut_neg_mtm_eod ? "ON" : "OFF"}
                      onChange={(e) => updateTMA2(["cut_neg_mtm_eod"], e.target.value === "ON")}
                      style={{ maxWidth: 230 }}>
                      <option value="OFF">Carry all overnight</option>
                      <option value="ON">Cut losers, carry winners</option>
                    </Select>
                  </Field>
                ) : (
                  <Field label="At EOD, Daily" helper="INTRADAY squares off every position at Exit Time — nothing is carried, so there is nothing to cut.">
                    <span style={{ fontSize: 12, color: colors.text.muted }}>Square off everything</span>
                  </Field>
                )}
              </Group>
              {/* ── TMA_V2 END ── */}
      </>);

      {/* ── PST_REMOVAL_20260909 ── PST_SELL / PST_HEDGE panels removed. */}
      case "SCALP_V3": return (<>
              <Group title="Execution">
                <Field label="Mode" helper="LIVE = real orders · PAPER = simulated">
                  <ModeToggle value={scalpV3Config.trade_execution_mode} onChange={(v) => updateScalpV3(["trade_execution_mode"], v)} />
                </Field>
                <Field label="Trade Side" helper="Which option sides to trade">
                  <SideToggle value={scalpV3Config.trade_side_mode} onChange={(v) => updateScalpV3(["trade_side_mode"], v)} />
                </Field>
              </Group>

              <Group title="Risk Management">
                <Field label="Risk Min SL" helper="Skip trade if risk distance is below this">
                  <Input type="number" min="0" value={scalpV3Config.min_sl_points}
                    onChange={(e) => updateScalpV3(["min_sl_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Risk Max SL" helper="0 = disabled · skip trade if risk distance exceeds this">
                  <Input type="number" min="0" value={scalpV3Config.risk_max_sl_points}
                    onChange={(e) => updateScalpV3(["risk_max_sl_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Max SL Cap" helper="Caps the SIGNAL contract SL. 0 = disabled">
                  <Input type="number" min="0" value={scalpV3Config.max_sl_points}
                    onChange={(e) => updateScalpV3(["max_sl_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Hedge SL Points" helper="GTT stop distance below the BOUGHT hedge fill price">
                  <Input type="number" min="1" value={scalpV3Config.hedge_sl_points ?? 20}
                    onChange={(e) => updateScalpV3(["hedge_sl_points"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Risk / Reward" helper="Target-to-stop multiplier">
                  <Input type="number" step="0.1" min="0" value={scalpV3Config.risk_reward_ratio}
                    onChange={(e) => updateScalpV3(["risk_reward_ratio"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>

              <Group title="Option Premium Filter">
                <Field label="Minimum Premium" helper="Skip options below this price">
                  <Input type="number" min="0" value={scalpV3Config.option_premium.min}
                    onChange={(e) => updateScalpV3(["option_premium", "min"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Maximum Premium" helper="Skip options above this price">
                  <Input type="number" min="0" value={scalpV3Config.option_premium.max}
                    onChange={(e) => updateScalpV3(["option_premium", "max"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>

              <Group title="Risk Limits (Daily)">
                <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  Daily realised-P&amp;L limits. When hit, no new entries for the rest of the
                  day (open trade runs to its own exit). 0 = disabled.
                </div>
                <Field label="Max Loss (₹)" helper="Stop new entries after losing this much today. 0 = off">
                  <Input type="number" min="0" value={scalpV3Config.max_loss}
                    onChange={(e) => updateScalpV3(["max_loss"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 140 }} />
                </Field>
                <Field label="Max Profit (₹)" helper="Stop new entries after gaining this much today. 0 = off">
                  <Input type="number" min="0" value={scalpV3Config.max_profit}
                    onChange={(e) => updateScalpV3(["max_profit"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 140 }} />
                </Field>
              </Group>

              <Group title="Order Quantity">
                <Field label="Number of Lots" helper={`1 lot = ${scalpV3Config.quantity.lot_size} units`}>
                  <Input type="number" min="1" value={scalpV3Config.quantity.lots}
                    onChange={(e) => updateScalpV3(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>

              <Group title="Trading Sessions">
                <Field label="Primary Session" helper="Main trading window">
                  <TimeRange
                    startValue={scalpV3Config.session.primary.start}
                    endValue={scalpV3Config.session.primary.end}
                    onStartChange={(e) => updateScalpV3(["session", "primary", "start"], e.target.value)}
                    onEndChange={(e)   => updateScalpV3(["session", "primary", "end"],   e.target.value)} />
                </Field>
                <Field label="Secondary Session">
                  <Checkbox
                    checked={scalpV3Config.session.secondary.enabled}
                    onChange={(e) => updateScalpV3(["session", "secondary", "enabled"], e.target.checked)}
                    label="Enable secondary trading window" />
                </Field>
                <Field label="Secondary Times" helper="Active only when secondary is enabled" indent>
                  <TimeRange
                    startValue={scalpV3Config.session.secondary.start}
                    endValue={scalpV3Config.session.secondary.end}
                    disabled={!scalpV3Config.session.secondary.enabled}
                    onStartChange={(e) => updateScalpV3(["session", "secondary", "start"], e.target.value)}
                    onEndChange={(e)   => updateScalpV3(["session", "secondary", "end"],   e.target.value)} />
                </Field>
              </Group>
            </>);

      case "TSG_V1": return (<>
              {/* ── TSG_V1 BEGIN ── backtest-validated defaults; every rule
                  evaluated at 1m closes for backtest parity (LD2). */}
              <Group title="Execution">
                <Field label="Mode" helper="OFF = no entry · PAPER = simulated fills at the evaluated 1m close · LIVE = real market orders (Phase 2; requires paper validation first). Ships PAPER.">
                  <ModeToggle value={tsgConfig.trade_execution_mode}
                    onChange={(v) => updateTSG(["trade_execution_mode"], v)}
                    modes={ALL_MODES} />
                </Field>
                <Field label="Entry Time" helper="Strikes picked from the live chain + all 4 legs entered at this instant (IST). One entry/day; no qualifying short strike → day skipped with an alert.">
                  <Input value={tsgConfig.entry_time}
                    onChange={(e) => updateTSG(["entry_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Exit (EOD) Time" helper="Everything still open squares off at this instant. Continuous backstop + 15:26 cron (scheduler-death mitigation).">
                  <Input value={tsgConfig.exit_time}
                    onChange={(e) => updateTSG(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Lots" helper="Per leg, all 4 legs. Lot size 65 (NIFTY).">
                  <Input type="number" value={tsgConfig.lots}
                    onChange={(e) => updateTSG(["lots"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Expiry-Day Lots" helper="OPTIONAL (LD5): on the contract's OWN expiry day, use this lot count instead (0/blank = same as Lots). The MTM SL follows automatically (₹ per lot × these lots — e.g. 15 × ₹3,500 → ₹52,500); the MTM target scales by the lots ratio (LD5a). Backtest evidence: expiry days carry ~3.3× per-day expectancy at near-equal SL rate. Mind the margin.">
                  <Input type="number" value={tsgConfig.expiry_lots}
                    onChange={(e) => updateTSG(["expiry_lots"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              <Group title="Risk (basket-level — no per-leg SL/TP)">
                {/* ── TSG_SL_PER_LOT_20261015 ── entered once per lot; the basket stop follows the lots */}
                <Field label="MTM SL ₹ per lot" helper="Set once — the basket stop is computed from the lots the day actually trades: exit ALL legs the first 1m close where combined day MTM (realized + unrealized) ≤ −(this × the day's lots). Lots on a normal day, Expiry-Day Lots on expiry day. Validated: ₹3,500/lot (= ₹35,000 @ 10 lots). 0 = off. IV knobs don't scale (vol pts are lot-independent).">
                  {(() => {
                    const pl = Math.abs(Number(tsgConfig.mtm_sl_per_lot) || 0);
                    const n = Math.max(1, Number(tsgConfig.lots) || 1);
                    const ex = Number(tsgConfig.expiry_lots) || 0;
                    const inr = (v) => "₹" + Math.round(v).toLocaleString("en-IN");
                    return (
                      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                        <Input type="number" min="0" step="100" value={tsgConfig.mtm_sl_per_lot ?? 0}
                          onChange={(e) => updateTSG(["mtm_sl_per_lot"], Math.abs(Number(e.target.value) || 0))}
                          style={{ maxWidth: 110 }} />
                        <span style={{ fontSize: 11, color: colors.text.muted, fontVariantNumeric: "tabular-nums" }}>
                          {pl > 0
                            ? <>= <b style={{ color: colors.text.secondary }}>{inr(pl * n)}</b> at {n} lot{n === 1 ? "" : "s"}{ex > 0 && ex !== n ? <> · <b style={{ color: colors.text.secondary }}>{inr(pl * ex)}</b> on expiry day ({ex} lots)</> : null}</>
                            : "SL off"}
                        </span>
                      </div>
                    );
                  })()}
                </Field>
                {/* ── TSG_HARD_STOP_20260911 ── */}
                <Field label="Hard stop × SL" helper="INTRA-MINUTE runaway guard (live + paper). The MTM SL is checked once per 1m close (backtest parity); a spike inside the minute can overshoot it (2026-09-11: ₹3,500 booked −4,228). Every ~4s the app also checks day MTM ≤ −SL × this and exits ALL legs at once if breached. 1.05 → −3,675 on a ₹3,500 SL. Clamped to ≥ 1.0 so it never fires before the minute SL would; 0 = off. Kept above 1.0 on purpose: at exactly 1.0 an intra-minute wick that recovers would exit live where the backtest never did.">
                  <Input type="number" step="0.01" min="0" value={tsgConfig.mtm_sl_hard_mult ?? 1.05}
                    onChange={(e) => updateTSG(["mtm_sl_hard_mult"], Number(e.target.value))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="MTM Target ₹" helper="0 = off (validated: the ₹1L target fired twice in 6.5y — inert; kept for parity).">
                  <Input type="number" value={tsgConfig.mtm_target}
                    onChange={(e) => updateTSG(["mtm_target"], Number(e.target.value))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="IV SL Δ pts" helper="RELATIVE IV breaker: a LOSING short whose strike IV rises this many vol points above its OWN entry IV exits with its hedge (one-shot/day; winners never IV-closed). Validated: 4.">
                  <Input type="number" value={tsgConfig.iv_sl_delta_pts}
                    onChange={(e) => updateTSG(["iv_sl_delta_pts"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="IV SL % (absolute)" helper="Legacy absolute level; 0 = off. Only used when Δ pts is 0.">
                  <Input type="number" value={tsgConfig.iv_sl_pct}
                    onChange={(e) => updateTSG(["iv_sl_pct"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Min Entry IV (0 = off)" helper="IV13/LD11 ENTRY-IV FLOOR: at 09:16, solve both shorts' IVs from the live chain BEFORE placing anything; if the mean is below this decimal, skip the whole day (panel shows the rejection + alert fires). Validated 0.10: +5.9% net at unchanged drawdown, walk-forward pass — skips 'dead' low-vol days where premium-capped strikes sit too close to spot. Unsolvable IVs → enters anyway (fail-open).">
                  <Input type="number" step="0.01" value={tsgConfig.min_entry_iv}
                    onChange={(e) => updateTSG(["min_entry_iv"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              <Group title="Legs (premium caps)">
                {tsgConfig.legs.map((l, i) => (
                  <Field key={l.id} label={`${l.id} ${l.action} ${l.opt_type} — premium ≤`}
                    helper={l.action === "SELL"
                      ? "Short: highest premium ≤ cap. No candidate → day skipped."
                      : "Wing: highest premium ≤ cap. No candidate → wing absent (short exits alone on IV)."}>
                    <Input type="number" value={l.premium_max}
                      onChange={(e) => updateTSG(["legs", i, "premium_max"], Number(e.target.value))}
                      style={{ maxWidth: 90 }} />
                  </Field>
                ))}
              </Group>
              {/* ── MARGIN_CHECK_20261224 ── (TD-341) */}
              <Group title="Sizing & Ops">
                <Field label="Margin Guard" helper="LIVE only, off by default. Basket-margin check before entry; it adds up to about a second to the entry. Confirmed shortfall (available < required + 5%) blocks the entry: it is tried again while the entry window lasts, then the day is skipped; API errors fail OPEN (advisory).">
                  <input type="checkbox" checked={!!tsgConfig.margin_guard}
                    onChange={(e) => updateTSG(["margin_guard"], e.target.checked)} />
                </Field>
              </Group>
              {/* ── TSG_V1 END ── */}
            </>);

      case "TSG_V2": return (<>
              {/* ── TSG_V2_20261216 BEGIN ── TSG_V2 (Tigris 2): the TSG_V1 form on its own config + backtest-validated defaults; every rule
                  evaluated at 1m closes for backtest parity (LD2). */}
              <Group title="Execution">
                <Field label="Mode" helper="OFF = no entry · PAPER = simulated fills at the evaluated 1m close · LIVE = real market orders (Phase 2; requires paper validation first). Ships PAPER.">
                  <ModeToggle value={tsg2Config.trade_execution_mode}
                    onChange={(v) => updateTSG2(["trade_execution_mode"], v)}
                    modes={ALL_MODES} />
                </Field>
                <Field label="Entry Time" helper="Strikes picked from the live chain + all 4 legs entered at this instant (IST). One entry/day; no qualifying short strike → day skipped with an alert.">
                  <Input value={tsg2Config.entry_time}
                    onChange={(e) => updateTSG2(["entry_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Exit (EOD) Time" helper="Everything still open squares off at this instant. Continuous backstop + 15:29 cron (scheduler-death mitigation).">
                  <Input value={tsg2Config.exit_time}
                    onChange={(e) => updateTSG2(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Lots" helper="Per leg, all 4 legs. Lot size 65 (NIFTY).">
                  <Input type="number" value={tsg2Config.lots}
                    onChange={(e) => updateTSG2(["lots"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Expiry-Day Lots" helper="OPTIONAL (LD5): on the contract's OWN expiry day, use this lot count instead (0/blank = same as Lots). The MTM SL follows automatically (₹ per lot × these lots — e.g. 15 × ₹3,500 → ₹52,500); the MTM target scales by the lots ratio (LD5a). Backtest evidence: expiry days carry ~3.3× per-day expectancy at near-equal SL rate. Mind the margin.">
                  <Input type="number" value={tsg2Config.expiry_lots}
                    onChange={(e) => updateTSG2(["expiry_lots"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              <Group title="Risk (basket-level — no per-leg SL/TP)">
                {/* ── TSG_SL_PER_LOT_20261015 ── entered once per lot; the basket stop follows the lots */}
                <Field label="MTM SL ₹ per lot" helper="Set once — the basket stop is computed from the lots the day actually trades: exit ALL legs the first 1m close where combined day MTM (realized + unrealized) ≤ −(this × the day's lots). Lots on a normal day, Expiry-Day Lots on expiry day. ₹3,500/lot (= ₹35,000 @ 10 lots). 0 = off. IV knobs don't scale (vol pts are lot-independent).">
                  {(() => {
                    const pl = Math.abs(Number(tsg2Config.mtm_sl_per_lot) || 0);
                    const n = Math.max(1, Number(tsg2Config.lots) || 1);
                    const ex = Number(tsg2Config.expiry_lots) || 0;
                    const inr = (v) => "₹" + Math.round(v).toLocaleString("en-IN");
                    return (
                      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                        <Input type="number" min="0" step="100" value={tsg2Config.mtm_sl_per_lot ?? 0}
                          onChange={(e) => updateTSG2(["mtm_sl_per_lot"], Math.abs(Number(e.target.value) || 0))}
                          style={{ maxWidth: 110 }} />
                        <span style={{ fontSize: 11, color: colors.text.muted, fontVariantNumeric: "tabular-nums" }}>
                          {pl > 0
                            ? <>= <b style={{ color: colors.text.secondary }}>{inr(pl * n)}</b> at {n} lot{n === 1 ? "" : "s"}{ex > 0 && ex !== n ? <> · <b style={{ color: colors.text.secondary }}>{inr(pl * ex)}</b> on expiry day ({ex} lots)</> : null}</>
                            : "SL off"}
                        </span>
                      </div>
                    );
                  })()}
                </Field>
                {/* ── TSG_HARD_STOP_20260911 ── */}
                <Field label="Hard stop × SL" helper="INTRA-MINUTE runaway guard (live + paper). The MTM SL is checked once per 1m close (backtest parity); a spike inside the minute can overshoot it (2026-09-11: ₹3,500 booked −4,228). Every ~4s the app also checks day MTM ≤ −SL × this and exits ALL legs at once if breached. 1.05 → −3,675 on a ₹3,500 SL. Clamped to ≥ 1.0 so it never fires before the minute SL would; 0 = off. Kept above 1.0 on purpose: at exactly 1.0 an intra-minute wick that recovers would exit live where the backtest never did.">
                  <Input type="number" step="0.01" min="0" value={tsg2Config.mtm_sl_hard_mult ?? 1.05}
                    onChange={(e) => updateTSG2(["mtm_sl_hard_mult"], Number(e.target.value))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="MTM Target ₹" helper="0 = off (validated: the ₹1L target fired twice in 6.5y — inert; kept for parity).">
                  <Input type="number" value={tsg2Config.mtm_target}
                    onChange={(e) => updateTSG2(["mtm_target"], Number(e.target.value))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="IV SL Δ pts" helper="RELATIVE IV breaker: a LOSING short whose strike IV rises this many vol points above its OWN entry IV exits with its hedge (one-shot/day; winners never IV-closed). TSG_V2: 4.5 (study 2026-12-15).">
                  <Input type="number" value={tsg2Config.iv_sl_delta_pts}
                    onChange={(e) => updateTSG2(["iv_sl_delta_pts"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="IV SL % (absolute)" helper="Legacy absolute level; 0 = off. Only used when Δ pts is 0.">
                  <Input type="number" value={tsg2Config.iv_sl_pct}
                    onChange={(e) => updateTSG2(["iv_sl_pct"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Min Entry IV (0 = off)" helper="IV13/LD11 ENTRY-IV FLOOR: at 09:16, solve both shorts' IVs from the live chain BEFORE placing anything; if the mean is below this decimal, skip the whole day (panel shows the rejection + alert fires). Validated 0.10: +5.9% net at unchanged drawdown, walk-forward pass — skips 'dead' low-vol days where premium-capped strikes sit too close to spot. Unsolvable IVs → enters anyway (fail-open).">
                  <Input type="number" step="0.01" value={tsg2Config.min_entry_iv}
                    onChange={(e) => updateTSG2(["min_entry_iv"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              <Group title="Legs (premium caps)">
                {tsg2Config.legs.map((l, i) => (
                  <Field key={l.id} label={`${l.id} ${l.action} ${l.opt_type} — premium ≤`}
                    helper={l.action === "SELL"
                      ? "Short: highest premium ≤ cap. No candidate → day skipped."
                      : "Wing: highest premium ≤ cap. No candidate → wing absent (short exits alone on IV)."}>
                    <Input type="number" value={l.premium_max}
                      onChange={(e) => updateTSG2(["legs", i, "premium_max"], Number(e.target.value))}
                      style={{ maxWidth: 90 }} />
                  </Field>
                ))}
              </Group>
              {/* ── MARGIN_CHECK_20261224 ── (TD-341) */}
              <Group title="Sizing & Ops">
                <Field label="Margin Guard" helper="LIVE only, off by default. Basket-margin check before entry; it adds up to about a second to the entry. Confirmed shortfall (available < required + 5%) blocks the entry: it is tried again while the entry window lasts, then the day is skipped; API errors fail OPEN (advisory). Only the opening basket is checked, not the later orders of the day.">
                  <input type="checkbox" checked={!!tsg2Config.margin_guard}
                    onChange={(e) => updateTSG2(["margin_guard"], e.target.checked)} />
                </Field>
              </Group>
              <Group title="TSG V2 rules — profit bank + adjustment buy">
                <Field label="Profit bank ₹ per lot" helper="When day MTM rises this × the day's lots above the last bank (₹3,500 × 10 lots = ₹35,000), the open shorts are bought back — their wings stay — and re-sold the next minute at the highest premium ≤ their cap. A re-sold short has no IV stop. Unlimited banks a day. 0 = off.">
                  <Input type="number" min="0" step="250" value={tsg2Config.mtm_bank_per_lot ?? 0}
                    onChange={(e) => updateTSG2(["mtm_bank_per_lot"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="Bank re-sale cutoff" helper="No bank when the re-sale minute would be later than this (IST).">
                  <Input value={tsg2Config.bank_reentry_cutoff ?? "14:30"}
                    onChange={(e) => updateTSG2(["bank_reentry_cutoff"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Adjustment buy: CE premium ≤ ₹" helper="After a stop, BUY one CE at the next minute — the highest premium ≤ this, same quantity as the short. It counts in day MTM (SL and bank) but the bank never closes it. 0 = off.">
                  <Input type="number" min="0" value={tsg2Config.adj_buy_ce_max ?? 0}
                    onChange={(e) => updateTSG2(["adj_buy_ce_max"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Adjustment buy: PE premium ≤ ₹" helper="The same for puts. 0 = off (the study: put buys added drawdown).">
                  <Input type="number" min="0" value={tsg2Config.adj_buy_pe_max ?? 0}
                    onChange={(e) => updateTSG2(["adj_buy_pe_max"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Buy after" helper="IV stop: the type of the short the IV stop closed. Basket SL: the type of the short that lost most; the basket stays closed and only the buy runs on to the exit time.">
                  <div style={{ display: "flex", gap: 16 }}>
                    <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: colors.text.secondary, userSelect: "none", cursor: "pointer" }}>
                      <input type="checkbox" checked={tsg2Config.adj_after_iv_sl !== false}
                        onChange={(e) => updateTSG2(["adj_after_iv_sl"], e.target.checked)}
                        style={{ width: 13, height: 13, accentColor: colors.primary, flexShrink: 0 }} />
                      the IV stop
                    </label>
                    <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: colors.text.secondary, userSelect: "none", cursor: "pointer" }}>
                      <input type="checkbox" checked={!!tsg2Config.adj_after_mtm_sl}
                        onChange={(e) => updateTSG2(["adj_after_mtm_sl"], e.target.checked)}
                        style={{ width: 13, height: 13, accentColor: colors.primary, flexShrink: 0 }} />
                      the basket SL
                    </label>
                  </div>
                </Field>
                {/* ── TSG_V2_ED11_20261216 ── */}
                <Field label="Buy after the basket SL: from" helper="The buy after the basket SL is placed only when its minute is at or after this time (IST). An earlier SL ends the day as in TSG V1: a call bought late has little time left to lose its premium. Blank = any time. Edition 1.1: 14:00.">
                  <Input value={tsg2Config.adj_sl_from ?? ""} placeholder="any time"
                    onChange={(e) => updateTSG2(["adj_sl_from"], e.target.value.trim())}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Buy trail: arms at + %" helper="The buy's trailing exit arms once a 1m close is this % above its entry (75 → ₹110 buy arms at ₹192.50). 0 = no trail (exits with the basket / at the exit time).">
                  <Input type="number" min="0" value={tsg2Config.adj_trail_arm_pct ?? 75}
                    onChange={(e) => updateTSG2(["adj_trail_arm_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Buy trail: gives back %" helper="Once armed, the buy exits on the first 1m close this % under its best close (25).">
                  <Input type="number" min="0" value={tsg2Config.adj_trail_giveback_pct ?? 25}
                    onChange={(e) => updateTSG2(["adj_trail_giveback_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              {/* ── TSG_V2_ED2_20261217 ── Edition 2 */}
              <Group title="TSG V2 Edition 2 — expiry-day rules + noon buy">
                <Field label="Wings away from expiry: ≤ ₹" helper="On days that are not expiry day the wings (BUY legs) cost at most this; on expiry day they keep their own cap (₹5). 0 = the legs' own cap every day. Edition 2: 3.5.">
                  <Input type="number" min="0" step="0.5" value={tsg2Config.wing_max_away ?? 0}
                    onChange={(e) => updateTSG2(["wing_max_away"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Buy after the basket SL: expiry day only" helper="On: the buy after the basket SL is placed only on expiry day (and from the time above). Off: any day. Edition 2: on.">
                  <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: colors.text.secondary, userSelect: "none", cursor: "pointer" }}>
                    <input type="checkbox" checked={!!tsg2Config.adj_sl_expiry_only}
                      onChange={(e) => updateTSG2(["adj_sl_expiry_only"], e.target.checked)}
                      style={{ width: 13, height: 13, accentColor: colors.primary, flexShrink: 0 }} />
                    expiry day only
                  </label>
                </Field>
                <Field label="Noon buy" helper="At the noon time, when NIFTY has moved at least the move % since the 09:16 entry, buy one option the way it moved (up → call, down → put): the dearest at or under the cap, same lots as the basket. Not when the day is already below the skip level, nor after the basket SL. Its P&amp;L counts in the day SL and the hard stop, never in the profit bank; the basket SL closes it; no buy after the basket SL while it shows a profit or loss.">
                  <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: colors.text.secondary, userSelect: "none", cursor: "pointer" }}>
                    <input type="checkbox" checked={!!tsg2Config.noon_buy}
                      onChange={(e) => updateTSG2(["noon_buy"], e.target.checked)}
                      style={{ width: 13, height: 13, accentColor: colors.primary, flexShrink: 0 }} />
                    on
                  </label>
                </Field>
                <Field label="Noon buy: time" helper="IST; decided on that minute's 1m close. Edition 2: 12:00.">
                  <Input value={tsg2Config.noon_time ?? "12:00"} placeholder="12:00"
                    onChange={(e) => updateTSG2(["noon_time"], e.target.value.trim())}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: NIFTY move since entry %" helper="The move either way that triggers it (0.25).">
                  <Input type="number" min="0" step="0.05" value={tsg2Config.noon_move_pct ?? 0.25}
                    onChange={(e) => updateTSG2(["noon_move_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: premium cap ₹" helper="The dearest option of that type at or under this (120).">
                  <Input type="number" min="0" step="5" value={tsg2Config.noon_cap ?? 120}
                    onChange={(e) => updateTSG2(["noon_cap"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: stop %" helper="A resting stop this % under its entry (40), watched on every price.">
                  <Input type="number" min="0" step="5" value={tsg2Config.noon_stop_pct ?? 40}
                    onChange={(e) => updateTSG2(["noon_stop_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: break-even after + %" helper="Once a 1m close is this % above entry, the stop moves to entry (50). 0 = never.">
                  <Input type="number" min="0" step="5" value={tsg2Config.noon_be_pct ?? 50}
                    onChange={(e) => updateTSG2(["noon_be_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: check time" helper="At this minute it is sold if its close is below entry (13:30). Blank = no check; otherwise it runs to the exit time.">
                  <Input value={tsg2Config.noon_check ?? "13:30"} placeholder="none"
                    onChange={(e) => updateTSG2(["noon_check"], e.target.value.trim())}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: skip below ₹ per lot" helper="No noon buy when the day's P&amp;L at noon is below −this × lots (₹2,000 × 10 lots = −₹20,000). 0 = always.">
                  <Input type="number" min="0" step="250" value={tsg2Config.noon_min_mtm_per_lot ?? 2000}
                    onChange={(e) => updateTSG2(["noon_min_mtm_per_lot"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              {/* ── TSG_V2_20261216 END ── */}
            </>);

      // ── IC_SPLIT ── ONE body for BOTH instances. Local aliases bind the
      // shared markup to this sid's config + updaters; V2-only controls
      // (exit mode / carry times / adjustments) are gated on icSid below.
      case "IC_V1":
      case "IC_V2":
      case "IC_V4": {   // ── IC4_ICEFIELD_20261211 ── Icefield shares Icarus's body + its own group
        const icSid = id;
        const icV1Config = icConfigs[icSid];
        const updateICV1    = (path, v)        => updateIC(icSid, path, v);
        const updateICLeg   = (idx, k, v)      => updateICLegFor(icSid, idx, k, v);
        const updateICAdjust = (side, k, v)    => updateICAdjustFor(icSid, side, k, v);
        return (<>
              <Group title="Execution">
                <Field label="Mode" helper="OFF = no entry · PAPER = simulated · LIVE = real orders. Ships OFF.">
                  <ModeToggle value={icV1Config.trade_execution_mode}
                    onChange={(v) => updateICV1(["trade_execution_mode"], v)}
                    modes={ALL_MODES} />
                </Field>
                <Field label="Entry Time" helper="Strikes picked + all 4 legs entered at this instant (IST). One entry/day.">
                  <Input value={icV1Config.entry_time}
                    onChange={(e) => updateICV1(["entry_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                {IC_CARRY_SIDS.includes(icSid) ? (<>
                <Field label="Exit Mode"
                  helper="NEXT_OPEN (validated): legs carry ONE night, mandatory close at next-open time; only same-day-expiry entries square off intraday. EOD: legacy daily square-off at Exit Time.">
                  <Select value={icV1Config.exit_mode || "NEXT_OPEN"}
                    onChange={(e) => updateICV1(["exit_mode"], e.target.value)}
                    style={{ maxWidth: 140 }}>
                    <option value="NEXT_OPEN">NEXT_OPEN (carry)</option>
                    <option value="EOD">EOD (legacy)</option>
                  </Select>
                </Field>
                {(icV1Config.exit_mode || "NEXT_OPEN") === "NEXT_OPEN" ? (<>
                  <Field label="Next-Open Close" indent
                    helper="Mandatory close of carried legs at this instant next session (IST). First-candle rule: NO exits 09:15–09:16 — overnight GTTs are removed pre-market and this market close is the sole exit.">
                    <Input value={icV1Config.next_open_time || "09:16"}
                      onChange={(e) => updateICV1(["next_open_time"], e.target.value)}
                      style={{ maxWidth: 90 }} />
                  </Field>
                  <Field label="Expiry-Day Exit" indent
                    helper="Square-off ONLY for legs entered TODAY whose expiry is TODAY. Legs carried into expiry already closed at next-open.">
                    <Input value={icV1Config.expiry_exit_time || "15:28"}
                      onChange={(e) => updateICV1(["expiry_exit_time"], e.target.value)}
                      style={{ maxWidth: 90 }} />
                  </Field>
                  {/* ── IC2_HEDGE_FLAT_20261117 ── default ON (absent = ON) */}
                  <Field label="Close Hedges When Flat" indent
                    helper="When both shorts (L1/L2) are closed by SL/TP, sell the L3/L4 hedge buys straight away — even if an adjustment buy is still open — instead of holding them to the expiry close or next morning. Market hours only.">
                    <input type="checkbox" checked={icV1Config.hedge_close_when_flat !== false}
                      onChange={(e) => updateICV1(["hedge_close_when_flat"], e.target.checked)} />
                  </Field>
                </>) : (
                  <Field label="Exit Time" indent helper="Legacy EOD square-off for anything still open">
                    <Input value={icV1Config.exit_time}
                      onChange={(e) => updateICV1(["exit_time"], e.target.value)}
                      style={{ maxWidth: 90 }} />
                  </Field>
                )}
                </>) : (
                  /* ── IC_SPLIT ── IC_V1 is EOD by definition: no exit-mode
                     switch, no carry times. exit_mode stays "EOD" in config. */
                  <Field label="Exit Time"
                    helper="Full square-off of all open legs at this instant (IST). IC_V1 never carries overnight.">
                    <Input value={icV1Config.exit_time}
                      onChange={(e) => updateICV1(["exit_time"], e.target.value)}
                      style={{ maxWidth: 90 }} />
                  </Field>
                )}
              </Group>

              {/* ── IC_V2 ── ADJ_ON_MTC adjustment block (V2 only) ── */}
              {IC_CARRY_SIDS.includes(icSid) && (
              <Group title="Adjustment (on short stop exit)">
                <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  A short leg's stop exit — SL <em>or</em> Move-To-Cost scratch — arms a BUY
                  on the same option side, opening after the delay. Strike = highest premium
                  ≤ cap from a fresh chain snapshot at that moment; no eligible strike →
                  adjustment dropped (fail closed). Activations past 15:29 are dropped.
                </div>
                <Field label="Adjust on Stop" helper="Master switch for the adjustment machinery">
                  <input type="checkbox" checked={!!icV1Config.adjust_on_sl}
                    onChange={(e) => updateICV1(["adjust_on_sl"], e.target.checked)} />
                </Field>
                <Field label="Delay (s)" helper="Stop-exit → adjustment entry gap. 60 = next minute (backtest-validated)." indent>
                  <Input type="number" min="0" disabled={!icV1Config.adjust_on_sl}
                    value={icV1Config.adjust_delay_s ?? 60}
                    onChange={(e) => updateICV1(["adjust_delay_s"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="ADJ-Only Execution"
                  helper="Condor runs as a SIMULATION (no orders, no GTTs, no bookings — SLs/MTC/arming all simulated); ONLY adjustment legs trade for real per Mode. Requires Adjust on Stop." indent>
                  <input type="checkbox" checked={!!icV1Config.adjust_only}
                    disabled={!icV1Config.adjust_on_sl}
                    onChange={(e) => updateICV1(["adjust_only"], e.target.checked)} />
                </Field>
                {/* ── IC_ADJ_GRID_20261214 ── one row per field, one column per side: every box keeps
                    its width (the 8-column grid squeezed SL / TP to nothing, DEF-165) */}
                <div style={{ display: "grid", gridTemplateColumns: "minmax(64px, 0.7fr) minmax(116px, 1fr) minmax(116px, 1fr)", columnGap: 8, rowGap: 6, alignItems: "center", fontSize: 11, opacity: icV1Config.adjust_on_sl ? 1 : 0.45 }}>
                  <span style={{ color: colors.text.muted }}>Adjustment buy</span>
                  {["L1", "L2"].map((side) => {
                    const a = (icV1Config.adjust || {})[side] || {};
                    return (
                      <label key={side} style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, color: colors.text.primary, cursor: icV1Config.adjust_on_sl ? "pointer" : "default" }}>
                        <input type="checkbox" checked={!!a.enabled}
                          disabled={!icV1Config.adjust_on_sl}
                          onChange={(e) => updateICAdjust(side, "enabled", e.target.checked)} />
                        {side}·ADJ <span style={{ color: "#10b981", fontWeight: 600 }}>B·{side === "L1" ? "CE" : "PE"}</span>
                        <span style={{ color: colors.text.muted, fontWeight: 400 }}>{a.enabled ? "on" : "off"}</span>
                      </label>
                    );
                  })}
                  {[
                    { key: "lots", label: "Lots", def: 24, step: "1" },
                    { key: "premium_max", label: "Prem ≤ ₹", def: 85, step: "0.5", title: "Buy the richest premium at or under this" },
                    { key: "sl_val", label: "SL", def: 25, step: "1", mode: "sl_mode" },
                    { key: "tp_val", label: "TP", def: 0, step: "1", mode: "tp_mode", title: "Fixed target; 0 = none (run on the trail alone)" },
                    { key: "trail_arm", label: "Trail arm %", def: 0, step: "1", title: "Trailing target arms once the buy's minute close is this % above its entry (0 = off)" },
                    { key: "trail_pct", label: "Trail %", def: 0, step: "1", title: "Armed, the buy closes at the first minute close this % under its best close" },
                  ].map((row) => (
                    <Fragment key={row.key}>
                      <span style={{ color: colors.text.muted }} title={row.title}>{row.label}</span>
                      {["L1", "L2"].map((side) => {
                        const a = (icV1Config.adjust || {})[side] || {};
                        const dis = !icV1Config.adjust_on_sl || !a.enabled;
                        const num = (
                          <Input type="number" min="0" step={row.step} disabled={dis} value={a[row.key] ?? row.def}
                            onChange={(e) => updateICAdjust(side, row.key, Math.max(0, Number(e.target.value)))}
                            style={{ flex: "1 1 auto", minWidth: 56, width: 0 }} />
                        );
                        return (
                          <div key={side} style={{ display: "flex", gap: 4, minWidth: 0 }}>
                            {num}
                            {row.mode && (
                              <Select value={a[row.mode] || "pct"} disabled={dis}
                                onChange={(e) => updateICAdjust(side, row.mode, e.target.value)} style={{ flex: "0 0 56px", padding: "5px 4px" }}>
                                <option value="pct">%</option><option value="pts">pts</option>
                              </Select>
                            )}
                          </div>
                        );
                      })}
                    </Fragment>
                  ))}
                </div>
                {/* ── IC4_ED2_20261213 ── */}
                <div style={{ marginTop: 6, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  Trailing target (Icefield Edition 2): once the adjustment buy is <b>Trail arm %</b> above its entry, it closes at the
                  first minute close <b>Trail %</b> under its best close (exit reason TP). Set TP 0 to run on the trail alone; 0 / 0 = no
                  trail. LIVE: the broker GTT covers the stop only and the app watches the closes — keep the app running.
                </div>
              </Group>
              )}

              {/* ── IC4_ICEFIELD_20261211 ── Icefield only: D + H + R */}
              {icSid === "IC_V4" && (() => {
                const sc = icV1Config.second_condor || {};
                const rh = icV1Config.rsi_hold || {};
                const adjOff = !icV1Config.adjust_on_sl;
                return (
              <Group title="Icefield: opening drop · second condor · RSI hold">
                <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  The three rules Icefield adds to Icarus (study of 10–11 Dec 2026). The backtest
                  runs the same rules from these settings.
                </div>
                <Field label="Skip if NIFTY opens down (%)" helper="No adjustment buys — and no second condor — on a day NIFTY is down more than this from its open at entry (09:18: about the 09:17 close against the 09:15 open). The condor itself still trades. Decided once, at entry. 0 = off.">
                  <Input type="number" min="0" step="0.05" disabled={adjOff}
                    value={icV1Config.adjust_open_drop_pct ?? 0}
                    onChange={(e) => updateICV1(["adjust_open_drop_pct"], Math.max(0, Number(e.target.value) || 0))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Second condor" helper="When BOTH shorts are stopped (stop, cost stop or MTC market-out), sell a fresh condor — same legs, caps, lots and stops; no target, no adjustments, no RSI hold — after the delay, if that is no later than the latest time. Never while a short is open; at most once a day. Needs Adjust on Stop.">
                  <input type="checkbox" checked={!!sc.enabled} disabled={adjOff}
                    onChange={(e) => updateICV1(["second_condor", "enabled"], e.target.checked)} />
                </Field>
                <Field label="Delay (min)" helper="Minutes after the later short's stop" indent>
                  <Input type="number" min="1" disabled={adjOff || !sc.enabled} value={sc.delay_min ?? 30}
                    onChange={(e) => updateICV1(["second_condor", "delay_min"], Math.max(1, Number(e.target.value) || 30))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Latest time" helper="No second condor after this time (IST)" indent>
                  <Input value={sc.cutoff || "14:00"} disabled={adjOff || !sc.enabled}
                    onChange={(e) => updateICV1(["second_condor", "cutoff"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="RSI hold" helper="A condor short that reaches its stop while NIFTY's 1-minute RSI runs against it (call: RSI ≥ level, put: RSI ≤ 100 − level) is held instead of closed. It closes when RSI comes back with the premium still at or over the stop, or at the backstop. LIVE: the broker GTT sits at the backstop and the app watches the stop — keep the app running.">
                  <input type="checkbox" checked={!!rh.enabled}
                    onChange={(e) => updateICV1(["rsi_hold", "enabled"], e.target.checked)} />
                </Field>
                <Field label="RSI level" helper="70 = hold a call above RSI 70, a put below RSI 30" indent>
                  <Input type="number" min="50" max="95" disabled={!rh.enabled} value={rh.rsi_level ?? 70}
                    onChange={(e) => updateICV1(["rsi_hold", "rsi_level"], Math.min(95, Math.max(50, Number(e.target.value) || 70)))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Backstop (% over entry)" helper="A held short always closes here; the broker GTT is placed at this level" indent>
                  <Input type="number" min="1" disabled={!rh.enabled} value={rh.backstop_pct ?? 55}
                    onChange={(e) => updateICV1(["rsi_hold", "backstop_pct"], Math.max(1, Number(e.target.value) || 55))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Hold from" helper="Before this time a stop always closes (IST)" indent>
                  <Input value={rh.from_time || "09:30"} disabled={!rh.enabled}
                    onChange={(e) => updateICV1(["rsi_hold", "from_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Restore stop" helper="RSI back inside with the premium under the stop → the normal stop applies again" indent>
                  <input type="checkbox" checked={rh.restore !== false} disabled={!rh.enabled}
                    onChange={(e) => updateICV1(["rsi_hold", "restore"], e.target.checked)} />
                </Field>
              </Group>);
              })()}

              <Group title="Legs (L1/L2 short · L3/L4 wings)">
                <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  Strike = highest premium ≤ cap at entry. Shorts fail CLOSED (no strike → day
                  skipped); wings fall back to the cheapest available. SL 42% on shorts = the
                  Move-To-Cost trigger: one short stopping out re-pins the other to its own
                  entry. Lots 0 disables a leg (0 on L3/L4 = pure short strangle).
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "56px 62px minmax(64px, 1fr) minmax(64px, 1fr) minmax(122px, 1fr) minmax(122px, 1fr)", gap: 6, alignItems: "center", fontSize: 11, overflowX: "auto", paddingBottom: 2 /* ── PHONE_FIT_20261215 ── */ }}>
                  <span style={{ color: colors.text.muted }}>Leg</span>
                  <span style={{ color: colors.text.muted }}>Side</span>
                  <span style={{ color: colors.text.muted }}>Lots</span>
                  <span style={{ color: colors.text.muted }}>Prem ≤ ₹</span>
                  <span style={{ color: colors.text.muted }}>SL</span>
                  <span style={{ color: colors.text.muted }}>TP</span>
                  {icV1Config.legs.map((leg, i) => (<Fragment key={leg.id}>
                    <span style={{ fontWeight: 700, color: colors.text.primary }}>{leg.id}</span>
                    <span style={{ color: leg.action === "SELL" ? "#ef4444" : "#10b981", fontWeight: 600 }}>
                      {leg.action === "SELL" ? "S" : "B"}·{leg.opt_type}
                    </span>
                    <Input type="number" min="0" value={leg.lots}
                      onChange={(e) => updateICLeg(i, "lots", Math.max(0, Number(e.target.value)))} />
                    <Input type="number" min="0" step="0.5" value={leg.premium_max}
                      onChange={(e) => updateICLeg(i, "premium_max", Math.max(0, Number(e.target.value)))} />
                    <div style={{ display: "flex", gap: 3 }}>
                      <Input type="number" min="0" value={leg.sl_val}
                        onChange={(e) => updateICLeg(i, "sl_val", Math.max(0, Number(e.target.value)))} />
                      <Select value={leg.sl_mode} onChange={(e) => updateICLeg(i, "sl_mode", e.target.value)} style={{ width: 58 }}>
                        <option value="pct">%</option><option value="pts">pts</option>
                      </Select>
                    </div>
                    <div style={{ display: "flex", gap: 3 }}>
                      <Input type="number" min="0" value={leg.tp_val}
                        onChange={(e) => updateICLeg(i, "tp_val", Math.max(0, Number(e.target.value)))} />
                      <Select value={leg.tp_mode} onChange={(e) => updateICLeg(i, "tp_mode", e.target.value)} style={{ width: 58 }}>
                        <option value="pct">%</option><option value="pts">pts</option>
                      </Select>
                    </div>
                  </Fragment>))}
                </div>
              </Group>

              <Group title="Sizing & Ops">
                <Field label="Lot Size" helper="NIFTY lot size (65). Update here on an NSE revision — never hardcoded.">
                  <Input type="number" min="1" value={icV1Config.quantity.lot_size}
                    onChange={(e) => updateICV1(["quantity", "lot_size"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Freeze Qty" helper="NSE per-order freeze limit (NIFTY 1800, Mar-2026). Orders above floor(freeze/lot)×lot are sliced.">
                  <Input type="number" min="1" value={icV1Config.freeze_qty}
                    onChange={(e) => updateICV1(["freeze_qty"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Margin Guard" helper="Basket-margin check before entry. Confirmed shortfall blocks the day; API errors fail OPEN (advisory).">
                  <input type="checkbox" checked={!!icV1Config.margin_guard}
                    onChange={(e) => updateICV1(["margin_guard"], e.target.checked)} />
                </Field>
                <Field label="Allow Strangle Degrade" helper="If NO wing strike exists at entry: ON = enter as short strangle · OFF = skip the day (default)">
                  <input type="checkbox" checked={!!icV1Config.allow_strangle_degrade}
                    onChange={(e) => updateICV1(["allow_strangle_degrade"], e.target.checked)} />
                </Field>
                <Field label="Late-Entry Grace (s)" helper="App waking later than this past entry time skips the day">
                  <Input type="number" min="0" value={icV1Config.entry_late_grace_s}
                    onChange={(e) => updateICV1(["entry_late_grace_s"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                {/* ── IC_V2 ── gap defence layer 1 */}
                <Field label="GTT Limit Buffer %"
                  helper="SL-GTT buy-back limit sits this % past the trigger. 5% default — the old 0.3% rests off-market on any fast move (the GTT monitor's market-out escalation is layer 2).">
                  <Input type="number" min="0" step="0.5" value={icV1Config.gtt_limit_buffer_pct ?? 5}
                    onChange={(e) => updateICV1(["gtt_limit_buffer_pct"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
              </Group>
        </>);
      }

      case "SCALP_V5": return (<>
              <Group title="Execution">
                <Field label="Mode" helper="LIVE = real orders · PAPER = simulated">
                  <ModeToggle value={scalpV5Config.trade_execution_mode} onChange={(v) => updateScalpV5(["trade_execution_mode"], v)} />
                </Field>
                <Field label="Trade Side" helper="Which option sides to trade">
                  <SideToggle value={scalpV5Config.trade_side_mode} onChange={(v) => updateScalpV5(["trade_side_mode"], v)} />
                </Field>
              </Group>
 
              <Group title="Risk Management">
                <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  Fixed-point stop-loss and target on the bought option. 0 disables that
                  leg — with both at 0 the trade runs purely to its EMA exit (candle closes
                  below EMA20_HIGH).
                </div>
                <Field label="Stop Loss (points)" helper="SL = entry − points. 0 = disabled">
                  <Input type="number" min="0" value={scalpV5Config.sl_points}
                    onChange={(e) => updateScalpV5(["sl_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Take Profit (points)" helper="TP = entry + points. 0 = disabled">
                  <Input type="number" min="0" value={scalpV5Config.tp_points}
                    onChange={(e) => updateScalpV5(["tp_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>
 
              <Group title="Option Premium Filter">
                <Field label="Minimum Premium" helper="Skip options below this price">
                  <Input type="number" min="0" value={scalpV5Config.option_premium.min}
                    onChange={(e) => updateScalpV5(["option_premium", "min"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Maximum Premium" helper="Skip options above this price">
                  <Input type="number" min="0" value={scalpV5Config.option_premium.max}
                    onChange={(e) => updateScalpV5(["option_premium", "max"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>
 
              <Group title="Risk Limits (Daily)">
                <div style={{ marginBottom: spacing.sm, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  Daily P&amp;L limits (realised + open MTM). When hit, the open trade is
                  squared off and no new entries are taken for the rest of the day. 0 = disabled.
                </div>
                <Field label="Max Loss (₹)" helper="Square off + block entries after losing this much today. 0 = off">
                  <Input type="number" min="0" value={scalpV5Config.max_loss}
                    onChange={(e) => updateScalpV5(["max_loss"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 140 }} />
                </Field>
                <Field label="Max Profit (₹)" helper="Square off + block entries after gaining this much today. 0 = off">
                  <Input type="number" min="0" value={scalpV5Config.max_profit}
                    onChange={(e) => updateScalpV5(["max_profit"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 140 }} />
                </Field>
              </Group>
 
              <Group title="Order Quantity">
                <Field label="Number of Lots" helper={`1 lot = ${scalpV5Config.quantity.lot_size} units`}>
                  <Input type="number" min="1" value={scalpV5Config.quantity.lots}
                    onChange={(e) => updateScalpV5(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>
 
              <Group title="Trading Sessions">
                <Field label="Primary Session" helper="Main trading window">
                  <TimeRange
                    startValue={scalpV5Config.session.primary.start}
                    endValue={scalpV5Config.session.primary.end}
                    onStartChange={(e) => updateScalpV5(["session", "primary", "start"], e.target.value)}
                    onEndChange={(e)   => updateScalpV5(["session", "primary", "end"],   e.target.value)} />
                </Field>
                <Field label="Secondary Session">
                  <Checkbox
                    checked={scalpV5Config.session.secondary.enabled}
                    onChange={(e) => updateScalpV5(["session", "secondary", "enabled"], e.target.checked)}
                    label="Enable secondary trading window" />
                </Field>
                <Field label="Secondary Times" helper="Active only when secondary is enabled" indent>
                  <TimeRange
                    startValue={scalpV5Config.session.secondary.start}
                    endValue={scalpV5Config.session.secondary.end}
                    disabled={!scalpV5Config.session.secondary.enabled}
                    onStartChange={(e) => updateScalpV5(["session", "secondary", "start"], e.target.value)}
                    onEndChange={(e)   => updateScalpV5(["session", "secondary", "end"],   e.target.value)} />
                </Field>
                {/* ── SCALP_V5_LIVE_EOD_SETTINGS_20260826 ── text input, not
                    type="time" (unreliable under Tauri/WebKit); canonicalised
                    on blur, unparseable reverts to the 15:25 backstop. */}
                <Field label="EOD Square-off" helper="IST, 15:00–15:29. Open positions are closed at this time. Backtest favours 15:15.">
                  <Input type="text" value={scalpV5Config.eod_squareoff_time ?? "15:25"}
                    onChange={(e) => updateScalpV5(["eod_squareoff_time"], e.target.value)}
                    onBlur={(e) => updateScalpV5(["eod_squareoff_time"], canonEodHm(e.target.value))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>
            </>);

      case "APP": return <AppSettingsSection />;
      default:         return null;
    }
  }

  const activeMeta  = STRATEGY_META[primaryId] || {};
  const activeProps = detailProps[primaryId] || {};
  const activeFailed = loadFailed[primaryId];   // ── AUDIT_FIXES_20261224 ── (DEF-256)

  // ── PAPER_LOTS_20261030 ── one paper value per lots field; saved with the
  // strategy's own Save button (paper_lots rides inside the config).
  const paperLotsBind = {
    SCALP_V1: [scalpConfig, setScalpConfig],
    SCALP_V3: [scalpV3Config, setScalpV3Config],
    SCALP_V5: [scalpV5Config, setScalpV5Config],
    BB_V1:    [bbConfig, setBBConfig],
    BB_V2:    [bbV2Config, setBBV2Config],
    HA_V1:    [haConfig, setHAConfig],
    TMA_V1:   [tmaConfig, setTmaConfig],
    TMA_V2:   [tma2Config, setTma2Config],
    ORB_V1:   [orbConfig, setOrbConfig],
    EMC_V1:   [emcConfig, setEmcConfig],
    VET_V1:   [vetConfig, setVetConfig],
    BRK_V1:   [brkConfig, setBrkConfig],
    TSG_V1:   [tsgConfig, setTsgConfig],
    TSG_V2:   [tsg2Config, setTsg2Config],   // ── TSG_V2_20261216 ──
    IC_V1:    [icConfigs.IC_V1, (fn) => setICConfigs((p) => ({ ...p, IC_V1: fn(p.IC_V1) }))],
    IC_V2:    [icConfigs.IC_V2, (fn) => setICConfigs((p) => ({ ...p, IC_V2: fn(p.IC_V2) }))],
    IC_V4:    [icConfigs.IC_V4, (fn) => setICConfigs((p) => ({ ...p, IC_V4: fn(p.IC_V4) }))],   // ── IC4_ICEFIELD_20261211 ──
  };
  const [paperCfg, paperSet] = paperLotsBind[primaryId] || [null, null];
  const paperExtra = paperCfg && paperSet && isPaperLive(paperCfg.trade_execution_mode)
    ? <PaperLotsSection rows={adminPaperRows(primaryId, paperCfg)} paper={paperCfg.paper_lots}
        onSet={(next) => paperSet((c) => ({ ...c, paper_lots: next }))} />
    : null;

  return (
    <div style={{
      padding: isMobile ? spacing.md : settingsSpacing.xxl,
      background: colors.bg.page,   // ── THEME_KOLAM_P2_20260906 ──
      color: colors.text.primary,
      minHeight: "100vh",
      fontFamily: "var(--c-font-ui)",
      display: "flex",
      flexDirection: "column",
      gap: isMobile ? spacing.lg : settingsSpacing.xxl,
    }}>

      <div>
        <h1 style={{ margin: 0, fontSize: isMobile ? 22 : 26, fontWeight: 700, color: colors.text.primary }}>
          Strategy Settings
        </h1>
        <p style={{ margin: "5px 0 0", fontSize: 12, color: colors.text.muted }}>
          {isMobile ? "Pick a strategy to configure it." : "Select a strategy from the list to configure it."}
        </p>
      </div>

      {/* ── Master/detail shell ── */}
      <div style={{
        display: "flex",
        flexDirection: isMobile ? "column" : "row",
        gap: spacing.lg,
        alignItems: "stretch",
        minHeight: isMobile ? "auto" : 640,
      }}>

        {/* ── Sidebar rail ── */}
        {isMobile ? (
          <div style={{
            display: "flex", gap: spacing.sm, overflowX: "auto",
            paddingBottom: spacing.xs,
          }}>
            {(() => {   /* ── SETTINGS_OTHERS_20261117 ── chips: shown · Others · (open group) · App */
              const chip = (s) => {
              const active = primaryId === s.id;
              const isLive = isLiveMode(s.mode);   // ── FLEET_MODES_20260923 ──
              const isOff  = s.mode === "OFF";
              const ac     = STRATEGY_ACCENT[s.id] || colors.primary;
              return (
                <button key={s.id} onClick={() => pickRail(s.id)}
                  style={{
                    flexShrink: 0,
                    display: "flex", alignItems: "center", gap: 6,
                    padding: "8px 14px", borderRadius: 8,
                    borderLeft: `3px solid ${ac}`,
                    border: `1px solid ${active ? `${ac}66` : colors.border.medium}`,
                    borderLeftWidth: 3,
                    borderLeftColor: ac,
                    background: active ? `${ac}1f` : colors.bg.tertiary,
                    color: active ? colors.text.primary : colors.text.muted,
                    fontSize: 12, fontWeight: 600, cursor: "pointer",
                    whiteSpace: "nowrap",
                  }}>
                  <span style={{
                    width: 7, height: 7, borderRadius: "50%",
                    background: s.mode == null ? "transparent" : isOff ? colors.text.muted : isLive ? colors.success : colors.primary,
                  }} />
                  {STRATEGY_META[s.id]?.name || s.id}
                </button>
              );
              };
              return (<>
                {railShown.map(chip)}
                {railOthers.length > 0 && (
                  <button data-testid="settings-others" aria-expanded={othersOpen} onClick={toggleRailOthers}
                    style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 8, padding: "8px 14px", borderRadius: 8,
                      border: `1px dashed ${othersHasActive ? colors.primary : colors.border.medium}`, background: "transparent",
                      color: othersHasActive ? colors.text.primary : colors.text.muted, fontSize: 12, fontWeight: 600,
                      cursor: "pointer", whiteSpace: "nowrap" }}>
                    <DotCluster accents={othersAccents} max={4} size={8} />
                    Others · {railOthers.length}
                    <Chevron open={othersOpen} />
                  </button>
                )}
                {railOthers.length > 0 && othersOpen && (
                  <div data-testid="settings-others-list" style={{ display: "flex", gap: spacing.sm, flexShrink: 0, padding: 3,
                    borderRadius: 10, border: `1px dashed ${colors.border.medium}` }}>
                    {railOthers.map(chip)}
                  </div>
                )}
                {railApp.map(chip)}
              </>);
            })()}
          </div>
        ) : (
          <div style={{
            flex: "0 0 230px",
            display: "flex", flexDirection: "column", gap: 4,
            padding: spacing.sm,
            background: alpha(colors.bg.secondary, 38),
            border: `1px solid ${colors.border.medium}`,
            borderRadius: 12,
            alignSelf: "flex-start",
            position: "sticky", top: spacing.lg,
          }}>
            <div style={{ ...label, padding: `${spacing.sm}px ${spacing.md}px 4px` }}>
              Strategies
            </div>
            {(() => {   /* ── SETTINGS_OTHERS_20261117 ── shown · Others group · App Settings */
              const item = (s) => (
                <StrategyRailItem
                  key={s.id}
                  id={s.id}
                  name={STRATEGY_META[s.id]?.name || s.id}
                  mode={s.mode}
                  accent={STRATEGY_ACCENT[s.id]}
                  active={primaryId === s.id}
                  dirty={false}
                  onClick={() => pickRail(s.id)}
                />
              );
              return (<>
                {railShown.map(item)}
                {railOthers.length > 0 && (<>
                  <button data-testid="settings-others" aria-expanded={othersOpen} onClick={toggleRailOthers}
                    title={railOthers.map((x) => STRATEGY_META[x.id]?.name || x.id).join(", ")}
                    style={{
                      display: "flex", alignItems: "center", gap: spacing.sm, width: "100%", textAlign: "left",
                      marginTop: 6, padding: `${spacing.sm}px ${spacing.md}px`, borderRadius: 8, cursor: "pointer",
                      border: `1px dashed ${othersHasActive && !railOthersOpen ? colors.primary : colors.border.medium}`,
                      background: othersOpen ? alpha(colors.bg.tertiary, 60) : "transparent",
                      transition: "background 0.15s ease, border-color 0.15s ease",
                    }}
                    onMouseEnter={(e) => { if (!othersOpen) e.currentTarget.style.background = alpha(colors.bg.secondary, 50); }}
                    onMouseLeave={(e) => { if (!othersOpen) e.currentTarget.style.background = "transparent"; }}>
                    <DotCluster accents={othersAccents} />
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ fontSize: 13, fontWeight: 600, color: colors.text.secondary }}>Others</div>
                      <div style={{ ...label, marginTop: 2, fontSize: 9, color: colors.text.muted, whiteSpace: "nowrap",
                        overflow: "hidden", textOverflow: "ellipsis" }}>{othersSub}</div>
                    </div>
                    <Chevron open={othersOpen} />
                  </button>
                  <Collapse open={othersOpen} testid="settings-others-list">
                    <div style={{ display: "flex", flexDirection: "column", gap: 2, margin: "4px 0 2px 16px",
                      paddingLeft: 8, borderLeft: `1px solid ${colors.border.medium}` }}>
                      {railOthers.map((x) => (
                        <div key={x.id} style={{ opacity: primaryId === x.id ? 1 : 0.78 }}>{item(x)}</div>
                      ))}
                    </div>
                  </Collapse>
                </>)}
                {railApp.length > 0 && (
                  <div style={{ height: 1, background: colors.border.medium, margin: "6px 8px" }} />
                )}
                {railApp.map(item)}
              </>);
            })()}
          </div>
        )}

        {/* ── Detail pane ── */}
        {primaryId === "APP" ? (
          <div style={{
            background: colors.bg.secondary,
            border: `1px solid ${colors.border.medium}`,
            borderRadius: 12,
            padding: spacing.xl,
            height: "100%",
          }}>
            {renderDetailBody("APP")}
          </div>
        ) : (
          <DetailPane
            id={primaryId}
            name={activeMeta.name || primaryId}
            meta={activeMeta.sub || ""}
            mode={activeProps.mode}
            onSave={activeProps.onSave && (async () => {   /* ── SETTINGS_OTHERS_20261117 ── regroup right after a save */
              if (!(await askSave(primaryId, paperCfg))) return;   // ── LIVE_CONFIRM_20261224 ── LIVE or more lots asks first
              try { await activeProps.onSave(); } finally { refreshStrategyVisibility(); }
            })}
            saving={activeProps.saving}
            status={activeProps.status}
            /* ── AUDIT_FIXES_20261224 ── (DEF-256) */
            failed={!!activeFailed}
            extra={activeFailed ? <SettingsLoadFailed onRetry={retryFailed} unreadable={activeFailed.unreadable} /> : paperExtra}
          >
            {activeFailed ? null : renderDetailBody(primaryId)}
          </DetailPane>
        )}

      </div>

      {/* ── UI_ROLES_20261215 ── the Debug button was removed (unused) */}
      {confirmDialog}
    </div>
  );
}