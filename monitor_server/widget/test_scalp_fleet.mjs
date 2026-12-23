// monitor_server/widget/test_scalp_fleet.mjs — ── FLEET_WIDGET_20261223 ── (TD-330) TC-WIDGET-0006..0015
// The iPhone widget, run in node on a stand-in for Scriptable (fake_scriptable.mjs): what each size shows, and what it
// says when the key, the network or the figures are missing.   node monitor_server/widget/test_scalp_fleet.mjs
import { run, texts } from "./fake_scriptable.mjs";
let ok = 0; const bad = [];
const check = (id, pass, what, extra) => { pass ? ok++ : bad.push(id); console.log(`  ${pass ? "PASS" : "FAIL"}  ${id} ${what}${pass ? "" : "  [" + JSON.stringify(extra).slice(0, 400) + "]"}`); };
const T = Date.UTC(2026, 11, 23, 8, 0) / 1000;             // 23 Dec 2026, 13:30 IST, a Wednesday
const M = (label, o = {}) => ({ label, status: "ok", status_text: "Online", last_seen: T, kite: "ok", mtm: 0, open_legs: 0, problem: false, ...o });
const one = { ok: true, now: T, day: "2026-12-23", totals: { mtm: -7842.25, realised: -11865.75, unrealised: 4023.5, open_legs: 7, online: 1, machines: 1 },
  series: [[540, 0], [560, 1500], [600, -3000], [810, -7842.25]], attention: [], attention_count: 0,
  machines: [M("Dhivakar VPS", { mtm: -7842.25, open_legs: 7 })],
  strategies: [{ name: "Icefield", mtm: -8391.5, open_legs: 5 }, { name: "Tigris 2", mtm: 2024.75, open_legs: 0 }, { name: "Velvet", mtm: -65, open_legs: 2 }] };
const many = { ...one, totals: { ...one.totals, mtm: 125000, online: 5, machines: 6 }, attention_count: 2,
  attention: [{ machine: "Ravi", text: "offline: no check-in for 12 min" }, { machine: "Anbu", text: "Kite not logged in; it cannot take trades" }],
  machines: [M("Ravi", { status: "bad", status_text: "Offline", mtm: null, problem: true }), M("Anbu", { kite: "out", problem: true }), M("C", { open_legs: 1 }), M("D"), M("E"), M("F")] };
const has = (t, ...w) => w.every(x => t.some(y => y.includes(x)));
const good = body => ({ status: 200, body });

let r = await run({ answer: good(one) }), t = texts(r.widget);
check("TC-WIDGET-0006", has(t, "Fleet MTM", "\u2212\u20B97,842", "7 open legs", "1/1 online", "At 13:30") && r.completed && r.widget.url === "https://139-59-8-202.sslip.io/"
  && r.requests.length === 1 && r.requests[0].url.endsWith("/api/v1/widget") && r.requests[0].headers.Authorization === "Bearer swt_test" && !r.requests[0].url.includes("swt_"),
  "small: the fleet's MTM, open legs, machines online and the time; one request, the key in the header and never in the address; a tap opens the Fleet Monitor", t);

r = await run({ answer: good(one), family: "medium" }); t = texts(r.widget);
const m = texts((await run({ answer: good(many), family: "medium" })).widget);
check("TC-WIDGET-0007", has(t, "Icefield", "5 legs", "\u2212\u20B98,392", "Tigris 2", "+\u20B92,025", "Velvet") && !has(t, "Dhivakar VPS")
  && has(m, "Ravi", "Offline", "Anbu", "Kite logged out", "+\u20B91,25,000", "5/6 online", "2 need attention", "+2 more") && !has(m, "Icefield") && !m.includes("E"),
  "medium: with one machine its strategies; with several the machines, those with a problem first, and '+2 more' when they do not all fit", [t, m]);

r = await run({ answer: good(many), family: "large" }); t = texts(r.widget);
const img = r.widget.children.find(c => c.kind === "image"), l1 = texts((await run({ answer: good(one), family: "large" })).widget);
check("TC-WIDGET-0008", has(t, "Closed \u2212\u20B911,866", "Open +\u20B94,024", "! Ravi: offline: no check-in for 12 min", "! Anbu: Kite not logged in", "At 13:30") && !has(t, "need attention")
  && has(l1, "From high \u2212\u20B99,342", "Icefield") && img?.image.marks.length === 3 && !/^M0\.0 .*L-/.test(img.image.marks[2].d),
  "large: closed, open, from high, the day's line, the rows and the first two things that need attention", [t, l1]);

r = await run({ answer: good(one), key: null }); t = texts(r.widget);
check("TC-WIDGET-0009", has(t, "Add the key") && r.requests.length === 0 && r.widget.url.startsWith("scriptable:") && r.alerts.length === 0,
  "with no key the Home Screen widget asks nothing of the network and a tap opens Scriptable", t);

const files = {}; await run({ answer: good(one), files });
r = await run({ answer: new Error("offline"), files, now: (T + 1800) * 1000 }); t = texts(r.widget);
const next = texts((await run({ answer: new Error("offline"), files, now: (T + 86400) * 1000 })).widget), gate = texts((await run({ answer: { status: 502, body: "<html>" }, files })).widget);
check("TC-WIDGET-0010", has(t, "\u2212\u20B97,842", "Not updating since 13:30") && has(next, "No figures", "Can't reach") && !has(next, "7,842") && has(gate, "Not updating since 13:30"),
  "offline, or a server error page: the last figures of the same day with 'Not updating since'; never yesterday's figures", [t, next, gate]);

r = await run({ answer: { status: 401, body: { ok: false } }, files }); t = texts(r.widget);
check("TC-WIDGET-0011", has(t, "Add the key") && !has(t, "7,842"), "a revoked key: the figures go and it asks for a key", t);

r = await run({ answer: good(one), key: null, family: null, typed: " swt_new " });
const cancel = await run({ answer: good(one), key: null, family: null }), wrong = await run({ answer: good(one), key: null, family: null, typed: "sst_full" });
check("TC-WIDGET-0012", r.chain.scalp_fleet_key === "swt_new" && r.alerts[0].secure && r.widget.presented === "large" && has(texts(r.widget), "\u2212\u20B97,842")
  && !cancel.chain.scalp_fleet_key && cancel.requests.length === 0 && !wrong.chain.scalp_fleet_key && wrong.requests.length === 0 && /Not a phone widget key/.test(wrong.alerts[1].title),
  "opened in Scriptable it asks for the key once (hidden while typed), keeps it in the Keychain and shows the figures; a support token (sst_) is refused and never sent", [r.alerts, wrong.alerts]);

const flat = { ...one, totals: { mtm: 0, realised: null, unrealised: null, open_legs: 0, online: 0, machines: 0 }, series: [], machines: [], strategies: [] };
const flats = await Promise.all(["small", "medium", "large"].map(async family => texts((await run({ answer: good(flat), family })).widget)));
const single = texts((await run({ answer: good({ ...one, totals: { ...one.totals, mtm: 0.4, open_legs: 1 }, attention_count: 1 }) })).widget);
check("TC-WIDGET-0013", flats.every(x => has(x, "\u20B90", "Nothing open")) && has(flats[1], "No trades today") && single.includes("1 open leg") && single.includes("1 needs attention") && single.includes("\u20B90"),
  "before the first trade every size draws: \u20B90, nothing open, no chart; '1 open leg' and '1 needs attention' read right", [flats, single]);

const mins = async ms => ((await run({ answer: good(one), now: ms })).widget.refreshAfterDate.getTime() - ms) / 60000;
const w = [await mins(Date.UTC(2026, 11, 23, 8, 0)), await mins(Date.UTC(2026, 11, 23, 10, 25)), await mins(Date.UTC(2026, 11, 26, 8, 0))];
check("TC-WIDGET-0014", w[0] === 5 && w[1] === 30 && w[2] === 30, "it asks for a refresh after 5 minutes from 09:00 to 15:50 on weekdays, after 30 at other times", w);
const long = { ...many, attention_count: 5, machines: [M("Ravi Hostinger VPS", { status: "bad", status_text: "Offline", mtm: -125430 }), M("Dhivakar Hostinger", { mtm: 125430, open_legs: 7 }), M("Anbu", { open_legs: 2, mtm: 10 })] };
const lm = texts((await run({ answer: good(long), family: "medium" })).widget), ll = texts((await run({ answer: good(long), family: "large" })).widget);
check("TC-WIDGET-0015", has(lm, "\u2212\u20B91,25,430", "+\u20B91,25,430", "Offline", "2 legs") && !has(lm, "7 legs") && lm.some(x => /^Ravi.*\u2026$/.test(x)) && has(ll, "Ravi Hostinger VPS", "7 legs", "3 more to look at"),
  "a tight row keeps its whole figure and its warning: the leg count goes first, then the end of the name; the large size has room for all of it", [lm, ll]);
console.log(`\n${ok} passed, ${bad.length} failed`); process.exit(bad.length ? 1 : 0);
