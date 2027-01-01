#!/usr/bin/env python3
# ─────────────────────────────────────────────────────────────────────────────
#  apply_disk_tmpage.py  —  fence DISK_TMPAGE_20270101
#
#  Disk guard: a test's leftover temp folder goes after 2 hours, not 24, and
#  never while a program still has a file of it open or works inside it.
#  (TD-444, DEF-443, TC-DISK-0012)
#
#  Why: the guard waited 24 hours, so one busy day of test runs filled the disk
#  before it acted. On 1 Jan 2027 the morning's runs left 237 folders, 13.6 GB,
#  and the disk had 1.0 GB free at 14:27; about 3 GB on 30 and on 31 Dec 2026.
#
#  What changes (test tooling only, nothing of the app):
#    scripts/disk_cleanup.py       the wait is AGE_HOURS = 2 (--age-hours N still sets it);
#                                  a leftover that a program of this user has open is left alone
#    scripts/test_disk_cleanup.py  TC-DISK-0012
#
#  Run from the repo root:   python3 apply_disk_tmpage.py
#  Undo:                     python3 apply_disk_tmpage.py --rollback
#  Idempotent. Backups: <file>.bak-DISK_TMPAGE_20270101
# ─────────────────────────────────────────────────────────────────────────────
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = "DISK_TMPAGE_20270101"
PARENT = ("scripts/disk_cleanup.py", "DISK_SHELLTMP_20261229")
FILES = ["scripts/disk_cleanup.py", "scripts/test_disk_cleanup.py"]

A1_OLD = "#   --age-hours N  a temp leftover older than N hours is stale (default 24)\n"
A1_NEW = ("#   --age-hours N  a temp leftover older than N hours is stale (default 2, DISK_TMPAGE_20270101); one that a\n"
          "#                  program still has open, or works inside, is never stale\n")

A2_OLD = "import shutil\nimport sys\nimport tempfile\n"
A2_NEW = "import shutil\nimport subprocess\nimport sys\nimport tempfile\n"

A3_OLD = "def temp_leftovers(tmp_dir=None, prefixes=None, age_hours=24, now=None):\n"
A3_NEW = '''# ── DISK_TMPAGE_20270101 ── (TD-444, DEF-443) the wait was 24 hours: one busy day of test runs left 13.6 GB
# (237 folders) in the temp folder before the guard acted, and the disk had 1.0 GB free. A leftover now goes
# after 2 hours, and never while a program still has a file of it open or works inside it.
AGE_HOURS = 2


def _in_use(tmp_dir):
    """Names, at the top of tmp_dir, that a program of this user has a file open in or works inside (lsof).
    Where that cannot be asked (no lsof, no answer in time) the set is empty and the age alone decides."""
    try:
        exe = shutil.which("lsof") or "/usr/sbin/lsof"
        r = subprocess.run([exe, "-n", "-P", "-w", "-Fn", "-u", str(os.getuid())],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError, AttributeError):
        return set()
    bases = {os.path.realpath(tmp_dir).rstrip(os.sep) + os.sep, os.path.abspath(tmp_dir).rstrip(os.sep) + os.sep}
    busy = set()
    for line in r.stdout.splitlines():
        if not line.startswith("n"):
            continue
        for base in bases:
            if line.startswith(base, 1):
                busy.add(line[1 + len(base):].split(os.sep, 1)[0])
    busy.discard("")
    return busy


def temp_leftovers(tmp_dir=None, prefixes=None, age_hours=AGE_HOURS, now=None, in_use=None):
'''

A4_OLD = '''        if not known and not shell and not _data_only_dir(p):
            continue
        out.append((p, size))
    return out
'''
A4_NEW = '''        if not known and not shell and not _data_only_dir(p):
            continue
        out.append((p, size))
    if out:                                            # DISK_TMPAGE_20270101: asked only when something would go
        busy = _in_use(tmp_dir) if in_use is None else set(in_use)
        out = [(p, s) for p, s in out if os.path.basename(p) not in busy]
    return out
'''

A5_OLD = "def sweep_temp(root=ROOT, tmp_dir=None, age_hours=24, dry_run=True):\n"
A5_NEW = "def sweep_temp(root=ROOT, tmp_dir=None, age_hours=AGE_HOURS, dry_run=True):\n"

A6_OLD = 'if "--age-hours" in args else 24\n'
A6_NEW = 'if "--age-hours" in args else AGE_HOURS\n'

T_OLD = '\nshutil.rmtree(ROOT, ignore_errors=True)\nprint(f"\\n{PASSES[0]} passed'
T_ADD = '''
# ── DISK_TMPAGE_20270101 ── TC-DISK-0012
print("TC-DISK-0012 — a leftover goes after 2 hours, never while a program still has it open")
tmp12 = ROOT / "tmp12"


def _aged12(name, age_h):
    f = touch(tmp12 / name / "pack.db", age_h)
    return f


_aged12("xpack_three", 3)
_aged12("xpack_one", 1)
busy12 = _aged12("xpack_busy", 3)
check("TC-DISK-0012", "the wait is 2 hours when none is given", dc.AGE_HOURS == 2, dc.AGE_HOURS)
got12 = {os.path.basename(p) for p, _ in dc.temp_leftovers(str(tmp12), pf, in_use=set())}
check("TC-DISK-0012", "3 hours old is stale, 1 hour old is not", got12 == {"xpack_three", "xpack_busy"}, got12)
got12 = {os.path.basename(p) for p, _ in dc.temp_leftovers(str(tmp12), pf, in_use={"xpack_busy"})}
check("TC-DISK-0012", "a folder named as in use is left out", got12 == {"xpack_three"}, got12)
got12 = {os.path.basename(p) for p, _ in dc.temp_leftovers(str(tmp12), pf, age_hours=24, in_use=set())}
check("TC-DISK-0012", "a longer wait can still be asked for", got12 == set(), got12)
if shutil.which("lsof") or os.path.exists("/usr/sbin/lsof"):
    fh12 = open(busy12)                                                         # reading leaves its age alone
    seen12 = dc._in_use(str(tmp12))
    check("TC-DISK-0012", "an open file marks its folder as in use, and only that one",
          "xpack_busy" in seen12 and "xpack_three" not in seen12 and "xpack_one" not in seen12, seen12)
    n12, _mb12 = dc.sweep_temp(str(repo), str(tmp12), dry_run=False)
    check("TC-DISK-0012", "the sweep removes the idle old folder only",
          n12 == 1 and sorted(os.listdir(tmp12)) == ["xpack_busy", "xpack_one"], (n12, os.listdir(tmp12)))
    fh12.close()
    n12, _mb12 = dc.sweep_temp(str(repo), str(tmp12), dry_run=False)
    check("TC-DISK-0012", "once its file is closed the other old folder goes too",
          n12 == 1 and os.listdir(tmp12) == ["xpack_one"], (n12, os.listdir(tmp12)))
else:
    print("  note TC-DISK-0012: no lsof on this machine, the in-use check is not run here")
    check("TC-DISK-0012", "without lsof the age alone decides", dc._in_use(str(tmp12)) == set())
'''
T_NEW = T_ADD + T_OLD

EDITS = [(FILES[0], A1_OLD, A1_NEW), (FILES[0], A2_OLD, A2_NEW), (FILES[0], A3_OLD, A3_NEW),
         (FILES[0], A4_OLD, A4_NEW), (FILES[0], A5_OLD, A5_NEW), (FILES[0], A6_OLD, A6_NEW),
         (FILES[1], T_OLD, T_NEW)]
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
        and "TC-DISK-0012" in open(P(FILES[1]), encoding="utf-8").read()):
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + FILES, cwd=repo, capture_output=True, text=True).stdout
if st.strip():
    die("target(s) modified (git status):\n" + st)
texts = {r: open(P(r), encoding="utf-8").read() for r in FILES}
for rel, old, new in EDITS:
    if texts[rel].count(old) != 1:
        die(f"{rel}: anchor not found exactly once: {old[:60]!r}")
    texts[rel] = texts[rel].replace(old, new)
for rel in FILES:
    shutil.copy2(P(rel), P(rel) + BAK)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(texts[rel])
    say(f"  patched {rel}")

home = tempfile.mkdtemp(prefix="apply_disk_tmpage_home_")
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
