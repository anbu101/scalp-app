/* frontend/src/components/liveConfirmRules.js — ── LIVE_CONFIRM_20261224 ── (TD-340)
 *
 * Which settings changes put more real money at risk, compared with what is SAVED now, and what the question says.
 * Pure (no React, no fetch); the dialog is LiveConfirm.jsx. Tested by frontend/scripts/test_live_confirm.mjs.
 *
 * It asks only when a save (1) turns real orders on (LIVE or PAPER+LIVE), or (2) raises the lots of a strategy that is
 * or becomes LIVE: its lots fields, the expiry-day lots, a day of the days-to-expiry table, or the lot size they are
 * multiplied by (Ember has two: NIFTY's, and Sensex's on its expiry day). A jump of 5 times or more, or more than 10 lots, needs the number of lots typed. Fewer lots, PAPER, OFF
 * and every other setting never ask.
 */
import { lotSizeOf } from "../pages/backtest/lotCompounding.js";

const MODE = "trade_execution_mode";
const DTE = "dte_lot_mult";
const EXPIRY = "expiry_lots";
const TYPE_ABOVE = 10;   // more lots than this are typed
const TYPE_JUMP = 5;     // and so is a jump of this many times
const MAX_LOTS = 999;    // the server's ceiling (config/live_change.py)
const SENSEX_LOT = 25;   // ── EMBER_F_20270101 ── a Sensex contract's own lot, from the one of 7 Jan 2027 on

const ONE = [["quantity.lots", "Lots"]];
const TSG = [["lots", "Lots"], [EXPIRY, "Expiry day"]];
const LEGS = [["legs.0.lots", "Leg L1"], ["legs.1.lots", "Leg L2"], ["legs.2.lots", "Leg L3"], ["legs.3.lots", "Leg L4"]];
const ADJ = [["adjust.L1.lots", "Adjustment buy L1"], ["adjust.L2.lots", "Adjustment buy L2"]];

/* strategy → its lots fields and their labels. Mirror of backend config/lots_whitelist.py (TC-LCONF-0015 compares them). */
const LOTS = {
  SCALP_V1: ONE, SCALP_V3: ONE, SCALP_V5: ONE, HA_V1: ONE, VET_V1: ONE, BRK_V1: ONE,
  BB_V1: [["lots", "Lots"]], ORB_V1: [["lots", "Lots"]], EMC_V1: [["lots", "Lots"]],
  BB_V3: [["lots", "Lots"]],
  SNX_V1: [["lots", "Lots"]],   // ── SNX_V1_20261228 ──
  BB_V2: [["ce_lots", "CE"], ["pe_lots", "PE"]],
  TSG_V1: TSG, TSG_V2: TSG,
  TMA_V1: [["c1.sell.lots", "Sell leg"], ["c1.buy.lots", "Hedge leg"]],
  TMA_V2: [["s1.main.lots", "Sell leg"], ["s1.hedge.lots", "Hedge leg"]],
  IC_V1: LEGS, IC_V2: [...LEGS, ...ADJ], IC_V4: [...LEGS, ...ADJ],
};

export const isLiveMode = (m) => m === "LIVE" || m === "PAPER_LIVE";
export const modeText = (m) => (m === "PAPER_LIVE" ? "PAPER+LIVE" : String(m || ""));
export const lotsFields = (id) => LOTS[id] || [];   // ── UI_SAY_IT_20261225 ── (TD-356) [path, label]; with read and dteMap below for the "Not saved yet" bar (settings/unsavedRules.js)
export const lotsPaths = (id) => (LOTS[id] || []).map(([p]) => p);

/** Settings with one lots number on every lots field, as Setup saves them; lots null = left alone. */
export const withLots = (id, mode, lots) =>
  ({ [MODE]: mode, ...(lots == null ? {} : Object.fromEntries(lotsPaths(id).map((p) => [p, lots]))) });

/** A nested settings object, or the Fleet Support form's flat {"quantity.lots": "4"}. */
export function read(obj, path) {
  if (obj == null) return undefined;
  if (path in obj) return obj[path];
  return path.split(".").reduce((cur, k) => (cur == null ? undefined : cur[k]), obj);
}

/** The value after the save: what the form does not send stays as it is saved. */
const after = (saved, next, path) => { const v = read(next, path); return v === undefined ? read(saved, path) : v; };

const num = (v) => (v == null || v === "" || Number.isNaN(Number(v)) ? null : Number(v));

/** The days-to-expiry table: {"4": 1.5}, its JSON text, "0:0, 4:1.5" or [[4, 1.5]] → {4: 1.5}. */
export function dteMap(v) {
  let raw = v;
  if (typeof raw === "string") {
    try { raw = JSON.parse(raw); } catch { raw = raw.replace(/;/g, ",").split(",").map((p) => p.split(":")); }
  }
  const out = {};
  for (const [k, m] of Array.isArray(raw) ? raw : Object.entries(raw || {})) {
    if (/^\s*\d+\s*(DTE)?\s*$/i.test(k) && num(m) != null) out[parseInt(k, 10)] = Math.max(0, Number(m));
  }
  return out;
}

/** A day's lots from the base lots and its multiplier, rounded as backtest/engine/dte_lots.py does (half to even). */
export function dayLots(base, mult) {
  if (mult === undefined) return base;
  if (mult <= 0) return 0;
  const x = base * mult;
  const r = Math.round(x);
  return Math.max(1, Math.abs(x % 1) === 0.5 && r % 2 ? r - 1 : r);
}

/** One row per lots number the strategy can trade: {label, from, to, base, sizeWas, size}. from null = not known. */
function rowsOf(id, saved, next, sizeWas, size) {
  const rows = [];
  for (const [path, label] of LOTS[id] || []) {
    const from = num(read(saved, path)), to = num(after(saved, next, path));
    if (path === EXPIRY) rows.push({ label, from: from || rows[0].from, to: to || rows[0].to, base: false });   // 0 = the normal lots
    else rows.push({ label, from, to: to || 0, base: true });
  }
  const was = dteMap(read(saved, DTE)), now = dteMap(after(saved, next, DTE));
  const first = rows[0];
  if (first) {
    for (const d of Object.keys({ ...was, ...now })) {   // whole-number keys: already in ascending order
      rows.push({ label: d === "0" ? "Expiry day" : `${d} session${d === "1" ? "" : "s"} to expiry`, base: false,
        from: first.from == null ? null : dayLots(first.from, was[d]), to: dayLots(first.to, now[d]) });
    }
  }
  const out = rows.map((r) => ({ ...r, sizeWas, size }));
  // ── EMBER_F_20270101 ── (TD-438) Ember trades Sensex on the day Sensex's own contract ends: the lots of an expiry day, in Sensex's units. The switch itself is no raise: that day traded the normal lots, of NIFTY
  if (first && after(saved, next, "lot_size_s") !== undefined && after(saved, next, "sensex_expiry_on") !== false) {
    const units = (cfg) => num(after(saved, cfg, "lot_size_s")) || SENSEX_LOT, off = read(saved, "sensex_expiry_on") === false;
    out.push({ label: "Sensex on its expiry day", base: false, from: first.from == null ? null : off ? first.from : dayLots(first.from, was[0]), to: dayLots(first.to, now[0]), sizeWas: units(saved || next), size: units(next) });
  }
  return out;
}

/** Rows with the same numbers become one line; all nBase legs of a spread together read "Lots, each leg". */
function linesOf(rows, nBase) {
  const by = new Map();
  for (const r of rows) {
    const k = `${r.from}|${r.to}|${r.base}|${r.sizeWas}|${r.size}`;
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(r);
  }
  return [...by.values()].map((g) => ({
    label: g[0].base && g.length === nBase ? (nBase > 1 ? "Lots, each leg" : "Lots") : g.map((r) => r.label).join(", "),
    from: g[0].from, to: g[0].to, sizeWas: g[0].sizeWas, size: g[0].size,
  }));
}

export const turnsLive = (saved, next) => isLiveMode(read(next, MODE)) && !isLiveMode(read(saved, MODE));

/**
 * null = nothing to ask. Otherwise {was, now, turnsLive, lines: [{label, from, to, sizeWas, size}], type, highest}:
 * from / to in lots, sizeWas / size the lot size; type = the number the user must type (null = a normal Confirm),
 * highest = the lines hold different new numbers.
 */
export function liveChange(id, saved, next) {
  const was = read(saved, MODE) || "";
  const now = read(next, MODE) || was;
  if (!isLiveMode(now)) return null;
  const on = !isLiveMode(was);
  const sizeOf = (cfg) => lotSizeOf({ lot_size: after(saved, cfg, "lot_size") || after(saved, cfg, "quantity.lot_size") || after(saved, cfg, "lot_size_n") }, id);   // ── EMBER_F_20270101 ── lot_size_n
  const size = sizeOf(next), sizeWas = saved == null ? size : sizeOf(saved);
  const rows = rowsOf(id, saved, next, sizeWas, size).map((r) => ({ ...r, raised: r.to * r.size > (r.from || 0) * r.sizeWas }));
  const raised = rows.filter((r) => r.raised);
  if (!on && !raised.length) return null;
  // LIVE going on shows every size it can trade; a day that trades the normal lots is not repeated
  const base = rows.find((r) => r.base);
  const same = (r) => !r.base && r.to === base.to && (on || r.from === base.from) && r.size === size && r.sizeWas === sizeWas;
  const shown = (on ? rows.filter((r) => r.to > 0) : raised).filter((r) => !same(r));
  const before = Math.max(1, ...rows.map((r) => r.from || 0));
  const top = Math.max(0, ...shown.map((r) => r.to));
  const jump = saved != null && raised.some((r) => r.to * r.size >= TYPE_JUMP * (r.from || before) * r.sizeWas);
  const needs = jump || top > TYPE_ABOVE;
  return { was, now, turnsLive: on,
    lines: linesOf(shown, rows.filter((r) => r.base).length), type: needs ? top : null, highest: new Set(shown.map((r) => r.to)).size > 1 };
}

const n = (v) => Number(v).toLocaleString("en-IN");

/** "1 → 10 lots (65 → 650 quantity)"; a number that does not change is written once: "10 lots (650 quantity)". */
export function lineText({ from, to, sizeWas, size }) {
  const step = (a, b) => (from == null || a === b ? n(b) : `${n(a)} → ${n(b)}`);
  return `${step(from, to)} lot${to === 1 ? "" : "s"} (${step(from * sizeWas, to * size)} quantity)`;
}

/** "" or why the server would refuse these lots. Only a number that changes is judged: an odd one already saved stays. */
export function lotsProblem(id, saved, next) {
  for (const p of lotsPaths(id)) {
    const v = read(next, p);
    if (v == null || v === read(saved, p)) continue;   // null = not sent
    const x = num(v);
    const zeroOk = p === EXPIRY || p.startsWith("legs.") || p.startsWith("adjust.");   // same as the normal lots / a leg switched off
    if (x === null && zeroOk) continue;
    if (!Number.isInteger(x)) return "Lots must be a whole number.";
    if (x < (zeroOk ? 0 : 1)) return "Lots must be 1 or more.";
    if (x > MAX_LOTS) return `Lots must be ${MAX_LOTS} or fewer.`;
  }
  return "";
}
