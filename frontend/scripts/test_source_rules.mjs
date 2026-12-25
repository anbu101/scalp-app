// frontend/scripts/test_source_rules.mjs — ── UI_SAY_IT_20261225 ── (TD-356) three mistakes that no page test notices, looked for in the source:
//   TC-UIKIT-0044 two hex digits glued to a theme colour (`${colors.danger}40`): no colour at all, the browser drops the frame (DEF-283: 80 places)
//   TC-UIKIT-0045 the browser's alert / confirm / prompt: the Mac app shows none of them and answers every question with no (DEF-274)
//   TC-UIKIT-0047 a comment that switches off a lint rule (eslint-disable): the app's build does not know the rule and stops with an error
//   node frontend/scripts/test_source_rules.mjs
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
// always a fixed #rrggbb there, never a theme variable: fine as they are
const FIXED = {
  "components/BackendBootGuard.jsx": ["energyColor", "color", "ec"], "components/BrokerChip.jsx": ["s.color"], "pages/backtest/BacktestQueue.jsx": ["grp.color"],
  "strategies/bb_v1/BBPanel.jsx": ["color"], "strategies/ha_v1/HAPanel.jsx": ["C.slate", "C.ha", 'isCE ? "#06b6d4" : "#f97316"'], "strategies/scalp_v3/ScalpV3Panel.jsx": ["C.v3"],
};
const files = readdirSync(SRC, { recursive: true, withFileTypes: true }).filter((f) => f.isFile() && /\.jsx?$/.test(f.name)).map((f) => join(f.parentPath ?? f.path, f.name));
const glued = [], asks = [], offs = [];
for (const file of files) {
  const name = relative(SRC, file);
  const text = readFileSync(file, "utf8");
  text.split("\n").forEach((line, i) => { if (/\/[/*]\s*eslint-disable/.test(line)) offs.push(`${name}:${i + 1} ${line.trim().slice(-80)}`); });
  text.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, " ")).split("\n").forEach((line, i) => {
    const code = line.replace(/(^|\s)\/\/.*$/, "");
    for (const m of code.matchAll(/\$\{([^{}]*)\}[0-9a-fA-F]{2}(?=["'`;, )])/g)) if (!FIXED[name]?.includes(m[1].trim())) glued.push(`${name}:${i + 1} ${m[0]}`);
    for (const m of code.matchAll(/(?:colors|C|T)\.[\w.]+\)? \+ "[0-9a-fA-F]{2}"/g)) glued.push(`${name}:${i + 1} ${m[0]}`);
    if (/(^|[^.\w])(window\.)?(alert|confirm|prompt)\(/.test(code)) asks.push(`${name}:${i + 1} ${code.trim().slice(0, 80)}`);
  });
}
let fail = 0;
const check = (id, what, found) => { fail += found.length > 0; console.log(`  ${found.length ? "FAIL" : "PASS"}  ${id} ${what}${found.map((f) => `\n        ${f}`).join("")}`); };
check("TC-UIKIT-0044", `no two hex digits glued to a theme colour: use alpha(colour, percent) (${files.length} files)`, glued);
check("TC-UIKIT-0045", "no browser alert, confirm or prompt: use a toast, a line beside the button, or useAsk (components/kit/ui.jsx)", asks);
check("TC-UIKIT-0047", "no eslint-disable comment: `npm run build` fails on it", offs);
console.log(`\n${3 - fail} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
