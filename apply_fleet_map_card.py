#!/usr/bin/env python3
# apply_fleet_map_card.py — fence FLEET_MAP_CARD_20261224 (TD-332)
# 24 Dec 2026: the fleet beside Google Maps on the car's screen. CarPlay shows a Live Activity on its Dashboard, not a widget, and
# Scriptable cannot make one, so the free PushWard app does. ScalpFleet.js saved in Scriptable as "Scalp Fleet Map" puts up a card with
# the fleet's MTM, open legs, machines online and the time: from its menu, a shortcut, Siri or a CarPlay automation. While the card is
# on, each refresh of a Scalp Fleet widget sends it the new figures (at most every 9 minutes, for 3 hours). A card with no new figures
# for 45 minutes takes itself away. Off until asked for. Under any other name the script is as before.
# No change to the app or the Fleet Monitor server: no release, no deploy. After it, copy ScalpFleet.js into Scriptable.
# Tests: monitor_server/widget/test_scalp_fleet_map.mjs TC-WIDGET-0021..0030.
# Run: python3 apply_fleet_map_card.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_MAP_CARD_20261224"
PARENTS = {"monitor_server/widget/ScalpFleet.js": "FLEET_CAR_20261223", "monitor_server/widget/fake_scriptable.mjs": "FLEET_CAR_20261223"}
BUILD = {}   # the widget runs on the iPhone: no desktop build copy
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_map_card.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server/widget/test_scalp_fleet_map.mjs", "monitor_server/widget/test_scalp_fleet_car.mjs", "monitor_server/widget/test_scalp_fleet.mjs"]
EDITS = {'monitor_server/widget/ScalpFleet.js': [('// Saved as "Scalp Fleet Car" the same script draws the car version, for CarPlay\'s widget page.  -- '
                                          'FLEET_CAR_20261223 -- (TD-331)\n',
                                          '// Saved as "Scalp Fleet Car" the same script draws the car version, for CarPlay\'s widget page.  -- '
                                          'FLEET_CAR_20261223 -- (TD-331)\n'
                                          '// Saved as "Scalp Fleet Map" it puts the fleet on a card beside Google Maps, on CarPlay\'s Dashboard.  '
                                          '-- FLEET_MAP_CARD_20261224 -- (TD-332)\n'),
                                         ('  return w;\n}\n\n',
                                          '  return w;\n'
                                          '}\n'
                                          '\n'
                                          '// ---- the map card: a Live Activity, the only thing CarPlay shows beside a map. Scriptable cannot make '
                                          'one, so the free PushWard app\n'
                                          "// does: the fleet's MTM, open legs, machines online and the time go through its server, no name, "
                                          'strategy or leg. It starts only when\n'
                                          '// asked for. While it is on, each refresh of a Scalp Fleet widget sends the new figures.  -- '
                                          'FLEET_MAP_CARD_20261224 -- (TD-332)\n'
                                          'const MAP = /\\bmap\\b/i.test(Script.name());\n'
                                          'const PUSHWARD = "https://api.pushward.app/activities";\n'
                                          'const PUSH_KEY = "pushward_key";\n'
                                          'const CARD = fm.joinPath(fm.documentsDirectory(), "scalp_fleet_map.json");      // {look, until, sent}: '
                                          'the card that is on\n'
                                          'const SLUG = { tiles: "scalp-fleet", big: "scalp-fleet-big" };\n'
                                          'const ON_FOR = 3 * 3600, GAP = 9 * 60, GONE_AFTER = 45 * 60;                    // the free plan has 250 '
                                          'updates a month\n'
                                          '\n'
                                          'class Problem extends Error {}\n'
                                          '\n'
                                          'function cardContent(d, look) {\n'
                                          '  const t = d.totals, n = d.attention_count, at = istTime(d.now), all = t.online === t.machines;\n'
                                          '  const ink = round(t.mtm) > 0 ? "#7CF29A" : round(t.mtm) < 0 ? "#FFA8A0" : "#FFFFFF", calm = "#FFFFFF", '
                                          'warn = "#FBBF24";\n'
                                          '  const common = { icon: "chart.line.uptrend.xyaxis", accent_color: ink, background_color: "#120C26" };\n'
                                          '  if (look === "big") {\n'
                                          '    return { template: "code", code: short(t.mtm), text_color: ink, ...common,\n'
                                          '             subtitle: [plural(t.open_legs, "leg"), n ? plural(n, "alert") : t.online + "/" + t.machines '
                                          '+ " on", at].join(" \\u00B7 ") };\n'
                                          '  }\n'
                                          '  const tile = (label, value, color) => ({ label, value, color });\n'
                                          '  return { template: "board", state: "At " + at, text_color: calm, ...common, tiles: [\n'
                                          '    tile("P&L", short(t.mtm), ink), tile("Legs", String(t.open_legs), calm),\n'
                                          '    n ? tile("Alerts", String(n), warn) : tile("On", t.online + "/" + t.machines, all ? calm : warn), '
                                          'tile("At", at, calm)] };\n'
                                          '}\n'
                                          '\n'
                                          'async function pushward(method, path, body) {\n'
                                          '  const r = new Request(PUSHWARD + path);\n'
                                          '  r.method = method;\n'
                                          '  r.timeoutInterval = 10;\n'
                                          '  r.headers = { Authorization: "Bearer " + Keychain.get(PUSH_KEY),\n'
                                          '                "Content-Type": method === "PATCH" ? "application/merge-patch+json" : "application/json" '
                                          '};\n'
                                          '  if (body) r.body = JSON.stringify(body);\n'
                                          '  let text;\n'
                                          '  try { text = await r.loadString(); } catch (e) { throw new Problem("No answer from PushWard. Check the '
                                          'internet."); }\n'
                                          '  const code = r.response.statusCode;\n'
                                          '  let answer = {};\n'
                                          '  try { answer = JSON.parse(text); } catch (e) { /* a removed card has no text */ }\n'
                                          '  if (code >= 200 && code < 300) return answer;\n'
                                          '  if (code === 404) return null;                                                // no such card\n'
                                          '  if (code === 401) { Keychain.remove(PUSH_KEY); throw new Problem("PushWard did not accept the key. Open '
                                          'Scalp Fleet Map in Scriptable and paste it again."); }\n'
                                          '  if (code === 429 && answer.code === "quota.exceeded") throw new Problem("This month\'s free PushWard '
                                          'updates are used up.");\n'
                                          '  throw new Problem("PushWard answered " + code + (answer.detail ? ": " + answer.detail : "") + ".");\n'
                                          '}\n'
                                          '\n'
                                          'function cardOn(now) {\n'
                                          '  try { const c = JSON.parse(fm.readString(CARD)); return SLUG[c.look] && c.until > now ? c : null; } '
                                          'catch (e) { return null; }\n'
                                          '}\n'
                                          'const keepCard = c => fm.writeString(CARD, JSON.stringify(c));\n'
                                          '\n'
                                          'async function sendCard(d, look, sound) {\n'
                                          '  const path = "/" + SLUG[look], body = { state: "ongoing", content: cardContent(d, look) };\n'
                                          '  if (sound) body.sound = "ding";                                               // a change with a sound '
                                          'is not held back\n'
                                          '  if (await pushward("PATCH", path, body)) return;\n'
                                          '  // A card that gets no new figures for 45 minutes takes itself away: an old P&L must not stay beside '
                                          'the map.\n'
                                          '  await pushward("POST", "", { slug: SLUG[look], name: "Fleet", priority: 10, stale_ttl: GONE_AFTER, '
                                          'ended_ttl: 3600, dismissal_ttl: 0 });\n'
                                          '  delete body.sound;\n'
                                          '  if (!(await pushward("PATCH", path, body))) throw new Problem("PushWard did not make the card. Try '
                                          'again.");\n'
                                          '}\n'
                                          '\n'
                                          '// Asked for: by the menu, a shortcut or Siri. Says what happened.\n'
                                          'async function showCard(got, now, look) {\n'
                                          '  if (!Keychain.contains(PUSH_KEY)) throw new Problem("Open Scalp Fleet Map in Scriptable once and paste '
                                          'the PushWard key.");\n'
                                          '  if (got.problem === "key") throw new Problem("Open Scalp Fleet in Scriptable and paste the phone widget '
                                          'key.");\n'
                                          '  if (got.problem) throw new Problem("Can\'t reach the Fleet Monitor. The card was not changed.");\n'
                                          '  const was = cardOn(now);\n'
                                          '  look = look || (was ? was.look : "tiles");\n'
                                          '  const change = !!was && was.look === look;\n'
                                          '  if (was && !change) await pushward("DELETE", "/" + SLUG[was.look]);\n'
                                          '  await sendCard(got.d, look, change);\n'
                                          '  keepCard({ look, until: now + ON_FOR, sent: now });\n'
                                          '  const a = (await pushward("GET", "/" + SLUG[look])) || {};\n'
                                          '  const figures = short(got.d.totals.mtm) + " at " + istTime(got.d.now);\n'
                                          '  if (a.devices_targeted === 0) return figures + " sent, but PushWard does not see this iPhone. Open '
                                          'PushWard once and allow notifications.";\n'
                                          '  if (change && a.devices_started === 0) return figures + " sent, but this iPhone has not told PushWard '
                                          'that the card is up. Open PushWard once, then try again.";\n'
                                          '  return figures + " sent to the card.";\n'
                                          '}\n'
                                          '\n'
                                          'async function removeCard() {\n'
                                          '  for (const look in SLUG) await pushward("DELETE", "/" + SLUG[look]);\n'
                                          '  if (fm.fileExists(CARD)) fm.remove(CARD);\n'
                                          '}\n'
                                          '\n'
                                          '// A widget has just fetched the figures: pass them on if the card is on. Whatever goes wrong here, the '
                                          'widget still draws.\n'
                                          'async function followCard(got, now) {\n'
                                          '  try {\n'
                                          '    const c = cardOn(now);\n'
                                          '    if (!c || got.problem || !got.d || now - c.sent < GAP || !Keychain.contains(PUSH_KEY)) return;\n'
                                          '    keepCard({ ...c, sent: now });                                              // first, so a second '
                                          'widget does not send it again\n'
                                          '    await sendCard(got.d, c.look, false);\n'
                                          '  } catch (e) { console.log("Scalp Fleet card: " + e.message); }\n'
                                          '}\n'
                                          '\n'
                                          'async function askForPushKey() {\n'
                                          '  const a = new Alert();\n'
                                          '  a.title = "PushWard key";\n'
                                          '  a.message = "In the PushWard app open Settings and copy the integration key (it starts with hlk_). It '
                                          'stays in this iPhone\'s Keychain.";\n'
                                          '  a.addSecureTextField("hlk_\\u2026", "");\n'
                                          '  a.addAction("Save");\n'
                                          '  a.addCancelAction("Cancel");\n'
                                          '  if ((await a.presentAlert()) !== 0) return false;\n'
                                          '  const key = a.textFieldValue(0).trim();\n'
                                          '  if (!/^hlk_\\S+$/.test(key)) {\n'
                                          '    const no = new Alert();\n'
                                          '    no.title = "Not a PushWard key"; no.message = "It starts with hlk_. Nothing was saved."; '
                                          'no.addAction("OK");\n'
                                          '    await no.presentAlert();\n'
                                          '    return false;\n'
                                          '  }\n'
                                          '  Keychain.set(PUSH_KEY, key);\n'
                                          '  return true;\n'
                                          '}\n'
                                          '\n'
                                          'async function cardMenu(got) {\n'
                                          '  let note = "";\n'
                                          '  for (;;) {\n'
                                          '    if (!Keychain.contains(PUSH_KEY) && !(await askForPushKey())) return;\n'
                                          '    const now = Date.now() / 1000, on = cardOn(now), other = on && on.look === "big" ? "tiles" : "big";\n'
                                          '    const m = new Alert();\n'
                                          '    m.title = "Fleet card beside the map";\n'
                                          '    m.message = [note, on ? "The card is on until " + istTime(on.until) + ". Widget refreshes keep it up '
                                          'to date." : "The card is off."].filter(Boolean).join("\\n\\n");\n'
                                          '    m.addAction(on ? "Update the card now" : "Show the card");\n'
                                          '    m.addAction(other === "big" ? "Show it with a big figure" : "Show it with tiles");\n'
                                          '    m.addDestructiveAction("Remove the card");\n'
                                          '    m.addCancelAction("Close");\n'
                                          '    const pick = await m.presentSheet();\n'
                                          '    if (pick === -1) return;\n'
                                          '    try {\n'
                                          '      if (pick === 2) { await removeCard(); note = "The card is gone."; continue; }\n'
                                          '      got = await load();\n'
                                          '      note = await showCard(got, Date.now() / 1000, pick === 1 ? other : null);\n'
                                          '    } catch (e) {\n'
                                          '      if (!(e instanceof Problem)) throw e;\n'
                                          '      note = e.message;\n'
                                          '    }\n'
                                          '  }\n'
                                          '}\n'
                                          '\n'),
                                         ('let got = await load();\n'
                                          'if (!config.runsInWidget && got.problem === "key" && (await askForKey())) got = await load();\n'
                                          'const now = Date.now() / 1000;\n'
                                          'const family = config.widgetFamily || "large";\n'
                                          'const widget = draw(view(got.d, got.problem, now), family, now);\n'
                                          'Script.setWidget(widget);\n'
                                          'if (!config.runsInWidget) await (CAR ? widget.presentSmall() : widget.presentLarge());\n',
                                          'const byShortcut = MAP && !config.runsInWidget && !config.runsInApp;             // Shortcuts, Siri or a '
                                          'CarPlay automation: nobody to ask\n'
                                          'let got = await load();\n'
                                          'if (!config.runsInWidget && !byShortcut && got.problem === "key" && (await askForKey())) got = await '
                                          'load();\n'
                                          'const now = Date.now() / 1000;\n'
                                          'if (byShortcut) {\n'
                                          '  let said;\n'
                                          '  try { said = await showCard(got, now); } catch (e) { if (!(e instanceof Problem)) throw e; said = '
                                          'e.message; }\n'
                                          '  Script.setShortcutOutput(said);\n'
                                          '} else if (MAP && !config.runsInWidget) await cardMenu(got);\n'
                                          'else {\n'
                                          '  const family = config.widgetFamily || "large";\n'
                                          '  const widget = draw(view(got.d, got.problem, now), family, now);\n'
                                          '  Script.setWidget(widget);\n'
                                          '  if (config.runsInWidget) await followCard(got, now);\n'
                                          '  else await (CAR ? widget.presentSmall() : widget.presentLarge());\n'
                                          '}\n')],
 'monitor_server/widget/fake_scriptable.mjs': [('   answer: {status, body} | Error; family: null = opened in the app; typed: what is put in the key '
                                                'box (null = Cancel) */\n'
                                                'export async function run({ answer, family = "small", key = "swt_test", files = {}, now = '
                                                'Date.UTC(2026, 11, 23, 8, 0), typed = null, name = "Scalp Fleet" }) {\n'
                                                '  const out = { requests: [], alerts: [], files, chain: key ? { scalp_fleet_key: key } : {}, logs: '
                                                '[], widget: null, completed: false };\n',
                                                '   answer: {status, body} | Error; family: null = opened in the app; typed: what is put in the key '
                                                'box (null = Cancel)\n'
                                                '   picks: what is tapped in the menu, in order; shortcut: started by Shortcuts or Siri; push: '
                                                'PushWard key   ── FLEET_MAP_CARD_20261224 ── */\n'
                                                'export async function run({ answer, family = "small", key = "swt_test", files = {}, now = '
                                                'Date.UTC(2026, 11, 23, 8, 0), typed = null, name = "Scalp Fleet", picks = [], shortcut = false, '
                                                'push = null }) {\n'
                                                '  const out = { requests: [], alerts: [], files, chain: { ...(key && { scalp_fleet_key: key }), '
                                                '...(push && { pushward_key: push }) }, logs: [], widget: null, completed: false,\n'
                                                '    output: null, left: picks };\n'),
                                               ('      readString: p => files[p], writeString: (p, s) => { files[p] = s; } }, "FileManager") },\n'
                                                '    Keychain: strict({ contains: k => k in out.chain, get: k => { if (!(k in out.chain)) throw new '
                                                'Error("no such key"); return out.chain[k]; },\n'
                                                '      set: (k, v) => { out.chain[k] = v; } }, "Keychain"),\n',
                                                '      readString: p => files[p], writeString: (p, s) => { files[p] = s; },\n'
                                                '      remove: p => { if (!(p in files)) throw new Error("no such file"); delete files[p]; } }, '
                                                '"FileManager") },\n'
                                                '    Keychain: strict({ contains: k => k in out.chain, get: k => { if (!(k in out.chain)) throw new '
                                                'Error("no such key"); return out.chain[k]; },\n'
                                                '      set: (k, v) => { out.chain[k] = v; }, remove: k => { if (!(k in out.chain)) throw new '
                                                'Error("no such key"); delete out.chain[k]; } }, "Keychain"),\n'),
                                               ('      return JSON.parse(JSON.stringify(a.body)); } }, "Request"); return r; } },\n',
                                                '      return JSON.parse(JSON.stringify(a.body)); },\n'
                                                '      method: "GET", body: null, async loadString() {   // ── FLEET_MAP_CARD_20261224 ──\n'
                                                '        out.requests.push({ url, headers: r.headers, method: r.method, body: r.body === null ? null '
                                                ': JSON.parse(r.body) });\n'
                                                '        const a = answer(r);\n'
                                                '        if (a instanceof Error) throw a;\n'
                                                '        r.response = { statusCode: a.status };\n'
                                                '        return a.body === null ? "" : JSON.stringify(a.body); } }, "Request"); return r; } },\n'),
                                               ('    Alert: class { constructor() { const a = { title: "", message: "", secure: false }; '
                                                'out.alerts.push(a); return strict(Object.assign(a, { addSecureTextField() { a.secure = true; }, '
                                                'addAction() {}, addCancelAction() {},\n'
                                                '      async presentAlert() { return a.secure && typed === null ? -1 : 0; }, textFieldValue: () => '
                                                'typed }), "Alert"); } },\n'
                                                '    URLScheme: { forRunningScript: () => "scriptable:///run/" + encodeURIComponent(name) },\n'
                                                '    Script: { name: () => name, setWidget: w => { out.widget = w; }, complete: () => { '
                                                'out.completed = true; } },\n'
                                                '    config: { runsInWidget: family !== null, widgetFamily: family },\n',
                                                '    Alert: class { constructor() { const a = { title: "", message: "", secure: false, actions: [] '
                                                '}; out.alerts.push(a); return strict(Object.assign(a, { addSecureTextField() { a.secure = true; }, '
                                                'addAction(t) { a.actions.push(t); }, addCancelAction() {},\n'
                                                '      addDestructiveAction(t) { a.actions.push(t); }, async presentSheet() { if (shortcut) throw '
                                                'new Error("no menu in a shortcut"); if (!picks.length) throw new Error("the menu was asked too '
                                                'often"); return picks.shift(); },\n'
                                                '      async presentAlert() { if (shortcut || family !== null) throw new Error("nobody to ask"); '
                                                'return a.secure && typed === null ? -1 : 0; }, textFieldValue: () => typed }), "Alert"); } },\n'
                                                '    URLScheme: { forRunningScript: () => "scriptable:///run/" + encodeURIComponent(name) },\n'
                                                '    Script: { name: () => name, setWidget: w => { out.widget = w; }, complete: () => { '
                                                'out.completed = true; }, setShortcutOutput: s => { out.output = s; } },\n'
                                                '    config: { runsInWidget: family !== null, runsInApp: family === null && !shortcut, widgetFamily: '
                                                'family },\n')]}
NEW = {'monitor_server/widget/test_scalp_fleet_map.mjs': '// monitor_server/widget/test_scalp_fleet_map.mjs — ── FLEET_MAP_CARD_20261224 ── (TD-332) '
                                                   'TC-WIDGET-0021..0030\n'
                                                   "// The card beside Google Maps on CarPlay's Dashboard: ScalpFleet.js saved in Scriptable as "
                                                   '"Scalp Fleet Map", which hands the fleet\'s\n'
                                                   '// totals to the PushWard app. Run in node on a stand-in for Scriptable and for PushWard.   node '
                                                   'monitor_server/widget/test_scalp_fleet_map.mjs\n'
                                                   'import fs from "node:fs";\n'
                                                   'import { run } from "./fake_scriptable.mjs";\n'
                                                   'let ok = 0; const bad = [];\n'
                                                   'const check = (id, pass, what, extra) => { pass ? ok++ : bad.push(id); console.log(`  ${pass ? '
                                                   '"PASS" : "FAIL"}  ${id} ${what}${pass ? "" : "  [" + JSON.stringify(extra).slice(0, 500) + '
                                                   '"]"}`); };\n'
                                                   'const T = Date.UTC(2026, 11, 24, 4, 30) / 1000;             // 24 Dec 2026, 10:00 IST, a '
                                                   'Thursday\n'
                                                   'const base = { ok: true, now: T, day: "2026-12-24", totals: { mtm: -7842.25, realised: '
                                                   '-11865.75, unrealised: 4023.5, open_legs: 7, online: 2, machines: 2 },\n'
                                                   '  series: [[560, 1500], [600, -7842.25]], attention: [], attention_count: 0,\n'
                                                   '  machines: [{ label: "Dhivakar VPS", status: "ok", status_text: "Online", last_seen: T, kite: '
                                                   '"ok", mtm: -7842.25, open_legs: 7, problem: false }],\n'
                                                   '  strategies: [{ name: "Icefield", mtm: -8391.5, open_legs: 5 }] };\n'
                                                   'const at = (sec, totals = {}, o = {}) => ({ ...base, now: T + sec, ...o, totals: { '
                                                   '...base.totals, ...totals } });\n'
                                                   'const M = "\\u2212\\u20B9", P = "+\\u20B9", CARD = "/docs/scalp_fleet_map.json";\n'
                                                   '\n'
                                                   '// One iPhone and one PushWard account that keep their state from run to run.\n'
                                                   'function phone({ fail = null, started = 1, targeted = 1, key = "swt_test", push = "hlk_test" } = '
                                                   '{}) {\n'
                                                   '  const me = { files: {}, cards: {}, sent: [], fail, started, targeted, key, push };\n'
                                                   '  const pw = r => {\n'
                                                   '    const slug = r.url.replace("https://api.pushward.app/activities", "").slice(1), b = r.body '
                                                   '=== null ? null : JSON.parse(r.body), c = me.cards;\n'
                                                   '    me.sent.push({ m: r.method, slug: slug || b.slug, b, auth: r.headers.Authorization, type: '
                                                   'r.headers["Content-Type"], url: r.url });\n'
                                                   '    if (me.fail) return me.fail;\n'
                                                   '    if (r.method === "POST") { c[b.slug] ??= { state: "ended", content: {} }; return { status: '
                                                   '201, body: c[b.slug] }; }\n'
                                                   '    if (!c[slug]) return { status: 404, body: { detail: "Activity not found" } };\n'
                                                   '    if (r.method === "DELETE") { delete c[slug]; return { status: 204, body: null }; }\n'
                                                   '    if (r.method === "PATCH") { c[slug].state = b.state; Object.assign(c[slug].content, '
                                                   'b.content); }\n'
                                                   '    return { status: 200, body: { ...c[slug], devices_targeted: me.targeted, devices_started: '
                                                   'me.started } };\n'
                                                   '  };\n'
                                                   '  me.go = async (body, o = {}) => { me.sent = []; const r = await run({ now: (body.now || T) * '
                                                   '1000, name: "Scalp Fleet Map", files: me.files, key: me.key, push: me.push, ...o,\n'
                                                   '    answer: q => q.url.startsWith("https://api.pushward.app/") ? pw(q) : body instanceof Error ? '
                                                   'body : { status: 200, body } }); me.push = r.chain.pushward_key ?? null; return r; };\n'
                                                   '  me.shortcut = body => me.go(body, { family: null, shortcut: true });\n'
                                                   '  me.app = (body, ...picks) => me.go(body, { family: null, picks: [...picks, -1] });\n'
                                                   '  me.widget = (body, name = "Scalp Fleet") => me.go(body, { family: "small", name });\n'
                                                   '  me.tiles = () => me.cards["scalp-fleet"]?.content.tiles.map(t => t.value);\n'
                                                   '  me.verbs = () => me.sent.map(s => s.m + " " + s.slug);\n'
                                                   '  return me;\n'
                                                   '}\n'
                                                   'const all = [];                                              // every body, for the check '
                                                   "against PushWard's own format\n"
                                                   'const keep = p => { all.push(...p.sent); return p; };\n'
                                                   '\n'
                                                   'let p = phone(), r = await p.shortcut(base); keep(p);\n'
                                                   'check("TC-WIDGET-0021", JSON.stringify(p.tiles()) === JSON.stringify([M + "7,842", "7", "2/2", '
                                                   '"10:00"]) && r.output === M + "7,842 at 10:00 sent to the card." && r.completed && '
                                                   'r.alerts.length === 0 && r.widget === null\n'
                                                   '  && p.verbs().join() === "PATCH scalp-fleet,POST scalp-fleet,PATCH scalp-fleet,GET scalp-fleet" '
                                                   '&& p.sent.every(s => s.auth === "Bearer hlk_test") && r.requests[0].headers.Authorization === '
                                                   '"Bearer swt_test",\n'
                                                   '  "started by CarPlay, Siri or a shortcut it asks nothing, puts up a card with the fleet\'s P&L, '
                                                   'open legs, machines online and the time, and says so", [p.tiles(), r.output, p.verbs()]);\n'
                                                   '\n'
                                                   'r = await p.shortcut(at(120, { mtm: 1250.4, open_legs: 5 })); keep(p);\n'
                                                   'const upd = p.sent[0];\n'
                                                   'check("TC-WIDGET-0022", p.verbs().join() === "PATCH scalp-fleet,GET scalp-fleet" && upd.b.sound '
                                                   '=== "ding" && JSON.stringify(p.tiles()) === JSON.stringify([P + "1,250", "5", "2/2", "10:02"]),\n'
                                                   '  "asked again while the card is on it changes that card, with a sound so that the iPhone does '
                                                   'not hold the change back; no second card is started", [p.verbs(), upd.b]);\n'
                                                   '\n'
                                                   'const early = (await p.widget(at(300)), p.sent.length); const w = await p.widget(at(120 + 540, { '
                                                   'mtm: -300 })); keep(p);\n'
                                                   'const one = p.sent.length, quiet = !("sound" in p.sent[0].b), two = (await p.widget(at(120 + '
                                                   '545), "Scalp Fleet Car"), p.sent.length), now = p.tiles();\n'
                                                   'check("TC-WIDGET-0023", early === 0 && one === 1 && quiet && two === 0 && now[0] === M + "300" '
                                                   '&& w.widget && w.completed,\n'
                                                   '  "while the card is on, a refresh of a Scalp Fleet widget sends it the new figures without a '
                                                   'sound, at most once in 9 minutes for all widgets together", [early, one, quiet, two, now]);\n'
                                                   '\n'
                                                   'const off = phone(); await off.widget(base); const none = off.sent.length; await '
                                                   'off.shortcut(base); const last = (await off.widget(at(3 * 3600 - 1)), off.sent.length), past = '
                                                   '(await off.widget(at(3 * 3600 + 700)), off.sent.length);\n'
                                                   'const stop = phone(); await stop.shortcut(base); await stop.app(base, 2); const gone = '
                                                   'Object.keys(stop.cards).length, after = (await stop.widget(at(900)), stop.sent.length);\n'
                                                   'check("TC-WIDGET-0024", none === 0 && last === 1 && past === 0 && gone === 0 && after === 0 && '
                                                   '!(CARD in stop.files),\n'
                                                   '  "a widget sends nothing before the card is started, more than 3 hours after it was last asked '
                                                   'for, or after it was removed", [none, last, past, gone, after]);\n'
                                                   '\n'
                                                   'const made = phone(); await made.shortcut(base); const post = made.sent.find(s => s.m === '
                                                   '"POST").b;\n'
                                                   'made.cards = {}; await made.widget(at(600)); const back = made.tiles();\n'
                                                   'check("TC-WIDGET-0025", post.stale_ttl === 2700 && post.dismissal_ttl === 0 && back && back[3] '
                                                   '=== "10:10",\n'
                                                   '  "a card that gets no new figures for 45 minutes takes itself off the screen, and the next '
                                                   'refresh within the 3 hours brings it back", [post, back]);\n'
                                                   '\n'
                                                   'const net = phone(); await net.shortcut(base); const before = net.tiles().join(), o1 = await '
                                                   'net.shortcut(new Error("offline")); const n1 = net.sent.length; const o2 = await net.go(new '
                                                   'Error("offline"), { family: "small", name: "Scalp Fleet", now: (T + 1200) * 1000 }); const n2 = '
                                                   'net.sent.length;   // past the 9 minutes\n'
                                                   'check("TC-WIDGET-0026", n1 === 0 && n2 === 0 && net.tiles().join() === before && /Can\'t reach '
                                                   'the Fleet Monitor/.test(o1.output) && o2.widget,\n'
                                                   '  "with the Fleet Monitor out of reach nothing is sent: old figures are never given a new time", '
                                                   '[n1, n2, o1.output]);\n'
                                                   '\n'
                                                   'const words = []; let drew = true, kept = true;\n'
                                                   'for (const [fail, re] of [[{ status: 401, body: {} }, /did not accept the key/], [{ status: 429, '
                                                   'body: { code: "quota.exceeded" } }, /free PushWard updates are used up/], [{ status: 503, body: '
                                                   '{} }, /answered 503/], [{ status: 404, body: {} }, /did not make the card/], [new '
                                                   'Error("offline"), /No answer from PushWard/]]) {\n'
                                                   '  const x = phone({ fail }), q = await x.shortcut(base); if (!re.test(q.output || "")) '
                                                   'words.push([q.output, String(re)]);\n'
                                                   '  if ((x.push === null) !== (fail.status === 401) || CARD in x.files) kept = false;\n'
                                                   '  const y = phone(); await y.shortcut(base); y.fail = fail; const z = await y.widget(at(600)); '
                                                   'if (!z.widget || !z.completed) drew = false;\n'
                                                   '}\n'
                                                   'check("TC-WIDGET-0027", words.length === 0 && drew && kept, "a refused key, a used-up month, an '
                                                   'error or no internet is said in plain words, is not taken as a card that is on, and never stops '
                                                   'the widget from drawing; only a refused key is forgotten", [words, drew, kept]);\n'
                                                   '\n'
                                                   'const blind = await phone({ targeted: 0 }).shortcut(base), mute = phone({ started: 0 }); const '
                                                   'm1 = await mute.shortcut(base), m2 = await mute.shortcut(at(60));\n'
                                                   'const nk = phone({ push: null }), nk1 = await nk.shortcut(base), sk = phone({ key: null }), sk1 '
                                                   '= await sk.shortcut(base);\n'
                                                   'check("TC-WIDGET-0028", /does not see this iPhone/.test(blind.output) && /sent to the '
                                                   'card/.test(m1.output) && /has not told PushWard/.test(m2.output) && /paste the PushWard '
                                                   'key/.test(nk1.output) && /paste the phone widget key/.test(sk1.output) && nk.sent.length + '
                                                   'sk.sent.length === 0,\n'
                                                   '  "it says when PushWard does not see the iPhone, when the iPhone has not reported the card, and '
                                                   'when a key is missing", [blind.output, m1.output, m2.output, nk1.output, sk1.output]);\n'
                                                   '\n'
                                                   'const menu = phone({ push: null }); const wrong = await menu.go(base, { family: null, typed: '
                                                   '"swt_x" }), n0 = menu.sent.length;\n'
                                                   'const right = await menu.go(at(0, { mtm: 125430 }, { attention_count: 2 }), { family: null, '
                                                   'typed: "  hlk_new \\n", picks: [0, 1, 1, -1] }); keep(menu);\n'
                                                   'const bodies = menu.sent.filter(s => s.m === "PATCH" && menu).map(s => s.b.content), bigOne = '
                                                   'bodies.find(b => b.template === "code"), notes = right.alerts.map(a => a.message).join("\\n");\n'
                                                   'check("TC-WIDGET-0029", wrong.chain.pushward_key === undefined && n0 === 0 && '
                                                   'right.chain.pushward_key === "hlk_new" && bigOne.code === P + "1.25L" && bigOne.subtitle === "7 '
                                                   'legs \\u00B7 2 alerts \\u00B7 10:00"\n'
                                                   '  && Object.keys(menu.cards).join() === "scalp-fleet" && menu.tiles()[2] === "2" && '
                                                   'menu.cards["scalp-fleet"].content.tiles[2].label === "Alerts" && !notes.includes("hlk_new"),\n'
                                                   '  "opened in Scriptable it takes only a PushWard key, never shows it, and has a menu: tiles or '
                                                   'one big figure (lakhs from one lakh up), never both cards at once; alerts take the place of '
                                                   'machines online", [n0, bigOne, Object.keys(menu.cards)]);\n'
                                                   '\n'
                                                   'const text = JSON.stringify(all.concat(menu.sent).map(s => s.b)), first = all[0].b.content;\n'
                                                   'const home = await run({ answer: { status: 200, body: base }, family: null }), homeW = '
                                                   'JSON.stringify((await run({ answer: { status: 200, body: base }, push: "hlk_test" })).widget) '
                                                   '=== JSON.stringify((await run({ answer: { status: 200, body: base } })).widget);\n'
                                                   'check("TC-WIDGET-0030", !/Dhivakar|Icefield|swt_|hlk_|11865|4023|8391/.test(text) && all.every(s '
                                                   '=> s.url.startsWith("https://api.pushward.app/activities")) && home.widget.presented === "large" '
                                                   '&& home.requests.length === 1 && homeW,\n'
                                                   '  "only the four totals and the time go to PushWard: no machine, strategy or person\'s name, no '
                                                   'key; the Home Screen widget is as it was", text.slice(0, 300));\n'
                                                   'if (process.argv[2] === "--sent") fs.writeFileSync(process.argv[3], '
                                                   'JSON.stringify(all.concat(menu.sent).map(s => ({ method: s.m, path: "/activities", body: s.b '
                                                   '}))));\n'
                                                   'console.log(`\\n${ok} passed, ${bad.length} failed`); process.exit(bad.length ? 1 : 0);\n'}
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
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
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
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="fleet_map_")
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
print(f"ok {FENCE} applied. Next: commit the changed files and this script, then save ScalpFleet.js in Scriptable on the iPhone as Scalp Fleet.js, Scalp Fleet Car.js and Scalp Fleet Map.js.")
