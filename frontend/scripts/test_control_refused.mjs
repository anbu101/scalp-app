/* eslint-env node, es2020 */
// frontend/scripts/test_control_refused.mjs — ── LOCAL_API_GUARD_20261224 ── (DEF-252) TC-APIGRD-0034…0038
//
// What the user sees when the app refuses a change from a device that may only look, and the Wi-Fi switch in
// Connections. The REAL components, bundled with esbuild, in jsdom against a fake app backend.
//   node frontend/scripts/test_control_refused.mjs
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
import { NotificationProvider } from "./context/NotificationProvider.jsx";
import KillSwitch from "./components/KillSwitch.jsx";
import WifiControlSwitch from "./components/WifiControlSwitch.jsx";
import Connections from "./pages/Connections.jsx";
import { install } from "./utils/controlRefused.js";
import { saveStrategyConfig } from "./api.js";
export { install, saveStrategyConfig };
const WHAT = { kill: <KillSwitch strategyId="VET_V1" />, wifi: <WifiControlSwitch />, connections: <Connections />, none: null };
export function mount(el, what) {
  const r = createRoot(el);
  r.render(<HashRouter><ToastProvider><NotificationProvider>{WHAT[what]}</NotificationProvider></ToastProvider></HashRouter>);
  return () => r.unmount();
}`, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error", drop: ["console"],
});

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://192.168.1.5:47321/", pretendToBeVisual: true, virtualConsole: new VirtualConsole() });
const W = dom.window;
W.matchMedia = (q) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "CustomEvent", "getComputedStyle", "requestAnimationFrame",
  "cancelAnimationFrame", "localStorage", "sessionStorage", "matchMedia", "location", "history"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });
}

// ── the fake app backend ──
const SENTENCE = "This device can look, but it cannot change anything. To allow it, open Connections on the computer that runs Scalp.";
const HIDDEN = "This is not shown on this device. To allow it, open Connections on the computer that runs Scalp.";
const answer = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const refused = (detail = SENTENCE) => answer({ ok: false, code: "control_refused", reason: "wifi", detail, error: detail }, 403);
let ROUTES = {}, POSTS = [], GETS = [];
W.fetch = async (url, init = {}) => {
  const p = new URL(url).pathname, m = (init.method || "GET").toUpperCase();
  if (m !== "GET") POSTS.push([p, init.body]); else GETS.push(p);
  const r = ROUTES[`${m} ${p}`];
  return r ? r(init) : m === "GET" ? answer({}) : refused();
};
globalThis.fetch = (...a) => W.fetch(...a);
const native = W.fetch;

const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const M = mod.exports;
M.install(W);

const text = () => document.body.textContent;
const count = (s) => text().split(s).length - 1;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(cond, what) { for (let i = 0; i < 300; i++) { if (cond()) return; await sleep(10); } throw new Error(`never happened: ${what}; page: ${text().slice(0, 300)}`); }
const state = () => document.querySelector("[data-testid=conn-state]")?.textContent;   // ── UI_ONE_LOOK_20261225 ── the row's word (was ON / OFF)
const button = (t) => [...document.querySelectorAll("button")].find((b) => b.textContent.trim().startsWith(t));
async function page(what, routes, fn) {
  ROUTES = routes; POSTS = []; GETS = [];
  const el = document.body.appendChild(document.createElement("div"));
  const stop = M.mount(el, what);
  try { await until(() => GETS.includes("/api/app/settings"), "the page is up"); await fn(); } finally { stop(); el.remove(); await sleep(10); }
}

await tc("TC-APIGRD-0034", "only the app's own refusal becomes an error with its sentence; every other answer is passed on untouched", async () => {
  ROUTES = {
    "POST /admin": () => answer({ detail: "admin license required" }, 403), "GET /text": () => new Response("no", { status: 403 }),
    "GET /good": () => answer({ a: 1 }), "GET /bad": () => answer({ detail: "x" }, 500),
  };
  const got = [];
  for (const [u, m] of [["/admin", "POST"], ["/text", "GET"], ["/good", "GET"], ["/bad", "GET"]]) {
    const r = await W.fetch("http://192.168.1.5:47321" + u, { method: m });
    got.push([r.status, await r.text()]);
  }
  ok(JSON.stringify(got) === JSON.stringify([[403, '{"detail":"admin license required"}'], [403, "no"], [200, '{"a":1}'], [500, '{"detail":"x"}']]), JSON.stringify(got));
  let msg = null;
  try { await M.saveStrategyConfig("VET_V1", { lots: 5 }); } catch (e) { msg = e.message; }
  ok(msg === SENTENCE, `a refused save says: ${msg}`);
  M.install(W);
  ok(W.fetch !== native && W.fetch.scalpRefused === true, "installed twice or not at all");
});

await tc("TC-APIGRD-0035", "a refused button that shows no error of its own still answers: one pop-up with the sentence, not one per request", async () => {
  await page("none", {}, async () => {
    for (let i = 0; i < 3; i++) await W.fetch("http://192.168.1.5:47321/api/brk/square_off", { method: "POST" }).catch(() => {});
    await until(() => count(SENTENCE) > 0, "the pop-up");
    ok(count("Nothing was changed") === 1 && count(SENTENCE) === 1, `${count(SENTENCE)} pop-ups`);
  });
});

await tc("TC-APIGRD-0036", "a refused KILL says it was not sent and nothing was closed, with the way to allow it", async () => {
  await page("kill", { "GET /api/kill/eligibility": () => answer({ VET_V1: { eligible: true, mode: "LIVE", reason: "LIVE mode" } }) }, async () => {
    await until(() => button("KILL"), "the KILL button");
    button("KILL").click(); await until(() => button("CONFIRM KILL"), "the confirm tap");
    button("CONFIRM KILL").click(); await until(() => count("KILL NOT SENT") === 1, "the refusal");
    ok(POSTS.length === 1 && POSTS[0][0] === "/api/kill/VET_V1", JSON.stringify(POSTS));
    ok(text().includes("nothing was closed") && text().includes(SENTENCE) && !text().includes("control_refused") && !text().includes("KILL INCOMPLETE"), text().slice(0, 400));
  });
});

await tc("TC-APIGRD-0037", "the Wi-Fi switch: OFF with a Turn on button on this computer; state only elsewhere; not shown on a VPS", async () => {
  const st = (o) => ({ "GET /api/local-access/status": () => answer({ allow_wifi: false, can_change: true, caller: "this_computer", applies: true, ...o }),
    "POST /api/local-access/wifi": (init) => answer({ ok: true, allow_wifi: JSON.parse(init.body).allow }) });
  await page("wifi", st({}), async () => {
    await until(() => button("Turn on"), "Turn on");
    ok(text().includes("Allow control from other devices on my Wi-Fi") && state() === "Off", text());
    button("Turn on").click(); await until(() => button("Turn off"), "ON after the tap");
    ok(POSTS.length === 1 && POSTS[0][1] === '{"allow":true}' && state() === "On", JSON.stringify(POSTS));
  });
  await page("wifi", st({ can_change: false, caller: "tailscale" }), async () => {
    await until(() => text().includes("Change this on the computer that runs Scalp"), "the state");
    ok(!button("Turn"), "a button on a device that cannot change it");
  });
  await page("wifi", st({ applies: false }), async () => { await until(() => GETS.includes("/api/local-access/status"), "asked"); await sleep(60); ok(text() === "", `shown on a VPS: ${text()}`); });
  await page("wifi", { "GET /api/local-access/status": () => answer({ detail: "Not Found" }, 404) }, async () => { await until(() => GETS.includes("/api/local-access/status"), "asked"); await sleep(60); ok(text() === "", text()); });
});

await tc("TC-APIGRD-0038", "Connections on such a device says the Telegram settings are not shown there, never 'Not Configured' with an empty form", async () => {
  const base = {
    "GET /system/license": () => answer({ status: "VALID", ui_level: "admin", entitlements: {} }), "GET /zerodha/status": () => answer({ configured: true, connected: true, trading_enabled: true }),
    "GET /api/global_config": () => answer({ trade_on: true }), "GET /api/acc2/bindings": () => answer({ bindings: {}, sides: {}, valid_brokers: [], bindable: [], conflicts: [] }),
  };
  await page("connections", { ...base, "GET /api/telegram/config": () => refused(HIDDEN) }, async () => {
    await until(() => text().includes("Not shown on this device"), "the Telegram note");
    ok(text().includes(HIDDEN) && !document.querySelector('input[placeholder="Enter bot token"]') && !button("Edit channels"), "the empty form is shown");
    ok(count("Nothing was changed") === 0, "a pop-up for something the user did not do");
  });
  await page("connections", { ...base, "GET /api/telegram/config": () => answer({ bot_token: "T", channels: [] }) }, async () => {
    await until(() => text().includes("Bot token set"), "the Telegram settings on an allowed device");
    ok(!text().includes("Not shown on this device") && !!button("Edit bot token"), "changed for an allowed device");
  });
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
