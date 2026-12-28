// frontend/scripts/test_trades_period.mjs — ── UI_TRADES_20261225 ── (TD-359)
// The periods of Trades and Analytics (components/trades/period.js) and the colour of each strategy (strategies/displayNames.js).
// Run: node frontend/scripts/test_trades_period.mjs   (or scripts/run_suites.py)
import { readFileSync } from "node:fs";
const load = (f) => import(`data:text/javascript;base64,${readFileSync(new URL(f, import.meta.url)).toString("base64")}`);
const N = await load("../src/strategies/displayNames.js");
let ok = 0, bad = 0;
const check = (name, cond, detail) => { if (cond) { ok++; console.log(`  PASS  ${name}`); } else { bad++; console.log(`  FAIL  ${name}${detail === undefined ? "" : `  [${JSON.stringify(detail)}]`}`); } };

console.log("Colours");
const ids = Object.keys(N.STRATEGY_COLOR), hex = Object.values(N.STRATEGY_COLOR);
check("TC-UITRD-0029 every strategy the app can run has a colour of its own, no two the same",
  ["IC_V1", "IC_V2", "IC_V3", "IC_V4", "TSG_V1", "TSG_V2", "TMA_V1", "TMA_V2", "VET_V1", "ORB_V1", "EMC_V1", "BRK_V1", "BB_V1", "BB_V2", "HA_V1", "SCALP_V1", "SCALP_V3", "SCALP_V5", "STFC_V1", "FIB_V1"]
    .every((s) => ids.includes(s)) && new Set(hex).size === hex.length && hex.every((h) => /^#[0-9a-f]{6}$/.test(h)), { ids, hex });
check("TC-UITRD-0029 a colour named by the design is that colour, an unknown strategy is grey",
  N.stratColor("IC_V2") === "#6366f1" && N.stratColor("VET_V1") === "#f651a8" && N.stratColor("TMA_V2") === "#c084fc" && N.stratColor("OLD_ONE") === "#94a3b8" && N.stratColor(undefined) === "#94a3b8");

console.log("Periods");
const P = await load("../src/components/trades/period.js");
const at = (s) => Date.parse(`${s}:00+05:30`) / 1000, same = (a, b) => JSON.stringify(a) === JSON.stringify(b), now = at("2026-12-24T00:40");   // a Thursday, 40 minutes into the day in India
const r = (k, dates, n = now) => P.periodRange(k, dates, n);
check("TC-UITRD-0031 today, yesterday, this week, this month and all start at midnight in India, whatever the computer's zone (this run: TZ=" + (process.env.TZ || "local") + ")",
  same(r("today"), { from: at("2026-12-24T00:00"), to: null }) && same(r("yesterday"), { from: at("2026-12-23T00:00"), to: at("2026-12-24T00:00") }) && r("week").from === at("2026-12-23T00:00")
  && r("month").from === at("2026-12-01T00:00") && same(r("all"), { from: null, to: null }), ["today", "yesterday", "week", "month", "all"].map((k) => r(k)));
// ── UI_CHECK_20261228 ── (DEF-358) the expiry week
check("TC-UITRD-0031 this week starts on the Wednesday after the last expiry: from Wednesday to Tuesday the same day, on Wednesday that day itself", [23, 24, 25, 26, 27, 28, 29].every((d) => r("week", {}, at(`2026-12-${d}T12:00`)).from === at("2026-12-23T00:00")) && r("week", {}, at("2026-12-30T00:01")).from === at("2026-12-30T00:00") && r("week", {}, at("2027-01-02T12:00")).from === at("2026-12-30T00:00"));
check("TC-UITRD-0031 dates: the last day counts whole, typed the wrong way round is understood, an empty side has no limit",
  same(r("dates", { from: "2026-12-01", to: "2026-12-02" }), { from: at("2026-12-01T00:00"), to: at("2026-12-03T00:00") }) && same(r("dates", { from: "2026-12-02", to: "2026-12-01" }), { from: at("2026-12-01T00:00"), to: at("2026-12-03T00:00") })
  && same(r("dates", { from: "", to: "2026-12-01" }), { from: null, to: at("2026-12-02T00:00") }) && same(r("dates", {}), { from: null, to: null }));
check("TC-UITRD-0031 the day and the weekday of a moment are India's: 1 January 01:00 is still 31 December in UTC",
  P.istDay(at("2027-01-01T01:00")) === "2027-01-01" && P.weekdayOf(at("2027-01-01T01:00")) === "Friday" && P.weekdayOf(at("2026-12-27T12:00")) === "Sunday" && P.WEEKDAYS[0] === "Monday");

console.log(`\n${ok} passed, ${bad} failed`);
process.exit(bad ? 1 : 0);
