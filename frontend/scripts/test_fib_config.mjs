// FIB_V1_20261224 — the settings table of the Fibonacci breakout (form, chips, sweeps, points). TC-FIB-0036…0043
// Run: node frontend/scripts/test_fib_config.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const V = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "pages/backtest/fibConfig.js")).toString("base64")}`);
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };
const D = V.FIB_DEFAULTS, cfg = (o = {}) => V.fibConfigOf({ ...D, ...o });
const FIELDS = V.FIB_SECTIONS.flatMap((s) => s.fields);

tc("TC-FIB-0036", "every setting has exactly one field and every field explains itself; the lot size alone is the app's own (0)", () => {
  eq(FIELDS.map((f) => f.k).sort(), Object.keys(D).filter((k) => k !== "lot_size").sort());
  eq(D.lot_size, 0);
  eq(FIELDS.filter((f) => !f.l || (!f.t && !["lots", "skip_expiry_day"].includes(f.k))).map((f) => f.k), []);
});
tc("TC-FIB-0037", "a blank number is 0, a blank level is 'the stop', text stays text", () => {
  const c = cfg({ min_range_pts: "", target_from: "", entry_level: "0.764", skip_expiry_day: true, setup_by: "10:30" });
  eq([c.min_range_pts, c.target_from, c.entry_level, c.skip_expiry_day, c.setup_by], [0, null, 0.764, true, "10:30"]);
  eq(cfg({ target_from: "0.382" }).target_from, 0.382);
});
tc("TC-FIB-0038", "a rule button sets the rule and leaves candles, option and size alone; the button in use is found again", () => {
  for (const r of V.FIB_RULES) {
    const f = { ...D, range_minutes: 5, trigger_minutes: 1, strike_offset: -4, lots: 3, ...r.set };
    eq(V.fibRuleOf(f)?.id, r.id);
    eq([f.range_minutes, f.trigger_minutes, f.strike_offset, f.lots], [5, 1, -4, 3]);
  }
  eq(V.fibRuleOf({ ...D, entry_level: 0.7 }), null);
});
tc("TC-FIB-0039", "the sentence and the chips say what will run, for both sides", () => {
  const s = V.fibSentence(cfg());
  ok(s.includes("15-minute candle closes past 0.618 / 0.382") && s.includes("Stop: level 0.382 / 0.618.") && s.includes("2x the distance to the stop") && s.includes("buy ATM"), s);
  const t = V.fibSentence(cfg({ leg_action: "SELL", strike_offset: 2, stop_mode: "pct", target_mode: "level", target_level: 1.618, stop_trigger: "close" }));
  ok(t.includes("sell the other side, 2 strikes out of the money, hedge 4 strikes out") && t.includes("Stop: 0.2% of Nifty, on a 1-minute close.") && t.includes("Target: level 1.618 / -0.618."), t);
  const chips = Object.fromEntries(V.fibDescribe(cfg({ max_trades_per_day: 2, breakeven_r: 1, skip_expiry_day: true })));
  eq([chips["Trades a day"], chips["Stop to entry after (x risk)"], chips["Expiry day"], chips["Trail after (x risk)"]], ["2", "1", "Skip", undefined]);
});
tc("TC-FIB-0040", "two different settings never read the same in the queue and in Compare Runs", () => {
  const other = { range_rule: "first", range_mode: "rolling", entry_cross: "state", entry_reject: "off", direction: "UP", stop_mode: "pct", stop_trigger: "close", target_mode: "level", leg_action: "SELL",
    strike_by: "premium", hedge_mode: "none", exit_fill: "worst", setup_by: "10:00", entry_from: "10:00", entry_until: "14:00", eod_square_off: "15:00", skip_expiry_day: true, target_from: 0.236 };
  const base = V.fibParamSummary(cfg());
  for (const f of FIELDS.filter((x) => !x.noSweep)) {
    const need = {}; if (f.also) f.also(need);
    if (f.k === "trail_gap_r") need.trail_start_r = 1;
    const a = cfg({ ...need }), b = cfg({ ...need, [f.k]: other[f.k] ?? Number(D[f.k]) + 1 });
    ok(V.fibParamSummary(a) !== V.fibParamSummary(b), `${f.k}: "${V.fibParamSummary(a)}"`);
  }
  eq(base, "15m/15m · ent 0.618 · SL 0.382 · 2x · ATM");
});
tc("TC-FIB-0041", "every setting can be swept with its own examples, and the swept value is the one that counts", () => {
  eq(V.FIB_AXES.length, FIELDS.filter((f) => !f.noSweep).length);
  for (const a of V.FIB_AXES) {
    const f = FIELDS.find((x) => `fib_${x.k}` === a.key), seen = new Set();
    ok(a.hint, `${a.key} has no example`);
    for (const tok of a.hint.split(",")) {
      const { v, err } = a.parse(tok);
      ok(!err, `${a.key}: ${err}`);
      const c = cfg(); a.apply(c, v);
      eq(c[f.k], v); ok(!f.show || f.k === "trail_gap_r" || f.show(c), `${a.key} is swept but not used`);
      seen.add(a.fmt(v));
    }
    eq(seen.size, a.hint.split(",").length);
  }
  const by = (k) => V.FIB_AXES.find((a) => a.key === k);
  ok(by("fib_stop_level").parse("abc").err && by("fib_stop_mode").parse("sideways").err && by("fib_entry_until").parse("2pm").err && by("fib_lots").parse("").err);
});
tc("TC-FIB-0042", "Nifty points by year from the trades: points, wins and rupees, with a total; other strategies give none", () => {
  const T = (iso, pts, net) => ({ entry_ts: Date.parse(iso) / 1000, net_pnl: net, condition: `Cross up | Nifty 24000.00 → 24010.00 = ${pts} pts · hedge 23800PE 9.10 → 8.05` });
  const rows = V.fibPointsByYear([T("2025-12-31T09:45:00+05:30", "+23.35", 500), T("2026-01-01T09:20:00+05:30", "-10.00", -900), T("2026-02-01T10:00:00+05:30", "+0.00", -60)]);
  eq(rows.map((r) => [r.year, r.trades, r.wins, r.points, r.net]), [["2025", 1, 1, 23.35, 500], ["2026", 2, 0, -10, -960], ["All", 3, 1, 13.350000000000001, -460]]);
  eq(V.fibPointsByYear([{ entry_ts: 1, condition: "COND1" }, { entry_ts: 1 }]), []);
});
tc("TC-FIB-0043", "only this strategy's settings are read as a Fibonacci run", () => {
  ok(V.isFibConfig(cfg())); ok(!V.isFibConfig(null) && !V.isFibConfig({ orb_minutes: 15, timeframe_minutes: 5 }) && !V.isFibConfig({ st_len: 10, st_mult: 2 }));
});
console.log(`\n${fail ? `${fail} FAILED` : "ALL PASS"} (${pass} checks)`);
process.exit(fail ? 1 : 0);
