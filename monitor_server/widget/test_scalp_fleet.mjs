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
check("TC-WIDGET-0010", has(t, "\u2212\u20B97,842", "Old, as of 13:30") && has(next, "No figures", "Can't reach") && !has(next, "7,842") && has(gate, "Old, as of 13:30"),   // ── UI_FLEET_20261225 ── was "Not updating since 13:30": the time was cut off
  "offline, or a server error page: the last figures of the same day with 'Old, as of'; never yesterday's figures", [t, next, gate]);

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
// ── UI_FLEET_20261225 ── the medium size was: whole rupees, 'Offline', and the name cut to "Ravi…"
check("TC-WIDGET-0015", has(lm, "\u2212\u20B91.25L", "+\u20B91.25L", "2 legs", "Ravi Hostinger VPS") && !has(lm, "7 legs") && !has(lm, "Offline") && !lm.some(x => /\u2026$/.test(x)) && has(ll, "\u2212\u20B91,25,430", "Ravi Hostinger VPS", "7 legs", "3 more to look at"),
  "a tight row in the medium size keeps its whole name and its figure, short from one lakh up: the words beside it go; the large size has room for all of it", [lm, ll]);

// ── UI_FLEET_20261225 ── (TD-358, finding 36) figures that are old are grey
const nodes = n => n.kind === "text" ? [n] : n.kind === "stack" || n.kind === "widget" ? n.children.flatMap(nodes) : [];
const ink = (w, text) => nodes(w).filter(x => x.text === text).map(x => x.textColor.hex).join(), GREY = "#AFA9CC", RED = "#FF7B8A", GREEN = "#4ADE80";
const colours = w => new Set(nodes(w).map(x => x.textColor.hex));
const fleetOf = (...machines) => good({ ...many, attention: [], attention_count: 0, series: one.series, totals: { ...many.totals, mtm: 3000, online: 1, machines: 2 }, machines, strategies: [{ name: "Icarus", mtm: 3000, open_legs: 4 }] });
const names = ["Leela office PC", "Tara desktop", "Cloud server", "Kabir laptop"], five = texts((await run({ answer: fleetOf(...names.map(n => M(n, { mtm: -3281, open_legs: 4 })),
  M("A machine with a very long name indeed", { mtm: -125430 })), family: "medium" })).widget);
check("TC-UIFLT-0038", names.every(n => five.includes(n)) && has(five, "\u2212\u20B93,281", "\u2212\u20B91.25L") && five.some(x => /^A machine with.*\u2026$/.test(x)),
  "medium: machine names of ordinary length are whole beside their figure; only a very long one is cut", five);
const kept = {}; await run({ answer: good(one), files: kept });
const stale = await Promise.all(["small", "medium", "large"].map(async family => (await run({ answer: new Error("offline"), files: kept, family })).widget));
const live = (await run({ answer: good(one), family: "large" })).widget;
check("TC-UIFLT-0039", stale.every(x => ink(x, "\u2212\u20B97,842") === GREY && texts(x).includes("Old, as of 13:30") && !colours(x).has(RED) && !(colours(x).has(GREEN) && !texts(x).includes("1/1 online")))
  && stale[2].children.find(c => c.kind === "image").image.marks[2].stroke.hex === GREY && ink(live, "\u2212\u20B97,842") === RED && texts(live).includes("At 13:30"),
  "no new figures: the total, the rows and the day's line are grey in every size, with 'Old, as of 13:30'; with new figures they are red or green as before", stale.map(texts));
const Q = T - 4080, quiet = o => M("Dev laptop", { status: "bad", status_text: "Offline", last_seen: Q, mtm: -3281, open_legs: 4, problem: true, ...o });   // since 12:22
const draws = async (answer, family = "large") => (await run({ answer, family })).widget, home = o => M("Home Mac", { mtm: 6281, ...o });
const [said, unsaid] = [await draws(fleetOf(home({ as_of: null }), quiet({ as_of: Q }))), await draws(fleetOf(home(), quiet()))];   // a Fleet Monitor that says it, and one from before
const all = await draws(fleetOf(quiet()), "small"), evening = await draws(fleetOf(quiet({ last_seen: T + 8160 })), "large"), closed = await draws(fleetOf(quiet({ as_of: null })), "large");
check("TC-UIFLT-0040", [said, unsaid].every(x => ink(x, "\u2212\u20B93,281") === GREY && ink(x, "+\u20B96,281") === GREEN && ink(x, "+\u20B93,000").startsWith(GREEN) && has(texts(x), "At 13:30"))
  && ink(all, "+\u20B93,000") === GREY && has(texts(all), "Old, as of 12:22") && [evening, closed].every(x => ink(x, "\u2212\u20B93,281") === RED),
  "a machine that went quiet keeps its figure, grey, also with a Fleet Monitor that was not updated yet; the total turns grey only when all its figures are old; a report from after the close is not old", [said, unsaid, all, evening].map(texts));
console.log(`\n${ok} passed, ${bad.length} failed`); process.exit(bad.length ? 1 : 0);
