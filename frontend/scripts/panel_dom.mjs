/* eslint-env node, es2020 */
// frontend/scripts/panel_dom.mjs — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29) the page the tests of the one panel run in: the REAL components,
// bundled with esbuild, in jsdom, against a fake app backend that writes down every call. Shared by test_panel_view.mjs and test_panel_close.mjs.
import { createRequire } from "module";
import path from "path";
import { fileURLToPath } from "url";

const here = path.dirname(fileURLToPath(import.meta.url)), SRC = path.join(here, "..", "src");
const require = createRequire(path.join(here, "..", "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");
const esbuild = require("esbuild");

export const answer = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
/** the fake app: what it answers ("GET /path": (init, url) => answer), what was sent to it (whole), what was asked, and every pace of a second or more; fast: all of them are 20 ms */
export const app = { routes: {}, sent: [], asked: [], every: [], fast: false };

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://preview.test:47321/", pretendToBeVisual: true, virtualConsole: new VirtualConsole() });
export const W = dom.window;
export const size = (w, h) => { W.innerWidth = w; W.innerHeight = h; W.dispatchEvent(new W.Event("resize")); };
W.matchMedia = (q) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
W.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
W.fetch = async (url, init = {}) => {
  const u = new URL(url), m = (init.method || "GET").toUpperCase();
  if (m !== "GET") app.sent.push({ url: u.pathname + u.search, method: m, headers: init.headers ?? null, body: init.body ?? null }); else app.asked.push(u.pathname + u.search);
  const r = app.routes[`${m} ${u.pathname}`];
  return r ? r(init, u) : m === "GET" ? answer({}) : answer({ detail: "nobody answers this" }, 500);
};
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "CustomEvent", "KeyboardEvent", "getComputedStyle", "requestAnimationFrame",
  "cancelAnimationFrame", "localStorage", "sessionStorage", "matchMedia", "location", "history", "ResizeObserver"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });
}
globalThis.fetch = (...a) => W.fetch(...a);
// a wait of 2 seconds (the result of a KILL is awaited) is 20 ms here
for (const k of ["setTimeout", "setInterval"]) { const real = globalThis[k]; globalThis[k] = (fn, ms, ...a) => { if (ms >= 1000) app.every.push(`${k} ${ms}`); return real(fn, ms === 2000 || (app.fast && ms >= 1000) ? 20 : ms, ...a); }; }

const RealDate = Date;
/** the clock of the page stands at this moment and goes on from there */
export function clock(at) {
  const shift = at - RealDate.now();
  globalThis.Date = class extends RealDate { constructor(...a) { if (a.length) super(...a); else super(RealDate.now() + shift); } static now() { return RealDate.now() + shift; } };
}

/** the exports of a piece of source that imports from frontend/src; Page draws anything inside what the real app has around it */
export function load(source) {
  const built = esbuild.buildSync({
    stdin: { contents: `import { createRoot } from "react-dom/client"; import { HashRouter } from "react-router-dom"; import { ToastProvider } from "./components/ToastNotifications.jsx";
import { NotificationProvider } from "./context/NotificationProvider.jsx"; import { install } from "./utils/controlRefused.js";
${source}
export { install as _install };
export function _draw(el) { const r = createRoot(el); return { draw: (x) => r.render(<HashRouter><ToastProvider><NotificationProvider>{x}</NotificationProvider></ToastProvider></HashRouter>), stop: () => r.unmount() }; }`, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
    bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" }, define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error", drop: ["console"],
  });
  const mod = { exports: {} };
  new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
  mod.exports._install(W);
  return mod.exports;
}

export const text = () => document.body.textContent;
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export async function until(cond, what) { for (let i = 0; i < 300; i++) { if (cond()) return; await sleep(5); } throw new Error(`never happened: ${what}; page: ${text().slice(0, 400)}`); }
/** draw it in a page of its own, run fn, take it away again. show(M) → the element; the licence is an admin's unless the routes say otherwise; fast: see app */
export async function page(M, show, routes, fn, fast = false) {
  app.routes = { "GET /system/license": () => answer({ ui_level: "admin", plan: "PRO", status: "ACTIVE", strategies: ["*"] }), ...routes }; app.sent = []; app.asked = []; app.every = []; app.fast = fast;
  const el = document.createElement("div"); el.id = "it"; document.body.appendChild(el);
  let p = M._draw(el); p.draw(show());
  const h = { again: (x) => p.draw(x), stop: () => p.stop(), reopen: (x) => { p.stop(); el.innerHTML = ""; p = M._draw(el); p.draw(x); } };
  try { await until(() => app.asked.includes("/api/app/settings"), "the page is up"); await fn(h); } finally { p.stop(); el.remove(); await sleep(5); }
}

let pass = 0, fail = 0;
export const ok = (c, m) => { if (!c) throw new Error(m); };
export const same = (a, b, m = "") => ok(JSON.stringify(a) === JSON.stringify(b), `${m} got ${JSON.stringify(a)}, want ${JSON.stringify(b)}`);
export async function tc(id, name, fn) {
  try { await fn(); pass++; console.log(`  PASS  ${id} ${name}`); }
  catch (e) { fail++; console.log(`  FAIL  ${id} ${name}  [${e.message}]`); }
}
export function done() { console.log(`\n${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0); }
