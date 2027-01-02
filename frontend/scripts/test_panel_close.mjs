/* eslint-env node, es2020 */
// frontend/scripts/test_panel_close.mjs — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 10) TC-UIPAN-0101…: the buttons that close one trade.
//   node frontend/scripts/test_panel_close.mjs
// These buttons place real orders. The REAL components and the REAL old panels, bundled with esbuild, in jsdom against a fake app backend that
// writes down what was sent: exactly one call per confirmed press, byte for byte the call of the old panel, and nothing before the question is answered.
import { ALL, BB3, SNX, CONDOR, LTP, NOW, VET, clone, icState, std } from "./panel_answers.mjs";
import { W, answer, app, done, load, ok, page as draw, same, size, sleep, tc, text, until } from "./panel_dom.mjs";

const M = load(`
import KillSwitch, { killWords } from "./components/KillSwitch.jsx";
import { CloseOnCard, useClose } from "./components/panel/CloseTrade.jsx";
import { HAS_CLOSE, modelOf } from "./components/panel/models.js";
import * as closing from "./components/panel/closing.js";
import IC from "./strategies/ic/ICPanel.jsx"; import T1 from "./strategies/tsg_v1/TSGV1Panel.jsx"; import T2 from "./strategies/tsg_v1/TSGV2Panel.jsx";
import ORB from "./strategies/orb/ORBPanel.jsx"; import BRK from "./strategies/brk/BRKPanel.jsx";
export { HAS_CLOSE, closing, killWords, modelOf };
const OLD = { IC_V1: IC, IC_V2: IC, IC_V4: IC, TSG_V1: T1, TSG_V2: T2, ORB_V1: ORB, BRK_V1: BRK };
function Panel(p) { const c = useClose(p); return <div><div id="end">{c.end}</div>{c.row}</div>; }
export function show(what, props) {
  const Old = OLD[props.id];
  return what === "panel" ? <Panel {...props} /> : what === "card" ? <CloseOnCard {...props} /> : what === "bar" ? <KillSwitch strategyId={props.id} /> : <Old strategyId={props.id} ltpMap={props.ltp} isPrimary onBecomePrimary={() => {}} />;
}`);

const SENTENCE = "This device can look, but it cannot change anything. To allow it, open Connections on the computer that runs Scalp.";
const refused = () => answer({ ok: false, code: "control_refused", detail: SENTENCE }, 403);
const buttons = () => [...document.querySelectorAll("#it button")].filter((b) => !b.closest("[role=dialog]")).map((b) => b.textContent.trim());
const button = (t) => [...document.querySelectorAll("#it button")].find((b) => !b.closest("[role=dialog]") && b.textContent.trim() === t);
const dialog = () => document.querySelector("[role=dialog]");
const inDialog = (t) => [...(dialog()?.querySelectorAll("button") || [])].find((b) => b.textContent.trim() === t);
const result = () => document.querySelector("[data-testid=close-result]");
const posts = () => app.sent.map((s) => `${s.method} ${s.url}`);
const LIVE = (id, o = {}) => ({ "GET /api/kill/eligibility": () => answer({ [id]: { eligible: true, mode: "LIVE", reason: "LIVE mode", in_flight: false, ...o } }) });
const NOT = (id, mode = "PAPER") => ({ "GET /api/kill/eligibility": () => answer({ [id]: { eligible: false, mode, reason: "", in_flight: false } }) });
/** draw one of them; the store of what is being closed starts empty. again: the same with something changed; reopen: after a look at another strategy */
async function page(what, props, routes, fn, fast) {
  M.closing.forget();
  await draw(M, () => M.show(what, props), routes, (h) => fn({ ...h, again: (more) => h.again(M.show(what, { ...props, ...more })), reopen: () => h.reopen(M.show(what, props)) }), fast);
}
const NAMES = { IC_V1: "Indica", IC_V2: "Icarus", IC_V4: "Icefield", TSG_V1: "Tigris", TSG_V2: "Tigris 2", ORB_V1: "Outrider", EMC_V1: "Ember", BB_V3: "Beacon", SNX_V1: "Sphinx", BRK_V1: "Breaker", VET_V1: "Velvet", TMA_V2: "Timberwolf" };
const dataOf = (id, o = {}) => { const a = clone(ALL[id] || (id === "BB_V3" ? BB3 : id === "SNX_V1" ? SNX : ALL.IC_V2)); return { ...a, ...o }; };
const model = (id, o = {}, c = {}) => M.modelOf(id, dataOf(id, o), { admin: true, name: NAMES[id], ltp: LTP, now: NOW, mode: "LIVE", ...c });
const props = (id, o = {}, c = {}) => ({ id, name: NAMES[id], admin: true, m: model(id, o, c) });
const flat = (id) => (id.startsWith("IC") ? { ...icState([], { latched_today: true }) } : { position: null, trades: [] });
const WITH = [...M.HAS_CLOSE];

await tc("TC-UIPAN-0101", "which buttons: one trade only where the app has a route for it, paper for LIVE, off for a paper trade; none for a paper trade without a route", async () => {
  const c = M.closing.choices, t = { open: true, legs: 4 };
  same([c({ id: "IC_V2", eligible: true, mode: "LIVE", book: "LIVE", ...t }), c({ id: "VET_V1", eligible: true, mode: "LIVE", book: "LIVE", ...t }), c({ id: "IC_V2", eligible: false, mode: "PAPER", book: "PAPER", ...t }), c({ id: "VET_V1", eligible: false, mode: "PAPER", book: "PAPER", ...t }),
    c({ id: "ORB_V1", eligible: false, mode: "OFF", book: "PAPER", ...t }), c({ id: "IC_V2", eligible: true, mode: "PAPER", book: "LIVE", ...t }), c({ id: "VET_V1", eligible: true, mode: "LIVE", book: null, open: false, legs: 0 }), c({ id: "VET_V1", eligible: false, mode: "PAPER", book: null, open: false, legs: 0 }),
    c({ id: "IC_V2", eligible: true, mode: "LIVE", book: "LIVE", open: true, legs: 0 }), c({ id: "VET_V1", eligible: true, mode: null, book: null, open: null, legs: 0 })],
  [["close", "kill"], ["kill"], ["close", "off"], [], ["close"], ["close", "kill"], ["paper"], [], ["kill"], ["kill"]]);
  same(WITH.filter((id) => !M.closing.canClose(id)).concat(Object.keys(NAMES).filter((id) => M.closing.canClose(id) && !M.HAS_CLOSE.has(id))), [], "the two lists differ");
});

await tc("TC-UIPAN-0102", "a press only asks: what is open in words with its P&L and what comes after; \"Stay in the trade\", Escape and a click beside the window send nothing", async () => {
  await page("panel", props("IC_V2"), { ...LIVE("IC_V2") }, async () => {
    await until(() => button("Close it and go to paper"), "both buttons");
    same(buttons(), ["Close this trade", "Close it and go to paper"]);
    button("Close this trade").click(); await until(dialog, "the question");
    const q = dialog().textContent;
    for (const w of ["Close Icarus now?", "4 legs are open, +₹3,364 before charges", "sold 25,450 CE, sold 24,800 PE, bought 26,300 CE and bought 23,900 PE", "real orders at the market price", "Icarus stays LIVE and makes no new trade today"]) ok(q.includes(w), `the question lacks "${w}": ${q}`);
    inDialog("Stay in the trade").click(); await until(() => !dialog(), "the window closes");
    button("Close it and go to paper").click(); await until(dialog, "the second question");
    ok(dialog().textContent.includes("Icarus is on PAPER afterwards: no more LIVE trades until you set it to LIVE in Settings"), dialog().textContent);
    W.dispatchEvent(new W.KeyboardEvent("keydown", { key: "Escape" })); await until(() => !dialog(), "Escape closes it");
    button("Close this trade").click(); await until(dialog, "the third question"); dialog().click(); await until(() => !dialog(), "a click beside it closes it");
    await sleep(30); same(app.sent, []);
  });
});

await tc("TC-UIPAN-0103", "\"Close this trade\" sends exactly what the old panel's button sends, once, for every strategy that has the button", async () => {
  let orbSent = null;
  const NEW = { BB_V3: "bb_v3", SNX_V1: "snx", EMC_V1: "emc_v1" };   // ── SNX_V1_20261228 ── ── EMBER_F_20270101 ── the three without an old panel, and their address
  for (const id of [...WITH].sort((a, b) => (a in NEW) - (b in NEW))) {
    const data = dataOf(id), route = Object.fromEntries(["ic/" + id, "tsg_v1", "tsg_v2", "orb_v1", "emc_v1", "bb_v3", "snx", "brk"].flatMap((p) => [[`GET /api/${p}/state`, () => answer(data)], [`POST /api/${p}/square_off`, () => answer({ ok: true, closed: 4 })]]));
    let old = null;
    if (id in NEW) old = orbSent.map((c) => JSON.parse(JSON.stringify(c).replaceAll("orb_v1", NEW[id])));   // ── BB3_PAPER_20261226 ── it has no old panel: Outrider's call, at its own address
    else await page("old", { id, ltp: LTP }, route, async () => {
      const tap = () => [...document.querySelectorAll("#it button")].find((b) => /square.off/i.test(b.textContent));
      await until(tap, `${id}: the old button`); tap().click(); await sleep(10); tap().click();
      await until(() => app.sent.length, `${id}: the old call`); await sleep(20); old = app.sent.slice(); if (id === "ORB_V1") orbSent = old;
    });
    ok(old?.length === 1 && (!(id in NEW) || JSON.stringify(old).includes(`/api/${NEW[id]}/square_off`)), `${id}: what it is compared with`);
    await page("panel", props(id), { ...route, ...NOT(id) }, async () => {
      await until(() => button("Close this trade"), `${id}: the button`); button("Close this trade").click(); await until(dialog, `${id}: the question`);
      inDialog("Close this trade").click(); await until(result, `${id}: what happened`); await sleep(20);
      same(app.sent, old, `${id}:`); same(app.sent.length, 1, `${id}: number of calls`);
    });
  }
});

await tc("TC-UIPAN-0104", "\"Close it and go to paper\" sends exactly what the old KILL bar sends, once", async () => {
  let old = null;
  const r = { ...LIVE("VET_V1"), "POST /api/kill/VET_V1": () => answer({ ok: true, strategy_id: "VET_V1", closed: 1, held: 2, remaining: 0, mode_flipped: true, detail: [], left: [], checked: true }) };
  await page("bar", { id: "VET_V1" }, r, async () => {
    const tap = (t) => [...document.querySelectorAll("#it button")].find((b) => b.textContent.startsWith(t));
    await until(() => tap("KILL"), "the old bar"); tap("KILL").click(); await until(() => tap("CONFIRM KILL"), "armed"); tap("CONFIRM KILL").click(); await until(() => app.sent.length, "the old call"); await sleep(20); old = app.sent.slice();
  });
  await page("panel", props("VET_V1"), r, async () => {
    await until(() => button("Close it and go to paper"), "the button"); same(buttons(), ["Close it and go to paper"]);
    button("Close it and go to paper").click(); await until(dialog, "the question"); inDialog("Close it and go to paper").click(); await until(result, "what happened"); await sleep(20);
    same(app.sent, old); same(posts(), ["POST /api/kill/VET_V1"]);
    ok(result().textContent.includes("Closed. Velvet is on PAPER now."), result().textContent);
  });
});

const CFG = { trade_execution_mode: "PAPER", lots: 3, paper_lots: { lots: 2 }, wing: { max: 4 } };
const offRoutes = (o = {}) => ({ ...NOT("IC_V2"), "POST /api/ic/IC_V2/square_off": () => answer({ ok: true, closed: 4 }), "GET /api/config": () => answer({ strategy_id: "IC_V2", config: CFG }),
  "POST /api/save_config": (init) => answer({ status: "ok", saved: JSON.parse(init.body).config }), ...o });
const paperIC = () => ({ id: "IC_V2", name: "Icarus", admin: true, m: M.modelOf("IC_V2", icState(CONDOR, { mode: "PAPER" }, { paper: true }), { admin: true, name: "Icarus", ltp: LTP, now: NOW }) });
const flatIC = () => M.modelOf("IC_V2", icState(CONDOR.map((l) => ({ ...l, state: "CLOSED", exit_price: l.ltp, exit_reason: "MANUAL", pnl: 1 })), { mode: "PAPER" }, { paper: true, state: "CLOSED" }), { admin: true, name: "Icarus", ltp: LTP, now: NOW });
const pressOff = async () => { await until(() => button("Close it and turn off"), "the button"); button("Close it and turn off").click(); await until(dialog, "the question"); inDialog("Close it and turn off").click(); await until(result, "what happened"); await sleep(20); };

await tc("TC-UIPAN-0105", "\"Close it and turn off\": the same close call, then the stored settings with nothing but the mode changed", async () => {
  await page("panel", paperIC(), offRoutes(), async (p) => {
    await until(() => button("Close it and turn off"), "both buttons"); same(buttons(), ["Close this trade", "Close it and turn off"]);
    ok(text().includes("The first keeps the strategy on"), text());
    button("Close it and turn off").click(); await until(dialog, "the question");
    ok(dialog().textContent.includes("a paper trade, so no order is sent") && dialog().textContent.includes("Icarus is off afterwards: no new trades until you turn it on in Settings"), dialog().textContent); inDialog("Stay in the trade").click(); await until(() => !dialog(), "closed");
    await pressOff();
    same(posts(), ["POST /api/ic/IC_V2/square_off", "POST /api/save_config"]);
    same(JSON.parse(app.sent[1].body), { strategy_id: "IC_V2", config: { ...CFG, trade_execution_mode: "OFF" } });
    p.again({ m: flatIC() }); await until(() => result().textContent.includes("Closed. Icarus is off now."), "the words"); 
  });
});

await tc("TC-UIPAN-0106", "it is not turned off when nothing was closed, and a setting that could not be saved is said", async () => {
  for (const [a, says] of [[{ ok: true, closed: 0 }, "Nothing was closed."], [{ ok: false, closed: 0, detail: "runtime not initialized" }, "It was not closed: the strategy is not running."]]) {
    await page("panel", paperIC(), offRoutes({ "POST /api/ic/IC_V2/square_off": () => answer(a) }), async () => { await pressOff(); same(posts(), ["POST /api/ic/IC_V2/square_off"]); ok(result().textContent.includes(says) && result().textContent.includes("still on PAPER"), result().textContent); });
  }
  for (const [name, o] of [["cannot be read", { "GET /api/config": () => answer({ config: {}, unreadable: true }) }], ["is refused", { "POST /api/save_config": refused }], ["is not taken over", { "POST /api/save_config": () => answer({ status: "ok", saved: CFG }) }]]) {
    await page("panel", paperIC(), offRoutes(o), async (p) => {
      await pressOff(); p.again({ m: flatIC() }); await until(() => result().textContent.includes("Closed. The strategy is still on PAPER, turn it off in Settings."), `a setting that ${name}`);
      same(app.sent.filter((s) => s.url.includes("square_off")).length, 1);
    });
  }
});

await tc("TC-UIPAN-0107", "one confirmed press is one call: a second press does nothing while it runs, in the panel and on the card", async () => {
  let done; const wait = new Promise((r) => { done = r; });
  await page("panel", props("IC_V2"), { ...LIVE("IC_V2"), "POST /api/kill/IC_V2": () => wait.then(() => answer({ ok: true, closed: 4, held: 4, remaining: 0, mode_flipped: true, detail: [], left: [], checked: true })) }, async () => {
    await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question");
    const yes = inDialog("Close it and go to paper"); yes.click(); yes.click(); await until(() => text().includes("Closing…"), "it says that it is closing");
    ok(text().includes("up to three minutes"), text()); ok(button("Close this trade").disabled && button("Close it and go to paper").disabled, "a button is still on");
    button("Close this trade").click(); await M.closing.closeNow("IC_V2", "close", []); await M.closing.closeNow("IC_V2", "kill", []); await sleep(20);
    same(posts(), ["POST /api/kill/IC_V2"]); done(); await until(result, "what happened");
  });
  await page("panel", props("IC_V2"), LIVE("IC_V2", { in_flight: true }), async () => { await until(() => text().includes("Closing…"), "a KILL started elsewhere"); ok(button("Close this trade").disabled, "the button is on"); });
});

/* every way a KILL can end: [report, tone, title, words that must be there] */
const PAPER_LATER = "Its settings cannot be read now, so nothing was changed in them. It opens no new LIVE trade, and the app sets it to PAPER as soon as they can be read.";   // ── SETTINGS_KEPT_20270102 ── kill_switch.PAPER_LATER, word for word
const K = (o) => ({ ok: true, strategy_id: "VET_V1", closed: 1, held: 2, remaining: 0, mode_flipped: true, detail: [], left: [], checked: true, ...o });
const STUCK = (o) => K({ ok: false, mode_flipped: false, remaining: 2, watching: true, detail: ["watching: mode switches to PAPER by itself once flat (up to 30 min)"], ...o });
const KILLS = [
  ["closed", K({ detail: ["manager frozen against re-entry", "last exit filled 4s after the close orders — flat"] }), "good", "Closed. Velvet is on PAPER now.", []],
  ["nothing was open", K({ closed: 0, held: 0 }), "good", "Velvet is on PAPER now.", ["Nothing was open."]],
  ["left at the broker", K({ ok: false, left: ["Still open at the broker: SELL 195 NIFTY26N2424700PE. Close it in Kite, unless these are your own lots."] }), "bad", "The trades of Velvet are closed and it is on PAPER, but look in Kite now.", ["Still open at the broker: SELL 195 NIFTY26N2424700PE."]],
  ["a stop order left", K({ ok: false, left: ["A stop order (GTT) for NIFTY26N2424700PE is still active at the broker, with no position behind it. Delete it in Kite, or it opens a new position when it fires."] }), "bad", "The trades of Velvet are closed and it is on PAPER, but look in Kite now.", ["A stop order for NIFTY26N2424700PE is still active"]],
  ["not checked", K({ checked: false }), "warn", "Closed. Velvet is on PAPER now.", ["could not check at the broker whether anything is left. Look there yourself"]],
  ["not switched", K({ mode_flipped: false, detail: ["positions flat but MODE FLIP FAILED — flip to PAPER manually in Settings"] }), "bad", "Closed, but Velvet is still LIVE.", ["set it to PAPER in Settings"]],
  // ── SETTINGS_KEPT_20270102 ── (DEF-466) closed, and its settings cannot be read: the app sets it to PAPER later
  ["paper later", K({ mode_flipped: false, mode_waits: true, detail: [PAPER_LATER] }), "warn", "Closed. Velvet goes to PAPER a little later.", ["Its settings cannot be read at the moment, so nothing was changed in them.", "It opens no new LIVE trade.", "the app sets it to PAPER by itself and tells you"]],
  ["paper later, nothing was open", K({ closed: 0, held: 0, mode_flipped: false, mode_waits: true, detail: [PAPER_LATER] }), "warn", "Velvet goes to PAPER a little later.", ["Nothing was open. Its settings cannot be read at the moment"]],
  ["paper later, and a restart would forget it", K({ mode_flipped: false, mode_waits: true, checked: false, detail: [`${PAPER_LATER} If the app is restarted before that, set it to PAPER in Settings.`] }), "warn", "Closed. Velvet goes to PAPER a little later.", ["If the app is restarted before that, set it to PAPER in Settings.", "could not check at the broker whether anything is left"]],
  ["paper later, left at the broker", K({ ok: false, mode_flipped: false, mode_waits: true, detail: [PAPER_LATER], left: ["Still open at the broker: SELL 195 NIFTY26N2424700PE. Close it in Kite, unless these are your own lots."] }), "bad", "The trades of Velvet are closed, but look in Kite now.", ["Still open at the broker: SELL 195 NIFTY26N2424700PE.", "goes to PAPER as soon as they can be read"]],
  ["not live, nobody can read its settings", { ok: false, error: "NOT_LIVE", mode: "UNKNOWN" }, "warn", "Nothing was sent: the settings of Velvet cannot be read right now.", ["The app has no open LIVE trade of it. If you see one in Kite (or Angel One), close it there."]],
  ["still open", STUCK({}), "bad", "Not everything is closed, and Velvet is still LIVE.", ["2 positions are still open. Look in Kite (or Angel One), then try again.", "goes to paper by itself"]],
  ["still open, not running", STUCK({ remaining: 1, not_running: true, detail: ["manager not running", "Still open: SELL 195 NIFTY26N2424700PE.", "The strategy is not running, so the app cannot close it: close it in Kite."] }), "bad", "Not everything is closed, and Velvet is still LIVE.", ["1 position is still open. The strategy is not running, so the app cannot close it: close it in Kite (or Angel One), and delete any order for it that still waits there.", "Still open: sold 24,700 PE 24 Nov (195)."]],
  ["not known", STUCK({ remaining: -1 }), "bad", "It is not known whether everything is closed, and Velvet is still LIVE.", ["Look in Kite (or Angel One) before anything else."]],
  ["not known, not running", STUCK({ remaining: -1, not_running: true, detail: ["manager not running", "The strategy is not running, so the app cannot close it: close it in Kite. Delete its stop order (GTT) there too, if it has one: left behind, it opens a new position when it fires."] }), "bad", "It is not known whether everything is closed, and Velvet is still LIVE.", ["The strategy is not running, so the app cannot close what is still open: close it in Kite (or Angel One), and delete any order for it that still waits there."]],
  ["closed there, not written down here", STUCK({ remaining: 1, detail: ["SELL 195 NIFTY26N2424700PE: closed at the broker, and the app has not written that down yet. Look in Kite, and do not close it a second time.", "watching: flips to PAPER when flat"] }), "bad", "Velvet is still LIVE: the app has not written down yet that its trade is closed.", ["Sold 24,700 PE 24 Nov (195): closed at the broker", "do not close it a second time."]],
  ["an order that waits", STUCK({ remaining: -1, detail: ["The entry order BUY 65 NIFTY26N2425450CE still waits at the broker, and the app could not cancel it. Cancel it in Kite, then press KILL again."] }), "bad", null, ["Cancel it in Kite, then try again."]],
  ["a buy without an answer", STUCK({ remaining: 1, detail: ["SNX_V1 closed 0", "a buy order is not settled: SENSEX26DEC84300CE", "watching: mode switches to PAPER by itself once flat (up to 30 min)"] }), "bad", "One buy order has no end yet, and Velvet is still LIVE.", ["No trade is open. Look at Orders in Kite; you need not close it again.", "Zerodha has not said yet how the order for 84,300 CE ended. The app asks again, and sells at once what it still buys.", "goes to paper by itself"]],
  ["a stop order in the way", STUCK({ detail: ["GTT 41230019 on NIFTY26N2425450CE (L1) STILL ARMED — delete in Kite, then retry", "2 open IC row(s) still in trades DB"] }), "bad", null, ["The stop order for 25,450 CE is still active at the broker, so nothing was sent for it. Delete it in Kite, then try again."]],
  ["running", { ok: false, error: "IN_FLIGHT" }, "warn", "Velvet is already being closed.", ["up to three minutes"]],
  ["not live", { ok: false, error: "NOT_LIVE", mode: "PAPER" }, "warn", "Nothing was sent: Velvet is on PAPER already.", []],
  ["no such strategy", { ok: false, error: "UNKNOWN_STRATEGY" }, "bad", "Nothing was closed: Velvet is not running.", ["close it in Kite (or Angel One), and delete any order for it that still waits there"]],
  ["it broke", { ok: false, error: "ADAPTER_ERROR: KeyError('x')" }, "bad", "Closing failed, and Velvet is still LIVE.", ["Look in Kite (or Angel One) what is still open, then try again."]],
  ["only looking", { ok: false, refused: true, error: SENTENCE }, "bad", "Nothing was sent, and nothing was closed.", [SENTENCE]],
  ["no answer", { ok: false, error: "TypeError: Failed to fetch" }, "bad", "The app did not answer.", ["may still be closing it", "Look here and in Kite (or Angel One)"]],
  ["no result", { ok: false, lost: true }, "bad", "It is not known whether anything was closed.", ["The app answers again, but it has no result", "Look which positions are open, here and in Kite (or Angel One). If Velvet is still LIVE, close it again."]],
  ["the connection broke off", { broken: true }, "warn", "The connection to the app broke off.", ["goes on there", "as soon as the app answers", "If that takes long, look in Kite (or Angel One)."]],
  ["an empty answer", { ok: false, error: "NO_RESPONSE" }, "bad", "The app did not answer.", []],
];
const RAW = /KILL|GTT|\bDB\b|MODE FLIP|manager|adapter|engine id|squareoff|ERROR|IN_FLIGHT|NOT_LIVE|UNKNOWN|TypeError|KeyError|row\(s\)|frozen/;
await tc("TC-UIPAN-0108", "every answer of a KILL in plain words: what is closed, what mode it is in, what to do now; the technical text is for the admin only", async () => {
  for (const [name, rep, tone, title, words] of KILLS) {
    for (const admin of [true, false]) {
      const w = M.killWords(rep, { name: "Velvet", admin }), all = [w.title, w.text, ...w.lines].join(" | ");
      ok(w.tone === tone && (title === null || w.title === title), `${name}: ${w.tone} "${w.title}"`);
      for (const x of words) ok(all.includes(x), `${name} (${admin ? "admin" : "user"}): "${x}" is missing in: ${all}`);
      if (!admin) ok(!RAW.test(all), `${name}: a standard user reads ${all}`);
      ok(!/KILL|GTT/.test(all), `${name}: ${all}`);
    }
  }
  same(M.killWords(KILLS.find((k) => k[0] === "it broke")[1], { name: "Velvet", admin: true }).lines, ["ADAPTER_ERROR: KeyError('x')"], "the admin's line:");
  const brk = M.killWords(STUCK({ detail: ["group still open — forced exit is retrying its GTT cancel (armed-GTT double-fire guard); retry KILL", "weekend kicker still open — its sell is being retried; retry KILL or sell it in Kite", "kill_close ERROR ValueError('x')", "adapter returned NoneType"] }), { name: "Timberwolf", admin: false });
  same(brk.lines, ["The app takes its stop order at the broker out first, then closes the trade. Try again in a minute.", "The second position is still open: its sell order is being repeated. Try again, or sell it in Kite (or Angel One).", "One part of it could not be closed."]);
  const shut = M.killWords(KILLS.find((k) => k[0].startsWith("closed there"))[1], { name: "Velvet" }); ok(!/still open|try again/.test([shut.title, shut.text, ...shut.lines].join(" ")), "it asks to close it once more");
  same(M.killWords(STUCK({ remaining: 2, not_running: true, detail: ["Still open: SELL 195 NIFTY26N2424700PE, BUY 195 NIFTY26N2425450CE (by the app's own records: compare with Kite first)."] }), { name: "Velvet" }).lines,
    ["Still open: sold 24,700 PE 24 Nov (195), bought 25,450 CE 24 Nov (195) (by the app's own records: compare with Kite first)."]);
});

await tc("TC-UIPAN-0109", "every answer of a close route in plain words, together with what is still open here", async () => {
  const w = (r, c = {}) => { const x = M.closing.resultWords({ what: "close", at: NOW, keys: ["L1", "L2"], ...r }, { name: "Icarus", admin: false, mode: "LIVE", book: "LIVE", left: 0, now: NOW + 2000, done: true, ...c }); return `${x.tone}: ${[x.title, x.text, ...x.lines].filter(Boolean).join(" ")}`; };
  const good = { answer: { ok: true, closed: 4 } };
  same([w(good), w(good, { done: false }), w(good, { done: undefined }), w(good, { mode: "PAPER", book: "PAPER", done: false }), w(good, { mode: "OFF", book: "PAPER" }), w(good, { left: 2 }), w(good, { left: 1, now: NOW + 61000 }), w({ ...good, gone: true }, { left: 1, now: NOW + 900000 }),
    w({ answer: { ok: true, closed: 0 } }, { left: 4 }), w({ answer: { ok: true, closed: 0 } }), w({ answer: { ok: false, closed: 0, detail: "KeyError: 'x'" } }, { left: 4 }), w({ answer: { ok: false, closed: 0, detail: "KeyError: 'x'" } }, { left: 4, admin: true }),
    w({ answer: { ok: false, error: "runtime not up" } }, { left: 1 }), w({ thrown: { refused: true, text: SENTENCE } }, { left: 4 }), w({ thrown: { refused: false, text: "TypeError: Failed to fetch" } }, { left: 4 }), w({ thrown: { refused: false, text: "x" } })],
  ["good: Closed. Icarus stays LIVE and makes no new trade today.", "good: Closed. Icarus stays LIVE and may trade again today.", "good: Closed. Icarus stays LIVE.", "good: Closed. Icarus stays on PAPER and may trade again today.", "good: Closed. Icarus is off, so it opens no new trade.",
    "info: The orders to close are out. Waiting for 2 legs to close.", "bad: 1 leg is still open after a minute. The app keeps trying. Look in Kite (or Angel One) too.", "good: Closed. Icarus stays LIVE and makes no new trade today.",
    "bad: Nothing was closed. An order may still be on its way, or the app could not read your positions at the broker just now. Try again in a minute, or close it in Kite (or Angel One), and delete any order for it that still waits there.", "good: It was already closed.",
    "bad: It was not closed. Try again, and look in Kite (or Angel One).", "bad: It was not closed. Try again, and look in Kite (or Angel One). KeyError: 'x'",
    "bad: It was not closed: the strategy is not running. Close it in Kite (or Angel One), and delete any order for it that still waits there.", `bad: Nothing was sent, and nothing was closed. ${SENTENCE}`,
    "bad: The app did not answer. The trade may still be open. Look here and in Kite (or Angel One) before you try again.", "good: Closed. The app gave no answer, but the trade is no longer open here."]);
});

await tc("TC-UIPAN-0110", "a bad result stays until it is dismissed, also after a look at another strategy; a good one goes with the panel", async () => {
  const bad = { ...LIVE("VET_V1"), "POST /api/kill/VET_V1": () => answer(STUCK({ remaining: 1 })) }, p = props("VET_V1");
  await page("panel", p, bad, async (h) => {
    await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question"); inDialog("Close it and go to paper").click(); await until(result, "the result");
    h.reopen();
    await until(result, "the result after coming back"); ok(result().textContent.includes("Not everything is closed"), result().textContent);
    [...result().querySelectorAll("button")].find((b) => b.textContent === "Dismiss").click(); await until(() => !result(), "dismissed"); same(posts(), ["POST /api/kill/VET_V1"]);
  });
  await page("panel", p, { ...LIVE("VET_V1"), "POST /api/kill/VET_V1": () => answer(K({})) }, async (h) => {
    await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question"); inDialog("Close it and go to paper").click(); await until(result, "the result");
    h.reopen(); await until(() => buttons().length, "back"); ok(!result(), "a good result is still there");
  });
});

await tc("TC-UIPAN-0111", "LIVE without a trade: a quiet \"Go to paper\" as the old bar had it, with its own question; a panel that could not be read still offers to close", async () => {
  const p = { id: "VET_V1", name: "Velvet", admin: true, m: M.modelOf("VET_V1", { ...clone(VET), mode: "LIVE", position: null }, { admin: true, name: "Velvet", now: NOW }) };
  await page("panel", p, { ...LIVE("VET_V1"), "POST /api/kill/VET_V1": () => answer(K({ closed: 0, held: 0 })) }, async () => {
    await until(() => button("Go to paper"), "the button"); ok(document.querySelector("#end").contains(button("Go to paper")), "it stands in the waiting line");
    button("Go to paper").click(); await until(dialog, "the question"); ok(dialog().textContent.includes("Put Velvet on paper now?") && dialog().textContent.includes("The app shows no open trade. If there is one after all, or an order is on its way, it is closed too, with real orders."), dialog().textContent); same(app.sent, []);
    inDialog("Go to paper").click(); await until(result, "the result"); same(posts(), ["POST /api/kill/VET_V1"]);
  });
  await page("panel", { ...p, m: null }, LIVE("VET_V1"), async () => { await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question"); ok(dialog().textContent.includes("cannot read right now what is open"), dialog().textContent); });
  await page("panel", { ...p, m: M.modelOf("VET_V1", { ...clone(VET), position: null }, { admin: true, name: "Velvet", now: NOW }) }, NOT("VET_V1"), async () => { await until(() => app.asked.includes("/api/kill/eligibility"), "asked"); await sleep(20); same([buttons(), text().trim()], [[], ""]); });
});

const ROW = (id, o = {}) => ({ id, key: `${id}:LIVE`, book: "LIVE", mode: "LIVE", state: "OPEN", open_legs: 4, unrealised: 3364, gross: 3364, carried: false, closed_trades: 0, ...o });
await tc("TC-UIPAN-0112", "the Dashboard card: \"Close…\" only in a trade, never in the car, never where no button could close it; it asks the app what is possible when it is pressed", async () => {
  const card = (row, o = {}) => ({ id: row.id, name: NAMES[row.id], row, ...o }), quiet = async (row, car = false) => { size(...(car ? [280, 240] : [1024, 768])); await page("card", card(row), LIVE(row.id), async () => { await sleep(20); same(buttons(), [], JSON.stringify(row)); same(app.asked.filter((a) => a.includes("kill")), []); }); size(1024, 768); };
  await quiet(ROW("IC_V2", { state: "CLOSED", open_legs: 0 })); await quiet(ROW("IC_V2", { state: "IDLE" })); await quiet(ROW("VET_V1", { book: "PAPER", mode: "PAPER" })); await quiet(ROW("IC_V2"), true);
  await page("card", card(ROW("IC_V2")), { ...LIVE("IC_V2"), "POST /api/ic/IC_V2/square_off": () => answer({ ok: true, closed: 4 }) }, async (p) => {
    same(buttons(), ["Close…"]); ok(!app.asked.includes("/api/kill/eligibility"), "it polls");
    button("Close…").click(); await until(dialog, "the question");
    const q = dialog().textContent;
    for (const w of ["Close Icarus now?", "4 legs are open, +₹3,364", "real orders at the market price", "Close this trade: Icarus stays LIVE and makes no new trade today.", "Close it and go to paper: no more LIVE trades until you set it to LIVE in Settings."]) ok(q.includes(w), `"${w}" is missing: ${q}`);
    same([...dialog().querySelectorAll("button")].map((b) => b.textContent), ["Stay in the trade", "Close this trade", "Close it and go to paper"]);
    inDialog("Stay in the trade").click(); await until(() => !dialog(), "closed"); same(app.sent, []);
    button("Close…").click(); await until(dialog, "the question again"); inDialog("Close this trade").click(); await until(() => dialog()?.textContent.includes("The orders to close are out"), "what happened");
    same(posts(), ["POST /api/ic/IC_V2/square_off"]); p.again({ row: ROW("IC_V2", { state: "CLOSED", open_legs: 0 }) }); await until(() => dialog()?.textContent.includes("Closed.Icarus stays LIVE and makes no new trade today."), "the words follow the trade");
    inDialog("OK").click(); await until(() => !dialog(), "closed");
  });
  await page("card", card(ROW("IC_V2", { book: "PAPER", mode: "PAPER" })), NOT("IC_V2"), async () => { button("Close…").click(); await until(dialog, "the question"); same([...dialog().querySelectorAll("button")].map((b) => b.textContent), ["Stay in the trade", "Close this trade", "Close it and turn off"]); });
  await page("card", card(ROW("VET_V1", { open_legs: 2 })), { ...LIVE("VET_V1"), "POST /api/kill/VET_V1": () => answer(STUCK({ remaining: 1 })) }, async () => {
    button("Close…").click(); await until(dialog, "the question"); same([...dialog().querySelectorAll("button")].map((b) => b.textContent), ["Stay in the trade", "Close it and go to paper"]);
    inDialog("Close it and go to paper").click(); await until(() => dialog()?.textContent.includes("Not everything is closed"), "the result"); same(posts(), ["POST /api/kill/VET_V1"]);
  });
  await page("card", card(ROW("VET_V1", { open_legs: 2 })), { "GET /api/kill/eligibility": () => answer({}, 500) }, async () => { button("Close…").click(); await until(dialog, "the answer"); ok(dialog().textContent.includes("Nothing was sent") && !inDialog("Close it and go to paper"), dialog().textContent); same(app.sent, []); });
});

await tc("TC-UIPAN-0113", "a refused call says that nothing was sent; a standard user never reads the technical reason", async () => {
  const user = { id: "ORB_V1", name: "Outrider", admin: false, m: M.modelOf("ORB_V1", std("ORB_V1", clone(ALL.ORB_V1)), { admin: false, name: "Outrider", ltp: LTP, now: NOW }) };
  for (const [ans, says] of [[refused, "Nothing was sent, and nothing was closed."], [() => answer({ ok: false, error: "The app could not close it. Try again; for a LIVE position also look in Kite (or Angel One)." }), "It was not closed."], [() => answer({ detail: "Traceback: KeyError" }, 500), "The app did not answer."]]) {
    await page("panel", user, { ...NOT("ORB_V1"), "POST /api/orb_v1/square_off": ans }, async () => {
      await until(() => button("Close this trade"), "the button"); button("Close this trade").click(); await until(dialog, "the question"); ok(!/stop|target|NIFTY 2/i.test(dialog().textContent), dialog().textContent);
      inDialog("Close this trade").click(); await until(result, "the result"); ok(result().textContent.includes(says) && !/Traceback|KeyError/.test(result().textContent), result().textContent); same(posts(), ["POST /api/orb_v1/square_off"]);
    });
  }
});

// ── a KILL whose answer cannot reach the page: an app that keeps `last` (the report of the strategy's last KILL, with a number) brings it with the poll ──
const TOLD = (o) => () => answer({ VET_V1: { eligible: true, mode: "LIVE", reason: "LIVE mode", in_flight: false, last: null, ...o } });
const gone = () => { throw new TypeError("Failed to fetch"); };
const pressKill = async () => { await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question"); inDialog("Close it and go to paper").click(); };
const asks = () => app.asked.filter((a) => a === "/api/kill/eligibility").length;

await tc("TC-UIPAN-0114", "the connection breaks off during a KILL: the panel says so and waits, asks every 2 seconds, and shows the result as soon as the app has one; the old result is not taken for the new one; one call", async () => {
  await page("panel", props("VET_V1"), { "GET /api/kill/eligibility": TOLD({ last: { ...K({}), id: 7 } }), "POST /api/kill/VET_V1": gone }, async () => {
    await pressKill(); await until(() => text().includes("The connection to the app broke off."), "it says that the connection broke off");
    ok(text().includes("Its result appears here as soon as the app answers") && !/\bClosed\b/.test(text()), text()); ok(button("Close it and go to paper").disabled, "the button is on"); ok(!result()?.textContent.includes("Dismiss"), "it can be put away while it waits");
    app.routes["GET /api/kill/eligibility"] = gone; await sleep(70); ok(text().includes("broke off"), "it gave up while the app does not answer");
    app.routes["GET /api/kill/eligibility"] = TOLD({ in_flight: true }); await sleep(70); ok(text().includes("broke off"), "it gave up while the KILL runs");
    app.routes["GET /api/kill/eligibility"] = TOLD({ eligible: false, mode: "PAPER", last: { ...K({}), id: 8 } }); await until(() => text().includes("Closed. Velvet is on PAPER now."), "the result");
    same(posts(), ["POST /api/kill/VET_V1"]);
  });
});

await tc("TC-UIPAN-0115", "the app answers again but has no result: it is asked once more, then the panel says that it is not known, never that it is closed; it stays until dismissed", async () => {
  await page("panel", props("VET_V1"), { "GET /api/kill/eligibility": TOLD({ last: { ...K({}), id: 7 } }), "POST /api/kill/VET_V1": gone }, async () => {
    await pressKill(); await until(() => result()?.textContent.includes("It is not known whether anything was closed."), "the words"); const t = result().textContent;
    ok(t.includes("Look which positions are open, here and in Kite (or Angel One). If Velvet is still LIVE, close it again.") && !/Closed|is on PAPER/.test(t) && result().dataset.tone === "bad", t); ok(!button("Close it and go to paper").disabled, "the button stays off");
    same(posts(), ["POST /api/kill/VET_V1"]);
  });
});

await tc("TC-UIPAN-0116", "a KILL that was started elsewhere: the button is off, the app is asked every 2 seconds, and its result appears by itself; a result from before is not shown", async () => {
  await page("panel", props("VET_V1"), { "GET /api/kill/eligibility": TOLD({ last: { ...K({}), id: 7 } }) }, async () => {
    await until(() => button("Close it and go to paper"), "the button"); await sleep(30); ok(!result(), "an old result"); ok(app.every.includes("setInterval 10000") && !app.every.includes("setInterval 2000"), app.every.join());
  });
  await page("panel", props("VET_V1"), { "GET /api/kill/eligibility": TOLD({ in_flight: true }) }, async () => {
    await until(() => text().includes("Closing…"), "it is being closed"); ok(button("Close it and go to paper").disabled, "the button is on"); const n = asks(); await sleep(80); ok(asks() > n, "it is not asked again"); ok(app.every.includes("setInterval 2000"), app.every.join());
    app.routes["GET /api/kill/eligibility"] = TOLD({ last: { ...STUCK({ remaining: 1 }), id: 9 } }); await until(() => result()?.textContent.includes("Not everything is closed, and Velvet is still LIVE."), "its result"); same(app.sent, []);
    [...result().querySelectorAll("button")].find((b) => b.textContent === "Dismiss").click(); await until(() => !result(), "dismissed"); await sleep(60); ok(!result(), "it came back");
  });
});

await tc("TC-UIPAN-0117", "an app that does not keep `last` (today's): a KILL without an answer is said at once, as now, and nothing asks faster; the old bar too", async () => {
  await page("panel", props("VET_V1"), { ...LIVE("VET_V1"), "POST /api/kill/VET_V1": gone }, async () => { await pressKill(); await until(() => result()?.textContent.includes("The app did not answer."), "the words"); ok(!app.every.some((e) => / 2000$/.test(e)), app.every.join()); });
  await page("panel", props("VET_V1"), LIVE("VET_V1", { in_flight: true }), async () => { await until(() => text().includes("Closing…"), "a KILL started elsewhere"); await sleep(40); ok(!app.every.some((e) => / 2000$/.test(e)), app.every.join()); });
  await page("bar", { id: "VET_V1" }, { ...LIVE("VET_V1"), "POST /api/kill/VET_V1": gone }, async () => {
    const tap = (t) => [...document.querySelectorAll("#it button")].find((b) => b.textContent.startsWith(t));
    await until(() => tap("KILL"), "the old bar"); tap("KILL").click(); await until(() => tap("CONFIRM KILL"), "armed"); tap("CONFIRM KILL").click(); await until(() => text().includes("KILL INCOMPLETE — mode NOT flipped.") && text().includes("TypeError: Failed to fetch"), "its old words"); ok(!app.every.some((e) => / 2000$/.test(e)), app.every.join());
  });
});

await tc("TC-UIPAN-0118", "the Dashboard card: the connection breaks off, it says so once and the result still comes", async () => {
  await page("card", { id: "VET_V1", name: "Velvet", row: ROW("VET_V1", { open_legs: 2 }) }, { "GET /api/kill/eligibility": TOLD({}), "POST /api/kill/VET_V1": gone }, async () => {
    button("Close…").click(); await until(dialog, "the question"); app.routes["GET /api/kill/eligibility"] = gone; inDialog("Close it and go to paper").click();
    await until(() => dialog()?.textContent.includes("The connection to the app broke off."), "it says so"); inDialog("OK").click(); await until(() => !dialog(), "put away"); await sleep(50); ok(!dialog(), "it comes back"); same(buttons(), ["Closing…"]);
    app.routes["GET /api/kill/eligibility"] = TOLD({ eligible: false, mode: "PAPER", last: { ...K({}), id: 3 } }); await until(() => dialog()?.textContent.includes("Closed. Velvet is on PAPER now."), "the result"); same(posts(), ["POST /api/kill/VET_V1"]);
  });
});

/* ── what the review found (round B) ── */
const TWIN = (id, o = {}) => ROW(id, { key: `${id}:PAPER`, book: "PAPER", mode: "PAPER_LIVE", ...o });
const press = async (t) => { await until(() => button(t), t); button(t).click(); await until(dialog, "the question"); };
const said = () => dialog()?.textContent || "";

await tc("TC-UIPAN-0155", "LIVE + PAPER: the paper copy of an open LIVE trade has no closing button on its card, for every strategy; the LIVE row has one and says real orders; a paper trade without a LIVE one keeps its button", async () => {
  for (const id of WITH) for (const mode of ["PAPER_LIVE", "PAPER"]) await page("card", { id, name: NAMES[id], row: TWIN(id, { mode }), twin: ROW(id, { mode }) }, LIVE(id), async () => { await sleep(10); same(buttons(), [], `${id} ${mode}:`); });
  await page("card", { id: "TSG_V2", name: "Tigris 2", row: ROW("TSG_V2", { mode: "PAPER_LIVE" }), twin: TWIN("TSG_V2") }, LIVE("TSG_V2"), async () => { await press("Close…"); ok(said().includes("This sends real orders at the market price.") && !said().includes("no order is sent"), said()); });
  await page("card", { id: "IC_V2", name: "Icarus", row: TWIN("IC_V2"), twin: ROW("IC_V2", { state: "CLOSED", open_legs: 0 }) }, LIVE("IC_V2"), async (h) => {
    await press("Close…"); ok(said().includes("It is a paper trade, so no order is sent."), said());
    h.again({ twin: ROW("IC_V2") }); await until(() => said().includes("What is open has changed"), "a LIVE trade began: the question goes"); inDialog("OK").click(); await until(() => !dialog(), "closed"); same([buttons(), app.sent], [[], []]);
  });
});

await tc("TC-UIPAN-0156", "\"Closed\" is said only when the app has read that the trade is gone: not while the panel cannot be read, the strategy is starting, or the day's list still has the LIVE trade", async () => {
  const p = props("EMC_V1"), boot = { ...clone(ALL.EMC_V1), position: null, phase: "BOOTING", trades: [] }, off = { ...boot, phase: "WAITING" }, m = (d, o = {}) => M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [], ...o });
  await page("panel", p, { ...LIVE("EMC_V1"), "POST /api/emc_v1/square_off": gone }, async (h) => {
    await press("Close this trade"); inDialog("Close this trade").click(); await until(result, "the result"); ok(result().textContent.includes("The trade may still be open"), result().textContent);
    for (const [name, x] of [["cannot be read", null], ["reads its prices", m(boot)], ["not running", m({ ...off, running: false })], ["the day's list has it", m(off, { rows: [ROW("EMC_V1")] })]]) {
      h.again({ m: x }); await sleep(20); ok(result()?.textContent.includes("The trade may still be open"), `${name}: ${result()?.textContent}`);
    }
    h.again({ m: m(boot) }); await sleep(10); h.again(p); await sleep(10); ok(result().textContent.includes("may still be open"), `the trade is there again: ${result().textContent}`);
    h.again({ m: m(off) }); await until(() => result()?.textContent.includes("no longer open here"), "it is really gone");
  });
  const w = (left, o = {}) => M.closing.resultWords({ what: "close", at: NOW, answer: { ok: true, closed: 1 }, ...o }, { name: "Ember", mode: "LIVE", book: "LIVE", left, now: NOW + (o.later || 1000) });
  same([w(null).title, w(null).tone, w(null, { later: 70000 }).title, w(null, { later: 70000 }).tone, w(0).title], ["The orders to close are out.", "info", "The orders to close are out, but it is not known whether everything is closed.", "bad", "Closed."]);
});

await tc("TC-UIPAN-0157", "\"Go to paper\" is offered only when the app knows that nothing is open; otherwise the button is \"Close it and go to paper\" and says that it cannot read what is open", async () => {
  const none = { ...clone(ALL.EMC_V1), position: null, phase: "WAITING", trades: [] }, m = (d, o = {}) => ({ id: "EMC_V1", name: "Ember", admin: true, m: M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [], ...o }) });
  await page("panel", m(none), LIVE("EMC_V1"), async () => { await until(() => button("Go to paper"), "nothing open"); same(buttons(), ["Go to paper"]); });
  for (const p of [m({ ...none, phase: "BOOTING" }), m({ ...none, running: false }), m(none, { rows: [ROW("EMC_V1")] })]) await page("panel", p, LIVE("EMC_V1"), async () => {
    await press("Close it and go to paper"); same(buttons(), ["Close it and go to paper"]); ok(said().includes("cannot read right now what is open") && said().includes("real orders") && !said().includes("no open trade"), said());
  });
});

await tc("TC-UIPAN-0158", "a question is good only for what it was asked about: when another trade begins, a leg goes or the size changes, it closes, says that nothing was sent, and the next press asks with the new words", async () => {
  const none = { ...clone(ALL.EMC_V1), position: null, phase: "WAITING", trades: [] }, m = (d) => ({ id: "EMC_V1", name: "Ember", admin: true, m: M.modelOf("EMC_V1", d, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [] }) });
  const second = clone(ALL.EMC_V1); second.position.entry = 95;       // the same contract, another trade
  for (const [from, label, to] of [[none, "Go to paper", clone(ALL.EMC_V1)], [clone(ALL.EMC_V1), "Close this trade", second], [clone(ALL.EMC_V1), "Close this trade", none]]) await page("panel", m(from), { ...LIVE("EMC_V1") }, async (h) => {
    await press(label); const yes = inDialog(label); h.again(m(to)); await until(() => said().includes("What is open has changed"), label); ok(said().includes("Nothing was sent.") && !inDialog(label), said());
    yes.click(); await sleep(20); same(app.sent, [], label); inDialog("OK").click(); await until(() => !dialog(), "closed");
  });
  await page("panel", props("IC_V2"), { ...LIVE("IC_V2"), "POST /api/ic/IC_V2/square_off": () => answer({ ok: true, closed: 4 }) }, async (h) => {
    await press("Close this trade"); h.again({ m: M.modelOf("IC_V2", clone(ALL.IC_V2), { admin: true, name: "Icarus", ltp: { ...LTP, NIFTY26N2425450CE: 70 }, now: NOW + 5000, mode: "LIVE" }) }); await sleep(20);
    ok(said().includes("Close Icarus now?"), `a new price took the question away: ${said()}`); inDialog("Close this trade").click(); await until(result, "sent"); same(posts(), ["POST /api/ic/IC_V2/square_off"]);
  });
});

await tc("TC-UIPAN-0159", "the same on the card, also when the trade changes while the app is asked what is possible", async () => {
  const next = ROW("IC_V2", { first_entry_ts: 200, last_event: { ts: 200 } }), was = ROW("IC_V2", { first_entry_ts: 100, last_event: { ts: 100 } });
  await page("card", { id: "IC_V2", name: "Icarus", row: was }, LIVE("IC_V2"), async (h) => { await press("Close…"); h.again({ row: next }); await until(() => said().includes("What is open has changed"), "it closes"); inDialog("OK").click(); await until(() => !dialog(), "closed"); await press("Close…"); ok(said().includes("Close Icarus now?"), said()); same(app.sent, []); });
  let go; const wait = new Promise((r) => { go = r; });
  await page("card", { id: "IC_V2", name: "Icarus", row: was }, { "GET /api/kill/eligibility": () => wait.then(() => LIVE("IC_V2")["GET /api/kill/eligibility"]()) }, async (h) => {
    button("Close…").click(); await sleep(10); h.again({ row: { ...next, open_legs: 2, unrealised: -500 } }); await sleep(10); go(); await until(dialog, "the question"); ok(said().includes("2 legs are open, −₹500"), said()); same(app.sent, []);
  });
});

await tc("TC-UIPAN-0160", "a question that was open while the page was in the background (a locked phone) is closed, in the panel and on the card", async () => {
  const hide = (v) => { Object.defineProperty(document, "hidden", { value: v, configurable: true }); document.dispatchEvent(new W.Event("visibilitychange")); };
  for (const [what, p, label] of [["panel", props("IC_V2"), "Close this trade"], ["card", { id: "IC_V2", name: "Icarus", row: ROW("IC_V2") }, "Close…"]]) await page(what, p, LIVE("IC_V2"), async () => {
    try { hide(true); hide(false); await sleep(10); ok(!dialog(), "a window without a question"); await press(label); hide(true); hide(false); await until(() => said().includes("The question was closed"), what); ok(!inDialog("Close this trade"), said()); inDialog("OK").click(); await until(() => !dialog(), "closed"); same(app.sent, []); } finally { hide(false); }
  });
});

await tc("TC-UIPAN-0161", "a LIVE trade of a strategy that is on PAPER now and has no close route: the card says why it cannot be closed here and what to do; \"try again\" only when the app gave no answer", async () => {
  for (const [mode, word] of [["PAPER", "on PAPER"], ["OFF", "off"]]) await page("card", { id: "TMA_V2", name: "Timberwolf", row: ROW("TMA_V2", { mode, open_legs: 2 }) }, NOT("TMA_V2", mode), async () => {
    await press("Close…"); ok(said().includes(`Timberwolf is ${word} now, so the app cannot close this LIVE trade from here. It goes on watching it.`) && said().includes("To close it now, close it in Kite (or Angel One), and delete any order for it that still waits there.") && !said().includes("Try again"), said()); same(app.sent, []);
  });
  await page("card", { id: "TMA_V2", name: "Timberwolf", row: ROW("TMA_V2", { mode: "PAPER" }) }, { "GET /api/kill/eligibility": () => answer({}, 500) }, async () => { await press("Close…"); ok(said().includes("Try again in a moment") && !said().includes("on PAPER"), said()); });
  await page("card", { id: "EMC_V1", name: "Ember", row: ROW("EMC_V1", { mode: "PAPER", open_legs: 1 }) }, NOT("EMC_V1"), async () => { await press("Close…"); ok(inDialog("Close this trade") && said().includes("real orders"), said()); });
});

await tc("TC-UIPAN-0162", "a warning stays after a look at another strategy while the trade is open: no answer, nothing closed, and orders that are out", async () => {
  for (const [name, r, says] of [["no answer", gone, "The app did not answer."], ["nothing closed", () => answer({ ok: true, closed: 0 }), "Nothing was closed."], ["orders are out", () => answer({ ok: true, closed: 1 }), "The orders to close are out."]]) await page("panel", props("EMC_V1"), { ...LIVE("EMC_V1"), "POST /api/emc_v1/square_off": r }, async (h) => {
    await press("Close this trade"); inDialog("Close this trade").click(); await until(result, "the result"); ok(result().textContent.includes(says), result().textContent); h.reopen(); await sleep(30); ok(result()?.textContent.includes(says), `${name}: gone after coming back`);
  });
});

await tc("TC-UIPAN-0163", "the question of \"Close it and go to paper\" says that no order is sent only when all of the trade is on paper", async () => {
  const q = (o) => M.closing.question(["kill"], { name: "Ember", mode: "LIVE", n: 1, pnl: 100, legs: ["bought 25,500 PE"], ...o }).text, PAPER = "It is a paper trade, so no order is sent for it. An order that is still on its way is cancelled.", REAL = "This sends real orders at the market price.";
  ok(q({ book: "PAPER" }).includes(PAPER) && !q({ book: "PAPER" }).includes(REAL), q({ book: "PAPER" }));
  for (const o of [{ book: "LIVE" }, { book: null }, { book: "PAPER", known: false }]) ok(q(o).includes(REAL) && !q(o).includes("no order"), JSON.stringify(o));
  const mix = clone(ALL.TMA_V2); mix.status.group.mode = "PAPER"; mix.status.kicker = { symbol: "NIFTY26N2425400CE", qty: 130, entry: 160, mode: "LIVE", side: "CE", entry_ts: 1, group_id: "K" };
  await page("panel", { ...props("TMA_V2"), m: M.modelOf("TMA_V2", mix, { admin: true, name: "Timberwolf", ltp: LTP, now: NOW, mode: "LIVE" }) }, LIVE("TMA_V2"), async () => { await press("Close it and go to paper"); ok(said().includes("1 leg is open") && said().includes("bought 25,400 CE") && said().includes(REAL), said()); });
});

await tc("TC-UIPAN-0171", "the Dashboard's list may know a second before the panel that the trade is closed: \"Closed.\" stays on the screen, and goes when a new trade opens", async () => {
  const p = props("EMC_V1"), flat = M.modelOf("EMC_V1", { ...clone(ALL.EMC_V1), position: null, phase: "WAITING", trades: [] }, { admin: true, name: "Ember", ltp: LTP, now: NOW, mode: "LIVE", rows: [] });
  await page("panel", p, { ...LIVE("EMC_V1"), "POST /api/emc_v1/square_off": () => answer({ ok: true, closed: 1 }) }, async (h) => {
    await press("Close this trade"); inDialog("Close this trade").click(); await until(result, "the result"); M.closing.markGone("EMC_V1"); await sleep(20); ok(result(), "lost because the panel was one read behind");
    h.again({ m: flat }); await sleep(20); ok(result()?.textContent.includes("Closed."), "closed"); h.again(p); await until(() => !result(), "a new trade");
  });
});

await tc("TC-UIPAN-0172", "a card speaks only for its own row: a closed paper copy does not turn the warning about the LIVE trade into \"Closed.\"", async () => {
  await page("card", { id: "EMC_V1", name: "Ember", row: TWIN("EMC_V1", { state: "CLOSED", open_legs: 0 }), twin: ROW("EMC_V1") }, { "POST /api/emc_v1/square_off": gone }, async () => {
    await M.closing.closeNow("EMC_V1", "close", ["x"]); await sleep(20); const r = M.closing.closingOf("EMC_V1").result; ok(r?.thrown && !r.gone, JSON.stringify(r));
  });
  await page("card", { id: "EMC_V1", name: "Ember", row: ROW("EMC_V1"), twin: null }, { ...LIVE("EMC_V1"), "POST /api/emc_v1/square_off": gone }, async (h) => {
    await press("Close…"); inDialog("Close this trade").click(); await until(() => M.closing.closingOf("EMC_V1").result, "the result"); h.again({ row: TWIN("EMC_V1", { state: "CLOSED", open_legs: 0 }), twin: ROW("EMC_V1") }); await sleep(20);
    ok(!M.closing.closingOf("EMC_V1").result.gone && document.body.textContent.includes("may still be open"), "the filter was changed to Paper");
  });
});

await tc("TC-UIPAN-0173", "the result \"… is on PAPER now\" goes when the strategy is LIVE again, also the one with a warning; not before the app itself has said PAPER, and what is left at the broker stays", async () => {
  for (const [rep, goes] of [[K({}), true], [K({ checked: false }), true], [K({ ok: false, left: ["Still open at the broker: SELL 195 NIFTY26N2424700PE. Close it in Kite, unless these are your own lots."] }), false]]) {
    await page("panel", props("VET_V1"), { ...LIVE("VET_V1"), "POST /api/kill/VET_V1": () => answer(rep) }, async (h) => {
      await pressKill(); await until(result, "the result"); await sleep(60); ok(result(), "it went although the app has not said PAPER yet");
      app.routes["GET /api/kill/eligibility"] = NOT("VET_V1")["GET /api/kill/eligibility"]; await h.again({}); await sleep(80); ok(result(), "it went while the strategy is on PAPER");
      app.routes["GET /api/kill/eligibility"] = LIVE("VET_V1")["GET /api/kill/eligibility"];
      if (goes) await until(() => !result(), "gone when it is LIVE again"); else { await sleep(80); ok(result(), "the warning about the broker went by itself"); }
    }, true);   // fast: the question of every 10 seconds comes every 20 ms
  }
});

await tc("TC-UIPAN-0174", "the old KILL bar: the result of a KILL is there after a look at another strategy meanwhile, for both kinds of end", async () => {
  for (const [rep, words] of [[STUCK({ remaining: 1 }), "KILL INCOMPLETE — mode NOT flipped."], [K({ ok: false, left: ["Still open at the broker: SELL 195 NIFTY26N2424700PE."] }), "look in Kite now"]]) {
    let end; const waits = new Promise((r) => { end = r; });
    await page("bar", { id: "VET_V1" }, { "GET /api/kill/eligibility": TOLD({}), "POST /api/kill/VET_V1": () => waits.then(() => answer(rep)) }, async (h) => {
      const tap = (t) => [...document.querySelectorAll("#it button")].find((b) => b.textContent.startsWith(t));
      await until(() => tap("KILL"), "the bar"); tap("KILL").click(); await until(() => tap("CONFIRM KILL"), "armed"); tap("CONFIRM KILL").click(); await until(() => posts().length === 1, "it was sent");
      app.routes["GET /api/kill/eligibility"] = TOLD({ in_flight: true }); await h.reopen(); await until(() => tap("KILLING"), "it says that it runs");
      app.routes["GET /api/kill/eligibility"] = TOLD({ last: { ...rep, id: 12 } }); end(); await until(() => text().includes(words), words); same(posts(), ["POST /api/kill/VET_V1"]);
    });
  }
});

// ── SNX_LIVE_SAFE_20261228 ── (DEF-343)
await tc("TC-UIPAN-0175", "a real Sphinx trade is closed while a part of its buy order has no answer from Zerodha: the page says so and what happens to the rest, not just \"Closed.\"; a trade that is still open is said first", async () => {
  const w = (a, left = 0) => { const x = M.closing.resultWords({ what: "close", at: NOW, answer: { ok: true, ...a } }, { name: "Sphinx", mode: "LIVE", book: "LIVE", left, now: NOW + 2000, done: false }); return `${x.tone}: ${x.title} ${x.text}`; };
  same([w({ closed: 1, waits: true }), w({ closed: 1, waits: false }), w({ closed: 1, waits: true }, 1), w({ closed: 0, waits: true })],
    ["warn: Closed, but its buy order is not confirmed yet. What it still buys is sold at once. If Sphinx goes on waiting for it, look at Orders in Kite.", "good: Closed. Sphinx stays LIVE and may trade again today.",
      "info: The orders to close are out. Waiting for 1 leg to close.", "good: It was already closed. "]);
  const r = { ...LIVE("SNX_V1"), "POST /api/snx/square_off": () => answer({ ok: true, closed: 1, waits: true }) };
  await page("panel", { ...props("SNX_V1"), m: model("SNX_V1", { mode: "LIVE", position: { ...SNX.position, mode: "LIVE" } }) }, r, async (h) => {
    await until(() => button("Close this trade"), "the button"); button("Close this trade").click(); await until(dialog, "the question"); inDialog("Close this trade").click(); await until(result, "what happened");
    h.again({ m: model("SNX_V1", { mode: "LIVE", position: null, trades: [] }) }); await until(() => result()?.textContent.includes("its buy order is not confirmed yet"), "the words"); same(posts(), ["POST /api/snx/square_off"]);
  });
});

await tc("TC-UIPAN-0176", "the sale of a real Sphinx trade has no answer from Zerodha yet: \"Close this trade\" and KILL say that it is on its way, that the app sells what is left by itself, and not to sell it in Kite meanwhile; once the trade is gone the words are the usual ones", async () => {
  const w = (a, left = 1, mode = "LIVE") => { const x = M.closing.resultWords({ what: "close", at: NOW, answer: { ok: true, ...a } }, { name: "Sphinx", mode, book: "LIVE", left, now: NOW + 2000, done: false }); return `${x.tone}: ${x.title} ${x.text}`; };
  const NOT = "Do not sell it in Kite meanwhile, or it may be sold twice.";
  same([w({ closed: 0, sale: true }), w({ closed: 0, sale: true }, null), w({ closed: 0, sale: true }, 0), w({ closed: 0, sale: false }).includes("Nothing was closed."), w({ closed: 1, sale: false }, 0)],
    [`warn: Its sale is not confirmed yet. The app asks Zerodha again, and sells by itself what is left. ${NOT}`, `warn: Its sale is not confirmed yet. The app asks Zerodha again, and sells by itself what is left. ${NOT}`, "good: It was already closed. ", true, "good: Closed. Sphinx stays LIVE and may trade again today."]);
  for (const admin of [true, false]) {
    const k = M.killWords(STUCK({ remaining: 1, detail: ["its sale is not settled: SENSEX26N1984300CE", "Still open: BUY 200 SENSEX26N1984300CE."] }), { name: "Sphinx", admin }), b = M.killWords(STUCK({ remaining: 1, detail: ["a buy order is not settled: SENSEX26N1984300CE"] }), { name: "Sphinx", admin });
    same([k.tone, k.title, k.text, k.lines[0]], ["bad", "Not everything is closed, and Sphinx is still LIVE.", `Its sale is on the way. ${NOT}`, "The sale of 84,300 CE is not confirmed yet. The app asks Zerodha again, and sells by itself what is left."], admin ? "admin" : "standard");
    same([b.text, b.lines[0]], ["No trade is open. Look at Orders in Kite; you need not close it again.", "Zerodha has not said yet how the order for 84,300 CE ended. The app asks again, and sells at once what it still buys."]);
  }
  const r = { ...LIVE("SNX_V1"), "POST /api/snx/square_off": () => answer({ ok: true, closed: 0, sale: true }) };
  await page("panel", { ...props("SNX_V1"), m: model("SNX_V1", { mode: "LIVE", position: { ...SNX.position, mode: "LIVE" } }) }, r, async () => {
    await until(() => button("Close this trade"), "the button"); button("Close this trade").click(); await until(dialog, "the question"); inDialog("Close this trade").click();
    await until(() => result()?.textContent.includes("Its sale is not confirmed yet."), "the words"); ok(result().textContent.includes(NOT), result().textContent); same(posts(), ["POST /api/snx/square_off"]);
  });
});

await tc("TC-UIPAN-0177", "KILL while one real order of Sphinx has no end yet: its words are about that order and say that the app does the rest; that Sphinx is still LIVE is said only when it is, a trade that is open as well is never left out, and the old KILL bar tells the same", async () => {
  const buy = "a buy order is not settled: SENSEX26N1984300CE", sale = "its sale is not settled: SENSEX26N1984300CE", open = "still open: SENSEX26N1984300CE", w = (detail, mode, remaining = 1) => { const k = M.killWords(STUCK({ remaining, detail, mode }), { name: "Sphinx", admin: false }); return `${k.title} ${k.text}`; };
  same([w([buy], "LIVE"), w([buy], "PAPER"), w([sale], "LIVE"), w([sale], "PAPER"), w([sale, buy], "LIVE", 2), w([open, buy], "LIVE", 2).startsWith("Not everything is closed, and Sphinx is still LIVE."), w([open, buy], "LIVE", 2).includes("still open")],
    ["One buy order has no end yet, and Sphinx is still LIVE. No trade is open. Look at Orders in Kite; you need not close it again.", "One buy order has no end yet. No trade is open. Look at Orders in Kite; you need not close it again.",
      "Not everything is closed, and Sphinx is still LIVE. Its sale is on the way. Do not sell it in Kite meanwhile, or it may be sold twice.", "Not everything is closed. Its sale is on the way. Do not sell it in Kite meanwhile, or it may be sold twice.",
      "Not everything is closed, and Sphinx is still LIVE. Its sale is on the way. Do not sell it in Kite meanwhile, or it may be sold twice.", true, true]);
  for (const detail of [[buy], [sale]]) {
    const rep = STUCK({ remaining: 1, detail, mode: "LIVE" });
    await page("bar", { id: "SNX_V1" }, { ...LIVE("SNX_V1"), "POST /api/kill/SNX_V1": () => answer(rep) }, async () => {
      const tap = (t) => [...document.querySelectorAll("#it button")].find((b) => b.textContent.startsWith(t));
      await until(() => tap("KILL"), "the bar"); tap("KILL").click(); await until(() => tap("CONFIRM KILL"), "armed"); tap("CONFIRM KILL").click();
      await until(() => text().includes("It waits for one order that Zerodha has not answered. The app does the rest by itself"), "the bar's words"); ok(!text().includes("position(s) still open"), text()); same(posts(), ["POST /api/kill/SNX_V1"]);
    });
  }
});

// ── SETTINGS_KEPT_20270102 BEGIN ── (DEF-466)
await tc("TC-KEPT-0090", "closed, and the settings of the strategy cannot be read: the panel and the old KILL bar say that PAPER follows by itself, not that the switch failed; the words go when the app says PAPER", async () => {
  const rep = K({ mode_flipped: false, mode_waits: true, detail: [PAPER_LATER] }), eli = { mode: "LIVE", eligible: true, reason: "LIVE mode", in_flight: false }, r = { "GET /api/kill/eligibility": () => answer({ VET_V1: { ...eli } }), "POST /api/kill/VET_V1": () => answer(rep) };
  await page("panel", props("VET_V1"), r, async (h) => {
    await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question"); inDialog("Close it and go to paper").click();
    await until(() => result()?.textContent.includes("Closed. Velvet goes to PAPER a little later."), "the words"); ok(result().dataset.tone === "warn" && !/did not work|trades again|still LIVE/.test(text()), text());
    await sleep(40); ok(result(), "it stays while the app still says LIVE");
    Object.assign(eli, { mode: "PAPER", eligible: false, reason: "" }); await until(() => !result(), "it goes when the app says PAPER"); same(posts(), ["POST /api/kill/VET_V1"]);
  }, true);
  const tap = (t) => [...document.querySelectorAll("#it button")].find((b) => b.textContent.startsWith(t)), box = () => document.querySelector("[data-testid=kill-later]"), press = async () => { await until(() => tap("KILL"), "the bar"); tap("KILL").click(); await until(() => tap("CONFIRM KILL"), "armed"); tap("CONFIRM KILL").click(); };
  Object.assign(eli, { mode: "LIVE", eligible: true, reason: "LIVE mode" });
  await page("bar", { id: "VET_V1" }, r, async () => {
    await press(); await until(box, "the bar's words");
    ok(box().textContent.includes(PAPER_LATER) && tap("KILL") && !/flip failed|still in LIVE|INCOMPLETE/.test(text()), text());
    Object.assign(eli, { mode: "PAPER", eligible: false, reason: "" }); await until(() => !box() && /on PAPER now|mode → PAPER/.test(text()), "then it is on PAPER"); same(posts(), ["POST /api/kill/VET_V1"]);
    Object.assign(eli, { mode: "LIVE", eligible: true, reason: "LIVE mode" }); await until(() => tap("KILL"), "the user sets it to LIVE again"); await sleep(60); ok(!box() && !text().includes("opens no new LIVE trade"), text());
  }, true);
  for (const what of ["bar", "panel"]) {
    Object.assign(eli, { mode: "LIVE", eligible: true, reason: "LIVE mode" });
    await page(what, what === "bar" ? { id: "VET_V1" } : props("VET_V1"), r, async () => {
      if (what === "bar") { await press(); await until(box, "the bar's words"); }
      else { await until(() => button("Close it and go to paper"), "the button"); button("Close it and go to paper").click(); await until(dialog, "the question"); inDialog("Close it and go to paper").click(); await until(result, "the words"); }
      Object.assign(eli, { mode: "OFF", eligible: false, reason: "" }); await until(() => !box() && !result(), `${what}: the user switches it off, the words go`);
    }, true);
  }
  Object.assign(eli, { mode: "LIVE", eligible: true, reason: "LIVE mode" });
  await page("bar", { id: "VET_V1" }, { ...r, "POST /api/kill/VET_V1": () => answer({ ...rep, ok: false, left: ["Still open at the broker: SELL 195 NIFTY26N2424700PE."] }) }, async () => {
    await press(); await until(() => document.querySelector("[data-testid=kill-left]"), "what is left"); const t = document.querySelector("[data-testid=kill-left]").textContent;
    ok(t.includes("its trades are closed, but look in Kite now") && !t.includes("and it is on PAPER") && t.includes("SELL 195") && t.includes(PAPER_LATER), t);
  });
  Object.assign(eli, { mode: "UNKNOWN", eligible: true, reason: "x" });
  await page("bar", { id: "VET_V1" }, { ...r, "POST /api/kill/VET_V1": () => answer({ ok: false, error: "NOT_LIVE", mode: "UNKNOWN" }) }, async () => {
    await press(); await until(() => text().includes("its settings cannot be read now, and the app has no open LIVE trade of it"), "the refusal"); ok(!text().includes("mode is UNKNOWN"), text());
  });
});
// ── SETTINGS_KEPT_20270102 END ──

done();
