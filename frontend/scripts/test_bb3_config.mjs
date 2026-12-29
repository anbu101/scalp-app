// BB3_BACKTEST_20261226 — the settings table of BB_V3 "Beacon" (form, chips, sweeps, by-leg table). TC-BB3-0040…0045
// Run: node frontend/scripts/test_bb3_config.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
// beaconConfig.js imports the kit's formatters: both files go in as one module (neither has other imports)
const code = readFileSync(join(SRC, "components/kit/format.js"), "utf8") + "\n"
  + readFileSync(join(SRC, "pages/backtest/beaconConfig.js"), "utf8").split("\n").filter((l) => !l.startsWith("import ")).join("\n");
const V = await import(`data:text/javascript;base64,${Buffer.from(code).toString("base64")}`);
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };
const D = V.BB3_DEFAULTS, cfg = (o = {}) => V.bb3ConfigOf({ ...D, ...o });
const FIELDS = V.BB3_SECTIONS.flatMap((s) => s.fields);

tc("TC-BB3-0040", "every setting has exactly one field with a label; the defaults are a Beacon config and nothing else is", () => {
  eq(FIELDS.map((f) => f.k).sort(), Object.keys(D).sort());
  eq(FIELDS.filter((f) => !f.l).map((f) => f.k), []);
  ok(V.isBb3Config(cfg()) && !V.isBb3Config({ range_minutes: 15, entry_level: 0.618 }) && !V.isBb3Config(null));
});
tc("TC-BB3-0041", "a blank number is 0, on / off stay true / false, times stay text", () => {
  const c = cfg({ call_cap: "", put_on: "", weekend_on: 1, call_until: "14:30", call_rsi: "72" });
  eq([c.call_cap, c.put_on, c.weekend_on, c.call_until, c.call_rsi], [0, false, true, "14:30", 72]);
});
tc("TC-BB3-0042", "the chips of the study's L name the legs and the size only; a change shows up by its label, a hidden field does not", () => {
  eq(V.bb3Describe(cfg()), [["Legs", "calls on · puts on · weekend on"], ["Buys and timed sales", "next minute's open (as live)"], ["Slippage", "₹2.00 per fill"], ["Lots", "10"]]);
  const d = V.bb3Describe(cfg({ call_rsi: 75, put_on: false, put_rsi: 30 }));
  ok(d.some(([k, v]) => k === "RSI above" && v === "75") && !d.some(([k]) => k === "RSI under"), JSON.stringify(d));
  ok(d[0][1] === "calls on · puts off · weekend on");
});
tc("TC-BB3-0043", "the queue / compare line says 'L' for the study's settings and names what differs", () => {
  eq(V.bb3ParamSummary(cfg()), "L (study defaults)");
  eq(V.bb3ParamSummary(cfg({ put_until: "15:10", weekend_on: false })), "pUntil 15:10 · wkd off");
  eq(V.bb3ParamSummary(null), "—");
});
tc("TC-BB3-0044", "every setting but the lot size can be swept, and a sweep value is read or refused in words", () => {
  eq(V.BB3_AXES.length, FIELDS.length - 1);
  const ax = (k) => V.BB3_AXES.find((a) => a.key === `bb3_${k}`);
  eq(ax("call_on").parse("off"), { v: false });
  eq(ax("put_until").parse("12:00"), { v: "12:00" });
  eq(ax("call_cap").parse("700"), { v: 700 });
  ok(ax("call_cap").parse("x").err && ax("put_until").parse("noon").err && ax("call_on").parse("maybe").err);
  ok(V.BB3_AXES.every((a) => a.strategies.length === 1 && a.strategies[0] === "BB_V3" && a.label.startsWith("Beacon: ")));
  const c = {}; ax("weekend_cap").apply(c, 400); eq(c, { weekend_cap: 400 });
});
tc("TC-BB3-0045", "results by leg and by year: trades, won, net, worst trade and the deepest fall, with a total line", () => {
  const T = [
    { condition: "Call · signal 09:47 · 3 strikes in the money | BankNifty 1 → 2 = +1.00 pts", net_pnl: 1000, entry_ts: 1735700000, exit_ts: 1735700600 },
    { condition: "Call · signal 10:47 · 3 strikes in the money | x", net_pnl: -400, entry_ts: 1735703000, exit_ts: 1735703600 },
    { condition: "Put · signal 11:47 · 2 strikes in the money | x", net_pnl: -300, entry_ts: 1735706000, exit_ts: 1735706600 },
    { condition: "Weekend call · signal 15:20 · at the money | x", net_pnl: 500, entry_ts: 1767250000, exit_ts: 1767290000 },
    { condition: "something else", net_pnl: 99, entry_ts: 1, exit_ts: 2 },
  ];
  const legs = V.bb3ByLeg(T);
  eq(legs.map((r) => [r.key, r.trades, r.wins, r.net, r.worst, r.dd]),
    [["Calls", 2, 1, 600, -400, 400], ["Puts", 1, 0, -300, -300, 300], ["Weekend calls", 1, 1, 500, 0, 0], ["All", 4, 2, 800, -400, 700]]);
  eq(V.bb3ByYear(T).map((r) => [r.key, r.trades, r.net]), [["2025", 3, 300], ["2026", 1, 500], ["All", 4, 800]]);
  // ── BOUGHT_DAY_20261229 ── bought on 31 Dec 2025, sold on 1 Jan 2026: a trade of 2025
  const Y = [{ condition: "Weekend call · signal 15:20 · x", net_pnl: 700, entry_ts: 1767174300, exit_ts: 1767239160 }, { condition: "Call · signal 10:47 · x", net_pnl: -50, entry_ts: 1767260700, exit_ts: 1767262000 }];
  eq(V.bb3ByYear(Y).map((r) => [r.key, r.trades, r.net]), [["2025", 1, 700], ["2026", 1, -50], ["All", 2, 650]]);
  eq(V.bb3ByLeg([]), []);
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
