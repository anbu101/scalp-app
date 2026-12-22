#!/usr/bin/env python3
# apply_slip_label_job.py — fence SLIP_LABEL_JOB_20261222 (DEF-236, TD-321)
# 22 Dec 2026. Analytics → Slippage on the VPS showed "—" for the strategy on 68 of 109 live orders. The step
# that names an order's strategy (slip_resolve, TD-280) was only hung on the old 15:36 fill job; on an admin
# machine the day-book job (trust_keep.fill_job, TD-275) took its place and never called it. Only orders booked
# in the shared trades table got a name (the fill fetch looks there); Velvet, Timberwolf and Tigris 2's basket did not.
#   1. trust_keep.fill_job: names the orders of the last 30 days after every run, whatever the run's outcome.
#   2. Slippage page: opening it names what can be named (at most once a minute, no broker call), so today's
#      orders do not read "—" until 15:36.
#   3. slip_resolve: an order less than 5 minutes old is named by its order id only. The guess by contract and
#      time waits, because the leg it belongs to may not be booked yet and a name is never overwritten.
# Does not alter trading: labels in slippage.db only; the app's database is read-only here.
# Tests: slippage/test_slip_label_job.py (TC-TRUST-0116..0119); the slippage and trust suites are run as well.
# Run: python3 apply_slip_label_job.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "SLIP_LABEL_JOB_20261222"
PARENTS = {"backend/app/trust/trust_keep.py": "TRUST_KEEP_20261217",
           "backend/app/slippage/slip_resolve.py": "SLIP_SOURCE_20261217",
           "backend/app/slippage/slip_routes.py": "SLIP_SOURCE_20261217"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_slip_label_job.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/slippage", "backend/app/trust"]
EDITS = {
 'backend/app/trust/trust_keep.py': [('def fill_job(now: Optional[int] = None, kite=None) -> Optional[dict]:\n    """Scheduler entry (FILL_TIMES, Mon–Fri). Never raises.', 'def fill_job(now: Optional[int] = None, kite=None) -> Optional[dict]:\n    """── SLIP_LABEL_JOB_20261222 ── (DEF-236) Scheduler entry (FILL_TIMES, Mon–Fri): _fill_job, then the stamps\n    of the last 30 days get their strategy, also when the broker could not be read. Never raises.\n    (A standard licence\'s slip_fill_job names them itself.)"""\n    res = _fill_job(now, kite)\n    try:\n        if is_admin():\n            from app.slippage import slip_resolve\n            slip_resolve.resolve_job()\n    except Exception:\n        pass\n    return res\n\n\ndef _fill_job(now: Optional[int] = None, kite=None) -> Optional[dict]:\n    """Never raises.')],
 'backend/app/slippage/slip_resolve.py': [('import sqlite3\nimport time\n', 'import sqlite3\nimport threading\nimport time\n'), ('_SPLIT = re.compile(', 'LEG_WAIT_S = 300                          # ── SLIP_LABEL_JOB_20261222 ── younger stamps: by order id only (the leg may not be booked yet)\nFRESH_S = 60                              # the Slippage page asks at most this often\n_FRESH = {"at": None}\n_FRESH_LOCK = threading.Lock()\n_SPLIT = re.compile('), ('                if hit is None:\n                    hit, src = by_leg(', '                if hit is None and now - float(sent) >= LEG_WAIT_S:     # ── SLIP_LABEL_JOB_20261222 ──\n                    hit, src = by_leg('), ('def resolve_job() -> Optional[dict]:', 'def fresh() -> None:\n    """── SLIP_LABEL_JOB_20261222 ── (DEF-236) the Slippage page is opened: name what can be named now, at most once\n    in FRESH_S. A second request waits for the running pass, so both read the same labels. Never raises."""\n    try:\n        with _FRESH_LOCK:\n            at = _FRESH["at"]\n            if at is not None and time.monotonic() - at < FRESH_S:\n                return\n            resolve()\n            _FRESH["at"] = time.monotonic()\n    except Exception:\n        pass\n\n\ndef resolve_job() -> Optional[dict]:')],
 'backend/app/slippage/slip_routes.py': [('def summary(days: int = 10):\n', 'def summary(days: int = 10):\n    _fresh()\n'), ('def fills(days: int = 10):\n', 'def fills(days: int = 10):\n    _fresh()\n'), ('@router.get("/summary")\n', 'def _fresh() -> None:\n    """── SLIP_LABEL_JOB_20261222 ── orders sent today get their strategy without waiting for 15:36 (no broker call)."""\n    from app.slippage.slip_resolve import fresh\n    fresh()\n\n\n@router.get("/summary")\n')],
}
NEW = {
 'backend/app/slippage/test_slip_label_job.py': '# backend/app/slippage/test_slip_label_job.py — ── SLIP_LABEL_JOB_20261222 ── (DEF-236, TD-321) TC-TRUST-0116…0119\n# The VPS, 16–22 Dec 2026: 68 of 109 live orders without a strategy, because the admin machine\'s 15:36 job\n# never called the step that names them.\n#   cd backend && PYTHONPATH=$PWD python3 app/slippage/test_slip_label_job.py\nimport sqlite3\nimport sys\nimport tempfile\nimport threading\nimport time\nfrom pathlib import Path\n\nsys.path.insert(0, str(Path(__file__).resolve().parents[2]))\nimport app  # noqa: E402,F401  (the package moves HOME to a throw-away folder for a test run)\nfrom app.slippage import slip_resolve as RV, slip_routes as RT, slip_store as SS  # noqa: E402\nfrom app.trust import trust_keep as TK  # noqa: E402\n\nFAILS, PASSES = [], [0]\n\n\ndef check(tc, name, cond, detail=""):\n    if cond:\n        PASSES[0] += 1\n        print(f"  PASS  {tc} {name}")\n    else:\n        FAILS.append(f"{tc} {name}")\n        print(f"  FAIL  {tc} {name}  [{str(detail)[:300]}]")\n\n\nROOT = Path(tempfile.mkdtemp(prefix="slip_label_"))\nAPP = ROOT / "app.db"\nCE, PE = "NIFTY26D2225650CE", "NIFTY26D2224700PE"\nNOW = time.time()\nOLD = NOW - 3 * 86400\n\na = sqlite3.connect(APP)\na.execute("CREATE TABLE vet_trades (mode TEXT, tradingsymbol TEXT, direction TEXT, entry_ts REAL, exit_ts REAL, leg_role TEXT, "\n          "entry_order_id TEXT, exit_order_id TEXT)")\na.execute("CREATE TABLE tma2_trades (mode TEXT, tradingsymbol TEXT, direction TEXT, entry_ts REAL, exit_ts REAL, entry_order_id TEXT)")\na.execute("INSERT INTO vet_trades VALUES (\'LIVE\',?,\'SHORT\',?,NULL,\'MAIN\',\'V1\',NULL)", (CE, OLD))\na.execute("INSERT INTO tma2_trades VALUES (\'LIVE\',?,\'SHORT\',?,?,\'M1\')", (PE, OLD, OLD + 600))\na.commit()\n\n\ndef stamp(oid, side, sym, sent):\n    c = SS.connect()\n    c.execute("INSERT INTO order_stamps (order_id, op, side, symbol, sent_at) VALUES (?,?,?,?,?)", (oid, side, side, sym, sent))\n    c.commit()\n    c.close()\n\n\ndef names():\n    c = SS.connect()\n    try:\n        return {r[0]: r[1:] for r in c.execute("SELECT order_id, strategy_id, strategy_src FROM order_stamps")}\n    finally:\n        c.close()\n\n\ndef wipe():\n    c = SS.connect()\n    c.execute("DELETE FROM order_stamps")\n    c.commit()\n    c.close()\n    RV._FRESH["at"] = None\n\n\nRV._app_db = lambda: APP\n\n\nclass Kite:\n    def orders(self):\n        return []\n    trades = get_gtts = orders\n\n\n# ── TC-TRUST-0116 ── the admin machine\'s fill job names the orders\nprint("fill job, admin licence")\nTK.is_admin = lambda: True\nwipe()\nstamp("V1", "SELL", CE, OLD - 1)\nstamp("X9", "BUY", PE, OLD + 598)              # a Timberwolf exit: no id is booked for it\nTK._DONE.clear()\nTK.fill_job(kite=Kite())\ncheck("TC-TRUST-0116", "a Velvet order by its order id, a Timberwolf exit by its leg, from days ago too",\n      names() == {"V1": ("VET_V1", "ORDER_ID"), "X9": ("TMA_V2", "LEG")}, names())\nwipe()\nstamp("V1", "SELL", CE, OLD - 1)\ncheck("TC-TRUST-0116", "a run after the day is whole names what was booked since",\n      TK.fill_job(kite=Kite()) == {"done": True} and names()["V1"][0] == "VET_V1", names())\nimport app.recon.recon_core as RC                        # noqa: E402\n_tk = RC.trade_kite\nRC.trade_kite = lambda: None\nwipe()\nstamp("V1", "SELL", CE, OLD - 1)\nTK._DONE.clear()\ncheck("TC-TRUST-0116", "no broker session: the orders are named all the same",\n      TK.fill_job() == {"error": "no Kite session"} and names()["V1"][0] == "VET_V1", names())\nRC.trade_kite = _tk\n\n# ── TC-TRUST-0117 ── what the job returns and survives is unchanged\nprint("fill job, result")\n_rj = RV.resolve_job\nRV.resolve_job = lambda: 1 / 0\nTK._DONE.clear()\nr = TK.fill_job(kite=Kite())\ncheck("TC-TRUST-0117", "a naming step that breaks changes neither the result nor the job", bool(r) and r.get("done") is True, r)\nsaid = []\nRV.resolve_job = lambda: said.append(1)\nTK.is_admin = lambda: False\n_sf = SS.slip_fill_job\nSS.slip_fill_job = lambda: None\nTK.fill_job()\ncheck("TC-TRUST-0117", "a standard licence is not named twice (its own fill job does it)", said == [], said)\nSS.slip_fill_job, RV.resolve_job = _sf, _rj\n\n# ── TC-TRUST-0118 ── opening the Slippage page names today\'s orders, at most once a minute\nprint("the page")\nwipe()\nstamp("V1", "SELL", CE, NOW - 1)\nf = {x["order_id"]: x for x in RT.fills(10)["fills"]}\ncheck("TC-TRUST-0118", "an order sent a second ago, booked by its id, has its strategy on the page", f["V1"]["strategy_id"] == "VET_V1", f)\nwipe()\nstamp("V1", "SELL", CE, NOW - 1)\ns = RT.summary(10)\ncheck("TC-TRUST-0118", "the table per strategy too: no unnamed group", list(s["strategies"]) == ["VET_V1"], s["strategies"])\nruns = []\n_rs = RV.resolve\nRV.resolve = lambda *x, **k: (time.sleep(0.05), runs.append(1))\nRV._FRESH["at"] = None\nths = [threading.Thread(target=RV.fresh) for _ in range(6)]\n[x.start() for x in ths]\n[x.join() for x in ths]\ncheck("TC-TRUST-0118", "six requests at once: one pass", runs == [1], runs)\nRV._FRESH["at"] = time.monotonic() - RV.FRESH_S - 1\nRV.fresh()\ncheck("TC-TRUST-0118", "a minute later: another pass", runs == [1, 1], runs)\nRV.resolve = lambda *x, **k: 1 / 0\nRV._FRESH["at"] = None\ncheck("TC-TRUST-0118", "a pass that breaks never breaks the page", RT.summary(10)["ok"] is True)\nRV.resolve = _rs\n\n# ── TC-TRUST-0119 ── a fresh order is never guessed\nprint("fresh orders")\nwipe()\na.execute("INSERT INTO tma2_trades VALUES (\'LIVE\',?,\'LONG\',?,NULL,\'M2\')", (CE, NOW - 60))\na.commit()\nstamp("N1", "BUY", CE, NOW - 30)               # another strategy\'s buy of that contract, its leg not booked yet\nRV.resolve(app_db=APP, now=NOW)\ncheck("TC-TRUST-0119", "30 s old, no booked id: no name yet, though one strategy holds that contract", names()["N1"][0] is None, names())\na.execute("INSERT INTO vet_trades VALUES (\'LIVE\',?,\'LONG\',?,NULL,\'WING\',\'N1\',NULL)", (CE, NOW - 25))\na.commit()\nRV.resolve(app_db=APP, now=NOW + 5)\ncheck("TC-TRUST-0119", "its leg is booked: named by its id, the right strategy", names()["N1"] == ("VET_V1", "ORDER_ID"), names())\nstamp("N2", "SELL", PE, OLD)\nRV.resolve(app_db=APP, now=OLD + RV.LEG_WAIT_S - 1)\nearly = names()["N2"][0]\nRV.resolve(app_db=APP, now=OLD + RV.LEG_WAIT_S)\ncheck("TC-TRUST-0119", "after 5 minutes the contract and time are used", early is None and names()["N2"] == ("TMA_V2", "LEG"), (early, names()))\na.close()\n\nprint(f"\\n{PASSES[0]} passed, {len(FAILS)} failed")\nif FAILS:\n    for x in FAILS:\n        print("  FAILED:", x)\n    sys.exit(1)\nprint("ALL PASSED")\n',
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
    home = tempfile.mkdtemp(prefix="slip_label_job_")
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
