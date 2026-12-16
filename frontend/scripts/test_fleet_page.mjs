// FLEET_IN_APP_20261216 — TD-260. Run: node frontend/scripts/test_fleet_page.mjs
// The Fleet page inside the app: admin licences only (route, nav, phone tab, shortcut), it talks only to the app's own
// backend (/api/fleet-view/*), shows machine texts as plain text, and prints money and times as the website does.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";   // ── FLEET_ROUND_20261216 ── runs the website's pages.inr
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const read = (p) => readFileSync(join(SRC, p), "utf8");
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); }
  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const ok = (c, m) => { if (!c) throw new Error(m); };
const app = read("App.jsx");
const page = read("pages/Fleet.jsx");
const fn = (name) => {
  const m = page.match(new RegExp(`function ${name}\\([^)]*\\) \\{[\\s\\S]*?\\n\\}`));
  ok(m, `${name} not found in Fleet.jsx`);
  return m[0];
};

tc("TC-FLEETAPP-0009", "Only an admin licence gets the Fleet page: route, top bar, phone tab bar and the F key", () => {
  ok(/<Route path="\/fleet" element=\{<AdminOnlyFleet \/>\} \/>/.test(app), "/fleet is not behind AdminOnlyFleet");
  const gate = app.match(/function AdminOnlyFleet\(\) \{[\s\S]*?\n\}/);
  ok(gate && /if \(!loaded \|\| !pv\.ready\) return null;/.test(gate[0]) && /if \(!isAdminUi \|\| !pv\.isVisible\("\/fleet"\)\) return <Dashboard \/>;/.test(gate[0]),
    "AdminOnlyFleet must wait for the licence and settings and send a standard user, or Fleet switched off, to the Dashboard");
  ok(/it\.path !== "\/backtest" && it\.path !== "\/fleet"/.test(app), "the top bar shows Fleet to standard users");
  ok(/\.\.\.\(isVisible\("\/fleet"\) \? \[\{ path: "\/fleet", label: "Fleet"/.test(app), "the phone tab bar does not follow the admin + Show Fleet rule");
  ok(/f: "\/fleet"/.test(app), "the F shortcut is missing");
});

tc("TC-FLEETAPP-0010", "The page talks only to the app's backend (/api/fleet-view/*) and shows machine texts as plain text", () => {
  ok(/fetch\(`\$\{getApiBase\(\)\}\/api\/fleet-view\/\$\{path\}`/.test(page), "the page does not call /api/fleet-view on getApiBase()");
  ok((page.match(/fetch\(/g) || []).length === 1, "the page fetches somewhere else too");
  ok(!/sslip|139\.59|https:\/\//.test(page.replace(/^ \*.*$/gm, "")), "the page names the droplet itself (the backend gives the address)");
  ok(!/dangerouslySetInnerHTML|innerHTML/.test(page), "the page writes HTML from the portal");
  ok(!/localStorage|sessionStorage|document\.cookie/.test(page), "the page keeps the sign-in in the browser (the backend keeps it)");
  ok(/encodeURIComponent\(m\.key\)/.test(page) && /encodeURIComponent\(a\.key\)/.test(page), "machine keys go into links unescaped");
});

tc("TC-FLEETAPP-0011", "Money and times read as on the website: +₹1,28,667 / −₹1,189 / ₹0, IST hh:mm, 'N min ago'", () => {
  const inr = new Function(`${fn("inr")}; return inr;`)();
  ok(inr(128667) === "+₹1,28,667", `lakh grouping: ${inr(128667)}`);
  ok(inr(-1189.4) === "−₹1,189", `loss: ${inr(-1189.4)}`);
  ok(inr(0.3) === "₹0" && inr(-0.4) === "₹0", "rounds to zero without a sign");
  ok(inr(null) === "—" && inr(undefined) === "—" && inr("x") === "—", "missing value");
  ok(inr(12345678) === "+₹1,23,45,678", `crore grouping: ${inr(12345678)}`);
  const t = new Function(`${fn("istParts")}; ${fn("hm")}; ${fn("hms")}; ${fn("ago")}; return { hm, hms, ago };`)();
  const ts = Date.UTC(2026, 11, 16, 4, 5, 9) / 1000;          // 09:35:09 IST
  ok(t.hm(ts) === "09:35" && t.hms(ts) === "09:35:09", `IST: ${t.hm(ts)} ${t.hms(ts)}`);
  ok(t.hm(null) === "—", "no time");
  ok(t.ago(ts - 30, ts) === "30 s ago" && t.ago(ts - 600, ts) === "10 min ago" && t.ago(ts - 7200, ts) === "2 h ago"
     && t.ago(ts - 3 * 86400, ts) === "3 days ago" && t.ago(null, ts) === "never", "ago() differs from the website's");
});

tc("TC-FLEETAPP-0012", "Signed out or ended: the page shows the website's three fields; the code field keeps digits only", () => {
  ok(/autoComplete="username"/.test(page) && /type="password"/.test(page) && /autoComplete="one-time-code"/.test(page),
    "the sign-in form lacks username / password / one-time-code fields");
  ok(/replace\(\/\[\^0-9 \]\/g, ""\)/.test(page), "the code field takes letters");
  ok(/if \(b\.signed_in === false\) \{ setSignIn\(\{ note: b\.ended \? b\.error : "" \}\); return; \}/.test(page),
    "an ended session does not bring back the sign-in form with its reason");
  ok(/document\.visibilityState !== "hidden"/.test(page), "the page keeps asking while hidden");
});

// ── FLEET_IN_APP_20261216 ── hidden until App Settings → Pages → "Show Fleet" is ticked
tc("TC-FLEETAPP-0013", "Fleet is off by default: an admin ticks Settings → App Settings → Show Fleet to see it", () => {
  const pv = read("hooks/usePageVisibility.js");
  const row = pv.match(/\{ key: "fleet",\s+path: "\/fleet",\s+label: "Fleet",[^}]*adminOnly: true,[\s\S]*?\}/);
  ok(row, "Fleet is not an admin-only optional page (App Settings → Pages would not list Show Fleet)");
  ok(/return pages\[key\] === true;/.test(pv), "an optional page is on without an explicit true");
  ok(/\.filter\(\(it\) => isVisible\(it\.path\)\)/.test(app), "the top bar does not hide switched-off pages");
  const settingsRows = read("components/AppSettingsSection.jsx");
  ok(/title=\{`Show \$\{pg\.label\}`\}/.test(settingsRows) && /entitledPages\(isAdminUi\)/.test(settingsRows),
    "App Settings → Pages does not draw a Show <page> switch per entitled page");
});

// ── FLEET_ROUND_20261216 ── (DEF-191) the website's own pages.inr decides: same text for every amount,
// .50 values above all (a 0.05 tick × 130 qty makes them common)
tc("TC-FLEETAPP-0014", "Rupees round exactly as the website: a .50 goes to the even rupee (6,090.50 → +₹6,090, −4,791.50 → −₹4,792)", () => {
  const inr = new Function(`${fn("inr")}; return inr;`)();
  ok(inr(6090.5) === "+₹6,090" && inr(-4790.5) === "−₹4,790" && inr(-4791.5) === "−₹4,792", `.50 cases: ${inr(6090.5)} ${inr(-4790.5)} ${inr(-4791.5)}`);
  ok(inr(0.5) === "₹0" && inr(-0.5) === "₹0" && inr(1.5) === "+₹2" && inr(2.5) === "+₹2", "small .50 cases");
  const vals = [];
  for (let i = -400; i <= 400; i++) vals.push(i + 0.5, i * 6.5, i * 0.05 * 130 * 3, i * 0.1 + i * 0.2, i * 1234.5 + 0.5, i * 0.3333);
  vals.push(128667.5, -13327.54, 0, 99999.5, 100000.5, 1e7 + 0.5);
  const monitor = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "monitor_server");
  const py = spawnSync("python3", ["-I", "-B", "-c",
    "import sys, json; sys.path.insert(0, '.'); import pages; print(json.dumps([pages.inr(v) for v in json.load(sys.stdin)]))"],
    { cwd: monitor, input: JSON.stringify(vals), encoding: "utf8" });
  ok(py.status === 0, `could not run the website's pages.inr: ${(py.stderr || py.error || "").toString().slice(0, 200)}`);
  const site = JSON.parse(py.stdout);
  const diff = vals.map((v, i) => [v, site[i], inr(v)]).filter(([, a, b]) => a !== b);
  ok(diff.length === 0, `${diff.length} of ${vals.length} amounts differ from the website, e.g. ${JSON.stringify(diff.slice(0, 3))}`);
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
