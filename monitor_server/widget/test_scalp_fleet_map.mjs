// monitor_server/widget/test_scalp_fleet_map.mjs — ── FLEET_MAP_CARD_20261224 ── (TD-332) TC-WIDGET-0021..0030
// The card beside Google Maps on CarPlay's Dashboard: ScalpFleet.js saved in Scriptable as "Scalp Fleet Map", which hands the fleet's
// totals to the PushWard app. Run in node on a stand-in for Scriptable and for PushWard.   node monitor_server/widget/test_scalp_fleet_map.mjs
import fs from "node:fs";
import { run } from "./fake_scriptable.mjs";
let ok = 0; const bad = [];
const check = (id, pass, what, extra) => { pass ? ok++ : bad.push(id); console.log(`  ${pass ? "PASS" : "FAIL"}  ${id} ${what}${pass ? "" : "  [" + JSON.stringify(extra).slice(0, 500) + "]"}`); };
const T = Date.UTC(2026, 11, 24, 4, 30) / 1000;             // 24 Dec 2026, 10:00 IST, a Thursday
const base = { ok: true, now: T, day: "2026-12-24", totals: { mtm: -7842.25, realised: -11865.75, unrealised: 4023.5, open_legs: 7, online: 2, machines: 2 },
  series: [[560, 1500], [600, -7842.25]], attention: [], attention_count: 0,
  machines: [{ label: "Dhivakar VPS", status: "ok", status_text: "Online", last_seen: T, kite: "ok", mtm: -7842.25, open_legs: 7, problem: false }],
  strategies: [{ name: "Icefield", mtm: -8391.5, open_legs: 5 }] };
const at = (sec, totals = {}, o = {}) => ({ ...base, now: T + sec, ...o, totals: { ...base.totals, ...totals } });
const M = "\u2212\u20B9", P = "+\u20B9", CARD = "/docs/scalp_fleet_map.json";

// One iPhone and one PushWard account that keep their state from run to run.
function phone({ fail = null, started = 1, targeted = 1, key = "swt_test", push = "hlk_test" } = {}) {
  const me = { files: {}, cards: {}, sent: [], fail, started, targeted, key, push };
  const pw = r => {
    const slug = r.url.replace("https://api.pushward.app/activities", "").slice(1), b = r.body === null ? null : JSON.parse(r.body), c = me.cards;
    me.sent.push({ m: r.method, slug: slug || b.slug, b, auth: r.headers.Authorization, type: r.headers["Content-Type"], url: r.url });
    if (me.fail) return me.fail;
    if (r.method === "POST") { c[b.slug] ??= { state: "ended", content: {} }; return { status: 201, body: c[b.slug] }; }
    if (!c[slug]) return { status: 404, body: { detail: "Activity not found" } };
    if (r.method === "DELETE") { delete c[slug]; return { status: 204, body: null }; }
    if (r.method === "PATCH") { c[slug].state = b.state; Object.assign(c[slug].content, b.content); }
    return { status: 200, body: { ...c[slug], devices_targeted: me.targeted, devices_started: me.started } };
  };
  me.go = async (body, o = {}) => { me.sent = []; const r = await run({ now: (body.now || T) * 1000, name: "Scalp Fleet Map", files: me.files, key: me.key, push: me.push, ...o,
    answer: q => q.url.startsWith("https://api.pushward.app/") ? pw(q) : body instanceof Error ? body : { status: 200, body } }); me.push = r.chain.pushward_key ?? null; return r; };
  me.shortcut = body => me.go(body, { family: null, shortcut: true });
  me.app = (body, ...picks) => me.go(body, { family: null, picks: [...picks, -1] });
  me.widget = (body, name = "Scalp Fleet") => me.go(body, { family: "small", name });
  me.tiles = () => me.cards["scalp-fleet"]?.content.tiles.map(t => t.value);
  me.verbs = () => me.sent.map(s => s.m + " " + s.slug);
  return me;
}
const all = [];                                              // every body, for the check against PushWard's own format
const keep = p => { all.push(...p.sent); return p; };

let p = phone(), r = await p.shortcut(base); keep(p);
check("TC-WIDGET-0021", JSON.stringify(p.tiles()) === JSON.stringify([M + "7,842", "7", "2/2", "10:00"]) && r.output === M + "7,842 at 10:00 sent to the card." && r.completed && r.alerts.length === 0 && r.widget === null
  && p.verbs().join() === "PATCH scalp-fleet,POST scalp-fleet,PATCH scalp-fleet,GET scalp-fleet" && p.sent.every(s => s.auth === "Bearer hlk_test") && r.requests[0].headers.Authorization === "Bearer swt_test",
  "started by CarPlay, Siri or a shortcut it asks nothing, puts up a card with the fleet's P&L, open legs, machines online and the time, and says so", [p.tiles(), r.output, p.verbs()]);

r = await p.shortcut(at(120, { mtm: 1250.4, open_legs: 5 })); keep(p);
const upd = p.sent[0];
check("TC-WIDGET-0022", p.verbs().join() === "PATCH scalp-fleet,GET scalp-fleet" && upd.b.sound === "ding" && JSON.stringify(p.tiles()) === JSON.stringify([P + "1,250", "5", "2/2", "10:02"]),
  "asked again while the card is on it changes that card, with a sound so that the iPhone does not hold the change back; no second card is started", [p.verbs(), upd.b]);

const early = (await p.widget(at(300)), p.sent.length); const w = await p.widget(at(120 + 540, { mtm: -300 })); keep(p);
const one = p.sent.length, quiet = !("sound" in p.sent[0].b), two = (await p.widget(at(120 + 545), "Scalp Fleet Car"), p.sent.length), now = p.tiles();
check("TC-WIDGET-0023", early === 0 && one === 1 && quiet && two === 0 && now[0] === M + "300" && w.widget && w.completed,
  "while the card is on, a refresh of a Scalp Fleet widget sends it the new figures without a sound, at most once in 9 minutes for all widgets together", [early, one, quiet, two, now]);

const off = phone(); await off.widget(base); const none = off.sent.length; await off.shortcut(base); const last = (await off.widget(at(3 * 3600 - 1)), off.sent.length), past = (await off.widget(at(3 * 3600 + 700)), off.sent.length);
const stop = phone(); await stop.shortcut(base); await stop.app(base, 2); const gone = Object.keys(stop.cards).length, after = (await stop.widget(at(900)), stop.sent.length);
check("TC-WIDGET-0024", none === 0 && last === 1 && past === 0 && gone === 0 && after === 0 && !(CARD in stop.files),
  "a widget sends nothing before the card is started, more than 3 hours after it was last asked for, or after it was removed", [none, last, past, gone, after]);

const made = phone(); await made.shortcut(base); const post = made.sent.find(s => s.m === "POST").b;
made.cards = {}; await made.widget(at(600)); const back = made.tiles();
check("TC-WIDGET-0025", post.stale_ttl === 2700 && post.dismissal_ttl === 0 && back && back[3] === "10:10",
  "a card that gets no new figures for 45 minutes takes itself off the screen, and the next refresh within the 3 hours brings it back", [post, back]);

const net = phone(); await net.shortcut(base); const before = net.tiles().join(), o1 = await net.shortcut(new Error("offline")); const n1 = net.sent.length; const o2 = await net.go(new Error("offline"), { family: "small", name: "Scalp Fleet", now: (T + 1200) * 1000 }); const n2 = net.sent.length;   // past the 9 minutes
check("TC-WIDGET-0026", n1 === 0 && n2 === 0 && net.tiles().join() === before && /Can't reach the Fleet Monitor/.test(o1.output) && o2.widget,
  "with the Fleet Monitor out of reach nothing is sent: old figures are never given a new time", [n1, n2, o1.output]);

const words = []; let drew = true, kept = true;
for (const [fail, re] of [[{ status: 401, body: {} }, /did not accept the key/], [{ status: 429, body: { code: "quota.exceeded" } }, /free PushWard updates are used up/], [{ status: 503, body: {} }, /answered 503/], [{ status: 404, body: {} }, /did not make the card/], [new Error("offline"), /No answer from PushWard/]]) {
  const x = phone({ fail }), q = await x.shortcut(base); if (!re.test(q.output || "")) words.push([q.output, String(re)]);
  if ((x.push === null) !== (fail.status === 401) || CARD in x.files) kept = false;
  const y = phone(); await y.shortcut(base); y.fail = fail; const z = await y.widget(at(600)); if (!z.widget || !z.completed) drew = false;
}
check("TC-WIDGET-0027", words.length === 0 && drew && kept, "a refused key, a used-up month, an error or no internet is said in plain words, is not taken as a card that is on, and never stops the widget from drawing; only a refused key is forgotten", [words, drew, kept]);

const blind = await phone({ targeted: 0 }).shortcut(base), mute = phone({ started: 0 }); const m1 = await mute.shortcut(base), m2 = await mute.shortcut(at(60));
const nk = phone({ push: null }), nk1 = await nk.shortcut(base), sk = phone({ key: null }), sk1 = await sk.shortcut(base);
check("TC-WIDGET-0028", /does not see this iPhone/.test(blind.output) && /sent to the card/.test(m1.output) && /has not told PushWard/.test(m2.output) && /paste the PushWard key/.test(nk1.output) && /paste the phone widget key/.test(sk1.output) && nk.sent.length + sk.sent.length === 0,
  "it says when PushWard does not see the iPhone, when the iPhone has not reported the card, and when a key is missing", [blind.output, m1.output, m2.output, nk1.output, sk1.output]);

const menu = phone({ push: null }); const wrong = await menu.go(base, { family: null, typed: "swt_x" }), n0 = menu.sent.length;
const right = await menu.go(at(0, { mtm: 125430 }, { attention_count: 2 }), { family: null, typed: "  hlk_new \n", picks: [0, 1, 1, -1] }); keep(menu);
const bodies = menu.sent.filter(s => s.m === "PATCH" && menu).map(s => s.b.content), bigOne = bodies.find(b => b.template === "code"), notes = right.alerts.map(a => a.message).join("\n");
check("TC-WIDGET-0029", wrong.chain.pushward_key === undefined && n0 === 0 && right.chain.pushward_key === "hlk_new" && bigOne.code === P + "1.25L" && bigOne.subtitle === "7 legs \u00B7 2 alerts \u00B7 10:00"
  && Object.keys(menu.cards).join() === "scalp-fleet" && menu.tiles()[2] === "2" && menu.cards["scalp-fleet"].content.tiles[2].label === "Alerts" && !notes.includes("hlk_new"),
  "opened in Scriptable it takes only a PushWard key, never shows it, and has a menu: tiles or one big figure (lakhs from one lakh up), never both cards at once; alerts take the place of machines online", [n0, bigOne, Object.keys(menu.cards)]);

const text = JSON.stringify(all.concat(menu.sent).map(s => s.b)), first = all[0].b.content;
const home = await run({ answer: { status: 200, body: base }, family: null }), homeW = JSON.stringify((await run({ answer: { status: 200, body: base }, push: "hlk_test" })).widget) === JSON.stringify((await run({ answer: { status: 200, body: base } })).widget);
check("TC-WIDGET-0030", !/Dhivakar|Icefield|swt_|hlk_|11865|4023|8391/.test(text) && all.every(s => s.url.startsWith("https://api.pushward.app/activities")) && home.widget.presented === "large" && home.requests.length === 1 && homeW,
  "only the four totals and the time go to PushWard: no machine, strategy or person's name, no key; the Home Screen widget is as it was", text.slice(0, 300));
if (process.argv[2] === "--sent") fs.writeFileSync(process.argv[3], JSON.stringify(all.concat(menu.sent).map(s => ({ method: s.m, path: "/activities", body: s.b }))));
console.log(`\n${ok} passed, ${bad.length} failed`); process.exit(bad.length ? 1 : 0);
