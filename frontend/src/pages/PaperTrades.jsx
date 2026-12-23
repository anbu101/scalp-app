import React, { useEffect, useState, useMemo, useCallback, useRef } from "react";
import { useIsMobile } from "../hooks/useIsMobile";
import { LoadingAnimations, FullPageLoader, EmptyState } from "../components/LoadingStates";
import { useToast } from "../components/ToastNotifications";
import { exportToCSV, generateFilename } from "../utils/export";
import { useEntitlements } from "../hooks/useEntitlements";      // ── UI_MASK ──
import { stratName } from "../strategies/displayNames";           // ── UI_MASK ──
import { getApiBase } from "../api/base";
import { colors, spacing, typography, pnlStyle, alpha } from "../tokens";   // ── THEME_PHASE1_20260831 ── alpha()
import { useMarketData } from "../context/MarketDataContext"; // ── INDEX_BADGES_20260827 ──
import MarketBadge from "../components/MarketBadge";
import TradeReplay from "../components/replay/TradeReplay";   // ── TRADE_REPLAY_LIVE_20261017 ──
import LiveSizer from "../components/LiveSizer";   // ── LIVE_SIZER_20261024 ── suggest-only lot sizer
import MarginLog from "../components/MarginLog";   // ── MARGIN_LOG_20261016 ──            // ── INDEX_BADGES_20260827 ──
import { useStrategyVisibility, splitOthers } from "../hooks/useStrategyVisibility";   // ── OFF_HIDDEN_20261117 ── (TD-009)

// ── TRADE_REPLAY_LIVE_20261017 ── the page's own row id (same fallback as the row keys below)
const replayRowKey = (t) => String(t.paper_trade_id ?? `${t.entry_time}_${t.symbol}`);

/* ─────────────────────────────────────────────
   Table style constants
───────────────────────────────────────────── */
const TH = {
  padding: "9px 8px",
  textAlign: "left",
  ...typography.label,
  color: colors.text.muted,
  borderBottom: `2px solid ${colors.border.light}`,
  fontWeight: 600,
  whiteSpace: "nowrap",
};
const TD = { padding: "8px 8px", ...typography.bodyMedium, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" };
// NIFTY options lot size (used to derive actual lots from stored qty).
const LOT_SIZE = 65;
const TH_COMPACT = { ...TH, width: "1px" };

/* ─────────────────────────────────────────────
   Helpers
───────────────────────────────────────────── */

function normalizeSymbol(sym) {
  if (!sym) return sym;
  return sym.replace(/\s+/g, "").toUpperCase();
}

// ── CHANGE 1: added HA_V1 and HA mappings ──
const STRATEGY_DISPLAY = {
  "SCALP_V1": "SCALP V1",
  "SCALP V1": "SCALP V1",
  "1M_SCALP":  "SCALP V1",
  "SCALP V2":  "SCALP V2",
  "SCALP_V3":  "SCALP V3",
  "SCALP V3":  "SCALP V3",
  "SCALP_V4":  "SCALP V4",
  "SCALP V4":  "SCALP V4",
  "SCALP_V5":  "SCALP V5",
  "SCALP V5":  "SCALP V5",
  "IC_V1":     "IC V1",
  "IC V1":     "IC V1",
  "IC_V2":     "IC V2",
  "IC V2":     "IC V2",
  "IC_V4":     "IC V4",    // ── IC4_ICEFIELD_20261211 ──
  "IC V4":     "IC V4",
  "BB_V1":     "BB",
  "BB_V2":     "BB V2",    // ← add — separate tab, or use "BB" to merge
  "BB":        "BB",
  "BB V2":     "BB V2",    // ← add variant
  "HA_V1":     "HA",
  "HA":        "HA",
  "TMA_V1":    "TMA V1",   // ── TMA_V1 ──
  "TMA V1":    "TMA V1",   // ── TMA_V1 ──
  "TMA_V2":    "TMA V2",   // ── TMA_V2 ──
  "VET_V1":    "VET V1",   // ── VET_V1 ──
  "ORB_V1":    "ORB V1",   // ── ORB_V1 ──
  "EMC_V1":    "EMC V1",   // ── EMC_V1_LIVE_20261011 ──
  "BRK_V1":    "BRK V1",   // ── BRK_V1 ──
  "TMA V2":    "TMA V2",   // ── TMA_V2 ──
  "TSG_V1":    "TSG V1",   // ── TSG_V1 ──
  "TSG V1":    "TSG V1",   // ── TSG_V1 ──
  "TSG_V2":    "TSG V2",   // ── TSG_V2_20261216 ──
  "TSG V2":    "TSG V2",
};

function displayStrategyName(rawName) {
  if (!rawName) return "—";
  return STRATEGY_DISPLAY[rawName] ?? rawName;
}

// ── UI_MASK BEGIN ── canonical display name → strategy_id → codename.
// Applied ONLY at render/export time; every internal comparison (tab values,
// matchesStrategy, chip color logic, charge direction) keeps the canonical
// name, so filtering and math are byte-identical for admin and non-admin.
const CANON_TO_ID = {
  "SCALP V1": "SCALP_V1", "SCALP V2": "SCALP_V2", "SCALP V3": "SCALP_V3",
  "SCALP V4": "SCALP_V4", "SCALP V5": "SCALP_V5",
  "IC V1": "IC_V1", "IC V2": "IC_V2", "IC V4": "IC_V4",
  "BB": "BB_V1", "BB V1": "BB_V1", "BB V2": "BB_V2", "HA": "HA_V1",
  "TMA V1": "TMA_V1", "TMA V2": "TMA_V2", "TSG V1": "TSG_V1", "TSG V2": "TSG_V2",
  "VET V1": "VET_V1",
  "ORB V1": "ORB_V1",
  "EMC V1": "EMC_V1",   // ── EMC_V1_LIVE_20261011 ──
  "BRK V1": "BRK_V1",   // ── BRK_V1 ──
};
function maskCanon(canon) {
  const id = CANON_TO_ID[canon];
  return id ? stratName(id, false) : "Legacy";
}
// ── UI_MASK END ──

const SCALP_STRATEGY_IDS = new Set(["SCALP_V1", "SCALP V1", "1M_SCALP"]);
const isScalpStrategy = (name) => SCALP_STRATEGY_IDS.has(name || "");

// ── CHANGE 2: HA also trades CE/PE sides ──
// Used to decide whether to show the Side column and SideBadge.
const SIDE_STRATEGY_IDS = new Set([
  "SCALP_V1", "SCALP V1", "1M_SCALP",
  "SCALP_V3", "SCALP V3",
  "SCALP_V4", "SCALP V4",
  "SCALP_V5", "SCALP V5",
  "HA_V1", "HA",           // ← NEW
  "IC_V1", "IC V1",        // ← IC legs carry side CE/PE (L1/L3=CE, L2/L4=PE)
  "IC_V2", "IC V2",        // ── IC_SPLIT ── same leg template
  "IC_V4", "IC V4",        // ── IC4_ICEFIELD_20261211 ──
  "TMA_V1", "TMA V1",      // ── TMA_V1 ── both legs carry side CE/PE
  "TMA_V2", "TMA V2",      // ── TMA_V2 ── same 2-leg spread shape
  "VET_V1", "VET V1",      // ── VET_V1 ── legs carry side CE/PE (main + wing)
  "ORB_V1", "ORB V1",      // ── ORB_V1 ── single long leg, side CE/PE
  "EMC_V1", "EMC V1",      // ── EMC_V1_LIVE_20261011 ── single long leg, side CE/PE
  "BRK_V1", "BRK V1",      // ── BRK_V1 ── the bought leg carries side CE/PE
  "TSG_V1", "TSG V1",      // ── TSG_V1 ── all 4 legs carry side CE/PE
  "TSG_V2", "TSG V2",   // ── TSG_V2_20261216 ──
]);
const hasSideColumn = (name) => SIDE_STRATEGY_IDS.has(name || "");

/* ─────────────────────────────────────────────
   NSE Index Options charges (Zerodha)
   LOCKED v4 — verified against https://zerodha.com/charges/ on 06-Jun-2026
   (F&O – Options, NSE column)

   MUST stay identical to backend zerodha_charges.py:
     - STT sell        0.0015      (0.15% of SELL-LEG premium, post 01-Apr-2026)
     - Exchange (txn)  0.0003553   (NSE options 0.03553% of premium turnover)
     - SEBI            0.000001    (₹10 / crore)
     - Stamp (buy)     0.00003     (0.003% of buy premium)
     - GST             0.18 × (brokerage + exchange + SEBI)
     - Brokerage       ₹40         (₹20 × 2)

   DIRECTION (v4): STT is on the SELL leg of the round trip.
     - LONG  (buyer:  BB, BB V2, HA)   -> sells to close -> STT on exit_price
     - SHORT (seller: SCALP V1/V2)     -> sold first     -> STT on entry_price
   Exchange / SEBI / stamp / GST are turnover-based and direction-neutral.
───────────────────────────────────────────── */
const ZCHARGES = {
  BROKERAGE: 40,        // ₹20 × 2
  STT_SELL:  0.0015,    // sell-leg premium
  EXCHANGE:  0.0003553, // turnover (buy + sell premium)
  SEBI:      0.000001,  // turnover
  STAMP:     0.00003,   // buy premium
  GST:       0.18,      // on (brokerage + exchange + SEBI)
};

// direction: "SHORT" => STT on entry leg; anything else ("LONG"/undefined) => STT on exit leg.
function calcCharges(entryPrice, exitPrice, qty, direction = "LONG") {
  if (!entryPrice || !exitPrice || !qty) return 0;
  const buyVal   = entryPrice * qty;
  const sellVal  = exitPrice  * qty;
  const turnover = buyVal + sellVal;

  // STT on the sell leg: SHORT sold at entry, LONG sells at exit.
  const sttLegVal = (direction === "SHORT" ? entryPrice : exitPrice) * qty;

  const brokerage      = ZCHARGES.BROKERAGE;
  const stt            = ZCHARGES.STT_SELL * sttLegVal;
  const exchangeCharge = ZCHARGES.EXCHANGE * turnover;
  const sebi           = ZCHARGES.SEBI     * turnover;
  const stampDuty      = ZCHARGES.STAMP    * buyVal;
  const gst            = ZCHARGES.GST * (brokerage + exchangeCharge + sebi);

  return Math.round(
    (brokerage + stt + exchangeCharge + sebi + stampDuty + gst) * 100
  ) / 100;
}

// Non-today stamps already render with the date, which is what positional
// strategies (TMA/IC carries) need — do not "simplify" this to time-only.
function formatTimestamp(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const today = new Date();
  const isToday = d.toDateString() === today.toDateString();
  if (isToday) {
    return d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  }
  return d.toLocaleString("en-IN", { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
}

/* ─────────────────────────────────────────────
   Small reusable components
───────────────────────────────────────────── */

function Card({ children, style, elevated }) {
  return (
    <div style={{
      background:  elevated ? colors.bg.tertiary : colors.bg.secondary,
      border:      `1px solid ${colors.border.light}`,
      borderRadius: 8,
      boxShadow:   elevated ? "0 4px 6px -1px var(--c-shadow)" : "0 1px 3px var(--c-shadow)",
      ...style,
    }}>
      {children}
    </div>
  );
}

function SideBadge({ side }) {
  if (!side) return <span style={{ color: colors.text.muted }}>—</span>;
  const isCE = side === "CE";
  return (
    <span style={{
      padding: "2px 8px", borderRadius: 4, fontSize: 11, fontWeight: 600,
      background: isCE ? colors.successBg : colors.lossBg,
      color:      isCE ? colors.success    : colors.loss,
    }}>
      {side}
    </span>
  );
}

// ── CHANGE 3: HA gets amber colour in strategy chip ──
function StrategyChip({ name }) {
  // ── UI_MASK ── codename on the chip for non-admin (fail-open)
  const { loaded: entLoaded, isAdminUi } = useEntitlements();
  const showParams = !entLoaded || isAdminUi;
  const display = displayStrategyName(name);
  const isBB    = display === "BB V1";
  const isBBV2 = display === "BB V2"; 
  const isHA    = display === "HA";   // ← NEW

  let bg, color;
  if (isBBV2) {
    bg    = "rgba(139,92,246,0.15)";    // violet to distinguish from BB_V1
    color = "#8b5cf6";
  } else if (isBB) {
    bg    = colors.primaryBg;
    color = colors.primary;
  } else if (isHA) {                  // ← NEW
    bg    = colors.warningBg;         // ← NEW  amber
    color = colors.warning;           // ← NEW
  } else {
    bg    = colors.warningBg;
    color = colors.warning;
  }

  return (
    <span style={{
      padding: "2px 7px", borderRadius: 4, fontSize: 10, fontWeight: 600,
      background: bg, color,
      letterSpacing: "0.3px", textTransform: "uppercase",
    }}>
      {showParams ? display : maskCanon(display)}   {/* ── UI_MASK ── */}
    </span>
  );
}

// ── CHANGE 4: EOD_SQUARE_OFF is amber (neutral exit), not red ──
function ExitReasonBadge({ reason }) {
  if (!reason) return <span style={{ color: colors.text.muted }}>—</span>;

  const isGood    = reason === "TP" || reason === "TARGET" || reason === "GTT_TP";
  const isEOD     = reason === "EOD_SQUARE_OFF";   // ← NEW
  const isSL      = reason === "SL" || reason === "GTT_SL";

  const bg    = isGood ? colors.successBg
              : isEOD  ? colors.warningBg   // ← NEW
              : colors.lossBg;
  const color = isGood ? colors.success
              : isEOD  ? colors.warning     // ← NEW
              : colors.loss;

  return (
    <span style={{
      padding: "2px 6px", borderRadius: 4, fontSize: 11, fontWeight: 600,
      background: bg, color,
    }}>
      {reason}
    </span>
  );
}

/* ─────────────────────────────────────────────
   Strategy filter tabs
───────────────────────────────────────────── */

// ── TRADES_MULTI_STRAT_20261011 BEGIN ── multi-select strategy filter.
// selected = Set of canonical names; empty Set = All.
// Plain click = only this one (the old single-select behaviour);
// ⌘/Ctrl-click, or any click while "Multi" is on, adds/removes it.
function StrategyTabs({ options, selected, multi, onSelectOnly, onToggle, onClear, onMultiChange,
                        others = [], onSelectSet = null }) {   // ── OFF_HIDDEN_20261117 ── others: values grouped under OTHERS
  const allActive = selected.size === 0;
  // ── OFF_HIDDEN_20261117 ── (TD-009) two or more OFF strategies (flat, no trade today) collapse
  // into ONE "Others" chip that expands only when clicked; "All" still counts their history.
  const otherSet = new Set(others);
  const otherOpts = options.filter((o) => otherSet.has(o.value));
  const anyOtherSel = otherOpts.some((o) => selected.has(o.value));
  const [othersOpen, setOthersOpen] = useState(false);
  const showOthers = othersOpen || anyOtherSel;
  const allOthersSel = otherOpts.length > 0 && otherOpts.every((o) => selected.has(o.value))
    && selected.size === otherOpts.length;
  const pickAllOthers = (e) => {
    const vals = otherOpts.map((o) => o.value);
    if (multi || e.metaKey || e.ctrlKey) vals.forEach((v) => { if (!selected.has(v)) onToggle(v); });
    else if (onSelectSet) onSelectSet(allOthersSel ? [] : vals);
  };
  const renderTab = (opt) => {   // ── OFF_HIDDEN_20261117 ── one tab (shared by the main row and the Others group)
    const isAll    = opt.value === "ALL";
    const isActive = isAll ? allActive : selected.has(opt.value);
    return (
      <button key={opt.value}
        aria-pressed={isActive}
        data-strat={opt.value}
        title={isAll ? "Show all strategies"
          : multi ? "Click to add / remove"
          : "Click: show only this · ⌘/Ctrl-click: add to selection"}
        onClick={(e) => {
          if (isAll) { onClear(); return; }
          if (multi || e.metaKey || e.ctrlKey) onToggle(opt.value);
          else onSelectOnly(opt.value);
        }}
        style={{
          padding: "6px 16px", borderRadius: 5, border: "none",
          background: isActive ? colors.bg.tertiary : "transparent",
          color:      isActive ? colors.text.primary : colors.text.muted,
          fontSize: 12, fontWeight: isActive ? 600 : 400, cursor: "pointer",
          boxShadow: isActive ? "0 1px 3px var(--c-shadow)" : "none",
          transition: "all 0.15s ease",
          borderBottom: isActive ? `2px solid ${colors.primary}` : "2px solid transparent",
          display: "inline-flex", alignItems: "center",
        }}
      >
        {multi && !isAll && (
          <span aria-hidden="true" style={{
            width: 11, height: 11, marginRight: 6, borderRadius: 3, flexShrink: 0,
            border: `1px solid ${isActive ? colors.primary : colors.border.light}`,
            background: isActive ? colors.primary : "transparent",
            color: colors.bg.secondary, fontSize: 9, lineHeight: "10px",
            display: "inline-flex", alignItems: "center", justifyContent: "center",
          }}>{isActive ? "✓" : ""}</span>
        )}
        {opt.label}
        {opt.count != null && (
          <span style={{
            marginLeft: 6, fontSize: 10, padding: "1px 5px", borderRadius: 10,
            background: isActive ? colors.primaryBg : alpha(colors.text.primary, 6),
            color:      isActive ? colors.primary   : colors.text.muted,
          }}>
            {opt.count}
          </span>
        )}
      </button>
    );
  };
  return (
    <div style={{
      display: "inline-flex", flexWrap: "wrap", alignItems: "center", gap: 3,
      background: colors.bg.secondary,
      padding: 3, borderRadius: 8,
      border: `1px solid ${colors.border.dark}`,
    }} data-testid="strat-tabs">
      {options.filter((o) => !otherSet.has(o.value)).map(renderTab)}
      {otherOpts.length > 0 && (   /* ── OFF_HIDDEN_20261117 ── the collapsed group */
        <button data-testid="strat-others" aria-expanded={showOthers}
          title={`Strategies switched OFF: ${otherOpts.map((o) => o.label).join(", ")}`}
          onClick={() => setOthersOpen((o) => (anyOtherSel ? true : !o))}
          style={{ padding: "6px 14px", borderRadius: 5, cursor: "pointer",
            border: `1px solid ${anyOtherSel ? colors.primary : colors.border.light}`,
            background: anyOtherSel ? colors.primaryBg : "transparent",
            color: anyOtherSel ? colors.primary : colors.text.muted, fontSize: 12, fontWeight: 600,
            display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span style={{ display: "inline-block", transform: showOthers ? "rotate(90deg)" : "none", transition: "transform .15s" }}>▸</span>
          Others · {otherOpts.length}
          <span style={{ fontSize: 10, padding: "1px 5px", borderRadius: 10, background: alpha(colors.text.primary, 6) }}>
            {otherOpts.reduce((n, o) => n + (o.count || 0), 0)}
          </span>
        </button>
      )}
      {otherOpts.length > 0 && showOthers && (
        <span data-testid="strat-others-group" style={{ display: "inline-flex", flexWrap: "wrap", alignItems: "center", gap: 3,
          padding: 2, borderRadius: 6, border: `1px dashed ${colors.border.light}` }}>
          <button key="__ALL_OTHERS__" data-testid="strat-others-all" aria-pressed={allOthersSel} onClick={pickAllOthers}
              title="Show every strategy in Others"
              style={{ padding: "6px 12px", borderRadius: 5, border: `1px dashed ${colors.border.light}`, cursor: "pointer",
                background: allOthersSel ? colors.bg.tertiary : "transparent", fontSize: 12,
                color: allOthersSel ? colors.text.primary : colors.text.muted, fontWeight: allOthersSel ? 600 : 400 }}>
              All others
            </button>
          {otherOpts.map(renderTab)}
        </span>
      )}
      <span style={{ width: 1, height: 18, background: colors.border.light, margin: "0 4px" }} />
      <button
        data-testid="strat-multi"
        aria-pressed={multi}
        title="Pick several strategies (⌘/Ctrl-click works without this)"
        onClick={() => onMultiChange(!multi)}
        style={{
          padding: "6px 12px", borderRadius: 5, cursor: "pointer",
          border: `1px solid ${multi ? colors.primary : colors.border.light}`,
          background: multi ? colors.primaryBg : "transparent",
          color: multi ? colors.primary : colors.text.muted,
          fontSize: 12, fontWeight: 600, transition: "all 0.15s ease",
        }}
      >
        {multi ? "☑" : "☐"} Multi{selected.size > 1 ? ` · ${selected.size}` : ""}
      </button>
    </div>
  );
}

// Per-strategy breakdown for a multi-selection. Lot/charge math is the
// exact formula of the summary cards, so "Combined" net == Net P&L card.
function StrategyBreakdown({ trades, selected, scalpLots, showParams }) {
  const data = useMemo(() => {
    const rowPnl = (t) => {
      const lots = isScalpStrategy(t.strategy_name) ? scalpLots : 1;
      const qty  = (t.qty || 1) * lots;
      const base = t.pnl_value || 0;
      const chg  = calcCharges(t.entry_price, t.exit_price, qty);
      return { gross: base * lots, chg, net: base * lots - chg };
    };
    const stat = (list) => {
      const closed = list
        .filter((t) => t.state === "CLOSED")
        .sort((a, b) => (a.exit_time || 0) - (b.exit_time || 0));
      let gross = 0, chg = 0, net = 0, peak = 0, dd = 0, w = 0, l = 0;
      closed.forEach((t) => {
        const r = rowPnl(t);
        gross += r.gross; chg += r.chg; net += r.net;
        if (net > peak) peak = net;
        if (peak - net > dd) dd = peak - net;
        const p = t.pnl_value || 0;
        if (p > 0) w++; else if (p < 0) l++;
      });
      return {
        closed: closed.length,
        open: list.filter((t) => t.state === "OPEN").length,
        gross, chg, net, dd, w, l,
        wr: closed.length ? (w / closed.length) * 100 : null,
        closedList: closed,
      };
    };
    const rows = [...selected]
      .map((name) => ({ name, ...stat(trades.filter((t) => displayStrategyName(t.strategy_name) === name)) }))
      .sort((a, b) => b.net - a.net);
    const total = stat(trades);
    const byDay = new Map();
    total.closedList.forEach((t) => {
      const d = new Date((t.exit_time || 0) * 1000);
      const k = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      byDay.set(k, (byDay.get(k) || 0) + rowPnl(t).net);
    });
    let cum = 0;
    const curve = [...byDay.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1)).map(([k, v]) => ({ k, v: (cum += v) }));
    return { rows, total, curve };
  }, [trades, selected, scalpLots]);

  const { rows, total, curve } = data;
  const rs = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`;
  const maxAbs = Math.max(1, ...rows.map((r) => Math.abs(r.net)));
  const label  = (n) => (showParams ? n : maskCanon(n));
  const th = { padding: "8px 10px", fontSize: 10, fontWeight: 600, letterSpacing: "0.5px",
               textTransform: "uppercase", color: colors.text.muted, textAlign: "right", whiteSpace: "nowrap" };
  const td = { padding: "7px 10px", fontSize: 12, textAlign: "right", whiteSpace: "nowrap", ...typography.mono };

  const Row = ({ r, isTotal }) => (
    <tr style={{ borderTop: `1px solid ${isTotal ? colors.border.light : colors.border.dark}`,
                 background: isTotal ? colors.bg.tertiary : "transparent" }}>
      <td style={{ ...td, textAlign: "left", fontFamily: "var(--c-font-ui)", fontWeight: isTotal ? 700 : 400 }}>
        {isTotal ? "Combined" : <StrategyChip name={r.name} />}
      </td>
      <td style={td}>{r.closed}{r.open ? <span style={{ color: colors.warning }}> +{r.open}</span> : null}</td>
      <td style={td}>{r.w}W / {r.l}L</td>
      <td style={{ ...td, color: r.wr == null ? colors.text.muted : r.wr >= 50 ? colors.profit : colors.loss }}>
        {r.wr == null ? "—" : `${r.wr.toFixed(1)}%`}
      </td>
      <td style={{ ...td, ...pnlStyle(r.gross) }}>{r.closed ? rs(r.gross) : "—"}</td>
      <td style={{ ...td, color: colors.loss }}>{r.closed ? `−₹${Math.round(r.chg).toLocaleString("en-IN")}` : "—"}</td>
      <td style={{ ...td, fontWeight: 700, ...pnlStyle(r.net) }}>{r.closed ? rs(r.net) : "—"}</td>
      <td style={{ ...td, color: r.dd > 0 ? colors.loss : colors.text.muted }}>
        {r.dd > 0 ? `−₹${Math.round(r.dd).toLocaleString("en-IN")}` : "—"}
      </td>
      <td style={{ ...td, width: 140, textAlign: "left" }}>
        {!isTotal && r.closed > 0 && (
          <div style={{ display: "flex", alignItems: "center", height: 8 }}>
            <div style={{ flex: 1, display: "flex", justifyContent: "flex-end" }}>
              {r.net < 0 && <div style={{ width: `${(Math.abs(r.net) / maxAbs) * 100}%`, height: 8, borderRadius: "3px 0 0 3px", background: colors.loss }} />}
            </div>
            <div style={{ width: 1, height: 12, background: colors.border.light }} />
            <div style={{ flex: 1 }}>
              {r.net > 0 && <div style={{ width: `${(r.net / maxAbs) * 100}%`, height: 8, borderRadius: "0 3px 3px 0", background: colors.profit }} />}
            </div>
          </div>
        )}
      </td>
    </tr>
  );

  // Equity curve (combined, by exit day)
  let chart = null;
  if (curve.length >= 2) {
    const W = 600, H = 90, pad = 4;
    const vals = curve.map((p) => p.v);
    const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
    const span = hi - lo || 1;
    const x = (i) => pad + (i / (curve.length - 1)) * (W - 2 * pad);
    const y = (v) => pad + (1 - (v - lo) / span) * (H - 2 * pad);
    const pts = curve.map((p, i) => `${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
    const last = vals[vals.length - 1];
    const stroke = last >= 0 ? colors.profit : colors.loss;
    chart = (
      <div style={{ padding: `0 ${spacing.lg}px ${spacing.md}px` }}>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10, color: colors.text.muted, marginBottom: 4 }}>
          <span>Combined net equity · by exit day · {curve.length} days</span>
          <span style={{ ...typography.mono }}>{curve[0].k} → {curve[curve.length - 1].k}</span>
        </div>
        <svg data-testid="strat-equity" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none"
             style={{ width: "100%", height: H, display: "block" }}>
          <line x1={0} x2={W} y1={y(0)} y2={y(0)} stroke="currentColor" strokeOpacity="0.25"
                strokeDasharray="4 4" vectorEffect="non-scaling-stroke" style={{ color: colors.text.muted }} />
          <polyline points={pts} fill="none" stroke={stroke} strokeWidth="2"
                    vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
        </svg>
      </div>
    );
  }

  return (
    <Card elevated style={{ marginBottom: spacing.xl, overflow: "hidden" }}>
      <div data-testid="strat-breakdown" style={{
        display: "flex", alignItems: "baseline", justifyContent: "space-between",
        padding: `${spacing.md}px ${spacing.lg}px`, gap: spacing.md, flexWrap: "wrap",
      }}>
        <div style={{ ...typography.label, color: colors.text.muted }}>
          Selected strategies <span style={{ color: colors.primary }}>· {rows.length}</span>
        </div>
        <div style={{ fontSize: 10, color: colors.text.muted }}>
          Max DD = peak-to-trough of cumulative net, closed trades in exit order · Combined DD is the book's, not the sum
        </div>
      </div>
      <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th style={{ ...th, textAlign: "left" }}>Strategy</th>
              <th style={th}>Closed</th>
              <th style={th}>W / L</th>
              <th style={th}>Win %</th>
              <th style={th}>Gross</th>
              <th style={th}>Charges</th>
              <th style={th}>Net</th>
              <th style={th}>Max DD</th>
              <th style={{ ...th, textAlign: "center" }}>Net share</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => <Row key={r.name} r={r} />)}
            <Row r={total} isTotal />
          </tbody>
        </table>
      </div>
      {chart}
    </Card>
  );
}
// ── TRADES_MULTI_STRAT_20261011 END ──

/* ─────────────────────────────────────────────
   Lot multiplier control (SCALP only)
───────────────────────────────────────────── */

function LotMultiplier({ value, onChange }) {
  return (
    <div style={{
      display: "flex", alignItems: "center", gap: spacing.sm,
      padding: "6px 14px", borderRadius: 8,
      background: colors.bg.secondary,
      border: `1px solid ${colors.border.light}`,
    }}>
      <span style={{ fontSize: 11, color: colors.text.muted, fontWeight: 500, whiteSpace: "nowrap" }}>
        Simulate lots:
      </span>
      <button onClick={() => onChange(Math.max(1, value - 1))}
        style={{ ...btnBase, width: 22, height: 22, borderRadius: 4, fontSize: 14 }}>−</button>
      <span style={{ ...typography.mono, fontSize: 14, fontWeight: 700, color: colors.text.primary, minWidth: 16, textAlign: "center" }}>
        {value}
      </span>
      <button onClick={() => onChange(Math.min(10, value + 1))}
        style={{ ...btnBase, width: 22, height: 22, borderRadius: 4, fontSize: 14 }}>+</button>
      {value > 1 && (
        <span style={{ fontSize: 10, color: colors.primary, fontWeight: 500 }}>
          ×{value} applied to P&L
        </span>
      )}
    </div>
  );
}

const btnBase = {
  background: colors.bg.tertiary, border: `1px solid ${colors.border.light}`,
  color: colors.text.secondary, cursor: "pointer", display: "flex",
  alignItems: "center", justifyContent: "center", fontWeight: 700,
  transition: "background 0.1s",
};

/* ─────────────────────────────────────────────
   LTP distance display (for open trades)
───────────────────────────────────────────── */

function LtpCell({ ltp, entryPrice, slPrice, tpPrice, isOpen, tradeDirection }) {
  if (!isOpen || ltp == null) {
    return <span style={{ color: colors.text.muted }}>—</span>;
  }

  const toSl = slPrice != null ? (ltp - slPrice).toFixed(2) : null;
  const toTp = tpPrice != null ? (tpPrice - ltp).toFixed(2) : null;
  const profit = entryPrice != null
  ? (tradeDirection === "SHORT" ? entryPrice - ltp : ltp - entryPrice)
  : null;
  const ltpColor = profit == null ? colors.text.primary
    : profit > 0 ? colors.profit
    : profit < 0 ? colors.loss
    : colors.neutral;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <span style={{ ...typography.mono, fontSize: 13, fontWeight: 700, color: ltpColor }}>
        {ltp.toFixed(2)}
      </span>
      <div style={{ display: "flex", gap: 6 }}>
        {toSl != null && (
          <span style={{ fontSize: 9, color: Number(toSl) < 0 ? colors.loss : colors.text.muted, fontWeight: 500 }}>
            SL {Number(toSl) > 0 ? "+" : ""}{toSl}
          </span>
        )}
        {toTp != null && (
          <span style={{ fontSize: 9, color: Number(toTp) < 0 ? colors.profit : colors.text.muted, fontWeight: 500 }}>
            TP {Number(toTp) > 0 ? "+" : ""}{toTp}
          </span>
        )}
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────
   Date range helpers
───────────────────────────────────────────── */

function getPresetRange(preset) {
  const now   = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());

  if (preset === "today") {
    return { from: today, to: null };
  }
  if (preset === "week") {
    const day = today.getDay();
    const diffToMon = day === 0 ? -6 : 1 - day;
    const monday = new Date(today);
    monday.setDate(today.getDate() + diffToMon);
    return { from: monday, to: null };
  }
  if (preset === "month") {
    const firstOfMonth = new Date(today.getFullYear(), today.getMonth(), 1);
    return { from: firstOfMonth, to: null };
  }
  return null;
}

function inDateRange(tradeUnixSec, from, to) {
  if (!from && !to) return true;
  const t = tradeUnixSec * 1000;
  if (from && t < from.getTime()) return false;
  if (to   && t > to.getTime())   return false;
  return true;
}

function toInputDate(d) {
  if (!d) return "";
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

const DATE_PRESETS = [
  { value: "today",  label: "Today"      },
  { value: "week",   label: "This Week"  },
  { value: "month",  label: "This Month" },
  { value: "custom", label: "Custom"     },
  { value: "all",    label: "All Time"   },
];

/* ─────────────────────────────────────────────
   DateRangePicker component
───────────────────────────────────────────── */

function DateRangePicker({ preset, customFrom, customTo, onPreset, onCustomFrom, onCustomTo }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, flexWrap: "wrap" }}>
      <div style={{
        display: "inline-flex", gap: 2,
        background: colors.bg.secondary, padding: 3, borderRadius: 8,
        border: `1px solid ${colors.border.dark}`,
      }}>
        {DATE_PRESETS.map((p) => {
          const isActive = p.value === preset;
          return (
            <button key={p.value} onClick={() => onPreset(p.value)}
              style={{
                padding: "5px 13px", borderRadius: 5, border: "none",
                background:  isActive ? colors.bg.tertiary : "transparent",
                color:       isActive ? colors.text.primary : colors.text.muted,
                fontSize: 12, fontWeight: isActive ? 600 : 400, cursor: "pointer",
                borderBottom: isActive ? `2px solid ${colors.warning}` : "2px solid transparent",
                transition: "all 0.15s ease",
              }}
            >
              {p.label}
            </button>
          );
        })}
      </div>

      {preset === "custom" && (
        <div style={{ display: "flex", alignItems: "center", gap: spacing.sm }}>
          <input
            type="date"
            value={customFrom}
            onChange={(e) => onCustomFrom(e.target.value)}
            style={dateInputStyle}
          />
          <span style={{ color: colors.text.muted, fontSize: 12 }}>→</span>
          <input
            type="date"
            value={customTo}
            onChange={(e) => onCustomTo(e.target.value)}
            style={dateInputStyle}
          />
        </div>
      )}
    </div>
  );
}

const dateInputStyle = {
  padding: "5px 10px",
  borderRadius: 6,
  border: `1px solid ${colors.border.light}`,
  background: colors.bg.secondary,
  color: colors.text.primary,
  fontSize: 12,
  fontFamily: "var(--c-font-ui)",   // ── THEME_KOLAM_P2_20260906 ──
  cursor: "pointer",
  outline: "none",
};

/* ─────────────────────────────────────────────
   TradeCard — compact mobile representation
───────────────────────────────────────────── */

function TradeCard({ trade, ltpMap, scalpLots, isNew }) {
  const isScalp  = isScalpStrategy(trade.strategy_name);
  const isOpen   = trade.state === "OPEN";
  const lots     = isScalp ? scalpLots : 1;
  const qty      = (trade.qty || 1) * lots;
  const gross    = (trade.pnl_value || 0) * lots;
  const charges  = !isOpen ? calcCharges(trade.entry_price, trade.exit_price, qty) : 0;
  const net      = gross - charges;
  const ltp      = ltpMap[normalizeSymbol(trade.symbol)];

  const accent   = isOpen
    ? colors.warning
    : net > 0 ? colors.profit : net < 0 ? colors.loss : colors.border.light;

  // ── CHANGE 5: show side for HA on mobile cards too ──
  const showSide = hasSideColumn(trade.strategy_name);

  return (
    <div
      className={isNew ? "pt-new-row" : undefined}
      style={{
        background:   colors.bg.secondary,
        borderRadius: 8,
        borderLeft:   `3px solid ${accent}`,
        padding:      `${spacing.md}px`,
        marginBottom: spacing.sm,
        border:       `1px solid ${colors.border.dark}`,
        borderLeftColor: accent,
        borderLeftWidth: 3,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: spacing.xs }}>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.sm }}>
          {showSide && trade.side && <SideBadge side={trade.side} />}
          <span style={{ ...typography.mono, fontWeight: 700, fontSize: 13, color: colors.text.primary }}>
            {trade.symbol || "—"}
          </span>
        </div>
        <span style={{
          fontSize: 10, fontWeight: 600, padding: "2px 7px", borderRadius: 5,
          background: isOpen ? colors.warningBg : colors.bg.tertiary,
          color:      isOpen ? colors.warning   : colors.text.muted,
          border:     `1px solid ${isOpen ? colors.warning : colors.border.dark}40`,
          textTransform: "uppercase",
        }}>
          {trade.state}
        </span>
      </div>

      <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.xs }}>
        <span style={{ ...typography.mono, fontSize: 12, color: colors.text.tertiary }}>
          Entry <span style={{ color: colors.text.secondary }}>{trade.entry_price?.toFixed(2) ?? "—"}</span>
        </span>
        {!isOpen && (
          <span style={{ ...typography.mono, fontSize: 12, color: colors.text.tertiary }}>
            Exit <span style={{ color: colors.text.secondary }}>{trade.exit_price?.toFixed(2) ?? "—"}</span>
          </span>
        )}
        {isOpen && ltp && (
          <span style={{ ...typography.mono, fontSize: 12, color: colors.text.tertiary }}>
            LTP <span style={{ color: colors.text.primary }}>{ltp.toFixed(2)}</span>
          </span>
        )}
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span style={{ ...typography.mono, fontSize: 14, fontWeight: 700, ...pnlStyle(isOpen ? 0 : net) }}>
          {isOpen
            ? <span style={{ color: colors.text.muted, fontSize: 12 }}>Open position</span>
            : `${net >= 0 ? "+" : ""}₹${Math.round(net).toLocaleString("en-IN")}`
          }
        </span>
        <span style={{ fontSize: 11, color: colors.text.muted }}>
          {formatTimestamp(trade.entry_time)}
        </span>
      </div>
    </div>
  );
}
/* ─────────────────────────────────────────────
   PaperTrades
───────────────────────────────────────────── */

export default function PaperTrades() {
  const { indices } = useMarketData(); // ── INDEX_BADGES_20260827 ── NIFTY/BANKNIFTY header chips
  // ── UI_MASK ── fail-OPEN until first license read (Phase 3 convention)
  const { loaded: licenseLoaded, isAdminUi } = useEntitlements();
  const showParams = !licenseLoaded || isAdminUi;
  const toast    = useToast();
  const isMobile = useIsMobile();

  const [loading,     setLoading]     = useState(true);
  const [paperTrades, setPaperTrades] = useState({ open: [], closed: [] });
  // ── TRADES_RETRY_20261223 ── (DEF-241) lastUpdate: the last good answer, null before the first; loadFailed: the last try failed
  const [lastUpdate,  setLastUpdate]  = useState(null);
  const [loadFailed,  setLoadFailed]  = useState(false);
  const [ltpMap,      setLtpMap]      = useState({});
  // ── TRADES_MULTI_STRAT_20261011 ── Set of canonical names; empty = All.
  const [stratSel,   setStratSel]   = useState(() => new Set());
  const [stratMulti, setStratMulti] = useState(false);
  // Legacy single-value view kept for the existing "ALL" checks below.
  const stratFilter = stratSel.size === 0 ? "ALL" : stratSel.size === 1 ? [...stratSel][0] : "MULTI";
  const showStratCol = stratSel.size !== 1;
  const stratLabel = stratSel.size === 1
    ? (showParams ? [...stratSel][0] : maskCanon([...stratSel][0]))
    : `${stratSel.size} selected`;
  const toggleStrat = useCallback((v) => setStratSel((prev) => {
    const n = new Set(prev); if (n.has(v)) n.delete(v); else n.add(v); return n;
  }), []);
  const selectOnlyStrat = useCallback((v) => setStratSel((prev) =>
    (prev.size === 1 && prev.has(v)) ? prev : new Set([v])), []);
  const clearStrat = useCallback(() => setStratSel(new Set()), []);
  const [scalpLots,   setScalpLots]   = useState(1);

  const [newRowIds,   setNewRowIds]   = useState(() => new Set());
  const knownIdsRef = useRef(new Set());

  const [updatePulse, setUpdatePulse] = useState(false);

  const [datePreset,  setDatePreset]  = useState("today");
  const [customFrom,  setCustomFrom]  = useState(() => toInputDate(new Date()));
  const [customTo,    setCustomTo]    = useState(() => toInputDate(new Date()));

  /* ── Data loading ─────────────────────────── */
  const loadPaperTrades = useCallback(async () => {
    try {
      const res = await fetch(`${getApiBase()}/paper_trades`);
      if (!res.ok) throw new Error("Failed");
      const data = await res.json();

      const open   = Array.isArray(data?.open)   ? [...data.open]   : [];
      const closed = Array.isArray(data?.closed) ? [...data.closed] : [];

      setPaperTrades({ open, closed });

      const getId = (t) => t.paper_trade_id ?? `${t.entry_time}_${t.symbol}`;
      const incomingIds = new Set([...open, ...closed].map(getId));

      if (knownIdsRef.current.size > 0) {
        const brandNew = [...incomingIds].filter(id => !knownIdsRef.current.has(id));
        if (brandNew.length > 0) {
          setNewRowIds(new Set(brandNew));
          setTimeout(() => setNewRowIds(new Set()), 1500);
        }
      }
      knownIdsRef.current = incomingIds;

      setLastUpdate(Date.now());
      setLoadFailed(false);
      setUpdatePulse(true);
      setTimeout(() => setUpdatePulse(false), 600);
    } catch {
      setLoadFailed(true);   // the last good trades stay on the page
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {          // one message per outage, not one per try
    if (loadFailed) toast.error("Load Failed", "Could not load paper trades");
  }, [loadFailed, toast]);

  const loadLtp = useCallback(async () => {
    try {
      const res = await fetch(`${getApiBase()}/ltp_snapshot`);
      if (!res.ok) return;
      const data = await res.json();
      setLtpMap(data || {});
    } catch { /* LTP is best-effort */ }
  }, []);

  useEffect(() => {
    loadPaperTrades();
    loadLtp();
    const t1 = setInterval(loadPaperTrades, 10_000);
    const t2 = setInterval(loadLtp, 3_000);
    window.addEventListener("scalp:trade", loadPaperTrades);   // sent by NotificationProvider on an entry or exit
    return () => { clearInterval(t1); clearInterval(t2); window.removeEventListener("scalp:trade", loadPaperTrades); };
  }, [loadPaperTrades, loadLtp]);

  /* ── Derived ──────────────────────────────── */
  const allTrades = useMemo(() =>
    [...paperTrades.open, ...paperTrades.closed],
    [paperTrades]
  );

  const strategies = useMemo(() => {
    const seen = new Set();
    allTrades.forEach((t) => {
      if (t.strategy_name) seen.add(displayStrategyName(t.strategy_name));
    });
    return Array.from(seen).sort();
  }, [allTrades]);

  const matchesStrategy = (trade, canonicalName) =>
    displayStrategyName(trade.strategy_name) === canonicalName;

  const activeDateRange = useMemo(() => {
    if (datePreset === "all") return null;
    if (datePreset === "custom") {
      const from = customFrom ? new Date(customFrom + "T00:00:00") : null;
      const to   = customTo   ? new Date(customTo   + "T23:59:59") : null;
      return (from || to) ? { from, to } : null;
    }
    return getPresetRange(datePreset);
  }, [datePreset, customFrom, customTo, lastUpdate]);

  // ── POSITIONAL_DATE_FILTER ── (2026-07-21)
  // Filtering purely on entry_time hid every carried position: a TMA/IC
  // spread entered yesterday and still OPEN (or exited today) matched no
  // "Today" window, so it vanished from the page entirely. A trade now
  // belongs to the window if EITHER stamp falls inside it, and an OPEN
  // position is always shown — an open position is current by definition,
  // whatever day it was entered.
  const dateFiltered = useMemo(() =>
    allTrades.filter((t) => {
      if (t.state === "OPEN") return true;
      const from = activeDateRange?.from, to = activeDateRange?.to;
      return inDateRange(t.entry_time, from, to)
        || (t.exit_time ? inDateRange(t.exit_time, from, to) : false);
    }),
    [allTrades, activeDateRange]
  );

  const tabOptions = useMemo(() => [
    { value: "ALL", label: "All", count: dateFiltered.length },
    ...strategies.map((s) => ({
      value: s,                                            // canonical — filtering unchanged
      label: showParams ? s : maskCanon(s),                // ── UI_MASK ── codename label
      count: dateFiltered.filter((t) => matchesStrategy(t, s)).length,
    })),
  ], [dateFiltered, strategies, showParams]);              // ── UI_MASK ── dep added

  // ── OFF_HIDDEN_20261117 ── (TD-009) 2+ hidden OFF strategies → one "Others" chip
  const sv = useStrategyVisibility();
  const otherValues = useMemo(() => splitOthers(tabOptions.filter((o) => o.value !== "ALL"),
    sv.isHidden, (o) => CANON_TO_ID[o.value])[1].map((o) => o.value), [tabOptions, sv.hidden]);   // sv.isHidden reads sv.hidden

  const filtered = useMemo(() =>          // ── TRADES_MULTI_STRAT_20261011 ──
    stratSel.size === 0
      ? dateFiltered
      : dateFiltered.filter((t) => stratSel.has(displayStrategyName(t.strategy_name))),
    [dateFiltered, stratSel]
  );

  // ── TRADES_MULTI_STRAT_20261011 ── evaluated against the whole selection
  const showingScalp = stratSel.size === 0 || stratSel.has("SCALP V1");
  // ── CHANGE 5 (desktop): Side column visible for SCALP and HA ──
  const showSideCol  = stratSel.size === 0
    || ["SCALP V1", "SCALP V2", "SCALP V3", "SCALP V4", "SCALP V5", "HA"].some((s) => stratSel.has(s));

  const hasScalpTrades = allTrades.some((t) => isScalpStrategy(t.strategy_name));
  const showLotMultiplier = showingScalp && hasScalpTrades;

  const filteredClosed = filtered.filter((t) => t.state === "CLOSED");
  const filteredOpen   = filtered.filter((t) => t.state === "OPEN");

  // ── TRADE_REPLAY_LIVE_20261017 ── ▶ Trade replay, ADMIN ONLY. Fail-CLOSED:
  // nothing renders until the licence read confirms an admin ui_level (the
  // route itself is behind the backend admin wall too). Prev/Next walk the
  // rows this page is showing, oldest first.
  const canReplay = licenseLoaded && isAdminUi;
  const [replayKey, setReplayKey] = useState(null);
  const replayNavKeys = useMemo(
    () => [...filtered].sort((a, b) => (a.entry_time || 0) - (b.entry_time || 0)).map(replayRowKey),
    [filtered]
  );

  const { grossPnL, netPnL, totalCharges, wins, losses, winRate } = useMemo(() => {
    let gross = 0, net = 0, charges = 0;
    filteredClosed.forEach((t) => {
      const base    = t.pnl_value || 0;
      const lots    = isScalpStrategy(t.strategy_name) ? scalpLots : 1;
      const qty     = (t.qty || 1) * lots;
      const chg     = calcCharges(t.entry_price, t.exit_price, qty);
      gross   += base * lots;
      charges += chg;
      net     += base * lots - chg;
    });
    const w  = filteredClosed.filter((t) => (t.pnl_value || 0) > 0).length;
    const l  = filteredClosed.filter((t) => (t.pnl_value || 0) < 0).length;
    const wr = filteredClosed.length > 0 ? (w / filteredClosed.length) * 100 : 0;
    return { grossPnL: gross, netPnL: net, totalCharges: charges, wins: w, losses: l, winRate: wr };
  }, [filteredClosed, scalpLots]);

  /* ── Export ───────────────────────────────── */
  function handleExportCSV() {
    if (filtered.length === 0) { toast.warning("No Data", "No trades to export"); return; }
      const rows = filtered.map((t) => {
      const scalp   = isScalpStrategy(t.strategy_name);
      const lots    = scalp ? scalpLots : 1;
      const qty     = (t.qty || 1) * lots;
      const grossV  = (t.pnl_value || 0) * lots;
      const chg     = t.state === "CLOSED" ? calcCharges(t.entry_price, t.exit_price, qty) : 0;
      // ── show side for HA in CSV export too ──
      const showSide = hasSideColumn(t.strategy_name);

      // Actual lots the trade ran, derived from stored qty (matches desktop table). This should work.
      const actualLots =
        t.qty != null && LOT_SIZE > 0 && t.qty % LOT_SIZE === 0
          ? t.qty / LOT_SIZE
          : (t.qty ?? 1);

      return {
        "Strategy":       showParams ? displayStrategyName(t.strategy_name) : maskCanon(displayStrategyName(t.strategy_name)),   // ── UI_MASK ──
        "Symbol":         t.symbol || "",
        "Side":           showSide ? (t.side || "") : "N/A",
        "Entry Time":     formatTimestamp(t.entry_time),
        "Entry Price":    t.entry_price || 0,
        "SL":             showParams ? (t.sl_price || 0) : "",   // ── UI_MASK ── levels expose sizing
        "TP":             showParams ? (t.tp_price || 0) : "",   // ── UI_MASK ──
        "Exit Time":      t.exit_time ? formatTimestamp(t.exit_time) : "",
        "Exit Price":     t.exit_price || "",
        "Exit Reason":    t.exit_reason || "",
        "Actual Lots":    actualLots,
        "Sim Multiplier": scalp ? scalpLots : 1,
        "Qty":            t.qty ?? "",
        "Gross P/L":      grossV,
        "Charges":        chg ? `-${chg.toFixed(2)}` : "",
        "Net P/L":        grossV - chg,
        "State":          t.state || "",
      };
    });
    exportToCSV(rows, generateFilename("paper_trades", "csv"));
    toast.success("Export Complete", `${filtered.length} trades exported`);
  }

  /* ── Loading screen ───────────────────────── */
  if (loading) {
    return (
      <>
        <LoadingAnimations />
        <FullPageLoader message="Loading paper trades…" />
      </>
    );
  }

  /* ─────────────────────────────────────────── */
  return (
    <div style={{
      padding:       isMobile ? spacing.sm : spacing.xxl,
      background:    colors.bg.page,   // ── THEME_KOLAM_P2_20260906 ──
      color:         colors.text.primary,
      minHeight:     "100vh",
      fontFamily:    "var(--c-font-ui)",
      paddingBottom: isMobile ? 76 : 56,
    }}>

      {/* ── Page header ─────────────────────── */}
      <div style={{ marginBottom: spacing.xl }}>
        <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", flexWrap: "wrap", gap: spacing.md }}>
          <div>
            <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700, color: colors.text.primary }}>
              Trades
            </h1>
            <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, marginTop: 4 }}>
              <p style={{ margin: 0, fontSize: 12, color: colors.text.muted }}>
                Markets are subject to money risk
              </p>
              <span style={{
                display: "inline-flex", alignItems: "center", gap: 5,
                fontSize: 10, fontWeight: 500,
                color:      loadFailed ? colors.danger   : updatePulse ? colors.success   : colors.text.muted,
                padding:    "2px 8px",
                borderRadius: 4,
                background: loadFailed ? colors.dangerBg : updatePulse ? colors.successBg : colors.bg.tertiary,
                border:    `1px solid ${loadFailed ? alpha(colors.danger, 31) : updatePulse ? alpha(colors.success, 31) : colors.border.dark}`,
                transition: "all 0.4s ease",
              }}>
                <span style={{
                  width: 5, height: 5, borderRadius: "50%", flexShrink: 0,
                  background: loadFailed ? colors.danger : updatePulse ? colors.success : colors.text.muted,
                  boxShadow:  updatePulse ? `0 0 6px ${colors.success}` : "none",
                  transition: "all 0.4s ease",
                }} />
                {loadFailed && (lastUpdate ? "Not updating since " : "Not loaded")}
                {lastUpdate && new Date(lastUpdate).toLocaleTimeString("en-IN", {
                  hour: "2-digit", minute: "2-digit", second: "2-digit"
                })}
              </span>
            </div>
          </div>

          {/* ── INDEX_BADGES_20260827 ── right group: index chips + CSV export */}
          <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, flexWrap: "wrap" }}>
          <MarketBadge name="NIFTY"     data={indices.NIFTY}     />
          <MarketBadge name="BANKNIFTY" data={indices.BANKNIFTY} />
          {filtered.length > 0 && (
            <button onClick={handleExportCSV}
              style={{
                padding: "8px 16px", borderRadius: 6,
                border:  `1px solid ${colors.border.light}`,
                background: colors.bg.secondary, color: colors.text.primary,
                fontSize: 13, fontWeight: 600, cursor: "pointer",
                display: "flex", alignItems: "center", gap: 6,
                transition: "background 0.2s",
              }}
              onMouseEnter={(e) => (e.currentTarget.style.background = colors.bg.tertiary)}
              onMouseLeave={(e) => (e.currentTarget.style.background = colors.bg.secondary)}
            >
              📄 Download CSV
            </button>
          )}
          </div>{/* ── INDEX_BADGES_20260827 ── end right group */}
        </div>
      </div>

      {/* ── Filters row ─────────────────────── */}
      <div style={{
        display: "flex", alignItems: "center", gap: spacing.md,
        flexWrap: "wrap", marginBottom: spacing.xl,
      }}>
        <DateRangePicker
          preset={datePreset}
          customFrom={customFrom}
          customTo={customTo}
          onPreset={setDatePreset}
          onCustomFrom={setCustomFrom}
          onCustomTo={setCustomTo}
        />

        <div style={{ width: 1, height: 24, background: colors.border.light, flexShrink: 0 }} />

        {strategies.length > 0 && (
          <StrategyTabs
            options={tabOptions}
            selected={stratSel}
            multi={stratMulti}
            onSelectOnly={selectOnlyStrat}
            onToggle={toggleStrat}
            onClear={clearStrat}
            onMultiChange={setStratMulti}
            others={otherValues}                                  /* ── OFF_HIDDEN_20261117 ── */
            onSelectSet={(vals) => setStratSel(new Set(vals))}    /* ── OFF_HIDDEN_20261117 ── */
          />
        )}

        {showLotMultiplier && (
          <LotMultiplier value={scalpLots} onChange={setScalpLots} />
        )}
      </div>

      {/* Active window label */}
      {activeDateRange && (
        <div style={{
          marginBottom: spacing.md, fontSize: 11,
          color: colors.text.muted, display: "flex", alignItems: "center", gap: 6,
        }}>
          <span>📅</span>
          <span>
            Showing trades from{" "}
            <span style={{ color: colors.text.secondary, fontWeight: 500 }}>
              {activeDateRange.from
                ? activeDateRange.from.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })
                : "the beginning"}
            </span>
            {" "}to{" "}
            <span style={{ color: colors.text.secondary, fontWeight: 500 }}>
              {activeDateRange.to
                ? activeDateRange.to.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })
                : "now"}
            </span>
            {" "}·{" "}
            <span style={{ color: colors.primary }}>{filtered.length} trade{filtered.length !== 1 ? "s" : ""}</span>
          </span>
        </div>
      )}

      {/* ── Summary stats ───────────────────── */}
      {filtered.length > 0 && (
        <div style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
          gap: spacing.md, marginBottom: spacing.xl,
        }}>
          <Card elevated style={{ padding: spacing.lg }}>
            <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.sm }}>
              Gross P&L <span style={{ opacity: 0.5, textTransform: "none", fontSize: 10 }}>(before charges)</span>
            </div>
            <div style={{ fontSize: 24, fontWeight: 700, ...typography.mono, ...pnlStyle(grossPnL) }}>
              {grossPnL !== 0 ? `${grossPnL > 0 ? "+" : ""}₹${Math.round(grossPnL).toLocaleString("en-IN")}` : "—"}
            </div>
            <div style={{ fontSize: 11, color: colors.text.muted, marginTop: 3 }}>
              {filteredClosed.length} closed · {filtered.filter(t => t.state === "OPEN").length} open
            </div>
          </Card>

          {filteredClosed.length > 0 && (
            <Card elevated style={{ padding: spacing.lg }}>
              <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.sm }}>
                Charges <span style={{ opacity: 0.5, textTransform: "none", fontSize: 10 }}>(est.)</span>
              </div>
              <div style={{ fontSize: 24, fontWeight: 700, ...typography.mono, color: colors.loss }}>
                −₹{Math.round(totalCharges).toLocaleString("en-IN")}
              </div>
              <div style={{ fontSize: 10, color: colors.text.muted, marginTop: 3 }}>
                Brokerage · STT · GST · Exchange
              </div>
            </Card>
          )}

          {showLotMultiplier && (
            <Card elevated style={{ padding: spacing.lg, border: scalpLots > 1 ? `1px solid ${alpha(colors.primary, 31)}` : undefined }}>
              <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.sm }}>
                Net P&L
                {scalpLots > 1 && <span style={{ marginLeft: 5, color: colors.primary }}>×{scalpLots} lots</span>}
              </div>
              <div style={{ fontSize: 24, fontWeight: 700, ...typography.mono, ...pnlStyle(netPnL) }}>
                {netPnL !== 0 ? `${netPnL > 0 ? "+" : ""}₹${Math.round(netPnL).toLocaleString("en-IN")}` : "—"}
              </div>
              {filteredClosed.length > 0 && (
                <div style={{ fontSize: 11, color: colors.text.muted, marginTop: 3, ...typography.mono }}>
                  after −₹{Math.round(totalCharges).toLocaleString("en-IN")} charges
                </div>
              )}
            </Card>
          )}

          {!showLotMultiplier && filteredClosed.length > 0 && (
            <Card elevated style={{ padding: spacing.lg }}>
              <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.sm }}>Net P&L</div>
              <div style={{ fontSize: 24, fontWeight: 700, ...typography.mono, ...pnlStyle(netPnL) }}>
                {netPnL !== 0 ? `${netPnL > 0 ? "+" : ""}₹${Math.round(netPnL).toLocaleString("en-IN")}` : "—"}
              </div>
              <div style={{ fontSize: 11, color: colors.text.muted, marginTop: 3, ...typography.mono }}>
                after −₹{Math.round(totalCharges).toLocaleString("en-IN")} charges
              </div>
            </Card>
          )}

          <Card elevated style={{ padding: spacing.lg }}>
            <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.sm }}>Win Rate</div>
            {filteredClosed.length > 0 ? (
              <>
                <div style={{ fontSize: 24, fontWeight: 700, color: winRate >= 50 ? colors.profit : colors.loss }}>
                  {winRate.toFixed(1)}%
                </div>
                <div style={{ fontSize: 12, color: colors.text.tertiary, marginTop: 3 }}>
                  {wins}W / {losses}L
                </div>
              </>
            ) : (
              <div style={{ fontSize: 20, fontWeight: 700, color: colors.text.muted }}>—</div>
            )}
          </Card>

          <Card elevated style={{ padding: spacing.lg }}>
            <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.sm }}>Trades</div>
            <div style={{ fontSize: 24, fontWeight: 700, color: colors.text.primary }}>
              {filtered.length}
            </div>
            <div style={{ fontSize: 12, color: colors.text.tertiary, marginTop: 3 }}>
              {filteredClosed.length} closed · {filtered.filter(t => t.state === "OPEN").length} open
            </div>
          </Card>
        </div>
      )}

      {/* ── TRADES_MULTI_STRAT_20261011 ── per-strategy breakdown */}
      {stratSel.size >= 2 && filtered.length > 0 && (
        <StrategyBreakdown trades={filtered} selected={stratSel} scalpLots={scalpLots} showParams={showParams} />
      )}

      {/* ── Trades — card list on mobile, table on desktop ── */}
      {isMobile ? (
        <div>
          {filtered.length === 0 ? (
            <Card style={{ padding: spacing.xxl }}>
              <EmptyState
                icon="📋"
                title={!lastUpdate ? "Trades could not be loaded"
                  : datePreset === "today" && stratFilter === "ALL" ? "No trades today" : "No trades in this period"}
                description={!lastUpdate ? "Scalp tries again every 10 seconds." : "Adjust your date range or strategy filter."}
              />
            </Card>
          ) : (
            <>
              {filteredOpen.length > 0 && (
                <div style={{ marginBottom: spacing.lg }}>
                  <div style={{
                    display: "flex", alignItems: "center", gap: spacing.sm,
                    marginBottom: spacing.sm, padding: `${spacing.xs}px 0`,
                  }}>
                    <span style={{ width: 7, height: 7, borderRadius: "50%", background: colors.warning, boxShadow: `0 0 6px ${alpha(colors.warning, 60)}`, animation: "sectionPulse 2s ease-in-out infinite" }} />
                    <span style={{ ...typography.label, fontSize: 10, color: colors.warning }}>OPEN</span>
                    <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 10, background: colors.warningBg, color: colors.warning }}>
                      {filteredOpen.length}
                    </span>
                  </div>
                  {filteredOpen.map((trade) => (
                    <TradeCard
                      key={trade.paper_trade_id || trade.entry_time}
                      trade={trade}
                      ltpMap={ltpMap}
                      scalpLots={scalpLots}
                      isNew={newRowIds.has(trade.paper_trade_id ?? `${trade.entry_time}_${trade.symbol}`)}
                    />
                  ))}
                </div>
              )}
              {filteredClosed.length > 0 && (
                <div>
                  <div style={{
                    display: "flex", alignItems: "center", gap: spacing.sm,
                    marginBottom: spacing.sm, padding: `${spacing.xs}px 0`,
                  }}>
                    <span style={{ ...typography.label, fontSize: 10, color: colors.text.muted }}>CLOSED</span>
                    <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 10, background: colors.bg.tertiary, color: colors.text.muted }}>
                      {filteredClosed.length}
                    </span>
                  </div>
                  {filteredClosed.map((trade) => (
                    <TradeCard
                      key={trade.paper_trade_id || trade.entry_time}
                      trade={trade}
                      ltpMap={ltpMap}
                      scalpLots={scalpLots}
                      isNew={newRowIds.has(trade.paper_trade_id ?? `${trade.entry_time}_${trade.symbol}`)}
                    />
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      ) : (
      <Card>
        {filtered.length === 0 ? (
          <div style={{ padding: spacing.xxl }}>
            <EmptyState
              icon="📋"
              title={
                !lastUpdate
                  ? "Trades could not be loaded"
                  : datePreset === "today" && stratFilter === "ALL"
                  ? "No trades today"
                  : stratSel.size === 1
                  ? `No ${stratLabel} trades in this period`
                  : stratSel.size > 1
                  ? `No trades from the ${stratSel.size} selected strategies in this period`
                  : "No trades in this period"
              }
              description={
                !lastUpdate
                  ? "Scalp tries again every 10 seconds."
                  : datePreset === "today"
                  ? "Paper trades taken today will appear here. Switch to a wider date range to see historical trades."
                  : "No paper trades match the selected date range and strategy filter."
              }
            />
          </div>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed", ...typography.bodyMedium }}>
              <thead style={{ background: colors.bg.tertiary }}>
                <tr>
                  {/* tableLayout:"fixed" — widths below are proportional and
                      the browser normalizes them, so the conditional Strategy/
                      Side columns just reflow the remainder evenly. */}
                  {canReplay && <th style={{ ...TH, width: 38, padding: "9px 4px" }} title="Trade replay" />}   {/* ── TRADE_REPLAY_LIVE_20261017 ── */}
                  {showStratCol && <th style={{ ...TH, width: "7%" }}>Strategy</th>}
                  <th style={{ ...TH, width: "14%" }}>Symbol</th>
                  {showSideCol && <th style={{ ...TH, width: "4%", textAlign: "center" }}>Side</th>}
                  <th style={{ ...TH, width: "7%" }}>Entry Time</th>
                  <th style={{ ...TH, width: "6%", textAlign: "right" }}>Entry</th>
                  <th style={{ ...TH, width: "5%", textAlign: "right" }}>SL</th>
                  <th style={{ ...TH, width: "5%", textAlign: "right" }}>TP</th>
                  <th style={{ ...TH, width: "5%", textAlign: "right" }}>LTP</th>
                  <th style={{ ...TH, width: "7%" }}>Exit Time</th>
                  <th style={{ ...TH, width: "6%", textAlign: "right" }}>Exit</th>
                  <th style={{ ...TH, width: "9%" }}>Reason</th>
                  <th style={{ ...TH, width: "6%", textAlign: "center" }}>Lots / Qty</th>
                  <th style={{ ...TH, width: "7%", textAlign: "right" }}>Gross P/L</th>
                  <th style={{ ...TH, width: "6%", textAlign: "right", color: colors.loss }}>Charges</th>
                  <th style={{ ...TH, width: "7%", textAlign: "right", color: colors.primary }}>Net P/L</th>
                  <th style={{ ...TH, width: "6%", textAlign: "center" }}>State</th>
                </tr>
              </thead>
              <tbody>
                {[
                  { label: "Open",   trades: filteredOpen,   isOpenGroup: true  },
                  { label: "Closed", trades: filteredClosed, isOpenGroup: false },
                ].map(({ label, trades: groupTrades, isOpenGroup }) => {
                  if (groupTrades.length === 0) return null;

                  const colCount = (showStratCol ? 1 : 0) + (showSideCol ? 1 : 0) + (showLotMultiplier ? 1 : 0) + (canReplay ? 1 : 0) + 14;   // ── TRADE_REPLAY_LIVE_20261017 ── replay column

                  return (
                    <React.Fragment key={label}>
                      <tr>
                        <td
                          colSpan={colCount}
                          style={{
                            padding:     "6px 12px",
                            background:  isOpenGroup ? "rgba(245,158,11,0.07)" : colors.bg.tertiary,
                            borderTop:   `2px solid ${isOpenGroup ? colors.warning : colors.border.light}`,
                            borderBottom:`1px solid ${isOpenGroup ? alpha(colors.warning, 25) : colors.border.dark}`,
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: spacing.sm }}>
                            {isOpenGroup && (
                              <span style={{
                                width: 7, height: 7, borderRadius: "50%",
                                background: colors.warning,
                                boxShadow: `0 0 6px ${alpha(colors.warning, 60)}`,
                                flexShrink: 0,
                                animation: "sectionPulse 2s ease-in-out infinite",
                              }} />
                            )}
                            <span style={{
                              ...typography.label,
                              fontSize: 10,
                              color: isOpenGroup ? colors.warning : colors.text.muted,
                              letterSpacing: "0.6px",
                            }}>
                              {label}
                            </span>
                            <span style={{
                              fontSize: 10, fontWeight: 700,
                              padding: "1px 6px", borderRadius: 10,
                              background: isOpenGroup ? colors.warningBg : colors.bg.secondary,
                              color:      isOpenGroup ? colors.warning   : colors.text.muted,
                              border:     `1px solid ${isOpenGroup ? alpha(colors.warning, 25) : colors.border.dark}`,
                            }}>
                              {groupTrades.length}
                            </span>
                          </div>
                        </td>
                      </tr>

                      {groupTrades.map((trade, i) => {
                        const isScalp   = isScalpStrategy(trade.strategy_name);
                        const isOpen    = trade.state === "OPEN";
                        const isClosed  = trade.state === "CLOSED";
                        const ltp       = ltpMap[normalizeSymbol(trade.symbol)];
                        const lots      = isScalp ? scalpLots : 1;
                        const rowQty    = (trade.qty || 1) * lots;

                        // Direction (fixed 2026-08-03): the REAL column
                        // first — the old SL-heuristic inverted every short
                        // from strategies without per-leg SLs (TSG/IC set
                        // sl_price=0, so 0>entry read as LONG). Heuristic
                        // retained only as fallback for pre-column rows.
                        const inferredDirection =
                          trade.trade_direction === "SHORT" || trade.trade_direction === "LONG"
                            ? trade.trade_direction
                            : trade.sl_price != null &&
                              trade.entry_price != null &&
                              trade.sl_price > trade.entry_price
                            ? "SHORT"
                            : "LONG";

                        const livePnlVal = isOpen && ltp != null && trade.entry_price != null
                          ? (inferredDirection === "SHORT"
                              ? (trade.entry_price - ltp) * rowQty
                              : (ltp - trade.entry_price) * rowQty)
                          : null;
                        const grossVal   = isOpen && livePnlVal != null
                          ? livePnlVal
                          : (trade.pnl_value || 0) * lots;
                        const rowCharges = isClosed
                          ? calcCharges(trade.entry_price, trade.exit_price, rowQty)
                          : 0;
                        const netVal    = grossVal - rowCharges;

                        const tradeId  = trade.paper_trade_id ?? `${trade.entry_time}_${trade.symbol}`;
                        const isNewRow = newRowIds.has(tradeId);

                        const rowBg      = i % 2 ? colors.bg.secondary : colors.bg.primary;
                        const openAccent = isOpen ? `3px solid ${colors.warning}` : "3px solid transparent";

                        // ── CHANGE 5: show side badge for HA in table too ──
                        const tradeSide = hasSideColumn(trade.strategy_name);

                        return (
                          <tr key={trade.paper_trade_id || i}
                            className={isNewRow ? "pt-new-row" : undefined}
                            style={{
                              background: rowBg,
                              borderTop:  `1px solid ${colors.border.dark}`,
                              transition: "background 0.15s ease",
                              borderLeft: openAccent,
                            }}
                            onMouseEnter={(e) => (e.currentTarget.style.background = colors.bg.tertiary)}
                            onMouseLeave={(e) => (e.currentTarget.style.background = rowBg)}
                          >
                            {canReplay && (   /* ── TRADE_REPLAY_LIVE_20261017 ── open the replay for this row's trade group */
                              <td style={{ ...TD, padding: "4px 6px", overflow: "visible" }}>
                                <button type="button" onClick={() => setReplayKey(replayRowKey(trade))} title="Replay this trade"
                                  aria-label={`Replay trade ${trade.symbol || ""}`}
                                  style={{ width: 24, height: 22, borderRadius: 5, border: `1px solid ${colors.border.light}`,
                                           background: "transparent", color: colors.primary, cursor: "pointer",
                                           fontSize: 10, lineHeight: "20px", padding: 0 }}>▶</button>
                              </td>
                            )}
                            {showStratCol && (
                              <td style={TD}><StrategyChip name={trade.strategy_name} /></td>
                            )}

                            <td style={{ ...TD, ...typography.mono, fontWeight: 600, color: colors.text.primary, whiteSpace: "nowrap" }}>
                              {trade.symbol || "—"}
                            </td>

                            {showSideCol && (
                              <td style={{ ...TD, textAlign: "center" }}>
                                {tradeSide
                                  ? <SideBadge side={trade.side} />
                                  : <span style={{ color: colors.text.muted }}>—</span>}
                              </td>
                            )}

                            <td style={{ ...TD, ...typography.mono, fontSize: 11, color: colors.text.tertiary, whiteSpace: "nowrap" }}>
                              {formatTimestamp(trade.entry_time)}
                            </td>

                            <td style={{ ...TD, ...typography.mono, textAlign: "right" }}>
                              {trade.entry_price != null ? trade.entry_price.toFixed(2) : "—"}
                            </td>

                            <td style={{ ...TD, ...typography.mono, textAlign: "right", color: colors.loss }}>
                              {trade.sl_price != null ? trade.sl_price.toFixed(2) : "—"}
                            </td>

                            <td style={{ ...TD, ...typography.mono, textAlign: "right", color: colors.profit }}>
                              {trade.tp_price != null ? trade.tp_price.toFixed(2) : "—"}
                            </td>

                            <td style={{ ...TD, textAlign: "right" }}>
                              <LtpCell
                                ltp={ltp}
                                entryPrice={trade.entry_price}
                                slPrice={trade.sl_price}
                                tpPrice={trade.tp_price}
                                isOpen={isOpen}
                                tradeDirection={inferredDirection}
                              />
                            </td>

                            <td style={{ ...TD, ...typography.mono, fontSize: 11, color: colors.text.tertiary, whiteSpace: "nowrap" }}>
                              {trade.exit_time ? formatTimestamp(trade.exit_time) : "—"}
                            </td>

                            <td style={{ ...TD, ...typography.mono, textAlign: "right" }}>
                              {trade.exit_price != null ? Number(trade.exit_price).toFixed(2) : "—"}
                            </td>

                            <td style={TD}>
                              <ExitReasonBadge reason={trade.exit_reason} />
                            </td>

                            <td style={{ ...TD, textAlign: "center" }}>
                              {(() => {
                                // Actual lots the trade used, derived from stored qty.
                                const actualLots =
                                  trade.qty != null && LOT_SIZE > 0 && trade.qty % LOT_SIZE === 0
                                    ? trade.qty / LOT_SIZE
                                    : null;
                                return (
                                  <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 1 }}>
                                    <span style={{ ...typography.mono, fontSize: 12, fontWeight: 700, color: colors.text.secondary }}>
                                      {actualLots != null
                                        ? `${actualLots} lot${actualLots !== 1 ? "s" : ""}`
                                        : (trade.qty != null ? trade.qty : "—")}
                                    </span>
                                    {isScalp && scalpLots > 1 && (
                                      <span style={{ fontSize: 9, color: colors.primary, fontWeight: 500 }}>
                                        ×{scalpLots} sim
                                      </span>
                                    )}
                                  </div>
                                );
                              })()}
                            </td>

                            <td style={{
                              ...TD, ...typography.mono, textAlign: "right", ...pnlStyle(grossVal), fontSize: 13,
                              background: (isClosed || (isOpen && livePnlVal != null)) && grossVal !== 0
                                ? grossVal > 0 ? colors.profitBg : colors.lossBg : "transparent",
                            }}>
                              {isClosed && grossVal !== 0
                                ? `${grossVal > 0 ? "+" : ""}₹${Math.round(grossVal).toLocaleString("en-IN")}`
                                : isOpen && livePnlVal != null
                                ? <>{livePnlVal > 0 ? "+" : ""}₹{Math.round(livePnlVal).toLocaleString("en-IN")} <span style={{ color: colors.text.muted, fontSize: 9, fontWeight: 400 }}>LIVE</span></>
                                : "—"}
                            </td>

                            <td style={{ ...TD, ...typography.mono, textAlign: "right", color: isClosed ? colors.loss : colors.text.muted, fontSize: 12 }}>
                              {isClosed && rowCharges > 0
                                ? `−₹${Math.round(rowCharges).toLocaleString("en-IN")}` : "—"}
                            </td>

                            {showLotMultiplier && (
                              <td style={{
                                ...TD, ...typography.mono, textAlign: "right",
                                ...pnlStyle(netVal), fontSize: 13, fontWeight: 700,
                                background: isClosed && netVal !== 0
                                  ? netVal > 0 ? "rgba(16,185,129,0.18)" : "rgba(239,68,68,0.18)" : "transparent",
                              }}>
                                {isClosed && grossVal !== 0 ? (
                                  <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 1 }}>
                                    <span>{netVal > 0 ? "+" : ""}₹{Math.round(netVal).toLocaleString("en-IN")}</span>
                                    {isScalp && scalpLots > 1 && (
                                      <span style={{ fontSize: 9, color: colors.primary, fontWeight: 500 }}>×{scalpLots} lots</span>
                                    )}
                                  </div>
                                ) : "—"}
                              </td>
                            )}
                            {!showLotMultiplier && (
                              <td style={{
                                ...TD, ...typography.mono, textAlign: "right",
                                ...pnlStyle(netVal), fontSize: 13, fontWeight: 700,
                                background: isClosed && netVal !== 0
                                  ? netVal > 0 ? "rgba(16,185,129,0.18)" : "rgba(239,68,68,0.18)" : "transparent",
                              }}>
                                {isClosed && grossVal !== 0
                                  ? `${netVal > 0 ? "+" : ""}₹${Math.round(netVal).toLocaleString("en-IN")}` : "—"}
                              </td>
                            )}

                            <td style={{ ...TD, textAlign: "center" }}>
                              <span style={{
                                padding: "3px 10px", borderRadius: 5, fontSize: 11, fontWeight: 600,
                                background: isOpen ? colors.warningBg : colors.bg.tertiary,
                                color:      isOpen ? colors.warning   : colors.text.muted,
                                border:     `1px solid ${isOpen ? colors.warning : colors.border.light}40`,
                                textTransform: "uppercase", letterSpacing: "0.3px",
                              }}>
                                {trade.state || "—"}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      )}

      {/* ── TRADE_REPLAY_LIVE_20261017 ── full-screen replay (admin only; fixed overlay) */}
      {canReplay && replayKey != null && (
        <TradeReplay runId="live:trades" tradeId={replayKey} navKeys={replayNavKeys} sourceLabel="Trades"
          fetchUrl={(k) => `${getApiBase()}/api/replay/trade?scope=trades&key=${encodeURIComponent(k)}`}
          onClose={() => setReplayKey(null)} />
      )}

      {/* ── MARGIN_LOG_20261016 ── real margin of the open positions, sampled every 5 min */}
      {/* ── LIVE_SIZER_20261024 ── lots from one shared account, suggested every trading morning */}
      <LiveSizer />
      <MarginLog />

      <style>{`
        @keyframes ptNewRow {
          0%   { background: rgba(16, 185, 129, 0.22); box-shadow: inset 0 0 0 1px rgba(16,185,129,0.5); }
          60%  { background: rgba(16, 185, 129, 0.10); box-shadow: inset 0 0 0 1px rgba(16,185,129,0.2); }
          100% { background: transparent; box-shadow: none; }
        }
        .pt-new-row {
          animation: ptNewRow 1.5s ease-out forwards;
        }
        @keyframes sectionPulse {
          0%, 100% { opacity: 1; }
          50%       { opacity: 0.4; }
        }
      `}</style>
    </div>
  );
}