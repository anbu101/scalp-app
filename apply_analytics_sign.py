#!/usr/bin/env python3
# apply_analytics_sign.py — fence ANALYTICS_SIGN_20261222 (DEF-237, TD-322)
# 22 Dec 2026. Analytics showed a loss with two minus signs ("−−₹7,790"). fmtInr carries its own minus since
# UI_ROLES_20261215, and four lines (headline, P&L before charges card and its small line, the condor "banked"
# line) still added one. They now add only the "+" of a profit, like the rest of the page. Display only.
# Tests: frontend/scripts/test_analytics_sign.mjs (TC-ANSIGN-0001..0003); test_standard_view.mjs is run as well.
# Run: python3 apply_analytics_sign.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "ANALYTICS_SIGN_20261222"
PARENTS = {"frontend/src/pages/Analytics.jsx": "UI_ROLES_20261215"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_analytics_sign.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["frontend/scripts/test_analytics_sign.mjs", "frontend/scripts/test_standard_view.mjs"]
EDITS = {
 'frontend/src/pages/Analytics.jsx': [('({condorRealizedBanked >= 0 ? "+" : "−"}{fmtInr(condorRealizedBanked)} banked on closed legs)', '({condorRealizedBanked >= 0 ? "+" : ""}{fmtInr(condorRealizedBanked)} banked on closed legs)'), ('P&L before charges: ${metrics.totalPnL >= 0 ? "+" : "−"}${fmtInr(metrics.totalPnL)} · after charges: ${metrics.netAfterCharges >= 0 ? "+" : "−"}${fmtInr(metrics.netAfterCharges)}`   /* ', 'P&L before charges: ${metrics.totalPnL >= 0 ? "+" : ""}${fmtInr(metrics.totalPnL)} · after charges: ${metrics.netAfterCharges >= 0 ? "+" : ""}${fmtInr(metrics.netAfterCharges)}`   /* ── ANALYTICS_SIGN_20261222 ── fmtInr carries the minus · '), ('                value={`${metrics.totalPnL >= 0 ? "+" : "−"}${fmtInr(metrics.totalPnL)}`}\n', '                value={`${metrics.totalPnL >= 0 ? "+" : ""}${fmtInr(metrics.totalPnL)}`}\n'), (' · After ${metrics.netAfterCharges >= 0 ? "+" : "−"}${fmtInr(metrics.netAfterCharges)}`}\n', ' · After ${metrics.netAfterCharges >= 0 ? "+" : ""}${fmtInr(metrics.netAfterCharges)}`}\n')],
}
NEW = {
 'frontend/scripts/test_analytics_sign.mjs': '// frontend/scripts/test_analytics_sign.mjs — ── ANALYTICS_SIGN_20261222 ── (DEF-237, TD-322) TC-ANSIGN-0001…0003\n// Analytics showed a loss with two minus signs ("−−₹7,790"): fmtInr carries the minus, callers add only "+".\n//   node frontend/scripts/test_analytics_sign.mjs\nimport { readFileSync } from "node:fs";\nimport { dirname, join } from "node:path";\nimport { fileURLToPath } from "node:url";\n\nconst src = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "src", "pages", "Analytics.jsx"), "utf8");\nlet fails = 0, passes = 0;\nconst check = (name, cond, detail = "") => {\n  if (cond) { passes++; console.log("  PASS  " + name); }\n  else { fails++; console.log("  FAIL  " + name + "  [" + detail + "]"); }\n};\nconst fmtInr = new Function(`${src.match(/function fmtInr\\(v\\) \\{[\\s\\S]*?\\n\\}/)[0]}; return fmtInr;`)();\nconst evalWith = (expr, metrics) => new Function("metrics", "fmtInr", `return ${expr};`)(metrics, fmtInr);\nconst m = (pnl, net) => ({ totalTrades: 5, totalPnL: pnl, netAfterCharges: net, totalCharges: 295, chargesEst: true });\n\nconst head = src.match(/`\\$\\{metrics\\.totalTrades\\} closed · P&L before charges:[^`]*`/)[0];\nconst card = src.slice(src.indexOf(\'label="P&L before charges"\'));\nconst value = card.match(/value=\\{(`[^`]*`)\\}/)[1], sub = card.match(/sub=\\{(`[^`]*`)\\}/)[1];\n\ncheck("TC-ANSIGN-0001 a loss has one minus: headline", evalWith(head, m(-7790, -8085)) === "5 closed · P&L before charges: −₹7,790 · after charges: −₹8,085", evalWith(head, m(-7790, -8085)));\ncheck("TC-ANSIGN-0001 a loss has one minus: card and its small line",\n  evalWith(value, m(-7790, -8085)) === "−₹7,790" && evalWith(sub, m(-7790, -8085)) === "Charges ≈₹295 · After −₹8,085", evalWith(sub, m(-7790, -8085)));\ncheck("TC-ANSIGN-0002 a profit keeps its plus, also when charges turn it into a loss",\n  evalWith(value, m(200, -95)) === "+₹200" && evalWith(sub, m(200, -95)) === "Charges ≈₹295 · After −₹95"\n  && evalWith(head, m(7790, 7495)) === "5 closed · P&L before charges: +₹7,790 · after charges: +₹7,495", evalWith(sub, m(200, -95)));\nconst doubled = src.split("\\n").map((l, i) => [i + 1, l])\n  .filter(([, l]) => /["\'][−-]["\']\\s*\\}\\s*\\$?\\{fmtInr\\((?!Math\\.abs)/.test(l) || /[−-]\\$?\\{fmtInr\\((?!Math\\.abs)/.test(l));\ncheck("TC-ANSIGN-0003 nowhere on the page does a caller add its own minus to a signed amount (the condor \'banked\' line too)",\n  doubled.length === 0, "line(s) " + doubled.map((x) => x[0]).join(", "));\n\nconsole.log(`\\n${passes} passed, ${fails} failed`);\nprocess.exit(fails ? 1 : 0);\n',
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
    home = tempfile.mkdtemp(prefix="analytics_sign_")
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
print(f"ok {FENCE} applied. Commit the changed files under backend/ and frontend/ (and their desktop/src-tauri copies) and this script.")
