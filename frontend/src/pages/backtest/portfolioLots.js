// frontend/src/pages/backtest/portfolioLots.js
//
// ── PF_LOTS_DIAL_20261219 ── (TD-303) "Set lots" for Backtest → Portfolio: run each
// strategy ONCE, at any lots, then turn its lots up or down here and read the
// portfolio again. No new backtest run.
//
// WHY THIS IS EXACT. A fixed-lot run takes the same trades at 2 lots as at 10:
// only the quantity changes. So for a trade row at the run's lots L0, moved to L:
//
//   gross P&L          × L ÷ L0     (price moves × quantity)
//   STT, exchange, SEBI, stamp duty and the GST on them
//                      × L ÷ L0     (all are a % of premium turnover)
//   brokerage ₹20 an order + 18% GST
//                      unchanged    (₹47.20 a round trip, whatever the size)
//
// Checked on 19 Dec 2026 against Anbu's own saved runs, trade by trade: a 2-lot
// Timberwolf run moved to 3 lots, a 2-lot Icefield run moved to 10, a 1-lot
// Icarus run moved to 10 and a 2-lot Velvet run moved to 10 each match the real
// run at those lots to the paisa on every trade. Plain "× L ÷ L0" on the net
// (what the shared-equity mode does, on the conservative side) is 2–24% low.
//
// WHAT IT ASSUMES. Rupee limits set on the run (a ₹ bank target, a ₹ day stop)
// move with the lots, as the live engines do with their per-lot settings.
// rupeeKnobsOf() lists the ones a run carries so the page can say so.
// A run that compounds on its own has no single lots figure and is refused.
import { parseDteLotMult } from "./dteLots";
import { baseLotsOf, lotCompOf } from "./lotCompounding";

export const PF_LOTS_FENCE = "PF_LOTS_DIAL_20261219";
export const FLAT_FEE = 47.2;          // (₹20 × 2 orders) × 1.18 — charges_model.py BROKERAGE and GST
export const MAX_DIAL_LOTS = 200;
export const MAX_COMBOS = 20000;        // about 8 s on five long runs; the page asks for narrower ranges beyond it
// charges_model.py LOCKED v4 — used only to tell a Velvet row that folds its wing
const STT_SELL = 0.0015, EXCHANGE = 0.0003553, SEBI = 0.000001, STAMP = 0.00003, GST = 0.18;

const fin = (v) => (typeof v === "number" && isFinite(v) ? v : 0);
const num = (v) => fin(Number(v));
const posNum = (v) => { const n = Number(v); return Number.isFinite(n) && n > 0 ? n : 0; };
const isClosed = (t) => !!t && !!t.exit_ts && t.exit_price != null;

// The part of a trade row's charges that does not move with size.
export function flatFeeOf(t, sid) {
  const c = num(t && t.charges);
  if (!(c > 0)) return 0;
  let flat = FLAT_FEE;
  if (sid === "VET_V1") {
    // A Velvet row carries its wing inside it: two round trips, two flat fees.
    const e = num(t.entry_price), x = num(t.exit_price), q = num(t.qty);
    if (e > 0 && x > 0 && q > 0) {
      const short = /^(SELL|SHORT)$/i.test(String(t.direction || ""));
      const buy = (short ? x : e) * q, sell = (short ? e : x) * q;
      const variable = STT_SELL * sell + (EXCHANGE + SEBI) * (buy + sell) * (1 + GST) + STAMP * buy;
      if (c - variable >= FLAT_FEE * 1.5) flat = FLAT_FEE * 2;
    }
  }
  return Math.min(flat, c);
}

// One trade row moved from the run's lots to `lots` (mult = lots ÷ run lots).
export function scaleTradeToLots(t, sid, mult, lots) {
  const q = Number(t.qty);
  const qty = q > 0 ? Math.round(q * mult) : t.qty;
  if (t.pnl == null) {                                   // an old row with only a net figure: plain scaling
    const net = (t.net_pnl != null ? num(t.net_pnl) : -num(t.charges)) * mult;
    return { ...t, net_pnl: net, charges: num(t.charges) * mult, qty, pf_lots: lots };
  }
  const pnl = num(t.pnl) * mult;
  const flat = flatFeeOf(t, sid);
  const charges = flat + (num(t.charges) - flat) * mult;
  return { ...t, pnl, charges, net_pnl: pnl - charges, qty, pf_lots: lots };
}

const lotsIn = (v) => {                                  // "" / undefined → not set; otherwise 0…MAX
  if (v === "" || v == null) return null;
  const n = Math.floor(Number(v));
  return Number.isFinite(n) && n >= 0 ? Math.min(n, MAX_DIAL_LOTS) : null;
};

// Normalised dial settings: every strategy's run lots, chosen lots (default: as run)
// and optional capital per lot.
export function lotsSettingsOf(entries, raw) {
  const r = raw || {};
  const runLots = {}, lots = {}, capPerLot = {};
  for (const { run } of entries) {
    const sid = run.strategy_id;
    const base = Math.floor(Number(baseLotsOf(run.config || {}))) || 0;
    runLots[sid] = base > 0 ? base : 0;
    const set = lotsIn(r.fixedLots ? r.fixedLots[sid] : null);
    lots[sid] = set == null ? runLots[sid] : set;
    capPerLot[sid] = posNum(r.capPerLot ? r.capPerLot[sid] : 0);
  }
  return { runLots, lots, capPerLot };
}

// Exact reasons the dial cannot be used on this selection ([] = fine).
export function lotsDialErrors(entries, raw) {
  const errs = [];
  const st = lotsSettingsOf(entries, raw);
  for (const { run } of entries) {
    const sid = run.strategy_id;
    if (lotCompOf(run.config || {}, run.date_from, run.date_to, run.summary)) {
      errs.push(`${sid} run ${String(run.run_id).slice(0, 8)} compounds on its own (lot compounding is on), so it has no single lots figure to change. Pick a fixed-lot run of it.`);
    } else if (!(st.runLots[sid] > 0)) {
      errs.push(`${sid}: the run's lots could not be read from its settings.`);
    }
  }
  if (!errs.length && !entries.some(({ run }) => st.lots[run.strategy_id] > 0)) {
    errs.push("Every strategy is at 0 lots. Give at least one strategy 1 lot or more.");
  }
  return errs;
}

// entries: [{run, trades}] (fixed-lot runs). Returns the entries to compose (a
// strategy at 0 lots is left out) and one row per selected strategy.
export function applyFixedLots(entries, raw) {
  const st = lotsSettingsOf(entries, raw);
  const out = [], rows = [];
  for (const { run, trades } of entries) {
    const sid = run.strategy_id, L0 = st.runLots[sid], L = st.lots[sid];
    rows.push({ sid, runId: run.run_id, runLots: L0, lots: L, active: L > 0, changed: L !== L0, capPerLot: st.capPerLot[sid] || null });
    if (!(L > 0) || !(L0 > 0)) continue;
    const mult = L / L0;
    out.push({ run, trades: (trades || []).filter(isClosed).map((t) => (mult === 1 ? { ...t, pf_lots: L } : scaleTradeToLots(t, sid, mult, L))) });
  }
  const totalLots = rows.reduce((a, r) => a + r.lots, 0);
  const capKnown = rows.filter((r) => r.active).every((r) => r.capPerLot > 0);
  const capital = capKnown ? rows.reduce((a, r) => a + r.lots * (r.capPerLot || 0), 0) : null;
  return { entries: out, rows, settings: st, totalLots, capital, anyChanged: rows.some((r) => r.changed) };
}

// Rupee settings of a run that are a plain ₹ amount, not per lot. The dial
// treats them as moving with the lots; the page names them so nobody is surprised.
const RS_KNOBS = {
  TSG_V1: [["mtm_bank_target", "bank target"], ["mtm_target", "day target"], ["mtm_trail_arm", "trail start"], ["mtm_trail_giveback", "trail giveback"]],
  TSG_V2: [["mtm_bank_target", "bank target"], ["mtm_target", "day target"], ["mtm_trail_arm", "trail start"], ["mtm_trail_giveback", "trail giveback"]],
  VET_V1: [["max_daily_mtm_loss", "day loss limit"]],
  TMA_V2: [["max_loss_per_trade", "max loss a trade"]],
  HA_V1: [["max_loss", "max loss"], ["max_profit", "max profit"]],
  SCALP_V3: [["daily_max_loss", "day loss limit"], ["daily_max_profit", "day profit limit"], ["monthly_max_loss", "month loss limit"], ["monthly_max_profit", "month profit limit"]],
  SCALP_V1: [["daily_max_mtm_loss", "day loss limit"]],
};
export function rupeeKnobsOf(run) {
  const cfg = (run && run.config) || {};
  const L0 = Math.floor(Number(baseLotsOf(cfg))) || 0;
  const out = [];
  for (const [key, label] of RS_KNOBS[run && run.strategy_id] || []) {
    const v = Math.abs(Number(cfg[key]) || 0);
    if (v > 0) out.push({ key, label, value: v, runLots: L0, perLot: L0 > 0 ? v / L0 : null });
  }
  return out;
}

// ── EMBER_F_20270101 ── DTE × lots that is no whole number ("0:1.5"). A real run trades whole lots on such a day, at least one (backtest/engine/dte_lots.py,
// Python's rounding: half to the even number); the dial moves the run's own lots in proportion. The days where the two differ at `to` lots.
const wholeLots = (base, mult) => { if (!(mult > 0)) return 0; const x = base * mult, f = Math.floor(x), up = x - f > 0.5 || (x - f === 0.5 && f % 2 === 1); return Math.max(1, up ? f + 1 : f); };
export function partLotsOf(run, to) {
  const cfg = (run && run.config) || {}, L0 = Math.floor(Number(baseLotsOf(cfg))) || 0, map = typeof cfg.dte_lot_mult === "string" ? parseDteLotMult(cfg.dte_lot_mult) : cfg.dte_lot_mult || {};
  if (!(L0 > 0) || !(to > 0)) return [];
  return Object.entries(map).map(([dte, m]) => ({ dte, mult: Number(m), here: (wholeLots(L0, Number(m)) * to) / L0, real: wholeLots(to, Number(m)) })).filter((x) => x.here !== x.real);
}

/* ── the combination scan ─────────────────────────────────────────────────────
   Every mix of lots inside the ranges, scored the way the page scores a
   portfolio: net, Max DD on the merged exit-realised curve (trade by trade, same
   order as composePortfolio), worst month, worst day, % green months.
   A trade's net at L lots is L × g − f, with g = (gross − size-bound charges) per
   lot and f = the flat fee, so one pass over the merged trades scores a mix. */
const IST_S = 19800;
const dayOfTs = (ts) => new Date((Number(ts) + IST_S) * 1000).toISOString().slice(0, 10);

export function lotsModelOf(entries) {
  const k = entries.length;
  const runLots = [], sids = [];
  const evs = [];
  let firstTs = null, lastTs = null;
  entries.forEach(({ run, trades }, si) => {
    const sid = run.strategy_id;
    const L0 = Math.floor(Number(baseLotsOf(run.config || {}))) || 0;
    runLots.push(L0); sids.push(sid);
    const own = [];
    for (const t of trades || []) {
      if (!isClosed(t) || !(L0 > 0)) continue;
      let g, f;
      if (t.pnl == null) { g = (t.net_pnl != null ? num(t.net_pnl) : -num(t.charges)) / L0; f = 0; }
      else { f = flatFeeOf(t, sid); g = (num(t.pnl) - (num(t.charges) - f)) / L0; }
      own.push({ ts: Number(t.exit_ts), ets: Number(t.entry_ts) || Number(t.exit_ts), si, g, f });
      const e0 = Number(t.entry_ts) || Number(t.exit_ts);
      if (firstTs == null || e0 < firstTs) firstTs = e0;
      if (lastTs == null || Number(t.exit_ts) > lastTs) lastTs = Number(t.exit_ts);
    }
    own.sort((a, b) => a.ts - b.ts);                     // composePortfolio: each strategy's events by exit time…
    for (const e of own) evs.push(e);
  });
  evs.sort((a, b) => a.ts - b.ts);                       // …then merged (a stable sort, so ties keep strategy order)
  const n = evs.length;
  const evSi = new Uint8Array(n), evG = new Float64Array(n), evF = new Float64Array(n);
  const dayIdx = new Map(), monthIdx = new Map();
  const dayOfEv = new Int32Array(n), monthOfEv = new Int32Array(n);
  evs.forEach((e, i) => {
    evSi[i] = e.si; evG[i] = e.g; evF[i] = e.f;
    const d = dayOfTs(e.ets), m = d.slice(0, 7);         // ── BOUGHT_DAY_20261229 ── by the day it was entered, as the page
    if (!dayIdx.has(d)) dayIdx.set(d, dayIdx.size);
    if (!monthIdx.has(m)) monthIdx.set(m, monthIdx.size);
    dayOfEv[i] = dayIdx.get(d); monthOfEv[i] = monthIdx.get(m);
  });
  const nD = dayIdx.size, nM = monthIdx.size;
  const dayG = [], dayF = [], dayN = [], monG = [], monF = [], monN = [];
  for (let s = 0; s < k; s++) {
    dayG.push(new Float64Array(nD)); dayF.push(new Float64Array(nD)); dayN.push(new Int32Array(nD));
    monG.push(new Float64Array(nM)); monF.push(new Float64Array(nM)); monN.push(new Int32Array(nM));
  }
  for (let i = 0; i < n; i++) {
    const s = evSi[i];
    dayG[s][dayOfEv[i]] += evG[i]; dayF[s][dayOfEv[i]] += evF[i]; dayN[s][dayOfEv[i]] += 1;
    monG[s][monthOfEv[i]] += evG[i]; monF[s][monthOfEv[i]] += evF[i]; monN[s][monthOfEv[i]] += 1;
  }
  const years = firstTs != null && lastTs != null && lastTs - firstTs > 30 * 86400 ? (lastTs - firstTs) / (365.25 * 86400) : null;
  return { k, sids, runLots, n, evSi, evG, evF, nD, nM, dayG, dayF, dayN, monG, monF, monN, years };
}

// ranges: [{min, max}] per strategy, in the model's order. Clamped and counted.
export function comboPlanOf(model, ranges) {
  const rs = model.sids.map((_, i) => {
    const r = (ranges && ranges[i]) || {};
    let lo = Math.floor(Number(r.min)), hi = Math.floor(Number(r.max));
    if (!Number.isFinite(lo) || lo < 0) lo = 0;
    if (!Number.isFinite(hi) || hi < lo) hi = lo;
    return { min: Math.min(lo, MAX_DIAL_LOTS), max: Math.min(hi, MAX_DIAL_LOTS) };
  });
  const count = rs.reduce((a, r) => a * (r.max - r.min + 1), 1);
  return { ranges: rs, count, tooMany: count > MAX_COMBOS };
}

// Score one mix of lots (array in the model's order).
export function scoreLots(model, lots, capPerLot) {
  const { k, n, evSi, evG, evF, nD, nM, dayG, dayF, dayN, monG, monF, monN } = model;
  const a = new Float64Array(k), on = new Float64Array(k);
  let totalLots = 0;
  for (let s = 0; s < k; s++) { a[s] = lots[s]; on[s] = lots[s] > 0 ? 1 : 0; totalLots += lots[s]; }
  let eq = 0, peak = 0, dd = 0;
  for (let i = 0; i < n; i++) {
    const s = evSi[i];
    eq += a[s] * evG[i] - on[s] * evF[i];
    if (eq > peak) peak = eq;
    else if (peak - eq > dd) dd = peak - eq;
  }
  let worstDay = null;
  for (let d = 0; d < nD; d++) {
    let v = 0, traded = false;                           // a day only a left-out strategy traded is no day of this mix
    for (let s = 0; s < k; s++) if (on[s] && dayN[s][d] > 0) { traded = true; v += a[s] * dayG[s][d] - dayF[s][d]; }
    if (traded && (worstDay == null || v < worstDay)) worstDay = v;
  }
  let worstMonth = null, green = 0, red = 0;
  for (let m = 0; m < nM; m++) {
    let v = 0, traded = false;
    for (let s = 0; s < k; s++) if (on[s] && monN[s][m] > 0) { traded = true; v += a[s] * monG[s][m] - monF[s][m]; }
    if (!traded) continue;
    if (worstMonth == null || v < worstMonth) worstMonth = v;
    if (v > 0) green++; else if (v < 0) red++;
  }
  let capital = null;
  if (capPerLot) {
    capital = 0;
    for (let s = 0; s < k; s++) {
      if (!(lots[s] > 0)) continue;
      if (!(capPerLot[s] > 0)) { capital = null; break; }
      capital += lots[s] * capPerLot[s];
    }
  }
  return {
    lots: Array.from(lots), totalLots, net: eq, maxDD: dd,
    rdd: dd > 0 ? eq / dd : (eq > 0 ? Infinity : 0),
    worstDay: worstDay == null ? 0 : worstDay, worstMonth: worstMonth == null ? 0 : worstMonth,
    greenPct: green + red ? (green / (green + red)) * 100 : null,
    capital,
    retOnCapPct: capital > 0 && model.years ? (eq / model.years / capital) * 100 : null,
  };
}

// Capital and return on capital for a scored mix, from ₹ per lot (array in the model's order).
export function withCapital(row, capPerLot, years) {
  let capital = 0;
  for (let s = 0; s < row.lots.length; s++) {
    if (!(row.lots[s] > 0)) continue;
    if (!(capPerLot && capPerLot[s] > 0)) { capital = null; break; }
    capital += row.lots[s] * capPerLot[s];
  }
  return { ...row, capital, retOnCapPct: capital > 0 && years ? (row.net / years / capital) * 100 : null };
}

// limits: { maxDD, worstMonth (a loss, as a positive ₹), maxTotalLots, capital } — blank / 0 = no limit.
export function passesLimits(row, limits) {
  const L = limits || {};
  const dd = posNum(L.maxDD), wm = posNum(L.worstMonth), tl = posNum(L.maxTotalLots), cap = posNum(L.capital);
  if (dd && row.maxDD > dd) return false;
  if (wm && -row.worstMonth > wm) return false;
  if (tl && row.totalLots > tl) return false;
  if (cap && !(row.capital != null && row.capital <= cap)) return false;
  return true;
}

// Score the mixes numbered [from, to) of a plan (mix 0 is every strategy at its
// minimum; the first strategy turns fastest). The all-zero mix is skipped.
export function scanLotCombos(model, plan, from, to, capPerLot) {
  const out = [];
  const k = model.k, rs = plan.ranges;
  const lots = new Array(k);
  for (let idx = from; idx < to && idx < plan.count; idx++) {
    let r = idx, any = false;
    for (let s = 0; s < k; s++) {
      const span = rs[s].max - rs[s].min + 1;
      lots[s] = rs[s].min + (r % span);
      r = Math.floor(r / span);
      if (lots[s] > 0) any = true;
    }
    if (any) out.push(scoreLots(model, lots, capPerLot));
  }
  return out;
}

export const RANKS = {
  net: { label: "Highest net profit", cmp: (x, y) => y.net - x.net },
  rdd: { label: "Best return ÷ drawdown", cmp: (x, y) => (y.rdd === x.rdd ? y.net - x.net : y.rdd - x.rdd) },
  dd: { label: "Smallest drawdown", cmp: (x, y) => (x.maxDD === y.maxDD ? y.net - x.net : x.maxDD - y.maxDD) },
  roc: { label: "Best return on capital", cmp: (x, y) => (y.retOnCapPct ?? -Infinity) - (x.retOnCapPct ?? -Infinity) || y.net - x.net },
};
export function rankCombos(rows, limits, rank = "net", top = 30) {
  const pass = rows.filter((r) => passesLimits(r, limits));
  const cmp = (RANKS[rank] || RANKS.net).cmp;
  return { passed: pass.length, total: rows.length, top: [...pass].sort(cmp).slice(0, top) };
}

// PDF payload block (results and sizing only, never params).
export function fixedLotsSizingBlockOf(row) {
  return {
    base_lots: row ? row.lots : null, mode: "fixed", max_lots: null, capital_per_lot: null,
    dd_limit_pct: null, dd_mode: null, dd_release_pct: null,
    lots_min: row ? row.lots : null, lots_max: row ? row.lots : null, tax_pct: null, step_months: null, add_lots: null,
  };
}
