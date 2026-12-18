#!/usr/bin/env python3
# apply_fleet_hero.py — fence FLEET_HERO_20261218 (TD-294)
# 18 Dec 2026, asked by Anbu. The top of the Fleet dashboard inside the app becomes the app Dashboard's own hero, for
# the fleet: the fleet MTM as the one big number; Closed / Open / From high under it; the NIFTY / BANKNIFTY tickers; and
# the day's chart (the Dashboard's CalmChart) with the fleet's line, all machines added up, and the picked index dashed
# on the right-hand % scale. The four other figures (Booked after charges, Open legs, Machines online, Alerts to
# acknowledge) move into one strip under it; the five boxes are gone.
# Machines on the chart: with two or more machines a chip per machine sits above the chart. Picking one or several adds
# each machine's own line (named at its end, listed in the hover box). None is picked at first; the pick is remembered
# on that computer. With one machine its line is the fleet's, so no chips show.
#
# App (frontend, ships with the next app release):
#   new   frontend/src/pages/FleetHero.jsx
#   edit  frontend/src/pages/Fleet.jsx                    draws FleetHero in place of the boxes
#   edit  frontend/src/components/calm/CalmHero.jsx       IndexChips exported (one word; the Dashboard is unchanged)
#   edit  frontend/src/components/calm/CalmChart.jsx      optional labelColor for a second line's end label (the
#                                                         Dashboard passes none, so it draws as before)
# Fleet Monitor (portal, goes live with ./monitor_server/deploy-monitor.command):
#   edit  monitor_server/app_fleet.py                     totals.realised / totals.unrealised for Closed / Open, sent only
#                                                         when the two add up to the fleet MTM
# Either order works: an app with this change on a portal without it leaves Closed / Open out and draws the rest; a
# portal with it and an older app just sends two figures nobody reads.
# Not in this script: the website's own top (monitor_server/pages.py) stays as it is. It has no index prices today.
# Tests: monitor_server/test_app_fleet.py TC-MONSRV-0182; frontend/scripts/test_fleet_views.mjs TC-FLEETAPP-0045…0047;
#        frontend/scripts/test_fleet_page.mjs TC-FLEETAPP-0048 (and 0018 now reads the alerts link from FleetHero.jsx).
# Run: python3 apply_fleet_hero.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_HERO_20261218"
PARENTS = {'frontend/scripts/test_fleet_page.mjs': 'FLEET_APP_SUPPORT_20261216',
 'frontend/scripts/test_fleet_views.mjs': 'FLEET_APP_SUPPORT_20261216',
 'frontend/src/components/calm/CalmChart.jsx': 'END_LABELS_20261117',
 'frontend/src/components/calm/CalmHero.jsx': 'DASH_TIDY_20261126',
 'frontend/src/pages/Fleet.jsx': 'FLEET_APP_SUPPORT_20261216',
 'monitor_server/app_fleet.py': 'KITE_ATTN_HOURS_20261218',
 'monitor_server/test_app_fleet.py': 'KITE_ATTN_HOURS_20261218'}
EDITS = {'frontend/scripts/test_fleet_page.mjs': [('// fresh code kept nowhere). The pages drawn and clicked through: scripts/test_fleet_views.mjs (0035…0039).\n'
                                           '// The Fleet page inside the app: admin licences only (route, nav, phone tab, shortcut), it talks only to the '
                                           "app's own\n",
                                           '// fresh code kept nowhere). The pages drawn and clicked through: scripts/test_fleet_views.mjs (0035…0039).\n'
                                           "// FLEET_HERO_20261218 — TD-294: TC-FLEETAPP-0048 (the dashboard's top, pages/FleetHero.jsx: the Dashboard's chart "
                                           'and tickers,\n'
                                           "// no call of its own, only the chart's two choices kept in the browser). Drawn and clicked: "
                                           'scripts/test_fleet_views.mjs (0045…0047).\n'
                                           '// The Fleet page inside the app: admin licences only (route, nav, phone tab, shortcut), it talks only to the '
                                           "app's own\n"),
                                          ('const page = [shell, views, kit, day, sup].join("\\n");\nconst fn = (name) => {\n',
                                           'const page = [shell, views, kit, day, sup].join("\\n");\n'
                                           'const heroSrc = read("pages/FleetHero.jsx");   // ── FLEET_HERO_20261218 ── (TD-294) the dashboard\'s top\n'
                                           'const fn = (name) => {\n'),
                                          ('  ok(/onClick=\\{\\(\\) => go\\("timeline"\\)\\}>Timeline →/.test(shell) && /onClick=\\{\\(\\) => go\\("alerts", '
                                           '\\{ unacked: "1", days: "7" \\}\\)\\} \\/>/.test(shell),\n',
                                           '  ok(/onClick=\\{\\(\\) => go\\("timeline"\\)\\}>Timeline →/.test(shell) && /onClick=\\{\\(\\) => go\\("alerts", '
                                           '\\{ unacked: "1", days: "7" \\}\\)\\} \\/>/.test(heroSrc),   // ── FLEET_HERO_20261218 ── the count sits in the '
                                           "top's strip now\n"),
                                          ('\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n',
                                           '\n'
                                           '// ── FLEET_HERO_20261218 ── (TD-294)\n'
                                           'tc("TC-FLEETAPP-0048", "The dashboard\'s new top keeps the page\'s rules: it is drawn by the Dashboard\'s own '
                                           'chart and tickers, makes no call of "\n'
                                           '  + "its own (the index line comes through the Dashboard\'s hook, from the app\'s backend), names no outside '
                                           'address, writes no HTML, and "\n'
                                           '  + "keeps only the chart\'s two choices in the browser, never the sign-in; the five boxes are gone", () => {\n'
                                           '  const code = heroSrc.replace(/\\/\\*[\\s\\S]*?\\*\\//g, "").replace(/^\\s*\\/\\/.*$/gm, "");\n'
                                           '  ok(/<FleetHero d=\\{d\\} isMobile=\\{isMobile\\} go=\\{go\\} onlineSub=\\{onlineSub\\} \\/>/.test(shell) && '
                                           '!/<Kpi\\b/.test(shell), "Fleet.jsx does not draw FleetHero in place of the boxes");\n'
                                           '  ok(/import CalmChart from "\\.\\.\\/components\\/calm\\/CalmChart";/.test(code) && /import \\{ IndexChips, '
                                           'INDEX_COLOR \\} from "\\.\\.\\/components\\/calm\\/CalmHero";/.test(code)\n'
                                           '     && /import \\{ useIndexPaths \\} from "\\.\\.\\/components\\/calm\\/useIndexPaths";/.test(code), "the top '
                                           'does not use the Dashboard\'s chart, tickers and index hook");\n'
                                           '  ok(!/fetch\\(|getApiBase|XMLHttpRequest|WebSocket/.test(code), "the top calls a backend by itself");\n'
                                           '  ok(!/https?:\\/\\/|sslip|139\\.59/.test(code), "the top names an outside address");\n'
                                           '  ok(!/dangerouslySetInnerHTML|innerHTML/.test(code), "the top writes HTML");\n'
                                           '  const keys = [...code.matchAll(/"(scalp\\.[^"]+)"/g)].map((m) => m[1]).sort();\n'
                                           '  ok(keys.join("|") === "scalp.fleet.chartMachines|scalp.fleet.indexOverlay" && '
                                           '!/sessionStorage|document\\.cookie|\\btoken\\b/i.test(code),\n'
                                           '    `the top keeps something else in the browser: ${keys}`);\n'
                                           '  ok(/const canPick = machines\\.length > 1;/.test(code) && /useState\\(\\(\\) => stored\\(MACHINES_KEY, '
                                           '\\[\\]\\)\\)/.test(code), "machines are on the chart without being picked");\n'
                                           '});\n'
                                           '\n'
                                           'console.log(`\\n${pass} passed, ${fail} failed`);\n')],
 'frontend/scripts/test_fleet_views.mjs': [("// the Fleet Monitor's own functions answer (app_fleet.support / support_home) and read against "
                                            'pages._support_result.\n'
                                            '//   node frontend/scripts/test_fleet_views.mjs\n',
                                            "// the Fleet Monitor's own functions answer (app_fleet.support / support_home) and read against "
                                            'pages._support_result.\n'
                                            "// ── FLEET_HERO_20261218 ── (TD-294) TC-FLEETAPP-0045…0047: the dashboard's top (pages/FleetHero.jsx): the big "
                                            'fleet MTM with\n'
                                            '// Closed / Open / From high, the four figures in a strip, machines added to the chart on request, the index '
                                            'tickers.\n'
                                            '//   node frontend/scripts/test_fleet_views.mjs\n'),
                                           ('}\nconst OPENED = [];\n',
                                            '}\n'
                                            'Object.defineProperty(globalThis, "localStorage", { value: W.localStorage, configurable: true });   // ── '
                                            "FLEET_HERO_20261218 ── the chart's picks\n"
                                            'const OPENED = [];\n'),
                                           ('  return { status: 200, json: async () => body };\n',
                                            "  return { ok: true, status: 200, json: async () => body };   // ── FLEET_HERO_20261218 ── ok: the Dashboard's "
                                            'index hook reads it\n'),
                                           ('\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n',
                                            '\n'
                                            "// ── FLEET_HERO_20261218 ── (TD-294) the dashboard's top: pages/FleetHero.jsx "
                                            '──────────────────────────────────────────\n'
                                            'const IDX = "/api/fleet/indices";\n'
                                            'const idxAnswer = { ok: true, indices: {\n'
                                            '  NIFTY: { ltp: 25744.5, prev_close: 25660, path: [[600, 25600], [601, 25650], [602, 25744.5]] },\n'
                                            '  BANKNIFTY: { ltp: 63816.1, prev_close: 63581, path: [[600, 63500], [601, 63700], [602, 63816.1]] } } };\n'
                                            'const heroMachine = (key, label, series, mtm) => ({ key, label, status: "ok", status_text: "online", version: '
                                            '"12.0.94", updated_at: NOW,\n'
                                            '  kite: { state: "ok" }, unacked: 0, has_numbers: mtm !== null, mtm, booked: mtm, open_legs: 0, series, '
                                            'strategies: [], problem: false });\n'
                                            'const heroData = (totals, ms, fleet) => wrap({ user: { username: "anbu", role: "admin" }, now: NOW,\n'
                                            '  totals: { booked: -16421.5, open_legs: 10, risk_to_stops: 6458, online: ms.length, machines: ms.length, '
                                            'not_reporting: [], unacked: 0,\n'
                                            '    oldest_unacked: null, ...totals }, fleet_series: fleet, attention: [], attention_more: 0, machines: ms, '
                                            'strategies: [], feed: [] });\n'
                                            'const threeMachines = [\n'
                                            '  heroMachine("K/1 ?", "Ravi <b>", [[600, 500], [601, 1500], [602, -2000]], -2000),\n'
                                            '  heroMachine("K-2", "Anbu", [[600, 500.5], [601, 999], [602, -2791.5]], -2791.5),\n'
                                            '  heroMachine("K-3", "Idle", [], null)];\n'
                                            'const fleetLine = [[600, 1000.5], [601, 2499], [602, -4791.5]];\n'
                                            'const hero = (el) => el.querySelector(\'[data-testid="fleet-hero"]\');\n'
                                            'const part = (el, id) => { const p = el.querySelector(`[data-testid="fleet-hero-split"] [data-part="${id}"]`); '
                                            'return p ? norm(p.textContent) : null; };\n'
                                            '\n'
                                            'await tc("TC-FLEETAPP-0045", "The dashboard\'s top is the app Dashboard\'s hero for the fleet: the fleet MTM as '
                                            'the big number, then Closed / Open "\n'
                                            '  + "/ From high (today\'s high taken from the fleet\'s line), rupees rounded as the website (a .50 to the even '
                                            'rupee); the four other "\n'
                                            '  + "figures sit in a strip under it; a portal that does not send closed / open yet leaves those two out and the '
                                            'rest still shows", async () => {\n'
                                            '  localStorage.clear();\n'
                                            '  ROUTES = { data: heroData({ mtm: -4791.5, realised: 6090.5, unrealised: -10882 }, threeMachines, fleetLine), '
                                            '[IDX]: idxAnswer };\n'
                                            '  const p = fresh("/fleet");\n'
                                            '  await until(() => hero(p.el), "the top section");\n'
                                            '  const fig = p.el.querySelector(\'[data-testid="fleet-hero-figure"]\').textContent;\n'
                                            '  ok(fig === "−₹4,792", `big number ${fig}`);\n'
                                            '  ok(hero(p.el).textContent.includes("Fleet MTM today · all 3 machines"), "the label does not say how many '
                                            'machines");\n'
                                            '  ok(part(p.el, "closed") === "Closed▲₹6,090" && part(p.el, "open") === "Open▼₹10,882" && part(p.el, "high") === '
                                            '"From high▼₹7,290",\n'
                                            '    `split ${part(p.el, "closed")} | ${part(p.el, "open")} | ${part(p.el, "high")}`);\n'
                                            '  const strip = norm(p.el.querySelector(\'[data-testid="fleet-hero-strip"]\').textContent);\n'
                                            '  ok(strip === "Booked after charges−₹16,422closed tradesOpen legs10risk to stops +₹6,458Machines online3 / 3all '
                                            'reportingAlerts to acknowledge0none",\n'
                                            '    `strip ${strip}`);\n'
                                            '  ok(!p.el.textContent.includes("Fleet MTM today · LIVE"), "the old boxes are still drawn");\n'
                                            '  ok(p.el.querySelector(\'[data-testid="calm-chart"] path[data-line="fleet"]\'), "the fleet\'s line is not on the '
                                            'chart");\n'
                                            '  p.unmount();\n'
                                            '  // an older portal: no realised / unrealised in the totals; and a fleet at its high\n'
                                            '  ROUTES = { data: heroData({ mtm: 2499 }, threeMachines.slice(0, 1), [[600, 1000.5], [601, 2499]]), [IDX]: '
                                            'idxAnswer };\n'
                                            '  const q = fresh("/fleet");\n'
                                            '  await until(() => hero(q.el), "the top section");\n'
                                            '  ok(part(q.el, "closed") === null && part(q.el, "open") === null && part(q.el, "high") === "At today\'s high",\n'
                                            '    `older portal: ${part(q.el, "closed")} | ${part(q.el, "open")} | ${part(q.el, "high")}`);\n'
                                            '  ok(hero(q.el).textContent.includes("Fleet MTM today · 1 machine"), "one machine is not named as one");\n'
                                            '  q.unmount();\n'
                                            '});\n'
                                            '\n'
                                            'await tc("TC-FLEETAPP-0046", "Machines on the chart: with two or more machines there is a chip per machine, none '
                                            'picked at first (the chart "\n'
                                            '  + "shows the fleet\'s line only); picking one adds its own line with its name at the line\'s end (plain text), '
                                            'picking a second adds "\n'
                                            '  + "that too, picking again takes it off; the pick is remembered; a machine with no line today cannot be picked; '
                                            'with one machine "\n'
                                            '  + "there is nothing to pick", async () => {\n'
                                            '  localStorage.clear();\n'
                                            '  ROUTES = { data: heroData({ mtm: -4791.5, realised: 6090.5, unrealised: -10882 }, threeMachines, fleetLine), '
                                            '[IDX]: idxAnswer };\n'
                                            '  const p = fresh("/fleet");\n'
                                            '  await until(() => p.el.querySelector(\'[data-testid="fleet-hero-machines"]\'), "the machine chips");\n'
                                            '  const chips = () => [...p.el.querySelectorAll(\'[data-testid="fleet-hero-machines"] button\')];\n'
                                            '  const chip = (key) => chips().find((b) => b.getAttribute("data-machine") === key);\n'
                                            '  const ends = () => [...p.el.querySelectorAll("[data-chart-end-label]")].map((e) => '
                                            '`${e.getAttribute("data-chart-end-label")}=${e.textContent}`).sort();\n'
                                            '  ok(chips().map((b) => b.getAttribute("data-machine")).join("|") === "K-2|K-3|K/1 ?", `chips, by name: '
                                            '${chips().map((b) => b.getAttribute("data-machine"))}`);\n'
                                            '  ok(chips().every((b) => b.getAttribute("aria-pressed") === "false") && ends().length === 0, "a machine is on '
                                            'the chart before anyone picked it");\n'
                                            '  ok(chip("K-3").disabled && !chip("K-2").disabled, "a machine with no line today can be picked");\n'
                                            '  ok(norm(chip("K/1 ?").textContent) === "Ravi <b>−₹2,000" && !chip("K/1 ?").querySelector("b b"), `chip '
                                            '${chip("K/1 ?").textContent}`);\n'
                                            '  click(chip("K/1 ?"));\n'
                                            '  await until(() => ends().length === 2, "the machine\'s line and the fleet\'s, each named");\n'
                                            '  ok(ends().join("|") === "fleet=Fleet|m:K/1 ?=Ravi <b>" && chip("K/1 ?").getAttribute("aria-pressed") === '
                                            '"true", `after one pick: ${ends()}`);\n'
                                            '  click(chip("K-2"));\n'
                                            '  await until(() => ends().length === 3, "two machines and the fleet");\n'
                                            '  ok(localStorage.getItem("scalp.fleet.chartMachines") === JSON.stringify(["K/1 ?", "K-2"]), `kept: '
                                            '${localStorage.getItem("scalp.fleet.chartMachines")}`);\n'
                                            '  ok(p.el.querySelectorAll(\'[data-testid="calm-chart"] svg path\').length === 4, "fleet + two machines + NIFTY '
                                            'should be four lines");\n'
                                            '  p.unmount();\n'
                                            '  const q = fresh("/fleet");                                    // the pick is still there on the next visit\n'
                                            '  await until(() => q.el.querySelectorAll("[data-chart-end-label]").length === 3, "the remembered pick");\n'
                                            '  const qchip = (key) => [...q.el.querySelectorAll(\'[data-testid="fleet-hero-machines"] button\')].find((b) => '
                                            'b.getAttribute("data-machine") === key);\n'
                                            '  click(qchip("K/1 ?"));\n'
                                            '  await until(() => q.el.querySelectorAll("[data-chart-end-label]").length === 2, "one machine taken off");\n'
                                            '  click(qchip("K-2"));\n'
                                            '  await until(() => q.el.querySelectorAll("[data-chart-end-label]").length === 0, "back to the fleet\'s line '
                                            'only");\n'
                                            '  ok(localStorage.getItem("scalp.fleet.chartMachines") === "[]", `kept: '
                                            '${localStorage.getItem("scalp.fleet.chartMachines")}`);\n'
                                            '  q.unmount();\n'
                                            '  localStorage.setItem("scalp.fleet.chartMachines", JSON.stringify(["K/1 ?"]));\n'
                                            '  ROUTES = { data: heroData({ mtm: -2000 }, threeMachines.slice(0, 1), threeMachines[0].series), [IDX]: idxAnswer '
                                            '};\n'
                                            '  const one = fresh("/fleet");\n'
                                            '  await until(() => hero(one.el), "the top section");\n'
                                            '  ok(!one.el.querySelector(\'[data-testid="fleet-hero-machines"]\') && '
                                            'one.el.querySelectorAll("[data-chart-end-label]").length === 0\n'
                                            '    && one.el.querySelector(\'path[data-line="fleet"]\'), "one machine: its line is the fleet\'s, so no chips and '
                                            'one line");\n'
                                            '  one.unmount();\n'
                                            '});\n'
                                            '\n'
                                            'await tc("TC-FLEETAPP-0047", "NIFTY and BANKNIFTY on the Fleet page: the tickers (price, % from yesterday\'s '
                                            'close) come from the app\'s own "\n'
                                            '  + "backend, NIFTY is drawn dashed behind the fleet\'s line at first, a ticker adds or removes its index, the '
                                            'choice is kept apart "\n'
                                            '  + "from the Dashboard\'s; with no index prices the page still draws the fleet", async () => {\n'
                                            '  localStorage.clear();\n'
                                            '  localStorage.setItem("scalp.dashboard.indexOverlay", JSON.stringify(["BANKNIFTY"]));   // the Dashboard\'s own '
                                            'choice\n'
                                            '  ROUTES = { data: heroData({ mtm: -4791.5, realised: 6090.5, unrealised: -10882 }, threeMachines, fleetLine), '
                                            '[IDX]: idxAnswer };\n'
                                            '  const p = fresh("/fleet");\n'
                                            '  await until(() => p.el.querySelector(\'[data-testid="calm-index-chips"] [data-index="NIFTY"]\'), "the '
                                            'tickers");\n'
                                            '  ok(CALLS.some((c) => c.rel === IDX && c.method === "GET"), "the index line was not asked from the app\'s '
                                            'backend");\n'
                                            '  const tick = (k) => p.el.querySelector(`[data-testid="calm-index-chips"] [data-index="${k}"]`);\n'
                                            '  ok(norm(tick("NIFTY").textContent) === "NIFTY25,744.50+0.33%" && norm(tick("BANKNIFTY").textContent) === '
                                            '"BANKNIFTY63,816.10+0.37%",\n'
                                            '    `tickers ${tick("NIFTY").textContent} | ${tick("BANKNIFTY").textContent}`);\n'
                                            '  await until(() => p.el.querySelector(\'path[data-overlay="NIFTY"]\'), "NIFTY on the chart");\n'
                                            '  ok(!p.el.querySelector(\'path[data-overlay="BANKNIFTY"]\') && tick("NIFTY").getAttribute("aria-pressed") === '
                                            '"true", "BANKNIFTY drawn before it was picked");\n'
                                            '  click(tick("BANKNIFTY"));\n'
                                            '  await until(() => p.el.querySelector(\'path[data-overlay="BANKNIFTY"]\'), "BANKNIFTY on the chart");\n'
                                            '  click(tick("NIFTY"));\n'
                                            '  await until(() => !p.el.querySelector(\'path[data-overlay="NIFTY"]\'), "NIFTY off the chart");\n'
                                            '  ok(localStorage.getItem("scalp.fleet.indexOverlay") === JSON.stringify(["BANKNIFTY"])\n'
                                            '    && localStorage.getItem("scalp.dashboard.indexOverlay") === JSON.stringify(["BANKNIFTY"]), "the two pages '
                                            'share one choice");\n'
                                            '  p.unmount();\n'
                                            '  localStorage.clear();\n'
                                            '  ROUTES = { data: heroData({ mtm: -4791.5 }, threeMachines, fleetLine), [IDX]: { ok: false } };\n'
                                            '  const q = fresh("/fleet");\n'
                                            '  await until(() => q.el.querySelector(\'path[data-line="fleet"]\'), "the fleet\'s line");\n'
                                            '  await sleep(60);\n'
                                            '  ok(!q.el.querySelector(\'[data-testid="calm-index-chips"] [data-index]\') && '
                                            '!q.el.querySelector("path[data-overlay]")\n'
                                            '    && q.el.querySelector(\'[data-testid="fleet-hero-figure"]\').textContent === "−₹4,792", "no index prices '
                                            'broke the top section");\n'
                                            '  q.unmount();\n'
                                            '});\n'
                                            '\n'
                                            'console.log(`\\n${pass} passed, ${fail} failed`);\n')],
 'frontend/src/components/calm/CalmChart.jsx': [('  // lines: [{ key, label, path: [[min, v], …], color, dash, primary }]\n',
                                                 '  // lines: [{ key, label, path: [[min, v], …], color, dash, primary, labelColor }]\n'
                                                 "  // ── FLEET_HERO_20261218 ── labelColor (optional): a second line's end label in that colour instead of "
                                                 'grey\n'
                                                 '  // (the Fleet page draws several machines; the Dashboard passes none, so nothing changes there)\n'),
                                                ('                {both && <span data-chart-end-label={l.key} style={{ position: "absolute", right: compact ? '
                                                 '0 : SP.lg, top: `calc(${top}% ${lblTop})`, ...T.meta, color: l.primary ? l.color : C.muted '
                                                 '}}>{l.label}</span>}\n',
                                                 '                {both && <span data-chart-end-label={l.key} style={{ position: "absolute", right: compact ? '
                                                 '0 : SP.lg, top: `calc(${top}% ${lblTop})`, ...T.meta, color: l.primary ? l.color : (l.labelColor || C.muted) '
                                                 '}}>{l.label}</span>}\n')],
 'frontend/src/components/calm/CalmHero.jsx': [('function IndexChips({ market, on, toggle, compact, start = false, under = false }) {   // ── '
                                                'INDEX_LEFT_20261118 ── start: left-align (pre-open hero)\n',
                                                'export function IndexChips({ market, on, toggle, compact, start = false, under = false }) {   // ── '
                                                "FLEET_HERO_20261218 ── exported: the Fleet page's top uses the same tickers   // ── INDEX_LEFT_20261118 ── "
                                                'start: left-align (pre-open hero)\n')],
 'frontend/src/pages/Fleet.jsx': [(' * strategy; the live feed.\n'
                                   " * ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) and, in the app too, the website's Machine page (a card's Details),\n",
                                   ' * strategy; the live feed.\n'
                                   " * ── FLEET_HERO_20261218 ── (TD-294) the top is pages/FleetHero.jsx now: the app Dashboard's hero for the fleet (big "
                                   'MTM,\n'
                                   " * Closed / Open / From high, NIFTY / BANKNIFTY, the fleet's line with the index, machines added to the chart on\n"
                                   ' * request) and the four other figures in a strip under it. The five boxes are gone.\n'
                                   " * ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) and, in the app too, the website's Machine page (a card's Details),\n"),
                                  ('import { inr, hm, hms, ago, api, useFleetData, box, small, mono, linkBtn, tag, h4, Spark, Kpi, KiteTag, STATUS_COLOR,\n',
                                   'import { inr, hm, hms, ago, api, useFleetData, box, small, mono, linkBtn, tag, h4, Spark, KiteTag, STATUS_COLOR,\n'),
                                  ('import { SupportView } from "./FleetSupport";     // ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3)\n\n',
                                   'import { SupportView } from "./FleetSupport";     // ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3)\n'
                                   'import FleetHero from "./FleetHero";              // ── FLEET_HERO_20261218 ── (TD-294) the dashboard\'s top\n'
                                   '\n'),
                                  ('      <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(6, minmax(0, '
                                   '1fr))" }}>\n'
                                   '        <Kpi wide label="Fleet MTM today · LIVE" value={inr(t.mtm)} valueColor={pnlColor(t.mtm)} sub="realised + open, '
                                   'before charges">\n'
                                   '          {!isMobile && <Spark points={d.fleet_series} width={170} height={46} />}\n'
                                   '        </Kpi>\n'
                                   '        <Kpi label="Booked after charges" value={inr(t.booked)} valueColor={pnlColor(t.booked)} sub="closed trades" />\n'
                                   '        <Kpi label="Open legs" value={String(t.open_legs ?? 0)}\n'
                                   '          sub={t.risk_to_stops !== null && t.risk_to_stops !== undefined ? `risk to stops ${inr(t.risk_to_stops)}` : '
                                   '"across the fleet"} />\n'
                                   '        <Kpi label="Machines online" value={`${t.online ?? 0} / ${t.machines ?? 0}`} sub={onlineSub}\n'
                                   '          valueColor={t.online < t.machines ? colors.warning : undefined} />\n'
                                   '        <Kpi label="Alerts to acknowledge" value={String(t.unacked ?? 0)} valueColor={t.unacked ? colors.danger : '
                                   'undefined}\n'
                                   '          sub={t.oldest_unacked ? `oldest ${hm(t.oldest_unacked)}` : "none"}\n'
                                   '          onClick={() => go("alerts", { unacked: "1", days: "7" })} />\n'
                                   '      </div>\n',
                                   '      <FleetHero d={d} isMobile={isMobile} go={go} onlineSub={onlineSub} />   {/* ── FLEET_HERO_20261218 ── (TD-294) '
                                   '*/}\n')],
 'monitor_server/app_fleet.py': [('Plain values only: no HTML; the app escapes every text it shows.\n\n',
                                  'Plain values only: no HTML; the app escapes every text it shows.\n'
                                  "── FLEET_HERO_20261218 ── (TD-294) totals.realised / totals.unrealised: the fleet's closed and open P&L, for the\n"
                                  '"Closed / Open" line under the app\'s big number. Sent only when the two add up to totals.mtm (every machine sent\n'
                                  'both); otherwise None, and the app leaves that line out rather than show parts that do not make the whole.\n'
                                  '\n'),
                                 ('    total_mtm = total_booked = total_risk = 0.0\n    total_open = online = n_old = 0\n',
                                  '    total_mtm = total_booked = total_risk = 0.0\n'
                                  '    total_real = total_unreal = 0.0   # ── FLEET_HERO_20261218 ──\n'
                                  '    total_open = online = n_old = 0\n'),
                                 ('        total_booked += pages.booked_net(tot) or 0.0 if tot else 0.0\n'
                                  '        total_open += int(tot.get("open_legs") or 0)\n',
                                  '        total_booked += pages.booked_net(tot) or 0.0 if tot else 0.0\n'
                                  '        total_real += _num(tot.get("realised")) or 0.0       # ── FLEET_HERO_20261218 ──\n'
                                  '        total_unreal += _num(tot.get("unrealised")) or 0.0\n'
                                  '        total_open += int(tot.get("open_legs") or 0)\n'),
                                 ('                 for r in feed]\n    return {\n',
                                  '                 for r in feed]\n'
                                  '    split_ok = abs(total_real + total_unreal - total_mtm) < 0.01   # ── FLEET_HERO_20261218 ── the parts make the whole\n'
                                  '    return {\n'),
                                 ('            "risk_to_stops": _num(total_risk) if risk_known and total_open else None,\n'
                                  '            "online": online, "machines": len(devs), "out_of_date": n_old, "not_reporting": offline_names,\n',
                                  '            "risk_to_stops": _num(total_risk) if risk_known and total_open else None,\n'
                                  '            "realised": _num(total_real) if split_ok else None,       # ── FLEET_HERO_20261218 ── closed / open,\n'
                                  '            "unrealised": _num(total_unreal) if split_ok else None,   # unrounded as the rest (DEF-192)\n'
                                  '            "online": online, "machines": len(devs), "out_of_date": n_old, "not_reporting": offline_names,\n')],
 'monitor_server/test_app_fleet.py': [('      (f2["fleet_series"],))\n\n',
                                       '      (f2["fleet_series"],))\n'
                                       '\n'
                                       "# ── FLEET_HERO_20261218 ── (TD-294) closed / open for the app's big number\n"
                                       'check("TC-MONSRV-0182 the fleet\'s closed and open P&L go to the app when they add up to the fleet MTM "\n'
                                       '      "(closed +600 and open +500 make +1,100; a machine that sends no open figure and has no open legs counts as 0); '
                                       '"\n'
                                       '      "when a machine sends only its MTM they are left out (None), never a pair that does not make the whole",\n'
                                       '      (t["realised"], t["unrealised"]) == (600, 500) and t["realised"] + t["unrealised"] == t["mtm"]\n'
                                       '      and f2["totals"]["mtm"] == 1200 and f2["totals"]["realised"] is None and f2["totals"]["unrealised"] is None,\n'
                                       '      (t, f2["totals"]))\n'
                                       '\n')]}
NEW = {'frontend/src/pages/FleetHero.jsx': '/* frontend/src/pages/FleetHero.jsx — ── FLEET_HERO_20261218 ── (TD-294)\n'
                                     ' *\n'
                                     " * The top of the Fleet dashboard, laid out as the app's own Dashboard hero (components/calm/CalmHero.jsx): the fleet's\n"
                                     " * MTM as the one big number, Closed / Open / From high under it, the NIFTY / BANKNIFTY tickers, and the day's chart\n"
                                     " * (components/calm/CalmChart.jsx, the Dashboard's own): the fleet's line, all machines added up, with the picked index\n"
                                     ' * dashed on the right-hand % scale. Under it, as one strip, the four figures the boxes used to show.\n'
                                     ' *\n'
                                     ' * Machines on the chart: with two or more machines a chip per machine sits above the chart. Picking one (or several)\n'
                                     " * adds that machine's own line, its name at the line's end and its figure in the hover box. None is picked at first;\n"
                                     " * the pick is remembered on this computer. With one machine its line IS the fleet's, so there is nothing to pick.\n"
                                     ' *\n'
                                     " * Data: the answer the dashboard already loads (/api/fleet-view/data: totals, fleet_series, each machine's series)\n"
                                     " * plus the app's own index line (useIndexPaths → /api/fleet/indices on the app's backend, as on the Dashboard).\n"
                                     ' * Nothing here calls the Fleet Monitor itself. Closed / Open need totals.realised / totals.unrealised\n'
                                     ' * (monitor_server/app_fleet.py, same fence); a portal that does not send them yet leaves those two out and the rest\n'
                                     ' * still draws. Rupees round as the website does (fleetKit.inr). Machine names are shown as plain text.\n'
                                     ' */\n'
                                     'import { useState } from "react";\n'
                                     'import { C, T, SP, tone, inSession } from "../components/calm/calm";\n'
                                     'import CalmChart from "../components/calm/CalmChart";\n'
                                     'import { IndexChips, INDEX_COLOR } from "../components/calm/CalmHero";\n'
                                     'import { useIndexPaths } from "../components/calm/useIndexPaths";\n'
                                     'import { nowMinIst } from "../components/fleet/fleetFormat";\n'
                                     'import { colors } from "../tokens";\n'
                                     'import { inr, hm, mono } from "./fleetKit";\n'
                                     '\n'
                                     'const OVERLAY_KEY = "scalp.fleet.indexOverlay";     // which index is drawn (the Dashboard keeps its own choice)\n'
                                     'const MACHINES_KEY = "scalp.fleet.chartMachines";   // which machines\' lines are drawn\n'
                                     '/* five line colours that are none of profit, loss, NIFTY blue or BANKNIFTY amber; a sixth machine starts again */\n'
                                     'export const MACHINE_COLORS = ["#9B8AFB", "#2DD4BF", "#FB923C", "#94A3B8", "#F472B6"];\n'
                                     '\n'
                                     'function stored(key, fallback) {\n'
                                     '  try {\n'
                                     '    const v = JSON.parse(localStorage.getItem(key) || "null");\n'
                                     '    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : fallback;\n'
                                     '  } catch { return fallback; }\n'
                                     '}\n'
                                     'function keep(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch {} }\n'
                                     '\n'
                                     'const numOrNull = (v) => (v === null || v === undefined || !Number.isFinite(Number(v)) ? null : Number(v));\n'
                                     'const rupees = (v) => inr(Math.abs(v), false);   // "₹14,890": the arrow beside it says which way\n'
                                     '\n'
                                     "/* today's high of the fleet line (the number now counts too: it can be newer than the line's last minute) */\n"
                                     'export function fleetPeak(series, mtm) {\n'
                                     '  const vals = (series || []).map((p) => Number(p[1])).filter(Number.isFinite);\n'
                                     '  if (!vals.length) return null;\n'
                                     '  return Math.max(...vals, numOrNull(mtm) ?? -Infinity);\n'
                                     '}\n'
                                     '\n'
                                     "/* Closed ▼ ₹14,890 │ Open ▲ ₹9,664 │ From high ▼ ₹7,570 — the Dashboard's line (CalmHero HeroSplit), fleet figures */\n"
                                     'function Split({ realised, unrealised, mtm, peak, compact }) {\n'
                                     '  const size = compact ? 15 : 17;\n'
                                     '  const lab = { fontSize: Math.round(size * 0.55), letterSpacing: "0.14em", textTransform: "uppercase", color: C.muted, '
                                     'fontWeight: 600 };\n'
                                     '  const parts = [];\n'
                                     '  const r = numOrNull(realised), u = numOrNull(unrealised);\n'
                                     '  if (r !== null && Math.round(r)) parts.push({ id: "closed", k: "Closed", up: r > 0, v: rupees(r), title: `Closed '
                                     'trades ${r > 0 ? "made" : "lost"} ${rupees(r)}, before charges` });\n'
                                     '  if (u !== null && Math.round(u)) parts.push({ id: "open", k: "Open", up: u > 0, v: rupees(u), title: `Open positions '
                                     'are ${u > 0 ? "up" : "down"} ${rupees(u)}` });\n'
                                     '  if (peak !== null && numOrNull(mtm) !== null) {\n'
                                     '    const off = peak - Number(mtm);\n'
                                     '    parts.push(off > 0.5 ? { id: "high", k: "From high", grey: true, v: rupees(off), title: `${rupees(off)} below '
                                     "today's high` }\n"
                                     '      : { id: "high", k: "At today\'s high", grey: true, v: null, title: "At today\'s high" });\n'
                                     '  }\n'
                                     '  if (!parts.length) return null;\n'
                                     '  return (\n'
                                     "    // every part carries a left divider; the row is pulled left by one divider's width and the outer box clips it,\n"
                                     '    // so the part that starts a line (the first, or one after a wrap) shows none\n'
                                     '    <div style={{ overflow: "hidden" }}>\n'
                                     '      <div data-testid="fleet-hero-split" style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", rowGap: '
                                     'SP.xs,\n'
                                     '        marginLeft: -(2 * SP.md - 3), fontSize: size, lineHeight: `${size + 8}px` }}>\n'
                                     '        {parts.map((p) => {\n'
                                     '          const col = p.grey ? C.muted : p.up ? C.up : C.down;\n'
                                     '          return (\n'
                                     '            <span key={p.id} data-part={p.id} title={p.title} style={{ display: "inline-flex", alignItems: "baseline", '
                                     'gap: 5, whiteSpace: "nowrap",\n'
                                     '              marginLeft: SP.md - 2, paddingLeft: SP.md - 2, borderLeft: `1px solid ${C.line}` }}>\n'
                                     '              <span style={lab}>{p.k}</span>\n'
                                     '              {p.v !== null && <span aria-hidden="true" style={{ fontSize: Math.round(size * 0.75), color: col '
                                     '}}>{p.grey || !p.up ? "▼" : "▲"}</span>}\n'
                                     '              {p.v !== null && <b style={{ fontWeight: 700, ...T.num, color: p.grey ? C.sub : col }}>{p.v}</b>}\n'
                                     '            </span>\n'
                                     '          );\n'
                                     '        })}\n'
                                     '      </div>\n'
                                     '    </div>\n'
                                     '  );\n'
                                     '}\n'
                                     '\n'
                                     '/* one chip per machine: its line colour, name and MTM; pressed = its line is on the chart */\n'
                                     'function MachineChips({ machines, picked, toggle, compact }) {\n'
                                     '  return (\n'
                                     '    <div role="group" aria-label="Show a machine\'s own line on the chart" data-testid="fleet-hero-machines"\n'
                                     '      style={{ display: "flex", gap: SP.sm, flexWrap: "wrap", alignItems: "center", justifyContent: compact ? '
                                     '"flex-start" : "flex-end", minWidth: 0 }}>\n'
                                     '      <span style={{ ...T.meta, color: C.muted }}>Add a machine</span>\n'
                                     '      {machines.map((m) => {\n'
                                     '        const sel = picked.includes(m.key);\n'
                                     '        const none = m.series.length < 2;\n'
                                     '        return (\n'
                                     '          <button key={m.key} type="button" aria-pressed={sel} data-machine={m.key} disabled={none} onClick={() => '
                                     'toggle(m.key)}\n'
                                     "            title={none ? `${m.label} has no line yet today` : sel ? `Take ${m.label} off the chart` : `Add ${m.label}'s "
                                     'own line to the chart`}\n'
                                     '            style={{ display: "inline-flex", alignItems: "center", gap: 6, minHeight: 36, maxWidth: "100%", cursor: none '
                                     '? "default" : "pointer", font: "inherit",\n'
                                     '              ...T.meta, fontSize: 13, color: C.ink, borderRadius: 999, padding: `${SP.xs + 2}px ${SP.md + 2}px`, '
                                     'opacity: none ? 0.5 : 1,\n'
                                     '              background: sel ? C.surface : "transparent", border: `1px solid ${C.line}` }}>\n'
                                     '            <span aria-hidden="true" style={{ width: 14, flexShrink: 0, borderTop: `2px solid ${sel ? m.color : '
                                     'C.muted}` }} />\n'
                                     '            <b style={{ fontWeight: 600, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" '
                                     '}}>{m.label}</b>\n'
                                     '            {m.has_numbers && <span style={{ ...T.num, fontWeight: 600, color: tone(m.mtm), whiteSpace: "nowrap" '
                                     '}}>{inr(m.mtm)}</span>}\n'
                                     '          </button>\n'
                                     '        );\n'
                                     '      })}\n'
                                     '    </div>\n'
                                     '  );\n'
                                     '}\n'
                                     '\n'
                                     'function Stat({ label, value, sub, valueColor, onClick, first, compact }) {\n'
                                     '  const Tag = onClick ? "button" : "div";\n'
                                     '  return (\n'
                                     '    <Tag type={onClick ? "button" : undefined} onClick={onClick}\n'
                                     '      style={{ flex: compact ? "1 1 40%" : "1 1 180px", minWidth: 0, textAlign: "left", font: "inherit", color: '
                                     '"inherit", background: "transparent",\n'
                                     '        border: 0, borderLeft: first ? "1px solid transparent" : `1px solid ${C.line}`, borderRadius: 0, margin: 0,\n'
                                     '        padding: `2px ${SP.md}px 2px ${SP.lg}px`, cursor: onClick ? "pointer" : undefined }}>\n'
                                     '      <div style={{ fontSize: 11, fontWeight: 500, lineHeight: 1.3, letterSpacing: "0.5px", textTransform: "uppercase", '
                                     'color: C.muted }}>{label}</div>\n'
                                     '      <div style={{ ...mono, fontSize: 20, fontWeight: 700, marginTop: 4, whiteSpace: "nowrap", color: valueColor || '
                                     'C.ink }}>{value}</div>\n'
                                     '      {sub && <div style={{ ...T.meta, color: C.muted, marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", '
                                     'whiteSpace: "nowrap" }}>{sub}</div>}\n'
                                     '    </Tag>\n'
                                     '  );\n'
                                     '}\n'
                                     '\n'
                                     'export default function FleetHero({ d, isMobile, go, onlineSub }) {\n'
                                     '  const compact = !!isMobile;\n'
                                     '  const t = d.totals || {};\n'
                                     '  const nowMin = nowMinIst();   // the page draws again with every poll (5 s), so this keeps up\n'
                                     '  const market = useIndexPaths(nowMin, inSession(nowMin));\n'
                                     '  const [on, setOn] = useState(() => stored(OVERLAY_KEY, ["NIFTY"]));\n'
                                     '  const [picked, setPicked] = useState(() => stored(MACHINES_KEY, []));\n'
                                     '  const flip = (set, key) => (k) => set((o) => { const n = o.includes(k) ? o.filter((x) => x !== k) : [...o, k]; '
                                     'keep(key, n); return n; });\n'
                                     '  const toggleIndex = flip(setOn, OVERLAY_KEY), toggleMachine = flip(setPicked, MACHINES_KEY);\n'
                                     '\n'
                                     "  // a machine keeps its colour all day: by name, not by the dashboard's order (problem first, then MTM), which moves\n"
                                     '  const machines = [...(d.machines || [])]\n'
                                     '    .sort((a, b) => String(a.label).toLowerCase().localeCompare(String(b.label).toLowerCase()) || '
                                     'String(a.key).localeCompare(String(b.key)))\n'
                                     '    .map((m, i) => ({ ...m, series: Array.isArray(m.series) ? m.series : [], color: MACHINE_COLORS[i % '
                                     'MACHINE_COLORS.length] }));\n'
                                     '  const canPick = machines.length > 1;\n'
                                     '  const series = Array.isArray(d.fleet_series) ? d.fleet_series : [];\n'
                                     '  const mtm = numOrNull(t.mtm);\n'
                                     '  const lines = [{ key: "fleet", label: "Fleet", path: series, primary: true, color: tone(mtm ?? 0) }]\n'
                                     '    .concat(canPick ? machines.filter((m) => picked.includes(m.key) && m.series.length > 1)\n'
                                     '      .map((m) => ({ key: `m:${m.key}`, label: m.label, path: m.series, color: m.color, labelColor: m.color, primary: '
                                     'false })) : []);\n'
                                     '  const overlays = on.filter((k) => market?.[k]?.prev && (market[k].path || []).length > 1)\n'
                                     '    .map((k) => ({ key: k, label: k, color: INDEX_COLOR[k], prev: market[k].prev, path: market[k].path }));\n'
                                     '  const bigStyle = compact ? T.heroSm : { ...T.hero, fontSize: 80, lineHeight: "84px" };\n'
                                     '  const n = t.machines ?? machines.length;\n'
                                     '\n'
                                     '  return (\n'
                                     '    <div data-testid="fleet-hero" style={{ display: "flex", flexDirection: "column", gap: compact ? SP.lg : SP.xl, '
                                     'marginBottom: SP.lg }}>\n'
                                     '      <section aria-label="Fleet today" style={{ display: "flex", flexDirection: compact ? "column" : "row", flexWrap: '
                                     '"wrap", rowGap: SP.lg,\n'
                                     '        columnGap: compact ? SP.lg : SP.xxxl }}>\n'
                                     '        <div style={{ alignSelf: compact ? undefined : "flex-start", flex: compact ? "1 1 auto" : "1 1 460px", minWidth: '
                                     'compact ? 0 : 300,\n'
                                     '          maxWidth: compact ? undefined : 620, display: "flex", flexDirection: "column", gap: compact ? SP.md : SP.lg '
                                     '}}>\n'
                                     '          <div>\n'
                                     '            <div style={{ display: "flex", alignItems: "center", gap: SP.sm, ...T.meta, color: C.muted }}>\n'
                                     '              <span style={{ ...T.meta, fontWeight: 600, letterSpacing: "0.06em", color: C.ink, border: `1px solid '
                                     '${C.ink}`, borderRadius: 4, padding: `0 ${SP.xs}px` }}>LIVE</span>\n'
                                     '              <span title="realised + open, before charges">Fleet MTM today · {n === 1 ? "1 machine" : `all ${n} '
                                     'machines`}</span>\n'
                                     '            </div>\n'
                                     '            <div data-testid="fleet-hero-figure" style={{ ...bigStyle, color: tone(mtm ?? 0), whiteSpace: "nowrap" '
                                     '}}>{inr(t.mtm)}</div>\n'
                                     '          </div>\n'
                                     '          <Split realised={t.realised} unrealised={t.unrealised} mtm={t.mtm} peak={fleetPeak(series, t.mtm)} '
                                     'compact={compact} />\n'
                                     '          {!compact && <IndexChips market={market} on={on} toggle={toggleIndex} under />}\n'
                                     '        </div>\n'
                                     '        <div style={{ flex: compact ? "1 1 auto" : "999 1 480px", minWidth: 0, display: "flex", flexDirection: "column", '
                                     'justifyContent: "flex-end", gap: SP.md }}>\n'
                                     '          {compact && <IndexChips market={market} on={on} toggle={toggleIndex} compact />}\n'
                                     '          {canPick && <MachineChips machines={machines} picked={picked} toggle={toggleMachine} compact={compact} />}\n'
                                     '          <CalmChart lines={lines} overlays={overlays} nowMin={nowMin} height={compact ? 120 : 240} compact={compact} '
                                     '/>\n'
                                     '        </div>\n'
                                     '      </section>\n'
                                     '      <div style={{ overflow: "hidden", borderTop: `1px solid ${C.line}` }}>\n'
                                     '        <div data-testid="fleet-hero-strip" style={{ display: "flex", flexWrap: "wrap", rowGap: SP.md, paddingTop: '
                                     'SP.md, marginLeft: -(SP.lg + 1) }}>\n'
                                     '          <Stat first compact={compact} label="Booked after charges" value={inr(t.booked)} '
                                     'valueColor={tone(numOrNull(t.booked) ?? 0)} sub="closed trades" />\n'
                                     '          <Stat compact={compact} label="Open legs" value={String(t.open_legs ?? 0)}\n'
                                     '            sub={t.risk_to_stops !== null && t.risk_to_stops !== undefined ? `risk to stops ${inr(t.risk_to_stops)}` : '
                                     '"across the fleet"} />\n'
                                     '          <Stat compact={compact} label="Machines online" value={`${t.online ?? 0} / ${t.machines ?? 0}`} '
                                     'sub={onlineSub}\n'
                                     '            valueColor={t.online < t.machines ? colors.warning : undefined} />\n'
                                     '          <Stat compact={compact} label="Alerts to acknowledge" value={String(t.unacked ?? 0)} valueColor={t.unacked ? '
                                     'colors.danger : undefined}\n'
                                     '            sub={t.oldest_unacked ? `oldest ${hm(t.oldest_unacked)}` : "none"} onClick={() => go("alerts", { unacked: '
                                     '"1", days: "7" })} />\n'
                                     '        </div>\n'
                                     '      </div>\n'
                                     '    </div>\n'
                                     '  );\n'
                                     '}\n'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_hero.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server", "backend/app/monitor/test_fleet_view.py", "frontend/scripts/test_fleet_page.mjs",
         "frontend/scripts/test_fleet_views.mjs", "frontend/scripts/test_fleet_sounds.mjs"]
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done = []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    repo_map()
try:
    for p, cur, new in plan:
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="fleet_hero_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied. Commit the files listed above and this script. The app part ships with the next release; "
      "the portal part goes live with ./monitor_server/deploy-monitor.command.")
