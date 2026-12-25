// frontend/scripts/test_analytics_sign.mjs — ── ANALYTICS_SIGN_20261222 ── (DEF-237, TD-322) TC-ANSIGN-0001…0003
// Analytics showed a loss with two minus signs ("−−₹7,790"): the formatter carries the sign, callers add none.
// ── UI_TRADES_20261225 ── (TD-359) Trades and Analytics write money through components/kit/format.js, fmtMoney() and <Money>
//   node frontend/scripts/test_analytics_sign.mjs
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src"), read = (f) => readFileSync(join(SRC, f), "utf8");
const FILES = ["pages/Analytics.jsx", "pages/PaperTrades.jsx", "components/analytics/Charts.jsx", ...readdirSync(join(SRC, "components/trades")).filter((f) => /\.jsx$/.test(f)).map((f) => `components/trades/${f}`)];
const view = read("components/trades/TradesView.jsx");
let fails = 0, passes = 0;
const check = (name, cond, detail = "") => {
  if (cond) { passes++; console.log("  PASS  " + name); }
  else { fails++; console.log("  FAIL  " + name + "  [" + detail + "]"); }
};
const { fmtMoney } = await import("data:text/javascript;base64," + Buffer.from(read("components/kit/format.js")).toString("base64"));
// the headline figure and its small line, as the page writes them
const small = view.match(/small=\{!m \? "\\u00a0" : s\.legs \? (`after [^`]*\)\} charges`)/)?.[1];
const line = (charges, est) => new Function("live", "m", "fmtMoney", `return ${small};`)(true, { est, charges }, fmtMoney);

check("TC-ANSIGN-0001 a loss has one minus: headline", fmtMoney(-8085) === "−₹8,085" && view.includes("<Money v={m.closed}"), fmtMoney(-8085));
check("TC-ANSIGN-0001 a loss has one minus: card and its small line", fmtMoney(-7790) === "−₹7,790" && !!small && line(295, true) === "after ≈₹295 charges", small);
check("TC-ANSIGN-0002 a profit keeps its plus, also when charges turn it into a loss", fmtMoney(200) === "+₹200" && fmtMoney(200 - 295) === "−₹95" && fmtMoney(7495) === "+₹7,495", [fmtMoney(200), fmtMoney(200 - 295)].join());
const twice = (l) => /["'`][−+-]["'`][^{}<>]{0,20}\}\s*\$?\{?(?:fmtMoney\((?![^)]*sign: false)|<Money)/.test(l) || /[−+-]\$?\{fmtMoney\((?![^)]*sign: false)/.test(l) || /[−+-]\{?<Money/.test(l);
check("TC-ANSIGN-0003 (this check finds one where there is one)", ['{v < 0 ? "−" : ""}{fmtMoney(v)}', '{a >= 0 ? "+" : ""}<Money v={a} />', "`-${fmtMoney(v)}`", "<b>−<Money v={v} /></b>"].every(twice) && !twice("{fmtMoney(v)} <Money v={v} /> `≈${fmtMoney(v, { sign: false })}`"));
const doubled = FILES.flatMap((f) => read(f).split("\n").map((l, i) => [`${f}:${i + 1}`, l])).filter(([, l]) => twice(l));
check("TC-ANSIGN-0003 nowhere on the two pages does a caller add its own sign to a signed amount", FILES.length >= 8 && doubled.length === 0, "line(s) " + doubled.map((x) => x[0]).join(", "));

console.log(`\n${passes} passed, ${fails} failed`);
process.exit(fails ? 1 : 0);
