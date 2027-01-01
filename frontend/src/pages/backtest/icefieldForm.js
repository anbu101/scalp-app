// ── IC4_FORM_SETTINGS_20270101 ── (DEF-436) The Backtest form of IC_V4 "Icefield" starts from Icefield's own Settings.
// Until 1 Jan 2027 Indica, Icarus and Icefield shared one leg table in the browser, so an Icefield run could go out
// with what was last typed for another condor (₹800 cap, no stop). Icefield now has a form of its own; typed changes last while the page is open.
import { fmtMoney } from "../../components/kit/format";

const leg = (id, action, opt_type, lots, premium_max, sl_val, partner) => ({ id, action, opt_type, lots, premium_max, sl_val, sl_mode: "pct",
  tp_val: 0, tp_mode: "pct", mtc_other_on_sl: !!partner, mtc_partner: partner });
const adj = (lots, premium_max) => ({ enabled: true, lots, premium_max, sl_val: 30, sl_mode: "pct", tp_val: 0, tp_mode: "pct", trail_arm: 75, trail_pct: 25 });

/** Icefield Edition 2, the same as backend strategy_loader's IC_V4 default. */
export const IC4_ED2 = {
  entryTime: "09:18", nextOpenTime: "09:16", expiryExitTime: "15:15",
  legs: [leg("L1", "SELL", "CE", 10, 100, 42, "L2"), leg("L2", "SELL", "PE", 10, 100, 42, "L1"), leg("L3", "BUY", "CE", 10, 4, 0, null), leg("L4", "BUY", "PE", 10, 4, 0, null)],
  adjustOn: true, adjustDelay: 60, adjustOnly: false, adjust: { L1: adj(10, 120), L2: adj(10, 88) }, hedgeFlat: true,
  openDrop: 0.2, second: { enabled: true, delay_min: 30, cutoff: "14:30" }, rsi: { enabled: true, rsi_level: 70, backstop_pct: 55, from_time: "09:30", restore: true },
  // Settings does not have these: they start every visit the way live trades (the buy at the minute's open) and the way Icefield was tested (modelled wings at 1.25)
  wingMode: "synthetic", skewMult: 1.25, adjFill: "open", minEntryIv: 0, shortTpSkipExp: false, expiryContract: "current",
};

const num = (v, d) => (v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? d : Number(v));
const part = (have, std) => Object.fromEntries(Object.entries(std).map(([k, d]) => {
  const v = have?.[k];
  return [k, typeof d === "number" ? num(v, d) : typeof d === "boolean" ? (v === undefined || v === null ? d : !!v) : v || d];
}));

/** Icefield's stored Settings as the form's values; null when they are not a condor's (not readable, or not shown to this licence). */
export function ic4FromSettings(cfg) {
  const legs = IC4_ED2.legs.map((std) => { const l = (Array.isArray(cfg?.legs) ? cfg.legs : []).find((x) => x?.id === std.id); return l && num(l.premium_max, null) !== null ? { ...part(l, std), mtc_partner: std.mtc_partner } : null; });
  if (legs.some((l) => !l)) return null;
  const on = (v, d) => (v === undefined || v === null ? d : !!v), E = IC4_ED2;
  return { ...E, entryTime: cfg.entry_time || E.entryTime, nextOpenTime: cfg.next_open_time || E.nextOpenTime, expiryExitTime: cfg.expiry_exit_time || E.expiryExitTime, legs,
    adjustOn: on(cfg.adjust_on_sl, E.adjustOn), adjustDelay: num(cfg.adjust_delay_s, E.adjustDelay), adjustOnly: on(cfg.adjust_only, E.adjustOnly),
    adjust: { L1: part(cfg.adjust?.L1, E.adjust.L1), L2: part(cfg.adjust?.L2, E.adjust.L2) }, hedgeFlat: on(cfg.hedge_close_when_flat, E.hedgeFlat),
    openDrop: num(cfg.adjust_open_drop_pct, E.openDrop), second: part(cfg.second_condor, E.second), rsi: part(cfg.rsi_hold, E.rsi) };
}

/** What the page shows over Icefield's form. `from`: null = being read, "settings", or "edition2" (Settings could not be read). */
export function ic4Notice(form, base, from) {
  if (!from) return { tone: "info", title: "Reading Icefield's Settings…", text: "" };
  const diff = ic4Changes(form, base), own = from === "settings";
  if (diff.length) return { tone: "warn", title: own ? "This form differs from your Settings." : "This form differs from Edition 2.", text: `${diff.join(" · ")}.`, action: own ? "Back to my Settings" : "Back to Edition 2", changed: true };
  return own ? { tone: "info", title: "These are your Icefield Settings.", text: "A change here counts for the backtest only." }
    : { tone: "warn", title: "Your Icefield Settings could not be read.", text: "The form shows the Edition 2 values.", action: "Try again" };
}

/** The Edition 2 button: every rule back to Edition 2, the lots stay as they are. */
export const ic4Edition2 = (form) => ({ ...form, ...IC4_ED2,
  legs: IC4_ED2.legs.map((l, i) => ({ ...l, lots: form.legs?.[i]?.lots ?? l.lots })),
  adjust: Object.fromEntries(["L1", "L2"].map((k) => [k, { ...IC4_ED2.adjust[k], lots: form.adjust?.[k]?.lots ?? IC4_ED2.adjust[k].lots }])) });

const yes = (v) => (v ? "on" : "off"), cap = (v) => fmtMoney(v, { sign: false, dp: Number.isInteger(Number(v)) ? 0 : 2 }), unit = (v, m) => (Number(v) === 0 ? "none" : m === "pct" ? `${Number(v)}%` : `${v} ${m === "pts" ? "points" : m === "iv" ? "% IV" : "IV points"}`);
const WINGS = { synthetic: "modelled", real_fallback: "cheapest real", skip: "none" };
const say = (f) => {
  const o = {};
  f.legs.forEach((l) => { o[`${l.id} lots`] = `${l.lots}`; o[`${l.id} premium`] = cap(l.premium_max); o[`${l.id} stop`] = unit(l.sl_val, l.sl_mode); o[`${l.id} target`] = unit(l.tp_val, l.tp_mode);
    if (l.action === "SELL") o[`${l.id} moves the other stop to cost`] = yes(l.mtc_other_on_sl); });
  o["Adjustment"] = yes(f.adjustOn);
  ["L1", "L2"].forEach((k) => { const a = f.adjust[k]; o[`${k} adjustment`] = yes(a.enabled); o[`${k} adjustment lots`] = `${a.lots}`; o[`${k} adjustment premium`] = cap(a.premium_max);
    o[`${k} adjustment stop`] = unit(a.sl_val, a.sl_mode); o[`${k} adjustment target`] = unit(a.tp_val, a.tp_mode); o[`${k} adjustment trail`] = `${Number(a.trail_arm) || 0} / ${Number(a.trail_pct) || 0}`; });
  return { ...o, "Entry": f.entryTime, "Next-day exit": f.nextOpenTime, "Expiry-day square-off": f.expiryExitTime, "Delay after a stop": `${f.adjustDelay} s`, "Adjustment buys only": yes(f.adjustOnly), "Close wings when no short is open": yes(f.hedgeFlat),
    "Opening drop": `${f.openDrop}`, "Second condor": yes(f.second.enabled), "Second condor after": `${f.second.delay_min} min`, "Second condor latest": f.second.cutoff,
    "RSI hold": yes(f.rsi.enabled), "RSI level": `${f.rsi.rsi_level}`, "RSI backstop": `${f.rsi.backstop_pct}`, "RSI from": f.rsi.from_time, "RSI restore": yes(f.rsi.restore !== false),
    "Wings when no strike fits": WINGS[f.wingMode] || f.wingMode, "Skew": `${Number(f.skewMult) || 1}`, "Adjustment buy at the minute's": f.adjFill,
    "Minimum entry IV": `${Number(f.minEntryIv) || 0}`, "No target on expiry day": yes(f.shortTpSkipExp), "Expiry-day contract": f.expiryContract === "next" ? "next week" : "this week" };
};
/** What the form has that Settings does not, in plain words: ["L1 premium ₹800 (not ₹100)", …]. */
export function ic4Changes(form, base) {
  const a = say(form), b = say(base);
  return Object.keys(b).filter((k) => a[k] !== b[k]).map((k) => `${k} ${a[k]} (not ${b[k]})`);
}
