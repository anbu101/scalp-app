// monitor_server/widget/test_scalp_fleet_lock.mjs — ── FLEET_LOCK_20261225 ── (TD-351) TC-WIDGET-0031..0035
// The Fleet widget on the iPhone's Lock Screen: ScalpFleet.js in the rectangular, inline and circular sizes, which iOS draws in one colour.
// Run in node on a stand-in for Scriptable (fake_scriptable.mjs).   node monitor_server/widget/test_scalp_fleet_lock.mjs
import { run, texts } from "./fake_scriptable.mjs";
let ok = 0; const bad = [];
const check = (id, pass, what, extra) => { pass ? ok++ : bad.push(id); console.log(`  ${pass ? "PASS" : "FAIL"}  ${id} ${what}${pass ? "" : "  [" + JSON.stringify(extra).slice(0, 500) + "]"}`); };
const T = Date.UTC(2026, 11, 23, 8, 0) / 1000;             // 23 Dec 2026, 13:30 IST, a Wednesday
const base = { ok: true, now: T, day: "2026-12-23", totals: { mtm: -7842.25, realised: -11865.75, unrealised: 4023.5, open_legs: 7, online: 1, machines: 1 },
  series: [[560, 1500], [810, -7842.25]], attention: [], attention_count: 0,
  machines: [{ label: "Dhivakar VPS", status: "ok", status_text: "Online", last_seen: T, kite: "ok", mtm: -7842.25, open_legs: 7, problem: false }],
  strategies: [{ name: "Icefield", mtm: -8391.5, open_legs: 5 }] };
const day = (totals, o = {}) => ({ ...base, ...o, totals: { ...base.totals, ...totals } });
const REC = "accessoryRectangular", INL = "accessoryInline", CIR = "accessoryCircular", ALL = [REC, INL, CIR];
const on = (family, body = base, o = {}) => run({ answer: body instanceof Error ? body : { status: 200, body }, family, ...o });
const nodes = n => n.kind === "text" ? [n] : n.kind === "stack" || n.kind === "widget" ? n.children.flatMap(nodes) : [];
const said = async (family, body, o) => texts((await on(family, body, o)).widget).join("|");

let r = await on(REC), t = texts(r.widget);
check("TC-WIDGET-0031", t.join("|") === "Fleet MTM|13:30|\u2212\u20B97,842|7 open legs \u00B7 1/1 online" && nodes(r.widget)[2].font.size >= 20 && nodes(r.widget).every(n => n.font.size >= 12 && n.lineLimit === 1)
  && r.widget.backgroundColor === null && JSON.stringify(r.widget.padding) === "[0,0,0,0]" && r.widget.url === "https://139-59-8-202.sslip.io/" && r.widget.refreshAfterDate
  && r.requests.length === 1 && r.requests[0].headers.Authorization === "Bearer swt_test" && r.alerts.length === 0,
  "rectangular Lock Screen size: the time, the fleet's MTM at 20 points or more, open legs and machines online, each on one line; it uses the key already on the iPhone", [t, r.widget.padding]);

const inl = await on(INL), cir = await on(CIR);
check("TC-WIDGET-0032", texts(inl.widget).join("|") === "Fleet \u2212\u20B97,842 \u00B7 13:30" && texts(cir.widget).join("|") === "\u22127.8K|13:30" && cir.widget.addAccessoryWidgetBackground === true
  && nodes(cir.widget).every(n => n.middle && n.minimumScaleFactor < 1) && !inl.widget.addAccessoryWidgetBackground && !r.widget.addAccessoryWidgetBackground,
  "inline size: one line with the figure and its time; circular size: the figure in thousands and the time, centred on the round background", [texts(inl.widget), texts(cir.widget)]);

const amounts = [925, -925, 9925.4, 99999.6, 125430, -1254300, 0];
const round = await Promise.all(amounts.map(async mtm => texts((await on(CIR, day({ mtm }))).widget)[0]));
const wide = await Promise.all(amounts.map(async mtm => texts((await on(REC, day({ mtm }))).widget)[2]));
const tints = (await Promise.all(ALL.flatMap(f => [on(f), on(f, day({ mtm: 900, online: 5, machines: 6 })), on(f, day({ mtm: 0 }, { attention_count: 2 })), on(f, base, { key: null })])))
  .flatMap(x => nodes(x.widget).map(n => n.textColor.hex));
check("TC-WIDGET-0033", JSON.stringify(round) === JSON.stringify(["+925", "\u2212925", "+9.9K", "+1.00L", "+1.25L", "\u221212.54L", "0"])
  && JSON.stringify(wide) === JSON.stringify(["+\u20B9925", "\u2212\u20B9925", "+\u20B99,925", "+\u20B91.00L", "+\u20B91.25L", "\u2212\u20B912.54L", "\u20B90"])
  && tints.length > 20 && tints.every(c => c === "#FFFFFF" || c === "#AFA9CC"),
  "one colour only: a gain always has its plus and a loss its minus, in thousands or lakhs when long; nothing is said by green, red or amber", [round, wide, [...new Set(tints)]]);

const files = {}; await on(REC, base, { files });
const late = { files, now: (T + 1800) * 1000 }, off = new Error("offline");
const old = [await said(REC, off, late), await said(INL, off, late), await said(CIR, off, late)], next = await Promise.all(ALL.map(f => said(f, off, { files, now: (T + 86400) * 1000 })));
const two = await said(REC, day({ mtm: 500 }, { attention_count: 2 })), nokey = await Promise.all(ALL.map(f => on(f, base, { key: null })));
check("TC-WIDGET-0034", JSON.stringify(old) === JSON.stringify(["Fleet MTM|\u2212\u20B97,842|Old, from 13:30", "Fleet \u2212\u20B97,842 \u00B7 old, 13:30", "\u22127.8K|old"])
  && next.every(x => !x.includes("7,842") && !x.includes("7.8K")) && next[0].includes("No figures") && next[1] === "Fleet: No figures" && next[2] === "Fleet|none"
  && two === "Fleet MTM|13:30|+\u20B9500|2 need attention" && nokey.every(x => x.requests.length === 0 && x.alerts.length === 0)
  && nokey.map(x => texts(x.widget).join("|")).join("~") === "Fleet MTM|Add the key|Open in Scriptable~Fleet: Add the key~Fleet|no key",
  "figures that stopped coming in say they are old, in every size; never yesterday's; what needs attention is named; with no key it says so and asks nobody", [old, next, two]);

const home = await Promise.all(["small", "medium", "large"].map(f => on(f))), carLock = await on(REC, base, { name: "Scalp Fleet Car" }), carHome = await on("small", base, { name: "Scalp Fleet Car" });
const app = await on(null);
check("TC-WIDGET-0035", home.every(x => x.widget.backgroundColor.hex === "#120C26" && JSON.stringify(x.widget.padding) === "[14,16,14,16]" && !x.widget.addAccessoryWidgetBackground && nodes(x.widget).every(n => !n.middle))
  && texts(home[0].widget).join("|") === "Fleet MTM|1/1 online|\u2212\u20B97,842|7 open legs|At 13:30" && texts(carLock.widget).join("|") === t.join("|") && JSON.stringify(carHome.widget.padding) === "[10,10,10,10]" && app.widget.presented === "large",
  "the Home Screen sizes and the car version are as they were; a Lock Screen size gives the Lock Screen version under any name", [texts(home[0].widget), texts(carLock.widget), carHome.widget.padding]);
console.log(`\n${ok} passed, ${bad.length} failed`); process.exit(bad.length ? 1 : 0);
