// frontend/scripts/test_kit_state.mjs — ── UI_SAY_IT_20261225 ── (TD-356) what the app says about itself:
//   TC-UIKIT-0013…0021 the shared reading of the Trading switch (switchStore.js)
//   TC-UIKIT-0022…0032 the words and the lines for what is off (appState.js)
//   TC-UIKIT-0033…0037 today's P&L: known or not (positionsRead.js)
//   TC-UIKIT-0038…0043 a renewed login, the hours, the paper trades that pause too (appState.js, marketSession.js)
//   node frontend/scripts/test_kit_state.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const load = (file) => import(`data:text/javascript;base64,${readFileSync(join(SRC, file)).toString("base64")}`);
const { makeSwitchStore } = await load("components/kit/switchStore.js");
const { headWord, nextHealth, offLines, pausesPaper, tradingWord } = await load("components/kit/appState.js");
const { NOTHING_READ, nextPositions } = await load("context/positionsRead.js");
let pass = 0, fail = 0;
const eq = (id, name, got, want) => {
  const a = JSON.stringify(got), b = JSON.stringify(want);
  if (a === b) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}  [got ${a}, want ${b}]`); }
};
/* a clock by hand: later() runs what was put off, tick() is one poll */
function bench(answers) {
  const b = { reads: 0, put: [], poll: null, seen: [] };
  const timers = { setTimeout: (f) => b.put.push(f), setInterval: (f) => { b.poll = f; return 7; }, clearInterval: () => { b.poll = null; } };
  const read = async () => { b.reads += 1; const a = answers.length > 1 ? answers.shift() : answers[0]; if (a instanceof Error) throw a; return a; };
  b.store = makeSwitchStore({ read, save: async (v) => (b.refuse ? { status: "error" } : { status: "ok", trade_on: v }), timers });
  b.settle = () => new Promise((r) => { setImmediate(r); });
  b.later = async () => { const f = b.put.shift(); f?.(); await b.settle(); };
  b.tick = async () => { b.poll?.(); await b.settle(); };
  b.off = b.store.subscribe(() => b.seen.push(b.store.get()));
  return b;
}
const ON = { trade_on: true }, OFF = { trade_on: false };

let b = bench([ON]);
eq("TC-UIKIT-0013", "nothing is said before the first answer", b.store.get(), null);
await b.settle();
eq("TC-UIKIT-0014", "on is shown at the first reading", [b.store.get(), b.seen], [true, [true]]);

b = bench([OFF, OFF]); await b.settle();
const before = b.store.get(); await b.later();
eq("TC-UIKIT-0015", "paused is said only after a second reading", [before, b.store.get(), b.reads], [null, false, 2]);

b = bench([ON, OFF, ON]); await b.settle(); await b.tick(); await b.later();
eq("TC-UIKIT-0016", "one stray 'off' (the backend could not read its file) is never shown", [b.store.get(), b.seen], [true, [true]]);

b = bench([ON, new Error("no answer"), {}]); await b.settle(); await b.tick(); await b.tick();
eq("TC-UIKIT-0017", "a failed reading and an answer without the switch keep the last one", [b.store.get(), b.seen], [true, [true]]);

b = bench([OFF, OFF]); await b.settle(); await b.later();
await b.store.save(true);
eq("TC-UIKIT-0018", "turning it on changes every place at once", [b.store.get(), b.seen], [true, [false, true]]);
b.refuse = true;
const said = await b.store.save(false).then(() => "saved", (e) => e.message);
eq("TC-UIKIT-0019", "when it was not saved, it says so and shows what stands", [said, b.store.get()], ['{"detail":"The switch still stands as it was. Try again."}', true]);

b = bench([OFF, OFF, ON]);
let release; const slow = new Promise((r) => { release = r; });
const late = makeSwitchStore({ read: () => slow, save: async (v) => ({ trade_on: v }), timers: { setTimeout() {}, setInterval: () => 1, clearInterval() {} } });
late.subscribe(() => {}); await late.save(true); release(OFF); await b.settle();
eq("TC-UIKIT-0020", "an answer that was on its way when it was turned on does not turn it back", late.get(), true);

b = bench([ON]); await b.settle(); const two = b.store.subscribe(() => {}); await b.settle();
const reads = b.reads; b.off(); const still = !!b.poll; two();
eq("TC-UIKIT-0021", "two places share one reading, and it stops with the last one", [reads, still, b.poll], [1, true, null]);

/* ── the words ── */
const GOOD = { loaded: true, backendUp: true, zerodhaConfigured: true, zerodhaConnected: true, angelConfigured: false, angelConnected: false, stoppedToday: false };
const say = (h, trading, session) => { const w = headWord({ ...GOOD, ...h }, trading, session); return `${w.word} · ${w.tone}`; };
eq("TC-UIKIT-0022", "the header says one thing, the worst first: starting, no connection, Zerodha, Angel One, trading",
  [say({ loaded: false }, false), say({ backendUp: false, zerodhaConnected: false }, false),
   say({ zerodhaConnected: false, angelConfigured: true }, false), say({ zerodhaConfigured: false, zerodhaConnected: false }, false),
   say({ angelConfigured: true }, false), say({}, false), say({ stoppedToday: true }, true), say({}, true), say({}, null)],
  ["Starting … · idle", "No connection · bad", "Zerodha signed out · bad", "Zerodha not set up · warn", "Angel signed out · bad",
   "Trading paused · warn", "No new trades today · warn", "Trading on · good", "Trading … · idle"]);
eq("TC-UIKIT-0023", "paused by the switch comes before stopped for today: today's stop ends by itself, the switch does not",
  tradingWord({ stoppedToday: true }, false).word, "Trading paused");

const lines = (h, trading, when) => offLines({ ...GOOD, ...h }, trading, when).map((l) => `${l.id} ${l.tone}: ${l.action}`);
const DAY = { session: true }, NIGHT = { session: false };
const ALL = { zerodhaConnected: false, angelConfigured: true };
eq("TC-UIKIT-0024", "all is well: no line", lines({ angelConfigured: true, angelConnected: true }, true, DAY), []);
eq("TC-UIKIT-0025", "in market hours each thing that is off has its line and its button, the brokers first",
  lines(ALL, false, DAY), ["zerodha bad: Log in to Zerodha", "angel bad: Log in to Angel One", "trading warn: Turn trading on"]);
eq("TC-UIKIT-0026", "outside market hours a signed-out broker is not news (a login ends every night), a paused switch is",
  lines(ALL, false, NIGHT), ["trading warn: Turn trading on"]);
eq("TC-UIKIT-0027", "before the open the lines stay away: 'Ready for the open' carries the same rows", lines(ALL, false, { before: true, panel: true }), []);
eq("TC-UIKIT-0028", "nothing is claimed before the first answer or without the app's backend",
  [lines({ loaded: false, ...ALL }, false, DAY), lines({ backendUp: false, ...ALL }, false, DAY)], [[], []]);
eq("TC-UIKIT-0029", "Zerodha not set up yet: Setup asks for it, no line about a login or a switch",
  lines({ zerodhaConfigured: false, zerodhaConnected: false }, false, DAY), []);
eq("TC-UIKIT-0030", "the switch not read yet: no line", lines({}, null, DAY), []);

const UP = { status: { backend: "UP" }, zerodha: { configured: true, connected: true }, angel: { configured: true, connected: true, enabled: true }, guard: { stopped: false } };
const h1 = nextHealth({}, UP);
const h2 = nextHealth(h1, { status: { backend: "UP" } });
const same = (h) => [h.backendUp, h.zerodhaConfigured, h.zerodhaConnected, h.angelConfigured, h.angelConnected, h.stoppedToday];
eq("TC-UIKIT-0031", "a reading that failed keeps the last answer: one slow call does not sign anybody out", [same(h1), same(h2)], Array(2).fill([true, true, true, true, true, false]));
const OUT = { ...UP, zerodha: { configured: true, connected: true, session_expired: true }, angel: { configured: true, connected: true, enabled: false }, guard: { stopped: true } };
const off = nextHealth(nextHealth(h1, OUT), OUT);
eq("TC-UIKIT-0032", "an expired login is signed out; an Angel account that is switched off is not expected to be signed in; the Stop button counts",
  [off.zerodhaConnected, off.angelConfigured, off.stoppedToday, headWord(off, true).word], [false, false, true, "Zerodha signed out"]);

/* ── today's P&L ── */
const OPEN = { open: [{ pnl: 10 }], closed: [{ pnl: 1200.5 }, { pnl: -200 }, {}], accounts: { zerodha: { ok: true } } };
const NO_BROKER = { open: [], closed: [], totals: { realised: 0, unrealised: 0, total: 0 }, accounts: { zerodha: { ok: false } } };
const short = (p) => [p.known, p.open.length, p.closed.length, p.realisedPnl];
const T = 1000000;
const first = nextPositions(NOTHING_READ, OPEN, T);
eq("TC-UIKIT-0033", "today's trades: known from the first good answer, closed P&L added up", [short(NOTHING_READ), short(first)], [[false, 0, 0, 0], [true, 1, 3, 1000.5]]);
eq("TC-UIKIT-0034", "Zerodha signed out: the zeros it sends are not today's P&L", short(nextPositions(NOTHING_READ, NO_BROKER, T)), [false, 0, 0, 0]);
eq("TC-UIKIT-0035", "one answer that failed changes nothing for a minute",
  [short(nextPositions(first, NO_BROKER, T + 15000)), short(nextPositions(first, null, T + 60000))], [[true, 1, 3, 1000.5], [true, 1, 3, 1000.5]]);
eq("TC-UIKIT-0036", "after a minute it is not known: signed out shows nothing, no connection keeps the rows",
  [short(nextPositions(first, NO_BROKER, T + 60001)), short(nextPositions(first, null, T + 60001))], [[false, 0, 0, 0], [false, 1, 3, 1000.5]]);
const back = nextPositions(nextPositions(first, null, T + 60001), { open: [], closed: [], partial: true }, T + 75000);
eq("TC-UIKIT-0037", "the next good answer is known again, also an empty one, and says when the second account is missing", [short(back), back.partial], [[true, 0, 0, 0], true]);

/* a renewed login, the hours, the paper trades that pause too */
const NO = { ...UP, zerodha: { configured: true, connected: false }, angel: { configured: true, connected: false, enabled: true } };
const out1 = nextHealth(h1, NO), out2 = nextHealth(out1, NO), cold = nextHealth({}, NO), renewed = nextHealth(out2, UP);
eq("TC-UIKIT-0038", "one 'signed out' while a login is renewed is not said, the second in a row is; at the start the first counts, and a login counts at once",
  [out1, out2, cold, renewed].map((h) => [h.zerodhaConnected, h.angelConnected]), [[true, true], [false, false], [false, false], [true, true]]);
eq("TC-UIKIT-0039", "a reading that fails in between does not count as the second", nextHealth(out1, { status: { backend: "UP" } }).zerodhaConnected, true);
eq("TC-UIKIT-0040", "a signed-out broker is red only while the market is open: every login ends at night",
  [say({ zerodhaConnected: false }, true, false), say({ angelConfigured: true }, true, false)], ["Zerodha signed out · warn", "Angel signed out · warn"]);
eq("TC-UIKIT-0041", "before 09:15 on a page without 'Ready for the open': an amber line that says until when",
  offLines({ ...GOOD, ...ALL }, true, { before: true }).map((l) => `${l.id} ${l.tone} ${l.text}`),
  ["zerodha warn Log in before the market opens at 09:15.", "angel warn Log in before the market opens at 09:15."]);
const paused = (fleet) => offLines(GOOD, false, { session: true, paperToo: pausesPaper(fleet) })[0].text;
eq("TC-UIKIT-0042", "paused: says that paper trades pause too, when a strategy that reads the switch is on paper",
  [paused({ strategies: [{ id: "TMA_V2", mode: "PAPER" }], idle: [{ id: "IC_V2", mode: "PAPER" }] }), paused({ strategies: [{ id: "TMA_V2", mode: "PAPER" }, { id: "IC_V2", mode: "LIVE" }] }), paused(null)],
  ["No new live trades. Open trades keep their stops and still exit. Some strategies pause their paper trades too.", ...Array(2).fill("No new live trades. Open trades keep their stops and still exit.")]);

/* the clock of the pages: weekends by itself, holidays from the app */
const RealDate = Date;
const at = (iso) => { globalThis.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [iso])); } }; };
process.env.TZ = "Asia/Kolkata";
const clock = await load("marketSession.js");
const day = () => [clock.isMarketOpen(), clock.isBeforeOpen(), clock.isHoliday()];
at("2026-11-17T13:05:00+05:30"); const open = day();
clock.setTradingDay(undefined); const unknown = day();
clock.setTradingDay(false); const holiday = day();
clock.setTradingDay(true); at("2026-11-17T09:05:00+05:30"); const early = day();
clock.setTradingDay(false); const earlyHoliday = day();
at("2026-11-21T13:05:00+05:30"); clock.setTradingDay(false); const saturday = day();
globalThis.Date = RealDate;
eq("TC-UIKIT-0043", "an NSE holiday is not market time, not before the open either; not heard yet = as before; a weekend is no holiday",
  { open, unknown, holiday, early, earlyHoliday, saturday },
  { open: [true, false, false], unknown: [true, false, false], holiday: [false, false, true], early: [false, true, false], earlyHoliday: [false, false, true], saturday: [false, false, false] });

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
