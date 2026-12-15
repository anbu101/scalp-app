// frontend/src/pages/Backtest.jsx
//
// SCALP V1 (short) / V3 (hedge) backtest UI.
//
// (BB_V1 / BB_V2 + all BANKNIFTY futures/options backfill removed — SCALP only.)
// (Kite "Run backfill (60d)" removed — Dhan NIFTY expired-weeklies backfill kept.)
//
// STATE PERSISTENCE: backend is source of truth. On mount we REHYDRATE run +
// dhan status and the last persisted run. Form params persist to localStorage.
//
// RESULTS now include Analytics-style tabs computed from the backtest's own
// trades: Summary (cards + table) / Equity / Breakdown / Daily / Weekly / Monthly.
//
// CSV is built CLIENT-SIDE from the loaded trades: per-trade rows PLUS
// Daily / Weekly / Monthly P&L blocks, a meaningful filename, and a visible
// download acknowledgement.
//
// SECURITY: backend routes are admin-gated; keep OFF the public Funnel until
// the API auth audit is done.

import React, { useEffect, useState, useCallback, useRef, useMemo } from "react";
import { getApiBase } from "../api/base";
import { colors, spacing, typography, pnlStyle } from "../tokens";
import RunComparison from "./backtest/RunComparison";
import BacktestQueue from "./backtest/BacktestQueue";
import { fgWindowLabel } from "./backtest/vetFlipGuardSweep";   // ── VET_FG_DISPLAY_20261207 ──
import Portfolio from "./backtest/Portfolio";   // ── PORTFOLIO_VIEW ──
import TradeReplay from "../components/replay/TradeReplay";   // ── TRADE_REPLAY_20260928 ──
import RecorderPanel from "./backtest/RecorderPanel";   // ── CHECKS_LAYOUT_20261029 ──
import ParityPanel from "./backtest/ParityPanel";   // ── PARITY_V1_20261030 ──
import { fmtIcSl } from "./backtest/paramFormat";
import { emcFormFromSaved } from "../strategies/emc/emcFormDefaults";   // ── EMC_FORM_EDE_20261215 ──
import { lotCompChip, lotCompOf, lotSizeOf, fmtL, fyTaxOf } from "./backtest/lotCompounding";   // ── LOT_COMP_TAX_20260924 ──   // ── LOT_COMP_20260924 ── ── LOT_COMP_MAX_20260924 ── ── LOT_COMP_EQ_20260924 ──   // ── IC_IV_SL ──

const LS_KEY = "scalp_backtest_params_v1";
const DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
// ── DTE_LOT_MULT_20260911 ── "0:1.5, 1:0, 4:2" → {0:1.5, 1:0, 4:2}; junk ignored
function parseDteLotMult(s) {
  const out = {};
  String(s || "").replace(/;/g, ",").split(",").forEach((part) => {
    const m = part.match(/^\s*(\d+)\s*(?:DTE)?\s*:\s*([0-9]*\.?[0-9]+)\s*$/i);
    if (m) out[Number(m[1])] = Math.max(0, Number(m[2]));
  });
  return out;
}
const dteMultChip = (cfg) => {
  const m = cfg && cfg.dte_lot_mult && typeof cfg.dte_lot_mult === "object" ? cfg.dte_lot_mult : null;
  if (!m) return null;
  const parts = Object.keys(m).sort((a, b) => Number(a) - Number(b)).map((k) => `${k}DTE×${Number(m[k])}`);
  return parts.length ? parts.join(" ") : null;
};

// ── LOT_COMP_20260924 ── calendar-stepped lot compounding (all strategies);
// own LS key on purpose: zero coupling with the shared saveParams effect.
const LOT_COMP_LS_KEY = "scalp_backtest_lot_comp";
function loadLotComp() {
  try { return JSON.parse(localStorage.getItem(LOT_COMP_LS_KEY)) || {}; } catch { return {}; }
}

// ── HA_COND_FILTER BEGIN ── canonical HA entry-condition names. Must match the
// strings HAConditionEvaluator emits (HAEntrySignal.condition) exactly.
const HA_ALL_CONDS = ["COND1", "COND2", "COND3"];
// ── HA_COND_FILTER END ──

function loadParams() {
  try {
    const raw = localStorage.getItem(LS_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}
function saveParams(p) {
  try { localStorage.setItem(LS_KEY, JSON.stringify(p)); } catch { /* ignore */ }
}

function Card({ children, style, elevated, innerRef }) {
  return (
    <div ref={innerRef} style={{
      background: elevated ? colors.bg.tertiary : colors.bg.secondary,
      border: `1px solid ${colors.border.light}`,
      borderRadius: 8,
      boxShadow: elevated ? "0 4px 6px -1px var(--c-shadow)" : "0 1px 3px var(--c-shadow)",
      ...style,
    }}>{children}</div>
  );
}

function Field({ label, children }) {
  return (
    <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <span style={{ ...typography.label, color: colors.text.muted, fontSize: 11 }}>{label}</span>
      {children}
    </label>
  );
}

const inputStyle = {
  padding: "7px 10px", borderRadius: 6,
  border: `1px solid ${colors.border.light}`,
  background: colors.bg.secondary, color: colors.text.primary,
  fontSize: 13, outline: "none", fontFamily: "var(--c-font-ui)",   // ── THEME_KOLAM_P2_20260906 ──
};

// ── TMA_V1 ── sub-section primitives for the TMA run-params card (the flat
// 11-control row wrapped unreadably; these give it labelled bands).
const tmaSecLabel = {
  ...typography.label, color: colors.text.muted, fontSize: 10,
  letterSpacing: 0.5, textTransform: "uppercase",
  marginTop: 14, marginBottom: 6, paddingBottom: 3,
  borderBottom: `1px solid ${colors.border.dark}`,
};
const tmaSecRow = {
  display: "flex", gap: spacing.md, flexWrap: "wrap",
  alignItems: "flex-start", marginBottom: 4,
};

const btn = (variant) => ({
  padding: "9px 18px", borderRadius: 6, border: "none", cursor: "pointer",
  background: variant === "primary" ? colors.primary
    : variant === "danger" ? colors.loss : colors.bg.tertiary,
  color: variant === "primary" || variant === "danger" ? "#fff" : colors.text.primary,
  fontSize: 13, fontWeight: 600,
});

async function apiCall(path, options = {}) {
  const res = await fetch(`${getApiBase()}${path}`, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  if (!res.ok) throw new Error((await res.text()) || `API ${res.status}`);
  return res.json();
}

function fmtDur(s) {
  if (s == null) return "—";
  s = Math.round(s);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60), sec = s % 60;
  return `${m}m ${sec}s`;
}

function ProgressBar({ pct, label }) {
  return (
    <div style={{ marginTop: spacing.md }}>
      <div style={{ height: 8, background: colors.bg.secondary, borderRadius: 4, overflow: "hidden" }}>
        <div style={{
          height: "100%", width: `${Math.min(100, pct || 0).toFixed(1)}%`,
          background: colors.primary, transition: "width 0.4s ease",
        }} />
      </div>
      {label && (
        <div style={{ marginTop: 6, fontSize: 11, color: colors.text.muted, ...typography.mono }}>
          {label}
        </div>
      )}
    </div>
  );
}

/* ─── Backtest trade helpers ───
   trade shape: entry_ts, exit_ts, tradingsymbol, entry_price, exit_price,
                sl, tp, exit_reason, pnl (gross), charges, net_pnl, ambiguous_fill */
const safeNum = (v) => (typeof v === "number" && isFinite(v) ? v : 0);
const netOf = (t) => (t.net_pnl != null ? safeNum(t.net_pnl) : safeNum(t.pnl) - safeNum(t.charges));

export function fmtInr(v) {
  if (v == null) return "—";
  const abs = Math.abs(Math.round(v));
  return `₹${abs.toLocaleString("en-IN")}`;
}
function extractSide(symbol) {
  if (!symbol) return "OTHER";
  if (symbol.endsWith("CE")) return "CE";
  if (symbol.endsWith("PE")) return "PE";
  return "OTHER";
}
function extractInstrument(symbol) {
  if (!symbol) return "OTHER";
  if (symbol.includes("BANKNIFTY")) return "BANKNIFTY";
  if (symbol.includes("NIFTY")) return "NIFTY";
  return "OTHER";
}

// ISO week key: YYYY-Www (Monday-based)
function isoWeekKey(d) {
  const date = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const dayNum = (date.getUTCDay() + 6) % 7;            // Mon=0..Sun=6
  date.setUTCDate(date.getUTCDate() - dayNum + 3);      // nearest Thursday
  const firstThursday = new Date(Date.UTC(date.getUTCFullYear(), 0, 4));
  const week = 1 + Math.round(
    ((date - firstThursday) / 86400000 - 3 + ((firstThursday.getUTCDay() + 6) % 7)) / 7
  );
  return `${date.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

/* Period aggregation: [{key,label,pnl,trades,wins}] ascending. */
function aggregateByPeriod(trades, period) {
  const map = {};
  for (const t of trades) {
    const ts = t.entry_ts;
    if (!ts) continue;
    const d = new Date(ts * 1000);
    let key, label;
    if (period === "daily") {
      key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      label = d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
    } else if (period === "weekly") {
      key = isoWeekKey(d);
      label = key;
    } else if (period === "yearly") {
      // ── YEARLY BEGIN ── calendar-year bucket for multi-year runs
      key = String(d.getFullYear());
      label = key;
      // ── YEARLY END ──
    } else {
      key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
      const [yr, mo] = key.split("-");
      label = `${new Date(Number(yr), Number(mo) - 1, 1).toLocaleString("en-IN", { month: "short" })} ${yr}`;
    }
    if (!map[key]) map[key] = { key, label, pnl: 0, trades: 0, wins: 0 };
    const n = netOf(t);
    map[key].pnl += n;
    map[key].trades++;
    if (n > 0) map[key].wins++;
  }
  return Object.values(map).sort((a, b) => a.key.localeCompare(b.key));
}

/* Backtest metrics (adapted from Analytics, using net_pnl). */
export function computeMetrics(trades) {
  const closed = trades.filter((t) => t.exit_price != null);
  if (!closed.length) return null;

  const pnls = closed.map(netOf);
  const winPnls = pnls.filter((p) => p > 0);
  const lossPnls = pnls.filter((p) => p < 0);

  const totalPnL = pnls.reduce((a, b) => a + b, 0);
  const wins = winPnls.length;
  const losses = lossPnls.length;
  const winRate = (wins / closed.length) * 100;

  let curW = 0, curL = 0, bestW = 0, bestL = 0;
  pnls.forEach((p) => {
    if (p > 0) { curW++; curL = 0; bestW = Math.max(bestW, curW); }
    else if (p < 0) { curL++; curW = 0; bestL = Math.max(bestL, curL); }
    else { curW = 0; curL = 0; }
  });

  const byTime = [...closed].sort((a, b) => (a.entry_ts || 0) - (b.entry_ts || 0));
  let equity = 0, peak = 0, maxDD = 0;
  const equityCurve = byTime.map((t) => {
    equity += netOf(t);
    if (equity > peak) peak = equity;
    const dd = peak - equity;
    if (dd > maxDD) maxDD = dd;
    return { value: equity, ts: t.entry_ts, symbol: t.tradingsymbol || "" };
  });

  function makeBreakdowns(keyFn) {
    const map = {};
    closed.forEach((t) => {
      const key = keyFn(t);
      if (!map[key]) map[key] = { name: key, trades: 0, hits: 0, misses: 0, profit: 0, loss: 0 };
      const p = netOf(t);
      map[key].trades++;
      if (p > 0) { map[key].hits++; map[key].profit += p; }
      else { map[key].misses++; map[key].loss += p; }
    });
    return Object.values(map).sort((a, b) => b.trades - a.trades);
  }

  // ── Extended KPIs ──────────────────────────────────────────────
  const grossProfitX = winPnls.reduce((a, b) => a + b, 0);
  const grossLossX = Math.abs(lossPnls.reduce((a, b) => a + b, 0));
  const profitFactor = grossLossX > 0 ? grossProfitX / grossLossX : (grossProfitX > 0 ? Infinity : 0);
  const expectancy = totalPnL / closed.length;                 // avg net per trade
  const avgWinX = wins ? grossProfitX / wins : 0;
  const avgLossX = losses ? lossPnls.reduce((a, b) => a + b, 0) / losses : 0; // negative
  const winLossRatio = avgLossX !== 0 ? Math.abs(avgWinX / avgLossX) : (avgWinX > 0 ? Infinity : 0);
  const largestWin = wins ? Math.max(...winPnls) : 0;
  const largestLoss = losses ? Math.min(...lossPnls) : 0;
  const returnToDD = maxDD > 0 ? totalPnL / maxDD : (totalPnL > 0 ? Infinity : 0);

  // Holding-time stats (need entry_ts & exit_ts; seconds)
  const holds = byTime.filter((t) => t.entry_ts && t.exit_ts)
    .map((t) => ({ s: t.exit_ts - t.entry_ts, net: netOf(t) }));
  const _med = (arr) => {
    if (!arr.length) return 0;
    const ss = [...arr].sort((a, b) => a - b);
    const m = Math.floor(ss.length / 2);
    return ss.length % 2 ? ss[m] : (ss[m - 1] + ss[m]) / 2;
  };
  const avgHold = holds.length ? holds.reduce((a, b) => a + b.s, 0) / holds.length : 0;
  const medHold = _med(holds.map((h) => h.s));
  const avgHoldWin = (() => { const w = holds.filter((h) => h.net > 0); return w.length ? w.reduce((a, b) => a + b.s, 0) / w.length : 0; })();
  const avgHoldLoss = (() => { const l = holds.filter((h) => h.net < 0); return l.length ? l.reduce((a, b) => a + b.s, 0) / l.length : 0; })();

  // Exit-reason breakdown
  const reasonMap = {};
  closed.forEach((t) => {
    const k = t.exit_reason || "—";
    if (!reasonMap[k]) reasonMap[k] = { reason: k, trades: 0, wins: 0, pnl: 0 };
    const n = netOf(t);
    reasonMap[k].trades++; if (n > 0) reasonMap[k].wins++; reasonMap[k].pnl += n;
  });
  const exitReasons = Object.values(reasonMap).sort((a, b) => b.trades - a.trades);

  // ── HA_COND_FILTER BEGIN ── entry-condition breakdown (HA_V1 / HA_SELL).
  // Every HA trade carries `condition` (COND1/COND2/COND3) from the runner;
  // non-HA strategies have no `condition` field, so this map stays empty and
  // the tab hides itself. Same shape as exitReasons so the table renders alike.
  const condMap = {};
  closed.forEach((t) => {
    if (!t.condition) return;
    const k = t.condition;
    if (!condMap[k]) condMap[k] = { reason: k, trades: 0, wins: 0, pnl: 0 };
    const n = netOf(t);
    condMap[k].trades++; if (n > 0) condMap[k].wins++; condMap[k].pnl += n;
  });
  const entryConditions = Object.values(condMap).sort((a, b) => b.trades - a.trades);
  // ── HA_COND_FILTER END ──

  // ── EXPIRY_SEGMENT ── day-level Expiry vs Non-expiry comparison. A day
  // is "expiry day" when the traded contract's own expiry equals the entry
  // date (era-agnostic: works across the Thursday→Tuesday regime change,
  // because the SYMBOL knows its expiry — no weekday arithmetic). Hidden
  // (empty array) for strategies whose trades carry no expiry field.
  const IST_OFF = 19800;
  const _dayMap = {};
  closed.forEach((t) => {
    if (!t.entry_ts) return;
    const dk = new Date((t.entry_ts + IST_OFF) * 1000).toISOString().slice(0, 10);
    if (!_dayMap[dk]) _dayMap[dk] = { net: 0, expiries: new Set(), reasons: new Set() };
    _dayMap[dk].net += netOf(t);
    if (t.expiry) _dayMap[dk].expiries.add(String(t.expiry).slice(0, 10));
    if (t.exit_reason) _dayMap[dk].reasons.add(t.exit_reason);
  });
  const _hasExp = Object.values(_dayMap).some((d) => d.expiries.size);
  let expirySegment = [];
  if (_hasExp) {
    const _seg = (name, keys) => {
      const nets = keys.map((k) => _dayMap[k].net);
      const wins2 = nets.filter((n) => n > 0).length;
      return {
        name, days: keys.length,
        dayWinRate: keys.length ? (100 * wins2) / keys.length : 0,
        net: nets.reduce((a, b) => a + b, 0),
        avgDay: keys.length ? nets.reduce((a, b) => a + b, 0) / keys.length : 0,
        avgWinDay: wins2 ? nets.filter((n) => n > 0).reduce((a, b) => a + b, 0) / wins2 : 0,
        avgLossDay: (keys.length - wins2) ? nets.filter((n) => n <= 0).reduce((a, b) => a + b, 0) / (keys.length - wins2) : 0,
        mtmSlDays: keys.filter((k) => _dayMap[k].reasons.has("MTM_SL")).length,
        ivSlDays: keys.filter((k) => _dayMap[k].reasons.has("IV_SL")).length,
        bestDay: nets.length ? Math.max(...nets) : 0,
        worstDay: nets.length ? Math.min(...nets) : 0,
      };
    };
    const eKeys = Object.keys(_dayMap).filter((k) => _dayMap[k].expiries.has(k));
    const nKeys = Object.keys(_dayMap).filter((k) => _dayMap[k].expiries.size && !_dayMap[k].expiries.has(k));
    expirySegment = [_seg("Expiry day", eKeys), _seg("Non-expiry", nKeys)];
  }
  // ── EXPIRY_SEGMENT END ──

  return {
    totalTrades: closed.length, wins, losses, winRate, totalPnL,
    bestWinStreak: bestW, bestLossStreak: bestL, maxDrawdown: maxDD,
    equityCurve,
    profitFactor, expectancy, winLossRatio, avgWinX, avgLossX,
    largestWin, largestLoss, returnToDD,
    avgHold, medHold, avgHoldWin, avgHoldLoss, exitReasons, expirySegment,
    entryConditions,
    dayBreakdown: makeBreakdowns((t) => t.entry_ts ? DAY_NAMES[new Date(t.entry_ts * 1000).getDay()] : "Unknown"),
    // ── BT_DTE_BREAKDOWN_20260911 ── calendar days from ENTRY date (IST) to
    // the traded contract's OWN expiry; era-agnostic (Thu→Tue regime), rows
    // ordered 0DTE upward, "Unknown" last.
    // ── BT_DTE_SESSIONS_20260911 ── `dte` = TRADING SESSIONS to expiry,
    // attached server-side from the corpus calendar (GET /runs/{id});
    // the calendar-day computation from BT_DTE_BREAKDOWN is retired.
    dteBreakdown: makeBreakdowns((t) => {
      const d = Number(t.dte);
      return t.dte != null && Number.isFinite(d) && d >= 0 ? `${d}DTE` : "Unknown";
    }).sort((a, b) => {
      const ka = a.name === "Unknown" ? 1e9 : parseInt(a.name, 10);
      const kb = b.name === "Unknown" ? 1e9 : parseInt(b.name, 10);
      return ka - kb;
    }),
    instrBreakdown: makeBreakdowns((t) => extractInstrument(t.tradingsymbol)),
    sideBreakdown: makeBreakdowns((t) => extractSide(t.tradingsymbol)),
    daily: aggregateByPeriod(closed, "daily"),
    weekly: aggregateByPeriod(closed, "weekly"),
    monthly: aggregateByPeriod(closed, "monthly"),
    yearly: aggregateByPeriod(closed, "yearly"),   // ── YEARLY ──
  };
}

/* ── RUN_PARAMS_DISPLAY BEGIN ── flatten a run's config into [label, value]
   pairs for the results header. Union of all strategy config shapes (V1/V3/
   V5/HA_V1/HA_SELL); only SET params render (0 = disabled = hidden,
   matching runner semantics), so each strategy shows exactly its own knobs. */
export function describeConfig(cfg) {
  if (!cfg) return [];
  const out = [];
  const add = (label, v) => { if (v !== undefined && v !== null && v !== "") out.push([label, String(v)]); };
  // ── LOT_COMP_20260924 / LOT_COMP_ECHO_20260930 ── compounding first, as
  // separate chips (one long chip was unreadable next to the strategy's own)
  {
    const lc = lotCompOf(cfg);
    if (lc) {
      add("Sizing", lc.mode === "equity"
        ? `equity ₹${fmtL(lc.cpl)}L/lot · from ${lc.base ?? "?"}L`
        : `+${lc.add}L every ${lc.step}mo · from ${lc.base ?? "?"}L`);
      if (lc.max) add("Max lots", lc.max);
      if (lc.ddLimit) add("DD guard", lc.ddMode === "proportional"
        ? `≤${lc.ddLimit}% · proportional`
        : `≤${lc.ddLimit}% · drop to base · release ${lc.ddRelease === 100 ? "new high" : `${lc.ddRelease}%`}`);
      if (!lc.scaleRs) add("₹ knobs", "fixed");
      if (lc.taxPct) add("Tax", `${lc.taxPct}% per FY`);
    }
  }
  // ── IC_V1 ──
  // ── VAP_V1 ── (vwap + v1 is unique to VAP_V1 configs)
  if (cfg.vwap && cfg.v1) {
    add("Mode", cfg.mode === "SELL" ? "SELL opposite + hedge" : "BUY signal side");
    add("Signal", `VWAP <${cfg.signal_premium_max}${Number(cfg.min_premium) > 0 ? ` ≥${cfg.min_premium}` : ""} @${cfg.selection_time}`);
    if (Number(cfg.vwap_buffer_pct) > 0) add("Buffer", `${cfg.vwap_buffer_pct}%`);
    if (Number(cfg.ema_period) > 0) add("EMA", `${cfg.ema_period}@${cfg.ema_basis_minutes || 1}m`);   // ── ENTRY_FILTERS_20260820 ──
    if (Number(cfg.vol_mult) > 0) add("Vol", `${cfg.vol_mult}× last ${cfg.vol_lookback || 12}`);
    add("Sides", cfg.allow_both_sides === false ? "One slot" : "CE+PE");
    if (cfg.require_arm_first) add("Arm first", "ON");
    add("SL", cfg.sl_mode === "ATR" ? `ATR${cfg.atr_period}×${cfg.atr_mult}` : `${cfg.sl_pct}%`);
    if (Number(cfg.max_sl_pct) > 0) add("SL cap", `${cfg.max_sl_pct}%`);
    if (Number(cfg.sl_grace_min) > 0) add("SL grace", `${cfg.sl_grace_min}m${Number(cfg.sl_grace_disaster_pct) > 0 ? ` / dis ${cfg.sl_grace_disaster_pct}%` : ""}`);   // ── SL_GRACE_20260820 ──
    add("TP", cfg.tp_mode === "RR" ? `RR ${cfg.rr}` : `${cfg.tp_pct}%`);
    if (cfg.mode === "SELL") add("Short", `<${(cfg.v1.main || {}).premium_max} ${(cfg.v1.main || {}).lots}L`);
    else add("Buy", `${(cfg.v1.main || {}).lots}L`);
    if (cfg.mode === "SELL") add("Hedge", `<${(cfg.v1.hedge || {}).premium_max} ${(cfg.v1.hedge || {}).lots}L`);
    if (cfg.mode === "SELL" && cfg.wing_mode && cfg.wing_mode !== "synthetic") add("Wing", cfg.wing_mode === "skip" ? "Skip" : "RealFB");
    if (Number(cfg.v1.max_trades_per_day)) add("Cap/leg", cfg.v1.max_trades_per_day);
    if (cfg.session_start && cfg.session_end) add("Entries", `${cfg.session_start}–${cfg.session_end}`);
    if (cfg.exit_time) add("EOD", cfg.exit_time);
    return out;
  }
  // ── TMA_V2 ── (ema4 + s1 is unique to TMA_V2 configs)
  if (cfg.ema4 && cfg.s1) {
    add("Mode", cfg.mode === "SELL" ? "SELL (spread)" : "BUY");
    if (cfg.xover_exit_enabled === false) add("Xover exit", "OFF");   // ── XOVER_TOGGLE ── ON is the default, only OFF is worth a chip
    // ── 2026-CHOP ── non-default knobs only (defaults render nothing)
    if (cfg.xover_exit_enabled !== false && Number(cfg.xover_exit_ref) && Number(cfg.xover_exit_ref) !== 89) add("Xover ref", `EMA${Number(cfg.xover_exit_ref)}`);   // ── EXIT_REF_CUSTOM ── any non-default period
    if (Number(cfg.min_extension_pct) > 0) add("Min ext", `${cfg.min_extension_pct}%`);   // ── EXT_BAND ──
    if (Number(cfg.max_extension_pct) > 0) add("Max ext", `${cfg.max_extension_pct}%`);
    if (cfg.ema144_slope_gate) add("144 slope", "ON");
    if (Number(cfg.sl_streak_count) > 0) add("SL brake", `${cfg.sl_streak_count}SL/${cfg.sl_streak_cooldown_days || 5}d`);   // ── SL_STREAK_COOLDOWN ──
    if (dteMultChip(cfg)) add("DTE lots", dteMultChip(cfg));   // ── TMA2_DTE_LOTS_20260922 ──
    if (Number(cfg.max_loss_per_trade) > 0) add("Cap/trade", `₹${Number(cfg.max_loss_per_trade) >= 1000 ? (cfg.max_loss_per_trade / 1000) + "k" : cfg.max_loss_per_trade}`);   // ── MAX_LOSS_PER_TRADE ──
    if (cfg.entry_fill === "NEXT_OPEN") add("Entry fill", "next open");   // ── TMA2_ENTRY_FILL_20261109 ──
    if (Number(cfg.entry_slip_pts) > 0 || Number(cfg.entry_slip_pct) > 0) add("Entry slip", [Number(cfg.entry_slip_pts) > 0 ? `${cfg.entry_slip_pts}p` : null, Number(cfg.entry_slip_pct) > 0 ? `${cfg.entry_slip_pct}%` : null].filter(Boolean).join("+"));   // ── TMA2_ENTRY_SLIP_20261109 ──
    if (cfg.trade_mode === "POSITIONAL") add("Hold", "Positional");   // ── POSITIONAL ──
    if (cfg.cut_neg_mtm_eod) add("EOD", "Cut losers");   // ── NEG_MTM_EOD_CUT ──
    const mn = cfg.s1.main || {}, hd = cfg.s1.hedge || {};
    { const sym = (x) => x === "PTS" ? "p" : x === "ABS" ? "@" : "%";   // ── SLTP_UNITS ──
      add(cfg.mode === "SELL" ? "Sell" : "Buy", `<${mn.premium_max} ${mn.lots}L SL${sym(mn.sl_unit) === "@" ? "@" + mn.sl_pct : mn.sl_pct + sym(mn.sl_unit)} TP${sym(mn.tp_unit) === "@" ? "@" + mn.tp_pct : mn.tp_pct + sym(mn.tp_unit)}`); }
    if (cfg.mode === "SELL") add("Hedge", `<${hd.premium_max} ${hd.lots}L`);
    if (cfg.mode === "SELL" && cfg.wing_mode && cfg.wing_mode !== "synthetic") add("Wing", cfg.wing_mode === "skip" ? "Skip" : "RealFB");
    if (Number(cfg.s1.max_trades_per_day)) add("Cap", cfg.s1.max_trades_per_day);
    if (cfg.session_start && cfg.session_end) add("Sess", `${cfg.session_start}–${cfg.session_end}`);
    if (cfg.exit_time) add("EOD", cfg.exit_time);
    return out;
  }
  // ── TMA_V1 ── (ema + c1/c2 is unique to TMA configs)
  if (cfg.ema && cfg.c1) {
    if (cfg.trade_mode === "POSITIONAL") add("Hold", "Positional");   // ── POSITIONAL ──
    if (Number(cfg.warmup_days) > 0) add("Warmup", `${cfg.warmup_days} sessions`);   // ── TMA1_WARMUP_CFG ──
    if (cfg.cut_neg_mtm_eod) add("EOD", "Cut losers");   // ── NEG_MTM_EOD_CUT ──
    if (cfg.c1.sell) {   // ── SPREAD_V2 ── new shape
      const sl = cfg.c1.sell, bl = cfg.c1.buy || {};
      { const sym = (x, lg) => !x ? lg : x === "PTS" ? "p" : x === "ABS" ? "@" : "%";
        const lg = sl.sl_tp_unit === "PTS" ? "p" : "%";
        add("Sell", `<${sl.premium_max} ${sl.lots}L SL${sym(sl.sl_unit, lg) === "@" ? "@" + sl.sl_pct : sl.sl_pct + sym(sl.sl_unit, lg)} TP${sym(sl.tp_unit, lg) === "@" ? "@" + sl.tp_pct : sl.tp_pct + sym(sl.tp_unit, lg)}`); }
      add("Hedge", `<${bl.premium_max} ${bl.lots}L`);
      if (cfg.wing_mode && cfg.wing_mode !== "synthetic") add("Wing", cfg.wing_mode === "skip" ? "Skip" : "RealFB");
      if (Number(cfg.c1.max_trades_per_day)) add("Cap", cfg.c1.max_trades_per_day);
    } else if (cfg.c2) {  // legacy v1 runs still render
      [["C1", cfg.c1], ["C2", cfg.c2]].forEach(([id, c]) => {
        if (c && Number(c.lots) > 0) add(id, `<${c.premium_max} ${c.lots}L SL${c.sl_pct}% TP${c.tp_pct}%`);
      });
    }
    if (cfg.session_start && cfg.session_end) add("Sess", `${cfg.session_start}–${cfg.session_end}`);
    if (cfg.exit_time) add("EOD", cfg.exit_time);
    return out;
  }
  // ── EMC_V1_20261011 ── (sel_prem_min + ema_slow is unique to EMC configs)
  if (cfg.sel_prem_min != null && cfg.ema_slow != null) {
    const f = cfg.ema_fast || 9, s = cfg.ema_slow || 21;
    add("Signal", `${cfg.spot_tf || 5}m spot EMA${f}/${s} cross (candle close)`);
    if ((cfg.direction || "BOTH") !== "BOTH") add("Direction", cfg.direction);
    add("Selection", `₹${cfg.sel_prem_min}–₹${cfg.sel_prem_max}, ${cfg.sel_pick === "lowest" ? "lowest" : "highest"} premium, weekly`);
    add("Trigger", `option ${cfg.opt_tf || 5}m EMA${f}/${s} ${cfg.opt_check === "bar_close" ? "on option candle close" : "intrabar"}${Number(cfg.opt_min_bars) > 0 ? ` (≥${cfg.opt_min_bars} bars)` : ""}`);
    add("Fill", cfg.fill_mode === "close" ? "trigger 1m close" : "next 1m open");
    add("Stop", Number(cfg.sl_pts) > 0 ? `−${cfg.sl_pts} pts` : "off");
    add("Target", Number(cfg.tp_pts) > 0 ? `+${cfg.tp_pts} pts` : "off");
    if (cfg.trail_on) add("Trail", `${cfg.trail_gap_pts} pts below peak once +${cfg.trail_trigger_pts}`);
    add("Spot-cross exit", cfg.xover_exit === false ? "OFF" : "ON");
    if (cfg.first_candle_cross === false) add("Gap crosses", "ignored");   // ── EMC_V1_FIX1_20261011 ──
    if (cfg.arm_skip_from && cfg.arm_skip_to) add("No arming", `${cfg.arm_skip_from}–${cfg.arm_skip_to}${cfg.blackout_no_entry ? ", no entries" : ""}`);   // ── EMC_V1_BLACKOUT_20261011 ── ── EMC_E_SEAL_20261212 ──
    if (Number(cfg.arm_hyst_pct) > 0) add("Arm delay", `${cfg.arm_hyst_pct}% of EMA slow`);   // ── EMC_E_SEAL_20261212 ──
    if (cfg.rearm_after_tp) add("After TP", "re-arm same side");
    if (Number(cfg.expiry_sl_pts) > 0 || cfg.expiry_entry_cutoff) add("Expiry day", `${Number(cfg.expiry_sl_pts) > 0 ? `SL −${cfg.expiry_sl_pts}` : ""}${Number(cfg.expiry_sl_pts) > 0 && cfg.expiry_entry_cutoff ? ", " : ""}${cfg.expiry_entry_cutoff ? `no entries ≥${cfg.expiry_entry_cutoff}` : ""}`);
    if (cfg.carry_overnight) add("Carry", "overnight · EOD exit on expiry day only");   // ── EMC_CARRY_20261012 ──
    if (cfg.leg_action === "SELL") add("Leg", cfg.hedge_enabled ? `SELL + wing ≤₹${cfg.hedge_max_premium}${cfg.hedge_synth_enabled === false ? " (real only)" : ""}` : "SELL (naked)");   // ── EMC_SELL_20261012 ──
    add("Entries", `one at a time, none ≥${cfg.entry_cutoff || "14:30"}${Number(cfg.max_trades_per_day) > 0 ? `, ≤${cfg.max_trades_per_day}/day` : ""}${Number(cfg.max_losses_per_day) > 0 ? `, stop after ${cfg.max_losses_per_day} losers` : ""}`);
    if (cfg.eod_square_off) add("EOD", cfg.eod_square_off);
    if (cfg.lots) add("Lots", cfg.lots);
    if (cfg.skip_expiry_day) add("Expiry", "skipped");
    if (dteMultChip(cfg)) add("DTE lots", dteMultChip(cfg));
    return out;
  }
  // ── STFC_OPT_20260913 ── (st_len + st_mult is unique to STFC configs)
  if (cfg.st_len != null && cfg.st_mult != null) {
    add("Signal", `SuperTrend(${cfg.st_len},${cfg.st_mult}) flip-confirm on ${cfg.timeframe_minutes || 3}m spot`);
    if ((cfg.direction || "BOTH") !== "BOTH") add("Direction", cfg.direction);
    add("Contract", `${Number(cfg.strike_offset) === 0 ? "ATM" : `ATM${Number(cfg.strike_offset) > 0 ? "+" : ""}${cfg.strike_offset}`} weekly BUY`);
    if (Number(cfg.premium_max) > 0 || Number(cfg.premium_min) > 0) add("Band", `₹${cfg.premium_min || 0}–₹${cfg.premium_max || "∞"}`);
    const spotB = cfg.exit_basis === "spot";   // ── STFC_SPOT_20260913 ── absent = legacy premium basis
    add("Exit basis", spotB ? `spot (${cfg.spot_sl_trigger === "close" ? "1m close → next open" : `touch; SL@${cfg.spot_sl_fill || "low"}, TP@${cfg.spot_tp_fill || "close"}`})` : "premium");
    add("Stop", (cfg.sl_mode || "off") === "off" ? "off" : (cfg.sl_mode === "pct" ? `−${cfg.sl_value}% of entry ${spotB ? "spot" : "premium"}` : (spotB ? `−${cfg.sl_value} pts` : `−₹${cfg.sl_value}`)));
    add("Target", (cfg.tp_mode || "off") === "off" ? "off" : (cfg.tp_mode === "pct" ? `+${cfg.tp_value}% of entry ${spotB ? "spot" : "premium"}` : (spotB ? `+${cfg.tp_value} pts` : `+₹${cfg.tp_value}`)));
    add("Time exit", cfg.exit_mode === "minutes" ? `${cfg.hold_minutes} min after entry` : "trade candle close");
    add("Entries", `${Number(cfg.max_trades_per_day) > 0 ? `≤${cfg.max_trades_per_day}/day, ` : ""}one at a time, none ≥${cfg.entry_block_time || "15:00"}`);
    if (cfg.eod_square_off) add("EOD", cfg.eod_square_off);
    if (cfg.lots) add("Lots", cfg.lots);
    if (cfg.skip_expiry_day) add("Expiry", "skipped");
    return out;
  }
  // ── FVG_V1_20260916 ── (disp_atr + gap_min_atr is unique to FVG configs)
  if (cfg.disp_atr != null && cfg.gap_min_atr != null) {
    if ((cfg.entry_mode || "fvg") !== "fvg") add("CONTROL", `${cfg.entry_mode}: fixed ${cfg.fixed_entry_time || "10:00"} entry, ${cfg.fixed_sl_pts || 30}-pt stop (no setup)`);
    add("Signal", `${cfg.tf || 5}m FVG${cfg.trade_ifvg === false ? "" : "+IFVG"} retest · disp ≥${cfg.disp_atr} ATR${cfg.atr_len || 14}${Number(cfg.gap_min_atr) > 0 ? `, gap ≥${cfg.gap_min_atr} ATR` : ""}${cfg.fib_gate ? ` · fib ${cfg.fib_lo || 0.382}–${cfg.fib_hi || 0.786}` : ""}`);
    if ((cfg.direction || "CE") !== "BOTH") add("Direction", cfg.direction || "CE");
    add("Contract", `${Number(cfg.strike_offset) === 0 ? "ATM" : `ATM${Number(cfg.strike_offset) > 0 ? "+" : ""}${cfg.strike_offset}`} weekly BUY`);
    if (Number(cfg.premium_max) > 0 || Number(cfg.premium_min) > 0) add("Band", `₹${cfg.premium_min || 0}–₹${cfg.premium_max || "∞"}`);
    add("Stop", `structural (band ∓ ${cfg.sl_buf_atr ?? 0.1} ATR), floor ${cfg.sl_min_pts ?? 15} pt, cap ${cfg.sl_max_atr ?? 3} ATR · ${(cfg.sl_trigger || "close") === "close" ? "1m close → next open" : `touch, fills @ option ${cfg.sl_fill || "low"}`}`);
    add("Target", (cfg.tp_mode || "off") === "off" ? "off" : cfg.tp_mode === "fib" ? `impulse extreme (fib 1.0), else ${cfg.tp_rr}R` : `${cfg.tp_rr}R on spot`);
    if (Number(cfg.be_rr) > 0) add("Breakeven", `at +${cfg.be_rr}R`);
    add("Time exit", `${cfg.hold_max || 60} min after entry`);
    add("Entries", `${cfg.entry_from || "09:30"}–${cfg.entry_until || "11:00"}, ${Number(cfg.max_trades_per_day) > 0 ? `≤${cfg.max_trades_per_day}/day, ` : ""}one at a time`);
    if (Number(cfg.dte_min) > 0 || (cfg.dte_max != null && Number(cfg.dte_max) < 99)) add("DTE", `${cfg.dte_min || 0}–${cfg.dte_max}`);
    if (cfg.eod_square_off) add("EOD", cfg.eod_square_off);
    if (cfg.lots) add("Lots", cfg.lots);
    if (cfg.skip_expiry_day) add("Expiry", "skipped");
    if (dteMultChip(cfg)) add("DTE lots", dteMultChip(cfg));
    return out;
  }
  // ── ORB_V1_UI_20260903 ── (orb_minutes + both_side_policy is unique to
  // ORB configs; must be tested BEFORE ORV's orb_minutes+atr_pct and
  // CBO's both_side_policy+breakout_buffer_pts, which ORB shapes also match)
  if (cfg.orb_minutes != null && cfg.both_side_policy != null) {
    add("Signal", `ORB ${cfg.orb_minutes}m breakout (static)`);
    add("Trigger", cfg.trigger_source === "close" ? "sub-bar CLOSE through" : "touch/cross (intrabar)");
    if (Number(cfg.breakout_buffer_pts) > 0) add("Buffer", `${cfg.breakout_buffer_pts}pt`);
    if ((cfg.direction || "BOTH") !== "BOTH") add("Direction", cfg.direction);
    if (Number(cfg.atr_pct) > 0) add("Day gate", `range > ${cfg.atr_pct}% ATR${cfg.atr_period || 14}${cfg.atr_method === "sma" ? " (sma)" : ""}`);
    if (Number(cfg.min_orb_range_pts) > 0) add("Min range", cfg.min_orb_range_mode === "pct" ? `${cfg.min_orb_range_pts}% of 09:15 open` : `${cfg.min_orb_range_pts}pt`);   // ── ORB_PCT_20260903 ──
    add("Premium", `₹${cfg.premium_min}–₹${cfg.premium_max}`);
    add("Target", cfg.target_mode === "pct" ? `+${cfg.target_value}% of entry` : `+₹${cfg.target_value}`);
    add("Spot SL", cfg.spot_sl_mode === "points" ? (cfg.sl_dist_mode === "pct" ? `${cfg.sl_points}% of entry spot` : `${cfg.sl_points} pts`) : "opposite ORB edge");   // ── ORB_PCT_20260903 ──
    if (cfg.spot_stop_fill === "close") add("SL fill", "minute close (legacy — flatters wick stops)");
    if (cfg.spot_sl_trigger === "close") add("SL trigger", "1m close (wick-immune, sells next open)");
    if ((cfg.sl_prem_mode || "off") !== "off") add("Prem SL", cfg.sl_prem_mode === "pct" ? `−${cfg.sl_prem_value}%` : `−₹${cfg.sl_prem_value}`);
    add("Entries", `≤${cfg.max_trades_per_day ?? 2}/day ≤${cfg.max_trades_per_side ?? 1}/side, none ≥${cfg.entry_block_time || "14:30"}`);
    if (cfg.eod_square_off) add("EOD", cfg.eod_square_off);
    if (cfg.lots) add("Lots", cfg.lots);
    if (cfg.skip_expiry_day) add("Expiry", "skipped");
    return out;
  }
  // ── ORV_V1_UI_20260903 ── (orb_minutes + atr_pct is unique to ORV configs)
  if (cfg.orb_minutes != null && cfg.atr_pct != null) {
    add("ORB", `${cfg.orb_minutes}m @ ${cfg.timeframe_minutes || 5}m bars`);
    add("Filter", `range > ${cfg.atr_pct}% of ATR${cfg.atr_period || 14}${cfg.atr_method === "sma" ? " (sma)" : ""}`);
    add("Patterns", [cfg.hammer_on !== false ? "hammer/star" : null, cfg.engulf_on !== false ? "engulfing" : null].filter(Boolean).join(" + ") || "none");
    add("Target", cfg.target_mode === "custom" ? `±${cfg.target_points} spot pts` : (cfg.target_mode || "T1"));
    add("SL", `${cfg.sl_points} spot pts`);
    if (cfg.disarm_on_reentry === false) add("Disarm", "off");
    if (cfg.skip_if_past_target === false) add("Past-target", "trade anyway");
    add("Entries", `≤${cfg.max_trades_per_day ?? 2}/day ≤${cfg.max_trades_per_side ?? 1}/side, none ≥${cfg.entry_block_time || "14:30"}`);
    add("Premium", `nearest-below ₹${cfg.premium_max}${Number(cfg.premium_min) > 0 ? ` (≥₹${cfg.premium_min})` : ""}`);
    if (cfg.eod_square_off) add("EOD", cfg.eod_square_off);
    if (cfg.lots) add("Lots", cfg.lots);
    if (cfg.skip_expiry_day) add("Expiry", "skipped");
    if (dteMultChip(cfg)) add("DTE lots", dteMultChip(cfg));   // ── DTE_LOT_MULT_20260911 ──
    return out;
  }
  // ── BRK_V1_UI_20260830 ── (select_below + break_above is unique to BRK configs)
  if (cfg.select_below != null && cfg.break_above != null) {
    add("Select", `nearest-below ₹${cfg.select_below} @${cfg.select_time || "09:25"}${Number(cfg.select_min) > 0 ? ` (≥₹${cfg.select_min})` : ""}`);
    add("Break", `close ≥ ₹${cfg.break_above}${Number(cfg.sustain_candles) > 1 ? ` ×${cfg.sustain_candles}` : ""}`);
    add("Window", `${cfg.entry_first || "09:30"}–${cfg.entry_last || "09:35"}`);
    if (cfg.both_policy && cfg.both_policy !== "first") add("Both", cfg.both_policy);
    add("SL / TP", `−₹${cfg.sl_pts} / ${Number(cfg.tp_pts) > 0 ? `+₹${cfg.tp_pts}` : "no target"}`);   // ── BRK_V1_RATCHET_20260831 ──
    if (cfg.trail_mode === "ratchet" && Number(cfg.trail_gap) > 0) add("Trail", `ratchet −₹${cfg.trail_gap}${Number(cfg.trail_trigger_pts) > 0 ? ` after +₹${cfg.trail_trigger_pts}` : ""}`);
    else if (Number(cfg.trail_trigger_pts) > 0) add("Trail", `@+₹${cfg.trail_trigger_pts} → entry${Number(cfg.trail_lock_pts) > 0 ? `+₹${cfg.trail_lock_pts}` : ""}`);
    if (Number(cfg.time_stop_min) > 0) add("Time stop", `+₹${cfg.time_stop_need_pts} by ${cfg.time_stop_min}m`);   // ── BRK_V1_TIMESTOP_20260831 ──
    if (cfg.fallback_enabled) add("Fallback", `best mover${Number(cfg.fallback_min_pts) > 0 ? ` ≥+₹${cfg.fallback_min_pts}` : ""}`);   // ── BRK_V1_FALLBACK_20260831 ──
    if (dteMultChip(cfg)) add("DTE lots", dteMultChip(cfg));   // ── DTE_LOT_MULT_20260911 ──
    if (cfg.s2_enabled) add("Session 2", `${cfg.s2_select_time || "10:25"}→${cfg.s2_entry_first || "10:30"}–${cfg.s2_entry_last || "10:30"}${cfg.s2_only_if_flat === false ? " ∥" : ""}${cfg.s2_only_if_loss ? " if-loss" : ""}`);   // ── BRK_V1_S2_20260831 ──
    if (cfg.eod_square_off) add("EOD", cfg.eod_square_off);
    if (cfg.lots) add("Lots", cfg.lots);
    if (cfg.skip_expiry_day) add("Expiry", "skipped");
    return out;
  }
  // ── CBO_V1_UI_20260829 ── (both_side_policy is unique to CBO configs)
  if (cfg.both_side_policy != null && cfg.breakout_buffer_pts != null) {
    add("Signal", `prev-${cfg.timeframe_minutes || 5}m-candle breakout`);
    add("Trigger", cfg.trigger_source === "tf_close" ? "tf-candle CLOSE through" : cfg.trigger_source === "close" ? "sub-bar CLOSE through" : "touch/cross (intrabar)");   // ── CBO_TF_CLOSE_20260830 ──
    if (Number(cfg.breakout_buffer_pts) > 0) add("Buffer", `${cfg.breakout_buffer_pts}pt`);
    if (Number(cfg.min_ref_range_pts) > 0) add("MinRef", `${cfg.min_ref_range_pts}pt`);
    add("Leg", cfg.leg_action === "SELL" ? "option SELLING (opposite side)" : "option buying");
    add("Direction", cfg.direction || "BOTH");
    if (cfg.option_premium) add("Premium", `${cfg.option_premium.min}–${cfg.option_premium.max}`);
    if (cfg.lots) add("Lots", cfg.lots);
    add("Target", cfg.target_mode === "pct" ? `${cfg.target_value}% of entry` : `₹${cfg.target_value}`);
    add("SL", cfg.sl_prem_mode && cfg.sl_prem_mode !== "off"
      ? `prev-candle spot + prem ${cfg.sl_prem_mode === "pct" ? `${cfg.sl_prem_value}%` : `₹${cfg.sl_prem_value}`} (tighter wins)`
      : "prev-candle spot level");   // ── CBO_PREM_SL_UI_20260830 ──
    if (Number(cfg.tp_fill_through_pts) > 0) add("TP fill", `through ≥${cfg.tp_fill_through_pts}pt`);   // ── CBO_D10_FILTERS_UI_20260830 ──
    if (cfg.vwap_filter && cfg.vwap_filter.enabled) add("VWAP", `${cfg.vwap_filter.invert ? "INVERTED " : ""}≥${cfg.vwap_filter.min_pts}pt`);
    if (cfg.ema_gate && cfg.ema_gate.enabled) add("EMA gate", `${cfg.ema_gate.invert ? "INVERTED " : ""}${cfg.ema_gate.period}/${cfg.ema_gate.slope_window} ≥${cfg.ema_gate.min_slope}`);
    add("Ambiguous", cfg.both_side_policy === "pessimistic" ? "forced LOSS" : cfg.both_side_policy);
    if (cfg.session_start && cfg.session_end) add("Sess", `${cfg.session_start}–${cfg.session_end}`);
    if (cfg.eod_square_off) add("EOD", cfg.eod_square_off);
    if (Number(cfg.max_trades_per_day) > 0) add("MaxDay", cfg.max_trades_per_day);
    if (Number(cfg.mtm_loss_cap) > 0) add("MTM loss", `₹${cfg.mtm_loss_cap}`);
    if (Number(cfg.mtm_profit_cap) > 0) add("MTM profit", `₹${cfg.mtm_profit_cap}`);
    if (Number(cfg.monthly_loss_breaker) > 0) add("Month breaker", `−₹${cfg.monthly_loss_breaker}`);   // ── CBO_MONTH_BREAKER_UI_20260830 ──
    if (Number(cfg.monthly_profit_lock) > 0) add("Month lock", `+₹${cfg.monthly_profit_lock}`);
    if (cfg.atm_skew_filter && cfg.atm_skew_filter.enabled) {
      add("ATM skew", `${cfg.atm_skew_filter.parity_adjust ? "parity-adj" : "raw"}${cfg.atm_skew_filter.invert ? " INVERTED" : ""} ≥${cfg.atm_skew_filter.min_diff_pts}`);
    }
    if (cfg.skip_expiry_day) add("Expiry", "skipped");
    return out;
  }
  // ── VET_V1 ── (trend_len + range_len is unique to VET configs)
  if (cfg.trend_len != null && cfg.range_len != null) {
    add("Signal", `EMA${cfg.ema_fast1}/${cfg.ema_fast2} · SMA${cfg.trend_len} ± ATR${cfg.trend_len}×${cfg.range_len}`);
    if (cfg.timeframe_minutes) add("TF", `${cfg.timeframe_minutes}m`);
    add("Leg", cfg.leg_action === "SELL" ? "option SELLING" : "option buying");
    if (cfg.leg_action === "SELL") add("Hedge", cfg.hedge_enabled ? `wing ≤₹${cfg.hedge_max_premium}` : "NAKED");
    add("Direction", cfg.direction || "BOTH");
    if (cfg.underlying && cfg.underlying !== "NIFTY") add("Underlying", cfg.underlying);
    if (Number(cfg.lot_size) > 0) add("Lot", cfg.lot_size);
    if (cfg.lots) add("Lots", cfg.lots);
    if (dteMultChip(cfg)) add("DTE lots", dteMultChip(cfg));   // ── VET_DTE_LOTS_20261005 ──
    add("Strike", cfg.strike_selection === "premium"
      ? `highest ≤${cfg.premium_max}`
      : `ATM${Number(cfg.atm_offset) > 0 ? `+${cfg.atm_offset}` : (Number(cfg.atm_offset) < 0 ? cfg.atm_offset : "")}`);
    if (cfg.strike_selection !== "premium" && (Number(cfg.premium_min) > 0 || Number(cfg.premium_max) > 0)) {
      add("Premium veto", `${Number(cfg.premium_min) > 0 ? `≥${cfg.premium_min}` : ""}${Number(cfg.premium_min) > 0 && Number(cfg.premium_max) > 0 ? " " : ""}${Number(cfg.premium_max) > 0 ? `≤${cfg.premium_max}` : ""}`);
    }
    if (Number(cfg.atm_offset_pct) !== 0) add("Offset", `${cfg.atm_offset_pct}% of spot`);
    if (Number(cfg.premium_pct_min) > 0 || Number(cfg.premium_pct_max) > 0) add("Premium band", `${Number(cfg.premium_pct_min) > 0 ? `≥${cfg.premium_pct_min}%` : ""}${Number(cfg.premium_pct_min) > 0 && Number(cfg.premium_pct_max) > 0 ? " " : ""}${Number(cfg.premium_pct_max) > 0 ? `≤${cfg.premium_pct_max}%` : ""} of spot`);
    if (Number(cfg.max_entry_dte) > 0) add("Max DTE", cfg.max_entry_dte);
    if (Number(cfg.min_entry_volume) > 0) add("Min vol", cfg.min_entry_volume);
    add("Carry", cfg.eod_square ? `squared @${cfg.exit_time}` : "overnight");
    add("Rollover", cfg.rollover_enabled ? `@${cfg.roll_time}` : "OFF (exit on expiry day)");
    if (fgWindowLabel(cfg)) add("Flip guard", `${fgWindowLabel(cfg)} (flips held)`);   // ── VET_FG_DISPLAY_20261207 ──
    if (Number(cfg.min_entry_dte) > 0) add("Min DTE", cfg.min_entry_dte);
    if (Number(cfg.sl_pct) > 0) add("SL", `${cfg.sl_pct}% of entry premium`);
    if (Number(cfg.tp_pct) > 0) add("TP", `${cfg.tp_pct}% of entry premium`);
    if (Number(cfg.max_trades_per_day) > 0) add("Cap", `${cfg.max_trades_per_day}/day`);
    if (Number(cfg.max_daily_mtm_loss) > 0) add("Daily MTM stop", `₹${Number(cfg.max_daily_mtm_loss).toLocaleString("en-IN")}/day`);
    if (Number(cfg.warmup_sessions) !== 10) add("Warmup", `${cfg.warmup_sessions} sessions`);
    if (cfg.enter_open_state_at_start === false) add("Range start", "wait for a fresh edge");
    if (cfg.reenter_after_forced_exit === false) add("After forced exit", "no re-entry");
    if (cfg.reenter_after_sltp) add("After SL/TP", "re-enter same signal");
    return out;
  }
  // ── GC_V1 ── (sl_lookback + signal_mode is unique to GC configs)
  if (cfg.sl_lookback != null && cfg.signal_mode) {
    add("Mode", cfg.mode === "SELL" ? "SELL (opp side)" : "BUY");
    if (cfg.timeframe_minutes) add("TF", `${cfg.timeframe_minutes}m`);
    if (cfg.premium_max) add("Prem<", cfg.premium_max);
    if (cfg.lots) add("Lots", cfg.lots);
    if (cfg.max_trades_per_day) add("Cap", `${cfg.max_trades_per_day}/day`);
    add("Signal", cfg.signal_mode === "first" ? "first" : "latest");
    if (Number(cfg.sl_lookback) !== 10) add("SL lookback", cfg.sl_lookback);
    if (Number(cfg.c1_range_max_pct) > 0) add("C1 gate", `≤${cfg.c1_range_max_pct}% of prev close`);   // ── GC_C1_RANGE_GATE ──
    if (Number(cfg.c1_skip_candles) > 0) add("C1 skip", `${cfg.c1_skip_candles} opening candle(s)`);   // ── GC_C1_SKIP ──
    if (Number(cfg.max_sl_pct) > 0) add("SL cap", `${cfg.max_sl_pct}% (prev-day anchors)`);   // ── GC_SL_CAP ──
    if (cfg.entry_cutoff_time) add("No entry ≥", cfg.entry_cutoff_time);   // ── GC_ENTRY_CUTOFF ──
    if (cfg.mode === "SELL" && Number(cfg.hedge_premium_max) > 0) add("Hedge", `BUY ≤₹${cfg.hedge_premium_max}`);   // ── GC_HEDGE ──
    if (Number(cfg.max_loss_per_trade) > 0) add("Trade -cap", `₹${cfg.max_loss_per_trade}`);   // ── GC_TRADE_CAPS ──
    if (Number(cfg.max_profit_per_trade) > 0) add("Trade +cap", `₹${cfg.max_profit_per_trade}`);
    if (Number(cfg.max_loss_month) > 0) add("Month -cap", `₹${cfg.max_loss_month}`);   // ── GC_MONTH_CAP ──
    if (cfg.underlying && cfg.underlying !== "NIFTY") add("Underlying", cfg.underlying);   // ── GC_STOCK_MODE ──
    if (Number(cfg.lot_size) > 0) add("Lot", cfg.lot_size);
    if (Number(cfg.min_entry_volume) > 0) add("Min vol", cfg.min_entry_volume);   // ── GC_LIQ_GATE ──
    if (Number(cfg.premium_max_pct) > 0) add("Prem<%", `${cfg.premium_max_pct}% of spot`);   // ── GC_PREM_PCT ──
    if (cfg.strike_selection === "atm") add("Strike", `ATM${Number(cfg.atm_offset) > 0 ? `+${cfg.atm_offset}` : (Number(cfg.atm_offset) < 0 ? cfg.atm_offset : "")}`);   // ── GC_ATM_SELECT ──
    if (cfg.mode === "SELL" && cfg.strike_selection === "atm") add("Hedge", Number(cfg.hedge_offset) >= 1 ? `+${cfg.hedge_offset} past sold` : "OFF");   // ── GC_HEDGE_V2 ──
    if (Number(cfg.max_profit_day) > 0) add("Day +cap", `₹${cfg.max_profit_day}`);
    if (Number(cfg.max_loss_day) > 0) add("Day -cap", `₹${cfg.max_loss_day}`);
    if (cfg.exit_time) add("EOD", cfg.exit_time);
    return out;
  }
  // ── PST ── (signal_tf is unique to PST_SELL / PST_HEDGE configs)
  if (cfg.signal_tf) {
    if (cfg.premium_max) add("Prem<", cfg.premium_max);
    if (cfg.side_mode) add("Side", cfg.side_mode);
    if (Array.isArray(cfg.allowed_levels) && cfg.allowed_levels.length) add("Levels", cfg.allowed_levels.join("+"));   // ── PST_SELL_ENTRY_FILTERS_20260828 ──
    if (cfg.skip_expiry_day) add("ExpDay", "skip");   // ── PST_SELL_ENTRY_FILTERS_20260828 ──
    if (Number(cfg.confirm_minutes) > 0) add("Confirm", `${cfg.confirm_minutes}m wait`);   // ── PST_SELL_CONFIRM_20260828 ──
    (cfg.legs || []).filter((l) => Number(l.lots) > 0 && l.spot_tg_points != null).forEach((l) => {
      add(l.id, `${l.lots}L SL${l.sl_pct}% TG${l.spot_tg_points}p`);
    });
    if (cfg.max_trades_per_day) add("Cap", `${cfg.max_trades_per_day}/day`);
    if (cfg.exit_time) add("EOD", cfg.exit_time);
    return out;
  }
  if (cfg.entry_time) add("Entry", cfg.entry_time);
  // ── IC_V2 ── carry model replaces the daily EOD chip when active
  if (cfg.exit_mode === "NEXT_OPEN") {
    add("Hold", `→ ${cfg.next_open_time || "09:16"} open`);
    add("Expiry EOD", cfg.expiry_exit_time || "15:28");
    if (cfg.adjust_on_sl) {
      const a1 = (cfg.adjust || {}).L1 || {};
      const a2 = (cfg.adjust || {}).L2 || {};
      const fmtA = (a) => a && a.enabled
        ? `<${a.premium_max} ${a.lots}L SL${a.sl_val}${a.sl_mode === "pts" ? "p" : "%"}${a.tp_val ? ` TP${a.tp_val}${a.tp_mode === "pts" ? "p" : "%"}` : ""}${Number(a.trail_pct) > 0 ? ` trail ${a.trail_arm}/${a.trail_pct}%` : ""}`   // ── IC4_ED2_20261213 ──
        : "off";
      add("Adj+" + (cfg.adjust_delay_s ?? 60) + "s", `CE ${fmtA(a1)} · PE ${fmtA(a2)}`);
      if (cfg.adjust_only) add("Exec", "ADJ-only");
      if (cfg.adjust_fill) add("ADJ fill", cfg.adjust_fill === "close" ? "minute close (older runs)" : "minute open (live)");   // ── IC_ADJ_FILL_OPEN_20261101 ──
      if (cfg.expiry_day_contract === "next") add("Expiry day", "next week's contract, carried");   // ── IC2_EXPIRY_NEXT_20261103 ──
    }
    if (cfg.hedge_close_when_flat) add("Hedges", "sold when flat");   // ── IC2_HEDGE_FLAT_20261117 ──
    // ── IC4_ICEFIELD_20261211 ──
    if (Number(cfg.adjust_open_drop_pct) > 0) add("No adj if open", `down > ${cfg.adjust_open_drop_pct}%`);
    if (cfg.second_condor && cfg.second_condor.enabled) add("2nd condor", `+${cfg.second_condor.delay_min ?? 30}m ≤ ${cfg.second_condor.cutoff || "14:00"}`);
    if (cfg.rsi_hold && cfg.rsi_hold.enabled) add("RSI hold", `${cfg.rsi_hold.rsi_level ?? 70} · back ${cfg.rsi_hold.backstop_pct ?? 55}% · ${cfg.rsi_hold.from_time || "09:30"}`);
  } else if (cfg.exit_time) add("EOD", cfg.exit_time);
  // ── TSG_V1 ── combined-MTM target + skews (keys unique to TSG configs)
  if (Number(cfg.mtm_target) > 0) add("MTM target", `₹${cfg.mtm_target}`);
  if (cfg.mtm_sl_per_lot != null && cfg.mtm_sl_per_lot !== "") { if (Number(cfg.mtm_sl_per_lot) > 0) add("MTM SL", `-₹${cfg.mtm_sl_per_lot}/lot${cfg.mtm_sl_basis ? (cfg.mtm_sl_basis === "POSITION" ? " ·pos" : " ·day") : ""}`); }   // ── TSG_SL_PER_LOT_20261015 ──
  else if (Number(cfg.mtm_sl) > 0) add("MTM SL", `-₹${cfg.mtm_sl}${cfg.mtm_sl_basis ? (cfg.mtm_sl_basis === "POSITION" ? " ·pos" : " ·day") : ""}`);   // ── TSG_MTM_SL / TSG_MTM_BASIS_20260821 ──
  if (Number(cfg.min_entry_iv) > 0) add("IV floor", `entry ≥ ${cfg.min_entry_iv}`);   // ── TSG_IV13 ──
  if (cfg.iv_keep_hedge) add("IV12", "keep hedge");   // ── TSG_IV12 ──
  if (Number(cfg.adj_buy_ce_max) > 0 || Number(cfg.adj_buy_pe_max) > 0) add("Buy after stop", `CE≤${cfg.adj_buy_ce_max || 0} PE≤${cfg.adj_buy_pe_max || 0}${cfg.adj_after_iv_sl !== false ? " ·IV" : ""}${cfg.adj_after_mtm_sl ? " ·SL" : ""} · trail ${cfg.adj_trail_arm_pct || 0}/${cfg.adj_trail_giveback_pct || 0}`);   // ── TSG_V2_20261216 ──
  if (Number(cfg.mtm_trail_arm) > 0 && Number(cfg.mtm_trail_giveback) > 0) add("Trail", `arm ₹${cfg.mtm_trail_arm} / gb ₹${cfg.mtm_trail_giveback}`);   // ── TSG_TRAIL ──
  if (dteMultChip(cfg)) add("DTE lots", dteMultChip(cfg));   // ── DTE_LOT_MULT_20260911 ──
  if (Number(cfg.mtm_bank_target) > 0) add("Bank", `₹${cfg.mtm_bank_target} · ${cfg.bank_mode === "RESTRIKE" ? "restrike" : "same"}${Number(cfg.bank_max_per_day) > 0 ? ` ×${cfg.bank_max_per_day}` : ""}${cfg.bank_reentry_cutoff ? ` ≤${cfg.bank_reentry_cutoff}` : ""}`);   // ── TSG_BANK_20260911 ──
  if (Number(cfg.iv_sl_delta_pts) > 0) add("IV SL", `entry+${cfg.iv_sl_delta_pts}pts`);   // ── TSG_IV_SL_DELTA ── precedence
  else if (Number(cfg.iv_sl_pct) > 0) add("IV SL", `${cfg.iv_sl_pct}% (shorts)`);   // ── TSG_IV_SL ──
  if (cfg.short_skew_mult != null && Number(cfg.short_skew_mult) !== 1) add("Short skew", cfg.short_skew_mult);
  if (cfg.wing_mode && cfg.wing_mode !== "real_fallback") add("Wings", cfg.wing_mode === "synthetic" ? `synthetic ×${cfg.skew_mult ?? 1}` : "skip");
  // ── IC3_BACKTEST_20261205 ── IC_V3 (entry_days + check_time are unique to it)
  if (cfg.entry_days != null && cfg.check_time) {
    add("Entries", `first ${cfg.entry_days} trading days after expiry @ ${cfg.entry_time || "09:18"}`);
    add("Loss check", `${cfg.check_time} daily — close every leg in loss`);
    add("Expiry close", `all legs @ ${cfg.expiry_exit_time || cfg.check_time}`);
    // ── IC3_HEDGED_20261213 ── Edition 1 rules, shown only when on
    if (Number(cfg.wing_max) > 0) add("Wing", `≤ ₹${cfg.wing_max} with each short`);
    if (Number(cfg.loss_buf_pct) > 0) add("Cushion", `check closes only > +${cfg.loss_buf_pct}%`);
    if (Number(cfg.reentry_days) > 0) add("Re-entry", `lost side sold again, cycle days 2–${cfg.reentry_days}`);
    if (Number(cfg.trail_pct) > 0) add("Trail", `stop → entry after −${cfg.trail_pct}%`);
  }
  if (Array.isArray(cfg.legs)) {
    cfg.legs.filter((l) => Number(l.lots) > 0).forEach((l) => {
      add(l.id, `${l.action === "SELL" ? "S" : "B"}·${l.opt_type} <${l.premium_max}${l.sl_val ? ` ${fmtIcSl(l.sl_val, l.sl_mode)}` : ""}${l.tp_val ? ` TP${l.tp_val}${l.tp_mode === "pts" ? "p" : "%"}` : ""}${l.mtc_other_on_sl ? " MTC" : ""} ${l.lots}L`);   /* ── IC_IV_SL ── */
    });
  }
  if (cfg.short_tp_skip_expiry) add("Short TP", "off on expiry day");   // ── IC2_SHORT_TP_SKIP_EXP_20261015 ──
  if (cfg.option_premium) add("Premium", `${cfg.option_premium.min}–${cfg.option_premium.max}`);
  if (cfg.timeframe_minutes) add("Timeframe", `${cfg.timeframe_minutes}m`);
  // ── WICK_PST_V1_REMOVAL ── retained: archived WICK_V1 runs still render
  // their params in Compare/results. Display-only, no launcher path.
  if (cfg.top_wick_min) add("Top wick min", cfg.top_wick_min);
  if (cfg.risk_reward_ratio != null) add("R:R", cfg.risk_reward_ratio);
  if (cfg.sl_points) add("SL pts", cfg.sl_points);
  if (cfg.tp_points) add("TP pts", cfg.tp_points);
  if (cfg.min_sl_points) add("Min SL", cfg.min_sl_points);
  if (cfg.max_sl_points) add("Max SL cap", cfg.max_sl_points);
  if (cfg.risk_max_sl_points) add("Risk Max SL", cfg.risk_max_sl_points);
  if (cfg.hedge_sl_points) add("Hedge SL", cfg.hedge_sl_points);
  if (cfg.target_override?.enabled) add("Fixed target", `${cfg.target_override.points} pts`);
  if (cfg.entry_conditions?.length) add("Conditions", cfg.entry_conditions.map((c) => String(c).replace("COND", "C")).join("+"));
  // ── HA_COND1_RETRACE ── render ONLY when enabled (key is omitted otherwise).
  // This chip is the RUN_PARAMS_DISPLAY tripwire for the whole feature: if a
  // run was meant to retrace and the chip is missing, the config never left
  // the form. Also feeds Portfolio.jsx via the describeConfig prop.
  if (cfg.cond1_retrace?.enabled) add("C1 retrace", `${cfg.cond1_retrace.frac ?? 0.5}× / ${cfg.cond1_retrace.ttl_bars ?? 5} bars`);
  // ── HA_COND_WINDOWS ── chip per windowed condition, e.g. "C1 10:00–11:00".
  if (cfg.condition_windows && Object.keys(cfg.condition_windows).length) {
    add("Cond windows", Object.entries(cfg.condition_windows)
      .map(([c, w]) => `${String(c).replace("COND", "C")} ${w.start}–${w.end}`).join(" · "));
  }
  // ── SCALP_V1_BT_FILTERS_UI_20260823 ── RUN_PARAMS_DISPLAY tripwire: if a
  // run was meant to skip midday entries and this chip is missing, the config
  // never left the form. (Day cap below already covers max_trades_per_day.)
  if (cfg.entry_blackout?.enabled) add("Blackout", `${cfg.entry_blackout.start}–${cfg.entry_blackout.end}`);
  // ── SCALP_V1_ENTRY_SIZING_20260823 ── RUN_PARAMS_DISPLAY tripwires.
  if (cfg.risk_sizing?.enabled) add("Risk sizing", `₹${cfg.risk_sizing.rupee_risk}/trade`);
  if (Number(cfg.entry_max_spread_points) > 0) add("Max spread", `${cfg.entry_max_spread_points} pts`);
  // ── SCALP_V1_EMA_GATE_20260824 ── RUN_PARAMS_DISPLAY tripwires.
  if (cfg.ema_gate?.enabled) add("EMA gate", `${cfg.ema_gate.period}/${cfg.ema_gate.slope_lookback}b ≥${cfg.ema_gate.min_slope_pts}`);
  if (Number(cfg.tp_multiplier) > 0 && Number(cfg.tp_multiplier) !== 1) add("TP mult", `${cfg.tp_multiplier}×`);
  if (cfg.require_fresh_entry) add("Fresh entry", "on");   // ── SCALP_V1_FRESH_ENTRY_20260824 ── RUN_PARAMS_DISPLAY tripwire
  if (cfg.entry_confirmation?.enabled) add("Entry confirm", "1 candle");   // ── SCALP_V3_CONFIRM_20260826 ──
  if (Number(cfg.daily_max_mtm_loss) > 0) add("MTM stop", `₹${cfg.daily_max_mtm_loss}/day`);   // ── SCALP_V1_MTM_STOP_20260824 ──
  if (cfg.hedge_leg?.enabled) add("Hedge", `buy ≤₹${cfg.hedge_leg.max_premium}`);   // ── SCALP_V1_HEDGE_LEG_20260824 ──
  if (cfg.vwap_filter?.enabled) { const _mb = Number(cfg.vwap_filter.min_below_pts) || 0; add("VWAP", _mb < 0 ? `within +${-_mb}` : `below${_mb > 0 ? ` ≥${_mb}` : ""}`); }   // ── SCALP_V1_UI_TIDY_20260827 ── tolerance band shown honestly, never a bare "below"
  if (cfg.atm_skew_filter?.enabled) add("ATM skew", `${cfg.atm_skew_filter.invert ? "dearer" : "cheaper"} ${cfg.atm_skew_filter.parity_adjust ? `par${cfg.atm_skew_filter.carry_pts}` : "raw"} ≥${Number(cfg.atm_skew_filter.min_diff_pts) || 0}`);   // ── SCALP_V1_ATM_SKEW_PARITY_20260826 ── basis + carry join the chip: raw and residual runs must never look alike
  // ── SCALP_V5_EOD_UI_20260825 ── a parity run and a legacy run must never
  // read as the same parameters: the EOD boundary carries all of V5's P&L.
  if (cfg.eod_squareoff_time) add("EOD", String(cfg.eod_squareoff_time));
  // ── HA_DAILY_CAP ──
  if (Number(cfg.max_trades_per_day) > 0) add("Day cap", `${cfg.max_trades_per_day}/day`);
  if (cfg.max_trades_per_side) add("Max trades/side", cfg.max_trades_per_side);
  if (cfg.tp_hold_extra_candles) add("TP hold", `${cfg.tp_hold_extra_candles} candles`);
  if (cfg.trade_side_mode) add("Side", cfg.trade_side_mode);
  if (cfg.dual_side_mode) add("Concurrency", "1 CE + 1 PE");
  if (cfg.max_loss) add("Max Loss", `₹${cfg.max_loss}`);
  if (cfg.max_profit) add("Max Profit", `₹${cfg.max_profit}`);
  // ── V3_RISK_LIMITS ──
  if (cfg.daily_max_loss) add("Day ML", `₹${cfg.daily_max_loss}`);
  if (cfg.daily_max_profit) add("Day MP", `₹${cfg.daily_max_profit}`);
  if (cfg.monthly_max_loss) add("Mon ML", `₹${cfg.monthly_max_loss}`);
  if (cfg.monthly_max_profit) add("Mon MP", `₹${cfg.monthly_max_profit}`);
  // ── V3_TRADE_COUNT_LIMITS ── the max_trades_per_day chip is rendered by
  // the HA_DAILY_CAP "Day cap" line above (same config key, one chip only —
  // the old duplicate here made every capped run show two chips).
  if (cfg.max_trades_per_side_per_day) add("Max trades/side/day", cfg.max_trades_per_side_per_day);
  if (cfg.session?.primary) add("Session", `${cfg.session.primary.start}–${cfg.session.primary.end}`);
  if (cfg.quantity?.lots != null) add("Lots", cfg.quantity.lots);
  return out;
}
/* ── RUN_PARAMS_DISPLAY END ── */

/* ── Equity curve SVG ── */
export function EquityCurve({ data, width, height = 240 }) {
  if (!data || data.length < 2) return null;
  const P = { top: 20, right: 16, bottom: 32, left: 76 };
  const W = width - P.left - P.right;
  const H = height - P.top - P.bottom;
  const vals = data.map((d) => d.value);
  const minVal = Math.min(...vals, 0);
  const maxVal = Math.max(...vals, 0);
  const range = (maxVal - minVal) || 1;
  const px = (i) => P.left + (i / (data.length - 1)) * W;
  const py = (val) => P.top + H - ((val - minVal) / range) * H;
  const y0 = py(0);
  const pathD = data.map((d, i) => `${i === 0 ? "M" : "L"} ${px(i).toFixed(1)} ${py(d.value).toFixed(1)}`).join(" ");
  const areaD = `${pathD} L ${px(data.length - 1).toFixed(1)} ${y0.toFixed(1)} L ${P.left} ${y0.toFixed(1)} Z`;
  const finalPnL = data[data.length - 1]?.value || 0;
  // Zero-aware coloring: color reflects each point's sign vs ZERO, not the
  // endpoint. The gradient flips green→red exactly at the y-pixel of zero, so
  // anything above the zero line is green and below is red (fixes "green while
  // underwater").
  const zeroFrac = Math.max(0, Math.min(1, ((maxVal - minVal) || 1 ? (maxVal - 0) / ((maxVal - minVal) || 1) : 0)));
  const lineColor = finalPnL >= 0 ? colors.profit : colors.loss; // endpoint dot only
  const tickCount = 5;
  const ticks = Array.from({ length: tickCount }, (_, i) => minVal + (range / (tickCount - 1)) * i);
  const step = Math.max(1, Math.floor(data.length / 8));

  return (
    <svg width={width} height={height} style={{ display: "block", overflow: "visible" }}>
      <defs>
        {/* Fill tint: green above zero, red below — split at the zero line. */}
        <linearGradient id="bteqFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={colors.profit} stopOpacity="0.28" />
          <stop offset={`${(zeroFrac * 100).toFixed(2)}%`} stopColor={colors.profit} stopOpacity="0.05" />
          <stop offset={`${(zeroFrac * 100).toFixed(2)}%`} stopColor={colors.loss} stopOpacity="0.05" />
          <stop offset="100%" stopColor={colors.loss} stopOpacity="0.28" />
        </linearGradient>
        {/* Stroke: green above zero, red below — hard flip at zero. */}
        <linearGradient id="bteqStroke" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={colors.profit} stopOpacity="1" />
          <stop offset={`${(zeroFrac * 100).toFixed(2)}%`} stopColor={colors.profit} stopOpacity="1" />
          <stop offset={`${(zeroFrac * 100).toFixed(2)}%`} stopColor={colors.loss} stopOpacity="1" />
          <stop offset="100%" stopColor={colors.loss} stopOpacity="1" />
        </linearGradient>
      </defs>
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={P.left} y1={py(t)} x2={P.left + W} y2={py(t)} stroke={colors.border.dark} strokeWidth={0.5} />
          <text x={P.left - 6} y={py(t) + 4} textAnchor="end" fontSize={9} fill={colors.text.muted} fontFamily="monospace">
            {t < 0 ? "-" : ""}{fmtInr(Math.abs(t))}
          </text>
        </g>
      ))}
      {minVal < 0 && maxVal > 0 && (
        <line x1={P.left} y1={y0} x2={P.left + W} y2={y0} stroke={colors.text.muted} strokeWidth={1} strokeDasharray="4 3" opacity={0.5} />
      )}
      <path d={areaD} fill="url(#bteqFill)" />
      <path d={pathD} fill="none" stroke="url(#bteqStroke)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={px(0)} cy={py(data[0].value)} r={4} fill={data[0].value >= 0 ? colors.profit : colors.loss} />
      <circle cx={px(data.length - 1)} cy={py(finalPnL)} r={4} fill={finalPnL >= 0 ? colors.profit : colors.loss} />
      {data.filter((_, i) => i % step === 0 || i === data.length - 1).map((d, idx) => (
        <text key={idx} x={px(Math.min(idx * step, data.length - 1)).toFixed(1)} y={P.top + H + 18}
          textAnchor="middle" fontSize={9} fill={colors.text.muted} fontFamily="monospace">
          {d.ts ? new Date(d.ts * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : ""}
        </text>
      ))}
    </svg>
  );
}

/* ── Breakdown bars ── */
function BreakdownRow({ item, maxTrades, maxPnL }) {
  if (item.trades === 0) return null;
  const hitPct = maxTrades ? (item.hits / maxTrades) * 100 : 0;
  const missPct = maxTrades ? (item.misses / maxTrades) * 100 : 0;
  const profPct = maxPnL > 0 ? (item.profit / maxPnL) * 100 : 0;
  const lossPct = maxPnL > 0 ? (Math.abs(item.loss) / maxPnL) * 100 : 0;
  const wr = ((item.hits / item.trades) * 100).toFixed(0);
  return (
    <div style={{ marginBottom: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 5 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ fontSize: 12, fontWeight: 700, color: colors.text.primary }}>{item.name}</span>
          <span style={{ fontSize: 10, color: colors.text.muted }}>{item.trades} trades</span>
          <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 3,
            background: Number(wr) >= 50 ? colors.successBg : colors.lossBg,
            color: Number(wr) >= 50 ? colors.success : colors.loss }}>{wr}% WR</span>
        </div>
      </div>
      <div style={{ display: "flex", height: 7, borderRadius: 4, overflow: "hidden", background: colors.bg.secondary, marginBottom: 4 }}>
        <div style={{ width: `${hitPct}%`, background: colors.success }} />
        <div style={{ width: `${missPct}%`, background: colors.warning }} />
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
        <span style={{ fontSize: 10, ...typography.mono, color: colors.profit }}>+{fmtInr(item.profit)}</span>
        <span style={{ fontSize: 10, ...typography.mono, color: colors.loss }}>-{fmtInr(Math.abs(item.loss))}</span>
      </div>
      <div style={{ display: "flex", height: 7, borderRadius: 4, overflow: "hidden", background: colors.bg.secondary }}>
        <div style={{ width: `${profPct}%`, background: colors.profit }} />
        <div style={{ width: `${lossPct}%`, background: colors.loss }} />
      </div>
    </div>
  );
}

function BreakdownPanel({ title, items, maxTrades, maxPnL }) {
  return (
    <Card elevated style={{ padding: 16 }}>
      <div style={{ fontSize: 13, fontWeight: 600, color: colors.text.primary, marginBottom: 12 }}>{title}</div>
      {items.map((it) => <BreakdownRow key={it.name} item={it} maxTrades={maxTrades} maxPnL={maxPnL} />)}
      {items.length === 0 && <div style={{ fontSize: 12, color: colors.text.muted, textAlign: "center", padding: "20px 0" }}>No data</div>}
    </Card>
  );
}

/* ── Period grid (Daily / Weekly / Monthly) ── */
function PeriodGrid({ data, unit = "periods" }) {
  if (!data?.length) return <div style={{ color: colors.text.muted, fontSize: 13, textAlign: "center", padding: "40px 0" }}>No data</div>;
  const maxAbs = Math.max(...data.map((d) => Math.abs(d.pnl)), 1);
  // ── RUN_FAVOURITES_20260830 ── green/red tally. "Green" matches the tile colouring
  // (pnl >= 0), so a flat period counts as green here too.
  const greens = data.filter((d) => d.pnl >= 0).length;
  const reds = data.length - greens;
  return (
    <>
    <div style={{ fontSize: 12, marginBottom: 12, color: colors.text.secondary }}>
      <span style={{ fontWeight: 700, color: colors.profit }}>{greens}/{data.length}</span> are green {unit}
      <span style={{ color: colors.text.muted }}> · </span>
      <span style={{ fontWeight: 700, color: colors.loss }}>{reds}</span> red
      <span style={{ color: colors.text.muted }}> · {((100 * greens) / data.length).toFixed(0)}% green</span>
    </div>
    <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
      {data.map((m) => {
        const isPos = m.pnl >= 0;
        const inten = Math.abs(m.pnl) / maxAbs;
        const wr = m.trades ? ((m.wins / m.trades) * 100).toFixed(0) : 0;
        return (
          <div key={m.key} style={{
            background: isPos ? `rgba(16,185,129,${0.12 + inten * 0.55})` : `rgba(239,68,68,${0.12 + inten * 0.55})`,
            border: `1px solid ${isPos ? "rgba(16,185,129,0.35)" : "rgba(239,68,68,0.35)"}`,
            borderRadius: 8, padding: "10px 14px", minWidth: 110, textAlign: "center",
          }}>
            <div style={{ fontSize: 10, color: colors.text.muted, marginBottom: 4 }}>{m.label}</div>
            <div style={{ fontSize: 14, fontWeight: 700, ...typography.mono, color: isPos ? colors.profit : colors.loss }}>
              {isPos ? "+" : ""}{fmtInr(m.pnl)}
            </div>
            <div style={{ fontSize: 10, color: colors.text.muted, marginTop: 4 }}>{m.trades} trades · {wr}% WR</div>
          </div>
        );
      })}
    </div>
    </>
  );
}   // ── RUN_FAVOURITES_20260830 ── fragment wrapper for the tally line

/* ── Small KPI tile with good/bad coloring ── */
function KpiTile({ label, value, sub, good, bad }) {
  const color = good ? colors.profit : bad ? colors.loss : colors.text.primary;
  return (
    <Card elevated style={{ padding: spacing.lg }}>
      <div style={{ ...typography.label, color: colors.text.muted }}>{label}</div>
      <div style={{ fontSize: 22, fontWeight: 700, ...typography.mono, color }}>{value}</div>
      {sub && <div style={{ fontSize: 10, color: colors.text.tertiary, marginTop: 3 }}>{sub}</div>}
    </Card>
  );
}

/* ── Inline mini stat (no card) ── */
function MiniStat({ label, value, color }) {
  return (
    <div>
      <div style={{ fontSize: 10, color: colors.text.muted, marginBottom: 3 }}>{label}</div>
      <div style={{ fontSize: 16, fontWeight: 700, ...typography.mono, color: color || colors.text.primary }}>{value}</div>
    </div>
  );
}

/* ── Hourly net-P&L bars (red below zero, green above) ── */
function HourBars({ data }) {
  const maxAbs = Math.max(...data.map((d) => Math.abs(d.pnl)), 1);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {data.map((d) => {
        const pos = d.pnl >= 0;
        const w = (Math.abs(d.pnl) / maxAbs) * 50;
        const wr = d.trades ? ((d.wins / d.trades) * 100).toFixed(0) : 0;
        return (
          <div key={d.hour} style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span style={{ width: 48, fontSize: 11, ...typography.mono, color: colors.text.muted }}>{d.hour}</span>
            <div style={{ flex: 1, position: "relative", height: 22, background: colors.bg.secondary, borderRadius: 4 }}>
              <div style={{ position: "absolute", left: "50%", top: 0, bottom: 0, width: 1, background: colors.border.light }} />
              <div style={{ position: "absolute", top: 3, bottom: 3, borderRadius: 3,
                ...(pos ? { left: "50%", width: `${w}%`, background: colors.profit } : { right: "50%", width: `${w}%`, background: colors.loss }) }} />
            </div>
            <span style={{ width: 90, textAlign: "right", fontSize: 12, ...typography.mono, ...pnlStyle(d.pnl) }}>
              {d.pnl >= 0 ? "+" : ""}{fmtInr(d.pnl)}
            </span>
            <span style={{ width: 80, textAlign: "right", fontSize: 10, color: colors.text.tertiary }}>{d.trades}t · {wr}%</span>
          </div>
        );
      })}
    </div>
  );
}

/* ── "What these mean" explainer ── */
function MetricsExplainer() {
  const rows = [
    ["Profit Factor", "Gross profit ÷ gross loss. >1 means winners outweigh losers; ≥1.5 is solid, <1 loses money."],
    ["Expectancy / trade", "Average net P&L per trade (net P&L ÷ trades). Positive = a real edge per trade after costs."],
    ["Return ÷ Max DD", "Net P&L ÷ max drawdown. How much you earned per rupee of worst-case pain; higher is safer. ≥2 is healthy."],
    ["Win / Loss size", "Avg win ÷ avg loss (absolute). <1 means a high win rate is needed to stay profitable."],
    ["Max win / loss streak", "Longest run of consecutive winners / losers. Long loss streaks dictate position sizing & psychology."],
    ["Largest win / loss", "Best and worst single trade by net P&L — your realized tail risk."],
    ["Holding time", "How long trades stay open. Winners vs losers shows if you let winners run and cut losers (healthy) or the reverse."],
    ["Max Drawdown", "Largest peak-to-trough drop of the running net-P&L equity curve."],
    ["Exit Reasons", "Net P&L grouped by how each trade closed (EMA_EXIT / SL / TP / EOD). Reveals which exit helps or hurts."],
    ["Entry Conditions", "HA only: net P&L grouped by the entry condition (COND1/COND2/COND3) that fired the trade. Pair with the run-parameter chips to isolate one condition."],
    ["Time of Day", "Filter all stats by entry time (IST). Use it to confirm the window where the edge actually lives."],
  ];
  return (
    <Card elevated style={{ padding: spacing.lg }}>
      <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>What these mean</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {rows.map(([k, v]) => (
          <div key={k} style={{ display: "flex", gap: 12, fontSize: 12 }}>
            <span style={{ minWidth: 150, fontWeight: 700, color: colors.text.secondary }}>{k}</span>
            <span style={{ color: colors.text.muted, lineHeight: 1.5 }}>{v}</span>
          </div>
        ))}
      </div>
    </Card>
  );
}

/* ── CSV builder (client-side) ── */
function csvEscape(v) {
  if (v == null) return "";
  const sv = String(v);
  return /[",\n]/.test(sv) ? `"${sv.replace(/"/g, '""')}"` : sv;
}
// ── RUN_CSV_DOWNLOAD_20261016 BEGIN ── download stored runs as the SAME CSV the
// results page exports (buildCsv + computeMetrics over the run's own trades,
// the strategy diag block, the run's OWN date range in the file name), one
// file per run. Used by the Queue and Compare Runs tabs (per row + selected).
const runDiagOf = (s) => s?.diag_cbo || s?.diag_brk || s?.diag_stfc || s?.diag_fvg
  || s?.diag_emc || s?.diag_vet || s?.diag_tma2 || s?.diag_ic3;   // ── IC3_BACKTEST_20261205 ──
export async function downloadRunCsvFiles(apiCall, runIds, onProgress) {
  const safe = (x) => String(x || "").replace(/[^0-9A-Za-z_-]/g, "");
  const ids = [...new Set((runIds || []).filter(Boolean))];
  const out = { ok: 0, fail: [], files: [] };
  for (let i = 0; i < ids.length; i++) {
    const rid = ids[i];
    if (onProgress) onProgress({ i: i + 1, n: ids.length, rid });
    try {
      const d = await apiCall(`/api/backtest/runs/${rid}`);
      const tr = d?.trades || [];
      if (!tr.length) throw new Error("run has no trades");
      const sm = d.summary || {};
      const sid = d.strategy_id || d.meta?.strategy_id || "";
      const csv = buildCsv(tr, sm, computeMetrics(tr), sid, d.config || d.meta?.config || null, runDiagOf(sm));
      const df = d.date_from || d.meta?.date_from || "", dt = d.date_to || d.meta?.date_to || "";
      const fname = `backtest_${safe(sid)}_${safe(df)}_to_${safe(dt)}_${safe(rid).slice(0, 8)}.csv`;
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8;" }));
      const a = document.createElement("a");
      a.href = url; a.download = fname;
      document.body.appendChild(a); a.click(); document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      out.ok += 1; out.files.push(fname);
    } catch (e) {
      out.fail.push(`${String(rid).slice(0, 8)}: ${String(e?.message || e)}`);
    }
    // the webview handles one download at a time reliably — space them out
    if (i < ids.length - 1) await new Promise((r) => setTimeout(r, 700));
  }
  return out;
}
// ── RUN_CSV_DOWNLOAD_20261016 END ──

function buildCsv(trades, summary, metrics, strategyId, config, diag) {   // ── CBO_PARAMS_EXPORT_20260830 ── config+diag
  const lines = [];
  lines.push(`Scalp Terminal Backtest Export,${csvEscape(strategyId)}`);
  lines.push("");

  if (summary) {
    lines.push("SUMMARY");
    lines.push("Metric,Value");
    lines.push(`Total trades,${summary.total_trades ?? ""}`);
    lines.push(`Wins,${summary.wins ?? ""}`);
    lines.push(`Losses,${summary.losses ?? ""}`);
    lines.push(`Win rate %,${summary.win_rate != null ? summary.win_rate.toFixed(2) : ""}`);
    lines.push(`Gross P&L,${summary.gross_pnl != null ? Math.round(summary.gross_pnl) : ""}`);
    lines.push(`Total charges,${summary.total_charges != null ? Math.round(summary.total_charges) : ""}`);
    lines.push(`Net P&L,${summary.net_pnl != null ? Math.round(summary.net_pnl) : ""}`);
    lines.push(`Max drawdown,${summary.max_drawdown != null ? Math.round(summary.max_drawdown) : ""}`);
    lines.push("");
  }

  // ── CBO_PARAMS_EXPORT_20260830 ── the file must SAY what produced it:
  // full flattened config (strategy-agnostic; nested objects become dotted
  // keys) and, when present, the run's diag counters — the falsification
  // ledger travels WITH the results instead of living only in the UI.
  if (config && typeof config === "object") {
    lines.push("CONFIG");
    lines.push("Key,Value");
    const flat = [];
    const walk = (obj, prefix) => {
      for (const k of Object.keys(obj).sort()) {
        const v = obj[k];
        if (v != null && typeof v === "object" && !Array.isArray(v)) walk(v, `${prefix}${k}.`);
        // ── IC2_SHORT_TP_SKIP_EXP_20261015 ── an array of OBJECTS (IC / TSG legs) used to
        // print as "[object Object]|…" — the one row that says what the legs were. JSON now.
        else flat.push([`${prefix}${k}`, Array.isArray(v) ? (v.some((x) => x != null && typeof x === "object") ? JSON.stringify(v) : v.join("|")) : v]);
      }
    };
    walk(config, "");
    for (const [k, v] of flat) lines.push(`${csvEscape(k)},${csvEscape(v)}`);
    lines.push("");
  }
  if (diag && typeof diag === "object") {
    lines.push("DIAG");
    lines.push("Counter,Value");
    for (const k of Object.keys(diag).sort()) {
      const v = diag[k];
      if (typeof v === "number" || typeof v === "string") lines.push(`${csvEscape(k)},${csvEscape(v)}`);
    }
    lines.push("");
  }
  lines.push("TRADES");
  // ── HA_COND_FILTER: Condition column added (empty for non-HA strategies). ──
  // ── SCALP_V1_DIAG_20260823 ── MAE/MFE/DurMin appended (already in the DB
  // rows the results endpoint returns; they were just never exported here).
  lines.push(["Symbol", "Condition", "Entry Time", "Entry", "SL", "TP", "Exit Time", "Exit", "Reason", "Gross", "Charges", "Net", "Ambiguous", "MAE", "MFE", "DurMin", "Qty"].join(","));   // ── SCALP_V1_ENTRY_SIZING_20260823 ── Qty appended
  const sorted = [...trades].sort((a, b) => (a.entry_ts || 0) - (b.entry_ts || 0));
  for (const t of sorted) {
    lines.push([
      csvEscape(t.tradingsymbol),
      csvEscape(t.condition || ""),
      csvEscape(fmtTs(t.entry_ts)),
      t.entry_price != null ? t.entry_price.toFixed(2) : "",
      t.sl != null ? t.sl.toFixed(2) : "",
      t.tp != null ? t.tp.toFixed(2) : "",
      csvEscape(fmtTs(t.exit_ts)),
      t.exit_price != null ? t.exit_price.toFixed(2) : "",
      csvEscape(t.exit_reason),
      t.pnl != null ? Math.round(t.pnl) : "",
      t.charges != null ? Math.round(t.charges) : "",
      Math.round(netOf(t)),
      t.ambiguous_fill ? "YES" : "",
      t.max_adverse != null ? t.max_adverse.toFixed(2) : "",   // ── SCALP_V1_DIAG_20260823 ──
      t.max_favorable != null ? t.max_favorable.toFixed(2) : "",
      (t.exit_ts != null && t.entry_ts != null) ? Math.round((t.exit_ts - t.entry_ts) / 60) : "",
      t.qty != null ? t.qty : "",   // ── SCALP_V1_ENTRY_SIZING_20260823 ──
    ].join(","));
  }
  lines.push("");

  // ── HA_COND_FILTER BEGIN ── per-condition P&L block (HA runs only).
  if (metrics?.entryConditions?.length) {
    lines.push("ENTRY CONDITION P&L");
    lines.push("Condition,Net P&L,Trades,Wins,Win rate %");
    for (const r of metrics.entryConditions) {
      const wr = r.trades ? ((r.wins / r.trades) * 100).toFixed(0) : "0";
      lines.push([csvEscape(r.reason), Math.round(r.pnl), r.trades, r.wins, wr].join(","));
    }
    lines.push("");
  }
  // ── HA_COND_FILTER END ──

  const blocks = [["DAILY P&L", metrics?.daily], ["WEEKLY P&L", metrics?.weekly], ["MONTHLY P&L", metrics?.monthly], ["YEARLY P&L", metrics?.yearly]];   // ── YEARLY ──
  for (const [title, rows] of blocks) {
    if (!rows || !rows.length) continue;
    lines.push(title);
    lines.push("Period,Net P&L,Trades,Wins,Win rate %");
    for (const r of rows) {
      const wr = r.trades ? ((r.wins / r.trades) * 100).toFixed(0) : "0";
      lines.push([csvEscape(r.label), Math.round(r.pnl), r.trades, r.wins, wr].join(","));
    }
    lines.push("");
  }
  return lines.join("\n");
}

// ── IC_V1 BEGIN ── canonical 4-leg template + self-contained persistence
// (own LS key on purpose: zero coupling with the shared saveParams effect)
const IC_LS_KEY = "scalp_backtest_ic_v1";
const DEFAULT_IC_LEGS = [
  { id: "L1", action: "SELL", opt_type: "CE", lots: 24, premium_max: 85, sl_val: 42, sl_mode: "pct", tp_val: 0, tp_mode: "pct", mtc_other_on_sl: true, mtc_partner: "L2" },
  { id: "L2", action: "SELL", opt_type: "PE", lots: 24, premium_max: 85, sl_val: 42, sl_mode: "pct", tp_val: 0, tp_mode: "pct", mtc_other_on_sl: true, mtc_partner: "L1" },
  { id: "L3", action: "BUY", opt_type: "CE", lots: 24, premium_max: 4, sl_val: 0, sl_mode: "pct", tp_val: 0, tp_mode: "pct", mtc_other_on_sl: false, mtc_partner: null },
  { id: "L4", action: "BUY", opt_type: "PE", lots: 24, premium_max: 4, sl_val: 0, sl_mode: "pct", tp_val: 0, tp_mode: "pct", mtc_other_on_sl: false, mtc_partner: null },
];
function loadIcParams() {
  try { return JSON.parse(localStorage.getItem(IC_LS_KEY)) || {}; } catch { return {}; }
}
// ── IC_V1 END ──
 
// ── IC_V2 BEGIN ── per-short adjustment legs + carry timings.
// Mirrors Quantman Leg6/Leg7: on L1's SL buy a CE at premium-near-85 with
// its own 25% SL (and symmetrically for L2 -> PE). Every field is a knob;
// the whole point of a backtest is sweeping them.
const DEFAULT_IC_ADJUST = {
  L1: { enabled: true, lots: 24, premium_max: 85, sl_val: 25, sl_mode: "pct", tp_val: 0, tp_mode: "pct", trail_arm: 0, trail_pct: 0 },   // ── IC4_ED2_20261213 ── trail 0/0 = off
  L2: { enabled: true, lots: 24, premium_max: 85, sl_val: 25, sl_mode: "pct", tp_val: 0, tp_mode: "pct", trail_arm: 0, trail_pct: 0 },
};
// ── IC4_ICEFIELD_20261211 ── Icefield defaults (= loader IC4_FEATURES)
const IC4_SECOND_DEFAULT = { enabled: true, delay_min: 30, cutoff: "14:30" };   // ── IC4_ED2_20261213 ── S
// ── IC4_ED2_20261213 ── Edition 2 adjustment buys: call cap ₹120, put ₹88, trailing target 75 / 25, fixed TP off
const IC4_ADJ_ED2 = { L1: { premium_max: 120, tp_val: 0, trail_arm: 75, trail_pct: 25 }, L2: { premium_max: 88, tp_val: 0, trail_arm: 75, trail_pct: 25 } };
const IC4_RSI_DEFAULT = { enabled: true, rsi_level: 70, backstop_pct: 55, from_time: "09:30", restore: true };
// ── IC_V2 END ──

// ── PST_REMOVAL_20260909 ── PST_SELL / PST_HEDGE form state + LS persistence removed.
// (LS key scalp_backtest_pst_v1 is simply no longer read.)

// ── TMA_V1 BEGIN ── per-condition template + self-contained persistence
const TMA_LS_KEY = "scalp_backtest_tma_v1";
const DEFAULT_TMA_SELL = { premium_max: 100, lots: 1, sl_pct: 30, tp_pct: 50 };   // ── SPREAD_V2 ──
const DEFAULT_TMA_BUY = { premium_max: 3, lots: 1 };
function loadTmaParams() {
  try { return JSON.parse(localStorage.getItem(TMA_LS_KEY)) || {}; } catch { return {}; }
}
// ── TMA_V1 END ──

// ── TMA_V2 BEGIN ── four-EMA STACK (13/55/89/144 @5m) template + own LS key
const TMA2_LS_KEY = "scalp_backtest_tma_v2";
const DEFAULT_TMA2_MAIN = { premium_max: 100, lots: 1, sl_pct: 30, tp_pct: 50 };
const DEFAULT_TMA2_HEDGE = { premium_max: 3, lots: 1 };
// ── TMA2_TREND_RULES_20261211 ── Dec 2026 study rules (TD-188): W / XH / E; on (Suggested) on a first run since TMA2_DEFAULTS_TR_20261211
const TMA2_TREND_RULES_SUGGESTED = { enabled: true, weak_open_pct: 0.15, xover_hold_pct: 20, expiry_strike_step: 1 };
function loadTma2Params() {
  try { return JSON.parse(localStorage.getItem(TMA2_LS_KEY)) || {}; } catch { return {}; }
}
// ── TMA_V2 END ──

// ── VAP_V1 BEGIN ── anchored option-VWAP template + own LS key
const VAP_LS_KEY = "scalp_backtest_vap_v1";
const DEFAULT_VAP_MAIN = { premium_max: 200, lots: 1 };
const DEFAULT_VAP_HEDGE = { premium_max: 3, lots: 1 };
function loadVapParams() {
  try { return JSON.parse(localStorage.getItem(VAP_LS_KEY)) || {}; } catch { return {}; }
}
// ── VAP_V1 END ──

// ── VET_V1 BEGIN ── dual-EMA trend follower + SMA±ATR regime filter, own
// LS key (a swing system's params share nothing with the intraday forms).
const VET_LS_KEY = "scalp_backtest_vet_v1";
function loadVetParams() {
  try { return JSON.parse(localStorage.getItem(VET_LS_KEY)) || {}; } catch { return {}; }
}
// ── VET_V1 END ──

// ── CBO_V1_UI_20260829 BEGIN ── previous-candle breakout (CBO_V1). Own LS key: an
// intraday breakout's params share nothing with the swing forms above.
const CBO_LS_KEY = "scalp_backtest_cbo_v1";
function loadCboParams() {
  try { return JSON.parse(localStorage.getItem(CBO_LS_KEY)) || {}; } catch { return {}; }
}
// ── CBO_V1_UI_20260829 END ──

// ── BRK_V1_UI_20260830 BEGIN ── 09:25 premium breakout scalp (BRK_V1). Own LS key.
const BRK_LS_KEY = "scalp_backtest_brk_v1";
function loadBrkParams() {
  try { return JSON.parse(localStorage.getItem(BRK_LS_KEY)) || {}; } catch { return {}; }
}
// ── BRK_V1_UI_20260830 END ──
// ── STFC_OPT_20260913 BEGIN ── SuperTrend flip-confirm (STFC_V1). Own LS key.
const STFC_LS_KEY = "scalp_backtest_stfc_v1";
function loadStfcParams() {
  try { return JSON.parse(localStorage.getItem(STFC_LS_KEY)) || {}; } catch { return {}; }
}
// ── STFC_OPT_20260913 END ──
// ── EMC_V1_20261011 BEGIN ── EMA 9/21 spot → option cross (EMC_V1). Own LS key.
const EMC_LS_KEY = "scalp_backtest_emc_v1";
function loadEmcParams() {
  // ── EMC_FORM_EDE_20261215 ── Edition E defaults; a form saved before 15 Dec 2026 moves to Edition E once (lots kept)
  try { return emcFormFromSaved(JSON.parse(localStorage.getItem(EMC_LS_KEY))); } catch { return emcFormFromSaved(null); }
}
// ── EMC_V1_20261011 END ──
// ── IC3_BACKTEST_20261205 BEGIN ── IC_V3 ("Ionic"), backtest only. Own LS key.
const IC3_LS_KEY = "scalp_backtest_ic3";
// ── IC3_HEDGED_20261213 ── Edition 1 (IC_V3_Ionic_Bible_Ed1, 13 Dec 2026) is the default for a
// fresh form; a saved form keeps its values and gets the four new rules OFF (0) so it means what it did.
const IC3_EDITION1 = { entryTime: "09:18", checkTime: "14:30", expiryExitTime: "15:15", entryDays: 1,
  ceCap: 85, ceLots: 10, ceSl: 100, peCap: 85, peLots: 10, peSl: 100, slMode: "pct",
  wingMax: 4, lossBuf: 20, reentryDays: 2, trailPct: 80 };
const IC3_DEFAULTS = { ...IC3_EDITION1 };
const IC3_NEW_OFF = { wingMax: 0, lossBuf: 0, reentryDays: 0, trailPct: 0 };
function loadIc3Params() {
  try {
    const saved = JSON.parse(localStorage.getItem(IC3_LS_KEY));
    return saved ? { ...IC3_DEFAULTS, ...IC3_NEW_OFF, ...saved } : { ...IC3_DEFAULTS };
  } catch { return { ...IC3_DEFAULTS }; }
}
// ── IC3_BACKTEST_20261205 END ──
// ── ORB_V1_UI_20260903 BEGIN ── static ORB breakout (ORB_V1). Own LS key.
// ── FVG_V1_20260916 BEGIN ── FVG/IFVG retest (FVG_V1). Own LS key.
const FVG_LS_KEY = "scalp_backtest_fvg_v1";
function loadFvgParams() {
  try { return JSON.parse(localStorage.getItem(FVG_LS_KEY)) || {}; } catch { return {}; }
}
// ── FVG_V1_20260916 END ──
const ORB_LS_KEY = "scalp_backtest_orb_v1";
function loadOrbParams() {
  try { return JSON.parse(localStorage.getItem(ORB_LS_KEY)) || {}; } catch { return {}; }
}
// ── ORB_V1_UI_20260903 END ──

// ── TSG_V1 BEGIN ── time strangle + hedges: 4 legs at a fixed entry time,
// combined-MTM ₹ target OR EOD exit. No per-leg SL/TP by design. Own LS key
// (zero coupling with the shared saveParams effect), IC convention.
const TSG_LS_KEY = "scalp_backtest_tsg_v1";
const DEFAULT_TSG_LEGS = [
  { id: "L1", action: "SELL", opt_type: "CE", lots: 1, premium_max: 85 },
  { id: "L2", action: "SELL", opt_type: "PE", lots: 1, premium_max: 85 },
  { id: "L3", action: "BUY", opt_type: "CE", lots: 1, premium_max: 5 },
  { id: "L4", action: "BUY", opt_type: "PE", lots: 1, premium_max: 5 },
];
function loadTsgParams(key = TSG_LS_KEY) {
  try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; }
}
// ── TSG_V1 END ──
// ── TSG_V2_20261216 BEGIN ── TSG_V2 "Tigris 2" shares the TSG form; each id keeps
// its own saved values (own LS key) and the form swaps them when the strategy
// changes. TSG_V2 starts on its Edition 1 set (= backtest_tsg_runner
// TSG_V2_BT_DEFAULTS); TSG_V1's fallbacks are the form's long-standing ones.
const TSG2_LS_KEY = "scalp_backtest_tsg_v2";
const TSG_FORM_DEFAULTS = {
  TSG_V1: { entryTime: "09:16", exitTime: "15:25", mtmTarget: 5000, mtmSlPerLot: 3500, mtmSlBasis: "DAILY",
    mtmCheck: "intrabar", hardMult: 1.05, ivSlPct: 0, ivSlDelta: 0, ivKeepHedge: false, minEntryIv: 0,
    trailArm: 0, trailGb: 8000, legs: DEFAULT_TSG_LEGS, skewMult: 1.0, shortSkewMult: 1.0, bankTarget: 0,
    bankMode: "SAME", bankMax: 0, bankCutoff: "14:30", dteMult: "",
    adjCe: 0, adjPe: 0, adjAfterIv: true, adjAfterSl: false, adjTrailArm: 0, adjTrailGb: 25 },
  TSG_V2: { entryTime: "09:16", exitTime: "15:29", mtmTarget: 0, mtmSlPerLot: 3500, mtmSlBasis: "DAILY",
    mtmCheck: "intrabar", hardMult: 1.05, ivSlPct: 0, ivSlDelta: 4.5, ivKeepHedge: false, minEntryIv: 0.10,
    trailArm: 0, trailGb: 0, skewMult: 1.0, shortSkewMult: 1.0, bankTarget: 45000,
    bankMode: "RESTRIKE", bankMax: 0, bankCutoff: "14:30", dteMult: "",
    legs: [
      { id: "L1", action: "SELL", opt_type: "CE", lots: 10, premium_max: 120 },
      { id: "L2", action: "SELL", opt_type: "PE", lots: 10, premium_max: 120 },
      { id: "L3", action: "BUY", opt_type: "CE", lots: 10, premium_max: 5 },
      { id: "L4", action: "BUY", opt_type: "PE", lots: 10, premium_max: 5 },
    ],
    adjCe: 100, adjPe: 0, adjAfterIv: true, adjAfterSl: true, adjTrailArm: 75, adjTrailGb: 25 },
};
const tsgLsKey = (sid) => (sid === "TSG_V2" ? TSG2_LS_KEY : TSG_LS_KEY);
// ── TSG_V2_20261216 END ──

// ── GC_V1 BEGIN ── first-candle breakout-retest with SL-flip re-entry
// (spot signals @ selectable timeframe, option BUY/SELL execution).
const GC_LS_KEY = "scalp_backtest_gc_v1";
function loadGcParams() {
  try { return JSON.parse(localStorage.getItem(GC_LS_KEY)) || {}; } catch { return {}; }
}
// ── GC_V1 END ──

export default function Backtest() {
  const saved = loadParams() || {};
  const icSaved = loadIcParams();
  const tmaSaved = loadTmaParams();   // ── TMA_V1 ──
  const tma2Saved = loadTma2Params();   // ── TMA_V2 ──
  const vapSaved = loadVapParams();     // ── VAP_V1 ──
  const vetSaved = loadVetParams();     // ── VET_V1 ──
  const cboSaved = loadCboParams();     // ── CBO_V1_UI_20260829 ──
  const brkSaved = loadBrkParams();     // ── BRK_V1_UI_20260830 ──
  const orbSaved = loadOrbParams();     // ── ORB_V1_UI_20260903 ──
  const stfcSaved = loadStfcParams();   // ── STFC_OPT_20260913 ──
  const fvgSaved = loadFvgParams();     // ── FVG_V1_20260916 ──
  const emcSaved = loadEmcParams();     // ── EMC_V1_20261011 ──
  const ic3Saved = loadIc3Params();     // ── IC3_BACKTEST_20261205 ──
  const tsgSaved = loadTsgParams();   // ── TSG_V1 ──
  const gcSaved = loadGcParams();   // ── GC_V1 ──

  // ── Strategy (SCALP only) ──
  const [strategyId, setStrategyId] = useState(
     // ── WICK_PST_V1_REMOVAL ── WICK_V1 / PST_V1 dropped; a stale saved id
     // now falls through to SCALP_V1 instead of selecting a dead strategy.
     ["SCALP_V1", "SCALP_V3", "SCALP_V5", "HA_V1", "IC_V1", "IC_V2", "TSG_V1", "TSG_V2", "GC_V1", "TMA_V1", "TMA_V2", "VET_V1", "CBO_V1", "BRK_V1", "ORB_V1", "STFC_V1", "FVG_V1", "EMC_V1", "IC_V3", "IC_V4"].includes(saved.strategyId) /* ── VAP_BT_UI_HIDE_20260827 ── VAP_V1 removed: stale saved selection falls back to SCALP_V1 */ ? saved.strategyId : "SCALP_V1"
  );
  const isHedge = strategyId === "SCALP_V3";
  const isV3 = strategyId === "SCALP_V3";   // ── V3_RISK_LIMITS ──
  const isV5 = strategyId === "SCALP_V5";
  // ── SCALP_V5_EOD_UI_20260825 ── accept 1515 / 15.15 / 15:5 / " 15:15 ";
  // anything unparseable clears to "" (legacy) — never a silent wrong time.
  const canonHm = (raw) => {
    const s = String(raw ?? "").trim();
    if (!s) return "";
    const m = s.match(/^(\d{1,2})\s*[:.]?\s*(\d{2})$/);
    if (!m) return "";
    const h = Number(m[1]), mi = Number(m[2]);
    if (!(h >= 0 && h <= 23 && mi >= 0 && mi <= 59)) return "";
    return `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`;
  };
  const isHA = strategyId === "HA_V1";   // ── HA_SELL_REMOVAL_20260922 ── HA_SELL retired
  // ── IC_V1 ── (isIC = the shared condor form; isICV2 gates the extras)
  const isIC = strategyId === "IC_V1" || strategyId === "IC_V2" || strategyId === "IC_V4";
  const isICV2 = strategyId === "IC_V2" || strategyId === "IC_V4";   // ── IC_V2 ── (IC_V4 Icefield = Icarus + more)
  const isICV4 = strategyId === "IC_V4";   // ── IC4_ICEFIELD_20261211 ──
  const [icEntryTime, setIcEntryTime] = useState(icSaved.entryTime ?? "09:18");
  const [icExitTime, setIcExitTime] = useState(icSaved.exitTime ?? "15:28");
  const [icLegs, setIcLegs] = useState(
    Array.isArray(icSaved.legs) && icSaved.legs.length === 4 ? icSaved.legs : DEFAULT_IC_LEGS);
  const [icWingMode, setIcWingMode] = useState(icSaved.wingMode ?? "real_fallback");
  const [icSkewMult, setIcSkewMult] = useState(icSaved.skewMult ?? 1.0);
  // ── IC_V2 BEGIN ── carry timings + adjustment legs
  const [icNextOpenTime, setIcNextOpenTime] = useState(icSaved.nextOpenTime ?? "09:16");
  const [icExpiryExitTime, setIcExpiryExitTime] = useState(icSaved.expiryExitTime ?? "15:28");
  const [icAdjustOn, setIcAdjustOn] = useState(icSaved.adjustOn ?? true);
  // ── ADJ_ONLY ── signal-track L1–L4, execute only the ·ADJ legs
  const [icAdjustOnly, setIcAdjustOnly] = useState(icSaved.adjustOnly ?? false);
  const [icAdjustDelay, setIcAdjustDelay] = useState(icSaved.adjustDelay ?? 60);
  // ── IC_PARALLEL ── 1 = serial. Ignored (forced serial) by the runner in
  // IC_V2/NEXT_OPEN mode, because a carried position crosses chunk bounds.
  const [icWorkers, setIcWorkers] = useState(icSaved.workers ?? 1);
  // ── IC_MIN_ENTRY_IV ── DECIMAL (0.10 = 10%), 0 = off. Works with ANY
  // SL mode, unlike TSG's equivalent which is inert without delta mode.
  const [icMinEntryIv, setIcMinEntryIv] = useState(icSaved.minEntryIv ?? 0);
  // ── IC2_SHORT_TP_SKIP_EXP_20261015 ── SELL-leg TP off on the contract's expiry day
  const [icShortTpSkipExp, setIcShortTpSkipExp] = useState(icSaved.shortTpSkipExp ?? false);
  // ── IC_ADJ_FILL_OPEN_20261101 ── adjustment buy price: OPEN of the activation minute (live) | its CLOSE (older runs)
  const [icAdjFill, setIcAdjFill] = useState(icSaved.adjFill === "close" ? "close" : "open");
  // ── IC2_EXPIRY_NEXT_20261103 ── expiry day: this week's contract (squared off that day) | next week's (carried)
  const [icExpiryContract, setIcExpiryContract] = useState(icSaved.expiryContract === "next" ? "next" : "current");
  // ── IC2_HEDGE_FLAT_20261117 ── sell the L3/L4 wings once every other leg is closed (default ON, as live)
  const [icHedgeFlat, setIcHedgeFlat] = useState(icSaved.hedgeFlat !== false);
  const [icAdjust, setIcAdjust] = useState(
    icSaved.adjust && icSaved.adjust.L1 && icSaved.adjust.L2 ? icSaved.adjust : DEFAULT_IC_ADJUST);
  const setIcAdj = useCallback((legId, key, val) => {
    setIcAdjust((prev) => ({ ...prev, [legId]: { ...prev[legId], [key]: val } }));
  }, []);
  // ── IC_V2 END ──
  // ── IC4_ICEFIELD_20261211 ── Icefield's own rules (sent only for IC_V4)
  const [icOpenDrop, setIcOpenDrop] = useState(icSaved.openDrop ?? 0.2);
  const [icSecond, setIcSecond] = useState({ ...IC4_SECOND_DEFAULT, ...(icSaved.second || {}) });
  const [icRsi, setIcRsi] = useState({ ...IC4_RSI_DEFAULT, ...(icSaved.rsi || {}) });
  useEffect(() => {
    try { localStorage.setItem(IC_LS_KEY, JSON.stringify({ entryTime: icEntryTime, exitTime: icExitTime, legs: icLegs, wingMode: icWingMode, skewMult: icSkewMult, nextOpenTime: icNextOpenTime, expiryExitTime: icExpiryExitTime, adjustOn: icAdjustOn, adjustDelay: icAdjustDelay, adjust: icAdjust, adjustOnly: icAdjustOnly, workers: icWorkers, minEntryIv: icMinEntryIv, shortTpSkipExp: icShortTpSkipExp, adjFill: icAdjFill, expiryContract: icExpiryContract, hedgeFlat: icHedgeFlat, openDrop: icOpenDrop, second: icSecond, rsi: icRsi })); } catch { /* ignore */ }   // ── IC_ADJ_FILL_OPEN_20261101 / IC2_EXPIRY_NEXT_20261103 / IC2_HEDGE_FLAT_20261117 ──
  }, [icEntryTime, icExitTime, icLegs, icWingMode, icSkewMult, icNextOpenTime, icExpiryExitTime, icAdjustOn, icAdjustDelay, icAdjust, icAdjustOnly, icWorkers, icMinEntryIv, icShortTpSkipExp, icAdjFill, icExpiryContract, icHedgeFlat, icOpenDrop, icSecond, icRsi]);
  const setIcLeg = useCallback((idx, key, val) => {
    setIcLegs((prev) => prev.map((l, i) => (i === idx ? { ...l, [key]: val } : l)));
  }, []);
  // ── IC2_MARGIN_TODAY_20261015 ── live "today" margin for the IC form (TMA parity).
  // Two read-only calls to the GENERIC_LEGS margin route: (1) the entry condor
  // L1–L4 as one basket (wings first → spread benefit), (2) IC_V2 only, the two
  // ·ADJ buys priced alone — they are bought AFTER a short stops, so they are
  // never in the entry basket; what they need is free cash for the premium.
  const [icMargin, setIcMargin] = useState(null);
  const [icMarginBusy, setIcMarginBusy] = useState(false);
  const fetchIcMargin = useCallback(async () => {
    setIcMarginBusy(true); setIcMargin(null);
    const post = (legs) => apiCall("/api/backtest/margin-estimate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ legs }),
    }).catch((e) => ({ ok: false, error: String(e.message || e) }));
    try {
      const condor = await post(icLegs
        .filter((l) => Number(l.lots) > 0)
        .map((l) => ({ side: l.opt_type, action: l.action, premium_max: Number(l.premium_max) || 0, lots: Number(l.lots) || 0 })));
      let adj = null;
      if (isICV2 && icAdjustOn) {
        const al = [["L1", "CE"], ["L2", "PE"]]
          .map(([lid, side]) => ({ a: icAdjust[lid] || {}, side }))
          .filter(({ a }) => a.enabled && Number(a.lots) > 0)
          .map(({ a, side }) => ({ side, action: "BUY", premium_max: Number(a.premium_max) || 0, lots: Number(a.lots) || 0 }));
        if (al.length) adj = await post(al);
      }
      setIcMargin({ condor, adj });
    } finally { setIcMarginBusy(false); }
  }, [icLegs, icAdjust, icAdjustOn, isICV2]);
  // ── TSG_V1 BEGIN ── time strangle + hedges (entry/exit/MTM target + leg grid)
  const isTSG = strategyId === "TSG_V1" || strategyId === "TSG_V2";   // ── TSG_V2_20261216 ── one form, two ids
  const isTSG2 = strategyId === "TSG_V2";
  const [tsgEntryTime, setTsgEntryTime] = useState(tsgSaved.entryTime ?? "09:16");
  const [tsgExitTime, setTsgExitTime] = useState(tsgSaved.exitTime ?? "15:25");
  const [tsgMtmTarget, setTsgMtmTarget] = useState(tsgSaved.mtmTarget ?? 5000);
  // ── TSG_SL_PER_LOT_20261015 ── MTM SL entered PER LOT; the runner multiplies by each
  // day's SELL-leg lots (after DTE × lots / compounding). A form saved before this patch
  // holds a basket total → converted once at its own SELL lots (17,500 @ 5 → 3,500).
  const [tsgMtmSlLot, setTsgMtmSlLot] = useState(() => {
    if (tsgSaved.mtmSlPerLot != null) return tsgSaved.mtmSlPerLot;
    if (tsgSaved.mtmSl != null) {
      const ls = Array.isArray(tsgSaved.legs) && tsgSaved.legs.length === 4 ? tsgSaved.legs : DEFAULT_TSG_LEGS;
      const n = Math.max(0, ...ls.filter((l) => l.action === "SELL").map((l) => Number(l.lots) || 0));
      return n > 0 ? Math.round(Math.abs(Number(tsgSaved.mtmSl) || 0) / n) : 0;
    }
    return 3500;
  });
  const [tsgMtmSlBasis, setTsgMtmSlBasis] = useState(tsgSaved.mtmSlBasis === "POSITION" ? "POSITION" : "DAILY");
  const [tsgMtmCheck, setTsgMtmCheck] = useState(tsgSaved.mtmCheck === "close" ? "close" : "intrabar");
  const [tsgHardMult, setTsgHardMult] = useState(tsgSaved.hardMult ?? 1.05);   // ── TSG_MTM_INTRABAR_FIX1_20261101 ── live hard-stop multiple   // ── TSG_MTM_INTRABAR_20261031 ──   // ── TSG_MTM_BASIS_20260821 ── SL basis (D1 default DAILY)
  const [tsgIvSlPct, setTsgIvSlPct] = useState(tsgSaved.ivSlPct ?? 0);   // ── TSG_IV_SL ── percent; 0 = off
  const [tsgWorkers, setTsgWorkers] = useState(tsgSaved.workers ?? 1);   // ── TSG_PARALLEL ── 1 = serial
  const [tsgIvSlDelta, setTsgIvSlDelta] = useState(tsgSaved.ivSlDelta ?? 0);   // ── TSG_IV_SL_DELTA ── vol pts; 0 = off
  const [tsgIvKeepHedge, setTsgIvKeepHedge] = useState(tsgSaved.ivKeepHedge ?? false);   // ── TSG_IV12 ── keep wing on IV exit
  const [tsgMinEntryIv, setTsgMinEntryIv] = useState(tsgSaved.minEntryIv ?? 0);   // ── TSG_IV13 ── entry-IV floor, 0 = off
  const [tsgTrailArm, setTsgTrailArm] = useState(tsgSaved.trailArm ?? 0);   // ── TSG_TRAIL ── ₹; 0 = off
  const [tsgTrailGb, setTsgTrailGb] = useState(tsgSaved.trailGb ?? 8000);   // ── TSG_TRAIL ── giveback ₹
  // ── TSG_BANK_20260911 ── profit bank + re-entry
  const [tsgBankTarget, setTsgBankTarget] = useState(tsgSaved.bankTarget ?? 0);
  const [tsgBankMode, setTsgBankMode] = useState(tsgSaved.bankMode === "RESTRIKE" ? "RESTRIKE" : "SAME");
  const [tsgBankMax, setTsgBankMax] = useState(tsgSaved.bankMax ?? 0);
  const [tsgBankCutoff, setTsgBankCutoff] = useState(tsgSaved.bankCutoff ?? "14:30");
  const [tsgDteMult, setTsgDteMult] = useState(tsgSaved.dteMult ?? "");   // ── DTE_LOT_MULT_20260911 ──
  const [tsgLegs, setTsgLegs] = useState(
    Array.isArray(tsgSaved.legs) && tsgSaved.legs.length === 4 ? tsgSaved.legs : DEFAULT_TSG_LEGS);
  const [tsgSkewMult, setTsgSkewMult] = useState(tsgSaved.skewMult ?? 1.0);
  const [tsgShortSkewMult, setTsgShortSkewMult] = useState(tsgSaved.shortSkewMult ?? 1.0);
  // ── TSG_V2_20261216 ── adjustment buy (runner keys adj_*); TSG_V1 leaves it off
  const [tsgAdjCe, setTsgAdjCe] = useState(tsgSaved.adjCe ?? 0);
  const [tsgAdjPe, setTsgAdjPe] = useState(tsgSaved.adjPe ?? 0);
  const [tsgAdjAfterIv, setTsgAdjAfterIv] = useState(tsgSaved.adjAfterIv ?? true);
  const [tsgAdjAfterSl, setTsgAdjAfterSl] = useState(tsgSaved.adjAfterSl ?? false);
  const [tsgAdjTrailArm, setTsgAdjTrailArm] = useState(tsgSaved.adjTrailArm ?? 0);
  const [tsgAdjTrailGb, setTsgAdjTrailGb] = useState(tsgSaved.adjTrailGb ?? 25);
  // Which id's values the form holds now; the save effect writes to that id's key.
  const tsgFormFor = useRef("TSG_V1");
  useEffect(() => {
    try { localStorage.setItem(tsgLsKey(tsgFormFor.current), JSON.stringify({ adjCe: tsgAdjCe, adjPe: tsgAdjPe, adjAfterIv: tsgAdjAfterIv, adjAfterSl: tsgAdjAfterSl, adjTrailArm: tsgAdjTrailArm, adjTrailGb: tsgAdjTrailGb, entryTime: tsgEntryTime, exitTime: tsgExitTime, mtmTarget: tsgMtmTarget, mtmSlPerLot: tsgMtmSlLot, mtmSlBasis: tsgMtmSlBasis, mtmCheck: tsgMtmCheck, hardMult: tsgHardMult, ivSlPct: tsgIvSlPct, ivSlDelta: tsgIvSlDelta, ivKeepHedge: tsgIvKeepHedge, minEntryIv: tsgMinEntryIv, trailArm: tsgTrailArm, trailGb: tsgTrailGb, workers: tsgWorkers, legs: tsgLegs, skewMult: tsgSkewMult, shortSkewMult: tsgShortSkewMult, bankTarget: tsgBankTarget, bankMode: tsgBankMode, bankMax: tsgBankMax, bankCutoff: tsgBankCutoff, dteMult: tsgDteMult })); } catch { /* ignore */ }   // ── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ──
  }, [tsgEntryTime, tsgExitTime, tsgMtmTarget, tsgMtmSlLot, tsgMtmSlBasis, tsgMtmCheck, tsgHardMult, tsgIvSlPct, tsgIvSlDelta, tsgIvKeepHedge, tsgMinEntryIv, tsgTrailArm, tsgTrailGb, tsgWorkers, tsgLegs, tsgSkewMult, tsgShortSkewMult, tsgBankTarget, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult, tsgAdjCe, tsgAdjPe, tsgAdjAfterIv, tsgAdjAfterSl, tsgAdjTrailArm, tsgAdjTrailGb]);   // ── TSG_MTM_BASIS_20260821 ── ── TSG_V2_20261216 ──
  // Declared AFTER the save effect: on a first paint as TSG_V2 the save effect
  // still writes TSG_V1's values to TSG_V1's key before this swaps the form.
  useEffect(() => {
    if ((strategyId !== "TSG_V1" && strategyId !== "TSG_V2") || tsgFormFor.current === strategyId) return;
    const d = TSG_FORM_DEFAULTS[strategyId];
    const p = { ...d, ...loadTsgParams(tsgLsKey(strategyId)) };
    tsgFormFor.current = strategyId;
    setTsgEntryTime(p.entryTime); setTsgExitTime(p.exitTime); setTsgMtmTarget(p.mtmTarget);
    setTsgMtmSlLot(p.mtmSlPerLot); setTsgMtmSlBasis(p.mtmSlBasis === "POSITION" ? "POSITION" : "DAILY");
    setTsgMtmCheck(p.mtmCheck === "close" ? "close" : "intrabar"); setTsgHardMult(p.hardMult);
    setTsgIvSlPct(p.ivSlPct); setTsgIvSlDelta(p.ivSlDelta); setTsgIvKeepHedge(!!p.ivKeepHedge);
    setTsgMinEntryIv(p.minEntryIv); setTsgTrailArm(p.trailArm); setTsgTrailGb(p.trailGb);
    setTsgLegs(Array.isArray(p.legs) && p.legs.length === 4 ? p.legs : d.legs);
    setTsgSkewMult(p.skewMult); setTsgShortSkewMult(p.shortSkewMult);
    setTsgBankTarget(p.bankTarget); setTsgBankMode(p.bankMode === "RESTRIKE" ? "RESTRIKE" : "SAME");
    setTsgBankMax(p.bankMax); setTsgBankCutoff(p.bankCutoff); setTsgDteMult(p.dteMult);
    setTsgAdjCe(p.adjCe); setTsgAdjPe(p.adjPe); setTsgAdjAfterIv(p.adjAfterIv !== false); setTsgAdjAfterSl(!!p.adjAfterSl);
    setTsgAdjTrailArm(p.adjTrailArm); setTsgAdjTrailGb(p.adjTrailGb);
  }, [strategyId]);
  const setTsgLeg = useCallback((idx, key, val) => {
    setTsgLegs((prev) => prev.map((l, i) => (i === idx ? { ...l, [key]: val } : l)));
  }, []);
  // ── TSG_V1 END ──

  // ── GC_V1 BEGIN ── first-candle breakout-retest (spot signal + SL, option
  // execution). Shared exec fields are hidden for GC — everything it reads
  // is defined here.
  const isGC = strategyId === "GC_V1";
  const [gcExitTime, setGcExitTime] = useState(gcSaved.exitTime ?? "15:15");
  const [gcMaxTrades, setGcMaxTrades] = useState(gcSaved.maxTrades ?? 4);
  const [gcPremMax, setGcPremMax] = useState(gcSaved.premMax ?? 200);
  const [gcLots, setGcLots] = useState(gcSaved.lots ?? 1);
  const [gcMode, setGcMode] = useState(gcSaved.mode === "SELL" ? "SELL" : "BUY");
  const [gcMaxProfitDay, setGcMaxProfitDay] = useState(gcSaved.maxProfitDay ?? 0);
  const [gcMaxLossDay, setGcMaxLossDay] = useState(gcSaved.maxLossDay ?? 0);
  const [gcTf, setGcTf] = useState([1, 3, 5, 10, 15].includes(Number(gcSaved.tf)) ? Number(gcSaved.tf) : 1);
  const [gcSignalMode, setGcSignalMode] = useState(gcSaved.signalMode === "first" ? "first" : "latest");   // ── GC_SIGNAL_MODE (D4) ──
  const [gcSlLookback, setGcSlLookback] = useState(gcSaved.slLookback ?? 10);
  const [gcC1RangePct, setGcC1RangePct] = useState(gcSaved.c1RangePct ?? 0.3);   // ── GC_C1_RANGE_GATE ── % of prev close; 0 = off
  const [gcC1Skip, setGcC1Skip] = useState(gcSaved.c1Skip ?? 0);   // ── GC_C1_SKIP ── 0 = true opening candle
  const [gcMaxSlPct, setGcMaxSlPct] = useState(gcSaved.maxSlPct ?? 0.3);   // ── GC_SL_CAP ── % of prev close; 0 = off
  const [gcEntryCutoff, setGcEntryCutoff] = useState(gcSaved.entryCutoff ?? "13:00");   // ── GC_ENTRY_CUTOFF ──
  const [gcHedgePremMax, setGcHedgePremMax] = useState(gcSaved.hedgePremMax ?? 5);   // ── GC_HEDGE ── SELL only; 0 = off
  const [gcMaxLossTrade, setGcMaxLossTrade] = useState(gcSaved.maxLossTrade ?? 0);   // ── GC_TRADE_CAPS ──
  const [gcMaxProfitTrade, setGcMaxProfitTrade] = useState(gcSaved.maxProfitTrade ?? 0);
  const [gcMaxLossMonth, setGcMaxLossMonth] = useState(gcSaved.maxLossMonth ?? 0);   // ── GC_MONTH_CAP ── ₹; 0 = off
  // ── GC_STOCK_MODE UI REMOVED (2026-08-15) ── DIXON exploration closed: no
  // per-strike edge survived costs. Backend stock mode (underlying/lot_size/
  // min_entry_volume/premium_max_pct/strike_selection/atm_offset/hedge_offset
  // config keys) stays fully functional for API/queue use; the form is
  // NIFTY-clean. Chips/paramLine/compare rows keep rendering old stock runs.
  // ── GC_MARGIN_ESTIMATE ── live basket preview via the shared GENERIC_LEGS
  // route (SELL mode; representative PE side — the traded side flips with
  // the signal day to day, SPAN is near-symmetric).
  const [gcMargin, setGcMargin] = useState(null);
  const [gcMarginBusy, setGcMarginBusy] = useState(false);
  const fetchGcMargin = useCallback(async () => {
    setGcMarginBusy(true); setGcMargin(null);
    try {
      const legs = [{ side: "PE", action: "SELL", premium_max: Number(gcPremMax) || 0, lots: Number(gcLots) || 0 }];
      if (Number(gcHedgePremMax) > 0) legs.push({ side: "PE", action: "BUY", premium_max: Number(gcHedgePremMax) || 0, lots: Number(gcLots) || 0 });
      const r = await apiCall("/api/backtest/margin-estimate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ legs }),
      });
      setGcMargin(r);
    } catch (e) { setGcMargin({ ok: false, error: String(e.message || e) }); }
    finally { setGcMarginBusy(false); }
  }, [gcPremMax, gcHedgePremMax, gcLots]);
  useEffect(() => {
    try { localStorage.setItem(GC_LS_KEY, JSON.stringify({ exitTime: gcExitTime, maxTrades: gcMaxTrades, premMax: gcPremMax, lots: gcLots, mode: gcMode, maxProfitDay: gcMaxProfitDay, maxLossDay: gcMaxLossDay, tf: gcTf, signalMode: gcSignalMode, slLookback: gcSlLookback, c1RangePct: gcC1RangePct, c1Skip: gcC1Skip, maxSlPct: gcMaxSlPct, entryCutoff: gcEntryCutoff, hedgePremMax: gcHedgePremMax, maxLossTrade: gcMaxLossTrade, maxProfitTrade: gcMaxProfitTrade, maxLossMonth: gcMaxLossMonth })); } catch { /* ignore */ }
  }, [gcExitTime, gcMaxTrades, gcPremMax, gcLots, gcMode, gcMaxProfitDay, gcMaxLossDay, gcTf, gcSignalMode, gcSlLookback, gcC1RangePct, gcC1Skip, gcMaxSlPct, gcEntryCutoff, gcHedgePremMax, gcMaxLossTrade, gcMaxProfitTrade, gcMaxLossMonth]);
  // ── GC_V1 END ──
  // ── TMA_V1 BEGIN ── triple-EMA (5/13/89 @5m); C1/C2 fully independent
  const isTMA = strategyId === "TMA_V1";
  // ── SPREAD_V2 ── C1-only credit spread: SELL leg (monitored) + BUY hedge
  const [tmaTradeMode, setTmaTradeMode] = useState(tmaSaved.tradeMode ?? "INTRADAY");   // ── POSITIONAL ──
  const [tmaMtmCut, setTmaMtmCut] = useState(tmaSaved.mtmCut ?? false);   // ── NEG_MTM_EOD_CUT ──
  const [tmaSessStart, setTmaSessStart] = useState(tmaSaved.sessStart ?? "09:15");
  const [tmaWarmupDays, setTmaWarmupDays] = useState(tmaSaved.warmupDays ?? 3);   // ── TMA1_WARMUP_CFG ──
  const [tmaSessEnd, setTmaSessEnd] = useState(tmaSaved.sessEnd ?? "15:00");
  const [tmaExitTime, setTmaExitTime] = useState(tmaSaved.exitTime ?? "15:25");
  const [tmaSell, setTmaSell] = useState({ ...DEFAULT_TMA_SELL, ...(tmaSaved.sell || {}) });
  // ── SLTP_UNITS ── independent units (legacy shared key migrates both)
  const [tmaSlUnit, setTmaSlUnit] = useState(tmaSaved.slUnit ?? tmaSaved.slTpUnit ?? "PCT");
  const [tmaTpUnit, setTmaTpUnit] = useState(tmaSaved.tpUnit ?? tmaSaved.slTpUnit ?? "PCT");
  const [tmaBuy, setTmaBuy] = useState({ ...DEFAULT_TMA_BUY, ...(tmaSaved.buy || {}) });
  const [tmaMaxDay, setTmaMaxDay] = useState(tmaSaved.maxDay ?? 0);
  const [tmaWingMode, setTmaWingMode] = useState(tmaSaved.wingMode ?? "synthetic");
  // ── TMA_MARGIN_ESTIMATE ── live "today" basket-margin preview
  const [tmaMargin, setTmaMargin] = useState(null);
  const [tmaMarginBusy, setTmaMarginBusy] = useState(false);
  const fetchTmaMargin = useCallback(async () => {
    setTmaMarginBusy(true); setTmaMargin(null);
    try {
      const r = await apiCall("/api/backtest/margin-estimate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sell_premium_max: Number(tmaSell.premium_max) || 0,
          buy_premium_max: Number(tmaBuy.premium_max) || 0,
          sell_lots: Number(tmaSell.lots) || 0,
          buy_lots: Number(tmaBuy.lots) || 0,
          side: "PE",
        }),
      });
      setTmaMargin(r);
    } catch (e) { setTmaMargin({ ok: false, error: String(e.message || e) }); }
    finally { setTmaMarginBusy(false); }
  }, [tmaSell, tmaBuy]);
  useEffect(() => {
    try { localStorage.setItem(TMA_LS_KEY, JSON.stringify({ tradeMode: tmaTradeMode, mtmCut: tmaMtmCut, sessStart: tmaSessStart, warmupDays: tmaWarmupDays, sessEnd: tmaSessEnd, exitTime: tmaExitTime, sell: tmaSell, buy: tmaBuy, maxDay: tmaMaxDay, wingMode: tmaWingMode, slUnit: tmaSlUnit, tpUnit: tmaTpUnit })); } catch { /* ignore */ }
  }, [tmaTradeMode, tmaMtmCut, tmaSessStart, tmaWarmupDays, tmaSessEnd, tmaExitTime, tmaSell, tmaBuy, tmaMaxDay, tmaWingMode, tmaSlUnit, tmaTpUnit]);
  const setTmaLeg = useCallback((leg, key, val) => {
    (leg === "sell" ? setTmaSell : setTmaBuy)((c) => ({ ...c, [key]: val }));
  }, []);
  // ── TMA_V1 END ──
  // ── TMA_V2 BEGIN ── four-EMA STACK (13/55/89/144 @5m); ONE slot, both
  // directions; mode BUY (long trend side) | SELL (V1 spread mechanics);
  // optional 13/89 crossover exit (D3, default ON).
  const isTMA2 = strategyId === "TMA_V2";
  const [tma2Mode, setTma2Mode] = useState(tma2Saved.mode === "SELL" ? "SELL" : "BUY");
  const [tma2Xover, setTma2Xover] = useState(tma2Saved.xover ?? true);   // ── XOVER_TOGGLE ──
  // ── 2026-CHOP ── exit ref 89|55, extension gate (% of spot, 0=off),
  // EMA144 slope gate — all default-off ≡ original V2 semantics
  // ── EXIT_REF_CUSTOM ── any EMA period 14-250; 55/89 are presets. The
  // select drives a "custom" flag so a typed value isn't clobbered by
  // the preset options; the config always carries the NUMBER.
  const [tma2XoverRef, setTma2XoverRef] = useState(Number(tma2Saved.xoverRef) || 89);
  const [tma2RefCustom, setTma2RefCustom] = useState(
    tma2Saved.refCustom ?? ![55, 89].includes(Number(tma2Saved.xoverRef) || 89));
  const [tma2MaxExt, setTma2MaxExt] = useState(tma2Saved.maxExt ?? 0);
  // ── EXT_BAND ── floor on the 13-89 fan width (0=off): rejects stacks
  // that completed while the EMAs are still bunched (no trend yet)
  const [tma2MinExt, setTma2MinExt] = useState(tma2Saved.minExt ?? 0);
  const [tma2SlopeGate, setTma2SlopeGate] = useState(tma2Saved.slopeGate ?? false);
  // ── SL_STREAK_COOLDOWN ── K consecutive SLs → pause entries N days (0=off)
  const [tma2StreakK, setTma2StreakK] = useState(tma2Saved.streakK ?? 0);
  const [tma2CdDays, setTma2CdDays] = useState(tma2Saved.cdDays ?? 5);
  // ── MAX_LOSS_PER_TRADE ── ₹ cap → tighter SL level on the monitored leg (0=off)
  const [tma2MaxLoss, setTma2MaxLoss] = useState(tma2Saved.maxLoss ?? 0);
  // ── TMA2_ENTRY_SLIP_20261109 ── adverse entry fill on the main leg (0 = off)
  const [tma2SlipPts, setTma2SlipPts] = useState(tma2Saved.slipPts ?? 0);
  const [tma2SlipPct, setTma2SlipPct] = useState(tma2Saved.slipPct ?? 0);
  const [tma2EntryFill, setTma2EntryFill] = useState(tma2Saved.entryFill ?? "NEXT_CLOSE");   // ── TMA2_ENTRY_FILL_20261109 ──
  const [tma2DteMult, setTma2DteMult] = useState(tma2Saved.dteMult ?? "");   // ── TMA2_DTE_LOTS_20260922 ──
  const [tma2TradeMode, setTma2TradeMode] = useState(tma2Saved.tradeMode ?? "INTRADAY");   // ── POSITIONAL ──
  const [tma2MtmCut, setTma2MtmCut] = useState(tma2Saved.mtmCut ?? true);   // ── NEG_MTM_EOD_CUT ── ── TMA2_CUT_DEFAULT_20261215 ── ON unless saved
  const [tma2Rules, setTma2Rules] = useState({ ...TMA2_TREND_RULES_SUGGESTED, ...(tma2Saved.rules || {}) });   // ── TMA2_DEFAULTS_TR_20261211 ── first run: Suggested   // ── TMA2_TREND_RULES_20261211 ──
  const [tma2Kick, setTma2Kick] = useState({ enabled: true, premium_max: 120, ...(tma2Saved.kick || {}) });   // ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216)
  const [tma2SessStart, setTma2SessStart] = useState(tma2Saved.sessStart ?? "09:15");
  const [tma2SessEnd, setTma2SessEnd] = useState(tma2Saved.sessEnd ?? "15:10");   // ── TMA2_DEFAULTS_TR_20261211 ──
  const [tma2ExitTime, setTma2ExitTime] = useState(tma2Saved.exitTime ?? "15:25");
  const [tma2Main, setTma2Main] = useState({ ...DEFAULT_TMA2_MAIN, ...(tma2Saved.main || {}) });
  const [tma2SlUnit, setTma2SlUnit] = useState(tma2Saved.slUnit ?? "PCT");   // ── SLTP_UNITS ──
  const [tma2TpUnit, setTma2TpUnit] = useState(tma2Saved.tpUnit ?? "PCT");
  const [tma2Hedge, setTma2Hedge] = useState({ ...DEFAULT_TMA2_HEDGE, ...(tma2Saved.hedge || {}) });
  const [tma2MaxDay, setTma2MaxDay] = useState(tma2Saved.maxDay ?? 0);
  const [tma2WingMode, setTma2WingMode] = useState(tma2Saved.wingMode ?? "synthetic");
  // ── TMA2_MARGIN_ESTIMATE ── live "today" basket-margin preview (SELL only)
  const [tma2Margin, setTma2Margin] = useState(null);
  const [tma2MarginBusy, setTma2MarginBusy] = useState(false);
  const fetchTma2Margin = useCallback(async () => {
    setTma2MarginBusy(true); setTma2Margin(null);
    try {
      const r = await apiCall("/api/backtest/margin-estimate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sell_premium_max: Number(tma2Main.premium_max) || 0,
          buy_premium_max: Number(tma2Hedge.premium_max) || 0,
          sell_lots: Number(tma2Main.lots) || 0,
          buy_lots: Number(tma2Hedge.lots) || 0,
          side: "PE",
        }),
      });
      setTma2Margin(r);
    } catch (e) { setTma2Margin({ ok: false, error: String(e.message || e) }); }
    finally { setTma2MarginBusy(false); }
  }, [tma2Main, tma2Hedge]);
  useEffect(() => {
    try { localStorage.setItem(TMA2_LS_KEY, JSON.stringify({ mode: tma2Mode, xover: tma2Xover, xoverRef: tma2XoverRef, refCustom: tma2RefCustom, maxExt: tma2MaxExt, minExt: tma2MinExt, slopeGate: tma2SlopeGate, streakK: tma2StreakK, cdDays: tma2CdDays, maxLoss: tma2MaxLoss, slipPts: tma2SlipPts, slipPct: tma2SlipPct, entryFill: tma2EntryFill, dteMult: tma2DteMult, tradeMode: tma2TradeMode, mtmCut: tma2MtmCut, rules: tma2Rules, kick: tma2Kick, sessStart: tma2SessStart, sessEnd: tma2SessEnd, exitTime: tma2ExitTime, main: tma2Main, hedge: tma2Hedge, maxDay: tma2MaxDay, wingMode: tma2WingMode, slUnit: tma2SlUnit, tpUnit: tma2TpUnit })); } catch { /* ignore */ }
  }, [tma2Mode, tma2Xover, tma2XoverRef, tma2RefCustom, tma2MaxExt, tma2MinExt, tma2SlopeGate, tma2StreakK, tma2CdDays, tma2MaxLoss, tma2SlipPts, tma2SlipPct, tma2EntryFill, tma2DteMult, tma2TradeMode, tma2MtmCut, tma2Rules, tma2Kick, tma2SessStart, tma2SessEnd, tma2ExitTime, tma2Main, tma2Hedge, tma2MaxDay, tma2WingMode, tma2SlUnit, tma2TpUnit]);
  const setTma2Leg = useCallback((leg, key, val) => {
    (leg === "main" ? setTma2Main : setTma2Hedge)((c) => ({ ...c, [key]: val }));
  }, []);
  // ── TMA_V2 END ──

  // ── VAP_V1 BEGIN ── anchored VWAP on the OPTION premium. One CE and one
  // PE contract are picked at selection_time and HELD all day (the VWAP
  // anchor belongs to a specific contract). BUY trades the signal side;
  // SELL trades the OPPOSITE side + a same-side deeper-OTM hedge, so the
  // state machine watches one series while SL/TP sit on another.
  const isVAP = strategyId === "VAP_V1";
  const [vapMode, setVapMode] = useState(vapSaved.mode === "SELL" ? "SELL" : "BUY");
  const [vapSigPrem, setVapSigPrem] = useState(vapSaved.sigPrem ?? 200);
  const [vapMinPrem, setVapMinPrem] = useState(vapSaved.minPrem ?? 60);
  const [vapSelTime, setVapSelTime] = useState(vapSaved.selTime ?? "09:20");
  const [vapBothSides, setVapBothSides] = useState(vapSaved.bothSides ?? true);
  const [vapArmFirst, setVapArmFirst] = useState(vapSaved.armFirst ?? false);
  const [vapBuffer, setVapBuffer] = useState(vapSaved.buffer ?? 0);
  const [vapSlMode, setVapSlMode] = useState(vapSaved.slMode ?? "PCT");
  const [vapSlPct, setVapSlPct] = useState(vapSaved.slPct ?? 25);
  const [vapAtrPeriod, setVapAtrPeriod] = useState(vapSaved.atrPeriod ?? 6);
  const [vapAtrMult, setVapAtrMult] = useState(vapSaved.atrMult ?? 1.5);
  const [vapMaxSl, setVapMaxSl] = useState(vapSaved.maxSl ?? 35);
  const [vapTpMode, setVapTpMode] = useState(vapSaved.tpMode ?? "RR");
  const [vapRr, setVapRr] = useState(vapSaved.rr ?? 1.5);
  const [vapTpPct, setVapTpPct] = useState(vapSaved.tpPct ?? 40);
  const [vapSessStart, setVapSessStart] = useState(vapSaved.sessStart ?? "09:30");
  const [vapSessEnd, setVapSessEnd] = useState(vapSaved.sessEnd ?? "14:45");
  const [vapExitTime, setVapExitTime] = useState(vapSaved.exitTime ?? "15:15");
  const [vapMain, setVapMain] = useState({ ...DEFAULT_VAP_MAIN, ...(vapSaved.main || {}) });
  const [vapHedge, setVapHedge] = useState({ ...DEFAULT_VAP_HEDGE, ...(vapSaved.hedge || {}) });
  const [vapMaxDay, setVapMaxDay] = useState(vapSaved.maxDay ?? 3);
  const [vapWingMode, setVapWingMode] = useState(vapSaved.wingMode ?? "synthetic");
  // ── SL_GRACE_20260820 ── suspend the SL for the first N minutes after
  // entry (TP stays armed, EOD always applies). 0 = off.
  const [vapGrace, setVapGrace] = useState(vapSaved.grace ?? 0);
  const [vapGraceDis, setVapGraceDis] = useState(vapSaved.graceDis ?? 0);
  // ── ENTRY_FILTERS_20260820 ── option-premium EMA + break-bar volume.
  // Both gate ENTRY only; neither may block a leg from re-arming.
  const [vapEmaPeriod, setVapEmaPeriod] = useState(vapSaved.emaPeriod ?? 0);
  const [vapEmaBasis, setVapEmaBasis] = useState(vapSaved.emaBasis ?? 1);
  const [vapVolMult, setVapVolMult] = useState(vapSaved.volMult ?? 0);
  const [vapVolLookback, setVapVolLookback] = useState(vapSaved.volLookback ?? 12);
  useEffect(() => {
    try { localStorage.setItem(VAP_LS_KEY, JSON.stringify({ mode: vapMode, sigPrem: vapSigPrem, minPrem: vapMinPrem, selTime: vapSelTime, bothSides: vapBothSides, armFirst: vapArmFirst, buffer: vapBuffer, slMode: vapSlMode, slPct: vapSlPct, atrPeriod: vapAtrPeriod, atrMult: vapAtrMult, maxSl: vapMaxSl, tpMode: vapTpMode, rr: vapRr, tpPct: vapTpPct, sessStart: vapSessStart, sessEnd: vapSessEnd, exitTime: vapExitTime, main: vapMain, hedge: vapHedge, maxDay: vapMaxDay, wingMode: vapWingMode, grace: vapGrace, graceDis: vapGraceDis, emaPeriod: vapEmaPeriod, emaBasis: vapEmaBasis, volMult: vapVolMult, volLookback: vapVolLookback })); } catch { /* ignore */ }
  }, [vapMode, vapSigPrem, vapMinPrem, vapSelTime, vapBothSides, vapArmFirst, vapBuffer, vapSlMode, vapSlPct, vapAtrPeriod, vapAtrMult, vapMaxSl, vapTpMode, vapRr, vapTpPct, vapSessStart, vapSessEnd, vapExitTime, vapMain, vapHedge, vapMaxDay, vapWingMode, vapGrace, vapGraceDis, vapEmaPeriod, vapEmaBasis, vapVolMult, vapVolLookback]);
  const setVapLeg = useCallback((leg, key, val) => {
    (leg === "main" ? setVapMain : setVapHedge)((c) => ({ ...c, [key]: val }));
  }, []);
  // ── VAP_V1 END ──

  // ── VET_V1 BEGIN ── dual-EMA trend follower with an SMA±ATR regime
  // filter (Pine "Vivek Equity Tool" parity port). SPOT signals at 5m or
  // 15m; option BUYING on the weekly (index) or monthly (stock) chain.
  // POSITIONS CARRY OVERNIGHT by default — this is the only backtest
  // strategy on the page that does. EOD square, SL and TP are OPTIONAL
  // overlays, all OFF in the baseline config so the naked signal is what
  // gets measured first.
  const isVET = strategyId === "VET_V1";
  const [vetTf, setVetTf] = useState(vetSaved.tf ?? 5);
  const [vetEma1] = useState(vetSaved.ema1 ?? 10);   // ── UI_TRIM ── frozen: swept, default won
  const [vetEma2] = useState(vetSaved.ema2 ?? 20);   // ── UI_TRIM ──
  const [vetTrendLen, setVetTrendLen] = useState(vetSaved.trendLen ?? 40);
  const [vetRangeLen] = useState(vetSaved.rangeLen ?? 0.618);   // ── UI_TRIM ──
  const [vetDir] = useState(vetSaved.dir ?? "BOTH");   // ── UI_TRIM ──
  const [vetWarmup, setVetWarmup] = useState(vetSaved.warmup ?? 10);
  const [vetStartState, setVetStartState] = useState(vetSaved.startState ?? true);
  const [vetUnderlying, setVetUnderlying] = useState(vetSaved.underlying ?? "NIFTY");
  const [vetLotSize, setVetLotSize] = useState(vetSaved.lotSize ?? 0);
  const [vetLots, setVetLots] = useState(vetSaved.lots ?? 1);
  // ── LEG_ACTION ── BUY expresses the signal with long options; SELL
  // expresses the SAME signal with short options on the opposite side.
  const [vetLegAction, setVetLegAction] = useState(vetSaved.legAction ?? "BUY");
  // ── HEDGE_LEG ── SELL-mode protective wing; ignored when buying.
  const [vetHedgeMax, setVetHedgeMax] = useState(vetSaved.hedgeMax ?? 4);   // ── VET_DEFAULTS_ED3_20261210 ── (was 5)
  const [vetStrikeSel, setVetStrikeSel] = useState(vetSaved.strikeSel ?? "atm");
  const [vetAtmOffset, setVetAtmOffset] = useState(vetSaved.atmOffset ?? 0);
  // ── SPOT_RELATIVE_SELECTION ── offset and premium band expressed as a
  // % of SPOT so they keep their meaning as the underlying re-rates.
  const [vetAtmOffsetPct, setVetAtmOffsetPct] = useState(vetSaved.atmOffsetPct ?? 0);
  const [vetPremPctMin, setVetPremPctMin] = useState(vetSaved.premPctMin ?? 0);
  const [vetPremPctMax, setVetPremPctMax] = useState(vetSaved.premPctMax ?? 0);
  const [vetMaxDte, setVetMaxDte] = useState(vetSaved.maxDte ?? 0);
  const [vetPremMin, setVetPremMin] = useState(vetSaved.premMin ?? 0);
  const [vetPremMax, setVetPremMax] = useState(vetSaved.premMax ?? 0);
  const [vetMinVol, setVetMinVol] = useState(vetSaved.minVol ?? 0);
  // ── STOCK_SCREENER_UI_20260828 ── optional daily equity screener gate
  const [vetScrOn, setVetScrOn] = useState(vetSaved.scrOn ?? false);
  const [vetScrEmaFast, setVetScrEmaFast] = useState(vetSaved.scrEmaFast ?? 10);
  const [vetScrEmaSlow, setVetScrEmaSlow] = useState(vetSaved.scrEmaSlow ?? 20);
  const [vetScrSmaTrend, setVetScrSmaTrend] = useState(vetSaved.scrSmaTrend ?? 40);
  const [vetScrVolSma, setVetScrVolSma] = useState(vetSaved.scrVolSma ?? 10);
  const [vetScrMinVolume, setVetScrMinVolume] = useState(vetSaved.scrMinVolume ?? 2000000);
  const [vetScrWindow, setVetScrWindow] = useState(vetSaved.scrWindow ?? 1);
  const [vetRollover, setVetRollover] = useState(vetSaved.rollover ?? true);
  const [vetRollTime, setVetRollTime] = useState(vetSaved.rollTime ?? "15:00");
  const [vetMinDte, setVetMinDte] = useState(vetSaved.minDte ?? 0);
  const [vetSlPct, setVetSlPct] = useState(vetSaved.slPct ?? 0);
  const [vetTpPct, setVetTpPct] = useState(vetSaved.tpPct ?? 0);
  const [vetEodSquare, setVetEodSquare] = useState(vetSaved.eodSquare ?? false);
  const [vetExitTime, setVetExitTime] = useState(vetSaved.exitTime ?? "15:15");
  const [vetEntryCutoff, setVetEntryCutoff] = useState(vetSaved.entryCutoff ?? "14:30");   // ── VET_ED31_20261213 ── (was 15:30 = off; Bible Ed. 3.1)
  const [vetMaxTrades, setVetMaxTrades] = useState(vetSaved.maxTrades ?? 2);   // ── VET_ED31_20261213 ── (was 0; Bible Ed. 3.1)
  // ── VET_FLIP_GUARD_20261207 ── opening flip guard (TD-163)
  // ── VET_FG_LIVE_20261209 ── on 09:25–11:00 unless this form saved another choice
  const [vetFlipGuard, setVetFlipGuard] = useState(vetSaved.flipGuard ?? true);
  const [vetFlipStart, setVetFlipStart] = useState(vetSaved.flipStart ?? "09:25");
  const [vetFlipEnd, setVetFlipEnd] = useState(vetSaved.flipEnd ?? "11:00");
  const [vetDayCap, setVetDayCap] = useState(vetSaved.dayCap ?? 0);   // ── DAILY_MTM_CAP ──
  const [vetReenterForced, setVetReenterForced] = useState(vetSaved.reenterForced ?? true);
  const [vetReenterSltp, setVetReenterSltp] = useState(vetSaved.reenterSltp ?? false);
  const [vetDteMult, setVetDteMult] = useState(vetSaved.dteMult ?? "");   // ── VET_DTE_LOTS_20261005 ──
  const [vetAtmOffsetDte, setVetAtmOffsetDte] = useState(vetSaved.atmOffsetDte ?? "0:0, 4+:-3");   // ── VET_STRIKE_DTE_20261210 ── ── VET_DEFAULTS_ED3_20261210 ── Suggested by default (was blank)
  useEffect(() => {
    try { localStorage.setItem(VET_LS_KEY, JSON.stringify({ tf: vetTf, ema1: vetEma1, ema2: vetEma2, trendLen: vetTrendLen, rangeLen: vetRangeLen, dir: vetDir, warmup: vetWarmup, startState: vetStartState, underlying: vetUnderlying, lotSize: vetLotSize, lots: vetLots, legAction: vetLegAction, hedgeMax: vetHedgeMax, strikeSel: vetStrikeSel, atmOffset: vetAtmOffset, atmOffsetPct: vetAtmOffsetPct, premPctMin: vetPremPctMin, premPctMax: vetPremPctMax, maxDte: vetMaxDte, premMin: vetPremMin, premMax: vetPremMax, minVol: vetMinVol, scrOn: vetScrOn, scrEmaFast: vetScrEmaFast, scrEmaSlow: vetScrEmaSlow, scrSmaTrend: vetScrSmaTrend, scrVolSma: vetScrVolSma, scrMinVolume: vetScrMinVolume, scrWindow: vetScrWindow, rollover: vetRollover, rollTime: vetRollTime, minDte: vetMinDte, slPct: vetSlPct, tpPct: vetTpPct, eodSquare: vetEodSquare, exitTime: vetExitTime, entryCutoff: vetEntryCutoff, maxTrades: vetMaxTrades, dayCap: vetDayCap, reenterForced: vetReenterForced, reenterSltp: vetReenterSltp, dteMult: vetDteMult, atmOffsetDte: vetAtmOffsetDte, flipGuard: vetFlipGuard, flipStart: vetFlipStart, flipEnd: vetFlipEnd })); } catch { /* ignore */ }
  }, [vetFlipGuard, vetFlipStart, vetFlipEnd, vetTf, vetEma1, vetEma2, vetTrendLen, vetRangeLen, vetDir, vetWarmup, vetStartState, vetUnderlying, vetLotSize, vetLots, vetLegAction, vetHedgeMax, vetStrikeSel, vetAtmOffset, vetAtmOffsetPct, vetPremPctMin, vetPremPctMax, vetMaxDte, vetPremMin, vetPremMax, vetMinVol, vetRollover, vetRollTime, vetMinDte, vetSlPct, vetTpPct, vetEodSquare, vetExitTime, vetEntryCutoff, vetMaxTrades, vetDayCap, vetReenterForced, vetReenterSltp, vetDteMult, vetAtmOffsetDte, vetScrOn, vetScrEmaFast, vetScrEmaSlow, vetScrSmaTrend, vetScrVolSma, vetScrMinVolume, vetScrWindow]);
  // ── VET_V1 END ──

  // ── CBO_V1_UI_20260829 BEGIN ── previous-candle breakout on index SPOT.
  // A forming tf bar that touches or crosses the PREVIOUS bar's high (or
  // low) triggers, detected on 1m sub-bars and filled at the next 1m open.
  // SL is a SPOT level — the reference bar's other extreme. TP is an
  // OPTION premium move. Nothing carries overnight.
  const isCBO = strategyId === "CBO_V1";
  const [cboTf, setCboTf] = useState(cboSaved.tf ?? 5);
  const [cboTriggerSrc, setCboTriggerSrc] = useState(cboSaved.triggerSrc ?? "high");
  const [cboBothPolicy, setCboBothPolicy] = useState(cboSaved.bothPolicy ?? "pessimistic");
  const [cboBuffer, setCboBuffer] = useState(cboSaved.buffer ?? 0);
  const [cboMinRefRange, setCboMinRefRange] = useState(cboSaved.minRefRange ?? 0);
  const [cboRequireFullRef, setCboRequireFullRef] = useState(cboSaved.requireFullRef ?? false);
  const [cboDirection, setCboDirection] = useState(cboSaved.direction ?? "BOTH");
  const [cboLegAction, setCboLegAction] = useState(cboSaved.legAction ?? "BUY");
  const [cboPremMin, setCboPremMin] = useState(cboSaved.premMin ?? 100);
  const [cboPremMax, setCboPremMax] = useState(cboSaved.premMax ?? 200);
  const [cboLots, setCboLots] = useState(cboSaved.lots ?? 1);
  const [cboLotSize, setCboLotSize] = useState(cboSaved.lotSize ?? 0);
  const [cboTargetMode, setCboTargetMode] = useState(cboSaved.targetMode ?? "abs");
  const [cboTargetValue, setCboTargetValue] = useState(cboSaved.targetValue ?? 10);
  // ── CBO_PREM_SL_UI_20260830 ── premium stop, ADDITIVE to the spot-level stop
  // (tighter-wins). off = spot stop only, byte-identical baseline.
  const [cboSlMode, setCboSlMode] = useState(cboSaved.slMode ?? "off");
  const [cboSlValue, setCboSlValue] = useState(cboSaved.slValue ?? 0);
  // ── CBO_D10_FILTERS_UI_20260830 ── D10 fill-through ε + VWAP filter + EMA gate.
  const [cboTpEps, setCboTpEps] = useState(cboSaved.tpEps ?? 0);
  const [cboVwapOn, setCboVwapOn] = useState(cboSaved.vwapOn ?? false);
  const [cboVwapMin, setCboVwapMin] = useState(cboSaved.vwapMin ?? 0);
  const [cboVwapInvert, setCboVwapInvert] = useState(cboSaved.vwapInvert ?? false);
  const [cboEmaOn, setCboEmaOn] = useState(cboSaved.emaOn ?? false);
  const [cboEmaPeriod, setCboEmaPeriod] = useState(cboSaved.emaPeriod ?? 144);
  const [cboEmaSlopeWin, setCboEmaSlopeWin] = useState(cboSaved.emaSlopeWin ?? 10);
  const [cboEmaMinSlope, setCboEmaMinSlope] = useState(cboSaved.emaMinSlope ?? 0);
  const [cboEmaInvert, setCboEmaInvert] = useState(cboSaved.emaInvert ?? false);
  const [cboSessStart, setCboSessStart] = useState(cboSaved.sessStart ?? "09:20");
  const [cboSessEnd, setCboSessEnd] = useState(cboSaved.sessEnd ?? "15:00");
  const [cboEodTime, setCboEodTime] = useState(cboSaved.eodTime ?? "15:15");
  const [cboMaxTrades, setCboMaxTrades] = useState(cboSaved.maxTrades ?? 0);
  const [cboMtmLoss, setCboMtmLoss] = useState(cboSaved.mtmLoss ?? 0);
  const [cboMtmProfit, setCboMtmProfit] = useState(cboSaved.mtmProfit ?? 0);
  // ── CBO_MONTH_BREAKER_UI_20260830 ── calendar-month circuit breakers (profile objective:
  // worst month and losing streak bounded BY CONSTRUCTION).
  const [cboMonthLoss, setCboMonthLoss] = useState(cboSaved.monthLoss ?? 0);
  const [cboMonthLock, setCboMonthLock] = useState(cboSaved.monthLock ?? 0);
  const [cboMtmIncludeOpen, setCboMtmIncludeOpen] = useState(cboSaved.mtmIncludeOpen ?? true);
  const [cboCooldown, setCboCooldown] = useState(cboSaved.cooldown ?? 0);
  const [cboSkipExpiry, setCboSkipExpiry] = useState(cboSaved.skipExpiry ?? false);
  const [cboSkewOn, setCboSkewOn] = useState(cboSaved.skewOn ?? false);
  const [cboSkewMin, setCboSkewMin] = useState(cboSaved.skewMin ?? 0);
  const [cboSkewInvert, setCboSkewInvert] = useState(cboSaved.skewInvert ?? false);
  const [cboSkewParity, setCboSkewParity] = useState(cboSaved.skewParity ?? false);
  const [cboSkewCarry, setCboSkewCarry] = useState(cboSaved.skewCarry ?? 6.5);
  useEffect(() => {
    try { localStorage.setItem(CBO_LS_KEY, JSON.stringify({ tf: cboTf, triggerSrc: cboTriggerSrc, bothPolicy: cboBothPolicy, buffer: cboBuffer, minRefRange: cboMinRefRange, requireFullRef: cboRequireFullRef, direction: cboDirection, legAction: cboLegAction, premMin: cboPremMin, premMax: cboPremMax, lots: cboLots, lotSize: cboLotSize, targetMode: cboTargetMode, targetValue: cboTargetValue, slMode: cboSlMode, slValue: cboSlValue, tpEps: cboTpEps, vwapOn: cboVwapOn, vwapMin: cboVwapMin, vwapInvert: cboVwapInvert, emaOn: cboEmaOn, emaPeriod: cboEmaPeriod, emaSlopeWin: cboEmaSlopeWin, emaMinSlope: cboEmaMinSlope, emaInvert: cboEmaInvert, sessStart: cboSessStart, sessEnd: cboSessEnd, eodTime: cboEodTime, maxTrades: cboMaxTrades, mtmLoss: cboMtmLoss, mtmProfit: cboMtmProfit, monthLoss: cboMonthLoss, monthLock: cboMonthLock, mtmIncludeOpen: cboMtmIncludeOpen, cooldown: cboCooldown, skipExpiry: cboSkipExpiry, skewOn: cboSkewOn, skewMin: cboSkewMin, skewInvert: cboSkewInvert, skewParity: cboSkewParity, skewCarry: cboSkewCarry })); } catch { /* ignore */ }
  }, [cboTf, cboTriggerSrc, cboBothPolicy, cboBuffer, cboMinRefRange, cboRequireFullRef, cboDirection, cboLegAction, cboPremMin, cboPremMax, cboLots, cboLotSize, cboTargetMode, cboTargetValue, cboSlMode, cboSlValue, cboTpEps, cboVwapOn, cboVwapMin, cboVwapInvert, cboEmaOn, cboEmaPeriod, cboEmaSlopeWin, cboEmaMinSlope, cboEmaInvert, cboSessStart, cboSessEnd, cboEodTime, cboMaxTrades, cboMtmLoss, cboMtmProfit, cboMonthLoss, cboMonthLock, cboMtmIncludeOpen, cboCooldown, cboSkipExpiry, cboSkewOn, cboSkewMin, cboSkewInvert, cboSkewParity, cboSkewCarry]);
  // ── CBO_V1_UI_20260829 END ──
  // ── BRK_V1_UI_20260830 BEGIN ── 09:25 premium breakout scalp. At select_time pick
  // the CE and PE nearest-BELOW select_below; from entry_first to
  // entry_last, the first side whose 1m CLOSE holds >= break_above fills
  // at that minute's open. Premium SL/TP, optional trail, EOD square-off.
  const isBRK = strategyId === "BRK_V1";
  const [brkSelTime, setBrkSelTime] = useState(brkSaved.selTime ?? "09:25");
  const [brkSelBelow, setBrkSelBelow] = useState(brkSaved.selBelow ?? 180);
  const [brkSelMin, setBrkSelMin] = useState(brkSaved.selMin ?? 0);
  const [brkBreak, setBrkBreak] = useState(brkSaved.brk ?? 180);
  const [brkSustain, setBrkSustain] = useState(brkSaved.sustain ?? 1);
  const [brkFirst, setBrkFirst] = useState(brkSaved.first ?? "09:30");
  const [brkLast, setBrkLast] = useState(brkSaved.last ?? "09:35");
  const [brkBoth, setBrkBoth] = useState(brkSaved.both ?? "first");
  const [brkSl, setBrkSl] = useState(brkSaved.sl ?? 20);
  const [brkTp, setBrkTp] = useState(brkSaved.tp ?? 40);
  // ── BRK_V1_UI_TRIM_20260902 ── trail + time-stop fields removed from the panel per the
  // 2026-09-02 seal (falsified in D3). The runner keeps the knobs; sweeps
  // and raw config remain the research surface.
  const [brkFb, setBrkFb] = useState(brkSaved.fb ?? false);            // ── BRK_V1_FALLBACK_20260831 ──
  const [brkFbMin, setBrkFbMin] = useState(brkSaved.fbMin ?? 0);       // ── BRK_V1_FALLBACK_20260831 ──
  const [brkS2, setBrkS2] = useState(brkSaved.s2 ?? false);            // ── BRK_V1_S2_20260831 ──
  const [brkS2Sel, setBrkS2Sel] = useState(brkSaved.s2Sel ?? "10:25"); // ── BRK_V1_S2_20260831 ──
  const [brkS2First, setBrkS2First] = useState(brkSaved.s2First ?? "10:30"); // ── BRK_V1_S2_20260831 ──
  const [brkS2Last, setBrkS2Last] = useState(brkSaved.s2Last ?? "10:30");    // ── BRK_V1_S2_20260831 ──
  const [brkS2Flat, setBrkS2Flat] = useState(brkSaved.s2Flat ?? true);       // ── BRK_V1_S2_20260831 ──
  const [brkS2Loss, setBrkS2Loss] = useState(brkSaved.s2Loss ?? false);      // ── BRK_V1_S2_20260831 ──
  const [brkEod, setBrkEod] = useState(brkSaved.eod ?? "15:15");
  const [brkLots, setBrkLots] = useState(brkSaved.lots ?? 1);
  const [brkLotSize, setBrkLotSize] = useState(brkSaved.lotSize ?? 0);
  const [brkSkipExpiry, setBrkSkipExpiry] = useState(brkSaved.skipExpiry ?? false);
  const [brkDteMult, setBrkDteMult] = useState(brkSaved.dteMult ?? "");   // ── DTE_LOT_MULT_20260911 ──
  useEffect(() => {
    try { localStorage.setItem(BRK_LS_KEY, JSON.stringify({ selTime: brkSelTime, selBelow: brkSelBelow, selMin: brkSelMin, brk: brkBreak, sustain: brkSustain, first: brkFirst, last: brkLast, both: brkBoth, sl: brkSl, tp: brkTp, fb: brkFb, fbMin: brkFbMin, s2: brkS2, s2Sel: brkS2Sel, s2First: brkS2First, s2Last: brkS2Last, s2Flat: brkS2Flat, s2Loss: brkS2Loss, eod: brkEod, lots: brkLots, lotSize: brkLotSize, skipExpiry: brkSkipExpiry, dteMult: brkDteMult })); } catch { /* ignore */ }
  }, [brkSelTime, brkSelBelow, brkSelMin, brkBreak, brkSustain, brkFirst, brkLast, brkBoth, brkSl, brkTp, brkFb, brkFbMin, brkS2, brkS2Sel, brkS2First, brkS2Last, brkS2Flat, brkS2Loss, brkEod, brkLots, brkLotSize, brkSkipExpiry, brkDteMult]);   // ── DTE_LOT_MULT_20260911 ──
  // ── BRK_V1_UI_20260830 END ──
  // ── ORB_UICLEAN_20260903 ── ORV_V1 retired from the picker (rejected 2026-09-03; see docs/rejected book). Backend arms, describeConfig and paramFormat retained so historical runs stay reproducible and readable.
  // ── ORB_V1_UI_20260903 BEGIN ── static ORB breakout ("Outrider"). The
  // MIRROR of ORV: a touch of the ORB high buys CE (continuation), a touch
  // of the ORB low buys PE. CBO entry/exit conventions; per-side re-arm
  // only after a tf close back inside the range.
  const isORB = strategyId === "ORB_V1";
  // ── STFC_OPT_20260913 BEGIN ── SuperTrend flip-confirm ("STFC"). Spot
  // signals on tf bars, ATM±offset weekly option BUY, premium SL/TP and a
  // candle-close or N-minute time exit. Port of the TradingView indicator
  // and the Crypto Lab engine (kept in parity).
  const isSTFC = strategyId === "STFC_V1";
  const [stfcTf, setStfcTf] = useState(stfcSaved.tf ?? 3);
  const [stfcLen, setStfcLen] = useState(stfcSaved.len ?? 10);
  const [stfcMult, setStfcMult] = useState(stfcSaved.mult ?? 2);
  const [stfcDir, setStfcDir] = useState(stfcSaved.dir ?? "BOTH");
  const [stfcOffset, setStfcOffset] = useState(stfcSaved.offset ?? 0);
  const [stfcPremMin, setStfcPremMin] = useState(stfcSaved.premMin ?? 0);
  const [stfcPremMax, setStfcPremMax] = useState(stfcSaved.premMax ?? 0);
  // ── STFC_SPOT_20260913 ── exit basis: levels on the INDEX (spot) or on the premium.
  const [stfcBasis, setStfcBasis] = useState(stfcSaved.basis ?? "spot");
  const [stfcSlTrig, setStfcSlTrig] = useState(stfcSaved.slTrig ?? "touch");
  const [stfcSlFill, setStfcSlFill] = useState(stfcSaved.slFill ?? "low");
  const [stfcTpFill, setStfcTpFill] = useState(stfcSaved.tpFill ?? "close");
  const [stfcSlMode, setStfcSlMode] = useState(stfcSaved.slMode ?? "pct");
  const [stfcSlVal, setStfcSlVal] = useState(stfcSaved.slVal ?? (stfcSaved.basis === "premium" ? 20 : 0.1));
  const [stfcTpMode, setStfcTpMode] = useState(stfcSaved.tpMode ?? "pct");
  const [stfcTpVal, setStfcTpVal] = useState(stfcSaved.tpVal ?? (stfcSaved.basis === "premium" ? 30 : 0.3));
  const [stfcExitMode, setStfcExitMode] = useState(stfcSaved.exitMode ?? "candle");
  const [stfcHold, setStfcHold] = useState(stfcSaved.hold ?? 5);
  const [stfcBlockTime, setStfcBlockTime] = useState(stfcSaved.blockTime ?? "15:00");
  const [stfcEod, setStfcEod] = useState(stfcSaved.eod ?? "15:20");
  const [stfcMaxDay, setStfcMaxDay] = useState(stfcSaved.maxDay ?? 0);
  const [stfcLots, setStfcLots] = useState(stfcSaved.lots ?? 1);
  const [stfcLotSize, setStfcLotSize] = useState(stfcSaved.lotSize ?? 0);
  const [stfcSkipExpiry, setStfcSkipExpiry] = useState(stfcSaved.skipExpiry ?? false);
  const [stfcDteMult, setStfcDteMult] = useState(stfcSaved.dteMult ?? "");
  useEffect(() => {
    try { localStorage.setItem(STFC_LS_KEY, JSON.stringify({ tf: stfcTf, len: stfcLen, mult: stfcMult, dir: stfcDir, offset: stfcOffset, premMin: stfcPremMin, premMax: stfcPremMax, basis: stfcBasis, slTrig: stfcSlTrig, slFill: stfcSlFill, tpFill: stfcTpFill, slMode: stfcSlMode, slVal: stfcSlVal, tpMode: stfcTpMode, tpVal: stfcTpVal, exitMode: stfcExitMode, hold: stfcHold, blockTime: stfcBlockTime, eod: stfcEod, maxDay: stfcMaxDay, lots: stfcLots, lotSize: stfcLotSize, skipExpiry: stfcSkipExpiry, dteMult: stfcDteMult })); } catch { /* ignore */ }
  }, [stfcTf, stfcLen, stfcMult, stfcDir, stfcOffset, stfcPremMin, stfcPremMax, stfcBasis, stfcSlTrig, stfcSlFill, stfcTpFill, stfcSlMode, stfcSlVal, stfcTpMode, stfcTpVal, stfcExitMode, stfcHold, stfcBlockTime, stfcEod, stfcMaxDay, stfcLots, stfcLotSize, stfcSkipExpiry, stfcDteMult]);   // ── STFC_SPOT_20260913 ──
  // ── STFC_OPT_20260913 END ──
  // ── EMC_V1_20261011 BEGIN ── EMA 9/21 spot cross → option EMA trigger ("Ember").
  // Spot 5m EMA cross (candle close) arms a CE/PE picked by premium band; the
  // option's own EMA pair buys it. Every field the runner reads lives here.
  const isEMC = strategyId === "EMC_V1";
  const [emcSpotTf, setEmcSpotTf] = useState(emcSaved.spotTf ?? 5);
  const [emcOptTf, setEmcOptTf] = useState(emcSaved.optTf ?? 5);
  const [emcFast, setEmcFast] = useState(emcSaved.fast ?? 7);   // ── EMC_FORM_EDE_20261215 ── Bible Ed E
  const [emcSlow, setEmcSlow] = useState(emcSaved.slow ?? 20);
  const [emcOptCheck, setEmcOptCheck] = useState(emcSaved.optCheck ?? "intrabar");
  const [emcDir, setEmcDir] = useState(emcSaved.dir ?? "BOTH");
  const [emcSelMin, setEmcSelMin] = useState(emcSaved.selMin ?? 150);
  const [emcSelMax, setEmcSelMax] = useState(emcSaved.selMax ?? 200);
  const [emcSelPick, setEmcSelPick] = useState(emcSaved.selPick ?? "highest");
  const [emcFill, setEmcFill] = useState(emcSaved.fill ?? "next_open");
  const [emcOptMinBars, setEmcOptMinBars] = useState(emcSaved.optMinBars ?? 0);
  const [emcOptWarm, setEmcOptWarm] = useState(emcSaved.optWarm ?? 3);
  const [emcSl, setEmcSl] = useState(emcSaved.sl ?? 31);
  const [emcTp, setEmcTp] = useState(emcSaved.tp ?? 100);
  const [emcTrailOn, setEmcTrailOn] = useState(emcSaved.trailOn ?? false);
  const [emcTrailTrig, setEmcTrailTrig] = useState(emcSaved.trailTrig ?? 20);
  const [emcTrailGap, setEmcTrailGap] = useState(emcSaved.trailGap ?? 15);
  const [emcXover, setEmcXover] = useState(emcSaved.xover ?? true);
  const [emcCutoff, setEmcCutoff] = useState(emcSaved.cutoff ?? "14:00");
  const [emcEod, setEmcEod] = useState(emcSaved.eod ?? "15:15");
  const [emcMaxDay, setEmcMaxDay] = useState(emcSaved.maxDay ?? 0);
  const [emcMaxLoss, setEmcMaxLoss] = useState(emcSaved.maxLoss ?? 4);
  const [emcLots, setEmcLots] = useState(emcSaved.lots ?? 1);
  const [emcLotSize, setEmcLotSize] = useState(emcSaved.lotSize ?? 0);
  const [emcSkipExpiry, setEmcSkipExpiry] = useState(emcSaved.skipExpiry ?? false);
  const [emcDteMult, setEmcDteMult] = useState(emcSaved.dteMult ?? "");
  const [emcGapCross, setEmcGapCross] = useState(emcSaved.gapCross ?? true);
  const [emcSkipFrom, setEmcSkipFrom] = useState(emcSaved.skipFrom ?? "09:30");   // ── EMC_V1_BLACKOUT_20261011 ── arming blackout [from, to)
  const [emcSkipTo, setEmcSkipTo] = useState(emcSaved.skipTo ?? "11:00");
  const [emcCarry, setEmcCarry] = useState(emcSaved.carry ?? false);
  // ── EMC_E_SEAL_20261212 ── Edition E rules (blank / off = the 2026-10-11 seal)
  const [emcArmHyst, setEmcArmHyst] = useState(emcSaved.armHyst ?? 0.0075);
  const [emcRearmTp, setEmcRearmTp] = useState(emcSaved.rearmTp ?? true);
  const [emcBlkNoEntry, setEmcBlkNoEntry] = useState(emcSaved.blkNoEntry ?? true);
  const [emcExpSl, setEmcExpSl] = useState(emcSaved.expSl ?? 18);
  const [emcExpCutoff, setEmcExpCutoff] = useState(emcSaved.expCutoff ?? "13:15");
  // ── EMC_SELL_20261012 ── leg action + optional protective wing (backtest only)
  const [emcLeg, setEmcLeg] = useState(emcSaved.leg ?? "BUY");
  const [emcHedgeOn, setEmcHedgeOn] = useState(emcSaved.hedgeOn ?? false);
  const [emcHedgeMax, setEmcHedgeMax] = useState(emcSaved.hedgeMax ?? 5);
  const [emcHedgeSynth, setEmcHedgeSynth] = useState(emcSaved.hedgeSynth ?? true);   // ── EMC_CARRY_20261012 ── backtest-only carry overnight   // ── EMC_V1_FIX1_20261011 ── count first-candle (overnight-gap) crosses
  useEffect(() => {
    try { localStorage.setItem(EMC_LS_KEY, JSON.stringify({ ed: "E", spotTf: emcSpotTf, optTf: emcOptTf, fast: emcFast, slow: emcSlow, optCheck: emcOptCheck, dir: emcDir, selMin: emcSelMin, selMax: emcSelMax, selPick: emcSelPick, fill: emcFill, optMinBars: emcOptMinBars, optWarm: emcOptWarm, sl: emcSl, tp: emcTp, trailOn: emcTrailOn, trailTrig: emcTrailTrig, trailGap: emcTrailGap, xover: emcXover, cutoff: emcCutoff, eod: emcEod, maxDay: emcMaxDay, maxLoss: emcMaxLoss, lots: emcLots, lotSize: emcLotSize, skipExpiry: emcSkipExpiry, dteMult: emcDteMult, gapCross: emcGapCross, skipFrom: emcSkipFrom, skipTo: emcSkipTo, carry: emcCarry, leg: emcLeg, hedgeOn: emcHedgeOn, hedgeMax: emcHedgeMax, hedgeSynth: emcHedgeSynth, armHyst: emcArmHyst, rearmTp: emcRearmTp, blkNoEntry: emcBlkNoEntry, expSl: emcExpSl, expCutoff: emcExpCutoff })); } catch { /* ignore */ }
  }, [emcSpotTf, emcOptTf, emcFast, emcSlow, emcOptCheck, emcDir, emcSelMin, emcSelMax, emcSelPick, emcFill, emcOptMinBars, emcOptWarm, emcSl, emcTp, emcTrailOn, emcTrailTrig, emcTrailGap, emcXover, emcCutoff, emcEod, emcMaxDay, emcMaxLoss, emcLots, emcLotSize, emcSkipExpiry, emcDteMult, emcGapCross, emcSkipFrom, emcSkipTo, emcCarry, emcLeg, emcHedgeOn, emcHedgeMax, emcHedgeSynth, emcArmHyst, emcRearmTp, emcBlkNoEntry, emcExpSl, emcExpCutoff]);   // ── EMC_E_SEAL_20261212 ──   /* ── EMC_SELL_20261012 ── */   // ── EMC_V1_BLACKOUT_20261011 ── ── EMC_CARRY_20261012 ──   // ── EMC_V1_FIX1_20261011 ──
  // ── EMC_V1_20261011 END ──
  // ── IC3_BACKTEST_20261205 BEGIN ── one state object (buildConfig dep: ic3)
  const isIC3 = strategyId === "IC_V3";
  const [ic3, setIc3] = useState(ic3Saved);
  const setIc3F = useCallback((k, v) => setIc3((p) => ({ ...p, [k]: v })), []);
  useEffect(() => {
    try { localStorage.setItem(IC3_LS_KEY, JSON.stringify(ic3)); } catch { /* ignore */ }
  }, [ic3]);
  // ── IC3_BACKTEST_20261205 END ──
  const [orbOrbMin, setOrbOrbMin] = useState(orbSaved.orbMin ?? 90);
  // ── FVG_V1_20260916 BEGIN ── Fair Value Gap / Inverse FVG ("Fissure").
  // 5m SPOT displacement gaps, 1m rejection-close retest entry, ATM weekly
  // CE BUY, structural spot stop (1m-close trigger), timed exit. Sealed
  // 2026-09-16 after five lab rounds (docs/FVG_V1_BIBLE.md); the defaults
  // below ARE the sealed config. Shared premium/RR/session/lots fields are
  // hidden — everything the runner reads is defined here.
  const isFVG = strategyId === "FVG_V1";
  const [fvgTf, setFvgTf] = useState(fvgSaved.tf ?? 5);
  const [fvgDisp, setFvgDisp] = useState(fvgSaved.disp ?? 1.5);
  const [fvgGap, setFvgGap] = useState(fvgSaved.gap ?? 0.15);
  const [fvgAtrLen, setFvgAtrLen] = useState(fvgSaved.atrLen ?? 14);
  const [fvgFib, setFvgFib] = useState(fvgSaved.fib ?? false);
  const [fvgFvgOn, setFvgFvgOn] = useState(fvgSaved.fvgOn ?? true);
  const [fvgIfvgOn, setFvgIfvgOn] = useState(fvgSaved.ifvgOn ?? true);
  const [fvgDir, setFvgDir] = useState(fvgSaved.dir ?? "CE");
  const [fvgMaxAge, setFvgMaxAge] = useState(fvgSaved.maxAge ?? 12);
  const [fvgOffset, setFvgOffset] = useState(fvgSaved.offset ?? 0);
  const [fvgPremMin, setFvgPremMin] = useState(fvgSaved.premMin ?? 0);
  const [fvgPremMax, setFvgPremMax] = useState(fvgSaved.premMax ?? 0);
  const [fvgSlMin, setFvgSlMin] = useState(fvgSaved.slMin ?? 15);
  const [fvgSlMaxAtr, setFvgSlMaxAtr] = useState(fvgSaved.slMaxAtr ?? 3);
  const [fvgSlBuf, setFvgSlBuf] = useState(fvgSaved.slBuf ?? 0.1);
  const [fvgSlTrig, setFvgSlTrig] = useState(fvgSaved.slTrig ?? "close");
  const [fvgSlFill, setFvgSlFill] = useState(fvgSaved.slFill ?? "low");
  const [fvgTpMode, setFvgTpMode] = useState(fvgSaved.tpMode ?? "off");
  const [fvgTpRr, setFvgTpRr] = useState(fvgSaved.tpRr ?? 3);
  const [fvgBeRr, setFvgBeRr] = useState(fvgSaved.beRr ?? 0);
  const [fvgHold, setFvgHold] = useState(fvgSaved.hold ?? 60);
  const [fvgFrom, setFvgFrom] = useState(fvgSaved.from ?? "09:30");
  const [fvgUntil, setFvgUntil] = useState(fvgSaved.until ?? "11:00");
  const [fvgEod, setFvgEod] = useState(fvgSaved.eod ?? "15:20");
  const [fvgMaxDay, setFvgMaxDay] = useState(fvgSaved.maxDay ?? 1);
  const [fvgDteMin, setFvgDteMin] = useState(fvgSaved.dteMin ?? 0);
  const [fvgDteMax, setFvgDteMax] = useState(fvgSaved.dteMax ?? 99);
  const [fvgSkipExpiry, setFvgSkipExpiry] = useState(fvgSaved.skipExpiry ?? true);
  const [fvgLots, setFvgLots] = useState(fvgSaved.lots ?? 1);
  const [fvgLotSize, setFvgLotSize] = useState(fvgSaved.lotSize ?? 0);
  const [fvgDteMult, setFvgDteMult] = useState(fvgSaved.dteMult ?? "");
  const [fvgMode, setFvgMode] = useState(fvgSaved.mode ?? "fvg");
  useEffect(() => {
    try { localStorage.setItem(FVG_LS_KEY, JSON.stringify({ tf: fvgTf, disp: fvgDisp, gap: fvgGap, atrLen: fvgAtrLen, fib: fvgFib, fvgOn: fvgFvgOn, ifvgOn: fvgIfvgOn, dir: fvgDir, maxAge: fvgMaxAge, offset: fvgOffset, premMin: fvgPremMin, premMax: fvgPremMax, slMin: fvgSlMin, slMaxAtr: fvgSlMaxAtr, slBuf: fvgSlBuf, slTrig: fvgSlTrig, slFill: fvgSlFill, tpMode: fvgTpMode, tpRr: fvgTpRr, beRr: fvgBeRr, hold: fvgHold, from: fvgFrom, until: fvgUntil, eod: fvgEod, maxDay: fvgMaxDay, dteMin: fvgDteMin, dteMax: fvgDteMax, skipExpiry: fvgSkipExpiry, lots: fvgLots, lotSize: fvgLotSize, dteMult: fvgDteMult, mode: fvgMode })); } catch { /* ignore */ }
  }, [fvgTf, fvgDisp, fvgGap, fvgAtrLen, fvgFib, fvgFvgOn, fvgIfvgOn, fvgDir, fvgMaxAge, fvgOffset, fvgPremMin, fvgPremMax, fvgSlMin, fvgSlMaxAtr, fvgSlBuf, fvgSlTrig, fvgSlFill, fvgTpMode, fvgTpRr, fvgBeRr, fvgHold, fvgFrom, fvgUntil, fvgEod, fvgMaxDay, fvgDteMin, fvgDteMax, fvgSkipExpiry, fvgLots, fvgLotSize, fvgDteMult, fvgMode]);
  // ── FVG_V1_20260916 END ──
  const [orbTrigger, setOrbTrigger] = useState(orbSaved.trigger ?? "high");
  const [orbPremMax, setOrbPremMax] = useState(orbSaved.premMax ?? 200);
  const [orbPremMin, setOrbPremMin] = useState(orbSaved.premMin ?? 100);
  const [orbTargetMode, setOrbTargetMode] = useState(orbSaved.targetMode ?? "abs");
  const [orbTargetVal, setOrbTargetVal] = useState(orbSaved.targetVal ?? 10);
  const [orbSlMode, setOrbSlMode] = useState(orbSaved.slMode ?? "range");
  const [orbSlPts, setOrbSlPts] = useState(orbSaved.slPts ?? 30);
  const [orbSlFill, setOrbSlFill] = useState(orbSaved.slFill ?? "low");   // ── ORB_SLFILL_20260903 ──
  const [orbSlTrig, setOrbSlTrig] = useState(orbSaved.slTrig ?? "touch");   // ── ORB_SLTRIG_20260903 ──
  const [orbSlDistMode, setOrbSlDistMode] = useState(orbSaved.slDistMode ?? "pts");   // ── ORB_PCT_20260903 ──
  const [orbPremSlMode, setOrbPremSlMode] = useState(orbSaved.premSlMode ?? "off");
  const [orbPremSlVal, setOrbPremSlVal] = useState(orbSaved.premSlVal ?? 0);
  const [orbBlockTime, setOrbBlockTime] = useState(orbSaved.blockTime ?? "14:30");
  const [orbMaxDay, setOrbMaxDay] = useState(orbSaved.maxDay ?? 2);
  const [orbMaxSide, setOrbMaxSide] = useState(orbSaved.maxSide ?? 1);
  const [orbEod, setOrbEod] = useState(orbSaved.eod ?? "15:15");
  const [orbLots, setOrbLots] = useState(orbSaved.lots ?? 1);
  const [orbLotSize, setOrbLotSize] = useState(orbSaved.lotSize ?? 0);
  const [orbSkipExpiry, setOrbSkipExpiry] = useState(orbSaved.skipExpiry ?? false);
  const [orbDteMult, setOrbDteMult] = useState(orbSaved.dteMult ?? "");   // ── DTE_LOT_MULT_20260911 ──
  useEffect(() => {
    try { localStorage.setItem(ORB_LS_KEY, JSON.stringify({ orbMin: orbOrbMin, trigger: orbTrigger, premMax: orbPremMax, premMin: orbPremMin, targetMode: orbTargetMode, targetVal: orbTargetVal, slMode: orbSlMode, slPts: orbSlPts, slFill: orbSlFill, slTrig: orbSlTrig, slDistMode: orbSlDistMode, premSlMode: orbPremSlMode, premSlVal: orbPremSlVal, blockTime: orbBlockTime, maxDay: orbMaxDay, maxSide: orbMaxSide, eod: orbEod, lots: orbLots, lotSize: orbLotSize, skipExpiry: orbSkipExpiry, dteMult: orbDteMult })); } catch { /* ignore */ }
  }, [orbOrbMin, orbTrigger, orbPremMax, orbPremMin, orbTargetMode, orbTargetVal, orbSlMode, orbSlPts, orbSlFill, orbSlTrig, orbSlDistMode, orbPremSlMode, orbPremSlVal, orbBlockTime, orbMaxDay, orbMaxSide, orbEod, orbLots, orbLotSize, orbSkipExpiry, orbDteMult]);   // ── DTE_LOT_MULT_20260911 ──
  // ── ORB_V1_UI_20260903 END ──
  // "run" = the existing run+config+results view; "compare" = the analytics tool
  const [pageView, setPageView] = useState("run");

  // ── Dhan backfill (NIFTY expired weeklies) ──
  const [dhanRunning, setDhanRunning] = useState(false);
  const [dhanStatus, setDhanStatus] = useState(null);
  const [dhanError, setDhanError] = useState(null);
  const [dhanCancelling, setDhanCancelling] = useState(false);
  const [dhanFrom, setDhanFrom] = useState(saved.dhanFrom || "");
  const [dhanTo, setDhanTo] = useState(saved.dhanTo || "");
  const dhanPoll = useRef(null);
  // ── SPOT_BACKFILL ──
  const [spotRunning, setSpotRunning] = useState(false);
  const [spotStatus, setSpotStatus] = useState(null);
  const [spotError, setSpotError] = useState(null);
  const [spotCancelling, setSpotCancelling] = useState(false);
  const spotPoll = useRef(null);

  // ── Coverage ──
  const [coverage, setCoverage] = useState(null);

  // ── Form ──
  const [dateFrom, setDateFrom] = useState(saved.dateFrom || "");
  // ── LOT_COMP_20260924 ── compounding fields (blank/0 = off → keys omitted)
  const [compStep, setCompStep] = useState(() => loadLotComp().step ?? "");
  const [compAdd, setCompAdd] = useState(() => loadLotComp().add ?? "");
  const [compMax, setCompMax] = useState(() => loadLotComp().max ?? "");   // ── LOT_COMP_MAX_20260924 ──
  const [compScaleRs, setCompScaleRs] = useState(() => loadLotComp().scaleRs ?? true);   // ── LOT_COMP_MAX_20260924 ──
  const [compMode, setCompMode] = useState(() => (loadLotComp().mode === "equity" ? "equity" : "calendar"));   // ── LOT_COMP_EQ_20260924 ──
  const [compCpl, setCompCpl] = useState(() => loadLotComp().cpl ?? "");   // ── LOT_COMP_EQ_20260924 ── capital per lot (₹)
  const [compDd, setCompDd] = useState(() => loadLotComp().dd ?? "");   // ── LOT_COMP_DD_20260924 ── max DD % of equity peak
  const [compDdMode, setCompDdMode] = useState(() => (loadLotComp().ddMode === "proportional" ? "proportional" : "hard"));   // ── LOT_COMP_DD2_20260924 ──
  const [compDdRel, setCompDdRel] = useState(() => String(loadLotComp().ddRel ?? "100"));   // ── LOT_COMP_DD2_20260924 ── release % of the drawdown
  const [compTax, setCompTax] = useState(() => loadLotComp().tax ?? "");   // ── LOT_COMP_TAX_20260924 ── tax % withdrawn each FY
  useEffect(() => {
    try { localStorage.setItem(LOT_COMP_LS_KEY, JSON.stringify({ step: compStep, add: compAdd, max: compMax, scaleRs: compScaleRs, mode: compMode, cpl: compCpl, dd: compDd, ddMode: compDdMode, ddRel: compDdRel, tax: compTax })); } catch { /* ignore */ }
  }, [compStep, compAdd, compMax, compScaleRs, compMode, compCpl, compDd, compDdMode, compDdRel, compTax]);
  const [dateTo, setDateTo] = useState(saved.dateTo || "");
  const [premiumMin, setPremiumMin] = useState(saved.premiumMin ?? 150);
  const [premiumMax, setPremiumMax] = useState(saved.premiumMax ?? 200);
  const [rr, setRr] = useState(saved.rr ?? 1.0);
  const [minSl, setMinSl] = useState(saved.minSl ?? 5);
  const [maxSl, setMaxSl] = useState(saved.maxSl ?? 0);
  const [riskMaxSl, setRiskMaxSl] = useState(saved.riskMaxSl ?? 0);
  // ── SCALP_V1_BT_FILTERS_UI_20260823 ── V1-only backtest entry filters.
  // Defaults mirror backend strategy_loader defaults (OFF / 12:00–14:00 / 0).
  const [v1BoEnabled, setV1BoEnabled] = useState(saved.v1BoEnabled ?? false);
  const [v1BoStart, setV1BoStart] = useState(saved.v1BoStart ?? "12:00");
  const [v1BoEnd, setV1BoEnd] = useState(saved.v1BoEnd ?? "14:00");
  const [v1MaxTradesDay, setV1MaxTradesDay] = useState(saved.v1MaxTradesDay ?? 0);
  // ── SCALP_V1_PARALLEL_20260823 ── backtest speed knob; results identical.
  const [v1Workers, setV1Workers] = useState(saved.v1Workers ?? 4);
  const [v3Workers, setV3Workers] = useState(saved.v3Workers ?? 4);   // ── SCALP_V3_PARALLEL_20260826 ──
  const [v3TpMult, setV3TpMult] = useState(saved.v3TpMult ?? 1);   // ── SCALP_V3_TPMULT_20260826 ──
  // ── SCALP_V3_EMA_GATE_20260826 ── defaults are V1's sealed 89/30/1 as
  // HYPOTHESES for V3 (buy-side economics may want different numbers).
  const [v3EmaGate, setV3EmaGate] = useState(saved.v3EmaGate ?? false);
  const [v3EmaPeriod, setV3EmaPeriod] = useState(saved.v3EmaPeriod ?? 89);
  const [v3EmaLookback, setV3EmaLookback] = useState(saved.v3EmaLookback ?? 30);
  const [v3EmaMinSlope, setV3EmaMinSlope] = useState(saved.v3EmaMinSlope ?? 1);
  const [v3Confirm, setV3Confirm] = useState(saved.v3Confirm ?? false);   // ── SCALP_V3_CONFIRM_20260826 ──
  // ── SCALP_V1_ENTRY_SIZING_20260823 ── D8.2 sizing + D8.3 spread gate.
  const [v1RiskSizing, setV1RiskSizing] = useState(saved.v1RiskSizing ?? false);
  const [v1RupeeRisk, setV1RupeeRisk] = useState(saved.v1RupeeRisk ?? 13000);
  const [v1MaxSpread, setV1MaxSpread] = useState(saved.v1MaxSpread ?? 0);
  // ── SCALP_V1_EMA_GATE_20260824 ── D10.1 gate + D10.2 TP multiplier.
  const [v1EmaGate, setV1EmaGate] = useState(saved.v1EmaGate ?? false);
  const [v1EmaPeriod, setV1EmaPeriod] = useState(saved.v1EmaPeriod ?? 144);
  const [v1EmaLookback, setV1EmaLookback] = useState(saved.v1EmaLookback ?? 30);
  const [v1EmaMinSlope, setV1EmaMinSlope] = useState(saved.v1EmaMinSlope ?? 0);
  const [v1TpMult, setV1TpMult] = useState(saved.v1TpMult ?? 1);
  // ── SCALP_V1_MTM_STOP_20260824 ──
  const [v1MtmLoss, setV1MtmLoss] = useState(saved.v1MtmLoss ?? 0);
  // ── SCALP_V1_HEDGE_LEG_20260824 ──
  const [v1Hedge, setV1Hedge] = useState(saved.v1Hedge ?? false);
  const [v1HedgeMaxPrem, setV1HedgeMaxPrem] = useState(saved.v1HedgeMaxPrem ?? 8);
  // ── SCALP_V1_VWAP_20260825 ──
  const [v1Vwap, setV1Vwap] = useState(saved.v1Vwap ?? false);
  const [v1VwapMinBelow, setV1VwapMinBelow] = useState(saved.v1VwapMinBelow ?? 0);
  // ── SCALP_V1_ATM_SKEW_20260826 ──
  const [v1AtmSkew, setV1AtmSkew] = useState(saved.v1AtmSkew ?? false);
  const [v1AtmSkewMin, setV1AtmSkewMin] = useState(saved.v1AtmSkewMin ?? 0);
  // ── SCALP_V1_ATM_SKEW_FLIP_20260826 ── direction of the skew rule.
  const [v1AtmSkewInvert, setV1AtmSkewInvert] = useState(saved.v1AtmSkewInvert ?? false);
  // ── SCALP_V1_UI_TIDY_20260827 ── parity-adjust controls removed
  // (falsified idea #13); backend keys retained for historical runs.
  const [hedgeSl, setHedgeSl] = useState(saved.hedgeSl ?? 20);
  // ── V3_RISK_LIMITS ── daily/monthly ₹ P&L guards (SCALP_V3 only; 0 = off)
  const [v3DayMaxLoss, setV3DayMaxLoss] = useState(saved.v3DayMaxLoss ?? 0);
  const [v3DayMaxProfit, setV3DayMaxProfit] = useState(saved.v3DayMaxProfit ?? 0);
  const [v3MonMaxLoss, setV3MonMaxLoss] = useState(saved.v3MonMaxLoss ?? 0);
  const [v3MonMaxProfit, setV3MonMaxProfit] = useState(saved.v3MonMaxProfit ?? 0);
  // ── V3_TRADE_COUNT_LIMITS ── per-day trade-count caps (0 = off)
  const [v3MaxTradesDay, setV3MaxTradesDay] = useState(saved.v3MaxTradesDay ?? 0);
  const [v3MaxTradesSide, setV3MaxTradesSide] = useState(saved.v3MaxTradesSide ?? 0);

  const [sessStart, setSessStart] = useState(saved.sessStart || "09:30");
  const [sessEnd, setSessEnd] = useState(saved.sessEnd || "15:20");
  const [lots, setLots] = useState(saved.lots ?? 10);

  // ── V5-specific (option-buying: absolute SL/TP points + session MTM caps + side) ──
  const [slPoints, setSlPoints] = useState(saved.slPoints ?? 0);
  const [tpPoints, setTpPoints] = useState(saved.tpPoints ?? 0);
  const [v5Tf, setV5Tf] = useState(saved.v5Tf ?? 3);   // ── V5_TIMEFRAME ──
  // ── SCALP_V5_EOD_UI_20260825 ── "" = legacy (day's last candle, ~15:30);
  // "HH:MM" = live-parity square-off. type="text" per the Tauri/WebKit rule.
  const [v5EodTime, setV5EodTime] = useState(saved.v5EodTime ?? "");
  const [maxLoss, setMaxLoss] = useState(saved.maxLoss ?? 0);
  const [maxProfit, setMaxProfit] = useState(saved.maxProfit ?? 0);
  const [sideMode, setSideMode] = useState(saved.sideMode || "BOTH");

  // ── HA_V1-specific (Heikin Ashi option-buying: R:R + fixed-target override +
  //    per-side daily cap). HA's SL is the signal's red-candle low (not a
  //    user-set point value), so there is no SL field — only the target shape. ──
  const [haTargetOverride, setHaTargetOverride] = useState(saved.haTargetOverride ?? false);
  const [haTargetPoints, setHaTargetPoints] = useState(saved.haTargetPoints ?? 0);
  const [haMaxTradesPerSide, setHaMaxTradesPerSide] = useState(saved.haMaxTradesPerSide ?? 10);
  const [tpHoldExtra, setTpHoldExtra] = useState(saved.tpHoldExtra ?? 0);

  // ── HA_COND_FILTER BEGIN ── entry-condition multi-select (HA_V1 + HA_SELL).
  // Subset of COND1/COND2/COND3. The toggle NEVER lets the set go empty (an
  // empty selection is ambiguous — the backend treats it as ALL for
  // back-compat, so the UI never sends one). Invalid persisted values fall
  // back to the full set.
  const [haConds, setHaConds] = useState(() => {
    const s = Array.isArray(saved.haConds)
      ? saved.haConds.filter((c) => HA_ALL_CONDS.includes(c)) : [];
    return s.length ? s : [...HA_ALL_CONDS];
  });
  const toggleHaCond = useCallback((c) => {
    setHaConds((prev) => prev.includes(c)
      ? (prev.length > 1 ? prev.filter((x) => x !== c) : prev)   // never empty
      : [...HA_ALL_CONDS.filter((x) => prev.includes(x) || x === c)]); // keep canonical order
  }, []);
  // ── HA_COND_FILTER END ──

  // ── HA_BT_FORM_TRIM_20260922 ── C1 retrace + per-condition window form state removed (backtest-only
  // experiments, falsified). The runner keys cond1_retrace / condition_windows
  // are simply never emitted now; the runner's legacy path is bit-identical.
  // ── HA_DAILY_CAP ── optional total trades/day across both sides; 0 = off.
  const [maxTradesDay, setMaxTradesDay] = useState(saved.maxTradesDay ?? 0);

  // ── Run ──
  const [runRunning, setRunRunning] = useState(false);
  const [runStatus, setRunStatus] = useState(null);
  const [runError, setRunError] = useState(null);
  const [runCancelling, setRunCancelling] = useState(false);
  const [runId, setRunId] = useState(null);
  const [summary, setSummary] = useState(null);
  const [trades, setTrades] = useState([]);
  const [resultStrategy, setResultStrategy] = useState(strategyId);
  // ── RUN_PARAMS_DISPLAY ── config + period of the LOADED run, shown in the
  // results header so the numbers on screen are never divorced from the exact
  // parameters that produced them (the form above may have changed since).
  const [resultConfig, setResultConfig] = useState(null);
  const [resultMeta, setResultMeta] = useState(null);   // {date_from, date_to} when known
  const [replayTradeId, setReplayTradeId] = useState(null);   // ── TRADE_REPLAY_20260928 ── open replay modal
  const runPoll = useRef(null);

  // ── Results tab + CSV status ──
  const [resultTab, setResultTab] = useState("summary");
  // ── TABLE_CAP: cap RENDERED rows so a multi-year run (16k+ trades) doesn't
  //    freeze the UI. Analytics + CSV still use the FULL trade set — only the
  //    visible <table> is capped. "Show all" lets the user override on demand. ──
  const TABLE_CAP = 500;
  const [showAllRows, setShowAllRows] = useState(false);
  // ── Time-of-Day filter (interactive; filters by ENTRY ist-time) ──
  const [todStart, setTodStart] = useState("09:15");
  const [todEnd, setTodEnd] = useState("15:30");
  const [csvMsg, setCsvMsg] = useState(null);
  const containerRef = useRef(null);
  const [chartWidth, setChartWidth] = useState(800);

  useEffect(() => {
    if (resultTab !== "equity" || !containerRef.current) return;
    const ro = new ResizeObserver(([e]) => setChartWidth(Math.max(300, e.contentRect.width - 32)));
    ro.observe(containerRef.current);
    setChartWidth(Math.max(300, containerRef.current.offsetWidth - 32));
    return () => ro.disconnect();
  }, [resultTab]);

  useEffect(() => {
    saveParams({ strategyId, dateFrom, dateTo, premiumMin, premiumMax, rr,
      minSl, maxSl, riskMaxSl, hedgeSl, sessStart, sessEnd, lots, dhanFrom, dhanTo,
      v3DayMaxLoss, v3DayMaxProfit, v3MonMaxLoss, v3MonMaxProfit,   // ── V3_RISK_LIMITS ──
      v3MaxTradesDay, v3MaxTradesSide,   // ── V3_TRADE_COUNT_LIMITS ──
      v3Workers,   // ── SCALP_V3_PARALLEL_20260826 ──
      v3TpMult,   // ── SCALP_V3_TPMULT_20260826 ──
      v3EmaGate, v3EmaPeriod, v3EmaLookback, v3EmaMinSlope,   // ── SCALP_V3_EMA_GATE_20260826 ──
      v3Confirm,   // ── SCALP_V3_CONFIRM_20260826 ──
      slPoints, tpPoints, maxLoss, maxProfit, sideMode, v5Tf,
      v5EodTime,   // ── SCALP_V5_EOD_UI_20260825 ──
      haTargetOverride, haTargetPoints, haMaxTradesPerSide, tpHoldExtra,
      haConds,
      maxTradesDay,   // ── HA_DAILY_CAP ──
      v1BoEnabled, v1BoStart, v1BoEnd, v1MaxTradesDay,   // ── SCALP_V1_BT_FILTERS_UI_20260823 ──
      v1Workers,   // ── SCALP_V1_PARALLEL_20260823 ──
      v1RiskSizing, v1RupeeRisk, v1MaxSpread,   // ── SCALP_V1_ENTRY_SIZING_20260823 ──
      v1EmaGate, v1EmaPeriod, v1EmaLookback, v1EmaMinSlope, v1TpMult,   // ── SCALP_V1_EMA_GATE_20260824 ──
      v1MtmLoss,   // ── SCALP_V1_MTM_STOP_20260824 ──
      v1Hedge, v1HedgeMaxPrem,   // ── SCALP_V1_HEDGE_LEG_20260824 ──
      v1Vwap, v1VwapMinBelow,   // ── SCALP_V1_VWAP_20260825 ──
      v1AtmSkew, v1AtmSkewMin,   // ── SCALP_V1_ATM_SKEW_20260826 ──
      v1AtmSkewInvert });   // ── SCALP_V1_ATM_SKEW_FLIP_20260826 ──
  }, [strategyId, dateFrom, dateTo, premiumMin, premiumMax, rr, minSl, maxSl,
      v3DayMaxLoss, v3DayMaxProfit, v3MonMaxLoss, v3MonMaxProfit,   // ── V3_RISK_LIMITS ──
      v3MaxTradesDay, v3MaxTradesSide,   // ── V3_TRADE_COUNT_LIMITS ──
      v3Workers,   // ── SCALP_V3_PARALLEL_20260826 ──
      v3TpMult,   // ── SCALP_V3_TPMULT_20260826 ──
      v3EmaGate, v3EmaPeriod, v3EmaLookback, v3EmaMinSlope,   // ── SCALP_V3_EMA_GATE_20260826 ──
      v3Confirm,   // ── SCALP_V3_CONFIRM_20260826 ──
      riskMaxSl, hedgeSl, sessStart, sessEnd, lots, dhanFrom, dhanTo,
      slPoints, tpPoints, maxLoss, maxProfit, sideMode, v5Tf,
      v5EodTime,   // ── SCALP_V5_EOD_UI_20260825 ──
      haTargetOverride, haTargetPoints, haMaxTradesPerSide, tpHoldExtra,
      haConds,
      maxTradesDay,   // ── HA_DAILY_CAP ──
      v1BoEnabled, v1BoStart, v1BoEnd, v1MaxTradesDay,   // ── SCALP_V1_BT_FILTERS_UI_20260823 ──
      v1Workers,   // ── SCALP_V1_PARALLEL_20260823 ──
      v1RiskSizing, v1RupeeRisk, v1MaxSpread,   // ── SCALP_V1_ENTRY_SIZING_20260823 ──
      v1EmaGate, v1EmaPeriod, v1EmaLookback, v1EmaMinSlope, v1TpMult,   // ── SCALP_V1_EMA_GATE_20260824 ──
      v1MtmLoss,   // ── SCALP_V1_MTM_STOP_20260824 ──
      v1Hedge, v1HedgeMaxPrem,   // ── SCALP_V1_HEDGE_LEG_20260824 ──
      v1Vwap, v1VwapMinBelow,   // ── SCALP_V1_VWAP_20260825 ──
      v1AtmSkew, v1AtmSkewMin,   // ── SCALP_V1_ATM_SKEW_20260826 ──
      v1AtmSkewInvert]);   // ── SCALP_V1_ATM_SKEW_FLIP_20260826 ── stale-closure rule: saveParams reads it, so it lands here in the SAME commit

  const loadRunDetail = useCallback(async (rid) => {
    if (!rid) return;
    try {
      const d = await apiCall(`/api/backtest/runs/${rid}`);
      setRunId(rid);
      setSummary(d.summary || null);
      setTrades(d.trades || []);
      if (d.strategy_id) setResultStrategy(d.strategy_id);
      // ── RUN_PARAMS_DISPLAY ── tolerate either detail shape (top-level or meta)
      setResultConfig(d.config || d.meta?.config || null);
      const mf = d.date_from || d.meta?.date_from;
      const mt = d.date_to || d.meta?.date_to;
      setResultMeta(mf ? { date_from: mf, date_to: mt } : null);
    } catch { /* ignore */ }
  }, []);

  const buildConfigBase = useCallback((sid) => {   // ── LOT_COMP_20260924 ── wrapped by buildConfig below
    const v5 = sid === "SCALP_V5";
    const ha = sid === "HA_V1";   // ── HA_SELL_REMOVAL_20260922 ──
    const hedge = sid === "SCALP_V3";
    if (sid === "VAP_V1") {
      // ── VAP_V1 ── vwap + v1 is the describeConfig detection key —
      // disjoint from ema (TMA_V1), ema4 (TMA_V2), legs (PST), signal_tf.
      return {
        tf_minutes: 5,
        vwap: { source: "OPTION", price: "TYPICAL", anchor: "09:15" },
        mode: vapMode === "SELL" ? "SELL" : "BUY",
        signal_premium_max: Number(vapSigPrem) || 0,
        min_premium: Number(vapMinPrem) || 0,
        selection_time: vapSelTime,
        allow_both_sides: !!vapBothSides,
        require_arm_first: !!vapArmFirst,
        vwap_buffer_pct: Number(vapBuffer) || 0,
        ema_period: Number(vapEmaPeriod) || 0,               // ── ENTRY_FILTERS_20260820 ──
        ema_basis_minutes: Number(vapEmaBasis) || 1,
        vol_mult: Number(vapVolMult) || 0,
        vol_lookback: Number(vapVolLookback) || 12,
        sl_mode: vapSlMode,
        sl_pct: Number(vapSlPct) || 0,
        atr_period: Number(vapAtrPeriod) || 6,
        atr_mult: Number(vapAtrMult) || 0,
        max_sl_pct: Number(vapMaxSl) || 0,
        sl_grace_min: Number(vapGrace) || 0,               // ── SL_GRACE_20260820 ──
        sl_grace_disaster_pct: Number(vapGraceDis) || 0,
        tp_mode: vapTpMode,
        rr: Number(vapRr) || 0,
        tp_pct: Number(vapTpPct) || 0,
        session_start: vapSessStart,
        session_end: vapSessEnd,
        exit_time: vapExitTime,
        wing_mode: vapWingMode,
        v1: {
          main: { premium_max: Number(vapMain.premium_max) || 0, lots: Number(vapMain.lots) || 0 },
          hedge: { premium_max: Number(vapHedge.premium_max) || 0, lots: Number(vapHedge.lots) || 0 },
          max_trades_per_day: Number(vapMaxDay) || 0,
        },
      };
    }
    if (sid === "STFC_V1") {
      // ── STFC_OPT_20260913 ── st_len + st_mult is the describeConfig /
      // paramFormat detection key (no other config carries both).
      return {
        timeframe_minutes: Number(stfcTf) || 3,
        st_len: Number(stfcLen) || 10,
        st_mult: Number(stfcMult) || 2,
        direction: stfcDir,
        warmup_sessions: 3,
        strike_offset: Number(stfcOffset) || 0,
        premium_min: Number(stfcPremMin) || 0,
        premium_max: Number(stfcPremMax) || 0,
        exit_basis: stfcBasis,   // ── STFC_SPOT_20260913 ── premium | spot (always sent: a config WITHOUT it reproduces as premium)
        spot_sl_trigger: stfcSlTrig, spot_sl_fill: stfcSlFill, spot_tp_fill: stfcTpFill,
        sl_mode: stfcSlMode, sl_value: Number(stfcSlVal) || 0,
        tp_mode: stfcTpMode, tp_value: Number(stfcTpVal) || 0,
        exit_mode: stfcExitMode, hold_minutes: Number(stfcHold) || 5,
        entry_block_time: stfcBlockTime, eod_square_off: stfcEod,
        max_trades_per_day: Number(stfcMaxDay) || 0,
        lots: Number(stfcLots) || 1, lot_size: Number(stfcLotSize) || 0,
        skip_expiry_day: !!stfcSkipExpiry,
        dte_lot_mult: stfcDteMult || "",
      };
    }
    if (sid === "IC_V3") {
      // ── IC3_BACKTEST_20261205 ── entry_days + check_time = describeConfig key
      const leg = (id, opt, cap, lots, sl) => ({ id, action: "SELL", opt_type: opt,
        lots: Number(lots) || 0, premium_max: Number(cap) || 0, sl_val: Number(sl) || 0,
        sl_mode: ic3.slMode === "pts" ? "pts" : "pct" });
      return {
        entry_time: ic3.entryTime, check_time: ic3.checkTime,
        expiry_exit_time: ic3.expiryExitTime || ic3.checkTime,
        entry_days: Math.max(1, Number(ic3.entryDays) || 3),
        legs: [leg("L1", "CE", ic3.ceCap, ic3.ceLots, ic3.ceSl), leg("L2", "PE", ic3.peCap, ic3.peLots, ic3.peSl)],
        // ── IC3_HEDGED_20261213 ── Edition 1 keys only when on: an older saved config stays byte-identical
        ...(Number(ic3.wingMax) > 0 ? { wing_max: Number(ic3.wingMax) } : {}),
        ...(Number(ic3.lossBuf) > 0 ? { loss_buf_pct: Number(ic3.lossBuf) } : {}),
        ...(Number(ic3.reentryDays) > 0 ? { reentry_days: Number(ic3.reentryDays) } : {}),
        ...(Number(ic3.trailPct) > 0 ? { trail_pct: Number(ic3.trailPct) } : {}),
      };
    }
    if (sid === "EMC_V1") {
      // ── EMC_V1_20261011 ── sel_prem_min + ema_slow is the describeConfig /
      // paramFormat detection key (no other Backtest config carries both).
      return {
        spot_tf: Number(emcSpotTf) || 5, opt_tf: Number(emcOptTf) || 5,
        ema_fast: Number(emcFast) || 7, ema_slow: Number(emcSlow) || 20,   // ── EMC_FORM_EDE_20261215 ──
        warmup_sessions: 5, opt_warmup_sessions: Number(emcOptWarm) || 0,
        opt_min_bars: Number(emcOptMinBars) || 0, opt_check: emcOptCheck,
        direction: emcDir,
        first_candle_cross: !!emcGapCross,   // ── EMC_V1_FIX1_20261011 ──
        arm_skip_from: (emcSkipFrom || "").trim(), arm_skip_to: (emcSkipTo || "").trim(),   // ── EMC_V1_BLACKOUT_20261011 ──
        ...(emcCarry ? { carry_overnight: true } : {}),
        // ── EMC_E_SEAL_20261212 ── Edition E keys only when set: saved seal configs stay byte-identical
        ...(Number(emcArmHyst) > 0 ? { arm_hyst_pct: Number(emcArmHyst) } : {}),
        ...(emcRearmTp ? { rearm_after_tp: true } : {}),
        ...(emcBlkNoEntry ? { blackout_no_entry: true } : {}),
        ...(Number(emcExpSl) > 0 ? { expiry_sl_pts: Number(emcExpSl) } : {}),
        ...((emcExpCutoff || "").trim() ? { expiry_entry_cutoff: emcExpCutoff.trim() } : {}),
        // ── EMC_SELL_20261012 ── keys only when SELL: saved BUY configs stay byte-identical
        ...(emcLeg === "SELL" ? { leg_action: "SELL", ...(emcHedgeOn ? { hedge_enabled: true, hedge_max_premium: Number(emcHedgeMax) || 0,
                                                                        hedge_synth_enabled: !!emcHedgeSynth } : {}) } : {}),   // ── EMC_CARRY_20261012 ── key only when ON: saved intraday configs stay byte-identical
        sel_prem_min: Number(emcSelMin) || 0, sel_prem_max: Number(emcSelMax) || 0, sel_pick: emcSelPick,
        fill_mode: emcFill,
        sl_pts: Number(emcSl) || 0, tp_pts: Number(emcTp) || 0,
        trail_on: !!emcTrailOn, trail_trigger_pts: Number(emcTrailTrig) || 0, trail_gap_pts: Number(emcTrailGap) || 0,
        xover_exit: !!emcXover,
        entry_cutoff: emcCutoff, eod_square_off: emcEod,
        max_trades_per_day: Number(emcMaxDay) || 0, max_losses_per_day: Number(emcMaxLoss) || 0,
        lots: Number(emcLots) || 1, lot_size: Number(emcLotSize) || 0,
        skip_expiry_day: !!emcSkipExpiry,
        dte_lot_mult: emcDteMult || "",
      };
    }
    if (sid === "FVG_V1") {
      // ── FVG_V1_20260916 ── disp_atr + gap_min_atr is the describeConfig /
      // paramFormat detection key (no other config carries both). Keys are
      // the lab runner's keys verbatim, so a lab --set line and an app config
      // are the same dict.
      return {
        tf: Number(fvgTf) || 5, atr_len: Number(fvgAtrLen) || 14,
        disp_atr: Number(fvgDisp) || 0, gap_min_atr: Number(fvgGap) || 0,
        fib_gate: !!fvgFib, trade_fvg: !!fvgFvgOn, trade_ifvg: !!fvgIfvgOn,
        direction: fvgDir, gap_max_age: Number(fvgMaxAge) || 12,
        strike_offset: Number(fvgOffset) || 0,
        premium_min: Number(fvgPremMin) || 0, premium_max: Number(fvgPremMax) || 0,
        sl_min_pts: Number(fvgSlMin) || 0, sl_max_atr: Number(fvgSlMaxAtr) || 0, sl_buf_atr: Number(fvgSlBuf) || 0,
        sl_trigger: fvgSlTrig, sl_fill: fvgSlFill,
        tp_mode: fvgTpMode, tp_rr: Number(fvgTpRr) || 3,
        be_rr: Number(fvgBeRr) || 0, hold_max: Number(fvgHold) || 60,
        entry_from: fvgFrom, entry_until: fvgUntil, eod_square_off: fvgEod,
        max_trades_per_day: Number(fvgMaxDay) || 0,
        dte_min: Number(fvgDteMin) || 0, dte_max: Number(fvgDteMax) || 99,
        skip_expiry_day: !!fvgSkipExpiry, warmup_sessions: 5,
        lots: Number(fvgLots) || 1, lot_size: Number(fvgLotSize) || 0,
        dte_lot_mult: fvgDteMult || "",
        entry_mode: fvgMode,
      };
    }
    if (sid === "ORB_V1") {
      // ── ORB_V1_UI_20260903 ── orb_minutes + both_side_policy is the
      // detection key (ORV has no both_side_policy; CBO has no orb_minutes).
      return {
        orb_minutes: Number(orbOrbMin) || 90,
        timeframe_minutes: 5,   // ── ORB_UICLEAN_20260903 ── sealed; the re-arm clock
        trigger_source: orbTrigger,
        breakout_buffer_pts: 0,   // sealed (inert)
        direction: "BOTH",   // sealed
        both_side_policy: "pessimistic",   // sealed — ALSO the describeConfig detection key, never drop
        min_orb_range_pts: 0,   // rejected filter — UI retired, runner still honours saved configs
        min_orb_range_mode: "pts",
        atr_pct: 0,   // rejected filter — UI retired
        atr_period: 14,
        atr_method: "wilder",
        premium_max: Number(orbPremMax) || 0,
        premium_min: Number(orbPremMin) || 0,
        target_mode: orbTargetMode,
        target_value: Number(orbTargetVal) || 0,
        spot_sl_mode: orbSlMode,
        sl_points: Number(orbSlPts) || 0,
        spot_stop_fill: orbSlFill,   // ── ORB_SLFILL_20260903 ──
        spot_sl_trigger: orbSlTrig,   // ── ORB_SLTRIG_20260903 ──
        sl_dist_mode: orbSlDistMode,   // ── ORB_PCT_20260903 ──
        sl_prem_mode: orbPremSlMode,
        sl_prem_value: Number(orbPremSlVal) || 0,
        entry_block_time: orbBlockTime,
        max_trades_per_day: Number(orbMaxDay) || 1,
        max_trades_per_side: Number(orbMaxSide) || 1,
        eod_square_off: orbEod,
        lots: Number(orbLots) || 1,
        lot_size: Number(orbLotSize) || 0,
        skip_expiry_day: !!orbSkipExpiry,
        dte_lot_mult: parseDteLotMult(orbDteMult),   // ── DTE_LOT_MULT_20260911 ──
      };
    }
    if (sid === "BRK_V1") {
      // ── BRK_V1_UI_20260830 ── select_below + break_above is the describeConfig
      // detection key — disjoint from every other shape on this page.
      return {
        select_time: brkSelTime,
        select_below: Number(brkSelBelow) || 0,
        select_min: Number(brkSelMin) || 0,
        break_above: Number(brkBreak) || 0,
        sustain_candles: Number(brkSustain) || 1,
        entry_first: brkFirst,
        entry_last: brkLast,
        both_policy: brkBoth,
        sl_pts: Number(brkSl) || 0,
        tp_pts: Number(brkTp) || 0,
        // ── BRK_V1_UI_TRIM_20260902 ── panel fields removed; explicit OFF so stale saved
        // values can never silently apply. Sweeps may still override.
        trail_trigger_pts: 0, trail_lock_pts: 0, trail_mode: "lock", trail_gap: 0,
        time_stop_min: 0, time_stop_need_pts: 0,
        fallback_enabled: !!brkFb,                     // ── BRK_V1_FALLBACK_20260831 ──
        fallback_min_pts: Number(brkFbMin) || 0,       // ── BRK_V1_FALLBACK_20260831 ──
        s2_enabled: !!brkS2,                           // ── BRK_V1_S2_20260831 ──
        s2_select_time: brkS2Sel,                      // ── BRK_V1_S2_20260831 ──
        s2_entry_first: brkS2First,                    // ── BRK_V1_S2_20260831 ──
        s2_entry_last: brkS2Last,                      // ── BRK_V1_S2_20260831 ──
        s2_only_if_flat: !!brkS2Flat,                  // ── BRK_V1_S2_20260831 ──
        s2_only_if_loss: !!brkS2Loss,                  // ── BRK_V1_S2_20260831 ──
        eod_square_off: brkEod,
        lots: Number(brkLots) || 1,
        lot_size: Number(brkLotSize) || 0,
        skip_expiry_day: !!brkSkipExpiry,
        dte_lot_mult: parseDteLotMult(brkDteMult),   // ── DTE_LOT_MULT_20260911 ──
      };
    }
    if (sid === "CBO_V1") {
      // ── CBO_V1_UI_20260829 ── both_side_policy + breakout_buffer_pts is the
      // describeConfig detection key — disjoint from every other shape on
      // this page (VET is trend_len+range_len, TMA is ema/ema4, PST legs).
      return {
        timeframe_minutes: Number(cboTf) || 5,
        trigger_source: cboTriggerSrc,
        both_side_policy: cboBothPolicy,
        breakout_buffer_pts: Number(cboBuffer) || 0,
        min_ref_range_pts: Number(cboMinRefRange) || 0,
        require_full_ref: !!cboRequireFullRef,
        direction: cboDirection,
        leg_action: cboLegAction,
        option_premium: { min: Number(cboPremMin) || 0, max: Number(cboPremMax) || 0 },
        lots: Number(cboLots) || 1,
        lot_size: Number(cboLotSize) || 0,
        target_mode: cboTargetMode,
        target_value: Number(cboTargetValue) || 0,
        sl_prem_mode: cboSlMode,               // ── CBO_PREM_SL_UI_20260830 ──
        sl_prem_value: Number(cboSlValue) || 0,
        // ── CBO_D10_FILTERS_UI_20260830 ──
        tp_fill_through_pts: Number(cboTpEps) || 0,
        vwap_filter: { enabled: !!cboVwapOn, min_pts: Number(cboVwapMin) || 0, invert: !!cboVwapInvert },
        ema_gate: { enabled: !!cboEmaOn, period: Number(cboEmaPeriod) || 144, slope_window: Number(cboEmaSlopeWin) || 10, min_slope: Number(cboEmaMinSlope) || 0, invert: !!cboEmaInvert },
        session_start: cboSessStart,
        session_end: cboSessEnd,
        eod_square_off: cboEodTime,
        max_trades_per_day: Number(cboMaxTrades) || 0,
        mtm_loss_cap: Number(cboMtmLoss) || 0,
        mtm_profit_cap: Number(cboMtmProfit) || 0,
        monthly_loss_breaker: Number(cboMonthLoss) || 0,   // ── CBO_MONTH_BREAKER_UI_20260830 ──
        monthly_profit_lock: Number(cboMonthLock) || 0,
        mtm_include_open: !!cboMtmIncludeOpen,
        cooldown_minutes: Number(cboCooldown) || 0,
        skip_expiry_day: !!cboSkipExpiry,
        atm_skew_filter: {
          enabled: !!cboSkewOn,
          min_diff_pts: Number(cboSkewMin) || 0,
          invert: !!cboSkewInvert,
          parity_adjust: !!cboSkewParity,
          carry_pts: Number(cboSkewCarry) || 6.5,
        },
      };
    }
    if (sid === "VET_V1") {
      // ── VET_V1 ── trend_len + range_len is the describeConfig detection
      // key — disjoint from every other strategy shape on this page.
      return {
        timeframe_minutes: Number(vetTf) || 5,
        ema_fast1: Number(vetEma1) || 10,
        ema_fast2: Number(vetEma2) || 20,
        trend_len: Number(vetTrendLen) || 40,
        range_len: Number(vetRangeLen) || 0.618,
        direction: vetDir,
        warmup_sessions: Number(vetWarmup) || 10,
        enter_open_state_at_start: !!vetStartState,
        underlying: (vetUnderlying || "NIFTY").toUpperCase().trim(),
        lot_size: Number(vetLotSize) || 0,
        lots: Number(vetLots) || 0,
        dte_lot_mult: parseDteLotMult(vetDteMult),   // ── VET_DTE_LOTS_20261005 ──
        leg_action: vetLegAction,
        // ── the number IS the switch: 0 = naked, > 0 = hedged.
        hedge_enabled: Math.abs(Number(vetHedgeMax) || 0) > 0,
        hedge_max_premium: Math.abs(Number(vetHedgeMax) || 0),
        strike_selection: vetStrikeSel,
        atm_offset: Number(vetAtmOffset) || 0,
        // ── VET_STRIKE_DTE_20261210 ── text as typed; the runner parses it and a bad map ABORTS the run with the reason
        atm_offset_by_dte: String(vetAtmOffsetDte || "").trim() ? String(vetAtmOffsetDte).trim() : {},
        atm_offset_pct: Number(vetAtmOffsetPct) || 0,
        premium_pct_min: Math.abs(Number(vetPremPctMin) || 0),
        premium_pct_max: Math.abs(Number(vetPremPctMax) || 0),
        max_entry_dte: Math.max(0, Number(vetMaxDte) || 0),
        premium_min: Number(vetPremMin) || 0,
        premium_max: Number(vetPremMax) || 0,
        min_entry_volume: Number(vetMinVol) || 0,
        // ── STOCK_SCREENER_UI_20260828 ──
        screener_enabled: !!vetScrOn,
        screener_ema_fast: Number(vetScrEmaFast) || 10,
        screener_ema_slow: Number(vetScrEmaSlow) || 20,
        screener_sma_trend: Number(vetScrSmaTrend) || 40,
        screener_vol_sma: Number(vetScrVolSma) || 10,
        screener_min_volume: Math.max(0, Number(vetScrMinVolume) || 0),
        screener_cross_window_days: Math.max(1, Number(vetScrWindow) || 1),
        rollover_enabled: !!vetRollover,
        roll_time: vetRollTime,
        min_entry_dte: Number(vetMinDte) || 0,
        sl_pct: Number(vetSlPct) || 0,
        tp_pct: Number(vetTpPct) || 0,
        eod_square: !!vetEodSquare,
        exit_time: vetExitTime,
        entry_cutoff_time: vetEntryCutoff,
        max_trades_per_day: Number(vetMaxTrades) || 0,
        flip_guard_enabled: !!vetFlipGuard,          // ── VET_FLIP_GUARD_20261207 ──
        flip_guard_start: String(vetFlipStart || "09:25").trim(),   // ── VET_FG_LIVE_20261209 ──
        flip_guard_end: String(vetFlipEnd || "11:00").trim(),
        max_daily_mtm_loss: Math.abs(Number(vetDayCap) || 0),
        reenter_after_forced_exit: !!vetReenterForced,
        reenter_after_sltp: !!vetReenterSltp,
      };
    }
    if (sid === "TMA_V2") {
      // ── TMA_V2 ── EMA periods + TF fixed (D7) but carried in config for
      // reproducibility. ema4 + s1 is the describeConfig detection key —
      // disjoint from every other strategy shape (V1 keys on ema + c1).
      return {
        tf_minutes: 5,
        ema4: { p1: 13, p2: 55, p3: 89, p4: 144 },
        mode: tma2Mode === "SELL" ? "SELL" : "BUY",
        // ── XOVER_TOGGLE (D3) ── OFF → SL/TP/EOD-family exits only
        xover_exit_enabled: !!tma2Xover,
        // ── 2026-CHOP ── exit ref + entry gates (defaults ≡ original V2)
        xover_exit_ref: Number(tma2XoverRef) || 89,   // ── EXIT_REF_CUSTOM ──
        max_extension_pct: Number(tma2MaxExt) || 0,
        min_extension_pct: Number(tma2MinExt) || 0,   // ── EXT_BAND ──
        ema144_slope_gate: !!tma2SlopeGate,
        // ── SL_STREAK_COOLDOWN ── 0 = off
        sl_streak_count: Number(tma2StreakK) || 0,
        sl_streak_cooldown_days: Number(tma2CdDays) || 5,
        // ── MAX_LOSS_PER_TRADE ── 0 = off; bounds INTRADAY paths only
        max_loss_per_trade: Number(tma2MaxLoss) || 0,
        // ── TMA2_ENTRY_SLIP_20261109 ── keys only when set: an unset run keeps its original config shape
        ...(Number(tma2SlipPts) > 0 ? { entry_slip_pts: Number(tma2SlipPts) } : {}),
        ...(Number(tma2SlipPct) > 0 ? { entry_slip_pct: Number(tma2SlipPct) } : {}),
        ...(tma2EntryFill === "NEXT_OPEN" ? { entry_fill: "NEXT_OPEN" } : {}),   // ── TMA2_ENTRY_FILL_20261109 ── default keeps the original shape
        dte_lot_mult: parseDteLotMult(tma2DteMult),   // ── TMA2_DTE_LOTS_20260922 ──
        trade_mode: tma2TradeMode,
        cut_neg_mtm_eod: tma2TradeMode === "POSITIONAL" ? tma2MtmCut : false,
        // ── TMA2_TREND_RULES_20261211 ── key only when on: an off run keeps its original shape
        ...(tma2Rules.enabled && tma2Mode === "SELL" ? { trend_rules: { enabled: true, weak_open_pct: Number(tma2Rules.weak_open_pct) || 0, xover_hold_pct: Number(tma2Rules.xover_hold_pct) || 0, expiry_strike_step: Math.max(0, Math.round(Number(tma2Rules.expiry_strike_step) || 0)) } } : {}),
        // ── TMA2_WEEKEND_KICKER_20261214 ── key only when on (SELL + POSITIONAL): an off run keeps its original shape
        ...(tma2Kick.enabled && tma2Mode === "SELL" && tma2TradeMode === "POSITIONAL" ? { weekend_kicker: { enabled: true, premium_max: Number(tma2Kick.premium_max) || 0 } } : {}),
        session_start: tma2SessStart,
        session_end: tma2SessEnd,
        exit_time: tma2ExitTime,
        wing_mode: tma2WingMode,
        s1: {
          main: { premium_max: Number(tma2Main.premium_max) || 0, lots: Number(tma2Main.lots) || 0, sl_pct: Number(tma2Main.sl_pct) || 0, tp_pct: Number(tma2Main.tp_pct) || 0, sl_unit: tma2SlUnit, tp_unit: tma2TpUnit },   // ── SLTP_UNITS ──
          hedge: { premium_max: Number(tma2Hedge.premium_max) || 0, lots: Number(tma2Hedge.lots) || 0 },
          max_trades_per_day: Number(tma2MaxDay) || 0,
        },
      };
    }
    if (sid === "TMA_V1") {
      // ── TMA_V1 ── EMA periods + TF fixed in v1 but carried in config for
      // reproducibility and future sweeps. tf_minutes (NOT signal_tf) keeps
      // this shape disjoint from PST's describeConfig detection key.
      const cnum = (c) => ({
        premium_max: Number(c.premium_max) || 0,
        lots: Number(c.lots) || 0,
        max_trades_per_day: Number(c.max_trades_per_day) || 0,
        sl_pct: Number(c.sl_pct) || 0,
        tp_pct: Number(c.tp_pct) || 0,
      });
      return {
        tf_minutes: 5,
        ema: { fast: 5, mid: 13, slow: 89 },

        // ── POSITIONAL ── INTRADAY squares off daily at exit_time;
        // POSITIONAL applies exit_time only on the contract's expiry day
        trade_mode: tmaTradeMode,
        // ── NEG_MTM_EOD_CUT ── positional-only: cut negative-MTM positions
        // at the EOD time daily; winners carry overnight
        cut_neg_mtm_eod: tmaTradeMode === "POSITIONAL" ? tmaMtmCut : false,
        session_start: tmaSessStart,
        warmup_days: Math.max(1, Number(tmaWarmupDays) || 3),   // ── TMA1_WARMUP_CFG ──
        session_end: tmaSessEnd,
        exit_time: tmaExitTime,
        // ── SPREAD_V2 ── one C1 credit spread: SELL leg drives every
        // exit; BUY hedge follows its timestamps. wing_mode covers the
        // ₹2-3 hedge depth gap (IC_SYNTH_WING pattern).
        wing_mode: tmaWingMode,
        c1: {
          sell: { premium_max: Number(tmaSell.premium_max) || 0, lots: Number(tmaSell.lots) || 0, sl_pct: Number(tmaSell.sl_pct) || 0, tp_pct: Number(tmaSell.tp_pct) || 0, sl_unit: tmaSlUnit, tp_unit: tmaTpUnit },   // ── SLTP_UNITS ──
          buy: { premium_max: Number(tmaBuy.premium_max) || 0, lots: Number(tmaBuy.lots) || 0 },
          max_trades_per_day: Number(tmaMaxDay) || 0,
        },
      };
    }
    if (sid === "GC_V1") {
      // ── GC_V1 ── everything the runner reads; shared form fields are not
      // read. Keys mirror DEFAULT_GC_CONFIG in backtest_gc_runner.py.
      return {
        exit_time: gcExitTime,
        max_trades_per_day: Number(gcMaxTrades) || 0,
        premium_max: Number(gcPremMax) || 0,
        lots: Number(gcLots) || 0,
        mode: gcMode === "SELL" ? "SELL" : "BUY",
        max_profit_day: Math.abs(Number(gcMaxProfitDay)) || 0,
        max_loss_day: Math.abs(Number(gcMaxLossDay)) || 0,
        timeframe_minutes: Number(gcTf) || 1,
        signal_mode: gcSignalMode === "first" ? "first" : "latest",   // ── GC_SIGNAL_MODE ──
        sl_lookback: Number(gcSlLookback) || 10,
        c1_range_max_pct: Math.abs(Number(gcC1RangePct)) || 0,   // ── GC_C1_RANGE_GATE ── 0 = off
        c1_skip_candles: Math.max(0, Number(gcC1Skip) || 0),   // ── GC_C1_SKIP ──
        max_sl_pct: Math.abs(Number(gcMaxSlPct)) || 0,   // ── GC_SL_CAP ── 0 = off
        entry_cutoff_time: gcEntryCutoff,   // ── GC_ENTRY_CUTOFF ──
        hedge_premium_max: Math.abs(Number(gcHedgePremMax)) || 0,   // ── GC_HEDGE ── SELL only
        max_loss_per_trade: Math.abs(Number(gcMaxLossTrade)) || 0,   // ── GC_TRADE_CAPS ──
        max_profit_per_trade: Math.abs(Number(gcMaxProfitTrade)) || 0,
        max_loss_month: Math.abs(Number(gcMaxLossMonth)) || 0,   // ── GC_MONTH_CAP ── 0 = off
      };
    }
    if (sid === "TSG_V1" || sid === "TSG_V2") {   // ── TSG_V2_20261216 ── same form, V2 adds adj_*
      // ── TSG_V1 ── legs carry lots + caps; shared form fields are not read.
      // No SL/TP keys by design — the runner has no per-leg levels to feed.
      return {
        entry_time: tsgEntryTime,
        exit_time: tsgExitTime,
        mtm_target: Number(tsgMtmTarget) || 0,
        mtm_sl_per_lot: Math.abs(Number(tsgMtmSlLot)) || 0,   // ── TSG_SL_PER_LOT_20261015 ── × each day's SELL lots; no basket mtm_sl key
        mtm_sl_basis: tsgMtmSlBasis === "POSITION" ? "POSITION" : "DAILY",   // ── TSG_MTM_BASIS_20260821 ──
        mtm_check: tsgMtmCheck === "close" ? "close" : "intrabar",          // ── TSG_MTM_INTRABAR_20261031 ──
        ...(tsgMtmCheck === "close" ? {} : { mtm_sl_hard_mult: (tsgHardMult === "" || !Number.isFinite(Number(tsgHardMult))) ? 1.05 : Math.abs(Number(tsgHardMult)) }),   // ── TSG_MTM_INTRABAR_FIX1_20261101 ── 0 = no intra-minute stop
        iv_sl_pct: Math.abs(Number(tsgIvSlPct)) || 0,
        iv_sl_delta_pts: Math.abs(Number(tsgIvSlDelta)) || 0,
        iv_keep_hedge: !!tsgIvKeepHedge,
        min_entry_iv: Math.abs(Number(tsgMinEntryIv)) || 0,
        mtm_trail_arm: Math.abs(Number(tsgTrailArm)) || 0,
        mtm_trail_giveback: Math.abs(Number(tsgTrailGb)) || 0,
        mtm_bank_target: Math.abs(Number(tsgBankTarget)) || 0,   // ── TSG_BANK_20260911 ──
        bank_mode: tsgBankMode === "RESTRIKE" ? "RESTRIKE" : "SAME",
        bank_max_per_day: Math.max(0, Number(tsgBankMax) || 0),
        bank_reentry_cutoff: tsgBankCutoff || "14:30",
        dte_lot_mult: parseDteLotMult(tsgDteMult),   // ── DTE_LOT_MULT_20260911 ──
        parallel_workers: Math.max(1, Math.min(8, Number(tsgWorkers) || 1)),
        skew_mult: Number(tsgSkewMult) || 1.0,
        short_skew_mult: Number(tsgShortSkewMult) || 1.0,
        legs: tsgLegs.map((l) => ({ ...l, lots: Number(l.lots), premium_max: Number(l.premium_max) })),
        ...(sid === "TSG_V2" ? {   // ── TSG_V2_20261216 ── adjustment buy
          adj_buy_ce_max: Math.abs(Number(tsgAdjCe)) || 0,
          adj_buy_pe_max: Math.abs(Number(tsgAdjPe)) || 0,
          adj_after_iv_sl: !!tsgAdjAfterIv,
          adj_after_mtm_sl: !!tsgAdjAfterSl,
          adj_trail_arm_pct: Math.abs(Number(tsgAdjTrailArm)) || 0,
          adj_trail_giveback_pct: Math.abs(Number(tsgAdjTrailGb)) || 0,
        } : {}),
      };
    }
    if (sid === "IC_V1" || sid === "IC_V2" || sid === "IC_V4") {   // ── IC4_ICEFIELD_20261211 ──
      // ── IC_V1 ── legs carry everything; shared form fields are not read
      const base = {
        entry_time: icEntryTime,
        exit_time: icExitTime,
        wing_mode: icWingMode,
        skew_mult: Number(icSkewMult) || 1.0,
        parallel_workers: Math.max(1, Math.min(8, Number(icWorkers) || 1)),   // ── IC_PARALLEL ──
        min_entry_iv: Math.abs(Number(icMinEntryIv)) || 0,   // ── IC_MIN_ENTRY_IV ── decimal
        legs: icLegs.map((l) => ({ ...l, lots: Number(l.lots), premium_max: Number(l.premium_max), sl_val: Number(l.sl_val), tp_val: Number(l.tp_val) })),
      };
      // ── IC2_SHORT_TP_SKIP_EXP_20261015 ── emitted ONLY when ticked, so every saved
      // config without it reproduces exactly (runner default = off).
      if (icShortTpSkipExp) base.short_tp_skip_expiry = true;
      if (sid !== "IC_V2" && sid !== "IC_V4") return base;
      // ── IC_V2 ── carry + adjustment. Keys are V2-only by design
      // (SHARED_EXEC_FIELDS lesson: never leak hidden state into a config
      // that doesn't read it) — an IC_V1 run never sees them.
      //
      // exit_time is the MIRROR of that rule: the runner's NEXT_OPEN branch
      // never reads it (expiry_exit_time replaces it) and the form hides its
      // input for V2, so leaving it in would ship a stale localStorage value
      // that describeConfig/paramLine would then print as a live "EOD" chip.
      const { exit_time: _icv2UnusedEod, ...v2base } = base;
      const numAdj = (a) => ({
        enabled: !!a.enabled,
        lots: Number(a.lots) || 0,
        premium_max: Number(a.premium_max) || 0,
        sl_val: Number(a.sl_val) || 0,
        sl_mode: a.sl_mode || "pct",
        tp_val: Number(a.tp_val) || 0,
        tp_mode: a.tp_mode || "pct",
        trail_arm: Number(a.trail_arm) || 0,   // ── IC4_ED2_20261213 ── T (0 / 0 = off; every saved config reproduces)
        trail_pct: Number(a.trail_pct) || 0,
      });
      return {
        ...v2base,
        exit_mode: "NEXT_OPEN",
        next_open_time: icNextOpenTime,
        expiry_exit_time: icExpiryExitTime,
        adjust_on_sl: !!icAdjustOn,
        adjust_delay_s: Number(icAdjustDelay) || 60,
        adjust: { L1: numAdj(icAdjust.L1), L2: numAdj(icAdjust.L2) },
        adjust_only: !!icAdjustOn && !!icAdjustOnly,   // ── ADJ_ONLY ──
        adjust_fill: icAdjFill === "close" ? "close" : "open",   // ── IC_ADJ_FILL_OPEN_20261101 ──
        // ── IC2_EXPIRY_NEXT_20261103 ── emitted ONLY when "next": every saved config reproduces exactly
        ...(icExpiryContract === "next" ? { expiry_day_contract: "next" } : {}),
        hedge_close_when_flat: !!icHedgeFlat,   // ── IC2_HEDGE_FLAT_20261117 ── always sent: the runner treats absent as OFF (old runs reproduce)
        // ── IC4_ICEFIELD_20261211 ── Icefield keys: IC_V4 runs only
        ...(sid === "IC_V4" ? {
          ...(icAdjustOn && Number(icOpenDrop) > 0 ? { adjust_open_drop_pct: Number(icOpenDrop) } : {}),
          second_condor: { enabled: !!icSecond.enabled, delay_min: Number(icSecond.delay_min) || 30, cutoff: icSecond.cutoff || "14:00" },
          rsi_hold: { enabled: !!icRsi.enabled, rsi_level: Number(icRsi.rsi_level) || 70, rsi_period: 14,
                      backstop_pct: Number(icRsi.backstop_pct) || 55, from_time: icRsi.from_time || "09:30",
                      restore: icRsi.restore !== false },
        } : {}),
      };
    }
    if (ha) {
      const haCfg = {
        option_premium: { min: Number(premiumMin), max: Number(premiumMax) },
        risk_reward_ratio: Number(rr),
        min_sl_points: Number(minSl),
        target_override: { enabled: !!haTargetOverride, points: Number(haTargetPoints) },
        session: { primary: { start: sessStart, end: sessEnd } },
        quantity: { lots: Number(lots) },
        trade_side_mode: sideMode,
        max_trades_per_side: Number(haMaxTradesPerSide),
        tp_hold_extra_candles: Number(tpHoldExtra),
        // ── HA_COND_FILTER ── enabled entry-condition subset (HA runners only)
        entry_conditions: haConds,
        max_loss: Number(maxLoss),
        max_profit: Number(maxProfit),
      };
      // ── HA_BT_FORM_TRIM_20260922 ── cond1_retrace / condition_windows no longer emitted (form removed).
      if (sid === "HA_V1") {
        // ── HA_DAILY_CAP ── emitted only when > 0 (0/absent = disabled).
        if (Number(maxTradesDay) > 0) haCfg.max_trades_per_day = Number(maxTradesDay);
      }
      return haCfg;
    }
    if (v5) {
      return {
        timeframe_minutes: Number(v5Tf),   // ── V5_TIMEFRAME ──
        option_premium: { min: Number(premiumMin), max: Number(premiumMax) },
        sl_points: Number(slPoints),
        tp_points: Number(tpPoints),
        session: { primary: { start: sessStart, end: sessEnd } },
        quantity: { lots: Number(lots) },
        trade_side_mode: sideMode,
        // ── SCALP_V5_EOD_UI_20260825 ── omit-when-empty: a legacy run's
        // config stays byte-identical to the pre-fence runs it is compared to.
        ...(canonHm(v5EodTime) ? { eod_squareoff_time: canonHm(v5EodTime) } : {}),
        max_loss: Number(maxLoss),
        max_profit: Number(maxProfit),
      };
    }
    const cfg = {
      option_premium: { min: Number(premiumMin), max: Number(premiumMax) },
      risk_reward_ratio: Number(rr),
      min_sl_points: Number(minSl),
      max_sl_points: Number(maxSl),
      risk_max_sl_points: Number(riskMaxSl),
      session: { primary: { start: sessStart, end: sessEnd } },
      quantity: { lots: Number(lots) },
    };
    // ── SCALP_V1_BT_FILTERS_UI_20260823 BEGIN ── V1-only by design
    // (SHARED_EXEC_FIELDS lesson: the V3 hedge runner doesn't read these
    // keys, so they must never leak into a V3 config). Keys are OMITTED
    // when off — backend defaults are OFF — so unfiltered runs stay
    // byte-identical to pre-filter configs in RunComparison.
    if (!hedge) {
      if (v1BoEnabled) cfg.entry_blackout = { enabled: true, start: v1BoStart, end: v1BoEnd };
      if (Number(v1MaxTradesDay) > 0) cfg.max_trades_per_day = Number(v1MaxTradesDay);
      // ── SCALP_V1_PARALLEL_20260823 ── always emitted (default 1 = serial);
      // deliberately NOT in RunComparison PARAM_KEYS — cannot change results.
      cfg.parallel_workers = Number(v1Workers) || 1;
      // ── SCALP_V1_ENTRY_SIZING_20260823 ── omit-when-off: baseline configs
      // stay byte-identical, and RunComparison diffs stay clean.
      if (v1RiskSizing) cfg.risk_sizing = { enabled: true, rupee_risk: Number(v1RupeeRisk) || 13000 };
      if (Number(v1MaxSpread) > 0) cfg.entry_max_spread_points = Number(v1MaxSpread);
      // ── SCALP_V1_EMA_GATE_20260824 ── omit-when-off / omit-when-1.
      if (v1EmaGate) cfg.ema_gate = { enabled: true, period: Number(v1EmaPeriod) || 144, slope_lookback: Number(v1EmaLookback) || 30, min_slope_pts: Number(v1EmaMinSlope) || 0 };
      if (Number(v1TpMult) > 0 && Number(v1TpMult) !== 1) cfg.tp_multiplier = Number(v1TpMult);
      if (Number(v1MtmLoss) > 0) cfg.daily_max_mtm_loss = Number(v1MtmLoss);   // ── SCALP_V1_MTM_STOP_20260824 ──
      if (v1Hedge) cfg.hedge_leg = { enabled: true, max_premium: Number(v1HedgeMaxPrem) || 8 };   // ── SCALP_V1_HEDGE_LEG_20260824 ──
      if (v1Vwap) cfg.vwap_filter = { enabled: true, min_below_pts: Number(v1VwapMinBelow) || 0 };   // ── SCALP_V1_VWAP_20260825 ──
      if (v1AtmSkew) cfg.atm_skew_filter = { enabled: true, min_diff_pts: Number(v1AtmSkewMin) || 0, invert: !!v1AtmSkewInvert };   // ── SCALP_V1_UI_TIDY_20260827 ── raw basis only; parity keys no longer emitted
    }
    // ── SCALP_V1_BT_FILTERS_UI_20260823 END ──
    if (hedge) {
      cfg.hedge_sl_points = Number(hedgeSl);
      // ── SCALP_V3_PARALLEL_20260826 ── always emitted (default 1 = serial);
      // deliberately NOT in RunComparison PARAM_KEYS — cannot change results.
      cfg.parallel_workers = Number(v3Workers) || 1;
      // ── SCALP_V3_TPMULT_20260826 ── omit-when-1: baseline configs stay
      // byte-identical to 95e70e7e and RunComparison diffs stay clean. The
      // shared engine reads this key generically (tp = entry - risk×mult).
      if (Number(v3TpMult) > 0 && Number(v3TpMult) !== 1) cfg.tp_multiplier = Number(v3TpMult);
      // ── SCALP_V3_EMA_GATE_20260826 ── omit-when-off: baseline configs
      // stay byte-identical. The runner constructs the gate indicator from
      // this key; the shared engine applies the fail-closed slope gate.
      if (v3EmaGate) cfg.ema_gate = { enabled: true, period: Number(v3EmaPeriod) || 89, slope_lookback: Number(v3EmaLookback) || 30, min_slope_pts: Number(v3EmaMinSlope) || 0 };
      // ── SCALP_V3_CONFIRM_20260826 ── omit-when-off: baselines stay byte-identical.
      if (v3Confirm) cfg.entry_confirmation = { enabled: true };
      // ── V3_RISK_LIMITS ── V3-only by design (SHARED_EXEC_FIELDS lesson:
      // hidden form state must never leak into a config that doesn't read
      // it). 0 = disabled, matching runner semantics.
      cfg.daily_max_loss = Number(v3DayMaxLoss) || 0;
      cfg.daily_max_profit = Number(v3DayMaxProfit) || 0;
      cfg.monthly_max_loss = Number(v3MonMaxLoss) || 0;
      cfg.monthly_max_profit = Number(v3MonMaxProfit) || 0;
      // ── V3_TRADE_COUNT_LIMITS ── V3-only, 0 = disabled (runner semantics)
      cfg.max_trades_per_day = Number(v3MaxTradesDay) || 0;
      cfg.max_trades_per_side_per_day = Number(v3MaxTradesSide) || 0;
    }
    return cfg;
    // HA_COND_FILTER: haConds added to deps. tpHoldExtra ALSO added — it was
    // MISSING before even though the ha branch sends tp_hold_extra_candles
    // (classic stale-closure bug: the Queue path could enqueue a stale value).
  }, [premiumMin, premiumMax, slPoints, tpPoints, sessStart, sessEnd, lots, sideMode,
      maxLoss, maxProfit, rr, minSl, maxSl, riskMaxSl, hedgeSl, v5Tf,
      v5EodTime,   // ── SCALP_V5_EOD_UI_20260825 ── stale-closure rule: buildConfig reads it, so it lands here in the SAME commit
      v3DayMaxLoss, v3DayMaxProfit, v3MonMaxLoss, v3MonMaxProfit,   // ── V3_RISK_LIMITS ──
      v3MaxTradesDay, v3MaxTradesSide,   // ── V3_TRADE_COUNT_LIMITS ──
      v3Workers,   // ── SCALP_V3_PARALLEL_20260826 ──
      v3TpMult,   // ── SCALP_V3_TPMULT_20260826 ──
      v3EmaGate, v3EmaPeriod, v3EmaLookback, v3EmaMinSlope,   // ── SCALP_V3_EMA_GATE_20260826 ──
      v3Confirm,   // ── SCALP_V3_CONFIRM_20260826 ──
      haTargetOverride, haTargetPoints, haMaxTradesPerSide, tpHoldExtra, haConds,
      maxTradesDay,   // ── HA_DAILY_CAP ── stale-closure rule
      icEntryTime, icExitTime, icLegs, icWingMode, icSkewMult,
      ic3,   // ── IC3_BACKTEST_20261205 ── stale-closure rule
      icNextOpenTime, icExpiryExitTime, icAdjustOn, icAdjustDelay, icAdjust, icAdjustOnly,   // ── IC_V2 ──
      icWorkers, icMinEntryIv, icShortTpSkipExp, icAdjFill, icExpiryContract, icHedgeFlat, icOpenDrop, icSecond, icRsi,   // ── IC4_ICEFIELD_20261211 ──  ── IC2_HEDGE_FLAT_20261117 ── ── IC2_EXPIRY_NEXT_20261103 ── ── IC_PARALLEL / IC_MIN_ENTRY_IV / IC2_SHORT_TP_SKIP_EXP_20261015 / IC_ADJ_FILL_OPEN_20261101 ── stale-closure rule: buildConfig reads them, so they land here
      tsgAdjCe, tsgAdjPe, tsgAdjAfterIv, tsgAdjAfterSl, tsgAdjTrailArm, tsgAdjTrailGb,   // ── TSG_V2_20261216 ── stale-closure rule
      tsgBankTarget, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult,   // ── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ── stale-closure rule
      tsgEntryTime, tsgExitTime, tsgMtmTarget, tsgMtmSlLot, tsgMtmSlBasis, tsgMtmCheck, tsgHardMult, tsgIvSlPct, tsgIvSlDelta, tsgIvKeepHedge, tsgMinEntryIv, tsgTrailArm, tsgTrailGb, tsgWorkers, tsgLegs, tsgSkewMult, tsgShortSkewMult,   // ── TSG_V1 / TSG_MTM_SL / TSG_MTM_BASIS_20260821 / TSG_IV_SL(+DELTA) / TSG_IV12 / TSG_IV13 / TSG_TRAIL / TSG_PARALLEL ──
      gcExitTime, gcMaxTrades, gcPremMax, gcLots, gcMode, gcMaxProfitDay, gcMaxLossDay, gcTf, gcSignalMode, gcSlLookback, gcC1RangePct, gcC1Skip, gcMaxSlPct, gcEntryCutoff, gcHedgePremMax, gcMaxLossTrade, gcMaxProfitTrade, gcMaxLossMonth,   // ── GC_V1 / GC_C1_SKIP / GC_C1_RANGE_GATE / GC_SL_CAP / GC_ENTRY_CUTOFF / GC_HEDGE / GC_TRADE_CAPS ── stale-closure rule stale-closure rule: buildConfig reads them, so they land here in the SAME commit
      tmaTradeMode, tmaMtmCut, tmaSessStart, tmaWarmupDays, tmaSessEnd, tmaExitTime, tmaSell, tmaBuy, tmaMaxDay, tmaWingMode, tmaSlUnit, tmaTpUnit,   // ── TMA_V1 / TMA1_WARMUP_CFG ──
      tma2Mode, tma2Xover, tma2XoverRef, tma2RefCustom, tma2MaxExt, tma2MinExt, tma2SlopeGate, tma2StreakK, tma2CdDays, tma2MaxLoss, tma2SlipPts, tma2SlipPct, tma2EntryFill, tma2DteMult, tma2TradeMode, tma2MtmCut, tma2Rules, tma2Kick, tma2SessStart, tma2SessEnd, tma2ExitTime, tma2Main, tma2Hedge, tma2MaxDay, tma2WingMode, tma2SlUnit, tma2TpUnit,   // ── TMA_V2 ──
      vapMode, vapSigPrem, vapMinPrem, vapSelTime, vapBothSides, vapArmFirst, vapBuffer, vapSlMode, vapSlPct, vapAtrPeriod, vapAtrMult, vapMaxSl, vapTpMode, vapRr, vapTpPct, vapSessStart, vapSessEnd, vapExitTime, vapMain, vapHedge, vapMaxDay, vapWingMode, vapGrace, vapGraceDis,
      vapEmaPeriod, vapEmaBasis, vapVolMult, vapVolLookback,
      vetTf, vetEma1, vetEma2, vetTrendLen, vetRangeLen, vetDir, vetWarmup, vetStartState, vetUnderlying, vetLotSize, vetLots, vetLegAction, vetHedgeMax, vetStrikeSel, vetAtmOffset, vetAtmOffsetPct, vetPremPctMin, vetPremPctMax, vetMaxDte, vetPremMin, vetPremMax, vetMinVol, vetRollover, vetRollTime, vetMinDte, vetSlPct, vetTpPct, vetEodSquare, vetExitTime, vetEntryCutoff, vetMaxTrades, vetDayCap, vetReenterForced, vetReenterSltp, vetDteMult, vetAtmOffsetDte,   // ── VET_DTE_LOTS_20261005 ── stale-closure rule · ── VET_STRIKE_DTE_20261210 ──
      vetFlipGuard, vetFlipStart, vetFlipEnd,   // ── VET_FLIP_GUARD_20261207 ──
    // ── STOCK_SCREENER_UI_20260828 ── buildConfig reads these, so they land
    // in the dep array in the SAME commit (stale-closure rule).
    vetScrOn, vetScrEmaFast, vetScrEmaSlow, vetScrSmaTrend, vetScrVolSma, vetScrMinVolume, vetScrWindow,   // ── VET_V1 ── stale-closure rule: buildConfig reads them, so they land here in the SAME commit
    // ── CBO_V1_UI_20260829 ── STALE-CLOSURE RULE: buildConfig reads every one of
    // these, so they land in the dep array in the SAME commit. Omit one and
    // the config silently freezes at its first-render value while the form
    // keeps appearing to change — every sweep cell then runs identical
    // numbers under different labels.
    cboTf, cboTriggerSrc, cboBothPolicy, cboBuffer, cboMinRefRange, cboRequireFullRef, cboDirection, cboLegAction, cboPremMin, cboPremMax, cboLots, cboLotSize, cboTargetMode, cboTargetValue, cboSlMode, cboSlValue, cboTpEps, cboVwapOn, cboVwapMin, cboVwapInvert, cboEmaOn, cboEmaPeriod, cboEmaSlopeWin, cboEmaMinSlope, cboEmaInvert, cboSessStart, cboSessEnd, cboEodTime, cboMaxTrades, cboMtmLoss, cboMtmProfit, cboMonthLoss, cboMonthLock, cboMtmIncludeOpen, cboCooldown, cboSkipExpiry, cboSkewOn, cboSkewMin, cboSkewInvert, cboSkewParity, cboSkewCarry,   // ── CBO_PREM_SL_UI_20260830 ── stale-closure rule: buildConfig reads the two new fields, so they land here in the SAME commit
    // ── BRK_V1_UI_20260830 ── STALE-CLOSURE RULE: buildConfig reads every one of these.
    brkSelTime, brkSelBelow, brkSelMin, brkBreak, brkSustain, brkFirst, brkLast, brkBoth, brkSl, brkTp, brkFb, brkFbMin, brkS2, brkS2Sel, brkS2First, brkS2Last, brkS2Flat, brkS2Loss, brkEod, brkLots, brkLotSize, brkSkipExpiry, brkDteMult,   // ── DTE_LOT_MULT_20260911 ──
    orbOrbMin, orbTrigger, orbPremMax, orbPremMin, orbTargetMode, orbTargetVal, orbSlMode, orbSlPts, orbSlFill, orbSlTrig, orbSlDistMode, orbPremSlMode, orbPremSlVal, orbBlockTime, orbMaxDay, orbMaxSide, orbEod, orbLots, orbLotSize, orbSkipExpiry, orbDteMult,   // ── DTE_LOT_MULT_20260911 / ORB_V1_UI_20260903 ── STALE-CLOSURE RULE: buildConfig reads every one of these.
    stfcTf, stfcLen, stfcMult, stfcDir, stfcOffset, stfcPremMin, stfcPremMax, stfcBasis, stfcSlTrig, stfcSlFill, stfcTpFill, stfcSlMode, stfcSlVal, stfcTpMode, stfcTpVal, stfcExitMode, stfcHold, stfcBlockTime, stfcEod, stfcMaxDay, stfcLots, stfcLotSize, stfcSkipExpiry, stfcDteMult,   // ── STFC_OPT_20260913 / STFC_SPOT_20260913 ── STALE-CLOSURE RULE: buildConfig reads every one of these.
    fvgTf, fvgDisp, fvgGap, fvgAtrLen, fvgFib, fvgFvgOn, fvgIfvgOn, fvgDir, fvgMaxAge, fvgOffset, fvgPremMin, fvgPremMax, fvgSlMin, fvgSlMaxAtr, fvgSlBuf, fvgSlTrig, fvgSlFill, fvgTpMode, fvgTpRr, fvgBeRr, fvgHold, fvgFrom, fvgUntil, fvgEod, fvgMaxDay, fvgDteMin, fvgDteMax, fvgSkipExpiry, fvgLots, fvgLotSize, fvgDteMult, fvgMode,   // ── FVG_V1_20260916 ── STALE-CLOSURE RULE: buildConfig reads every one of these.
    emcSpotTf, emcOptTf, emcFast, emcSlow, emcOptCheck, emcDir, emcSelMin, emcSelMax, emcSelPick, emcFill, emcOptMinBars, emcOptWarm, emcSl, emcTp, emcTrailOn, emcTrailTrig, emcTrailGap, emcXover, emcCutoff, emcEod, emcMaxDay, emcMaxLoss, emcLots, emcLotSize, emcSkipExpiry, emcDteMult, emcGapCross, emcSkipFrom, emcSkipTo, emcCarry, emcLeg, emcHedgeOn, emcHedgeMax, emcHedgeSynth, emcArmHyst, emcRearmTp, emcBlkNoEntry, emcExpSl, emcExpCutoff,   /* ── EMC_SELL_20261012 ── ── EMC_E_SEAL_20261212 ── */   // ── EMC_V1_20261011 / EMC_V1_FIX1_20261011 / EMC_V1_BLACKOUT_20261011 / EMC_CARRY_20261012 ── STALE-CLOSURE RULE: buildConfig reads every one of these.
      v1BoEnabled, v1BoStart, v1BoEnd, v1MaxTradesDay,   // ── SCALP_V1_BT_FILTERS_UI_20260823 ──
      v1Workers,   // ── SCALP_V1_PARALLEL_20260823 ──
      v1RiskSizing, v1RupeeRisk, v1MaxSpread,   // ── SCALP_V1_ENTRY_SIZING_20260823 ──
      v1EmaGate, v1EmaPeriod, v1EmaLookback, v1EmaMinSlope, v1TpMult,   // ── SCALP_V1_EMA_GATE_20260824 ──
      v1MtmLoss,   // ── SCALP_V1_MTM_STOP_20260824 ──
      v1Hedge, v1HedgeMaxPrem,   // ── SCALP_V1_HEDGE_LEG_20260824 ──
      v1Vwap, v1VwapMinBelow,   // ── SCALP_V1_VWAP_20260825 ──
      v1AtmSkew, v1AtmSkewMin,   // ── SCALP_V1_ATM_SKEW_20260826 ──
      v1AtmSkewInvert]);   // ── SCALP_V1_ATM_SKEW_FLIP_20260826 ── stale-closure rule: buildConfig reads it, so it lands here in the SAME commit   // ── VAP_V1 / SL_GRACE / ENTRY_FILTERS ── stale-closure rule: buildConfig reads them, so they land here in the SAME commit: buildConfig reads them, so they land here in the SAME commit
  // ── LOT_COMP_20260924 ── every strategy's config gets the two compounding
  // keys when BOTH are set; otherwise the object is exactly buildConfigBase's,
  // so saved/queued/swept configs without compounding are unchanged.
  const buildConfig = useCallback((sid) => {
    const base = buildConfigBase(sid);
    const step = Math.floor(Number(compStep)) || 0, add = Math.floor(Number(compAdd)) || 0;
    // ── LOT_COMP_MAX_20260924 ── cap only when set; scale_rs only when OFF
    // (absent = true), so a default form still emits exactly the two keys.
    const max = Math.floor(Number(compMax)) || 0;
    // ── LOT_COMP_DD_20260924 ── DD guard emitted only when set (0 < % < 100);
    // in calendar mode it also needs capital per lot (its denominator).
    const dd = Number(compDd) || 0;
    const cpl = Math.floor(Number(compCpl)) || 0;
    // ── LOT_COMP_DD2_20260924 ── shape/release keys only when non-default
    const ddRel = Number(compDdRel) || 100;
    // ── LOT_COMP_TAX_20260924 ── tax only with an equity basis (equity mode, or DD guard + cpl)
    const tax = Number(compTax) || 0;
    const taxExtra = tax > 0 && tax < 100 && (compMode === "equity" || (dd > 0 && dd < 100 && cpl > 0)) ? { lot_comp_tax_pct: tax } : {};
    const ddExtra = dd > 0 && dd < 100 ? {
      lot_comp_dd_limit_pct: dd,
      ...(compDdMode === "proportional" ? { lot_comp_dd_mode: "proportional" } : {}),
      ...(compDdMode !== "proportional" && ddRel > 0 && ddRel < 100 ? { lot_comp_dd_release_pct: ddRel } : {}),
    } : {};
    Object.assign(ddExtra, taxExtra);   // ── LOT_COMP_TAX_20260924 ── rides on the same extras object
    const extras = { ...(max > 0 ? { lot_comp_max_lots: max } : {}), ...(compScaleRs ? {} : { lot_comp_scale_rs: false }), ...ddExtra };
    // ── LOT_COMP_EQ_20260924 ── equity mode: mode + capital per lot, no step/add
    if (compMode === "equity") {
      if (!base || cpl <= 0) return base;
      return { ...base, lot_comp_mode: "equity", lot_comp_capital_per_lot: cpl, ...extras };
    }
    if (!base || step <= 0 || add <= 0) return base;
    return { ...base, lot_comp_step_months: step, lot_comp_add_lots: add, ...extras,
      ...(dd > 0 && dd < 100 && cpl > 0 ? { lot_comp_capital_per_lot: cpl } : {}) };
  }, [buildConfigBase, compStep, compAdd, compMax, compScaleRs, compMode, compCpl, compDd, compDdMode, compDdRel, compTax]);
  // ── LOT_COMP_MAX_20260924 ── live ladder preview for the sub-section
  const compPreview = useMemo(() => {
    try { return lotCompOf(buildConfig(strategyId), dateFrom, dateTo); } catch { return null; }
  }, [buildConfig, strategyId, dateFrom, dateTo]);

  const startRunPolling = useCallback(() => {
    clearInterval(runPoll.current);
    runPoll.current = setInterval(async () => {
      try {
        const st = await apiCall("/api/backtest/run/status");
        setRunStatus(st);
        setRunRunning(st.running);
        if (!st.running) {
          clearInterval(runPoll.current);
          setRunError(st.error);
          setRunCancelling(false);
          if (st.run_id) await loadRunDetail(st.run_id);
        }
      } catch { /* keep polling */ }
    }, 1200);
  }, [loadRunDetail]);

  const startDhanPolling = useCallback(() => {
    clearInterval(dhanPoll.current);
    dhanPoll.current = setInterval(async () => {
      try {
        const st = await apiCall("/api/backtest/dhan/status");
        setDhanStatus(st);
        setDhanRunning(st.running);
        if (!st.running) {
          clearInterval(dhanPoll.current);
          setDhanError(st.error);
          setDhanCancelling(false);
          apiCall("/api/backtest/coverage?underlying=NIFTY").then(setCoverage).catch(() => {});
        }
      } catch { /* keep polling */ }
    }, 1500);
  }, []);

  // ── CORPUS_INVENTORY ── always-visible table of local data. The route
  // caches per db-file mtime, so this is instant unless a db just changed.
  const [invItems, setInvItems] = useState(null);
  const [invLoading, setInvLoading] = useState(false);
  const [invError, setInvError] = useState(null);
  const loadInventory = useCallback(async () => {
    setInvLoading(true); setInvError(null);
    try {
      const r = await apiCall("/api/backtest/corpus-inventory");
      setInvItems(r.items || []);
    } catch (e) { setInvError(String(e.message || e)); }
    finally { setInvLoading(false); }
  }, []);

  // ── STOCK_BACKFILL_UI ── one F&O stock's spot + monthly options →
  // corpus/<U>.db, via the shared Dhan creds. Same job/poll contract.
  const [stockU, setStockU] = useState("DIXON");
  const [stockFrom, setStockFrom] = useState(() => { const d = new Date(); d.setFullYear(d.getFullYear() - 5); return d.toISOString().slice(0, 10); });
  const [stockTo, setStockTo] = useState(() => new Date().toISOString().slice(0, 10));
  const [stockAtmW, setStockAtmW] = useState(10);
  const [stockDoSpot, setStockDoSpot] = useState(true);
  const [stockDoOpts, setStockDoOpts] = useState(true);
  const [stockStatus, setStockStatus] = useState(null);
  const [stockRunning, setStockRunning] = useState(false);
  const [stockCancelling, setStockCancelling] = useState(false);
  const [stockError, setStockError] = useState(null);
  const stockPoll = useRef(null);
  const startStockPolling = useCallback(() => {
    clearInterval(stockPoll.current);
    stockPoll.current = setInterval(async () => {
      try {
        const st = await apiCall("/api/backtest/stock-backfill/status");
        setStockStatus(st);
        setStockRunning(st.running);
        if (!st.running) {
          clearInterval(stockPoll.current);
          setStockError(st.error);
          setStockCancelling(false);
          loadInventory();   // ── CORPUS_INVENTORY ── corpus just changed
        }
      } catch { /* keep polling */ }
    }, 1500);
  }, [loadInventory]);
  const startStockBackfill = useCallback(async () => {
    setStockError(null); setStockStatus(null); setStockRunning(true);
    try {
      await apiCall("/api/backtest/stock-backfill/start", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ underlying: (stockU || "").toUpperCase().trim(), date_from: stockFrom, date_to: stockTo, atm_window: Number(stockAtmW) || 10, do_spot: stockDoSpot, do_options: stockDoOpts }),
      });
      startStockPolling();
    } catch (e) { setStockRunning(false); setStockError(String(e.message || e)); }
  }, [stockU, stockFrom, stockTo, stockAtmW, stockDoSpot, stockDoOpts, startStockPolling]);
  const cancelStockBackfill = useCallback(async () => {
    setStockCancelling(true);
    try { await apiCall("/api/backtest/stock-backfill/cancel", { method: "POST" }); } catch { /* ignore */ }
  }, []);

  // ── CORPUS_INVENTORY ── refresh on tab entry AND whenever any backfill
  // finishes while viewing. MUST live BELOW every state it lists: deps
  // arrays evaluate at render, and referencing a const declared later is a
  // temporal-dead-zone crash — exactly the bug this line once caused when
  // it sat above the stock states (2026-08-15 "Backtest page crashes").
  useEffect(() => {
    if (pageView === "backfill" && !dhanRunning && !spotRunning && !stockRunning) loadInventory();
  }, [pageView, dhanRunning, spotRunning, stockRunning, loadInventory]);

  // ── SPOT_BACKFILL ──
  const startSpotPolling = useCallback(() => {
    clearInterval(spotPoll.current);
    spotPoll.current = setInterval(async () => {
      try {
        const st = await apiCall("/api/backtest/dhan/spot/status");
        setSpotStatus(st);
        setSpotRunning(st.running);
        if (!st.running) {
          clearInterval(spotPoll.current);
          setSpotError(st.error);
          setSpotCancelling(false);
          loadInventory();   // ── CORPUS_INVENTORY ──
        }
      } catch { /* keep polling */ }
    }, 1500);
  }, [loadInventory]);

  // ── REHYDRATE ON MOUNT ──
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const c = await apiCall("/api/backtest/coverage?underlying=NIFTY");
        if (!cancelled) {
          setCoverage(c);
          if (c.available && !saved.dateFrom) { setDateFrom(c.date_from); setDateTo(c.full_chain_to || c.date_to); }   // ── DATA_RECORDER_20261029 ── default to the last full-chain day
        }
      } catch { /* ignore */ }

      try {
        const st = await apiCall("/api/backtest/run/status");
        if (cancelled) return;
        setRunStatus(st);
        if (st.running) { setRunRunning(true); startRunPolling(); }
        else if (st.run_id) { await loadRunDetail(st.run_id); }
        else {
          try {
            const list = await apiCall("/api/backtest/runs?limit=1");
            if (!cancelled && list.runs && list.runs.length) await loadRunDetail(list.runs[0].run_id);
          } catch { /* ignore */ }
        }
      } catch { /* ignore */ }

      try {
        const dh = await apiCall("/api/backtest/dhan/status");
        if (cancelled) return;
        setDhanStatus(dh);
        if (dh.running) { setDhanRunning(true); startDhanPolling(); }
      } catch { /* ignore */ }

      try {
        const sb = await apiCall("/api/backtest/stock-backfill/status");   // ── STOCK_BACKFILL_UI ──
        if (cancelled) return;
        setStockStatus(sb);
        if (sb.running) { setStockRunning(true); startStockPolling(); }
      } catch { /* ignore */ }
    })();
    return () => {
      cancelled = true;
      clearInterval(runPoll.current);
      clearInterval(dhanPoll.current);
    };
  }, []);

  // ── SPOT_BACKFILL actions ──
  const startSpotBackfill = useCallback(async () => {
    setSpotError(null);
    if (!dhanFrom || !dhanTo) { setSpotError("Pick the Dhan date range above"); return; }
    try {
      await apiCall("/api/backtest/dhan/spot/start", {
        method: "POST",
        body: JSON.stringify({ date_from: dhanFrom, date_to: dhanTo }),
      });
      setSpotRunning(true); setSpotStatus(null);
      startSpotPolling();
    } catch (e) { setSpotError(String(e.message || e)); }
  }, [dhanFrom, dhanTo, startSpotPolling]);
  const cancelSpotBackfill = useCallback(async () => {
    setSpotCancelling(true);
    try { await apiCall("/api/backtest/dhan/spot/cancel", { method: "POST" }); } catch { /* ignore */ }
  }, []);

  // ── Dhan backfill actions ──
  const startDhanBackfill = useCallback(async () => {
    setDhanError(null);
    if (!dhanFrom || !dhanTo) { setDhanError("Pick a Dhan date range"); return; }
    try {
      await apiCall("/api/backtest/dhan/backfill/start", {
        method: "POST",
        body: JSON.stringify({ underlying: "NIFTY", date_from: dhanFrom, date_to: dhanTo, atm_window: 10 }),
      });
      setDhanCancelling(false);
      setDhanRunning(true);
      startDhanPolling();
    } catch (e) { setDhanError(String(e.message || e)); }
  }, [dhanFrom, dhanTo, startDhanPolling]);

  const cancelDhanBackfill = useCallback(async () => {
    setDhanCancelling(true);
    try { await apiCall("/api/backtest/dhan/backfill/cancel", { method: "POST" }); } catch { /* ignore */ }
  }, []);

  // ── Run actions ──
  const [dataSource, setDataSource] = useState("dhan");   // ── RECORDED_SOURCE_20261031 ── "dhan" | "recorded"
  // ── RECORDED_SOURCE_FIX1_20261031 ── coverage (seam_ok, recorded_from) was
  // read once on mount, so a seam check passed on the Backfill tab did not
  // unlock "Use recorded data" until the page was reloaded. Re-read it every
  // time the Run tab is opened.
  useEffect(() => {
    if (pageView !== "run") return;
    apiCall("/api/backtest/coverage?underlying=NIFTY").then(setCoverage).catch(() => {});
  }, [pageView]);
  const startRun = useCallback(async () => {
    setRunError(null);
    // ── ONE_CONFIG_BUILDER ── startRun's historical inline config chain (a
    // diverging duplicate of buildConfig) is GONE. buildConfig is the single
    // source of truth for BOTH the Run button and the Queue path — verified
    // branch-equivalent for V1/V3/V5/HA/HAS before removal
    // (2026-07-05). One builder, one dependency array, one place to add
    // strategies; the icWingMode class of stale-config bug cannot recur here.
    const config_override = { ...buildConfig(strategyId), ...(dataSource === "recorded" ? { data_source: "recorded" } : {}) };
    try {
      await apiCall("/api/backtest/run/start", {
        method: "POST",
        body: JSON.stringify({ strategy_id: strategyId, underlying: "NIFTY", date_from: dateFrom, date_to: dateTo, config_override }),
      });
      setResultStrategy(strategyId);
      // ── RUN_PARAMS_DISPLAY ── show the fresh run's params immediately —
      // these header chips render the EXACT object just POSTed, so they are
      // the zero-cost tripwire: wrong chips = wrong config, no rebuild needed
      // to find out.
      setResultConfig(config_override);
      setResultMeta({ date_from: dateFrom, date_to: dateTo });
      setSummary(null); setTrades([]); setRunId(null);
      setRunCancelling(false);
      setRunRunning(true);
      startRunPolling();
    } catch (e) { setRunError(String(e.message || e)); }
    // ── ONE_CONFIG_BUILDER deps ── every form field now flows through
    // buildConfig; ITS dep array is the only one that must track state.
    // buildConfig's identity changes whenever any form field changes, which
    // refreshes this callback automatically. Do NOT re-add field deps here.
  }, [strategyId, dateFrom, dateTo, buildConfig, startRunPolling, dataSource]);

  const cancelRun = useCallback(async () => {
    setRunCancelling(true);
    try { await apiCall("/api/backtest/run/cancel", { method: "POST" }); } catch { /* ignore */ }
  }, []);

  // ── Time-of-Day-filtered trades (by ENTRY ist-time) ──
  const todTrades = useMemo(() => {
    if (todStart === "09:15" && todEnd === "15:30") return trades; // full window → no filter
    return trades.filter((t) => {
      const hm = istHM(t.entry_ts);
      return hm >= todStart && hm <= todEnd;
    });
  }, [trades, todStart, todEnd]);

  // ── Metrics (computed over the TOD-filtered set) ──
  const metrics = useMemo(() => computeMetrics(todTrades), [todTrades]);

  // Hourly P&L buckets (by ENTRY hour, IST) — for the Time-of-Day tab.
  const hourly = useMemo(() => {
    const map = {};
    for (const t of todTrades) {
      if (t.exit_price == null) continue;
      const hr = istHM(t.entry_ts).slice(0, 2) + ":00";
      if (!map[hr]) map[hr] = { hour: hr, pnl: 0, trades: 0, wins: 0 };
      const n = netOf(t);
      map[hr].pnl += n; map[hr].trades++; if (n > 0) map[hr].wins++;
    }
    return Object.values(map).sort((a, b) => a.hour.localeCompare(b.hour));
  }, [todTrades]);

  const { maxBdTrades, maxBdPnL } = useMemo(() => {
    if (!metrics) return { maxBdTrades: 1, maxBdPnL: 1 };
    const all = [...metrics.dteBreakdown, ...metrics.instrBreakdown, ...metrics.sideBreakdown];   // ── BT_DTE_BREAKDOWN_20260911 ──
    return {
      maxBdTrades: Math.max(...all.map((d) => d.trades), 1),
      maxBdPnL: Math.max(...all.map((d) => Math.max(d.profit, Math.abs(d.loss))), 1),
    };
  }, [metrics]);

  // ── Download CSV (client-side) ──
  const downloadCsv = useCallback(async () => {
    if (!trades.length) { setCsvMsg({ kind: "err", text: "Nothing to export yet — run a backtest first." }); return; }
    setCsvMsg({ kind: "info", text: "Preparing CSV…" });
    try {
      const csv = buildCsv(trades, summary, metrics, resultStrategy, resultConfig, summary?.diag_cbo || summary?.diag_brk || summary?.diag_stfc || summary?.diag_fvg || summary?.diag_emc || summary?.diag_vet || summary?.diag_tma2 || summary?.diag_ic3);   /* ── IC3_BACKTEST_20261205 ── */   /* TMA_V2 diag in the CSV — kept by TMA2_EXPERIMENTS_REVERT_20261016 */   /* ── VET_HEDGE_FIX_20261012 ── VET diag (wing counters) in the CSV */   // ── EMC_V1_20261011 ──   // ── CBO_PARAMS_EXPORT_20260830 ── ── BRK_V1_UI_20260830 ── ── STFC_OPT_20260913 ── ── FVG_V1_20260916 ──
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const safe = (x) => String(x || "").replace(/[^0-9A-Za-z_-]/g, "");
      const fname = `backtest_${safe(resultStrategy)}_${safe(dateFrom)}_to_${safe(dateTo)}` +
        `${runId ? "_" + safe(runId).slice(0, 8) : ""}.csv`;
      const a = document.createElement("a");
      a.href = url;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setCsvMsg({ kind: "ok", text: `Downloaded ${trades.length} trades → ${fname}` });
      setTimeout(() => setCsvMsg(null), 6000);
    } catch (e) {
      setCsvMsg({ kind: "err", text: `Export failed: ${String(e.message || e)}` });
    }
  }, [trades, summary, metrics, resultStrategy, dateFrom, dateTo, runId]);

  const resultIsHedge = resultStrategy === "SCALP_V3";
  const s = summary;

  const sortedTrades = React.useMemo(
    () => [...trades].sort((a, b) => (b.entry_ts || 0) - (a.entry_ts || 0)),
    [trades]
  );
  // Only these rows are rendered in the Summary table. The full `trades`,
  // `todTrades`, `metrics`, and CSV export are unaffected by this cap.
  const cappedTrades = React.useMemo(
    () => (showAllRows ? sortedTrades : sortedTrades.slice(0, TABLE_CAP)),
    [sortedTrades, showAllRows]
  );

  const runProg = runStatus?.progress;
  const runLabel = runCancelling
    ? "cancelling… (stops at the next checkpoint)"
    : runProg
    ? `day ${runProg.day}/${runProg.total_days}` +
      `${runProg.minutes_total ? ` · min ${runProg.minute}/${runProg.minutes_total}` : ""}` +
      ` · ${runProg.date}` +
      `${runStatus.eta_s != null ? ` · ETA ~${fmtDur(runStatus.eta_s)}` : ""}` +
      ` · elapsed ${fmtDur(runStatus.elapsed_s)}`
    : "starting…";
  const dhanProg = dhanStatus?.progress;
  const dhanLabel = dhanCancelling
    ? "cancelling… (stops at the next request)"
    : dhanProg
    ? `${dhanProg.done}/${dhanProg.planned} requests · ${dhanProg.chunk || ""} ${dhanProg.offset || ""} ${dhanProg.side || ""} · rows ${dhanProg.rows?.toLocaleString("en-IN") || 0}` +
      `${dhanStatus.eta_s != null ? ` · ETA ~${fmtDur(dhanStatus.eta_s)}` : ""}` +
      ` · elapsed ${fmtDur(dhanStatus.elapsed_s)}`
    : "starting…";

  const RESULT_TABS = [
    ["summary", "Summary"],
    ["advanced", "Advanced KPIs"],
    ["timeofday", "Time of Day"],
    ["exits", "Exit Reasons"],
    ["conditions", "Entry Conditions"],
    ["equity", "Equity Curve"],
    ["breakdown", "Breakdown"],
    ["daily", "Daily"],
    ["weekly", "Weekly"],
    ["monthly", "Monthly"],
  ];
  // ── YEARLY ── tab appears only when the loaded run spans >1 calendar year.
  // (PeriodGrid still renders fine if the tab was selected and a 1-year run
  // is then loaded — the tab just disappears from the strip.)
  if (metrics?.yearly?.length > 1) RESULT_TABS.push(["yearly", "Yearly"]);
  const tabBtn = (k) => ({
    padding: "7px 16px", borderRadius: 6, border: "none", cursor: "pointer",
    fontSize: 13, fontWeight: 600,
    background: resultTab === k ? colors.primary : "transparent",
    color: resultTab === k ? "#fff" : colors.text.muted,
  });

  return (
    <div style={{
      padding: spacing.xxl, background: colors.bg.page, color: colors.text.primary,   // ── THEME_KOLAM_P2_20260906 ──
      minHeight: "100vh", fontFamily: "var(--c-font-ui)", paddingBottom: 56,
    }}>
      <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700 }}>Backtest</h1>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
        <p style={{ margin: "4px 0 16px", fontSize: 12, color: colors.text.muted }}>
            { isIC3   /* ── IC3_BACKTEST_20261205 ── */
            ? `IC_V3 · NIFTY · SHORT STRANGLE${Number(ic3.wingMax) > 0 ? ` + ₹${ic3.wingMax} WINGS` : ""} (backtest only) · sell CE ≤₹${ic3.ceCap} + PE ≤₹${ic3.peCap} at ${ic3.entryTime} on the first ${ic3.entryDays} trading day${Number(ic3.entryDays) === 1 ? "" : "s"} after expiry · SL +${ic3.ceSl}${ic3.slMode === "pts" ? " pts" : "%"}${Number(ic3.trailPct) > 0 ? ` (→ entry after −${ic3.trailPct}%)` : ""} · ${ic3.checkTime} daily: close ${Number(ic3.lossBuf) > 0 ? `a leg more than ${ic3.lossBuf}% above its entry` : "every leg in loss"}${Number(ic3.reentryDays) > 0 ? ` · a side lost on day 1 is sold again on day${Number(ic3.reentryDays) > 2 ? `s 2–${ic3.reentryDays}` : " 2"}` : ""} · expiry day: close all at ${ic3.expiryExitTime}`   /* ── IC3_HEDGED_20261213 ── */
            : isEMC   /* ── EMC_V1_20261011 ── */
            ? `EMC_V1${emcLeg === "SELL" ? ` · SELL ${emcHedgeOn ? `+ wing ≤₹${emcHedgeMax}` : "(naked)"} — up sells PE, down sells CE` : ""} · NIFTY spot ${emcSpotTf}m EMA${emcFast}/${emcSlow} cross (candle close) → weekly ${emcDir === "BOTH" ? "CE/PE" : emcDir} ₹${emcSelMin}–₹${emcSelMax} (${emcSelPick}) → bought on its own ${emcOptTf}m EMA${emcFast}/${emcSlow} alignment (${emcOptCheck === "intrabar" ? "intrabar" : "candle close"}) · SL ${Number(emcSl) > 0 ? emcSl : "off"} / TP ${Number(emcTp) > 0 ? emcTp : "off"} pts${emcTrailOn ? ` · trail ${emcTrailGap}` : ""}${emcXover ? " · opposite-cross exit" : ""}${emcGapCross ? "" : " · gap crosses ignored"}${emcSkipFrom && emcSkipTo ? ` · no arming ${emcSkipFrom}–${emcSkipTo}` : ""} · entries < ${emcCutoff} · ${emcCarry ? "carry overnight (EOD only on expiry day)" : `EOD ${emcEod}`}`
            : isVET
            ? `VET_V1 · ${vetUnderlying} spot signals @ ${vetTf}m (EMA${vetEma1}/${vetEma2} + SMA${vetTrendLen} ± ATR${vetTrendLen}×${vetRangeLen} regime channel; inside the channel the trend reads FLAT and an open position is HELD, not closed) · option BUYING ${vetStrikeSel === "premium" ? `highest premium <${vetPremMax}` : `ATM${Number(vetAtmOffset) ? (Number(vetAtmOffset) > 0 ? `+${vetAtmOffset}` : vetAtmOffset) : ""}`} · ${vetDir === "BOTH" ? "long CE on up-trend, long PE on down-trend" : vetDir === "LONG" ? "CE only" : "PE only"} · ${vetEodSquare ? `squared daily at ${vetExitTime}` : "CARRIES OVERNIGHT"} · ${vetRollover ? `rolls at ${vetRollTime} on expiry day` : "exits on expiry day"}${Number(vetSlPct) > 0 ? ` · SL ${vetSlPct}%` : ""}${Number(vetTpPct) > 0 ? ` · TP ${vetTpPct}%` : ""}`
            : isVAP
            ? `VAP_V1 · anchored VWAP on the OPTION premium (5m bars, 09:15 anchor) · CE/PE signal contracts <${vapSigPrem} fixed at ${vapSelTime} and held all day · ${vapMode === "SELL" ? `SELL the OPPOSITE side <${vapMain.premium_max} + deep-OTM hedge <${vapHedge.premium_max} (SL/TP on the SOLD leg)` : "BUY the signal contract itself"} · ${vapBothSides ? "CE and PE independently" : "one slot — a two-sided break takes neither"} · re-entry needs a close back below VWAP · SL ${vapSlMode === "ATR" ? `ATR${vapAtrPeriod}×${vapAtrMult}` : `${vapSlPct}%`} · TP ${vapTpMode === "RR" ? `RR ${vapRr}` : `${vapTpPct}%`} · entries ${vapSessStart}–${vapSessEnd} · EOD ${vapExitTime}`
            : isTMA2
            ? `TMA_V2 · NIFTY spot signals (EMA13/55/89/144 STACK @5m, 5-day cross-day warmup) · ${tma2Mode === "SELL" ? "SELL opposite-of-trend premium + deep-OTM hedge (V1 spread mechanics; SL/TP on the SOLD leg)" : "BUY trend-side option (single leg)"} · one position at a time · 13/${tma2XoverRef} crossover exit ${tma2Xover ? "ON" : "OFF"} · EOD ${tma2ExitTime}`
            : isTMA
            ? `TMA_V1 · NIFTY spot signals (EMA5/13/89 @5m, cross-day warmed) · C1 CREDIT SPREAD — SELL trend-side premium + BUY deep-OTM hedge (both legs same entry/exit minute; SL/TP on the SELL leg only) · EOD ${tmaExitTime}`
            : isGC
            ? `GC_V1 · NIFTY spot signals @ ${gcTf}m (C1 breakout close → retest touch entry; SL = lookback-${gcSlLookback} candle close-beyond level; SL-flip re-entry chain) · option ${gcMode === "SELL" ? "SELL opposite side" : "BUY signal side"} <${gcPremMax} · cap ${gcMaxTrades}/day · EOD ${gcExitTime}`
            : isTSG
            ? `${strategyId} · NIFTY · TIME STRANGLE + HEDGES${isTSG2 ? ` · bank ₹${tsgBankTarget} ${tsgBankMode.toLowerCase()} ≤${tsgBankCutoff} · buy CE≤${tsgAdjCe} PE≤${tsgAdjPe} after ${[tsgAdjAfterIv ? "IV stop" : "", tsgAdjAfterSl ? "basket SL" : ""].filter(Boolean).join(" + ") || "—"}` : ""} (SELL body + BUY wings, premium-capped) · entry ${tsgEntryTime} (prev-candle close) · no per-leg SL/TP · exit when combined MTM ≥ ₹${tsgMtmTarget}${Number(tsgMtmSlLot) > 0 ? ` or ≤ -₹${Math.abs(tsgMtmSlLot)}/lot × lots${tsgMtmSlBasis === "POSITION" ? " (open-legs)" : ""}` : ""} else EOD ${tsgExitTime}`
            : isICV2
            ? `IC_V2 · NIFTY · IRON CONDOR + SL-ADJUSTMENT · entry ${icEntryTime} (3rd-candle close) · on a short's SL: partner→cost AND buy same-side after ${icAdjustDelay}s · carries overnight, closes at next ${icNextOpenTime} OPEN · ${icExpiryContract === "next" ? "expiry day: next week's contract, carried" : `expiry day ${icExpiryExitTime}`}`
            : isIC
            ? `IC_V1 · NIFTY · IRON CONDOR (SELL body + BUY wings) · entry ${icEntryTime} (3rd-candle close) · MTC · EOD ${icExitTime}`
            : isHA
            ? `HA_V1 · NIFTY · option-BUYING (LONG) · Heikin Ashi · 1-minute candles · conds ${haConds.map((c) => c.replace("COND", "C")).join("+")}`
            : isV5
            ? "SCALP V5 · NIFTY · option-BUYING (LONG) · 3-minute candles · EMA8 crosses above EMA20-High · EMA exit / SL / TP"
            : isHedge
            ? "SCALP V3 · NIFTY · option-BUYING hedge · signal tracked, opposite-side hedge bought (LONG)"
            : "SCALP V1 · NIFTY · short-selling · 1-minute OHLC · pessimistic fills"}
        </p>
        <div style={{ display: "flex", gap: 4, background: colors.bg.secondary, padding: 4, borderRadius: 8, border: `1px solid ${colors.border.light}` }}>
            {[["run", "Run"], ["queue", "Queue"], ["backfill", "Backfill"], ["compare", "Compare Runs"], ["portfolio", "Portfolio"], ["parity", "Parity"]].map(([k, label]) => (
            <button key={k} onClick={() => setPageView(k)}
                style={{ padding: "6px 14px", borderRadius: 6, border: "none", cursor: "pointer", fontSize: 13, fontWeight: 600,
                background: pageView === k ? colors.primary : "transparent",
                color: pageView === k ? "#fff" : colors.text.muted }}>
                {label}
            </button>
            ))}
        </div>
        </div>

      {pageView === "queue" ? (
        <BacktestQueue
          colors={colors} spacing={spacing} typography={typography} Card={Card}
          apiCall={apiCall}
          onDownloadRuns={(ids, prog) => downloadRunCsvFiles(apiCall, ids, prog)}   /* ── RUN_CSV_DOWNLOAD_20261016 ── */
          strategyId={strategyId} dateFrom={dateFrom} dateTo={dateTo}
          buildConfig={buildConfig}
          onOpenRun={async (rid) => {
            setPageView("run");
            await loadRunDetail(rid);
            setResultTab("summary");
          }}
        />
      ) : pageView === "backfill" ? (
        /* ── BACKFILL_PAGE BEGIN ── NIFTY weekly options (Dhan) + NIFTY spot
           + per-stock corpora, gathered from the Run page into one tab. ── */
        <>
        {/* ── CORPUS_INVENTORY ── */}
        <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: spacing.md }}>
            <div style={{ ...typography.label, color: colors.text.muted }}>Local data inventory</div>
            <button style={btn("default")} onClick={loadInventory} disabled={invLoading}>
              {invLoading ? "Scanning…" : "Refresh"}
            </button>
          </div>
          {invError && <div style={{ fontSize: 12, color: colors.loss }}>{invError}</div>}
          {!invError && invItems === null && <div style={{ fontSize: 12, color: colors.text.muted }}>Scanning local corpora…</div>}
          {!invError && invItems !== null && invItems.length === 0 && (
            <div style={{ fontSize: 12, color: colors.text.muted }}>No local data yet — run a backfill below.</div>
          )}
          {!invError && invItems !== null && invItems.length > 0 && (
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ color: colors.text.muted, textAlign: "left" }}>
                    {["Underlying", "Data", "From", "To", "Days", "Rows", "DB", "Location", "Size"].map((h) => (
                      <th key={h} style={{ padding: "6px 10px", borderBottom: `1px solid ${colors.border.dark}`, fontWeight: 600, whiteSpace: "nowrap" }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {invItems.map((it, i) => (
                    <tr key={`${it.db_path}-${it.underlying}-${it.kind}`} style={{ background: i % 2 ? "transparent" : colors.bg.secondary }}>
                      <td style={{ padding: "6px 10px", fontWeight: 600, color: colors.text.primary }}>{it.underlying}</td>
                      <td style={{ padding: "6px 10px", color: it.kind === "ERROR" ? colors.loss : colors.text.secondary }}>{it.kind === "ERROR" ? `ERROR: ${it.error}` : (it.kind === "OPTIONS" ? "Options" : it.kind === "SPOT" ? "Spot" : it.kind)}</td>
                      <td style={{ padding: "6px 10px", fontFamily: "monospace" }}>{it.date_from || "—"}</td>
                      <td style={{ padding: "6px 10px", fontFamily: "monospace" }}>{it.date_to || "—"}</td>
                      <td style={{ padding: "6px 10px", textAlign: "right" }}>{it.days?.toLocaleString("en-IN") ?? "—"}</td>
                      <td style={{ padding: "6px 10px", textAlign: "right" }}>{Number(it.rows || 0).toLocaleString("en-IN")}</td>
                      <td style={{ padding: "6px 10px" }}>{it.db_name}</td>
                      <td style={{ padding: "6px 10px", color: colors.text.muted, maxWidth: 320, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={it.db_path}>{it.db_path}</td>
                      <td style={{ padding: "6px 10px", textAlign: "right", whiteSpace: "nowrap" }}>{it.size_gb != null ? `${it.size_gb} GB` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        {/* ── CHECKS_LAYOUT_20261029 ── own NIFTY data recorder (moved here from the Dashboard) */}
        <RecorderPanel Card={Card} btn={btn} inputStyle={inputStyle} />
      {/* ── DATA / BACKFILL PANEL (Dhan expired weeklies only) ── */}
      <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
        <div>
          <div style={{ ...typography.label, color: colors.text.muted, marginBottom: 4 }}>Historical data</div>
          <div style={{ fontSize: 13, color: colors.text.secondary }}>
            {coverage?.available
              ? <>Corpus: <b>{coverage.date_from}</b> → <b>{coverage.date_to}</b> · {coverage.candles?.toLocaleString("en-IN")} candles{coverage.full_chain_to ? <> · full option chain to <b>{coverage.full_chain_to}</b></> : null}</>   /* ── DATA_RECORDER_20261029 ── */
              : "No data yet — use the Dhan backfill below to fill the NIFTY expired-weeklies corpus."}
          </div>
        </div>

        <div style={{ marginTop: spacing.md }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: spacing.md }}>
            <div>
              <div style={{ ...typography.label, color: colors.text.muted, marginBottom: 4 }}>Dhan backfill (expired weeklies)</div>
              <div style={{ fontSize: 12, color: colors.text.secondary }}>
                {dhanStatus?.creds_set
                  ? <>Fills the exact per-week NIFTY contracts Kite can't return. ATM±10. Client <b>{dhanStatus.client_id}</b>.</>
                  : "Add Dhan credentials in Connections to enable expired-options backfill."}
              </div>
            </div>
            <div style={{ display: "flex", gap: spacing.sm, alignItems: "flex-end", flexWrap: "wrap" }}>
              <Field label="Dhan from"><input type="date" style={inputStyle} value={dhanFrom} onChange={(e) => setDhanFrom(e.target.value)} /></Field>
              <Field label="Dhan to"><input type="date" style={inputStyle} value={dhanTo} onChange={(e) => setDhanTo(e.target.value)} /></Field>
              <button style={btn("default")} disabled={dhanRunning || !dhanStatus?.creds_set} onClick={startDhanBackfill}>
                {dhanRunning ? "Backfilling…" : "Backfill (Dhan)"}
              </button>
              {dhanRunning && (
                <button style={btn("danger")} onClick={cancelDhanBackfill} disabled={dhanCancelling}>
                  {dhanCancelling ? "Cancelling…" : "Cancel"}
                </button>
              )}
            </div>
          </div>
          {dhanRunning && <ProgressBar pct={dhanStatus?.pct} label={dhanLabel} />}
          {!dhanRunning && dhanStatus?.result && !dhanError && (
            <div style={{ marginTop: spacing.md, fontSize: 12, color: colors.profit }}>
              Done · {dhanStatus.result.rows_upserted?.toLocaleString("en-IN")} rows · {dhanStatus.result.days_covered} days · {dhanStatus.result.expiries?.length || 0} expiries · {dhanStatus.result.requests} requests
              {dhanStatus.result.errors?.length ? ` · ${dhanStatus.result.errors.length} call errors` : ""}
            </div>
          )}
          {dhanError && (
            <div style={{ marginTop: spacing.md, fontSize: 12, color: dhanError === "cancelled" ? colors.warning : colors.loss }}>
              {dhanError === "cancelled" ? "Dhan backfill cancelled." : dhanError}
            </div>
          )}

          {/* ── SPOT_BACKFILL ── */}
          <div style={{ marginTop: spacing.md, paddingTop: spacing.md, borderTop: `1px solid ${colors.border.dark}` }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: spacing.md }}>
              <div>
                <div style={{ ...typography.label, color: colors.text.muted, marginBottom: 4 }}>NIFTY spot backfill (index 1m)</div>
                <div style={{ fontSize: 12, color: colors.text.secondary }}>
                  Index candles for spot-signal strategies (pivots / SMA / SuperTrend). Uses the date range above. Safe to re-run — it only tops up.
                </div>
              </div>
              <div style={{ display: "flex", gap: spacing.sm, alignItems: "center" }}>
                <button style={btn("default")} disabled={spotRunning || dhanRunning || !dhanStatus?.creds_set} onClick={startSpotBackfill}>
                  {spotRunning ? "Backfilling spot…" : "Backfill spot"}
                </button>
                {spotRunning && (
                  <button style={btn("danger")} onClick={cancelSpotBackfill} disabled={spotCancelling}>
                    {spotCancelling ? "Cancelling…" : "Cancel"}
                  </button>
                )}
              </div>
            </div>
            {spotRunning && <ProgressBar pct={spotStatus?.pct}
              label={spotStatus?.progress ? `${spotStatus.progress.date_from} → ${spotStatus.progress.date_to} · chunk ${spotStatus.progress.chunk}/${spotStatus.progress.total_chunks} · ${Number(spotStatus.progress.rows || 0).toLocaleString("en-IN")} rows` : "starting…"} />}
            {!spotRunning && spotStatus?.result && !spotError && (
              <div style={{ marginTop: spacing.sm, fontSize: 12, color: colors.profit }}>
                Done · {Number(spotStatus.result.rows_upserted || 0).toLocaleString("en-IN")} candles · {Object.keys(spotStatus.result.years || {}).length} years · first {spotStatus.result.first_candle_ist}
                {spotStatus.result.dupes_collapsed ? ` · ${spotStatus.result.dupes_collapsed} vendor dupes collapsed` : ""}
                {spotStatus.result.thin_days?.length ? ` · ${spotStatus.result.thin_days.length} thin days (half-sessions)` : ""}
              </div>
            )}
            {spotError && (
              <div style={{ marginTop: spacing.sm, fontSize: 12, color: spotError === "cancelled" ? colors.warning : colors.loss }}>
                {spotError === "cancelled" ? "Spot backfill cancelled." : spotError}
              </div>
            )}
          </div>
        </div>
      </Card>


        {/* ── STOCK_BACKFILL_UI ── any F&O stock → corpus/<U>.db ── */}
        <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: spacing.md }}>
            <div>
              <div style={{ ...typography.label, color: colors.text.muted, marginBottom: 4 }}>Stock backfill (spot 1m + expired monthly options)</div>
              <div style={{ fontSize: 12, color: colors.text.secondary, maxWidth: 640 }}>
                Fills <b>~/.scalp-app/backtest/corpus/&lt;SYMBOL&gt;.db</b> from Dhan (5-year rolling window, ATM±{stockAtmW || 10} both sides, monthly expiries stamped by the shared stock calendar). Uses the same Dhan credentials. SecurityIds and lot size resolve from the scrip master automatically; non-F&O symbols fail loudly. Re-runs only top up.
              </div>
            </div>
            <div style={{ display: "flex", gap: spacing.sm, alignItems: "flex-end", flexWrap: "wrap" }}>
              <Field label="Symbol"><input type="text" style={{ ...inputStyle, width: 110 }} value={stockU} onChange={(e) => setStockU(e.target.value.toUpperCase())} placeholder="DIXON" /></Field>
              <Field label="From"><input type="date" style={inputStyle} value={stockFrom} onChange={(e) => setStockFrom(e.target.value)} /></Field>
              <Field label="To"><input type="date" style={inputStyle} value={stockTo} onChange={(e) => setStockTo(e.target.value)} /></Field>
              <Field label="ATM ±"><input type="number" style={{ ...inputStyle, width: 64 }} value={stockAtmW} onChange={(e) => setStockAtmW(Number(e.target.value))} title="Strike offsets fetched each side of ATM. 10 covers ~6-7% either way on most stocks; raise to 15 if far-OTM hedges report geometry skips." /></Field>
              <label style={{ fontSize: 12, color: colors.text.secondary, display: "flex", alignItems: "center", gap: 4 }}>
                <input type="checkbox" checked={stockDoSpot} onChange={(e) => setStockDoSpot(e.target.checked)} /> spot
              </label>
              <label style={{ fontSize: 12, color: colors.text.secondary, display: "flex", alignItems: "center", gap: 4 }}>
                <input type="checkbox" checked={stockDoOpts} onChange={(e) => setStockDoOpts(e.target.checked)} /> options
              </label>
              <button style={btn("default")} disabled={stockRunning || dhanRunning || spotRunning || !dhanStatus?.creds_set || !(stockU || "").trim() || (!stockDoSpot && !stockDoOpts)} onClick={startStockBackfill}>
                {stockRunning ? "Backfilling…" : "Backfill stock"}
              </button>
              {stockRunning && (
                <button style={btn("danger")} onClick={cancelStockBackfill} disabled={stockCancelling}>
                  {stockCancelling ? "Cancelling…" : "Cancel"}
                </button>
              )}
            </div>
          </div>
          {stockRunning && <ProgressBar pct={stockStatus?.pct}
            label={stockStatus?.progress?.phase === "options"
              ? `${stockStatus.underlying} options · ${stockStatus.progress.done}/${stockStatus.progress.planned} calls · ${Number(stockStatus.progress.rows || 0).toLocaleString("en-IN")} rows · ${stockStatus.progress.chunk || ""}`
              : stockStatus?.progress?.phase === "spot"
                ? `${stockStatus.underlying} spot · chunk ${stockStatus.progress.chunk}/${stockStatus.progress.total_chunks} · ${Number(stockStatus.progress.rows || 0).toLocaleString("en-IN")} rows`
                : `${stockStatus?.underlying || ""} · resolving scrip master…`} />}
          {!stockRunning && stockStatus?.result && !stockError && (
            <div style={{ marginTop: spacing.md, fontSize: 12, color: colors.profit }}>
              Done · {stockStatus.result.underlying} (lot {stockStatus.result.lot_size})
              {stockStatus.result.spot ? <> · spot {Number(stockStatus.result.spot.rows_upserted || 0).toLocaleString("en-IN")} rows</> : null}
              {stockStatus.result.options ? <> · options {Number(stockStatus.result.options.rows_upserted || 0).toLocaleString("en-IN")} rows / {stockStatus.result.options.days_covered} days / {stockStatus.result.options.expiries?.length || 0} expiries{stockStatus.result.options.errors?.length ? ` / ${stockStatus.result.options.errors.length} errors` : ""}</> : null}
              {stockStatus.result.coverage?.thin_option_days?.length ? <> · thinnest day {stockStatus.result.coverage.thin_option_days[0]?.date} ({stockStatus.result.coverage.thin_option_days[0]?.rows} rows)</> : null}
            </div>
          )}
          {stockError && (
            <div style={{ marginTop: spacing.md, fontSize: 12, color: stockError === "cancelled" ? colors.warning : colors.loss }}>
              {stockError === "cancelled" ? "Stock backfill cancelled." : stockError}
            </div>
          )}
        </Card>
        </>
        /* ── BACKFILL_PAGE END ── */
      ) : pageView === "parity" ? (
        /* ── PARITY_V1_20261030 ── backtest-vs-app parity for one recorded day */
        <ParityPanel Card={Card} btn={btn} inputStyle={inputStyle} apiCall={apiCall} fmtInr={fmtInr} />
      ) : pageView === "compare" ? (
        <RunComparison
          colors={colors} spacing={spacing} typography={typography} pnlStyle={pnlStyle}
          Card={Card} KpiTile={KpiTile}
          apiCall={apiCall} fmtInr={fmtInr} fmtTs={fmtTs}
          computeMetrics={computeMetrics} EquityCurve={EquityCurve}
          onDownloadRuns={(ids, prog) => downloadRunCsvFiles(apiCall, ids, prog)}   /* ── RUN_CSV_DOWNLOAD_20261016 ── */
          onOpenRun={async (rid) => {
            setPageView("run");
            await loadRunDetail(rid);
            setResultTab("summary");
          }}
        />
      ) : pageView === "portfolio" ? (
        /* ── PORTFOLIO_VIEW BEGIN ── */
        <Portfolio
          colors={colors} spacing={spacing} typography={typography} pnlStyle={pnlStyle}
          Card={Card} KpiTile={KpiTile}
          apiCall={apiCall} fmtInr={fmtInr} fmtTs={fmtTs}
          describeConfig={describeConfig}
          buildConfig={buildConfig}
          defaultFrom={dateFrom} defaultTo={dateTo}
          onOpenRun={async (rid) => {
            setPageView("run");
            await loadRunDetail(rid);
            setResultTab("summary");
          }}
        />
        /* ── PORTFOLIO_VIEW END ── */
      ) : (
      <>

      {/* ── Strategy selector (SCALP only) ── */}
      <div style={{ display: "flex", gap: spacing.sm, marginBottom: spacing.lg }}>
        {[
          { id: "SCALP_V1", label: "SCALP V1", sub: "short" },
          { id: "SCALP_V3", label: "SCALP V3", sub: "hedge" },
          { id: "SCALP_V5", label: "SCALP V5", sub: "buy" },
          { id: "HA_V1", label: "HA V1", sub: "heikin ashi" },
          { id: "IC_V1", label: "IC V1", sub: "iron condor" },
          { id: "IC_V2", label: "IC V2", sub: "condor + adj" },   // ── IC_V2 ──
          { id: "IC_V4", label: "IC V4", sub: "Icefield" },   // ── IC4_ICEFIELD_20261211 ──
          { id: "IC_V3", label: "IC V3", sub: "3-day strangle" },   // ── IC3_BACKTEST_20261205 ──
          { id: "TSG_V1", label: "TSG V1", sub: "time strangle" },   // ── TSG_V1 ──
          { id: "TSG_V2", label: "TSG V2", sub: "Tigris 2 · bank + buy" },   // ── TSG_V2_20261216 ──
          { id: "GC_V1", label: "GC V1", sub: "first-candle retest" },   // ── GC_V1 ──
          { id: "TMA_V1", label: "TMA V1", sub: "3-EMA cross" },   // ── TMA_V1 ──
          { id: "TMA_V2", label: "TMA V2", sub: "4-EMA stack" },   // ── TMA_V2 ──
          // ── VAP_BT_UI_HIDE_20260827 ── VAP_V1 chip removed from Backtest UI (backend +
          // isVAP panel + sweep axes + compare rows all retained for revival):
          // { id: "VAP_V1", label: "VAP V1", sub: "option VWAP" },   // ── VAP_V1 ──
          { id: "VET_V1", label: "VET V1", sub: "EMA trend + regime" },   // ── VET_V1 ──
          { id: "CBO_V1", label: "CBO V1", sub: "prev-candle breakout" },   // ── CBO_V1_UI_20260829 ──
          { id: "BRK_V1", label: "BRK V1", sub: "09:25 ₹180 breakout" },   // ── BRK_V1_UI_20260830 ──
          { id: "ORB_V1", label: "ORB V1", sub: "ORB breakout" },   // ── ORB_V1_UI_20260903 ──
          { id: "STFC_V1", label: "STFC V1", sub: "SuperTrend flip-confirm" },   // ── STFC_OPT_20260913 ──
          { id: "FVG_V1", label: "FVG V1", sub: "FVG retest" },   // ── FVG_V1_20260916 ──
          { id: "EMC_V1", label: "EMC V1", sub: "EMA 7/20 spot→option" },   // ── EMC_FORM_EDE_20261215 ──   // ── EMC_V1_20261011 ──
        ].map((o) => {
          const active = strategyId === o.id;
          return (
            <button key={o.id} onClick={() => setStrategyId(o.id)}
              style={{
                padding: "8px 16px", borderRadius: 7, cursor: "pointer",
                border: `1px solid ${active ? colors.primary : colors.border.light}`,
                background: active ? colors.primaryBg : colors.bg.secondary,
                color: active ? colors.primary : colors.text.secondary,
                fontSize: 13, fontWeight: 600,
                display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 1,
              }}>
              {o.label}
              <span style={{ fontSize: 9, opacity: 0.7, fontWeight: 400 }}>{o.sub}</span>
            </button>
          );
        })}
      </div>

      {/* ── BACKTEST PANEL ── */}
      <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
        <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>Run parameters</div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))", gap: spacing.md }}>
          <Field label="Date from"><input type="date" style={inputStyle} value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} /></Field>
          <Field label="Date to"><input type="date" style={inputStyle} value={dateTo} onChange={(e) => setDateTo(e.target.value)} /></Field>
          {/* ── LOT_COMP_MAX_20260924 ── compounding fields moved to their own
              full-width sub-section at the bottom of this grid */}
          {/* ── IC_V1 ── hidden for IC (and TSG): the premium caps live PER
              LEG in the grid below; a shared band here would be a dead knob */}
          {!isIC && !isIC3 && !isTSG && !isTMA && !isTMA2 && !isGC && !isVET && !isCBO && !isBRK && !isORB && !isSTFC && !isFVG && !isEMC && (   // ── STFC_OPT_20260913 ── ── FVG_V1_20260916 ── ── EMC_V1_20261011 ──
            <>
              <Field label="Premium min"><input type="number" style={inputStyle} value={premiumMin} onChange={(e) => setPremiumMin(e.target.value)} /></Field>
              <Field label="Premium max"><input type="number" style={inputStyle} value={premiumMax} onChange={(e) => setPremiumMax(e.target.value)} /></Field>
            </>
          )}
          {!isV5 && !isHA && !isIC && !isIC3 && !isTSG && !isTMA && !isTMA2 && !isGC && !isVET && !isCBO && !isBRK && !isORB && !isSTFC && !isFVG && !isEMC && (   // ── STFC_OPT_20260913 ── ── FVG_V1_20260916 ── ── EMC_V1_20261011 ──
            <>
              <Field label="Risk:Reward"><input type="number" step="0.1" style={inputStyle} value={rr} onChange={(e) => setRr(e.target.value)} /></Field>
              <Field label="Min SL pts"><input type="number" style={inputStyle} value={minSl} onChange={(e) => setMinSl(e.target.value)} /></Field>
              <Field label="Max SL cap"><input type="number" style={inputStyle} value={maxSl} onChange={(e) => setMaxSl(e.target.value)} /></Field>
              <Field label="Risk Max SL"><input type="number" style={inputStyle} value={riskMaxSl} onChange={(e) => setRiskMaxSl(e.target.value)} /></Field>
            </>
          )}
          {/* ── SCALP_V1_BT_FILTERS_UI_20260823 ── V1-only entry filters.
              Blackout is HALF-OPEN [start, end) on the entry STAMP (candle
              close): a 14:00 entry is allowed, a 12:00 entry is blocked.
              Cap 0 = off. Both default off — baseline runs are unchanged. */}
          {strategyId === "SCALP_V1" && (
            <>
              <Field label="Entry blackout">
                <select style={inputStyle} value={v1BoEnabled ? "1" : "0"} onChange={(e) => setV1BoEnabled(e.target.value === "1")}>
                  <option value="0">Off</option>
                  <option value="1">On</option>
                </select>
              </Field>
              {v1BoEnabled && (
                <>
                  <Field label="Blackout start"><input type="text" style={inputStyle} value={v1BoStart} onChange={(e) => setV1BoStart(e.target.value)} /></Field>
                  <Field label="Blackout end"><input type="text" style={inputStyle} value={v1BoEnd} onChange={(e) => setV1BoEnd(e.target.value)} /></Field>
                </>
              )}
              <Field label="Max trades/day"><input type="number" min="0" style={inputStyle} value={v1MaxTradesDay} onChange={(e) => setV1MaxTradesDay(e.target.value)} /></Field>
              {/* ── SCALP_V1_PARALLEL_20260823 ── 1 = serial; N>1 = N processes,
                  identical results. Sensible ceiling: number of CPU cores. */}
              <Field label="Workers"><input type="number" min="1" max="16" style={inputStyle} value={v1Workers} onChange={(e) => setV1Workers(e.target.value)} /></Field>
              {/* ── SCALP_V1_ENTRY_SIZING_20260823 ── D8.2: constant rupee
                  risk via lots (pair with a raised/removed Max SL cap).
                  D8.3: skip overextended entries; 0 = off. */}
              <Field label="Risk sizing">
                <select style={inputStyle} value={v1RiskSizing ? "1" : "0"} onChange={(e) => setV1RiskSizing(e.target.value === "1")}>
                  <option value="0">Off (fixed lots)</option>
                  <option value="1">On (₹ risk/trade)</option>
                </select>
              </Field>
              {v1RiskSizing && (
                <Field label="₹ risk/trade"><input type="number" min="1000" step="500" style={inputStyle} value={v1RupeeRisk} onChange={(e) => setV1RupeeRisk(e.target.value)} /></Field>
              )}
              <Field label="Max spread pts"><input type="number" min="0" style={inputStyle} value={v1MaxSpread} onChange={(e) => setV1MaxSpread(e.target.value)} /></Field>
              {/* ── SCALP_V1_EMA_GATE_20260824 ── D10.1: sell only when the
                  gate EMA of the premium falls ≥ min slope over the lookback;
                  unwarmed slope blocks (fail closed). D10.2: TP = risk × mult
                  below entry; 1 = classic prev-red-low target. */}
              <Field label="EMA gate">
                <select style={inputStyle} value={v1EmaGate ? "1" : "0"} onChange={(e) => setV1EmaGate(e.target.value === "1")}>
                  <option value="0">Off</option>
                  <option value="1">On</option>
                </select>
              </Field>
              {v1EmaGate && (
                <>
                  <Field label="Gate EMA period"><input type="number" min="10" max="300" style={inputStyle} value={v1EmaPeriod} onChange={(e) => setV1EmaPeriod(e.target.value)} /></Field>
                  <Field label="Slope lookback"><input type="number" min="1" style={inputStyle} value={v1EmaLookback} onChange={(e) => setV1EmaLookback(e.target.value)} /></Field>
                  <Field label="Min slope pts"><input type="number" min="0" step="0.1" style={inputStyle} value={v1EmaMinSlope} onChange={(e) => setV1EmaMinSlope(e.target.value)} /></Field>
                </>
              )}
              <Field label="TP multiplier"><input type="number" min="0.5" step="0.1" style={inputStyle} value={v1TpMult} onChange={(e) => setV1TpMult(e.target.value)} /></Field>
              {/* ── SCALP_V1_LIVE_SETTINGS_20260825 ── fresh entry is
                  hardcoded ON in the engine; control removed. */}
              {/* ── SCALP_V1_MTM_STOP_20260824 ── ₹; 0 = off */}
              <Field label="Daily MTM stop ₹"><input type="number" min="0" step="5000" style={inputStyle} value={v1MtmLoss} onChange={(e) => setV1MtmLoss(e.target.value)} /></Field>
              {/* ── SCALP_V1_HEDGE_LEG_20260824 ── protective buy for margin
                  benefit; backtest shows its COST. */}
              <Field label="Hedge leg">
                <select style={inputStyle} value={v1Hedge ? "1" : "0"} onChange={(e) => setV1Hedge(e.target.value === "1")}>
                  <option value="0">Off</option>
                  <option value="1">On (buy)</option>
                </select>
              </Field>
              {v1Hedge && (
                <Field label="Hedge max ₹"><input type="number" min="1" step="1" style={inputStyle} value={v1HedgeMaxPrem} onChange={(e) => setV1HedgeMaxPrem(e.target.value)} /></Field>
              )}
              {/* ── SCALP_V1_VWAP_20260825 ── sell only below session VWAP of
                  the premium; min pts below (0 = any). */}
              <Field label="VWAP filter">
                <select style={inputStyle} value={v1Vwap ? "1" : "0"} onChange={(e) => setV1Vwap(e.target.value === "1")}>
                  <option value="0">Off</option>
                  <option value="1">On (below)</option>
                </select>
              </Field>
              {v1Vwap && (
                <Field label="Min pts below"><input type="number" step="0.5" style={inputStyle} value={v1VwapMinBelow} onChange={(e) => setV1VwapMinBelow(e.target.value)} /></Field>
              )}
              {/* ── SCALP_V1_UI_TIDY_20260827 ── negative = tolerance band
                  (Config B uses -10: entries allowed within +10 of the
                  session average). min="0" removed — this is a sealed
                  parameter now, not a typed-input trick. */}
              {/* ── SCALP_V1_ATM_SKEW_20260826 ── CE sell needs ATM PE dearer
                  than ATM CE by >= min pts (PE sell mirrored). */}
              {/* ── SCALP_V1_ATM_SKEW_FLIP_20260826 ── one control, three
                  states, so a paired demo differs ONLY in direction.
                  "cheaper" = the rule as first specified (CE sell needs ATM
                  PE dearer); "dearer" = the inverted hypothesis. */}
              <Field label="ATM skew">
                <select style={inputStyle}
                  value={!v1AtmSkew ? "0" : (v1AtmSkewInvert ? "2" : "1")}
                  onChange={(e) => { const v = e.target.value; setV1AtmSkew(v !== "0"); setV1AtmSkewInvert(v === "2"); }}>
                  <option value="0">Off</option>
                  <option value="1">Sell cheaper side</option>
                  <option value="2">Sell dearer side (inverted)</option>
                </select>
              </Field>
              {v1AtmSkew && (
                <Field label="Min skew pts"><input type="number" min="0" step="0.5" style={inputStyle} value={v1AtmSkewMin} onChange={(e) => setV1AtmSkewMin(e.target.value)} /></Field>
              )}
            </>
          )}
          {isHedge && (
            <Field label="Hedge SL pts"><input type="number" style={inputStyle} value={hedgeSl} onChange={(e) => setHedgeSl(e.target.value)} /></Field>
          )}
          {/* ── V3_RISK_LIMITS BEGIN ── daily/monthly ₹ guards (V3 only).
              Cumulative = realized net + open MTM, clamped INTRABAR at the
              exact threshold price; 0 = disabled. */}
          {isV3 && (
            <>
              <Field label="Daily Max Loss ₹"><input type="number" min="0" style={inputStyle} value={v3DayMaxLoss} onChange={(e) => setV3DayMaxLoss(e.target.value)} /></Field>
              <Field label="Daily Max Profit ₹"><input type="number" min="0" style={inputStyle} value={v3DayMaxProfit} onChange={(e) => setV3DayMaxProfit(e.target.value)} /></Field>
              <Field label="Monthly Max Loss ₹"><input type="number" min="0" style={inputStyle} value={v3MonMaxLoss} onChange={(e) => setV3MonMaxLoss(e.target.value)} /></Field>
              <Field label="Monthly Max Profit ₹"><input type="number" min="0" style={inputStyle} value={v3MonMaxProfit} onChange={(e) => setV3MonMaxProfit(e.target.value)} /></Field>
              {/* ── V3_TRADE_COUNT_LIMITS ── per-day trade-count caps.
                  Counted at ENTRY per TRADED (hedge) side; 0 = disabled. */}
              <Field label="Max Trades/Day"><input type="number" min="0" step="1" style={inputStyle} value={v3MaxTradesDay} onChange={(e) => setV3MaxTradesDay(e.target.value)} /></Field>
              <Field label="Max Trades/Side/Day"><input type="number" min="0" step="1" style={inputStyle} value={v3MaxTradesSide} onChange={(e) => setV3MaxTradesSide(e.target.value)} /></Field>
              {/* ── SCALP_V3_PARALLEL_20260826 ── 1 = serial; N>1 = N processes,
                  identical results (month-aligned day sharding). */}
              <Field label="Workers"><input type="number" min="1" max="16" style={inputStyle} value={v3Workers} onChange={(e) => setV3Workers(e.target.value)} /></Field>
              {/* ── SCALP_V3_TPMULT_20260826 ── signal TP = entry − risk×mult
                  (shared-engine math). 1 = neutral (key omitted). */}
              <Field label="TP Mult"><input type="number" min="0" step="0.5" style={inputStyle} value={v3TpMult} onChange={(e) => setV3TpMult(e.target.value)} /></Field>
              {/* ── SCALP_V3_EMA_GATE_20260826 ── signal-premium EMA must be
                  FALLING >= min slope over the lookback; warmup blocks
                  (fail-closed, V1 doctrine). Off = keys omitted. */}
              <Field label="EMA Gate">
                <select style={inputStyle} value={v3EmaGate ? "1" : "0"} onChange={(e) => setV3EmaGate(e.target.value === "1")}>
                  <option value="0">Off</option>
                  <option value="1">On</option>
                </select>
              </Field>
              {v3EmaGate && (
                <>
                  <Field label="Gate EMA Period"><input type="number" min="2" style={inputStyle} value={v3EmaPeriod} onChange={(e) => setV3EmaPeriod(e.target.value)} /></Field>
                  <Field label="Slope Lookback"><input type="number" min="1" style={inputStyle} value={v3EmaLookback} onChange={(e) => setV3EmaLookback(e.target.value)} /></Field>
                  <Field label="Min Slope Pts"><input type="number" min="0" step="0.5" style={inputStyle} value={v3EmaMinSlope} onChange={(e) => setV3EmaMinSlope(e.target.value)} /></Field>
                </>
              )}
              {/* ── SCALP_V3_CONFIRM_20260826 ── D4: signal candle creates a
                  pending; entry next candle only if the hedge made no new low
                  and the signal didn't cross its frozen SL. */}
              <Field label="Entry Confirm">
                <select style={inputStyle} value={v3Confirm ? "1" : "0"} onChange={(e) => setV3Confirm(e.target.value === "1")}>
                  <option value="0">Off</option>
                  <option value="1">On (1 candle)</option>
                </select>
              </Field>
            </>
          )}
          {/* ── V3_RISK_LIMITS END ── */}
          {isV5 && (
            <>
              <Field label="Timeframe">
                <select style={inputStyle} value={v5Tf} onChange={(e) => setV5Tf(e.target.value)}>
                  <option value={1}>1m</option>
                  <option value={3}>3m</option>
                  <option value={5}>5m</option>
                  <option value={10}>10m</option>
                  <option value={15}>15m</option>
                  <option value={30}>30m</option>
                </select>
              </Field>
              {/* ── SCALP_V5_EOD_UI_20260825 ── blank = legacy (day's last
                  candle, stamps ~15:30). Set to the LIVE cron time for a
                  parity run — the day then stops at that boundary. */}
              <Field label="EOD square-off">
                <input type="text" placeholder="blank = 15:30" style={inputStyle}
                  value={v5EodTime}
                  onChange={(e) => setV5EodTime(e.target.value)}
                  onBlur={(e) => setV5EodTime(canonHm(e.target.value))} />
              </Field>
              <Field label="SL pts"><input type="number" style={inputStyle} value={slPoints} onChange={(e) => setSlPoints(e.target.value)} /></Field>
              <Field label="TP pts"><input type="number" style={inputStyle} value={tpPoints} onChange={(e) => setTpPoints(e.target.value)} /></Field>
              <Field label="Max Loss ₹"><input type="number" style={inputStyle} value={maxLoss} onChange={(e) => setMaxLoss(e.target.value)} /></Field>
              <Field label="Max Profit ₹"><input type="number" style={inputStyle} value={maxProfit} onChange={(e) => setMaxProfit(e.target.value)} /></Field>
              <Field label="Side">
                <select style={inputStyle} value={sideMode} onChange={(e) => setSideMode(e.target.value)}>
                  <option value="BOTH">BOTH</option>
                  <option value="CE">CE only</option>
                  <option value="PE">PE only</option>
                </select>
              </Field>
            </>
          )}
          {isHA && (
            <>
              {/* HA SL = signal's red-candle low (no SL field). TP = R:R, OR a
                  fixed-point target when override is enabled. Min SL gates out
                  entries whose SL distance (entry − red-low) is below this. */}
              <Field label="Risk:Reward"><input type="number" step="0.1" style={inputStyle} value={rr} onChange={(e) => setRr(e.target.value)} /></Field>
              <Field label="Min SL pts"><input type="number" style={inputStyle} value={minSl} onChange={(e) => setMinSl(e.target.value)} /></Field>
              <Field label="Fixed target">
                <select style={inputStyle} value={haTargetOverride ? "1" : "0"} onChange={(e) => setHaTargetOverride(e.target.value === "1")}>
                  <option value="0">Off (use R:R)</option>
                  <option value="1">On (fixed pts)</option>
                </select>
              </Field>
              <Field label="Target pts"><input type="number" style={inputStyle} value={haTargetPoints} disabled={!haTargetOverride} onChange={(e) => setHaTargetPoints(e.target.value)} /></Field>
              <Field label="Max trades/side"><input type="number" style={inputStyle} value={haMaxTradesPerSide} onChange={(e) => setHaMaxTradesPerSide(e.target.value)} /></Field>
              <Field label="TP hold candles"><input type="number" style={inputStyle} value={tpHoldExtra} onChange={(e) => setTpHoldExtra(e.target.value)} /></Field>
              <Field label="Max Loss ₹"><input type="number" style={inputStyle} value={maxLoss} onChange={(e) => setMaxLoss(e.target.value)} /></Field>
              <Field label="Max Profit ₹"><input type="number" style={inputStyle} value={maxProfit} onChange={(e) => setMaxProfit(e.target.value)} /></Field>
              <Field label="Side">
                <select style={inputStyle} value={sideMode} onChange={(e) => setSideMode(e.target.value)}>
                  <option value="BOTH">BOTH</option>
                  <option value="CE">CE only</option>
                  <option value="PE">PE only</option>
                </select>
              </Field>
              {/* ── HA_COND_FILTER BEGIN ── entry-condition multi-select chips.
                  Any/all combinations of COND1/COND2/COND3. The last enabled
                  chip cannot be turned off (empty = ambiguous; backend would
                  treat it as ALL, so we never send one). */}
              <Field label="Entry conditions">
                <div style={{ display: "flex", gap: 6 }}>
                  {HA_ALL_CONDS.map((c) => {
                    const on = haConds.includes(c);
                    const lastOn = on && haConds.length === 1;
                    return (
                      <button key={c} type="button" onClick={() => toggleHaCond(c)}
                        title={lastOn ? "At least one condition must stay enabled" : c}
                        style={{
                          padding: "7px 10px", borderRadius: 6, fontSize: 12, fontWeight: 700,
                          cursor: lastOn ? "not-allowed" : "pointer",
                          border: `1px solid ${on ? colors.primary : colors.border.light}`,
                          background: on ? colors.primaryBg : colors.bg.secondary,
                          color: on ? colors.primary : colors.text.muted,
                          opacity: lastOn ? 0.8 : 1,
                        }}>
                        {c.replace("COND", "C")}
                      </button>
                    );
                  })}
                </div>
              </Field>
              {/* ── HA_COND_FILTER END ── */}
              {/* ── HA_BT_FORM_TRIM_20260922 ── C1 retrace + condition-window fields removed. */}
              {/* ── HA_DAILY_CAP ── total across both sides; 0 = off. */}
              {strategyId === "HA_V1" && (
                <Field label="Max trades / day (0 = off)">
                  <input type="number" min="0" style={inputStyle} value={maxTradesDay} onChange={(e) => setMaxTradesDay(e.target.value)} />
                </Field>
              )}
            </>
          )}
          {isTMA && (
            /* ── TMA_V1 BEGIN ── v2 SPREAD: signals on NIFTY SPOT 5m
               (EMA5/13/89, cross-day warmed). C1 bullish → SELL PE + BUY
               deeper-OTM PE hedge; bearish → SELL CE + BUY deeper CE. Both
               legs enter/exit at the same minute; only the SELL leg has
               SL/TP and drives every exit.
               LAYOUT (2026-07-20): the 11 controls that used to wrap in one
               flat row are now grouped under labelled sub-sections (IC_V1
               convention: a short top row, then the leg grid). Conditional
               fields no longer reflow their neighbours — each section owns
               its own row. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>

              {/* ── Session ── */}
              <div style={tmaSecLabel}>Session</div>
              <div style={tmaSecRow}>
                <Field label="Session start"><input type="text" style={{ ...inputStyle, width: 84 }} value={tmaSessStart} onChange={(e) => setTmaSessStart(e.target.value)} /></Field>
                <Field label="Warmup sessions"><input type="number" step="1" min="1" max="10" style={inputStyle} value={tmaWarmupDays} onChange={(e) => setTmaWarmupDays(Number(e.target.value))} title="Prior sessions fed to the EMA warmup (default 3). TMA V2 uses 5 because EMA144 needs the depth. Sweep 3/4/5/6. LIVE PARITY: tma_live_warmup.WARMUP_DAYS must match whatever wins." /></Field>
                <Field label="Session end (no new entries)"><input type="text" style={{ ...inputStyle, width: 84 }} value={tmaSessEnd} onChange={(e) => setTmaSessEnd(e.target.value)} /></Field>
                <Field label={tmaTradeMode === "POSITIONAL" ? "EOD square-off (expiry day only)" : "EOD square-off"}><input type="text" style={{ ...inputStyle, width: 84 }} value={tmaExitTime} onChange={(e) => setTmaExitTime(e.target.value)} /></Field>
                <Field label="Max trades/day (0=∞)"><input type="number" style={{ ...inputStyle, width: 90 }} value={tmaMaxDay} onChange={(e) => setTmaMaxDay(Number(e.target.value))} /></Field>
              </div>

              {/* ── Holding ── */}
              <div style={tmaSecLabel}>Holding</div>
              <div style={tmaSecRow}>
                <Field label="Trade mode">
                  <select style={{ ...inputStyle, width: 150 }} value={tmaTradeMode} onChange={(e) => setTmaTradeMode(e.target.value)}>
                    <option value="INTRADAY">Intraday</option><option value="POSITIONAL">Positional</option>
                  </select>
                </Field>
                {tmaTradeMode === "POSITIONAL" ? (
                  <Field label="At EOD time, daily">
                    <select style={{ ...inputStyle, width: 210 }} value={tmaMtmCut ? "ON" : "OFF"} onChange={(e) => setTmaMtmCut(e.target.value === "ON")}>
                      <option value="OFF">Carry all overnight</option>
                      <option value="ON">Cut losers, carry winners</option>
                    </select>
                  </Field>
                ) : (
                  <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8 }}>
                    Squares off every day at the EOD time.
                  </div>
                )}
              </div>

              {/* ── Hedge sourcing ── (SPREAD_V2) */}
              <div style={tmaSecLabel}>Hedge sourcing</div>
              <div style={tmaSecRow}>
                <Field label="When no real strike ≤ cap">
                  <select style={{ ...inputStyle, width: 220 }} value={tmaWingMode} onChange={(e) => setTmaWingMode(e.target.value)}>
                    <option value="synthetic">Model it (SYN-, IV-anchored)</option>
                    <option value="real_fallback">Cheapest real (flagged)</option>
                    <option value="skip">Skip the signal</option>
                  </select>
                </Field>
                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 460, lineHeight: 1.45 }}>
                  {tmaWingMode === "synthetic"
                    ? "Black–Scholes wing, IV anchored to the cheapest real strike, SYN- tagged and DIAG-counted. Backtest only — live never models a hedge."
                    : tmaWingMode === "real_fallback"
                      ? "Takes the cheapest strike that actually traded, flagged in the results. Matches what live does."
                      : "Drops the signal entirely — no unhedged entry."}
                </div>
              </div>

              {/* ── Legs ── */}
              <div style={tmaSecLabel}>Legs</div>
              <div style={{ ...tmaSecRow, marginBottom: 6 }}>
                <Field label="SL unit">
                  <select style={{ ...inputStyle, width: 170 }} value={tmaSlUnit} onChange={(e) => setTmaSlUnit(e.target.value)}>
                    <option value="PCT">% of premium</option>
                    <option value="PTS">₹ offset from entry</option>
                    <option value="ABS">₹ absolute level</option>
                  </select>
                </Field>
                <Field label="TP unit">
                  <select style={{ ...inputStyle, width: 170 }} value={tmaTpUnit} onChange={(e) => setTmaTpUnit(e.target.value)}>
                    <option value="PCT">% of premium</option>
                    <option value="PTS">₹ offset from entry</option>
                    <option value="ABS">₹ absolute level</option>
                  </select>
                </Field>
              </div>
              <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr>{(() => { const u = (x) => x === "PTS" ? "₹ off" : x === "ABS" ? "₹ lvl" : "%";
                    return ["Leg", "Premium <", "Lots", `SL ${u(tmaSlUnit)} (0=off)`, `TP ${u(tmaTpUnit)} (0=off)`]; })().map((h, i) => (
                    <th key={i} style={{ padding: "4px 8px", textAlign: "left", fontSize: 10, color: colors.text.muted, textTransform: "uppercase", letterSpacing: 0.4 }}>{h}</th>))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td style={{ padding: "3px 8px", fontWeight: 700, color: colors.loss, whiteSpace: "nowrap" }}>SELL <span style={{ fontSize: 9, color: colors.text.muted, fontWeight: 400 }}>trend side, monitored</span></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 76 }} value={tmaSell.premium_max} onChange={(e) => setTmaLeg("sell", "premium_max", Number(e.target.value))} /></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={tmaSell.lots} onChange={(e) => setTmaLeg("sell", "lots", Number(e.target.value))} /></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 70 }} value={tmaSell.sl_pct} onChange={(e) => setTmaLeg("sell", "sl_pct", Number(e.target.value))} title="SL when the SOLD premium RISES this % above entry; 0 = none" /></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 70 }} value={tmaSell.tp_pct} onChange={(e) => setTmaLeg("sell", "tp_pct", Number(e.target.value))} title="TP when the SOLD premium FALLS this % below entry; 0 = none" /></td>
                  </tr>
                  <tr>
                    <td style={{ padding: "3px 8px", fontWeight: 700, color: colors.profit, whiteSpace: "nowrap" }}>BUY <span style={{ fontSize: 9, color: colors.text.muted, fontWeight: 400 }}>deep-OTM hedge, follows</span></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" step="0.5" style={{ ...inputStyle, width: 76 }} value={tmaBuy.premium_max} onChange={(e) => setTmaLeg("buy", "premium_max", Number(e.target.value))} title="e.g. 2-3 — the synthetic wing covers strikes the corpus lacks" /></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={tmaBuy.lots} onChange={(e) => setTmaLeg("buy", "lots", Number(e.target.value))} /></td>
                    <td style={{ padding: "3px 8px", color: colors.text.muted }}>—</td>
                    <td style={{ padding: "3px 8px", color: colors.text.muted }}>—</td>
                  </tr>
                </tbody>
              </table>

              {/* ── Capital ── (TMA_MARGIN_ESTIMATE) */}
              <div style={tmaSecLabel}>Capital</div>
              <div style={{ ...tmaSecRow, alignItems: "center" }}>
                <button onClick={fetchTmaMargin} disabled={tmaMarginBusy}
                  style={{ ...inputStyle, cursor: "pointer", width: "auto", padding: "7px 14px" }}>
                  {tmaMarginBusy ? "Fetching…" : "Margin (today)"}</button>
                {tmaMargin && (
                  <div style={{ fontSize: 12, color: tmaMargin.ok ? colors.text.secondary : colors.loss, maxWidth: 720, lineHeight: 1.5 }}>
                    {tmaMargin.ok
                      ? <>This spread today ({tmaMargin.legs.sell_symbol} @ ₹{tmaMargin.legs.sell_ltp} / {tmaMargin.legs.buy_symbol} @ ₹{tmaMargin.legs.buy_ltp}, exp {tmaMargin.expiry}): <b>₹{(tmaMargin.hedged_total / 100000).toFixed(2)}L blocked</b> · unhedged ₹{(tmaMargin.naked_total / 100000).toFixed(2)}L · spread benefit ₹{(tmaMargin.benefit / 100000).toFixed(2)}L{tmaMargin.note ? ` · ${tmaMargin.note}` : ""} — present-day proxy (SPAN is point-in-time), use for return-on-margin ranking, not as a historical average.</>
                      : <>Margin estimate: {tmaMargin.error}</>}
                  </div>
                )}
              </div>

              <div style={{ marginTop: 10, paddingTop: 8, borderTop: `1px solid ${colors.border.dark}`, fontSize: 11, color: colors.text.tertiary, lineHeight: 1.55 }}>
                C1 enters when BOTH EMA5 and EMA13 have closed across EMA89 (staggered crosses OK — both must land the SAME day); bullish sells the PE, bearish sells the CE; the hedge BUYS the same option type deeper OTM at the same minute (per-leg lots). Exits — SL/TP on the SOLD premium (short semantics), first EMA closing back across EMA89, EOD, and the positional loss cut — all fire on the SELL leg; the hedge exits at the same minute at its own price. Trade mode: Intraday squares off daily at the EOD time; Positional carries overnight and applies it only on the contract's own expiry day (era-aware: Thursday through Aug 2025, Tuesday after).
              </div>
            </div>
            /* ── TMA_V1 END ── */
          )}
          {isTMA2 && (
            /* ── TMA_V2 BEGIN ── four-EMA STACK (13/55/89/144 @5m, 5-day
               cross-day warmup). E1 bearish stack → PE trend; E2 bullish →
               CE. Mode BUY: single long leg on the trend side. Mode SELL:
               V1 SPREAD mechanics verbatim — SELL opposite-of-trend + BUY
               same-side deeper-OTM hedge, SL/TP on the SOLD leg only. ONE
               open position at a time (D2). Optional 13/89 crossover exit
               (D3/D4; EMA55/144 have no exit role). */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>

              {/* ── Mode & exits ── */}
              <div style={tmaSecLabel}>Mode &amp; exits</div>
              <div style={tmaSecRow}>
                <Field label="Execution mode">
                  <select style={{ ...inputStyle, width: 210 }} value={tma2Mode} onChange={(e) => setTma2Mode(e.target.value)}>
                    <option value="BUY">BUY trend side (single leg)</option>
                    <option value="SELL">SELL opposite + hedge (spread)</option>
                  </select>
                </Field>
                <Field label="Crossover exit">
                  <select style={{ ...inputStyle, width: 190 }} value={tma2Xover ? "ON" : "OFF"} onChange={(e) => setTma2Xover(e.target.value === "ON")}>
                    <option value="ON">ON — exit on re-cross</option>
                    <option value="OFF">OFF — SL/TP/EOD only</option>
                  </select>
                </Field>
                {tma2Xover && (
                  /* ── 2026-CHOP / EXIT_REF_CUSTOM ── exit reference: a
                     closer line (55, or any custom period) is reached by a
                     reversal BEFORE the premium SL — the 2026
                     XOVER-starvation fix. Fragment: preset select and the
                     custom-period input are siblings. */
                  <>
                  <Field label="Exit reference">
                    <select style={{ ...inputStyle, width: 210 }}
                      value={tma2RefCustom ? "custom" : String(tma2XoverRef)}
                      onChange={(e) => {
                        const v = e.target.value;
                        if (v === "custom") { setTma2RefCustom(true); }
                        else { setTma2RefCustom(false); setTma2XoverRef(Number(v)); }
                      }}>
                      <option value="89">EMA13 × EMA89 (original)</option>
                      <option value="55">EMA13 × EMA55 (closer, faster)</option>
                      <option value="custom">EMA13 × custom period…</option>
                    </select>
                  </Field>
                  {tma2RefCustom && (
                    /* ── EXIT_REF_CUSTOM ── any period 14-250; the runner
                       aborts loudly outside that range rather than trading
                       a degenerate exit line */
                    <Field label="Custom ref EMA (14-250)">
                      <input type="number" min="14" max="250" style={{ ...inputStyle, width: 92 }}
                        value={tma2XoverRef}
                        onChange={(e) => setTma2XoverRef(Number(e.target.value))}
                        title="Exit line period, e.g. 70. Lower = closer to EMA13 = faster exits (more XOVER saves, less room for winners); higher = the original slower behaviour. 55 and 89 are the studied presets." />
                    </Field>
                  )}
                  </>
                )}
                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 420, lineHeight: 1.45 }}>
                  {tma2Xover
                    ? `E1 exits when EMA13 ≥ EMA${tma2XoverRef}, E2 when EMA13 ≤ EMA${tma2XoverRef} (inclusive).${tma2RefCustom && (tma2XoverRef < 14 || tma2XoverRef > 250) ? " ⚠ out of range 14-250 — the run will abort." : ""}`
                    : "Positions run to SL / TP / EOD (and the positional bounds) only."}
                </div>
              </div>

              {/* ── Entry filters ── (2026-CHOP: exhaustion + drift gates) */}
              <div style={tmaSecLabel}>Entry filters</div>
              <div style={tmaSecRow}>
                {/* ── EXT_BAND ── floor + ceiling on the same fan width */}
                <Field label="Min 13-89 extension % (0=off)">
                  <input type="number" step="0.05" style={{ ...inputStyle, width: 100 }} value={tma2MinExt} onChange={(e) => setTma2MinExt(Number(e.target.value))}
                    title="Skip transitions where |EMA13−EMA89| is BELOW this % of spot — the EMAs are still bunched, so the stack ordering is noise rather than a demonstrated trend. Try 0.1-0.2 for NIFTY. Overlaps in intent with the EMA144 slope gate." />
                </Field>
                <Field label="Max 13-89 extension % (0=off)">
                  <input type="number" step="0.05" style={{ ...inputStyle, width: 100 }} value={tma2MaxExt} onChange={(e) => setTma2MaxExt(Number(e.target.value))}
                    title="Skip transitions where |EMA13−EMA89| already exceeds this % of spot — an exhaustion entry (the 24-minute SLs). Try 0.3-0.8 for NIFTY." />
                </Field>
                <Field label="EMA144 slope gate">
                  <select style={{ ...inputStyle, width: 200 }} value={tma2SlopeGate ? "ON" : "OFF"} onChange={(e) => setTma2SlopeGate(e.target.value === "ON")}>
                    <option value="OFF">OFF — any stack enters</option>
                    <option value="ON">ON — 144 must move with it</option>
                  </select>
                </Field>
                {/* ── SL_STREAK_COOLDOWN ── chop circuit-breaker */}
                <Field label="SL-streak brake (0=off)">
                  <input type="number" style={{ ...inputStyle, width: 80 }} value={tma2StreakK} onChange={(e) => setTma2StreakK(Number(e.target.value))}
                    title="After this many CONSECUTIVE SL exits, pause new entries. Only SL exits count; any other exit resets the streak. Exits and carries are never blocked." />
                </Field>
                {Number(tma2StreakK) > 0 && (
                  <Field label="Pause (calendar days)">
                    <input type="number" style={{ ...inputStyle, width: 80 }} value={tma2CdDays} onChange={(e) => setTma2CdDays(Number(e.target.value))}
                      title="Entry embargo length from the triggering SL exit. Time-bounded by design — month-scoped brakes lock in the trough and were rejected." />
                  </Field>
                )}
                {/* ── TMA2_TREND_RULES_20261211 ── W / XH / E in one switch (TD-188) */}
                <Field label="Trend rules (Dec 2026 study)">
                  <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
                    <select style={{ ...inputStyle, width: 70 }} value={tma2Rules.enabled ? "ON" : "OFF"} onChange={(e) => setTma2Rules({ ...tma2Rules, enabled: e.target.value === "ON" })}
                      title="SELL mode only. W — skip a bullish signal (sell PE) while NIFTY is more than Weak % below its 09:15 open. XH — ignore the crossover exit while the sold leg is at least Hold % in profit; the next crossover bar is checked again. E — on the contract's expiry day sell this many strikes further out than the cap pick. 0 = that rule off. Diag: weak_open_skips, xover_holds, expiry_step_picks.">
                      <option value="OFF">OFF</option><option value="ON">ON</option>
                    </select>
                    <input type="number" step="0.05" style={{ ...inputStyle, width: 62 }} value={tma2Rules.weak_open_pct} disabled={!tma2Rules.enabled} onChange={(e) => setTma2Rules({ ...tma2Rules, weak_open_pct: Number(e.target.value) })} title="W — weak open % below the 09:15 open (Suggested 0.15)" />
                    <input type="number" step="1" style={{ ...inputStyle, width: 56 }} value={tma2Rules.xover_hold_pct} disabled={!tma2Rules.enabled} onChange={(e) => setTma2Rules({ ...tma2Rules, xover_hold_pct: Number(e.target.value) })} title="XH — hold % profit on the sold leg (Suggested 20)" />
                    <input type="number" step="1" min="0" max="3" style={{ ...inputStyle, width: 48 }} value={tma2Rules.expiry_strike_step} disabled={!tma2Rules.enabled} onChange={(e) => setTma2Rules({ ...tma2Rules, expiry_strike_step: Number(e.target.value) })} title="E — strikes further out on expiry day (Suggested 1)" />
                    <button type="button" onClick={() => setTma2Rules({ ...TMA2_TREND_RULES_SUGGESTED })} title="On · W 0.15 % · XH 20 % · E 1 strike. The study's full setup also uses TP ₹5 (unit ₹), session end 15:10 and hedge ≤ ₹3: 2020-01…2026-08, 10 lots, positional, cut losers → Net ₹74.6L / max DD ₹2.90L vs ₹59.4L / ₹3.00L." style={{ ...inputStyle, width: "auto", cursor: "pointer", padding: "0 8px" }}>Suggested</button>
                  </div>
                </Field>
                {/* ── TMA2_WEEKEND_KICKER_20261214 ── Friday buy of the other side, sold next session (TD-216) */}
                <Field label="Weekend kicker (Fri → next session)">
                  <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
                    <select style={{ ...inputStyle, width: 70 }} value={tma2Kick.enabled ? "ON" : "OFF"} onChange={(e) => setTma2Kick({ ...tma2Kick, enabled: e.target.value === "ON" })}
                      title="SELL mode + POSITIONAL only. On a Friday, a spread entered that day, still open at 15:15 and not at a loss, gets the other side's option (CE when a PE is sold) priced at or under Prem ≤ ₹ bought at the 15:16 candle — same expiry, same quantity — and sold at the 09:20 candle of the next session. No stop. Its rows carry condition WK, exit reason KICK_TIME. 2020-01…2026-08, 10 lots, cut losers: Net ₹90.5L / max DD ₹2.74L vs ₹72.8L / ₹2.90L. Diag: kick_bought, kick_skipped_loss, kick_no_strike, kick_nofill.">
                      <option value="OFF">OFF</option><option value="ON">ON</option>
                    </select>
                    <input type="number" step="5" min="1" style={{ ...inputStyle, width: 62 }} value={tma2Kick.premium_max} disabled={!tma2Kick.enabled} onChange={(e) => setTma2Kick({ ...tma2Kick, premium_max: Number(e.target.value) })} title="Prem ≤ ₹ — the kicker is the highest-priced option of the other side at or under this (study: 120)" />
                    {tma2Kick.enabled && (tma2Mode !== "SELL" || tma2TradeMode !== "POSITIONAL") && <span style={{ fontSize: 11, color: colors.text.tertiary }}>SELL + Positional only</span>}
                  </div>
                </Field>
                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 440, lineHeight: 1.45 }}>
                  All OFF by default (original V2). The extension pair is a BAND on the same 13-89 fan width — the floor rejects stacks whose EMAs are still bunched (trend not yet demonstrated), the ceiling rejects late/stretched ones; slope gate (30-min EMA144 slope) rejects stacks assembled by sideways drift; the SL-streak brake pauses entries after K consecutive stop-outs (whipsaw evidence) for N days — exits and overnight carries always run. Blocked/skipped entries are DIAG-counted.
                </div>
              </div>

              {/* ── Session ── */}
              <div style={tmaSecLabel}>Session</div>
              <div style={tmaSecRow}>
                <Field label="Session start"><input type="text" style={{ ...inputStyle, width: 84 }} value={tma2SessStart} onChange={(e) => setTma2SessStart(e.target.value)} /></Field>
                <Field label="Session end (no new entries)"><input type="text" style={{ ...inputStyle, width: 84 }} value={tma2SessEnd} onChange={(e) => setTma2SessEnd(e.target.value)} /></Field>
                <Field label={tma2TradeMode === "POSITIONAL" ? "EOD square-off (expiry day only)" : "EOD square-off"}><input type="text" style={{ ...inputStyle, width: 84 }} value={tma2ExitTime} onChange={(e) => setTma2ExitTime(e.target.value)} /></Field>
                <Field label="Max trades/day (0=∞)"><input type="number" style={{ ...inputStyle, width: 90 }} value={tma2MaxDay} onChange={(e) => setTma2MaxDay(Number(e.target.value))} /></Field>
              </div>

              {/* ── Holding ── */}
              <div style={tmaSecLabel}>Holding</div>
              <div style={tmaSecRow}>
                <Field label="Trade mode">
                  <select style={{ ...inputStyle, width: 150 }} value={tma2TradeMode} onChange={(e) => setTma2TradeMode(e.target.value)}>
                    <option value="INTRADAY">Intraday</option><option value="POSITIONAL">Positional</option>
                  </select>
                </Field>
                {tma2TradeMode === "POSITIONAL" ? (
                  <Field label="At EOD time, daily">
                    <select style={{ ...inputStyle, width: 210 }} value={tma2MtmCut ? "ON" : "OFF"} onChange={(e) => setTma2MtmCut(e.target.value === "ON")}>
                      <option value="OFF">Carry all overnight</option>
                      <option value="ON">Cut losers, carry winners</option>
                    </select>
                  </Field>
                ) : (
                  <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8 }}>
                    Squares off every day at the EOD time.
                  </div>
                )}
              </div>

              {/* ── Hedge sourcing ── SELL mode only (BUY has no hedge) */}
              {tma2Mode === "SELL" && (
                <>
                  <div style={tmaSecLabel}>Hedge sourcing</div>
                  <div style={tmaSecRow}>
                    <Field label="When no real strike ≤ cap">
                      <select style={{ ...inputStyle, width: 220 }} value={tma2WingMode} onChange={(e) => setTma2WingMode(e.target.value)}>
                        <option value="synthetic">Model it (SYN-, IV-anchored)</option>
                        <option value="real_fallback">Cheapest real (flagged)</option>
                        <option value="skip">Skip the signal</option>
                      </select>
                    </Field>
                    <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 460, lineHeight: 1.45 }}>
                      {tma2WingMode === "synthetic"
                        ? "Black–Scholes wing, IV anchored to the cheapest real strike, SYN- tagged and DIAG-counted. Backtest only — live never models a hedge."
                        : tma2WingMode === "real_fallback"
                          ? "Takes the cheapest strike that actually traded, flagged in the results. Matches what live does."
                          : "Drops the signal entirely — no unhedged entry."}
                    </div>
                  </div>
                </>
              )}

              {/* ── Legs ── */}
              <div style={tmaSecLabel}>Legs</div>
              <div style={{ ...tmaSecRow, marginBottom: 6 }}>
                <Field label="SL unit">
                  <select style={{ ...inputStyle, width: 170 }} value={tma2SlUnit} onChange={(e) => setTma2SlUnit(e.target.value)}>
                    <option value="PCT">% of premium</option>
                    <option value="PTS">₹ offset from entry</option>
                    <option value="ABS">₹ absolute level</option>
                  </select>
                </Field>
                <Field label="TP unit">
                  <select style={{ ...inputStyle, width: 170 }} value={tma2TpUnit} onChange={(e) => setTma2TpUnit(e.target.value)}>
                    <option value="PCT">% of premium</option>
                    <option value="PTS">₹ offset from entry</option>
                    <option value="ABS">₹ absolute level</option>
                  </select>
                </Field>
                {/* ── TMA2_DTE_LOTS_20260922 ── same knob as ORB / BRK */}
                <Field label="DTE × lots (0 = skip)"><input type="text" style={{ ...inputStyle, width: 170 }} value={tma2DteMult} onChange={(e) => setTma2DteMult(e.target.value)} placeholder="e.g. 0:0, 4:2" title="Per-DTE lot multiplier — DTE = trading SESSIONS from the ENTRY day to expiry (the Sessions-to-Expiry breakdown). Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = no new entries that day · lots = max(1, round(lots × mult)); the hedge scales by the same multiplier. Carried positions are still advanced and exited on skipped days. Blank = off." /></Field>
                {/* ── MAX_LOSS_PER_TRADE ── */}
                <Field label="Max loss/trade ₹ (0=off)">
                  <input type="number" step="1000" style={{ ...inputStyle, width: 110 }} value={tma2MaxLoss} onChange={(e) => setTma2MaxLoss(Number(e.target.value))}
                    title="Rupee cap on the monitored leg's loss — applied as a TIGHTER stop level when it beats the %-SL. Bounds intraday paths only: overnight gap fills exceed any level, exactly as they exceed the %-SL. Gap containment is the hedge budget's job." />
                </Field>
                {/* ── TMA2_ENTRY_FILL_20261109 ── */}
                <Field label="Entry fill">
                  <select style={{ ...inputStyle, width: 170 }} value={tma2EntryFill} onChange={(e) => setTma2EntryFill(e.target.value)}
                    title="When the entry fills after a signal. Next candle close (the sealed convention): one minute after the decision — live waits that minute to match. Next candle open: right at the decision; the whole fill candle is monitored for the SL.">
                    <option value="NEXT_CLOSE">Next candle close (sealed)</option>
                    <option value="NEXT_OPEN">Next candle open</option>
                  </select>
                </Field>
                {/* ── TMA2_ENTRY_SLIP_20261109 ── */}
                <Field label="Entry slippage pts / % (0=off)">
                  <span style={{ display: "inline-flex", gap: 6 }}>
                    <input type="number" step="1" min="0" style={{ ...inputStyle, width: 64 }} value={tma2SlipPts} onChange={(e) => setTma2SlipPts(Math.max(0, Number(e.target.value)))}
                      title="Adverse entry fill on the MAIN leg, in premium points: a SELL fills this much LOWER, a BUY higher. The SL / ₹ cap are anchored on the slipped fill, as live anchors on its real fill. Hedge legs are not slipped." />
                    <input type="number" step="0.5" min="0" style={{ ...inputStyle, width: 64 }} value={tma2SlipPct} onChange={(e) => setTma2SlipPct(Math.max(0, Number(e.target.value)))}
                      title="…plus this % of the modelled fill (both add). 0 / 0 = the original fill (close of the signal-minute candle)." />
                  </span>
                </Field>
              </div>
              <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr>{(() => { const u = (x) => x === "PTS" ? "₹ off" : x === "ABS" ? "₹ lvl" : "%";
                    return ["Leg", "Premium <", "Lots", `SL ${u(tma2SlUnit)} (0=off)`, `TP ${u(tma2TpUnit)} (0=off)`]; })().map((h, i) => (
                    <th key={i} style={{ padding: "4px 8px", textAlign: "left", fontSize: 10, color: colors.text.muted, textTransform: "uppercase", letterSpacing: 0.4 }}>{h}</th>))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td style={{ padding: "3px 8px", fontWeight: 700, color: tma2Mode === "SELL" ? colors.loss : colors.profit, whiteSpace: "nowrap" }}>{tma2Mode === "SELL" ? "SELL" : "BUY"} <span style={{ fontSize: 9, color: colors.text.muted, fontWeight: 400 }}>{tma2Mode === "SELL" ? "opposite of trend, monitored" : "trend side, monitored"}</span></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 76 }} value={tma2Main.premium_max} onChange={(e) => setTma2Leg("main", "premium_max", Number(e.target.value))} /></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={tma2Main.lots} onChange={(e) => setTma2Leg("main", "lots", Number(e.target.value))} /></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 70 }} value={tma2Main.sl_pct} onChange={(e) => setTma2Leg("main", "sl_pct", Number(e.target.value))} title={tma2Mode === "SELL" ? "SL when the SOLD premium RISES this far above entry; 0 = none" : "SL when the BOUGHT premium FALLS this far below entry; 0 = none"} /></td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 70 }} value={tma2Main.tp_pct} onChange={(e) => setTma2Leg("main", "tp_pct", Number(e.target.value))} title={tma2Mode === "SELL" ? "TP when the SOLD premium FALLS this far below entry; 0 = none" : "TP when the BOUGHT premium RISES this far above entry; 0 = none"} /></td>
                  </tr>
                  {tma2Mode === "SELL" && (
                    <tr>
                      <td style={{ padding: "3px 8px", fontWeight: 700, color: colors.profit, whiteSpace: "nowrap" }}>BUY <span style={{ fontSize: 9, color: colors.text.muted, fontWeight: 400 }}>deep-OTM hedge, follows</span></td>
                      <td style={{ padding: "3px 8px" }}><input type="number" step="0.5" style={{ ...inputStyle, width: 76 }} value={tma2Hedge.premium_max} onChange={(e) => setTma2Leg("hedge", "premium_max", Number(e.target.value))} title="e.g. 2-3 — the synthetic wing covers strikes the corpus lacks" /></td>
                      <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={tma2Hedge.lots} onChange={(e) => setTma2Leg("hedge", "lots", Number(e.target.value))} /></td>
                      <td style={{ padding: "3px 8px", color: colors.text.muted }}>—</td>
                      <td style={{ padding: "3px 8px", color: colors.text.muted }}>—</td>
                    </tr>
                  )}
                </tbody>
              </table>

              {/* ── Capital ── SELL mode only (longs are premium-outlay) */}
              {tma2Mode === "SELL" && (
                <>
                  <div style={tmaSecLabel}>Capital</div>
                  <div style={{ ...tmaSecRow, alignItems: "center" }}>
                    <button onClick={fetchTma2Margin} disabled={tma2MarginBusy}
                      style={{ ...inputStyle, cursor: "pointer", width: "auto", padding: "7px 14px" }}>
                      {tma2MarginBusy ? "Fetching…" : "Margin (today)"}</button>
                    {tma2Margin && (
                      <div style={{ fontSize: 12, color: tma2Margin.ok ? colors.text.secondary : colors.loss, maxWidth: 720, lineHeight: 1.5 }}>
                        {tma2Margin.ok
                          ? <>This spread today ({tma2Margin.legs.sell_symbol} @ ₹{tma2Margin.legs.sell_ltp} / {tma2Margin.legs.buy_symbol} @ ₹{tma2Margin.legs.buy_ltp}, exp {tma2Margin.expiry}): <b>₹{(tma2Margin.hedged_total / 100000).toFixed(2)}L blocked</b> · unhedged ₹{(tma2Margin.naked_total / 100000).toFixed(2)}L · spread benefit ₹{(tma2Margin.benefit / 100000).toFixed(2)}L{tma2Margin.note ? ` · ${tma2Margin.note}` : ""} — present-day proxy (SPAN is point-in-time), use for return-on-margin ranking, not as a historical average.</>
                          : <>Margin estimate: {tma2Margin.error}</>}
                      </div>
                    )}
                  </div>
                </>
              )}

              <div style={{ marginTop: 10, paddingTop: 8, borderTop: `1px solid ${colors.border.dark}`, fontSize: 11, color: colors.text.tertiary, lineHeight: 1.55 }}>
                Entries fire on a False→True TRANSITION of the full stack on a completed 5m bar — E1 when EMA13 &lt; EMA55 &lt; EMA89 &lt; EMA144 (bearish), E2 mirrored (bullish); a stack already standing at the open emits nothing, and a fresh transition the same day re-enters. ONE position at a time, either direction. BUY mode buys the trend-side option; SELL mode sells the opposite side and buys the same option type deeper OTM at the same minute (per-leg lots) — SL/TP, the 13/×ref crossover (89 original / 55 faster), EOD, and the positional loss cut all fire on the monitored leg; the hedge exits at the same minute at its own price. EMA144 needs depth: the first 1-2 days of a range warm up (blocked-warmup DIAG counts them). Trade mode: Intraday squares off daily at the EOD time; Positional carries overnight and applies it only on the contract's own expiry day (era-aware: Thursday through Aug 2025, Tuesday after).
              </div>
            </div>
            /* ── TMA_V2 END ── */
          )}
          {isVAP && (
            /* ── VAP_V1 BEGIN ── anchored VWAP on the OPTION premium. The
               CE and PE contracts whose VWAP is watched are chosen ONCE
               per day and held: VWAP is anchored to 09:15 of a specific
               contract, so re-picking mid-day would restart the anchor and
               reset the arm/disarm machine against a series it never saw.
               BUY trades that same contract; SELL trades the OPPOSITE side
               (a different, separately-capped contract) plus a same-side
               deeper-OTM hedge. Intraday only. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>

              <div style={tmaSecLabel}>Mode &amp; signal contracts</div>
              <div style={tmaSecRow}>
                <Field label="Execution mode">
                  <select style={{ ...inputStyle, width: 250 }} value={vapMode} onChange={(e) => setVapMode(e.target.value)}>
                    <option value="BUY">BUY the signal side (single leg)</option>
                    <option value="SELL">SELL the opposite side + hedge</option>
                  </select>
                </Field>
                <Field label="Signal premium &lt; (CE and PE)">
                  <input type="number" style={{ ...inputStyle, width: 90 }} value={vapSigPrem} onChange={(e) => setVapSigPrem(Number(e.target.value))}
                    title="Picks the CE and the PE whose VWAP is watched — the HIGHEST premium at or under this cap. In BUY mode this contract is also the one traded." />
                </Field>
                <Field label="Signal premium ≥ (floor)">
                  <input type="number" style={{ ...inputStyle, width: 90 }} value={vapMinPrem} onChange={(e) => setVapMinPrem(Number(e.target.value))}
                    title="Hard floor applied before the cap. Sub-₹60 weeklies have a near-random VWAP (tick granularity swamps the mean) and would dominate the signal count without carrying information." />
                </Field>
                <Field label="Selection time">
                  <input type="text" style={{ ...inputStyle, width: 84 }} value={vapSelTime} onChange={(e) => setVapSelTime(e.target.value)}
                    title="When the two signal contracts are chosen. Held for the rest of the day — VWAP anchors to 09:15 of a SPECIFIC contract." />
                </Field>
                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 430, lineHeight: 1.45 }}>
                  Days with no strike in the band on a side are counted in DIAG (days_no_signal_ce / _pe), never silently dropped — a band outside Dhan&apos;s ATM±10 cap is a DATA limit, not a flat strategy.
                </div>
              </div>

              <div style={tmaSecLabel}>Entry rules</div>
              <div style={tmaSecRow}>
                <Field label="Both sides">
                  <select style={{ ...inputStyle, width: 230 }} value={vapBothSides ? "ON" : "OFF"} onChange={(e) => setVapBothSides(e.target.value === "ON")}>
                    <option value="ON">CE and PE independently</option>
                    <option value="OFF">One slot — conflict takes neither</option>
                  </select>
                </Field>
                <Field label="First entry needs arming">
                  <select style={{ ...inputStyle, width: 220 }} value={vapArmFirst ? "ON" : "OFF"} onChange={(e) => setVapArmFirst(e.target.value === "ON")}>
                    <option value="OFF">OFF — first break enters</option>
                    <option value="ON">ON — needs a below-close first</option>
                  </select>
                </Field>
                <Field label="VWAP buffer % (0=off)">
                  <input type="number" step="0.1" style={{ ...inputStyle, width: 90 }} value={vapBuffer} onChange={(e) => setVapBuffer(Number(e.target.value))}
                    title="Close must clear VWAP by this margin to count as a break. A DEVIATION buffer, not a theta model — it damps marginal breaks but does not neutralise the all-day decay drift." />
                </Field>
                <Field label="Max entries/day per leg (0=∞)">
                  <input type="number" style={{ ...inputStyle, width: 90 }} value={vapMaxDay} onChange={(e) => setVapMaxDay(Number(e.target.value))} />
                </Field>
                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 430, lineHeight: 1.45 }}>
                  Entry = a completed 5m bar closing above the contract&apos;s own VWAP. After any exit the leg is DISARMED until a bar closes back below VWAP. With one slot, a bar where both legs would enter takes NEITHER and both stay armed.
                </div>
              </div>

              {/* ── ENTRY_FILTERS_20260820 ── */}
              <div style={tmaSecLabel}>Entry filters (option series)</div>
              <div style={tmaSecRow}>
                <Field label="EMA period (0=off)">
                  <input type="number" min="0" max="400" style={{ ...inputStyle, width: 90 }} value={vapEmaPeriod} onChange={(e) => setVapEmaPeriod(Number(e.target.value))}
                    title="EMA of the SIGNAL option's own premium. Entry then needs the close ABOVE VWAP *and* ABOVE this EMA. Blocks entries only — a close below VWAP still re-arms the leg." />
                </Field>
                {Number(vapEmaPeriod) > 0 && (
                  <Field label="EMA basis">
                    <select style={{ ...inputStyle, width: 210 }} value={String(vapEmaBasis)} onChange={(e) => setVapEmaBasis(Number(e.target.value))}>
                      <option value="1">1m closes (warm sooner)</option>
                      <option value="5">5m closes (same bars as VWAP)</option>
                    </select>
                  </Field>
                )}
                <Field label="Volume multiple (0=off)">
                  <input type="number" step="0.25" style={{ ...inputStyle, width: 90 }} value={vapVolMult} onChange={(e) => setVapVolMult(Number(e.target.value))}
                    title="The breaking 5m bar's volume must be at least this multiple of the mean of the prior bars. A rolling window, not the session mean — the 09:15 open spike would otherwise drag the average up all morning and make every later break look thin." />
                </Field>
                {Number(vapVolMult) > 0 && (
                  <Field label="Volume lookback (bars)">
                    <input type="number" min="1" max="120" style={{ ...inputStyle, width: 90 }} value={vapVolLookback} onChange={(e) => setVapVolLookback(Number(e.target.value))}
                      title="How many prior completed 5m bars form the average. 12 = one hour. Fewer than 3 bars with real volume is treated as undecidable and blocks the entry (DIAG blocked_vol_warmup)." />
                  </Field>
                )}
                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 440, lineHeight: 1.45 }}>
                  {Number(vapEmaPeriod) > 0 && Number(vapEmaBasis) === 5
                    ? `⚠ EMA${vapEmaPeriod} on 5m bars is not warm until ${String(Math.floor((9 * 60 + 15 + vapEmaPeriod * 5) / 60)).padStart(2, "0")}:${String((9 * 60 + 15 + vapEmaPeriod * 5) % 60).padStart(2, "0")} — check that leaves room before your ${vapSessEnd} cutoff, or use the 1m basis. The run aborts if it leaves none.`
                    : "Both filters sit on the SIGNAL contract and gate ENTRY only — neither can stop a close below VWAP from re-arming the leg. Watch blocked_ema / blocked_vol in DIAG: a filter blocking nothing is costing nothing and buying nothing."}
                </div>
              </div>

              <div style={tmaSecLabel}>Stops &amp; targets</div>
              <div style={tmaSecRow}>
                <Field label="SL basis">
                  <select style={{ ...inputStyle, width: 200 }} value={vapSlMode} onChange={(e) => setVapSlMode(e.target.value)}>
                    <option value="PCT">% of entry premium</option>
                    <option value="ATR">ATR of the traded leg</option>
                  </select>
                </Field>
                {vapSlMode === "PCT" ? (
                  <Field label="SL % of premium">
                    <input type="number" style={{ ...inputStyle, width: 84 }} value={vapSlPct} onChange={(e) => setVapSlPct(Number(e.target.value))} />
                  </Field>
                ) : (
                  <>
                    <Field label="ATR period (5m bars)">
                      <input type="number" min="2" max="60" style={{ ...inputStyle, width: 84 }} value={vapAtrPeriod} onChange={(e) => setVapAtrPeriod(Number(e.target.value))}
                        title="Wilder ATR on the TRADED leg (the stop lives on the traded premium). Period 6 is warm on the 7th 5m bar — about 09:50. Entries before that are DIAG-counted as blocked_atr_warmup, never re-sized with a %-stop." />
                    </Field>
                    <Field label="ATR multiplier">
                      <input type="number" step="0.1" style={{ ...inputStyle, width: 84 }} value={vapAtrMult} onChange={(e) => setVapAtrMult(Number(e.target.value))} />
                    </Field>
                  </>
                )}
                <Field label="Max SL % (cap, 0=off)">
                  <input type="number" style={{ ...inputStyle, width: 90 }} value={vapMaxSl} onChange={(e) => setVapMaxSl(Number(e.target.value))}
                    title="Hard ceiling on the stop DISTANCE as a % of entry premium. An ATR spike on an illiquid strike can otherwise mint a stop wider than the premium itself." />
                </Field>
                {/* ── SL_GRACE_20260820 ── */}
                <Field label="SL grace (min, 0=off)">
                  <input type="number" min="0" max="360" style={{ ...inputStyle, width: 90 }} value={vapGrace} onChange={(e) => setVapGrace(Number(e.target.value))}
                    title="Suspend the SL for this many minutes after entry. The TP stays ARMED and the EOD square-off always applies — only the stop is held back. If the premium is already through the SL when the window expires, the exit fills at that candle's OPEN (a market fill), not at the untouched SL level." />
                </Field>
                {Number(vapGrace) > 0 && (
                  <Field label="Disaster SL % during grace (0=off)">
                    <input type="number" style={{ ...inputStyle, width: 110 }} value={vapGraceDis} onChange={(e) => setVapGraceDis(Number(e.target.value))}
                      title="A WIDER stop that stays live through the grace window. Must exceed the normal SL% or the run aborts — a tighter disaster stop would fire first and silently cancel the grace. Leave 0 to run the window with no stop at all." />
                  </Field>
                )}
                <Field label="TP basis">
                  <select style={{ ...inputStyle, width: 200 }} value={vapTpMode} onChange={(e) => setVapTpMode(e.target.value)}>
                    <option value="RR">Risk multiple of the SL</option>
                    <option value="PCT">% of entry premium</option>
                  </select>
                </Field>
                {vapTpMode === "RR" ? (
                  <Field label="Reward : risk">
                    <input type="number" step="0.1" style={{ ...inputStyle, width: 84 }} value={vapRr} onChange={(e) => setVapRr(Number(e.target.value))} />
                  </Field>
                ) : (
                  <Field label="TP % of premium">
                    <input type="number" style={{ ...inputStyle, width: 84 }} value={vapTpPct} onChange={(e) => setVapTpPct(Number(e.target.value))} />
                  </Field>
                )}
              </div>

              <div style={tmaSecLabel}>Session</div>
              <div style={tmaSecRow}>
                <Field label="Entries open"><input type="text" style={{ ...inputStyle, width: 84 }} value={vapSessStart} onChange={(e) => setVapSessStart(e.target.value)} /></Field>
                <Field label="Entry cutoff (no new)"><input type="text" style={{ ...inputStyle, width: 84 }} value={vapSessEnd} onChange={(e) => setVapSessEnd(e.target.value)} /></Field>
                <Field label="EOD square-off"><input type="text" style={{ ...inputStyle, width: 84 }} value={vapExitTime} onChange={(e) => setVapExitTime(e.target.value)} /></Field>
                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 420, lineHeight: 1.45 }}>
                  Intraday only — nothing carries overnight. Bars before the entry window still feed VWAP and still arm the state machine; they just cannot enter.
                </div>
              </div>

              {vapMode === "SELL" && (
                <>
                  <div style={tmaSecLabel}>Hedge sourcing</div>
                  <div style={tmaSecRow}>
                    <Field label="When no real strike ≤ cap">
                      <select style={{ ...inputStyle, width: 220 }} value={vapWingMode} onChange={(e) => setVapWingMode(e.target.value)}>
                        <option value="synthetic">Model it (SYN-, IV-anchored)</option>
                        <option value="real_fallback">Cheapest real (flagged)</option>
                        <option value="skip">Skip the signal</option>
                      </select>
                    </Field>
                    <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 460, lineHeight: 1.45 }}>
                      Same wing machinery as TMA/IC. Backtest only — live never models a hedge.
                    </div>
                  </div>
                </>
              )}

              <div style={tmaSecLabel}>Legs</div>
              <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr>{["Leg", "Premium <", "Lots"].map((h, i) => (
                    <th key={i} style={{ padding: "4px 8px", textAlign: "left", fontSize: 10, color: colors.text.muted, textTransform: "uppercase", letterSpacing: 0.4 }}>{h}</th>))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td style={{ padding: "3px 8px", fontWeight: 700, color: vapMode === "SELL" ? colors.loss : colors.profit, whiteSpace: "nowrap" }}>{vapMode === "SELL" ? "SELL" : "BUY"} <span style={{ fontSize: 9, color: colors.text.muted, fontWeight: 400 }}>{vapMode === "SELL" ? "opposite side, monitored" : "the signal contract itself"}</span></td>
                    <td style={{ padding: "3px 8px" }}>
                      {vapMode === "SELL"
                        ? <input type="number" style={{ ...inputStyle, width: 76 }} value={vapMain.premium_max} onChange={(e) => setVapLeg("main", "premium_max", Number(e.target.value))} title="Cap for the SHORT leg — a different contract from the signal leg, so it has its own band." />
                        : <span style={{ color: colors.text.muted }} title="In BUY mode the signal contract IS the traded contract, so it is governed by the signal premium cap above. Two caps on one contract would be a footgun.">signal cap</span>}
                    </td>
                    <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={vapMain.lots} onChange={(e) => setVapLeg("main", "lots", Number(e.target.value))} /></td>
                  </tr>
                  {vapMode === "SELL" && (
                    <tr>
                      <td style={{ padding: "3px 8px", fontWeight: 700, color: colors.profit, whiteSpace: "nowrap" }}>BUY <span style={{ fontSize: 9, color: colors.text.muted, fontWeight: 400 }}>deep-OTM hedge, follows</span></td>
                      <td style={{ padding: "3px 8px" }}><input type="number" step="0.5" style={{ ...inputStyle, width: 76 }} value={vapHedge.premium_max} onChange={(e) => setVapLeg("hedge", "premium_max", Number(e.target.value))} title="e.g. 2-3 — the synthetic wing covers strikes the corpus lacks" /></td>
                      <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={vapHedge.lots} onChange={(e) => setVapLeg("hedge", "lots", Number(e.target.value))} /></td>
                    </tr>
                  )}
                </tbody>
              </table>

              <div style={{ marginTop: 10, paddingTop: 8, borderTop: `1px solid ${colors.border.dark}`, fontSize: 11, color: colors.text.tertiary, lineHeight: 1.55 }}>
                SL grace: the 6-year run stopped out 74% of trades with a median time-to-stop of 21 minutes and the fastest quartile inside 8 — a grace window tests how much of that is noise rather than the signal failing. Watch the DIAG counters, not just net: grace_breached is how many trades would have been stopped inside the window, and the then_sl / then_tp / then_eod split is whether holding through actually paid. A window with grace_breached near zero is costing nothing and buying nothing.
              </div>
              <div style={{ marginTop: 8, fontSize: 11, color: colors.text.tertiary, lineHeight: 1.55 }}>
                VWAP accumulates on 1m bars (typical price × volume) and is read at each completed 5m close. Zero-volume minutes contribute nothing; while cumulative volume is still zero the VWAP is UNDEFINED and no decision is taken — that shows up as blocked_warmup, not as a signal. In SELL mode the state machine watches the SIGNAL contract (CE) while SL/TP and the ATR that sizes them live on the TRADED premium (PE) — the asymmetry is deliberate. Expiry-day rows are bucketed separately in the run summary: option VWAP on expiry day is a different regime and blending it hides where the edge came from.
              </div>
            </div>
            /* ── VAP_V1 END ── */
          )}
          {isIC && (
            /* ── IC_V1 BEGIN ── leg grid. Shared fields above (premium band,
               session, lots, side) are IGNORED by IC_V1 — everything the
               condor uses is defined here, per leg. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md }}>
                <Field label="Entry time (fills at prev-candle close)"><input type="text" style={inputStyle} value={icEntryTime} onChange={(e) => setIcEntryTime(e.target.value)} /></Field>
                {!isICV2 && (
                  <Field label="Exit (EOD) time"><input type="text" style={inputStyle} value={icExitTime} onChange={(e) => setIcExitTime(e.target.value)} /></Field>
                )}
                <Field label="Wings when no strike ≤ cap">
                  <select style={inputStyle} value={icWingMode} onChange={(e) => setIcWingMode(e.target.value)}
                    title="real_fallback: cheapest real strike (₹30-40 — overstates wing cost) · synthetic: Black-Scholes modeled wing anchored to the cheapest real strike's IV, SYN- tagged · skip: no wing that day (strangle)">
                    <option value="real_fallback">Cheapest real (default)</option>
                    <option value="synthetic">Synthetic (BS, flagged)</option>
                    <option value="skip">Skip wing</option>
                  </select>
                </Field>
                {/* ── IC_MIN_ENTRY_IV ── */}
                <Field label="Min entry IV (decimal, 0 = off)"><input type="number" step="0.01" min="0" max="3" style={inputStyle} value={icMinEntryIv} onChange={(e) => setIcMinEntryIv(Number(e.target.value))}
                  title="ENTRY-IV FLOOR: skip the whole day when the MEAN of the shorts' solved entry IVs is below this. Evidence (TSG, 6y): the sub-0.11 entry-IV decile was the only losing decile — premium-capped strikes sit too close to spot to pay for the obligation. Works with ANY SL mode here, including plain % / pts. Unsolvable anchors fail OPEN (the day trades) — see diag_ic.iv_filter_open_days. UNIT IS A DECIMAL: 0.10 means 10%, NOT 10." /></Field>
                {Number(icMinEntryIv) >= 1 && (
                  <div style={{ alignSelf: "flex-end", paddingBottom: 8, fontSize: 11, color: colors.loss, maxWidth: 210, lineHeight: 1.4 }}>
                    {`${icMinEntryIv} is a decimal here — that is ${Math.round(icMinEntryIv * 100)}00% vol and will skip every day. Did you mean ${(icMinEntryIv / 100).toFixed(2)}?`}
                  </div>
                )}
                {/* ── IC_PARALLEL ── */}
                {!isICV2 && (
                  <Field label="Parallel workers (1 = off)"><input type="number" step="1" min="1" max="8" style={inputStyle} value={icWorkers} onChange={(e) => setIcWorkers(Number(e.target.value))}
                    title="Shards the date range across N processes. Days are independent in EOD mode, so results are IDENTICAL to serial (verified by fingerprint). Each worker pays a few seconds of startup, so this only pays on long ranges (months+). IC_V2 is always serial — a carried position crosses chunk boundaries. Requires the app rebuilt with the freeze_support guard in main.py; a spawn failure aborts loudly rather than falling back." /></Field>
                )}
                {icWingMode === "synthetic" && (
                  <Field label="Skew mult"><input type="number" step="0.05" style={inputStyle} value={icSkewMult} onChange={(e) => setIcSkewMult(Number(e.target.value))} title="Flat vol underprices far wings; 1.25 ≈ conservative wing cost" /></Field>
                )}
              </div>
              <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr>
                    {["Leg", "Lots", "Premium <", "SL", "", "TP", "", "MTC other on SL"].map((h, i) => (
                      <th key={i} style={{ padding: "4px 8px", textAlign: "left", fontSize: 10, color: colors.text.muted, textTransform: "uppercase", letterSpacing: 0.4 }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {icLegs.map((leg, i) => (
                    <tr key={leg.id}>
                      <td style={{ padding: "3px 8px", fontWeight: 700, color: leg.action === "SELL" ? colors.loss : colors.profit, whiteSpace: "nowrap" }}>
                        {leg.id} {leg.action} {leg.opt_type}
                      </td>
                      <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={leg.lots} onChange={(e) => setIcLeg(i, "lots", Number(e.target.value))} /></td>
                      <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 76 }} value={leg.premium_max} onChange={(e) => setIcLeg(i, "premium_max", Number(e.target.value))} /></td>
                      {/* ── IC_IV_SL ── the SL value is read in the unit the
                          mode selects: premium % / premium pts / absolute IV %
                          / vol points above this leg's own entry IV. */}
                      <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 70 }} value={leg.sl_val}
                        onChange={(e) => setIcLeg(i, "sl_val", Number(e.target.value))}
                        title={leg.sl_mode === "iv" ? "Absolute implied-vol level in PERCENT (e.g. 30 = stops out the first 1m close this strike's IV reaches 30%). 0 = no SL."
                          : leg.sl_mode === "iv_delta" ? "Vol POINTS above this leg's own entry IV (e.g. entry 11% + 8 = fires at 19%). Measures vol EXPANSION, not a regime level. 0 = no SL."
                            : "0 = no SL"} /></td>
                      <td style={{ padding: "3px 2px" }}>
                        <select style={inputStyle} value={leg.sl_mode} onChange={(e) => setIcLeg(i, "sl_mode", e.target.value)}
                          title="% / pts stop on the option's PREMIUM (intrabar touch). IV % / IV +Δ stop on the strike's IMPLIED VOL instead — evaluated on the 1m CLOSE and REPLACING the premium stop on that leg. Vol stops are SELL-only.">
                          <option value="pct">%</option><option value="pts">pts</option>
                          {leg.action === "SELL" && <option value="iv">IV %</option>}
                          {leg.action === "SELL" && <option value="iv_delta">IV +Δ</option>}
                        </select>
                      </td>
                      <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 70 }} value={leg.tp_val} onChange={(e) => setIcLeg(i, "tp_val", Number(e.target.value))} title="0 = no TP" /></td>
                      <td style={{ padding: "3px 2px" }}>
                        <select style={inputStyle} value={leg.tp_mode} onChange={(e) => setIcLeg(i, "tp_mode", e.target.value)}>
                          <option value="pct">%</option><option value="pts">pts</option>
                        </select>
                      </td>
                      <td style={{ padding: "3px 8px", textAlign: "center" }}>
                        {leg.action === "SELL" ? (
                          <input type="checkbox" checked={!!leg.mtc_other_on_sl} onChange={(e) => setIcLeg(i, "mtc_other_on_sl", e.target.checked)} />
                        ) : <span style={{ color: colors.text.muted }}>—</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {/* ── IC2_SHORT_TP_SKIP_EXP_20261015 ── */}
              <label style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 8, fontSize: 12, color: colors.text.secondary, cursor: "pointer", width: "fit-content" }}
                title="On the contract's OWN expiry day, shorts (L1/L2) entered that day run with NO TP — to their SL, the move-to-cost stop or the expiry square-off. Every other day keeps the TP above (a leg carried into expiry morning keeps its TP too). Adjustment-leg TP is not affected. No effect unless an L1/L2 TP is set.">
                <input type="checkbox" checked={!!icShortTpSkipExp} onChange={(e) => setIcShortTpSkipExp(e.target.checked)} />
                Short-leg TP: skip expiry day
                {icShortTpSkipExp && !icLegs.some((l) => l.action === "SELL" && Number(l.lots) > 0 && Number(l.tp_val) > 0) && (
                  <span style={{ fontSize: 11, color: colors.text.muted }}>(no L1/L2 TP set — no effect)</span>
                )}
              </label>
              {/* ── IC_V2 BEGIN ── carry timings + per-short adjustment legs */}
              {isICV2 && (
                <div style={{ marginTop: 14, paddingTop: 10, borderTop: `1px solid ${colors.border.dark}` }}>
                  <div style={{ ...typography.label, color: colors.text.muted, fontSize: 10, letterSpacing: 0.5, textTransform: "uppercase", marginBottom: 6 }}>Holding</div>
                  <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", marginBottom: 10 }}>
                    <Field label="Next-day exit (candle OPEN)"><input type="text" style={{ ...inputStyle, width: 90 }} value={icNextOpenTime} onChange={(e) => setIcNextOpenTime(e.target.value)} title="Carried legs close at the OPEN of this candle on the next session with data" /></Field>
                    <Field label="Expiry-day square-off"><input type="text" style={{ ...inputStyle, width: 90 }} value={icExpiryExitTime} onChange={(e) => setIcExpiryExitTime(e.target.value)} title="The contract's OWN expiry day closes here instead of carrying" disabled={icExpiryContract === "next"} /></Field>
                    {/* ── IC2_EXPIRY_NEXT_20261103 ── */}
                    <Field label="On expiry day, trade">
                      <select style={{ ...inputStyle, width: 290 }} value={icExpiryContract} onChange={(e) => setIcExpiryContract(e.target.value)}
                        title="This week: the condor is built on the contract expiring today and squared off at the expiry-day time (live today). Next week: built on the following weekly expiry and carried to the next morning like every other day.">
                        <option value="current">this week's expiry — square off that day (live)</option>
                        <option value="next">next week's expiry — carry to next morning</option>
                      </select>
                    </Field>
                    <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 420, lineHeight: 1.45 }}>
                      Open legs carry overnight. A new condor is only entered once everything is flat.
                    </div>
                  </div>
                  {/* ── IC2_HEDGE_FLAT_20261117 ── */}
                  <label style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10, fontSize: 12, color: colors.text.secondary, cursor: "pointer", width: "fit-content" }}
                    title="When both shorts (L1/L2) are closed, sell the L3/L4 hedge buys at the next minute's OPEN (an open ·ADJ buy does not keep them) (exit reason HEDGE_FLAT) instead of holding them alone to the expiry close or the next morning. Matches paper/live (Settings → Close Hedges When Flat). Untick to reproduce older runs.">
                    <input type="checkbox" checked={!!icHedgeFlat} onChange={(e) => setIcHedgeFlat(e.target.checked)} />
                    Close hedge buys (L3/L4) when no short is open
                  </label>
                  <div style={{ ...typography.label, color: colors.text.muted, fontSize: 10, letterSpacing: 0.5, textTransform: "uppercase", marginBottom: 6 }}>Adjustment on short SL</div>
                  <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", marginBottom: 8 }}>
                    <Field label="Adjustment">
                      <select style={{ ...inputStyle, width: 130 }} value={icAdjustOn ? "ON" : "OFF"} onChange={(e) => setIcAdjustOn(e.target.value === "ON")}>
                        <option value="ON">On</option><option value="OFF">Off</option>
                      </select>
                    </Field>
                    <Field label="Delay after SL (s)"><input type="number" step="60" style={{ ...inputStyle, width: 90 }} value={icAdjustDelay} disabled={!icAdjustOn} onChange={(e) => setIcAdjustDelay(Number(e.target.value))} title="60 = the next 1m candle (Quantman ReExecute delay)" /></Field>
                    {/* ── IC_ADJ_FILL_OPEN_20261101 ── */}
                    <Field label="ADJ buy price">
                      <select style={{ ...inputStyle, width: 250 }} value={icAdjFill} disabled={!icAdjustOn}
                        onChange={(e) => setIcAdjFill(e.target.value === "close" ? "close" : "open")}
                        title="Where the backtest buys the adjustment leg in the minute after the delay. MINUTE OPEN = the start of that minute (strike picked and bought on those prices) — paper/live buy part-way into the minute, and on 16–29 Oct paper was within ~1 pt of the open but ~5.5 pts cheaper than the close. MINUTE CLOSE = the end of that minute, used by every run before 1 Nov; pick it to reproduce older results.">
                        <option value="open">MINUTE OPEN (matches live)</option>
                        <option value="close">MINUTE CLOSE (older runs)</option>
                      </select>
                    </Field>
                    {/* ── ADJ_ONLY ── */}
                    <Field label="Execution">
                      <select style={{ ...inputStyle, width: 210 }} value={icAdjustOnly ? "ADJ_ONLY" : "FULL"} disabled={!icAdjustOn}
                        onChange={(e) => setIcAdjustOnly(e.target.value === "ADJ_ONLY")}
                        title="Adjust-only: L1–L4 are fully signal-tracked (SL/MTC fire as normal) but never booked — only the ·ADJ buys trade">
                        <option value="FULL">Full condor</option>
                        <option value="ADJ_ONLY">Adjust-only (track L1–L4)</option>
                      </select>
                    </Field>
                  </div>
                  <table style={{ borderCollapse: "collapse", fontSize: 12, opacity: icAdjustOn ? 1 : 0.45 }}>
                    <thead>
                      <tr>{["On SL of", "Buy", "Lots", "Premium <", "SL", "", "TP (0=off)", "", "Trail arm %", "Trail %"].map((h, i) => (
                        <th key={i} style={{ padding: "4px 8px", textAlign: "left", fontSize: 10, color: colors.text.muted, textTransform: "uppercase", letterSpacing: 0.4 }}>{h}</th>))}
                      </tr>
                    </thead>
                    <tbody>
                      {[["L1", "CE"], ["L2", "PE"]].map(([lid, side]) => {
                        const a = icAdjust[lid] || {};
                        return (
                          <tr key={lid}>
                            <td style={{ padding: "3px 8px", fontWeight: 700, color: colors.loss, whiteSpace: "nowrap" }}>
                              <input type="checkbox" checked={!!a.enabled} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "enabled", e.target.checked)} style={{ marginRight: 6 }} />
                              {lid} SELL {side}
                            </td>
                            <td style={{ padding: "3px 8px", fontWeight: 700, color: colors.profit, whiteSpace: "nowrap" }}>BUY {side}</td>
                            <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={a.lots} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "lots", Number(e.target.value))} /></td>
                            <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 76 }} value={a.premium_max} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "premium_max", Number(e.target.value))} title="Nearest-below this cap at the activation minute; fails closed" /></td>
                            <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 70 }} value={a.sl_val} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "sl_val", Number(e.target.value))} title="0 = no SL" /></td>
                            <td style={{ padding: "3px 2px" }}>
                              <select style={inputStyle} value={a.sl_mode} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "sl_mode", e.target.value)}>
                                <option value="pct">%</option><option value="pts">pts</option>
                              </select>
                            </td>
                            <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 70 }} value={a.tp_val} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "tp_val", Number(e.target.value))} title="0 = no TP (Quantman template has none)" /></td>
                            <td style={{ padding: "3px 2px" }}>
                              <select style={inputStyle} value={a.tp_mode} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "tp_mode", e.target.value)}>
                                <option value="pct">%</option><option value="pts">pts</option>
                              </select>
                            </td>
                            {/* ── IC4_ED2_20261213 ── T: trailing target */}
                            <td style={{ padding: "3px 8px" }}><input type="number" min="0" style={{ ...inputStyle, width: 70 }} value={a.trail_arm ?? 0} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "trail_arm", Math.max(0, Number(e.target.value)))} title="Trailing target: arms once the buy's minute close is this % above its entry (0 = no trail). Icefield Edition 2: 75" /></td>
                            <td style={{ padding: "3px 8px" }}><input type="number" min="0" style={{ ...inputStyle, width: 70 }} value={a.trail_pct ?? 0} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "trail_pct", Math.max(0, Number(e.target.value)))} title="Armed, the buy closes at the first minute close this % under its best close (exit reason TP). Icefield Edition 2: 25" /></td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              {/* ── IC_V2 END ── */}
              {/* ── IC4_ICEFIELD_20261211 BEGIN ── Icefield: D + H + R (sent only for IC_V4) */}
              {isICV4 && (
                <div style={{ marginTop: 14, paddingTop: 10, borderTop: `1px solid ${colors.border.dark}` }}>
                  <div style={{ ...typography.label, color: colors.text.muted, fontSize: 10, letterSpacing: 0.5, textTransform: "uppercase", marginBottom: 6 }}>Icefield</div>
                  <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 8 }}>
                    <Field label="No adj if NIFTY opens down (%)"><input type="number" min="0" step="0.05" style={{ ...inputStyle, width: 80 }} value={icOpenDrop} disabled={!icAdjustOn} onChange={(e) => setIcOpenDrop(Math.max(0, Number(e.target.value) || 0))} title="No adjustment buys and no second condor on a day NIFTY's last close before entry is more than this % below its 09:15 open. 0 = off." /></Field>
                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>
                      <input type="checkbox" checked={!!icSecond.enabled} disabled={!icAdjustOn} onChange={(e) => setIcSecond((p) => ({ ...p, enabled: e.target.checked }))} />
                      Second condor
                    </label>
                    <Field label="after (min)"><input type="number" min="1" style={{ ...inputStyle, width: 60 }} value={icSecond.delay_min} disabled={!icSecond.enabled} onChange={(e) => setIcSecond((p) => ({ ...p, delay_min: Math.max(1, Number(e.target.value) || 30) }))} /></Field>
                    <Field label="latest"><input type="text" style={{ ...inputStyle, width: 64 }} value={icSecond.cutoff} disabled={!icSecond.enabled} onChange={(e) => setIcSecond((p) => ({ ...p, cutoff: e.target.value }))} /></Field>
                  </div>
                  <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 8 }}>
                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>
                      <input type="checkbox" checked={!!icRsi.enabled} onChange={(e) => setIcRsi((p) => ({ ...p, enabled: e.target.checked }))} />
                      RSI hold
                    </label>
                    <Field label="RSI level"><input type="number" min="50" max="95" style={{ ...inputStyle, width: 60 }} value={icRsi.rsi_level} disabled={!icRsi.enabled} onChange={(e) => setIcRsi((p) => ({ ...p, rsi_level: Math.min(95, Math.max(50, Number(e.target.value) || 70)) }))} /></Field>
                    <Field label="backstop %"><input type="number" min="1" style={{ ...inputStyle, width: 60 }} value={icRsi.backstop_pct} disabled={!icRsi.enabled} onChange={(e) => setIcRsi((p) => ({ ...p, backstop_pct: Math.max(1, Number(e.target.value) || 55) }))} /></Field>
                    <Field label="from"><input type="text" style={{ ...inputStyle, width: 64 }} value={icRsi.from_time} disabled={!icRsi.enabled} onChange={(e) => setIcRsi((p) => ({ ...p, from_time: e.target.value }))} /></Field>
                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>
                      <input type="checkbox" checked={icRsi.restore !== false} disabled={!icRsi.enabled} onChange={(e) => setIcRsi((p) => ({ ...p, restore: e.target.checked }))} />
                      restore stop
                    </label>
                    <button type="button" style={{ ...inputStyle, width: "auto", cursor: "pointer" }}
                      title="Icefield Edition 2: adjustment buys capped at ₹120 (call) / ₹88 (put) on a trailing target (arm +75%, trail 25%, TP off), opening drop 0.2%, second condor 30 min / 14:30, RSI hold 70 / 55% / 09:30 / restore"
                      onClick={() => { setIcAdjustOn(true); Object.entries(IC4_ADJ_ED2).forEach(([lid, v]) => Object.entries(v).forEach(([k, x]) => setIcAdj(lid, k, x))); setIcOpenDrop(0.2);   /* ── IC4_ED2_20261213 ── */ setIcSecond(IC4_SECOND_DEFAULT); setIcRsi(IC4_RSI_DEFAULT); }}>
                      Icefield Edition 2 values
                    </button>
                  </div>
                  <div style={{ fontSize: 11, color: colors.text.muted }}>
                    Icefield Edition 2 = Icarus with the adjustment buys capped at ₹120 (call) / ₹88 (put) and run on a trailing target (armed 75% above entry, closed 25% under the best close; fixed TP off — the Trail columns above), no adjustments or second condor after an opening drop, a second condor once both shorts are stopped (by 14:30), and the RSI hold on the condor's shorts. Same rules as paper/live (Settings → Iron Condor V4).
                  </div>
                </div>
              )}
              {/* ── IC4_ICEFIELD_20261211 END ── */}
              {/* ── IC2_MARGIN_TODAY_20261015 ── Capital (TMA_MARGIN_ESTIMATE parity) */}
              <div style={{ marginTop: 14, paddingTop: 10, borderTop: `1px solid ${colors.border.dark}` }}>
                <div style={{ ...typography.label, color: colors.text.muted, fontSize: 10, letterSpacing: 0.5, textTransform: "uppercase", marginBottom: 6 }}>Capital</div>
                <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", alignItems: "flex-start" }}>
                  <button onClick={fetchIcMargin} disabled={icMarginBusy}
                    title="Prices TODAY's weekly chain with this form's rules (highest premium ≤ each leg's cap) and asks Zerodha's basket-margin API what the condor would block. Read-only — no orders. Needs a Kite login."
                    style={{ ...inputStyle, cursor: "pointer", width: "auto", padding: "7px 14px" }}>
                    {icMarginBusy ? "Fetching…" : "Margin (today)"}</button>
                  {icMargin && (() => {
                    const L = (v) => `₹${(Number(v || 0) / 100000).toFixed(2)}L`;
                    const R = (v) => `₹${Math.round(Number(v || 0)).toLocaleString("en-IN")}`;
                    const c = icMargin.condor || {};
                    const a = icMargin.adj;
                    const legTxt = (x) => `${x.action === "SELL" ? "S" : "B"} ${x.symbol} @ ₹${x.ltp}`;
                    const order = (xs) => [...xs].sort((p, q) => (p.side === q.side ? (p.action === "SELL" ? -1 : 1) : (p.side === "CE" ? -1 : 1)));
                    const adjAll = (a && a.ok && a.legs && a.legs.all) || [];
                    const adjBoth = adjAll.reduce((s, x) => s + x.ltp * x.qty, 0);
                    return (
                      <div style={{ fontSize: 12, color: colors.text.secondary, maxWidth: 760, lineHeight: 1.55 }}>
                        {c.ok ? (
                          <>
                            <div>Condor today (exp {c.expiry}): <b>{L(c.hedged_total)} blocked</b> · shorts unhedged {L(c.naked_total)} · wing benefit {L(c.benefit)}{c.note ? ` · ${c.note}` : ""}</div>
                            <div style={{ color: colors.text.muted, fontSize: 11 }}>{order((c.legs && c.legs.all) || []).map(legTxt).join(" · ")}</div>
                          </>
                        ) : <div style={{ color: colors.loss }}>Margin estimate: {c.error || "failed"}</div>}
                        {a && (a.ok ? (
                          <div style={{ marginTop: 4 }}>
                            If a short stops, the ·ADJ buy needs free cash for its premium: {adjAll.map((x) => `${x.side} ${x.symbol} @ ₹${x.ltp} = ${R(x.ltp * x.qty)}`).join(" · ")}
                            {adjAll.length > 1 ? <> · both sides <b>{R(adjBoth)}</b></> : null}
                            {c.ok ? <> → peak need ≈ <b>{L(Number(c.hedged_total || 0) + adjBoth)}</b></> : null}
                          </div>
                        ) : <div style={{ color: colors.loss, marginTop: 4 }}>ADJ estimate: {a.error || "failed"}</div>)}
                        <div style={{ color: colors.text.tertiary, fontSize: 11, marginTop: 2 }}>
                          Present-day proxy (SPAN is point-in-time; at 09:18 the strikes and the margin will differ) — use it to compare configs, not as a historical average.
                        </div>
                      </div>
                    );
                  })()}
                </div>
              </div>
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                Lots 0 disables a leg · shorts fail closed on strike selection, wings fall back to the cheapest available strike (counted in DIAG) · MTC pins the partner short's SL to its cost from the next 1m candle.
                {isICV2 && " · IC_V2: an SL'd short ALSO buys the same side after the delay (its own SL); a Move-To-Cost exit does NOT — a scratch is not a loss. Both shorts breaching in one candle arms BOTH buys."}
                {/* ── IC_IV_SL ── */}
                {" · SL mode IV % / IV +Δ REPLACES the premium stop on that short with a vol stop (exit reason IV_SL): the strike's implied vol is solved on every 1m close from the OTM option at that strike + parity spot, so a losing deep-ITM short stays measurable. Fires ONLY on a short currently in LOSS (close > entry) and fills AT that close; an intrabar TP outranks it. Each short is independent — no one-shot latch — and the wings are never touched. An IV_SL arms MTC on the partner"}
                {isICV2 ? " and arms the adjustment buy, exactly as an SL does." : ", exactly as an SL does."}
                {isICV2 && " Carried legs are NOT IV-monitored overnight (entry day only) — check diag_ic.iv_carried_unmonitored."}
              </div>
            </div>
            /* ── IC_V1 END ── */
          )}
          {isTSG && (
            /* ── TSG_V1 BEGIN ── time strangle + hedges. Shared fields above
               (premium band, session, lots, side, RR/SL) are HIDDEN for TSG —
               everything the strategy reads is defined here. No SL/TP columns
               on purpose: the strategy has no per-leg levels; the only exits
               are the combined-MTM target and the EOD square-off. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Entry time (fills at prev-candle close)"><input type="text" style={inputStyle} value={tsgEntryTime} onChange={(e) => setTsgEntryTime(e.target.value)} /></Field>
                <Field label="Exit (EOD) time"><input type="text" style={inputStyle} value={tsgExitTime} onChange={(e) => setTsgExitTime(e.target.value)} /></Field>
                <Field label="MTM target ₹ (all 4 legs, 0 = off)"><input type="number" style={inputStyle} value={tsgMtmTarget} onChange={(e) => setTsgMtmTarget(Number(e.target.value))} title="Combined gross MTM checked on every 1m close after entry; first minute it reaches this, ALL legs exit (MTM_TARGET). 0 disables → pure EOD square-off." /></Field>
                {(() => {   /* ── TSG_SL_PER_LOT_20261015 ── per lot; label shows the basket total at the SELL legs' lots */
                  const n = Math.max(0, ...tsgLegs.filter((l) => l.action === "SELL").map((l) => Number(l.lots) || 0));
                  const pl = Math.abs(Number(tsgMtmSlLot) || 0);
                  return (
                    <Field label={`MTM SL ₹ per lot (0 = off)${pl > 0 && n > 0 ? ` → ₹${(pl * n).toLocaleString("en-IN")} @ ${n}L` : ""}`}><input type="number" min="0" step="100" style={inputStyle} value={tsgMtmSlLot} onChange={(e) => setTsgMtmSlLot(Math.abs(Number(e.target.value) || 0))} title="PER LOT, positive ₹ — e.g. 3500. Each day the basket SL = this × that day's SELL-leg lots (L1/L2), AFTER DTE × lots and lot compounding, so the stop follows the size actually traded. Exits ALL legs the first 1m close where combined MTM ≤ −(per-lot × lots) (MTM_SL). Same candle-close evaluation as the target — no intra-candle touch. 0 disables." /></Field>
                  );
                })()}
                <Field label="MTM SL basis"><select style={inputStyle} value={tsgMtmSlBasis} onChange={(e) => setTsgMtmSlBasis(e.target.value === "POSITION" ? "POSITION" : "DAILY")} title="TSG_MTM_BASIS_20260821: DAILY = realized + unrealized day MTM (IV6 — an earlier IV_SL loss counts toward the -SL). POSITION = unrealized MTM of OPEN legs only — after a partial IV exit the survivors get a fresh runway to -SL. SL only: the MTM target and trailing lock always use day MTM."><option value="DAILY">DAILY (realized + unrealized)</option><option value="POSITION">POSITION (open legs only)</option></select></Field>   {/* ── TSG_MTM_BASIS_20260821 ── */}
                <Field label="MTM check"><select style={inputStyle} value={tsgMtmCheck} onChange={(e) => setTsgMtmCheck(e.target.value === "close" ? "close" : "intrabar")} title="TSG_MTM_INTRABAR_FIX1_20261101: INTRABAR = adds live's intra-minute HARD STOP. Each minute is bounded by two consistent cases — spot at the minute's top (calls at their high, puts at their low) and at its bottom (the reverse); if either reaches −SL × Hard stop ×, the basket exits that minute at that level, as the live ~4 s hard stop does. A minute that closes through the level also books at the level. The −SL check itself and the MTM target stay on the minute close, like live. MINUTE CLOSE = the close check only (runs before 31 Oct)."><option value="intrabar">INTRABAR (live hard stop)</option><option value="close">MINUTE CLOSE (older runs)</option></select></Field>   {/* ── TSG_MTM_INTRABAR_20261031 / FIX1_20261101 ── */}
                {tsgMtmCheck !== "close" && (<Field label="Hard stop × SL (intrabar)"><input type="number" step="0.01" min="0" style={inputStyle} value={tsgHardMult} onChange={(e) => setTsgHardMult(e.target.value === "" ? "" : Number(e.target.value))} title="TSG_MTM_INTRABAR_FIX1_20261101: same knob as Settings → TSG 'Hard stop × SL' (mtm_sl_hard_mult, live default 1.05). Intra-minute exit at −MTM SL × this (1.05 × ₹35,000 = ₹36,750). 0 = no intra-minute stop (same as MINUTE CLOSE); below 1 is treated as 1." /></Field>)}   {/* ── TSG_MTM_INTRABAR_FIX1_20261101 ── */}
                <Field label="IV SL % (shorts, 0 = off)"><input type="number" step="1" style={inputStyle} value={tsgIvSlPct} onChange={(e) => setTsgIvSlPct(Number(e.target.value))} title="Per-1m-close implied vol of each SELL leg’s STRIKE (solved from the OTM option at that strike + parity spot, so a deep-ITM losing short stays measurable). Fires ONLY on a short currently IN LOSS (mark > entry) — a winning short is never IV-closed. The tripped short exits with its same-side hedge (IV_SL / IV_SL_HEDGE). ONE-SHOT: the first IV exit disarms IV checks for the day; survivors run under the day MTM target/SL until EOD. Checked after the MTM target/SL each minute. 0 disables." /></Field>
                <Field label="Wing skew mult"><input type="number" step="0.05" style={inputStyle} value={tsgSkewMult} onChange={(e) => setTsgSkewMult(Number(e.target.value))} title="Synthetic WING premiums (flat vol underprices far wings; 1.25 ≈ conservative)" /></Field>
                <Field label="Min entry IV (0 = off)"><input type="number" step="0.01" style={inputStyle} value={tsgMinEntryIv} onChange={(e) => setTsgMinEntryIv(Number(e.target.value))} title="IV13 ENTRY-IV FLOOR: skip the whole day when the MEAN of the two shorts’ solved entry IVs (the same IV11 anchors that drive the breaker) is below this decimal level. Evidence: the sub-0.11 entry-IV decile was the only losing decile — premium-capped strikes sit too close to spot to pay. skip<0.10 added ~+5% net at unchanged day-DD and passed walk-forward. Needs IV SL Δ pts > 0 (anchors). Unsolvable anchors → fail-open (enter)." /></Field>
                <Field label="IV exit: keep hedge"><label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, cursor: "pointer" }} title="IV12 EXPERIMENT: when the IV breaker fires, exit ONLY the losing short — its BUY wing stays open and exits via MTM SL/target/trail/EOD like any survivor. On a real vol event the kept wing is long convexity in the blowup’s direction. Off = classic pair exit (short + hedge, IV_SL_HEDGE)."><input type="checkbox" checked={!!tsgIvKeepHedge} onChange={(e) => setTsgIvKeepHedge(e.target.checked)} /> exit short only, wing rides to MTM/EOD</label></Field>
                <Field label="Trail arm ₹ (0 = off)"><input type="number" step="500" style={inputStyle} value={tsgTrailArm} onChange={(e) => setTsgTrailArm(Number(e.target.value))} title="TRAILING DAY-MTM LOCK: once the day’s combined MTM (realized + unrealized, all legs) reaches this level, the trail arms. Replaces the hard MTM target — banks good mornings without capping the best days. 0 disables." /></Field>
                <Field label="Trail giveback ₹"><input type="number" step="500" style={inputStyle} value={tsgTrailGb} onChange={(e) => setTsgTrailGb(Number(e.target.value))} title="Once armed, ALL open legs exit the first 1m close where day MTM ≤ (day peak − this amount), reason MTM_TRAIL. Checked after the MTM SL/target, before the IV SL, each minute." /></Field>
                {/* ── TSG_BANK_20260911 BEGIN ── profit bank + re-entry */}
                <Field label="Bank target ₹ (0 = off)"><input type="number" step="250" style={inputStyle} value={tsgBankTarget} onChange={(e) => setTsgBankTarget(Number(e.target.value))} title="PROFIT BANK: when day MTM − bank base ≥ this, the open SELL legs exit (MTM_BANK) and re-enter at the NEXT minute's mark; hedges stay. Bank base = day MTM at the last re-entry, so the next bank needs the NEW position to earn this again. Checked after SL/target/trail, before IV. ⚠ Option 1 (same contracts) locks nothing unless MTM SL basis = POSITION — the SL must be measured from the re-entry. Every re-entry is an extra 2-leg round trip through the charges model." /></Field>
                <Field label="Bank mode"><select style={inputStyle} value={tsgBankMode} onChange={(e) => setTsgBankMode(e.target.value === "RESTRIKE" ? "RESTRIKE" : "SAME")} title="SAME (option 1): re-enter the SAME contracts next minute — reuses the leg's mark and IV series. RESTRIKE (option 2): re-select each short from the ladder at the re-entry minute with the leg's premium cap (highest REAL premium ≤ cap; no mid-day synth — nothing ≤ cap → that short is not re-entered, diag bank_reentry_fail). RESTRIKE re-entries are not IV-monitored; day SL/trail/target still govern them."><option value="SAME">SAME contracts (option 1)</option><option value="RESTRIKE">RESTRIKE ≤ premium cap (option 2)</option></select></Field>
                <Field label="Bank max / day (0 = ∞)"><input type="number" step="1" min="0" style={inputStyle} value={tsgBankMax} onChange={(e) => setTsgBankMax(Number(e.target.value))} title="Maximum bank events per day. 0 = unlimited." /></Field>
                <Field label="Bank re-entry cutoff"><input type="text" style={inputStyle} value={tsgBankCutoff} onChange={(e) => setTsgBankCutoff(e.target.value)} placeholder="14:30" title="No bank when the re-entry minute would be later than this (or would be the EOD minute). A bank late in the day is a plain partial exit; use the trail for that." /></Field>
                {/* ── TSG_BANK_20260911 END ── */}
                <Field label="DTE × lots (0 = skip)"><input type="text" style={inputStyle} value={tsgDteMult} onChange={(e) => setTsgDteMult(e.target.value)} placeholder="e.g. 0:1.5" title="Per-DTE lot multiplier — DTE = trading SESSIONS to expiry (the Sessions-to-Expiry breakdown). Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = SKIP that day · lots = max(1, round(lots × mult)). Blank = off. Motivation 2026-09-11: BRK 0DTE and ORB 4DTE edges survive the 2020–23 / 2024–26 split. Scales every leg's lots for that day." /></Field>   {/* ── DTE_LOT_MULT_20260911 ── */}
                <Field label="IV SL Δ pts (above entry IV, 0 = off)"><input type="number" step="1" style={inputStyle} value={tsgIvSlDelta} onChange={(e) => setTsgIvSlDelta(Number(e.target.value))} title="RELATIVE IV SL: each short’s trigger = its OWN entry IV + this many vol points (e.g. entry 11% + 8 = fires at 19%). Measures vol EXPANSION instead of an absolute level — in high-vol regimes an absolute level is already breached at the bell (66% of absolute-mode exits fired within 5 min of entry over 6y). Takes precedence over the absolute IV SL % when both are set. Losing-side gate, hedge pairing, and one-shot all apply unchanged. 0 disables." /></Field>
                <Field label="Parallel workers (1 = off)"><input type="number" step="1" min="1" max="8" style={inputStyle} value={tsgWorkers} onChange={(e) => setTsgWorkers(Number(e.target.value))} title="Shards the date range across N processes (days are independent — results are IDENTICAL to serial, verified by fingerprint). 4–6 recommended on Apple Silicon. Each worker pays a few seconds of startup, so this only helps on long ranges (months+). Requires the app rebuilt with the freeze_support guard in main.py — on an older backend, runs will abort loudly rather than fall back." /></Field>
                <Field label="Short skew mult"><input type="number" step="0.05" style={inputStyle} value={tsgShortSkewMult} onChange={(e) => setTsgShortSkewMult(Number(e.target.value))} title="Synthetic SHORT premiums — separate knob: a multiplier tuned for a ₹5 wing is the wrong correction for an ₹85 leg" /></Field>
              </div>
              <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr>
                    {["Leg", "Lots", "Premium <"].map((h, i) => (
                      <th key={i} style={{ padding: "4px 8px", textAlign: "left", fontSize: 10, color: colors.text.muted, textTransform: "uppercase", letterSpacing: 0.4 }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {tsgLegs.map((leg, i) => (
                    <tr key={leg.id}>
                      <td style={{ padding: "3px 8px", fontWeight: 700, color: leg.action === "SELL" ? colors.loss : colors.profit, whiteSpace: "nowrap" }}>
                        {leg.id} {leg.action} {leg.opt_type}
                      </td>
                      <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 64 }} value={leg.lots} onChange={(e) => setTsgLeg(i, "lots", Number(e.target.value))} title="0 = leg disabled" /></td>
                      <td style={{ padding: "3px 8px" }}><input type="number" style={{ ...inputStyle, width: 76 }} value={leg.premium_max} onChange={(e) => setTsgLeg(i, "premium_max", Number(e.target.value))} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {isTSG2 && (   /* ── TSG_V2_20261216 ── adjustment buy */
                <div style={{ display: "flex", gap: spacing.md, marginTop: spacing.md, flexWrap: "wrap" }}>
                  <Field label="Buy CE ≤ ₹ after a stop (0 = off)"><input type="number" min="0" style={inputStyle} value={tsgAdjCe} onChange={(e) => setTsgAdjCe(Number(e.target.value))} title="After a stop, BUY one CE at the next minute — the highest premium ≤ this, same quantity as the short. Counts in day MTM; the bank never closes it." /></Field>
                  <Field label="Buy PE ≤ ₹ (0 = off)"><input type="number" min="0" style={inputStyle} value={tsgAdjPe} onChange={(e) => setTsgAdjPe(Number(e.target.value))} /></Field>
                  <Field label="Buy after IV stop"><label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, cursor: "pointer" }}><input type="checkbox" checked={!!tsgAdjAfterIv} onChange={(e) => setTsgAdjAfterIv(e.target.checked)} /> the stopped short's type</label></Field>
                  <Field label="Buy after basket SL"><label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, cursor: "pointer" }}><input type="checkbox" checked={!!tsgAdjAfterSl} onChange={(e) => setTsgAdjAfterSl(e.target.checked)} /> the worst short's type; the buy runs on alone</label></Field>
                  <Field label="Buy trail arms at + %"><input type="number" min="0" style={inputStyle} value={tsgAdjTrailArm} onChange={(e) => setTsgAdjTrailArm(Number(e.target.value))} title="Arms once a 1m close is this % above the buy's entry (0 = no trail)" /></Field>
                  <Field label="Buy trail gives back %"><input type="number" min="0" style={inputStyle} value={tsgAdjTrailGb} onChange={(e) => setTsgAdjTrailGb(Number(e.target.value))} title="Once armed, exits on the first 1m close this % under its best close" /></Field>
                </div>
              )}
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                Entry every day at the entry time · shorts pick the highest premium ≤ cap, hedges likewise · no strike ≤ cap → synthetic (Black-Scholes anchored to the cheapest real strike's IV, SYN- tagged; a ₹5 hedge is synthetic on most non-expiry days — the ATM±10 corpus band rarely holds it) · no per-leg SL/TP · exit ALL legs the first minute combined gross MTM ≥ target (MTM_TARGET) or ≤ −SL (MTM_SL), else EOD. Optional IV SL: a LOSING short whose strike’s implied vol reaches the level exits with its hedge (one-shot per day; winning shorts are never IV-closed); survivors keep running under the day MTM target/SL.
              </div>
            </div>
            /* ── TSG_V1 END ── */
          )}
          {isGC && (
            /* ── GC_V1 BEGIN ── first-candle breakout-retest. Shared fields
               above are HIDDEN for GC — everything the strategy reads is
               defined here. Signals + SL on SPOT at the chosen timeframe;
               entries/exits fill on the option 1m close of the decision
               minute. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Exit (EOD) time"><input type="text" style={inputStyle} value={gcExitTime} onChange={(e) => setGcExitTime(e.target.value)} title="Square-off boundary. An open trade exits at the close of the LAST timeframe candle fully inside this time (default 15:15)." /></Field>
                <Field label="Timeframe">
                  <select style={inputStyle} value={gcTf} onChange={(e) => setGcTf(Number(e.target.value))} title="Spot signal/SL grid, resampled from 1m and session-anchored at 09:15 (C1 = the first candle at this width). Option fills always price off the 1m option close of the decision minute.">
                    {[1, 3, 5, 10, 15].map((t) => <option key={t} value={t}>{t}m</option>)}
                  </select>
                </Field>
                <Field label="Buy / Sell">
                  <select style={inputStyle} value={gcMode} onChange={(e) => setGcMode(e.target.value)} title="BUY: CE signal buys CE, PE signal buys PE. SELL: CE signal SELLS PE, PE signal SELLS CE (same spot signals + spot-close SL in both modes).">
                    <option value="BUY">Option BUY</option>
                    <option value="SELL">Option SELL (opp. side)</option>
                  </select>
                </Field>
                <Field label="Premium <"><input type="number" style={inputStyle} value={gcPremMax} onChange={(e) => setGcPremMax(Number(e.target.value))} title="IC semantics: highest premium ≤ cap on the expected weekly, priced at the entry-decision minute close. FAIL-CLOSED: nothing ≤ cap → that entry is skipped (diag no_strike_entries) but later flips still evaluate." /></Field>
                <Field label="Lots"><input type="number" style={inputStyle} value={gcLots} onChange={(e) => setGcLots(Number(e.target.value))} /></Field>
                <Field label="Max trades / day"><input type="number" style={inputStyle} value={gcMaxTrades} onChange={(e) => setGcMaxTrades(Number(e.target.value))} title="Entries including SL-flip re-entries (chain runs until this cap; 0 = unlimited)." /></Field>
                <Field label="Max profit / day ₹ (0 = off)"><input type="number" style={inputStyle} value={gcMaxProfitDay} onChange={(e) => setGcMaxProfitDay(Number(e.target.value))} title="GROSS day P&L (realized + open MTM at option marks) checked at every timeframe-candle close. Breach force-exits at that minute (MAX_PROFIT_DAY) and halts the day." /></Field>
                <Field label="Max loss / day ₹ (0 = off)"><input type="number" style={inputStyle} value={gcMaxLossDay} onChange={(e) => setGcMaxLossDay(Number(e.target.value))} title="GROSS day P&L floor, same evaluation as the profit cap (MAX_LOSS_DAY). Enter as a positive rupee amount." /></Field>
                <Field label="Signal mode (D4)">
                  <select style={inputStyle} value={gcSignalMode} onChange={(e) => setGcSignalMode(e.target.value)} title="Pre-entry arming when price closes beyond BOTH C1 levels before any retest: 'latest' re-arms to the newest breakout side, 'first' keeps the first. NOTE: on contiguous index data the opposite crossing candle usually spans the armed level and triggers the retest entry first — diag rearm_switches shows whether the corpus ever produced a divergence.">
                    <option value="latest">Latest signal wins</option>
                    <option value="first">First signal only</option>
                  </select>
                </Field>
                <Field label="SL lookback (candles)"><input type="number" style={inputStyle} value={gcSlLookback} onChange={(e) => setGcSlLookback(Number(e.target.value))} title="Window scanned (most recent first) for the SL anchor: CE entry → last candle closing below L1 donates its LOW; PE → last close above H1 donates its HIGH; none → L1/H1 itself. FIRST entry scans the PREVIOUS session's tail (D1=a); flip re-entries scan back from the re-entry candle." /></Field>
                <Field label="C1 range gate % (0 = off)"><input type="number" step="0.05" style={inputStyle} value={gcC1RangePct} onChange={(e) => setGcC1RangePct(Number(e.target.value))} title="VOLATILITY GATE: skip the whole day when C1's (high − low) is STRICTLY GREATER than this % of the PREVIOUS session's closing spot (e.g. 0.3% of 25000 = 75 pts). Fail-closed: gate on with no prev-day close in the corpus → day skipped (diag days_c1_range_no_ref). 0 disables." /></Field>
                <Field label="C1 skip opening candles"><input type="number" step="1" min="0" style={inputStyle} value={gcC1Skip} onChange={(e) => setGcC1Skip(Number(e.target.value))} title="Drop the first N session candles BEFORE C1 is chosen. 0 = C1 is the true 09:15 opening candle (matches live). 1 reproduces every backtest run before the 2026-08-18 spot stamp fix, when the corpus was one minute early and the real opening bar was silently discarded. Test it on walk-forward evidence before adopting." /></Field>
                <Field label="Max SL % (gap guard, 0 = off)"><input type="number" step="0.05" style={inputStyle} value={gcMaxSlPct} onChange={(e) => setGcMaxSlPct(Number(e.target.value))} title="GAP-DAY PROTECTION: when the SL anchor comes from a PREVIOUS-DAY candle (always the case for the first entry on a gap day) and sits farther from the ENTRY SPOT than this % of the prev close, the anchor is rejected and the SL falls back to L1/H1 — today's structure. Anchors from TODAY's candles are never capped. With the C1 range gate on, fallback risk is itself bounded by the C1 range. diag sl_cap_fallbacks counts rejections. 0 disables." /></Field>
                <Field label="No entries after"><input type="text" style={inputStyle} value={gcEntryCutoff} onChange={(e) => setGcEntryCutoff(e.target.value)} title="GC_ENTRY_CUTOFF: no NEW entries (initial or flip) whose decision candle closes after this time. An already-open trade still runs to its SL/EOD. Set equal to the exit time to disable." /></Field>
                {gcMode === "SELL" && (
                  <Field label="Hedge BUY ≤ ₹ (0 = off)"><input type="number" style={inputStyle} value={gcHedgePremMax} onChange={(e) => setGcHedgePremMax(Number(e.target.value))} title="GC_HEDGE (SELL mode only): BUYs a same-side deeper-OTM hedge at the sold leg's entry minute — highest premium ≤ this cap among the remaining strikes (cheapest real as a flagged fallback) — to reduce SPAN margin. The hedge has NO own SL/TP; it exits whenever the sold leg exits, at its own price. FAIL-CLOSED: hedge wanted but none fillable → the entry is skipped entirely (diag hedge_skip_entries)." /></Field>
                )}
                <Field label="Max loss / trade ₹ (0 = off)"><input type="number" style={inputStyle} value={gcMaxLossTrade} onChange={(e) => setGcMaxLossTrade(Number(e.target.value))} title="GC_TRADE_CAPS: per-trade floor on the COMBINED gross MTM (sold + hedge in SELL mode, single leg in BUY) at every timeframe-candle close → cut (MAX_LOSS_TRADE) WITHOUT halting the day — later flips still run. Day caps are checked first and win ties." /></Field>
                <Field label="Max profit / trade ₹ (0 = off)"><input type="number" style={inputStyle} value={gcMaxProfitTrade} onChange={(e) => setGcMaxProfitTrade(Number(e.target.value))} title="GC_TRADE_CAPS: per-trade ceiling on the COMBINED gross MTM, same evaluation as the loss cap (MAX_PROFIT_TRADE)." /></Field>
                <Field label="Max loss / month ₹ (0 = off)"><input type="number" style={inputStyle} value={gcMaxLossMonth} onChange={(e) => setGcMaxLossMonth(Number(e.target.value))} title="GC_MONTH_CAP monthly circuit breaker: NET P&L of the month's prior completed days + today's realized net + open gross MTM, checked at every timeframe-candle close. Breach force-exits (MAX_LOSS_MONTH) and halts every remaining day of that calendar month; the next month resets. Checked before the day caps. Enter a positive rupee amount." /></Field>
              </div>
              {gcMode === "SELL" && (
                /* ── GC_MARGIN_ESTIMATE ── shared /margin-estimate route, GENERIC_LEGS */
                <div style={{ marginTop: 8, display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <button type="button" onClick={fetchGcMargin} disabled={gcMarginBusy} style={{ ...inputStyle, cursor: "pointer", width: "auto", padding: "4px 12px" }}>
                    {gcMarginBusy ? "Estimating…" : "Estimate margin (today)"}
                  </button>
                  {gcMargin && (
                    <div style={{ fontSize: 12, color: gcMargin.ok ? colors.text.secondary : colors.loss, maxWidth: 720, lineHeight: 1.5 }}>
                      {gcMargin.ok
                        ? <>Today ({gcMargin.legs.sell_symbol} @ ₹{gcMargin.legs.sell_ltp}{gcMargin.legs.buy_symbol ? <> / hedge {gcMargin.legs.buy_symbol} @ ₹{gcMargin.legs.buy_ltp}</> : null}, exp {gcMargin.expiry}): <b>₹{(gcMargin.hedged_total / 100000).toFixed(2)}L blocked</b>{gcMargin.legs.buy_symbol ? <> · unhedged ₹{(gcMargin.naked_total / 100000).toFixed(2)}L · hedge benefit ₹{(gcMargin.benefit / 100000).toFixed(2)}L</> : null}{gcMargin.note ? ` · ${gcMargin.note}` : ""} — present-day proxy (SPAN is point-in-time); PE side shown, CE is near-symmetric.</>
                        : <>Margin estimate: {gcMargin.error}</>}
                    </div>
                  )}
                </div>
              )}
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                C1 = first {gcTf}m candle (09:15){Number(gcC1RangePct) > 0 ? ` — day skipped when its range exceeds ${gcC1RangePct}% of the prev close` : ""}. A later candle CLOSING above H1 arms CE (below L1 arms PE) · entry on the next candle whose range touches the level back · SL on spot CANDLE CLOSE beyond the anchor (wick-throughs survive) · SL hit → flip: a touch back of the ORIGINAL C1 level re-enters the OPPOSITE side with a fresh lookback SL, chained until the day cap · hold to EOD {gcExitTime} otherwise · no NEW entries after {gcEntryCutoff}{gcMode === "SELL" && Number(gcHedgePremMax) > 0 ? ` · each short carries a BUY hedge ≤₹${gcHedgePremMax} that exits with it` : ""}. Signals and SL are SPOT; fills are option 1m closes at the decision minute.
              </div>
            </div>
            /* ── GC_V1 END ── */
          )}
          {isBRK && (
            /* ── BRK_V1_UI_20260830 BEGIN ── 09:25 premium breakout scalp. Shared
               premium/RR/session/lots fields are HIDDEN for BRK —
               everything the runner reads is defined here. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Select time"><input type="text" style={inputStyle} value={brkSelTime} onChange={(e) => setBrkSelTime(e.target.value)} title="The instant the CE and PE are chosen. Reads the CLOSE of the 1m bar that ends here (09:25 = the 09:24 bar) — the LTP a live engine sees at 09:25:00." /></Field>
                <Field label="Select below ₹"><input type="number" style={inputStyle} value={brkSelBelow} onChange={(e) => setBrkSelBelow(Number(e.target.value))} title="Per side, the contract with the HIGHEST premium strictly below this at select time (nearest-to-level from below)." /></Field>
                <Field label="Select floor ₹ (0=off)"><input type="number" style={inputStyle} value={brkSelMin} onChange={(e) => setBrkSelMin(Number(e.target.value))} title="Optional: ignore contracts printing below this at select time." /></Field>
                <Field label="Break above ₹"><input type="number" style={inputStyle} value={brkBreak} onChange={(e) => setBrkBreak(Number(e.target.value))} title="The level a 1m CLOSE must reach. Must be >= select-below." /></Field>
                <Field label="Sustain (closes)"><input type="number" style={inputStyle} value={brkSustain} onChange={(e) => setBrkSustain(Number(e.target.value))} title="Consecutive 1m closes at-or-above the level required before the decision minute. 1 = the last close. A wick through the level never counts." /></Field>
                <Field label="Entry first"><input type="text" style={inputStyle} value={brkFirst} onChange={(e) => setBrkFirst(e.target.value)} title="First decision minute. A side confirmed here fills at THIS minute's 1m open. Nothing fills earlier even if the level broke at 09:26." /></Field>
                <Field label="Entry last"><input type="text" style={inputStyle} value={brkLast} onChange={(e) => setBrkLast(e.target.value)} title="Last decision minute (inclusive). One check per minute; the first confirmed minute fills at its open. No break by here = no trade today." /></Field>
                <Field label="Both break">
                  <select style={inputStyle} value={brkBoth} onChange={(e) => setBrkBoth(e.target.value)}
                    title="Both sides confirmed at the same decision minute. first = the side whose close crossed the level earliest since selection (same minute -> the dearer). higher = the dearer. skip = no trade.">
                    <option value="first">first to break (tie → dearer)</option>
                    <option value="higher">higher premium</option>
                    <option value="skip">skip the day</option>
                  </select>
                </Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="SL ₹ (premium pts)"><input type="number" style={inputStyle} value={brkSl} onChange={(e) => setBrkSl(Number(e.target.value))} title="Stop = entry − this. Triggers on the bar LOW touching it; fills AT the level." /></Field>
                <Field label="Target ₹ (0 = none)"><input type="number" style={inputStyle} value={brkTp} onChange={(e) => setBrkTp(Number(e.target.value))} title="Target = entry + this. Triggers on the bar HIGH touching it; fills AT the level. SL and TP in one bar → SL. 0 = no fixed target (SL / EOD only)." /></Field>
                {/* ── BRK_V1_UI_TRIM_20260902 ── trail + time-stop fields removed (falsified, D3) */}
                {/* ── BRK_V1_FALLBACK_20260831 ── fallback toggle */}
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6, alignSelf: "flex-end", paddingBottom: 6 }}
                  title="On a day with NO confirmed break by entry-last, buy the selected side that gained the most since its 09:25 print, at the entry-last open. Same SL/TP/trail/EOD. Tagged BRK·FB in Entry Conditions.">
                  <input type="checkbox" checked={brkFb} onChange={(e) => setBrkFb(e.target.checked)} /> fallback: trade every day
                </label>
                <Field label="Fallback needs +₹"><input type="number" style={inputStyle} value={brkFbMin} onChange={(e) => setBrkFbMin(Number(e.target.value))} disabled={!brkFb} title="The best mover must be at least this far above its 09:25 print. 0 = any non-negative move; a day where both sides fell is skipped." /></Field>
                <Field label="EOD square-off"><input type="text" style={inputStyle} value={brkEod} onChange={(e) => setBrkEod(e.target.value)} title="Open position is closed at this minute's 1m close. Same clock as the live cron would use." /></Field>
                <Field label="Lots"><input type="number" style={inputStyle} value={brkLots} onChange={(e) => setBrkLots(Number(e.target.value))} /></Field>
                <Field label="Lot size (0 = auto)"><input type="number" style={inputStyle} value={brkLotSize} onChange={(e) => setBrkLotSize(Number(e.target.value))} title="0 = the index constant (NIFTY 65, BANKNIFTY 35)." /></Field>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6, alignSelf: "flex-end", paddingBottom: 6 }}>
                  <input type="checkbox" checked={brkSkipExpiry} onChange={(e) => setBrkSkipExpiry(e.target.checked)} /> skip expiry day
                </label>
                <Field label="DTE × lots (0 = skip)"><input type="text" style={inputStyle} value={brkDteMult} onChange={(e) => setBrkDteMult(e.target.value)} placeholder="e.g. 0:1.5, 1:0" title="Per-DTE lot multiplier — DTE = trading SESSIONS to expiry (the Sessions-to-Expiry breakdown). Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = SKIP that day · lots = max(1, round(lots × mult)). Blank = off. Motivation 2026-09-11: BRK 0DTE and ORB 4DTE edges survive the 2020–23 / 2024–26 split." /></Field>   {/* ── DTE_LOT_MULT_20260911 ── */}
              </div>
              {/* ── BRK_V1_S2_20260831 ── second session row */}
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6, alignSelf: "flex-end", paddingBottom: 6 }}
                  title="A second, independent window later in the day: fresh nearest-below selection at the s2 select instant, same break level and exits. Trades are tagged BRK·S2.">
                  <input type="checkbox" checked={brkS2} onChange={(e) => setBrkS2(e.target.checked)} /> second session
                </label>
                <Field label="S2 select"><input type="text" style={inputStyle} value={brkS2Sel} onChange={(e) => setBrkS2Sel(e.target.value)} disabled={!brkS2} title="Fresh selection instant for the second window (reads the close of the bar that ends here)." /></Field>
                <Field label="S2 entry first"><input type="text" style={inputStyle} value={brkS2First} onChange={(e) => setBrkS2First(e.target.value)} disabled={!brkS2} /></Field>
                <Field label="S2 entry last"><input type="text" style={inputStyle} value={brkS2Last} onChange={(e) => setBrkS2Last(e.target.value)} disabled={!brkS2} /></Field>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6, alignSelf: "flex-end", paddingBottom: 6 }}
                  title="ON (idle-capital rule): a session-2 minute is skipped while the morning position is still open — capital is never doubled. OFF: parallel entry allowed (needs 2× capital on overlap days).">
                  <input type="checkbox" checked={brkS2Flat} onChange={(e) => setBrkS2Flat(e.target.checked)} disabled={!brkS2} /> only if flat
                </label>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6, alignSelf: "flex-end", paddingBottom: 6 }}
                  title="Skip session 2 entirely on days the morning trade closed profitable — only redeploy after a loss or a no-trade morning.">
                  <input type="checkbox" checked={brkS2Loss} onChange={(e) => setBrkS2Loss(e.target.checked)} disabled={!brkS2} /> only after a losing morning
                </label>
              </div>
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                At {brkSelTime} the CE and PE printing nearest-below ₹{brkSelBelow} on the expected weekly are chosen. From {brkFirst} to {brkLast}, one check per minute: the first side whose last {Number(brkSustain) > 1 ? `${brkSustain} closes are` : "1m close is"} at-or-above ₹{brkBreak} is BOUGHT at that minute's open. Stop −₹{brkSl}, {Number(brkTp) > 0 ? `target +₹${brkTp}` : "no fixed target"} on the bought premium; both inside one minute → the STOP wins. One trade a day, no re-entry; EOD square-off at {brkEod}.
                <br /><b>Before reading the P&amp;L:</b> check entry_minute_hist (09:30 vs the 09:31–09:35 wait), days_no_break vs days_traded, and eod_pnl_share_pct in the run diag. If EOD carries most of net, the run describes the square-off, not the breakout.
              </div>
            </div>
            /* ── BRK_V1_UI_20260830 END ── */
          )}
          {isSTFC && (
            /* ── STFC_OPT_20260913 BEGIN ── SuperTrend flip-confirm. Shared
               premium/RR/session/lots fields are HIDDEN for STFC —
               everything the runner reads is defined here. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Signal tf (min)"><input type="number" min="1" max="60" style={inputStyle} value={stfcTf} onChange={(e) => setStfcTf(Number(e.target.value))} title="SPOT 1m resampled to this many minutes on the 09:15 session grid (same buckets as a TradingView NSE chart)." /></Field>
                <Field label="ST length"><input type="number" min="2" max="200" style={inputStyle} value={stfcLen} onChange={(e) => setStfcLen(Number(e.target.value))} title="SuperTrend ATR length. Pine ta.supertrend parity: RMA seeded with the SMA of the first N true ranges; state is continuous across sessions and warmed on 3 prior sessions." /></Field>
                <Field label="ST factor"><input type="number" step="0.1" min="0.1" style={inputStyle} value={stfcMult} onChange={(e) => setStfcMult(Number(e.target.value))} /></Field>
                <Field label="Direction">
                  <select style={inputStyle} value={stfcDir} onChange={(e) => setStfcDir(e.target.value)} title="UP = only red→green flips (buys CE). DOWN = only green→red flips (buys PE).">
                    <option value="BOTH">both</option><option value="UP">up flips only (CE)</option><option value="DOWN">down flips only (PE)</option>
                  </select>
                </Field>
                <Field label="Strike offset (steps OTM)"><input type="number" min="-10" max="10" style={inputStyle} value={stfcOffset} onChange={(e) => setStfcOffset(Number(e.target.value))} title="0 = ATM from the entry-minute spot open. +1 = one strike step out of the money, −1 = one step in. If that strike has no print at the entry minute the nearest one with a print is used (strike_fallbacks in diag)." /></Field>
                <Field label="Premium min ₹ (0=off)"><input type="number" min="0" style={inputStyle} value={stfcPremMin} onChange={(e) => setStfcPremMin(Number(e.target.value))} title="Sanity band on the fill: a signal whose option fills outside [min, max) is dropped (sig_band_reject)." /></Field>
                <Field label="Premium max ₹ (0=off)"><input type="number" min="0" style={inputStyle} value={stfcPremMax} onChange={(e) => setStfcPremMax(Number(e.target.value))} /></Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                {/* ── STFC_SPOT_20260913 ── exit basis + basis-aware SL/TP units */}
                <Field label="Exit basis">
                  <select style={inputStyle} value={stfcBasis} onChange={(e) => { const b = e.target.value; setStfcBasis(b); if (b === "spot") { setStfcSlVal(0.1); setStfcTpVal(0.3); } else { setStfcSlVal(20); setStfcTpVal(30); } }}
                    title="spot = SL/TP are levels on the INDEX (the TradingView test's semantics); the option is sold when spot crosses them. premium = SL/TP on the bought option's price. Switching resets the values to sane defaults for that basis.">
                    <option value="spot">spot (index levels)</option><option value="premium">premium</option>
                  </select>
                </Field>
                <Field label="Stop loss">
                  <select style={inputStyle} value={stfcSlMode} onChange={(e) => setStfcSlMode(e.target.value)} title={stfcBasis === "spot" ? "On the INDEX. abs = entry spot ∓ points; pct = % of entry spot (0.1 = 24 pts at 24,000). CE stops below, PE above. Checked every minute BEFORE the target." : "On the PREMIUM. abs = entry − ₹value; pct = entry × (1 − value/100). Checked every minute BEFORE the target; books AT the level (open if gapped through)."}>
                    <option value="off">off</option><option value="abs">{stfcBasis === "spot" ? "index points" : "abs ₹ under entry"}</option><option value="pct">{stfcBasis === "spot" ? "% of entry spot" : "% of entry premium"}</option>
                  </select>
                </Field>
                <Field label="SL value"><input type="number" step={stfcBasis === "spot" && stfcSlMode === "pct" ? "0.05" : "0.5"} min="0" style={inputStyle} value={stfcSlVal} onChange={(e) => setStfcSlVal(Number(e.target.value))} /></Field>
                <Field label="Target">
                  <select style={inputStyle} value={stfcTpMode} onChange={(e) => setStfcTpMode(e.target.value)} title={stfcBasis === "spot" ? "On the INDEX. abs = entry spot ± points; pct = % of entry spot. CE targets above, PE below." : "On the PREMIUM. abs = entry + ₹value; pct = entry × (1 + value/100). Books AT the level (open if gapped through)."}>
                    <option value="off">off</option><option value="abs">{stfcBasis === "spot" ? "index points" : "abs ₹ over entry"}</option><option value="pct">{stfcBasis === "spot" ? "% of entry spot" : "% of entry premium"}</option>
                  </select>
                </Field>
                <Field label="TP value"><input type="number" step={stfcBasis === "spot" && stfcTpMode === "pct" ? "0.05" : "0.5"} min="0" style={inputStyle} value={stfcTpVal} onChange={(e) => setStfcTpVal(Number(e.target.value))} /></Field>
                {stfcBasis === "spot" && (
                  <>
                    <Field label="Spot trigger">
                      <select style={inputStyle} value={stfcSlTrig} onChange={(e) => setStfcSlTrig(e.target.value)} title="touch = a 1m spot low/high tagging the level fires it (intra-minute). close = the 1m spot bar must CLOSE through; the sell then happens at the NEXT minute's option open (wick-immune, ORB convention).">
                        <option value="touch">touch (intra-minute)</option><option value="close">1m close</option>
                      </select>
                    </Field>
                    <Field label="SL fill">
                      <select style={inputStyle} value={stfcSlFill} disabled={stfcSlTrig === "close"} onChange={(e) => setStfcSlFill(e.target.value)} title="A spot level has no premium print of its own. low = the option's LOW that minute (pessimistic bound on a spot-triggered market sell — audited ORB default). close = the minute close (legacy; flatters wick-tag-and-recover minutes).">
                        <option value="low">option low (pessimistic)</option><option value="close">option close</option>
                      </select>
                    </Field>
                    <Field label="TP fill">
                      <select style={inputStyle} value={stfcTpFill} disabled={stfcSlTrig === "close"} onChange={(e) => setStfcTpFill(e.target.value)} title="Fill for a spot-target exit on the option's bar that minute. close = default; high = optimistic; low = stress test. Run both close and low before trusting a target.">
                        <option value="close">option close</option><option value="high">option high (optimistic)</option><option value="low">option low (stress)</option>
                      </select>
                    </Field>
                  </>
                )}
                <Field label="Time exit">
                  <select style={inputStyle} value={stfcExitMode} onChange={(e) => setStfcExitMode(e.target.value)} title="candle = sell at the 1m CLOSE of the trade bar's last minute (the Pine 'exit at candle close'). minutes = sell at the 1m close of the minute completing N minutes from entry; a hold can span several tf bars, and signals that fire while in position are SKIPPED (sig_dropped_open).">
                    <option value="candle">candle close</option><option value="minutes">after N minutes</option>
                  </select>
                </Field>
                <Field label="Hold minutes"><input type="number" min="1" max="375" style={inputStyle} value={stfcHold} disabled={stfcExitMode !== "minutes"} onChange={(e) => setStfcHold(Number(e.target.value))} /></Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Entry block (HH:MM)"><input type="text" style={inputStyle} value={stfcBlockTime} onChange={(e) => setStfcBlockTime(e.target.value)} title="No new entries at or after this time." /></Field>
                <Field label="EOD square-off"><input type="text" style={inputStyle} value={stfcEod} onChange={(e) => setStfcEod(e.target.value)} title="Open positions are sold at this minute's option close. Must be <= 15:29." /></Field>
                <Field label="Max trades/day (0=∞)"><input type="number" min="0" style={inputStyle} value={stfcMaxDay} onChange={(e) => setStfcMaxDay(Number(e.target.value))} /></Field>
                <Field label="Lots"><input type="number" min="1" style={inputStyle} value={stfcLots} onChange={(e) => setStfcLots(Number(e.target.value))} /></Field>
                <Field label="Lot size (0=index)"><input type="number" min="0" style={inputStyle} value={stfcLotSize} onChange={(e) => setStfcLotSize(Number(e.target.value))} /></Field>
                <Field label="Skip expiry day">
                  <select style={inputStyle} value={stfcSkipExpiry ? "1" : "0"} onChange={(e) => setStfcSkipExpiry(e.target.value === "1")}>
                    <option value="0">no</option><option value="1">yes</option>
                  </select>
                </Field>
                <Field label="DTE × lots (0 = skip)"><input type="text" style={inputStyle} value={stfcDteMult} onChange={(e) => setStfcDteMult(e.target.value)} placeholder="e.g. 0:0, 4:2" title="Per-DTE lot multiplier — DTE = trading SESSIONS to expiry. Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = SKIP that day. Blank = off." /></Field>
              </div>
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                SuperTrend({stfcLen},{stfcMult}) on {stfcTf}m SPOT bars. A flip candle is ignored; the first later candle whose colour matches the new trend arms the NEXT candle, which is traded at its open: red→green buys the {Number(stfcOffset) === 0 ? "ATM" : `ATM${Number(stfcOffset) > 0 ? "+" : ""}${stfcOffset}`} CE, green→red the PE (expected weekly). Exits per minute, stop before target, levels on the {stfcBasis === "spot" ? "INDEX" : "premium"}: SL {stfcSlMode === "off" ? "off" : `−${stfcSlVal}${stfcSlMode === "pct" ? "%" : stfcBasis === "spot" ? " pts" : "₹"}`}, TP {stfcTpMode === "off" ? "off" : `+${stfcTpVal}${stfcTpMode === "pct" ? "%" : stfcBasis === "spot" ? " pts" : "₹"}`}{stfcBasis === "spot" ? ` (spot ${stfcSlTrig === "close" ? "1m close, sells next open" : `touch; SL fills at option ${stfcSlFill}, TP at option ${stfcTpFill}`})` : ""}, then {stfcExitMode === "minutes" ? `the close ${stfcHold} minutes after entry` : "the trade candle's close"}; EOD {stfcEod}. One position at a time — signals during a hold are skipped, not queued. No entries ≥ {stfcBlockTime}.
                <br /><b>Before reading the P&amp;L:</b> compare sl/tp/time/candle_pnl_share_pct in the run diag — if the timed exit carries the net, the edge is the hold, not the stop/target shape. Check sig_dropped_open against signals_total, and read the Sessions-to-Expiry breakdown: 0DTE decay inside the hold is the first suspect.
              </div>
            </div>
            /* ── STFC_OPT_20260913 END ── */
          )}
          {isEMC && (
            /* ── EMC_V1_20261011 BEGIN ── EMA 9/21 spot cross → option EMA trigger.
               Shared premium/RR/session/lots fields are HIDDEN for EMC —
               everything the runner reads is defined here. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>SIGNAL — NIFTY SPOT CROSS, THEN THE OPTION'S OWN CROSS</div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Spot tf (min)"><input type="number" min="1" max="60" style={inputStyle} value={emcSpotTf} onChange={(e) => setEmcSpotTf(Number(e.target.value))} title="NIFTY SPOT 1m resampled on the 09:15 grid (TradingView NSE buckets). The EMA cross is read on the CLOSE of these candles. The spot EMAs run continuously across days, like a chart." /></Field>
                <Field label="Option tf (min)"><input type="number" min="1" max="60" style={inputStyle} value={emcOptTf} onChange={(e) => setEmcOptTf(Number(e.target.value))} title="Candle size of the selected option's own chart, on which its EMA pair is computed." /></Field>
                <Field label="EMA fast"><input type="number" min="1" max="199" style={inputStyle} value={emcFast} onChange={(e) => setEmcFast(Number(e.target.value))} title="Pine ta.ema (SMA seed) — same on spot and option." /></Field>
                <Field label="EMA slow"><input type="number" min="2" max="200" style={inputStyle} value={emcSlow} onChange={(e) => setEmcSlow(Number(e.target.value))} /></Field>
                <Field label="Option trigger">
                  <select style={inputStyle} value={emcOptCheck} onChange={(e) => setEmcOptCheck(e.target.value)} title="intrabar = checked at every 1m close with the forming option candle at its latest price (what a live chart shows mid-candle) — your spec. candle close = only on closed option candles (comparison mode).">
                    <option value="intrabar">intrabar (every 1m)</option><option value="bar_close">option candle close</option>
                  </select>
                </Field>
                <Field label="Direction">
                  <select style={inputStyle} value={emcDir} onChange={(e) => setEmcDir(e.target.value)} title="CE = only bullish spot crosses; PE = only bearish.">
                    <option value="BOTH">both</option><option value="CE">bullish only (up cross)</option><option value="PE">bearish only (down cross)</option>
                  </select>
                </Field>
                {/* ── EMC_V1_FIX1_20261011 ── overnight-gap crosses */}
                <Field label="First-candle (gap) cross">
                  <select style={inputStyle} value={emcGapCross ? "1" : "0"} onChange={(e) => setEmcGapCross(e.target.value === "1")} title="The spot EMAs run continuously across days, so the 09:15 candle's cross is measured against YESTERDAY's last candle — it is made by the overnight gap. count = TradingView-faithful (a gap cross arms a setup). ignore = a gap cross arms nothing; the next intraday cross does. gap_crosses / gap_crosses_ignored in the diag count them.">
                    <option value="1">count</option><option value="0">ignore</option>
                  </select>
                </Field>
              </div>
              {/* ── EMC_SELL_20261012 ── leg action (VET V1's field) + optional protective wing — backtest only */}
              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>LEG ACTION (BACKTEST ONLY)</div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Leg action">
                  <select style={inputStyle} value={emcLeg} onChange={(e) => setEmcLeg(e.target.value)} title="BUY = an up cross buys the CE, a down cross buys the PE (the sealed strategy). SELL = the same signal expressed by SELLING the opposite option: an up cross sells the PE, a down cross sells the CE. Band / pick apply to the sold contract; it triggers when the sold option's own EMA fast is BELOW slow (its premium falling); SL is above and TP below the entry premium; the opposite spot cross still buys it back. Paper/live refuse SELL for now.">
                    <option value="BUY">BUY (up → CE, down → PE)</option><option value="SELL">SELL (up → sell PE, down → sell CE)</option>
                  </select>
                </Field>
                <Field label="Hedge wing (SELL only)">
                  <select style={inputStyle} value={emcHedgeOn ? "1" : "0"} disabled={emcLeg !== "SELL"} onChange={(e) => setEmcHedgeOn(e.target.value === "1")} title="VET V1's rule: with every short, BUY a protective option of the same type and expiry — the DEAREST one at or under the cap below. No wing available → no trade. One row per position carrying the pair's P&L; wing economics in the diag (hedge_cost_total).">
                    <option value="0">off (naked)</option><option value="1">on</option>
                  </select>
                </Field>
                <Field label="Wing max ₹"><input type="number" min="0.05" step="0.5" style={inputStyle} value={emcHedgeMax} disabled={emcLeg !== "SELL" || !emcHedgeOn} onChange={(e) => setEmcHedgeMax(Number(e.target.value))} title="Premium cap for the protective wing; the dearest contract at or under it is bought (closest strike that fits the budget). Must stay below the sold band." /></Field>
                <Field label="Model-priced wing fallback">
                  <select style={inputStyle} value={emcHedgeSynth ? "1" : "0"} disabled={emcLeg !== "SELL" || !emcHedgeOn} onChange={(e) => setEmcHedgeSynth(e.target.value === "1")} title="A cheap wing is exactly the contract that stops printing. on = when no real print fits the cap, price one with the IC/VET synthetic primitives (rows flagged synthetic; diag hedge_synth_pnl_gross shows the model-attributed share). off = no real wing → no trade.">
                    <option value="1">on (IC / VET convention)</option><option value="0">off (real prints only)</option>
                  </select>
                </Field>
              </div>
              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>CONTRACT SELECTION &amp; FILL</div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Premium min ₹"><input type="number" min="0" style={inputStyle} value={emcSelMin} onChange={(e) => setEmcSelMin(Number(e.target.value))} title="At the spot-cross candle close every CE (up) / PE (down) of the current weekly expiry is priced at its 1m close. Band is inclusive." /></Field>
                <Field label="Premium max ₹"><input type="number" min="1" style={inputStyle} value={emcSelMax} onChange={(e) => setEmcSelMax(Number(e.target.value))} /></Field>
                <Field label="When several qualify">
                  <select style={inputStyle} value={emcSelPick} onChange={(e) => setEmcSelPick(e.target.value)} title="highest = your spec. Ties go to the strike nearer spot. The picked contract is FIXED until it fills, is replaced by the opposite cross, or expires.">
                    <option value="highest">highest premium</option><option value="lowest">lowest premium</option>
                  </select>
                </Field>
                <Field label="Fill">
                  <select style={inputStyle} value={emcFill} onChange={(e) => setEmcFill(e.target.value)} title="next 1m open = the trigger is seen at a 1m close and the order fills at the next minute's open (latency-honest default). 1m close = fill at the triggering minute's close. Applies to entries AND spot-cross exits.">
                    <option value="next_open">next 1m open</option><option value="close">trigger 1m close</option>
                  </select>
                </Field>
                <Field label="Option min bars (0 = slow)"><input type="number" min="0" max="400" style={inputStyle} value={emcOptMinBars} onChange={(e) => setEmcOptMinBars(Number(e.target.value))} title="The option EMA is 'not ready' (keep waiting, no entry) until the contract has this many option candles of history. 0 = the slow EMA period. On the first day of a weekly cycle the corpus usually has no earlier data for the new contract — see setups_expired_unready in the diag." /></Field>
                <Field label="Option warm-up sessions"><input type="number" min="0" max="10" style={inputStyle} value={emcOptWarm} onChange={(e) => setEmcOptWarm(Number(e.target.value))} title="Earlier sessions of the selected contract loaded to warm its EMAs (whatever the corpus holds for that symbol)." /></Field>
              </div>
              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>EXITS (OPTION PREMIUM POINTS)</div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="SL pts (0 = off)"><input type="number" min="0" step="0.5" style={inputStyle} value={emcSl} onChange={(e) => setEmcSl(Number(e.target.value))} title="Entry premium − this. Checked every minute BEFORE the target; a touch books AT the level, a candle opening through it books the open." /></Field>
                <Field label="TP pts (0 = off)"><input type="number" min="0" step="0.5" style={inputStyle} value={emcTp} onChange={(e) => setEmcTp(Number(e.target.value))} title="Entry premium + this. Books AT the level (open if gapped through)." /></Field>
                <Field label="Trailing SL">
                  <select style={inputStyle} value={emcTrailOn ? "1" : "0"} onChange={(e) => setEmcTrailOn(e.target.value === "1")} title="Once the premium has gained 'trigger' points, the stop trails 'gap' points below the highest premium since entry (never below the fixed SL). The peak used is through the PREVIOUS minute — no same-candle high-then-low assumption.">
                    <option value="0">off</option><option value="1">on</option>
                  </select>
                </Field>
                <Field label="Trail trigger pts"><input type="number" min="0" step="0.5" style={inputStyle} value={emcTrailTrig} disabled={!emcTrailOn} onChange={(e) => setEmcTrailTrig(Number(e.target.value))} title="Gain that arms the trail. 0 = trails from entry." /></Field>
                <Field label="Trail gap pts"><input type="number" min="0.5" step="0.5" style={inputStyle} value={emcTrailGap} disabled={!emcTrailOn} onChange={(e) => setEmcTrailGap(Number(e.target.value))} /></Field>
                <Field label="Exit on opposite spot cross">
                  <select style={inputStyle} value={emcXover ? "1" : "0"} onChange={(e) => setEmcXover(e.target.value === "1")} title="Your spec: a CE exits when spot EMA fast crosses BELOW slow (candle close), a PE when it crosses above — and the opposite side is armed in the same minute. 'no' = SL/TP/EOD only (comparison mode).">
                    <option value="1">yes</option><option value="0">no (SL/TP/EOD only)</option>
                  </select>
                </Field>
                {/* ── EMC_CARRY_20261012 ── backtest only */}
                <Field label="Carry to next day (backtest only)">
                  <select style={inputStyle} value={emcCarry ? "1" : "0"} onChange={(e) => setEmcCarry(e.target.value === "1")} title="yes = a position still open at the square-off is NOT sold — it is carried to the next session (managed until 15:29, then from the next open: SL / TP — a gap through a level books the open — and the opposite spot cross). On its contract's EXPIRY day it exits at the square-off as usual. A carried position keeps its entry-day lots and counts toward the losing-trade cap of the day it closes. Paper/live refuse this setting for now.">
                    <option value="0">no (flat every day)</option><option value="1">yes — exit at EOD only on expiry day</option>
                  </select>
                </Field>
              </div>
              {/* ── EMC_E_SEAL_20261212 BEGIN ── Edition E rules */}
              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>EDITION E (12 DEC 2026)</div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap", alignItems: "flex-end" }}>
                <Field label="Arm delay % (0 = off)"><input type="number" min="0" max="1" step="0.0025" style={inputStyle} value={emcArmHyst} onChange={(e) => setEmcArmHyst(Number(e.target.value))} title="A spot cross ARMS a setup only once EMA fast is this % of EMA slow past EMA slow (Edition E: 0.0075 — about 2 NIFTY points). The plain cross still exits an opposite position. 0 = the plain cross arms (the 2026-10-11 seal)." /></Field>
                <Field label="After a target">
                  <select style={inputStyle} value={emcRearmTp ? "1" : "0"} onChange={(e) => setEmcRearmTp(e.target.value === "1")} title="re-arm = after a TP exit, arm the SAME side again at the next allowed minute (outside the blackout, entries open), with a fresh band pick; an arming cross first cancels it (Edition E). wait = wait for the next spot cross (the seal).">
                    <option value="0">wait for the next cross (seal)</option><option value="1">re-arm the same side (Edition E)</option>
                  </select>
                </Field>
                <Field label="Expiry-day SL pts (0 = same)"><input type="number" min="0" step="0.5" style={inputStyle} value={emcExpSl} onChange={(e) => setEmcExpSl(Number(e.target.value))} title="Stop on the contract's expiry day (Edition E: 18). 0 = the normal SL." /></Field>
                <Field label="Expiry-day no entries from"><input type="text" style={inputStyle} value={emcExpCutoff} placeholder="13:15" onChange={(e) => setEmcExpCutoff(e.target.value)} title="HH:MM entry cutoff on expiry day (Edition E: 13:15). Blank = the normal cutoff." /></Field>
                <button type="button" style={{ ...inputStyle, cursor: "pointer", width: "auto" }} title="Fill the whole form with Edition E: EMA 7/20, ₹150–200 highest, SL 31 / TP 100, cutoff 14:00, square-off 15:15, 4 losing trades, no arming 09:30–11:00 and no entries inside it, arm delay 0.0075 %, re-arm after TP, expiry day SL 18 and no entries from 13:15. Lots are kept."
                        onClick={() => { setEmcSpotTf(5); setEmcOptTf(5); setEmcFast(7); setEmcSlow(20); setEmcOptCheck("intrabar"); setEmcDir("BOTH"); setEmcSelMin(150); setEmcSelMax(200); setEmcSelPick("highest"); setEmcFill("next_open"); setEmcOptMinBars(0); setEmcOptWarm(3); setEmcSl(31); setEmcTp(100); setEmcTrailOn(false); setEmcXover(true); setEmcCutoff("14:00"); setEmcEod("15:15"); setEmcMaxDay(0); setEmcMaxLoss(4); setEmcSkipExpiry(false); setEmcGapCross(true); setEmcSkipFrom("09:30"); setEmcSkipTo("11:00"); setEmcCarry(false); setEmcLeg("BUY"); setEmcHedgeOn(false); setEmcBlkNoEntry(true); setEmcArmHyst(0.0075); setEmcRearmTp(true); setEmcExpSl(18); setEmcExpCutoff("13:15"); }}>Edition E</button>
              </div>
              {/* ── EMC_E_SEAL_20261212 END ── */}
              <div style={{ fontSize: 11, fontWeight: 700, color: colors.text.muted, margin: "2px 0 6px", letterSpacing: 0.4 }}>SESSION &amp; DAILY LIMITS</div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="No new entries from"><input type="text" style={inputStyle} value={emcCutoff} onChange={(e) => setEmcCutoff(e.target.value)} title="HH:MM. The last possible entry is on the minute before (14:29 close for 14:30). A pending setup expires here." /></Field>
                <Field label="Square-off at"><input type="text" style={inputStyle} value={emcEod} onChange={(e) => setEmcEod(e.target.value)} title="HH:MM, ≤ 15:29. Open positions are sold at this minute's option open." /></Field>
                {/* ── EMC_V1_BLACKOUT_20261011 ── arming blackout */}
                <Field label="No arming from (blank = off)"><input type="text" style={inputStyle} value={emcSkipFrom} placeholder="09:30" onChange={(e) => setEmcSkipFrom(e.target.value)} title="Arming blackout [from, to), HH:MM. A spot cross whose candle closes on a minute inside the window arms NO setup (it still exits an opposite position and cancels a pending setup). Matches the 'arm' time in the trade condition: 09:30–10:00 skips arms 09:30…09:59. Leave both blank for off." /></Field>
                <Field label="…to (exclusive)"><input type="text" style={inputStyle} value={emcSkipTo} placeholder="10:00" onChange={(e) => setEmcSkipTo(e.target.value)} /></Field>
                {/* ── EMC_E_SEAL_20261212 ── Edition E */}
                <Field label="Entries in the blackout">
                  <select style={inputStyle} value={emcBlkNoEntry ? "1" : "0"} onChange={(e) => setEmcBlkNoEntry(e.target.value === "1")} title="none = a setup armed BEFORE the blackout whose option aligns inside it is dropped (Edition E). allowed = it may still enter inside the window (the 2026-10-11 seal).">
                    <option value="0">allowed (seal)</option><option value="1">none (Edition E)</option>
                  </select>
                </Field>
                <Field label="Max trades/day (0 = ∞)"><input type="number" min="0" style={inputStyle} value={emcMaxDay} onChange={(e) => setEmcMaxDay(Number(e.target.value))} /></Field>
                <Field label="Max losing trades/day (0 = ∞)"><input type="number" min="0" style={inputStyle} value={emcMaxLoss} onChange={(e) => setEmcMaxLoss(Number(e.target.value))} title="A losing trade = net of charges < 0. Reaching the cap stops new entries for the day; an open position is still managed to its exit." /></Field>
                <Field label="Lots"><input type="number" min="1" style={inputStyle} value={emcLots} onChange={(e) => setEmcLots(Number(e.target.value))} /></Field>
                <Field label="Lot size (0 = index)"><input type="number" min="0" style={inputStyle} value={emcLotSize} onChange={(e) => setEmcLotSize(Number(e.target.value))} /></Field>
                <Field label="Skip expiry day">
                  <select style={inputStyle} value={emcSkipExpiry ? "1" : "0"} onChange={(e) => setEmcSkipExpiry(e.target.value === "1")}>
                    <option value="0">no</option><option value="1">yes</option>
                  </select>
                </Field>
                <Field label="DTE × lots (0 = skip)"><input type="text" style={inputStyle} value={emcDteMult} onChange={(e) => setEmcDteMult(e.target.value)} placeholder="e.g. 0:0, 4:2" title="Per-DTE lot multiplier — DTE = trading SESSIONS to expiry. Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = SKIP that day. Blank = off." /></Field>
              </div>
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                {emcLeg === "SELL" && <><b>SELL MODE:</b> the cross is expressed by SELLING the opposite option (up → sell PE, down → sell CE); the sold option's own EMA{emcFast} must be BELOW EMA{emcSlow} (its premium falling); SL is +{emcSl} and TP −{emcTp} on the premium{emcHedgeOn ? `; a protective wing of the same type/expiry (dearest ≤ ₹${emcHedgeMax}${emcHedgeSynth ? ", model-priced if nothing real fits" : ", real prints only — none → no trade"}) is bought with every short` : " (naked — no protective wing)"}. The sentence below describes the BUY wording of the same signal.<br /></>}
                On each {emcSpotTf}m NIFTY spot candle close where EMA{emcFast} crosses {emcDir === "PE" ? "below" : emcDir === "CE" ? "above" : "above (below)"} EMA{emcSlow}, the {emcDir === "PE" ? "PE" : emcDir === "CE" ? "CE" : "CE (PE)"} of the weekly expiry with the {emcSelPick} premium in ₹{emcSelMin}–₹{emcSelMax} is selected. It is bought when its own {emcOptTf}m EMA{emcFast} is {emcDir === "PE" ? "below" : "above"} EMA{emcSlow}{emcDir === "BOTH" ? " (below for PE)" : ""} — immediately if already so, else {emcOptCheck === "intrabar" ? "at the first 1m close where it gets there (intrabar)" : "on the first option candle close where it gets there"}; fill at the {emcFill === "next_open" ? "next 1m open" : "trigger 1m close"}. Exits: SL {Number(emcSl) > 0 ? `−${emcSl}` : "off"} / TP {Number(emcTp) > 0 ? `+${emcTp}` : "off"} premium pts{emcTrailOn ? `, trailing ${emcTrailGap} pts below the peak once +${emcTrailTrig}` : ""}{emcXover ? ", the opposite spot cross" : ""}, square-off {emcEod}. One position at a time{emcSkipFrom && emcSkipTo ? `; no setup armed ${emcSkipFrom}–${emcSkipTo}` : ""}; no new entries from {emcCutoff}{Number(emcMaxDay) > 0 ? `, ≤ ${emcMaxDay} trades/day` : ""}{Number(emcMaxLoss) > 0 ? `, stop after ${emcMaxLoss} losing trade${Number(emcMaxLoss) > 1 ? "s" : ""}` : ""}. After an SL/TP exit the strategy waits for the next spot cross. {emcCarry ? "Positions open at the square-off are CARRIED to the next day (exit at the square-off only on the contract's expiry day). " : ""}{emcGapCross ? "A cross on the day's first candle (made by the overnight gap) counts." : "A cross on the day's first candle (made by the overnight gap) is ignored."}
                <br /><b>Before reading the P&amp;L:</b> in the CSV diag compare setup_no_band with setups (a band that rejects most crosses tests a sparser strategy), entries_aligned_at_setup with entries_after_wait (if nearly all are "already aligned" the option gate is decorative), and sl/tp/tsl/xover_pnl_share_pct (which exit carries the net). setups_expired_unready counts weekly-cycle day-one setups whose option had no history.
              </div>
            </div>
            /* ── EMC_V1_20261011 END ── */
          )}
          {isIC3 && (
            /* ── IC3_BACKTEST_20261205 BEGIN ── IC_V3 ("Ionic"), backtest only */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", flexWrap: "wrap", gap: spacing.md, marginBottom: spacing.md }}>
                <Field label="Entry time"><input type="text" style={inputStyle} value={ic3.entryTime} onChange={(e) => setIc3F("entryTime", e.target.value)} title="HH:MM. Fills at the close of the candle ending at this time (09:18 = the 09:17 close), as IC V1/V2." /></Field>
                <Field label="Entry days after expiry"><input type="number" min="1" max="5" style={inputStyle} value={ic3.entryDays} onChange={(e) => setIc3F("entryDays", Number(e.target.value))} title="Trading days counted from the day after the weekly expiry. 3 with a Tuesday expiry = Wed, Thu, Fri. Never on the expiry day." /></Field>
                <Field label="Daily loss check"><input type="text" style={inputStyle} value={ic3.checkTime} onChange={(e) => setIc3F("checkTime", e.target.value)} title="HH:MM. Every trading day, each open leg whose premium is above its own entry (in loss) is closed at this minute's mark (close of the candle before it)." /></Field>
                <Field label="Expiry-day close"><input type="text" style={inputStyle} value={ic3.expiryExitTime} onChange={(e) => setIc3F("expiryExitTime", e.target.value)} title="HH:MM. On the expiry day every open leg is closed here, winners too." /></Field>
                <Field label="SL unit">
                  <select style={inputStyle} value={ic3.slMode} onChange={(e) => setIc3F("slMode", e.target.value)}>
                    <option value="pct">% of entry</option>
                    <option value="pts">points</option>
                  </select>
                </Field>
              </div>
              {/* ── IC3_HEDGED_20261213 BEGIN ── Edition 1 rules (0 = off) */}
              <div style={{ display: "flex", flexWrap: "wrap", gap: spacing.md, marginBottom: spacing.md, alignItems: "flex-end" }}>
                <Field label="Wing ≤ ₹ (0 = none)"><input type="number" min="0" step="0.5" style={inputStyle} value={ic3.wingMax} onChange={(e) => setIc3F("wingMax", Number(e.target.value))} title="W. With each short, buy the same-side strike whose premium is the dearest at or under this, further from the market; sold the minute the short closes. Margin hedge, not profit. The corpus holds about ten strikes a side: a wing beyond them is priced from the chain (SYN- symbol); live buys a real strike." /></Field>
                <Field label="Loss cushion % (0 = any loss)"><input type="number" min="0" style={inputStyle} value={ic3.lossBuf} onChange={(e) => setIc3F("lossBuf", Number(e.target.value))} title="C. The daily check closes a short only when it is more than this % above its own entry; a smaller loser carries overnight with its stop live." /></Field>
                <Field label="Re-entry to cycle day (0 = off)"><input type="number" min="0" max="5" style={inputStyle} value={ic3.reentryDays} onChange={(e) => setIc3F("reentryDays", Number(e.target.value))} title="R. A side closed in loss (stop or check) on cycle day 1 is sold again at the entry time on cycle days 2 up to this day: the dearest strike ≤ cap again, with its wing, stop, cushion and trail. Once per side per cycle; the other side is never touched. 2 = day 2 only." /></Field>
                <Field label="Trail % (0 = off)"><input type="number" min="0" max="100" style={inputStyle} value={ic3.trailPct} onChange={(e) => setIc3F("trailPct", Number(e.target.value))} title="T. Once a short's low has given back this % of its entry premium (80 = it trades at a fifth of the entry), its stop moves to the entry price, once. A late reversal then ends the leg at zero instead of a loss." /></Field>
                <button type="button" style={{ ...btn("default"), padding: "6px 10px", fontSize: 11 }} onClick={() => setIc3({ ...IC3_EDITION1 })} title="Sets every field to the Edition 1 Bible configuration (13 Dec 2026): 1 entry day, 10 lots, ≤ ₹85, SL 100 %, check 14:30, expiry close 15:15, wing ≤ ₹4, cushion 20 %, re-entry day 2, trail 80 %.">Edition 1</button>
              </div>
              {/* ── IC3_HEDGED_20261213 END ── */}
              <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr>
                    {["Leg", "Lots", "Premium ≤", "SL"].map((h) => (
                      <th key={h} style={{ padding: "4px 8px", textAlign: "left", fontSize: 10, color: colors.text.muted, textTransform: "uppercase", letterSpacing: 0.4 }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[["L1 SELL CE", "ce"], ["L2 SELL PE", "pe"]].map(([lbl, k]) => (
                    <tr key={k}>
                      <td style={{ padding: "3px 8px", fontWeight: 700, color: colors.loss, whiteSpace: "nowrap" }}>{lbl}</td>
                      <td style={{ padding: "3px 8px" }}><input type="number" min="0" style={{ ...inputStyle, width: 64 }} value={ic3[k + "Lots"]} onChange={(e) => setIc3F(k + "Lots", Number(e.target.value))} /></td>
                      <td style={{ padding: "3px 8px" }}><input type="number" min="0" style={{ ...inputStyle, width: 76 }} value={ic3[k + "Cap"]} onChange={(e) => setIc3F(k + "Cap", Number(e.target.value))} /></td>
                      <td style={{ padding: "3px 8px" }}><input type="number" min="0" style={{ ...inputStyle, width: 70 }} value={ic3[k + "Sl"]} onChange={(e) => setIc3F(k + "Sl", Number(e.target.value))} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div style={{ marginTop: 8, fontSize: 11, color: colors.text.muted, lineHeight: 1.5, maxWidth: 760 }}>
                Each entry day sells a fresh CE and PE (tagged D1·, D2·, D3·) at the highest premium ≤ the cap; earlier legs keep running.
                A stop closes only that leg (and its wing). At the daily check a leg in loss against its own entry, beyond the cushion, is closed;
                the rest carry overnight with their stops live. Real candles only: a day with no strike ≤ cap enters nothing.
                Edition 1 (IC_V3_Ionic_Bible_Ed1_20261213.pdf): wing ≤ ₹4 · SL 100 % · check 14:30 · cushion 20 % · re-entry day 2 · trail 80 %, on one entry day at 10 lots.   {/* ── IC3_HEDGED_20261213 ── */}
              </div>
            </div>
            /* ── IC3_BACKTEST_20261205 END ── */
          )}
          {isFVG && (
            /* ── FVG_V1_20260916 BEGIN ── FVG / IFVG retest ("Fissure").
               Shared premium/RR/session/lots fields are HIDDEN for FVG —
               everything the runner reads is defined here. Defaults = the
               sealed config (docs/FVG_V1_BIBLE.md). */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Signal tf (min)"><input type="number" min="1" max="30" style={inputStyle} value={fvgTf} onChange={(e) => setFvgTf(Number(e.target.value))} title="SPOT 1m resampled to this many minutes on the 09:15 grid. Gaps are detected and inverted on CLOSED tf bars; the retest trigger runs on 1m bars." /></Field>
                <Field label="Displacement ≥ ×ATR"><input type="number" step="0.1" min="0" style={inputStyle} value={fvgDisp} onChange={(e) => setFvgDisp(Number(e.target.value))} title="The middle candle's BODY must be at least this many ATRs. SEALED 1.5: 1.0–1.2 was falsified (degrades post-2024). 2.0 gives 7/7 years on a third of the trades." /></Field>
                <Field label="Gap width ≥ ×ATR"><input type="number" step="0.05" min="0" style={inputStyle} value={fvgGap} onChange={(e) => setFvgGap(Number(e.target.value))} title="Minimum gap band width in ATRs (0.15 sealed; rejects paper-thin gaps)." /></Field>
                <Field label="ATR length"><input type="number" min="2" max="200" style={inputStyle} value={fvgAtrLen} onChange={(e) => setFvgAtrLen(Number(e.target.value))} title="Wilder ATR on tf bars, continuous across sessions, warmed on 5 prior sessions." /></Field>
                <Field label="Setups">
                  <select style={inputStyle} value={`${fvgFvgOn ? 1 : 0}${fvgIfvgOn ? 1 : 0}`} onChange={(e) => { setFvgFvgOn(e.target.value[0] === "1"); setFvgIfvgOn(e.target.value[1] === "1"); }} title="FVG = retest of a fresh gap in the impulse direction. IFVG = a gap violated by a tf close flips polarity; trade the retest of the inverted band. Sealed: both (IFVG carried ₹2.1L of ₹5.5L).">
                    <option value="11">FVG + IFVG</option><option value="10">FVG only</option><option value="01">IFVG only</option>
                  </select>
                </Field>
                <Field label="Direction">
                  <select style={inputStyle} value={fvgDir} onChange={(e) => setFvgDir(e.target.value)} title="SEALED CE. PE buying was negative carry in every configuration (2020–26); BOTH loses. Keep PE for falsification runs only.">
                    <option value="CE">CE only (sealed)</option><option value="BOTH">both</option><option value="PE">PE only</option>
                  </select>
                </Field>
                <Field label="Fib gate">
                  <select style={inputStyle} value={fvgFib ? "1" : "0"} onChange={(e) => setFvgFib(e.target.value === "1")} title="Require the gap to overlap the 0.382–0.786 retracement of the impulse leg. REJECTED (do not rebuild): never improved worst month or DD, cost 10–12% of trades in two rounds. Kept for reproduction.">
                    <option value="0">off (sealed)</option><option value="1">on</option>
                  </select>
                </Field>
                <Field label="Gap max age (tf bars)"><input type="number" min="1" style={inputStyle} value={fvgMaxAge} onChange={(e) => setFvgMaxAge(Number(e.target.value))} title="A gap not traded within this many tf bars after birth (or inversion) expires." /></Field>
                <Field label="Strike offset (steps OTM)"><input type="number" min="-10" max="10" style={inputStyle} value={fvgOffset} onChange={(e) => setFvgOffset(Number(e.target.value))} title="0 = ATM from the entry-minute spot open. Nearest strike with a print at the entry minute if that one is missing (strike_fallbacks in diag)." /></Field>
                <Field label="Premium min ₹ (0=off)"><input type="number" min="0" style={inputStyle} value={fvgPremMin} onChange={(e) => setFvgPremMin(Number(e.target.value))} /></Field>
                <Field label="Premium max ₹ (0=off)"><input type="number" min="0" style={inputStyle} value={fvgPremMax} onChange={(e) => setFvgPremMax(Number(e.target.value))} /></Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Stop floor (pts)"><input type="number" min="0" style={inputStyle} value={fvgSlMin} onChange={(e) => setFvgSlMin(Number(e.target.value))} title="The stop is STRUCTURAL: gap band edge ∓ buffer. If that is closer than this many index points the stop is widened to it (sig_sl_widened). STFC scar: a 6-pt stop sits inside 1-minute noise." /></Field>
                <Field label="Stop cap (×ATR)"><input type="number" step="0.5" min="0" style={inputStyle} value={fvgSlMaxAtr} onChange={(e) => setFvgSlMaxAtr(Number(e.target.value))} title="A structural stop farther than this many ATRs skips the signal (sig_risk_too_wide). 0 = no cap." /></Field>
                <Field label="Stop buffer (×ATR)"><input type="number" step="0.05" min="0" style={inputStyle} value={fvgSlBuf} onChange={(e) => setFvgSlBuf(Number(e.target.value))} title="Stop sits this many ATRs beyond the band edge." /></Field>
                <Field label="Stop trigger">
                  <select style={inputStyle} value={fvgSlTrig} onChange={(e) => setFvgSlTrig(e.target.value)} title="SEALED close: a 1m spot CLOSE through the level sells at the NEXT minute's option open (wick-immune, ORB convention; fill artifact ≈ 0). touch: intra-minute low/high tags it; the SL then fills at the option's low or close that minute — compare both before trusting a touch run (round 1: ₹16.7L swing).">
                    <option value="close">1m close → next open (sealed)</option><option value="touch">touch (intra-minute)</option>
                  </select>
                </Field>
                <Field label="SL fill (touch)">
                  <select style={inputStyle} value={fvgSlFill} disabled={fvgSlTrig === "close"} onChange={(e) => setFvgSlFill(e.target.value)}>
                    <option value="low">option low (pessimistic)</option><option value="close">option close</option>
                  </select>
                </Field>
                <Field label="Target">
                  <select style={inputStyle} value={fvgTpMode} onChange={(e) => setFvgTpMode(e.target.value)} title="SEALED off: a 3R target was hit 18 times in 225 trades and was indistinguishable from off; the timed exit carries the net by design. rr = entry ± R×risk on spot; fib = the impulse extreme (fib 1.0) when ≥ 1R away, else rr.">
                    <option value="off">off (sealed)</option><option value="rr">R multiple</option><option value="fib">fib 1.0 / R fallback</option>
                  </select>
                </Field>
                <Field label="Target R"><input type="number" step="0.5" min="0.5" style={inputStyle} value={fvgTpRr} disabled={fvgTpMode === "off"} onChange={(e) => setFvgTpRr(Number(e.target.value))} /></Field>
                <Field label="Breakeven at R (0=off)"><input type="number" step="0.5" min="0" style={inputStyle} value={fvgBeRr} onChange={(e) => setFvgBeRr(Number(e.target.value))} title="Move the stop to entry once spot has moved this many R in favour. REJECTED (do not rebuild): −₹0.6–1.5L at every hold. Kept for reproduction." /></Field>
                <Field label="Hold max (min)"><input type="number" min="1" max="375" style={inputStyle} value={fvgHold} onChange={(e) => setFvgHold(Number(e.target.value))} title="SEALED 60. The exit curve is a rising plateau (30m ₹2.5L → 120m ₹7.4L, DD flat); 60 wins on yearly signs and worst month, 90 on net. Not a spike." /></Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Entries from (HH:MM)"><input type="text" style={inputStyle} value={fvgFrom} onChange={(e) => setFvgFrom(e.target.value)} title="Entry fills (trigger minute + 1) are accepted from this time." /></Field>
                <Field label="Entries until (HH:MM)"><input type="text" style={inputStyle} value={fvgUntil} onChange={(e) => setFvgUntil(e.target.value)} title="SEALED 11:00. Entries to 14:30 lose money in 2024–26 (−₹1.2L) while the morning window makes +₹2.5L; the strategy exists only before 11:00." /></Field>
                <Field label="EOD square-off"><input type="text" style={inputStyle} value={fvgEod} onChange={(e) => setFvgEod(e.target.value)} /></Field>
                <Field label="Max trades/day (0=∞)"><input type="number" min="0" style={inputStyle} value={fvgMaxDay} onChange={(e) => setFvgMaxDay(Number(e.target.value))} /></Field>
                <Field label="DTE min"><input type="number" min="0" style={inputStyle} value={fvgDteMin} onChange={(e) => setFvgDteMin(Number(e.target.value))} title="Trade only sessions with DTE (trading sessions to expiry) in [min, max]. dte_min=3 is a documented sub-variant: net/DD 4.29 on 94 trades, too sparse to seal." /></Field>
                <Field label="DTE max"><input type="number" min="0" style={inputStyle} value={fvgDteMax} onChange={(e) => setFvgDteMax(Number(e.target.value))} /></Field>
                <Field label="Skip expiry day">
                  <select style={inputStyle} value={fvgSkipExpiry ? "1" : "0"} onChange={(e) => setFvgSkipExpiry(e.target.value === "1")} title="SEALED yes: 0DTE was the only losing DTE (−₹32k on 50 trades); skipping it takes worst month from −₹63k to −₹42k.">
                    <option value="1">yes (sealed)</option><option value="0">no</option>
                  </select>
                </Field>
                <Field label="Lots"><input type="number" min="1" style={inputStyle} value={fvgLots} onChange={(e) => setFvgLots(Number(e.target.value))} /></Field>
                <Field label="Lot size (0=index)"><input type="number" min="0" style={inputStyle} value={fvgLotSize} onChange={(e) => setFvgLotSize(Number(e.target.value))} /></Field>
                <Field label="DTE × lots (0 = skip)"><input type="text" style={inputStyle} value={fvgDteMult} onChange={(e) => setFvgDteMult(e.target.value)} placeholder="e.g. 0:0, 4:2" title="Per-DTE lot multiplier — DTE = trading SESSIONS to expiry. Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = SKIP that day. Blank = off." /></Field>
                <Field label="Entry mode (control)">
                  <select style={inputStyle} value={fvgMode} onChange={(e) => setFvgMode(e.target.value)} title="FALSIFICATION CONTROLS, not strategies. fixed = buy the side at 10:00 EVERY session with a 30-pt stop and the same exits (drift baseline). matched = same, only on sessions with a tradeable signal. Both lost ₹1.8–10L over 2020–26 while the strategy made ₹5.5L. Re-run them after any change to the entry rule.">
                    <option value="fvg">strategy</option><option value="matched">control: fixed 10:00 on signal days</option><option value="fixed">control: fixed 10:00 every day</option>
                  </select>
                </Field>
              </div>
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                A {fvgTf}m displacement candle (body ≥ {fvgDisp}×ATR) that leaves a gap ≥ {fvgGap}×ATR creates a band. When 1m spot comes back INTO the band and a 1m {fvgDir === "PE" ? "red" : "green"} candle closes back {fvgDir === "PE" ? "below" : "above"} it, the {Number(fvgOffset) === 0 ? "ATM" : `ATM${Number(fvgOffset) > 0 ? "+" : ""}${fvgOffset}`} weekly {fvgDir === "BOTH" ? "CE/PE" : fvgDir} is bought at the next 1m open. Stop = band edge ∓ {fvgSlBuf} ATR (floor {fvgSlMin} pt, cap {fvgSlMaxAtr} ATR), {fvgSlTrig === "close" ? "1m close trigger, sells next open" : `touch trigger, SL fills at option ${fvgSlFill}`}; target {fvgTpMode === "off" ? "off" : fvgTpMode === "fib" ? `impulse extreme / ${fvgTpRr}R` : `${fvgTpRr}R`}; sold at the close {fvgHold} minutes after entry at the latest; EOD {fvgEod}. Entries {fvgFrom}–{fvgUntil}, {Number(fvgMaxDay) > 0 ? `≤${fvgMaxDay}/day, ` : ""}one at a time{fvgSkipExpiry ? ", no expiry days" : ""}.
                <br /><b>Before reading the P&amp;L:</b> time_pnl_share_pct should carry the net (that is the sealed shape); sl_fill_artifact_net must be small; top5_share_pct and net_without_top5 tell you whether five trades made the year; years / net_pre_split / net_post_split are the scoreboard. Anything that only works with sl_trigger=touch, after 11:00, or on the PE side has already been falsified — see docs/FVG_V1_BIBLE.md.
              </div>
            </div>
            /* ── FVG_V1_20260916 END ── */
          )}
          {isORB && (
            /* ── ORB_V1_UI_20260903 BEGIN ── static ORB breakout. Shared
               premium/RR/session/lots fields are HIDDEN for ORB —
               everything the runner reads is defined here. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="ORB minutes"><input type="number" style={inputStyle} value={orbOrbMin} onChange={(e) => setOrbOrbMin(Number(e.target.value))} title="The opening range spans this many minutes from 09:15 (90 = 09:15-10:45). A day whose window has ANY missing bar is skipped (fail-closed). The window's own bars can never trigger." /></Field>
                <Field label="Trigger">
                  <select style={inputStyle} value={orbTrigger} onChange={(e) => setOrbTrigger(e.target.value)}
                    title="touch = a 1m sub-bar's high/low touching the level fires it (CBO convention). close = the sub-bar must CLOSE through (strictly more conservative). Fill is always the next 1m open.">
                    <option value="high">touch / cross</option>
                    <option value="close">sub-bar close</option>
                  </select>
                </Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Premium min ₹"><input type="number" style={inputStyle} value={orbPremMin} onChange={(e) => setOrbPremMin(Number(e.target.value))} title="Band floor: contracts printing below this are ignored." /></Field>
                <Field label="Premium max ₹"><input type="number" style={inputStyle} value={orbPremMax} onChange={(e) => setOrbPremMax(Number(e.target.value))} title="At entry, the signal side's contract with the HIGHEST premium strictly below this (and above the floor), expected weekly expiry only." /></Field>
                <Field label="Target">
                  <select style={inputStyle} value={orbTargetMode} onChange={(e) => setOrbTargetMode(e.target.value)}
                    title="CBO premium target: abs = entry + ₹value; pct = entry × (1 + value/100). Books AT the level (open if gapped through).">
                    <option value="abs">abs ₹ over entry</option>
                    <option value="pct">% of entry</option>
                  </select>
                </Field>
                <Field label="Target value"><input type="number" step="0.5" style={inputStyle} value={orbTargetVal} onChange={(e) => setOrbTargetVal(Number(e.target.value))} /></Field>
                <Field label="Spot SL">
                  <select style={inputStyle} value={orbSlMode} onChange={(e) => setOrbSlMode(e.target.value)}
                    title="range = stop at the OPPOSITE ORB edge (CBO's reference-range convention — wide on wide days). points = entry spot ∓ sl_points. Breach books at the option's own 1m close that minute; checked BEFORE the premium stop and target.">
                    <option value="range">opposite ORB edge</option>
                    <option value="points">fixed points</option>
                  </select>
                </Field>
                <Field label="SL points"><input type="number" style={inputStyle} value={orbSlPts} onChange={(e) => setOrbSlPts(Number(e.target.value))} disabled={orbSlMode !== "points"} /></Field>
                <Field label="SL fill">
                  <select style={inputStyle} value={orbSlFill} onChange={(e) => setOrbSlFill(e.target.value)}
                    title="How a spot-stop breach prices on the option's minute bar. low = the bar's LOW (pessimistic, the bound on a live spot-triggered market sell — DEFAULT). close = the minute close (legacy convention; flatters wick-tag-and-recover minutes, badly with tight stops — use only to compare against pre-fix runs).">
                    <option value="low">bar low (pessimistic)</option>
                    <option value="close">minute close (legacy)</option>
                  </select>
                </Field>
                <Field label="SL trigger">
                  <select style={inputStyle} value={orbSlTrig} onChange={(e) => setOrbSlTrig(e.target.value)}
                    title="touch = the stop fires the instant a 1m wick reaches the level (classic stop; fill priced per SL fill). close = the stop is evaluated ONLY at 1m bar close — wick tags that recover are IGNORED and the trade stays alive; a closing breach market-sells at the next minute's open. Fully live-replicable. Risk is open-ended within the bar: a news candle can close far through the level, so size on worst-minute, not on the SL points.">
                    <option value="touch">intra-minute touch</option>
                    <option value="close">1m candle close</option>
                  </select>
                </Field>
                <Field label="SL unit">
                  <select style={inputStyle} value={orbSlDistMode} onChange={(e) => setOrbSlDistMode(e.target.value)} disabled={orbSlMode !== "points"}
                    title="pts = SL points is a fixed spot distance (15 pts was ~0.12% of spot in 2020 but ~0.058% in 2026 — the stop silently tightens over a long sample). % = SL points is a percentage of the entry spot, holding the economic distance constant across price levels (0.06–0.12 brackets a 15-pt stop across this sample). Values above 5 in % mode abort as a footgun guard.">
                    <option value="pts">spot points</option>
                    <option value="pct">% of entry spot</option>
                  </select>
                </Field>
                <Field label="Prem SL">
                  <select style={inputStyle} value={orbPremSlMode} onChange={(e) => setOrbPremSlMode(e.target.value)}
                    title="ADDITIVE premium stop (tighter wins): abs = entry − ₹value; pct = entry × (1 − value/100). Books AT the level (open if gapped through). Same minute as the spot stop → spot stop wins.">
                    <option value="off">off</option>
                    <option value="abs">abs ₹ under entry</option>
                    <option value="pct">% of entry</option>
                  </select>
                </Field>
                <Field label="Prem SL value"><input type="number" step="0.5" style={inputStyle} value={orbPremSlVal} onChange={(e) => setOrbPremSlVal(Number(e.target.value))} disabled={orbPremSlMode === "off"} /></Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Entry block"><input type="text" style={inputStyle} value={orbBlockTime} onChange={(e) => setOrbBlockTime(e.target.value)} title="No NEW entries at-or-after this minute. Open positions still run to their exits." /></Field>
                <Field label="Max trades/day"><input type="number" style={inputStyle} value={orbMaxDay} onChange={(e) => setOrbMaxDay(Number(e.target.value))} /></Field>
                <Field label="Max per side"><input type="number" style={inputStyle} value={orbMaxSide} onChange={(e) => setOrbMaxSide(Number(e.target.value))} title="Per-side budget on top of the re-arm rule (default 1 = one CE and one PE per day at most)." /></Field>
                <Field label="EOD square-off"><input type="text" style={inputStyle} value={orbEod} onChange={(e) => setOrbEod(e.target.value)} /></Field>
                <Field label="Lots"><input type="number" style={inputStyle} value={orbLots} onChange={(e) => setOrbLots(Number(e.target.value))} /></Field>
                <Field label="Lot size (0 = auto)"><input type="number" style={inputStyle} value={orbLotSize} onChange={(e) => setOrbLotSize(Number(e.target.value))} /></Field>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6, alignSelf: "flex-end", paddingBottom: 6 }}>
                  <input type="checkbox" checked={orbSkipExpiry} onChange={(e) => setOrbSkipExpiry(e.target.checked)} /> skip expiry day
                </label>
                <Field label="DTE × lots (0 = skip)"><input type="text" style={inputStyle} value={orbDteMult} onChange={(e) => setOrbDteMult(e.target.value)} placeholder="e.g. 4:2, 0:0" title="Per-DTE lot multiplier — DTE = trading SESSIONS to expiry (the Sessions-to-Expiry breakdown). Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = SKIP that day · lots = max(1, round(lots × mult)). Blank = off. Motivation 2026-09-11: BRK 0DTE and ORB 4DTE edges survive the 2020–23 / 2024–26 split." /></Field>   {/* ── DTE_LOT_MULT_20260911 ── */}
              </div>
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                SEALED 2026-09-03 (see docs/ORB_V1_BIBLE.pdf). ORB = first {orbOrbMin} minutes on 5m bars. A 1m {orbTrigger === "close" ? "close" : "touch"} of the ORB high buys CE / ORB low buys PE (continuation) at the next 1m open, band ₹{orbPremMin}–₹{orbPremMax}. Target {orbTargetMode === "pct" ? `+${orbTargetVal}%` : `+₹${orbTargetVal}`} of entry premium; spot stop {orbSlMode === "points" ? (orbSlDistMode === "pct" ? `${orbSlPts}% of entry spot` : `∓${orbSlPts} pts`) : "at the opposite ORB edge"}, {orbSlTrig === "close" ? "evaluated at 1m close (wick-immune, sells next open — size on worst-minute, not on the SL value)" : "intra-minute touch"}{orbPremSlMode !== "off" ? `, prem stop −${orbPremSlMode === "pct" ? `${orbPremSlVal}%` : `₹${orbPremSlVal}`}` : ""}. A side re-arms after a 5m close back inside. ≤{orbMaxDay}/day, ≤{orbMaxSide}/side (regime-complementary — do not cut to 1/day), none ≥{orbBlockTime}; EOD {orbEod}. Rejected filters (min-range, ATR gate) and inert levers (buffer, direction, both-side, re-arm tf) removed from this form 2026-09-03; the runner still honours them from saved configs.
              </div>
            </div>
            /* ── ORB_V1_UI_20260903 END ── */
          )}
          {isCBO && (
            /* ── CBO_V1_UI_20260829 BEGIN ── previous-candle breakout. Shared
               session/lots fields are HIDDEN for CBO — everything the
               runner reads is defined here. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Timeframe">
                  <select style={inputStyle} value={cboTf} onChange={(e) => setCboTf(Number(e.target.value))}
                    title="The candle whose high/low becomes the breakout reference. Detection always runs on 1m sub-bars regardless of this value.">
                    {[1, 3, 5, 10, 15].map((v) => <option key={v} value={v}>{v}m</option>)}
                  </select>
                </Field>
                <Field label="Trigger">
                  <select style={inputStyle} value={cboTriggerSrc} onChange={(e) => setCboTriggerSrc(e.target.value)}
                    title="touch/cross = the spec as written: the forming bar's running high reaching the reference fires, wicks included. close = the 1m sub-bar must CLOSE through the level. close is strictly fewer and later signals.">
                    <option value="high">touch / cross (intrabar)</option>
                    <option value="close">sub-bar close through</option>
                    <option value="tf_close">5m candle close through</option>
                  </select>
                </Field>
                <Field label="Direction">
                  <select style={inputStyle} value={cboDirection} onChange={(e) => setCboDirection(e.target.value)}>
                    <option value="BOTH">BOTH</option><option value="UP">UP only</option><option value="DOWN">DOWN only</option>
                  </select>
                </Field>
                <Field label="Leg action">
                  <select style={inputStyle} value={cboLegAction} onChange={(e) => setCboLegAction(e.target.value)}
                    title="BUY = long the side the breakout points at (UP -> CE). SELL = the SAME directional view expressed with the OPPOSITE short contract (UP -> short PE), the VET convention.">
                    <option value="BUY">BUY (long option)</option>
                    <option value="SELL">SELL (short opposite)</option>
                  </select>
                </Field>
                <Field label="Outside bar">
                  <select style={inputStyle} value={cboBothPolicy} onChange={(e) => setCboBothPolicy(e.target.value)}
                    title="What to do when ONE 1m bar breaches the previous high AND low. Order is unknowable at 1m. pessimistic = enter and book an immediate stop-out (the tie-break already agreed for exits). skip = take nothing. up/down force a side and introduce bias.">
                    <option value="pessimistic">pessimistic (forced loss)</option>
                    <option value="skip">skip (take nothing)</option>
                    <option value="up">force UP</option><option value="down">force DOWN</option>
                  </select>
                </Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Premium min"><input type="number" style={inputStyle} value={cboPremMin} onChange={(e) => setCboPremMin(Number(e.target.value))} title="Selection band. NOTE this does more than pick a strike: the selector infers ATM as the MEDIAN of strikes that passed the band, so the band also moves what counts as ATM." /></Field>
                <Field label="Premium max"><input type="number" style={inputStyle} value={cboPremMax} onChange={(e) => setCboPremMax(Number(e.target.value))} /></Field>
                <Field label="Lots"><input type="number" style={inputStyle} value={cboLots} onChange={(e) => setCboLots(Number(e.target.value))} /></Field>
                <Field label="Lot size (0 = auto)"><input type="number" style={inputStyle} value={cboLotSize} onChange={(e) => setCboLotSize(Number(e.target.value))} title="0 = the index constant (NIFTY 65, BANKNIFTY 35)." /></Field>
                <Field label="Target mode">
                  <select style={inputStyle} value={cboTargetMode} onChange={(e) => setCboTargetMode(e.target.value)}
                    title="abs = rupees of OPTION premium. pct = a percentage of the entry premium; on a short, of the premium collected.">
                    <option value="abs">absolute ₹</option><option value="pct">% of entry</option>
                  </select>
                </Field>
                <Field label={cboTargetMode === "pct" ? "Target %" : "Target ₹"}><input type="number" style={inputStyle} value={cboTargetValue} onChange={(e) => setCboTargetValue(Number(e.target.value))} /></Field>
                <Field label="Premium SL">
                  <select style={inputStyle} value={cboSlMode} onChange={(e) => setCboSlMode(e.target.value)}
                    title="ADDITIVE premium stop — the trade exits on whichever of premium-SL / spot-SL / TP triggers first. off = spot stop only (baseline). Fill is at the stop level; in the same minute any SL beats TP, and if both stops trigger the WORSE fill is booked. NOTE a tighter stop also converts some would-be winners into losses — win rate is EXPECTED to drop; read sl_prem vs sl_spot shares in the run diag before judging.">
                    <option value="off">off (spot only)</option>
                    <option value="abs">absolute ₹</option>
                    <option value="pct">% of entry</option>
                  </select>
                </Field>
                {cboSlMode !== "off" && (
                  <Field label={cboSlMode === "pct" ? "Prem SL %" : "Prem SL ₹"}><input type="number" style={inputStyle} value={cboSlValue} onChange={(e) => setCboSlValue(Number(e.target.value))} /></Field>
                )}
                <Field label="TP fill-through ε">
                  <input type="number" step="0.5" style={inputStyle} value={cboTpEps} onChange={(e) => setCboTpEps(Number(e.target.value))}
                    title="Fill-realism bound (D10). 0 = a wick TOUCHING the TP limit fills (best case, current model). ε>0 = the bar must trade THROUGH the limit by ε points before the win books — fill price stays the limit. Run 0 / 0.5 / 1.0 as a bracket: reality lives inside it. Losses already fill pessimistically, so ε>0 only ever reduces results." />
                </Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap", alignItems: "center" }}>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}
                  title="Session VWAP of SPOT (cumulative typical-price mean, SCALP V1 semantics). UP entries need the trigger bar's close ABOVE VWAP by ≥ min pts; DOWN mirrored. Unmeasurable blocks (counted). PRE-REGISTERED HISTORY: a VWAP entry gate is on the SCALP V3 falsified list — it encoded the same information as close-confirmation. With the close-confirmed trigger the expected result here is NO EFFECT; this toggle exists to be falsified.">
                  <input type="checkbox" checked={cboVwapOn} onChange={(e) => setCboVwapOn(e.target.checked)} /> VWAP filter
                </label>
                {cboVwapOn && (<>
                  <Field label="VWAP min (pt)"><input type="number" step="0.5" style={inputStyle}
                    value={cboVwapMin} onChange={(e) => setCboVwapMin(e.target.value)}
                    title="Signed. Positive x: UP needs close ≥ VWAP + x (DOWN mirrored). NEGATIVE x = tolerance band: UP allowed with close up to |x| pts BELOW VWAP — the Config B 'within' semantics. 0 = simple above/below." /></Field>{/* ── CBO_VWAP_NEG_UI_20260830 ── raw-string state: Number() in onChange turned the transient "-" into NaN and made negatives untypable; buildConfig coerces with Number(...) || 0 which absorbs "-"/"" safely */}
                  <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}>
                    <input type="checkbox" checked={cboVwapInvert} onChange={(e) => setCboVwapInvert(e.target.checked)} /> invert
                  </label>
                </>)}
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}
                  title="EMA(period) on SPOT closes; slope over the window. UP needs slope ≥ +min, DOWN ≤ −min. Warmup blocks as unmeasurable (counted) — an EMA-144 gate silences roughly the first 2.5 hours of every day by construction. HISTORY: an EMA regime gate is on the SCALP V3 falsified list and PST's was falsified 2026-08-28 (every cell worse).">
                  <input type="checkbox" checked={cboEmaOn} onChange={(e) => setCboEmaOn(e.target.checked)} /> EMA gate
                </label>
                {cboEmaOn && (<>
                  <Field label="Period"><input type="number" style={inputStyle} value={cboEmaPeriod} onChange={(e) => setCboEmaPeriod(Number(e.target.value))} /></Field>
                  <Field label="Slope win"><input type="number" style={inputStyle} value={cboEmaSlopeWin} onChange={(e) => setCboEmaSlopeWin(Number(e.target.value))} /></Field>
                  <Field label="Min slope"><input type="number" step="0.1" style={inputStyle} value={cboEmaMinSlope} onChange={(e) => setCboEmaMinSlope(Number(e.target.value))} /></Field>
                  <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}>
                    <input type="checkbox" checked={cboEmaInvert} onChange={(e) => setCboEmaInvert(e.target.checked)} /> invert
                  </label>
                </>)}
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Session start"><input type="text" style={inputStyle} value={cboSessStart} onChange={(e) => setCboSessStart(e.target.value)} /></Field>
                <Field label="Session end"><input type="text" style={inputStyle} value={cboSessEnd} onChange={(e) => setCboSessEnd(e.target.value)} title="Last minute a NEW entry may fire. Exits are not gated by this." /></Field>
                <Field label="EOD square-off"><input type="text" style={inputStyle} value={cboEodTime} onChange={(e) => setCboEodTime(e.target.value)} title="MUST match the live cron exactly. A mismatch here is the SCALP_V5 parity break: its 267 EOD trades carried 100% of net P&L. Must be AFTER session end or the run aborts." /></Field>
                <Field label="Max trades/day"><input type="number" style={inputStyle} value={cboMaxTrades} onChange={(e) => setCboMaxTrades(Number(e.target.value))} title="0 = unlimited." /></Field>
                <Field label="Cooldown (min)"><input type="number" style={inputStyle} value={cboCooldown} onChange={(e) => setCboCooldown(Number(e.target.value))} title="Minutes to wait after an exit before a new entry may fire. 0 = off." /></Field>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap", alignItems: "center" }}>
                <Field label="MTM loss cap ₹"><input type="number" style={inputStyle} value={cboMtmLoss} onChange={(e) => setCboMtmLoss(Number(e.target.value))} title="0 = off. On breach the open position is flattened immediately and no new entry is taken that day." /></Field>
                <Field label="MTM profit cap ₹"><input type="number" style={inputStyle} value={cboMtmProfit} onChange={(e) => setCboMtmProfit(Number(e.target.value))} title="0 = off. Same flatten-and-halt behaviour." /></Field>
                <Field label="Monthly loss breaker ₹">
                  <input type="number" style={inputStyle} value={cboMonthLoss} onChange={(e) => setCboMonthLoss(Number(e.target.value))}
                    title="0 = off. When the calendar month's P&L (realised month-to-date + open MTM, same include-open rule as the daily caps) reaches −X: flatten immediately (reason MONTH_CAP) and take no new entries until the month changes. Bounds the worst month at ≈ −X plus one flatten's slippage, and shortens losing streaks by construction. Counters: months_loss_breaker_hit, month_cap_exits, blocked_month_halt." />
                </Field>
                <Field label="Monthly profit lock ₹">
                  <input type="number" style={inputStyle} value={cboMonthLock} onChange={(e) => setCboMonthLock(Number(e.target.value))}
                    title="0 = off. Upside mirror: once the month reaches +X, flatten and stand down — the green month is locked in. Counter: months_profit_lock_hit." />
                </Field>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }} title="ON = the cap watches realised + OPEN MTM. OFF = realised only, so a large unrealised loss will not trigger it.">
                  <input type="checkbox" checked={cboMtmIncludeOpen} onChange={(e) => setCboMtmIncludeOpen(e.target.checked)} /> include open MTM
                </label>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}>
                  <input type="checkbox" checked={cboSkipExpiry} onChange={(e) => setCboSkipExpiry(e.target.checked)} /> skip expiry day
                </label>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }} title="Refuse a reference bar built from fewer than tf sub-bars, so a corpus gap cannot produce an artificially narrow high/low.">
                  <input type="checkbox" checked={cboRequireFullRef} onChange={(e) => setCboRequireFullRef(e.target.checked)} /> require full ref bar
                </label>
              </div>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap", alignItems: "center" }}>
                <Field label="Breakout buffer (pt)"><input type="number" style={inputStyle} value={cboBuffer} onChange={(e) => setCboBuffer(Number(e.target.value))} title="0 keeps 'touch' inclusive. Above 0 the level must be exceeded by this much — the lever for testing whether exact-touch fills are noise." /></Field>
                <Field label="Min ref range (pt)"><input type="number" style={inputStyle} value={cboMinRefRange} onChange={(e) => setCboMinRefRange(Number(e.target.value))} title="Ignore reference bars narrower than this. A near-doji reference makes BOTH levels reachable in one minute, which under the pessimistic policy books a forced loss." /></Field>
                <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }} title="The 'ATM CE > ATM PE' condition. Read the note below before trusting it.">
                  <input type="checkbox" checked={cboSkewOn} onChange={(e) => setCboSkewOn(e.target.checked)} /> ATM skew gate
                </label>
                {cboSkewOn && (<>
                  <Field label="Min diff (pt)"><input type="number" style={inputStyle} value={cboSkewMin} onChange={(e) => setCboSkewMin(Number(e.target.value))} /></Field>
                  <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }} title="Subtract (spot − strike) and the carry so only RESIDUAL richness counts.">
                    <input type="checkbox" checked={cboSkewParity} onChange={(e) => setCboSkewParity(e.target.checked)} /> parity-adjust
                  </label>
                  {cboSkewParity && (
                    <Field label="Carry (pt)"><input type="number" step="0.1" style={inputStyle} value={cboSkewCarry} onChange={(e) => setCboSkewCarry(Number(e.target.value))} title="MEASURED on this corpus (SCALP_V1 found 6.57), not fitted per run." /></Field>
                  )}
                  <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}>
                    <input type="checkbox" checked={cboSkewInvert} onChange={(e) => setCboSkewInvert(e.target.checked)} /> invert
                  </label>
                </>)}
              </div>
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                Signal: while a {cboTf}m bar is forming, its running {cboDirection === "DOWN" ? "low" : "high"} touching or crossing the PREVIOUS {cboTf}m bar's {cboDirection === "DOWN" ? "low" : "high"} fires. Detection is at the close of a 1m sub-bar; the fill is the NEXT 1m open, so nothing is ever filled on information from an unfinished bar. Stop is the reference bar's opposite extreme — a SPOT level — while the target is an OPTION premium move; when both are touched inside one minute the STOP wins. The reference resets daily, so there is no warmup-seeding requirement and no cold-start gap. {cboBothPolicy === "pessimistic" ? "An outside 1m bar breaching both levels is entered and booked as an immediate stop-out." : `Outside-bar policy: ${cboBothPolicy}.`}
                {cboSkewOn && !cboSkewParity && <><br /><b>ATM skew, raw mode:</b> put-call parity makes “ATM CE dearer than ATM PE” almost exactly “spot &gt; strike”, i.e. spot mod 50 &lt; 25 — where the strike grid happens to fall, not a directional signal. It will veto roughly half of all breakouts at random. Tick parity-adjust to measure residual richness instead, and treat the raw result as a control arm rather than a filter.</>}
                <br /><b>Before reading the P&amp;L:</b> check ambiguous_pnl_share_pct, eod_pnl_share_pct and mtm_cap_pnl_share_pct in the run diag. If any one of them carries most of net, the run is describing that mechanism rather than the breakout rule.
              </div>
            </div>
            /* ── CBO_V1_UI_20260829 END ── */
          )}
          {isVET && (
            /* ── VET_V1 BEGIN ── dual-EMA trend follower with an SMA±ATR
               regime channel. Shared fields above are HIDDEN for VET —
               everything the runner reads is defined here. Signals on SPOT
               at the chosen timeframe; fills are the option's 1m close at
               the decision minute. THIS STRATEGY CARRIES OVERNIGHT unless
               EOD square is ticked. */
            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>
              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md, flexWrap: "wrap" }}>
                <Field label="Underlying"><input type="text" style={inputStyle} value={vetUnderlying} onChange={(e) => setVetUnderlying(e.target.value)} title="NIFTY (weekly expiries, main backtest.db) or a stock symbol such as DIXON (MONTHLY expiries, resolved from backtest/corpus/<SYMBOL>.db). The config value wins over the Run form's underlying, so queue and sweep runs need no extra plumbing." /></Field>
                <Field label="Lot size (0 = auto)"><input type="number" style={inputStyle} value={vetLotSize} onChange={(e) => setVetLotSize(Number(e.target.value))} title="0 = NIFTY 65, or the known stock lot (DIXON 50). An UNKNOWN stock with 0 here ABORTS the run rather than guessing a quantity — a wrong lot is silent P&L corruption." /></Field>
                <Field label="Timeframe">
                  <select style={inputStyle} value={vetTf} onChange={(e) => setVetTf(Number(e.target.value))} title="Spot signal grid, resampled from 1m and session-anchored at 09:15. Indicators run CONTINUOUSLY across sessions (the overnight gap is just the next bar), exactly as TradingView draws them intraday.">
                    {[5, 15].map((t) => <option key={t} value={t}>{t}m</option>)}
                  </select>
                </Field>
                <Field label="Trend length"><input type="number" style={inputStyle} value={vetTrendLen} onChange={(e) => setVetTrendLen(Number(e.target.value))} title="Length of BOTH the SMA basis and the ATR (source default 40). The regime channel is SMA ± ATR × range multiplier." /></Field>
                <Field label="Leg action">
                  <select style={inputStyle} value={vetLegAction} onChange={(e) => setVetLegAction(e.target.value)} title="BUY: up-trend buys CE, down-trend buys PE. SELL: up-trend SHORTS PE, down-trend SHORTS CE — the same signal and the same directional exposure, but the payoff inverts. Theta becomes income instead of cost, win rate usually rises, and the loss tail becomes UNBOUNDED. Capital is margin, not premium, so return-on-premium comparisons against a BUY run are meaningless.">
                    <option value="BUY">BUY options (long)</option>
                    <option value="SELL">SELL options (short)</option>
                  </select>
                </Field>
                <Field label="Hedge wing max ₹ (0 = naked)"><input type="number" step="0.5" style={inputStyle} value={vetHedgeMax} disabled={vetLegAction !== "SELL"} onChange={(e) => setVetHedgeMax(Math.abs(Number(e.target.value) || 0))} title="Buy a protective long option of the SAME type and expiry as the short leg, costing at most this. The DEAREST wing under the cap is taken — the closest strike that still fits the budget, which is what earns the most SPAN margin benefit per rupee. FAIL-CLOSED: if no wing is available under the cap the entry is SKIPPED, never taken bare. Set 0 to sell naked — which on a short option means an unbounded loss tail and full margin. APPLIES ONLY WHEN LEG ACTION IS SELL, and is disabled otherwise." /></Field>
                <Field label="Strike selection">
                  <select style={inputStyle} value={vetStrikeSel} onChange={(e) => setVetStrikeSel(e.target.value)} title="ATM (recommended, and required for monthlies): strike nearest the decision-minute spot, then the offset. PREMIUM: legacy highest-premium-≤-cap. On MONTHLY stock contracts a static premium cap is theta-bound — early-cycle ATM runs 3-5% of spot, final week 1-1.5% — so premium selection would only ever trade near expiry.">
                    <option value="atm">ATM ± offset</option>
                    <option value="premium">Highest premium ≤ cap</option>
                  </select>
                </Field>
                {vetStrikeSel === "atm" && (
                  <Field label="ATM offset"><input type="text" inputMode="numeric" style={inputStyle} value={vetAtmOffset} onChange={(e) => { const v = String(e.target.value).trim(); if (v === "" || v === "-" || /^-?\d+$/.test(v)) setVetAtmOffset(v); }} onBlur={() => setVetAtmOffset(Number.isFinite(parseInt(vetAtmOffset, 10)) ? parseInt(vetAtmOffset, 10) : 0)} title="0 = at-the-money. Positive = N strikes OTM-ward (CE higher, PE lower); negative = ITM-ward. An offset that runs off the day's strike ladder is a fail-closed skip (diag no_strike_entries). NEGATIVE VALUES ARE VALID here — this is a text field on purpose: a controlled number input discards the minus mid-type and silently sends the POSITIVE offset instead." /></Field>
                )}
                {vetStrikeSel === "atm" && (   /* ── VET_STRIKE_DTE_20261210 ── offset by CALENDAR days to expiry (TD-179) */
                  <Field label="ATM offset by days to expiry"><div style={{ display: "flex", gap: 4 }}><input type="text" style={inputStyle} value={vetAtmOffsetDte} onChange={(e) => setVetAtmOffsetDte(e.target.value)} placeholder="off — e.g. 0:0, 4+:-3" title="Blank = off (the ATM offset every day). DAYS:OFFSET, days = CALENDAR days from the entry day to the expiry of the contract entered (Friday before a Tuesday expiry = 4) — NOT the trading-session DTE of DTE × lots. Keys N, A-B or N+; days not listed use the ATM offset. Suggested (10 Dec study, with ATM offset -1): 0:0, 4+:-3 → ATM on expiry day, -1 at 1-3 days, -3 at 4+ days. Needs ATM offset % of spot = 0; a bad entry aborts the run with the reason. Diag: strike_offset_picks." /><button type="button" onClick={() => setVetAtmOffsetDte("0:0, 4+:-3")} title="Fill in the Suggested map (set ATM offset to -1 for the study's setup)" style={{ ...inputStyle, width: "auto", cursor: "pointer", padding: "0 8px" }}>Suggested</button></div></Field>
                )}
                <Field label="Premium min (0 = off)"><input type="number" style={inputStyle} value={vetPremMin} onChange={(e) => setVetPremMin(Number(e.target.value))} title="ATM mode: a VETO, not a selector — the ATM-chosen strike priced BELOW this is skipped (diag premium_veto_entries). Ignored in premium mode." /></Field>
                <Field label="Premium max (0 = off)"><input type="number" style={inputStyle} value={vetPremMax} onChange={(e) => setVetPremMax(Number(e.target.value))} title="ATM mode: a veto ceiling. PREMIUM mode: this IS the selector cap (highest premium ≤ it), and 0 means nothing can ever be selected." /></Field>
                <Field label="ATM offset % of spot (0 = use steps)"><input type="text" inputMode="decimal" style={inputStyle} value={vetAtmOffsetPct} onChange={(e) => { const v = String(e.target.value).trim(); if (v === "" || v === "-" || /^-?\d*\.?\d*$/.test(v)) setVetAtmOffsetPct(v); }} onBlur={() => setVetAtmOffsetPct(Number.isFinite(parseFloat(vetAtmOffsetPct)) ? parseFloat(vetAtmOffsetPct) : 0)} title="Non-zero OVERRIDES the strike-step offset and targets a strike that fraction of SPOT away — positive is OTM-ward on both sides, negative ITM-ward. Use this when the underlying re-rates: a step is a fixed rupee distance, so a step-based offset silently changes moneyness as spot moves (one DIXON step was 0.98% of spot in 2021 and 0.43% in 2026). Negative values are valid; this is a text field so the minus survives typing." /></Field>
                <Field label="Premium min % of spot (0 = off)"><input type="number" step="0.1" style={inputStyle} value={vetPremPctMin} onChange={(e) => setVetPremPctMin(Number(e.target.value))} title="Veto floor, premium as a percentage of SPOT. Portable where a rupee band is not." /></Field>
                <Field label="Premium max % of spot (0 = off)"><input type="number" step="0.1" style={inputStyle} value={vetPremPctMax} onChange={(e) => setVetPremPctMax(Number(e.target.value))} title="Veto ceiling, premium as a percentage of SPOT. The one that matters on a MONTHLY chain: ATM premium runs ~2.4% of spot near expiry and ~5.0% at 22-45 DTE, so a fixed rupee cap cannot mean the same thing twice in one cycle. Expensive contracts are what a same-day-squared long option pays for and rarely earns back." /></Field>
                <Field label="Max entry DTE (0 = off)"><input type="number" style={inputStyle} value={vetMaxDte} onChange={(e) => setVetMaxDte(Number(e.target.value))} title="Block entries with MORE days to expiry than this — the far end of a monthly cycle, where time value is richest. Fail-closed: the entry is skipped, never re-targeted to another series. Pairs with min entry DTE, which trims the near end." /></Field>
                <Field label="Min entry volume (0 = off)"><input type="number" style={inputStyle} value={vetMinVol} onChange={(e) => setVetMinVol(Number(e.target.value))} title="Liquidity gate applied to the strike ladder BEFORE selection. On stock options a priced-but-untraded minute is a stale print wearing a price — that is the norm, not the exception, so set this for DIXON." /></Field>
                <Field label="Lots"><input type="number" style={inputStyle} value={vetLots} onChange={(e) => setVetLots(Number(e.target.value))} title="Quantity = lots × lot size. Fixed sizing for edge discovery." /></Field>
                <Field label="DTE × lots (0 = skip)"><input type="text" style={inputStyle} value={vetDteMult} onChange={(e) => setVetDteMult(e.target.value)} placeholder="e.g. 0:0, 5:2" title="Per-DTE lot multiplier — DTE = trading SESSIONS from the ENTRY day to the expiry of the contract entered (the Sessions-to-Expiry breakdown). Format 0:1.5, 1:0, 4:2 · absent DTE = ×1 · 0 = no NEW position on that contract · lots = max(1, round(lots × mult)). On a weekly chain, expiry-day rolls and entries after the roll time land on the next series and read DTE 5 — a roll is sized by that DTE, and 5:0 means positions are not rolled. Open positions are always managed to their exit. The ₹ day cap is not scaled. Blank = off." /></Field>   {/* ── VET_DTE_LOTS_20261005 ── */}
                <Field label="Warmup sessions"><input type="number" style={inputStyle} value={vetWarmup} onChange={(e) => setVetWarmup(Number(e.target.value))} title="Prior sessions loaded BEFORE the range start so the SMA/ATR are seeded and the very first tradable bar has a real regime reading. At 5m one session is ~75 bars, so the default 10 covers a trend length of 40 many times over. diag warmup_valid confirms the indicators were live at the range boundary." /></Field>
                <Field label="Roll time"><input type="text" style={inputStyle} value={vetRollTime} onChange={(e) => setVetRollTime(e.target.value)} title="Roll to next expiry ON: on a held contract's OWN expiry day the position rolls (or exits) at this time, into the next expiry when the trend still agrees. Roll OFF (as live): the expiring position is closed at the EOD square time instead (15:15, capped 15:20 — DEF-147), so this time does not move that exit. Also the cutoff after which a NEW entry skips to the next expiry rather than buying same-day contracts." /></Field>
                <Field label="Min entry DTE (0 = off)"><input type="number" style={inputStyle} value={vetMinDte} onChange={(e) => setVetMinDte(Number(e.target.value))} title="Entries with fewer days to expiry than this bump to the NEXT expiry (diag dte_bumped_entries). Keeps a multi-day swing off contracts that expire under it." /></Field>
                <Field label="SL % of entry premium (0 = off)"><input type="number" step="0.5" style={inputStyle} value={vetSlPct} onChange={(e) => setVetSlPct(Number(e.target.value))} title="OPTIONAL overlay, off in the baseline. Close-based on the option premium at each timeframe close (a wick through does not exit). After an SL the same signal is NOT re-bought until the trend actually changes, unless you tick re-entry below." /></Field>
                <Field label="TP % of entry premium (0 = off)"><input type="number" step="0.5" style={inputStyle} value={vetTpPct} onChange={(e) => setVetTpPct(Number(e.target.value))} title="OPTIONAL overlay, off in the baseline. Same close-based evaluation as the SL." /></Field>
                <Field label="No entries after"><input type="text" style={inputStyle} value={vetEntryCutoff} onChange={(e) => setVetEntryCutoff(e.target.value)} title="No NEW entries whose decision candle closes at or after this time; an open position still runs and a FLIP after it is exit-only. Default 14:30 (Bible Edition 3.1, 13 Dec 2026); 15:30 disables. Live uses the same rule (Settings → VET → Entry Cutoff)." /></Field>
                                <Field label="Max daily MTM loss ₹ (0 = off)"><input type="number" style={inputStyle} value={vetDayCap} onChange={(e) => setVetDayCap(Number(e.target.value))} title="Per-SESSION loss limit in rupees at the configured lot count (NOT per lot). Checked at every timeframe close on realised P&L plus the open leg's mark; on breach the position is flattened at that bar and no further entry is taken that day. A TRIGGER, not a guarantee — evaluated at closes, so the realised loss overshoots the level by about one bar's move plus charges, exactly as a live MTM guard would. 0 = off." /></Field>
                <Field label="Max trades / day (0 = off)"><input type="number" style={inputStyle} value={vetMaxTrades} onChange={(e) => setVetMaxTrades(Number(e.target.value))} title="Entries per session including flips, rolls and resumes. Default 2 (Bible Edition 3.1, 13 Dec 2026): the opening entry plus one flip, a second flip exits and stays flat till the next session. 2020 – Dec 2026 at 10 lots: ₹111.3L / max DD ₹4.46L vs ₹129.2L / ₹7.19L uncapped; 3 or 4 do nothing for drawdown. 0 = unlimited." /></Field>
                <Field label="EOD square"><input type="text" style={inputStyle} value={vetExitTime} onChange={(e) => setVetExitTime(e.target.value)} disabled={!vetEodSquare && vetRollover /* ── VET_EXPIRY_EXIT_20261210 ── also the expiry-day exit when roll is off */} title="Square-off minute when EOD square is ticked. With Roll to next expiry OFF it is ALSO the expiry-day exit (capped 15:20), as live closes the expiring contract at its Exit Time — so it applies even when EOD square is unticked. The fill is the option print one minute before this time; entries inside the final timeframe window before it are blocked so no zero-duration trade is booked." /></Field>
              </div>
              <div style={{ display: "flex", gap: spacing.lg, marginBottom: spacing.md, flexWrap: "wrap", fontSize: 12, color: colors.text.secondary }}>
                <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }} title="OFF (default) = the swing system the source describes: a position is held across sessions until the trend flips, closes, or the contract must roll. ON converts it to an intraday system squared every day at the exit time — a fundamentally different strategy, not a risk setting.">
                  <input type="checkbox" checked={vetEodSquare} onChange={(e) => setVetEodSquare(e.target.checked)} /> EOD square (OFF = carry overnight)
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }} title="ON (default): on a held contract's expiry day the position rolls into the next expiry at the roll time when the trend still agrees. OFF: it simply exits and waits for the next signal edge.">
                  <input type="checkbox" checked={vetRollover} onChange={(e) => setVetRollover(e.target.checked)} /> Roll to next expiry
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }} title="ON (default): a position squared by the EOD overlay or by a failed roll is RE-ENTERED once the trend still holds (tagged VET·RESUME). OFF: the overlay silently converts the strategy into single-shot trades that never resume.">
                  <input type="checkbox" checked={vetReenterForced} onChange={(e) => setVetReenterForced(e.target.checked)} /> Re-enter after a forced exit
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }} title="OFF (default): after an SL or TP the SAME signal is blocked until the trend reading actually changes — re-buying the identical signal on the next bar is churn, not the strategy. ON re-enters immediately.">
                  <input type="checkbox" checked={vetReenterSltp} onChange={(e) => setVetReenterSltp(e.target.checked)} /> Re-enter after SL / TP
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }} title="ON (default): if the trend is ALREADY up or down on the first tradable bar, enter there. OFF: stay flat until a fresh transition occurs inside the date range — cleaner attribution, but it discards whatever move was already running.">
                  <input type="checkbox" checked={vetStartState} onChange={(e) => setVetStartState(e.target.checked)} /> Enter an already-open trend at range start
                </label>
                {/* ── VET_FLIP_GUARD_20261207 ── opening flip guard (TD-163) */}
                <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }} title="ON 09:25–11:00 by default (Bible Edition 3); OFF = the engine unguarded. ON: a flip signal on a bar that STARTS inside the window is ignored and the position held before it carries on; from the window's end the run follows the signal again (it may flip right then). Exits to flat are never held. An invalid window aborts the run. Read flip_guard_held_edges in the run diag. Study 7–8 Dec 2026 (2020–Aug 2026, 10 lots): 09:25–11:00 net ₹121.6L vs ₹92.5L off, max DD ₹4.7L vs ₹6.8L.">
                  <input type="checkbox" checked={vetFlipGuard} onChange={(e) => setVetFlipGuard(e.target.checked)} /> Opening flip guard
                  <input type="text" style={{ ...inputStyle, width: 64 }} value={vetFlipStart} disabled={!vetFlipGuard} onChange={(e) => setVetFlipStart(e.target.value)} />
                  to
                  <input type="text" style={{ ...inputStyle, width: 64 }} value={vetFlipEnd} disabled={!vetFlipGuard} onChange={(e) => setVetFlipEnd(e.target.value)} />
                </label>
              </div>
              {/* ── STOCK_SCREENER_UI_20260828 ── optional daily equity
                  screener gate. Blocks ENTRIES only; exits, rolls and EOD are
                  untouched. Stock underlyings only — the volume filters are
                  meaningless on an index. */}
              <div style={{ marginTop: spacing.md, paddingTop: spacing.md, borderTop: `1px solid ${colors.border.light}` }}>
                <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer", fontSize: 12, color: colors.text.secondary }} title="OFF (default). ON gates ENTRIES to days selected by a daily equity scan run on the PREVIOUS completed session — a position already open is still managed to its own exit. Ignored for index underlyings.">
                  <input type="checkbox" checked={vetScrOn} onChange={(e) => setVetScrOn(e.target.checked)} /> Daily screener gate (stock only)
                </label>
                {vetScrOn && (
                  <div style={{ display: "flex", gap: spacing.md, marginTop: spacing.md, flexWrap: "wrap" }}>
                    <Field label="EMA fast"><input type="number" style={inputStyle} value={vetScrEmaFast} onChange={(e) => setVetScrEmaFast(Number(e.target.value))} title="Daily EMA length. The scan needs EMA(fast) > EMA(slow) on the firing session." /></Field>
                    <Field label="EMA slow"><input type="number" style={inputStyle} value={vetScrEmaSlow} onChange={(e) => setVetScrEmaSlow(Number(e.target.value))} title="Daily EMA length. This is also the line that must CROSS the trend SMA." /></Field>
                    <Field label="Trend SMA"><input type="number" style={inputStyle} value={vetScrSmaTrend} onChange={(e) => setVetScrSmaTrend(Number(e.target.value))} title="Daily SMA the slow EMA must cross ABOVE. This is the longest lookback, so the run needs this many daily bars before the start date or it ABORTS rather than trading ungated." /></Field>
                    <Field label="Volume SMA"><input type="number" style={inputStyle} value={vetScrVolSma} onChange={(e) => setVetScrVolSma(Number(e.target.value))} title="Daily volume must exceed its own SMA of this length. A flat volume series never exceeds its own average, so this leg alone can silence the gate." /></Field>
                    <Field label="Min daily volume"><input type="number" style={inputStyle} value={vetScrMinVolume} onChange={(e) => setVetScrMinVolume(Number(e.target.value))} title="Absolute share-count floor. Designed to drop illiquid names from a full-universe scan — on a large cap it is always true and does nothing. NOTE it is a SHARE count, so a split or bonus inside the range shifts what it means." /></Field>
                    <Field label="Cross window (days)"><input type="number" style={inputStyle} value={vetScrWindow} onChange={(e) => setVetScrWindow(Number(e.target.value))} title="TRADING days kept open after a cross fires. 1 (default) reproduces the screener exactly: fire on the session that closes, trade the next one only. Larger values test how fast the edge decays." /></Field>
                  </div>
                )}
                {vetScrOn && (
                  <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                    Entries are permitted only on the {vetScrWindow} trading day{Number(vetScrWindow) === 1 ? "" : "s"} AFTER a session where all four hold: EMA{vetScrEmaFast} &gt; EMA{vetScrEmaSlow}, EMA{vetScrEmaSlow} CROSSED ABOVE SMA{vetScrSmaTrend}, volume &gt; SMA{vetScrVolSma}(volume), and volume &gt; {Number(vetScrMinVolume).toLocaleString("en-IN")}. The cross is an EVENT, not a state — a slow EMA sitting above the SMA for months fires ONCE. The firing session is never itself tradable, so no future bar can leak into the decision. Daily bars are aggregated from the 1m corpus, so volume will differ slightly from a live Chartink scan, which includes auction and block deals. Read screener_veto_entries in the run diag.
                  </div>
                )}
              </div>
              <div style={{ marginTop: 6, fontSize: 11, color: colors.text.tertiary }}>
                Regime = SMA{vetTrendLen} ± ATR{vetTrendLen}×{vetRangeLen}. A bar inside that channel reads FLAT; outside, the trend is up when the close is at or above the SMA and down below it. Long needs up-trend AND EMA{vetEma1} &gt; EMA{vetEma2}; short needs down-trend AND EMA{vetEma1} &lt; EMA{vetEma2}; a position CLOSES only when the trend is still intact but the EMAs have inverted. Three consequences worth knowing before reading results: a flat regime HOLDS the position rather than closing it, up can flip to down in a SINGLE bar with no flat step between, and signals fire on TRANSITIONS only — the same reading repeating never re-enters. {vetEodSquare ? `Positions are squared at ${vetExitTime} each day.` : "POSITIONS CARRY OVERNIGHT — the P&L includes weekend and holiday theta, and each night is exposed to gaps."} A contract is never held past its own expiry date. Read days_position_open in the run diag, not days_traded: on a swing system most sessions have no entry at all.
              </div>
            </div>
            /* ── VET_V1 END ── */
          )}
          {/* ── IC_V1 ── hidden for IC: lots are per leg and timing lives in
              the leg card (Entry/EOD) — neither is read by the IC config. The
              dual-side control that used to sit here went out with WICK_V1. */}
          {/* ── SHARED_EXEC_FIELDS BEGIN ── session + lots are read by
              buildConfig for V1/V3/V5/HA/HAS. IC (per-leg lots, entry/EOD in
              the leg card) and PST (own exit/cutoff + per-leg lots) are the
              ONLY strategies that don't. Historical note: these were once
              wrongly wrapped in isWick, and the hidden fields kept feeding
              stale localStorage values into every other config. */}
          {!isIC && !isIC3 && !isTSG && !isTMA && !isTMA2 && !isGC && !isVET && !isCBO && !isBRK && !isORB && !isSTFC && !isFVG && !isEMC && (   // ── STFC_OPT_20260913 ── ── FVG_V1_20260916 ── ── EMC_V1_20261011 ──
            <>
              <Field label="Session start"><input type="text" style={inputStyle} value={sessStart} onChange={(e) => setSessStart(e.target.value)} /></Field>
              <Field label="Session end"><input type="text" style={inputStyle} value={sessEnd} onChange={(e) => setSessEnd(e.target.value)} /></Field>
              <Field label="Lots"><input type="number" style={inputStyle} value={lots} onChange={(e) => setLots(e.target.value)} /></Field>
            </>
          )}
          {/* ── SHARED_EXEC_FIELDS END ── */}
          {/* ── LOT_COMP_20260924 / LOT_COMP_MAX_20260924 / LOT_COMP_EQ_20260924 ──
              Lot compounding: one sub-section for EVERY strategy, full width,
              below the strategy's own parameters so it is never mixed into
              them. Two modes — calendar step (blank step or lots = off) and
              equity-based (lots follow realised P&L ÷ capital per lot). */}
          <div style={{ gridColumn: "1 / -1", marginTop: 8, paddingTop: 10, borderTop: `1px solid ${colors.border.dark}` }}>
            <div style={{ ...tmaSecLabel, marginTop: 0 }}>Lot compounding <span style={{ textTransform: "none", letterSpacing: 0, fontWeight: 400 }}>· all strategies · {compMode === "equity" ? "equity-based sizing" : "blank = off"}</span></div>
            <div style={tmaSecRow}>
              <Field label="Mode">
                <select style={{ ...inputStyle, width: 150 }} value={compMode} onChange={(e) => setCompMode(e.target.value === "equity" ? "equity" : "calendar")}
                  title="Calendar step: add lots every N months. Equity-based: lots = floor(equity ÷ capital per lot), where equity = base lots × capital per lot + realised net so far.">
                  <option value="calendar">Calendar step</option>
                  <option value="equity">Equity-based</option>
                </select>
              </Field>
              {compMode === "equity" ? (
                <Field label="Capital per lot (₹)"><input type="number" min="0" step="1000" placeholder="e.g. 150000" style={{ ...inputStyle, width: 120 }} value={compCpl} onChange={(e) => setCompCpl(e.target.value)} title="Rupees of capital that fund ONE lot. Starting equity = base lots × this; lots are recomputed each day from realised net (trades closed before that day), min 1 lot. Blank = off." /></Field>
              ) : (
                <>
                  <Field label="Step (months)"><input type="number" min="0" step="1" placeholder="off" style={{ ...inputStyle, width: 90 }} value={compStep} onChange={(e) => setCompStep(e.target.value)} title="Add lots every N calendar months from Date from (anniversary-based). Blank = off." /></Field>
                  <Field label="Lots per step"><input type="number" min="0" step="1" placeholder="off" style={{ ...inputStyle, width: 90 }} value={compAdd} onChange={(e) => setCompAdd(e.target.value)} title="Lots added at each step. Every leg scales by the same ratio, rounded, min 1." /></Field>
                </>
              )}
              {/* ── LOT_COMP_DD_20260924 ── drawdown guard (both modes): when equity falls
                  this % below its peak, lots drop to BASE until a new equity high.
                  Calendar mode needs capital per lot too — it is the guard's denominator. */}
              {compMode !== "equity" && Number(compDd) > 0 && (
                <Field label="Capital per lot (₹)"><input type="number" min="0" step="1000" placeholder="for DD %" style={{ ...inputStyle, width: 120 }} value={compCpl} onChange={(e) => setCompCpl(e.target.value)} title="Only used by the DD guard in calendar mode: equity = base lots × this + realised net." /></Field>
              )}
              <Field label="Max DD (% of equity)"><input type="number" min="0" max="99" step="1" placeholder="off" style={{ ...inputStyle, width: 90 }} value={compDd} onChange={(e) => setCompDd(e.target.value)} title="Drawdown guard. When equity (base lots × capital per lot + realised net) is this % below its peak, lots drop to base until equity makes a new high. Blank = off." /></Field>
              {/* ── LOT_COMP_DD2_20260924 ── guard shape + release, shown once a DD % is set */}
              {Number(compDd) > 0 && (
                <Field label="On drawdown">
                  <select style={{ ...inputStyle, width: 160 }} value={compDdMode} onChange={(e) => setCompDdMode(e.target.value === "proportional" ? "proportional" : "hard")}
                    title="Hard drop: at the limit lots fall to base and stay there until released. Proportional: lots = rule × (1 − drawdown ÷ limit) every day — cut during the fall, restored as it shrinks, no latch.">
                    <option value="hard">Hard drop to base</option>
                    <option value="proportional">Proportional cut</option>
                  </select>
                </Field>
              )}
              {Number(compDd) > 0 && compDdMode !== "proportional" && (
                <Field label="Release when">
                  <select style={{ ...inputStyle, width: 170 }} value={compDdRel} onChange={(e) => setCompDdRel(e.target.value)}
                    title="When the hard drop ends. New high: equity above its previous peak. Half / quarter: that fraction of the drawdown (peak − trough) regained. The peak is not reset, so a renewed fall to the limit breaches again.">
                    <option value="100">New equity high</option>
                    <option value="50">Half the DD regained</option>
                    <option value="25">Quarter regained</option>
                  </select>
                </Field>
              )}
              <Field label="Max lots"><input type="number" min="0" step="1" placeholder="no cap" style={{ ...inputStyle, width: 90 }} value={compMax} onChange={(e) => setCompMax(e.target.value)} title="Ladder cap — the most lots the run will ever trade (maximum risk). Blank = no cap; a cap below the base lots is ignored." /></Field>
              {/* ── LOT_COMP_TAX_20260924 ── optional tax, withdrawn from equity each FY */}
              {(compMode === "equity" || Number(compDd) > 0) && (
                <Field label="Tax on profits (%)"><input type="number" min="0" max="99" step="0.1" placeholder="off" style={{ ...inputStyle, width: 90 }} value={compTax} onChange={(e) => setCompTax(e.target.value)} title="Each 1 April the previous FY's realised net is taxed at this rate and withdrawn from the equity that sizes lots (losses carry forward). 30 = top slab; 31.2 with cess. Trades and net P&L are unchanged — this changes sizing and is reported as a Tax card. Blank = off." /></Field>
              )}
              <Field label="₹ knobs">
                <select style={{ ...inputStyle, width: 150 }} value={compScaleRs ? "scale" : "fixed"} onChange={(e) => setCompScaleRs(e.target.value !== "fixed")}
                  title="Scale with lots: MTM SL/target/trail, ₹ loss caps and limits grow with the ratio (the strategy sized up). Keep fixed: same ₹ risk budget while lots grow.">
                  <option value="scale">Scale with lots</option>
                  <option value="fixed">Keep fixed ₹</option>
                </select>
              </Field>
            </div>
            <div style={{ fontSize: 11, color: colors.text.tertiary, lineHeight: 1.55 }}>
              {compPreview
                ? (compPreview.mode === "equity"
                  ? <>Equity sizing: start <b>{compPreview.base ?? "?"} lots</b> at ₹{fmtL(compPreview.cpl)}L per lot (₹{fmtL((compPreview.base || 0) * compPreview.cpl)}L); each day lots = ⌊equity ÷ capital per lot⌋, min 1{compPreview.max ? `, max ${compPreview.max}` : ""}; equity counts trades closed before that day (open positions excluded); new entries only; {compPreview.scaleRs ? "₹ knobs scale with the ratio" : "₹ knobs stay fixed"}{compPreview.ddLimit ? <>; <b>DD guard</b>: {compPreview.ddMode === "proportional" ? <>lots × (1 − drawdown ÷ {compPreview.ddLimit}%) every day, floored at base</> : <>below {compPreview.ddLimit}% of equity peak lots drop to base until {compPreview.ddRelease === 100 ? "a new high" : `${compPreview.ddRelease}% of the drawdown is regained`}</>}</> : null}{compPreview.taxPct ? <>; <b>tax {compPreview.taxPct}%</b> on each FY's profit withdrawn on 1 April (losses carried forward)</> : null}; runs serially (parallel workers ignored).</>
                  : <>Ladder: <b>{compPreview.base ?? "?"} → {compPreview.peak ?? "?"} lots</b> over this date range ({compPreview.tiers} step{compPreview.tiers === 1 ? "" : "s"}{compPreview.capped ? `, capped at ${compPreview.max}` : ""}); new entries only — open positions keep their entry lots; {compPreview.scaleRs ? "₹ knobs scale with the ratio" : "₹ knobs stay fixed"}{compPreview.ddLimit ? <>; <b>DD guard</b> (₹{fmtL(compPreview.cpl)}L/lot basis): {compPreview.ddMode === "proportional" ? <>lots × (1 − drawdown ÷ {compPreview.ddLimit}%) every day, floored at base</> : <>below {compPreview.ddLimit}% of equity peak lots drop to base until {compPreview.ddRelease === 100 ? "a new high" : `${compPreview.ddRelease}% of the drawdown is regained`}</>}</> : (Number(compDd) > 0 && !compPreview.cpl ? <>; DD guard needs capital per lot</> : null)}{compPreview.taxPct ? <>; <b>tax {compPreview.taxPct}%</b> on each FY's profit withdrawn on 1 April from the guard's equity</> : null}.</>)
                : <>Off — flat lots for the whole run. Set a step and lots per step (e.g. 3 months, +1 lot), or switch to equity-based sizing.</>}
            </div>
          </div>
        </div>
        {/* ── DATA_RECORDER_20261029 ── after the last full Dhan chain the corpus has spot
            plus only the contracts Trade Replay filled: a run past it is not a fair test. */}
        {coverage?.full_chain_to && dateTo && dateTo > coverage.full_chain_to && (
          <div role="status" style={{ marginTop: spacing.lg, padding: `${spacing.sm}px ${spacing.md}px`, borderRadius: 8,
                                      background: dataSource === "recorded" ? colors.bg.tertiary : colors.warningBg,
                                      color: dataSource === "recorded" ? colors.text.secondary : colors.warning, fontSize: 12, lineHeight: 1.5,
                                      display: "flex", gap: spacing.md, alignItems: "center", flexWrap: "wrap" }}>
            <span style={{ flex: "1 1 320px" }}>
              {dataSource === "recorded"
                ? <>One stretch: <b>Dhan data</b> up to {coverage.full_chain_to}, then <b>recorded (Kite) data</b> after it{coverage.recorded_from ? <> — full chain from <b>{coverage.recorded_from}</b>; days in between have no option chain</> : null}.  {/* ── DHAN_RECORDED_SPAN_20261212 ── */}
                    {(() => {   /* ── RECORDED_SKIP_PARTIAL_20261031 ── */
                      const sk = (coverage.partial_days || []).filter((d) => (!dateFrom || d >= dateFrom) && (!dateTo || d <= dateTo));
                      return sk.length ? <> Skipped (partly recorded): {sk.map((d) => d.slice(5)).join(", ")}.</> : null;
                    })()}</>
                : <>The Dhan option chain ends on <b>{coverage.full_chain_to}</b>. Later sessions need the recorder's data{coverage.seam_ok ? "" : " — run the seam check on Backtest → Backfill first"}.</>}
            </span>
            {/* ── RECORDED_SOURCE_20261031 ── */}
            {coverage.seam_ok && (
              <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer", color: colors.text.primary }}>
                <input type="checkbox" checked={dataSource === "recorded"} onChange={(e) => setDataSource(e.target.checked ? "recorded" : "dhan")} />
                Use recorded data
              </label>
            )}
            {dataSource !== "recorded" && (
              <button style={btn("secondary")} onClick={() => setDateTo(coverage.full_chain_to)}>
                End at {coverage.full_chain_to}
              </button>
            )}
          </div>
        )}
        <div style={{ marginTop: spacing.lg, display: "flex", gap: spacing.md, alignItems: "center" }}>
          <button style={btn("primary")} disabled={runRunning || !dateFrom || !dateTo} onClick={startRun}>
            {runRunning ? "Running…" : "Run backtest"}
          </button>
          {runRunning && (
            <button style={btn("danger")} onClick={cancelRun} disabled={runCancelling}>
              {runCancelling ? "Cancelling…" : "Cancel"}
            </button>
          )}
        </div>
        {runRunning && <ProgressBar pct={runStatus?.pct} label={runLabel} />}
        {runError && (
          <div style={{ marginTop: spacing.md, fontSize: 12, color: runError === "cancelled" ? colors.warning : colors.loss }}>
            {runError === "cancelled" ? "Backtest cancelled." : runError}
          </div>
        )}
      </Card>

      {/* ── RESULTS ── */}
      {s && (
        <>
          {/* ── RUN_PARAMS_DISPLAY BEGIN ── exactly which knobs produced these
              numbers. Sourced from the PERSISTED run config (or the just-sent
              override for a fresh run), NOT the form above — so it stays true
              even after the form is changed or another strategy is selected. */}
          {resultConfig && describeConfig(resultConfig).length > 0 && (
            <Card elevated style={{ padding: spacing.md, marginBottom: spacing.lg }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <span style={{ ...typography.label, color: colors.text.muted, marginRight: 4 }}>
                  Run parameters · <b style={{ color: colors.text.secondary }}>{resultStrategy}</b>
                  {runId ? <span style={{ ...typography.mono, fontSize: 10 }}> · {runId.slice(0, 8)}</span> : null}
                  {resultMeta ? <span> · {resultMeta.date_from} → {resultMeta.date_to}</span> : null}
                </span>
                {describeConfig(resultConfig).map(([k, v]) => (
                  <span key={k} style={{ fontSize: 11, padding: "3px 8px", borderRadius: 5,
                    background: colors.bg.secondary, border: `1px solid ${colors.border.light}`,
                    color: colors.text.secondary, whiteSpace: "nowrap" }}>
                    <b style={{ color: colors.text.primary }}>{k}:</b> {v}
                  </span>
                ))}
              </div>
            </Card>
          )}
          {/* ── RUN_PARAMS_DISPLAY END ── */}
          <div style={{ display: "flex", gap: 4, marginBottom: spacing.lg, background: colors.bg.secondary,
            padding: 4, borderRadius: 8, border: `1px solid ${colors.border.light}`, width: "fit-content", flexWrap: "wrap" }}>
            {RESULT_TABS.map(([k, label]) => (
              <button key={k} style={tabBtn(k)} onClick={() => setResultTab(k)}>{label}</button>
            ))}
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end", alignItems: "center", gap: spacing.md, marginBottom: spacing.sm }}>
            {csvMsg && (
              <span style={{ fontSize: 12, fontWeight: 600,
                color: csvMsg.kind === "ok" ? colors.profit : csvMsg.kind === "err" ? colors.loss : colors.text.muted }}>
                {csvMsg.text}
              </span>
            )}
            <button style={btn("default")} onClick={downloadCsv}>📄 Download CSV</button>
          </div>

          {/* SUMMARY */}
          {resultTab === "summary" && (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: spacing.md, marginBottom: spacing.lg }}>
                <Card elevated style={{ padding: spacing.lg }}>
                  <div style={{ ...typography.label, color: colors.text.muted }}>Gross P&L</div>
                  <div style={{ fontSize: 22, fontWeight: 700, ...typography.mono, ...pnlStyle(s.gross_pnl) }}>
                    {s.gross_pnl >= 0 ? "+" : ""}₹{Math.round(s.gross_pnl).toLocaleString("en-IN")}
                  </div>
                </Card>
                <Card elevated style={{ padding: spacing.lg }}>
                  <div style={{ ...typography.label, color: colors.text.muted }}>Charges</div>
                  <div style={{ fontSize: 22, fontWeight: 700, ...typography.mono, color: colors.loss }}>
                    −₹{Math.round(s.total_charges).toLocaleString("en-IN")}
                  </div>
                </Card>
                <Card elevated style={{ padding: spacing.lg }}>
                  <div style={{ ...typography.label, color: colors.text.muted }}>Net P&L</div>
                  <div style={{ fontSize: 22, fontWeight: 700, ...typography.mono, ...pnlStyle(s.net_pnl) }}>
                    {s.net_pnl >= 0 ? "+" : ""}₹{Math.round(s.net_pnl).toLocaleString("en-IN")}
                  </div>
                </Card>
                {/* ── LOT_COMP_TAX_20260924 ── tax withdrawn from equity per FY (compounding with tax on) */}
                {(() => {
                  const tx = fyTaxOf(trades, resultConfig, resultMeta?.date_to || dateTo);   // ── LOT_COMP_ECHO_20260930 ── the run's range, not the form's
                  if (!tx) return null;
                  const after = (s.net_pnl || 0) - tx.paid - tx.accrued;
                  const fyLine = tx.fys.map((f) => `${f.fy}: ${f.tax > 0 ? "₹" + Math.round(f.tax).toLocaleString("en-IN") : (f.taxable < 0 ? "loss c/f" : "—")}${f.settled ? "" : " (due)"}`).join("  ·  ");
                  return (
                    <Card elevated style={{ padding: spacing.lg }} title={fyLine}>
                      <div style={{ ...typography.label, color: colors.text.muted }}>Tax {tx.ratePct}% · net after tax</div>
                      <div style={{ fontSize: 22, fontWeight: 700, ...typography.mono, ...pnlStyle(after) }}>
                        {after >= 0 ? "+" : ""}₹{Math.round(after).toLocaleString("en-IN")}
                      </div>
                      <div style={{ fontSize: 10, color: colors.text.muted, marginTop: 2 }}>
                        withdrawn ₹{Math.round(tx.paid).toLocaleString("en-IN")} over {tx.fys.filter((f) => f.settled).length} FY{tx.accrued > 0 ? ` · due ₹${Math.round(tx.accrued).toLocaleString("en-IN")} for the open FY` : ""}
                      </div>
                    </Card>
                  );
                })()}
                <Card elevated style={{ padding: spacing.lg }}>
                  <div style={{ ...typography.label, color: colors.text.muted }}>Win rate</div>
                  <div style={{ fontSize: 22, fontWeight: 700, color: s.win_rate >= 50 ? colors.profit : colors.loss }}>
                    {s.win_rate.toFixed(1)}%
                  </div>
                  <div style={{ fontSize: 11, color: colors.text.tertiary, marginTop: 3 }}>{s.wins}W / {s.losses}L</div>
                </Card>
                <Card elevated style={{ padding: spacing.lg }}>
                  <div style={{ ...typography.label, color: colors.text.muted }}>Trades</div>
                  <div style={{ fontSize: 22, fontWeight: 700 }}>{s.total_trades}</div>
                  <div style={{ fontSize: 11, color: colors.text.tertiary, marginTop: 3 }}>{s.ambiguous_fills} ambiguous</div>
                </Card>
                <Card elevated style={{ padding: spacing.lg }}>
                  <div style={{ ...typography.label, color: colors.text.muted }}>Max DD (net)</div>
                  <div style={{ fontSize: 22, fontWeight: 700, ...typography.mono, color: colors.loss }}>
                    ₹{Math.round(s.max_drawdown).toLocaleString("en-IN")}
                  </div>
                </Card>
              </div>

              <Card>
                <div style={{ overflowX: "auto" }}>
                  <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
                    <thead style={{ background: colors.bg.tertiary }}>
                      <tr>
                        {/* ── TRADE_REPLAY_20260928 ── replay column */}
                        <th style={{ padding: "9px 4px 9px 8px", borderBottom: `2px solid ${colors.border.light}`, width: 34 }} title="Trade replay" />
                        {(resultIsHedge
                          ? ["Signal", "Hedge", "Entry", "Hedge ₹", "Hedge SL", "Exit", "Exit ₹", "Lots", "Reason", "Gross", "Charges", "Net", "Amb"]   // ── LOT_COMP_EQ_20260924 ── Lots
                          : ["Symbol", "Cond", "Entry", "Entry ₹", "SL", "TP", "Exit", "Exit ₹", "Lots", "Reason", "Gross", "Charges", "Net", "Amb"]
                        ).map((h) => (
                          <th key={h} style={{ padding: "9px 8px", textAlign: "left", ...typography.label, color: colors.text.muted, borderBottom: `2px solid ${colors.border.light}`, whiteSpace: "nowrap" }}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {cappedTrades.map((t, i) => (
                        <tr key={i} style={{ background: i % 2 ? colors.bg.secondary : colors.bg.primary, borderTop: `1px solid ${colors.border.dark}` }}>
                          {/* ── TRADE_REPLAY_20260928 ── open the replay for this row's trade group */}
                          <td style={{ padding: "4px 4px 4px 8px" }}>
                            {t.id != null && runId ? (
                              <button type="button" onClick={() => setReplayTradeId(t.id)} title="Replay this trade"
                                aria-label={`Replay trade ${t.id}`}
                                style={{ width: 24, height: 22, borderRadius: 5, border: `1px solid ${colors.border.light}`,
                                         background: "transparent", color: colors.primary, cursor: "pointer",
                                         fontSize: 10, lineHeight: "20px", padding: 0 }}>▶</button>
                            ) : null}
                          </td>
                          {resultIsHedge && (
                            <td style={{ padding: "8px", ...typography.mono, fontSize: 11, color: colors.text.secondary, whiteSpace: "nowrap" }}>
                              {t.signal_symbol}
                              <span style={{ fontSize: 9, color: colors.text.muted, marginLeft: 4 }}>{t.signal_side}</span>
                            </td>
                          )}
                          <td style={{ padding: "8px", ...typography.mono, fontWeight: 600, whiteSpace: "nowrap" }}>{t.tradingsymbol}</td>
                          {!resultIsHedge && (
                            /* HA_COND_FILTER: condition badge (C1/C2/C3); blank for non-HA */
                            <td style={{ padding: "8px", ...typography.mono, fontSize: 11, color: colors.text.secondary, whiteSpace: "nowrap" }}>
                              {t.condition ? t.condition.replace("COND", "C") : ""}
                            </td>
                          )}
                          <td style={{ padding: "8px", ...typography.mono, fontSize: 11, color: colors.text.tertiary, whiteSpace: "nowrap" }}>{fmtTs(t.entry_ts)}</td>
                          <td style={{ padding: "8px", ...typography.mono, textAlign: "right" }}>{t.entry_price?.toFixed(2)}</td>
                          <td style={{ padding: "8px", ...typography.mono, textAlign: "right", color: colors.loss }}>{t.sl?.toFixed(2)}</td>
                          {!resultIsHedge && (
                            <td style={{ padding: "8px", ...typography.mono, textAlign: "right", color: colors.profit }}>{t.tp?.toFixed(2)}</td>
                          )}
                          <td style={{ padding: "8px", ...typography.mono, fontSize: 11, color: colors.text.tertiary, whiteSpace: "nowrap" }}>{fmtTs(t.exit_ts)}</td>
                          <td style={{ padding: "8px", ...typography.mono, textAlign: "right" }}>{t.exit_price?.toFixed(2)}</td>
                          {/* ── LOT_COMP_EQ_20260924 ── lots traded on THIS row (qty ÷ lot size;
                              raw qty with a q suffix when the lot size is unknown) */}
                          <td style={{ padding: "8px", ...typography.mono, textAlign: "right", color: colors.text.secondary }} title={`qty ${t.qty ?? "—"}`}>
                            {(() => {
                              const q = Number(t.qty) || 0;
                              if (!q) return "—";
                              const ls = lotSizeOf(resultConfig, resultStrategy, resultConfig?.underlying);
                              return ls && q % ls === 0 ? `${q / ls}L` : `${q}q`;
                            })()}
                          </td>
                          <td style={{ padding: "8px" }}>
                            {/* ── IC_V2 ── neutral exits are not losses. NEXT_OPEN(_MTC)
                                is V2's NORMAL close, MTC_COST is a scratch, EOR is
                                range-end. The old two-way test sent all of them to
                                lossBg, so a PROFITABLE condor run rendered entirely
                                red — a real misread risk when scanning the table. */}
                            {(() => {
                              const R = t.exit_reason;
                              const good = R === "TP" || R === "SIG_TP";
                              const neutral = R === "EOD" || R === "EOD_MTC" || R === "EOR"
                                || R === "NEXT_OPEN" || R === "NEXT_OPEN_MTC" || R === "MTC_COST" || R === "HEDGE_FLAT";   // ── IC2_HEDGE_FLAT_20261117 ──
                              return (
                                <span style={{ padding: "2px 6px", borderRadius: 4, fontSize: 11, fontWeight: 600,
                                  background: good ? colors.successBg : neutral ? colors.warningBg : colors.lossBg,
                                  color: good ? colors.success : neutral ? colors.warning : colors.loss }}>
                                  {R}
                                </span>
                              );
                            })()}
                          </td>
                          <td style={{ padding: "8px", ...typography.mono, textAlign: "right", ...pnlStyle(t.pnl) }}>{Math.round(t.pnl).toLocaleString("en-IN")}</td>
                          <td style={{ padding: "8px", ...typography.mono, textAlign: "right", color: colors.loss }}>−{Math.round(t.charges).toLocaleString("en-IN")}</td>
                          <td style={{ padding: "8px", ...typography.mono, textAlign: "right", fontWeight: 700, ...pnlStyle(t.net_pnl) }}>{Math.round(netOf(t)).toLocaleString("en-IN")}</td>
                          <td style={{ padding: "8px", textAlign: "center" }}>{t.ambiguous_fill ? "⚠️" : ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {sortedTrades.length > TABLE_CAP && (
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between",
                    gap: spacing.md, padding: "10px 12px", borderTop: `1px solid ${colors.border.dark}`,
                    fontSize: 12, color: colors.text.muted }}>
                    <span>
                      Showing <b style={{ color: colors.text.secondary }}>{cappedTrades.length.toLocaleString("en-IN")}</b>
                      {" "}of {sortedTrades.length.toLocaleString("en-IN")} trades
                      {!showAllRows && " (most recent first)"}
                      {" · analytics & CSV use all trades"}
                    </span>
                    <button style={btn("default")} onClick={() => setShowAllRows((v) => !v)}>
                      {showAllRows ? `Show first ${TABLE_CAP}` : "Show all (may be slow)"}
                    </button>
                  </div>
                )}
              </Card>
            </>
          )}

          {/* ── TRADE_REPLAY_20260928 ── full-screen replay (fixed overlay; survives tab switches) */}
          {replayTradeId != null && runId && (
            <TradeReplay runId={runId} tradeId={replayTradeId} onClose={() => setReplayTradeId(null)} />
          )}

          {/* EQUITY */}
          {resultTab === "equity" && (
            <Card elevated innerRef={containerRef} style={{ padding: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <span style={{ fontSize: 14, fontWeight: 600 }}>Equity Curve</span>
                {metrics && (
                  <span style={{ fontSize: 12, ...pnlStyle(metrics.totalPnL), fontWeight: 700 }}>
                    End: {metrics.totalPnL >= 0 ? "+" : ""}{fmtInr(metrics.totalPnL)}
                  </span>
                )}
              </div>
              {metrics ? <EquityCurve data={metrics.equityCurve} width={chartWidth} height={260} />
                : <div style={{ color: colors.text.muted, fontSize: 13, textAlign: "center", padding: "60px 0" }}>No closed trades to chart</div>}
            </Card>
          )}

          {/* BREAKDOWN */}
          {resultTab === "breakdown" && (
            metrics ? (
              <>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
                <BreakdownPanel title="Sessions to Expiry (DTE)" items={metrics.dteBreakdown} maxTrades={maxBdTrades} maxPnL={maxBdPnL} />   {/* ── BT_DTE_BREAKDOWN_20260911 ── was Day of Week */}
                <BreakdownPanel title="Instruments" items={metrics.instrBreakdown} maxTrades={maxBdTrades} maxPnL={maxBdPnL} />
                <BreakdownPanel title="CE vs PE" items={metrics.sideBreakdown} maxTrades={maxBdTrades} maxPnL={maxBdPnL} />
              </div>
              {/* ── EXPIRY_SEGMENT ── day-level comparison; hides itself when
                  trades carry no expiry (classification: entry date equals the
                  traded contract's own expiry — era-agnostic across the
                  Thursday→Tuesday regime change). */}
              {metrics.expirySegment && metrics.expirySegment.length > 0 && (
                <Card elevated style={{ padding: 20, marginTop: 12 }}>
                  <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 4 }}>Expiry vs Non-Expiry (day level)</div>
                  <div style={{ fontSize: 11, color: colors.text.muted, marginBottom: 12 }}>A day counts as "expiry day" when the traded contract expires that day — regime-proof (Thu era &amp; Tue era both classified correctly).</div>
                  <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                    <thead><tr>
                      {["Segment", "Days", "Day win %", "Net P&L", "Avg / day", "Avg win day", "Avg loss day", "MTM_SL days", "IV_SL days", "Best day", "Worst day"].map((h) => (
                        <th key={h} style={{ padding: "6px 8px", textAlign: h === "Segment" ? "left" : "right", fontSize: 10, color: colors.text.muted, textTransform: "uppercase", letterSpacing: 0.4, borderBottom: `1px solid ${colors.border}` }}>{h}</th>
                      ))}
                    </tr></thead>
                    <tbody>
                      {metrics.expirySegment.map((s) => (
                        <tr key={s.name}>
                          <td style={{ padding: "7px 8px", fontWeight: 700 }}>{s.name}</td>
                          <td style={{ padding: "7px 8px", textAlign: "right" }}>{s.days}</td>
                          <td style={{ padding: "7px 8px", textAlign: "right", color: s.dayWinRate >= 50 ? colors.profit : colors.loss }}>{s.dayWinRate.toFixed(1)}%</td>
                          <td style={{ padding: "7px 8px", textAlign: "right", fontWeight: 700, color: s.net >= 0 ? colors.profit : colors.loss }}>{fmtInr(s.net)}</td>
                          <td style={{ padding: "7px 8px", textAlign: "right", color: s.avgDay >= 0 ? colors.profit : colors.loss }}>{fmtInr(s.avgDay)}</td>
                          <td style={{ padding: "7px 8px", textAlign: "right", color: colors.profit }}>{fmtInr(s.avgWinDay)}</td>
                          <td style={{ padding: "7px 8px", textAlign: "right", color: colors.loss }}>{fmtInr(s.avgLossDay)}</td>
                          <td style={{ padding: "7px 8px", textAlign: "right" }}>{s.mtmSlDays} ({s.days ? Math.round((100 * s.mtmSlDays) / s.days) : 0}%)</td>
                          <td style={{ padding: "7px 8px", textAlign: "right" }}>{s.ivSlDays} ({s.days ? Math.round((100 * s.ivSlDays) / s.days) : 0}%)</td>
                          <td style={{ padding: "7px 8px", textAlign: "right", color: colors.profit }}>{fmtInr(s.bestDay)}</td>
                          <td style={{ padding: "7px 8px", textAlign: "right", color: colors.loss }}>{fmtInr(s.worstDay)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </Card>
              )}
              </>
            ) : <Card elevated style={{ padding: "60px 0", textAlign: "center", color: colors.text.muted, fontSize: 13 }}>No closed trades to analyse</Card>
          )}

          {/* DAILY / WEEKLY / MONTHLY */}
          {(resultTab === "daily" || resultTab === "weekly" || resultTab === "monthly" || resultTab === "yearly") && (
            <Card elevated style={{ padding: 20 }}>
              <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 16, textTransform: "capitalize" }}>{resultTab} P&L</div>
              <PeriodGrid data={metrics ? metrics[resultTab] : []} unit={{ daily: "days", weekly: "weeks", monthly: "months", yearly: "years" }[resultTab]} />   {/* ── RUN_FAVOURITES_20260830 ── */}
            </Card>
          )}

          {/* ── ADVANCED KPIs ── */}
          {resultTab === "advanced" && (
            metrics ? (
              <>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: spacing.md, marginBottom: spacing.lg }}>
                  <KpiTile label="Profit Factor"
                    value={metrics.profitFactor === Infinity ? "∞" : metrics.profitFactor.toFixed(2)}
                    good={metrics.profitFactor >= 1.5} bad={metrics.profitFactor < 1}
                    sub="gross profit ÷ gross loss" />
                  <KpiTile label="Expectancy / trade"
                    value={`${metrics.expectancy >= 0 ? "+" : ""}${fmtInr(metrics.expectancy)}`}
                    good={metrics.expectancy > 0} bad={metrics.expectancy < 0}
                    sub="avg net P&L per trade" />
                  <KpiTile label="Return ÷ Max DD"
                    value={metrics.returnToDD === Infinity ? "∞" : metrics.returnToDD.toFixed(2)}
                    good={metrics.returnToDD >= 2} bad={metrics.returnToDD < 1}
                    sub="net P&L ÷ max drawdown" />
                  <KpiTile label="Win / Loss size"
                    value={metrics.winLossRatio === Infinity ? "∞" : metrics.winLossRatio.toFixed(2)}
                    good={metrics.winLossRatio >= 1} bad={metrics.winLossRatio < 1}
                    sub={`avg win ${fmtInr(metrics.avgWinX)} / avg loss ${fmtInr(Math.abs(metrics.avgLossX))}`} />
                  <KpiTile label="Max win streak" value={`${metrics.bestWinStreak}`} good={metrics.bestWinStreak > 0}
                    sub="longest consecutive wins" />
                  <KpiTile label="Max loss streak" value={`${metrics.bestLossStreak}`} bad={metrics.bestLossStreak >= 4}
                    sub="longest consecutive losses" />
                  <KpiTile label="Largest win" value={`+${fmtInr(metrics.largestWin)}`} good
                    sub="best single trade (net)" />
                  <KpiTile label="Largest loss" value={`-${fmtInr(Math.abs(metrics.largestLoss))}`} bad
                    sub="worst single trade (net)" />
                </div>
                <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg }}>
                  <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>Holding time</div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: spacing.md }}>
                    <MiniStat label="Avg hold" value={fmtHold(metrics.avgHold)} />
                    <MiniStat label="Median hold" value={fmtHold(metrics.medHold)} />
                    <MiniStat label="Avg hold (wins)" value={fmtHold(metrics.avgHoldWin)} color={colors.profit} />
                    <MiniStat label="Avg hold (losses)" value={fmtHold(metrics.avgHoldLoss)} color={colors.loss} />
                  </div>
                </Card>
                <MetricsExplainer />
              </>
            ) : <Card elevated style={{ padding: "60px 0", textAlign: "center", color: colors.text.muted, fontSize: 13 }}>No closed trades to analyse</Card>
          )}

          {/* ── TIME OF DAY ── */}
          {resultTab === "timeofday" && (
            <>
              <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg }}>
                <div style={{ display: "flex", alignItems: "flex-end", gap: spacing.md, flexWrap: "wrap" }}>
                  <Field label="Entry from (IST)"><input type="time" style={inputStyle} value={todStart} onChange={(e) => setTodStart(e.target.value)} /></Field>
                  <Field label="Entry to (IST)"><input type="time" style={inputStyle} value={todEnd} onChange={(e) => setTodEnd(e.target.value)} /></Field>
                  <button style={btn("default")} onClick={() => { setTodStart("09:15"); setTodEnd("15:30"); }}>Reset</button>
                  <div style={{ marginLeft: "auto", fontSize: 12, color: colors.text.muted }}>
                    Showing <b>{todTrades.filter((t) => t.exit_price != null).length}</b> of {trades.filter((t) => t.exit_price != null).length} trades · filters EVERY tab by entry time
                  </div>
                </div>
                {metrics && (
                  <div style={{ marginTop: spacing.md, display: "flex", gap: spacing.lg, flexWrap: "wrap", fontSize: 13 }}>
                    <span>Net P&L in window: <b style={{ ...pnlStyle(metrics.totalPnL) }}>{metrics.totalPnL >= 0 ? "+" : ""}{fmtInr(metrics.totalPnL)}</b></span>
                    <span>Win rate: <b>{metrics.winRate.toFixed(1)}%</b></span>
                    <span>Expectancy: <b>{metrics.expectancy >= 0 ? "+" : ""}{fmtInr(metrics.expectancy)}</b>/trade</span>
                  </div>
                )}
              </Card>
              <Card elevated style={{ padding: spacing.lg }}>
                <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>Net P&L by entry hour (IST)</div>
                {hourly.length ? <HourBars data={hourly} /> :
                  <div style={{ color: colors.text.muted, fontSize: 13, textAlign: "center", padding: "30px 0" }}>No trades in this window</div>}
              </Card>
            </>
          )}

          {/* ── EXIT REASONS ── */}
          {resultTab === "exits" && (
            metrics ? (
              <Card elevated style={{ padding: spacing.lg }}>
                <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>P&L by exit reason</div>
                <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
                  <thead style={{ background: colors.bg.tertiary }}>
                    <tr>
                      {["Reason", "Trades", "Win rate", "Net P&L", "Avg / trade"].map((h) => (
                        <th key={h} style={{ padding: "9px 10px", textAlign: h === "Reason" ? "left" : "right", ...typography.label, color: colors.text.muted, borderBottom: `2px solid ${colors.border.light}` }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.exitReasons.map((r, i) => {
                      const wr = r.trades ? (r.wins / r.trades) * 100 : 0;
                      return (
                        <tr key={i} style={{ borderTop: `1px solid ${colors.border.dark}` }}>
                          <td style={{ padding: "9px 10px", fontWeight: 600 }}>
                            {/* ── IC_V2 ── same neutral-exit palette as the Summary
                                table badge; keep the two in sync. */}
                            {(() => {
                              const R = r.reason;
                              const good = R === "TP" || R === "SIG_TP";
                              const neutral = R === "EOD" || R === "EOD_MTC" || R === "EOR"
                                || R === "NEXT_OPEN" || R === "NEXT_OPEN_MTC" || R === "MTC_COST" || R === "HEDGE_FLAT";   // ── IC2_HEDGE_FLAT_20261117 ──
                              return (
                                <span style={{ padding: "2px 8px", borderRadius: 4, fontSize: 11, fontWeight: 700,
                                  background: good ? colors.successBg : neutral ? colors.warningBg : colors.lossBg,
                                  color: good ? colors.success : neutral ? colors.warning : colors.loss }}>
                                  {R}
                                </span>
                              );
                            })()}
                          </td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono }}>{r.trades}</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, color: wr >= 50 ? colors.profit : colors.loss }}>{wr.toFixed(0)}%</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, ...pnlStyle(r.pnl) }}>{r.pnl >= 0 ? "+" : ""}{fmtInr(r.pnl)}</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, ...pnlStyle(r.pnl / (r.trades || 1)) }}>{fmtInr(r.pnl / (r.trades || 1))}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <div style={{ marginTop: spacing.md, fontSize: 11, color: colors.text.tertiary }}>
                  For SCALP V5: compare EMA_EXIT vs TP vs SL net — if EMA_EXIT is net-negative while TP carries the strategy, the exit may be cutting winners early.
                </div>
              </Card>
            ) : <Card elevated style={{ padding: "60px 0", textAlign: "center", color: colors.text.muted, fontSize: 13 }}>No closed trades to analyse</Card>
          )}

          {/* ── HA_COND_FILTER BEGIN ── ENTRY CONDITIONS tab (HA_V1 / HA_SELL) ── */}
          {resultTab === "conditions" && (
            metrics && metrics.entryConditions?.length ? (
              <Card elevated style={{ padding: spacing.lg }}>
                <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>P&L by entry condition</div>
                <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
                  <thead style={{ background: colors.bg.tertiary }}>
                    <tr>
                      {["Condition", "Trades", "Win rate", "Net P&L", "Avg / trade"].map((h) => (
                        <th key={h} style={{ padding: "9px 10px", textAlign: h === "Condition" ? "left" : "right", ...typography.label, color: colors.text.muted, borderBottom: `2px solid ${colors.border.light}` }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.entryConditions.map((r, i) => {
                      const wr = r.trades ? (r.wins / r.trades) * 100 : 0;
                      return (
                        <tr key={i} style={{ borderTop: `1px solid ${colors.border.dark}` }}>
                          <td style={{ padding: "9px 10px", fontWeight: 600 }}>
                            <span style={{ padding: "2px 8px", borderRadius: 4, fontSize: 11, fontWeight: 700,
                              background: r.pnl >= 0 ? colors.successBg : colors.lossBg,
                              color: r.pnl >= 0 ? colors.success : colors.loss }}>
                              {r.reason}
                            </span>
                          </td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono }}>{r.trades}</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, color: wr >= 50 ? colors.profit : colors.loss }}>{wr.toFixed(0)}%</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, ...pnlStyle(r.pnl) }}>{r.pnl >= 0 ? "+" : ""}{fmtInr(r.pnl)}</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, ...pnlStyle(r.pnl / (r.trades || 1)) }}>{fmtInr(r.pnl / (r.trades || 1))}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <div style={{ marginTop: spacing.md, fontSize: 11, color: colors.text.tertiary }}>
                  HA only. This breaks down the CURRENT run's trades by the condition that fired them — useful for a first read, but note the interaction effect: with all conditions enabled, one condition's trade can occupy the single global slot and block another's. For a clean per-condition comparison, run each condition in isolation via the chips (the Queue makes this a one-click batch) and compare in Compare Runs.
                </div>
              </Card>
            ) : <Card elevated style={{ padding: "60px 0", textAlign: "center", color: colors.text.muted, fontSize: 13 }}>No entry-condition data — this tab applies to HA_V1 runs</Card>
          )}
          {/* ── HA_COND_FILTER END ── */}
</>
      )}

      </>
      )}
    </div>
  );
}

export function fmtTs(epoch) {
  if (!epoch) return "—";
  const d = new Date(epoch * 1000);
  return d.toLocaleString("en-IN", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
}

// IST HH:MM of an epoch (fixed +5:30), for the time-of-day filter + hourly buckets.
function istHM(epoch) {
  if (!epoch) return "00:00";
  const d = new Date((epoch + 5.5 * 3600) * 1000);
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}
function fmtHold(secs) {
  if (!secs) return "—";
  const s = Math.round(secs);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60), rs = s % 60;
  if (m < 60) return rs ? `${m}m ${rs}s` : `${m}m`;
  const h = Math.floor(m / 60), rm = m % 60;
  return `${h}h ${rm}m`;
}
// ── THEME_PHASE2B_20260831 ── boxShadow rgba(0,0,0,x) → var(--c-shadow) (2)
