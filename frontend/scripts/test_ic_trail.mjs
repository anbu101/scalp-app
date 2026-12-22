// frontend/scripts/test_ic_trail.mjs — ── IC_TRAIL_VIEW_20261222 ── (TD-319) TC-IC4-0216…0218
// The Dashboard's condor panel (the REAL strategies/ic/ICPanel.jsx, bundled with esbuild, in jsdom) against a fake app
// backend: the trailing SL line under an adjustment buy, and that a refresh moves the high and the SL together.
//   node frontend/scripts/test_ic_trail.mjs        Needs frontend/node_modules (react, react-dom, jsdom, esbuild).
import { createRequire } from "module";
import path from "path";
import { fileURLToPath } from "url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(here, "..", "src");
const require = createRequire(path.join(here, "..", "package.json"));
const { JSDOM } = require("jsdom");
const esbuild = require("esbuild");
let pass = 0, fail = 0;
const ok = (c, m) => { if (!c) throw new Error(m); };
async function tc(id, name, fn) {
  try { await fn(); pass++; console.log(`  ✓ ${id} ${name}`); }
  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); }
}
const built = await esbuild.build({
  stdin: { contents: `import { createRoot } from "react-dom/client";
import ICPanel from "./strategies/ic/ICPanel.jsx";
export function mount(el) { const r = createRoot(el); r.render(<ICPanel strategyId="IC_V4" />); return () => r.unmount(); }`,
    resolveDir: SRC, loader: "jsx" },
  bundle: true, write: false, format: "iife", globalName: "T", jsx: "automatic", loader: { ".js": "jsx", ".css": "empty" },
  define: { "process.env.NODE_ENV": '"development"', "process.env": "{}" }, logLevel: "silent",
});
const dom = new JSDOM("<!doctype html><body></body>", { url: "http://localhost/", runScripts: "outside-only", pretendToBeVisual: true });
const { window } = dom;
const leg = (o) => ({ leg_id: "L1", action: "SELL", opt_type: "CE", symbol: "S", qty: 130, entry_price: 85.5, sl: 121.41, tp: null, state: "OPEN",
  exit_price: null, exit_reason: null, is_adjust: false, adjust_of: null, gtt_ids: [], pnl: null, ltp: 12.85, ltp_age_s: 1, open_pnl: 9444, trail: null, ...o });
let legs = [], admin = true;
const adj = (o) => leg({ leg_id: "L2A", action: "BUY", opt_type: "PE", symbol: "B", entry_price: 86.75, sl: 60.72, is_adjust: true, adjust_of: "L2",
  ltp: 143.25, open_pnl: 7345, ...o });
window.fetch = async (u) => {
  const url = String(u);
  const body = /\/api\/ic\/IC_V4\/state/.test(url) ? { mode: "LIVE", engine_up: true, entry_time: "09:18", exit_time: "15:28", exit_mode: "NEXT_OPEN",
    group: { state: "OPEN", paper: false, legs, realized_pnl: 0, unrealized_pnl: 1, mtm: 1, open_legs_priced: 2, open_legs_total: 2 } }
    : url.includes("/system/license") ? { status: "VALID", ui_level: admin ? "admin" : "standard" } : {};
  return { ok: true, status: 200, json: async () => body, text: async () => JSON.stringify(body), headers: { get: () => "application/json" } };
};
window.eval(built.outputFiles[0].text + ";window.T=T;");
const norm = (s) => String(s).replace(/\s+/g, " ").trim();
const until = async (f, m, ms = 8000) => { const t = Date.now(); while (!f()) { if (Date.now() - t > ms) throw new Error(`timed out: ${typeof m === "function" ? m() : m}`); await new Promise((r) => setTimeout(r, 25)); } };
const open = () => { const el = window.document.createElement("div"); window.document.body.append(el); return { el, close: window.T.mount(el) }; };
const T0 = { armed: false, high: 143.25, arm_at: 151.81, sl: null, arm_pct: 75, give_pct: 25 };

await tc("TC-IC4-0216", "The Dashboard's Icefield panel shows a trailing SL line right under the adjustment buy, and under no other leg: before it starts, "
  + "the high so far, the level where it starts and the points to go; a leg with no trail, or a closed one, has no line", async () => {
  legs = [leg({}), adj({ trail: T0 }), adj({ leg_id: "L1A", state: "CLOSED", trail: T0 }), leg({ leg_id: "L3", action: "BUY", sl: null })];
  const p = open();
  await until(() => p.el.querySelector('[data-testid="ic-trail"]'), "the line");
  const rows = [...p.el.querySelectorAll('[data-testid="ic-trail"]')], t = norm(rows[0].textContent);
  ok(rows.length === 1 && rows[0].previousElementSibling.textContent.startsWith("L2·ADJ"), `rows ${rows.length}`);
  ok(rows[0].children[0].getAttribute("colspan") === String(p.el.querySelectorAll("thead th").length), "the line does not span the table");
  ok(t.includes("Trailing SL not started") && t.includes("High 143.25") && t.includes("Starts at 151.81") && t.includes("8.56 pts to go")
    && t.includes("starts at +75%, then follows 25% under the high"), t);
  ok(Math.abs(Number(rows[0].querySelector('[data-testid="ic-trail-bar"]').dataset.pos) - (143.25 - 60.72) / (151.81 - 60.72)) < 1e-9, "bar");
  p.close();
});
await tc("TC-IC4-0217", "Once it is on, the line shows the high and the SL that high gives; the next 5-second refresh after a new high moves both", async () => {
  legs = [adj({ ltp: 150, trail: { ...T0, armed: true, high: 160, sl: 120 } })];
  const p = open(), t = () => norm(p.el.querySelector('[data-testid="ic-trail"]')?.textContent || "");
  await until(() => t().includes("Trailing SL on"), t);
  ok(t().includes("High 160.00") && t().includes("SL 120.00") && t().includes("30.00 pts above SL"), t());
  legs = [adj({ ltp: 195, trail: { ...T0, armed: true, high: 200, sl: 150 } })];
  await until(() => t().includes("High 200.00") && t().includes("SL 150.00") && t().includes("45.00 pts above SL"), t);
  p.close();
});
await tc("TC-IC4-0218", "A standard user's panel has no trailing SL line (stop levels are admin-only there), and an app backend that sends no trail "
  + "draws the panel as before", async () => {
  legs = [leg({}), adj({ trail: { ...T0, armed: true, high: 160, sl: 120 } })];
  admin = false;
  const p = open();
  await until(() => p.el.textContent.includes("L2·ADJ") && !p.el.textContent.includes("121.41"), "the standard panel");
  ok(!p.el.querySelector('[data-testid="ic-trail"]'), "a standard user sees the trailing SL");
  p.close();
  admin = true;
  legs = [leg({}), adj({})];
  delete legs[1].trail;
  const q = open();
  await until(() => q.el.textContent.includes("60.72"), "the panel");
  ok(!q.el.querySelector('[data-testid="ic-trail"]') && q.el.querySelectorAll("tbody tr").length === 2, "a line with no trail sent");
  q.close();
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
