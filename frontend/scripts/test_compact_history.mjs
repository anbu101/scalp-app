// COMPACT_CANDLES_20261225 — the words of the "Make history smaller" card, and that the Backfill page shows the card. TC-CMP-0022
// Run: node frontend/scripts/test_compact_history.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const V = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "pages/backtest/compactText.js")).toString("base64")}`);
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };
const usual = { file: "backtest.db", format: "usual", size_gb: 6.38, candles: 27721339, est_after_gb: 2.8, need_gb: 3.3, need_shrink_gb: 9.2, free_gb: 12 };

tc("TC-CMP-0022", "a file's row says its size now, its size after, and what is in the way", () => {
  eq(V.cmpRow(usual, null), { text: "6.38 GB · 2,77,21,339 candles · would be about 2.8 GB.", can: true });
  const tight = V.cmpRow({ ...usual, free_gb: 5 }, null);
  ok(tight.can && tight.text.includes("needs 9.2 GB free") && tight.text.includes("left for later"), tight.text);
  const none = V.cmpRow({ ...usual, free_gb: 2 }, null);
  ok(!none.can && none.short && none.text.endsWith("Needs 3.3 GB free while it runs; 2 GB is free."), none.text);
  const wait = V.cmpRow(usual, "a backtest");
  ok(!wait.can && wait.text.endsWith("Wait until a backtest has finished."), wait.text);
  eq(V.cmpRow({ error: "database is locked" }, null), { text: "could not be read: database is locked", can: false });
  eq(V.cmpRow(null, null), { text: "", can: false });
});
tc("TC-CMP-0022", "a file already in the smaller format has no button; freed room can be given back when the disk allows", () => {
  const done = V.cmpRow({ file: "backtest.db", format: "compact", size_gb: 2.8, candles: 100, reclaim_gb: 0, reclaim_need_gb: 6.9, free_gb: 12 }, null);
  ok(done.done && !done.can && !done.reclaim && done.text.endsWith("already in the smaller format"), done.text);
  const back = V.cmpRow({ file: "backtest.db", format: "compact", size_gb: 8.3, candles: 100, reclaim_gb: 5.5, reclaim_need_gb: 6.9, free_gb: 12 }, null);
  ok(back.reclaim && back.text.includes("5.5 GB of it is freed room that can go back to the disk"), back.text);
  const full = V.cmpRow({ file: "backtest.db", format: "compact", size_gb: 8.3, candles: 100, reclaim_gb: 5.5, reclaim_need_gb: 6.9, free_gb: 4 }, null);
  ok(!full.reclaim && full.text.includes("needs 6.9 GB free (4 GB is free)"), full.text);
  ok(!V.cmpRow({ format: "compact", reclaim_gb: 5.5, reclaim_need_gb: 6.9, free_gb: 12 }, "a backtest").reclaim);
});
tc("TC-CMP-0022", "the progress line names the step, and the end says what was checked and what it saved", () => {
  eq(V.cmpProgressLabel(null), "starting…");
  eq(V.cmpProgressLabel({ phase: "copy", done: 400000, planned: 27721339 }), "step 1 of 4 · copying 4,00,000 of 2,77,21,339 candles (the old ones are untouched)");
  ok(V.cmpProgressLabel({ phase: "check", done: 1, planned: 2 }).startsWith("step 2 of 4 · checking 1 of 2 candles"));
  ok(V.cmpProgressLabel({ phase: "swap" }).startsWith("step 3 of 4") && V.cmpProgressLabel({ phase: "shrink" }).startsWith("step 4 of 4"));
  eq(V.cmpDoneText({ converted: true, candles: 27721339, before_gb: 6.38, after_gb: 2.8, shrunk: true, seconds: 540 }), "Done in 9 min: all 2,77,21,339 candles checked identical, 6.38 GB is now 2.8 GB.");
  ok(V.cmpDoneText({ converted: true, candles: 5, before_gb: 6.38, after_gb: 8.3, shrunk: false, seconds: 30 }).includes("keeps its old size for now"));
  eq([V.cmpDoneText({ shrunk_only: true, before_gb: 8.3, after_gb: 2.8 }), V.cmpDoneText({ already: true }), V.cmpDoneText(null)], ["Done: 8.3 GB is now 2.8 GB.", "This file is already in the smaller format.", ""]);
  eq([V.cmpFileName("backtest.db"), V.cmpFileName("corpus/BANKNIFTY.db")], ["Main history (backtest.db)", "BANKNIFTY"]);
  eq([V.cmpErrorText(new Error('{"detail":"Wait until a backtest has finished, then press the button again"}')), V.cmpErrorText("x")], ["Wait until a backtest has finished, then press the button again", "x"]);
});
tc("TC-CMP-0022", "the Backfill page shows the card under the BankNifty card, asks once before it starts, and refreshes the data list when it ends", () => {
  const page = readFileSync(join(SRC, "pages/Backtest.jsx"), "utf8");
  ok(page.includes('import CompactHistoryCard from "./backtest/CompactHistoryCard";'));
  const at = page.indexOf("<CompactHistoryCard");
  ok(at > page.indexOf("<BankNiftyBackfillCard") && at < page.indexOf("BACKFILL_PAGE END"));
  ok(/onDone=\{loadInventory\}/.test(page.slice(at, at + 300)));
  const card = readFileSync(join(SRC, "pages/backtest/CompactHistoryCard.jsx"), "utf8");
  ok(card.includes("Yes, start") && card.includes("setAsking(f.file)") && card.includes("keep a copy of the file somewhere else first"));
});
console.log(`\n${fail ? "FAILED" : "ALL PASS"} (${pass} passed, ${fail} failed)`);
process.exit(fail ? 1 : 0);
