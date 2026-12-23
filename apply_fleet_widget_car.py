#!/usr/bin/env python3
# apply_fleet_widget_car.py — fence FLEET_CAR_20261223 (TD-331)
# 23 Dec 2026: a car version of the iPhone Fleet widget, for CarPlay's widget page. CarPlay shows the small size only, takes the
# background away and has a light and a dark look, so the text is larger and bolder, every colour has a light and a dark one, and
# figures from one lakh up are in lakhs. It is the same script: saved in Scriptable as "Scalp Fleet Car" it draws the car version,
# under any other name the Home Screen widget as before. It uses the key already on the iPhone. Reading only.
# No change to the app or the Fleet Monitor server: no release, no deploy. After it, copy ScalpFleet.js into Scriptable.
# Tests: monitor_server/widget/test_scalp_fleet_car.mjs TC-WIDGET-0016..0020.
# Run: python3 apply_fleet_widget_car.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_CAR_20261223"
PARENTS = {"monitor_server/widget/ScalpFleet.js": "FLEET_WIDGET_20261223", "monitor_server/widget/fake_scriptable.mjs": "FLEET_WIDGET_20261223"}
BUILD = {}   # the widget runs on the iPhone: no desktop build copy
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_widget_car.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server/widget/test_scalp_fleet_car.mjs", "monitor_server/widget/test_scalp_fleet.mjs"]
EDITS = {'monitor_server/widget/fake_scriptable.mjs': [('padding: null, centered: false,\n',
                                                'padding: null, centered: false, async presentSmall() { n.presented = "small"; },   // ── FLEET_CAR_20261223 '
                                                '──\n'),
                                               ('/* answer: {status, body} | Error;',
                                                '/* name: what the script is saved as in Scriptable   ── FLEET_CAR_20261223 ──\n'
                                                '   answer: {status, body} | Error;'),
                                               ('now = Date.UTC(2026, 11, 23, 8, 0), typed = null })',
                                                'now = Date.UTC(2026, 11, 23, 8, 0), typed = null, name = "Scalp Fleet" })'),
                                               ('this.hex = hex; this.alpha = alpha; } },\n',
                                                'this.hex = hex; this.alpha = alpha; }\n'
                                                '      static dynamic(light, dark) { return { light, dark }; } },   // ── FLEET_CAR_20261223 ──\n'),
                                               ('forRunningScript: () => "scriptable:///run/Scalp%20Fleet" }',
                                                'forRunningScript: () => "scriptable:///run/" + encodeURIComponent(name) }'),
                                               ('    Script: { setWidget:', '    Script: { name: () => name, setWidget:')],
 'monitor_server/widget/ScalpFleet.js': [("// The key stays in the iPhone's Keychain, never in this file.\n",
                                          "// The key stays in the iPhone's Keychain, never in this file.\n"
                                          '// Saved as "Scalp Fleet Car" the same script draws the car version, for CarPlay\'s widget page.  -- '
                                          'FLEET_CAR_20261223 -- (TD-331)\n'),
                                         ('const C = { bg: "#120C26", text: "#FFFFFF", muted: "#AFA9CC", up: "#4ADE80", down: "#FF7B8A", warn: "#FBBF24", '
                                          'rule: "#4A4368" };\n',
                                          "// A script cannot see that it is on the car's screen, so its name says so. CarPlay takes the background away and "
                                          'has a light and\n'
                                          '// a dark look, so there each colour is a pair: [light, dark].\n'
                                          'const CAR = /\\bcar\\b/i.test(Script.name());\n'
                                          'const C = CAR\n'
                                          '  ? { bg: ["#FFFFFF", "#120C26"], text: ["#000000", "#FFFFFF"], muted: ["#3F3F4A", "#D5D0E8"], up: ["#0B6B33", '
                                          '"#4ADE80"],\n'
                                          '      down: ["#B3132B", "#FF8D9A"], warn: ["#7A4300", "#FBBF24"] }\n'
                                          '  : { bg: "#120C26", text: "#FFFFFF", muted: "#AFA9CC", up: "#4ADE80", down: "#FF7B8A", warn: "#FBBF24", rule: '
                                          '"#4A4368" };\n'
                                          'const colour = c => (Array.isArray(c) ? Color.dynamic(new Color(c[0]), new Color(c[1])) : new Color(c));\n'),
                                         ('t.font = font; t.textColor = new Color(color);', 't.font = font; t.textColor = colour(color);'),
                                         ('function draw(v, family, now) {\n',
                                          '// ---- the car version: small size only, read in a glance. Few words, each as large as its line allows, lakhs from '
                                          'one lakh up, and\n'
                                          '// figures that are no longer coming in lose their green or red.  -- FLEET_CAR_20261223 --\n'
                                          'const short = n => Math.abs(round(n)) < 100000 ? rupees(n) : (n > 0 ? "+" : "\\u2212") + "\\u20B9" + (Math.abs(n) / '
                                          '100000).toFixed(2) + "L";\n'
                                          'const big = (text, most, wide = 0.52) => Math.min(most, Math.floor(138 / (text.length * wide)));   // 138 across; '
                                          'wide: letter width by size\n'
                                          'function car(w, v) {\n'
                                          '  const h = line(w), at = v.d ? istTime(v.d.now) : "", calls = v.d ? v.d.attention_count : 0;\n'
                                          '  put(h, "Fleet MTM", Font.semiboldSystemFont(14), C.muted);\n'
                                          '  h.addSpacer();\n'
                                          '  if (v.d && !v.offline) put(h, at, Font.semiboldSystemFont(14), C.text);\n'
                                          '  w.addSpacer();\n'
                                          '  const hero = v.d ? short(v.d.totals.mtm) : v.hero;\n'
                                          '  put(w, hero, Font.boldRoundedSystemFont(big(hero, 40, 0.6)), v.offline ? C.muted : v.tone || C.text);\n'
                                          '  w.addSpacer(2);\n'
                                          '  if (v.d) put(w, v.line, Font.semiboldSystemFont(big(v.line, 18)), C.text); else put(w, v.line, '
                                          'Font.semiboldSystemFont(15), C.text, 2);\n'
                                          '  w.addSpacer();\n'
                                          '  const foot = v.offline ? "Old, from " + at : calls ? v.foot : v.online;\n'
                                          '  if (foot) put(w, foot, Font.semiboldSystemFont(big(foot, 15)), v.warn || !v.allOnline ? C.warn : C.muted);\n'
                                          '}\n'
                                          '\n'
                                          'function draw(v, family, now) {\n'),
                                         ('  w.backgroundColor = new Color(C.bg);\n  w.setPadding(14, 16, 14, 16);\n',
                                          '  w.backgroundColor = colour(C.bg);\n  if (CAR) w.setPadding(10, 10, 10, 10); else w.setPadding(14, 16, 14, 16);\n'),
                                         ('  if (!v.d || family === "small") summary(w, v);\n',
                                          '  if (CAR) car(w, v);\n  else if (!v.d || family === "small") summary(w, v);\n'),
                                         ('if (!config.runsInWidget) await widget.presentLarge();\n',
                                          'if (!config.runsInWidget) await (CAR ? widget.presentSmall() : widget.presentLarge());\n')]}
NEW = {'monitor_server/widget/test_scalp_fleet_car.mjs': '// monitor_server/widget/test_scalp_fleet_car.mjs — ── FLEET_CAR_20261223 ── (TD-331) '
                                                   'TC-WIDGET-0016..0020\n'
                                                   '// The car version of the iPhone widget: ScalpFleet.js saved in Scriptable as "Scalp Fleet Car", for '
                                                   "CarPlay's widget page.\n"
                                                   '// Run in node on a stand-in for Scriptable (fake_scriptable.mjs).   node '
                                                   'monitor_server/widget/test_scalp_fleet_car.mjs\n'
                                                   'import { run, texts } from "./fake_scriptable.mjs";\n'
                                                   'let ok = 0; const bad = [];\n'
                                                   'const check = (id, pass, what, extra) => { pass ? ok++ : bad.push(id); console.log(`  ${pass ? "PASS" : '
                                                   '"FAIL"}  ${id} ${what}${pass ? "" : "  [" + JSON.stringify(extra).slice(0, 400) + "]"}`); };\n'
                                                   'const T = Date.UTC(2026, 11, 23, 8, 0) / 1000;             // 23 Dec 2026, 13:30 IST, a Wednesday\n'
                                                   'const base = { ok: true, now: T, day: "2026-12-23", totals: { mtm: -7842.25, realised: -11865.75, '
                                                   'unrealised: 4023.5, open_legs: 7, online: 1, machines: 1 },\n'
                                                   '  series: [[560, 1500], [810, -7842.25]], attention: [], attention_count: 0,\n'
                                                   '  machines: [{ label: "Dhivakar VPS", status: "ok", status_text: "Online", last_seen: T, kite: "ok", mtm: '
                                                   '-7842.25, open_legs: 7, problem: false }],\n'
                                                   '  strategies: [{ name: "Icefield", mtm: -8391.5, open_legs: 5 }] };\n'
                                                   'const day = (totals, o = {}) => ({ ...base, ...o, totals: { ...base.totals, ...totals } });\n'
                                                   'const car = (body, o = {}) => run({ answer: body instanceof Error ? body : { status: 200, body }, name: '
                                                   '"Scalp Fleet Car", ...o });\n'
                                                   'const nodes = n => n.kind === "text" ? [n] : (n.children || []).flatMap(nodes);\n'
                                                   'const find = (r, s) => nodes(r.widget).find(n => n.text.includes(s));\n'
                                                   'const GREEN = "#0B6B33", RED = "#B3132B", AMBER = "#7A4300";\n'
                                                   '\n'
                                                   'let r = await car(base), t = texts(r.widget);\n'
                                                   'check("TC-WIDGET-0016", JSON.stringify(t) === JSON.stringify(["Fleet MTM", "13:30", "\\u2212\\u20B97,842", '
                                                   '"7 open legs", "1/1 online"]) && find(r, "7,842").font.size >= 30\n'
                                                   '  && nodes(r.widget).every(n => n.font.size >= 14 && n.font.weight >= 600) && r.requests.length === 1 && '
                                                   'r.requests[0].headers.Authorization === "Bearer swt_test" && r.alerts.length === 0,\n'
                                                   '  "saved as Scalp Fleet Car: the time, the fleet\'s MTM at 30 points or more, open legs and machines '
                                                   'online, nothing under 14 points; it uses the key already on the iPhone", t);\n'
                                                   '\n'
                                                   'const lum = hex => { const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(x => x <= '
                                                   '0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; '
                                                   '};\n'
                                                   'const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y '
                                                   '+ 0.05); };\n'
                                                   'const seen = (await Promise.all([car(base), car(day({ mtm: 900, online: 5, machines: 6 })), car(day({ mtm: '
                                                   '0 }, { attention_count: 2 })), car(base, { key: null })])).flatMap(x => [x.widget.backgroundColor, '
                                                   '...nodes(x.widget).map(n => n.textColor)]);\n'
                                                   'const inks = seen.filter(c => c.light && c.light.hex !== "#FFFFFF"), low = inks.flatMap(c => '
                                                   '[...["#FFFFFF", "#E5E5EA"].map(b => [c.light.hex, b]), ...["#000000", "#120C26", "#3A3A3C"].map(b => '
                                                   '[c.dark.hex, b])]).filter(p => contrast(...p) < 4.5);\n'
                                                   'check("TC-WIDGET-0017", seen.every(c => c.light && c.dark) && new Set(inks.map(c => c.light.hex)).size === '
                                                   '5 && low.length === 0,\n'
                                                   '  "every colour has a light and a dark one, each at least 4.5 to 1 against the widget\'s own background '
                                                   'and against a white, light grey, black or dark grey screen without it", low);\n'
                                                   '\n'
                                                   'const fig = async mtm => { const x = nodes((await car(day({ mtm }))).widget)[2]; return [x.text, '
                                                   'x.font.size]; };\n'
                                                   'const f = await Promise.all([125430, -1254300, 99999, 99999.6, -100000, 11350000, 0].map(fig));\n'
                                                   'check("TC-WIDGET-0018", JSON.stringify(f.map(x => x[0])) === JSON.stringify(["+\\u20B91.25L", '
                                                   '"\\u2212\\u20B912.54L", "+\\u20B999,999", "+\\u20B91.00L", "\\u2212\\u20B91.00L", "+\\u20B9113.50L", '
                                                   '"\\u20B90"]) && f.every(x => x[1] >= 25),\n'
                                                   '  "from one lakh up the figure is in lakhs (+\\u20B91.25L), below that to the rupee, so it stays large", '
                                                   'f);\n'
                                                   '\n'
                                                   'const files = {}; await car(base, { files });\n'
                                                   'const old = await car(new Error("offline"), { files, now: (T + 1800) * 1000 }), next = texts((await '
                                                   'car(new Error("offline"), { files, now: (T + 86400) * 1000 })).widget);\n'
                                                   'const two = await car(day({ mtm: 500 }, { attention_count: 2 })), some = await car(day({ mtm: 500, online: '
                                                   '5, machines: 6 })), nokey = await car(base, { key: null });\n'
                                                   'check("TC-WIDGET-0019", texts(old.widget).join("|") === "Fleet MTM|\\u2212\\u20B97,842|7 open legs|Old, '
                                                   'from 13:30" && ![GREEN, RED].includes(find(old, "7,842").textColor.light.hex) && find(old, '
                                                   '"Old,").textColor.light.hex === AMBER\n'
                                                   '  && next.includes("No figures") && !next.join().includes("7,842") && find(two, "2 need '
                                                   'attention").textColor.light.hex === AMBER && find(two, "500").textColor.light.hex === GREEN && find(some, '
                                                   '"5/6 online").textColor.light.hex === AMBER\n'
                                                   '  && texts(nokey.widget).includes("Add the key") && nokey.requests.length === 0,\n'
                                                   '  "figures that stopped coming in say \'Old, from 13:30\' and lose their green or red; never yesterday\'s; '
                                                   'what needs attention is amber; with no key it asks for one", [texts(old.widget), next, texts(two.widget), '
                                                   'texts(some.widget)]);\n'
                                                   '\n'
                                                   'const plain = async (name, family) => JSON.stringify((await run({ answer: { status: 200, body: base }, '
                                                   'name, family })).widget);\n'
                                                   'const same = await Promise.all(["small", "medium", "large"].map(async s => (await plain("Scalp Fleet", s)) '
                                                   '=== (await plain("Scalp Fleet 1", s)) && (await plain("Scalp Fleet", s)) === (await plain("Scalp Fleet '
                                                   'Card", s)) && !(await plain("Scalp Fleet", s)).includes(\'"light"\')));\n'
                                                   'const app = await car(base, { family: null }), home = await run({ answer: { status: 200, body: base }, '
                                                   'family: null });\n'
                                                   'check("TC-WIDGET-0020", same.every(Boolean) && app.widget.presented === "small" && home.widget.presented '
                                                   '=== "large" && home.widget.backgroundColor.hex === "#120C26" && nodes((await run({ answer: { status: 200, '
                                                   'body: base }, name: "scalp fleet car 2" })).widget)[0].textColor.light,\n'
                                                   '  "only a name with the word Car gives the car version; under any other name the Home Screen widget is as '
                                                   'it was. Opened in Scriptable the car version shows its small size", [same, app.widget.presented, '
                                                   'home.widget.presented]);\n'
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
    home = tempfile.mkdtemp(prefix="fleet_car_")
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
print(f"ok {FENCE} applied. Next: commit the changed files and this script, then save ScalpFleet.js in Scriptable on the iPhone as Scalp Fleet Car.js.")
