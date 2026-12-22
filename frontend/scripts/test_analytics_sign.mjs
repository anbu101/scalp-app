// frontend/scripts/test_analytics_sign.mjs — ── ANALYTICS_SIGN_20261222 ── (DEF-237, TD-322) TC-ANSIGN-0001…0003
// Analytics showed a loss with two minus signs ("−−₹7,790"): fmtInr carries the minus, callers add only "+".
//   node frontend/scripts/test_analytics_sign.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const src = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "src", "pages", "Analytics.jsx"), "utf8");
let fails = 0, passes = 0;
const check = (name, cond, detail = "") => {
  if (cond) { passes++; console.log("  PASS  " + name); }
  else { fails++; console.log("  FAIL  " + name + "  [" + detail + "]"); }
};
const fmtInr = new Function(`${src.match(/function fmtInr\(v\) \{[\s\S]*?\n\}/)[0]}; return fmtInr;`)();
const evalWith = (expr, metrics) => new Function("metrics", "fmtInr", `return ${expr};`)(metrics, fmtInr);
const m = (pnl, net) => ({ totalTrades: 5, totalPnL: pnl, netAfterCharges: net, totalCharges: 295, chargesEst: true });

const head = src.match(/`\$\{metrics\.totalTrades\} closed · P&L before charges:[^`]*`/)[0];
const card = src.slice(src.indexOf('label="P&L before charges"'));
const value = card.match(/value=\{(`[^`]*`)\}/)[1], sub = card.match(/sub=\{(`[^`]*`)\}/)[1];

check("TC-ANSIGN-0001 a loss has one minus: headline", evalWith(head, m(-7790, -8085)) === "5 closed · P&L before charges: −₹7,790 · after charges: −₹8,085", evalWith(head, m(-7790, -8085)));
check("TC-ANSIGN-0001 a loss has one minus: card and its small line",
  evalWith(value, m(-7790, -8085)) === "−₹7,790" && evalWith(sub, m(-7790, -8085)) === "Charges ≈₹295 · After −₹8,085", evalWith(sub, m(-7790, -8085)));
check("TC-ANSIGN-0002 a profit keeps its plus, also when charges turn it into a loss",
  evalWith(value, m(200, -95)) === "+₹200" && evalWith(sub, m(200, -95)) === "Charges ≈₹295 · After −₹95"
  && evalWith(head, m(7790, 7495)) === "5 closed · P&L before charges: +₹7,790 · after charges: +₹7,495", evalWith(sub, m(200, -95)));
const doubled = src.split("\n").map((l, i) => [i + 1, l])
  .filter(([, l]) => /["'][−-]["']\s*\}\s*\$?\{fmtInr\((?!Math\.abs)/.test(l) || /[−-]\$?\{fmtInr\((?!Math\.abs)/.test(l));
check("TC-ANSIGN-0003 nowhere on the page does a caller add its own minus to a signed amount (the condor 'banked' line too)",
  doubled.length === 0, "line(s) " + doubled.map((x) => x[0]).join(", "));

console.log(`\n${passes} passed, ${fails} failed`);
process.exit(fails ? 1 : 0);
