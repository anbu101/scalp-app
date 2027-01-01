// frontend/src/pages/backtest/sphinxConfig.js
//
// ── SNX_V1_20261228 ── SNX_V1 "Sphinx" (Sensex weekly options, bought: weekend trade, evening trade, morning
// breakout, range break; TD-390, TD-406). One table of settings feeds the form, the run's chips, the
// queue / compare one-liner and the sweep axes. SNX_DEFAULTS mirrors DEFAULTS in backend/app/backtest/
// snx/backtest_snx_runner.py = FLAT_DEFAULTS of engine/snx_v1/sphinx_core.py + slippage_pct (test_snx_runner.py
// fails when they drift). lot_size is the page's own: 25, where the app takes the contract's (0).
// ── SNX_WEEKEND_20261229 ── the weekend trade and the yesterday rule; morning target 100 %, last signal 12:00

import { count, fmtPct, fmtPrice } from "../../components/kit/format";

export const SNX_DEFAULTS = {
  weekend_on: true, weekend_cap_pct: 0.6, weekend_sell: "09:20", weekend_ema: 50, weekend_gap_days: 2,   // ── SNX_WEEKEND_20261229 ──
  evening_on: true, evening_read: "15:14", evening_move: 0.25, evening_price_check: true, evening_cap_pct: 0.5, evening_sell: "09:16",
  morning_on: true, morning_until: "12:00", bb_len: 20, bb_mult: 2, rsi_len: 14, rsi_high: 70, rsi_low: 30, morning_near: 0.45, morning_quiet: 30,
  morning_stop_pct: 12, morning_target_pct: 100, morning_out: "15:01", morning_cap_pct: 0.875,
  break_on: true, break_from: "09:35", break_until: "13:30", break_lookback: 40, break_gauge: 1.25, break_stop_pct: 25, break_out: "15:11", break_cap_pct: 0.875,
  itm_steps: 10, min_units: 200, max_losing: 2, yesterday_max: 1.2,
  lots: 10, lot_size: 25,   // ── SNX_LOT25_20270101 ── Sensex: 25 units a lot from the contract of 7 January 2027 on, 20 before
  slippage_pct: 0.0025, fill_moment: "open",   // ── LIVE_FILL_20261229 ──
};

const on = (k) => (f) => !!f[k];
// { k: config key, l: label, s: short name for chips / sweeps, h: sweep values, t: help, show: when it matters }
const F = (k, l, s, h, t, x = {}) => ({ k, l, s, h, t, ...x });
const OnOff = (k, l, s, t, x = {}) => F(k, l, s, "on, off", t, { bool: 1, o: [["1", "On"], ["", "Off"]], ...x });
const WKD = { show: on("weekend_on") }, EVE = { show: on("evening_on") }, MOR = { show: on("morning_on") }, BRK = { show: on("break_on") };
export const SNX_SECTIONS = [
  { title: "Weekend trade", fields: [   // ── SNX_WEEKEND_20261229 ──
    OnOff("weekend_on", "Weekend trade", "wkd", "Bought near the close of the last session before a weekend or a holiday, a call when Sensex is above its hourly average and a put when it is below, sold in the next session. Takes the evening trade's place on such a day."),
    F("weekend_cap_pct", "Highest price (% of Sensex)", "wCap", "0.5, 0.6, 0.75", "0.6% of 80,000 is ₹480.", { step: 0.025, ...WKD }),
    F("weekend_sell", "Sell next session at", "wSell", "09:16, 09:20, 09:30", "HH:MM.", { time: 1, ...WKD }),
    F("weekend_ema", "Hourly average (candles)", "wEMA", "30, 50, 70", "The last finished hourly Sensex candle against the average (EMA) of so many closes. Six candles a day, from 09:15.", { min: 2, ...WKD }),
    F("weekend_gap_days", "Next session at least (days away)", "wGap", "2, 3", "Calendar days: Friday to Monday is 3, one holiday in the week is 2.", { min: 2, ...WKD }),
  ] },
  { title: "Evening trade", fields: [
    OnOff("evening_on", "Evening trade", "eve", "Bought near the close when Sensex, NIFTY and BankNifty all moved the same way that day, sold the next morning."),
    F("evening_read", "Read at", "eRead", "15:09, 15:14, 15:19", "HH:MM, 14:45 to 15:20. For the weekend trade and the evening trade: the indexes are read at the close of this minute; it buys in the minute after.", { time: 1, show: (f) => !!f.weekend_on || !!f.evening_on }),   // ── SNX_WEEKEND_20261229 ──
    F("evening_move", "Moved at least (x day range)", "eMove", "0.2, 0.25, 0.3", "The average move of the three indexes since the open, in usual day ranges.", { step: 0.05, ...EVE }),
    OnOff("evening_price_check", "Price check", "eCheck", "No trade when the options are already priced for more of the move than usual.", EVE),
    F("evening_cap_pct", "Highest price (% of Sensex)", "eCap", "0.4, 0.5, 0.625", "0.5% of 80,000 is ₹400.", { step: 0.025, ...EVE }),
    F("evening_sell", "Sell next session at", "eSell", "09:16, 09:20, 09:30", "HH:MM.", { time: 1, ...EVE }),
  ] },
  { title: "Morning breakout", fields: [
    OnOff("morning_on", "Morning breakout", "mor", "A 3, 4, 5 or 6-minute Sensex candle closes outside its Bollinger band and beyond yesterday's R1 or S1, with the RSI stretched."),
    F("morning_until", "Last signal", "mUntil", "11:00, 12:00, 13:30", "HH:MM.", { time: 1, ...MOR }),
    F("bb_len", "Bollinger length", "BB", "15, 20, 30", "Candles in the Bollinger band.", MOR),
    F("bb_mult", "Band width (SD)", "BBk", "1.75, 2, 2.25", "Standard deviations of the band.", { step: 0.05, ...MOR }),
    F("rsi_len", "RSI length", "RSIn", "10, 14, 21", "Candles in the RSI.", MOR),
    F("rsi_high", "RSI above, for a call", "RSIhi", "65, 70, 75", "", MOR),
    F("rsi_low", "RSI under, for a put", "RSIlo", "25, 30, 35", "", MOR),
    F("morning_near", "Level at most away (x day range)", "mNear", "0.35, 0.45, 0.6", "How far R1 or S1 may lie from yesterday's close, in usual day ranges.", { step: 0.05, ...MOR }),
    F("morning_quiet", "Quiet before (min)", "mQuiet", "0, 15, 30, 60", "Only the first such candle after this many quiet minutes counts. 0 = every one.", MOR),
    F("morning_stop_pct", "Stop % under the buy", "mSL", "0, 10, 12, 15", "0 = none.", MOR),
    F("morning_target_pct", "Target % over the buy", "mTP", "0, 75, 100, 125", "0 = none.", MOR),
    F("morning_out", "Sold by", "mOut", "14:30, 15:01", "HH:MM.", { time: 1, ...MOR }),
    F("morning_cap_pct", "Highest price (% of Sensex)", "mCap", "0.625, 0.875, 1", "0.875% of 80,000 is ₹700.", { step: 0.025, ...MOR }),
  ] },
  { title: "Range break", fields: [
    OnOff("break_on", "Range break", "brk", "Sensex leaves its range of the first minutes, or of the last ones, and the three option chains agree."),
    F("break_from", "Signals from", "bFrom", "09:30, 09:35, 09:45", "HH:MM. The day's first range runs from 09:15 to here.", { time: 1, ...BRK }),
    F("break_until", "Last signal", "bUntil", "12:30, 13:30, 14:30", "HH:MM.", { time: 1, ...BRK }),
    F("break_lookback", "Or the range of the last (min)", "bBack", "30, 40, 60", "", { min: 1, ...BRK }),
    F("break_gauge", "Gauge at least", "bGauge", "1, 1.25, 1.5", "The reading of the three option chains: this much up for a call, down for a put. 0 = only the right side of zero.", { step: 0.05, ...BRK }),
    F("break_stop_pct", "Stop % under the buy", "bSL", "0, 20, 25, 30", "0 = none.", BRK),
    F("break_out", "Sold by", "bOut", "14:30, 15:11", "HH:MM.", { time: 1, ...BRK }),
    F("break_cap_pct", "Highest price (% of Sensex)", "bCap", "0.625, 0.875, 1", "0.875% of 80,000 is ₹700.", { step: 0.025, ...BRK }),
  ] },
  { title: "Option, size and limits", fields: [
    F("lots", "Lots", "lots", "1, 5, 10", "", { min: 1 }),
    F("lot_size", "Units per lot", "lot", "", "Sensex has 25 units a lot in every contract that expires from 7 January 2027 on; before, it had 20. 0 = what each contract had.", { noSweep: 1 }),   // ── SNX_LOT25_20270101 ──
    F("itm_steps", "Start strikes in the money", "ITM", "4, 6, 10", "The search starts this many 100-point strikes in the money, 10 at most, and moves outward."),
    F("min_units", "Traded at least (units)", "units", "0, 200, 500", "In the signal minute."),
    F("max_losing", "Stop after losers", "maxL", "0, 1, 2, 3", "The morning breakout and the range break each stop for the day after this many losing trades of their own. 0 = off."),
    F("yesterday_max", "Yesterday rule (x day range)", "yday", "0, 1, 1.2, 1.5", "When Sensex closed yesterday more than this many usual day ranges higher, no puts today; when it closed that much lower, no calls. For the morning breakout and the range break. 0 = off.",
      { step: 0.1, zeroOff: 1, show: (f) => !!f.morning_on || !!f.break_on }),   // ── SNX_WEEKEND_20261229 ──
    F("fill_moment", "Buys and timed sales at", "fill", "open, close", "Which price a buy or a timed sale gets. Live trades within seconds of the signal: that is the open of the next minute. Until 29 December 2026 the backtest took that minute's close.", { o: [["open", "Next open (as live)"], ["close", "Next close (older)"]] }),   // ── LIVE_FILL_20261229 ──
    F("slippage_pct", "Slippage (% of Sensex) per fill", "slip", "0.00125, 0.0025, 0.005", "Taken off the buy and the sell of every trade. 0.0025% of 80,000 is ₹2.", { step: 0.0005 }),
  ] },
];
const FIELDS = SNX_SECTIONS.flatMap((s) => s.fields);
const isNum = (f) => !f.o && !f.time;

// The form IS the config; only the types are settled here. The runner says in words when a value makes no sense.
export function snxConfigOf(form) {
  const c = {};
  for (const [k, d] of Object.entries(SNX_DEFAULTS)) {
    const f = FIELDS.find((x) => x.k === k), v = form?.[k] ?? d;
    c[k] = f && f.bool ? !!v : f && !isNum(f) ? v : Number(v) || 0;
  }
  return c;
}

// ── SNX_WEEKEND_20261229 ── A stored config as it ran: one from before this change has neither the weekend trade nor the yesterday rule.
// ── LIVE_FILL_20261229 ── and one from before that setting was filled at the minute's close
export const snxStored = (c) => ({ ...c, weekend_on: c.weekend_on ?? false, yesterday_max: c.yesterday_max ?? 0, fill_moment: c.fill_moment ?? "close" });

// ── SNX_LOT25_20270101 ── BEGIN (TD-437) the size in words. A run stored before 1 January 2027 has lot_size 0: the lot each contract had
export const snxForCompare = (c) => ({ ...snxStored(c), lot_size: Number(c.lot_size) || "20, 25 from Jan 2027" });
const sizeChip = (c) => { const n = Number(c.lot_size); return n ? `${c.lots} × ${n} units = ${fmtPrice(c.lots * n, 0)}` : `${c.lots} × 20 units, 25 from the contract of 7 January 2027`; };
const sizeWords = (c) => { const n = Number(c.lot_size), lots = count(c.lots, "lot");
  return n ? `Each buys ${lots} of ${n} units${Number(c.lots) === 1 ? "" : ` = ${fmtPrice(c.lots * n, 0)} units`}.` : `Each buys ${lots} of 20 units, 25 from the contract of 7 January 2027.`; };
// ── SNX_LOT25_20270101 ── END

// ── LIVE_FILL_20261229 ── the fill in words
const fillWords = (c) => (c.fill_moment === "close"
  ? "Buys and timed sales get the close of the minute after the signal, as in runs before 29 December 2026; live trades up to a minute earlier."
  : "Buys and timed sales get the open of the minute after the signal, the moment live trades.");
const fillChip = (c) => ["Buys and timed sales", c.fill_moment === "close" ? "next minute's close (older runs)" : "next minute's open (as live)"];

export const isSnxConfig = (c) => !!c && c.evening_move != null && c.break_gauge != null && c.morning_near != null;

const legOn = (c, k) => (c[`${k}_on`] ? "on" : "off");
const exits = (stop, target) => [Number(stop) ? `stop ${stop}%` : "no stop", Number(target) ? `target ${target}%` : ""].filter(Boolean).join(", ");
export function snxSentence(cfg) {
  const c = snxStored(cfg);
  const wkd = c.weekend_on ? `Weekend trade: when the next session is ${c.weekend_gap_days} or more days away (a weekend or a holiday), at ${c.evening_read}, a call when the last finished hourly Sensex candle closed above its ${c.weekend_ema}-candle average, a put when below; sold at ${c.weekend_sell} of the next session. No trade when the evening rule asks for the other side.` : "Weekend trade off.";
  const eve = c.evening_on ? `Evening trade${c.weekend_on ? ", on all other days" : ""}: at ${c.evening_read} Sensex, NIFTY and BankNifty have all moved the same way since the open, ${c.evening_move} usual day ranges or more on average${c.evening_price_check ? ", and the options are not priced for more of it than usual" : ""}; sold at ${c.evening_sell} of the next session.` : "Evening trade off.";
  const mor = c.morning_on ? `Morning breakout: until ${c.morning_until} a 3 to 6-minute Sensex candle closes outside its band (${c.bb_len}, ${c.bb_mult}) and beyond R1 or S1, with RSI over ${c.rsi_high} or under ${c.rsi_low}; ${exits(c.morning_stop_pct, c.morning_target_pct)}, out by ${c.morning_out}.` : "Morning breakout off.";
  const brk = c.break_on ? `Range break: from ${c.break_from} to ${c.break_until} Sensex leaves its first range or that of the last ${c.break_lookback} minutes, and the gauge reads ${c.break_gauge} or more that way; ${exits(c.break_stop_pct)}, out by ${c.break_out}.` : "Range break off.";
  const yday = Number(c.yesterday_max) && (c.morning_on || c.break_on) ? ` Yesterday rule for the morning breakout and the range break: after a close more than ${c.yesterday_max} usual day ranges higher no puts, after one that much lower no calls.` : "";
  return `${wkd} ${eve} ${mor} ${brk}${yday} One trade at a time. ${sizeWords(c)} ${fillWords(c)}`;
}

// The chips above a run's results: what differs from the defaults, then the size.
const valueOf = (f, v) => (f.zeroOff && !Number(v) ? "off" : String(v));   // ── SNX_WEEKEND_20261229 ──
export function snxDescribe(cfg) {
  const c = snxStored(cfg), out = [["Trades", `weekend ${legOn(c, "weekend")} · evening ${legOn(c, "evening")} · morning ${legOn(c, "morning")} · range break ${legOn(c, "break")}`]];
  for (const f of FIELDS) {
    if (["weekend_on", "evening_on", "morning_on", "break_on", "lots", "lot_size", "slippage_pct", "fill_moment"].includes(f.k) || (f.show && !f.show(c))) continue;
    if (String(c[f.k] ?? "") !== String(SNX_DEFAULTS[f.k])) out.push([f.l, f.o ? (f.o.find(([v]) => !!v === !!c[f.k]) || [])[1] ?? String(c[f.k]) : valueOf(f, c[f.k])]);
  }
  out.push(fillChip(c), ["Slippage", `${fmtPct(c.slippage_pct, { dp: 4 })} of Sensex per fill`], ["Lots", sizeChip(c)]);
  return out;
}

// Queue / Compare one-liner: "Edition 1" when nothing differs, else what does.
export function snxParamSummary(cfg) {
  if (!cfg) return "—";
  const c = snxStored(cfg), p = [], lot = Number(c.lot_size);
  for (const f of FIELDS) {
    if (f.noSweep || f.k === "fill_moment" || (f.show && !f.show(c)) || String(c[f.k] ?? "") === String(SNX_DEFAULTS[f.k])) continue;
    p.push(f.bool ? `${f.s} ${c[f.k] ? "on" : "off"}` : `${f.s} ${valueOf(f, c[f.k])}`);
  }
  return (p.length ? p.join(" · ") : "Edition 1 (study defaults)") + (c.fill_moment === "close" ? " · fill close" : "")
    + (lot === SNX_DEFAULTS.lot_size ? "" : ` · ${lot ? `${lot} a lot` : "20 a lot, 25 from Jan 2027"}`);   // ── SNX_LOT25_20270101 ──
}

// Every setting but the lot size can be swept.
export const SNX_AXES = FIELDS.filter((f) => !f.noSweep).map((f) => ({
  key: `snx_${f.k}`, label: `Sphinx: ${f.l}`, strategies: ["SNX_V1"], hint: f.h,
  parse: (tok) => {
    const t = tok.trim();
    if (f.bool) return /^(on|off)$/i.test(t) ? { v: /^on$/i.test(t) } : { err: `"${t}" must be on or off` };
    if (f.o) return f.o.some(([id]) => id === t.toLowerCase()) ? { v: t.toLowerCase() } : { err: `"${t}" must be ${f.o.map(([id]) => id).join(" or ")}` };   // ── LIVE_FILL_20261229 ──
    if (f.time) return /^\d{1,2}:\d{2}$/.test(t) ? { v: t } : { err: `"${t}" must be HH:MM` };
    return t !== "" && Number.isFinite(Number(t)) ? { v: Number(t) } : { err: `"${t}" is not a number` };
  },
  apply: (c, v) => { c[f.k] = v; },
  fmt: (v) => (f.bool ? `${f.s} ${v ? "on" : "off"}` : `${f.s} ${valueOf(f, v)}`),
}));

// ── results by kind of trade (weekend, evening, morning, range break) and by year, from the trades themselves ──
const LEG = { "Weekend trade": "Weekend trades" /* ── SNX_WEEKEND_20261229 ── */, "Evening trade": "Evening trades", "Morning breakout": "Morning breakouts", "Range break": "Range breaks" };
export const snxLegOf = (t) => {
  const m = /^(Weekend trade|Evening trade|Morning breakout|Range break) · /.exec(t?.condition || "");
  return m ? LEG[m[1]] : null;
};
// ── BOUGHT_DAY_20261229 ── a trade counts in the year it was bought (the signal's day); the falls stay in order of sale
const yearOf = (t) => String(new Date((Number(t.entry_ts) + 19800) * 1000).getUTCFullYear());
function rows(trades, keyOf, order) {
  const by = {}, all = { key: "All", trades: 0, wins: 0, net: 0, dd: 0, worst: 0 };
  const list = (trades || []).filter((t) => keyOf(t) !== null).sort((a, b) => a.exit_ts - b.exit_ts || a.entry_ts - b.entry_ts);
  const peak = {};
  for (const t of list) {
    const k = keyOf(t), n = Number(t.net_pnl) || 0;
    const r = by[k] || (by[k] = { key: k, trades: 0, wins: 0, net: 0, dd: 0, worst: 0 });
    for (const x of [r, all]) {
      x.trades += 1; x.wins += n > 0; x.net += n; x.worst = Math.min(x.worst, n);
      peak[x.key] = Math.max(peak[x.key] || 0, x.net); x.dd = Math.max(x.dd, peak[x.key] - x.net);
    }
  }
  const out = Object.values(by).sort((a, b) => (order ? order.indexOf(a.key) - order.indexOf(b.key) : a.key.localeCompare(b.key)));
  return out.length ? [...out, all] : [];
}
export const snxByLeg = (trades) => rows(trades, snxLegOf, Object.values(LEG));
export const snxByYear = (trades) => rows(trades, (t) => (snxLegOf(t) ? yearOf(t) : null));
