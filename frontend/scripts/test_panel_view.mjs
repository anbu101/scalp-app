/* eslint-env node, es2020 */
// frontend/scripts/test_panel_view.mjs — ── UI_ONE_LOOK_20261225 ── (TD-360, findings 10, 16, 29 and 34) TC-UIPAN-0081…: the one panel as it is drawn,
// what it reads, and what stands under it. The numbers and words of each strategy: test_panel_models.mjs; the buttons: test_panel_close.mjs.
//   node frontend/scripts/test_panel_view.mjs
import { ALL, CONDOR, LTP, NOW, REPAIR, ROWS, TMA2, VET, clone, ember, emberDay, emberSensex, icState, std, ts, tsg2, STRANGLE, tsgLeg } from "./panel_answers.mjs";
import { answer, app, clock, done, load, ok, page, same, size, sleep, tc, text, until } from "./panel_dom.mjs";

const M = load(`
import StrategyPanel from "./components/panel/StrategyPanel.jsx"; import PanelHost from "./components/panel/PanelHost.jsx"; import { modelOf } from "./components/panel/models.js"; import * as closing from "./components/panel/closing.js";
import IC from "./strategies/ic/ICPanel.jsx"; import T1 from "./strategies/tsg_v1/TSGV1Panel.jsx"; import T2 from "./strategies/tsg_v1/TSGV2Panel.jsx"; import TMA from "./strategies/tma/TMAPanel.jsx"; import TMA2 from "./strategies/tma2/TMA2Panel.jsx";
import VET from "./strategies/vet/VETPanel.jsx"; import ORB from "./strategies/orb/ORBPanel.jsx"; import BRK from "./strategies/brk/BRKPanel.jsx"; import KillSwitch from "./components/KillSwitch.jsx";
import S1 from "./strategies/scalp/ScalpPanel.jsx"; import S3 from "./strategies/scalp_v3/ScalpV3Panel.jsx"; import S5 from "./strategies/scalpv5/ScalpV5Panel.jsx"; import HA from "./strategies/ha_v1/HAPanel.jsx";
const OLD = { IC_V1: IC, IC_V2: IC, IC_V4: IC, TSG_V1: T1, TSG_V2: T2, TMA_V1: TMA, TMA_V2: TMA2, VET_V1: VET, ORB_V1: ORB, BRK_V1: BRK, SCALP_V1: S1, SCALP_V3: S3, SCALP_V5: S5, HA_V1: HA };
export { closing, modelOf };
export const panel = (p) => <StrategyPanel {...p}><div id="buttons" /></StrategyPanel>;
export const host = (p) => <PanelHost {...p} />;
export const old = (id, ltp) => { const P = OLD[id]; return <><KillSwitch strategyId={id} /><P strategyId={id} ltpMap={ltp} isPrimary onBecomePrimary={() => {}} /></>; };
`);
const NAMES = { IC_V1: "Indica", IC_V2: "Icarus", TSG_V1: "Tigris", TSG_V2: "Tigris 2", TMA_V1: "Tomahawk", TMA_V2: "Timberwolf", VET_V1: "Velvet", ORB_V1: "Outrider", EMC_V1: "Ember", BRK_V1: "Breaker", SCALP_V1: "Scala", SCALP_V3: "Scenic", SCALP_V5: "Scribe", HA_V1: "Harbor" };
const IDS = Object.keys(ALL), it = (sel) => document.querySelector(`#it ${sel}`), all = (sel) => [...document.querySelectorAll(`#it ${sel}`)], tid = (t) => it(`[data-testid=${t}]`), words = (el) => (el ? el.textContent : null);
/** the drawing of one answer. o: admin, phone, ltp, plus what the page knows */
const draw = (id, data, o = {}) => { const { admin = true, phone = false, ...ctx } = o; return { id, idText: admin ? id.replace(/_/g, " ") : "", name: NAMES[id], accent: "#888888", mode: ctx.mode, phone, m: data && M.modelOf(id, data, { admin, name: NAMES[id], ltp: LTP, now: NOW, mode: "LIVE", rows: ROWS, ...ctx }) }; };
const see = (p, fn) => page(M, () => M.panel(p), {}, fn);
const follows = (a, b) => !!(a.compareDocumentPosition(b) & 4);

await tc("TC-UIPAN-0081", "from top to bottom: name, id, mode, what it is and the P&L; notes; facts; the progress bars; the legs; the buttons; the details", async () => {
  const d = clone(TMA2); d.status.group.sell.gtt_id = null;
  await see(draw("TMA_V2", d), async () => {
    same(words(it("section > div")), "TimberwolfTMA V2LIVECall spread · 2 lots+₹6,240");
    const parts = ["panel-text", "panel-notes", "progress", "panel-legs", "panel-details"].map(tid); parts.splice(4, 0, it("#buttons")); ok(parts.every(Boolean), "a part is missing");
    parts.slice(1).forEach((p, i) => ok(follows(parts[i], p), `part ${i + 1} stands above part ${i}`));
    same(all("[data-bar]").map((b) => [b.dataset.bar, b.dataset.progress, words(b)]), [["target", "32", "Sold at 191.40, now 142.10Target 38.3032% of the way to the target"], ["stop", "0", "145 points to the stopStop 287.100% of the way to the stop"]]);
    ok(["In a trade since", "Highest of the day, all trades", "If the stop is hit"].every((w) => text().includes(w)), text());
  });
  await see(draw("VET_V1", clone(VET)), async () => { const b = all("[data-bar]").map(words); ok(b[0].includes("Sold at 71.20, now 52.40. A falling price is profit.") && b[0].includes("All of it at 0") && b[0].includes("26% of the sold premium earned") && b.length === 3, JSON.stringify(b)); });
});

await tc("TC-UIPAN-0082", "a column nobody would fill is not drawn: Stop and Way to the stop only where no bar shows the stop, and never for a standard user", async () => {
  const heads = async (id, d, o) => { let h; await see(draw(id, d, o), async () => { h = all("thead th").map(words).join(" | "); ok(all("tbody tr").every((r) => [...r.children].reduce((n, c) => n + c.colSpan, 0) === all("thead th").length), "a row has other columns than the head"); }); return h; };
  const five = "Leg | Expiry | Entry | Now | P&L", seven = "Leg | Expiry | Entry | Now | Stop | Way to the stop | P&L";
  same([await heads("TMA_V2", clone(TMA2)), await heads("VET_V1", clone(VET)), await heads("IC_V2", icState([...CONDOR, REPAIR])), await heads("IC_V2", std("IC_V2", icState([...CONDOR, REPAIR])), { admin: false }), await heads("TSG_V1", clone(ALL.TSG_V1)), await heads("ORB_V1", clone(ALL.ORB_V1)), await heads("BRK_V1", clone(ALL.BRK_V1))], [five, five, seven, five, seven, seven, seven]);
});

await tc("TC-UIPAN-0083", "on the phone a leg is two lines, not a row of a table; the expiry stands in the head while all legs share it", async () => {
  for (const id of IDS) {
    await see(draw(id, clone(ALL[id]), { phone: true }), async () => { ok(!it("table") && all("[data-testid=panel-leg]").length > 0, `${id}: ${it("table") ? "a table" : "no legs"}`); ok(!text().includes("undefined") && !text().includes("NaN") && !text().includes("null"), `${id}: ${text()}`); });
  }
  await see(draw("IC_V2", icState(CONDOR), { phone: true }), async () => { ok(words(tid("panel-text")).endsWith("24 Nov"), words(tid("panel-text"))); same(words(all("[data-testid=panel-leg]")[0]), "Sold 25,450 CE+₹3,44296.00 → 78.35, stop 136.300%"); });
});

/* what must not reach a standard user's page: every level, threshold and time rule of the admin's answer, in the ways it could be written */
const RULES = {
  IC_V2: [136.3, 124.95], TSG_V1: [35000, 3500, "volatility"], TSG_V2: [35000, 3500, 150, "volatility", "noon"], TMA_V2: [287.1, 38.3, "41230019"], VET_V1: [99.7, 14.25, "15:15", "14:30"], ORB_V1: [213, 25439, 25461.2, 25388.6], EMC_V1: [82.6, 25594.7, 25531.6, "11:19", "15:01", "rend", "rap", "crowd", "verages", "NIFTY 2"], BRK_V1: [150, 243, 180, 176.2],
  SCALP_V1: [130, 200], SCALP_V3: [64, 70, 90], SCALP_V5: [65, 100], HA_V1: [70, 100],
};
const written = (v) => (typeof v === "string" ? [v] : [v.toFixed(2), v.toLocaleString("en-IN", { minimumFractionDigits: 2 }), ...(v >= 1000 ? [v.toLocaleString("en-IN"), String(v)] : [`"${v}"`])]);
await tc("TC-UIPAN-0084", "a standard user's page (text, tooltips, attributes) holds no stop, target, level or time rule and no name of a leg that tells one, whatever the answer carried", async () => {
  for (const id of IDS) {
    for (const [what, d] of [["the standard answer", std(id, clone(ALL[id]))], ["an admin's answer", clone(ALL[id])]]) {
      for (const phone of [false, true]) {
        await see(draw(id, d, { admin: false, phone }), async () => {
          const html = it("section").outerHTML.replace(/ style="[^"]*"/g, "");
          for (const v of RULES[id].flatMap(written)) { const hit = html.match(new RegExp(`.{0,80}(?<![\\d,.])${v.replace(/[.]/g, "\\.")}(?![\\d]|[.,]\\d).{0,40}`)); ok(!hit, `${id}, ${what}: ${v} in ${hit?.[0]}`); }
          ok(!/ADJ|NOON|L\d#|protection|repair|condor hint|(stop|target) (hit|reached)/i.test(html.replace("Iron condor", "")), `${id}, ${what}: ${html.match(/.{40}(ADJ|NOON|L\d#|protection|repair).{20}/i)?.[0]}`);
          ok(all("[data-bar=target], [data-bar=stop], [data-bar=day], [data-bar=index], [data-testid=panel-trail]").length === 0 && !tid("panel-details"), `${id}, ${what}: a bar to a level, or the details`);
          ok(!id.startsWith("ORB") || all("[data-bar]").length === 1, `${id}: no bar`);
        });
      }
    }
  }
});

await tc("TC-UIPAN-0085", "without a price nothing jumps and nothing is guessed: the bar keeps its rows and waits, the P&L is a dash, never ₹0", async () => {
  const shape = () => all("[data-bar]").map((b) => [b.dataset.bar, b.children.length, [...b.children].map((c) => c.style.minHeight || c.style.height).join("/")]);
  for (const [id, d] of [["TMA_V2", clone(TMA2)], ["VET_V1", clone(VET)], ["ORB_V1", clone(ALL.ORB_V1)]]) {
    let full; await see(draw(id, d), async () => { full = shape(); });
    const bare = clone(d); if (bare.position) { bare.position.mark = null; bare.position.mark_src = null; if (bare.position.wing) bare.position.wing.mark = null; } if (bare.spot) bare.spot = { ltp: null };
    await see(draw(id, bare, { ltp: {} }), async () => { same(shape(), full, `${id}: the bars`); ok(all("[data-bar]").every((b) => b.dataset.progress === "" && b.textContent.includes("Waiting for a price")), `${id}: ${all("[data-bar]").map(words)}`); same(words(tid("panel-pnl")), "—", `${id}: `); ok(!/₹0(?!\d)/.test(text()), `${id}: ${text()}`); });
  }
});

await tc("TC-UIPAN-0086", "nothing read yet is \"Loading…\", a strategy that cannot be read says so: no figure, no \"nothing open\"", async () => {
  for (const wait of ["Loading…", "cannot be read right now, the app tries again every few seconds"]) await see({ ...draw("VET_V1", null, { mode: "LIVE" }), mode: "LIVE", wait }, async () => { same(words(it("section")), `VelvetVET V1LIVE${wait}`); });
});

const JARGON = /\b(KILL|square[- ]?off|MTM|LTP|SL|TP|GTT|hedge|wing|IV|MTC|DTE|OTM|ITM|FLAT|ARMED|EOD|XOVER|ADJ|NIFTY\d\w+)\b/i;
await tc("TC-UIPAN-0087", "no word of the trade's machine room outside the details, for nobody", async () => {
  const more = { IC_V1: icState([...CONDOR.map((l) => ({ ...l, carried: true, entry_date: "2026-11-16", gtt_ids: [] })), REPAIR], { mode: "PAPER" }, { mtc_fired: true, carry_committed: true }), TSG_V2: tsg2([...STRANGLE, tsgLeg("L2ADJ1", "BUY", "PE", 24650, 140, 151.5, 0.15, { iv_threshold: null }), tsgLeg("NOON", "BUY", "CE", 25500, 110, 121, 0.14, { iv_threshold: null })]) };
  const idle = [ember(), emberSensex(), ember({ day: { ...emberDay, entries: 1, losing: 1 } }), ember({ size: { lots: 0, lot: 65, tag: "skip" }, phase: "REFUSED", refused: "DTE_SKIP: 2 sessions left, x 0" }),   // ── EMBER_F_20270101 ── Ember while it waits: the whole idea of the day in words
    ember({ readings: { ...ember().readings, quiet: null, loud: null, note: "no option prices of NIFTY since 10:12" } }), ember({ phase: "REFUSED", refused: "EMC_NO_HISTORY: NIFTY: the option prices of only 3 of its last 14 sessions are stored on this computer, Ember needs 9" })].map((d) => ["EMC_V1", d]);
  for (const [id, d] of [...Object.entries(ALL), ...Object.entries(more), ...idle]) for (const admin of [true, false]) for (const phone of [false, true]) await see(draw(id, admin ? clone(d) : std(id, clone(d)), { admin, phone }), async () => { const t = text(); ok(!JARGON.test(t), `${id} ${admin ? "admin" : "user"}: "${t.match(JARGON)?.[0]}" in ${t}`); });
});

await tc("TC-UIPAN-0088", "the details are the admin's and closed; the legs of a trade that has ended stand in a fold for everybody", async () => {
  await see(draw("TMA_V2", clone(TMA2)), async () => { const b = tid("panel-details").querySelector("button"); same([words(b), b.getAttribute("aria-expanded"), tid("panel-details").querySelector("dl")], ["›Details", "false", null]); b.click(); await until(() => tid("panel-details").querySelector("dl"), "it opens"); ok(text().includes("Stop order at the broker") && text().includes("number 41230019"), text()); });
  const ended = icState(CONDOR.map((l) => ({ ...l, state: "CLOSED", exit_price: l.ltp, exit_reason: "SL", pnl: 100, ltp: null, open_pnl: null })));
  for (const admin of [true, false]) await see(draw("IC_V2", admin ? ended : std("IC_V2", ended), { admin }), async () => {
    same([it("section").dataset.open, words(tid("panel-pnl")), words(tid("panel-pnl-word")), tid("panel-legs"), tid("progress")], ["0", "+₹400", "closed today, before charges", null, null]); const b = tid("panel-details").querySelector("button"); same(words(b), admin ? "›Details" : "›Legs of the last trade"); b.click(); await until(() => tid("panel-legs"), "the legs"); same(all("[data-testid=panel-leg]").length, 4);
  });
  await see(draw("VET_V1", { ...clone(VET), position: null, today_net: 0, day: { entries: 0, closed_today: 0 } }, { admin: false }), async () => { same([tid("panel-details"), words(it("section"))], [null, "VelvetPAPERWaiting for the next entry"]); });
});

/* ── the panel with what it reads ── */
clock(NOW);
const R = (id, d) => { const ok200 = (x) => () => answer(x); return id.startsWith("IC") ? { [`GET /api/ic/${id}/state`]: ok200(d) } : id === "TSG_V1" ? { "GET /api/tsg_v1/state": ok200(d) } : id === "TSG_V2" ? { "GET /api/tsg_v2/state": ok200(d) } : id === "VET_V1" ? { "GET /api/vet/state": ok200(d) } : id === "ORB_V1" ? { "GET /api/orb_v1/state": ok200(d) } : id === "EMC_V1" ? { "GET /api/emc_v1/state": ok200(d) }
  : id === "BRK_V1" ? { "GET /api/brk/state": ok200(d) } : id.startsWith("TMA") ? { [`GET /api/${id === "TMA_V1" ? "tma" : "tma2"}/trades`]: ok200({ trades: d.trades }), [`GET /api/${id === "TMA_V1" ? "tma" : "tma2"}/status`]: ok200(d.status) } : id === "SCALP_V1" ? { "GET /api/scalp_v1/state": ok200(d.slots), "GET /selection/current": ok200(d.selection), "GET /api/trade_side_mode": ok200({ mode: d.side }) }
  : id === "HA_V1" ? { "GET /paper_trades": ok200(d.paper), "GET /api/ha/state": ok200(d.live), "GET /api/selection/current": ok200(d.selection) } : { [`GET /api/${id === "SCALP_V3" ? "scalp_v3" : "scalp_v5"}/state`]: ok200(d.state) }; };
const cfgOf = (id, d) => ({ "GET /api/config": () => answer({ strategy_id: id, config: d.config || { trade_execution_mode: "LIVE" } }) });
const host = (id, d, fn, routes = {}, { fast, ...o } = {}) => { M.closing.forget(); const p = { strategyId: id, accent: "#888888", ltpMap: LTP, mode: "LIVE", rows: ROWS, ...o }; return page(M, () => M.host(p), { ...R(id, d), ...cfgOf(id, d), ...routes }, (h) => fn({ ...h, again: (more) => h.again(M.host({ ...p, ...more })) }), fast); };
const PACE = { IC_V2: 5000, TSG_V1: 4000, TSG_V2: 4000, TMA_V1: 5000, TMA_V2: 5000, VET_V1: 4000, ORB_V1: 4000, EMC_V1: 4000, BRK_V1: 4000, SCALP_V1: 3000, SCALP_V3: 3000, SCALP_V5: 3000, HA_V1: 3000 };

await tc("TC-UIPAN-0089", "it asks the app for nothing the old panel and its KILL bar did not ask for, and not more often", async () => {
  let orb = null;   // ── EMBER_F_20270101 ── Ember has no old panel any more: Outrider's calls at its own address, and Outrider's pace
  for (const id of [...IDS, "TMA_V1"]) {
    const d = clone(ALL[id] || TMA2), pace = () => app.every.filter((e) => e.startsWith("setInterval")).map((e) => Number(e.split(" ")[1])); let was, slow;
    if (id === "EMC_V1") [was, slow] = [new Set([...orb].map((x) => x.replace("orb_v1", "emc_v1"))), PACE.ORB_V1];
    else await page(M, () => M.old(id, LTP), { ...R(id, d), ...cfgOf(id, d) }, async () => { await sleep(60); was = new Set(app.asked); slow = Math.min(...pace()); });
    if (id === "ORB_V1") orb = was;
    await host(id, d, async () => { await until(() => it("section")?.dataset.open === "1", `${id}: the trade`); await sleep(60); same([...new Set(app.asked)].filter((a) => !was.has(a)), [], `${id}: asked in addition`); same([Math.min(...pace()), PACE[id]], [slow, slow], `${id}: the pace`); });
  }
});

await tc("TC-UIPAN-0090", "a read that fails keeps the last answer; after ten seconds the panel says from when it is, and the note goes with the next good one", async () => {
  await host("VET_V1", clone(VET), async () => {
    await until(() => tid("panel-pnl"), "the trade"); const pnl = words(tid("panel-pnl"));
    app.routes["GET /api/vet/state"] = () => answer({}, 500); await sleep(60); ok(!text().includes("Not updated"), "it speaks at once"); clock(NOW + 12000); await until(() => text().includes("Not updated since 13:05"), "it says so"); same(words(tid("panel-pnl")), pnl);
    app.routes["GET /api/vet/state"] = () => answer(clone(VET)); await until(() => !text().includes("Not updated"), "the note goes"); clock(NOW);
  }, {}, { fast: true });
  await host("VET_V1", clone(VET), async () => { ok(text().includes("Loading…"), text()); clock(NOW + 12000); await until(() => text().includes("cannot be read right now"), "it says that it cannot be read"); ok(!text().includes("₹") && !text().includes("Waiting for the next"), text()); clock(NOW); }, { "GET /api/vet/state": () => answer({ ok: false, error: "x" }) }, { fast: true });
});

await tc("TC-UIPAN-0091", "the closed positions stand under the panel where the old panel brought them, with the same figures; nowhere twice", async () => {
  const closed = { groups: [{ group_id: "g", kind: "IC", label: "25450 CE + 24800 PE", lots: 3, entry: 100, exit: 60, entry_ts: ts(16, 9, 19), exit_ts: ts(17, 9, 16), reason: "NEXT_OPEN", charges: 200, net: 4000, today: true }], today_net: 4000 };
  const v = { ...clone(VET), today_net: -2276, closed: [{ group_id: "v1", symbol: "NIFTY26N2424800PE", direction: "SHORT", side: "PE", qty: 195, lots: 3, entry: 80, exit: 91, entry_ts: ts(17, 9, 30), exit_ts: ts(17, 10, 5), reason: "FLIP", gross: -2145, charges: 131, net: -2276, has_wing: true, today: true, net_today: -2276, net_earlier: 0, earlier_ts: null }] };
  const count = () => (card().querySelectorAll("tr[data-closed]").length || card().querySelectorAll("tbody tr").length);   // ── CLOSED_LIKE_TRADES_20261230 ── the old Velvet panel draws its own list
  const card = () => [...document.querySelectorAll("#it div")].filter((e) => /^Closed positions · today and recent/.test(e.textContent)).pop()?.parentElement.parentElement, line = (x) => x.textContent.replace(/\s+/g, " ");
  for (const [id, d, more] of [["IC_V2", icState(CONDOR), { "GET /api/ic/IC_V2/closed": () => answer(closed) }], ["TMA_V2", clone(TMA2), {}], ["VET_V1", v, {}]]) {
    let was; await page(M, () => M.old(id, LTP), { ...R(id, d), ...cfgOf(id, d), ...more }, async () => { await until(() => card()?.querySelector("tbody tr"), `${id}: the old list`); was = [line(card().firstElementChild), count()]; });
    await host(id, d, async () => { await until(() => card()?.querySelector("tbody tr"), `${id}: the list`); same([line(card().firstElementChild), count()], was, `${id}:`); ok(!it("section").contains(card()), "it stands inside the panel"); }, more);
  }
  await host("ORB_V1", clone(ALL.ORB_V1), async () => { await until(() => it("section")?.dataset.open === "1", "the trade"); ok(!card(), "Outrider has it twice: the page draws that list"); });
});

await tc("TC-UIPAN-0092", "the progress bars of Velvet and both TMA stand where the old panels' stand, for the same prices", async () => {
  const bars = () => all("div").filter((e) => /width/.test(e.style.transition) && e.style.width.endsWith("%")).map((e) => Math.round(parseFloat(e.style.width)));
  for (const [id, d] of [["TMA_V2", clone(TMA2)], ["TMA_V1", clone(TMA2)], ["VET_V1", clone(VET)]]) for (const px of [142.1, 60, 250, 20]) {
    const ltp = { ...LTP, NIFTY26N2425050CE: px, NIFTY26N2424700PE: px / 2 }; let was, now;
    await page(M, () => M.old(id, ltp), { ...R(id, d), ...cfgOf(id, d) }, async () => { await until(() => bars().length, `${id}: the old bars`); was = bars(); });
    await host(id, d, async () => { await until(() => bars().length, `${id}: the bars`); now = all(id === "VET_V1" ? "[data-bar=premium]" : "[data-bar=target], [data-bar=stop]").map((b) => Number(b.dataset.progress)); }, {}, { ltpMap: ltp });
    same(now, was, `${id} at ${px}:`);
  }
});

await tc("TC-UIPAN-0093", "the panel follows each price and draws only the leg again whose price has changed", async () => {
  await host("TMA_V2", clone(TMA2), async (h) => {
    await until(() => tid("panel-pnl"), "the trade"); const before = words(tid("panel-pnl")), rows = all("[data-testid=panel-leg]"); h.again({ ltpMap: { ...LTP, NIFTY26N2425050CE: 100 } });
    await until(() => words(tid("panel-pnl")) !== before, "the P&L"); same([words(tid("panel-pnl")), all("[data-bar=target]")[0].dataset.progress, words(all("[data-testid=panel-leg]")[0])], ["+₹11,713", "60", "Sold 25,050 CE24 Nov191.40100.00+₹11,882"]); ok(all("[data-testid=panel-leg]").every((r, i) => r === rows[i]), "the rows were built anew");
  });
});

await tc("TC-UIPAN-0094", "Bobbin and Baobab keep their chart: the same head and the same buttons stand above it", async () => {
  const row = (o) => [{ id: "BB_V1", book: "LIVE", state: "OPEN", open_legs: 1, unrealised: 2340, realised: 0, closed_trades: 0, first_entry_ts: ts(17, 11, 5), last_event: { ts: ts(17, 11, 5), kind: "entry" }, ...o }], live = { "GET /api/kill/eligibility": () => answer({ BB_V1: { eligible: true, mode: "LIVE", reason: "LIVE mode", in_flight: false } }) };
  await host("BB_V1", {}, async () => { await until(() => text().includes("Close it and go to paper"), "the button"); const t = words(it("[data-testid=strategy-panel]")); ok(t.startsWith("BobbinBB V1LIVE") && t.includes("+₹2,340") && t.includes("In a trade since 11:05"), t); }, live, { rows: row() });
  await host("BB_V1", {}, async () => { await until(() => text().includes("Go to paper"), "the button"); const t = words(it("[data-testid=strategy-panel]")); ok(t.includes("No trade right now") && !t.includes("₹"), t); }, live, { rows: [] });
  await host("BB_V1", {}, async () => { await until(() => text().includes("Close it and go to paper"), "the button"); ok(!text().includes("₹") && !text().includes("No trade"), "without the Dashboard's rows it does not know, and must not say that nothing is open"); }, live, { rows: null });
});

await tc("TC-UIPAN-0095", "Scala's switch for calls and puts is in the admin's details and sends the old panel's call; a call that is refused is said", async () => {
  const side = { "POST /api/trade_side_mode": () => answer({ mode: "CE" }) }, one = async (o, fn) => host("SCALP_V1", clone(ALL.SCALP_V1), fn, { ...side, ...o });
  await one({}, async () => {
    await until(() => tid("panel-details"), "the panel"); tid("panel-details").querySelector("button").click(); await until(() => it("[data-value=CE]"), "the switch"); same(it("[data-value=BOTH]").getAttribute("aria-pressed"), "true"); it("[data-value=CE]").click(); await until(() => app.sent.length, "the call"); same([app.sent[0].method, app.sent[0].url, JSON.parse(app.sent[0].body)], ["POST", "/api/trade_side_mode", { strategy_id: "SCALP_V1", mode: "CE" }]); same(app.sent.length, 1);
  });
  await one({ "POST /api/trade_side_mode": () => answer({ code: "control_refused", detail: "This device may only look." }, 403) }, async () => { await until(() => tid("panel-details"), "the panel"); tid("panel-details").querySelector("button").click(); await until(() => it("[data-value=CE]"), "the switch"); it("[data-value=CE]").click(); await until(() => text().includes("Not changed."), "it says so"); same(it("[data-value=BOTH]").getAttribute("aria-pressed"), "true"); });
});

await tc("TC-UIPAN-0096", "a standard licence gets the plain panel from its first moment: until the licence is read, nothing of the admin's view is drawn", async () => {
  let give; const wait = new Promise((r) => { give = r; });
  await host("TMA_V2", clone(TMA2), async () => { await until(() => tid("panel-pnl"), "the trade"); ok(!text().includes("Target 38.30") && !text().includes("TMA V2") && !tid("panel-details"), text()); give(); await until(() => text().includes("Target 38.30"), "the admin's view"); }, { "GET /system/license": () => wait.then(() => answer({ ui_level: "admin", plan: "PRO", status: "ACTIVE", strategies: ["*"] })) });
});

done();
