// frontend/scripts/test_ember_panel.mjs — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0460…0483, 0489, 0513, 0514 and 0517…0519: what the one panel says for new Ember (EMC_V1, Edition F).
//   node frontend/scripts/test_ember_panel.mjs
// The answers have the shape /api/emc_v1/state sends (panel_answers.mjs, made-up trades). The standard licence's copy is made by the app's own standard_view.py.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { clone, ts, NOW, LTP, EMC, EMC_OLD, EMBER_WAYS, ember, emberDay, emberSensex, row, std } from "./panel_answers.mjs";
const HERE = dirname(fileURLToPath(import.meta.url)), FRONT = join(HERE, ".."), SRC = join(FRONT, "src"), PANEL = join(SRC, "components/panel");
const { buildSync } = createRequire(join(FRONT, "package.json"))("esbuild");
const built = buildSync({ stdin: { contents: `export * from "./models"; export * as W from "./words";`, resolveDir: PANEL, loader: "js" }, bundle: true, write: false, format: "esm" });
const { modelOf, W } = await import(`data:text/javascript;base64,${Buffer.from(built.outputFiles[0].contents).toString("base64")}`);

let pass = 0, fail = 0;
const line = (ok, id, name, why) => { if (ok) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}  [${why}]`); } };
const eq = (id, name, got, want) => { const a = JSON.stringify(got), b = JSON.stringify(want); line(a === b, id, name, `got ${a}, want ${b}`); };
const at = (d, h, m) => ({ now: ts(d, h, m, 10) * 1000 });                       // the clock of the page
const ctx = (o) => ({ admin: true, name: "Ember", ltp: LTP, now: ts(13, 10, 42) * 1000, rows: [], mode: "PAPER", ...o });
const admin = (a, o) => modelOf("EMC_V1", clone(a), ctx(o)), user = (a, o) => modelOf("EMC_V1", std("EMC_V1", clone(a)), ctx({ admin: false, ...o }));
const say = (m) => m.notes.map((n) => `${n.tone}: ${n.title}${n.text ? ` ${n.text}` : ""}`), fact = (m, k) => (m.facts.find((f) => f[0] === k) || [])[1], detail = (m, k) => (m.details.find((f) => f[0] === k) || [])[1];
const cut = (v) => (v === null ? null : Math.round(v * 100) / 100), bar = (b) => [b.key, b.tone, cut(b.pct), b.zero === undefined ? b.left : b.start, b.end, b.note];
const OWN = "quiet: No order at the broker guards this trade. Only the app closes it, so keep the app running.", STOP = "quiet: Its stop is an order at Zerodha. The other ways out need the app, so keep it running.";
const here = { now: NOW };                                                         // Tuesday 17 November, 13:05

/* ── a trade ── */
{
  const m = admin(EMC, here);
  eq("TC-EMF-0460", "an open trade: P&L, name, lots, the option's stop, when it is sold, and what the day still allows",
    [m.pnl, m.kind, m.lots, m.qty, m.mode, m.book, m.legs.map((l) => [l.name, l.expiry, l.stopText, l.way]), fact(m, "In a trade since"), fact(m, "If the stop is hit"), fact(m, "Closed today, after charges"), say(m)],
    [1950, "Bought put", 2, 130, "LIVE", "LIVE", [["Bought 25,500 PE", "17 Nov", "82.60", 0]], "11:20", "−₹4,602", "−₹1,396",
      [STOP, "quiet: Trend, signal at 11:19. Sold when the averages cross back, when NIFTY closes at 25,594.70 or higher, at its stop, or at 15:01.", "quiet: 1 losing trade today: if this one loses too, nothing more is bought today."]]);
  const real = (guarded, book = "LIVE") => ({ ...clone(EMC), mode: book, position: { ...EMC.position, mode: book, guarded } }), order = (m) => say(m).filter((t) => /an order at|No order at/.test(t));
  eq("TC-EMF-0489", "the stop of a real trade is an order at Zerodha: an admin reads so; when there is none everybody reads it in amber; when the answer does not say it, and on paper, nothing is claimed",
    [order(admin(real(true), here)), order(user(real(true), here)), order(admin(real(false), here)), order(user(real(false), here)), order(admin(real(undefined), here)), order(admin(real(null, "PAPER"), here)), order(user(real(null, "PAPER"), here))],
    [[STOP], [], [OWN.replace("quiet", "amber")], [OWN.replace("quiet", "amber")], [], [], []]);
  const pos = (o) => ({ ...clone(EMC), mode: "PAPER", position: { ...EMC.position, mode: "PAPER", ...o }, day: { ...emberDay, entries: 1 }, trades: [] }), first = (o, more = {}) => say(admin({ ...pos(o), ...more }, here))[0];
  eq("TC-EMF-0461", "each way in says when its trade is sold: the reading, the averages, the index, the target, the latest time",
    [first({ leg: "pause", signal: "12:58", index_stop: 25594.7 }), first({ leg: "pause", side: "CE", symbol: "NIFTY26N1725400CE", signal: "09:55", index_stop: 25429.3 }), first({ leg: "turn", signal: "10:12", index_stop: null, tp: 236 }),
      first({ leg: "trap", signal: "09:43", index_in: 25450.4, index_stop: 25492.48, index_target: 25366.24, out_by: "11:15" }), first({ leg: "morning", signal: "09:19", index_stop: null, tp: 236 }), first({ leg: null })],
    ["quiet: Pause, signal at 12:58. Sold when puts are no longer the cheap side by 0.6 (now 0.71), when NIFTY closes at 25,594.70 or higher, at its stop, or at 15:01.",
      "quiet: Pause, signal at 09:55. Sold when calls are no longer the cheap side by 0.6 (now −0.71), when NIFTY closes at 25,429.30 or lower, at its stop, or at 15:01.",
      "quiet: Turn, signal at 10:12. Sold at its target, at its stop, or at 15:01.",
      "quiet: Trap, signal at 09:43. Sold when NIFTY closes at 25,366.24 or lower (far enough) or at 25,492.48 or higher (against it), at its stop, or at 11:15.",
      "quiet: Morning put, signal at 09:19. Sold at its target, at its stop, or at 15:01.", undefined]);
  const bars = (o, c = {}) => admin(pos(o), { ...here, ...c }).bars.map(bar), nifty = (v) => ({ ltp: { ...LTP, NIFTY50: v } });
  eq("TC-EMF-0462", "the bars: the option's price, and the index on its way to the mark against the trade; the live price goes before the one of the last look",
    [bars({}), bars({}, nifty(25563.15))[1], bars({}, nifty(25600))[1], bars({}, { ltp: {} })[1], bars({ index_now: null }, { ltp: {} })],
    [[["change", "good", 12.71, "Bought at 118.00, now 133.00", "+12.7%", "above the price paid"], ["index", "risk", 0, "NIFTY 25,492.70, 102 points to its mark", "Sold at 25,594.70", "0% of the way against the trade"]],
      ["index", "risk", 50, "NIFTY 25,563.15, 32 points to its mark", "Sold at 25,594.70", "50% of the way against the trade"], ["index", "risk", 100, "NIFTY 25,600.00, at its mark", "Sold at 25,594.70", "100% of the way against the trade"],
      ["index", "risk", 0, "NIFTY 25,492.70, 102 points to its mark", "Sold at 25,594.70", "0% of the way against the trade"], [["change", "good", 12.71, "Bought at 118.00, now 133.00", "+12.7%", "above the price paid"], ["index", "risk", 0, "NIFTY 25,492.70, 102 points to its mark", "Sold at 25,594.70", "0% of the way against the trade"]]]);
  const blind = (o) => { const d = pos({ index_now: null, mark: null, ...o }); d.spot = null; return admin(d, { ...here, ltp: {} }).bars.map(bar); };
  const trap = { leg: "trap", index_in: 25450, index_stop: 25500, index_target: 25350 };
  eq("TC-EMF-0463", "a Trap has two marks on one bar: against it on the left, far enough on the right; without a price the bar waits; Turn and Morning put have their target instead",
    [bars(trap, nifty(25400))[1], bars(trap, nifty(25475))[1], cut(admin(pos(trap), { ...here, ...nifty(25400) }).bars[1]?.from), cut(admin(pos(trap), { ...here, ...nifty(25475) }).bars[1]?.from), cut(admin(pos(trap), here).bars[1]?.zero), blind(trap), blind({})[1], bars({ leg: "turn", index_stop: null, tp: 236 })],
    [["index", "good", 33.33, "Against it at 25,500.00", "Far enough at 25,350.00", "NIFTY 25,400.00, 50% of the way with the trade"], ["index", "risk", 16.67, "Against it at 25,500.00", "Far enough at 25,350.00", "NIFTY 25,475.00, 50% of the way against the trade"],
      33.33, 16.67, 33.33, [["change", "good", null, "Bought at 118.00", "", "Waiting for a price"], ["index", "good", null, "Against it at 25,500.00", "Far enough at 25,350.00", "Waiting for a price"]],
      ["index", "risk", null, "NIFTY on its way to its mark", "Sold at 25,594.70", "Waiting for a price"], [["target", "good", 12.71, "Bought at 118.00, now 133.00", "Target 236.00", "13% of the way to the target"]]]);
  const over = { ...pos({ carried: true, out_by: "09:16" }), heartbeat_ts: ts(18, 9, 4, 58) }, next = { now: ts(18, 9, 5) * 1000 };
  eq("TC-EMF-0518", "a trade that could not be sold on its own day: an admin reads so in amber, and when it is sold; nothing else about its way in holds any more; a standard user sees since when it is open", [say(admin(over, next)), admin(over, next).bars.map((b) => b.key), say(user(over, next)), fact(user(over, next), "In a trade since")],
    [["amber: It could not be sold on the day it was bought. The app sells it at 09:16."], ["change"], [], fact(admin(over, next), "In a trade since")]);
  const s = { ...pos({ symbol: "SENSEX26N1983000PE", index: "S", entry: 410, mark: 430, sl: 287, index_in: 83010, index_now: 82900, index_stop: 83220.75, leg: "pause", signal: "09:55" }), index: emberSensex().index, heartbeat_ts: ts(19, 10, 4, 58) };
  eq("TC-EMF-0464", "a Sensex trade: its lots of 20 units and its marks in Sensex points, with the live Sensex", [admin(s, { now: ts(19, 10, 5) * 1000 }).lots, bar(admin(s, { now: ts(19, 10, 5) * 1000, ltp: { SENSEX: 83100, NIFTY50: 25000 } }).bars[1]), say(admin(s, { now: ts(19, 10, 5) * 1000 }))[0]],
    [2, ["index", "risk", 42.7, "Sensex 83,100.00, 121 points to its mark", "Sold at 83,220.75", "43% of the way against the trade"], "quiet: Pause, signal at 09:55. Sold when puts are no longer the cheap side by 0.6 (now 0.71), when Sensex closes at 83,220.75 or higher, at its stop, or at 15:01."]);
}
/* ── waiting ── */
{
  const w = (o, c) => admin(ember(o), c).waiting;
  eq("TC-EMF-0465", "waiting on a NIFTY day: what for, which contract and size, the two readings with their marks", [admin(ember()).waiting, say(admin(ember()))],
    ["Waiting on NIFTY for unusually cheap calls or puts, a trend the crowd bets against, a morning that turns or a rise that does not hold",
      ["quiet: Today NIFTY: 2 sessions to its expiry on 17 Nov, 10 lots of 65 units.", "quiet: At 10:41 calls are the cheap side, 1.24 (Pause needs more than 2), and the crowd leans to puts, 0.35 (Trend needs 0.3)."]]);
  const s = admin(emberSensex(), at(19, 9, 21));
  eq("TC-EMF-0466", "on the day Sensex's weekly contract ends: Sensex, why, and only the three ways in it has there", [s.waiting, say(s), detail(s, "Index today"), detail(admin(emberSensex({ signals: [{ leg: "morning", side: "PE", at: "09:19", taken: true }] }), at(19, 9, 21)), "Signals today")],
    ["Waiting on Sensex for the morning put, unusually cheap calls or puts or a trend the crowd bets against",
      ["quiet: Today Sensex instead of NIFTY: Sensex's weekly contract ends today. 10 lots of 20 units.", "quiet: At 09:20 puts are the cheap side, 0.42 (Pause needs more than 2), and the crowd leans to calls, 0.11 (Trend needs 0.3)."],
      "Sensex instead of NIFTY: Sensex's weekly contract ends today", "morning put at 09:19"]);
  const far = (o = {}) => ({ index: { key: "N", name: "NIFTY", why: null, expiry: "2026-11-24", left: 4 }, ...o });
  eq("TC-EMF-0467", "with more than two sessions left it buys calls only: no puts and no Trap in what it waits for; on expiry day the morning put stands first, until 09:35", [w(far()), w({ index: EMC.index }, at(17, 9, 30)), w({ index: EMC.index }, at(17, 9, 36)), say(admin(ember({ index: EMC.index, heartbeat_ts: ts(17, 9, 35, 58) }), at(17, 9, 36)))[0]],
    ["Waiting on NIFTY for unusually cheap calls, a rise the crowd bets against or a morning that turns", "Waiting on NIFTY for the morning put, unusually cheap calls or puts, a trend the crowd bets against, a morning that turns or a rise that does not hold",
      "Waiting on NIFTY for unusually cheap calls or puts, a trend the crowd bets against, a morning that turns or a rise that does not hold", "quiet: Today NIFTY: its contract ends today, 10 lots of 65 units."]);
  const ways = (o) => EMBER_WAYS.map((x) => ({ ...clone(x), ...(o[x.key] || {}) })), off = Object.fromEntries(EMBER_WAYS.map((x) => [x.key, { on: false }]));
  eq("TC-EMF-0468", "it does not wait for a way in that is off, has had its trades of the day, or is over by the clock; a side of Pause that was bought is left out",
    [w({ ways: ways({ pause: { on: false }, trap: { full: true } }) }), w({ ways: ways({ pause: { taken: { CE: 1, PE: 0 } } }) }, at(13, 12, 50)), w(far({ ways: ways({ pause: { taken: { CE: 1, PE: 0 } }, trend: { full: true }, turn: { on: false } }) })), w({ ways: ways(off) }),
      admin(emberSensex({ ways: ways({ ...off, turn: { today: false }, trap: { today: false } }) }), at(19, 9, 21)).waiting],
    ["Waiting on NIFTY for a trend the crowd bets against or a morning that turns", "Waiting on NIFTY for unusually cheap puts, a trend the crowd bets against or a rise that does not hold", "Done for today", "All five ways in are off in Settings", "All ways in that trade Sensex are off in Settings"]);
  const lost = (n, o = {}) => ember({ phase: n > 1 ? "NO_NEW_ENTRIES" : "WAITING", day: { ...emberDay, entries: n, losing: n }, ...o });
  eq("TC-EMF-0469", "two losing trades end the day: after the first it says so, after the second it is done", [say(admin(lost(1)))[2], admin(lost(2)).waiting, say(admin(lost(2))), admin(ember({ phase: "NO_NEW_ENTRIES" }), at(13, 13, 20)).waiting],
    ["quiet: 1 losing trade today: one more ends the day.", "Done for today: 2 losing trades", [], "No new trades after 13:00"]);
  const skip = ember({ size: { lots: 0, lot: 65, tag: "skip" }, phase: "REFUSED", refused: "DTE_SKIP: 2 sessions left, x 0" }), skip2 = ember({ size: { lots: 0, lot: 65, tag: "skip" } }), half = ember({ size: { lots: 5, lot: 65, tag: "scaled" } });
  eq("TC-EMF-0470", "a day that DTE × lots leaves out, and one with other lots", [admin(skip).waiting, say(admin(skip)), admin(skip2).waiting, detail(admin(skip2), "Size today"), user(skip).waiting, say(user(skip)), say(admin(half))[0], detail(admin(half), "Size today")],
    ["No trade today: Settings leave this day out", ["quiet: Today NIFTY: 2 sessions to its expiry on 17 Nov, the lots of such a day are 0 in Settings."], "No trade today: Settings leave this day out", "no trades: DTE × lots is 0 for this day", "Waiting for the next entry", [],
      "quiet: Today NIFTY: 2 sessions to its expiry on 17 Nov, 5 lots of 65 units (10 on other days).", "5 lots of 65 units by DTE × lots, 10 on other days"]);
  const gone = { ...ember().readings, quiet: null, loud: null, note: "no option prices of NIFTY since 10:12" }, half1 = { ...gone, quiet: 0.8, note: "the option prices cannot be read against the days before" };
  eq("TC-EMF-0471", "a minute without a reading: Pause and Trend say what they wait for, the others go on", [say(admin(ember({ readings: gone }))).slice(1), admin(ember({ readings: gone })).waiting, say(admin(ember({ readings: half1 }))).slice(1), detail(admin(ember({ readings: gone })), "Cheap side"), detail(admin(ember({ readings: gone })), "Crowd"), admin(ember({ readings: gone })).known],
    [["quiet: Pause and Trend have to wait: no option prices of NIFTY since 10:12."], admin(ember()).waiting, ["quiet: At 10:41 calls are the cheap side, 0.80 (Pause needs more than 2).", "quiet: Trend has to wait: the option prices cannot be read against the days before."], "no reading yet: no option prices of NIFTY since 10:12", "no reading yet", true]);
  const FEW = "NIFTY: the option prices of only 3 of its last 14 sessions are stored on this computer, Ember needs 9", few = (more = "") => ember({ phase: "REFUSED", refused: `EMC_NO_HISTORY: ${FEW}${more}`, readings: { ...gone, history: { N: 3, S: 0 }, note: FEW.slice(7) } });
  eq("TC-EMF-0514", "too few earlier sessions are stored: nothing is bought until they are there. An admin reads how many, in amber; while they are being read it is no call for help; a standard user reads that it is paused",
    [admin(few()).waiting, say(admin(few())), say(admin(few(" (they are being read)"))), detail(admin(few()), "Why no trades"), user(few()).waiting, say(user(few()))],
    ["Not ready yet: too few earlier sessions are stored", [`amber: No new trades yet. ${FEW}. It starts by itself when they are there.`], [`quiet: No new trades yet. ${FEW} (they are being read). It starts by itself when they are there.`], FEW, "No trades today", ["amber: Paused by a safety check: no new trades today."]]);
  const why = "no option prices of Sensex since 10:12: Ember buys nothing more today", stop = { phase: "REFUSED", refused: `DAY_REFUSED: ${why}`, heartbeat_ts: ts(19, 10, 29, 58) }, held = { ...clone(EMC), refused: "DAY_REFUSED: no Sensex prices since 13:01: Ember buys nothing more today, its open trade is still sold by its rules and at its own price" };
  eq("TC-EMF-0517", "a day the app has stopped says why, without the code of the log: before the first trade, after one, and while one is open",
    [admin(emberSensex(stop), at(19, 10, 30)).waiting, say(admin(emberSensex(stop), at(19, 10, 30))), admin(emberSensex({ ...stop, trades: [row("r-emc-9", "SENSEX26N1983000PE", 200, 410, 300, "SL", ts(19, 9, 56), ts(19, 10, 2), { trade_class: "pause", net_pnl: -22400, pnl_value: -22000 })] }), at(19, 10, 30)).waiting, say(admin(held, here))[0], detail(admin(held, here), "Why no trades"), say(user(held, here))],
    ["No trades today", ["amber: Paused by a safety check: no new trades today. No option prices of Sensex since 10:12: Ember buys nothing more today."], "No new trades today",
      "amber: Paused by a safety check: no new trades today. No Sensex prices since 13:01: Ember buys nothing more today. The open trade still closes by itself.", "no Sensex prices since 13:01: Ember buys nothing more today", []]);
  const u = (o) => admin(ember(o)), order = { action: "BUY", symbol: "NIFTY26N1725500PE", qty: 650, entry_ts: ts(13, 10, 40, 3), order: null };
  eq("TC-EMF-0472", "every other state in one line: before the open, reading its history, paused, orders without an answer, trades it cannot read, done, not running, off (and then nothing of today's index or readings)",
    [w({ phase: "PRE_OPEN", index: null, size: null, readings: null }), w({ phase: "BOOTING", ready: false }), w({ phase: "REFUSED", refused: "two books disagree" }), say(u({ phase: "REFUSED", refused: "two books disagree" }))[0], detail(u({ phase: "REFUSED", refused: "two books disagree" }), "Why no trades"), w({ unsettled: order }), say(u({ unsettled: order }))[0].slice(0, 62),
      detail(u({ unsettled: order }), "Order without an answer"), w({ phase: "NO_BOOK" }), w({ phase: "DONE" }), w({ running: false, phase: "OFFLINE" }), admin({ ok: true, running: false, strategy: "EMC_V1", mode: "OFF", phase: "OFFLINE", position: null, day: {}, trades: [] }, { mode: "OFF" }).waiting, say(admin(ember({ mode: "OFF" }), { mode: "OFF" }))],
    ["Waiting for the market to open", "Reading the price history of NIFTY and Sensex", "No trades today", "amber: Paused by a safety check: no new trades today. Two books disagree.", "two books disagree", "Waiting for Zerodha's answer to the order for 25,500 PE: nothing else is bought before that", "amber: Zerodha has not said how the buy order ended. The app a",
      "buy of 650 units of 25,500 PE, sent at 10:40:03, not in Zerodha's list yet", "The app cannot read its own trades yet", "Done for today", "Not running: the app is still starting, waits for the broker login, or the strategy is off", "Off: no new trades until you turn it on in Settings", []]);
}
/* ── the details ── */
{
  const m = admin(EMC, here), r = Object.fromEntries(m.details);
  eq("TC-EMF-0473", "the details: today's index, size and readings, each way in with its rule, the option, the limits and the day so far", m.details.map(([k]) => k),
    ["Index today", "Size today", "Cheap side", "Crowd", "Last half hour", "Pause", "Trend", "Turn", "Trap", "Morning put", "Option", "Limits", "NIFTY", "Signals today", "Last seen", "Trades today", "Ended today", "History", "Last check", "Edition"]);
  eq("TC-EMF-0474", "the day in words", [r["Index today"], r["Cheap side"], r.Crowd, r["Last half hour"], r.NIFTY, r["Signals today"], r["Last seen"], r["Trades today"], r["Ended today"], r.History],
    ["NIFTY: its weekly contract ends today", "puts, 0.71 at 13:04 (Pause needs more than 2 and sells under 0.6)", "leans to calls, 0.52 (Trend needs 0.3)", "59% of the money went into calls (Turn needs 68% on one side)", "25,492.70 at 13:05, usual day range 210.40",
      "trap, a put, at 09:59; trend, a put, at 11:19; not bought: turn, a call, at 12:02", "11:19 Trend, a put: signal; 12:02 Turn, a call: left out, a trade is open", "2: Trend 1, Trap 1; 1 at a loss, 2 end the day", "1 stop",
      "compared with the last 30 sessions of NIFTY and 28 of Sensex; 2 minutes without prices today"]);
  const has = { Pause: ["09:55", "13:00", "2", "60%", "0.6", "0.3", "15:01"], Trend: ["5-minute", "7", "20", "15 minutes", "0.3", "3 a day", "15:01"], Turn: ["10:00", "12:45", "68%", "20-minute high", "Target 100%", "15:01"],
    Trap: ["Puts only", "09:20", "11:30", "R1", "2 a day", "0.4", "0.2", "90 minutes"], "Morning put": ["09:19", "09:34", "calm day", "Target 100%", "15:01"], Option: ["10 strikes in the money", "0.9%", "₹3,000", "650", "200", "30%"], Limits: ["One trade at a time", "2 sessions", "13:00", "2 losing trades"] };
  eq("TC-EMF-0475", "each rule names its times and marks", Object.entries(has).flatMap(([k, l]) => l.filter((x) => !(r[k] || "").includes(x)).map((x) => `${k}: ${x}`)), []);
  const off = admin(emberSensex({ ways: emberSensex().ways.map((x) => (x.key === "pause" ? { ...x, on: false } : x)), switches: { ...ember().switches, pause: false } }), at(19, 9, 21)), n = admin(ember({ switches: { ...ember().switches, sensex: false } }));
  eq("TC-EMF-0476", "a way in that is off, or that Sensex does not have, says so; so does the switch for Sensex's expiry day", [detail(off, "Pause").slice(0, 16), detail(off, "Turn").slice(0, 14), detail(off, "Trap").slice(0, 14), detail(off, "Last half hour"), detail(n, "Index today")],
    ["Off in Settings.", "Not on Sensex.", "Not on Sensex.", undefined, "NIFTY: its weekly contract ends on 17 Nov, 2 sessions left; Sensex on its expiry day is off in Settings"]);
  const all = { SL: 1, TP: 1, READING: 2, XOVER: 1, INDEX_SL: 1, INDEX_TP: 1, TIME: 1, EOD: 1, KILL: 1, MANUAL: 1, STALE: 1, BROKER_FLAT: 1 };
  eq("TC-EMF-0477", "every reason a trade can end with has words", detail(admin({ ...EMC, day: { ...EMC.day, exits: all } }, here), "Ended today"),
    "1 stop, 1 target, 2 signal gone, 1 averages crossed back, 1 index went against it, 1 index went far enough, 1 90 minutes over, 1 end of day, 1 by you, 1 by you, 1 app closed, 1 closed at the broker");
}
/* ── who may read what ── */
{
  const texts = (m) => JSON.stringify(m), RULE = ["82.6", "25,594", "25594", "11:19", "15:01", "13:00", "Trend", "Pause", "Trap", "Turn", "Morning", "crowd", "cheap", "Sensex", "average", "reading", "losing", "arget", "stop is", "sessions", "Settings leave"];
  const scenes = { open: [EMC, here], wait: [ember(), {}], sensex: [emberSensex(), at(19, 9, 21)], lost: [ember({ phase: "NO_NEW_ENTRIES", day: { ...emberDay, entries: 2, losing: 2 } }), {}], skip: [ember({ size: { lots: 0, lot: 65, tag: "skip" }, phase: "REFUSED", refused: "DTE_SKIP: x" }), {}], blind: [ember({ readings: { ...ember().readings, quiet: null, loud: null, note: "3 earlier sessions" } }), {}] };
  eq("TC-EMF-0478", "a standard licence reads the trade and \"Waiting for the next entry\": no way in, no index choice, no reading, no mark and no time",
    [Object.fromEntries(Object.entries(scenes).map(([k, [a, o]]) => { const m = user(a, o); return [k, [m.waiting, m.details.length, m.bars.map((b) => b.key), RULE.filter((x) => texts(m).includes(x))]]; })), say(user(EMC, here)), user(EMC, here).pnl],
    [{ open: [null, 0, ["change"], []], wait: ["Waiting for the next entry", 0, [], []], sensex: ["Waiting for the next entry", 0, [], []], lost: ["Waiting for the next entry", 0, [], []], skip: ["Waiting for the next entry", 0, [], []], blind: ["Waiting for the next entry", 0, [], []] }, [], 1950]);
  const old = admin(EMC_OLD, here), idle = { ...clone(EMC_OLD), position: null, phase: "WAITING_CROSS" }, OLD = "quiet: This is an older version of the app: it trades Ember's rules of before Edition F.";
  eq("TC-EMF-0479", "an older version of the app: one quiet line says so, the trade stands with its stop and target, nothing of the new rules is said; a standard user sees no such line",
    [say(old), old.pnl, old.legs.map((l) => [l.name, l.stopText]), old.bars.map(bar), admin(idle, here).waiting, say(admin(idle, here)), admin({ ...idle, phase: "HALTED" }, here).waiting, admin({ ...idle, phase: "PRE_OPEN" }, here).waiting, admin({ ...idle, setup: { side: "CE", symbol: "NIFTY26N2425400CE", armed_at: "11:20" }, phase: "SETUP_PENDING" }, here).waiting, old.details, say(user(EMC_OLD, here)), user(idle, here).waiting, admin({ ok: true, running: false, strategy: "EMC_V1", mode: "PAPER", position: null, day: {} }, here).notes],
    [[OWN, OLD], 1950, [["Bought 25,500 PE", "87.00"]], [["target", "good", 15, "Bought at 118.00, now 133.00", "Target 218.00", "15% of the way to the target"]], "Waiting for the next entry", [OLD], "Done for today", "Waiting for the market to open", "Waiting for the next entry",
      [["Trades today", "2"], ["Ended today", "1 stop"], ["Last check", "13:04:58"], ["Edition", "an older one, of before F"]], [], "Waiting for the next entry", []]);
  const stuck = { ...idle, frozen: true, phase: "FROZEN" };
  eq("TC-EMF-0519", "an older version whose own check has stopped the day still says so", [admin(stuck, here).waiting, say(admin(stuck, here))[0], user(stuck, here).waiting, say(user(stuck, here))], ["No new trades today", "amber: Paused by a safety check: no new trades today.", "No new trades today", ["amber: Paused by a safety check: no new trades today."]]);
  const kept = (d, index) => admin({ ...d, position: { ...EMC.position, index, carried: true }, trades: [] }, at(19, 9, 15)).details.find(([k]) => k === "Index today")[1];
  eq("TC-EMF-0496", "an option of the day before is still held in the morning: \"Index today\" names today's index, not the option's", [kept(emberSensex(), "N"), kept(ember(), "S").slice(0, 6)], ["Sensex instead of NIFTY: Sensex's weekly contract ends today", "NIFTY:"]);
  // unknown is null in the answer: whatever is missing, no "null", "undefined" or "NaN" is ever read
  const bad = [], strings = (x) => (typeof x === "string" ? [x] : typeof x === "number" && !Number.isFinite(x) ? ["NaN"] : x && typeof x === "object" ? Object.values(x).flatMap(strings) : []);
  const held = (o) => ({ ...clone(EMC), position: { ...EMC.position, ...o } }), trades = { pause: held({ leg: "pause" }), turn: held({ leg: "turn", index_stop: null, tp: 236 }), trap: held({ leg: "trap", index_target: 25366.24, out_by: "11:15" }) };
  for (const [name, a, o] of [["open", EMC, here], ...Object.entries(trades).map(([k, d]) => [k, d, here]), ["wait", ember(), {}], ["sensex", emberSensex(), at(19, 9, 21)]]) {
    const look = (d, what) => { for (const adm of [true, false]) { let t; try { t = strings((adm ? admin : user)(d, o)); } catch (e) { bad.push(`${name} ${what}: ${e.message}`); continue; } const hit = t.find((x) => /\b(null|undefined|NaN|Infinity)\b/.test(x)); if (hit) bad.push(`${name} ${what}: ${hit}`); } };
    for (const k of Object.keys(a)) for (const v of [null, undefined]) { const d = clone(a); if (k === "running" || k === "ok") continue; d[k] = v; look(d, k); }
    for (const box of ["index", "size", "readings", "position", "day", "spot"]) for (const k of Object.keys(a[box] || {})) { if (box === "position" && ["symbol", "side", "qty"].includes(k)) continue; const d = clone(a); d[box][k] = null; look(d, `${box}.${k}`); }
  }
  eq("TC-EMF-0480", "a number the app does not know is never read as null, undefined or NaN, whichever one is missing", bad, []);
}
/* ── how a leg ended, and where the panel stands ── */
{
  eq("TC-EMF-0481", "a closed leg says why in words; a standard user reads only that it closed", ["READING", "INDEX_SL", "INDEX_TP", "XOVER", "TIME", "SL", "TP", "EOD"].map((x) => [W.endedWords(x, true), W.endedWords(x, false)]),
    [["signal gone", ""], ["index went against it", ""], ["index went far enough", ""], ["signal changed", ""], ["time limit", ""], ["stop hit", ""], ["target reached", ""], ["end of day", ""]]);
  eq("TC-EMF-0482", "lots of an Ember option: NIFTY 65 units; Sensex 20, and 25 from the contract of 7 January 2027", [["NIFTY26N1725500PE", 650], ["NIFTY2710525500CE", 650], ["SENSEX26N1983000PE", 200], ["SENSEX26D3183000PE", 200], ["SENSEX2710783000PE", 250], ["SENSEX2710783000PE", 200]].map(([s, q]) => W.lotsOf(s, q)), [10, 10, 10, 10, 10, 8]);
  const walk = (d) => readdirSync(d).flatMap((n) => { const p = join(d, n); return statSync(p).isDirectory() ? walk(p) : /\.(jsx?|mjs)$/.test(n) ? [p] : []; }), read = (p) => readFileSync(join(SRC, p), "utf8");
  const sids = (t) => [...t.matchAll(/"(\w+)"/g)].map((m) => m[1]), live = readFileSync(join(FRONT, "../backend/app/trust/trust_live.py"), "utf8"), of = (re) => sids(re.exec(live)[1]);
  eq("TC-EMF-0513", "Analytics, Trust: a day can be marked for every strategy whose real orders are measured, Ember among them", sids(/const MEASURED = \[([^\]]+)\]/.exec(read("components/analytics/TrustPanel.jsx"))[1]), [...of(/^SIDS = \(([^)]+)\)/m), ...of(/^PRICE_ONLY = \(([^)]+)\)/m)]);
  const host = read("components/StrategyHost.jsx");
  eq("TC-EMF-0483", "the old Ember panel and the older rules' form values are gone: nothing imports them, and Settings, \"Strategy panel: Old\" shows the one panel for Ember too", [walk(SRC).some((p) => p.includes("strategies/emc/")), walk(SRC).filter((p) => /EMCPanel|emcFormDefaults/.test(readFileSync(p, "utf8"))).map((p) => p.slice(SRC.length + 1)), /const oneHere = one \|\|.*"EMC_V1"/.test(host), /case "EMC_V1"/.test(host)], [false, [], true, false]);
}
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
