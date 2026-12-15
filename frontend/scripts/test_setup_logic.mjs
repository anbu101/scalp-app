// frontend/scripts/test_setup_logic.mjs — ── SETUP_SCREEN_20261215 ── (TD-232) TC-SETUP-0011…0014
// Run: node frontend/scripts/test_setup_logic.mjs   (copies the pure module to a temp dir and imports it)
import { mkdtempSync, copyFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const tmp = mkdtempSync(join(tmpdir(), "setup_logic_"));
const dst = join(tmp, "setupLogic.mjs");
copyFileSync(join(here, "..", "src", "setup", "setupLogic.js"), dst);
const L = await import(pathToFileURL(dst).href);
rmSync(tmp, { recursive: true, force: true });

let pass = 0, fail = 0;
const check = (name, cond, detail = "") => {
  if (cond) { pass++; console.log(`  PASS  ${name}`); } else { fail++; console.log(`  FAIL  ${name}  ${detail}`); }
};
const J = JSON.stringify;

check("TC-SETUP-0011 an admin user sees five steps with Telegram as step 4; a standard user sees four, without Telegram",
  J(L.stepsFor(true).map((s) => s.key)) === J(["kite_app", "kite_keys", "kite_login", "telegram", "strategies"])
  && J(L.stepsFor(false).map((s) => s.key)) === J(["kite_app", "kite_keys", "kite_login", "strategies"]),
  J(L.stepsFor(false)));

const st = (o) => ({ steps: { kite_app: false, kite_keys: false, kite_login: false, telegram: false, strategies: false, ...o } });
check("TC-SETUP-0012 Setup opens at the first step without a tick (a standard user's Telegram is never waited on), and Finish needs steps 1–3",
  L.firstOpenStep(st({}), true) === 0 && L.firstOpenStep(st({ kite_app: true, kite_keys: true }), true) === 2
  && L.firstOpenStep(st({ kite_app: true, kite_keys: true, kite_login: true }), false) === 3
  && L.firstOpenStep(st({ kite_app: true, kite_keys: true, kite_login: true, telegram: true, strategies: true }), true) === 4
  && J(L.missingRequired(st({ kite_app: true }))) === J(["Connect Kite", "Log in to Kite"])
  && L.missingRequired(st({ kite_app: true, kite_keys: true, kite_login: true })).length === 0);

const tok = "AbCdEf0123456789XyZ0123456789abc";
const a = L.parseLoginAddress(`https://scalp-ravi.tail1234.ts.net/zerodha/callback?action=login&type=login&status=success&request_token=${tok}`);
const b = L.parseLoginAddress(`  ${tok}  `);
const c = L.parseLoginAddress("https://scalp-ravi.tail1234.ts.net/zerodha/callback?status=cancelled");
const d = L.parseLoginAddress("https://kite.zerodha.com/connect/login?api_key=x");
const e = L.parseLoginAddress("scalp-ravi.tail1234.ts.net/zerodha/callback?request_token=" + tok + "&status=success");
check("TC-SETUP-0013 'Paste the address after login' takes the whole address or the bare code; a cancelled login, an address with no code, or nothing pasted is refused with a sentence",
  a.token === tok && b.token === tok && e.token === tok && /did not finish/.test(c.error || "") && /no login code/.test(d.error || "")
  && /Paste the address/.test(L.parseLoginAddress("").error || ""), J({ a, b, c, d, e }));

check("TC-SETUP-0014 lots boxes take a whole number from 1 to the licence cap ('' leaves lots as they are); the login line names the account",
  L.checkLots("", 5).lots === null && L.checkLots(" 3 ", 5).lots === 3 && /1 to 5/.test(L.checkLots("6", 5).error || "")
  && /1 to 5/.test(L.checkLots("0", 5).error || "") && /whole number/.test(L.checkLots("2.5", 5).error || "")
  && L.loginLine({ logged_in_today: true, user_id: "RA1234", user_name: "Ravi K." }) === "Logged in as RA1234 (Ravi K.)"
  && L.loginLine({ logged_in_today: false, user_id: "RA1234" }) === "");

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
