#!/usr/bin/env python3
# apply_slip_words.py — fence SLIP_WORDS_20261229 (TD-420, DEF-407)
# 29 Dec 2026: the slippage message says an order's slippage beside what is planned for it: "₹23. The backtest counts ₹40, so ₹17 better than
# planned". Until now it said "worse than the backtest's" also when the cost was well inside what the backtest takes off. Beacon and Sphinx:
# "the backtest counts" (their backtests do); the NIFTY strategies: "our limit" (their backtests take off nothing). Words only: no figure,
# no verdict rule and no order code changes.
# Run: python3 apply_slip_words.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'SLIP_WORDS_20261229'
PARENTS = {'backend/app/trust/trust_words.py': 'SLIP_REPORT_20261229', 'backend/app/trust/trust_core.py': 'LIVE_FILL_20261229'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_slip_words.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/trust/test_trust_plain.py', 'backend/app/trust/test_trust_bridge.py', 'backend/app/trust/test_trust_view.py', 'backend/app/event_bus/test_alert_words.py']
EDITS = {
    'backend/app/trust/test_trust_bridge.py': [
        ('check("TC-TRUST-0077", "the report names the strategy, the price of an order and the result of a day, never the machine",\n      "VPS test" not in sent[0] and "Timberwolf" in sent[0] and "Price of an order: ₹23 worse" in sent[0] and "Result of a day: " in sent[0], sent[0])\n',
         'check("TC-TRUST-0077", "the report names the strategy, the slippage of an order and the result of a day, never the machine",\n      "VPS test" not in sent[0] and "Timberwolf" in sent[0] and "Slippage per order: ₹23. Our limit is ₹32, so ₹9 under it" in sent[0] and "Result of a day: " in sent[0], sent[0])\n'),
        ('      "Price of an order: ₹22 worse than the backtest\'s (we allow ₹32)\\nResult of a day: ₹127 less than the backtest" in line, line)\n',
         '      "Slippage per order: ₹22. Our limit is ₹32, so ₹10 under it\\nResult of a day: ₹127 less than the backtest" in line, line)\n'),
        ('      "Icefield\\n⏳ Too early to judge: 8 of 30 orders, 2 of 10 days\\nPrice of an order: ₹15 better" in line, line)\n',
         '      "Icefield\\n⏳ Too early to judge: 8 of 30 orders, 2 of 10 days\\nSlippage per order: none, our price was ₹15 better. Our limit is ₹32" in line, line)\n'),
    ],
    'backend/app/trust/test_trust_plain.py': [
        ('      and "₹24 worse than the backtest\'s (we allow ₹40)" in t and "₹764 more than the backtest" in t and "₹355 less than the backtest" in t)\n',
         '      and "₹24. The backtest counts ₹40, so ₹16 better than planned" in t and "₹58. Our limit is ₹32, so ₹26 over it" in t and "₹764 more than the backtest" in t and "₹355 less than the backtest" in t)\ncheck("TC-TRUST-0130", "slippage beside what is planned for it, never as worse than the backtest: under, over, just as planned, a better price",\n      [TW.slippage(*a) for a in (("SNX_V1", 0.4), ("BB_V3", 3.0), ("SNX_V1", 2.0), ("VET_V1", 1.18), ("IC_V4", -0.04))] == [\n          "₹8. The backtest counts ₹40, so ₹32 better than planned", "₹90. The backtest counts ₹60, so ₹30 worse than planned",\n          "₹40. The backtest counts ₹40, so just as planned", "₹77. Our limit is ₹32, so ₹45 over it", "none, our price was ₹3 better. Our limit is ₹32"]\n      and "backtest\'s" not in t)      # ── SLIP_WORDS_20261229 ──\n'),
        ('      not re.search(r"lot-session|fills|early:|live − backtest|CRITICAL|VPS|slippage|VET_V1|SNX|unit|leg", t), t)\n',
         '      not re.search(r"lot-session|fills|early:|live − backtest|CRITICAL|VPS|VET_V1|SNX|unit|leg", t), t)\n'),
    ],
    'backend/app/trust/test_trust_view.py': [
        ('      and "Price of an order so far: ₹22 worse" in w and "300" not in w, w)\n',
         '      and "Slippage per order so far: ₹22. Our limit is ₹32, so ₹10 under it" in w and "300" not in w, w)\n'),
    ],
    'backend/app/trust/trust_words.py': [
        ('def _price(per_lot: float) -> str:\n    if round(per_lot) == 0:\n        return "the same as the backtest\'s"\n    return f"{_amount(per_lot)} {\'worse\' if per_lot > 0 else \'better\'} than the backtest\'s"\n',
         'def slippage(sid: str, per_unit: float) -> str:\n    """── SLIP_WORDS_20261229 ── (TD-420) An order\'s slippage and what was planned for it. Beacon\'s and Sphinx\'s backtests take it off\n    every price themselves; the backtests of the NIFTY strategies take off nothing, so for them it is our own limit."""\n    lot = TC.lot_units(sid)\n    cost, plan = round(per_unit * lot), round(TC.plan_of(sid) * lot)\n    counted = TC.family(sid) in TC.PLAN\n    said = f"The backtest counts {_amount(plan)}" if counted else f"Our limit is {_amount(plan)}"\n    if cost < 0:\n        return f"none, our price was {_amount(cost)} better. {said}"\n    if cost == plan:\n        return f"{_amount(cost)}. {said}, so just as planned"\n    if counted:\n        return f"{_amount(cost)}. {said}, so {_amount(plan - cost)} {\'better\' if cost < plan else \'worse\'} than planned"\n    return f"{_amount(cost)}. {said}, so {_amount(plan - cost)} {\'under\' if cost < plan else \'over\'} it"\n'),
        ('        return "✅ Good: orders cost no more than we allow"\n',
         '        return "✅ Good: slippage is within the plan"\n'),
        ('        return "❌ Bad: orders cost more than we allow"\n    return "➖ Not clear yet: close to what we allow"\n',
         '        return "❌ Bad: slippage is more than planned"\n    return "➖ Not clear yet: slippage is close to the plan"\n'),
        ('        lot, plan, out = TC.lot_units(sid), TC.plan_of(sid), []\n',
         '        out: List[str] = []\n'),
        ('            out += [verdict(S, plan), f"Price of an order: {_price(S[\'value\'] * lot)} (we allow {_amount(plan * lot)})"]\n',
         '            out += [verdict(S, TC.plan_of(sid)), f"Slippage per order: {slippage(sid, S[\'value\'])}"]\n'),
        ('            "Price of an order: what we really paid or got, against the price the backtest uses for the same order.",\n',
         '            "Slippage per order: how much worse our real price was than the market price at the planned time. The backtests of Beacon and "\n            "Sphinx already take off an amount for it. The other backtests take off nothing, so there we set a limit.",\n'),
        ('            out.append(f"Price of an order so far: {_price(S[\'value\'] * TC.lot_units(sid))} (we allow {_amount(TC.plan_of(sid) * TC.lot_units(sid))})")\n',
         '            out.append(f"Slippage per order so far: {slippage(sid, S[\'value\'])}")\n'),
    ],
}
NEW = {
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
    home = tempfile.mkdtemp(prefix="apply_home_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        from concurrent.futures import ThreadPoolExecutor
        one = lambda s: subprocess.run([sys.executable, rs, s], cwd=repo, env=env, capture_output=True, text=True)
        with ThreadPoolExecutor(3) as ex: rs_ = list(ex.map(one, TESTS))      # side by side, three at a time
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    bad = [(s, r) for s, r in zip(TESTS, rs_) if r.returncode or "no such file" in r.stdout.lower()]
    skipped = [s for s, r in zip(TESTS, rs_) if "1 not runnable here" in r.stdout]
    print(f"  {len(TESTS) - len(bad) - len(skipped)} of {len(TESTS)} suites pass" + (f"; not runnable with this Python: {', '.join(skipped)}" if skipped else ""))
    if bad:
        for s, r in bad: print(f"--- {s}\n" + (r.stdout + r.stderr)[-2500:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied: the slippage message says what is planned beside what it cost. Commit the changed files and this script.")
