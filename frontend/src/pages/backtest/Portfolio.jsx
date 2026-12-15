// frontend/src/pages/backtest/Portfolio.jsx
//
// ── PORTFOLIO_VIEW ── Multi-strategy portfolio composition (2–3 runs over the
// SAME date range).
//
// COMPOSITION, NOT CO-SIMULATION: strategies are fully isolated in live and in
// backtest (no shared slot, no shared MTM caps, no cross-strategy state), so
// running e.g. SCALP_V3 + SCALP_V5 "together" is mathematically identical to
// running each alone and summing their time-aligned realized-P&L streams.
// This view therefore merges the PERSISTED trades of the selected runs and
// computes combined analytics client-side. No runner is touched; no backend
// change; no live-money path involved.
//
// NOT modeled (v2 / needs a real combined runner): a shared portfolio-level
// max-loss/kill-switch across strategies. Each run keeps its OWN caps.
//
// CORRECTNESS — exit-realized equity: composed curves book each trade's net
// P&L at exit_ts (when it actually realizes), NOT entry_ts. Interleaving two
// strategies' trades by entry time would book P&L before it exists and
// distort the combined drawdown — the one number this page exists for. As a
// consequence, the per-strategy Max DD shown HERE can differ slightly from
// the same run's own Advanced tab (which steps its curve at entry_ts).
//
// Selection rules: 2–3 runs · one run per strategy · identical
// date_from/date_to · status "done". Composition is blocked (with the exact
// reason) otherwise. No silent range intersection — that would quietly change
// what the numbers mean.
//
// DATA SOURCES (all existing endpoints — nothing new server-side):
//   GET  /api/backtest/runs?limit=N     → list incl. summary + config
//   GET  /api/backtest/runs/{run_id}    → full detail incl. trades (lazy)
//   GET  /api/backtest/queue/status     → used to group "PF:" labeled jobs
//   POST /api/backtest/queue/enqueue    → stage a portfolio (label convention)
//   POST /api/backtest/queue/start      → optional auto-start after staging

import React, { useEffect, useState, useMemo, useCallback, useRef } from "react";
import { fyTaxOf } from "./lotCompounding";   // ── PF_NET_AFTER_TAX_20260930 ── fallback when a run has no stamped schedule
import { lotCompOf, baseLotsOf, lotSizeOf, taxActiveOf } from "./lotCompounding";   // ── PF_PDF_REDACT_20261015 ──
import { SHARED_DEFAULTS, sharedSettingsOf, sharedSizingErrors, applySharedEquity,
         sharedSizingBlockOf, sharedAccountBlockOf } from "./portfolioSizing";   // ── PF_SHARED_EQUITY_20261024 ── portfolio-level compounding
import { STRATEGY_DISPLAY } from "../../strategies/displayNames";   // ── PF_PDF_CODENAME_20261015 ── non-admin codenames
import { getApiBase } from "../../api/base";   // ── PF_SAVED_PDF_20261008 ── raw fetch for the PDF bytes

// ── PF_MAX (2026-08-04) ── raised 3 → 5. Single source of truth for the
// portfolio size cap: selection validation, auto-detected PF grouping, the
// strategy staging picker and its labels all read this. Everything
// downstream is data-driven (auto-fit grids, mapped NxN correlation matrix),
// so the cap is the only thing that needed to move. Colours are safe at 5:
// ACCENT is keyed by strategy_id, and PF_VALIDATE already enforces ONE run
// per strategy — so 5 runs are always 5 distinct strategies, and ACCENT
// defines 14. The correlation matrix grows 3x3 → 5x5 (10 distinct pairs
// instead of 3), which is the main visual change to sanity-check.
const MAX_PF = 5;
const PF_LABEL_PREFIX = "PF:";

// Strategy accents — matches the app-wide accent map.
const ACCENT = {
  SCALP_V1: "#f59e0b", SCALP_V3: "#ec4899",
  SCALP_V5: "#06b6d4", HA_V1: "#14b8a6", HA_SELL: "#2dd4bf",
  WICK_V1: "#a3e635", IC_V1: "#6366f1", IC_V2: "#818cf8", IC_V4: "#0ea5e9", IC_V3: "#a5b4fc" /* ── IC3_BACKTEST_20261205 ── */, PST_V1: "#f43f5e", PST_SELL: "#fb7185", PST_HEDGE: "#be123c", BB_V1: "#3b82f6", BB_V2: "#60a5fa",
  TMA_V1: "#8b5cf6",   // ── TMA_V1 ── violet-500 (distinct from every accent above)
  TMA_V2: "#c084fc",   // ── TMA_V2 ── purple-400 (distinct from every accent above)
  TSG_V1: "#d946ef",   // ── TSG_V1 ── fuchsia-500 (distinct from every accent above)
  TSG_V2: "#a855f7",   // ── TSG_V2_20261216 ──
  GC_V1: "#38bdf8",    // ── GC_V1 ── sky-400
  VET_V1: "#f97316",   // ── VET_V1 ── orange-500 (distinct from every accent above)
  ORB_V1: "#f59e0b",   // ── ORB_V1 ──
  EMC_V1: "#e11d48",   // ── EMC_V1_20261011 ──
};
const STRAT_LABEL = {
  SCALP_V1: "V1", SCALP_V3: "V3", SCALP_V5: "V5",
  HA_V1: "HA", HA_SELL: "HAS", WICK_V1: "WICK", IC_V1: "IC", IC_V2: "IC2", IC_V4: "IC4", IC_V3: "IC3" /* ── IC3_BACKTEST_20261205 ── */, PST_V1: "PST", PST_SELL: "PSTS", PST_HEDGE: "PSTH", BB_V1: "BB1", BB_V2: "BB2",
  TMA_V1: "TMA",   // ── TMA_V1 ──
  TMA_V2: "TMA2",  // ── TMA_V2 ──
  TSG_V1: "TSG",   // ── TSG_V1 ──
  TSG_V2: "TSG2",   // ── TSG_V2_20261216 ──
  GC_V1: "GC",     // ── GC_V1 ──
  VET_V1: "VET",   // ── VET_V1 ──
  ORB_V1: "ORB",   // ── ORB_V1 ──
  EMC_V1: "EMC",   // ── EMC_V1_20261011 ──
  CBO_V1: "CBO", BRK_V1: "BRK",   // ── PF_FAVOURITES_20260830 ──
};
// Strategies the launch panel can stage (SCALP page scope — buildConfig
// supports exactly these).
// ── WICK_PST_V1_REMOVAL ── WICK_V1 / PST_V1 dropped from the launcher (their
// runners are gone). The colour + short-label maps above deliberately keep
// their entries so archived runs still plot and label correctly.
const LAUNCHABLE = ["SCALP_V1", "SCALP_V3", "SCALP_V5", "HA_V1", "IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2", "TSG_V1", "TSG_V2"];   // ── PST_REMOVAL_20260909 ── PST launch chips removed

// Lot sizes for the premium-notional exposure estimate (qty = lots × lot size).
const LOT_SIZE = { NIFTY: 65, BANKNIFTY: 30 };

/* ── PF_HELPERS BEGIN ── local copies of the tiny trade-math helpers.
   (netOf/safeNum are module-private in Backtest.jsx; duplicated here verbatim
   so this file stays drop-in with zero extra exports.) */
const safeNum = (v) => (typeof v === "number" && isFinite(v) ? v : 0);
const netOf = (t) => (t.net_pnl != null ? safeNum(t.net_pnl) : safeNum(t.pnl) - safeNum(t.charges));

/* ── PF_NET_AFTER_TAX_20260930 BEGIN ── a run with the lot-compounding tax
   option carries its FY tax schedule in the summary (lot_comp_tax_fy: fy,
   net, taxable, tax, settled — the same stamps Compare's "Net after tax"
   reads). The portfolio spreads each FY's tax over that FY's trades pro rata:
   every trade closed in the FY is scaled by (FY net − FY tax) ÷ FY net. So
     • the strategy total = net − tax withdrawn − tax due = Compare's figure,
     • no month changes sign (the factor is > 0: tax ≤ rate × FY net),
     • a loss inside a profitable year shrinks too (it saved tax),
     • a losing FY has no tax (its loss carries forward, as in the engine).
   Runs without a schedule stay pre-tax. */
const IST_S = 19800;
export function fyLabelOfTs(ts, m = 4) {        // same label as the backend's fy_label: "2024-25"
  const d = new Date((Number(ts) + IST_S) * 1000);
  const y = d.getUTCMonth() + 1 >= m ? d.getUTCFullYear() : d.getUTCFullYear() - 1;
  return `${y}-${String((y + 1) % 100).padStart(2, "0")}`;
}
export function netAfterTaxOfSummary(s) {
  if (!s || s.lot_comp_tax_paid == null || s.net_pnl == null) return null;
  return Number(s.net_pnl) - (Number(s.lot_comp_tax_paid) || 0) - (Number(s.lot_comp_tax_accrued) || 0);
}
export function taxPlanOf(run, trades) {
  const s = run?.summary || {};
  const cfg = run?.config || {};
  let fys = Array.isArray(s.lot_comp_tax_fy) ? s.lot_comp_tax_fy : null;
  let source = "run summary";
  if (!fys) {
    const t = fyTaxOf(trades, cfg, run?.date_to);
    if (t && t.on) { fys = t.fys; source = "recomputed from trades"; }
  }
  if (!fys || !fys.length) return null;
  const m = Math.min(12, Math.max(1, Math.floor(Number(cfg.lot_comp_tax_fy_start_month) || 4)));
  const taxBy = new Map();
  for (const f of fys) taxBy.set(String(f.fy), (taxBy.get(String(f.fy)) || 0) + (Number(f.tax) || 0));
  const bucket = new Map();
  for (const t of trades || []) {
    if (!t || !t.exit_ts || t.exit_price == null) continue;
    const k = fyLabelOfTs(t.exit_ts, m);
    bucket.set(k, (bucket.get(k) || 0) + netOf(t));
  }
  const factor = new Map();
  let tax = 0, unplaced = 0;
  for (const [k, tx] of taxBy) {
    const net = bucket.get(k) || 0;
    if (tx > 0 && net > tx) { factor.set(k, (net - tx) / net); tax += tx; }
    else if (tx > 0) unplaced += tx;          // stamped tax with no matching profit in the loaded trades
  }
  const ratePct = Number(cfg.lot_comp_tax_pct) || (fys[0] && fys[0].taxable > 0 ? (fys[0].tax / fys[0].taxable) * 100 : 0);
  return { m, factor, tax, unplaced, ratePct, source,
           factorOf: (t) => factor.get(fyLabelOfTs(t.exit_ts, m)) ?? 1 };
}

// month keys "YYYY-MM" from first to last inclusive (calendar-continuous)
function monthRange(a, b) {
  const out = [];
  let [y, mo] = a.split("-").map(Number);
  const [yb, mb] = b.split("-").map(Number);
  while (y < yb || (y === yb && mo <= mb)) {
    out.push(`${y}-${String(mo).padStart(2, "0")}`);
    mo += 1;
    if (mo > 12) { mo = 1; y += 1; }
  }
  return out;
}
// green / red counts, % green, best / worst month, longest run of red months.
// A month the column did not trade is "idle": not a colour, and it ends a red run.
export function monthColumnStats(months, vals, traded) {
  let green = 0, red = 0, flat = 0, idle = 0, worst = null, best = null;
  let run = 0, runFrom = null, maxRun = 0, maxFrom = null, maxTo = null;
  months.forEach((mk, k) => {
    if (!traded[k]) { idle++; run = 0; return; }
    const v = vals[k];
    if (v > 0) green++; else if (v < 0) red++; else flat++;
    if (worst == null || v < worst.v) worst = { v, m: mk };
    if (best == null || v > best.v) best = { v, m: mk };
    if (v < 0) {
      if (run === 0) runFrom = mk;
      run++;
      if (run > maxRun) { maxRun = run; maxFrom = runFrom; maxTo = mk; }
    } else run = 0;
  });
  return { green, red, flat, idle, worst, best, maxRedRun: maxRun, redRunFrom: maxFrom, redRunTo: maxTo,
           pctGreen: green + red ? (green / (green + red)) * 100 : null };
}
/* ── PF_NET_AFTER_TAX_20260930 END ── */

// IST calendar-day key of an epoch (fixed +5:30, same convention as istHM).
function istDayKey(epoch) {
  const d = new Date((epoch + 5.5 * 3600) * 1000);
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
}

function fmtDayLabel(key) {
  const [y, m, d] = key.split("-");
  return new Date(Number(y), Number(m) - 1, Number(d))
    .toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
}
function fmtMonthLabel(key) {
  const [y, m] = key.split("-");
  return `${new Date(Number(y), Number(m) - 1, 1).toLocaleString("en-IN", { month: "short" })} ${y}`;
}
function fmtDurS(s) {
  if (!s) return "0m";
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h}h ${m}m` : `${m}m`;
}

// Pearson correlation. null when undefined (n<2 or zero variance).
function pearson(xs, ys) {
  const n = xs.length;
  if (n < 2) return null;
  const mx = xs.reduce((a, b) => a + b, 0) / n;
  const my = ys.reduce((a, b) => a + b, 0) / n;
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < n; i++) {
    const dx = xs[i] - mx, dy = ys[i] - my;
    sxy += dx * dy; sxx += dx * dx; syy += dy * dy;
  }
  if (sxx === 0 || syy === 0) return null;
  return sxy / Math.sqrt(sxx * syy);
}
/* ── PF_HELPERS END ── */

/* ── PF_EXPOSURE BEGIN ── interval sweep over all open trades across the
   selected strategies. Yields the honest-capital picture composition assumes:
   max concurrent open trades, max strategies simultaneously in-trade, peak
   combined premium NOTIONAL (entry_price × lots × lot size — capital outlay
   for LONG legs; for SHORT strategies actual requirement is exchange margin,
   which is larger — flagged in the UI), and the share of in-trade time where
   ≥2 strategies hold positions at once. */
function exposureSweep(perStrat) {
  const evs = [];
  perStrat.forEach((s, si) => {
    const lots = Number(s.run.config?.quantity?.lots ?? 0);
    const lot = LOT_SIZE[String(s.run.underlying || "NIFTY").toUpperCase()] ?? LOT_SIZE.NIFTY;
    const qty = lots * lot;
    for (const t of s.closed) {
      if (!t.entry_ts || !t.exit_ts || t.exit_ts <= t.entry_ts) continue;
      const notional = safeNum(t.entry_price) * (Number(t.qty) > 0 ? Number(t.qty) : qty);   // ── LOT_COMP_20260924 ── per-trade qty (compounded runs)
      evs.push({ ts: t.entry_ts, si, dCnt: +1, dNot: +notional });
      evs.push({ ts: t.exit_ts, si, dCnt: -1, dNot: -notional });
    }
  });
  // entries before exits on timestamp ties → conservative (higher) peak
  evs.sort((a, b) => a.ts - b.ts || b.dCnt - a.dCnt);
  const perCnt = perStrat.map(() => 0);
  let cnt = 0, notional = 0, maxCnt = 0, peakNotional = 0, maxStrats = 0;
  let lastTs = null, tAny = 0, tMulti = 0;
  for (const e of evs) {
    if (lastTs != null && e.ts > lastTs) {
      const dt = e.ts - lastTs;
      const strats = perCnt.reduce((n, x) => n + (x > 0 ? 1 : 0), 0);
      if (strats >= 1) tAny += dt;
      if (strats >= 2) tMulti += dt;
    }
    cnt += e.dCnt; perCnt[e.si] += e.dCnt; notional += e.dNot;
    if (cnt > maxCnt) maxCnt = cnt;
    if (notional > peakNotional) peakNotional = notional;
    const strats = perCnt.reduce((n, x) => n + (x > 0 ? 1 : 0), 0);
    if (strats > maxStrats) maxStrats = strats;
    lastTs = e.ts;
  }
  return {
    maxConcurrent: maxCnt, maxStrats, peakNotional,
    overlapPct: tAny > 0 ? (tMulti / tAny) * 100 : 0,
    tAny, tMulti,
  };
}
/* ── PF_EXPOSURE END ── */

/* ── PF_COMPOSE BEGIN ── the portfolio math. Input: [{run, trades}] with
   trades loaded for every entry. Everything downstream renders from this. */
export function composePortfolio(entries, opts = {}) {
  const afterTax = opts.afterTax !== false;   // ── PF_NET_AFTER_TAX_20260930 ── default: after tax where a run has it
  const perStrat = entries.map(({ run, trades }) => {
    const closed = (trades || []).filter((t) => t.exit_ts && t.exit_price != null);
    const plan = opts.planOf ? opts.planOf(run, trades) : taxPlanOf(run, trades);   // ── PF_SHARED_EQUITY_20261024 ── shared-equity mode hands in the portfolio FY plan
    const useTax = afterTax && !!plan;
    const preTaxNet = closed.reduce((a, t) => a + netOf(t), 0);
    // realization events at exit_ts (see header note); after-tax: FY factor per trade
    const events = closed
      .map((t) => ({ ts: t.exit_ts, net: useTax ? netOf(t) * plan.factorOf(t) : netOf(t) }))
      .sort((a, b) => a.ts - b.ts);
    let eq = 0, peak = 0, dd = 0;
    const curve = events.map((e) => {
      eq += e.net;
      if (eq > peak) peak = eq;
      if (peak - eq > dd) dd = peak - eq;
      return { ts: e.ts, value: eq };
    });
    const daily = new Map();
    for (const e of events) {
      const k = istDayKey(e.ts);
      daily.set(k, (daily.get(k) || 0) + e.net);
    }
    return { run, closed, events, curve, net: eq, maxDD: dd, tradeCount: closed.length, daily,
             preTaxNet, taxAvailable: !!plan, taxed: useTax, tax: useTax ? plan.tax : 0,
             taxUnplaced: useTax ? plan.unplaced : 0, taxRate: plan ? plan.ratePct : null, taxSource: plan ? plan.source : null };
  });

  // merged combined curve + the combined-DD window (peak → trough)
  const merged = perStrat
    .flatMap((s, si) => s.events.map((e) => ({ ts: e.ts, net: e.net, si })))
    .sort((a, b) => a.ts - b.ts);
  let eq = 0, peak = 0, dd = 0, peakTs = null, ddPeakTs = null, ddTroughTs = null;
  const combined = merged.map((e) => {
    eq += e.net;
    if (eq > peak) { peak = eq; peakTs = e.ts; }
    if (peak - eq > dd) { dd = peak - eq; ddPeakTs = peakTs; ddTroughTs = e.ts; }
    return { ts: e.ts, value: eq };
  });

  // which strategy dug (or filled) the hole during the combined-DD window
  const ddContrib = perStrat.map((s) =>
    ddPeakTs == null ? 0 :
      s.events.filter((e) => e.ts > ddPeakTs && e.ts <= ddTroughTs)
        .reduce((a, b) => a + b.net, 0));

  // day table over the union of realization days
  const dayKeys = [...new Set(perStrat.flatMap((s) => [...s.daily.keys()]))].sort();
  const days = dayKeys.map((k) => {
    const per = perStrat.map((s) => s.daily.get(k) || 0);
    return { day: k, per, total: per.reduce((a, b) => a + b, 0) };
  });

  // pairwise Pearson correlation of daily nets (union of the pair's trading
  // days; a day one side didn't trade counts as 0 for that side — days where
  // NEITHER traded are excluded so quiet stretches don't inflate r)
  const n = perStrat.length;
  const corr = Array.from({ length: n }, () => Array(n).fill(null));
  for (let i = 0; i < n; i++) {
    corr[i][i] = 1;
    for (let j = i + 1; j < n; j++) {
      const keys = [...new Set([...perStrat[i].daily.keys(), ...perStrat[j].daily.keys()])];
      const xs = keys.map((k) => perStrat[i].daily.get(k) || 0);
      const ys = keys.map((k) => perStrat[j].daily.get(k) || 0);
      const r = pearson(xs, ys);
      corr[i][j] = r; corr[j][i] = r;
    }
  }

  // diversification day-stats
  const rescuedDays = days.filter((d) => d.total > 0 && d.per.some((p) => p < 0)).length;
  const clusterDays = days.filter((d) => d.per.filter((p) => p < 0).length >= 2).length;
  const redDays = days.filter((d) => d.total < 0).length;
  const greenDays = days.filter((d) => d.total > 0).length;
  const worstCombinedDay = days.length
    ? days.reduce((w, d) => (d.total < w.total ? d : w)) : null;
  const worstIndividual = perStrat.map((s) => {
    let worst = null;
    for (const [k, v] of s.daily) if (worst == null || v < worst.v) worst = { k, v };
    return worst;
  });

  // monthly rollup (per strategy + combined) — ── PF_NET_AFTER_TAX_20260930 ──
  // calendar-continuous (a month nobody traded is shown, not skipped, so red
  // runs are real consecutive months) with per-strategy trade counts
  const monthMap = new Map();
  const mKeys = days.map((d) => d.day.slice(0, 7));
  if (mKeys.length) for (const m of monthRange(mKeys[0], mKeys[mKeys.length - 1])) {
    monthMap.set(m, { month: m, per: perStrat.map(() => 0), n: perStrat.map(() => 0), total: 0 });
  }
  perStrat.forEach((s, i) => {
    for (const e of s.events) {
      const row = monthMap.get(istDayKey(e.ts).slice(0, 7));
      if (!row) continue;
      row.per[i] += e.net;
      row.n[i] += 1;
      row.total += e.net;
    }
  });
  const monthly = [...monthMap.values()].sort((a, b) => a.month.localeCompare(b.month));
  const monthKeys = monthly.map((r) => r.month);
  const monthlyStats = {
    per: perStrat.map((_, i) => monthColumnStats(monthKeys, monthly.map((r) => r.per[i]), monthly.map((r) => r.n[i] > 0))),
    combined: monthColumnStats(monthKeys, monthly.map((r) => r.total), monthly.map((r) => r.n.some((x) => x > 0))),
  };

  const sumIndDD = perStrat.reduce((a, s) => a + s.maxDD, 0);
  const combinedNet = perStrat.reduce((a, s) => a + s.net, 0);

  return {
    perStrat, combined,
    combinedNet, combinedMaxDD: dd, ddPeakTs, ddTroughTs, ddContrib,
    sumIndDD,
    ddReduction: sumIndDD > 0 ? (1 - dd / sumIndDD) * 100 : null,
    returnToDD: dd > 0 ? combinedNet / dd : (combinedNet > 0 ? Infinity : 0),
    days, corr,
    rescuedDays, clusterDays, redDays, greenDays,
    worstCombinedDay, worstIndividual,
    monthly, monthlyStats,
    afterTax, anyTaxed: perStrat.some((s) => s.taxed), anyTaxAvailable: perStrat.some((s) => s.taxAvailable),
    combinedTax: perStrat.reduce((a, s) => a + s.tax, 0),
    exposure: exposureSweep(perStrat),
  };
}
/* ── PF_COMPOSE END ── */

/* ── PF_SAVED_PDF_20261008 BEGIN ── the PDF report payload. Every number is
   taken from the composed `pf` exactly as the page renders it (same basis,
   same tax spreading, same exit-realized DD), and labels are formatted here
   with the page's own formatters — the backend only lays it out. So the PDF
   can never disagree with the screen. Infinity travels as null + *_inf.
   ── PF_PDF_REDACT_20261015 ── the PDF is for sharing: NO params, notes, run
   ids, strategy ids or intraday times leave the page. ctx.anonymous (default
   true) also replaces strategy names with "Strategy A/B/…" and drops the
   portfolio name. Each strategy carries a `sizing` block instead. */
export function reportSizingOf(run, closed) {
  const cfg = run?.config || {};
  const s = run?.summary || {};
  const lc = lotCompOf(cfg, run?.date_from, run?.date_to, s);
  const ls = lotSizeOf(cfg, run?.strategy_id, run?.underlying);
  let qMin = Number(s.qty_min) > 0 ? Number(s.qty_min) : null;
  let qMax = Number(s.qty_max) > 0 ? Number(s.qty_max) : null;
  if (qMax == null) {
    const qs = (closed || []).map((t) => Number(t.qty)).filter((q) => q > 0);
    if (qs.length) { qMin = Math.min(...qs); qMax = Math.max(...qs); }
  }
  const lots = (q) => (q != null && ls ? Math.round(q / ls) : null);
  const n = (v) => (Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v) : null);
  return {
    base_lots: baseLotsOf(cfg),
    mode: lc ? lc.mode : "fixed",
    step_months: lc && lc.mode === "calendar" ? lc.step : null,
    add_lots: lc && lc.mode === "calendar" ? lc.add : null,
    max_lots: lc && lc.max ? lc.max : null,
    capital_per_lot: lc ? n(lc.cpl) : n(cfg.lot_comp_capital_per_lot),
    dd_limit_pct: lc && lc.ddLimit ? lc.ddLimit : null,
    dd_mode: lc && lc.ddLimit ? lc.ddMode : null,
    dd_release_pct: lc && lc.ddLimit ? lc.ddRelease : null,
    lots_min: lots(qMin), lots_max: lots(qMax),
    tax_pct: taxActiveOf(cfg) ? Number(cfg.lot_comp_tax_pct) : null,
  };
}
export function buildPortfolioReportPayload(pf, ctx = {}) {
  const fin = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  const anonymous = ctx.anonymous !== false;
  // ── PF_PDF_CODENAME_20261015 ── shared reports use the codename non-admin users see
  // (Velvet, Tigris…); a strategy without one falls back to "Strategy A/B/…"
  const alias = new Map(pf.perStrat.map((s, i) => [s.run.strategy_id,
    STRATEGY_DISPLAY[s.run.strategy_id]?.code || `Strategy ${String.fromCharCode(65 + i)}`]));
  const lab = (sid) => (anonymous ? alias.get(sid) || "Strategy" : STRAT_LABEL[sid] || sid);
  const dateOf = (ts) => fmtDayLabel(istDayKey(ts));   // dates only: intraday times reveal entry timing
  const rddOf = (s) => (s.maxDD > 0 ? s.net / s.maxDD : (s.net > 0 ? Infinity : 0));
  const best = pf.perStrat.length ? Math.max(...pf.perStrat.map(rddOf)) : null;
  const down = (pts, max = 1200) => {
    const step = pts.length > max ? Math.ceil(pts.length / max) : 1;
    const kept = pts.filter((_, i) => i % step === 0 || i === pts.length - 1);
    return { ts: kept.map((p) => p.ts), v: kept.map((p) => fin(p.value) ?? 0) };
  };
  const stat = (x) => ({
    green: x.green, red: x.red, idle: x.idle, pct_green: fin(x.pctGreen), max_red_run: x.maxRedRun,
    red_run_label: x.maxRedRun ? `${fmtMonthLabel(x.redRunFrom)} to ${fmtMonthLabel(x.redRunTo)}` : null,
    worst: x.worst ? { v: fin(x.worst.v), label: fmtMonthLabel(x.worst.m) } : null,
    best: x.best ? { v: fin(x.best.v), label: fmtMonthLabel(x.best.m) } : null,
  });
  const strategies = pf.perStrat.map((s, i) => {
    const sid = s.run.strategy_id;
    const rdd = rddOf(s);
    const wi = pf.worstIndividual[i];
    const dayRow = wi ? pf.days.find((d) => d.day === wi.k) : null;
    return {
      label: lab(sid), color: ACCENT[sid] || "#6b6680",
      sizing: pf.shared ? sharedSizingBlockOf(pf.shared, i) : reportSizingOf(s.run, s.closed),   // ── PF_SHARED_EQUITY_20261024 ──
      net: fin(s.net), pre_tax_net: fin(s.preTaxNet), tax: fin(s.tax), taxed: !!s.taxed,
      max_dd: fin(s.maxDD), rdd: rdd === Infinity ? null : fin(rdd), rdd_inf: rdd === Infinity,
      trades: s.tradeCount,
      share: pf.combinedNet !== 0 ? fin((s.net / pf.combinedNet) * 100) : null,
      dd_contrib: fin(pf.ddContrib[i]),
      worst_day: wi ? { label: fmtDayLabel(wi.k), v: fin(wi.v), portfolio_total: dayRow ? fin(dayRow.total) : null } : null,
    };
  });
  return {
    v: 1,
    anonymous,
    name: anonymous ? null : (ctx.name || strategies.map((s) => s.label).join(" + ")),
    period: ctx.period || {},
    generated_label: ctx.generatedLabel || `${new Date().toLocaleString("en-IN", {
      day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
      timeZone: "Asia/Kolkata" })} IST`,
    basis: pf.afterTax ? "after" : "before",
    any_taxed: !!pf.anyTaxed, any_tax_available: !!pf.anyTaxAvailable, combined_tax: fin(pf.combinedTax),
    portfolio_sizing: pf.shared ? sharedAccountBlockOf(pf.shared) : null,   // ── PF_SHARED_EQUITY_20261024 ── the shared account
    strategies,
    kpis: {
      combined_net: fin(pf.combinedNet), combined_max_dd: fin(pf.combinedMaxDD),
      dd_reduction: fin(pf.ddReduction), sum_ind_dd: fin(pf.sumIndDD),
      return_to_dd: pf.returnToDD === Infinity ? null : fin(pf.returnToDD), return_to_dd_inf: pf.returnToDD === Infinity,
      best_single: best === Infinity ? null : fin(best), best_single_inf: best === Infinity,
    },
    dd_window: pf.ddPeakTs ? { from_label: dateOf(pf.ddPeakTs), to_label: dateOf(pf.ddTroughTs) } : null,
    corr: pf.corr.map((row) => row.map(fin)),
    days: {
      rescued: pf.rescuedDays, cluster: pf.clusterDays, red: pf.redDays, green: pf.greenDays, total: pf.days.length,
      worst_combined: pf.worstCombinedDay ? { label: fmtDayLabel(pf.worstCombinedDay.day), total: fin(pf.worstCombinedDay.total) } : null,
    },
    exposure: {
      max_concurrent: pf.exposure.maxConcurrent, max_strats: pf.exposure.maxStrats, n_strats: pf.perStrat.length,
      peak_notional: fin(pf.exposure.peakNotional), overlap_pct: fin(pf.exposure.overlapPct),
      t_multi_label: fmtDurS(pf.exposure.tMulti), t_any_label: fmtDurS(pf.exposure.tAny),
    },
    monthly: {
      months: pf.monthly.map((m) => ({ label: fmtMonthLabel(m.month), per: m.per.map(fin), n: m.n, total: fin(m.total) })),
      stats: { per: pf.monthlyStats.per.map(stat), combined: stat(pf.monthlyStats.combined) },
    },
    equity: [
      ...pf.perStrat.map((s) => ({ label: lab(s.run.strategy_id), color: ACCENT[s.run.strategy_id] || "#6b6680",
        thick: false, ...down(s.curve) })),
      { label: "Portfolio", color: "#6d28d9", thick: true, ...down(pf.combined) },
    ].filter((s) => s.ts.length >= 2),
  };
}
// FastAPI errors arrive as '{"detail":"…"}' text inside Error.message
export function errDetail(e) {
  const t = String((e && e.message) || e || "");
  try { const j = JSON.parse(t); if (j && j.detail) return typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not JSON */ }
  return t;
}
/* ── PF_SAVED_PDF_20261008 END ── */

/* ── PF_EQUITY_CHART BEGIN ── time-axis multi-series equity chart. Unlike the
   Compare overlay (index-based x), the x-axis here is REAL TIME, so the
   strategies and the combined curve interleave exactly as they did on the
   calendar — required for the combined-DD story to read correctly. Curves are
   downsampled for render only (math above always uses every event). */
function PortfolioEquityChart({ pf, width, height = 300, c, fmtInr }) {
  const series = [
    ...pf.perStrat.map((s) => ({
      key: s.run.run_id,
      label: `${STRAT_LABEL[s.run.strategy_id] || s.run.strategy_id}`,
      color: ACCENT[s.run.strategy_id] || c.text.secondary,
      points: s.curve, thick: false, end: s.net,
    })),
    { key: "__pf__", label: "Portfolio", color: c.primary, points: pf.combined, thick: true, end: pf.combinedNet },
  ].filter((s) => s.points.length >= 2);
  if (!series.length) {
    return <div style={{ padding: "40px 0", textAlign: "center", color: c.text.muted, fontSize: 13 }}>No closed trades to chart</div>;
  }

  const t0 = Math.min(...series.map((s) => s.points[0].ts));
  const t1 = Math.max(...series.map((s) => s.points[s.points.length - 1].ts));
  const span = Math.max(1, t1 - t0);
  const allVals = series.flatMap((s) => s.points.map((p) => p.value)).concat([0]);
  const minV = Math.min(...allVals), maxV = Math.max(...allVals);
  const range = (maxV - minV) || 1;

  const P = { top: 16, right: 16, bottom: 28, left: 76 };
  const W = width - P.left - P.right;
  const H = height - P.top - P.bottom;
  const px = (ts) => P.left + ((ts - t0) / span) * W;
  const py = (v) => P.top + H - ((v - minV) / range) * H;
  const y0 = py(0);
  const ticks = Array.from({ length: 5 }, (_, i) => minV + (range / 4) * i);
  const xTicks = Array.from({ length: 6 }, (_, i) => t0 + (span / 5) * i);

  const pathOf = (pts) => {
    // render-only downsample: keep first/last, stride the middle
    const MAXP = 1500;
    const step = pts.length > MAXP ? Math.ceil(pts.length / MAXP) : 1;
    const kept = pts.filter((_, i) => i % step === 0 || i === pts.length - 1);
    let d = `M ${px(pts[0].ts).toFixed(1)} ${y0.toFixed(1)}`;   // start at 0
    for (const p of kept) d += ` L ${px(p.ts).toFixed(1)} ${py(p.value).toFixed(1)}`;
    return d;
  };

  return (
    <div>
      <svg width={width} height={height} style={{ display: "block", overflow: "visible" }}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={P.left} y1={py(t)} x2={P.left + W} y2={py(t)} stroke={c.border.dark} strokeWidth={0.5} />
            <text x={P.left - 6} y={py(t) + 4} textAnchor="end" fontSize={9} fill={c.text.muted} fontFamily="monospace">
              {t < 0 ? "-" : ""}{fmtInr(Math.abs(t))}
            </text>
          </g>
        ))}
        {minV < 0 && maxV > 0 && (
          <line x1={P.left} y1={y0} x2={P.left + W} y2={y0} stroke={c.text.muted} strokeWidth={1} strokeDasharray="4 3" opacity={0.5} />
        )}
        {series.map((s) => (
          <path key={s.key} d={pathOf(s.points)} fill="none" stroke={s.color}
            strokeWidth={s.thick ? 2.6 : 1.4} opacity={s.thick ? 1 : 0.75}
            strokeLinecap="round" strokeLinejoin="round" />
        ))}
        {xTicks.map((ts, i) => (
          <text key={i} x={px(ts).toFixed(1)} y={P.top + H + 18} textAnchor="middle"
            fontSize={9} fill={c.text.muted} fontFamily="monospace">
            {new Date(ts * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "2-digit" })}
          </text>
        ))}
      </svg>
      <div style={{ display: "flex", gap: 18, flexWrap: "wrap", marginTop: 10 }}>
        {series.map((s) => (
          <div key={s.key} style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 11 }}>
            <span style={{ width: 16, height: s.thick ? 4 : 3, background: s.color, borderRadius: 2 }} />
            <span style={{ color: c.text.secondary, fontWeight: s.thick ? 800 : 700 }}>{s.label}</span>
            <span style={{ fontFamily: "monospace", fontWeight: 700, color: s.end >= 0 ? c.profit : c.loss }}>
              {s.end >= 0 ? "+" : "-"}{fmtInr(Math.abs(s.end))}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
/* ── PF_EQUITY_CHART END ── */

/* ── small shared bits ── */
function StratChip({ sid, c }) {
  const col = ACCENT[sid] || c.text.secondary;
  return (
    <span style={{
      padding: "2px 8px", borderRadius: 4, fontSize: 11, fontWeight: 800,
      background: `${col}22`, border: `1px solid ${col}55`, color: col, whiteSpace: "nowrap",
    }}>
      {STRAT_LABEL[sid] || sid}
    </span>
  );
}

export default function Portfolio({
  colors, spacing, typography, pnlStyle,
  Card, KpiTile,
  apiCall, fmtInr, fmtTs, describeConfig,
  buildConfig,                 // (strategyId) => config_override (from Backtest.jsx)
  defaultFrom, defaultTo,      // form date range, used as launch defaults
  onOpenRun,
}) {
  const c = colors;

  const [runs, setRuns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [selected, setSelected] = useState(() => new Set());
  const [detail, setDetail] = useState({});          // run_id -> trades[]
  const [detailLoading, setDetailLoading] = useState({});
  // ── PF_SWITCH_FIX ── failed trade fetches are recorded here (never cached
  // as empty trades — composing an empty leg silently produces garbage KPIs
  // and, worse, looks like "the old portfolio"). A run with an error is NOT
  // loaded; a visible banner offers Retry.
  const [detailErr, setDetailErr] = useState({});    // run_id -> error string
  const [activePfName, setActivePfName] = useState(null); // set by chip select
  const [msg, setMsg] = useState(null);
  const [tab, setTab] = useState("overview");
  // ── PF_NET_AFTER_TAX_20260930 ── basis for every portfolio figure (remembered)
  const [taxBasis, setTaxBasis] = useState(() => {
    try { return localStorage.getItem("scalp.portfolio.taxBasis") === "before" ? "before" : "after"; } catch { return "after"; }
  });
  const pickTaxBasis = useCallback((b) => {
    setTaxBasis(b);
    try { localStorage.setItem("scalp.portfolio.taxBasis", b); } catch { /* storage unavailable */ }
  }, []);
  const [pfGroups, setPfGroups] = useState([]);      // from PF: queue labels
  // ── PF_SAVED_PDF_20261008 ── saved portfolios (backtest.db) + PDF
  const [savedPfs, setSavedPfs] = useState([]);
  const [activeSavedId, setActiveSavedId] = useState(null);
  const [extraRuns, setExtraRuns] = useState([]);    // saved legs older than the latest-200 list
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [saveConflict, setSaveConflict] = useState(null);
  const [savedBusy, setSavedBusy] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [pdfNames, setPdfNames] = useState(false);   // ── PF_PDF_REDACT_20261015 ── off = "Strategy A/B/…" (safe to share)
  const [actMsg, setActMsg] = useState(null);        // feedback next to Save / PDF
  const [confirmDel, setConfirmDel] = useState(null); // pf_id awaiting the second click
  // ── PF_RESULTS_FOCUS BEGIN ── the results render BELOW the (long) run
  // picker; without this, composing a portfolio looks like nothing happened.
  // pickerOpen=false collapses the picker to a slim strip (set by the
  // Finished-portfolio chips); the effect scrolls to the results the moment
  // composition completes, whichever path selected the runs.
  const [pickerOpen, setPickerOpen] = useState(true);
  const [favOnly, setFavOnly] = useState(false);   // ── PF_FAVOURITES_20260830 ──
  const resultsRef = useRef(null);
  const hadPf = useRef(false);
  // ── PF_RESULTS_FOCUS END ──

  // launch panel
  const [launchOpen, setLaunchOpen] = useState(false);
  const [pfName, setPfName] = useState("");
  const [pfFrom, setPfFrom] = useState(defaultFrom || "");
  const [pfTo, setPfTo] = useState(defaultTo || "");
  const [pfStrats, setPfStrats] = useState(() => new Set(["SCALP_V3", "SCALP_V5"]));
  const [enqueueing, setEnqueueing] = useState(false);

  const wrapRef = useRef(null);
  const [w, setW] = useState(800);
  useEffect(() => {
    if (!wrapRef.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(320, e.contentRect.width - 32)));
    ro.observe(wrapRef.current);
    setW(Math.max(320, wrapRef.current.offsetWidth - 32));
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (msg && msg.kind === "ok") {
      const t = setTimeout(() => setMsg(null), 5000);
      return () => clearTimeout(t);
    }
  }, [msg]);

  const reload = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const d = await apiCall(`/api/backtest/runs?limit=200`);
      setRuns(d.runs || []);
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setLoading(false);
    }
    // ── PF_GROUPS ── group finished queue jobs whose label starts "PF:" so a
    // staged portfolio is one click to select once its runs land. Best-effort:
    // the queue list is prunable ("Clear finished"), so this is a convenience,
    // never the source of truth.
    try {
      const st = await apiCall(`/api/backtest/queue/status`);
      const groups = new Map();
      for (const j of st.jobs || []) {
        const label = j.label || "";
        if (!label.startsWith(PF_LABEL_PREFIX) || j.status !== "done" || !j.run_id) continue;
        const name = label.slice(PF_LABEL_PREFIX.length).split("·")[0].trim() || "portfolio";
        if (!groups.has(name)) groups.set(name, []);
        groups.get(name).push({ runId: j.run_id, jobId: j.job_id });
      }
      // ── PF_DELETE ── jobIds kept so "delete portfolio" can remove exactly
      // the group's queue rows (the RUNS are never touched from here).
      setPfGroups([...groups.entries()]
        .map(([name, legs]) => ({
          name,
          ids: [...new Set(legs.map((l) => l.runId))],
          jobIds: [...new Set(legs.map((l) => l.jobId))],
        }))
        .filter((g) => g.ids.length >= 2 && g.ids.length <= MAX_PF));
    } catch { setPfGroups([]); }
    // ── PF_SAVED_PDF_20261008 ── saved portfolios (best-effort, like PF groups)
    try {
      const sp = await apiCall(`/api/backtest/portfolios`);
      setSavedPfs(sp.portfolios || []);
    } catch { /* older backend or offline — the row just stays empty */ }
  }, [apiCall]);

  useEffect(() => { reload(); }, [reload]);

  // ── PF_FAVOURITES_20260830 ── favourites float to the top (stable within each group);
  // favOnly narrows the picker to starred runs.
  const favCount = useMemo(() => runs.filter((r) => r.favourite && (r.status || "done") === "done").length, [runs]);
  // ── PF_SAVED_PDF_20261008 ── allRuns = latest-200 list + saved legs fetched by id
  const allRuns = useMemo(() => {
    if (!extraRuns.length) return runs;
    const have = new Set(runs.map((r) => r.run_id));
    return [...runs, ...extraRuns.filter((r) => !have.has(r.run_id))];
  }, [runs, extraRuns]);
  const allDoneSorted = useMemo(() => {
    const done = allRuns.filter((r) => (r.status || "done") === "done");
    return done.map((r, i) => [r, i]).sort((a, b) => ((b[0].favourite ? 1 : 0) - (a[0].favourite ? 1 : 0)) || (a[1] - b[1])).map(([r]) => r);
  }, [allRuns]);
  const doneRuns = useMemo(() => (favOnly ? allDoneSorted.filter((r) => r.favourite) : allDoneSorted), [allDoneSorted, favOnly]);
  // ── PF_FAVOURITES_20260830 ── star toggle: optimistic, same endpoint as Compare Runs
  const toggleFav = useCallback(async (rid, next) => {
    setRuns((rs) => rs.map((r) => (r.run_id === rid ? { ...r, favourite: next } : r)));
    try {
      await apiCall(`/api/backtest/runs/${rid}/meta`, { method: "PATCH", body: JSON.stringify({ favourite: next }) });
    } catch (e) {
      setMsg({ kind: "err", text: `Could not save favourite: ${String(e.message || e)}` });
      setRuns((rs) => rs.map((r) => (r.run_id === rid ? { ...r, favourite: !next } : r)));
    }
  }, [apiCall]);
  // ── PF_SAVED_PDF_20261008 ── from ALL done runs: the Favourites filter narrows the picker, never the
  // composition (a saved or staged portfolio with an unstarred leg used to drop that leg silently)
  const selRuns = useMemo(() => allDoneSorted.filter((r) => selected.has(r.run_id)), [allDoneSorted, selected]);

  /* ── PF_VALIDATE BEGIN ── hard selection rules with exact reasons. */
  const selErrors = useMemo(() => {
    const errs = [];
    if (selRuns.length > MAX_PF) errs.push(`Portfolio supports at most ${MAX_PF} runs — deselect ${selRuns.length - MAX_PF}.`);
    const byStrat = {};
    selRuns.forEach((r) => { (byStrat[r.strategy_id] ||= []).push(r); });
    Object.entries(byStrat).forEach(([sid, rs]) => {
      if (rs.length > 1) errs.push(`One run per strategy — ${sid} is selected ${rs.length} times (two ${STRAT_LABEL[sid] || sid} runs is double sizing, not a portfolio).`);
    });
    if (selRuns.length >= 2) {
      const f = selRuns[0].date_from, t = selRuns[0].date_to;
      const mism = selRuns.filter((r) => r.date_from !== f || r.date_to !== t);
      if (mism.length) {
        errs.push(`Date ranges must match exactly: ${selRuns.map((r) =>
          `${STRAT_LABEL[r.strategy_id] || r.strategy_id} ${r.date_from}→${r.date_to}`).join(" · ")}`);
      }
    }
    return errs;
  }, [selRuns]);
  const composable = selRuns.length >= 2 && selErrors.length === 0;
  /* ── PF_VALIDATE END ── */

  // lazy-load trades for the selected, valid set.
  // ── PF_SWITCH_FIX ── a failed fetch lands in detailErr (NOT in detail as
  // []), so allLoaded stays false, no partial/garbage composition can render,
  // and the error banner below offers Retry.
  useEffect(() => {
    if (!composable) return;
    selRuns.forEach((r) => {
      const rid = r.run_id;
      if (detail[rid] || detailLoading[rid] || detailErr[rid]) return;
      setDetailLoading((s) => ({ ...s, [rid]: true }));
      apiCall(`/api/backtest/runs/${rid}`)
        .then((d) => setDetail((s) => ({ ...s, [rid]: d.trades || [] })))
        .catch((e) => setDetailErr((s) => ({ ...s, [rid]: String(e.message || e) })))
        .finally(() => setDetailLoading((s) => ({ ...s, [rid]: false })));
    });
  }, [composable, selRuns, detail, detailLoading, detailErr, apiCall]);

  const selDetailErrs = useMemo(
    () => selRuns.filter((r) => detailErr[r.run_id])
      .map((r) => ({ run: r, err: detailErr[r.run_id] })),
    [selRuns, detailErr]
  );
  const retryDetails = useCallback(() => {
    // clearing the error entries makes the loader effect refetch them
    setDetailErr((s) => {
      const n = { ...s };
      selRuns.forEach((r) => { delete n[r.run_id]; });
      return n;
    });
  }, [selRuns]);

  // ── PF_SWITCH_FIX ── stable signature of the composed selection; keys the
  // whole results block so SWITCHING portfolios fully remounts it — no state
  // (charts, refs, anything) can leak from the previous composition.
  const selKey = useMemo(
    () => selRuns.map((r) => r.run_id).sort().join("|"),
    [selRuns]
  );

  const allLoaded = composable && selRuns.every((r) => Array.isArray(detail[r.run_id]));
  /* ── PF_SHARED_EQUITY_20261024 BEGIN ── sizing basis: "run" (each run's own lots,
     the page as it always was) or "shared" (one account sizes every strategy —
     portfolio-level compounding, see portfolioSizing.js). Settings are remembered
     per strategy SET, so re-running the same mix keeps them. */
  const stratKey = useMemo(() => selRuns.map((r) => r.strategy_id).sort().join("+"), [selRuns]);
  const [sizing, setSizing] = useState(SHARED_DEFAULTS);
  useEffect(() => {
    try {
      const s = JSON.parse(localStorage.getItem(`scalp.portfolio.sizing.${stratKey}`) || "null");
      setSizing(s && typeof s === "object" ? { ...SHARED_DEFAULTS, ...s } : SHARED_DEFAULTS);
    } catch { setSizing(SHARED_DEFAULTS); }
  }, [stratKey]);
  const patchSizing = useCallback((p) => {
    setSizing((cur) => {
      const n = { ...cur, ...p };
      try { localStorage.setItem(`scalp.portfolio.sizing.${stratKey}`, JSON.stringify(n)); } catch { /* storage unavailable */ }
      return n;
    });
  }, [stratKey]);
  const pf = useMemo(() => {
    if (!allLoaded) return null;
    const entries = selRuns.map((r) => ({ run: r, trades: detail[r.run_id] }));
    const afterTax = taxBasis === "after";
    if (sizing.mode === "shared") {
      const errs = sharedSizingErrors(entries, sizing);
      if (!errs.length) {
        const sh = applySharedEquity(entries, sizing, { from: selRuns[0].date_from, to: selRuns[0].date_to });
        const out = composePortfolio(sh.entries, { afterTax, planOf: (run) => sh.plans.get(run.run_id) || null });
        return { ...out, shared: sh, sharedErrors: [] };
      }
      return { ...composePortfolio(entries, { afterTax }), shared: null, sharedErrors: errs };
    }
    return { ...composePortfolio(entries, { afterTax }), shared: null, sharedErrors: [] };
  }, [allLoaded, selRuns, detail, taxBasis, sizing]);
  /* ── PF_SHARED_EQUITY_20261024 END ── */

  // ── PF_RESULTS_FOCUS ── bring the results into view on (re)composition.
  // scrollIntoView is fine in the Tauri webview (only confirm/alert/open are
  // blocked); the tiny delay lets the results block mount first.
  useEffect(() => {
    const has = !!pf;
    if (has && !hadPf.current) {
      setTimeout(() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
    }
    hadPf.current = has;
  }, [pf]);

  const toggleSelect = useCallback((rid) => {
    setActivePfName(null);   // manual change → no longer "the" named portfolio
    setActiveSavedId(null);  // ── PF_SAVED_PDF_20261008 ──
    setSaveOpen(false); setSaveConflict(null); setActMsg(null);
    setSelected((prev) => {
      const next = new Set(prev);
      next.has(rid) ? next.delete(rid) : next.add(rid);
      return next;
    });
  }, []);

  /* ── PF_SWITCH_FIX BEGIN ── chip selection, done properly. The old handler
     selected against whatever runs list was fetched AT MOUNT — a portfolio
     that finished afterwards (or whose run fell past the fetch limit / was
     deleted in Compare Runs) resolved partially or not at all, and the view
     kept showing the previous composition with no explanation. Now: re-fetch
     the runs list FIRST, resolve every leg against the fresh list, and either
     compose fully or refuse loudly with the exact gap. Never a silent subset. */
  const selectPfGroup = useCallback(async (g) => {
    setMsg({ kind: "info", text: `Loading "${g.name}"…` });
    let fresh = runs;
    try {
      const d = await apiCall(`/api/backtest/runs?limit=200`);
      fresh = d.runs || [];
      setRuns(fresh);
    } catch { /* offline blip — fall back to the in-memory list */ }
    const have = new Set(fresh.filter((r) => (r.status || "done") === "done").map((r) => r.run_id));
    const missing = g.ids.filter((id) => !have.has(id));
    if (missing.length) {
      setMsg({ kind: "err", text: `"${g.name}": ${missing.length} of ${g.ids.length} runs can't be found — deleted in Compare Runs, or older than the latest 200 runs. Composing a partial portfolio would be misleading; re-stage the missing leg.` });
      return;
    }
    setMsg(null);
    setSelected(new Set(g.ids));
    setActivePfName(g.name);
    setActiveSavedId(null); setSaveOpen(false); setSaveConflict(null); setActMsg(null);   // ── PF_SAVED_PDF_20261008 ──
    setPickerOpen(false);
    setTab("overview");
  }, [apiCall, runs]);
  /* ── PF_SWITCH_FIX END ── */

  /* ── PF_DELETE BEGIN ── delete a named portfolio = delete its PF-labeled
     QUEUE ROWS (the grouping source; the chip disappears). Uses the status-
     aware DELETE /queue/{job_id} (QUEUE_ROW_DELETE backend) — done rows are
     hard-deleted. The backtest RUNS are deliberately untouched: they remain
     in Compare Runs / the picker table, and any current composition on screen
     keeps working (it holds the trades already). No window.confirm (blocked
     in the Tauri webview); queue rows are disposable metadata, same direct-
     delete philosophy as run deletion in Compare Runs. */
  const deletePfGroup = useCallback(async (g) => {
    setMsg({ kind: "info", text: `Deleting portfolio "${g.name}"…` });
    let ok = 0, fail = 0;
    for (const jid of g.jobIds) {
      try { await apiCall(`/api/backtest/queue/${jid}`, { method: "DELETE" }); ok++; }
      catch { fail++; }
    }
    if (activePfName === g.name) setActivePfName(null);
    if (fail) setMsg({ kind: "err", text: `"${g.name}": deleted ${ok}, failed ${fail} queue row(s).` });
    else setMsg({ kind: "ok", text: `Portfolio "${g.name}" removed (${ok} queue rows). The backtest runs are kept — delete those in Compare Runs if you want them gone too.` });
    await reload();
  }, [apiCall, reload, activePfName]);
  /* ── PF_DELETE END ── */

  /* ── PF_SAVED_PDF_20261008 BEGIN ── saved portfolios: open / save / delete,
     and the PDF download. Opening resolves every leg BY ID (a leg older than
     the latest-200 list is fetched directly, trades included), and refuses
     loudly if any leg is gone — never a silent partial portfolio (same rule
     as PF_SWITCH_FIX). Deleting a saved portfolio never touches its runs. */
  const refreshSaved = useCallback(async () => {
    try { const sp = await apiCall(`/api/backtest/portfolios`); setSavedPfs(sp.portfolios || []); }
    catch { /* keep the current list */ }
  }, [apiCall]);

  const openSaved = useCallback(async (p) => {
    setMsg({ kind: "info", text: `Opening "${p.name}"…` });
    let fresh = runs;
    try { const d = await apiCall(`/api/backtest/runs?limit=200`); fresh = d.runs || []; setRuns(fresh); }
    catch { /* offline blip — fall back to the in-memory list */ }
    const have = new Map([...fresh, ...extraRuns].map((r) => [r.run_id, r]));
    const extra = [], trades = {}, gone = [];
    for (const id of p.run_ids) {
      if (have.has(id)) continue;
      try {
        const d = await apiCall(`/api/backtest/runs/${id}`);
        const { trades: tr, ...meta } = d;
        extra.push(meta);
        trades[id] = tr || [];
      } catch { gone.push(id); }
    }
    if (gone.length) {
      setMsg({ kind: "err", text: `"${p.name}": ${gone.length} of ${p.run_ids.length} runs can't be loaded (deleted in Compare Runs?). Composing a partial portfolio would be misleading; select replacement runs and save it again under the same name.` });
      refreshSaved();
      return;
    }
    const notDone = p.run_ids.filter((id) => ((have.get(id) || extra.find((r) => r.run_id === id) || {}).status || "done") !== "done");
    if (notDone.length) {
      setMsg({ kind: "err", text: `"${p.name}": ${notDone.length} run(s) are not finished.` });
      return;
    }
    if (extra.length) setExtraRuns((xs) => [...xs.filter((r) => !extra.some((e) => e.run_id === r.run_id)), ...extra]);
    if (Object.keys(trades).length) setDetail((s) => ({ ...s, ...trades }));
    setMsg(null); setActMsg(null); setSaveOpen(false); setSaveConflict(null);
    setSelected(new Set(p.run_ids));
    setActivePfName(p.name);
    setActiveSavedId(p.pf_id);
    setPickerOpen(false);
    setTab("overview");
  }, [apiCall, runs, extraRuns, refreshSaved]);

  const savePortfolio = useCallback(async (replace) => {
    const name = saveName.trim();
    if (!name) { setActMsg({ kind: "err", text: "Give the portfolio a name." }); return; }
    setSavedBusy(true);
    try {
      const r = await apiCall(`/api/backtest/portfolios`, {
        method: "POST",
        body: JSON.stringify({ name, run_ids: selRuns.map((x) => x.run_id), replace: !!replace }),
      });
      setActiveSavedId(r.portfolio.pf_id);
      setActivePfName(r.portfolio.name);
      setSaveOpen(false); setSaveConflict(null);
      setActMsg({ kind: "ok", text: `${r.replaced ? "Updated" : "Saved"} "${r.portfolio.name}". Open it any time from Saved portfolios at the top.` });
      refreshSaved();
    } catch (e) {
      const t = errDetail(e);
      if (/already exists/i.test(t)) setSaveConflict(name);
      else setActMsg({ kind: "err", text: `Couldn't save: ${t}` });
    } finally {
      setSavedBusy(false);
    }
  }, [apiCall, saveName, selRuns, refreshSaved]);

  const deleteSaved = useCallback(async (p) => {
    if (confirmDel !== p.pf_id) {
      setConfirmDel(p.pf_id);
      setTimeout(() => setConfirmDel((cur) => (cur === p.pf_id ? null : cur)), 4000);
      return;
    }
    setConfirmDel(null);
    try {
      await apiCall(`/api/backtest/portfolios/${p.pf_id}`, { method: "DELETE" });
      if (activeSavedId === p.pf_id) setActiveSavedId(null);
      setMsg({ kind: "ok", text: `Deleted saved portfolio "${p.name}". Its backtest runs are kept.` });
    } catch (e) {
      setMsg({ kind: "err", text: `Couldn't delete "${p.name}": ${errDetail(e)}` });
    }
    refreshSaved();
  }, [apiCall, confirmDel, activeSavedId, refreshSaved]);
  /* ── PF_SAVED_PDF_20261008 END ── */

  /* ── PF_LAUNCH BEGIN ── stage a portfolio through the EXISTING queue: one
     job per strategy, shared dates, per-strategy config from buildConfig(sid)
     (the same builder the Run/Queue paths use, so a staged portfolio run is
     byte-identical to a manual run of that strategy). Label convention
     "PF:<name> · <strategy>" — the queue repo's label field, no schema change. */
  const toggleLaunchStrat = useCallback((sid) => {
    setPfStrats((prev) => {
      const next = new Set(prev);
      if (next.has(sid)) next.delete(sid);
      else if (next.size < MAX_PF) next.add(sid);
      return next;
    });
  }, []);

  const enqueuePortfolio = useCallback(async (alsoStart) => {
    if (pfStrats.size < 2) { setMsg({ kind: "err", text: "Pick at least 2 strategies for the portfolio." }); return; }
    if (!pfFrom || !pfTo) { setMsg({ kind: "err", text: "Pick the shared date range first." }); return; }
    setEnqueueing(true);
    setMsg({ kind: "info", text: "Staging portfolio runs…" });
    const name = (pfName || "portfolio").trim();
    const staged = [], failed = [];
    for (const sid of LAUNCHABLE.filter((s) => pfStrats.has(s))) {
      try {
        await apiCall("/api/backtest/queue/enqueue", {
          method: "POST",
          body: JSON.stringify({
            strategy_id: sid, underlying: "NIFTY",
            date_from: pfFrom, date_to: pfTo,
            config_override: buildConfig(sid),
            label: `${PF_LABEL_PREFIX}${name} · ${sid}`,
          }),
        });
        staged.push(sid);
      } catch (e) {
        failed.push(`${sid}: ${String(e.message || e)}`);
      }
    }
    let started = false;
    if (alsoStart && staged.length && !failed.length) {
      try { await apiCall("/api/backtest/queue/start", { method: "POST" }); started = true; }
      catch { /* queue may already be running — the Queue tab shows state */ }
    }
    setEnqueueing(false);
    if (failed.length) setMsg({ kind: "err", text: `Staged ${staged.length}, failed ${failed.length}. First error: ${failed[0]}` });
    else setMsg({ kind: "ok", text: `Staged ${staged.length} run(s) as "${name}"${started ? " and started the queue" : " — start them from the Queue tab"}. They'll appear here when done.` });
  }, [apiCall, buildConfig, pfStrats, pfFrom, pfTo, pfName]);
  /* ── PF_LAUNCH END ── */

  const money = (v) => (v == null ? "—" : `${v >= 0 ? "+" : "-"}${fmtInr(Math.abs(v))}`);
  const chipBtn = (active, disabled) => ({
    padding: "6px 12px", borderRadius: 6, cursor: disabled ? "not-allowed" : "pointer",
    fontSize: 12, fontWeight: 700, opacity: disabled ? 0.5 : 1,
    border: `1px solid ${active ? c.primary : c.border.light}`,
    background: active ? c.primaryBg : c.bg.secondary,
    color: active ? c.primary : c.text.secondary,
  });
  const smallBtn = (variant) => ({
    padding: "7px 14px", borderRadius: 6, border: "none", cursor: "pointer", fontSize: 12, fontWeight: 600,
    background: variant === "primary" ? c.primary : c.bg.tertiary,
    color: variant === "primary" ? "#fff" : c.text.primary,
  });
  const inputStyle = {
    padding: "7px 10px", borderRadius: 6, border: `1px solid ${c.border.light}`,
    background: c.bg.secondary, color: c.text.primary, fontSize: 13, outline: "none",
    fontFamily: "var(--c-font-ui)",   // ── THEME_KOLAM_P2_20260906 ──
  };
  const tabBtn = (k) => ({
    padding: "7px 16px", borderRadius: 6, border: "none", cursor: "pointer", fontSize: 13, fontWeight: 600,
    background: tab === k ? c.primary : "transparent",
    color: tab === k ? "#fff" : c.text.muted,
  });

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

  return (
    <div ref={wrapRef}>
      {/* ── LAUNCH PANEL ── */}
      <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg }}>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap" }}>
          <button style={smallBtn("default")} onClick={() => setLaunchOpen((v) => !v)}>
            {launchOpen ? "▾" : "▸"} Stage a portfolio
          </button>
          <span style={{ fontSize: 12, color: c.text.muted }}>
            Enqueue 2–3 strategies over one shared date range (each with its own current form params), then compose the finished runs below.
          </span>
          <div style={{ marginLeft: "auto", display: "flex", gap: spacing.sm, alignItems: "center" }}>
            {msg && (
              <span style={{ fontSize: 12, fontWeight: 600,
                color: msg.kind === "ok" ? c.profit : msg.kind === "err" ? c.loss : c.text.muted }}>
                {msg.text}
              </span>
            )}
            <button style={smallBtn("default")} onClick={reload}>↻ Refresh</button>
          </div>
        </div>
        {launchOpen && (
          <div style={{ marginTop: spacing.md, display: "flex", gap: spacing.md, alignItems: "flex-end", flexWrap: "wrap" }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span style={{ ...typography.label, color: c.text.muted, fontSize: 11 }}>Portfolio name</span>
              <input style={{ ...inputStyle, minWidth: 160 }} placeholder="e.g. v3v5-blend"
                value={pfName} onChange={(e) => setPfName(e.target.value)} />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span style={{ ...typography.label, color: c.text.muted, fontSize: 11 }}>Date from</span>
              <input type="date" style={inputStyle} value={pfFrom} onChange={(e) => setPfFrom(e.target.value)} />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span style={{ ...typography.label, color: c.text.muted, fontSize: 11 }}>Date to</span>
              <input type="date" style={inputStyle} value={pfTo} onChange={(e) => setPfTo(e.target.value)} />
            </label>
            <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span style={{ ...typography.label, color: c.text.muted, fontSize: 11 }}>Strategies (2–{MAX_PF})</span>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {LAUNCHABLE.map((sid) => {
                  const on = pfStrats.has(sid);
                  const full = !on && pfStrats.size >= MAX_PF;
                  return (
                    <button key={sid} style={chipBtn(on, full)} disabled={full}
                      onClick={() => toggleLaunchStrat(sid)}
                      title={full ? `Max ${MAX_PF} strategies` : sid}>
                      {STRAT_LABEL[sid]}
                    </button>
                  );
                })}
              </div>
            </div>
            <button style={smallBtn("default")} disabled={enqueueing} onClick={() => enqueuePortfolio(false)}>
              Enqueue
            </button>
            <button style={smallBtn("primary")} disabled={enqueueing} onClick={() => enqueuePortfolio(true)}>
              {enqueueing ? "Staging…" : "Enqueue & start"}
            </button>
          </div>
        )}
        {/* ── PF_SAVED_PDF_20261008 ── saved portfolios: one click to open */}
        <div data-testid="pf-saved-row" style={{ marginTop: spacing.md, display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span style={{ fontSize: 11, color: c.text.muted }}>Saved portfolios:</span>
          {savedPfs.length === 0 && (
            <span style={{ fontSize: 11, color: c.text.tertiary }}>
              none yet. Select runs below, then use Save portfolio above the results.
            </span>
          )}
          {savedPfs.map((p) => {
            const legs = (p.legs || []).map((l) => STRAT_LABEL[l.strategy_id] || l.strategy_id).join(" · ");
            const broken = (p.missing || 0) > 0;
            const arming = confirmDel === p.pf_id;
            return (
              <span key={p.pf_id} style={{ display: "inline-flex", alignItems: "stretch" }}>
                <button
                  style={{ ...chipBtn(activeSavedId === p.pf_id, false),
                    borderTopRightRadius: 0, borderBottomRightRadius: 0,
                    ...(broken ? { borderColor: c.loss } : {}) }}
                  onClick={() => openSaved(p)}
                  title={`${p.name}: ${legs} · ${p.date_from} → ${p.date_to}` +
                    (broken ? `\n${p.missing} run(s) no longer exist — re-save with replacements` : "")}>
                  {p.name}
                  <span style={{ marginLeft: 6, fontSize: 10, fontWeight: 600, color: broken ? c.loss : c.text.muted }}>
                    {broken ? `${p.missing} missing` : legs}
                  </span>
                </button>
                <button
                  style={{ ...chipBtn(false, false), borderTopLeftRadius: 0, borderBottomLeftRadius: 0, borderLeft: "none",
                    color: arming ? "#fff" : c.loss, background: arming ? c.loss : c.bg.secondary, padding: "6px 9px" }}
                  onClick={() => deleteSaved(p)}
                  title={arming ? "Click again to delete" : `Delete saved portfolio "${p.name}" (its runs are kept)`}>
                  {arming ? "Delete?" : "✕"}
                </button>
              </span>
            );
          })}
        </div>
        {pfGroups.length > 0 && (
          <div style={{ marginTop: spacing.md, display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span style={{ fontSize: 11, color: c.text.muted }}>Finished portfolios:</span>
            {pfGroups.map((g) => (
              <span key={g.name} style={{ display: "inline-flex", alignItems: "stretch" }}>
                <button
                  style={{ ...chipBtn(activePfName === g.name, false),
                    borderTopRightRadius: 0, borderBottomRightRadius: 0 }}
                  onClick={() => selectPfGroup(g)}
                  title={`Compose the ${g.ids.length} runs staged as "${g.name}"`}>
                  {g.name} ({g.ids.length})
                </button>
                {/* ── PF_DELETE ── removes the queue rows only; runs are kept */}
                <button
                  style={{ ...chipBtn(false, false), borderTopLeftRadius: 0,
                    borderBottomLeftRadius: 0, borderLeft: "none", color: c.loss, padding: "6px 9px" }}
                  onClick={() => deletePfGroup(g)}
                  title={`Delete portfolio "${g.name}" — removes its queue rows; the backtest runs are NOT deleted`}>
                  ✕
                </button>
              </span>
            ))}
          </div>
        )}
      </Card>

      {/* ── PF_RESULTS_FOCUS ── collapsed picker strip (results-first mode) */}
      {!pickerOpen && (
        <Card elevated style={{ padding: spacing.md, marginBottom: spacing.lg }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <span style={{ ...typography.label, color: c.text.muted }}>
              Composing{activePfName ? <> "<b style={{ color: c.text.secondary }}>{activePfName}</b>"</> : ""}:
            </span>
            {selRuns.map((r) => (
              <span key={r.run_id} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <StratChip sid={r.strategy_id} c={c} />
                <span style={{ fontSize: 10, ...typography.mono, color: c.text.muted }}>
                  {r.date_from} → {r.date_to}
                </span>
              </span>
            ))}
            <button style={{ ...smallBtn("default"), marginLeft: "auto" }} onClick={() => setPickerOpen(true)}>
              Change runs
            </button>
          </div>
        </Card>
      )}

      {/* ── RUN PICKER ── */}
      {pickerOpen && (
      <Card style={{ overflowX: "auto", marginBottom: spacing.lg }}>
        {/* ── PF_FAVOURITES_20260830 ── favourites toggle */}
        <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 10px", borderBottom: `1px solid ${c.border.dark}` }}>
          <button style={chipBtn(favOnly, false)} onClick={() => setFavOnly((v) => !v)}
            title="Only runs starred in Compare Runs (or here)">
            ★ Favourites only{favCount ? ` (${favCount})` : ""}
          </button>
          <span style={{ fontSize: 11, color: c.text.muted }}>Starred runs are listed first. Notes are edited in Compare Runs.</span>
        </div>
        <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
          <thead style={{ background: c.bg.tertiary }}>
            <tr>
              {["", "★", "Strat", "Period", "Params", "Net", "Net after tax", "Max DD", "Trades", ""].map((h, i) => (   /* ── PF_FAVOURITES_20260830 ── / PF_NET_AFTER_TAX_20260930 */
                <th key={i} style={{ padding: "9px 10px", textAlign: i >= 5 && i <= 8 ? "right" : i === 1 ? "center" : "left",
                  ...typography.label, color: c.text.muted, borderBottom: `2px solid ${c.border.light}`, whiteSpace: "nowrap" }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {doneRuns.map((r, i) => {
              const s = r.summary || {};
              const isSel = selected.has(r.run_id);
              const params = describeConfig(r.config).map(([k, v]) => `${k} ${v}`).join(" · ");
              return (
                <tr key={r.run_id}
                  style={{ background: isSel ? c.primaryBg : i % 2 ? c.bg.secondary : c.bg.primary,
                    borderTop: `1px solid ${c.border.dark}`, cursor: "pointer" }}
                  onClick={() => toggleSelect(r.run_id)}>
                  <td style={{ padding: "8px 10px", textAlign: "center", width: 32 }}>
                    <input type="checkbox" checked={isSel} readOnly />
                  </td>
                  {/* ── PF_FAVOURITES_20260830 ── */}
                  <td style={{ padding: "8px 4px", textAlign: "center", width: 28 }}>
                    <button title={r.favourite ? "Unmark favourite" : "Mark favourite"}
                      onClick={(e) => { e.stopPropagation(); toggleFav(r.run_id, !r.favourite); }}
                      style={{ border: "none", background: "transparent", cursor: "pointer", fontSize: 15, lineHeight: 1,
                        color: r.favourite ? "#f59e0b" : c.text.muted }}>
                      {r.favourite ? "★" : "☆"}
                    </button>
                  </td>
                  <td style={{ padding: "8px 10px" }}><StratChip sid={r.strategy_id} c={c} /></td>
                  <td style={{ padding: "8px 10px", ...typography.mono, fontSize: 11, color: c.text.tertiary, whiteSpace: "nowrap" }}>
                    {r.date_from} → {r.date_to}
                  </td>
                  <td style={{ padding: "8px 10px", fontSize: 11, color: c.text.secondary, maxWidth: 380,
                    overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={r.note ? `${params}\n\nNote: ${r.note}` : params}>
                    {params || "—"}
                    {/* ── PF_FAVOURITES_20260830 ── note from Compare Runs */}
                    {r.note && <div style={{ fontSize: 11, fontStyle: "italic", color: "#f59e0b", marginTop: 2 }}>✎ {r.note}</div>}
                  </td>
                  <td style={{ padding: "8px 10px", textAlign: "right", ...typography.mono, fontWeight: 700, ...pnlStyle(s.net_pnl) }}>
                    {money(s.net_pnl)}
                  </td>
                  {/* ── PF_NET_AFTER_TAX_20260930 ── same figure as Compare Runs */}
                  <td style={{ padding: "8px 10px", textAlign: "right", ...typography.mono, fontWeight: 700,
                    ...(netAfterTaxOfSummary(s) == null ? { color: c.text.muted } : pnlStyle(netAfterTaxOfSummary(s))) }}
                    title={netAfterTaxOfSummary(s) == null ? "no tax option on this run" : `tax withdrawn + due: ${money(Number(s.lot_comp_tax_paid || 0) + Number(s.lot_comp_tax_accrued || 0))}`}>
                    {netAfterTaxOfSummary(s) == null ? "—" : money(netAfterTaxOfSummary(s))}
                  </td>
                  <td style={{ padding: "8px 10px", textAlign: "right", ...typography.mono, color: c.loss }}>
                    {s.max_drawdown != null ? fmtInr(s.max_drawdown) : "—"}
                  </td>
                  <td style={{ padding: "8px 10px", textAlign: "right", ...typography.mono }}>{s.total_trades ?? "—"}</td>
                  <td style={{ padding: "8px 10px", textAlign: "right" }}>
                    <button onClick={(e) => { e.stopPropagation(); onOpenRun?.(r.run_id); }}
                      style={{ border: "none", background: "transparent", cursor: "pointer", color: c.primary, fontSize: 12, fontWeight: 600 }}>
                      Open
                    </button>
                  </td>
                </tr>
              );
            })}
            {!doneRuns.length && (
              <tr><td colSpan={10} style={{ padding: "32px 0", textAlign: "center", color: c.text.muted, fontSize: 13 }}>   {/* ── PF_FAVOURITES_20260830 ── */}
                {favOnly ? "No starred runs — star runs in Compare Runs, or turn off the Favourites filter." : "No finished runs yet — stage a portfolio above or run backtests from the Run tab."}
              </td></tr>
            )}
          </tbody>
        </table>
      </Card>
      )}

      {/* ── VALIDATION / STATE BANNERS ── */}
      {selErrors.length > 0 && (
        <Card elevated style={{ padding: spacing.md, marginBottom: spacing.lg, borderColor: c.loss }}>
          {selErrors.map((e, i) => (
            <div key={i} style={{ fontSize: 12, color: c.loss, fontWeight: 600, marginBottom: i < selErrors.length - 1 ? 6 : 0 }}>{e}</div>
          ))}
        </Card>
      )}
      {selRuns.length === 1 && (
        <Card elevated style={{ padding: spacing.md, marginBottom: spacing.lg }}>
          <div style={{ fontSize: 12, color: c.text.muted }}>Select one or two more runs (different strategies, same date range) to compose a portfolio.</div>
        </Card>
      )}
      {composable && !allLoaded && selDetailErrs.length === 0 && (
        <Card elevated style={{ padding: "32px 0", marginBottom: spacing.lg, textAlign: "center", color: c.text.muted, fontSize: 13 }}>
          Loading trades for {selRuns.length} runs…
        </Card>
      )}
      {/* ── PF_SWITCH_FIX ── failed trade fetches surface here instead of
          silently composing an empty leg or leaving the previous portfolio
          on screen with no explanation. */}
      {composable && selDetailErrs.length > 0 && (
        <Card elevated style={{ padding: spacing.md, marginBottom: spacing.lg, borderColor: c.loss }}>
          {selDetailErrs.map(({ run, err: e2 }) => (
            <div key={run.run_id} style={{ fontSize: 12, color: c.loss, fontWeight: 600, marginBottom: 6 }}>
              Couldn't load trades for {STRAT_LABEL[run.strategy_id] || run.strategy_id} {run.run_id.slice(0, 8)}: {e2}
            </div>
          ))}
          <button style={smallBtn("default")} onClick={retryDetails}>Retry</button>
        </Card>
      )}

      {/* ── PORTFOLIO RESULTS ── keyed by the selection signature so switching
          portfolios REMOUNTS everything (PF_SWITCH_FIX) */}
      {pf && (
        <div key={selKey} ref={resultsRef} style={{ scrollMarginTop: 12 }}>
          {/* header: what's composed */}
          <Card elevated style={{ padding: spacing.md, marginBottom: spacing.lg }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <span style={{ ...typography.label, color: c.text.muted }}>
                Portfolio{activePfName ? <> · <b style={{ color: c.text.secondary }}>{activePfName}</b></> : null} · {selRuns[0].date_from} → {selRuns[0].date_to}
              </span>
              {pf.perStrat.map((s) => (
                <span key={s.run.run_id} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <StratChip sid={s.run.strategy_id} c={c} />
                  <span style={{ fontSize: 10, ...typography.mono, color: c.text.muted }}>{s.run.run_id.slice(0, 8)}</span>
                  {s.taxed && <span title={`${s.taxRate != null ? `${+s.taxRate.toFixed(2)}% ` : ""}FY tax spread over each FY's trades (${s.taxSource})`}
                    style={{ fontSize: 10, padding: "1px 6px", borderRadius: 999, border: `1px solid ${c.border.light}`, color: c.text.secondary }}>after tax</span>}
                </span>
              ))}
              {/* ── PF_NET_AFTER_TAX_20260930 ── basis switch, only when some run has a tax schedule */}
              {pf.anyTaxAvailable && (
                <span style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 6 }} data-testid="pf-tax-basis">
                  <span style={{ ...typography.label, color: c.text.muted }}>Basis</span>
                  {[["after", "Net after tax"], ["before", "Net (pre-tax)"]].map(([k, label]) => (
                    <button key={k} onClick={() => pickTaxBasis(k)}
                      style={{ padding: "4px 10px", borderRadius: 6, fontSize: 11.5, cursor: "pointer", fontWeight: taxBasis === k ? 700 : 500,
                               border: `1px solid ${taxBasis === k ? c.primary : c.border.light}`,
                               background: taxBasis === k ? c.primaryBg : "transparent",
                               color: taxBasis === k ? c.text.primary : c.text.secondary }}>{label}</button>
                  ))}
                </span>
              )}
            </div>
            {/* ── PF_SAVED_PDF_20261008 ── save this composition / download it as a PDF */}
            <div data-testid="pf-actions" style={{ marginTop: 10, paddingTop: 10, borderTop: `1px solid ${c.border.dark}`,
              display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {!saveOpen && (
                <button style={smallBtn(activeSavedId ? "default" : "primary")} disabled={savedBusy}
                  onClick={() => {
                    setSaveName(activePfName || selRuns.map((r) => STRAT_LABEL[r.strategy_id] || r.strategy_id).join(" + "));
                    setSaveConflict(null); setActMsg(null); setSaveOpen(true);
                  }}
                  title="Keep this set of runs under a name, and reopen it from Saved portfolios">
                  {activeSavedId ? "Save as…" : "Save portfolio"}
                </button>
              )}
              {saveOpen && (
                <>
                  <input autoFocus style={{ ...inputStyle, minWidth: 220 }} placeholder="Portfolio name" maxLength={80}
                    value={saveName}
                    onChange={(e) => { setSaveName(e.target.value); setSaveConflict(null); }}
                    onKeyDown={(e) => { if (e.key === "Enter") savePortfolio(false); if (e.key === "Escape") setSaveOpen(false); }} />
                  {!saveConflict && (
                    <button style={smallBtn("primary")} disabled={savedBusy} onClick={() => savePortfolio(false)}>
                      {savedBusy ? "Saving…" : "Save"}
                    </button>
                  )}
                  {saveConflict && (
                    <>
                      <span style={{ fontSize: 12, color: c.warning || c.loss, fontWeight: 600 }}>
                        "{saveConflict}" already exists.
                      </span>
                      <button style={{ ...smallBtn("primary"), background: c.loss }} disabled={savedBusy} onClick={() => savePortfolio(true)}>
                        Replace it
                      </button>
                    </>
                  )}
                  <button style={smallBtn("default")} onClick={() => { setSaveOpen(false); setSaveConflict(null); }}>Cancel</button>
                </>
              )}
              {activeSavedId && !saveOpen && (
                <span style={{ fontSize: 12, color: c.text.muted }}>
                  Saved as <b style={{ color: c.text.secondary }}>{activePfName}</b>
                </span>
              )}
              {/* ── PF_PDF_REDACT_20261015 ── names are opt-in; params/notes/ids/times are never in the PDF */}
              <label data-testid="pf-pdf-names" style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 6,
                fontSize: 12, color: c.text.muted, cursor: "pointer" }}
                title="Off: strategies print under their codenames (Velvet, Tigris…), as non-admin users see them, and the portfolio name is left out. Parameters, notes, run ids and trade times are never included.">
                <input type="checkbox" checked={pdfNames} onChange={(e) => setPdfNames(e.target.checked)} />
                Real strategy names in PDF
              </label>
              <button style={smallBtn("default")} disabled={pdfBusy} data-testid="pf-pdf"
                title="Download this analysis as a PDF to share. Results, sizing and tax only. Uses the basis shown above."
                onClick={async () => {
                  setPdfBusy(true);
                  setActMsg({ kind: "info", text: "Building PDF…" });
                  try {
                    const body = buildPortfolioReportPayload(pf, {
                      name: activePfName, anonymous: !pdfNames,
                      period: { from: selRuns[0].date_from, to: selRuns[0].date_to },
                    });
                    const res = await fetch(`${getApiBase()}/api/backtest/portfolios/report.pdf`, {
                      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
                    });
                    if (!res.ok) throw new Error((await res.text()) || `API ${res.status}`);
                    const blob = await res.blob();
                    const safe = (x) => String(x || "").replace(/[^0-9A-Za-z_-]+/g, "_");
                    const fname = res.headers.get("X-Report-File") ||
                      `portfolio_${safe(body.name)}_${safe(selRuns[0].date_from)}_to_${safe(selRuns[0].date_to)}.pdf`;
                    const kept = res.headers.get("X-Report-Path");
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url; a.download = fname;
                    document.body.appendChild(a); a.click(); document.body.removeChild(a);
                    setTimeout(() => URL.revokeObjectURL(url), 1500);
                    setActMsg({ kind: "ok", text: `Downloaded ${fname}${kept ? ` · a copy is in ${kept}` : ""}` });
                  } catch (e) {
                    setActMsg({ kind: "err", text: `PDF failed: ${errDetail(e)}` });
                  } finally {
                    setPdfBusy(false);
                  }
                }}>
                {pdfBusy ? "Building PDF…" : "↓ Download PDF"}
              </button>
            </div>
            {actMsg && (
              <div style={{ marginTop: 8, fontSize: 12, fontWeight: 600, wordBreak: "break-all",
                color: actMsg.kind === "ok" ? c.profit : actMsg.kind === "err" ? c.loss : c.text.muted }}>
                {actMsg.text}
              </div>
            )}
            {pf.anyTaxAvailable && (
              <div style={{ marginTop: 8, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
                {pf.afterTax
                  ? <>All figures below are <b style={{ color: c.text.secondary }}>net after tax</b> for {pf.perStrat.filter((x) => x.taxed).map((x) => STRAT_LABEL[x.run.strategy_id] || x.run.strategy_id).join(", ")}
                      {pf.perStrat.some((x) => !x.taxAvailable) ? <> and pre-tax net for {pf.perStrat.filter((x) => !x.taxAvailable).map((x) => STRAT_LABEL[x.run.strategy_id] || x.run.strategy_id).join(", ")} (no tax option on those runs)</> : null}
                      {" "}— each FY's tax ({money(-pf.combinedTax)} in all) is spread over that FY's trades pro rata, so totals match Compare's "Net after tax" and no month flips sign.</>
                  : <>All figures below are <b style={{ color: c.text.secondary }}>pre-tax net</b> — switch the basis to see them after tax.</>}
                {pf.perStrat.some((x) => x.taxUnplaced > 0) && <> ⚠ {money(pf.perStrat.reduce((a, x) => a + x.taxUnplaced, 0))} of stamped tax had no matching FY profit in the loaded trades and was not deducted.</>}
              </div>
            )}
          </Card>

          {/* ── PF_SHARED_EQUITY_20261024 BEGIN ── sizing: each run's own lots, or one shared account (portfolio compounding) */}
          <div data-testid="pf-sizing">
          <Card elevated style={{ padding: spacing.md, marginBottom: spacing.lg }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span style={{ ...typography.label, color: c.text.muted, marginRight: 4 }}>Sizing</span>
              {[["run", "As run"], ["shared", "Shared equity · portfolio compounding"]].map(([k, label]) => (
                <button key={k} data-testid={`pf-sizing-${k}`} onClick={() => patchSizing({ mode: k })}
                  style={{ padding: "4px 10px", borderRadius: 6, fontSize: 11.5, cursor: "pointer", fontWeight: sizing.mode === k ? 700 : 500,
                           border: `1px solid ${sizing.mode === k ? c.primary : c.border.light}`,
                           background: sizing.mode === k ? c.primaryBg : "transparent",
                           color: sizing.mode === k ? c.text.primary : c.text.secondary }}>{label}</button>
              ))}
              <span style={{ fontSize: 11, color: c.text.tertiary, marginLeft: 4 }}>
                {sizing.mode === "shared"
                  ? "One account sizes every strategy; the start-lot ratio is kept as the account grows or shrinks."
                  : "Each run at the lots it was backtested with."}
              </span>
            </div>
            {sizing.mode === "shared" && (() => {
              const st = sharedSettingsOf(selRuns.map((r) => ({ run: r })), sizing);
              const W = selRuns.reduce((a, r) => a + (st.lots[r.strategy_id] || 0), 0);
              const sh = pf.shared;
              const fld = (label, key, ph, w, hint) => (
                <label title={hint} style={{ display: "flex", flexDirection: "column", gap: 3, fontSize: 11, color: c.text.muted }}>
                  {label}
                  <input type="number" min="0" data-testid={`pf-sz-${key}`} placeholder={ph}
                    style={{ ...inputStyle, width: w, padding: "5px 8px", fontSize: 12.5 }}
                    value={sizing[key] ?? ""} onChange={(e) => patchSizing({ [key]: e.target.value })} />
                </label>
              );
              const per = (key, sid, ph) => (
                <input type="number" min="0" data-testid={`pf-sz-${key}-${sid}`} placeholder={ph}
                  style={{ ...inputStyle, width: 68, padding: "4px 6px", fontSize: 12.5 }}
                  value={sizing[key]?.[sid] ?? ""}
                  onChange={(e) => patchSizing({ [key]: { ...(sizing[key] || {}), [sid]: e.target.value } })} />
              );
              const th = { padding: "6px 10px", textAlign: "left", fontSize: 11, color: c.text.muted, fontWeight: 600 };
              const td = { padding: "5px 10px", fontSize: 12.5, borderTop: `1px solid ${c.border.dark}` };
              const s = sh ? sh.summary : null;
              return (
                <div style={{ marginTop: 10, paddingTop: 10, borderTop: `1px solid ${c.border.dark}` }}>
                  <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "flex-end" }}>
                    {fld("Starting capital ₹", "capital", "1000000", 130, "The account the portfolio starts with")}
                    {fld("Max total lots", "maxTotal", "no cap", 100, "Caps the whole account's lots; the start-lot ratio is kept")}
                    {fld("DD guard % (proportional)", "ddPct", "off", 150, "While the account is this far below its peak, growth is trimmed in proportion (never below start lots)")}
                    {fld("Tax % per FY", "taxPct", "off", 100, "Each FY's realised net (all strategies, losses carried forward) is taxed and withdrawn from the account")}
                    {/* ── PF_SHARED_EQUITY_FIX1_20261024 ── optional floor: a small dip never cuts below the start lots */}
                    <label data-testid="pf-sz-floorStart" title="Off: a dip below the starting capital shrinks every strategy (rounded down, min 1). On: never below the start lots — the size you would run on the starting capital anyway."
                      style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 11.5, color: c.text.secondary, paddingBottom: 7, cursor: "pointer" }}>
                      <input type="checkbox" checked={!!sizing.floorStart} onChange={(e) => patchSizing({ floorStart: e.target.checked })} />
                      Never below start lots
                    </label>
                    <span style={{ fontSize: 11.5, color: c.text.secondary, paddingBottom: 6 }}>
                      Capital per lot <b>{st.capital > 0 && W > 0 ? fmtInr(st.capital / W) : "—"}</b>
                      <span style={{ color: c.text.tertiary }}> = capital ÷ {W} start lots</span>
                    </span>
                  </div>
                  <div style={{ overflowX: "auto", marginTop: 10 }}>
                    <table style={{ borderCollapse: "collapse", minWidth: 520 }}>
                      <thead><tr>
                        {["Strategy", "Run lots", "Start lots", "Max lots", "Lots used"].map((h) => <th key={h} style={th}>{h}</th>)}
                      </tr></thead>
                      <tbody>
                        {selRuns.map((r, i) => {
                          const sid = r.strategy_id;
                          const ps = sh ? sh.perStrat[i] : null;
                          return (
                            <tr key={r.run_id}>
                              <td style={td}><StratChip sid={sid} c={c} /></td>
                              <td style={{ ...td, ...typography.mono }}>{st.runLots[sid] || "—"}</td>
                              <td style={td}>{per("lots", sid, String(st.runLots[sid] || ""))}</td>
                              <td style={td}>{per("maxLots", sid, "no cap")}</td>
                              <td style={{ ...td, ...typography.mono }}>
                                {ps && ps.lotsMax != null ? (ps.lotsMin === ps.lotsMax ? ps.lotsMax : `${ps.lotsMin}–${ps.lotsMax}`) : "—"}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  {pf.sharedErrors.length > 0 && (
                    <div data-testid="pf-sz-errors" style={{ marginTop: 10, fontSize: 12, color: c.loss, lineHeight: 1.5 }}>
                      {pf.sharedErrors.map((e) => <div key={e}>⚠ {e}</div>)}
                      <div style={{ color: c.text.tertiary }}>Figures below are shown as run until this is fixed.</div>
                    </div>
                  )}
                  {s && (
                    <>
                      <div data-testid="pf-sz-account" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: spacing.md, marginTop: spacing.md }}>
                        <KpiTile label="Ending equity" value={fmtInr(s.endEquity)} good={s.endEquity > s.capital} bad={s.endEquity < s.capital}
                          sub={`from ${fmtInr(s.capital)}${s.taxPct ? " · after all tax" : ""}`} />
                        <KpiTile label="CAGR" value={s.cagrPct == null ? "—" : `${s.cagrPct.toFixed(1)}%`} good={s.cagrPct > 0} bad={s.cagrPct != null && s.cagrPct < 0}
                          sub={s.cagrFrom ? `account growth since the first trade (${s.cagrFrom})` : "compound growth of the account"} />   {/* ── PF_SHARED_EQUITY_FIX1_20261024 ── */}
                        <KpiTile label="Max DD of account" value={`${s.maxDDPct.toFixed(1)}%`} bad
                          sub={`${fmtInr(s.maxDDAbs)} · tax withdrawals excluded`} />
                        {s.taxPct ? <KpiTile label="Tax" value={money(-(s.taxPaid + s.taxAccrued))} bad
                          sub={`${s.taxPct}% · ${money(-s.taxPaid)} withdrawn, ${money(-s.taxAccrued)} due`} /> : null}
                        {s.ddPct ? <KpiTile label="DD guard" value={`${s.guardDays} days`}
                          sub={`days below full size · limit ${s.ddPct}% of peak`} /> : null}
                      </div>
                      <div style={{ marginTop: 8, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
                        Each day every strategy trades ⌊start lots × equity ÷ starting capital⌋ (min {s.floorStart ? "its start lots" : 1}{s.maxTotal ? `, account ≤ ${s.maxTotal} lots` : ""}), where equity = capital + realised net of all strategies closed before that day − tax withdrawn. A trade keeps its entry-day lots; charges scale with lots (conservative).
                        All figures on the tabs below are these sized trades.
                        {s.taxPct && taxBasis === "before" ? <> Basis is pre-tax: tax is still withdrawn from the account for sizing, but not deducted from the figures.</> : null}
                      </div>
                      {s.fys.length > 0 && (
                        <details style={{ marginTop: 8 }}>
                          <summary style={{ cursor: "pointer", fontSize: 11.5, color: c.text.secondary }}>Tax by financial year</summary>
                          <table style={{ borderCollapse: "collapse", marginTop: 6 }}>
                            <thead><tr>{["FY", "Net", "Taxable", "Tax", ""].map((h) => <th key={h} style={th}>{h}</th>)}</tr></thead>
                            <tbody>
                              {s.fys.map((f) => (
                                <tr key={f.fy}>
                                  <td style={td}>{f.fy}</td>
                                  <td style={{ ...td, ...typography.mono }}>{money(f.net)}</td>
                                  <td style={{ ...td, ...typography.mono }}>{money(f.taxable)}</td>
                                  <td style={{ ...td, ...typography.mono }}>{money(-f.tax)}</td>
                                  <td style={{ ...td, color: c.text.tertiary }}>{f.settled ? "withdrawn" : "due"}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </details>
                      )}
                    </>
                  )}
                </div>
              );
            })()}
          </Card>
          </div>
          {/* ── PF_SHARED_EQUITY_20261024 END ── */}

          <div style={{ display: "flex", gap: 4, marginBottom: spacing.lg, background: c.bg.secondary,
            padding: 4, borderRadius: 8, border: `1px solid ${c.border.light}`, width: "fit-content", flexWrap: "wrap" }}>
            {[["overview", "Overview"], ["equity", "Equity"], ["correlation", "Correlation"],
              ["exposure", "Exposure"], ["monthly", "Monthly"]].map(([k, label]) => (
              <button key={k} style={tabBtn(k)} onClick={() => setTab(k)}>{label}</button>
            ))}
          </div>

          {/* ── OVERVIEW ── */}
          {tab === "overview" && (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: spacing.md, marginBottom: spacing.lg }}>
                <KpiTile label={pf.anyTaxed ? "Combined Net after tax" : "Combined Net P&L"}
                  value={money(pf.combinedNet)}
                  good={pf.combinedNet > 0} bad={pf.combinedNet < 0}
                  sub={pf.anyTaxed ? `sum of all strategies · tax ${money(-pf.combinedTax)}` : "sum of all strategies (net)"} />
                <KpiTile label="Combined Max DD"
                  value={fmtInr(pf.combinedMaxDD)}
                  bad
                  sub="on the merged exit-realized curve" />
                <KpiTile label="DD reduction"
                  value={pf.ddReduction == null ? "—" : `${pf.ddReduction.toFixed(1)}%`}
                  good={pf.ddReduction > 0} bad={pf.ddReduction != null && pf.ddReduction <= 0}
                  sub={`vs Σ individual DDs (${fmtInr(pf.sumIndDD)})`} />
                <KpiTile label="Return ÷ Max DD"
                  value={pf.returnToDD === Infinity ? "∞" : pf.returnToDD.toFixed(2)}
                  good={pf.returnToDD >= 2} bad={pf.returnToDD < 1}
                  sub={`best single: ${(() => {
                    const best = Math.max(...pf.perStrat.map((s) => (s.maxDD > 0 ? s.net / s.maxDD : (s.net > 0 ? Infinity : 0))));
                    return best === Infinity ? "∞" : best.toFixed(2);
                  })()}`} />
              </div>

              <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg }}>
                <div style={{ ...typography.label, color: c.text.muted, marginBottom: spacing.md }}>Per-strategy contribution</div>
                <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
                  <thead style={{ background: c.bg.tertiary }}>
                    <tr>
                      {["Strategy", pf.anyTaxed ? "Net after tax" : "Net P&L", "Tax", "Share of net", "Own Max DD", "Return ÷ DD", "Trades", "P&L during combined DD"].map((h, i) => (   /* ── PF_NET_AFTER_TAX_20260930 ── */
                        <th key={h} style={{ padding: "9px 10px", textAlign: i === 0 ? "left" : "right",
                          ...typography.label, color: c.text.muted, borderBottom: `2px solid ${c.border.light}`, whiteSpace: "nowrap" }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {pf.perStrat.map((s, i) => {
                      const rdd = s.maxDD > 0 ? s.net / s.maxDD : (s.net > 0 ? Infinity : 0);
                      const share = pf.combinedNet !== 0 ? (s.net / pf.combinedNet) * 100 : null;
                      return (
                        <tr key={s.run.run_id} style={{ borderTop: `1px solid ${c.border.dark}` }}>
                          <td style={{ padding: "9px 10px" }}><StratChip sid={s.run.strategy_id} c={c} /></td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, fontWeight: 700, ...pnlStyle(s.net) }}>{money(s.net)}</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, color: s.taxed ? c.loss : c.text.muted }}
                            title={s.taxed ? `pre-tax ${money(s.preTaxNet)}` : s.taxAvailable ? "basis is pre-tax" : "no tax option on this run"}>
                            {s.taxed ? money(-s.tax) : "—"}
                          </td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, color: c.text.secondary }}>
                            {share == null ? "—" : `${share.toFixed(0)}%`}
                          </td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, color: c.loss }}>{fmtInr(s.maxDD)}</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono }}>{rdd === Infinity ? "∞" : rdd.toFixed(2)}</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono }}>{s.tradeCount}</td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, ...pnlStyle(pf.ddContrib[i]) }}>
                            {money(pf.ddContrib[i])}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
                  "P&L during combined DD" attributes the portfolio's worst peak-to-trough window
                  {pf.ddPeakTs ? ` (${fmtTs(pf.ddPeakTs)} → ${fmtTs(pf.ddTroughTs)})` : ""} to each strategy — the most negative
                  cell is the strategy that dug the hole; a positive cell was cushioning it.
                  Per-strategy Max DD here is exit-realized, so it can differ slightly from the run's own Advanced tab (entry-stepped).
                </div>
              </Card>
            </>
          )}

          {/* ── EQUITY ── */}
          {tab === "equity" && (
            <Card elevated style={{ padding: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <span style={{ fontSize: 14, fontWeight: 600 }}>Combined equity (exit-realized, real time axis)</span>
                <span style={{ fontSize: 12, fontWeight: 700, ...pnlStyle(pf.combinedNet) }}>
                  End: {money(pf.combinedNet)}
                </span>
              </div>
              <PortfolioEquityChart pf={pf} width={w} c={c} fmtInr={fmtInr} />
            </Card>
          )}

          {/* ── CORRELATION ── */}
          {tab === "correlation" && (
            <>
              <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg }}>
                <div style={{ ...typography.label, color: c.text.muted, marginBottom: spacing.md }}>
                  Daily net-P&L correlation (Pearson)
                </div>
                <table style={{ borderCollapse: "collapse", ...typography.bodyMedium }}>
                  <thead>
                    <tr>
                      <th style={{ padding: "8px 12px" }} />
                      {pf.perStrat.map((s) => (
                        <th key={s.run.run_id} style={{ padding: "8px 12px" }}><StratChip sid={s.run.strategy_id} c={c} /></th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {pf.perStrat.map((si, i) => (
                      <tr key={si.run.run_id}>
                        <td style={{ padding: "8px 12px" }}><StratChip sid={si.run.strategy_id} c={c} /></td>
                        {pf.perStrat.map((sj, j) => {
                          const r = pf.corr[i][j];
                          // diversification read: low/negative r = green, high positive = red
                          const col = i === j ? c.text.muted
                            : r == null ? c.text.muted
                            : r <= 0.2 ? c.profit
                            : r <= 0.5 ? c.warning
                            : c.loss;
                          return (
                            <td key={j} style={{ padding: "8px 12px", textAlign: "center", ...typography.mono,
                              fontWeight: i === j ? 400 : 800, color: col }}>
                              {r == null ? "—" : r.toFixed(2)}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
                  Computed over the union of the pair's realization days (a day only one side traded counts as 0 for the other).
                  Low or negative correlation means their loss days don't coincide — that's structural DD reduction.
                  High positive correlation means the reduction you see may be luck of the sample.
                </div>
              </Card>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: spacing.md, marginBottom: spacing.lg }}>
                <KpiTile label="Rescued days" value={String(pf.rescuedDays)}
                  good={pf.rescuedDays > 0}
                  sub="portfolio green while ≥1 strategy red" />
                <KpiTile label="Cluster-loss days" value={String(pf.clusterDays)}
                  bad={pf.clusterDays > 0}
                  sub="≥2 strategies red the same day" />
                <KpiTile label="Portfolio red days" value={`${pf.redDays} / ${pf.days.length}`}
                  sub={`${pf.greenDays} green · ${pf.days.length - pf.greenDays - pf.redDays} flat`} />
                <KpiTile label="Worst combined day"
                  value={pf.worstCombinedDay ? money(pf.worstCombinedDay.total) : "—"}
                  bad
                  sub={pf.worstCombinedDay ? fmtDayLabel(pf.worstCombinedDay.day) : ""} />
              </div>

              <Card elevated style={{ padding: spacing.lg }}>
                <div style={{ ...typography.label, color: c.text.muted, marginBottom: spacing.md }}>Worst single days — do losses cluster?</div>
                <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
                  <thead style={{ background: c.bg.tertiary }}>
                    <tr>
                      {["Strategy", "Worst own day", "On that date", "Portfolio total that day"].map((h, i) => (
                        <th key={h} style={{ padding: "9px 10px", textAlign: i === 0 ? "left" : "right",
                          ...typography.label, color: c.text.muted, borderBottom: `2px solid ${c.border.light}` }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {pf.perStrat.map((s, i) => {
                      const wi = pf.worstIndividual[i];
                      const dayRow = wi ? pf.days.find((d) => d.day === wi.k) : null;
                      return (
                        <tr key={s.run.run_id} style={{ borderTop: `1px solid ${c.border.dark}` }}>
                          <td style={{ padding: "9px 10px" }}><StratChip sid={s.run.strategy_id} c={c} /></td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, color: c.loss, fontWeight: 700 }}>
                            {wi ? money(wi.v) : "—"}
                          </td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, fontSize: 11, color: c.text.tertiary }}>
                            {wi ? fmtDayLabel(wi.k) : "—"}
                          </td>
                          <td style={{ padding: "9px 10px", textAlign: "right", ...typography.mono, fontWeight: 700,
                            ...pnlStyle(dayRow ? dayRow.total : 0) }}>
                            {dayRow ? money(dayRow.total) : "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
                  If the portfolio total on a strategy's worst day is much better than that strategy's own loss, the other
                  strategies were absorbing it. If it's similar or worse, the bad days coincide — the diversification is weaker
                  than the correlation number alone suggests.
                </div>
              </Card>
            </>
          )}

          {/* ── EXPOSURE ── */}
          {tab === "exposure" && (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: spacing.md, marginBottom: spacing.lg }}>
                <KpiTile label="Max concurrent trades" value={String(pf.exposure.maxConcurrent)}
                  sub="across all strategies at once" />
                <KpiTile label="Max strategies in-trade" value={`${pf.exposure.maxStrats} / ${pf.perStrat.length}`}
                  sub="simultaneously holding positions" />
                <KpiTile label="Peak premium notional" value={fmtInr(pf.exposure.peakNotional)}
                  sub="Σ entry price × qty of open trades" />
                <KpiTile label="Overlap of in-trade time" value={`${pf.exposure.overlapPct.toFixed(1)}%`}
                  sub={`${fmtDurS(pf.exposure.tMulti)} of ${fmtDurS(pf.exposure.tAny)} with ≥2 strategies open`} />
              </div>
              <Card elevated style={{ padding: spacing.lg }}>
                <div style={{ fontSize: 12, color: c.text.secondary, lineHeight: 1.6 }}>
                  Composition assumes you can fund every strategy simultaneously — this tab is the reality check.
                  Premium notional is the actual capital outlay for LONG option legs (V3/V4 hedge buys, V5, HA);
                  for SHORT strategies (V1, HA Sell) the true requirement is exchange margin, which is substantially larger
                  than premium — treat their contribution here as a floor, not the requirement.
                  A low time-overlap means your effective capital requirement is well below the naive sum of each strategy's peak.
                  Qty is estimated as lots × lot size ({LOT_SIZE.NIFTY} NIFTY / {LOT_SIZE.BANKNIFTY} BANKNIFTY) from each run's config.
                </div>
              </Card>
            </>
          )}

          {/* ── MONTHLY ── */}
          {tab === "monthly" && (
            <Card elevated style={{ padding: spacing.lg, overflowX: "auto" }}>
              <div style={{ ...typography.label, color: c.text.muted, marginBottom: spacing.md }}>
                Monthly {pf.anyTaxed ? "net P&L after tax" : "net P&L"} — per strategy and combined
              </div>
              {/* ── PF_NET_AFTER_TAX_20260930 ── month scoreboard: green / red counts, streaks, extremes */}
              {(() => {
                const cols = [...pf.monthlyStats.per, pf.monthlyStats.combined];
                const cell = { padding: "8px 10px", textAlign: "right", ...typography.mono, whiteSpace: "nowrap" };
                const lab = { padding: "8px 10px", fontSize: 12, color: c.text.secondary, whiteSpace: "nowrap" };
                const anyIdle = cols.some((x) => x.idle > 0);
                const rows = [
                  ["Green months", (x) => <span style={{ color: c.profit, fontWeight: 700 }}>{x.green}</span>],
                  ["Red months", (x) => <span style={{ color: c.loss, fontWeight: 700 }}>{x.red}</span>],
                  ["% green", (x) => (x.pctGreen == null ? "—" : (
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <span style={{ width: 54, height: 6, borderRadius: 3, background: c.loss, overflow: "hidden", display: "inline-block" }}>
                        <span style={{ display: "block", height: 6, width: `${x.pctGreen}%`, background: c.profit }} />
                      </span>{x.pctGreen.toFixed(0)}%
                    </span>))],
                  ["Longest red run", (x) => (x.maxRedRun ? (
                    <span title={`${fmtMonthLabel(x.redRunFrom)} → ${fmtMonthLabel(x.redRunTo)}`}>{x.maxRedRun} mo</span>) : "0")],
                  ["Worst month", (x) => (x.worst ? <span title={fmtMonthLabel(x.worst.m)} style={pnlStyle(x.worst.v)}>{money(x.worst.v)}</span> : "—")],
                  ["Best month", (x) => (x.best ? <span title={fmtMonthLabel(x.best.m)} style={pnlStyle(x.best.v)}>{money(x.best.v)}</span> : "—")],
                  ...(anyIdle ? [["No-trade months", (x) => <span style={{ color: c.text.muted }}>{x.idle}</span>]] : []),
                ];
                return (
                  <table data-testid="pf-month-stats" style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium, marginBottom: spacing.lg,
                    border: `1px solid ${c.border.light}`, borderRadius: 8 }}>
                    <thead style={{ background: c.bg.tertiary }}>
                      <tr>
                        <th style={{ padding: "9px 10px", textAlign: "left", ...typography.label, color: c.text.muted, borderBottom: `2px solid ${c.border.light}` }}>
                          {pf.monthly.length} months
                        </th>
                        {pf.perStrat.map((s) => (
                          <th key={s.run.run_id} style={{ padding: "9px 10px", textAlign: "right", borderBottom: `2px solid ${c.border.light}` }}>
                            <StratChip sid={s.run.strategy_id} c={c} />
                          </th>
                        ))}
                        <th style={{ padding: "9px 10px", textAlign: "right", ...typography.label, color: c.text.primary, borderBottom: `2px solid ${c.border.light}` }}>Combined</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map(([name, render]) => (
                        <tr key={name} style={{ borderTop: `1px solid ${c.border.dark}` }}>
                          <td style={lab}>{name}</td>
                          {cols.map((x, i) => (
                            <td key={i} style={{ ...cell, ...(i === cols.length - 1 ? { fontWeight: 800 } : {}) }}>{render(x)}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                );
              })()}
              <table style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
                <thead style={{ background: c.bg.tertiary }}>
                  <tr>
                    <th style={{ padding: "9px 10px", textAlign: "left", ...typography.label, color: c.text.muted, borderBottom: `2px solid ${c.border.light}` }}>Month</th>
                    {pf.perStrat.map((s) => (
                      <th key={s.run.run_id} style={{ padding: "9px 10px", textAlign: "right", borderBottom: `2px solid ${c.border.light}` }}>
                        <StratChip sid={s.run.strategy_id} c={c} />
                      </th>
                    ))}
                    <th style={{ padding: "9px 10px", textAlign: "right", ...typography.label, color: c.text.primary, borderBottom: `2px solid ${c.border.light}` }}>Combined</th>
                  </tr>
                </thead>
                <tbody>
                  {pf.monthly.map((m) => (
                    <tr key={m.month} style={{ borderTop: `1px solid ${c.border.dark}` }}>
                      <td style={{ padding: "8px 10px", fontSize: 12, color: c.text.secondary, whiteSpace: "nowrap" }}>{fmtMonthLabel(m.month)}</td>
                      {m.per.map((p, i) => (
                        <td key={i} style={{ padding: "8px 10px", textAlign: "right", ...typography.mono, ...pnlStyle(p) }}>
                          {m.n[i] === 0 ? <span style={{ color: c.text.muted }}>—</span> : money(p)}
                        </td>
                      ))}
                      <td style={{ padding: "8px 10px", textAlign: "right", ...typography.mono, fontWeight: 800, ...pnlStyle(m.total) }}>
                        {m.n.some((x) => x > 0) ? money(m.total) : <span style={{ color: c.text.muted }}>—</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary }}>
                Months where one strategy's red is covered by another's green are the diversification working; months where
                every column is red are the risk that remains.
              </div>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}