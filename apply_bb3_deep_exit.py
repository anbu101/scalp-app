#!/usr/bin/env python3
# apply_bb3_deep_exit.py — fence BB3_DEEP_EXIT_20261226 (TD-370, DEF-323)
# 26 Dec 2026: the Beacon backtest prices a deep exit that Dhan's history does not hold (more than ten strikes in the
# money) from the future, worked out from the calls and puts of that minute, and no longer from the index, which came
# out too high. 23 of 909 trades, Oct 2021 to Dec 2026: Rs 39.9L before, 37.1L now; Rs 14.45L a year, was 14.98.
# Backtest only: no engine, order or Paper code is touched. Parent: BB3_BACKTEST_20261226 (57ee7136).
# Tests TC-BB3-0015 to 0017. Run: python3 apply_bb3_deep_exit.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "BB3_DEEP_EXIT_20261226"
PARENTS = {
 'backend/app/backtest/bb3/beacon_sim.py': 'BB3_BACKTEST_20261226',
 'backend/app/backtest/bb3/backtest_bb3_runner.py': 'BB3_BACKTEST_20261226',
 'backend/app/backtest/bb3/test_beacon_core.py': 'BB3_BACKTEST_20261226',
}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_bb3_deep_exit.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
TESTS = ["backend/app/backtest/bb3/test_beacon_core.py", "backend/app/backtest/bb3/test_bb3_runner.py", "backend/app/engine/bb_v3/test_beacon_live.py"]
EDITS = {
 'backend/app/backtest/bb3/beacon_sim.py': [('the first traded minute from q (up to 4 later, else up to 15 later, else the value modelled from the\nnearest strike that traded). A resting stop fills at the stop, or at the minute\'s open when it opened\nthrough it. "live" = the price of the moment instead: buy at the open of minute m + 1, sell at the\nopen of the minute after the exit candle.\n"""\nimport math\nfrom datetime import date\n', 'the first traded minute from q (up to 4 later, else up to 15 later, else a value worked out from the\nother prices of that minute, see modelled()). A resting stop fills at the stop, or at the minute\'s open when it opened\nthrough it. "live" = the price of the moment instead: buy at the open of minute m + 1, sell at the\nopen of the minute after the exit candle.\n"""\nimport math\nfrom datetime import date\nfrom statistics import median\n'), ('def modelled(ch, spot_c, K, side, q):\n    """Value of a strike that did not trade around minute q: the volatility of the nearest strike\n    that did trade there (the study\'s rule)."""\n    s = ch.s; S = float(spot_c[q]); call = side == "CE"\n    T = max((date.fromisoformat(s["expiry"]) - s["date"]).days + (NB - q) / NB, .02) / 365\n', 'def _vol(S, k, T, call, price, lo=.02, hi=2.0):\n    """The volatility at which a strike is worth this price."""\n    v = (lo + hi) / 2\n    for _ in range(50):\n        v = (lo + hi) / 2\n        if _bs(S, k, T, v, call) > price:\n            hi = v\n        else:\n            lo = v\n    return v\n\n\ndef future(ch, S, q):\n    """── BB3_DEEP_EXIT_20261226 ── (DEF-323) What the options of this expiry are priced on: strike + call - put, the\n    middle value of the strikes within 300 points of the index where both traded in minute q. None below three."""\n    v = []\n    for (k, sd) in ch.opt:\n        if sd == "CE" and abs(k - S) <= 300:\n            a, b = ch.cell(k, "CE", q), ch.cell(k, "PE", q)\n            if _traded(a) and _traded(b):\n                v.append(k + float(a[3]) - float(b[3]))\n    return median(v) if len(v) >= 3 else None\n\n\ndef modelled(ch, spot_c, K, side, q):\n    """Value of a strike that has no candle around minute q (a winner more than ten strikes in the money has left\n    Dhan\'s history).\n    ── BB3_DEEP_EXIT_20261226 ── (DEF-323) From the future, by put-call parity: a put is worth strike - future + the call at\n    that strike (a call the mirror), and that far option takes the volatility of the nearest one of its side that\n    traded. On 11,572 known prices this is closer than the study\'s rule, which priced the strike from the index and\n    came out too high, most on puts. The study\'s rule (volatility of the nearest strike of the same side, on the index)\n    stays for a minute without three call-and-put pairs near the money."""\n    s = ch.s; S = float(spot_c[q]); call = side == "CE"\n    T = max((date.fromisoformat(s["expiry"]) - s["date"]).days + (NB - q) / NB, .02) / 365\n    fut = future(ch, S, q)\n    if fut is not None:\n        far = [(abs(k - K), k, float(c[3])) for k, c in ((k, ch.cell(k, "PE" if call else "CE", q))\n                                                         for (k, sd) in ch.opt if sd != side) if _traded(c)]\n        _, k0, p0 = min(far)                              # never empty: future() found pairs\n        v = _vol(fut, k0, T, not call, p0, .01, 3.0)\n        return max(.05, ((fut - K) if call else (K - fut)) + _bs(fut, K, T, v, not call))\n'), ('    lo, hi = .02, 2.0\n    v = (lo + hi) / 2\n    for _ in range(50):\n        v = (lo + hi) / 2\n        if _bs(S, k0, T, v, call) > p0:\n            hi = v\n        else:\n            lo = v\n    return max(.05, _bs(S, K, T, v, call))\n', '    return max(.05, _bs(S, K, T, _vol(S, k0, T, call, p0), call))\n')],
 'backend/app/backtest/bb3/backtest_bb3_runner.py': [('#       later = "late", else modelled from the nearest strike that traded = "estimated", marked Amb).\n', '#       later = "late", else worked out from the future, the calls and the puts of that minute = "estimated",\n#       marked Amb; ── BB3_DEEP_EXIT_20261226 ── before 26 Dec 2026 from the index, which was too high, DEF-323).\n')],
 'backend/app/backtest/bb3/test_beacon_core.py': [('      (ser.start, len(ser.c), ser.h[0], ser.c[0]))\n\n', '      (ser.start, len(ser.c), ser.h[0], ser.c[0]))\n\n# ── BB3_DEEP_EXIT_20261226 ── (DEF-323) an exit price the history does not hold. A made-up minute: the index at 45,000, the future\n# 150 above it, every option worth its Black-Scholes value on the FUTURE at 16% a year, strikes 44,000 to 46,000 stored.\nfrom datetime import date                                                # noqa: E402\n\nfrom app.backtest.bb3 import beacon_sim as SIM                           # noqa: E402\n\nIDX, FUT, YRS = 45000.0, 45150.0, (20 + (375 - 100) / 375) / 365\ntrue = lambda k, side: SIM._bs(FUT, k, YRS, .16, side == "CE")           # noqa: E731\n\n\ndef chain(strikes=range(44000, 46001, 100), sides=("CE", "PE"), traded=lambda k, side: True):\n    opt = {(k, sd): {100: (true(k, sd),) * 4 + ((500 if traded(k, sd) else 0),)} for k in strikes for sd in sides}\n    return SIM.Chain({"date": date(2024, 3, 7), "expiry": "2024-03-27", "opt": opt})\n\n\nIX = [IDX] * 375\ndeep = [(k, sd, SIM.exit_px(chain(), IX, k, sd, 100)) for k, sd in ((47500, "PE"), (49000, "PE"), (42500, "CE"), (41000, "CE"))]\ncheck("TC-BB3-0015", "a deep option without a stored price is worked out from the future: within Rs 1 of its true value, put and call; the old rule, from the index, was 100 or more off",\n      all(how == "modelled" and abs(v - true(k, sd)) < 1 for k, sd, (v, how) in deep)\n      and abs(max(0, 49000 - IDX) - true(49000, "PE")) > 100, [(k, sd, round(v, 2), round(true(k, sd), 2)) for k, sd, (v, how) in deep])\n\nbad = chain(traded=lambda k, sd: k != 44900)\nfor sd, px in (("CE", 900.0), ("PE", 1.0)):                              # an old price nobody traded at: volume 0\n    bad.opt[(44900, sd)] = {100: (px,) * 4 + (0,)}\nodd = chain()\nodd.opt[(45100, "CE")] = {100: (true(45100, "CE") + 400,) * 4 + (500,)}  # one wild print\ncheck("TC-BB3-0016", "the future is the middle value of the strikes near the money: a candle nobody traded at does not count, one wild print does not move it, and two pairs are not enough",\n      abs(SIM.future(bad, IDX, 100) - FUT) < .01 and abs(SIM.future(odd, IDX, 100) - FUT) < .01\n      and SIM.future(chain(strikes=(45000, 45100)), IDX, 100) is None, (SIM.future(bad, IDX, 100), SIM.future(odd, IDX, 100)))\n\none = chain(sides=("PE",))\nv0 = SIM.modelled(one, IX, 47500, "PE", 100)\nnone = SIM.modelled(chain(strikes=()), IX, 47500, "PE", 100)\nreal = SIM.exit_px(chain(strikes=range(44000, 47600, 100)), IX, 47500, "PE", 100)\ncheck("TC-BB3-0017", "without calls to compare with, the study\'s rule is used, from the index; with no option at all the plain difference; a stored price is always taken as it is",\n      2490 < v0 < 2700 and none == 2500 and real == (true(47500, "PE"), None), (v0, none, real))\n\n')],
}
NEW = {}
EXE = []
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
        if cur is None and any(p.endswith(x) for x in EXE): os.chmod(p, 0o755)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="bb3d_")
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
print("ok " + FENCE + " applied. The Backtest page uses it after the next build. Commit the changed files and this script.")
