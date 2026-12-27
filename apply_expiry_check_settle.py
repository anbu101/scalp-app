#!/usr/bin/env python3
# apply_expiry_check_settle.py — fence EXPIRY_CHECK_SETTLE_20261227 (TD-383, DEF-334)
# 27 Dec 2026: Anbu's first full Sensex download ended with "Check before you backtest: 3 expiry dates may be named wrongly"
# (25 Mar 2025, 25 Sep 2025, 19 Mar 2026). All three dates are right. The check at the end of a BankNifty or Sensex backfill
# asks whether an expired contract was worth only its intrinsic value in its last minute, and it measured that against the LAST
# index price. In the stored history the last-minute prices of an expiry day fit the average of the last half hour up to July
# 2026, and the last price from August 2026 on (188 Sensex and 64 BankNifty contracts read on 27 Dec 2026). So:
#   * the leftover is now measured twice, against the last index price and against the last half hour's average, each at the
#     strike nearest to it, and the smaller of the two counts. A rightly named contract fits one of them; a contract named for
#     the wrong day has days of time value left and fails both.
#   * On the real files (read-only): SENSEX.db 3 flagged before, 0 now. BANKNIFTY.db 5 flagged before, 2 now: 25 Jan 2024
#     (1.73%) and 24 Apr 2024 (1.34%), which hold a contract with about a week left on their "last" day: real suspects (DEF-336).
# The limit (0.25% of the index) and the card's words are unchanged. Data check only: no strategy, order or live code is touched.
# The card shows the new result after the next run of the button (a run over a stored range takes seconds).
# Tests: see the TESTS line (TC-BNF-0050, TC-SNX-0034 are new; TC-BNF-0017 and TC-SNX-0015 still pass).
# Run: python3 apply_expiry_check_settle.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "EXPIRY_CHECK_SETTLE_20261227"
PARENTS = {'backend/app/backtest/dhan/banknifty_backfill.py': 'BACKFILL_OUTAGE_20261227', 'backend/app/backtest/dhan/test_banknifty_backfill.py': 'BNF_TWO_DAY_20261226', 'backend/app/backtest/dhan/test_sensex_backfill.py': 'SENSEX_BACKFILL_20261227'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_expiry_check_settle.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/backtest/dhan/test_banknifty_backfill.py', 'backend/app/backtest/dhan/test_sensex_backfill.py', 'backend/app/backtest/dhan/test_backfill_outage.py', 'backend/app/api/test_banknifty_backfill_route.py', 'backend/app/api/test_sensex_backfill_route.py', 'backend/app/api/test_backfill_outage_route.py']
EDITS = {'backend/app/backtest/dhan/banknifty_backfill.py': [('LABEL_CHECK_MAX_PCT = 0.25                  # time value at the last minute, % of spot\n\n', 'LABEL_CHECK_MAX_PCT = 0.25                  # time value at the last minute, % of spot\n_SETTLE_WINDOW_S = 30 * 60                  # EXPIRY_CHECK_SETTLE_20261227: the half hour whose average an expiring option was priced on until July 2026\n\n'), ('    ones that are not, or whose candles end before the day they are named for."""\n', '    ones that are not, or whose candles end before the day they are named for.\n\n    EXPIRY_CHECK_SETTLE_20261227 (DEF-334): the value is measured twice, against\n    the last index price and against the average of the index over the last\n    half hour of that day, and the smaller of the two counts. In the stored\n    SENSEX and BANKNIFTY history the last-minute prices of an expiry day fit\n    the half hour\'s average up to July 2026 and the last price from August\n    2026 on. Measured against the last price alone, a rightly named contract\n    looked as if it had time value left whenever the index moved a few hundred\n    points in the last minutes (SENSEX 25 Mar 2025 and 19 Mar 2026 on the\n    first full run); against the average alone, four days of Aug to Oct 2026\n    would. A contract named for the wrong day has days of time value left and\n    fails both."""\n'), ('                continue\n            last: Dict[Tuple[float, str], float] = {}\n', '                continue\n            avg = conn.execute(\n                "SELECT AVG(close) FROM backtest_candles_1m WHERE underlying=? AND instrument_type=\'SPOT\' "\n                "AND ts<=? AND ts>?", (spec.underlying, t1, t1 - _SETTLE_WINDOW_S)).fetchone()[0]\n            last: Dict[Tuple[float, str], float] = {}\n'), ('            both = sorted((abs(k - sp[0]), k) for (k, t) in last if t == "CE" and (k, "PE") in last)\n            if not both:\n', '            pairs = [k for (k, t) in last if t == "CE" and (k, "PE") in last]\n            if not pairs:\n'), ('            k = both[0][1]\n            pct = 100.0 * (last[(k, "CE")] + last[(k, "PE")] - abs(sp[0] - k)) / sp[0]\n', '            left = []                                 # time value left at the strike nearest each price, % of spot\n            for ref in (sp[0], avg or sp[0]):\n                k = min(pairs, key=lambda x: abs(x - ref))\n                left.append(100.0 * (last[(k, "CE")] + last[(k, "PE")] - abs(ref - k)) / sp[0])\n            pct = min(left)\n')], 'backend/app/backtest/dhan/test_banknifty_backfill.py': [('# ── BNF_BACKFILL_20261225 ── (TD-354) TC-BNF-0001…0018\n# ── BNF_TWO_DAY_20261226 ── (TD-365) TC-BNF-0033…0038: the fakes now behave as Dhan did on the\n', '# ── BNF_BACKFILL_20261225 ── (TD-354) TC-BNF-0001…0018\n# ── EXPIRY_CHECK_SETTLE_20261227 ── (TD-383, DEF-334) TC-BNF-0050\n# ── BNF_TWO_DAY_20261226 ── (TD-365) TC-BNF-0033…0038: the fakes now behave as Dhan did on the\n'), ('\nprint("Spot and the size of a run")\n', '\n# ── EXPIRY_CHECK_SETTLE_20261227 ── (TD-383, DEF-334) TC-BNF-0050: BankNifty drops 250 points in the last five minutes of an expiry day\np6b = db("j2")\nc = B._open(p6b)\ndef half_hour(day, flat, end):\n    px = [flat] * 25 + list(end)\n    CS.upsert(c, B._UPSERT, [(B.SPOT_TOKEN, ts_of(day, 15, m), "BANKNIFTY", B.SPOT_SYMBOL, "SPOT", 0, "", v, v, v, v, 0, 0) for m, v in enumerate(px)], on_conflict="replace")\nfor d in (D(2025, 8, 26), D(2025, 9, 30), D(2025, 10, 28)):\n    half_hour(d, 54430.0, (54380.0, 54320.0, 54260.0, 54210.0, 54180.0))\nput("2025-08-26", D(2025, 8, 26), 15, 29, 54200, "CE", 0.5)       # priced on the last price 54,180: fits too\nput("2025-08-26", D(2025, 8, 26), 15, 29, 54200, "PE", 20.5)\nput("2025-08-26", D(2025, 8, 26), 15, 29, 54400, "CE", 0.05)\nput("2025-08-26", D(2025, 8, 26), 15, 29, 54400, "PE", 221.0)\nhalf_hour(D(2025, 10, 29), 54200.0, (54200.0,) * 5)           # a later day, so both contracts count as expired\nput("2025-09-30", D(2025, 9, 30), 15, 29, 54200, "CE", 204.0)     # settled near 54,403, the half hour\'s average: fits\nput("2025-09-30", D(2025, 9, 30), 15, 29, 54200, "PE", 0.2)\nput("2025-09-30", D(2025, 9, 30), 15, 29, 54400, "CE", 4.0)\nput("2025-09-30", D(2025, 9, 30), 15, 29, 54400, "PE", 0.6)\nput("2025-10-28", D(2025, 10, 28), 15, 29, 54400, "CE", 420.0)    # a month of time value on its "last" day: wrong name\nput("2025-10-28", D(2025, 10, 28), 15, 29, 54400, "PE", 380.0)\nc.commit()\nc.close()\nlc = B.expiry_label_check(p6b)\nwhy = {s["expiry"]: s["why"] for s in lc["suspect"]}\ncheck("TC-BNF-0050", lc["checked"] == 3 and sorted(why) == ["2025-10-28"] and "time value" in why["2025-10-28"],\n      "a 250-point drop in the last five minutes of an expiry day does not get a rightly named contract flagged, whether its prices fit the half hour\'s average or the last price; a wrongly named one still is", lc)\n\nprint("Spot and the size of a run")\n')], 'backend/app/backtest/dhan/test_sensex_backfill.py': [('# ── SENSEX_BACKFILL_20261227 ── (TD-375) TC-SNX-0001…0015\n# The SENSEX download: the expiry days BSE used since May 2023, the names of the\n', '# ── SENSEX_BACKFILL_20261227 ── (TD-375) TC-SNX-0001…0015\n# ── EXPIRY_CHECK_SETTLE_20261227 ── (TD-383, DEF-334) TC-SNX-0034\n# The SENSEX download: the expiry days BSE used since May 2023, the names of the\n'), ('\nshutil.rmtree(TMP, ignore_errors=True)\n', '\n# ── EXPIRY_CHECK_SETTLE_20261227 ── (TD-383, DEF-334) TC-SNX-0034: the figures of Thu 19 Mar 2026 on Anbu\'s first full run.\n# The index stood near 74,210 for most of the last half hour and ran up to 74,504 in the last five minutes.\np7 = db("i")\nc = B._open(p7)\ndef last_half_hour(day, flat, end):\n    px = [flat] * 25 + list(end)\n    CS.upsert(c, B._UPSERT, [(S.SPOT_TOKEN, ts_of(day, 15, m), "SENSEX", S.SPOT_SYMBOL, "SPOT", 0, "", v, v, v, v, 0, 0) for m, v in enumerate(px)], on_conflict="replace")\nfor d in (D(2026, 3, 19), D(2026, 3, 26)):\n    last_half_hour(d, 74210.0, (74300.0, 74380.0, 74440.0, 74480.0, 74504.3))\nlast_half_hour(D(2026, 3, 12), 80360.0, (80300.0, 80220.0, 80140.0, 80060.0, 80004.0))   # falls 356 points at the end\nlast_half_hour(D(2026, 3, 27), 74500.0, (74500.0,) * 5)       # a later day, so all three contracts count as expired\nput("2026-03-12", D(2026, 3, 12), 80000, "CE", 4.5)         # priced on the LAST price, as on 3 Sep 2026: fits 80,004, not the average 80,324\nput("2026-03-12", D(2026, 3, 12), 80000, "PE", 0.5)\nput("2026-03-12", D(2026, 3, 12), 80300, "CE", 0.05)\nput("2026-03-12", D(2026, 3, 12), 80300, "PE", 296.0)\nput("2026-03-19", D(2026, 3, 19), 74500, "CE", 0.05)        # what the market paid at 15:29: settled near 74,245, not at 74,504\nput("2026-03-19", D(2026, 3, 19), 74500, "PE", 291.75)\nput("2026-03-19", D(2026, 3, 19), 74200, "CE", 45.0)\nput("2026-03-19", D(2026, 3, 19), 74200, "PE", 0.1)\nput("2026-03-26", D(2026, 3, 26), 74200, "CE", 420.0)       # named a week early: a week of time value left, with the same late move\nput("2026-03-26", D(2026, 3, 26), 74200, "PE", 380.0)\nput("2026-03-26", D(2026, 3, 26), 74500, "CE", 290.0)\nput("2026-03-26", D(2026, 3, 26), 74500, "PE", 540.0)\nc.commit()\nc.close()\nlc = S.expiry_label_check(p7)\nwhy = {s["expiry"]: s["why"] for s in lc["suspect"]}\ncheck("TC-SNX-0034", lc["checked"] == 3 and "2026-03-19" not in why,\n      "an index that runs 290 points in the last five minutes of an expiry day does not get a rightly named contract flagged when its prices fit the last half hour\'s average", lc)\ncheck("TC-SNX-0034", "2026-03-12" not in why,\n      "nor when its prices fit the last index price and the average is 320 points away (as from August 2026)", lc)\ncheck("TC-SNX-0034", sorted(why) == ["2026-03-26"] and "time value" in why["2026-03-26"],\n      "a contract named a week early is still flagged on a day with the same late move", lc)\n\nshutil.rmtree(TMP, ignore_errors=True)\n')]}
NEW = {}
EXE = []   # new files that get the run bit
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
    home = tempfile.mkdtemp(prefix="expchk_")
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
print("ok " + FENCE + " applied. The app shows it after the next build. Commit the changed files and this script.")
