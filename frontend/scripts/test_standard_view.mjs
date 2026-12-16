// UI_ROLES_20261215 — TD-233 follow-up. Run: node frontend/scripts/test_standard_view.mjs
// Admin users (Anbu, Dhivakar) see everything; every other user is a standard user who sees a limited view on every
// page. The licence alone decides it — the same in the desktop window, a browser on the computer, or a phone over
// Tailscale. These checks keep it that way.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const read = (p) => readFileSync(join(SRC, p), "utf8");
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); }
  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const ok = (c, m) => { if (!c) throw new Error(m); };
const walk = (d) => readdirSync(d).flatMap((n) => { const p = join(d, n);
  return statSync(p).isDirectory() ? walk(p) : (/\.(jsx?|mjs)$/.test(n) ? [p] : []); });

tc("TC-PHONE-0004", "Analytics shows a loss with a minus sign, a profit without one", () => {
  const an = read("pages/Analytics.jsx");
  const m = an.match(/function fmtInr\(v\) \{[\s\S]*?\n\}/);
  ok(m, "fmtInr not found");
  const fmtInr = new Function(`${m[0]}; return fmtInr;`)();
  ok(fmtInr(-1189) === "−₹1,189", `loss: ${fmtInr(-1189)}`);
  ok(fmtInr(1024) === "₹1,024", `profit: ${fmtInr(1024)}`);
  ok(fmtInr(-0.3) === "₹0", `rounds to zero: ${fmtInr(-0.3)}`);
  ok(fmtInr(null) === "—", "missing value");
  ok(!/-\{fmtInr\((?!Math\.abs)/.test(an), "a caller adds its own minus to a signed value");
});
tc("TC-PHONE-0005", "The Debug button is gone from Settings", () => {
  const st = read("pages/Settings.jsx");
  ok(!/<DebugPanel\s*\/>/.test(st) && !/import DebugPanel/.test(st), "Settings still mounts DebugPanel");
  const users = walk(SRC).filter((p) => /<DebugPanel[\s/>]/.test(readFileSync(p, "utf8")));
  ok(users.length === 0, `still mounted in ${users.join(", ")}`);
});
tc("TC-PHONE-0006", "Admin or standard view comes from the licence alone, never from how the app is reached", () => {
  const h = read("hooks/useEntitlements.js");
  ok(h.includes('const isAdminUi = license?.ui_level === "admin";'), "isAdminUi is no longer licence ui_level === admin");
  const bad = [];
  for (const p of walk(SRC)) {
    readFileSync(p, "utf8").split("\n").forEach((line, i) => {
      if (/isAdminUi|ui_level/.test(line) && /hostname|ts\.net|location\.|__TAURI__|localStorage|sessionStorage|searchParams/.test(line))
        bad.push(`${p.slice(SRC.length + 1)}:${i + 1}`);
    });
  }
  ok(bad.length === 0, `admin decided from the address or storage: ${bad.join(", ")}`);
  const app = read("App.jsx");
  for (const [path, comp] of [["/backtest", "AdminOnlyBacktest"], ["/fleet", "AdminOnlyFleet"]]) {   // ── FLEET_IN_APP_20261216 ── /fleet
    ok(new RegExp(`path="${path}"\\s+element=\\{<${comp} />\\}`).test(app), `${path} is not behind ${comp}`);
    const body = app.match(new RegExp(`function ${comp}\\(\\) \\{[\\s\\S]*?\\n\\}`));
    ok(body && /if \(!isAdminUi/.test(body[0]), `${comp} does not send a standard user back to the Dashboard`);
  }
  ok(/if \(!isAdminUi\) return <LotsOnlySettings \/>;/.test(read("pages/Settings.jsx")), "standard users no longer get the lots-only Settings");
});
tc("TC-PHONE-0010", "Standard Settings on a phone: label above control, account box inside the card", () => {
  const lo = read("pages/LotsOnlySettings.jsx");
  const f = lo.match(/function Field\([\s\S]*?\n\}/);
  ok(f && /const isMobile = useIsMobile\(\);/.test(f[0]) && /flexDirection: isMobile \? "column" : "row"/.test(f[0]), "Field does not stack on a phone");
  ok(/const selectStyle = \{\n  maxWidth: "100%",/.test(read("components/AccountSelector.jsx")), "account box can grow past its card");
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
