// frontend/src/pages/backtest/lotCompounding.js
//
// ── LOT_COMP_20260924 ── calendar-stepped lot compounding, display side.
// Mirrors backend/app/backtest/engine/lot_compounding.py exactly:
//   tier(day) = monthsElapsed(date_from, day) / step   (anniversary-based)
//   lots      = base + tier × add;  every leg scales by lots / base, rounded,
//   min 1. Keys: lot_comp_step_months, lot_comp_add_lots (both > 0 = ON).

export function lotCompParse(cfg) {
  const step = Number(cfg?.lot_comp_step_months) || 0;
  const add = Number(cfg?.lot_comp_add_lots) || 0;
  return step > 0 && add > 0 ? { step: Math.floor(step), add: Math.floor(add) } : null;
}

// Whole calendar months from start → day, anniversary-based (2020-01-15 →
// 2020-04-14 = 2, → 2020-04-15 = 3). Both ISO "YYYY-MM-DD" strings.
export function monthsElapsed(startIso, dayIso) {
  const s = String(startIso || "").slice(0, 10), d = String(dayIso || "").slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s) || !/^\d{4}-\d{2}-\d{2}$/.test(d) || d < s) return 0;
  const [sy, sm, sd] = s.split("-").map(Number), [dy, dm, dd] = d.split("-").map(Number);
  let m = (dy - sy) * 12 + (dm - sm);
  if (dd < sd) m -= 1;
  return Math.max(0, m);
}

// The run's "primary" lots from whichever shape the config uses. Multi-leg
// configs (IC/TSG legs, TMA/VAP spreads) report the largest leg — the ratio
// applies to every leg, so any leg would give the same multiplier.
export function baseLotsOf(cfg) {
  if (!cfg) return null;
  const cands = [cfg.quantity?.lots, cfg.lots, cfg.s1?.main?.lots, cfg.s1?.hedge?.lots,
    cfg.c1?.sell?.lots, cfg.c1?.buy?.lots, cfg.v1?.main?.lots, cfg.v1?.hedge?.lots];
  if (Array.isArray(cfg.legs)) cfg.legs.forEach((l) => cands.push(l?.lots));
  const nums = cands.map(Number).filter((n) => Number.isFinite(n) && n > 0);
  return nums.length ? Math.max(...nums) : null;
}

export function scaleLots(n, mult) {
  const v = Number(n) || 0;
  if (v <= 0) return 0;
  return Math.max(1, Math.round(v * mult));
}

// → null when OFF, else { step, add, base, tiers, peak, mult, tag, label }.
// dateFrom/dateTo optional: without them tiers/peak/mult describe tier 0.
// ── LOT_COMP_MAX_20260924 ── the ladder is capped at lot_comp_max_lots (a cap
// below the base is ignored, as in the backend); lot_comp_scale_rs=false
// means the ₹ knobs stay fixed while lots grow (shown as "₹ fixed").
// ── LOT_COMP_EQ_20260924 ── two sizing modes:
//   calendar (default): lots = base + ⌊months/step⌋ × add
//   equity:             lots = ⌊(base × cpl + realised net) ÷ cpl⌋, min 1,
//                       recomputed each day from trades closed before it
// `summary` (optional) carries qty_max from persist_run, which is the run's
// ACTUAL peak — used for the peak figure in both modes when present.
/** ── SNX_V1_20261228 ── the index whose options a strategy trades: what a backtest is started and labelled with */
export const underlyingOf = (strategyId) => ({ BB_V3: "BANKNIFTY", SNX_V1: "SENSEX" }[strategyId] || "NIFTY");

/** ── SNX_LOT25_20270101 ── (TD-437) expiry (optional) = of the contract that was traded: Sensex had 20 units a lot before the one of 7 January 2027 */
export function lotSizeOf(cfg, strategyId, underlying, expiry) {
  const c = Number(cfg?.lot_size) || Number(cfg?.quantity?.lot_size) || 0;
  if (c > 0) return c;
  const u = String(underlying || cfg?.underlying || "").toUpperCase();
  if (u === "SENSEX" || String(strategyId || "").startsWith("SNX")) return expiry && String(expiry).slice(0, 10) < "2027-01-07" ? 20 : 25;   // ── SNX_V1_20261228 ──
  if (u === "BANKNIFTY" || String(strategyId || "").startsWith("BB")) return 30;
  if (!u || u === "NIFTY") return 65;
  return null;   // stock underlying without a configured lot — unknown
}
/** ── EMBER_F_20270101 ── (TD-438) the units a lot of ONE trade; lotSize = the run's lot, which is the answer for every other strategy. A run of
 *  Ember's Edition F holds trades on NIFTY and on Sensex, each with a lot of its own; 0 = the contract's own: NIFTY 65, Sensex 20, and 25 from the
 *  expiry of 7 Jan 2027 on (as ember_runner.lot_of). */
export function lotSizeOfTrade(t, cfg, lotSize) {
  if (cfg?.lot_size_n === undefined) return lotSize;
  if (!/SENSEX/i.test(t?.tradingsymbol || "")) return Number(cfg.lot_size_n) || 65;
  return Number(cfg.lot_size_s) || (String(t.expiry || "").slice(0, 10) >= "2027-01-07" ? 25 : 20);
}

export const fmtL = (rs) => String(+(Number(rs || 0) / 100000).toFixed(2));   // ₹ → lakh, trailing zeros trimmed

export function lotCompMode(cfg) {
  return String(cfg?.lot_comp_mode || "calendar").toLowerCase() === "equity" ? "equity" : "calendar";
}

export function lotCompOf(cfg, dateFrom, dateTo, summary) {
  const base = baseLotsOf(cfg);
  const mode = lotCompMode(cfg);
  const cpl = Number(cfg?.lot_comp_capital_per_lot) || 0;
  const p = lotCompParse(cfg);
  if (mode === "equity" ? !(base > 0 && cpl > 0) : !p) return null;
  const rawMax = Math.floor(Number(cfg?.lot_comp_max_lots)) || 0;
  const max = base != null && rawMax >= base ? rawMax : 0;
  const scaleRs = !(cfg?.lot_comp_scale_rs === false || String(cfg?.lot_comp_scale_rs).toLowerCase() === "false");
  // ── LOT_COMP_DD_20260924 ── drawdown guard: % of equity peak; needs capital per lot
  const ddRaw = Number(cfg?.lot_comp_dd_limit_pct) || 0;
  const ddLimit = ddRaw > 0 && ddRaw < 100 && cpl > 0 ? ddRaw : 0;
  // ── LOT_COMP_DD2_20260924 ── shape: hard drop (→base, with an optional early
  // release fraction) or proportional (∝)
  const ddMode = String(cfg?.lot_comp_dd_mode || "hard").toLowerCase().startsWith("prop") ? "proportional" : "hard";
  const ddRelRaw = Number(cfg?.lot_comp_dd_release_pct) || 100;
  const ddRelease = ddRelRaw > 0 && ddRelRaw < 100 ? ddRelRaw : 100;
  const ddShape = ddMode === "proportional" ? "∝" : (ddRelease === 100 ? "→base" : (ddRelease === 50 ? "→base·½" : (ddRelease === 25 ? "→base·¼" : `→base·${ddRelease}%`)));
  const ddTag = ddLimit ? ` · DD≤${String(+ddLimit.toFixed(2))}%${ddShape}` : "";
  // ── LOT_COMP_TAX_20260924 ──
  const taxPct = taxActiveOf(cfg) ? Number(cfg.lot_comp_tax_pct) : 0;
  const taxTag = taxPct ? ` · tax${String(+taxPct.toFixed(2))}%` : "";
  const capLots = (n) => (max ? Math.min(n, max) : n);
  // actual peak from the persisted run, when we have it
  const ls = lotSizeOf(cfg, undefined, cfg?.underlying);
  const actualPeak = summary && Number(summary.qty_max) > 0 && ls ? Math.round(Number(summary.qty_max) / ls) : null;
  if (mode === "equity") {
    const peak = actualPeak ?? base;
    const tag = `Equity ₹${fmtL(cpl)}L/lot${max ? ` ≤${max}L` : ""}${scaleRs ? "" : " · ₹ fixed"}${ddTag}`;
    const label = (actualPeak != null ? `${tag} · ${base}→${peak}L` : `${tag} · from ${base}L`) + taxTag;
    return { mode, step: 0, add: 0, base, max, scaleRs, cpl, ddLimit, ddMode, ddRelease, taxPct, tiers: 0, peak, capped: false, mult: base > 0 ? peak / base : 1, tag, label };
  }
  const tiers = dateFrom && dateTo ? Math.floor(monthsElapsed(dateFrom, dateTo) / p.step) : 0;
  const ladder = base != null ? capLots(base + tiers * p.add) : null;
  const peak = actualPeak ?? ladder;
  const capped = base != null && max > 0 && base + tiers * p.add > max;
  const mult = base != null && base > 0 && peak != null ? peak / base : 1;
  const tag = `+${p.add}L / ${p.step}mo${max ? ` ≤${max}L` : ""}${scaleRs ? "" : " · ₹ fixed"}${ddTag}`;
  const label = peak != null && (tiers > 0 || actualPeak != null) ? `${tag} · ${base}→${peak}L${capped ? " (cap)" : ""}` : (base != null ? `${tag} · from ${base}L` : tag);
  return { mode, ...p, base, max, scaleRs, cpl, ddLimit, ddMode, ddRelease, taxPct, tiers, peak, capped, mult, tag, label: label + taxTag };
}

// ── LOT_COMP_TAX_20260924 ── FY tax schedule from a trade list; mirrors
// backend fy_tax_schedule. FY = Indian tax year (start month configurable).
// Losses carry forward; a FY is settled when a session after it exists in
// the run (dateTo > FY end); the last open FY is accrued.
export function taxActiveOf(cfg) {
  const rate = Number(cfg?.lot_comp_tax_pct) || 0, cpl = Number(cfg?.lot_comp_capital_per_lot) || 0;
  if (!(rate > 0 && rate < 100 && cpl > 0)) return false;
  if (lotCompMode(cfg) === "equity") return true;
  const dd = Number(cfg?.lot_comp_dd_limit_pct) || 0;
  return dd > 0 && dd < 100 && !!lotCompParse(cfg);
}
export function fyTaxOf(trades, cfg, dateTo) {
  if (!taxActiveOf(cfg)) return null;
  const rate = Number(cfg.lot_comp_tax_pct) / 100, m = Math.min(12, Math.max(1, Math.floor(Number(cfg.lot_comp_tax_fy_start_month) || 4)));
  const IST = 19800;
  const netOf = (t) => (t.net_pnl != null ? Number(t.net_pnl) || 0 : (Number(t.pnl) || 0) - (Number(t.charges) || 0));
  const fyStartOf = (d) => { const y = (d.getUTCMonth() + 1) >= m ? d.getUTCFullYear() : d.getUTCFullYear() - 1; return Date.UTC(y, m - 1, 1); };
  const buckets = new Map();
  for (const t of trades || []) {
    if (!t || t.exit_price == null || t.exit_ts == null) continue;
    const k = fyStartOf(new Date((Number(t.exit_ts) + IST) * 1000));
    buckets.set(k, (buckets.get(k) || 0) + netOf(t));
  }
  const keys = [...buckets.keys()].sort((a, b) => a - b);
  const out = { on: true, ratePct: rate * 100, fys: [], paid: 0, accrued: 0 };
  if (!keys.length) return out;
  const rt = dateTo ? Date.UTC(...String(dateTo).slice(0, 10).split("-").map((x, i) => (i === 1 ? Number(x) - 1 : Number(x)))) : null;
  let carry = 0;
  for (let k = keys[0]; k <= keys[keys.length - 1];) {
    const d = new Date(k), nxt = Date.UTC(d.getUTCFullYear() + 1, m - 1, 1), end = nxt - 86400000;
    const net = buckets.get(k) || 0, taxable = net + carry, tax = taxable > 0 ? rate * taxable : 0;
    const settled = rt != null ? rt > end : k !== keys[keys.length - 1];
    out.fys.push({ fy: `${d.getUTCFullYear()}-${String((d.getUTCFullYear() + 1) % 100).padStart(2, "0")}`, net, carryIn: carry, taxable, tax, carryOut: taxable > 0 ? 0 : taxable, settled });
    if (settled) out.paid += tax; else out.accrued += tax;
    carry = taxable > 0 ? 0 : taxable;
    k = nxt;
  }
  return out;
}

// ── LOT_COMP_EQ_20260924 ── scoreboard per BASE lot: each trade's net is
// divided by its own size ratio (qty ÷ base qty) so a compounded run reads on
// the same scale as its flat twin. Un-compounded runs: ratio 1 everywhere, so
// the figures equal the headline net / drawdown.
export function perBaseLotOf(trades, cfg, lotSize) {
  const base = baseLotsOf(cfg);
  const baseQtyOf = (t) => { const n = lotSizeOfTrade(t, cfg, typeof lotSize === "function" ? lotSize(t) : lotSize) /* ── EMBER_F_20270101 ── */; return base > 0 && n > 0 ? base * n : 0; };   // ── SNX_LOT25_20270101 ── a number, or trade → its lot
  const closed = (trades || []).filter((t) => t && t.exit_price != null);
  if (!closed.length) return null;
  const netOf = (t) => (t.net_pnl != null ? Number(t.net_pnl) || 0 : (Number(t.pnl) || 0) - (Number(t.charges) || 0));
  const ratioOf = (t) => (baseQtyOf(t) > 0 && Number(t.qty) > 0 ? Number(t.qty) / baseQtyOf(t) : 1);
  const byTime = [...closed].sort((a, b) => (a.entry_ts || 0) - (b.entry_ts || 0));
  let equity = 0, peak = 0, maxDD = 0, scaled = 0;
  for (const t of byTime) {
    const r = ratioOf(t);
    if (r !== 1) scaled += 1;
    equity += netOf(t) / r;
    if (equity > peak) peak = equity;
    if (peak - equity > maxDD) maxDD = peak - equity;
  }
  return { net: equity, maxDD, returnToDD: maxDD > 0 ? equity / maxDD : null, scaledTrades: scaled, baseLots: base };
}

// Chip text for describeConfig / paramLine / paramSummary; null when OFF.
export function lotCompChip(cfg, dateFrom, dateTo) {
  const lc = lotCompOf(cfg, dateFrom, dateTo);
  return lc ? lc.label : null;
}
