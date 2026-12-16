/* eslint-env node, es2020 */
// frontend/scripts/test_fleet_views.mjs — ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) TC-FLEETAPP-0020…0025
//
// The Fleet page's Machine, Alerts, Trades and Timeline views, drawn by the REAL components (pages/Fleet.jsx and
// pages/FleetViews.jsx, bundled with esbuild) in jsdom with React 18, against a fake app backend (fetch). Clicks,
// typing and selects go through the DOM the way a browser sends them; the checks read the page and the requests.
//   node frontend/scripts/test_fleet_views.mjs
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

// ── the page, bundled with its own React, router and a location spy ──
const entry = `
import { createRoot } from "react-dom/client";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import Fleet from "./pages/Fleet.jsx";
let where = "";
function Spy() { const l = useLocation(); where = l.pathname + l.search; return null; }
export function mount(el, at) {
  const root = createRoot(el);
  root.render(<MemoryRouter initialEntries={[at]}><Spy /><Routes><Route path="/fleet" element={<Fleet />} /></Routes></MemoryRouter>);
  return { unmount: () => root.unmount(), where: () => where };
}`;
const built = esbuild.buildSync({
  stdin: { contents: entry, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error",
});

const vc = new VirtualConsole();          // jsdom's "not implemented: navigation" for the CSV link is expected
const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://127.0.0.1:47321/", pretendToBeVisual: true, virtualConsole: vc });
const W = dom.window;
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "MouseEvent", "KeyboardEvent", "getComputedStyle",
  "requestAnimationFrame", "cancelAnimationFrame", "HTMLInputElement", "HTMLSelectElement"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });
}
const OPENED = [];
W.open = (u) => { OPENED.push(u); return null; };
const BLOBS = [];
W.URL.createObjectURL = (b) => { BLOBS.push(b); return "blob:fake"; };
W.URL.revokeObjectURL = () => {};
globalThis.URL.createObjectURL = W.URL.createObjectURL;
globalThis.URL.revokeObjectURL = W.URL.revokeObjectURL;
const CLICKED_LINKS = [];
W.HTMLAnchorElement.prototype.click = function click() { CLICKED_LINKS.push({ href: this.href, download: this.download }); };

// ── the fake app backend ──
const NOW = Date.UTC(2026, 11, 16, 5, 0, 0) / 1000;          // 10:30:00 IST, 16 Dec 2026
const CALLS = [];
let ROUTES = {};
globalThis.fetch = W.fetch = async (url, opts = {}) => {
  const u = new URL(url);
  const rel = u.pathname.replace(/^\/api\/fleet-view\//, "") + u.search;
  CALLS.push({ rel, method: opts.method || "GET", body: opts.body ? JSON.parse(opts.body) : null });
  const key = Object.keys(ROUTES).find((k) => rel === k || (k.endsWith("*") && rel.startsWith(k.slice(0, -1))));
  const v = key ? ROUTES[key] : { signed_in: false };
  const body = typeof v === "function" ? v(rel, opts) : v;
  return { status: 200, json: async () => body };
};
const wrap = (data) => ({ ok: true, signed_in: true, username: "anbu", portal: "https://portal.test", fetched_at: NOW, data: { ok: true, ...data } });

const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const { mount } = mod.exports;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(cond, what, ms = 10000) {
  const t0 = Date.now();
  for (;;) {
    let v = false;
    try { v = cond(); } catch { v = false; }
    if (v) return v;
    if (Date.now() - t0 > ms) throw new Error(`timed out waiting for ${what}`);
    await sleep(15);
  }
}
const byText = (root, sel, text) => [...root.querySelectorAll(sel)].find((el) => el.textContent.trim() === text || el.textContent.includes(text));
const click = (el) => el.dispatchEvent(new W.MouseEvent("click", { bubbles: true, cancelable: true }));
function typeInto(el, value) {
  const proto = el.tagName === "SELECT" ? W.HTMLSelectElement.prototype : W.HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value);
  el.dispatchEvent(new W.Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
}
function fresh(at, width = 1280) {
  W.innerWidth = width;
  CALLS.length = 0;
  OPENED.length = 0;
  document.body.innerHTML = "";
  const el = document.createElement("div");
  document.body.appendChild(el);
  return { el, ...mount(el, at) };
}

// ── fixtures ──
const M1 = "KEY/1 ?";
const machines = [{ key: M1, label: "Ravi <b>" }, { key: "KEY-2", label: "Anbu" }];
const alertRow = (acked) => ({ id: 11, ts: NOW - 60, key: M1, machine: "Ravi <b>", kind: "ORDER_REJECTED", codename: "Velvet",
  text: "RMS <script>alert(1)</script>", ack: acked ? { user: "anbu", ts: NOW, note: "funds added" } : null, can_ack: !acked,
  cause: "Not enough margin in the Kite account.", fix: "Add funds.", debug_url: "https://claude.ai/code/new?repo=a/b&q=c" });
const sysRow = { id: 12, ts: NOW - 30, key: "KEY-2", machine: "Anbu", kind: "SYSTEM_ALERT", codename: null, text: "feed stalled",
  ack: null, can_ack: false, cause: null, fix: null, debug_url: null };
let acked = false;
const alertsAnswer = (rel) => wrap({ badge: acked ? 0 : 1, now: NOW,
  filters: { device: "", unacked: false, days: Number(new URLSearchParams(rel.split("?")[1] || "").get("days") || 1), strategy: "" },
  machines, strategies: ["Icarus", "Velvet"], alerts: [alertRow(acked), sysRow] });
const machineAnswer = wrap({ badge: 0, now: NOW, day: "2026-12-16",
  machine: { key: M1, label: "Ravi <b>", status: "ok", status_text: "online", version: "12.0.82", update_to: null, tier: "ADMIN",
    relay: true, channel: "Telegram", last_seen: NOW - 3, updated_at: NOW - 3, kite: { state: "out", checked_at: NOW }, unacked: 2 },
  has_numbers: true,
  totals: { mtm: 6090.5, booked: -4791.5, realised: 1000, unrealised: 500, charges: 123.45, open_legs: 1, closed_trades: 2, risk_to_stops: 900 },
  notes: ["Some marks are approximate or stale."],
  strategies: [{ name: "Icarus", state: "OPEN", open_legs: 1, closed_trades: 2, realised: 1000, unrealised: 500, mtm: 1500 }],
  positions: [{ symbol: "NIFTY26D2324000CE", side: "SELL", qty: 75, entry: 1234.5, strategy: "IC_V2", entry_ts: NOW - 86400 }],
  series: [[600, 1], [601, 2]], feed: [{ ts: NOW - 100, icon: "➕", kind: "TRADE_ENTRY", key: M1, machine: "Ravi <b>", text: "entered <i>x</i>" }] });
const tradesAnswer = (rel) => {
  const q = new URLSearchParams(rel.split("?")[1] || "");
  return wrap({ badge: 0, now: NOW, machines,
    filters: { device: q.getAll("device"), strategy: (q.get("strategy") || "").toUpperCase(), from: q.get("from") || "2026-12-16", to: q.get("to") || "2026-12-16" },
    totals: { legs: 2, open: 1, net: 691.475 },
    legs: [{ day: "2026-12-16", entry_ts: NOW - 900, exit_ts: NOW - 120, key: M1, machine: "Ravi <b>", strategy: "IC_V2", symbol: "NIFTY26D2324000CE",
      side: "SELL", qty: 75, entry: 100.13, exit: 90.5, net: 691.475, open: false, reason: "TP" },
    { day: "2026-12-16", entry_ts: NOW - 300, exit_ts: null, key: "KEY-2", machine: "Anbu", strategy: "IC_V2", symbol: "=HYPERLINK(1)",
      side: "BUY", qty: 75, entry: 5.05, exit: null, net: null, open: true, reason: "" }] });
};
const CSV = "day,machine\n2026-12-16,Ravi <b>\n";

await tc("TC-FLEETAPP-0020", "Alerts in the app: the website's rows, machine texts as plain text, likely cause and fix, "
  + "'Debug with Claude' only where the portal gives it (admins), no Ack on a system alert, the count on the Alerts tab", async () => {
  acked = false;
  ROUTES = { "view/alerts*": alertsAnswer, "ack": () => { acked = true; return wrap({ badge: 0 }); } };
  const p = fresh("/fleet?v=alerts&days=7");
  await until(() => document.querySelector('[data-testid="fleet-alert-rows"]'), "the alert rows");
  const txt = p.el.textContent;
  ok(CALLS[0].rel === "view/alerts?days=7", `first call ${CALLS[0].rel}`);
  ok(txt.includes("RMS <script>alert(1)</script>") && p.el.querySelectorAll("script").length === 0, "a machine text became HTML");
  ok(txt.includes("💡 Likely cause: Not enough margin in the Kite account.") && txt.includes("🔧 Fix: Add funds."), "cause / fix missing");
  ok([...p.el.querySelectorAll("button")].filter((b) => b.textContent.includes("Debug with Claude")).length === 1, "Debug with Claude count");
  ok(p.el.querySelectorAll('[data-testid="fleet-ack"]').length === 1, "the system alert has an Ack form, or the rejection has none");
  ok(txt.includes("16 Dec 10:29:00"), "the time is not the website's 'dd Mon HH:MM:SS' IST");
  await until(() => byText(p.el, '[role="tab"]', "Alerts").textContent.includes("1"), "the count to acknowledge on the Alerts tab");
  p.unmount();
});

await tc("TC-FLEETAPP-0021", "Acknowledge sends the alert and the note, the row then shows who acknowledged it and the count drops; "
  + "a filter change puts the website's filter names in the address", async () => {
  acked = false;
  ROUTES = { "view/alerts*": alertsAnswer, "ack": () => { acked = true; return wrap({ badge: 0 }); } };
  const p = fresh("/fleet?v=alerts&days=7");
  await until(() => p.el.querySelector('[data-testid="fleet-ack"] input'), "the Ack form");
  typeInto(p.el.querySelector('[data-testid="fleet-ack"] input'), "funds added");
  click(byText(p.el, '[data-testid="fleet-ack"] button', "Ack"));
  await until(() => p.el.textContent.includes("✓ anbu"), "the acknowledged row");
  const post = CALLS.find((c) => c.method === "POST");
  ok(post && post.rel === "ack" && JSON.stringify(post.body) === JSON.stringify({ id: 11, note: "funds added" }), `ack body ${JSON.stringify(post)}`);
  ok(p.el.textContent.includes("funds added") && p.el.querySelectorAll('[data-testid="fleet-ack"]').length === 0, "the row still offers Ack");
  await until(() => !/\d/.test(byText(p.el, '[role="tab"]', "Alerts").textContent), "the count on the Alerts tab to go");
  const period = [...p.el.querySelectorAll("select")].find((s) => [...s.options].some((o) => o.textContent === "30 days"));
  typeInto(period, "30");
  await until(() => p.where() === "/fleet?v=alerts&days=30", `the address (${p.where()})`);
  await until(() => CALLS.some((c) => c.rel === "view/alerts?days=30"), "a read with the new period");
  const unackBox = [...p.el.querySelectorAll('input[type="checkbox"]')][0];
  click(unackBox);
  await until(() => p.where() === "/fleet?v=alerts&unacked=1&days=30", `the address (${p.where()})`);
  p.unmount();
});

await tc("TC-FLEETAPP-0022", "A machine's page in the app: the five numbers rounded as the website (+₹6,090 / −₹4,792 / −₹123), "
  + "open positions with prices and the entry day, notes, Kite, the unacknowledged count opens its Alerts, Support goes to the website", async () => {
  acked = false;
  ROUTES = { "view/machine*": machineAnswer, "view/alerts*": alertsAnswer };
  const p = fresh("/fleet?v=alerts&days=7");
  await until(() => byText(p.el, "button", "Ravi <b>"), "the machine name in the alert row");
  click(byText(p.el, "button", "Ravi <b>"));
  await until(() => p.el.querySelector('[data-testid="fleet-machine-title"]'), "the machine page");
  ok(p.where() === "/fleet?v=machine&key=KEY%2F1+%3F", `address ${p.where()}`);
  ok(CALLS.some((c) => c.rel === "view/machine?key=KEY%2F1+%3F"), "the machine key did not go escaped to the backend");
  const txt = p.el.textContent;
  for (const s of ["+₹6,090", "−₹4,792", "+₹1,000", "+₹500", "−₹123", "risk to stops +₹900", "Kite: NOT logged in", "1,234.50",
    "15 Dec 10:30:00", "Some marks are approximate or stale.", "entered <i>x</i>", "v12.0.82", "sent to Telegram"]) {
    ok(txt.includes(s), `"${s}" missing`);
  }
  click(byText(p.el, "button", "Support ↗"));
  ok(OPENED[0] === "https://portal.test/machine/KEY%2F1%20%3F/support", `Support opened ${OPENED[0]}`);
  click(byText(p.el, "button", "Open in browser ↗"));
  ok(OPENED[1] === "https://portal.test/machine/KEY%2F1%20%3F", `Open in browser opened ${OPENED[1]}`);
  click(byText(p.el, "button", "2 unacknowledged"));
  await until(() => p.where() === "/fleet?v=alerts&device=KEY%2F1+%3F&unacked=1&days=7", `address ${p.where()}`);
  p.unmount();
});

await tc("TC-FLEETAPP-0023", "Trades in the app: filters apply on Show (ticked machines, strategy, dates), the three numbers, "
  + "open legs marked open, and Download CSV saves the website's own CSV under its name", async () => {
  ROUTES = { "view/trades*": (rel) => (rel.includes("csv=1")
    ? wrap({ filename: "fleet-trades-2026-12-16-2026-12-16.csv", rows: 2, csv: CSV }) : tradesAnswer(rel)) };
  BLOBS.length = 0;
  CLICKED_LINKS.length = 0;
  const p = fresh("/fleet?v=trades");
  await until(() => p.el.querySelector('[data-testid="fleet-trade-rows"]'), "the trade rows");
  const txt = p.el.textContent;
  ok(txt.includes("Net of closed legs") && txt.includes("+₹691") && txt.includes("100.13") && txt.includes("=HYPERLINK(1)"), "numbers / rows");
  ok(CALLS.filter((c) => c.rel.startsWith("view/trades")).length === 1, "Trades read more than once (it must not poll)");
  const anbu = [...p.el.querySelectorAll("label")].find((l) => l.textContent === "Anbu").querySelector("input");
  click(anbu);
  typeInto(p.el.querySelector('input[placeholder="e.g. IC_V2"]'), "ic_v2");
  ok(p.where() === "/fleet?v=trades", "a filter applied before Show");
  click(byText(p.el, "button", "Show"));
  await until(() => p.where() === "/fleet?v=trades&device=KEY-2&strategy=ic_v2&from=2026-12-16&to=2026-12-16", `address ${p.where()}`);
  await until(() => CALLS.some((c) => c.rel === "view/trades?device=KEY-2&strategy=ic_v2&from=2026-12-16&to=2026-12-16"), "the filtered read");
  await until(() => !p.el.querySelector('[data-testid="fleet-trades-csv"]').disabled, "the CSV button (off until the rows are in)");
  click(p.el.querySelector('[data-testid="fleet-trades-csv"]'));
  await until(() => p.el.textContent.includes("Saved fleet-trades-2026-12-16-2026-12-16.csv (2 legs)"), "the saved message");
  ok(CALLS.some((c) => c.rel === "view/trades?device=KEY-2&strategy=ic_v2&from=2026-12-16&to=2026-12-16&csv=1"), "the CSV call");
  ok(BLOBS.length === 1 && (await BLOBS[0].text()) === CSV, "the saved file is not the website's CSV");
  ok(CLICKED_LINKS.length === 1 && CLICKED_LINKS[0].download === "fleet-trades-2026-12-16-2026-12-16.csv", "file name");
  p.unmount();
});

await tc("TC-FLEETAPP-0024", "Timeline in the app: another day shows its events (time on the machine, received) without polling, "
  + "Today goes back; the dashboard's Details, Timeline and alert count open the app's pages", async () => {
  ROUTES = {
    "view/timeline*": (rel) => wrap({ badge: 0, now: NOW, day: rel.includes("day=2026-12-01") ? "2026-12-01" : "2026-12-16", today: "2026-12-16",
      live: !rel.includes("day=2026-12-01"), filters: { day: rel.includes("day=2026-12-01") ? "2026-12-01" : "2026-12-16", device: "" }, machines,
      events: [{ ts: NOW - 50, received_at: NOW - 48, icon: "✅", kind: "TRADE_EXIT", key: M1, machine: "Ravi <b>", text: "exit TP" }] }),
    "data": wrap({ user: { username: "anbu", role: "admin" }, now: NOW, totals: { mtm: 100, booked: 50, open_legs: 0, online: 1, machines: 1,
      not_reporting: [], unacked: 3, oldest_unacked: NOW - 600 }, fleet_series: [], attention: [], attention_more: 0,
      machines: [{ key: M1, label: "Ravi <b>", status: "ok", status_text: "online", version: "12.0.82", updated_at: NOW, kite: { state: "ok" },
        unacked: 0, has_numbers: true, mtm: 100, booked: 50, open_legs: 0, series: [], strategies: [], problem: false }],
      strategies: [], feed: [] }),
  };
  const p = fresh("/fleet?v=timeline&day=2026-12-01");
  await until(() => p.el.querySelector('[data-testid="fleet-timeline-rows"]'), "the timeline rows");
  ok(p.el.textContent.includes("10:29:10") && p.el.textContent.includes("10:29:12") && p.el.textContent.includes("exit TP"), "rows");
  await sleep(5600);
  ok(CALLS.filter((c) => c.rel.startsWith("view/timeline")).length === 1, "a past day kept polling");
  click(byText(p.el, "button", "Today"));
  await until(() => p.where() === "/fleet?v=timeline", `address ${p.where()}`);
  click(byText(p.el, '[role="tab"]', "Dashboard"));
  await until(() => byText(p.el, "button", "Details →"), "the dashboard");
  ok(p.where() === "/fleet", `address ${p.where()}`);
  await until(() => byText(p.el, '[role="tab"]', "Alerts").textContent.includes("3"), "the dashboard's count on the Alerts tab");
  click(byText(p.el, "button", "Details →"));
  await until(() => p.where() === "/fleet?v=machine&key=KEY%2F1+%3F", `address ${p.where()}`);
  p.unmount();
  const q = fresh("/fleet");
  await until(() => byText(q.el, "button", "Alerts to acknowledge"), "the alerts count");
  click(byText(q.el, "button", "Alerts to acknowledge"));
  await until(() => q.where() === "/fleet?v=alerts&unacked=1&days=7", `address ${q.where()}`);
  q.unmount();
});

await tc("TC-FLEETAPP-0025", "On a phone each row is a card (no wide table); a sign-in the portal ended brings back the sign-in form with the reason", async () => {
  acked = false;
  ROUTES = { "view/alerts*": alertsAnswer };
  const p = fresh("/fleet?v=alerts&days=7", 375);
  await until(() => p.el.querySelector('[data-testid="fleet-alert-rows"]'), "the alert rows");
  ok(p.el.querySelectorAll("table").length === 0 && p.el.textContent.includes("RMS <script>alert(1)</script>"), "a table on a phone");
  p.unmount();
  ROUTES = { "view/trades*": { ok: false, signed_in: false, ended: true, error: "Your Fleet Monitor sign-in has ended. Sign in again." } };
  const q = fresh("/fleet?v=trades");
  await until(() => document.querySelector('[data-testid="fleet-signin"]'), "the sign-in form");
  ok(q.el.textContent.includes("Your Fleet Monitor sign-in has ended. Sign in again."), "no reason on the sign-in form");
  q.unmount();
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
