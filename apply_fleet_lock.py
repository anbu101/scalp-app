#!/usr/bin/env python3
# apply_fleet_lock.py — fence FLEET_LOCK_20261225 (TD-351)
# 25 Dec 2026: the Fleet widget on the iPhone's Lock Screen. ScalpFleet.js now also draws Scriptable's three Lock Screen sizes:
# rectangular (the time, the fleet's MTM, open legs and machines online), inline (one line beside the date) and circular (the figure
# in thousands or lakhs, and its time). iOS draws these in one colour, so the plus or minus sign carries the direction and nothing is
# said by green, red or amber. Figures that stopped coming in say they are old. The Home Screen sizes and the car version draw
# exactly as before. No change to the app or the Fleet Monitor server: no release, no deploy. After it, copy ScalpFleet.js into Scriptable.
# Tests: monitor_server/widget/test_scalp_fleet_lock.mjs TC-WIDGET-0031..0035.
# Run: python3 apply_fleet_lock.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_LOCK_20261225"
PARENTS = {"monitor_server/widget/ScalpFleet.js": "FLEET_MAP_CARD_20261224", "monitor_server/widget/fake_scriptable.mjs": "FLEET_MAP_CARD_20261224"}
BUILD = {}   # the widget runs on the iPhone: no desktop build copy
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_lock.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server/widget/test_scalp_fleet_lock.mjs", "monitor_server/widget/test_scalp_fleet_map.mjs", "monitor_server/widget/test_scalp_fleet_car.mjs", "monitor_server/widget/test_scalp_fleet.mjs"]
EDITS = {'monitor_server/widget/ScalpFleet.js': [('// Saved as "Scalp Fleet Car" the same script draws the car version, for CarPlay\'s widget page.  -- '
                                          'FLEET_CAR_20261223 -- (TD-331)\n',
                                          '// Saved as "Scalp Fleet Car" the same script draws the car version, for CarPlay\'s widget page.  -- '
                                          'FLEET_CAR_20261223 -- (TD-331)\n'
                                          '// On the Lock Screen (rectangular, inline or circular size) it draws a small version in one colour.  -- '
                                          'FLEET_LOCK_20261225 -- (TD-351)\n'),
                                         ('function draw(v, family, now) {\n'
                                          '  const w = new ListWidget();\n'
                                          '  w.backgroundColor = colour(C.bg);\n'
                                          '  if (CAR) w.setPadding(10, 10, 10, 10); else w.setPadding(14, 16, 14, 16);\n',
                                          '// ---- the Lock Screen: three small sizes that iOS draws in one colour. So the plus or minus sign '
                                          'carries the direction, and nothing\n'
                                          '// is said by green, red or amber alone.  -- FLEET_LOCK_20261225 -- (TD-351)\n'
                                          'const tiny = n => {\n'
                                          '  const a = Math.abs(round(n));\n'
                                          '  if (a < 1000) return rupees(n).replace("\\u20B9", "");\n'
                                          '  return (n > 0 ? "+" : "\\u2212") + (a < 100000 ? (a / 1000).toFixed(1) + "K" : (a / 100000).toFixed(2) '
                                          '+ "L");\n'
                                          '};\n'
                                          'function lock(w, v, family) {\n'
                                          '  const at = v.d ? istTime(v.d.now) : "", calls = v.d ? v.d.attention_count : 0;\n'
                                          '  const hero = v.d ? short(v.d.totals.mtm) : v.hero;\n'
                                          '  if (family === "accessoryInline") {                       // one line beside the date\n'
                                          '    w.setPadding(0, 0, 0, 0);\n'
                                          '    put(w, v.d ? "Fleet " + hero + " \\u00B7 " + (v.offline ? "old, " : "") + at : "Fleet: " + v.hero, '
                                          'Font.semiboldSystemFont(14), C.text);\n'
                                          '  } else if (family === "accessoryCircular") {              // the small round one\n'
                                          '    w.setPadding(4, 4, 4, 4); w.addAccessoryWidgetBackground = true;\n'
                                          '    put(w, v.d ? tiny(v.d.totals.mtm) : "Fleet", Font.boldRoundedSystemFont(15), '
                                          'C.text).centerAlignText();\n'
                                          '    put(w, v.d ? (v.offline ? "old" : at) : v.setup ? "no key" : "none", Font.semiboldSystemFont(10), '
                                          'C.text).centerAlignText();\n'
                                          '  } else {                                                  // rectangular: the one to use\n'
                                          '    w.setPadding(0, 0, 0, 0);\n'
                                          '    const h = line(w);\n'
                                          '    put(h, "Fleet MTM", Font.semiboldSystemFont(12), C.muted);\n'
                                          '    h.addSpacer();\n'
                                          '    if (v.d && !v.offline) put(h, at, Font.semiboldSystemFont(12), C.text);\n'
                                          '    put(w, hero, Font.boldRoundedSystemFont(v.d ? 24 : 17), C.text);\n'
                                          '    const foot = !v.d ? v.line : v.offline ? "Old, from " + at : calls ? v.foot : v.line + " \\u00B7 " + '
                                          'v.online;\n'
                                          '    put(w, foot, Font.semiboldSystemFont(12), C.text, v.d ? 1 : 2);\n'
                                          '  }\n'
                                          '}\n'
                                          '\n'
                                          'function draw(v, family, now) {\n'
                                          '  const w = new ListWidget();\n'
                                          '  const locked = /^accessory/.test(family);                 // -- FLEET_LOCK_20261225 --\n'
                                          '  if (!locked) w.backgroundColor = colour(C.bg);\n'
                                          '  if (locked) lock(w, v, family); else if (CAR) w.setPadding(10, 10, 10, 10); else w.setPadding(14, 16, '
                                          '14, 16);\n'),
                                         ('  w.refreshAfterDate = new Date((now + (open ? 5 : 30) * 60) * 1000);\n',
                                          '  w.refreshAfterDate = new Date((now + (open ? 5 : 30) * 60) * 1000);\n  if (locked) return w;\n')],
 'monitor_server/widget/fake_scriptable.mjs': [('    padding: null, centered: false, async presentSmall() { n.presented = "small"; },   // ── '
                                                'FLEET_CAR_20261223 ──\n'
                                                '    addText(text) { if (typeof text !== "string") throw new Error("addText needs a string, got " + '
                                                'typeof text);\n'
                                                '      const t = strict({ kind: "text", text, font: null, textColor: null, lineLimit: 0, '
                                                'minimumScaleFactor: 1 }, "WidgetText"); n.children.push(t); return t; },\n',
                                                '    addAccessoryWidgetBackground: false,                                               // ── '
                                                'FLEET_LOCK_20261225 ──\n'
                                                '    padding: null, centered: false, async presentSmall() { n.presented = "small"; },   // ── '
                                                'FLEET_CAR_20261223 ──\n'
                                                '    addText(text) { if (typeof text !== "string") throw new Error("addText needs a string, got " + '
                                                'typeof text);\n'
                                                '      const t = strict({ kind: "text", text, font: null, textColor: null, lineLimit: 0, '
                                                'minimumScaleFactor: 1,\n'
                                                '        middle: false, centerAlignText() { t.middle = true; } }, "WidgetText"); n.children.push(t); '
                                                'return t; },\n')]}
NEW = {'monitor_server/widget/test_scalp_fleet_lock.mjs': '// monitor_server/widget/test_scalp_fleet_lock.mjs — ── FLEET_LOCK_20261225 ── (TD-351) '
                                                    'TC-WIDGET-0031..0035\n'
                                                    "// The Fleet widget on the iPhone's Lock Screen: ScalpFleet.js in the rectangular, inline and "
                                                    'circular sizes, which iOS draws in one colour.\n'
                                                    '// Run in node on a stand-in for Scriptable (fake_scriptable.mjs).   node '
                                                    'monitor_server/widget/test_scalp_fleet_lock.mjs\n'
                                                    'import { run, texts } from "./fake_scriptable.mjs";\n'
                                                    'let ok = 0; const bad = [];\n'
                                                    'const check = (id, pass, what, extra) => { pass ? ok++ : bad.push(id); console.log(`  ${pass ? '
                                                    '"PASS" : "FAIL"}  ${id} ${what}${pass ? "" : "  [" + JSON.stringify(extra).slice(0, 500) + '
                                                    '"]"}`); };\n'
                                                    'const T = Date.UTC(2026, 11, 23, 8, 0) / 1000;             // 23 Dec 2026, 13:30 IST, a '
                                                    'Wednesday\n'
                                                    'const base = { ok: true, now: T, day: "2026-12-23", totals: { mtm: -7842.25, realised: '
                                                    '-11865.75, unrealised: 4023.5, open_legs: 7, online: 1, machines: 1 },\n'
                                                    '  series: [[560, 1500], [810, -7842.25]], attention: [], attention_count: 0,\n'
                                                    '  machines: [{ label: "Dhivakar VPS", status: "ok", status_text: "Online", last_seen: T, kite: '
                                                    '"ok", mtm: -7842.25, open_legs: 7, problem: false }],\n'
                                                    '  strategies: [{ name: "Icefield", mtm: -8391.5, open_legs: 5 }] };\n'
                                                    'const day = (totals, o = {}) => ({ ...base, ...o, totals: { ...base.totals, ...totals } });\n'
                                                    'const REC = "accessoryRectangular", INL = "accessoryInline", CIR = "accessoryCircular", ALL = '
                                                    '[REC, INL, CIR];\n'
                                                    'const on = (family, body = base, o = {}) => run({ answer: body instanceof Error ? body : { '
                                                    'status: 200, body }, family, ...o });\n'
                                                    'const nodes = n => n.kind === "text" ? [n] : n.kind === "stack" || n.kind === "widget" ? '
                                                    'n.children.flatMap(nodes) : [];\n'
                                                    'const said = async (family, body, o) => texts((await on(family, body, o)).widget).join("|");\n'
                                                    '\n'
                                                    'let r = await on(REC), t = texts(r.widget);\n'
                                                    'check("TC-WIDGET-0031", t.join("|") === "Fleet MTM|13:30|\\u2212\\u20B97,842|7 open legs '
                                                    '\\u00B7 1/1 online" && nodes(r.widget)[2].font.size >= 20 && nodes(r.widget).every(n => '
                                                    'n.font.size >= 12 && n.lineLimit === 1)\n'
                                                    '  && r.widget.backgroundColor === null && JSON.stringify(r.widget.padding) === "[0,0,0,0]" && '
                                                    'r.widget.url === "https://139-59-8-202.sslip.io/" && r.widget.refreshAfterDate\n'
                                                    '  && r.requests.length === 1 && r.requests[0].headers.Authorization === "Bearer swt_test" && '
                                                    'r.alerts.length === 0,\n'
                                                    '  "rectangular Lock Screen size: the time, the fleet\'s MTM at 20 points or more, open legs and '
                                                    'machines online, each on one line; it uses the key already on the iPhone", [t, '
                                                    'r.widget.padding]);\n'
                                                    '\n'
                                                    'const inl = await on(INL), cir = await on(CIR);\n'
                                                    'check("TC-WIDGET-0032", texts(inl.widget).join("|") === "Fleet \\u2212\\u20B97,842 \\u00B7 '
                                                    '13:30" && texts(cir.widget).join("|") === "\\u22127.8K|13:30" && '
                                                    'cir.widget.addAccessoryWidgetBackground === true\n'
                                                    '  && nodes(cir.widget).every(n => n.middle && n.minimumScaleFactor < 1) && '
                                                    '!inl.widget.addAccessoryWidgetBackground && !r.widget.addAccessoryWidgetBackground,\n'
                                                    '  "inline size: one line with the figure and its time; circular size: the figure in thousands '
                                                    'and the time, centred on the round background", [texts(inl.widget), texts(cir.widget)]);\n'
                                                    '\n'
                                                    'const amounts = [925, -925, 9925.4, 99999.6, 125430, -1254300, 0];\n'
                                                    'const round = await Promise.all(amounts.map(async mtm => texts((await on(CIR, day({ mtm '
                                                    '}))).widget)[0]));\n'
                                                    'const wide = await Promise.all(amounts.map(async mtm => texts((await on(REC, day({ mtm '
                                                    '}))).widget)[2]));\n'
                                                    'const tints = (await Promise.all(ALL.flatMap(f => [on(f), on(f, day({ mtm: 900, online: 5, '
                                                    'machines: 6 })), on(f, day({ mtm: 0 }, { attention_count: 2 })), on(f, base, { key: null '
                                                    '})])))\n'
                                                    '  .flatMap(x => nodes(x.widget).map(n => n.textColor.hex));\n'
                                                    'check("TC-WIDGET-0033", JSON.stringify(round) === JSON.stringify(["+925", "\\u2212925", '
                                                    '"+9.9K", "+1.00L", "+1.25L", "\\u221212.54L", "0"])\n'
                                                    '  && JSON.stringify(wide) === JSON.stringify(["+\\u20B9925", "\\u2212\\u20B9925", '
                                                    '"+\\u20B99,925", "+\\u20B91.00L", "+\\u20B91.25L", "\\u2212\\u20B912.54L", "\\u20B90"])\n'
                                                    '  && tints.length > 20 && tints.every(c => c === "#FFFFFF" || c === "#AFA9CC"),\n'
                                                    '  "one colour only: a gain always has its plus and a loss its minus, in thousands or lakhs when '
                                                    'long; nothing is said by green, red or amber", [round, wide, [...new Set(tints)]]);\n'
                                                    '\n'
                                                    'const files = {}; await on(REC, base, { files });\n'
                                                    'const late = { files, now: (T + 1800) * 1000 }, off = new Error("offline");\n'
                                                    'const old = [await said(REC, off, late), await said(INL, off, late), await said(CIR, off, '
                                                    'late)], next = await Promise.all(ALL.map(f => said(f, off, { files, now: (T + 86400) * 1000 '
                                                    '})));\n'
                                                    'const two = await said(REC, day({ mtm: 500 }, { attention_count: 2 })), nokey = await '
                                                    'Promise.all(ALL.map(f => on(f, base, { key: null })));\n'
                                                    'check("TC-WIDGET-0034", JSON.stringify(old) === JSON.stringify(["Fleet '
                                                    'MTM|\\u2212\\u20B97,842|Old, from 13:30", "Fleet \\u2212\\u20B97,842 \\u00B7 old, 13:30", '
                                                    '"\\u22127.8K|old"])\n'
                                                    '  && next.every(x => !x.includes("7,842") && !x.includes("7.8K")) && next[0].includes("No '
                                                    'figures") && next[1] === "Fleet: No figures" && next[2] === "Fleet|none"\n'
                                                    '  && two === "Fleet MTM|13:30|+\\u20B9500|2 need attention" && nokey.every(x => '
                                                    'x.requests.length === 0 && x.alerts.length === 0)\n'
                                                    '  && nokey.map(x => texts(x.widget).join("|")).join("~") === "Fleet MTM|Add the key|Open in '
                                                    'Scriptable~Fleet: Add the key~Fleet|no key",\n'
                                                    '  "figures that stopped coming in say they are old, in every size; never yesterday\'s; what '
                                                    'needs attention is named; with no key it says so and asks nobody", [old, next, two]);\n'
                                                    '\n'
                                                    'const home = await Promise.all(["small", "medium", "large"].map(f => on(f))), carLock = await '
                                                    'on(REC, base, { name: "Scalp Fleet Car" }), carHome = await on("small", base, { name: "Scalp '
                                                    'Fleet Car" });\n'
                                                    'const app = await on(null);\n'
                                                    'check("TC-WIDGET-0035", home.every(x => x.widget.backgroundColor.hex === "#120C26" && '
                                                    'JSON.stringify(x.widget.padding) === "[14,16,14,16]" && !x.widget.addAccessoryWidgetBackground '
                                                    '&& nodes(x.widget).every(n => !n.middle))\n'
                                                    '  && texts(home[0].widget).join("|") === "Fleet MTM|1/1 online|\\u2212\\u20B97,842|7 open '
                                                    'legs|At 13:30" && texts(carLock.widget).join("|") === t.join("|") && '
                                                    'JSON.stringify(carHome.widget.padding) === "[10,10,10,10]" && app.widget.presented === '
                                                    '"large",\n'
                                                    '  "the Home Screen sizes and the car version are as they were; a Lock Screen size gives the '
                                                    'Lock Screen version under any name", [texts(home[0].widget), texts(carLock.widget), '
                                                    'carHome.widget.padding]);\n'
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
    home = tempfile.mkdtemp(prefix="fleet_lock_")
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
print(f"ok {FENCE} applied. Next: commit the changed files and this script, then save ScalpFleet.js in Scriptable on the iPhone as Scalp Fleet.js and Scalp Fleet Car.js.")
