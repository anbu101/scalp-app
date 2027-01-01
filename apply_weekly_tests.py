#!/usr/bin/env python3
# ─────────────────────────────────────────────────────────────────────────
#  apply_weekly_tests.py  —  fence WEEKLY_TESTS_20270101
#
#  The six suites that failed in the weekly regression of 1 Jan 2027.
#  Tests and the weekly runner only: nothing of the app changes.
#  (TD-445 to TD-449, DEF-454 to DEF-458, TC-REGR-0038)
#
#    test_eod_card_v2.py            the made-up trades table has the column symbol, as the real one
#    test_contract_list.py          TC-CLIST-0001/0002 use expiry dates counted from today;
#                                   the stock screener is on the list of files that may ask Kite
#    test_fleet_page / _views.mjs   expect the Screener tab between Support and Health
#    test_sphinx_engine.py          a made-up day's database is closed when the next one starts
#    master_suite.py                the weekly run raises its limit of open files (launchd gives 256)
#    test_readings_sphinx_cases.py, test_readings_beacon.py
#                                   the part with the second thread is repeated until it made over 100 readings
#
#  Run from the repo root:   python3 apply_weekly_tests.py
#  Undo:                     python3 apply_weekly_tests.py --rollback
#  Idempotent. Backups: <file>.bak-WEEKLY_TESTS_20270101
# ─────────────────────────────────────────────────────────────────────────
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

FENCE = "WEEKLY_TESTS_20270101"
BAK = ".bak-" + FENCE
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
MANIFEST = "scripts/regression/MASTER_SUITE.md"

CARD = "backend/app/tests/test_eod_card_v2.py"
CLIST = "backend/app/fetcher/test_contract_list.py"
PAGE = "frontend/scripts/test_fleet_page.mjs"
VIEWS = "frontend/scripts/test_fleet_views.mjs"
ENGINE = "backend/app/engine/snx_v1/test_sphinx_engine.py"
CHAIN = "backend/app/engine/snx_v1/test_sphinx_orders_chain.py"
CASES = "backend/app/backtest/replay/test_readings_sphinx_cases.py"
BEACON = "backend/app/backtest/replay/test_readings_beacon.py"
MASTER = "scripts/regression/master_suite.py"
TMASTER = "scripts/test_master_suite.py"

PARENTS = [(CARD, "EOD_CARD_FIX_20261001"), (CLIST, "CONTRACT_LIST_20261229"), (PAGE, "FLEET_APP_SUPPORT_20261216"),
           (ENGINE, "THIN_HISTORY_20261229"), (CASES, "READINESS_BB3_SNX_20261229"), (MASTER, "MASTER_SUITE_20261122"),
           ("frontend/src/pages/Fleet.jsx", "STOCK_SCREENER_20261231")]

EDITS = [
    # ── TD-445 ──
    (CARD, """        state TEXT, entry_time INTEGER, exit_time INTEGER);
    CREATE TABLE paper_trades""", """        state TEXT, entry_time INTEGER, exit_time INTEGER,
        symbol TEXT);                                    -- WEEKLY_TESTS_20270101 (DEF-454): the reader asks for it, the real table has it
    CREATE TABLE paper_trades"""),
    (CARD, '''    conn.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?)", [
''', '''    conn.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,'NIFTY26SEP25000CE')", [
'''),
    # ── TD-446 ──
    (CLIST, """def reset(now=None, at=None, **kw):
    CLOCK[0] = now
    disk(at)
""", """def reset(now=None, at=None, **kw):
    CLOCK[0] = now
    disk(at, kw.get("body"))
"""),
    (CLIST, """    real = datetime.now(IST)
    reset(real, real - timedelta(hours=24, minutes=2), slow=3.0)
""", """    real = datetime.now(IST)
    ahead = rows(expiries=[(real + timedelta(days=n)).date().isoformat() for n in (3, 10)])   # WEEKLY_TESTS_20270101 (DEF-455): the real date, so never ended
    reset(real, real - timedelta(hours=24, minutes=2), slow=3.0, body=ahead)
"""),
    (CLIST, "    reset(real, old, slow=3.0)\n", "    reset(real, old, slow=3.0, body=ahead)\n"),
    (CLIST, '''"marketdata/zerodha_symbols.py": "not used by a strategy"}
''', '''"marketdata/zerodha_symbols.py": "not used by a strategy",
           "monitor/screener_highs.py": "the stock screener's NSE list, after 16:00 in its own thread"}   # WEEKLY_TESTS_20270101 (DEF-454)
'''),
    # ── TD-447 ──
    (PAGE, r"""timeline: TimelineView,[\s\S]{0,60}\}\[v\] \|\| DashboardView/.test(shell),   // FLEET_APP_DAY_20261216: + day, health""",
     r"""timeline: TimelineView,[\s\S]{0,90}\}\[v\] \|\| DashboardView/.test(shell),   // FLEET_APP_DAY_20261216: + day, health; WEEKLY_TESTS_20270101: + screener"""),
    (PAGE, r"""  // FLEET_APP_SUPPORT_20261216: Support sits between them, as on the website
  ok(/\["day", "Day summary"\], \["support", "Support"\],[^\n]*\n\s*\["health", "Health"\]/.test(kit),""",
     r"""  // FLEET_APP_SUPPORT_20261216: Support sits between them, as on the website; WEEKLY_TESTS_20270101 (DEF-456): then Screener
  ok(/\["day", "Day summary"\], \["support", "Support"\],[^\n]*\n\s*\["screener", "Screener"\],[^\n]*\n\s*\["health", "Health"\]/.test(kit),"""),
    (PAGE, r"""/day: DayView,\s*health: HealthView, support: SupportView \}\[v\]/""",
     r"""/day: DayView,\s*health: HealthView, support: SupportView, screener: ScreenerView \}\[v\]/"""),
    (PAGE, r"""/\["support", "Support"\]/.test(kit) && /support: SupportView \}\[v\]/.test(shell)""",
     r"""/\["support", "Support"\]/.test(kit) && /support: SupportView, screener: ScreenerView \}\[v\]/.test(shell)"""),
    (VIEWS, '"Dashboard|Alerts|Trades|Timeline|Day summary|Support|Health", `tabs ${tabs}`);',
     '"Dashboard|Alerts|Trades|Timeline|Day summary|Support|Screener|Health", `tabs ${tabs}`);   // WEEKLY_TESTS_20270101 (DEF-456): + Screener'),
    # ── TD-448 ──
    (ENGINE, """def new_store(until, name=None):
    _N[0] += 1
    st = SL.LinesStore(TMP / (name or f"lines{_N[0]}.db"))
""", """STORES = []


def new_store(until, name=None):
    # ── WEEKLY_TESTS_20270101 ── (DEF-457) the earlier days' files are closed: launchd allows a program 256 open files.
    # A store that is read once more opens itself again (LinesStore._q).
    for s in STORES:
        s.close()
    _N[0] += 1
    st = SL.LinesStore(TMP / (name or f"lines{_N[0]}.db"))
    STORES.append(st)
"""),
    (MASTER, "# ── running ──────────────────────────────────────────────────────────\n",
     '''# ── running ──────────────────────────────────────────────────────────
# ── WEEKLY_TESTS_20270101 ── (TD-448, DEF-457) a macOS launch job starts with 256 open files, a terminal with far
# more: a suite must not fail in the weekly run only. The suites inherit the limit.
OPEN_FILES = 4096


def raise_open_files(want=OPEN_FILES):
    """Raise this process's limit of open files to `want` (or as far as allowed); never lowers it. -> the limit, None on Windows."""
    try:
        import resource
    except ImportError:
        return None
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft == resource.RLIM_INFINITY or soft >= want:
        return soft
    new = want if hard == resource.RLIM_INFINITY else min(want, hard)
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (new, hard))
    except (ValueError, OSError):
        return soft
    return new


'''),
    (MASTER, "def cmd_run(opts):\n    rs = _rs()\n", "def cmd_run(opts):\n    raise_open_files()\n    rs = _rs()\n"),
    (TMASTER, "#                           ── PYTEST_FALLBACK_20261126 ── (DEF-098) TC-REGR-0034…0037\n",
     "#                           ── PYTEST_FALLBACK_20261126 ── (DEF-098) TC-REGR-0034…0037\n"
     "#                           ── WEEKLY_TESTS_20270101 ── (DEF-457) TC-REGR-0038\n"),
    (TMASTER, "    # ── scheduler ──\n", '''    # ── WEEKLY_TESTS_20270101 ── a launch job's 256 open files
    if os.name == "posix":
        put(d, "backend/app/x/test_limit.py", "import resource\\nprint('LIMIT', resource.getrlimit(resource.RLIMIT_NOFILE)[0])\\n")
        seen = {}
        for lim in (256, 5000):
            o38 = os.path.join(out, f"limit{lim}")
            r = subprocess.run(["/bin/sh", "-c", f'ulimit -S -n {lim} && exec "$@"', "sh", sys.executable,
                                os.path.join(d, "scripts", "regression", "master_suite.py"), "run", "--only",
                                "backend/app/x/test_limit.py", "--out", o38], cwd=d, env=dict(ENV, **PORT),
                               capture_output=True, text=True, timeout=300)
            logs = os.path.join(o38, "latest", "logs")
            txt = "".join(open(os.path.join(logs, f), encoding="utf-8").read() for f in os.listdir(logs)) if os.path.isdir(logs) else ""
            seen[lim] = [ln.split()[1] for ln in txt.splitlines() if ln.startswith("LIMIT ")] or (r.stdout + r.stderr)
        chk("TC-REGR-0038", "started with 256 open files allowed, as by launchd, the run gives its suites 4096; a higher limit stays",
            seen == {256: ["4096"], 5000: ["5000"]}, seen)
        os.remove(os.path.join(d, "backend/app/x/test_limit.py"))

    # ── scheduler ──
'''),
    # ── TD-449 ──
    (CASES, '''    both = []
    for reader in (False, True):
        T.wipe()
        del T.JOBS[:]
        mgr, eng, kite = T.build(D1)
        h = Hammer(SID, eng, mgr, CLOCK, at(D1, "09:16") if reader else 9e12, 9e12)
        with h:
            T.run(eng, at(D1, "09:04", 30), at(D1, "09:46"))
        both.append(result(mgr, eng, kite))
    alone, noisy = both
    check("TC-RDNS-0050", f"the first half hour with {h.n} readings from another thread at any moment, a buy in it: the same result; every answer a number 0-100 or \\"not known\\"",
          h.n > 100 and not h.bad and noisy == alone and alone["rows"], (h.n, h.bad[:1], [k for k in noisy if noisy[k] != alone[k]]))
''', '''    def half_hour(reader):
        T.wipe()
        del T.JOBS[:]
        mgr, eng, kite = T.build(D1)
        h = Hammer(SID, eng, mgr, CLOCK, at(D1, "09:16") if reader else 9e12, 9e12)
        with h:
            T.run(eng, at(D1, "09:04", 30), at(D1, "09:46"))
        return result(mgr, eng, kite), h

    # ── WEEKLY_TESTS_20270101 ── (DEF-458) a busy Mac gives the second thread fewer turns: the half hour is repeated until there are over 100
    alone, n, bad, other = half_hour(False)[0], 0, [], []
    for _ in range(20):
        noisy, h = half_hour(True)
        n += h.n
        bad += h.bad
        other += [k for k in noisy if noisy[k] != alone[k]]
        if n > 100 or bad or other:
            break
    check("TC-RDNS-0050", f"the first half hour with {n} readings from another thread at any moment, a buy in it: the same result; every answer a number 0-100 or \\"not known\\"",
          n > 100 and not bad and not other and alone["rows"], (n, bad[:1], other))
'''),
    (BEACON, '''    T.wipe()
    mgr, eng, kite = T.build(CFG)
    CLOCK.t = at(d, "09:05")
    with Hammer(SID, eng, mgr, CLOCK, at(d, "09:15"), at(d, "15:32")) as h:
        while CLOCK.t < at(d, "15:32"):
            eng.tick(CLOCK.t)
            CLOCK.t += 1
    check("TC-RDNS-0009", f"the same day with {h.n} readings''', '''    n, bad, same = 0, [], True
    for _ in range(20):                                    # ── WEEKLY_TESTS_20270101 ── (DEF-458) repeated until there are over 100 readings
        T.wipe()
        mgr, eng, kite = T.build(CFG)
        CLOCK.t = at(d, "09:05")
        with Hammer(SID, eng, mgr, CLOCK, at(d, "09:15"), at(d, "15:32")) as h:
            while CLOCK.t < at(d, "15:32"):
                eng.tick(CLOCK.t)
                CLOCK.t += 1
        n += h.n
        bad += h.bad
        same = {"rows": plain(T.rows()), "alerts": list(T.ALERTS), "kite": dict(kite.calls)} == {k: one[k] for k in ("rows", "alerts", "kite")}
        if n > 100 or bad or not same:
            break
    check("TC-RDNS-0009", f"the same day with {n} readings'''),
    (BEACON, '''          h.n > 100 and not h.bad and {"rows": plain(T.rows()), "alerts": list(T.ALERTS), "kite": dict(kite.calls)} == {k: one[k] for k in ("rows", "alerts", "kite")} and one["rows"],
          (h.n, h.bad[:1], one["rows"], plain(T.rows())))
''', '''          n > 100 and not bad and same and one["rows"], (n, bad[:1], one["rows"], plain(T.rows())))
'''),
]
FILES = list(dict.fromkeys(rel for rel, _, _ in EDITS))
SUITES = [CARD, CLIST, PAGE, VIEWS, ENGINE, CHAIN, CASES, BEACON, TMASTER]


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
unknown = [a for i, a in enumerate(args) if a not in ("--rollback", "--repo") and not (i and args[i - 1] == "--repo")]
if unknown:
    die(f"unknown argument(s): {' '.join(unknown)}")
if "--repo" in args and args[-1] == "--repo":
    die("--repo needs a folder")
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, *MASTER.split("/"))):
    die(f"{repo} is not the scalp-app repo; run this from the repo root")
say(f"repo: {repo}\nfence: {FENCE}")


def P(rel):
    return os.path.join(repo, *rel.split("/"))


def read(rel):
    with open(P(rel), encoding="utf-8", newline="") as f:
        return f.read()


def copies(rel):
    """The desktop build copy of a file, when there is one."""
    return [b + rel[len(a):] for a, b in BUILD.items() if rel.startswith(a) and os.path.isfile(P(b + rel[len(a):]))]


ALL = FILES + [c for r in FILES for c in copies(r)] + [MANIFEST]


def rollback():
    n = 0
    for rel in ALL:
        if os.path.exists(P(rel) + BAK):
            shutil.copy2(P(rel) + BAK, P(rel))
            os.remove(P(rel) + BAK)
            n += 1
            say(f"  restored {rel}")
    return n


if "--rollback" in args:
    say(f"rolled back {rollback()} file(s)")
    sys.exit(0)

for rel, fence in PARENTS:
    if not os.path.isfile(P(rel)) or fence not in read(rel):
        die(f"{rel} lacks {fence} — pull main first")
done = [FENCE in read(r) for r in FILES]
if all(done):
    say("already applied — nothing to do")
    sys.exit(0)
if any(done):
    die("applied in part — run with --rollback first")
st = subprocess.run(["git", "status", "--porcelain", "--"] + FILES + [MANIFEST], cwd=repo, capture_output=True, text=True)
if st.returncode or st.stdout.strip():
    die("target(s) modified, or git status failed:\n" + st.stdout + st.stderr)
texts = {r: read(r) for r in FILES}
for r in FILES:
    for c in copies(r):
        if read(c) != texts[r]:
            die(f"the build copy {c} is not the same as {r}")
for rel, old, new in EDITS:
    if texts[rel].count(old) != 1:
        die(f"{rel}: anchor found {texts[rel].count(old)} times, not once: {old[:70]!r}")
    texts[rel] = texts[rel].replace(old, new)


def suite(rel):
    """One suite in its throw-away HOME; the order chain with launchd's 256 open files."""
    cmd = [sys.executable, "scripts/run_suites.py", rel]
    if rel == CHAIN and os.name == "posix":
        cmd = ["/bin/sh", "-c", 'ulimit -S -n 256 && exec "$@"', "sh"] + cmd
    home = tempfile.mkdtemp(prefix="apply_weekly_tests_home_")
    try:
        env = dict(os.environ, HOME=home, TMPDIR=os.path.join(home, "tmp"))
        os.makedirs(env["TMPDIR"])
        r = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True)
        return rel, r.returncode, (r.stdout + r.stderr).strip().splitlines()
    finally:
        shutil.rmtree(home, ignore_errors=True)


ok = False
try:
    for rel in ALL:
        shutil.copy2(P(rel), P(rel) + BAK)
    for rel in FILES:
        for r in [rel] + copies(rel):
            with open(P(r), "w", encoding="utf-8", newline="") as f:
                f.write(texts[rel])
            say(f"  patched {r}")
    r = subprocess.run([sys.executable, MASTER, "refresh"], cwd=repo, capture_output=True, text=True)
    say("  " + (r.stdout + r.stderr).strip())
    ok = r.returncode == 0
    if ok:
        say(f"  running {len(SUITES)} suites, three at a time (a minute or two) …")
        with ThreadPoolExecutor(3) as ex:
            for rel, rc, out in ex.map(suite, SUITES):
                good = rc == 0 and bool(out) and any("1 passed, 0 failed, 0 not runnable" in x for x in out)
                ok = ok and good
                say(f"  {'ok    ' if good else 'FAILED'} {rel}" + ("" if good else "\n      " + "\n      ".join(out[-25:])))
finally:
    if not ok:
        say("✗ not applied — rolling back")
        rollback()
if not ok:
    sys.exit(1)
say(f"\n✓ done. Delete the {BAK} files before committing (pre-commit forbids them).")
