/* eslint-env node, es2020 */
// frontend/scripts/test_ui_fleet.mjs — ── UI_FLEET_20261225 ── (TD-358) TC-UIFLT-0010…
//
// The approved changes on the app's Fleet page, drawn by the REAL components (pages/Fleet.jsx and its views, bundled
// with esbuild) in jsdom, from what the Fleet Monitor's own functions answer for a made-up fleet
// (monitor_server/test_ui_fleet.py --answers; Tuesday 17 Nov 2026, 13:05 IST) and, for a portal that was not updated
// yet, from the same answer without the new fields.
//   node frontend/scripts/test_ui_fleet.mjs
// Needs frontend/node_modules (react, react-dom, react-router-dom, jsdom, esbuild).
import fs from "fs";
import { createRequire } from "module";
import path from "path";
import { fileURLToPath } from "url";
import { spawnSync } from "child_process";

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

/* jsdom drops a colour written as var(--c-…): for the test each token gets a colour of its own, so "grey" and "red" can be read */
const COL = {};
const paint = { name: "paint", setup: (b) => b.onLoad({ filter: /src\/(tokens|components\/calm\/calm)\.js$/ }, (a) => ({ loader: "jsx",
  contents: fs.readFileSync(a.path, "utf8").replace(/var\(--c-([a-z-]+)\)/g, (_, k) => (COL[k] = COL[k] || `rgb(1, 2, ${Object.keys(COL).length + 3})`)) })) };
const built = await esbuild.build({
  stdin: { contents: `
import { createRoot } from "react-dom/client";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import Fleet from "./pages/Fleet.jsx";
let where = "";
function Spy() { const l = useLocation(); where = l.pathname + l.search; return null; }
export function mount(el, at) {
  const root = createRoot(el);
  root.render(<MemoryRouter initialEntries={[at]}><Spy /><Routes><Route path="/fleet" element={<Fleet />} /></Routes></MemoryRouter>);
  return { unmount: () => root.unmount(), where: () => where };
}`, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error", plugins: [paint],
});
const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://preview.test/", pretendToBeVisual: true });
const W = dom.window;
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "MouseEvent", "KeyboardEvent", "getComputedStyle",
  "requestAnimationFrame", "cancelAnimationFrame", "HTMLInputElement", "HTMLSelectElement", "localStorage"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });
}
W.open = () => null;

// ── what the portal answers ──
const run = spawnSync("python3", ["-B", path.join(here, "..", "..", "monitor_server", "test_ui_fleet.py"), "--answers"], { encoding: "utf8" });
if (run.status !== 0) throw new Error(`the portal's functions did not run: ${(run.stderr || run.error || "").toString().slice(0, 400)}`);
const A = JSON.parse(run.stdout);
const wrap = (data) => ({ ok: true, signed_in: true, username: "demo", portal: "https://portal.test", fetched_at: A.now, data });
const CALLS = [];
let ROUTES = {};
globalThis.fetch = W.fetch = async (url, opts = {}) => {
  const u = new URL(url);
  const rel = u.pathname.replace(/^\/api\/fleet-view\//, "") + u.search;
  CALLS.push({ rel, method: opts.method || "GET", body: opts.body ? JSON.parse(opts.body) : null });
  const key = Object.keys(ROUTES).find((k) => rel === k || (k.endsWith("*") && rel.startsWith(k.slice(0, -1))));
  const v = key ? ROUTES[key] : { ok: false };
  return { ok: true, status: 200, json: async () => (typeof v === "function" ? v(rel, opts) : v) };
};
const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(cond, what, ms = 8000) {
  const t0 = Date.now();
  for (;;) {
    let v = false;
    try { v = cond(); } catch { v = false; }
    if (v) return v;
    if (Date.now() - t0 > ms) throw new Error(`timed out waiting for ${what}`);
    await sleep(15);
  }
}
const words = (el) => el.textContent.replace(/\s+/g, " ").trim();
/* this colour is used somewhere in it (a text, a background, a line of a chart) */
const has = (root, name) => { if (!COL[name]) throw new Error(`no colour ${name}`); return root.outerHTML.includes(COL[name]); };
const click = (el) => el.dispatchEvent(new W.MouseEvent("click", { bubbles: true, cancelable: true }));
const q1 = (root, id) => root.querySelector(`[data-testid="${id}"]`);
function fresh(at, width = 1280) {
  W.innerWidth = width;
  CALLS.length = 0;
  document.body.innerHTML = "";
  const el = document.createElement("div");
  document.body.appendChild(el);
  return { el, ...mod.exports.mount(el, at) };
}
const copy = (x) => JSON.parse(JSON.stringify(x));
/* the answer of a portal from before this change */
function olderPortal(x) {
  const d = copy(x);
  for (const k of ["scope", "includes", "all_old", "reporting"]) if (d.totals) delete d.totals[k];
  for (const m of d.machines || []) delete m.as_of;
  if (d.machine) delete d.machine.as_of;
  for (const c of d.cards || []) delete c.as_of;
  return d;
}

// ── finding 11: a machine that went quiet ────────────────────────────────────────────────────────────────────────────
const LINE = "Includes Dev laptop as it was at 12:22 (−₹3,281). It is not reporting.";
await tc("TC-UIFLT-0010", "The app's Fleet page on a computer: the total says '2 of 3 machines reporting' and which old figure it includes, in the "
  + "website's words; the quiet machine's boxes, its totals, its chip and an opened strategy are grey and its 'in a trade now' dot is gone; the others keep "
  + "colour and dot; with every machine reporting the page reads as before", async () => {
  ROUTES = { data: wrap(A.fleet) };
  const p = fresh("/fleet");
  await until(() => q1(p.el, "fleet-matrix"), "the table");
  const hero = q1(p.el, "fleet-hero");
  ok(words(hero).includes("Fleet MTM today · 2 of 3 machines reporting") && words(hero).includes(LINE), `top: ${words(hero).slice(0, 260)}`);
  ok(words(q1(p.el, "fleet-hero-figure")) === "+₹1,719" && has(q1(p.el, "fleet-hero-figure"), "profit"), "the total changed");
  const rows = Object.fromEntries([...p.el.querySelectorAll('[data-testid="fleet-machine"]')].map((r) => [words(r.querySelector("button")), r]));
  const dev = rows["Dev laptop"], home = rows["Home Mac"];
  ok(words(dev).includes("−₹3,281") && words(dev).includes("4 legs open") && !words(dev).includes("●"), `quiet row ${words(dev)}`);
  const boxOf = (row, i) => row.querySelectorAll("td")[1 + ["Icarus", "Tigris", "Velvet"].indexOf(i)];
  ok(!has(dev, "loss") && boxOf(dev, "Tigris").style.background === COL["bg-tertiary"] && boxOf(dev, "Tigris").style.color === COL["text-muted"], "the quiet row is still red");
  ok(words(home).includes("●") && has(home, "profit") && boxOf(home, "Icarus").style.color === COL["text-primary"], "a reporting machine lost its colour or its dot");
  const sums = Object.fromEntries([...q1(p.el, "fleet-matrix-total").querySelectorAll("b")].map((b) => [words(b), b.style.color]));
  ok(sums["−₹3,281"] === COL["text-muted"] && sums["+₹3,000"] === COL.profit, `a strategy only the quiet machine trades: ${JSON.stringify(sums)}`);
  const chip = [...hero.querySelectorAll('[data-testid="fleet-hero-machines"] button')].find((b) => words(b).startsWith("Dev laptop"));
  ok(words(chip).includes("−₹3,281") && chip.lastElementChild.style.color === COL["text-muted"], `chip ${chip.innerHTML}`);
  ok(words(q1(p.el, "fleet-matrix")).includes("as it was when the machine stopped reporting"), "the legend does not explain the grey");
  click(boxOf(dev, "Tigris").querySelector("button"));
  const panel = await until(() => q1(p.el, "fleet-x-panel"), "the opened strategy");
  ok(words(panel).includes("Not reporting since 12:22. These are its last figures.") && words(panel).includes("−₹3,281") && !has(panel, "loss"), `panel ${words(panel).slice(0, 300)}`);
  p.unmount();
  ROUTES = { data: wrap(A.all_in) };
  const q = fresh("/fleet");
  await until(() => q1(q.el, "fleet-matrix"), "the table");
  ok(words(q1(q.el, "fleet-hero")).includes("Fleet MTM today · all 3 machines") && !words(q.el).includes("Includes ")
    && !words(q.el).includes("as it was when"), "a fleet that reports is not as before");
  q.unmount();
});

await tc("TC-UIFLT-0011", "The same on a phone, on the machine's own page and in the Day summary: the card's figures are grey, the page says "
  + "'Not reporting since 12:22', the Day summary counts '2 of 3' and names the machine; a past day is as before", async () => {
  ROUTES = { data: wrap(A.fleet), "view/machine*": (rel) => wrap(rel.includes("KEY-DEV") ? A.machine : A.machine_ok),
    "view/day*": (rel) => wrap(rel.includes("from=2026-11-16&to=2026-11-17") ? A.range : rel.includes("2026-11-16") ? A.past : A.day) };
  const p = fresh("/fleet", 390);
  await until(() => p.el.querySelectorAll('[data-testid="fleet-machine"]').length === 3, "the phone cards");
  const card = [...p.el.querySelectorAll('[data-testid="fleet-machine"]')].find((c) => words(c).includes("Dev laptop"));
  ok(words(card).includes("−₹3,281") && !has(card, "loss") && !words(card).includes("●"), `card ${words(card)}`);
  ok(words(q1(p.el, "fleet-hero")).includes(LINE), "the phone does not say it");
  p.unmount();
  const m = fresh("/fleet?v=machine&key=KEY-DEV");
  await until(() => q1(m.el, "fleet-machine-title"), "the machine page");
  ok(words(m.el).includes("Not reporting since 12:22. These are its last figures.") && !has(m.el, "loss"), `machine page ${words(m.el).slice(0, 400)}`);
  m.unmount();
  const h = fresh("/fleet?v=machine&key=KEY-HOME");
  await until(() => q1(h.el, "fleet-machine-title"), "the machine page");
  ok(!words(h.el).includes("Not reporting since") && has(h.el, "profit"), "a reporting machine's page changed");
  h.unmount();
  const d = fresh("/fleet?v=day");
  await until(() => q1(d.el, "fleet-day-cards"), "the day cards");
  const dc = [...q1(d.el, "fleet-day-cards").children].find((c) => words(c).startsWith("Dev laptop"));
  ok(words(d.el).includes("Machines reporting2 of 3") && words(d.el).includes("Includes Dev laptop as it was at 12:22. It is not reporting."), `day ${words(d.el).slice(0, 500)}`);
  ok(!has(dc, "loss") && has(q1(d.el, "fleet-day-cards"), "profit"), "the quiet card is not grey, or the others are");
  d.unmount();
  const r = fresh("/fleet?v=day&from=2026-11-16&to=2026-11-17");
  await until(() => q1(r.el, "fleet-day-cards"), "the period");
  ok(words(r.el).includes("Includes Dev laptop as it was at 12:22. It is not reporting."), "the period does not say it");
  r.unmount();
  const b = fresh("/fleet?v=day&day=2026-11-16");
  await until(() => q1(b.el, "fleet-day-cards"), "the past day");
  ok(words(b.el).includes("Machines reporting3") && !words(b.el).includes("Includes "), "a past day changed");
  b.unmount();
});

await tc("TC-UIFLT-0012", "With a Fleet Monitor that was not updated yet (it sends neither the words nor the time) the page works from the machine's "
  + "status and its last report: grey, '2 of 3 machines reporting', the machine named with its time and amount; a report from after the close is not old", async () => {
  ROUTES = { data: wrap(olderPortal(A.fleet)), "view/machine*": wrap(olderPortal(A.machine)), "view/day*": wrap(olderPortal(A.day)) };
  const p = fresh("/fleet");
  await until(() => q1(p.el, "fleet-matrix"), "the table");
  ok(words(q1(p.el, "fleet-hero")).includes("2 of 3 machines reporting") && words(q1(p.el, "fleet-hero")).includes("Includes Dev laptop as it was at 12:22 (−₹3,281). Not reporting."),
    `top ${words(q1(p.el, "fleet-hero")).slice(0, 200)}`);
  const dev = [...p.el.querySelectorAll('[data-testid="fleet-machine"]')].find((r) => words(r).startsWith("Dev laptop"));
  ok(!has(dev, "loss") && !words(dev).includes("●"), "the quiet machine is not grey");
  p.unmount();
  const m = fresh("/fleet?v=machine&key=KEY-DEV");
  await until(() => q1(m.el, "fleet-machine-title"), "the machine page");
  ok(words(m.el).includes("Not reporting since 12:22."), "the machine page does not say it");
  m.unmount();
  const d = fresh("/fleet?v=day");
  await until(() => q1(d.el, "fleet-day-cards"), "the day cards");
  ok(words(d.el).includes("Machines reporting3"), "the Day summary of an older portal");
  d.unmount();
  const evening = olderPortal(A.fleet);
  evening.machines.find((x) => x.label === "Dev laptop").updated_at = A.now + 3.2 * 3600;   // 16:17
  ROUTES = { data: wrap(evening) };
  const e = fresh("/fleet");
  await until(() => q1(e.el, "fleet-matrix"), "the table");
  ok(words(q1(e.el, "fleet-hero")).includes("all 3 machines") && !words(e.el).includes("Includes "), "a complete day is called old");
  e.unmount();
});

// ── finding 24: what needs you comes first on the phone ──────────────────────────────────────────────────────────────
const btn = (root, t) => [...root.querySelectorAll("button")].find((b) => words(b) === t);
await tc("TC-UIFLT-0015", "Needs attention in the app: on a phone it is the first box, one button a line: 'Got it' for an alert (sent through "
  + "the app's own backend; the line goes at once, or says why it did not work), 'Open' for a machine (its page); on a computer it stays under the "
  + "top; nothing to see = one quiet line", async () => {
  let refuse = true;
  ROUTES = { data: wrap(A.attn), ack: () => (refuse ? { ok: false, signed_in: true, error: "The Fleet Monitor cannot be reached." } : wrap({ badge: 1 })),
    "view/machine*": wrap(A.machine) };
  const p = fresh("/fleet", 390);
  const box = await until(() => q1(p.el, "fleet-attention"), "the box");
  const after = (a, b) => !!(a.compareDocumentPosition(b) & W.Node.DOCUMENT_POSITION_FOLLOWING);
  ok(after(box, q1(p.el, "fleet-hero")), "the box is not above the total on the phone");
  const rows = () => [...p.el.querySelectorAll('[data-testid="fleet-attention-row"]')];
  ok(rows().length === 3 && rows().map((r) => [...r.querySelectorAll("button")].map(words).join("+")).join(",") === "Got it,Got it,Open", `buttons ${rows().map(words)}`);
  ok(rows().every((r) => r.querySelector("button").style.minHeight === "44px"), "a button is too small for a thumb");
  ok(words(rows()[0]).includes("Leela office PC · Timberwolf — Strategy stopped checking <b>x</b>") && words(rows()[0]).startsWith("12:58"), words(rows()[0]));
  click(btn(rows()[0], "Got it"));
  await until(() => words(rows()[0]).includes("The Fleet Monitor cannot be reached."), "the reason");
  ok(rows().length === 3, "a refused line went away");
  refuse = false;
  click(btn(rows()[0], "Got it"));
  await until(() => rows().length === 2, "the line to go");
  const post = CALLS.filter((c) => c.method === "POST");
  ok(post.length === 2 && post.every((c) => c.rel === "ack" && c.body.id === 41 && c.body.note === ""), JSON.stringify(post));
  ok(words(q1(p.el, "fleet-attention")).startsWith("Needs attention · 2"), words(q1(p.el, "fleet-attention")).slice(0, 40));
  click(btn(rows()[1], "Open"));
  await until(() => p.where() === "/fleet?v=machine&key=KEY-DEV", p.where());
  p.unmount();
  const w = fresh("/fleet", 1280);
  await until(() => q1(w.el, "fleet-attention"), "the box");
  ok(after(q1(w.el, "fleet-hero"), q1(w.el, "fleet-attention")) && after(q1(w.el, "fleet-attention"), q1(w.el, "fleet-matrix")), "the order on a computer changed");
  w.unmount();
  ROUTES = { data: wrap(A.all_in) };
  const n = fresh("/fleet", 390);
  await until(() => q1(n.el, "fleet-hero"), "the page");
  ok(words(q1(n.el, "fleet-quiet")) === "Nothing needs you" && !q1(n.el, "fleet-attention"), "nothing to see is not said");
  n.unmount();
});

// ── finding 26: "Got it", filters that apply at once ─────────────────────────────────────────────────────────────────
/* one of the portal's pages with its own script; a sent form is noted, not sent */
function portalPage(name, at) {
  const d = new JSDOM(A.web[name], { url: `http://portal.test${at}`, runScripts: "outside-only", pretendToBeVisual: true });
  const w = d.window, sent = [], polls = [], main = w.document.querySelector("main").innerHTML;
  w.HTMLFormElement.prototype.submit = function () { sent.push([...new w.FormData(this)].map(([k, v]) => `${k}=${v}`).join("&")); };
  w.fetch = async (u) => { if (/sounds/.test(u)) return { ok: false, json: async () => ({}) }; polls.push(u); const n = polls.length; return { ok: true, redirected: false, url: String(u), text: async () => `${main}<!--${n}-->` }; };   // a page that changes with every refresh
  w.eval(A.web.js.replace("setInterval(poll,3000)", "setInterval(poll,40)"));
  const change = (el, set) => { set(el); el.dispatchEvent(new w.Event("change", { bubbles: true })); };
  return { d: w.document, sent, polls, change, close: () => w.close() };
}
await tc("TC-UIFLT-0021", "the website's filters apply as they are changed: a list at once, ticks and dates after a short wait so several go together; "
  + "a half-typed year is not sent; a From after the To takes the To along; the page does not refresh itself in between; other forms are left alone", async () => {
  ok(A.web.js.includes("setInterval(poll,3000)"), "the refresh is not every 3 s any more: change this test");
  const a = portalPage("alerts", "/alerts?days=7");
  await until(() => a.polls.length > 1, "the page's own refresh");
  a.change(a.d.querySelector('select[name="device"]'), (el) => { el.value = "KEY-HOME"; });
  await until(() => a.sent.length === 1, "the list to be sent", 300);
  ok(a.sent[0] === "device=KEY-HOME&days=7&strategy=", a.sent[0]);
  a.close();
  const t = portalPage("trades", "/trades");
  const ticks = [...t.d.querySelectorAll('input[name="device"]')];
  t.change(ticks[0], (el) => { el.checked = true; });
  await sleep(120);
  ok(t.sent.length === 0 && t.d.querySelector("form.filters").classList.contains("wait"), "a tick did not wait for the next one, or nothing shows that it was seen");
  t.change(ticks[2], (el) => { el.checked = true; });
  await until(() => t.sent.length === 1, "the ticks to be sent", 1500);
  await sleep(150);
  ok(t.sent.length === 1 && t.sent[0].startsWith("device=KEY-DEV&device=KEY-HOME&device=KEY-LEELA&"), JSON.stringify(t.sent));
  t.close();
  const y = portalPage("day", "/day");
  y.change(y.d.querySelector('input[name="from"]'), (el) => { el.value = "0002-11-17"; });
  await sleep(900);
  ok(y.sent.length === 0, `a half-typed year was sent: ${y.sent}`);
  y.change(y.d.querySelector('input[name="from"]'), (el) => { el.value = "2026-11-16"; });
  const n = y.polls.length;
  await until(() => y.sent.length === 1, "the date to be sent", 1500);
  ok(y.sent[0].includes("from=2026-11-16&to=2026-11-17") && y.polls.length === n, `${y.sent} ${y.polls.length - n} refreshes while it waited`);
  y.change(y.d.querySelector('input[name="from"]'), (el) => { el.value = "2026-11-20"; });
  await until(() => y.sent.length === 2, "the second date to be sent", 1500);
  ok(y.sent[1].includes("from=2026-11-20&to=2026-11-20"), `a From after the To did not take it along: ${y.sent[1]}`);
  y.close();
  const g = portalPage("alerts", "/alerts?days=7");
  g.change(g.d.querySelector('input[name="note"]'), (el) => { el.value = "called"; });
  await sleep(60);
  ok(g.sent.length === 0, "typing a note sent a form");
  g.close();
});

const type = (el, v) => {
  Object.getOwnPropertyDescriptor(el.constructor.prototype, "value").set.call(el, v);
  el.dispatchEvent(new W.Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
};
const posts = () => CALLS.filter((c) => c.method === "POST");
await tc("TC-UIFLT-0022", "the app's Alerts: 'Got it' with a note on each alert that waits, 'Got it, all' above the list asks once, sends them one after "
  + "another, says how far it is, and stops with the reason when one fails; Debug with Claude stands beside errors only, also with an older portal", async () => {
  const waiting = new Set([51, 53, 55]);
  let refuse = 0;
  const list = () => { const d = copy(A.alerts); for (const r of d.alerts) if (r.can_ack && !waiting.has(r.id)) { r.can_ack = false; r.ack = { user: "demo", ts: A.now, note: "" }; } return wrap(d); };
  ROUTES = { "view/alerts*": list, ack: (rel, o) => { const id = JSON.parse(o.body).id;
    if (id === refuse) return { ok: false, signed_in: true, error: "The Fleet Monitor cannot be reached." };
    waiting.delete(id); return wrap({ badge: waiting.size }); } };
  const p = fresh("/fleet?v=alerts&days=7");
  await until(() => q1(p.el, "fleet-alert-rows"), "the list");
  ok(p.el.querySelectorAll('[data-testid="fleet-ack"]').length === 3 && [...p.el.querySelectorAll('[data-testid="fleet-ack"] button')].every((b) => words(b) === "Got it"), "the buttons");
  ok([...p.el.querySelectorAll("button")].filter((b) => /Debug with Claude/.test(words(b))).length === 4, "Debug with Claude is not beside the four errors only");
  ok(!/\bAck\b|cknowledg/.test(words(p.el)), "the old word is still there");
  click(btn(p.el, "Got it, all"));
  const box = await until(() => q1(p.el, "ask"), "the question");
  ok(words(box).startsWith("Mark all 3 waiting alerts as seen?"), words(box));
  click(q1(p.el, "ask-cancel"));
  await until(() => !q1(p.el, "ask"), "the question to close");
  ok(posts().length === 0, "Cancel sent something");
  refuse = 53;
  click(btn(p.el, "Got it, all"));
  click(await until(() => q1(p.el, "ask-all"), "the question"));
  await until(() => words(p.el).includes("1 of 3 marked. The Fleet Monitor cannot be reached."), "how far it got and why");
  ok(posts().map((c) => c.body.id).join() === "51,53", JSON.stringify(posts()));
  refuse = 0;
  await until(() => btn(p.el, "Got it, all"), "the button again");
  click(btn(p.el, "Got it, all"));
  click(await until(() => q1(p.el, "ask-all"), "the question"));
  await until(() => p.el.querySelectorAll('[data-testid="fleet-ack"]').length === 0, "every alert to be marked");
  ok(posts().map((c) => c.body.id).join() === "51,53,53,55" && !btn(p.el, "Got it, all"), JSON.stringify(posts().map((c) => c.body.id)));
  p.unmount();
  const old = copy(A.alerts);
  for (const r of old.alerts) { delete r.is_error; r.debug_url = "https://claude.ai/code/new?x"; }
  ROUTES = { "view/alerts*": wrap(old) };
  const o = fresh("/fleet?v=alerts&days=7");
  await until(() => q1(o.el, "fleet-alert-rows"), "the list of an older portal");
  ok([...o.el.querySelectorAll("button")].filter((b) => /Debug with Claude/.test(words(b))).length === 4, "an older portal: a system note offers Debug with Claude");
  o.unmount();
});

await tc("TC-UIFLT-0023", "the app's Trades and Day summary: ticks, strategy and dates apply as they are changed, without a Show button; the ticks stay on "
  + "screen while the answer is on its way; a half-typed year is not asked for; an open analytics tab stays open", async () => {
  const slow = (data) => async (rel) => { await sleep(60); const d = copy(data), q = new URLSearchParams(rel.split("?")[1]);
    d.filters = { ...d.filters, device: q.getAll("device"), strategy: q.get("strategy") || "", from: q.get("from") || d.filters.from, to: q.get("to") || d.filters.to }; return wrap(d); };
  ROUTES = { "view/trades*": slow(A.trades) };
  const p = fresh("/fleet?v=trades");
  const ticks = () => [...p.el.querySelectorAll('input[type="checkbox"]')];
  await until(() => ticks().length === 3, "the machines");
  ok(!btn(p.el, "Show"), "a Show button is still there");
  click(ticks()[0]);
  await until(() => p.where().includes("device=KEY-DEV"), `the first tick (${p.where()})`);
  ok(ticks().length === 3 && ticks()[0].checked, "the ticks went away while the answer was on its way");
  click(ticks()[2]);
  await until(() => /device=KEY-DEV&device=KEY-LEELA/.test(p.where()), `the second tick (${p.where()})`);
  const from = () => p.el.querySelectorAll('input[type="date"]')[0];
  await until(() => q1(p.el, "fleet-trade-rows") || /No live trades/.test(words(p.el)), "the answer");
  const was = p.where();
  type(from(), "0002-11-17");
  await sleep(80);
  ok(p.where() === was && !CALLS.some((c) => c.rel.includes("0002-")), `a half-typed year was asked for (${p.where()})`);
  type(from(), "2026-11-16");
  await until(() => p.where().includes("from=2026-11-16&to=2026-11-17"), `the date (${p.where()})`);
  type(from(), "2026-11-20");
  await until(() => p.where().includes("from=2026-11-20&to=2026-11-20"), `a From after the To takes it along (${p.where()})`);
  p.unmount();
  ROUTES = { "view/day*": slow({ ...A.range, view: "kpis", views: [{ key: "summary", label: "Summary" }, { key: "kpis", label: "KPIs" }], analytics: { empty: "No trade." } }) };
  const d = fresh("/fleet?v=day&from=2026-11-16&to=2026-11-17&view=kpis");
  await until(() => d.el.querySelectorAll('input[type="checkbox"]').length === 3 && q1(d.el, "fleet-day-tabs"), "the period");
  ok(!btn(d.el, "Show"), "a Show button is still there");
  click(d.el.querySelectorAll('input[type="checkbox"]')[1]);
  await until(() => d.where().includes("device=KEY-HOME"), `the tick (${d.where()})`);
  ok(d.where().includes("view=kpis") && d.where().includes("from=2026-11-16&to=2026-11-17"), `the tab or the days were lost: ${d.where()}`);
  d.unmount();
});

// ── finding 25: words where codes stood ──────────────────────────────────────────────────────────────────────────────
const cells = (root) => [...root.querySelectorAll("tr")].map((r) => [...r.children].map(words).join(" | "));
const without = (x, ...keys) => { const d = copy(x); for (const r of [...(d.legs || []), ...(d.positions || [])]) for (const k of keys) delete r[k]; for (const k of keys) delete d[k]; return d; };
await tc("TC-UIFLT-0033", "the app's Trades: the code name, the contract in words with the exchange's code as its tooltip, the day in words and no "
  + "strategy id; an older portal sends neither: the code name from the app's own list, side and code as before", async () => {
  ROUTES = { "view/trades*": wrap(A.legs) };
  const p = fresh("/fleet?v=trades&strategy=TMA_V2&from=2026-11-16&to=2026-11-17");
  const box = await until(() => q1(p.el, "fleet-trade-rows"), "the trades");
  ok(cells(box).join("\n") === ["Day | In | Out | Machine | Strategy | Contract | Qty | Entry | Exit | Net | Reason",
    "Mon 16 Nov | 10:30:00 | open | Home Mac | Timberwolf | Sold 25,050 CE 24 Nov | 130 | 191.40 | — | open | ",
    "Tue 17 Nov | 09:40:00 | 11:25:00 | Home Mac | Velvet | Bought 24,200 PE 24 Nov | 195 | 4.50 | 3.20 | −₹254 | SIGNAL_FLIP",
    "Tue 17 Nov | 09:40:00 | open | Leela office PC | Bobbin | Bought BANKNIFTY 52,000 PE Nov | 30 | 210.00 | — | open | ",
    "Tue 17 Nov | 09:40:00 | open | Leela office PC | NEW_V9 | Bought =HYPERLINK(1)<b> | 65 | 5.00 | — | open | "].join("\n"), cells(box).join(" // "));
  ok(box.querySelector('[title="NIFTY26N2425050CE"]') && !/\b(TMA|VET|BB)_V\d/.test(words(p.el)), "an id is on the page, or the code is not in the tooltip");
  p.unmount();
  ROUTES = { "view/trades*": wrap(without(A.legs, "name", "contract", "strategies")) };
  const o = fresh("/fleet?v=trades&from=2026-11-16&to=2026-11-17");
  const old = cells(await until(() => q1(o.el, "fleet-trade-rows"), "the trades of an older portal"));
  ok(old[1].startsWith("Mon 16 Nov | 10:30:00 | open | Home Mac | Timberwolf | SELL NIFTY26N2425050CE | 130") && old[4].includes("| NEW_V9 | BUY =HYPERLINK(1)<b> |"), old.join(" // "));
  o.unmount();
});

await tc("TC-UIFLT-0034", "a machine's open positions in the app: contract, code name, price now and P&L (an old price says so, a missing one shows —); "
  + "what the stops can cost is written as a loss; a machine that sends no prices has no such columns and one line says why; an older portal: "
  + "as before; a quiet machine's P&L is grey", async () => {
  const show = async (data) => { ROUTES = { "view/machine*": wrap(data) }; const p = fresh("/fleet?v=machine&key=KEY-HOME");
    await until(() => q1(p.el, "fleet-machine-positions"), "the machine"); return [p, q1(p.el, "fleet-machine-positions")]; };
  const [p, box] = await show(A.priced);
  ok(cells(box).join("\n") === ["Contract | Qty | Entry | Price now | P&L | Strategy | Since", "Sold 25,050 CE 24 Nov | 130 | 191.40 | 142.10 | +₹6,409 | Timberwolf | 16 Nov 10:30:00",
    "Sold 24,800 PE 24 Nov | 195 | 88.00 | 101.50 | −₹2,632 | Icarus | 09:18:00", "Bought 23,900 PE 24 Nov | 195 | 11.00 | 7.25 old | −₹731 | Icarus | 09:18:00",
    "Bought 26,300 CE 24 Nov | 195 | 9.50 | — | — | Icarus | 09:18:00"].join("\n"), cells(box).join(" // "));
  const stop = [...p.el.querySelectorAll("span")].find((x) => words(x) === "−₹87,709");
  ok(words(p.el).includes("2 closed trades · if every stop is hit −₹87,709") && stop.style.color === COL.loss && has(box, "profit"), words(p.el).slice(0, 700));
  p.unmount();
  const [u, ub] = await show(A.unpriced);
  ok(cells(ub)[0] === "Contract | Qty | Entry | Strategy | Since" && words(ub).includes("runs v12.0.90, which does not send live prices") && !/every stop|risk to/.test(words(u.el)), words(ub));
  u.unmount();
  const [o, ob] = await show(without(A.priced, "name", "contract", "ltp", "stale", "pnl", "prices", "prices_note"));
  ok(cells(ob)[1] === "SELL NIFTY26N2425050CE | 130 | 191.40 | Timberwolf | 16 Nov 10:30:00" && !words(ob).includes("live prices"), cells(ob).join(" // "));
  o.unmount();
  const quiet = copy(A.priced);
  quiet.machine.as_of = A.now - 2580;
  const [q, qb] = await show(quiet);
  ok(words(qb).includes("+₹6,409") && !has(qb, "profit") && !has(qb, "loss"), "a quiet machine's P&L is coloured");
  q.unmount();
});

await tc("TC-UIFLT-0035", "'If every stop is hit −₹87,709', red, in the strip under the fleet's total and on the machine's card on a phone; without a known "
  + "stop the strip says 'across the fleet' and the card leaves it out", async () => {
  ROUTES = { data: wrap(A.risky) };
  for (const width of [1280, 390]) {
    const p = fresh("/fleet", width);
    const strip = await until(() => q1(p.el, "fleet-hero-strip"), "the strip");
    const amount = [...strip.querySelectorAll("span")].find((x) => words(x) === "−₹87,709");
    ok(words(strip).includes("Open legs4If every stop is hit −₹87,709") && amount.style.color === COL.loss && amount.style.whiteSpace === "nowrap", words(strip));
    if (width < 700) {
      const card = [...p.el.querySelectorAll('[data-testid="fleet-machine"]')].find((c) => words(c).includes("Home Mac"));
      ok(words(card).includes("4 open legs · if every stop is hit −₹87,709"), words(card));
    }
    ok(!words(p.el).includes("risk to stops"), "the old words are still there");
    p.unmount();
  }
  ROUTES = { data: wrap(A.fleet) };
  const n = fresh("/fleet", 390);
  await until(() => q1(n.el, "fleet-hero-strip"), "the strip");
  ok(words(q1(n.el, "fleet-hero-strip")).includes("across the fleet") && !words(n.el).includes("every stop"), "a stop nobody knows is written");
  n.unmount();
});

await tc("TC-UIFLT-0036", "Support → Health in the app: the points as a list, ✗ red first, then ✓ green; the error lines and what the machine sent are folded "
  + "away; an older portal sends no points: its raw list as before", async () => {
  ROUTES = { "view/support*": wrap(A.support) };
  const p = fresh("/fleet?v=support&key=KEY-HOME&tab=health");
  const lists = await until(() => { const l = p.el.querySelectorAll('[data-testid="sup-points"]'); return l.length === 2 && l; }, "the two answers");
  const li = [...lists[0].querySelectorAll("li")];
  ok(li.length === 10 && words(li[0]) === "✗Kite is not logged in: this machine cannot take trades" && li[0].querySelector("b").style.color === COL.danger
    && words(li[9]).startsWith("✓") && li[9].querySelector("b").style.color === COL.success, li.map(words).join(" // "));
  ok([...lists[1].querySelectorAll("li")].every((x) => words(x).startsWith("✓")), words(lists[1]));
  const folds = [...lists[0].parentElement.querySelectorAll("details")];
  ok(folds.map((f) => `${words(f.querySelector("summary"))}:${f.open}`).join() === "The error lines (2):false,Everything the machine sent:false"
    && words(folds[1]).includes('"free_gb": 1.4') && words(folds[0]).includes("Icarus retry"), folds.map(words).join(" // ").slice(0, 400));
  p.unmount();
  const older = copy(A.support);
  for (const r of older.requests) delete r.data.points;
  ROUTES = { "view/support*": wrap(older) };
  const o = fresh("/fleet?v=support&key=KEY-HOME&tab=health");
  const a = await until(() => q1(o.el, "sup-answer-health"), "the answer of an older portal");
  ok(!q1(o.el, "sup-points") && !a.querySelector("details") && words(a).includes("last error lines") && words(a).includes('"free_gb": 1.4'), words(a).slice(0, 300));
  o.unmount();
});

await tc("TC-UIFLT-0037", "days in words on the app's Fleet page: the period, one row per day, best and worst day and the health reports; what is asked for "
  + "stays 2026-11-16", async () => {
  ROUTES = { "view/day*": (rel) => wrap(rel.includes("day=2026-11-16") ? A.past : rel.includes("view=kpis") ? A.kpis : A.range),
    "view/health*": wrap({ ...A.range, reports: [{ id: 1, day: "2026-11-16", author: "demo", created: A.now - 60000, ok: 1, attention: 0, summary: "Fine.", machines: [] },
      { id: 2, day: "2025-12-30", author: "demo", created: A.now - 9e6, ok: 1, attention: 0, summary: "Fine.", machines: [] }] }) };
  const p = fresh("/fleet?v=day&from=2026-11-16&to=2026-11-17");
  const rows = await until(() => q1(p.el, "fleet-day-rows"), "the days");
  ok(words(p.el).includes("16 Nov to 17 Nov · 1 day with a summary") && cells(rows)[1].startsWith("Tue 17 Nov | 3"), `${cells(rows)} ${words(p.el).slice(0, 300)}`);
  click(btn(rows, "Tue 17 Nov"));
  await until(() => p.where() === "/fleet?v=day&day=2026-11-17", p.where());
  p.unmount();
  const k = fresh("/fleet?v=day&from=2026-11-10&to=2026-11-17&view=kpis");
  const t = words(await until(() => q1(k.el, "fleet-day-kpis"), "the figures"));
  ok(/Best day\+₹3,000Tue 17 Nov/.test(t) && /Worst day−₹1,200Mon 16 Nov/.test(t) && t.includes("start → Mon 16 Nov"), t.slice(0, 500));
  k.unmount();
  const h = fresh("/fleet?v=health");
  await until(() => h.el.querySelectorAll('[data-testid="fleet-health-report"]').length === 2, "the reports");
  const reps = [...h.el.querySelectorAll('[data-testid="fleet-health-report"]')].map(words);
  ok(reps[0].startsWith("Mon 16 Nov · 1 ok") && reps[1].startsWith("30 Dec 2025 · 1 ok") && !/20\d\d-\d\d-\d\d/.test(words(h.el)), reps.map((r) => r.slice(0, 60)).join());
  h.unmount();
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
