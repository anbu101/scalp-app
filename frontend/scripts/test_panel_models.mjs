// frontend/scripts/test_panel_models.mjs — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29) TC-UIPAN-0001…: what the one panel says for each strategy.
//   node frontend/scripts/test_panel_models.mjs
// The answers have the shape the state routes send (made-up trades). The standard licence's copy is made by the app's own standard_view.py.
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { clone, ts, NOW, icLeg, icState, CONDOR, REPAIR, tsgLeg, STRANGLE, tsgState, tsg2, TMA2, VET, row, ORB, EMC, BB3, SNX, BRK, S1, S5, HA, LTP, ROWS, ALL, setting, std } from "./panel_answers.mjs";
const HERE = dirname(fileURLToPath(import.meta.url)), FRONT = join(HERE, ".."), PANEL = join(FRONT, "src/components/panel");
const { buildSync } = createRequire(join(FRONT, "package.json"))("esbuild");
const built = buildSync({ stdin: { contents: `export * from "./models"; export * as W from "./words";`, resolveDir: PANEL, loader: "js" }, bundle: true, write: false, format: "esm" });
const { modelOf, hasModel, W } = await import(`data:text/javascript;base64,${Buffer.from(built.outputFiles[0].contents).toString("base64")}`);

let pass = 0, fail = 0;
const line = (ok, id, name, why) => { if (ok) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}  [${why}]`); } };
const eq = (id, name, got, want) => { const a = JSON.stringify(got), b = JSON.stringify(want); line(a === b, id, name, `got ${a}, want ${b}`); };

const NAMES = { IC_V2: "Icarus", TSG_V1: "Tigris", TSG_V2: "Tigris 2", TMA_V2: "Timberwolf", VET_V1: "Velvet", ORB_V1: "Outrider", EMC_V1: "Ember", BRK_V1: "Breaker", BB_V3: "Beacon", SNX_V1: "Sphinx" };
const ctx = (id, o = {}) => ({ admin: true, name: NAMES[id] || id, ltp: LTP, now: NOW, rows: ROWS, mode: id === "TMA_V2" || id === "BRK_V1" ? "LIVE" : "PAPER", ...o });
const admin = (id, a = ALL[id], o = {}) => modelOf(id, clone(a), ctx(id, o));
const user = (id, a = ALL[id], o = {}) => modelOf(id, std(id, clone(a)), ctx(id, { admin: false, ...o }));
const say = (m) => m.notes.map((n) => `${n.tone}: ${n.title}${n.text ? ` ${n.text}` : ""}`), names = (m) => m.legs.map((l) => `${l.name}${l.ended ? `, ${l.ended}` : ""}`), fact = (m, k) => (m.facts.find((f) => f[0] === k) || [])[1], detail = (m, k) => (m.details.find((f) => f[0] === k) || [])[1];
const cut = (v) => (v === null ? null : Math.round(v * 100) / 100);

/* ── Icarus, Icefield, Indica ── */
{
  const m = admin("IC_V2");
  eq("TC-UIPAN-0001", "Icarus: P&L, name, size and legs as the old panel worked them out", [m.pnl.toFixed(2), m.kind, m.lots, m.qty, m.mode, m.book, m.open, m.waiting, names(m), m.legs.map((l) => cut(l.pnl))],
    ["3363.75", "Iron condor", 3, 195, "LIVE", "LIVE", true, null, ["Sold 25,450 CE", "Sold 24,800 PE", "Bought 26,300 CE", "Bought 23,900 PE"], [3441.75, -624, -672.75, 1218.75]]);
  eq("TC-UIPAN-0002", "Icarus: each sold leg says its stop and how far it has gone there, the other two only protect", [m.legs.map((l) => [l.stopText, cut(l.way), l.wayNote]), fact(m, "If every stop is hit"), fact(m, "Highest today"), fact(m, "In a trade since"), m.bars.length],
    [[["136.30", 0, ""], ["124.95", 8.66, ""], ["", null, "protection leg"], ["", null, "protection leg"]], "−₹15,064", "+₹5,210", "09:19", 0]);
  const legs = [...CONDOR.map((l) => ({ ...l, phantom: l.leg_id === "L1" })), REPAIR, icLeg("L4N", "BUY", "PE", "NIFTY26N2423800PE", 8, 7, { gtt_ids: [] })], x = admin("IC_V2", icState(legs, {}, { mtc_fired: true }));
  eq("TC-UIPAN-0003", "Icarus: a closed leg stands dimmed under the open ones, a leg nobody traded is shown for reference and counts nowhere", [names(x), x.legs[4].sim, x.legs[4].tags, cut(x.pnl), fact(x, "Closed legs"), fact(x, "Still open"), x.legs[5].tags, detail(x, "Today")],
    [["Sold 24,800 PE", "Bought 26,300 CE", "Bought 23,900 PE", "Bought 23,800 PE", "Sold 25,450 CE", "Bought 24,950 PE, closed at 174.50, trailing stop"], true, ["not booked, for reference"], 14859, "+₹15,132", "−₹273", ["repair leg for the 24,800 PE"], "one stop was hit, the other one was moved to its entry price"]);
  const night = icState(CONDOR.map((l) => ({ ...l, carried: true, entry_date: "2026-11-16", gtt_ids: [] })), { latched_today: false });
  eq("TC-UIPAN-0004", "Icarus carried overnight: since when, that nothing closes it before 09:16, and after that time what to look at", [say(admin("IC_V2", night, { now: ts(17, 9, 10) * 1000 }))[0], say(admin("IC_V2", night))[0], fact(admin("IC_V2", night), "In a trade since"), admin("IC_V2", night).legs[0].tags, detail(admin("IC_V2", night), "Orders at the broker")],
    ["amber: Carried overnight: 4 legs from Mon 16 Nov. The strategy closes them at 09:16 if the market opens today. Nothing closes them before: their orders at the broker were taken out for the open.", "amber: Carried overnight: 4 legs from Mon 16 Nov. The strategy closes them at 09:16 on the next trading day. If today is one, look at it: they should be closed by now.", "Mon 16 Nov", ["since Mon 16 Nov"], "none for 4 carried legs: they were taken out before the open"]);
  eq("TC-UIPAN-0005", "Icarus that stays tonight says so", say(admin("IC_V2", icState(CONDOR.map((l) => ({ ...l, carried: true })), {}, { carry_committed: true }), { now: ts(17, 16, 5) * 1000 })), ["amber: Stays open overnight. The strategy closes it at 09:16 on the next trading day. The stop orders at the broker stay in place overnight."]);
  const blind = icState([{ ...CONDOR[0], ltp: null, ltp_age_s: null, open_pnl: null }, ...CONDOR.slice(1)]), b = admin("IC_V2", blind, { ltp: {} });
  eq("TC-UIPAN-0006", "a missing price is no ₹0: the P&L waits, the leg has none, the bar says so", [b.pnl, b.pnlWord, b.legs[0].now, b.legs[0].pnl, b.legs[0].way, user("IC_V2", blind, { ltp: {} }).bars.map((x2) => [x2.pct, x2.note, x2.left])], [null, "waiting for prices", null, null, null, [[null, "Waiting for a price", "Sold at 184.00 together"]]]);
  const old = admin("IC_V2", icState([{ ...CONDOR[0], ltp_age_s: 200 }, ...CONDOR.slice(1)]));
  eq("TC-UIPAN-0007", "a price older than a minute says from when it is, and the tick of the page does not hide it", [old.legs[0].old, old.legs[1].old, admin("IC_V2", ALL.IC_V2, { ltp: { ...LTP, NIFTY26N2425450CE: 70 } }).legs[0].now], ["13:01", "", 70]);
  const idle = (o, c) => admin("IC_V2", icState([], o), { rows: [], ...c }).waiting, over = { rows: [] };
  eq("TC-UIPAN-0008", "Icarus without a trade: one line that says why", [idle({}), idle({ latched_today: true }), idle({ mode: "OFF" }), idle({ engine_up: false }), user("IC_V2", icState([], {}), over).waiting, admin("IC_V2", icState([REPAIR], {}, { state: "CLOSED" }), over).waiting, admin("IC_V2", icState([REPAIR], {}, { state: "CLOSED" })).pnlWord, admin("IC_V2", icState([REPAIR], { latched_today: false }, { state: "CLOSED" })).pnlWord],
    ["Waiting for the next entry at 09:18", "No trade today, and no new one will be opened", "Off: no new trades until you turn it on in Settings", "Not running: the app is still starting, waits for the broker login, or the strategy is off", "Waiting for the next entry", "Traded today, done", "closed today, before charges", "the last trade, before charges"]);
  const t = (o) => admin("IC_V2", icState([...CONDOR, icLeg("L2A", "BUY", "PE", "NIFTY26N2424950PE", 93, 131, { sl: 65.1, is_adjust: true, adjust_of: "L2", trail: { armed: true, high: 142.5, arm_at: 130.2, sl: 106.88, arm_pct: 40, give_pct: 25, ...o } })])).legs.find((l) => l.trail).trail;
  eq("TC-UIPAN-0009", "a repair leg's trailing stop in the words of the old row", [t({}), t({ armed: false, sl: null, high: 120 })].map((x2) => [x2.title, cut(x2.pos), x2.high, x2.level, x2.gap, x2.rule]),
    [["Trailing stop", 0.68, "best price 142.50", "stop now 106.88", "24 points above the stop", "sells when a minute closes at the stop or below it, 25% under the best price"], ["Trailing stop, not started", 1, "best price 120.00", "starts at 130.20", "starts if this minute closes here", "starts at +40%, then follows 25% under the best price"]]);
  const u = user("IC_V2", icState(legs, {}, { mtc_fired: true })), u0 = user("IC_V2");
  eq("TC-UIPAN-0010", "Icarus for a standard user: its own legs without a role, the premium bar, no reason", [names(u), u.legs.map((l) => [l.stopText, l.way, l.wayNote, l.tags.length]).flat().filter(Boolean), u0.bars.map((x2) => [x2.left, x2.end, x2.note, cut(x2.pct), x2.tone]), u.details, u0.kind],
    [["Sold 24,800 PE", "Bought 26,300 CE", "Bought 23,900 PE", "Bought 23,800 PE", "Bought 24,950 PE, closed at 174.50"], [], [["Sold at 184.00 together, now 169.55. A falling price is profit.", "All of it at 0", "8% of the sold premium earned", 7.85, "good"]], [], "Iron condor"]);
}
/* ── Tigris, Tigris 2 ── */
{
  const m = admin("TSG_V1"), bar = m.bars[0];
  eq("TC-UIPAN-0011", "Tigris: P&L, legs and the day's bar to its stop", [cut(m.pnl), m.kind, m.lots, names(m), bar.left, bar.end, cut(bar.pct), bar.note, fact(m, "Highest today")], [3965, "Strangle with wings", 10, ["Sold 25,700 CE", "Sold 24,600 PE", "Bought 26,800 CE", "Bought 23,500 PE"], "₹38,965 to the day's stop", "Day's stop −₹35,000", 0, "0% of the way to the day's stop", "+₹6,065"]);
  const loss = admin("TSG_V1", tsgState(STRANGLE, {}, { day_mtm: -21000 })).bars[0];
  eq("TC-UIPAN-0012", "Tigris: a loss moves the day's bar, a leg's stop is its volatility", [cut(loss.pct), loss.note, m.legs[0].stopText, cut(m.legs[0].way), m.legs[0].tags, m.legs[2].wayNote], [60, "60% of the way to the day's stop", "volatility 17.2%", 25, ["volatility now 14.2%"], "protection leg"]);
  const t2 = (legs, o, day, c) => admin("TSG_V2", tsg2(legs, o, day), c), b = t2(STRANGLE).bars[0], after = t2(STRANGLE, { bank: { per_lot: 3500, cutoff: "14:30", banks: 1 } });
  eq("TC-UIPAN-0013", "Tigris 2: the bar runs from the day's stop to the amount at which it takes the profit (₹3,500 × 10 lots)", [b.start, b.end, cut(b.zero), cut(b.from), cut(b.pct), b.tone, b.note, t2(STRANGLE, {}, { day_mtm: -7000 }).bars[0].from, t2(STRANGLE, {}, { day_mtm: -7000 }).bars[0].note],
    ["Day's stop −₹35,000", "Takes the profit at +₹35,000", 50, 50, 5.66, "good", "11% of the way to the profit", 40, "₹28,000 to the day's stop, 20% of the way"]);
  eq("TC-UIPAN-0014", "Tigris 2: after it took the profit, or too late for it, the bar names no such amount", [after.bars[0].end, fact(after, "Profit taken today"), t2(STRANGLE, {}, {}, { now: ts(17, 14, 31) * 1000 }).bars[0].end], ["Day's stop −₹35,000", "once", "Day's stop −₹35,000"]);
  const extra = t2([{ ...STRANGLE[0], state: "CLOSED", exit_price: 30, exit_reason: "MTM_BANK", exit_ts: ts(17, 11, 42), pnl: 19500 }, tsgLeg("L1#1", "SELL", "CE", 25650, 61, 60, 0.13), tsgLeg("L2ADJ1", "BUY", "PE", 24700, 90, 95, 0.14, { iv_threshold: null }), tsgLeg("NOON", "BUY", "CE", 25500, 100, 101, 0.13, { iv_threshold: null }), ...STRANGLE.slice(1)],
    { adj: { ...tsg2([]).adj, pending: [{ kind: "ADJ", opt_type: "CE", cap: 150 }] } });
  eq("TC-UIPAN-0015", "Tigris 2: what each added leg is, what comes in the next minute, and when a closed leg closed", [names(extra), extra.legs.map((l) => l.tags[0]).slice(0, 6), say(extra)],
    [["Sold 25,650 CE", "Sold 24,600 PE", "Bought 26,800 CE", "Bought 23,500 PE", "Bought 24,700 PE", "Bought 25,500 CE", "Sold 25,700 CE, closed 11:42 at 30.00, profit booked"], ["sold again after taking the profit", "volatility now 15.1%", undefined, undefined, "repair leg for the 24,600 PE", "noon trade"], ["quiet: In the next minute it buys a call for at most ₹150."]]);
  const u = user("TSG_V2"), no = tsgState([], {}, { state: "SKIPPED", skip_reason: "CE side has no strike in the band" });
  eq("TC-UIPAN-0016", "Tigris for a standard user: the premium bar, no wings, no volatility; a rejected entry without its reason", [u.kind, u.bars[0].left, u.bars[0].note, u.legs.map((l) => l.tags.length + l.stopText.length + l.wayNote.length), say(user("TSG_V1", no)), say(admin("TSG_V1", no)), user("TSG_V1", no).waiting],
    ["Iron condor", "Sold at 122.00 together, now 115.20. A falling price is profit.", "6% of the sold premium earned", [0, 0, 0, 0], ["amber: No trade today: the entry was rejected."], ["amber: No trade today: the entry was rejected. CE side has no strike in the band"], "No trade today"]);
  const run = t2([...STRANGLE.map((l) => ({ ...l, state: "CLOSED", exit_price: l.last_mark, exit_reason: "MTM_SL", exit_ts: ts(17, 12, 1) })), tsgLeg("L1ADJ1", "BUY", "CE", 25600, 90, 99, 0.14, { iv_threshold: null })], { adj: { ...tsg2([]).adj, post_sl: true } }, { day_mtm: -31000 });
  eq("TC-UIPAN-0017", "Tigris 2 after the day's stop: the bar follows the bought leg that runs on", [run.bars.map((x) => [x.left, x.end, x.note]), say(run), run.pnl, admin("TSG_V1", tsgState(STRANGLE, { engine_up: false })).notes[0].title], [[["Bought at 90.00, now 99.00", "+10.0%", "above the price paid"]], ["quiet: The day's stop was hit. The bought leg runs on."], -31000, "Nothing is watching this open trade."]);
  eq("TC-UIPAN-0018", "Tigris on its waiting line", [admin("TSG_V1", tsgState([], { day: null, latched_today: false })).waiting, user("TSG_V1", tsgState([], { day: null, latched_today: false })).waiting, admin("TSG_V1", tsgState([], { day: null })).waiting, admin("TSG_V1", tsgState([], { day: null })).pnl], ["Waiting for the next entry at 09:16", "Waiting for the next entry", "Done for today, no new trade", null]);
}
/* ── Tomahawk, Timberwolf ── */
{
  const m = admin("TMA_V2");
  eq("TC-UIPAN-0021", "Timberwolf: P&L, legs and both bars with the numbers of the old panel", [cut(m.pnl), m.kind, m.lots, names(m), m.bars.map((b) => [b.left, b.end, b.note, cut(b.pct), b.tone])], [6240, "Call spread", 2, ["Sold 25,050 CE", "Bought 26,100 CE"],
    [["Sold at 191.40, now 142.10", "Target 38.30", "32% of the way to the target", 32.2, "good"], ["145 points to the stop", "Stop 287.10", "0% of the way to the stop", 0, "risk"]]]);
  eq("TC-UIPAN-0022", "Timberwolf: since when, the highest, what the stop costs, what closed today after charges", [m.facts, m.book, m.mode, detail(m, "Trend"), detail(m, "Stop order at the broker")], [[["In a trade since", "Mon 16 Nov, 10:30"], ["Highest of the day, all trades", "+₹8,640", "good"], ["If the stop is hit", "−₹12,441", "bad"], ["Closed today, after charges", "+₹1,046", "good"]], "LIVE", "LIVE", "bearish, may stay overnight", "number 41230019"]);
  const wing = admin("TMA_V2", TMA2, { ltp: { ...LTP, NIFTY26N2426100CE: undefined } }), none = admin("TMA_V2", TMA2, { ltp: {} });
  eq("TC-UIPAN-0023", "Timberwolf: no price for the protection leg is said, no price for the sold leg leaves the P&L open", [cut(wing.pnl), wing.pnlWord, none.pnl, none.bars.map((b) => [b.pct, b.note])], [6409, "without 26,100 CE: no price yet", null, [[null, "Waiting for a price"], [null, "Waiting for a price"]]]);
  const u = user("TMA_V2");
  eq("TC-UIPAN-0024", "Timberwolf for a standard user: the premium bar only", [cut(u.pnl), u.bars.map((b) => [b.left, b.end, b.note]), u.facts.map((f) => f[0]), u.details.length], [6240, [["Sold at 191.40, now 142.10. A falling price is profit.", "All of it at 0", "26% of the sold premium earned"]], ["In a trade since", "Highest of the day, all trades", "Closed today, after charges"], 0]);
  const bare = clone(TMA2); bare.status.group.sell.gtt_id = null;
  const lost = clone(TMA2); lost.status.group = null; lost.status.disabled = true;
  eq("TC-UIPAN-0025", "Timberwolf: no order at the broker is said to everybody, open legs nobody watches come first and in red", [say(admin("TMA_V2", bare)), say(user("TMA_V2", bare)), say(user("TMA_V2", lost))[0].slice(0, 95), say(user("TMA_V2", lost)).map((t) => t.split(".").slice(-3)[0]), user("TMA_V2", lost).open, cut(user("TMA_V2", lost).pnl), user("TMA_V2", lost).running],
    [["amber: No order at the broker guards this trade. Only the app closes it, so keep the app running."], ["amber: No order at the broker guards this trade. Only the app closes it, so keep the app running."],
      "red: Nothing is watching 2 open legs: sold 25,050 CE at 191.40 and bought 26,100 CE at 12.60. T", [" The app is still starting, waits for the broker login, or the strategy is stopped", " What the app has on its book and what the broker holds do not match"], true, 6240, false]);
  const more = clone(TMA2); more.status.kicker = { group_id: "TMA-K1", symbol: "NIFTY26N2425400CE", qty: 130, entry: 160, mode: "LIVE", side: "CE", entry_ts: ts(16, 15, 20) }; more.trades.push({ ...more.trades[0], id: 9, group_id: "TMA-K1", direction: "BUY", tradingsymbol: "NIFTY26N2425400CE", condition: "WK", entry_ts: ts(16, 15, 20) });
  more.status.signal_engine.frozen = true; more.status.pending = { sell: "NIFTY26N2425000CE", hedge: "NIFTY26N2426000CE", fill_ts: ts(17, 13, 5) };
  eq("TC-UIPAN-0026", "Timberwolf: the weekend position, a pause and an entry on its way", [names(admin("TMA_V2", more)), admin("TMA_V2", more).legs[2].tags, user("TMA_V2", more).legs[2].tags, say(admin("TMA_V2", more)), say(user("TMA_V2", more)), cut(admin("TMA_V2", more).pnl)],
    [["Sold 25,050 CE", "Bought 26,100 CE", "Bought 25,400 CE"], ["weekend position, sold at 09:20 on the next trading day, no stop", "since Mon 16 Nov"], ["second position", "since Mon 16 Nov"], ["amber: Paused by a safety check: no new trades today. The open trade still closes by itself.", "quiet: Going in at 13:06: sells 25,000 CE, buys 26,000 CE."], ["amber: Paused by a safety check: no new trades today. The open trade still closes by itself."], 7332]);
  const flat = clone(TMA2); flat.status.group = null; flat.trades = flat.trades.slice(2);
  eq("TC-UIPAN-0027", "Timberwolf without a trade", [admin("TMA_V2", flat, { rows: [] }).waiting, admin("TMA_V2", flat).pnl, admin("TMA_V2", flat).pnlWord, user("TMA_V2", flat, { rows: [] }).waiting, user("TMA_V2", flat, { mode: "OFF", rows: [] }).waiting], ["Waiting for the next entry, looked for every 5 minutes", 1046, "closed today, after charges", "Waiting for the next entry", "Off: no new trades until you turn it on in Settings"]);
}
/* ── Velvet ── */
{
  const m = admin("VET_V1"), u = user("VET_V1");
  eq("TC-UIPAN-0031", "Velvet: P&L with the protection leg, the premium bar for everybody, target and stop for the admin", [cut(m.pnl), m.kind, m.lots, m.bars.map((b) => [b.left, b.end, b.note]), u.bars.map((b) => [b.left, b.end, b.note]), cut(u.pnl)],
    [3568.5, "Put spread", 3, [["Sold at 71.20, now 52.40. A falling price is profit.", "All of it at 0", "26% of the sold premium earned"], ["Sold at 71.20, now 52.40", "Target 14.25", "33% of the way to the target"], ["47 points to the stop", "Stop 99.70", "0% of the way to the stop"]], [["Sold at 71.20, now 52.40. A falling price is profit.", "All of it at 0", "26% of the sold premium earned"]], 3568.5]);
  eq("TC-UIPAN-0032", "Velvet: what ends it, since when, today's closed trades; the price of the last full minute is said", [m.facts, m.legs.map((l) => l.tags), u.facts.map((f) => f[0])], [[["In a trade since", "Mon 16 Nov, 13:00"], ["Ends on", "the target, the stop, a change of signal, or expiry day 15:15"], ["If the stop is hit", "−₹5,558", "bad"], ["Closed today, after charges", "−₹2,276", "bad"]], [["since Mon 16 Nov"], ["price of the last full minute"]], ["In a trade since", "Closed today, after charges"]]);
  const up = clone(VET); up.position.mark = 78.05; up.position.mark_src = "QUOTE_1M"; up.position.sl = null; up.position.tp = null;
  eq("TC-UIPAN-0033", "Velvet: a sold option that rose shows the loss in red, and the page's tick is used only while the route says it ticks", admin("VET_V1", up).bars.map((b) => [b.left, b.note, b.tone, cut(b.pct)]), [["Sold at 71.20, now 78.05. A falling price is profit.", "10% of the sold premium lost", "risk", 9.62]]);
  const bad = clone(VET); bad.running = false; bad.position_source = "DB"; const live = clone(VET); live.position.mode = "LIVE"; const ice = clone(VET); ice.frozen = true;
  eq("TC-UIPAN-0034", "Velvet: nobody watches it, LIVE while the strategy is on PAPER, paused", [say(user("VET_V1", bad))[0], say(user("VET_V1", live)), say(admin("VET_V1", live)).length, say(user("VET_V1", ice))],
    ["red: Nothing is watching this open trade. Velvet is not running, so it does not close by itself.", ["amber: This trade is LIVE, although the strategy is on PAPER now. The app keeps watching it and closes it with real orders. The setting counts from the next trade. There is no button for it here: to close it now, close it in Kite (or Angel One), and delete any order for it that still waits there.", "quiet: No order at the broker guards this trade. Only the app closes it, so keep the app running."], 2, ["amber: Paused by a safety check: no new trades for now. The open trade still closes by itself."]]);
  const flat = { ...clone(VET), position: null, position_source: null }, w = (o, a = true) => (a ? admin : user)("VET_V1", { ...flat, ...o });
  eq("TC-UIPAN-0035", "Velvet waiting", [w({}).waiting, w({}, false).waiting, w({ day: { entries: 2, closed_today: 2 } }).waiting, w({ running: false }).waiting, w({ mode: "OFF" }).waiting, w({}).pnl, say(w({ engine: { ...VET.engine, warmup_ok: false, warmup_sessions: 12 } })), say(w({ engine: { ...VET.engine, last_bar_ts: ts(17, 12, 30) } }))],
    ["Waiting for the next entry, looked for every 5 minutes until 14:30", "Waiting for the next entry", "Done for today: 2 of 2 trades made", "Not running: the app is still starting, waits for the broker login, or the strategy is off", "Off: no new trades until you turn it on in Settings", -2276, ["amber: Not ready yet: 12 of 20 days of prices are loaded. It decides nothing until they are."], ["amber: No new price bar since 12:30. The strategy decides when the next one is there."]]);
}
/* ── Outrider, Ember, Breaker ── */
{
  const m = admin("ORB_V1"), u = user("ORB_V1"), l = m.legs[0];
  eq("TC-UIPAN-0041", "Outrider: the way to the target is the big bar, its stop is a level of NIFTY", [cut(m.pnl), m.kind, m.lots, m.bars.map((b) => [b.left, b.end, b.note]), l.stopText, l.wayNote, m.facts], [1716, "Bought call", 1, [["Bought at 142.00, now 168.40", "Target 213.00", "37% of the way to the target"]], "NIFTY 25,439.00", "54 points away", [["In a trade since", "11:31"], ["Closed today, before charges", "+₹1,560", "good"]]]);
  eq("TC-UIPAN-0042", "Outrider for a standard user: how the price changed, no end and no level", [u.bars.map((b) => [b.left, b.end, b.note]), u.legs[0].stopText, u.legs[0].wayNote, u.kind, u.waiting], [[["Bought at 142.00, now 168.40", "+18.6%", "above the price paid"]], "", "", "Bought call", null]);
  const near = clone(ORB); near.position.sl_spot = 25495; const off = clone(ORB); off.running = false; const quiet = clone(ORB); quiet.heartbeat_ts = ts(17, 13, 2);
  eq("TC-UIPAN-0043", "Outrider: past its stop it waits for the minute; not running or silent is said", [admin("ORB_V1", near).legs[0].wayNote, admin("ORB_V1", near).legs[0].wayBad, say(user("ORB_V1", off))[0], say(user("ORB_V1", quiet))], ["passed, waits for the minute's close", true, "red: Nothing is watching this open trade. Outrider is not running, so it does not close by itself.", ["amber: This trade was last checked at 13:02. Look at it in Kite (or Angel One)."]]);
  const w = (o, a = true) => (a ? admin : user)("ORB_V1", { ...clone(ORB), position: null, ...o }).waiting, free = { ...ORB.day, side_trades: { CE: 1, PE: 0 } };
  eq("TC-UIPAN-0044", "Outrider waiting: the day's range for the admin, nothing of it for others", [w({ phase: "PRE_OPEN" }), w({ phase: "WINDOW", levels: null }), w({ phase: "ARMED", day: free }), w({ phase: "ARMED" }), w({ phase: "NO_NEW_ENTRIES" }), w({ phase: "REFUSED", refused: "DTE_SKIP 7" }), w({ phase: "REFUSED", refused: "GAP" }), w({ phase: "ARMED", day: free }, false), w({ phase: "REFUSED", refused: "DTE_SKIP 7" }, false), w({ phase: "FROZEN", frozen: true }, false), w({ running: false, phase: "OFFLINE" }, false)],
    ["Waiting for 09:30: until then NIFTY draws the day's opening range", "Watching the opening range until 09:30", "Waiting for NIFTY to touch 25,388.60 (buys a put)", "Done for today: both sides were traded", "No new trades after 12:00", "No trade today: its rules leave this day out", "No trades today", "Waiting for the next entry", "Waiting for the next entry", "No trades today", "Not running: the app is still starting, waits for the broker login, or the strategy is off"]);
}
{
  const m = admin("EMC_V1"), u = user("EMC_V1");
  eq("TC-UIPAN-0051", "Ember: target bar, the way to its stop in the row, today's figure after charges", [cut(m.pnl), m.lots, m.bars.map((b) => [b.end, b.note]), m.legs[0].stopText, m.legs[0].way, m.facts, say(m)], [1950, 2, [["Target 218.00", "15% of the way to the target"]], "87.00", 0, [["In a trade since", "11:21"], ["If the stop is hit", "−₹4,030", "bad"], ["Closed today, after charges", "−₹1,396", "bad"]], ["quiet: No order at the broker guards this trade. Only the app closes it, so keep the app running."]]);
  const w = (o, a = true) => (a ? admin : user)("EMC_V1", { ...clone(EMC), position: null, phase: "WAITING_CROSS", ...o }).waiting, setup = { side: "CE", symbol: "NIFTY26N2425400CE", sel_px: 171, armed_at: "11:20", warming: false };
  eq("TC-UIPAN-0052", "Ember waiting", [w({}), w({ phase: "SETUP_PENDING", setup }), w({ phase: "HALTED", day: { ...EMC.day, losses: 2 } }), w({ phase: "SETUP_PENDING", setup }, false), w({ phase: "PRE_OPEN" }, false), user("EMC_V1").bars.map((b) => b.end), u.details], ["Waiting for the averages of NIFTY to cross", "Watching 25,400 CE at 168.40: buys it when its averages are the right way round, until 14:00", "Done for today: 2 losing trades", "Waiting for the next entry", "Waiting for the next entry", ["+12.7%"], []]);
}
{
  const m = admin("BRK_V1"), u = user("BRK_V1"), free = clone(BRK); free.position.tp = null;
  eq("TC-UIPAN-0056", "Breaker: its mode comes from Settings and its time from the trade's row", [cut(m.pnl), m.mode, m.book, m.lots, m.bars.map((b) => [b.end, b.note]), m.facts, say(m), say(u), admin("BRK_V1", free).bars.map((b) => [b.end, b.note])], [1300, "LIVE", "LIVE", 1, [["Target 243.00", "32% of the way to the target"]], [["In a trade since", "09:52"], ["If the stop is hit", "−₹2,015", "bad"]],
    ["amber: No order at the broker guards this trade. Only the app closes it, so keep the app running."], ["amber: No order at the broker guards this trade. Only the app closes it, so keep the app running."], [["+11.0%", "above the price paid"]]]);
  const wait = { ...clone(BRK), position: null, trades: [], sessions: [{ ...BRK.sessions[0], entered: false }] };
  eq("TC-UIPAN-0057", "Breaker waiting: which contracts it watches, for the admin", [admin("BRK_V1", wait).waiting, user("BRK_V1", wait).waiting, admin("BRK_V1", { ...wait, sessions: [] }).waiting, admin("BRK_V1", { ...wait, frozen: true }).waiting], ["Waiting for a minute that closes at 180 or more: 25,350 CE is at 201.00, 25,550 PE", "Waiting for the next entry", "Waiting for the day to start", "No trades today"]);
}
/* ── Scala, Scenic, Scribe, Harbor ── */
{
  const m = admin("SCALP_V1"), u = user("SCALP_V1"), two = clone(S1); two.slots["SCALP_V1:PE_1"] = { state: "PROTECTED", symbol: "NIFTY26N2424800PE", buy_price: 80, sl_price: 104, tp_price: 0, qty: 65 };
  eq("TC-UIPAN-0061", "Scala: a paper trade stands under its contract's name, a live one under its slot; a slot that only waits is no trade; a paper trade beside a LIVE one is shown, but not counted", [cut(m.pnl), m.book, m.kind, names(m), m.legs[0].stopText, m.watching, [admin("SCALP_V1", two).book, admin("SCALP_V1", two).kind, cut(admin("SCALP_V1", two).pnl)]],
    [1407.25, "PAPER", "Sold call", ["Sold 25,450 CE"], "130.00", [{ name: "25,500 CE", now: null }, { name: "24,800 PE", now: 91.2 }], ["LIVE", "Sold put", -728]]);
  eq("TC-UIPAN-0062", "Scala for a standard user, and waiting", [u.bars.map((b) => b.note), u.legs[0].stopText, user("SCALP_V1", { ...S1, slots: {} }).waiting, user("SCALP_V1", { ...S1, slots: {}, selection: {} }).waiting, user("SCALP_V1", { ...S1, slots: {}, side: "PE" }).watching.length], [["22% of the sold premium earned"], "", "Waiting for the next entry", "Waiting: no contract is picked yet", 1]);
  const v3 = admin("SCALP_V3"), w3 = user("SCALP_V3");
  eq("TC-UIPAN-0063", "Scenic: the contract it only watches is in the details, the bought one is the trade", [cut(v3.pnl), v3.book, names(v3), v3.legs[0].stopText, v3.bars[0].end, detail(v3, "Watched, never traded"), say(w3), w3.bars[0].end, w3.legs[0].stopText], [-107.25, "LIVE", ["Bought 25,450 CE"], "64.00", "−2.1%", "24,800 PE at 91.20; the trade ends when it reaches 100.00 or 70.00 (29% of the way to the second)", ["amber: No order at the broker guards this trade. Only the app closes it, so keep the app running."], "−2.1%", ""]);
  const v5 = admin("SCALP_V5"), free = clone(S5); free.state.open_trade.sl = 0; free.state.open_trade.tp = 0; const shut = clone(S5); shut.state.open_trade = null; shut.state.day_blocked = true;
  eq("TC-UIPAN-0064", "Scribe: target and stop when they are set, the change of the price when they are not", [cut(v5.pnl), v5.bars.map((b) => [b.end, b.note]), v5.legs[0].stopText, fact(v5, "In a trade since"), admin("SCALP_V5", free).bars.map((b) => b.end), admin("SCALP_V5", free).legs[0].stopText, user("SCALP_V5", shut).waiting, say(user("SCALP_V5", shut))], [217.75, [["Target 100.00", "13% of the way to the target"]], "65.00", "12:57", ["+4.5%"], "", "Done for today", ["amber: No new trades today: the day is blocked."]]);
  const h = admin("HA_V1"), hu = user("HA_V1"), half = clone(HA); half.paper = null; half.live.open = [];
  eq("TC-UIPAN-0065", "Harbor: live and paper trades of its own only, today's closed ones; half an answer gives no total", [cut(h.pnl), h.book, names(h), h.bars.map((b) => [b.end, b.note]), h.facts, say(h), say(hu), hu.bars.map((b) => b.end), h.watching, admin("HA_V1", half).pnl, detail(h, "Last bar, call")],
    [728, "LIVE", ["Bought 24,800 PE"], [["Target 100.00", "56% of the way to the target"]], [["In a trade since", "12:40"], ["If the stop is hit", "−₹650", "bad"], ["Closed today, before charges", "−₹390", "bad"]], ["amber: No order at the broker guards this trade. Only the app closes it, so keep the app running. Its target order is missing."], ["amber: No order at the broker guards this trade. Only the app closes it, so keep the app running."], ["+14.0%"], [{ name: "25,450 CE", now: 78.35 }], null, "green, close 101.20, average of the lows 97.40; wait (NO_RED)"]);
}
/* ── what the review found (round B) ── */
const at = (d, h, m) => ({ now: ts(d, h, m) * 1000 });
{
  const eve = icState(CONDOR.map((l) => ({ ...l, carried: true })), {}, { carry_committed: true }), paper = icState(CONDOR.map((l) => ({ ...l, carried: true, gtt_ids: [] })), { mode: "PAPER" }, { carry_committed: true, paper: true });
  const fri = icState(CONDOR.map((l) => ({ ...l, carried: true, entry_date: "2026-11-13" })), { latched_today: false }, { carry_committed: true });
  eq("TC-UIPAN-0147", "a condor held overnight: in the evening of its own day it stays, nobody says that a close was due and no leg is \"since\" today; on a Saturday nothing is overdue; a paper trade has no stop orders at the broker",
    [say(admin("IC_V2", eve, at(17, 16, 5))), say(user("IC_V2", eve, at(17, 16, 5))), admin("IC_V2", eve, at(17, 16, 5)).legs.flatMap((l) => l.tags), detail(admin("IC_V2", eve, at(17, 16, 5)), "Orders at the broker") ?? null, say(admin("IC_V2", paper, at(17, 16, 5))), detail(admin("IC_V2", paper, at(17, 16, 5)), "Orders at the broker") ?? null, say(admin("IC_V2", fri, at(14, 11, 0))), say(user("IC_V2", fri, at(14, 11, 0)))],
    [["amber: Stays open overnight. The strategy closes it at 09:16 on the next trading day. The stop orders at the broker stay in place overnight."], ["amber: Stays open overnight. The strategy closes it by itself on the next trading day."], [], null, ["amber: Stays open overnight. The strategy closes it at 09:16 on the next trading day."], null,
      ["amber: Carried overnight: 4 legs from Fri 13 Nov. The strategy closes them at 09:16 on the next trading day."], ["amber: Carried overnight: 4 legs from Fri 13 Nov. The strategy closes them by itself at the next open."]]);
}
{
  const half = (o, d) => tsgState([STRANGLE[2], STRANGLE[3]].map((l) => ({ ...l, ...o })), { mode: "LIVE", ...d }, { state: "ABORTED", paper: false }), shut = { state: "CLOSED", exit_price: 3, exit_reason: "UNWIND" }, first = (m) => say(m).filter((t) => t.includes("broken off"));
  const ic = (legs, o) => icState(legs, { mode: "LIVE", ...o }, { state: "ABORTED" }), KEEP = "The app keeps trying to close them. Look at it in Kite (or Angel One).";
  eq("TC-UIPAN-0148", "an entry that broke off: with legs still open it says so in red and where to look, never that they were closed; without open legs it says what the app does and where to check; a paper trade names no broker",
    [first(admin("TSG_V1", half({}))), first(user("TSG_V1", half({}))), first(admin("TSG_V1", half({}, { engine_up: false }))), first(admin("TSG_V1", half(shut))), first(admin("IC_V2", ic([CONDOR[2]]))), first(user("IC_V2", ic([{ ...CONDOR[2], ...shut }]), { rows: [] })), first(admin("TSG_V1", tsgState([STRANGLE[2]], {}, { state: "ABORTED" })))],
    [[`red: Today's entry was broken off, and 2 legs are still open. ${KEEP}`], [`red: Today's entry was broken off, and 2 legs are still open. ${KEEP}`], ["red: Today's entry was broken off, and 2 legs are still open. Look at it in Kite (or Angel One)."], ["amber: Today's entry was broken off. Not every leg was filled. The app closes what was already filled; check the positions at your broker."],
      ["red: Today's entry was broken off, and 1 leg is still open. The app keeps trying to close it. Look at it in Kite (or Angel One)."], ["amber: Today's entry was broken off. Not every leg was filled. The app closes what was already filled; check the positions at your broker."], ["red: Today's entry was broken off, and 1 leg is still open. The app keeps trying to close it."]]);
}
const today = (id, book, o) => ({ rows: [{ id, book, state: "OPEN", closed_trades: 0, first_entry_ts: ts(17, 9, 18), last_event: { ts: ts(17, 10, 46), kind: "entry" }, ...o }] });
{
  const hit = icState([CONDOR[0], { ...CONDOR[1], state: "CLOSED", exit_price: 124.95, exit_reason: "SL", pnl: -7205 }, CONDOR[2], CONDOR[3], { ...REPAIR, state: "OPEN", exit_price: null, exit_reason: null, ltp: 118.4, pnl: null, ltp_age_s: 3 }]), noon = tsg2([STRANGLE[0], { ...STRANGLE[1], state: "CLOSED", exit_price: 80 }, STRANGLE[2], STRANGLE[3], tsgLeg("NOON", "BUY", "CE", 25500, 110, 121, 0.14, { iv_threshold: null })]);
  const both = clone(S1); both.slots["SCALP_V1:NIFTY26N2424800PE"] = { state: "BUY_FILLED", symbol: "NIFTY26N2424800PE", buy_price: 80, sl_price: 104, tp_price: 0, qty: 65 };
  eq("TC-UIPAN-0149", "\"In a trade since\" is when the trade began, never the time of a repair leg, a noon trade or the second of two trades",
    [fact(admin("IC_V2", hit, today("IC_V2", "LIVE", { closed_trades: 1 })), "In a trade since"), fact(user("IC_V2", hit, today("IC_V2", "LIVE", { closed_trades: 1 })), "In a trade since"), fact(admin("TSG_V2", noon, today("TSG_V2", "PAPER", { closed_trades: 1 })), "In a trade since"), fact(admin("SCALP_V1", both, today("SCALP_V1", "PAPER", { closed_trades: 1 })), "In a trade since") ?? null, fact(admin("SCALP_V1", S1, today("SCALP_V1", "PAPER", { closed_trades: 1 })), "In a trade since")],
    ["today", "today", "09:18", null, "10:46"]);
}
{
  const high = (id, book, peak, n, d = ALL[id]) => admin(id, d, today(id, book, { peak, closed_trades: n })).facts.filter((f) => f[0].startsWith("Highest")).map((f) => `${f[0]}: ${f[1]}`);
  const each = [["IC_V2", "LIVE"], ["TMA_V2", "LIVE"], ["VET_V1", "PAPER"], ["ORB_V1", "PAPER"], ["EMC_V1", "LIVE"], ["BRK_V1", "LIVE"], ["SCALP_V1", "PAPER"], ["SCALP_V3", "LIVE"], ["SCALP_V5", "PAPER"], ["HA_V1", "LIVE"]];
  eq("TC-UIPAN-0150", "after an earlier trade of today the day's highest is the strategy's own figure and says that it counts all trades; the open trade's P&L is not taken for it",
    [each.flatMap(([id, book]) => high(id, book, -20000, 1)), high("IC_V2", "LIVE", 104000, 1), high("IC_V2", "LIVE", 100, 0)], [each.map(() => "Highest of the day, all trades: −₹20,000"), ["Highest of the day, all trades: +₹1,04,000"], ["Highest today: +₹3,364"]]);
}
{
  const cold = { ok: true, running: false, mode: "OFF", phase: "OFFLINE", position: null, trades: [], day: {}, cfg: {} }, w = (id, mode) => { const m = admin(id, cold, { mode, rows: [] }); return [m.mode, m.waiting.split(":")[0], m.known]; };
  eq("TC-UIPAN-0151", "Outrider and Ember while the app is starting: \"not running\", and off only when the setting is off", ["ORB_V1", "EMC_V1"].flatMap((id) => [w(id, "LIVE"), w(id, null), w(id, "OFF")]), ["ORB_V1", "EMC_V1"].flatMap(() => [["LIVE", "Not running", false], [null, "Not running", false], ["OFF", "Off", true]]));
}
{
  const ALONE = "No order at the broker guards this trade.", live = { VET_V1: clone(VET), ORB_V1: clone(ORB), EMC_V1: clone(EMC), HA_V1: clone(HA) }; live.VET_V1.position.mode = "LIVE"; live.ORB_V1.position.mode = "LIVE";
  const told = (m) => m.notes.filter((n) => n.title === ALONE).map((n) => n.tone).join(), ids = Object.keys(live), guarded = clone(HA); Object.assign(guarded.live.open[0], { sl_order_id: "5", guarded: true }); const cold = { ...clone(VET), ready: false, engine: { ...VET.engine, warmup_ok: false, warmup_sessions: 12 }, position: null };
  eq("TC-UIPAN-0152", "everybody reads that no order at the broker guards a LIVE trade (Velvet, Outrider, Ember, Harbor), a paper trade does not say it; everybody reads that Velvet is not ready yet, and only the admin with its numbers; no word of a target for a standard user",
    [ids.map((id) => told(admin(id, live[id]))), ids.map((id) => told(user(id, live[id]))), told(user("VET_V1", VET)), told(user("HA_V1", guarded)), say(user("VET_V1", cold)), say(admin("VET_V1", cold)), ids.flatMap((id) => say(user(id, live[id]))).filter((t) => /target|\bstops?\b/i.test(t))],
    [["quiet", "quiet", "quiet", "amber"], ["quiet", "quiet", "quiet", "amber"], "", "", ["amber: Not ready yet. No new trades until its prices are loaded."], ["amber: Not ready yet: 12 of 20 days of prices are loaded. It decides nothing until they are."], []]);
}
{
  const none = { ...clone(EMC), position: null, trades: [] }, k = (id, d, o) => admin(id, d, { rows: [], ...o }).known, row1 = { rows: [{ id: "EMC_V1", book: "LIVE", state: "OPEN" }] };
  eq("TC-UIPAN-0153", "\"no trade\" counts only when the strategy has looked: not while it starts or reads its prices, and not while the day's list or its own rows still have an open LIVE trade",
    [k("EMC_V1", none), k("EMC_V1", { ...none, phase: "BOOTING" }), k("EMC_V1", { ...none, ready: false }), k("EMC_V1", none, row1), admin("EMC_V1", none, row1).waiting, k("EMC_V1", { ...none, trades: [{ ...row(4, "NIFTY26N2425500PE", 130, 118, null, null, ts(17, 11, 21), null), trade_mode: "LIVE" }] }), k("IC_V2", icState([], { engine_up: false })), k("IC_V2", icState([], { engine_up: false, mode: "OFF" })), k("EMC_V1", EMC), k("EMC_V1", { ...EMC, position: { ...EMC.position, mode: "PAPER" } }, row1)],
    [true, false, false, false, "Not clear right now: today's list still has an open LIVE trade", false, false, true, true, false]);
}
{
  const ha = clone(HA); ha.paper.open.push({ strategy_name: "HA_V1", paper_trade_id: "SHD:1", symbol: "NIFTY26N2424800PE", qty: 65, entry_price: 80, sl_price: 70, tp_price: 100, entry_time: ts(17, 12, 40) }); ha.paper.closed.push({ strategy_name: "HA_V1", paper_trade_id: "SHD:0", symbol: "NIFTY26N2425450CE", pnl_value: -390, exit_time: ts(17, 11, 0) });
  const mix = clone(TMA2); mix.status.group.mode = "PAPER"; mix.status.kicker = { symbol: "NIFTY26N2425400CE", qty: 130, entry: 160, mode: "LIVE", side: "CE", entry_ts: ts(16, 15, 0), group_id: "K" };
  const h = admin("HA_V1", ha), t = admin("TMA_V2", mix), u = user("TMA_V2", mix);
  eq("TC-UIPAN-0154", "LIVE and paper at the same time (Harbor, Timberwolf): the P&L, the kind and the bar are of the LIVE trade, the paper legs say that they are not counted, and what closed today is not counted twice",
    [cut(h.pnl), h.kind, h.bars.length, fact(h, "Closed today, before charges"), h.legs.map((l) => [l.name, l.paper, l.tags]), t.book, cut(t.pnl), cut(u.pnl), u.book, t.legs.map((l) => l.paper), say(t).filter((x) => x.includes("guards"))],
    [728, "Bought put", 1, "−₹390", [["Bought 24,800 PE", true, ["on paper, not counted"]], ["Bought 24,800 PE", false, []]], "LIVE", 1092, 1092, "LIVE", [true, true, false], []]);
}
/* ── the same for every strategy ── */
{
  const off = clone(VET); off.mode = "LIVE";
  eq("TC-UIPAN-0071", "a paper trade of a LIVE strategy is said quietly, the same book says nothing", [say(user("VET_V1", off)), say(user("VET_V1"))], [["quiet: This trade is on PAPER. The strategy trades LIVE from its next trade."], []]);
  eq("TC-UIPAN-0072", "a failed read keeps the last answer and says from when it is; before the first answer there is no model", [say(user("VET_V1", VET, { failed: true, readAt: ts(17, 13, 2) * 1000 })), cut(user("VET_V1", VET, { failed: true, readAt: ts(17, 13, 2) * 1000 }).pnl), modelOf("VET_V1", null, ctx("VET_V1"))], [["amber: Not updated since 13:02. The app did not answer. It tries again every few seconds."], 3568.5, null]);
  // every figure and word that is a rule, taken off the admin's answers; none may be anywhere in the model a standard user's page is drawn from
  const RULES = { IC_V2: ["136.3", "124.95", "09:18", "15:28", "09:16", "protection", "repair", "stop"], TSG_V1: ["35,000", "35000", "17.2", "18.1", "volatility", "09:16", "15:26", "wing", "stop"], TSG_V2: ["35,000", "₹3,500", "14:30", "12:00", "noon", "wing", "stop"], TMA_V2: ["287.1", "38.3", "BEARISH", "bearish", "overnight", "stop", "arget", "average"],
    VET_V1: ["99.7", "14.25", "channel", "14:30", "15:15", "signal", "stop", "arget"], ORB_V1: ["213", "25439", "25,439", "25461", "25388", "12:00", "range", "stop", "arget"], EMC_V1: ["87", "218", "14:00", "average", "cross", "stop", "arget"], BRK_V1: ["150", "243", "180", "S1", "stop", "arget"], SCALP_V1: ["130", "stop", "arget"], SCALP_V3: ["64", "100.00", "70.00", "stop", "arget"], SCALP_V5: ["65.00", "100.00", "stop", "arget"], HA_V1: ["70.00", "100.00", "stop", "arget", "average"] };
  const values = (o) => (o && typeof o === "object" ? Object.values(o).flatMap(values) : o === null || typeof o === "boolean" ? [] : [String(o)]);
  const leak = [];
  for (const id of Object.keys(RULES)) for (const [how, m] of [["standard answer", user(id)], ["admin answer, not yet known to be one", modelOf(id, clone(ALL[id]), ctx(id, { admin: false }))]]) {
    const text = values(m).join(" | ");
    for (const r of RULES[id]) if (text.includes(r)) leak.push(`${id} (${how}): ${r} in ${text.slice(Math.max(0, text.indexOf(r) - 60), text.indexOf(r) + 30)}`);
    for (const l of m.legs) if (l.stop !== null || l.way !== null || l.stopText || l.wayNote || l.trail) leak.push(`${id} (${how}): ${l.name} carries a stop`);
  }
  eq("TC-UIPAN-0073", "a standard user's model holds no stop, target, distance, time rule or reason, whatever the answer carried", leak, []);
  eq("TC-UIPAN-0074", "a button that closes one trade only where the app has such a route, and only while a leg is open", [Object.keys(ALL).filter((id) => admin(id).close.trade), admin("IC_V2", icState([])).close.trade, hasModel("BB_V1")], [["IC_V2", "TSG_V1", "TSG_V2", "ORB_V1", "EMC_V1", "BRK_V1"], false, false]);
  eq("TC-UIPAN-0075", "contracts, sizes and distances in words", [W.strikeWords("NIFTY26N2425450CE"), W.strikeWords("NIFTY26D0125450.5PE"), W.strikeWords("BANKNIFTY26DEC58000PE"), W.strikeWords("odd"), W.contract("NIFTY26D0125450CE").expiry, W.expiryWords("2026-12"), W.expiryWords("2026-11-24"), W.lotsOf("BANKNIFTY26DEC58000PE", 60), W.lotsOf("NIFTY26N2425450CE", 100), W.sizeWords(3, 195), W.sizeWords(1, 65), W.sizeWords(null, 100), W.pointsWords(145.4), W.pointsWords(6.64), W.pointsWords(1)],
    ["25,450 CE", "25,450.5 PE", "58,000 PE", "odd", "2026-12-01", "Dec", "24 Nov", 2, null, "3 lots (195)", "1 lot (65)", "quantity 100", "145 points", "6.6 points", "1 point"]);
  const ends = ["MANUAL", "KILL", "BROKER_EXIT", "UNWIND", "MTC_COST", "SL", "IV_SL_HEDGE", "MTM_SL", "TP", "MTM_TARGET", "MTM_BANK", "ADJ_TRAIL", "FLIP", "NEXT_OPEN", "EOD_MTC", "NOON_TIME", "EXPIRY_EOD", "WHATEVER", null];
  eq("TC-UIPAN-0076", "how a leg ended, in words; a standard user learns only what gives no rule away", [ends.map((r) => W.endedWords(r, true)), ends.map((r) => W.endedWords(r, false)).filter(Boolean)],
    [["closed by you", "closed by you", "closed at the broker", "entry not completed", "stop at the entry price", "stop hit", "stop hit", "stop hit", "target reached", "target reached", "profit booked", "trailing stop", "signal changed", "closed at the open", "end of day", "time limit", "expiry", "", ""], ["closed by you", "closed by you", "closed at the broker", "entry not completed"]]);
}
/* ── ── BB3_PAPER_20261226 ── (TD-370) Beacon: one BankNifty monthly option at a time, PAPER only for now ── */
{
  const B = (o = {}) => ({ ...clone(BB3), ...o }), m = admin("BB_V3", B()), u = user("BB_V3", B()), flat = (o) => B({ position: null, phase: "WAITING", ...o });
  eq("TC-BB3-0100", "Beacon (admin): the open call, its P&L, how far it is up, the stop's loss and the day's closed figure after charges; its own close button",
    [hasModel("BB_V3"), cut(m.pnl), m.lots, m.qty, m.mode, m.book, m.legs.map((l) => [l.name, l.stopText]), m.bars.map((b) => [b.left, b.end]), m.facts, say(m), m.close.trade],
    [true, 17610, 10, 300, "PAPER", "PAPER", [["Bought 57,900 CE", "631.13"]], [["Bought at 742.50, now 801.20", "+7.9%"]],
     [["In a trade since", "11:43"], ["If the stop is hit", "−₹33,411", "bad"], ["Closed today, after charges", "−₹31,262", "bad"]], [], true]);
  const w = (o, a = true) => (a ? admin : user)("BB_V3", flat(o)).waiting;
  eq("TC-BB3-0101", "Beacon waiting: the day's R1 and S1 for the admin; before the open, reading its history, done, refused; the others read only that it waits",
    [w({}), w({ levels: null }), w({ phase: "PRE_OPEN" }), w({ phase: "BOOTING", ready: false }), w({ phase: "DONE" }), w({ phase: "REFUSED", refused: "NO_WARMUP: no index warm-up by 15:00" }),
     w({}, false), w({ phase: "BOOTING", ready: false }, false), w({ phase: "PRE_OPEN" }, false)],
    ["Waiting for a 2-minute BankNifty close over 58,290.40 (a call) or under 57,810.15 (a put), with its band and RSI", "Waiting for the first BankNifty candles", "Waiting for the market to open",
     "Reading the BankNifty price history", "Done for today", "No trades today",
     "Waiting for the next entry", "Not ready yet: no new trades until its prices are loaded", "Waiting for the next entry"]);
  eq("TC-BB3-0102", "Beacon details for the admin: its rules from its settings, today's signals and trades, the next session",
    [detail(m, "Signals today"), detail(m, "Trades today"), detail(m, "Ended today"), detail(m, "Next session"), detail(m, "Watch only"), detail(m, "Limits"), detail(m, "BankNifty"),
     /over its upper band \(20, 1\.5\) and over R1 with RSI 14 over 70, 09:15 to 15:10; out on SuperTrend \(7, 2\)/.test(detail(m, "Rule")), /under 25, 09:15 to 12:30, only on a day that opened at or under the last close/.test(detail(m, "Rule")),
     /the first at most ₹800 for a call, ₹800 for a put, that traded 300 in the signal minute; stop 15% for a call, 10% for a put/.test(detail(m, "Option")),
     /a call of at most ₹500 at 15:21, sold at 09:20 of the next session/.test(detail(m, "Weekend call")), detail(admin("BB_V3", B({ cfg: { ...BB3.cfg, weekend_on: false, guard_on: false } })), "Weekend call") ?? null],
    ["call 10:20 (watched only), out 10:48; call 11:42", "2; at a loss: 1 call, 0 puts", "1 stop", "2026-11-18, a break of 1 day", "signals from 10:00 to 11:15 are watched, not traded",
     "one trade at a time; no more calls after 2 losing calls", "58,412.35 at 13:05; R1 58,290.40, S1 57,810.15, usual day range 612.50", true, true, true, true, null]);
  const wk = B({ phase: "HOLDING_OVERNIGHT", position: { ...BB3.position, leg: "weekend" } }), armed = B({ position: { ...BB3.position, side: "PE", symbol: "BANKNIFTY26NOV58800PE", leg: "put" }, day: { ...BB3.day, armed: true } });
  eq("TC-BB3-0103", "Beacon notes for the admin: the weekend call is held overnight, a put's slow exit is armed; neither for others; a refused day is a safety pause for everybody, its reason only in the admin's details",
    [say(admin("BB_V3", wk)), say(admin("BB_V3", armed)), say(user("BB_V3", wk)), say(user("BB_V3", armed)), say(admin("BB_V3", B({ phase: "REFUSED", refused: "NO_WARMUP: no index warm-up" }))), say(user("BB_V3", B({ phase: "REFUSED", refused: "NO_WARMUP: no index warm-up" })))],
    [["quiet: The weekend call: held overnight, sold at 09:20 of the next session."], ["quiet: Slow exit armed: it now leaves on a 10-minute SuperTrend, or at 15:20."], [], [],
     ["amber: Paused by a safety check: no new trades today. The open trade still closes by itself."], ["amber: Paused by a safety check: no new trades today. The open trade still closes by itself."]]);
  const vals = (o) => (Array.isArray(o) ? o.flatMap(vals) : o && typeof o === "object" ? Object.values(o).flatMap(vals) : typeof o === "string" ? [o] : []);
  const said = [u, user("BB_V3", wk), user("BB_V3", armed), user("BB_V3", flat({})), user("BB_V3", B({ phase: "REFUSED", refused: "NO_WARMUP: no index warm-up" }))].flatMap(vals).join(" | ");
  const leak = ["631", "58,290", "57,810", "612", "15:20", "15:21", "09:20", "10:20", "11:42", "SuperTrend", "RSI", "band", "stop", "arget", "eekend", "watch", "R1", "S1", "monthly", "₹800", "NO_WARMUP", "warm-up"].filter((r) => said.includes(r));
  eq("TC-BB3-0104", "Beacon (standard licence): the trade, its P&L and the day's closed figure, but no stop, level, signal, time rule or leg, whatever the answer carried",
    [cut(u.pnl), u.legs.map((l) => [l.name, l.stopText, l.stop ?? null]), u.facts, u.details, u.close.trade, leak], [17610, [["Bought 57,900 CE", "", null]], [["In a trade since", "11:43"], ["Closed today, after charges", "−₹31,262", "bad"]], [], true, []]);
}
/* ── SNX_V1_20261228 ── (TD-390) Sphinx: one Sensex weekly option at a time, three kinds of trade ── */
{
  const B = (o = {}) => ({ ...clone(SNX), ...o }), at = (h, m) => ({ now: ts(17, h, m) * 1000 }), a = (o, c) => admin("SNX_V1", B(o), c), u = (o, c) => user("SNX_V1", B(o), c), flat = (o) => ({ position: null, phase: "WAITING", trades: [], ...o });
  const m = a();
  eq("TC-SPHUI-0001", "Sphinx (admin): the open call, its P&L in Sensex units, the stop's loss, the day's closed figure after charges, which kind of trade it is; its own close button",
    [hasModel("SNX_V1"), cut(m.pnl), m.lots, m.qty, m.mode, m.book, m.kind, m.legs.map((l) => [l.name, l.expiry, l.stopText]), m.bars.map((b) => [b.left, b.end]), m.facts, say(m), m.close.trade],
    [true, 11300, 10, 200, "PAPER", "PAPER", "Bought call", [["Bought 84,300 CE", "19 Nov", "534.30"]], [["Bought at 712.40, now 768.90", "+7.9%"]],
     [["In a trade since", "11:43"], ["If the stop is hit", "−₹35,620", "bad"], ["Closed today, after charges", "−₹17,094", "bad"]], ["quiet: Range break: out at its stop, or at 15:11."], true]);
  const mor = { position: { ...SNX.position, leg: "morning", sl: 626.91, tp: 1246.7 } }, eve = { phase: "HOLDING_OVERNIGHT", position: { ...SNX.position, symbol: "SENSEX26N1984900PE", side: "PE", leg: "evening", sl: null, tp: null, entry: 402, mark: 450, carried: true } };
  eq("TC-SPHUI-0002", "the morning breakout shows the way to its target, the evening trade says that it stays overnight without a stop; for others neither the kind nor the target",
    [a(mor).bars.map((b) => [b.end, b.note]), say(a(mor)), a(eve).legs.map((l) => [l.name, l.stopText]), say(a(eve)), a(eve).bars.map((b) => b.end), say(u(mor)), say(u(eve)), u(mor).bars.map((b) => b.end)],
    [[["Target 1,246.70", "11% of the way to the target"]], ["quiet: Morning breakout: out at its stop, at its target, or at 15:01."], [["Bought 84,900 PE", ""]], ["quiet: Evening trade: held overnight, sold at 09:16 of the next session. It has no stop."], ["+11.9%"], [], [], ["+7.9%"]]);
  const w = (o, c) => a(flat(o), c).waiting, off = { evening: false, morning: false, break: false };
  eq("TC-SPHUI-0003", "Sphinx waiting: what can still come today by the clock, the switches and the losing trades; before the open, reading its history, done, refused",
    [w({}, at(9, 25)), w({}), w({}, at(14, 0)), w({}, at(15, 20)), w({ switches: { ...off, break: true } }), w({ switches: { ...off, evening: true } }), w({ switches: off }), w({ day: { ...SNX.day, losing: { morning: 2, break: 2 } } }), w({ levels: null }),
     w({ phase: "PRE_OPEN" }), w({ phase: "BOOTING", ready: false }), w({ phase: "DONE" }), w({ phase: "REFUSED", refused: "NO_WARMUP: too few sessions" }),
     w({ evening: { ...SNX.evening, why: "the contract ends before the next session" } }, at(14, 0)), w({ evening: { ...SNX.evening, why: "the contract ends before the next session" } }, at(10, 0))],
    ["Waiting for a Sensex candle over 84,790.40 or under 83,980.15, with its band and RSI, or for the first break of the day's range, from 09:35", "Waiting for a Sensex candle over 84,790.40 or under 83,980.15, with its band and RSI, or for a break of the range that the option market agrees with",
     "Waiting for the evening reading at 15:14", "Done for today", "Waiting for a break of the range that the option market agrees with", "Waiting for the evening reading at 15:14", "All three trades are off in Settings", "Waiting for the evening reading at 15:14",
     "Waiting for a Sensex candle outside its band, or for a break of the range that the option market agrees with", "Waiting for the market to open", "Reading the price history of Sensex, NIFTY and BankNifty", "Done for today", "No trades today",
     "No evening trade today: the contract ends before the next session", "Waiting for a Sensex candle over 84,790.40 or under 83,980.15, with its band and RSI, or for a break of the range that the option market agrees with"]);
  eq("TC-SPHUI-0004", "the gauge in one line: its reading, when, what a trade needs and the minutes without prices; before the first one with the reason; without a trade a quiet line says why the range break has to wait, only from 09:35 to 13:30 and only with the switch on",
    [detail(m, "Gauge"), detail(a({ gauge: { ...SNX.gauge, value: -0.4, missed: 0 } }), "Gauge"), detail(a({ gauge: { value: null, at: null, need: 1.25, minutes: 3, missed: 0, history: { S: 20, N: 20, B: 0 }, note: "starts at 09:21" } }), "Gauge"), detail(a({ gauge: null }), "Gauge"), detail(a({ gauge: { ...SNX.gauge, missed: 0, note: "Kite gives no option prices" } }), "Gauge"),
     ...[[{}], [{}, at(9, 25)], [{ heartbeat_ts: ts(17, 14, 0) }, at(14, 0)], [{ switches: { ...SNX.switches, break: false } }]].map(([o, k]) => say(a(flat({ gauge: { ...SNX.gauge, value: null, note: "Kite sends no open interest for the options" }, ...o }), k))), detail(m, "Gauge history")],
    ["+1.48 at 13:04: a range break needs +1.25 for a call, −1.25 for a put; 2 minutes without prices today", "−0.40 at 13:04: a range break needs +1.25 for a call, −1.25 for a put", "no reading yet: starts at 09:21 (the first break counts from 09:35)", "no reading yet (the first break counts from 09:35)",
     "+1.48 at 13:04: a range break needs +1.25 for a call, −1.25 for a put; no newer reading: Kite gives no option prices", ["quiet: Range break has to wait: Kite sends no open interest for the options."], [], [], [], "sessions it is read against: Sensex 20, NIFTY 20, BankNifty 19"]);
  const ev = (o) => detail(a({ evening: { ...SNX.evening, ...o } }), "Evening reading"), mv = { S: 0.42, N: 0.38, B: 0.31 };
  eq("TC-SPHUI-0005", "the evening reading in one line: the three moves, the price of the options against usual, what it says and why; before 15:14, and with the trade switched off",
    [ev({ moves: mv, mean: 0.37, now: 0.0005, usual: 0.0008, said: "call" }), ev({ moves: { ...mv, B: -0.1 }, mean: 0.233, said: "no", why: "the three indexes did not move the same way" }), ev({ moves: { ...mv, B: null }, mean: 0.4, said: "no", why: "the move of BankNifty is not known" }), ev({}),
     ev({ why: "the contract ends before the next session" }), detail(a({ switches: { ...SNX.switches, evening: false } }), "Evening reading")],
    ["Sensex +0.42, NIFTY +0.38, BankNifty +0.31 day ranges since the open, +0.37 on average (needs 0.25 the same way); options priced +0.05% from the index, +0.08% usually; it says call",
     "Sensex +0.42, NIFTY +0.38, BankNifty −0.10 day ranges since the open, +0.23 on average (needs 0.25 the same way); it says no: the three indexes did not move the same way",
     "Sensex +0.42, NIFTY +0.38, BankNifty — day ranges since the open, +0.40 on average (needs 0.25 the same way); it says no: the move of BankNifty is not known", "taken at 15:14", "taken at 15:14: the contract ends before the next session", "the evening trade is off"]);
  eq("TC-SPHUI-0006", "Sphinx details for the admin: the three trades from its settings, the option, today's signals, ends in the words of the contract, what is switched off",
    [detail(m, "Signals today"), detail(a({ signals: [["break", "PE", "10:12", false], ["break", "PE", "10:40", true], ["break", "PE", "10:51", false], ["morning", "CE", "11:02", false]].map(([leg, side, at, taken]) => ({ leg, side, at, exit: null, watched: false, taken })) }), "Signals today"), detail(a({ signals: [] }), "Signals today"), detail(m, "Last seen"), detail(m, "Trades today"), detail(m, "Ended today"), detail(a({ day: { ...SNX.day, exits: { TIME: 2, NEXT_MORNING: 1, MAKE_ROOM: 1, TP: 1, EOD: 1, KILL: 1, BROKER_FLAT: 1 } } }), "Ended today"), detail(m, "Sensex"), detail(m, "Limits"), detail(m, "Next session"),
     /3, 4, 5 or 6-minute Sensex candle closes outside its band \(20, 2\) and beyond R1 or S1, with RSI 14 over 70 or under 30, the first time in 30 minutes, and that level is within 0\.45 day ranges of the last close; stop 12%, target 75%, out by 15:01/.test(detail(m, "Morning breakout")),
     /From 09:35 to 13:30, when Sensex leaves the range of its first 20 minutes or of its last 40, and the gauge agrees; stop 25%, out by 15:11/.test(detail(m, "Range break")), /sold at 09:16 of the next session/.test(detail(m, "Evening trade")),
     /the weekly Sensex contract of 19 Nov, from 10 strikes in the money outward: the first that traded 200 units in the signal minute and costs at most 0\.5% of Sensex in the evening, 0\.875% during the day/.test(detail(m, "Option")), detail(a({ switches: { ...SNX.switches, morning: false } }), "Morning breakout").startsWith("off in Settings. ")],
    ["morning breakout, a call, at 09:31; range break, a call, at 11:42", "range break, a put, at 10:40; not bought: range break, a put, at 10:12, 10:51; morning breakout, a call, at 11:02", "none", "10:07 Range break up: the gauge is at +0.62, the options do not agree; 11:42 Range break, call: signal", "2; at a loss: 1 morning breakout, 0 range breaks", "1 stop", "2 time exit, 1 09:16 sale, 1 sold for the evening trade, 1 target, 1 square-off, 1 by you, 1 closed at the broker",
     "84,912.35 at 13:05; R1 84,790.40, S1 83,980.15, usual day range 702.50", "one trade at a time; an option still held is sold first when the evening trade comes; no more morning breakouts after 2 losing ones of a day, and the same for range breaks", "18 Nov", true, true, true, true, true]);
  const live = a({ mode: "LIVE", position: { ...SNX.position, mode: "LIVE" } }, { mode: "LIVE" });
  eq("TC-SPHUI-0007", "a LIVE Sphinx says that no order at the broker guards the trade; a refused day is a safety pause for everybody, its reason only in the admin's details",
    [live.book, say(live), say(a({ phase: "REFUSED", refused: "NO_WARMUP: too few sessions" }))[0], say(u({ phase: "REFUSED", refused: "NO_WARMUP: too few sessions" })), detail(a({ phase: "REFUSED", refused: "NO_WARMUP: too few sessions" }), "Why no trades")],
    ["LIVE", ["quiet: No order at the broker guards this trade. Only the app closes it, so keep the app running.", "quiet: Range break: out at its stop, or at 15:11."], "amber: Paused by a safety check: no new trades today. The open trade still closes by itself.",
     ["amber: Paused by a safety check: no new trades today. The open trade still closes by itself."], "NO_WARMUP: too few sessions"]);
  const vals = (o) => (Array.isArray(o) ? o.flatMap(vals) : o && typeof o === "object" ? Object.values(o).flatMap(vals) : typeof o === "string" ? [o] : []), x = u();
  const said = [x, u(mor), u(eve), u(flat({})), u(flat({ phase: "BOOTING", ready: false })), u({ phase: "REFUSED", refused: "NO_WARMUP: too few sessions" }), u(flat({ gauge: { ...SNX.gauge, note: "Kite sends no open interest for the options" } })), u(flat({ evening: { ...SNX.evening, why: "the contract ends before the next session" } }))].flatMap(vals).join(" | ");
  const leak = ["534", "626", "1,246", "84,790", "83,980", "702", "15:14", "15:01", "15:11", "09:16", "11:42", "RSI", "band", "stop", "arget", "vening", "orning", "reak", "gauge", "Gauge", "R1", "S1", "weekly", "NO_WARMUP", "overnight", "1.48", "interest", "contract ends"].filter((r) => said.includes(r));
  eq("TC-SPHUI-0008", "Sphinx (standard licence): the trade, its P&L and the day's closed figure, but no stop, level, gauge, kind of trade or time rule, whatever the answer carried",
    [cut(x.pnl), x.legs.map((l) => [l.name, l.stopText, l.stop ?? null]), x.facts, x.details, x.close.trade, u(flat({})).waiting, leak], [11300, [["Bought 84,300 CE", "", null]], [["In a trade since", "11:43"], ["Closed today, after charges", "−₹17,094", "bad"]], [], true, "Waiting for the next entry", []]);
  eq("TC-SPHUI-0009", "a Sensex contract is read from its name, also the last weekly of a month; 20 units a lot, 25 from the contract of 7 Jan 2027",
    [["SENSEX26N1984300CE", 200], ["SENSEX26DEC85000PE", 200], ["SENSEX2710785000CE", 200], ["SENSEX27JAN85000CE", 250], ["SENSEX2710185000CE", 40], ["SENSEX26N1984300CE", 30], ["NIFTY26N2425450CE", 195], ["BANKNIFTY26NOV57900CE", 300]].map(([s, q]) => { const k = W.contract(s); return [k.root, k.strike, k.type, W.expiryWords(k.expiry), W.lotsOf(s, q)]; }),
    [["SENSEX", 84300, "CE", "19 Nov", 10], ["SENSEX", 85000, "PE", "Dec", 10], ["SENSEX", 85000, "CE", "7 Jan", 8], ["SENSEX", 85000, "CE", "Jan", 10], ["SENSEX", 85000, "CE", "1 Jan", 2], ["SENSEX", 84300, "CE", "19 Nov", null], ["NIFTY", 25450, "CE", "24 Nov", 3], ["BANKNIFTY", 57900, "CE", "Nov", 10]]);
  eq("TC-SPHUI-0010", "how a Sphinx trade ended, in words; a standard user learns only what gives no rule away", [["SL", "TP", "TIME", "NEXT_MORNING", "MAKE_ROOM", "EOD", "KILL", "STALE"].map((r) => W.endedWords(r, true)), ["SL", "TP", "TIME", "NEXT_MORNING", "MAKE_ROOM", "EOD", "KILL", "STALE"].map((r) => W.endedWords(r, false)).filter(Boolean)],
    [["stop hit", "target reached", "time limit", "sold the next morning", "sold for the evening trade", "end of day", "closed by you", "closed by the app's check"], ["closed by you"]]);
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
