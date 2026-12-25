// frontend/src/pages/backtest/runDiff.js — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 27)
// What tells the runs of one strategy apart: for the run list, the side-by-side view and the legend of the curves.
// It compares the complete settings of the runs, not a list of known ones, so "same settings" is always true and a new strategy
// needs no entry here. The report does the same (backend/app/backtest/report/report_engine.py): NAMES and WORDS stand in both,
// and test_report_engine.py holds them together. Pure, without imports: frontend/scripts/test_run_diff.mjs runs it in node.

export const NAMES = {
  "risk_reward_ratio": "R:R", "min_sl_points": "Min SL", "max_sl_points": "Max SL cap", "risk_max_sl_points": "Risk max SL",
  "hedge_sl_points": "Hedge SL", "sl_points": "SL points", "tp_points": "TP points", "tp_hold_extra_candles": "TP hold candles",
  "max_trades_per_side": "Max trades per side", "timeframe_minutes": "Timeframe (minutes)", "top_wick_min": "Top wick min",
  "option_premium.min": "Premium min", "option_premium.max": "Premium max", "target_override.enabled": "Fixed target",
  "target_override.points": "Fixed target points", "entry_conditions": "Entry conditions", "session.primary.start": "Session start",
  "session.primary.end": "Session end", "trade_side_mode": "Side", "quantity.lots": "Lots", "max_loss": "Max loss ₹",
  "max_profit": "Max profit ₹", "dual_side_mode": "1 CE + 1 PE"
};
export const WORDS = {
  "sl": "SL", "tp": "TP", "ce": "CE", "pe": "PE", "pct": "%", "pts": "points", "rsi": "RSI", "ema": "EMA", "sma": "SMA", "atr": "ATR",
  "mtm": "MTM", "mtc": "MTC", "iv": "IV", "eod": "EOD", "vwap": "VWAP", "dte": "days to expiry", "tf": "timeframe", "prem": "premium",
  "val": "value", "be": "break-even", "legs": "leg", "opt": "option", "comp": "compounding"
};
/** how a run is computed, not what it trades; the quantity follows from the lots */
export const NOT_A_SETTING = ["parallel_workers", "quantity"];

const SEP = " · ";
const plain = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** legs.L1.sl_val → "Leg L1: SL value", mtm_sl_per_lot → "MTM SL per lot" */
export function keyWords(key) {
  if (NAMES[key]) return NAMES[key];
  const parts = key.split(".").map((p) => p.split("_").filter(Boolean).map((w) => WORDS[w] || w).join(" "));
  const last = parts.pop(), text = parts.length ? `${parts.join(" ")}: ${last}` : last;
  return text.slice(0, 1).toUpperCase() + text.slice(1);
}

export function valueWords(key, v) {
  if (v === null || v === undefined) return "not set";
  if (typeof v === "boolean") return v ? "on" : "off";
  if (Array.isArray(v)) return key === "entry_conditions" ? v.map((c) => String(c).replace("COND", "C")).join("+") : v.map((x) => valueWords("", x)).join(", ") || "none";
  if (plain(v)) return Object.entries(v).map(([k, x]) => `${k} ${valueWords("", x)}`).join(", ") || "none";
  return String(v);
}

/** Nested settings as one flat list; legs and rules one by one ("legs.L1.sl_val"). */
export function flatten(v, key = "") {
  const at = (k) => (key ? `${key}.${k}` : String(k));
  if (plain(v)) return Object.assign({}, ...Object.keys(v).map((k) => flatten(v[k], at(k))));
  if (Array.isArray(v) && v.length && v.every((x) => plain(x) && x.id) && new Set(v.map((x) => x.id)).size === v.length)
    return Object.assign({}, ...v.map(({ id, ...rest }) => flatten(rest, at(id))));
  return key ? { [key]: v } : {};
}

/** Switched off, empty or not there: a run saved before a setting existed and a run with it switched off are the same. */
export const isOff = (v) => v === null || v === undefined || v === false || v === 0 || (Array.isArray(v) && !v.length)
  || (plain(v) && !Object.keys(v).length) || (typeof v === "string" && ["", "off", "none", "[]", "{}"].includes(v.trim().toLowerCase()));
/** In these tables a day that is missing trades as usual and 0 is a rule of its own (no trade that day, no strike offset). */
const DAY_TABLE = /^(dte_lot_mult|atm_offset_by_dte)\./;
const off = (key, v) => isOff(v) && !(v === 0 && DAY_TABLE.test(key));
const kind = (key, v) => (off(key, v) ? "" : JSON.stringify(v));

export const partText = (p) => (p.name ? `${p.name} ${p.value}` : String(p.value));
export const partsText = (parts) => (parts || []).map(partText).join(SEP);
/** "SL40 TP80 · noExp" → parts without a name */
export const partsOfLine = (line) =>
  String(line ?? "").split(SEP).map((s) => s.trim()).filter((s) => s && s !== "—").map((value) => ({ value }));

/** runs: [{ id, group, config }] → { keys, flat }
 *  keys: Map group → the settings that differ between ITS runs, the one with the most values first (a sweep's own settings lead);
 *  flat: Map id → the run's flat settings. Runs of two strategies are never held against each other. */
export function differing(runs) {
  const flat = new Map(), groups = new Map(), keys = new Map();
  for (const r of runs || []) {
    const f = flatten(r.config || {});
    NOT_A_SETTING.forEach((k) => delete f[k]);
    flat.set(r.id, f);
    if (!groups.has(r.group)) groups.set(r.group, []);
    groups.get(r.group).push(f);
  }
  for (const [g, fs] of groups) {
    const kinds = {};
    for (const k of new Set(fs.flatMap((f) => Object.keys(f)))) { const n = new Set(fs.map((f) => kind(k, f[k]))).size; if (n > 1) kinds[k] = n; }
    keys.set(g, Object.keys(kinds).sort((a, b) => kinds[b] - kinds[a] || keyWords(a).localeCompare(keyWords(b))));
  }
  return { keys, flat };
}

/** → Map: id → { state, parts }
 *    only     the single run of its strategy here (parts = [])
 *    same     its settings are those of every other run of the strategy (parts = [])
 *    differs  parts = { name, value } of what differs; what this run has not stands last */
export function runDiffs(runs) {
  const { keys, flat } = differing(runs), n = new Map(), out = new Map();
  for (const r of runs || []) n.set(r.group, (n.get(r.group) || 0) + 1);
  for (const r of runs || []) {
    const f = flat.get(r.id), ks = keys.get(r.group);
    const parts = [...ks.filter((k) => !off(k, f[k])), ...ks.filter((k) => off(k, f[k]))].map((k) => ({ name: keyWords(k), value: valueWords(k, f[k]) }));
    out.set(r.id, { state: n.get(r.group) === 1 ? "only" : ks.length ? "differs" : "same", parts });
  }
  return out;
}
