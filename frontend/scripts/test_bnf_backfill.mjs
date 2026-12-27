// BNF_BACKFILL_20261225 — the words of the BankNifty backfill card, and that the Backfill page shows the card. TC-BNF-0025, 0039, 0049
// Run: node frontend/scripts/test_bnf_backfill.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const V = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "pages/backtest/bnfBackfillText.js")).toString("base64")}`);
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };

tc("TC-BNF-0025", "an error from the backend is shown as its words, not as JSON; other text is left alone", () => {
  eq(V.bnfErrorText(new Error('{"detail":"Only 1.2 GB is free on the disk"}')), "Only 1.2 GB is free on the disk");
  eq([V.bnfErrorText(new Error("Failed to fetch")), V.bnfErrorText("{broken"), V.bnfErrorText(null)], ["Failed to fetch", "{broken", ""]);
});
tc("TC-BNF-0025", "the progress line says what is being fetched, how far it is and about how long is left", () => {
  eq(V.bnfProgressLabel(null), "starting…");
  eq(V.bnfProgressLabel({ phase: "check" }), "checking the expiry dates…");
  eq(V.bnfProgressLabel({ phase: "spot", done: 3, planned: 131, rows: 9000, chunk: "2026-12-01..2026-12-14" }, 30), "spot · 3 of 131 requests · 9,000 candles · 2026-12-01..2026-12-14 · about a minute left");
  const l = V.bnfProgressLabel({ phase: "options", series: "weekly", done: 1200, planned: 4914, rows: 1234567, chunk: "a..b" }, 7200);
  ok(l.startsWith("weekly options · 1,200 of 4,914 requests · 12,34,567 candles") && l.endsWith("about 2.0 hours left"), l);
  eq([V.bnfTimeLeft(null), V.bnfTimeLeft(600), V.bnfTimeLeft(5400)], ["", "about 10 min left", "about 1.5 hours left"]);
});
tc("TC-BNF-0049", "while Dhan cannot be reached the progress line says so in place of the time left (BACKFILL_OUTAGE_20261227)", () => {
  const p = { phase: "options", series: "weekly", done: 7930, planned: 23814, rows: 4676694, chunk: "2025-10-13..2025-10-14", asked: 7930, waited_s: 200 };
  eq(V.bnfProgressLabel({ ...p, waiting_s: 200, wait_max_s: 1800 }, 14000), "weekly options · 7,930 of 23,814 requests · 46,76,694 candles · 2025-10-13..2025-10-14 · Dhan not reachable for 3 of 30 min: still trying");
  eq(V.bnfProgressLabel({ ...p, waiting_s: 12, wait_max_s: 1800 }, 14000).split(" · ").pop(), "Dhan not reachable: trying again");
  eq(V.bnfProgressLabel(p, 14000).split(" · ").pop(), "about 3.9 hours left");
  eq(V.bnfProgressLabel({ phase: "spot", done: 1, planned: 4, rows: 0, chunk: "a..b", waiting_s: 0, wait_max_s: 1800 }, null), "spot · 1 of 4 requests · 0 candles · a..b · Dhan not reachable: trying again");
  eq([V.bnfWaiting(null), V.bnfWaiting({}), V.bnfWaiting({ waiting_s: 59 }), V.bnfWaiting({ waiting_s: 61 }), V.bnfWaiting({ waiting_s: 1799, wait_max_s: 1800 })],
     ["", "", "Dhan not reachable: trying again", "Dhan not reachable for 1 min: still trying", "Dhan not reachable for 29 of 30 min: still trying"]);
});
tc("TC-BNF-0039", "before the start the card says about how long a first run of the range takes (BNF_TWO_DAY_20261226)", () => {
  eq([V.bnfPlanTime({ est_hours: 9.4 }), V.bnfPlanTime({ est_hours: 0.5 }), V.bnfPlanTime({ est_hours: 0 }), V.bnfPlanTime({}), V.bnfPlanTime(null)],
     [", about 9.4 hours", ", about 30 minutes", "", "", ""]);
  const card = readFileSync(join(SRC, "pages/backtest/BankNiftyBackfillCard.jsx"), "utf8");
  ok(card.includes("GB{bnfPlanTime(plan)} (an estimate)"));
});
tc("TC-BNF-0025", "the Backfill page shows the card, with the Dhan credentials state, and refreshes the data list when it ends", () => {
  const page = readFileSync(join(SRC, "pages/Backtest.jsx"), "utf8");
  ok(page.includes('import BankNiftyBackfillCard from "./backtest/BankNiftyBackfillCard";'));
  const use = page.slice(page.indexOf("<BankNiftyBackfillCard"));
  ok(/credsSet=\{!!dhanStatus\?\.creds_set\}/.test(use) && /onDone=\{loadInventory\}/.test(use) && /busy=\{dhanRunning \|\| spotRunning \|\| stockRunning\}/.test(use));
  ok(page.indexOf("<BankNiftyBackfillCard") < page.indexOf("BACKFILL_PAGE END") && page.indexOf("<BankNiftyBackfillCard") > page.indexOf("STOCK_BACKFILL_UI ── any F&O stock"));
});
console.log(`\n${fail ? `${fail} FAILED` : "ALL PASS"} (${pass} checks)`);
process.exit(fail ? 1 : 0);
