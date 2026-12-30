/* eslint-env node, es2020 */
// frontend/scripts/test_trades_pages.mjs — ── UI_SAY_IT_20261225 ── (TD-356) TC-UITRD-0020…0028, ── UI_TRADES_20261225 ── (TD-359) 0036…: the
// REAL Trades and Analytics pages, bundled with esbuild, in jsdom on Tuesday 17 November 2026, 13:05. Every trade is made up.
//   node frontend/scripts/test_trades_pages.mjs
// Needs frontend/node_modules (react, react-dom, react-router-dom, jsdom, esbuild).
process.env.TZ = "Asia/Kolkata";
import { createRequire } from "module";
import path from "path";
import { fileURLToPath } from "url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(here, "..", "src");
const require = createRequire(path.join(here, "..", "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");
const esbuild = require("esbuild");

let pass = 0, fail = 0;
const check = (id, name, cond, detail = "") => {
  if (cond) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}  [${typeof detail === "string" ? detail : JSON.stringify(detail)}]`); }
};

const built = esbuild.buildSync({
  stdin: { contents: `
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router-dom";
import { ToastProvider } from "./components/ToastNotifications.jsx";
import PaperTrades from "./pages/PaperTrades.jsx";
import Analytics from "./pages/Analytics.jsx";
const PAGE = { trades: PaperTrades, analytics: Analytics };
export function mount(el, name) {
  const P = PAGE[name], r = createRoot(el);
  r.render(<HashRouter><ToastProvider><P /></ToastProvider></HashRouter>);
  return () => r.unmount();
}`, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error", drop: ["console"],
});

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://127.0.0.1:47321/", pretendToBeVisual: true, virtualConsole: new VirtualConsole() });
const W = dom.window;
W.matchMedia = (q) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
W.innerWidth = 1440;
const WATCH = new Set();                     // jsdom measures nothing: every box is CARD wide, and a test can change that
let CARD = 1000;
Object.defineProperty(W.HTMLElement.prototype, "clientWidth", { get: () => CARD, configurable: true });
W.ResizeObserver = globalThis.ResizeObserver = class { constructor(fn) { this.fn = fn; } observe() { WATCH.add(this.fn); } disconnect() { WATCH.delete(this.fn); } };
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "CustomEvent", "getComputedStyle", "requestAnimationFrame",
  "cancelAnimationFrame", "localStorage", "sessionStorage", "matchMedia", "location", "history"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });
}
const RealDate = Date, CLOCK = RealDate.parse("2026-11-17T13:05:00+05:30");
globalThis.Date = class extends RealDate { constructor(...a) { if (a.length) super(...a); else super(CLOCK); } static now() { return CLOCK; } };
// every page poll and every wait of half a second or more is left out: one look at the page, no second request
const st = globalThis.setTimeout, sleep = (ms) => new Promise((r) => st(r, ms));
globalThis.setTimeout = W.setTimeout = (fn, ms = 0, ...a) => (ms >= 500 ? 0 : st(fn, ms, ...a));
globalThis.setInterval = W.setInterval = () => 0;
const FILES = [];
W.URL.createObjectURL = (blob) => { FILES.push(blob); return "blob:x"; };
W.URL.revokeObjectURL = () => {};

/* ── the made-up books ── */
const T = (d, h, m) => Math.floor(RealDate.parse(`2026-11-${String(d).padStart(2, "0")}T${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:00+05:30`) / 1000);
let n = 0;
/** one leg in the shape of either route; exit null = open */
const leg = (sid, book, side, sym, entry, exit, o = {}) => {
  const id = `ID${String(++n).padStart(4, "0")}X`, open = exit == null, gross = open ? null : (side === "SHORT" ? entry - exit : exit - entry) * 65;
  return { paper_trade_id: id, trade_id: id, strategy_name: sid, strategy_id: sid, trade_mode: book, symbol: sym, tradingsymbol: sym, side: sym.slice(-2), trade_direction: side, qty: 65, lots: 1, lot_size: 65,
    entry_price: entry, exit_price: exit, entry_time: T(17, 9, 20), exit_time: open ? null : T(17, 11, 5), exit_reason: open ? null : "SL", sl_price: 0, tp_price: 0, sl_order_id: null, group_id: null,
    pnl_value: gross, total_charges: open ? null : 40, charges_est: false, net_pnl: open ? null : gross - 40, state: open ? "OPEN" : "CLOSED", in_range: true, ...o };
};
const condor = (book, gid, rows) => rows.map(([side, sym, entry, exit, reason], i) => leg("IC_V2", book, side, sym, entry, exit, { group_id: gid, trade_class: `L${i + 1}`, exit_reason: reason }));
// two condors: one won with two legs of four up, one lost with all four down → 1 won, 1 lost, 8 legs: 2 up, 6 down
const condors = (book) => [
  ...condor(book, `GRP-A-${book}`, [["SHORT", "NIFTY26N2425800CE", 142, 60, "NEXT_OPEN"], ["SHORT", "NIFTY26N2425200PE", 128, 101, "NEXT_OPEN"], ["LONG", "NIFTY26N2426300CE", 12, 4, "NEXT_OPEN"], ["LONG", "NIFTY26N2424700PE", 11, 2, "NEXT_OPEN"]]),
  ...condor(book, `GRP-B-${book}`, [["SHORT", "NIFTY26N2425900CE", 100, 185, "SL"], ["SHORT", "NIFTY26N2425100PE", 100, 110, "KILL"], ["LONG", "NIFTY26N2426400CE", 10, 8, "HEDGE_FLAT"], ["LONG", "NIFTY26N2424600PE", 10, 5, "HEDGE_FLAT"]])];
const spread = (book) => [
  leg("TMA_V2", book, "SHORT", "NIFTY26N2425050CE", 191.4, null, { group_id: "GRP-T", entry_time: T(16, 10, 30), sl_price: 287.1, tp_price: 95.7, sl_order_id: "GTT778899" }),
  leg("TMA_V2", book, "LONG", "NIFTY26N2426100CE", 12.6, null, { group_id: "GRP-T", entry_time: T(16, 10, 30) })];
const singles = (book) => [
  leg("ORB_V1", book, "LONG", "NIFTY26N1725300CE", 96, null, { entry_time: T(17, 10, 41), sl_price: 25279.4, tp_price: 144 }),
  leg("EMC_V1", book, "LONG", "NIFTY26N1725500PE", 100, null, { entry_time: T(17, 11, 20), sl_price: 80, tp_price: 140 }),
  leg("TSG_V1", book, "SHORT", "NIFTY26N2425700CE", 60, null, { entry_time: T(17, 9, 16) })];
// a LIVE Outrider and a LIVE Ember: /paper_trades sends them, marked LIVE, because the app keeps them in the paper table
const strays = [leg("ORB_V1", "LIVE", "LONG", "NIFTY26N1725350CE", 100, 140, { exit_reason: "TP" }), leg("EMC_V1", "LIVE", "LONG", "NIFTY26N1725450PE", 100, null)];
const PRICES = { NIFTY26N2425050CE: 142.1, NIFTY26N2426100CE: 11.3, NIFTY26N1725300CE: 108, NIFTY26N1725500PE: 112, NIFTY26N2425700CE: 53.4, NIFTY26N1725450PE: 101 };

const ASKED = [], S = {}, paperRow = ({ in_range, ...r }) => r;   // the paper route knows no dates: only /trades/history sends in_range
globalThis.fetch = W.fetch = async (url) => {
  const u = new URL(url), p = u.pathname, ok = (body) => ({ ok: true, status: 200, json: async () => body });
  ASKED.push(`${p}${u.search}`);
  if (p === "/paper_trades") return ok({ open: S.rows.filter((r) => r.state === "OPEN").map(paperRow), closed: S.rows.filter((r) => r.state !== "OPEN").map(paperRow) });
  if (p === "/trades/history") { if (S.wait) await S.wait; return S.down ? { ok: false, status: 500, json: async () => ({}) } : ok(S.rows.filter((r) => !u.searchParams.get("strategy_id") || r.strategy_id === u.searchParams.get("strategy_id"))); }
  if (p === "/ltp_snapshot") return ok(PRICES);
  if (p === "/system/license") return ok({ status: "VALID", valid: true, ui_level: S.level, entitlements: { strategies: ["*"] } });
  return { ok: false, status: 404, json: async () => ({}) };
};
const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const body = () => { const c = document.body.cloneNode(true); c.querySelectorAll("style").forEach((x) => x.remove()); return c.innerHTML.replace(/<[^>]*>/g, "\n").replace(/&amp;/g, "&").replace(/[ \t]*\n\s*/g, "\n"); };
const flat = () => body().replace(/\n/g, " ").replace(/ +/g, " ");
const button = (text) => [...document.querySelectorAll("button")].find((b) => b.textContent.includes(text));
// ── UI_TRADES_20261225 ── (TD-359) what a hand does on the shared list
// waits until the page stands still: the search and long lists are drawn a moment later than the press, more so on a busy computer
const settle = async (until = null) => { for (let i = 0, still = 0, last = ""; i < 200; i++) { await sleep(10); const now = document.body.innerHTML; still = now === last ? still + 1 : 0; last = now; if (until ? until() : still >= 3) return; } };
const press = async (el) => { el.click(); await settle(); };
const trades = () => [...document.querySelectorAll("[data-trade]")];
const unfoldAll = async () => { for (const x of trades()) if (x.getAttribute("aria-expanded") === "false") await press(x); };
const type = async (text) => { const el = document.querySelector("input[type=search]"); Object.getOwnPropertyDescriptor(W.HTMLInputElement.prototype, "value").set.call(el, text); el.dispatchEvent(new W.Event("input", { bubbles: true })); await settle(() => (text ? flat().includes(`“${text}”`) : !flat().includes("“"))); };
const figure = (label) => { const el = document.querySelector(`[data-figure="${label}"]`); return el ? [el.children[1].textContent, el.children[2].textContent] : null; };
const num = (s) => Number(s.replace(/[₹,+]/g, "").replace("−", "-"));
const names = () => trades().map((x) => x.textContent.match(/^[A-Z][a-z]+/)?.[0]);
async function page(name, level, rows, fn, more = {}) {
  Object.assign(S, { level, rows, down: false, wait: null, ...more }); FILES.length = 0; ASKED.length = 0;
  const el = document.body.appendChild(document.createElement("div")), stop = mod.exports.mount(el, name);
  for (let i = 0, last = ""; i < 100; i++) { await sleep(25); const now = document.body.innerHTML; if (now === last && i > 5) break; last = now; }
  try { await fn(); } finally { stop(); el.remove(); await sleep(5); }
}
async function csv(text) {
  button(text).click(); await sleep(20);
  const lines = (await FILES[0].text()).split("\n"), head = lines[0].split(",");
  return { head, rows: lines.slice(1).map((l) => Object.fromEntries(l.match(/("([^"]|"")*"|[^,]*)(,|$)/g).slice(0, head.length).map((v, i) => [head[i], v.replace(/,$/, "").replace(/^"|"$/g, "")]))) };
}

console.log("Trades");
await page("trades", "admin", [...condors("PAPER"), ...spread("PAPER"), ...singles("PAPER"), ...strays], async () => {
  const first = flat();
  check("TC-UITRD-0036", "Trades: open trades first, then the ones closed today, the newest first; the newest open trade shows its legs at once, the others are folded",
    /Open now · 4 .*Closed today · 2 /.test(first) && names().join() === "Ember,Outrider,Tigris,Timberwolf,Icarus,Icarus" && trades().map((x) => x.getAttribute("aria-expanded")).join() === "true,false,false,false,false,false", [names(), trades().map((x) => x.getAttribute("aria-expanded"))]);
  await press(document.querySelector("[data-testid=more-open]")); await unfoldAll();
  const t = flat();
  check("TC-UITRD-0020", "Trades: two condors of four legs are two trades, 1 won and 1 lost, not 2 of 8", figure("Won and lost")?.[0] === "1 won, 1 lost" && /Win rate 50\.0%/.test(t) && /Legs 2 up, 6 down/.test(t), t.slice(0, 1500));
  check("TC-UITRD-0020", "Trades: six trades, two closed and four open", figure("Trades")?.join() === "6,4 open, 2 closed", figure("Trades"));
  check("TC-UITRD-0037", "Trades: open money before charges, closed money after charges, to the rupee what the page showed for these legs until v12.0.120",
    figure("Open now")?.join() === "+₹5,109,before charges" && figure("Closed today")?.join("|") === "−₹1,102|after ₹452 charges" && /Before charges −₹650/.test(t), [figure("Open now"), figure("Closed today"), t.match(/Before charges .{20}/)?.[0]]);
  check("TC-UITRD-0022", "Trades: the live Outrider and the live Ember are not there, nor is their money", !/25,?350|25,?450/.test(t) && !t.includes("2,600") && !document.querySelector("[data-mode=LIVE]"), t.match(/.{40}25,?[34]50.{40}/)?.[0]);
  check("TC-UITRD-0023", "Trades: no word LIVE beside a running P&L", !/₹[\d,]+ LIVE/.test(t), t.match(/.{40} LIVE.{20}/)?.[0]);
  check("TC-UITRD-0025", "Trades: the distance to a stop in words, for a sold and a bought leg", ["stop 287.10, 145 points away", "target 95.70, 46 points away", "stop 80.00, 32 points away", "target 140.00, 28 points away"].every((x) => t.includes(x)), t.match(/.{60}points.{60}/)?.[0]);
  check("TC-UITRD-0025", "Trades: Outrider's stop is a level of the index, and nothing is subtracted from it", t.includes("stop index 25,279 ·") && !/25,?171/.test(t), t.match(/.{40}25,?1.{20}/)?.[0]);
  check("TC-UITRD-0025", "Trades: a leg without a stop of its own says nothing about one, never 0.00", !/\b0\.00\b/.test(t) && t.includes("protection leg"), t.match(/.{60}0\.00.{20}/)?.[0]);
  check("TC-UITRD-0036", "Trades: the legs of a trade in words, with the price of the entry and of now", /Sold 25,050 CE 24 Nov 191\.40 → 142\.10 −25\.8% .{0,90}\+₹3,205/.test(t) && /Bought 26,100 CE 24 Nov 12\.60 → 11\.30 .{0,60}−₹84/.test(t), t.match(/Sold 25,050 CE.{160}/)?.[0]);
  const f = await csv("Download CSV");
  check("TC-UITRD-0027", "Trades CSV, admin: every column of today, one line per leg, reasons as the app writes them; no stop is empty, not 0",
    ["Strategy", "Symbol", "Side", "Entry Time", "Entry Price", "SL", "TP", "Exit Time", "Exit Price", "Exit Reason", "Actual Lots", "Sim Multiplier", "Qty", "Gross P/L", "Charges", "Net P/L", "State"].join() === f.head.join()
    && f.rows.length === 13 && f.rows.some((r) => r["Exit Reason"] === "NEXT_OPEN") && f.rows.some((r) => r.SL === "287.1") && !f.rows.some((r) => r.SL === "0") && f.rows.some((r) => r["Entry Time"] === "16/11/2026, 10:30:00"), [f.head, f.rows.length, f.rows[0]]);
  check("TC-UITRD-0027", "Trades CSV: the closed lines add up to the figure on the page", Math.round(f.rows.reduce((a, r) => a + (r.State === "CLOSED" ? Number(r["Net P/L"]) : 0), 0)) === -1102, f.rows.map((r) => r["Net P/L"]));
});
await page("trades", "user", [...condors("PAPER"), ...spread("PAPER"), ...singles("PAPER"), ...strays], async () => {
  await press(document.querySelector("[data-testid=more-open]"));   // it was left open by the page before: closed, then open again
  if (!document.querySelector("[data-testid=more-figures]")) await press(document.querySelector("[data-testid=more-open]"));
  await unfoldAll();
  const t = flat();
  check("TC-UITRD-0026", "Trades, standard: the same counts", figure("Won and lost")?.[0] === "1 won, 1 lost" && /Legs 2 up, 6 down/.test(t), t.slice(0, 1200));
  check("TC-UITRD-0026", "Trades, standard: no stop, no target, no distance, no index level", !/\bSL\b|\bTP\b|\bstop\b|target|points|index|287\.1|95\.70|protection|wing/i.test(t), t.match(/.{40}(\bSL\b|\bTP\b|\bstop\b|target|points|index|287\.1|95\.70|protection|wing).{40}/i)?.[0]);
  check("TC-UITRD-0026", "Trades, standard: no strategy id, no group and no reason of a rule, also not in a hidden text", !/IC.V2|TMA.V2|ORB.V1|TSG.V1|NEXT.OPEN|HEDGE.FLAT|KILL\b|GRP-/.test(document.body.innerHTML.replace(/<style[\s\S]*?<\/style>/g, "").replace(/ data-(trade|strat|strat-box)="[^"]*"/g, "")) && t.includes("Closed by you") && !button("Replay"), document.body.innerHTML.match(/.{30}(IC.V2|TMA.V2|ORB.V1|TSG.V1|NEXT.OPEN|HEDGE.FLAT|KILL\b|GRP-).{30}/)?.[0]);
  const f = await csv("Download CSV"), all = JSON.stringify(f);
  check("TC-UITRD-0028", "Trades CSV, standard: no stop or target column, code names, reasons in the four open texts", !f.head.some((h) => /^(SL|TP)$/.test(h)) && !/_V\d|NEXT_OPEN|HEDGE_FLAT|"KILL"|287\.1|25279/.test(all)
    && f.rows.every((r) => ["", "Closed", "Closed by you", "Closed at the broker", "Entry not completed"].includes(r["Exit Reason"])) && f.rows.some((r) => r.Strategy === "Icarus"), f.rows[4] || f.head);
});

// every row the paper table can hold: other days, a trade closed in part or on two days, no closing price, an old row without a group or a side,
// BANKNIFTY, a strategy the app no longer has, one with no name
const odd = () => {
  const done = (sid, d, h, x, o = {}) => leg(sid, "PAPER", "LONG", "NIFTY26N1725400CE", 100, x, { entry_time: T(d, h, 0), exit_time: T(d, h, 30), exit_reason: "TP", ...o });
  return [
    ...condor("PAPER", "GRP-P", [["SHORT", "NIFTY26N2425800CE", 142, 60, "SL"], ["SHORT", "NIFTY26N2425200PE", 128, null], ["LONG", "NIFTY26N2426300CE", 12, null], ["LONG", "NIFTY26N2424700PE", 11, 2, "NEXT_OPEN"]]),
    ...condor("PAPER", "GRP-2D", [["SHORT", "NIFTY26N2425700CE", 100, 60, "SL"], ["SHORT", "NIFTY26N2425300PE", 100, 90, "NEXT_OPEN"], ["LONG", "NIFTY26N2426200CE", 10, 5, "NEXT_OPEN"], ["LONG", "NIFTY26N2424800PE", 10, 8, "NEXT_OPEN"]])
      .map((r, i) => ({ ...r, entry_time: T(16, 9, 20), exit_time: i ? T(17, 9, 16) : T(16, 11, 0) })),
    done("EMC_V1", 16, 10, 120), done("SCALP V2", 12, 10, 110), done(null, 12, 11, 90), leg("BB_V1", "PAPER", "LONG", "BANKNIFTY26NOV57000PE", 300, 340, { qty: 60, lot_size: 30, pnl_value: 2400, entry_time: T(3, 10, 0), exit_time: T(3, 11, 0) }),
    { ...leg("HA_V1", "PAPER", null, "NIFTY26N1725400PE", 100, 90), exit_price: null, pnl_value: null, exit_time: null, exit_reason: "STALE", state: "CLOSED" }];
};
await page("trades", "admin", odd(), async () => {
  await unfoldAll();
  const t = flat();
  check("TC-UITRD-0038", "a trade closed in part stands under Open now, says how many legs are closed, and what of it counts today", /Open now · 1 /.test(t) && t.includes("2 of 4 legs closed") && t.includes("of the closed legs counts in “Closed today”"), t.match(/Open now · .{400}/)?.[0]);
  check("TC-UITRD-0038", "a trade closed over two days counts on the day of its last leg; the money of the other day is named, not counted", /Closed today · 1 /.test(t) && /\+₹2,5\d\d of this closed on a day outside the chosen dates, not counted above/.test(t) && /\+₹\d+ of it today/.test(t), t.match(/Closed today · .{500}/)?.[0]);
  check("TC-UITRD-0038", "a row closed without a price shows a dash, never ₹0, and counts nowhere", /Closed without a price · 1 /.test(t) && /Closed by the app's check .{0,8}— no closing price/.test(t) && figure("Won and lost")[0] === "1 won, 0 lost", t.match(/Closed without a price · .{200}/)?.[0]);
  await press(document.querySelector("[data-value=yesterday]"));
  check("TC-UITRD-0039", "Yesterday: the trade closed yesterday, and the part of the two-day condor that closed yesterday", figure("Closed yesterday")?.[0].startsWith("+₹3,7") && /Closed yesterday · 1 .*Closed in part yesterday · 1 counts on the day the last leg closed/.test(flat()) && figure("Won and lost")[0] === "1 won, 0 lost", [figure("Closed yesterday"), flat().match(/Closed yesterday · .{300}/)?.[0]]);
  await press(document.querySelector("[data-value=all]"));
  const all = flat();
  check("TC-UITRD-0039", "All: every closed trade, the strategy the app no longer has and the row without a name too", figure("Closed")?.[0] === "+₹10,633" && /Closed · 5 /.test(all) && all.includes("Scarab SCALP V2"), [figure("Closed"), names(), all.match(/Closed · \d+ .{200}/)?.[0]]);
  await press(document.querySelector("[data-value=dates]"));
  check("TC-UITRD-0039", "Dates…: two fields appear, both on today", ["From", "To"].map((x) => document.querySelector(`[aria-label=${x}]`)?.value).join() === "2026-11-17,2026-11-17" && figure("Closed on these dates") !== null, figure("Closed on these dates"));
});
await page("trades", "user", odd(), async () => {
  await press(document.querySelector("[data-value=all]"));
  check("TC-UITRD-0026", "Trades, standard: a strategy without a code name is called Legacy, never by its id", names().filter((x) => x === "Legacy").length === 1 && !/OLD|undefined|null/.test(flat()), names());
});

const many = Array.from({ length: 120 }, (_, i) => leg(["ORB_V1", "EMC_V1", "BRK_V1"][i % 3], "PAPER", "LONG", `NIFTY26N17${25000 + 50 * (i % 10)}${i % 2 ? "CE" : "PE"}`, 100, 100 + ((i * 7) % 41) - 20, { entry_time: T(17, 9, 16) + i * 60, exit_time: T(17, 9, 40) + i * 60 }));
await page("trades", "admin", many, async () => {
  const sum = (rows) => Math.round(rows.reduce((a, r) => a + r.pnl_value, 0));
  check("TC-UITRD-0040", "120 trades: fifty are drawn, and the button says what it does", trades().length === 50 && flat().includes("Show 50 more 50 of 120 trades"), [trades().length, flat().match(/Show \d+ more.{30}/)?.[0]]);
  await press(button("Show 50 more")); await press(button("Show 20 more"));
  check("TC-UITRD-0040", "the next fifty, then the last twenty, then no button", trades().length === 120 && !button("more of") && !/Show \d+ more/.test(flat()), trades().length);
  const pnl = () => trades().map((x) => Number(x.lastChild.textContent.replace(/[₹,+]/g, "").replace("−", "-"))), head = (k) => document.querySelector(`[data-sort=${k}]`);
  await press(head("pnl")); const down = pnl(); await press(head("pnl")); const up = pnl(); await press(head("pnl")); const plain = trades()[0].textContent;
  check("TC-UITRD-0041", "a press on P&L sorts the best trade first, a second press the worst, a third gives the newest first again", down.length === 50 && down.every((v, i) => !i || v <= down[i - 1]) && up.every((v, i) => !i || v >= up[i - 1]) && down[0] === Math.max(...down) && plain.includes("11:39"), [down.slice(0, 4), up.slice(0, 4), plain]);
  await press(head("name")); check("TC-UITRD-0041", "a press on Strategy sorts by name", names().every((x, i, a) => !i || x >= a[i - 1]) && names()[0] === "Breaker", names().slice(0, 5)); await press(head("name")); await press(head("name"));
  await type("25,100 ce");
  const hit = many.filter((r) => r.symbol.endsWith("25100CE"));
  check("TC-UITRD-0042", "the search narrows the list, the figures and says so", hit.length === 0 && flat().includes("Nothing found for “25,100 ce”"), flat().slice(0, 900));
  await type("25100 pe");
  const pe = many.filter((r) => r.symbol.endsWith("25100PE"));
  await press(document.querySelector("[data-testid=more-open]")); if (!document.querySelector("[data-testid=more-figures]")) await press(document.querySelector("[data-testid=more-open]"));
  check("TC-UITRD-0042", "only the trades of that strike are left, in the list, the figures and the file", trades().length === pe.length && flat().includes(`${pe.length} trades of 120 for “25100 pe”`) && num(flat().match(/Before charges ([^ ]+)/)[1]) === sum(pe) && (await csv("Download CSV")).rows.length === pe.length, [trades().length, pe.length, flat().match(/Before charges ([^ ]+)/)?.[1], sum(pe)]);
  await press(button("Clear")); await settle(() => trades().length === 50); check("TC-UITRD-0042", "Clear brings every trade back", figure("Trades")[0] === "120" && document.querySelector("input[type=search]").value === "", figure("Trades"));
  await type("tma"); check("TC-UITRD-0042", "a strategy that has no trade here is not found", flat().includes("Nothing found for “tma”")); await type("ember"); check("TC-UITRD-0042", "a code name finds its trades; an admin finds them by the id too", trades().length === 40, trades().length);
  await type("emc_v1"); check("TC-UITRD-0042", "by the id", trades().length === 40, trades().length); await type("");
  await press(document.querySelector("[data-testid=strat-open]"));
  const rows = [...document.querySelectorAll("[data-strat]")].map((x) => x.textContent);
  check("TC-UITRD-0043", "the list of strategies: all of them with their number of trades, by name", rows.join("|") === "All strategies120|BreakerBRK V140|EmberEMC V140|OutriderORB V140", rows);
  await press(document.querySelector("[data-strat=BRK_V1]"));
  check("TC-UITRD-0043", "a press on a name shows only that strategy and closes the list", figure("Trades")[0] === "40" && !document.querySelector("[data-testid=strat-tabs]") && document.querySelector("[data-testid=strat-open]").textContent.startsWith("Breaker"), figure("Trades"));
  await press(document.querySelector("[data-testid=strat-open]")); document.querySelector("[data-strat-box=EMC_V1]").click(); await sleep(20);
  check("TC-UITRD-0044", "the box before a name adds a strategy; two of them stand side by side and add up to the figures above", document.querySelector("[data-testid=strat-open]").textContent.startsWith("2 strategies") && figure("Trades")[0] === "80"
    && document.querySelector("[data-testid=strat-breakdown]")?.textContent.includes("Together") && document.querySelector("[data-testid=strat-breakdown] tbody tr:last-child td:nth-child(7)").textContent === figure("Closed today")[0], [figure("Closed today"), document.querySelector("[data-testid=strat-breakdown] tbody tr:last-child")?.textContent]);
  await press(document.querySelector("[data-strat=ALL]")); check("TC-UITRD-0043", "All strategies takes the choice back", figure("Trades")[0] === "120" && !document.querySelector("[data-testid=strat-breakdown]"), figure("Trades"));
});
await page("trades", "admin", [], async () => {
  check("TC-UITRD-0045", "no trade at all: the page says so, shows ₹0 for what is known to be nothing and offers the other dates", flat().includes("No trades today") && figure("Open now").join() === "₹0,nothing open" && figure("Closed today").join() === "₹0,nothing closed" && !!button("Show all dates") && button("Download CSV").disabled, flat().slice(0, 700));
  await press(button("Show all dates")); check("TC-UITRD-0045", "All dates and still nothing", flat().includes("No trades yet") && !button("Show all dates"), flat().slice(0, 500));
});
// the lot sizer and the margin log at the end of the page are parts of their own
const low = () => [...document.querySelectorAll("[data-page] button")].filter((b) => !(parseInt(b.style.minHeight, 10) >= 44)).map((b) => b.textContent).filter((x) => !/Live sizer|Check broker funds|^Add$|Margin log|Sample now|Export CSV/.test(x));
W.innerWidth = 390;
await page("trades", "admin", [...condors("PAPER"), ...spread("PAPER"), ...singles("PAPER")], async () => {
  check("TC-UITRD-0046", "phone: no table, one card per trade with its name and its P&L", !document.querySelector("th[data-sort]") && trades().length === 6 && /^Ember.*\+₹780/.test(trades()[0].textContent), [trades().length, trades()[0]?.textContent]);
  check("TC-UITRD-0046", "phone: the second line says what, how much, since when", trades()[3].textContent.includes("Call spread · 1 lot · since Mon 16 Nov, 10:30") && trades()[4].textContent.includes("Iron condor · 1 lot · 09:20 to 11:05 · Closed at the open"), [trades()[3].textContent, trades()[4].textContent]);
  check("TC-UITRD-0046", "phone: every button is at least 44 px high", low().length === 0, low());
  await press(document.querySelector("[data-testid=period-open]")); await press([...document.querySelectorAll("[data-value=yesterday]")][0]);
  check("TC-UITRD-0046", "phone: the period is chosen from a list under its button", document.querySelector("[data-testid=period-open]").textContent.startsWith("Yesterday") && figure("Closed yesterday") !== null, document.querySelector("[data-testid=period-open]").textContent);
  await press(button("Find")); await type("condor"); check("TC-UITRD-0046", "phone: Find opens the search", flat().includes("Nothing found for “condor”"), flat().slice(0, 400));
  await press(button("Close")); await settle(() => trades().length > 0); check("TC-UITRD-0046", "phone: closing the search brings every trade back", trades().length === 4 && !document.querySelector("input[type=search]"), trades().length);
});
W.innerWidth = 1440;

console.log("Analytics");
const moreFigures = async () => { if (!document.querySelector("[data-testid=more-figures]")) await press(document.querySelector("[data-testid=more-open]")); };
const tab = async (id) => press(document.querySelector(`[data-tab=${id}]`));
await page("analytics", "admin", [...condors("LIVE"), ...spread("LIVE"), ...singles("LIVE"), ...strays, leg("BB_V1", "PAPER", "LONG", "BANKNIFTY26NOV57000PE", 300, 340)], async () => {
  await moreFigures(); await unfoldAll();
  const t = flat();
  check("TC-UITRD-0021", "Analytics: three closed trades, 2 won and 1 lost; the legs stand beside them", figure("Won and lost")?.join() === "2 won, 1 lost,whole trades, not legs" && /Win rate 66\.7%/.test(t) && /Legs 3 up, 6 down/.test(t) && /Trades 5 open, 3 closed/.test(t), t.slice(0, 1500));
  check("TC-UITRD-0021", "Analytics: the money is what it was: every leg, before and after charges", figure("Closed today")?.join("|") === "+₹1,590|after ₹360 charges" && /Before charges \+₹1,950 Charges ₹360 After charges \+₹1,590/.test(t), [figure("Closed today"), t.match(/Before charges .{70}/)?.[0]]);
  check("TC-UITRD-0021", "Analytics: average, best and worst are whole trades after charges", /Average win \+₹4,190 Average loss −₹6,790/.test(t) && /Best trade \+₹5,820 Worst trade −₹6,790/.test(t), t.match(/Average win .{160}/)?.[0]);
  check("TC-UITRD-0022", "Analytics: the live Outrider (closed) and the live Ember (open) are there; a paper trade never is", t.includes("Bought 25,350 CE") && t.includes("Bought 25,450 PE") && !t.includes("57,000") && !t.includes("Bobbin") && !document.querySelector("[data-mode=PAPER]"), t.slice(0, 400));
  check("TC-UITRD-0023", "Analytics: no word live beside a running price or P&L", !/₹[\d,]+ LIVE|\blive ·|LIVE · 10s/.test(t), t.match(/.{40}(₹[\d,]+ LIVE|\blive ·|LIVE · 10s).{40}/)?.[0]);
  check("TC-UITRD-0025", "Analytics: Outrider's index stop is named, a leg without a stop says nothing about one, never 0.00", t.includes("stop index 25,279") && !/\b0\.00\b/.test(t), t.match(/.{60}0\.00.{20}/)?.[0]);
  check("TC-UITRD-0047", "Analytics: a stop order at the broker is named by its last four digits; an open leg with a stop and no order says so in amber", t.includes("order at the broker …8899") && (t.match(/no stop order at the broker/g) || []).length === 1 && !t.includes("GTT7788"), t.match(/.{60}at the broker.{40}/)?.[0]);
  check("TC-UITRD-0048", "Analytics asks for the trades closed today and for every open one, once for all strategies", ASKED.filter((x) => x.startsWith("/trades/history")).join() === `/trades/history?from_ts=${T(17, 0, 0)}&include_open=true&day_by=exit&open_now=true`, ASKED.filter((x) => x.startsWith("/trades/history")));
  check("TC-UITRD-0049", "Analytics, admin: every tab of before", [...document.querySelectorAll("[data-tab]")].map((x) => x.textContent).join() === "Trades,Equity curve,Breakdown,Monthly,Statement,Slippage,Trust,Gap risk", [...document.querySelectorAll("[data-tab]")].map((x) => x.textContent));
  const f = await csv("Download CSV");
  check("TC-UITRD-0027", "Analytics CSV, admin: every column of before, one line per leg closed in the dates, reasons as the app writes them",
    f.head.join() === "Symbol,Strategy,Group,Leg,Side,Direction,Entry,Exit,Qty,PnL,Charges,Net PnL,Charges Est,Reason,Entry Time,Exit Time,Duration" && f.rows.length === 9 && f.rows.some((r) => r.Reason === "NEXT_OPEN" && r.Leg === "L2" && r.Group === "GRP-A-LIVE") && Math.round(f.rows.reduce((a, r) => a + Number(r.PnL), 0)) === 1950, [f.head, f.rows.length, f.rows[0]]);
  check("TC-UITRD-0027", "Analytics CSV: times as the app's own reader of this file wants them (trust_core.read_export), in every browser", f.rows[0]["Entry Time"] === "17 Nov 26 at 09:20" && f.rows[0]["Exit Time"] === "17 Nov 26 at 11:05" && f.rows[0].Duration === "1h 45m", f.rows[0]);
  const first = trades().findIndex((x) => x.textContent.includes("Icarus")); if (trades()[first].getAttribute("aria-expanded") === "false") await press(trades()[first]);
  ASKED.length = 0; await press(trades()[first].nextSibling.querySelector("button"));
  check("TC-UITRD-0050", "Replay this trade opens the replay of that trade in the live book", ASKED.some((x) => /^\/api\/replay\/trade\?scope=analytics&key=ID\d{4}X(&|$)/.test(x)), ASKED);
});
await page("analytics", "user", [...condors("LIVE"), ...spread("LIVE"), ...singles("LIVE"), ...strays], async () => {
  await moreFigures(); await unfoldAll();
  const one = flat(), html = document.body.innerHTML.replace(/<style[\s\S]*?<\/style>/g, "").replace(/ data-(trade|strat|strat-box)="[^"]*"/g, "");
  check("TC-UITRD-0026", "Analytics, standard: no stop, no target, no order number", !/\bSL\b|\bTP\b|\bstop\b|target|GTT|8899|index 25|287\.1|95\.70/i.test(one), one.match(/.{40}(\bSL\b|\bTP\b|\bstop\b|target|GTT|8899|index 25|287\.1|95\.70).{40}/i)?.[0]);
  check("TC-UITRD-0026", "Analytics, standard: no ids: strategy, group or trade", !/IC.V2|TMA.V2|ORB.V1|TSG.V1|GRP-|ID\d{4}X/.test(html), html.match(/.{30}(IC.V2|TMA.V2|ORB.V1|TSG.V1|GRP-|ID\d{4}X).{30}/)?.[0]);
  check("TC-UITRD-0026", "Analytics, standard: reasons only in the open texts", !/NEXT.OPEN|HEDGE.FLAT|KILL\b|Wing|protection|Closed at the open|Protection sold/.test(one) && one.includes("Closed by you"), one.match(/.{0,30}(NEXT.OPEN|HEDGE.FLAT|KILL\b|Wing|protection|Closed at the open|Protection sold).{0,30}/)?.[0]);
  check("TC-UITRD-0049", "Analytics, standard: the five tabs everybody has, no replay", [...document.querySelectorAll("[data-tab]")].map((x) => x.textContent).join() === "Trades,Equity curve,Breakdown,Monthly,Statement" && !button("Replay"), [...document.querySelectorAll("[data-tab]")].map((x) => x.textContent));
  const f = await csv("Download CSV"), all = JSON.stringify(f);
  check("TC-UITRD-0028", "Analytics CSV, standard: code names, no group, no leg id, reasons in the four open texts", !/_V\d|GRP-|"L\d"|NEXT_OPEN|HEDGE_FLAT|"KILL"/.test(all) && f.rows.length === 9
    && f.rows.every((r) => ["Closed", "Closed by you", "Closed at the broker", "Entry not completed"].includes(r.Reason)) && f.rows.some((r) => r.Strategy === "Icarus"), f.rows[4] || f.head);
});

// a live book over six weeks: the first and the last trade of a week that goes from Friday to Monday, two months, an index of its own
const day = (m, d, h) => Math.floor(RealDate.parse(`2026-${m}-${d}T${h}:00+05:30`) / 1000);
const weeks = [
  leg("VET_V1", "LIVE", "LONG", "NIFTY26O2725000CE", 100, 140, { group_id: "W1", entry_time: day("10", "22", "10:00"), exit_time: day("10", "23", "10:00") }),          // Friday   +2,600
  leg("BB_V1", "LIVE", "LONG", "BANKNIFTY26NOV57000PE", 300, 280, { entry_time: day("10", "26", "10:00"), exit_time: day("10", "26", "11:00") }),                           // Monday   −1,300
  leg("EMC_V1", "LIVE", "LONG", "NIFTY26N1025300CE", 100, 160, { entry_time: day("11", "04", "10:00"), exit_time: day("11", "04", "12:00"), charges_est: true }),            // Wednesday +3,900
  leg("EMC_V1", "LIVE", "LONG", "NIFTY26N1725300PE", 100, 90, { entry_time: day("11", "16", "10:00"), exit_time: day("11", "16", "12:00") })];                               // Monday   −650
await page("analytics", "admin", weeks, async () => {
  await press(document.querySelector("[data-value=all]"));
  check("TC-UITRD-0051", "charges that were worked out, not stored, carry a ≈", figure("Closed")?.join("|") === "+₹4,390|after ≈₹160 charges" && figure("Largest fall")?.join("|") === "−₹1,300|closed trades only, 9 days to get back", [figure("Closed"), figure("Largest fall")]);
  await tab("overview");
  const svg = () => document.querySelector("[data-testid=equity] svg"), texts = () => [...svg().querySelectorAll("text")].map((x) => x.textContent);
  check("TC-UITRD-0052", "the equity curve is as wide as its card, and follows it when the window changes", svg().getAttribute("width") === "1000", svg()?.getAttribute("width"));
  CARD = 560; WATCH.forEach((fn) => fn()); await settle();
  check("TC-UITRD-0052", "… to 560 px", svg().getAttribute("width") === "560", svg().getAttribute("width")); CARD = 1000;
  const e = document.querySelector("[data-testid=equity]").textContent;
  check("TC-UITRD-0052", "it says its end before and after charges and its largest fall; the days stand under it", /Before charges \+₹4,550After charges \+₹4,390Largest fall −₹1,300, 9 days to get back/.test(e) && texts().includes("23 Oct") && texts().includes("₹0"), [e, texts()]);
  check("TC-UITRD-0052", "every point says its day and its money", [...svg().querySelectorAll("title")].map((x) => x.textContent.replace(/^.*: /, "")).join() === "+₹2,600,+₹1,300,+₹5,200,+₹4,550", [...svg().querySelectorAll("title")].map((x) => x.textContent));
  await tab("breakdown");
  const rows = [...document.querySelectorAll("[data-row]")], row = (k) => rows.find((x) => x.dataset.row === k)?.textContent;
  check("TC-UITRD-0053", "the weekdays stand in their order, Monday to Friday, also those without a trade", rows.slice(0, 5).map((x) => x.dataset.row).join() === "Monday,Tuesday,Wednesday,Thursday,Friday" && row("Tuesday") === "Tuesdayno trades" && row("Monday") === "Monday−₹2,0302 trades, 0 won, 2 lost · 0.0%−₹2,030₹0", [rows.map((x) => x.dataset.row), row("Monday"), row("Tuesday")]);
  check("TC-UITRD-0053", "by instrument after charges, calls and puts leg by leg before charges", row("BANKNIFTY") === "BANKNIFTY−₹1,3401 trade, 0 won, 1 lost · 0.0%−₹1,340₹0" && row("Calls") === "Calls+₹6,5002 legs, 2 up, 0 down · 100.0%₹0+₹6,500" && row("Puts") === "Puts−₹1,9502 legs, 0 up, 2 down · 0.0%−₹1,950₹0", [row("BANKNIFTY"), row("Calls"), row("Puts")]);
  await tab("monthly");
  const months = [...document.querySelectorAll("[data-month]")];
  check("TC-UITRD-0054", "one tile per month: money before charges, after charges, trades and how many won", months.map((x) => x.textContent).join("|") === "October 2026+₹1,300after charges +₹1,2202 trades, 50% won|November 2026+₹3,250after charges +₹3,1702 trades, 50% won", months.map((x) => x.textContent));
  await type("ember"); await tab("overview");
  check("TC-UITRD-0042", "the search narrows the other tabs too", /Before charges \+₹3,250After charges \+₹3,170/.test(document.querySelector("[data-testid=equity]").textContent), document.querySelector("[data-testid=equity]").textContent);
  await type("");
  await press(document.querySelector("[data-testid=strat-open]")); ASKED.length = 0;
  document.querySelector("[data-strat-box=EMC_V1]").click(); await settle(); document.querySelector("[data-strat-box=VET_V1]").click(); await settle();
  check("TC-UITRD-0048", "two chosen strategies are asked for one by one", ASKED.slice(-2).map((x) => new URLSearchParams(x.split("?")[1]).get("strategy_id")).join() === "EMC_V1,VET_V1" && /Before charges \+₹5,850/.test(document.querySelector("[data-testid=equity]").textContent), [ASKED, document.querySelector("[data-testid=equity]")?.textContent]);
  check("TC-UITRD-0043", "Analytics: the list holds every strategy that can trade live, also those without a trade", document.querySelectorAll("[data-strat]").length === 20 && !!document.querySelector("[data-strat=SNX_V1]") && !!document.querySelector("[data-strat=BB_V3]"), [...document.querySelectorAll("[data-strat]")].map((x) => x.textContent));
});
for (const [id, text] of [["overview", "No closed trades today"], ["breakdown", "No closed trades today"], ["monthly", "No closed trades today"]])
  await page("analytics", "admin", [], async () => { await tab(id); check("TC-UITRD-0055", `nothing closed: ${id} says so`, flat().includes(text) && !document.querySelector("[data-testid=equity], [data-testid=breakdown], [data-testid=monthly]"), flat().slice(0, 700)); });

let answer; const later = new Promise((r) => { answer = r; });
await page("analytics", "admin", weeks, async () => {
  check("TC-UITRD-0056", "while the live trades are read: dashes, never ₹0, and the page says what it reads", flat().includes("Reading the live trades…") && figure("Open now")[0] === "—" && figure("Closed today")[0] === "—" && !flat().includes("₹0") && button("Download CSV").disabled, flat().slice(0, 700));
  await tab("monthly"); check("TC-UITRD-0056", "… on every tab", flat().includes("Reading the live trades…"), flat().slice(0, 700));
  answer(); await settle(() => !flat().includes("Reading")); check("TC-UITRD-0056", "and then they are there", document.querySelectorAll("[data-month]").length === 2, flat().slice(0, 700));
}, { wait: later });
await page("analytics", "admin", [], async () => {
  check("TC-UITRD-0056", "when they cannot be read the page says so, never that there are none", flat().includes("Live trades could not be loaded") && !/No trades|₹0/.test(flat()), flat().slice(0, 700));
}, { down: true });

console.log("Ten thousand rows");
const heap = Array.from({ length: 10000 }, (_, i) => leg(["ORB_V1", "EMC_V1", "IC_V2", "TSG_V1", "TMA_V2"][i % 5], "PAPER", i % 2 ? "LONG" : "SHORT", `NIFTY26N17${24000 + 50 * (i % 40)}${i % 2 ? "CE" : "PE"}`, 100, 100 + ((i * 7) % 41) - 20, { group_id: i % 5 === 2 || i % 5 === 4 ? `H${Math.floor(i / 20)}` : null, entry_time: T(1, 9, 16) + i * 130, exit_time: T(1, 9, 40) + i * 130 }));
// ── UI_TRADES_20261225 ── (TD-359, review T1, T2, T5)
const half = [leg("IC_V2", "LIVE", "SHORT", "NIFTY26N2425800CE", 100, 140, { group_id: "GRP-H" }), leg("IC_V2", "LIVE", "SHORT", "NIFTY26N2425200PE", 100, null, { group_id: "GRP-H" })];
await page("analytics", "admin", half, async () => {
  await tab("breakdown");
  check("TC-UITRD-0085", "Breakdown says what of the money above belongs to a trade that is still open", figure("Closed today")[0] === "−₹2,640" && flat().replace(/ +/g, " ").includes("−₹2,640 of “Closed today” above belongs to trades that are still open or closed over several days."), flat().slice(-700));
});
await page("analytics", "admin", condors("LIVE"), async () => {
  await tab("breakdown"); check("TC-UITRD-0085", "and says nothing when the panels add up to it", !flat().includes("belongs to trades"), flat().slice(-500));
  await tab("trades"); await type("zzz");
  for (const id of ["statement", "breakdown", "slippage"]) {
    await tab(id);
    check("TC-UITRD-0086", `a search that finds nothing: ${id} says so above the figures, with Clear`, flat().includes("Nothing found for “zzz”. The figures below count no trade.") && !!button("Clear"), flat().slice(0, 600));
  }
  const clear = [...document.querySelectorAll("button")].find((b) => b.textContent === "Clear"); if (clear) await press(clear);
  check("TC-UITRD-0086", "Clear brings the figures back", figure("Won and lost")[0] === "1 won, 1 lost" && !flat().includes("Nothing found"), figure("Won and lost"));
});
// ── UI_CHECK_20261228 ── (DEF-354) an open condor: the server says whether its strategy could be asked for the stop order
for (const [known, times] of [[false, 0], [true, 1]])
  await page("analytics", "admin", [leg("IC_V2", "LIVE", "SHORT", "NIFTY26N1725300CE", 100, null, { group_id: "IC-K", sl_price: 150, order_known: known })], async () => {
    await unfoldAll();
    check("TC-UITRD-0089", known ? "a condor that was asked and has no stop order says so" : "a condor that could not be asked never claims that its stop order is missing", (flat().match(/no stop order at the broker/g) || []).length === times && flat().includes("stop 150.00"), flat().slice(-600));
  });
await page("analytics", "admin", [leg("IC_V4", "LIVE", "SHORT", "NIFTY26N1725300CE", 100, null, { group_id: "IC-R", sl_price: 130, order_known: true, sl_order_id: "991234", order_sl: 155 })], async () => {
  await unfoldAll(); check("TC-UITRD-0090", "Icefield's order at the broker waits at a wider level than the stop: both are written", flat().includes("stop 130.00") && flat().includes("order at the broker …1234 at 155.00"), flat().slice(-600)); });
const RATES = "Charges here are the ones the app booked, or its own model, and can differ slightly from the figures above.";
await page("trades", "user", condors("PAPER"), async () => { await tab("statement"); check("TC-UITRD-0087", "the paper Statement says why its charges can differ from those above", flat().includes(RATES), flat().slice(-500)); });
await page("analytics", "user", condors("LIVE"), async () => { await tab("statement"); check("TC-UITRD-0087", "the live one does not: there both are the same", !flat().includes(RATES)); });

await page("trades", "admin", heap, async () => {
  const cpu = process.cpuUsage(); await press(document.querySelector("[data-value=all]")); await settle(() => trades().length === 50);
  const ms = (process.cpuUsage(cpu).user + process.cpuUsage(cpu).system) / 1000;
  check("TC-UITRD-0057", `ten thousand legs: fifty trades are drawn (${Math.round(ms)} ms of work with the test's own waiting)`, trades().length === 50 && ms < 6000, [trades().length, ms]);
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
