// PAYOFF_20261224 (TD-346) — the Payoff card's arithmetic. Run: node frontend/scripts/test_payoff_view.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const V = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "components/calm/payoffView.js")).toString("base64")}`);
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };

tc("TC-PAYOFF-0024", "books shown: only those with an open leg, inside the page's All / Live / Paper choice", () => {
  eq(V.booksToShow("ALL", 4, 2), ["LIVE", "PAPER"]);
  eq(V.booksToShow("ALL", 0, 2), ["PAPER"]);
  eq(V.booksToShow("LIVE", 0, 2), []);
  eq(V.booksToShow("PAPER", 4, 2), ["PAPER"]);
  eq(V.booksToShow("ALL", 0, 0), []);
});
const curve = [[24000, -1000, null], [24500, 0, -500], [25000, 1000, 300], [26000, 1000, 900]];
tc("TC-PAYOFF-0025", "the value at a level: on the line between two points, held at the ends, 'now' missing stays missing", () => {
  eq(V.payoffAt(curve, 24750), [500, -100]);
  eq(V.payoffAt(curve, 25000), [1000, 300]);
  eq(V.payoffAt(curve, 24250), [-500, null]);
  eq(V.payoffAt(curve, 1), [-1000, null]);
  eq(V.payoffAt(curve, 99999), [1000, 900]);
  eq(V.payoffAt([], 25000), [null, null]);
});
tc("TC-PAYOFF-0025", "round axis steps, always with an exact 0 when 0 is inside", () => {
  eq(V.roundTicks(-183000, 45000, 5), [-150000, -100000, -50000, 0]);
  eq(V.roundTicks(23600, 26600, 4), [24000, 25000, 26000]);
  eq(V.roundTicks(-0.3, 0.7, 4), [-0.25, 0, 0.25, 0.5]);
  eq(V.roundTicks(5, 5, 4), [5]);
});
tc("TC-PAYOFF-0025", "break-even labels: on the loss side, inside the chart, never one on another", () => {
  const X = (v) => (v - 24000) / 10;                                     // 200 px for 2,000 points
  const tent = [[24000, -900, null], [24900, 0, null], [25000, 100, null], [25100, 0, null], [26000, -900, null]];
  eq(V.breakEvenLabels([24900, 25100], tent, X, 200).map((m) => [m.left, m.row]), [[41, 0], [115, 0]]);
  const pit = tent.map(([x, y]) => [x, -y, null]);                       // the loss is between them: both labels want the same place
  eq(V.breakEvenLabels([24900, 25100], pit, X, 200).map((m) => m.row), [0, 1]);
  eq(V.breakEvenLabels([24010], [[24000, -10, null], [24010, 0, null], [26000, 1990, null]], X, 200)[0].left, 0);
});
tc("TC-PAYOFF-0043", "'most it can lose' is said only when the chart's lowest value really is that", () => {
  const near = { expiry: "2026-12-29" }, later = { expiry: "2027-01-05" };
  const book = { expiry: "2026-12-29", legs: 2, counted: 2, worst: { value: -17355, at: 24575 }, loss_grows: { up: false, down: false }, contracts: [near, near] };
  eq(V.isFloor(book), true);
  eq(V.isFloor({ ...book, contracts: [near, later] }), false);           // a later leg only reaches its cap far outside the chart
  eq(V.isFloor({ ...book, legs: 3 }), false);                            // a leg that is left out can lose more
  eq(V.isFloor({ ...book, loss_grows: { up: true, down: false } }), false);
  eq(V.isFloor({ ...book, loss_grows: { up: false, down: true } }), false);
  eq(V.isFloor({ ...book, worst: { value: 0, at: 24575 } }), false);     // nothing to lose
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
