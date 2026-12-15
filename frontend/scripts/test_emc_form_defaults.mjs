// frontend/scripts/test_emc_form_defaults.mjs — ── EMC_FORM_EDE_20261215 ── TC-EMC-0051…0055
// Ember's Backtest form starts with Edition E (Bible EMC_V1_Ember_Bible_EdE_20261212.pdf); a form saved
// before the change moves to Edition E once, keeping lots, lot size and DTE × lots.
//   node frontend/scripts/test_emc_form_defaults.mjs
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const tmp = mkdtempSync(join(tmpdir(), "emcform_"));
writeFileSync(join(tmp, "m.mjs"), readFileSync(join(HERE, "..", "src", "strategies", "emc", "emcFormDefaults.js"), "utf8"));
const { emcFormFromSaved: F, EMC_FORM_DEFAULTS: D } = await import(pathToFileURL(join(tmp, "m.mjs")).href);
rmSync(tmp, { recursive: true, force: true });

let fails = 0, ok = 0;
const check = (name, got, want) => {
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g === w) { ok++; console.log("  PASS  " + name); }
  else { fails++; console.log("  FAIL  " + name + "  [got " + g + ", want " + w + "]"); }
};
const pick = (o, ks) => ks.map((k) => o[k]);
const E = ["fast", "slow", "sl", "tp", "cutoff", "eod", "maxLoss", "skipFrom", "skipTo", "blkNoEntry", "armHyst", "rearmTp", "expSl", "expCutoff", "selMin", "selMax", "selPick", "leg"];
const BIBLE = [7, 20, 31, 100, "14:00", "15:15", 4, "09:30", "11:00", true, 0.0075, true, 18, "13:15", 150, 200, "highest", "BUY"];

check("TC-EMC-0051 nothing saved → the Edition E form of the Bible (EMA 7/20, SL 31 / TP 100, cutoff 14:00, 4 losing trades, no arming 09:30–11:00 and no entries in it, arm delay 0.0075 %, re-arm after TP, expiry day SL 18 / 13:15)",
  pick(F(null), E), BIBLE);
check("TC-EMC-0052 an old saved form (EMA 9/21, SL 20 / TP 40, 14:30, no blackout, 3 lots, DTE 0:0) → Edition E rules, lots 3 and DTE × lots kept",
  [...pick(F({ fast: 9, slow: 21, sl: 20, tp: 40, cutoff: "14:30", maxLoss: 0, skipFrom: "", skipTo: "", lots: 3, lotSize: 0, dteMult: "0:0" }), E), F({ lots: 3, dteMult: "0:0" }).lots, F({ lots: 3, dteMult: "0:0" }).dteMult],
  [...BIBLE, 3, "0:0"]);
check("TC-EMC-0053 a form already on Edition E keeps the user's later edits (SL 25, blackout off)",
  pick(F({ ...D, ed: "E", sl: 25, skipFrom: "", skipTo: "" }), ["sl", "skipFrom", "skipTo", "tp"]), [25, "", "", 100]);
check("TC-EMC-0054 the moved form carries the stamp, so the move happens once",
  [F({}).ed, F({ sl: 20 }).ed, F(F({ sl: 20 })).sl], ["E", "E", 31]);
check("TC-EMC-0055 junk in storage (array, string, number) → the Edition E form",
  [pick(F([1, 2]), E), pick(F("x"), E), pick(F(7), E)], [BIBLE, BIBLE, BIBLE]);

console.log(`\n${ok} passed, ${fails} failed`);
process.exit(fails ? 1 : 0);
