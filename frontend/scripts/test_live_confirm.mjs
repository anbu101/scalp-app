// frontend/scripts/test_live_confirm.mjs — ── LIVE_CONFIRM_20261224 ── (TD-340) TC-LCONF-0001…0016, 0043, TC-EMF-0427, 0490…0495
// Which settings changes ask before real money is at risk, which of them need the new lots typed, and what the question
// says (components/liveConfirmRules.js). Plus: every place that can save a mode or lots goes through the question.
// Run: node frontend/scripts/test_live_confirm.mjs   (copies the pure modules to a temp dir and imports them)
import { mkdtempSync, mkdirSync, copyFileSync, writeFileSync, readFileSync, readdirSync, statSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const SRC = join(here, "..", "src");
const tmp = mkdtempSync(join(tmpdir(), "live_confirm_"));
mkdirSync(join(tmp, "components"));
mkdirSync(join(tmp, "pages", "backtest"), { recursive: true });
writeFileSync(join(tmp, "package.json"), '{"type":"module"}');
copyFileSync(join(SRC, "components", "liveConfirmRules.js"), join(tmp, "components", "liveConfirmRules.js"));
copyFileSync(join(SRC, "pages", "backtest", "lotCompounding.js"), join(tmp, "pages", "backtest", "lotCompounding.js"));
const R = await import(pathToFileURL(join(tmp, "components", "liveConfirmRules.js")).href);
rmSync(tmp, { recursive: true, force: true });

let pass = 0, fail = 0;
const J = JSON.stringify;
const tc = (id, name, fn) => {
  try { fn(); pass++; console.log(`  PASS  ${id} ${name}`); } catch (e) { fail++; console.log(`  FAIL  ${id} ${name}: ${e.message}`); }
};
const eq = (got, want, what) => { if (J(got) !== J(want)) throw new Error(`${what}: ${J(got)} ≠ ${J(want)}`); };
const ok = (c, m) => { if (!c) throw new Error(m); };

const vet = (mode, lots, extra = {}) => ({ trade_execution_mode: mode, quantity: { lots, lot_size: 65 }, dte_lot_mult: {}, ...extra });
const ic = (mode, lots, adj = lots) => ({ trade_execution_mode: mode, quantity: { lot_size: 65 },
  legs: [0, 1, 2, 3].map(() => ({ lots })), adjust: { L1: { lots: adj }, L2: { lots: adj } } });
const C = (id, a, b) => R.liveChange(id, a, b);
const text = (c) => c.lines.map((l) => `${l.label}: ${R.lineText(l, c)}`);

tc("TC-LCONF-0001", "PAPER → LIVE and OFF → LIVE ask, with one normal Confirm; so do PAPER → PAPER+LIVE and OFF → PAPER+LIVE", () => {
  for (const a of ["PAPER", "OFF"]) for (const b of ["LIVE", "PAPER_LIVE"]) {
    const c = C("VET_V1", vet(a, 1), vet(b, 1));
    ok(c && c.turnsLive && c.type === null, `${a} → ${b}: ${J(c)}`);
  }
  const c = C("VET_V1", vet("PAPER", 1), vet("LIVE", 1));
  eq([c.was, c.now], ["PAPER", "LIVE"], "mode");
  eq(text(c), ["Lots: 1 lot (65 quantity)"], "the size it will trade");
  eq(R.modeText("PAPER_LIVE"), "PAPER+LIVE", "mode word");
});

tc("TC-LCONF-0002", "Never asks: LIVE → PAPER / OFF, LIVE ↔ PAPER+LIVE, fewer lots, more lots while PAPER or OFF, another setting", () => {
  eq(C("VET_V1", vet("LIVE", 1), vet("PAPER", 50)), null, "LIVE → PAPER with more lots");
  eq(C("VET_V1", vet("LIVE", 1), vet("OFF", 1)), null, "LIVE → OFF");
  eq(C("VET_V1", vet("LIVE", 1), vet("PAPER_LIVE", 1)), null, "LIVE → PAPER+LIVE");
  eq(C("VET_V1", vet("PAPER_LIVE", 1), vet("LIVE", 1)), null, "PAPER+LIVE → LIVE");
  eq(C("VET_V1", vet("LIVE", 10), vet("LIVE", 3)), null, "fewer lots");
  eq(C("VET_V1", vet("PAPER", 1), vet("PAPER", 100)), null, "PAPER lots");
  eq(C("VET_V1", vet("OFF", 1), vet("OFF", 100)), null, "OFF lots");
  eq(C("VET_V1", vet("LIVE", 24), vet("LIVE", 24, { hedge_max_premium: 9, trend_len: 40 })), null, "another setting at 24 lots");
  eq(C("VET_V1", vet("LIVE", 2), vet("LIVE", 2, { paper_lots: { "quantity/lots": 90 } })), null, "paper twin size");
});

tc("TC-LCONF-0003", "More lots on a LIVE or PAPER+LIVE strategy asks and shows lots and quantity, 1 → 4 (65 → 260)", () => {
  for (const m of ["LIVE", "PAPER_LIVE"]) {
    const c = C("VET_V1", vet(m, 1), vet(m, 4));
    ok(c && !c.turnsLive && c.type === null, J(c));
    eq(text(c), ["Lots: 1 → 4 lots (65 → 260 quantity)"], "line");
  }
});

tc("TC-LCONF-0004", "Five times or more, or above 10 lots, needs the new number typed; below that it does not", () => {
  const t = (a, b) => C("VET_V1", vet("LIVE", a), vet("LIVE", b)).type;
  eq([t(1, 4), t(1, 5), t(2, 9), t(2, 10), t(9, 10), t(10, 11), t(10, 100), t(1, 10)], [null, 5, null, 10, null, 11, 100, 10], "typed number");
  eq(text(C("VET_V1", vet("LIVE", 10), vet("LIVE", 100))), ["Lots: 10 → 100 lots (650 → 6,500 quantity)"], "the 100-for-10 slip is spelled out");
});

tc("TC-LCONF-0005", "Turning LIVE on above 10 lots, or with a five-fold raise in the same save, needs the number typed", () => {
  const t = (a, b) => C("VET_V1", vet("PAPER", a), vet("LIVE", b)).type;
  eq([t(10, 10), t(12, 12), t(1, 5), t(1, 4), t(24, 10)], [null, 12, 5, null, null], "typed number");
  eq(text(C("VET_V1", vet("PAPER", 1), vet("LIVE", 10))), ["Lots: 1 → 10 lots (65 → 650 quantity)"], "raise shown");
});

tc("TC-LCONF-0006", "The days-to-expiry lots table counts: a bigger multiplier, a day no longer skipped, and the biggest day is shown when LIVE goes on", () => {
  const up = C("VET_V1", vet("LIVE", 4, { dte_lot_mult: { 4: 1 } }), vet("LIVE", 4, { dte_lot_mult: { 4: 1.5 } }));
  eq(text(up), ["4 sessions to expiry: 4 → 6 lots (260 → 390 quantity)"], "multiplier");
  const back = C("BRK_V1", vet("LIVE", 3, { dte_lot_mult: { 1: 0, 2: 0 } }), vet("LIVE", 3, { dte_lot_mult: { 2: 0 } }));
  eq(text(back), ["1 session to expiry: 0 → 3 lots (0 → 195 quantity)"], "skipped day traded again");
  eq(back.type, null, "3 lots on a day that was skipped is not a five-fold jump");
  eq(C("VET_V1", vet("LIVE", 4), vet("LIVE", 4, { dte_lot_mult: { 0: 0 } })), null, "a day skipped from now on");
  const on = C("VET_V1", vet("PAPER", 10, { dte_lot_mult: { 0: 0, 4: 1.5 } }), vet("LIVE", 10, { dte_lot_mult: { 0: 0, 4: 1.5 } }));
  eq([text(on), on.type, on.highest], [["Lots: 10 lots (650 quantity)", "4 sessions to expiry: 15 lots (975 quantity)"], 15, true], "LIVE on");
  const both = C("ORB_V1", { trade_execution_mode: "LIVE", lots: 1, dte_lot_mult: { 0: 0, 2: 2 } }, { trade_execution_mode: "LIVE", lots: 2, dte_lot_mult: { 0: 0, 2: 2 } });
  eq(text(both), ["Lots: 1 → 2 lots (65 → 130 quantity)", "2 sessions to expiry: 2 → 4 lots (130 → 260 quantity)"], "base and scaled day");
});

tc("TC-LCONF-0007", "Scaled days are rounded as the engine rounds them (half to even, at least 1): 5 × 0.5 = 2, 3 × 0.5 = 2, 1 × 0.1 = 1", () => {
  eq([R.dayLots(5, 0.5), R.dayLots(3, 0.5), R.dayLots(1, 0.1), R.dayLots(7, 0), R.dayLots(7, undefined)], [2, 2, 1, 0, 7], "day lots");
});

tc("TC-LCONF-0008", "Tigris: Expiry-Day Lots 0 means the normal lots, so 5 → 0 at 10 lots is a raise and 0 → 0 is not", () => {
  const t = (lots, x) => ({ trade_execution_mode: "LIVE", lots, expiry_lots: x });
  eq(text(C("TSG_V1", t(10, 5), t(10, 0))), ["Expiry day: 5 → 10 lots (325 → 650 quantity)"], "expiry day follows the lots");
  eq(C("TSG_V2", t(10, 0), t(10, 0)), null, "unchanged");
  eq(C("TSG_V2", { trade_execution_mode: "LIVE", lots: 10 }, t(10, 0)), null, "an old file without the key");
  eq(text(C("TSG_V2", t(2, 0), t(4, 0))), ["Lots: 2 → 4 lots (130 → 260 quantity)"], "the expiry day is not repeated when it follows the lots");
});

tc("TC-LCONF-0009", "A condor or spread whose legs all change alike shows one line; one leg changed on its own is named", () => {
  eq(text(C("IC_V2", ic("LIVE", 1), ic("LIVE", 3))), ["Lots, each leg: 1 → 3 lots (65 → 195 quantity)"], "all legs");
  eq(text(C("IC_V4", ic("LIVE", 3), ic("LIVE", 3, 4))), ["Adjustment buy L1, Adjustment buy L2: 3 → 4 lots (195 → 260 quantity)"], "adjustments");
  const tma = (a, b) => ({ trade_execution_mode: "LIVE", s1: { main: { lots: a }, hedge: { lots: b } } });
  eq(text(C("TMA_V2", tma(1, 1), tma(1, 2))), ["Hedge leg: 1 → 2 lots (65 → 130 quantity)"], "hedge only");
  const on = C("IC_V2", ic("OFF", 24), ic("LIVE", 24));
  eq([text(on), on.type], [["Lots, each leg: 24 lots (1,560 quantity)"], 24], "LIVE on at 24 lots");
});

tc("TC-LCONF-0010", "BANKNIFTY strategies use their own lot size (30); a lot size saved in the settings wins; a bigger lot size on a LIVE strategy asks like more lots", () => {
  eq(text(C("BB_V1", { trade_execution_mode: "LIVE", lots: 1 }, { trade_execution_mode: "LIVE", lots: 2 })), ["Lots: 1 → 2 lots (30 → 60 quantity)"], "BB");
  eq(text(C("VET_V1", vet("LIVE", 1, { quantity: { lots: 1, lot_size: 75 } }), vet("LIVE", 2, { quantity: { lots: 2, lot_size: 75 } }))),
    ["Lots: 1 → 2 lots (75 → 150 quantity)"], "saved lot size");
  const size = (lots, lot_size) => vet("LIVE", lots, { quantity: { lots, lot_size } });
  const slip = C("VET_V1", size(2, 65), size(2, 650));
  eq([text(slip), slip.type], [["Lots: 2 lots (130 → 1,300 quantity)"], 2], "a lot size of 650 typed for 65");
  eq(C("VET_V1", size(10, 65), size(8, 75)), null, "a bigger lot size with fewer lots, less quantity in all");
  eq(C("VET_V1", size(10, 75), size(10, 65)), null, "a smaller lot size");
});

tc("TC-LCONF-0043", "Sphinx: a lot is 25 Sensex units, on the question before LIVE and before more lots, also when Settings leaves the size to the contract", () => {   // ── SNX_LOT25_20270101 ──
  const snx = (mode, lots, o = {}) => ({ trade_execution_mode: mode, lots, lot_size: 0, ...o });
  eq(text(C("SNX_V1", snx("PAPER", 1), snx("LIVE", 1))), ["Lots: 1 lot (25 quantity)"], "LIVE goes on");
  eq(text(C("SNX_V1", snx("LIVE", 1), snx("LIVE", 2))), ["Lots: 1 → 2 lots (25 → 50 quantity)"], "more lots");
  eq(text(C("SNX_V1", { trade_execution_mode: "LIVE", lots: 1 }, { trade_execution_mode: "LIVE", lots: 3 })), ["Lots: 1 → 3 lots (25 → 75 quantity)"], "no size sent");
});

tc("TC-LCONF-0011", "What the form does not send counts as unchanged (the standard user's page and Setup send only lots and mode)", () => {
  eq(C("VET_V1", vet("LIVE", 3, { dte_lot_mult: { 0: 0, 3: 2 } }), { trade_execution_mode: "LIVE", quantity: { lots: 3 } }), null, "same lots");
  eq(C("VET_V1", vet("LIVE", 3), { trade_execution_mode: "LIVE" }), null, "no lots sent");
  // a standard user's settings come masked: legs as an object {"0": {lots}}
  const masked = { trade_execution_mode: "LIVE", legs: { 0: { lots: 1 }, 1: { lots: 1 }, 2: { lots: 1 }, 3: { lots: 1 } }, adjust: { L1: { lots: 1 }, L2: { lots: 1 } } };
  eq(text(C("IC_V2", masked, R.withLots("IC_V2", "LIVE", 2))), ["Lots, each leg: 1 → 2 lots (65 → 130 quantity)"], "masked legs, lots on every path");
  eq(C("IC_V2", masked, R.withLots("IC_V2", "LIVE", null)), null, "Setup with the lots left alone");
});

tc("TC-LCONF-0012", "The Fleet Support form's flat text values read the same way", () => {
  const a = { trade_execution_mode: "PAPER", "quantity.lots": "2", dte_lot_mult: '{"0": 0}' };
  const c = C("VET_V1", a, { ...a, trade_execution_mode: "LIVE", "quantity.lots": "20" });
  eq([text(c), c.type, c.turnsLive], [["Lots: 2 → 20 lots (130 → 1,300 quantity)"], 20, true], "text values");
  eq(text(C("VET_V1", { ...a, trade_execution_mode: "LIVE" }, { ...a, trade_execution_mode: "LIVE", dte_lot_mult: "0:0, 3:2" })),
    ["3 sessions to expiry: 2 → 4 lots (130 → 260 quantity)"], "a days table typed as pairs");
});

tc("TC-LCONF-0013", "Settings that could not be read: LIVE asks (the saved mode is not known), PAPER does not", () => {
  const c = C("VET_V1", null, vet("LIVE", 2));
  ok(c && c.turnsLive && c.was === "", J(c));
  eq(text(c), ["Lots: 2 lots (130 quantity)"], "line");
  eq(C("VET_V1", null, vet("PAPER", 2)), null, "PAPER");
});

tc("TC-LCONF-0014", "Lots that are not a whole number from 1 to 999 are refused before saving; 0 stays allowed where it means something; an odd value already saved is left alone", () => {
  const p = (id, a, b) => R.lotsProblem(id, a, b);
  eq(p("VET_V1", vet("PAPER", 1), vet("PAPER", 2.5)), "Lots must be a whole number.", "2.5");
  eq(p("VET_V1", vet("PAPER", 1), vet("PAPER", 0)), "Lots must be 1 or more.", "0");
  eq(p("TSG_V1", { lots: 10 }, { lots: -3 }), "Lots must be 1 or more.", "-3");
  eq(p("VET_V1", vet("PAPER", 1), vet("PAPER", 1000)), "Lots must be 999 or fewer.", "1000");
  eq(p("VET_V1", vet("PAPER", 1), vet("PAPER", "x")), "Lots must be a whole number.", "text");
  eq(p("TSG_V1", { lots: 10, expiry_lots: 5 }, { lots: 10, expiry_lots: 0 }), "", "expiry lots 0");
  eq(p("IC_V2", ic("LIVE", 3), { ...ic("LIVE", 3), legs: [3, 3, 0, 0].map((lots) => ({ lots })) }), "", "a leg switched off");
  eq(p("VET_V1", vet("PAPER", 0), vet("PAPER", 0)), "", "0 already saved");
  eq(p("VET_V1", { "quantity.lots": "2" }, { "quantity.lots": "4" }), "", "text values from the Support form");
});

tc("TC-LCONF-0015", "The lots fields it knows are exactly the server's (config/lots_whitelist.py), for every strategy on the Settings page", () => {
  const py = readFileSync(join(here, "..", "..", "backend", "app", "config", "lots_whitelist.py"), "utf8");
  const body = py.match(/LOTS_PATHS = \{([\s\S]*?)\n\}/)[1].replace(/#.*$/gm, "");
  const srv = {};
  for (const m of body.matchAll(/"([A-Z0-9_]+)":\s*\[([^\]]*)\]/g)) srv[m[1]] = [...m[2].matchAll(/"([^"]+)"/g)].map((x) => x[1]);
  ok(Object.keys(srv).length > 10, "server list not read");
  eq(Object.fromEntries(Object.keys(srv).sort().map((s) => [s, R.lotsPaths(s)])), Object.fromEntries(Object.keys(srv).sort().map((s) => [s, srv[s]])), "lots paths");
  const st = readFileSync(join(SRC, "pages", "Settings.jsx"), "utf8");
  const ids = (block) => [...st.match(new RegExp(`const ${block} = \\{([\\s\\S]*?)\\n  \\};`))[1].matchAll(/^\s{4}([A-Z0-9_]+):/gm)].map((m) => m[1]).sort();
  eq(ids("paperLotsBind"), ids("detailProps"), "every strategy with a Save button hands its form to the question");
  ok(ids("detailProps").every((s) => R.lotsPaths(s).length), "a strategy on the Settings page has no lots fields here");
});

tc("TC-LCONF-0016", "Every page that can save a mode or lots asks first, and no other file saves them", () => {
  const walk = (d) => readdirSync(d).flatMap((n) => { const p = join(d, n);
    return statSync(p).isDirectory() ? walk(p) : (/\.(jsx?|mjs)$/.test(n) ? [p] : []); });
  const uses = (re) => walk(SRC).filter((p) => !p.endsWith("/api.js") && re.test(readFileSync(p, "utf8"))).map((p) => p.slice(SRC.length + 1)).sort();
  eq(uses(/\bsaveStrategyConfig\(/), ["components/panel/closing.js", "pages/LotsOnlySettings.jsx", "pages/Settings.jsx"], "callers of saveStrategyConfig");
  // ── UI_ONE_LOOK_20261225 ── (TD-360) "Close it and turn off": the stored settings with the mode OFF, never LIVE and never other lots
  const closing = readFileSync(join(SRC, "components/panel/closing.js"), "utf8");
  eq(closing.match(/saveStrategyConfig\(.*?\}\)/g), ['saveStrategyConfig(id, { ...cfg, trade_execution_mode: "OFF" })'], "what the closing buttons save");
  ok(closing.includes("const cfg = await loadStrategySettings(id), r = await saveStrategyConfig("), "the closing buttons save what is stored now, with only the mode changed");
  eq(uses(/\bsetupStrategy\(/), ["pages/Setup.jsx"], "callers of setupStrategy");
  eq(uses(/["`][^"` ]*(save_config|setup\/strategy|\/strategies\/\$\{)/), [], "direct calls to the save routes");
  const before = (file, ask, save) => { const s = readFileSync(join(SRC, file), "utf8"); const a = s.indexOf(ask), b = s.indexOf(save, a);
    ok(a > 0 && b > a, `${file}: ${ask} must come before ${save}`); };
  // ── UI_SAY_IT_20261225 ── (TD-356) was askSave(primaryId, paperCfg) … activeProps.onSave(): one press can save several strategies now, each through saveOne
  before("pages/Settings.jsx", "await askSave(sid, form, account?.to)", "await detailProps[sid].onSave()");
  // nothing is sent before the yes, also not a picked account (review S1)
  before("pages/Settings.jsx", "await askSave(sid, form, account?.to)", "await saveAccount(sid,");
  before("pages/LotsOnlySettings.jsx", "await askSave(id,", "await saveAccount(id,");
  before("pages/LotsOnlySettings.jsx", "await askSave(id,", "await saveStrategyConfig(id, payload)");
  before("pages/Setup.jsx", "await askSave(row.id,", "await setupStrategy(row.id,");
  before("pages/FleetSupport.jsx", "await ask({ id: st.sid,", "onSave({");
});

// ── EMBER_F_20270101 ── (TD-438) Ember buys NIFTY options, and Sensex options on the day Sensex's own contract ends: two lot sizes, 0 = the contract's own
const emc = (mode, lots, extra = {}) => ({ edition: "F", trade_execution_mode: mode, lots, lot_size_n: 0, lot_size_s: 0, dte_lot_mult: {}, sensex_expiry_on: true, ...extra });
const E = (a, b) => C("EMC_V1", a, b);
tc("TC-EMF-0490", "Ember, LIVE on: the question shows both sizes it can trade, NIFTY's lots of 65 and Sensex's of 25", () => {
  const c = E(emc("PAPER", 10), emc("LIVE", 10));
  eq([text(c), c.turnsLive, c.type], [["Lots: 10 lots (650 quantity)", "Sensex on its expiry day: 10 lots (250 quantity)"], true, null], "10 lots");
  eq(text(E(emc("PAPER", 10), emc("LIVE", 10, { sensex_expiry_on: false }))), ["Lots: 10 lots (650 quantity)"], "Sensex switched off");
  eq(text(E(null, emc("LIVE", 2))), ["Lots: 2 lots (130 quantity)", "Sensex on its expiry day: 2 lots (50 quantity)"], "settings that could not be read");
});
tc("TC-EMF-0491", "Ember, LIVE: more lots ask with both sizes, fewer lots and the switches never do, not even Sensex's", () => {
  eq(text(E(emc("LIVE", 1), emc("LIVE", 2))), ["Lots: 1 → 2 lots (65 → 130 quantity)", "Sensex on its expiry day: 1 → 2 lots (25 → 50 quantity)"], "1 → 2");
  eq(E(emc("LIVE", 10), emc("LIVE", 5)), null, "fewer lots");
  eq(E(emc("LIVE", 10, { sensex_expiry_on: false }), emc("LIVE", 10)), null, "Sensex switched on: the same lots, another index");
  eq(E(emc("LIVE", 10, { trap_on: false }), emc("LIVE", 10, { trap_on: true })), null, "a way in switched on");
  eq(E(emc("LIVE", 1), emc("LIVE", 10)).type, 10, "a ten-fold jump is typed");
});
tc("TC-EMF-0492", "Ember, LIVE: a bigger lot size of either index asks like more lots; a smaller one, and 0 for the size it has anyway, do not", () => {
  eq(text(E(emc("LIVE", 2), emc("LIVE", 2, { lot_size_n: 75 }))), ["Lots: 2 lots (130 → 150 quantity)"], "NIFTY");
  const s = E(emc("LIVE", 2), emc("LIVE", 2, { lot_size_s: 250 }));
  eq([text(s), s.type], [["Sensex on its expiry day: 2 lots (50 → 500 quantity)"], 2], "250 typed for 25");
  for (const [a, b] of [[{}, { lot_size_n: 65, lot_size_s: 25 }], [{ lot_size_n: 65, lot_size_s: 25 }, {}], [{}, { lot_size_s: 20 }], [{ lot_size_n: 75 }, {}], [{}, { lot_size_s: 250, sensex_expiry_on: false }]])
    eq(E(emc("LIVE", 2, a), emc("LIVE", 2, b)), null, J([a, b]));
});
tc("TC-EMF-0493", "Ember: the lots of an expiry day count for Sensex's own day too, whichever way the days table is changed", () => {
  eq(text(E(emc("LIVE", 5), emc("LIVE", 5, { dte_lot_mult: { 0: 2 } }))), ["Expiry day: 5 → 10 lots (325 → 650 quantity)", "Sensex on its expiry day: 5 → 10 lots (125 → 250 quantity)"], "twice the lots");
  eq(text(E(emc("LIVE", 5, { dte_lot_mult: { 0: 0 } }), emc("LIVE", 5))), ["Expiry day: 0 → 5 lots (0 → 325 quantity)", "Sensex on its expiry day: 0 → 5 lots (0 → 125 quantity)"], "a day left out is traded again");
  eq(text(E(emc("PAPER", 5, { dte_lot_mult: { 0: 0 } }), emc("LIVE", 5, { dte_lot_mult: { 0: 0 } }))), ["Lots: 5 lots (325 quantity)"], "LIVE on with expiry days left out");
  eq(E(emc("LIVE", 5), emc("LIVE", 5, { dte_lot_mult: { 0: 0, 3: 0 } })), null, "days left out from now on");
});
tc("TC-EMF-0427", "Ember, LIVE: Sensex's expiry day switched on where expiry days trade more lots: that day traded NIFTY's normal lots until now, so the question comes", () => {
  const more = { dte_lot_mult: { 0: 3 } }, c = E(emc("LIVE", 4, { ...more, sensex_expiry_on: false }), emc("LIVE", 4, more));
  eq([text(c), c.turnsLive, c.type], [["Sensex on its expiry day: 4 → 12 lots (100 → 300 quantity)"], false, 12], "4 lots, times 3");
  eq(E(emc("LIVE", 4, { dte_lot_mult: { 0: 0 }, sensex_expiry_on: false }), emc("LIVE", 4, { dte_lot_mult: { 0: 0 } })), null, "a day of no lots");
  eq(E(emc("LIVE", 4, more), emc("LIVE", 4, { ...more, sensex_expiry_on: false })), null, "switched off");
});
tc("TC-EMF-0494", "Ember: an answer without the new settings (an older app, a standard user's page) asks as before, and says nothing of Sensex", () => {
  const old = (mode, lots) => ({ trade_execution_mode: mode, lots, dte_lot_mult: {} });
  eq([text(E(old("PAPER", 10), old("LIVE", 10))), text(E(old("LIVE", 1), old("LIVE", 2)))], [["Lots: 10 lots (650 quantity)"], ["Lots: 1 → 2 lots (65 → 130 quantity)"]]);
});
tc("TC-EMF-0495", "no other strategy's question has a line of Sensex or a size of its own", () => {
  for (const id of ["VET_V1", "SNX_V1", "ORB_V1", "BB_V3", "TMA_V2", "IC_V2"]) { const c = C(id, R.withLots(id, "PAPER", 1), R.withLots(id, "LIVE", 2)); ok(c.lines.length === 1 && !text(c).join().includes("Sensex"), `${id}: ${J(text(c))}`); }
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
