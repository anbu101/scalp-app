/* eslint-env node, es2020 */
// EMBER_F_20270101 (TD-438) — EMC_V1 "Ember", Edition F, on the Backtest page: the settings table (form, chips, one-liner, sweeps), the results by
// way in, index, sessions left and year, the units of a lot, and that a run of the older rules (Edition E) reads as it always did. TC-EMF-0400…0425
// The real page files, bundled with esbuild; the words of a trade come from the runner itself (python3, a throw-away HOME).
//   node frontend/scripts/test_ember_config.mjs        Needs frontend/node_modules (react, jsdom, esbuild) and python3 with numpy.
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src"), REPO = join(SRC, "..", ".."), read = (p) => readFileSync(join(SRC, p), "utf8");
const require = createRequire(join(SRC, "..", "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");
const built = require("esbuild").buildSync({
  stdin: { resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx", contents: `
    export * as E from "./pages/backtest/emberConfig";
    export * as F from "./pages/backtest/EmberBacktest";
    export * as D from "./pages/backtest/dteLots";
    export * as L from "./pages/backtest/lotCompounding";
    export * as R from "./pages/backtest/runDiff";
    export { applyFixedLots } from "./pages/backtest/portfolioLots";
    export { SNX_DEFAULTS } from "./pages/backtest/sphinxConfig";
    export { BB3_DEFAULTS } from "./pages/backtest/beaconConfig";
    export { paramLine } from "./pages/backtest/BacktestQueue.jsx";
    export { composePortfolio, reportSizingOf } from "./pages/backtest/Portfolio.jsx";
    export { computeMetrics, describeConfig } from "./pages/Backtest.jsx";` },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error",
  loader: { ".js": "jsx", ".css": "empty", ".png": "dataurl", ".svg": "dataurl", ".mp3": "dataurl", ".wav": "dataurl" },
});
const W = new JSDOM("<!doctype html><body></body>", { url: "http://preview.test/", virtualConsole: new VirtualConsole() }).window;
for (const k of ["document", "navigator", "HTMLElement", "Node", "localStorage"]) Object.defineProperty(globalThis, k, { value: W[k], configurable: true, writable: true });
globalThis.window = W; globalThis.matchMedia = W.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const { E, F, D, L, R, applyFixedLots, SNX_DEFAULTS, BB3_DEFAULTS, paramLine, composePortfolio, reportSizingOf, computeMetrics, describeConfig } = mod.exports;

let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const J = JSON.stringify, eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };
const sorted = (o) => Object.fromEntries(Object.entries(o).sort(([a], [b]) => (a < b ? -1 : 1)));
const cfg = (o = {}) => E.emberConfigOf({ ...E.EMBER_DEFAULTS, ...o });
const FIELDS = E.EMBER_SECTIONS.flatMap((s) => s.fields), at = (iso) => Date.parse(`${iso}:00+05:30`) / 1000;
// a run of the older rules as the page stored it until 31 Dec 2026, and an early one with everything set
const OLD = { spot_tf: 5, opt_tf: 5, ema_fast: 7, ema_slow: 20, warmup_sessions: 5, opt_warmup_sessions: 3, opt_min_bars: 0, opt_check: "intrabar", direction: "BOTH", first_candle_cross: true, arm_skip_from: "09:30", arm_skip_to: "11:00",
  arm_hyst_pct: 0.0075, rearm_after_tp: true, blackout_no_entry: true, expiry_sl_pts: 18, expiry_entry_cutoff: "13:15", sel_prem_min: 150, sel_prem_max: 200, sel_pick: "highest", fill_mode: "next_open", sl_pts: 31, tp_pts: 100,
  trail_on: false, trail_trigger_pts: 20, trail_gap_pts: 15, xover_exit: true, entry_cutoff: "14:00", eod_square_off: "15:15", max_trades_per_day: 0, max_losses_per_day: 4, lots: 3, lot_size: 0, skip_expiry_day: false, dte_lot_mult: "" };
const OLDEST = { spot_tf: 5, opt_tf: 5, ema_fast: 9, ema_slow: 21, opt_check: "bar_close", opt_min_bars: 4, direction: "CE", sel_prem_min: 100, sel_prem_max: 150, sel_pick: "lowest", fill_mode: "close", sl_pts: 0, tp_pts: 0, trail_on: true,
  trail_trigger_pts: 20, trail_gap_pts: 15, xover_exit: false, first_candle_cross: false, carry_overnight: true, leg_action: "SELL", hedge_enabled: true, hedge_max_premium: 5, hedge_synth_enabled: false, entry_cutoff: "14:30",
  eod_square_off: "15:15", max_trades_per_day: 2, max_losses_per_day: 0, lots: 1, lot_size: 65, skip_expiry_day: true, dte_lot_mult: { 0: 2, 3: 0 } };

// what the runner writes about a trade, made by the runner itself: its defaults, the text of seven trades, which stored settings it takes for the older rules
const home = mkdtempSync(join(tmpdir(), "ember_page_"));
const py = spawnSync("python3", ["-c", `
import json, sys
from datetime import date
sys.path.insert(0, ${JSON.stringify(join(REPO, "backend"))})
from app.backtest.emc import ember_runner as R
from app.backtest.emc.backtest_emc_runner import older_rules
from app.backtest.charges.charges_model import charges_for_long_trade
t = lambda ix, part, left, off, how=None: R._book(dict(day=date(2026, 12, 29), ix=ix, part=part, side=0, strike=26000.0 if ix == "N" else 84000.0, off=off, expiry="2026-12-31", left=left, m_sig=40, lots=10, qty=650 if ix == "N" else 250,
    symbol="NIFTY26DEC26000CE" if ix == "N" else "SENSEX26DEC84000CE", entry_price=100.0, exit_price=120.0, gross=1.0, charges=1.0, net=0.0, idx_in=1.0, idx_out=2.0, m_in=41, m_out=50, stop=70.0, target=None, how=how, why="EOD")).condition
paid = lambda q, ix: charges_for_long_trade(entry_price=120.35, exit_price=161.8, qty=q, exchange=ix).total_charges
old, oldest, new = json.loads(sys.argv[1])
print(json.dumps({"defaults": R.DEFAULTS, "words": [t("N", "pause", 0, -2), t("S", "trend", 0, 0), t("N", "turn", 1, 3), t("N", "trap", 2, 0), t("S", "morning", 0, 1), t("N", "pause", 4, -10, "modelled"), t("N", "trend", 3, 0, "late")],
                  "older": [older_rules(x) for x in (old, oldest, new)], "refused": R.merge_cfg(new)[1], "blank": [R.merge_cfg({**new, k: None})[1] for k in ("quiet_in", "lots")], "kept": R.merge_cfg(new)[0],
                  "charges": {"N": [paid(q, "NSE") for q in (650, 130, 1625)], "S": [paid(q, "BSE") for q in (250, 50, 625)], "same": [paid(650, x) for x in ("NSE", "BSE")]}}))`,
  JSON.stringify([OLD, OLDEST, cfg({ dte_lot_mult: "0:2, 3:0" })])], { encoding: "utf8", env: { ...process.env, HOME: home, PYTHONDONTWRITEBYTECODE: "1" } });
rmSync(home, { recursive: true, force: true });
if (py.status !== 0) { console.log(`python3 could not run Ember's runner:\n${py.stderr}`); process.exit(1); }
const PY = JSON.parse(py.stdout.trim().split("\n").pop());

console.log("The settings");
tc("TC-EMF-0400", "every setting has exactly one field with a label; the defaults are an Edition F run and nothing else is: not the older rules, not Sphinx's, not Beacon's", () => {
  eq(FIELDS.map((f) => f.k).sort(), Object.keys(E.EMBER_DEFAULTS).filter((k) => k !== "edition").sort());
  eq(FIELDS.filter((f) => !f.l || !f.t).map((f) => f.k), []);
  eq([cfg(), OLD, OLDEST, SNX_DEFAULTS, BB3_DEFAULTS, {}, null].map((c) => E.isEmberConfig(c)), [true, false, false, false, false, false, false]);
  eq([cfg(), OLD, OLDEST, SNX_DEFAULTS, BB3_DEFAULTS, {}, null].map((c) => E.isOldEmberConfig(c)), [false, true, true, false, false, false, false]);
  eq(PY.older, [true, true, false]);                                    // the backend tells them apart the same way
});
tc("TC-EMF-0401", "the form starts with the runner's own settings, only the units of a lot are filled in: 65 for NIFTY, 25 for Sensex; the runner takes the form as it is", () => {
  eq(sorted(cfg()), sorted({ ...PY.defaults, lot_size_n: 65, lot_size_s: 25 }));
  eq(PY.refused, ""); eq(sorted(PY.kept), sorted(cfg({ dte_lot_mult: "0:2, 3:0" })));
});
tc("TC-EMF-0402", "a blank number is sent as empty, never as 0, and the runner refuses it; one that is hidden keeps its standard value; on and off stay true and false, times stay text, the edition cannot be changed by what a browser kept", () => {
  const c = cfg({ target_pct: "", trap_on: "", turn_on: 1, last_signal: "12:30", quiet_in: "2.5", edition: "E", index_stop: 0 });
  eq([c.target_pct, c.trap_on, c.turn_on, c.last_signal, c.quiet_in, c.edition, c.index_stop], [null, false, true, "12:30", 2.5, "F", 0]);
  eq([cfg({ quiet_in: "", pause_on: false }).quiet_in, cfg({ slippage_s: "", sensex_expiry_on: false }).slippage_s], [2, 2]);
  eq(PY.blank, ["quiet_in is empty", "lots is empty"]);
});
tc("TC-EMF-0424", "the sentence under the form names the fields that are still empty, by the words beside them, instead of a wrong rule", () => {
  eq(E.emberSentence(cfg({ lots: "", quiet_in: "", last_signal: "" })), "Fill in: Lots, Pause: reading over, Last signal.");
  ok(!/Fill in/.test(E.emberSentence(cfg({ dte_lot_mult: "", quiet_out: "", pause_on: false }))), "DTE × lots may stay empty, and so may a field that is not shown");
});
tc("TC-EMF-0425", "index stop 0 reads as none: in the sentence, the chips and the line of a run", () => {
  const c = cfg({ index_stop: 0 }), t = E.emberSentence(c);
  ok(t.includes("sells when it is back under 0.6. Trend: ") && t.includes("sells when the averages cross back. Turn: ") && !/day ranges against it\. Trend|gone 0 usual/.test(t), t);
  ok(describeConfig(c).some(([k, v]) => k === "Index stop (x day range)" && v === "none"), J(describeConfig(c))); eq(paramLine(c), "Edition F · iSL none");
});
tc("TC-EMF-0403", "DTE × lots is Velvet's field: same label, same example, same reading of the text", () => {
  const velvet = /<Field label="([^"]+)"><input type="text" [^\n]*?value=\{vetDteMult\}[^\n]*?placeholder="([^"]+)"/.exec(read("pages/Backtest.jsx")), f = FIELDS.find((x) => x.k === "dte_lot_mult");
  eq([f.l, f.ph], [velvet[1], velvet[2]]);
  eq(["0:0, 5:2", "3DTE:0; 0:1.5", "", "0:2, x, 4", "1:-1"].map((x) => cfg({ dte_lot_mult: x }).dte_lot_mult), [{ 0: 0, 5: 2 }, { 0: 1.5, 3: 0 }, {}, { 0: 2 }, {}]);
  eq(cfg({ dte_lot_mult: "0:0, 5:2" }).dte_lot_mult, D.parseDteLotMult("0:0, 5:2")); eq(D.dteMultChip({ dte_lot_mult: { 3: 0, 0: 2 } }), "0DTE×2 3DTE×0"); eq(D.dteMultChip({ dte_lot_mult: {} }), null);
});
tc("TC-EMF-0404", "the form's parts stand in the agreed order, Size first with its four fields; the switch for Sensex and each way in have one plain line beside them; the text under Size says what DTE counts", () => {
  eq(E.EMBER_SECTIONS.map((s) => s.title), ["Size", "Sensex on its expiry day", "Ways in", "Rules", "Costs"]);
  eq(E.EMBER_SECTIONS[0].fields.map((f) => f.l), ["Lots", "NIFTY units per lot", "Sensex units per lot", "DTE × lots (0 = skip)"]);
  eq(E.EMBER_SECTIONS[1].fields.map((f) => f.k), ["sensex_expiry_on"]);
  eq(E.EMBER_SECTIONS[2].fields.map((f) => [f.k, f.l]), [["pause_on", "Pause"], ["trend_on", "Trend"], ["turn_on", "Turn"], ["trap_on", "Trap"], ["morning_on", "Morning put"]]);
  for (const f of [...E.EMBER_SECTIONS[1].fields, ...E.EMBER_SECTIONS[2].fields]) ok(f.bool && f.t.length > 40 && f.t.length < 260, `${f.k}: ${f.t}`);
  const dte = E.EMBER_SECTIONS[0].note;
  ok(/sessions left to the expiry of the contract that is traded that day/.test(dte) && /Sensex's own expiry day/.test(dte) && /\b0\b/.test(dte), dte);
});
tc("TC-EMF-0405", "a number shows only while it matters: pause's with the pause, the crowd's with the trend, the index stop with either, the target with turn or morning put, Sensex's with Sensex", () => {
  const shown = (o) => { const c = cfg(o); return FIELDS.filter((f) => !f.show || f.show(c)).map((f) => f.k); }, gone = (o) => { const s = shown(o); return FIELDS.map((f) => f.k).filter((k) => !s.includes(k)); };
  eq(gone({}), []);
  eq(gone({ pause_on: false }), ["quiet_in", "quiet_out"]); eq(gone({ trend_on: false }), ["loud_in"]); eq(gone({ pause_on: false, trend_on: false }), ["quiet_in", "quiet_out", "loud_in", "index_stop"]);
  eq(gone({ turn_on: false }), []); eq(gone({ morning_on: false }), []); eq(gone({ turn_on: false, morning_on: false }), ["target_pct"]);
  eq(gone({ sensex_expiry_on: false }), ["lot_size_s", "min_units_s", "slippage_s"]);
});

console.log("What a run says about itself");
tc("TC-EMF-0406", "the chips of the standard settings: edition, ways in, Sensex, costs, lots; a change shows by its label, a hidden field does not, DTE × lots as everywhere else", () => {
  eq(describeConfig(cfg()), [["Edition", "F"], ["Ways in", "pause · trend · turn · trap · morning put"], ["Sensex on its expiry day", "on"], ["Slippage", "₹0.25 a fill on NIFTY, ₹2.00 on Sensex"], ["Lots", "10"]]);
  const d = describeConfig(cfg({ quiet_in: 2.5, trend_on: false, loud_in: 0.5, target_pct: 0, last_signal: "12:00", lot_size_n: 0, dte_lot_mult: "0:2, 3:0", sensex_expiry_on: false, lot_size_s: 20, lots: 5 }));
  eq(d, [["Edition", "F"], ["Ways in", "pause · turn · trap · morning put"], ["Sensex on its expiry day", "off"], ["NIFTY units per lot", "the contract's own"], ["Pause: reading over", "2.5"], ["Target % over the buy", "none"], ["Last signal", "12:00"],
    ["Slippage", "₹0.25 a fill on NIFTY"], ["Lots", "5"], ["DTE lots", "0DTE×2 3DTE×0"]]);
});
tc("TC-EMF-0407", "the line in Queue and Compare Runs: 'Edition F' for the standard settings, else what differs in short", () => {
  eq([cfg(), cfg({ quiet_in: 2.5, trap_on: false, lots: 5, dte_lot_mult: "0:2" }), cfg({ lot_size_n: 0, lot_size_s: 20 }), cfg({ sensex_expiry_on: false })].map(paramLine),
    ["Edition F (standard settings)", "Edition F · lots 5 · trap off · qIn 2.5 · 0DTE×2", "Edition F · NIFTY lot own · Sensex lot 20", "Edition F · Sensex off"]);
  eq(E.emberParamSummary(null), "—");
});
tc("TC-EMF-0408", "the sentence under the form says the sizes, the index of the day, each way in with its numbers and its end, the stop, the dearest option and the limits; what is off is called off", () => {
  const s = E.emberSentence(cfg());
  for (const w of ["NIFTY weekly options, and Sensex's on the day its own weekly contract expires", "10 lots: 650 units of NIFTY, 250 of Sensex.", "Pause: ", "over 2", "under 0.6", "Trend: ", "0.3 or more", "Turn: target 100%.", "Trap: sold after 90 minutes",
    "Morning put: target 100%.", "stop 30% under", "sold by 15:01", "The dearest option at the signal costs ₹153.80 on NIFTY, ₹400.00 on Sensex", "0.9% of the index: so its stop loses about ₹3,000 a lot, before costs.", "at most 2 sessions left", "Last signal 13:00", "2 losing trades end the day", "One trade at a time", "open of the minute after the signal"]) ok(s.includes(w), `"${w}" in: ${s}`);
  const o = E.emberSentence(cfg({ sensex_expiry_on: false, turn_on: false, target_pct: 0, lots: 1, max_losing: 1, put_left: 1, dte_lot_mult: "0:2, 3:0" }));
  for (const w of ["Buys NIFTY weekly options every day", "1 lot: 65 units of NIFTY.", "0 × 2, 3 no trades", "Turn off.", "Morning put: no target.", "₹153.80 on NIFTY, and", "at most 1 session left", "1 losing trade ends the day"]) ok(o.includes(w), `"${w}" in: ${o}`);
  ok(!/undefined|null|NaN|Infinity/.test(s + o + E.emberSentence(cfg({ lot_size_n: 0, lot_size_s: 0, stop_pct: 0 })))); ok(!/Sensex|SENSEX/.test(o), o);
});
tc("TC-EMF-0409", "every setting but the units of a lot can be swept, DTE × lots by the axis that Timberwolf uses; a value is read or refused in words, and each example works", () => {
  eq(E.EMBER_AXES.map((a) => a.key), FIELDS.filter((f) => !["lot_size_n", "lot_size_s", "dte_lot_mult"].includes(f.k)).map((f) => `ember_${f.k}`));
  ok(E.EMBER_AXES.every((a) => a.strategies.length === 1 && a.strategies[0] === "EMC_V1" && a.label.startsWith("Ember: ") && a.hint));
  const ax = (k) => E.EMBER_AXES.find((a) => a.key === `ember_${k}`);
  eq([ax("trap_on").parse("off"), ax("last_signal").parse("12:00"), ax("quiet_in").parse("1.5")], [{ v: false }, { v: "12:00" }, { v: 1.5 }]);
  ok(ax("trap_on").parse("maybe").err && ax("last_signal").parse("noon").err && ax("quiet_in").parse("x").err);
  eq(E.EMBER_AXES.flatMap((a) => a.hint.split(",").map((x) => [a.key, a.parse(x).err])).filter(([, e]) => e), []);
  const c = cfg(); ax("quiet_in").apply(c, 1.5); eq([c.quiet_in, ax("quiet_in").fmt(1.5), ax("trap_on").fmt(false), ax("sensex_expiry_on").fmt(true)], [1.5, "qIn 1.5", "trap off", "Sensex on"]);
  const page = read("pages/backtest/SweepBuilder.jsx"); ok(page.includes("...EMBER_AXES") && !/key: "emc_/.test(page), "the older rules' sweeps would set what Edition F does not know");
  ok(/key: "tma2_dte_lots", label: "DTE × lots \(0 = skip\)", strategies: \[TMA2, "EMC_V1"/.test(page));
});

console.log("Results");
const T = (way, index, left, entry, exit, net) => ({ tradingsymbol: index === "NIFTY" ? "NIFTY26DEC26000CE" : "SENSEX26DEC84000CE", exit_price: 1, net_pnl: net, entry_ts: at(entry), exit_ts: at(exit),
  condition: `${way} · signal 10:00 · at the money · ${left ? `${left} session${left > 1 ? "s" : ""} left` : "expiry day"} | ${index === "NIFTY" ? "NIFTY" : "Sensex"} 1.00 → 2.00 = +1.00 pts` });
const TRADES = [T("Pause", "NIFTY", 0, "2025-12-30T10:00", "2025-12-30T11:00", 1000), T("Pause", "NIFTY", 1, "2025-12-31T10:00", "2025-12-31T11:00", -400), T("Trend", "SENSEX", 0, "2025-12-31T12:00", "2025-12-31T12:30", -300),
  T("Turn", "NIFTY", 2, "2026-01-01T10:00", "2026-01-01T12:00", 900), T("Trap", "NIFTY", 2, "2026-01-02T10:00", "2026-01-02T11:00", 0), T("Morning put", "SENSEX", 0, "2026-01-08T09:20", "2026-01-08T15:01", 500)];
const short = (rows) => rows.map((r) => [r.key, r.trades, r.wins, r.net, r.worst, r.dd]);
tc("TC-EMF-0410", "the way in, the index and the sessions left are read from the words the runner writes", () => {
  eq(PY.words.map((condition, i) => [E.emberWayOf({ condition }), E.emberLeftOf({ condition, dte: 99 }), i]), [["Pause", 0, 0], ["Trend", 0, 1], ["Turn", 1, 2], ["Trap", 2, 3], ["Morning put", 0, 4], ["Pause", 4, 5], ["Trend", 3, 6]]);
  eq(E.emberWayOf({ condition: "Weekend trade · signal 15:14" }), null); eq([E.emberLeftOf({ condition: "", dte: 2 }), E.emberLeftOf({})], [2, null]);
  eq(["NIFTY26DEC26000CE", "SENSEX26DEC84000CE", "SENSEX 2026-12-31 84000CE"].map((tradingsymbol) => E.emberIndexOf({ tradingsymbol })), ["NIFTY", "Sensex", "Sensex"]);
});
tc("TC-EMF-0411", "the four tables: by way in, by index, by sessions left, by year; trades, winners, net, worst trade and the deepest fall, each with a total line that is the whole run", () => {
  const all = ["All", 6, 3, 1700, -400, 700];
  eq(short(E.emberByWay(TRADES)), [["Pause", 2, 1, 600, -400, 400], ["Trend", 1, 0, -300, -300, 300], ["Turn", 1, 1, 900, 0, 0], ["Trap", 1, 0, 0, 0, 0], ["Morning put", 1, 1, 500, 0, 0], all]);
  eq(short(E.emberByIndex(TRADES)), [["NIFTY", 4, 2, 1500, -400, 400], ["Sensex", 2, 1, 200, -300, 300], all]);
  eq(short(E.emberByLeft(TRADES)), [["0 (expiry day)", 3, 2, 1200, -300, 300], ["1", 1, 0, -400, -400, 400], ["2", 2, 1, 900, 0, 0], all]);
  eq(short(E.emberByYear(TRADES)), [["2025", 3, 1, 300, -400, 700], ["2026", 3, 2, 1400, 0, 0], all]);
  eq([E.emberByWay([]), E.emberByYear(null)], [[], []]);
});
tc("TC-EMF-0412", "a trade counts in the year it was bought", () => {
  eq(short(E.emberByYear([T("Turn", "NIFTY", 2, "2025-12-31T15:00", "2026-01-01T09:20", 700)])).map((r) => r[0]), ["2025", "All"]);
});
tc("TC-EMF-0423", "the other tabs: Entry Conditions has a line for each way in, not one for each trade; Breakdown and Portfolio count the sessions left as the runner did, also where the server's own count is wrong; other strategies as before", () => {
  const served = TRADES.map((t) => ({ ...t, dte: 0 })), sphinx = [{ ...TRADES[0], condition: "Evening trade · signal 15:14 · at the money | Sensex 1.00 → 2.00 = +1.00 pts", dte: 3 }, { ...TRADES[1], condition: null, dte: undefined }];
  const tabs = (ts) => { const m = computeMetrics(ts); return [m.entryConditions.map((r) => [r.reason, r.trades]), m.dteBreakdown.map((r) => [r.name, r.trades])]; };
  eq(tabs(served), [[["Pause", 2], ["Trend", 1], ["Turn", 1], ["Trap", 1], ["Morning put", 1]], [["0DTE", 3], ["1DTE", 1], ["2DTE", 2]]]);
  eq(tabs(sphinx), [[["Evening trade · signal 15:14 · at the money", 1]], [["3DTE", 1], ["Unknown", 1]]]);
  const left = (ts) => composePortfolio([{ run: { run_id: "r", strategy_id: "EMC_V1", config: cfg(), summary: {} }, trades: ts }]).perStrat[0].events.map((e) => e.dte ?? null);
  eq([left(served), left(sphinx)], [[0, 1, 0, 2, 2, 0], [3, null]]);
});

console.log("Lots of two sizes");
const lotOf = (c, t, id = "EMC_V1", index = "NIFTY") => L.lotSizeOfTrade(t, c, L.lotSizeOf(c, id, index, t.expiry));
tc("TC-EMF-0413", "a lot is 65 units on NIFTY and 25 on Sensex; 0 = the contract's own: Sensex 20, and 25 from the expiry of 7 Jan 2027; every other strategy and the older Ember keep their one size", () => {
  const n = { tradingsymbol: "NIFTY26DEC26000CE", expiry: "2026-12-29" }, s = { tradingsymbol: "SENSEX26DEC84000CE", expiry: "2026-12-31" }, s2 = { ...s, expiry: "2027-01-07" };
  eq([n, s, s2].map((t) => lotOf(cfg(), t)), [65, 25, 25]); eq([n, s, s2].map((t) => lotOf(cfg({ lot_size_n: 0, lot_size_s: 0 }), t)), [65, 20, 25]); eq(lotOf(cfg({ lot_size_n: 75 }), n), 75);
  eq([lotOf(OLD, n), lotOf({ lot_size: 0 }, s, "SNX_V1", "SENSEX"), lotOf({ lot_size: 0 }, n, "BB_V3", "BANKNIFTY"), lotOf({ quantity: { lot_size: 50 } }, n, "SCALP_V1")], [65, 20, 30, 50]);
});
tc("TC-EMF-0414", "the net per base lot of a run with both sizes is the run's own net, and half of a day that traded twice the lots", () => {
  const t = (tradingsymbol, qty, net, i) => ({ tradingsymbol, qty, net_pnl: net, exit_price: 1, entry_ts: i, exit_ts: i + 1 }), run = [t("NIFTY26DEC26000CE", 650, 1000, 1), t("SENSEX26DEC84000CE", 250, 500, 2), t("SENSEX26DEC84000CE", 500, -600, 3)];
  const p = L.perBaseLotOf(run, cfg(), 65); eq([p.net, p.maxDD, p.scaledTrades, p.baseLots], [1200, 300, 1, 10]);
  const o = L.perBaseLotOf([t("NIFTY26DEC26000CE", 195, 900, 1), t("NIFTY26DEC26000CE", 390, -300, 2)], OLD, 65); eq([o.net, o.scaledTrades], [750, 1]);
});
tc("TC-EMF-0415", "the portfolio's report counts Ember's lots trade by trade: 10 to 10, and 10 to 20 with twice the lots on expiry days; a run of the older rules as before", () => {
  const run = (config, strategy_id = "EMC_V1") => ({ strategy_id, underlying: "NIFTY", config, summary: { qty_min: 250, qty_max: 650 }, date_from: "2026-01-01", date_to: "2026-12-31" });
  const t = (tradingsymbol, qty) => ({ tradingsymbol, qty }), lots = (r, ts) => { const z = reportSizingOf(r, ts); return [z.base_lots, z.lots_min, z.lots_max, z.mode]; };
  eq(lots(run(cfg()), [t("NIFTY26DEC26000CE", 650), t("SENSEX26DEC84000CE", 250)]), [10, 10, 10, "fixed"]);
  eq(lots(run(cfg()), [t("NIFTY26DEC26000CE", 650), t("SENSEX26DEC84000CE", 500)]), [10, 10, 20, "fixed"]);
  eq(lots({ ...run(OLD), summary: { qty_min: 195, qty_max: 195 } }, []), [3, 3, 3, "fixed"]);
});

tc("TC-EMF-0422", "Portfolio turns a run of 10 lots down to 2 and up to 25: units and charges of each trade are those of a real run, by NSE's rates on NIFTY and BSE's on Sensex", () => {
  const t = (ix, qty, charges) => ({ tradingsymbol: ix === "N" ? "NIFTY26DEC26000CE" : "SENSEX26DEC84000CE", qty, entry_ts: 1, exit_ts: 2, entry_price: 120.35, exit_price: 161.8, pnl: (161.8 - 120.35) * qty, charges, net_pnl: (161.8 - 120.35) * qty - charges });
  const run = { run_id: "r", strategy_id: "EMC_V1", config: cfg(), summary: {}, date_from: "2026-01-01", date_to: "2026-12-31" }, trades = [t("N", 650, PY.charges.N[0]), t("S", 250, PY.charges.S[0])];
  [[2, 1], [25, 2]].forEach(([lots, i]) => {
    const moved = applyFixedLots([{ run, trades }], { fixedLots: { EMC_V1: lots } }).entries[0].trades; eq(moved.map((x) => x.qty), [65 * lots, 25 * lots]);
    moved.forEach((x, k) => ok(Math.abs(x.charges - PY.charges[k ? "S" : "N"][i]) < 0.02, `${lots} lots: ${x.charges} against ${PY.charges[k ? "S" : "N"][i]}`));
  });
  ok(Math.abs(PY.charges.same[0] - PY.charges.same[1]) > 1, "the two exchanges do not charge the same");
});

console.log("Runs of the older rules");
tc("TC-EMF-0416", "a saved run of Edition E shows the chips it always showed", () => {
  eq(describeConfig(OLD), [["Signal", "5m spot EMA7/20 cross (candle close)"], ["Selection", "₹150–₹200, highest premium, weekly"], ["Trigger", "option 5m EMA7/20 intrabar"], ["Fill", "next 1m open"], ["Stop", "−31 pts"], ["Target", "+100 pts"], ["Spot-cross exit", "ON"],
    ["No arming", "09:30–11:00, no entries"], ["Arm delay", "0.0075% of EMA slow"], ["After TP", "re-arm same side"], ["Expiry day", "SL −18, no entries ≥13:15"], ["Entries", "one at a time, none ≥14:00, stop after 4 losers"], ["EOD", "15:15"], ["Lots", "3"]]);
  eq(describeConfig(OLDEST), [["Signal", "5m spot EMA9/21 cross (candle close)"], ["Direction", "CE"], ["Selection", "₹100–₹150, lowest premium, weekly"], ["Trigger", "option 5m EMA9/21 on option candle close (≥4 bars)"], ["Fill", "trigger 1m close"], ["Stop", "off"],
    ["Target", "off"], ["Trail", "15 pts below peak once +20"], ["Spot-cross exit", "OFF"], ["Gap crosses", "ignored"], ["Carry", "overnight · EOD exit on expiry day only"], ["Leg", "SELL + wing ≤₹5 (real only)"], ["Entries", "one at a time, none ≥14:30, ≤2/day"], ["EOD", "15:15"],
    ["Lots", "1"], ["Expiry", "skipped"], ["DTE lots", "0DTE×2 3DTE×0"]]);
});
tc("TC-EMF-0417", "and the line it always had in Queue and Compare Runs, compounding in front", () => {
  eq([OLD, OLDEST, { ...OLD, lot_comp_step_months: 3, lot_comp_add_lots: 1, lot_comp_max_lots: 10 }].map(paramLine),
    ["EMA7/20@5m · ₹150–200 · SL31 · TP100 · noArm09:30-11:00 · noEntryBlk · armD0.0075 · rearmTP · expSL18 · expCut13:15 · L≤4 · cut14:00 · 3L",
      "EMA9/21@5m · CE · ₹100–150 lo · optBar · fillC · SLoff · TPoff · TSL20/15 · noXover · noGapX · carry · SELL+wing≤5 · 2/d · minBars4 · noExp",
      "Compound +1L / 3mo ≤10L · from 3L · EMA7/20@5m · ₹150–200 · SL31 · TP100 · noArm09:30-11:00 · noEntryBlk · armD0.0075 · rearmTP · expSL18 · expCut13:15 · L≤4 · cut14:00 · 3L"]);
});
tc("TC-EMF-0418", "Compare Runs never holds a run of the older rules against one of Edition F, and names what differs between two of Edition F", () => {
  const run = (id, config) => ({ run_id: id, strategy_id: "EMC_V1", config }), runs = [run("old", OLD), run("new", cfg()), run("new2", cfg({ quiet_in: 2.5, dte_lot_mult: "0:2" }))];
  const groups = runs.map(E.runGroup); ok(groups[0] === "EMC_V1" && groups[1] === groups[2] && groups[1] !== groups[0], groups.join()); eq(E.runGroup({ strategy_id: "SNX_V1", config: SNX_DEFAULTS }), "SNX_V1");
  const m = R.runDiffs(runs.map((r) => ({ id: r.run_id, group: E.runGroup(r), config: r.config }))), say = (id) => [m.get(id).state, R.partsText(m.get(id).parts)];
  eq(say("old"), ["only", ""]); eq(say("new2"), ["differs", "Days to expiry lot mult: 0 2 · Quiet in 2.5"]);
  const src = read("pages/backtest/RunComparison.jsx"); ok(src.includes("group: runGroup(r)") && src.includes("keys.get(runGroup(r))") && !src.includes("keys.get(r.strategy_id)"), "the list and the side by side view use it");
});
tc("TC-EMF-0419", "what a browser kept of the old form never reaches the new one: a name of its own, and a kept form with foreign settings loads only what the new form knows", () => {
  W.localStorage.clear(); W.localStorage.setItem("scalp_backtest_emc_v1", JSON.stringify({ ed: "E", fast: 7, slow: 20, lots: 4, sl: 31, dteMult: "0:3" }));
  eq(F.loadEmberForm(), E.EMBER_DEFAULTS);
  F.saveEmberForm({ ...E.EMBER_DEFAULTS, lots: 4 }); const key = Object.keys(W.localStorage).filter((k) => k !== "scalp_backtest_emc_v1"); eq(key.length, 1);
  W.localStorage.setItem(key[0], JSON.stringify({ lots: 4, sel_prem_min: 150, edition: "E", quiet_in: 2.5 })); eq(F.loadEmberForm(), { ...E.EMBER_DEFAULTS, lots: 4, quiet_in: 2.5 });
  W.localStorage.setItem(key[0], "not json"); eq(F.loadEmberForm(), E.EMBER_DEFAULTS); W.localStorage.clear();
});
tc("TC-EMF-0420", "nothing of the old form is left on the page: no state, no field, no setting of the older rules is sent", () => {
  const page = read("pages/Backtest.jsx"); eq([...new Set([...page.matchAll(/\b(setEmc\w+|emcSaved|emcForm\w*|EMC_LS_KEY|loadEmcParams|emc(?:Fast|Slow|Sl|Tp|Lots|Dir|Leg)\b)/g)].map((m) => m[0]))], []);
});
tc("TC-EMF-0421", "the study's net and drawdown are nowhere in the page's Ember files: the repo is public", () => {
  for (const p of ["pages/backtest/emberConfig.js", "pages/backtest/EmberBacktest.jsx"]) ok(!/\b\d+(\.\d+)?\s*(L|lakh|Lakh|lakhs|Cr)\b/.test(read(p)), p);
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
