// SNX_V1_20261228 — the settings table of SNX_V1 "Sphinx" (form, chips, sweeps, tables by kind of trade and by year) and what a Sensex lot is. TC-SPHUI-0020…0029
// Run: node frontend/scripts/test_snx_config.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src"), REPO = join(SRC, "..", "..");
const read = (p) => readFileSync(join(SRC, p), "utf8"), load = (code) => import(`data:text/javascript;base64,${Buffer.from(code).toString("base64")}`);
// sphinxConfig.js imports the kit's formatters: both files go in as one module (neither has other imports)
const V = await load(`${read("components/kit/format.js")}\n${read("pages/backtest/sphinxConfig.js").split("\n").filter((l) => !l.startsWith("import ")).join("\n")}`);
const B = await load(`${read("components/kit/format.js")}\n${read("pages/backtest/beaconConfig.js").split("\n").filter((l) => !l.startsWith("import ")).join("\n")}`);
const L = await load(read("pages/backtest/lotCompounding.js"));
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };
const D = V.SNX_DEFAULTS, cfg = (o = {}) => V.snxConfigOf({ ...D, ...o });
const FIELDS = V.SNX_SECTIONS.flatMap((s) => s.fields);

tc("TC-SPHUI-0020", "every setting has exactly one field with a label; the defaults are a Sphinx config and nothing else is, Beacon's neither", () => {
  eq(FIELDS.map((f) => f.k).sort(), Object.keys(D).sort());
  eq(FIELDS.filter((f) => !f.l).map((f) => f.k), []);
  ok(V.isSnxConfig(cfg()) && !V.isSnxConfig(B.BB3_DEFAULTS) && !B.isBb3Config(cfg()) && !V.isSnxConfig({ range_minutes: 15 }) && !V.isSnxConfig(null));
});
tc("TC-SPHUI-0021", "the form starts with the rules both engines use: every key and value of FLAT_DEFAULTS in sphinx_core.py, plus the slippage", () => {
  const py = readFileSync(join(REPO, "backend/app/engine/snx_v1/sphinx_core.py"), "utf8"), body = /FLAT_DEFAULTS: dict = \{([\s\S]*?)\n\}/.exec(py)[1];
  const core = Object.fromEntries([...body.matchAll(/"(\w+)": ("[^"]*"|True|False|[\d.]+)/g)].map(([, k, v]) => [k, v === "True" ? true : v === "False" ? false : v.startsWith('"') ? v.slice(1, -1) : Number(v)]));
  ok(Object.keys(core).length >= 30, `read ${Object.keys(core).length} settings`);
  const sorted = (o) => Object.fromEntries(Object.entries(o).sort(([a], [b]) => (a < b ? -1 : 1)));
  eq(sorted(cfg()), sorted({ ...core, slippage_pct: 0.0025 }));
});
tc("TC-SPHUI-0022", "a blank number is 0, on / off stay true / false, times stay text", () => {
  const c = cfg({ morning_target_pct: "", break_on: "", evening_on: 1, morning_until: "12:30", rsi_high: "72" });
  eq([c.morning_target_pct, c.break_on, c.evening_on, c.morning_until, c.rsi_high], [0, false, true, "12:30", 72]);
});
tc("TC-SPHUI-0023", "the chips of the study's rules name the three trades and the size only; a change shows up by its label, a hidden field does not", () => {
  eq(V.snxDescribe(cfg()), [["Trades", "evening on · morning on · range break on"], ["Slippage", "0.0025% of Sensex per fill"], ["Lots", "10"]]);
  const d = V.snxDescribe(cfg({ break_gauge: 1.5, morning_on: false, morning_stop_pct: 20, evening_price_check: false }));
  ok(d.some(([k, v]) => k === "Gauge at least" && v === "1.5") && d.some(([k, v]) => k === "Price check" && v === "Off") && !d.some(([k]) => k === "Stop % under the buy"), JSON.stringify(d));
  eq(d[0][1], "evening on · morning off · range break on");
});
tc("TC-SPHUI-0024", "the queue / compare line says 'Edition 1' for the study's rules and names what differs", () => {
  eq(V.snxParamSummary(cfg()), "Edition 1 (study defaults)");
  eq(V.snxParamSummary(cfg({ break_until: "12:30", evening_on: false, lots: 5 })), "eve off · bUntil 12:30 · lots 5");
  eq(V.snxParamSummary(null), "—");
});
tc("TC-SPHUI-0025", "every setting but the lot size can be swept, and a sweep value is read or refused in words", () => {
  eq(V.SNX_AXES.length, FIELDS.length - 1);
  const ax = (k) => V.SNX_AXES.find((a) => a.key === `snx_${k}`);
  eq(ax("break_on").parse("off"), { v: false }); eq(ax("break_until").parse("12:00"), { v: "12:00" }); eq(ax("break_gauge").parse("1.5"), { v: 1.5 });
  ok(ax("break_gauge").parse("x").err && ax("break_until").parse("noon").err && ax("break_on").parse("maybe").err);
  ok(V.SNX_AXES.every((a) => a.strategies.length === 1 && a.strategies[0] === "SNX_V1" && a.label.startsWith("Sphinx: ")));
  const all = V.SNX_AXES.flatMap((a) => a.hint.split(",").filter((x) => x.trim()).map((x) => [a.key, a.parse(x).err])).filter(([, e]) => e); eq(all, []);
  const c = {}; ax("morning_target_pct").apply(c, 100); eq([c, ax("morning_target_pct").fmt(100), ax("evening_on").fmt(false)], [{ morning_target_pct: 100 }, "mTP 100", "eve off"]);
});
tc("TC-SPHUI-0026", "the sentence under the form says each trade in words, that one is off, and no stop where there is none", () => {
  const s = V.snxSentence(cfg());
  for (const w of ["at 15:14 Sensex, NIFTY and BankNifty have all moved the same way", "sold at 09:16 of the next session", "stop 12%, target 75%, out by 15:01", "stop 25%, out by 15:11", "One trade at a time."]) ok(s.includes(w), `lacks "${w}": ${s}`);
  const o = V.snxSentence(cfg({ evening_on: false, break_stop_pct: 0, morning_on: false }));
  ok(o.startsWith("Evening trade off. Morning breakout off. Range break: ") && o.includes("no stop, out by 15:11"), o);
});
tc("TC-SPHUI-0027", "results by kind of trade and by year: trades, won, net, worst trade and the deepest fall, with a total line", () => {
  const T = [
    { condition: "Morning breakout · signal 09:47 · 3 strikes in the money | Sensex 1 → 2 = +1.00 pts", net_pnl: 1000, entry_ts: 1735700000, exit_ts: 1735700600 },
    { condition: "Morning breakout · signal 10:47 · 3 strikes in the money | x", net_pnl: -400, entry_ts: 1735703000, exit_ts: 1735703600 },
    { condition: "Range break · signal 11:47 · gauge +1.50 · 2 strikes in the money | x", net_pnl: -300, entry_ts: 1735706000, exit_ts: 1735706600 },
    { condition: "Evening trade · signal 15:14 · at the money | x", net_pnl: 500, entry_ts: 1767250000, exit_ts: 1767290000 },
    { condition: "something else", net_pnl: 99, entry_ts: 1, exit_ts: 2 },
  ];
  eq(V.snxByLeg(T).map((r) => [r.key, r.trades, r.wins, r.net, r.worst, r.dd]),
    [["Evening trades", 1, 1, 500, 0, 0], ["Morning breakouts", 2, 1, 600, -400, 400], ["Range breaks", 1, 0, -300, -300, 300], ["All", 4, 2, 800, -400, 700]]);
  eq(V.snxByYear(T).map((r) => [r.key, r.trades, r.net]), [["2025", 3, 300], ["2026", 1, 500], ["All", 4, 800]]);
  eq(V.snxByLeg([]), []);
});
tc("TC-SPHUI-0028", "the kinds of trade are read from the words the runner writes", () => {
  const py = readFileSync(join(REPO, "backend/app/backtest/snx/backtest_snx_runner.py"), "utf8"), w = /LEG_WORDS = \{([^}]*)\}/.exec(py)[1];
  const words = [...w.matchAll(/"(\w+)": "([^"]+)"/g)].map(([, , v]) => v);
  eq(words.map((x) => V.snxLegOf({ condition: `${x} · signal 10:00 · at the money | x` })), ["Evening trades", "Morning breakouts", "Range breaks"]);
});
tc("TC-SPHUI-0029", "which index a strategy's backtest is started with, and the units of a lot: Sensex 20, the others as they were", () => {
  eq(["SNX_V1", "BB_V3", "VET_V1", "EMC_V1", "SCALP_V1"].map(L.underlyingOf), ["SENSEX", "BANKNIFTY", "NIFTY", "NIFTY", "NIFTY"]);
  eq([L.lotSizeOf({ lot_size: 0 }, "SNX_V1"), L.lotSizeOf({}, undefined, "SENSEX"), L.lotSizeOf({ lot_size: 25 }, "SNX_V1", "SENSEX"), L.lotSizeOf({}, "BB_V3"), L.lotSizeOf({}, "VET_V1"), L.lotSizeOf({}, undefined, "RELIANCE")], [20, 20, 25, 30, 65, null]);
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
