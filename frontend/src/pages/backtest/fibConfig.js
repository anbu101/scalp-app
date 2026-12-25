// frontend/src/pages/backtest/fibConfig.js
//
// ── FIB_V1_20261224 ── FIB_V1 "Firebird" (opening-candle Fibonacci breakout), backtest only.
// One table of settings feeds the form, the run's chips, the queue / compare one-liner and
// the sweep axes. FIB_DEFAULTS mirrors DEFAULTS in backend/app/backtest/fib/
// backtest_fib_runner.py (test_fib_lists.py fails when they drift).

export const FIB_DEFAULTS = {
  range_minutes: 15, range_rule: "opposite", range_mode: "fixed", setup_by: "", min_range_pts: 0, max_range_pts: 0,
  trigger_minutes: 15, entry_level: 0.618, entry_buffer_pts: 0, entry_cross: "cross", entry_reject: "close", direction: "BOTH",
  stop_mode: "level", stop_level: 0.382, stop_pct: 0.2, stop_points: 40, stop_trigger: "touch", min_stop_pts: 0, max_stop_pts: 0,
  target_mode: "multiple", target_mult: 2, target_from: "", target_points: 80, target_pct: 0.4, target_level: 1.618,
  breakeven_r: 0, trail_start_r: 0, trail_gap_r: 1, max_hold_min: 0, prem_sl_pct: 0, prem_tp_pct: 0,
  entry_from: "09:15", entry_until: "15:00", eod_square_off: "15:15",
  max_trades_per_day: 0, max_losses_per_day: 0, max_wins_per_day: 0, cooldown_min: 0, skip_expiry_day: false,
  leg_action: "BUY", strike_by: "offset", strike_offset: 0, premium_target: 150, premium_min: 0, premium_max: 0,
  hedge_mode: "strikes", hedge_strikes: 4, hedge_max_premium: 10, exit_fill: "close", slippage_rs: 0.5,
  lots: 1, lot_size: 0, dte_lot_mult: "",
  rules_mode: "separate", extra_rules: [],   // ── FIB_RULES_20261225 ── rule B, C, ... as what they change of rule A
};
export const FIB_LETTERS = "ABCDEFGHIJKL";
const RUN_WIDE = ["slippage_rs", "skip_expiry_day", "dte_lot_mult", "rules_mode"];   // one value for the whole run

// A rule sets only entry, stop and target: candles, option and day limits stay as they are.
const rule = (o) => ({ direction: "BOTH", entry_cross: "cross", entry_reject: "close", entry_level: 0.618,
  stop_mode: "level", stop_level: 0.382, target_mode: "multiple", target_from: "", ...o });
// ── FIB_RULES_20261225 ── n = the rule's number in the study PDF (third edition).
export const FIB_RULES = [
  { id: "E1", n: 1, label: "One side only", note: "The first candle picks the side, no rejection entry", set: rule({ direction: "FIRST", entry_reject: "off" }) },
  { id: "E2", n: 2, label: "Both sides + rejection", note: "Entry 0.618 / 0.382, stop at the other level", set: rule({}) },
  { id: "S5", n: 3, label: "Stop at 0.5", note: "Target measured from the 0.5 stop", set: rule({ stop_level: 0.5 }) },
  { id: "S5T", n: 4, label: "Stop 0.5, wider target", note: "Target measured to 0.382 / 0.618", set: rule({ stop_level: 0.5, target_from: 0.382 }) },
  { id: "Q", n: 5, label: "Entry 0.764 / 0.236", note: "Stop at the opposite 0.236 / 0.764", set: rule({ entry_level: 0.764, stop_level: 0.236 }) },
  { id: "Q5", n: 6, label: "Entry 0.764, stop 0.5", note: "The most Nifty points in the study", set: rule({ entry_level: 0.764, stop_level: 0.5 }) },
  { id: "Z", n: 7, label: "Above one, below zero", note: "Entry 1 / 0, stop at 0.764 / 0.236", set: rule({ entry_level: 1, stop_level: 0.764 }) },
  { id: "E2p", label: "Stop 0.2% of Nifty", note: "Rule 2 with the stop 0.2% away", set: rule({ stop_mode: "pct", stop_pct: 0.2 }) },
];
export const fibRuleName = (r) => (r.n ? `${r.n} · ${r.label}` : r.label);
export const fibRuleOf = (f) => FIB_RULES.find((r) => Object.keys(r.set).every((k) => String(f[k] ?? "") === String(r.set[k])
  || (k === "stop_level" && f.stop_mode === "pct"))) || null;

const lv = (f) => f.stop_mode === "level" || f.stop_mode === "tighter" || f.stop_mode === "wider";
const pc = (f) => f.stop_mode === "pct" || f.stop_mode === "tighter" || f.stop_mode === "wider";
const sell = (f) => f.leg_action === "SELL";

// { k: config key, l: label, s: short name for chips / sweeps, h: sweep values, o: choices, t: help,
//   show: when the field matters, also: what a sweep must set so that the value is used }
const F = (k, l, s, h, t, x = {}) => ({ k, l, s, h, t, ...x });
export const FIB_SECTIONS = [
  { title: "More rules in the same run", rules: 1, fields: [   // ── FIB_RULES_20261225 ──
    F("rules_mode", "When rules overlap", "rules", "separate, one", "Each on its own: every rule trades as if it were alone, so their trades add up. One at a time: while a trade is open, no rule starts another.", { o: [["separate", "Each rule on its own"], ["one", "One trade at a time"]] }),
  ] },
  { title: "Opening range", fields: [
    F("range_minutes", "Opening candle (min)", "open", "5, 10, 15, 30", "The first candle sets the day: red looks for a green one, green for a red one."),
    F("range_rule", "Range ends at", "rng", "opposite, first", "Where the high and low for the Fibonacci levels stop.", { o: [["opposite", "First opposite candle"], ["first", "First candle only"]] }),
    F("range_mode", "Levels", "lvls", "fixed, rolling", "Fixed: drawn once. Rolling: redrawn on the day's high and low before every trigger candle.", { o: [["fixed", "Fixed for the day"], ["rolling", "Move with the day"]] }),
    F("setup_by", "Range ready by", "ready", "10:00, 11:00", "HH:MM. Skip the day when the range is not complete by then. Blank = any time.", { time: 1, blank: 1 }),
    F("min_range_pts", "Smallest range (pts)", "minRng", "0, 40, 80", "Skip the day when the range is smaller. 0 = off."),
    F("max_range_pts", "Largest range (pts)", "maxRng", "0, 150, 250", "Skip the day when the range is larger. 0 = off."),
  ] },
  { title: "Entry", fields: [
    F("trigger_minutes", "Trigger candle (min)", "trig", "1, 3, 5, 15", "The candle that has to close past the level."),
    F("entry_level", "Entry level", "ent", "0.618, 0.764, 1", "Written for the CE side. The PE side is its mirror: 0.618 is 0.382 for PE, 1 is 0. Above 1 is outside the range.", { step: 0.001 }),
    F("entry_buffer_pts", "Extra points past level", "buf", "0, 5, 10", "The close has to be this much further past the level. 0 = off."),
    F("entry_cross", "Level cross", "cross", "cross, state", "Fresh cross: the candle before closed on the other side. Any close: enters again at once while Nifty stays past the level.", { o: [["cross", "Fresh cross"], ["state", "Any close past it"], ["off", "Off"]] }),
    F("entry_reject", "Rejection entry", "rej", "off, close, break", "A candle stays past the level but its wick goes back through it, and the next candle moves away.", { o: [["close", "Next candle agrees"], ["break", "Next breaks its low / high"], ["off", "Off"]] }),
    F("direction", "Side", "side", "BOTH, FIRST, UP, DOWN", "First candle decides: red = up only, green = down only.", { o: [["BOTH", "Both sides"], ["FIRST", "First candle decides"], ["UP", "Up only"], ["DOWN", "Down only"]] }),
  ] },
  { title: "Stop", fields: [
    F("stop_mode", "Stop", "stop", "level, pct, points", "Tighter / wider picks between the level and the % for every trade.", { o: [["level", "Fibonacci level"], ["pct", "% of Nifty"], ["points", "Nifty points"], ["tighter", "Tighter of level and %"], ["wider", "Wider of level and %"]] }),
    F("stop_level", "Stop level", "SL", "0.236, 0.382, 0.5", "Written for the CE side, mirrored for PE. Below the entry level.", { step: 0.001, show: lv, also: (c) => { if (!lv(c)) c.stop_mode = "level"; } }),
    F("stop_pct", "Stop % of Nifty", "SL%", "0.1, 0.2, 0.3", "0.2 is about 50 points at 25,000.", { step: 0.05, show: pc, also: (c) => { if (!pc(c)) c.stop_mode = "pct"; } }),
    F("stop_points", "Stop (pts)", "SLpts", "20, 40, 60", "Nifty points from the entry.", { show: (f) => f.stop_mode === "points", also: (c) => { c.stop_mode = "points"; } }),
    F("stop_trigger", "Stop acts on", "SLon", "touch, close", "Touch: at once. 1-minute close: a wick does not stop the trade; it sells at the next minute's open.", { o: [["touch", "Touch"], ["close", "1-minute close"]] }),
    F("min_stop_pts", "Smallest stop (pts)", "minSL", "0, 10, 20", "Skip a trade whose stop is nearer than this. 0 = off."),
    F("max_stop_pts", "Largest stop (pts)", "maxSL", "0, 40, 80", "Skip a trade whose stop is further than this. 0 = off."),
  ] },
  { title: "Target", fields: [
    F("target_mode", "Target", "tgt", "multiple, level, off", "Multiple of the stop, fixed points, % of Nifty, or a Fibonacci level.", { o: [["multiple", "Multiple (2x, 3x)"], ["points", "Nifty points"], ["pct", "% of Nifty"], ["level", "Fibonacci level"], ["off", "None (to square-off)"]] }),
    F("target_mult", "Multiple", "x", "1, 1.5, 2, 3", "2 = twice the distance.", { step: 0.25, show: (f) => f.target_mode === "multiple", also: (c) => { c.target_mode = "multiple"; } }),
    F("target_from", "Distance measured to", "from", "0.236, 0.382", "A level for the CE side, e.g. 0.382. Blank = the stop.", { step: 0.001, blank: 1, show: (f) => f.target_mode === "multiple", also: (c) => { c.target_mode = "multiple"; } }),
    F("target_points", "Target (pts)", "TPpts", "40, 80, 120", "Nifty points from the entry.", { show: (f) => f.target_mode === "points", also: (c) => { c.target_mode = "points"; } }),
    F("target_pct", "Target % of Nifty", "TP%", "0.3, 0.5, 0.8", "0.4 is about 100 points at 25,000.", { step: 0.05, show: (f) => f.target_mode === "pct", also: (c) => { c.target_mode = "pct"; } }),
    F("target_level", "Target level", "TP", "1, 1.272, 1.618", "Written for the CE side: 1 = the range high, 1.618 = beyond it. Mirrored for PE.", { step: 0.001, show: (f) => f.target_mode === "level", also: (c) => { c.target_mode = "level"; } }),
  ] },
  { title: "While in the trade", fields: [
    F("breakeven_r", "Stop to entry after (x risk)", "BE", "0, 1, 1.5", "1 = once Nifty has moved as far as the stop distance, the stop goes to the entry. 0 = off.", { step: 0.25 }),
    F("trail_start_r", "Trail after (x risk)", "trail", "0, 1, 2", "From here on the stop follows the best Nifty price. 0 = off.", { step: 0.25 }),
    F("trail_gap_r", "Trail distance (x risk)", "gap", "0.5, 1", "How far behind the best price it follows.", { step: 0.25, show: (f) => Number(f.trail_start_r) > 0 }),
    F("max_hold_min", "Longest trade (min)", "hold", "0, 30, 60, 120", "Close after this many minutes. 0 = off."),
    F("prem_sl_pct", "Option stop %", "optSL", "0, 25, 40", "A second stop on the option's own price. 0 = off.", { step: 5 }),
    F("prem_tp_pct", "Option target %", "optTP", "0, 50, 100", "A second target on the option's own price. 0 = off.", { step: 5 }),
  ] },
  { title: "Option", fields: [
    F("leg_action", "Trade", "leg", "BUY, SELL", "Buy: up buys CE, down buys PE. Sell: up sells PE, down sells CE.", { o: [["BUY", "Buy the option"], ["SELL", "Sell the other side"]] }),
    F("strike_by", "Pick strike by", "by", "offset, premium", "Distance from ATM, or the price nearest to an amount.", { o: [["offset", "Strikes from ATM"], ["premium", "Premium"]] }),
    F("strike_offset", "Strikes from ATM", "ATM", "-4, -2, 0, 2", "Minus = in the money. -4 is 200 points in, 0 is ATM, 2 is 100 points out.", { min: -8, show: (f) => f.strike_by !== "premium", also: (c) => { c.strike_by = "offset"; } }),
    F("premium_target", "Premium near ₹", "₹~", "100, 150, 200", "Takes the strike whose price is nearest to this.", { show: (f) => f.strike_by === "premium", also: (c) => { c.strike_by = "premium"; } }),
    F("premium_min", "Lowest premium ₹", "₹≥", "0, 50, 100", "Skip a trade whose option costs less. 0 = off."),
    F("premium_max", "Highest premium ₹", "₹≤", "0, 200, 300", "Skip a trade whose option costs more. 0 = off."),
    F("hedge_mode", "Hedge", "hedge", "strikes, premium, none", "Selling only. No hedge needs the full margin.", { show: sell, o: [["strikes", "Strikes further out"], ["premium", "By premium"], ["none", "No hedge"]], also: (c) => { c.leg_action = "SELL"; } }),
    F("hedge_strikes", "Hedge strikes out", "h", "2, 4, 6", "Counted from the sold strike, at most 8 from ATM.", { show: (f) => sell(f) && f.hedge_mode === "strikes", also: (c) => { c.leg_action = "SELL"; c.hedge_mode = "strikes"; } }),
    F("hedge_max_premium", "Hedge up to ₹", "h₹", "5, 10, 20", "The dearest option at or under this price, further out than the sold one.", { show: (f) => sell(f) && f.hedge_mode === "premium", also: (c) => { c.leg_action = "SELL"; c.hedge_mode = "premium"; } }),
    F("exit_fill", "Stop / target price", "fill", "close, worst", "The option's price in the minute Nifty touched the level: its close, or its worst price of that minute.", { o: [["close", "Close of that minute"], ["worst", "Worst of that minute"]] }),
    F("slippage_rs", "Slippage ₹ per fill", "slip", "0.25, 0.5, 1", "Taken off every buy and every sell of every option.", { step: 0.05 }),
  ] },
  { title: "Day and size", fields: [
    F("entry_from", "Entries from", "from", "09:15, 10:00", "HH:MM.", { time: 1 }),
    F("entry_until", "No entries from", "until", "12:00, 14:00, 15:00", "HH:MM.", { time: 1 }),
    F("eod_square_off", "Square-off", "sq", "14:30, 15:15", "HH:MM. Every open trade is closed here.", { time: 1 }),
    F("max_trades_per_day", "Trades a day", "tr/d", "0, 1, 2, 3", "0 = no limit."),
    F("max_losses_per_day", "Stop after losers", "L", "0, 1, 2", "Losing trades of the day, in Nifty points. 0 = off."),
    F("max_wins_per_day", "Stop after winners", "W", "0, 1, 2", "Winning trades of the day, in Nifty points. 0 = off."),
    F("cooldown_min", "Wait after a trade (min)", "wait", "0, 15, 30", "Minutes before the next entry. 0 = off."),
    F("skip_expiry_day", "Expiry day", "exp", "trade, skip", "", { bool: 1, o: [["", "Trade"], ["1", "Skip"]] }),
    F("lots", "Lots", "lots", "1, 2", "", { min: 1 }),
    F("dte_lot_mult", "Lots by days to expiry", "DTE", "", "Days to expiry : multiplier, e.g. 0:0, 1:1.5. 0 skips that day. Blank = off.", { text: 1, noSweep: 1 }),
  ] },
];
const FIELDS = FIB_SECTIONS.flatMap((s) => s.fields);
const isNum = (f) => !f.o && !f.time && !f.text;
export const FIB_RULE_FIELDS = FIELDS.filter((f) => !RUN_WIDE.includes(f.k));   // what one rule may have of its own

// The form IS the config; only the types are settled here. An empty number stays 0 and
// the backend says in words when 0 makes no sense.
export function fibConfigOf(form) {
  const c = {};
  for (const [k, d] of Object.entries(FIB_DEFAULTS)) if (k !== "extra_rules") c[k] = settle(k, form?.[k] ?? d);
  c.extra_rules = (form?.extra_rules || []).map((r) => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, settle(k, v)])));
  return c;
}
function settle(k, v) {
  const f = FIELDS.find((x) => x.k === k);
  return k === "target_from" ? (v === "" || v === null ? null : Number(v)) : f && !isNum(f) ? (f.bool ? !!v : v) : Number(v) || 0;
}

export const isFibConfig = (c) => !!c && c.range_minutes != null && c.entry_level != null && c.trigger_minutes != null;

const r3 = (v) => String(+Number(v).toFixed(3));
export const fibBothSides = (v) => `${r3(v)} / ${r3(1 - Number(v))}`;   // CE side / PE side
const minus = (v) => (Number(v) > 0 ? `+${v}` : `${v}`);

const stopText = (c) => {
  const a = `level ${fibBothSides(c.stop_level)}`, b = `${c.stop_pct}% of Nifty`;
  return { level: a, pct: b, points: `${c.stop_points} pts`, tighter: `tighter of ${a} and ${b}`, wider: `wider of ${a} and ${b}` }[c.stop_mode]
    + (c.stop_trigger === "close" ? ", on a 1-minute close" : "");
};
const targetText = (c) => ({
  multiple: `${c.target_mult}x the distance to ${c.target_from == null || c.target_from === "" ? "the stop" : fibBothSides(c.target_from)}`,
  points: `${c.target_points} pts`, pct: `${c.target_pct}% of Nifty`, level: `level ${fibBothSides(c.target_level)}`, off: "none",
}[c.target_mode]);
const strikeText = (c) => (c.strike_by === "premium" ? `near ₹${c.premium_target}`
  : Number(c.strike_offset) === 0 ? "ATM" : `${Math.abs(c.strike_offset)} strike${Math.abs(c.strike_offset) === 1 ? "" : "s"} ${c.strike_offset < 0 ? "in" : "out of"} the money`);
const optionText = (c) => (c.leg_action === "SELL"
  ? `sell the other side, ${strikeText(c)}, ${c.hedge_mode === "none" ? "no hedge" : c.hedge_mode === "premium" ? `hedge up to ₹${c.hedge_max_premium}` : `hedge ${c.hedge_strikes} strikes out`}`
  : `buy ${strikeText(c)}`);

// ── FIB_RULES_20261225 ── every rule of a run: [{ id: "A", cfg, label }]. A rule is named after
// the studied rule it is, plus what it changes; without one, after its changes alone.
const shows = (f, c) => !f.show || f.show(c);
const said = (f, v) => (f.o ? (f.o.find(([id]) => id === v) || [])[1] ?? v : v === null || v === "" ? "the stop" : v);
const naming = (r, cfg, from) => FIB_RULE_FIELDS.filter((f) => f.k in from && shows(f, cfg) && !(r && f.k in r.set) && String(cfg[f.k] ?? "") !== String(from[f.k] ?? ""));
export function fibRulesOf(c) {
  const { extra_rules: more = [], ...a } = c || {};
  const first = fibRuleOf(a);
  return [{ id: "A", cfg: a, label: first ? fibRuleName(first) : `Entry ${r3(a.entry_level)}, stop ${stopShort(a)}` },
    ...(more || []).map((r, i) => {
      const cfg = { ...a, ...r }, known = fibRuleOf(cfg), base = known && known.id !== first?.id ? known : null;
      const diff = naming(base, cfg, a).map((f) => (f.k === "target_mult" ? `${cfg[f.k]}x target` : `${f.l.replace(/ \(.*\)$/, "")} ${said(f, cfg[f.k])}`));
      return { id: FIB_LETTERS[i + 1], cfg, label: [base && fibRuleName(base), ...diff].filter(Boolean).join(", ") || "Same as rule A" };
    })];
}
const stopShort = (c) => (c.stop_mode === "pct" ? `${c.stop_pct}%` : c.stop_mode === "points" ? `${c.stop_points} pts` : r3(c.stop_level));
export const fibModeText = (c) => (c.rules_mode === "one" ? "one trade at a time over all rules" : "each rule trades on its own");

// One rule per value of one setting (the box "Try several values"). → { rules, error }
export function fibRulesFor(form, key, text) {
  const ax = FIB_AXES.find((a) => a.key === `fib_${key}`), toks = [...new Set(String(text || "").split(",").map((t) => t.trim()).filter(Boolean))];
  if (!toks.length) return { rules: [], error: "Type the values with commas between them, e.g. " + ax.hint };
  const rules = [];
  for (const t of toks) {
    const { v, err } = ax.parse(t);
    if (err) return { rules: [], error: err };
    const r = {}, whole = { ...form };
    ax.apply(whole, v);
    for (const f of FIB_RULE_FIELDS) if (f.k === key || String(whole[f.k] ?? "") !== String(form[f.k] ?? "")) r[f.k] = whole[f.k];
    if (Object.keys(r).some((k) => String(r[k] ?? "") !== String(form[k] ?? ""))) rules.push(r);   // rule A has this value already
  }
  const room = FIB_LETTERS.length - 1 - (form.extra_rules || []).length;
  if (rules.length > room) return { rules: [], error: `A run holds ${FIB_LETTERS.length} rules, there is room for ${room} more` };
  return { rules, error: rules.length ? "" : "Rule A has this value already" };
}

// One sentence that says what the form will do.
export function fibSentence(c) {
  const on = [c.entry_cross !== "off" && `a ${c.trigger_minutes}-minute candle closes ${c.entry_cross === "state" ? "anywhere " : ""}past ${fibBothSides(c.entry_level)}`,
    c.entry_reject !== "off" && "a wick through the level is rejected"].filter(Boolean).join(", or ") || "nothing: both entries are off";
  return `Range from the first ${c.range_minutes}-minute candle${c.range_rule === "opposite" ? " to the first opposite one" : ""}. `
    + `Enters when ${on} (CE side / PE side). Stop: ${stopText(c)}. Target: ${targetText(c)}. Option: ${optionText(c)}.`;
}

// The chips above a run's results: the rule in words, then whatever differs from the defaults.
export function fibDescribe(c) {
  const out = [["Candles", `${c.range_minutes}m opening, ${c.trigger_minutes}m trigger`], ["Entry", `past ${fibBothSides(c.entry_level)}`],
    ["Stop", stopText(c)], ["Target", targetText(c)], ["Option", optionText(c)]];
  const told = new Set(["range_minutes", "trigger_minutes", "entry_level", "leg_action", "strike_by", "strike_offset", "premium_target",
    "hedge_mode", "hedge_strikes", "hedge_max_premium", "stop_trigger", "dte_lot_mult"]);
  for (const f of FIELDS) {
    if (told.has(f.k) || f.k === "rules_mode" || /^(stop|target)_/.test(f.k) || (f.show && !f.show(c))) continue;
    if (String(c[f.k] ?? "") !== String(FIB_DEFAULTS[f.k])) out.push([f.l, f.o ? (f.o.find(([v]) => (f.bool ? !!v === !!c[f.k] : v === c[f.k])) || [])[1] ?? c[f.k] : String(c[f.k])]);
  }
  out.push(["Slippage", `₹${c.slippage_rs} per fill`], ["Lots", c.lots]);
  if (c.extra_rules?.length) {   // ── FIB_RULES_20261225 ──
    const all = fibRulesOf(c);
    for (const row of out) if (["Candles", "Entry", "Stop", "Target", "Option"].includes(row[0])) row[0] = `Rule A ${row[0].toLowerCase()}`;
    out.unshift([`${all.length} rules`, fibModeText(c)], ...all.map((r) => [`Rule ${r.id}`, r.label]));
  }
  return out.filter(([k], i) => out.findIndex(([q]) => q === k) === i);
}

// Queue / Compare one-liner: the studied rule by name when it is one, else its numbers.
export function fibParamSummary(c) {
  if (!c) return "—";
  const p = [`${c.range_minutes}m/${c.trigger_minutes}m`, `ent ${r3(c.entry_level)}`,
    c.stop_mode === "pct" ? `SL ${c.stop_pct}%` : c.stop_mode === "points" ? `SL ${c.stop_points}p` : `SL ${r3(c.stop_level)}${c.stop_mode === "level" ? "" : ` ${c.stop_mode} ${c.stop_pct}%`}`,
    { multiple: `${c.target_mult}x${c.target_from == null || c.target_from === "" ? "" : ` from ${r3(c.target_from)}`}`, points: `TP ${c.target_points}p`, pct: `TP ${c.target_pct}%`, level: `TP ${r3(c.target_level)}`, off: "no TP" }[c.target_mode],
    c.leg_action === "SELL" ? "SELL" : null,
    c.strike_by === "premium" ? `₹~${c.premium_target}` : Number(c.strike_offset) ? `ATM${minus(c.strike_offset)}` : "ATM"];
  const told = /^(range_minutes|trigger_minutes|entry_level|stop_mode|stop_level|stop_pct|stop_points|target_.*|leg_action|strike_.*|premium_target)$/;
  for (const f of FIELDS) {
    if (told.test(f.k) || f.noSweep || (f.show && !f.show(c)) || String(c[f.k] ?? "") === String(FIB_DEFAULTS[f.k])) continue;
    p.push(f.bool ? "no expiry day" : `${f.s} ${c[f.k]}`);
  }
  if (c.extra_rules?.length) p.push(...fibRulesOf(c).slice(1).map((r) => `+ ${r.id}: ${r.label}`));   // ── FIB_RULES_20261225 ──
  return p.filter(Boolean).join(" · ");
}

// Every setting of the form can be swept. `also` makes the value count (a stop level needs
// the stop to be a level); such an axis says so in its note.
export const FIB_AXES = FIELDS.filter((f) => !f.noSweep).map((f) => ({
  key: `fib_${f.k}`, label: f.l, strategies: ["FIB_V1"], hint: f.h,
  parse: (tok) => {
    const t = tok.trim();
    if (f.bool) return /^(skip|trade)$/i.test(t) ? { v: /^skip$/i.test(t) } : { err: `"${t}" must be trade or skip` };
    if (f.o) { const m = f.o.find(([v]) => v.toLowerCase() === t.toLowerCase()); return m ? { v: m[0] } : { err: `"${t}" must be ${f.o.map(([v]) => v).join(", ")}` }; }
    if (f.time) return /^\d{1,2}:\d{2}$/.test(t) ? { v: t } : { err: `"${t}" must be HH:MM` };
    return t !== "" && Number.isFinite(Number(t)) ? { v: Number(t) } : { err: `"${t}" is not a number` };
  },
  apply: (c, v) => { c[f.k] = v; if (f.also) f.also(c); },
  fmt: (v) => (f.bool ? (v ? "no expiry" : "expiry") : `${f.s} ${v}`),
}));

// ── Nifty points ── each trade's label carries "= +23.35 pts" (runner R6).
export const fibPointsOf = (t) => {
  const m = /= ([+-]\d+(?:\.\d+)?) pts/.exec(t?.condition || "");
  return m ? Number(m[1]) : null;
};
export function fibPointsByYear(trades) {
  const by = {}, all = { year: "All", trades: 0, wins: 0, points: 0, net: 0 };
  for (const t of trades || []) {
    const p = fibPointsOf(t);
    if (p === null) continue;
    const y = String(new Date((t.entry_ts + 19800) * 1000).getUTCFullYear());
    const row = by[y] || (by[y] = { year: y, trades: 0, wins: 0, points: 0, net: 0 });
    for (const r of [row, all]) { r.trades += 1; r.wins += p > 0; r.points += p; r.net += Number(t.net_pnl) || 0; }
  }
  const rows = Object.values(by).sort((a, b) => a.year.localeCompare(b.year));
  return rows.length ? [...rows, all] : [];
}

// ── FIB_RULES_20261225 ── the same per rule: a trade's label starts with its rule's letter. dd = the
// deepest fall of that rule's own running total in ₹. Empty for a run of one rule.
export const fibRuleOfTrade = (t) => (/^([A-L]) · /.exec(t?.condition || "") || [])[1] || null;
export function fibPointsByRule(trades, config) {
  const mine = (trades || []).filter((t) => fibRuleOfTrade(t) && fibPointsOf(t) !== null);
  if (!mine.length) return [];
  const add = (id, label, list) => {
    const r = { id, label, trades: list.length, wins: 0, points: 0, net: 0, dd: 0 };
    let peak = 0;
    for (const t of [...list].sort((a, b) => a.exit_ts - b.exit_ts || a.entry_ts - b.entry_ts)) {
      const p = fibPointsOf(t);
      r.wins += p > 0; r.points += p; r.net += Number(t.net_pnl) || 0;
      peak = Math.max(peak, r.net); r.dd = Math.max(r.dd, peak - r.net);
    }
    return r;
  };
  const names = isFibConfig(config) ? fibRulesOf(config) : [...new Set(mine.map(fibRuleOfTrade))].sort().map((id) => ({ id, label: "" }));
  return [...names.map((n) => add(n.id, n.label, mine.filter((t) => fibRuleOfTrade(t) === n.id))), add("All", "All rules together", mine)];
}
