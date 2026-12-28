/* eslint-env node, es2020 */
// frontend/scripts/test_ui_check.mjs — ── UI_CHECK_20261228 ── (TD-393) the REAL parts that were wrong on Dhivakar's server on 28 Dec 2026,
// bundled with esbuild, in jsdom, that day at 11:30. Every figure is made up. TC-UICHK-0001…
//   node frontend/scripts/test_ui_check.mjs
process.env.TZ = "Asia/Kolkata";
import { createRequire } from "module";
import path from "path";
import { fileURLToPath } from "url";

const here = path.dirname(fileURLToPath(import.meta.url)), SRC = path.join(here, "..", "src");
const require = createRequire(path.join(here, "..", "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");
const esbuild = require("esbuild");
let pass = 0, fail = 0;
const check = (id, name, cond, detail = "") => { if (cond) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}  [${JSON.stringify(detail)}]`); } };

const built = esbuild.buildSync({
  stdin: { contents: `
import { createRoot } from "react-dom/client";
import CalmHero from "./components/calm/CalmHero.jsx";
import { StrategyCard } from "./components/calm/StrategyCard.jsx";
import ClosedRecent, { groupSpreadLegs } from "./components/ClosedRecent.jsx";
import ReloadNotice from "./components/ReloadNotice.jsx";
import StatusBar from "./components/StatusBar.jsx";
import { LiveStrip } from "./components/replay/TradeReplay.jsx";
import { MarketDataContext } from "./context/MarketDataContext.jsx";
import { MobilePnLStrip } from "./App.jsx";
import { HealthContext } from "./context/HealthContext.js";
const PART = { CalmHero, StrategyCard, ClosedRecent, ReloadNotice, StatusBar, MobilePnLStrip, LiveStrip };
export function mount(el, name, props, { positions, health = {} } = {}) {
  const P = PART[name], r = createRoot(el);
  r.render(<HealthContext.Provider value={health}><MarketDataContext.Provider value={{ positions, indices: {} }}><P {...props} /></MarketDataContext.Provider></HealthContext.Provider>);
  return () => r.unmount();
}
export { groupSpreadLegs };
export { tradeName, tagOf } from "./strategies/displayNames.js";`, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" }, define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error", drop: ["console"],
});
const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://127.0.0.1:47321/", pretendToBeVisual: true, virtualConsole: new VirtualConsole() });
const W = dom.window, RealDate = Date, NOW = RealDate.parse("2026-12-28T11:30:00+05:30");
class Clock extends RealDate { constructor(...a) { super(...(a.length ? a : [NOW])); } static now() { return NOW; } }
globalThis.Date = Clock;
for (const k of ["window", "document", "HTMLElement", "Node", "Element", "localStorage", "getComputedStyle", "MutationObserver", "Event", "CustomEvent"]) globalThis[k] = k === "window" ? W : W[k];
Object.defineProperty(globalThis, "navigator", { value: W.navigator, configurable: true });
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0); globalThis.cancelAnimationFrame = clearTimeout;
globalThis.ResizeObserver = W.ResizeObserver = class { observe() {} disconnect() {} };
W.matchMedia = globalThis.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
const SAYS = { "/system/license": { status: "ok", label: "Demo server", ui_level: "admin", strategies: ["*"] }, "/system/version": { current_version: "12.0.134" } };
globalThis.fetch = W.fetch = async (url) => { const p = new URL(String(url), "http://x").pathname, d = SAYS[p] ?? {}; return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => d, text: async () => JSON.stringify(d) }; };
const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const wait = (ms = 60) => new Promise((r) => setTimeout(r, ms));
async function draw(name, props = {}, more = {}, width = 1440) {
  W.innerWidth = width; globalThis.innerWidth = width;
  const el = document.body.appendChild(document.createElement("div")), off = mod.exports.mount(el, name, props, more);
  await wait();
  return { el, text: () => el.textContent.replace(/[\s\u00a0]+/g, " "), q: (s) => el.querySelector(s), done: () => { off(); el.remove(); } };
}
const press = async (e) => { e.dispatchEvent(new W.MouseEvent("click", { bubbles: true })); await wait(20); };

// 1 the bottom line says whose money it is and on which computer
const positions = { known: true, totals: { realised: -1300, unrealised: 5200, total: 3900 } };
{ const p = await draw("StatusBar", { health: { loaded: true, backendUp: true } }, { positions });
  for (let i = 0; i < 40 && !p.q("[data-testid=computer-name]"); i++) await wait();   // the licence is read first
  check("TC-UICHK-0001", "computer: the bottom line names the computer and says LIVE at Zerodha before Closed, Open and Today", p.q("[data-testid=computer-name]")?.textContent === "Demo server"
    && /LIVEat Zerodha.*Closed−₹1,300 ?Open\+₹5,200Today\+₹3,900/.test(p.text()), p.text());
  check("TC-UICHK-0002", "the browser's list of open pages names the computer too", document.title === "Demo server · Scalp Terminal", document.title);
  p.done(); }
{ const p = await draw("MobilePnLStrip", {}, { positions }, 390);
  check("TC-UICHK-0003", "phone: the same two things on a line of their own above the figures", p.q("[data-testid=phone-whose]")?.textContent === "LIVEat ZerodhaDemo server" && /Closed −₹1,300Open \+₹5,200Today \+₹3,900/.test(p.q("[data-testid=phone-pnl]").textContent.replace(/\u00a0/g, " ")), p.text());
  p.done(); }
{ const p = await draw("MobilePnLStrip", {}, { positions, health: { angelConfigured: true } }, 390);
  check("TC-UICHK-0003", "with Angel One set up it says: at your brokers", p.text().startsWith("LIVEat your brokers"), p.text()); p.done(); }
// 2 a page left open over an update
{ Object.defineProperty(document, "hidden", { value: true, configurable: true });   // ── UI_CHECK2_20261228 ── (DEF-376) opened behind other pages, looked at only after the update
  const p = await draw("ReloadNotice"); delete document.hidden;
  check("TC-UICHK-0004", "nothing is said while the version is the one the page was opened with", p.text() === "", p.text());
  SAYS["/system/version"] = {}; document.dispatchEvent(new W.Event("visibilitychange")); await wait();
  check("TC-UICHK-0004", "nor when the server does not say its version", p.text() === "", p.text());
  SAYS["/system/version"] = { current_version: "12.0.135" }; document.dispatchEvent(new W.Event("visibilitychange")); await wait();
  check("TC-UICHK-0005", "after an update, as soon as the page is looked at again, it says so and offers a reload", /updated to v12\.0\.135/.test(p.text()) && p.q("button")?.textContent === "Reload the page", p.text());
  p.done(); const again = await draw("ReloadNotice");
  check("TC-UICHK-0005", "also when that part of the page is drawn again", /12\.0\.135/.test(again.text()), again.text()); again.done();
  W.__TAURI__ = {}; const app = await draw("ReloadNotice"); check("TC-UICHK-0005", "never in the desktop app, which restarts with its update", app.text() === "", app.text()); app.done(); delete W.__TAURI__; }
// 3 week and month at the top of the Dashboard
{ const t = { rows: 1, gross: 3900, realised: -1300, unrealised: 5200, peak: 4200, week_net: 41250, week_trades: 51, week_from: "2026-12-23", month_net: 90000, month_trades: 1, month_from: "2026-12-01" };
  const p = await draw("CalmHero", { totals: { LIVE: t }, nowMin: 690, compact: true, dateLine: (l) => l }, {}, 390), link = (k) => p.q(`[data-period=${k}]`);
  check("TC-UICHK-0006", "today: no Today link, the three figures under the big one", !link("today") && !!p.q("[data-testid=calm-hero-split]"), p.text());
  await press(link("week"));
  check("TC-UICHK-0006", "week: what was counted and since when, in words", p.q("[data-testid=calm-hero-sentence]").textContent === "51 legs closed since Wed 23 Dec, after charges.", p.text());
  check("TC-UICHK-0007", "and a Today link stands there, on a phone without its figure", link("today")?.textContent.trim() === "Today", link("today")?.textContent);
  { const wide = await draw("CalmHero", { totals: { LIVE: t }, nowMin: 690, dateLine: (l) => l }, {}, 1440); await press(wide.q("[data-period=week]"));
    check("TC-UICHK-0007", "on a computer with it", /Today \+?₹3,900/.test(wide.q("[data-period=today]")?.textContent.replace(/\u00a0/g, " ") || ""), wide.text()); wide.done(); }
  await press(link("month"));
  check("TC-UICHK-0006", "month: one leg, since the 1st", p.q("[data-testid=calm-hero-sentence]").textContent === "1 leg closed since 1 Dec, after charges.", p.text());
  await press(link("today"));
  check("TC-UICHK-0007", "the Today link brings today back", !link("today") && !!p.q("[data-testid=calm-hero-split]"), p.text()); p.done(); }
// 4 the card of a strategy
{ const row = { id: "IC_V4", state: "OPEN", gross: 3900, realised: -1300, unrealised: 5200, closed_trades: 1, open_legs: 3, charges: 120, last_event: {} };
  const props = { id: "IC_V4", name: "Icefield", tag: "IC V4", row, books: "Live", onToggle() {} };
  const phone = await draw("StrategyCard", { ...props, compact: true }, {}, 390);
  check("TC-UICHK-0008", "phone: Closed, Open and Legs on the card, as on the computer", /Closed −1,300Open \+?5,200Legs 3/.test(phone.text()), phone.text());
  check("TC-UICHK-0009", "the code name, with the id behind the book for an admin", phone.text().startsWith("Icefield") && phone.q("[data-testid=calm-card-books]").textContent === "Live · IC V4", phone.text()); phone.done();
  const car = await draw("StrategyCard", { ...props, compact: true, car: true }, {}, 390);
  check("TC-UICHK-0008", "car: the card stays as short as it was", !/Legs 3/.test(car.text()), car.text()); car.done(); }
check("TC-UICHK-0009", "one name on every page: an admin also reads the id, a standard licence never", [mod.exports.tradeName("TSG_V2", true), mod.exports.tradeName("TSG_V2", false), mod.exports.tagOf("TSG_V2", false)].join("|") === "Tigris 2 TSG V2|Tigris 2|");
// 5 the list of closed positions
{ const g = (o) => ({ group_id: JSON.stringify(o), kind: "IC", label: "25,100 CE / 24,900 PE", lots: null, qty: 130, entry: 200, exit: 150, exit_ts: NOW / 1000, net: 500, today: true, ...o });
  const rows = [g({ book: "LIVE", reason: "NEXT_OPEN×4 · SL×1" }), g({ book: "PAPER", lots: 2, reason: "HEDGE_FLAT×2 · NEW_WORD×1" }), g({ kind: "S", label: "SENSEX2710784000CE", qty: 50, reason: "TP" }), g({ kind: "S", label: "NIFTY26D2925000PE", qty: 100, reason: null })];
  const p = await draw("ClosedRecent", { groups: rows }), cell = (r, c) => p.el.querySelectorAll("tbody tr")[r].children[c].textContent;
  check("TC-UICHK-0010", "every way the legs ended, in words", [0, 1, 2, 3].map((r) => cell(r, 6)).join("|") === "Closed at the open ×4, stop hit ×1|Protection sold ×2, NEW_WORD ×1|Target reached|—", [0, 1, 2, 3].map((r) => cell(r, 6)));
  check("TC-UICHK-0011", "lots, worked out where only the quantity is known; no whole number of lots says that it is a quantity", [0, 1, 2, 3].map((r) => cell(r, 3)).join("|") === "2|2|2|100 qty", [0, 1, 2, 3].map((r) => cell(r, 3)));
  check("TC-UICHK-0012", "LIVE and PAPER beside each position whose book is known; a Sensex contract in words", [...p.el.querySelectorAll("[data-mode]")].map((x) => x.dataset.mode).join() === "LIVE,PAPER" && cell(2, 2).includes("84,000 CE 7 Jan"), [p.el.querySelectorAll("[data-mode]").length, cell(2, 2)]); p.done();
  const m = await draw("ClosedRecent", { groups: rows }, {}, 390);
  check("TC-UICHK-0012", "phone: the same words, lots and marks", m.text().includes("Closed at the open ×4, stop hit ×1 · 2 lots") && m.el.querySelectorAll("[data-mode]").length === 2, m.text()); m.done(); }
// 6 Timberwolf's list: the table knows neither lots nor the word for them
{ const t = (id, direction, mode) => ({ id, group_id: "G1", direction, mode, status: "CLOSED", tradingsymbol: "NIFTY26D2925000PE", qty: 195, entry_price: 100, exit_price: 60, entry_ts: NOW / 1000 - 900, exit_ts: NOW / 1000 - 60, exit_reason: "TARGET", net_pnl: 100 });
  const p = await draw("ClosedRecent", { groups: mod.exports.groupSpreadLegs([t(1, "SELL", "PAPER"), t(2, "BUY", "PAPER")]), entryLabel: "Sold @", exitLabel: "Covered @" });
  check("TC-UICHK-0013", "195 sold reads 3 under Lots, with PAPER beside it", p.el.querySelectorAll("thead th")[3].textContent === "Lots" && p.el.querySelectorAll("tbody tr")[0].children[3].textContent === "3" && p.q("[data-mode]")?.dataset.mode === "PAPER", p.text()); p.done(); }

// 7 ── REPLAY_OWN_INDEX_20261228 ── the live line of a chart names the index whose price it shows
for (const [underlying, spot_ltp, want] of [["SENSEX", 82222, "SENSEX 82222.00"], ["BANKNIFTY", 63011.5, "BANKNIFTY 63011.50"], ["NIFTY", 25333, "NIFTY 25333.00"], [undefined, 25333, "NIFTY 25333.00"]]) {
  const p = await draw("LiveStrip", { live: { active: true, now_ts: NOW / 1000, spot_ltp, legs: [] }, okAt: NOW, nowMs: NOW, underlying });
  check("TC-UICHK-0040", `${underlying || "no name given"}: ${want}`, p.q("[data-live-index]")?.textContent.trim() === want, p.text()); p.done(); }

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
