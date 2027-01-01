/* eslint-env node, es2020 */
// frontend/scripts/test_fleet_views.mjs — ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) TC-FLEETAPP-0020…0025
//
// The Fleet page's Machine, Alerts, Trades and Timeline views, drawn by the REAL components (pages/Fleet.jsx and
// pages/FleetViews.jsx, bundled with esbuild) in jsdom with React 18, against a fake app backend (fetch). Clicks,
// typing and selects go through the DOM the way a browser sends them; the checks read the page and the requests.
// ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) TC-FLEETAPP-0029…0032: the Day summary (a day, a period, the analytics tabs)
// and Health, drawn from what the Fleet Monitor's own functions answer (monitor_server/app_fleet.py, run here with python3)
// and read against the website's own formats (pages.inr, day_analytics._pct / _x / _hold).
// ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) TC-FLEETAPP-0035…0039: Support (the menu, the answers in the website's
// words, Logs, Settings with its live rules and Save, Actions, Audit), every change behind a fresh code, drawn from what
// the Fleet Monitor's own functions answer (app_fleet.support / support_home) and read against pages._support_result.
// ── FLEET_HERO_20261218 ── (TD-294) TC-FLEETAPP-0045…0047: the dashboard's top (pages/FleetHero.jsx): the big fleet MTM with
// Closed / Open / From high, the four figures in a strip, machines added to the chart on request, the index tickers.
//   node frontend/scripts/test_fleet_views.mjs
// Needs frontend/node_modules (react, react-dom, react-router-dom, jsdom, esbuild).
import { createRequire } from "module";
import path from "path";
import { fileURLToPath } from "url";
import { spawnSync } from "child_process";   // ── FLEET_APP_DAY_20261216 ── the portal's own answers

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
Object.defineProperty(globalThis, "localStorage", { value: W.localStorage, configurable: true });   // ── FLEET_HERO_20261218 ── the chart's picks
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
  return { ok: true, status: 200, json: async () => body };   // ── FLEET_HERO_20261218 ── ok: the Dashboard's index hook reads it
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
  click(byText(p.el, '[data-testid="fleet-ack"] button', "Got it"));   // ── UI_FLEET_20261225 ── was "Ack"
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
  + "open positions with prices and the entry day, notes, Kite, the unacknowledged count opens its Alerts (── FLEET_APP_SUPPORT_20261216 ── Support now opens the app's own: TC-FLEETAPP-0035)", async () => {
  acked = false;
  ROUTES = { "view/machine*": machineAnswer, "view/alerts*": alertsAnswer };
  const p = fresh("/fleet?v=alerts&days=7");
  await until(() => byText(p.el, "button", "Ravi <b>"), "the machine name in the alert row");
  click(byText(p.el, "button", "Ravi <b>"));
  await until(() => p.el.querySelector('[data-testid="fleet-machine-title"]'), "the machine page");
  ok(p.where() === "/fleet?v=machine&key=KEY%2F1+%3F", `address ${p.where()}`);
  ok(CALLS.some((c) => c.rel === "view/machine?key=KEY%2F1+%3F"), "the machine key did not go escaped to the backend");
  const txt = p.el.textContent;
  for (const s of ["+₹6,090", "−₹4,792", "+₹1,000", "+₹500", "−₹123", "if every stop is hit −₹900" /* ── UI_FLEET_20261225 ── (finding 25) was "risk to stops +₹900" */, "Kite: NOT logged in", "1,234.50",
    "15 Dec 10:30:00", "Some marks are approximate or stale.", "entered <i>x</i>", "v12.0.82", "sent to Telegram"]) {
    ok(txt.includes(s), `"${s}" missing`);
  }
  click(byText(p.el, "button", "Open in browser ↗"));
  ok(OPENED[0] === "https://portal.test/machine/KEY%2F1%20%3F", `Open in browser opened ${OPENED[0]}`);
  click(byText(p.el, "button", "2 alerts waiting"));   // ── UI_FLEET_20261225 ── was "2 unacknowledged"
  await until(() => p.where() === "/fleet?v=alerts&device=KEY%2F1+%3F&unacked=1&days=7", `address ${p.where()}`);
  p.unmount();
});

await tc("TC-FLEETAPP-0023", "Trades in the app: filters apply as they are changed (ticked machines, strategy, dates), the three numbers, "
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
  // ── UI_FLEET_20261225 ── (TD-358, finding 26) each change applies at once and the strategy is picked from a list (was: typed, with Show)
  await until(() => p.where() === "/fleet?v=trades&device=KEY-2&from=2026-12-16&to=2026-12-16", `address ${p.where()}`);
  const pick = () => [...p.el.querySelectorAll("select")].find((s) => [...s.options].some((o) => o.value === "IC_V2" && o.textContent === "Icarus"));
  await until(pick, "the strategies to pick from");
  typeInto(pick(), "IC_V2");
  await until(() => p.where() === "/fleet?v=trades&device=KEY-2&strategy=IC_V2&from=2026-12-16&to=2026-12-16", `address ${p.where()}`);
  await until(() => CALLS.some((c) => c.rel === "view/trades?device=KEY-2&strategy=IC_V2&from=2026-12-16&to=2026-12-16"), "the filtered read");
  await until(() => !p.el.querySelector('[data-testid="fleet-trades-csv"]').disabled, "the CSV button (off until the rows are in)");
  click(p.el.querySelector('[data-testid="fleet-trades-csv"]'));
  await until(() => p.el.textContent.includes("Saved fleet-trades-2026-12-16-2026-12-16.csv (2 legs)"), "the saved message");
  ok(CALLS.some((c) => c.rel === "view/trades?device=KEY-2&strategy=IC_V2&from=2026-12-16&to=2026-12-16&csv=1"), "the CSV call");
  ok(BLOBS.length === 1 && (await BLOBS[0].text()) === CSV, "the saved file is not the website's CSV");
  ok(CLICKED_LINKS.length === 1 && CLICKED_LINKS[0].download === "fleet-trades-2026-12-16-2026-12-16.csv", "file name");
  p.unmount();
});

await tc("TC-FLEETAPP-0024", "Timeline in the app: another day shows its events (time on the machine, received) without polling, "
  + "Today goes back; the dashboard's machine name, Timeline and alert count open the app's pages", async () => {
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
  const first = () => p.el.querySelector('[data-testid="fleet-machine"] button');   // ── FLEET_DASH_LAYOUT_20261218 ── the machine's name opens it (the table has no Details button)
  await until(() => first(), "the dashboard");
  ok(p.where() === "/fleet", `address ${p.where()}`);
  await until(() => byText(p.el, '[role="tab"]', "Alerts").textContent.includes("3"), "the dashboard's count on the Alerts tab");
  click(first());
  await until(() => p.where() === "/fleet?v=machine&key=KEY%2F1+%3F", `address ${p.where()}`);
  p.unmount();
  const q = fresh("/fleet");
  await until(() => byText(q.el, "button", "Alerts waiting"), "the alerts count");   // ── UI_FLEET_20261225 ── was "Alerts to acknowledge"
  click(byText(q.el, "button", "Alerts waiting"));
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

// ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the Day summary and Health, from the portal's own functions ─────────────
const PY = String.raw`
import sys, json
sys.path.insert(0, ".")
import app_fleet as A, day_analytics as D, pages
from datetime import datetime, timedelta
NOW = 1797397200.0                                  # 10:30 IST, 16 Dec 2026
u = {"username": "anbu", "role": "admin"}
devs = [{"key": "KEY/1 ?", "label": "Ravi <b>"}, {"key": "KEY-2", "label": "Anbu"}]
def ist(day, hh, mm):
    return (datetime.strptime(f"{day} {hh:02d}:{mm:02d}", "%Y-%m-%d %H:%M") - datetime(1970, 1, 1)).total_seconds() - 19800
today = [{"device_key": "KEY/1 ?", "day": "2026-12-16", "ts": NOW - 5,
          "totals": {"realised": 6090.5, "charges": 123.45, "closed_trades": 2, "open_legs": 1, "unrealised": 500},
          "rows": [{"id": "IC_V2", "codename": "Icarus", "state": "OPEN", "closed_trades": 2, "realised": 6090.5, "open_legs": 1, "unrealised": 500},
                   {"id": "TMA_V2", "codename": "Timberwolf", "state": "IDLE"}]},
         {"device_key": "KEY-2", "day": "2026-12-16", "ts": NOW - 9,
          "totals": {"realised": -4791.5, "charges": 60, "closed_trades": 1},
          "rows": [{"id": "VET_V1", "codename": "Velvet", "state": "FLAT", "closed_trades": 1, "realised": -4791.5}]}]
counts = {"KEY/1 ?": {"TRADE_ENTRY": 1, "CRITICAL": 1}, "KEY-2": {"TRADE_EXIT": 2, "GROUP_EXIT": 1}}
sums, legs = [], []
for i in range(1, 16):
    day = f"2026-12-{i:02d}"
    for k, f, sid, name in (("KEY/1 ?", 1, "IC_V2", "Icarus"), ("KEY-2", -1, "VET_V1", "Velvet")):
        r = ((i * 137) % 900 - 400) * f + 0.5 * (i % 3)
        sums.append({"device_key": k, "day": day, "ts": ist(day, 15, 31), "totals": {"realised": r, "charges": 20 + i % 7, "closed_trades": 2},
                     "rows": [{"id": sid, "codename": name, "closed_trades": 2, "realised": r}]})
        for j, (reason, hh) in enumerate((("TP", 9), ("SL <b>", 13))):
            e = ist(day, hh, 15 + j)
            legs.append({"device_key": k, "strategy_id": sid, "day": day, "is_open": 0,
                         "data": {"entry_ts": e, "exit_ts": e + 3900 + 60 * j, "net": r / 2 + (7.25 if j else -7.25), "reason": reason}})
sums += today
out = {"day": A.day(u, devs, today, counts, "2026-12-16", "2026-12-16", NOW, []),
       "past": A.day(u, devs, [], {}, "2026-12-02", "2026-12-16", NOW, []),
       "summary": A.day_range(u, devs, sums, counts, "2026-12-01", "2026-12-16", "2026-12-16", NOW, [], "summary", None, None),
       "health": A.health(u, [{"id": 2, "day": "2026-12-16", "author": "claude", "created": NOW - 600, "summary": "One needs a look <script>x</script>",
                               "machines": [{"key": "KEY/1 ?", "label": "Ravi <b>", "status": "ok", "text": "fine"},
                                            {"key": "KEY-2", "label": "Anbu", "status": "attention", "text": "Kite logged out <b>; log in again"}]},
                              {"id": 1, "day": "2026-12-15", "author": "claude", "created": NOW - 86400, "summary": "All quiet.", "machines": []}], NOW),
       "nohealth": A.health(u, [], NOW)}
for v in ("kpis", "equity", "strategies", "exits", "time", "weekly", "monthly"):
    out[v] = A.day_range(u, devs, sums, counts, "2026-12-01", "2026-12-16", "2026-12-16", NOW, [], v, legs, (sums, legs, {"KEY-2"}) if v == "exits" else None)
out["empty"] = A.day_range(u, devs, [], {}, "2020-01-01", "2020-01-31", "2026-12-16", NOW, [], "kpis", [], None)
k = D.kpis(D.daily(sums), D.trades(legs, "2026-12-01", "2026-12-16"))
out["want"] = {"booked": pages.inr(out["day"]["totals"]["booked"]), "net": pages.inr(out["day"]["totals"]["net"]),
               "p_booked": pages.inr(out["summary"]["totals"]["booked"]), "p_net": pages.inr(out["summary"]["totals"]["net"]),
               "win_days": D._pct(k["win_day_pct"]), "pf_days": D._x(k["pf_days"]), "avg_hold": D._hold(k["avg_hold"]),
               "median_hold": D._hold(k["median_hold"]), "t_win": D._pct(k["t_win_pct"]), "dd": pages.inr(-k["dd"]["dd"]),
               "end": pages.inr(out["equity"]["analytics"]["end"]),
               "by_day": [[r["day"], pages.inr(r["booked"]), pages.inr(-r["charges"]), pages.inr(r["net"])] for r in out["summary"]["by_day"]]}
print(json.dumps(out))
`;
const FX = (() => {
  const r = spawnSync("python3", ["-I", "-B", "-c", PY], { cwd: path.join(here, "..", "..", "monitor_server"), encoding: "utf8" });
  if (r.status !== 0) throw new Error(`the portal's functions did not run: ${(r.stderr || r.error || "").toString().slice(0, 400)}`);
  return JSON.parse(r.stdout);
})();
const dayRoute = (rel) => {
  const q = new URLSearchParams(rel.split("?")[1] || "");
  if (q.get("from") && q.get("to") && q.get("from") !== q.get("to")) {
    const v = q.get("view") || "summary";
    const base = FX[v] || FX.summary;
    return wrap({ ...base, from: q.get("from"), to: q.get("to"), filters: { from: q.get("from"), to: q.get("to"), device: q.getAll("device") } });
  }
  if (q.get("from")) return wrap({ ...FX.day, filters: { from: q.get("from"), to: q.get("to"), device: q.getAll("device") } });   // ── UI_CHECK_20261228 ── one day by its dates: the ticks come back, as from the portal
  return wrap(q.get("day") && q.get("day") !== "2026-12-16" ? FX.past : FX.day);
};
const txt = (el) => el.textContent.replace(/\s+/g, " ");

await tc("TC-FLEETAPP-0029", "The Day summary of one day in the app: the website's numbers (half-even rupees), a card per machine with "
  + "its strategies (IDLE left out) and events, machine texts as plain text, today refreshing; a machine opens its page", async () => {
  ROUTES = { "view/day*": dayRoute };
  const p = fresh("/fleet?v=day");
  await until(() => p.el.querySelector('[data-testid="fleet-day-cards"]'), "the day's cards");
  const t = txt(p.el);
  ok(CALLS[0].rel === "view/day", `asked for ${CALLS[0].rel}`);
  ok(t.includes(`Fleet booked (LIVE)${FX.want.booked}`) && t.includes(`After charges${FX.want.net}`) && t.includes("Machines reporting2"),
    `fleet numbers: want ${FX.want.booked} / ${FX.want.net}`);
  ok(t.includes("+₹6,090") && t.includes("−₹4,792") && t.includes("−₹123") && t.includes("Ravi <b>"), "half-even rupees or the label");
  ok(t.includes("events streamed: 1 entries, 0 exits, 1 critical") && t.includes("events streamed: 0 entries, 3 exits, 0 critical"), "events streamed");
  ok(t.includes("Icarus") && t.includes("Velvet") && !t.includes("Timberwolf") && t.includes("every 15 s"), "strategies or the refresh note");
  ok(p.el.querySelectorAll("b").length > 0 && !p.el.querySelector("script"), "a script tag");
  click(byText(p.el, "button", "Ravi <b>"));
  await until(() => p.where() === "/fleet?v=machine&key=KEY%2F1+%3F", `address ${p.where()}`);
  p.unmount();
});

await tc("TC-FLEETAPP-0030", "A period's Day summary in the app: totals and one row per day as the website prints them; ticks and dates "
  + "apply as they are changed; a quick pick keeps the ticks; a tab and a day open in the app with the website's filter names", async () => {
  ROUTES = { "view/day*": dayRoute };
  const p = fresh("/fleet?v=day&from=2026-12-01&to=2026-12-16");
  await until(() => p.el.querySelector('[data-testid="fleet-day-rows"]'), "the rows by day");
  const t = txt(p.el);
  ok(t.includes(`Fleet booked (LIVE)${FX.want.p_booked}`) && t.includes(`After charges${FX.want.p_net}`), "period totals");
  ok(t.includes(`1 Dec to 16 Dec · ${FX.summary.days_with_summary} days with a summary`), "the period line");   // ── UI_FLEET_20261225 ── days in words (was 2026-12-01)
  const inWords = (iso) => { const d = Number(iso.slice(8)); return `${d > 9 ? `${["Tue", "Wed", "Thu", "Fri", "Sat", "Sun", "Mon"][(d - 1) % 7]} ` : ""}${d} Dec`; };   // 1 Dec 2026 is a Tuesday; "today" is the 16th
  const rows = [...p.el.querySelectorAll('[data-testid="fleet-day-rows"] tbody tr')];
  ok(rows.length === FX.want.by_day.length + 1, `${rows.length} rows`);
  const bad = FX.want.by_day.filter(([d, b, c, n], i) => !(txt(rows[i]).startsWith(inWords(d)) && txt(rows[i]).includes(b) && txt(rows[i]).includes(c) && txt(rows[i]).includes(n)));
  ok(bad.length === 0 && txt(rows[rows.length - 1]).includes("Total"), `rows differ: ${JSON.stringify(bad.slice(0, 2))}`);
  const box = byText(p.el, "label", "Anbu").querySelector("input");
  click(box);
  // ── UI_FLEET_20261225 ── (TD-358, finding 26) a tick applies at once (was: with Show)
  await until(() => p.where() === "/fleet?v=day&from=2026-12-01&to=2026-12-16&device=KEY-2", `address ${p.where()}`);
  await until(() => CALLS.some((c) => c.rel === "view/day?from=2026-12-01&to=2026-12-16&device=KEY-2"), "the ticked request");
  await until(() => byText(p.el, "button", "This week"), "the quick picks");
  click(byText(p.el, "button", "This week"));
  await until(() => p.where() === "/fleet?v=day&from=2026-12-16&to=2026-12-16&device=KEY-2", `address ${p.where()}`);
  // ── UI_CHECK_20261228 ── (DEF-358) this Wednesday is the first day of its expiry week: one day, which has no tabs; the month has
  click(byText(p.el, "button", "This month"));
  await until(() => byText(p.el, "button", "Advanced KPIs"), "the tabs");
  click(byText(p.el, "button", "Advanced KPIs"));
  await until(() => p.where() === "/fleet?v=day&device=KEY-2&from=2026-12-01&to=2026-12-16&view=kpis", `address ${p.where()}`);
  p.unmount();
  const q = fresh("/fleet?v=day&from=2026-12-01&to=2026-12-16");
  await until(() => byText(q.el, "button", "Tue 15 Dec"), "a day in the rows");
  click(byText(q.el, "button", "Tue 15 Dec"));
  await until(() => q.where() === "/fleet?v=day&day=2026-12-15", `address ${q.where()}`);
  await until(() => q.el.textContent.includes("No snapshot for this day."), "the day's page");
  q.unmount();
});

await tc("TC-FLEETAPP-0031", "The seven analytics tabs in the app read as on the website (percentages, ratios, hold times, drawdown, the "
  + "equity curve's end), name the machines read from their ledger and the day it counts by, and a quiet period says so", async () => {
  ROUTES = { "view/day*": dayRoute };
  const want = {
    kpis: [`Win days${FX.want.win_days}`, `Profit factor (days)${FX.want.pf_days}`, `Avg hold${FX.want.avg_hold}median ${FX.want.median_hold}`,
      `Win rate${FX.want.t_win}`, `Max drawdown${FX.want.dd}`, "By day", "By trade"],
    equity: [`End: ${FX.want.end}`, "Equity curve", "Drawdown"],
    strategies: ["Icarus", "Velvet", "Net (trades)"],
    exits: ["SL <b>", "TP", "Avg / leg", "Machines: Anbu.", "Ravi <b>: no ledger yet"],
    time: ["09:00–09:59", "13:00–13:59", "Mon", "Weekday"],
    weekly: ["Week of 09 Dec 2026", "Running net"],
    monthly: ["Dec 2026", "Running net"],
  };
  const miss = [];
  for (const [v, texts] of Object.entries(want)) {
    const p = fresh(`/fleet?v=day&from=2026-12-01&to=2026-12-16&view=${v}`);
    await until(() => CALLS.length && byText(p.el, "button", "Summary") && !p.el.querySelector('[data-testid="fleet-loading"]'), `the ${v} tab`);
    for (const x of texts) if (!txt(p.el).includes(x)) miss.push(`${v}: ${x}`);
    if (v === "equity" && p.el.querySelectorAll("svg path").length < 4) miss.push("equity: no curve");
    if (p.el.querySelector("script")) miss.push(`${v}: a script tag`);
    p.unmount();
  }
  ok(miss.length === 0, `missing: ${miss.slice(0, 5).join(" | ")}`);
  // ── STATEMENT_20261224 ── (DEF-247) the note names the day the portal counts by; a portal not updated yet (no ledger_by) still says entered
  for (const [by, text] of [["exit", "counted on the day it closed; net"], [undefined, "counted on the day it was entered; net"]]) {
    ok(by === undefined || FX.exits.ledger_by === by, `the portal sends ledger_by ${FX.exits.ledger_by}`);
    ROUTES = { "view/day*": () => wrap({ ...FX.exits, ledger_by: by }) };
    const p = fresh("/fleet?v=day&from=2026-12-01&to=2026-12-16&view=exits");
    await until(() => txt(p.el).includes("Machines: Anbu."), "the ledger note");
    ok(txt(p.el).includes(text), `the note for ledger_by ${by}`);
    p.unmount();
  }
  ROUTES = { "view/day*": () => wrap(FX.empty) };
  const q = fresh("/fleet?v=day&from=2020-01-01&to=2020-01-31&view=kpis");
  await until(() => q.el.querySelector('[data-testid="fleet-day-empty"]'), "the empty note");
  ok(q.el.textContent.includes("No snapshot or trade in this period.") && q.el.textContent.includes("a past period"), "quiet period");
  q.unmount();
});

await tc("TC-FLEETAPP-0032", "Health in the app: the nightly reports, newest first, with their counts; attention first; texts plain; a "
  + "machine opens its page; Open in browser opens the website's Health; none yet says so", async () => {
  ROUTES = { "view/health": wrap(FX.health) };
  const p = fresh("/fleet?v=health");
  await until(() => p.el.querySelectorAll('[data-testid="fleet-health-report"]').length === 2, "two reports");
  const reps = [...p.el.querySelectorAll('[data-testid="fleet-health-report"]')].map(txt);
  ok(reps[0].includes("Wed 16 Dec · 1 ok, 1 need attention") && reps[1].includes("Tue 15 Dec · 0 ok, 0 need attention"), `reports: ${reps.map((r) => r.slice(0, 50))}`);
  ok(reps[0].indexOf("Anbu") < reps[0].indexOf("Ravi <b>") && reps[0].includes("One needs a look <script>x</script>")
    && reps[0].includes("Kite logged out <b>; log in again") && !p.el.querySelector("script"), "order or plain text");
  click(byText(p.el, "button", "Open in browser ↗"));
  ok(OPENED[0] === "https://portal.test/health", `opened ${OPENED[0]}`);
  click(byText(p.el, "button", "Anbu"));
  await until(() => p.where() === "/fleet?v=machine&key=KEY-2", `address ${p.where()}`);
  p.unmount();
  ROUTES = { "view/health": wrap(FX.nohealth) };
  const q = fresh("/fleet?v=health");
  await until(() => q.el.textContent.includes("No health report yet."), "the empty note");
  ok(CALLS.filter((c) => c.rel === "view/health").length === 1, "Health is read once");
  q.unmount();
});

// ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support ───────────────────────────────────────────────────────────
const PY_SUP = String.raw`
import sys, json, re, html
sys.path.insert(0, ".")
import app_fleet as A, pages, support_schema as SCH
NOW = 1797397200.0
u = {"username": "anbu", "role": "admin"}
d = {"key": "KEY/1 ?", "label": "Ravi <b>", "support_on": 1, "last_seen": NOW - 3, "app_version": "12.0.79", "tier": "ADMIN"}
d2 = {"key": "KEY-2", "label": "Anbu", "support_on": 0, "last_seen": NOW - 400, "app_version": "12.0.84", "tier": "PRO"}
devs = [d, d2]
def req(i, kind, summary, status="done", ok=True, data=None, error=None, by="anbu", via=None, ago=120, args=None):
    r = {"id": f"r{i}", "kind": kind, "summary": summary, "status": status, "by": by, "via": via, "created": NOW - ago,
         "args": args or {}, "result_at": None}
    if status == "done":
        r["result_at"] = NOW - ago + 6
        r["result"] = {"ok": ok, "data": data, "error": error}
    return r
reqs = [req(1, "health", "health", status="pending", ago=4),
        req(2, "health", "health", data={"version": "12.0.79", "uptime_s": 3600, "kite": {"ok": True, "user": "AB <b>"},
                                          "last_errors": ["10:01 ERROR bad <b>", "Traceback (most recent call last)"]}),
        req(3, "logs", "logs today · errors", data={"file": "2026-12-16.log", "matched": 3, "total_lines": 12345, "truncated": True,
                                                     "lines": ["10:00 INFO ok <i>", "10:01 ERROR bad <b>", "10:02 [ERR] x"]}),
        req(4, "logs", "list log days", data={"days": [{"file": "2026-12-16.log", "size_bytes": 1234567}, {"file": "backend.log", "size_bytes": 99}]}),
        req(5, "set", "set VET_V1 quantity.lots = 3", data={"setting": "VET_V1.quantity.lots", "before": 2, "after": 3, "clamped": True, "backup": "vet.json.bak"}),
        req(6, "restart", "restart the app", data={"boot_id": "b1", "exits_in_s": 2, "open_live_legs": 0, "supervised": "systemd"}, via="cli"),
        req(7, "update", "update to Min App Ver", data={"requested": True, "from_version": "12.0.79", "to_version": "12.0.82", "starts_in_s": 8, "open_live_legs": 0}),
        req(8, "rollback", "roll back to the previous version", ok=False,
            error="refused: 5 LIVE leg(s) open on this machine; send confirm: true to roll back anyway"),
        req(9, "update", "update to Min App Ver", ok=False,
            error="refused: market hours (09:00–15:35 IST) — update restarts the app and its strategies; send confirm: true to do it anyway"),
        req(10, "logs", "logs 2026-12-14", status="expired", ago=900),
        req(11, "settings", "settings", data={"version": "12.0.79", "x": [1, "<b>"]}),
        req(12, "set", "set global.trade_on = off", ok=False, error="unknown setting <b>")]
strip = lambda h: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", h))).strip()
out = {"answers": A.support(u, d, "health", reqs, [], NOW, devs),
       "web": {r["id"]: strip(pages._support_result(r, NOW)) for r in reqs},
       "home": A.support_home(u, devs, {"KEY/1 ?": reqs[1]}, NOW),
       "viewer": A.support({"username": "v", "role": "viewer"}, d, "health", [], [], NOW, devs)}
logs = [req(20, "logs", "logs 2026-12-15 · grep GTT", data={"file": "2026-12-15.log", "matched": 0, "total_lines": 10, "lines": []},
            args={"day": "2026-12-15", "errors": True, "grep": "GTT", "tail": 1000})]
out["logs"] = A.support(u, d, "logs", logs, [], NOW, devs)
modes = ["OFF", "PAPER", "LIVE", "PAPER_LIVE"]
cfgs = {sid: {"trade_execution_mode": "PAPER"} for sid in SCH.SCHEMA}
cfgs["VET_V1"] = {"trade_execution_mode": "PAPER", "quantity": {"lots": 2}, "flip_guard_enabled": False, "flip_guard_start": "09:20"}
cfgs["IC_V2"] = {"trade_execution_mode": "OFF", "exit_mode": "NEXT_OPEN"}
cfgs["SCALP_V1"] = {"trade_execution_mode": "OFF"}
cfgs["TSG_V2"] = {"trade_execution_mode": "PAPER", "legs": [{"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 12.5},
                                                              {"id": "L2", "action": "BUY", "opt_type": "PE"}]}
licensed = [s for s in SCH.SCHEMA if s != "HA_V1"]
sdata = {"version": "12.0.84", "ui_level": "admin", "global_config": {"trade_on": True}, "mode_values": modes,
         "mode_key": "trade_execution_mode", "strategies": cfgs, "entitlements": {"strategies": licensed, "max_lots": 5},
         "app_settings": {"ui": {"show_fleet": True}}}
sreq = {"id": "s1", "kind": "settings", "summary": "settings", "status": "done", "by": "anbu", "created": NOW - 60, "result_at": NOW - 55,
        "result": {"ok": True, "data": sdata}}
setres = [req(30, "set", "set VET_V1 quantity.lots = 3", data={"setting": "VET_V1.quantity.lots", "before": 2, "after": 3})]
out["settings"] = {sid: A.support(u, d, "settings", [], [], NOW, devs, sreq, setres, False, sid) for sid in licensed}
out["settings_default"] = A.support(u, d, "settings", [], [], NOW, devs, sreq, setres, False, None)
out["settings_pending"] = A.support(u, d, "settings", [], [], NOW, devs, {"id": "s0", "kind": "settings", "status": "pending",
                                    "created": NOW - 4, "by": "anbu", "summary": "settings"}, None, False, None)
acts = [reqs[8], reqs[5]]
out["actions"] = A.support(u, d, "actions", acts, [], NOW, devs, min_version="12.0.90", is_vps=True)
out["desktop"] = A.support(u, d, "actions", [], [], NOW, devs, min_version="12.0.90", is_vps=False)
out["audit"] = A.support(u, d, "audit", [], [{"ts": NOW - 100, "username": "anbu", "action": "support_ask",
                                              "detail": "KEY/1 ? restart the app <b> (from the Scalp app)"},
                                             {"ts": NOW - 90, "username": "anbu", "action": "support_result", "detail": "KEY/1 ? restart → ok"}], NOW, devs)
print(json.dumps(out))
`;
const SX = (() => {
  const r = spawnSync("python3", ["-I", "-B", "-c", PY_SUP], { cwd: path.join(here, "..", "..", "monitor_server"), encoding: "utf8", maxBuffer: 64 << 20 });
  if (r.status !== 0) throw new Error(`the portal's functions did not run: ${(r.stderr || r.error || "").toString().slice(0, 600)}`);
  return JSON.parse(r.stdout);
})();
const norm = (t) => t.replace(/\s+/g, " ").trim();
const supKey = encodeURIComponent("KEY/1 ?");
let SUP_VIEW = null;
let ASKED = [];
const supRoutes = (extra = {}) => ({
  "view/support*": (rel) => {
    const q = new URLSearchParams(rel.split("?")[1] || "");
    if (!q.get("key")) return wrap(SX.home);
    return wrap(typeof SUP_VIEW === "function" ? SUP_VIEW(q) : SUP_VIEW);
  },
  "support/ask": (rel, opts) => {
    const b = JSON.parse(opts.body);
    ASKED.push(b);
    if (["set", "restart", "update", "rollback"].includes(b.kind) && b.code !== "654321") {
      return { ok: false, signed_in: true, code_failed: true, error: "That code did not work: type the code your authenticator app shows now." };
    }
    return { ok: true, signed_in: true, data: { ok: true, id: "n1", summary: b.kind } };
  },
  "support/save": (rel, opts) => {
    const b = JSON.parse(opts.body);
    ASKED.push(b);
    if (b.code !== "654321") return { ok: false, signed_in: true, code_failed: true, error: "That code did not work: type the code your authenticator app shows now." };
    return { ok: true, signed_in: true, data: { ok: true, made: Object.keys(b.fields) } };
  },
  ...extra,
});
async function typeCode(p, code) {
  const inp = await until(() => p.el.querySelector('[data-testid="sup-code-input"]'), "the code prompt");
  typeInto(inp, code);
  click(p.el.querySelector('[data-testid="sup-code-send"]'));
}

await tc("TC-FLEETAPP-0035", "Support in the app: the menu lists every machine (version, seen, remote support ON / OFF, last request), "
  + "machine texts plain; a machine opens its Support page; the Fleet tabs carry Support in the website's place; a machine's page "
  + "opens the app's Support (no longer the website); Open in browser opens the website's Support", async () => {
  ROUTES = supRoutes();
  const p = fresh("/fleet?v=support");
  await until(() => p.el.querySelector('[data-testid="sup-home"]'), "the menu");
  const t = norm(p.el.querySelector('[data-testid="sup-home"]').textContent);
  ok(t.includes("Ravi <b>") && t.includes("v12.0.79") && t.includes("3 s ago") && t.includes("ON") && t.includes("OFF")
    && t.includes("✓ health · 10:28:06 IST · anbu") && !p.el.querySelector("b b"), `menu: ${t.slice(0, 300)}`);
  const tabs = [...p.el.querySelectorAll('[data-testid="fleet-tabs"] [role=tab]')].map((b) => b.textContent.trim());
  ok(tabs.join("|") === "Dashboard|Alerts|Trades|Timeline|Day summary|Support|Screener|Health", `tabs ${tabs}`);   // WEEKLY_TESTS_20270101 (DEF-456): + Screener
  ok(p.el.querySelector('[data-testid="fleet-tabs"] [aria-selected="true"]').textContent.trim() === "Support", "Support tab on");
  click(byText(p.el, "button", "Open in browser ↗"));
  ok(OPENED[0] === "https://portal.test/support", `opened ${OPENED[0]}`);
  SUP_VIEW = SX.answers;
  click(byText(p.el, "button", "Ravi <b>"));
  await until(() => p.where() === "/fleet?v=support&key=KEY%2F1+%3F", `address ${p.where()}`);
  await until(() => p.el.querySelector('[data-testid="sup-title"]'), "the machine's Support page");
  ok(norm(p.el.querySelector('[data-testid="sup-title"]').textContent) === "Support · Ravi <b>", "title");
  p.unmount();
  ROUTES = { "view/machine*": machineAnswer, ...supRoutes() };
  const q = fresh(`/fleet?v=machine&key=${supKey}`);
  await until(() => q.el.querySelector('[data-testid="fleet-machine-title"]'), "the machine page");
  click(byText(q.el, "button", "Support →"));
  await until(() => q.where() === "/fleet?v=support&key=KEY%2F1+%3F", `address ${q.where()}`);
  ok(OPENED.length === 0, "nothing opened in the browser");
  q.unmount();
});

await tc("TC-FLEETAPP-0036", "Every answer reads as the website's (pages._support_result, word for word: health, a log with its error "
  + "lines in red, log days, a setting, restart, update, a refusal with how to go ahead, waiting, expired); Run health check asks "
  + "at once with no code; a viewer gets the Health tab only", async () => {
  ROUTES = supRoutes();
  SUP_VIEW = SX.answers;
  ASKED = [];
  const p = fresh(`/fleet?v=support&key=${supKey}`);
  await until(() => p.el.querySelectorAll("[data-req]").length === 12, "twelve answers");
  const bad = [];
  for (const [id, web] of Object.entries(SX.web)) {
    const el = p.el.querySelector(`[data-req="${id}"]`);
    if (!el || norm(el.textContent) !== web) bad.push(`${id}: app «${el ? norm(el.textContent).slice(0, 160) : "missing"}» web «${web.slice(0, 160)}»`);
  }
  ok(!bad.length, bad.join(" || "));
  const red = [...p.el.querySelectorAll('[data-testid="sup-log"] b')].map((b) => b.textContent.trim());
  ok(red.join("|") === "10:01 ERROR bad <b>|10:02 [ERR] x", `red lines ${red}`);
  ok(p.el.querySelector('[data-req="r8"]').textContent.includes("To go ahead anyway, tick the box beside its button and press it again."), "the hint");
  ok(p.el.querySelector('[data-testid="sup-earlier"] summary').textContent.trim() === "Earlier requests (11)", "earlier folded");
  click(p.el.querySelector('[data-testid="sup-run-health"]'));
  await until(() => ASKED.length === 1, "the health request");
  ok(JSON.stringify(ASKED[0]) === JSON.stringify({ key: "KEY/1 ?", kind: "health" }) && !p.el.querySelector('[data-testid="sup-code"]'),
    `asked ${JSON.stringify(ASKED)}`);
  p.unmount();
  SUP_VIEW = SX.viewer;
  const v = fresh(`/fleet?v=support&key=${supKey}&tab=logs`);
  await until(() => v.el.querySelector('[data-testid="sup-tabs"]'), "the viewer's page");
  const vt = [...v.el.querySelectorAll('[data-testid="sup-tabs"] [role=tab]')].map((b) => b.textContent.trim());
  ok(vt.join("|") === "Health" && v.el.querySelector('[data-testid="sup-run-health"]'), `viewer tabs ${vt}`);
  v.unmount();
});

await tc("TC-FLEETAPP-0037", "Logs: the quick buttons ask with the website's fields, the form starts from the last read (day, errors "
  + "only, containing, lines) and Read log sends it; a read needs no code; the page reads the machine again within seconds while an "
  + "answer is awaited", async () => {
  ROUTES = supRoutes();
  SUP_VIEW = SX.logs;
  ASKED = [];
  const p = fresh(`/fleet?v=support&key=${supKey}&tab=logs`);
  const form = await until(() => p.el.querySelector('[data-testid="sup-logs-form"]'), "the log form");
  const sels = form.querySelectorAll("select");
  ok(sels[0].value === "2026-12-15" && sels[1].value === "errors" && form.querySelector("input:not([type])").value === "GTT"
    && sels[2].value === "1000", `form ${[...sels].map((x) => x.value)}`);
  ok([...sels[0].options].map((o) => o.textContent).slice(0, 3).join("|") === "Today|Yesterday|Mon 14 Dec", "days");
  for (const b of ["Errors today", "Last 400 lines today", "Market open 09:15–09:30", "Errors yesterday", "List log days"]) click(byText(form, "button", b));
  await until(() => ASKED.length === 5, "five quick reads");
  typeInto(form.querySelector("input:not([type])"), "order 2512");
  click(form.querySelector('[data-testid="sup-read-log"]'));
  await until(() => ASKED.length === 6, "the form's read");
  const want = [{ kind: "logs", show: "errors" }, { kind: "logs", tail: "400" }, { kind: "logs", from: "09:15", to: "09:30" },
    { kind: "logs", day: "yesterday", show: "errors" }, { kind: "logs", list: "1" },
    { kind: "logs", day: "2026-12-15", show: "errors", grep: "order 2512", from: "", to: "", tail: "1000" }].map((x) => JSON.stringify({ key: "KEY/1 ?", ...x }));
  ok(ASKED.map((x) => JSON.stringify(x)).join("\n") === want.join("\n"), `asked ${JSON.stringify(ASKED)}`);
  ok(!p.el.querySelector('[data-testid="sup-code"]') && ASKED.every((x) => !("code" in x)), "no code for a read");
  p.unmount();
});

await tc("TC-FLEETAPP-0038", "Settings: waiting for the read says so; the global switch, the rail (shown, then Others), every "
  + "strategy's controls start at the portal's values; the website's rules show, hide and disable fields live; Save with nothing "
  + "changed sends nothing; LIVE asks first (Cancel sends nothing); a change asks for a code, a wrong code keeps the prompt with the portal's words, the right one sends only "
  + "the changed fields with their types and the LIVE tick; the trading switch asks for a code too; a narrow window picks the "
  + "strategy from one drop-down", async () => {
  ROUTES = supRoutes();
  SUP_VIEW = SX.settings_pending;
  const w = fresh(`/fleet?v=support&key=${supKey}&tab=settings`);
  await until(() => w.el.querySelector('[data-testid="sup-settings-pending"]'), "waiting");
  ok(norm(w.el.querySelector('[data-testid="sup-settings-pending"]').textContent).startsWith("⏳ Reading the settings from the machine… (asked 4 s ago"), "pending text");
  ok(CALLS.some((c) => c.rel.includes("view/support?") && c.rel.endsWith("&opened=1")), "the first read says opened");
  w.unmount();
  // every strategy's form starts at the portal's values
  const bad = [];
  let n38 = 0, n38hidden = 0;
  for (const [sid, view] of Object.entries(SX.settings)) {
    SUP_VIEW = view;
    const p = fresh(`/fleet?v=support&key=${supKey}&tab=settings&s=${sid}`);
    const form = await until(() => p.el.querySelector('[data-testid="sup-strategy"]'), `${sid}'s form`);
    const conditional = new Set();   // fields drawn only while their rule holds (the website draws them hidden)
    for (const gr of view.settings.strategy.groups) {
      for (const it of gr.items) {
        if (it.kind === "field" && (gr.when || it.when)) (it.ctls || []).forEach((c) => conditional.add(c.path));
        if (it.kind === "grid" && gr.when) it.rows.forEach((r) => r.cells.forEach((c) => { conditional.add(c.path); if (c.unit) conditional.add(c.unit.path); }));
      }
    }
    for (const [path, [raw]] of Object.entries(view.settings.strategy.values)) {
      const el = [...form.querySelectorAll("[aria-label]")].find((e) => e.getAttribute("aria-label") === path);
      if (!el) { if (!conditional.has(path)) bad.push(`${sid} ${path}: no control`); else n38hidden++; continue; }
      n38++;
      if (el.getAttribute("role") === "radiogroup") {          // mode / seg: the picked button is the value's
        const on = [...el.querySelectorAll("[role=radio]")].filter((b) => b.getAttribute("aria-checked") === "true");
        const opts = view.settings.strategy.groups.flatMap((gr) => gr.items).flatMap((it) => it.ctls || []).find((c) => c.path === path);
        const vals = (opts?.options || []).map((o) => String(Array.isArray(o) ? o[0] : o));
        if (vals.includes(raw) ? on.length !== 1 : on.length !== 0) bad.push(`${sid} ${path}: ${on.length} picked for ${raw}`);
      } else if (el.type === "checkbox") {
        if ((el.checked ? "true" : "false") !== raw) bad.push(`${sid} ${path}: ${el.checked} ≠ ${raw}`);
      } else if (el.tagName === "SELECT") {
        if ([...el.options].some((o) => o.value === raw) && el.value !== raw) bad.push(`${sid} ${path}: ${el.value} ≠ ${raw}`);
      } else if (el.value !== raw) bad.push(`${sid} ${path}: ${el.value} ≠ ${raw}`);
    }
    p.unmount();
  }
  ok(!bad.length && n38 > 250, `${n38} controls (${n38hidden} hidden by their rule): ${bad.slice(0, 8).join(" | ")}`);

  SUP_VIEW = (q) => SX.settings[q.get("s")] || SX.settings_default;
  ASKED = [];
  const p = fresh(`/fleet?v=support&key=${supKey}&tab=settings`);
  await until(() => p.el.querySelector('[data-testid="sup-strategy"]'), "the default strategy");
  const g = norm(p.el.querySelector('[data-testid="sup-global"]').textContent);
  ok(g.includes("as of 10:29:05 IST · v12.0.84 · admin user") && g.includes("Trading switch: ON") && g.includes("Turn off"), `global ${g}`);
  const railSids = [...p.el.querySelectorAll('[data-testid="sup-rail"] [data-sid]')].map((b) => b.getAttribute("data-sid"));
  const want = SX.settings_default.settings.rail;
  ok(railSids.join() === [...want.filter((r) => !r.other), ...want.filter((r) => r.other)].map((r) => r.sid).join()
    && norm(p.el.querySelector('[data-testid="sup-rail"] details summary').textContent) === "Others · 2 switched off", `rail ${railSids}`);
  ok(p.el.querySelector('[data-testid="sup-changes"] [data-req="r30"]').textContent.includes("VET_V1.quantity.lots: 2 → 3"), "the change on top");
  ok(p.el.textContent.includes("1 other strategy file on the machine is not in this licence and is not shown: HA_V1."), "hidden note");
  ok(p.el.querySelector('[data-testid="sup-machine-box"]').textContent.includes("App settings (1)"), "machine box");
  click(p.el.querySelector('[data-sid="VET_V1"]'));
  await until(() => p.where().endsWith("&tab=settings&s=VET_V1"), `address ${p.where()}`);
  const form = await until(() => (p.el.querySelector('[data-testid="sup-strategy"]')?.textContent.includes("VET_V1") ? p.el.querySelector('[data-testid="sup-strategy"]') : null), "VET's form");
  const fg = () => form.querySelector('[aria-label="flip_guard_start"]');
  ok(fg().disabled === true, "flip guard times off while the guard is off");
  typeInto(form.querySelector('[aria-label="flip_guard_enabled"]'), "true");
  await until(() => fg().disabled === false, "the guard on enables its times");
  typeInto(form.querySelector('[aria-label="flip_guard_enabled"]'), "false");
  await until(() => fg().disabled === true, "and off again");
  click(form.querySelector('[data-testid="sup-save"]'));
  await until(() => form.textContent.includes("Nothing changed."), "nothing changed");
  ok(ASKED.length === 0 && !p.el.querySelector('[data-testid="sup-code"]'), "nothing sent");
  typeInto(form.querySelector('[aria-label="quantity.lots"]'), "4");
  click(byText(form, "[role=radio]", "🟢 Live"));
  await until(() => form.querySelector('[data-testid="sup-changed"]')?.textContent === "2 changed", "two changed");
  // ── LIVE_CONFIRM_20261224 ── (TD-340) LIVE asks first: Cancel sends nothing and keeps the form, Confirm goes on to the code
  const asks = () => p.el.querySelector('[data-testid="live-confirm"]');
  click(form.querySelector('[data-testid="sup-save"]'));
  const q = norm((await until(asks, "the LIVE question")).textContent);
  ok(q.includes("Turn LIVE on for Velvet on Ravi <b>?") && q.includes("PAPER → LIVE") && q.includes("2 → 4 lots (130 → 260 quantity)")
    && q.includes("Trading is on."), `question ${q}`);
  click(p.el.querySelector('[data-testid="live-confirm-cancel"]'));
  await until(() => !asks(), "the question closes");
  ok(!p.el.querySelector('[data-testid="sup-code"]') && form.querySelector('[aria-label="quantity.lots"]').value === "4"
    && form.querySelector('[data-testid="sup-changed"]').textContent === "2 changed", "Cancel keeps the form as typed and sends nothing");
  click(form.querySelector('[data-testid="sup-save"]'));
  await until(asks, "the question again");
  click(p.el.querySelector('[data-testid="live-confirm-ok"]'));
  await until(() => p.el.querySelector('[data-testid="sup-code"]'), "the code prompt");
  const pr = norm(p.el.querySelector('[data-testid="sup-code"]').textContent);
  ok(pr.includes("Save 2 changes to") && pr.includes("on Ravi <b>") && pr.includes("trade_execution_mode: PAPER → LIVE")
    && pr.includes("quantity.lots: 2 → 4"), `prompt ${pr}`);
  await typeCode(p, "111 111");
  await until(() => p.el.querySelector('[data-testid="sup-code-error"]'), "the wrong-code line");
  ok(p.el.querySelector('[data-testid="sup-code-error"]').textContent.startsWith("That code did not work")
    && p.el.querySelector('[data-testid="sup-code-input"]').value === "", "wrong code stays open, emptied");
  await typeCode(p, "654 321");
  await until(() => !p.el.querySelector('[data-testid="sup-code"]'), "the prompt closes");
  const saves = ASKED.filter((x) => "fields" in x);
  ok(saves.length === 2 && JSON.stringify(saves[1]) === JSON.stringify({ key: "KEY/1 ?", strategy: "VET_V1",
    fields: { trade_execution_mode: ["LIVE", "str"], "quantity.lots": ["4", "int"] }, confirm: true, code: "654321" }),
  `save ${JSON.stringify(saves)}`);
  await until(() => p.el.querySelector('[data-testid="sup-note"]'), "the note");
  ok(norm(p.el.querySelector('[data-testid="sup-note"]').textContent).startsWith("✓ Sent 2 changes"), "sent note");
  ok(CALLS.filter((c) => c.method === "GET").every((c) => !c.rel.includes("654321") && !c.rel.includes("111111")), "the code never in a read");
  ASKED = [];
  click(p.el.querySelector('[data-testid="sup-trade-switch"]'));
  await typeCode(p, "654321");
  await until(() => ASKED.length === 1, "the switch");
  ok(JSON.stringify(ASKED[0]) === JSON.stringify({ key: "KEY/1 ?", kind: "set", path: "global.trade_on", value: "off", code: "654321" }),
    `switch ${JSON.stringify(ASKED)}`);
  p.unmount();
  // IC_V2: the exit mode shows its own fields
  SUP_VIEW = SX.settings.IC_V2;
  const ic = fresh(`/fleet?v=support&key=${supKey}&tab=settings&s=IC_V2`);
  const icf = await until(() => ic.el.querySelector('[data-testid="sup-strategy"]'), "IC_V2's form");
  const shown = (label) => !!icf.querySelector(`[data-field="${label}"]`);
  ok(shown("Next-Open Close") && !shown("Exit Time"), "next-open fields first");
  const em = icf.querySelector('[aria-label="exit_mode"]');
  const other = em.tagName === "SELECT" ? [...em.options].find((o) => o.value !== "NEXT_OPEN").value : null;
  if (em.tagName === "SELECT") typeInto(em, other);
  else click([...em.querySelectorAll("[role=radio]")].find((b) => b.getAttribute("aria-checked") !== "true"));
  await until(() => shown("Exit Time") && !shown("Next-Open Close"), "another exit mode shows Exit Time");
  ic.unmount();
  // a narrow window: the rail is one drop-down (Others grouped), the form stays in view
  SUP_VIEW = (q) => SX.settings[q.get("s")] || SX.settings_default;
  const nw = fresh(`/fleet?v=support&key=${supKey}&tab=settings`, 800);
  const rs = await until(() => nw.el.querySelector('[data-testid="sup-rail-select"]'), "the strategy drop-down");
  ok(!nw.el.querySelector('[data-testid="sup-rail"]') && rs.querySelector("optgroup").label === "Others · 2 switched off"
    && rs.value === SX.settings_default.settings.pick, `drop-down ${rs.value}`);
  typeInto(rs, "TSG_V2");
  await until(() => nw.where().endsWith("&tab=settings&s=TSG_V2"), `address ${nw.where()}`);
  nw.unmount();
});

await tc("TC-FLEETAPP-0039", "Actions: Update / Roll back / Restart each ask for a code and send the tick only when ticked; the "
  + "machine's answer sits right under the buttons with how to go ahead (DEF-193); a desktop app gets the note and no buttons; Audit "
  + "lists who did what, plain text", async () => {
  ROUTES = supRoutes();
  SUP_VIEW = SX.actions;
  ASKED = [];
  const p = fresh(`/fleet?v=support&key=${supKey}&tab=actions`);
  await until(() => p.el.querySelector('[data-testid="sup-update"]'), "Actions");
  const u = norm(p.el.querySelector('[data-testid="sup-update"]').textContent);
  ok(u.includes("runs v12.0.79 · Min App Ver v12.0.90 · update available") && u.includes("Update to v12.0.90 and restart"), `update ${u}`);
  const all = p.el.innerHTML;
  ok(all.indexOf("sup-restart-btn") < all.indexOf('data-testid="sup-results"')
    && p.el.querySelector('[data-testid="sup-results"] [data-req="r9"]').textContent.includes("tick the box beside its button"), "answers under the buttons");
  click(p.el.querySelector('[data-testid="sup-update-btn"]'));
  await until(() => p.el.querySelector('[data-testid="sup-code"]'), "update prompt");
  ok(norm(p.el.querySelector('[data-testid="sup-code"]').textContent).includes("Update Ravi <b> to v12.0.90 and restart"), "update title");
  await typeCode(p, "654321");
  await until(() => ASKED.length === 1 && !p.el.querySelector('[data-testid="sup-code"]'), "update sent");
  click(p.el.querySelector('[data-testid="sup-tick-rollback"]'));
  click(p.el.querySelector('[data-testid="sup-rollback-btn"]'));
  await typeCode(p, "654321");
  await until(() => ASKED.length === 2 && !p.el.querySelector('[data-testid="sup-code"]'), "rollback sent");
  click(p.el.querySelector('[data-testid="sup-tick-restart"]'));
  click(p.el.querySelector('[data-testid="sup-restart-btn"]'));
  const cancel = await until(() => byText(p.el, '[data-testid="sup-code"] button', "Cancel"), "restart prompt");
  click(cancel);
  await until(() => !p.el.querySelector('[data-testid="sup-code"]'), "cancelled");
  click(p.el.querySelector('[data-testid="sup-restart-btn"]'));
  await typeCode(p, "654321");
  await until(() => ASKED.length === 3, "restart sent");
  const k = "KEY/1 ?";
  ok(JSON.stringify(ASKED) === JSON.stringify([{ key: k, kind: "update", code: "654321" }, { key: k, kind: "rollback", confirm: "1", code: "654321" },
    { key: k, kind: "restart", confirm: "1", code: "654321" }]), `asked ${JSON.stringify(ASKED)}`);
  ok(!p.el.querySelector('[data-testid="sup-tick-rollback"]').checked, "a tick clears once sent");
  p.unmount();
  SUP_VIEW = SX.desktop;
  const dk = fresh(`/fleet?v=support&key=${supKey}&tab=actions`);
  await until(() => dk.el.querySelector('[data-testid="sup-update"]'), "desktop");
  ok(dk.el.querySelector('[data-testid="sup-update"]').textContent.includes("This machine runs the desktop app (v12.0.79)")
    && !dk.el.querySelector('[data-testid="sup-update-btn"]') && !dk.el.querySelector('[data-testid="sup-rollback-btn"]'), "desktop note");
  dk.unmount();
  SUP_VIEW = SX.audit;
  const au = fresh(`/fleet?v=support&key=${supKey}&tab=audit`);
  await until(() => au.el.querySelector('[data-testid="sup-audit"]'), "audit");
  const at = norm(au.el.querySelector('[data-testid="sup-audit"]').textContent);
  ok(at.includes("Ravi <b> · who did what") && at.includes("16 Dec 10:28:20anbuaskedrestart the app <b> (from the Scalp app)")
    && at.includes("answeredrestart → ok"), `audit ${at}`);
  au.unmount();
});

// ── FLEET_HERO_20261218 ── (TD-294) the dashboard's top: pages/FleetHero.jsx ──────────────────────────────────────────
const IDX = "/api/fleet/indices";
const idxAnswer = { ok: true, indices: {
  NIFTY: { ltp: 25744.5, prev_close: 25660, path: [[600, 25600], [601, 25650], [602, 25744.5]] },
  BANKNIFTY: { ltp: 63816.1, prev_close: 63581, path: [[600, 63500], [601, 63700], [602, 63816.1]] } } };
const heroMachine = (key, label, series, mtm) => ({ key, label, status: "ok", status_text: "online", version: "12.0.94", updated_at: NOW,
  kite: { state: "ok" }, unacked: 0, has_numbers: mtm !== null, mtm, booked: mtm, open_legs: 0, series, strategies: [], problem: false });
const heroData = (totals, ms, fleet) => wrap({ user: { username: "anbu", role: "admin" }, now: NOW,
  totals: { booked: -16421.5, open_legs: 10, risk_to_stops: 6458, online: ms.length, machines: ms.length, not_reporting: [], unacked: 0,
    oldest_unacked: null, ...totals }, fleet_series: fleet, attention: [], attention_more: 0, machines: ms, strategies: [], feed: [] });
const threeMachines = [
  heroMachine("K/1 ?", "Ravi <b>", [[600, 500], [601, 1500], [602, -2000]], -2000),
  heroMachine("K-2", "Anbu", [[600, 500.5], [601, 999], [602, -2791.5]], -2791.5),
  heroMachine("K-3", "Idle", [], null)];
const fleetLine = [[600, 1000.5], [601, 2499], [602, -4791.5]];
const hero = (el) => el.querySelector('[data-testid="fleet-hero"]');
const part = (el, id) => { const p = el.querySelector(`[data-testid="fleet-hero-split"] [data-part="${id}"]`); return p ? norm(p.textContent) : null; };

await tc("TC-FLEETAPP-0045", "The dashboard's top is the app Dashboard's hero for the fleet: the fleet MTM as the big number, then Closed / Open "
  + "/ From high (today's high taken from the fleet's line), rupees rounded as the website (a .50 to the even rupee); the four other "
  + "figures sit in a strip under it; a portal that does not send closed / open yet leaves those two out and the rest still shows", async () => {
  localStorage.clear();
  ROUTES = { data: heroData({ mtm: -4791.5, realised: 6090.5, unrealised: -10882 }, threeMachines, fleetLine), [IDX]: idxAnswer };
  const p = fresh("/fleet");
  await until(() => hero(p.el), "the top section");
  const fig = p.el.querySelector('[data-testid="fleet-hero-figure"]').textContent;
  ok(fig === "−₹4,792", `big number ${fig}`);
  ok(hero(p.el).textContent.includes("Fleet MTM today · all 3 machines"), "the label does not say how many machines");
  ok(part(p.el, "closed") === "Closed▲₹6,090" && part(p.el, "open") === "Open▼₹10,882" && part(p.el, "high") === "From high▼₹7,290",
    `split ${part(p.el, "closed")} | ${part(p.el, "open")} | ${part(p.el, "high")}`);
  const strip = norm(p.el.querySelector('[data-testid="fleet-hero-strip"]').textContent);
  ok(strip === "Booked after charges−₹16,422closed tradesOpen legs10If every stop is hit −₹6,458Machines online3 / 3all reportingAlerts waiting0none",   // ── UI_FLEET_20261225 ── was "Alerts to acknowledge"
    `strip ${strip}`);
  ok(!p.el.textContent.includes("Fleet MTM today · LIVE"), "the old boxes are still drawn");
  ok(p.el.querySelector('[data-testid="calm-chart"] path[data-line="fleet"]'), "the fleet's line is not on the chart");
  p.unmount();
  // an older portal: no realised / unrealised in the totals; and a fleet at its high
  ROUTES = { data: heroData({ mtm: 2499 }, threeMachines.slice(0, 1), [[600, 1000.5], [601, 2499]]), [IDX]: idxAnswer };
  const q = fresh("/fleet");
  await until(() => hero(q.el), "the top section");
  ok(part(q.el, "closed") === null && part(q.el, "open") === null && part(q.el, "high") === "At today's high",
    `older portal: ${part(q.el, "closed")} | ${part(q.el, "open")} | ${part(q.el, "high")}`);
  ok(hero(q.el).textContent.includes("Fleet MTM today · 1 machine"), "one machine is not named as one");
  q.unmount();
});

await tc("TC-FLEETAPP-0046", "Machines on the chart: with two or more machines there is a chip per machine, none picked at first (the chart "
  + "shows the fleet's line only); picking one adds its own line with its name at the line's end (plain text), picking a second adds "
  + "that too, picking again takes it off; the pick is remembered; a machine with no line today cannot be picked; with one machine "
  + "there is nothing to pick", async () => {
  localStorage.clear();
  ROUTES = { data: heroData({ mtm: -4791.5, realised: 6090.5, unrealised: -10882 }, threeMachines, fleetLine), [IDX]: idxAnswer };
  const p = fresh("/fleet");
  await until(() => p.el.querySelector('[data-testid="fleet-hero-machines"]'), "the machine chips");
  const chips = () => [...p.el.querySelectorAll('[data-testid="fleet-hero-machines"] button')];
  const chip = (key) => chips().find((b) => b.getAttribute("data-machine") === key);
  const ends = () => [...p.el.querySelectorAll("[data-chart-end-label]")].map((e) => `${e.getAttribute("data-chart-end-label")}=${e.textContent}`).sort();
  ok(chips().map((b) => b.getAttribute("data-machine")).join("|") === "K-2|K-3|K/1 ?", `chips, by name: ${chips().map((b) => b.getAttribute("data-machine"))}`);
  ok(chips().every((b) => b.getAttribute("aria-pressed") === "false") && ends().length === 0, "a machine is on the chart before anyone picked it");
  ok(chip("K-3").disabled && !chip("K-2").disabled, "a machine with no line today can be picked");
  ok(norm(chip("K/1 ?").textContent) === "Ravi <b>−₹2,000" && !chip("K/1 ?").querySelector("b b"), `chip ${chip("K/1 ?").textContent}`);
  click(chip("K/1 ?"));
  await until(() => ends().length === 2, "the machine's line and the fleet's, each named");
  ok(ends().join("|") === "fleet=Fleet|m:K/1 ?=Ravi <b>" && chip("K/1 ?").getAttribute("aria-pressed") === "true", `after one pick: ${ends()}`);
  click(chip("K-2"));
  await until(() => ends().length === 3, "two machines and the fleet");
  ok(localStorage.getItem("scalp.fleet.chartMachines") === JSON.stringify(["K/1 ?", "K-2"]), `kept: ${localStorage.getItem("scalp.fleet.chartMachines")}`);
  ok(p.el.querySelectorAll('[data-testid="calm-chart"] svg path').length === 4, "fleet + two machines + NIFTY should be four lines");
  p.unmount();
  const q = fresh("/fleet");                                    // the pick is still there on the next visit
  await until(() => q.el.querySelectorAll("[data-chart-end-label]").length === 3, "the remembered pick");
  const qchip = (key) => [...q.el.querySelectorAll('[data-testid="fleet-hero-machines"] button')].find((b) => b.getAttribute("data-machine") === key);
  click(qchip("K/1 ?"));
  await until(() => q.el.querySelectorAll("[data-chart-end-label]").length === 2, "one machine taken off");
  click(qchip("K-2"));
  await until(() => q.el.querySelectorAll("[data-chart-end-label]").length === 0, "back to the fleet's line only");
  ok(localStorage.getItem("scalp.fleet.chartMachines") === "[]", `kept: ${localStorage.getItem("scalp.fleet.chartMachines")}`);
  q.unmount();
  localStorage.setItem("scalp.fleet.chartMachines", JSON.stringify(["K/1 ?"]));
  ROUTES = { data: heroData({ mtm: -2000 }, threeMachines.slice(0, 1), threeMachines[0].series), [IDX]: idxAnswer };
  const one = fresh("/fleet");
  await until(() => hero(one.el), "the top section");
  ok(!one.el.querySelector('[data-testid="fleet-hero-machines"]') && one.el.querySelectorAll("[data-chart-end-label]").length === 0
    && one.el.querySelector('path[data-line="fleet"]'), "one machine: its line is the fleet's, so no chips and one line");
  one.unmount();
});

await tc("TC-FLEETAPP-0047", "NIFTY and BANKNIFTY on the Fleet page: the tickers (price, % from yesterday's close) come from the app's own "
  + "backend, NIFTY is drawn dashed behind the fleet's line at first, a ticker adds or removes its index, the choice is kept apart "
  + "from the Dashboard's; with no index prices the page still draws the fleet", async () => {
  localStorage.clear();
  localStorage.setItem("scalp.dashboard.indexOverlay", JSON.stringify(["BANKNIFTY"]));   // the Dashboard's own choice
  ROUTES = { data: heroData({ mtm: -4791.5, realised: 6090.5, unrealised: -10882 }, threeMachines, fleetLine), [IDX]: idxAnswer };
  const p = fresh("/fleet");
  await until(() => p.el.querySelector('[data-testid="calm-index-chips"] [data-index="NIFTY"]'), "the tickers");
  ok(CALLS.some((c) => c.rel === IDX && c.method === "GET"), "the index line was not asked from the app's backend");
  const tick = (k) => p.el.querySelector(`[data-testid="calm-index-chips"] [data-index="${k}"]`);
  ok(norm(tick("NIFTY").textContent) === "NIFTY25,744.50+0.33%" && norm(tick("BANKNIFTY").textContent) === "BANKNIFTY63,816.10+0.37%",
    `tickers ${tick("NIFTY").textContent} | ${tick("BANKNIFTY").textContent}`);
  await until(() => p.el.querySelector('path[data-overlay="NIFTY"]'), "NIFTY on the chart");
  ok(!p.el.querySelector('path[data-overlay="BANKNIFTY"]') && tick("NIFTY").getAttribute("aria-pressed") === "true", "BANKNIFTY drawn before it was picked");
  click(tick("BANKNIFTY"));
  await until(() => p.el.querySelector('path[data-overlay="BANKNIFTY"]'), "BANKNIFTY on the chart");
  click(tick("NIFTY"));
  await until(() => !p.el.querySelector('path[data-overlay="NIFTY"]'), "NIFTY off the chart");
  ok(localStorage.getItem("scalp.fleet.indexOverlay") === JSON.stringify(["BANKNIFTY"])
    && localStorage.getItem("scalp.dashboard.indexOverlay") === JSON.stringify(["BANKNIFTY"]), "the two pages share one choice");
  p.unmount();
  localStorage.clear();
  ROUTES = { data: heroData({ mtm: -4791.5 }, threeMachines, fleetLine), [IDX]: { ok: false } };
  const q = fresh("/fleet");
  await until(() => q.el.querySelector('path[data-line="fleet"]'), "the fleet's line");
  await sleep(60);
  ok(!q.el.querySelector('[data-testid="calm-index-chips"] [data-index]') && !q.el.querySelector("path[data-overlay]")
    && q.el.querySelector('[data-testid="fleet-hero-figure"]').textContent === "−₹4,792", "no index prices broke the top section");
  q.unmount();
});

// ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) the dashboard laid out as the website's ─────────────────────────────────────
await tc("TC-FLEETAPP-0049", "The dashboard is laid out as the website's: the top, then the website's Machines × strategies table "
  + "(a cell per strategy, MTM today, Booked after charges, the fleet's sums in the last row; machine texts plain) in the left "
  + "column and the live feed beside it; the big number, Closed / Open / From high and the tickers share one row; a machine's "
  + "name opens it; on a phone the machines are cards", async () => {
  localStorage.clear();
  const ms = [
    { ...heroMachine("K/1 ?", "Ravi <b>", [[600, 500], [602, -2000]], -2000), booked: -3090.5,
      strategies: [{ name: "Velvet", mtm: -2500, in_trade: true, closed_trades: 3, open_legs: 2 }, { name: "Icefield", mtm: 500, in_trade: false, closed_trades: 1, open_legs: 0 }] },
    { ...heroMachine("K-2", "Anbu", [[600, 500.5], [602, -2791.5]], -2791.5), booked: 1200,
      strategies: [{ name: "Velvet", mtm: -2791.5, in_trade: false, closed_trades: 2, open_legs: 0 }] },
    heroMachine("K-3", "Idle", [], null)];
  const data = heroData({ mtm: -4791.5, realised: 6090.5, unrealised: -10882, booked: -1890.5 }, ms, fleetLine);
  data.data.strategies = [{ name: "Velvet", machines: 2, mtm: -5291.5 }, { name: "Icefield", machines: 1, mtm: 500 }];
  ROUTES = { data, [IDX]: idxAnswer };
  const p = fresh("/fleet");
  await until(() => p.el.querySelector('[data-testid="fleet-matrix"]') && p.el.querySelector('[data-testid="calm-index-chips"] [data-index]'), "the table and the tickers");
  const cols = p.el.querySelector('[data-testid="fleet-columns"]');
  ok(cols.children.length === 2 && cols.children[0].querySelector('[data-testid="fleet-hero"]') && cols.children[0].querySelector('[data-testid="fleet-matrix"]')
    && cols.children[1].getAttribute("data-testid") === "fleet-feed", "the top and the table are not one column with the feed beside it");
  const row = p.el.querySelector('[data-testid="fleet-hero-row"]');
  ok(row.querySelector('[data-testid="fleet-hero-figure"]') && row.querySelector('[data-testid="fleet-hero-split"]')
    && row.querySelector('[data-testid="calm-index-chips"]'), "the number, the split and the tickers are not one row");
  ok(!p.el.textContent.includes("Dashed:"), "the Dashed note is still drawn");
  const heads = [...p.el.querySelectorAll('[data-testid="fleet-matrix"] th')].map((x) => x.textContent);
  ok(heads.join("|") === "Machine|Velvet|Icefield|MTM today|Booked after charges", `columns ${heads.join("|")}`);   // FLEET_FEED_SCROLL_20261218: no Today column
  const rows = [...p.el.querySelectorAll('[data-testid="fleet-machine"]')].map((r) => [...r.children].map((c) => norm(c.textContent)));
  ok(rows.length === 3 && rows[0][0].startsWith("Ravi <b>") && rows[0][1] === "−₹2,500●3 tr · 2 legs open" && rows[0][2] === "+₹500" + "1 tr"
    && rows[0][3] === "−₹2,000" && rows[0][4] === "−₹3,090" && rows[1][2] === "·" && rows[1][4] === "+₹1,200" && rows[2][3] === "—" && rows[2][4] === "—",
    `rows ${JSON.stringify(rows)}`);
  ok(!p.el.querySelector('[data-testid="fleet-matrix"] b b') && p.el.querySelector('[data-testid="fleet-matrix"]').innerHTML.includes("Ravi &lt;b&gt;"), "a machine name was drawn as HTML");
  const total = [...p.el.querySelector('[data-testid="fleet-matrix-total"]').children].map((c) => norm(c.textContent));
  ok(total.join("|") === "Fleet|−₹5,292" + "2 mach.|+₹500" + "1 mach.|−₹4,792|−₹1,890", `fleet row ${total.join("|")}`);
  click(p.el.querySelector('[data-testid="fleet-machine"] button'));
  await until(() => p.where() === "/fleet?v=machine&key=K%2F1+%3F", `address ${p.where()}`);
  p.unmount();
  const q = fresh("/fleet", 390);
  await until(() => hero(q.el), "the phone page");
  ok(!q.el.querySelector('[data-testid="fleet-matrix"]') && q.el.querySelectorAll('[data-testid="fleet-machine"]').length === 3
    && q.el.querySelector('[data-testid="fleet-strategies"]'), "a phone does not show the machine cards");
  q.unmount();
});

// ── FLEET_FEED_SCROLL_20261218 ── (TD-301) no Today column; the live feed scrolls on its own ─────────────────────────────
await tc("TC-FLEETAPP-0050", "The machines table has no Today column (Booked after charges is the last; every row has as many cells "
  + "as the header; no line drawn in the table); the live feed's list scrolls on its own inside a box as tall as the left column, "
  + "its bar shown on hover only; on a phone the list is capped at 480 px", async () => {
  localStorage.clear();
  const ms = [{ ...heroMachine("K-1", "Ravi", [[600, 500], [602, -2000]], -2000), booked: -3090.5,
    strategies: [{ name: "Velvet", mtm: -2000, in_trade: true, closed_trades: 3, open_legs: 2 }] }];
  const data = heroData({ mtm: -2000, realised: 1000, unrealised: -3000, booked: -3090.5 }, ms, fleetLine);
  data.data.strategies = [{ name: "Velvet", machines: 1, mtm: -2000 }];
  data.data.feed = Array.from({ length: 30 }, (_, i) => ({ ts: NOW - i * 600, icon: "➕", kind: "TRADE_ENTRY", key: "K-1", machine: "Ravi", text: `entry ${i}` }));
  ROUTES = { data, [IDX]: idxAnswer };
  const p = fresh("/fleet");
  await until(() => p.el.querySelector('[data-testid="fleet-matrix"]') && p.el.querySelector('[data-testid="fleet-feed-list"]'), "the table and the feed");
  const heads = [...p.el.querySelectorAll('[data-testid="fleet-matrix"] th')].map((x) => x.textContent);
  ok(heads[heads.length - 1] === "Booked after charges" && !heads.includes("Today"), `columns ${heads.join("|")}`);
  const trs = [...p.el.querySelectorAll('[data-testid="fleet-matrix"] tr')];
  ok(trs.every((r) => r.children.length === heads.length), `cells per row ${trs.map((r) => r.children.length).join(",")}`);
  ok(!p.el.querySelector('[data-testid="fleet-matrix"] svg'), "a line is still drawn in the table");
  const feed = p.el.querySelector('[data-testid="fleet-feed"]'), list = p.el.querySelector('[data-testid="fleet-feed-list"]');
  ok(feed.style.display === "flex" && feed.style.flexDirection === "column", `feed box ${feed.getAttribute("style")}`);
  ok(list.className.includes("fleet-feed-scroll") && list.style.overflowY === "auto" && list.style.flex.startsWith("1 1 0") && list.style.contain === "size",
    `feed list ${list.getAttribute("style")}`);
  ok(list.children.length === 30 && feed.contains(list), `feed items ${list.children.length}`);
  p.unmount();
  const q = fresh("/fleet", 390);
  await until(() => q.el.querySelector('[data-testid="fleet-feed-list"]'), "the phone page");
  const ql = q.el.querySelector('[data-testid="fleet-feed-list"]');
  ok(ql.style.maxHeight === "480px" && ql.style.overflowY === "auto" && ql.style.contain === "", `phone feed list ${ql.getAttribute("style")}`);
  q.unmount();
  const css = createRequire(import.meta.url)("fs").readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "../src/index.css"), "utf8");
  ok(css.includes(".fleet-feed-scroll { scrollbar-width: thin; scrollbar-color: transparent transparent; }")
    && css.includes(".fleet-feed-scroll:hover { scrollbar-color:"), "the feed's scroll bar is not hidden until hover");
});

// ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) a strategy's box opens its legs under the machine ───────────────────────────
await tc("TC-FLEETAPP-0051", "A strategy's box in the machines table opens its legs under that machine's row: the header (MTM, closed, open, "
  + "legs), each open leg with BUY / SELL, strike, expiry, quantity, entered, entry, LTP, P&L, target, stop and the distance bar with "
  + "its note, the whole-strategy bar, Closed today with the exit reason, and when the prices were reported; the open box is marked; "
  + "the 5-second refresh keeps it open and shows the new price; Close and a second click shut it; Trades opens "
  + "that machine's and strategy's trades; a strategy with no detail (an older portal) is not clickable; texts from a machine are plain; "
  + "on a phone the chip on the machine's card opens the same panel with a leg's figures stacked", async () => {
  localStorage.clear();
  const leg = (id, side, name, o) => ({ id, side, name, expiry: "22 Dec", qty: 65, entry: 133.05, entry_ts: NOW - 3600, ...o });
  const velvet = (ltp) => ({ key: "K/1 ?", id: "VET_V1", name: "Velvet <i>", mtm: -4459, realised: -6146, unrealised: 1687, prices: true, asof: NOW - 2, whole: null,
    open: [leg("LIVE:1", "SELL", "NIFTY 25550 CE", { ltp, stale: false, sl: 199.6, tp: 66.5, pnl: 1774.5,
      bar: { pos: 0.2949, mark: 0.5, left: "target", right: "stop", text: "39.25 pts to target · 93.85 pts to stop" } }),
    leg("LIVE:2", "BUY", "NIFTY 26200 CE", { entry: 3.95, ltp: 2.6, stale: true, sl: null, tp: null, pnl: -87.75, bar: null })],
    closed: [leg("LIVE:3", "SELL", "NIFTY 25900 PE", { entry: 200.6, exit: 294.75, exit_ts: NOW - 3000, reason: "FLIP <b>", pnl: -6119.75 })] });
  const tigris = { key: "K/1 ?", id: "TSG_V2", name: "Tigris 2", mtm: 1495, realised: 0, unrealised: 1495, prices: true, asof: NOW - 2,
    whole: { stop: -7000, target: 7000, kind: "bank", pos: 0.3932, mark: 0.5, text: "₹5,505 to the bank · ₹8,495 above the stop" },
    open: [leg("LIVE:7", "SELL", "NIFTY 25700 CE", { entry: 62.4, ltp: 55.1, stale: false, sl: null, tp: null, pnl: 949, bar: null })], closed: [] };
  const mk = (ltp) => {
    const ms = [{ ...heroMachine("K/1 ?", "Ravi", [[600, 500], [602, -2000]], -2964), booked: -6146,
      strategies: [{ name: "Velvet <i>", id: "VET_V1", mtm: -4459, in_trade: true, closed_trades: 1, open_legs: 2, detail: velvet(ltp) },
        { name: "Tigris 2", id: "TSG_V2", mtm: 1495, in_trade: true, closed_trades: 0, open_legs: 1, detail: tigris },
        { name: "Old", id: "OLD_V1", mtm: 0, in_trade: false, closed_trades: 1, open_legs: 0, detail: null }] }];
    const data = heroData({ mtm: -2964, realised: -6146, unrealised: 3182, booked: -6146 }, ms, fleetLine);
    data.data.strategies = [{ name: "Velvet <i>", machines: 1, mtm: -4459 }, { name: "Tigris 2", machines: 1, mtm: 1495 }, { name: "Old", machines: 1, mtm: 0 }];
    return data;
  };
  ROUTES = { data: mk(105.75), [IDX]: idxAnswer };
  const p = fresh("/fleet");
  await until(() => p.el.querySelector('[data-testid="fleet-matrix"]'), "the table");
  const boxes = () => [...p.el.querySelectorAll('[data-testid="fleet-matrix"] [data-testid="fleet-x-box"]')];
  const panels = () => [...p.el.querySelectorAll('[data-testid="fleet-x-panel"]')];
  ok(boxes().length === 2 && panels().length === 0 && !p.el.querySelector('[data-testid="fleet-x-row"]'), `boxes ${boxes().length}, panels ${panels().length} before a click`);
  ok(boxes()[0].getAttribute("aria-expanded") === "false" && norm(boxes()[0].textContent) === "−₹4,459●1 tr · 2 legs open", `box ${norm(boxes()[0].textContent)}`);
  ok(p.el.textContent.includes("Click a strategy box for its legs"), "the legend does not say a box can be clicked");
  click(boxes()[0]);
  await until(() => panels().length === 1, "Velvet's panel");
  const row = p.el.querySelector('[data-testid="fleet-x-row"]');
  ok(row.previousElementSibling.getAttribute("data-testid") === "fleet-machine" && row.children.length === 1
    && row.children[0].getAttribute("colspan") === "6", "the panel is not one cell across the table, under the machine's row");
  const v = panels()[0], vt = norm(v.textContent);
  ok(v.getAttribute("data-x") === "K/1 ?|VET_V1" && boxes()[0].getAttribute("aria-expanded") === "true" && boxes()[0].parentElement.style.outline.includes("2px"),
    "the open box is not marked");
  ok(vt.includes("Velvet <i>") && !v.querySelector("i i, b i") && vt.includes("MTM −₹4,459") && vt.includes("closed −₹6,146") && vt.includes("open +₹1,687")
    && vt.includes("2 legs open · 1 closed today"), `header ${vt.slice(0, 120)}`);
  const heads = [...v.querySelectorAll('[data-testid="fleet-x-open"] th')].map((x) => x.textContent);
  ok(heads.join("|") === "OPEN LEGS|ENTERED|ENTRY|LTP|P&L|TARGET|STOP|TARGET ← PRICE → STOP", `leg columns ${heads.join("|")}`);
  const legs = [...v.querySelectorAll('[data-testid="fleet-x-leg"]')].map((r) => [...r.children].map((c) => norm(c.textContent)));
  ok(legs.length === 2 && legs[0][0] === "SELLNIFTY 25550 CE22 Dec · 65 qty" && legs[0][2] === "133.05" && legs[0][3] === "105.75" && legs[0][4] === "+₹1,774"
    && legs[0][5] === "66.50" && legs[0][6] === "199.60" && legs[0][7] === "39.25 pts to target · 93.85 pts to stop"
    && legs[1][0] === "BUYNIFTY 26200 CE22 Dec · 65 qty" && legs[1][3] === "2.60old" && legs[1][4] === "−₹88" && legs[1][5] === "—" && legs[1][6] === "—" && legs[1][7] === "",
    `legs ${JSON.stringify(legs)}`);
  const bars = [...v.querySelectorAll('[data-testid="fleet-x-bar"]')];
  ok(bars.length === 1 && bars[0].getAttribute("data-pos") === "0.2949" && bars[0].children.length === 2, `bars ${bars.length}`);
  const cl = norm(v.querySelector('[data-testid="fleet-x-closed"]').textContent);
  ok(cl.startsWith("CLOSED TODAY") && cl.includes("NIFTY 25900 PE") && cl.includes("200.60 → 294.75") && cl.includes("FLIP <b>") && cl.includes("−₹6,120")
    && !v.querySelector('[data-testid="fleet-x-closed"] b'), `closed ${cl}`);
  ok(norm(v.querySelector('[data-testid="fleet-x-foot"]').textContent).startsWith("Prices as this machine reported them at "), "no line saying when the prices were reported");
  click(boxes()[1]);   // FLEET_STRAT_ONE_20261221: the next box takes the place of the open one
  await until(() => panels().length === 1 && panels()[0].getAttribute("data-x") === "K/1 ?|TSG_V2", "Tigris 2's panel alone");
  const w = panels()[0];
  const wt = norm(w.querySelector('[data-testid="fleet-x-whole"]').textContent);
  ok(wt.includes("Whole strategy: bank at +₹7,000") && wt.includes("stop at −₹7,000") && wt.includes("₹5,505 to the bank · ₹8,495 above the stop")
    && w.querySelector('[data-testid="fleet-x-whole"] [data-testid="fleet-x-bar"]').getAttribute("data-pos") === "0.3932", `whole ${wt}`);
  ok([...w.querySelectorAll('[data-testid="fleet-x-open"] th')].length === 7 && !w.querySelector('[data-testid="fleet-x-closed"]'), "a strategy with no leg bars still has the bar column, or shows Closed today");
  click(boxes()[0]);
  await until(() => panels().length === 1 && panels()[0].getAttribute("data-x") === "K/1 ?|VET_V1", "Velvet's panel again");
  ROUTES = { data: mk(101.5), [IDX]: idxAnswer };
  await until(() => panels().length === 1 && norm(panels()[0].textContent).includes("101.50"), "the refreshed price in the open panel", 9000);
  click(panels()[0].querySelector('[data-testid="fleet-x-close"]'));
  await until(() => panels().length === 0 && !p.el.querySelector('[data-testid="fleet-x-row"]'), "Close shuts the panel");
  click(boxes()[0]);
  await until(() => panels().length === 1, "the panel once more");
  click(boxes()[0]);
  await until(() => panels().length === 0 && !p.el.querySelector('[data-testid="fleet-x-row"]'), "a second click shuts the panel");
  click(boxes()[0]);
  await until(() => panels().length === 1, "the panel again");
  click([...panels()[0].querySelectorAll("button")].find((b) => b.textContent.startsWith("Trades")));
  await until(() => p.where() === "/fleet?v=trades&device=K%2F1+%3F&strategy=VET_V1", `address ${p.where()}`);
  p.unmount();
  const q = fresh("/fleet", 390);
  await until(() => q.el.querySelector('[data-testid="fleet-machine"] [data-testid="fleet-x-box"]'), "the phone's machine card");
  const chips = [...q.el.querySelectorAll('[data-testid="fleet-machine"] [data-testid="fleet-x-box"]')];
  // FLEET_STRAT_ONE_20261221: the box that was open when Trades was pressed is still open (TC-FLEETAPP-0052); shut it first
  await until(() => q.el.querySelector('[data-testid="fleet-x-panel"]'), "the remembered panel");
  click(q.el.querySelector('[data-testid="fleet-x-close"]'));
  await until(() => !q.el.querySelector('[data-testid="fleet-x-panel"]'), "Close on the phone");
  ok(chips.length === 2 && !q.el.querySelector('[data-testid="fleet-x-panel"]'), `phone chips ${chips.length}`);
  click(chips[0]);
  await until(() => q.el.querySelector('[data-testid="fleet-machine"] [data-testid="fleet-x-panel"]'), "the phone's panel under the card");
  const qp = q.el.querySelector('[data-testid="fleet-x-panel"]'), ql = norm(qp.querySelector('[data-testid="fleet-x-leg"]').textContent);
  ok(!qp.querySelector("table") && ql.includes("NIFTY 25550 CE") && ql.includes("Entered ") && ql.includes("Entry 133.05") && ql.includes("LTP 101.50")
    && ql.includes("Target 66.50") && ql.includes("Stop 199.60") && ql.includes("39.25 pts to target"), `phone leg ${ql}`);
  ok(!norm(qp.querySelectorAll('[data-testid="fleet-x-leg"]')[1].textContent).includes("Target"), "a leg with no target shows an empty Target on a phone");
  click(qp.querySelector('[data-testid="fleet-x-close"]'));
  await until(() => !q.el.querySelector('[data-testid="fleet-x-panel"]'), "Close before the next case");
  q.unmount();
});

// ── FLEET_STRAT_ONE_20261221 ── (TD-312, DEF-230, DEF-231, DEF-232) one box at a time, remembered; the date; the old-app note ──────────
await tc("TC-FLEETAPP-0052", "Only one strategy's legs are open at a time: a click on another box (also on another machine) closes the open "
  + "one. The open box is remembered while the app is open, so Trades → and coming back finds it open; Close forgets it. A leg entered on an earlier "
  + "day shows that date before its time, open or closed. A machine whose app sends no live prices says why at the top of the panel, with "
  + "the version to update to, and has no 'Prices as…' line", async () => {
  localStorage.clear();
  const NOTE = "This machine runs v12.0.106, which does not send live prices, stops and targets yet. Update its app to v12.0.107 or later to see them.";
  const det = (key, id, name, o) => ({ key, id, name, mtm: 100, realised: 0, unrealised: 100, prices: true, asof: NOW - 2, whole: null, note: "",
    open: [{ id: `${id}:1`, side: "SELL", name: "NIFTY 25650 CE", expiry: "22 Dec", qty: 130, entry: 97.7, entry_ts: NOW - 3600, entry_day: "",
      ltp: 90, stale: false, sl: null, tp: null, pnl: 1001, bar: null }], closed: [], ...o });
  const old = det("K-1", "IC_V4", "Icefield", { prices: false, note: NOTE,
    open: [{ id: "a", side: "BUY", name: "NIFTY 25150 PE", expiry: "22 Dec", qty: 130, entry: 3.85, entry_ts: NOW - 3 * 86400, entry_day: "18 Dec",
      ltp: null, stale: false, sl: null, tp: null, pnl: null, bar: null }],
    closed: [{ id: "b", side: "SELL", name: "NIFTY 25450 PE", expiry: "22 Dec", qty: 130, entry: 83.2, entry_ts: NOW - 86400, entry_day: "20 Dec",
      exit: 26, exit_ts: NOW - 7200, reason: "NEXT_OPEN", pnl: 7436 }] });
  const st = (name, id, detail) => ({ name, id, mtm: 100, in_trade: true, closed_trades: 0, open_legs: 1, detail });
  const ms = [{ ...heroMachine("K-1", "Ravi", [[600, 500]], 200), booked: 0,
    strategies: [st("Icefield", "IC_V4", old), st("Velvet", "VET_V1", det("K-1", "VET_V1", "Velvet"))] },
  { ...heroMachine("K-2", "Sita", [[600, 100]], 100), booked: 0, strategies: [st("Velvet", "VET_V1", det("K-2", "VET_V1", "Velvet"))] }];
  const data = heroData({ mtm: 300, realised: 0, unrealised: 300, booked: 0 }, ms, fleetLine);
  data.data.strategies = [{ name: "Icefield", machines: 1, mtm: 100 }, { name: "Velvet", machines: 2, mtm: 200 }];
  ROUTES = { data, [IDX]: idxAnswer };
  const p = fresh("/fleet");
  await until(() => p.el.querySelector('[data-testid="fleet-matrix"]'), "the table");
  const boxes = () => [...p.el.querySelectorAll('[data-testid="fleet-matrix"] [data-testid="fleet-x-box"]')];
  const panels = (el = p.el) => [...el.querySelectorAll('[data-testid="fleet-x-panel"]')].map((x) => x.getAttribute("data-x"));
  ok(boxes().length === 3 && panels().length === 0, `boxes ${boxes().length}, panels ${panels()}`);
  click(boxes()[0]);
  await until(() => panels().join() === "K-1|IC_V4", "Icefield's panel");
  click(boxes()[1]);
  await until(() => panels().join() === "K-1|VET_V1", `a second box on the same machine did not replace the first: ${panels()}`);
  click(boxes()[2]);
  await until(() => panels().join() === "K-2|VET_V1", `a box on another machine did not replace the open one: ${panels()}`);
  ok(boxes().filter((b) => b.getAttribute("aria-expanded") === "true").length === 1 && p.el.querySelectorAll('[data-testid="fleet-x-row"]').length === 1,
    "more than one box is marked open");
  click(boxes()[0]);
  await until(() => panels().join() === "K-1|IC_V4", "Icefield's panel again");
  const v = p.el.querySelector('[data-testid="fleet-x-panel"]');
  const note = v.querySelector('[data-testid="fleet-x-note"]');
  ok(note && norm(note.textContent) === NOTE && !v.querySelector('[data-testid="fleet-x-foot"]')
    && (note.compareDocumentPosition(v.querySelector('[data-testid="fleet-x-open"]')) & 4) === 4, "the old-app note is not at the top of the panel");
  const leg = [...v.querySelector('[data-testid="fleet-x-leg"]').children].map((c) => norm(c.textContent));
  ok(/^18 Dec \d\d:\d\d$/.test(leg[1]) && leg[3] === "—" && leg[4] === "—", `an earlier-day open leg ${JSON.stringify(leg)}`);
  const cl = [...v.querySelector('[data-testid="fleet-x-closed-leg"]').children].map((c) => norm(c.textContent));
  ok(/^20 Dec \d\d:\d\d → \d\d:\d\d$/.test(cl[1]), `an earlier-day closed leg ${JSON.stringify(cl)}`);
  click([...v.querySelectorAll("button")].find((b) => b.textContent.startsWith("Trades")));
  await until(() => p.where().startsWith("/fleet?v=trades&device=K-1"), `address ${p.where()}`);
  p.unmount();
  const b = fresh("/fleet");
  await until(() => b.el.querySelector('[data-testid="fleet-x-panel"]'), "the remembered box is not open after coming back from Trades");
  ok(panels(b.el).join() === "K-1|IC_V4", `remembered ${panels(b.el)}`);
  click(b.el.querySelector('[data-testid="fleet-x-close"]'));
  await until(() => panels(b.el).length === 0, "Close");
  b.unmount();
  const c = fresh("/fleet");
  await until(() => c.el.querySelector('[data-testid="fleet-matrix"]'), "the table");
  ok(panels(c.el).length === 0, "a closed box came back");
  click(c.el.querySelectorAll('[data-testid="fleet-matrix"] [data-testid="fleet-x-box"]')[1]);
  await until(() => panels(c.el).join() === "K-1|VET_V1", "Velvet");
  const vt = c.el.querySelector('[data-testid="fleet-x-panel"]');
  ok(!vt.querySelector('[data-testid="fleet-x-note"]') && norm(vt.querySelector('[data-testid="fleet-x-foot"]').textContent).startsWith("Prices as this machine reported them at ")
    && /^\d\d:\d\d$/.test(norm(vt.querySelector('[data-testid="fleet-x-leg"]').children[1].textContent)), "a machine with prices shows a note, or a date on a leg of today");
  click(vt.querySelector('[data-testid="fleet-x-close"]'));
  await until(() => panels(c.el).length === 0, "Close at the end");
  c.unmount();
});

// ── IC_TRAIL_VIEW_20261222 ── (TD-319) the trailing SL of an adjustment buy ──────────
await tc("TC-FLEETAPP-0053", "An Icefield adjustment buy shows its trailing SL under the bar, on a desktop and on a phone: where it starts and the "
  + "high so far, then the SL and the high once it is on; the 5-second refresh moves both to a new high; the sold leg shows none, and neither "
  + "does a leg from a portal that sends no trail", async () => {
  localStorage.clear();
  const leg = (id, side, o) => ({ id, side, name: side === "BUY" ? "NIFTY 25550 PE" : "NIFTY 25500 CE", expiry: "22 Dec", qty: 130, entry: 86.75,
    entry_ts: NOW - 3600, entry_day: "", ltp: 143.25, stale: false, sl: 60.72, tp: null, pnl: 7345,
    bar: { pos: 0.1, mark: null, left: "trail", right: "stop", text: "8.56 pts to trailing start" }, ...o });
  const mk = (trail) => {
    const d = { key: "K-1", id: "IC_V4", name: "Icefield", mtm: 100, realised: 0, unrealised: 100, prices: true, asof: NOW - 2, whole: null, note: "",
      open: [leg("s", "SELL", {}), leg("b", "BUY", { trail })], closed: [] };
    const data = heroData({ mtm: 100, realised: 0, unrealised: 100, booked: 0 }, [{ ...heroMachine("K-1", "Ravi", [[600, 100]], 100), booked: 0,
      strategies: [{ name: "Icefield", id: "IC_V4", mtm: 100, in_trade: true, closed_trades: 0, open_legs: 2, detail: d }] }], fleetLine);
    data.data.strategies = [{ name: "Icefield", machines: 1, mtm: 100 }];
    return data;
  };
  const wait = { armed: false, high: 143.25, arm_at: 151.81, sl: null, arm_pct: 75, give_pct: 25 };
  const notes = (el) => [...el.querySelectorAll('[data-testid="fleet-x-trail"]')].map((x) => `${x.getAttribute("data-armed")} ${norm(x.textContent)}`).join("|");
  for (const [w, box] of [[1280, '[data-testid="fleet-matrix"]'], [390, '[data-testid="fleet-machine"]']]) {
    localStorage.clear();
    ROUTES = { data: mk(wait), [IDX]: idxAnswer };
    const p = w === 390 ? fresh("/fleet", 390) : fresh("/fleet");
    await until(() => p.el.querySelector(`${box} [data-testid="fleet-x-box"]`), "the box");
    if (!p.el.querySelector('[data-testid="fleet-x-panel"]')) click(p.el.querySelector(`${box} [data-testid="fleet-x-box"]`));
    await until(() => p.el.querySelector('[data-testid="fleet-x-panel"]'), "the panel");
    ok(notes(p.el) === "0 Trailing SL starts at 151.81 (+75%) · high 143.25", `${w}: before it starts: ${notes(p.el)}`);
    ROUTES = { data: mk({ ...wait, armed: true, high: 160, sl: 120 }), [IDX]: idxAnswer };
    await until(() => notes(p.el) === "1 Trailing SL 120.00 · high 160.00", `${w}: on: ${notes(p.el)}`, 9000);
    ROUTES = { data: mk({ ...wait, armed: true, high: 200, sl: 150 }), [IDX]: idxAnswer };
    await until(() => notes(p.el) === "1 Trailing SL 150.00 · high 200.00", `${w}: a new high: ${notes(p.el)}`, 9000);
    ROUTES = { data: mk(undefined), [IDX]: idxAnswer };
    await until(() => notes(p.el) === "", `${w}: no trail sent: ${notes(p.el)}`, 9000);
    click(p.el.querySelector('[data-testid="fleet-x-close"]'));
    await until(() => !p.el.querySelector('[data-testid="fleet-x-panel"]'), "Close");
    p.unmount();
  }
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
// ── UI_SAY_IT_20261225 ── (TD-356) the expected words follow the app's new ones
