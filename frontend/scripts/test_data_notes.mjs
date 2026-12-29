// frontend/scripts/test_data_notes.mjs — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) TC-SPH-0439, TC-SPH-0440
//   node frontend/scripts/test_data_notes.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src", "pages");
const read = (p) => readFileSync(join(SRC, p), "utf8");
let pass = 0, fail = 0;
const check = (id, what, ok, note = "") => { ok ? pass++ : fail++; console.log(`  ${ok ? "PASS" : "FAIL"}  ${id} ${what}${ok ? "" : `  [${note}]`}`); };
const V = await import(`data:text/javascript,${encodeURIComponent(read("backtest/notesText.js"))}`);

const A = 'BankNifty candles are missing for 28 and 29 Dec 2026. The range break was judged on two indexes, so these days can differ.';
const B = "Sphinx asked for a trade on the evening of 29 Dec 2026. It is left out: the session it would be sold in is not stored.";
const page = read("Backtest.jsx");
const esc = new Function(`${page.match(/function csvEscape[\s\S]*?\n}/)[0]}; return csvEscape;`)();
const buildCsv = new Function("csvEscape", "notesCsv", "fmtTs", "netOf", "fibPointsByYear", "fibPointsByRule", `${page.match(/function buildCsv[\s\S]*?\n}\n/)[0]}; return buildCsv;`)(esc, V.notesCsv, String, (t) => t.net_pnl, () => [], () => []);
const sum = { total_trades: 0, wins: 0, losses: 0 };
const csv = buildCsv([], sum, null, "SNX_V1", { lots: 10 }, { data_notes: [A, B], sessions: 2 }).split("\n");
const at = csv.indexOf("DATA NOTES");
check("TC-SPH-0439", "the CSV names the days without candles under DATA NOTES, a sentence a line, before the settings; a run over whole days has no such part",
  at > csv.indexOf("SUMMARY") && at < csv.indexOf("CONFIG") && csv[at + 1] === `"${A}"` && csv[at + 2] === B && csv[at + 3] === ""
  && csv.filter((x) => x.includes("28 and 29 Dec")).length === 1 && !buildCsv([], sum, null, "SNX_V1", { lots: 10 }, { sessions: 2 }).includes("DATA NOTES"), csv.slice(at, at + 4).join(" / "));
check("TC-SPH-0440", "the result shows the sentences also when there was not one trade; a missing day is a warning, a left-out evening trade only a remark",
  V.notesTitle([A, B]) === "Some market data is missing." && V.notesTitle([B]) === "Good to know." && V.notesOf(null).length === 0 && V.notesOf({ data_notes: "x" }).length === 0
  && ["SphinxBacktest", "BeaconBacktest"].every((f) => read(`backtest/${f}.jsx`).includes("if (!legs.length) return <DataNotes diag={diag} />;"))
  && ["SphinxLegs", "BeaconLegs"].every((c) => page.includes(`<${c} trades={trades} Card={Card} diag={runDiagOf(s)} />`)));
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
