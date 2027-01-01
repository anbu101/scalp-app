// frontend/scripts/test_unsaved_rules.mjs — ── UI_SAY_IT_20261225 ── (TD-356, finding 5) TC-UISET-0001…0012, TC-SPHUI-0094, TC-EMF-0484…0488
// What counts as "changed and not saved" on the Settings page, and the words the bar at the bottom uses for it
// (components/settings/unsavedRules.js). The forms are the real default settings of every strategy, cut from Settings.jsx.
//   node frontend/scripts/test_unsaved_rules.mjs
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const tmp = mkdtempSync(join(tmpdir(), "unsaved_rules_"));
writeFileSync(join(tmp, "package.json"), '{"type":"module"}');
for (const f of ["components/settings/unsavedRules.js", "components/liveConfirmRules.js", "pages/backtest/lotCompounding.js"]) {
  mkdirSync(dirname(join(tmp, f)), { recursive: true });
  copyFileSync(join(SRC, f), join(tmp, f));
}
const { changed, changedBelow, changeWords } = await import(pathToFileURL(join(tmp, "components/settings/unsavedRules.js")).href);
const { lotsPaths } = await import(pathToFileURL(join(tmp, "components/liveConfirmRules.js")).href);
rmSync(tmp, { recursive: true, force: true });

/* every strategy form of the page with its real default settings: {VET_V1: {...}, ...} */
const page = readFileSync(join(SRC, "pages/Settings.jsx"), "utf8");
const blocks = [...page.matchAll(/^const (?:DEFAULT_\w+_CONFIG|IC_DEFAULTS) = \{[\s\S]*?\};/gm)].map((m) => m[0]);
const names = blocks.map((b) => /^const (\w+)/.exec(b)[1]);
const D = new Function(`const MARKET_START_HM = "09:15", FNO_END_HM = "15:45";\n${blocks.join("\n")}\nreturn {${names.join(",")}};`)();
const FORMS = { ...D.IC_DEFAULTS };
for (const m of page.matchAll(/fetchSettings\("(\w+)"\)[\s\S]*?\.\.\.(DEFAULT_\w+_CONFIG)\b/g)) FORMS[m[1]] = D[m[2]];
const withSave = [...page.match(/const detailProps = \{([\s\S]*?)\n {2}\};/)[1].matchAll(/^\s{4}([A-Z0-9_]+):/gm)].map((m) => m[1]).sort();

let pass = 0, fail = 0;
const J = JSON.stringify;
const tc = (id, name, fn) => {
  try { fn(); pass++; console.log(`  PASS  ${id} ${name}`); } catch (e) { fail++; console.log(`  FAIL  ${id} ${name}: ${e.message}`); }
};
const eq = (got, want, what = "") => { if (J(got) !== J(want)) throw new Error(`${what}: ${J(got)} ≠ ${J(want)}`); };
const read = (o, path) => path.split(".").reduce((c, k) => (c == null ? undefined : c[k]), o);
const put = (form, changes) => {
  const out = structuredClone(form);
  for (const [path, v] of Object.entries(changes)) {
    const keys = path.split("."), last = keys.pop();
    keys.reduce((c, k) => (c[k] ??= {}), out)[last] = v;
  }
  return out;
};
const words = (id, changes, from = FORMS[id]) => changeWords(id, from, put(from, changes)).join(", ");
const MODE = "trade_execution_mode";
/* the fields of a form: every single value, plus a table or a list as one */
const TABLES = new Set(["dte_lot_mult", "atm_offset_by_dte", "entry_conditions"]);
const fields = (o, path = "") => Object.entries(o).flatMap(([k, v]) => {
  const p = path ? `${path}.${k}` : k;
  return v !== null && typeof v === "object" && !TABLES.has(p) ? fields(v, p) : [p];
});
const other = (v) => (typeof v === "boolean" ? !v : typeof v === "number" ? v + 1 : Array.isArray(v) ? v.slice(1)
  : v && typeof v === "object" ? { ...v, 3: 2 } : `${v ?? ""}x`);

tc("TC-UISET-0001", "All 19 forms with a Save button are covered here, so a new strategy cannot be left out", () => {
  eq(Object.keys(FORMS).sort(), withSave, "forms");
  eq(withSave.length, 19, "number of forms");   // ── SNX_V1_20261228 ── + Sphinx
});

tc("TC-UISET-0002", "A form nobody touched is not changed, also when every number in it is written as text", () => {
  for (const [id, form] of Object.entries(FORMS)) {
    const asText = JSON.parse(J(form), (k, v) => (typeof v === "number" ? String(v) : v));
    eq(changeWords(id, form, structuredClone(form)), [], id);
    eq(changeWords(id, form, asText), [], `${id} as text`);
    eq(changeWords(id, asText, form), [], `${id} from text`);
  }
});

tc("TC-UISET-0003", "Every single field of every form counts when it is changed, and no longer when it is put back", () => {
  let n = 0;
  for (const [id, form] of Object.entries(FORMS)) {
    for (const path of new Set([...fields(form), ...lotsPaths(id), "dte_lot_mult"])) {
      if (path === "mtm_sl" || /^lots_leg/.test(path)) continue;   // TC-UISET-0009 and 0010
      const was = read(form, path), typed = put(form, { [path]: path === "dte_lot_mult" ? { ...was, 3: 2 } : other(was) });
      if (!changeWords(id, form, typed).length) throw new Error(`${id} ${path} changed without a word`);
      if (changed(form, typed).length !== 1) throw new Error(`${id} ${path}: ${J(changed(form, typed))}`);
      if (was !== undefined) eq(changeWords(id, form, put(typed, { [path]: was })), [], `${id} ${path} put back`);
      n++;
    }
  }
  if (n < 400) throw new Error(`only ${n} fields looked at`);
});

tc("TC-UISET-0004", "Mode and lots are said in full: old → new", () => {
  eq(words("VET_V1", { [MODE]: "LIVE", "quantity.lots": "3" }), "mode PAPER → LIVE, lots 10 → 3");
  eq(words("TMA_V1", { [MODE]: "PAPER_LIVE" }), "mode PAPER → PAPER+LIVE");
  eq(words("BB_V2", { ce_lots: 3 }), "CE lots 1 → 3");
  eq(words("BB_V2", { ce_lots: 3, pe_lots: 3 }), "lots 1 → 3");
});

tc("TC-UISET-0005", "The same step on several legs is said once; one leg is named", () => {
  const legs = (n, m) => Object.fromEntries([0, 1, 2, 3].slice(0, m).map((i) => [`legs.${i}.lots`, n]));
  const ic = put(FORMS.IC_V4, { ...legs(2, 4), "adjust.L1.lots": 2, "adjust.L2.lots": 2 });
  eq(words("IC_V4", { ...legs(3, 4), "adjust.L1.lots": 3, "adjust.L2.lots": 3 }, ic), "lots 2 → 3", "all six");
  eq(words("IC_V4", legs(3, 4), ic), "lots of 4 legs 2 → 3", "the four legs");
  eq(words("IC_V4", { "legs.0.lots": 3 }, ic), "Leg L1 lots 2 → 3", "one leg");
  eq(words("IC_V4", { "legs.0.lots": 3, "adjust.L1.lots": 1 }, ic), "Leg L1 lots 2 → 3, Adjustment buy L1 lots 2 → 1", "two steps");
});

tc("TC-UISET-0006", "Expiry-day lots and the paper size have words of their own; 0 or empty paper lots are the same as none", () => {
  const ts = put(FORMS.TSG_V1, { lots: 2 });
  eq(words("TSG_V1", { expiry_lots: 1 }, ts), "expiry-day lots 0 → 1");
  eq(words("TSG_V1", { lots: 3, expiry_lots: 1 }, ts), "lots 2 → 3, expiry-day lots 0 → 1");
  eq(words("TSG_V1", { paper_lots: { lots: 5 } }, ts), "paper lots");
  eq(words("TSG_V1", { paper_lots: { lots: 0, expiry_lots: "" } }, ts), "", "0 or empty");
  eq(words("TSG_V1", { paper_lots: { lots: 0 } }, put(ts, { paper_lots: { lots: 5 } })), "paper lots", "taken away");
});

tc("TC-UISET-0007", "All other settings are counted, not named", () => {
  eq(words("VET_V1", { entry_cutoff: "14:00" }), "1 setting");
  eq(words("VET_V1", { entry_cutoff: "14:00", trend_len: 40, "quantity.lot_size": 75 }), "3 settings");
  eq(words("VET_V1", { [MODE]: "OFF", margin_guard: true }), "mode PAPER → OFF, 1 more setting");
  eq(words("VET_V1", { "quantity.lots": 11, trend_len: 40, margin_guard: true }), "lots 10 → 11, 2 more settings");
});

tc("TC-UISET-0008", "The days-to-expiry table counts as one setting, in whatever way it is written down", () => {
  const saved = put(FORMS.VET_V1, { dte_lot_mult: { 0: 0, 4: "1.5" } });
  for (const v of [{ 4: 1.5, 0: 0 }, "0:0, 4:1.5", '{"0":0,"4":1.5}']) eq(words("VET_V1", { dte_lot_mult: v }, saved), "", J(v));
  eq(words("VET_V1", { dte_lot_mult: { 0: 0, 1: 2, 4: 2 } }, saved), "1 setting", "two days changed");
  eq(words("VET_V1", { dte_lot_mult: {} }, saved), "1 setting", "emptied");
  const none = put(FORMS.VET_V1, { dte_lot_mult: undefined });
  eq([words("VET_V1", { dte_lot_mult: {} }, none), words("VET_V1", { dte_lot_mult: { 0: 0 } }, none)], ["", "1 setting"], "no table before");
  eq(words("VET_V1", { atm_offset_by_dte: "0=0" }), "1 setting", "a strike table that cannot be read");
});

tc("TC-UISET-0009", "The stop total of the time strangle is worked out from the stop per lot at every save: it is no change of its own", () => {
  eq(words("TSG_V2", { mtm_sl: 1 }), "");
  eq(words("TSG_V2", { mtm_sl: 1, mtm_sl_per_lot: 4000 }), "1 setting");
});

tc("TC-UISET-0010", "BB V1: the split over two targets counts only while two targets are on", () => {
  const two = put(FORMS.BB_V1, { multiple_targets: true, lots: 4, lots_leg1: 3, lots_leg2: 1 }), one = put(two, { multiple_targets: false });
  eq(words("BB_V1", { lots: 5, lots_leg2: 2 }, one), "lots 4 → 5", "one target: only the lots are named");
  eq(words("BB_V1", { lots_leg1: 1, lots_leg2: 3 }, one), "", "a split nobody sees");
  eq(words("BB_V1", { lots_leg1: 2, lots_leg2: 2 }, two), "2 settings", "two targets");
  eq(words("BB_V1", { multiple_targets: true }, one), "1 setting", "switched on");
});

tc("TC-UISET-0011", "VET: a wing that is off in the saved settings and on in the form counts, even at the same price", () => {
  const off = put(FORMS.VET_V1, { hedge_enabled: false });
  eq(words("VET_V1", { hedge_enabled: true }, off), "1 setting");
});

tc("TC-SPHUI-0094", "Sphinx: a saved file from before the weekend trade shows it on, and that alone is no change; each of its four switches counts as one setting and stands in the open block, not under More settings", () => {   // ── SNX_WEEKEND_20261229 ──
  const old = structuredClone(FORMS.SNX_V1), on = ["weekend_on", "evening_on", "morning_on", "break_on"];
  eq(on.map((k) => old[k]), [true, true, true, true], "the form's defaults");
  delete old.weekend_on;
  const loaded = { ...FORMS.SNX_V1, ...old };                          // what the page makes of the saved file (loadSNX)
  eq([loaded.weekend_on, changeWords("SNX_V1", loaded, structuredClone(loaded))], [true, []]);
  for (const k of on) eq([words("SNX_V1", { [k]: false }), changedBelow("SNX_V1", FORMS.SNX_V1, put(FORMS.SNX_V1, { [k]: false }))], ["1 setting", []], k);
  if (!/\.\.\.DEFAULT_SNX_CONFIG, \.\.\.d \}/.test(page)) throw new Error("loadSNX no longer fills in what a saved file lacks");
  const block = page.slice(page.indexOf('case "SNX_V1": return'), page.indexOf('case "VET_V1": return'));
  eq([...block.matchAll(/\["(\w+_on)", "([^"]+)"/g)].map((m) => [m[1], m[2]]), [["weekend_on", "Weekend trade"], ["evening_on", "Evening trade"], ["morning_on", "Morning breakout"], ["break_on", "Range break"]], "the switches on the page");
  // ── SNX_LOT25_20270101 ── the figures of the study stand in the Bible, not in the app
  if (/lakh|losing months/.test(block)) throw new Error("figures of the study in the app");
  for (const w of ["1 lot = 25 Sensex units. Counts from the next trade.", "SNX_V1_Sphinx_Bible_Ed1.2_20270101.pdf", "until 12:00. Stop 12%, target 100%", "Yesterday rule"]) if (!block.includes(w)) throw new Error(`lacks "${w}"`);
});

tc("TC-UISET-0012", "A form that was never loaded has nothing to compare with and never counts as changed", () => {
  for (const was of [null, undefined]) eq(changeWords("VET_V1", was, put(FORMS.VET_V1, { [MODE]: "LIVE" })), [], J(was));
  eq(changeWords("VET_V1", FORMS.VET_V1, null), [], "no form");
});

// ── EMBER_F_20270101 ── (TD-438) Ember, Edition F
const F = { ...FORMS.EMC_V1, edition: "F", lots: 10, lot_size_n: 0, lot_size_s: 0, sensex_expiry_on: true, pause_on: true, trend_on: true, turn_on: true, trap_on: true, morning_on: true };   // as the app of today answers
const card = page.slice(page.indexOf('case "EMC_V1": return'), page.indexOf('case "BB_V3": return')), SWITCHES = [["sensex_expiry_on", "Sensex on its expiry day"], ["pause_on", "Pause"], ["trend_on", "Trend"], ["turn_on", "Turn"], ["trap_on", "Trap"], ["morning_on", "Morning put"]];
const has = (list, what) => { for (const w of list) if (!card.includes(w)) throw new Error(`${what} lacks "${w}"`); }, lacks = (re) => { const m = re.exec(card); if (m) throw new Error(`still has "${m[0]}"`); };
tc("TC-EMF-0484", "Ember's card: mode, lots, both lot sizes, DTE × lots, Sensex's expiry day and the five ways in, each with a line of its own", () => {
  eq([...card.matchAll(/<Field label="([^"]+)" helper="[^"]{20,}"/g)].map((m) => m[1]), ["Mode", "Lots", "NIFTY units per lot", "Sensex units per lot", "DTE × lots (0 = skip)"], "the fields");
  eq([...card.matchAll(/\["(\w+_on)", "([^"]+)", "[^"]{20,}"\]/g)].map((m) => [m[1], m[2]]), SWITCHES, "the switches");
  has(["On the day Sensex's weekly contract ends, Ember trades Sensex instead of NIFTY.", "0 = the contract's own lot, 65 units.", "0 = the contract's own lot, 25 units.", 'updateEMC("lot_size_n"', 'updateEMC("lot_size_s"', 'updateEMC("dte_lot_mult"', '["OFF", "PAPER", "LIVE"]'], "the card");
});
tc("TC-EMF-0509", "the card says when a change counts, as the engine reads it: mode, lots and DTE × lots at every buy, the rest as it stands at 09:15, for the whole day", () => {
  has(["Mode, lots and DTE × lots count from the next trade, the rest from the next trading day.", "The units of a lot and the switches count as they stand at 09:15, for the whole day."], "the card");
  const helper = (label) => card.split(`<Field label="${label}" helper="`)[1].split('"')[0], py = readFileSync(join(SRC, "../../backend/app/engine/emc/ember_manager.py"), "utf8");
  eq(["Mode", "Lots", "DTE × lots (0 = skip)"].map((l) => helper(l).endsWith(" Counts from the next trade.")), [true, true, true]);
  if (!/def lots_now\(self\)/.test(py) || /day_lots/.test(py)) throw new Error("the engine does not read the lots at every buy: the card has to say so");
});
tc("TC-EMF-0485", "nothing of the older rules is left on the card, and no figure of a study", () => {
  lacks(/EMA 7|₹150|₹200|31 points|100 points|09:30 to 10:59|14:00|4 losing|15:15|Edition E|0\.0075|18 points|13:15|3,562|\.pdf|lakh|drawdown/i);
});
tc("TC-EMF-0486", "what an older app does not know is not shown and not sent: the new fields stand behind the answer's edition, the form's own defaults name none of them", () => {
  eq(Object.keys(FORMS.EMC_V1), [MODE, "lots", "dte_lot_mult"], "the defaults");
  const gated = card.slice(card.indexOf('{emcConfig.edition === "F" && (<>'));
  for (const k of ["lot_size_n", "lot_size_s"]) if (card.indexOf(`"${k}"`) < card.indexOf('{emcConfig.edition === "F" && (<>')) throw new Error(`${k} is shown without the edition`);
  for (const [k] of SWITCHES) if (!gated.includes(`"${k}"`)) throw new Error(`${k} is shown without the edition`);
  if (!/setEmcConfig\(markSaved\("EMC_V1", \{ \.\.\.DEFAULT_EMC_CONFIG, \.\.\.d \}\)\)/.test(page) || !/saveStrategyConfig\("EMC_V1", emcConfig\)/.test(page)) throw new Error("the save no longer sends back what the app answered, its edition with it");
});
tc("TC-EMF-0487", "each of the new settings counts as one change and stands in the open block, not under More settings", () => {
  for (const [k, v] of [...SWITCHES.map(([k]) => [k, false]), ["lot_size_n", 75], ["lot_size_s", 20], ["dte_lot_mult", { 3: 0 }]]) eq([words("EMC_V1", { [k]: v }, F), changedBelow("EMC_V1", F, put(F, { [k]: v }))], ["1 setting", []], k);
  eq(words("EMC_V1", { [MODE]: "LIVE", lots: 1, trap_on: false, lot_size_s: 20 }, F), "mode PAPER → LIVE, lots 10 → 1, 2 more settings");
  eq(words("EMC_V1", { lot_size_n: "0" }, F), "", "0 written as text");
});
tc("TC-EMF-0488", "a standard user's page for Ember: lots and mode OFF, PAPER or LIVE as before, no word of a rule", () => {
  const std = readFileSync(join(SRC, "pages/LotsOnlySettings.jsx"), "utf8"), row = /^ {2}EMC_V1: .*$/m.exec(std)[0];
  eq([/paths: \["lots"\]/.test(row), /paths: \[[^\]]*,/.test(row), /helper: "([^"]+)"/.exec(row)[1]], [true, false, "For every trade it takes. 1 lot = 65 NIFTY units, or 25 Sensex units."], "the lots field");
  if (!/const NO_TWIN = \[[^\]]*"EMC_V1"/.test(std) || !std.includes('modes={NO_TWIN.includes(id) ? ["OFF", "PAPER", "LIVE"] : undefined}') || !std.includes('NO_TWIN.includes(id) ? "" : "PAPER + LIVE: both. "')) throw new Error("the three modes and their words");
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
