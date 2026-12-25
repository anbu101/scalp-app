// frontend/scripts/test_alert_rules.mjs — ── UI_SAY_IT_20261225 ── (TD-356) the rules of the bell and its pop-ups
// (frontend/src/context/alertRules.js): what pops up, what only goes into the bell, what stays read after a reload.
//   node frontend/scripts/test_alert_rules.mjs          TC-UIAL-0020 …
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const { START, addAlerts, foldPopUps, foldText, indiaDay, keepToday, mergeSeen, nextStep, readSeen, seenOf } =
  await import(`data:text/javascript;base64,${readFileSync(join(SRC, "context/alertRules.js")).toString("base64")}`);
let pass = 0, fail = 0;
const eq = (id, name, got, want) => {
  const a = JSON.stringify(got), b = JSON.stringify(want);
  if (a === b) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}  [got ${a}, want ${b}]`); }
};
const ans = (o) => ({ events: [], earlier: [], latest_id: 0, start_id: "a", level: "admin", ...o });
const step = (state, o) => { const r = nextStep(state, ans(o)); return [r.state.cursor, r.again, r.pop.map((e) => e.id), r.quiet.map((e) => e.id), r.rebuild]; };

// ── one answer of the feed
eq("TC-UIAL-0020", "the first answer: today's alerts go into the bell and nothing pops up", step(START, { earlier: [{ id: 3 }, { id: 5 }], latest_id: 7 }), [7, false, [], [3, 5], true]);
const at7 = nextStep(START, ans({ latest_id: 7 })).state;
eq("TC-UIAL-0021", "a later answer: what is new pops up once", step(at7, { events: [{ id: 8 }], latest_id: 8 }), [8, false, [8], [], false]);
eq("TC-UIAL-0022", "the app was started again while the page stayed open: ask again from the beginning, take nothing of this answer",
  step(at7, { start_id: "b", events: [], latest_id: 2 }), [0, true, [], [], false]);
const b0 = nextStep(at7, ans({ start_id: "b", latest_id: 2 })).state;
eq("TC-UIAL-0022", "… then the alerts since the start pop up, none is lost", step(b0, { start_id: "b", events: [{ id: 1 }, { id: 2 }], latest_id: 2 }), [2, false, [1, 2], [], false]);
eq("TC-UIAL-0023", "the licence changed: the list is built again in the words of the new one, quietly", step(at7, { level: "standard", events: [{ id: 8 }], latest_id: 8 }), [-1, true, [], [], false]);
eq("TC-UIAL-0024", "an answer without the new fields works as before", (() => { const r = nextStep(START, { events: [], latest_id: 4 }); const q = nextStep(r.state, { events: [{ id: 5 }], latest_id: 5 }); return [r.state.cursor, q.pop.length, q.again]; })(), [4, 1, false]);
eq("TC-UIAL-0024", "an answer that is not one changes nothing", nextStep(at7, null).state, at7);

// ── the list
const n = (id, ts, o) => ({ id: `a-${id}`, start: "a", ids: [id], ts, title: `T${id}`, message: "m", read: false, ...o });
const keys = (l) => l.map((x) => x.id);
eq("TC-UIAL-0025", "newest first, whatever the order they come in", keys(addAlerts([n(2, 2000)], [n(3, 3000), n(1, 1000)])), ["a-3", "a-2", "a-1"]);
eq("TC-UIAL-0026", "the same alert is there once", keys(addAlerts([n(2, 2000)], [n(2, 2000)])), ["a-2"]);
const twin = addAlerts([n(1, 1000, { title: "Same", raw: "leg 1" })], [n(2, 4000, { title: "Same", raw: "leg 2" })]);
eq("TC-UIAL-0027", "the same sentence within ten seconds is one line; it keeps both numbers and both raw texts", [keys(twin), twin[0].ids, twin[0].raw], [["a-1"], [1, 2], "leg 1\nleg 2"]);
eq("TC-UIAL-0027", "the live and the paper trade of one strategy stay two lines", keys(addAlerts([n(1, 1000, { title: "Same", mode: "PAPER" })], [n(2, 1500, { title: "Same", mode: "LIVE" })])), ["a-2", "a-1"]);
eq("TC-UIAL-0027", "a minute later it is news again", keys(addAlerts([n(1, 1000, { title: "Same" })], [n(2, 61000, { title: "Same" })])), ["a-2", "a-1"]);
const two = (a, b) => { const l = addAlerts([n(1, 1000, { title: "Same", mode: a })], [n(2, 1500, { title: "Same", mode: b })]); return [keys(l), l[0].mode]; };
eq("TC-UIAL-0037", "one of the two does not say whether it is a live or a paper trade: one line, and it keeps the word that is known", [two("LIVE", ""), two("", "PAPER")], [[["a-1"], "LIVE"], [["a-1"], "PAPER"]]);
const out = n(0, 100000, { id: "sys-1", ids: [], kind: "signed_out", title: "Zerodha signed out" });
eq("TC-UIAL-0028", "the page saw the logout itself, the app reports it a minute later: one line", keys(addAlerts([out], [n(9, 160000, { kind: "signed_out" })])), ["sys-1"]);
eq("TC-UIAL-0028", "signed out, back, and signed out again: every change is there",
  keys(addAlerts([out], [n(9, 160000, { kind: "signed_in" }), n(10, 200000, { kind: "signed_out" })])), ["a-10", "a-9", "sys-1"]);
eq("TC-UIAL-0029", "the list keeps the newest hundred", (() => { const l = addAlerts([], Array.from({ length: 130 }, (_, i) => n(i + 1, i * 20000))); return [l.length, l[0].id, l[99].id]; })(), [100, "a-130", "a-31"]);
const day = Date.UTC(2026, 10, 17) - 330 * 60000;            // 17 Nov 00:00 India time
eq("TC-UIAL-0030", "a page left open overnight: read alerts of yesterday go, an unread one stays",
  keys(keepToday([n(3, day + 1000), n(2, day - 1000), n(1, day - 2000, { read: true })], day + 5000)), ["a-3", "a-2"]);
eq("TC-UIAL-0030", "the day is India's", [indiaDay(day) - indiaDay(day - 1), indiaDay(day + 86399999) - indiaDay(day)], [1, 0]);

// ── read and cleared, over a reload
const seen = seenOf([n(1, 1, { read: true }), n(2, 2), n(3, 3, { read: true, ids: [3, 4] }), n(9, 3, { read: true, start: "old" }), { ...out, read: true }], "a", 0);
eq("TC-UIAL-0031", "what was read is remembered by this start of the app and the alert's number, folded ones too", seen, { start: "a", read: [1, 3, 4], cleared: 0 });
eq("TC-UIAL-0031", "… and read again after a reload", readSeen(JSON.stringify(seen), "a"), seen);
eq("TC-UIAL-0032", "after a restart of the app the numbers begin again, so nothing counts as read", readSeen(JSON.stringify(seen), "b"), { start: "b", read: [], cleared: 0 });
eq("TC-UIAL-0032", "a broken note reads as nothing read", [readSeen("{", "a"), readSeen(null, "a"), readSeen('{"start":"a","read":"x"}', "a")].map((x) => [x.read, x.cleared]), [[[], 0], [[], 0], [[], 0]]);
eq("TC-UIAL-0033", "two windows: what one marked as read or cleared is not lost by the other",
  mergeSeen({ start: "a", read: [1, 2], cleared: 5 }, { start: "a", read: [2, 7], cleared: 3 }), { start: "a", read: [1, 2, 7], cleared: 5 });

// ── pop-ups
const t = (id, inBell = true) => ({ id, inBell });
const fold = (l, max) => { const r = foldPopUps(l, max); return [r.shown.map((x) => x.id), r.hidden.map((x) => x.id), foldText(r.hidden)]; };
eq("TC-UIAL-0034", "five alerts on a computer: the newest three and one line for the rest", fold([t(1), t(2), t(3), t(4), t(5)], 3), [[3, 4, 5], [1, 2], "2 more in the bell"]);
eq("TC-UIAL-0034", "three fit", foldPopUps([t(1), t(2), t(3)], 3).hidden, []);
eq("TC-UIAL-0035", "an answer to a press is not in the bell, so alerts fold before it", fold([t(1, false), t(2), t(3), t(4)], 3), [[1, 3, 4], [2], "1 more in the bell"]);
eq("TC-UIAL-0035", "and the line does not say \"in the bell\" when that is not true", fold([t(1, false), t(2, false), t(3, false), t(4, false)], 3), [[2, 3, 4], [1], "1 more"]);
eq("TC-UIAL-0036", "one at a time on a phone", fold([t(1), t(2), t(3)], 1), [[3], [1, 2], "2 more in the bell"]);

// ── the words of the alerts the page raises itself are the app's own (backend/app/event_bus/alert_words.py)
const read = (f) => readFileSync(join(SRC, "..", "..", f), "utf8");
const page = [...read("frontend/src/context/NotificationProvider.jsx").matchAll(/pageAlert\(synthSeqRef\.current, "(\w+)", "(\w+)", "([^"]+)", "([^"]+)"/g)].map((m) => m.slice(1, 5));
const app = page.map(([kind]) => (read("backend/app/event_bus/alert_words.py").match(new RegExp(`_k\\("${kind}", "(\\w+)", "([^"]+)", "([^"]+)"`)) || []).slice(1, 4));
eq("TC-UIAL-0038", "Zerodha signed out and connected again: the page and the app say it in the same words", page.map((p) => p.slice(1)), app);
eq("TC-UIAL-0038", "… both are there", page.map((p) => p[0]), ["signed_out", "signed_in"]);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
