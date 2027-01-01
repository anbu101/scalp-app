// SNX_V1_20261228 — the settings table of SNX_V1 "Sphinx" (form, chips, sweeps, tables by kind of trade and by year) and what a Sensex lot is. TC-SPHUI-0020…0029
// SNX_WEEKEND_20261229 — the weekend trade, the yesterday rule, a config stored before them. TC-SPHUI-0084…0087
// SNX_LOT25_20270101 — the field "Units per lot", 25 at first; a run stored before it keeps its 20. TC-SPHUI-0113…0117
// Run: node frontend/scripts/test_snx_config.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src"), REPO = join(SRC, "..", "..");
const read = (p) => readFileSync(join(SRC, p), "utf8"), load = (code) => import(`data:text/javascript;base64,${Buffer.from(code).toString("base64")}`);
// sphinxConfig.js imports the kit's formatters: both files go in as one module (neither has other imports)
const V = await load(`${read("components/kit/format.js")}\n${read("pages/backtest/sphinxConfig.js").split("\n").filter((l) => !l.startsWith("import ")).join("\n")}`);
const B = await load(`${read("components/kit/format.js")}\n${read("pages/backtest/beaconConfig.js").split("\n").filter((l) => !l.startsWith("import ")).join("\n")}`);
const R = await load(read("pages/backtest/runDiff.js"));
const L = await load(read("pages/backtest/lotCompounding.js"));
let pass = 0, fail = 0;
const waits = [], good = (id, name) => { pass++; console.log(`  ✓ ${id} ${name}`); }, bad = (id, name, e) => { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); };
const tc = (id, name, fn) => { try { const r = fn(); if (r?.then) waits.push(r.then(() => good(id, name), (e) => bad(id, name, e))); else good(id, name); } catch (e) { bad(id, name, e); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };
const D = V.SNX_DEFAULTS, cfg = (o = {}) => V.snxConfigOf({ ...D, ...o });
const FIELDS = V.SNX_SECTIONS.flatMap((s) => s.fields);

tc("TC-SPHUI-0020", "every setting has exactly one field with a label; the defaults are a Sphinx config and nothing else is, Beacon's neither", () => {
  eq(FIELDS.map((f) => f.k).sort(), Object.keys(D).sort());
  eq(FIELDS.filter((f) => !f.l).map((f) => f.k), []);
  ok(V.isSnxConfig(cfg()) && !V.isSnxConfig(B.BB3_DEFAULTS) && !B.isBb3Config(cfg()) && !V.isSnxConfig({ range_minutes: 15 }) && !V.isSnxConfig(null));
});
tc("TC-SPHUI-0021", "the form starts with the rules both engines use: every key and value of FLAT_DEFAULTS in sphinx_core.py, plus the slippage; only the units of a lot are its own: 25, where the app takes the contract's", () => {
  const py = readFileSync(join(REPO, "backend/app/engine/snx_v1/sphinx_core.py"), "utf8"), body = /FLAT_DEFAULTS: dict = \{([\s\S]*?)\n\}/.exec(py)[1];
  const core = Object.fromEntries([...body.matchAll(/"(\w+)": ("[^"]*"|True|False|[\d.]+)/g)].map(([, k, v]) => [k, v === "True" ? true : v === "False" ? false : v.startsWith('"') ? v.slice(1, -1) : Number(v)]));
  ok(Object.keys(core).length >= 36, `read ${Object.keys(core).length} settings`);
  const sorted = (o) => Object.fromEntries(Object.entries(o).sort(([a], [b]) => (a < b ? -1 : 1)));
  eq(core.lot_size, 0);
  eq(sorted(cfg()), sorted({ ...core, lot_size: 25, slippage_pct: 0.0025, fill_moment: "open" }));   // ── BOUGHT_DAY_20261229 ── the fill setting of LIVE_FILL_20261229 is known to these tests too
});
tc("TC-SPHUI-0022", "a blank number is 0, on / off stay true / false, times stay text", () => {
  const c = cfg({ morning_target_pct: "", break_on: "", evening_on: 1, morning_until: "12:30", rsi_high: "72" });
  eq([c.morning_target_pct, c.break_on, c.evening_on, c.morning_until, c.rsi_high], [0, false, true, "12:30", 72]);
});
tc("TC-SPHUI-0023", "the chips of the study's rules name the four trades and the size only; a change shows up by its label, a hidden field does not", () => {
  eq(V.snxDescribe(cfg()), [["Trades", "weekend on · evening on · morning on · range break on"], ["Buys and timed sales", "next minute's open (as live)"], ["Slippage", "0.0025% of Sensex per fill"], ["Lots", "10 × 25 units = 250"]]);
  const d = V.snxDescribe(cfg({ break_gauge: 1.5, morning_on: false, morning_stop_pct: 20, evening_price_check: false }));
  ok(d.some(([k, v]) => k === "Gauge at least" && v === "1.5") && d.some(([k, v]) => k === "Price check" && v === "Off") && !d.some(([k]) => k === "Stop % under the buy"), JSON.stringify(d));
  eq(d[0][1], "weekend on · evening on · morning off · range break on");
});
tc("TC-SPHUI-0024", "the queue / compare line says 'Edition 1' for the study's rules and names what differs", () => {
  eq(V.snxParamSummary(cfg()), "Edition 1 (study defaults)");
  eq(V.snxParamSummary(cfg({ break_until: "12:30", evening_on: false, lots: 5 })), "eve off · bUntil 12:30 · lots 5");
  eq(V.snxParamSummary(null), "—");
});
tc("TC-SPHUI-0025", "every setting but the lot size can be swept, and a sweep value is read or refused in words", () => {
  eq(V.SNX_AXES.length, FIELDS.length - 1);
  const ax = (k) => V.SNX_AXES.find((a) => a.key === `snx_${k}`);
  eq(ax("break_on").parse("off"), { v: false }); eq(ax("break_until").parse("12:00"), { v: "12:00" }); eq(ax("weekend_on").parse("off"), { v: false }); eq(ax("yesterday_max").parse("0"), { v: 0 }); eq(ax("break_gauge").parse("1.5"), { v: 1.5 });
  ok(ax("break_gauge").parse("x").err && ax("break_until").parse("noon").err && ax("break_on").parse("maybe").err);
  ok(V.SNX_AXES.every((a) => a.strategies.length === 1 && a.strategies[0] === "SNX_V1" && a.label.startsWith("Sphinx: ")));
  const all = V.SNX_AXES.flatMap((a) => a.hint.split(",").filter((x) => x.trim()).map((x) => [a.key, a.parse(x).err])).filter(([, e]) => e); eq(all, []);
  const c = {}; ax("morning_target_pct").apply(c, 100); eq([c, ax("morning_target_pct").fmt(100), ax("evening_on").fmt(false), ax("weekend_on").fmt(false), ax("yesterday_max").fmt(0), ax("yesterday_max").fmt(1.5)], [{ morning_target_pct: 100 }, "mTP 100", "eve off", "wkd off", "yday off", "yday 1.5"]);
});
tc("TC-SPHUI-0026", "the sentence under the form says each trade in words, that one is off, and no stop where there is none", () => {
  const s = V.snxSentence(cfg());
  for (const w of ["Weekend trade: when the next session is 2 or more days away (a weekend or a holiday), at 15:14, a call when the last finished hourly Sensex candle closed above its 50-candle average, a put when below; sold at 09:20 of the next session. No trade when the evening rule asks for the other side.", "Evening trade, on all other days: at 15:14", "until 12:00 a 3 to 6-minute", "Yesterday rule for the morning breakout and the range break: after a close more than 1.2 usual day ranges higher no puts, after one that much lower no calls.", "at 15:14 Sensex, NIFTY and BankNifty have all moved the same way", "sold at 09:16 of the next session", "stop 12%, target 100%, out by 15:01", "stop 25%, out by 15:11", "One trade at a time. Each buys 10 lots of 25 units = 250 units."]) ok(s.includes(w), `lacks "${w}": ${s}`);
  const o = V.snxSentence(cfg({ weekend_on: false, evening_on: false, break_stop_pct: 0, morning_on: false }));
  ok(o.startsWith("Weekend trade off. Evening trade off. Morning breakout off. Range break: ") && o.includes("no stop, out by 15:11") && o.includes("Yesterday rule"), o);
  ok(V.snxSentence(cfg({ weekend_on: false })).includes("Evening trade: at 15:14") && !V.snxSentence(cfg({ yesterday_max: 0 })).includes("Yesterday") && !V.snxSentence(cfg({ morning_on: false, break_on: false })).includes("Yesterday"));
});
tc("TC-SPHUI-0027", "results by kind of trade and by year: trades, won, net, worst trade and the deepest fall, with a total line", () => {
  const T = [
    { condition: "Morning breakout · signal 09:47 · 3 strikes in the money | Sensex 1 → 2 = +1.00 pts", net_pnl: 1000, entry_ts: 1735700000, exit_ts: 1735700600 },
    { condition: "Morning breakout · signal 10:47 · 3 strikes in the money | x", net_pnl: -400, entry_ts: 1735703000, exit_ts: 1735703600 },
    { condition: "Range break · signal 11:47 · gauge +1.50 · 2 strikes in the money | x", net_pnl: -300, entry_ts: 1735706000, exit_ts: 1735706600 },
    { condition: "Evening trade · signal 15:14 · at the money | x", net_pnl: 500, entry_ts: 1767250000, exit_ts: 1767290000 },
    { condition: "Weekend trade · signal 15:14 · 3 days to the next session · 2 strikes in the money | x", net_pnl: 900, entry_ts: 1767350000, exit_ts: 1767590000 },
    { condition: "something else", net_pnl: 99, entry_ts: 1, exit_ts: 2 },
  ];
  eq(V.snxByLeg(T).map((r) => [r.key, r.trades, r.wins, r.net, r.worst, r.dd]),
    [["Weekend trades", 1, 1, 900, 0, 0], ["Evening trades", 1, 1, 500, 0, 0], ["Morning breakouts", 2, 1, 600, -400, 400], ["Range breaks", 1, 0, -300, -300, 300], ["All", 5, 3, 1700, -400, 700]]);
  eq(V.snxByYear(T).map((r) => [r.key, r.trades, r.net]), [["2025", 3, 300], ["2026", 2, 1400], ["All", 5, 1700]]);
  // ── BOUGHT_DAY_20261229 ── bought on 31 Dec 2025, sold on 1 Jan 2026: a trade of 2025
  const Y = [{ condition: "Evening trade · signal 15:14 · x", net_pnl: 700, entry_ts: 1767174300, exit_ts: 1767239160 }, { condition: "Evening trade · signal 15:14 · x", net_pnl: -50, entry_ts: 1767260700, exit_ts: 1767325560 }];
  eq(V.snxByYear(Y).map((r) => [r.key, r.trades, r.net]), [["2025", 1, 700], ["2026", 1, -50], ["All", 2, 650]]);
  eq(V.snxByLeg([]), []);
});
tc("TC-SPHUI-0028", "the kinds of trade are read from the words the runner writes", () => {
  const py = readFileSync(join(REPO, "backend/app/backtest/snx/backtest_snx_runner.py"), "utf8"), w = /LEG_WORDS = \{([^}]*)\}/.exec(py)[1];
  const words = [...w.matchAll(/"(\w+)": "([^"]+)"/g)].map(([, , v]) => v);
  eq(words.map((x) => V.snxLegOf({ condition: `${x} · signal 10:00 · at the money | x` })), ["Weekend trades", "Evening trades", "Morning breakouts", "Range breaks"]);
});
// ── SNX_WEEKEND_20261229 ── a run as it was stored before the weekend trade and the yesterday rule existed: neither key is in it
const OLD = () => { const c = cfg({ morning_until: "13:30", morning_target_pct: 75 }); for (const k of ["weekend_on", "weekend_cap_pct", "weekend_sell", "weekend_ema", "weekend_gap_days", "yesterday_max", "fill_moment"]) delete c[k]; c.lot_size = 0; return c; };
tc("TC-SPHUI-0084", "a run stored before the weekend trade is still a Sphinx run; chips, one-liner and sentence say weekend off and yesterday rule off, never 'undefined' and never 'on', and the stored config is not changed", () => {
  const c = OLD(), was = JSON.stringify(c), d = V.snxDescribe(c), line = V.snxParamSummary(c), s = V.snxSentence(c);
  ok(V.isSnxConfig(c));
  eq(d, [["Trades", "weekend off · evening on · morning on · range break on"], ["Last signal", "13:30"], ["Target % over the buy", "75"], ["Yesterday rule (x day range)", "off"], ["Buys and timed sales", "next minute's close (older runs)"], ["Slippage", "0.0025% of Sensex per fill"], ["Lots", "10 × 20 units, 25 from the contract of 7 January 2027"]]);
  eq(line, "wkd off · mUntil 13:30 · mTP 75 · yday off · fill close · 20 a lot, 25 from Jan 2027");
  ok(s.startsWith("Weekend trade off. Evening trade: at 15:14 ") && !s.includes("Yesterday"), s);
  ok(!/undefined|null|NaN/.test(JSON.stringify([d, line, s])), JSON.stringify([d, line, s])); eq(JSON.stringify(c), was);
});
tc("TC-SPHUI-0085", "Compare Runs holds such a run against a new one: weekend 'off' and yesterday 0, not 'not set'; it equals a run of today with both switched off", () => {
  const src = read("pages/backtest/RunComparison.jsx"); ok(src.includes("isSnxConfig(r.config) ? snxForCompare(r.config)"), "forDiff");
  const run = (id, config) => ({ id, group: "SNX_V1", config: V.snxForCompare(config) }), m = R.runDiffs([run("old", OLD()), run("new", cfg())]), t = R.partsText(m.get("old").parts);
  ok(t.includes("Weekend on off") && t.includes("Yesterday max 0") && !t.includes("Weekend on not set") && !t.includes("undefined"), t);
  const off = { weekend_on: false, yesterday_max: 0, fill_moment: "close", lot_size: 0, morning_until: "13:30", morning_target_pct: 75 }, k = R.differing([run("a", OLD()), run("b", cfg(off))]).keys.get("SNX_V1");
  eq(k.filter((x) => !x.startsWith("weekend_")), []);
});
tc("TC-SPHUI-0086", "'Read at' shows with the weekend or the evening trade on, the weekend fields only with the weekend trade, the yesterday rule with the morning breakout or the range break", () => {
  const shown = (o) => { const c = cfg(o); return FIELDS.filter((f) => !f.show || f.show(c)).map((f) => f.k); }, all = { weekend_on: false, evening_on: false, morning_on: false, break_on: false };
  eq([{}, { evening_on: false }, { weekend_on: false }, { weekend_on: false, evening_on: false }].map((o) => shown(o).includes("evening_read")), [true, true, true, false]);
  eq([{}, { morning_on: false }, { break_on: false }, { morning_on: false, break_on: false }].map((o) => shown(o).includes("yesterday_max")), [true, true, true, false]);
  eq(shown({ weekend_on: false }).filter((k) => k.startsWith("weekend_")), ["weekend_on"]);
  eq(shown({}).length, FIELDS.length); eq(shown(all).filter((k) => /_on$/.test(k)), ["weekend_on", "evening_on", "morning_on", "break_on"]);
  eq(V.SNX_SECTIONS.map((s) => s.title), ["Weekend trade", "Evening trade", "Morning breakout", "Range break", "Option, size and limits"]);
});
tc("TC-SPHUI-0087", "the form is kept under a new name, so nobody goes on with the old rules; the head of the page and its list of strategies name four kinds of trade", () => {
  const form = read("pages/backtest/SphinxBacktest.jsx"), page = read("pages/Backtest.jsx");
  ok(form.includes('LS_KEY = "scalp_backtest_snx_v3"') && !form.includes("backtest_snx_v1"));
  ok(page.includes("the weekend trade, sold ${snx.weekend_sell} in the next session") && page.includes('"all four trades are off"') && page.includes("Sensex weekend, evening, morning, break"));
});
tc("TC-SPHUI-0029", "which index a strategy's backtest is started with, and the units of a lot: Sensex 25 now, the others as they were", () => {
  eq(["SNX_V1", "BB_V3", "VET_V1", "EMC_V1", "SCALP_V1"].map(L.underlyingOf), ["SENSEX", "BANKNIFTY", "NIFTY", "NIFTY", "NIFTY"]);
  eq([L.lotSizeOf({ lot_size: 0 }, "SNX_V1"), L.lotSizeOf({}, undefined, "SENSEX"), L.lotSizeOf({ lot_size: 25 }, "SNX_V1", "SENSEX"), L.lotSizeOf({}, "BB_V3"), L.lotSizeOf({}, "VET_V1"), L.lotSizeOf({}, undefined, "RELIANCE")], [25, 25, 25, 30, 65, null]);
});
// ── SNX_LOT25_20270101 ── BEGIN (TD-437) Sensex has 25 units a lot from the contract of 7 January 2027 on, before it was 20
tc("TC-SPHUI-0113", "the form has a field 'Units per lot' right after 'Lots', at 25; an emptied field and 0 mean the lot each contract had", () => {
  const last = V.SNX_SECTIONS.at(-1).fields.map((f) => f.l), i = last.indexOf("Lots");
  eq([last[i + 1], D.lots, D.lot_size, cfg().lot_size, cfg({ lot_size: "" }).lot_size, cfg({ lot_size: "30" }).lot_size], ["Units per lot", 10, 25, 25, 0, 30]);
  const f = FIELDS.find((x) => x.k === "lot_size"); ok(!f.o && !f.time && !f.show && /25/.test(f.t) && /20/.test(f.t) && /7 January 2027/.test(f.t), JSON.stringify(f));
});
tc("TC-SPHUI-0114", "the size is said in words under the form and on a run's chips: 10 lots of 25 units = 250; 1 lot; another size; each contract's own lot", () => {
  const each = (o) => /Each buys [^.]*\./.exec(V.snxSentence(cfg(o)))?.[0], chip = (o) => V.snxDescribe(cfg(o)).find(([k]) => k === "Lots")[1];
  eq([{}, { lots: 1 }, { lots: 40, lot_size: 30 }, { lot_size: 0 }, { lots: 1, lot_size: 0 }].map(each), ["Each buys 10 lots of 25 units = 250 units.", "Each buys 1 lot of 25 units.", "Each buys 40 lots of 30 units = 1,200 units.",
    "Each buys 10 lots of 20 units, 25 from the contract of 7 January 2027.", "Each buys 1 lot of 20 units, 25 from the contract of 7 January 2027."]);
  eq([{}, { lots: 1 }, { lots: 40, lot_size: 30 }, { lot_size: 0 }].map(chip), ["10 × 25 units = 250", "1 × 25 units = 25", "40 × 30 units = 1,200", "10 × 20 units, 25 from the contract of 7 January 2027"]);
  ok(!V.snxDescribe(cfg({ lot_size: 30 })).some(([k]) => k === "Units per lot"), "the size is on one chip, not on two");
});
tc("TC-SPHUI-0115", "a run stored before 1 January 2027 keeps its 20: the one-liner and Compare Runs name it beside a run of today, which says nothing", () => {
  const was = cfg({ lot_size: 0 }), kept = JSON.stringify(was);
  eq([was, cfg(), cfg({ lot_size: 30, lots: 5 }), { ...was, lot_size: undefined }].map(V.snxParamSummary), ["Edition 1 (study defaults) · 20 a lot, 25 from Jan 2027", "Edition 1 (study defaults)", "lots 5 · 30 a lot", "Edition 1 (study defaults) · 20 a lot, 25 from Jan 2027"]);
  const run = (id, config) => ({ id, group: "SNX_V1", config: V.snxForCompare(config) }), m = R.runDiffs([run("old", was), run("new", cfg())]);
  eq([R.partsText(m.get("old").parts), R.partsText(m.get("new").parts)], ["Lot size 20, 25 from Jan 2027", "Lot size 25"]); eq(JSON.stringify(was), kept);
});
tc("TC-SPHUI-0116", "the units of a Sensex lot of a trade: the run's own size, else by the contract's expiry; lots per trade and 'Net / base lots' of a run over the change count 10 lots before and after it", () => {
  eq([["2026-12-31"], ["2027-01-07"], ["2027-06-24"], [undefined]].map(([e]) => L.lotSizeOf({ lot_size: 0 }, "SNX_V1", "SENSEX", e)), [20, 25, 25, 25]);
  eq([L.lotSizeOf({ lot_size: 25 }, "SNX_V1", "SENSEX", "2024-08-01"), L.lotSizeOf({}, "VET_V1", "NIFTY", "2027-02-02"), L.lotSizeOf({}, "BB_V3", undefined, "2027-02-02")], [25, 65, 30]);
  const T = [{ qty: 200, expiry: "2026-12-31", net_pnl: 1000, exit_price: 1, entry_ts: 1 }, { qty: 250, expiry: "2027-01-07", net_pnl: 1000, exit_price: 1, entry_ts: 2 }], c = { lots: 10, lot_size: 0 };
  const own = L.perBaseLotOf(T, c, (t) => L.lotSizeOf(c, "SNX_V1", "SENSEX", t.expiry)), as = (n) => L.perBaseLotOf(T.map((t) => ({ ...t, qty: 10 * n })), { lots: 10, lot_size: n }, n);
  eq([own.net, own.scaledTrades, as(25).net, as(25).scaledTrades], [2000, 0, 2000, 0]);
  const page = read("pages/Backtest.jsx"), cmp = read("pages/backtest/RunComparison.jsx");
  ok(page.includes("lotSizeOf(resultConfig, resultStrategy, resultConfig?.underlying, t.expiry)"), "Backtest.jsx: lots per trade"); ok(/perBaseLotOf\(trades, cfg0, \(t\) => lotSizeOf\(cfg0, [^)]*, t\.expiry\)\)/.test(cmp), "RunComparison.jsx: net per base lot");
});
tc("TC-SPHUI-0117", "a form kept from before starts at 25 units a lot and keeps its other fields; what is kept from now on is taken as it is, 0 too", async () => {
  const code = read("pages/backtest/SphinxBacktest.jsx"), a = code.indexOf("const LS_KEY"), b = code.indexOf("export function SphinxForm");
  const mod = await load(`const SNX_DEFAULTS = ${JSON.stringify(D)};\n${code.slice(a, b)}`);
  const box = {}; globalThis.localStorage = { getItem: (k) => box[k] ?? null, setItem: (k, v) => { box[k] = v; } };
  const from = (kept) => { for (const k of Object.keys(box)) delete box[k]; Object.assign(box, Object.fromEntries(Object.entries(kept).map(([k, v]) => [k, JSON.stringify(v)]))); return mod.loadSnxForm(); };
  const v2 = "scalp_backtest_snx_v2", v3 = "scalp_backtest_snx_v3", pick = (f) => [f.lot_size, f.lots, f.break_gauge, f.fill_moment];
  eq(pick(from({})), [25, 10, 1.25, "open"]);
  eq(pick(from({ [v2]: { ...D, lot_size: 0, lots: 3, break_gauge: 1.5 } })), [25, 3, 1.5, "open"]);
  eq(pick(from({ [v2]: { ...D, lot_size: 0, fill_moment: undefined } })), [25, 10, 1.25, "open"]);   // untouched and from before the fill setting: today's moment
  eq(pick(from({ [v2]: { lot_size: 50 } }))[0], 50);
  eq(pick(from({ [v2]: { ...D, lots: 3, lot_size: 0 }, [v3]: { ...D, lot_size: 0 } })), [0, 10, 1.25, "open"]);
  from({}); mod.saveSnxForm({ ...D, lot_size: 0 }); eq([Object.keys(box), mod.loadSnxForm().lot_size], [[v3], 0]);
});
// ── SNX_LOT25_20270101 ── END
await Promise.all(waits);
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
