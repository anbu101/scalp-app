/*
 * Analytics.jsx  —  Comprehensive Trading Analytics
 * Path: src/pages/Analytics.jsx
 *
 * Changes v2:
 *  1. Multi-strategy filter: All / SCALP_V1 / BB_V1 / BB_V2 / HA_V1 (multi-select chips)
 *  2. Entry Time + Exit Time columns added to trade table
 *  3. SHORT trade P&L handled via trade_direction field (SCALP sells options)
 *  4. Open LIVE trades tracked live with unrealised P&L via LTPStore snapshot
 *
 * Changes v3:
 *  5. Open Live Trades rendered as direction-aware position-track CARDS
 *     (≤6 open) with a table fallback above that. See OpenTradesPanel block.
 *  6. DIRECTION IS PER-STRATEGY and now has a SINGLE SOURCE OF TRUTH:
 *     `isShortTrade()` is the one predicate used by P&L math AND the cards.
 *     SCALP_V1 / PST_SELL sell (SHORT); BB_V1 / BB_V2 / HA_V1 buy (LONG).
 *     Both computePnl and computeUnrealisedPnl route through it, so a missing
 *     trade_direction on a SCALP trade can no longer invert the live P&L sign.
 *
 * Changes v4 (IC condor grouping; IC_SPLIT 2026-08-04 → both IC_V1 + IC_V2):
 *  7. Each IC instance persists ONE trades row PER LEG (4 legs: 2 short body + 2 wings),
 *     all sharing a `group_id` minted at entry, each tagged with `trade_class`
 *     (=leg_id L1..L4). This view collapses the four legs into a single
 *     CONDOR. Non-IC strategies are completely untouched.
 *  8. LEGS CLOSE AT DIFFERENT TIMES. A short can SL out mid-session while its
 *     wing and the other short ride to EOD, so ONE condor can hold OPEN and
 *     CLOSED legs at once. The condor therefore:
 *       - appears in the OPEN panel whenever ANY leg is still open (with its
 *         realized legs already banked into the displayed P&L), AND
 *       - contributes each closed leg's realized P&L to the closed-side
 *         metrics / equity curve as those legs close.
 *     A fully-closed condor shows only in the Closed section as one
 *     expandable row. Grouping is keyed strictly on group_id — never on
 *     timestamp proximity — so legs are never mis-merged.
 */

import { useEffect, useState, useRef, useCallback, useMemo, createContext, useContext } from "react";   // ── TRADE_REPLAY_LIVE_20261017 ── context
import SlippagePanel from "../components/analytics/SlippagePanel";   // ── SLIP_VIEW_20261031 ──
import TrustPanel from "../components/analytics/TrustPanel";         // ── TRUST_VIEW_20261217 ──
import GapRiskPanel from "../components/analytics/GapRiskPanel";     // ── GAP_RISK_20261218 ──
import StatementPanel from "../components/analytics/StatementPanel"; // ── STATEMENT_20261224 ──
import { getApiBase } from "../api/base";
import { useMarketData } from "../context/MarketDataContext"; // ── INDEX_BADGES_20260827 ──
import MarketBadge from "../components/MarketBadge";            // ── INDEX_BADGES_20260827 ──
import { EmptyState }  from "../components/LoadingStates";
import { useToast }    from "../components/ToastNotifications";
import { exportToCSV, generateFilename } from "../utils/export";
import { useEntitlements } from "../hooks/useEntitlements";
import { useIsMobile } from "../hooks/useIsMobile";   // ── STATEMENT_20261224 ──
import { stratName } from "../strategies/displayNames";   // ── UI_MASK ──
import { colors as T, alpha } from "../tokens";   // ── THEME_PHASE2B_20260831 ──
import TradeReplay from "../components/replay/TradeReplay";   // ── TRADE_REPLAY_LIVE_20261017 ──
import { useStrategyVisibility, splitOthers } from "../hooks/useStrategyVisibility";   // ── OFF_HIDDEN_20261117 ── (TD-009)

/* ── TRADE_REPLAY_LIVE_20261017 ── ▶ Trade replay, ADMIN ONLY.
   The page root provides { open(key) } only when the licence read has
   confirmed an admin ui_level (fail-CLOSED); every ReplayButton renders
   nothing otherwise. The route is behind the backend admin wall too. */
const ReplayCtx = createContext(null);
const replayRowKey = (t) => String(t.trade_id ?? `${t.entry_time}_${t.symbol || t.tradingsymbol}`);
function ReplayButton({ t, style }) {
  const ctx = useContext(ReplayCtx);
  if (!ctx || !t) return null;
  return (
    <button type="button" title="Replay this trade" aria-label={`Replay trade ${t.symbol || t.tradingsymbol || ""}`}
      onClick={(e) => { e.stopPropagation(); ctx.open(replayRowKey(t)); }}
      style={{ width: 24, height: 22, borderRadius: 5, border: `1px solid ${T.border.light}`, background: "transparent",
               color: T.primary, cursor: "pointer", fontSize: 10, lineHeight: "20px", padding: 0, flexShrink: 0,
               verticalAlign: "middle", ...style }}>▶</button>
  );
}

/* ─────────────────────────────────────────────────────────────
   Design Tokens
───────────────────────────────────────────────────────────── */
// ── THEME_PHASE2B_20260831 ── surfaces/text/semantic colours derived from the shared
// theme tokens; teal/violet/cyan/indigo are strategy accents and stay fixed.
const C = {
  bg:        T.bg.primary,
  page:      T.bg.page,     // ── THEME_KOLAM_P2_20260906 ── root canvas only; bg keeps row striping
  bgCard:    T.bg.secondary,
  bgSurface: T.bg.tertiary,
  border:    T.border.light,
  borderDim: T.border.dark,
  text:      T.text.primary,
  textSec:   T.text.tertiary,
  textMuted: T.text.muted,
  green:     T.profit,
  greenBg:   T.profitBg,
  red:       T.loss,
  redBg:     T.lossBg,
  amber:     T.warning,
  amberBg:   T.warningBg,
  blue:      T.primary,
  blueBg:    T.primaryBg,
  teal:      "#14b8a6",
  violet:    "#8b5cf6",
  cyan:      "#06b6d4",
  indigo:    "#6366f1",
};

const MONO = "'JetBrains Mono','Fira Code',monospace";
const FONT = "var(--c-font-ui)";   // ── THEME_KOLAM_P2_20260906 ──

const DAY_NAMES = ["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"];

/* ─────────────────────────────────────────────────────────────
   Strategy definitions
───────────────────────────────────────────────────────────── */
const STRATEGIES = [
  { id: "SCALP_V1", label: "Scalp V1",  color: C.cyan,   desc: "Option Selling · BANKNIFTY" },
  { id: "SCALP_V3", label: "Scalp V3",  color: C.green,  desc: "Buy-hedge test · signal CE/PE → buy opposite" },
  { id: "SCALP_V5", label: "Scalp V5",  color: "#06b6d4", desc: "Option buying · 3m · time-boxed (1-candle hold)" },
  { id: "IC_V1",    label: "IC V1",     color: "#14b8a6", desc: "Iron Condor V1 · NIFTY weekly · 4 legs grouped · EOD square-off" },   // ── IC_SPLIT ──
  { id: "IC_V2",    label: "IC V2",     color: C.indigo, desc: "Iron Condor V2 · NIFTY weekly · 4 legs grouped (MTC exits, overnight carry, adjustments)" },   // ── IC_SPLIT ──
  { id: "IC_V4",    label: "IC V4",     color: "#0ea5e9", desc: "Iron Condor V4 (Icefield) · Icarus + second condor + RSI hold · legs grouped" },   // ── IC4_ICEFIELD_20261211 ──
  { id: "BB_V1",    label: "BB V1",     color: C.blue,   desc: "Bollinger Band · BANKNIFTY" },
  { id: "BB_V2",    label: "BB V2",     color: C.violet, desc: "BB Variant · Tighter ST" },
  { id: "HA_V1",    label: "HA V1",     color: C.amber,  desc: "Heikin Ashi · NIFTY Weekly" },
  { id: "TMA_V1",    label: "TMA V1",    color: "#8b5cf6", desc: "Triple-EMA 5/13/89 @5m spot · NIFTY weekly credit spread · SELL opposite trend + hedge" },   // ── TMA_V1 ──
  { id: "TMA_V2",    label: "TMA V2",    color: "#c084fc", desc: "Four-EMA stack 13/55/89/144 @5m spot · NIFTY weekly credit spread · SELL opposite trend + hedge · 13×55 crossover exit" },   // ── TMA_V2 ──
  { id: "VET_V1",    label: "VET V1",    color: "#34d399", desc: "Dual-EMA 10/20 + regime channel @5m spot · buy or sell by config · intraday or overnight carry · exits on trend flip, no SL/TP" },   // ── VET_V1 ──
  { id: "ORB_V1",    label: "ORB V1",    color: "#f59e0b", desc: "15m opening-range breakout · long weekly options · +50/60% premium target · 0.04% spot stop on 1m closes · all flat by 13:00" },   // ── ORB_V1 ──
  { id: "EMC_V1",    label: "EMC V1",    color: "#e11d48", desc: "NIFTY 5m EMA 7/20 cross arms a \u20B9150–200 weekly option · bought on its own EMA alignment · SL \u221231 / TP +100 · opposite-cross exit · flat by 15:15" },   // ── EMC_V1_LIVE_20261011 ──
  { id: "BRK_V1",    label: "BRK V1",    color: "#f59e0b", desc: "09:25 nearest-below \u20B9180 breakout · buy the side closing \u2265\u20B9180 at 09:30 · SL \u221216 / TP +46 · EOD 15:15 · optional 10:25 second session" },   // ── BRK_V1 ──
  { id: "TSG_V1",    label: "TSG V1",    color: "#d946ef", desc: "09:16 time strangle · 2 shorts ≤85 + 2 wings ≤5 · day-MTM SL + IV breaker (Δ+4) + EOD" },   // ── TSG_V1 ──
  { id: "TSG_V2",    label: "TSG V2",    color: "#a855f7", desc: "09:16 time strangle · shorts ≤120 + wings ≤5 · SL ₹3.5k/lot + IV stop (Δ+4.5) · bank ₹4.5k/lot re-strike ≤14:30 · CE buy ≤100 after a stop · EOD 15:29" },   // ── TSG_V2_20261216 ──
];

/* IC leg-role labels, keyed on trade_class (leg_id) written by the backend. */
const IC_LEG_LABELS = {
  L1: "Short CE",
  L2: "Short PE",
  L3: "Wing CE",
  L4: "Wing PE",
};

/* ─────────────────────────────────────────────────────────────
   Utility helpers
───────────────────────────────────────────────────────────── */
const safeNum = (v) => (typeof v === "number" && isFinite(v) ? v : 0);

function fmtInr(v) {
  if (v == null) return "—";
  const abs = Math.abs(Math.round(v));
  // ── UI_ROLES_20261215 ── a loss carries its minus (callers add only "+" for a profit; before, a loss was a bare red number)
  return `${Math.round(v) < 0 ? "−" : ""}₹${abs.toLocaleString("en-IN")}`;
}

function fmtPct(v, dec = 2) {
  if (v == null) return "—";
  return `${v.toFixed(dec)}%`;
}

function fmtDateTime(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  return d.toLocaleString("en-IN", {
    day: "2-digit", month: "short", year: "2-digit",
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
}

function fmtTime(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleTimeString("en-IN", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  });
}

function fmtDate(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleDateString("en-IN", {
    day: "2-digit", month: "short", year: "2-digit",
  });
}

/**
 * Duration between two timestamps — human-readable.
 */
function fmtDuration(fromTs, toTs) {
  if (!fromTs) return "—";
  const endTs = toTs || Math.floor(Date.now() / 1000);
  const secs  = Math.max(0, endTs - fromTs);
  if (secs < 60)    return `${secs}s`;
  if (secs < 3600)  return `${Math.floor(secs / 60)}m`;
  return `${Math.floor(secs / 3600)}h ${Math.floor((secs % 3600) / 60)}m`;
}

function extractInstrument(symbol) {
  if (!symbol) return "OTHER";
  if (symbol.includes("BANKNIFTY")) return "BANKNIFTY";
  if (symbol.includes("NIFTY"))     return "NIFTY";
  return "OTHER";
}

function extractSide(symbol, slot) {
  if (slot?.startsWith("CE") || symbol?.endsWith("CE")) return "CE";
  if (slot?.startsWith("PE") || symbol?.endsWith("PE")) return "PE";
  return "OTHER";
}

/**
 * SINGLE SOURCE OF TRUTH for trade direction.
 *
 * SHORT when the broker side is sell. SCALP_V1 / PST_SELL sell options;
 * BB_V1 / BB_V2 / HA_V1 buy options. trade_direction is authoritative when
 * present; otherwise fall back to SL/entry geometry (SHORT keeps SL above
 * entry), then to the strategy family.
 *
 * Both the P&L helpers and the open-trade cards use THIS function so the
 * sign, the track orientation, and the SELL/BUY pill can never disagree.
 */
function isShortTrade(t) {
  const dir = t.trade_direction?.toUpperCase();
  if (dir === "SHORT") return true;
  if (dir === "LONG")  return false;
  const sl = safeNum(t.sl_price), entry = safeNum(t.entry_price);
  if (sl && entry) return sl > entry;            // SHORT: SL above entry
  // SCALP_V3 buys (LONG); SCALP_V1/V2 sell (SHORT). Exclude V3 from the family fallback.
  if ((t.strategy_id || "") === "SCALP_V3") return false;
  if ((t.strategy_id || "") === "SCALP_V5") return false;   // V5 buys (LONG)
  return /^SCALP/.test(t.strategy_id || "");     // family fallback
}

/**
 * Compute realised P&L from a closed trade, respecting direction.
 * LONG  (BB / HA): (exit - entry) * qty
 * SHORT (SCALP):   (entry - exit) * qty
 */
function computePnl(trade) {
  // If the backend already stored pnl_value, trust it
  if (trade.pnl_value != null && trade.pnl_value !== 0) return safeNum(trade.pnl_value);
  // Fallback: compute client-side
  const entry = safeNum(trade.entry_price);
  const exit  = safeNum(trade.exit_price);
  const qty   = safeNum(trade.qty);
  if (!entry || !exit || !qty) return 0;
  return isShortTrade(trade) ? (entry - exit) * qty : (exit - entry) * qty;
}

/**
 * Compute unrealised P&L for an OPEN trade using current LTP.
 * Routes through isShortTrade so a missing trade_direction on a SCALP
 * position cannot invert the sign.
 */
function computeUnrealisedPnl(trade, ltpMap) {
  const symbol  = trade.symbol || trade.tradingsymbol;
  const ltp     = ltpMap[symbol?.toUpperCase().replace(/\s+/g, "")] ?? 0;
  if (!ltp) return null;
  const entry    = safeNum(trade.entry_price);
  const qty      = safeNum(trade.qty);
  return isShortTrade(trade) ? (entry - ltp) * qty : (ltp - entry) * qty;
}

/* ─────────────────────────────────────────────────────────────
   IC CONDOR GROUPING  (IC_GROUPING; IC_SPLIT-aware)

   A condor = the set of trades rows sharing one group_id (strategy_id in
   IC_STRATEGY_IDS). group_id is a per-entry uuid, so IC_V1 and IC_V2
   condors never collide in one bucket; each condor carries the
   strategyId of its own legs for correct labelling/colour.
   Legs close independently, so a condor object tracks its
   legs and derives OPEN vs CLOSED at the group level:
     - openLegs  : legs with no exit yet (state !== CLOSED / exit_time null)
     - closedLegs: legs already exited
     - isFullyClosed = openLegs.length === 0
   P&L is split so mixed-state condors are honest:
     - realized   : sum of computePnl over closed legs (always bankable)
     - unrealised : sum of computeUnrealisedPnl over open legs (needs LTP)
     - net        : realized + (unrealised || 0)
─────────────────────────────────────────────────────────────── */

const IC_LEG_ORDER = ["L1", "L2", "L3", "L4"];
// ── IC_SPLIT ── both IC instances group identically.
const IC_STRATEGY_IDS = ["IC_V1", "IC_V2", "IC_V4"];   // ── IC4_ICEFIELD_20261211 ──
// ── ANALYTICS_GROUPED_20261111 ── every multi-leg strategy uses the condor
// card: legs sharing a group_id render as ONE position (short + its wing).
// Tigris books L1..L4 like Icarus; Timberwolf / Velvet book a short and a
// hedge per group. Each kind gets its own title.
const GROUPED_STRATEGY_IDS = ["IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "TMA_V2", "VET_V1"];
const GROUP_TITLE = { IC_V1: "Condor", IC_V2: "Condor", IC_V4: "Condor", TSG_V1: "Strangle", TSG_V2: "Strangle", TMA_V2: "Spread", VET_V1: "Spread" };
const isICRow = (t) => IC_STRATEGY_IDS.includes(t.strategy_id)
  || (GROUPED_STRATEGY_IDS.includes(t.strategy_id) && !!t.group_id);

// leg order inside a group: L1..L4, then shorts before wings, then later legs (adjustments)
function legRank(t) {
  const i = IC_LEG_ORDER.indexOf(t.trade_class);
  if (i !== -1) return i;
  return (isShortTrade(t) ? 10 : 20) + (t.entry_time || 0) / 1e10;
}

// "Short CE" / "Wing PE" from the leg itself when it has no L1..L4 role
function legRoleLabel(t) {
  if (IC_LEG_LABELS[t.trade_class]) return IC_LEG_LABELS[t.trade_class];
  const sym = String(t.symbol || t.tradingsymbol || "").toUpperCase();
  const side = sym.endsWith("CE") ? "CE" : sym.endsWith("PE") ? "PE" : "";
  const adj = /ADJ/i.test(String(t.trade_class || "")) ? " adj" : "";
  if (["SELL", "BUY", "SHORT", "LONG", ""].includes(String(t.trade_class || "").toUpperCase()) || adj) {
    return `${isShortTrade(t) ? "Short" : "Wing"} ${side}${adj}`.trim();
  }
  return t.trade_class || t.slot || "—";
}

function legIsOpen(t) {
  return t.state !== "CLOSED" && t.exit_time == null;
}

/**
 * Group IC rows (both instances) into condor objects keyed by group_id. Rows lacking a
 * group_id (e.g. legacy rows written before IC grouping shipped) each become
 * their own singleton condor so nothing is dropped.
 * Returns an array of condor objects, newest entry first.
 */
function buildCondors(icRows, ltpMap) {
  const buckets = {};
  icRows.forEach((t) => {
    // Fallback key keeps pre-grouping rows visible (one condor per row).
    const key = t.group_id || `__solo__${t.trade_id}`;
    (buckets[key] ||= []).push(t);
  });

  const condors = Object.entries(buckets).map(([groupId, legs]) => {
    // Order legs L1..L4 for stable display, unknowns after.
    const sortedLegs = [...legs].sort((a, b) => legRank(a) - legRank(b));   // ── ANALYTICS_GROUPED_20261111 ──

    const openLegs   = sortedLegs.filter(legIsOpen);
    const closedLegs = sortedLegs.filter((t) => !legIsOpen(t));

    const realized = closedLegs.reduce((a, t) => a + computePnl(t), 0);
    const other = closedLegs.filter((t) => t.in_range === false);   // ── STATEMENT_20261224 ── closed on a day outside the chosen range
    let unrealised = 0;
    let unrealisedKnown = true;
    openLegs.forEach((t) => {
      const u = computeUnrealisedPnl(t, ltpMap);
      if (u == null) unrealisedKnown = false;
      else unrealised += u;
    });

    const entryTime = Math.min(...sortedLegs.map((t) => t.entry_time || Infinity));
    const lastExit  = closedLegs.length
      ? Math.max(...closedLegs.map((t) => t.exit_time || 0))
      : null;

    return {
      groupId,
      // ── IC_SPLIT ── identity travels with the condor (legs of one
      // group always share it); the card labels/colours from this.
      strategyId: sortedLegs[0]?.strategy_id || "IC_V2",
      legs: sortedLegs,
      openLegs,
      closedLegs,
      isFullyClosed: openLegs.length === 0,
      realized,
      elsewhere: other.length ? other.reduce((a, t) => a + computePnl(t), 0) : null,   // ── STATEMENT_20261224 ──
      unrealised: unrealisedKnown ? unrealised : null,
      net: realized + (unrealisedKnown ? unrealised : 0),
      entryTime: isFinite(entryTime) ? entryTime : null,
      lastExit,
      symbolRoot: extractInstrument(sortedLegs[0]?.symbol || sortedLegs[0]?.tradingsymbol),
    };
  });

  condors.sort((a, b) => (b.entryTime || 0) - (a.entryTime || 0));
  return condors;
}

/* ── STATEMENT_20261224 ── (DEF-247) the page counts by IST day, whatever time zone the computer is in.
   istDate(ts): read it with the getUTC…() methods. */
const IST_S = 19800;
const istDate = (ts) => new Date((ts + IST_S) * 1000);
const istMidnight = (ymd) => Math.floor(Date.parse(`${ymd}T00:00:00+05:30`) / 1000);

/* { from, to } in epoch seconds, `to` not included; null = no limit */
function getPresetRange(preset, nowS = Date.now() / 1000) {
  const today = Math.floor((nowS + IST_S) / 86400) * 86400 - IST_S;
  const d = istDate(today);
  switch (preset) {
    case "yesterday": return { from: today - 86400, to: today };
    case "week":      return { from: today - ((d.getUTCDay() + 6) % 7) * 86400, to: null };
    case "month":     return { from: today - (d.getUTCDate() - 1) * 86400, to: null };
    case "all":       return { from: null, to: null };
    default:          return { from: today, to: null };
  }
}

/* ─────────────────────────────────────────────────────────────
   Analytics computation  (pure, memoised)

   NOTE on IC: metrics operate at the LEG level for closed trades — each
   closed IC leg is a realized P&L event, which is the correct granularity
   for win-rate, equity curve, and drawdown (a condor's edge is the sum of
   its leg outcomes). The condor GROUPING is a presentation concern handled
   separately in the Trades tab. This keeps the KPI math unchanged for every
   existing strategy.
───────────────────────────────────────────────────────────── */
// ── STATEMENT_20261224 ── (DEF-247) every figure counts a closed trade on the day it CLOSED (IST), as the Dashboard, the
// Trades page and the fleet totals do; it was the day entered. in_range === false marks a leg that closed on a day outside
// the chosen range and is here only so its position shows whole: never counted.
const closedTs = (t) => t.exit_time || t.entry_time;
function computeMetrics(allTrades) {
  const closed = allTrades.filter(t => t.in_range !== false && t.state === "CLOSED" && t.exit_price != null);
  const open   = allTrades.filter(t => t.state !== "CLOSED");
  if (!closed.length) return null;

  const byClose = [...closed].sort((a, b) => (closedTs(a) || 0) - (closedTs(b) || 0));   // ── STATEMENT_20261224 ── streaks and the curve run in closing order
  const pnls    = byClose.map(t => computePnl(t));
  const winPnls = pnls.filter(p => p > 0);
  const lossPnls= pnls.filter(p => p < 0);

  const totalPnL     = pnls.reduce((a, b) => a + b, 0);
  // ── ANALYTICS_GROSS_PNL_20261209 ── (DEF-145) totalPnL is BEFORE charges for
  // every strategy (= Kite's Realized P&L). Charges come per row from the
  // backend (booked, or the Zerodha model when chargesEst) and stay apart.
  const totalCharges = closed.reduce((a, t) => a + (safeNum(t.total_charges) || 0), 0);
  const chargesEst   = closed.some(t => t.charges_est || t.total_charges == null);
  const netAfterCharges = totalPnL - totalCharges;
  const wins         = winPnls.length;
  const losses       = lossPnls.length;
  const winRate      = (wins / closed.length) * 100;
  const avgWin       = wins   ? winPnls.reduce((a,b)  => a + b, 0) / wins   : 0;
  const avgLoss      = losses ? lossPnls.reduce((a,b) => a + b, 0) / losses : 0;
  const grossProfit  = winPnls.reduce((a,b)  => a + b, 0);
  const grossLoss    = Math.abs(lossPnls.reduce((a,b) => a + b, 0));
  const profitFactor = grossLoss > 0 ? grossProfit / grossLoss : grossProfit > 0 ? Infinity : 0;
  const maxProfit    = wins   ? Math.max(...winPnls)  : 0;
  const maxLoss      = losses ? Math.min(...lossPnls) : 0;
  const riskPerTrade = avgWin > 0 ? (Math.abs(avgLoss) / avgWin) * 100 : 0;

  // Streaks
  let curW = 0, curL = 0, bestW = 0, bestL = 0;
  pnls.forEach(p => {
    if (p > 0)      { curW++; curL = 0; bestW = Math.max(bestW, curW); }
    else if (p < 0) { curL++; curW = 0; bestL = Math.max(bestL, curL); }
    else            { curW = 0; curL = 0; }
  });
  const currentStreak = curW > 0 ? curW : -curL;

  // Equity curve + drawdown
  let equity = 0, peak = 0, maxDD = 0;
  let inDD = false, ddStartTs = null, maxDDDays = 0;

  const equityCurve = byClose.map((t) => {
    const p = computePnl(t);
    equity += p;
    const ts = closedTs(t);
    if (equity > peak) {
      if (inDD && ddStartTs && ts) {
        const days = Math.round((ts - ddStartTs) / 86400);
        maxDDDays  = Math.max(maxDDDays, days);
      }
      peak = equity; inDD = false; ddStartTs = null;
    } else {
      const dd = peak - equity;
      if (dd > maxDD) maxDD = dd;
      if (!inDD && ts) { inDD = true; ddStartTs = ts; }
    }
    return { value: equity, ts, pnl: p, symbol: t.tradingsymbol || t.symbol || "" };
  });

  function makeBreakdowns(keyFn) {
    const map = {};
    closed.forEach(t => {
      const key = keyFn(t);
      if (!map[key]) map[key] = { name: key, trades: 0, hits: 0, misses: 0, profit: 0, loss: 0 };
      const pnl = computePnl(t);
      map[key].trades++;
      if (pnl > 0) { map[key].hits++;   map[key].profit += pnl; }
      else          { map[key].misses++; map[key].loss   += pnl; }
    });
    return Object.values(map).sort((a, b) => b.trades - a.trades);
  }

  const dayBreakdown   = makeBreakdowns(t => closedTs(t) ? DAY_NAMES[istDate(closedTs(t)).getUTCDay()] : "Unknown");
  const instrBreakdown = makeBreakdowns(t => extractInstrument(t.symbol || t.tradingsymbol));
  const sideBreakdown  = makeBreakdowns(t => extractSide(t.symbol || t.tradingsymbol, t.slot));

  const monthMap = {};
  closed.forEach(t => {
    if (!closedTs(t)) return;
    const k = istDate(closedTs(t)).toISOString().slice(0, 7);
    if (!monthMap[k]) monthMap[k] = { month: k, pnl: 0, trades: 0, wins: 0 };
    const pnl = computePnl(t);
    monthMap[k].pnl    += pnl;
    monthMap[k].trades++;
    if (pnl > 0) monthMap[k].wins++;
  });
  const monthlyPnL = Object.values(monthMap).sort((a, b) => a.month.localeCompare(b.month));

  return {
    totalTrades: closed.length,
    openTrades:  open.length,
    wins, losses, winRate,
    totalPnL, avgWin, avgLoss, grossProfit, grossLoss,
    totalCharges, chargesEst, netAfterCharges,   // ── ANALYTICS_GROSS_PNL_20261209 ──
    profitFactor, maxProfit, maxLoss, riskPerTrade,
    bestWinStreak: bestW, bestLossStreak: bestL, currentStreak,
    maxDrawdown: maxDD, maxDrawdownDays: maxDDDays,
    equityCurve, dayBreakdown, instrBreakdown, sideBreakdown, monthlyPnL,
    closedTrades: closed, openTradesList: open,
  };
}

/* ─────────────────────────────────────────────────────────────
   Sub-components
───────────────────────────────────────────────────────────── */

function KpiCard({ label, value, sub, color }) {
  return (
    <div style={{
      background: C.bgCard, border: `1px solid ${C.border}`,
      borderRadius: 8, padding: "14px 16px",
      display: "flex", flexDirection: "column", gap: 5,
    }}>
      <div style={{ fontSize: 9, fontWeight: 700, color: C.textMuted, textTransform: "uppercase", letterSpacing: "0.8px" }}>
        {label}
      </div>
      <div style={{ fontSize: 21, fontWeight: 700, fontFamily: MONO, color: color || C.text, lineHeight: 1 }}>
        {value}
      </div>
      {sub && <div style={{ fontSize: 10, color: C.textSec, fontFamily: MONO, marginTop: 2 }}>{sub}</div>}
    </div>
  );
}

function SplitKpi({ label, left, right }) {
  const isMobile = useIsMobile();   // ── STATEMENT_20261224 ── half a phone's width: the two figures go one under the other
  return (
    <div style={{ background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8, padding: "14px 16px" }}>
      <div style={{ fontSize: 9, fontWeight: 700, color: C.textMuted, textTransform: "uppercase", letterSpacing: "0.8px", marginBottom: 10 }}>
        {label}
      </div>
      <div style={isMobile ? { display: "grid", gap: 8 } : { display: "flex", alignItems: "flex-end", gap: 0 }}>
        <div style={{ flex: 1 }}>
          <div style={{ fontSize: 10, color: C.textMuted, marginBottom: 3 }}>{left.label}</div>
          <div style={{ fontSize: 17, fontWeight: 700, fontFamily: MONO, color: left.color || C.green }}>{left.value}</div>
        </div>
        {!isMobile && <div style={{ width: 1, height: 36, background: C.borderDim, margin: "0 14px" }} />}
        <div style={{ flex: 1, textAlign: isMobile ? "left" : "right" }}>
          <div style={{ fontSize: 10, color: C.textMuted, marginBottom: 3 }}>{right.label}</div>
          <div style={{ fontSize: 17, fontWeight: 700, fontFamily: MONO, color: right.color || C.red }}>{right.value}</div>
        </div>
      </div>
    </div>
  );
}

function EquityCurve({ data, width, height = 230 }) {
  if (!data || data.length < 2) return null;

  const P = { top: 20, right: 16, bottom: 32, left: 76 };
  const W = width  - P.left - P.right;
  const H = height - P.top  - P.bottom;

  const vals   = data.map(d => d.value);
  const minVal = Math.min(...vals, 0);
  const maxVal = Math.max(...vals, 0);
  const range  = (maxVal - minVal) || 1;

  const px  = i   => P.left + (i / (data.length - 1)) * W;
  const py  = val => P.top  + H - ((val - minVal) / range) * H;
  const y0  = py(0);

  const pathD = data.map((d, i) => `${i === 0 ? "M" : "L"} ${px(i).toFixed(1)} ${py(d.value).toFixed(1)}`).join(" ");
  const areaD = `${pathD} L ${px(data.length-1).toFixed(1)} ${y0.toFixed(1)} L ${P.left} ${y0.toFixed(1)} Z`;

  const ddSegments = [];
  let inDD = false, ddPts = [];
  let runPeak = data[0]?.value || 0;
  data.forEach((d, i) => {
    if (d.value > runPeak) runPeak = d.value;
    const isDown = d.value < runPeak;
    if (isDown && !inDD)   { inDD = true;  ddPts = [i]; }
    else if (!isDown && inDD) { inDD = false; ddPts.push(i); ddSegments.push([...ddPts]); ddPts = []; }
    else if (inDD)            { ddPts.push(i); }
  });
  if (inDD && ddPts.length) ddSegments.push(ddPts);

  const finalPnL  = data[data.length - 1]?.value || 0;
  const lineColor = finalPnL >= 0 ? C.green : C.red;

  const tickCount = 5;
  const ticks = Array.from({ length: tickCount }, (_, i) => minVal + (range / (tickCount - 1)) * i);
  const step  = Math.max(1, Math.floor(data.length / 8));
  const timeLabels = data.filter((_, i) => i % step === 0 || i === data.length - 1);

  return (
    <svg width={width} height={height} style={{ display: "block", overflow: "visible" }}>
      <defs>
        <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%"   stopColor={lineColor} stopOpacity="0.3" />
          <stop offset="100%" stopColor={lineColor} stopOpacity="0.02" />
        </linearGradient>
      </defs>
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={P.left} y1={py(t)} x2={P.left + W} y2={py(t)} stroke={C.borderDim} strokeWidth={0.5} />
          <text x={P.left - 6} y={py(t) + 4} textAnchor="end" fontSize={9} fill={C.textMuted} fontFamily={MONO}>
            {t < 0 ? "-" : ""}{fmtInr(Math.abs(t))}
          </text>
        </g>
      ))}
      {minVal < 0 && maxVal > 0 && (
        <line x1={P.left} y1={y0} x2={P.left + W} y2={y0}
          stroke={C.textMuted} strokeWidth={1} strokeDasharray="4 3" opacity={0.5} />
      )}
      {ddSegments.map((seg, si) => {
        if (seg.length < 2) return null;
        const pts = seg.map(i => ({ x: px(i), y: py(data[i].value) }));
        const areaSeg = pts.map((p, j) => `${j === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ")
          + ` L ${pts[pts.length-1].x.toFixed(1)} ${y0.toFixed(1)} L ${pts[0].x.toFixed(1)} ${y0.toFixed(1)} Z`;
        return <path key={si} d={areaSeg} fill={C.red} opacity={0.08} />;
      })}
      <path d={areaD} fill="url(#eqGrad)" />
      <path d={pathD} fill="none" stroke={lineColor} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={px(0)}              cy={py(data[0].value)}              r={4} fill={data[0].value >= 0 ? C.green : C.red} />
      <circle cx={px(data.length-1)} cy={py(data[data.length-1].value)} r={4} fill={finalPnL >= 0 ? C.green : C.red} />
      {timeLabels.map((d, idx) => (
        <text key={idx} x={px(d.i ?? idx * step).toFixed(1)} y={P.top + H + 18}
          textAnchor="middle" fontSize={9} fill={C.textMuted} fontFamily={MONO}>
          {d.ts ? new Date(d.ts * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : ""}
        </text>
      ))}
    </svg>
  );
}

const LEGEND = [
  { color: C.teal,  label: "HIT"    },
  { color: C.amber, label: "MISS"   },
  { color: C.green, label: "PROFIT" },
  { color: C.red,   label: "LOSS"   },
];

function BreakdownRow({ item, maxTrades, maxPnL }) {
  if (item.trades === 0) return null;
  const hitPct  = maxTrades ? (item.hits             / maxTrades) * 100 : 0;
  const missPct = maxTrades ? (item.misses            / maxTrades) * 100 : 0;
  const profPct = maxPnL > 0 ? (item.profit           / maxPnL)   * 100 : 0;
  const lossPct = maxPnL > 0 ? (Math.abs(item.loss)   / maxPnL)   * 100 : 0;
  const wr      = ((item.hits / item.trades) * 100).toFixed(0);
  return (
    <div style={{ marginBottom: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 5 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ fontSize: 12, fontWeight: 700, color: C.text }}>{item.name}</span>
          <span style={{ fontSize: 10, color: C.textMuted }}>{item.trades} trades</span>
          <span style={{
            fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 3,
            background: Number(wr) >= 50 ? C.greenBg : C.redBg,
            color:      Number(wr) >= 50 ? C.green   : C.red,
          }}>{wr}% WR</span>
        </div>
        <div style={{ display: "flex", gap: 14, fontSize: 10, fontFamily: MONO }}>
          <span style={{ color: C.teal  }}>Hit {item.hits}</span>
          <span style={{ color: C.amber }}>Miss {item.misses}</span>
        </div>
      </div>
      <div style={{ display: "flex", height: 7, borderRadius: 4, overflow: "hidden", background: C.bgSurface, marginBottom: 4 }}>
        <div style={{ width: `${hitPct}%`,  background: C.teal,  transition: "width 0.5s" }} />
        <div style={{ width: `${missPct}%`, background: C.amber, transition: "width 0.5s" }} />
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
        <span style={{ fontSize: 10, fontFamily: MONO, color: C.green }}>+{fmtInr(item.profit)}</span>
        <span style={{ fontSize: 10, fontFamily: MONO, color: C.red  }}>-{fmtInr(Math.abs(item.loss))}</span>
      </div>
      <div style={{ display: "flex", height: 7, borderRadius: 4, overflow: "hidden", background: C.bgSurface }}>
        <div style={{ width: `${profPct}%`, background: C.green, transition: "width 0.5s" }} />
        <div style={{ width: `${lossPct}%`, background: C.red,   transition: "width 0.5s" }} />
      </div>
    </div>
  );
}

function BreakdownPanel({ title, items, maxTrades, maxPnL }) {
  return (
    <div style={{ background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8, padding: 16 }}>
      <div style={{ fontSize: 13, fontWeight: 600, color: C.text, marginBottom: 12 }}>{title}</div>
      <div style={{ display: "flex", gap: 12, marginBottom: 14 }}>
        {LEGEND.map(({ color, label }) => (
          <div key={label} style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 10, color: C.textMuted }}>
            <div style={{ width: 8, height: 8, borderRadius: 2, background: color }} />
            {label}
          </div>
        ))}
      </div>
      {items.map(it => (
        <BreakdownRow key={it.name} item={it} maxTrades={maxTrades} maxPnL={maxPnL} />
      ))}
      {items.length === 0 && (
        <div style={{ fontSize: 12, color: C.textMuted, textAlign: "center", padding: "20px 0" }}>No data</div>
      )}
    </div>
  );
}

function MonthlyGrid({ data }) {
  if (!data?.length) return null;
  const maxAbs = Math.max(...data.map(d => Math.abs(d.pnl)), 1);
  return (
    <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
      {data.map(m => {
        const isPos = m.pnl >= 0;
        const inten = Math.abs(m.pnl) / maxAbs;
        const [yr, mo] = m.month.split("-");
        const moName = new Date(Number(yr), Number(mo) - 1, 1)
          .toLocaleString("en-IN", { month: "short" });
        const wr = m.trades ? ((m.wins / m.trades) * 100).toFixed(0) : 0;
        return (
          <div key={m.month} style={{
            background: isPos
              ? `rgba(16,185,129,${0.12 + inten * 0.55})`
              : `rgba(239,68,68,${0.12 + inten * 0.55})`,
            border:       `1px solid ${isPos ? "rgba(16,185,129,0.35)" : "rgba(239,68,68,0.35)"}`,
            borderRadius: 8, padding: "10px 14px",
            minWidth: 100, textAlign: "center",
          }}>
            <div style={{ fontSize: 10, color: C.textMuted, marginBottom: 4 }}>{moName} {yr}</div>
            <div style={{ fontSize: 14, fontWeight: 700, fontFamily: MONO, color: isPos ? C.green : C.red }}>
              {isPos ? "+" : ""}{fmtInr(m.pnl)}
            </div>
            <div style={{ fontSize: 10, color: C.textMuted, marginTop: 4 }}>
              {m.trades} trades · {wr}% WR
            </div>
          </div>
        );
      })}
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────
   Open Live Trades Panel  (v3 — position-track cards)
───────────────────────────────────────────────────────────── */

const CARD_FALLBACK_LIMIT = 6;

/* Fraction (0..100) of the way from SL toward TP, direction-aware.
 * Returns null when any leg or the live tick is missing. */
function progressToTp(t, ltp) {
  const tp = safeNum(t.tp_price), sl = safeNum(t.sl_price);
  if (!tp || !sl || ltp == null) return null;
  const short = isShortTrade(t);
  const range = Math.abs(sl - tp);
  if (range <= 0) return null;
  const pct = short
    ? ((sl - ltp) / range) * 100      // SHORT: lower ltp → closer to TP
    : ((ltp - sl) / range) * 100;     // LONG:  higher ltp → closer to TP
  return Math.max(0, Math.min(100, pct));
}

/* ─── Single position-track card ─── */
function OpenTradeCard({ t, ltpMap }) {
  // ── UI_MASK ── mask raw strategy ids for non-admin
  const { loaded: entLoaded, isAdminUi } = useEntitlements();
  const showParams = !entLoaded || isAdminUi;
  const sid = (id) => (showParams ? (id || "—") : stratName(id, false));

  const symbol     = t.symbol || t.tradingsymbol || "—";
  const normSym    = symbol.toUpperCase().replace(/\s+/g, "");
  const ltp        = ltpMap[normSym] ?? null;
  const side       = extractSide(symbol, t.slot);
  const short      = isShortTrade(t);
  const unrealised = computeUnrealisedPnl(t, ltpMap);
  const stratDef   = STRATEGIES.find((s) => s.id === t.strategy_id);

  const entry      = safeNum(t.entry_price);
  const pctMove    = (entry && ltp != null)
    ? ((short ? (entry - ltp) : (ltp - entry)) / entry) * 100
    : null;

  const prog       = progressToTp(t, ltp);            // 0..100 toward TP, or null
  const uColor     = unrealised == null ? C.textMuted : unrealised >= 0 ? C.green : C.red;
  const hasGtt     = !!t.sl_order_id;
  const now        = Math.floor(Date.now() / 1000);

  /* Track geometry: TP end is "good", SL end is "bad".
   * SHORT → TP left / SL right.  LONG → TP right / SL left. */
  const tpOnLeft   = short;
  const dotLeft    = prog == null ? null : (tpOnLeft ? (100 - prog) : prog);
  const dotColor   = prog == null ? C.textMuted
                   : prog >= 66 ? C.green
                   : prog >= 33 ? C.amber
                   : C.red;

  const TPLabel = (
    <span style={{ fontSize: 11, fontWeight: 700, color: C.green }}>
      TP {t.tp_price ? t.tp_price.toFixed(2) : "—"}
    </span>
  );
  const SLLabel = (
    <span style={{ fontSize: 11, fontWeight: 700, color: C.red }}>
      SL {t.sl_price ? t.sl_price.toFixed(2) : "—"}
    </span>
  );

  return (
    <div style={{
      background: C.bgCard,
      border: `1px solid ${C.border}`,
      borderTop: `3px solid ${stratDef ? stratDef.color : C.amber}`,
      borderRadius: 8, padding: "14px 16px",
      display: "flex", flexDirection: "column", gap: 2,
    }}>
      {/* Row 1: symbol + direction */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 8 }}>
        <span style={{ fontFamily: MONO, fontSize: 14, fontWeight: 700, color: C.text,
          overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={symbol}>
          {symbol}
        </span>
        <ReplayButton t={t} style={{ marginLeft: "auto" }} />   {/* ── TRADE_REPLAY_LIVE_20261017 ── */}
        <span style={{ flexShrink: 0, fontSize: 11, fontWeight: 700, padding: "2px 8px", borderRadius: 4,
          background: short ? C.redBg : C.greenBg, color: short ? C.red : C.green }}>
          {short ? "↓ SELL" : "↑ BUY"}
        </span>
      </div>

      {/* Row 2: strategy / side / time / GTT */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14, fontSize: 11, color: C.textMuted, flexWrap: "wrap" }}>
        <span style={{ padding: "1px 7px", borderRadius: 3, fontWeight: 700,
          background: stratDef ? `${stratDef.color}20` : C.bgSurface,
          color: stratDef ? stratDef.color : C.textMuted }}>
          {sid(t.strategy_id)}   {/* ── UI_MASK ── */}
        </span>
        <span style={{ padding: "1px 7px", borderRadius: 3, fontWeight: 700,
          background: side === "CE" ? C.greenBg : side === "PE" ? C.redBg : C.bgSurface,
          color:      side === "CE" ? C.green   : side === "PE" ? C.red   : C.textMuted }}>
          {side}
        </span>
        <span style={{ fontFamily: MONO, color: C.cyan }}>{fmtDuration(t.entry_time, now)}</span>
        <span style={{ marginLeft: "auto", fontWeight: 700,
          color: hasGtt ? C.green : C.amber }}>
          {hasGtt ? `✓ GTT ${String(t.sl_order_id).slice(-4)}` : "⚠ No GTT"}
        </span>
      </div>

      {/* Row 3: live LTP + entry */}
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginBottom: 3 }}>
        <span style={{ fontFamily: MONO, fontSize: 28, fontWeight: 700, lineHeight: 1,
          color: ltp != null ? C.text : C.textMuted }}>
          {ltp != null ? ltp.toFixed(2) : "—"}
        </span>
        <span style={{ fontSize: 12, color: C.textMuted }}>
          {ltp != null ? "live" : "no tick"} · entry {entry ? entry.toFixed(2) : "—"}
        </span>
      </div>

      {/* Row 4: unrealised P&L + % move + qty */}
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 16 }}>
        <span style={{ fontFamily: MONO, fontSize: 17, fontWeight: 700, color: uColor }}>
          {unrealised == null ? "—" : `${unrealised >= 0 ? "+" : ""}${fmtInr(unrealised)}`}
        </span>
        {pctMove != null && (
          <span style={{ fontSize: 12, fontWeight: 600, color: uColor }}>
            {pctMove >= 0 ? "▲" : "▼"} {Math.abs(pctMove).toFixed(1)}%
          </span>
        )}
        <span style={{ marginLeft: "auto", fontSize: 11, color: C.textMuted, fontFamily: MONO }}>
          qty {t.qty ?? "—"}
        </span>
      </div>

      {/* Row 5: SL↔TP position track */}
      <div style={{ position: "relative", height: 40, margin: "0 2px" }}>
        {dotLeft != null && (
          <div style={{ position: "absolute", top: 0, left: `${dotLeft}%`, transform: "translateX(-50%)",
            fontSize: 10, fontWeight: 700, color: dotColor, whiteSpace: "nowrap" }}>
            {Math.round(prog)}% to TP
          </div>
        )}
        <div style={{ position: "absolute", top: 18, left: 0, right: 0, height: 6, borderRadius: 99,
          background: C.bgSurface, overflow: "hidden" }}>
          {dotLeft != null && (
            <div style={{
              position: "absolute", top: 0, bottom: 0,
              ...(tpOnLeft ? { left: 0, width: `${100 - dotLeft}%` }
                           : { right: 0, width: `${dotLeft}%` }),
              background: prog >= 50 ? C.greenBg : C.redBg,
            }} />
          )}
        </div>
        {dotLeft != null ? (
          <div style={{ position: "absolute", top: 12, left: `${dotLeft}%`, transform: "translateX(-50%)",
            width: 14, height: 14, borderRadius: "50%", background: dotColor,
            border: `2px solid ${C.bgCard}`, boxShadow: `0 0 0 1px ${dotColor}` }} />
        ) : (
          <div style={{ position: "absolute", top: 14, left: "50%", transform: "translateX(-50%)",
            fontSize: 10, color: C.textMuted }}>awaiting tick</div>
        )}
        <div style={{ position: "absolute", top: 28, left: 0 }}>{tpOnLeft ? TPLabel : SLLabel}</div>
        <div style={{ position: "absolute", top: 28, right: 0 }}>{tpOnLeft ? SLLabel : TPLabel}</div>
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────
   IC Condor Card  (IC_GROUPING; IC_SPLIT-aware)

   One card per group_id. Shows the condor as a unit — net P&L (realized
   banked + unrealised on still-open legs), an open/closed leg counter, and
   an expandable four-leg breakdown. Used in BOTH the open panel (when any
   leg is live) and the closed section (fully closed), with a `variant` prop
   toggling the header emphasis.
───────────────────────────────────────────────────────────── */
function CondorCard({ condor, ltpMap, defaultExpanded = false }) {
  // ── UI_MASK ── mask raw strategy ids for non-admin
  const { loaded: entLoaded, isAdminUi } = useEntitlements();
  const showParams = !entLoaded || isAdminUi;
  const sid = (id) => (showParams ? (id || "—") : stratName(id, false));

  const [expanded, setExpanded] = useState(defaultExpanded);
  // ── IC_SPLIT ── per-condor strategy definition (V1 teal / V2 indigo)
  const condorSid = condor.strategyId || "IC_V2";
  const stratDef = STRATEGIES.find((s) => s.id === condorSid)
                || STRATEGIES.find((s) => s.id === "IC_V2");
  const now = Math.floor(Date.now() / 1000);

  const netColor = condor.net >= 0 ? C.green : C.red;
  const openCount = condor.openLegs.length;
  const closedCount = condor.closedLegs.length;

  return (
    <div style={{
      background: C.bgCard,
      border: `1px solid ${C.border}`,
      borderLeft: `3px solid ${stratDef.color}`,
      borderRadius: 8, overflow: "hidden",
    }}>
      {/* Header — click to expand */}
      <div
        onClick={() => setExpanded((e) => !e)}
        style={{ padding: "12px 16px", cursor: "pointer",
          display: "flex", alignItems: "center", justifyContent: "space-between",
          gap: 10, flexWrap: "wrap",
          background: `${stratDef.color}0d` }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <span style={{ fontSize: 12, color: C.textMuted, transform: expanded ? "rotate(90deg)" : "none",
            transition: "transform 0.15s", display: "inline-block" }}>▶</span>
          <span style={{ padding: "2px 8px", borderRadius: 4, fontSize: 11, fontWeight: 700,
            background: `${stratDef.color}20`, color: stratDef.color }}>{sid(condorSid)}</span>   {/* ── UI_MASK ── */}
          <span style={{ fontFamily: MONO, fontSize: 13, fontWeight: 700, color: C.text }}>
            {condor.symbolRoot} {GROUP_TITLE[condorSid] || "Position"}   {/* ── ANALYTICS_GROUPED_20261111 ── */}
          </span>
          <span style={{ fontSize: 11, color: C.textMuted, fontFamily: MONO }}
            title={`group ${condor.groupId}`}>
            {String(condor.groupId).slice(-8)}
          </span>
          {/* leg status counter */}
          <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 7px", borderRadius: 3,
            background: openCount ? C.amberBg : C.greenBg,
            color: openCount ? C.amber : C.green }}>
            {openCount ? `${openCount} open · ${closedCount} closed` : "all closed"}
          </span>
          <ReplayButton t={condor.legs[0]} />   {/* ── TRADE_REPLAY_LIVE_20261017 ── */}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
          <div style={{ textAlign: "right" }}>
            <div style={{ fontSize: 9, color: C.textMuted, textTransform: "uppercase", letterSpacing: "0.5px" }}>
              Net P&L
            </div>
            <div style={{ fontFamily: MONO, fontSize: 16, fontWeight: 700, color: netColor }}>
              {condor.net >= 0 ? "+" : ""}{fmtInr(condor.net)}
            </div>
          </div>
        </div>
      </div>

      {/* Realized / unrealised split bar */}
      <div style={{ display: "flex", gap: 0, padding: "8px 16px", borderTop: `1px solid ${C.borderDim}`,
        fontSize: 11, fontFamily: MONO }}>
        <div style={{ flex: 1 }}>
          <span style={{ color: C.textMuted }}>Realized (closed legs): </span>
          <span style={{ color: condor.realized >= 0 ? C.green : C.red, fontWeight: 700 }}>
            {condor.realized >= 0 ? "+" : ""}{fmtInr(condor.realized)}
          </span>
          {condor.elsewhere != null && (   /* ── STATEMENT_20261224 ── (DEF-247) so the card and the totals above can be read together */
            <div style={{ color: C.textMuted, marginTop: 2 }}>
              {condor.elsewhere >= 0 ? "+" : ""}{fmtInr(condor.elsewhere)} of this closed on a day outside the chosen dates, not counted above
            </div>
          )}
        </div>
        <div style={{ flex: 1, textAlign: "right" }}>
          <span style={{ color: C.textMuted }}>Unrealised (open legs): </span>
          <span style={{ color: condor.unrealised == null ? C.textMuted
            : condor.unrealised >= 0 ? C.green : C.red, fontWeight: 700 }}>
            {condor.unrealised == null ? "awaiting tick"
              : `${condor.unrealised >= 0 ? "+" : ""}${fmtInr(condor.unrealised)}`}
          </span>
        </div>
      </div>

      {/* Expanded: per-leg table */}
      {expanded && (
        <div style={{ overflowX: "auto", borderTop: `1px solid ${C.borderDim}` }}>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead style={{ background: C.bgSurface }}>
              <tr>
                {["Leg","Symbol","Dir","Qty","Entry","LTP / Exit","P&L","Status","Reason","GTT"].map((h) => (
                  <th key={h} style={{ padding: "7px 10px", fontSize: 9, fontWeight: 700, color: C.textMuted,
                    textTransform: "uppercase", letterSpacing: "0.4px", textAlign: "left",
                    whiteSpace: "nowrap" }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {condor.legs.map((leg, i) => {
                const open   = legIsOpen(leg);
                const symbol = leg.symbol || leg.tradingsymbol || "—";
                const normSym = symbol.toUpperCase().replace(/\s+/g, "");
                const short  = isShortTrade(leg);
                const ltp    = ltpMap[normSym] ?? null;
                const pnl    = open ? computeUnrealisedPnl(leg, ltpMap) : computePnl(leg);
                const pColor = pnl == null ? C.textMuted : pnl >= 0 ? C.green : C.red;
                const roleLabel = legRoleLabel(leg);   // ── ANALYTICS_GROUPED_20261111 ──
                const TD = { padding: "7px 10px", fontSize: 12, fontFamily: MONO, whiteSpace: "nowrap" };

                return (
                  <tr key={leg.trade_id || i}
                    style={{ borderTop: `1px solid ${C.borderDim}`, background: i % 2 ? C.bgCard : C.bg }}>
                    <td style={{ ...TD }}>
                      <span style={{ padding: "1px 6px", borderRadius: 3, fontSize: 10, fontWeight: 700,
                        background: short ? C.redBg : C.greenBg, color: short ? C.red : C.green }}>
                        {roleLabel}
                      </span>
                    </td>
                    <td style={{ ...TD, color: C.text, fontWeight: 600 }}>{symbol}</td>
                    <td style={TD}>
                      <span style={{ padding: "1px 6px", borderRadius: 3, fontSize: 10, fontWeight: 700,
                        background: short ? "rgba(239,68,68,0.15)" : "rgba(16,185,129,0.12)",
                        color: short ? C.red : C.green }}>{short ? "↓ SELL" : "↑ BUY"}</span>
                    </td>
                    <td style={{ ...TD, color: C.textSec }}>{leg.qty ?? "—"}</td>
                    <td style={{ ...TD, color: C.textSec }}>{leg.entry_price?.toFixed(2) ?? "—"}</td>
                    <td style={{ ...TD, color: open ? (ltp != null ? C.text : C.textMuted) : C.textSec }}>
                      {open
                        ? (ltp != null ? ltp.toFixed(2) : "no tick")
                        : (leg.exit_price?.toFixed(2) ?? "—")}
                    </td>
                    <td style={{ ...TD, fontWeight: 700, color: pColor, textAlign: "right" }}>
                      {pnl == null ? "—" : `${pnl >= 0 ? "+" : ""}${fmtInr(pnl)}`}
                    </td>
                    <td style={TD}>
                      <span style={{ padding: "1px 7px", borderRadius: 3, fontSize: 10, fontWeight: 700,
                        background: open ? C.amberBg : C.greenBg, color: open ? C.amber : C.green }}>
                        {open ? "OPEN" : "CLOSED"}
                      </span>
                    </td>
                    <td style={{ ...TD, color: C.textMuted, fontSize: 11 }}>
                      {leg.exit_reason || (open ? "—" : "")}
                    </td>
                    <td style={{ ...TD, fontSize: 10 }}>
                      {leg.sl_order_id
                        ? <span style={{ padding: "1px 5px", borderRadius: 3, background: C.greenBg, color: C.green }}>
                            ✓ {String(leg.sl_order_id).slice(-6)}</span>
                        : <span style={{ color: C.textMuted }}>—</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {/* footer: entry / last-exit times */}
          <div style={{ padding: "8px 16px", display: "flex", justifyContent: "space-between",
            fontSize: 10, color: C.textMuted, fontFamily: MONO, borderTop: `1px solid ${C.borderDim}` }}>
            <span>Entry {fmtDateTime(condor.entryTime)}</span>
            <span>{condor.lastExit ? `Last leg exit ${fmtDateTime(condor.lastExit)}` : "no legs closed yet"}</span>
          </div>
        </div>
      )}
    </div>
  );
}

/* ─── Compact table fallback (the original v2 table) — non-IC only ─── */
function OpenTradesTable({ trades, ltpMap }) {
  // ── UI_MASK ── mask raw strategy ids for non-admin
  const { loaded: entLoaded, isAdminUi } = useEntitlements();
  const showParams = !entLoaded || isAdminUi;
  const sid = (id) => (showParams ? (id || "—") : stratName(id, false));

  const now = Math.floor(Date.now() / 1000);
  const TD = { padding: "10px 12px", fontSize: 12, fontFamily: MONO, verticalAlign: "middle" };

  return (
    <div style={{ overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead style={{ background: C.bgSurface }}>
          <tr>
            {["Symbol","Strategy","Side","Dir","Entry","LTP","Unrealised","SL","TP","GTT","Entry Time","Duration","Status"].map((h) => (
              <th key={h} style={{ padding: "8px 12px", fontSize: 9, fontWeight: 700, color: C.textMuted,
                textTransform: "uppercase", letterSpacing: "0.5px", textAlign: "left",
                borderBottom: `1px solid ${C.border}`, whiteSpace: "nowrap" }}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {trades.map((t, i) => {
            const symbol     = t.symbol || t.tradingsymbol || "—";
            const side       = extractSide(symbol, t.slot);
            const short      = isShortTrade(t);
            const ltp        = ltpMap[symbol.toUpperCase().replace(/\s+/g, "")] ?? null;
            const unrealised = computeUnrealisedPnl(t, ltpMap);
            const uColor     = unrealised == null ? C.textMuted : unrealised >= 0 ? C.green : C.red;
            const statusColor= t.state === "PROTECTED" ? C.green : C.amber;
            const stratDef   = STRATEGIES.find((s) => s.id === t.strategy_id);

            return (
              <tr key={t.trade_id || i}
                style={{ background: i % 2 ? C.bgCard : C.bg, borderTop: `1px solid ${C.borderDim}` }}
                onMouseEnter={(e) => (e.currentTarget.style.background = C.bgSurface)}
                onMouseLeave={(e) => (e.currentTarget.style.background = i % 2 ? C.bgCard : C.bg)}
              >
                <td style={{ ...TD, color: C.text, fontWeight: 700, whiteSpace: "nowrap" }}><ReplayButton t={t} style={{ marginRight: 8 }} />{symbol}</td>   {/* ── TRADE_REPLAY_LIVE_20261017 ── */}
                <td style={TD}>
                  <span style={{ padding: "2px 8px", borderRadius: 3, fontSize: 11, fontWeight: 700,
                    background: stratDef ? `${stratDef.color}20` : C.bgSurface,
                    color: stratDef ? stratDef.color : C.textMuted }}>{sid(t.strategy_id)}</span>   {/* ── UI_MASK ── */}
                </td>
                <td style={TD}>
                  <span style={{ padding: "2px 7px", borderRadius: 3, fontSize: 11, fontWeight: 700,
                    background: side === "CE" ? C.greenBg : side === "PE" ? C.redBg : C.bgSurface,
                    color:      side === "CE" ? C.green   : side === "PE" ? C.red   : C.textMuted }}>{side}</span>
                </td>
                <td style={TD}>
                  <span style={{ padding: "2px 7px", borderRadius: 3, fontSize: 10, fontWeight: 700,
                    background: short ? "rgba(239,68,68,0.15)" : "rgba(16,185,129,0.12)",
                    color:      short ? C.red : C.green }}>{short ? "↓ SELL" : "↑ BUY"}</span>
                </td>
                <td style={{ ...TD, color: C.textSec }}>{t.entry_price?.toFixed(2) ?? "—"}</td>
                <td style={{ ...TD, fontWeight: 700, color: ltp != null ? C.text : C.textMuted }}>
                  {ltp != null ? ltp.toFixed(2) : <span style={{ opacity: 0.4 }}>No tick</span>}
                </td>
                <td style={{ ...TD, fontWeight: 700, color: uColor, textAlign: "right" }}>
                  {unrealised == null ? <span style={{ color: C.textMuted, fontWeight: 400 }}>—</span>
                    : `${unrealised >= 0 ? "+" : ""}${fmtInr(unrealised)}`}
                </td>
                <td style={{ ...TD, color: C.red, fontSize: 11 }}>{t.sl_price ? t.sl_price.toFixed(2) : "—"}</td>
                <td style={{ ...TD, color: C.green, fontSize: 11 }}>{t.tp_price ? t.tp_price.toFixed(2) : "—"}</td>
                <td style={{ ...TD, fontSize: 10 }}>
                  {t.sl_order_id
                    ? <span style={{ padding: "1px 5px", borderRadius: 3, background: C.greenBg, color: C.green }}>✓ {String(t.sl_order_id).slice(-6)}</span>
                    : <span style={{ color: C.amber }}>⚠ No GTT</span>}
                </td>
                <td style={{ ...TD, color: C.textMuted, fontSize: 11, whiteSpace: "nowrap" }}>{fmtDateTime(t.entry_time)}</td>
                <td style={{ ...TD, color: C.cyan, fontSize: 11 }}>{fmtDuration(t.entry_time, now)}</td>
                <td style={TD}>
                  <span style={{ padding: "2px 8px", borderRadius: 3, fontSize: 10, fontWeight: 700,
                    background: `${statusColor}20`, color: statusColor }}>{t.state}</span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* ─── Main open panel ───
   Splits open trades into IC condors (grouped) and everything else (the
   existing card/table path, untouched). A condor appears here whenever ANY
   of its legs is still open — including condors whose other legs already
   closed (mixed state). */
// ── ANALYTICS_GROUPED_20261111 ── "1 condor · 2 spreads"
function groupKindsLabel(groups) {
  const n = {};
  groups.forEach((g) => {
    const k = (GROUP_TITLE[g.strategyId] || "Position").toLowerCase();
    n[k] = (n[k] || 0) + 1;
  });
  return Object.entries(n).map(([k, c]) => `${c} ${k}${c > 1 ? "s" : ""}`).join(" · ");
}

function OpenTradesPanel({ nonIcTrades, openCondors, ltpMap }) {
  const hasNonIc   = nonIcTrades.length > 0;
  const hasCondors = openCondors.length > 0;

  if (!hasNonIc && !hasCondors) {
    return (
      <div style={{
        background: C.bgCard, border: `1px solid ${C.border}`,
        borderRadius: 8, marginBottom: 16, padding: "20px 24px",
        display: "flex", alignItems: "center", gap: 10,
      }}>
        <span style={{ fontSize: 18 }}>🔭</span>
        <div>
          <div style={{ fontSize: 13, fontWeight: 600, color: C.text }}>No open live trades</div>
          <div style={{ fontSize: 11, color: C.textMuted, marginTop: 2 }}>
            Open trades will appear here in real-time as soon as a position is entered
          </div>
        </div>
      </div>
    );
  }

  // Unrealised total spans both the flat trades and the condors' open legs.
  const nonIcUnrealised = nonIcTrades.reduce((acc, t) => acc + (computeUnrealisedPnl(t, ltpMap) ?? 0), 0);
  const condorUnrealised = openCondors.reduce((acc, c) => acc + (c.unrealised ?? 0), 0);
  const condorRealizedBanked = openCondors.reduce((acc, c) => acc + c.realized, 0);
  const totalUnrealised = nonIcUnrealised + condorUnrealised;

  const useCards = nonIcTrades.length <= CARD_FALLBACK_LIMIT;

  return (
    <div style={{
      background: C.bgCard,
      border: `1px solid ${alpha(C.amber, 25)}`,
      borderLeft: `3px solid ${C.amber}`,
      borderRadius: 8, marginBottom: 16, overflow: "hidden",
    }}>
      {/* Header */}
      <div style={{ padding: "12px 16px", borderBottom: `1px solid ${C.borderDim}`,
        display: "flex", justifyContent: "space-between", alignItems: "center",
        background: "rgba(245,158,11,0.05)", flexWrap: "wrap", gap: 8 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ width: 8, height: 8, borderRadius: "50%", background: C.amber,
            animation: "livePulse 1.5s ease-in-out infinite", flexShrink: 0 }} />
          <span style={{ fontSize: 14, fontWeight: 700, color: C.amber }}>
            Open Positions · {nonIcTrades.length + openCondors.length}
            {openCondors.length > 0 && (
              <span style={{ fontSize: 11, fontWeight: 400, color: C.textMuted, marginLeft: 6 }}>
                ({groupKindsLabel(openCondors)})   {/* ── ANALYTICS_GROUPED_20261111 ── */}
              </span>
            )}
          </span>
          <span style={{ fontSize: 10, color: C.textMuted }}>Live tracking · updates every 2s</span>
        </div>
        <div style={{ fontFamily: MONO, fontSize: 14, fontWeight: 700, color: totalUnrealised >= 0 ? C.green : C.red }}>
          Unrealised: {totalUnrealised >= 0 ? "+" : ""}{fmtInr(totalUnrealised)}
          {condorRealizedBanked !== 0 && (
            <span style={{ fontSize: 10, fontWeight: 400, color: C.textMuted, marginLeft: 8 }}>
              ({condorRealizedBanked >= 0 ? "+" : ""}{fmtInr(condorRealizedBanked)} banked on closed legs)   {/* ── ANALYTICS_GROUPED_20261111 ── sign was always "+" */}
            </span>
          )}
        </div>
      </div>

      {/* IC condors first (each a grouped card) */}
      {hasCondors && (
        <div style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12,
          borderBottom: hasNonIc ? `1px solid ${C.borderDim}` : "none" }}>
          {openCondors.map((c) => (
            <CondorCard key={c.groupId} condor={c} ltpMap={ltpMap} defaultExpanded={openCondors.length <= 3} />
          ))}
        </div>
      )}

      {/* Then non-IC open trades: cards ≤6, else table */}
      {hasNonIc && (
        useCards ? (
          <div style={{ padding: 16, display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 14 }}>
            {nonIcTrades.map((t, i) => (
              <OpenTradeCard key={t.trade_id || i} t={t} ltpMap={ltpMap} />
            ))}
          </div>
        ) : (
          <OpenTradesTable trades={nonIcTrades} ltpMap={ltpMap} />
        )
      )}
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────
   Closed Trade Table  (non-IC)
───────────────────────────────────────────────────────────── */
function TradeTable({ trades }) {
  // ── UI_MASK ── mask raw strategy ids for non-admin
  const { loaded: entLoaded, isAdminUi } = useEntitlements();
  const showParams = !entLoaded || isAdminUi;
  const sid = (id) => (showParams ? (id || "—") : stratName(id, false));

  const [sortCol, setSortCol] = useState("entry_time");
  const [sortDir, setSortDir] = useState("desc");

  function toggleSort(col) {
    if (sortCol === col) setSortDir(d => d === "asc" ? "desc" : "asc");
    else { setSortCol(col); setSortDir("desc"); }
  }

  const sorted = useMemo(() => {
    return [...trades].sort((a, b) => {
      let va = a[sortCol] ?? 0;
      let vb = b[sortCol] ?? 0;
      if (sortCol === "_pnl") { va = computePnl(a); vb = computePnl(b); }
      if (typeof va === "string") { va = va.toLowerCase(); vb = (vb ?? "").toLowerCase(); }
      if (va < vb) return sortDir === "asc" ? -1 : 1;
      if (va > vb) return sortDir === "asc" ? 1  : -1;
      return 0;
    });
  }, [trades, sortCol, sortDir]);

  const TH_STYLE = (col) => ({
    padding: "9px 10px", fontSize: 9, fontWeight: 700,
    color: sortCol === col ? C.blue : C.textMuted,
    textTransform: "uppercase", letterSpacing: "0.4px",
    textAlign: "left", borderBottom: `1px solid ${C.border}`,
    whiteSpace: "nowrap", cursor: "pointer", userSelect: "none",
  });
  const TD = { padding: "8px 10px", fontSize: 12, fontFamily: MONO, verticalAlign: "middle" };

  const exitReasonColor = (r) => {
    if (!r) return C.textMuted;
    if (["GTT_TP","TP","EOD_SQUARE_OFF","SuperTrend"].includes(r)) return C.green;
    if (["GTT_SL","SL"].includes(r)) return C.red;
    return C.amber;
  };

  const COLS = [
    { col: "tradingsymbol", label: "Symbol"      },
    { col: "strategy_id",   label: "Strategy"    },
    { col: "slot",          label: "Side"        },
    { col: "trade_direction",label:"Dir"         },
    { col: "entry_price",   label: "Entry ₹"    },
    { col: "exit_price",    label: "Exit ₹"     },
    { col: "qty",           label: "Qty"         },
    { col: "_pnl",          label: "P&L"         },
    { col: "exit_reason",   label: "Reason"      },
    { col: "entry_time",    label: "Entry Time"  },
    { col: "exit_time",     label: "Exit Time"   },
    { col: "entry_time",    label: "Duration"    },
  ];

  return (
    <div style={{ overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead style={{ background: C.bgSurface }}>
          <tr>
            {COLS.map(({ col, label }, ci) => (
              <th key={ci} style={TH_STYLE(col)} onClick={() => toggleSort(col)}>
                {label} {sortCol === col ? (sortDir === "asc" ? "↑" : "↓") : ""}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((t, i) => {
            const pnl      = computePnl(t);
            const isWin    = pnl > 0;
            const side     = extractSide(t.symbol || t.tradingsymbol, t.slot);
            const short    = isShortTrade(t);
            const symbol   = t.tradingsymbol || t.symbol || "—";
            const stratDef = STRATEGIES.find(s => s.id === t.strategy_id);

            return (
              <tr key={t.trade_id || i}
                style={{ background: i % 2 ? C.bgCard : C.bg, borderTop: `1px solid ${C.borderDim}` }}
                onMouseEnter={e => (e.currentTarget.style.background = C.bgSurface)}
                onMouseLeave={e => (e.currentTarget.style.background = i % 2 ? C.bgCard : C.bg)}
              >
                <td style={{ ...TD, color: C.text, fontWeight: 600, whiteSpace: "nowrap" }}><ReplayButton t={t} style={{ marginRight: 8 }} />{symbol}</td>   {/* ── TRADE_REPLAY_LIVE_20261017 ── */}
                <td style={TD}>
                  <span style={{
                    padding: "2px 7px", borderRadius: 3, fontSize: 10, fontWeight: 700,
                    background: stratDef ? `${stratDef.color}20` : C.bgSurface,
                    color: stratDef ? stratDef.color : C.textMuted,
                  }}>{sid(t.strategy_id)}</span>   {/* ── UI_MASK ── */}
                </td>
                <td style={TD}>
                  <span style={{
                    padding: "2px 7px", borderRadius: 3, fontSize: 11, fontWeight: 700,
                    background: side === "CE" ? C.greenBg : side === "PE" ? C.redBg : C.bgSurface,
                    color:      side === "CE" ? C.green   : side === "PE" ? C.red   : C.textMuted,
                  }}>{side}</span>
                </td>
                <td style={TD}>
                  <span style={{
                    padding: "2px 6px", borderRadius: 3, fontSize: 10, fontWeight: 700,
                    background: short ? "rgba(239,68,68,0.15)" : "rgba(16,185,129,0.12)",
                    color:      short ? C.red : C.green,
                  }}>{short ? "↓ SELL" : "↑ BUY"}</span>
                </td>
                <td style={{ ...TD, color: C.textSec }}>{t.entry_price?.toFixed(2) ?? "—"}</td>
                <td style={{ ...TD, color: C.textSec }}>{t.exit_price?.toFixed(2)  ?? "—"}</td>
                <td style={{ ...TD, color: C.textSec }}>{t.qty ?? "—"}</td>
                <td style={{
                  ...TD, textAlign: "right", fontWeight: 700,
                  color:      pnl !== 0 ? (isWin ? C.green : C.red) : C.textMuted,
                  background: pnl !== 0 ? (isWin ? "rgba(16,185,129,0.07)" : "rgba(239,68,68,0.07)") : "transparent",
                }}>
                  {pnl !== 0 ? `${isWin ? "+" : ""}${fmtInr(pnl)}` : "—"}
                </td>
                <td style={TD}>
                  {t.exit_reason && (
                    <span style={{
                      padding: "2px 7px", borderRadius: 3, fontSize: 10, fontWeight: 600,
                      background: isWin ? C.greenBg : C.redBg,
                      color: exitReasonColor(t.exit_reason),
                    }}>{t.exit_reason}</span>
                  )}
                </td>
                <td style={{ ...TD, color: C.textMuted, fontSize: 11, whiteSpace: "nowrap" }}>
                  {fmtDateTime(t.entry_time)}
                </td>
                <td style={{ ...TD, color: C.textMuted, fontSize: 11, whiteSpace: "nowrap" }}>
                  {fmtDateTime(t.exit_time)}
                </td>
                <td style={{ ...TD, color: C.cyan, fontSize: 11 }}>
                  {t.entry_time && t.exit_time ? fmtDuration(t.entry_time, t.exit_time) : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────
   Strategy Multi-Select Chips
───────────────────────────────────────────────────────────── */
function StrategyFilter({ selected, onChange, strategies = STRATEGIES, others = [] }) {   // ── OFF_HIDDEN_20261117 ── others: ids grouped
  const allSelected = selected.length === 0;
  // ── OFF_HIDDEN_20261117 ── (TD-009) 2+ OFF strategies (flat, no trade today) sit under ONE
  // "Others" chip that expands only when clicked. "All" still loads their history.
  const otherSet = new Set(others);
  const otherList = strategies.filter((s) => otherSet.has(s.id));
  const anyOtherSel = otherList.some((s) => selected.includes(s.id));
  const [othersOpen, setOthersOpen] = useState(false);
  const showOthers = othersOpen || anyOtherSel;
  const allOthersSel = otherList.length > 0 && otherList.every((s) => selected.includes(s.id));
  function toggleAllOthers() {
    const ids = otherList.map((s) => s.id);
    onChange(allOthersSel ? selected.filter((id) => !otherSet.has(id))
      : [...selected, ...ids.filter((id) => !selected.includes(id))]);
  }

  function toggleAll() { onChange([]); }

  function toggleStrategy(id) {
    if (selected.includes(id)) {
      const next = selected.filter(s => s !== id);
      onChange(next);
    } else {
      onChange([...selected, id]);
    }
  }

  return (
    <div style={{ display: "flex", gap: 4, flexWrap: "wrap", alignItems: "center" }}>
      <button
        onClick={toggleAll}
        style={{
          padding: "5px 13px", borderRadius: 20, border: `1px solid ${allSelected ? C.text : C.borderDim}`,
          cursor: "pointer", fontSize: 12, fontWeight: allSelected ? 700 : 400, fontFamily: FONT,
          background: allSelected ? C.bgSurface : "transparent",
          color: allSelected ? C.text : C.textMuted,
          transition: "all 0.15s",
        }}
      >
        All
      </button>

      {strategies.filter((s) => !otherSet.has(s.id)).map(s => {
        const active = selected.includes(s.id);
        return (
          <button
            key={s.id}
            onClick={() => toggleStrategy(s.id)}
            title={s.desc}
            style={{
              padding: "5px 13px", borderRadius: 20,
              border:     `1px solid ${active ? s.color : C.borderDim}`,
              cursor:     "pointer", fontSize: 12, fontWeight: active ? 700 : 400, fontFamily: FONT,
              background: active ? `${s.color}20` : "transparent",
              color:      active ? s.color : C.textMuted,
              transition: "all 0.15s",
            }}
          >
            {active && <span style={{ marginRight: 4 }}>✓</span>}
            {s.label}
          </button>
        );
      })}
      {otherList.length > 0 && (   /* ── OFF_HIDDEN_20261117 ── */
        <button data-testid="an-others" aria-expanded={showOthers}
          onClick={() => setOthersOpen((o) => (anyOtherSel ? true : !o))}
          title={`Strategies switched OFF: ${otherList.map((s) => s.label).join(", ")}`}
          style={{ padding: "5px 13px", borderRadius: 20, cursor: "pointer", fontSize: 12, fontFamily: FONT,
            border: `1px solid ${anyOtherSel ? C.text : C.borderDim}`, fontWeight: anyOtherSel ? 700 : 500,
            background: anyOtherSel ? C.bgSurface : "transparent", color: anyOtherSel ? C.text : C.textMuted }}>
          <span style={{ display: "inline-block", marginRight: 5, transform: showOthers ? "rotate(90deg)" : "none", transition: "transform .15s" }}>▸</span>
          Others · {otherList.length}
        </button>
      )}
      {otherList.length > 0 && showOthers && (
        <span data-testid="an-others-group" style={{ display: "inline-flex", gap: 4, flexWrap: "wrap", alignItems: "center",
          padding: 3, borderRadius: 22, border: `1px dashed ${C.borderDim}` }}>
          <button data-testid="an-others-all" aria-pressed={allOthersSel} onClick={toggleAllOthers}
            style={{ padding: "5px 13px", borderRadius: 20, cursor: "pointer", fontSize: 12, fontFamily: FONT,
              border: `1px dashed ${allOthersSel ? C.text : C.borderDim}`, background: allOthersSel ? C.bgSurface : "transparent",
              color: allOthersSel ? C.text : C.textMuted, fontWeight: allOthersSel ? 700 : 400 }}>
            {allOthersSel && <span style={{ marginRight: 4 }}>✓</span>}All others
          </button>
          {otherList.map((s) => {
            const active = selected.includes(s.id);
            return (
              <button key={s.id} onClick={() => toggleStrategy(s.id)} title={s.desc}
                style={{ padding: "5px 13px", borderRadius: 20, cursor: "pointer", fontSize: 12, fontFamily: FONT,
                  border: `1px solid ${active ? s.color : C.borderDim}`, fontWeight: active ? 700 : 400,
                  background: active ? `${s.color}20` : "transparent", color: active ? s.color : C.textMuted }}>
                {active && <span style={{ marginRight: 4 }}>✓</span>}
                {s.label}
              </button>
            );
          })}
        </span>
      )}
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────
   Main Component
───────────────────────────────────────────────────────────── */
// ── ANALYTICS_NO_FLICKER_20261111 ── same rows, same values → keep the old array
function sameTrades(a, b) {
  if (a === b) return true;
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
  try { return JSON.stringify(a) === JSON.stringify(b); } catch { return false; }
}

export default function Analytics() {
  const toast = useToast();
  const { indices } = useMarketData(); // ── INDEX_BADGES_20260827 ── NIFTY/BANKNIFTY header chips

  const isMobile = useIsMobile();   // ── STATEMENT_20261224 ──
  const { allowsStrategy, loaded: entLoaded, isAdminUi } = useEntitlements();
  // ── UI_MASK ── codenames + recipe-free descs for non-admin (fail-open)
  const showParams = !entLoaded || isAdminUi;
  const visibleStrategies = STRATEGIES
    .filter((s) => allowsStrategy(s.id))
    .map((s) => showParams ? s : { ...s, label: stratName(s.id, false), desc: stratName(s.id, false) });

  const offVis = useStrategyVisibility();   // ── OFF_HIDDEN_20261117 ── (TD-009)
  const [trades,           setTrades]           = useState([]);
  const [loading,          setLoading]          = useState(true);
  const [error,            setError]            = useState(null);
  const [preset,           setPreset]           = useState("today");
  const [customFrom,       setCustomFrom]       = useState("");
  const [customTo,         setCustomTo]         = useState("");
  const [selectedStrategies, setSelectedStrategies] = useState([]); // empty = all
  const [activeTab,        setActiveTab]        = useState("trades");
  const [statementPick,    setStatementPick]    = useState({ month: "", book: "LIVE" });   // ── STATEMENT_20261224 ── kept here: the tab goes away while a new range loads
  const [ltpMap,           setLtpMap]           = useState({});
  // ── TRADE_REPLAY_LIVE_20261017 ── admin-only replay (fail-closed until the licence read)
  const canReplay = entLoaded && isAdminUi;
  const [replayKey, setReplayKey] = useState(null);
  const replayCtx = useMemo(() => (canReplay ? { open: setReplayKey } : null), [canReplay]);
  const replayNavKeys = useMemo(
    () => [...trades].sort((a, b) => (a.entry_time || 0) - (b.entry_time || 0)).map(replayRowKey),
    [trades]
  );

  const containerRef = useRef(null);
  const [chartWidth, setChartWidth] = useState(800);

  useEffect(() => {
    if (!containerRef.current) return;
    const ro = new ResizeObserver(([e]) =>
      setChartWidth(Math.max(300, e.contentRect.width - 32))
    );
    ro.observe(containerRef.current);
    setChartWidth(Math.max(300, containerRef.current.offsetWidth - 32));
    return () => ro.disconnect();
  }, []);

  // LTP poll every 2s for open trade unrealised P&L
  useEffect(() => {
    let alive = true;
    async function poll() {
      while (alive) {
        try {
          const res = await fetch(`${getApiBase()}/ltp_snapshot`);
          if (res.ok) {
            const data = await res.json();
            if (data && typeof data === "object") {
              const normalized = {};
              Object.entries(data).forEach(([symbol, price]) => {
                normalized[symbol.replace(/\s+/g, "").toUpperCase()] = price;
              });
              // ── ANALYTICS_NO_FLICKER_20261111 ── only re-render when a price moved
              setLtpMap((prev) => {
                const ks = Object.keys(normalized);
                if (ks.length === Object.keys(prev).length && ks.every((k) => prev[k] === normalized[k])) return prev;
                return normalized;
              });
            }
          }
        } catch {}
        await new Promise(r => setTimeout(r, 2000));
      }
    }
    poll();
    return () => { alive = false; };
  }, []);

  // ── ANALYTICS_NO_FLICKER_20261111 ── the 10 s refresh used to set
  // loading=true, which swapped the whole page for "Loading trades…" and
  // back (a visible flash, scroll jump, and every expanded card collapsed).
  // Background refreshes now keep the page as it is; the spinner shows only
  // on the first load and when the range / strategy filter changes.
  const loadedOnce = useRef(false);
  const filterKey = `${preset}|${customFrom}|${customTo}|${selectedStrategies.join(",")}`;
  const lastFilterKey = useRef(null);
  const fetchTrades = useCallback(async () => {
    const background = loadedOnce.current && lastFilterKey.current === filterKey;
    lastFilterKey.current = filterKey;
    if (!background) setLoading(true);
    setError(null);
    try {
      let fromTs, toTs;

      if (preset === "custom") {
        fromTs = customFrom ? istMidnight(customFrom) : null;           // ── STATEMENT_20261224 ── IST days, the last one whole
        toTs   = customTo   ? istMidnight(customTo) + 86400 : null;
      } else {
        const r = getPresetRange(preset);
        fromTs  = r.from;
        toTs    = r.to;
      }

      let allTrades = [];

      const strategyIds = selectedStrategies.length > 0 ? selectedStrategies : [null];

      await Promise.all(strategyIds.map(async (sid) => {
        const p = new URLSearchParams();
        if (fromTs) p.set("from_ts",    String(fromTs));
        if (toTs)   p.set("to_ts",      String(toTs));
        if (sid)    p.set("strategy_id", sid);
        p.set("include_open", "true");
        p.set("day_by", "exit");   // ── STATEMENT_20261224 ── (DEF-247) closed trades by the day they closed

        const res = await fetch(`${getApiBase()}/trades/history?${p}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (Array.isArray(data)) allTrades.push(...data);
      }));

      const seen = new Set();
      allTrades = allTrades.filter(t => {
        if (!t.trade_id) return true;
        if (seen.has(t.trade_id)) return false;
        seen.add(t.trade_id);
        return true;
      });

      setTrades((prev) => (sameTrades(prev, allTrades) ? prev : allTrades));   // ── ANALYTICS_NO_FLICKER_20261111 ── no re-render when nothing changed
      loadedOnce.current = true;
    } catch (e) {
      // a failed background refresh keeps the last good data on screen
      if (!background) { setError(e.message); setTrades([]); }
    } finally {
      if (!background) setLoading(false);
    }
  }, [preset, customFrom, customTo, selectedStrategies, filterKey]);

  useEffect(() => {
    fetchTrades();
    const iv = setInterval(fetchTrades, preset === "today" ? 10_000 : 60_000);
    return () => clearInterval(iv);
  }, [fetchTrades, preset]);

  /* ── Split trades into IC vs non-IC, then group IC by condor ──────
     IMPORTANT (mixed-state condors): a condor goes to the OPEN panel if ANY
     leg is still open, and to the CLOSED section only when fully closed.
     Non-IC keeps the exact original open/closed split. */

  const nonIcOpen = useMemo(
    () => trades.filter(t => t.in_range !== false && !isICRow(t) && t.state !== "CLOSED" && t.exit_time == null),
    [trades]
  );
  const nonIcClosed = useMemo(
    () => trades.filter(t => t.in_range !== false && !isICRow(t) && t.state === "CLOSED" && t.exit_price != null),
    [trades]
  );

  const icRows = useMemo(() => trades.filter(isICRow), [trades]);
  const allCondors = useMemo(() => buildCondors(icRows, ltpMap), [icRows, ltpMap]);
  const openCondors   = useMemo(() => allCondors.filter(c => !c.isFullyClosed), [allCondors]);
  const closedCondors = useMemo(() => allCondors.filter(c =>  c.isFullyClosed), [allCondors]);

  // Metrics still run on the full closed-LEG set (IC legs included at leg
  // granularity, exactly as every other strategy). This keeps KPI/equity math
  // strategy-agnostic and unchanged.
  const metrics = useMemo(() => computeMetrics(trades), [trades]);

  const { maxBdTrades, maxBdPnL } = useMemo(() => {
    if (!metrics) return { maxBdTrades: 1, maxBdPnL: 1 };
    const all = [...metrics.dayBreakdown, ...metrics.instrBreakdown, ...metrics.sideBreakdown];
    return {
      maxBdTrades: Math.max(...all.map(d => d.trades), 1),
      maxBdPnL:    Math.max(...all.map(d => Math.max(d.profit, Math.abs(d.loss))), 1),
    };
  }, [metrics]);

  const closedCountDisplay = nonIcClosed.length + closedCondors.length;
  const openCountDisplay   = nonIcOpen.length + openCondors.length;

  /* ── Styles ─────────────────────────────────────────────── */
  const presetBtn = (k) => ({
    padding: "5px 13px", borderRadius: 5, border: "none", cursor: "pointer",
    fontSize: 12, fontWeight: preset === k ? 600 : 400, fontFamily: FONT,
    background:    preset === k ? C.bgSurface : "transparent",
    color:         preset === k ? C.text      : C.textMuted,
    borderBottom:  preset === k ? `2px solid ${C.amber}` : "2px solid transparent",
    transition:    "all 0.15s",
  });

  const tabBtn = (k) => ({
    padding: "7px 18px", borderRadius: 6, border: "none", cursor: "pointer",
    fontSize: 13, fontWeight: 600, fontFamily: FONT,
    background: activeTab === k ? C.blue : "transparent",
    color:      activeTab === k ? "#fff" : C.textMuted,
    transition: "all 0.15s",
  });

  const dateInput = {
    padding: "5px 9px", borderRadius: 5,
    border: `1px solid ${C.border}`, background: C.bgCard,
    color: C.text, fontSize: 12, fontFamily: FONT,
  };

  // Total unrealised across non-IC open + open condors' open legs.
  const totalUnrealised =
    nonIcOpen.reduce((acc, t) => acc + (computeUnrealisedPnl(t, ltpMap) ?? 0), 0) +
    openCondors.reduce((acc, c) => acc + (c.unrealised ?? 0), 0);

  return (
    <div style={{ padding: 24, background: C.page, color: C.text, minHeight: "100vh", fontFamily: FONT }}>   {/* ── THEME_KOLAM_P2_20260906 ── */}

      {/* ── Page Header ──────────────────────────────────────── */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 20, flexWrap: "wrap", gap: 12 }}>
        <div>
          <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700 }}>Performance Analytics</h1>
          <p style={{ margin: "4px 0 0", fontSize: 12, color: C.textMuted }}>
            {openCountDisplay > 0 && (
              <span style={{
                marginRight: 10,
                padding: "2px 8px", borderRadius: 12, fontSize: 11, fontWeight: 700,
                background: C.amberBg, color: C.amber,
                border: `1px solid ${alpha(C.amber, 25)}`,
              }}>
                ● {openCountDisplay} open · {totalUnrealised >= 0 ? "+" : ""}{fmtInr(totalUnrealised)} unrealised
              </span>
            )}
            {metrics
              ? `${metrics.totalTrades} closed · P&L before charges: ${metrics.totalPnL >= 0 ? "+" : ""}${fmtInr(metrics.totalPnL)} · after charges: ${metrics.netAfterCharges >= 0 ? "+" : ""}${fmtInr(metrics.netAfterCharges)}`   /* ── ANALYTICS_SIGN_20261222 ── fmtInr carries the minus · ── ANALYTICS_GROSS_PNL_20261209 ── */
              : "Select a date range to analyse your performance"}
          </p>
        </div>

        {/* ── INDEX_BADGES_20260827 ── right group: index chips + CSV export */}
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <MarketBadge name="NIFTY"     data={indices.NIFTY}     />
        <MarketBadge name="BANKNIFTY" data={indices.BANKNIFTY} />
        <button
          disabled={!metrics}
          onClick={() => {
            if (!metrics) return;
            const rows = metrics.closedTrades.map(t => ({
              Symbol:      t.tradingsymbol || t.symbol,
              Strategy:    t.strategy_id,
              Group:       t.group_id || "",
              Leg:         t.trade_class || "",
              Side:        extractSide(t.symbol || t.tradingsymbol, t.slot),
              Direction:   isShortTrade(t) ? "SHORT" : "LONG",
              Entry:       t.entry_price,
              Exit:        t.exit_price,
              Qty:         t.qty,
              PnL:         computePnl(t),
              Charges:     t.total_charges ?? "",   // ── ANALYTICS_GROSS_PNL_20261209 ── booked, or modelled when Charges Est = Y
              "Net PnL":   t.net_pnl ?? "",
              "Charges Est": t.charges_est ? "Y" : "",
              Reason:      t.exit_reason,
              "Entry Time": t.entry_time ? fmtDateTime(t.entry_time) : "",
              "Exit Time":  t.exit_time  ? fmtDateTime(t.exit_time)  : "",
              Duration:    t.entry_time && t.exit_time ? fmtDuration(t.entry_time, t.exit_time) : "",
            }));
            exportToCSV(rows, generateFilename("analytics_export", "csv"));
            toast.success("Exported", `${rows.length} trades downloaded`);
          }}
          style={{
            padding: "8px 16px", borderRadius: 6, border: `1px solid ${C.border}`,
            background: C.bgCard, color: metrics ? C.text : C.textMuted,
            fontSize: 13, fontWeight: 600, cursor: metrics ? "pointer" : "not-allowed",
            opacity: metrics ? 1 : 0.4,
          }}
        >
          📄 Export CSV
        </button>
        </div>{/* ── INDEX_BADGES_20260827 ── end right group */}
      </div>

      {/* ── Controls ────────────────────────────────────────── */}
      <div style={{
        background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8,
        padding: "12px 16px", marginBottom: 20,
        display: "flex", flexDirection: "column", gap: 12,
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <div style={{ display: "flex", gap: 2, background: C.bg, padding: 3, borderRadius: 7, border: `1px solid ${C.borderDim}`, maxWidth: "100%", overflowX: "auto" /* ── PHONE_FIT_20261215 ── */ }}>
            {[
              ["today",     "Today"],
              ["yesterday", "Yesterday"],
              ["week",      "This Week"],
              ["month",     "This Month"],
              ["all",       "All Time"],
              ["custom",    "Custom"],
            ].map(([k, label]) => (
              <button key={k} onClick={() => setPreset(k)} style={presetBtn(k)}>{label}</button>
            ))}
          </div>

          {preset === "custom" && (
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <input type="date" value={customFrom} onChange={e => setCustomFrom(e.target.value)} style={dateInput} />
              <span style={{ color: C.textMuted, fontSize: 12 }}>→</span>
              <input type="date" value={customTo}   onChange={e => setCustomTo(e.target.value)}   style={dateInput} />
            </div>
          )}

          {preset === "today" && (
            <div style={{
              display: "flex", alignItems: "center", gap: 5, fontSize: 10, fontWeight: 700,
              color: C.blue, padding: "3px 10px", borderRadius: 12,
              background: C.blueBg, border: `1px solid rgba(59,130,246,0.3)`,
            }}>
              <span style={{ width: 6, height: 6, borderRadius: "50%", background: C.blue, animation: "livePulse 2s infinite" }} />
              LIVE · 10s
            </div>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <span style={{ fontSize: 10, color: C.textMuted, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.6px", flexShrink: 0 }}>
            Strategy:
          </span>
          <StrategyFilter selected={selectedStrategies} onChange={setSelectedStrategies}
                strategies={visibleStrategies}
                others={splitOthers(visibleStrategies, offVis.isHidden, (x) => x.id)[1].map((x) => x.id)} />   {/* ── OFF_HIDDEN_20261117 ── */}
          {selectedStrategies.length > 0 && (
            <button
              onClick={() => setSelectedStrategies([])}
              style={{
                padding: "3px 8px", borderRadius: 5, border: `1px solid ${C.borderDim}`,
                background: "transparent", color: C.textMuted, fontSize: 11, cursor: "pointer",
              }}
            >
              Clear ✕
            </button>
          )}
        </div>
        {/* ── STATEMENT_20261224 ── (DEF-247) which day a trade is on */}
        <div style={{ fontSize: 11, color: C.textMuted }}>
          A closed trade counts on the day it closed, as on the Dashboard. An open trade shows on the day it was entered.
        </div>
      </div>

      {/* ── Content ─────────────────────────────────────────── */}
      {loading ? (
        <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: 300, color: C.textMuted, gap: 10 }}>
          <div style={{ width: 18, height: 18, border: `2px solid ${C.border}`, borderTopColor: C.blue, borderRadius: "50%", animation: "spin 0.8s linear infinite" }} />
          Loading trades…
        </div>
      ) : error ? (
        <div style={{ padding: 20, background: C.bgCard, borderRadius: 8, border: `1px solid ${C.border}` }}>
          <p style={{ color: C.red, margin: 0, fontSize: 13 }}>
            ⚠ Failed to load: {error}
          </p>
          <p style={{ color: C.textMuted, margin: "6px 0 0", fontSize: 12 }}>
            Make sure the <code>/trades/history</code> endpoint supports <code>include_open=true</code> and <code>trade_direction</code> is returned.
          </p>
        </div>
      ) : (
        <>
          {/* ── KPI Grid — only when there are closed trades ─── */}
          {metrics ? (
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "repeat(2, minmax(0, 1fr))" : "repeat(4,1fr)", gap: 10, marginBottom: 20 }}>   {/* ── STATEMENT_20261224 ── four columns pushed the page past a phone's edge */}
              <KpiCard
                label="Winning Probability"
                value={fmtPct(metrics.winRate)}
                sub={`${metrics.wins}W  /  ${metrics.losses}L  /  ${metrics.totalTrades} total`}
                color={metrics.winRate >= 50 ? C.green : C.red}
              />
              <KpiCard
                label="Win / Loss Ratio"
                value={`${metrics.wins} : ${metrics.losses}`}
                sub={`Profit Factor: ${metrics.profitFactor === Infinity ? "∞" : metrics.profitFactor.toFixed(2)}×`}
                color={C.text}
              />
              <KpiCard
                label="Risk Per Trade"
                value={fmtPct(metrics.riskPerTrade)}
                sub="Avg Loss ÷ Avg Win"
                color={metrics.riskPerTrade <= 60 ? C.green : metrics.riskPerTrade <= 100 ? C.amber : C.red}
              />
              <KpiCard
                label="Max Drawdown"
                value={fmtInr(metrics.maxDrawdown)}
                sub={`${metrics.maxDrawdownDays} days below peak`}
                color={C.red}
              />
              <SplitKpi
                label="Avg Profit  /  Avg Loss"
                left={{ label: "Avg Profit", value: fmtInr(metrics.avgWin),           color: C.green }}
                right={{ label: "Avg Loss",  value: fmtInr(Math.abs(metrics.avgLoss)), color: C.red  }}
              />
              <SplitKpi
                label="Win Streak  /  Loss Streak"
                left={{ label: "Best Win",   value: `${metrics.bestWinStreak} trades`,  color: C.green }}
                right={{ label: "Worst Loss", value: `${metrics.bestLossStreak} trades`, color: C.red  }}
              />
              <SplitKpi
                label="MAX Profit  /  MAX Loss"
                left={{ label: "Best Trade",  value: fmtInr(metrics.maxProfit),          color: C.green }}
                right={{ label: "Worst Trade", value: fmtInr(Math.abs(metrics.maxLoss)), color: C.red  }}
              />
              <KpiCard
                label="P&L before charges"
                value={`${metrics.totalPnL >= 0 ? "+" : ""}${fmtInr(metrics.totalPnL)}`}
                sub={`Charges ${metrics.chargesEst ? "≈" : ""}${fmtInr(metrics.totalCharges)} · After ${metrics.netAfterCharges >= 0 ? "+" : ""}${fmtInr(metrics.netAfterCharges)}`}
                color={metrics.totalPnL >= 0 ? C.green : C.red}
              />
            </div>
          ) : (
            !openCountDisplay && (
              <div style={{ background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8, padding: "50px 24px", textAlign: "center", marginBottom: 20 }}>
                <div style={{ fontSize: 36, marginBottom: 12, opacity: 0.4 }}>📊</div>
                <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 6 }}>No closed trades in this period</div>
                <div style={{ fontSize: 13, color: C.textMuted }}>Try a wider date range, or check your strategy filter.</div>
              </div>
            )
          )}

          {/* ── Tabs ──────────────────────────────────────────── */}
          <div style={{
            display: "flex", gap: 4, marginBottom: 14,
            background: C.bgCard, padding: 4, borderRadius: 8,
            border: `1px solid ${C.border}`, width: "fit-content", maxWidth: "100%", overflowX: "auto",   /* ── PHONE_FIT_20261215 ── */
          }}>
            {[
              ["trades",    `📋 Trades (${closedCountDisplay})${openCountDisplay ? ` · ${openCountDisplay} open` : ""}`],
              ["overview",  "📈 Equity Curve"],
              ["breakdown", "📊 Breakdown"],
              ["monthly",   "📅 Monthly"],
              ["statement", "🧾 Statement"],   // ── STATEMENT_20261224 ── (TD-345) every licence: its own trades, codenames only
              ...(entLoaded && isAdminUi ? [["slippage",  "💸 Slippage"]] : []),   // ── SLIP_VIEW_20261031 ── ── SLIP_SOURCE_20261217 ── admin only
              ...(entLoaded && isAdminUi ? [["trust", "🔎 Trust"]] : []),   // ── TRUST_VIEW_20261217 ── admin only, fail-closed
              ...(entLoaded && isAdminUi ? [["gaprisk", "🌙 Gap risk"]] : []),   // ── GAP_RISK_20261218 ── admin only, fail-closed
            ].map(([k, label]) => (
              <button key={k} onClick={() => setActiveTab(k)} style={tabBtn(k)}>{label}</button>
            ))}
          </div>

          {/* ── Equity Curve ──────────────────────────────────── */}
          {/* ── SLIP_VIEW_20261031 ── live fills vs the LTP when each order was sent */}
          {activeTab === "slippage" && entLoaded && isAdminUi && <SlippagePanel />}
          {/* ── TRUST_VIEW_20261217 ── LIVE against the backtest: slippage and the gap (admin only) */}
          {activeTab === "trust" && entLoaded && isAdminUi && <TrustPanel />}
          {/* ── GAP_RISK_20261218 ── what the open positions lose on an overnight gap (admin only) */}
          {activeTab === "gaprisk" && entLoaded && isAdminUi && <GapRiskPanel />}

          {/* ── STATEMENT_20261224 ── (TD-345) one month's result, the return on capital, CSV and print */}
          {activeTab === "statement" && <StatementPanel pick={statementPick} setPick={setStatementPick} />}

          {activeTab === "overview" && (
            metrics ? (
              <div ref={containerRef} style={{ background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8, padding: 16 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                  <span style={{ fontSize: 14, fontWeight: 600 }}>Equity Curve</span>
                  <div style={{ display: "flex", gap: 20, fontSize: 11, color: C.textMuted }}>
                    <span>Start: ₹0</span>
                    <span style={{ color: metrics.totalPnL >= 0 ? C.green : C.red, fontWeight: 700 }}>
                      End: {metrics.totalPnL >= 0 ? "+" : ""}{fmtInr(metrics.totalPnL)}
                    </span>
                    <span>
                      <span style={{ display: "inline-block", width: 10, height: 10, background: "rgba(239,68,68,0.2)", borderRadius: 2, marginRight: 4 }} />
                      Drawdown zones
                    </span>
                  </div>
                </div>
                <EquityCurve data={metrics.equityCurve} width={chartWidth} height={240} />
              </div>
            ) : (
              <div style={{ background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8, padding: "60px 0", textAlign: "center", color: C.textMuted, fontSize: 13 }}>
                No closed trades to chart
              </div>
            )
          )}

          {/* ── Breakdown ─────────────────────────────────────── */}
          {activeTab === "breakdown" && (
            metrics ? (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
                <BreakdownPanel title="Day of Week" items={metrics.dayBreakdown}   maxTrades={maxBdTrades} maxPnL={maxBdPnL} />
                <BreakdownPanel title="Instruments" items={metrics.instrBreakdown} maxTrades={maxBdTrades} maxPnL={maxBdPnL} />
                <BreakdownPanel title="CE  vs  PE"  items={metrics.sideBreakdown}  maxTrades={maxBdTrades} maxPnL={maxBdPnL} />
              </div>
            ) : (
              <div style={{ background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8, padding: "60px 0", textAlign: "center", color: C.textMuted, fontSize: 13 }}>
                No closed trades to analyse
              </div>
            )
          )}

          {/* ── Monthly ───────────────────────────────────────── */}
          {activeTab === "monthly" && (
            <div style={{ background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8, padding: 20 }}>
              <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 16 }}>Monthly P&L</div>
              {metrics ? <MonthlyGrid data={metrics.monthlyPnL} /> : (
                <div style={{ color: C.textMuted, fontSize: 13, textAlign: "center", padding: "40px 0" }}>No data</div>
              )}
            </div>
          )}

          {/* ── Trades Tab ────────────────────────────────────── */}
          {activeTab === "trades" && (
            <ReplayCtx.Provider value={replayCtx}><div>   {/* ── TRADE_REPLAY_LIVE_20261017 ── */}
              {/* Open Live Trades section — always shown first */}
              <div style={{ marginBottom: 6 }}>
                <div style={{ fontSize: 13, fontWeight: 700, color: C.amber, marginBottom: 8, display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ width: 7, height: 7, borderRadius: "50%", background: C.amber, animation: "livePulse 1.5s infinite", display: "inline-block" }} />
                  Open Live Trades
                </div>
                <OpenTradesPanel nonIcTrades={nonIcOpen} openCondors={openCondors} ltpMap={ltpMap} />
              </div>

              {/* Closed IC Condors (fully-closed only) */}
              {closedCondors.length > 0 && (
                <div style={{ marginBottom: 16 }}>
                  <div style={{ fontSize: 13, fontWeight: 700, color: C.indigo, marginBottom: 8, display: "flex", alignItems: "center", gap: 8 }}>
                    <span style={{ width: 7, height: 7, borderRadius: 2, background: C.indigo, display: "inline-block" }} />
                    Closed grouped positions · {closedCondors.length}   {/* ── ANALYTICS_GROUPED_20261111 ── */}
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    {closedCondors.map((c) => (
                      <CondorCard key={c.groupId} condor={c} ltpMap={ltpMap} />
                    ))}
                  </div>
                </div>
              )}

              {/* Closed Trades section (non-IC) */}
              <div style={{ background: C.bgCard, border: `1px solid ${C.border}`, borderRadius: 8, overflow: "hidden" }}>
                <div style={{ padding: "12px 16px", borderBottom: `1px solid ${C.border}`, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontSize: 14, fontWeight: 600 }}>Closed Trades · {nonIcClosed.length}</span>
                  <span style={{ fontSize: 11, color: C.textMuted }}>Click column header to sort</span>
                </div>
                {nonIcClosed.length > 0 ? (
                  <TradeTable trades={nonIcClosed} />
                ) : (
                  <div style={{ padding: "40px 24px", textAlign: "center", color: C.textMuted, fontSize: 13 }}>
                    No closed trades in this period
                  </div>
                )}
              </div>
            </div></ReplayCtx.Provider>
          )}
        </>
      )}

      {/* ── TRADE_REPLAY_LIVE_20261017 ── full-screen replay (admin only; fixed overlay) */}
      {canReplay && replayKey != null && (
        <TradeReplay runId="live:analytics" tradeId={replayKey} navKeys={replayNavKeys} sourceLabel="Analytics"
          fetchUrl={(k) => `${getApiBase()}/api/replay/trade?scope=analytics&key=${encodeURIComponent(k)}`}
          onClose={() => setReplayKey(null)} />
      )}

      <style>{`
        @keyframes livePulse { 0%,100%{opacity:1} 50%{opacity:0.4} }
        @keyframes spin       { to{transform:rotate(360deg)} }
      `}</style>
    </div>
  );
}