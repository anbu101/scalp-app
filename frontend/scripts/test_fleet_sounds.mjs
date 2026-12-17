/* eslint-env node, es2020 */
// frontend/scripts/test_fleet_sounds.mjs — ── FLEET_SOUNDS_20261217 ── (TD-265) TC-FLEETAPP-0042…0044, TC-MONSRV-0181
//
// The Fleet Monitor's alert sounds, played. A fake AudioContext records every tone (so the checks hear which of the four
// sounds played, and in what order); a controllable clock stands in for the 5 s / 60 s waits and the gaps between sounds.
//   TC-FLEETAPP-0042  pages/fleetSoundKit.js: what to play from a batch (each kind once, in order; the choice kept)
//   TC-FLEETAPP-0043  pages/FleetSounds.jsx FleetSoundsWatcher (the REAL component, bundled with esbuild, in jsdom with
//                     React 18 and the app's ToastProvider) against a fake app backend
//   TC-FLEETAPP-0044  the ♪ Sounds on the Fleet page's header (pages/fleetKit.jsx Frame) and its panel
//   TC-MONSRV-0181    the website's player: the page and script the Fleet Monitor serves (monitor_server/pages.layout +
//                     APP_JS, run here with python3), in jsdom against a fake /api/v1/sounds
//   node frontend/scripts/test_fleet_sounds.mjs
// Needs frontend/node_modules (react, react-dom, react-router-dom, jsdom, esbuild) and python3 for the website's page.
import { createRequire } from "module";
import os from "os";
import path from "path";
import fs from "fs";
import { fileURLToPath } from "url";
import { spawnSync } from "child_process";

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

const entry = `
import { createRoot } from "react-dom/client";
import { ToastProvider } from "./components/ToastNotifications.jsx";
import { FleetSoundsWatcher } from "./pages/FleetSounds.jsx";
import { Frame } from "./pages/fleetKit.jsx";
import * as kit from "./pages/fleetSoundKit.js";
export { kit };
export function mountWatcher(el) {
  const r = createRoot(el);
  r.render(<ToastProvider><FleetSoundsWatcher /></ToastProvider>);
  return () => r.unmount();
}
export function mountFrame(el) {
  const r = createRoot(el);
  const ctx = { go() {}, badge: 0, onSignOut() {}, signingOut: false };
  r.render(<Frame ctx={ctx} tab="" username="anbu" portal="https://portal.test" isMobile={false}><p>body</p></Frame>);
  return () => r.unmount();
}`;
const built = esbuild.buildSync({
  stdin: { contents: entry, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error",
});

// ── the browser, the clock and the speaker ──
function fakeAudio(log, state) {
  return class FakeCtx {
    constructor() { this.state = state.value; this.currentTime = 0; this.destination = {}; this.tones = []; log.push(this); }
    resume() { this.state = "running"; return Promise.resolve(); }
    close() { this.closed = true; }
    createOscillator() {
      const ctx = this;
      const o = { type: "", frequency: { value: 0 }, connect() {}, stop() {}, start() { ctx.tones.push([o.frequency.value, o.type]); } };
      return o;
    }
    createGain() { return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} }; }
  };
}
const vc = new VirtualConsole();
const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://127.0.0.1:47321/", pretendToBeVisual: true, virtualConsole: vc });
const W = dom.window;
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "MouseEvent", "KeyboardEvent", "getComputedStyle",
  "requestAnimationFrame", "cancelAnimationFrame", "HTMLInputElement", "localStorage"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });
}
const CTX = [];
const AUDIO = { value: "running" };
W.AudioContext = fakeAudio(CTX, AUDIO);
// waits of a second or more wait for the test; shorter ones (React, the first sound of a batch) run as usual
const realSetTimeout = globalThis.setTimeout, realClearTimeout = globalThis.clearTimeout;
let LATER = [], lid = 1e6;
globalThis.setTimeout = W.setTimeout = (fn, ms = 0, ...a) => {
  if (ms >= 1000) { const id = ++lid; LATER.push({ id, ms, fn: () => fn(...a) }); return id; }
  return realSetTimeout(fn, ms, ...a);
};
globalThis.clearTimeout = W.clearTimeout = (id) => { LATER = LATER.filter((x) => x.id !== id); realClearTimeout(id); };
const sleep = (ms) => new Promise((r) => realSetTimeout(r, ms));
async function until(cond, what, ms = 5000) {
  const t0 = Date.now();
  for (;;) {
    let v = false;
    try { v = cond(); } catch { v = false; }
    if (v) return v;
    if (Date.now() - t0 > ms) throw new Error(`timed out waiting for ${what}`);
    await sleep(10);
  }
}
function runLater(pred) {                 // run the waits that match, oldest first
  const due = LATER.filter(pred);
  LATER = LATER.filter((x) => !pred(x));
  due.forEach((x) => x.fn());
  return due.length;
}

// ── the fake app backend ──
const CALLS = [];
let ANSWERS = [];
globalThis.fetch = W.fetch = async (url) => {
  const u = new URL(url);
  CALLS.push(u.pathname + u.search);
  const v = ANSWERS.length ? ANSWERS.shift() : { ok: false, signed_in: true, error: "cannot be reached" };
  return { status: v.__status || 200, json: async () => v };
};
const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const { kit, mountWatcher, mountFrame } = mod.exports;

const TONES = kit.TONES;
const heard = (from = 0) => CTX.slice(from).filter((c) => c.tones.length).map((c) =>
  Object.keys(TONES).find((k) => TONES[k].length === c.tones.length && TONES[k].every((t, i) => t[0] === c.tones[i][0] && t[2] === c.tones[i][1])) || "?");
const sound = (id, k, machine, text) => ({ id, sound: k, key: `KEY-${machine}`, machine, text });
const answer = (after, t, sounds) => ({ ok: true, signed_in: true, data: { ok: true, after, t, sounds } });

await tc("TC-FLEETAPP-0042", "what plays from a batch: each kind once, critical → negative → positive → entry, whatever the "
  + "order they came in; an id already handled never again; sounds off, or one kind off, plays and shows none of it; "
  + "every sound starts on; the choice is kept on the device", async () => {
  ok(JSON.stringify(kit.ORDER) === JSON.stringify(["critical", "loss", "win", "entry"]), "order");
  const seen = new Set();
  const all = { on: true, entry: true, win: true, loss: true, critical: true };
  const b = [sound("e1", "entry", "A", "x"), sound("e2", "win", "A", "x"), sound("e3", "win", "B", "x"),
    sound("o1", "critical", "B", "x"), sound("e4", "loss", "A", "x"), sound("e5", "bogus", "A", "x"), null];
  const r1 = kit.pick(b, all, seen);
  ok(JSON.stringify(r1.kinds) === '["critical","loss","win","entry"]' && r1.shown.length === 5, `first ${JSON.stringify(r1)}`);
  const r2 = kit.pick(b, all, seen);
  ok(r2.kinds.length === 0 && r2.shown.length === 0, "again");
  const r3 = kit.pick([sound("e6", "loss", "A", ""), sound("e7", "win", "A", "")], { ...all, loss: false }, seen);
  ok(JSON.stringify(r3.kinds) === '["win"]' && r3.shown.length === 1, `loss off ${JSON.stringify(r3)}`);
  const r4 = kit.pick([sound("e8", "critical", "A", "")], { ...all, on: false }, seen);
  ok(r4.kinds.length === 0 && seen.has("e8"), "off");
  const store = { m: {}, getItem(k) { return this.m[k] ?? null; }, setItem(k, v) { this.m[k] = String(v); } };
  ok(Object.keys(all).every((k) => kit.loadPrefs(store)[k] === true) && Object.keys(kit.loadPrefs(store)).length === 5, "defaults");
  kit.savePrefs({ ...all, entry: false }, store);
  ok(kit.loadPrefs(store).entry === false && kit.loadPrefs(store).win === true, "kept");
  store.m.fleetSounds = "{not json";
  ok(kit.loadPrefs(store).on === true, "a broken choice falls back to all on");
});

await tc("TC-FLEETAPP-0043", "the app's sounds: the first answer only sets the cursor (no replay on opening the app); then "
  + "every 5 s it asks with the cursor and plays each new kind once, in order, a moment apart, with a short toast per "
  + "event (4 at most) naming the sound, the machine and what happened; nothing twice; the device's choice applies; "
  + "signed out → asks again after a minute, from a fresh cursor", async () => {
  localStorage.clear();
  document.body.innerHTML = "<div id=r></div>";
  CALLS.length = 0; CTX.length = 0; LATER = [];
  ANSWERS = [answer(10, 1000.5, [sound("e9", "win", "Old", "from before")])];
  const stop = mountWatcher(document.getElementById("r"));
  await until(() => CALLS.length === 1 && LATER.some((x) => x.ms === 5000), "the first ask");
  ok(CALLS[0] === "/api/fleet-view/view/sounds" && heard().length === 0, `first ${CALLS[0]} ${heard()}`);
  ANSWERS = [answer(15, 1006, [sound("e11", "entry", "Dhivakar VPS", "Velvet 2-leg entry"),
    sound("e12", "win", "Ravi", "Icefield exit … P&L +5,210"), sound("e13", "loss", "Dhivakar VPS", "Velvet 2-leg exit FLIP · P&L -1,495"),
    sound("o4", "critical", "Ravi", "Offline: no check-in for 3 minutes in market hours"), sound("e14", "entry", "Ravi", "Icarus 4-leg entry")])];
  runLater((x) => x.ms === 5000);
  await until(() => heard().length === 1, "the first sound");
  runLater((x) => x.ms === 1600);
  runLater((x) => x.ms === 3200);
  runLater((x) => x.ms === 4800);
  ok(CALLS[1] === "/api/fleet-view/view/sounds?after=10&t=1000.5", `cursor ${CALLS[1]}`);
  ok(JSON.stringify(heard()) === '["critical","loss","win","entry"]', `order ${heard()}`);
  const toasts = document.body.textContent;
  ok(toasts.includes("Fleet · Critical alerts · Ravi") && toasts.includes("Offline: no check-in") && toasts.includes("Velvet 2-leg exit FLIP")
    && toasts.includes("Fleet · Entries · Ravi") && !toasts.includes("Fleet · Entries · Dhivakar VPS"), `toasts ${toasts.slice(0, 300)}`);
  // the same events again, then the device's choice (negative exits off)
  ANSWERS = [answer(15, 1011, [sound("e13", "loss", "Dhivakar VPS", "again")])];
  const n1 = CTX.length;
  runLater((x) => x.ms === 5000);
  await until(() => CALLS.length === 3 && LATER.some((x) => x.ms === 5000), "the third ask");
  ok(heard(n1).length === 0, "nothing twice");
  localStorage.setItem("fleetSounds", JSON.stringify({ on: true, loss: false }));
  ANSWERS = [answer(17, 1016, [sound("e16", "loss", "Ravi", "x"), sound("e17", "win", "Ravi", "y")])];
  runLater((x) => x.ms === 5000);
  await until(() => heard(n1).length === 1, "the win");
  ok(JSON.stringify(heard(n1)) === '["win"]', `choice ${heard(n1)}`);
  // signed out: a minute, then a fresh cursor (no replay of what came meanwhile)
  ANSWERS = [{ ok: false, signed_in: false }];
  runLater((x) => x.ms === 5000);
  await until(() => LATER.some((x) => x.ms === 60000), "the minute's wait");
  ANSWERS = [answer(30, 1100, [sound("e29", "critical", "Ravi", "meanwhile")])];
  const n2 = CTX.length;
  runLater((x) => x.ms === 60000);
  await until(() => CALLS.length === 6, "the ask after a minute");
  await sleep(30);
  ok(CALLS[5] === "/api/fleet-view/view/sounds" && heard(n2).length === 0, `after sign-out ${CALLS[5]} ${heard(n2)}`);
  stop();
});

await tc("TC-FLEETAPP-0044", "the Fleet page's header has ♪ Sounds beside Open in browser and Sign out; its panel: Play "
  + "sounds, then Entries, Positive exits, Negative exits, Critical alerts, each with a tick and a Test that plays it; "
  + "a tick is kept on the device; Play sounds off greys the four and strikes the ♪ through", async () => {
  localStorage.clear();
  document.body.innerHTML = "<div id=r></div>";
  const stop = mountFrame(document.getElementById("r"));
  const btn = await until(() => document.querySelector('[data-testid="fleet-sounds"]'), "the ♪");
  const row = btn.parentElement.parentElement;
  ok([...row.querySelectorAll("button")].map((b) => b.textContent.trim()).join("|") === "♪ Sounds|Open in browser ↗|Sign out",
    `header ${row.textContent}`);
  btn.dispatchEvent(new W.MouseEvent("click", { bubbles: true }));
  const panel = await until(() => document.querySelector('[data-testid="fleet-sounds-panel"]'), "the panel");
  ok(/Play sounds.*Entries.*Positive exits.*Negative exits.*Critical alerts/.test(panel.textContent)
    && panel.querySelectorAll('input[type="checkbox"]').length === 5 && [...panel.querySelectorAll("input")].every((x) => x.checked),
    `panel ${panel.textContent}`);
  const n = CTX.length;
  for (const k of ["entry", "win", "loss", "critical"]) {
    panel.querySelector(`[data-testid="fleet-sounds-test-${k}"]`).dispatchEvent(new W.MouseEvent("click", { bubbles: true }));
  }
  await until(() => heard(n).length === 4, "the tests");
  ok(JSON.stringify(heard(n)) === '["entry","win","loss","critical"]', `tests ${heard(n)}`);
  panel.querySelector('[data-testid="fleet-sounds-loss"]').click();
  await until(() => JSON.parse(localStorage.getItem("fleetSounds") || "{}").loss === false, "loss kept off");
  panel.querySelector('[data-testid="fleet-sounds-on"]').click();
  await until(() => btn.style.textDecoration === "line-through", "the ♪ struck through");
  ok(panel.querySelector('[data-testid="fleet-sounds-win"]').disabled && JSON.parse(localStorage.getItem("fleetSounds")).on === false,
    "off greys the four");
  stop();
});

// ── the website's player ──
const PY = `
import json, os, sys, tempfile
sys.path.insert(0, ".")
os.environ.setdefault("MONSRV_DB", os.path.join(tempfile.gettempdir(), "never_written.db"))
import pages
html = pages.layout("Fleet", "<p>fleet</p>", {"username": "anbu", "csrf": "c", "role": "admin"}, active="/")
print(json.dumps({"html": html, "js": pages.APP_JS}))
`;
const WEB = (() => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "fleet_snd_"));
  try {
    const r = spawnSync("python3", ["-I", "-B", "-c", PY], { cwd: path.join(here, "..", "..", "monitor_server"), encoding: "utf8",
      env: { ...process.env, MONSRV_DB: path.join(tmp, "m.db"), TMPDIR: tmp }, maxBuffer: 64 << 20 });
    if (r.status !== 0) throw new Error(`the portal's page did not draw: ${(r.stderr || r.error || "").toString().slice(0, 400)}`);
    return JSON.parse(r.stdout);
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
})();

await tc("TC-MONSRV-0181", "the website's ♪: until the page is clicked once it shows it needs a click; the first answer "
  + "sets the cursor only; then it plays each new kind once in order (critical, negative, positive, entry) with a box per "
  + "event; an event another tab already played is not played again; a kind ticked off, or sounds off, stays silent; "
  + "Test plays at once; signed out → it stops asking", async () => {
  const wv = new VirtualConsole();
  const d2 = new JSDOM(WEB.html.replace(/<script[^>]*><\/script>/, ""), { url: "https://portal.test/", runScripts: "outside-only", virtualConsole: wv });
  const w = d2.window;
  const ctx2 = [], st = { value: "suspended" };
  w.AudioContext = fakeAudio(ctx2, st);
  const q = [];
  let polls = null, later2 = [];
  w.setInterval = (fn) => { polls = fn; return 1; };
  w.setTimeout = (fn, ms) => { if (ms >= 1000) { later2.push({ fn, ms }); return 2; } return realSetTimeout(fn, ms); };
  const asked = [];
  w.fetch = async (u) => {
    asked.push(u);
    const v = q.length ? q.shift() : { ok: true, after: 99, t: 99, sounds: [] };
    return { status: v.__status || 200, ok: !v.__status, json: async () => v };
  };
  const hear = (from = 0) => ctx2.slice(from).filter((c) => c.tones.length).map((c) =>
    Object.keys(TONES).find((k) => TONES[k].length === c.tones.length && TONES[k].every((t, i) => t[0] === c.tones[i][0])) || "?");
  w.localStorage.setItem("fleetSounds.played", JSON.stringify(["e40"]));   // another tab played e40 already
  q.push({ ok: true, after: 40, t: 500.25, sounds: [{ id: "e39", sound: "win", machine: "Old", text: "before" }] });
  w.eval(WEB.js);
  const b = w.document.getElementById("snd");
  await until(() => asked.length === 1, "the first ask");
  await sleep(30);                                     // its answer: the cursor
  ok(asked[0] === "/api/v1/sounds" && b.classList.contains("need") && /click anywhere/.test(b.title), `need ${b.className} ${b.title}`);
  w.dispatchEvent(new w.Event("pointerdown"));
  ok(!b.classList.contains("need"), "a click lets it play");
  q.push({ ok: true, after: 45, t: 505, sounds: [
    { id: "e41", sound: "entry", machine: "Dhivakar VPS", text: "Velvet 2-leg entry <b>x</b>" },
    { id: "e40", sound: "loss", machine: "Ravi", text: "played by the other tab" },
    { id: "e42", sound: "win", machine: "Ravi", text: "Icefield exit … P&L +5,210" },
    { id: "e43", sound: "critical", machine: "Ravi", text: "RELAY_DOWN" }] });
  polls();
  await until(() => hear().length === 1, "the first sound");
  later2.splice(0).filter((x) => x.ms % 1600 === 0).forEach((x) => x.fn());
  await until(() => hear().length === 3, "the three sounds");
  ok(asked[1] === "/api/v1/sounds?after=40&t=500.25", `cursor ${asked[1]}`);
  ok(JSON.stringify(hear()) === '["critical","win","entry"]', `order ${hear()}`);
  const box = w.document.getElementById("sndt");
  ok(box.children.length === 3 && box.textContent.includes("Critical alerts · Ravi") && box.innerHTML.includes("&lt;b&gt;x&lt;/b&gt;")
    && !box.textContent.includes("other tab"), `boxes ${box.innerHTML.slice(0, 300)}`);
  // the panel: negative exits off, then sounds off
  b.dispatchEvent(new w.MouseEvent("click", { bubbles: true }));
  const p = w.document.getElementById("sndp");
  ok(!p.hidden && p.querySelectorAll("input[data-snd]").length === 4, "panel open");
  const lossBox = p.querySelector('input[data-snd="loss"]');
  lossBox.checked = false;
  lossBox.dispatchEvent(new w.Event("change", { bubbles: true }));
  q.push({ ok: true, after: 47, t: 510, sounds: [{ id: "e46", sound: "loss", machine: "Ravi", text: "x" },
    { id: "e47", sound: "entry", machine: "Ravi", text: "y" }] });
  const n = ctx2.length;
  polls();
  await until(() => hear(n).length === 1, "the entry");
  ok(JSON.stringify(hear(n)) === '["entry"]' && JSON.parse(w.localStorage.getItem("fleetSounds")).loss === false, `loss off ${hear(n)}`);
  const on = w.document.getElementById("sndon");
  on.checked = false;
  on.dispatchEvent(new w.Event("change", { bubbles: true }));
  q.push({ ok: true, after: 48, t: 515, sounds: [{ id: "e48", sound: "critical", machine: "Ravi", text: "z" }] });
  const n2 = ctx2.length;
  polls();
  await until(() => asked.length === 4, "the fourth ask");
  await sleep(30);
  ok(hear(n2).length === 0 && b.classList.contains("off") && p.querySelector('input[data-snd="win"]').disabled, "off");
  p.querySelector('button[data-test="critical"]').dispatchEvent(new w.MouseEvent("click", { bubbles: true }));
  await until(() => hear(n2).length === 1, "Test");
  ok(JSON.stringify(hear(n2)) === '["critical"]', `test ${hear(n2)}`);
  q.push({ __status: 401 });
  polls();
  await until(() => asked.length === 5, "the signed-out answer");
  await sleep(20);
  polls();
  await sleep(20);
  ok(asked.length === 5, `stopped ${asked.length}`);
  w.close();
});

console.log(`\n${fail ? "FAIL" : "OK"}: ${pass}/${pass + fail}`);
process.exit(fail ? 1 : 0);
