// FLEET_IN_APP_20261216 — TD-260. Run: node frontend/scripts/test_fleet_page.mjs
// FLEET_APP_VIEWS_20261216 — TD-263 part 1: TC-FLEETAPP-0018…0019 (in-app Machine / Alerts / Trades / Timeline; the
// website's number and time formats). The pages drawn and clicked through: scripts/test_fleet_views.mjs.
// FLEET_APP_DAY_20261216 — TD-263 part 2: TC-FLEETAPP-0027…0028 (Day summary and Health: where they read and lead; the
// analytics' percentages, ratios, hold times and chart labels printed as the website prints them).
// FLEET_APP_SUPPORT_20261216 — TD-263 part 3: TC-FLEETAPP-0040 (Support: where it reads and posts, every change behind a
// fresh code kept nowhere). The pages drawn and clicked through: scripts/test_fleet_views.mjs (0035…0039).
// FLEET_HERO_20261218 — TD-294: TC-FLEETAPP-0048 (the dashboard's top, pages/FleetHero.jsx: the Dashboard's chart and tickers,
// no call of its own, only the chart's two choices kept in the browser). Drawn and clicked: scripts/test_fleet_views.mjs (0045…0047).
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
// ── FLEET_APP_VIEWS_20261216 ── the page is three files now: the shell + dashboard, the views, what they share
const shell = read("pages/Fleet.jsx");
const views = read("pages/FleetViews.jsx");
const kit = read("pages/fleetKit.jsx");
const day = read("pages/FleetDay.jsx");   // ── FLEET_APP_DAY_20261216 ── Day summary, Health
const sup = read("pages/FleetSupport.jsx");   // ── FLEET_APP_SUPPORT_20261216 ── Support
const page = [shell, views, kit, day, sup].join("\n");
const heroSrc = read("pages/FleetHero.jsx");   // ── FLEET_HERO_20261218 ── (TD-294) the dashboard's top
const fn = (name) => {
  const m = page.match(new RegExp(`function ${name}\\([^)]*\\) \\{[\\s\\S]*?\\n\\}`));
  ok(m, `${name} not found in the Fleet page`);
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
  ok(/export async function api\(path, opts = \{\}\)/.test(kit) && !/getApiBase/.test(shell + views), "a view calls the backend by itself");
  ok(!/sslip|139\.59|https:\/\//.test(page.replace(/^ \*.*$/gm, "")), "the page names the droplet itself (the backend gives the address)");
  ok(!/dangerouslySetInnerHTML|innerHTML/.test(page), "the page writes HTML from the portal");
  ok(!/localStorage|sessionStorage|document\.cookie/.test(page), "the page keeps the sign-in in the browser (the backend keeps it)");
  // ── FLEET_APP_VIEWS_20261216 ── in-app links carry keys in URLSearchParams (escaped); website links escape them too
  // ── FLEET_APP_SUPPORT_20261216 ── Support is the app's own now: its link goes through go() (URLSearchParams) and its
  // Open in browser escapes the key
  ok(/const q = new URLSearchParams\(\);/.test(shell) && /webPath=\{`\/machine\/\$\{encodeURIComponent\(key\)\}`\}/.test(views)
     && /ctx\.go\("support", \{ key: m\.key \}\)/.test(views)
     && /`\/machine\/\$\{encodeURIComponent\(mkey\)\}\/support\?tab=/.test(sup), "machine keys go into links unescaped");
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
  ok(/if \(b\.signed_in === false\) \{ onSignedOut\(b\.ended \? b\.error : ""\); return; \}/.test(kit)
     && /const onSignedOut = useCallback\(\(note\) => \{ setSignIn\(\{ note: note \|\| "" \}\); \}, \[\]\);/.test(shell),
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

// ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1)
tc("TC-FLEETAPP-0018", "The website's Machine, Alerts, Trades and Timeline open inside the app; only 'Open in browser' and Debug with Claude go to the website (Support too opens in the app since TD-263 part 3)", () => {
  ok(/\{ machine: MachineView, alerts: AlertsView, trades: TradesView, timeline: TimelineView,[\s\S]{0,90}\}\[v\] \|\| DashboardView/.test(shell),   // FLEET_APP_DAY_20261216: + day, health; WEEKLY_TESTS_20270101: + screener
    "the four views are not picked by ?v=");
  for (const n of ["machine", "alerts", "trades", "timeline"]) ok(new RegExp(`useFleetData\\(\`view/${n}\\?`).test(views), `the ${n} view does not read view/${n}`);
  ok(/onClick=\{\(\) => go\("machine", \{ key: m\.key \}\)\}>Details →/.test(shell), "a machine card does not open its page in the app");
  ok(/onClick=\{\(\) => send\(a\.alert_id\)\}/.test(shell) && /go\("machine", \{ key: a\.key \}\)/.test(shell),   // ── UI_FLEET_20261225 ── (TD-358) an alert's line says "Got it" (was: opened Alerts); TC-UIFLT-0015 presses it
    "Needs attention does not send Got it / open the machine in the app");
  ok(/onClick=\{\(\) => go\("timeline"\)\}>Timeline →/.test(shell) && /onClick=\{\(\) => go\("alerts", \{ unacked: "1", days: "7" \}\)\} \/>/.test(heroSrc),   // ── FLEET_HERO_20261218 ── the count sits in the top's strip now
    "the feed's Timeline or the alerts count does not open in the app");
  ok(!/openExternal\(portalLink\(portal, `\/(alerts|timeline|machine)/.test(shell), "the dashboard still sends Alerts / Timeline / a machine to the website");
  ok((views.match(/openExternal\(/g) || []).length === 1 && !/Support ↗/.test(views) && /openExternal\(r\.debug_url\)/.test(views),
    "the views open the website for something other than Debug with Claude");   // FLEET_APP_SUPPORT_20261216: Support is in the app
  ok(/api\("ack", \{ method: "POST", body: JSON\.stringify\(\{ id: a\.id, note \}\) \}\)/.test(views), "Acknowledge does not post {id, note} to the backend");
  ok(/useFleetData\(`view\/trades\?\$\{q\}`, 0,/.test(views) && /live \? TIMELINE_MS : 0/.test(views),
    "Trades must not poll, and the Timeline must poll only today");
  ok(/if \(\(stopped && stopped\(\)\) \|\| my !== seq\.current\) return;/.test(kit), "a late answer for an old filter can overwrite the new one");
});

tc("TC-FLEETAPP-0019", "Prices, dates and times read exactly as on the website (pages.num / dt / entry_when / hms, run here)", () => {
  const f = new Function(`${fn("istParts")}; ${fn("num")}; ${fn("dt")}; ${fn("entryWhen")}; ${fn("hms")}; return { num, dt, entryWhen, hms };`)();
  const prices = [];
  for (let i = 1; i <= 3000; i++) prices.push(Math.round(i * 0.05 * 1000) / 1000, Math.round(i * 37.123) / 100, i * 1111.11);
  prices.push(100.12, 0.05, 0, 123456.78, 9999999.99);
  const t0 = Date.UTC(2026, 11, 14, 18, 25, 0) / 1000;         // 23:55:00 IST on 14 Dec: crosses IST midnight
  const times = [];
  for (let i = 0; i < 2000; i++) times.push(t0 + i * 97.3);
  const days = ["2026-12-14", "2026-12-15", "2026-12-16"];
  const pairs = times.map((t, i) => [t, days[i % 3]]);
  const monitor = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "monitor_server");
  const py = spawnSync("python3", ["-I", "-B", "-c",
    "import sys, json; sys.path.insert(0, '.'); import pages; d = json.load(sys.stdin); "
    + "print(json.dumps({'num': [pages.num(v) for v in d['p']], 'dt': [pages.dt(t) for t in d['t']], "
    + "'hms': [pages.hms(t) for t in d['t']], 'ew': [pages.entry_when(t, day) for t, day in d['pairs']]}))"],
    { cwd: monitor, input: JSON.stringify({ p: prices, t: times, pairs }), encoding: "utf8" });
  ok(py.status === 0, `could not run the website's pages helpers: ${(py.stderr || py.error || "").toString().slice(0, 200)}`);
  const site = JSON.parse(py.stdout);
  // the app gets round(v, 2) from the portal (app_fleet._price); the website prints pages.num(v) of the raw price
  const pyRound = JSON.parse(spawnSync("python3", ["-I", "-B", "-c", "import sys, json; print(json.dumps([round(v, 2) for v in json.load(sys.stdin)]))"],
    { input: JSON.stringify(prices), encoding: "utf8" }).stdout);
  const diffs = [
    ...pyRound.map((v, i) => ["num", prices[i], site.num[i], f.num(v)]),
    ...times.map((t, i) => ["dt", t, site.dt[i], f.dt(t)]),
    ...times.map((t, i) => ["hms", t, site.hms[i], f.hms(t)]),
    ...pairs.map(([t, d], i) => ["entry_when", `${t} ${d}`, site.ew[i], f.entryWhen(t, d)]),
  ].filter(([, , a, b]) => a !== b);
  ok(diffs.length === 0, `${diffs.length} differ from the website, e.g. ${JSON.stringify(diffs.slice(0, 4))}`);
  ok(f.num(null) === "—" && f.num("") === "—" && f.num(undefined) === "—" && f.dt(null) === "—" && f.entryWhen(null, "2026-12-16") === "—",
    "missing values");
});

// ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) Day summary and Health
tc("TC-FLEETAPP-0027", "Day summary and Health are tabs of the Fleet page, read through the app's backend; only Open in browser leaves the app", () => {
  // FLEET_APP_SUPPORT_20261216: Support sits between them, as on the website; WEEKLY_TESTS_20270101 (DEF-456): then Screener
  ok(/\["day", "Day summary"\], \["support", "Support"\],[^\n]*\n\s*\["screener", "Screener"\],[^\n]*\n\s*\["health", "Health"\]/.test(kit), "no Day summary / Health tabs in the frame");
  ok(/day: DayView,\s*health: HealthView, support: SupportView, screener: ScreenerView \}\[v\]/.test(shell), "?v=day / ?v=health do not pick the Day and Health views");
  ok(/onClick=\{\(\) => go\("day"\)\}>Day summary →/.test(shell), "the dashboard's Fleet by strategy has no Day summary link");
  ok(/useFleetData\(`view\/day\?\$\{q\}`, live \? LIVE_MS : 0, ctx\.onSignedOut\)/.test(day), "the Day summary must poll only while it reaches today");
  ok(/useFleetData\("view\/health", 0, ctx\.onSignedOut\)/.test(day), "Health must be read once");
  ok(/query\(sp, \["day", "from", "to", "device", "view"\]\)/.test(day), "the Day summary must pass the website's own filter names");
  ok(!/openExternal|window\.open|fetch\(|innerHTML/.test(day), "FleetDay.jsx must not open the website, fetch or write HTML itself");
  ok(/webPath=\{`\/day\$\{q \? `\?\$\{q\}` : ""\}`\}/.test(day) && /webPath="\/health"/.test(day), "Open in browser must open the same page on the website");
  ok(/onClick=\{\(\) => ctx\.go\("machine", \{ key: k \}\)\}/.test(day), "a machine's name must open its page in the app");
});

// ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3)
tc("TC-FLEETAPP-0040", "Support is a tab of the Fleet page read through the app's backend; every change (Save, the trading switch, "
  + "Restart, Update, Roll back) goes through the code prompt, the code is sent once with that request and kept nowhere; tokens, "
  + "Telegram, change-by-path and Kill stay on the website", () => {
  ok(/\["support", "Support"\]/.test(kit) && /support: SupportView, screener: ScreenerView \}\[v\]/.test(shell), "no Support tab / ?v=support");
  ok(/useFleetData\("view\/support", IDLE_MS, ctx\.onSignedOut\)/.test(sup) && /api\(`view\/support\?\$\{q\}\$\{opened \? "&opened=1" : ""\}`\)/.test(sup),
    "Support must read view/support (the page's first read says opened)");
  const posts = [...sup.matchAll(/api\(`([^`]+)`, \{ method: "POST"/g)].map((m) => m[1]);
  ok(posts.join() === "support/${action}" && /runner\("ask", /.test(sup) && /runner\("save", /.test(sup), `Support posts ${posts}`);
  ok(/export const CODE_KINDS = \["set", "restart", "update", "rollback"\];/.test(sup)
     && /if \(!CODE_KINDS\.includes\(body\.kind\)\) \{ run\(""\); return; \}\s*setPrompt\(/.test(sup),
    "a change must go through the code prompt; only reads go straight");
  ok(/run: runner\("save", /.test(sup) && !/runner\("save"[^)]*\)\(""\)/.test(sup), "Save must go through the code prompt");
  ok(!/openExternal|window\.open|fetch\(|innerHTML|localStorage|sessionStorage|document\.cookie|console\./.test(sup),
    "FleetSupport.jsx must not open the website, fetch, write HTML, keep or log anything itself");
  ok(/autoComplete="one-time-code"/.test(sup) && /const \[code, setCode\] = useState\(""\)/.test(sup) && (sup.match(/setCode\(/g) || []).length === 2,
    "the code lives only in the prompt's own field");
  ok(!/kind: "kill"|exitall|support\/token|tglink|new_token|action: "revoke"/.test(sup.replace(/^ \*.*$/gm, "")), "Kill, tokens and Telegram stay on the website");
});

tc("TC-FLEETAPP-0028", "The analytics read as on the website: percentages, ratios, hold times, chart dates and unsigned rupees (day_analytics / pages, run here)", () => {
  const f = new Function(`${fn("fixed")}; ${fn("pct")}; ${fn("ratio")}; ${fn("hold")}; ${fn("shortDay").replace("MON[", "M_[")};
    const M_ = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]; ${fn("inr")};
    return { pct, ratio, hold, shortDay, inr };`)();
  const pcts = [], ratios = [], secs = [], days = [], rupees = [];
  for (let n = 1; n <= 160; n++) for (let w = 0; w <= n; w++) pcts.push(w / n * 100);
  pcts.push(12.25, 0.05, 99.95, 100, 0, 37.5, 62.5);
  for (let i = -400; i <= 400; i++) ratios.push(i / 7, i / 8, i * 0.0125, i / 3000);
  ratios.push(-0.001, -0.004, 0.005, 1.005, 2.675, 0);
  for (let s = 0; s <= 200000; s += 97) secs.push(s, s + 0.5);
  secs.push(30, 90, 3570, 3600, 86370, 86400, 89970, 150);
  for (let i = 0; i < 400; i++) days.push(new Date(Date.UTC(2025, 0, 1) + i * 86400000 * 1.9).toISOString().slice(0, 10));
  for (let i = -3000; i <= 3000; i++) rupees.push(i * 13.5, i * 0.25, i * 1111.5);
  const monitor = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "monitor_server");
  const py = spawnSync("python3", ["-I", "-B", "-c",
    "import sys, json; sys.path.insert(0, '.'); import app_fleet as A, day_analytics as D, pages; from datetime import datetime; "
    + "d = json.load(sys.stdin); print(json.dumps({"
    + "'pct': [[A._r(v, 1), D._pct(v)] for v in d['p']], 'ratio': [[A._r(v, 2), D._x(v)] for v in d['r']], "
    + "'hold': [[A._mins(v), D._hold(v)] for v in d['s']], "
    + "'day': [datetime.strptime(x, '%Y-%m-%d').strftime('%d %b %y') for x in d['d']], "
    + "'inr': [pages.inr(v, False) for v in d['m']], 'none': [D._pct(None), D._x(None), D._hold(None)]}))"],
    { cwd: monitor, input: JSON.stringify({ p: pcts, r: ratios, s: secs, d: days, m: rupees }), encoding: "utf8" });
  ok(py.status === 0, `could not run the website's helpers: ${(py.stderr || py.error || "").toString().slice(0, 300)}`);
  const site = JSON.parse(py.stdout);
  const diffs = [
    ...site.pct.map(([sent, want], i) => ["pct", pcts[i], want, f.pct(sent)]),
    ...site.ratio.map(([sent, want], i) => ["ratio", ratios[i], want, f.ratio(sent)]),
    ...site.hold.map(([sent, want], i) => ["hold", secs[i], want, f.hold(sent)]),
    ...site.day.map((want, i) => ["day", days[i], want, f.shortDay(days[i])]),
    ...site.inr.map((want, i) => ["inr unsigned", rupees[i], want, f.inr(rupees[i], false)]),
  ].filter(([, , a, b]) => a !== b);
  ok(diffs.length === 0, `${diffs.length} differ from the website, e.g. ${JSON.stringify(diffs.slice(0, 4))}`);
  ok(site.none.join("|") === [f.pct(null), f.ratio(null), f.hold(null)].join("|"), `missing values: ${site.none}`);
});

// ── FLEET_HERO_20261218 ── (TD-294)
tc("TC-FLEETAPP-0048", "The dashboard's new top keeps the page's rules: it is drawn by the Dashboard's own chart and tickers, makes no call of "
  + "its own (the index line comes through the Dashboard's hook, from the app's backend), names no outside address, writes no HTML, and "
  + "keeps only the chart's two choices in the browser, never the sign-in; the five boxes are gone", () => {
  const code = heroSrc.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
  ok(/<FleetHero d=\{d\} isMobile=\{isMobile\} go=\{go\} onlineSub=\{onlineSub\} \/>/.test(shell) && !/<Kpi\b/.test(shell), "Fleet.jsx does not draw FleetHero in place of the boxes");
  ok(/import CalmChart from "\.\.\/components\/calm\/CalmChart";/.test(code) && /import \{ IndexChips, INDEX_COLOR \} from "\.\.\/components\/calm\/CalmHero";/.test(code)
     && /import \{ useIndexPaths \} from "\.\.\/components\/calm\/useIndexPaths";/.test(code), "the top does not use the Dashboard's chart, tickers and index hook");
  ok(!/fetch\(|getApiBase|XMLHttpRequest|WebSocket/.test(code), "the top calls a backend by itself");
  ok(!/https?:\/\/|sslip|139\.59/.test(code), "the top names an outside address");
  ok(!/dangerouslySetInnerHTML|innerHTML/.test(code), "the top writes HTML");
  const keys = [...code.matchAll(/"(scalp\.[^"]+)"/g)].map((m) => m[1]).sort();
  ok(keys.join("|") === "scalp.fleet.chartMachines|scalp.fleet.indexOverlay" && !/sessionStorage|document\.cookie|\btoken\b/i.test(code),
    `the top keeps something else in the browser: ${keys}`);
  ok(/const canPick = machines\.length > 1;/.test(code) && /useState\(\(\) => stored\(MACHINES_KEY, \[\]\)\)/.test(code), "machines are on the chart without being picked");
});

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
