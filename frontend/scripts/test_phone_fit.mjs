// PHONE_FIT_20261215 — TD-233: pages read on a phone (checked on Anbu's iPhone 15 Dec 2026).
// Static checks on the layout rules that make each one fit; run: node frontend/scripts/test_phone_fit.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const read = (p) => readFileSync(join(SRC, p), "utf8");
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); }
  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const ok = (c, m) => { if (!c) throw new Error(m); };

const settings = read("pages/Settings.jsx");
tc("TC-PHONE-0001", "Settings leg grids keep every input readable and scroll sideways on a phone", () => {
  ok(!settings.includes('gridTemplateColumns: "56px 62px 1fr 1fr 1fr 1fr"'), "IC leg grid still squeezes to 1fr");
  ok(!settings.includes('gridTemplateColumns: "72px 1fr 1fr 1fr 1fr", gap: 6'), "TMA / TMA2 leg grid still squeezes to 1fr");
  const ic = settings.match(/gridTemplateColumns: "56px 62px minmax\(64px, 1fr\) minmax\(64px, 1fr\) minmax\(122px, 1fr\) minmax\(122px, 1fr\)"[^}]*overflowX: "auto"/g) || [];
  const tm = settings.match(/gridTemplateColumns: "72px minmax\(64px, 1fr\) minmax\(64px, 1fr\) minmax\(126px, 1fr\) minmax\(126px, 1fr\)"[^}]*overflowX: "auto"/g) || [];
  ok(ic.length === 1, `IC leg grid: ${ic.length}`);
  ok(tm.length === 2, `TMA V1 + TMA V2 leg grids: ${tm.length}`);
});
const an = read("components/trades/TradesView.jsx");   // ── UI_TRADES_20261225 ── (TD-359) the look of Analytics and of Trades
tc("TC-PHONE-0002", "Analytics date-range and view tabs stay inside their card and scroll sideways", () => {
  ok(/\{mob \? <>\{head\}[\s\S]{0,120}<Drop big wide data-testid="period-open"/.test(an), "on a phone the dates are a list under one button");
  ok(/display: "flex", gap: mob \? 18 : 26, borderBottom: `1px solid \$\{colors\.border\.light\}`, overflowX: "auto"/.test(an), "view tabs strip");
});
const app = read("App.jsx");
tc("TC-PHONE-0003", "The phone's bell sits at the top of the page and no longer covers cards while scrolling", () => {
  const m = app.match(/function MobileNotificationBell\(\) \{[\s\S]*?\n\}/);
  ok(m, "MobileNotificationBell not found");
  ok(m[0].includes('position: "absolute"') && !m[0].includes('position: "fixed"'), "bell is still fixed");
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
