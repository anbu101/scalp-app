// frontend/src/pages/backtest/emberConfig.js
//
// ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: weekly options, bought one at a time; NIFTY's, and Sensex's on the day its own weekly
// contract expires. One table of settings feeds the form, the run's chips, the line in Queue and Compare Runs and the sweeps. EMBER_DEFAULTS are
// the DEFAULTS of backend/app/backtest/emc/ember_runner.py with the units of a lot filled in (test_ember_config.mjs fails when they drift).
// A run of the older rules (Edition E: the crosses of the averages) keeps its own words: describeConfig in Backtest.jsx, emcParamSummary in paramFormat.js.

import { count, fmtMoney, fmtPrice } from "../../components/kit/format";
import { rows, yearOf } from "./beaconConfig";
import { dteMultChip, parseDteLotMult } from "./dteLots";

export const EMBER_DEFAULTS = {
  edition: "F", sensex_expiry_on: true, pause_on: true, trend_on: true, turn_on: true, trap_on: true, morning_on: true,
  lots: 10, lot_size_n: 65, lot_size_s: 25, dte_lot_mult: "",          // DTE × lots as it is typed; emberConfigOf reads it
  quiet_in: 2, quiet_out: 0.6, loud_in: 0.3, stop_pct: 30, target_pct: 100, index_stop: 0.3, cap_pct: 0.9, risk_per_lot: 3000,
  itm_steps: 10, otm_steps: 10, min_units_n: 650, min_units_s: 200, put_left: 2, last_signal: "13:00", out: "15:01", max_losing: 2,
  slippage_n: 0.25, slippage_s: 2,
};

const on = (...ks) => ({ show: (f) => ks.some((k) => f[k]) });
// { k: config key, l: label, s: short name for the line and the sweeps, h: sweep values, t: help, show: when it matters, zero: what 0 means (long, short) }
const F = (k, l, s, h, t, x = {}) => ({ k, l, s, h, t, ...x });
const OnOff = (k, l, s, t) => F(k, l, s, "on, off", t, { bool: 1, o: [["1", "On"], ["", "Off"]] });
const SENSEX = on("sensex_expiry_on"), OWN = ["the contract's own", "own"];
export const EMBER_SECTIONS = [
  { title: "Size", note: "DTE counts the sessions left to the expiry of the contract that is traded that day: 0 is its expiry day, 1 the session before. A day on Sensex is Sensex's own expiry day, so it counts as 0. "
      + "Example: 0:2, 3:0 trades twice the lots on expiry days and nothing with 3 sessions left.", fields: [
    F("lots", "Lots", "lots", "1, 5, 10", "The same number for NIFTY and for Sensex.", { min: 1 }),
    F("lot_size_n", "NIFTY units per lot", "NIFTY lot", "", "0 = 65 units, today's lot, in every year of the run. The dearest option that is bought follows from the units of a lot.", { noSweep: 1, zero: OWN }),
    F("lot_size_s", "Sensex units per lot", "Sensex lot", "", "0 = 20 units, and 25 from the contract that expires on 7 January 2027. The dearest option that is bought follows from the units of a lot: ₹500 at 20 units, ₹400 at 25.",
      { noSweep: 1, zero: OWN, ...SENSEX }),
    F("dte_lot_mult", "DTE × lots (0 = skip)", "", "", "Sessions left : times the lots, rounded to whole lots, at least one. 0 = no trades on such a day; a number that is not named trades the lots above. Blank = off.", { noSweep: 1, text: 1, ph: "e.g. 0:0, 5:2" }),
  ] },
  { title: "Sensex on its expiry day", fields: [
    OnOff("sensex_expiry_on", "Trade Sensex that day", "Sensex", "The day Sensex's weekly contract expires is traded on Sensex instead of NIFTY, with pause, trend and morning put only. If NIFTY's contract expires that day too, NIFTY is traded."),
  ] },
  { title: "Ways in", fields: [
    OnOff("pause_on", "Pause", "pause", "Calls are unusually cheap against puts and the index has not run yet: it buys a call. The other way round a put. Once a day each side."),
    OnOff("trend_on", "Trend", "trend", "The 5-minute averages point up, the crowd leans to puts and calls are not dear: it buys a call. The other way round a put."),
    OnOff("turn_on", "Turn", "turn", "A washed-out morning turns up, or everybody has paid for puts and the index makes a new high: it buys a call. The other way round a put."),
    OnOff("trap_on", "Trap", "trap", "Puts only: a gap down is bought back, a level does not hold, or a high at R1 is sold. Out after 90 minutes."),
    OnOff("morning_on", "Morning put", "morning", "Only on expiry day, between 09:19 and 09:34, after a calm day: it buys a put."),
  ] },
  { title: "Rules", note: "For testing other numbers. Paper and live always trade the standard ones.", fields: [
    F("quiet_in", "Pause: reading over", "qIn", "1.5, 2, 2.5", "How much cheaper than usual the calls are against the puts (for a put: how much dearer), measured in usual swings of the last sessions.", { step: 0.1, ...on("pause_on") }),
    F("quiet_out", "Pause: sold under", "qOut", "0, 0.6, 1", "The same reading: the option is sold when it has come back under this.", { step: 0.1, ...on("pause_on") }),
    F("loud_in", "Trend: crowd at least", "crowd", "0, 0.3, 0.6", "How far the crowd leans to puts (for a put: to calls), from the money traded, the open interest and the premium of the future. 0 = only the right side.", { step: 0.1, ...on("trend_on") }),
    F("index_stop", "Index stop (x day range)", "iSL", "0.2, 0.3, 0.4", "Pause and trend: sold when the index has gone this far against the option. A usual day range is the average of the last 14 sessions. 0 = none.", { step: 0.05, zero: ["none", "none"], ...on("pause_on", "trend_on") }),
    F("target_pct", "Target % over the buy", "TP", "0, 75, 100, 150", "Turn and morning put only. 0 = none.", { zero: ["none", "none"], ...on("turn_on", "morning_on") }),
    F("stop_pct", "Stop % under the buy", "SL", "20, 25, 30, 40", "Every way in. The dearest option that is bought follows from it.", { min: 1 }),
    F("cap_pct", "Highest price (% of the index)", "cap", "0.6, 0.9, 1.2", "0.9% of 25,000 is ₹225.", { step: 0.05 }),
    F("risk_per_lot", "Loss at the stop (₹ per lot)", "risk", "2000, 3000, 4000", "An option may cost only so much that its stop loses this much on one lot. The lower of the two price limits counts.", { step: 100 }),
    F("itm_steps", "Start strikes in the money", "ITM", "4, 7, 10", "The search starts this many strikes in the money, 10 at most, and moves outward to the first option within the price limits."),
    F("otm_steps", "End strikes out of the money", "OTM", "4, 7, 10", "The search ends this many strikes out of the money, 10 at most."),
    F("min_units_n", "NIFTY: traded at least (units)", "unitsN", "0, 650, 1300", "In the signal minute."),
    F("min_units_s", "Sensex: traded at least (units)", "unitsS", "0, 200, 500", "In the signal minute.", SENSEX),
    F("put_left", "Puts: sessions left at most", "putDTE", "0, 1, 2, 4", "No put is bought with more sessions left to the expiry. Calls are bought on every day."),
    F("last_signal", "Last signal", "last", "11:30, 13:00, 14:00", "HH:MM.", { time: 1 }),
    F("out", "Sold by", "out", "14:30, 15:01, 15:11", "HH:MM. The trap has its own clock, 90 minutes.", { time: 1 }),
    F("max_losing", "Stop after losers", "maxL", "1, 2, 3", "The day ends after this many losing trades, all ways in together.", { min: 1 }),
  ] },
  { title: "Costs", note: "Charges come on top, by the app's own charge model: NSE's rates for NIFTY options, BSE's for Sensex options.", fields: [
    F("slippage_n", "NIFTY slippage ₹ per fill", "slipN", "0.25, 0.5, 1", "Taken off the buy and the sell of every NIFTY trade, a unit.", { step: 0.05 }),
    F("slippage_s", "Sensex slippage ₹ per fill", "slipS", "1, 2, 4", "Taken off the buy and the sell of every Sensex trade, a unit.", { step: 0.25, ...SENSEX }),
  ] },
];
const FIELDS = EMBER_SECTIONS.flatMap((s) => s.fields), WAYS = FIELDS.filter((f) => f.bool && f.k !== "sensex_expiry_on");
const shows = (f, c) => !f.show || f.show(c);
const differs = (f, c) => String(c[f.k] ?? EMBER_DEFAULTS[f.k]) !== String(EMBER_DEFAULTS[f.k]);
const said = (f, v, short = 0) => (f.zero && !Number(v) ? f.zero[short] : String(v ?? ""));

// The form IS the config; only the types are settled here. A number that is missing goes as null, never as 0, and the runner refuses it in words;
// one that is not shown has its standard value.
export function emberConfigOf(form) {
  const c = { edition: EMBER_DEFAULTS.edition };
  for (const f of FIELDS) {
    const v = form?.[f.k] ?? EMBER_DEFAULTS[f.k];
    c[f.k] = f.bool ? !!v : f.text ? parseDteLotMult(v) : f.time ? v : String(v).trim() === "" ? (shows(f, form) ? null : EMBER_DEFAULTS[f.k]) : Number(v) || 0;
  }
  return c;
}

export const isEmberConfig = (c) => c?.edition === EMBER_DEFAULTS.edition;
/** Edition E and before: no edition in it; no other Backtest config carries these two. The backend tells them apart in backtest_emc_runner.older_rules. */
export const isOldEmberConfig = (c) => !!c && c.edition == null && c.sel_prem_min != null && c.ema_slow != null;
/** Which runs are held against each other in Compare Runs: those of one strategy. Ember's two sets of rules are two. */
export const runGroup = (r) => (isEmberConfig(r?.config) ? `${r.strategy_id} ${EMBER_DEFAULTS.edition}` : r?.strategy_id);

/** the ways in that are on, "pause, trend and trap"; "" when none is */
export const emberWaysOn = (c) => WAYS.filter((f) => c[f.k]).map((f) => f.l.toLowerCase()).join(", ").replace(/, ([^,]*)$/, " and $1");

export function emberSentence(c) {
  const empty = FIELDS.filter((f) => !f.text && (c[f.k] === null || c[f.k] === ""));
  if (empty.length) return `Fill in: ${empty.map((f) => f.l).join(", ")}.`;
  const S = c.sensex_expiry_on, ends = Number(c.index_stop) ? ` or the index has gone ${c.index_stop} usual day ranges against it` : "", target = Number(c.target_pct) ? `target ${c.target_pct}%` : "no target";
  const lotsOf = { n: [Number(c.lot_size_n) || 65], s: Number(c.lot_size_s) ? [Number(c.lot_size_s)] : [20, 25] };                     // 0 = the contract's own
  const each = (k, fn) => lotsOf[k].map(fn).join(" or "), units = (lot) => fmtPrice(c.lots * lot, 0);
  const dearest = (lot) => fmtMoney(Math.floor((c.risk_per_lot / ((c.stop_pct / 100) * lot)) * 20 + 1e-6) / 20, { sign: false, dp: 2 });   // option prices go in steps of 0.05
  const dte = Object.entries(c.dte_lot_mult || {}).map(([k, m]) => `${k} ${Number(m) ? `× ${m}` : "no trades"}`).join(", ");
  const say = {
    pause_on: `buys when the reading is over ${c.quiet_in} (a put when it is as far under 0), sells when it is back under ${c.quiet_out}${ends}`,
    trend_on: `buys when the crowd leans the other way by ${c.loud_in} or more, sells when the averages cross back${ends}`,
    turn_on: target, trap_on: "sold after 90 minutes, or when the index has gone 0.4 usual day ranges with it or 0.2 against it", morning_on: target,
  };
  return [
    S ? "Buys NIFTY weekly options, and Sensex's on the day its own weekly contract expires (pause, trend and morning put only)." : "Buys NIFTY weekly options every day.",
    `${count(c.lots, "lot")}: ${each("n", units)} units of NIFTY${S ? `, ${each("s", units)} of Sensex` : ""}.`,
    dte && `By sessions left to the expiry: ${dte}, the others as they are.`,
    ...WAYS.map((f) => (c[f.k] ? `${f.l}: ${say[f.k]}.` : `${f.l} off.`)),
    `Every option has a stop ${c.stop_pct}% under its buying price and is sold by ${c.out}.`,
    Number(c.stop_pct) > 0 && `The dearest option at the signal costs ${each("n", dearest)} on NIFTY${S ? `, ${each("s", dearest)} on Sensex` : ""}, and never more than ${c.cap_pct}% of the index: so its stop loses about ${fmtMoney(c.risk_per_lot, { sign: false })} a lot, before costs.`,
    `Puts only with at most ${count(c.put_left, "session")} left to the expiry.`,
    `Last signal ${c.last_signal}; ${count(c.max_losing, "losing trade")} ${Number(c.max_losing) === 1 ? "ends" : "end"} the day. One trade at a time.`,
    "Buys and timed sales get the open of the minute after the signal, the moment live trades.",
  ].filter(Boolean).join(" ");
}

// The chips above a run's results: the ways in and the index, what differs from the standard settings, then costs and size.
const OWN_CHIP = ["lots", "dte_lot_mult", "slippage_n", "slippage_s"];
export function emberDescribe(c) {
  const rs = (v) => fmtMoney(v, { sign: false, dp: 2 }), dte = dteMultChip(c);
  return [
    ["Edition", c.edition], ["Ways in", WAYS.filter((f) => c[f.k]).map((f) => f.l.toLowerCase()).join(" · ")], ["Sensex on its expiry day", c.sensex_expiry_on ? "on" : "off"],
    ...FIELDS.filter((f) => !f.bool && !OWN_CHIP.includes(f.k) && shows(f, c) && differs(f, c)).map((f) => [f.l, said(f, c[f.k])]),
    ["Slippage", `${rs(c.slippage_n)} a fill on NIFTY${c.sensex_expiry_on ? `, ${rs(c.slippage_s)} on Sensex` : ""}`], ["Lots", String(c.lots)],
    ...(dte ? [["DTE lots", dte]] : []),
  ];
}

// Queue / Compare one-liner: "Edition F" when nothing differs, else what does.
export function emberParamSummary(c) {
  if (!c) return "—";
  const p = FIELDS.filter((f) => !f.text && shows(f, c) && differs(f, c)).map((f) => `${f.s} ${f.bool ? (c[f.k] ? "on" : "off") : said(f, c[f.k], 1)}`), dte = dteMultChip(c);
  if (dte) p.push(dte);
  return p.length ? [`Edition ${c.edition}`, ...p].join(" · ") : `Edition ${c.edition} (standard settings)`;
}

// Every setting but the units of a lot can be swept; DTE × lots has an axis in SweepBuilder.jsx that Timberwolf uses too.
export const EMBER_AXES = FIELDS.filter((f) => !f.noSweep).map((f) => ({
  key: `ember_${f.k}`, label: `Ember: ${f.l}`, strategies: ["EMC_V1"], hint: f.h,
  parse: (tok) => {
    const t = tok.trim();
    if (f.bool) return /^(on|off)$/i.test(t) ? { v: /^on$/i.test(t) } : { err: `"${t}" must be on or off` };
    if (f.time) return /^\d{1,2}:\d{2}$/.test(t) ? { v: t } : { err: `"${t}" must be HH:MM` };
    return t !== "" && Number.isFinite(Number(t)) ? { v: Number(t) } : { err: `"${t}" is not a number` };
  },
  apply: (c, v) => { c[f.k] = v; },
  fmt: (v) => `${f.s} ${f.bool ? (v ? "on" : "off") : said(f, v, 1)}`,
}));

// ── results by way in, by index, by sessions left and by year, from the trades themselves: a stored trade keeps its symbol and the runner's words ──
export const emberWayOf = (t) => (/^(Pause|Trend|Turn|Trap|Morning put) · /.exec(t?.condition || "") || [])[1] || null;
export const emberIndexOf = (t) => (/SENSEX/i.test(t?.tradingsymbol || "") ? "Sensex" : "NIFTY");
/** sessions left to the expiry on the day it was bought, as the runner counted them; without its words the page's own count */
export function emberLeftOf(t) {
  const m = / · (?:expiry day|(\d+) sessions? left)(?= \| |$)/.exec(t?.condition || "");
  return m ? Number(m[1] || 0) : t?.dte ?? null;
}
const leftKey = (t) => { const n = emberLeftOf(t); return n === null ? null : n === 0 ? "0 (expiry day)" : String(n); };
export const emberByWay = (trades) => rows(trades, emberWayOf, WAYS.map((f) => f.l));
export const emberByIndex = (trades) => rows(trades, emberIndexOf, ["NIFTY", "Sensex"]);
export const emberByLeft = (trades) => rows(trades, leftKey);
export const emberByYear = (trades) => rows(trades, yearOf);
