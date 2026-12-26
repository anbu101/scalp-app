#!/usr/bin/env python3
# =====================================================================
#  apply_vet_tmp_tests.py  —  fence VET_TMP_TESTS_20261226
#  (on top of FLEET_BOOK_GUARD_20261218, CL-29 in scripts/checklist/items.py; TD-361, DEF-303)
#
#  25 Dec 2026, weekly regression: test_vet_hedge_leg.py ("disk I/O error") and
#  test_vet_roll_coverage.py (KeyError 'diag_vet') failed. Both build their test corpus in a fixed
#  file in /tmp, and another session was running the same suites at the same moment: one run
#  deleted and rebuilt the file the other was reading. Re-run alone, both pass every time.
#  Six VET backtest tests had that pattern since August; none followed the rule that a suite gets
#  its temp files from tempfile.
#  Changes:
#    backend/app/backtest/vet/test_vet_{hedge_leg,roll_coverage,daily_cap,leg_action,selection,
#      wing_liquidity}.py   corpus in a tempfile.mkdtemp folder of the run's own, removed at exit
#    scripts/checklist/items.py              CL-30: an added line in a test with a fixed /tmp path fails
#    scripts/test_reliability_checklist.py   TC-GATE-0109, TC-GATE-0110; 0038/0040 count 30 items
#  The desktop/src-tauri/backend build copies of the six tests are written too, when they exist.
#  No trading effect, no app change (tests and the commit checklist only).
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_vet_tmp_tests.py
#  Undo:                  python3 apply_vet_tmp_tests.py --rollback
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "VET_TMP_TESTS_20261226"
PARENT = ("scripts/checklist/items.py", "FLEET_BOOK_GUARD_20261218")
BAK = ".bak-" + FENCE
VET = "backend/app/backtest/vet/"


def block(prefix):
    return (f"# ── {FENCE} ── (DEF-303) the test corpus lives in a temp folder of this run's own, never a\n"
            f"# fixed /tmp path: two runs at once (the weekly run beside another session) deleted each other's\n"
            f"# file on 25 Dec 2026. The folder is removed when the test ends.\n"
            f"import atexit as _atexit\n"
            f"import shutil as _shutil\n"
            f"import tempfile as _tempfile\n"
            f"_TMPD = _tempfile.mkdtemp(prefix=\"{prefix}\")\n"
            f"_atexit.register(_shutil.rmtree, _TMPD, True)\n")


# (file, [(old line, new line), ...]); the block goes before the first one
TESTS = [
    ("test_vet_hedge_leg.py", "vet_hedge_test_",
     [('DB = "/tmp/vet_hedge_test.db"\n', 'DB = os.path.join(_TMPD, "vet_hedge_test.db")\n')]),
    ("test_vet_roll_coverage.py", "vet_roll_",
     [('IST=19800; DB="/tmp/vet_roll.db"\n', 'IST=19800; DB=os.path.join(_TMPD, "vet_roll.db")\n')]),
    ("test_vet_daily_cap.py", "vet_chop_test_",
     [('IST=19800; DB="/tmp/vet_chop_test.db"\n', 'IST=19800; DB=os.path.join(_TMPD, "vet_chop_test.db")\n')]),
    ("test_vet_leg_action.py", "vet_leg_test_",
     [('DB = "/tmp/vet_leg_test.db"\n', 'DB = os.path.join(_TMPD, "vet_leg_test.db")\n')]),
    ("test_vet_selection.py", "vet_sel_test_",
     [('DB = "/tmp/vet_sel_test.db"\n', 'DB = os.path.join(_TMPD, "vet_sel_test.db")\n')]),
    ("test_vet_wing_liquidity.py", "vet_wing_",
     [('DB1 = "/tmp/vet_wing_sporadic.db"\n', 'DB1 = os.path.join(_TMPD, "vet_wing_sporadic.db")\n'),
      ('DB2 = "/tmp/vet_wing_narrow.db"\n', 'DB2 = os.path.join(_TMPD, "vet_wing_narrow.db")\n')]),
]

ITEMS_HDR_OLD = "#                              ── FLEET_BOOK_GUARD_20261218 ── CL-29 (DEF-222)\n"
ITEMS_HDR_NEW = ITEMS_HDR_OLD + f"#                              ── {FENCE} ── CL-30 (DEF-303)\n"
ITEMS_FN_OLD = "\nITEMS = [\n"
ITEMS_FN_NEW = f'''
# ── CL-30 a test takes its own temp folder, never a fixed /tmp path ── {FENCE} ── (DEF-303)
FIXED_TMP = re.compile(r"""['"`](?:/private)?/tmp(?:/|['"`])""")


def cl30(ctx):
    hits = added(ctx, lambda p: is_test(p) and p.endswith((".py", ".mjs", ".js", ".jsx", ".sh")), FIXED_TMP)
    return bool(hits), [f"{{p}}:{{n}}: a fixed /tmp path in a test — two runs at the same time share the file and "
                        f"spoil each other (DEF-303: the weekly run and another session's run deleted each other's "
                        f"VET corpus, 'disk I/O error'). Take a folder from tempfile.mkdtemp (Python) or "
                        f"fs.mkdtempSync(path.join(os.tmpdir(), …)) (JS); run_suites.py points TMPDIR at its "
                        f"throw-away HOME, which it removes"
                        for p, n, _t in hits], (hits_note(hits) if hits else "")

''' + ITEMS_FN_OLD
ITEMS_DICT_OLD = '''                   "adjustment buy, since v12.0.75)"),
]
'''
ITEMS_DICT_NEW = '''                   "adjustment buy, since v12.0.75)"),
    dict(id="CL-30", kind="auto", title="A test takes its own temp folder, never a fixed /tmp path", fn=cl30,
         trigger="an added line in a test file (test_*.py / .mjs / .js / .jsx / .sh, tests/, uitest/) quotes a "
                 "path in /tmp or /private/tmp",
         check="fails, naming the line: the file goes in a tempfile.mkdtemp / fs.mkdtempSync folder of the run's "
               "own, so two runs at the same time never share it",
         incidents="DEF-303 (25 Dec 2026: the weekly regression run and another Claude session ran the VET "
                   "backtest suites at once; test_vet_hedge_leg.py failed with 'disk I/O error' and "
                   "test_vet_roll_coverage.py with KeyError 'diag_vet', because both built their corpus in "
                   "/tmp/vet_hedge_test.db and /tmp/vet_roll.db; four more VET tests had the same pattern)"),
]
'''
T = "scripts/test_reliability_checklist.py"
T_HDR_OLD = "#                                     ── FLEET_BOOK_GUARD_20261218 ── (DEF-222) TC-GATE-0105…0108 (CL-29); 0038/0040 count 29 items\n"
T_HDR_NEW = T_HDR_OLD + (f"#                                     ── {FENCE} ── (DEF-303) TC-GATE-0109…0110 (CL-30); "
                         "0038/0040 count 30 items\n")
T_38_OLD = ('chk("TC-GATE-0038", "--list shows 29 items, each with trigger, check and incidents",\n'
            '    "29 items" in out and out.count("incidents:") == 29 and out.count("trigger:") == 29, out[:300])\n')
T_38_NEW = ('chk("TC-GATE-0038", "--list shows 30 items, each with trigger, check and incidents",\n'
            '    "30 items" in out and out.count("incidents:") == 30 and out.count("trigger:") == 30, out[:300])\n')
T_40_OLD = ('chk("TC-GATE-0040", "items: unique ids CL-01…CL-29, kind auto|ack, every item names its incidents",\n'
            '    ids == [f"CL-{n:02d}" for n in range(1, 30)]')
T_40_NEW = ('chk("TC-GATE-0040", "items: unique ids CL-01…CL-30, kind auto|ack, every item names its incidents",\n'
            '    ids == [f"CL-{n:02d}" for n in range(1, 31)]')
T_NEW_OLD = "# ── items.py itself ──"
T_NEW_NEW = f'''# ── {FENCE} ── CL-30: a test takes its own temp folder, never a fixed /tmp path (DEF-303) ──
d = repo()
rc, out, fin = one(d, "backend/app/backtest/vet/test_vet_x.py",
                   'import os\\nIST=19800; DB="/tmp/vet_roll.db"\\nlog = f"/tmp/soak_{{1}}.log"\\n')
chk("TC-GATE-0109", "CL-30: a test that writes to a fixed /tmp file fails on each such line, naming DEF-303",
    status_of(fin, "CL-30") == "fail" and "DEF-303" in out and "test_vet_x.py:2" in out and "test_vet_x.py:3" in out,
    (fin, out[-700:]))
rc, out, fin = one(d, "backend/app/backtest/vet/test_vet_y.py",
                   'import os\\nimport tempfile\\n_TMPD = tempfile.mkdtemp(prefix="vet_y_")\\n'
                   'DB = os.path.join(_TMPD, "y.db")\\n# was "/tmp/y.db"\\nname = "/tmpfile"\\n')
rc2, out2, fin2 = one(d, "backend/app/backtest/vet/vet_tool.py", 'DB = "/tmp/vet_tool.db"\\n')
rc3, out3, fin3 = one(d, "frontend/scripts/test_z.mjs", "const p = '/private/tmp/z.json'\\n")
chk("TC-GATE-0110", "CL-30: a tempfile folder, a commented /tmp path and '/tmpfile' do not trigger it; app code is "
    "not a test; a .mjs test with /private/tmp fails",
    status_of(fin, "CL-30") is None and status_of(fin2, "CL-30") is None and status_of(fin3, "CL-30") == "fail",
    (fin, fin2, fin3, out3[-500:]))
shutil.rmtree(d, ignore_errors=True)

''' + T_NEW_OLD

EDITS = [(VET + f, [(o, (block(pfx) if i == 0 else "") + n) for i, (o, n) in enumerate(pairs)])
         for f, pfx, pairs in TESTS]
EDITS += [("scripts/checklist/items.py", [(ITEMS_HDR_OLD, ITEMS_HDR_NEW), (ITEMS_FN_OLD, ITEMS_FN_NEW),
                                          (ITEMS_DICT_OLD, ITEMS_DICT_NEW)]),
          (T, [(T_HDR_OLD, T_HDR_NEW), (T_38_OLD, T_38_NEW), (T_40_OLD, T_40_NEW), (T_NEW_OLD, T_NEW_NEW)])]
SUITES = [VET + f for f, _p, _x in TESTS] + [T]


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, *PARENT[0].split("/"))):
    alt = os.path.expanduser("~/dev/scalp-app")
    repo = alt if os.path.isfile(os.path.join(alt, *PARENT[0].split("/"))) else die(f"{repo} is not the scalp-app repo")
say(f"repo: {repo}\nfence: {FENCE}")


def P(rel):
    return os.path.join(repo, *rel.split("/"))


ALL = [r for r, _e in EDITS] + ["desktop/src-tauri/" + VET + f for f, _p, _x in TESTS]


def restore():
    n = 0
    for rel in ALL:
        if os.path.exists(P(rel) + BAK):
            shutil.copy2(P(rel) + BAK, P(rel))
            os.remove(P(rel) + BAK)
            n += 1
            say(f"  restored {rel}")
    return n


if "--rollback" in args:
    say(f"rolled back {restore()} file(s)")
    sys.exit(0)

rel, fence = PARENT
if fence not in open(P(rel), encoding="utf-8").read():
    die(f"{rel} lacks {fence} — pull main first")
done = [FENCE in open(P(r), encoding="utf-8").read() for r, _e in EDITS]
if all(done):
    say("already applied — nothing to do")
    sys.exit(0)
if any(done):
    die("partly applied: " + ", ".join(r for (r, _e), d in zip(EDITS, done) if d) + " — run --rollback first")
st = subprocess.run(["git", "status", "--porcelain", "--"] + [r for r, _e in EDITS], cwd=repo,
                    capture_output=True, text=True).stdout
if st.strip():
    die("target(s) modified (git status):\n" + st)
texts = {}
for rel, pairs in EDITS:
    t = open(P(rel), encoding="utf-8").read()
    for old, new in pairs:
        if t.count(old) != 1:
            die(f"{rel}: anchor not found exactly once: {old.strip()[:70]!r}")
        t = t.replace(old, new)
    texts[rel] = t
for rel, _e in EDITS:
    shutil.copy2(P(rel), P(rel) + BAK)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(texts[rel])
    say(f"  patched {rel}")
    cp = "desktop/src-tauri/" + rel                      # dual tree: the build copy, when it exists
    if rel.startswith("backend/") and os.path.isfile(P(cp)):
        shutil.copy2(P(cp), P(cp) + BAK)
        shutil.copy2(P(rel), P(cp))
        say(f"  patched {cp}")

home = tempfile.mkdtemp(prefix="apply_vet_tmp_tests_home_")
env = dict(os.environ, HOME=home, TMPDIR=os.path.join(home, "tmp"))
os.makedirs(env["TMPDIR"], exist_ok=True)
r = subprocess.run([sys.executable, "scripts/run_suites.py"] + SUITES, cwd=repo, env=env, capture_output=True, text=True)
tail = (r.stdout + r.stderr).strip().splitlines()[-6:]
say("  tests: " + ("ok" if r.returncode == 0 else "FAILED") + "\n    " + "\n    ".join(tail))
left = [n for n in ("vet_hedge_test.db", "vet_roll.db", "vet_chop_test.db", "vet_leg_test.db", "vet_sel_test.db",
                    "vet_wing_sporadic.db", "vet_wing_narrow.db")
        for root, _d, files in os.walk(env["TMPDIR"]) if n in files]
shutil.rmtree(home, ignore_errors=True)
if left:
    say("  ✗ corpus files left behind in the temp folder: " + ", ".join(sorted(set(left))))
if r.returncode != 0 or left:
    say("✗ rolling back")
    restore()
    sys.exit(1)
say(f"\n✓ done. Delete the {BAK} files after committing (pre-commit forbids them).")
