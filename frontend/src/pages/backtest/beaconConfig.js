// frontend/src/pages/backtest/beaconConfig.js
//
// ── BB3_BACKTEST_20261226 ── BB_V3 "Beacon" (BankNifty monthly options bought on BankNifty index
// signals, BB3 study candidate L, TD-370). One table of settings feeds the form, the run's chips, the
// queue / compare one-liner and the sweep axes. BB3_DEFAULTS mirrors DEFAULTS in backend/app/backtest/
// bb3/backtest_bb3_runner.py (test_bb3_runner.py fails when they drift).

import { fmtMoney } from "../../components/kit/format";

export const BB3_DEFAULTS = {
  candle_min: 2, bb_len: 20, rsi_len: 14, max_signals: 10,
  call_on: true, call_bb_k: 1.5, call_rsi: 70, call_st_len: 7, call_st_mult: 2,
  call_from: "09:15", call_until: "15:10", call_cap: 800, call_stop_pct: 15, call_max_losing: 2,
  put_on: true, put_bb_k: 2, put_rsi: 25, put_st_len: 10, put_st_mult: 2,
  put_from: "09:15", put_until: "12:30", put_cap: 800, put_stop_pct: 10, put_max_losing: 0,
  put_gap_filter: true, put_gap_max: 0,
  put_slow_arm_pct: 20, put_slow_min: 10, put_slow_st_len: 10, put_slow_st_mult: 3,
  guard_on: true, guard_from: "10:00", guard_until: "11:15",
  weekend_on: true, weekend_up: 0.4, weekend_quiet: 0.2, weekend_cap: 500, weekend_gap_days: 2,
  weekend_buy: "15:21", weekend_sell: "09:20",
  itm_steps: 10, min_volume: 300,
  eod_square_off: "15:20",
  lots: 10, lot_size: 0,
  slippage_rs: 2, fill_moment: "open",   // ── LIVE_FILL_20261229 ──
};

const on = (k) => (f) => !!f[k];
// { k: config key, l: label, s: short name for chips / sweeps, h: sweep values, t: help, show: when it matters }
const F = (k, l, s, h, t, x = {}) => ({ k, l, s, h, t, ...x });
const OnOff = (k, l, s, t) => F(k, l, s, "on, off", t, { bool: 1, o: [["1", "On"], ["", "Off"]] });
export const BB3_SECTIONS = [
  { title: "Candles", fields: [
    F("candle_min", "Candle (min)", "c", "1, 2, 3, 5", "The BankNifty index candle the calls and puts watch."),
    F("bb_len", "Bollinger length", "BB", "15, 20, 30", "Candles in the Bollinger band."),
    F("rsi_len", "RSI length", "RSIn", "10, 14, 21", "Candles in the RSI."),
    F("max_signals", "Signals a day", "sig/d", "5, 10, 20", "Per side, watched ones included."),
  ] },
  { title: "Calls", fields: [
    OnOff("call_on", "Calls", "calls", "A candle closes above the upper band, above yesterday's R1, with the RSI above the level."),
    F("call_bb_k", "Band width (SD)", "cBBk", "1.25, 1.5, 2", "Standard deviations of the upper band.", { step: 0.05, show: on("call_on") }),
    F("call_rsi", "RSI above", "cRSI", "65, 70, 75", "", { show: on("call_on") }),
    F("call_st_len", "Exit SuperTrend length", "cSTn", "5, 7, 10", "Out when a candle closes under it.", { show: on("call_on") }),
    F("call_st_mult", "Exit SuperTrend multiplier", "cSTx", "1.5, 2, 3", "", { step: 0.25, show: on("call_on") }),
    F("call_from", "Entries from", "cFrom", "09:15, 09:30", "HH:MM.", { time: 1, show: on("call_on") }),
    F("call_until", "Last entry", "cUntil", "14:30, 15:10", "HH:MM.", { time: 1, show: on("call_on") }),
    F("call_cap", "Highest price ₹", "c₹", "600, 800, 1000", "The first strike from deep in the money outward that costs at most this.", { show: on("call_on") }),
    F("call_stop_pct", "Stop % under the buy", "cSL", "0, 10, 15, 20", "A resting stop on the option. 0 = none.", { show: on("call_on") }),
    F("call_max_losing", "Stop after losers", "cL", "0, 1, 2, 3", "No more calls that day after this many losing calls. 0 = off.", { show: on("call_on") }),
  ] },
  { title: "Puts", fields: [
    OnOff("put_on", "Puts", "puts", "A candle closes under the lower band, under yesterday's S1, with the RSI under the level."),
    F("put_bb_k", "Band width (SD)", "pBBk", "1.5, 2, 2.5", "Standard deviations of the lower band.", { step: 0.05, show: on("put_on") }),
    F("put_rsi", "RSI under", "pRSI", "20, 25, 30", "", { show: on("put_on") }),
    F("put_st_len", "Exit SuperTrend length", "pSTn", "7, 10, 14", "Out when a candle closes above it.", { show: on("put_on") }),
    F("put_st_mult", "Exit SuperTrend multiplier", "pSTx", "1.5, 2, 3", "", { step: 0.25, show: on("put_on") }),
    F("put_from", "Entries from", "pFrom", "09:15, 09:30", "HH:MM.", { time: 1, show: on("put_on") }),
    F("put_until", "Last entry", "pUntil", "12:00, 12:30, 15:10", "HH:MM.", { time: 1, show: on("put_on") }),
    F("put_cap", "Highest price ₹", "p₹", "600, 800, 1000", "", { show: on("put_on") }),
    F("put_stop_pct", "Stop % under the buy", "pSL", "0, 10, 15", "0 = none.", { show: on("put_on") }),
    F("put_max_losing", "Stop after losers", "pL", "0, 1, 2", "0 = off.", { show: on("put_on") }),
    F("put_gap_filter", "Only on a day that opened", "gap", "on, off", "", { bool: 1, o: [["1", "At or under the gap limit"], ["", "Any day"]], show: on("put_on") }),
    F("put_gap_max", "Gap limit (x day range)", "gapX", "-0.2, 0, 0.2", "Today's open minus yesterday's close, in usual day ranges. 0 = at or under yesterday's close.", { step: 0.05, min: -5, show: (f) => f.put_on && f.put_gap_filter }),
    F("put_slow_arm_pct", "Slow exit after a gain of %", "slow%", "0, 15, 20, 30", "Once the put has closed this far above its buy, it waits for a longer candle to turn. 0 = off.", { show: on("put_on") }),
    F("put_slow_min", "Slow exit candle (min)", "slowC", "5, 10, 15", "", { show: (f) => f.put_on && Number(f.put_slow_arm_pct) > 0 }),
    F("put_slow_st_len", "Slow exit SuperTrend length", "slowN", "7, 10, 14", "", { show: (f) => f.put_on && Number(f.put_slow_arm_pct) > 0 }),
    F("put_slow_st_mult", "Slow exit SuperTrend multiplier", "slowX", "2, 3, 4", "", { step: 0.25, show: (f) => f.put_on && Number(f.put_slow_arm_pct) > 0 }),
  ] },
  { title: "Watch-only window", fields: [
    OnOff("guard_on", "Watch only", "watch", "A signal in this window is watched, not traded, and its side takes no new signal until it ends."),
    F("guard_from", "After", "wFrom", "09:45, 10:00", "HH:MM.", { time: 1, show: on("guard_on") }),
    F("guard_until", "Up to", "wUntil", "11:00, 11:15, 11:30", "HH:MM.", { time: 1, show: on("guard_on") }),
  ] },
  { title: "Weekend call", fields: [
    OnOff("weekend_on", "Weekend call", "wkd", "On the last session before a break, a call bought near the close and sold the next morning."),
    F("weekend_up", "Up since the open (x day range)", "wUp", "0.3, 0.4, 0.6", "At the square-off, in usual day ranges.", { step: 0.05, show: on("weekend_on") }),
    F("weekend_quiet", "Last hour rose at most (x)", "wQuiet", "0.1, 0.2, 0.3", "", { step: 0.05, show: on("weekend_on") }),
    F("weekend_cap", "Highest price ₹", "w₹", "300, 500, 800", "", { show: on("weekend_on") }),
    F("weekend_gap_days", "Break of at least (days)", "wGap", "2, 3", "Calendar days to the next session. 2 = a weekend or a holiday.", { min: 1, show: on("weekend_on") }),
    F("weekend_buy", "Buy at", "wBuy", "15:21, 15:25", "HH:MM, after the square-off.", { time: 1, show: on("weekend_on") }),
    F("weekend_sell", "Sell next session at", "wSell", "09:16, 09:20, 09:30", "HH:MM.", { time: 1, show: on("weekend_on") }),
  ] },
  { title: "Option and size", fields: [
    F("itm_steps", "Start strikes in the money", "ITM", "4, 6, 10", "The search starts this many 100-point strikes in the money and moves outward.", { min: 0 }),
    F("min_volume", "Traded at least (units)", "vol", "0, 300, 1000", "In the signal minute."),
    F("eod_square_off", "Square-off", "sq", "15:15, 15:20", "HH:MM. Calls and puts close here.", { time: 1 }),
    F("fill_moment", "Buys and timed sales at", "fill", "open, close", "Which price a buy or a timed sale gets. Live trades within seconds of the signal: that is the open of the next minute. Until 29 December 2026 the backtest took that minute's close.", { o: [["open", "Next open (as live)"], ["close", "Next close (older)"]] }),   // ── LIVE_FILL_20261229 ──
    F("slippage_rs", "Slippage ₹ per fill", "slip", "0.5, 1, 2", "Taken off the buy and the sell of every trade.", { step: 0.25 }),
    F("lots", "Lots", "lots", "1, 5, 10", "", { min: 1 }),
    F("lot_size", "Lot size (0 = 30)", "lot", "", "Units per lot. 0 = BankNifty's 30.", { noSweep: 1 }),
  ] },
];
const FIELDS = BB3_SECTIONS.flatMap((s) => s.fields);
const isNum = (f) => !f.o && !f.time;

// The form IS the config; only the types are settled here. The runner says in words when a value makes no sense.
export function bb3ConfigOf(form) {
  const c = {};
  for (const [k, d] of Object.entries(BB3_DEFAULTS)) {
    const f = FIELDS.find((x) => x.k === k), v = form?.[k] ?? d;
    c[k] = f && f.bool ? !!v : f && !isNum(f) ? v : Number(v) || 0;
  }
  return c;
}

export const isBb3Config = (c) => !!c && c.call_bb_k != null && c.put_bb_k != null && c.weekend_up != null;

// ── LIVE_FILL_20261229 ── A stored config as it ran: one from before the setting was filled at the minute's close.
export const bb3Stored = (c) => ({ ...c, fill_moment: c.fill_moment ?? "close" });

// ── LIVE_FILL_20261229 ── the fill in words
const fillWords = (c) => (c.fill_moment === "close"
  ? "Buys and timed sales get the close of the minute after the signal, as in runs before 29 December 2026; live trades up to a minute earlier."
  : "Buys and timed sales get the open of the minute after the signal, the moment live trades.");
const fillChip = (c) => ["Buys and timed sales", c.fill_moment === "close" ? "next minute's close (older runs)" : "next minute's open (as live)"];

const legOn = (c, p) => (c[`${p}_on`] ? "on" : "off");
export function bb3Sentence(cfg) {
  const c = bb3Stored(cfg);
  const calls = c.call_on ? `Calls: a ${c.candle_min}-minute candle closes above the Bollinger band (${c.bb_len}, ${c.call_bb_k}) and R1 with RSI above ${c.call_rsi}, ${c.call_from} to ${c.call_until}; out under SuperTrend (${c.call_st_len}, ${c.call_st_mult})${Number(c.call_stop_pct) ? `, stop ${c.call_stop_pct}%` : ""}.` : "Calls off.";
  const puts = c.put_on ? `Puts: the mirror under S1 with RSI under ${c.put_rsi}, ${c.put_from} to ${c.put_until}${c.put_gap_filter ? ", on a day that opened at or under the gap limit" : ""}${Number(c.put_slow_arm_pct) ? `; after a ${c.put_slow_arm_pct}% gain out on a ${c.put_slow_min}-minute SuperTrend (${c.put_slow_st_len}, ${c.put_slow_st_mult})` : ""}${Number(c.put_stop_pct) ? `, stop ${c.put_stop_pct}%` : ""}.` : "Puts off.";
  const watch = c.guard_on ? ` Signals after ${c.guard_from} up to ${c.guard_until} are watched, not traded.` : "";
  const wk = c.weekend_on ? ` Weekend call bought at ${c.weekend_buy}, sold ${c.weekend_sell} next session.` : "";
  return `${calls} ${puts}${watch}${wk} One trade at a time; calls and puts close by ${c.eod_square_off}. ${fillWords(c)}`;
}

// The chips above a run's results: what differs from the defaults, then the size.
export function bb3Describe(cfg) {
  const c = bb3Stored(cfg), out = [["Legs", `calls ${legOn(c, "call")} · puts ${legOn(c, "put")} · weekend ${legOn(c, "weekend")}`]];
  for (const f of FIELDS) {
    if (/_on$/.test(f.k) || f.k === "lots" || f.k === "slippage_rs" || f.k === "fill_moment" || (f.show && !f.show(c))) continue;
    if (String(c[f.k] ?? "") !== String(BB3_DEFAULTS[f.k])) out.push([f.l, f.o ? (f.o.find(([v]) => !!v === !!c[f.k]) || [])[1] ?? String(c[f.k]) : String(c[f.k])]);
  }
  out.push(fillChip(c), ["Slippage", `${fmtMoney(c.slippage_rs, { sign: false, dp: 2 })} per fill`], ["Lots", String(c.lots)]);
  return out;
}

// Queue / Compare one-liner: "the study's L" when nothing differs, else what does.
export function bb3ParamSummary(cfg) {
  if (!cfg) return "—";
  const c = bb3Stored(cfg), p = [];
  for (const f of FIELDS) {
    if (f.noSweep || f.k === "fill_moment" || (f.show && !f.show(c)) || String(c[f.k] ?? "") === String(BB3_DEFAULTS[f.k])) continue;
    p.push(f.bool ? `${f.s} ${c[f.k] ? "on" : "off"}` : `${f.s} ${c[f.k]}`);
  }
  return (p.length ? p.join(" · ") : "L (study defaults)") + (c.fill_moment === "close" ? " · fill close" : "");
}

// Every setting but the lot size can be swept.
export const BB3_AXES = FIELDS.filter((f) => !f.noSweep).map((f) => ({
  key: `bb3_${f.k}`, label: `Beacon: ${f.l}`, strategies: ["BB_V3"], hint: f.h,
  parse: (tok) => {
    const t = tok.trim();
    if (f.bool) return /^(on|off)$/i.test(t) ? { v: /^on$/i.test(t) } : { err: `"${t}" must be on or off` };
    if (f.o) return f.o.some(([id]) => id === t.toLowerCase()) ? { v: t.toLowerCase() } : { err: `"${t}" must be ${f.o.map(([id]) => id).join(" or ")}` };   // ── LIVE_FILL_20261229 ──
    if (f.time) return /^\d{1,2}:\d{2}$/.test(t) ? { v: t } : { err: `"${t}" must be HH:MM` };
    return t !== "" && Number.isFinite(Number(t)) ? { v: Number(t) } : { err: `"${t}" is not a number` };
  },
  apply: (c, v) => { c[f.k] = v; },
  fmt: (v) => (f.bool ? `${f.s} ${v ? "on" : "off"}` : `${f.s} ${v}`),
}));

// ── results by leg (calls, puts, weekend call) and by year, from the trades themselves ──
const LEG = { Call: "Calls", Put: "Puts", "Weekend call": "Weekend calls" };
export const bb3LegOf = (t) => {
  const m = /^(Weekend call|Call|Put) · /.exec(t?.condition || "");
  return m ? LEG[m[1]] : null;
};
// ── BOUGHT_DAY_20261229 ── a trade counts in the year it was bought (the signal's day); the falls stay in order of sale
export const yearOf = (t) => String(new Date((Number(t.entry_ts) + 19800) * 1000).getUTCFullYear());
export function rows(trades, keyOf, order) {   // ── EMBER_F_20270101 ── both exported: Ember's results use the same sums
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
export const bb3ByLeg = (trades) => rows(trades, bb3LegOf, Object.values(LEG));
export const bb3ByYear = (trades) => rows(trades, (t) => (bb3LegOf(t) ? yearOf(t) : null));
