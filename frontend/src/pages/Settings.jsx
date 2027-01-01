import { Fragment, useEffect, useRef, useState } from "react";   // ── SETTINGS_OTHERS_20261117 ── useRef
import { loadStrategySettings, saveStrategyConfig as postStrategyConfig, guardError } from "../api";   // ── AUDIT_FIXES_20261224 ── loadStrategySettings   // ── UI_SAY_IT_20261225 ── AdminSettings has its own saveStrategyConfig around the post
import { useStrategyVisibility, refreshStrategyVisibility, splitOthers } from "../hooks/useStrategyVisibility";   // ── LVB_SETTINGS_20261117 ── ── SETTINGS_OTHERS_20261117 ── splitOthers
import { DotCluster, Chevron, Collapse } from "../components/OthersGroup";   // ── SETTINGS_OTHERS_20261117 ──
import { colors, spacing, alpha } from "../tokens";   // ── UI_SAY_IT_20261225 ── (TD-356, DEF-283) alpha(): two hex digits after a theme variable are no colour, the browser drops them   // ── THEME_PHASE1_20260831 ── alpha()
import { useIsMobile } from "../hooks/useIsMobile";
import AppSettingsSection from "../components/AppSettingsSection";
import { useEntitlements } from "../hooks/useEntitlements";
import AccountSelector, { accountWords, alsoSaved, saveAccount } from "../components/AccountSelector"; // ACC2
import SettingsLoadFailed from "../components/SettingsLoadFailed";   // ── AUDIT_FIXES_20261224 ── (DEF-256)
import PaperLotsSection, { adminPaperRows, isPaperLive } from "../components/PaperLotsSection";   // ── PAPER_LOTS_20261030 ──
// ── UI_MASK ── non-admin licenses get the lots-only settings surface
import LotsOnlySettings from "./LotsOnlySettings";
import { useLiveConfirm } from "../components/LiveConfirm";   // ── LIVE_CONFIRM_20261224 ── (TD-340)
import { lotsProblem } from "../components/liveConfirmRules";
import { UnsavedBar, UnsavedDot, SaveFormButton, useSaver } from "../components/settings/UnsavedBar";   // ── UI_SAY_IT_20261225 ── (TD-356, finding 5) what is typed and not saved
import { changeWords, changedBelow } from "../components/settings/unsavedRules";
// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) mode, account and lots on top, the rest under "More settings"; names and colours from the one list
import { Field, Group, Note, ModeState, ModeToggle, RailItem, More, fieldStyle } from "../components/settings/form";
import { Button, Notice } from "../components/kit/ui";
import { stratName, stratSub, stratColor } from "../strategies/displayNames";
// ── UI_ROLES_20261215 ── the Debug button (components/DebugPanel) is no longer shown — unused
// ── CAS_2026 ── single source of truth for session boundaries
import { MARKET_START_HM, FNO_END_HM } from "../marketSession";

/* ─────────────────────────────────────────────
   Default configs
───────────────────────────────────────────── */

const DEFAULT_SCALP_CONFIG = {
  trade_execution_mode: "PAPER",
  min_sl_points:     0,
  max_sl_points:     0,
  risk_max_sl_points: 0,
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

// ── UI_ONE_LOOK_20261225 ── WINDOW_GUARD, in one place: the note at the times and the fold that opens for it
const tmaWindowError = (c) => (hmToMinUI(c.session_start) < hmToMinUI(c.session_end) && hmToMinUI(c.session_end) <= hmToMinUI(c.exit_time) ? ""
  : "Start before end, and end not after the exit time. No trades from the next start until this is right.");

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
  expiry_gap: { enabled: false, gap_pct: 0.25 },   // ── TMA2_EXPIRY_GAP_20261227 ── (TD-388) OFF by default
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
// ── TMA2_EXPIRY_GAP_20261227 ── expiry-day gap rule (TD-388)
function tma2GapError(c) {
  const g = c?.expiry_gap || {};
  if (!g.enabled) return "";
  const v = Number(g.gap_pct);
  if (!(v > 0 && v <= 3)) return "Gap % must be above 0 and at most 3";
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
// ── EMBER_F_20270101 ── BEGIN ── EMC_V1 "Ember", Edition F (TD-438): fixed rules; mode (OFF, PAPER or LIVE), lots, the units of a lot, days × lots, Sensex's expiry
// day and the five ways in change here. Only the three settings every edition has stand in these defaults: the others come with the app's answer and
// go back with it, so an app of before Edition F is not sent what it does not know.
const DEFAULT_EMC_CONFIG = {
  trade_execution_mode: "PAPER",
  lots: 1,
  dte_lot_mult: {},
};
// ── EMBER_F_20270101 ── END
// ── BB3_PAPER_20261226 ── BEGIN ── BB_V3 "Beacon": fixed rules (the BB3 study's L); only mode (OFF, PAPER or LIVE: ── BB3_LIVE_20261229 ──) and lots change
// here, every other key survives saves untouched (the form starts from the loaded config).
const DEFAULT_BB3_CONFIG = {
  trade_execution_mode: "PAPER",
  lots: 10,
};
// ── BB3_PAPER_20261226 ── END
// ── SNX_V1_20261228 ── BEGIN ── SNX_V1 "Sphinx" (TD-390): fixed rules; mode (OFF, PAPER or LIVE), lots and the four kinds of trade
// change here, every other key survives saves untouched (the form starts from the loaded config).
const DEFAULT_SNX_CONFIG = {
  trade_execution_mode: "PAPER",
  lots: 10,
  weekend_on: true,   // ── SNX_WEEKEND_20261229 ──
  evening_on: true, morning_on: true, break_on: true,
};
// ── SNX_V1_20261228 ── END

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
  const isMobile = useIsMobile();
  const [text, setText] = useState(fmtOffsetByDte(value));
  const typing = useRef(false);   // ── UI_SAY_IT_20261225 ── see DteMultInput
  useEffect(() => { if (!typing.current) setText(fmtOffsetByDte(value)); }, [JSON.stringify(value ?? {})]);
  return (
    <input type="text" value={text} placeholder="off, or like 0:0, 4+:-3" style={{ ...fieldStyle(isMobile), width: "100%", ...style }}
      onChange={(e) => { typing.current = true; setText(e.target.value); const r = parseOffsetByDte(e.target.value); if (!r.error) onCommit(r.map); }}
      onBlur={() => { typing.current = false; const r = parseOffsetByDte(text); onCommit(r.error ? text : r.map); setText(r.error ? text : fmtOffsetByDte(r.map)); }} />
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

function Input({ type = "text", value, onChange, min, max, step, disabled, placeholder, style }) {
  const isMobile = useIsMobile();
  return (
    <input
      type={type} value={value} onChange={onChange}
      min={min} max={max} step={step} disabled={disabled} placeholder={placeholder}
      style={{ ...fieldStyle(isMobile, disabled), width: "100%", transition: "border-color 0.15s", ...style }}
      onFocus={(e) => !disabled && (e.target.style.borderColor = colors.primary)}
      onBlur={(e)  => (e.target.style.borderColor = disabled ? colors.border.dark : colors.border.medium)}
    />
  );
}

function Select({ value, onChange, disabled, children, style }) {
  const isMobile = useIsMobile();
  return (
    <select
      value={value} onChange={onChange} disabled={disabled}
      style={{ ...fieldStyle(isMobile, disabled), width: "100%", transition: "border-color 0.15s", cursor: disabled ? "not-allowed" : "pointer", ...style }}
      onFocus={(e) => !disabled && (e.target.style.borderColor = colors.primary)}
      onBlur={(e)  => (e.target.style.borderColor = disabled ? colors.border.dark : colors.border.medium)}
    >
      {children}
    </select>
  );
}

function Checkbox({ checked, onChange, label: lbl, disabled }) {
  const isMobile = useIsMobile();
  return (
    <label style={{
      display: "inline-flex", alignItems: "center", gap: 10, minHeight: isMobile ? 44 : 32,
      cursor: disabled ? "not-allowed" : "pointer",
      fontSize: 14, color: disabled ? colors.text.muted : colors.text.primary,
      userSelect: "none",
    }}>
      <input type="checkbox" checked={checked} onChange={onChange} disabled={disabled}
        style={{ width: 18, height: 18, margin: 0, accentColor: colors.primary, flexShrink: 0, cursor: disabled ? "not-allowed" : "pointer" }} />
      {lbl ?? (checked ? "On" : "Off")}
    </label>
  );
}

function TimeRange({ startValue, endValue, onStartChange, onEndChange, disabled }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
      <Input type="time" value={startValue} onChange={onStartChange} disabled={disabled} style={{ width: 128 }} />
      <span style={{ fontSize: 13, color: colors.text.secondary, flexShrink: 0 }}>to</span>
      <Input type="time" value={endValue}   onChange={onEndChange}   disabled={disabled} style={{ width: 128 }} />
    </div>
  );
}

/* ── calls / both / puts ── */
function SideToggle({ value, onChange }) {
  const isMobile = useIsMobile();
  // ── UI_ONE_LOOK_20261225 ── (TD-360) the look of the kit's Segmented, but 44 px on a phone like every control of this page (Segmented has 40)
  return (
    <div role="group" aria-label="Trade Side" style={{ display: "inline-flex", padding: 3, borderRadius: 9, background: colors.bg.tertiary, gap: 2 }}>
      {[["CE", "CE"], ["BOTH", "Both"], ["PE", "PE"]].map(([v, text]) => (
        <button key={v} type="button" data-value={v} aria-pressed={v === value} onClick={() => onChange(v)} style={{ font: "inherit", fontSize: 13, fontWeight: 600, border: 0, borderRadius: 7, padding: "0 13px",
          minHeight: isMobile ? 44 : 30, cursor: "pointer", whiteSpace: "nowrap", background: v === value ? colors.bg.primary : "transparent", color: v === value ? colors.text.primary : colors.text.tertiary }}>{text}</button>
      ))}
    </div>
  );
}

// ── DTE_LOT_MULT_LIVE_20260911 ── "0:0, 4:1.5" ⇄ {0:0, 4:1.5}; edits commit on blur
function fmtDteMult(obj) {
  if (typeof obj === "string") return obj;   // ── EMBER_F_20270101 ── a text that could not be read, as it was typed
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
const DTE_TEXT = /^\s*(\d+\s*(DTE)?\s*:\s*[0-9]*\.?[0-9]+\s*([,;]\s*|$))*$/i;   // ── UI_SAY_IT_20261225 ── nothing in it that parseDteMult would leave out
function DteMultInput({ value, onCommit, style, keep }) {   // ── EMBER_F_20270101 ── keep: a text with a slip stays in the field, and Save says what is wrong with it
  const isMobile = useIsMobile();
  const [text, setText] = useState(fmtDteMult(value));
  // ── UI_SAY_IT_20261225 ── (TD-356) the form takes a readable text while it is typed, so that "not saved yet" shows at once;
  // leaving the field commits and tidies up as before, so what a save sends is the same
  const typing = useRef(false);
  useEffect(() => { if (!typing.current) setText(fmtDteMult(value)); }, [JSON.stringify(value || {})]);
  return (
    <input type="text" value={text} placeholder="like 0:0, 4:1.5" style={{ ...fieldStyle(isMobile), width: "100%", ...style }}
      onChange={(e) => { typing.current = true; setText(e.target.value); if (DTE_TEXT.test(e.target.value)) onCommit(parseDteMult(e.target.value)); }}
      onBlur={() => { typing.current = false; if (keep && !DTE_TEXT.test(text)) return onCommit(text); onCommit(parseDteMult(text)); setText(fmtDteMult(parseDteMult(text))); }} />
  );
}
// Trading days to expiry, in the Tuesday era: Wednesday 4 … Monday 1, Tuesday 0; a holiday week shifts by itself. The lots become
// max(1, round(lots × factor)); an open trade keeps the size it has, and a day of 0 is reported in the app (DTE_SKIP) and places no orders.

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
   Detail pane
───────────────────────────────────────────── */

function DetailPane({ id, mode, onSave, saving, status, children, failed, changed }) {   // ── AUDIT_FIXES_20261224 ── failed   ── UI_SAY_IT_20261225 ── changed; mode = the saved one
  const isMobile = useIsMobile();   // ── UI_SAY_IT_20261225 ── a long name and "Save changes" do not fit one line of a phone: the button goes to the next
  return (
    <div style={{ flex: "1 1 auto", minWidth: 0, background: colors.bg.secondary, border: `1px solid ${colors.border.medium}`, borderRadius: 12, overflow: "hidden" }}>
      <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "10px 14px", padding: isMobile ? "12px 14px" : "12px 20px",
        background: colors.bg.tertiary, borderBottom: `1px solid ${colors.border.medium}` }}>
        <span aria-hidden="true" style={{ width: 11, height: 11, borderRadius: 6, flexShrink: 0, background: stratColor(id) }} />
        <div style={{ flex: "1 1 180px", minWidth: 0 }}>
          <div style={{ fontSize: 17, fontWeight: 700, lineHeight: "22px", color: colors.text.primary }}>{stratName(id, true)}</div>
          <div style={{ fontSize: 12, lineHeight: "17px", color: colors.text.tertiary }}>{[stratSub(id, true), id].filter(Boolean).join(" · ")}</div>
        </div>
        {failed ? null : <ModeState mode={mode} size={12} />}
        {failed ? null : <SaveFormButton changed={changed} onClick={onSave} saving={saving} ok={status === "success"} />}   {/* ── UI_SAY_IT_20261225 ── what did not work is said in the bar */}
      </div>
      <div data-testid="settings-form" style={{ maxWidth: 1180, padding: isMobile ? "8px 14px 18px" : "10px 20px 22px" }}>{children}</div>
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
  // ── BB3_PAPER_20261226 ──
  const [bb3Config, setBb3Config] = useState(null);
  const [bb3Status, setBb3Status] = useState("");
  const [bb3Saving, setBb3Saving] = useState(false);
  // ── SNX_V1_20261228 ──
  const [snxConfig, setSnxConfig] = useState(null);
  const [snxStatus, setSnxStatus] = useState("");
  const [snxSaving, setSnxSaving] = useState(false);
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
      TMA_V1: loadTMA, TMA_V2: loadTMA2, VET_V1: loadVET, ORB_V1: loadORB, EMC_V1: loadEMC, BB_V3: loadBB3, SNX_V1: loadSNX /* ── SNX_V1_20261228 ── */, BRK_V1: loadBRK, TSG_V1: loadTSG, TSG_V2: loadTSG2 };
    return Promise.all(Object.keys(loadFailed).filter((sid) => loadFailed[sid]).map((sid) => (load[sid] || (() => loadIC(sid)))()));
  }
  // ── AUDIT_FIXES_20261224 END ──
  // ── UI_SAY_IT_20261225 BEGIN ── (TD-356, finding 5) every form as the app last gave it or took it. "Not saved yet" is measured
  // against it, and the list and the title show it. A strategy that could not be loaded has none: it never counts as changed.
  const [saved, setSaved] = useState({});
  const markSaved = (sid, form) => { setSaved((p) => ({ ...p, [sid]: form })); return form; };
  const [accounts, setAccounts] = useState({});   // {id: {from, to}}: an account that is picked and not saved
  const refused = useRef(null);   // why the last save was not taken; null = it was
  async function saveStrategyConfig(sid, config) {   // every save function below posts through this one; it sends what they always sent
    try {
      const r = await postStrategyConfig(sid, config);
      markSaved(sid, config);
      refused.current = null;
      return r;
    } catch (e) { refused.current = guardError(e); throw e; }
  }
  const saver = useSaver(saveOne);
  // ── UI_SAY_IT_20261225 END ──
  useEffect(() => { loadScalp(); loadBB(); loadBBV2(); loadHA(); loadScalpV3(); loadScalpV5(); IC_SIDS.forEach(loadIC); loadTMA(); loadTMA2(); loadTSG(); loadTSG2(); loadVET(); loadBRK(); loadORB(); loadEMC(); loadBB3(); loadSNX(); }, []);   // ── SNX_V1_20261228 ── loadSNX   // ── EMC_V1_LIVE_20261011 ── loadEMC   // ← TSG_V1, TMA_V2, VET_V1, BRK_V1 added

  // ── SCALP_V1 load / update / save ──────────
  async function loadScalp() {
    try {
      const d = await fetchSettings("SCALP_V1");
      setScalpConfig(markSaved("SCALP_V1", {
        ...DEFAULT_SCALP_CONFIG, ...d,
        trade_execution_mode: d?.trade_execution_mode || "PAPER",
        session: {
          ...DEFAULT_SCALP_CONFIG.session, ...d?.session,
          primary:   { ...DEFAULT_SCALP_CONFIG.session.primary,   ...d?.session?.primary   },
          secondary: { ...DEFAULT_SCALP_CONFIG.session.secondary, ...d?.session?.secondary },
        },
        option_premium: { ...DEFAULT_SCALP_CONFIG.option_premium, ...d?.option_premium },
        quantity:       { ...DEFAULT_SCALP_CONFIG.quantity,       ...d?.quantity       },
      }));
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
      setBBConfig(markSaved("BB_V1", {
        ...DEFAULT_BB_CONFIG,
        ...d,
        lots: Number(migratedLots),
      }));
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
      if (err) return;   // ── UI_SAY_IT_20261225 ── (DEF-274) was alert(): the Mac app shows none; the bar says why (formError)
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
      setBBV2Config(markSaved("BB_V2", { ...DEFAULT_BB_V2_CONFIG, ...d }));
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
      setHAConfig(markSaved("HA_V1", {
        ...DEFAULT_HA_CONFIG, ...d,
        target_override: { ...DEFAULT_HA_CONFIG.target_override, ...d?.target_override },
        option_premium:  { ...DEFAULT_HA_CONFIG.option_premium,  ...d?.option_premium  },
        quantity:        { ...DEFAULT_HA_CONFIG.quantity,         ...d?.quantity        },
        session: {
          ...DEFAULT_HA_CONFIG.session, ...d?.session,
          primary:   { ...DEFAULT_HA_CONFIG.session.primary,   ...d?.session?.primary   },
          secondary: { ...DEFAULT_HA_CONFIG.session.secondary, ...d?.session?.secondary },
        },
      }));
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
      setScalpV3Config(markSaved("SCALP_V3", {
        ...DEFAULT_SCALP_V3_CONFIG, ...d,
        option_premium: { ...DEFAULT_SCALP_V3_CONFIG.option_premium, ...d?.option_premium },
        quantity:       { ...DEFAULT_SCALP_V3_CONFIG.quantity,       ...d?.quantity       },
        session: {
          ...DEFAULT_SCALP_V3_CONFIG.session, ...d?.session,
          primary:   { ...DEFAULT_SCALP_V3_CONFIG.session.primary,   ...d?.session?.primary   },
          secondary: { ...DEFAULT_SCALP_V3_CONFIG.session.secondary, ...d?.session?.secondary },
        },
      }));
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
      setTmaConfig(markSaved("TMA_V1", {
        ...DEFAULT_TMA_CONFIG, ...d,
        quantity: { ...DEFAULT_TMA_CONFIG.quantity, ...(d?.quantity || {}) },
        c1: {
          ...DEFAULT_TMA_CONFIG.c1, ...(d?.c1 || {}),
          sell: { ...DEFAULT_TMA_CONFIG.c1.sell, ...(d?.c1?.sell || {}) },
          buy:  { ...DEFAULT_TMA_CONFIG.c1.buy,  ...(d?.c1?.buy  || {}) },
        },
      }));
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
      setTma2Config(markSaved("TMA_V2", {
        ...DEFAULT_TMA2_CONFIG, ...d,
        quantity: { ...DEFAULT_TMA2_CONFIG.quantity, ...(d?.quantity || {}) },
        trend_rules: { ...DEFAULT_TMA2_CONFIG.trend_rules, ...(d?.trend_rules || {}) },   // ── TMA2_TREND_RULES_20261211 ──
        weekend_kicker: { ...DEFAULT_TMA2_CONFIG.weekend_kicker, ...(d?.weekend_kicker || {}) },   // ── TMA2_WEEKEND_KICKER_20261214 ──
        expiry_gap: { ...DEFAULT_TMA2_CONFIG.expiry_gap, ...(d?.expiry_gap || {}) },   // ── TMA2_EXPIRY_GAP_20261227 ──
        s1: {
          ...DEFAULT_TMA2_CONFIG.s1, ...(d?.s1 || {}),
          main:  { ...DEFAULT_TMA2_CONFIG.s1.main,  ...(d?.s1?.main  || {}) },
          hedge: { ...DEFAULT_TMA2_CONFIG.s1.hedge, ...(d?.s1?.hedge || {}) },
        },
      }));
    } catch { setTma2Config({ ...DEFAULT_TMA2_CONFIG }); }
  }
  function updateTMA2(path, value) {
    const u = structuredClone(tma2Config);
    path.reduce((o, k, i) => { if (i === path.length - 1) o[k] = value; return o[k]; }, u);
    setTma2Config(u);
  }
  async function saveTMA2() {
    if (tma2TrendRulesError(tma2Config) || tma2KickerError(tma2Config) || tma2GapError(tma2Config)) { setTma2Status("error"); setTimeout(() => setTma2Status(""), 3000); return; }   // ── TMA2_TREND_RULES_20261211 ──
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
      setOrbConfig(markSaved("ORB_V1", { ...DEFAULT_ORB_CONFIG, ...d }));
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
  // ── EMC_V1_LIVE_20261011 BEGIN ── load / update / save (fixed rules).
  async function loadEMC() {
    try {
      const d = await fetchSettings("EMC_V1");
      setEmcConfig(markSaved("EMC_V1", { ...DEFAULT_EMC_CONFIG, ...d }));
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
  // ── BB3_PAPER_20261226 ── BEGIN ── load / update / save (fixed rules: mode, lots).
  async function loadBB3() {
    try {
      const d = await fetchSettings("BB_V3");
      setBb3Config(markSaved("BB_V3", { ...DEFAULT_BB3_CONFIG, ...d }));
    } catch { setBb3Config({ ...DEFAULT_BB3_CONFIG }); }
  }
  const updateBB3 = (k, v) => setBb3Config((c) => ({ ...c, [k]: v }));
  async function saveBB3() {
    setBb3Saving(true);
    try {
      await saveStrategyConfig("BB_V3", bb3Config);
      setBb3Status("success"); setTimeout(() => setBb3Status(""), 3000);
    } catch {
      setBb3Status("error");   setTimeout(() => setBb3Status(""), 3000);
    } finally { setBb3Saving(false); }
  }
  // ── BB3_PAPER_20261226 ── END
  // ── SNX_V1_20261228 ── BEGIN ── load / update / save (fixed rules: mode, lots, four switches).
  async function loadSNX() {
    try {
      const d = await fetchSettings("SNX_V1");
      setSnxConfig(markSaved("SNX_V1", { ...DEFAULT_SNX_CONFIG, ...d }));
    } catch { setSnxConfig({ ...DEFAULT_SNX_CONFIG }); }
  }
  const updateSNX = (k, v) => setSnxConfig((c) => ({ ...c, [k]: v }));
  async function saveSNX() {
    setSnxSaving(true);
    try {
      await saveStrategyConfig("SNX_V1", snxConfig);
      setSnxStatus("success"); setTimeout(() => setSnxStatus(""), 3000);
    } catch {
      setSnxStatus("error");   setTimeout(() => setSnxStatus(""), 3000);
    } finally { setSnxSaving(false); }
  }
  // ── SNX_V1_20261228 ── END
  // ── VET_V1 BEGIN ── load / update / save. Saved payload merged OVER
  // defaults so backend-only frozen keys (signal_tf, range_len, EMA pair,
  // warmup_sessions, wing_mode) survive every save untouched.
  async function loadVET() {
    try {
      const d = await fetchSettings("VET_V1");
      setVetConfig(markSaved("VET_V1", {
        ...DEFAULT_VET_CONFIG, ...d,
        quantity: { ...DEFAULT_VET_CONFIG.quantity, ...(d?.quantity || {}) },
      }));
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
      setVetConfig((c) => ({ ...c, hedge_enabled: toSave.hedge_enabled }));   // ── UI_SAY_IT_20261225 ── (TD-356) was toSave: what was typed while the save was on its way went away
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
      setBrkConfig(markSaved("BRK_V1", {
        ...DEFAULT_BRK_CONFIG, ...d,
        quantity: { ...DEFAULT_BRK_CONFIG.quantity, ...(d?.quantity || {}) },
      }));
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
      setTsgConfig(markSaved("TSG_V1", { ...DEFAULT_TSG_CONFIG, ...d, legs }));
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
      setTsg2Config(markSaved("TSG_V2", { ...DEFAULT_TSG2_CONFIG, ...d, legs }));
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
      setScalpV5Config(markSaved("SCALP_V5", {
        ...DEFAULT_SCALP_V5_CONFIG, ...d,
        option_premium: { ...DEFAULT_SCALP_V5_CONFIG.option_premium, ...d?.option_premium },
        quantity:       { ...DEFAULT_SCALP_V5_CONFIG.quantity,       ...d?.quantity       },
        session: {
          ...DEFAULT_SCALP_V5_CONFIG.session, ...d?.session,
          primary:   { ...DEFAULT_SCALP_V5_CONFIG.session.primary,   ...d?.session?.primary   },
          secondary: { ...DEFAULT_SCALP_V5_CONFIG.session.secondary, ...d?.session?.secondary },
        },
      }));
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
  if (!scalpConfig || !bbConfig || !bbV2Config || !haConfig || !scalpV3Config || !scalpV5Config || !icConfigs.IC_V1 || !icConfigs.IC_V2 || !icConfigs.IC_V4 || !tmaConfig || !tma2Config || !tsgConfig || !tsg2Config || !vetConfig || !brkConfig || !orbConfig || !emcConfig || !bb3Config || !snxConfig /* ── SNX_V1_20261228 ── */) {   /* ── EMC_V1_LIVE_20261011 ── emcConfig in the first-paint gate */   // ← TSG_V1, TMA_V2, BRK_V1, ORB_V1 added — ── ORB_BOOTFIX_20260904 ── a config missing from this gate crashes Settings on first paint (orbConfig was null at render)
    return (
      <div style={{ padding: 28, background: colors.bg.page, color: colors.text.primary, minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>   {/* ── THEME_KOLAM_P2_20260906 ── */}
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
      const form = markSaved(sid, {   // ── UI_SAY_IT_20261225 ──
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
      });
      setICConfigs((prev) => ({ ...prev, [sid]: form }));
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
    { id: "BB_V3",    mode: bb3Config.trade_execution_mode },   // ── BB3_PAPER_20261226 ──
    { id: "SNX_V1",   mode: snxConfig.trade_execution_mode },   // ── SNX_V1_20261228 ──
    { id: "BRK_V1",   mode: brkConfig.trade_execution_mode },   // ── BRK_V1 ──
    { id: "TSG_V1",   mode: tsgConfig.trade_execution_mode },   // ── TSG_V1 ──
    { id: "TSG_V2",   mode: tsg2Config.trade_execution_mode },   // ── TSG_V2_20261216 ──
    { id: "BB_V1",    mode: bbConfig.trade_execution_mode },
    { id: "BB_V2",    mode: bbV2Config.trade_execution_mode },
    { id: "HA_V1",    mode: haConfig.trade_execution_mode },
    { id: "APP",      mode: null },
  ].filter((s) => s.id === "APP" || allowsStrategy(s.id))
    .map((s) => ({ ...s, mode: loadFailed[s.id] ? null : saved[s.id]?.trade_execution_mode ?? s.mode }));   // ── AUDIT_FIXES_20261224 ── (DEF-256) a mode we did not read is not shown   ── UI_SAY_IT_20261225 ── the saved mode, not the one just picked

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
  const railName = (id) => (id === "APP" ? "App Settings" : stratName(id, true)), railColor = (id) => (id === "APP" ? colors.text.muted : stratColor(id));   // ── UI_ONE_LOOK_20261225 ──
  const othersAccents = railOthers.map((x) => railColor(x.id));
  const othersSub = `${railOthers.length} switched off`
    + (othersHasActive && !railOthersOpen ? ` · ${railName(primaryId)}` : "");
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
    BB_V3:    { mode: bb3Config.trade_execution_mode,     onSave: saveBB3,     saving: bb3Saving,     status: bb3Status },   // ── BB3_PAPER_20261226 ──
    SNX_V1:   { mode: snxConfig.trade_execution_mode,     onSave: saveSNX,     saving: snxSaving,     status: snxStatus },   // ── SNX_V1_20261228 ──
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
            <Group title="Mode and size" top>
              <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                <ModeToggle value={scalpConfig.trade_execution_mode} onChange={(v) => updateScalp(["trade_execution_mode"], v)} />
              </Field>
              {between}
              <Field label="Number of Lots" helper={`1 lot = ${scalpConfig.quantity.lot_size} units. Counts from the next trade.`}>
                <Input type="number" min="1" value={scalpConfig.quantity.lots}
                  onChange={(e) => updateScalp(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>
            <More key={id} {...more}>
            <Group title="Risk">
              <Note>Risk here = the distance from the entry price to the low of the last red candle.</Note>
              <Field label="Risk Min SL" helper="No trade when the signal's risk is less than this many points.">
                <Input type="number" min="0" value={scalpConfig.min_sl_points}
                  onChange={(e) => updateScalp(["min_sl_points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Risk Max SL" helper="No trade when the signal's risk is more than this many points. 0 = off.">
                <Input type="number" min="0" value={scalpConfig.risk_max_sl_points}
                  onChange={(e) => updateScalp(["risk_max_sl_points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Max SL Cap" helper="The stop is never further from the entry than this many points. 0 = off.">
                <Input type="number" min="0" value={scalpConfig.max_sl_points}
                  onChange={(e) => updateScalp(["max_sl_points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Risk / Reward" helper="Stop distance, as a multiple of the signal's risk. Tested with 1.">
                <Input type="number" step="0.1" min="0" value={scalpConfig.risk_reward_ratio}
                  onChange={(e) => updateScalp(["risk_reward_ratio"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            {/* ── SCALP_V1_LIVE_SETTINGS_20260825 ── redesign gates (sealed
                backtest config: RR 1 · EMA gate 89/30 ≥1 · TP 3.5× · session
                10:00–15:00). Fresh entry is HARDCODED ON in the engine. */}
            <Group title="Signal filters">
              <Field label="EMA Gate" helper="Sells only while the option's average price is falling. No data yet: no trade.">
                <Checkbox checked={!!scalpConfig.ema_gate?.enabled}
                  onChange={(e) => updateScalp(["ema_gate", "enabled"], e.target.checked)} />
              </Field>
              {!!scalpConfig.ema_gate?.enabled && (<>
                <Field label="Gate EMA Period" helper="Candles in that average, 10 to 300. Tested with 89.">
                  <Input type="number" min="10" max="300" value={scalpConfig.ema_gate?.period ?? 144}
                    onChange={(e) => updateScalp(["ema_gate", "period"], Math.max(10, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Slope Lookback (bars)" helper="The fall is measured over this many 1-minute candles. Tested with 30.">
                  <Input type="number" min="1" value={scalpConfig.ema_gate?.slope_lookback ?? 30}
                    onChange={(e) => updateScalp(["ema_gate", "slope_lookback"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Min Slope (pts)" helper="The average must have fallen at least this many points. Tested with 1.">
                  <Input type="number" min="0" step="0.1" value={scalpConfig.ema_gate?.min_slope_pts ?? 0}
                    onChange={(e) => updateScalp(["ema_gate", "min_slope_pts"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </>)}
              <Field label="TP Multiplier" helper="Target distance, as a multiple of the signal's risk. Tested with 3.5.">
                <Input type="number" min="0.5" step="0.1" value={scalpConfig.tp_multiplier ?? 1}
                  onChange={(e) => updateScalp(["tp_multiplier"], Math.max(0.5, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="VWAP Filter" helper="Sells only while the option is below its average price of the day. No data yet: no trade.">
                <Checkbox checked={!!scalpConfig.vwap_filter?.enabled}
                  onChange={(e) => updateScalp(["vwap_filter", "enabled"], e.target.checked)} />
              </Field>
              {/* ── SCALP_V1_LIVE_CONFIGB_20260827 ── clamp removed: the
                  negative tolerance band is a sealed Config B parameter now,
                  not an unvalidated exploration. NEGATIVE = allow entries up
                  to that many points ABOVE the session average. */}
              {!!scalpConfig.vwap_filter?.enabled && (
                <Field label="Min Pts Below" helper="How far below that average, in points. A minus value also allows prices that much above it.">
                  <Input type="number" step="0.5" value={scalpConfig.vwap_filter?.min_below_pts ?? 0}
                    onChange={(e) => updateScalp(["vwap_filter", "min_below_pts"], Number(e.target.value))}
                    style={{ maxWidth: 120 }} />
                </Field>
              )}
              {/* ── SCALP_V1_LIVE_CONFIGB_20260827 ── ATM skew (Config B).
                  "Sell dearer side" is the validated direction; the original
                  "cheaper" direction lost money on the full corpus and is
                  kept only so historical configs still render. */}
              <Field label="ATM Skew" helper="Compares the call and the put at the current strike. No price: no trade.">
                <Checkbox checked={!!scalpConfig.atm_skew_filter?.enabled}
                  onChange={(e) => updateScalp(["atm_skew_filter", "enabled"], e.target.checked)} />
              </Field>
              {!!scalpConfig.atm_skew_filter?.enabled && (<>
                <Field label="Skew Direction" helper="Which of the two may be sold. Tested with the dearer side.">
                  <Select value={scalpConfig.atm_skew_filter?.invert ? "dearer" : "cheaper"}
                    onChange={(e) => updateScalp(["atm_skew_filter", "invert"], e.target.value === "dearer")}
                    style={{ maxWidth: 320 }}>
                    <option value="dearer">Sell the dearer side</option>
                    <option value="cheaper">Sell the cheaper side (lost money in tests)</option>
                  </Select>
                </Field>
                <Field label="Min Skew Pts" helper="Smallest price difference between the two, in points. Tested with 0.">
                  <Input type="number" min="0" step="0.5" value={scalpConfig.atm_skew_filter?.min_diff_pts ?? 0}
                    onChange={(e) => updateScalp(["atm_skew_filter", "min_diff_pts"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </>)}
            </Group>

            <Group title="Daily limits">
              <Note>Counts closed and open trades of today. At a limit the open trade is closed and no new one starts today.</Note>
              <Field label="Max Loss (₹)" helper="Stops for today after losing this much. 0 = off.">
                <Input type="number" min="0" value={scalpConfig.max_loss}
                  onChange={(e) => updateScalp(["max_loss"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
              <Field label="Max Profit (₹)" helper="Stops for today after earning this much. 0 = off.">
                <Input type="number" min="0" value={scalpConfig.max_profit}
                  onChange={(e) => updateScalp(["max_profit"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
            </Group>

            <Group title="Option price">
              <Field label="Minimum Premium" helper="Skips options cheaper than this.">
                <Input type="number" min="0" value={scalpConfig.option_premium.min}
                  onChange={(e) => updateScalp(["option_premium", "min"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Maximum Premium" helper="Skips options dearer than this.">
                <Input type="number" min="0" value={scalpConfig.option_premium.max}
                  onChange={(e) => updateScalp(["option_premium", "max"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Trading times">
              <Field label="Primary Session" helper="New trades start only between these times.">
                <TimeRange
                  startValue={scalpConfig.session.primary.start}
                  endValue={scalpConfig.session.primary.end}
                  onStartChange={(e) => updateScalp(["session", "primary", "start"], e.target.value)}
                  onEndChange={(e)   => updateScalp(["session", "primary", "end"],   e.target.value)} />
              </Field>
              <Field label="Secondary Session" helper="Not used yet: trades start only in the primary session.">
                <Checkbox
                  checked={scalpConfig.session.secondary.enabled}
                  onChange={(e) => updateScalp(["session", "secondary", "enabled"], e.target.checked)} />
              </Field>
              <Field label="Secondary Times" helper="Not used yet." indent>
                <TimeRange
                  startValue={scalpConfig.session.secondary.start}
                  endValue={scalpConfig.session.secondary.end}
                  disabled={!scalpConfig.session.secondary.enabled}
                  onStartChange={(e) => updateScalp(["session", "secondary", "start"], e.target.value)}
                  onEndChange={(e)   => updateScalp(["session", "secondary", "end"],   e.target.value)} />
              </Field>
            </Group>
            </More>
      </>);
      case "BB_V1":    return (<>
            <Group title="Mode and size" top>
              <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                <ModeToggle value={bbConfig.trade_execution_mode} onChange={(v) => updateBB(["trade_execution_mode"], v)} />
              </Field>
              {between}
              <Field label="Total Lots" helper="Used for calls and for puts. Counts from the next trade.">
                <Input type="number" min="1" max="20" value={bbConfig.lots}
                  onChange={(e) => handleLotsChange(e.target.value)}
                  style={{ maxWidth: 100 }} />
              </Field>
            </Group>
            <More key={id} {...more}>
            <Group title="Trading times">
              <Field label="Session Start" helper="No new trades before this time.">
                <Input type="time" value={bbConfig.session_start}
                  onChange={(e) => updateBB(["session_start"], e.target.value)}
                  style={{ width: 128 }} />
              </Field>
              <Field label="Session End" helper="No new trades after this time. Exits by signal stop then too.">
                <Input type="time" value={bbConfig.session_end}
                  onChange={(e) => updateBB(["session_end"], e.target.value)}
                  style={{ width: 128 }} />
              </Field>
              <Field label="Auto Square-Off" helper="Open trades close at 15:15. Another time here changes nothing yet.">
                <Input type="time" value={bbConfig.auto_square_off_time}
                  onChange={(e) => updateBB(["auto_square_off_time"], e.target.value)}
                  style={{ width: 128 }} />
              </Field>
            </Group>

            <Group title="Stop and target">
              <Field label="Stop Loss %" helper="Stop, in percent of the entry price. 0 = off.">
                <Input type="number" step="0.1" min="0" max="100" value={bbConfig.sl_pct}
                  onChange={(e) => updateBB(["sl_pct"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Take Profit %" helper={multipleTargets ? "Not used: the two targets below count." : "Target, in percent of the entry price. 0 = off."}>
                <Input type="number" step="0.1" min="0" max="500"
                  value={bbConfig.tp_pct}
                  disabled={multipleTargets}
                  onChange={(e) => updateBB(["tp_pct"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Daily limits">
              <Note>Counts closed and open trades of today. At a limit the open trade is closed and no new one starts today.</Note>
              <Field label="Max Loss (₹)" helper="Stops for today after losing this much. 0 = off.">
                <Input type="number" min="0" value={bbConfig.max_loss}
                  onChange={(e) => updateBB(["max_loss"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
              <Field label="Max Profit (₹)" helper="Stops for today after earning this much. 0 = off.">
                <Input type="number" min="0" value={bbConfig.max_profit}
                  onChange={(e) => updateBB(["max_profit"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
            </Group>

            <Group title="Two targets" highlight={multipleTargets}>
              <Field label="Enable" helper={!canEnableMulti ? "Needs 2 lots or more." : "Splits a LIVE trade into two parts, each with its own target. PAPER closes everything at target 1."}>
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
                  label="Two targets"
                />
              </Field>

              <Field label="Target 1 %" helper="Target of the first part, in percent of the entry price." indent>
                <Input type="number" step="0.1" min="1" max="500"
                  value={bbConfig.tp1_pct}
                  disabled={!multipleTargets}
                  onChange={(e) => updateBB(["tp1_pct"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>

              <Field label="Target 2 %" helper="Target of the second part. Not below target 1." indent>
                <Input type="number" step="0.1" min="1" max="1000"
                  value={bbConfig.tp2_pct}
                  disabled={!multipleTargets}
                  onChange={(e) => updateBB(["tp2_pct"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
                {multipleTargets && bbConfig.tp2_pct < bbConfig.tp1_pct && (
                  <div style={{ fontSize: 13, color: colors.warning, marginTop: 4 }}>Target 2 is lower than target 1.</div>
                )}
              </Field>

              <Field label="Leg 1 Lots" helper="Lots that close at target 1." indent error={splitErr && multipleTargets ? splitErr : null}>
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
                  <span style={{ fontSize: 13, color: colors.text.secondary }}>of {bbConfig.lots} total</span>
                </div>
              </Field>

              <Field label="Leg 2 Lots" helper="The rest, worked out for you. Closes at target 2." indent>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <Input type="number" value={bbConfig.lots_leg2} disabled style={{ maxWidth: 100, opacity: 0.7 }} />
                  <span style={{ fontSize: 13, color: colors.text.secondary }}>lots</span>
                </div>
              </Field>

              <Field label="Trailing SL" helper="After target 1 the second part's stop moves to the entry price." indent>
                <Checkbox
                  checked={bbConfig.trailing_sl}
                  disabled={!multipleTargets}
                  onChange={(e) => updateBB(["trailing_sl"], e.target.checked)}
                />
              </Field>
            </Group>

            <Group title="Trade filters">
              <Field label="Max Premium (₹)" helper="Takes the dearest option at or below this price.">
                <Input type="number" min="1" value={bbConfig.max_premium}
                  onChange={(e) => updateBB(["max_premium"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Max Trades / Side" helper="Most trades a day for calls, and for puts. Counts from the next start of the app.">
                <Input type="number" min="1" max="10" value={bbConfig.max_trades_per_side}
                  onChange={(e) => updateBB(["max_trades_per_side"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Exit">
              <Field label="Exit Gap" helper="Closes when a candle ends against the trade within this many points of the trend line. 0 = only at the line.">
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
                  <span style={{ fontSize: 13, color: colors.text.secondary }}>points, 0 to 100</span>
                </div>
              </Field>
            </Group>
            </More>
      </>);
      case "BB_V2":    return (<>
            <Group title="Mode and size" top>
              <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                <ModeToggle
                  value={bbV2Config.trade_execution_mode}
                  onChange={(v) => updateBBV2(["trade_execution_mode"], v)}
                />
              </Field>
              {between}
              <Field label="CE Lots" helper="Lots for calls. Counts from the next trade.">
                <Input type="number" min="1" value={bbV2Config.ce_lots}
                  onChange={(e) => updateBBV2(["ce_lots"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="PE Lots" helper="Lots for puts. Counts from the next trade.">
                <Input type="number" min="1" value={bbV2Config.pe_lots}
                  onChange={(e) => updateBBV2(["pe_lots"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>
            <More key={id} {...more}>
            <Group title="Trading times">
              <Field label="Session Start" helper="No new trades before this time.">
                <Input type="time" value={bbV2Config.session_start}
                  onChange={(e) => updateBBV2(["session_start"], e.target.value)}
                  style={{ width: 128 }} />
              </Field>
              <Field label="Session End" helper="No new trades after this time. Exits by signal stop then too.">
                <Input type="time" value={bbV2Config.session_end}
                  onChange={(e) => updateBBV2(["session_end"], e.target.value)}
                  style={{ width: 128 }} />
              </Field>
              <Field label="Auto Square-Off" helper="Open trades close at 15:15. Another time here changes nothing yet.">
                <Input type="time" value={bbV2Config.auto_square_off_time}
                  onChange={(e) => updateBBV2(["auto_square_off_time"], e.target.value)}
                  style={{ width: 128 }} />
              </Field>
            </Group>

            <Group title="Stop and target">
              <Field label="Stop Loss %" helper="Stop, in percent of the entry price.">
                <Input type="number" step="0.1" min="0" max="100"
                  value={bbV2Config.sl_pct}
                  onChange={(e) => updateBBV2(["sl_pct"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Take Profit %" helper="Target, in percent of the entry price.">
                <Input type="number" step="0.1" min="0" max="100"
                  value={bbV2Config.tp_pct}
                  onChange={(e) => updateBBV2(["tp_pct"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Trade filters">
              <Field label="Max Premium (₹)" helper="Takes the dearest option at or below this price.">
                <Input type="number" min="1" value={bbV2Config.max_premium}
                  onChange={(e) => updateBBV2(["max_premium"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Max Trades / Side" helper="Most trades a day for calls, and for puts. Counts from the next start of the app.">
                <Input type="number" min="1" max="10" value={bbV2Config.max_trades_per_side}
                  onChange={(e) => updateBBV2(["max_trades_per_side"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Daily limits">
              <Note>Counts closed and open trades of today. At a limit the open trade is closed and no new one starts today.</Note>
              <Field label="Max Loss (₹)" helper="Stops for today after losing this much. 0 = off.">
                <Input type="number" min="0" value={bbV2Config.max_loss}
                  onChange={(e) => updateBBV2(["max_loss"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
              <Field label="Max Profit (₹)" helper="Stops for today after earning this much. 0 = off.">
                <Input type="number" min="0" value={bbV2Config.max_profit}
                  onChange={(e) => updateBBV2(["max_profit"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
            </Group>
            </More>
      </>);
      case "HA_V1":    return (<>
            {/* ── Execution ──
                OFF keeps data collection running while suppressing NEW entries.
                Any open trade still exits normally. */}
            <Group title="Mode and size" top>
              <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                <ModeToggle
                  value={haConfig.trade_execution_mode}
                  onChange={(v) => updateHA(["trade_execution_mode"], v)}
                />
              </Field>
              {haConfig.trade_execution_mode === "OFF" && <Note>Off: no new trades. An open trade is still managed to its exit.</Note>}
              {between}
              <Field label="Number of Lots" helper={`1 lot = ${haConfig.quantity.lot_size} units. Counts from the next trade.`}>
                <Input type="number" min="1" value={haConfig.quantity.lots}
                  onChange={(e) => updateHA(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>
            <More key={id} {...more}>
            <Group title="What it trades">
              <Field label="Trade Side" helper="Trades calls only, puts only, or both.">
                <SideToggle value={haConfig.trade_side_mode} onChange={(v) => updateHA(["trade_side_mode"], v)} />
              </Field>
            </Group>

            <Group title="Risk">
              <Field label="Risk : Reward" helper={haConfig.target_override?.enabled ? "Not used: the fixed target below counts." : "Target distance, as a multiple of the stop distance. 2 = twice as far."}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ fontSize: 13, color: colors.text.secondary }}>1 :</span>
                  <Input
                    type="number" step="0.1" min="0.1"
                    value={haConfig.risk_reward_ratio}
                    disabled={haConfig.target_override?.enabled}
                    onChange={(e) => updateHA(["risk_reward_ratio"], Math.max(0.1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }}
                  />
                </div>
              </Field>

              <Field label="Fixed Target Override" helper="Uses a fixed number of points as the target instead.">
                <Checkbox
                  checked={haConfig.target_override?.enabled ?? false}
                  onChange={(e) => updateHA(["target_override", "enabled"], e.target.checked)} />
              </Field>
              <Field label="Target Points" helper="Target this many points above the entry price." indent>
                <Input
                  type="number" min="0" step="0.5"
                  disabled={!haConfig.target_override?.enabled}
                  value={haConfig.target_override?.points ?? 0}
                  onChange={(e) => updateHA(["target_override", "points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }}
                />
              </Field>

              <Field label="Min SL (points)" helper="No trade when the stop would be closer than this many points. 0 = off.">
                <Input type="number" min="0" step="0.5" value={haConfig.min_sl_points}
                  onChange={(e) => updateHA(["min_sl_points"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>

              <Field label="Max Trades / Side" helper="Most trades a day for calls, and for puts. Counts from the next start of the app.">
                <Input type="number" min="1" max="20" value={haConfig.max_trades_per_side}
                  onChange={(e) => updateHA(["max_trades_per_side"], Math.max(1, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>

              {/* ── HA_COND_FILTER BEGIN ── entry-condition multi-select.
                  Applies in BOTH PAPER and LIVE (gate sits in the shared
                  signal path in ha_tick_engine, before arbitration). The last
                  enabled chip cannot be turned off — empty is ambiguous; the
                  backend treats absent/empty as ALL, so we never persist one. */}
              <Field label="Entry Conditions" helper="Only these signals may open a trade, on PAPER and LIVE. At least one stays on.">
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
                          minHeight: isMobile ? 44 : 36, padding: "0 16px", borderRadius: 7, fontFamily: "inherit", fontSize: 14, fontWeight: 600,
                          cursor: lastOn ? "not-allowed" : "pointer",
                          border: `1px solid ${on ? colors.primary : colors.border.light}`,   /* ── THEME_PHASE2B_20260831 ── */
                          background: on ? alpha(colors.primary, 15) : "transparent",
                          color: on ? colors.text.primary : colors.text.tertiary,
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

            <Group title="Option price">
              <Field label="Minimum Premium" helper="Skips options cheaper than this.">
                <Input type="number" min="0" value={haConfig.option_premium.min}
                  onChange={(e) => updateHA(["option_premium", "min"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
              <Field label="Maximum Premium" helper="Skips options dearer than this.">
                <Input type="number" min="0" value={haConfig.option_premium.max}
                  onChange={(e) => updateHA(["option_premium", "max"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 120 }} />
              </Field>
            </Group>

            <Group title="Daily limits">
              <Note>Counts closed and open trades of today. At a limit the open trade is closed and no new one starts today.</Note>
              <Field label="Max Loss (₹)" helper="Stops for today after losing this much. 0 = off.">
                <Input type="number" min="0" value={haConfig.max_loss}
                  onChange={(e) => updateHA(["max_loss"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
              <Field label="Max Profit (₹)" helper="Stops for today after earning this much. 0 = off.">
                <Input type="number" min="0" value={haConfig.max_profit}
                  onChange={(e) => updateHA(["max_profit"], Math.max(0, Number(e.target.value)))}
                  style={{ maxWidth: 140 }} />
              </Field>
            </Group>

            <Group title="Trading times">
              <Field label="Primary Session" helper="New trades start only between these times.">
                <TimeRange
                  startValue={haConfig.session.primary.start}
                  endValue={haConfig.session.primary.end}
                  onStartChange={(e) => updateHA(["session", "primary", "start"], e.target.value)}
                  onEndChange={(e)   => updateHA(["session", "primary", "end"],   e.target.value)} />
              </Field>
              <Field label="Secondary Session" helper="Not used yet: trades start only in the primary session.">
                <Checkbox
                  checked={haConfig.session.secondary.enabled}
                  onChange={(e) => updateHA(["session", "secondary", "enabled"], e.target.checked)} />
              </Field>
              <Field label="Secondary Times" helper="Not used yet." indent>
                <TimeRange
                  startValue={haConfig.session.secondary.start}
                  endValue={haConfig.session.secondary.end}
                  disabled={!haConfig.session.secondary.enabled}
                  onStartChange={(e) => updateHA(["session", "secondary", "start"], e.target.value)}
                  onEndChange={(e)   => updateHA(["session", "secondary", "end"],   e.target.value)} />
              </Field>
            </Group>
            </More>
      </>);
      case "TMA_V1": return (<>
              {/* ── TMA_V1 BEGIN ── Redesigned 2026-07-20 to the IC_V1 layout
                  system (Group / Field / Input / Select), replacing the
                  hand-rolled grid. Signal params (EMA 5/13/89 @5m) stay
                  absent by design — fixed for backtest parity, and the
                  house convention is that indicator names aren't exposed. */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: PAPER = simulated at candle closes · LIVE = real orders (hedge bought first, GTT stop, cancel-verified exits). Applies from the NEXT entry — an open position keeps the mode it was opened with. */}
                  <ModeToggle value={tmaConfig.trade_execution_mode}
                    onChange={(v) => updateTMA(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Note>Takes the dearest option at or below each price. The sold option lies against the trend; the hedge is a cheaper one of the same type. Both legs need lots. Stop and target sit on the sold option, and the hedge closes with it. 0 = off.</Note>
                <div data-grid="legs" style={{ display: "grid", gridTemplateColumns: "72px minmax(64px, 1fr) minmax(64px, 1fr) minmax(126px, 1fr) minmax(126px, 1fr)", gap: 6, alignItems: "center", fontSize: 13, color: colors.text.secondary, overflowX: "auto", paddingBottom: 2 /* ── PHONE_FIT_20261215 ── */, maxWidth: 820 }}>
                  <span>Leg</span>
                  <span>Lots</span>
                  <span>Prem ≤ ₹</span>
                  <span>Stop</span>
                  <span>Target</span>

                  <span style={{ fontWeight: 600, color: colors.text.primary }}>Sell</span>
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

                  <span style={{ fontWeight: 600, color: colors.text.primary }}>Hedge</span>
                  <Input type="number" min="1" value={tmaConfig.c1.buy.lots}
                    onChange={(e) => updateTMA(["c1", "buy", "lots"], Math.max(1, Number(e.target.value)))} />
                  <Input type="number" min="0" step="0.5" value={tmaConfig.c1.buy.premium_max}
                    onChange={(e) => updateTMA(["c1", "buy", "premium_max"], Math.max(0, Number(e.target.value)))} />
                  <span>as the sold one</span>
                  <span>as the sold one</span>
                </div>
                <Note>%: of the entry price. pts: points from it. ₹: a fixed price; one on the wrong side of the entry price is ignored.</Note>
                <Field label="Margin Guard" helper="LIVE only. No new trade when free margin is below 1.25 times what it needs. No answer from the broker: it trades.">
                  <Checkbox checked={!!tmaConfig.margin_guard}
                    onChange={(e) => updateTMA(["margin_guard"], e.target.checked)} />
                </Field>
              </Group>
              <More key={id} {...more}>
              <Group title="Entry and exit">
                <Field label="Trade Mode" helper="Intraday closes every day at the exit time. Positional keeps a trade overnight, until its expiry day.">
                  <Select value={tmaConfig.trade_mode}
                    onChange={(e) => updateTMA(["trade_mode"], e.target.value)}
                    style={{ maxWidth: 260 }}>
                    <option value="INTRADAY">Intraday: closes every day</option>
                    <option value="POSITIONAL">Positional: keeps to expiry day</option>
                  </Select>
                </Field>
                <Field label="Entry Window" helper="New trades start only between these times. An open trade is watched all day. Counts from the next trading day.">
                  <TimeRange
                    startValue={tmaConfig.session_start}
                    endValue={tmaConfig.session_end}
                    onStartChange={(e) => updateTMA(["session_start"], e.target.value)}
                    onEndChange={(e) => updateTMA(["session_end"], e.target.value)} />
                </Field>
                <Field label="Exit Time" helper="Trades close at this time: every day, or on expiry day when positional.">
                  <Input value={tmaConfig.exit_time}
                    onChange={(e) => updateTMA(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Max Trades/Day" helper="Most trades a day. 0 = no limit. Only one is open at a time.">
                  <Input type="number" min="0" value={tmaConfig.c1.max_trades_per_day}
                    onChange={(e) => updateTMA(["c1", "max_trades_per_day"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                {/* WINDOW_GUARD — the loop ABORTS at boot (no trading, log-only)
                    unless start < end ≤ exit. Surface it here rather than let
                    a saved config silently kill tomorrow's session. */}
                {tmaWindowError(tmaConfig) && <div style={{ marginTop: 10 }}><Notice compact title="These times do not fit." text={tmaWindowError(tmaConfig)} /></div>}
              </Group>

              <Group title="Sizes and orders">
                <Field label="Lot Size" helper="Units in one lot, set by NSE. Change it only when NSE does.">
                  <Input type="number" min="1" value={tmaConfig.quantity.lot_size}
                    onChange={(e) => updateTMA(["quantity", "lot_size"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Hedge Fallback" helper="No hedge at or below its price: takes the cheapest one there is. Off: skips the trade.">
                  <Checkbox checked={tmaConfig.wing_mode === "real_fallback"}
                    onChange={(e) => updateTMA(["wing_mode"], e.target.checked ? "real_fallback" : "skip")} />
                </Field>
                {/* AT_EOD_DAILY — mirrors the backtest's "At EOD time, daily"
                    dropdown (carry all / cut losers). A disabled checkbox read
                    as "missing option" (2026-07-21); an explicit two-choice
                    control that only renders for POSITIONAL is clearer, and
                    INTRADAY gets a plain statement of what it does instead. */}
                {tmaConfig.trade_mode === "POSITIONAL" ? (
                  <Field label="At end of day, daily" helper="At the exit time: keep every trade, or close a losing one. On expiry day everything closes.">
                    <Select value={tmaConfig.cut_neg_mtm_eod ? "ON" : "OFF"}
                      onChange={(e) => updateTMA(["cut_neg_mtm_eod"], e.target.value === "ON")}
                      style={{ maxWidth: 260 }}>
                      <option value="OFF">Carry all overnight</option>
                      <option value="ON">Keep winners, close a loser</option>
                    </Select>
                  </Field>
                ) : (
                  <Field label="At end of day, daily" helper="Intraday closes everything at the exit time, so there is nothing to choose.">
                    <span style={{ fontSize: 13, color: colors.text.secondary }}>Closes everything</span>
                  </Field>
                )}
              </Group>
              </More>
              {/* ── TMA_V1 END ── */}
      </>);

      case "BRK_V1": return (<>
              {/* ── BRK_V1 BEGIN ── Sealed Config A; the only decisions a
                  user makes are mode, size and whether Config B's second
                  session runs. Frozen and NOT rendered: select 09:25 <₹180,
                  break ≥₹180 (09:29 close), buy 09:30, SL −16 / TP +46,
                  EOD 15:15 — changing those leaves the seal. */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  <ModeToggle value={brkConfig.trade_execution_mode}
                    onChange={(v) => updateBRK(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Field label="Lots" helper="1 lot = 65 units. Counts from the next trade.">
                  <Input type="number" min="1" max="100" value={brkConfig.quantity.lots}
                    onChange={(e) => updateBRK(["quantity", "lots"], Math.max(1, parseInt(e.target.value || "1", 10)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                {/* ── DTE_LOT_MULT_LIVE_20260911 ── */}
                <Field label="DTE × lots" helper="Trading days to expiry : times the lots, like 0:0, 4:1.5. 0 = no new trade that day. Days not listed trade the lots above. Counts from the next trading day. The default trades on expiry day only: 1:0, 2:0, 3:0, 4:0.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: DEFAULT 1:0, 2:0, 3:0, 4:0 = BRK trades EXPIRY DAY ONLY. 2020–26 split-half: BRK's edge is confined to 0DTE (net/DD 7.1 / 4.4 by half); on 1–3DTE it earns ₹4.8L in six years at net/DD 1.5. ORB takes the other days. */}
                  <DteMultInput value={brkConfig.dte_lot_mult} onCommit={(o) => updateBRK(["dte_lot_mult"], o)} style={{ maxWidth: 220 }} />
                </Field>
                <Note>Fixed rules, see the strategy's PDF.</Note>
              </Group>
              <More key={id} {...more}>
              <Group title="Second window">
                <Field label="Enable 10:25 window" helper="Adds a second trade at 10:30, with the same stop and target. It lost money in the 2026 tests: watch it on PAPER first.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Config B: a second selection at 10:25, decision at 10:30 — same levels, same SL/TP. Backtest: +₹4.6L combined, BUT the slice is 2020/2024-weighted and NEGATIVE through 2026. Paper mandate: track the BRK·S2 slice separately; if it stays negative after a full paper quarter, switch this OFF. */}
                  <Checkbox checked={!!brkConfig.s2_enabled}
                    onChange={(e) => updateBRK(["s2_enabled"], e.target.checked)} />
                </Field>
                {brkConfig.s2_enabled && (<>
                  <Field label="Only if flat" helper="No second trade while the morning trade is still open. Leave this on.">
                    <Checkbox checked={!!brkConfig.s2_only_if_flat}
                      onChange={(e) => updateBRK(["s2_only_if_flat"], e.target.checked)} />
                  </Field>
                  <Field label="Only after a losing morning" helper="The second trade comes only after a losing morning, or one without a trade. Leave this on.">
                    <Checkbox checked={!!brkConfig.s2_only_if_loss}
                      onChange={(e) => updateBRK(["s2_only_if_loss"], e.target.checked)} />
                  </Field>
                </>)}
              </Group>
              <Group title="Fixed rules">
                <Note>At 09:25 it takes the call and the put nearest below ₹180. At 09:30 it buys the one whose 09:29 close is at or above ₹180.</Note>
                <Note>Stop 16 points below the buying price, target 46 points above. Everything closes at 15:15. One trade for each window, weekly options only.</Note>
                <Note>The tests, what did not work and the rules for PAPER: BRK_V1_Strategy_Bible_20260902.pdf.</Note>
              </Group>
              </More>
              {/* ── BRK_V1 END ── */}
            </>);
      case "ORB_V1": return (<>
              {/* ── ORB_V1 BEGIN ── fixed rules: only the fields below are meant to change. */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  <ModeToggle value={orbConfig.trade_execution_mode} onChange={(v) => updateORB("trade_execution_mode", v)} />
                </Field>
                {between}
                <Field label="Lots" helper="1 lot = 65 units. Counts from the next trade.">
                  <Input type="number" min="1" value={orbConfig.lots}
                    onChange={(e) => updateORB("lots", Number(e.target.value) || 1)}
                    style={{ maxWidth: 120 }} />
                </Field>
                {/* ── DTE_LOT_MULT_LIVE_20260911 ── DEFAULT 0:0 = ORB skips expiry day. 2024–26 ORB on expiry day: net/DD 0.08 (₹29k in 2.6 years) while
                    BRK made ₹3.9L on the same days, so BRK takes expiry day and ORB the other four. ORB 4 days out is its strongest day (net/DD 21). */}
                <Field label="DTE × lots" helper="Trading days to expiry : times the lots, like 0:0, 4:1.5. 0 = no new trade that day. Days not listed trade the lots above. Counts from the next trading day. The default skips expiry day: 0:0. BRK trades that day.">
                  <DteMultInput value={orbConfig.dte_lot_mult} onCommit={(o) => updateORB("dte_lot_mult", o)} style={{ maxWidth: 220 }} />
                </Field>
                <Note>Fixed rules, see the strategy's PDF.</Note>
              </Group>
              <More key={id} {...more}>
                <Group title="Target">
                  <Field label="Profit target" helper="Target, in percent of the buying price.">
                    <Select value={Number(orbConfig.target_value)}
                      onChange={(e) => updateORB("target_value", Number(e.target.value))}
                      style={{ maxWidth: 220 }}>
                      <option value={50}>+50% (less risk)</option>
                      <option value={60}>+60% (more profit)</option>
                    </Select>
                  </Field>
                </Group>
                <Group title="Fixed rules">
                  <Note>Buys weekly NIFTY options when NIFTY leaves the range of its first 15 minutes. New trades until 12:00, everything is closed by 13:00.</Note>
                  <Note>The stop follows NIFTY: a move of 0.04% against the trade, looked at on each 1-minute close.</Note>
                  <Note>Two trades a day at most. Do not lower that: each of the two makes up for the bad periods of the other.</Note>
                  {/* ── INDEX_HISTORY_20261228 ── was: Before LIVE: at least two expiry cycles on PAPER that match the backtest. More: docs/ORB_V1_BIBLE.pdf. */}
                  <Note>Keep it OFF until it has been studied again. Most of the profit in its study came from a fault in the stored NIFTY history. Corrected backtest, August 2020 to December 2026 at 10 lots: profit ₹11.9 lakh, deepest drop ₹9.02 lakh. With ₹0.50 slippage on each order it loses money.</Note>
                </Group>
              </More>
              {/* ── ORB_V1 END ── */}
            </>);
      case "EMC_V1": return (<>
              {/* ── EMBER_F_20270101 ── BEGIN ── (TD-438) Ember, Edition F: fixed rules (engine/emc/ember_core.py); mode, size, Sensex's expiry day and which of its five ways in it takes.
                  What an app of before this edition does not know is not shown: its answer has no edition. */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. Counts from the next trade.">
                  <ModeToggle value={emcConfig.trade_execution_mode} modes={emcConfig.edition ? ["OFF", "PAPER", "LIVE"] : undefined} onChange={(v) => updateEMC("trade_execution_mode", v)} />
                </Field>
                {between}
                <Field label="Lots" helper="For every trade it takes. Counts from the next trade.">
                  <Input type="number" min="1" value={emcConfig.lots}
                    onChange={(e) => updateEMC("lots", Number(e.target.value) || 1)}
                    style={{ maxWidth: 120 }} />
                </Field>
                {emcConfig.edition === "F" && (<>
                  <Field label="NIFTY units per lot" helper="0 = the contract's own lot, 65 units. Only multiples of it can be traded.">
                    <Input type="number" min="0" value={emcConfig.lot_size_n}
                      onChange={(e) => updateEMC("lot_size_n", Math.max(0, Math.floor(Number(e.target.value)) || 0))}
                      style={{ maxWidth: 120 }} />
                  </Field>
                  <Field label="Sensex units per lot" helper="0 = the contract's own lot, 25 units. Only multiples of it can be traded.">
                    <Input type="number" min="0" value={emcConfig.lot_size_s}
                      onChange={(e) => updateEMC("lot_size_s", Math.max(0, Math.floor(Number(e.target.value)) || 0))}
                      style={{ maxWidth: 120 }} />
                  </Field>
                </>)}
                <Field label="DTE × lots (0 = skip)" helper="Trading days to expiry : times the lots, like 0:2, 3:0. 0 = no new trade that day. Days not listed trade the lots above. Counts from the next trade.">
                  <DteMultInput keep value={emcConfig.dte_lot_mult} onCommit={(o) => updateEMC("dte_lot_mult", o)} style={{ maxWidth: 220 }} />
                </Field>
                {emcConfig.edition === "F" && (<>
                  {[["sensex_expiry_on", "Sensex on its expiry day", "On the day Sensex's weekly contract ends, Ember trades Sensex instead of NIFTY. For DTE × lots that day counts as 0."],
                    ["pause_on", "Pause", "Calls are unusually cheap against puts and the index has not run yet: it buys a call. The other way round a put. 09:55 to 13:00, once a day each side."],
                    ["trend_on", "Trend", "The 5-minute averages point up, the crowd leans to puts and calls are not dear: it buys a call. The other way round a put. 09:49 to 13:00, at most 3 a day."],
                    ["turn_on", "Turn", "A washed-out morning turns up, or everybody has paid for puts and the index makes a new high: it buys a call. The other way round a put. NIFTY only, 10:00 to 12:45, target 100%."],
                    ["trap_on", "Trap", "Puts only: a gap down is bought back, a level does not hold, or a high at R1 is sold. NIFTY only, 09:20 to 13:00, at most 2 a day, out after 90 minutes."],
                    ["morning_on", "Morning put", "Only on expiry day, between 09:19 and 09:34, after a calm day: it buys a put. Target 100%."]].map(([k, label, helper]) => (
                    <Field key={k} label={label} helper={helper}>
                      <Select value={emcConfig[k] === false ? "OFF" : "ON"} onChange={(e) => updateEMC(k, e.target.value === "ON")} style={{ maxWidth: 160 }}>
                        <option value="OFF">Off</option>
                        <option value="ON">On</option>
                      </Select>
                    </Field>
                  ))}
                  <Note>It buys weekly options, one at a time, a call or a put. Mode, lots and DTE × lots count from the next trade, the rest from the next trading day. The app watches the exits: keep it running.</Note>
                </>)}
              </Group>
              {emcConfig.edition === "F" && (
              <More key={id} {...more} title="Fixed rules">
                <Note>The idea: it buys against what the option crowd is paying for. Two readings of the option chain say what that is, each measured against the sessions before. The first: how much cheaper than usual calls are against puts. The second: how far the crowd leans to puts.</Note>
                <Note>Pause: the first reading is over 2, and the index stands under 60% of the range of its last 40 minutes: a call. The other way round a put. Sold when the reading is back under 0.6, or when the index closes 0.3 of its usual day range against the trade.</Note>
                <Note>Trend: it looks each time a 5-minute candle closes. The average (EMA) 7 is over the 20, the crowd leans to puts by 0.3 or more, and calls are not dear: a call. The cross must be at most 15 minutes old, with the index at most 0.3 of its usual day range over yesterday's close, or the index is not over that close at all. The other way round a put. Sold when the averages cross back, or when the index closes 0.3 of its usual day range against the trade.</Note>
                <Note>Turn: only the first time on each side. A morning that fell far closes over the high of its last 75 minutes, or 68% of the money of half an hour went into puts and the index closes over its 20-minute high: a call. The other way round a put.</Note>
                <Note>Trap: a gap down that is bought back over yesterday's close, a level that does not hold after a higher open, or a high at R1 that is sold: a put, unless calls are much cheaper than usual. Sold after 90 minutes, or when the index has gone 0.4 of its usual day range with the trade or 0.2 against it.</Note>
                <Note>Morning put: it looks at 09:19, 09:24, 09:29 and 09:34. Yesterday was a calm day, and calls are not much cheaper than usual.</Note>
                <Note>Every option has a stop 30% under the price paid. What is still open is sold at 15:01. Puts are bought only with at most two sessions left to the expiry. The last signal is the one of 13:00. Two losing trades, after charges, end the day.</Note>
                <Note>The option: the weekly contract, from 10 strikes in the money outward, the first that costs no more than 0.9% of the index and loses no more than ₹3,000 a lot at its stop. So more units in a lot mean a cheaper option. In the signal minute it must have traded 650 units on NIFTY, 200 on Sensex.</Note>
                <Note>On Sensex's expiry day it takes Pause, Trend and Morning put only. When NIFTY's own contract ends on the same day, it stays on NIFTY.</Note>
                <Note>Mode, lots and DTE × lots count from the next trade; an open one keeps the mode and size it has. The units of a lot and the switches count as they stand at 09:15, for the whole day. The stop of a real trade is an order at Zerodha too: it works while the app is closed. The other ways out need the app.</Note>
              </More>)}
              {/* ── EMBER_F_20270101 ── END */}
            </>);
      case "BB_V3": return (<>
              {/* ── BB3_PAPER_20261226 ── BEGIN ── Beacon: fixed rules; mode and lots. ── BB3_LIVE_20261229 ── (TD-409) with LIVE */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. Counts from the next trade.">
                  <ModeToggle value={bb3Config.trade_execution_mode} modes={["OFF", "PAPER", "LIVE"]} onChange={(v) => updateBB3("trade_execution_mode", v)} />
                </Field>
                {between}
                <Field label="Lots" helper="1 lot = 30 BankNifty units. Counts from the next trade.">
                  <Input type="number" min="1" value={bb3Config.lots}
                    onChange={(e) => updateBB3("lots", Number(e.target.value) || 1)}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Note>Fixed rules, see the BB3 Bible. The app watches the exits: keep it running.</Note>
              </Group>
              <More key={id} {...more} title="Fixed rules">
                <Note>Calls: a 2-minute BankNifty candle closes above its upper Bollinger band (20, 1.5) and above R1 with RSI 14 over 70, from 09:15 to 15:10. It sells when a candle closes under SuperTrend (7, 2). After two losing calls, no more calls that day.</Note>
                <Note>Puts: the mirror, under the lower band (20, 2) and S1 with RSI under 25, only on a day that opened at or under the last close, not after 12:30. It sells when a candle closes above SuperTrend (10, 2). Once a put has closed 20% over its buying price, it sells on a 10-minute SuperTrend (10, 3) instead.</Note>
                <Note>Signals from 10:00 to 11:15 are watched, not traded. One trade at a time. Stops: 15% under the buy for a call, 10% for a put, looked at every 2 seconds. Everything bought in the day is sold by 15:21, except the weekend call.</Note>
                <Note>The option: the current monthly BankNifty contract, from 10 strikes in the money outward, the first at ₹800 or less that traded 300 units in the signal minute.</Note>
                <Note>The weekend call: on the last session before a break of two days or more, when BankNifty is up 0.4 of its usual day range since the open and rose no more than 0.2 of it in the last hour, it buys a call of ₹500 or less at 15:21 and sells it at 09:20 of the next session.</Note>
                {/* ── INDEX_HISTORY_20261228 ── the app's own runner today: the deep exits of 26 Dec (Bible section 14) and the corrected index days (DEF-340) in */}
                <Note>Backtest on the app's own runner, October 2021 to December 2026 at 10 lots: ₹75.9 lakh after ₹2 slippage a leg and charges: about ₹14.5 lakh a year, the worst fall ₹1.74 lakh, 7 losing months of 61.</Note>
                <Note>A real buy is a limit order: 1% over the best offer, never more than 3% over the last trade. What is not filled after 20 seconds is cancelled. Start with one lot.</Note>
                <Note>Mode and lots count from the next trade; an open one keeps the mode and size it has. While the app is closed nothing watches the trade: no stop stands at the broker.</Note>
                <Note>More: BB3_Beacon_Bible_Ed3_20261226.pdf.</Note>
              </More>
              {/* ── BB3_PAPER_20261226 ── END */}
            </>);
      case "SNX_V1": return (<>
              {/* ── SNX_V1_20261228 ── BEGIN ── Sphinx: fixed rules (engine/snx_v1/sphinx_core.py); mode, lots and which of its four trades it takes. ── SNX_WEEKEND_20261229 ── */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. Counts from the next trade.">
                  <ModeToggle value={snxConfig.trade_execution_mode} modes={["OFF", "PAPER", "LIVE"]} onChange={(v) => updateSNX("trade_execution_mode", v)} />
                </Field>
                {between}
                <Field label="Lots" helper="1 lot = 25 Sensex units. Counts from the next trade.">
                  <Input type="number" min="1" value={snxConfig.lots}
                    onChange={(e) => updateSNX("lots", Number(e.target.value) || 1)}
                    style={{ maxWidth: 120 }} />
                </Field>
                {[["weekend_on", "Weekend trade", "Bought at 15:15 on the last session before a weekend or a holiday: a call when Sensex is above its hourly average, a put when it is below. Sold at 09:20 of the next session."],
                  ["evening_on", "Evening trade", "Bought at 15:15 when Sensex, NIFTY and BankNifty all moved the same way since the open. Held overnight, sold at 09:16 of the next session. Before a weekend or a holiday the weekend trade takes its place, unless that one is off."],
                  ["morning_on", "Morning breakout", "Bought when Sensex breaks out past yesterday's R1 or S1, until 12:00. Stop 12%, target 100%, sold by 15:01."],
                  ["break_on", "Range break", "Bought when Sensex leaves its range and the option market agrees, from 09:35 to 13:30. Stop 25%, sold by 15:11."]].map(([k, label, helper]) => (
                  <Field key={k} label={label} helper={helper}>
                    <Select value={snxConfig[k] === false ? "OFF" : "ON"} onChange={(e) => updateSNX(k, e.target.value === "ON")} style={{ maxWidth: 160 }}>
                      <option value="OFF">Off</option>
                      <option value="ON">On</option>
                    </Select>
                  </Field>
                ))}
                <Note>It buys Sensex weekly options, one at a time, a call or a put. A trade that is switched off takes nothing new; an open one runs to its end. The app watches the exits: keep it running.</Note>
              </Group>
              <More key={id} {...more} title="Fixed rules">
                <Note>Weekend trade: it looks at 15:14 on the last session before a weekend or a holiday. The last finished 60-minute Sensex candle, counted from 09:15, is held against the average (EMA) of the last 50 hourly closes: above it a call, below it a put. It is left out when the evening rule asks for the other side that day, and when the next session has another weekly contract. No stop and no target over the break.</Note>
                <Note>Evening trade: it looks at 15:14, on ordinary nights only while the weekend trade is on. All three indexes must have moved the same way since the open, by 0.25 of their usual day range or more on average, and the options must not be priced for more of it than usual. No stop overnight. It is left out when the next session has another weekly contract.</Note>
                <Note>Morning breakout: a 3, 4, 5 or 6-minute Sensex candle closes outside its Bollinger band (20, 2) and past R1 or S1, with RSI 14 over 70 or under 30, for the first time in 30 minutes. The level must lie within 0.45 of the usual day range from yesterday's close.</Note>
                <Note>Range break: Sensex leaves the range of its first 20 minutes or of its last 40. The option chains of Sensex, NIFTY and BankNifty together give a reading; a call needs +1.25 or more, a put −1.25 or less.</Note>
                <Note>Yesterday rule, for the morning breakout and the range break: when Sensex closed yesterday more than 1.2 of its usual day range above the close before it, no puts today; when it closed that much below, no calls today.</Note>
                <Note>One position at a time. When the weekend or the evening trade comes, an option still held is sold first. The morning breakout and the range break each stop for the day after two losing trades of their own.</Note>
                <Note>The option: the weekly Sensex contract, from 10 strikes in the money outward, the first that traded 200 units in the signal minute and costs no more than 0.6% of Sensex in the weekend trade, 0.5% in the evening trade, 0.875% during the day.</Note>
                <Note>Mode, lots and switches count from the next trade; an open one keeps the mode and size it has. While the app is closed nothing watches the trade: no stop stands at the broker.</Note>
                <Note>Results of the study, year by year, and what to plan with: SNX_V1_Sphinx_Bible_Ed1.2_20270101.pdf.</Note>
              </More>
              {/* ── SNX_V1_20261228 ── END */}
            </>);
      case "VET_V1": return (<>
              {/* ── VET_V1 BEGIN ── One runtime; ONE sealed config (Bible Edition 2,
                  VET_SELL_SEAL_20261016): Sell Positional + Wing, trend 36, ATM −1. Frozen and NOT rendered (LD2):
                  signal_tf 5m, range 0.618, EMA 10/20, warmup 10 sessions,
                  wing_mode real_fallback (live wings are REAL contracts or
                  the entry is skipped — never synthetic). */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: PAPER = simulated at candle closes · LIVE = real orders. In SELL mode the wing is BOUGHT FIRST, then the short — a failed short sells the wing back; the account is never briefly naked. */}
                  <ModeToggle value={vetConfig.trade_execution_mode}
                    onChange={(v) => updateVET(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Field label="Lots" helper="1 lot = 65 units. Counts from the next trading day. Plan for a drop of about ₹6 lakh at 10 lots.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: NIFTY lot 65. The Edition 3.1 study is at 10 lots — plan for ≈ ₹6L drawdown and a ≈ −₹2L worst month at 10 lots (abandonment ≈ ₹7.5L; the backtest's worst was ₹4.46L / −₹1.9L) and scale to the drawdown you can hold, not the net you'd like. */}
                  <Input type="number" min="1" value={vetConfig.quantity.lots}
                    onChange={(e) => updateVET(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── VET_DTE_LIVE_20261005 ── */}
                <Field label="DTE × lots" helper="Trading days to expiry : times the lots, like 0:0, 4:1.5. 0 = no new trade that day. Days not listed trade the lots above. Counts from the next trading day.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: VET trades the front weekly only and never rolls live, so this is the same DTE the Backtest knob buckets by (backtest DTE 5 = rolls, which live never takes). Skip day = no NEW entries; an open or carried position is still managed to its exit and a FLIP becomes exit-only. Carried positions always close at the size they opened. */}
                  <DteMultInput value={vetConfig.dte_lot_mult} onCommit={(o) => updateVET(["dte_lot_mult"], o)} style={{ maxWidth: 220 }} />
                </Field>
                {/* ── MARGIN_CHECK_20261224 ── (TD-341) */}
                <Field label="Margin Guard" helper="LIVE only. No new trade when there is not enough margin; it asks again every 5 minutes. No answer from the broker: it trades.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: LIVE only, off by default. Basket-margin check before entry; it adds up to about a second to the entry. Confirmed shortfall (available < required + 5%) blocks the entry, and it is asked again at the next 5-minute bar; API errors fail OPEN (advisory). */}
                  <Checkbox checked={!!vetConfig.margin_guard}
                    onChange={(e) => updateVET(["margin_guard"], e.target.checked)} />
                </Field>
                <Note>The tested setup and its results: see the strategy's PDF.</Note>
              </Group>
              <More key={id} {...more}>
              <Group title="Entry and exit">
                <Note>Changes in this group count from the next trading day.</Note>
                <Field label="Leg Action" helper="Buys options, or sells them. The tested setup sells. A sold option without a wing has no limit on its loss.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: BUY: up-trend buys CE, down-trend buys PE — loss bounded at premium. SELL: up-trend SHORTS the PE, down-trend SHORTS the CE — theta becomes income, the tail becomes unbounded unless winged, and capital is SPAN margin. */}
                  <Select value={vetConfig.leg_action}
                    onChange={(e) => updateVET(["leg_action"], e.target.value)}
                    style={{ maxWidth: 260 }}>
                    <option value="BUY">Buy options</option>
                    <option value="SELL">Sell options</option>
                  </Select>
                </Field>
                <Field label="Trade Style" helper="Intraday closes every day at the exit time. Positional keeps a trade overnight, until its expiry day.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: INTRADAY squares off daily at Exit Time. POSITIONAL carries overnight — the sealed sell config's mode; ~30% of its positions hold overnight and gap nights are real MTM calls. A contract is closed on its own expiry day in BOTH styles. */}
                  <Select value={vetConfig.eod_square ? "INTRADAY" : "POSITIONAL"}
                    onChange={(e) => updateVET(["eod_square"], e.target.value === "INTRADAY")}
                    style={{ maxWidth: 260 }}>
                    <option value="INTRADAY">Intraday: closes every day</option>
                    <option value="POSITIONAL">Positional: keeps overnight</option>
                  </Select>
                </Field>
                <Field label="Hedge wing, max ₹" helper="Most to pay for the protective option; only when it sells. None that cheap: no trade. 0 = no protection.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Protective long option of the same type & expiry, dearest REAL contract at or under this. No real wing under the cap → the entry is SKIPPED, never taken bare. Default ₹4 (Bible Edition 3, 10 Dec; was ₹5). Backtests priced some wings synthetically; live never does — expect fewer sell entries than the study at tight caps. */}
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
                    <div style={{ fontSize: 13, lineHeight: 1.45, color: colors.warning, marginTop: 6 }}>
                      The saved settings have the wing off: options are sold without protection, although ₹{vetConfig.hedge_max_premium} is shown. Press Save to switch the wing on.
                    </div>
                  )}
                  {String(vetConfig.leg_action || "").toUpperCase() === "SELL" && !(Number(vetConfig.hedge_max_premium) > 0) && (
                    <div style={{ fontSize: 13, lineHeight: 1.45, color: colors.warning, marginTop: 6 }}>
                      0 = no wing: options are sold without protection. The loss has no limit, and it needs the full margin.
                    </div>
                  )}
                </Field>
                <Field label="Entry Cutoff" helper="No new trades from this time; a turn of the signal then only closes. Tested with 14:30.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Default 14:30 (Bible Edition 3.1, 13 Dec 2026; was 15:00). New entries only: a FLIP after the cutoff degrades to exit-only (backtest parity) — the book ends the day flat or holding, never freshly entered. Study 2020 – Dec 2026 at 10 lots, with the cap of 2 below: 14:30 gives ₹113.5L / max DD ₹4.46L against ₹111.3L / ₹4.46L at 15:00; 13:00 or earlier costs net. */}
                  <Input value={vetConfig.entry_cutoff}
                    onChange={(e) => updateVET(["entry_cutoff"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Exit Time" helper="Closing time when intraday, and on expiry day.">
                  <Input value={vetConfig.exit_time}
                    onChange={(e) => updateVET(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Max Trades/Day" helper="Most entries a day; a turn of the signal counts as one. At the limit the next turn only closes. 0 = no limit. Tested with 2.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Default 2 (Bible Edition 3.1, 13 Dec 2026; was 0 = unlimited): the opening entry plus one flip; a second flip in the day exits and stays flat until the next session. Counts every entry (open-state resume, signal, flip); one position is open at a time regardless. Study 2020 – Dec 2026 at 10 lots: cap 2 ₹111.3L / max DD ₹4.46L vs no cap ₹129.2L / ₹7.19L — days with 3+ entries lost money over the whole history. Needs the flip guard ON (guard off with the cap: ₹85L / ₹6.3L). Caps of 3 or 4 do nothing for drawdown. */}
                  <Input type="number" min="0" value={vetConfig.max_trades_per_day}
                    onChange={(e) => updateVET(["max_trades_per_day"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
              </Group>
              <Group title="Signal">
                <Field label="Trend Length" helper="5-minute candles used to find the trend. Tested with 36; 32 to 38 did about the same. Counts from the next trading day.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Bars in the regime SMA/ATR. Sealed: 36. For the sell config, 32–38 is one plateau (drawdown ₹7–8L at 10 lots); 40 steps up to ≈ ₹10L. Values outside 32–38 leave the studied config. */}
                  <Input type="number" min="10" value={vetConfig.trend_len}
                    onChange={(e) => updateVET(["trend_len"], Math.max(10, Number(e.target.value)))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── VET_FLIP_GUARD_20261207 ── opening flip guard (TD-163) */}
                <Field label="Opening flip guard" helper="Keeps the open trade when the signal turns between these times. After that it follows the signal again. Tested with 09:25 to 11:00.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: On by default, 09:25 to 11:00 (Bible Edition 3). A flip signal on a 5-minute bar that STARTS inside the window is ignored and the position held before it carries on; from the window's end VET follows the signal again (it may flip right then). Exits to flat are never held. Study 7–8 Dec 2026 (2020–Aug 2026, 10 lots): net ₹121.6L vs ₹92.5L with the guard off, max DD ₹4.7L vs ₹6.8L — but the window was found on that same history, so expect less live. Changing it mid-session applies from the next 5-minute bar: today's bars are re-read with the new window, as a restart would. */}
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
                    <span style={{ fontSize: 13, color: colors.text.secondary }}>to</span>
                    <Input value={vetConfig.flip_guard_end ?? "11:00"} disabled={!vetConfig.flip_guard_enabled}
                      onChange={(e) => updateVET(["flip_guard_end"], e.target.value)}
                      style={{ maxWidth: 80 }} />
                  </div>
                  {vetFlipGuardError(vetConfig) && (
                    <div style={{ fontSize: 13, lineHeight: 1.45, color: colors.warning, marginTop: 6 }}>
                      {vetFlipGuardError(vetConfig)}. Not saved.
                    </div>
                  )}
                </Field>
                <Field label="ATM Offset (strikes)" helper="Strikes from the current price. Minus = in the money, plus = out of the money. Tested with −1.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Negative = in-the-money. Sealed: −1 (one strike ITM). −2 earns ≈ ₹12L more over six years at 10 lots but with a worse worst month and larger drawdowns. Positive = out-of-the-money. */}
                  <Input type="number" value={vetConfig.atm_offset}
                    onChange={(e) => updateVET(["atm_offset"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── VET_STRIKE_DTE_20261210 ── ATM offset by calendar days to expiry (TD-179) */}
                <Field label="ATM offset by days to expiry" helper="Another strike by calendar days to expiry, like 0:0, 4+:-3. Days not listed use the offset above. Empty = off." error={vetOffsetDteError(vetConfig) ? `${vetOffsetDteError(vetConfig)}. Not saved.` : ""}>
                  {/* ── UI_ONE_LOOK_20261225 ── was: Default 0:0, 4+:−3 (Bible Edition 3, 10 Dec). Blank or Off = the ATM Offset above every day. DAYS:OFFSET, days = CALENDAR days from today to the expiry of the contract entered (Friday before a Tuesday expiry = 4). Keys N, A-B or N+; days not listed use the ATM Offset above. Suggested (10 Dec study, with ATM Offset −1): 0:0, 4+:−3 → ATM on expiry day, −1 at 1–3 days, −3 at 4+ days; with the ₹4 wing ₹134.3L / ₹4.23L drawdown at 10 lots vs ₹122.8L / ₹4.52L without it, about ₹1.5–2.5k more margin per lot on 4+ day entries. Applies to the next entry, also mid-session; an open position keeps its strike. */}
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <OffsetByDteInput value={vetConfig.atm_offset_by_dte}
                      onCommit={(v) => updateVET(["atm_offset_by_dte"], v)} style={{ maxWidth: 200 }} />
                    <Button big={isMobile} onClick={() => updateVET(["atm_offset_by_dte"], { ...VET_OFFSET_DTE_SUGGESTED })}>Use the tested values</Button>
                    <Button big={isMobile} onClick={() => updateVET(["atm_offset_by_dte"], {})}>Off</Button>
                  </div>
                </Field>
                {/* ── VET_MIN_PREMIUM_20261222 ── (TD-324) */}
                <Field label="Minimum Premium ₹" helper="No trade while the option costs less than this; it looks again every 5 minutes. 0 = off. Tested with 30.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Default ₹30 (22 Dec 2026; was off). The chosen strike is not traded while its price is under this: there is little left to earn and the loss stays large. Velvet looks again at every 5-minute bar until the Entry Cutoff, and trades if the price is high enough by then. A flip still closes the open position. Study 2020 – 21 Dec 2026 at 10 lots with ₹0.25 slippage: ₹107.9L / max DD ₹4.05L against ₹106.2L / ₹4.07L without it; ₹50 earned the same with a larger drawdown (₹4.59L). Applies to the next entry, also mid-session. */}
                  <Input type="number" min="0" value={vetConfig.premium_min ?? 30}
                    onChange={(e) => updateVET(["premium_min"], Math.max(0, Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── VET_SLTP_LIVE_20261015 ── SL/TP now applied live (backtest parity) */}
                <Field label="Stop, % of the entry price" helper="Looked at on each 5-minute close. After it no new trade until the trend changes. 0 = off, as tested.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: The sealed config runs 0 — the exit IS the signal. SL 40 / 60 / 100% was tested under SELL (Bible Edition 2) and none improved the result. Non-zero here leaves the sealed config. Live: checked at each 5-minute close on the option's last 1-minute close (as the backtest), stamped on the position at entry; after an SL/TP exit, no re-entry until the trend changes. */}
                  <Input type="number" min="0" value={vetConfig.sl_pct}
                    onChange={(e) => updateVET(["sl_pct"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Target, % of the entry price" helper="Looked at on each 5-minute close. After it no new trade until the trend changes. 0 = off, as tested.">
                  <Input type="number" min="0" value={vetConfig.tp_pct}
                    onChange={(e) => updateVET(["tp_pct"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              {/* ── VET_SELL_SEAL_20261016 ── one sealed config · ── VET_ED31_20261213 ── Edition 3.1 text · ── MOCK_DAYS_20261227 ── figures without the two test Saturdays (DEF-329), data to 24 Dec 2026 · ── INDEX_HISTORY_20261228 ── and on the corrected index history (DEF-339) */}
              <Group title="The tested setup">
                <Note><b>Edition 3.1, the default.</b> Sells and keeps overnight, with a wing of ₹4 or less. Trend length 36. ATM offset −1, by days to expiry 0:0 and 4+:−3.
                  Opening flip guard 09:25 to 11:00. Two entries a day at most, no new trade from 14:30. No stop, no target, no daily stop.</Note>
                <Note>Backtest from 1 January 2020 to 24 December 2026 at 10 lots: profit ₹96.1 lakh, deepest drop ₹5.85 lakh, reached in December 2026. Plan for more than that.</Note>
                <Note>Since 22 December 2026 also a minimum premium of ₹30, to hold the risk down: the study's result is about the same with and without it.</Note>
                <Note>The same years with Edition 3 (no limit on entries, new trades until 15:00): ₹112.4 lakh, deepest drop ₹8.67 lakh. Edition 2: ₹79.3 lakh, ₹7.55 lakh.</Note>
                <Note>About half the wings of the study had a worked-out price. In LIVE it buys only real ones, so with ₹4 it trades less often than the backtest.</Note>
                <Note>No longer used: NIFTY Buy A, NIFTY Buy B, DIXON Monthly Buy. More: VET_V1_Strategy_Bible_Ed3 PDF; the Edition 3.1 table is in the QA Register (TD-207, 13 December 2026).</Note>
              </Group>
              </More>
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
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  <ModeToggle value={tma2Config.trade_execution_mode}
                    onChange={(v) => updateTMA2(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Note>Takes the dearest option at or below each price. The sold option lies against the trend; the hedge is a cheaper one of the same type. Both legs need lots. Stop and target sit on the sold option, and the hedge closes with it. 0 = off.</Note>
                <div data-grid="legs" style={{ display: "grid", gridTemplateColumns: "72px minmax(64px, 1fr) minmax(64px, 1fr) minmax(126px, 1fr) minmax(126px, 1fr)", gap: 6, alignItems: "center", fontSize: 13, color: colors.text.secondary, overflowX: "auto", paddingBottom: 2 /* ── PHONE_FIT_20261215 ── */, maxWidth: 820 }}>
                  <span>Leg</span>
                  <span>Lots</span>
                  <span>Prem ≤ ₹</span>
                  <span>Stop</span>
                  <span>Target</span>

                  <span style={{ fontWeight: 600, color: colors.text.primary }}>Sell</span>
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

                  <span style={{ fontWeight: 600, color: colors.text.primary }}>Hedge</span>
                  <Input type="number" min="1" value={tma2Config.s1.hedge.lots}
                    onChange={(e) => updateTMA2(["s1", "hedge", "lots"], Math.max(1, Number(e.target.value)))} />
                  <Input type="number" min="0" step="0.5" value={tma2Config.s1.hedge.premium_max}
                    onChange={(e) => updateTMA2(["s1", "hedge", "premium_max"], Math.max(0, Number(e.target.value)))} />
                  <span>as the sold one</span>
                  <span>as the sold one</span>
                </div>
                <Note>%: of the entry price. pts: points from it. ₹: a fixed price; one on the wrong side of the entry price is ignored.</Note>
                <Field label="Margin Guard" helper="LIVE only. No new trade when free margin is below 1.25 times what it needs. No answer from the broker: it trades.">
                  <Checkbox checked={!!tma2Config.margin_guard}
                    onChange={(e) => updateTMA2(["margin_guard"], e.target.checked)} />
                </Field>
              </Group>
              <More key={id} {...more}>
              <Group title="Entry and exit">
                <Field label="Trade Mode" helper="Intraday closes every day at the exit time. Positional keeps a trade overnight, until its expiry day.">
                  <Select value={tma2Config.trade_mode}
                    onChange={(e) => updateTMA2(["trade_mode"], e.target.value)}
                    style={{ maxWidth: 260 }}>
                    <option value="INTRADAY">Intraday: closes every day</option>
                    <option value="POSITIONAL">Positional: keeps to expiry day</option>
                  </Select>
                </Field>
                <Field label="Entry Window" helper="New trades start only between these times. An open trade is watched all day. Counts from the next trading day.">
                  <TimeRange
                    startValue={tma2Config.session_start}
                    endValue={tma2Config.session_end}
                    onStartChange={(e) => updateTMA2(["session_start"], e.target.value)}
                    onEndChange={(e) => updateTMA2(["session_end"], e.target.value)} />
                </Field>
                <Field label="Exit Time" helper="Trades close at this time: every day, or on expiry day when positional.">
                  <Input value={tma2Config.exit_time}
                    onChange={(e) => updateTMA2(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Max Trades/Day" helper="Most trades a day. 0 = no limit. Only one is open at a time.">
                  <Input type="number" min="0" value={tma2Config.s1.max_trades_per_day}
                    onChange={(e) => updateTMA2(["s1", "max_trades_per_day"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                {/* WINDOW_GUARD — the loop ABORTS at boot (no trading, log-only)
                    unless start < end ≤ exit. Surface it here rather than let
                    a saved config silently kill tomorrow's session. */}
                {tmaWindowError(tma2Config) && <div style={{ marginTop: 10 }}><Notice compact title="These times do not fit." text={tmaWindowError(tma2Config)} /></div>}
              </Group>

              <Group title="Entry filter">
                <Field label="Max Extension %" helper="Skips late signals, when the averages are this far apart in % of NIFTY. 0 = off. Tested with 0.8. Counts from the next trading day.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Skips a signal when the fast and slow averages have already spread this far apart (as % of spot) — the move is late and prone to snapping back. 0 disables it. Backtested best around 0.5-1.5; 0.8 is the shipped value. */}
                  <Input type="number" min="0" step="0.05" value={tma2Config.max_extension_pct}
                    onChange={(e) => updateTMA2(["max_extension_pct"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
              </Group>

              {/* ── TMA2_TREND_RULES_20261211 ── optional trend rules (TD-188) */}
              <Group title="Trend rules">
                <Field label="Trend rules" helper="Three extra rules; 0 turns one off. Weak open %: no trade on a rising signal while NIFTY is this far below its 09:15 open. Hold %: the exit by signal waits while the sold option is this far in profit. Expiry +: on expiry day it sells this many strikes further out." error={tma2TrendRulesError(tma2Config) ? `${tma2TrendRulesError(tma2Config)}. Not saved.` : ""}>
                  {/* ── UI_ONE_LOOK_20261225 ── was: On in a new setup since v12.0.62 (with TP ₹5, entry end 15:10, hedge ≤ ₹3); a setup saved before keeps its own values. W — skip a bullish signal (sell PE) while NIFTY is more than Weak open % below its 09:15 open. XH — ignore the crossover exit while the sold leg is at least Hold % in profit (stop, target and EOD unchanged). E — on expiry day, sell this many strikes further out than the Prem ≤ ₹ pick. 0 turns a rule off. The study's full setup is Use Suggested plus, on this page, SELL TP ₹5 (unit ₹), Entry Window end 15:10 and HEDGE Prem ≤ ₹3 (about 15% more margin): backtest 2020–26 ₹74.6L / DD ₹2.90L vs ₹59.4L / ₹3.00L. Applies mid-session. */}
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <Select value={tma2Config.trend_rules?.enabled ? "ON" : "OFF"}
                      onChange={(e) => updateTMA2(["trend_rules", "enabled"], e.target.value === "ON")}
                      style={{ maxWidth: 90 }}>
                      <option value="OFF">Off</option>
                      <option value="ON">On</option>
                    </Select>
                    <span style={{ fontSize: 13, color: colors.text.secondary }}>Weak open %</span>
                    <Input type="number" min="0" step="0.05" value={tma2Config.trend_rules?.weak_open_pct ?? 0.15}
                      disabled={!tma2Config.trend_rules?.enabled}
                      onChange={(e) => updateTMA2(["trend_rules", "weak_open_pct"], Math.max(0, Number(e.target.value)))}
                      style={{ maxWidth: 70 }} />
                    <span style={{ fontSize: 13, color: colors.text.secondary }}>Hold %</span>
                    <Input type="number" min="0" step="1" value={tma2Config.trend_rules?.xover_hold_pct ?? 20}
                      disabled={!tma2Config.trend_rules?.enabled}
                      onChange={(e) => updateTMA2(["trend_rules", "xover_hold_pct"], Math.max(0, Number(e.target.value)))}
                      style={{ maxWidth: 64 }} />
                    <span style={{ fontSize: 13, color: colors.text.secondary }}>Expiry +</span>
                    <Input type="number" min="0" max="3" step="1" value={tma2Config.trend_rules?.expiry_strike_step ?? 1}
                      disabled={!tma2Config.trend_rules?.enabled}
                      onChange={(e) => updateTMA2(["trend_rules", "expiry_strike_step"], Math.max(0, Math.round(Number(e.target.value))))}
                      style={{ maxWidth: 56 }} />
                    <Button big={isMobile} onClick={() => updateTMA2(["trend_rules"], { ...TMA2_TREND_RULES_SUGGESTED })}>Use the tested values</Button>
                    <Button big={isMobile} onClick={() => updateTMA2(["trend_rules", "enabled"], false)}>Off</Button>
                  </div>
                </Field>
              </Group>

              {/* ── TMA2_WEEKEND_KICKER_20261214 ── weekend kicker (TD-216) */}
              <Group title="Weekend kicker">
                <Field label="Weekend kicker" helper="Fridays at 15:15, only when that day's trade is open and not losing: buys an option of the other type. It pays this price at most: same quantity, no stop. Sold at 09:20 on the next trading day. Positional only, and not on expiry day." error={tma2KickerError(tma2Config) ? `${tma2KickerError(tma2Config)}. Not saved.` : ""}>
                  {/* ── UI_ONE_LOOK_20261225 ── was: On a Friday, when a spread sold that day is still open at 15:15 and not at a loss, the other side's option (a CE when a PE is sold, a PE when a CE is sold) priced at or under Prem ≤ ₹ is bought at the 15:16 candle — same expiry, same quantity as the sold leg — and sold at the 09:20 candle of the next trading day, whatever the spread does meanwhile. No stop. The spread's margin is unchanged; the buy needs funds for the premium (up to about ₹7,800 a lot at ₹120). Positional mode only. On in a new setup since v12.0.70; a setup saved with the trend rules off keeps it off. Backtest 2020–26 at 10 lots: +₹17.7L on top of the spread (77 buys, 67 % winners); the two Fridays in the unseen Sep–Dec 2026 data both lost. Applies from the next Friday 15:15. */}
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <Select value={tma2Config.weekend_kicker?.enabled ? "ON" : "OFF"}
                      onChange={(e) => updateTMA2(["weekend_kicker", "enabled"], e.target.value === "ON")}
                      style={{ maxWidth: 90 }}>
                      <option value="OFF">Off</option>
                      <option value="ON">On</option>
                    </Select>
                    <span style={{ fontSize: 13, color: colors.text.secondary }}>Prem ≤ ₹</span>
                    <Input type="number" min="1" step="5" value={tma2Config.weekend_kicker?.premium_max ?? 120}
                      disabled={!tma2Config.weekend_kicker?.enabled}
                      onChange={(e) => updateTMA2(["weekend_kicker", "premium_max"], Math.max(0, Number(e.target.value)))}
                      style={{ maxWidth: 80 }} />
                    {tma2Config.weekend_kicker?.enabled && tma2Config.trade_mode !== "POSITIONAL" && (
                      <span style={{ fontSize: 13, color: colors.text.secondary }}>Off now: only when positional.</span>
                    )}
                  </div>
                </Field>
              </Group>

              {/* ── TMA2_EXPIRY_GAP_20261227 ── expiry-day gap rule (TD-388). Why and the study's figures: Timberwolf Bible, section 16. */}
              <Group title="Expiry-day gap">
                <Field label="Expiry-day gap" helper="On expiry day only: no new trade when NIFTY opens more than this % away from the last close, up or down. A trade already open is kept." error={tma2GapError(tma2Config) ? `${tma2GapError(tma2Config)}. Not saved.` : ""}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <Select value={tma2Config.expiry_gap?.enabled ? "ON" : "OFF"}
                      onChange={(e) => updateTMA2(["expiry_gap", "enabled"], e.target.value === "ON")}
                      style={{ maxWidth: 90 }}>
                      <option value="OFF">Off</option>
                      <option value="ON">On</option>
                    </Select>
                    <span style={{ fontSize: 13, color: colors.text.secondary }}>Gap %</span>
                    <Input type="number" min="0" max="3" step="0.05" value={tma2Config.expiry_gap?.gap_pct ?? 0.25}
                      disabled={!tma2Config.expiry_gap?.enabled}
                      onChange={(e) => updateTMA2(["expiry_gap", "gap_pct"], Math.max(0, Number(e.target.value)))}
                      style={{ maxWidth: 70 }} />
                  </div>
                </Field>
              </Group>

              <Group title="Sizes and orders">
                <Field label="Lot Size" helper="Units in one lot, set by NSE. Change it only when NSE does.">
                  <Input type="number" min="1" value={tma2Config.quantity.lot_size}
                    onChange={(e) => updateTMA2(["quantity", "lot_size"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Hedge Fallback" helper="No hedge at or below its price: takes the cheapest one there is. Off: skips the trade.">
                  <Checkbox checked={tma2Config.wing_mode === "real_fallback"}
                    onChange={(e) => updateTMA2(["wing_mode"], e.target.checked ? "real_fallback" : "skip")} />
                </Field>
                {tma2Config.trade_mode === "POSITIONAL" ? (
                  <Field label="At end of day, daily" helper="At the exit time: keep every trade, or close a losing one. On expiry day everything closes.">
                    <Select value={tma2Config.cut_neg_mtm_eod ? "ON" : "OFF"}
                      onChange={(e) => updateTMA2(["cut_neg_mtm_eod"], e.target.value === "ON")}
                      style={{ maxWidth: 260 }}>
                      <option value="OFF">Carry all overnight</option>
                      <option value="ON">Keep winners, close a loser</option>
                    </Select>
                  </Field>
                ) : (
                  <Field label="At end of day, daily" helper="Intraday closes everything at the exit time, so there is nothing to choose.">
                    <span style={{ fontSize: 13, color: colors.text.secondary }}>Closes everything</span>
                  </Field>
                )}
              </Group>
              </More>
              {/* ── TMA_V2 END ── */}
      </>);

      // ── PST_REMOVAL_20260909 ── PST_SELL / PST_HEDGE panels removed.
      case "SCALP_V3": return (<>
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  <ModeToggle value={scalpV3Config.trade_execution_mode} onChange={(v) => updateScalpV3(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Field label="Number of Lots" helper={`1 lot = ${scalpV3Config.quantity.lot_size} units. Counts from the next trade.`}>
                  <Input type="number" min="1" value={scalpV3Config.quantity.lots}
                    onChange={(e) => updateScalpV3(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>
              <More key={id} {...more}>
              <Group title="What it trades">
                <Field label="Trade Side" helper="Which signals count: from calls, puts or both. The opposite option is bought.">
                  <SideToggle value={scalpV3Config.trade_side_mode} onChange={(v) => updateScalpV3(["trade_side_mode"], v)} />
                </Field>
              </Group>

              <Group title="Risk">
                <Field label="Risk Min SL" helper="No trade when the signal's risk is less than this many points.">
                  <Input type="number" min="0" value={scalpV3Config.min_sl_points}
                    onChange={(e) => updateScalpV3(["min_sl_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Risk Max SL" helper="No trade when the signal's risk is more than this many points. 0 = off.">
                  <Input type="number" min="0" value={scalpV3Config.risk_max_sl_points}
                    onChange={(e) => updateScalpV3(["risk_max_sl_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Max SL Cap" helper="The signal's stop is never further away than this many points. 0 = off.">
                  <Input type="number" min="0" value={scalpV3Config.max_sl_points}
                    onChange={(e) => updateScalpV3(["max_sl_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Hedge SL Points" helper="Stop of the bought option, this many points below its buying price.">
                  <Input type="number" min="1" value={scalpV3Config.hedge_sl_points ?? 20}
                    onChange={(e) => updateScalpV3(["hedge_sl_points"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Risk / Reward" helper="Stop distance of the signal, as a multiple of its risk.">
                  <Input type="number" step="0.1" min="0" value={scalpV3Config.risk_reward_ratio}
                    onChange={(e) => updateScalpV3(["risk_reward_ratio"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>

              <Group title="Option price">
                <Field label="Minimum Premium" helper="Skips options cheaper than this.">
                  <Input type="number" min="0" value={scalpV3Config.option_premium.min}
                    onChange={(e) => updateScalpV3(["option_premium", "min"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Maximum Premium" helper="Skips options dearer than this.">
                  <Input type="number" min="0" value={scalpV3Config.option_premium.max}
                    onChange={(e) => updateScalpV3(["option_premium", "max"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>

              <Group title="Daily limits">
                <Note>This strategy does not check daily limits yet: these two values have no effect.</Note>
                <Field label="Max Loss (₹)" helper="Not checked by this strategy yet.">
                  <Input type="number" min="0" value={scalpV3Config.max_loss}
                    onChange={(e) => updateScalpV3(["max_loss"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 140 }} />
                </Field>
                <Field label="Max Profit (₹)" helper="Not checked by this strategy yet.">
                  <Input type="number" min="0" value={scalpV3Config.max_profit}
                    onChange={(e) => updateScalpV3(["max_profit"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 140 }} />
                </Field>
              </Group>

              <Group title="Trading times">
                <Field label="Primary Session" helper="New trades start only between these times.">
                  <TimeRange
                    startValue={scalpV3Config.session.primary.start}
                    endValue={scalpV3Config.session.primary.end}
                    onStartChange={(e) => updateScalpV3(["session", "primary", "start"], e.target.value)}
                    onEndChange={(e)   => updateScalpV3(["session", "primary", "end"],   e.target.value)} />
                </Field>
                <Field label="Secondary Session" helper="Not used yet: trades start only in the primary session.">
                  <Checkbox
                    checked={scalpV3Config.session.secondary.enabled}
                    onChange={(e) => updateScalpV3(["session", "secondary", "enabled"], e.target.checked)} />
                </Field>
                <Field label="Secondary Times" helper="Not used yet." indent>
                  <TimeRange
                    startValue={scalpV3Config.session.secondary.start}
                    endValue={scalpV3Config.session.secondary.end}
                    disabled={!scalpV3Config.session.secondary.enabled}
                    onStartChange={(e) => updateScalpV3(["session", "secondary", "start"], e.target.value)}
                    onEndChange={(e)   => updateScalpV3(["session", "secondary", "end"],   e.target.value)} />
                </Field>
              </Group>
              </More>
            </>);

      case "TSG_V1": return (<>
              {/* ── TSG_V1 BEGIN ── backtest-validated defaults; every rule
                  evaluated at 1m closes for backtest parity (LD2). */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  <ModeToggle value={tsgConfig.trade_execution_mode}
                    onChange={(v) => updateTSG(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Field label="Lots" helper="For each of the four options. 1 lot = 65 units. Counts from the next trade.">
                  <Input type="number" value={tsgConfig.lots}
                    onChange={(e) => updateTSG(["lots"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Expiry-Day Lots" helper="Other lots on expiry day; the day's stop and target follow them. 0 = the same as Lots.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: OPTIONAL (LD5): on the contract's OWN expiry day, use this lot count instead (0/blank = same as Lots). The MTM SL follows automatically (₹ per lot × these lots — e.g. 15 × ₹3,500 → ₹52,500); the MTM target scales by the lots ratio (LD5a). Backtest evidence: expiry days carry ~3.3× per-day expectancy at near-equal SL rate. Mind the margin. */}
                  <Input type="number" value={tsgConfig.expiry_lots}
                    onChange={(e) => updateTSG(["expiry_lots"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── MARGIN_CHECK_20261224 ── (TD-341) */}
                <Field label="Margin Guard" helper="LIVE only. Not enough margin: it tries again for a short while, then no trade today. No answer from the broker: it trades.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: LIVE only, off by default. Basket-margin check before entry; it adds up to about a second to the entry. Confirmed shortfall (available < required + 5%) blocks the entry: it is tried again while the entry window lasts, then the day is skipped; API errors fail OPEN (advisory). */}
                  <Checkbox checked={!!tsgConfig.margin_guard}
                    onChange={(e) => updateTSG(["margin_guard"], e.target.checked)} />
                </Field>
              </Group>
              <More key={id} {...more}>
              <Group title="Entry and exit">
                <Field label="Entry Time" helper="All four options are traded at this time, once a day.">
                  <Input value={tsgConfig.entry_time}
                    onChange={(e) => updateTSG(["entry_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Exit Time" helper="Everything still open closes at this time.">
                  <Input value={tsgConfig.exit_time}
                    onChange={(e) => updateTSG(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              <Group title="Stops and targets">
                {/* ── TSG_SL_PER_LOT_20261015 ── entered once per lot; the basket stop follows the lots */}
                <Field label="Day's stop ₹ per lot" helper="Closes everything when the day has lost this for each lot, at a 1-minute close. 0 = off. Tested with 3,500.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Set once — the basket stop is computed from the lots the day actually trades: exit ALL legs the first 1m close where combined day MTM (realized + unrealized) ≤ −(this × the day's lots). Lots on a normal day, Expiry-Day Lots on expiry day. Validated: ₹3,500/lot (= ₹35,000 @ 10 lots). 0 = off. IV knobs don't scale (vol pts are lot-independent). */}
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
                        <span style={{ fontSize: 13, color: colors.text.secondary, fontVariantNumeric: "tabular-nums" }}>
                          {pl > 0
                            ? <>= <b style={{ color: colors.text.secondary }}>{inr(pl * n)}</b> at {n} lot{n === 1 ? "" : "s"}{ex > 0 && ex !== n ? <> · <b style={{ color: colors.text.secondary }}>{inr(pl * ex)}</b> on expiry day ({ex} lots)</> : null}</>
                            : "Off"}
                        </span>
                      </div>
                    );
                  })()}
                </Field>
                {/* ── TSG_HARD_STOP_20260911 ── */}
                <Field label="Hard stop × day's stop" helper="Closes everything within seconds when the loss reaches this multiple of the day's stop, like 1.05. Less than 1 counts as 1. 0 = off.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: INTRA-MINUTE runaway guard (live + paper). The MTM SL is checked once per 1m close (backtest parity); a spike inside the minute can overshoot it (2026-09-11: ₹3,500 booked −4,228). Every ~4s the app also checks day MTM ≤ −SL × this and exits ALL legs at once if breached. 1.05 → −3,675 on a ₹3,500 SL. Clamped to ≥ 1.0 so it never fires before the minute SL would; 0 = off. Kept above 1.0 on purpose: at exactly 1.0 an intra-minute wick that recovers would exit live where the backtest never did. */}
                  <Input type="number" step="0.01" min="0" value={tsgConfig.mtm_sl_hard_mult ?? 1.05}
                    onChange={(e) => updateTSG(["mtm_sl_hard_mult"], Number(e.target.value))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="Day's target ₹" helper="Closes everything when the day has earned this. On expiry day it follows the lots. 0 = off, as tested.">
                  <Input type="number" value={tsgConfig.mtm_target}
                    onChange={(e) => updateTSG(["mtm_target"], Number(e.target.value))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="IV stop, points" helper="Closes a losing sold option and its wing when its volatility is up this many points since entry. 4 = from 12 % to 16 %. Once a day. Tested with 4.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: RELATIVE IV breaker: a LOSING short whose strike IV rises this many vol points above its OWN entry IV exits with its hedge (one-shot/day; winners never IV-closed). Validated: 4. */}
                  <Input type="number" value={tsgConfig.iv_sl_delta_pts}
                    onChange={(e) => updateTSG(["iv_sl_delta_pts"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="IV stop, fixed level %" helper="An older rule: closes at this volatility, written like 20 for 20 %. Used only when the one above is 0. 0 = off.">
                  {/* ── UI_ONE_LOOK_20261225 ── the unit is said again: the engine reads this one in percent (20), Min Entry IV below as a fraction (0.20) */}
                  <Input type="number" value={tsgConfig.iv_sl_pct}
                    onChange={(e) => updateTSG(["iv_sl_pct"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Min Entry IV" helper="No trade today when volatility is lower than this, written like 0.10 for 10 %. Not known: it trades. 0 = off. Tested with 0.10.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: IV13/LD11 ENTRY-IV FLOOR: at 09:16, solve both shorts' IVs from the live chain BEFORE placing anything; if the mean is below this decimal, skip the whole day (panel shows the rejection + alert fires). Validated 0.10: +5.9% net at unchanged drawdown, walk-forward pass — skips 'dead' low-vol days where premium-capped strikes sit too close to spot. Unsolvable IVs → enters anyway (fail-open). */}
                  <Input type="number" step="0.01" value={tsgConfig.min_entry_iv}
                    onChange={(e) => updateTSG(["min_entry_iv"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              <Group title="Option prices">
                {tsgConfig.legs.map((l, i) => (
                  <Field key={l.id} label={`${l.id} ${l.action} ${l.opt_type} — premium ≤`} helper={l.action === "SELL" ? "Sells the dearest option at or below this price. None: no trade today." : "Buys the dearest option at or below this price. None: the cheapest one there is."}>
                    <Input type="number" value={l.premium_max}
                      onChange={(e) => updateTSG(["legs", i, "premium_max"], Number(e.target.value))}
                      style={{ maxWidth: 90 }} />
                  </Field>
                ))}
              </Group>
              </More>
              {/* ── TSG_V1 END ── */}
            </>);

      case "TSG_V2": return (<>
              {/* ── TSG_V2_20261216 BEGIN ── TSG_V2 (Tigris 2): the TSG_V1 form on its own config + backtest-validated defaults; every rule
                  evaluated at 1m closes for backtest parity (LD2). */}
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  <ModeToggle value={tsg2Config.trade_execution_mode}
                    onChange={(v) => updateTSG2(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Field label="Lots" helper="For each of the four options. 1 lot = 65 units. Counts from the next trade.">
                  <Input type="number" value={tsg2Config.lots}
                    onChange={(e) => updateTSG2(["lots"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Expiry-Day Lots" helper="Other lots on expiry day; the day's stop and target follow them. 0 = the same as Lots.">
                  <Input type="number" value={tsg2Config.expiry_lots}
                    onChange={(e) => updateTSG2(["expiry_lots"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                {/* ── MARGIN_CHECK_20261224 ── (TD-341) */}
                <Field label="Margin Guard" helper="LIVE only. Not enough margin: it tries again for a short while, then no trade today. No answer from the broker: it trades. It checks the opening trade, not the later ones of the day.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: LIVE only, off by default. Basket-margin check before entry; it adds up to about a second to the entry. Confirmed shortfall (available < required + 5%) blocks the entry: it is tried again while the entry window lasts, then the day is skipped; API errors fail OPEN (advisory). Only the opening basket is checked, not the later orders of the day. */}
                  <Checkbox checked={!!tsg2Config.margin_guard}
                    onChange={(e) => updateTSG2(["margin_guard"], e.target.checked)} />
                </Field>
              </Group>
              <More key={id} {...more}>
              <Group title="Entry and exit">
                <Field label="Entry Time" helper="All four options are traded at this time, once a day.">
                  <Input value={tsg2Config.entry_time}
                    onChange={(e) => updateTSG2(["entry_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Exit Time" helper="Everything still open closes at this time.">
                  <Input value={tsg2Config.exit_time}
                    onChange={(e) => updateTSG2(["exit_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              <Group title="Stops and targets">
                {/* ── TSG_SL_PER_LOT_20261015 ── entered once per lot; the basket stop follows the lots */}
                <Field label="Day's stop ₹ per lot" helper="Closes everything when the day has lost this for each lot, at a 1-minute close. 0 = off. Tested with 3,500.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: Set once — the basket stop is computed from the lots the day actually trades: exit ALL legs the first 1m close where combined day MTM (realized + unrealized) ≤ −(this × the day's lots). Lots on a normal day, Expiry-Day Lots on expiry day. ₹3,500/lot (= ₹35,000 @ 10 lots). 0 = off. IV knobs don't scale (vol pts are lot-independent). */}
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
                        <span style={{ fontSize: 13, color: colors.text.secondary, fontVariantNumeric: "tabular-nums" }}>
                          {pl > 0
                            ? <>= <b style={{ color: colors.text.secondary }}>{inr(pl * n)}</b> at {n} lot{n === 1 ? "" : "s"}{ex > 0 && ex !== n ? <> · <b style={{ color: colors.text.secondary }}>{inr(pl * ex)}</b> on expiry day ({ex} lots)</> : null}</>
                            : "Off"}
                        </span>
                      </div>
                    );
                  })()}
                </Field>
                {/* ── TSG_HARD_STOP_20260911 ── */}
                <Field label="Hard stop × day's stop" helper="Closes everything within seconds when the loss reaches this multiple of the day's stop, like 1.05. Less than 1 counts as 1. 0 = off.">
                  <Input type="number" step="0.01" min="0" value={tsg2Config.mtm_sl_hard_mult ?? 1.05}
                    onChange={(e) => updateTSG2(["mtm_sl_hard_mult"], Number(e.target.value))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="Day's target ₹" helper="Closes everything when the day has earned this. On expiry day it follows the lots. 0 = off, as tested.">
                  <Input type="number" value={tsg2Config.mtm_target}
                    onChange={(e) => updateTSG2(["mtm_target"], Number(e.target.value))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="IV stop, points" helper="Closes a losing sold option and its wing when its volatility is up this many points since entry. 4 = from 12 % to 16 %. Once a day. Tested with 4.5.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: RELATIVE IV breaker: a LOSING short whose strike IV rises this many vol points above its OWN entry IV exits with its hedge (one-shot/day; winners never IV-closed). TSG_V2: 4.5 (study 2026-12-15). */}
                  <Input type="number" value={tsg2Config.iv_sl_delta_pts}
                    onChange={(e) => updateTSG2(["iv_sl_delta_pts"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="IV stop, fixed level %" helper="An older rule: closes at this volatility, written like 20 for 20 %. Used only when the one above is 0. 0 = off.">
                  {/* ── UI_ONE_LOOK_20261225 ── the unit is said again: the engine reads this one in percent (20), Min Entry IV below as a fraction (0.20) */}
                  <Input type="number" value={tsg2Config.iv_sl_pct}
                    onChange={(e) => updateTSG2(["iv_sl_pct"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Min Entry IV" helper="No trade today when volatility is lower than this, written like 0.10 for 10 %. Not known: it trades. 0 = off. Tested with 0.10.">
                  <Input type="number" step="0.01" value={tsg2Config.min_entry_iv}
                    onChange={(e) => updateTSG2(["min_entry_iv"], Number(e.target.value))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              <Group title="Option prices">
                {tsg2Config.legs.map((l, i) => (
                  <Field key={l.id} label={`${l.id} ${l.action} ${l.opt_type} — premium ≤`} helper={l.action === "SELL" ? "Sells the dearest option at or below this price. None: no trade today." : "Buys the dearest option at or below this price. None: the cheapest one there is."}>
                    <Input type="number" value={l.premium_max}
                      onChange={(e) => updateTSG2(["legs", i, "premium_max"], Number(e.target.value))}
                      style={{ maxWidth: 90 }} />
                  </Field>
                ))}
              </Group>
              <Group title="Profit bank and the buy after a stop">
                <Field label="Profit bank ₹ per lot" helper="Takes profit each time the day gains this for each lot. The sold options are bought back and sold anew a minute later. The new ones have no IV stop. 0 = off.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: When day MTM rises this × the day's lots above the last bank (₹3,500 × 10 lots = ₹35,000), the open shorts are bought back — their wings stay — and re-sold the next minute at the highest premium ≤ their cap. A re-sold short has no IV stop. Unlimited banks a day. 0 = off. */}
                  <Input type="number" min="0" step="250" value={tsg2Config.mtm_bank_per_lot ?? 0}
                    onChange={(e) => updateTSG2(["mtm_bank_per_lot"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 110 }} />
                </Field>
                <Field label="Bank re-sale cutoff" helper="No profit is taken when the new sale would come after this time.">
                  <Input value={tsg2Config.bank_reentry_cutoff ?? "14:30"}
                    onChange={(e) => updateTSG2(["bank_reentry_cutoff"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Adjustment buy: CE premium ≤ ₹" helper="After a stop, buys the dearest call at or below this price, in the same quantity. The profit bank never closes it. 0 = off.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: After a stop, BUY one CE at the next minute — the highest premium ≤ this, same quantity as the short. It counts in day MTM (SL and bank) but the bank never closes it. 0 = off. */}
                  <Input type="number" min="0" value={tsg2Config.adj_buy_ce_max ?? 0}
                    onChange={(e) => updateTSG2(["adj_buy_ce_max"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Adjustment buy: PE premium ≤ ₹" helper="The same for puts. 0 = off, as tested.">
                  <Input type="number" min="0" value={tsg2Config.adj_buy_pe_max ?? 0}
                    onChange={(e) => updateTSG2(["adj_buy_pe_max"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Buy after" helper="Which stop starts that buy. It buys the type that was stopped. After the day's stop: the type that lost most, and only that buy runs on, to the exit time.">
                  <div style={{ display: "flex", gap: 16 }}>
                    <Checkbox checked={tsg2Config.adj_after_iv_sl !== false}
                      onChange={(e) => updateTSG2(["adj_after_iv_sl"], e.target.checked)}
                      label="the IV stop" />
                    <Checkbox checked={!!tsg2Config.adj_after_mtm_sl}
                      onChange={(e) => updateTSG2(["adj_after_mtm_sl"], e.target.checked)}
                      label="the day's stop" />
                  </div>
                </Field>
                {/* ── TSG_V2_ED11_20261216 ── */}
                <Field label="Buy after the day's stop: from" helper="After the day's stop, no buy before this time. Empty = any time. Tested with 14:00.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: The buy after the basket SL is placed only when its minute is at or after this time (IST). An earlier SL ends the day as in TSG V1: a call bought late has little time left to lose its premium. Blank = any time. Edition 1.1: 14:00. */}
                  <Input value={tsg2Config.adj_sl_from ?? ""} placeholder="any time"
                    onChange={(e) => updateTSG2(["adj_sl_from"], e.target.value.trim())}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Buy trail: arms at + %" helper="The buy's trailing stop starts once a 1-minute close is this % above its entry. 0 = no trailing stop. Tested with 75.">
                  <Input type="number" min="0" value={tsg2Config.adj_trail_arm_pct ?? 75}
                    onChange={(e) => updateTSG2(["adj_trail_arm_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Buy trail: gives back %" helper="Then it sells at the first 1-minute close this % below its best. Tested with 25.">
                  <Input type="number" min="0" value={tsg2Config.adj_trail_giveback_pct ?? 25}
                    onChange={(e) => updateTSG2(["adj_trail_giveback_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              {/* ── TSG_V2_ED2_20261217 ── Edition 2 */}
              <Group title="Expiry day and noon buy">
                <Field label="Wings away from expiry: ≤ ₹" helper="Most to pay for a wing on the days before expiry. 0 = the wing's own price every day. Tested with 3.5.">
                  <Input type="number" min="0" step="0.5" value={tsg2Config.wing_max_away ?? 0}
                    onChange={(e) => updateTSG2(["wing_max_away"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Buy after the day's stop: expiry day only" helper="After the day's stop it buys on expiry day only. Off: on any day. Tested on.">
                  <Checkbox checked={!!tsg2Config.adj_sl_expiry_only}
                    onChange={(e) => updateTSG2(["adj_sl_expiry_only"], e.target.checked)} />
                </Field>
                <Field label="Noon buy" helper="At the time below, buys one option the way NIFTY has moved: up a call, down a put. Same lots. It counts in the day's stop, never in the profit bank.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: At the noon time, when NIFTY has moved at least the move % since the 09:16 entry, buy one option the way it moved (up → call, down → put): the dearest at or under the cap, same lots as the basket. Not when the day is already below the skip level, nor after the basket SL. Its P&amp;L counts in the day SL and the hard stop, never in the profit bank; the basket SL closes it; no buy after the basket SL while it shows a profit or loss. */}
                  <Checkbox checked={!!tsg2Config.noon_buy}
                    onChange={(e) => updateTSG2(["noon_buy"], e.target.checked)} />
                </Field>
                <Field label="Noon buy: time" helper="Decided at the close of this minute. Tested with 12:00.">
                  <Input value={tsg2Config.noon_time ?? "12:00"} placeholder="12:00"
                    onChange={(e) => updateTSG2(["noon_time"], e.target.value.trim())}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: NIFTY move since entry %" helper="Buys only when NIFTY has moved this much since the entry. Tested with 0.25.">
                  <Input type="number" min="0" step="0.05" value={tsg2Config.noon_move_pct ?? 0.25}
                    onChange={(e) => updateTSG2(["noon_move_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: premium cap ₹" helper="Buys the dearest option at or below this price. Tested with 120.">
                  <Input type="number" min="0" step="5" value={tsg2Config.noon_cap ?? 120}
                    onChange={(e) => updateTSG2(["noon_cap"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: stop %" helper="Stop this % below the buying price, watched on every price. Tested with 40.">
                  <Input type="number" min="0" step="5" value={tsg2Config.noon_stop_pct ?? 40}
                    onChange={(e) => updateTSG2(["noon_stop_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: break-even after + %" helper="Once a 1-minute close is this % up, the stop moves to the buying price. 0 = never. Tested with 50.">
                  <Input type="number" min="0" step="5" value={tsg2Config.noon_be_pct ?? 50}
                    onChange={(e) => updateTSG2(["noon_be_pct"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: check time" helper="Sold at this time if it is below the buying price. Empty = not checked. Tested with 13:30.">
                  <Input value={tsg2Config.noon_check ?? "13:30"} placeholder="none"
                    onChange={(e) => updateTSG2(["noon_check"], e.target.value.trim())}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Noon buy: skip below ₹ per lot" helper="No noon buy when the day has lost more than this for each lot. 0 = always. Tested with 2,000.">
                  <Input type="number" min="0" step="250" value={tsg2Config.noon_min_mtm_per_lot ?? 2000}
                    onChange={(e) => updateTSG2(["noon_min_mtm_per_lot"], Math.abs(Number(e.target.value) || 0))}
                    style={{ maxWidth: 90 }} />
                </Field>
              </Group>
              </More>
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
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  <ModeToggle value={icV1Config.trade_execution_mode}
                    onChange={(v) => updateICV1(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Note>Sells and buys the dearest option at or below each price. No option to sell: no trade today. No wing that cheap: the cheapest one there is. Lots 0 = leg off. When one sold option is stopped, the stop of the other moves to its own entry price.</Note>
                <div data-grid="legs" style={{ display: "grid", gridTemplateColumns: "56px 62px minmax(64px, 1fr) minmax(64px, 1fr) minmax(122px, 1fr) minmax(122px, 1fr)", gap: 6, alignItems: "center", fontSize: 13, color: colors.text.secondary, overflowX: "auto", paddingBottom: 2 /* ── PHONE_FIT_20261215 ── */, maxWidth: 820 }}>
                  <span>Leg</span>
                  <span>Side</span>
                  <span>Lots</span>
                  <span>Prem ≤ ₹</span>
                  <span>Stop</span>
                  <span>Target</span>
                  {icV1Config.legs.map((leg, i) => (<Fragment key={leg.id}>
                    <span style={{ fontWeight: 700, color: colors.text.primary }}>{leg.id}</span>
                    <span style={{ color: colors.text.primary }}>{leg.action === "SELL" ? "Sell" : "Buy"} {leg.opt_type}</span>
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
                <Field label="Margin Guard" helper="LIVE only. No trade today when there is not enough margin. No answer from the broker: it trades.">
                  <Checkbox checked={!!icV1Config.margin_guard}
                    onChange={(e) => updateICV1(["margin_guard"], e.target.checked)} />
                </Field>
              </Group>
              <More key={id} {...more}>
              <Group title="Entry and exit">
                <Field label="Entry Time" helper="All four options are traded at this time, once a day.">
                  <Input value={icV1Config.entry_time}
                    onChange={(e) => updateICV1(["entry_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                {IC_CARRY_SIDS.includes(icSid) ? (<>
                <Field label="Exit Mode" helper="Keeps trades for one night and closes them next morning, or closes them every day.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: NEXT_OPEN (validated): legs carry ONE night, mandatory close at next-open time; only same-day-expiry entries square off intraday. EOD: legacy daily square-off at Exit Time. */}
                  <Select value={icV1Config.exit_mode || "NEXT_OPEN"}
                    onChange={(e) => updateICV1(["exit_mode"], e.target.value)}
                    style={{ maxWidth: 140 }}>
                    <option value="NEXT_OPEN">Next morning</option>
                    <option value="EOD">Every day</option>
                  </Select>
                </Field>
                {(icV1Config.exit_mode || "NEXT_OPEN") === "NEXT_OPEN" ? (<>
                  <Field label="Next-Open Close" helper="Trades kept overnight close at this time on the next trading day. From the open until then no stop works." indent>
                    {/* ── UI_ONE_LOOK_20261225 ── was: Mandatory close of carried legs at this instant next session (IST). First-candle rule: NO exits 09:15–09:16 — overnight GTTs are removed pre-market and this market close is the sole exit. */}
                    <Input value={icV1Config.next_open_time || "09:16"}
                      onChange={(e) => updateICV1(["next_open_time"], e.target.value)}
                      style={{ maxWidth: 90 }} />
                  </Field>
                  <Field label="Expiry-Day Exit" helper="Trades opened on expiry day close at this time." indent>
                    <Input value={icV1Config.expiry_exit_time || "15:28"}
                      onChange={(e) => updateICV1(["expiry_exit_time"], e.target.value)}
                      style={{ maxWidth: 90 }} />
                  </Field>
                  {/* ── IC2_HEDGE_FLAT_20261117 ── default ON (absent = ON) */}
                  <Field label="Close Hedges When Flat" helper="Sells the bought options as soon as both sold ones are closed." indent>
                    {/* ── UI_ONE_LOOK_20261225 ── was: When both shorts (L1/L2) are closed by SL/TP, sell the L3/L4 hedge buys straight away — even if an adjustment buy is still open — instead of holding them to the expiry close or next morning. Market hours only. */}
                    <Checkbox checked={icV1Config.hedge_close_when_flat !== false}
                      onChange={(e) => updateICV1(["hedge_close_when_flat"], e.target.checked)} />
                  </Field>
                </>) : (
                  <Field label="Exit Time" helper="Everything still open closes at this time." indent>
                    <Input value={icV1Config.exit_time}
                      onChange={(e) => updateICV1(["exit_time"], e.target.value)}
                      style={{ maxWidth: 90 }} />
                  </Field>
                )}
                </>) : (
                  /* ── IC_SPLIT ── IC_V1 is EOD by definition: no exit-mode
                     switch, no carry times. exit_mode stays "EOD" in config. */
                  <Field label="Exit Time" helper="Everything still open closes at this time. Nothing is kept overnight.">
                    <Input value={icV1Config.exit_time}
                      onChange={(e) => updateICV1(["exit_time"], e.target.value)}
                      style={{ maxWidth: 90 }} />
                  </Field>
                )}
              </Group>

              {/* ── IC_V2 ── ADJ_ON_MTC adjustment block (V2 only) ── */}
              {IC_CARRY_SIDS.includes(icSid) && (
              <Group title="Adjustment after a stop">
                <Note>After a stop, it buys the dearest option at or below the price here. None, or later than 15:29: no buy.</Note>
                <Field label="Adjust on Stop" helper="After a sold option is stopped, buys an option of the same type.">
                  <Checkbox checked={!!icV1Config.adjust_on_sl}
                    onChange={(e) => updateICV1(["adjust_on_sl"], e.target.checked)} />
                </Field>
                <Field label="Delay (s)" helper="Seconds between the stop and that buy. Tested with 60." indent>
                  <Input type="number" min="0" disabled={!icV1Config.adjust_on_sl}
                    value={icV1Config.adjust_delay_s ?? 60}
                    onChange={(e) => updateICV1(["adjust_delay_s"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="ADJ-Only Execution" helper="The condor is only simulated; only the buys after a stop follow the mode. Needs Adjust on Stop." indent>
                  <Checkbox checked={!!icV1Config.adjust_only}
                    disabled={!icV1Config.adjust_on_sl}
                    onChange={(e) => updateICV1(["adjust_only"], e.target.checked)} />
                </Field>
                {/* ── IC_ADJ_GRID_20261214 ── one row per field, one column per side: every box keeps
                    its width (the 8-column grid squeezed SL / TP to nothing, DEF-165) */}
                <div data-grid="adjust" style={{ display: "grid", gridTemplateColumns: "minmax(64px, 0.7fr) minmax(116px, 1fr) minmax(116px, 1fr)", columnGap: 8, rowGap: 6, alignItems: "center", fontSize: 13, color: colors.text.secondary, opacity: icV1Config.adjust_on_sl ? 1 : 0.45 }}>
                  <span>After a stop of</span>
                  {["L1", "L2"].map((side) => {
                    const a = (icV1Config.adjust || {})[side] || {};
                    return (
                      <Checkbox key={side} checked={!!a.enabled}
                        disabled={!icV1Config.adjust_on_sl}
                        onChange={(e) => updateICAdjust(side, "enabled", e.target.checked)}
                        label={`${side}: buy ${side === "L1" ? "CE" : "PE"}`} />
                    );
                  })}
                  {[
                    { key: "lots", label: "Lots", def: 24, step: "1" },
                    { key: "premium_max", label: "Prem ≤ ₹", def: 85, step: "0.5", title: "Takes the dearest option at or below this price" },
                    { key: "sl_val", label: "Stop", def: 25, step: "1", mode: "sl_mode" },
                    { key: "tp_val", label: "Target", def: 0, step: "1", mode: "tp_mode", title: "0 = no target, the trail alone" },
                    { key: "trail_arm", label: "Trail arm %", def: 0, step: "1", title: "The trail starts once a 1-minute close is this % above the entry price. 0 = no trail" },
                    { key: "trail_pct", label: "Trail %", def: 0, step: "1", title: "Then it closes at the first 1-minute close this % below its best" },
                  ].map((row) => (
                    <Fragment key={row.key}>
                      <span title={row.title}>{row.label}</span>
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
                                onChange={(e) => updateICAdjust(side, row.mode, e.target.value)} style={{ flex: "0 0 60px" }}>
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
                <Note>Trail: starts once the buy is up by Trail arm %. It closes after falling Trail % from its best 1-minute close. 0 = no trail. Target 0 = the trail alone. In LIVE the app watches this: keep it running.</Note>
              </Group>
              )}

              {/* ── IC4_ICEFIELD_20261211 ── Icefield only: D + H + R */}
              {icSid === "IC_V4" && (() => {
                const sc = icV1Config.second_condor || {};
                const rh = icV1Config.rsi_hold || {};
                const adjOff = !icV1Config.adjust_on_sl;
                return (
              <Group title="Opening drop, second condor, RSI hold">
                <Field label="Skip if NIFTY opens down (%)" helper="When NIFTY is this far below its open at the entry: no buys after a stop, no second condor. The condor still trades. 0 = off.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: No adjustment buys — and no second condor — on a day NIFTY is down more than this from its open at entry (09:18: about the 09:17 close against the 09:15 open). The condor itself still trades. Decided once, at entry. 0 = off. */}
                  <Input type="number" min="0" step="0.05" disabled={adjOff}
                    value={icV1Config.adjust_open_drop_pct ?? 0}
                    onChange={(e) => updateICV1(["adjust_open_drop_pct"], Math.max(0, Number(e.target.value) || 0))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Second condor" helper="When both sold options are stopped, trades a new condor with the same legs, once a day. No target, no buys after a stop. Needs Adjust on Stop and the next-morning exit.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: When BOTH shorts are stopped (stop, cost stop or MTC market-out), sell a fresh condor — same legs, caps, lots and stops; no target, no adjustments, no RSI hold — after the delay, if that is no later than the latest time. Never while a short is open; at most once a day. Needs Adjust on Stop. */}
                  <Checkbox checked={!!sc.enabled} disabled={adjOff}
                    onChange={(e) => updateICV1(["second_condor", "enabled"], e.target.checked)} />
                </Field>
                <Field label="Delay (min)" helper="Minutes to wait after the second stop." indent>
                  <Input type="number" min="1" disabled={adjOff || !sc.enabled} value={sc.delay_min ?? 30}
                    onChange={(e) => updateICV1(["second_condor", "delay_min"], Math.max(1, Number(e.target.value) || 30))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Latest time" helper="No second condor after this time." indent>
                  <Input value={sc.cutoff || "14:00"} disabled={adjOff || !sc.enabled}
                    onChange={(e) => updateICV1(["second_condor", "cutoff"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="RSI hold" helper="Keeps a stopped option while NIFTY's 1-minute RSI is beyond the level. In LIVE the app watches this: keep it running.">
                  {/* ── UI_ONE_LOOK_20261225 ── was: A condor short that reaches its stop while NIFTY's 1-minute RSI runs against it (call: RSI ≥ level, put: RSI ≤ 100 − level) is held instead of closed. It closes when RSI comes back with the premium still at or over the stop, or at the backstop. LIVE: the broker GTT sits at the backstop and the app watches the stop — keep the app running. */}
                  <Checkbox checked={!!rh.enabled}
                    onChange={(e) => updateICV1(["rsi_hold", "enabled"], e.target.checked)} />
                </Field>
                <Field label="RSI level" helper="70 = keeps a call above RSI 70, and a put below RSI 30." indent>
                  <Input type="number" min="50" max="95" disabled={!rh.enabled} value={rh.rsi_level ?? 70}
                    onChange={(e) => updateICV1(["rsi_hold", "rsi_level"], Math.min(95, Math.max(50, Number(e.target.value) || 70)))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Backstop (% over entry)" helper="A kept option always closes at this loss. The broker holds this stop." indent>
                  <Input type="number" min="1" disabled={!rh.enabled} value={rh.backstop_pct ?? 55}
                    onChange={(e) => updateICV1(["rsi_hold", "backstop_pct"], Math.max(1, Number(e.target.value) || 55))}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Hold from" helper="Before this time a stop always closes the trade." indent>
                  <Input value={rh.from_time || "09:30"} disabled={!rh.enabled}
                    onChange={(e) => updateICV1(["rsi_hold", "from_time"], e.target.value)}
                    style={{ maxWidth: 90 }} />
                </Field>
                <Field label="Restore stop" helper="The normal stop counts again once the RSI is back and the price is under the stop." indent>
                  <Checkbox checked={rh.restore !== false} disabled={!rh.enabled}
                    onChange={(e) => updateICV1(["rsi_hold", "restore"], e.target.checked)} />
                </Field>
              </Group>);
              })()}

              <Group title="Sizes and orders">
                <Field label="Lot Size" helper="Units in one lot, set by NSE. Change it only when NSE does.">
                  <Input type="number" min="1" value={icV1Config.quantity.lot_size}
                    onChange={(e) => updateICV1(["quantity", "lot_size"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Freeze Qty" helper="Largest order NSE accepts, in units and not in lots: 1800 for NIFTY. Bigger orders are split.">
                  <Input type="number" min="1" value={icV1Config.freeze_qty}
                    onChange={(e) => updateICV1(["freeze_qty"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                <Field label="Allow Strangle Degrade" helper="No option to buy as a wing at all: trades without it. Off: no trade today.">
                  <Checkbox checked={!!icV1Config.allow_strangle_degrade}
                    onChange={(e) => updateICV1(["allow_strangle_degrade"], e.target.checked)} />
                </Field>
                <Field label="Late-Entry Grace (s)" helper="No trade today when the app is later than this after the entry time.">
                  <Input type="number" min="0" value={icV1Config.entry_late_grace_s}
                    onChange={(e) => updateICV1(["entry_late_grace_s"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
                {/* ── IC_V2 ── gap defence layer 1 */}
                <Field label="GTT Limit Buffer %" helper="How far beyond the stop the broker may still buy back. 5 is the usual value.">
                  <Input type="number" min="0" step="0.5" value={icV1Config.gtt_limit_buffer_pct ?? 5}
                    onChange={(e) => updateICV1(["gtt_limit_buffer_pct"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 100 }} />
                </Field>
              </Group>
              </More>
        </>);
      }

      case "SCALP_V5": return (<>
              <Group title="Mode and size" top>
                <Field label="Mode" helper="OFF: no new trades. PAPER: practice. LIVE: real orders. PAPER + LIVE: both. Counts from the next trade.">
                  <ModeToggle value={scalpV5Config.trade_execution_mode} onChange={(v) => updateScalpV5(["trade_execution_mode"], v)} />
                </Field>
                {between}
                <Field label="Number of Lots" helper={`1 lot = ${scalpV5Config.quantity.lot_size} units. Counts from the next trade.`}>
                  <Input type="number" min="1" value={scalpV5Config.quantity.lots}
                    onChange={(e) => updateScalpV5(["quantity", "lots"], Math.max(1, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>
              <More key={id} {...more}>
              <Group title="What it trades">
                <Field label="Trade Side" helper="Trades calls only, puts only, or both.">
                  <SideToggle value={scalpV5Config.trade_side_mode} onChange={(v) => updateScalpV5(["trade_side_mode"], v)} />
                </Field>
              </Group>

              <Group title="Stop and target">
                <Note>Stop and target sit on the bought option. With both at 0 only its own exit signal or the end of the day closes the trade.</Note>
                <Field label="Stop Loss (points)" helper="Stop this many points below the buying price. 0 = no stop.">
                  <Input type="number" min="0" value={scalpV5Config.sl_points}
                    onChange={(e) => updateScalpV5(["sl_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Take Profit (points)" helper="Target this many points above the buying price. 0 = no target.">
                  <Input type="number" min="0" value={scalpV5Config.tp_points}
                    onChange={(e) => updateScalpV5(["tp_points"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>

              <Group title="Option price">
                <Field label="Minimum Premium" helper="Skips options cheaper than this.">
                  <Input type="number" min="0" value={scalpV5Config.option_premium.min}
                    onChange={(e) => updateScalpV5(["option_premium", "min"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
                <Field label="Maximum Premium" helper="Skips options dearer than this.">
                  <Input type="number" min="0" value={scalpV5Config.option_premium.max}
                    onChange={(e) => updateScalpV5(["option_premium", "max"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>

              <Group title="Daily limits">
                <Note>Counts closed and open trades of today. At a limit the open trade is closed and no new one starts today.</Note>
                <Field label="Max Loss (₹)" helper="Stops for today after losing this much. 0 = off.">
                  <Input type="number" min="0" value={scalpV5Config.max_loss}
                    onChange={(e) => updateScalpV5(["max_loss"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 140 }} />
                </Field>
                <Field label="Max Profit (₹)" helper="Stops for today after earning this much. 0 = off.">
                  <Input type="number" min="0" value={scalpV5Config.max_profit}
                    onChange={(e) => updateScalpV5(["max_profit"], Math.max(0, Number(e.target.value)))}
                    style={{ maxWidth: 140 }} />
                </Field>
              </Group>

              <Group title="Trading times">
                <Field label="Primary Session" helper="New trades start only between these times.">
                  <TimeRange
                    startValue={scalpV5Config.session.primary.start}
                    endValue={scalpV5Config.session.primary.end}
                    onStartChange={(e) => updateScalpV5(["session", "primary", "start"], e.target.value)}
                    onEndChange={(e)   => updateScalpV5(["session", "primary", "end"],   e.target.value)} />
                </Field>
                <Field label="Secondary Session" helper="Not used yet: trades start only in the primary session.">
                  <Checkbox
                    checked={scalpV5Config.session.secondary.enabled}
                    onChange={(e) => updateScalpV5(["session", "secondary", "enabled"], e.target.checked)} />
                </Field>
                <Field label="Secondary Times" helper="Not used yet." indent>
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
                <Field label="End-of-day square-off" helper="Open trades close at this time, 15:00 to 15:29. Tests favour 15:15.">
                  <Input type="text" value={scalpV5Config.eod_squareoff_time ?? "15:25"}
                    onChange={(e) => updateScalpV5(["eod_squareoff_time"], e.target.value)}
                    onBlur={(e) => updateScalpV5(["eod_squareoff_time"], canonEodHm(e.target.value))}
                    style={{ maxWidth: 120 }} />
                </Field>
              </Group>
              </More>
            </>);

      case "APP": return <AppSettingsSection />;
      default:         return null;
    }
  }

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
    BB_V3:    [bb3Config, setBb3Config],   // ── BB3_PAPER_20261226 ──
    SNX_V1:   [snxConfig, setSnxConfig],   // ── SNX_V1_20261228 ──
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

  // ── UI_SAY_IT_20261225 BEGIN ── (TD-356, finding 5) what is typed and not saved, in the order of the list
  const unsaved = RAIL.filter((s) => s.id !== "APP")
    .map((s) => ({ id: s.id, name: stratName(s.id, true), words: [...changeWords(s.id, saved[s.id], paperLotsBind[s.id][0]), ...accountWords(accounts[s.id])] }))
    .filter((x) => x.words.length);
  const isUnsaved = (id) => unsaved.some((x) => x.id === id);
  function undoAll() {
    unsaved.forEach(({ id }) => paperLotsBind[id][1](() => saved[id]));
    setAccounts({});
    saver.clear();
  }
  // why a form refuses to save itself (the same checks as in its save function)
  const formError = (sid) => (sid === "BB_V1" ? splitErr : sid === "TMA_V2" ? tma2TrendRulesError(tma2Config) || tma2KickerError(tma2Config) || tma2GapError(tma2Config)
    : sid === "VET_V1" ? vetFlipGuardError(vetConfig) || vetOffsetDteError(vetConfig) : null);
  /** One strategy: the form's own checks, the LIVE question, a picked account, then the form's own save. Answers null when it was saved,
      else the reason. Up to the yes nothing is sent, and after it the account goes first: nothing goes LIVE on the account it was to leave. */
  async function saveOne(sid) {
    const form = paperLotsBind[sid][0], account = accounts[sid];
    const formToo = !account || changeWords(sid, saved[sid], form).length > 0 || (sid === primaryId && wingOff);   // false: only the account is to be saved
    if (formToo) {
      const why = formError(sid);
      if (why) return why;
      if (!(await askSave(sid, form, account?.to))) return lotsProblem(sid, saved[sid], form) || "you did not confirm it.";   // ── LIVE_CONFIRM_20261224 ── LIVE or more lots asks first
    }
    if (account) {
      const why = await saveAccount(sid, account.to);
      if (why) return why;
      setAccounts((p) => ({ ...p, [sid]: undefined }));
      if (!formToo) return null;
    }
    refused.current = null;
    try { await detailProps[sid].onSave(); } finally { refreshStrategyVisibility(); }   // ── SETTINGS_OTHERS_20261117 ── regroup right after a save
    return alsoSaved(account, refused.current);
  }
  // a sold option whose wing is shown but was never switched on: the note beside it says "Press Save", so there is something to save
  const wingOff = primaryId === "VET_V1" && String(vetConfig.leg_action || "").toUpperCase() === "SELL" && Number(vetConfig.hedge_max_premium) > 0 && !vetConfig.hedge_enabled;
  // ── UI_SAY_IT_20261225 END ──

  // ── UI_ONE_LOOK_20261225 BEGIN ── (TD-360, finding 22) for every form: what stands under the mode, and why the fold opens by itself
  const between = (<>
    {/* ── ACC2 ── per-strategy execution account; a strategy the registry does not know shows the default, and the server drops its saves */}
    <AccountSelector key={primaryId} strategyId={primaryId} picked={accounts[primaryId]} onPick={(a) => setAccounts((p) => ({ ...p, [primaryId]: a }))} />
    {paperExtra}
  </>);
  const below = primaryId === "APP" ? [] : changedBelow(primaryId, saved[primaryId], paperLotsBind[primaryId][0]);
  const windowError = primaryId === "TMA_V1" ? tmaWindowError(tmaConfig) : primaryId === "TMA_V2" ? tmaWindowError(tma2Config) : "";
  const more = {
    need: [formError(primaryId), windowError, wingOff && "wing", saver.why[primaryId]?.text, ...below].filter(Boolean).join(),
    unsaved: below.length > 0 || wingOff, busy: saver.busy,
  };
  // ── UI_ONE_LOOK_20261225 END ──

  return (
    <div style={{
      padding: isMobile ? spacing.md : 28,
      background: colors.bg.page,   // ── THEME_KOLAM_P2_20260906 ──
      color: colors.text.primary,
      minHeight: "100vh",
      fontFamily: "var(--c-font-ui)",
      display: "flex",
      flexDirection: "column",
      gap: isMobile ? spacing.lg : 22,
    }}>

      <div>
        <h1 style={{ margin: 0, fontSize: isMobile ? 22 : 26, fontWeight: 700, color: colors.text.primary }}>
          Strategy Settings
        </h1>
        <p style={{ margin: "5px 0 0", fontSize: 14, color: colors.text.secondary }}>Pick a strategy. Nothing changes until you save.</p>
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
              // ── UI_ONE_LOOK_20261225 ── the strategy's colour is a dot, the mode its tag
              const chip = (s) => (
                <button key={s.id} type="button" data-strategy={s.id} onClick={() => pickRail(s.id)} aria-current={primaryId === s.id ? "true" : undefined}
                  style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 8, minHeight: 44, padding: "0 14px", borderRadius: 9, cursor: "pointer",
                    border: `1px solid ${primaryId === s.id ? colors.text.secondary : colors.border.medium}`, background: primaryId === s.id ? colors.bg.tertiary : "transparent",
                    color: primaryId === s.id ? colors.text.primary : colors.text.secondary, fontFamily: "inherit", fontSize: 14, fontWeight: 600, whiteSpace: "nowrap" }}>
                  <span aria-hidden="true" style={{ width: 9, height: 9, borderRadius: 5, background: railColor(s.id) }} />
                  {railName(s.id)}
                  <ModeState mode={s.mode} />
                  {isUnsaved(s.id) && <UnsavedDot />}   {/* ── UI_SAY_IT_20261225 ── */}
                </button>
              );
              return (<>
                {railShown.map(chip)}
                {railOthers.length > 0 && (
                  <button data-testid="settings-others" aria-expanded={othersOpen} onClick={toggleRailOthers}
                    style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 8, minHeight: 44, padding: "0 14px", borderRadius: 9,
                      border: `1px dashed ${othersHasActive ? colors.text.secondary : colors.border.medium}`, background: "transparent",
                      color: othersHasActive ? colors.text.primary : colors.text.secondary, fontFamily: "inherit", fontSize: 14, fontWeight: 600,
                      cursor: "pointer", whiteSpace: "nowrap" }}>
                    <DotCluster accents={othersAccents} max={4} size={8} />
                    Others · {railOthers.length}
                    {!othersOpen && railOthers.some((s) => isUnsaved(s.id)) && <UnsavedDot />}   {/* ── UI_SAY_IT_20261225 ── */}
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
            flex: "0 0 236px", boxSizing: "border-box",
            display: "flex", flexDirection: "column", gap: 4,
            padding: spacing.sm,
            background: alpha(colors.bg.secondary, 38),
            border: `1px solid ${colors.border.medium}`,
            borderRadius: 12,
            alignSelf: "flex-start",
            position: "sticky", top: spacing.lg,
          }}>
            <div style={{ padding: "6px 12px 4px", fontSize: 13, fontWeight: 600, color: colors.text.tertiary }}>
              Strategies
            </div>
            {(() => {   /* ── SETTINGS_OTHERS_20261117 ── shown · Others group · App Settings */
              const item = (s) => (
                <RailItem
                  key={s.id}
                  data-strategy={s.id}
                  name={railName(s.id)}
                  mode={s.mode}
                  sub={s.id === "APP" ? "Sounds, pages, messages" : ""}
                  color={railColor(s.id)}
                  active={primaryId === s.id}
                  dirty={isUnsaved(s.id)}   /* ── UI_SAY_IT_20261225 ── */
                  onClick={() => pickRail(s.id)}
                />
              );
              return (<>
                {railShown.map(item)}
                {railOthers.length > 0 && (<>
                  <button data-testid="settings-others" aria-expanded={othersOpen} onClick={toggleRailOthers}
                    title={railOthers.map((x) => railName(x.id)).join(", ")}
                    style={{
                      display: "flex", alignItems: "center", gap: spacing.sm, width: "100%", textAlign: "left",
                      marginTop: 6, padding: `${spacing.sm}px ${spacing.md}px`, borderRadius: 8, cursor: "pointer",
                      border: `1px dashed ${othersHasActive && !railOthersOpen ? colors.text.secondary : colors.border.medium}`,
                      background: othersOpen ? alpha(colors.bg.tertiary, 60) : "transparent",
                      transition: "background 0.15s ease, border-color 0.15s ease",
                    }}
                    onMouseEnter={(e) => { if (!othersOpen) e.currentTarget.style.background = alpha(colors.bg.secondary, 50); }}
                    onMouseLeave={(e) => { if (!othersOpen) e.currentTarget.style.background = "transparent"; }}>
                    <DotCluster accents={othersAccents} />
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ fontSize: 14, fontWeight: 600, color: colors.text.secondary }}>Others</div>
                      <div style={{ marginTop: 1, fontSize: 12, color: colors.text.muted, whiteSpace: "nowrap",
                        overflow: "hidden", textOverflow: "ellipsis" }}>{othersSub}</div>
                    </div>
                    {!othersOpen && railOthers.some((s) => isUnsaved(s.id)) && <UnsavedDot />}   {/* ── UI_SAY_IT_20261225 ── */}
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
            flex: "1 1 auto", minWidth: 0,
          }}>
            {renderDetailBody("APP")}
          </div>
        ) : (
          <DetailPane
            id={primaryId}
            /* ── UI_SAY_IT_20261225 ── the title shows the saved mode; one save at a time, through saveOne */
            mode={saved[primaryId]?.trade_execution_mode ?? activeProps.mode}
            changed={isUnsaved(primaryId) || wingOff}
            onSave={() => saver.save([{ id: primaryId, name: stratName(primaryId, true) }])}
            saving={saver.busy || activeProps.saving}
            status={activeProps.status}
            /* ── AUDIT_FIXES_20261224 ── (DEF-256) */
            failed={!!activeFailed}
          >
            {activeFailed ? <SettingsLoadFailed onRetry={retryFailed} unreadable={activeFailed.unreadable} /> : renderDetailBody(primaryId)}
          </DetailPane>
        )}

      </div>

      {/* ── UI_ROLES_20261215 ── the Debug button was removed (unused) */}
      <UnsavedBar items={unsaved} saver={saver} onUndo={undoAll} />   {/* ── UI_SAY_IT_20261225 ── */}
      {confirmDialog}
    </div>
  );
}