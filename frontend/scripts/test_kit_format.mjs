// frontend/scripts/test_kit_format.mjs — ── UI_SAY_IT_20261225 ── (TD-356) TC-UIKIT-0001…: one way to write money, days and times.
//   node frontend/scripts/test_kit_format.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const F = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "components/kit/format.js")).toString("base64")}`);
let pass = 0, fail = 0;
const eq = (id, name, got, want) => {
  const a = JSON.stringify(got), b = JSON.stringify(want);
  if (a === b) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}  [got ${a}, want ${b}]`); }
};
const m = F.fmtMoney;
eq("TC-UIKIT-0001", "money: plus, minus before the ₹, Indian grouping", [m(1307), m(-650), m(123456.7), m(-12345678)], ["+₹1,307", "−₹650", "+₹1,23,457", "−₹1,23,45,678"]);
eq("TC-UIKIT-0002", "zero has no sign, also when it is rounded to zero", [m(0), m(-0.4), m(0.4), m(-0), m("0")], ["₹0", "₹0", "₹0", "₹0", "₹0"]);
eq("TC-UIKIT-0003", "a missing figure is a dash, never ₹0", [m(null), m(undefined), m(NaN), m(""), m("x"), F.fmtPrice(null), F.fmtPct(undefined), F.fmtTime(null), F.fmtDay("no"), F.fmtWhen("")], Array(10).fill("—"));
eq("TC-UIKIT-0004", "charges: no plus; a minus still shows; decimals on request", [m(80, { sign: false }), m(-80, { sign: false }), m(80.456, { dp: 2 }), m(-0.004, { dp: 2 })], ["₹80", "−₹80", "+₹80.46", "₹0.00"]);
eq("TC-UIKIT-0005", "short money", [F.fmtMoneyShort(99999), F.fmtMoneyShort(124000), F.fmtMoneyShort(-20500000), F.fmtMoneyShort(9999999), F.fmtMoneyShort(99999.6, { sign: false })], ["+₹99,999", "+₹1.24L", "−₹2.05Cr", "+₹1.00Cr", "₹1.00L"]);
eq("TC-UIKIT-0006", "prices and percentages", [F.fmtPrice(25450), F.fmtPrice(96), F.fmtPrice(-0.001), F.fmtPrice(-1.5), F.fmtPct(12.345), F.fmtPct(-3.2, { sign: true }), F.fmtPct(3.2, { sign: true }), F.fmtPct(0, { sign: true })],
  ["25,450.00", "96.00", "0.00", "−1.50", "12.3%", "−3.2%", "+3.2%", "0.0%"]);
eq("TC-UIKIT-0007", "one lot, two lots", [F.count(1, "lot"), F.count(2, "lot"), F.count(0, "leg"), F.count(3, "strategy", "strategies")], ["1 lot", "2 lots", "0 legs", "3 strategies"]);
const now = "2026-11-17 13:05:00";   // a Tuesday
eq("TC-UIKIT-0008", "the same moment in every shape the app sends", [F.fmtTime("2026-11-17 09:18:05"), F.fmtTime("2026-11-17T09:18:05"), F.fmtTime("2026-11-17T09:18:05.123"), F.fmtTime("2026-11-17T03:48:05Z"), F.fmtTime("2026-11-17T09:18:05+05:30"),
  F.fmtTime(1794887285), F.fmtTime(1794887285000), F.fmtTime(new Date(1794887285000)), F.fmtTime("2026-11-17 09:18:05", { seconds: true })], [...Array(8).fill("09:18"), "09:18:05"]);
eq("TC-UIKIT-0009", "days: weekday for the last six days, the year only when it is another one", ["2026-11-17", "2026-11-16", "2026-11-11", "2026-11-10", "2026-11-24", "2025-11-16"].map((d) => F.fmtDay(d, { now })),
  ["Tue 17 Nov", "Mon 16 Nov", "Wed 11 Nov", "10 Nov", "24 Nov", "16 Nov 2025"]);
eq("TC-UIKIT-0010", "when: the time today, day and time before", ["2026-11-17 09:18:05", "2026-11-16 10:30:00", "2026-11-03 15:29:59", "2025-12-31 23:59:59"].map((d) => F.fmtWhen(d, { now })), ["09:18", "Mon 16 Nov, 10:30", "3 Nov, 15:29", "31 Dec 2025, 23:59"]);
eq("TC-UIKIT-0011", "just before and after midnight in India belong to their own day", [F.fmtDay("2026-11-16T18:29:59Z", { now }), F.fmtDay("2026-11-16T18:30:00Z", { now })], ["Mon 16 Nov", "Tue 17 Nov"]);
eq("TC-UIKIT-0012", "green and red are for money only: nothing is grey", [F.toneOf(5), F.toneOf(-5), F.toneOf(0), F.toneOf(null)], ["var(--c-profit)", "var(--c-loss)", "var(--c-text-secondary)", "var(--c-text-secondary)"]);
// ── UI_ONE_LOOK_20261225 ── (TD-360)
eq("TC-UIKIT-0046", "lists over years: day and time, the year only when it is another one; an exit on the entry's day is its time alone",
  [F.fmtStamp("2026-11-17 09:18:05", { now }), F.fmtStamp("2025-11-16 10:30:00", { now }), F.fmtStamp(null), F.fmtUntil("2026-11-16 10:30:00", "2026-11-16 15:15:00", { now }),
    F.fmtUntil("2026-11-16 10:30:00", "2026-11-17 09:16:00", { now }), F.fmtUntil("2025-12-31 15:00:00", "2026-01-01 09:16:00", { now }), F.fmtUntil(null, "2026-11-17 09:16:00", { now }), F.fmtUntil("2026-11-17 09:16:00", null, { now })],
  ["17 Nov, 09:18", "16 Nov 2025, 10:30", "—", "15:15", "17 Nov, 09:16", "1 Jan, 09:16", "17 Nov, 09:16", "—"]);
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
