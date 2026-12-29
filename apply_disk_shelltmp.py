#!/usr/bin/env python3
# =====================================================================
#  apply_disk_shelltmp.py  —  fence DISK_SHELLTMP_20261229
#  (on top of MUT_TMP_EXITS_20261228; TD-206 follow-up)
#
#  29 Dec 2026, disk 96 % full: 219 shell `mktemp -d` folders (tmp.XXXXXXXXXX) in the system temp
#  folder, 0.35 GB in three of them. They are the throw-away HOME / TMPDIR that a test run started
#  from a shell is given; a run that is killed leaves the suite's own folders inside
#  (live_replay_*, parity_*, bb3_engine_test_*). The sweep left every tmp.XXXX alone because a
#  shell mktemp folder can be any program's.
#  Change:
#    scripts/disk_cleanup.py        a stale tmp.XXXX folder is a leftover when it is NOT empty and
#                                   everything directly inside it is this project's (a name with a
#                                   prefix the repo's code uses, or .scalp-app). Anything else, and
#                                   every empty one, is left alone as before.
#    scripts/test_disk_cleanup.py   TC-DISK-0011
#  No trading effect, no app change (test tooling only).
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_disk_shelltmp.py
#  Undo:                  python3 apply_disk_shelltmp.py --rollback
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "DISK_SHELLTMP_20261229"
PARENT = ("scripts/disk_cleanup.py", "MUT_TMP_EXITS_20261228")

A1_OLD = 'DB_SUFFIXES = (".db", ".db-journal", ".db-wal", ".db-shm", ".sqlite")\n'
A1_NEW = A1_OLD + '''# ── DISK_SHELLTMP_20261229 ── a shell `mktemp -d` folder (tmp.XXXXXXXXXX): the throw-away HOME / TMPDIR a test run
# started from a shell is given. It is ours only when what lies directly inside is ours.
SHELL_RE = re.compile(r"tmp\\.[A-Za-z0-9]{6,12}")
OURS_IN_SHELL = (".scalp-app",)


def _ours_shell_dir(path, prefixes):
    """A shell mktemp folder that is not empty and holds, at its top, only this project's own leftovers (names
    with a prefix the repo's code uses, or .scalp-app). An empty one, or one with anything else in it, may be
    another program's and is left alone."""
    try:
        names = os.listdir(path)
    except OSError:
        return False
    return bool(names) and all(n.startswith(tuple(prefixes)) or n in OURS_IN_SHELL for n in names)
'''
A2_OLD = '''        known = name.startswith(prefixes)
        if not known and not (ANON_RE.fullmatch(name) and os.path.isdir(p) and not os.path.islink(p)):
            continue
        size, newest = _tree(p)
        if newest > cutoff:
            continue
        if not known and not _data_only_dir(p):
            continue
'''
A2_NEW = '''        known = name.startswith(prefixes)
        isdir = os.path.isdir(p) and not os.path.islink(p)
        shell = not known and isdir and SHELL_RE.fullmatch(name) is not None and _ours_shell_dir(p, prefixes)
        if not known and not shell and not (ANON_RE.fullmatch(name) and isdir):
            continue
        size, newest = _tree(p)
        if newest > cutoff:
            continue
        if not known and not shell and not _data_only_dir(p):
            continue
'''
TEST_ANCHOR = 'shutil.rmtree(ROOT, ignore_errors=True)\nprint(f"\\n{PASSES[0]} passed, {len(FAILS)} failed")\n'
TEST_ADD = '''# ── DISK_SHELLTMP_20261229 ── TC-DISK-0011
print("TC-DISK-0011 — a shell mktemp folder (tmp.XXXX) holding only this project's leftovers is a leftover")
tmp11 = ROOT / "tmp11"
touch(tmp11 / "tmp.AaBbCcDd01" / "xpack_run1" / "bt.db", 30)                 # a killed run's folder
touch(tmp11 / "tmp.AaBbCcDd02" / ".scalp-app" / "state" / "s.json", 30)      # a throw-away HOME
touch(tmp11 / "tmp.AaBbCcDd03" / "xpack_run2" / "bt.db", 30)                 # ours and a stranger's file
touch(tmp11 / "tmp.AaBbCcDd03" / "notes.txt", 30)
touch(tmp11 / "tmp.AaBbCcDd04" / "bt.db", 30)                                # not ours: a bare file
(tmp11 / "tmp.AaBbCcDd05").mkdir()                                           # empty
os.utime(tmp11 / "tmp.AaBbCcDd05", (time.time() - 30 * 3600,) * 2)
touch(tmp11 / "tmp.AaBbCcDd06" / "xpack_run3" / "bt.db", 1)                  # fresh: a run in progress
touch(tmp11 / "tmp.toolongname0123456" / "xpack_run4" / "bt.db", 30)         # not a mktemp name
for _d, _ds, _fs in os.walk(tmp11):                                          # age the folders too, the fresh one apart
    for _n in _ds:
        if "AaBbCcDd06" not in os.path.join(_d, _n):
            os.utime(os.path.join(_d, _n), (time.time() - 30 * 3600,) * 2)
got11 = {os.path.basename(p) for p, _ in dc.temp_leftovers(str(tmp11), pf, age_hours=24)}
check("TC-DISK-0011", "stale tmp.XXXX folders holding only a known-prefix folder or .scalp-app are listed; one with "
      "a stranger's file, one with a bare file, an empty one, a fresh one and a longer name are kept",
      got11 == {"tmp.AaBbCcDd01", "tmp.AaBbCcDd02"}, got11)
n11, _mb11 = dc.sweep_temp(str(repo), str(tmp11), 24, dry_run=False)
check("TC-DISK-0011", "the sweep removes exactly those two",
      n11 == 2 and sorted(os.listdir(tmp11)) == ["tmp.AaBbCcDd03", "tmp.AaBbCcDd04", "tmp.AaBbCcDd05",
                                                  "tmp.AaBbCcDd06", "tmp.toolongname0123456"], (n11, os.listdir(tmp11)))

'''
EDITS = [("scripts/disk_cleanup.py", A1_OLD, A1_NEW),
         ("scripts/disk_cleanup.py", A2_OLD, A2_NEW),
         ("scripts/test_disk_cleanup.py", TEST_ANCHOR, TEST_ADD + TEST_ANCHOR)]
FILES = ["scripts/disk_cleanup.py", "scripts/test_disk_cleanup.py"]
BAK = ".bak-" + FENCE


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
bad = [a for i, a in enumerate(args) if a not in ("--rollback", "--repo") and not (i and args[i - 1] == "--repo")]
if bad:
    die(f"unknown argument(s): {' '.join(bad)}")
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, "scripts", "disk_cleanup.py")):
    alt = os.path.expanduser("~/dev/scalp-app")
    repo = alt if os.path.isfile(os.path.join(alt, "scripts", "disk_cleanup.py")) else die(f"{repo} is not the scalp-app repo")
say(f"repo: {repo}\nfence: {FENCE}")


def P(rel):
    return os.path.join(repo, *rel.split("/"))


def rollback():
    n = 0
    for rel in FILES:
        if os.path.exists(P(rel) + BAK):
            shutil.copy2(P(rel) + BAK, P(rel))
            os.remove(P(rel) + BAK)
            n += 1
            say(f"  restored {rel}")
    return n


if "--rollback" in args:
    say(f"rolled back {rollback()} file(s)")
    sys.exit(0)

rel, fence = PARENT
if fence not in open(P(rel), encoding="utf-8").read():
    die(f"{rel} lacks {fence} — pull main first")
if (FENCE in open(P(FILES[0]), encoding="utf-8").read()
        and "TC-DISK-0011" in open(P(FILES[1]), encoding="utf-8").read()):
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + FILES, cwd=repo, capture_output=True, text=True).stdout
if st.strip():
    die("target(s) modified (git status):\n" + st)
texts = {r: open(P(r), encoding="utf-8").read() for r in FILES}
for rel, old, new in EDITS:
    if texts[rel].count(old) != 1:
        die(f"{rel}: anchor not found exactly once")
    texts[rel] = texts[rel].replace(old, new)
if "import time" not in texts[FILES[1]]:
    die("scripts/test_disk_cleanup.py does not import time")
for rel in FILES:
    shutil.copy2(P(rel), P(rel) + BAK)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(texts[rel])
    say(f"  patched {rel}")

home = tempfile.mkdtemp(prefix="apply_disk_shelltmp_home_")
env = dict(os.environ, HOME=home, TMPDIR=os.path.join(home, "tmp"))
os.makedirs(env["TMPDIR"], exist_ok=True)
r = subprocess.run([sys.executable, "scripts/run_suites.py", "scripts/test_disk_cleanup.py"], cwd=repo, env=env,
                   capture_output=True, text=True)
tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
say(f"  tests scripts/test_disk_cleanup.py: {'ok' if r.returncode == 0 else 'FAILED'}  " + " | ".join(tail))
shutil.rmtree(home, ignore_errors=True)
if r.returncode != 0:
    say("✗ tests failed — rolling back")
    rollback()
    sys.exit(1)
say(f"\n✓ done. Delete the {BAK} files after committing (pre-commit forbids them).")
