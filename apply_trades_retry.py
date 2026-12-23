#!/usr/bin/env python3
# apply_trades_retry.py — fence TRADES_RETRY_20261223 (TD-328, DEF-241, DEF-242)
# 23 Dec 2026: with the backend answering an error, the Trades page asked again at once instead of every 10 seconds, and
# every failure added a "Load Failed" pop-up (213 requests in 5 s, 2,150 pop-ups). Cause: ToastProvider made a new `toast`
# object on every pop-up, and the page's loader depends on it: failure -> pop-up -> new object -> load again.
# The alert check depends on the same object: every pop-up that came or went started a second check, and an alert that
# landed while the first was still out was shown, and heard, twice (DEF-242).
#   1. ToastNotifications.jsx: one `toast` object for good.
#   2. PaperTrades.jsx: one message per outage; the last good trades stay on the page and the header says "Not updating
#      since ..."; a first load that fails says "Trades could not be loaded", not "No trades today".
#   3. NotificationProvider.jsx: an entry or exit tells the Trades page to reload at once. Before, that happened only as a
#      side effect of the fault.
# With a good answer the page looks the same as before.
# Tests: frontend/scripts/test_trades_load.mjs TC-TRADES-0001..0006, plus the Fleet sounds and standard-view suites.
# Run: python3 apply_trades_retry.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "TRADES_RETRY_20261223"
PARENTS = {"frontend/src/components/ToastNotifications.jsx": "THEME_PHASE2A_20260831",
           "frontend/src/context/NotificationProvider.jsx": "THEME_THALAPATHY_20260906",
           "frontend/src/pages/PaperTrades.jsx": "OFF_HIDDEN_20261117"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_trades_retry.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["frontend/scripts/test_trades_load.mjs", "frontend/scripts/test_fleet_sounds.mjs", "frontend/scripts/test_standard_view.mjs"]
EDITS = {
 'frontend/src/components/ToastNotifications.jsx': [
  ('import { createContext, useContext, useState, useCallback } from "react";\n',
   'import { createContext, useContext, useState, useCallback, useMemo } from "react";\n'),
  ('  const toast = {\n',
   '  // ── TRADES_RETRY_20261223 ── (DEF-241) one object for good: a new one per pop-up restarted every loader and poller\n  // that depends on it\n  const toast = useMemo(() => ({\n'),
  ('    custom: (options) => addToast(options),\n  };\n',
   '    custom: (options) => addToast(options),\n  }), [addToast]);\n'),
 ],
 'frontend/src/context/NotificationProvider.jsx': [
  ('              for (const evt of events) fireEvent(evt);\n',
   '              for (const evt of events) fireEvent(evt);\n              // ── TRADES_RETRY_20261223 ── the Trades page reloads its list on a trade event\n              if (events.some((e) => (e.event_type || "").toUpperCase() !== "ALERT")) window.dispatchEvent(new Event("scalp:trade"));\n'),
 ],
 'frontend/src/pages/PaperTrades.jsx': [
  ('  const [lastUpdate,  setLastUpdate]  = useState(Date.now());\n',
   '  // ── TRADES_RETRY_20261223 ── (DEF-241) lastUpdate: the last good answer, null before the first; loadFailed: the last try failed\n  const [lastUpdate,  setLastUpdate]  = useState(null);\n  const [loadFailed,  setLoadFailed]  = useState(false);\n'),
  ('      setLastUpdate(Date.now());\n',
   '      setLastUpdate(Date.now());\n      setLoadFailed(false);\n'),
  ('      setPaperTrades({ open: [], closed: [] });\n      toast.error("Load Failed", "Could not load paper trades");\n',
   '      setLoadFailed(true);   // the last good trades stay on the page\n'),
  ('  }, [toast]);\n',
   '  }, []);\n\n  useEffect(() => {          // one message per outage, not one per try\n    if (loadFailed) toast.error("Load Failed", "Could not load paper trades");\n  }, [loadFailed, toast]);\n'),
  ('    return () => { clearInterval(t1); clearInterval(t2); };\n',
   '    window.addEventListener("scalp:trade", loadPaperTrades);   // sent by NotificationProvider on an entry or exit\n    return () => { clearInterval(t1); clearInterval(t2); window.removeEventListener("scalp:trade", loadPaperTrades); };\n'),
  ('                color:      updatePulse ? colors.success    : colors.text.muted,\n',
   '                color:      loadFailed ? colors.danger   : updatePulse ? colors.success   : colors.text.muted,\n'),
  ('                background: updatePulse ? colors.successBg  : colors.bg.tertiary,\n                border:    `1px solid ${updatePulse ? alpha(colors.success, 31) : colors.border.dark}`,\n',
   '                background: loadFailed ? colors.dangerBg : updatePulse ? colors.successBg : colors.bg.tertiary,\n                border:    `1px solid ${loadFailed ? alpha(colors.danger, 31) : updatePulse ? alpha(colors.success, 31) : colors.border.dark}`,\n'),
  ('                  background: updatePulse ? colors.success : colors.text.muted,\n',
   '                  background: loadFailed ? colors.danger : updatePulse ? colors.success : colors.text.muted,\n'),
  ('                {new Date(lastUpdate).toLocaleTimeString("en-IN", {\n',
   '                {loadFailed && (lastUpdate ? "Not updating since " : "Not loaded")}\n                {lastUpdate && new Date(lastUpdate).toLocaleTimeString("en-IN", {\n'),
  ('                title={datePreset === "today" && stratFilter === "ALL" ? "No trades today" : "No trades in this period"}\n                description="Adjust your date range or strategy filter."\n',
   '                title={!lastUpdate ? "Trades could not be loaded"\n                  : datePreset === "today" && stratFilter === "ALL" ? "No trades today" : "No trades in this period"}\n                description={!lastUpdate ? "Scalp tries again every 10 seconds." : "Adjust your date range or strategy filter."}\n'),
  ('                datePreset === "today" && stratFilter === "ALL"\n',
   '                !lastUpdate\n                  ? "Trades could not be loaded"\n                  : datePreset === "today" && stratFilter === "ALL"\n'),
  ('                datePreset === "today"\n',
   '                !lastUpdate\n                  ? "Scalp tries again every 10 seconds."\n                  : datePreset === "today"\n'),
 ],
}
NEW = {
 'frontend/scripts/test_trades_load.mjs': '/* eslint-env node, es2020 */\n// frontend/scripts/test_trades_load.mjs — ── TRADES_RETRY_20261223 ── (DEF-241) TC-TRADES-0001…0006\n//\n// How the Trades page loads its list, and what a pop-up does to it. The REAL PaperTrades page, NotificationProvider and\n// ToastProvider, bundled with esbuild, in jsdom against a fake app backend and a fake clock (30 s run in under a second).\n//   node frontend/scripts/test_trades_load.mjs\n// Needs frontend/node_modules (react, react-dom, react-router-dom, jsdom, esbuild).\nimport { createRequire } from "module";\nimport path from "path";\nimport { fileURLToPath } from "url";\n\nconst here = path.dirname(fileURLToPath(import.meta.url));\nconst SRC = path.join(here, "..", "src");\nconst require = createRequire(path.join(here, "..", "package.json"));\nconst { JSDOM, VirtualConsole } = require("jsdom");\nconst esbuild = require("esbuild");\n\nlet pass = 0, fail = 0;\nconst ok = (c, m) => { if (!c) throw new Error(m); };\nasync function tc(id, name, fn) {\n  try { await fn(); pass++; console.log(`  ✓ ${id} ${name}`); }\n  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); }\n}\n\nconst built = esbuild.buildSync({\n  stdin: { contents: `\nimport { createRoot } from "react-dom/client";\nimport { HashRouter } from "react-router-dom";\nimport { ToastProvider } from "./components/ToastNotifications.jsx";\nimport { MarketDataProvider } from "./context/MarketDataContext.jsx";\nimport { NotificationProvider } from "./context/NotificationProvider.jsx";\nimport PaperTrades from "./pages/PaperTrades.jsx";\nconst HEALTH = { backendUp: true, zerodhaConnected: true };\nexport function mount(el) {\n  const r = createRoot(el);\n  r.render(<HashRouter><ToastProvider><MarketDataProvider><NotificationProvider health={HEALTH}><PaperTrades />\n    </NotificationProvider></MarketDataProvider></ToastProvider></HashRouter>);\n  return () => r.unmount();\n}`, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },\n  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },\n  define: { "process.env.NODE_ENV": \'"production"\' }, logLevel: "error", drop: ["console"],\n});\n\nconst dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://127.0.0.1:47321/", pretendToBeVisual: true, virtualConsole: new VirtualConsole() });\nconst W = dom.window;\nW.matchMedia = (q) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });\nfor (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "CustomEvent", "getComputedStyle", "requestAnimationFrame",\n  "cancelAnimationFrame", "localStorage", "sessionStorage", "matchMedia", "location", "history"]) {\n  Object.defineProperty(globalThis, k, { value: k === "window" ? W : W[k], configurable: true, writable: true });\n}\n\n// ── the clock: waits of 500 ms or more, and every interval, run when a test moves the time on ──\nconst real = { st: globalThis.setTimeout, ct: globalThis.clearTimeout };\nconst sleep = (ms) => new Promise((r) => real.st(r, ms));\nlet NOW = 0, T = [], tid = 1e6;\nconst later = (fn, ms, every) => { const id = ++tid; T.push({ id, at: NOW + ms, every, fn }); return id; };\nglobalThis.setTimeout = W.setTimeout = (fn, ms = 0, ...a) => (ms >= 500 ? later(() => fn(...a), ms, 0) : real.st(fn, ms, ...a));\nglobalThis.setInterval = W.setInterval = (fn, ms, ...a) => later(() => fn(...a), ms, ms);\nglobalThis.clearTimeout = W.clearTimeout = globalThis.clearInterval = W.clearInterval = (id) => { T = T.filter((x) => x.id !== id); real.ct(id); };\n// answers arrive and React draws: wait until nothing new was asked, answered or drawn for a few rounds, however busy the machine is\nlet WORK = 0;\nasync function settle() {\n  for (let quiet = 0, seen = WORK, i = 0; quiet < 6 && i < 600; i++) {\n    await sleep(2); await new Promise((r) => { const c = new MessageChannel(); c.port1.onmessage = () => { c.port1.close(); r(); }; c.port2.postMessage(0); });\n    quiet = WORK === seen ? quiet + 1 : 0; seen = WORK;\n  }\n}\nasync function advance(ms) {\n  const end = NOW + ms;\n  for (;;) {\n    const next = Math.min(end, ...T.map((x) => x.at));\n    NOW = Math.max(NOW, next);\n    const due = T.filter((x) => x.at <= NOW);\n    if (!due.length) break;\n    T = T.filter((x) => !due.includes(x) || x.every);\n    due.forEach((x) => { if (x.every) x.at = NOW + x.every; x.fn(); });\n    await settle();\n  }\n  await settle();\n}\n\n// ── the fake app backend ──\nconst day = new Date(); day.setHours(10, 0, 0, 0);\nconst row = (id, symbol) => ({ paper_trade_id: id, symbol, strategy_name: "TMA_V2", state: "OPEN", entry_time: Math.floor(day / 1000), entry_price: 100, qty: 65 });\nconst S = {};\nglobalThis.fetch = W.fetch = async (url) => {\n  const p = new URL(url).pathname;\n  S.calls.push(p);\n  WORK++;\n  if (S.calls.length > 3000) return new Promise(() => {});   // the old loop would never end: stop answering\n  if (p === "/paper_trades") {\n    if (S.down) return { ok: false, status: 500, json: async () => ({}) };\n    return { ok: true, status: 200, json: async () => ({ open: S.rows, closed: [] }) };\n  }\n  if (p === "/api/app/events") {\n    const after = Number(new URL(url).searchParams.get("after"));\n    if (S.hold) await S.hold;\n    const events = after < 0 ? [] : S.events.filter((e) => e.id > after);\n    return { ok: true, status: 200, json: async () => ({ events, latest_id: S.events.length ? S.events[S.events.length - 1].id : 0 }) };\n  }\n  return { ok: false, status: 404, json: async () => ({}) };\n};\nconst calls = (p) => S.calls.filter((x) => x === p).length;\nconst text = () => document.body.textContent;\nconst count = (s) => text().split(s).length - 1;\nconst mod = { exports: {} };\nnew Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);\n\nasync function page(state, fn) {\n  Object.assign(S, { calls: [], down: false, rows: [], events: [], hold: null }, state);\n  NOW = 0; T = [];\n  const el = document.body.appendChild(document.createElement("div"));\n  const drawn = new W.MutationObserver(() => { WORK++; }); drawn.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true });\n  const stop = mod.exports.mount(el);\n  try { await settle(); await settle(); await fn(); } finally { stop(); el.remove(); drawn.disconnect(); await settle(); }\n}\n\nawait tc("TC-TRADES-0001", "while the trades cannot be loaded, the page asks once every 10 s: 4 requests in 30 s", async () => {\n  await page({ down: true }, async () => {\n    await advance(30_000);\n    ok(calls("/paper_trades") === 4, `${calls("/paper_trades")} requests in 30 s`);\n  });\n});\n\nawait tc("TC-TRADES-0002", "one Load Failed message for one outage, however long; a new outage after a good answer gives a new one", async () => {\n  await page({ down: true }, async () => {\n    ok(count("Load Failed") === 1, `${count("Load Failed")} messages at the start`);\n    await advance(9_000);\n    ok(count("Load Failed") === 0, "the message did not go after 5 s");\n    await advance(2_000);\n    ok(count("Load Failed") === 0, "the second failure gave a second message");\n    S.down = false; await advance(10_000);\n    S.down = true; await advance(10_000);\n    ok(count("Load Failed") === 1, `${count("Load Failed")} messages in the second outage`);\n  });\n});\n\nawait tc("TC-TRADES-0003", "a failed refresh keeps the last trades on the page and the header says Not updating since …; "\n  + "the next good answer clears it", async () => {\n  await page({ rows: [row("a", "NIFTY26DEC25500CE")] }, async () => {\n    ok(count("NIFTY26DEC25500CE") > 0, "the open trade is not on the page");\n    ok(count("Not updating") === 0, "Not updating shown while it updates");\n    S.down = true; await advance(10_000);\n    ok(count("NIFTY26DEC25500CE") > 0, "the open trade went away when a refresh failed");\n    ok(count("Not updating since") === 1, "the header does not say Not updating since");\n    S.down = false; await advance(10_000);\n    ok(count("Not updating") === 0, "Not updating still shown after a good answer");\n  });\n});\n\nawait tc("TC-TRADES-0004", "a first load that fails says the trades could not be loaded, never No trades today", async () => {\n  await page({ down: true }, async () => {\n    ok(count("No trades today") === 0, "the page says No trades today");\n    ok(count("Trades could not be loaded") === 1, "the page does not say the trades could not be loaded");\n    S.down = false; await advance(10_000);\n    ok(count("Trades could not be loaded") === 0 && count("No trades today") === 1, "a good, empty answer does not say No trades today");\n  });\n});\n\nawait tc("TC-TRADES-0005", "a pop-up that comes or goes leaves the alert check alone (one request every 3 s), and an alert that "\n  + "lands while a pop-up closes is reported once", async () => {\n  const alert = (id, message) => ({ id, ts: 0, event_type: "ALERT", severity: "warning", code: "TEST", message });\n  await page({}, async () => {\n    await advance(3_000);\n    S.events.push(alert(1, "First alert"));\n    await advance(3_000);                                    // t = 6 s: the pop-up shows, for 8 s\n    ok(count("First alert") === 1, "the first alert is not shown");\n    const n = calls("/api/app/events");\n    await advance(5_000);                                    // t = 11 s\n    let go; S.hold = new Promise((r) => { go = r; });\n    await advance(1_000);                                    // t = 12 s: a request goes out and stays out …\n    await advance(2_500);                                    // … while the pop-up closes (t = 14 s)\n    S.events.push(alert(2, "Second alert"));\n    S.hold = null; go(); await settle(); await settle();\n    ok(count("First alert") === 0, "the first pop-up did not close");\n    ok(count("Second alert") === 1, `the second alert is reported ${count("Second alert")} times`);\n    ok(calls("/api/app/events") - n <= 3, `${calls("/api/app/events") - n} requests in 8.5 s`);\n  });\n});\n\nawait tc("TC-TRADES-0006", "a trade reported by the app reloads the list at once, not at the next 10 s; an alert does not", async () => {\n  await page({}, async () => {\n    await advance(1_000);\n    S.rows = [row("b", "NIFTY26DEC25600PE")];\n    S.events.push({ id: 1, ts: 0, event_type: "ENTER", strategy_id: "TMA_V2", symbol: "X", mode: "paper", entry_price: 100 });\n    await advance(2_000);                                    // t = 3 s: the event arrives\n    ok(calls("/paper_trades") === 2 && count("NIFTY26DEC25600PE") > 0, `${calls("/paper_trades")} loads; the new trade is not on the page`);\n    S.events.push({ id: 2, ts: 0, event_type: "ALERT", severity: "warning", code: "TEST", message: "x" });\n    await advance(4_000);\n    ok(calls("/paper_trades") === 2, "an alert reloaded the list");\n  });\n});\n\nconsole.log(`\\n${pass} passed, ${fail} failed`);\nprocess.exit(fail ? 1 : 0);\n',
}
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
    home = tempfile.mkdtemp(prefix="trades_retry_")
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
print(f"ok {FENCE} applied. The Trades page asks every 10 seconds, whatever the answer. Build the frontend, then commit the changed files and this script.")
