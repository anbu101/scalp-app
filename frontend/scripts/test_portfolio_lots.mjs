/* eslint-env node, es2020 */
// frontend/scripts/test_portfolio_lots.mjs — ── PF_LOTS_DIAL_20261219 ── (TD-303) TC-PFLOTS-0001…0019
//
// Backtest → Portfolio: "Set lots" (each strategy's lots changed on the page, no new run), the combination
// finder, the Day · Week · Month tab and the Drawdowns tab.
//   maths   portfolioLots.js and portfolioStats.js, with composePortfolio from the real Portfolio.jsx (esbuild).
//           Expected charges come from the backend's own charges model (backend/app/backtest/charges/
//           charges_model.py, run here with python3), so "a 2-lot run moved to 3 lots" is read against what the
//           runner itself would have written at 3 lots.
//   page    the real Portfolio component in jsdom with React 18 against a fake backend (apiCall); clicks and
//           typing go through the DOM the way a browser sends them.
// Times are real epoch seconds on the IST clock.
//   node frontend/scripts/test_portfolio_lots.mjs
// Needs frontend/node_modules (react, react-dom, jsdom, esbuild) and python3.
import { createRequire } from "module";
import path from "path";
import { fileURLToPath } from "url";
import { spawnSync } from "child_process";

const here = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(here, "..", "src");
const REPO = path.join(here, "..", "..");
const require = createRequire(path.join(here, "..", "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");
const esbuild = require("esbuild");

let pass = 0, fail = 0;
const ok = (c, m) => { if (!c) throw new Error(m); };
const near = (a, b, eps = 0.011) => Math.abs(a - b) <= eps;
async function tc(id, name, fn) {
  try { await fn(); pass++; console.log(`  ✓ ${id} ${name}`); }
  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); }
}

// ── the modules and the page, bundled with their own React ──
const entry = `
import React from "react";
import { createRoot } from "react-dom/client";
import Portfolio, { composePortfolio, buildPortfolioReportPayload } from "./pages/backtest/Portfolio.jsx";
export * from "./pages/backtest/portfolioLots";
export * from "./pages/backtest/portfolioStats";
export { composePortfolio, buildPortfolioReportPayload };
const colors = { primary: "#f0f", primaryBg: "#303", profit: "#0a0", loss: "#a00", warning: "#aa0",
  bg: { primary: "#000", secondary: "#111", tertiary: "#222" }, border: { light: "#333", dark: "#222" },
  text: { primary: "#fff", secondary: "#ccc", tertiary: "#999", muted: "#777" } };
const typography = { label: {}, mono: {}, bodyMedium: {} };
const spacing = { sm: 6, md: 12, lg: 16 };
const Card = ({ children, style }) => <div style={style}>{children}</div>;
const KpiTile = ({ label, value, sub }) => <div data-kpi={label}><span data-kpi-value="">{value}</span><span data-kpi-sub="">{sub}</span></div>;
export const fmtInr = (v) => "₹" + Math.round(Math.abs(Number(v) || 0)).toLocaleString("en-IN");
export function mount(el, apiCall) {
  const root = createRoot(el);
  root.render(<Portfolio colors={colors} spacing={spacing} typography={typography} pnlStyle={() => ({})} Card={Card} KpiTile={KpiTile}
    apiCall={apiCall} fmtInr={fmtInr} fmtTs={(t) => String(t)} describeConfig={() => []} buildConfig={() => ({})}
    defaultFrom="2024-01-01" defaultTo="2024-12-31" onOpenRun={() => {}} />);
  return { unmount: () => root.unmount() };
}`;
const built = esbuild.buildSync({
  stdin: { contents: entry, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error",
});

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://127.0.0.1:47321/", pretendToBeVisual: true, virtualConsole: new VirtualConsole() });
const W = dom.window;
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "MouseEvent", "KeyboardEvent", "getComputedStyle",
  "requestAnimationFrame", "cancelAnimationFrame", "HTMLInputElement", "HTMLSelectElement"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });
}
Object.defineProperty(globalThis, "localStorage", { value: W.localStorage, configurable: true });
class RO { observe() {} disconnect() {} }
globalThis.ResizeObserver = W.ResizeObserver = RO;
W.HTMLElement.prototype.scrollIntoView = function scrollIntoView() {};

const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const L = mod.exports;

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
const click = (el) => el.dispatchEvent(new W.MouseEvent("click", { bubbles: true, cancelable: true }));
function typeInto(el, value) {
  const proto = el.tagName === "SELECT" ? W.HTMLSelectElement.prototype : W.HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value);
  el.dispatchEvent(new W.Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
}

// ── trades priced by the backend's own charges model ──
const ts = (iso, hh = 10, mm = 0) => Math.floor(Date.parse(`${iso}T${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}:00+05:30`) / 1000);
const LOT = 65;
// [strategy tag, direction, entry day, exit day, entry price, exit price, wing entry, wing exit]
const SPEC = [
  ["A", "SELL", "2024-01-02", "2024-01-02", 120.5, 80.25], ["A", "SELL", "2024-01-03", "2024-01-05", 95, 140.75],
  ["A", "SELL", "2024-01-08", "2024-01-08", 60, 12.4], ["A", "SELL", "2024-01-22", "2024-01-23", 210.3, 260], ["A", "SELL", "2024-02-13", "2024-02-13", 88, 41.65],
  ["A", "SELL", "2024-03-28", "2024-03-31", 75, 30], ["A", "SELL", "2024-04-01", "2024-04-01", 70, 96.5], ["A", "SELL", "2024-04-18", "2024-04-18", 55.5, 20.1],
  ["B", "BUY", "2024-01-02", "2024-01-04", 40, 71.5], ["B", "BUY", "2024-01-05", "2024-01-05", 55.2, 31], ["B", "BUY", "2024-01-23", "2024-01-23", 30, 18.75],
  ["B", "BUY", "2024-02-13", "2024-02-14", 22.4, 64], ["B", "BUY", "2024-04-02", "2024-04-02", 80, 49.9], ["B", "BUY", "2024-04-19", "2024-04-19", 35, 58.6],
  ["V", "SELL", "2024-01-02", "2024-01-02", 138.5, 131.6, 3.9, 2.1], ["V", "SELL", "2024-01-09", "2024-01-11", 150, 190.4, 4, 9.75],
  ["V", "SELL", "2024-02-14", "2024-02-14", 99.9, 45, 3.5, 0.6], ["V", "SELL", "2024-04-03", "2024-04-03", 120, 133.3, 0, 0],
];
const py = spawnSync("python3", ["-c", `
import json, sys
sys.path.insert(0, ${JSON.stringify(path.join(REPO, "backend"))})
from app.backtest.charges.charges_model import charges_for_short_trade, charges_for_long_trade
out = {}
for lots in (1, 2, 3, 4, 5, 10):
    rows = []
    for s in json.loads(sys.argv[1]):
        q = lots * ${LOT}
        fn = charges_for_short_trade if s[1] == "SELL" else charges_for_long_trade
        r = fn(entry_price=s[4], exit_price=s[5], qty=q)
        pnl, ch = r.gross_pnl, r.total_charges
        if len(s) > 6 and s[6]:                      # a Velvet row folds its wing: gross and charges of both legs
            h = charges_for_long_trade(entry_price=s[6], exit_price=s[7], qty=q)
            pnl, ch = pnl + h.gross_pnl, ch + h.total_charges
        rows.append({"pnl": round(pnl, 2), "charges": round(ch, 2), "net_pnl": round(pnl - ch, 2), "qty": q})
    out[lots] = rows
print(json.dumps(out))`, JSON.stringify(SPEC)], { encoding: "utf8" });
if (py.status !== 0) { console.log("python3 could not run the charges model:\n" + py.stderr); process.exit(1); }
const PRICED = JSON.parse(py.stdout);
const SID = { A: "TMA_V2", B: "IC_V4", V: "VET_V1" };
const tradesOf = (tag, lots) => SPEC.map((s, i) => ({ s, i })).filter(({ s }) => s[0] === tag).map(({ s, i }, j) => ({
  tradingsymbol: `NIFTY-${tag}-${j}`, direction: s[1], entry_ts: ts(s[2], 10, j), exit_ts: ts(s[3], 15, j),
  entry_price: s[4], exit_price: s[5], ...PRICED[lots][i],
  ...(tag === "V" && j === 3 ? {} : { dte: j % 5 }),   // ── PF_DTE_PERIODS_20261219 ── sessions to expiry (one Velvet row has none)
}));
const runOf = (tag, lots, extra = {}) => ({ run_id: `${SID[tag]}-run-${lots}-0001`, strategy_id: SID[tag], underlying: "NIFTY", status: "done",
  date_from: "2024-01-01", date_to: "2024-04-30", config: { lots, ...extra }, summary: { net_pnl: 0, total_trades: 0, max_drawdown: 0 } });
const entryOf = (tag, lots, extra) => ({ run: runOf(tag, lots, extra), trades: tradesOf(tag, lots) });
const sumNet = (trades) => trades.reduce((a, t) => a + t.net_pnl, 0);
const compose = (entries, lots) => {
  const fx = L.applyFixedLots(entries, { fixedLots: lots });
  return { fx, pf: L.composePortfolio(fx.entries, {}) };
};

console.log("Portfolio — set lots, the combination finder, periods and drawdowns");

await tc("TC-PFLOTS-0001", "A run moved to other lots on the page gives, trade by trade, what the backend's charges model writes at those lots "
  + "(2 → 3, 2 → 10, 10 → 2, 3 → 1; sold and bought legs; within the paisa the run's own charges were rounded to): gross and turnover charges move "
  + "with the lots, the flat ₹47.20 brokerage does not", async () => {
  for (const tag of ["A", "B"]) {
    for (const [from, to] of [[2, 3], [2, 10], [10, 2], [3, 1]]) {
      const { fx } = compose([entryOf(tag, from)], { [SID[tag]]: to });
      const got = fx.entries[0].trades, want = tradesOf(tag, to);
      ok(got.length === want.length, `${tag} ${from}→${to}: ${got.length} rows`);
      got.forEach((t, i) => {
        const eps = 0.006 + 0.006 * Math.max(1, to / from);   // the run's charges are rounded to a paisa at ITS lots
        ok(near(t.net_pnl, want[i].net_pnl, eps) && near(t.charges, want[i].charges, eps) && near(t.pnl, want[i].pnl, 1e-6) && t.qty === want[i].qty && t.pf_lots === to,
          `${tag} ${from}→${to} trade ${i}: got net ${t.net_pnl.toFixed(2)} charges ${t.charges.toFixed(2)} qty ${t.qty}, the runner writes ${want[i].net_pnl} / ${want[i].charges} / ${want[i].qty}`);
      });
    }
  }
  const two = tradesOf("A", 2), ten = tradesOf("A", 10);
  ok(Math.abs(sumNet(two) * 5 - sumNet(ten)) > 100, "plain × 5 of the net should NOT equal the 10-lot run (the flat fee)");
  ok(near(L.flatFeeOf(two[0], "TMA_V2"), 47.2, 1e-9) && L.flatFeeOf({ charges: 0 }, "TMA_V2") === 0 && near(L.flatFeeOf({ charges: 30 }, "TMA_V2"), 30, 1e-9), "flat fee of a row");
});

await tc("TC-PFLOTS-0002", "A Velvet row carries its wing inside it (two round trips, ₹94.40 flat): moved 2 → 3, 2 → 10 and 10 → 2 lots it matches the "
  + "charges model for both legs; a Velvet row without a wing keeps the single ₹47.20", async () => {
  for (const [from, to] of [[2, 3], [2, 10], [10, 2]]) {
    const { fx } = compose([entryOf("V", from)], { VET_V1: to });
    const want = tradesOf("V", to);
    const eps = 0.011 + 0.011 * Math.max(1, to / from);   // two legs, each rounded to a paisa at the run's lots
    fx.entries[0].trades.forEach((t, i) => ok(near(t.net_pnl, want[i].net_pnl, eps) && near(t.charges, want[i].charges, eps),
      `Velvet ${from}→${to} trade ${i}: ${t.net_pnl.toFixed(2)} / ${t.charges.toFixed(2)} vs ${want[i].net_pnl} / ${want[i].charges}`));
  }
  const v = tradesOf("V", 2);
  ok(near(L.flatFeeOf(v[0], "VET_V1"), 94.4, 1e-9) && near(L.flatFeeOf(v[3], "VET_V1"), 47.2, 1e-9), `flat fees ${L.flatFeeOf(v[0], "VET_V1")} / ${L.flatFeeOf(v[3], "VET_V1")}`);
  ok(near(L.flatFeeOf(v[0], "TMA_V2"), 47.2, 1e-9), "only Velvet rows are read as folded");
});

await tc("TC-PFLOTS-0003", "The dial starts at the lots each run was made with and changes nothing then; 0 lots leaves a strategy out of every figure; "
  + "a run that compounds on its own is refused with the reason, and so is every strategy at 0", async () => {
  const es = [entryOf("A", 2), entryOf("B", 3), entryOf("V", 2)];
  const same = L.applyFixedLots(es, {});
  ok(same.rows.every((r) => !r.changed && r.active) && !same.anyChanged && same.totalLots === 7, JSON.stringify(same.rows));
  es.forEach((e, i) => ok(near(sumNet(same.entries[i].trades), sumNet(e.trades), 1e-9), `strategy ${i} changed at its own lots`));
  ok(L.lotsDialErrors(es, {}).length === 0, "no error expected");
  const { fx, pf } = compose(es, { TMA_V2: 0, IC_V4: 5 });
  ok(fx.entries.length === 2 && pf.perStrat.length === 2 && fx.rows[0].active === false && fx.totalLots === 7, `left out: ${fx.entries.length} entries`);
  ok(near(pf.combinedNet, sumNet(tradesOf("B", 5)) + sumNet(tradesOf("V", 2)), 0.05), `net ${pf.combinedNet}`);
  ok(pf.perStrat[0].closed.every((t) => t.pf_lots === 5), "the trades do not carry the dial lots");
  ok(L.lotsSettingsOf(es, { fixedLots: { TMA_V2: "", IC_V4: "abc", VET_V1: "-4" } }).lots.TMA_V2 === 2
    && L.lotsSettingsOf(es, { fixedLots: { IC_V4: "abc" } }).lots.IC_V4 === 3 && L.lotsSettingsOf(es, { fixedLots: { VET_V1: "-4" } }).lots.VET_V1 === 2
    && L.lotsSettingsOf(es, { fixedLots: { VET_V1: "2.9" } }).lots.VET_V1 === 2 && L.lotsSettingsOf(es, { fixedLots: { VET_V1: 9999 } }).lots.VET_V1 === L.MAX_DIAL_LOTS,
    "blank, text, a negative, a fraction and a huge figure");
  const zero = L.lotsDialErrors(es, { fixedLots: { TMA_V2: 0, IC_V4: 0, VET_V1: 0 } });
  ok(zero.length === 1 && zero[0].includes("0 lots"), JSON.stringify(zero));
  const comp = [entryOf("A", 2, { lot_comp_mode: "equity", lot_comp_capital_per_lot: 100000 }), entryOf("B", 3)];
  const ce = L.lotsDialErrors(comp, {});
  ok(ce.length === 1 && ce[0].includes("compounds on its own") && ce[0].includes("TMA_V2"), JSON.stringify(ce));
  ok(L.lotsDialErrors([{ run: { ...runOf("A", 2), config: {} }, trades: [] }, entryOf("B", 3)], {})[0].includes("could not be read"), "a run with no lots in its settings");
});

await tc("TC-PFLOTS-0004", "The finder scores every mix of lots exactly as the page scores that portfolio (net, Max DD, worst month, worst day, % green "
  + "months), skips the mix with every strategy at 0, counts the mixes, and refuses more than it can try at once", async () => {
  const es = [entryOf("A", 2), entryOf("B", 3), entryOf("V", 2)];
  const model = L.lotsModelOf(es);
  const plan = L.comboPlanOf(model, [{ min: 0, max: 3 }, { min: 0, max: 3 }, { min: 0, max: 2 }]);
  ok(plan.count === 48 && !plan.tooMany, `count ${plan.count}`);
  const rows = [...L.scanLotCombos(model, plan, 0, 20), ...L.scanLotCombos(model, plan, 20, 999)];
  ok(rows.length === 47 && !rows.some((r) => r.totalLots === 0), `rows ${rows.length}`);
  ok(new Set(rows.map((r) => r.lots.join("-"))).size === 47, "a mix was scored twice");
  for (const r of rows) {
    const { pf } = compose(es, { TMA_V2: r.lots[0], IC_V4: r.lots[1], VET_V1: r.lots[2] });
    const wm = pf.monthly.filter((m) => m.n.some((x) => x > 0)).reduce((a, m) => Math.min(a, m.total), Infinity);
    ok(near(r.net, pf.combinedNet, 1e-6) && near(r.maxDD, pf.combinedMaxDD, 1e-6) && near(r.worstMonth, wm, 1e-6)
      && near(r.worstDay, pf.worstCombinedDay.total, 1e-6) && near(r.greenPct ?? -1, pf.monthlyStats.combined.pctGreen ?? -1, 1e-9),
      `mix ${r.lots.join("/")}: finder net ${r.net} DD ${r.maxDD} worst month ${r.worstMonth} worst day ${r.worstDay}; page ${pf.combinedNet} / ${pf.combinedMaxDD} / ${wm} / ${pf.worstCombinedDay.total}`);
  }
  const big = L.comboPlanOf(model, [{ min: 0, max: 100 }, { min: 0, max: 100 }, { min: 0, max: 100 }]);
  ok(big.tooMany && big.count === 101 ** 3, `big ${big.count}`);
  const odd = L.comboPlanOf(model, [{ min: 4, max: 2 }, { min: "x", max: "" }, {}]);
  ok(odd.count === 1 && odd.ranges[0].min === 4 && odd.ranges[0].max === 4 && odd.ranges[1].max === 0, JSON.stringify(odd.ranges));
});

await tc("TC-PFLOTS-0005", "The finder keeps only mixes inside the limits (Max DD, worst month loss, total lots, capital) and ranks them by net, by "
  + "return ÷ drawdown, by smallest drawdown or by return on capital; capital needs ₹ per lot for every strategy in the mix", async () => {
  const es = [entryOf("A", 2), entryOf("B", 3)];
  const model = L.lotsModelOf(es);
  const plan = L.comboPlanOf(model, [{ min: 0, max: 4 }, { min: 0, max: 4 }]);
  const rows = L.scanLotCombos(model, plan, 0, plan.count).map((r) => L.withCapital(r, [100000, 50000], model.years));
  ok(rows.length === 24 && rows.every((r) => r.capital === r.lots[0] * 100000 + r.lots[1] * 50000), "capital of a mix");
  ok(model.years > 0.2 && model.years < 0.4 && near(rows[5].retOnCapPct, (rows[5].net / model.years / rows[5].capital) * 100, 1e-9), `years ${model.years}`);
  const ddCap = [...rows].sort((a, b) => a.maxDD - b.maxDD)[8].maxDD;
  const byNet = L.rankCombos(rows, { maxDD: ddCap }, "net", 5);
  ok(byNet.total === 24 && byNet.passed === rows.filter((r) => r.maxDD <= ddCap).length && byNet.top.length === 5
    && byNet.top.every((r) => r.maxDD <= ddCap) && byNet.top.every((r, i) => !i || byNet.top[i - 1].net >= r.net), "Max DD limit, ranked by net");
  const lots3 = L.rankCombos(rows, { maxTotalLots: 3 }, "rdd", 50);
  ok(lots3.top.every((r) => r.totalLots <= 3) && lots3.passed === 9 && lots3.top.every((r, i) => !i || lots3.top[i - 1].rdd >= r.rdd), `total lots: ${lots3.passed}`);
  const cap = L.rankCombos(rows, { capital: 200000 }, "roc", 50);
  ok(cap.top.every((r) => r.capital <= 200000) && cap.passed === rows.filter((r) => r.capital <= 200000).length
    && cap.top.every((r, i) => !i || cap.top[i - 1].retOnCapPct >= r.retOnCapPct), "capital limit, ranked by return on capital");
  const wm = L.rankCombos(rows, { worstMonth: 1 }, "dd", 50);
  ok(wm.top.every((r) => -r.worstMonth <= 1) && wm.top.every((r, i) => !i || wm.top[i - 1].maxDD <= r.maxDD), "worst month limit, ranked by drawdown");
  ok(L.rankCombos(rows, {}, "net", 100).passed === 24 && L.rankCombos(rows, { maxDD: "", capital: "0" }, "net", 3).passed === 24, "blank limits");
  const noCap = L.withCapital(rows[7], [100000, 0], model.years);
  ok(noCap.capital === null && noCap.retOnCapPct === null && !L.passesLimits(noCap, { capital: 500000 }), "a mix with an unknown ₹ per lot cannot pass a capital limit");
  ok(L.withCapital({ ...rows[0], lots: [3, 0] }, [100000, 0], 1).capital === 300000, "a strategy at 0 lots needs no ₹ per lot");
});

await tc("TC-PFLOTS-0006", "The page names a run's plain-rupee limits and what they come to at the dial's lots (a Tigris 2 bank target of ₹35,000 at 10 "
  + "lots is ₹3,500 a lot); a run with none lists none", async () => {
  const k = L.rupeeKnobsOf({ strategy_id: "TSG_V2", config: { quantity: { lots: 10 }, mtm_bank_target: 35000, mtm_target: 0, mtm_sl_per_lot: 3500 } });
  ok(k.length === 1 && k[0].key === "mtm_bank_target" && k[0].value === 35000 && k[0].runLots === 10 && k[0].perLot === 3500, JSON.stringify(k));
  ok(L.rupeeKnobsOf({ strategy_id: "VET_V1", config: { lots: 2, max_daily_mtm_loss: -9000 } })[0].perLot === 4500, "Velvet day loss limit");
  ok(L.rupeeKnobsOf({ strategy_id: "IC_V4", config: { quantity: { lots: 3 } } }).length === 0 && L.rupeeKnobsOf({ strategy_id: "TMA_V2", config: { lots: 2, max_loss_per_trade: 0 } }).length === 0, "none");
});

const three = () => compose([entryOf("A", 2), entryOf("B", 3), entryOf("V", 2)], { TMA_V2: 3, IC_V4: 2, VET_V1: 1 });

await tc("TC-PFLOTS-0019", "DTE × lots that is no whole number (0:1.5) is rounded to whole lots, at least one, in a real run: the page names the lots of such a day where its figure "
  + "is only near, and says nothing where it is exact", async () => {
  const parts = (lots, mult, to) => L.partLotsOf(runOf("A", lots, { dte_lot_mult: mult }), to);
  ok(JSON.stringify(parts(10, { 0: 1.5 }, 1)) === JSON.stringify([{ dte: "0", mult: 1.5, here: 1.5, real: 2 }]), JSON.stringify(parts(10, { 0: 1.5 }, 1)));
  ok(JSON.stringify(parts(10, "0:1.5, 2:0.5, 3:0, 4:2", 1)) === JSON.stringify([{ dte: "0", mult: 1.5, here: 1.5, real: 2 }, { dte: "2", mult: 0.5, here: 0.5, real: 1 }]), "typed as text");
  ok(JSON.stringify(parts(1, { 0: 1.5 }, 10)) === JSON.stringify([{ dte: "0", mult: 1.5, here: 20, real: 15 }]), JSON.stringify(parts(1, { 0: 1.5 }, 10)));
  for (const [from, mult, to] of [[10, { 0: 1.5 }, 10], [10, { 0: 1.5 }, 20], [2, { 0: 1.5 }, 4], [10, { 0: 2, 3: 0 }, 1], [10, {}, 3], [10, undefined, 3], [10, "", 3], [10, { 0: 1.5 }, 0]])
    ok(parts(from, mult, to).length === 0, `${from} → ${to} with ${JSON.stringify(mult)}: ${JSON.stringify(parts(from, mult, to))}`);
});

await tc("TC-PFLOTS-0007", "Net by day, week, month, quarter, year, financial year and DTE: every table adds up to the portfolio's net; the month "
  + "table is the page's own monthly table; weeks start on Monday and an idle week is listed; 31 Mar and 1 Apr (IST) fall in different "
  + "financial years; DTE runs 0 first, Unknown last, with its day counts", async () => {
  const { pf } = three();
  for (const [u] of L.PERIOD_UNITS) {
    const t = L.periodTable(pf, u);
    ok(near(t.rows.reduce((a, r) => a + r.total, 0), pf.combinedNet, 1e-6), `${u}: rows add up to ${t.rows.reduce((a, r) => a + r.total, 0)}, net ${pf.combinedNet}`);
    pf.perStrat.forEach((s, i) => ok(near(t.rows.reduce((a, r) => a + r.per[i], 0), s.net, 1e-6), `${u}: strategy ${i}`));
    ok(t.rows.reduce((a, r) => a + r.n.reduce((x, y) => x + y, 0), 0) === pf.perStrat.reduce((a, s) => a + s.tradeCount, 0), `${u}: trade count`);
  }
  const m = L.periodTable(pf, "month");
  ok(m.rows.length === pf.monthly.length && m.rows.every((r, i) => r.key === pf.monthly[i].month && near(r.total, pf.monthly[i].total, 1e-9)
    && r.per.every((p, j) => near(p, pf.monthly[i].per[j], 1e-9))), "month rows differ from the page's monthly table");
  const ms = m.stats.combined, ps = pf.monthlyStats.combined;
  ok(ms.green === ps.green && ms.red === ps.red && ms.maxRedRun === ps.maxRedRun && near(ms.worst.v, ps.worst.v, 1e-9) && ms.worst.k === ps.worst.m, "month scoreboard differs");
  ok(m.rows.map((r) => r.label).join("|") === "Jan 2024|Feb 2024|Mar 2024|Apr 2024", m.rows.map((r) => r.label).join("|"));
  const w = L.periodTable(pf, "week");
  ok(w.rows[0].key === "2024-01-01" && w.rows.every((r) => new Date(`${r.key}T00:00:00Z`).getUTCDay() === 1), `weeks ${w.rows[0].key}`);
  ok(w.rows.length === 16 && w.rows.some((r) => !r.traded) && w.stats.combined.idle === w.rows.filter((r) => !r.traded).length, `weeks ${w.rows.length}`);
  ok(L.periodKeyOf("2024-03-31", "week") === "2024-03-25" && L.periodKeyOf("2024-04-01", "week") === "2024-04-01", "Sunday belongs to the week of its Monday");
  ok(L.periodKeyOf("2024-03-31", "fy") === "2023" && L.periodKeyOf("2024-04-01", "fy") === "2024" && L.periodLabel("2023", "fy") === "FY 2023-24", "financial year edge");
  ok(L.istDayOf(ts("2024-03-31", 23, 59)) === "2024-03-31" && L.istDayOf(ts("2024-04-01", 0, 0)) === "2024-04-01", "IST day edge on the real clock");
  const fy = L.periodTable(pf, "fy");
  ok(fy.rows.length === 2 && fy.rows[0].label === "FY 2023-24" && fy.rows[1].label === "FY 2024-25", fy.rows.map((r) => r.label).join("|"));
  ok(L.periodKeyOf("2024-05-15", "quarter") === "2024-Q2" && L.periodLabel("2024-Q2", "quarter") === "Q2 2024" && L.periodTable(pf, "quarter").rows.length === 2, "quarters");
  const d = L.periodTable(pf, "day");
  ok(d.rows.length === pf.days.length && d.rows.every((r, i) => r.key === pf.days[i].day && near(r.total, pf.days[i].total, 1e-9)), "day rows differ from the page's days");
  const dt = L.periodTable(pf, "dte");   // ── PF_DTE_PERIODS_20261219 ── (was weekday)
  ok(dt.rows.map((r) => r.key).join(",") === "0,1,2,3,4,?" && dt.rows[0].label === "0 DTE · expiry day" && dt.rows[5].label === "Unknown",
    dt.rows.map((r) => r.label).join("|"));
  ok(dt.rows.every((r) => r.greenDays + r.redDays <= r.days && r.days >= 1 && r.greenTrades <= r.n.reduce((a, b) => a + b, 0)), "dte day counts");
  ok(!L.PERIOD_UNITS.some(([k]) => k === "weekday"), "Weekday is gone from the choices");
  const cs = L.columnStats(["a", "b", "c", "d", "e", "f"], [5, -1, -2, 0, -3, 9], [true, true, true, false, true, true]);
  ok(cs.green === 2 && cs.red === 3 && cs.idle === 1 && cs.maxRedRun === 2 && cs.redRunFrom === "b" && cs.redRunTo === "c" && cs.worst.k === "e" && cs.best.k === "f"
    && near(cs.avg, 8 / 5, 1e-9) && near(cs.avgRed, -2, 1e-9) && near(cs.avgGreen, 7, 1e-9) && near(cs.pctGreen, 40, 1e-9), JSON.stringify(cs));
});

await tc("TC-PFLOTS-0017", "A trade entered on 28 Mar and closed on 2 Apr counts on 28 Mar: in the day, week, month and quarter tables, the worst day, the page's "
  + "months and the combination finder. The financial year goes by the closing day (the tax does), and the curve and its drawdown stay in order of closing", async () => {   // ── BOUGHT_DAY_20261229 ──
  const mk = (a, b, net) => ({ tradingsymbol: `X${a}`, direction: "BUY", entry_ts: ts(a, 15, 14), exit_ts: ts(b, 9, 16), entry_price: 100, exit_price: 90, qty: 130, pnl: net, charges: 0, net_pnl: net });
  const es = [{ run: runOf("A", 2), trades: [mk("2024-03-28", "2024-04-02", -9000), mk("2024-04-01", "2024-04-01", 5000)] },
    { run: runOf("B", 2), trades: [mk("2024-03-28", "2024-03-28", 1000), mk("2024-04-03", "2024-04-03", 400)] }];
  const { pf } = compose(es, { TMA_V2: 2, IC_V4: 2 });
  const rows = (u) => L.periodTable(pf, u).rows.filter((r) => r.traded).map((r) => `${r.key}:${Math.round(r.total)}`).join(" ");
  ok(rows("day") === "2024-03-28:-8000 2024-04-01:5000 2024-04-03:400", rows("day"));
  ok(rows("week") === "2024-03-25:-8000 2024-04-01:5400", rows("week"));
  ok(rows("month") === "2024-03:-8000 2024-04:5400" && pf.monthly.map((m) => `${m.month}:${Math.round(m.total)}`).join(" ") === rows("month"), rows("month"));
  ok(rows("quarter") === "2024-Q1:-8000 2024-Q2:5400" && rows("year") === "2024:-2600", rows("quarter"));
  ok(rows("fy") === "2023:1000 2024:-3600", rows("fy"));
  ok(pf.worstCombinedDay.day === "2024-03-28" && Math.round(pf.worstCombinedDay.total) === -8000 && pf.redDays === 1, JSON.stringify(pf.worstCombinedDay));
  ok(Math.round(pf.combinedMaxDD) === 9000 && pf.combined.map((p) => Math.round(p.value)).join(" ") === "1000 6000 -3000 -2600", pf.combined.map((p) => p.value).join(" "));
  const r = L.scoreLots(L.lotsModelOf(es), [2, 2]);
  ok(near(r.worstMonth, -8000, 1e-6) && near(r.worstDay, -8000, 1e-6) && near(r.maxDD, pf.combinedMaxDD, 1e-6), `finder ${r.worstMonth} ${r.worstDay} ${r.maxDD}`);
});

await tc("TC-PFLOTS-0008", "Drawdowns: the deepest fall is the page's Combined Max DD over the same dates; each strategy's share from the high to the low "
  + "adds up to the depth; a fall that never got back reads 'not yet'; a loss before any profit is a fall from the start", async () => {
  const { pf } = three();
  const dd = L.drawdownEpisodes(pf, 10);
  const top = dd.episodes[0];
  ok(near(top.depth, pf.combinedMaxDD, 1e-6) && top.troughTs === pf.ddTroughTs && (top.fromStart || top.peakTs === pf.ddPeakTs), `deepest ${top.depth} vs ${pf.combinedMaxDD}`);
  ok(dd.episodes.every((e, i) => !i || dd.episodes[i - 1].depth >= e.depth) && dd.count >= dd.episodes.length, "order");
  for (const e of dd.episodes) ok(near(e.per.reduce((a, b) => a + b, 0), -e.depth, 1e-6), `shares ${e.per.join(" + ")} vs depth ${e.depth}`);
  const curve = (vals) => ({ combined: vals.map(([d, v]) => ({ ts: ts(d, 15), value: v })), perStrat: [{ events: vals.map(([d, v], i) => ({ ts: ts(d, 15), net: v - (i ? vals[i - 1][1] : 0) })) }] });
  const a = L.drawdownEpisodes(curve([["2024-01-01", 100], ["2024-01-03", 40], ["2024-01-05", 10], ["2024-01-10", 120], ["2024-01-12", 90]]), 10);
  ok(a.count === 2 && a.episodes[0].depth === 90 && a.episodes[0].daysToLow === 4 && a.episodes[0].daysToRecover === 5 && a.episodes[0].daysUnder === 9 && !a.episodes[0].ongoing,
    JSON.stringify(a.episodes[0]));
  ok(a.episodes[1].ongoing && a.episodes[1].depth === 30 && a.episodes[1].daysToRecover === null && a.currentDD === 30 && a.longest.daysUnder === 9, JSON.stringify(a.episodes[1]));
  ok(near(a.episodes[0].per[0], -90, 1e-9), `share ${a.episodes[0].per[0]}`);
  const b = L.drawdownEpisodes(curve([["2024-01-01", -50], ["2024-01-02", -80], ["2024-01-04", 20]]), 10);
  ok(b.count === 1 && b.episodes[0].fromStart && b.episodes[0].depth === 80 && near(b.episodes[0].per[0], -80, 1e-9) && b.currentDD === 0 && b.currentSince === null, JSON.stringify(b));
  const none = L.drawdownEpisodes(curve([["2024-01-01", 10], ["2024-01-02", 20]]), 10);
  ok(none.count === 0 && none.episodes.length === 0 && none.longest === null && none.typicalUnder === null, "a curve that only rises");
});

await tc("TC-PFLOTS-0009", "The worst, middle and best stretch of N calendar days (no-trade days count as ₹0), a run shorter than the stretch, and the "
  + "longest run of red days with its sum", async () => {
  const days = [["2024-01-01", 10], ["2024-01-02", -30], ["2024-01-03", -20], ["2024-01-08", 50], ["2024-01-09", -5], ["2024-01-10", 15]].map(([day, total]) => ({ day, total }));
  const w = L.rollingWindows(days, [[3, "3 days"], [7, "1 week"], [30, "1 month"]]);
  ok(w[0].count === 8 && w[0].worst.v === -50 && w[0].worst.from === "2024-01-02" && w[0].worst.to === "2024-01-04" && w[0].best.v === 60 && w[0].best.from === "2024-01-08",
    JSON.stringify(w[0]));
  ok(w[1].count === 4 && w[1].worst.v === -40 && w[1].worst.from === "2024-01-01" && w[1].best.v === 60 && near(w[1].pctPositive, 50, 1e-9) && near(w[1].median, (0 + 25) / 2, 1e-9), JSON.stringify(w[1]));
  ok(w[2].count === 0 && w[2].label === "1 month" && L.rollingWindows([]).length === 0, "shorter than the stretch");
  const s = L.dayStreaks(days);
  ok(s.maxRed === 2 && s.redFrom === "2024-01-02" && s.redTo === "2024-01-03" && s.maxRedSum === -50 && s.maxGreen === 1
    && near(s.avgGreen, 25, 1e-9) && near(s.avgRed, -55 / 3, 1e-9) && near(s.payoff, 25 / (55 / 3), 1e-9), JSON.stringify(s));
  const { pf } = three();
  ok(L.rollingWindows(pf.days).length === L.WINDOW_SPANS.length && near(L.rollingWindows(pf.days, [[pf.days.length ? 400 : 1, "x"]])[0].count, 0, 0), "spans");
});

await tc("TC-PFLOTS-0010", "The PDF report of a portfolio with lots set on the dial carries those lots (fixed sizing) for each strategy kept, and no run "
  + "that was left out", async () => {
  const { fx, pf } = compose([entryOf("A", 2), entryOf("B", 3), entryOf("V", 2)], { TMA_V2: 5, IC_V4: 0 });
  const body = L.buildPortfolioReportPayload({ ...pf, shared: null, lotsDial: fx }, { anonymous: false, period: { from: "2024-01-01", to: "2024-04-30" } });
  ok(body.strategies.length === 2 && body.strategies[0].sizing.mode === "fixed" && body.strategies[0].sizing.base_lots === 5
    && body.strategies[0].sizing.lots_min === 5 && body.strategies[0].sizing.lots_max === 5 && body.strategies[1].sizing.base_lots === 2, JSON.stringify(body.strategies.map((s) => s.sizing)));
  ok(near(body.kpis.combined_net, pf.combinedNet, 1e-9) && body.portfolio_sizing === null, "kpis");
  const asRun = L.buildPortfolioReportPayload({ ...L.composePortfolio([entryOf("A", 2), entryOf("B", 3)], {}), shared: null, lotsDial: null }, {});
  ok(asRun.strategies[0].sizing.base_lots === 2 && asRun.strategies[0].sizing.mode === "fixed", "as run is unchanged");
});

await tc("TC-PFLOTS-0015", "DTE table: each trade goes to the DTE it was entered at (an overnight trade stays at its entry DTE), every "
  + "strategy's column adds up to its net; Trades, Green trades, Days (entry days at that DTE) and Green days are counted on the combined net "
  + "of those trades; a trade with no DTE is Unknown, listed last", async () => {   // ── PF_DTE_PERIODS_20261219 ──
  const ev = (entry, exit, dte, net) => ({ ts: ts(exit[0], exit[1]), ets: ts(entry[0], entry[1]), dte, net });
  const pf = { perStrat: [
    { events: [ev(["2024-01-02", 10], ["2024-01-02", 14], 0, 500), ev(["2024-01-03", 10], ["2024-01-04", 11], 2, -300),
               ev(["2024-01-09", 10], ["2024-01-09", 12], 0, -200), ev(["2024-01-10", 10], ["2024-01-10", 12], undefined, 50)] },
    { events: [ev(["2024-01-02", 9], ["2024-01-02", 15], 0, -100), ev(["2024-01-03", 9], ["2024-01-03", 15], 2, 700),
               ev(["2024-01-05", 9], ["2024-01-05", 15], "4", 40)] } ] };
  const t = L.periodTable(pf, "dte");
  ok(t.rows.map((r) => r.key).join(",") === "0,2,4,?", t.rows.map((r) => r.key).join(","));
  const [z, two, four, unk] = t.rows;
  ok(z.per[0] === 300 && z.per[1] === -100 && z.total === 200 && z.n.join() === "2,1" && z.greenTrades === 1, JSON.stringify(z));
  ok(z.days === 2 && z.greenDays === 1 && z.redDays === 1, `0 DTE days ${z.days}/${z.greenDays}/${z.redDays}`);   // 2 Jan +400, 9 Jan −200
  ok(two.total === 400 && two.days === 1 && two.greenDays === 1 && two.greenTrades === 1, JSON.stringify(two));      // 3 Jan: −300 (closed 4 Jan) + 700
  ok(four.per[1] === 40 && four.label === "4 DTE" && unk.label === "Unknown" && unk.per[0] === 50 && unk.days === 1, JSON.stringify([four, unk]));
  ok(t.rows.reduce((a, r) => a + r.per[0], 0) === 50 && t.rows.reduce((a, r) => a + r.per[1], 0) === 640, "columns add up");
  ok(L.dteKeyOf(null) === "?" && L.dteKeyOf("") === "?" && L.dteKeyOf(-1) === "?" && L.dteKeyOf("x") === "?" && L.dteKeyOf(0) === "0" && L.dteKeyOf("3") === "3", "keys");
});

// ── the page ──
const RUNS = { A: entryOf("A", 2), B: entryOf("B", 3), V: entryOf("V", 2) };
const CALLS = [];
const apiCall = async (url, opts = {}) => {
  CALLS.push({ url, method: opts.method || "GET", body: opts.body ? JSON.parse(opts.body) : null });
  if (url.startsWith("/api/backtest/runs?")) return { runs: Object.values(RUNS).map((e) => e.run) };
  if (url === "/api/backtest/queue/status") return { jobs: [] };
  if (url === "/api/backtest/portfolios") return { portfolios: [] };
  if (url === "/api/backtest/queue/enqueue") return { ok: true };
  const e = Object.values(RUNS).find((x) => url === `/api/backtest/runs/${x.run.run_id}`);
  if (e) return { ...e.run, trades: e.trades };
  throw new Error(`no fake answer for ${url}`);
};
function fresh() {
  CALLS.length = 0;
  document.body.innerHTML = "";
  const el = document.createElement("div");
  document.body.appendChild(el);
  return { el, ...L.mount(el, apiCall) };
}
const q = (p, sel) => p.el.querySelector(sel);
const qa = (p, sel) => [...p.el.querySelectorAll(sel)];
const kpi = (p, label) => { const n = q(p, `[data-kpi="${label}"] [data-kpi-value]`); return n ? n.textContent : null; };
const money = (v) => (Number(v) === 0 ? L.fmtInr(0) : `${v > 0 ? "+" : "−"}${L.fmtInr(v)}`);   // ── UI_ONE_LOOK_20261225 ── the minus of every page
async function composed(p, labels = ["TMA2", "IC4", "VET"]) {
  await until(() => qa(p, "tr").filter((r) => r.textContent.includes("2024-01-01")).length === 3, "the run list");
  for (const lab of labels) click(qa(p, "tr").find((r) => r.textContent.includes("2024-01-01") && r.children[2].textContent === lab));
  await until(() => q(p, '[data-testid="pf-sizing"]') && kpi(p, "Combined Net P&L"), "the composed portfolio");
}
const netAt = (lots) => compose(Object.values(RUNS), lots).pf;

await tc("TC-PFLOTS-0011", "On the page: Sizing → Set lots shows one stepper per strategy at the run's lots; + and − and a typed figure change Combined Net, "
  + "Max DD and each strategy's own figures at once with no new run or request; 0 marks a strategy left out; Back to the run lots restores", async () => {
  localStorage.clear();
  const p = fresh();
  await composed(p);
  const asRun = netAt({});
  ok(kpi(p, "Combined Net P&L") === money(asRun.combinedNet), `as run ${kpi(p, "Combined Net P&L")} vs ${money(asRun.combinedNet)}`);
  ok(!q(p, '[data-testid="pf-lots-panel"]'), "the dial shows before Set lots is chosen");
  click(q(p, '[data-testid="pf-sizing-lots"]'));
  await until(() => q(p, '[data-testid="pf-lots-panel"]'), "the dial");
  ok(q(p, '[data-testid="pf-lots-TMA_V2"]').value === "2" && q(p, '[data-testid="pf-lots-IC_V4"]').value === "3" && q(p, '[data-testid="pf-lots-VET_V1"]').value === "2", "dial start");
  ok(kpi(p, "Combined Net P&L") === money(asRun.combinedNet) && !q(p, '[data-testid="pf-lots-reset"]'), "Set lots at the run lots changed a figure");
  const before = CALLS.length;
  click(q(p, '[data-testid="pf-lots-plus-TMA_V2"]'));
  const t3 = netAt({ TMA_V2: 3 });
  await until(() => kpi(p, "Combined Net P&L") === money(t3.combinedNet), `net at TMA2 3 lots (${money(t3.combinedNet)}), page shows ${kpi(p, "Combined Net P&L")}`);
  ok(kpi(p, "Combined Max DD") === L.fmtInr(t3.combinedMaxDD), `Max DD ${kpi(p, "Combined Max DD")} vs ${L.fmtInr(t3.combinedMaxDD)}`);
  ok(q(p, '[data-testid="pf-lots-row-TMA_V2"]').textContent.includes(money(t3.perStrat[0].net)), `row ${q(p, '[data-testid="pf-lots-row-TMA_V2"]').textContent}`);
  ok(q(p, '[data-testid="pf-lots-summary"]').textContent.includes("8 lots") && qa(p, '[data-testid="pf-head-lots"]').map((x) => x.textContent).join("|") === "3 lots|3 lots|2 lots", "summary and header");
  typeInto(q(p, '[data-testid="pf-lots-IC_V4"]'), "10");
  const t310 = netAt({ TMA_V2: 3, IC_V4: 10 });
  await until(() => kpi(p, "Combined Net P&L") === money(t310.combinedNet), "net at IC4 10 lots");
  click(q(p, '[data-testid="pf-lots-minus-VET_V1"]')); click(q(p, '[data-testid="pf-lots-minus-VET_V1"]'));
  const noV = netAt({ TMA_V2: 3, IC_V4: 10, VET_V1: 0 });
  await until(() => kpi(p, "Combined Net P&L") === money(noV.combinedNet), "net with Velvet left out");
  ok(q(p, '[data-testid="pf-lots-row-VET_V1"]').textContent.includes("left out") && q(p, '[data-testid="pf-lots-minus-VET_V1"]').disabled
    && q(p, '[data-testid="pf-lots-summary"]').textContent.includes("in 2 of 3 strategies"), "left out");
  ok(CALLS.length === before, `the dial asked the backend for something: ${JSON.stringify(CALLS.slice(before))}`);
  click(q(p, '[data-testid="pf-lots-reset"]'));
  await until(() => kpi(p, "Combined Net P&L") === money(asRun.combinedNet) && q(p, '[data-testid="pf-lots-VET_V1"]').value === "2", "back to the run lots");
  p.unmount();
});

await tc("TC-PFLOTS-0020", "… and the sentence under the lots says so: which strategy, its DTE × lots, the lots of a real run and the lots counted here", async () => {
  localStorage.clear();
  RUNS.A.run.config.dte_lot_mult = { 0: 1.5, 3: 0 };
  try {
    const p = fresh();
    await composed(p);
    click(q(p, '[data-testid="pf-sizing-lots"]'));
    await until(() => q(p, '[data-testid="pf-lots-panel"]'), "the dial");
    ok(!q(p, '[data-testid="pf-lots-parts"]'), "nothing to say at the lots of the run");
    click(q(p, '[data-testid="pf-lots-plus-TMA_V2"]'));
    const said = await until(() => q(p, '[data-testid="pf-lots-parts"]'), "the sentence");
    ok(said.textContent.trim() === "Only near for TMA2: DTE × lots 0:1.5 makes 4 lots in a real run, here 4.5 are counted.", said.textContent);
    click(q(p, '[data-testid="pf-lots-plus-TMA_V2"]'));
    await until(() => !q(p, '[data-testid="pf-lots-parts"]'), "4 lots are exact again");
    p.unmount();
  } finally { delete RUNS.A.run.config.dte_lot_mult; }
});

await tc("TC-PFLOTS-0012", "The lots are remembered for that set of strategies; with every strategy at 0 the page says so and keeps showing the figures as "
  + "run; As run puts the page back whatever the dial holds", async () => {
  localStorage.clear();
  let p = fresh();
  await composed(p);
  click(q(p, '[data-testid="pf-sizing-lots"]'));
  await until(() => q(p, '[data-testid="pf-lots-panel"]'), "the dial");
  typeInto(q(p, '[data-testid="pf-lots-TMA_V2"]'), "4");
  const t4 = netAt({ TMA_V2: 4 });
  await until(() => kpi(p, "Combined Net P&L") === money(t4.combinedNet), "net at 4 lots");
  p.unmount();
  p = fresh();
  await composed(p);
  await until(() => q(p, '[data-testid="pf-lots-TMA_V2"]') && q(p, '[data-testid="pf-lots-TMA_V2"]').value === "4" && kpi(p, "Combined Net P&L") === money(t4.combinedNet), "the remembered lots");
  for (const sid of ["TMA_V2", "IC_V4", "VET_V1"]) typeInto(q(p, `[data-testid="pf-lots-${sid}"]`), "0");
  const asRun = netAt({});
  await until(() => q(p, '[data-testid="pf-lots-errors"]') && kpi(p, "Combined Net P&L") === money(asRun.combinedNet), "the every-strategy-at-0 message");
  ok(q(p, '[data-testid="pf-lots-errors"]').textContent.includes("0 lots") && !q(p, '[data-testid="pf-finder"]'), q(p, '[data-testid="pf-lots-errors"]').textContent);
  typeInto(q(p, '[data-testid="pf-lots-TMA_V2"]'), "4");
  await until(() => !q(p, '[data-testid="pf-lots-errors"]'), "the message to go");
  click(q(p, '[data-testid="pf-sizing-run"]'));
  await until(() => !q(p, '[data-testid="pf-lots-panel"]') && kpi(p, "Combined Net P&L") === money(asRun.combinedNet), "As run");
  p.unmount();
});

await tc("TC-PFLOTS-0013", "Find a combination on the page: it counts the mixes of the ranges, tries them, lists the best within the limits, and Use puts "
  + "a mix on the dial (the page then shows that mix's own figures); too many mixes are refused; capital limits wait for ₹ per lot", async () => {
  localStorage.clear();
  const p = fresh();
  await composed(p, ["TMA2", "IC4"]);
  click(q(p, '[data-testid="pf-sizing-lots"]'));
  await until(() => q(p, '[data-testid="pf-finder-toggle"]'), "the finder");
  click(q(p, '[data-testid="pf-finder-toggle"]'));
  await until(() => q(p, '[data-testid="pf-find-run"]'), "the finder's fields");
  ok(q(p, '[data-testid="pf-find-run"]').textContent === "Try 36 mixes" && q(p, '[data-testid="pf-find-capital"]').disabled, q(p, '[data-testid="pf-find-run"]').textContent);
  typeInto(q(p, '[data-testid="pf-find-max-TMA_V2"]'), "3");
  typeInto(q(p, '[data-testid="pf-find-min-IC_V4"]'), "1");
  await until(() => q(p, '[data-testid="pf-find-run"]').textContent === "Try 20 mixes", `the count, shows ${q(p, '[data-testid="pf-find-run"]').textContent}`);
  click(q(p, '[data-testid="pf-find-run"]'));
  await until(() => q(p, '[data-testid="pf-find-results"]'), "the results");
  const model = L.lotsModelOf([RUNS.A, RUNS.B]);
  const plan = L.comboPlanOf(model, [{ min: 0, max: 3 }, { min: 1, max: 5 }]);
  const all = L.scanLotCombos(model, plan, 0, plan.count);
  const want = L.rankCombos(all, {}, "net", 30);
  let rows = qa(p, '[data-testid="pf-find-row"]');
  ok(rows.length === 20 && q(p, '[data-testid="pf-find-results"]').textContent.includes("20 of 20 mixes"), `rows ${rows.length}`);
  ok(rows[0].children[1].textContent === String(want.top[0].lots[0]) && rows[0].children[2].textContent === String(want.top[0].lots[1])
    && rows[0].children[4].textContent === money(want.top[0].net) && rows[0].children[5].textContent === L.fmtInr(want.top[0].maxDD), `best row ${rows[0].textContent}`);
  const ddCap = [...all].sort((a, b) => a.maxDD - b.maxDD)[4].maxDD;
  typeInto(q(p, '[data-testid="pf-find-maxDD"]'), String(Math.ceil(ddCap)));
  const lim = L.rankCombos(all, { maxDD: Math.ceil(ddCap) }, "net", 30);
  await until(() => qa(p, '[data-testid="pf-find-row"]').length === lim.passed, `the Max DD limit (${lim.passed} rows), page has ${qa(p, '[data-testid="pf-find-row"]').length}`);
  typeInto(q(p, '[data-testid="pf-find-rank"]'), "dd");
  const byDD = L.rankCombos(all, { maxDD: Math.ceil(ddCap) }, "dd", 30);
  await until(() => qa(p, '[data-testid="pf-find-row"]')[0].children[5].textContent === L.fmtInr(byDD.top[0].maxDD), "ranked by drawdown");
  rows = qa(p, '[data-testid="pf-find-row"]');
  const pick = rows.findIndex((r) => r.querySelector('[data-testid="pf-find-use"]'));
  const mix = byDD.top[pick];
  click(rows[pick].querySelector('[data-testid="pf-find-use"]'));
  const used = compose([RUNS.A, RUNS.B], { TMA_V2: mix.lots[0], IC_V4: mix.lots[1] }).pf;
  await until(() => kpi(p, "Combined Net P&L") === money(used.combinedNet) && kpi(p, "Combined Max DD") === L.fmtInr(used.combinedMaxDD), "the page to show the mix");
  ok(near(used.combinedNet, mix.net, 1e-6) && near(used.combinedMaxDD, mix.maxDD, 1e-6), "the finder's row is not the page's figure");
  ok(q(p, '[data-testid="pf-lots-TMA_V2"]').value === String(mix.lots[0]) && q(p, '[data-testid="pf-lots-IC_V4"]').value === String(mix.lots[1])
    && qa(p, '[data-testid="pf-find-row"]')[pick].textContent.includes("shown now"), "the dial after Use");
  typeInto(q(p, '[data-testid="pf-lots-cap-TMA_V2"]'), "100000");
  await until(() => !q(p, '[data-testid="pf-find-capital"]').disabled, "the capital limit to open");
  typeInto(q(p, '[data-testid="pf-lots-cap-IC_V4"]'), "50000");
  await until(() => q(p, '[data-testid="pf-lots-summary"]').textContent.includes(`Capital ${L.fmtInr(mix.lots[0] * 100000 + mix.lots[1] * 50000)}`), "the capital of the mix");
  typeInto(q(p, '[data-testid="pf-find-max-TMA_V2"]'), "300");
  typeInto(q(p, '[data-testid="pf-find-max-IC_V4"]'), "300");
  await until(() => q(p, '[data-testid="pf-find-toomany"]') && q(p, '[data-testid="pf-find-run"]').disabled, "the too-many message");
  ok(q(p, '[data-testid="pf-find-toomany"]').textContent.includes((201 * 200).toLocaleString("en-IN")), q(p, '[data-testid="pf-find-toomany"]').textContent);
  p.unmount();
});

await tc("TC-PFLOTS-0014", "The Day · Week · Month tab (Monthly before): Month by default with the scoreboard; Week, Day, Quarter, Year, Financial year and "
  + "DTE redraw the table; Red only and Worst first work; the tab follows the lots on the dial. The Drawdowns tab lists the falls and the "
  + "stretches. The launcher offers Velvet, Ionic and Ember, and stages a run for each strategy picked", async () => {
  localStorage.clear();
  const p = fresh();
  await composed(p);
  click(q(p, '[data-testid="pf-sizing-lots"]'));
  await until(() => q(p, '[data-testid="pf-lots-plus-IC_V4"]'), "the dial");
  click(q(p, '[data-testid="pf-lots-plus-IC_V4"]'));
  const pf = netAt({ IC_V4: 4 });
  await until(() => kpi(p, "Combined Net P&L") === money(pf.combinedNet), "the dial's figures");
  ok(qa(p, "button").some((b) => b.textContent === "Day · Week · Month") && !qa(p, "button").some((b) => b.textContent === "Monthly"), "tabs");
  click(q(p, '[data-testid="pf-tab-periods"]'));
  await until(() => q(p, '[data-testid="pf-period-table"]'), "the period table");
  const rowsOf = () => qa(p, '[data-testid="pf-period-row"]');
  const mt = L.periodTable(pf, "month");
  ok(rowsOf().length === 4 && rowsOf()[0].children[0].textContent === "Jan 2024" && rowsOf()[0].children[4].textContent === money(mt.rows[0].total), `month rows ${rowsOf().length}`);
  ok(q(p, '[data-testid="pf-period-stats"]').textContent.includes("4 months") && q(p, '[data-testid="pf-period-stats"]').textContent.includes("Longest red run"), "scoreboard");
  for (const [u, n] of [["week", L.periodTable(pf, "week").rows.length], ["day", pf.days.length], ["quarter", 2], ["year", 1], ["fy", 2]]) {
    click(q(p, `[data-testid="pf-period-unit-${u}"]`));
    await until(() => rowsOf().length === n, `${u}: ${n} rows, page has ${rowsOf().length}`);
  }
  click(q(p, '[data-testid="pf-period-unit-day"]'));
  await until(() => rowsOf().length === pf.days.length, "days");
  click(q(p, '[data-testid="pf-period-show-red"]'));
  const red = pf.days.filter((d) => d.total < 0);
  await until(() => rowsOf().length === red.length, `red days ${red.length}`);
  ok(q(p, '[data-testid="pf-period-count"]').textContent === `${red.length} of ${pf.days.length} days`, q(p, '[data-testid="pf-period-count"]').textContent);
  click(q(p, '[data-testid="pf-period-order-worst"]'));
  const worst = [...red].sort((a, b) => a.total - b.total)[0];
  await until(() => rowsOf()[0].children[4].textContent === money(worst.total), "worst first");
  click(q(p, '[data-testid="pf-period-unit-dte"]'));   // ── PF_DTE_PERIODS_20261219 ── (was Weekday)
  const dt = L.periodTable(pf, "dte");
  await until(() => rowsOf()[0].children[0].textContent === "0 DTE · expiry day" && !q(p, '[data-testid="pf-period-stats"]'), "DTE rows");
  const heads = qa(p, '[data-testid="pf-period-table"] th').map((h) => h.textContent);
  ok(rowsOf().length === dt.rows.length && rowsOf()[rowsOf().length - 1].children[0].textContent === "Unknown"
    && heads.slice(-5).join("|") === "Trades|Green trades|Days|Green days|Average a day"
    && rowsOf()[0].children[4].textContent === money(dt.rows[0].total)
    && rowsOf()[0].children[5].textContent === String(dt.rows[0].n.reduce((a, b) => a + b, 0)), `DTE table ${heads.join("|")}`);
  ok(localStorage.getItem("scalp.portfolio.periodUnit") === "dte" && !q(p, '[data-testid="pf-period-unit-weekday"]'), "the unit is remembered; no Weekday");
  click(q(p, '[data-testid="pf-tab-drawdowns"]'));
  await until(() => q(p, '[data-testid="pf-dd-table"]'), "the drawdowns tab");
  const dd = L.drawdownEpisodes(pf, 10);
  ok(qa(p, '[data-testid="pf-dd-row"]').length === dd.episodes.length && qa(p, '[data-testid="pf-dd-row"]')[0].children[3].textContent === L.fmtInr(dd.episodes[0].depth)
    && kpi(p, "Deepest fall") === L.fmtInr(pf.combinedMaxDD), `falls ${qa(p, '[data-testid="pf-dd-row"]').length}`);
  ok(qa(p, '[data-testid="pf-window-row"]').length === 5 && qa(p, '[data-testid="pf-window-row"]')[4].textContent.includes("shorter than this"), "stretches");
  click(qa(p, "button").find((b) => b.textContent.includes("Stage a portfolio")));
  await until(() => qa(p, "button").some((b) => b.textContent === "VET"), "the launcher");
  ok(["VET", "IC3", "EMC", "TMA2", "TSG2", "IC4"].every((t) => qa(p, "button").some((b) => b.textContent === t)), "launcher chips");
  for (const t of ["V3", "V5", "VET", "TMA2"]) click(qa(p, "button").find((b) => b.textContent === t));
  await sleep(40);                                        // let the page redraw with the picks before the next click
  click(qa(p, "button").find((b) => b.textContent === "Enqueue"));
  await until(() => CALLS.filter((c2) => c2.url === "/api/backtest/queue/enqueue").length === 2, "the staged runs");
  const staged = CALLS.filter((c2) => c2.url === "/api/backtest/queue/enqueue").map((c2) => c2.body.strategy_id).sort().join();
  ok(staged === "TMA_V2,VET_V1", `staged strategies ${staged}`);
  p.unmount();
});

await tc("TC-PFLOTS-0018", "The PDF report of a Sphinx run without a lot size of its own says 10 lots for its 200 units of 2026 and for its 250 of 2027; a run at 25 units a lot too", async () => {   // ── SNX_LOT25_20270101 ──
  const t = (qty, expiry, day) => ({ qty, expiry, direction: "BUY", entry_ts: Date.parse(`${day}T04:00:00Z`) / 1000, exit_ts: Date.parse(`${day}T09:00:00Z`) / 1000, entry_price: 400, exit_price: 420, pnl: 20 * qty, charges: 100, net_pnl: 20 * qty - 100 });
  const body = (config, trades) => { const qs = trades.map((x) => x.qty), run = { run_id: "s", strategy_id: "SNX_V1", underlying: "SENSEX", date_from: "2026-12-01", date_to: "2027-01-08", config, summary: { qty_min: Math.min(...qs), qty_max: Math.max(...qs) } };
    return L.buildPortfolioReportPayload({ ...L.composePortfolio([{ run, trades }], {}), shared: null, lotsDial: null }, {}).strategies[0].sizing; };
  const sizes = [body({ lots: 10, lot_size: 0 }, [t(200, "2026-12-31", "2026-12-30"), t(250, "2027-01-07", "2027-01-05")]), body({ lots: 10, lot_size: 0 }, [t(200, "2026-12-31", "2026-12-30")]), body({ lots: 10, lot_size: 25 }, [t(250, "2026-12-31", "2026-12-30")])];
  ok(sizes.every((x) => x.base_lots === 10 && x.lots_min === 10 && x.lots_max === 10), JSON.stringify(sizes));
});

await tc("TC-PFLOTS-0016", "A Portfolio page last left on Weekday opens the Day · Week · Month tab on DTE (Weekday is no longer offered); a page "
  + "with no remembered choice opens on Month", async () => {   // ── PF_DTE_PERIODS_20261219 ──
  for (const [saved, want] of [["weekday", "0 DTE · expiry day"], [null, "Jan 2024"]]) {
    localStorage.clear();
    if (saved) localStorage.setItem("scalp.portfolio.periodUnit", saved);
    const p = fresh();
    await composed(p);
    click(q(p, '[data-testid="pf-tab-periods"]'));
    await until(() => q(p, '[data-testid="pf-period-row"]') && q(p, '[data-testid="pf-period-row"]').children[0].textContent === want, `opens on ${want}`);
    ok(!q(p, '[data-testid="pf-period-unit-weekday"]') && q(p, '[data-testid="pf-period-unit-dte"]').textContent === "DTE", "the choices");
    p.unmount();
  }
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
