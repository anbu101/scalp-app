// frontend/scripts/test_tsg_bank_per_lot.mjs — ── TSG2_BANK_PER_LOT_20261219 ── TC-TSG2-0074…0080 (DEF-225, TD-304)
// The Backtest form takes the Tigris / Tigris 2 profit bank PER LOT, as live's Settings field does, and sends
// the runner mtm_bank_per_lot. A form the browser saved with a run total is converted once.
//   node frontend/scripts/test_tsg_bank_per_lot.mjs
// The helpers need nothing installed; the last case compiles the two edited pages and is skipped with a note
// where frontend/node_modules (esbuild) is absent.
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = join(HERE, "..", "src", "pages");
const tmp = mkdtempSync(join(tmpdir(), "tsgbank_"));
writeFileSync(join(tmp, "m.mjs"), readFileSync(join(SRC, "backtest", "tsgBankPerLot.js"), "utf8"));
const { tsgBankLotFromSaved: F, tsgBankText: T, tsgBankFieldLabel: L, tsgSellLots: N, TSG2_BANK_PER_LOT } =
  await import(pathToFileURL(join(tmp, "m.mjs")).href);
rmSync(tmp, { recursive: true, force: true });

let fails = 0, ok = 0;
const check = (name, got, want) => {
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g === w) { ok++; console.log("  PASS  " + name); }
  else { fails++; console.log("  FAIL  " + name + "  [got " + g + ", want " + w + "]"); }
};
const legs = (n, wing = n) => [
  { id: "L1", action: "SELL", opt_type: "CE", lots: n, premium_max: 120 },
  { id: "L2", action: "SELL", opt_type: "PE", lots: n, premium_max: 120 },
  { id: "L3", action: "BUY", opt_type: "CE", lots: wing, premium_max: 5 },
  { id: "L4", action: "BUY", opt_type: "PE", lots: wing, premium_max: 5 },
];
const V2 = (saved) => F(saved, "TSG_V2", legs(10), TSG2_BANK_PER_LOT);
const V1 = (saved) => F(saved, "TSG_V1", legs(1), 0);

check("TC-TSG2-0074 nothing saved → Tigris 2 starts at ₹3,500 a lot, Tigris at 0 (off); junk in storage the same",
  [V2({}), V2(null), V2([1, 2]), V2("x"), V1({}), V1(null), TSG2_BANK_PER_LOT], [3500, 3500, 3500, 3500, 0, 0, 3500]);

check("TC-TSG2-0075 a Tigris 2 form saved with the old Edition total ₹35,000 becomes ₹3,500 a lot at 2, 3, 5 and 10 saved lots (never ₹17,500 a lot)",
  [2, 3, 5, 10].map((n) => V2({ bankTarget: 35000, legs: legs(n) })), [3500, 3500, 3500, 3500]);

check("TC-TSG2-0076 any other saved total is divided by the saved SELL lots, whole rupees: ₹7,000 at 2 lots → 3,500; ₹45,000 at 10 → 4,500; ₹10,000 at 3 → 3,333; ₹20,000 with 5 SELL and 10 wing lots → 4,000; no saved legs → the form's 10 lots; Tigris ₹35,000 at 5 lots → 7,000; 0 stays off",
  [V2({ bankTarget: 7000, legs: legs(2) }), V2({ bankTarget: 45000, legs: legs(10) }), V2({ bankTarget: 10000, legs: legs(3) }),
   V2({ bankTarget: 20000, legs: legs(5, 10) }), V2({ bankTarget: 30000 }), V1({ bankTarget: 35000, legs: legs(5) }),
   V2({ bankTarget: 0, legs: legs(2) }), V2({ bankTarget: -7000, legs: legs(2) }), V2({ bankTarget: 7000, legs: legs(0) })],
  [3500, 4500, 3333, 4000, 3000, 7000, 0, 3500, 0]);

check("TC-TSG2-0077 a per-lot figure already saved is kept as it is, also 0 and beside an old total; a blank one counts as not saved",
  [V2({ bankPerLot: 4000, bankTarget: 35000, legs: legs(2) }), V2({ bankPerLot: 0, bankTarget: 35000 }), V2({ bankPerLot: 2750 }),
   V2({ bankPerLot: "", bankTarget: 7000, legs: legs(2) }), V1({ bankPerLot: 1200 })],
  [4000, 0, 2750, 3500, 1200]);

check("TC-TSG2-0078 the run chips: a run with the bank per lot reads ₹3500/lot, an older run its total ₹35000, off reads nothing; per lot 0 is off even beside a total",
  [T({ mtm_bank_per_lot: 3500 }), T({ mtm_bank_target: 35000 }), T({ mtm_bank_per_lot: 3500, mtm_bank_target: 35000 }),
   T({ mtm_bank_per_lot: 0, mtm_bank_target: 35000 }), T({ mtm_bank_target: 0 }), T({}), T(null), T({ mtm_bank_per_lot: "", mtm_bank_target: 7000 })],
  ["₹3500/lot", "₹35000", "₹3500/lot", null, null, null, null, "₹7000"]);

check("TC-TSG2-0079 the field's label shows what the per-lot figure comes to at the legs' SELL lots (₹3,500 → ₹7,000 @ 2L, ₹35,000 @ 10L), and no total when off",
  [L(3500, legs(2)), L(3500, legs(10)), L(3500, legs(5, 10)), L(0, legs(2)), L(3500, legs(0)), N(legs(3)), N(null)],
  ["Bank target ₹ per lot (0 = off) → ₹7,000 @ 2L", "Bank target ₹ per lot (0 = off) → ₹35,000 @ 10L",
   "Bank target ₹ per lot (0 = off) → ₹17,500 @ 5L", "Bank target ₹ per lot (0 = off)", "Bank target ₹ per lot (0 = off)", 3, 0]);

// TC-TSG2-0080: the pages themselves
const bt = readFileSync(join(SRC, "Backtest.jsx"), "utf8");
const rc = readFileSync(join(SRC, "backtest", "RunComparison.jsx"), "utf8");
const v2def = bt.slice(bt.indexOf("  TSG_V2: { entryTime"), bt.indexOf("const tsgLsKey"));
let built = "esbuild not installed here: compile not checked";
try {
  const esbuild = createRequire(join(HERE, "..", "package.json"))("esbuild");
  for (const src of [bt, rc]) esbuild.transformSync(src, { loader: "jsx" });
  built = "compiled";
} catch (e) {
  if (e && e.code !== "MODULE_NOT_FOUND") built = "COMPILE ERROR " + String(e.message || e).slice(0, 300);
}
console.log("        (" + built + ")");
check("TC-TSG2-0080 the Backtest form sends the runner mtm_bank_per_lot and no run-total key, saves bankPerLot, starts Tigris 2 at 3,500 a lot, converts a saved total when the form loads and when the strategy changes, and both pages still compile",
  [bt.includes("mtm_bank_per_lot: Math.abs(Number(tsgBankLot)) || 0,"), /mtm_bank_target\s*:/.test(bt), bt.includes("bankPerLot: tsgBankLot,"),
   v2def.includes("bankPerLot: 3500,") && !v2def.includes("bankTarget"), (bt.match(/tsgBankLotFromSaved\(/g) || []).length,
   bt.includes("tsgBankTarget"), rc.includes("tsgBankText(r.config)"), !built.startsWith("COMPILE ERROR")],
  [true, false, true, true, 2, false, true, true]);

console.log(`\n${ok} passed, ${fails} failed`);
process.exit(fails ? 1 : 0);
