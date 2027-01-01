/* frontend/src/components/settings/unsavedRules.js — ── UI_SAY_IT_20261225 ── (TD-356, finding 5)
 *
 * What is typed on the Settings page and not saved yet: the form compared with the settings as the page last loaded or
 * saved them, and the words the bar uses for it. Pure (no React, no fetch); it changes nothing that a form sends.
 * Used by the admin page and the standard users' page. Tested by frontend/scripts/test_unsaved_rules.mjs.
 */
import { dteMap, lotsFields, modeText, read } from "../liveConfirmRules.js";

const MODE = "trade_execution_mode", EXPIRY = "expiry_lots";
const TABLES = new Set(["dte_lot_mult", "atm_offset_by_dte", "paper_lots", "entry_conditions"]);   // a table or a list is one setting
const isObj = (v) => v !== null && typeof v === "object";
const none = (v) => v == null || (isObj(v) && !Object.keys(v).length);
const num = (v) => (v === "" || typeof v === "boolean" || Number.isNaN(Number(v)) ? null : Number(v));
const keys = (a, b) => [...new Set([...Object.keys(a), ...Object.keys(b)])];

/** Two values that mean the same: 2 and "2", no table and an empty one. false and a missing value differ: some switches are on when missing. */
function same(a, b) {
  if (a === b || (none(a) && none(b))) return true;
  if (isObj(a) && isObj(b)) return keys(a, b).every((k) => same(a[k], b[k]));
  if (isObj(a) || isObj(b) || a == null || b == null) return false;
  return String(a) === String(b) || (num(a) !== null && num(a) === num(b));
}

/** The settings that differ: ["trade_execution_mode", "legs.0.lots"]. */
export function changed(was, now, path = "") {
  if (same(was, now)) return [];
  if (!isObj(was) || !isObj(now) || TABLES.has(path)) return [path];
  return keys(was, now).flatMap((k) => changed(was[k], now[k], path ? `${path}.${k}` : k));
}

/** A form without what is no change of its own. twoTargets: both forms have the split over two targets on (BB V1). */
function plain(f, twoTargets) {
  const out = { ...f, dte_lot_mult: dteMap(f.dte_lot_mult),
    paper_lots: Object.fromEntries(Object.entries(f.paper_lots || {}).filter(([, n]) => Number(n) > 0)) };   // 0 or empty = the same as live
  if ("mtm_sl_per_lot" in f) delete out.mtm_sl;   // worked out from the stop per lot at every save
  if (!twoTargets) { delete out.lots_leg1; delete out.lots_leg2; }   // follow the lots; nobody sees or uses them with one target
  return out;
}

function changedPaths(was, now) {
  const twoTargets = !!(was.multiple_targets && now.multiple_targets);
  return changed(plain(was, twoTargets), plain(now, twoTargets));
}

// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) the block of the admin page that is always open: mode, sizes, and the table where the lots stand per leg
const ON_TOP = new Set([MODE, EXPIRY, "paper_lots", "dte_lot_mult", "margin_guard", "lots", "quantity.lots", "ce_lots", "pe_lots",
  "weekend_on", "evening_on", "morning_on", "break_on",   // ── SNX_V1_20261228 ── ── SNX_WEEKEND_20261229 ── Sphinx's four switches stand in the open block
  "lot_size_n", "lot_size_s", "sensex_expiry_on", "pause_on", "trend_on", "turn_on", "trap_on"]);   // ── EMBER_F_20270101 ── and so does all of Ember's form
const LEG_TABLE = { IC_V1: /^legs\./, IC_V2: /^legs\./, IC_V4: /^legs\./, TMA_V1: /^c1\.(sell|buy)\./, TMA_V2: /^s1\.(main|hedge)\./ };
/** What is changed below it, under "More settings": the paths. The fold opens for them. */
export const changedBelow = (id, was, now) => (was && now ? changedPaths(was, now).filter((p) => !ON_TOP.has(p) && !LEG_TABLE[id]?.test(p)) : []);

const step = (was, now) => (none(was) ? `${now}` : `${was} → ${now}`);

/** What the bar says about one strategy: ["mode PAPER → LIVE", "lots 2 → 3", "2 more settings"]. [] = nothing to save. */
export function changeWords(id, was, now) {
  if (!was || !now) return [];   // never loaded: nothing to compare with
  const rest = new Set(changedPaths(was, now));
  const out = [];
  if (rest.delete(MODE)) out.push(`mode ${step(was[MODE] && modeText(was[MODE]), modeText(now[MODE]))}`);
  const legs = lotsFields(id).filter(([path]) => path !== EXPIRY);
  const steps = {};   // the legs by the step they take: {"2 → 3": ["Leg L1", "Leg L2"]}
  for (const [path, label] of legs) if (rest.delete(path)) (steps[step(read(was, path), read(now, path))] ||= []).push(label);
  for (const [s, labels] of Object.entries(steps)) {
    out.push(`${labels.length === legs.length ? "lots" : labels.length === 1 ? `${labels[0]} lots` : `lots of ${labels.length} legs`} ${s}`);
  }
  if (rest.delete(EXPIRY)) out.push(`expiry-day lots ${step(was[EXPIRY], now[EXPIRY])}`);
  if (rest.delete("paper_lots")) out.push("paper lots");
  if (rest.size) out.push(`${rest.size}${out.length ? " more" : ""} setting${rest.size === 1 ? "" : "s"}`);
  return out;
}
