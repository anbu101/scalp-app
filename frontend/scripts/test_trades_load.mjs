/* eslint-env node, es2020 */
// frontend/scripts/test_trades_load.mjs — ── TRADES_RETRY_20261223 ── (DEF-241) TC-TRADES-0001…0006
//
// How the Trades page loads its list, and what a pop-up does to it. The REAL PaperTrades page, NotificationProvider and
// ToastProvider, bundled with esbuild, in jsdom against a fake app backend and a fake clock (30 s run in under a second).
// ── UI_TRADES_20261225 ── (TD-359) the page names a contract as a person says it: "Bought 25,500 CE", not NIFTY26DEC25500CE.
//   node frontend/scripts/test_trades_load.mjs
// Needs frontend/node_modules (react, react-dom, react-router-dom, jsdom, esbuild).
import { createRequire } from "module";
import path from "path";
import { fileURLToPath } from "url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(here, "..", "src");
const require = createRequire(path.join(here, "..", "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");
const esbuild = require("esbuild");

let pass = 0, fail = 0;
const ok = (c, m) => { if (!c) throw new Error(m); };
async function tc(id, name, fn) {
  try { await fn(); pass++; console.log(`  ✓ ${id} ${name}`); }
  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); }
}

const built = esbuild.buildSync({
  stdin: { contents: `
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router-dom";
import { ToastProvider } from "./components/ToastNotifications.jsx";
import { MarketDataProvider } from "./context/MarketDataContext.jsx";
import { NotificationProvider } from "./context/NotificationProvider.jsx";
import PaperTrades from "./pages/PaperTrades.jsx";
const HEALTH = { backendUp: true, zerodhaConnected: true };
export function mount(el) {
  const r = createRoot(el);
  r.render(<HashRouter><ToastProvider><MarketDataProvider><NotificationProvider health={HEALTH}><PaperTrades />
    </NotificationProvider></MarketDataProvider></ToastProvider></HashRouter>);
  return () => r.unmount();
}`, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error", drop: ["console"],
});

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://127.0.0.1:47321/", pretendToBeVisual: true, virtualConsole: new VirtualConsole() });
const W = dom.window;
W.matchMedia = (q) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "CustomEvent", "getComputedStyle", "requestAnimationFrame",
  "cancelAnimationFrame", "localStorage", "sessionStorage", "matchMedia", "location", "history"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });
}

// ── the clock: waits of 500 ms or more, and every interval, run when a test moves the time on ──
const real = { st: globalThis.setTimeout, ct: globalThis.clearTimeout };
const sleep = (ms) => new Promise((r) => real.st(r, ms));
let NOW = 0, T = [], tid = 1e6;
const later = (fn, ms, every) => { const id = ++tid; T.push({ id, at: NOW + ms, every, fn }); return id; };
globalThis.setTimeout = W.setTimeout = (fn, ms = 0, ...a) => (ms >= 500 ? later(() => fn(...a), ms, 0) : real.st(fn, ms, ...a));
globalThis.setInterval = W.setInterval = (fn, ms, ...a) => later(() => fn(...a), ms, ms);
globalThis.clearTimeout = W.clearTimeout = globalThis.clearInterval = W.clearInterval = (id) => { T = T.filter((x) => x.id !== id); real.ct(id); };
// answers arrive and React draws: wait until nothing new was asked, answered or drawn for a few rounds, however busy the machine is
let WORK = 0;
async function settle() {
  for (let quiet = 0, seen = WORK, i = 0; quiet < 6 && i < 600; i++) {
    await sleep(2); await new Promise((r) => { const c = new MessageChannel(); c.port1.onmessage = () => { c.port1.close(); r(); }; c.port2.postMessage(0); });
    quiet = WORK === seen ? quiet + 1 : 0; seen = WORK;
  }
}
async function advance(ms) {
  const end = NOW + ms;
  for (;;) {
    const next = Math.min(end, ...T.map((x) => x.at));
    NOW = Math.max(NOW, next);
    const due = T.filter((x) => x.at <= NOW);
    if (!due.length) break;
    T = T.filter((x) => !due.includes(x) || x.every);
    due.forEach((x) => { if (x.every) x.at = NOW + x.every; x.fn(); });
    await settle();
  }
  await settle();
}

// ── the fake app backend ──
const day = new Date(); day.setHours(10, 0, 0, 0);
const row = (id, symbol) => ({ paper_trade_id: id, symbol, strategy_name: "TMA_V2", state: "OPEN", entry_time: Math.floor(day / 1000), entry_price: 100, qty: 65 });
const S = {};
globalThis.fetch = W.fetch = async (url) => {
  const p = new URL(url).pathname;
  S.calls.push(p);
  WORK++;
  if (S.calls.length > 3000) return new Promise(() => {});   // the old loop would never end: stop answering
  if (p === "/paper_trades") {
    if (S.down) return { ok: false, status: 500, json: async () => ({}) };
    return { ok: true, status: 200, json: async () => ({ open: S.rows, closed: [] }) };
  }
  if (p === "/api/app/events") {
    const after = Number(new URL(url).searchParams.get("after"));
    if (S.hold) await S.hold;
    const events = after < 0 ? [] : S.events.filter((e) => e.id > after);
    return { ok: true, status: 200, json: async () => ({ events, latest_id: S.events.length ? S.events[S.events.length - 1].id : 0 }) };
  }
  return { ok: false, status: 404, json: async () => ({}) };
};
const calls = (p) => S.calls.filter((x) => x === p).length;
const text = () => document.body.textContent;
const count = (s) => text().split(s).length - 1;
const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);

async function page(state, fn) {
  Object.assign(S, { calls: [], down: false, rows: [], events: [], hold: null }, state);
  NOW = 0; T = [];
  const el = document.body.appendChild(document.createElement("div"));
  const drawn = new W.MutationObserver(() => { WORK++; }); drawn.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true });
  const stop = mod.exports.mount(el);
  try { await settle(); await settle(); await fn(); } finally { stop(); el.remove(); drawn.disconnect(); await settle(); }
}

await tc("TC-TRADES-0001", "while the trades cannot be loaded, the page asks once every 10 s: 4 requests in 30 s", async () => {
  await page({ down: true }, async () => {
    await advance(30_000);
    ok(calls("/paper_trades") === 4, `${calls("/paper_trades")} requests in 30 s`);
  });
});

await tc("TC-TRADES-0002", "one Load Failed message for one outage, however long; a new outage after a good answer gives a new one", async () => {
  await page({ down: true }, async () => {
    ok(count("Load Failed") === 1, `${count("Load Failed")} messages at the start`);
    await advance(9_000);
    ok(count("Load Failed") === 0, "the message did not go after 5 s");
    await advance(2_000);
    ok(count("Load Failed") === 0, "the second failure gave a second message");
    S.down = false; await advance(10_000);
    S.down = true; await advance(10_000);
    ok(count("Load Failed") === 1, `${count("Load Failed")} messages in the second outage`);
  });
});

await tc("TC-TRADES-0003", "a failed refresh keeps the last trades on the page and the header says Not updating since …; "
  + "the next good answer clears it", async () => {
  await page({ rows: [row("a", "NIFTY26DEC25500CE")] }, async () => {
    ok(count("Bought 25,500 CE") > 0, "the open trade is not on the page");
    ok(count("Not updating") === 0, "Not updating shown while it updates");
    S.down = true; await advance(10_000);
    ok(count("Bought 25,500 CE") > 0, "the open trade went away when a refresh failed");
    ok(count("Not updating since") === 1, "the header does not say Not updating since");
    S.down = false; await advance(10_000);
    ok(count("Not updating") === 0, "Not updating still shown after a good answer");
  });
});

await tc("TC-TRADES-0004", "a first load that fails says the trades could not be loaded, never No trades today", async () => {
  await page({ down: true }, async () => {
    ok(count("No trades today") === 0, "the page says No trades today");
    ok(count("Trades could not be loaded") === 1, "the page does not say the trades could not be loaded");
    S.down = false; await advance(10_000);
    ok(count("Trades could not be loaded") === 0 && count("No trades today") === 1, "a good, empty answer does not say No trades today");
  });
});

await tc("TC-TRADES-0005", "a pop-up that comes or goes leaves the alert check alone (one request every 3 s), and an alert that "
  + "lands while a pop-up closes is reported once", async () => {
  const alert = (id, message) => ({ id, ts: 0, event_type: "ALERT", severity: "warning", code: "TEST", message });
  await page({}, async () => {
    await advance(3_000);
    S.events.push(alert(1, "First alert"));
    await advance(3_000);                                    // t = 6 s: the pop-up shows, for 8 s
    ok(count("First alert") === 1, "the first alert is not shown");
    const n = calls("/api/app/events");
    await advance(5_000);                                    // t = 11 s
    let go; S.hold = new Promise((r) => { go = r; });
    await advance(1_000);                                    // t = 12 s: a request goes out and stays out …
    await advance(2_500);                                    // … while the pop-up closes (t = 14 s)
    S.events.push(alert(2, "Second alert"));
    S.hold = null; go(); await settle(); await settle();
    ok(count("First alert") === 0, "the first pop-up did not close");
    ok(count("Second alert") === 1, `the second alert is reported ${count("Second alert")} times`);
    ok(calls("/api/app/events") - n <= 3, `${calls("/api/app/events") - n} requests in 8.5 s`);
  });
});

await tc("TC-TRADES-0006", "a trade reported by the app reloads the list at once, not at the next 10 s; an alert does not", async () => {
  await page({}, async () => {
    await advance(1_000);
    S.rows = [row("b", "NIFTY26DEC25600PE")];
    S.events.push({ id: 1, ts: 0, event_type: "ENTER", strategy_id: "TMA_V2", symbol: "X", mode: "paper", entry_price: 100 });
    await advance(2_000);                                    // t = 3 s: the event arrives
    ok(calls("/paper_trades") === 2 && count("Bought 25,600 PE") > 0, `${calls("/paper_trades")} loads; the new trade is not on the page`);
    S.events.push({ id: 2, ts: 0, event_type: "ALERT", severity: "warning", code: "TEST", message: "x" });
    await advance(4_000);
    ok(calls("/paper_trades") === 2, "an alert reloaded the list");
  });
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
