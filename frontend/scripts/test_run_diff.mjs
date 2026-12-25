// frontend/scripts/test_run_diff.mjs — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 27) what tells backtest runs apart (pages/backtest/runDiff.js):
//   TC-UIBT-0006…0013
//   node frontend/scripts/test_run_diff.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src", "pages", "backtest");
const { differing, keyWords, partsOfLine, partsText, runDiffs, valueWords } = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "runDiff.js")).toString("base64")}`);
let pass = 0, fail = 0;
const eq = (id, name, got, want) => {
  const a = JSON.stringify(got), b = JSON.stringify(want);
  if (a === b) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}  [got ${a}, want ${b}]`); }
};
const run = (id, group, config) => ({ id, group, config });
const said = (m, id) => { const d = m.get(id); return [d.state, partsText(d.parts)]; };
const leg = (id, sl) => ({ id, action: "SELL", opt_type: id === "L1" ? "CE" : "PE", sl_val: sl, lots: 10 });

let m = runDiffs([run("a", "VET", { sl_pct: 30, tp_pct: 60, lots: 10 }), run("b", "VET", { sl_pct: 40, tp_pct: 60, lots: 10 })]);
eq("TC-UIBT-0006", "only the setting that differs is named", [said(m, "a"), said(m, "b")], [["differs", "SL % 30"], ["differs", "SL % 40"]]);

m = runDiffs([run("a", "VET", { sl_pct: 30 }), run("b", "VET", { sl_pct: 30, parallel_workers: 4, quantity: 650 }), run("c", "IC4", { sl_pct: 42 })]);
eq("TC-UIBT-0007", "equal runs say so, whatever computed them; another strategy never counts as a difference",
  [said(m, "a"), said(m, "b"), said(m, "c")], [["same", ""], ["same", ""], ["only", ""]]);

m = runDiffs([run("a", "V", { lots: 5, sl_pct: 30 }), run("b", "V", { lots: 10, sl_pct: 31 }), run("c", "V", { lots: 10, sl_pct: 32 })]);
eq("TC-UIBT-0008", "the setting with the most values leads", [said(m, "a")[1], said(m, "c")[1]], ["SL % 30 · Lots 5", "SL % 32 · Lots 10"]);

m = runDiffs([run("a", "V", { sl_pct: 30 }), run("b", "V", { sl_pct: 30, flip_guard: false, min_premium: 0, note: "" }), run("c", "W", { sl_pct: 30 }), run("d", "W", { sl_pct: 31, min_premium: 30 })]);
eq("TC-UIBT-0009", "a run saved before a setting existed equals one with the setting off; switched on, it is a difference and the other run says it has none",
  [said(m, "a"), said(m, "b"), said(m, "c"), said(m, "d")], [["same", ""], ["same", ""], ["differs", "SL % 30 · Min premium not set"], ["differs", "Min premium 30 · SL % 31"]]);

m = runDiffs([run("a", "IC4", { legs: [leg("L1", 42), leg("L2", 42)] }), run("b", "IC4", { legs: [leg("L1", 42), leg("L2", 50)] })]);
eq("TC-UIBT-0010", "of the legs only the one setting of the one leg that differs", [said(m, "a")[1], said(m, "b")[1]], ["Leg L2: SL value 42", "Leg L2: SL value 50"]);

eq("TC-UIBT-0011", "names and values in words, also for a strategy this page does not know",
  [["legs.L2.tp_val", "mtm_sl_per_lot", "noon_be_pct", "risk_reward_ratio", "s1.main.premium_max", "adj_buy_ce_max"].map(keyWords), valueWords("x", ["a", 2, true]), valueWords("entry_conditions", ["COND1", "COND3"]), valueWords("x", false), partsOfLine("SL40 TP80 · — · noExp").length],
  [["Leg L2: TP value", "MTM SL per lot", "Noon break-even %", "R:R", "S1 main: premium max", "Adj buy CE max"], "a, 2, on", "C1+C3", "off", 2]);

const many = Array.from({ length: 300 }, (_, i) => run(`r${i}`, i % 2 ? "A" : "B", Object.fromEntries(Array.from({ length: 40 }, (_x, k) => [`s${k}`, k === 7 ? i + 1 : "x"]))));
m = runDiffs(many);
eq("TC-UIBT-0012", "a long list: in 300 runs of two strategies each run names the one setting that is its own", [said(m, "r3")[1], said(m, "r298")[1], m.size, differing(many).keys.get("A").length], ["S7 4", "S7 299", 300, 1]);

m = runDiffs([run("a", "BRK", { lots: 5 }), run("b", "BRK", { lots: 5, dte_lot_mult: { 1: 0, 2: 0 } }), run("c", "VET", { lots: 5, dte_lot_mult: {} }), run("d", "VET", { lots: 5 }),
  run("e", "TMA", { atm_offset_by_dte: { "4+": -3 } }), run("f", "TMA", { atm_offset_by_dte: { 0: 0, "4+": -3 } })]);
eq("TC-UIBT-0046", "0 in a table by days to expiry is a rule of its own (no trade that day): it differs from a missing day; an empty table is no table",
  [said(m, "a")[0], said(m, "b")[1].split(" · ").length, said(m, "c")[0], said(m, "d")[0], said(m, "e")[0], said(m, "f")[0]], ["differs", 2, "same", "same", "differs", "differs"]);

m = runDiffs([run("a", "VET", { warmup_sessions: 10 }), run("b", "VET", { warmup_sessions: 1 })]);
eq("TC-UIBT-0047", "the warm-up sessions count: they feed the averages of the first days", [said(m, "a")[1], said(m, "b")[1]], ["Warmup sessions 10", "Warmup sessions 1"]);

const before = [run("a", "V", { sl_pct: 30, legs: [leg("L1", 1)], quantity: 65 }), run("b", "V", { sl_pct: 31, legs: [leg("L1", 2)] })], copy = JSON.stringify(before);
runDiffs(before);
eq("TC-UIBT-0013", "the runs themselves are not changed", JSON.stringify(before) === copy, true);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
