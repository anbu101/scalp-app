/* eslint-env node, es2020 */
// IC4_FORM_SETTINGS_20270101 (DEF-436) — the Backtest form of IC_V4 "Icefield" starts from Icefield's own Settings, and nothing typed for Indica or
// Icarus reaches it. The real page is opened in jsdom with a stand-in for the backend; what a run is asked with is read from the request it sends.
//   node frontend/scripts/test_icefield_form.mjs        Needs frontend/node_modules (react, jsdom, esbuild) and python3.
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src"), REPO = join(SRC, "..", "..");
const require = createRequire(join(SRC, "..", "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");
const built = require("esbuild").buildSync({
  stdin: { resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx", contents: `
    export * as I from "./pages/backtest/icefieldForm";
    export { default as Page } from "./pages/Backtest.jsx";
    export { createRoot } from "react-dom/client";
    export { act } from "react-dom/test-utils";
    export { createElement } from "react";` },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", define: { "process.env.NODE_ENV": '"development"' }, logLevel: "error",
  loader: { ".js": "jsx", ".css": "empty", ".png": "dataurl", ".svg": "dataurl", ".mp3": "dataurl", ".wav": "dataurl" },
});
const W = new JSDOM("<!doctype html><body></body>", { url: "http://preview.test/", virtualConsole: new VirtualConsole() }).window;
for (const k of ["document", "navigator", "HTMLElement", "Node", "localStorage"]) Object.defineProperty(globalThis, k, { value: W[k], configurable: true, writable: true });
globalThis.window = W; globalThis.matchMedia = W.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const { I, Page, createRoot, act, createElement } = mod.exports;

const say = console.log; for (const k of ["log", "warn", "error"]) console[k] = () => {};          // the page's own chatter stays out
let pass = 0, fail = 0;
const tc = async (id, name, fn) => { try { await fn(); pass++; say(`  ✓ ${id} ${name}`); } catch (e) { fail++; say(`  ✗ ${id} ${name}: ${e.message}`); } };
const J = JSON.stringify, eq = (a, b) => { if (J(a) !== J(b)) throw new Error(`${J(a)} ≠ ${J(b)}`); }, ok = (v, m) => { if (!v) throw new Error(m || "not true"); };

// the backend's own default for IC_V4, read from strategy_loader (a throw-away HOME)
const home = mkdtempSync(join(tmpdir(), "ic4_form_"));
const py = spawnSync("python3", ["-c", `
import json, sys
sys.path.insert(0, ${J(join(REPO, "backend"))})
from app.config import strategy_loader as L
d = next(v for v in vars(L).values() if isinstance(v, dict) and isinstance(v.get("IC_V4"), dict) and "legs" in v["IC_V4"])
print(json.dumps(d["IC_V4"]))`], { encoding: "utf8", env: { ...process.env, HOME: home, PYTHONDONTWRITEBYTECODE: "1" } });
rmSync(home, { recursive: true, force: true });
if (py.status !== 0) { say(`python3 could not read the default:\n${py.stderr}`); process.exit(1); }
const DEFAULT = JSON.parse(py.stdout.trim().split("\n").pop()), copy = (o) => JSON.parse(J(o));
const OWN = copy(DEFAULT); OWN.legs.forEach((l) => { l.lots = 7; }); OWN.legs[1].premium_max = 95; OWN.adjust.L1.sl_val = 33; OWN.second_condor.cutoff = "14:10"; OWN.adjust_open_drop_pct = 0.3; OWN.entry_time = "09:19";
// what the browser kept on 1 Jan 2027: ₹800 and no stop, typed for another condor
const TYPED = { entryTime: "09:25", wingMode: "synthetic", skewMult: 1.1, adjFill: "close", legs: I.IC4_ED2.legs.map((l) => ({ ...l, lots: 24, premium_max: 800, sl_val: 0 })),
  adjust: { L1: { ...I.IC4_ED2.adjust.L1, sl_val: 25 }, L2: { ...I.IC4_ED2.adjust.L2, sl_val: 25 } }, second: { enabled: true, delay_min: 30, cutoff: "14:00" } };

async function page({ settings = OWN, pick = "IC_V4" } = {}) {
  const s = { asked: [], settings, release: null };
  localStorage.clear(); localStorage.setItem("scalp_backtest_ic_v1", J(TYPED));
  const answer = (o, status = 200) => ({ ok: status < 400, status, json: async () => copy(o), text: async () => J(o), headers: { get: () => "application/json" }, clone() { return this; } });
  globalThis.fetch = W.fetch = async (url, o = {}) => {
    const u = String(url);
    if (u.includes("/api/config")) { if (s.settings === "wait") await new Promise((r) => { s.release = r; }); return s.settings && s.settings !== "wait" ? answer({ config: s.settings }) : answer({ config: {}, unreadable: true }); }
    if (u.includes("/run/start")) { s.asked.push(JSON.parse(o.body)); return answer({ detail: "stand-in" }, 503); }   // refused, so the next run can be asked for at once
    return answer({});
  };
  const host = document.createElement("div"); document.body.appendChild(host); s.root = createRoot(host);
  s.wait = () => act(async () => { await new Promise((r) => setTimeout(r, 40)); });
  s.button = (re) => [...host.querySelectorAll("button")].find((b) => re.test(b.textContent));
  s.click = async (re) => { const b = s.button(re); ok(b, `no button ${re}`); await act(async () => b.click()); await s.wait(); };
  s.type = async (label, v) => act(async () => { const e = label(host); Object.getOwnPropertyDescriptor(W.HTMLInputElement.prototype, "value").set.call(e, v); e.dispatchEvent(new W.Event("input", { bubbles: true })); });
  s.cap = (h) => h.querySelector("[data-ic-form] table tbody tr td:nth-child(3) input");
  s.notice = () => host.querySelector("[data-notice]")?.textContent || "";
  s.run = async () => { await s.click(/^Run backtest$/); return s.asked.at(-1)?.config_override; };
  s.end = () => act(async () => { s.root.unmount(); host.remove(); });
  await act(async () => s.root.render(createElement(Page))); await s.wait();
  const dates = [...host.querySelectorAll("input[type=date]")];
  for (const [i, d] of ["2026-12-01", "2026-12-30"].entries()) if (dates[i]) await s.type(() => dates[i], d);
  await s.click({ IC_V4: /^IC V4/, IC_V2: /^IC V2/ }[pick]);
  return s;
}
const caps = (c) => c.legs.map((l) => [l.premium_max, l.sl_val, l.lots]);

await tc("TC-ICF-0001", "the form's Edition 2 values are the backend's own default of IC_V4", () => { eq(I.ic4Changes(I.ic4FromSettings(DEFAULT), I.IC4_ED2), []); });
await tc("TC-ICF-0002", "every rule in Settings reaches the form; a value that is missing there gets the Edition 2 one; 0 and off stay 0 and off", () => {
  const f = I.ic4FromSettings({ ...OWN, adjust_on_sl: false, adjust_open_drop_pct: 0, rsi_hold: { enabled: false }, hedge_close_when_flat: false });
  eq([f.adjustOn, f.openDrop, f.rsi, f.hedgeFlat, f.entryTime, f.second.cutoff], [false, 0, { ...I.IC4_ED2.rsi, enabled: false }, false, "09:19", "14:10"]);
  eq([null, {}, { legs: [] }, { trade_execution_mode: "PAPER" }].map(I.ic4FromSettings), [null, null, null, null]);
});
await tc("TC-ICF-0003", "a run of Icefield goes out with the Settings, not with ₹800 and no stop typed for another condor", async () => {
  const s = await page(), c = await s.run(); ok(c, "no run was asked for");
  eq(caps(c), [[100, 42, 7], [95, 42, 7], [4, 0, 7], [4, 0, 7]]);
  eq([c.adjust.L1.sl_val, c.adjust.L1.premium_max, c.adjust.L1.trail_arm, c.second_condor.cutoff, c.adjust_open_drop_pct, c.entry_time, c.adjust_fill, c.wing_mode, c.skew_mult], [33, 120, 75, "14:10", 0.3, "09:19", "open", "synthetic", 1.25]);
  ok(/These are your Icefield Settings/.test(s.notice()), s.notice()); await s.end();
});
await tc("TC-ICF-0004", "Icarus keeps what was typed for it, and a change in Icefield's form does not reach it", async () => {
  const s = await page(); await s.type(s.cap, "120"); await s.click(/^IC V2/); const c = await s.run();
  eq(caps(c)[0], [800, 0, 24]); eq(JSON.parse(localStorage.getItem("scalp_backtest_ic_v1")).legs[0].premium_max, 800);
  await s.click(/^IC V4/); eq(caps(await s.run())[0], [120, 42, 7]); await s.end();
});
await tc("TC-ICF-0005", "a typed change is named with both values, counts in the run, and one button brings the Settings back", async () => {
  const s = await page(); await s.type(s.cap, "800");
  ok(s.notice().includes("This form differs from your Settings.") && s.notice().includes("L1 premium ₹800 (not ₹100)."), s.notice());
  eq(caps(await s.run())[0], [800, 42, 7]); await s.click(/^Back to my Settings$/); eq(caps(await s.run())[0], [100, 42, 7]); await s.end();
});
await tc("TC-ICF-0006", "the Edition 2 button sets the caps and stops of the condor and the adjustment stop too; the lots stay", async () => {
  const s = await page(); await s.type(s.cap, "800"); await s.click(/^Icefield Edition 2 values$/); const c = await s.run();
  eq(caps(c), [[100, 42, 7], [100, 42, 7], [4, 0, 7], [4, 0, 7]]); eq([c.adjust.L1.sl_val, c.adjust.L1.lots, c.second_condor.cutoff], [30, OWN.adjust.L1.lots, "14:30"]); await s.end();
});
await tc("TC-ICF-0007", "Settings that cannot be read: the form says so and shows Edition 2; Try again reads them", async () => {
  const s = await page({ settings: null }); ok(/could not be read/.test(s.notice()), s.notice()); eq(caps(await s.run())[0].slice(0, 2), [100, 42]);
  s.settings = OWN; await s.click(/^Try again$/); ok(/These are your Icefield Settings/.test(s.notice()), s.notice()); eq(caps(await s.run())[1], [95, 42, 7]); await s.end();
});
await tc("TC-ICF-0008", "no run starts while the Settings are still being read", async () => {
  const s = await page({ settings: "wait" }); ok(s.button(/^Run backtest$/).disabled, "the button can be pressed"); ok(/Reading/.test(s.notice()), s.notice());
  s.settings = OWN; await act(async () => s.release()); await s.wait(); ok(!s.button(/^Run backtest$/).disabled, "still off"); eq(caps(await s.run())[1], [95, 42, 7]); await s.end();
});
say(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
