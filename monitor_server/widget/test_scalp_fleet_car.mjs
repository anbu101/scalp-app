// monitor_server/widget/test_scalp_fleet_car.mjs — ── FLEET_CAR_20261223 ── (TD-331) TC-WIDGET-0016..0020
// The car version of the iPhone widget: ScalpFleet.js saved in Scriptable as "Scalp Fleet Car", for CarPlay's widget page.
// Run in node on a stand-in for Scriptable (fake_scriptable.mjs).   node monitor_server/widget/test_scalp_fleet_car.mjs
import { run, texts } from "./fake_scriptable.mjs";
let ok = 0; const bad = [];
const check = (id, pass, what, extra) => { pass ? ok++ : bad.push(id); console.log(`  ${pass ? "PASS" : "FAIL"}  ${id} ${what}${pass ? "" : "  [" + JSON.stringify(extra).slice(0, 400) + "]"}`); };
const T = Date.UTC(2026, 11, 23, 8, 0) / 1000;             // 23 Dec 2026, 13:30 IST, a Wednesday
const base = { ok: true, now: T, day: "2026-12-23", totals: { mtm: -7842.25, realised: -11865.75, unrealised: 4023.5, open_legs: 7, online: 1, machines: 1 },
  series: [[560, 1500], [810, -7842.25]], attention: [], attention_count: 0,
  machines: [{ label: "Dhivakar VPS", status: "ok", status_text: "Online", last_seen: T, kite: "ok", mtm: -7842.25, open_legs: 7, problem: false }],
  strategies: [{ name: "Icefield", mtm: -8391.5, open_legs: 5 }] };
const day = (totals, o = {}) => ({ ...base, ...o, totals: { ...base.totals, ...totals } });
const car = (body, o = {}) => run({ answer: body instanceof Error ? body : { status: 200, body }, name: "Scalp Fleet Car", ...o });
const nodes = n => n.kind === "text" ? [n] : (n.children || []).flatMap(nodes);
const find = (r, s) => nodes(r.widget).find(n => n.text.includes(s));
const GREEN = "#0B6B33", RED = "#B3132B", AMBER = "#7A4300";

let r = await car(base), t = texts(r.widget);
check("TC-WIDGET-0016", JSON.stringify(t) === JSON.stringify(["Fleet MTM", "13:30", "\u2212\u20B97,842", "7 open legs", "1/1 online"]) && find(r, "7,842").font.size >= 30
  && nodes(r.widget).every(n => n.font.size >= 14 && n.font.weight >= 600) && r.requests.length === 1 && r.requests[0].headers.Authorization === "Bearer swt_test" && r.alerts.length === 0,
  "saved as Scalp Fleet Car: the time, the fleet's MTM at 30 points or more, open legs and machines online, nothing under 14 points; it uses the key already on the iPhone", t);

const lum = hex => { const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(x => x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const seen = (await Promise.all([car(base), car(day({ mtm: 900, online: 5, machines: 6 })), car(day({ mtm: 0 }, { attention_count: 2 })), car(base, { key: null })])).flatMap(x => [x.widget.backgroundColor, ...nodes(x.widget).map(n => n.textColor)]);
const inks = seen.filter(c => c.light && c.light.hex !== "#FFFFFF"), low = inks.flatMap(c => [...["#FFFFFF", "#E5E5EA"].map(b => [c.light.hex, b]), ...["#000000", "#120C26", "#3A3A3C"].map(b => [c.dark.hex, b])]).filter(p => contrast(...p) < 4.5);
check("TC-WIDGET-0017", seen.every(c => c.light && c.dark) && new Set(inks.map(c => c.light.hex)).size === 5 && low.length === 0,
  "every colour has a light and a dark one, each at least 4.5 to 1 against the widget's own background and against a white, light grey, black or dark grey screen without it", low);

const fig = async mtm => { const x = nodes((await car(day({ mtm }))).widget)[2]; return [x.text, x.font.size]; };
const f = await Promise.all([125430, -1254300, 99999, 99999.6, -100000, 11350000, 0].map(fig));
check("TC-WIDGET-0018", JSON.stringify(f.map(x => x[0])) === JSON.stringify(["+\u20B91.25L", "\u2212\u20B912.54L", "+\u20B999,999", "+\u20B91.00L", "\u2212\u20B91.00L", "+\u20B9113.50L", "\u20B90"]) && f.every(x => x[1] >= 25),
  "from one lakh up the figure is in lakhs (+\u20B91.25L), below that to the rupee, so it stays large", f);

const files = {}; await car(base, { files });
const old = await car(new Error("offline"), { files, now: (T + 1800) * 1000 }), next = texts((await car(new Error("offline"), { files, now: (T + 86400) * 1000 })).widget);
const two = await car(day({ mtm: 500 }, { attention_count: 2 })), some = await car(day({ mtm: 500, online: 5, machines: 6 })), nokey = await car(base, { key: null });
check("TC-WIDGET-0019", texts(old.widget).join("|") === "Fleet MTM|\u2212\u20B97,842|7 open legs|Old, from 13:30" && ![GREEN, RED].includes(find(old, "7,842").textColor.light.hex) && find(old, "Old,").textColor.light.hex === AMBER
  && next.includes("No figures") && !next.join().includes("7,842") && find(two, "2 need attention").textColor.light.hex === AMBER && find(two, "500").textColor.light.hex === GREEN && find(some, "5/6 online").textColor.light.hex === AMBER
  && texts(nokey.widget).includes("Add the key") && nokey.requests.length === 0,
  "figures that stopped coming in say 'Old, from 13:30' and lose their green or red; never yesterday's; what needs attention is amber; with no key it asks for one", [texts(old.widget), next, texts(two.widget), texts(some.widget)]);

const plain = async (name, family) => JSON.stringify((await run({ answer: { status: 200, body: base }, name, family })).widget);
const same = await Promise.all(["small", "medium", "large"].map(async s => (await plain("Scalp Fleet", s)) === (await plain("Scalp Fleet 1", s)) && (await plain("Scalp Fleet", s)) === (await plain("Scalp Fleet Card", s)) && !(await plain("Scalp Fleet", s)).includes('"light"')));
const app = await car(base, { family: null }), home = await run({ answer: { status: 200, body: base }, family: null });
check("TC-WIDGET-0020", same.every(Boolean) && app.widget.presented === "small" && home.widget.presented === "large" && home.widget.backgroundColor.hex === "#120C26" && nodes((await run({ answer: { status: 200, body: base }, name: "scalp fleet car 2" })).widget)[0].textColor.light,
  "only a name with the word Car gives the car version; under any other name the Home Screen widget is as it was. Opened in Scriptable the car version shows its small size", [same, app.widget.presented, home.widget.presented]);
console.log(`\n${ok} passed, ${bad.length} failed`); process.exit(bad.length ? 1 : 0);
