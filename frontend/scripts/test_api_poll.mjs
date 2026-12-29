// frontend/scripts/test_api_poll.mjs — ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397)
// Reads that a page asks again every few seconds (header, today's positions) are given up when they hang: a window has six connections
// to the app, and on 29 Dec 2026 reads that waited for Angel One held all six. The real api.js; only fetch and the clock are stand-ins.
//   node frontend/scripts/test_api_poll.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const say = console.log;
console.log = () => {}; console.error = () => {};
globalThis.window = { __SCALP_API_BASE__: "http://test" };
let open = 0, asked = [], hang = false;
globalThis.fetch = (url, { signal } = {}) => new Promise((ok, no) => {
  asked.push(url); open += 1;
  if (!hang) { open -= 1; ok({ ok: true, status: 200, json: async () => ({ url }) }); return; }
  signal?.addEventListener("abort", () => { open -= 1; no(new Error("aborted")); });
});
const timers = new Map(); let n = 0;
globalThis.setTimeout = (f, ms) => { timers.set(++n, { f, ms }); return n; };
globalThis.clearTimeout = (id) => { timers.delete(id); };
const api = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "api.js")).toString("base64")}`);
let pass = 0, fail = 0;
const ok = (id, name, yes, got) => { if (yes) { pass++; say(`  PASS  ${id} ${name}`); } else { fail++; say(`  FAIL  ${id} ${name}  [got ${JSON.stringify(got)}]`); } };

const READS = { getStatus: "/status", getZerodhaStatus: "/zerodha/status", getAccountBalance: "/zerodha/funds", getGuardStatus: "/api/guard/status", getTodayPositions: "/positions/today" };
for (const f of Object.keys(READS)) await api[f]();
ok("TC-ANGEL-0019", "the app answers: each read has its answer and leaves no timer behind", asked.join() === Object.values(READS).map((p) => `http://test${p}`).join() && timers.size === 0, [asked, timers.size]);

hang = true;
const ends = Object.keys(READS).map((f) => api[f]().then((v) => v, () => "failed"));
await Promise.resolve();
const held = open, limits = [...timers.values()].map((t) => t.ms);
[...timers.values()].forEach((t) => t.f());
const got = await Promise.all(ends);
ok("TC-ANGEL-0020", "the app does not answer: each read is given up after 8 seconds and its connection is free again", held === 5 && limits.every((ms) => ms === 8000) && limits.length === 5 && open === 0, [held, limits, open]);
ok("TC-ANGEL-0021", "a read that is given up counts as failed (the balance: none), so the page keeps its last answer", got.filter((x) => x === "failed").length === 4 && got[2].net === null, got);

const app = readFileSync(join(SRC, "App.jsx"), "utf8");
const round = app.slice(app.indexOf("const pollHealth"), app.indexOf("setInterval(pollHealth"));
const LIMITED = [...Object.keys(READS), "poll"], calls = [...round.slice(round.indexOf("allSettled([") + 12, round.indexOf("]);")).matchAll(/^\s*(\w+)\(/gm)].map((m) => m[1]);
ok("TC-ANGEL-0022", "the header asks a new round only when the last one has ended, and each of its six reads has the limit", /if \(asking\.current\) return;/.test(round) && /finally \{ asking\.current = false; \}/.test(round)
  && calls.length === 6 && calls.every((c) => LIMITED.includes(c)), calls);
const card = readFileSync(join(SRC, "components", "AngelAccountCard.jsx"), "utf8");
ok("TC-ANGEL-0030", "Connections: while the first login goes on, the Angel One card asks again and does not say signed out",
  /if \(!status\?\.waiting\) return undefined;\s*const t = setTimeout\(refresh, 3000\);[^}]*\}, \[status\]\);/.test(card) && /waiting \? "Not known yet" : configured \?/.test(card));
say(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
