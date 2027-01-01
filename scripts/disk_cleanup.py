#!/usr/bin/env python3
# scripts/disk_cleanup.py  — ── DISK_HYGIENE_20261212 ── (TD-205, DEF-162, DEF-163)
#
# What this project leaves on the disk, and how to take it back. Stdlib only.
# On 12 Dec 2026 the disk was 93% full: 17 GB of test leftovers in the system
# temp folder (5,500 entries, some 880 MB each), 5.7 GB of Rust build output,
# 690 MB of candle debug TSVs and 350 MB of apply-script backups.
#
#   python3 scripts/disk_cleanup.py            report what would go, with sizes (nothing is removed)
#   python3 scripts/disk_cleanup.py --yes      remove it
#   --build        also the regenerable build output: desktop/src-tauri/target/debug,
#                  …/target/release/{bundle,backend,frontend}, backend/dist, backend/build
#                  (the next ./desktop/build-scalp.sh makes them again; the compiled Rust crates stay)
#   --age-hours N  a temp leftover older than N hours is stale (default 2, DISK_TMPAGE_20270101); one that a
#                  program still has open, or works inside, is never stale
#   --bak-days N   apply-script backups (*.bak-<FENCE>, *.tmp-<FENCE>) older than N days (default 30);
#                  git holds every committed state, so an old backup buys nothing
#   --report       the biggest folders of the project and its caches, nothing else
#   --sweep-temp   remove the stale temp leftovers only and print one line "<n> stale temp leftover(s), <mb> MB"
#                  (what scripts/run_suites.py runs before every test run)
#   --repo PATH    another checkout (default: this script's repo)
#
# Temp leftovers = entries of the system temp folder whose name starts with a
# prefix this repo's own code hands to tempfile.mkdtemp / mkstemp (read from the
# sources each run, so a new suite is covered without a change here), plus
# anonymous tmpXXXXXXXX folders (Python's own mkdtemp names) holding a SQLite pack
# and nothing but data files: a suite's pack made with no prefix. Nothing else in the temp folder is touched, and nothing
# newer than --age-hours (a run in progress).
# scripts/run_suites.py runs --sweep-temp before every run, so a killed run's
# leftovers never pile up; backend/app/__init__.py removes a test's own temp
# files when it ends.
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_DIRS = ("backend/app", "scripts", "frontend")   # DISK_UITEST_20261225: frontend/uitest/ui_server.py names "uitest_home_"
SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "build", "dist", "target", ".claude"}
# prefixes no source line spells out (the guard's own, pytest's, the parity pack's f-string)
FIXED_PREFIXES = ("scalp-test-home-", "scalp-suite-home-", "run_suites_home_", "parity_", "pytest-of-")
DATA_SUFFIXES = (".db", ".db-journal", ".db-wal", ".db-shm", ".sqlite", ".tsv", ".csv", ".json", ".txt", ".log")
BUILD_OUTPUT = ("desktop/src-tauri/target/debug", "desktop/src-tauri/target/release/bundle",
                "desktop/src-tauri/target/release/backend", "desktop/src-tauri/target/release/frontend",
                "backend/dist", "backend/build")
PREFIX_RE = re.compile(r"""mk[ds]temp\([^)]*?prefix\s*=\s*f?["']([^"'{]+)""")


def repo_prefixes(root=ROOT):
    """Every literal temp-name prefix the repo's code uses (an f-string gives its literal head)."""
    found = set(FIXED_PREFIXES)
    for rel in SCAN_DIRS:
        for d, dirs, fs in os.walk(os.path.join(root, rel)):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            for f in fs:
                if not f.endswith(".py") or ".bak-" in f:
                    continue
                try:
                    with open(os.path.join(d, f), encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                except OSError:
                    continue
                for m in PREFIX_RE.finditer(text):
                    p = m.group(1)
                    if len(p) >= 3 and not p.startswith("."):      # ".ic_split_" etc. are atomic-write names
                        found.add(p)
    return sorted(found)


def _tree(path):
    """(bytes, newest mtime) of a file or a folder tree."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0, 0.0
    if not os.path.isdir(path) or os.path.islink(path):
        return st.st_size, st.st_mtime
    size, newest = 0, st.st_mtime
    for d, dirs, fs in os.walk(path):
        for name in dirs + fs:
            try:
                s = os.lstat(os.path.join(d, name))
            except OSError:
                continue
            size += s.st_size
            newest = max(newest, s.st_mtime)
    return size, newest


ANON_RE = re.compile(r"tmp[a-z0-9_]{8}")        # Python's own mkdtemp() name, never a shell mktemp's (tmp.XXXX)
DB_SUFFIXES = (".db", ".db-journal", ".db-wal", ".db-shm", ".sqlite")
# ── DISK_SHELLTMP_20261229 ── a shell `mktemp -d` folder (tmp.XXXXXXXXXX): the throw-away HOME / TMPDIR a test run
# started from a shell is given. It is ours only when what lies directly inside is ours.
SHELL_RE = re.compile(r"tmp\.[A-Za-z0-9]{6,12}")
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


def _data_only_dir(path):
    """An anonymous tmp* folder that holds a SQLite pack and only data files (a suite's pack made with no
    prefix), never code or a tree of unknowns — another program's folder is left alone."""
    files = []
    for d, _dirs, fs in os.walk(path):
        files += fs
    return (bool(files) and any(f.endswith(DB_SUFFIXES) for f in files)
            and all(f.endswith(DATA_SUFFIXES) for f in files))


# ── DISK_TMPAGE_20270101 ── (TD-444, DEF-443) the wait was 24 hours: one busy day of test runs left 13.6 GB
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
    """[(path, bytes)] of stale leftovers in the temp folder: known prefixes, or data-only tmp* folders."""
    import time
    tmp_dir = tmp_dir or tempfile.gettempdir()
    prefixes = tuple(prefixes if prefixes is not None else repo_prefixes())
    cutoff = (now or time.time()) - age_hours * 3600
    out = []
    try:
        names = os.listdir(tmp_dir)
    except OSError:
        return out
    for name in names:
        p = os.path.join(tmp_dir, name)
        known = name.startswith(prefixes)
        isdir = os.path.isdir(p) and not os.path.islink(p)
        shell = not known and isdir and SHELL_RE.fullmatch(name) is not None and _ours_shell_dir(p, prefixes)
        if not known and not shell and not (ANON_RE.fullmatch(name) and isdir):
            continue
        size, newest = _tree(p)
        if newest > cutoff:
            continue
        if not known and not shell and not _data_only_dir(p):
            continue
        out.append((p, size))
    if out:                                            # DISK_TMPAGE_20270101: asked only when something would go
        busy = _in_use(tmp_dir) if in_use is None else set(in_use)
        out = [(p, s) for p, s in out if os.path.basename(p) not in busy]
    return out


def backups(root=ROOT, days=30, now=None):
    """[(path, bytes)] of apply-script backups and staging copies older than `days`."""
    import time
    cutoff = (now or time.time()) - days * 86400
    out = []
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in fs:
            if ".bak-" not in f and ".tmp-" not in f and ".staging-" not in f:
                continue
            p = os.path.join(d, f)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if st.st_mtime <= cutoff:
                out.append((p, st.st_size))
    return out


def mutation_tmp(work=None):
    """[(path, bytes)] of what the weekly mutation run left in <work>/tmp/<module> (default ~/scalp-mutation),
    for the modules no run is on: a run holds a lock on its folder. [MUT_TMP_EXITS_20261228, DEF-380]"""
    import fcntl
    base = os.path.join(work or os.path.expanduser("~/scalp-mutation"), "tmp")
    out = []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return out
    held = []
    for name in names:
        d = os.path.join(base, name)
        if os.path.islink(d) or not os.path.isdir(d):
            continue
        try:
            fd = os.open(d, os.O_RDONLY)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            held.append(name)
            continue
        finally:
            os.close(fd)
        try:
            out += [(os.path.join(d, n), _tree(os.path.join(d, n))[0]) for n in os.listdir(d)]
        except OSError:
            pass
    if held:                                       # a run is going: the shared folder may be its own
        out = [(p, s) for p, s in out if os.path.basename(os.path.dirname(p)) != "_shared"]
    return out


def build_output(root=ROOT):
    """[(path, bytes)] of the regenerable build output that exists."""
    out = []
    for rel in BUILD_OUTPUT:
        p = os.path.join(root, *rel.split("/"))
        if os.path.isdir(p):
            out.append((p, _tree(p)[0]))
    return out


def remove(items):
    """Remove every (path, size); (count, MB) actually removed."""
    n, b = 0, 0
    for p, size in items:
        try:
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.lexists(p):
                os.remove(p)
            if not os.path.lexists(p):
                n += 1
                b += size
        except OSError:
            pass
    return n, round(b / 1e6, 1)


def sweep_temp(root=ROOT, tmp_dir=None, age_hours=AGE_HOURS, dry_run=True):
    """(count, MB) of stale temp leftovers — removed unless dry_run. What run_suites.py calls."""
    items = temp_leftovers(tmp_dir, repo_prefixes(root), age_hours)
    if dry_run:
        return len(items), round(sum(s for _, s in items) / 1e6, 1)
    return remove(items)


def _mb(b):
    return f"{b / 1e6:,.0f} MB"


def report(root=ROOT):
    """The project's biggest folders and the caches it fills."""
    home = os.path.expanduser("~")
    cands = [root, os.path.join(root, "desktop", "src-tauri", "target"), os.path.join(root, "frontend", "node_modules"),
             os.path.join(root, "backend", "venv"), os.path.join(root, "backend", "app", "state"),
             os.path.join(root, ".git"), os.path.join(root, ".claude", "worktrees"),
             os.path.join(root, "desktop", "src-tauri", "backend"), os.path.join(root, "desktop", "src-tauri", "frontend"),
             tempfile.gettempdir(), os.path.join(home, ".cargo"), os.path.join(home, ".rustup"),
             os.path.join(home, "Library", "Caches", "pip"), os.path.join(home, "Library", "Application Support", "pyinstaller")]
    rows = [(p, _tree(p)[0]) for p in cands if os.path.exists(p)]
    for p, b in sorted(rows, key=lambda x: -x[1]):
        print(f"  {_mb(b):>12}  {p}")


def main(argv):
    args = list(argv)
    yes, build, only_report = "--yes" in args, "--build" in args, "--report" in args
    root = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else ROOT
    age = float(args[args.index("--age-hours") + 1]) if "--age-hours" in args else AGE_HOURS
    bak_days = float(args[args.index("--bak-days") + 1]) if "--bak-days" in args else 30
    if only_report:
        report(root)
        return 0
    if "--sweep-temp" in args:
        n, mb = sweep_temp(root, None, age, dry_run=False)
        print(f"{n} stale temp leftover(s), {mb} MB")
        return 0
    groups = [("stale temp leftovers (older than %g h)" % age, temp_leftovers(None, repo_prefixes(root), age)),
              ("apply-script backups (older than %g days)" % bak_days, backups(root, bak_days)),
              ("mutation run temp leftovers (no run on the module)", mutation_tmp())]
    if build:
        groups.append(("regenerable build output", build_output(root)))
    total = 0
    for title, items in groups:
        b = sum(s for _, s in items)
        total += b
        print(f"{title}: {len(items)} item(s), {_mb(b)}")
        for p, s in sorted(items, key=lambda x: -x[1])[:15]:
            print(f"  {_mb(s):>12}  {p}")
        if len(items) > 15:
            print(f"  … and {len(items) - 15} more")
    if not yes:
        print(f"\n{_mb(total)} would go — re-run with --yes to remove it" + ("" if build else "; --build adds the build output"))
        return 0
    n = b = 0
    for _title, items in groups:
        k, mb = remove(items)
        n += k
        b += mb
    print(f"\nremoved {n} item(s), {b:,.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
