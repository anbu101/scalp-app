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
const { fmtMoney } = await import("data:text/javascript;base64," + Buffer.from(read("components/kit/format.js")).toString("base64"));
const walk = (d) => readdirSync(d).flatMap((n) => { const p = join(d, n);
  return statSync(p).isDirectory() ? walk(p) : (/\.(jsx?|mjs)$/.test(n) ? [p] : []); });

tc("TC-PHONE-0004", "Analytics shows a loss with a minus sign, a profit without one", () => {
  // ── UI_TRADES_20261225 ── (TD-359) the page writes money with the shared formatter now
  ok(fmtMoney(-1189) === "−₹1,189", `loss: ${fmtMoney(-1189)}`);
  ok(fmtMoney(1024) === "+₹1,024" && fmtMoney(1024, { sign: false }) === "₹1,024", `profit: ${fmtMoney(1024)}`);
  ok(fmtMoney(-0.3) === "₹0", `rounds to zero: ${fmtMoney(-0.3)}`);
  ok(fmtMoney(null) === "—", "missing value");
  const pages = ["pages/Analytics.jsx", "components/trades/TradesView.jsx", "components/trades/TradeList.jsx", "components/analytics/Charts.jsx"].map(read);
  ok(pages.slice(1).every((x) => x.includes("fmtMoney")) && !pages.some((x) => /-\{fmtMoney\(/.test(x) || /toLocaleString\("en-IN"/.test(x)), "a caller adds its own minus, or writes money by itself");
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
  // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) the row is shared by both Settings pages now (was a Field of its own in LotsOnlySettings.jsx)
  ok(/import \{ Field,[^}]*\} from "\.\.\/components\/settings\/form"/.test(read("pages/LotsOnlySettings.jsx")), "the standard page does not use the shared Field");
  const f = read("components/settings/form.jsx").match(/function Field\([\s\S]*?\n\}/);
  ok(f && /const isMobile = useIsMobile\(\);/.test(f[0]) && /flexDirection: isMobile \? "column" : "row"/.test(f[0]), "Field does not stack on a phone");
  ok(/const selectStyle = \{\n  maxWidth: "100%",/.test(read("components/AccountSelector.jsx")), "account box can grow past its card");
});
// ── UI_SAY_IT_20261225 ── (TD-356) names that every licence reads
tc("TC-UIRUL-0021", "Under a strategy's name a standard user reads the instrument only; the admin keeps the line that tells the method", () => {
  const m = {};
  new Function("m", read("strategies/displayNames.js").replace(/^export (const|function) (\w+)/gm, "$1 $2") + "\nObject.assign(m, { STRATEGY_DISPLAY, stratName, stratSub });")(m);
  const ids = Object.keys(m.STRATEGY_DISPLAY);
  ok(ids.length >= 20, `only ${ids.length} strategies found`);
  for (const id of ids) {
    const sub = m.stratSub(id, false), name = m.stratName(id, false);
    ok(["NIFTY weekly", "NIFTY options", "BANKNIFTY options", "SENSEX options", "NIFTY and SENSEX options"].includes(sub), `${id}: "${sub}"`);   // ── SNX_V1_20261228 ── ── EMBER_F_20270101 ──
    ok(name && name !== id && name !== m.STRATEGY_DISPLAY[id].real && !/_V\d/.test(name), `${id}: name "${name}"`);
  }
  const admin = { VET_V1: "NIFTY 5m trend", ORB_V1: "15m ORB breakout", EMC_V1: "NIFTY + Sensex expiry, against the crowd", BRK_V1: "09:25 ₹180 breakout",
    STFC_V1: "SuperTrend flip-confirm", FIB_V1: "Fibonacci breakout", IC_V2: "NIFTY weekly", SNX_V1: "Sensex weekend, evening, morning, break" };
  for (const [id, was] of Object.entries(admin)) ok(m.stratSub(id, true) === was, `admin ${id}: "${m.stratSub(id, true)}"`);
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
