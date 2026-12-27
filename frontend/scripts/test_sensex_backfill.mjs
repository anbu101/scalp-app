// SENSEX_BACKFILL_20261227 — the words of the Sensex backfill card, and that the Backfill page shows the card. TC-SNX-0022…0024
// Run: node frontend/scripts/test_sensex_backfill.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const V = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "pages/backtest/sensexBackfillText.js")).toString("base64")}`);
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };

tc("TC-SNX-0022", "the card says from which day weekly options exist when the chosen dates start earlier, and nothing when they do not", () => {
  eq(V.SENSEX_WEEKLY_FROM, "2023-05-15");
  eq([V.sensexDay("2023-05-15"), V.sensexDay("2026-12-04"), V.sensexDay("nonsense"), V.sensexDay(null)], ["15 May 2023", "4 Dec 2026", "", ""]);
  eq(V.sensexRangeNote("2021-09-22", "2026-12-25", true), "Sensex weekly options exist from 15 May 2023: before that day only the index is fetched.");
  eq(V.sensexRangeNote("2021-09-22", "2022-12-30", true), "Sensex weekly options exist from 15 May 2023: this range has none.");
  eq([V.sensexRangeNote("2023-05-15", "2026-12-25", true), V.sensexRangeNote("2021-09-22", "2026-12-25", false), V.sensexRangeNote("", "2026-12-25", true)], ["", "", ""]);
});
tc("TC-SNX-0023", "at the end the card says in one line what was stored and that the expiry dates fit", () => {
  eq(V.sensexDoneText({ spot: { rows_upserted: 7500 }, options: { rows_upserted: 315000, days_covered: 20, expiries: ["a", "b"], pieces_skipped_done: 0 }, label_check: { checked: 1, suspect: [] } }),
     "Done · index 7,500 candles · weekly options 3,15,000 candles / 20 days / 2 expiries · expiry dates checked on 1 contract, all fit");
  eq(V.sensexDoneText({ spot: { rows_upserted: 1, after_close_left_out: 1234 } }), "Done · index 1 candle (1,234 outside 09:15 to 15:29 left out)");
  eq(V.sensexDoneText({ options: { rows_upserted: 10, days_covered: 1, expiries: ["a"], pieces_skipped_done: 42 }, label_check: { checked: 3, suspect: [{}] } }),
     "Done · weekly options 10 candles / 1 day / 1 expiry / 42 pieces already there · expiry dates checked on 3 contracts");
  eq(V.sensexDoneText(null), "");
  eq([V.sensexProgress("spot · 3 of 131 requests"), V.sensexProgress("weekly options · 1 of 2 requests"), V.sensexProgress(null)], ["index · 3 of 131 requests", "weekly options · 1 of 2 requests", ""]);
  eq([V.sensexGb(0), V.sensexGb(0.05), V.sensexGb(0.1), V.sensexGb(1)], ["under 0.1", "under 0.1", "0.1", "1"]);
});
tc("TC-SNX-0024", "an expiry date that does not fit, and requests that failed, are said in plain words", () => {
  eq(V.sensexSuspectText([{ expiry: "2025-09-02", why: "still 0.80% of spot in time value at its last minute" }]),
     "1 expiry date may be named wrongly, so do not trust a backtest across it yet: 2 Sep 2025 (still 0.80% of spot in time value at its last minute)");
  ok(V.sensexSuspectText(Array.from({ length: 8 }, (_, i) => ({ expiry: `2025-09-0${i + 1}`, why: "x" }))).startsWith("8 expiry dates may be named wrongly, so do not trust a backtest across them yet: 1 Sep 2025 (x); "));
  ok(V.sensexSuspectText(Array.from({ length: 8 }, () => ({ expiry: "2025-09-02", why: "x" }))).endsWith(" …"));
  eq([V.sensexSuspectText([]), V.sensexSuspectText(null), V.sensexFailedText([]), V.sensexFailedText(undefined)], ["", "", "", ""]);
  eq(V.sensexFailedText(["WEEK 2024-06-10..2024-06-11 ATM+1 CE: Dhan error DH-905"]), "1 request failed. Press the button again to fetch it. First: WEEK 2024-06-10..2024-06-11 ATM+1 CE: Dhan error DH-905");
  ok(V.sensexFailedText(["a", "b"]).startsWith("2 requests failed. Press the button again to fetch them. First: a"));
});
tc("TC-SNX-0024", "the Backfill page shows the card below the BankNifty one, with the Dhan credentials state, and refreshes the data list when it ends", () => {
  const page = readFileSync(join(SRC, "pages/Backtest.jsx"), "utf8");
  ok(page.includes('import SensexBackfillCard from "./backtest/SensexBackfillCard";'));
  const use = page.slice(page.indexOf("<SensexBackfillCard"));
  ok(/credsSet=\{!!dhanStatus\?\.creds_set\}/.test(use.slice(0, 400)) && /onDone=\{loadInventory\}/.test(use.slice(0, 400)));
  ok(page.indexOf("<SensexBackfillCard") > page.indexOf("<BankNiftyBackfillCard") && page.indexOf("<SensexBackfillCard") < page.indexOf("<CompactHistoryCard") && page.indexOf("<CompactHistoryCard") < page.indexOf("BACKFILL_PAGE END"));
  const card = readFileSync(join(SRC, "pages/backtest/SensexBackfillCard.jsx"), "utf8");
  ok(card.includes('useState(SENSEX_WEEKLY_FROM)') && !/monthly"?\s*[:=]/i.test(card.replace(/Monthly options trade too little/, "")), "opens on the first weekly day; no monthly tick");
  ok(card.includes('from "../../components/kit/ui"') && !/confirm\(|alert\(/.test(card), "shared buttons and message lines");
});
console.log(`\n${fail ? `${fail} FAILED` : "ALL PASS"} (${pass} checks)`);
process.exit(fail ? 1 : 0);
